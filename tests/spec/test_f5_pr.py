"""AC-F5.1 to F5.7 through the real Action and CLI entrypoints (CON-40 slice S1).

Every case runs against a real-git fixture with controlled dates and reads the runner's own
surfaces: the JSON report artifact, the PR comment body, the workflow commands on stdout and
the stateful fake GitHub API (``tests/conventiondrift_testkit/fake_gh.py``). The SANDBOX live
rows belong to CON-56 and are not claimed here.

Expected values come from SPEC.md §7.5 (AC-F5.1 to F5.7) and the SC-2.39 base/merge-base
ruling, not from the implementation.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import re
from pathlib import Path
from typing import Any

import pytest

from conventiondrift import action
from conventiondrift.cli import main as cli_main
from conventiondrift_testkit.fake_gh import FakeGitHub
from fixtures import builders as fx
from unit import action_support

_PROP = re.compile(r"^::(?P<command>[a-z-]+) (?P<props>[^:]*)::(?P<message>.*)$")


def _run_action(
    workdir: Path,
    fixture: fx.Fixture,
    fake: FakeGitHub,
    *,
    inputs: dict[str, str] | None = None,
) -> tuple[int, str, dict[str, Any], str]:
    """One Action run over ``fixture``; returns (exit, summary, report, stdout)."""
    assert fixture.pr is not None
    stdout = io.BytesIO()
    env = action_support.runner_env(
        workdir,
        fixture.repo.path,
        inputs={"sarif": "false"} if inputs is None else inputs,
        payload=fixture.pr.event_payload(repo_full_name="octo/demo"),
    )
    code = action.main(env=env, components=fake.components(env=env, stdout=stdout))
    artifacts = action_support.artifacts(env)
    report = json.loads(artifacts["report.json"]) if "report.json" in artifacts else {}
    return code, action_support.summary(env), report, stdout.getvalue().decode("utf-8")


def _rules(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {rule["id"]: rule for rule in report["rules"]}


def _commands(stdout: str) -> list[tuple[str, dict[str, str], str]]:
    parsed: list[tuple[str, dict[str, str], str]] = []
    for line in stdout.splitlines():
        match = _PROP.match(line)
        if match is None:
            continue
        props = dict(item.split("=", 1) for item in match.group("props").split(",") if item)
        parsed.append((match.group("command"), props, match.group("message")))
    return parsed


def _fake(fixture: fx.Fixture) -> FakeGitHub:
    assert fixture.pr is not None
    return FakeGitHub(head_sha=fixture.pr.head, pr_number=fixture.pr.number)


# --- AC-F5.1 ---------------------------------------------------------------------------------


def test_ac_f5_1_case1_comment(tmp_path: Path) -> None:
    """AC-F5.1: one comment with the line, rule, 3 of 40 -> 0 of 40 and the path."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    facts = fixture.facts
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")

    code, summary, report, _stdout = _run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert report["internal_errors"] == []
    assert report["base"] == fixture.pr.merge_base  # the comparison base (SC-2.39)
    bodies = fake.comment_bodies()
    assert len(bodies) == 1, bodies
    comment = bodies[0]
    assert f"{facts['rule_file']} line {facts['rule_line']}" in comment
    assert facts["rule_text"] in comment
    assert "Before this PR: 3 of 40" in comment
    assert "After this PR:  0 of 40" in comment
    assert facts["causing_file"] in comment
    assert len(fake.ours()) == 1
    rule = _rules(report)["AGENTS.md:9"]
    assert rule["case"] == facts["case"]
    assert rule["head"]["verdict"] == facts["head_verdict"]
    assert (rule["base"]["overall"]["following"], rule["base"]["overall"]["relevant"]) == (3, 40)


# --- AC-F5.2 ---------------------------------------------------------------------------------


