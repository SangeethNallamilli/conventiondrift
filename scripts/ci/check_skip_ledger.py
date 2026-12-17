#!/usr/bin/env python3
"""Enforce the per-leg test and skip ledger for every CI event (CON-86 guard rail G4, CON-51).

Each test job writes JUnit XML; the ``cli-matrix`` job downloads them all and sums the
counts per leg for the event that ran. The expected numbers in ``tests/ci_shards.json``
are pinned to this tree: the pull_request legs (Python 3.11) execute 11498 tests, the
serial legs execute a per-Python-version total (11498 on 3.11 and 3.12, 11507 on 3.13,
11514 on 3.14, 11571 on 3.15: the totals measured on workflow_dispatch run 49703275702 plus
the 95 offline tests added by CON-56: 35 in tests/unit/test_e2e_framework.py, 12 in
tests/unit/test_e2e_drivers.py, 35 in tests/unit/test_e2e_slice3.py, 11 in
tests/unit/test_e2e_slice4.py, 1 in tests/unit/test_testkit_net_monitor.py and the manifest
exclusion guard in tests/unit/test_ci_gate_checkers.py, plus 1 product regression test for
CON-104/CON-105/CON-106 in tests/unit/test_render_report.py, plus 3 offline SARIF schema
tests added by CON-69: 2 in tests/spec/test_sarif_schema.py and 1 in
tests/unit/test_render_sarif.py), the
pull_request legs have the measured skips ubuntu 43, Windows 222, macOS 50 and
git-minimum 59, and the serial matrix pins each Python version's skip total. The
per-version total varies because ``tests/unit/test_safefs.py`` parametrizes
``test_every_stdlib_codec_cookie_decodes_or_is_skipped`` over the stdlib
``encodings.aliases`` set, whose entries differ between CPython versions; that is a test
input, not a skipped or missing test. Run 49703275702's recorded ``cli-matrix`` job was
red only because it ran the old constant pin before this manifest merged; the new pins
replay green on that run's own artifacts. The pins track the runner patch versions of
that run (ubuntu 3.13.18/3.14.10/3.15.2, macOS and Windows 3.13.17/3.14.10/3.15.2);
the codec alias set can change with a patch release, so a runner update will redden the
ledger until the pins are refreshed, by design. ``events`` in the manifest names the
legs each event runs (pull_request shards, push 3.11 serial, schedule/workflow_dispatch
3.11 to 3.15 serial). The total has moved with every test-adding PR since the serial
layout at ``da19fdd`` (CON-33 eval fixtures, the T-053 harness, and the CON-34
repo-hygiene and docs-lint tests, all of which run on every OS), so it is bumped in the
same PR that adds tests. Moving files between lanes must not change a total; a lost
environment variable, a shard that did not run, or a group that silently stopped
matching changes it and fails here.

Both totals are checked from the same JUnit files: executed tests first, then skips, so a
lane that loses tests without losing skips cannot pass. Fail closed: every expected JUnit
file must exist, and test failures and errors fail even when the aggregate would catch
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

_SCRIPTS_DIR: Final = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
from ci_events import select_legs  # noqa: E402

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


def expected(
    manifest: dict[str, object], event: str = "pull_request"
) -> tuple[dict[str, int], dict[str, int], dict[str, list[str]]]:
    """``(skips, tests, junit_files)`` per leg the event runs."""
    try:
        raw = select_legs(manifest, event)
    except ValueError as error:
        raise LedgerError(str(error)) from error
    skips: dict[str, int] = {}
    tests: dict[str, int] = {}
    files: dict[str, list[str]] = {}
    for leg_name, entry in raw.items():
        if not isinstance(leg_name, str) or not isinstance(entry, dict):
            raise LedgerError("skip_ledger entries must be objects keyed by leg")
        skips[leg_name] = _int(entry.get("total"), f"skip_ledger.{leg_name}.total")
        tests[leg_name] = _int(entry.get("tests"), f"skip_ledger.{leg_name}.tests")
        raw_files = entry.get("junit")
        if not isinstance(raw_files, list) or not all(isinstance(x, str) for x in raw_files):
            raise LedgerError(f"skip_ledger.{leg_name}.junit must be a list of file names")
        if not raw_files:
            raise LedgerError(f"skip_ledger.{leg_name}.junit must name at least one file")
        files[leg_name] = list(raw_files)
    if not skips:
        raise LedgerError("skip_ledger has no entries")
    return skips, tests, files


def parse_junit(path: Path) -> tuple[int, int, int, int]:
    """``(tests, skipped, failures, errors)`` counted from testcase elements in one file."""
    try:
        # Input is our own JUnit artifact from an earlier job in this run, not user data.
        root = ET.parse(path).getroot()  # noqa: S314
    except (OSError, ET.ParseError) as error:
        raise LedgerError(f"cannot parse {path}: {error}") from error
    if not list(root.iter("testsuite")):
        raise LedgerError(f"{path} has no testsuite element")
    cases = list(root.iter("testcase"))
    tests = len(cases)
    skipped = sum(1 for case in cases if case.find("skipped") is not None)
    failures = sum(1 for case in cases if case.find("failure") is not None)
    errors = sum(1 for case in cases if case.find("error") is not None)
    return tests, skipped, failures, errors


def check(
    directory: Path,
    manifest: dict[str, object],
    event: str = "pull_request",
    summary: Path | None = None,
) -> int:
    skip_totals, test_totals, files = expected(manifest, event)
    missing: list[str] = []
    observed: dict[str, dict[str, int]] = defaultdict(
        lambda: {"tests": 0, "skipped": 0, "failures": 0, "errors": 0}
    )
    for leg_name, names in files.items():
        for name in names:
            path = directory / name
            if not path.is_file():
                missing.append(name)
                continue
            tests, skipped, failures, errors = parse_junit(path)
            row = observed[leg_name]
            row["tests"] += tests
            row["skipped"] += skipped
            row["failures"] += failures
            row["errors"] += errors

    problems: list[str] = []
    if missing:
        problems.append("missing JUnit files: " + ", ".join(sorted(missing)))
    print(f"{'leg':<20} {'tests':>7} {'passed':>7} {'skipped':>8} {'fail':>5} {'error':>6}")
    summary_rows = [
        f"### CI leg totals ({event})",
        "",
        "| Leg | Tests | Passed | Skipped | Failures | Errors |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for leg_name in sorted(skip_totals):
        counts = observed.get(leg_name)
        if counts is None:
            problems.append(f"{leg_name}: no JUnit files observed")
            summary_rows.append(f"| {leg_name} | - | - | - | - | - |")
            continue
        passed = counts["tests"] - counts["skipped"] - counts["failures"] - counts["errors"]
        print(
            f"{leg_name:<20} {counts['tests']:>7} {passed:>7} {counts['skipped']:>8} "
            f"{counts['failures']:>5} {counts['errors']:>6}"
        )
        summary_rows.append(
            f"| {leg_name} | {counts['tests']} | {passed} | {counts['skipped']} | "
            f"{counts['failures']} | {counts['errors']} |"
        )
        if counts["failures"] or counts["errors"]:
            problems.append(
                f"{leg_name}: {counts['failures']} failures and {counts['errors']} errors in JUnit"
            )
        if counts["tests"] != test_totals[leg_name]:
            problems.append(
                f"{leg_name}: test total mismatch: {counts['tests']} tests, "
                f"ledger says {test_totals[leg_name]}"
            )
        if counts["skipped"] != skip_totals[leg_name]:
            problems.append(
                f"{leg_name}: skip total mismatch: {counts['skipped']} skipped, "
                f"ledger says {skip_totals[leg_name]}"
            )
    if summary is not None:
        with summary.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(summary_rows) + "\n\n")
    if problems:
        print("skip ledger failed:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    print("ok: every leg matches its test and skip ledger")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", type=Path, required=True, help="directory of JUnit XML files")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument(
        "--event",
        default="pull_request",
        help="CI event whose legs are expected (pull_request, push, schedule, workflow_dispatch)",
    )
    parser.add_argument(
        "--summary", type=Path, default=None, help="append a markdown per-leg table to this file"
    )
    args = parser.parse_args(argv)
    try:
        manifest = load_manifest(args.manifest)
        return check(args.dir, manifest, args.event, args.summary)
    except LedgerError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
