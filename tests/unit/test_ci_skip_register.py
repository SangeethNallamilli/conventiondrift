"""Unit tests for the CON-51 skip register (``scripts/ci/skip_register.json``) and its checker.

The register is the machine-readable form of TRACEABILITY §5.7, so the tests here cover the
identity rules that keep it honest: exact and glob matches, leg scoping by OS, Python and git,
the stale-entry and unmatched-skip failures, and the fail-closed schema. One test also pins
the register to §5.7 so the docs and the JSON cannot drift apart.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Protocol, cast

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts" / "ci"
REGISTER = SCRIPTS / "skip_register.json"
TRACEABILITY = REPO / "docs" / "TRACEABILITY.md"


def _load(name: str, filename: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class _RegisterModule(Protocol):
    def check(self, directory: Path, manifest: Path, register: Path) -> int: ...

    def main(self, argv: list[str] | None = None) -> int: ...


sr: _RegisterModule = cast(
    _RegisterModule, _load("ci_check_skip_register", "check_skip_register.py")
)

Case = tuple[str, str, str]  # (classname, test name, outcome)


def _junit(path: Path, cases: Iterable[Case]) -> Path:
    """One JUnit file; an outcome is passed/skipped/failed/skipped-failed."""
    root = ET.Element("testsuites")
    suite = ET.SubElement(root, "testsuite", name="pytest", tests="0", failures="0", errors="0")
    for classname, name, outcome in cases:
        case = ET.SubElement(suite, "testcase", classname=classname, name=name)
        if outcome in {"skipped", "skipped-failed"}:
            ET.SubElement(case, "skipped", message="test reason")
        if outcome in {"failed", "skipped-failed"}:
            ET.SubElement(case, "failure", message="boom")
    path.write_text(ET.tostring(root, encoding="unicode"), encoding="utf-8")
    return path


def _manifest(
    path: Path,
    *,
    os_name: str = "ubuntu",
    python: str = "3.11",
    git: str | None = None,
    junit: tuple[str, ...] = ("junit.xml",),
    tests: int = 1,
    skipped: int = 1,
) -> Path:
    leg: dict[str, object] = {
        "total": skipped,
        "tests": tests,
        "junit": list(junit),
        "os": os_name,
        "python": python,
    }
    if git is not None:
        leg["git_version"] = git
    path.write_text(json.dumps({"skip_ledger": {"leg": leg}}) + "\n", encoding="utf-8")
    return path


def _entry(**overrides: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "id": "entry",
        "class": "platform-precondition",
        "legs": {"os": ["ubuntu"], "python": None, "git": None},
        "files": ["tests/unit/test_x.py"],
        "tests": ["test_x"],
        "reason": "a measured precondition cannot hold on that leg",
        "guarantee": "the behaviour that leg does not verify",
        "optional": False,
    }
    entry.update(overrides)
    return entry


def _register(path: Path, entries: list[dict[str, object]]) -> Path:
    path.write_text(json.dumps({"schema_version": 1, "entries": entries}) + "\n", encoding="utf-8")
    return path


def _run(
    tmp_path: Path,
    *,
    cases: list[Case] | None = None,
    entries: list[dict[str, object]] | None = None,
    os_name: str = "ubuntu",
    python: str = "3.11",
    git: str | None = None,
    junit_name: str = "junit.xml",
) -> int:
    cases = cases if cases is not None else [("tests.unit.test_x", "test_x", "skipped")]
    tmp_path.mkdir(parents=True, exist_ok=True)
    entries = entries if entries is not None else [_entry()]
    junit = _junit(tmp_path / junit_name, cases)
    manifest = _manifest(
        tmp_path / "manifest.json",
        os_name=os_name,
        python=python,
        git=git,
        junit=(junit.name,),
        tests=len(cases),
        skipped=sum(1 for _, _, outcome in cases if outcome.startswith("skipped")),
    )
    register = _register(tmp_path / "register.json", entries)
    return sr.main(
        ["--dir", str(tmp_path), "--manifest", str(manifest), "--register", str(register)]
    )


def test_exact_and_glob_matches_pass(tmp_path: Path) -> None:
    entries = [
        _entry(id="exact"),
        _entry(id="glob", files=["tests/unit/test_*.py"], tests=["test_glob*"]),
    ]
    rc = _run(
        tmp_path,
        cases=[
            ("tests.unit.test_x", "test_x", "skipped"),
            ("tests.unit.test_globbed", "test_globbed", "skipped"),
            ("tests.unit.test_globbed", "test_globbed_two[c]", "skipped"),
        ],
        entries=entries,
    )
    assert rc == 0


def test_a_parameterized_id_matches_by_its_test_name(tmp_path: Path) -> None:
    junit = tmp_path / "junit.xml"
    root = ET.Element("testsuites")
    suite = ET.SubElement(root, "testsuite")
    case = ET.SubElement(suite, "testcase", classname="tests.unit.test_x", name="test_x[a-b]")
    ET.SubElement(case, "skipped", message="reason")
    junit.write_text(ET.tostring(root, encoding="unicode"), encoding="utf-8")
    manifest = _manifest(tmp_path / "manifest.json")
    register = _register(tmp_path / "register.json", [_entry(tests=["test_x"])])
    assert (
        sr.main(["--dir", str(tmp_path), "--manifest", str(manifest), "--register", str(register)])
        == 0
    )


def test_os_scope_rejects_a_windows_entry_on_ubuntu(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = _run(tmp_path, entries=[_entry(legs={"os": ["windows"], "python": None, "git": None})])
    assert rc == 1
    assert "tests/unit/test_x.py::test_x" in capsys.readouterr().err


def test_python_constraint_allows_3_11_and_rejects_3_12(tmp_path: Path) -> None:
    below = _entry(legs={"os": ["ubuntu"], "python": "<3.12", "git": None})
    assert _run(tmp_path / "a", entries=[below], python="3.11") == 0
    assert _run(tmp_path / "b", entries=[below], python="3.12") == 1


def test_python_constraint_rejects_a_leg_below_its_floor(tmp_path: Path) -> None:
    at_least = _entry(legs={"os": ["ubuntu"], "python": ">=3.12", "git": None})
    assert _run(tmp_path / "a", entries=[at_least], python="3.11") == 1
    assert _run(tmp_path / "b", entries=[at_least], python="3.12") == 0


def test_git_constraint_scopes_an_entry(tmp_path: Path) -> None:
    old_git = _entry(legs={"os": ["ubuntu"], "python": None, "git": "<2.31"})
    assert _run(tmp_path / "a", entries=[old_git], git="2.30.9") == 0
    assert _run(tmp_path / "b", entries=[old_git], git="2.47.1") == 1


def test_an_unmatched_skip_fails_with_the_nodeid(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = _run(tmp_path, entries=[_entry(files=["tests/unit/test_other.py"])])
    assert rc == 1
    assert "tests/unit/test_x.py::test_x" in capsys.readouterr().err


def test_a_stale_required_entry_fails_with_its_id(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entries = [
        _entry(id="live"),
        _entry(id="stale", files=["tests/unit/test_gone.py"]),
    ]
    rc = _run(tmp_path, entries=entries)
    assert rc == 1
    assert "stale" in capsys.readouterr().err


def test_an_optional_entry_with_no_skip_passes(tmp_path: Path) -> None:
    entries = [
        _entry(id="live"),
        _entry(id="capability", files=["tests/unit/test_gone.py"], optional=True),
    ]
    assert _run(tmp_path, entries=entries) == 0


def test_unknown_schema_key_is_an_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc = _run(tmp_path, entries=[_entry(typo=True)])
    assert rc == 2
    assert "unknown keys" in capsys.readouterr().err


def test_missing_schema_version_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    junit = _junit(tmp_path / "junit.xml", [("tests.unit.test_x", "test_x", "skipped")])
    manifest = _manifest(tmp_path / "manifest.json", junit=(junit.name,))
    register = tmp_path / "register.json"
    register.write_text(json.dumps({"entries": [_entry()]}) + "\n", encoding="utf-8")
    rc = sr.main(["--dir", str(tmp_path), "--manifest", str(manifest), "--register", str(register)])
    assert rc == 2
    assert "schema_version" in capsys.readouterr().err


def test_a_missing_junit_file_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    manifest = _manifest(tmp_path / "manifest.json", junit=("absent.xml",))
    register = _register(tmp_path / "register.json", [_entry(optional=True)])
    rc = sr.main(["--dir", str(tmp_path), "--manifest", str(manifest), "--register", str(register)])
    assert rc == 1
    assert "missing JUnit file absent.xml" in capsys.readouterr().err


def test_a_failing_testcase_is_not_a_matched_skip(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = _run(tmp_path, cases=[("tests.unit.test_x", "test_x", "skipped-failed")])
    assert rc == 1
    err = capsys.readouterr().err
    assert "both skipped and failing" in err
    assert "tests/unit/test_x.py::test_x" in err


def test_register_reasons_are_not_placeholders() -> None:
    register = json.loads(REGISTER.read_text(encoding="utf-8"))
    for entry in register["entries"]:
        assert entry["reason"].strip().lower() not in {"", "unspecified", "todo", "n/a"}


def test_docs_5_7_lists_every_required_entry() -> None:
    section = TRACEABILITY.read_text(encoding="utf-8").split("### 5.7", 1)[1].split("### 5.6", 1)[0]
    register = json.loads(REGISTER.read_text(encoding="utf-8"))
    assert "skip_register.json" in section
    for entry in register["entries"]:
        if entry["optional"]:
            continue
        assert entry["reason"] in section, entry["id"]
        for pattern in entry["tests"]:
            assert pattern in section, f"{entry['id']}: {pattern}"
