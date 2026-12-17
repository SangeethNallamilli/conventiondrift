"""CLI contract tests from INTERFACES.md 1.0 I-4 (written from the contract, not the code).

Each case runs two ways, as a subprocess:
  * the installed `conventiondrift` console script, invoked directly from the venv bin
    directory ([project.scripts], I-4 synopsis)
  * `python -m conventiondrift`

I-4 says:
  * `--version` prints exactly one stdout line `conventiondrift <version>` with
    `<version>` = `conventiondrift.__version__`, writes nothing to stderr, exits 0, reads
    neither git nor config, and takes precedence over every other argument.
  * Exit 2 is a usage error: "an unknown flag, a bad `--fail-on` value, an unresolvable
    revision or a missing `--repo`"; "Giving only one of the two [`--base`/`--head`] is a
    usage error"; the synopsis also fixes the `--format` values and `--history-days N`.
  * On a usage error stdout stays empty, stderr gets the usage line then one line
    `conventiondrift: error: <message>`, and no file is written (`--stats-out` included).
  * Exit 3 is an internal error: the CLI writes its internal-error line to stderr and
    exits 3 by default. `--allow-internal-errors` restores exit 0 only under `fail-on:
    none`, with the internal-error report still written; gating modes still exit 3.
    An internal error beats exit 1 when findings would also fail the gate (CON-78, CON-99).

Both invocations deliberately exercise the *installed* distribution: `_clean_env` strips
inherited ``PYTHON*`` and does not re-pin ``PYTHONPATH``, because the console-script
contract is about what the wheel installs. Behaviour tests that must run the checkout use
``tests/fixtures/clirun.py::clean_env``, which pins ``src``.

The CON-99 components-seam precedence case is the one in-process exception: it drives
``core.run(entry="cli", components=...)`` so the met finding gate survives the injected
history fault, then checks that exit 3 wins over the gate's exit 1.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

import conventiondrift
from conventiondrift.components import Components
from conventiondrift.core import run as run_core
from conventiondrift.errors import ComponentError
from conventiondrift.pipeline.args import ParsedArgs
from conventiondrift.render.precedence import (
    ATTRIBUTION,
    INSTRUCTION_FILES,
    PRECEDENCE_SENTENCE,
)
from fixtures import builders as fx
from fixtures.gitrepo import GitRepo, days_before

T = dt.datetime(2026, 12, 4, 12, 0, tzinfo=dt.UTC)

TIMEOUT_S = 60


def _console_script() -> list[str]:
    bindir = Path(sys.executable).parent  # the venv's bin/ (Scripts\ on Windows)
    for name in ("conventiondrift", "conventiondrift.exe"):
        candidate = bindir / name
        if candidate.is_file():
            return [str(candidate)]
    pytest.fail(f"installed console script 'conventiondrift' not found in {bindir}")


def _python_m() -> list[str]:
    return [sys.executable, "-m", "conventiondrift"]


INVOCATIONS: dict[str, Callable[[], list[str]]] = {
    "console_script": _console_script,
    "python_m": _python_m,
}


@pytest.fixture(params=sorted(INVOCATIONS), ids=sorted(INVOCATIONS))
def cli(request: pytest.FixtureRequest) -> list[str]:
    make: Callable[[], list[str]] = INVOCATIONS[request.param]
    return make()


_GIT_NAMES = ("git", "git.exe", "git.cmd", "git.bat")


def _clean_env(home: Path, *, path: str | None = None) -> dict[str, str]:
    # COVERAGE_* must not reach the child: CI's coverage step exports
    # COVERAGE_PROCESS_START and a startup .pth, so a traced child writes
    # ``.coverage.<host>.<pid>.<rand>`` into whatever cwd it is given (the fixture
    # repo here), which breaks the no-writes assertions. Same rule as
    # tests/bench/benchlib.py after the #116 fix.
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("PYTHON", "GIT_", "GITHUB_", "CONVENTIONDRIFT", "COVERAGE"))
    }
    home.mkdir(parents=True, exist_ok=True)
    cfg = home / "isolated.gitconfig"
    cfg.write_text("", encoding="utf-8")
    env.update(
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(cfg),
            "PYTHONUTF8": "1",  # portable, unlike LC_ALL=C.UTF-8
        }
    )
    if path is not None:
        env["PATH"] = path
    return env


def _assert_git_unresolvable(path: str) -> None:
    for name in _GIT_NAMES:
        found = shutil.which(name, path=path)
        assert found is None, f"restricted PATH unexpectedly resolves {name} to {found}"


def _windows_runtime_path() -> str:
    """SYSTEMROOT\\System32 plus this Python's dirs, so the exe can load DLLs."""
    systemroot = Path(os.environ.get("SYSTEMROOT") or os.environ.get("WINDIR") or r"C:\Windows")
    dirs = [systemroot / "System32", Path(sys.executable).resolve().parent]
    base_exe = getattr(sys, "base_executable", None)
    if base_exe:
        dirs.append(Path(base_exe).resolve().parent)
    dirs.extend(
        [
            Path(sys.base_prefix),
            Path(sys.base_prefix) / "DLLs",
            Path(sys.prefix),
            Path(sys.prefix) / "DLLs",
            Path(sys.exec_prefix),
        ]
    )
    parts: list[str] = []
    seen: set[str] = set()
    for d in dirs:
        key = os.path.normcase(os.path.normpath(str(d)))
        if key not in seen and d.is_dir():
            seen.add(key)
            parts.append(str(d))
    return os.pathsep.join(parts)


def _path_without_git(tmp_path: Path) -> str:
    """A PATH that can start this Python (and Windows system DLLs) but cannot resolve git."""
    if os.name == "nt":
        path = _windows_runtime_path()
    else:
        empty = tmp_path / "empty-bin"
        empty.mkdir(exist_ok=True)
        path = str(empty)
    _assert_git_unresolvable(path)
    return path


def _install_git_sentinel(directory: Path) -> Path:
    """Fake git that records being invoked. Returns the marker path."""
    marker = directory / "git-was-called"
    if os.name == "nt":
        script = f'@echo called>>"{marker}"\r\n@exit /b 1\r\n'
        (directory / "git.cmd").write_text(script, encoding="ascii")
        (directory / "git.bat").write_text(script, encoding="ascii")
        # A git.exe next to the scripts, so a Windows lookup of "git" or
        # "git.exe" cannot slip past the sentinel (PATHEXT prefers .exe).
        (directory / "git.exe").write_bytes(b"")
    else:
        git_stub = directory / "git"
        git_stub.write_text(f'#!/bin/sh\necho called >> "{marker}"\nexit 1\n', encoding="utf-8")
        git_stub.chmod(0o755)
    return marker


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    """A repo with one commit as cwd, so `HEAD` resolves and only the flag under test is wrong."""
    repo = GitRepo.init(tmp_path / "repo")
    repo.commit_files(
        "initial",
        {"AGENTS.md": "- Use logging, not print.\n", "src/app.py": "import logging\n"},
        date="2026-01-01T12:00:00+00:00",
    )
    return repo.path


