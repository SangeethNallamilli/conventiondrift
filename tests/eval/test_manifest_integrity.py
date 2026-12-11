"""Integrity of the CON-33 A1 synthetic evaluation set (manifest and regeneration).

The test is deliberately end-to-end: every label is matched against the real
``scan`` JSON for its fixture, not against an in-process stand-in. It also
regenerates the whole set into a temporary directory and compares every
working-tree byte with the committed fixtures.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL = REPO_ROOT / "eval"
GENERATOR = REPO_ROOT / "tools" / "gen_eval_fixtures.py"
FIXED_INSTANT = datetime(2026, 12, 1, tzinfo=UTC)
CHECKERS = {
    "logging",
    "http-client",
    "test-framework",
    "money",
    "string-format",
    "exceptions",
    "type-hints",
    "package-manager",
}
VERDICTS = {"Holds", "Stale", "Migrating", "Contested", "Insufficient data", "Not verifiable"}
N15_PREFIX = "synthetic/n1-5/"


def _manifest() -> dict[str, object]:
    return json.loads((EVAL / "manifest.json").read_text(encoding="utf-8"))


MANIFEST = _manifest()
ENTRIES = MANIFEST["entries"]


def _norm(text: str) -> str:
    return " ".join(text.split())


def _tree(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and ".git" not in path.relative_to(root).parts
    }


def _git(path: Path, *args: str) -> str:
    result = subprocess.run(  # noqa: S603 - argv list
        ["git", "-C", str(path), *args],  # noqa: S607 - git from PATH
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def _force_rmtree(path: Path) -> None:
    def onerror(func: object, name: str, _exc: object) -> None:
        os.chmod(name, stat.S_IWRITE)
        func(name)  # type: ignore[operator]

    shutil.rmtree(path, onerror=onerror)


@pytest.fixture(scope="session")
def regenerated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("eval-regeneration")
    result = subprocess.run(  # noqa: S603 - argv list
        [sys.executable, str(GENERATOR), "--out", str(out)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    yield out
    _force_rmtree(out)


def _scan(
    fixture: Path, output: Path
) -> tuple[subprocess.CompletedProcess[str], dict[str, object]]:
    env = {
        **os.environ,
        "PYTHONPATH": str(REPO_ROOT / "src"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    result = subprocess.run(  # noqa: S603 - argv list
        [
            sys.executable,
            "-m",
            "conventiondrift",
            "scan",
            "--repo",
            str(fixture),
            "--format",
            "json",
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    return result, json.loads(output.read_text(encoding="utf-8"))


def test_manifest_shape() -> None:
    assert MANIFEST["schema_version"] == 1
    assert isinstance(ENTRIES, list)
    assert len(ENTRIES) == 20
    ids = [entry["id"] for entry in ENTRIES]
    assert len(ids) == len(set(ids))
    paths = [entry["path"] for entry in ENTRIES]
    assert len(paths) == len(set(paths))

    grid: Counter[tuple[str | None, str]] = Counter()
    for entry in ENTRIES:
        assert entry["kind"] == "synthetic"
        assert entry["mode"] == "scan"
        assert entry["url"] is None
        assert entry["sha"] is None
        assert entry["instruction_files"] == ["AGENTS.md"]
        fixture = REPO_ROOT / entry["path"]
        assert fixture.is_dir(), entry["path"]
        assert entry["labels"], entry["id"]
        for label in entry["labels"]:
            assert "id" not in label  # labels never use tool-internal rule ids
            assert label["checker"] is None or label["checker"] in CHECKERS
            assert label["expected"] in VERDICTS
            assert (fixture / label["file"]).is_file(), label["file"]
            if not str(entry["id"]).startswith(N15_PREFIX):
                grid[(label["checker"], label["expected"])] += 1
        provenance = entry["label_provenance"]
        assert provenance["blind"] is True
        assert provenance["labeled_by"]
        assert provenance["labeled_at"]
        assert provenance["method"]

    for checker in CHECKERS:
        assert grid[(checker, "Holds")] == 1
        assert grid[(checker, "Stale")] == 1
    assert sum(1 for entry in ENTRIES if str(entry["id"]).startswith(N15_PREFIX)) == 4


def test_regeneration_is_byte_identical(regenerated: Path) -> None:
    assert (EVAL / "manifest.json").read_bytes() == (regenerated / "manifest.json").read_bytes()
    for entry in ENTRIES:
        rel = str(entry["id"]).removeprefix("synthetic/")
        committed = REPO_ROOT / entry["path"]
        generated = regenerated / "synthetic" / rel
        assert _tree(committed) == _tree(generated), entry["id"]
        assert _git(generated, "rev-parse", "--is-inside-work-tree") == "true"
        assert datetime.fromisoformat(_git(generated, "log", "-1", "--format=%aI")) == FIXED_INSTANT
        assert datetime.fromisoformat(_git(generated, "log", "-1", "--format=%cI")) == FIXED_INSTANT


@pytest.mark.parametrize("entry", ENTRIES, ids=[str(entry["id"]) for entry in ENTRIES])
def test_labels_match_report(entry: dict[str, object], tmp_path: Path, regenerated: Path) -> None:
    rel = str(entry["id"]).removeprefix("synthetic/")
    fixture = regenerated / "synthetic" / rel
    result, report = _scan(fixture, tmp_path / "report.json")
    assert report["mode"] == "scan"
    assert report["internal_errors"] == []
    rules = report["rules"]
    labels = entry["labels"]

    report_keys = Counter((rule["checker"], rule["file"], _norm(rule["text"])) for rule in rules)
    label_keys = Counter(
        (label["checker"], label["file"], _norm(label["rule_text"])) for label in labels
    )
    missing = label_keys - report_keys
    extra = report_keys - label_keys
    assert not missing, f"labels with no report rule: {missing}"
    assert not extra, f"report rules with no label: {extra}"

    for label in labels:
        key = (label["checker"], label["file"], _norm(label["rule_text"]))
        matches = [
            rule for rule in rules if (rule["checker"], rule["file"], _norm(rule["text"])) == key
        ]
        assert len(matches) == 1, key
        assert matches[0]["head"]["verdict"] == label["expected"], key

    if str(entry["id"]).startswith(N15_PREFIX):
        assert report["counts"]["stale"] == 0
        assert all(rule["head"]["verdict"] != "Stale" for rule in rules)
        assert "::warning" not in result.stdout
        assert "::warning" not in result.stderr
