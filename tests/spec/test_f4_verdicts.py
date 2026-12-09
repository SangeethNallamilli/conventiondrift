"""AC-F4.7, F4.9, F4.10, F4.11, F4.12, F4.13, F4.14 and AC-E.7 through the real entrypoints.

Every case drives ``action.main`` (or the real ``cli_main`` for F4.10) against a real-git
fixture (explicit committer dates) and reads the runner's own surfaces: the JSON report
artifact, the step summary, the workflow commands on stdout and the fake GitHub API
writes. The F4.11 cases run in the depth-1 checkout that ``actions/checkout`` leaves
behind (CON-92).
"""

from __future__ import annotations

import dataclasses
import io
import json
import re
from pathlib import Path
from typing import Any

import pytest

from conventiondrift import action
from conventiondrift.checkers import registry
from conventiondrift.cli import main as cli_main
from conventiondrift_testkit import FaultyComponent, replace_checker
from conventiondrift_testkit.fake_gh import FakeGitHub
from fixtures import builders as fx
from unit import action_support

_WORKFLOW_COMMAND = re.compile(r"^::(?P<command>[a-z-]+) (?P<props>[^:]*)::(?P<message>.*)$")
_ISO_8601 = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}")


def _run(
    workdir: Path,
    repo: Path,
    *,
    inputs: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    hook: Any = None,
) -> tuple[int, str, dict[str, Any], FakeGitHub, str, dict[str, bytes]]:
    """Run one Action invocation and return (exit, summary, report, fake, stdout, artifacts)."""
    head_sha = None
    if payload is not None:
        head_sha = payload.get("pull_request", {}).get("head", {}).get("sha")
    fake = FakeGitHub(head_sha=head_sha) if head_sha else FakeGitHub()
    fake.allow_all_writes()  # a regression that writes is then visible, not an exception
    stdout = io.BytesIO()
    env = action_support.runner_env(
        workdir,
        repo,
        inputs={"sarif": "false"} if inputs is None else inputs,
        payload=payload,
    )
    components = fake.components(env=env, stdout=stdout)
    if hook is not None:
        components = hook(components)
    code = action.main(env=env, components=components)
    artifacts = action_support.artifacts(env)
    report = json.loads(artifacts["report.json"]) if "report.json" in artifacts else {}
    return (
        code,
        action_support.summary(env),
        report,
        fake,
        stdout.getvalue().decode("utf-8"),
        artifacts,
    )


def _annotations(stdout: str) -> list[str]:
    """Every workflow-command message, whatever its severity (warning, notice or error)."""
    messages: list[str] = []
    for line in stdout.splitlines():
        match = _WORKFLOW_COMMAND.match(line)
        if match is not None:
            messages.append(match.group("message"))
    return messages


