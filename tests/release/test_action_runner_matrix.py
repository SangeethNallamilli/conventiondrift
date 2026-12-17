"""Tests for the T-035 / CON-52 Action runner-matrix job (AC-N5.1).

The job itself runs on four GitHub-hosted Ubuntu images. These offline tests drive the same
two CI scripts on the local interpreter: the harness executes the canonical AC-F5.1 fixture
through ``conventiondrift.action.main`` with the fake GitHub API and writes the runner's
``report.json``/``comment.md``/``meta.json``; the checker verifies four artifacts are the
expected F5.1 result and byte-identical. Static tests pin the workflow matrix, the deliberate
absence of a Python setup/download step, and the aggregate/fast-stage wiring.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import conventiondrift._vendor.yaml as vendored_yaml

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts" / "ci"
CI_YML = REPO / ".github" / "workflows" / "ci.yml"
RUNNERS = ["ubuntu-latest", "ubuntu-24.04", "ubuntu-26.04", "ubuntu-22.04"]


def _load(name: str, filename: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


harness = _load("run_action_runner_matrix", "run_action_runner_matrix.py")
checker = _load("check_runner_matrix", "check_runner_matrix.py")


def _artifact_dir(root: Path, runner: str) -> Path:
    return root / f"runner-matrix-{runner}"


def _run_harness(root: Path, runner: str) -> Path:
    out = _artifact_dir(root, runner)
    assert harness.main(["--runner", runner, "--out-dir", str(out)]) == 0
    return out


def _update_meta(directory: Path, **changes: object) -> None:
    meta_path = directory / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta.update(changes)
    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _refresh_meta_hashes(directory: Path) -> None:
    report = (directory / "report.json").read_bytes()
    comment = (directory / "comment.md").read_bytes()
    _update_meta(
        directory,
        report_sha256=hashlib.sha256(report).hexdigest(),
        comment_sha256=hashlib.sha256(comment).hexdigest(),
        report_bytes=len(report),
        comment_bytes=len(comment),
    )


@pytest.fixture(scope="module")
def staged(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("runner-matrix-staged")
    for runner in RUNNERS:
        _run_harness(root, runner)
    return root


@pytest.fixture
def artifacts(staged: Path, tmp_path: Path) -> Path:
    target = tmp_path / "artifacts"
    shutil.copytree(staged, target)
    return target


def _run_checker(
    capsys: pytest.CaptureFixture[str], path: Path, *extra: str
) -> tuple[int, str, str]:
    code = checker.main(["--dir", str(path), *extra])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# --- the harness: real Action entry on the canonical F5.1 fixture -------------------------


def test_harness_runs_f5_1_and_writes_report_comment_and_meta(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _run_harness(tmp_path, "ubuntu-24.04")
    captured = capsys.readouterr()
    assert "ok: AC-F5.1 passed on ubuntu-24.04" in captured.out
    report = (out / "report.json").read_bytes()
    comment = (out / "comment.md").read_bytes()
    approved = (REPO / "tests" / "snapshot" / "approved" / "ac_f6_7.md").read_bytes()
    assert comment == b"<!-- conventiondrift:sticky v1 -->\n" + approved
    document = json.loads(report)
    assert document["schema"] == "conventiondrift-report/1"
    assert document["mode"] == "compare"
    assert document["counts"] == {
        "conflicts_incomplete": 0,
        "conflicts_unlisted": 0,
        "new_stale": 1,
        "rules_changed": 1,
        "rules_unchanged": 8,
        "stale": 1,
    }
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    assert meta["runner"] == "ubuntu-24.04"
    assert meta["python_version"].startswith("3.")
    assert meta["report_sha256"] == hashlib.sha256(report).hexdigest()
    assert meta["comment_sha256"] == hashlib.sha256(comment).hexdigest()


def test_harness_runs_without_site_packages_or_pytest(tmp_path: Path) -> None:
    """The no-setup runner job has no pytest; the harness must not import the testkit package."""
    out = tmp_path / "isolated"
    completed = subprocess.run(  # noqa: S603 - fixed argv, our own interpreter, no shell
        [
            sys.executable,
            "-I",
            "-S",
            str(SCRIPTS / "run_action_runner_matrix.py"),
            "--runner",
            "ubuntu-22.04",
            "--out-dir",
            str(out),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "ok: AC-F5.1 passed on ubuntu-22.04" in completed.stdout


def test_harness_output_is_byte_identical_across_two_isolated_runs(tmp_path: Path) -> None:
    """Different temporary paths must not leak into the report or comment bytes."""
    first = _run_harness(tmp_path / "one", "ubuntu-latest")
    second = _run_harness(tmp_path / "two", "ubuntu-latest")
    assert (first / "report.json").read_bytes() == (second / "report.json").read_bytes()
    assert (first / "comment.md").read_bytes() == (second / "comment.md").read_bytes()


def test_harness_rejects_an_invalid_runner_label(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = harness.main(["--runner", "ubuntu bad", "--out-dir", str(tmp_path / "out")])
    captured = capsys.readouterr()
    assert code == 1
    assert "invalid runner label" in captured.err


# --- the checker: four identical runner artifacts ----------------------------------------


def test_checker_accepts_four_byte_identical_artifacts(
    artifacts: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = tmp_path / "summary.md"
    code, out, err = _run_checker(capsys, artifacts, "--summary", str(summary))
    assert code == 0, err
    assert err == ""
    for runner in RUNNERS:
        assert f"ok: {runner} Python 3." in out
    assert "ok: 4 runners produced byte-identical report.json" in out
    assert "and comment body" in out
    text = summary.read_text(encoding="utf-8")
    assert "### Action runner matrix (AC-N5.1, T-035)" in text
    assert "byte-identical report.json" in text


def _mutate_one(
    artifacts: Path,
    runner: str,
    filename: str,
    transform: Callable[[bytes], bytes],
    *,
    refresh_meta: bool = True,
) -> None:
    target = _artifact_dir(artifacts, runner) / filename
    target.write_bytes(transform(target.read_bytes()))
    if refresh_meta:
        _refresh_meta_hashes(target.parent)


def test_checker_rejects_a_differing_report_byte(
    artifacts: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _mutate_one(artifacts, "ubuntu-26.04", "report.json", lambda raw: raw + b"\n")
    code, out, err = _run_checker(capsys, artifacts)
    assert code == 1
    assert out == ""
    assert "report.json differs across runners: ubuntu-latest, ubuntu-26.04" in err


def test_checker_rejects_a_differing_comment_body(
    artifacts: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _mutate_one(
        artifacts,
        "ubuntu-22.04",
        "comment.md",
        lambda raw: raw.replace(b"1 rule changed status", b"1 rule changed state", 1),
    )
    code, _out, err = _run_checker(capsys, artifacts)
    assert code == 1
    assert "ubuntu-22.04 comment.md" in err
    assert "approved AC-F6.7 body" in err


def test_checker_rejects_a_missing_runner_artifact(
    artifacts: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    shutil.rmtree(_artifact_dir(artifacts, "ubuntu-26.04"))
    code, _out, err = _run_checker(capsys, artifacts)
    assert code == 1
    assert "missing runner artifact(s): runner-matrix-ubuntu-26.04" in err


def test_checker_rejects_an_extra_artifact(
    artifacts: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (_artifact_dir(artifacts, "ubuntu-99.04")).mkdir()
    code, _out, err = _run_checker(capsys, artifacts)
    assert code == 1
    assert "unexpected artifact(s): runner-matrix-ubuntu-99.04" in err


@pytest.mark.parametrize(
    ("changes", "needle"),
    [
        ({"runner": "ubuntu-99.04"}, "runner is 'ubuntu-99.04', expected 'ubuntu-24.04'"),
        ({"python_version": "3.10.12"}, "not Python 3.11+"),
        ({"python_version": "2.7.18"}, "not Python 3.11+"),
        ({"report_sha256": "0" * 64}, "report_sha256"),
    ],
)
def test_checker_rejects_bad_runner_metadata(
    artifacts: Path,
    capsys: pytest.CaptureFixture[str],
    changes: dict[str, object],
    needle: str,
) -> None:
    _update_meta(_artifact_dir(artifacts, "ubuntu-24.04"), **changes)
    code, _out, err = _run_checker(capsys, artifacts)
    assert code == 1
    assert needle in err


def test_checker_rejects_a_report_that_does_not_match_f5_1(
    artifacts: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = _artifact_dir(artifacts, "ubuntu-latest") / "report.json"
    document = json.loads(target.read_text(encoding="utf-8"))
    document["counts"]["new_stale"] = 0
    target.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    _refresh_meta_hashes(target.parent)
    code, _out, err = _run_checker(capsys, artifacts)
    assert code == 1
    assert "ubuntu-latest report.json: counts are" in err


def test_checker_rejects_a_missing_artifact_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _out, err = _run_checker(capsys, tmp_path / "absent")
    assert code == 1
    assert "artifact directory does not exist" in err


# --- the workflow wiring ----------------------------------------------------------------


def _document() -> dict[str, Any]:
    document: dict[str, Any] = vendored_yaml.safe_load(CI_YML.read_text(encoding="utf-8"))
    return document


def test_workflow_matrix_uses_the_four_supported_runners_with_no_python_setup() -> None:
    from e2e.config import MATRIX_RUNNERS

    jobs = _document()["jobs"]
    job = jobs["action-runner-matrix"]
    assert job["runs-on"] == "${{ matrix.runner }}"
    assert job["strategy"]["fail-fast"] is False
    assert job["strategy"]["matrix"]["runner"] == RUNNERS == list(checker.RUNNERS)
    assert tuple(RUNNERS) == MATRIX_RUNNERS
    # actionlint 1.7.12 predates ubuntu-26.04; the repo config declares it so pin-lint passes.
    actionlint_config = (REPO / ".github" / "actionlint.yaml").read_text(encoding="utf-8")
    assert "ubuntu-26.04" in actionlint_config
    assert job["permissions"] == {"contents": "read"}
    uses = [step["uses"] for step in job["steps"] if "uses" in step]
    assert not any(use.startswith("actions/setup-python@") for use in uses)
    runs = [step["run"] for step in job["steps"] if "run" in step]
    assert len(runs) == 2
    assert "bash entry/pick-python.sh" in runs[0]
    assert "pip install" not in "\n".join(runs)
    assert "uv pip" not in "\n".join(runs)
    assert "scripts/ci/run_action_runner_matrix.py" in runs[1]
    assert '"${SELECTED_PYTHON}" -I' in runs[1]
    upload = [
        step
        for step in job["steps"]
        if str(step.get("uses", "")).startswith("actions/upload-artifact@")
    ]
    assert len(upload) == 1
    assert upload[0]["with"]["name"] == "runner-matrix-${{ matrix.runner }}"
    assert upload[0]["with"]["if-no-files-found"] == "error"


def test_workflow_verifies_byte_identity_and_gates_ci_and_fast_budget() -> None:
    jobs = _document()["jobs"]
    verify = jobs["action-runner-matrix-verify"]
    assert verify["needs"] == ["action-runner-matrix"]
    assert verify["permissions"] == {"contents": "read"}
    downloads = [
        step
        for step in verify["steps"]
        if str(step.get("uses", "")).startswith("actions/download-artifact@")
    ]
    assert len(downloads) == 1
    assert downloads[0]["with"]["pattern"] == "runner-matrix-*"
    assert downloads[0]["with"]["merge-multiple"] is False
    runs = "\n".join(step["run"] for step in verify["steps"] if "run" in step)
    assert "python3 scripts/ci/check_runner_matrix.py" in runs
    assert '--dir "$RUNNER_TEMP/runner-matrix-artifacts"' in runs

    ci_needs = jobs["ci"]["needs"]
    assert "action-runner-matrix" in ci_needs
    assert "action-runner-matrix-verify" in ci_needs
    budget_needs = jobs["fast-stage-budget"]["needs"]
    assert "action-runner-matrix" in budget_needs
    assert "action-runner-matrix-verify" in budget_needs
