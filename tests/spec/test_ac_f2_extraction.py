"""Black-box AC-F2 spec tests (CON-30 PR 1): extract rules (SPEC.md §7.2).

Expected values come from the SPEC.md AC wording only: the five bullet shapes and their
checkers (AC-F2.3), the paragraph sentence on line 3 (AC-F2.4), the eight canonical
sentences and their single-checker mapping (AC-F2.5), the ambiguity rule (AC-F2.6), the
summary-only "Not verifiable" listing (AC-F2.7) and the exact JSON line numbers
(AC-F2.8). AC-F2.1 is the offline guarantee: the testkit's in-process egress monitor
(``conventiondrift_testkit.net_monitor``) wraps a full in-process CLI run and must record
zero connection attempts, while the report stays byte-identical to an unguarded run.

CLI cases run the real ``python -m conventiondrift`` subprocess (the
``test_cli_contract.py`` pattern). AC-F2.7 drives the Action entrypoint against the
testkit's fake GitHub, as the spec/integration level defines it. Scan mode is used
wherever the AC says "a CLI run": it reports the same rule objects (file, line, text,
checker, head side) as compare mode without needing a base revision.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from conventiondrift import action
from conventiondrift.cli import main as cli_main
from conventiondrift_testkit.fake_gh import FakeGitHub
from conventiondrift_testkit.net_monitor import NetworkGuard
from fixtures.gitrepo import GitRepo
from unit import action_support

BASE_DATE = "2026-01-01T12:00:00+00:00"
HEAD_DATE = "2026-01-02T12:00:00+00:00"

HTTPX_SITE = "import httpx\nhttpx.get('http://x')\n"
REQUESTS_SITE = "import requests\nrequests.get('http://x')\n"

# SPEC.md §7.2 AC-F2.3: the five bullet shapes, in file order, and the checkers they map to.
F2_3_BULLETS = (
    "Use httpx, not requests.",
    "Prefer pytest over unittest.",
    "Always use f-strings.",
    "Never use print().",
    "Do not use bare except.",
)
F2_3_CHECKERS = ("http-client", "test-framework", "string-format", "logging", "exceptions")

# SPEC.md §7.2 AC-F2.5: the eight canonical sentences and their single checker.
F2_5_SENTENCES = (
    "Use logging, not print.",
    "Use httpx for HTTP calls.",
    "Use pytest, not unittest.",
    "Store money as integer cents.",
    "Use f-strings for string formatting.",
    "Do not use bare except.",
    "Always use type hints.",
    "Use uv for dependencies.",
)
F2_5_CHECKERS = (
    "logging",
    "http-client",
    "test-framework",
    "money",
    "string-format",
    "exceptions",
    "type-hints",
    "package-manager",
)
MONEY_ON = "version: 1\ncheckers:\n  money:\n    enabled: true\n"

# AC-F2.1: "no model or API-key environment variables are set". These names are the
# common provider keys; any other *_API_KEY / *_TOKEN var is stripped in the child env too.
MODEL_KEY_VARS = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY",
    "GEMINI_API_KEY",
    "AZURE_OPENAI_API_KEY",
    "MISTRAL_API_KEY",
    "COHERE_API_KEY",
    "API_KEY",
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


def _scan_to(repo: GitRepo, tmp_path: Path, out_name: str = "report.json") -> tuple[int, Path]:
    out = tmp_path / out_name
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
        ],
        cwd=tmp_path,
        env=_clean_env(tmp_path / "home"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, f"scan failed: {proc.stderr}"
    return proc.returncode, out


def _scan_json(repo: GitRepo, tmp_path: Path) -> dict[str, Any]:
    _, out = _scan_to(repo, tmp_path)
    return json.loads(out.read_text(encoding="utf-8"))


def _rules(doc: dict[str, Any]) -> list[tuple[int, str | None, str]]:
    return [(r["line"], r["checker"], r["text"]) for r in doc["rules"]]


# --- AC-F2.1: offline, model-free runs give the same results ------------------------------------


def test_ac_f2_1_blocked_network_zero_attempts_and_same_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CLI is pattern matching: no egress at all, no model, no API key."""
    fixtures: dict[str, dict[str, str | bytes]] = {
        "billing": {
            "services/billing/CLAUDE.md": "- Use httpx for HTTP calls.\n",
            **{f"services/billing/m{k}.py": HTTPX_SITE for k in range(6)},
        },
        "rules": {
            "AGENTS.md": "".join(f"- {s}\n" for s in F2_3_BULLETS),
            "app.py": HTTPX_SITE,
        },
    }
    for name in MODEL_KEY_VARS:
        monkeypatch.delenv(name, raising=False)

    for label, files in fixtures.items():
        repo = _repo(tmp_path, f"f2_1_{label}", files)
        _, open_out = _scan_to(repo, tmp_path, f"open_{label}.json")

        guarded_out = tmp_path / f"blocked_{label}.json"
        with NetworkGuard(f"ac-f2-1-{label}") as guard:
            exit_code = cli_main(
                [
                    "scan",
                    "--repo",
                    str(repo.path),
                    "--format",
                    "json",
                    "--output",
                    str(guarded_out),
                ]
            )
        assert exit_code == 0, f"AC-F2.1: {label} run succeeds with the network blocked"
        assert guard.attempts == [], (
            f"AC-F2.1: {label} run attempted non-local connections: {guard.attempts}"
        )
        assert guarded_out.read_bytes() == open_out.read_bytes(), (
            f"AC-F2.1: {label} results are identical with the network blocked"
        )


