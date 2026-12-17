"""Regression tests for CON-84: manifest-only package-manager repos must not crash scan.

A repository with a package-manager rule and manifest evidence but no ``.py`` files
used to make the scan exit 3 with ``ValueError: no tip commit was given for the head
sites``: history inferred scan mode from non-empty ``scan_files``. These run the real
CLI on both manifest shapes from the ticket (``requirements.txt``, ``poetry.lock``)
with no Python files at all.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from fixtures.gitrepo import GitRepo

BASE_DATE = "2026-01-01T12:00:00+00:00"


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


@pytest.mark.parametrize(
    ("manifest", "content", "rule", "option"),
    [
        ("requirements.txt", b"requests==2.31.0\n", "Use pip for dependencies.", "pip"),
        (
            "poetry.lock",
            b'[[package]]\nname = "requests"\nversion = "2.31.0"\n',
            "Use Poetry for dependencies.",
            "poetry",
        ),
    ],
    ids=["requirements-txt", "poetry-lock"],
)
def test_manifest_only_package_manager_repo_completes_scan(
    tmp_path: Path, manifest: str, content: bytes, rule: str, option: str
) -> None:
    repo = GitRepo.init(tmp_path / "repo")
    repo.commit_files(
        "initial",
        {"AGENTS.md": f"- {rule}\n".encode(), manifest: content},
        date=BASE_DATE,
    )
    assert not [p for p in repo.path.rglob("*.py") if ".git" not in p.parts]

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
        ],
        cwd=tmp_path,
        env=_clean_env(tmp_path / "home"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == "", proc.stderr
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["mode"] == "scan"
    assert doc["internal_errors"] == []
    rules = [r for r in doc["rules"] if r["checker"] == "package-manager"]
    assert len(rules) == 1
    head = rules[0]["head"]
    # One relevant site is below the default min-sites (5): a normal Insufficient data verdict.
    assert head["verdict"] == "Insufficient data"
    assert head["overall"] == {
        "contradicting": 0,
        "following": 1,
        "percent": 100.0,
        "relevant": 1,
    }
    assert head["recent"]["following"] == 1
    assert head["sites"] == [
        {
            "col": 0,
            "file": manifest,
            "follows": True,
            "line": 1,
            "option": option,
            "recent": True,
        }
    ]
    text = summary.read_text(encoding="utf-8")
    assert rule in text
    assert "Insufficient data" in text
