"""Black-box AC-F1 spec tests (CON-30 PR 1): find instruction files (SPEC.md §7.1).

Expected results are taken from the SPEC.md AC wording only, never from the discovery
code: AC-F1.1's exact 12-path table and 3 decoys, the scoped counts of AC-F1.2/F1.3,
and AC-F1.4's Action summary text. The CLI cases run the real console script as a
subprocess (the ``test_cli_contract.py`` pattern); AC-F1.4 drives the Action entrypoint
``action.main`` against the testkit's fake GitHub, as the TRACEABILITY spec/integration
level defines it.

Fixtures are built here from the AC text with ``fixtures.gitrepo.GitRepo`` (real git,
fixed dates); no ``fx.*`` builder exists for F1 yet (TRACEABILITY §1.3 lists them as
planned), and these are named per AC so PR 2/PR 3 of CON-30 can reuse the same shapes.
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

# --- the AC-F1.1 path table (SPEC.md §7.1) -----------------------------------------------------

INSTRUCTION_PATHS = (
    "AGENTS.md",
    "a/AGENT.md",
    "b/AGENTS.override.md",
    "CLAUDE.md",
    "c/CLAUDE.local.md",
    ".claude/rules/x.md",
    ".cursorrules",
    ".cursor/rules/y.md",
    ".cursor/rules/z.mdc",
    ".github/copilot-instructions.md",
    ".github/instructions/w.md",
    "d/e/GEMINI.md",
)
assert len(INSTRUCTION_PATHS) == 12

DECOY_PATHS = ("NOTES.md", ".claude/other.txt", ".cursor/rules/sub/q.txt")

RULE = "- Use httpx for HTTP calls.\n"
HTTPX_SITE = "import httpx\nhttpx.get('http://x')\n"
REQUESTS_SITE = "import requests\nrequests.get('http://x')\n"

HTTP_RULE_TEXT = "Use httpx for HTTP calls."

# SPEC §5 conventions: default thresholds apply; the minimum is 5 sites, so the 6- and
# 7-site fixtures of AC-F1.2/F1.3 are above it and produce a real verdict.

BASE_DATE = "2026-01-01T12:00:00+00:00"
HEAD_DATE = "2026-01-02T12:00:00+00:00"


def _repo(root: Path, name: str, files: dict[str, str | bytes]) -> GitRepo:
    """A one-commit fixture repo; scan mode reads the tree at HEAD."""
    repo = GitRepo.init(root / name)
    repo.commit_files("initial", files, date=BASE_DATE)
    return repo


def _clean_env(home: Path) -> dict[str, str]:
    """Hermetic child environment: no inherited PYTHON*/GIT_*/GITHUB_*/COVERAGE*/model-key vars.

    ``PYTHONPATH`` is re-pinned to this checkout so the child runs the code under test,
    not an installed copy (see ``test_ac_f4_window._clean_env``).
    """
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


def _scan_json(repo: GitRepo, tmp_path: Path) -> dict[str, Any]:
    """Run the real console script: ``scan --repo <repo> --format json``; return the report."""
    out = tmp_path / "report.json"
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
    return json.loads(out.read_text(encoding="utf-8"))


def _http_client_rules(doc: dict[str, Any], text: str = HTTP_RULE_TEXT) -> list[dict[str, Any]]:
    return [r for r in doc["rules"] if r["checker"] == "http-client" and text in r["text"]]


# --- AC-F1.1: exactly the 12 patterns, no decoys ------------------------------------------------


def test_ac_f1_1_detects_exact_set_no_decoys(tmp_path: Path) -> None:
    files: dict[str, str] = {p: RULE for p in INSTRUCTION_PATHS}
    files.update({d: "not an instruction file\n" for d in DECOY_PATHS})
    files["src/app.py"] = HTTPX_SITE
    doc = _scan_json(_repo(tmp_path, "f1_1", files), tmp_path)

    detected = doc["instruction_files"]
    assert sorted(detected) == sorted(INSTRUCTION_PATHS), "AC-F1.1: exactly the 12 paths"
    for decoy in DECOY_PATHS:
        assert decoy not in detected, f"AC-F1.1: decoy {decoy} must not be detected"


# --- AC-F1.2: a subfolder file scopes its rule to its folder ------------------------------------


def test_ac_f1_2_subfolder_scope_counts_6(tmp_path: Path) -> None:
    files: dict[str, str | bytes] = {"services/billing/CLAUDE.md": RULE}
    for k in range(6):  # 6 httpx sites under services/billing/
        files[f"services/billing/m{k}.py"] = HTTPX_SITE
    for k in range(10):  # 10 requests sites outside the scope
        files[f"services/web/w{k}.py"] = REQUESTS_SITE
    doc = _scan_json(_repo(tmp_path, "f1_2", files), tmp_path)

    rules = _http_client_rules(doc)
    assert len(rules) == 1, f"AC-F1.2: exactly one http-client rule, got {len(rules)}"
    side = rules[0]["head"]
    assert side["overall"]["relevant"] == 6, "AC-F1.2: relevant-site count is 6"
    rows = decode_sites(side["sites"])
    assert len(rows) == 6, "AC-F1.2: all 6 counted sites are listed"
    for row in rows:
        assert row[1].startswith("services/billing/"), (
            f"AC-F1.2: counted site outside the scope: {row[1]}"
        )


# --- AC-F1.3: a root file scopes to the whole repository ----------------------------------------


def test_ac_f1_3_root_scope_counts_7(tmp_path: Path) -> None:
    files: dict[str, str | bytes] = {"AGENTS.md": RULE}
    files["pkg/a.py"] = HTTPX_SITE * 3  # 3 httpx sites
    files["services/billing/b.py"] = HTTPX_SITE * 4  # 4 more, in a subfolder
    doc = _scan_json(_repo(tmp_path, "f1_3", files), tmp_path)

    rules = _http_client_rules(doc)
    assert len(rules) == 1, f"AC-F1.3: exactly one http-client rule, got {len(rules)}"
    side = rules[0]["head"]
    assert side["overall"]["relevant"] == 7, "AC-F1.3: the root rule counts 7 sites repo-wide"
    assert len(decode_sites(side["sites"])) == 7, "AC-F1.3: all 7 sites are listed"


# --- AC-F1.4: no instruction file -> success, summary says so, no comment ------------------------


def test_ac_f1_4_no_instruction_file_action(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        "f1_4",
        {"app.py": HTTPX_SITE},
    )
    repo.commit_files("head", {"app.py": "import httpx\nhttpx.post('http://x')\n"}, date=HEAD_DATE)
    fake = FakeGitHub()
    env = action_support.runner_env(tmp_path, repo.path, inputs={"sarif": "false"})
    components = fake.components(env=env, stdout=io.BytesIO())

    exit_code = action.main(env=env, components=components)

    assert exit_code == 0, "AC-F1.4: the step succeeds"
    assert "No instruction files found" in action_support.summary(env), (
        "AC-F1.4: the summary says no instruction files were found"
    )
    assert fake.writes() == [], "AC-F1.4: there is no comment (and no other write)"
