"""Shared assertions and resource skips for the Set T slice 3 sandbox drivers."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

import pytest

from e2e.config import live_required
from e2e.http import GitHubApiError
from e2e.parsers import Annotation, RunSummary
from e2e.plans import FixturePlan
from e2e.sandbox import Sandbox, SeededFixture, parse_action_markers

RESOURCE_SKIP_PREFIX = "Set T sandbox resource not configured; CON-28/T-038"
FORK_READ_ONLY_LINE = "The comment was skipped because the token is read-only (fork pull request)."
DEPENDABOT_READ_ONLY_LINE = "The comment was skipped because the token is read-only (Dependabot)."


def skip_missing_resource(reason: str) -> NoReturn:
    """Skip a live driver whose required T-038 resource is missing; fail closed when required."""
    message = f"{RESOURCE_SKIP_PREFIX}: {reason}"
    if live_required(os.environ):
        pytest.fail(
            f"CD_E2E_REQUIRE_LIVE=1 but a required live sandbox resource is missing: {message}",
            pytrace=False,
        )
    pytest.skip(message)


@dataclass(frozen=True, slots=True)
class MarkerRow:
    job: str
    outcome: str | None
    outputs: dict[str, str]
    summary: str


def action_markers(sandbox: Sandbox, repo: str, run_id: int) -> list[MarkerRow]:
    """Read the e2e echo step from every job log of a workflow run."""
    rows: list[MarkerRow] = []
    for job, log in sandbox.job_logs(repo, run_id):
        outcome, outputs, summary = parse_action_markers(log)
        rows.append(MarkerRow(job=job.name, outcome=outcome, outputs=outputs, summary=summary))
    return rows


def all_logs(sandbox: Sandbox, repo: str, run_id: int) -> str:
    return "\n".join(log for _job, log in sandbox.job_logs(repo, run_id))


def require_repo(sandbox: Sandbox, repo: str, *, what: str) -> dict[str, Any]:
    """Return repo metadata, or skip clearly when the T-038 resource has not been created."""
    try:
        return sandbox.client.get_repo(repo)
    except GitHubApiError as error:
        if error.status == 404:
            skip_missing_resource(f"{what} {repo!r} does not exist")
        raise


def warning_for(
    annotations: list[Annotation], *, path: str, line: int, text: str
) -> Annotation | None:
    for note in annotations:
        if note.path == path and note.start_line == line and text in note.message:
            return note
    return None


def sticky_bodies(sandbox: Sandbox, repo: str, number: int) -> list[str]:
    return [str(item.get("body", "")) for item in sandbox.sticky(repo, number)]


def download_artifact_file(
    sandbox: Sandbox, repo: str, run_id: int, artifact_name: str, filename: str, tmp_path: Path
) -> bytes:
    """Download one named artifact and return the bytes of ``filename`` inside it."""
    artifacts = sandbox.client.list_run_artifacts(repo, run_id)
    matches = [item for item in artifacts if item.get("name") == artifact_name]
    if not matches:
        names = sorted(str(item.get("name")) for item in artifacts)
        raise AssertionError(
            f"artifact {artifact_name!r} not found on run {run_id}; available={names}"
        )
    dest = tmp_path / "artifacts" / artifact_name
    files = sandbox.client.download_artifact(repo, run_id, matches[0], dest)
    target = next((path for path in files if path.name == filename), None)
    if target is None:
        raise AssertionError(f"artifact {artifact_name!r} has no {filename!r}; files={files!r}")
    return target.read_bytes()


def download_artifact_containing(
    sandbox: Sandbox,
    repo: str,
    run_id: int,
    filename: str,
    tmp_path: Path,
    *,
    preferred: Sequence[str] = (),
) -> bytes:
    """Download the first run artifact that contains ``filename`` and return its bytes."""
    artifacts = sandbox.client.list_run_artifacts(repo, run_id)
    if not artifacts:
        raise AssertionError(f"run {run_id} uploaded no artifacts")
    preferred_names = set(preferred)
    ordered = sorted(
        artifacts,
        key=lambda item: (
            str(item.get("name", "")) not in preferred_names,
            str(item.get("name", "")),
        ),
    )
    searched: list[str] = []
    for artifact in ordered:
        name = str(artifact.get("name", ""))
        dest = tmp_path / "artifacts" / (name or "artifact")
        files = sandbox.client.download_artifact(repo, run_id, artifact, dest)
        target = next((path for path in files if path.name == filename), None)
        if target is not None:
            return target.read_bytes()
        searched.append(name)
    raise AssertionError(
        f"no artifact on run {run_id} contains {filename!r}; searched={searched!r}"
    )


def run_fixture(
    sandbox: Sandbox,
    plan: FixturePlan,
    *,
    workflow_text: str,
    slug: str,
    extra_files: Mapping[str, bytes | str] | None = None,
    existing_repo: str | None = None,
    private: bool = False,
    workflow_name: str = "conventiondrift.yml",
    head_branch_name: str | None = None,
    pr_title: str | None = None,
    pr_client: Any | None = None,
    event: str = "pull_request",
    match_sha: str | None = None,
    approve: bool = False,
    exclude_ids: Sequence[int] = (),
    variables: Mapping[str, str] | None = None,
) -> tuple[SeededFixture, RunSummary]:
    """Seed one fixture PR and wait for the workflow run it triggers.

    For a persistent repository the existing run ids are snapshotted before seeding so a
    stale completed run for the same deterministic head SHA is never mistaken for the new
    run; callers may add more ids through ``exclude_ids``.
    """
    excluded = set(exclude_ids)
    if existing_repo is not None:
        excluded.update(sandbox.run_ids(existing_repo, event=event))
    seeded = sandbox.seed_fixture(
        plan,
        workflow_text=workflow_text,
        workflow_name=workflow_name,
        extra_files=extra_files,
        existing_repo=existing_repo,
        slug=slug,
        private=private,
        head_branch_name=head_branch_name,
        pr_title=pr_title,
        pr_client=pr_client,
        variables=variables,
    )
    expected_sha = match_sha
    if expected_sha is None:
        # GitHub reports the PR head commit as run.head_sha for pull_request_target too.
        expected_sha = seeded.head_sha
    run = sandbox.wait_for_new_pr_run(
        seeded.repo,
        expected_sha,
        event=event,
        exclude_ids=tuple(sorted(excluded)),
        workflow_path_suffix=workflow_name,
        approve=approve,
    )
    return seeded, run
