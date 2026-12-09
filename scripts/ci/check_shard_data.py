#!/usr/bin/env python3
"""Assert every expected coverage shard delivered before combining (CON-86 guard rail G2).

Each traced job writes ``coverage-shard-<group>.json`` next to its ``.coverage.*`` files and
uploads both with hidden files included. The combine job runs this first: the coverage gate
bar is 95 while the tree is at 100, so a shard that silently vanished could still pass the
gate. This makes a lost shard a hard failure.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", type=Path, required=True, help="directory to search")
    parser.add_argument("--expected", nargs="+", required=True, help="expected group names")
    args = parser.parse_args(argv)
    found: dict[str, Path] = {}
    for path in sorted(args.dir.glob("coverage-shard-*.json")):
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
    expected = set(args.expected)
    missing = sorted(expected - set(found))
    extra = sorted(set(found) - expected)
    if missing or extra:
        print(
            f"shard data mismatch: missing={missing} unexpected={extra}",
            file=sys.stderr,
        )
        return 1
    for group in sorted(expected):
        print(f"ok: shard {group!r} delivered ({found[group].name})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
