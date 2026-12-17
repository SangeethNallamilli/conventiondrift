"""Unit tests for the T-039 main-branch baseline capture and loader.

Covers scripts/ci/bench_baseline.py (artifact extraction, provenance validation,
last-5 successful main-run resolution, insufficient/API-error diagnostics), the
tests/bench/benchlib.py baseline loader, and the bench.yml wiring that keeps the
job non-blocking and record-only outside pull requests.
"""

from __future__ import annotations

import copy
import importlib.util
import io
import json
import sys
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol, cast

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "ci" / "bench_baseline.py"
_spec = importlib.util.spec_from_file_location("bench_baseline", SCRIPT)
assert _spec is not None and _spec.loader is not None
_module = importlib.util.module_from_spec(_spec)
sys.modules["bench_baseline"] = _module
_spec.loader.exec_module(_module)

BENCHLIB = REPO_ROOT / "tests" / "bench" / "benchlib.py"
_bench_spec = importlib.util.spec_from_file_location("benchlib_for_baseline_tests", BENCHLIB)
assert _bench_spec is not None and _bench_spec.loader is not None
_bench_module = importlib.util.module_from_spec(_bench_spec)
sys.modules["benchlib_for_baseline_tests"] = _bench_module
_bench_spec.loader.exec_module(_bench_module)
benchlib: Any = _bench_module


class _BaselineModule(Protocol):
    SCHEMA: str
    PROFILES: tuple[str, ...]
    REQUIRED_RUNS: int
    BENCH_SEED: int
    RESULT_FILES: dict[str, str]
    BaselineError: type[ValueError]

    def generator_sha256(self, repo_root: Path) -> str: ...

    def validate_result_doc(
        self, doc: object, profile: str, expected_sha256: str
    ) -> dict[str, object]: ...

    def read_artifact_results(
        self, artifact: bytes, profile: str, expected_sha256: str
    ) -> dict[str, object]: ...

    def build_baseline(
        self,
        runs: Sequence[Mapping[str, object]],
        *,
        expected_sha256: str,
        repository: str,
        workflow: str,
        branch: str,
        skipped_runs: Sequence[Mapping[str, str]] = ...,
        required: int = ...,
        captured_at: str | None = ...,
        reason: str | None = ...,
    ) -> dict[str, object]: ...

    def resolve_baseline(
        self,
        *,
        repo: str,
        workflow: str = ...,
        branch: str = ...,
        expected_sha256: str | None = ...,
        max_runs: int = ...,
        captured_at: str | None = ...,
        required: int = ...,
    ) -> dict[str, object]: ...

    def write_baseline(self, doc: Mapping[str, object], output: Path) -> None: ...

    def main(self, argv: list[str] | None = ...) -> int: ...

    def _gh(self, args: Sequence[str]) -> bytes: ...


bb: _BaselineModule = cast(_BaselineModule, _module)

HASH = "a" * 64
CHECKOUT_SHA = "c" * 40
STAGE_NAMES = ("startup", "discover", "head-analyze", "base-analyze", "history", "report")
CAPTURED = "2026-12-16T00:00:00Z"


def _stages(value: float = 0.1) -> list[dict[str, float]]:
    return [{name: value for name in STAGE_NAMES} for _ in range(bb.REQUIRED_RUNS)]


def _result_doc(
    profile: str = "b10k",
    *,
    median: float = 2.0,
    walls: list[float] | None = None,
    seed: object = bb.BENCH_SEED,
    sha: object = HASH,
    benchmarked_commit: object = CHECKOUT_SHA,
    head_ref: object = "bench-pr",
    stages: object = None,
    refs: object = None,
) -> dict[str, object]:
    wall_values = list(walls) if walls is not None else [median] * bb.REQUIRED_RUNS
    median_value = round(statistics_median(wall_values), 3)
    return {
        "profile": profile,
        "head_ref": head_ref,
        "seed": seed,
        "script_sha256": sha,
        "benchmarked_commit": benchmarked_commit,
        "refs": {"main": "0" * 40} if refs is None else refs,
        "wall_s": wall_values,
        "median_s": median_value,
        "stages": _stages() if stages is None else stages,
    }


