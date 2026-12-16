"""Set T sandbox egress drivers: AC-F2.1, AC-N3.2 and AC-R.7 (CON-56 slice 2).

The egress fixture repository carries a wrapper (``tools/egress_audit.py.txt``) that runs the
Action entry in-process behind a Python socket audit, once in ``open`` mode and once in
``blocked`` mode, and uploads one JSON result per mode. These tests parse that real artifact;
without the CON-28/T-038 sandbox they are skipped by ``conftest.py``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from e2e.parsers import EgressLog, non_allowed_destinations, parse_egress_log
from e2e.plans import f5_1_plan
from e2e.sandbox import Sandbox
from e2e.templates import egress_audit_script, render_egress_workflow

pytestmark = pytest.mark.e2e_live
_EGRESS_WORKFLOW = "egress-audit.yml"


def _download_results(sandbox: Sandbox, repo: str, run_id: int, tmp_path: Path) -> dict[str, Any]:
    artifacts = sandbox.client.list_run_artifacts(repo, run_id)
    results: dict[str, Any] = {}
    for artifact in artifacts:
        name = str(artifact.get("name", ""))
        if not name.startswith("egress-audit-"):
            continue
        mode = name.removeprefix("egress-audit-")
        dest = tmp_path / "artifacts" / name
        files = sandbox.client.download_artifact(repo, run_id, artifact, dest)
        target = next((path for path in files if path.name == "egress-result.json"), None)
        if target is None:
            raise AssertionError(f"artifact {name} has no egress-result.json; files={files!r}")
        results[mode] = json.loads(target.read_text(encoding="utf-8"))
    return results


def _run_egress_fixture(sandbox: Sandbox, tmp_path: Path) -> tuple[str, int, dict[str, Any]]:
    plan = f5_1_plan(tmp_path / "plan")
    workflow = render_egress_workflow(
        action_repo=sandbox.config.action_repo, action_ref=sandbox.config.action_ref
    )
    seeded = sandbox.seed_fixture(
        plan,
        workflow_text=workflow,
        workflow_name=_EGRESS_WORKFLOW,
        extra_files={"tools/egress_audit.py.txt": egress_audit_script()},
        slug="egress",
    )
    run = sandbox.wait_for_new_pr_run(
        seeded.repo, seeded.head_sha, workflow_path_suffix=_EGRESS_WORKFLOW
    )
    assert run.succeeded, f"egress run {run.html_url} concluded {run.conclusion!r}"
    results = _download_results(sandbox, seeded.repo, run.id, tmp_path)
    assert set(results) == {"open", "blocked"}, (
        f"expected open and blocked artifacts, got {sorted(results)}"
    )
    comments = sandbox.sticky(seeded.repo, seeded.pr_number)
    assert len(comments) == 1, "the egress Action run must still post exactly one sticky comment"
    assert "Use requests for HTTP calls" in str(comments[0].get("body", ""))
    return seeded.repo, run.id, results


def _log(result: dict[str, Any]) -> EgressLog:
    return parse_egress_log(result)


# --------------------------------------------------------------------------- AC-F2.1


def test_ac_f2_1_action_blocked_mode(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-F2.1: blocked non-GitHub egress gives the same Action results as open mode."""
    sandbox = live_sandbox
    _repo, _run_id, results = _run_egress_fixture(sandbox, tmp_path)
    open_result, blocked_result = results["open"], results["blocked"]
    assert open_result.get("exit_code") == 0, f"open mode exited {open_result.get('exit_code')!r}"
    assert blocked_result.get("exit_code") == 0, (
        f"blocked mode exited {blocked_result.get('exit_code')!r}"
    )
    open_outputs = open_result.get("outputs") or {}
    blocked_outputs = blocked_result.get("outputs") or {}
    for key in ("stale-count", "new-stale-count"):
        assert open_outputs.get(key) == blocked_outputs.get(key), (
            f"{key} differs between open and blocked: {open_outputs.get(key)!r} vs "
            f"{blocked_outputs.get(key)!r}"
        )
    assert open_outputs.get("stale-count") == "1"
    assert open_result.get("summary") == blocked_result.get("summary"), (
        "the step summary differs between open and blocked egress modes"
    )
    assert open_result.get("summary"), "the step summary is empty"
    blocked_log = _log(blocked_result)
    assert blocked_log.blocked_attempts == (), (
        f"blocked mode attempted non-GitHub egress: {blocked_log.blocked_attempts!r}"
    )
    assert non_allowed_destinations(blocked_log, sandbox.config.allowed_hosts) == []
    open_log = _log(open_result)
    assert non_allowed_destinations(open_log, sandbox.config.allowed_hosts) == []


# --------------------------------------------------------------------------- AC-N3.2


def test_ac_n3_2_action_egress_log(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-N3.2: the Action's egress log contains only the GitHub API host."""
    sandbox = live_sandbox
    _repo, _run_id, results = _run_egress_fixture(sandbox, tmp_path)
    for mode in ("open", "blocked"):
        result = results[mode]
        assert result.get("exit_code") == 0, f"{mode} mode exited {result.get('exit_code')!r}"
        log = _log(result)
        unexpected = non_allowed_destinations(log, sandbox.config.allowed_hosts)
        assert unexpected == [], (
            f"{mode} mode contacted hosts outside the allow-list: {unexpected!r}"
        )
        assert log.destinations, f"{mode} mode recorded no destinations at all"
        assert log.blocked_attempts == (), (
            f"{mode} mode had blocked attempts: {log.blocked_attempts!r}"
        )


# --------------------------------------------------------------------------- AC-R.7


def test_ac_r_7_egress_log(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-R.7: network logging across both modes shows no destination beyond AC-N3.2."""
    sandbox = live_sandbox
    _repo, _run_id, results = _run_egress_fixture(sandbox, tmp_path)
    seen: list[str] = []
    for mode in ("open", "blocked"):
        result = results[mode]
        assert result.get("exit_code") == 0, f"{mode} mode exited {result.get('exit_code')!r}"
        log = _log(result)
        unexpected = non_allowed_destinations(log, sandbox.config.allowed_hosts)
        assert unexpected == [], f"{mode} mode shows data to hosts beyond AC-N3.2: {unexpected!r}"
        assert log.blocked_attempts == (), (
            f"{mode} mode had blocked attempts: {log.blocked_attempts!r}"
        )
        seen.extend(destination.host for destination in log.destinations)
    assert seen, "no outbound destinations were logged in either mode"
