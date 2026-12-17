"""Unit tests for the CON-86 CI gate checkers in ``scripts/ci``.

These are gate scripts: a future edit that neuters one would otherwise pass unnoticed. The
tests load each script by path (they are not a package) and exercise its happy path plus
every documented exit code, including a lost coverage payload, a lost test with no skip
change, and a malformed JUnit file.
"""

from __future__ import annotations

import importlib.util
import json
import platform
import sys
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol, cast

import pytest

import conventiondrift._vendor.yaml as vendored_yaml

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
    LEDGER_GROUPS: tuple[str, ...]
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
    KNOWN_GROUPS: frozenset[str]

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


def _ledger_manifest(
    *,
    collected: dict[str, int],
    skips: int,
    groups: list[str] | None = None,
    leg: str = "ubuntu",
    os_name: str = "ubuntu",
    python: str = "3.11",
    junit: list[str] | None = None,
) -> dict[str, object]:
    return {
        "skip_ledger": {
            leg: {
                "total": skips,
                "groups": groups if groups is not None else list(collected),
                "junit": junit if junit is not None else ["junit-ubuntu.xml"],
                "os": os_name,
                "python": python,
            },
        }
    }


def _write_collection_report(
    directory: Path,
    leg: str,
    groups: dict[str, int],
    *,
    os_name: str = "Linux",
    python: str = "3.11",
    filename: str | None = None,
    schema_version: int = 1,
    total: int | None = None,
) -> Path:
    payload = {
        "schema_version": schema_version,
        "leg": leg,
        "os": os_name,
        "python": python,
        "groups": groups,
        "total": sum(groups.values()) if total is None else total,
    }
    name = filename or f"collect-{leg}-{'-'.join(groups)}.json"
    path = directory / name
    path.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    return path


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


def test_real_manifest_leg_groups_are_known_and_non_empty() -> None:
    """CON-90: every leg names collectable groups; the checker and collector agree."""
    assert set(tm.LEDGER_GROUPS) == set(sl.KNOWN_GROUPS)
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for leg, entry in data["skip_ledger"].items():
        groups = entry["groups"]
        assert groups, leg
        assert len(set(groups)) == len(groups), leg
        assert set(groups) <= set(tm.LEDGER_GROUPS), leg
        assert "tests" not in entry, leg


def test_git_minimum_container_uploads_junit_and_collect_reports_separately() -> None:
    """CON-90: upload-artifact v7 mis-roots a multiline path list in the container job."""
    workflow = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    job = vendored_yaml.safe_load(workflow)["jobs"]["git-minimum"]
    assert "container" in job
    uploads = [
        step
        for step in job["steps"]
        if str(step.get("uses", "")).startswith("actions/upload-artifact@")
    ]
    by_name = {step["with"]["name"]: step["with"] for step in uploads}
    expected = {
        "junit-git-minimum-${{ matrix.half }}": (
            "${{ runner.temp }}/junit-git-minimum-${{ matrix.half }}.xml"
        ),
        "junit-git-minimum-${{ matrix.half }}-collect": (
            "${{ runner.temp }}/collect-git-minimum-${{ matrix.half }}.json"
        ),
    }
    assert set(by_name) == set(expected)
    for name, path in expected.items():
        inputs = by_name[name]
        assert name.startswith("junit-")
        assert inputs["path"] == path
        assert isinstance(inputs["path"], str) and "\n" not in inputs["path"]
        assert inputs["if-no-files-found"] == "error"


def test_manifest_catch_all_is_complete_and_disjoint() -> None:
    groups = tm.resolve_groups(tm.load_manifest(MANIFEST))
    every = set(tm.all_test_files())
    assert set(groups["traced-a"]).isdisjoint(groups["traced-b"])
    assert set(groups["coverage-free"]).isdisjoint(groups["traced-b"])
    assert set(groups["traced-a"]) | set(groups["traced-b"]) <= every
    assert set(groups["git-a"]).isdisjoint(groups["git-b"])
    assert set(groups["git-a"]) | set(groups["git-b"]) == every


