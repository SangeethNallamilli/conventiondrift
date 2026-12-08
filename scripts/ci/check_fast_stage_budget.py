#!/usr/bin/env python3
"""Enforce the CON-16 fast-stage wall-clock budget.

The fast stage is the first signal a pull request gets: pin-lint, lockfile, lint, types,
build, vendor-network, secret-scan, dependency-scan, dco and action-e2e. Each of those jobs
must finish within :data:`DEFAULT_BUDGET_SECONDS` measured ``started_at`` ->``completed_at``,
so queue time is excluded and a busy runner cannot fail the budget on its own.

The slow lanes are deliberately outside the budget - ``test``, ``test-macos`` and
``git-minimum`` are minutes long by design, and folding them in would only make the gate
unusable. This script reads the job payload of a workflow run, which is
``GET /repos/{owner}/{repo}/actions/runs/{run_id}/jobs``; ``gh api --paginate`` concatenates
one JSON document per page, so :func:`load_jobs` accepts several documents back to back.

Fail closed: a payload with no fast-stage job at all is a violation, never a pass - a
payload that lost its jobs must not look like a quiet success.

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
        "vendor-network",
        "secret-scan",
        "dependency-scan",
        "dco",
        "action-e2e",
    }
)

EXIT_OK: Final = 0
EXIT_VIOLATIONS: Final = 1
EXIT_USAGE: Final = 2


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


def collect(
    jobs: list[dict[str, Any]],
    fast_stage: frozenset[str] = FAST_STAGE_JOBS,
    budget_seconds: int = DEFAULT_BUDGET_SECONDS,
) -> tuple[list[tuple[str, float]], list[str], float]:
    """``(rows, violations, stage_span)`` for the non-skipped fast-stage jobs in ``jobs``.

    A row is ``(job name, duration in seconds)``. The job's own name is used, not the base
    name, so the two ``action-e2e`` legs stay distinguishable in the log.

    Two rules share one budget, because GATES.md merge gate 5 talks about the stage, not a
    single job:

    - per job: no fast job may take longer than ``budget_seconds``;
    - stage span: ``max(completed_at) - min(started_at)`` across the fast jobs must also be
      within budget. The jobs run in parallel, so the stage finishing means the last one
      finishing - a start-to-finish span that exceeds the budget is a real breach even when
      every individual job is short.

    ``stage_span`` is 0.0 when no fast job carries timing.
    """
    rows: list[tuple[str, float]] = []
    violations: list[str] = []
    starts: list[datetime] = []
    ends: list[datetime] = []
    for job in jobs:
        if job.get("conclusion") == "skipped":
            continue
        name = job.get("name")
        if not isinstance(name, str):
            continue
        if base_name(name) not in fast_stage:
            continue
        timing = _timing(job)
        if timing is None:
            violations.append(f"{name}: no timing available")
            continue
        duration = _seconds(*timing)
        if duration is None:
            violations.append(f"{name}: no timing available")
            continue
        rows.append((name, duration))
        starts.append(datetime.fromisoformat(timing[0]))
        ends.append(datetime.fromisoformat(timing[1]))
        if duration > budget_seconds:
            violations.append(f"{name}: {duration:.0f} s exceeds {budget_seconds} s budget")
    span = (max(ends) - min(starts)).total_seconds() if starts and ends else 0.0
    if span > budget_seconds:
        violations.append(f"stage span {span:.0f} s exceeds {budget_seconds} s budget")
    if not any(
        base_name(str(job.get("name"))) in fast_stage
        for job in jobs
        if isinstance(job.get("name"), str)
    ):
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