# --- AC-F2.2: extraction is identical over 10 runs ----------------------------------------------


def test_ac_f2_2_extraction_repeat_10_cli(tmp_path: Path) -> None:
    files: dict[str, str | bytes] = {"AGENTS.md": "".join(f"- {s}\n" for s in F2_3_BULLETS)}
    files["app.py"] = HTTPX_SITE
    repo = _repo(tmp_path, "f2_2", files)

    runs = [_rules(_scan_json(repo, tmp_path)) for _ in range(10)]

    assert runs[0], "AC-F2.2: the fixture yields rules"
    for index, extracted in enumerate(runs[1:], start=1):
        assert extracted == runs[0], f"AC-F2.2: run {index + 1} differs from run 1"


# --- AC-F2.3: five bullet shapes, lines 1-5, five checkers -------------------------------------


def test_ac_f2_3_five_shapes_cli(tmp_path: Path) -> None:
    files: dict[str, str | bytes] = {"AGENTS.md": "".join(f"- {s}\n" for s in F2_3_BULLETS)}
    files["app.py"] = HTTPX_SITE
    doc = _scan_json(_repo(tmp_path, "f2_3", files), tmp_path)

    got = _rules(doc)
    assert len(got) == 5, "AC-F2.3: exactly 5 rules are recognized"
    assert [line for line, _, _ in got] == [1, 2, 3, 4, 5], "AC-F2.3: lines 1-5"
    assert [checker for _, checker, _ in got] == list(F2_3_CHECKERS), (
        "AC-F2.3: mapped to the HTTP client, test framework, string formatting, logging "
        "and exception handling checkers respectively"
    )


# --- AC-F2.4: a rule inside a paragraph sentence ------------------------------------------------


def test_ac_f2_4_paragraph_cli(tmp_path: Path) -> None:
    paragraph = (
        "Our services talk to each other over HTTP. Use httpx, not requests, for those calls."
    )
    files: dict[str, str | bytes] = {
        "AGENTS.md": f"Line one.\nLine two.\n{paragraph}\n",
        "app.py": HTTPX_SITE,
    }
    doc = _scan_json(_repo(tmp_path, "f2_4", files), tmp_path)

    got = _rules(doc)
    assert len(got) == 1, f"AC-F2.4: one rule is recognized, got {got}"
    line, checker, _ = got[0]
    assert line == 3, "AC-F2.4: recognized at line 3"
    assert checker == "http-client", "AC-F2.4: mapped to the HTTP client checker"


# --- AC-F2.5: eight canonical sentences, one checker each --------------------------------------


