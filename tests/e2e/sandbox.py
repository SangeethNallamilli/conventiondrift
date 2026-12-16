"""Sandbox driver helpers for the Set T end-to-end tests (T-054 / CON-56 slices 1-2).

The live guard lives in :mod:`e2e.config` and ``conftest.py``. This module orchestrates real
GitHub runs once the guard allows them: seeding fixture repositories through the Git Data API,
waiting for workflow runs, reading job logs/annotations/artifacts, and parsing the marker lines
that the e2e workflow templates echo.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from e2e.client import GitHubClient
from e2e.config import SandboxConfig, gh_cli_authenticated
from e2e.http import GhCliTransport, Transport, UrllibTokenTransport
from e2e.parsers import (
    Annotation,
    DriverError,
    JobSummary,
    RunSummary,
    parse_annotations,
    parse_comments,
    parse_jobs,
    parse_run,
    poll_until,
    sticky_comments,
)
from e2e.plans import FixturePlan

OUTCOME_MARKER: Final = re.compile(r"CD_E2E_OUTCOME=([A-Za-z]+)")
_LOG_PREFIX: Final = re.compile(r"^\d{4}-\d{2}-\d{2}T[0-9:.]+Z\s?")
_OUTPUTS_BEGIN: Final = "CD_E2E_OUTPUTS_BEGIN"
_OUTPUTS_END: Final = "CD_E2E_OUTPUTS_END"
_SUMMARY_BEGIN: Final = "CD_E2E_SUMMARY_BEGIN"
_SUMMARY_END: Final = "CD_E2E_SUMMARY_END"


@dataclass(frozen=True, slots=True)
class SeededFixture:
    repo: str
    created_repo: bool
    base_branch: str
    head_branch: str
    base_sha: str
    head_sha: str
    pr_number: int
    pr: Mapping[str, Any]


def parse_action_markers(log_text: str) -> tuple[str | None, dict[str, str], str]:
    """Read the e2e echo step's outcome, Action outputs JSON and step summary from a job log."""
    lines = [_LOG_PREFIX.sub("", line) for line in log_text.splitlines()]
    text = "\n".join(lines)
    outcome_match = OUTCOME_MARKER.search(text)
    outcome = outcome_match.group(1) if outcome_match else None

    def between(begin: str, end: str) -> str:
        start = text.find(begin)
        if start < 0:
            raise DriverError(f"log marker {begin!r} not found")
        start += len(begin)
        stop = text.find(end, start)
        if stop < 0:
            raise DriverError(f"log marker {end!r} not found after {begin!r}")
        return text[start:stop].strip()

    outputs_text = between(_OUTPUTS_BEGIN, _OUTPUTS_END)
    try:
        outputs = json.loads(outputs_text)
    except json.JSONDecodeError as error:
        raise DriverError(f"Action outputs echoed in log are not JSON: {error}") from error
    if not isinstance(outputs, dict):
        raise DriverError("Action outputs echoed in log are not a JSON object")
    return (
        outcome,
        {str(k): str(v) for k, v in outputs.items()},
        between(_SUMMARY_BEGIN, _SUMMARY_END),
    )