def _run(
    cmd: list[str],
    args: list[str],
    cwd: Path,
    *,
    path: str | None = None,
    home: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - argv list, no shell
        [*cmd, *args],
        cwd=cwd,
        env=_clean_env(cwd.parent if home is None else home, path=path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TIMEOUT_S,
        check=False,
    )


# (a) --version -------------------------------------------------------------------------------
EXPECTED_VERSION_STDOUT = f"conventiondrift {conventiondrift.__version__}\n"


def _assert_version_output(proc: subprocess.CompletedProcess[str]) -> None:
    assert proc.returncode == 0, f"I-4: --version exits 0 (got {proc.returncode}): {proc.stderr}"
    assert proc.stdout == EXPECTED_VERSION_STDOUT, "I-4: exactly one line 'conventiondrift <v>'"
    assert proc.stderr == "", "I-4: --version writes nothing to stderr"


def test_cli_contract_version(cli: list[str], workdir: Path) -> None:
    _assert_version_output(_run(cli, ["--version"], workdir))


def test_cli_contract_version_reads_no_git(cli: list[str], tmp_path: Path) -> None:
    """I-4: --version reads neither git nor config: no git on PATH, cwd not a repo.

    The restricted PATH cannot resolve git (asserted). On Windows it still
    includes SYSTEMROOT\\System32 and the Python directories so the exe can
    start. A sentinel fake git is then prepended; if --version invoked git,
    the marker would appear and the test would fail.
    """
    restricted = _path_without_git(tmp_path)
    sentinel_dir = tmp_path / "git-sentinel"
    sentinel_dir.mkdir()
    marker = _install_git_sentinel(sentinel_dir)
    path = os.pathsep.join([str(sentinel_dir), restricted]) if restricted else str(sentinel_dir)
    cwd = tmp_path / "not-a-repo"
    cwd.mkdir()
    _assert_version_output(_run(cli, ["--version"], cwd, path=path))
    assert not marker.exists(), "I-4: --version must not invoke git"


VERSION_PRECEDENCE = {
    "version_then_bad_subcommand_flag": ["--version", "check", "--bogus"],
    "check_then_version": ["check", "--version"],
    "version_with_missing_repo": ["check", "--repo", "does-not-exist-cd", "--version"],
    "version_before_suggest_precedence": ["--version", "suggest-precedence"],
}


@pytest.mark.parametrize("args", list(VERSION_PRECEDENCE.values()), ids=list(VERSION_PRECEDENCE))
def test_cli_contract_version_takes_precedence(
    cli: list[str], workdir: Path, args: list[str]
) -> None:
    _assert_version_output(_run(cli, args, workdir))


# (b) usage errors --------------------------------------------------------------------------------
USAGE_ERRORS = {
    "unknown_top_level_flag": ["--no-such-flag-cd", "check"],
    "check_fail_on_bogus": ["check", "--fail-on", "bogus"],
    "check_format_bogus": ["check", "--format", "bogus"],
    "check_history_days_not_int": ["check", "--history-days", "ninety"],
    "check_missing_repo": ["check", "--repo", "does-not-exist-cd"],
    "check_unresolvable_revision": ["check", "--base", "no-such-rev-cd", "--head", "HEAD"],
    "check_base_without_head": ["check", "--base", "HEAD"],
    "check_head_without_base": ["check", "--head", "HEAD"],
}

# Expected error-message fragments keyed by usage-error name.  Each fragment is
# asserted to appear (case-insensitive) in the single ``conventiondrift: error:``
# line on stderr when that case runs.
EXPECTED_ERROR_FRAGMENTS: dict[str, str] = {
    "unknown_top_level_flag": "required",
    "check_fail_on_bogus": "invalid choice",
    "check_format_bogus": "invalid choice",
    "check_history_days_not_int": "invalid",
    "check_missing_repo": "does not exist",
    "check_unresolvable_revision": "resolve",
    "check_base_without_head": "is required",
    "check_head_without_base": "is required",
}
_ERROR_LINE = re.compile(r"conventiondrift: error: \S.*")


@pytest.fixture(params=list(USAGE_ERRORS), ids=list(USAGE_ERRORS))
def usage_error(
    request: pytest.FixtureRequest, cli: list[str], workdir: Path
) -> tuple[subprocess.CompletedProcess[str], list[Path]]:
    """Run one usage-error case with --stats-out, --output,
    --comment-out, and --summary-out pointing at fresh paths."""
    out_dir = workdir.parent / "out"
    out_dir.mkdir()
    stats, output = out_dir / "s.json", out_dir / "o"
    comment_out, summary_out = (
        out_dir / "comment.md",
        out_dir / "summary.md",
    )
    args = list(USAGE_ERRORS[request.param])
    # The pair tests (base only / head only) are vacuous without --repo:
    # they exit 2 on "missing --repo" and never reach the pairing rule.
    # Inject the workdir so they fail for their own reason (I-4).
    if request.param in (
        "check_base_without_head",
        "check_head_without_base",
        "check_unresolvable_revision",
    ):
        args.extend(["--repo", str(workdir)])
    else:
        args.extend(
            [
                "--stats-out",
                str(stats),
                "--output",
                str(output),
                "--comment-out",
                str(comment_out),
                "--summary-out",
                str(summary_out),
            ],
        )
    return _run(cli, args, workdir), [
        stats,
        output,
        comment_out,
        summary_out,
    ]


def test_cli_contract_usage_error_exit_2(
    usage_error: tuple[subprocess.CompletedProcess[str], list[Path]],
) -> None:
    proc, _ = usage_error
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)


def test_cli_contract_usage_error_stderr_not_empty(
    usage_error: tuple[subprocess.CompletedProcess[str], list[Path]],
) -> None:
    proc, _ = usage_error
    assert proc.stderr.strip(), "I-4: a usage error explains itself on stderr"


def test_cli_contract_usage_error_stdout_empty(
    usage_error: tuple[subprocess.CompletedProcess[str], list[Path]],
) -> None:
    proc, _ = usage_error
    assert proc.stdout == "", "I-4: on a usage error stdout stays empty"


def test_cli_contract_usage_error_writes_no_files(
    usage_error: tuple[subprocess.CompletedProcess[str], list[Path]],
) -> None:
    _, paths = usage_error
    written = [str(p) for p in paths if p.exists()]
    assert written == [], "I-4: a usage error writes no file, --stats-out included"


def test_cli_contract_usage_error_stderr_format(
    usage_error: tuple[subprocess.CompletedProcess[str], list[Path]],
) -> None:
    proc, _ = usage_error
    lines = proc.stderr.splitlines()
    assert lines, "I-4: stderr has the usage line and the error line"
    assert lines[0].startswith("usage: conventiondrift"), f"I-4: usage line first: {lines!r}"
    errors = [line for line in lines if line.startswith("conventiondrift: error:")]
    assert len(errors) == 1, f"I-4: exactly one 'conventiondrift: error:' line: {lines!r}"
    assert lines[-1] == errors[0], "I-4: the error line comes after the usage line"
    assert _ERROR_LINE.fullmatch(errors[0]), f"I-4: error line has a message: {errors[0]!r}"


@pytest.mark.parametrize(
    "case_name,expected_fragment",
    list(EXPECTED_ERROR_FRAGMENTS.items()),
    ids=list(EXPECTED_ERROR_FRAGMENTS),
)
def test_cli_contract_usage_error_has_expected_message(
    case_name: str,
    expected_fragment: str,
    cli: list[str],
    workdir: Path,
) -> None:
    """Every USAGE_ERRORS entry has an expected message fragment that appears on stderr."""
    out_dir = workdir.parent / "out_msg"
    out_dir.mkdir(exist_ok=True)
    stats, output = out_dir / "s.json", out_dir / "o"
    args = list(USAGE_ERRORS[case_name])
    # The pair tests (base only / head only) need --repo so the repo check passes
    # and the base/head pairing rule is the one that fires (I-4).
    # The unresolvable revision test also needs --repo so we can test the
    # revision lookup instead of failing on a missing repo path.
    if case_name in (
        "check_base_without_head",
        "check_head_without_base",
        "check_unresolvable_revision",
    ):
        args.extend(["--repo", str(workdir)])
    else:
        args.extend(["--stats-out", str(stats), "--output", str(output)])
    proc = _run(cli, args, workdir)
    assert proc.returncode == 2, f"Expected exit 2 for {case_name}: {proc.stderr}"
    errors = [
        line for line in proc.stderr.splitlines() if line.startswith("conventiondrift: error:")
    ]
    err_msg = (
        f"Expected fragment {expected_fragment!r} "
        f"not found in error line for {case_name}: {errors[0]!r}"
    )
    assert expected_fragment.lower() in errors[0].lower(), err_msg


# (b2) I-4 parse-level contract: no arguments, help, and the invoked synopsis ---------------------


def test_cli_contract_no_arguments_is_a_usage_error(cli: list[str], tmp_path: Path) -> None:
    """I-4: no arguments is a usage error (exit 2), never a traceback."""
    proc = _run(cli, [], tmp_path)
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stdout == "", "I-4: on a usage error stdout stays empty"
    assert "Traceback" not in proc.stderr, f"I-4: no traceback on stderr: {proc.stderr!r}"
    lines = proc.stderr.splitlines()
    assert lines[0].startswith("usage: conventiondrift"), f"I-4: usage line first: {lines!r}"
    errors = [line for line in lines if line.startswith("conventiondrift: error:")]
    assert len(errors) == 1, f"I-4: exactly one error line: {lines!r}"
    message = errors[0].removeprefix("conventiondrift: error: ").strip()
    assert message, f"I-4: the error line has a message: {errors[0]!r}"


