#!/usr/bin/env python3
"""Verify the project-CI Action runner matrix (CON-52 / T-035, AC-N5.1).

Every supported GitHub-hosted Ubuntu image (``ubuntu-latest``, ``ubuntu-24.04``,
``ubuntu-26.04``, ``ubuntu-22.04`` per SPEC §6.1) uploads one ``runner-matrix-<runner>``
artifact after running the AC-F5.1 fixture through the Action entry with the Python the
Action shim selected. Each artifact carries:

- ``report.json`` -- the Action's JSON report, byte for byte;
- ``comment.md`` -- the comment body the Action sent to the (fake) GitHub API, byte for byte;
- ``meta.json`` -- the runner label, the selected Python version and the two SHA-256s.

This checker fails closed unless exactly those four artifacts exist, each declares the
right runner and a Python 3.11+, each report is the expected F5.1 comparison (head, merge
base, counts and no internal errors or skipped files), each comment body is the approved
AC-F6.7 body behind the sticky marker, and all four ``report.json`` files and all four
``comment.md`` files are byte-identical. Exit codes: 0 verified, 1 violation, 2 usage error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Final

RUNNERS: Final = (
    "ubuntu-latest",
    "ubuntu-24.04",
    "ubuntu-26.04",
    "ubuntu-22.04",
)
"""The supported Action runner labels in SPEC §6.1."""

EXPECTED_HEAD: Final = "584d8a6ab31224dfcaf4203c840a0b172bf630b2"
EXPECTED_BASE: Final = "add8865888d25bb218b1f02b35b87ba9d713e2d3"
EXPECTED_COUNTS: Final[dict[str, int]] = {
    "conflicts_incomplete": 0,
    "conflicts_unlisted": 0,
    "new_stale": 1,
    "rules_changed": 1,
    "rules_unchanged": 8,
    "stale": 1,
}
STICKY_MARKER: Final = "<!-- conventiondrift:sticky v1 -->"
PYTHON_VERSION: Final = re.compile(r"^3\.([0-9]+)\.[0-9]+")
REQUIRED_FILES: Final = ("report.json", "comment.md", "meta.json")
EXIT_OK: Final = 0
EXIT_VIOLATIONS: Final = 1
EXIT_USAGE: Final = 2

REPO: Final = Path(__file__).resolve().parents[2]
SNAPSHOT: Final = REPO / "tests" / "snapshot" / "approved" / "ac_f6_7.md"


class MatrixError(ValueError):
    """An artifact or cross-runner comparison is not usable."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_json_object(path: Path, label: str) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise MatrixError(f"{label}: cannot read: {error}") from error
    except (ValueError, RecursionError) as error:
        raise MatrixError(f"{label}: invalid JSON: {error}") from error
    if not isinstance(document, dict):
        raise MatrixError(f"{label}: expected a JSON object")
    return document


def _expected_comment(snapshot: Path = SNAPSHOT) -> bytes:
    try:
        approved = snapshot.read_bytes()
    except OSError as error:
        raise MatrixError(f"approved AC-F6.7 snapshot unreadable: {error}") from error
    return STICKY_MARKER.encode("utf-8") + b"\n" + approved


def _check_report(runner: str, raw: bytes) -> dict[str, Any]:
    label = f"{runner} report.json"
    try:
        report = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise MatrixError(f"{label}: invalid JSON: {error}") from error
    if not isinstance(report, dict):
        raise MatrixError(f"{label}: expected a JSON object")
    if report.get("schema") != "conventiondrift-report/1":
        raise MatrixError(f"{label}: schema is {report.get('schema')!r}")
    if report.get("mode") != "compare":
        raise MatrixError(f"{label}: mode is {report.get('mode')!r}, expected 'compare'")
    if report.get("head") != EXPECTED_HEAD:
        raise MatrixError(f"{label}: head is {report.get('head')!r}, expected {EXPECTED_HEAD}")
    if report.get("base") != EXPECTED_BASE:
        raise MatrixError(f"{label}: base is {report.get('base')!r}, expected {EXPECTED_BASE}")
    if report.get("counts") != EXPECTED_COUNTS:
        raise MatrixError(
            f"{label}: counts are {report.get('counts')!r}, expected {EXPECTED_COUNTS!r}"
        )
    if report.get("internal_errors") != []:
        raise MatrixError(f"{label}: internal_errors is not empty")
    if report.get("skipped_files") != []:
        raise MatrixError(f"{label}: skipped_files is not empty")
    return report


