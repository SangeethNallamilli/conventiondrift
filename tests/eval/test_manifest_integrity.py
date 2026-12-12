"""Integrity of the CON-33 synthetic evaluation set (manifest and regeneration).

The test is deliberately end-to-end: every label is matched against the real
``scan`` JSON for its fixture, not against an in-process stand-in. It also
regenerates the whole set into a temporary directory and compares every
working-tree byte with the committed fixtures.

A2 adds the remaining four verdicts per checker, extra Stale cells, and planted
defects that make both directions of the label comparison load-bearing.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL = REPO_ROOT / "eval"
GENERATOR = REPO_ROOT / "tools" / "gen_eval_fixtures.py"
FIXED_INSTANT = datetime(2026, 12, 1, tzinfo=UTC)
OLD_INSTANT = datetime(2010, 1, 1, tzinfo=UTC)
HISTORY_DAYS = 3650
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


def _manifest() -> dict[str, Any]:
    return json.loads((EVAL / "manifest.json").read_text(encoding="utf-8"))


MANIFEST = _manifest()
ENTRIES = MANIFEST["entries"]
SYNTHETIC = [entry for entry in ENTRIES if entry["kind"] == "synthetic"]


def _norm(text: str) -> str:
    return " ".join(text.split())


def _label_key(label: dict[str, object]) -> tuple[object, str, str]:
    return (label["checker"], str(label["file"]), _norm(str(label["rule_text"])))


def _report_key(rule: dict[str, object]) -> tuple[object, str, str]:
    return (rule["checker"], str(rule["file"]), _norm(str(rule["text"])))


def _compare(
    labels: list[dict[str, object]], rules: list[dict[str, object]]
) -> tuple[Counter[tuple[object, str, str]], Counter[tuple[object, str, str]]]:
    """Return (labels with no report rule, report rules with no label)."""
    label_keys = Counter(_label_key(label) for label in labels)
    report_keys = Counter(_report_key(rule) for rule in rules)
    return label_keys - report_keys, report_keys - label_keys


def _assert_labels_match(labels: list[dict[str, object]], rules: list[dict[str, object]]) -> None:
    missing, extra = _compare(labels, rules)
    assert not missing, f"labels with no report rule: {missing}"
    assert not extra, f"report rules with no label: {extra}"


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
    assert len(SYNTHETIC) == 68
    ids = [entry["id"] for entry in ENTRIES]
    assert len(ids) == len(set(ids))
    paths = [entry["path"] for entry in SYNTHETIC]
    assert len(paths) == len(set(paths))

    grid: Counter[tuple[str | None, str]] = Counter()
    not_verifiable: set[str] = set()
    for entry in SYNTHETIC:
        assert entry["kind"] == "synthetic"
        assert entry["mode"] == "scan"
        assert entry["url"] is None
        assert entry["sha"] is None
        assert entry["instruction_files"] == ["AGENTS.md"]
        fixture = REPO_ROOT / entry["path"]
        assert fixture.is_dir(), entry["path"]
        assert entry["labels"], entry["id"]
        if str(entry["id"]).endswith("/not-verifiable-01"):
            not_verifiable.add(str(entry["id"]).split("/")[1])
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
        assert grid[(checker, "Stale")] == 3
        assert grid[(checker, "Migrating")] == 1
        assert grid[(checker, "Contested")] == 1
        assert grid[(checker, "Insufficient data")] == 1
        assert grid[(None, "Not verifiable")] == 8  # one per checker cell
    assert not_verifiable == CHECKERS
    assert (
        sum(
            1
            for entry in ENTRIES
            for label in entry["labels"]
            if label["expected"] == "Stale" and not str(entry["id"]).startswith(N15_PREFIX)
        )
        == 24
    )
    assert sum(1 for entry in SYNTHETIC if str(entry["id"]).startswith(N15_PREFIX)) == 4


def test_regeneration_matches_synthetic_entries(regenerated: Path) -> None:
    """The generated manifest still carries exactly the committed synthetic entries."""
    generated = json.loads((regenerated / "manifest.json").read_text(encoding="utf-8"))
    assert generated == {"schema_version": 1, "entries": SYNTHETIC}
    for entry in SYNTHETIC:
        rel = str(entry["id"]).removeprefix("synthetic/")
        committed = REPO_ROOT / entry["path"]
        generated = regenerated / "synthetic" / rel
        assert _tree(committed) == _tree(generated), entry["id"]
        assert _git(generated, "rev-parse", "--is-inside-work-tree") == "true"
        assert datetime.fromisoformat(_git(generated, "log", "-1", "--format=%aI")) == FIXED_INSTANT
        assert datetime.fromisoformat(_git(generated, "log", "-1", "--format=%cI")) == FIXED_INSTANT


@pytest.mark.parametrize("entry", SYNTHETIC, ids=[str(entry["id"]) for entry in SYNTHETIC])
def test_labels_match_report(entry: dict[str, object], tmp_path: Path, regenerated: Path) -> None:
    rel = str(entry["id"]).removeprefix("synthetic/")
    fixture = regenerated / "synthetic" / rel
    result, report = _scan(fixture, tmp_path / "report.json")
    assert report["mode"] == "scan"
    assert report["internal_errors"] == []
    rules = report["rules"]
    labels = entry["labels"]

    _assert_labels_match(labels, rules)

    for label in labels:
        key = _label_key(label)
        matches = [rule for rule in rules if _report_key(rule) == key]
        assert len(matches) == 1, key
        assert matches[0]["head"]["verdict"] == label["expected"], key
        if str(entry["id"]).endswith("/migrating-01"):
            head = matches[0]["head"]
            assert head["recent_unavailable_reason"] is None, key
            assert head["overall"]["relevant"] == 10, key
            assert head["recent"]["relevant"] == 3, key

    if str(entry["id"]).startswith(N15_PREFIX):
        assert report["counts"]["stale"] == 0
        assert all(rule["head"]["verdict"] != "Stale" for rule in rules)
        assert "::warning" not in result.stdout
        assert "::warning" not in result.stderr


def test_real_entries_shape() -> None:
    """The CON-33 B real entries carry blind labels that name their files."""
    real = [entry for entry in ENTRIES if entry["kind"] == "real"]
    assert len(real) == 25
    assert len({entry["id"] for entry in real}) == len(real)
    for entry in real:
        assert entry["mode"] == "scan"
        assert entry["url"] and entry["sha"]
        assert entry["labels"]
        assert entry["instruction_files"]
        keys = set()
        for label in entry["labels"]:
            assert label["checker"] is None or label["checker"] in CHECKERS
            assert label["expected"] in VERDICTS
            assert label["file"] in entry["instruction_files"]
            key = _label_key(label)
            assert key not in keys, (entry["id"], key)
            keys.add(key)
        provenance = entry["label_provenance"]
        assert provenance["blind"] is True
        assert provenance["labeled_by"]
        assert provenance["labeled_at"]
        assert provenance["method"]


def _manifest_entry(identifier: str) -> dict[str, Any]:
    return next(item for item in ENTRIES if item["id"] == identifier)


def test_history_days_pin_is_present() -> None:
    """Every fixture carries the ten-year pin, so fixed dates do not age out silently."""
    for entry in SYNTHETIC:
        config = (REPO_ROOT / entry["path"] / ".conventiondrift.yml").read_text(encoding="utf-8")
        assert f"history-days: {HISTORY_DAYS}" in config, entry["id"]


def test_migrating_fixtures_have_an_effective_window(regenerated: Path) -> None:
    """A Migrating fixture has one commit outside the window and one inside it."""
    for entry in SYNTHETIC:
        if not str(entry["id"]).endswith("/migrating-01"):
            continue
        rel = str(entry["id"]).removeprefix("synthetic/")
        fixture = regenerated / "synthetic" / rel
        dates = [
            datetime.fromisoformat(value)
            for value in _git(fixture, "log", "--format=%aI").splitlines()
        ]
        assert OLD_INSTANT in dates, entry["id"]
        assert FIXED_INSTANT in dates, entry["id"]
        window_start = FIXED_INSTANT - timedelta(days=HISTORY_DAYS)
        assert OLD_INSTANT < window_start < FIXED_INSTANT, entry["id"]


def _rules_from(
    identifier: str, tmp_path: Path, regenerated: Path
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    entry = _manifest_entry(identifier)
    rel = identifier.removeprefix("synthetic/")
    _result, report = _scan(regenerated / "synthetic" / rel, tmp_path / "planted-report.json")
    return list(entry["labels"]), list(report["rules"])


def test_planted_mismatched_label_is_detected(tmp_path: Path, regenerated: Path) -> None:
    """Changing one label sentence must fail the comparison, not be silently ignored."""
    labels, rules = _rules_from("synthetic/logging/holds-01", tmp_path, regenerated)
    planted = dict(labels[0])
    planted["rule_text"] = "Planted label sentence with no report rule."
    with pytest.raises(AssertionError, match="labels with no report rule"):
        _assert_labels_match([planted], rules)


def test_planted_extra_label_is_detected(tmp_path: Path, regenerated: Path) -> None:
    """An extra label must fail the comparison, not be skipped as unused."""
    labels, rules = _rules_from("synthetic/logging/holds-01", tmp_path, regenerated)
    planted = dict(labels[0])
    planted["rule_text"] = "Planted extra label."
    with pytest.raises(AssertionError, match="labels with no report rule"):
        _assert_labels_match([*labels, planted], rules)


def test_planted_report_rule_with_no_label_is_detected(tmp_path: Path, regenerated: Path) -> None:
    """An extra report rule must fail the comparison, not be skipped as unmatched."""
    labels, rules = _rules_from("synthetic/logging/holds-01", tmp_path, regenerated)
    planted = dict(rules[0])
    planted["text"] = "Planted report rule with no label."
    with pytest.raises(AssertionError, match="report rules with no label"):
        _assert_labels_match(labels, [*rules, planted])