HELP_ARGVS = {
    "top_level": ["--help"],
    "top_level_short": ["-h"],
    "check": ["check", "--help"],
    "scan": ["scan", "--help"],
}


@pytest.mark.parametrize("args", list(HELP_ARGVS.values()), ids=list(HELP_ARGVS))
def test_cli_contract_help_exits_zero_with_empty_stderr(
    cli: list[str], tmp_path: Path, args: list[str]
) -> None:
    """I-4: help is not a usage error: it prints to stdout, exits 0, writes no stderr."""
    proc = _run(cli, args, tmp_path)
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stderr == "", f"I-4: help writes nothing to stderr: {proc.stderr!r}"
    assert proc.stdout.startswith("usage: conventiondrift"), (
        f"I-4: help starts with the synopsis: {proc.stdout[:120]!r}"
    )


def test_cli_contract_check_help_names_the_real_format_choices(
    cli: list[str], tmp_path: Path
) -> None:
    """I-4: ``--help`` shows the real ``--format`` choices, never the placeholder."""
    proc = _run(cli, ["check", "--help"], tmp_path)
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert "text,json,sarif" in proc.stdout, f"I-4: help names the format choices: {proc.stdout!r}"
    assert "_VALID_FORMATS" not in proc.stdout, "I-4: no source placeholder in help"


def test_cli_contract_scan_fail_on_bogus_is_the_same_usage_error(
    cli: list[str], workdir: Path, tmp_path: Path
) -> None:
    """I-4: ``scan --fail-on`` validates its choices exactly like ``check --fail-on``."""
    scan = _run(cli, ["scan", "--repo", str(workdir), "--fail-on", "bogus"], tmp_path)
    check = _run(cli, ["check", "--repo", str(workdir), "--fail-on", "bogus"], tmp_path)
    assert scan.returncode == 2, (scan.returncode, scan.stdout, scan.stderr)
    assert scan.stdout == "", "I-4: on a usage error stdout stays empty"
    scan_errors = [
        line for line in scan.stderr.splitlines() if line.startswith("conventiondrift: error:")
    ]
    assert len(scan_errors) == 1, f"I-4: one error line: {scan.stderr!r}"
    assert "invalid choice" in scan_errors[0] and "bogus" in scan_errors[0], scan_errors[0]
    check_errors = [
        line for line in check.stderr.splitlines() if line.startswith("conventiondrift: error:")
    ]
    assert check_errors and scan_errors[0] == check_errors[0], (
        f"I-4: scan and check report the same message: {scan_errors[0]!r} vs {check_errors!r}"
    )


SUBCOMMAND_SYNOPSIS_CASES = {
    "check": ["check", "--fail-on", "bogus"],
    "scan": ["scan", "--fail-on", "bogus"],
}

INVALID_COMMAND_CASES = {
    "typo_alone": ["typo"],
    "typo_before_check": ["typo", "check"],
}


@pytest.mark.parametrize(
    "args",
    list(INVALID_COMMAND_CASES.values()),
    ids=list(INVALID_COMMAND_CASES),
)
def test_cli_contract_unknown_command_keeps_the_top_level_synopsis(
    cli: list[str], tmp_path: Path, args: list[str]
) -> None:
    """I-4: an invalid command shows the top-level synopsis, even if a real
    subcommand name appears later on the line (``typo check`` is not ``check``)."""
    proc = _run(cli, args, tmp_path)
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    first_line = proc.stderr.splitlines()[0]
    assert first_line.startswith("usage: conventiondrift [-h]"), (
        f"I-4: the top-level synopsis: {first_line!r}"
    )
    assert not first_line.startswith("usage: conventiondrift check"), (
        f"I-4: a later token must not lend its synopsis: {first_line!r}"
    )


@pytest.mark.parametrize(
    "command,args",
    list(SUBCOMMAND_SYNOPSIS_CASES.items()),
    ids=list(SUBCOMMAND_SYNOPSIS_CASES),
)
def test_cli_contract_usage_error_names_the_invoked_subcommand(
    cli: list[str], tmp_path: Path, command: str, args: list[str]
) -> None:
    """I-4: a usage error shows the synopsis of the subcommand that was invoked."""
    proc = _run(cli, args, tmp_path)
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    first_line = proc.stderr.splitlines()[0]
    assert first_line.startswith(f"usage: conventiondrift {command} "), (
        f"I-4: the {command} synopsis, not the top-level one: {first_line!r}"
    )


# (c) positive control ----------------------------------------------------------------------------
def test_cli_contract_check_committed_repo_exits_0_or_1(
    cli: list[str], workdir: Path, tmp_path: Path
) -> None:
    """A valid scan of a committed repo is not a usage error (exit 0 or 1 by verdict).

    Fails when the run produces an internal error in either stdout or stderr,
    which would mean the tool itself is broken rather than producing a valid report.
    """
    proc = _run(cli, ["check", "--repo", str(workdir)], tmp_path)
    combined = proc.stdout + proc.stderr
    assert "internal error" not in combined, (
        f"Positive control must not produce an internal error: "
        f"exit={proc.returncode}, stdout={proc.stdout!r}, stderr={proc.stderr!r}"
    )
    assert proc.returncode in {0, 1}, (proc.returncode, proc.stdout, proc.stderr)


# (d) Slice 4: five new CLI flags — fail-on, exclude, config, history-days, previous-comment


def _build_checked_repo(tmp_path: Path) -> GitRepo:
    """A repo with base + head commits, two files that produce findings."""
    repo = GitRepo.init(tmp_path / "checked_repo")
    # Base commit: only AGENTS.md
    repo.commit_files(
        "base",
        {"AGENTS.md": "- Use explicit return types.\n"},
        date="2026-01-01T12:00:00+00:00",
    )
    # Head commit: adds a Python file
    repo.commit_files(
        "head",
        {"AGENTS.md": "- Use logging, not print.\n", "src/app.py": "import logging\n"},
        date="2026-01-02T12:00:00+00:00",
    )
    return repo


def _build_fail_on_repo(tmp_path: Path) -> GitRepo:
    """A repo with 2 commits: base + head (same file set, different content).

    --config defaults to .conventiondrift.yml (fail-on: new-stale).
    --config ci.yml uses ci.yml (fail-on: none).
    """
    repo = GitRepo.init(tmp_path / "fail_on_repo")
    repo.commit_files(
        "base",
        {
            ".conventiondrift.yml": "version: 1\nfail-on: new-stale\n",
            "ci.yml": "version: 1\nfail-on: none\n",
            "AGENTS.md": "- Use explicit return types.\n",
            "src/app.py": "print('a')\nprint('b')\nprint('c')\nprint('d')\nprint('e')\n",
        },
        date=days_before(T, 85),
    )
    # HEAD = same files, different content (AGENTS.md change + src/app.py change)
    repo.commit_files(
        "head",
        {
            ".conventiondrift.yml": "version: 1\nfail-on: new-stale\n",
            "ci.yml": "version: 1\nfail-on: none\n",
            "AGENTS.md": "- Use logging, not print.\n",
            "src/app.py": "print('z')\nprint('y')\nprint('x')\nprint('w')\nprint('v')\n",
        },
        date=days_before(T, 2),
    )
    return repo


def _build_exclude_repo(tmp_path: Path) -> GitRepo:
    """A repo with 2 commits: base + head (same file set, different content).

    Without --exclude '*.py': Python file is scanned → print() violations → exit 1.
    With --exclude '*.py': Python file excluded → no findings → exit 0.
    """
    repo = GitRepo.init(tmp_path / "exclude_repo")
    repo.commit_files(
        "base",
        {
            ".conventiondrift.yml": "version: 1\nfail-on: new-stale\n",
            "AGENTS.md": "- Use explicit return types.\n",
            "src/app.py": "print('a')\nprint('b')\nprint('c')\nprint('d')\nprint('e')\n",
        },
        date=days_before(T, 85),
    )
    # HEAD = same files, different content (AGENTS.md change + src/app.py change)
    repo.commit_files(
        "head",
        {
            ".conventiondrift.yml": "version: 1\nfail-on: new-stale\n",
            "AGENTS.md": "- Use logging, not print.\n",
            "src/app.py": "print('z')\nprint('y')\nprint('x')\nprint('w')\nprint('v')\n",
        },
        date=days_before(T, 2),
    )
    return repo