def _manifest_groups() -> dict[str, tuple[str, ...]]:
    return {
        "coverage-free": ("c",),
        "traced-a": ("a",),
        "traced-b": ("b",),
        "git-a": ("g",),
        "git-b": ("h",),
    }


def test_manifest_check_passes_when_every_id_has_exactly_one_group(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    full = {"tests/t.py::t1", "tests/t.py::t2", "tests/t.py::t3", "tests/t.py::t4"}
    responses = iter(
        [
            full,  # full
            {"tests/t.py::t1"},  # timing
            {"tests/t.py::t2"},  # traced-a
            {"tests/t.py::t3"},  # traced-b
            {"tests/t.py::t4"},  # coverage-free
            {"tests/t.py::t1", "tests/t.py::t2"},  # git-a
            {"tests/t.py::t3", "tests/t.py::t4"},  # git-b
        ]
    )
    monkeypatch.setattr(tm, "_collect", lambda arguments: next(responses))
    assert tm.check(_manifest_groups()) == 0
    out = capsys.readouterr().out
    assert "in exactly one group" in out
    assert "git-a: 2" in out and "git-b: 2" in out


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
        [
            full,
            {"tests/t.py::t1"},
            {"tests/t.py::t2"},
            {"tests/t.py::t3"},
            {"tests/t.py::t4"},
            {"tests/t.py::t1", "tests/t.py::t2"},
            {"tests/t.py::t3", "tests/t.py::t4"},
        ]
    )
    monkeypatch.setattr(tm, "_collect", lambda arguments: next(responses))
    assert tm.check(_manifest_groups()) == 1
    assert "in no group" in capsys.readouterr().err


