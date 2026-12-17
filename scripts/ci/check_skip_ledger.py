#!/usr/bin/env python3
"""Enforce the per-leg test and skip ledger for every CI event (CON-86, CON-90, CON-51).

Each test job writes JUnit XML; the ``cli-matrix`` job downloads them all and sums the
counts per leg for the event that ran. Skips stay pinned per leg in
``tests/ci_shards.json`` (``skip_ledger.<leg>.total``): those counts encode platform
reality and change only when a skip is added or removed. The executed-test total is not
pinned. Each leg declares the manifest groups (``skip_ledger.<leg>.groups``) whose JUnit it
delivers, and each test job uploads a small ``collect-*.json`` report beside its JUnit:
the number of test IDs pytest collected for each of those groups, measured on that job's
interpreter by ``check_test_manifest.py --collect``. This checker sums the reported groups
for each leg and compares the observed ``testcase`` count with that sum.

That makes adding or removing a test a manifest-and-test-tree change only: no test-total
constant lives in ``tests/ci_shards.json``. It also covers the Python-version difference in
``tests/unit/test_safefs.py``, which parametrizes
``test_every_stdlib_codec_cookie_decodes_or_is_skipped`` over ``encodings.aliases``: the
collected count for that group depends on the CPython patch release, and the lane's own
collection report carries the right count for the interpreter that ran the tests. A lane
that runs fewer tests than its manifest groups
collect, removes a testcase from its JUnit, loses a JUnit file, loses or duplicates a
collection report, or has failures/errors still fails closed. ``check_test_manifest.py
--check`` proves in ``lint`` that the groups partition the full non-network collection with
no duplicate ID, so the per-leg sums are complete.

Both totals are checked from the same JUnit files: collected test count first, then skips,
so a lane that loses tests without losing skips cannot pass. Fail closed: every expected
JUnit file and every declared group report must exist, every report must match its leg's
OS and Python version, and test failures and errors fail even when the aggregate would
catch them, so the ledger can be run on its own.
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Final

_SCRIPTS_DIR: Final = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
from ci_events import select_legs  # noqa: E402

REPO: Final = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST: Final = REPO / "tests" / "ci_shards.json"
COLLECT_GLOB: Final = "collect-*.json"
COLLECT_SCHEMA_VERSION: Final = 1
KNOWN_GROUPS: Final = frozenset(
    {
        "timing",
        "coverage-free",
        "traced-a",
        "traced-b",
        "traced-all",
        "git-a",
        "git-b",
        "git-all",
    }
)
LEG_OS_SYSTEM: Final = {
    "ubuntu": "Linux",
    "linux": "Linux",
    "windows": "Windows",
    "macos": "Darwin",
}


class LedgerError(ValueError):
    """The manifest, a report, an XML file, or the observed counts are not usable."""


@dataclass(frozen=True)
class LegExpectation:
    """What one CI leg promises for an event."""

    skips: int
    groups: tuple[str, ...]
    junit: tuple[str, ...]
    os_name: str
    python: str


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
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise LedgerError(f"{name} must be a non-negative integer")
    return value


def _positive(value: object, name: str) -> int:
    count = _int(value, name)
    if count == 0:
        raise LedgerError(f"{name} must be a positive integer")
    return count


def expected(manifest: dict[str, object], event: str = "pull_request") -> dict[str, LegExpectation]:
    """The legs the event runs, with their pinned skips, manifest groups and JUnit files."""
    try:
        raw = select_legs(manifest, event)
    except ValueError as error:
        raise LedgerError(str(error)) from error
    legs: dict[str, LegExpectation] = {}
    for leg_name, entry in raw.items():
        if not isinstance(leg_name, str) or not isinstance(entry, dict):
            raise LedgerError("skip_ledger entries must be objects keyed by leg")
        skips = _int(entry.get("total"), f"skip_ledger.{leg_name}.total")
        if "tests" in entry:
            raise LedgerError(
                f"skip_ledger.{leg_name}.tests is no longer supported: the test total is "
                f"derived from collected manifest groups, not pinned"
            )
        raw_groups = entry.get("groups")
        if (
            not isinstance(raw_groups, list)
            or not raw_groups
            or not all(isinstance(group, str) for group in raw_groups)
        ):
            raise LedgerError(
                f"skip_ledger.{leg_name}.groups must be a non-empty list of group names"
            )
        if len(set(raw_groups)) != len(raw_groups):
            raise LedgerError(f"skip_ledger.{leg_name}.groups lists a group twice")
        unknown_groups = [group for group in raw_groups if group not in KNOWN_GROUPS]
        if unknown_groups:
            raise LedgerError(
                f"skip_ledger.{leg_name}.groups names unknown groups: {unknown_groups}"
            )
        raw_files = entry.get("junit")
        if not isinstance(raw_files, list) or not all(isinstance(x, str) for x in raw_files):
            raise LedgerError(f"skip_ledger.{leg_name}.junit must be a list of file names")
        if not raw_files:
            raise LedgerError(f"skip_ledger.{leg_name}.junit must name at least one file")
        os_name = entry.get("os")
        if not isinstance(os_name, str) or os_name not in LEG_OS_SYSTEM:
            raise LedgerError(f"skip_ledger.{leg_name}.os must be one of {sorted(LEG_OS_SYSTEM)}")
        python = entry.get("python")
        if not isinstance(python, str) or not python:
            raise LedgerError(f"skip_ledger.{leg_name}.python must be a non-empty string")
        legs[leg_name] = LegExpectation(
            skips=skips,
            groups=tuple(raw_groups),
            junit=tuple(raw_files),
            os_name=os_name,
            python=python,
        )
    if not legs:
        raise LedgerError("skip_ledger has no entries")
    return legs


def _read_collection_reports(
    directory: Path, legs: dict[str, LegExpectation]
) -> dict[str, dict[str, int]]:
    """Per-leg group counts from the test jobs' ``collect-*.json`` reports."""
    collected: dict[str, dict[str, int]] = defaultdict(dict)
    for path in sorted(directory.glob(COLLECT_GLOB)):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise LedgerError(f"cannot read {path}: {error}") from error
        except json.JSONDecodeError as error:
            raise LedgerError(f"{path} is not valid JSON: {error}") from error
        if not isinstance(payload, dict):
            raise LedgerError(f"{path} must contain a JSON object")
        if payload.get("schema_version") != COLLECT_SCHEMA_VERSION:
            raise LedgerError(
                f"{path} has schema_version {payload.get('schema_version')!r}; "
                f"expected {COLLECT_SCHEMA_VERSION}"
            )
        leg_name = payload.get("leg")
        if not isinstance(leg_name, str):
            raise LedgerError(f"{path} must name its string leg")
        leg = legs.get(leg_name)
        if leg is None:
            # Artifacts for legs another event ran are ignored, as they are for JUnit.
            continue
        expected_os = LEG_OS_SYSTEM[leg.os_name]
        if payload.get("os") != expected_os:
            raise LedgerError(
                f"{path} was collected on os {payload.get('os')!r}; "
                f"leg {leg_name!r} expects {expected_os!r}"
            )
        if payload.get("python") != leg.python:
            raise LedgerError(
                f"{path} was collected on python {payload.get('python')!r}; "
                f"leg {leg_name!r} expects {leg.python!r}"
            )
        raw_groups = payload.get("groups")
        if not isinstance(raw_groups, dict) or not raw_groups:
            raise LedgerError(f"{path} must have a non-empty groups object")
        total = 0
        for group, raw_count in raw_groups.items():
            if not isinstance(group, str):
                raise LedgerError(f"{path} group names must be strings")
            if group not in leg.groups:
                raise LedgerError(
                    f"{path} counts group {group!r}, not declared for leg {leg_name!r} "
                    f"(manifest declares {list(leg.groups)})"
                )
            if group in collected[leg_name]:
                raise LedgerError(f"{path} delivers group {group!r} for leg {leg_name!r} twice")
            count = _positive(raw_count, f"{path} groups.{group}")
            collected[leg_name][group] = count
            total += count
        raw_total = _int(payload.get("total"), f"{path} total")
        if raw_total != total:
            raise LedgerError(f"{path} total is {raw_total}, but its group counts sum to {total}")
    return collected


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
    legs = expected(manifest, event)
    collected = _read_collection_reports(directory, legs)
    missing: list[str] = []
    observed: dict[str, dict[str, int]] = defaultdict(
        lambda: {"tests": 0, "skipped": 0, "failures": 0, "errors": 0}
    )
    for leg_name, leg in legs.items():
        for name in leg.junit:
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
    for leg_name in sorted(legs):
        leg = legs[leg_name]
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
        leg_collected = collected.get(leg_name, {})
        missing_groups = [group for group in leg.groups if group not in leg_collected]
        if missing_groups:
            problems.append(
                f"{leg_name}: missing collection report for group(s): {', '.join(missing_groups)}"
            )
        else:
            expected_tests = sum(leg_collected[group] for group in leg.groups)
            if counts["tests"] != expected_tests:
                problems.append(
                    f"{leg_name}: test total mismatch: {counts['tests']} tests, "
                    f"manifest groups sum to {expected_tests} "
                    f"({'+'.join(leg.groups)})"
                )
        if counts["skipped"] != leg.skips:
            problems.append(
                f"{leg_name}: skip total mismatch: {counts['skipped']} skipped, "
                f"ledger says {leg.skips}"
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