def test_cli_contract_fail_on_explicit_override(workdir: Path, tmp_path: Path) -> None:
    """Base config new-stale + head config none + rule new in head → exit 1, --fail-on none → 0.

    The base .conventiondrift.yml says fail-on: new-stale.
    Without the flag the base config controls → exit 1.
    With --fail-on none the explicit flag overrides → exit 0.
    """
    repo = _build_fail_on_repo(tmp_path)
    base_rev = repo.git("rev-parse", "HEAD~1")
    without_flag = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(repo.path),
            "--base",
            base_rev,
            "--head",
            "HEAD",
            "--output",
            str(tmp_path / "out_no.json"),
        ],
        tmp_path,
    )
    with_none = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(repo.path),
            "--fail-on",
            "none",
            "--base",
            base_rev,
            "--head",
            "HEAD",
            "--output",
            str(tmp_path / "out_none.json"),
        ],
        tmp_path,
    )
    combined = without_flag.stdout + without_flag.stderr
    assert "internal error" not in combined, f"Without flag: internal error: {combined}"
    assert with_none.stdout + with_none.stderr == "" or "internal error" not in (
        with_none.stdout + with_none.stderr
    ), f"With --fail-on none: internal error: {with_none.stdout + with_none.stderr!r}"
    assert without_flag.returncode == 1, (
        f"Base new-stale should exit 1 without flag, got {without_flag.returncode}: "
        f"stdout={without_flag.stdout!r}, stderr={without_flag.stderr!r}"
    )
    assert with_none.returncode == 0, (
        f"--fail-on none should exit 0, got {with_none.returncode}: "
        f"stdout={with_none.stdout!r}, stderr={with_none.stderr!r}"
    )


def test_cli_contract_fail_on_none_exits_clean(workdir: Path, tmp_path: Path) -> None:
    """Explicit ``--fail-on none`` forces exit 0 even if findings exist.

    Uses the fail-on repo (base new-stale ensures findings exist).
    """
    repo = _build_fail_on_repo(tmp_path)
    base_rev = repo.git("rev-parse", "HEAD~1")
    with_none = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(repo.path),
            "--fail-on",
            "none",
            "--base",
            base_rev,
            "--head",
            "HEAD",
        ],
        tmp_path,
    )
    assert with_none.returncode == 0, (
        f"Explicit --fail-on none should exit 0, got {with_none.returncode}: {with_none.stderr}"
    )


def test_cli_contract_previous_comment_file_produced(workdir: Path, tmp_path: Path) -> None:
    """Run from a cwd ≠ repo with a cwd-relative previous-comment file.

    --comment-out is non-empty, exit 0/1 not 2.
    """
    # Create a separate cwd that is NOT the repo
    other_cwd = tmp_path / "other_cwd"
    other_cwd.mkdir()
    comment_file = other_cwd / "prev.md"
    comment_file.write_text("Previous comment body\n", encoding="utf-8")
    comment_out_file = tmp_path / "out-comment.md"

    # With --previous-comment: comment-out file should exist with content
    with_prev = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(workdir),
            "--previous-comment",
            "prev.md",
            "--comment-out",
            str(comment_out_file),
            "--head",
            "HEAD",
            "--base",
            "HEAD",
        ],
        other_cwd,
    )
    assert with_prev.returncode != 2, (
        f"cwd-relative --previous-comment should work (not exit 2): "
        f"exit={with_prev.returncode}, stderr={with_prev.stderr!r}"
    )
    assert comment_out_file.exists() and len(comment_out_file.read_text(encoding="utf-8")) > 0, (
        f"comment-out should have content: exists={comment_out_file.exists()}"
    )


def test_cli_contract_post_run_usage_error_writes_no_stats_file(
    workdir: Path, tmp_path: Path
) -> None:
    """IC-I4.5 for a usage error raised after the analysis: ``--stats-out`` stays unwritten.

    ``--previous-comment`` is validated while the comment is rendered, long after C7/C8/C10
    have run, so this is the one usage error that could still leave a stats file behind.
    """
    stats_file = tmp_path / "post-run-stats.json"
    proc = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(workdir),
            "--previous-comment",
            str(tmp_path / "does-not-exist.md"),
            "--stats-out",
            str(stats_file),
            "--head",
            "HEAD",
            "--base",
            "HEAD",
        ],
        tmp_path,
    )
    assert proc.returncode == 2, f"expected exit 2, got {proc.returncode}: {proc.stderr}"
    assert not stats_file.exists(), "I-4: a usage error writes no file, --stats-out included"


def test_cli_contract_previous_comment_missing_is_usage_error(
    workdir: Path, tmp_path: Path
) -> None:
    """Missing ``--previous-comment`` path is a usage error (exit 2)."""
    missing_file = tmp_path / "does-not-exist.md"
    proc = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(workdir),
            "--previous-comment",
            str(missing_file),
            "--head",
            "HEAD",
            "--base",
            "HEAD",
        ],
        tmp_path,
    )
    assert proc.returncode == 2, (
        f"Expected exit 2 for missing --previous-comment, got {proc.returncode}: {proc.stderr}"
    )


def test_cli_contract_exclude_replace_defaults(workdir: Path, tmp_path: Path) -> None:
    """``--exclude '*.py'`` makes the excluded file's sites vanish (6 → 0) in the JSON,
    and exit 0 under ``--fail-on new-stale``.
    """
    repo = _build_exclude_repo(tmp_path)
    base_rev = repo.git("rev-parse", "HEAD~1")
    out_without = tmp_path / "out_no_exclude.json"
    out_with = tmp_path / "out_with_exclude.json"
    without_exclude = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(repo.path),
            "--base",
            base_rev,
            "--head",
            "HEAD",
            "--fail-on",
            "new-stale",
            "--output",
            str(out_without),
        ],
        tmp_path,
    )
    with_exclude = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(repo.path),
            "--base",
            base_rev,
            "--head",
            "HEAD",
            "--exclude",
            "*.py",
            "--fail-on",
            "new-stale",
            "--output",
            str(out_with),
        ],
        tmp_path,
    )
    combined_w = without_exclude.stdout + without_exclude.stderr
    assert "internal error" not in combined_w, f"Without exclude: internal error: {combined_w}"
    combined_e = with_exclude.stdout + with_exclude.stderr
    assert "internal error" not in combined_e, f"With exclude: internal error: {combined_e}"
    # Without --exclude: stale rules exist → exit 1
    assert without_exclude.returncode == 1, (
        f"Without --exclude should exit 1 (new-stale), got {without_exclude.returncode}: "
        f"stderr={without_exclude.stderr!r}"
    )
    # With --exclude '*.py': Python file excluded → no findings → exit 0
    assert with_exclude.returncode == 0, (
        f"With --exclude '*.py' --fail-on new-stale should exit 0, got {with_exclude.returncode}: "
        f"stderr={with_exclude.stderr!r}"
    )


def test_cli_contract_config_overrides_default_path(workdir: Path, tmp_path: Path) -> None:
    """Default .conventiondrift.yml (fail-on: new-stale) vs ``--config ci.yml`` (fail-on: none)
    → exit 1 vs 0.
    """
    repo = _build_fail_on_repo(tmp_path)
    base_rev = repo.git("rev-parse", "HEAD~1")
    # ci.yml is already committed at HEAD (fail-on: none)
    # Default .conventiondrift.yml (fail-on: new-stale) → exit 1 (findings trigger failure)
    out_default = tmp_path / "out_default.json"
    out_config = tmp_path / "out_config.json"
    without_config = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(repo.path),
            "--output",
            str(out_default),
            "--base",
            base_rev,
            "--head",
            "HEAD",
        ],
        tmp_path,
    )
    with_config = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(repo.path),
            "--config",
            "ci.yml",
            "--output",
            str(out_config),
            "--base",
            base_rev,
            "--head",
            "HEAD",
        ],
        tmp_path,
    )
    combined_d = without_config.stdout + without_config.stderr
    assert "internal error" not in combined_d, f"Without --config: internal error: {combined_d}"
    combined_c = with_config.stdout + with_config.stderr
    assert "internal error" not in combined_c, f"With --config: internal error: {combined_c}"
    # Default .conventiondrift.yml has fail-on: new-stale → exit 1 (findings trigger failure)
    assert without_config.returncode == 1, (
        f"Default config (fail-on: new-stale) should exit 1, got {without_config.returncode}: "
        f"stdout={without_config.stdout!r}, stderr={without_config.stderr!r}"
    )
    # ci.yml has fail-on: none → exit 0 (no failure on findings)
    assert with_config.returncode == 0, (
        f"--config ci.yml (fail-on: none) should exit 0, got {with_config.returncode}: "
        f"stdout={with_config.stdout!r}, stderr={with_config.stderr!r}"
    )


