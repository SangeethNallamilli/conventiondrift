"""AC-F9.9, F9.10, F9.12-F9.15 through the Action entrypoint (CON-41 slice S3).

Each case drives ``conventiondrift.action.main`` over a real-git fixture with the runner
environment emulated by ``unit.action_support`` and the GitHub API served by the
stateful ``FakeGitHub``. The assertions sit at the user-visible surfaces: the exit
status, the report, the comment body, the workflow-command annotations and the job
summary.

Policy wording already pinned by the unit suites is reused here (``## Ignored``,
``## Takes effect after merge`` and ``takes effect after merge``); no new snapshot
file or new product sentence is introduced.

The Action-level behaviours are claimed here. The CLI and scan-mode variants called
out by SC-2.40 are not part of this slice and are not claimed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from conventiondrift_testkit.report_sites import decode_sites
from fixtures import builders as fx
from fixtures.gitrepo import GitRepo, days_before
from spec import output_support as out

T = fx.T
STALE_20 = "version: 1\nthresholds: {stale: {overall: 20, recent: 20}}\n"
STALE_5 = "version: 1\nthresholds: {stale: {overall: 5, recent: 5}}\n"


def _module(imports: str, lines: list[str]) -> str:
    return f'"""Fixture module."""\n{imports}\n\n' + "\n".join(lines) + "\n"


def _logging(following: int, contradicting: int) -> str:
    lines = ["logger = logging.getLogger(__name__)", ""]
    lines += [f'logger.info("f{k}")' for k in range(following)]
    lines += [f'print("c{k}")' for k in range(contradicting)]
    return _module("import logging", lines)


def _http(httpx_n: int, requests_n: int) -> str:
    lines = ['"""HTTP calls."""', "import httpx", "import requests", ""]
    for k in range(httpx_n):
        lines += [f"def h{k}(url: str) -> object:", "    return httpx.get(url)", "", ""]
    for k in range(requests_n):
        lines += [f"def r{k}(url: str) -> object:", "    return requests.get(url)", "", ""]
    return "\n".join(lines)


def _typed(n: int) -> str:
    lines = ['"""Annotated functions."""', ""]
    for k in range(n):
        lines += [f"def f{k}(x: int) -> int:", "    return x", "", ""]
    return "\n".join(lines)


def _pytest(n: int) -> str:
    lines = ['"""Tests."""', "import pytest", ""]
    for k in range(n):
        lines += [f"def test_p{k}():", "    assert True", "", ""]
    return "\n".join(lines)


def _unittest(n: int) -> str:
    lines = ['"""Tests."""', "import unittest", ""]
    for k in range(n):
        lines += [f"class U{k}(unittest.TestCase):", "    pass", "", ""]
    return "\n".join(lines)


def _build(
    root: Path,
    name: str,
    base: dict[str, str],
    head: dict[str, str],
    *,
    base_tip: dict[str, str] | None = None,
) -> fx.Fixture:
    """A PR over ``base``; its join point is ``base`` and its head commits are at T-30d/T."""
    repo = GitRepo.init(root / name)
    repo.commit_files(f"{name}: base", base, date=days_before(T, 200))
    repo.start_pr_branch("feature", "main")
    repo.commit_files(f"{name}: PR head", head, date=days_before(T, 30))
    repo.commit_files(f"{name}: PR docs", {"docs/pr.md": "PR docs\n"}, date=T)
    repo.advance_base(
        "main",
        base_tip or {"docs/base.md": "base moved on\n"},
        date=days_before(T, 2),
    )
    pr = repo.pull_request(number=1, base_branch="main", head_branch="feature")
    return fx.Fixture(name, repo, pr)


def _run(
    fixture: fx.Fixture,
    root: Path,
    inputs: dict[str, str],
    *,
    expect_comment: bool,
):
    """One Action run; returns (exit, summary, report, stdout, fake)."""
    fake = out.fake_for(fixture)
    if expect_comment:
        fake.expect_write("POST", "/comments")
    code, summary, report, stdout = out.run_action(root / "run", fixture, fake, inputs=inputs)
    return code, summary, report, stdout, fake


def _warnings(stdout: str) -> list[tuple[str, dict[str, str], str]]:
    return [item for item in out.commands(stdout) if item[0] == "warning"]


def _assert_silent(fake, stdout: str) -> None:
    assert _warnings(stdout) == [], "no annotation may warn"
    assert fake.comment_bodies() == [], "no comment entry may exist"
    fake.assert_no_writes()


# --- AC-F9.9 ---------------------------------------------------------------------------------


def f9_9_full_config(root: Path) -> fx.Fixture:
    """Thresholds, an exclude, a disabled type-hints checker and one ignore by file+line."""
    config = (
        "version: 1\n"
        "thresholds: {min-sites: 2}\n"
        "exclude: [legacy/]\n"
        "checkers: {type-hints: {enabled: false}}\n"
        "ignore: [{file: AGENTS.md, line: 4}]\n"
    )
    return _build(
        root,
        "f9_9_full_config",
        {
            "AGENTS.md": (
                "- Use logging, not print.\n"
                "- Always use type hints.\n"
                "- Use httpx for HTTP calls.\n"
                "- Use pytest, not unittest.\n"
            ),
            "src/log.py": _logging(2, 0),
            "src/hints.py": _typed(5),
            "src/api.py": _http(5, 0),
            "legacy/old.py": _http(0, 5),
            "tests/test_app.py": _pytest(5),
        },
        {
            ".conventiondrift.yml": config,
            "tests/test_app.py": _unittest(5),
        },
    )


def test_ac_f9_9_config_effects(tmp_path: Path) -> None:
    """AC-F9.9: every setting in one config takes effect end to end."""
    fixture = f9_9_full_config(tmp_path)
    code, summary, report, stdout, fake = _run(
        fixture, tmp_path, {"comment": "true", "sarif": "false"}, expect_comment=False
    )

    assert code == 0, summary
    _assert_silent(fake, stdout)
    rules = out.rules(report)

    # thresholds: two sites pass only because min-sites is 2 (default 5 would be Insufficient).
    logging_rule = rules["AGENTS.md:1"]
    assert logging_rule["head"]["verdict"] == "Holds"
    overall = logging_rule["head"]["overall"]
    assert (overall["following"], overall["contradicting"], overall["relevant"]) == (2, 0, 2)

    # exclude: the legacy sites no longer count, so 5 of 5 Holds rather than 5 of 10.
    http_rule = rules["AGENTS.md:3"]
    assert http_rule["head"]["verdict"] == "Holds"
    overall = http_rule["head"]["overall"]
    assert (overall["following"], overall["contradicting"], overall["relevant"]) == (5, 0, 5)
    assert all(not row[1].startswith("legacy/") for row in decode_sites(http_rule["head"]["sites"]))

    # disabled type-hints: the checker never runs, so its rule falls to Not verifiable and
    # the summary carries the existing checker-off note; no warning is produced.
    assert "Checker type-hints is disabled, off by default." in summary
    assert rules["AGENTS.md:2"]["head"]["verdict"] == "Not verifiable"

    # per-rule ignore by file and line: no warning, listed under Ignored, never counted.
    ignored_rule = rules["AGENTS.md:4"]
    assert ignored_rule["ignored"] is True
    assert "## Ignored" in summary
    assert "`AGENTS.md` line 4" in summary
    assert report["counts"]["stale"] == 0
    assert report["counts"]["new_stale"] == 0


# --- AC-F9.10 --------------------------------------------------------------------------------


def f9_10_marker(root: Path) -> fx.Fixture:
    """A case 1 rule made Stale while its line carries the I-7 inline ignore marker."""
    return _build(
        root,
        "f9_10_marker",
        {"AGENTS.md": "- Use logging, not print.\n", "src/app.py": _logging(5, 0)},
        {
            "AGENTS.md": "- Use logging, not print. <!-- conventiondrift: ignore -->\n",
            "src/app.py": _logging(0, 5),
        },
    )


def test_ac_f9_10_inline_ignore(tmp_path: Path) -> None:
    """AC-F9.10: the inline marker silences a case 1 finding and the summary says ignored."""
    fixture = f9_10_marker(tmp_path)
    code, summary, report, stdout, fake = _run(
        fixture, tmp_path, {"comment": "true", "sarif": "false"}, expect_comment=False
    )

    assert code == 0, summary
    _assert_silent(fake, stdout)
    rule = out.rules(report)["AGENTS.md:1"]
    assert rule["ignored"] is True
    assert "## Ignored" in summary
    assert "`AGENTS.md` line 1" in summary
    assert report["counts"]["stale"] == 0


# --- AC-F9.12 --------------------------------------------------------------------------------


def f9_12_pr_changes_config(root: Path, variant: str) -> fx.Fixture:
    """A gated PR that loosens one base setting while it also makes rule R Stale."""
    if variant == "thresholds":
        return _build(
            root,
            "f9_12_thresholds",
            {
                ".conventiondrift.yml": STALE_20,
                "AGENTS.md": "- Use logging, not print.\n",
                "src/app.py": _logging(20, 0),
            },
            {".conventiondrift.yml": STALE_5, "src/app.py": _logging(1, 19)},
        )
    if variant == "disable":
        head_config = STALE_20 + "checkers: {http-client: {enabled: false}}\n"
        return _build(
            root,
            "f9_12_disable",
            {
                ".conventiondrift.yml": STALE_20,
                "AGENTS.md": "- Use httpx for HTTP calls.\n",
                "src/api.py": _http(20, 0),
            },
            {".conventiondrift.yml": head_config, "src/api.py": _http(0, 20)},
        )
    if variant == "ignore":
        head_config = STALE_20 + "ignore: [{file: AGENTS.md, line: 1}]\n"
        return _build(
            root,
            "f9_12_ignore",
            {
                ".conventiondrift.yml": STALE_20,
                "AGENTS.md": "- Use logging, not print.\n",
                "src/app.py": _logging(20, 0),
            },
            {".conventiondrift.yml": head_config, "src/app.py": _logging(0, 20)},
        )
    raise ValueError(variant)


# The ids and their order are the ones TRACEABILITY.md pins for AC-F9.12.
@pytest.mark.parametrize("variant", ["thresholds", "disable", "ignore"])
def test_ac_f9_12_base_policy_when_gating(variant: str, tmp_path: Path) -> None:
    """AC-F9.12: base policy wins, R is reported, the step fails, the change is noted."""
    fixture = f9_12_pr_changes_config(tmp_path / variant, variant)
    code, summary, report, stdout, fake = _run(
        fixture,
        tmp_path / variant,
        {"comment": "true", "sarif": "false", "fail-on": "new-stale"},
        expect_comment=True,
    )

    assert code == 1, summary
    assert report["policy"]["source"] == "base"
    rule = out.rules(report)["AGENTS.md:1"]
    assert rule["head"]["verdict"] == "Stale"
    assert rule["case"] == "made-stale-by-code"
    assert len(_warnings(stdout)) == 1
    assert len(fake.comment_bodies()) == 1
    setting = {
        "thresholds": "thresholds in the config file",
        "disable": "checkers.http-client in the config file",
        "ignore": "ignore in the config file",
    }[variant]
    assert "## Takes effect after merge" in summary
    assert setting in summary
    assert "takes effect after merge" in summary


def test_ac_f9_12_gated_policy_from_base_tip_not_merge_base(tmp_path: Path) -> None:
    """AC-F9.12 / SC-2.39: the base tip's tightened thresholds apply, not the merge base's."""
    fixture = _build(
        tmp_path,
        "f9_12_base_tip",
        {
            ".conventiondrift.yml": STALE_20,
            "AGENTS.md": "- Use logging, not print.\n",
            "src/app.py": _logging(20, 0),
        },
        {".conventiondrift.yml": STALE_5, "src/app.py": _logging(1, 19)},
        base_tip={".conventiondrift.yml": STALE_5, "docs/base.md": "base moved on\n"},
    )
    code, summary, report, stdout, fake = _run(
        fixture,
        tmp_path,
        {"comment": "true", "sarif": "false", "fail-on": "new-stale"},
        expect_comment=False,
    )

    assert code == 0, summary
    assert report["policy"]["source"] == "base"
    rule = out.rules(report)["AGENTS.md:1"]
    assert rule["head"]["verdict"] == "Contested", "the merge base's 20/20 would make this Stale"
    _assert_silent(fake, stdout)
    assert "## Takes effect after merge" not in summary


# --- AC-F9.13 --------------------------------------------------------------------------------


def f9_13_pr_adds_marker(root: Path) -> fx.Fixture:
    """A gated PR that makes R Stale and adds the inline marker to R's line."""
    return _build(
        root,
        "f9_13_pr_adds_marker",
        {
            ".conventiondrift.yml": STALE_20,
            "AGENTS.md": "- Use logging, not print.\n",
            "src/app.py": _logging(20, 0),
        },
        {
            "AGENTS.md": "- Use logging, not print. <!-- conventiondrift: ignore -->\n",
            "src/app.py": _logging(0, 20),
        },
    )


