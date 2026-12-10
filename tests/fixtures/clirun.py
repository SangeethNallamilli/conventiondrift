"""Run the real ``conventiondrift check`` CLI and return raw output bytes (AC-N4.1).

The determinism tests compare bytes, so this helper never decodes or normalises a
report or a comment body. Each run gets an isolated HOME and a distinct timezone
offset; the host clock itself is not frozen, so a host-config, local-time or
working-directory leak changes the bytes rather than being masked.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

TIMEOUT_S = 180

#: Distinct timezone offsets (IANA zones) used by the five-run test. The host clock
#: is not frozen: the product has no clock seam and may not gain a test-only one, so
#: each run also happens at a genuinely different wall-clock time; the zone makes a
#: local-time leak visible.
CLOCK_OFFSETS: tuple[str, ...] = (
    "UTC",
    "Pacific/Kiritimati",  # +14:00
    "Pacific/Midway",  # -11:00
    "Asia/Kathmandu",  # +05:45
    "America/St_Johns",  # -03:30
)


def clean_env(
    home: Path,
    *,
    tz: str,
    reverse_scandir: bool = False,
    scandir_log: Path | None = None,
) -> dict[str, str]:
    """A subprocess environment with isolated git config and an explicit timezone."""
    home.mkdir(parents=True, exist_ok=True)
    config = home / "isolated.gitconfig"
    config.write_text("", encoding="utf-8")
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("PYTHON", "GIT_", "GITHUB_", "CONVENTIONDRIFT", "COVERAGE"))
    }
    # Run the code under test from this checkout, not whatever editable install the
    # developer's environment happens to point at. The optional first entry is the
    # test-only sitecustomize that reverses os.scandir inside this subprocess only.
    python_path = [str(Path(__file__).resolve().parents[2] / "src")]
    if reverse_scandir:
        python_path.insert(0, str(Path(__file__).resolve().parent / "reversed_scandir"))
    env.update(
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(config),
            "PYTHONPATH": os.pathsep.join(python_path),
            "PYTHONUTF8": "1",
            "TZ": tz,
        }
    )
    if scandir_log is not None:
        env["CONVENTIONDRIFT_SCANDIR_LOG"] = str(scandir_log)
    return env


def run_check(
    repo: Path,
    out_dir: Path,
    *,
    base: str,
    head: str,
    tz: str = "UTC",
) -> tuple[bytes, bytes]:
    """Run ``check --format json`` in ``repo`` and return ``(report, comment)`` bytes."""
    out_dir.mkdir(parents=True, exist_ok=True)
    report = out_dir / "report.json"
    comment = out_dir / "comment.md"
    completed = subprocess.run(  # noqa: S603 - argv list, no shell
        [
            sys.executable,
            "-m",
            "conventiondrift",
            "check",
            "--repo",
            ".",
            "--base",
            base,
            "--head",
            head,
            "--format",
            "json",
            "--output",
            str(report),
            "--comment-out",
            str(comment),
        ],
        cwd=repo,
        env=clean_env(out_dir / "home", tz=tz),
        capture_output=True,
        timeout=TIMEOUT_S,
        check=False,
    )
    if completed.returncode != 0:
        raise AssertionError(
            f"conventiondrift check exited {completed.returncode}: "
            f"{completed.stderr.decode('utf-8', errors='replace')}"
        )
    if completed.stderr:
        raise AssertionError(
            f"conventiondrift check wrote stderr: "
            f"{completed.stderr.decode('utf-8', errors='replace')}"
        )
    return report.read_bytes(), comment.read_bytes()


def run_scan(
    repo: Path,
    out_dir: Path,
    *,
    tz: str = "UTC",
    reverse_scandir: bool = False,
    scandir_log: Path | None = None,
) -> tuple[bytes, bytes, bytes]:
    """Run ``scan`` and return ``(report, summary, stats)`` bytes.

    Scan mode is the one mode that lists the worktree, so it is the only place the
    filesystem-ordering clause can reach discovery. It deliberately emits no PR
    comment (AC-F4.11, AC-E.8), so the second byte stream is the summary. Stats prove
    the scan really walked and parsed the fixture rather than comparing emptiness.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    report = out_dir / "report.json"
    summary = out_dir / "summary.md"
    stats = out_dir / "stats.json"
    comment = out_dir / "comment.md"
    completed = subprocess.run(  # noqa: S603 - argv list, no shell
        [
            sys.executable,
            "-m",
            "conventiondrift",
            "scan",
            "--repo",
            ".",
            "--format",
            "json",
            "--output",
            str(report),
            "--summary-out",
            str(summary),
            "--stats-out",
            str(stats),
            "--comment-out",
            str(comment),
        ],
        cwd=repo,
        env=clean_env(
            out_dir / "home",
            tz=tz,
            reverse_scandir=reverse_scandir,
            scandir_log=scandir_log,
        ),
        capture_output=True,
        timeout=TIMEOUT_S,
        check=False,
    )
    if completed.returncode != 0:
        raise AssertionError(
            f"conventiondrift scan exited {completed.returncode}: "
            f"{completed.stderr.decode('utf-8', errors='replace')}"
        )
    if completed.stderr:
        raise AssertionError(
            f"conventiondrift scan wrote stderr: "
            f"{completed.stderr.decode('utf-8', errors='replace')}"
        )
    assert not comment.exists(), "scan mode must not emit a PR comment body"
    return report.read_bytes(), summary.read_bytes(), stats.read_bytes()


def first_difference(left: bytes, right: bytes) -> int:
    """Index of the first differing byte, or the shorter length when one is a prefix."""
    for index, (a, b) in enumerate(zip(left, right, strict=False)):
        if a != b:
            return index
    return min(len(left), len(right))


def context(data: bytes, offset: int, *, radius: int = 40) -> bytes:
    """A byte window around ``offset`` for an assertion message."""
    return data[max(0, offset - radius) : offset + radius]