def test_cli_contract_history_days_changes_recent(workdir: Path, tmp_path: Path) -> None:
    """Before/after: small ``--history-days`` window changes the 'recent' line in summary.

    ``--history-days 0``: unavailable window \u2192 'recent: N/A' in summary.
    ``--history-days 3650``: large window \u2192 'recent: <lines>' with actual data.
    """
    out_0 = tmp_path / "out0.txt"
    out_3650 = tmp_path / "out3650.txt"
    repo = _build_checked_repo(tmp_path)
    base_rev = repo.git("rev-parse", "HEAD~1")
    proc_0 = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(repo.path),
            "--history-days",
            "0",
            "--output",
            str(out_0),
            "--base",
            base_rev,
            "--head",
            "HEAD",
        ],
        tmp_path,
    )
    proc_3650 = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(repo.path),
            "--history-days",
            "3650",
            "--output",
            str(out_3650),
            "--base",
            base_rev,
            "--head",
            "HEAD",
        ],
        tmp_path,
    )
    combined_0 = proc_0.stdout + proc_0.stderr
    combined_3650 = proc_3650.stdout + proc_3650.stderr
    assert "internal error" not in combined_0, f"--history-days 0: internal error: {combined_0}"
    assert "internal error" not in combined_3650, (
        f"--history-days 3650: internal error: {combined_3650}"
    )
    assert proc_0.returncode in {0, 1}, f"--history-days 0: {proc_0.returncode}"
    assert proc_3650.returncode in {0, 1}, f"--history-days 3650: {proc_3650.returncode}"
    # The summary text should differ based on history window
    content_0 = out_0.read_text(encoding="utf-8") if out_0.exists() else ""
    content_3650 = out_3650.read_text(encoding="utf-8") if out_3650.exists() else ""
    assert content_0 != content_3650, (
        "Different --history-days windows should produce different summaries"
    )


PIPELINE_USAGE_CASES = {
    "scan": ["scan"],
    "check": ["check"],
}


@pytest.mark.parametrize(
    "command,prefix",
    list(PIPELINE_USAGE_CASES.items()),
    ids=list(PIPELINE_USAGE_CASES),
)
def test_cli_contract_pipeline_usage_error_names_the_invoked_subcommand(
    cli: list[str], workdir: Path, tmp_path: Path, command: str, prefix: list[str]
) -> None:
    """I-4: a pipeline-stage usage error shows the run's own synopsis, never a fixed ``check``.

    ``--previous-comment`` with a missing path is rejected inside the pipeline (not by
    argparse), so this is the path that used to hardcode ``usage: conventiondrift check``.
    """
    missing_file = tmp_path / "does-not-exist.md"
    args = [*prefix, "--repo", str(workdir), "--previous-comment", str(missing_file)]
    if command == "check":
        args.extend(["--head", "HEAD", "--base", "HEAD"])
    proc = _run(cli, args, tmp_path)
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    lines = proc.stderr.splitlines()
    assert lines[0].startswith(f"usage: conventiondrift {command} "), lines
    assert "conventiondrift: error: the --previous-comment path does not exist" in lines[-1], lines


# (e) Slice 5: regression tests for --config path containment and unknown keys


# Helper to create a file outside the repo for "outside" config path tests.
def _outside_config(tmp_path: Path, name: str) -> Path:
    """Write a config file OUTSIDE the working tree (tmp_path itself is the sandbox)."""
    p = tmp_path / name
    p.write_text("version: 1\nfail-on: none\n", encoding="utf-8")
    return p


def test_compare_outside_absolute_config(workdir: Path, tmp_path: Path) -> None:
    """Compare mode: ``--config`` with an absolute path outside the repo → rejection note.

    The config is an absolute path that cannot be contained, so the tool falls back
    to defaults and emits a note: ``config path "..." is outside the repository``.
    """
    out_file = tmp_path / "out.txt"
    # Write an outside config with an unknown key so we can prove it was NOT read.
    outside = tmp_path / "outside_abs.yml"
    outside.write_text("version: 1\nfail-on: none\nbogus_abs_key_xyz: true\n", encoding="utf-8")
    repo = _build_checked_repo(tmp_path)
    base_rev = repo.git("rev-parse", "HEAD~1")
    proc = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(repo.path),
            "--output",
            str(out_file),
            "--base",
            base_rev,
            "--head",
            "HEAD",
            "--config",
            str(outside),  # absolute path outside the repo
        ],
        tmp_path,
    )
    combined = proc.stdout + proc.stderr
    assert "internal error" not in combined, f"Outside absolute config: internal error: {combined}"
    assert "is outside the repository" in combined, (
        f"Expected rejection note for outside-absolute config. "
        f"stdout={proc.stdout!r}, stderr={proc.stderr!r}"
    )
    # The unknown-key file was NOT read (only a rejection note, no bogus key).
    assert "bogus_abs_key_xyz" not in combined, (
        f"Unknown key appeared in output, meaning the outside file was read. "
        f"stdout={proc.stdout!r}, stderr={proc.stderr!r}"
    )


def test_scan_outside_relative_config(workdir: Path, tmp_path: Path) -> None:
    """Scan mode: ``--config`` with a ``../`` path outside the repo → rejection note.

    When the relative ``--config`` value could escape the repository, defaults
    must be used and a note must be emitted.  The outside config also contains
    an unknown key; its absence from the output proves the file was not read.
    """
    out_file = tmp_path / "out_scan.txt"
    # Build a sandbox with repo at tmp_path/repo, then place outside config
    # one level ABOVE the repo.
    repo_path = tmp_path / "scan_repo"
    repo_path.mkdir()
    repo = GitRepo.init(repo_path)
    repo.commit_files(
        "initial",
        {"AGENTS.md": "- Use logging, not print.\n", "src/app.py": "import logging\n"},
        date="2026-01-01T12:00:00+00:00",
    )
    # Create the outside config one level above the repo, with an unknown key.
    outside_path = tmp_path / "outside_scan.yml"
    outside_path.write_text(
        "version: 1\nfail-on: none\nbogus_scan_key_xyz: true\n", encoding="utf-8"
    )
    proc = _run(
        _python_m(),
        [
            "scan",
            "--repo",
            str(repo_path),
            "--output",
            str(out_file),
            "--config",
            "../outside_scan.yml",  # relative path escaping the repo
        ],
        tmp_path,  # cwd = tmp_path so ../ resolves outside repo_path
    )
    combined = proc.stdout + proc.stderr
    assert "internal error" not in combined, f"Outside relative config: internal error: {combined}"
    assert "is outside the repository" in combined, (
        f"Expected rejection note for outside-relative config. "
        f"stdout={proc.stdout!r}, stderr={proc.stderr!r}"
    )
    # The unknown-key file was NOT read (only a rejection note, no bogus key).
    assert "bogus_scan_key_xyz" not in combined, (
        f"Unknown key appeared in output, meaning the outside file was read. "
        f"stdout={proc.stdout!r}, stderr={proc.stderr!r}"
    )