def test_ac_f9_13_new_inline_ignore_not_applied(tmp_path: Path) -> None:
    """AC-F9.13: a marker added by the PR does not silence R this run."""
    fixture = f9_13_pr_adds_marker(tmp_path)
    code, summary, report, stdout, fake = _run(
        fixture,
        tmp_path,
        {"comment": "true", "sarif": "false", "fail-on": "new-stale"},
        expect_comment=True,
    )

    assert code == 1, summary
    rule = out.rules(report)["AGENTS.md:1"]
    assert rule["ignored"] is False
    assert rule["head"]["verdict"] == "Stale"
    assert len(_warnings(stdout)) == 1
    assert len(fake.comment_bodies()) == 1
    assert "inline ignore markers in AGENTS.md" in summary
    assert "takes effect after merge" in summary


# --- AC-F9.14 --------------------------------------------------------------------------------


def f9_14_pr_changes_config(root: Path) -> fx.Fixture:
    """fail-on none: the PR tightens thresholds to 5/5 and marks Q ignored."""
    return _build(
        root,
        "f9_14_pr_changes_config",
        {
            ".conventiondrift.yml": STALE_20,
            "AGENTS.md": "- Use logging, not print.\n",
            "src/app.py": _logging(20, 0),
        },
        {
            ".conventiondrift.yml": STALE_5,
            "AGENTS.md": "- Use logging, not print. <!-- conventiondrift: ignore -->\n",
            "src/app.py": _logging(1, 19),
        },
    )


