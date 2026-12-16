"""Set T sandbox fork and trigger-matrix drivers (CON-56 slice 3).

Covers AC-N3.6 and AC-E.6 (fork pull requests are read-only but still report), and
AC-N3.15 (candidate trigger names in a fork and a same-repo pull request change nothing).
Live only; skipped by ``conftest.py`` without the CON-28/T-038 sandbox.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest

from e2e.checks import (
    FORK_READ_ONLY_LINE,
    action_markers,
    all_logs,
    skip_missing_resource,
    warning_for,
)
from e2e.http import GitHubApiError
from e2e.parsers import RunSummary
from e2e.plans import FixturePlan, f5_1_plan, trigger_matrix_plan
from e2e.sandbox import Sandbox
from e2e.security import trigger_matrix_files
from e2e.templates import (
    render_action_workflow,
    render_trigger_matrix_workflow,
)

pytestmark = pytest.mark.e2e_live
_OUTPUT_KEYS = {"stale-count", "new-stale-count", "report-path", "sarif-path"}


def _require_fork_owner(sandbox: Sandbox) -> None:
    owner = sandbox.config.fork_owner
    try:
        info = sandbox.client.get_owner(owner)
    except GitHubApiError as error:
        if error.status == 404:
            skip_missing_resource(f"fork owner {owner!r} does not exist")
        raise
    if not isinstance(info.get("login"), str):
        skip_missing_resource(f"fork owner {owner!r} has no login")


def _run_fork_pr(
    sandbox: Sandbox,
    tmp_path: Path,
    *,
    slug: str,
    plan: FixturePlan | None = None,
    workflow: str | None = None,
    extra_files: Mapping[str, bytes | str] | None = None,
) -> tuple[str, str, int, RunSummary]:
    _require_fork_owner(sandbox)
    fixture_plan = plan if plan is not None else f5_1_plan(tmp_path)
    workflow_text = workflow or render_action_workflow(
        action_repo=sandbox.config.action_repo,
        action_ref=sandbox.config.action_ref,
    )
    seeded = sandbox.seed_fixture(
        fixture_plan,
        workflow_text=workflow_text,
        slug=slug,
        extra_files=extra_files,
        create_pr=False,
    )
    fork_repo, _created = sandbox.fork_repo(seeded.repo, slug=slug)
    sandbox.wait_for_branch(fork_repo, seeded.head_branch)
    pr = sandbox.client.create_pull_request(
        seeded.repo,
        title=f"e2e fork {slug}",
        head=f"{sandbox.config.fork_owner}:{seeded.head_branch}",
        base=seeded.base_branch,
        body="Seeded by the Set T fork driver (CON-56 slice 3).",
    )
    number = pr.get("number")
    assert isinstance(number, int) and not isinstance(number, bool)
    run = sandbox.wait_for_new_pr_run(
        seeded.repo,
        seeded.head_sha,
        workflow_path_suffix="conventiondrift.yml",
        approve=True,
    )
    return seeded.repo, fork_repo, number, run


def _assert_fork_read_only(
    sandbox: Sandbox, repo: str, fork_repo: str, number: int, run: RunSummary
) -> None:
    assert run.succeeded, f"fork run {run.html_url} concluded {run.conclusion!r}"
    pr = sandbox.client.get_pull_request(repo, number)
    base = (pr.get("base") or {}).get("repo") or {}
    head = (pr.get("head") or {}).get("repo") or {}
    assert base.get("full_name") == repo
    assert head.get("full_name") == fork_repo and fork_repo != repo, (
        f"PR head is not the fork: {head.get('full_name')!r} vs {repo!r}"
    )
    assert sandbox.all_comments(repo, number) == [], (
        "a fork pull request must not post or create any comment"
    )
    annotations = sandbox.annotations(repo, run.id)
    note = warning_for(
        annotations,
        path="AGENTS.md",
        line=9,
        text="Use requests for HTTP calls",
    )
    assert note is not None, f"fork run missing the finding annotation: {annotations!r}"

    rows = action_markers(sandbox, repo, run.id)
    assert len(rows) == 1 and rows[0].outcome == "success"
    outputs = rows[0].outputs
    assert set(outputs) == _OUTPUT_KEYS
    assert outputs["stale-count"] == "1" and outputs["new-stale-count"] == "1"
    summary = rows[0].summary
    assert FORK_READ_ONLY_LINE in summary, "full job summary must state why the comment was skipped"
    assert "Use requests for HTTP calls" in summary
    assert "overall 3 of 40" in summary and "overall 0 of 40" in summary
    logs = all_logs(sandbox, repo, run.id)
    assert "Internal error" not in summary and "Internal error" not in logs


# --------------------------------------------------------------------------- AC-N3.6


def test_ac_n3_6_fork_pr_live(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-N3.6: fork PR succeeds read-only: no comment, annotations and full summary."""
    sandbox = live_sandbox
    repo, fork_repo, number, run = _run_fork_pr(sandbox, tmp_path, slug="n3-6")
    _assert_fork_read_only(sandbox, repo, fork_repo, number, run)


