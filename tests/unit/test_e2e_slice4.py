"""Offline tests for CON-56 slice 4: opt-in live workflow, preflight and JUnit guard.

No live sandbox is needed: the workflow contract, required env coverage, fail-closed
preflight/live-required behavior, JUnit 29-test check and documentation are exercised
offline. The live drivers themselves stay skip-guarded and are never run here.
"""

from __future__ import annotations

import ast
import re
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from conventiondrift._vendor import yaml
from e2e.config import SandboxConfig
from e2e.conftest import _guard_live
from e2e.livecheck import (
    EXPECTED_LIVE_TESTS,
    inspect_junit,
    junit_problems,
    preflight_problems,
)
from e2e.livecheck import (
    main as livecheck_main,
)

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github" / "workflows" / "e2e-sandbox.yml"
CONFIG = REPO / "tests" / "e2e" / "config.py"
README = REPO / "tests" / "e2e" / "README.md"
STRATEGY = REPO / "TEST-STRATEGY.md"
TRACEABILITY = REPO / "docs" / "TRACEABILITY.md"
FORBIDDEN_TRIGGERS = {"pull_request", "pull_request_target", "push", "schedule"}
FAKE_SANDBOX_TOKEN = "fake-sandbox-token-0000"  # noqa: S105 - obviously fake test value
FAKE_BOT_TOKEN = "fake-bot-token-0000"  # noqa: S105 - obviously fake test value
EXPECTED_CONFIG_ENV_NAMES = {
    "CD_E2E_ACTION_REF",
    "CD_E2E_ACTION_REPO",
    "CD_E2E_ALLOWED_HOSTS",
    "CD_E2E_API_URL",
    "CD_E2E_BOT_LOGIN",
    "CD_E2E_BOT_REPO",
    "CD_E2E_BOT_TOKEN",
    "CD_E2E_EGRESS_WORKFLOW",
    "CD_E2E_FIXTURE_PREFIX",
    "CD_E2E_FORK_OWNER",
    "CD_E2E_GITHUB_TOKEN",
    "CD_E2E_LIVE",
    "CD_E2E_MAIN_REPO",
    "CD_E2E_POLL_INTERVAL_SECONDS",
    "CD_E2E_REQUIRE_LIVE",
    "CD_E2E_RUN_TIMEOUT_SECONDS",
    "CD_E2E_SANDBOX_OWNER",
    "CD_E2E_TRANSPORT",
}


def _complete_env() -> dict[str, str]:
    return {
        "CD_E2E_LIVE": "1",
        "CD_E2E_REQUIRE_LIVE": "1",
        "CD_E2E_SANDBOX_OWNER": "conventiondrift-sandbox",
        "CD_E2E_GITHUB_TOKEN": FAKE_SANDBOX_TOKEN,
        "CD_E2E_BOT_TOKEN": FAKE_BOT_TOKEN,
        "CD_E2E_FORK_OWNER": "conventiondrift-forks",
        "CD_E2E_BOT_LOGIN": "conventiondrift-e2e-bot[bot]",
    }


def _workflow() -> tuple[str, dict[str, Any]]:
    raw = WORKFLOW.read_text(encoding="utf-8")
    parsed = yaml.safe_load(raw)
    assert isinstance(parsed, dict)
    return raw, cast(dict[str, Any], parsed)


def _job_steps(doc: dict[str, Any]) -> list[dict[str, Any]]:
    jobs = doc["jobs"]
    assert isinstance(jobs, dict)
    job = jobs["live-sandbox"]
    assert isinstance(job, dict)
    steps = job["steps"]
    assert isinstance(steps, list)
    return [cast(dict[str, Any], step) for step in steps if isinstance(step, dict)]


def _step_env(step: dict[str, Any]) -> dict[str, str]:
    raw = step.get("env", {})
    assert isinstance(raw, dict)
    return {str(key): str(value) for key, value in raw.items()}


def _config_env_names() -> set[str]:
    tree = ast.parse(CONFIG.read_text(encoding="utf-8"))
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and re.fullmatch(r"CD_E2E_[A-Z0-9_]+", node.value)
    }