def _rules(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {rule["id"]: rule for rule in report["rules"]}


# --- AC-F4.9 ---------------------------------------------------------------------------------


def test_ac_f4_9_only_stale_warns(tmp_path: Path) -> None:
    """SPEC AC-F4.9: comment and annotations name only C; the summary lists A and B."""
    fixture = fx.f4_9_three_transitions(tmp_path)
    facts = fixture.facts
    code, summary, report, fake, stdout, _artifacts = _run(
        tmp_path / "run",
        fixture.repo.path,
        payload=fixture.pr.event_payload(repo_full_name="octo/demo") if fixture.pr else None,
    )

    assert code == 0, summary
    assert report["internal_errors"] == []

    rules = _rules(report)
    for key, rule_id in (
        ("A", "AGENTS.md:1"),
        ("B", "AGENTS.md:2"),
        ("C", "AGENTS.md:3"),
    ):
        rule = rules[rule_id]
        assert rule["head"]["verdict"] == facts["head_verdicts"][key], key
        assert rule["base"]["verdict"] == facts["base_verdicts"][key], key
        following, relevant = facts["head_counts"][key]
        assert rule["head"]["overall"]["following"] == following, key
        assert rule["head"]["overall"]["relevant"] == relevant, key
        recent_following, recent_relevant = facts["head_recent"][key]
        assert rule["head"]["recent"]["following"] == recent_following, key
        assert rule["head"]["recent"]["relevant"] == recent_relevant, key

    assert facts["head_verdicts"]["A"] == "Migrating"
    assert facts["head_verdicts"]["B"] == "Contested"
    assert facts["head_verdicts"]["C"] == "Stale"

    bodies = fake.comment_bodies()
    assert len(bodies) == 1, bodies
    comment = bodies[0]
    assert facts["rules"]["C"]["text"] in comment
    assert facts["rules"]["A"]["text"] not in comment
    assert facts["rules"]["B"]["text"] not in comment

    assert _annotations(stdout) == [facts["rules"]["C"]["text"]]

    summary_lines = summary.splitlines()
    for key in ("A", "B"):
        text = facts["rules"][key]["text"]
        bullet = next(line for line in summary_lines if text in line)
        assert facts["head_verdicts"][key] in bullet, bullet


# --- AC-F4.7 ---------------------------------------------------------------------------------


def test_ac_f4_7_insufficient_no_warning(tmp_path: Path) -> None:
    """SPEC AC-F4.7: four contradicting sites are Insufficient data and must not warn."""
    fixture = fx.f4_7_four_vs_five_sites(tmp_path, sites=4)
    code, summary, report, fake, stdout, _artifacts = _run(
        tmp_path / "run",
        fixture.repo.path,
        payload=fixture.pr.event_payload(repo_full_name="octo/demo") if fixture.pr else None,
    )

    assert code == 0, summary
    rule = _rules(report)[fixture.facts["rule_id"]]
    assert rule["head"]["verdict"] == fixture.facts["verdict"]
    assert rule["head"]["overall"]["relevant"] == 4
    assert rule["head"]["overall"]["following"] == 0
    # Only Stale warns (AC-F4.9): Insufficient data posts no comment and no annotation.
    assert _annotations(stdout) == []
    assert fake.comment_bodies() == []
    assert fake.writes() == []


# --- AC-F4.10 --------------------------------------------------------------------------------


def test_ac_f4_10_custom_thresholds_cli(tmp_path: Path) -> None:
    """SPEC AC-F4.10: the config file's thresholds and min-sites apply through the CLI."""
    fixture = fx.f4_10_custom_config(tmp_path)
    assert fixture.pr is not None
    out = tmp_path / "report.json"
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
            str(out),
        ]
    )

    assert code == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    rule = _rules(report)[fixture.facts["rule_id"]]
    assert rule["head"]["verdict"] == fixture.facts["custom_verdict"]
    assert (
        rule["head"]["overall"]["following"],
        rule["head"]["overall"]["relevant"],
    ) == fixture.facts["overall"]
    assert (
        rule["head"]["recent"]["following"],
        rule["head"]["recent"]["relevant"],
    ) == fixture.facts["recent"]
    assert report["policy"]["notes"] == []
    assert report["window"]["days"] == fixture.facts["history_days"]
    # The same four sites are Insufficient data under the default min-sites of 5, so the
    # Stale verdict above proves the parsed config, not a hand-built Thresholds object.
    assert rule["head"]["verdict"] != fixture.facts["default_verdict"]


# --- AC-F4.11 --------------------------------------------------------------------------------


@pytest.mark.parametrize("fail_on", ["none", "new-stale", "any-stale"])
def test_ac_f4_11_shallow_head_only(tmp_path: Path, fail_on: str) -> None:
    """SPEC AC-F4.11: head-only report, fetch-depth hint, no writes, never fails."""
    fixture = fx.f4_11_shallow_clone(tmp_path / fail_on, "pr_head_in_clone")
    assert fixture.checkout is not None and fixture.event_path is not None
    payload = json.loads(fixture.event_path.read_text(encoding="utf-8"))
    code, summary, report, fake, stdout, _artifacts = _run(
        tmp_path / fail_on / "run",
        fixture.checkout.path,
        inputs={"fail-on": fail_on, "sarif": "false"},
        payload=payload,
    )

    assert code == 0, summary
    assert fake.writes() == []
    assert _annotations(stdout) == []
    assert "fetch-depth: 0" in summary
    assert "Head-only report" in summary
    assert "recent not available" in summary
    assert report["mode"] == "head-only"
    assert report["window"]["available"] is False
    assert report["window"]["unavailable_reason"]
    assert all(rule["head"]["recent"] is None for rule in report["rules"])
    assert f"Analyzed `{fixture.facts['analyzed_sha']}` (PR head)." in summary


