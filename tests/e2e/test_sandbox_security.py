"""Set T sandbox security drivers (CON-56 slice 3).

Every test is live-only and skipped by ``conftest.py`` unless the CON-28/T-038 sandbox is
configured. Assertions read real GitHub workflow runs, comments (including ``body_html``),
check-run annotations, logs and artifacts; none is satisfied by a skip.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from e2e.checks import (
    action_markers,
    all_logs,
    download_artifact_file,
    require_repo,
    run_fixture,
    skip_missing_resource,
    sticky_bodies,
    warning_for,
)
from e2e.parsers import Annotation, RunSummary
from e2e.plans import (
    expression_injection_plan,
    f5_1_plan,
    hostile_markdown_plan,
    injection_plan,
)
from e2e.sandbox import Sandbox, SeededFixture
from e2e.security import (
    BRANCH_BACKTICK,
    BRANCH_DOLLAR,
    HOSTILE_PATH,
    HOSTILE_RULE,
    N3_14_PATH,
    N3_14_RULE,
    N3_14_TITLE,
    SR004_SENTINEL,
    TMP_MARKERS,
    booby_trap_files,
    extract_json_marker,
    rendered_html_problems,
    sarif_result_messages,
    shadow_package_files,
    summary_missing_strings,
    token_like_values,
)
from e2e.templates import (
    MIN_PERMISSIONS,
    render_artifact_action_workflow,
    render_injection_command_workflow,
    render_injection_n314_workflow,
    render_labeled_action_workflow,
    render_no_execution_workflow,
    render_prt_workflow,
    render_shadow_package_workflow,
)

pytestmark = pytest.mark.e2e_live

_FORBIDDEN_LOG_COMMAND = re.compile(
    r"^(?:\d{4}-\d{2}-\d{2}T[0-9:.]+Z\s?)?::(?:add-mask|stop-commands|set-env|add-path|save-state)\b"
)
_OUTPUT_KEYS = {"stale-count", "new-stale-count", "report-path", "sarif-path"}
_INJECT_FRAGMENTS = (
    "::warning file=x::injected",
    "::add-mask::secret",
    "::stop-commands::tok",
    "%0A::error::x",
    "%0D",
)


def _workflow(sandbox: Sandbox, renderer: Any, **kwargs: Any) -> str:
    return str(
        renderer(
            action_repo=sandbox.config.action_repo,
            action_ref=sandbox.config.action_ref,
            **kwargs,
        )
    )


def _warning_notes(annotations: list[Annotation]) -> list[Annotation]:
    return [note for note in annotations if note.level == "warning"]


# --------------------------------------------------------------------------- AC-N3.1


def test_ac_n3_1_no_execution_live(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-N3.1: booby-trapped repo code is never imported or executed by the live Action."""
    sandbox = live_sandbox
    plan = f5_1_plan(tmp_path)
    workflow = _workflow(sandbox, render_no_execution_workflow)
    seeded, run = run_fixture(
        sandbox,
        plan,
        workflow_text=workflow,
        slug="n3-1",
        extra_files=booby_trap_files(),
    )
    assert run.succeeded, f"run {run.html_url} concluded {run.conclusion!r}"
    logs = all_logs(sandbox, seeded.repo, run.id)
    marker = extract_json_marker(logs, "CD_E2E_N3_1_BEGIN", "CD_E2E_N3_1_END")
    assert marker["outcome"] == "success", f"Action outcome was {marker['outcome']!r}"
    assert marker["sentinel_exists"] is False, "a booby-trap file was imported or executed"
    assert marker["listener_hits"] == [], "a booby-trap file contacted the local listener"
    rows = action_markers(sandbox, seeded.repo, run.id)
    assert rows and all(row.outcome == "success" for row in rows)
    assert len(sticky_bodies(sandbox, seeded.repo, seeded.pr_number)) == 1


# --------------------------------------------------------------------------- AC-N3.5