# --------------------------------------------------------------------------- AC-E.6


def test_ac_e_6_fork_pr_live(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-E.6: fork PR behaves as AC-N3.6 in the live sandbox."""
    sandbox = live_sandbox
    repo, fork_repo, number, run = _run_fork_pr(sandbox, tmp_path, slug="e-6")
    _assert_fork_read_only(sandbox, repo, fork_repo, number, run)


# --------------------------------------------------------------------------- AC-N3.15


def test_ac_n3_15_triggers_fork_and_same_repo(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-N3.15: fault-injection candidates in files/env/inputs are inert in both PR kinds."""
    sandbox = live_sandbox
    workflow = render_trigger_matrix_workflow(
        action_repo=sandbox.config.action_repo,
        action_ref=sandbox.config.action_ref,
    )
    plan = trigger_matrix_plan(tmp_path / "same")
    same = sandbox.seed_fixture(
        plan,
        workflow_text=workflow,
        slug="n3-15-same",
        extra_files=trigger_matrix_files(),
    )
    same_run = sandbox.wait_for_new_pr_run(
        same.repo, same.head_sha, workflow_path_suffix="conventiondrift.yml"
    )
    assert same_run.succeeded, f"same-repo run {same_run.html_url} failed"
    same_logs = all_logs(sandbox, same.repo, same_run.id)
    assert "Internal error" not in same_logs and "Traceback" not in same_logs
    same_rows = action_markers(sandbox, same.repo, same_run.id)
    assert len(same_rows) == 1 and same_rows[0].outcome == "success"
    assert same_rows[0].outputs["stale-count"] == "1"
    assert same_rows[0].outputs["new-stale-count"] == "1"
    assert "Internal error" not in same_rows[0].summary
    assert "Use requests for HTTP calls" in same_rows[0].summary
    sticky = sandbox.sticky(same.repo, same.pr_number)
    assert len(sticky) == 1, f"expected one sticky comment, got {len(sticky)}"
    assert "Use requests for HTTP calls" in str(sticky[0].get("body", ""))
    assert (
        warning_for(
            sandbox.annotations(same.repo, same_run.id),
            path="AGENTS.md",
            line=9,
            text="Use requests for HTTP calls",
        )
        is not None
    )

    fork_plan = trigger_matrix_plan(tmp_path / "fork")
    repo, fork_repo, number, fork_run = _run_fork_pr(
        sandbox,
        tmp_path / "fork",
        slug="n3-15-fork",
        plan=fork_plan,
        workflow=workflow,
        extra_files=trigger_matrix_files(),
    )
    _assert_fork_read_only(sandbox, repo, fork_repo, number, fork_run)
    fork_logs = all_logs(sandbox, repo, fork_run.id)
    assert "Internal error" not in fork_logs and "Traceback" not in fork_logs
