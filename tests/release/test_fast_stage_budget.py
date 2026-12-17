"""Tests for scripts/ci/check_fast_stage_budget.py (CON-16, CON-95 fast-stage budget).

The module is loaded by path and driven through ``main(argv)`` against tmp_path payloads,
the same shape tests/release/test_traceability_tool.py uses. Every case asserts the exact
message text, not only the exit code: a rule that is silently dropped must fail a test,
not just change a number.

CON-95: timings come from budgeted work steps inside each fast job, not the whole job's
``started_at`` -> ``completed_at`` span. Setup actions, tool/binary downloads and
dependency installs are excluded, so a 347 s stalled setup with 3 s of real work passes.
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
WORK_STEP = "Lint action pins and forbidden triggers"
SETUP_STEP = "Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"


def _utc(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _step(
    name: str,
    offset: float,
    seconds: float,
    *,
    conclusion: str = "success",
    started_at: str | None = None,
    completed_at: str | None = None,
) -> dict[str, Any]:
    begin = START + timedelta(seconds=offset)
    end = begin + timedelta(seconds=seconds)
    return {
        "name": name,
        "conclusion": conclusion,
        "started_at": _utc(begin) if started_at is None else started_at,
        "completed_at": _utc(end) if completed_at is None else completed_at,
    }


def _job(
    name: str,
    seconds: float | None,
    *,
    conclusion: str = "success",
    setup_seconds: float = 2.0,
) -> dict[str, Any]:
    """One job starting at START with setup then one budgeted work step."""
    steps = [_step(SETUP_STEP, 0, setup_seconds)]
    if seconds is None:
        steps.append(
            {
                "name": WORK_STEP,
                "conclusion": conclusion,
                "started_at": "",
                "completed_at": "",
            }
        )
        total = setup_seconds
    else:
        steps.append(_step(WORK_STEP, setup_seconds, seconds, conclusion=conclusion))
        total = setup_seconds + seconds
    return {
        "name": name,
        "conclusion": conclusion,
        "started_at": _utc(START),
        "completed_at": _utc(START + timedelta(seconds=total)),
        "steps": steps,
    }


def _job_at(name: str, offset: float, seconds: float) -> dict[str, Any]:
    """One job whose whole life is one budgeted step starting ``offset`` seconds after START."""
    begin = START + timedelta(seconds=offset)
    return {
        "name": name,
        "conclusion": "success",
        "started_at": _utc(begin),
        "completed_at": _utc(begin + timedelta(seconds=seconds)),
        "steps": [_step(WORK_STEP, offset, seconds)],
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


def test_fail_when_a_fast_job_budgeted_step_has_no_timing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(tmp_path, [_job("types", None)])

    code, _out, err = _run(capsys, path)

    assert code == 1
    assert (
        "types: budgeted step 'Lint action pins and forbidden triggers': no timing available" in err
    )


def test_fail_when_a_fast_job_has_no_steps_in_payload(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    job = _job("types", 5)
    del job["steps"]
    path = _write(tmp_path, [job])

    code, out, err = _run(capsys, path)

    assert code == 1
    assert "types: no step timings in payload" in err
    assert out == ""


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


def test_fail_when_budgeted_work_span_exceeds_budget(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Each job spends under 300 s, and no single job is the culprit, but the budgeted
    # work intervals cover 400 s of wall-clock time together (0..400).
    path = _write(tmp_path, [_job_at("lint", 0, 200), _job_at("dco", 190, 210)])

    code, _out, err = _run(capsys, path)

    assert code == 1
    assert "stage span 400 s exceeds 300 s budget" in err


def test_stage_span_passes_when_jobs_run_in_parallel(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(tmp_path, [_job_at("lint", 0, 10), _job_at("dco", 5, 10)])

    code, out, err = _run(capsys, path)

    assert code == 0, err
    assert out.splitlines()[-1] == (
        "fast-stage budget 300 s: ok (2 jobs, max job 10.0 s, stage span 15.0 s)"
    )


def test_slow_setup_download_does_not_fail_budget_or_span(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CON-95: a 344 s setup (stalled toolchain download) + 3 s work is within budget."""
    job = _job("lockfile", 3, setup_seconds=344)
    assert job["started_at"] == _utc(START)
    assert job["completed_at"] == _utc(START + timedelta(seconds=347))
    path = _write(tmp_path, [job])

    code, out, err = _run(capsys, path)

    assert code == 0, err
    assert "    3.0s lockfile" in out
    assert out.splitlines()[-1] == (
        "fast-stage budget 300 s: ok (1 jobs, max job 3.0 s, stage span 3.0 s)"
    )


