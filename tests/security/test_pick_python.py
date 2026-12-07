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
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "entry" / "pick-python.sh"

BASH = shutil.which("bash")
"""The shell that runs the picker — Git Bash on Windows, bash elsewhere.

The Action runs this script under ``shell: bash``, so Windows is a real execution path
(``python3.exe`` candidates, the ``/c/``-style path form, ``[[ =~ ]]`` in Git Bash).
Only a machine without bash at all is skipped.
"""

pytestmark = pytest.mark.skipif(BASH is None, reason="no bash on PATH; the picker is a bash script")

NO_PYTHON = (
    "conventiondrift: error: Python 3.11 or newer is required; "
    "none was found in the runner tool cache or on PATH\n"
)


def _stub(path: Path, version: str) -> Path:
    """An executable that reports *version*, as the real interpreter would under ``-I``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # ``/bin/sh`` (absolute) is resolved by POSIX and by Git Bash on Windows, and it
    # needs nothing on PATH: ``#!/usr/bin/env bash`` would need bash itself on the PATH
    # these cases replace on purpose.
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


def _env(
    tmp_path: Path,
    *,
    cache: Path | None,
    path_dirs: list[Path],
    workspace: Path | None = None,
) -> dict[str, str]:
    """An explicit environment: no inherited PATH, no inherited tool cache."""
    empty = tmp_path / "empty-bin"
    empty.mkdir(exist_ok=True)
    dirs = [*path_dirs, empty]
    env = {
        "PATH": os.pathsep.join(directory.as_posix() for directory in dirs),
        # as_posix(): Git Bash reads a Windows path with forward slashes as-is.
        "RUNNER_TOOL_CACHE": cache.as_posix() if cache is not None else "",
        "HOME": str(tmp_path / "home"),
        "GITHUB_ENV": str(tmp_path / "github_env"),
        "GITHUB_PATH": str(tmp_path / "github_path"),
        "GITHUB_OUTPUT": str(tmp_path / "github_output"),
    }
    if workspace is not None:
        env["GITHUB_WORKSPACE"] = workspace.as_posix()
    return env


def _run(
    tmp_path: Path, env: dict[str, str], *, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the picker; assert afterwards that it wrote none of the runner files."""
    proc = subprocess.run(  # noqa: S603 - argv list, no shell
        [BASH, str(SCRIPT)],
        cwd=tmp_path if cwd is None else cwd,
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


def _is_absolute_in_any_form(value: str) -> bool:
    """Absolute as the shell printed it: POSIX ``/…``, Windows ``C:/…`` or MSYS ``/c/…``."""
    if value.startswith("/"):
        return True
    if os.path.isabs(value):
        return True
    return len(value) > 2 and value[1] == ":" and value[2] in "/\\"


def _selected(tmp_path: Path, *, cache: Path | None, path_dirs: list[Path] | None = None) -> str:
    proc = _run(tmp_path, _env(tmp_path, cache=cache, path_dirs=path_dirs or []))
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stderr == ""
    lines = proc.stdout.splitlines()
    assert len(lines) == 1, proc.stdout
    assert _is_absolute_in_any_form(lines[0]), lines[0]
    return lines[0]


# --- the tool cache -------------------------------------------------------------------------


def test_a_cached_interpreter_is_printed(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    _version_dir(cache, "3.12.4", "3.12")
    chosen = _selected(tmp_path, cache=cache)
    assert "3.12.4" in chosen, chosen
    assert chosen.endswith("python3") or chosen.endswith("python"), chosen


def test_the_highest_cached_version_wins(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    _version_dir(cache, "3.11.9", "3.11")
    _version_dir(cache, "3.13.1", "3.13")
    chosen = _selected(tmp_path, cache=cache)
    assert "3.13.1" in chosen, chosen
    assert "3.11.9" not in chosen, chosen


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
    try:
        (cache / "Python" / "3.13.1").symlink_to(outside.parent.parent, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:  # pragma: no cover - Windows without symlinks
        pytest.skip(f"symlinks unavailable here: {exc}")
    _version_dir(cache, "3.11.9", "3.11")
    chosen = _selected(tmp_path, cache=cache)
    assert "3.11.9" in chosen, chosen
    assert "3.13.1" not in chosen, chosen


def test_a_candidate_reporting_older_python_is_skipped(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    _version_dir(cache, "3.13.1", "3.10")  # named high, reports 3.10
    _version_dir(cache, "3.12.4", "3.12")
    chosen = _selected(tmp_path, cache=cache)
    assert "3.12.4" in chosen, chosen
    assert "3.13.1" not in chosen, chosen


def test_a_candidate_without_an_interpreter_is_skipped(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    (cache / "Python" / "3.13.1" / "bin").mkdir(parents=True)  # no interpreter file
    _version_dir(cache, "3.11.9", "3.11")
    chosen = _selected(tmp_path, cache=cache)
    assert "3.11.9" in chosen, chosen
    assert "3.13.1" not in chosen, chosen


# --- the PATH fallback ----------------------------------------------------------------------


def test_a_path_interpreter_is_resolved_to_one_absolute_file(tmp_path: Path) -> None:
    cache = tmp_path / "empty-cache"  # exists but has no Python directory
    cache.mkdir()
    bindir = tmp_path / "path-bin"
    _stub(bindir / "python3", "3.11")
    chosen = _selected(tmp_path, cache=cache, path_dirs=[bindir])
    assert chosen.endswith("python3") or chosen.endswith("python3.exe"), chosen
    assert "path-bin" in chosen, chosen
    # One resolved path, never a PATH list: no separator legs beyond the drive colon.
    assert os.pathsep not in chosen.replace(":", "", 1)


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


def test_a_relative_path_hit_is_never_chosen(tmp_path: Path) -> None:
    """``PATH="."`` makes ``command -v python3`` answer ``./python3``: a file in the repo."""
    work = tmp_path / "repo"
    work.mkdir()
    marker = tmp_path / "repo-stub-ran"
    stub = work / "python3"
    stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "3.12"\ntouch {str(marker)!r}\n', encoding="utf-8")
    stub.chmod(0o755)
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    env = {
        "PATH": os.pathsep.join([".", empty.as_posix()]),
        "RUNNER_TOOL_CACHE": "",
        "HOME": str(tmp_path / "home"),
        "GITHUB_ENV": str(tmp_path / "github_env"),
        "GITHUB_PATH": str(tmp_path / "github_path"),
        "GITHUB_OUTPUT": str(tmp_path / "github_output"),
    }
    proc = _run(tmp_path, env, cwd=work)
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stdout == ""
    assert proc.stderr == NO_PYTHON
    assert not marker.exists(), "the repository-local stub was executed"


# --- platform traps the plain stubs cannot see ---------------------------------------------


def _stub_with(path: Path, body: str) -> Path:
    """A stub whose shell body is given verbatim, for newline and marker cases."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.mark.parametrize("trailer", ["\\r\\n", "\\r"])
def test_a_windows_line_ending_still_parses(tmp_path: Path, trailer: str) -> None:
    """A real Windows interpreter writes CRLF; the CR must not reject it."""
    cache = _cache(tmp_path)
    _stub_with(cache / "Python" / "3.12.4" / "bin" / "python3", f'printf "3.12{trailer}"\n')
    chosen = _selected(tmp_path, cache=cache)
    assert "3.12.4" in chosen, chosen


def test_the_windows_x64_cache_layout_is_probed(tmp_path: Path) -> None:
    """actions/setup-python puts Windows builds under <version>/x64/."""
    cache = _cache(tmp_path)
    _stub_with(cache / "Python" / "3.12.4" / "x64" / "python.exe", 'printf "3.12"\n')
    chosen = _selected(tmp_path, cache=cache)
    assert "3.12.4" in chosen, chosen
    assert chosen.endswith("python.exe"), chosen


def test_an_interpreter_inside_the_workspace_is_never_chosen(tmp_path: Path) -> None:
    """The checkout under analysis is untrusted, even as an interpreter."""
    repo = tmp_path / "repo"
    repo.mkdir()
    marker = tmp_path / "repo-python-ran"
    _stub_with(repo / "python3", f'printf "3.12"\n' + f"touch {str(marker)!r}\n")
    env = _env(tmp_path, cache=None, path_dirs=[repo], workspace=repo)
    proc = _run(tmp_path, env, cwd=repo)
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stdout == ""
    assert proc.stderr == NO_PYTHON
    assert not marker.exists(), "the repository's own interpreter executed"


def test_a_repository_readlink_is_never_used(tmp_path: Path) -> None:
    """``readlink`` must come from the system PATH, never from the repository."""
    repo = tmp_path / "repo"
    repo.mkdir()
    marker = tmp_path / "repo-readlink-ran"
    _stub_with(repo / "readlink", f"touch {str(marker)!r}\n")
    bindir = tmp_path / "bin"
    _stub_with(bindir / "python3", 'printf "3.11"\n')
    env = _env(tmp_path, cache=None, path_dirs=[])
    env["PATH"] = os.pathsep.join([".", bindir.as_posix()])
    proc = _run(tmp_path, env, cwd=repo)
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert "bin" in proc.stdout, proc.stdout
    assert not marker.exists(), "the repository's readlink executed"


def test_the_arm64_cache_layout_is_probed(tmp_path: Path) -> None:
    """ARM64 runners hold ``<version>/arm64/`` in the tool cache, not ``x64``."""
    cache = _cache(tmp_path)
    _stub_with(cache / "Python" / "3.13.2" / "arm64" / "bin" / "python3", 'printf "3.12"\n')
    chosen = _selected(tmp_path, cache=cache)
    assert "3.13.2" in chosen, chosen
    assert "arm64" in chosen, chosen


def test_an_arm64_candidate_reporting_older_python_is_skipped(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    _stub_with(cache / "Python" / "3.13.2" / "arm64" / "bin" / "python3", 'printf "3.10"\n')
    _stub_with(cache / "Python" / "3.11.9" / "x64" / "bin" / "python3", 'printf "3.11"\n')
    chosen = _selected(tmp_path, cache=cache)
    assert "3.11.9" in chosen, chosen
    assert "3.13.2" not in chosen, chosen


# --- the workspace check must not depend on the variable's shape ---------------------------


def _repo_with_interpreter(tmp_path: Path, version: str = "3.12") -> tuple[Path, Path]:
    """A checkout holding an executable ``python3`` that records being run."""
    repo = tmp_path / "repo"
    repo.mkdir()
    marker = tmp_path / "repo-python-ran"
    _stub_with(repo / "python3", f'printf "{version}"\n' + f"touch {str(marker)!r}\n")
    return repo, marker


@pytest.mark.parametrize("shape", ["trailing-slash"])
def test_a_trailing_slash_workspace_does_not_disable_the_rejection(
    tmp_path: Path, shape: str
) -> None:
    repo, marker = _repo_with_interpreter(tmp_path)
    env = _env(tmp_path, cache=None, path_dirs=[], workspace=repo)
    env["GITHUB_WORKSPACE"] = repo.as_posix() + "/"
    proc = _run(tmp_path, env, cwd=repo)
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stdout == ""
    assert proc.stderr == NO_PYTHON
    assert not marker.exists(), "the repository's interpreter executed"


def test_a_root_workspace_uses_only_the_tool_cache(tmp_path: Path) -> None:
    """``/`` means every PATH entry is repository-controlled: only the cache may answer."""
    repo, marker = _repo_with_interpreter(tmp_path)
    cache = _cache(tmp_path)
    _version_dir(cache, "3.11.9", "3.11")
    env = _env(tmp_path, cache=cache, path_dirs=[])
    env["PATH"] = os.pathsep.join([repo.as_posix()])
    env["GITHUB_WORKSPACE"] = "/"
    proc = _run(tmp_path, env, cwd=repo)
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert "3.11.9" in proc.stdout, proc.stdout
    assert str(repo) not in proc.stdout, proc.stdout
    assert not marker.exists(), "the repository's interpreter executed"


def test_a_root_workspace_without_a_cache_candidate_fails(tmp_path: Path) -> None:
    """``/`` and an empty cache: nothing is trustworthy, so the failure line it is."""
    repo, marker = _repo_with_interpreter(tmp_path)
    env = _env(tmp_path, cache=None, path_dirs=[])
    env["PATH"] = os.pathsep.join([repo.as_posix()])
    env["GITHUB_WORKSPACE"] = "/"
    proc = _run(tmp_path, env, cwd=repo)
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stdout == ""
    assert proc.stderr == NO_PYTHON
    assert not marker.exists(), "the repository's interpreter executed"


@pytest.mark.parametrize("workspace", ["", None])
def test_an_empty_or_unset_workspace_still_selects_normally(
    tmp_path: Path, workspace: str | None
) -> None:
    repo, _marker = _repo_with_interpreter(tmp_path)
    bindir = tmp_path / "bin"
    _stub_with(bindir / "python3", 'printf "3.11"\n')
    env = _env(tmp_path, cache=None, path_dirs=[bindir])
    if workspace is None:
        env.pop("GITHUB_WORKSPACE", None)
    else:
        env["GITHUB_WORKSPACE"] = workspace
    chosen = _selected(tmp_path, cache=None, path_dirs=[bindir])
    env_chosen = _run(tmp_path, env)
    assert env_chosen.returncode == 0, (env_chosen.returncode, env_chosen.stderr)
    assert "bin" in env_chosen.stdout, env_chosen.stdout
    assert chosen  # the plain case still selects


# --- the workspace question is asked of a canonical path, not of the text ------------------

_ROOT_SHAPES = ["//", "/.", "//.", "/./", "//.//"]


@pytest.mark.parametrize("shape", _ROOT_SHAPES)
def test_every_root_spelling_means_no_trustworthy_path_candidate(
    tmp_path: Path, shape: str
) -> None:
    """``//``, ``/.`` and friends are the filesystem root written differently."""
    repo, marker = _repo_with_interpreter(tmp_path)
    env = _env(tmp_path, cache=None, path_dirs=[])
    env["PATH"] = os.pathsep.join([repo.as_posix()])
    env["GITHUB_WORKSPACE"] = shape
    proc = _run(tmp_path, env, cwd=repo)
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stdout == ""
    assert proc.stderr == NO_PYTHON
    assert not marker.exists(), f"the repository's interpreter executed for {shape!r}"


@pytest.mark.parametrize("shape", _ROOT_SHAPES)
def test_every_root_spelling_uses_a_tool_cache_candidate(tmp_path: Path, shape: str) -> None:
    repo, marker = _repo_with_interpreter(tmp_path)
    cache = _cache(tmp_path)
    _version_dir(cache, "3.12.4", "3.12")
    env = _env(tmp_path, cache=cache, path_dirs=[])
    env["PATH"] = os.pathsep.join([repo.as_posix()])
    env["GITHUB_WORKSPACE"] = shape
    proc = _run(tmp_path, env, cwd=repo)
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert "3.12.4" in proc.stdout, proc.stdout
    assert str(repo) not in proc.stdout, proc.stdout
    assert not marker.exists(), f"the repository's interpreter executed for {shape!r}"


# --- canonical on both sides: a symlinked prefix must not defeat the comparison -------------


def _symlinked_workspace(tmp_path: Path) -> tuple[Path, Path, Path]:
    """``real/ws`` reachable as ``link/ws``: the workspace path traverses a symlink."""
    real = tmp_path / "real"
    repo = real / "ws"
    repo.mkdir(parents=True)
    link = tmp_path / "link"
    try:
        link.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:  # pragma: no cover - Windows without symlinks
        pytest.skip(f"symlinks unavailable here: {exc}")
    marker = tmp_path / "repo-python-ran"
    _stub_with(repo / "python3", 'printf "3.12"\n' + f"touch {str(marker)!r}\n")
    return link / "ws", repo, marker


@pytest.mark.parametrize("trailing", ["", "/"])
def test_a_symlinked_prefix_workspace_still_rejects_a_repo_interpreter(
    tmp_path: Path, trailing: str
) -> None:
    via_link, _real, marker = _symlinked_workspace(tmp_path)
    env = _env(tmp_path, cache=None, path_dirs=[])
    env["PATH"] = os.pathsep.join([via_link.as_posix()])
    env["GITHUB_WORKSPACE"] = via_link.as_posix() + trailing
    proc = _run(tmp_path, env, cwd=via_link)
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stdout == ""
    assert proc.stderr == NO_PYTHON
    assert not marker.exists(), "the repository's interpreter executed"


def test_a_symlinked_prefix_workspace_uses_the_cache(tmp_path: Path) -> None:
    via_link, _real, marker = _symlinked_workspace(tmp_path)
    cache = _cache(tmp_path)
    _version_dir(cache, "3.12.4", "3.12")
    env = _env(tmp_path, cache=cache, path_dirs=[])
    env["PATH"] = os.pathsep.join([via_link.as_posix()])
    env["GITHUB_WORKSPACE"] = via_link.as_posix()
    proc = _run(tmp_path, env, cwd=via_link)
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert "3.12.4" in proc.stdout, proc.stdout
    assert not marker.exists(), "the repository's interpreter executed"


def test_a_symlinked_interpreter_outside_the_workspace_is_accepted(tmp_path: Path) -> None:
    """A legitimate symlinked interpreter (e.g. a venv link) must still be usable."""
    workspace = tmp_path / "repo"
    workspace.mkdir()
    real_bin = tmp_path / "real-media"
    _stub_with(real_bin / "python3.11", 'printf "3.11"\n')
    alias_dir = tmp_path / "aliases"
    alias_dir.mkdir()
    try:
        (alias_dir / "python3").symlink_to(real_bin / "python3.11")
    except (OSError, NotImplementedError) as exc:  # pragma: no cover - Windows without symlinks
        pytest.skip(f"symlinks unavailable here: {exc}")
    env = _env(tmp_path, cache=None, path_dirs=[alias_dir], workspace=workspace)
    proc = _run(tmp_path, env, cwd=workspace)
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert "real-media" in proc.stdout, proc.stdout


# --- a version directory is only as good as its best working interpreter -------------------


def test_a_broken_python3_does_not_cost_a_working_python(tmp_path: Path) -> None:
    """``bin/python3`` exits non-zero; ``bin/python`` beside it still answers 3.11."""
    cache = _cache(tmp_path)
    broken = cache / "Python" / "3.12.4" / "bin" / "python3"
    broken.parent.mkdir(parents=True)
    broken.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    broken.chmod(0o755)
    _stub_with(cache / "Python" / "3.12.4" / "bin" / "python", 'printf "3.11"\n')
    chosen = _selected(tmp_path, cache=cache)
    assert "3.12.4" in chosen, chosen
    assert chosen.endswith("bin/python"), chosen


def test_a_too_old_python3_falls_through_to_python(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    _stub_with(cache / "Python" / "3.12.4" / "bin" / "python3", 'printf "3.10"\n')
    _stub_with(cache / "Python" / "3.12.4" / "bin" / "python", 'printf "3.12"\n')
    chosen = _selected(tmp_path, cache=cache)
    assert "3.12.4" in chosen, chosen
    assert chosen.endswith("bin/python"), chosen


def test_a_fully_broken_version_falls_through_to_the_next(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    _stub_with(cache / "Python" / "3.12.4" / "bin" / "python3", 'printf "3.10"\n')
    _stub_with(cache / "Python" / "3.12.4" / "bin" / "python", "#!/bin/sh\nexit 1\n")
    working = _version_dir(cache, "3.11.9", "3.11")
    chosen = _selected(tmp_path, cache=cache)
    assert "3.11.9" in chosen, chosen
    assert "3.12.4" not in chosen, chosen
    assert chosen.endswith("bin/python3"), (chosen, working)


def test_the_documented_binary_order_is_unchanged(tmp_path: Path) -> None:
    """Both names work: ``bin/python3`` still wins over ``bin/python``."""
    cache = _cache(tmp_path)
    _stub_with(cache / "Python" / "3.12.4" / "bin" / "python3", 'printf "3.12"\n')
    _stub_with(cache / "Python" / "3.12.4" / "bin" / "python", 'printf "3.11"\n')
    chosen = _selected(tmp_path, cache=cache)
    assert chosen.endswith("bin/python3"), chosen
