#!/usr/bin/env python3
"""Assert every expected coverage shard delivered before combining (CON-86 guard rail G2).

Each traced job sets ``COVERAGE_FILE=.coverage.<group>`` before
``coverage run --parallel-mode``, so its data lands as
``.coverage.<group>.<host>.<pid>.<random>``, and writes ``coverage-shard-<group>.json``
next to it. Both are uploaded with hidden files included. The combine job runs this
first: the coverage gate bar is 95 while the tree is at 100, so a shard that silently
vanished could still pass the gate. This makes a lost shard a hard failure.

A marker alone is not delivery. For every expected group this requires at least one
non-empty file matching ``.coverage.<group>.*`` in ``--dir``, so the group's own payload
must be present and cannot be satisfied by a sibling shard's files. A marker uploaded
without data, data uploaded empty, or data tagged for another group fails closed and
names the group and the files searched. Duplicate and unexpected groups still fail.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Final

COVERAGE_GLOB: Final = ".coverage.*"


def _payloads(directory: Path) -> tuple[list[Path], list[str]]:
    """Non-empty payload files and the names of any zero-byte ones."""
    non_empty: list[Path] = []
    empty: list[str] = []
    for path in sorted(directory.glob(COVERAGE_GLOB)):
        if not path.is_file():
            continue
        if path.stat().st_size == 0:
            empty.append(path.name)
        else:
            non_empty.append(path)
    return non_empty, empty


def _group_payloads(payloads: list[Path], group: str) -> list[Path]:
    """Payload files this shard wrote: ``.coverage.<group>.<host>.<pid>.<random>``."""
    prefix = f".coverage.{group}."
    return [path for path in payloads if path.name.startswith(prefix)]


def check(directory: Path, expected_names: list[str]) -> int:
    found: dict[str, Path] = {}
    for path in sorted(directory.glob("coverage-shard-*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            print(f"error: cannot read {path}: {error}", file=sys.stderr)
            return 2
        group = payload.get("group") if isinstance(payload, dict) else None
        if not isinstance(group, str):
            print(f"error: {path} has no string 'group'", file=sys.stderr)
            return 2
        if group in found:
            print(f"error: shard {group!r} delivered twice", file=sys.stderr)
            return 1
        found[group] = path

    expected = set(expected_names)
    missing = sorted(expected - set(found))
    extra = sorted(set(found) - expected)
    if missing or extra:
        print(
            f"shard data mismatch: missing={missing} unexpected={extra}",
            file=sys.stderr,
        )
        return 1

    non_empty, empty = _payloads(directory)
    if empty:
        print(
            "error: coverage payload is empty for shard delivery: "
            f"{', '.join(empty)} (searched {directory} for {COVERAGE_GLOB!r})",
            file=sys.stderr,
        )
        return 1
    for group in sorted(expected):
        group_payloads = _group_payloads(non_empty, group)
        if not group_payloads:
            print(
                f"error: coverage payload missing for shard group {group!r}: searched "
                f"{directory} for '.coverage.{group}.*', found 0 non-empty file(s)",
                file=sys.stderr,
            )
            return 1

    for group in sorted(expected):
        print(
            f"ok: shard {group!r} delivered ({found[group].name}) with "
            f"{len(_group_payloads(non_empty, group))} coverage payload file(s)"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", type=Path, required=True, help="directory to search")
    parser.add_argument("--expected", nargs="+", required=True, help="expected group names")
    args = parser.parse_args(argv)
    return check(args.dir, list(args.expected))


if __name__ == "__main__":
    raise SystemExit(main())