def statistics_median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[middle])
    return (ordered[middle - 1] + ordered[middle]) / 2


def _run_doc(
    run_id: int,
    *,
    b10k: dict[str, object] | None = None,
    b500: dict[str, object] | None = None,
    run_attempt: int = 1,
    head_sha: str | None = None,
    event: str = "schedule",
    created_at: str | None = None,
    artifact_id: int | None = None,
    artifact_name: str | None = None,
) -> dict[str, object]:
    return {
        "run_id": run_id,
        "run_attempt": run_attempt,
        "head_sha": head_sha or f"{run_id:040d}",
        "event": event,
        "created_at": created_at or f"2026-12-{10 + (run_id % 10):02d}T09:17:00Z",
        "artifact_id": artifact_id or 5000 + run_id,
        "artifact_name": artifact_name or f"bench-results-{run_id}-{run_attempt}",
        "results": {
            "b10k": b10k if b10k is not None else _result_doc("b10k", median=2.0),
            "b500": b500 if b500 is not None else _result_doc("b500", median=1.0),
        },
    }


def _zip(entries: Mapping[str, object]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in entries.items():
            text = content if isinstance(content, str) else json.dumps(content)
            archive.writestr(name, text)
    return buffer.getvalue()


def _build(runs: Sequence[Mapping[str, object]], **overrides: Any) -> dict[str, object]:
    kwargs: dict[str, Any] = {
        "expected_sha256": HASH,
        "repository": "example/repo",
        "workflow": "bench.yml",
        "branch": "main",
        "captured_at": CAPTURED,
    }
    kwargs.update(overrides)
    return bb.build_baseline(runs, **kwargs)


def _provenance(doc: Mapping[str, object]) -> dict[str, object]:
    provenance = doc["provenance"]
    assert isinstance(provenance, dict)
    return provenance


# --- provenance validation ----------------------------------------------------


def test_generator_sha256_matches_the_committed_generator() -> None:
    digest = bb.generator_sha256(REPO_ROOT)
    assert len(digest) == 64 and set(digest) <= set("0123456789abcdef")
    assert digest == benchlib.generator_sha256()


def test_build_baseline_ready_records_medians_and_provenance() -> None:
    runs = [
        _run_doc(
            100 + index,
            b10k=_result_doc("b10k", median=2.0 + index * 0.1),
            b500=_result_doc("b500", median=1.0 + index * 0.05),
        )
        for index in range(5)
    ]
    doc = _build(runs, skipped_runs=[{"run_id": "99", "reason": "no artifact"}])
    assert doc["schema"] == bb.SCHEMA
    assert doc["status"] == "ready"
    assert doc["source_branch"] == "main"
    assert doc["workflow"] == "bench.yml"
    assert doc["repository"] == "example/repo"
    assert doc["required_runs"] == 5
    assert doc["b10k"] == [2.0, 2.1, 2.2, 2.3, 2.4]
    assert doc["b500"] == [1.0, 1.05, 1.1, 1.15, 1.2]
    provenance = _provenance(doc)
    assert provenance["captured_at"] == CAPTURED
    assert provenance["runner"] == "ubuntu-24.04"
    assert provenance["seed"] == bb.BENCH_SEED
    assert provenance["script_sha256"] == HASH
    assert provenance["required_runs"] == 5
    assert provenance["skipped_runs"] == [{"run_id": "99", "reason": "no artifact"}]
    assert "reason" not in provenance
    recorded = provenance["runs"]
    assert isinstance(recorded, list)
    assert [run["run_id"] for run in recorded] == [100, 101, 102, 103, 104]
    first = recorded[0]
    assert first["run_attempt"] == 1
    assert first["head_sha"] == f"{100:040d}"
    assert first["event"] == "schedule"
    assert first["artifact_id"] == 5100
    assert first["artifact_name"] == "bench-results-100-1"
    assert first["benchmarked_commit"] == CHECKOUT_SHA
    profiles = first["profiles"]
    assert isinstance(profiles, dict)
    b10k_entry = profiles["b10k"]
    assert isinstance(b10k_entry, dict)
    assert b10k_entry["file"] == "results-1/b10k-bench-pr.json"
    assert b10k_entry["median_s"] == 2.0
    assert b10k_entry["wall_s"] == [2.0] * 5
    assert b10k_entry["seed"] == bb.BENCH_SEED
    assert b10k_entry["script_sha256"] == HASH
    assert b10k_entry["benchmarked_commit"] == CHECKOUT_SHA
    assert b10k_entry["refs"] == {"main": "0" * 40}
    assert len(b10k_entry["stages"]) == 5
    b500_entry = profiles["b500"]
    assert isinstance(b500_entry, dict)
    assert b500_entry["median_s"] == 1.0
    assert b500_entry["wall_s"] == [1.0] * 5


def test_build_baseline_keeps_only_the_last_five_runs_in_order() -> None:
    runs = [_run_doc(100 + i, b10k=_result_doc("b10k", median=2.0 + i)) for i in range(6)]
    doc = _build(runs)
    assert doc["b10k"] == [3.0, 4.0, 5.0, 6.0, 7.0]
    recorded = _provenance(doc)["runs"]
    assert isinstance(recorded, list)
    assert [run["run_id"] for run in recorded] == [101, 102, 103, 104, 105]


def test_build_baseline_insufficient_is_fail_closed_with_reason() -> None:
    runs = [_run_doc(100 + i, b10k=_result_doc("b10k", median=2.0 + i)) for i in range(4)]
    doc = _build(runs)
    assert doc["status"] == "insufficient"
    assert doc["b10k"] == []
    assert doc["b500"] == []
    provenance = _provenance(doc)
    assert provenance["runs"] == []
    assert provenance["reason"] == "found 4 usable successful main runs, need 5"
    custom = _build(runs, reason="listing workflow runs failed: boom")
    assert _provenance(custom)["reason"] == "listing workflow runs failed: boom"


def test_build_baseline_rejects_disagreeing_profile_commits() -> None:
    run = _run_doc(
        100,
        b10k=_result_doc("b10k", benchmarked_commit="c" * 40),
        b500=_result_doc("b500", benchmarked_commit="d" * 40),
    )
    with pytest.raises(ValueError, match="benchmarked_commit"):
        _build([run])


def test_write_results_records_benchmarked_commit_from_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CD_BENCH_RESULTS", str(tmp_path))
    monkeypatch.setenv("CD_BENCH_COMMIT", CHECKOUT_SHA)
    manifest = {
        "seed": bb.BENCH_SEED,
        "script_sha256": HASH,
        "composition": {"refs": {"main": "0" * 40}},
    }
    runs = [benchlib.Run(1.0 + index * 0.1, 0, {}, None, "") for index in range(5)]
    benchlib.write_results("b10k", "bench-pr", manifest, runs)
    recorded = json.loads((tmp_path / "b10k-bench-pr.json").read_text(encoding="utf-8"))
    assert recorded["benchmarked_commit"] == CHECKOUT_SHA
    monkeypatch.delenv("CD_BENCH_COMMIT")
    benchlib.write_results("b10k", "bench-pr", manifest, runs)
    missing = json.loads((tmp_path / "b10k-bench-pr.json").read_text(encoding="utf-8"))
    assert missing["benchmarked_commit"] == ""


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("seed", 1, "seed"),
        ("seed", True, "seed"),
        ("sha", "b" * 64, "script_sha256"),
        ("head_ref", "bench-pr-5000", "head_ref"),
        ("profile", "b500", "profile"),
        ("refs", {}, "refs"),
        ("refs", [], "refs"),
        ("benchmarked_commit", None, "benchmarked_commit"),
        ("benchmarked_commit", "", "benchmarked_commit"),
        ("benchmarked_commit", "C" * 40, "benchmarked_commit"),
        ("benchmarked_commit", "c" * 39, "benchmarked_commit"),
        ("benchmarked_commit", "g" * 40, "benchmarked_commit"),
    ],
)
def test_validate_result_doc_rejects_provenance_mismatches(
    field: str, value: object, match: str
) -> None:
    doc = _result_doc("b10k")
    key = "script_sha256" if field == "sha" else field
    doc[key] = value
    with pytest.raises(ValueError, match=match):
        bb.validate_result_doc(doc, "b10k", HASH)


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        ("not-object", "JSON object"),
        ("three-walls", "wall_s"),
        ("five-walls-zero", "wall_s values"),
        ("negative-wall", "wall_s values"),
        ("bool-wall", "wall_s values"),
        ("median-mismatch", "median_s"),
        ("zero-median", "median_s"),
        ("four-stages", "stages"),
        ("missing-stage", "stages"),
        ("extra-stage", "stages"),
        ("negative-stage", "stages"),
        ("bool-stage", "stages"),
    ],
)
def test_validate_result_doc_rejects_incomplete_or_inconsistent_results(
    mutate: str, match: str
) -> None:
    doc: object = _result_doc("b10k")
    assert isinstance(doc, dict)
    bad = copy.deepcopy(doc)
    if mutate == "not-object":
        doc = []
    elif mutate == "three-walls":
        bad["wall_s"] = [1.0, 2.0, 3.0]
    elif mutate == "five-walls-zero":
        bad["wall_s"] = [1.0, 1.0, 0.0, 1.0, 1.0]
        bad["median_s"] = 1.0
    elif mutate == "negative-wall":
        bad["wall_s"] = [1.0, 1.0, -1.0, 1.0, 1.0]
    elif mutate == "bool-wall":
        bad["wall_s"] = [1.0, True, 1.0, 1.0, 1.0]
    elif mutate == "median-mismatch":
        bad["median_s"] = 9.0
    elif mutate == "zero-median":
        bad["median_s"] = 0
    elif mutate == "four-stages":
        bad["stages"] = _stages()[:4]
    elif mutate == "missing-stage":
        bad["stages"] = [{"startup": 0.1}] * 5
    elif mutate == "extra-stage":
        stage = {name: 0.1 for name in STAGE_NAMES}
        stage["upload"] = 0.1
        bad["stages"] = [stage] * 5
    elif mutate == "negative-stage":
        stages = _stages()
        stages[2]["history"] = -0.1
        bad["stages"] = stages
    elif mutate == "bool-stage":
        stages = _stages()
        stages[0]["startup"] = True
        bad["stages"] = stages
    else:  # pragma: no cover - guards the parametrization
        raise AssertionError(mutate)
    with pytest.raises(ValueError, match=match):
        bb.validate_result_doc(doc if mutate == "not-object" else bad, "b10k", HASH)