def test_manifest_check_fails_when_a_test_is_in_two_groups(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    full = {"tests/t.py::t1", "tests/t.py::t2", "tests/t.py::t4"}
    responses = iter(
        [
            full,
            {"tests/t.py::t1"},
            {"tests/t.py::t2"},
            {"tests/t.py::t2"},
            {"tests/t.py::t4"},
            {"tests/t.py::t1", "tests/t.py::t2"},
            {"tests/t.py::t4"},
        ]
    )
    monkeypatch.setattr(tm, "_collect", lambda arguments: next(responses))
    assert tm.check(_manifest_groups()) == 1
    assert "both" in capsys.readouterr().err


def test_manifest_check_fails_when_the_git_halves_do_not_partition(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    full = {"tests/t.py::t1", "tests/t.py::t2", "tests/t.py::t3", "tests/t.py::t4"}
    responses = iter(
        [
            full,
            {"tests/t.py::t1"},
            {"tests/t.py::t2"},
            {"tests/t.py::t3"},
            {"tests/t.py::t4"},
            {"tests/t.py::t1", "tests/t.py::t2"},
            {"tests/t.py::t2", "tests/t.py::t3", "tests/t.py::t4"},
        ]
    )
    monkeypatch.setattr(tm, "_collect", lambda arguments: next(responses))
    assert tm.check(_manifest_groups()) == 1
    assert "both git-a and git-b" in capsys.readouterr().err


def test_manifest_check_fails_when_a_git_half_is_incomplete(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    full = {"tests/t.py::t1", "tests/t.py::t2", "tests/t.py::t3", "tests/t.py::t4"}
    responses = iter(
        [
            full,
            {"tests/t.py::t1"},
            {"tests/t.py::t2"},
            {"tests/t.py::t3"},
            {"tests/t.py::t4"},
            {"tests/t.py::t1", "tests/t.py::t2"},
            {"tests/t.py::t3"},
        ]
    )
    monkeypatch.setattr(tm, "_collect", lambda arguments: next(responses))
    assert tm.check(_manifest_groups()) == 1
    assert "in no git group" in capsys.readouterr().err


def test_manifest_collect_writes_group_counts_for_declared_leg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[list[str]] = []

    def fake_collect(arguments: list[str]) -> set[str]:
        calls.append(arguments)
        return {"tests/t.py::t1", "tests/t.py::t2"}

    monkeypatch.setattr(tm, "_collect", fake_collect)
    out = tmp_path / "collect-ubuntu.json"
    rc = tm.main(
        [
            "--collect",
            "--manifest",
            str(MANIFEST),
            "--leg",
            "ubuntu",
            "--groups",
            "timing",
            "coverage-free",
            "traced-all",
            "--out",
            str(out),
        ]
    )
    assert rc == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["schema_version"] == 1
    assert report["leg"] == "ubuntu"
    assert report["os"] == platform.system()
    assert report["python"] == f"{sys.version_info.major}.{sys.version_info.minor}"
    assert report["groups"] == {"timing": 2, "coverage-free": 2, "traced-all": 2}
    assert report["total"] == 6
    assert len(calls) == 3
    assert "collected test IDs for ubuntu" in capsys.readouterr().out


def test_manifest_collect_rejects_a_group_the_leg_does_not_declare(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail_collect(arguments: list[str]) -> set[str]:
        raise AssertionError("collection must not run for an undeclared group")

    monkeypatch.setattr(tm, "_collect", fail_collect)
    out = tmp_path / "collect.json"
    assert (
        tm.main(
            [
                "--collect",
                "--manifest",
                str(MANIFEST),
                "--leg",
                "ubuntu",
                "--groups",
                "git-a",
                "--out",
                str(out),
            ]
        )
        == 2
    )
    assert "does not declare ledger groups" in capsys.readouterr().err
    assert not out.exists()


def test_manifest_collect_rejects_an_unknown_leg_and_duplicate_groups(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(tm, "_collect", lambda arguments: {"tests/t.py::t1"})
    out = tmp_path / "collect.json"
    assert (
        tm.main(
            [
                "--collect",
                "--manifest",
                str(MANIFEST),
                "--leg",
                "ghost",
                "--groups",
                "timing",
                "--out",
                str(out),
            ]
        )
        == 2
    )
    assert "unknown ledger leg" in capsys.readouterr().err
    assert (
        tm.main(
            [
                "--collect",
                "--manifest",
                str(MANIFEST),
                "--leg",
                "ubuntu",
                "--groups",
                "timing",
                "timing",
                "--out",
                str(out),
            ]
        )
        == 2
    )
    assert "lists a group twice" in capsys.readouterr().err


def test_manifest_collect_unknown_group_is_exit_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tm.load_manifest(MANIFEST)
    data["skip_ledger"]["ubuntu"]["groups"] = ["bogus"]  # type: ignore[index]
    custom = tmp_path / "shards.json"
    custom.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(tm, "_collect", lambda arguments: {"tests/t.py::t1"})
    out = tmp_path / "collect.json"
    assert (
        tm.main(
            [
                "--collect",
                "--manifest",
                str(custom),
                "--leg",
                "ubuntu",
                "--groups",
                "bogus",
                "--out",
                str(out),
            ]
        )
        == 2
    )
    assert "unknown ledger group" in capsys.readouterr().err
    assert not out.exists()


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


def _manifest_file(tmp_path: Path, manifest: dict[str, object]) -> Path:
    path = tmp_path / "shards.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_ledger_passes_when_manifest_group_counts_and_skips_match(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed", "passed", "passed", "skipped"])
    _write_collection_report(tmp_path, "ubuntu", {"timing": 4})
    manifest = _ledger_manifest(collected={"timing": 4}, skips=1)
    assert sl.check(tmp_path, manifest) == 0
    assert "matches its test and skip ledger" in capsys.readouterr().out


def test_ledger_adding_a_test_needs_no_ledger_edit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CON-90: the collected count and JUnit both grow; no manifest total is edited."""
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed", "passed", "passed", "passed", "skipped"])
    _write_collection_report(tmp_path, "ubuntu", {"timing": 5})
    manifest = _ledger_manifest(collected={"timing": 5}, skips=1)
    assert sl.check(tmp_path, manifest) == 0
    assert "test total mismatch" not in capsys.readouterr().err


def test_ledger_fails_when_one_test_disappears_without_a_skip_change(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed", "passed", "skipped"])
    _write_collection_report(tmp_path, "ubuntu", {"timing": 4})
    manifest = _ledger_manifest(collected={"timing": 4}, skips=1)
    assert sl.check(tmp_path, manifest) == 1
    err = capsys.readouterr().err
    assert "test total mismatch" in err and "manifest groups sum to 4" in err


def test_ledger_fails_when_the_skip_total_changes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed", "skipped", "skipped", "skipped"])
    _write_collection_report(tmp_path, "ubuntu", {"timing": 4})
    manifest = _ledger_manifest(collected={"timing": 4}, skips=1)
    assert sl.check(tmp_path, manifest) == 1
    err = capsys.readouterr().err
    assert "skip total mismatch" in err and "test total mismatch" not in err


def test_ledger_fails_on_a_failure_or_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed", "failed", "error", "skipped"])
    _write_collection_report(tmp_path, "ubuntu", {"timing": 4})
    manifest = _ledger_manifest(collected={"timing": 4}, skips=1)
    assert sl.check(tmp_path, manifest) == 1
    assert "failures and" in capsys.readouterr().err


def test_ledger_fails_when_a_junit_file_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_collection_report(tmp_path, "ubuntu", {"timing": 4})
    manifest = _ledger_manifest(collected={"timing": 4}, skips=1)
    assert sl.check(tmp_path, manifest) == 1
    assert "missing JUnit files" in capsys.readouterr().err


def test_ledger_sums_every_manifest_group_for_a_leg(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    collected = {"timing": 1, "coverage-free": 2, "traced-all": 5}
    _write_junit(
        tmp_path / "junit-ubuntu.xml",
        ["passed", "passed", "passed", "passed", "passed", "passed", "passed", "skipped"],
    )
    _write_collection_report(tmp_path, "ubuntu", collected)
    manifest = _ledger_manifest(collected=collected, skips=1)
    assert sl.check(tmp_path, manifest) == 0
    _write_junit(
        tmp_path / "junit-ubuntu.xml",
        ["passed", "passed", "passed", "passed", "passed", "passed", "skipped"],
    )
    assert sl.check(tmp_path, manifest) == 1
    err = capsys.readouterr().err
    assert "7 tests, manifest groups sum to 8" in err
    assert "(timing+coverage-free+traced-all)" in err


def test_ledger_sums_reports_split_across_jobs_for_one_leg(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    collected = {"timing": 2, "coverage-free": 1, "traced-all": 3}
    _write_junit(
        tmp_path / "junit-ubuntu.xml",
        ["passed", "passed", "passed", "passed", "passed", "skipped"],
    )
    _write_collection_report(
        tmp_path, "ubuntu", {"timing": 2}, filename="collect-ubuntu-timing.json"
    )
    _write_collection_report(
        tmp_path, "ubuntu", {"coverage-free": 1}, filename="collect-ubuntu-untraced.json"
    )
    _write_collection_report(
        tmp_path, "ubuntu", {"traced-all": 3}, filename="collect-ubuntu-traced.json"
    )
    manifest = _ledger_manifest(collected=collected, skips=1)
    assert sl.check(tmp_path, manifest) == 0
    assert "matches its test and skip ledger" in capsys.readouterr().out


def test_ledger_fails_when_a_collection_report_group_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    collected = {"timing": 4, "coverage-free": 2, "traced-all": 10}
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed", "passed", "passed", "skipped"])
    _write_collection_report(tmp_path, "ubuntu", {"timing": 4})
    manifest = _ledger_manifest(collected=collected, skips=1)
    assert sl.check(tmp_path, manifest) == 1
    err = capsys.readouterr().err
    assert "missing collection report for group(s): coverage-free, traced-all" in err


def test_ledger_duplicate_group_report_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed", "passed", "passed", "skipped"])
    _write_collection_report(
        tmp_path, "ubuntu", {"timing": 4}, filename="collect-ubuntu-timing.json"
    )
    _write_collection_report(
        tmp_path, "ubuntu", {"timing": 4}, filename="collect-ubuntu-timing-copy.json"
    )
    manifest = _ledger_manifest(collected={"timing": 4}, skips=1)
    assert (
        sl.main(["--dir", str(tmp_path), "--manifest", str(_manifest_file(tmp_path, manifest))])
        == 2
    )
    err = capsys.readouterr().err
    assert "delivers group 'timing' for leg 'ubuntu' twice" in err


@pytest.mark.parametrize(
    ("report_kwargs", "fragment"),
    [
        ({"groups": {"traced-all": 4}}, "not declared for leg 'ubuntu'"),
        ({"groups": {"timing": 4}, "os_name": "Windows"}, "expects 'Linux'"),
        ({"groups": {"timing": 4}, "python": "3.15"}, "expects '3.11'"),
        ({"groups": {"timing": 4}, "schema_version": 2}, "expected 1"),
        ({"groups": {"timing": 4}, "total": 99}, "group counts sum to 4"),
        ({"groups": {"timing": 0}, "total": 0}, "must be a positive integer"),
    ],
)
def test_ledger_rejects_a_report_that_does_not_match_the_manifest(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    report_kwargs: dict[str, object],
    fragment: str,
) -> None:
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed", "passed", "passed", "skipped"])
    _write_collection_report(tmp_path, "ubuntu", **report_kwargs)  # type: ignore[arg-type]
    manifest = _ledger_manifest(collected={"timing": 4}, skips=1)
    assert (
        sl.main(["--dir", str(tmp_path), "--manifest", str(_manifest_file(tmp_path, manifest))])
        == 2
    )
    assert fragment in capsys.readouterr().err


def test_ledger_malformed_collection_report_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed", "passed", "passed", "skipped"])
    (tmp_path / "collect-broken.json").write_text("{not json", encoding="utf-8")
    manifest = _ledger_manifest(collected={"timing": 4}, skips=1)
    assert (
        sl.main(["--dir", str(tmp_path), "--manifest", str(_manifest_file(tmp_path, manifest))])
        == 2
    )
    assert "is not valid JSON" in capsys.readouterr().err


def test_ledger_manifest_with_pinned_tests_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest: dict[str, object] = {
        "skip_ledger": {
            "ubuntu": {
                "tests": 4,
                "total": 1,
                "groups": ["timing"],
                "junit": ["junit-ubuntu.xml"],
                "os": "ubuntu",
                "python": "3.11",
            }
        }
    }
    path = _manifest_file(tmp_path, manifest)
    assert sl.main(["--dir", str(tmp_path), "--manifest", str(path)]) == 2
    assert "no longer supported" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("entry_update", "fragment"),
    [
        ({"groups": []}, "groups must be a non-empty list"),
        ({"groups": ["timing", "timing"]}, "lists a group twice"),
        ({"groups": ["bogus"]}, "unknown groups"),
        ({"os": "solaris"}, "os must be one of"),
        ({"python": ""}, "python must be a non-empty string"),
    ],
)
def test_ledger_manifest_rejects_an_invalid_leg(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    entry_update: dict[str, object],
    fragment: str,
) -> None:
    manifest: dict[str, object] = {
        "skip_ledger": {
            "ubuntu": {
                "total": 1,
                "groups": ["timing"],
                "junit": ["junit-ubuntu.xml"],
                "os": "ubuntu",
                "python": "3.11",
                **entry_update,
            }
        }
    }
    path = _manifest_file(tmp_path, manifest)
    assert sl.main(["--dir", str(tmp_path), "--manifest", str(path)]) == 2
    assert fragment in capsys.readouterr().err


def test_ledger_malformed_junit_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "junit-ubuntu.xml").write_text("<testsuites>", encoding="utf-8")
    _write_collection_report(tmp_path, "ubuntu", {"timing": 4})
    manifest = _ledger_manifest(collected={"timing": 4}, skips=1)
    assert (
        sl.main(["--dir", str(tmp_path), "--manifest", str(_manifest_file(tmp_path, manifest))])
        == 2
    )
    assert "cannot parse" in capsys.readouterr().err


def test_ledger_junit_without_a_testsuite_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "junit-ubuntu.xml").write_text("<testsuites/>", encoding="utf-8")
    _write_collection_report(tmp_path, "ubuntu", {"timing": 4})
    manifest = _ledger_manifest(collected={"timing": 4}, skips=1)
    assert (
        sl.main(["--dir", str(tmp_path), "--manifest", str(_manifest_file(tmp_path, manifest))])
        == 2
    )
    assert "no testsuite element" in capsys.readouterr().err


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
    _write_collection_report(tmp_path, "ubuntu", {"timing": 1})
    _write_collection_report(tmp_path, "serial-ubuntu-3.11", {"timing": 2})
    _write_collection_report(tmp_path, "serial-ubuntu-3.15", {"timing": 3}, python="3.15")
    manifest: dict[str, object] = {
        "skip_ledger": {
            "ubuntu": {
                "total": 0,
                "groups": ["timing"],
                "junit": ["junit-ubuntu.xml"],
                "os": "ubuntu",
                "python": "3.11",
            },
            "serial-ubuntu-3.11": {
                "total": 1,
                "groups": ["timing"],
                "junit": ["junit-serial-ubuntu-3.11.xml"],
                "os": "ubuntu",
                "python": "3.11",
            },
            # Each serial leg sums its own collection report; the Python 3.15 lane is
            # expected to collect a different count than the 3.11 lane.
            "serial-ubuntu-3.15": {
                "total": 0,
                "groups": ["timing"],
                "junit": ["junit-serial-ubuntu-3.15.xml"],
                "os": "ubuntu",
                "python": "3.15",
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
    manifest = {
        "skip_ledger": {
            "ubuntu": {
                "total": 0,
                "groups": ["timing"],
                "junit": ["u.xml"],
                "os": "ubuntu",
                "python": "3.11",
            }
        },
        "events": {"pull_request": ["ubuntu"]},
    }
    path = _manifest_file(tmp_path, manifest)
    assert sl.main(["--dir", str(tmp_path), "--manifest", str(path), "--event", "bogus"]) == 2
    assert "unknown CI event 'bogus'" in capsys.readouterr().err


def test_ledger_event_naming_an_unknown_leg_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = {
        "skip_ledger": {
            "ubuntu": {
                "total": 0,
                "groups": ["timing"],
                "junit": ["u.xml"],
                "os": "ubuntu",
                "python": "3.11",
            }
        },
        "events": {"pull_request": ["ubuntu", "ghost"]},
    }
    path = _manifest_file(tmp_path, manifest)
    assert sl.main(["--dir", str(tmp_path), "--manifest", str(path)]) == 2
    assert "unknown legs" in capsys.readouterr().err


def test_ledger_summary_appends_a_markdown_table(tmp_path: Path) -> None:
    _write_junit(tmp_path / "junit-ubuntu.xml", ["passed", "skipped"])
    _write_collection_report(tmp_path, "ubuntu", {"timing": 2})
    summary = tmp_path / "summary.md"
    manifest = _ledger_manifest(collected={"timing": 2}, skips=1)
    assert sl.check(tmp_path, manifest, "pull_request", summary) == 0
    text = summary.read_text(encoding="utf-8")
    assert "### CI leg totals (pull_request)" in text
    assert "| ubuntu | 2 | 1 | 1 | 0 | 0 |" in text
