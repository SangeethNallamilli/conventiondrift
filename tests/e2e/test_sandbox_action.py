"""Set T sandbox Action drivers (CON-56 slice 2).

Every test here is live-only and skipped by ``conftest.py`` unless the CON-28/T-038 sandbox
is explicitly configured. Each assertion reads a real workflow run, PR comment, check-run
annotation, step summary, output or code-scanning analysis; none is satisfied by a skip.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from e2e.parsers import Annotation, RunSummary, matching_code_scanning_analyses
from e2e.plans import FixturePlan, f5_1_plan, f5_2_plan, second_push_files
from e2e.sandbox import Sandbox, SeededFixture, parse_action_markers
from e2e.templates import (
    MIN_PERMISSIONS,
    parse_workflow_permissions,
    render_action_workflow,
    render_appendix_a_workflow,
    render_shallow_workflow,
)

pytestmark = pytest.mark.e2e_live
_WORKFLOW = "conventiondrift.yml"


def _run_fixture(
    sandbox: Sandbox,
    plan: FixturePlan,
    *,
    workflow_text: str,
    slug: str,
    existing_repo: str | None = None,
    draft: bool = False,
    extra_files: dict[str, bytes | str] | None = None,
) -> tuple[SeededFixture, RunSummary]:
    excluded = sandbox.run_ids(existing_repo) if existing_repo is not None else set()
    seeded = sandbox.seed_fixture(
        plan,
        workflow_text=workflow_text,
        workflow_name=_WORKFLOW,
        extra_files=extra_files,
        existing_repo=existing_repo,
        slug=slug,
        draft=draft,
    )
    run = sandbox.wait_for_new_pr_run(
        seeded.repo,
        seeded.head_sha,
        exclude_ids=tuple(sorted(excluded)),
        workflow_path_suffix=_WORKFLOW,
    )
    return seeded, run


def _assert_sticky_body(
    sandbox: Sandbox, seeded: SeededFixture, expected_after: str
) -> dict[str, Any]:
    comments = sandbox.all_comments(seeded.repo, seeded.pr_number)
    sticky = sandbox.sticky(seeded.repo, seeded.pr_number)
    assert len(comments) == 1, f"expected exactly one comment, found {len(comments)}"
    assert len(sticky) == 1, "expected exactly one conventiondrift sticky comment"
    body = str(sticky[0].get("body", ""))
    assert "AGENTS.md line 9" in body
    assert "Use requests for HTTP calls" in body
    assert "Before this PR: 3 of 40" in body
    assert expected_after in body
    assert "src/api/client.py" in body
    return sticky[0]


def _assert_warning_annotation(annotations: list[Annotation], facts: dict[str, Any]) -> None:
    matching = [
        note
        for note in annotations
        if note.path == facts["rule_file"]
        and note.start_line == facts["rule_line"]
        and note.level == "warning"
        and facts["rule_text"] in note.message
    ]
    assert matching, (
        f"no warning annotation at {facts['rule_file']}:{facts['rule_line']} with "
        f"{facts['rule_text']!r}; saw {annotations!r}"
    )


def _markers_from_run(
    sandbox: Sandbox, repo: str, run_id: int
) -> list[tuple[str, str | None, dict[str, str], str]]:
    found = []
    for job, log in sandbox.job_logs(repo, run_id):
        outcome, outputs, summary = parse_action_markers(log)
        found.append((job.name, outcome, outputs, summary))
    return found


# --------------------------------------------------------------------------- AC-F5.1


def test_ac_f5_1_case1_live(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-F5.1: one comment with AGENTS.md line 9, rule text, 3 of 40 -> 0 of 40, client.py."""
    sandbox = live_sandbox
    plan = f5_1_plan(tmp_path)
    workflow = render_action_workflow(
        action_repo=sandbox.config.action_repo, action_ref=sandbox.config.action_ref
    )
    seeded, run = _run_fixture(sandbox, plan, workflow_text=workflow, slug="f5-1")
    assert run.succeeded, f"run {run.html_url} concluded {run.conclusion!r}"
    facts = dict(plan.facts)
    _assert_sticky_body(sandbox, seeded, "After this PR:  0 of 40")
    _assert_warning_annotation(sandbox.annotations(seeded.repo, run.id), facts)


# --------------------------------------------------------------------------- AC-F6.2


