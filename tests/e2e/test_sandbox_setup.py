"""Set T sandbox setup drivers: AC-F10.1 (Appendix A only) and AC-N3.3 (no repo secrets).

Live only. Without the CON-28/T-038 sandbox every test here is skipped by ``conftest.py``
with the explicit reason; it never reports a pass without a real GitHub run.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from e2e.parsers import RunSummary
from e2e.plans import f5_1_plan
from e2e.sandbox import Sandbox
from e2e.templates import render_appendix_a_workflow

pytestmark = pytest.mark.e2e_live


def _assert_no_sandbox_secrets(sandbox: Sandbox) -> None:
    owner = sandbox.config.owner
    info = sandbox.client.get_owner(owner)
    if info.get("type") == "Organization":
        assert sandbox.client.list_org_secrets(owner) == [], "organization secrets must be absent"


def _run_appendix_a(
    sandbox: Sandbox, tmp_path: Path
) -> tuple[Any, RunSummary, str, dict[str, Any]]:
    workflow = render_appendix_a_workflow(sandbox.config.action_repo, sandbox.config.action_ref)
    plan = f5_1_plan(tmp_path)
    seeded = sandbox.seed_fixture(plan, workflow_text=workflow, slug="f10-1")
    run = sandbox.wait_for_new_pr_run(
        seeded.repo, seeded.head_sha, workflow_path_suffix="conventiondrift.yml"
    )
    return seeded, run, workflow, dict(plan.facts)


def _assert_f5_1_comment(sandbox: Sandbox, repo: str, number: int, facts: dict[str, Any]) -> None:
    comments = sandbox.all_comments(repo, number)
    sticky = sandbox.sticky(repo, number)
    assert len(comments) == 1, f"expected exactly one comment, found {len(comments)}"
    assert len(sticky) == 1, "the single comment must be the conventiondrift sticky comment"
    body = sticky[0].get("body", "")
    assert f"{facts['rule_file']} line {facts['rule_line']}" in body
    assert facts["rule_text"] in body
    assert "Before this PR: 3 of 40" in body
    assert "After this PR:  0 of 40" in body
    assert facts["causing_file"] in body


def test_ac_f10_1_appendix_a_only(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-F10.1: fresh public repo with Appendix A as the only workflow completes and comments."""
    sandbox = live_sandbox
    seeded, run, workflow, facts = _run_appendix_a(sandbox, tmp_path)
    assert run.succeeded, f"workflow run {run.html_url} concluded {run.conclusion!r}"
    repo_info = sandbox.client.get_repo(seeded.repo)
    assert repo_info.get("private") is False, "AC-F10.1 requires a fresh public repository"
    # Appendix A is the only workflow file added, and it is verbatim except OWNER/ref.
    workflows = sandbox.client.list_contents(seeded.repo, ".github/workflows", ref=seeded.base_sha)
    names = sorted(str(item.get("name")) for item in workflows)
    assert names == ["conventiondrift.yml"], f"unexpected workflow files: {names}"
    rendered = workflow.replace(sandbox.config.action_repo, "OWNER/conventiondrift").replace(
        f"@{sandbox.config.action_ref}", "@v1"
    )
    assert rendered.startswith("name: conventiondrift\non: pull_request\n")
    assert (
        "permissions:\n  contents: read\n  pull-requests: write\n  security-events: write\n"
        in rendered
    )
    assert sandbox.client.list_repo_secrets(seeded.repo) == [], "repository secrets must be absent"
    _assert_no_sandbox_secrets(sandbox)
    _assert_f5_1_comment(sandbox, seeded.repo, seeded.pr_number, facts)


def test_ac_n3_3_no_repo_secrets(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-N3.3: Appendix A workflow with no repository/organization secrets still works."""
    sandbox = live_sandbox
    seeded, run, workflow, facts = _run_appendix_a(sandbox, tmp_path)
    assert run.succeeded, f"workflow run {run.html_url} concluded {run.conclusion!r}"
    # Only the automatic GITHUB_TOKEN expression is present; no configured secrets exist.
    assert "GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}" in workflow
    assert workflow.count("secrets.") == 1
    assert "secrets:" not in workflow
    assert sandbox.client.list_repo_secrets(seeded.repo) == []
    _assert_no_sandbox_secrets(sandbox)
    _assert_f5_1_comment(sandbox, seeded.repo, seeded.pr_number, facts)
