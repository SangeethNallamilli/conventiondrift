"""T-030 slice 2: the interpreter picker (SEC-SR004).

Every case runs the shipped ``entry/pick-python.sh`` under ``bash`` with an environment
built from scratch — an empty PATH, a fake tool cache — so a case cannot pass by finding
the machine's own Python. The stubs are real executable files that answer ``-I`` with the
version they claim, which is exactly the interface the picker verifies.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform == "win32",
    reason="the picker is a bash script; its execution is proven on ubuntu and macOS",
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "entry" / "pick-python.sh"
BASH = shutil.which("bash") or "/bin/bash"
"""The host shell that runs the picker; the child PATH stays explicit per case."""

NO_PYTHON = (
    "conventiondrift: error: Python 3.11 or newer is required; "
    "none was found in the runner tool cache or on PATH\n"
)


def _stub(path: Path, version: str) -> Path:
    """An executable that reports *version*, as the real interpreter would under ``-I``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'#!/bin/sh\nprintf "%s\\n" "{version}"\n', encoding="utf-8")
    path.chmod(0o755)
    return path


def _cache(tmp_path: Path) -> Path:
    cache = tmp_path / "cache"
    (cache / "Python").mkdir(parents=True)
    return cache


def _version_dir(cache: Path, name: str, version: str) -> Path:
    """A tool-cache version directory with a POSIX interpreter inside."""
    return _stub(cache / "Python" / name / "bin" / "python3", version)


def _env(tmp_path: Path, *, cache: Path | None, path_dirs: list[Path]) -> dict[str, str]:
    """An explicit environment: no inherited PATH, no inherited tool cache."""
    empty = tmp_path / "empty-bin"
    empty.mkdir(exist_ok=True)
    dirs = [*path_dirs, empty]
    return {
        "PATH": os.pathsep.join(str(directory) for directory in dirs),
        "RUNNER_TOOL_CACHE": str(cache) if cache is not None else "",
        "HOME": str(tmp_path / "home"),
        "GITHUB_ENV": str(tmp_path / "github_env"),
        "GITHUB_PATH": str(tmp_path / "github_path"),
        "GITHUB_OUTPUT": str(tmp_path / "github_output"),
    }


def _run(tmp_path: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run the picker; assert afterwards that it wrote none of the runner files."""
    proc = subprocess.run(  # noqa: S603 - argv list, no shell
        [BASH, str(SCRIPT)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    for name in ("GITHUB_ENV", "GITHUB_PATH", "GITHUB_OUTPUT"):
        target = Path(env[name])
        assert not target.exists(), f"the picker wrote {name}"
    return proc


def _selected(tmp_path: Path, *, cache: Path | None, path_dirs: list[Path] | None = None) -> str:
    proc = _run(tmp_path, _env(tmp_path, cache=cache, path_dirs=path_dirs or []))
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stderr == ""
    lines = proc.stdout.splitlines()
    assert len(lines) == 1, proc.stdout
    assert os.path.isabs(lines[0]), lines[0]
    return lines[0]


# --- the tool cache -------------------------------------------------------------------------


def test_a_cached_interpreter_is_printed(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    stub = _version_dir(cache, "3.12.4", "3.12")
    assert _selected(tmp_path, cache=cache) == str(stub)


def test_the_highest_cached_version_wins(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    _version_dir(cache, "3.11.9", "3.11")
    high = _version_dir(cache, "3.13.1", "3.13")
    assert _selected(tmp_path, cache=cache) == str(high)


@pytest.mark.parametrize("name", ["3.12", "3.12.4.1", "v3.12.4", "3.x.y", "3.12.4-rc1"])
def test_a_version_directory_name_must_be_exact(tmp_path: Path, name: str) -> None:
    cache = _cache(tmp_path)
    _version_dir(cache, name, "3.12")  # a working stub, but the name is not 3.x.y
    proc = _run(tmp_path, _env(tmp_path, cache=cache, path_dirs=[]))
    assert proc.returncode == 2, (proc.returncode, proc.stdout)
    assert proc.stdout == ""
    assert proc.stderr == NO_PYTHON


def test_a_symlinked_version_directory_is_ignored(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    outside = _stub(tmp_path / "elsewhere" / "bin" / "python3", "3.13")
    (cache / "Python" / "3.13.1").symlink_to(outside.parent.parent)
    real = _version_dir(cache, "3.11.9", "3.11")
    assert _selected(tmp_path, cache=cache) == str(real)


def test_a_candidate_reporting_older_python_is_skipped(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    _version_dir(cache, "3.13.1", "3.10")  # named high, reports 3.10
    newer = _version_dir(cache, "3.12.4", "3.12")
    assert _selected(tmp_path, cache=cache) == str(newer)


def test_a_candidate_without_an_interpreter_is_skipped(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    (cache / "Python" / "3.13.1" / "bin").mkdir(parents=True)  # no interpreter file
    real = _version_dir(cache, "3.11.9", "3.11")
    assert _selected(tmp_path, cache=cache) == str(real)


# --- the PATH fallback ----------------------------------------------------------------------


def test_a_path_interpreter_is_resolved_to_one_absolute_file(tmp_path: Path) -> None:
    cache = tmp_path / "empty-cache"  # exists but has no Python directory
    cache.mkdir()
    bindir = tmp_path / "path-bin"
    stub = _stub(bindir / "python3", "3.11")
    chosen = _selected(tmp_path, cache=cache, path_dirs=[bindir])
    assert chosen == str(stub)
    assert os.pathsep not in chosen


def test_a_path_python_that_is_too_old_is_not_accepted(tmp_path: Path) -> None:
    bindir = tmp_path / "path-bin"
    _stub(bindir / "python3", "3.9")
    proc = _run(tmp_path, _env(tmp_path, cache=None, path_dirs=[bindir]))
    assert proc.returncode == 2
    assert proc.stdout == ""
    assert proc.stderr == NO_PYTHON


# --- nothing usable -------------------------------------------------------------------------


def test_nothing_anywhere_is_a_usage_error(tmp_path: Path) -> None:
    proc = _run(tmp_path, _env(tmp_path, cache=None, path_dirs=[]))
    assert proc.returncode == 2
    assert proc.stdout == ""
    assert proc.stderr == NO_PYTHON


# --- the script itself ----------------------------------------------------------------------


def test_the_script_parses_and_avoids_the_forbidden_tools() -> None:
    syntax = subprocess.run(  # noqa: S603 - argv list, no shell
        [BASH, "-n", str(SCRIPT)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert syntax.returncode == 0, syntax.stderr
    code = "\n".join(
        line.split("#", 1)[0] for line in SCRIPT.read_text(encoding="utf-8").splitlines()
    )
    for forbidden in ("eval", "curl", "pip ", "wget", "GITHUB_ENV", "GITHUB_PATH", "GITHUB_OUTPUT"):
        assert forbidden not in code, f"the picker must not use {forbidden!r}"
