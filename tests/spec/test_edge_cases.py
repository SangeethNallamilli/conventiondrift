"""AC-E.12 local part: 10,000-file repo, PR changing 5,000 Python files (T-052 test code).

The fixture is B10k's `bench-pr-5000` from tools/gen_bench_repo.py; its expected findings are
labeled by construction in the manifest (one case-1 finding on "Use requests for HTTP calls.":
base Contested on overall adherence alone, head 0% requests). The timing half is
tests/bench/test_benchmarks.py::test_ac_e_12_large_pr_under_60s.
"""

from __future__ import annotations

import json

import pytest

from bench import benchlib

FINDING_CASES = {"made-stale-by-code", "stale-rule-added", "fixed"}  # cases 1-3 (I-9)


def test_ac_e_12_large_pr_expected_findings(tmp_path_factory: pytest.TempPathFactory) -> None:
    reason = benchlib.tool_unavailable_reason()
    if reason:
        pytest.skip(reason)
    work = tmp_path_factory.mktemp("e12")
    repo, manifest = benchlib.provision("b10k", work)
    run = benchlib.run_check(repo, "bench-pr-5000", work / "out", 0)
    assert run.exit_code == 0, run.stderr
    assert run.report is not None
    rules = {r["id"]: r for r in run.report["rules"]}
    found = sorted((rid, r["case"]) for rid, r in rules.items() if r["case"] in FINDING_CASES)
    expected = manifest["expected_findings"]["bench-pr-5000"]
    assert found == sorted((e["id"], e["case"]) for e in expected)
    for e in expected:
        r = rules[e["id"]]
        assert r["base"]["verdict"] == e["base_verdict"]
        assert r["head"]["verdict"] == e["head_verdict"]
        assert r["head"]["overall"]["following"] == e["head_following"]


# --- CON-40 S2: AC-E.3, E.4, E.8-E.11, E.13, E.20-E.24 local rows ---------------------------

from pathlib import Path  # noqa: E402

from conventiondrift.model import CausingFile, ReportCounts  # noqa: E402
from conventiondrift.render.annotations import render_annotations  # noqa: E402
from conventiondrift.render.comment import render_comment  # noqa: E402
from conventiondrift.render.context import RenderContext, WindowAnchor  # noqa: E402
from conventiondrift.render.sarif import render_sarif  # noqa: E402
from conventiondrift.render.summary import render_summary  # noqa: E402
from fixtures import builders as fx  # noqa: E402
from spec import output_support as out  # noqa: E402
from unit import render_support as rs  # noqa: E402


def _compare_context(result) -> RenderContext:
    anchor = (
        WindowAnchor(
            sha=result.head_sha,
            iso=result.window.end.isoformat(),
            days=result.window.days,
        )
        if result.window.available and result.window.end is not None
        else None
    )
    return RenderContext(
        mode="compare",
        analyzed_sha=result.head_sha,
        head_kind=None,
        read_only_reason=None,
        analyzer_python="3.11.7",
        policy_source=result.policy.source,
        window_anchor=anchor,
        python_files_found=True,
    )


# --- AC-E.3 ----------------------------------------------------------------------------------


def test_ac_e_3_conflict_across_files(tmp_path: Path) -> None:
    """AC-E.3: no entry and no annotation for either rule; both are in Conflicting rules."""
    fixture = fx.e_3_agents_vs_claude(tmp_path)
    fake = out.fake_for(fixture)

    code, summary, report, stdout = out.run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert fake.comment_bodies() == []
    assert [item for item in out.commands(stdout) if item[0] == "warning"] == []
    facts = fixture.facts
    assert "## Conflicting rules" in summary
    assert f"`{facts['requests']['file']}` line {facts['requests']['line']}" in summary
    assert f"`{facts['httpx']['file']}` line {facts['httpx']['line']}" in summary
    assert facts["requests"]["base_verdict"] in summary
    assert facts["requests"]["head_verdict"] in summary
    rules = out.rules(report)
    assert rules["AGENTS.md:1"]["head"]["verdict"] == facts["requests"]["head_verdict"]
    assert rules["CLAUDE.md:1"]["head"]["verdict"] == facts["httpx"]["head_verdict"]
    fake.assert_no_writes()