@pytest.mark.parametrize("variant", ["pr_head_in_clone", "merge_commit_only"])
def test_ac_f4_11_analyzed_sha_named(tmp_path: Path, variant: str) -> None:
    """SPEC AC-F4.11: the summary names the analyzed commit and its verdicts come from it."""
    fixture = fx.f4_11_shallow_clone(tmp_path / variant, variant)
    assert fixture.checkout is not None and fixture.event_path is not None
    payload = json.loads(fixture.event_path.read_text(encoding="utf-8"))
    code, summary, report, _fake, _stdout, _artifacts = _run(
        tmp_path / variant / "run",
        fixture.checkout.path,
        payload=payload,
    )

    assert code == 0, summary
    assert report["mode"] == "head-only"
    assert report["window"]["available"] is False
    analyzed = fixture.facts["analyzed_sha"]
    kind = "PR head" if variant == "pr_head_in_clone" else "checked-out commit"
    assert f"Analyzed `{analyzed}` ({kind})." in summary

    rules = _rules(report)
    for rule_id, (verdict, counts) in fixture.facts["verdicts"].items():
        rule = rules[rule_id]
        assert rule["head"]["verdict"] == verdict, rule_id
        assert (
            rule["head"]["overall"]["following"],
            rule["head"]["overall"]["relevant"],
        ) == counts, rule_id
        assert rule["head"]["recent"] is None


def test_ac_f4_11_nonshallow_head_only_uses_overall_only(tmp_path: Path) -> None:
    """SPEC AC-F4.11: a non-shallow head-only run withholds recent adherence too.

    The same head side is Migrating with history (recent 6/6) and Contested head-only
    (overall 6/16), so the verdict is proven to use overall adherence alone. The reason
    must name the real cause ("missing object"), never the shallow one.
    """
    fixture = fx.f4_11_nonshallow_missing_object(tmp_path)
    assert fixture.pr is not None
    normal_payload = fixture.pr.event_payload(repo_full_name="octo/demo")

    normal_code, _normal_summary, normal_report, _fake, _stdout, _artifacts = _run(
        tmp_path / "normal",
        fixture.repo.path,
        payload=normal_payload,
    )
    assert normal_code == 0
    assert normal_report["mode"] == "compare"
    assert normal_report["window"]["available"] is True
    assert normal_report["window"]["unavailable_reason"] is None
    normal_rule = _rules(normal_report)[fixture.facts["rule_id"]]
    assert normal_rule["head"]["verdict"] == fixture.facts["normal_verdict"]
    assert (
        normal_rule["head"]["overall"]["following"],
        normal_rule["head"]["overall"]["relevant"],
    ) == fixture.facts["overall"]
    assert (
        normal_rule["head"]["recent"]["following"],
        normal_rule["head"]["recent"]["relevant"],
    ) == fixture.facts["recent"]

    head_only_payload = json.loads(json.dumps(normal_payload))
    head_only_payload["pull_request"]["base"]["sha"] = fixture.facts["missing_base_sha"]
    code, summary, report, fake, stdout, _artifacts = _run(
        tmp_path / "head-only",
        fixture.repo.path,
        payload=head_only_payload,
    )

    assert code == 0, summary
    assert fake.writes() == []
    assert _annotations(stdout) == []
    assert report["mode"] == "head-only"
    assert report["window"]["available"] is False
    assert report["window"]["unavailable_reason"] == "no history"
    assert "A required git object is missing." in summary
    assert "This is a shallow clone." not in summary
    rule = _rules(report)[fixture.facts["rule_id"]]
    assert rule["head"]["verdict"] == fixture.facts["head_only_verdict"]
    assert (rule["head"]["overall"]["following"], rule["head"]["overall"]["relevant"]) == (
        fixture.facts["overall"]
    )
    assert rule["head"]["recent"] is None
    assert rule["head"]["recent_unavailable_reason"] == "no history"
    assert all(item["head"]["recent"] is None for item in report["rules"])


