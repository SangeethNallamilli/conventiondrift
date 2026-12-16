"""Set T sandbox bot-author drivers for AC-E.24 (CON-56 slice 3).

Same-repo PRs opened by a non-Dependabot App bot can comment with a write token;
Dependabot PRs are always read-only (no comment write) while summary, annotations and
SARIF still report the finding. Live only; skipped without the CON-28/T-038 sandbox.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from e2e.checks import (
    DEPENDABOT_READ_ONLY_LINE,
    action_markers,
    all_logs,
    download_artifact_containing,
    require_repo,
    run_fixture,
    skip_missing_resource,
    warning_for,
)
from e2e.parsers import RunSummary
from e2e.plans import f5_1_plan
from e2e.sandbox import Sandbox
from e2e.security import extract_json_marker, sarif_result_messages
from e2e.templates import render_action_workflow

pytestmark = pytest.mark.e2e_live
_OUTPUT_KEYS = {"stale-count", "new-stale-count", "report-path", "sarif-path"}
DEPENDABOT = "dependabot[bot]"


def test_ac_e_24_app_bot_pr_write_token(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-E.24: a same-repo App-bot PR with a write token posts the comment."""
    sandbox = live_sandbox
    bot_token = sandbox.config.bot_token
    if not bot_token:
        skip_missing_resource("CD_E2E_BOT_TOKEN is required to open the App-bot pull request")
    repo = sandbox.config.bot_repo
    require_repo(sandbox, repo, what="bot sandbox repository")
    bot_client = sandbox.client_for_token(bot_token)
    workflow = render_action_workflow(
        action_repo=sandbox.config.action_repo,
        action_ref=sandbox.config.action_ref,
    )
    plan = f5_1_plan(tmp_path)
    seeded, run = run_fixture(
        sandbox,
        plan,
        workflow_text=workflow,
        slug="e24-app-bot",
        existing_repo=repo,
        pr_client=bot_client,
    )
    assert run.succeeded, f"App-bot run {run.html_url} concluded {run.conclusion!r}"
    pr = sandbox.client.get_pull_request(repo, seeded.pr_number)
    author = pr.get("user") or {}
    assert author.get("login") == sandbox.config.bot_login, (
        f"PR author is {author.get('login')!r}, expected App bot {sandbox.config.bot_login!r}"
    )
    assert author.get("type") == "Bot" and author.get("login") != DEPENDABOT
    sticky = sandbox.sticky(repo, seeded.pr_number)
    assert len(sticky) == 1, f"App-bot PR must post one sticky comment, got {len(sticky)}"
    assert "Use requests for HTTP calls" in str(sticky[0].get("body", ""))
    note = warning_for(
        sandbox.annotations(repo, run.id),
        path="AGENTS.md",
        line=9,
        text="Use requests for HTTP calls",
    )
    assert note is not None
    logs = all_logs(sandbox, repo, run.id)
    assert "Internal error" not in logs


def _find_dependabot_pr(sandbox: Sandbox, repo: str) -> dict[str, Any]:
    candidates = [
        pr
        for pr in sandbox.client.list_pull_requests(repo, state="open")
        if (pr.get("user") or {}).get("login") == DEPENDABOT
        and (pr.get("user") or {}).get("type") == "Bot"
    ]
    if not candidates:
        skip_missing_resource(
            f"no open Dependabot pull request is available in {repo!r} (T-038 resource)"
        )
    candidates.sort(key=lambda pr: int(pr.get("number", 0)), reverse=True)
    return candidates[0]


def _dependabot_run(sandbox: Sandbox, repo: str, number: int, head_sha: str) -> RunSummary:
    raw_runs = sandbox.client.list_repository_runs(repo, head_sha=head_sha, event="pull_request")
    matching = [
        raw
        for raw in raw_runs
        if str(raw.get("path", "")).endswith("/conventiondrift.yml")
        and raw.get("status") is not None
    ]
    if not matching:
        skip_missing_resource(
            f"Dependabot PR #{number} has no conventiondrift pull_request run (T-038 resource)"
        )
    raw = max(matching, key=lambda item: int(item.get("id", 0)))
    return sandbox.wait_for_run(repo, int(raw["id"]))


def test_ac_e_24_dependabot_read_only(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-E.24: Dependabot is read-only even with a write workflow; summary/SARIF report."""
    sandbox = live_sandbox
    repo = sandbox.config.bot_repo
    require_repo(sandbox, repo, what="Dependabot sandbox repository")
    pr = _find_dependabot_pr(sandbox, repo)
    number = int(pr["number"])
    head_sha = str((pr.get("head") or {}).get("sha") or "")
    assert len(head_sha) == 40, "Dependabot PR response has no head SHA"
    run = _dependabot_run(sandbox, repo, number, head_sha)
    assert run.succeeded, f"Dependabot run {run.html_url} concluded {run.conclusion!r}"
    logs = all_logs(sandbox, repo, run.id)
    assert "Internal error" not in logs and "Traceback" not in logs

    assert sandbox.sticky(repo, number) == [], (
        "Dependabot run must not create or update a conventiondrift sticky comment"
    )
    rows = action_markers(sandbox, repo, run.id)
    assert len(rows) == 1 and rows[0].outcome == "success"
    outputs = rows[0].outputs
    assert set(outputs) == _OUTPUT_KEYS
    assert outputs["sarif-path"].endswith("results.sarif")
    summary = rows[0].summary
    assert DEPENDABOT_READ_ONLY_LINE in summary, (
        "summary must state why the Dependabot run is read-only"
    )
    assert "Internal error" not in summary
    marker = extract_json_marker(logs, "CD_E2E_OUTPUTS_BEGIN", "CD_E2E_OUTPUTS_END")
    assert marker == outputs

    annotations = sandbox.annotations(repo, run.id)
    warnings = [note for note in annotations if note.level == "warning"]
    if not warnings or outputs["new-stale-count"] == "0":
        skip_missing_resource(
            f"Dependabot PR #{number} in {repo!r} has no conventiondrift finding "
            "for the summary/SARIF assertions (T-038 fixture resource)"
        )
    assert outputs["new-stale-count"].isdigit() and int(outputs["new-stale-count"]) >= 1
    assert any(note.message in summary for note in warnings), (
        "the read-only Dependabot summary dropped its finding annotation text"
    )
    sarif_bytes = download_artifact_containing(
        sandbox,
        repo,
        run.id,
        "results.sarif",
        tmp_path,
        preferred=("conventiondrift-artifacts", "cd-e2e-artifacts"),
    )
    messages = sarif_result_messages(sarif_bytes)
    assert messages, "Dependabot run's results.sarif artifact has no result messages"
    assert any(
        note.message and note.message in message for note in warnings for message in messages
    ), "Dependabot results.sarif does not report the finding shown in the summary"
