"""Unit tests for the CON-86 CI gate checkers in ``scripts/ci``.

These are gate scripts: a future edit that neuters one would otherwise pass unnoticed. The
tests load each script by path (they are not a package) and exercise its happy path plus
every documented exit code, including a lost coverage payload, a lost test with no skip
change, and a malformed JUnit file.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol, cast

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts" / "ci"


def _load(name: str, filename: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class _ManifestModule(Protocol):
    _collect: Callable[[list[str]], set[str]]

    def load_manifest(self, path: Path) -> dict[str, object]: ...

    def resolve_groups(self, data: dict[str, object]) -> dict[str, tuple[str, ...]]: ...

    def all_test_files(self) -> tuple[str, ...]: ...

    def check(self, groups: dict[str, tuple[str, ...]]) -> int: ...

    def main(self, argv: list[str] | None = None) -> int: ...


class _ShardModule(Protocol):
    def check(self, directory: Path, expected_names: list[str]) -> int: ...

    def main(self, argv: list[str] | None = None) -> int: ...


class _LedgerModule(Protocol):
    def check(
        self,
        directory: Path,
        manifest: dict[str, object],
        event: str = "pull_request",
        summary: Path | None = None,
    ) -> int: ...

    def main(self, argv: list[str] | None = None) -> int: ...


tm: _ManifestModule = cast(
    _ManifestModule, _load("ci_check_test_manifest", "check_test_manifest.py")
)
sd: _ShardModule = cast(_ShardModule, _load("ci_check_shard_data", "check_shard_data.py"))
sl: _LedgerModule = cast(_LedgerModule, _load("ci_check_skip_ledger", "check_skip_ledger.py"))

MANIFEST = REPO / "tests" / "ci_shards.json"


def _marker(directory: Path, group: str, stem: str | None = None) -> Path:
    path = directory / f"coverage-shard-{stem or group}.json"
    path.write_text(json.dumps({"group": group}) + "\n", encoding="utf-8")
    return path


def _payload(directory: Path, group: str, suffix: str = "host.1234.abcdef", size: int = 8) -> Path:
    path = directory / f".coverage.{group}.{suffix}"
    path.write_bytes(b"x" * size)
    return path


def _write_junit(path: Path, outcomes: list[str]) -> None:
    root = ET.Element("testsuites")
    suite = ET.SubElement(
        root,
        "testsuite",
        tests=str(len(outcomes)),
        skipped=str(outcomes.count("skipped")),
        failures=str(outcomes.count("failed")),
        errors=str(outcomes.count("error")),
    )
    for index, outcome in enumerate(outcomes):
        case = ET.SubElement(suite, "testcase", classname="tests.test_x", name=f"t{index}")
        if outcome == "skipped":
            ET.SubElement(case, "skipped", message="skip")
        elif outcome == "failed":
            ET.SubElement(case, "failure", message="boom")
        elif outcome == "error":
            ET.SubElement(case, "error", message="boom")
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def _ledger_manifest(*, tests: int, skips: int) -> dict[str, object]:
    return {
        "skip_ledger": {
            "ubuntu": {"tests": tests, "total": skips, "junit": ["junit-ubuntu.xml"]},
        }
    }


# --------------------------------------------------------------------------- manifest


def test_manifest_paths_prints_existing_files() -> None:
    assert tm.main(["--paths", "--group", "traced-a"]) == 0


def test_manifest_excludes_live_e2e_drivers_from_default_groups() -> None:
    """CON-56: tests/e2e drivers are live-only and never join the default CI shards."""
    assert (REPO / "tests" / "e2e" / "test_sandbox_setup.py").is_file()
    every = set(tm.all_test_files())
    assert every and not any(path.startswith("tests/e2e/") for path in every)
    groups = tm.resolve_groups(tm.load_manifest(MANIFEST))
    for group, files in groups.items():
        assert not any(path.startswith("tests/e2e/") for path in files), group


def test_manifest_catch_all_is_complete_and_disjoint() -> None:
    groups = tm.resolve_groups(tm.load_manifest(MANIFEST))
    every = set(tm.all_test_files())
    assert set(groups["traced-a"]).isdisjoint(groups["traced-b"])
    assert set(groups["coverage-free"]).isdisjoint(groups["traced-b"])
    assert set(groups["traced-a"]) | set(groups["traced-b"]) <= every
    assert set(groups["git-a"]).isdisjoint(groups["git-b"])
    assert set(groups["git-a"]) | set(groups["git-b"]) == every


def test_manifest_check_passes_when_every_id_has_exactly_one_group(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    full = {"tests/t.py::t1", "tests/t.py::t2", "tests/t.py::t3", "tests/t.py::t4"}
    responses = iter(
        [full, {"tests/t.py::t1"}, {"tests/t.py::t2"}, {"tests/t.py::t3"}, {"tests/t.py::t4"}]
    )
    monkeypatch.setattr(tm, "_collect", lambda arguments: next(responses))
    groups: dict[str, tuple[str, ...]] = {
        "coverage-free": ("c",),
        "traced-a": ("a",),
        "traced-b": ("b",),
    }
    assert tm.check(groups) == 0
    assert "in exactly one group" in capsys.readouterr().out


def test_manifest_check_fails_when_a_test_is_in_no_group(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    full = {
        "tests/t.py::t1",
        "tests/t.py::t2",
        "tests/t.py::t3",
        "tests/t.py::t4",
        "tests/t.py::t5",
    }
    responses = iter(
        [full, {"tests/t.py::t1"}, {"tests/t.py::t2"}, {"tests/t.py::t3"}, {"tests/t.py::t4"}]
    )
    monkeypatch.setattr(tm, "_collect", lambda arguments: next(responses))
    groups: dict[str, tuple[str, ...]] = {
        "coverage-free": ("c",),
        "traced-a": ("a",),
        "traced-b": ("b",),
    }
    assert tm.check(groups) == 1
    assert "in no group" in capsys.readouterr().err


def test_manifest_check_fails_when_a_test_is_in_two_groups(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    full = {"tests/t.py::t1", "tests/t.py::t2", "tests/t.py::t4"}
    responses = iter(
        [full, {"tests/t.py::t1"}, {"tests/t.py::t2"}, {"tests/t.py::t2"}, {"tests/t.py::t4"}]
    )
    monkeypatch.setattr(tm, "_collect", lambda arguments: next(responses))
    groups: dict[str, tuple[str, ...]] = {
        "coverage-free": ("c",),
        "traced-a": ("a",),
        "traced-b": ("b",),
    }
    assert tm.check(groups) == 1
    assert "both" in capsys.readouterr().err


def test_manifest_unknown_group_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert tm.main(["--paths", "--group", "nope", "--manifest", str(MANIFEST)]) == 2
    assert "unknown group" in capsys.readouterr().err


def test_manifest_bad_json_is_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    broken = tmp_path / "shards.json"
    broken.write_text("{not json", encoding="utf-8")
    assert tm.main(["--paths", "--group", "traced-a", "--manifest", str(broken)]) == 2
    assert "not valid JSON" in capsys.readouterr().err


def test_manifest_empty_group_is_exit_2(tmp_path: Path) -> None:
    data = tm.load_manifest(MANIFEST)
    data["coverage_free"] = []
    custom = tmp_path / "shards.json"
    custom.write_text(json.dumps(data), encoding="utf-8")
    assert tm.main(["--paths", "--group", "coverage-free", "--manifest", str(custom)]) == 2


# ---------------------------------------------------------------------------- shards


def test_shard_check_passes_with_marker_and_non_empty_payload(tmp_path: Path) -> None:
    _marker(tmp_path, "a")
    _marker(tmp_path, "b")
    _payload(tmp_path, "a")
    _payload(tmp_path, "b")
    assert sd.check(tmp_path, ["a", "b"]) == 0


def test_shard_check_fails_when_only_the_marker_is_delivered(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _marker(tmp_path, "a")
    assert sd.check(tmp_path, ["a"]) == 1
    assert "coverage payload" in capsys.readouterr().err


def test_shard_check_fails_when_the_payload_is_empty(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _marker(tmp_path, "a")
    _payload(tmp_path, "a", size=0)
    assert sd.check(tmp_path, ["a"]) == 1
    assert "payload is empty" in capsys.readouterr().err


def test_shard_check_fails_when_one_group_has_no_payload(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _marker(tmp_path, "a")
    _marker(tmp_path, "b")
    _payload(tmp_path, "a")
    assert sd.check(tmp_path, ["a", "b"]) == 1
    assert "shard group 'b'" in capsys.readouterr().err


def test_shard_check_fails_when_payload_is_tagged_for_another_group(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _marker(tmp_path, "a")
    _payload(tmp_path, "b")
    assert sd.check(tmp_path, ["a"]) == 1
    assert "shard group 'a'" in capsys.readouterr().err


def test_shard_check_fails_on_a_duplicate_group(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _marker(tmp_path, "a")
    _marker(tmp_path, "a", stem="a-copy")
    _payload(tmp_path, "a")
    assert sd.check(tmp_path, ["a"]) == 1
    assert "delivered twice" in capsys.readouterr().err


def test_shard_check_fails_on_an_unexpected_group(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _marker(tmp_path, "b")
    _payload(tmp_path, "b")
    assert sd.check(tmp_path, ["a"]) == 1
    err = capsys.readouterr().err
    assert "missing=['a']" in err and "unexpected=['b']" in err


def test_shard_check_fails_on_a_missing_group(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _marker(tmp_path, "a")
    _payload(tmp_path, "a")
    assert sd.check(tmp_path, ["a", "b"]) == 1
    assert "missing=['b']" in capsys.readouterr().err


def test_shard_check_bad_marker_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "coverage-shard-a.json").write_text("{broken", encoding="utf-8")
    assert sd.check(tmp_path, ["a"]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_shard_main_uses_the_directory_and_expected_arguments(tmp_path: Path) -> None:
    _marker(tmp_path, "a")
    _payload(tmp_path, "a")
    assert sd.main(["--dir", str(tmp_path), "--expected", "a"]) == 0


# ---------------------------------------------------------------------------- ledger


def test_ledger_passes_when_tests_and_skips_match(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed", "passed", "passed", "skipped"])
    assert sl.check(tmp_path, _ledger_manifest(tests=4, skips=1)) == 0
    assert "matches its test and skip ledger" in capsys.readouterr().out


def test_ledger_fails_when_one_test_disappears_without_a_skip_change(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed", "passed", "skipped"])
    assert sl.check(tmp_path, _ledger_manifest(tests=4, skips=1)) == 1
    assert "test total mismatch" in capsys.readouterr().err


def test_ledger_fails_when_the_skip_total_changes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed", "skipped", "skipped", "skipped"])
    assert sl.check(tmp_path, _ledger_manifest(tests=4, skips=1)) == 1
    err = capsys.readouterr().err
    assert "skip total mismatch" in err and "test total mismatch" not in err


def test_ledger_fails_on_a_failure_or_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed", "failed", "error", "skipped"])
    assert sl.check(tmp_path, _ledger_manifest(tests=4, skips=1)) == 1
    assert "failures and" in capsys.readouterr().err


def test_ledger_fails_when_a_junit_file_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert sl.check(tmp_path, _ledger_manifest(tests=4, skips=1)) == 1
    assert "missing JUnit files" in capsys.readouterr().err


def test_ledger_malformed_junit_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "junit-ubuntu.xml").write_text("<testsuites>", encoding="utf-8")
    manifest = tmp_path / "shards.json"
    manifest.write_text(json.dumps(_ledger_manifest(tests=4, skips=1)), encoding="utf-8")
    assert sl.main(["--dir", str(tmp_path), "--manifest", str(manifest)]) == 2
    assert "cannot parse" in capsys.readouterr().err


def test_ledger_junit_without_a_testsuite_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "junit-ubuntu.xml").write_text("<testsuites/>", encoding="utf-8")
    manifest = tmp_path / "shards.json"
    manifest.write_text(json.dumps(_ledger_manifest(tests=4, skips=1)), encoding="utf-8")
    assert sl.main(["--dir", str(tmp_path), "--manifest", str(manifest)]) == 2
    assert "no testsuite element" in capsys.readouterr().err


def test_ledger_manifest_without_tests_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = tmp_path / "shards.json"
    manifest.write_text(json.dumps({"skip_ledger": {"ubuntu": {"total": 1, "junit": ["u.xml"]}}}))
    assert sl.main(["--dir", str(tmp_path), "--manifest", str(manifest)]) == 2
    assert "tests must be a non-negative integer" in capsys.readouterr().err


def test_ledger_missing_manifest_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert sl.main(["--dir", str(tmp_path), "--manifest", str(tmp_path / "none.json")]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_ledger_selects_only_the_legs_the_event_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed"])
    _write_junit(tmp_path / "junit-serial-ubuntu-3.11.xml", ["passed", "skipped"])
    _write_junit(tmp_path / "junit-serial-ubuntu-3.15.xml", ["passed", "passed", "passed"])
    manifest: dict[str, object] = {
        "skip_ledger": {
            "ubuntu": {"tests": 1, "total": 0, "junit": ["junit-ubuntu.xml"]},
            "serial-ubuntu-3.11": {
                "tests": 2,
                "total": 1,
                "junit": ["junit-serial-ubuntu-3.11.xml"],
            },
            # The serial matrix pins a different test total per Python version; an
            # event selecting both legs must check each against its own pin.
            "serial-ubuntu-3.15": {
                "tests": 3,
                "total": 0,
                "junit": ["junit-serial-ubuntu-3.15.xml"],
            },
        },
        "events": {
            "pull_request": ["ubuntu"],
            "push": ["serial-ubuntu-3.11"],
            "schedule": ["serial-ubuntu-3.11", "serial-ubuntu-3.15"],
            "workflow_dispatch": ["serial-ubuntu-3.11", "serial-ubuntu-3.15"],
        },
    }
    assert sl.check(tmp_path, manifest, "pull_request") == 0
    assert sl.check(tmp_path, manifest, "push") == 0
    assert sl.check(tmp_path, manifest, "schedule") == 0
    (tmp_path / "junit-serial-ubuntu-3.11.xml").unlink()
    assert sl.check(tmp_path, manifest, "pull_request") == 0
    assert sl.check(tmp_path, manifest, "push") == 1
    assert "missing JUnit files: junit-serial-ubuntu-3.11.xml" in capsys.readouterr().err
    assert sl.check(tmp_path, manifest, "schedule") == 1
    assert "junit-serial-ubuntu-3.11.xml" in capsys.readouterr().err


def test_ledger_unknown_event_is_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    manifest = tmp_path / "shards.json"
    manifest.write_text(
        json.dumps(
            {
                "skip_ledger": {"ubuntu": {"tests": 1, "total": 0, "junit": ["u.xml"]}},
                "events": {"pull_request": ["ubuntu"]},
            }
        ),
        encoding="utf-8",
    )
    assert sl.main(["--dir", str(tmp_path), "--manifest", str(manifest), "--event", "bogus"]) == 2
    assert "unknown CI event 'bogus'" in capsys.readouterr().err


def test_ledger_event_naming_an_unknown_leg_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = tmp_path / "shards.json"
    manifest.write_text(
        json.dumps(
            {
                "skip_ledger": {"ubuntu": {"tests": 1, "total": 0, "junit": ["u.xml"]}},
                "events": {"pull_request": ["ubuntu", "ghost"]},
            }
        ),
        encoding="utf-8",
    )
    assert sl.main(["--dir", str(tmp_path), "--manifest", str(manifest)]) == 2
    assert "unknown legs" in capsys.readouterr().err


def test_ledger_summary_appends_a_markdown_table(tmp_path: Path) -> None:
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed", "skipped"])
    summary = tmp_path / "summary.md"
    assert sl.check(tmp_path, _ledger_manifest(tests=2, skips=1), "pull_request", summary) == 0
    text = summary.read_text(encoding="utf-8")
    assert "### CI leg totals (pull_request)" in text
    assert "| ubuntu | 2 | 1 | 1 | 0 | 0 |" in text