# --- AC-E.4 ----------------------------------------------------------------------------------


def test_ac_e_4_nested_conflict(tmp_path: Path) -> None:
    """AC-E.4: root and billing rules conflict; neither produces a warning."""
    fixture = fx.e_4_root_vs_billing(tmp_path)
    fake = out.fake_for(fixture)

    code, summary, report, stdout = out.run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert "## Conflicting rules" in summary
    facts = fixture.facts
    assert f"`{facts['root']['file']}` line {facts['root']['line']}" in summary
    assert f"`{facts['billing']['file']}` line {facts['billing']['line']}" in summary
    assert fake.comment_bodies() == []
    assert [item for item in out.commands(stdout) if item[0] == "warning"] == []
    assert out.rules(report)["AGENTS.md:1"]["head"]["verdict"] == "Stale"
    fake.assert_no_writes()


# --- AC-E.8 ----------------------------------------------------------------------------------


def test_ac_e_8_rename_only(tmp_path: Path) -> None:
    """AC-E.8: a rename-only PR posts no comment and leaves every count unchanged."""
    fixture = fx.e_8_renames(tmp_path)
    fake = out.fake_for(fixture)

    code, summary, report, stdout = out.run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert fake.comment_bodies() == []
    assert [item for item in out.commands(stdout) if item[0] == "warning"] == []
    assert report["counts"]["rules_changed"] == 0
    rule = out.rules(report)["AGENTS.md:1"]
    assert rule["base"]["overall"] == rule["head"]["overall"]
    assert (rule["head"]["overall"]["following"], rule["head"]["overall"]["relevant"]) == (20, 20)
    fake.assert_no_writes()


# --- AC-E.9 ----------------------------------------------------------------------------------


def test_ac_e_9_move_out_of_scope(tmp_path: Path) -> None:
    """AC-E.9: Contested to Holds is neither case 1, 2 nor 3, so no comment entry."""
    fixture = fx.e_9_billing_move(tmp_path)
    fake = out.fake_for(fixture)

    code, summary, report, stdout = out.run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert fake.comment_bodies() == []
    assert [item for item in out.commands(stdout) if item[0] == "warning"] == []
    rule = out.rules(report)["services/billing/CLAUDE.md:2"]
    assert rule["base"]["verdict"] == fixture.facts["base_verdict"]
    assert rule["head"]["verdict"] == fixture.facts["head_verdict"]
    assert (rule["head"]["overall"]["following"], rule["head"]["overall"]["relevant"]) == (7, 7)
    assert "Holds (overall 7 of 7" in summary
    fake.assert_no_writes()


# --- AC-E.10 ---------------------------------------------------------------------------------


def test_ac_e_10_delete_instruction_file(tmp_path: Path) -> None:
    """AC-E.10: deleting AGENTS.md fixes the Stale rule and lists the other four as removed."""
    fixture = fx.e_10_delete_agents(tmp_path)
    fake = out.fake_for(fixture)
    fake.expect_write("POST", "/comments")

    code, summary, report, stdout = out.run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert [item for item in out.commands(stdout) if item[0] == "warning"] == []
    body = fake.comment_bodies()[0]
    assert body.splitlines()[1].lower().count("fixed") == 1
    assert fixture.facts["fixed_rule"] in body
    assert "⚠️" not in body
    assert "## Removed" in summary
    for rule in fixture.facts["removed_rules"]:
        assert rule in summary
    assert summary.count(" — removed") == 4
    rules = out.rules(report)
    assert rules["AGENTS.md:1"]["case"] == "fixed"
    assert [rules[f"AGENTS.md:{line}"]["case"] for line in fixture.facts["removed_lines"]] == [
        "removed",
        "removed",
        "removed",
        "removed",
    ]


# --- AC-E.11 ---------------------------------------------------------------------------------


