"""Set T sandbox runner-matrix driver for AC-N5.1 (CON-56 slice 3).

Runs the AC-F5.1 fixture once on each supported Ubuntu runner and compares the JSON
reports and posted comment bodies byte for byte. The workflow bytes are identical on every
runner (``runs-on: ${{ vars.CD_E2E_RUNNER }}``) and each fresh fixture repo sets that
Actions variable to its runner, so the seeded trees and base/head commit SHAs are identical
across runners. Each runner gets its own PR so the sticky comment write cannot race another
runner. Live only; skipped without T-038.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from e2e.checks import (
    all_logs,
    download_artifact_file,
    run_fixture,
    warning_for,
)
from e2e.plans import f5_1_plan
from e2e.sandbox import Sandbox
from e2e.templates import MATRIX_RUNNER_VARIABLE, render_artifact_action_workflow

pytestmark = pytest.mark.e2e_live
_ARTIFACT = "cd-e2e-report"


def test_ac_n5_1_runner_matrix_byte_identical(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-N5.1: F5.1 passes on all four runners; JSON and comment bytes match."""
    sandbox = live_sandbox
    reports: dict[str, bytes] = {}
    comments: dict[str, str] = {}
    base_shas: set[str] = set()
    head_shas: set[str] = set()
    shared_workflow = render_artifact_action_workflow(
        action_repo=sandbox.config.action_repo,
        action_ref=sandbox.config.action_ref,
        runner_variable=MATRIX_RUNNER_VARIABLE,
        artifact_name=_ARTIFACT,
    )
    for index, runner in enumerate(sandbox.config.matrix_runners):
        slug = f"n5-1-{runner.replace('.', '-')}"
        plan = f5_1_plan(tmp_path / f"plan-{index}")
        seeded, run = run_fixture(
            sandbox,
            plan,
            workflow_text=shared_workflow,
            slug=slug,
            variables={MATRIX_RUNNER_VARIABLE: runner},
        )
        base_shas.add(seeded.base_sha)
        head_shas.add(seeded.head_sha)
        assert run.succeeded, f"{runner} run {run.html_url} concluded {run.conclusion!r}"
        logs = all_logs(sandbox, seeded.repo, run.id)
        assert "Internal error" not in logs and "Traceback" not in logs
        sticky = sandbox.sticky(seeded.repo, seeded.pr_number)
        assert len(sticky) == 1, f"{runner}: expected one sticky comment, got {len(sticky)}"
        body = str(sticky[0].get("body", ""))
        assert "Before this PR: 3 of 40" in body
        assert "After this PR:  0 of 40" in body
        assert "Use requests for HTTP calls" in body
        note = warning_for(
            sandbox.annotations(seeded.repo, run.id),
            path="AGENTS.md",
            line=9,
            text="Use requests for HTTP calls",
        )
        assert note is not None, f"{runner}: missing the F5.1 warning annotation"
        report = download_artifact_file(
            sandbox,
            seeded.repo,
            run.id,
            _ARTIFACT,
            "report.json",
            tmp_path / f"download-{index}",
        )
        parsed = json.loads(report.decode("utf-8"))
        assert parsed["counts"]["stale"] == 1
        assert parsed["counts"]["new_stale"] == 1
        reports[runner] = report
        comments[runner] = body

    assert set(reports) == set(sandbox.config.matrix_runners)
    assert len(base_shas) == 1 and len(head_shas) == 1, (
        "fixture commits must be identical across runners; "
        f"base SHAs={sorted(base_shas)!r} head SHAs={sorted(head_shas)!r}"
    )
    differing_reports = [
        runner for runner, report in reports.items() if report != reports[next(iter(reports))]
    ]
    assert differing_reports == [], f"JSON reports differ across runners: {differing_reports}"
    differing_comments = [
        runner for runner, body in comments.items() if body != comments[next(iter(comments))]
    ]
    assert differing_comments == [], f"comment bodies differ across runners: {differing_comments}"
