"""AC-F6.1 to F6.13 through the Action and CLI entrypoints (CON-40 slice S2).

Expected values come from SPEC.md §7.6 and the approved AC-F6.7 snapshot, never from the
renderer. The SANDBOX live rows (code-scanning upload, second-push annotation freshness)
belong to CON-56 and are not claimed here.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import jsonschema
import pytest

from conventiondrift.cli import main as cli_main
from fixtures import builders as fx
from spec import output_support as out

_SCHEMA = Path(__file__).resolve().parents[1] / "schema" / "sarif-2.1.0.json"
_COUNT_LINE = re.compile(
    r"^\d+ rules? changed status · \d+ unchanged · details in the job summary$"
)


def _sarif_schema() -> dict[str, object]:
    return json.loads(_SCHEMA.read_text(encoding="utf-8"))


# --- AC-F6.1 ---------------------------------------------------------------------------------


def test_ac_f6_1_single_comment(tmp_path: Path) -> None:
    """AC-F6.1: a PR with a finding has exactly one conventiondrift comment."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = out.fake_for(fixture)
    fake.expect_write("POST", "/comments")

    code, summary, _report, _stdout = out.run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert len(fake.comments) == 1
    assert len(fake.ours()) == 1


# --- AC-F6.2 ---------------------------------------------------------------------------------


def test_ac_f6_2_update_in_place(tmp_path: Path) -> None:
    """AC-F6.2: a second push updates the same comment ID and still leaves one comment."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = out.fake_for(fixture)
    fake.expect_write("POST", "/comments")
    code, summary, _report, _stdout = out.run_action(tmp_path / "first", fixture, fake)
    assert code == 0, summary
    first_id = int(fake.comments[0]["id"])
    first_body = fake.comment_bodies()[0]

    extra = "".join(
        f"def extra_{index}(url: str) -> object:\n    return httpx.get(url, timeout=5)\n\n\n"
        for index in range(1, 3)
    )
    head = fixture.repo.commit_files(
        "Add two more httpx sites",
        {"src/api/extra.py": f'"""Extra."""\nimport httpx\n\n\n{extra}'},
        date=fx.T + dt.timedelta(hours=1),
    )
    assert fixture.pr is not None
    pr = fixture.repo.pull_request(
        number=fixture.pr.number, base_branch="main", head_branch="feature/httpx-client"
    )
    assert pr.head == head
    fixture = fx.Fixture("f5_1_second_push", fixture.repo, pr)

    fake.head_sha = pr.head
    fake.expect_write("PATCH", f"/comments/{first_id}")
    code, summary, report, _stdout = out.run_action(tmp_path / "second", fixture, fake)

    assert code == 0, summary
    assert [int(comment["id"]) for comment in fake.comments] == [first_id]
    body = fake.comment_bodies()[0]
    assert body != first_body
    assert "After this PR:  0 of 42" in body
    assert out.rules(report)["AGENTS.md:9"]["head"]["overall"]["relevant"] == 42


# --- AC-F6.8 ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("factory", "line"),
    [
        (lambda path: fx.f5_1_requests_to_httpx(path), 9),
        (lambda path: fx.f5_2_print_rule_added(path), 12),
    ],
    ids=["f5_1", "f5_2"],
)
def test_ac_f6_8_annotation_exact_line(factory, line: int, tmp_path: Path) -> None:
    """AC-F6.8: the warning annotation names AGENTS.md at the rule's exact line."""
    fixture = factory(tmp_path)
    fake = out.fake_for(fixture)
    fake.expect_write("POST", "/comments")

    code, summary, _report, stdout = out.run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    warnings = [item for item in out.commands(stdout) if item[0] == "warning"]
    assert len(warnings) == 1, warnings
    _command, props, _message = warnings[0]
    assert props["file"] == "AGENTS.md"
    assert props["line"] == str(line)


# --- AC-F6.9 ---------------------------------------------------------------------------------