def test_slow_install_between_dependent_jobs_is_excluded_from_stage_span(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CON-95: lockfile work 0..3 s, then 344 s of pip install, then 3 s of lint work."""
    lockfile = {
        "name": "lockfile",
        "conclusion": "success",
        "started_at": _utc(START),
        "completed_at": _utc(START + timedelta(seconds=3)),
        "steps": [_step("Recompile lockfiles and require a match", 0, 3)],
    }
    lint = {
        "name": "lint",
        "conclusion": "success",
        "started_at": _utc(START + timedelta(seconds=3)),
        "completed_at": _utc(START + timedelta(seconds=350)),
        "steps": [
            _step("Install hash-pinned pip, then hashed locks", 3, 344),
            _step("ruff check", 347, 3),
        ],
    }
    path = _write(tmp_path, [lockfile, lint])

    code, out, err = _run(capsys, path)

    assert code == 0, err
    assert "    3.0s lint" in out and "    3.0s lockfile" in out
    assert out.splitlines()[-1] == (
        "fast-stage budget 300 s: ok (2 jobs, max job 3.0 s, stage span 6.0 s)"
    )


def test_fast_job_with_only_setup_steps_passes_budget(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CON-95: a job cancelled in setup did no budgeted work; its own status stays the gate."""
    stalled = {
        "name": "lockfile",
        "conclusion": "cancelled",
        "started_at": _utc(START),
        "completed_at": _utc(START + timedelta(seconds=347)),
        "steps": [_step("Run astral-sh/setup-uv@abc", 0, 347, conclusion="cancelled")],
    }
    path = _write(tmp_path, [stalled])

    code, out, err = _run(capsys, path)

    assert code == 0, err
    assert "    0.0s lockfile" in out
    assert out.splitlines()[-1] == (
        "fast-stage budget 300 s: ok (1 jobs, max job 0.0 s, stage span 0.0 s)"
    )


def test_budgeted_work_over_budget_still_fails_after_slow_setup(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(tmp_path, [_job("lockfile", 301, setup_seconds=344)])

    code, _out, err = _run(capsys, path)

    assert code == 1
    assert "lockfile: 301 s exceeds 300 s budget" in err
    assert "stage span 301 s exceeds 300 s budget" in err


@pytest.mark.parametrize(
    "name",
    [
        "Set up job",
        "Complete job",
        "Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
        "Run actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
        "Run astral-sh/setup-uv@68559e99cc807c1eb7e9238fd43a15bba460eec2",
        "Post Run actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
        "Resolve the DCO range",
        "Install hash-pinned pip, then hashed locks",
        "Download checksum-pinned actionlint",
        "Install checksum-pinned shellcheck",
        "Download checksum-pinned gitleaks",
    ],
)
def test_setup_and_download_steps_are_excluded(name: str) -> None:
    assert fast_stage.is_setup_step(name)


@pytest.mark.parametrize(
    "name",
    [
        "Lint action pins and forbidden triggers",
        "Lint the workflow files with actionlint",
        "Check Signed-off-by on each commit in the range",
        "Recompile lockfiles and require a match",
        "Confirm no PyPI PyYAML in this environment",
        "ruff format --check",
        "ruff check",
        "Check the CI shard manifest covers every test exactly once",
        "mypy --strict src, tests/unit, tests/conventiondrift_testkit, tests/e2e, and scripts/ci",
        "python -m build --no-isolation",
        "Network vendor checks (pytest -m network tests/release)",
        "Scan the repository with gitleaks",
        "OSV scan of lockfiles and vendored PyYAML 6.0.3",
        "Happy path through the composite action (uses: ./)",
    ],
)
def test_budgeted_work_steps_are_not_excluded(name: str) -> None:
    assert not fast_stage.is_setup_step(name)


def test_runner_matrix_jobs_are_in_the_fast_stage_budget(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-035: the four-runner Action matrix and its byte-identity verifier are fast jobs."""
    path = _write(
        tmp_path,
        {
            "jobs": [
                _job("action-runner-matrix (ubuntu-22.04)", 21),
                _job("action-runner-matrix-verify", 4),
            ]
        },
    )

    code, out, err = _run(capsys, path)

    assert code == 0, err
    assert "  21.0s action-runner-matrix (ubuntu-22.04)" in out
    assert "   4.0s action-runner-matrix-verify" in out
    assert out.splitlines()[-1] == (
        "fast-stage budget 300 s: ok (2 jobs, max job 21.0 s, stage span 21.0 s)"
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
