"""Unit tests for the CON-51 skip register (``scripts/ci/skip_register.json``) and its checker.

The register is the machine-readable form of TRACEABILITY §5.7, so the tests here cover the
identity rules that keep it honest: exact and glob matches on file, test and parameter,
leg scoping by OS, Python and git, the per-leg stale-entry rule, ambiguity as a hard error,
and the fail-closed schema. One test pins the register to §5.7, including the "Skipped on"
column, so the docs and the JSON cannot drift apart.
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

OS_NAMES = {"ubuntu": "ubuntu", "windows": "Windows", "macos": "macOS", "linux": "Linux"}
ALL_OS = {"ubuntu", "windows", "macos", "linux"}
POSIX_OS = {"ubuntu", "macos", "linux"}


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
    legs: dict[str, dict[str, object]] | None = None,
    events: dict[str, list[str]] | None = None,
    os_name: str = "ubuntu",
    python: str = "3.11",
    git: str | None = None,
    junit: tuple[str, ...] = ("junit.xml",),
    tests: int = 1,
    skipped: int = 1,
) -> Path:
    if legs is None:
        leg: dict[str, object] = {
            "total": skipped,
            "tests": tests,
            "junit": list(junit),
            "os": os_name,
            "python": python,
        }
        if git is not None:
            leg["git_version"] = git
        legs = {"leg": leg}
    data: dict[str, object] = {"skip_ledger": legs}
    if events is not None:
        data["events"] = events
    path.write_text(json.dumps(data) + "\n", encoding="utf-8")
    return path


def _entry(**overrides: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "id": "entry",
        "class": "platform-precondition",
        "legs": {"os": ["ubuntu"], "python": None, "git": None},
        "files": ["tests/unit/test_x.py"],
        "tests": ["test_x"],
        "params": [""],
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
    entries = entries if entries is not None else [_entry()]
    tmp_path.mkdir(parents=True, exist_ok=True)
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
            ("tests.unit.test_globbed", "test_globbed_two", "skipped"),
        ],
        entries=entries,
    )
    assert rc == 0


def test_a_parameter_matches_its_param_glob(tmp_path: Path) -> None:
    entries = [_entry(id="dir-fd", tests=["test_x"], params=["dir_fd*"])]
    rc = _run(
        tmp_path,
        cases=[
            ("tests.unit.test_x", "test_x[dir_fd]", "skipped"),
            ("tests.unit.test_x", "test_x[by_path]", "passed"),
        ],
        entries=entries,
    )
    assert rc == 0


def test_a_registered_base_with_an_unregistered_parameter_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entries = [_entry(id="dir-fd", tests=["test_x"], params=["dir_fd"])]
    rc = _run(
        tmp_path,
        cases=[
            ("tests.unit.test_x", "test_x[dir_fd]", "skipped"),
            ("tests.unit.test_x", "test_x[by_path]", "skipped"),
        ],
        entries=entries,
    )
    assert rc == 1
    err = capsys.readouterr().err
    assert "tests/unit/test_x.py::test_x[by_path]" in err
    assert "test_x[dir_fd]" not in err


def test_a_skip_matching_two_entries_is_an_ambiguity_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entries = [
        _entry(id="wide", tests=["test_x"], params=["dir_*"]),
        _entry(id="narrow", tests=["test_x"], params=["dir_fd"]),
    ]
    rc = _run(tmp_path, cases=[("tests.unit.test_x", "test_x[dir_fd]", "skipped")], entries=entries)
    assert rc == 1
    err = capsys.readouterr().err
    assert "more than one register entry" in err
    assert "tests/unit/test_x.py::test_x[dir_fd] matches [narrow, wide]" in err


def test_unparametrized_entry_does_not_cover_a_parameterized_skip(tmp_path: Path) -> None:
    rc = _run(
        tmp_path,
        cases=[("tests.unit.test_x", "test_x[extra]", "skipped")],
        entries=[_entry(tests=["test_x"], params=[""])],
    )
    assert rc == 1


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


def test_a_leg_claimed_without_evidence_fails_naming_entry_and_leg(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _junit(tmp_path / "win.xml", [("tests.unit.test_x", "test_x", "skipped")])
    _junit(tmp_path / "ubu.xml", [("tests.unit.test_x", "test_x", "passed")])
    manifest = _manifest(
        tmp_path / "manifest.json",
        legs={
            "win": {
                "total": 1,
                "tests": 1,
                "junit": ["win.xml"],
                "os": "windows",
                "python": "3.11",
            },
            "ubu": {"total": 1, "tests": 1, "junit": ["ubu.xml"], "os": "ubuntu", "python": "3.11"},
        },
    )
    entries = [
        _entry(id="claims-both", legs={"os": ["windows", "ubuntu"], "python": None, "git": None})
    ]
    register = _register(tmp_path / "register.json", entries)
    rc = sr.main(["--dir", str(tmp_path), "--manifest", str(manifest), "--register", str(register)])
    assert rc == 1
    err = capsys.readouterr().err
    assert "claims-both (ubu)" in err
    assert "claims-both (win)" not in err


def test_an_optional_entry_with_no_skip_passes(tmp_path: Path) -> None:
    entries = [
        _entry(id="live"),
        _entry(id="capability", files=["tests/unit/test_gone.py"], optional=True),
    ]
    assert _run(tmp_path, entries=entries) == 0


def test_an_optional_entry_does_not_become_a_blank_cheque(tmp_path: Path) -> None:
    entries = [
        _entry(id="live"),
        _entry(
            id="capability",
            files=["tests/unit/test_gone.py"],
            tests=["test_gone"],
            params=[""],
            optional=True,
        ),
    ]
    assert _run(tmp_path, entries=entries) == 0
    rc = _run(
        tmp_path / "b",
        cases=[
            ("tests.unit.test_x", "test_x", "skipped"),
            ("tests.unit.test_gone", "test_gone[new-param]", "skipped"),
        ],
        entries=entries,
    )
    assert rc == 1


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


def test_a_skipped_and_failing_testcase_still_fails_with_a_matching_entry(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = _run(tmp_path, cases=[("tests.unit.test_x", "test_x", "skipped-failed")])
    assert rc == 1
    err = capsys.readouterr().err
    assert "both skipped and failing" in err
    assert "tests/unit/test_x.py::test_x" in err


def test_register_reasons_are_not_placeholders() -> None:
    register = json.loads(REGISTER.read_text(encoding="utf-8"))
    reasons = [entry["reason"] for entry in register["entries"]]
    assert len(reasons) == len(set(reasons)), "reasons must be unique to locate their docs row"
    for reason in reasons:
        assert reason.strip().lower() not in {"", "unspecified", "todo", "n/a"}


def _skipped_on(entry: dict[str, Any]) -> str:
    """The same leg statement the §5.7 generator writes, recomputed from the JSON entry."""
    legs = entry["legs"]
    oses = set(legs["os"])
    if oses == ALL_OS:
        base = "every leg"
    elif oses == POSIX_OS:
        base = "every POSIX leg (ubuntu, macOS, git-minimum)"
    elif len(oses) == 1:
        base = OS_NAMES[next(iter(oses))]
    else:
        base = " and ".join(OS_NAMES[name] for name in legs["os"])
    extra = []
    if legs["python"] is not None:
        extra.append(f"Python {legs['python']}")
    if legs["git"] is not None:
        extra.append(f"git {legs['git']}")
    if extra:
        if oses == ALL_OS:
            base = "any leg"
        elif oses == POSIX_OS:
            base = "any POSIX leg"
        return f"{base} with {' and '.join(extra)}"
    return base


def _doc_errors(section: str, entries: list[dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    lines = section.splitlines()
    for entry in entries:
        if entry["optional"]:
            continue
        marker = f"| {entry['reason']} |"
        rows = [line for line in lines if line.startswith("| ") and marker in line]
        if len(rows) != 1:
            errors.append(f"{entry['id']}: found {len(rows)} docs rows for its reason")
            continue
        cells = [cell.strip() for cell in rows[0].strip("|").split("|")]
        if len(cells) != 4:
            errors.append(f"{entry['id']}: row has {len(cells)} cells, expected 4")
            continue
        tests_cell, leg_cell, _reason, _guarantee = cells
        expected_leg = _skipped_on(entry)
        if leg_cell != expected_leg:
            errors.append(
                f"{entry['id']}: docs says {leg_cell!r}, register implies {expected_leg!r}"
            )
        for pattern in entry["tests"]:
            if f"`{pattern}`" not in tests_cell:
                errors.append(f"{entry['id']}: test glob {pattern!r} missing from docs")
        for pattern in entry["params"]:
            if f"`{pattern}`" not in tests_cell:
                errors.append(f"{entry['id']}: param glob {pattern!r} missing from docs")
    return errors


def _section_5_7() -> str:
    text = TRACEABILITY.read_text(encoding="utf-8")
    return text.split("### 5.7", 1)[1].split("### 5.6", 1)[0]


def test_docs_5_7_lists_every_required_entry_and_its_legs() -> None:
    section = _section_5_7()
    register = json.loads(REGISTER.read_text(encoding="utf-8"))
    assert "skip_register.json" in section
    assert _doc_errors(section, register["entries"]) == []


def test_docs_5_7_leg_column_mutation_is_caught() -> None:
    section = _section_5_7()
    register = json.loads(REGISTER.read_text(encoding="utf-8"))
    assert _doc_errors(section, register["entries"]) == []
    mutated = section.replace(
        "| Windows | Windows has no POSIX sessions (os.getsid) |",
        "| macOS | Windows has no POSIX sessions (os.getsid) |",
        1,
    )
    assert mutated != section
    errors = _doc_errors(mutated, register["entries"])
    assert any("windows-no-posix-sessions" in error and "macOS" in error for error in errors), (
        errors
    )


def _event_manifest(
    path: Path,
    *,
    events: dict[str, list[str]],
    legs: dict[str, dict[str, object]],
) -> Path:
    return _manifest(path, legs=legs, events=events)


def test_register_checks_only_the_legs_the_selected_event_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _junit(tmp_path / "pr.xml", [("tests.unit.test_x", "test_x", "skipped")])
    legs: dict[str, dict[str, object]] = {
        "pr-leg": {
            "total": 1,
            "tests": 1,
            "junit": ["pr.xml"],
            "os": "ubuntu",
            "python": "3.11",
        },
        "serial-leg": {
            "total": 1,
            "tests": 1,
            "junit": ["serial.xml"],
            "os": "ubuntu",
            "python": "3.12",
        },
    }
    manifest = _event_manifest(
        tmp_path / "manifest.json",
        legs=legs,
        events={"pull_request": ["pr-leg"], "push": ["serial-leg"]},
    )
    register = _register(tmp_path / "register.json", [_entry()])
    base = ["--dir", str(tmp_path), "--manifest", str(manifest), "--register", str(register)]
    assert sr.main([*base, "--event", "pull_request"]) == 0
    assert sr.main([*base, "--event", "push"]) == 1
    assert "missing JUnit file serial.xml" in capsys.readouterr().err


def test_register_unknown_event_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _junit(tmp_path / "junit.xml", [("tests.unit.test_x", "test_x", "skipped")])
    legs: dict[str, dict[str, object]] = {
        "leg": {"total": 1, "tests": 1, "junit": ["junit.xml"], "os": "ubuntu", "python": "3.11"}
    }
    manifest = _event_manifest(
        tmp_path / "manifest.json", legs=legs, events={"pull_request": ["leg"]}
    )
    register = _register(tmp_path / "register.json", [_entry()])
    rc = sr.main(
        [
            "--dir",
            str(tmp_path),
            "--manifest",
            str(manifest),
            "--register",
            str(register),
            "--event",
            "bogus",
        ]
    )
    assert rc == 2
    assert "unknown CI event 'bogus'" in capsys.readouterr().err


def test_register_events_must_name_existing_legs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _junit(tmp_path / "junit.xml", [("tests.unit.test_x", "test_x", "skipped")])
    legs: dict[str, dict[str, object]] = {
        "leg": {"total": 1, "tests": 1, "junit": ["junit.xml"], "os": "ubuntu", "python": "3.11"}
    }
    manifest = _event_manifest(
        tmp_path / "manifest.json", legs=legs, events={"pull_request": ["leg", "ghost"]}
    )
    register = _register(tmp_path / "register.json", [_entry()])
    rc = sr.main(["--dir", str(tmp_path), "--manifest", str(manifest), "--register", str(register)])
    assert rc == 2
    assert "unknown legs" in capsys.readouterr().err


def test_register_summary_appends_a_markdown_table(tmp_path: Path) -> None:
    summary = tmp_path / "summary.md"
    tmp_path.mkdir(parents=True, exist_ok=True)
    junit = _junit(tmp_path / "junit.xml", [("tests.unit.test_x", "test_x", "skipped")])
    manifest = _manifest(tmp_path / "manifest.json", junit=(junit.name,))
    register = _register(tmp_path / "register.json", [_entry()])
    rc = sr.main(
        [
            "--dir",
            str(tmp_path),
            "--manifest",
            str(manifest),
            "--register",
            str(register),
            "--summary",
            str(summary),
        ]
    )
    assert rc == 0
    text = summary.read_text(encoding="utf-8")
    assert "### CI leg skip identities (pull_request)" in text
    assert "| leg | ubuntu | 3.11 | - | 1 | 1 | 0 |" in text


def test_real_manifest_declares_the_legs_each_event_runs() -> None:
    manifest = json.loads((REPO / "tests" / "ci_shards.json").read_text(encoding="utf-8"))
    legs = manifest["skip_ledger"]
    events = manifest["events"]
    assert events["pull_request"] == ["ubuntu", "windows", "macos", "git-minimum"]
    assert events["push"] == [
        "serial-ubuntu-3.11",
        "serial-windows-3.11",
        "serial-macos-3.11",
        "git-minimum-all",
    ]
    full = [
        f"serial-{os_name}-{python}"
        for os_name in ("ubuntu", "windows", "macos")
        for python in ("3.11", "3.12", "3.13", "3.14", "3.15")
    ] + ["git-minimum-all"]
    assert events["schedule"] == full
    assert events["workflow_dispatch"] == full
    pr_files = [name for leg in events["pull_request"] for name in legs[leg]["junit"]]
    assert len(pr_files) == 12
    assert pr_files[:3] == [
        "junit-ubuntu-timing.xml",
        "junit-ubuntu-traced-all.xml",
        "junit-ubuntu-untraced.xml",
    ]
    for leg in events["push"]:
        if leg.startswith("serial-"):
            _, os_name, python = leg.split("-")
            assert legs[leg]["junit"] == [
                f"junit-serial-{os_name}-{python}-timing.xml",
                f"junit-serial-{os_name}-{python}-traced.xml",
            ]
    for event_legs in events.values():
        for leg in event_legs:
            assert leg in legs
            assert "os" in legs[leg] and "python" in legs[leg]
    for os_name, skips in {
        "ubuntu": (43, 42, 39, 39, 39),
        "windows": (222, 221, 218, 218, 218),
        "macos": (50, 49, 46, 46, 46),
    }.items():
        assert legs[os_name]["total"] == skips[0]
        for python, expected in zip(("3.11", "3.12", "3.13", "3.14", "3.15"), skips, strict=True):
            assert legs[f"serial-{os_name}-{python}"]["total"] == expected
    assert legs["git-minimum"]["total"] == 59
    assert legs["git-minimum-all"]["total"] == 59
    # Test totals vary by Python version because test_safefs parametrizes a codec
    # test over encodings.aliases, which differs between CPython releases. These are
    # the counts measured on workflow_dispatch run 49703275702 (same on all three OS),
    # plus the 95 offline tests added by CON-56: 35 in test_e2e_framework.py, 12 in
    # test_e2e_drivers.py, 35 in test_e2e_slice3.py, 11 in test_e2e_slice4.py, 1 in
    # test_testkit_net_monitor.py and the manifest exclusion guard in
    # test_ci_gate_checkers.py, plus 1 product regression test for CON-104/CON-105/CON-106
    # in test_render_report.py, plus the 3 offline SARIF schema tests added by CON-69
    # (2 in tests/spec/test_sarif_schema.py and 1 in tests/unit/test_render_sarif.py).
    tests_by_python = {
        "3.11": 11498,
        "3.12": 11498,
        "3.13": 11507,
        "3.14": 11514,
        "3.15": 11571,
    }
    for leg in events["pull_request"]:
        assert legs[leg]["tests"] == tests_by_python["3.11"], leg
    for leg in events["push"]:
        if leg.startswith("serial-"):
            _, _, python = leg.split("-")
            assert legs[leg]["tests"] == tests_by_python[python], leg
    for leg in events["schedule"]:
        if leg.startswith("serial-"):
            _, os_name, python = leg.split("-")
            assert legs[leg]["tests"] == tests_by_python[python], leg
    assert legs["git-minimum-all"]["tests"] == tests_by_python["3.12"]
    assert {leg["tests"] for leg in legs.values()} == set(tests_by_python.values())
