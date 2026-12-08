"""Tests for scripts/ci/check_fast_stage_budget.py (CON-16 fast-stage budget).

The module is loaded by path and driven through ``main(argv)`` against tmp_path payloads,
the same shape tests/release/test_traceability_tool.py uses. Every case asserts the exact
message text, not only the exit code: a rule that is silently dropped must fail a test,
not just change a number.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ci" / "check_fast_stage_budget.py"
_spec = importlib.util.spec_from_file_location("check_fast_stage_budget", SCRIPT)
assert _spec and _spec.loader
fast_stage = importlib.util.module_from_spec(_spec)
sys.modules["check_fast_stage_budget"] = fast_stage
_spec.loader.exec_module(fast_stage)

START = datetime(2026, 12, 7, 10, 0, 0)


def _job(name: str, seconds: float | None, *, conclusion: str = "success") -> dict[str, Any]:
    """One job dict; ``seconds`` of None leaves the timings empty."""
    job: dict[str, Any] = {"name": name, "conclusion": conclusion}
    if seconds is None:
        job["started_at"] = ""
        job["completed_at"] = ""
        return job
    job["started_at"] = START.isoformat().replace("+00:00", "Z")
    job["completed_at"] = (START + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")
    return job


def _job_at(name: str, offset: float, seconds: float) -> dict[str, Any]:
    """One job dict that starts ``offset`` seconds after START and lasts ``seconds``."""
    begin = START + timedelta(seconds=offset)
    return {
        "name": name,
        "conclusion": "success",
        "started_at": begin.isoformat().replace("+00:00", "Z"),
        "completed_at": (begin + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z"),
    }


def _write(tmp_path: Path, payload: object) -> Path:
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _run(capsys: pytest.CaptureFixture[str], path: Path, *extra: str) -> tuple[int, str, str]:
    code = fast_stage.main(["--jobs-json", str(path), *extra])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_pass_when_all_fast_jobs_within_budget(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(
        tmp_path,
        {
            "jobs": [
                _job("lint", 13.4),
                _job("dco", 11),
                _job("action-e2e (ubuntu-latest)", 11),
                _job("test (ubuntu-latest, 3.11)", 643),
            ]
        },
    )

    code, out, err = _run(capsys, path)

    assert code == 0, err
    assert "   13.4s lint" in out
    assert "   11.0s dco" in out
    assert out.splitlines()[-1] == (
        "fast-stage budget 300 s: ok (3 jobs, max job 13.4 s, stage span 13.4 s)"
    )
    assert err == ""


def test_fail_when_a_fast_job_exceeds_budget(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(tmp_path, [_job("lint", 301)])

    code, _out, err = _run(capsys, path)

    assert code == 1
    assert "lint: 301 s exceeds 300 s budget" in err


def test_fail_when_a_fast_job_has_no_timing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(tmp_path, [_job("types", None)])

    code, _out, err = _run(capsys, path)

    assert code == 1
    assert "types: no timing available" in err


def test_skipped_job_is_ignored(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _write(
        tmp_path,
        [_job("lint", None, conclusion="skipped"), _job("build", 9)],
    )

    code, out, err = _run(capsys, path)

    assert code == 0, err
    assert "lint" not in out
    assert out.splitlines()[-1] == (
        "fast-stage budget 300 s: ok (1 jobs, max job 9.0 s, stage span 9.0 s)"
    )


def test_fail_when_payload_has_no_fast_stage_jobs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(tmp_path, {"jobs": [_job("test (ubuntu-latest, 3.11)", 643)]})

    code, out, err = _run(capsys, path)

    assert code == 1
    assert err.strip() == "no fast-stage jobs found in payload"
    assert out == ""


def test_accepts_concatenated_pages(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    first = json.dumps([_job("lint", 13)])
    second = json.dumps({"jobs": [_job("dco", 11)]})
    path = tmp_path / "jobs.json"
    path.write_text(first + "\n" + second, encoding="utf-8")

    code, out, err = _run(capsys, path)

    assert code == 0, err
    assert "   13.0s lint" in out
    assert "   11.0s dco" in out
    assert out.splitlines()[-1] == (
        "fast-stage budget 300 s: ok (2 jobs, max job 13.0 s, stage span 13.0 s)"
    )


def test_fail_when_stage_span_exceeds_budget(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Each job is well inside the budget, but the stage as a whole starts at 0 s and ends at
    # 410 s: gate 5 is about the stage, so this must fail.
    path = _write(tmp_path, [_job_at("lint", 0, 10), _job_at("dco", 400, 10)])

    code, _out, err = _run(capsys, path)

    assert code == 1
    assert "stage span 410 s exceeds 300 s budget" in err


def test_stage_span_passes_when_jobs_run_in_parallel(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(tmp_path, [_job_at("lint", 0, 10), _job_at("dco", 5, 10)])

    code, out, err = _run(capsys, path)

    assert code == 0, err
    assert out.splitlines()[-1] == (
        "fast-stage budget 300 s: ok (2 jobs, max job 10.0 s, stage span 15.0 s)"
    )


def test_usage_error_on_bad_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "jobs.json"
    path.write_text("{not json", encoding="utf-8")

    code, _out, err = _run(capsys, path)

    assert code == 2
    assert err.startswith("error: invalid JSON")


def test_usage_error_on_missing_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _out, err = _run(capsys, tmp_path / "absent.json")

    assert code == 2
    assert err.startswith("error: cannot read")