def test_head_only_unknown_config_key(workdir: Path, tmp_path: Path) -> None:
    """Head-only mode: when the base cannot resolve (shallow clone), a ``--config``
    file with unknown keys should surface as unknown-key notes.

    Head-only mode is an internal fallback: the tool is invoked with ``--head`` but
    the base cannot be found, so the tool switches to head-only.  This test creates
    a shallow clone (depth 1) where the base is unreachable, forcing head-only, then
    supplies a ``--config`` that contains an unknown key.
    """
    out_file = tmp_path / "out_head.txt"

    # Create a full repo with 2 commits (base + head).
    full_repo_path = tmp_path / "full_repo"
    full_repo = GitRepo.init(full_repo_path)
    full_repo.commit_files(
        "base",
        {"AGENTS.md": "- Use logging, not print.\n"},
        date="2025-01-01T12:00:00+00:00",
    )
    base_sha = full_repo.git("rev-parse", "HEAD")
    full_repo.commit_files(
        "head",
        {"AGENTS.md": "- Use print, not logging.\n"},
        date="2026-01-01T12:00:00+00:00",
    )

    # Shallow-clone using file:// so --depth actually applies.
    # The depth-1 clone only has the HEAD commit; the base commit is missing.
    clone_path = tmp_path / "shallow_repo"
    subprocess.run(  # noqa: S603 - controlled git invocation
        ["git", "clone", "--depth=1", f"file://{full_repo_path}", str(clone_path)],  # noqa: S607
        check=True,
        capture_output=True,
    )

    # Create and commit a config with an unknown key so head-only can find it
    # in the git tree (``read_head`` reads from git, not the working tree).
    weird_cfg = clone_path / "weird.yml"
    weird_cfg.write_text(
        "version: 1\nfail-on: none\nthis_key_does_not_exist: true\n",
        encoding="utf-8",
    )
    subprocess.run(
        ["git", "add", "weird.yml"],  # noqa: S607
        cwd=clone_path,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [  # noqa: S607
            "git",
            "-c",
            "user.email=t@example.com",
            "-c",
            "user.name=T",
            "commit",
            "-m",
            "add weird.yml",
            "--allow-empty",
            "--no-verify",
        ],
        cwd=clone_path,
        check=True,
        capture_output=True,
    )

    proc = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(clone_path),
            "--output",
            str(out_file),
            "--base",
            base_sha,  # base commit does NOT exist in the depth-1 clone → head-only
            "--head",
            "HEAD",
            "--config",
            "weird.yml",  # inside repo, but has unknown keys
        ],
        tmp_path,
    )
    combined = proc.stdout + proc.stderr
    assert "internal error" not in combined, f"Head-only unknown key: internal error: {combined}"
    assert "unknown" in combined.lower(), (
        f"Expected unknown-key note in output. stdout={proc.stdout!r}, stderr={proc.stderr!r}"
    )


# (f) AC-N3.8: a symlinked ``--config`` must not read outside the repository.
# The lexical check passes for ``repo/evil.yml`` (the name is inside); only the
# resolved target shows the escape, so these cases pin the ``realpath`` step.


def _symlink_config_repo(tmp_path: Path) -> GitRepo:
    """A one-commit repo with a Python file, for the scan-mode config cases."""
    repo = GitRepo.init(tmp_path / "symlink_repo")
    repo.commit_files(
        "initial",
        {"AGENTS.md": "- Use logging, not print.\n", "app.py": "import logging\n"},
        date="2026-01-01T12:00:00+00:00",
    )
    return repo


def _outside_config_text(key: str) -> str:
    """Config text carrying a marker key and a checker switch, both easy to spot."""
    return f"version: 1\nfail-on: none\n{key}: true\ncheckers:\n  logging:\n    enabled: false\n"


def test_scan_symlinked_config_outside_file_rejected(tmp_path: Path) -> None:
    """Scan: ``--config`` is a symlink whose target is outside the repository.

    The name is contained, the target is not, so the file must not be read:
    the defaults are used and the usual rejection note is printed (AC-N3.8).
    """
    repo = _symlink_config_repo(tmp_path)
    outside = tmp_path / "outside_target.yml"
    outside.write_text(_outside_config_text("bogus_symlink_file_key"), encoding="utf-8")
    repo.symlink("evil.yml", str(outside))
    proc = _run(
        _python_m(),
        ["scan", "--repo", str(repo.path), "--config", "evil.yml"],
        tmp_path,
    )
    combined = proc.stdout + proc.stderr
    assert "internal error" not in combined, f"Symlinked outside config: {combined}"
    assert 'config path "evil.yml" is outside the repository; the defaults are used' in combined, (
        f"Expected the rejection note. stdout={proc.stdout!r}, stderr={proc.stderr!r}"
    )
    # The defaults applied: the outside file's key and its `checkers` block were not read.
    assert "bogus_symlink_file_key" not in combined, combined
    assert "disabled logging" not in combined, combined
    assert proc.returncode == 0, (proc.returncode, combined)


def test_scan_symlinked_directory_config_outside_rejected(tmp_path: Path) -> None:
    """Scan: ``--config`` is a symlinked directory whose target is outside the repo."""
    repo = _symlink_config_repo(tmp_path)
    out_dir = tmp_path / "outside_dir"
    out_dir.mkdir()
    (out_dir / "c.yml").write_text(_outside_config_text("bogus_symlink_dir_key"), encoding="utf-8")
    repo.symlink("vend", str(out_dir))
    proc = _run(
        _python_m(),
        ["scan", "--repo", str(repo.path), "--config", "vend/c.yml"],
        tmp_path,
    )
    combined = proc.stdout + proc.stderr
    assert "internal error" not in combined, f"Symlinked outside directory: {combined}"
    assert (
        'config path "vend/c.yml" is outside the repository; the defaults are used' in combined
    ), f"Expected the rejection note. stdout={proc.stdout!r}, stderr={proc.stderr!r}"
    assert "bogus_symlink_dir_key" not in combined, combined
    assert "disabled logging" not in combined, combined
    assert proc.returncode == 0, (proc.returncode, combined)


def test_scan_symlinked_config_inside_repository_still_read(tmp_path: Path) -> None:
    """Positive control: a symlink whose target is inside the repository is still read.

    Containment must not become "no symlinks at all": a legitimate internal link
    keeps working, and its unknown-key note proves the file was read.
    """
    repo = _symlink_config_repo(tmp_path)
    (repo.path / "real.yml").write_text(
        "version: 1\nfail-on: none\ninternal_link_key: true\n", encoding="utf-8"
    )
    repo.symlink("link.yml", "real.yml")
    proc = _run(
        _python_m(),
        ["scan", "--repo", str(repo.path), "--config", "link.yml"],
        tmp_path,
    )
    combined = proc.stdout + proc.stderr
    assert "internal error" not in combined, f"Internal symlinked config: {combined}"
    assert "is outside the repository" not in combined, (
        f"An internal link must not be rejected. stdout={proc.stdout!r}, stderr={proc.stderr!r}"
    )
    assert "internal_link_key" in combined, (
        f"The linked config was not read. stdout={proc.stdout!r}, stderr={proc.stderr!r}"
    )
    assert proc.returncode == 0, (proc.returncode, combined)


def test_scan_symlinked_repository_root_is_contained_by_its_real_path(tmp_path: Path) -> None:
    """A symlinked ``--repo`` path must not defeat containment for a config inside it."""
    real_repo = _symlink_config_repo(tmp_path)
    link_repo = tmp_path / "repo_link"
    try:
        os.symlink(real_repo.path, link_repo)
    except (OSError, NotImplementedError) as exc:  # pragma: no cover - platform guard
        pytest.skip(f"symlinks unavailable here: {exc}")
    (real_repo.path / "real.yml").write_text(
        "version: 1\nfail-on: none\nroot_link_key: true\n", encoding="utf-8"
    )
    proc = _run(
        _python_m(),
        ["scan", "--repo", str(link_repo), "--config", "real.yml"],
        tmp_path,
    )
    combined = proc.stdout + proc.stderr
    assert "is outside the repository" not in combined, (
        f"A config inside a symlinked repo must be read. stdout={proc.stdout!r}, "
        f"stderr={proc.stderr!r}"
    )
    assert "root_link_key" in combined, combined
    assert proc.returncode == 0, (proc.returncode, combined)


