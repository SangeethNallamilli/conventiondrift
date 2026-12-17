"""Sandbox driver helpers for the Set T end-to-end tests (T-054 / CON-56 slices 1-3).

The live guard lives in :mod:`e2e.config` and ``conftest.py``. This module orchestrates real
GitHub runs once the guard allows them: seeding fixture repositories through the Git Data API,
waiting for workflow runs, reading job logs/annotations/artifacts, and parsing the marker lines
that the e2e workflow templates echo.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from e2e.client import GitHubClient
from e2e.config import SandboxConfig, gh_cli_authenticated
from e2e.http import GhCliTransport, GitHubApiError, Transport, UrllibTokenTransport
from e2e.parsers import (
    Annotation,
    DriverError,
    JobSummary,
    RunSummary,
    clean_log_lines,
    is_runner_step_failure_annotation,
    marker_block,
    parse_annotations,
    parse_comments,
    parse_jobs,
    parse_run,
    poll_until,
    sticky_comments,
)
from e2e.plans import FixturePlan
from e2e.templates import missing_workflow_variables

OUTCOME_MARKER: Final = re.compile(r"^CD_E2E_OUTCOME=([A-Za-z]+)$")
_OUTPUTS_BEGIN: Final = "CD_E2E_OUTPUTS_BEGIN"
_OUTPUTS_END: Final = "CD_E2E_OUTPUTS_END"
_SUMMARY_BEGIN: Final = "CD_E2E_SUMMARY_BEGIN"
_SUMMARY_END: Final = "CD_E2E_SUMMARY_END"
_CODE_SCANNING_ONBOARDING_LOGIN: Final = "github-advanced-security[bot]"
_CODE_SCANNING_ONBOARDING_PREFIX: Final = (
    "you are seeing this message because github code scanning has recently been set up "
    "for this repository"
)


def _is_code_scanning_onboarding_notice(comment: Mapping[str, Any]) -> bool:
    """Whether GitHub's Advanced Security bot posted its one-time scanning notice."""
    user = comment.get("user")
    login = user.get("login") if isinstance(user, Mapping) else None
    if login != _CODE_SCANNING_ONBOARDING_LOGIN:
        return False
    body = comment.get("body")
    if not isinstance(body, str):
        return False
    return body.lstrip().casefold().startswith(_CODE_SCANNING_ONBOARDING_PREFIX)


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
    lines = clean_log_lines(log_text)
    outcome: str | None = None
    for line in lines:
        outcome_match = OUTCOME_MARKER.fullmatch(line.strip())
        if outcome_match is not None:
            outcome = outcome_match.group(1)
            break
    outputs_text = marker_block(lines, _OUTPUTS_BEGIN, _OUTPUTS_END)
    try:
        outputs = json.loads(outputs_text)
    except json.JSONDecodeError as error:
        raise DriverError(f"Action outputs echoed in log are not JSON: {error}") from error
    if not isinstance(outputs, dict):
        raise DriverError("Action outputs echoed in log are not a JSON object")
    return (
        outcome,
        {str(k): str(v) for k, v in outputs.items()},
        marker_block(lines, _SUMMARY_BEGIN, _SUMMARY_END),
    )