def test_ac_e_11_instruction_only_pr(tmp_path: Path) -> None:
    """AC-E.11: only the added contradicted rule is listed; the edited sentence is not."""
    fixture = fx.e_11_doc_only(tmp_path)
    fake = out.fake_for(fixture)
    fake.expect_write("POST", "/comments")

    code, summary, report, _stdout = out.run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    body = fake.comment_bodies()[0]
    assert fixture.facts["rule_text"] in body
    assert f"line {fixture.facts['rule_line']}" in body
    assert fixture.facts["edited_sentence"] not in body
    findings = [rule for rule in report["rules"] if rule["case"] in FINDING_CASES]
    assert [rule["id"] for rule in findings] == ["AGENTS.md:12"]


# --- AC-E.13 ---------------------------------------------------------------------------------


def test_ac_e_13_500_findings(tmp_path: Path) -> None:
    """AC-E.13: 500 findings stay within the comment bound and are all in the summary."""
    fx.e_13_500_findings(tmp_path)
    items = tuple(
        rs.item(
            rs.rule(text=f"Use requests for HTTP calls {index}.", line=index),
            causing=(CausingFile("src/big.py", -1, 1),),
            suggestion=rs.replace("Use httpx for HTTP calls", ("httpx", 1)),
        )
        for index in range(1, 501)
    )
    result = rs.result(
        items,
        counts=ReportCounts(stale=500, new_stale=500, rules_changed=500, rules_unchanged=0),
    )
    context = _compare_context(result)
    comment = render_comment(result, previous_comment=False)
    summary = render_summary(result, context)
    annotations = render_annotations(result, context)
    sarif = render_sarif(result)

    assert comment is not None
    assert len(comment) <= 65_536
    assert (
        comment.rstrip("\n")
        .splitlines()[-1]
        .endswith("rules changed status · 0 unchanged · details in the job summary")
    )
    assert "more findings are in the job summary." in comment
    assert summary.count("- `AGENTS.md` line ") == 500
    assert summary.rstrip("\n").splitlines()[-1] == "490 findings not annotated"
    assert len(annotations) == 10
    assert sarif.count('"ruleId"') == 500


# --- AC-E.20 ---------------------------------------------------------------------------------


def test_ac_e_20_duplicate_rule(tmp_path: Path) -> None:
    """AC-E.20: one comment entry at line 3; the summary lists both stated lines."""
    fixture = fx.e_20_dup_lines(tmp_path)
    fake = out.fake_for(fixture)
    fake.expect_write("POST", "/comments")

    code, summary, report, _stdout = out.run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    body = fake.comment_bodies()[0]
    assert body.count('AGENTS.md line 3: "Use httpx for HTTP calls"') == 1
    assert "AGENTS.md line 20:" not in body
    assert "`AGENTS.md` line 3 (also at line 20):" in summary
    rule = out.rules(report)["AGENTS.md:3"]
    assert rule["also_at"] == [20]


@pytest.mark.parametrize(
    ("also_at", "also_phrase"),
    [
        ((20, 40), "lines 20 and 40"),
        ((20, 40, 60), "lines 20, 40 and 60"),
    ],
    ids=["three-lines", "four-lines"],
)
def test_ac_e_20_duplicate_rule_many_lines(also_at, also_phrase) -> None:
    """AC-E.20: three or more stated lines use the plural list and the final "and"."""
    rule = rs.rule("Use httpx for HTTP calls", line=3, also_at=also_at)
    result = rs.result((rs.item(rule),))

    summary = render_summary(result, _compare_context(result))

    assert f"`AGENTS.md` line 3 (also at {also_phrase}): `Use httpx for HTTP calls`" in summary


# --- AC-E.21 ---------------------------------------------------------------------------------


