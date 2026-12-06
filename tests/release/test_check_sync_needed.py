"""Tests for scripts/ci/check_sync_needed.py (the nightly sync content guard).

The nightly job used to decide with ``compare/main...release/develop``'s ``behind_by``, which
never returns to 0 once release/develop lands squashes and the promotion onto main is a merge
commit. That made every night look like work and opened a sync PR whose content release/develop
already had (PR #123, 2026-12-06, closed as superseded: the squash-only ruleset could not have
used it to import ancestry).

These tests pin the replacement rule on real throwaway repositories, one per case, and run the
script exactly as the workflow does: as a subprocess, with the repository as the working
directory. No network, no fixtures.

A path counts as contained only when its tree entry matches on kind, mode AND object id. The
mode-only, symlink/regular and gitlink cases below are the Tester's false-negative fixtures from
PR #126: identical bytes with a different mode or type used to be reported as contained, so the
sync step retired the branch and nothing ever copied the change into release/develop - and
because the promotion compares tree SHAs, which include modes, the two trees never converged.

Fixtures are built through the index (``hash-object`` + ``update-index --cacheinfo`` +
``commit-tree``) rather than through the working tree, so a symlink entry never has to be
created on disk: Windows runners cannot always create one, and none of these cases needs the
file to exist.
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


def _hash_blob(repo: Path, data: bytes) -> str:
    return (
        subprocess.run(
            ["git", "-C", str(repo), "hash-object", "-w", "--stdin"],
            input=data,
            check=True,
            capture_output=True,
        )
        .stdout.decode("ascii")
        .strip()
    )


def _put_index_entry(repo: Path, path: str, mode: str, sha: str) -> None:
    _git(repo, "update-index", "--add", "--cacheinfo", f"{mode},{sha},{path}")


def _commit_index(repo: Path, branch: str, parent: str | None, message: str) -> str:
    """Commit the current index onto ``branch`` without touching the working tree."""
    tree = _git(repo, "write-tree")
    args = ["commit-tree", tree, "-m", message]
    if parent is not None:
        args += ["-p", parent]
    sha = _git(repo, *args)
    _git(repo, "update-ref", f"refs/heads/{branch}", sha)
    return sha


def _stage_base(repo: Path, entries: list[tuple[str, str, bytes]]) -> str:
    """Create the first commit from ``(path, mode, content)`` entries."""
    for path, mode, content in entries:
        _put_index_entry(repo, path, mode, _hash_blob(repo, content))
    return _commit_index(repo, "main", None, "base")


def _branch_from(repo: Path, branch: str, base: str) -> None:
    """Reset ``branch`` (and the index) to ``base`` so a second line can be built."""
    _git(repo, "update-ref", f"refs/heads/{branch}", base)
    _git(repo, "read-tree", base)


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


def test_a_mode_change_with_identical_bytes_is_sync_work(tmp_path: Path) -> None:
    """The Tester's false negative: 100644 vs 100755, same blob, status M.

    Both directions: main is the side that changed the mode, in either direction.
    """
    for index, (base_mode, main_mode) in enumerate((("100644", "100755"), ("100755", "100644"))):
        repo = _repo(tmp_path, f"mode-{index}")
        base = _stage_base(repo, [("f.py", base_mode, b"same bytes\n")])
        _put_index_entry(repo, "f.py", main_mode, _git(repo, "rev-parse", f"{base}:f.py"))
        _commit_index(repo, "main", base, "main changes the mode only")
        _branch_from(repo, "release/develop", base)
        _put_index_entry(repo, "g.py", "100644", _hash_blob(repo, b"rd work\n"))
        _commit_index(repo, "release/develop", base, "rd work")

        result = _run(repo, "main", "release/develop")

        assert result.returncode == 1, result.stdout + result.stderr
        assert "f.py" in result.stdout


def test_a_symlink_and_a_regular_file_with_identical_bytes_is_sync_work(tmp_path: Path) -> None:
    """The Tester's type-change false negative: 120000 vs 100644, same blob, status T."""
    for index, (base_mode, main_mode) in enumerate((("100644", "120000"), ("120000", "100644"))):
        repo = _repo(tmp_path, f"type-{index}")
        base = _stage_base(repo, [("f.py", base_mode, b"x")])
        _put_index_entry(repo, "f.py", main_mode, _git(repo, "rev-parse", f"{base}:f.py"))
        _commit_index(repo, "main", base, "main changes the type only")
        _branch_from(repo, "release/develop", base)
        _put_index_entry(repo, "g.py", "100644", _hash_blob(repo, b"rd work\n"))
        _commit_index(repo, "release/develop", base, "rd work")

        result = _run(repo, "main", "release/develop")

        assert result.returncode == 1, result.stdout + result.stderr
        assert "f.py" in result.stdout


def test_a_mode_change_with_a_content_change_is_sync_work(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "mode-and-content")
    base = _stage_base(repo, [("f.py", "100644", b"one\n")])
    _put_index_entry(repo, "f.py", "100755", _hash_blob(repo, b"two\n"))
    _commit_index(repo, "main", base, "main changes mode and content")
    _branch_from(repo, "release/develop", base)
    _put_index_entry(repo, "g.py", "100644", _hash_blob(repo, b"rd work\n"))
    _commit_index(repo, "release/develop", base, "rd work")

    result = _run(repo, "main", "release/develop")

    assert result.returncode == 1, result.stdout + result.stderr
    assert "f.py" in result.stdout


def test_an_identical_gitlink_on_both_sides_is_contained(tmp_path: Path) -> None:
    """A gitlink is a ``commit`` entry, not a missing file: identical gitlinks are contained.

    This was a false positive in the first version of the guard (only ``blob`` entries were
    kept), so it reported work whenever main moved a submodule pointer that release/develop had
    already moved to the same commit.
    """
    repo = _repo(tmp_path, "gitlink-same")
    target_one = _hash_blob(repo, b"one\n")
    target_two = _hash_blob(repo, b"two\n")
    base = _stage_base(repo, [("f.py", "100644", b"base\n")])
    _put_index_entry(repo, "sub", "160000", target_one)
    base = _commit_index(repo, "main", base, "base adds the gitlink")
    _put_index_entry(repo, "sub", "160000", target_two)
    _commit_index(repo, "main", base, "main moves the submodule pointer")
    _branch_from(repo, "release/develop", base)
    _put_index_entry(repo, "sub", "160000", target_two)
    _put_index_entry(repo, "g.py", "100644", _hash_blob(repo, b"rd work\n"))
    _commit_index(repo, "release/develop", base, "rd moves it too and adds a file")

    result = _run(repo, "main", "release/develop")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "nothing to sync" in result.stdout


def test_a_gitlink_whose_target_differs_is_sync_work(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "gitlink-different")
    target_one = _hash_blob(repo, b"one\n")
    target_two = _hash_blob(repo, b"two\n")
    base = _stage_base(repo, [("f.py", "100644", b"base\n")])
    _put_index_entry(repo, "sub", "160000", target_one)
    base = _commit_index(repo, "main", base, "base adds the gitlink")
    _put_index_entry(repo, "sub", "160000", target_two)
    _commit_index(repo, "main", base, "main moves the submodule pointer")
    _branch_from(repo, "release/develop", base)
    _put_index_entry(repo, "g.py", "100644", _hash_blob(repo, b"rd work\n"))
    _commit_index(repo, "release/develop", base, "rd leaves the gitlink alone")

    result = _run(repo, "main", "release/develop")

    assert result.returncode == 1, result.stdout + result.stderr
    assert "sub" in result.stdout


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
