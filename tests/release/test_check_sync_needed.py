"""Tests for scripts/ci/check_sync_needed.py (the nightly sync content guard).

The nightly job used to decide with ``compare/main...release/develop``'s ``behind_by``, which
never returns to 0 once release/develop lands squashes and the promotion onto main is a merge
commit. That made every night look like work and opened a sync PR whose content release/develop
already had (PR #123, 2026-12-06, closed as superseded: the squash-only ruleset could not have
used it to import ancestry).

These tests pin the replacement rule on real throwaway repositories, one per case, and run the
script exactly as the workflow does: as a subprocess, with the repository as the working
directory. No network, no fixtures.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ci" / "check_sync_needed.py"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, text=True, capture_output=True
    ).stdout.strip()


def _repo(tmp_path: Path, name: str) -> Path:
    repo = tmp_path / name
    repo.mkdir()
    _git(repo, "init", "-q", "--initial-branch=main", ".")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    return repo


def _write_commit(repo: Path, files: dict[str, str], message: str) -> str:
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _run(repo: Path, base: str, head: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), base, head],
        cwd=repo,
        check=False,
        text=True,
        capture_output=True,
    )


def test_release_develop_ahead_with_nothing_new_in_main_needs_no_sync(tmp_path: Path) -> None:
    """The ordinary night: main has not moved, release/develop has. Nothing to sync."""
    repo = _repo(tmp_path, "rd-ahead")
    _write_commit(repo, {"f.py": "a\n"}, "base")
    _git(repo, "branch", "release/develop")
    _git(repo, "checkout", "-q", "release/develop")
    _write_commit(repo, {"g.py": "b\n"}, "rd work")

    result = _run(repo, "main", "release/develop")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "nothing to sync" in result.stdout


def test_a_path_change_main_has_and_release_develop_lacks_needs_sync(tmp_path: Path) -> None:
    """Real work: main changed a file release/develop still carries at the merge base."""
    repo = _repo(tmp_path, "main-ahead")
    _write_commit(repo, {"f.py": "base\n"}, "base")
    _git(repo, "branch", "release/develop")
    _write_commit(repo, {"f.py": "main change\n"}, "main change")
    _git(repo, "checkout", "-q", "release/develop")
    _write_commit(repo, {"h.py": "rd work\n"}, "rd work")

    result = _run(repo, "main", "release/develop")

    assert result.returncode == 1, result.stdout + result.stderr
    assert "sync needed" in result.stdout
    assert "f.py" in result.stdout


def test_identical_trees_need_no_sync(tmp_path: Path) -> None:
    """The fast path the workflow already had, kept: equal trees are always a no-op."""
    repo = _repo(tmp_path, "same-tree")
    _write_commit(repo, {"f.py": "a\n"}, "base")
    _git(repo, "branch", "release/develop")
    _write_commit(repo, {"g.py": "same\n"}, "main adds g")
    _git(repo, "checkout", "-q", "release/develop")
    _write_commit(repo, {"g.py": "same\n"}, "rd adds g in another commit")
    assert _git(repo, "rev-parse", "main^{tree}") == _git(
        repo, "rev-parse", "release/develop^{tree}"
    )

    result = _run(repo, "main", "release/develop")

    assert result.returncode == 0, result.stdout + result.stderr


def test_post_promotion_merge_commit_needs_no_sync(tmp_path: Path) -> None:
    """The case that broke the old guard: main carries the promotion merge commit.

    main's tip is a merge commit whose tree is release/develop's tree, so the merge base is
    release/develop's promoted tip and nothing differs. ``behind_by`` would still be 1 here.
    """
    repo = _repo(tmp_path, "post-promotion")
    _write_commit(repo, {"f.py": "a\n"}, "base")
    _git(repo, "branch", "release/develop")
    _git(repo, "checkout", "-q", "release/develop")
    promoted = _write_commit(repo, {"g.py": "b\n"}, "rd work")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "merge", "-q", "--no-ff", "release/develop", "-m", "Promote release/develop to main")
    assert _git(repo, "rev-parse", "main^{tree}") == _git(repo, "rev-parse", f"{promoted}^{{tree}}")

    result = _run(repo, "main", "release/develop")

    assert result.returncode == 0, result.stdout + result.stderr


def test_after_promotion_release_develop_advances_and_still_needs_no_sync(tmp_path: Path) -> None:
    """The night after a promotion: the nightly must not open a sync PR again."""
    repo = _repo(tmp_path, "post-promotion-advance")
    _write_commit(repo, {"f.py": "a\n"}, "base")
    _git(repo, "branch", "release/develop")
    _git(repo, "checkout", "-q", "release/develop")
    _write_commit(repo, {"g.py": "b\n"}, "rd work")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "merge", "-q", "--no-ff", "release/develop", "-m", "Promote release/develop to main")
    _git(repo, "checkout", "-q", "release/develop")
    _write_commit(repo, {"h.py": "c\n"}, "next squash on rd")

    result = _run(repo, "main", "release/develop")

    assert result.returncode == 0, result.stdout + result.stderr


def test_a_deletion_main_has_and_release_develop_does_not_is_sync_work(tmp_path: Path) -> None:
    """main removed a file release/develop still has: that absence is content rd lacks."""
    repo = _repo(tmp_path, "deletion")
    _write_commit(repo, {"f.py": "a\n", "g.py": "b\n"}, "base")
    _git(repo, "branch", "release/develop")
    _git(repo, "rm", "-q", "f.py")
    _git(repo, "commit", "-q", "-m", "main deletes f")
    _git(repo, "checkout", "-q", "release/develop")
    _write_commit(repo, {"h.py": "c\n"}, "rd work")

    result = _run(repo, "main", "release/develop")

    assert result.returncode == 1, result.stdout + result.stderr
    assert "f.py" in result.stdout


def test_an_undecidable_ref_fails_closed(tmp_path: Path) -> None:
    """Exit 2, never a silent "nothing to sync": the caller turns it into a failed job."""
    repo = _repo(tmp_path, "bad-ref")
    _write_commit(repo, {"f.py": "a\n"}, "base")

    result = _run(repo, "main", "no-such-branch")

    assert result.returncode == 2, result.stdout + result.stderr
    assert "cannot decide" in result.stderr


def test_the_skip_line_names_the_condition(tmp_path: Path) -> None:
    """A no-op night must be diagnosable from the job log in one line."""
    repo = _repo(tmp_path, "log-line")
    _write_commit(repo, {"f.py": "a\n"}, "base")
    _git(repo, "branch", "release/develop")

    result = _run(repo, "main", "release/develop")

    assert result.returncode == 0
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert len(lines) == 1
    assert lines[0].startswith("nothing to sync:")