def test_ac_f9_14_head_policy_when_none(tmp_path: Path) -> None:
    """AC-F9.14: with fail-on none the head policy applies: 5/5 and Q ignored, exit 0."""
    fixture = f9_14_pr_changes_config(tmp_path)
    code, summary, report, stdout, fake = _run(
        fixture, tmp_path, {"comment": "true", "sarif": "false"}, expect_comment=False
    )

    assert code == 0, summary
    assert report["policy"]["source"] == "head"
    rule = out.rules(report)["AGENTS.md:1"]
    assert rule["head"]["verdict"] == "Contested", "the base 20/20 would make this Stale"
    assert rule["ignored"] is True
    assert "## Ignored" in summary
    _assert_silent(fake, stdout)
    assert "## Takes effect after merge" not in summary


# --- AC-F9.15 --------------------------------------------------------------------------------


def f9_15_config_fail_on(root: Path) -> fx.Fixture:
    """Base config gates with new-stale; the PR changes it to none and makes R Stale."""
    return _build(
        root,
        "f9_15_config_fail_on",
        {
            ".conventiondrift.yml": "version: 1\nfail-on: new-stale\n",
            "AGENTS.md": "- Use logging, not print.\n",
            "src/app.py": _logging(20, 0),
        },
        {
            ".conventiondrift.yml": "version: 1\nfail-on: none\n",
            "src/app.py": _logging(0, 20),
        },
    )