# --- AC-F4.12 --------------------------------------------------------------------------------


def test_ac_f4_12_shallow_verdicts(tmp_path: Path) -> None:
    """SPEC AC-F4.12: shallow head-only is 10% Stale and 30% Contested, never Migrating."""
    fixture = fx.f4_11_shallow_clone(tmp_path, "pr_head_in_clone")
    assert fixture.checkout is not None and fixture.event_path is not None
    code, summary, report, _fake, _stdout, _artifacts = _run(
        tmp_path / "run",
        fixture.checkout.path,
        payload=json.loads(fixture.event_path.read_text(encoding="utf-8")),
    )

    assert code == 0, summary
    assert report["mode"] == "head-only"
    assert report["window"]["available"] is False
    rules = _rules(report)
    assert rules["AGENTS.md:1"]["head"]["verdict"] == "Stale"  # 1 of 11, about 9%
    assert rules["AGENTS.md:2"]["head"]["verdict"] == "Contested"  # 3 of 10, 30%
    for rule in report["rules"]:
        assert rule["head"]["recent"] is None
        assert rule["head"]["verdict"] != "Migrating"


# --- AC-E.19 ---------------------------------------------------------------------------------


def test_ac_e_19_insufficient_no_comment_or_annotation(tmp_path: Path) -> None:
    """SPEC AC-E.19: a 4-site Insufficient rule posts no comment entry and no annotation.

    The same run has a Stale control rule, so the empty clauses cannot pass by the run
    producing nothing: the comment holds exactly the control's one finding and the only
    workflow warning is the control's text, while the summary lists both verdicts.
    """
    fixture = fx.e_19_four_sites(tmp_path)
    facts = fixture.facts
    insufficient = facts["rules"]["insufficient"]
    stale = facts["rules"]["stale"]
    code, summary, report, fake, stdout, _artifacts = _run(
        tmp_path / "run",
        fixture.repo.path,
        payload=fixture.pr.event_payload(repo_full_name="octo/demo") if fixture.pr else None,
    )

    assert code == 0, summary
    rules = _rules(report)
    insufficient_rule = rules[insufficient["id"]]
    stale_rule = rules[stale["id"]]
    assert insufficient_rule["head"]["verdict"] == insufficient["verdict"]
    assert (
        insufficient_rule["head"]["overall"]["following"],
        insufficient_rule["head"]["overall"]["relevant"],
    ) == insufficient["overall"]
    assert insufficient_rule["base"]["verdict"] == insufficient["base_verdict"]
    assert (
        insufficient_rule["base"]["overall"]["following"],
        insufficient_rule["base"]["overall"]["relevant"],
    ) == insufficient["base_overall"]
    assert stale_rule["head"]["verdict"] == stale["verdict"]
    assert (
        stale_rule["head"]["overall"]["following"],
        stale_rule["head"]["overall"]["relevant"],
    ) == stale["overall"]

    bodies = fake.comment_bodies()
    assert len(bodies) == 1, bodies
    comment = bodies[0]
    assert insufficient["text"] not in comment
    assert stale["text"] in comment
    # Exactly one finding block, so the missing entry above is not a run with no findings.
    assert comment.count("⚠️") == 1

    assert _annotations(stdout) == [stale["text"]]

    summary_lines = summary.splitlines()
    insufficient_bullet = next(line for line in summary_lines if insufficient["text"] in line)
    # Pin the head side by name: the base side is Holds, so a summary that drops the
    # head side cannot still satisfy this line through the base verdict.
    assert f"head {insufficient['verdict']}" in insufficient_bullet, insufficient_bullet
    assert f"base {insufficient['base_verdict']}" in insufficient_bullet, insufficient_bullet
    stale_bullet = next(line for line in summary_lines if stale["text"] in line)
    assert stale["verdict"] in stale_bullet, stale_bullet


# --- AC-F4.13 --------------------------------------------------------------------------------