def _write_junit(path: Path, outcomes: Sequence[str]) -> None:
    root = ET.Element("testsuites")
    suite = ET.SubElement(
        root,
        "testsuite",
        tests=str(len(outcomes)),
        skipped=str(outcomes.count("skipped")),
        failures=str(outcomes.count("failed")),
        errors=str(outcomes.count("error")),
    )
    for index, outcome in enumerate(outcomes):
        case = ET.SubElement(suite, "testcase", classname="tests.e2e.fake", name=f"test_{index}")
        if outcome == "skipped":
            ET.SubElement(case, "skipped", message="skip")
        elif outcome == "failed":
            ET.SubElement(case, "failure", message="boom")
        elif outcome == "error":
            ET.SubElement(case, "error", message="boom")
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


# --------------------------------------------------------------------------- preflight


def test_live_config_and_preflight_require_complete_sandbox_configuration() -> None:
    complete = _complete_env()
    config = SandboxConfig.from_env(complete)
    assert config.require_live is True
    assert SandboxConfig.from_env({}).require_live is False
    assert preflight_problems(complete) == ()

    for name, fragment in (
        ("CD_E2E_LIVE", "CD_E2E_LIVE"),
        ("CD_E2E_REQUIRE_LIVE", "CD_E2E_REQUIRE_LIVE"),
        ("CD_E2E_SANDBOX_OWNER", "CD_E2E_SANDBOX_OWNER"),
        ("CD_E2E_GITHUB_TOKEN", "CD_E2E_GITHUB_TOKEN"),
        ("CD_E2E_BOT_TOKEN", "CD_E2E_BOT_TOKEN"),
        ("CD_E2E_FORK_OWNER", "CD_E2E_FORK_OWNER"),
    ):
        env = dict(complete)
        env.pop(name)
        problems = preflight_problems(env)
        assert problems, f"missing {name} must fail preflight"
        assert any(fragment in problem for problem in problems), (name, problems)
        assert all(FAKE_SANDBOX_TOKEN not in problem for problem in problems)
        assert all(FAKE_BOT_TOKEN not in problem for problem in problems)

    gh_env = {**complete, "CD_E2E_TRANSPORT": "gh"}
    assert any("CD_E2E_TRANSPORT=gh" in p for p in preflight_problems(gh_env))
    invalid = preflight_problems({**complete, "CD_E2E_SANDBOX_OWNER": "bad owner!"})
    assert any("CD_E2E_SANDBOX_OWNER" in problem for problem in invalid)
    # Defaults cover the main/bot repos and optional settings once owner is supplied.
    assert SandboxConfig.from_env(complete).main_repo == "conventiondrift-sandbox/e2e-main"
    assert SandboxConfig.from_env(complete).bot_repo == "conventiondrift-sandbox/e2e-main"


def test_preflight_cli_fails_closed_and_never_prints_secret_values(
    capsys: pytest.CaptureFixture[str],
) -> None:
    complete = _complete_env()
    assert livecheck_main(["preflight"], env=complete) == 0
    captured = capsys.readouterr()
    assert "ok: live sandbox configuration is complete" in captured.out
    assert captured.err == ""
    assert FAKE_SANDBOX_TOKEN not in captured.out and FAKE_BOT_TOKEN not in captured.out

    broken = {key: value for key, value in complete.items() if key != "CD_E2E_SANDBOX_OWNER"}
    assert livecheck_main(["preflight"], env=broken) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "preflight failed" in captured.err
    assert "CD_E2E_SANDBOX_OWNER" in captured.err
    assert FAKE_SANDBOX_TOKEN not in captured.err and FAKE_BOT_TOKEN not in captured.err

    invalid = livecheck_main(["preflight"], env={**complete, "CD_E2E_FORK_OWNER": "bad owner!"})
    assert invalid == 1
    captured = capsys.readouterr()
    assert "CD_E2E_FORK_OWNER" in captured.err
    assert FAKE_SANDBOX_TOKEN not in captured.err and FAKE_BOT_TOKEN not in captured.err


def test_require_live_guard_fails_instead_of_skipping_when_unconfigured() -> None:
    with pytest.raises(pytest.fail.Exception) as failed:
        _guard_live(SandboxConfig(require_live=True))
    message = str(failed.value)
    assert "CD_E2E_REQUIRE_LIVE=1" in message and "CON-28/T-038" in message

    with pytest.raises(pytest.skip.Exception) as skipped:
        _guard_live(SandboxConfig())
    assert "CON-28/T-038" in str(skipped.value)

    ready = SandboxConfig(live=True, owner="acme", token="fake", require_live=True)  # noqa: S106 - fake
    _guard_live(ready)