def test_ac_f9_15_fail_on_from_base(tmp_path: Path) -> None:
    """AC-F9.15: with no input the base config's new-stale gates and the change is noted."""
    fixture = f9_15_config_fail_on(tmp_path)
    code, summary, report, stdout, fake = _run(
        fixture, tmp_path, {"comment": "true", "sarif": "false"}, expect_comment=True
    )

    assert code == 1, summary
    assert report["policy"]["source"] == "base"
    assert out.rules(report)["AGENTS.md:1"]["head"]["verdict"] == "Stale"
    assert len(_warnings(stdout)) == 1
    assert len(fake.comment_bodies()) == 1
    assert "fail-on in the config file" in summary
    assert "takes effect after merge" in summary


def test_ac_f9_15_input_precedence(tmp_path: Path) -> None:
    """AC-F9.15: an explicit Action input beats the base config and suppresses its note."""
    fixture = f9_15_config_fail_on(tmp_path)
    code, summary, report, stdout, fake = _run(
        fixture,
        tmp_path,
        {"comment": "true", "sarif": "false", "fail-on": "none"},
        expect_comment=True,
    )

    assert code == 0, f"fail-on none must override the base config's new-stale: {summary}"
    assert report["policy"]["source"] == "head"
    rule = out.rules(report)["AGENTS.md:1"]
    assert rule["head"]["verdict"] == "Stale", "the finding still exists; only gating is off"
    assert len(_warnings(stdout)) == 1
    assert len(fake.comment_bodies()) == 1
    assert "## Takes effect after merge" not in summary