def test_ac_f5_2_case2_added_rule(tmp_path: Path) -> None:
    """AC-F5.2: the added rule is listed and warned at AGENTS.md line 12."""
    fixture = fx.f5_2_print_rule_added(tmp_path)
    facts = fixture.facts
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")

    code, summary, report, stdout = _run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert report["internal_errors"] == []
    comment = fake.comment_bodies()[0]
    assert f"{facts['rule_file']} line {facts['rule_line']}" in comment
    assert facts["rule_text"] in comment
    assert len(fake.ours()) == 1
    commands = _commands(stdout)
    assert len(commands) == 1, commands
    command, props, message = commands[0]
    assert command == "warning"
    assert props["file"] == facts["rule_file"]
    assert props["line"] == str(facts["rule_line"])
    assert message == facts["rule_text"]
    rule = _rules(report)["AGENTS.md:12"]
    assert rule["case"] == facts["case"]
    assert rule["head"]["verdict"] == facts["head_verdict"]
    assert (rule["head"]["overall"]["following"], rule["head"]["overall"]["relevant"]) == facts[
        "head_overall"
    ]
    assert (rule["head"]["recent"]["following"], rule["head"]["recent"]["relevant"]) == facts[
        "head_recent"
    ]


# --- AC-F5.3 ---------------------------------------------------------------------------------


def test_ac_f5_3_fixed_by_text(tmp_path: Path) -> None:
    """AC-F5.3 (a): a text fix shows the rule under a "fixed" heading, with no warning."""
    fixture = fx.f5_3_stale_then_fixed(tmp_path, "a")
    facts = fixture.facts
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")

    code, summary, report, stdout = _run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    body = fake.comment_bodies()[0]
    assert "fixed" in body.splitlines()[1].lower()
    assert facts["base_rule_text"] in body
    assert "Before this PR: 2 of 20" in body
    assert "After this PR: the rule now holds" in body
    assert "the rule is fixed" not in body
    assert "⚠️" not in body
    assert _commands(stdout) == []
    assert "fixed" in {rule["case"] for rule in report["rules"]}


def test_ac_f5_3_fixed_by_code(tmp_path: Path) -> None:
    """AC-F5.3 (b): a code fix shows the same rule under a "fixed" heading, with no warning."""
    fixture = fx.f5_3_stale_then_fixed(tmp_path, "b")
    facts = fixture.facts
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")

    code, summary, report, stdout = _run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    body = fake.comment_bodies()[0]
    assert "fixed" in body.splitlines()[1].lower()
    assert facts["base_rule_text"] in body
    assert "Before this PR: 2 of 20" in body
    assert "After this PR: the rule now holds" in body
    assert "the rule is fixed" not in body
    assert "⚠️" not in body
    assert _commands(stdout) == []
    rule = report["rules"][0]
    assert rule["case"] == "fixed"
    assert rule["head"]["verdict"] == facts["head_verdict"]


# --- AC-F5.4 ---------------------------------------------------------------------------------


@pytest.mark.parametrize("entry", ["action", "cli"])
def test_ac_f5_4_pr_behind_base_uses_merge_base(entry: str, tmp_path: Path) -> None:
    """SC-2.39: a commit on the base tip after the fork does not count against the PR."""
    fixture = fx.f5_4_r_contested_s_made_stale(tmp_path)
    facts = fixture.facts
    assert fixture.pr is not None
    assert fixture.pr.merge_base != fixture.pr.base_tip

    if entry == "action":
        fake = _fake(fixture)
        fake.expect_write("POST", "/comments")
        code, summary, report, _stdout = _run_action(tmp_path / "run", fixture, fake)
        comment = fake.comment_bodies()[0]
    else:
        out = tmp_path / "out"
        out.mkdir()
        report_path = out / "report.json"
        comment_path = out / "comment.md"
        code = cli_main(
            [
                "check",
                "--repo",
                str(fixture.repo.path),
                "--base",
                fixture.pr.base_tip,
                "--head",
                fixture.pr.head,
                "--format",
                "json",
                "--output",
                str(report_path),
                "--comment-out",
                str(comment_path),
            ]
        )
        assert code == 0
        report = json.loads(report_path.read_text(encoding="utf-8"))
        comment = comment_path.read_text(encoding="utf-8")
        summary = ""

    assert code == 0, summary
    assert report["base"] == fixture.pr.merge_base
    rules = _rules(report)
    s_rule = rules["AGENTS.md:2"]
    assert s_rule["case"] == facts["case"]
    assert (s_rule["base"]["overall"]["following"], s_rule["base"]["overall"]["relevant"]) == (
        facts["s_base_overall"]
    )
    assert s_rule["base"]["verdict"] == facts["s_base_verdict"]
    assert (s_rule["head"]["overall"]["following"], s_rule["head"]["overall"]["relevant"]) == (
        facts["s_head_overall"]
    )
    assert s_rule["head"]["verdict"] == facts["s_head_verdict"]
    assert facts["s_text"] in comment
    assert facts["causing_file"] in comment


