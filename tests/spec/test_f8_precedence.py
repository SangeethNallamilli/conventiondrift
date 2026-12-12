"""AC-F8.1 and AC-F8.2 at the CLI boundary (T-049 slice S1).

The unit half (``tests/unit/test_render_precedence.py``) pins the renderer in
process. This file runs the real command as a subprocess, exactly as a user does,
and checks the user contract in ``docs/SPEC.md`` §7.8:

* AC-F8.1: stdout carries the SPEC sentence verbatim, one attribution naming Xu,
  Wu and arXiv:2610.30571, and at least one instruction-file location where the
  sentence can be placed; the exit status is 0.
* AC-F8.2: with HOME pointed at a throwaway directory, no path in the fixture
  repository and no path under HOME is created, modified or deleted.

The expected sentence and attribution are written out here from the SPEC rather
than imported from the product, so a change in the product text fails the test.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

from fixtures.gitrepo import GitRepo

# AC-F8.1, verbatim from docs/SPEC.md §7.8 (REQ-7.8.1). One sentence, one line.
SPEC_SENTENCE = (
    "When a repository's documentation and its existing code disagree, follow the "
    "conventions used in the existing code, and in your final reply point out each "
    "inconsistency you found between the documentation and the code."
)

# AC-F8.1: the attribution must carry all three of these.
ATTRIBUTION_PARTS = ("Xu", "Wu", "arXiv:2610.30571")

# AC-F8.1: at least one instruction-file location must be offered. These are the
# default instruction files named in SPEC AC-F1.1. Match the name as a token on the
# line, so a real product line with a trailing note such as
# "Add it to AGENTS.md (repo root)" still counts; a longer name or suffix does not.
PLACEMENT = re.compile(
    r"(?<![\w.-])(?:AGENTS\.md|AGENT\.md|CLAUDE\.md|copilot-instructions\.md)"
    r"(?![\w-]|\.\w)"
)

TIMEOUT_S = 60


def _clean_env(home: Path) -> dict[str, str]:
    """A subprocess environment with HOME isolated to *home* and no inherited Python state."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("PYTHON", "GIT_", "GITHUB_", "CONVENTIONDRIFT", "COVERAGE"))
    }
    env.update(
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_CACHE_HOME": str(home / ".cache"),
            "XDG_DATA_HOME": str(home / ".local" / "share"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "PYTHONUTF8": "1",
            # Run the checkout under test, not an installed copy.
            "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
        }
    )
    return env


def _run(cwd: Path, home: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "conventiondrift", "suggest-precedence"],
        cwd=cwd,
        env=_clean_env(home),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TIMEOUT_S,
    )


def _snapshot_tree(root: Path) -> dict[str, tuple[str, int, str]]:
    """Every path under *root* with kind, size and SHA-256 of the bytes (AC-F8.2)."""
    snapshot: dict[str, tuple[str, int, str]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in sorted(dirnames):
            rel = (Path(dirpath) / name).relative_to(root).as_posix()
            snapshot[f"{rel}/"] = ("dir", 0, "")
        for name in sorted(filenames):
            path = Path(dirpath) / name
            rel = path.relative_to(root).as_posix()
            try:
                data = path.read_bytes()
            except OSError:
                # A dangling symlink has no bytes; record it as a path so a change
                # (or removal) still shows up in the comparison.
                snapshot[rel] = ("other", 0, "")
                continue
            snapshot[rel] = ("file", len(data), hashlib.sha256(data).hexdigest())
    return snapshot


def test_ac_f8_1_sentence_attribution_placement(tmp_path: Path) -> None:
    """AC-F8.1: exact sentence, one attribution, a placement, exit 0."""
    home = tmp_path / "home"
    home.mkdir()
    workdir = tmp_path / "work"
    workdir.mkdir()

    proc = _run(workdir, home)

    assert proc.returncode == 0, (
        f"AC-F8.1: suggest-precedence must exit 0; got {proc.returncode}\n"
        f"stdout={proc.stdout!r}\nstderr={proc.stderr!r}"
    )
    assert proc.stderr == "", f"AC-F8.1: nothing belongs on stderr: {proc.stderr!r}"

    lines = proc.stdout.splitlines()
    assert SPEC_SENTENCE in lines, (
        "AC-F8.1: stdout must contain the SPEC sentence verbatim on one line\n"
        f"expected={SPEC_SENTENCE!r}\nstdout={proc.stdout!r}"
    )
    assert proc.stdout.count(SPEC_SENTENCE) == 1, (
        f"AC-F8.1: the sentence appears once, not {proc.stdout.count(SPEC_SENTENCE)} times"
    )
    assert "\x1b[" not in proc.stdout, "AC-F8.1: plain text, no ANSI escapes"

    attribution_lines = [line for line in lines if "arXiv:2610.30571" in line]
    assert len(attribution_lines) == 1, (
        "AC-F8.1: exactly one attribution line names the arXiv id\n"
        f"lines={attribution_lines!r}\nstdout={proc.stdout!r}"
    )
    attribution = attribution_lines[0]
    for part in ATTRIBUTION_PARTS:
        assert part in attribution, f"AC-F8.1: the attribution must name {part!r}: {attribution!r}"

    placements = [line.strip() for line in lines if PLACEMENT.search(line.strip())]
    assert placements, (
        f"AC-F8.1: stdout must offer at least one instruction-file location\nstdout={proc.stdout!r}"
    )


def test_ac_f8_2_no_fs_writes(tmp_path: Path) -> None:
    """AC-F8.2: a repo and HOME snapshot are identical before and after the run."""
    repo = GitRepo.init(tmp_path / "repo")
    repo.commit_files(
        "base",
        {
            "AGENTS.md": "- Use logging, not print.\n",
            "CLAUDE.md": "- Keep functions small.\n",
            "src/app.py": "import logging\n",
        },
        date="2026-01-01T12:00:00+00:00",
    )

    home = tmp_path / "home"
    home.mkdir()
    (home / "isolated.gitconfig").write_text("", encoding="utf-8")

    before_repo = _snapshot_tree(repo.path)
    before_home = _snapshot_tree(home)

    proc = _run(repo.path, home)

    assert proc.returncode == 0, (
        f"AC-F8.2: the run must succeed before its side effects are judged; "
        f"got {proc.returncode}\nstdout={proc.stdout!r}\nstderr={proc.stderr!r}"
    )
    assert SPEC_SENTENCE in proc.stdout.splitlines(), (
        f"AC-F8.2: the run must be the real suggest-precedence output: {proc.stdout!r}"
    )

    after_repo = _snapshot_tree(repo.path)
    after_home = _snapshot_tree(home)

    assert after_repo == before_repo, (
        "AC-F8.2: suggest-precedence changed the repository\n"
        f"before={before_repo!r}\nafter={after_repo!r}"
    )
    assert after_home == before_home, (
        "AC-F8.2: suggest-precedence changed the user's home directory\n"
        f"before={before_home!r}\nafter={after_home!r}"
    )