def test_skip_missing_resource_fails_closed_when_live_required(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from e2e.checks import skip_missing_resource

    monkeypatch.setenv("CD_E2E_REQUIRE_LIVE", "1")
    with pytest.raises(pytest.fail.Exception) as failed:
        skip_missing_resource("CD_E2E_BOT_TOKEN is required")
    message = str(failed.value)
    assert "CD_E2E_REQUIRE_LIVE=1" in message and "CD_E2E_BOT_TOKEN" in message

    monkeypatch.setenv("CD_E2E_REQUIRE_LIVE", "0")
    with pytest.raises(pytest.skip.Exception) as skipped:
        skip_missing_resource("CD_E2E_BOT_TOKEN is required")
    assert "CON-28/T-038" in str(skipped.value)


# --------------------------------------------------------------------------- JUnit check


def test_junit_check_requires_exact_expected_passed_tests_and_no_skips_failures_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert EXPECTED_LIVE_TESTS == 29
    good = tmp_path / "good.xml"
    _write_junit(good, ["passed"] * 29)
    counts, problems = inspect_junit(good, 29)
    assert problems == ()
    assert counts is not None
    assert (counts.total, counts.passed, counts.skipped, counts.failures, counts.errors) == (
        29,
        29,
        0,
        0,
        0,
    )
    assert livecheck_main(["junit", "--path", str(good), "--expected", "29"], env={}) == 0
    assert "ok: 29/29 live sandbox tests executed" in capsys.readouterr().out

    cases = {
        "empty": [],
        "short": ["passed"] * 28,
        "skipped": ["skipped", *(["passed"] * 28)],
        "failed": ["failed", *(["passed"] * 28)],
        "error": ["error", *(["passed"] * 28)],
    }
    for name, outcomes in cases.items():
        path = tmp_path / f"{name}.xml"
        _write_junit(path, outcomes)
        problems = junit_problems(path, 29)
        assert problems, name
        if name == "empty":
            assert any("expected 29 executed live tests, got 0" in p for p in problems)
        elif name == "short":
            assert any("expected 29 executed live tests, got 28" in p for p in problems)
        elif name == "skipped":
            assert any("1 skipped live test" in p for p in problems)
        elif name == "failed":
            assert any("1 failed live test" in p for p in problems)
        else:
            assert any("1 errored live test" in p for p in problems)
        assert livecheck_main(["junit", "--path", str(path), "--expected", "29"], env={}) == 1
        captured = capsys.readouterr()
        assert "junit check failed" in captured.err
        assert "junit counts: total=" in captured.err

    missing = tmp_path / "missing.xml"
    assert any("JUnit XML not found" in p for p in junit_problems(missing, 29))
    malformed = tmp_path / "malformed.xml"
    malformed.write_text("not xml", encoding="utf-8")
    assert any("cannot parse JUnit XML" in p for p in junit_problems(malformed, 29))
    assert any("must be positive" in p for p in junit_problems(good, 0))


# --------------------------------------------------------------------------- setup plan reuse


class _SetupClient:
    def __init__(self) -> None:
        self.comments: list[dict[str, Any]] = []

    def get_owner(self, owner: str) -> dict[str, Any]:
        return {"login": owner, "type": "Organization"}

    def list_org_secrets(self, owner: str) -> list[dict[str, Any]]:
        return []

    def get_repo(self, repo: str) -> dict[str, Any]:
        return {"full_name": repo, "private": False}

    def list_contents(
        self, repo: str, path: str = "", *, ref: str | None = None
    ) -> list[dict[str, Any]]:
        return [{"name": "conventiondrift.yml"}]

    def list_repo_secrets(self, repo: str) -> list[dict[str, Any]]:
        return []


class _SetupSandbox:
    def __init__(self) -> None:
        self.config = SandboxConfig(action_repo="acme/conventiondrift", action_ref="v1")
        self.client = _SetupClient()
        self.plan: Any = None

    def seed_fixture(self, plan: Any, *, workflow_text: str, slug: str) -> Any:
        self.plan = plan
        facts = plan.facts
        self.client.comments = [
            {
                "id": 1,
                "body": (
                    f"{facts['rule_file']} line {facts['rule_line']}\n"
                    f"{facts['rule_text']}\n"
                    "Before this PR: 3 of 40\n"
                    "After this PR:  0 of 40\n"
                    f"{facts['causing_file']}"
                ),
            }
        ]
        return SimpleNamespace(
            repo="acme/cd-e2e-f10-1-demo",
            base_sha="a" * 40,
            head_sha="b" * 40,
            pr_number=11,
        )

    def wait_for_new_pr_run(self, repo: str, head_sha: str, *, workflow_path_suffix: str) -> Any:
        return SimpleNamespace(
            succeeded=True, html_url="https://example/run/1", conclusion="success"
        )

    def all_comments(self, repo: str, number: int) -> list[dict[str, Any]]:
        return list(self.client.comments)

    def sticky(self, repo: str, number: int) -> list[dict[str, Any]]:
        return list(self.client.comments)


def test_setup_drivers_reuse_the_plan_built_for_appendix_a(tmp_path: Path) -> None:
    from e2e import test_sandbox_setup

    for test in (
        test_sandbox_setup.test_ac_f10_1_appendix_a_only,
        test_sandbox_setup.test_ac_n3_3_no_repo_secrets,
    ):
        sandbox = _SetupSandbox()
        test(cast(Any, sandbox), tmp_path / test.__name__)
        assert sandbox.plan is not None
        assert sandbox.plan.facts["rule_text"] == "Use requests for HTTP calls"


# --------------------------------------------------------------------------- workflow contract


def test_live_workflow_is_workflow_dispatch_only_with_minimal_permissions_and_pinned_actions() -> (
    None
):
    raw, doc = _workflow()
    triggers = doc.get("on")
    if triggers is None:
        triggers = cast(dict[Any, Any], doc).get(True)
    assert isinstance(triggers, dict)
    assert set(triggers) == {"workflow_dispatch"}
    assert not (FORBIDDEN_TRIGGERS & set(triggers))
    assert doc["permissions"] == {"contents": "read"}
    jobs = doc["jobs"]
    assert isinstance(jobs, dict) and set(jobs) == {"live-sandbox"}
    job = jobs["live-sandbox"]
    assert isinstance(job, dict)
    assert job.get("permissions") == {"contents": "read"}
    assert job["runs-on"] == "ubuntu-latest"

    uses_lines = [
        match.group(1)
        for line in raw.splitlines()
        if (match := re.match(r"^\s*(?:-\s*)?uses:\s*(.+)$", line)) is not None
    ]
    assert len(uses_lines) == 3
    for line in uses_lines:
        value = line.split("#", 1)[0].strip()
        assert re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}", value), value
        assert "# v" in line, line
    # The file has no forbidden trigger key even outside the parsed trigger mapping.
    assert not any(
        line.strip().startswith(("pull_request:", "pull_request_target:", "push:", "schedule:"))
        for line in raw.splitlines()
    )


