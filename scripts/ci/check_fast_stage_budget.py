#!/usr/bin/env python3
"""Enforce the CON-16 fast-stage wall-clock budget on budgeted command work (CON-95).

The fast stage is the first signal a pull request gets: pin-lint, lockfile, lint, types,
build, native-build, vendor-network, secret-scan, dependency-scan, dco, action-e2e,
action-runner-matrix and action-runner-matrix-verify. Each fast job must spend at most
:data:`DEFAULT_BUDGET_SECONDS` executing its budgeted work commands,
and the stage's budgeted work intervals together must not cover more than that budget.

This script reads the job payload of a workflow run, which is
``GET /repos/{owner}/{repo}/actions/runs/{run_id}/jobs``; ``gh api --paginate`` concatenates
one JSON document per page, so :func:`load_jobs` accepts several documents back to back.
CON-95: each job's ``steps`` timings are used instead of the whole-job
``started_at`` -> ``completed_at`` duration. Runner plumbing, setup actions, tool/binary
downloads and dependency installs (:func:`is_setup_step`) are excluded, so a slow
toolchain or package download cannot fail the 300 s work budget or make a job hit its own
short timeout. The per-job duration is the sum of its budgeted steps; the stage span is
the wall-clock length of the union of all budgeted step intervals, so idle setup gaps
between dependent jobs are excluded too. A job with only setup steps ran 0 s of budgeted
work, and a fast job without step timings fails closed.

The slow lanes are deliberately outside the budget - ``test``, ``test-macos`` and
``git-minimum`` are minutes long by design, and folding them in would only make the gate
unusable.

Fail closed: a payload with no fast-stage job at all is a violation, never a pass - a
payload that lost its jobs must not look like a quiet success. A fast job whose payload
has no ``steps`` list, or whose budgeted step lacks usable timings, is a violation.

Exit codes: 0 within budget, 1 violations, 2 usage error (bad arguments, missing file,
unparseable JSON). No network access here; the caller fetches the payload.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Final

DEFAULT_BUDGET_SECONDS: Final = 300

FAST_STAGE_JOBS: Final = frozenset(
    {
        "pin-lint",
        "lockfile",
        "lint",
        "types",
        "build",
        "native-build",
        "vendor-network",
        "secret-scan",
        "dependency-scan",
        "dco",
        "action-e2e",
        "action-runner-matrix",
        "action-runner-matrix-verify",
    }
)

EXIT_OK: Final = 0
EXIT_VIOLATIONS: Final = 1
EXIT_USAGE: Final = 2

# CON-95: steps that are runner plumbing or dependency setup/download, not budgeted work.
SETUP_EXACT: Final = frozenset({"Set up job", "Complete job", "Resolve the DCO range"})
SETUP_PREFIXES: Final = (
    "Run actions/",
    "Run astral-sh/setup-",
    "Post Run ",
    "Install ",
    "Download ",
    "Restore ",
    "Save ",
)


def is_setup_step(name: str) -> bool:
    """Whether a step is runner setup, a tool/binary download or a dependency install."""
    return name in SETUP_EXACT or name.startswith(SETUP_PREFIXES)


def load_jobs(text: str) -> list[dict[str, Any]]:
    """Every job dict from one or more concatenated JSON documents.

    Each document is a bare list of job dicts or an object with a ``jobs`` list, which is
    what the REST endpoint returns. Anything else raises :class:`ValueError`.
    """
    decoder = json.JSONDecoder()
    jobs: list[dict[str, Any]] = []
    index = 0
    length = len(text)
    seen = 0
    while index < length:
        while index < length and text[index].isspace():
            index += 1
        if index >= length:
            break
        try:
            document, index = decoder.raw_decode(text, index)
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid JSON at character {error.pos}: {error.msg}") from error
        seen += 1
        if isinstance(document, dict):
            batch = document.get("jobs")
            if not isinstance(batch, list):
                raise ValueError("a JSON object must carry a 'jobs' list")
        elif isinstance(document, list):
            batch = document
        else:
            raise ValueError("each JSON document must be a list of jobs or an object with jobs")
        for item in batch:
            if not isinstance(item, dict):
                raise ValueError("every job entry must be an object")
            jobs.append(item)
    if seen == 0:
        raise ValueError("no JSON document found")
    return jobs


def base_name(name: str) -> str:
    """The job name without its matrix suffix: ``action-e2e (ubuntu-latest)`` -> ``action-e2e``."""
    return name.split(" (", 1)[0]


def _timing(job: dict[str, Any]) -> tuple[str, str] | None:
    started = job.get("started_at")
    completed = job.get("completed_at")
    if (
        not isinstance(started, str)
        or not started
        or not isinstance(completed, str)
        or not completed
    ):
        return None
    return started, completed


def _seconds(started: str, completed: str) -> float | None:
    try:
        begin = datetime.fromisoformat(started)
        end = datetime.fromisoformat(completed)
    except ValueError:
        return None
    return (end - begin).total_seconds()


def _union_seconds(intervals: list[tuple[datetime, datetime]]) -> float:
    """Wall-clock seconds covered by at least one interval (overlaps counted once)."""
    if not intervals:
        return 0.0
    ordered = sorted(intervals)
    current_start, current_end = ordered[0]
    total = 0.0
    for start, end in ordered[1:]:
        if start <= current_end:
            if end > current_end:
                current_end = end
        else:
            total += (current_end - current_start).total_seconds()
            current_start, current_end = start, end
    total += (current_end - current_start).total_seconds()
    return total


def collect(
    jobs: list[dict[str, Any]],
    fast_stage: frozenset[str] = FAST_STAGE_JOBS,
    budget_seconds: int = DEFAULT_BUDGET_SECONDS,
) -> tuple[list[tuple[str, float]], list[str], float]:
    """``(rows, violations, stage_span)`` for the non-skipped fast-stage jobs in ``jobs``.

    A row is ``(job name, budgeted work seconds)``. The job's own name is used, not the
    base name, so the two ``action-e2e`` legs stay distinguishable in the log.

    CON-95: only non-skipped, non-setup steps (``not is_setup_step(name)``) are budgeted.
    A job's duration is the sum of its budgeted step durations; setup/install/download
    steps are not counted. A fast job that only reached setup steps contributes 0.0 s and
    does not fail the budget (its own job status remains a separate CI gate).

    Two rules share one budget, because GATES.md merge gate 5 talks about the stage, not a
    single job:

    - per job: no fast job may spend longer than ``budget_seconds`` in budgeted steps;
    - stage span: the length of the union of every budgeted step interval across the fast
      jobs must be within budget. Overlapping parallel work is counted once, and gaps
      spent in setup/install/downloads are excluded.

    ``stage_span`` is 0.0 when no budgeted step ran. A payload missing a fast job's
    ``steps`` list, or a budgeted step's valid timings, fails closed rather than looking
    like zero work.
    """
    rows: list[tuple[str, float]] = []
    violations: list[str] = []
    intervals: list[tuple[datetime, datetime]] = []
    found_fast = False
    for job in jobs:
        name = job.get("name")
        if not isinstance(name, str):
            continue
        if base_name(name) not in fast_stage:
            continue
        found_fast = True
        if job.get("conclusion") == "skipped":
            continue
        raw_steps = job.get("steps")
        if not isinstance(raw_steps, list) or not raw_steps:
            violations.append(f"{name}: no step timings in payload")
            continue
        job_duration = 0.0
        job_timed = False
        job_invalid = False
        for raw_step in raw_steps:
            if not isinstance(raw_step, dict):
                continue
            if raw_step.get("conclusion") == "skipped":
                continue
            step_name = raw_step.get("name")
            if not isinstance(step_name, str) or not step_name:
                continue
            if is_setup_step(step_name):
                continue
            timing = _timing(raw_step)
            if timing is None:
                violations.append(f"{name}: budgeted step {step_name!r}: no timing available")
                job_invalid = True
                continue
            duration = _seconds(*timing)
            if duration is None or duration < 0:
                violations.append(f"{name}: budgeted step {step_name!r}: invalid timing")
                job_invalid = True
                continue
            begin, end = datetime.fromisoformat(timing[0]), datetime.fromisoformat(timing[1])
            job_duration += duration
            job_timed = True
            intervals.append((begin, end))
        if job_invalid and not job_timed:
            continue
        rows.append((name, job_duration))
        if job_duration > budget_seconds:
            violations.append(f"{name}: {job_duration:.0f} s exceeds {budget_seconds} s budget")
    span = _union_seconds(intervals)
    if span > budget_seconds:
        violations.append(f"stage span {span:.0f} s exceeds {budget_seconds} s budget")
    if not found_fast:
        violations.append("no fast-stage jobs found in payload")
    return rows, violations, span


def _read_payload(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    return Path(path).read_text(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """Run the check; return 0 within budget, 1 violations, 2 usage error."""
    parser = argparse.ArgumentParser(
        description="Enforce the CON-16 fast-stage wall-clock budget.",
    )
    parser.add_argument("--jobs-json", required=True, help="path of the jobs JSON, or - for stdin")
    parser.add_argument(
        "--budget-seconds",
        type=int,
        default=DEFAULT_BUDGET_SECONDS,
        help=f"per-job wall-clock budget in seconds (default {DEFAULT_BUDGET_SECONDS})",
    )
    try:
        args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as exit_request:  # argparse's own usage exit, including --help
        return int(exit_request.code or EXIT_OK)
    if args.budget_seconds < 1:
        print("error: --budget-seconds must be a positive integer", file=sys.stderr)
        return EXIT_USAGE
    try:
        text = _read_payload(args.jobs_json)
    except OSError as error:
        print(f"error: cannot read {args.jobs_json}: {error}", file=sys.stderr)
        return EXIT_USAGE
    try:
        jobs = load_jobs(text)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_USAGE
    rows, violations, span = collect(jobs, FAST_STAGE_JOBS, args.budget_seconds)
    for name, duration in sorted(rows, key=lambda row: row[1], reverse=True):
        print(f"{duration:7.1f}s {name}")
    if rows:
        longest = max(duration for _name, duration in rows)
        print(
            f"fast-stage budget {args.budget_seconds} s: ok ({len(rows)} jobs, "
            f"max job {longest:.1f} s, stage span {span:.1f} s)"
            if not violations
            else f"fast-stage budget {args.budget_seconds} s: {len(violations)} violation(s) "
            f"({len(rows)} jobs, max job {longest:.1f} s, stage span {span:.1f} s)"
        )
    for violation in violations:
        print(violation, file=sys.stderr)
    return EXIT_VIOLATIONS if violations else EXIT_OK


if __name__ == "__main__":  # pragma: no cover - the workflow runs ``main`` from the entry point
    raise SystemExit(main())
