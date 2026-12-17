"""Static invariants of the actionlint + shellcheck pin-lint gate (CON-103).

The gate lives in ci.yml's pin-lint job; these tests pin the hardening: shellcheck
is installed checksum-pinned and enabled (no -shellcheck= exit hatch), both workflow
extensions are globbed, downloads retry, and the schedule comments no longer carry
the stale 07:00 dispatch claim.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import conventiondrift._vendor.yaml as vendored_yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
CI_TEXT = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
PROMOTE_TEXT = (WORKFLOWS / "nightly-promote.yml").read_text(encoding="utf-8")
BENCH_TEXT = (WORKFLOWS / "bench.yml").read_text(encoding="utf-8")


def _pin_lint_steps() -> dict[str, dict[str, Any]]:
    document = vendored_yaml.safe_load(CI_TEXT)
    steps = document["jobs"]["pin-lint"]["steps"]
    return {step["name"]: step for step in steps if isinstance(step, dict) and "name" in step}


def test_actionlint_download_retries_transient_failures() -> None:
    run = _pin_lint_steps()["Download checksum-pinned actionlint"]["run"]
    assert "--retry 3" in run
    assert "sha256sum -c -" in run


def test_shellcheck_is_checksum_pinned_installed_and_enabled() -> None:
    steps = _pin_lint_steps()
    names = list(steps)
    assert names.index("Install checksum-pinned shellcheck") < names.index(
        "Lint the workflow files with actionlint"
    )
    install = steps["Install checksum-pinned shellcheck"]
    run = install["run"]
    assert "--retry 3" in run
    assert "sha256sum -c -" in run
    assert "${SHELLCHECK_SHA256}" in run
    assert len(install["env"]["SHELLCHECK_SHA256"]) == 64
    assert "shellcheck-v${SHELLCHECK_VERSION}" in run
    assert "GITHUB_PATH" in run
    lint = steps["Lint the workflow files with actionlint"]["run"]
    assert "-shellcheck=" not in lint
    assert ".github/workflows/*.yml" in lint
    assert ".github/workflows/*.yaml" in lint
    assert "nullglob" in lint


def test_workflow_schedule_comments_point_at_the_real_nightly_promote_schedule() -> None:
    assert "07:00 UTC" not in CI_TEXT
    assert "07:00 UTC" not in BENCH_TEXT
    assert "09:00 UTC" in PROMOTE_TEXT
    assert "09:00 UTC" in CI_TEXT
    assert "09:00 UTC" in BENCH_TEXT


def test_actionlint_yaml_config_is_present_for_runner_labels() -> None:
    assert (REPO / ".github" / "actionlint.yaml").is_file()


def test_manifest_file_splitting_is_posix_safe_and_fails_on_manifest_error() -> None:
    """git-minimum runs under /bin/sh: here-strings break it and mask manifest errors."""
    document = vendored_yaml.safe_load(CI_TEXT)
    found: list[tuple[str, str]] = []
    for job_name, job in document["jobs"].items():
        for step in job.get("steps", []):
            run = step.get("run")
            if isinstance(run, str) and "check_test_manifest.py --paths" in run:
                found.append((job_name, run))
    assert {job_name for job_name, _ in found} == {
        "test-untraced",
        "test-traced",
        "git-minimum",
    }
    assert len(found) == 3
    for job_name, run in found:
        assert "<<<" not in run, f"{job_name}: here-string is not POSIX"
        assert "read -r -a" not in run, f"{job_name}: bash arrays are not portable"
        assignment = 'files="$(python scripts/ci/check_test_manifest.py --paths'
        assert assignment in run
        assert 'if [ -z "${files}" ]' in run
        assert "set -f\n" in run and "set +f\n" in run
        assert "set -- ${files}\n" in run
        assert run.index(assignment) < run.index("set -- ${files}")
        assert 'pytest "$@"' in run