def test_validate_result_doc_accepts_median_with_rounding_noise() -> None:
    # write_results rounds wall_s to 3 decimals but computes median_s from
    # unrounded wall clocks; a 0.0005 difference must still be accepted.
    doc = _result_doc("b10k", walls=[1.0004, 1.0004, 1.0004, 1.0004, 1.0005])
    doc["median_s"] = 1.001
    bb.validate_result_doc(doc, "b10k", HASH)


# --- artifact zip extraction --------------------------------------------------


def test_read_artifact_results_extracts_root_and_prefixed_members() -> None:
    b10k = _result_doc("b10k", median=3.0)
    for name in ("results-1/b10k-bench-pr.json", "artifact/results-1/b10k-bench-pr.json"):
        result = bb.read_artifact_results(_zip({name: b10k}), "b10k", HASH)
        assert result == b10k


@pytest.mark.parametrize(
    ("payload", "profile", "match"),
    [
        (b"not a zip", "b10k", "valid zip"),
        (_zip({"results-1/b500-bench-pr.json": {}}), "b10k", "has no"),
        (
            _zip(
                {
                    "a/results-1/b10k-bench-pr.json": {},
                    "b/results-1/b10k-bench-pr.json": {},
                }
            ),
            "b10k",
            "ambiguous",
        ),
        (_zip({"results-1/b10k-bench-pr.json": "not json"}), "b10k", "valid JSON"),
        (_zip({"results-1/b10k-bench-pr.json": {"padding": "x" * 300_000}}), "b10k", "too large"),
        (_zip({"results-1/b10k-bench-pr.json": _result_doc("b10k")}), "nope", "unknown profile"),
    ],
)
def test_read_artifact_results_rejects_bad_archives(
    payload: bytes, profile: str, match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        bb.read_artifact_results(payload, profile, HASH)


# --- resolving via the GitHub API (fake gh) ----------------------------------


def _api_run(
    run_id: int,
    *,
    attempt: int = 1,
    branch: str = "main",
    event: str = "schedule",
    conclusion: str = "success",
    status: str = "completed",
    created_at: str | None = None,
) -> dict[str, object]:
    return {
        "id": run_id,
        "run_attempt": attempt,
        "head_branch": branch,
        "head_sha": f"{run_id:040d}",
        "event": event,
        "status": status,
        "conclusion": conclusion,
        "created_at": created_at or f"2026-12-{10 + (run_id % 10):02d}T09:17:00Z",
    }


def _install_fake_gh(
    monkeypatch: pytest.MonkeyPatch,
    *,
    runs: Sequence[Mapping[str, object]],
    artifacts: Mapping[int, Sequence[Mapping[str, object]]] | None = None,
    zips: Mapping[int, bytes] | None = None,
    zip_error: object | None = None,
    list_error: str | None = None,
) -> list[list[str]]:
    calls: list[list[str]] = []
    artifacts = artifacts or {}
    zips = zips or {}

    def fake_gh(args: Sequence[str]) -> bytes:
        calls.append(list(args))
        endpoint = str(args[-1])
        if list_error is not None and "/workflows/" in endpoint:
            raise bb.BaselineError(list_error)
        if "/workflows/" in endpoint and endpoint.split("?")[0].endswith("/runs"):
            return json.dumps({"workflow_runs": list(runs)}).encode("utf-8")
        if "/actions/runs/" in endpoint and "/artifacts" in endpoint:
            run_id = int(endpoint.split("/actions/runs/")[1].split("/")[0])
            return json.dumps({"artifacts": list(artifacts.get(run_id, []))}).encode("utf-8")
        if "/actions/artifacts/" in endpoint and endpoint.endswith("/zip"):
            if zip_error is not None:
                raise bb.BaselineError(str(zip_error))
            artifact_id = int(endpoint.split("/actions/artifacts/")[1].split("/")[0])
            if artifact_id not in zips:
                raise bb.BaselineError(f"no fake zip for artifact {artifact_id}")
            return zips[artifact_id]
        raise AssertionError(f"unexpected gh call: {args!r}")

    monkeypatch.setattr(bb, "_gh", fake_gh)
    return calls


def _fake_history(
    run_ids: Sequence[int],
) -> tuple[list[dict[str, object]], dict[int, list[dict[str, object]]], dict[int, bytes]]:
    runs = [
        _api_run(run_id, created_at=f"2026-12-{10 + index:02d}T09:17:00Z")
        for index, run_id in enumerate(run_ids)
    ]
    artifacts: dict[int, list[dict[str, object]]] = {}
    zips: dict[int, bytes] = {}
    for index, run_id in enumerate(run_ids):
        artifact_id = 7000 + index
        artifacts[run_id] = [
            {"id": artifact_id, "name": f"bench-results-{run_id}-1", "expired": False}
        ]
        zips[artifact_id] = _zip(
            {
                "results-1/b10k-bench-pr.json": _result_doc("b10k", median=2.0 + index * 0.1),
                "results-1/b500-bench-pr.json": _result_doc("b500", median=1.0 + index * 0.1),
            }
        )
    return runs, artifacts, zips


def test_resolve_fetches_last_five_successful_main_runs_and_writes_baseline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_ids = [100, 101, 102, 103, 104]
    runs, artifacts, zips = _fake_history(run_ids)
    # GitHub lists newest first; the resolver sorts and emits oldest first.
    calls = _install_fake_gh(monkeypatch, runs=list(reversed(runs)), artifacts=artifacts, zips=zips)
    doc = bb.resolve_baseline(
        repo="example/repo",
        workflow="bench.yml",
        branch="main",
        expected_sha256=HASH,
        captured_at=CAPTURED,
    )
    assert doc["status"] == "ready"
    assert doc["b10k"] == [2.0, 2.1, 2.2, 2.3, 2.4]
    assert doc["b500"] == [1.0, 1.1, 1.2, 1.3, 1.4]
    recorded = _provenance(doc)["runs"]
    assert isinstance(recorded, list)
    assert [run["run_id"] for run in recorded] == run_ids
    assert [run["created_at"] for run in recorded] == sorted(run["created_at"] for run in recorded)
    assert recorded[0]["benchmarked_commit"] == CHECKOUT_SHA
    assert recorded[0]["head_sha"] != recorded[0]["benchmarked_commit"]
    assert recorded[0]["profiles"]["b10k"]["benchmarked_commit"] == CHECKOUT_SHA
    assert _provenance(doc)["skipped_runs"] == []
    listing = calls[0][-1]
    assert "/repos/example/repo/actions/workflows/bench.yml/runs" in listing
    assert "branch=main" in listing and "status=success" in listing and "per_page=30" in listing
    assert all(call[0] == "api" for call in calls)
    assert all("--method" not in call and "-X" not in call for call in calls)


def test_resolve_skips_newer_runs_missing_artifacts_or_bad_provenance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_ids = list(range(100, 107))
    runs, artifacts, zips = _fake_history(run_ids)
    # 106 is run_attempt 2 but only attempt 1's artifact exists.
    runs[-1]["run_attempt"] = 2
    artifacts[106] = [{"id": 9999, "name": "bench-results-106-1", "expired": False}]
    # 105 has a result from a different generator script hash.
    artifacts[105] = [{"id": 7006, "name": "bench-results-105-1", "expired": False}]
    zips[7006] = _zip(
        {
            "results-1/b10k-bench-pr.json": _result_doc("b10k", sha="b" * 64),
            "results-1/b500-bench-pr.json": _result_doc("b500"),
        }
    )
    _install_fake_gh(monkeypatch, runs=list(reversed(runs)), artifacts=artifacts, zips=zips)
    doc = bb.resolve_baseline(
        repo="example/repo",
        branch="main",
        expected_sha256=HASH,
        captured_at=CAPTURED,
    )
    assert doc["status"] == "ready"
    assert doc["b10k"] == [2.0, 2.1, 2.2, 2.3, 2.4]
    recorded = _provenance(doc)["runs"]
    assert isinstance(recorded, list)
    assert [run["run_id"] for run in recorded] == [100, 101, 102, 103, 104]
    skipped = _provenance(doc)["skipped_runs"]
    assert isinstance(skipped, list)
    assert [item["run_id"] for item in skipped] == ["106", "105"]
    assert "bench-results-106-2" in skipped[0]["reason"]
    assert "script_sha256" in skipped[1]["reason"]


def test_resolve_ignores_non_success_non_main_and_non_workflow_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_ids = [100, 101, 102, 103, 104]
    runs, artifacts, zips = _fake_history(run_ids)
    extra = [
        _api_run(200, branch="release/develop"),
        _api_run(201, conclusion="failure"),
        _api_run(202, status="in_progress"),
        _api_run(203, event="pull_request"),
        _api_run(204, event="push"),
    ]
    calls = _install_fake_gh(
        monkeypatch, runs=list(reversed([*runs, *extra])), artifacts=artifacts, zips=zips
    )
    doc = bb.resolve_baseline(
        repo="example/repo", branch="main", expected_sha256=HASH, captured_at=CAPTURED
    )
    assert doc["status"] == "ready"
    recorded = _provenance(doc)["runs"]
    assert isinstance(recorded, list)
    assert [run["run_id"] for run in recorded] == run_ids
    assert _provenance(doc)["skipped_runs"] == []
    assert not any("/actions/runs/200/" in call[-1] for call in calls)
    assert not any("/actions/runs/201/" in call[-1] for call in calls)
    assert not any("/actions/runs/202/" in call[-1] for call in calls)
    assert not any("/actions/runs/203/" in call[-1] for call in calls)
    assert not any("/actions/runs/204/" in call[-1] for call in calls)


def test_resolve_skips_expired_artifacts_and_zip_download_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_ids = list(range(100, 107))
    runs, artifacts, zips = _fake_history(run_ids)
    artifacts[106] = [{"id": 7006, "name": "bench-results-106-1", "expired": True}]
    _install_fake_gh(
        monkeypatch,
        runs=list(reversed(runs)),
        artifacts=artifacts,
        zips=zips,
        zip_error="download failed",
    )
    doc = bb.resolve_baseline(
        repo="example/repo", branch="main", expected_sha256=HASH, captured_at=CAPTURED
    )
    assert doc["status"] == "insufficient"
    skipped = _provenance(doc)["skipped_runs"]
    assert isinstance(skipped, list)
    assert [item["run_id"] for item in skipped] == ["106", "105", "104", "103", "102", "101", "100"]
    assert "expired" in skipped[0]["reason"]
    assert "download failed" in skipped[1]["reason"]


def test_resolve_insufficient_cli_exit_codes_and_document(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    run_ids = [100, 101]
    runs, artifacts, zips = _fake_history(run_ids)
    _install_fake_gh(monkeypatch, runs=list(reversed(runs)), artifacts=artifacts, zips=zips)
    output = tmp_path / "nested" / "baseline.json"
    args = [
        "resolve",
        "--repo",
        "example/repo",
        "--workflow",
        "bench.yml",
        "--branch",
        "main",
        "--output",
        str(output),
        "--expected-sha256",
        HASH,
    ]
    assert bb.main([*args, "--allow-insufficient"]) == 0
    doc = json.loads(output.read_text(encoding="utf-8"))
    assert doc["status"] == "insufficient"
    assert doc["b10k"] == [] and doc["b500"] == []
    assert _provenance(doc)["reason"] == "found 2 usable successful main runs, need 5"
    output.unlink()
    assert bb.main(args) == 1
    assert json.loads(output.read_text(encoding="utf-8"))["status"] == "insufficient"


def test_resolve_api_error_writes_diagnostic_baseline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_fake_gh(monkeypatch, runs=[], list_error="rate limited")
    doc = bb.resolve_baseline(
        repo="example/repo", branch="main", expected_sha256=HASH, captured_at=CAPTURED
    )
    assert doc["status"] == "insufficient"
    assert _provenance(doc)["reason"] == "listing workflow runs failed: rate limited"
    output = tmp_path / "baseline.json"
    assert (
        bb.main(
            [
                "resolve",
                "--repo",
                "example/repo",
                "--output",
                str(output),
                "--expected-sha256",
                HASH,
                "--allow-insufficient",
            ]
        )
        == 0
    )
    written = json.loads(output.read_text(encoding="utf-8"))
    reason = _provenance(written)["reason"]
    assert isinstance(reason, str)
    assert "listing workflow runs failed: rate limited" in reason


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"repo": "not-a-repo"}, "invalid repository"),
        ({"repo": "example/repo", "workflow": "../x"}, "invalid workflow"),
        ({"repo": "example/repo", "branch": "main x"}, "invalid branch"),
        ({"repo": "example/repo", "max_runs": 0}, "max_runs"),
        ({"repo": "example/repo", "max_runs": 101}, "max_runs"),
    ],
)
def test_resolve_rejects_invalid_inputs(kwargs: dict[str, object], match: str) -> None:
    max_runs = kwargs.get("max_runs", 30)
    assert isinstance(max_runs, int)
    with pytest.raises(ValueError, match=match):
        bb.resolve_baseline(
            repo=str(kwargs.get("repo", "example/repo")),
            workflow=str(kwargs.get("workflow", "bench.yml")),
            branch=str(kwargs.get("branch", "main")),
            max_runs=max_runs,
        )