def test_ac_e_21_both_ways(tmp_path: Path) -> None:
    """AC-E.21: the two forms in one file conflict and neither warns."""
    fixture = fx.e_21_both_ways(tmp_path)
    fake = out.fake_for(fixture)

    code, summary, _report, stdout = out.run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert fake.comment_bodies() == []
    assert [item for item in out.commands(stdout) if item[0] == "warning"] == []
    assert "## Conflicting rules" in summary
    assert "`AGENTS.md` line 3" in summary
    assert "`AGENTS.md` line 8" in summary
    fake.assert_no_writes()


# --- AC-E.22 ---------------------------------------------------------------------------------


def test_ac_e_22_rerun_idempotent(tmp_path: Path) -> None:
    """AC-E.22: a second identical run leaves one comment and the same body."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = out.fake_for(fixture)
    fake.expect_write("POST", "/comments")
    code, summary, _report, _stdout = out.run_action(tmp_path / "first", fixture, fake)
    assert code == 0, summary
    comment_id = int(fake.comments[0]["id"])
    first_body = fake.comment_bodies()[0]

    fake.expect_write("PATCH", f"/comments/{comment_id}")
    code, summary, _report, _stdout = out.run_action(tmp_path / "second", fixture, fake)

    assert code == 0, summary
    assert [int(comment["id"]) for comment in fake.comments] == [comment_id]
    assert fake.comment_bodies() == [first_body]


# --- AC-E.23 ---------------------------------------------------------------------------------


def test_ac_e_23_draft_pr_payload(tmp_path: Path) -> None:
    """AC-E.23: a draft PR with a case 1 finding still gets the comment."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    assert fixture.pr is not None
    payload = fixture.pr.event_payload(repo_full_name="octo/demo")
    payload["pull_request"]["draft"] = True
    fake = out.fake_for(fixture)
    fake.expect_write("POST", "/comments")

    code, summary, _report, _stdout = out.run_action(
        tmp_path / "run", fixture, fake, payload=payload
    )

    assert code == 0, summary
    assert len(fake.comments) == 1


# --- AC-E.24 ---------------------------------------------------------------------------------


def _bot_payload(fixture: fx.Fixture, login: str) -> dict[str, object]:
    assert fixture.pr is not None
    payload = fixture.pr.event_payload(repo_full_name="octo/demo", author_login=login)
    payload["pull_request"]["user"]["type"] = "Bot"
    return payload


def test_ac_e_24_bot_author_payload(tmp_path: Path) -> None:
    """AC-E.24: a non-Dependabot bot author is not read-only by itself."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = out.fake_for(fixture)
    fake.expect_write("POST", "/comments")

    code, summary, _report, _stdout = out.run_action(
        tmp_path / "run", fixture, fake, payload=_bot_payload(fixture, "renovate[bot]")
    )

    assert code == 0, summary
    assert len(fake.comments) == 1


def test_ac_e_24_renovate_write_token_comment_posted(tmp_path: Path) -> None:
    """AC-E.24: a Renovate PR with a write token posts the comment."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = out.fake_for(fixture)
    fake.expect_write("POST", "/comments")

    code, summary, _report, _stdout = out.run_action(
        tmp_path / "run", fixture, fake, payload=_bot_payload(fixture, "renovate[bot]")
    )

    assert code == 0, summary
    assert len(fake.ours()) == 1


def test_ac_e_24_dependabot_write_grant_no_comment_write(tmp_path: Path) -> None:
    """AC-E.24: Dependabot is read-only even with a write token; summary and SARIF remain."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = out.fake_for(fixture)

    code, summary, _report, _stdout = out.run_action(
        tmp_path / "run",
        fixture,
        fake,
        inputs={"sarif": "true"},
        payload=_bot_payload(fixture, "dependabot[bot]"),
    )

    assert code == 0, summary
    fake.assert_no_writes()
    assert fake.comment_bodies() == []
    assert "`AGENTS.md` line 9" in summary
    artifacts = {
        path.name: path.read_bytes()
        for path in (tmp_path / "run" / "temp" / "conventiondrift").iterdir()
        if path.is_file()
    }
    sarif = json.loads(artifacts["results.sarif"])
    assert (
        sarif["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"][
            "uri"
        ]
        == "AGENTS.md"
    )
