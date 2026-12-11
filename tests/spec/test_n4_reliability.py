"""AC-N4.1: five CLI runs are byte-identical for JSON and for the comment body.

The five runs use different working directories (five copies of the same fixture),
five distinct timezone offsets, and five different file-creation orders. The
fixture's base and head SHAs are unchanged, so any byte difference is a determinism
defect; the host clock itself is not frozen.
Nothing is normalised: the assertion compares the raw files the CLI wrote.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Final

import pytest

from fixtures import builders as fx
from fixtures.clirun import CLOCK_OFFSETS, context, first_difference, run_check
from fixtures.fsorder import copy_tree_in_order

STICKY_MARKER: Final = b"<!-- conventiondrift:sticky v1 -->"


def _paths(repo: Path) -> tuple[str, ...]:
    """Every file in the fixture, as repo-relative POSIX paths."""
    return tuple(
        sorted(
            path.relative_to(repo).as_posix()
            for path in repo.rglob("*")
            if path.is_file() or path.is_symlink()
        )
    )


def _shuffled(paths: tuple[str, ...], seed: int) -> list[str]:
    """A deterministic order for run ``seed``, without a pseudo-random dependency."""
    return sorted(paths, key=lambda rel: hashlib.sha256(f"{seed}:{rel}".encode()).digest())


@pytest.mark.parametrize("output", ["json", "comment"])
def test_ac_n4_1_five_runs_byte_identical(tmp_path: Path, output: str) -> None:
    """SPEC AC-N4.1: five runs, varying cwd, timezone offset and filesystem order."""
    fixture = fx.f5_1(tmp_path / "fixture")
    base_tip, head = fixture.pr.base_tip, fixture.pr.head
    assert base_tip != head
    assert fixture.pr.merge_base != base_tip
    paths = _paths(fixture.repo.path)
    assert paths, "the fixture tree is not empty"

    runs: list[tuple[bytes, bytes]] = []
    for index in range(5):
        run_root = tmp_path / f"run{index}"
        checkout = run_root / "checkout"
        copy_tree_in_order(fixture.repo.path, checkout, _shuffled(paths, index))
        report, comment = run_check(
            checkout,
            run_root / "out",
            base=base_tip,
            head=head,
            tz=CLOCK_OFFSETS[index],
        )
        assert report, f"AC-N4.1: run {index + 1} wrote no JSON report"
        assert comment, f"AC-N4.1: run {index + 1} wrote no comment body"
        runs.append((report, comment))

    first_report, first_comment = runs[0]
    document = json.loads(first_report)
    assert document["base"] == fixture.pr.merge_base, (
        "AC-N4.1: the report's base is the comparison base (the merge base, SPEC 'Base / head')"
    )
    assert document["head"] == head, "AC-N4.1: the report is for the fixture head"
    assert document["mode"] == "compare", "AC-N4.1: the run analysed a PR comparison"
    assert document["internal_errors"] == [], "AC-N4.1: the run must not be a fallback"
    assert document["counts"]["new_stale"] == 1, "AC-N4.1: the fixture yields one finding"
    assert first_comment.startswith(STICKY_MARKER), "AC-N4.1: the comment body is real"

    first = first_report if output == "json" else first_comment
    for index, (report, comment) in enumerate(runs[1:], start=1):
        current = report if output == "json" else comment
        offset = first_difference(first, current)
        assert current == first, (
            f"AC-N4.1: run {index + 1} {output} differs from run 1 at byte {offset}; "
            f"run 1: {context(first, offset)!r}; run {index + 1}: {context(current, offset)!r}"
        )