# --- benchlib baseline loader -------------------------------------------------


def test_load_baseline_accepts_ready_document_and_legacy_mapping(tmp_path: Path) -> None:
    ready = _build([_run_doc(100 + i, b10k=_result_doc("b10k", median=2.0 + i)) for i in range(5)])
    ready_path = tmp_path / "ready.json"
    ready_path.write_text(json.dumps(ready), encoding="utf-8")
    assert benchlib.load_baseline(ready_path, "b10k") == [2.0, 3.0, 4.0, 5.0, 6.0]
    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps({"b10k": [1, 2, 3, 4, 5], "b500": [0.5] * 5}))
    assert benchlib.load_baseline(legacy, "b10k") == [1.0, 2.0, 3.0, 4.0, 5.0]
    assert benchlib.load_baseline(legacy, "b500") == [0.5] * 5


def test_load_baseline_rejects_insufficient_and_malformed_documents(tmp_path: Path) -> None:
    insufficient = _build([_run_doc(100)])
    bad_docs: list[object] = [
        insufficient,
        {"schema": bb.SCHEMA, "status": "ready", "b10k": [1.0] * 4},
        {"schema": bb.SCHEMA, "status": "ready", "b10k": [1.0] * 4 + [0.0]},
        {"schema": bb.SCHEMA, "status": "ready", "b10k": [1.0] * 4 + [True]},
        {"schema": bb.SCHEMA, "status": "ready", "b10k": "nope"},
        {"b500": [1.0] * 5},
        [],
    ]
    for index, doc in enumerate(bad_docs):
        path = tmp_path / f"bad-{index}.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        with pytest.raises(benchlib.BaselineError):
            benchlib.load_baseline(path, "b10k")
    with pytest.raises(benchlib.BaselineError, match="not ready"):
        benchlib.load_baseline(tmp_path / "bad-0.json", "b10k")
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{not json", encoding="utf-8")
    with pytest.raises(benchlib.BaselineError, match="not valid JSON"):
        benchlib.load_baseline(invalid, "b10k")
    with pytest.raises(benchlib.BaselineError, match="cannot read"):
        benchlib.load_baseline(tmp_path / "missing.json", "b10k")


def test_baseline_medians_feed_the_existing_regression_verdict() -> None:
    medians = [100.0, 100.0, 100.0, 100.0, 10.0, 10.0, 10.0, 10.0, 10.0]
    doc = {"schema": bb.SCHEMA, "status": "ready", "b10k": medians, "b500": [5.0] * 5}
    ok, why = benchlib.regression_verdict([12.0] * 5, benchlib.baseline_medians(doc, "b10k"))
    assert ok, why
    assert "main median 10.000s" in why
    ok, why = benchlib.regression_verdict([12.01] * 5, benchlib.baseline_medians(doc, "b10k"))
    assert not ok
    assert "1.201x (limit 1.20x)" in why


# --- workflow wiring ----------------------------------------------------------


def test_bench_workflow_resolves_baseline_and_records_main_runs() -> None:
    import conventiondrift._vendor.yaml as vendored_yaml

    text = (REPO_ROOT / ".github" / "workflows" / "bench.yml").read_text(encoding="utf-8")
    ci_text = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "scripts/ci/bench_baseline.py" in text
    assert "pull_request_target:" not in text and "workflow_run:" not in text
    parsed = vendored_yaml.safe_load(text)
    assert isinstance(parsed, dict)
    job = parsed["jobs"]["bench"]
    assert job["permissions"] == {"contents": "read", "actions": "read"}
    steps = {step.get("name", ""): step for step in job["steps"]}
    resolve = next(step for name, step in steps.items() if name.startswith("Resolve main-branch"))
    assert resolve["if"] == "github.event_name == 'pull_request'"
    assert "scripts/ci/bench_baseline.py resolve" in resolve["run"]
    assert "--allow-insufficient" in resolve["run"]
    bench = next(step for name, step in steps.items() if name.startswith("Benchmarks"))
    env = bench["env"]
    assert "github.event_name == 'pull_request'" in env["CD_BENCH_BASELINE"]
    assert "github.event_name != 'pull_request'" in env["CD_BENCH_RECORD_ONLY"]
    assert "scripts/ci/run_bench.py" in bench["run"]
    # The bench job stays outside the required ci aggregate.
    ci = vendored_yaml.safe_load(ci_text)
    assert isinstance(ci, dict)
    assert "bench" not in ci["jobs"]
    aggregate = ci["jobs"]["ci"]
    assert "bench" not in aggregate.get("needs", [])
