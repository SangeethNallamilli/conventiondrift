"""AC-N4.1: every file-creation order of the same tree gives the same output bytes.

This is an explicit permutation sweep, not a random property library: four tracked
files are created in all 24 orders, the rest follow deterministically. The set of
files and their contents never change, so the git SHAs stay the same and any byte
difference is a dependency on filesystem order.

Two variants run the sweep: ``natural`` uses the host's directory order and also
checks the worktree walk is byte-sorted; ``reversed`` injects a test-only
``sitecustomize`` that lists every directory in reverse name order, so the CLI
really sees a different filesystem order. Both compare the raw JSON report and the
raw comment body, not the structural assertion, against every other order.
"""

from __future__ import annotations

import itertools
import json
import os
from pathlib import Path
from typing import Final

import pytest

from conventiondrift.discover import safefs
from fixtures import builders as fx
from fixtures.clirun import (
    assert_reversed_scandir_active,
    context,
    first_difference,
    run_check,
)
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


@pytest.mark.parametrize("reverse_scandir", [False, True], ids=["natural", "reversed"])
def test_ac_n4_1_fs_order_permutations(tmp_path: Path, reverse_scandir: bool) -> None:
    """SPEC AC-N4.1: different file-system ordering cannot change the output."""
    fixture = fx.f5_1(tmp_path / "fixture")
    base, head = fixture.pr.base_tip, fixture.pr.head
    paths = _paths(fixture.repo.path)
    assert set(PERMUTED_FILES) <= set(paths)

    if reverse_scandir:
        # The byte comparison alone cannot tell a shim that loaded from one that did
        # not: both produce identical bytes. Pin the adversarial order positively.
        assert_reversed_scandir_active(
            tmp_path / "shim-probe-home",
            tz="UTC",
            probe_dir=tmp_path / "shim-probe",
        )

    expected_report: bytes | None = None
    expected_comment: bytes | None = None
    expected_order: tuple[str, ...] | None = None
    expected_walk: tuple[str, ...] | None = None
    for index, permutation in enumerate(itertools.permutations(PERMUTED_FILES)):
        run_root = tmp_path / f"permutation{index}"
        checkout = run_root / "checkout"
        # The four permuted files are created first, in this permutation's order;
        # every other file follows in sorted path order.
        order = [*permutation, *(rel for rel in paths if rel not in permutation)]
        copy_tree_in_order(fixture.repo.path, checkout, order)

        # The structural assertion is the direct pin on order. The byte comparison is
        # a backstop, not a second independent detector of this layer: removing both
        # ``safefs`` sorts alone cannot change output because compare mode reads the
        # git tree and discover/__init__, rules/mapping, assemble and render/jsonreport
        # each canonicalise order downstream. Keep both. A future reader should not
        # expect the safefs mutation to fail on bytes and then weaken either check.
        if not reverse_scandir:
            walk = safefs.walk_worktree(checkout).files
            assert walk == tuple(sorted(walk, key=os.fsencode)), (
                f"AC-N4.1: the worktree walk depends on filesystem order for {permutation}"
            )
            if expected_walk is not None:
                assert walk == expected_walk, (
                    f"AC-N4.1: file order {permutation} changes the worktree walk order"
                )
            expected_walk = walk

        report, comment = run_check(
            checkout,
            run_root / "out",
            base=base,
            head=head,
            reverse_scandir=reverse_scandir,
        )
        assert comment, f"AC-N4.1: permutation {permutation} wrote no comment body"

        if expected_report is None:
            expected_report = report
            expected_comment = comment
            expected_order = permutation
            document = json.loads(report)
            assert document["base"] == base
            assert document["head"] == head
            assert document["counts"]["new_stale"] == 1
            continue

        offset = first_difference(expected_report, report)
        assert report == expected_report, (
            f"AC-N4.1: file order {permutation} differs from order {expected_order} "
            f"at byte {offset}; first: {context(expected_report, offset)!r}; "
            f"current: {context(report, offset)!r}"
        )
        comment_offset = first_difference(expected_comment, comment)
        assert comment == expected_comment, (
            f"AC-N4.1: file order {permutation} changes the comment body from order "
            f"{expected_order} at byte {comment_offset}; "
            f"first: {context(expected_comment, comment_offset)!r}; "
            f"current: {context(comment, comment_offset)!r}"
        )