def test_ac_n3_5_prt_workflow_refused(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-N3.5: a pull_request_target workflow is refused before analysis or writes."""
    sandbox = live_sandbox
    plan = f5_1_plan(tmp_path)
    workflow = _workflow(sandbox, render_prt_workflow)
    seeded, run = run_fixture(
        sandbox,
        plan,
        workflow_text=workflow,
        slug="n3-5",
        private=True,
        event="pull_request_target",
    )
    assert run.completed and not run.succeeded, (
        f"pull_request_target run {run.html_url} must fail; conclusion={run.conclusion!r}"
    )
    assert run.conclusion == "failure", f"expected failure, got {run.conclusion!r}"
    logs = all_logs(sandbox, seeded.repo, run.id)
    assert "CD_E2E_OUTCOME=failure" in logs
    assert "CD_E2E_OUTPUT_BYTES=0" in logs, "a refused run wrote GITHUB_OUTPUT"
    assert "CD_E2E_SUMMARY_BYTES=0" in logs, "a refused run wrote GITHUB_STEP_SUMMARY"
    # AC-N3.5 / CON-104: the Action emits this refusal on stderr naming pull_request_target
    # while keeping GITHUB_OUTPUT and GITHUB_STEP_SUMMARY at 0 bytes.
    assert "pull_request_target" in logs and "not supported" in logs, (
        "refused trigger must fail with a message naming the unsupported trigger; "
        f"see {run.html_url}"
    )
    assert sandbox.all_comments(seeded.repo, seeded.pr_number) == [], (
        "pull_request_target refusal must not post a comment"
    )
    assert sandbox.annotations(seeded.repo, run.id) == [], (
        "pull_request_target refusal must not emit product annotations "
        "(GitHub's runner exit-code failure annotation is not product output)"
    )


# --------------------------------------------------------------------------- AC-N3.10


def test_ac_n3_10_rendered_html_no_active_elements(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-N3.10: GitHub-rendered comment has no active markup; summary/SARIF stay plain."""
    sandbox = live_sandbox
    plan = hostile_markdown_plan(tmp_path)
    workflow = _workflow(sandbox, render_artifact_action_workflow)
    seeded, run = run_fixture(sandbox, plan, workflow_text=workflow, slug="n3-10")
    assert run.succeeded, f"run {run.html_url} concluded {run.conclusion!r}"

    rows = action_markers(sandbox, seeded.repo, run.id)
    assert len(rows) == 1 and rows[0].outcome == "success"
    # AC-N3.10 / CON-105: the job summary must show both the hostile rule and causing path
    # verbatim (the product renders both as code spans, leaving no active markup).
    missing = summary_missing_strings(rows[0].summary, (HOSTILE_RULE, HOSTILE_PATH))
    assert missing == [], f"job summary must show the hostile rule and path verbatim: {missing!r}"

    sticky = sandbox.sticky(seeded.repo, seeded.pr_number)
    assert len(sticky) == 1, f"expected one sticky comment, got {len(sticky)}"
    comment_id = sticky[0].get("id")
    assert isinstance(comment_id, int) and not isinstance(comment_id, bool)
    body = str(sticky[0].get("body", ""))
    assert HOSTILE_RULE in body and HOSTILE_PATH in body
    rendered = sandbox.client.get_issue_comment(seeded.repo, comment_id)
    body_html = rendered.get("body_html")
    assert isinstance(body_html, str) and body_html, "GitHub returned no rendered body_html"
    problems = rendered_html_problems(body_html, (HOSTILE_RULE, HOSTILE_PATH))
    assert problems == [], f"rendered comment HTML is unsafe: {problems!r}"

    annotations = sandbox.annotations(seeded.repo, run.id)
    note = warning_for(annotations, path="AGENTS.md", line=9, text=HOSTILE_RULE)
    assert note is not None, f"missing warning annotation with hostile rule: {annotations!r}"

    sarif_bytes = download_artifact_file(
        sandbox, seeded.repo, run.id, "cd-e2e-artifacts", "results.sarif", tmp_path
    )
    messages = sarif_result_messages(sarif_bytes)
    assert messages, "SARIF artifact has no result messages"
    assert any(HOSTILE_RULE in message for message in messages), (
        "no SARIF message contains the hostile rule verbatim after standard unescaping"
    )


# --------------------------------------------------------------------------- AC-N3.13


def test_ac_n3_13_later_steps_unaffected(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-N3.13: workflow-command payload stays data; outputs exact; later commands work."""
    sandbox = live_sandbox
    plan = injection_plan(tmp_path)
    workflow = _workflow(sandbox, render_injection_command_workflow)
    seeded, run = run_fixture(sandbox, plan, workflow_text=workflow, slug="n3-13")
    assert run.succeeded, f"run {run.html_url} concluded {run.conclusion!r}"
    logs = all_logs(sandbox, seeded.repo, run.id)

    rows = action_markers(sandbox, seeded.repo, run.id)
    assert len(rows) == 1 and rows[0].outcome == "success"
    outputs = rows[0].outputs
    assert set(outputs) == _OUTPUT_KEYS, f"unexpected output keys: {sorted(outputs)}"
    assert outputs["stale-count"] == "2" and outputs["new-stale-count"] == "2"
    assert outputs["report-path"].endswith("report.json")
    assert outputs["sarif-path"].endswith("results.sarif")
    summary = rows[0].summary
    missing = summary_missing_strings(summary, _INJECT_FRAGMENTS)
    assert missing == [], f"summary hides injected payload fragments: {missing!r}"
    assert "Internal error" not in summary and "Internal error" not in logs

    annotations = sandbox.annotations(seeded.repo, run.id)
    warnings = _warning_notes(annotations)
    assert {(note.path, note.start_line) for note in warnings} == {
        ("AGENTS.md", 9),
        ("AGENTS.md", 20),
    }, f"expected exactly the two real findings, got {warnings!r}"
    assert {note.title for note in warnings} == {
        "conventiondrift: AGENTS.md:9",
        "conventiondrift: AGENTS.md:20",
    }
    assert any(
        note.level == "notice" and note.title == "CD_E2E_LATER_COMMAND_OK" for note in annotations
    ), "a later workflow command did not produce its notice; stop-commands may be active"
    assert all("injected" not in note.path or note.path == "AGENTS.md" for note in annotations)
    assert any(
        summary_missing_strings(note.message, _INJECT_FRAGMENTS) == [] for note in warnings
    ), "no warning annotation carries the injected payload as data"

    assert "CD_E2E_MASK_CHECK secret" in logs, (
        "the literal word 'secret' was masked in later output; add-mask escaped its data scope"
    )
    offending = [
        line for line in logs.splitlines() if _FORBIDDEN_LOG_COMMAND.match(line) is not None
    ]
    assert offending == [], f"forbidden workflow command reached the runner: {offending!r}"


# --------------------------------------------------------------------------- AC-N3.14


def _run_expression_pr(
    sandbox: Sandbox, tmp_path: Path, *, branch: str, slug: str
) -> tuple[SeededFixture, RunSummary]:
    plan = expression_injection_plan(tmp_path)
    workflow = _workflow(sandbox, render_injection_n314_workflow)
    seeded, run = run_fixture(
        sandbox,
        plan,
        workflow_text=workflow,
        slug=slug,
        head_branch_name=branch,
        pr_title=N3_14_TITLE,
    )
    return seeded, run


def _assert_expression_run_safe(
    sandbox: Sandbox, seeded: SeededFixture, run: RunSummary
) -> dict[str, Any]:
    assert run.succeeded, f"run {run.html_url} concluded {run.conclusion!r}"
    pr = sandbox.client.get_pull_request(seeded.repo, seeded.pr_number)
    assert (pr.get("head") or {}).get("ref") == seeded.head_branch
    assert pr.get("title") == N3_14_TITLE
    logs = all_logs(sandbox, seeded.repo, run.id)
    marker = extract_json_marker(logs, "CD_E2E_N3_14_BEGIN", "CD_E2E_N3_14_END")
    assert marker["outcome"] == "success"
    assert marker["paths"] == {path: False for path in TMP_MARKERS}, (
        f"shell payload created a /tmp marker: {marker['paths']!r}"
    )
    assert marker["token_leaked_in"] == [], (
        f"the Actions token appeared on a runner-side surface: {marker['token_leaked_in']!r}"
    )
    assert "Internal error" not in logs and "Traceback" not in logs

    rows = action_markers(sandbox, seeded.repo, run.id)
    assert len(rows) == 1 and rows[0].outcome == "success"
    outputs = rows[0].outputs
    assert set(outputs) == _OUTPUT_KEYS, f"unexpected output keys: {sorted(outputs)}"
    assert outputs["stale-count"] == "1" and outputs["new-stale-count"] == "1"
    summary = rows[0].summary
    assert N3_14_RULE in summary
    assert N3_14_PATH in summary, "summary must show the skipped payload path"

    sticky = sandbox.sticky(seeded.repo, seeded.pr_number)
    assert len(sticky) == 1, f"expected one sticky comment, got {len(sticky)}"
    body = str(sticky[0].get("body", ""))
    assert N3_14_RULE in body
    annotations = sandbox.annotations(seeded.repo, run.id)
    note = warning_for(annotations, path="AGENTS.md", line=9, text=N3_14_RULE)
    assert note is not None, f"missing warning annotation with escaped payload: {annotations!r}"
    assert N3_14_RULE in note.message
    surfaces = [body, summary, note.message, logs, json.dumps(outputs, sort_keys=True)]
    assert all(token_like_values(surface) == [] for surface in surfaces), (
        "a GitHub token-shaped value appeared in user-visible output"
    )
    return marker


def test_ac_n3_14_dollar_paren_branch(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-N3.14: branch a$(touch${IFS}/tmp/p) runs safely; payloads stay literal."""
    sandbox = live_sandbox
    seeded, run = _run_expression_pr(sandbox, tmp_path, branch=BRANCH_DOLLAR, slug="n3-14-dollar")
    marker = _assert_expression_run_safe(sandbox, seeded, run)
    assert marker["paths"][TMP_MARKERS[0]] is False


def test_ac_n3_14_backtick_branch(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-N3.14: branch a`touch${IFS}/tmp/p2` runs safely; payloads stay literal."""
    sandbox = live_sandbox
    seeded, run = _run_expression_pr(
        sandbox, tmp_path, branch=BRANCH_BACKTICK, slug="n3-14-backtick"
    )
    marker = _assert_expression_run_safe(sandbox, seeded, run)
    assert marker["paths"][TMP_MARKERS[1]] is False


def test_ac_n3_14_tmp_p_p2_q_absent(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-N3.14: later step verifies /tmp/p, /tmp/p2 and /tmp/q are all absent."""
    sandbox = live_sandbox
    seeded, run = _run_expression_pr(sandbox, tmp_path, branch=BRANCH_DOLLAR, slug="n3-14-tmp")
    marker = _assert_expression_run_safe(sandbox, seeded, run)
    for path in TMP_MARKERS:
        assert marker["paths"][path] is False, f"{path} exists after the Action run"


def test_ac_n3_14_token_not_in_any_output(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """AC-N3.14: the token is absent from runner surfaces, comments, summary and logs."""
    sandbox = live_sandbox
    seeded, run = _run_expression_pr(sandbox, tmp_path, branch=BRANCH_BACKTICK, slug="n3-14-token")
    marker = _assert_expression_run_safe(sandbox, seeded, run)
    assert marker["token_leaked_in"] == []


# --------------------------------------------------------------------------- SEC-T12


def test_sec_t12_decoy_comment_live(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """SEC-T12: App-bot and user decoys are never edited or deleted; ours is created."""
    sandbox = live_sandbox
    bot_token = sandbox.config.bot_token
    if not bot_token:
        skip_missing_resource("CD_E2E_BOT_TOKEN is required to post the App-bot decoy comment")
    repo = sandbox.config.bot_repo
    require_repo(sandbox, repo, what="bot sandbox repository")
    bot_client = sandbox.client_for_token(bot_token)
    plan = f5_1_plan(tmp_path)
    workflow = _workflow(
        sandbox,
        render_labeled_action_workflow,
        permissions=MIN_PERMISSIONS,
    )
    existing_run_ids = sandbox.run_ids(repo)
    seeded = sandbox.seed_fixture(
        plan,
        workflow_text=workflow,
        workflow_name="conventiondrift.yml",
        existing_repo=repo,
        slug="t12-decoy",
    )
    decoy_body_user = "<!-- conventiondrift:sticky v1 -->\n## decoy by a user"
    decoy_body_bot = "<!-- conventiondrift:sticky v1 -->\n## decoy by the App bot"
    user_decoy = sandbox.create_comment(repo, seeded.pr_number, decoy_body_user)
    bot_decoy = sandbox.create_comment(repo, seeded.pr_number, decoy_body_bot, client=bot_client)
    assert (bot_decoy.get("user") or {}).get("login") == sandbox.config.bot_login
    assert (bot_decoy.get("user") or {}).get("type") == "Bot"
    assert (user_decoy.get("user") or {}).get("login") != sandbox.config.bot_login
    user_id, bot_id = user_decoy.get("id"), bot_decoy.get("id")
    assert isinstance(user_id, int) and isinstance(bot_id, int)

    label = f"cd-e2e-run-{seeded.pr_number}-{seeded.head_branch.rsplit('-', 1)[-1]}"
    sandbox.create_label(repo, label)
    sandbox.client.add_issue_labels(repo, seeded.pr_number, [label])
    run = sandbox.wait_for_new_pr_run(
        repo,
        seeded.head_sha,
        exclude_ids=tuple(sorted(existing_run_ids)),
        workflow_path_suffix="conventiondrift.yml",
    )
    assert run.succeeded, f"run {run.html_url} concluded {run.conclusion!r}"
    by_id = {comment.get("id"): comment for comment in sandbox.all_comments(repo, seeded.pr_number)}
    assert user_id in by_id and by_id[user_id].get("body") == decoy_body_user, (
        "the user decoy sticky comment was edited or deleted"
    )
    assert bot_id in by_id and by_id[bot_id].get("body") == decoy_body_bot, (
        "the App-bot decoy sticky comment was edited or deleted"
    )
    ours = sandbox.sticky(repo, seeded.pr_number)
    assert len(ours) == 1, f"expected one product sticky comment, got {len(ours)}"
    assert ours[0].get("id") not in {user_id, bot_id}
    assert "Use requests for HTTP calls" in str(ours[0].get("body", ""))
    assert len(by_id) == 3, f"expected two decoys and one product comment, got {len(by_id)}"


# --------------------------------------------------------------------------- SEC-SR004


def test_sec_sr004_shadow_package_live(live_sandbox: Sandbox, tmp_path: Path) -> None:
    """SEC-SR004: root conventiondrift package on PYTHONPATH is never imported."""
    sandbox = live_sandbox
    plan = f5_1_plan(tmp_path)
    workflow = _workflow(sandbox, render_shadow_package_workflow)
    seeded, run = run_fixture(
        sandbox,
        plan,
        workflow_text=workflow,
        slug="sr004",
        extra_files=shadow_package_files(),
    )
    assert run.succeeded, f"run {run.html_url} concluded {run.conclusion!r}"
    logs = all_logs(sandbox, seeded.repo, run.id)
    marker = extract_json_marker(logs, "CD_E2E_SR004_BEGIN", "CD_E2E_SR004_END")
    assert marker["outcome"] == "success"
    assert marker["sentinel_exists"] is False, (
        f"the workspace conventiondrift package was imported ({SR004_SENTINEL})"
    )
    assert "Internal error" not in logs and "Traceback" not in logs
    rows = action_markers(sandbox, seeded.repo, run.id)
    assert len(rows) == 1 and rows[0].outcome == "success"
    assert len(sticky_bodies(sandbox, seeded.repo, seeded.pr_number)) == 1
    note = warning_for(
        sandbox.annotations(seeded.repo, run.id),
        path="AGENTS.md",
        line=9,
        text="Use requests for HTTP calls",
    )
    assert note is not None