def test_live_workflow_maps_all_config_env_and_secrets_only_to_live_pytest_step() -> None:
    raw, doc = _workflow()
    names = _config_env_names()
    assert names == EXPECTED_CONFIG_ENV_NAMES
    steps = _job_steps(doc)
    live = next(step for step in steps if step.get("id") == "live")
    live_env = _step_env(live)
    assert names <= set(live_env)
    assert live_env["CD_E2E_LIVE"] == "1"
    assert live_env["CD_E2E_REQUIRE_LIVE"] == "1"
    assert live_env["CD_E2E_SANDBOX_OWNER"] == "${{ vars.CD_E2E_SANDBOX_OWNER }}"
    assert live_env["CD_E2E_FORK_OWNER"] == "${{ vars.CD_E2E_FORK_OWNER }}"
    for secret_name in ("CD_E2E_GITHUB_TOKEN", "CD_E2E_BOT_TOKEN"):
        assert live_env[secret_name] == "${{ secrets." + secret_name + " }}"
        assert raw.count("secrets." + secret_name) == 1
    for name in names - {
        "CD_E2E_LIVE",
        "CD_E2E_REQUIRE_LIVE",
        "CD_E2E_GITHUB_TOKEN",
        "CD_E2E_BOT_TOKEN",
    }:
        assert live_env[name] == "${{ vars." + name + " }}", name
    assert "secrets." not in raw.split("name: e2e-sandbox", 1)[1].split("env:", 1)[0]

    top_env = doc.get("env", {})
    assert isinstance(top_env, dict)
    assert not any(str(key).startswith("CD_E2E_") for key in top_env)
    assert not any("secrets." in str(value) for value in top_env.values())
    jobs = doc["jobs"]
    assert isinstance(jobs, dict)
    job = jobs["live-sandbox"]
    assert isinstance(job, dict)
    assert "env" not in job
    for step in steps:
        if step is live:
            continue
        assert not any(key.startswith("CD_E2E_") for key in _step_env(step))
        assert not any("secrets." in str(value) for value in _step_env(step).values())


