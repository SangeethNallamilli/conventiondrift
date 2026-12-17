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

import re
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
    assert "3.15.2" in TEXT
    assert "so 3.15 stays in" in TEXT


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
    # CON-103: || true makes the empty-list guard reachable under set -e + pipefail.
    assert "| sort || true)" in run
    assert "no hypothesis-importing unit files found" in run
    assert "tests/property" in run
    # CON-103: the printed replay must be byte-identical to what ran, cache flag included.
    assert (
        'replay: python -m pytest tests/property %s-m "not network and not timing" '
        "-rs -q --hypothesis-seed=%s -p no:cacheprovider" in run
    )
    assert run.count("-p no:cacheprovider") >= 3
    assert '--hypothesis-seed="${PROPERTY_SEED}" -p no:cacheprovider' in run
    assert '-m "not network and not timing"' in run
    # CON-103: the comment no longer refers to a runner.temp step that does not exist.
    assert "runner.temp path is set at step level" not in TEXT
    # CON-103: a re-run's fresh seed is documented as intentional.
    assert "deliberately derives a new seed" in TEXT
    assert "re-run" in TEXT


def test_derandomized_unit_tests_are_listed_in_test_strategy() -> None:
    """CON-103: every unit test pinning derandomize=True is named in TEST-STRATEGY.md."""
    repo = WORKFLOW.parents[2]
    strategy = (repo / "TEST-STRATEGY.md").read_text(encoding="utf-8")
    found: list[str] = []
    for path in sorted((repo / "tests" / "unit").glob("test_*.py")):
        lines = path.read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            if "derandomize=True" not in line:
                continue
            end = index
            while end < len(lines) and not re.match(r"\s*(?:async )?def ", lines[end]):
                end += 1
            assert end < len(lines), f"decorator without a test def in {path}:{index + 1}"
            match = re.match(r"\s*(?:async )?def (\w+)", lines[end])
            assert match is not None
            found.append(f"{path.relative_to(repo).as_posix()}::{match.group(1)}")
    assert found, "expected at least one derandomized unit test"
    missing = [node for node in found if node not in strategy]
    assert not missing, f"TEST-STRATEGY.md does not list derandomized unit tests: {missing}"