def test_ac_f2_5_eight_rules_cli(tmp_path: Path) -> None:
    files: dict[str, str | bytes] = {
        "AGENTS.md": "".join(f"- {s}\n" for s in F2_5_SENTENCES),
        ".conventiondrift.yml": MONEY_ON,  # SPEC: "money checker enabled in config for this test"
        "app.py": HTTPX_SITE,
    }
    doc = _scan_json(_repo(tmp_path, "f2_5", files), tmp_path)

    got = _rules(doc)
    assert len(got) == 8, "AC-F2.5: exactly 8 rules are recognized"
    assert [line for line, _, _ in got] == [1, 2, 3, 4, 5, 6, 7, 8], "AC-F2.5: lines 1-8"
    assert [checker for _, checker, _ in got] == list(F2_5_CHECKERS), (
        "AC-F2.5: each rule is mapped to the checker in parentheses and to no other checker"
    )


# --- AC-F2.6: an equally-matching rule is Not verifiable, with no warning -----------------------


def test_ac_f2_6_ambiguous_no_warning(tmp_path: Path) -> None:
    files: dict[str, str | bytes] = {
        "AGENTS.md": "- Never use print or requests.\n",
        "app.py": HTTPX_SITE,
    }
    repo = _repo(tmp_path, "f2_6", files)
    doc = _scan_json(repo, tmp_path)

    rules = doc["rules"]
    assert len(rules) == 1, "AC-F2.6: the rule is still extracted"
    assert rules[0]["head"]["verdict"] == "Not verifiable", (
        "AC-F2.6: matching two checkers with no more specific match is Not verifiable"
    )
    assert rules[0]["checker"] is None, "AC-F2.6: no checker is guessed"

    text = subprocess.run(  # noqa: S603 - argv list, no shell
        [
            sys.executable,
            "-m",
            "conventiondrift",
            "scan",
            "--repo",
            str(repo.path),
            "--format",
            "text",
        ],
        cwd=tmp_path,
        env=_clean_env(tmp_path / "home"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert text.returncode == 0, text.stderr
    assert "::warning" not in text.stdout and "::warning" not in text.stderr, (
        "AC-F2.6: the ambiguous rule produces no warning"
    )


# --- AC-F2.7: an unmappable rule is summary-only ------------------------------------------------


def test_ac_f2_7_unmappable_summary_only(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        "f2_7",
        {
            "AGENTS.md": "- Always keep functions small.\n",
            "app.py": "def f():\n    return 1\n",
        },
    )
    repo.commit_files(
        "head",
        {"AGENTS.md": "- Always keep functions small and tidy.\n"},  # the PR edits that line
        date=HEAD_DATE,
    )
    fake = FakeGitHub()
    stdout = io.BytesIO()
    env = action_support.runner_env(tmp_path, repo.path, inputs={"sarif": "false"})
    components = fake.components(env=env, stdout=stdout)

    exit_code = action.main(env=env, components=components)

    assert exit_code == 0, "AC-F2.7: the Action step succeeds"
    summary = action_support.summary(env)
    assert "## Not verifiable" in summary, "AC-F2.7: the summary has a Not verifiable section"
    section = summary.split("## Not verifiable", 1)[1].split("## ", 1)[0]
    assert "`AGENTS.md` line 1" in section, "AC-F2.7: the rule is listed with its file and line"
    for request in fake.comment_requests():
        body = (request.body or b"").decode("utf-8", "replace")
        assert "keep functions" not in body, (
            "AC-F2.7: the comment (if any) does not mention the unmappable rule"
        )
    output = stdout.getvalue().decode("utf-8", "replace")
    assert "file=AGENTS.md,line=1" not in output, (
        "AC-F2.7: no annotation points at the unmappable rule's line"
    )


# --- AC-F2.8: JSON rule objects carry file and exact line --------------------------------------


def test_ac_f2_8_json_lines(tmp_path: Path) -> None:
    lines = [""] * 17
    lines[3] = "- Use httpx for HTTP calls."  # line 4
    lines[8] = "- Use pytest, not unittest."  # line 9
    lines[16] = "- Always use f-strings."  # line 17
    files: dict[str, str | bytes] = {"AGENTS.md": "\n".join(lines) + "\n", "app.py": HTTPX_SITE}
    doc = _scan_json(_repo(tmp_path, "f2_8", files), tmp_path)

    got = [(r["file"], r["line"]) for r in doc["rules"]]
    assert got == [("AGENTS.md", 4), ("AGENTS.md", 9), ("AGENTS.md", 17)], (
        "AC-F2.8: each rule object includes the file path and the exact line numbers"
    )
