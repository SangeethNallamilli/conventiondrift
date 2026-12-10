"""AC-N4.1: every file-creation order of the same tree gives the same JSON bytes.

This is an explicit permutation sweep, not a random property library: four tracked
files are created in all 24 orders, the rest follow deterministically. The set of
files and their contents never change, so the git SHAs stay the same and any byte
difference is a dependency on filesystem order.
"""

from __future__ import annotations

import itertools
import json
import os
from pathlib import Path
from typing import Final

from conventiondrift.discover import safefs
from fixtures import builders as fx
from fixtures.clirun import context, first_difference, run_check
from fixtures.fsorder import copy_tree_in_order

#: One file from each top-level area of fx.f5_1, so directory-entry order varies in
#: the tree root and in two different subdirectories.
PERMUTED_FILES: Final = (
    "AGENTS.md",
    "src/api/client.py",
    "src/services/payments.py",
    "src/services/search.py",
)


def _paths(repo: Path) -> tuple[str, ...]:
    """Every file in the fixture, as repo-relative POSIX paths."""
    return tuple(
        sorted(
            path.relative_to(repo).as_posix()
            for path in repo.rglob("*")
            if path.is_file() or path.is_symlink()
        )
    )


def test_ac_n4_1_fs_order_permutations(tmp_path: Path) -> None:
    """SPEC AC-N4.1: different file-system ordering cannot change the report."""
    fixture = fx.f5_1(tmp_path / "fixture")
    base, head = fixture.pr.base_tip, fixture.pr.head
    paths = _paths(fixture.repo.path)
    assert set(PERMUTED_FILES) <= set(paths)

    expected: bytes | None = None
    expected_order: tuple[str, ...] | None = None
    expected_walk: tuple[str, ...] | None = None
    for index, permutation in enumerate(itertools.permutations(PERMUTED_FILES)):
        run_root = tmp_path / f"permutation{index}"
        checkout = run_root / "checkout"
        # The four permuted files are created first, in this permutation's order;
        # every other file follows in sorted path order.
        order = [*permutation, *(rel for rel in paths if rel not in permutation)]
        copy_tree_in_order(fixture.repo.path, checkout, order)
        walk = safefs.walk_worktree(checkout).files
        assert walk == tuple(sorted(walk, key=os.fsencode)), (
            f"AC-N4.1: the worktree walk depends on filesystem order for {permutation}"
        )
        if expected_walk is not None:
            assert walk == expected_walk, (
                f"AC-N4.1: file order {permutation} changes the worktree walk order"
            )
        expected_walk = walk

        report, comment = run_check(checkout, run_root / "out", base=base, head=head)
        assert comment, f"AC-N4.1: permutation {permutation} wrote no comment body"

        if expected is None:
            expected = report
            expected_order = permutation
            document = json.loads(report)
            assert document["base"] == base
            assert document["head"] == head
            assert document["counts"]["new_stale"] == 1
            continue

        offset = first_difference(expected, report)
        assert report == expected, (
            f"AC-N4.1: file order {permutation} differs from order {expected_order} "
            f"at byte {offset}; first: {context(expected, offset)!r}; "
            f"current: {context(report, offset)!r}"
        )