def test_live_workflow_runs_preflight_pytest_junit_check_and_uploads_artifact() -> None:
    _raw, doc = _workflow()
    steps = _job_steps(doc)
    live = next(step for step in steps if step.get("id") == "live")
    live_run = str(live["run"])
    assert "PYTHONPATH=tests python -m e2e.livecheck preflight" in live_run
    assert "python -m pytest tests/e2e -m e2e_live -rs -q" in live_run
    assert '--junitxml="${RUNNER_TEMP}/junit-e2e-sandbox.xml"' in live_run
    assert live_run.index("livecheck preflight") < live_run.index("python -m pytest")

    junit_step = next(step for step in steps if "Verify JUnit XML" in str(step.get("name", "")))
    assert junit_step.get("if") == "always()"
    junit_env = _step_env(junit_step)
    assert junit_env == {"JUNIT_PATH": "${{ runner.temp }}/junit-e2e-sandbox.xml"}
    junit_run = str(junit_step["run"])
    assert "PYTHONPATH=tests python -m e2e.livecheck junit" in junit_run
    assert '--path "${JUNIT_PATH}" --expected 29' in junit_run

    upload = next(
        step for step in steps if "Upload live sandbox JUnit XML" in str(step.get("name", ""))
    )
    assert upload.get("if") == "always()"
    assert str(upload.get("uses", "")).startswith("actions/upload-artifact@")
    with_block = upload["with"]
    assert isinstance(with_block, dict)
    assert with_block["name"] == "e2e-sandbox-junit"
    assert with_block["path"] == "${{ runner.temp }}/junit-e2e-sandbox.xml"
    assert with_block["if-no-files-found"] == "ignore"


# --------------------------------------------------------------------------- docs and count


def test_live_sandbox_readme_and_test_strategy_document_contract_and_gaps() -> None:
    readme = README.read_text(encoding="utf-8")
    required = {
        "T-038",
        "CON-28",
        "provisioned",
        "6bc2a24",
        "49951271027",
        "29/29 passed",
        "29",
        "skip-guarded",
        "CON-104",
        "CON-105",
        "CON-106",
        "workflow_dispatch",
        "gh workflow run e2e-sandbox.yml",
        "e2e-sandbox-junit",
        "junit-e2e-sandbox.xml",
        "Cleanup and retention",
        "Reading results and artifacts",
        "default CI",
        "-m e2e_live",
        "--expected 29",
        "CD_E2E_REQUIRE_LIVE=1",
        "CD_E2E_GITHUB_TOKEN",
        "CD_E2E_BOT_TOKEN",
        "CD_E2E_SANDBOX_OWNER",
        "CD_E2E_FORK_OWNER",
        *sorted(EXPECTED_CONFIG_ENV_NAMES),
    }
    missing = sorted(item for item in required if item not in readme)
    assert missing == [], f"tests/e2e/README.md is missing required wording: {missing}"
    for stale in ("not provisioned", "never been executed", "product summary omits"):
        assert stale not in readme, f"tests/e2e/README.md keeps stale claim: {stale!r}"
    strategy = STRATEGY.read_text(encoding="utf-8")
    assert "tests/e2e/README.md" in strategy
    assert ".github/workflows/e2e-sandbox.yml" in strategy
    trace = TRACEABILITY.read_text(encoding="utf-8")
    assert ".github/workflows/e2e-sandbox.yml" in trace
    assert "49951271027" in trace and "29/29" in trace
    for stale in (
        "has never run live",
        "no live run has executed",
        "product exits silently",
        "product summary omits",
    ):
        assert stale not in trace, f"docs/TRACEABILITY.md keeps stale claim: {stale!r}"


def test_expected_live_test_count_matches_driver_functions() -> None:
    driver_files = sorted((REPO / "tests" / "e2e").glob("test_sandbox_*.py"))
    assert len(driver_files) == 7
    total = 0
    for path in driver_files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
                "test_"
            ):
                total += 1
    assert total == EXPECTED_LIVE_TESTS == 29