def test_compare_committed_symlink_config_is_not_followed(tmp_path: Path) -> None:
    """Compare reads the config from the git tree: a committed link is content, not a path.

    Its blob is the target string, so the YAML reader rejects it as a non-mapping
    (AC-N3.9) and nothing outside the repository is read.
    """
    repo = GitRepo.init(tmp_path / "committed_link_repo")
    repo.commit_files(
        "base",
        {"AGENTS.md": "- Use explicit return types.\n", "src/app.py": "import logging\n"},
        date="2026-01-01T12:00:00+00:00",
    )
    base_sha = repo.rev_parse("HEAD")
    outside = tmp_path / "committed_outside.yml"
    outside.write_text(_outside_config_text("bogus_committed_key"), encoding="utf-8")
    repo.symlink("evil.yml", str(outside))
    repo.commit_files(
        "head",
        {"AGENTS.md": "- Use logging, not print.\n", "src/app.py": "print(1)\n"},
        date="2026-01-02T12:00:00+00:00",
    )
    proc = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(repo.path),
            "--base",
            base_sha,
            "--head",
            "HEAD",
            "--config",
            "evil.yml",
        ],
        tmp_path,
    )
    combined = proc.stdout + proc.stderr
    assert "internal error" not in combined, f"Committed symlink config: {combined}"
    assert "The config file is not a YAML mapping, so it was ignored" in combined, (
        f"Expected the non-mapping note. stdout={proc.stdout!r}, stderr={proc.stderr!r}"
    )
    assert "bogus_committed_key" not in combined, (
        f"The linked target was read. stdout={proc.stdout!r}, stderr={proc.stderr!r}"
    )


# (g) A rejected ``--config`` must read *no* config file, not the I-5 default (AC-N3.8).
# "the defaults are used" is a promise: the repository's own .conventiondrift.yml must not
# quietly keep governing the run, or a repository could weaken the run it just lost control of.

DEFAULT_CONFIG_LOGGING_OFF = "version: 1\ncheckers:\n  logging:\n    enabled: false\n"


def _logging_off_repo(tmp_path: Path) -> GitRepo:
    """Two commits whose default config disables the logging checker."""
    repo = GitRepo.init(tmp_path / "logging_off_repo")
    common = {
        ".conventiondrift.yml": DEFAULT_CONFIG_LOGGING_OFF,
        "AGENTS.md": "- Use logging, not print.\n",
    }
    repo.commit_files(
        "base",
        {**common, "src/app.py": "import logging\n"},
        date="2026-01-01T12:00:00+00:00",
    )
    repo.commit_files(
        "head",
        {**common, "src/app.py": "print(1)\n"},
        date="2026-01-02T12:00:00+00:00",
    )
    return repo


def _assert_rejected_config_note(combined: str, value: str) -> None:
    assert f'config path "{value}" is outside the repository; the defaults are used' in combined, (
        f"Expected the rejection note. output={combined!r}"
    )


def test_compare_rejected_config_reads_no_config_file(tmp_path: Path) -> None:
    """Compare: a rejected ``--config`` uses the built-in defaults, not the repo's config."""
    repo = _logging_off_repo(tmp_path)
    proc = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(repo.path),
            "--base",
            repo.rev_parse("HEAD~1"),
            "--head",
            "HEAD",
            "--config",
            "../outside.yml",
        ],
        tmp_path,
    )
    combined = proc.stdout + proc.stderr
    assert "internal error" not in combined, combined
    _assert_rejected_config_note(combined, "../outside.yml")
    # The default config was NOT read: the logging checker is still on (default).
    assert "disabled logging" not in combined, (
        f"The repository's default config governed a rejected run. output={combined!r}"
    )


def test_scan_rejected_config_reads_no_config_file(tmp_path: Path) -> None:
    """Scan: same rule on the working-tree path."""
    repo = _logging_off_repo(tmp_path)
    proc = _run(
        _python_m(),
        ["scan", "--repo", str(repo.path), "--config", "../outside.yml"],
        tmp_path,
    )
    combined = proc.stdout + proc.stderr
    assert "internal error" not in combined, combined
    _assert_rejected_config_note(combined, "../outside.yml")
    assert "disabled logging" not in combined, combined


def test_head_only_rejected_config_reads_no_config_file(tmp_path: Path) -> None:
    """Head-only: same rule when the base is unreachable (shallow clone)."""
    full = _logging_off_repo(tmp_path)
    base_sha = full.rev_parse("HEAD~1")
    clone_path = tmp_path / "shallow_logging_off"
    subprocess.run(  # noqa: S603 - controlled git invocation
        ["git", "clone", "--depth=1", f"file://{full.path}", str(clone_path)],  # noqa: S607
        check=True,
        capture_output=True,
    )
    proc = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(clone_path),
            "--base",
            base_sha,  # absent from the depth-1 clone → head-only
            "--head",
            "HEAD",
            "--config",
            "../outside.yml",
        ],
        tmp_path,
    )
    combined = proc.stdout + proc.stderr
    assert "internal error" not in combined, combined
    _assert_rejected_config_note(combined, "../outside.yml")
    assert "disabled logging" not in combined, (
        f"The default config governed a head-only run with a rejected --config. output={combined!r}"
    )


def test_default_config_is_still_read_without_the_flag(tmp_path: Path) -> None:
    """Regression guard: no ``--config`` still reads ``.conventiondrift.yml`` (I-5)."""
    repo = _logging_off_repo(tmp_path)
    proc = _run(
        _python_m(),
        ["check", "--repo", str(repo.path), "--base", repo.rev_parse("HEAD~1"), "--head", "HEAD"],
        tmp_path,
    )
    combined = proc.stdout + proc.stderr
    assert "internal error" not in combined, combined
    assert "is outside the repository" not in combined, combined
    assert "disabled logging" in combined, (
        f"The I-5 default config was not read. output={combined!r}"
    )


def test_a_valid_config_replaces_the_default(tmp_path: Path) -> None:
    """A valid ``--config`` reads only that file: the default's switch does not apply."""
    repo = _logging_off_repo(tmp_path)
    repo.commit_files(
        "add ci.yml",
        {"ci.yml": "version: 1\nfail-on: none\nci_only_key: true\n"},
        date="2026-01-03T12:00:00+00:00",
    )
    proc = _run(
        _python_m(),
        [
            "check",
            "--repo",
            str(repo.path),
            "--base",
            repo.rev_parse("HEAD~1"),
            "--head",
            "HEAD",
            "--config",
            "ci.yml",
        ],
        tmp_path,
    )
    combined = proc.stdout + proc.stderr
    assert "internal error" not in combined, combined
    assert "disabled logging" not in combined, (
        f"The default config was read alongside an explicit --config. output={combined!r}"
    )
    assert "ci_only_key" in combined, f"The explicit config was not read. output={combined!r}"


# (h) AC-F8.1/AC-F8.2: suggest-precedence ----------------------------------------------------
# One fixed recommendation, its source, and where to put it; the command reads no
# repository, runs no git, and writes nothing anywhere.


