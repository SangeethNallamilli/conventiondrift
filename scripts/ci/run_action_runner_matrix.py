#!/usr/bin/env python3
"""Run the AC-F5.1 fixture through the Action entry on one runner (CON-52 / T-035).

The runner-matrix CI job calls this file with the interpreter that ``entry/pick-python.sh``
selected (so no ``actions/setup-python`` or dependency download is involved). It builds
the canonical AC-F5.1 fixture (the same ``fx.f5_1_requests_to_httpx`` builder the tests and
sandbox driver use), emulates the runner environment for that PR, and invokes
``conventiondrift.action.main`` with the production ``ActionSinks`` and the testkit's
in-process fake GitHub API. Nothing touches the network or writes to a real GitHub
repository.

The output directory receives ``report.json`` and ``comment.md`` (the exact bytes the Action
produced) plus ``meta.json`` with the runner label, Python version and hashes for the
downstream ``check_runner_matrix.py`` comparison.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.util
import io
import json
import platform
import sys
import tempfile
from pathlib import Path
from typing import Any, Final, cast

REPO_ROOT: Final = Path(__file__).resolve().parents[2]
WRONG_HEAD: Final = "d" * 40
EXIT_OK: Final = 0
EXIT_VIOLATIONS: Final = 1


class HarnessError(RuntimeError):
    """The Action run or its AC-F5.1 assertions did not hold."""


def _bootstrap_paths(repo_root: Path) -> None:
    for entry in (repo_root / "src", repo_root / "tests"):
        text = str(entry)
        if text not in sys.path:
            sys.path.insert(0, text)


def _load_test_module(name: str, filename: str) -> Any:
    """Load a test helper file without executing the testkit package __init__.

    ``conventiondrift_testkit/__init__.py`` eagerly imports ``net_monitor``, which imports
    pytest. This CI job deliberately installs nothing (no setup-python, no pip/uv), so the
    runner's shim-selected interpreter has no pytest. ``fake_gh`` and ``github_env`` import
    only the project and stdlib; load those two files directly by path.
    """
    path = REPO_ROOT / "tests" / "conventiondrift_testkit" / filename
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise HarnessError(f"cannot load test helper: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_outputs(out_dir: Path, *, runner: str, report: bytes, comment: bytes) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_bytes(report)
    (out_dir / "comment.md").write_bytes(comment)
    meta: dict[str, Any] = {
        "runner": runner,
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "python_executable": sys.executable,
        "report_sha256": _sha256(report),
        "comment_sha256": _sha256(comment),
        "report_bytes": len(report),
        "comment_bytes": len(comment),
    }
    (out_dir / "meta.json").write_text(
        json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return meta


def run(runner: str, out_dir: Path) -> dict[str, Any]:
    """Execute the Action on the AC-F5.1 fixture and write the runner's artifacts."""
    _bootstrap_paths(REPO_ROOT)
    from conventiondrift import action
    from conventiondrift.model import STICKY_COMMENT_MARKER

    # The fixture builder and testkit live under tests/, which is not a package on the
    # Action's path; load them after _bootstrap_paths so mypy never sees tests/fixtures
    # under a second module name beside tests.fixtures.
    fx = cast(Any, importlib.import_module("fixtures.builders"))
    fake_gh = _load_test_module("_runner_matrix_fake_gh", "fake_gh.py")
    github_env = _load_test_module("_runner_matrix_github_env", "github_env.py")
    PR_NUMBER = fake_gh.PR_NUMBER
    REPO = fake_gh.REPO
    FakeGitHub = fake_gh.FakeGitHub
    parse_outputs = github_env.parse_outputs

    if not runner or any(char.isspace() for char in runner):
        raise HarnessError(f"invalid runner label: {runner!r}")

    with tempfile.TemporaryDirectory(prefix="cd-runner-matrix-") as temp:
        root = Path(temp)
        fixture = fx.f5_1_requests_to_httpx(root / "plan", number=PR_NUMBER)
        pr = fixture.pr
        if pr is None:
            raise HarnessError("AC-F5.1 fixture has no pull request")
        event_file = root / "event.json"
        pr.write_event(event_file, repo_full_name=REPO)
        run_dir = root / "run"
        run_dir.mkdir()
        output_file = run_dir / "output"
        summary_file = run_dir / "summary"
        output_file.write_text("", encoding="utf-8")
        summary_file.write_text("", encoding="utf-8")
        runner_temp = run_dir / "temp"
        runner_temp.mkdir()
        env = {
            "GITHUB_ACTIONS": "true",
            "GITHUB_EVENT_NAME": "pull_request",
            "GITHUB_EVENT_PATH": str(event_file),
            "GITHUB_WORKSPACE": str(fixture.repo.path),
            "GITHUB_REPOSITORY": REPO,
            "GITHUB_REF": f"refs/pull/{PR_NUMBER}/merge",
            "GITHUB_SHA": WRONG_HEAD,
            "GITHUB_OUTPUT": str(output_file),
            "GITHUB_STEP_SUMMARY": str(summary_file),
            "RUNNER_TEMP": str(runner_temp),
            "CI": "true",
            "INPUT_FAIL_ON": "none",
            "INPUT_COMMENT": "true",
            "INPUT_SARIF": "false",
        }
        fake = FakeGitHub(repo=REPO, pr_number=PR_NUMBER, head_sha=pr.head)
        fake.expect_write("POST", f"/repos/{REPO}/issues/{PR_NUMBER}/comments")
        stdout = io.BytesIO()
        code = action.main(env=env, components=fake.components(env=env, stdout=stdout))
        if code != 0:
            raise HarnessError(f"Action exited {code}, expected 0")
        outputs = parse_outputs(output_file.read_text(encoding="utf-8"))
        expected_outputs = ["stale-count", "new-stale-count", "report-path", "sarif-path"]
        if list(outputs) != expected_outputs:
            raise HarnessError(
                f"Action outputs were {list(outputs)!r}, expected {expected_outputs!r}"
            )
        if outputs["stale-count"] != "1" or outputs["new-stale-count"] != "1":
            raise HarnessError(
                "AC-F5.1 counts were stale="
                f"{outputs['stale-count']!r} new-stale={outputs['new-stale-count']!r}, expected 1/1"
            )
        if outputs["sarif-path"] != "":
            raise HarnessError(f"sarif-path was {outputs['sarif-path']!r} with sarif: false")
        report_path = Path(outputs["report-path"])
        if not report_path.is_file():
            raise HarnessError(f"report-path does not exist: {outputs['report-path']!r}")
        report = report_path.read_bytes()
        writes = fake.writes()
        expected_path = f"/repos/{REPO}/issues/{PR_NUMBER}/comments"
        if (
            len(writes) != 1
            or writes[0].method != "POST"
            or writes[0].path != expected_path
            or fake.unexpected_writes
        ):
            raise HarnessError(
                f"expected exactly one POST {expected_path}, got "
                f"{[(request.method, request.path) for request in writes]!r}"
            )
        bodies = fake.comment_bodies()
        if len(bodies) != 1:
            raise HarnessError(f"expected one posted comment, got {len(bodies)}")
        comment = bodies[0].encode("utf-8")

        document: Any = json.loads(report.decode("utf-8"))
        if not isinstance(document, dict):
            raise HarnessError("report.json is not a JSON object")
        if document.get("schema") != "conventiondrift-report/3":
            raise HarnessError(f"report schema is {document.get('schema')!r}")
        if document.get("mode") != "compare":
            raise HarnessError(f"report mode is {document.get('mode')!r}, expected compare")
        if document.get("head") != pr.head:
            raise HarnessError(f"report head is {document.get('head')!r}, expected {pr.head}")
        if document.get("base") != pr.merge_base:
            raise HarnessError(
                f"report base is {document.get('base')!r}, expected merge base {pr.merge_base}"
            )
        expected_counts = {
            "conflicts_incomplete": 0,
            "conflicts_unlisted": 0,
            "new_stale": 1,
            "rules_changed": 1,
            "rules_unchanged": 8,
            "stale": 1,
        }
        if document.get("counts") != expected_counts:
            raise HarnessError(
                f"AC-F5.1 counts are {document.get('counts')!r}, expected {expected_counts!r}"
            )
        if document.get("internal_errors") != []:
            raise HarnessError("AC-F5.1 report has internal_errors")
        if document.get("skipped_files") != []:
            raise HarnessError("AC-F5.1 report has skipped_files")

        snapshot = (REPO_ROOT / "tests" / "snapshot" / "approved" / "ac_f6_7.md").read_bytes()
        expected_comment = STICKY_COMMENT_MARKER.encode("utf-8") + b"\n" + snapshot
        if comment != expected_comment:
            raise HarnessError(
                "posted comment body is not the approved AC-F6.7 body behind the sticky marker"
            )
        return _write_outputs(out_dir, runner=runner, report=report, comment=comment)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run AC-F5.1 through the Action entry on one runner (CON-52/T-035)."
    )
    parser.add_argument("--runner", required=True, help="GitHub-hosted runner label")
    parser.add_argument("--out-dir", required=True, help="directory for report/comment/meta")
    try:
        args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as exit_request:
        return int(exit_request.code or EXIT_OK)
    try:
        meta = run(args.runner, Path(args.out_dir))
    except (HarnessError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_VIOLATIONS
    print(
        f"ok: AC-F5.1 passed on {meta['runner']} with Python {meta['python_version']} "
        f"(report.json {meta['report_bytes']} bytes sha256 {meta['report_sha256']}; "
        f"comment.md {meta['comment_bytes']} bytes sha256 {meta['comment_sha256']})"
    )
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover - the workflow runs this file
    raise SystemExit(main())
