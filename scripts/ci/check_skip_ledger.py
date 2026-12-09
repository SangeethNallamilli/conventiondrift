#!/usr/bin/env python3
"""Enforce the per-OS skip ledger for the sharded CI lanes (CON-86 guard rail G4).

Each test job writes JUnit XML; the ledger job downloads them all and sums the counts per
OS. The expected totals in ``tests/ci_shards.json`` are the serial-layout skips at
``da19fdd``: ubuntu 14+28, macOS 14+35, Windows 16+198, git-minimum 58. Moving files
between lanes must not change a total; a lost environment variable or a shard that did not
run changes it and fails here.

Fail closed: every expected JUnit file must exist, and the observed skip total must equal
the ledger. Test failures and errors also fail the check even if the aggregate would catch
them, so the ledger can be run on its own.
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Final

REPO: Final = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST: Final = REPO / "tests" / "ci_shards.json"


class LedgerError(ValueError):
    """The manifest, an XML file, or the observed counts are not usable."""


def load_manifest(path: Path) -> dict[str, object]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise LedgerError(f"cannot read {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise LedgerError(f"{path} is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise LedgerError(f"{path} must contain a JSON object")
    return data


def _int(value: object, name: str) -> int:
    if not isinstance(value, int) or value < 0:
        raise LedgerError(f"{name} must be a non-negative integer")
    return value


def expected(manifest: dict[str, object]) -> tuple[dict[str, int], dict[str, list[str]]]:
    raw = manifest.get("skip_ledger")
    if not isinstance(raw, dict):
        raise LedgerError("skip_ledger must be an object")
    totals: dict[str, int] = {}
    files: dict[str, list[str]] = {}
    for os_name, entry in raw.items():
        if not isinstance(os_name, str) or not isinstance(entry, dict):
            raise LedgerError("skip_ledger entries must be objects keyed by OS")
        totals[os_name] = _int(entry.get("total"), f"skip_ledger.{os_name}.total")
        raw_files = entry.get("junit")
        if not isinstance(raw_files, list) or not all(isinstance(x, str) for x in raw_files):
            raise LedgerError(f"skip_ledger.{os_name}.junit must be a list of file names")
        files[os_name] = list(raw_files)
    if not totals:
        raise LedgerError("skip_ledger has no entries")
    return totals, files


def parse_junit(path: Path) -> tuple[int, int, int, int]:
    """``(tests, skipped, failures, errors)`` summed from every testsuite in one file."""
    try:
        # Input is our own JUnit artifact from an earlier job in this run, not user data.
        root = ET.parse(path).getroot()  # noqa: S314
    except (OSError, ET.ParseError) as error:
        raise LedgerError(f"cannot parse {path}: {error}") from error
    tests = skipped = failures = errors = 0
    suites = list(root.iter("testsuite"))
    if not suites:
        raise LedgerError(f"{path} has no testsuite element")
    for suite in suites:
        tests += int(suite.get("tests", "0"))
        skipped += int(suite.get("skipped", "0"))
        failures += int(suite.get("failures", "0"))
        errors += int(suite.get("errors", "0"))
    return tests, skipped, failures, errors


def check(directory: Path, manifest: dict[str, object]) -> int:
    totals, files = expected(manifest)
    missing: list[str] = []
    observed: dict[str, dict[str, int]] = defaultdict(
        lambda: {"tests": 0, "skipped": 0, "failures": 0, "errors": 0}
    )
    for os_name, names in files.items():
        for name in names:
            path = directory / name
            if not path.is_file():
                missing.append(name)
                continue
            tests, skipped, failures, errors = parse_junit(path)
            row = observed[os_name]
            row["tests"] += tests
            row["skipped"] += skipped
            row["failures"] += failures
            row["errors"] += errors

    problems: list[str] = []
    if missing:
        problems.append("missing JUnit files: " + ", ".join(sorted(missing)))
    print(f"{'os':<12} {'tests':>7} {'passed':>7} {'skipped':>8} {'fail':>5} {'error':>6}")
    for os_name in sorted(totals):
        counts = observed.get(os_name)
        if counts is None:
            continue
        passed = counts["tests"] - counts["skipped"] - counts["failures"] - counts["errors"]
        print(
            f"{os_name:<12} {counts['tests']:>7} {passed:>7} {counts['skipped']:>8} "
            f"{counts['failures']:>5} {counts['errors']:>6}"
        )
        if counts["failures"] or counts["errors"]:
            problems.append(
                f"{os_name}: {counts['failures']} failures and {counts['errors']} errors in JUnit"
            )
        if counts["skipped"] != totals[os_name]:
            problems.append(
                f"{os_name}: {counts['skipped']} skipped, ledger says {totals[os_name]}"
            )
    if problems:
        print("skip ledger failed:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    print("ok: every OS matches its skip ledger")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", type=Path, required=True, help="directory of JUnit XML files")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args(argv)
    try:
        manifest = load_manifest(args.manifest)
        return check(args.dir, manifest)
    except LedgerError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