def test_ac_f5_4_unrelated_rule_not_mentioned(tmp_path: Path) -> None:
    """AC-F5.4: pre-existing Contested R is absent; only the PR-caused S is named."""
    fixture = fx.f5_4_r_contested_s_made_stale(tmp_path)
    facts = fixture.facts
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")

    code, summary, report, _stdout = _run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    bodies = fake.comment_bodies()
    assert len(bodies) == 1, bodies
    comment = bodies[0]
    assert facts["s_text"] in comment
    assert facts["r_text"] not in comment
    rules = _rules(report)
    assert rules["AGENTS.md:1"]["base"]["verdict"] == facts["r_verdict"]
    assert rules["AGENTS.md:1"]["head"]["verdict"] == facts["r_verdict"]


# --- AC-F5.5 ---------------------------------------------------------------------------------


def test_ac_f5_5_no_change_no_comment(tmp_path: Path) -> None:
    """AC-F5.5: no verdict change and no earlier comment -> no comment and no writes."""
    fixture = fx.f5_5_code_change_no_verdict_change(tmp_path)
    fake = _fake(fixture)

    code, summary, report, _stdout = _run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert report["counts"]["rules_changed"] == 0
    assert report["counts"]["new_stale"] == 0
    assert fake.comment_bodies() == []
    fake.assert_no_writes()


# --- AC-F5.6 ---------------------------------------------------------------------------------


def test_ac_f5_6_preexisting_counted_in_summary(tmp_path: Path) -> None:
    """AC-F5.6: only the PR-caused rule is in the comment; the summary counts the other three."""
    fixture = fx.f5_6_three_preexisting_plus_one(tmp_path)
    facts = fixture.facts
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")

    code, summary, report, _stdout = _run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    bodies = fake.comment_bodies()
    assert len(bodies) == 1, bodies
    comment = bodies[0]
    assert facts["finding_text"] in comment
    assert comment.count('"') >= 2  # the finding block quotes the rule
    assert summary.count(facts["preexisting_text"]) == 1
    rules = _rules(report)
    assert rules["AGENTS.md:4"]["case"] == facts["case"]
    preexisting = [r for r in rules.values() if r["case"] == "pre-existing-stale"]
    assert len(preexisting) == facts["preexisting"]
    for line in (1, 2, 3):
        assert rules[f"AGENTS.md:{line}"]["case"] == "pre-existing-stale"
        assert rules[f"AGENTS.md:{line}"]["head"]["verdict"] == "Stale"


# --- AC-F5.7 ---------------------------------------------------------------------------------


def test_ac_f5_7_resolved_updates_same_comment(tmp_path: Path) -> None:
    """AC-F5.7: a revert push updates the same comment to resolved; no new comment."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    assert fixture.pr is not None
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")
    code, summary, _report, _stdout = _run_action(tmp_path / "first", fixture, fake)
    assert code == 0, summary
    bodies = fake.comment_bodies()
    assert len(bodies) == 1, bodies
    first_body = bodies[0]
    first_id = int(fake.comments[0]["id"])
    assert "conventiondrift: resolved" not in first_body

    # Push 2: restore the file as it is at the merge base, so the finding is gone.
    original = fixture.repo.show_file(fixture.pr.merge_base, "src/api/client.py")
    reverted = fixture.repo.commit_files(
        "Revert the client to requests",
        {"src/api/client.py": original},
        date=fx.T + dt.timedelta(hours=1),
    )
    pr = fixture.repo.pull_request(
        number=fixture.pr.number, base_branch="main", head_branch="feature/httpx-client"
    )
    assert pr.head == reverted
    fixture = fx.Fixture("f5_1_reverted", fixture.repo, pr)

    fake.head_sha = pr.head
    fake.expect_write("PATCH", f"/comments/{first_id}")
    code, summary, _report, _stdout = _run_action(tmp_path / "second", fixture, fake)

    assert code == 0, summary
    assert [int(c["id"]) for c in fake.comments] == [first_id]
    body = fake.comment_bodies()[0]
    assert body != first_body
    assert body.splitlines()[1].startswith("🧭 conventiondrift: resolved")
    assert len(fake.ours()) == 1
    assert [request.method for request in fake.requests].count("POST") == 1