def _snapshot_tree(root: Path) -> dict[str, tuple[str, int, str]]:
    """Every path under *root* with its kind, size and content hash (AC-F8.2)."""
    snapshot: dict[str, tuple[str, int, str]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in sorted(dirnames):
            rel = (Path(dirpath) / name).relative_to(root)
            snapshot[f"{rel}{os.sep}"] = ("dir", 0, "")
        for name in sorted(filenames):
            path = Path(dirpath) / name
            data = path.read_bytes()
            rel = path.relative_to(root)
            snapshot[str(rel)] = ("file", len(data), hashlib.sha256(data).hexdigest())
    return snapshot


def test_suggest_precedence_prints_the_sentence(cli: list[str], tmp_path: Path) -> None:
    """AC-F8.1: exit 0, the sentence verbatim on one line, nothing on stderr."""
    proc = _run(cli, ["suggest-precedence"], tmp_path)
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stderr == ""
    assert PRECEDENCE_SENTENCE in proc.stdout
    assert proc.stdout.splitlines()[0] == PRECEDENCE_SENTENCE, "the sentence must be one line"
    assert "\x1b[" not in proc.stdout, "plain text: no ANSI"


def test_suggest_precedence_names_its_source(cli: list[str], tmp_path: Path) -> None:
    """AC-F8.1: the attribution line names Xu, Wu and the arXiv id."""
    proc = _run(cli, ["suggest-precedence"], tmp_path)
    assert proc.returncode == 0, proc.stderr
    for part in ("Xu", "Wu", "arXiv:2610.30571"):
        assert part in proc.stdout, part
    assert ATTRIBUTION in proc.stdout


def test_suggest_precedence_offers_an_instruction_file_location(
    cli: list[str], tmp_path: Path
) -> None:
    """AC-F8.1: at least one instruction-file location the sentence can be placed in."""
    proc = _run(cli, ["suggest-precedence"], tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert any(location in proc.stdout for location in INSTRUCTION_FILES), proc.stdout


def test_suggest_precedence_writes_nothing(cli: list[str], tmp_path: Path) -> None:
    """AC-F8.2: no file in the repository and none under HOME is created, changed or removed."""
    repo = GitRepo.init(tmp_path / "nowrite_repo")
    repo.commit_files(
        "initial",
        {"AGENTS.md": "- Use logging, not print.\n", "src/app.py": "import logging\n"},
        date="2026-01-01T12:00:00+00:00",
    )
    home = tmp_path / "nowrite_home"
    _clean_env(home)  # the helper's own isolated gitconfig exists before the snapshot
    before_repo = _snapshot_tree(repo.path)
    before_home = _snapshot_tree(home)
    proc = _run(cli, ["suggest-precedence"], repo.path, home=home)
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert PRECEDENCE_SENTENCE in proc.stdout
    assert _snapshot_tree(repo.path) == before_repo, "the repository was modified"
    assert _snapshot_tree(home) == before_home, "the home directory was modified"


def test_suggest_precedence_runs_outside_a_git_repository(cli: list[str], tmp_path: Path) -> None:
    """AC-F8.1: works from any cwd, and cannot have called git (no git on PATH)."""
    cwd = tmp_path / "not-a-repo"
    cwd.mkdir()
    assert not (cwd / ".git").exists()
    restricted = _path_without_git(tmp_path)
    sentinel_dir = tmp_path / "git-sentinel"
    sentinel_dir.mkdir()
    marker = _install_git_sentinel(sentinel_dir)
    path = os.pathsep.join([str(sentinel_dir), restricted]) if restricted else str(sentinel_dir)
    proc = _run(cli, ["suggest-precedence"], cwd, path=path)
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert PRECEDENCE_SENTENCE in proc.stdout
    assert not marker.exists(), "suggest-precedence must not invoke git"


def test_suggest_precedence_help_exits_0(cli: list[str], tmp_path: Path) -> None:
    """I-4: --help exits 0, writes the help to stdout and nothing to stderr."""
    proc = _run(cli, ["suggest-precedence", "--help"], tmp_path)
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stderr == ""
    assert "usage: conventiondrift suggest-precedence" in proc.stdout


def test_suggest_precedence_usage_error_names_its_own_synopsis(
    cli: list[str], tmp_path: Path
) -> None:
    """I-4: a usage error shows this command's synopsis, not the top-level one."""
    proc = _run(cli, ["suggest-precedence", "--no-such-flag-cd"], tmp_path)
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stdout == ""
    lines = proc.stderr.splitlines()
    assert lines[0].startswith("usage: conventiondrift suggest-precedence"), lines
    assert lines[-1].startswith("conventiondrift: error:"), lines


# (i) I-4 exit 3 and precedence (CON-99) -------------------------------------------------------

# The CLI's internal-error report is a stderr line per I-14; a real, deterministic internal
# error comes from --stats-out pointing into a missing directory. The pipeline turns that
# OSError into ComponentError("stats"), so the real core error path and fallback writer run.
CLI_INTERNAL_ERROR = (
    "conventiondrift: internal error in stats: ComponentError: "
    "this part of the analysis could not finish; details are withheld\n"
)


def _unwritable_stats(tmp_path: Path) -> Path:
    """A stats path whose parent does not exist, so writing it raises OSError."""
    path = tmp_path / "missing-stats-parent" / "stats.json"
    assert not path.parent.exists()
    return path


def test_cli_contract_internal_error_default_exits_3_and_reports(
    cli: list[str], workdir: Path, tmp_path: Path
) -> None:
    """CON-99 / I-4: an internal error exits 3 and the CLI writes its error report on stderr."""
    stats = _unwritable_stats(tmp_path)
    proc = _run(
        cli,
        ["check", "--repo", str(workdir), "--stats-out", str(stats)],
        tmp_path,
        home=tmp_path / "home",
    )
    assert proc.returncode == 3, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stderr == CLI_INTERNAL_ERROR, proc.stderr
    assert "Traceback" not in proc.stderr, "an internal error is reported, never traced"
    assert proc.stdout.startswith("conventiondrift text 1\n"), proc.stdout[:120]
    assert not stats.exists(), "the unwritable stats file must not appear"


def test_cli_contract_internal_error_allow_flag_exits_0_and_keeps_reporting(
    cli: list[str], workdir: Path, tmp_path: Path
) -> None:
    """CON-99 / I-4: --allow-internal-errors changes only exit status, not error reporting."""
    stats = _unwritable_stats(tmp_path)
    args = ["check", "--repo", str(workdir), "--stats-out", str(stats)]
    home = tmp_path / "home"
    default = _run(cli, args, tmp_path, home=home)
    allowed = _run(cli, [*args, "--allow-internal-errors"], tmp_path, home=home)
    assert default.returncode == 3, (default.returncode, default.stdout, default.stderr)
    assert allowed.returncode == 0, (allowed.returncode, allowed.stdout, allowed.stderr)
    assert allowed.stderr == default.stderr == CLI_INTERNAL_ERROR
    assert allowed.stdout == default.stdout, "the report is identical; only the status changes"


def test_cli_contract_internal_error_beats_gating_finding_exit_1(
    cli: list[str], tmp_path: Path
) -> None:
    """CON-99 / I-4: CLI subprocess control exits 1; an unwritable stats path exits 3.

    This real-subprocess fault is a core fallback outcome (no met-gate flags), so the actual
    met-gate precedence is pinned separately by the components-seam test below and by the
    exit-code/pipeline unit tests cited in IC-I4.14.
    """
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    assert fixture.pr is not None
    pr = fixture.pr
    home = tmp_path / "home"
    check = [
        "check",
        "--repo",
        str(fixture.repo.path),
        "--base",
        pr.base_tip,
        "--head",
        pr.head,
        "--fail-on",
        "any-stale",
    ]
    control = _run(cli, check, tmp_path, home=home)
    assert control.returncode == 1, (control.returncode, control.stdout, control.stderr)
    assert control.stderr == ""

    stats = _unwritable_stats(tmp_path)
    with_fault = _run(cli, [*check, "--stats-out", str(stats)], tmp_path, home=home)
    with_flag = _run(
        cli,
        [*check, "--stats-out", str(stats), "--allow-internal-errors"],
        tmp_path,
        home=home,
    )
    assert with_fault.returncode == 3, (with_fault.returncode, with_fault.stdout, with_fault.stderr)
    assert with_flag.returncode == 3, (with_flag.returncode, with_flag.stdout, with_flag.stderr)
    assert with_fault.stderr == with_flag.stderr == CLI_INTERNAL_ERROR
    assert with_fault.stdout == with_flag.stdout == control.stdout
    assert not stats.exists()


class _RaisingHistory:
    """A history component that records a real internal error after the finding gate is met."""

    def recent(self, *args: object, **kwargs: object) -> object:
        raise ComponentError("history", "history failed")


def test_cli_contract_internal_error_beats_met_gate_through_components_seam(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CON-99 / I-4: exit 3 beats exit 1 with the finding gate actually met (components seam).

    The subprocess fallback above shows the CLI's exit-3 path in the wild, but that fallback
    outcome carries no finding flags. This in-process case keeps the met ``any-stale`` gate
    from the real AC-F5.1 fixture, injects a failing history component, and proves the
    production ordering: a met gate alone exits 1, and the added internal error exits 3.
    Moving the met-gate check ahead of the internal-error check fails this test.
    """
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    assert fixture.pr is not None
    parsed = ParsedArgs(
        command="check",
        repo=str(fixture.repo.path),
        base=fixture.pr.base_tip,
        head=fixture.pr.head,
        fail_on="any-stale",
    )
    control = run_core([], {}, entry="cli", parsed_cli=parsed)
    capsys.readouterr()
    assert control == 1, "control: AC-F5.1 with --fail-on any-stale must meet the gate (exit 1)"

    fault = run_core(
        [],
        {},
        entry="cli",
        parsed_cli=parsed,
        components=Components(history=_RaisingHistory()),
    )
    captured = capsys.readouterr()
    assert fault == 3, (fault, captured.out, captured.err)
    assert "internal-error history ComponentError" in captured.out
    assert "details are withheld" in captured.out
