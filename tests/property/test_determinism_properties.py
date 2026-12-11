"""AC-N4.1: creation-order and filesystem-order variations cannot change output.

The permutation sweep creates four tracked files in all 24 orders and compares the
raw compare-mode JSON and comment bytes, plus the structural worktree walk. Compare
mode discovers from the git tree, so this covers creation order and working
directory, not the filesystem listing itself.

``test_ac_n4_1_scan_mode_reversed_scandir`` carries the filesystem axis. Scan mode
is the one mode that lists the checkout through ``os.scandir``. A test-only
``sitecustomize`` reverses every listing and logs each call; the test asserts the
shim really listed the checkout in reverse, that the scan did real work, and that
the JSON and summary bytes match a natural-order scan. Scan mode emits no PR comment
by design (AC-F4.11, AC-E.8), so the summary is the second byte stream.
"""

from __future__ import annotations

import itertools
import json
import os
from pathlib import Path
from typing import Final

from conventiondrift.discover import safefs
from fixtures import builders as fx
from fixtures.clirun import context, first_difference, run_check, run_scan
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
    """SPEC AC-N4.1: compare-mode output is independent of creation order and cwd.

    Compare mode discovers from the git tree, so this keeps the structural worktree
    walk assertion and the byte comparison but does not claim to vary the listing.
    The scan-mode case carries the filesystem-order clause.
    """
    fixture = fx.f5_1(tmp_path / "fixture")
    base_tip, head = fixture.pr.base_tip, fixture.pr.head
    paths = _paths(fixture.repo.path)
    assert set(PERMUTED_FILES) <= set(paths)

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
            base=base_tip,
            head=head,
        )
        assert comment, f"AC-N4.1: permutation {permutation} wrote no comment body"

        if expected_report is None:
            expected_report = report
            expected_comment = comment
            expected_order = permutation
            document = json.loads(report)
            assert document["base"] == fixture.pr.merge_base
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


def test_ac_n4_1_scan_mode_reversed_scandir(tmp_path: Path) -> None:
    """SPEC AC-N4.1: scan-mode output is independent of the worktree listing order.

    Scan mode is the one mode that lists the checkout, so it is the only place a
    different filesystem order reaches discovery. The shim logs every listing: the
    test proves at least one call resolved inside the checkout, that its names were
    reversed, and that the JSON and summary bytes equal a natural-order scan of the
    same fixture. Scan mode emits no PR comment by design (AC-F4.11, AC-E.8).
    """
    fixture = fx.f5_1(tmp_path / "fixture")
    checkout = tmp_path / "checkout"
    copy_tree_in_order(fixture.repo.path, checkout, _paths(fixture.repo.path))
    repo_real = checkout.resolve()

    natural_report, natural_summary, natural_stats = run_scan(checkout, tmp_path / "natural")

    log = tmp_path / "scandir.jsonl"
    reversed_report, reversed_summary, _ = run_scan(
        checkout,
        tmp_path / "reversed",
        reverse_scandir=True,
        scandir_log=log,
    )

    document = json.loads(natural_report)
    assert document["mode"] == "scan", "AC-N4.1: the run is scan mode"
    assert document["internal_errors"] == [], "AC-N4.1: the scan must not be a fallback"
    assert document["counts"]["stale"] >= 1, "AC-N4.1: the scan found nothing"
    stats_document = json.loads(natural_stats)
    stats_counts = stats_document["counts"]
    assert stats_counts["scan_walk_entries"] > 0, "AC-N4.1: the scan listed no entries"
    assert stats_counts["files_parsed"] > 0, "AC-N4.1: the scan parsed no files"

    offset = first_difference(natural_report, reversed_report)
    assert reversed_report == natural_report, (
        f"AC-N4.1: reversed scandir changes the scan JSON at byte {offset}; "
        f"natural: {context(natural_report, offset)!r}; "
        f"reversed: {context(reversed_report, offset)!r}"
    )
    summary_offset = first_difference(natural_summary, reversed_summary)
    assert reversed_summary == natural_summary, (
        f"AC-N4.1: reversed scandir changes the scan summary at byte {summary_offset}; "
        f"natural: {context(natural_summary, summary_offset)!r}; "
        f"reversed: {context(reversed_summary, summary_offset)!r}"
    )

    assert log.exists() and log.stat().st_size > 0, (
        "AC-N4.1: the reversed scandir shim did not load: no call log was written"
    )
    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line]
    assert records, "AC-N4.1: the shim logged no os.scandir call"
    assert all(record["names"] == sorted(record["names"], reverse=True) for record in records), (
        "AC-N4.1: the shim did not reverse every listing"
    )

    inside: list[dict[str, object]] = []
    for record in records:
        try:
            path = Path(str(record["path"])).resolve()
        except (OSError, RuntimeError):
            continue
        if path == repo_real or path.is_relative_to(repo_real):
            inside.append(record)
    assert inside, (
        f"AC-N4.1: no os.scandir call resolved inside {str(repo_real)!r}; "
        f"first records: {records[:3]!r}"
    )
    assert any("AGENTS.md" in record["names"] for record in inside), (
        "AC-N4.1: no checkout listing contained the fixture instruction file"
    )