def test_ac_f6_2_second_push_live(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-F6.2: second push updates the same comment ID; still exactly one comment."""
    sandbox = live_sandbox
    plan = f5_1_plan(tmp_path)
    workflow = render_action_workflow(
        action_repo=sandbox.config.action_repo, action_ref=sandbox.config.action_ref
    )
    seeded, first_run = _run_fixture(sandbox, plan, workflow_text=workflow, slug="f6-2")
    assert first_run.succeeded, f"first run {first_run.html_url} concluded {first_run.conclusion!r}"
    first_comment = _assert_sticky_body(sandbox, seeded, "After this PR:  0 of 40")
    first_id = first_comment["id"]
    first_body = str(first_comment["body"])

    message, files = second_push_files(plan)
    files[f".github/workflows/{_WORKFLOW}"] = workflow.encode("utf-8")
    head = plan.commit(plan.head_key)
    new_head = sandbox.push_files(
        seeded.repo,
        seeded.head_branch,
        seeded.head_sha,
        files,
        message,
        author={
            "name": head.author_name,
            "email": head.author_email,
            "date": head.author_date,
        },
        committer={
            "name": head.committer_name,
            "email": head.committer_email,
            "date": head.committer_date,
        },
    )
    second_run = sandbox.wait_for_new_pr_run(
        seeded.repo,
        new_head,
        exclude_ids=(first_run.id,),
        workflow_path_suffix=_WORKFLOW,
    )
    assert second_run.succeeded, (
        f"second-push run {second_run.html_url} concluded {second_run.conclusion!r}"
    )
    second_comment = _assert_sticky_body(sandbox, seeded, "After this PR:  1 of 40")
    assert second_comment["id"] == first_id, "the sticky comment ID must not change on second push"
    assert str(second_comment["body"]) != first_body, "comment body must reflect the second push"


# --------------------------------------------------------------------------- AC-F6.8


def test_ac_f6_8_annotation_live(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-F6.8: warning annotation at AGENTS.md line 9 (F5.1) and line 12 (F5.2)."""
    sandbox = live_sandbox
    action_repo, action_ref = sandbox.config.action_repo, sandbox.config.action_ref
    workflow = render_action_workflow(action_repo=action_repo, action_ref=action_ref)
    for name, plan_factory, slug in (
        ("f5_1", f5_1_plan, "f6-8-f51"),
        ("f5_2", f5_2_plan, "f6-8-f52"),
    ):
        plan = plan_factory(tmp_path / name)
        seeded, run = _run_fixture(sandbox, plan, workflow_text=workflow, slug=slug)
        assert run.succeeded, f"{name} run {run.html_url} concluded {run.conclusion!r}"
        _assert_warning_annotation(sandbox.annotations(seeded.repo, run.id), dict(plan.facts))


# --------------------------------------------------------------------------- AC-F6.11


def test_ac_f6_11_code_scanning_accepts_sarif(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-F6.11: the 7.10 workflow's SARIF upload is accepted by GitHub code scanning."""
    sandbox = live_sandbox
    plan = f5_1_plan(tmp_path)
    workflow = render_appendix_a_workflow(sandbox.config.action_repo, sandbox.config.action_ref)
    seeded, run = _run_fixture(
        sandbox, plan, workflow_text=workflow, slug="f6-11", existing_repo=sandbox.config.main_repo
    )
    assert run.succeeded, f"run {run.html_url} concluded {run.conclusion!r}"
    _assert_sticky_body(sandbox, seeded, "After this PR:  0 of 40")
    pr = sandbox.client.get_pull_request(seeded.repo, seeded.pr_number)
    raw_merge_sha = pr.get("merge_commit_sha")
    merge_sha = raw_merge_sha if isinstance(raw_merge_sha, str) and raw_merge_sha else None
    expected_ref = f"refs/pull/{seeded.pr_number}/merge"
    analyses = sandbox.client.list_code_scanning_analyses(seeded.repo, pr=seeded.pr_number)
    matching = matching_code_scanning_analyses(
        analyses, merge_commit_sha=merge_sha, pr_number=seeded.pr_number
    )
    assert matching, (
        "GitHub code scanning has no conventiondrift analysis for PR "
        f"#{seeded.pr_number} at merge commit {merge_sha!r} or ref {expected_ref}; "
        f"analyses={analyses!r}"
    )


# --------------------------------------------------------------------------- AC-N3.4


def test_ac_n3_4_minimum_permissions_full_f5_1(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-N3.4: minimum permissions still give comment, annotation, summary, SARIF and outputs."""
    sandbox = live_sandbox
    workflow = render_action_workflow(
        action_repo=sandbox.config.action_repo,
        action_ref=sandbox.config.action_ref,
        permissions=MIN_PERMISSIONS,
    )
    assert parse_workflow_permissions(workflow) == dict(MIN_PERMISSIONS)
    plan = f5_1_plan(tmp_path)
    seeded, run = _run_fixture(
        sandbox, plan, workflow_text=workflow, slug="n3-4", existing_repo=sandbox.config.main_repo
    )
    assert run.succeeded, f"run {run.html_url} concluded {run.conclusion!r}"
    facts = dict(plan.facts)
    _assert_sticky_body(sandbox, seeded, "After this PR:  0 of 40")
    _assert_warning_annotation(sandbox.annotations(seeded.repo, run.id), facts)

    marked = _markers_from_run(sandbox, seeded.repo, run.id)
    assert marked, "no jobs found on the workflow run"
    name, outcome, outputs, summary = marked[0]
    assert outcome == "success", f"Action step outcome was {outcome!r} in job {name}"
    assert set(outputs) >= {"stale-count", "new-stale-count", "report-path", "sarif-path"}
    assert outputs["stale-count"] == "1" and outputs["new-stale-count"] == "1"
    assert outputs["report-path"] and outputs["sarif-path"]
    assert facts["rule_text"] in summary and "AGENTS.md" in summary

    analyses = sandbox.client.list_code_scanning_analyses(seeded.repo, pr=seeded.pr_number)
    assert any(
        str((item.get("tool") or {}).get("name", "")).casefold() == "conventiondrift"
        for item in analyses
    ), f"SARIF analysis missing for PR #{seeded.pr_number}"


# --------------------------------------------------------------------------- AC-E.22


def test_ac_e_22_rerun_twice_live(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-E.22: re-running the same workflow run twice leaves one comment with unchanged body."""
    sandbox = live_sandbox
    plan = f5_1_plan(tmp_path)
    workflow = render_action_workflow(
        action_repo=sandbox.config.action_repo, action_ref=sandbox.config.action_ref
    )
    seeded, run = _run_fixture(sandbox, plan, workflow_text=workflow, slug="e-22")
    assert run.succeeded, f"run {run.html_url} concluded {run.conclusion!r}"
    original = _assert_sticky_body(sandbox, seeded, "After this PR:  0 of 40")
    original_id, original_body = original["id"], str(original["body"])
    attempt = run.run_attempt
    for rerun_number in (1, 2):
        sandbox.client.rerun_workflow(seeded.repo, run.id)
        rerun = sandbox.wait_for_run(seeded.repo, run.id, min_attempt=attempt + 1)
        assert rerun.succeeded, (
            f"rerun {rerun_number} of {rerun.html_url} concluded {rerun.conclusion!r}"
        )
        after = _assert_sticky_body(sandbox, seeded, "After this PR:  0 of 40")
        assert after["id"] == original_id, f"comment ID changed after rerun {rerun_number}"
        assert str(after["body"]) == original_body, (
            f"comment body changed after rerun {rerun_number}"
        )
        attempt = rerun.run_attempt


# --------------------------------------------------------------------------- AC-E.23


def test_ac_e_23_draft_pr_live(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-E.23: a draft PR with a case 1 finding gets the comment."""
    sandbox = live_sandbox
    plan = f5_1_plan(tmp_path)
    workflow = render_action_workflow(
        action_repo=sandbox.config.action_repo, action_ref=sandbox.config.action_ref
    )
    seeded, run = _run_fixture(sandbox, plan, workflow_text=workflow, slug="e-23", draft=True)
    pr = sandbox.client.get_pull_request(seeded.repo, seeded.pr_number)
    assert pr.get("draft") is True, "the fixture PR was not created as a draft"
    assert run.succeeded, f"draft PR run {run.html_url} concluded {run.conclusion!r}"
    _assert_sticky_body(sandbox, seeded, "After this PR:  0 of 40")


# --------------------------------------------------------------------------- AC-F4.11

_ANALYZED = re.compile(r"Analyzed `([0-9a-f]{40})` \((PR head|checked-out commit)\)\.")


def test_ac_f4_11_fetch_depth_1(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-F4.11: fetch-depth 1 gives a head-only report in every fail-on mode with no writes."""
    sandbox = live_sandbox
    plan = f5_1_plan(tmp_path)
    workflow = render_shallow_workflow(
        action_repo=sandbox.config.action_repo, action_ref=sandbox.config.action_ref
    )
    seeded, run = _run_fixture(sandbox, plan, workflow_text=workflow, slug="f4-11")
    assert run.succeeded, f"shallow run {run.html_url} concluded {run.conclusion!r}"
    jobs = sandbox.jobs(seeded.repo, run.id)
    assert len(jobs) == 3 and all(job.succeeded for job in jobs), (
        f"every fail-on mode must succeed in head-only mode; jobs={jobs!r}"
    )
    assert sandbox.all_comments(seeded.repo, seeded.pr_number) == [], (
        "head-only mode must not post a PR comment"
    )
    assert sandbox.annotations(seeded.repo, run.id) == [], (
        "head-only mode must not emit annotations"
    )
    pr = sandbox.client.get_pull_request(seeded.repo, seeded.pr_number)
    merge_sha = pr.get("merge_commit_sha")
    for job, log in sandbox.job_logs(seeded.repo, run.id):
        outcome, _outputs, summary = parse_action_markers(log)
        assert outcome == "success", f"{job.name}: Action outcome {outcome!r}"
        assert "Head-only report" in summary, f"{job.name}: no head-only heading"
        assert "fetch-depth: 0" in summary, f"{job.name}: missing fetch-depth hint"
        assert "No before/after comparison was made." in summary, (
            f"{job.name}: missing no-comparison statement"
        )
        assert "recent not available" in summary.lower(), (
            f"{job.name}: recent adherence not unavailable"
        )
        analyzed = _ANALYZED.search(summary)
        assert analyzed is not None, f"{job.name}: analyzed commit SHA/kind not named"
        assert analyzed.group(1) in {seeded.head_sha, merge_sha}, (
            f"{job.name}: analyzed SHA is neither the PR head nor the checked-out merge commit"
        )
        expected_kind = "PR head" if analyzed.group(1) == seeded.head_sha else "checked-out commit"
        assert analyzed.group(2) == expected_kind, f"{job.name}: wrong analyzed commit kind"
