"""Static invariants of the nightly random-seed property workflow (CON-32, CON-94).

The lane is advisory and only runs on schedule or workflow_dispatch, so pull_request CI
cannot execute it directly. These tests pin the YAML shape that keeps every intended
interpreter in the matrix and keeps the lane exploring tests/property plus the
hypothesis-importing unit files with a fresh per-run seed.

CON-94: 3.15 was excluded because GitHub's 3.15 toolcache was pre-release CPython 3.15.0a8,
where hypothesis 6.170.15 failed to import with SystemError "module hypothesis._native uses
unknown slot ID 85". GitHub's 3.15 now resolves to stable 3.15.2, where the pinned
hypothesis imports cleanly and the property selection passes, so 3.15 must stay in the
matrix alongside 3.11 and 3.14.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import conventiondrift._vendor.yaml as vendored_yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "nightly-property.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")


def _document() -> dict[str, Any]:
    document: dict[str, Any] = vendored_yaml.safe_load(TEXT)
    return document


def _job() -> dict[str, Any]:
    jobs: dict[str, Any] = _document()["jobs"]
    assert list(jobs) == ["property"]
    job: dict[str, Any] = jobs["property"]
    return job


def _named_step(name: str) -> dict[str, Any]:
    matches: list[dict[str, Any]] = [
        step for step in _job()["steps"] if isinstance(step, dict) and step.get("name") == name
    ]
    assert len(matches) == 1, f"expected one step named {name!r}, found {len(matches)}"
    return matches[0]


def test_the_workflow_keeps_its_schedule_dispatch_and_read_only_permissions() -> None:
    document = _document()
    # YAML 1.1 parses the unquoted ``on:`` key as boolean True.
    raw = cast(dict[object, Any], document)
    triggers: dict[str, Any] = cast(dict[str, Any], raw[True] if True in raw else raw["on"])
    assert triggers["schedule"] == [{"cron": "0 13 * * *"}]
    assert "workflow_dispatch" in triggers
    assert triggers["workflow_dispatch"]["inputs"]["seed"]["default"] == ""
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert document["permissions"] == {"contents": "read"}
    assert _job()["permissions"] == {"contents": "read"}


def test_the_matrix_runs_the_property_lane_on_311_314_and_315() -> None:
    job = _job()
    assert job["name"] == "property (py${{ matrix.python-version }}, random seed)"
    assert job["strategy"]["fail-fast"] is False
    assert job["strategy"]["matrix"]["python-version"] == ["3.11", "3.14", "3.15"]
    setup: list[dict[str, Any]] = [
        step
        for step in job["steps"]
        if isinstance(step, dict)
        and isinstance(step.get("uses"), str)
        and step["uses"].startswith("actions/setup-python@")
    ]
    assert len(setup) == 1
    assert setup[0]["with"]["python-version"] == "${{ matrix.python-version }}"
    # The 3.15 exclusion is gone; the comment records why it was there and why it lifted.
    assert "3.15 is excluded" not in TEXT
    assert "CON-94" in TEXT


def test_the_property_lane_runs_tests_property_and_hypothesis_unit_files_with_a_random_seed() -> (
    None
):
    document = _document()
    env: dict[str, str] = document["env"]
    assert "HYPOTHESIS_SEED" not in env
    assert "PROPERTY_SEED" not in env
    derive = _named_step("Derive the random seed")["run"]
    assert "github.run_id" in derive
    assert "PROPERTY_SEED=%s" in derive
    assert "random.seed" not in derive
    run = _named_step("Property suites with the random seed, no coverage")["run"]
    assert "grep -rlE '^(from|import) hypothesis' tests/unit --include='*.py' | sort" in run
    assert "tests/property" in run
    assert '--hypothesis-seed="${PROPERTY_SEED}" -p no:cacheprovider' in run
    assert '-m "not network and not timing"' in run