def _check_meta(runner: str, meta: dict[str, Any], *, report: bytes, comment: bytes) -> str:
    label = f"{runner} meta.json"
    if meta.get("runner") != runner:
        raise MatrixError(f"{label}: runner is {meta.get('runner')!r}, expected {runner!r}")
    version = meta.get("python_version")
    if not isinstance(version, str):
        raise MatrixError(f"{label}: python_version is not a string")
    match = PYTHON_VERSION.match(version)
    if match is None or int(match.group(1)) < 11:
        raise MatrixError(f"{label}: python_version {version!r} is not Python 3.11+")
    for name, data in (("report_sha256", report), ("comment_sha256", comment)):
        expected = _sha256(data)
        if meta.get(name) != expected:
            raise MatrixError(f"{label}: {name} is {meta.get(name)!r}, expected {expected!r}")
    for name, actual in (("report_bytes", len(report)), ("comment_bytes", len(comment))):
        if meta.get(name) != actual:
            raise MatrixError(f"{label}: {name} is {meta.get(name)!r}, expected {actual}")
    return version


def check(root: Path, *, snapshot: Path = SNAPSHOT) -> tuple[bytes, bytes, list[tuple[str, str]]]:
    """Validate every runner artifact under *root*; return canonical report, comment and rows."""
    if not root.is_dir():
        raise MatrixError(f"artifact directory does not exist: {root}")
    expected_dirs = {f"runner-matrix-{runner}": runner for runner in RUNNERS}
    entries = {path.name: path for path in root.iterdir() if not path.name.startswith(".")}
    missing = sorted(name for name in expected_dirs if name not in entries)
    if missing:
        raise MatrixError(f"missing runner artifact(s): {', '.join(missing)}")
    unexpected = sorted(name for name in entries if name not in expected_dirs)
    if unexpected:
        raise MatrixError(f"unexpected artifact(s): {', '.join(unexpected)}")

    expected_comment_bytes = _expected_comment(snapshot)
    reports: dict[str, bytes] = {}
    comments: dict[str, bytes] = {}
    rows: list[tuple[str, str]] = []
    for dirname, runner in expected_dirs.items():
        directory = entries[dirname]
        if not directory.is_dir():
            raise MatrixError(f"{dirname}: expected an artifact directory")
        for filename in REQUIRED_FILES:
            if not (directory / filename).is_file():
                raise MatrixError(f"{runner}: missing {filename}")
        report = (directory / "report.json").read_bytes()
        comment = (directory / "comment.md").read_bytes()
        meta = _read_json_object(directory / "meta.json", f"{runner} meta.json")
        version = _check_meta(runner, meta, report=report, comment=comment)
        _check_report(runner, report)
        if comment != expected_comment_bytes:
            raise MatrixError(
                f"{runner} comment.md: comment body is not the approved AC-F6.7 body "
                f"behind the sticky marker ({len(comment)} bytes, expected "
                f"{len(expected_comment_bytes)})"
            )
        reports[runner] = report
        comments[runner] = comment
        rows.append((runner, version))

    first_runner = RUNNERS[0]
    differing_reports = [runner for runner in RUNNERS if reports[runner] != reports[first_runner]]
    if differing_reports:
        raise MatrixError(
            "report.json differs across runners: " + ", ".join([first_runner, *differing_reports])
        )
    differing_comments = [
        runner for runner in RUNNERS if comments[runner] != comments[first_runner]
    ]
    if differing_comments:
        raise MatrixError(
            "comment body differs across runners: " + ", ".join([first_runner, *differing_comments])
        )
    return reports[first_runner], comments[first_runner], rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify byte-identical AC-F5.1 Action reports across the Ubuntu runner matrix."
    )
    parser.add_argument("--dir", required=True, help="directory holding the four artifacts")
    parser.add_argument("--summary", default=None, help="optional GITHUB_STEP_SUMMARY path")
    try:
        args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as exit_request:
        return int(exit_request.code or EXIT_OK)
    try:
        report, comment, rows = check(Path(args.dir))
    except MatrixError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_VIOLATIONS
    lines: list[str] = []
    for runner, version in rows:
        lines.append(f"ok: {runner} Python {version} ran AC-F5.1")
    report_sha = _sha256(report)
    comment_sha = _sha256(comment)
    lines.append(
        f"ok: {len(RUNNERS)} runners produced byte-identical report.json "
        f"({len(report)} bytes, sha256 {report_sha}) and comment body "
        f"({len(comment)} bytes, sha256 {comment_sha})"
    )
    for line in lines:
        print(line)
    if args.summary:
        summary = Path(args.summary)
        try:
            with summary.open("a", encoding="utf-8") as handle:
                handle.write("\n### Action runner matrix (AC-N5.1, T-035)\n\n")
                for line in lines:
                    handle.write(f"- {line}\n")
        except OSError:
            print("warning: could not write step summary", file=sys.stderr)
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover - the workflow runs this file
    raise SystemExit(main())