class Sandbox:
    """One configured live sandbox session. Construction never touches the network."""

    def __init__(self, config: SandboxConfig, client: GitHubClient) -> None:
        self.config = config
        self.client = client

    @classmethod
    def from_config(cls, config: SandboxConfig, *, transport: Transport | None = None) -> Sandbox:
        if transport is None:
            if config.transport == "token":
                if not config.token:
                    raise DriverError(
                        "CD_E2E_TRANSPORT=token needs CD_E2E_GITHUB_TOKEN or GITHUB_TOKEN"
                    )
                transport = UrllibTokenTransport(api_url=config.api_url)
            elif config.transport == "gh":
                transport = GhCliTransport(api_url=config.api_url)
            elif config.token:
                transport = UrllibTokenTransport(api_url=config.api_url)
            elif gh_cli_authenticated():
                transport = GhCliTransport(api_url=config.api_url)
            else:
                raise DriverError("no sandbox credentials: token or authenticated gh required")
        uses_token = isinstance(transport, UrllibTokenTransport)
        client = GitHubClient(
            transport,
            api_url=config.api_url,
            token=config.token if uses_token else None,
        )
        return cls(config, client)

    @property
    def timeout(self) -> float:
        return float(self.config.run_timeout_seconds)

    @property
    def interval(self) -> float:
        return float(self.config.poll_interval_seconds)

    def repo(self, *, slug: str) -> tuple[str, bool]:
        name = f"{self.config.fixture_prefix}-{slug}-{uuid.uuid4().hex[:8]}"
        payload = self.client.create_repo(self.config.owner, name, private=False)
        full_name = payload.get("full_name")
        if not isinstance(full_name, str):
            raise DriverError("created repository has no full_name")
        return full_name, True

    # -- polling --------------------------------------------------------------------

    def wait_for_run(self, repo: str, run_id: int, *, min_attempt: int = 1) -> RunSummary:
        def fetch() -> RunSummary:
            return parse_run(self.client.get_workflow_run(repo, run_id))

        return poll_until(
            fetch,
            lambda run: run.completed and run.run_attempt >= min_attempt,
            timeout=self.timeout,
            interval=self.interval,
            description=f"run {run_id} (attempt >= {min_attempt}) to complete",
        )

    def wait_for_new_pr_run(
        self,
        repo: str,
        head_sha: str,
        *,
        exclude_ids: Sequence[int] = (),
        workflow_path_suffix: str | None = None,
    ) -> RunSummary:
        excluded = set(exclude_ids)

        def fetch() -> RunSummary | None:
            raw_runs = self.client.list_repository_runs(repo, event="pull_request")
            candidates = []
            for raw in raw_runs:
                if raw.get("id") in excluded:
                    continue
                run = parse_run(raw)
                if run.head_sha != head_sha:
                    continue
                if workflow_path_suffix and not run.path.endswith("/" + workflow_path_suffix):
                    continue
                candidates.append(run)
            candidates.sort(key=lambda run: run.id, reverse=True)
            return candidates[0] if candidates else None

        def done(run: RunSummary | None) -> bool:
            return run is not None and run.completed

        run = poll_until(
            fetch,
            done,
            timeout=self.timeout,
            interval=self.interval,
            description=f"pull_request run for {head_sha} to complete",
        )
        assert run is not None
        return run

    def dispatch_and_wait(
        self,
        repo: str,
        workflow_id: str,
        ref: str,
        *,
        inputs: Mapping[str, object] | None = None,
    ) -> RunSummary:
        before = {
            int(raw["id"]) for raw in self.client.list_workflow_runs(repo, workflow_id, branch=ref)
        }
        self.client.dispatch_workflow(repo, workflow_id, ref, inputs)

        def new_run() -> RunSummary | None:
            candidates = []
            for raw in self.client.list_workflow_runs(repo, workflow_id, branch=ref):
                if int(raw.get("id", 0)) in before:
                    continue
                try:
                    candidates.append(parse_run(raw))
                except DriverError:
                    continue
            candidates.sort(key=lambda run: run.id, reverse=True)
            return candidates[0] if candidates else None

        run = poll_until(
            new_run,
            lambda candidate: candidate is not None,
            timeout=self.timeout,
            interval=self.interval,
            description=f"dispatch of {workflow_id} on {ref}",
        )
        assert run is not None
        return self.wait_for_run(repo, run.id)

    # -- logs, jobs, annotations, comments ------------------------------------------

    def jobs(self, repo: str, run_id: int) -> tuple[JobSummary, ...]:
        return parse_jobs({"jobs": self.client.list_run_jobs(repo, run_id)})

    def job_logs(self, repo: str, run_id: int) -> list[tuple[JobSummary, str]]:
        return [(job, self.client.get_job_log(repo, job.id)) for job in self.jobs(repo, run_id)]

    def annotations(self, repo: str, run_id: int) -> list[Annotation]:
        found: list[Annotation] = []
        for job in self.jobs(repo, run_id):
            raw = self.client.list_check_run_annotations(repo, job.id)
            found.extend(parse_annotations(raw))
        return found

    def sticky(self, repo: str, number: int) -> list[dict[str, Any]]:
        comments = parse_comments(self.client.list_comments(repo, number))
        return sticky_comments(comments, repo, number)

    def all_comments(self, repo: str, number: int) -> list[dict[str, Any]]:
        return [dict(item) for item in parse_comments(self.client.list_comments(repo, number))]

    # -- fixture seeding ------------------------------------------------------------

    def seed_fixture(
        self,
        plan: FixturePlan,
        *,
        workflow_text: str,
        workflow_name: str = "conventiondrift.yml",
        extra_files: Mapping[str, bytes | str] | None = None,
        existing_repo: str | None = None,
        slug: str | None = None,
        draft: bool = False,
    ) -> SeededFixture:
        if existing_repo is None:
            repo, created = self.repo(slug=slug or plan.name.replace("_", "-"))
            base_branch = plan.base_branch
            head_branch = plan.head_branch
        else:
            repo, created = existing_repo, False
            token = uuid.uuid4().hex[:10]
            base_branch = f"e2e-base-{token}"
            head_branch = f"e2e-head-{token}"
        extra: dict[str, bytes] = {
            f".github/workflows/{workflow_name}": workflow_text.encode("utf-8")
        }
        for path, content in (extra_files or {}).items():
            extra[path] = content.encode("utf-8") if isinstance(content, str) else content
        sha_by_key: dict[str, str] = {}
        for spec in plan.commits:
            files = dict(spec.files)
            files.update(extra)
            sha = self.client.create_commit_with_files(
                repo,
                files,
                spec.message,
                parents=[sha_by_key[parent] for parent in spec.parents],
                author={
                    "name": spec.author_name,
                    "email": spec.author_email,
                    "date": spec.author_date,
                },
                committer={
                    "name": spec.committer_name,
                    "email": spec.committer_email,
                    "date": spec.committer_date,
                },
            )
            sha_by_key[spec.key] = sha
        base_sha = sha_by_key[plan.base_key]
        head_sha = sha_by_key[plan.head_key]
        self.client.create_ref(repo, f"refs/heads/{base_branch}", base_sha)
        self.client.create_ref(repo, f"refs/heads/{head_branch}", head_sha)
        pr = self.client.create_pull_request(
            repo,
            title=f"e2e {plan.name}",
            head=head_branch,
            base=base_branch,
            body="Seeded by the Set T sandbox drivers (CON-56).",
            draft=draft,
        )
        number = pr.get("number")
        if not isinstance(number, int):
            raise DriverError("created pull request has no number")
        return SeededFixture(
            repo=repo,
            created_repo=created,
            base_branch=base_branch,
            head_branch=head_branch,
            base_sha=base_sha,
            head_sha=head_sha,
            pr_number=number,
            pr=pr,
        )

    def push_files(
        self,
        repo: str,
        branch: str,
        parent_sha: str,
        files: Mapping[str, bytes | str],
        message: str,
    ) -> str:
        sha = self.client.create_commit_with_files(repo, files, message, parents=[parent_sha])
        self.client.update_ref(repo, f"refs/heads/{branch}", sha)
        return sha