def test_ac_f6_9_summary_sections(tmp_path: Path) -> None:
    """AC-F6.9: every verdict with both adherences, Not verifiable, Skipped files, 2 stale."""
    fixture = fx.f6_9_all_verdicts(tmp_path)

    code, summary, report, _stdout = out.run_action(
        tmp_path / "run", fixture, fake=out.fake_for(fixture)
    )

    assert code == 0, summary
    facts = fixture.facts
    for name, show_line in (
        ("logging_a", "line 1"),
        ("logging_b", "line 2"),
        ("http", "line 3"),
        ("tests", "line 4"),
        ("format", "line 5"),
        ("money", "line 6"),
        ("unrecognized", "line 7"),
    ):
        rule = facts["rules"][name]
        assert f"`AGENTS.md` {show_line}:" in summary
        assert rule["verdict"] in summary
        assert f"head {rule['verdict']}" in summary
        assert f"base {rule['verdict']}" in summary
        overall = rule["overall"]
        assert f"overall {overall[0]} of {overall[1]}" in summary
    assert "## Not verifiable" in summary
    assert "`AGENTS.md` line 7: `Always keep functions small`" in summary
    assert "## Skipped files" in summary
    assert f"`{facts['skipped_file']}`: {facts['skipped_reason']}" in summary
    assert facts["preexisting_text"] in summary
    assert report["counts"]["stale"] == 2
    assert sum(rule["case"] == "pre-existing-stale" for rule in report["rules"]) == 2


# --- AC-F6.10 --------------------------------------------------------------------------------


def test_ac_f6_10_one_result_per_finding(tmp_path: Path) -> None:
    """AC-F6.10: the uploaded SARIF validates and has one result at the rule's file and line."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = out.fake_for(fixture)
    fake.expect_write("POST", "/comments")
    fake.expect_write("POST", "/code-scanning/sarifs")

    code, summary, _report, _stdout = out.run_action(
        tmp_path / "run", fixture, fake, inputs={"sarif": "true"}
    )

    assert code == 0, summary
    texts = fake.sarif_texts()
    assert len(texts) == 1
    sarif = json.loads(texts[0])
    jsonschema.validate(sarif, _sarif_schema())
    results = sarif["runs"][0]["results"]
    assert len(results) == 1
    assert results[0]["ruleId"] == "made-stale-by-code"
    location = results[0]["locations"][0]["physicalLocation"]
    assert location["artifactLocation"]["uri"] == "AGENTS.md"
    assert location["region"]["startLine"] == 9


# --- AC-F6.12 --------------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["text", "json", "sarif"])
def test_ac_f6_12_cli_formats(fmt: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """AC-F6.12: text is readable, JSON parses, SARIF validates."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    assert fixture.pr is not None
    args = [
        "check",
        "--repo",
        str(fixture.repo.path),
        "--base",
        fixture.pr.base_tip,
        "--head",
        fixture.pr.head,
    ]
    if fmt != "text":
        args += ["--format", fmt]
    code = cli_main(args)
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""

    if fmt == "text":
        assert "AGENTS.md:9" in captured.out
        assert "Stale" in captured.out
        assert "0 of 40" in captured.out
    elif fmt == "json":
        report = json.loads(captured.out)
        assert out.rules(report)["AGENTS.md:9"]["head"]["verdict"] == "Stale"
    else:
        sarif = json.loads(captured.out)
        jsonschema.validate(sarif, _sarif_schema())
        assert len(sarif["runs"][0]["results"]) == 1


# --- AC-F6.13 --------------------------------------------------------------------------------


def test_ac_f6_13_annotation_cap(tmp_path: Path) -> None:
    """AC-F6.13: 10 annotations in order, all 12 in comment and SARIF, 2 not annotated."""
    fixture = fx.f6_13_twelve_findings(tmp_path)
    fake = out.fake_for(fixture)
    fake.expect_write("POST", "/comments")
    fake.expect_write("POST", "/code-scanning/sarifs")

    code, summary, report, stdout = out.run_action(
        tmp_path / "run", fixture, fake, inputs={"sarif": "true"}
    )

    assert code == 0, summary
    warnings = [item for item in out.commands(stdout) if item[0] == "warning"]
    assert len(warnings) == 10
    assert [int(props["line"]) for _command, props, _message in warnings] == list(range(1, 11))
    body = fake.comment_bodies()[0]
    assert body.count("⚠️ AGENTS.md line") == 12
    assert _COUNT_LINE.match(body.rstrip("\n").splitlines()[-1])
    sarif = json.loads(fake.sarif_texts()[0])
    jsonschema.validate(sarif, _sarif_schema())
    assert len(sarif["runs"][0]["results"]) == 12
    assert summary.count("- `AGENTS.md` line ") == 12
    assert summary.rstrip("\n").splitlines()[-1] == "2 findings not annotated"
    assert report["counts"]["stale"] == 12