class Sandbox:
    """One configured live sandbox session. Construction never touches the network."""

    def __init__(self, config: SandboxConfig, client: GitHubClient) -> None:
        self.config = config
        self.client = client
        self._created_repos: list[str] = []
        self._created_prs: list[tuple[str, int]] = []
        self._created_refs: list[tuple[str, str]] = []
        self._created_comments: list[tuple[str, int]] = []
        self._created_labels: list[tuple[str, str]] = []

    @property
    def created_repos(self) -> tuple[str, ...]:
        return tuple(self._created_repos)

    def cleanup(self) -> None:
        """Best-effort teardown of tracked persistent-repo resources and created repos.

        Persistent repositories are never deleted; their created comments, pull requests
        (closed, and remaining comments deleted), branches and labels are removed one by
        one. Errors never mask a test result. Created repositories are deleted last.
        """
        while self._created_comments:
            repo, comment_id = self._created_comments.pop()
            self._delete_comment_best_effort(repo, comment_id)
        while self._created_prs:
            repo, number = self._created_prs.pop()
            self._cleanup_pr_best_effort(repo, number)
        while self._created_refs:
            repo, branch = self._created_refs.pop()
            self._delete_ref_best_effort(repo, branch)
        while self._created_labels:
            repo, label = self._created_labels.pop()
            self._delete_label_best_effort(repo, label)
        while self._created_repos:
            self._delete_repo_best_effort(self._created_repos.pop())

    def cleanup_created_repos(self) -> None:
        """Backward-compatible name for :meth:`cleanup`."""
        self.cleanup()

    def _best_effort(self, action: Callable[[], object]) -> None:
        try:
            action()
        except Exception:  # noqa: BLE001 - best-effort cleanup must not mask test results
            return

    def _delete_repo_best_effort(self, repo: str) -> None:
        self._best_effort(lambda: self.client.delete_repo(repo))

    def _delete_comment_best_effort(self, repo: str, comment_id: int) -> None:
        self._best_effort(lambda: self.client.delete_comment(repo, comment_id))

    def _delete_ref_best_effort(self, repo: str, branch: str) -> None:
        self._best_effort(lambda: self.client.delete_ref(repo, f"refs/heads/{branch}"))

    def _delete_label_best_effort(self, repo: str, label: str) -> None:
        self._best_effort(lambda: self.client.delete_label(repo, label))

    def _cleanup_pr_best_effort(self, repo: str, number: int) -> None:
        try:
            comments = self.client.list_comments(repo, number)
        except Exception:  # noqa: BLE001 - best-effort cleanup must not mask test results
            comments = []
        for comment in comments:
            comment_id = comment.get("id")
            if isinstance(comment_id, int) and not isinstance(comment_id, bool):
                self._delete_comment_best_effort(repo, comment_id)
        self._best_effort(lambda: self.client.update_pull_request(repo, number, state="closed"))

    def client_for_token(self, token: str) -> GitHubClient:
        """A separate REST client carrying ``token`` (for the sandbox App bot)."""
        transport = UrllibTokenTransport(api_url=self.config.api_url)
        return GitHubClient(
            transport,
            api_url=self.config.api_url,
            token=token,
            timeout=self.client.timeout,
        )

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

    def repo(self, *, slug: str, private: bool = False) -> tuple[str, bool]:
        name = f"{self.config.fixture_prefix}-{slug}-{uuid.uuid4().hex[:8]}"
        payload = self.client.create_repo(self.config.owner, name, private=private)
        full_name = payload.get("full_name")
        if not isinstance(full_name, str):
            raise DriverError("created repository has no full_name")
        self._created_repos.append(full_name)
        return full_name, True

    def fork_repo(self, repo: str, *, slug: str) -> tuple[str, bool]:
        """Fork ``repo`` into the configured fork owner; the fork is tracked for teardown."""
        owner = self.config.fork_owner
        organization = owner if self.client.get_owner(owner).get("type") == "Organization" else None
        created = self.client.create_fork(repo, organization=organization)
        reported = created.get("full_name")
        name = created.get("name")
        if not isinstance(name, str) or not name:
            name = f"{repo.rsplit('/', 1)[-1]}-{slug}"
        tracked = reported if isinstance(reported, str) and "/" in reported else f"{owner}/{name}"
        # Track the fork before any validation so even a misowned fork is cleaned up.
        self._created_repos.append(tracked)
        if isinstance(reported, str) and "/" in reported and reported.split("/", 1)[0] != owner:
            raise DriverError(
                f"fork was created in {reported!r}, not under {owner!r}; "
                "configure CD_E2E_FORK_OWNER to match the fork-capable account"
            )
        full_name = tracked

        def ready() -> str | None:
            try:
                info = self.client.get_repo(full_name)
            except GitHubApiError as error:
                if error.status == 404:
                    return None
                raise
            return full_name if info.get("full_name") == full_name else None

        found = poll_until(
            ready,
            lambda candidate: candidate is not None,
            timeout=self.timeout,
            interval=self.interval,
            description=f"fork {full_name} to become available",
        )
        assert found is not None
        return found, True

    def wait_for_branch(self, repo: str, branch: str) -> None:
        """Wait until a forked repository exposes ``branch`` (forks copy refs asynchronously)."""

        def ready() -> bool:
            try:
                self.client.get_ref(repo, f"heads/{branch}")
            except GitHubApiError as error:
                if error.status == 404:
                    return False
                raise
            return True

        poll_until(
            ready,
            lambda found: found,
            timeout=self.timeout,
            interval=self.interval,
            description=f"branch {branch} in {repo}",
        )

    # -- polling --------------------------------------------------------------------

    def run_ids(self, repo: str, *, event: str | None = None) -> set[int]:
        """Existing workflow run ids on ``repo`` (snapshot before seeding/triggering)."""
        ids: set[int] = set()
        for raw in self.client.list_repository_runs(repo, event=event):
            raw_id = raw.get("id")
            if isinstance(raw_id, int) and not isinstance(raw_id, bool):
                ids.add(raw_id)
        return ids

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
        head_sha: str | None,
        *,
        event: str = "pull_request",
        exclude_ids: Sequence[int] = (),
        workflow_path_suffix: str | None = None,
        approve: bool = False,
    ) -> RunSummary:
        excluded = set(exclude_ids)
        approved: set[int] = set()

        def best_effort_approval(run_id: int) -> None:
            if run_id in approved:
                return
            approved.add(run_id)
            try:
                self.client.approve_workflow_run(repo, run_id)
            except GitHubApiError as error:
                if error.status not in (403, 404, 409, 422):
                    raise

        def fetch() -> RunSummary | None:
            raw_runs = self.client.list_repository_runs(repo, event=event)
            candidates = []
            for raw in raw_runs:
                if raw.get("id") in excluded:
                    continue
                run = parse_run(raw)
                if head_sha is not None and run.head_sha != head_sha:
                    continue
                if workflow_path_suffix and not run.path.endswith("/" + workflow_path_suffix):
                    continue
                candidates.append(run)
            candidates.sort(key=lambda run: run.id, reverse=True)
            if approve and candidates:
                best_effort_approval(candidates[0].id)
            return candidates[0] if candidates else None

        def done(run: RunSummary | None) -> bool:
            return run is not None and run.completed

        run = poll_until(
            fetch,
            done,
            timeout=self.timeout,
            interval=self.interval,
            description=f"{event} run for {head_sha or repo} to complete",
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
        """Product/action annotations only, excluding GitHub's runner exit-code annotation."""
        found: list[Annotation] = []
        for job in self.jobs(repo, run_id):
            raw = self.client.list_check_run_annotations(repo, job.id)
            found.extend(
                note
                for note in parse_annotations(raw)
                if not is_runner_step_failure_annotation(note)
            )
        return found

    def sticky(self, repo: str, number: int) -> list[dict[str, Any]]:
        comments = parse_comments(self.client.list_comments(repo, number))
        return sticky_comments(comments, repo, number)

    def all_comments(self, repo: str, number: int) -> list[dict[str, Any]]:
        """Countable PR comments, excluding GitHub's Code Scanning onboarding notice.

        After the Action uploads SARIF on a fresh public repository, GitHub's
        ``github-advanced-security[bot]`` posts a one-time platform onboarding comment.
        It is not a product or user comment, so it must not break single-comment
        assertions; product duplicates and other user/App-bot comments still count here.
        Cleanup still deletes every comment returned by ``list_comments``.
        """
        return [
            dict(item)
            for item in parse_comments(self.client.list_comments(repo, number))
            if not _is_code_scanning_onboarding_notice(item)
        ]

    def create_comment(
        self, repo: str, number: int, body: str, *, client: GitHubClient | None = None
    ) -> dict[str, Any]:
        """Create a comment and track it for cleanup when ``repo`` is persistent."""
        created = (client or self.client).create_comment(repo, number, body)
        comment_id = created.get("id")
        if (
            repo not in self._created_repos
            and isinstance(comment_id, int)
            and not isinstance(comment_id, bool)
        ):
            self._created_comments.append((repo, comment_id))
        return created

    def create_label(self, repo: str, name: str, *, color: str = "ededed") -> dict[str, Any]:
        """Create a label and track it for cleanup when ``repo`` is persistent."""
        created = self.client.create_label(repo, name, color=color)
        if repo not in self._created_repos:
            self._created_labels.append((repo, name))
        return created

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
        private: bool = False,
        draft: bool = False,
        head_branch_name: str | None = None,
        pr_title: str | None = None,
        create_pr: bool = True,
        pr_client: GitHubClient | None = None,
        variables: Mapping[str, str] | None = None,
    ) -> SeededFixture:
        missing_vars = missing_workflow_variables(workflow_text, variables)
        if missing_vars:
            raise DriverError(
                "workflow references repository variable(s) not supplied in fixture variables: "
                + ", ".join(missing_vars)
            )
        persistent = existing_repo is not None
        if existing_repo is None:
            repo, created = self.repo(slug=slug or plan.name.replace("_", "-"), private=private)
            base_branch = plan.base_branch
            head_branch = head_branch_name or plan.head_branch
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
        if persistent:
            self.client.create_ref(repo, f"refs/heads/{base_branch}", base_sha)
            self._created_refs.append((repo, base_branch))
        else:
            try:
                self.client.create_ref(repo, f"refs/heads/{base_branch}", base_sha)
            except GitHubApiError as error:
                # auto_init creates the default branch ref (for plans, "main"); replace its
                # README commit with the fixture root commit so the base tree is fixture-only.
                if error.status != 422:
                    raise
                self.client.update_ref(repo, f"refs/heads/{base_branch}", base_sha, force=True)
        self.client.create_ref(repo, f"refs/heads/{head_branch}", head_sha)
        if persistent:
            self._created_refs.append((repo, head_branch))
        for variable_name, variable_value in (variables or {}).items():
            self.client.create_repo_variable(repo, variable_name, variable_value)
        pr: Mapping[str, Any] = {}
        number = 0
        if create_pr:
            opener = pr_client if pr_client is not None else self.client
            pr = opener.create_pull_request(
                repo,
                title=pr_title or f"e2e {plan.name}",
                head=head_branch,
                base=base_branch,
                body="Seeded by the Set T sandbox drivers (CON-56).",
                draft=draft,
            )
            raw_number = pr.get("number")
            if not isinstance(raw_number, int):
                raise DriverError("created pull request has no number")
            number = raw_number
            if persistent:
                self._created_prs.append((repo, number))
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
        *,
        author: Mapping[str, str] | None = None,
        committer: Mapping[str, str] | None = None,
    ) -> str:
        """Create a child commit with ``files`` and advance ``branch`` to it.

        ``author`` and ``committer`` accept GitHub's ``name``, ``email`` and ISO ``date``
        mappings so follow-up pushes can keep fixture commit dates controlled.
        """
        sha = self.client.create_commit_with_files(
            repo,
            files,
            message,
            parents=[parent_sha],
            author=author,
            committer=committer,
        )
        self.client.update_ref(repo, f"refs/heads/{branch}", sha)
        return sha