@pytest.mark.parametrize("case", ["10%", "30%"], ids=["10%", "30%"])
def test_ac_f4_13_empty_window_note(tmp_path: Path, case: str) -> None:
    """SPEC AC-F4.13: an empty recent window uses overall only and says so in the summary."""
    fixture = fx.f4_13_old_history(tmp_path)
    expected = fixture.facts["rules"][case]
    text = {"10%": "Use logging, not print.", "30%": "Use requests for HTTP calls."}[case]
    code, summary, report, _fake, _stdout, _artifacts = _run(
        tmp_path / case,
        fixture.repo.path,
        payload=fixture.pr.event_payload(repo_full_name="octo/demo") if fixture.pr else None,
    )

    assert code == 0, summary
    assert report["window"]["available"] is True
    rule = _rules(report)[expected["id"]]
    assert rule["head"]["verdict"] == expected["verdict"]
    assert (
        rule["head"]["overall"]["following"],
        rule["head"]["overall"]["relevant"],
    ) == expected["overall"]
    assert rule["head"]["recent"] is None
    assert rule["head"]["recent_unavailable_reason"] == fixture.facts["recent_unavailable_reason"]
    bullet = next(line for line in summary.splitlines() if text in line)
    assert "recent not available (no relevant sites in the window)" in bullet


# --- AC-F4.14 --------------------------------------------------------------------------------


def test_ac_f4_14_summary_anchor_iso8601(tmp_path: Path) -> None:
    """SPEC AC-F4.14: the summary states the ISO 8601 anchor with offset and the days."""
    fixture = fx.f4_1_dated_history(tmp_path)
    code, summary, report, _fake, _stdout, _artifacts = _run(
        tmp_path / "run",
        fixture.repo.path,
        payload=fixture.pr.event_payload(repo_full_name="octo/demo") if fixture.pr else None,
    )

    assert code == 0, summary
    assert report["window"]["available"] is True
    assert report["window"]["unavailable_reason"] is None
    anchor = fixture.facts["window_end"]
    assert f"{fixture.facts['window_days']} days ending at {anchor}" in summary
    found = _ISO_8601.search(summary)
    assert found is not None
    assert found.group(0) == anchor


# --- AC-E.7 ----------------------------------------------------------------------------------


def _broken_checkers(components: Any) -> Any:
    """Replace one checker with a faulty one, so head-only still has an internal error."""
    broken = replace_checker(
        registry(),
        "http-client",
        lambda checker: FaultyComponent(checker, fail_on="ast_handlers"),
    )
    return dataclasses.replace(components, checkers=broken)


def test_ac_e_7_shallow_clone_all_modes(tmp_path: Path) -> None:
    """SPEC AC-E.7: never fails because of verdicts; an internal error still fails."""
    for fail_on in ("none", "new-stale", "any-stale"):
        fixture = fx.f4_11_shallow_clone(tmp_path / fail_on, "pr_head_in_clone")
        assert fixture.checkout is not None and fixture.event_path is not None
        code, summary, report, fake, stdout, _artifacts = _run(
            tmp_path / fail_on / "run",
            fixture.checkout.path,
            inputs={"fail-on": fail_on, "sarif": "false"},
            payload=json.loads(fixture.event_path.read_text(encoding="utf-8")),
        )
        assert code == 0, (fail_on, summary)
        assert fake.writes() == [], fail_on
        assert _annotations(stdout) == [], fail_on
        assert _rules(report)["AGENTS.md:1"]["head"]["verdict"] == "Stale"

    for fail_on in ("new-stale", "any-stale"):
        fixture = fx.f4_11_shallow_clone(tmp_path / f"error-{fail_on}", "pr_head_in_clone")
        assert fixture.checkout is not None and fixture.event_path is not None
        code, summary, _report, fake, _stdout, _artifacts = _run(
            tmp_path / f"error-{fail_on}" / "run",
            fixture.checkout.path,
            inputs={"fail-on": fail_on, "sarif": "false"},
            payload=json.loads(fixture.event_path.read_text(encoding="utf-8")),
            hook=_broken_checkers,
        )
        assert code == 3, (fail_on, summary)
        assert fake.writes() == [], fail_on
