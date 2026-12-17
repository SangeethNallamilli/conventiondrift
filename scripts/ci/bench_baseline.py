#!/usr/bin/env python3
"""Resolve the N2.3 benchmark baseline from the last 5 successful main bench runs.

T-039 / AC-N2.3 compares the median of 5 fresh PR benchmark runs with the
median of the last 5 successful ``bench`` workflow runs on ``main``. Each main
run uploads ``bench-results-<run_id>-<run_attempt>`` containing
``results-1/b10k-bench-pr.json`` and ``results-1/b500-bench-pr.json`` from
``tests/bench/benchlib.py::write_results``.

This script reads those artifacts through the GitHub API (``gh api``), checks
the provenance of every result (profile, head_ref, seed, generator script hash,
5 positive wall_s values, matching median_s, 5 complete I-12 stage maps and
refs), and writes a baseline document with the 5 medians per profile plus the
run/artifact provenance. The bench workflow passes that document through
``CD_BENCH_BASELINE`` to ``tests/bench/test_benchmarks.py``.

If fewer than 5 usable main runs exist, the document is written with
``"status": "insufficient"`` and empty profile lists; the regression test then
fails closed with the reason. ``--allow-insufficient`` makes the CLI exit 0 in
that case so the PR job still runs the benchmarks and reports the missing
baseline at the regression gate. Without it the CLI exits 1.

Standard library only. Not imported by src/ or tests/.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import re
import statistics
import subprocess
import sys
import zipfile
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeGuard

SCHEMA = "conventiondrift-bench-baseline/1"
PROFILES = ("b10k", "b500")
REQUIRED_RUNS = 5
BENCH_SEED = 20261112
RUNNER = "ubuntu-24.04"
STAGE_NAMES = ("startup", "discover", "head-analyze", "base-analyze", "history", "report")
RESULT_FILES = {profile: f"results-1/{profile}-bench-pr.json" for profile in PROFILES}
MAX_RESULT_BYTES = 256 * 1024
REPO_ROOT = Path(__file__).resolve().parents[2]
# bench.yml pushes only to release/develop; the resolver reads main schedule/main
# workflow_dispatch runs. Push runs (on release/develop) are never baseline history.
MAIN_EVENTS = frozenset({"schedule", "workflow_dispatch"})
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


class BaselineError(ValueError):
    """A baseline document, run or artifact failed provenance validation."""


def _is_number(value: object) -> TypeGuard[int | float]:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _is_positive_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def generator_sha256(repo_root: Path = REPO_ROOT) -> str:
    """The generator hash recorded by every benchmark result (benchlib helper)."""
    path = repo_root / "tools" / "gen_bench_repo.py"
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise BaselineError(f"cannot read generator {path}: {exc}") from exc
    return hashlib.sha256(data).hexdigest()


def validate_result_doc(doc: object, profile: str, expected_sha256: str) -> dict[str, object]:
    """Validate one `write_results` JSON and return its baseline provenance entry."""
    if not isinstance(doc, dict):
        raise BaselineError(f"{profile}: result is not a JSON object")
    if doc.get("profile") != profile:
        raise BaselineError(f"{profile}: result profile is {doc.get('profile')!r}")
    if doc.get("head_ref") != "bench-pr":
        raise BaselineError(
            f"{profile}: result head_ref is {doc.get('head_ref')!r}, expected 'bench-pr'"
        )
    seed = doc.get("seed")
    if isinstance(seed, bool) or seed != BENCH_SEED:
        raise BaselineError(f"{profile}: result seed {seed!r} != {BENCH_SEED}")
    script_sha = doc.get("script_sha256")
    if script_sha != expected_sha256:
        raise BaselineError(
            f"{profile}: generator script_sha256 {script_sha!r} != {expected_sha256}"
        )
    benchmarked_commit = doc.get("benchmarked_commit")
    if not isinstance(benchmarked_commit, str) or not COMMIT_RE.fullmatch(benchmarked_commit):
        raise BaselineError(
            f"{profile}: benchmarked_commit must be a 40-character lowercase hex SHA, "
            f"got {benchmarked_commit!r}"
        )
    walls = doc.get("wall_s")
    if not isinstance(walls, list) or len(walls) != REQUIRED_RUNS:
        raise BaselineError(f"{profile}: wall_s must hold exactly {REQUIRED_RUNS} runs")
    if not all(_is_number(w) and float(w) > 0 for w in walls):
        raise BaselineError(f"{profile}: wall_s values must be positive finite numbers")
    wall_values = [float(w) for w in walls]
    median = doc.get("median_s")
    if not _is_number(median) or float(median) <= 0:
        raise BaselineError(f"{profile}: median_s must be a positive finite number")
    computed = round(statistics.median(wall_values), 3)
    if abs(float(median) - computed) > 0.0011:
        raise BaselineError(f"{profile}: median_s {median} does not match wall_s median {computed}")
    stages = doc.get("stages")
    if not isinstance(stages, list) or len(stages) != REQUIRED_RUNS:
        raise BaselineError(f"{profile}: stages must hold exactly {REQUIRED_RUNS} runs")
    for index, stage_doc in enumerate(stages):
        if not isinstance(stage_doc, dict) or set(stage_doc) != set(STAGE_NAMES):
            raise BaselineError(f"{profile}: stages[{index}] must have exactly {STAGE_NAMES}")
        for name in STAGE_NAMES:
            seconds = stage_doc[name]
            if not _is_number(seconds) or float(seconds) < 0:
                raise BaselineError(
                    f"{profile}: stages[{index}].{name} must be a non-negative number"
                )
    refs = doc.get("refs")
    if not isinstance(refs, dict) or not refs:
        raise BaselineError(f"{profile}: refs must be a non-empty object")
    return {
        "file": RESULT_FILES[profile],
        "wall_s": wall_values,
        "median_s": float(median),
        "seed": BENCH_SEED,
        "script_sha256": expected_sha256,
        "benchmarked_commit": benchmarked_commit,
        "refs": refs,
        "stages": stages,
    }


def read_artifact_results(artifact: bytes, profile: str, expected_sha256: str) -> dict[str, object]:
    """Extract and validate one profile's result JSON from an artifact zip."""
    if profile not in RESULT_FILES:
        raise BaselineError(f"unknown profile {profile!r}")
    wanted = RESULT_FILES[profile]
    try:
        with zipfile.ZipFile(io.BytesIO(artifact)) as archive:
            members = [
                name for name in archive.namelist() if name == wanted or name.endswith("/" + wanted)
            ]
            if not members:
                raise BaselineError(f"{profile}: artifact has no {wanted}")
            if len(members) > 1:
                raise BaselineError(f"{profile}: artifact has ambiguous {wanted}: {members}")
            info = archive.getinfo(members[0])
            if info.file_size > MAX_RESULT_BYTES:
                raise BaselineError(f"{profile}: {wanted} is too large ({info.file_size} bytes)")
            raw = archive.read(info)
    except zipfile.BadZipFile as exc:
        raise BaselineError(f"artifact is not a valid zip: {exc}") from exc
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BaselineError(f"{profile}: {wanted} is not valid JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise BaselineError(f"{profile}: {wanted} is not a JSON object")
    validate_result_doc(doc, profile, expected_sha256)
    return {str(key): value for key, value in doc.items()}


def _validate_run_meta(run: Mapping[str, object]) -> dict[str, object]:
    run_id = run.get("run_id")
    if not _is_positive_int(run_id):
        raise BaselineError(f"run_id must be a positive integer, got {run_id!r}")
    run_attempt = run.get("run_attempt")
    if not _is_positive_int(run_attempt):
        raise BaselineError(f"run {run_id}: run_attempt must be a positive integer")
    artifact_id = run.get("artifact_id")
    if not _is_positive_int(artifact_id):
        raise BaselineError(f"run {run_id}: artifact_id must be a positive integer")
    meta: dict[str, object] = {
        "run_id": run_id,
        "run_attempt": run_attempt,
        "artifact_id": artifact_id,
    }
    for key in ("head_sha", "event", "created_at", "artifact_name"):
        value = run.get(key)
        if not isinstance(value, str) or not value:
            raise BaselineError(f"run {run_id}: {key} must be a non-empty string")
        meta[key] = value
    return meta


def build_baseline(
    runs: Sequence[Mapping[str, object]],
    *,
    expected_sha256: str,
    repository: str,
    workflow: str,
    branch: str,
    skipped_runs: Sequence[Mapping[str, str]] = (),
    required: int = REQUIRED_RUNS,
    captured_at: str | None = None,
    reason: str | None = None,
) -> dict[str, object]:
    """Build the baseline document from usable runs (oldest-to-newest order).

    Extra runs beyond `required` are dropped from the front so the last
    `required` runs are the ones used by `regression_verdict`.
    """
    if required < 1:
        raise BaselineError(f"required must be >= 1, got {required}")
    validated: list[dict[str, object]] = []
    for run in runs:
        meta = _validate_run_meta(run)
        results = run.get("results")
        if not isinstance(results, Mapping):
            raise BaselineError(f"run {meta['run_id']}: results must be an object")
        profiles: dict[str, object] = {}
        commits: set[str] = set()
        for profile in PROFILES:
            entry = validate_result_doc(results.get(profile), profile, expected_sha256)
            commits.add(str(entry["benchmarked_commit"]))
            summary = {
                key: entry[key]
                for key in (
                    "file",
                    "benchmarked_commit",
                    "wall_s",
                    "median_s",
                    "seed",
                    "script_sha256",
                    "refs",
                    "stages",
                )
            }
            profiles[profile] = summary
        if len(commits) != 1:
            raise BaselineError(
                f"run {meta['run_id']}: profiles disagree on benchmarked_commit: {sorted(commits)}"
            )
        meta["benchmarked_commit"] = commits.pop()
        meta["profiles"] = profiles
        validated.append(meta)

    skipped = [dict(item) for item in skipped_runs]
    ready = len(validated) >= required
    selected = validated[-required:] if ready else []
    provenance: dict[str, object] = {
        "captured_at": captured_at or _utc_now(),
        "runner": RUNNER,
        "seed": BENCH_SEED,
        "script_sha256": expected_sha256,
        "required_runs": required,
        "runs": selected,
        "skipped_runs": skipped,
    }
    doc: dict[str, object] = {
        "schema": SCHEMA,
        "status": "ready" if ready else "insufficient",
        "source_branch": branch,
        "workflow": workflow,
        "repository": repository,
        "required_runs": required,
        "provenance": provenance,
    }
    if ready:
        for profile in PROFILES:
            doc[profile] = [
                run["profiles"][profile]["median_s"]  # type: ignore[index]
                for run in selected
            ]
    else:
        for profile in PROFILES:
            doc[profile] = []
        provenance["reason"] = reason or (
            f"found {len(validated)} usable successful {branch} runs, need {required}"
        )
    return doc


def _gh(args: Sequence[str]) -> bytes:
    """Run `gh` with argv (never a shell) and return stdout bytes."""
    try:
        completed = subprocess.run(["gh", *args], capture_output=True, check=False)
    except OSError as exc:
        raise BaselineError(f"cannot run gh: {exc}") from exc
    if completed.returncode != 0:
        lines = completed.stderr.decode("utf-8", "replace").strip().splitlines()
        detail = lines[-1][:300] if lines else ""
        raise BaselineError(f"gh api failed (exit {completed.returncode}): {detail}")
    return completed.stdout


def _get_json(repo: str, endpoint: str) -> dict[str, object]:
    raw = _gh(
        [
            "api",
            "-H",
            "Accept: application/vnd.github+json",
            f"/repos/{repo}{endpoint}",
        ]
    )
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BaselineError(f"GitHub API returned invalid JSON for {endpoint}: {exc}") from exc
    if not isinstance(data, dict):
        raise BaselineError(f"GitHub API {endpoint} did not return a JSON object")
    return data


def _artifact_for_run(repo: str, run_id: int, run_attempt: int) -> tuple[int, str]:
    data = _get_json(repo, f"/actions/runs/{run_id}/artifacts?per_page=100")
    artifacts = data.get("artifacts")
    if not isinstance(artifacts, list):
        raise BaselineError(f"run {run_id}: artifacts response has no list")
    expected_name = f"bench-results-{run_id}-{run_attempt}"
    matches = [
        item for item in artifacts if isinstance(item, dict) and item.get("name") == expected_name
    ]
    if not matches:
        raise BaselineError(f"run {run_id}: no {expected_name} artifact")
    artifact = matches[0]
    artifact_id = artifact.get("id")
    if not _is_positive_int(artifact_id):
        raise BaselineError(f"run {run_id}: artifact has no positive integer id")
    if artifact.get("expired") is not False:
        raise BaselineError(f"run {run_id}: artifact {expected_name} expired or unreadable")
    return artifact_id, expected_name


def resolve_baseline(
    *,
    repo: str,
    workflow: str = "bench.yml",
    branch: str = "main",
    expected_sha256: str | None = None,
    max_runs: int = 30,
    captured_at: str | None = None,
    required: int = REQUIRED_RUNS,
) -> dict[str, object]:
    """Read main-run artifacts via `gh api` and return the baseline document."""
    if not REPO_RE.fullmatch(repo):
        raise BaselineError(f"invalid repository {repo!r}; expected OWNER/NAME")
    if not NAME_RE.fullmatch(workflow):
        raise BaselineError(f"invalid workflow {workflow!r}")
    if not NAME_RE.fullmatch(branch):
        raise BaselineError(f"invalid branch {branch!r}")
    if max_runs < 1 or max_runs > 100:
        raise BaselineError(f"max_runs must be between 1 and 100, got {max_runs}")
    expected = expected_sha256 or generator_sha256()

    try:
        listing = _get_json(
            repo,
            f"/actions/workflows/{workflow}/runs"
            f"?branch={branch}&status=success&per_page={max_runs}",
        )
        raw_runs = listing.get("workflow_runs")
        if not isinstance(raw_runs, list):
            raise BaselineError("workflow runs response has no workflow_runs list")
    except BaselineError as exc:  # fail closed, but still write a diagnostic baseline
        return build_baseline(
            [],
            expected_sha256=expected,
            repository=repo,
            workflow=workflow,
            branch=branch,
            required=required,
            captured_at=captured_at,
            reason=f"listing workflow runs failed: {exc}",
        )

    candidates: list[dict[str, object]] = []
    for item in raw_runs:
        if not isinstance(item, dict):
            continue
        if item.get("conclusion") != "success" or item.get("status") != "completed":
            continue
        if item.get("head_branch") != branch:
            continue
        if item.get("event") not in MAIN_EVENTS:
            continue
        run_id = item.get("id")
        run_attempt = item.get("run_attempt")
        created_at = item.get("created_at")
        head_sha = item.get("head_sha")
        event = item.get("event")
        if (
            _is_positive_int(run_id)
            and _is_positive_int(run_attempt)
            and isinstance(created_at, str)
            and isinstance(head_sha, str)
            and isinstance(event, str)
        ):
            candidates.append(
                {
                    "run_id": run_id,
                    "run_attempt": run_attempt,
                    "created_at": created_at,
                    "head_sha": head_sha,
                    "event": event,
                }
            )
    candidates.sort(
        key=lambda item: (str(item["created_at"]), int(str(item["run_id"]))),
        reverse=True,
    )

    usable: list[dict[str, object]] = []
    skipped: list[dict[str, str]] = []
    for candidate in candidates[:max_runs]:
        run_id = int(str(candidate["run_id"]))
        run_attempt = int(str(candidate["run_attempt"]))
        try:
            artifact_id, artifact_name = _artifact_for_run(repo, run_id, run_attempt)
            archive = _gh(
                [
                    "api",
                    "-H",
                    "Accept: application/vnd.github+json",
                    f"/repos/{repo}/actions/artifacts/{artifact_id}/zip",
                ]
            )
            results = {
                profile: read_artifact_results(archive, profile, expected) for profile in PROFILES
            }
        except BaselineError as exc:
            skipped.append({"run_id": str(run_id), "reason": str(exc)})
            continue
        usable.append(
            {
                "run_id": run_id,
                "run_attempt": run_attempt,
                "head_sha": candidate["head_sha"],
                "event": candidate["event"],
                "created_at": candidate["created_at"],
                "artifact_id": artifact_id,
                "artifact_name": artifact_name,
                "results": results,
            }
        )
        if len(usable) >= required:
            break

    usable.reverse()  # oldest to newest
    return build_baseline(
        usable,
        expected_sha256=expected,
        repository=repo,
        workflow=workflow,
        branch=branch,
        skipped_runs=skipped,
        required=required,
        captured_at=captured_at,
    )


def write_baseline(doc: Mapping[str, object], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _resolve_summary(doc: Mapping[str, object], output: Path) -> str:
    status = doc.get("status")
    if status == "ready":
        b10k = doc.get("b10k")
        b500 = doc.get("b500")
        return f"bench-baseline: ready: {b10k} for b10k, {b500} for b500 -> {output}"
    provenance = doc.get("provenance")
    reason = provenance.get("reason") if isinstance(provenance, Mapping) else None
    return f"bench-baseline: insufficient: {reason or 'baseline not ready'} -> {output}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    resolve = sub.add_parser("resolve", help="resolve the last 5 successful main runs")
    resolve.add_argument("--repo", required=True, help="OWNER/NAME of the project repository")
    resolve.add_argument("--workflow", default="bench.yml")
    resolve.add_argument("--branch", default="main")
    resolve.add_argument("--output", type=Path, required=True)
    resolve.add_argument("--expected-sha256", default=None)
    resolve.add_argument("--max-runs", type=int, default=30)
    resolve.add_argument(
        "--allow-insufficient",
        action="store_true",
        help="exit 0 when fewer than 5 usable main runs exist (the document says insufficient)",
    )
    args = parser.parse_args(argv)
    if args.command != "resolve":
        parser.error(f"unknown command {args.command!r}")
    try:
        doc = resolve_baseline(
            repo=args.repo,
            workflow=args.workflow,
            branch=args.branch,
            expected_sha256=args.expected_sha256,
            max_runs=args.max_runs,
        )
        write_baseline(doc, args.output)
    except BaselineError as exc:
        print(f"bench-baseline: error: {exc}", file=sys.stderr)
        return 2
    message = _resolve_summary(doc, args.output)
    if doc.get("status") == "ready":
        print(message)
        return 0
    print(message, file=sys.stderr)
    return 0 if args.allow_insufficient else 1


if __name__ == "__main__":
    raise SystemExit(main())
