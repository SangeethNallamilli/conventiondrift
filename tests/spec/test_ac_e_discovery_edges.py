"""AC-E discovery/encoding edge cases (CON-30 PR 3): E.1, E.2, E.5, E.15, E.16, E.18.

Black box over the real CLI and the Action: the fixtures are built with
``fixtures.gitrepo.GitRepo`` and the Action runs through the testkit's fake GitHub.
AC-E.14 is covered by ``test_ac_f3_checkers.py::test_ac_f3_13_syntax_error_file_is_skipped_and_reported``
(SPEC: AC-F3.13 is "see AC-E.14"), so it is not duplicated here.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from conventiondrift import action
from conventiondrift_testkit.fake_gh import FakeGitHub
from conventiondrift_testkit.report_sites import decode_sites
from fixtures.gitrepo import GitRepo
from unit import action_support

BASE_DATE = "2026-01-01T12:00:00+00:00"
HEAD_DATE = "2026-01-02T12:00:00+00:00"

RULE_PRINT = "- Use logging, not print.\n"
PRINT_SITE = "print('x')\n"
LOGGER_SITE = "import logging\nlogger = logging.getLogger(__name__)\nlogger.info('x')\n"

RULES_FIVE = (
    "- Use logging, not print.\n"
    "- Use httpx for HTTP calls.\n"
    "- Use pytest, not unittest.\n"
    "- Use f-strings for string formatting.\n"
    "- Always use type hints.\n"
)


def _repo(root: Path, name: str, files: dict[str, str | bytes]) -> GitRepo:
    repo = GitRepo.init(root / name)
    repo.commit_files("initial", files, date=BASE_DATE)
    return repo


def _clean_env(home: Path) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("PYTHON", "GIT_", "GITHUB_", "COVERAGE", "CONVENTIONDRIFT"))
        and "API_KEY" not in k
        and not k.endswith("_TOKEN")
    }
    # See test_ac_f4_window._clean_env: pin the checkout, not an installed copy.
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    home.mkdir(parents=True, exist_ok=True)
    env["HOME"] = str(home)
    env["PYTHONUTF8"] = "1"
    return env


def _scan(repo: GitRepo, tmp_path: Path, *extra: str) -> tuple[int, dict[str, Any], str]:
    """Run the real CLI; return (exit code, JSON report, summary text)."""
    out = tmp_path / "report.json"
    summary = tmp_path / "summary.md"
    proc = subprocess.run(  # noqa: S603 - argv list, no shell
        [
            sys.executable,
            "-m",
            "conventiondrift",
            "scan",
            "--repo",
            str(repo.path),
            "--format",
            "json",
            "--output",
            str(out),
            "--summary-out",
            str(summary),
            *extra,
        ],
        cwd=tmp_path,
        env=_clean_env(tmp_path / "home"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    doc = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    text = summary.read_text(encoding="utf-8") if summary.exists() else ""
    return proc.returncode, doc, text


def _run_action(
    repo: GitRepo, tmp_path: Path, *, payload: dict[str, Any] | None = None
) -> tuple[int, str, dict[str, Any], list[Any]]:
    """Drive ``action.main`` against the fake GitHub; return code, summary, report, writes."""
    fake = FakeGitHub()
    stdout = io.BytesIO()
    env = action_support.runner_env(tmp_path, repo.path, inputs={"sarif": "false"}, payload=payload)
    code = action.main(env=env, components=fake.components(env=env, stdout=stdout))
    artifacts = action_support.artifacts(env)
    report = json.loads(artifacts["report.json"]) if "report.json" in artifacts else {}
    return code, action_support.summary(env), report, fake.writes()


def _skipped(doc: dict[str, Any]) -> dict[str, str]:
    return {item["path"]: item["reason"] for item in doc.get("skipped_files", [])}


# --- AC-E.1: no instruction file, with or without Python code -----------------------------------


def test_ac_e_1_no_instruction_file_without_python(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "e_1", {"README.md": "docs\n"})
    repo.commit_files("head", {"README.md": "docs, edited\n"}, date=HEAD_DATE)

    # The Action half: success, the summary says so, and nothing is written.
    code, summary, report, writes = _run_action(repo, tmp_path / "action")
    assert code == 0, "AC-E.1: the step succeeds"
    assert "No instruction files found" in summary, (
        "AC-E.1: the summary says no instruction files were found"
    )
    assert report.get("rules") == [], "AC-E.1: no rule was reported"
    assert writes == [], "AC-E.1: there is no comment"

    # The CLI half on the same tree (no Python code at all).
    cli_code, doc, cli_summary = _scan(repo, tmp_path / "cli")
    assert cli_code == 0, "AC-E.1: scan succeeds"
    assert "No instruction files found" in cli_summary, "AC-E.1: scan summary says so"
    assert doc.get("rules") == [], "AC-E.1: scan reports no rule"


# --- AC-E.2: prose-only instruction file --------------------------------------------------------
# CON-85 added the stable per-file summary line "`AGENTS.md`: 0 rules recognized." for an
# instruction file with no recognized rules; the strict xfail is removed in the same change.


def test_ac_e_2_prose_only_instruction_file(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        "e_2",
        {
            "AGENTS.md": (
                "This document explains the team's habits in friendly prose.\n"
                "We like short functions, clear names, and calm reviews.\n"
            ),
            "src/app.py": LOGGER_SITE,
        },
    )
    code, doc, summary = _scan(repo, tmp_path)
    assert code == 0, "AC-E.2: the step succeeds"
    assert doc.get("rules") == [], "AC-E.2: no rule is recognized"
    assert "0 rules recognized" in summary, "AC-E.2: the summary says 0 rules were recognized"


def test_ac_e_2_rule_with_a_disabled_checker_is_recognized_not_zero_rules(
    tmp_path: Path,
) -> None:
    """CON-85 follow-up: money is off by default, but AGENTS.md still has a recognized rule.

    The summary shows the disabled-money note and must not also claim 0 rules recognized.
    """
    repo = _repo(
        tmp_path,
        "e_2_disabled_checker",
        {
            "AGENTS.md": "- Store money as integer cents.\n",
            "src/app.py": LOGGER_SITE,
        },
    )
    code, doc, summary = _scan(repo, tmp_path)
    assert code == 0
    assert [rule["file"] for rule in doc.get("rules", [])] == ["AGENTS.md"]
    assert "Checker money is experimental, off by default." in summary
    assert "0 rules recognized" not in summary


# --- AC-E.5: a monorepo PR touching only one folder ---------------------------------------------


def test_ac_e_5_monorepo_scope_isolates_untouched_folder(tmp_path: Path) -> None:
    files: dict[str, str | bytes] = {
        "services/a/CLAUDE.md": "- Use httpx for HTTP calls.\n",
        "services/a/client.py": "import httpx\n" + "httpx.get('http://x')\n" * 6,
        # A test file in the other folder: if the services/b rule lost its scope, this
        # would add contradicting sites and fail the per-folder assertion.
        "services/a/test_a.py": (
            "import unittest\n\n\nclass A(unittest.TestCase):\n"
            "    def test_x(self) -> None:\n        pass\n"
        ),
        "services/b/CLAUDE.md": "- Use pytest, not unittest.\n",
        "services/b/test_app.py": (
            "import unittest\n\n\nclass T(unittest.TestCase):\n"
            "    def test_x(self) -> None:\n        pass\n"
        )
        * 6,
        # An HTTP site in the other folder: if the services/a rule lost its scope, this
        # would add a site and fail the per-folder assertion.
        "services/b/client.py": "import requests\nrequests.get('http://x')\n",
        "README.md": "docs\n",
    }
    repo = _repo(tmp_path, "e_5", files)
    repo.start_pr_branch("pr")
    # The PR touches services/a only: one more following httpx site, adherence unchanged.
    repo.commit_files(
        "head: touch services/a only",
        {"services/a/client.py": "import httpx\n" + "httpx.get('http://x')\n" * 7},
        date=HEAD_DATE,
    )
    repo.advance_base("main", {"README.md": "base moved on\n"}, date=HEAD_DATE)
    pr = repo.pull_request(number=1, base_branch="main", head_branch="pr")

    code, _summary, report, writes = _run_action(
        repo, tmp_path / "action", payload=pr.event_payload()
    )
    assert code == 0, "AC-E.5: the step succeeds"
    rules = {r["checker"]: r for r in report.get("rules", [])}
    assert set(rules) == {"http-client", "test-framework"}, "AC-E.5: both scoped rules are reported"

    for checker, folder in (("http-client", "services/a/"), ("test-framework", "services/b/")):
        rule = rules[checker]
        sites = decode_sites(rule["head"]["sites"])
        assert sites, f"AC-E.5: {checker} lists its sites"
        assert all(row[1].startswith(folder) for row in sites), (
            f"AC-E.5: {checker} sites come only from {folder}"
        )

    assert rules["test-framework"]["case"] == "pre-existing-stale", (
        "AC-E.5: the untouched services/b rule has no finding, only its pre-existing verdict"
    )
    assert writes == [], "AC-E.5: no comment for a PR that changes no verdict"


# --- AC-E.15: non-UTF-8 and BOM handling --------------------------------------------------------


def test_ac_e_15_not_decodable_and_bom_handling(tmp_path: Path) -> None:
    files: dict[str, str | bytes] = {
        # Latin-1 without a declaration: 0xE9 is not valid UTF-8, so the file is skipped.
        "bad.py": b"value = '\xe9'\n",
        # UTF-16 with a BOM: "not decodable" (the BOM is checked before the NUL rule).
        "AGENTS.md": "- Use logging, not print.\n".encode("utf-16"),
        # A second instruction file so a rule still exists after AGENTS.md is skipped.
        "CLAUDE.md": RULE_PRINT,
        # A valid PEP 263 declaration: analyzed, and its print is a site.
        "pep263.py": b"# -*- coding: latin-1 -*-\nvalue = '\xe9'\nprint('x')\n",
        # A UTF-8 BOM is allowed and ignored: analyzed, and its print is a site.
        "bom.py": b"\xef\xbb\xbf" + PRINT_SITE.encode("utf-8"),
        "clean.py": LOGGER_SITE,
    }
    code, doc, summary = _scan(_repo(tmp_path, "e_15", files), tmp_path)

    assert code == 0, "AC-E.15: the run succeeds"
    skipped = _skipped(doc)
    assert skipped.get("bad.py") == "not decodable", "AC-E.15: Latin-1 file is not decodable"
    assert skipped.get("AGENTS.md") == "not decodable", "AC-E.15: UTF-16 BOM file is not decodable"
    assert "## Skipped files" in summary, "AC-E.15: the summary lists skipped files"
    assert "bad.py" in summary and "AGENTS.md" in summary, "AC-E.15: both paths are listed"

    rule = next(r for r in doc["rules"] if r["checker"] == "logging")
    site_files = {row[1] for row in decode_sites(rule["head"]["sites"])}
    assert {"pep263.py", "bom.py"} <= site_files, (
        "AC-E.15: the PEP 263 file and the UTF-8 BOM file are analyzed"
    )


# --- AC-E.16: binary files ---------------------------------------------------------------------


def test_ac_e_16_binary_instruction_and_python_files(tmp_path: Path) -> None:
    files: dict[str, str | bytes] = {
        "AGENTS.md": b"\x00\x01binary instruction\x00",
        "x.py": b"\x00\x01\x02\x03",
        "CLAUDE.md": RULE_PRINT,
        "ok.py": LOGGER_SITE,
    }
    code, doc, summary = _scan(_repo(tmp_path, "e_16", files), tmp_path)

    assert code == 0, "AC-E.16: the run succeeds"
    skipped = _skipped(doc)
    assert skipped.get("AGENTS.md") == "binary", "AC-E.16: the binary AGENTS.md is skipped"
    assert skipped.get("x.py") == "binary", "AC-E.16: the binary x.py is skipped"
    assert "## Skipped files" in summary, "AC-E.16: the summary lists the skipped files"
    rule = next(r for r in doc["rules"] if r["checker"] == "logging")
    assert [row[1] for row in decode_sites(rule["head"]["sites"])] == ["ok.py"], (
        "AC-E.16: the valid file is still analyzed"
    )


# --- AC-E.18: rules but no Python code ---------------------------------------------------------


def test_ac_e_18_no_python_code_five_insufficient_rules(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "e_18", {"AGENTS.md": RULES_FIVE, "README.md": "docs\n"})
    repo.commit_files("head", {"README.md": "docs, edited\n"}, date=HEAD_DATE)

    code, summary, report, writes = _run_action(repo, tmp_path / "action")

    assert code == 0, "AC-E.18: the step succeeds"
    rules = report.get("rules", [])
    assert len(rules) == 5, "AC-E.18: all five rules are reported"
    for rule in rules:
        assert rule["head"]["verdict"] == "Insufficient data", (
            f"AC-E.18: {rule['checker']} is Insufficient data"
        )
    assert "No Python files found" in summary, "AC-E.18: the summary says no Python files"
    assert writes == [], "AC-E.18: there is no comment"
