"""I-4 Action-entry contract tests for exit 3 (internal error), exit 4 (refused) and 3 beats 1.

CON-99 adds the rows missing from the IC-I4 contract table. The expected values come from
I-4's CON-78 amendment and AC-N3.5, not from the implementation:

* An internal error exits 3 under every `fail-on`, including `none`. The Action has no
  opt-out: `--allow-internal-errors` is a CLI-only flag. The job summary still carries the
  `## Internal error` section naming the failing component.
* A `pull_request_target` trigger is refused with exit 4 and the exact fixed stderr line,
  with no GitHub request and no runner file written.
* When findings would fail the gate (exit 1) and an internal error also occurs, 3 wins.

Faults enter through the production `Components` seam with `conventiondrift_testkit`'s
`FaultyComponent`, and the runner environment is real: `action.main` reads and writes the
emulated `GITHUB_OUTPUT`, `GITHUB_STEP_SUMMARY` and `$RUNNER_TEMP` files.
"""

from __future__ import annotations

import dataclasses
import io
from pathlib import Path
from typing import Any

import pytest

from conventiondrift import action
from conventiondrift.checkers import registry
from conventiondrift.policy.yamlsafe import load_yaml
from conventiondrift_testkit import FaultyComponent, replace_checker
from conventiondrift_testkit.fake_gh import FakeGitHub
from fixtures import builders as fx
from unit import action_support

ACTION_YML = Path(__file__).resolve().parents[2] / "action.yml"
WITHHELD = "this part of the analysis could not finish; details are withheld"
INTERNAL_ERROR_SECTION = "## Internal error"
INTERNAL_ERROR_LINE = f"Internal error in `checker:logging`: ComponentError: {WITHHELD}"
REFUSED_STDERR = "`pull_request_target` is not supported. Nothing was read from the pull request.\n"


def _faulty_logging_checker(components: Any) -> Any:
    """Replace the logging checker with one that fails when it inspects the tree."""
    broken = replace_checker(
        registry(),
        "logging",
        lambda checker: FaultyComponent(checker, fail_on="ast_handlers"),
    )
    return dataclasses.replace(components, checkers=broken)


def _run_action(
    tmp_path: Path,
    *,
    fail_on: str = "none",
    event_name: str = "pull_request",
    hook: Any = None,
    extra_env: dict[str, str] | None = None,
    argv: list[str] | None = None,
) -> tuple[int, dict[str, str], FakeGitHub, bytes]:
    """Drive ``action.main`` on the AC-F5.1 PR; return exit, env, fake and sink stdout."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    assert fixture.pr is not None
    run_dir = tmp_path / "run"
    env = action_support.runner_env(
        run_dir,
        fixture.repo.path,
        inputs={"fail-on": fail_on, "sarif": "false", "comment": "false"},
        payload=fixture.pr.event_payload(repo_full_name="octo/demo"),
        event_name=event_name,
    )
    if extra_env:
        env.update(extra_env)
    fake = FakeGitHub(head_sha=fixture.pr.head, pr_number=fixture.pr.number)
    fake.allow_all_writes()
    stdout = io.BytesIO()
    components = fake.components(env=env, stdout=stdout)
    if hook is not None:
        components = hook(components)
    code = action.main(argv=argv, env=env, components=components)
    return code, env, fake, stdout.getvalue()


# --- IC-I4.12: internal error, Action entrypoint ---------------------------------------------


@pytest.mark.parametrize("fail_on", ["none", "new-stale", "any-stale"])
def test_i4_action_internal_error_exits_3_without_opt_out(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], fail_on: str
) -> None:
    """CON-99 / I-4: Action internal errors exit 3 and report; neither opt-out spelling works."""
    code, env, fake, sink_stdout = _run_action(
        tmp_path / fail_on,
        fail_on=fail_on,
        hook=_faulty_logging_checker,
        extra_env={"INPUT_ALLOW_INTERNAL_ERRORS": "true"},
        argv=["--allow-internal-errors"],
    )
    assert code == 3, (fail_on, action_support.summary(env))
    summary = action_support.summary(env)
    assert INTERNAL_ERROR_SECTION in summary, summary
    assert INTERNAL_ERROR_LINE in summary, summary
    assert "Traceback" not in summary
    assert "details are withheld" in summary
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Traceback" not in sink_stdout.decode("utf-8", errors="replace")
    assert fake.writes() == [], "comment: false and sarif: false must write nothing to GitHub"


def test_i4_action_metadata_has_no_internal_error_opt_out() -> None:
    """CON-99 / I-4: the Action interface declares no internal-error opt-out input or env var."""
    document = load_yaml(ACTION_YML.read_bytes())
    assert isinstance(document, dict), document
    inputs = document.get("inputs")
    assert isinstance(inputs, dict), inputs
    assert "allow-internal-errors" not in inputs
    assert not any("internal" in str(name).lower() for name in inputs), sorted(inputs)
    runs = document.get("runs")
    assert isinstance(runs, dict), runs
    steps = runs.get("steps")
    assert isinstance(steps, list) and steps, steps
    step = steps[0]
    assert isinstance(step, dict), step
    env = step.get("env")
    assert isinstance(env, dict), env
    assert not any("INTERNAL" in str(key).upper() for key in env), sorted(env)


# --- IC-I4.13: refused trigger ---------------------------------------------------------------


def test_i4_refused_trigger_exits_4_with_contract_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CON-99 / I-4 / AC-N3.5: pull_request_target exits 4 with the fixed message and no writes."""
    code, env, fake, sink_stdout = _run_action(
        tmp_path / "refused", event_name="pull_request_target"
    )
    assert code == 4, (code, action_support.summary(env))
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == REFUSED_STDERR, captured.err
    assert sink_stdout == b""
    assert fake.requests == [], "the refused trigger must make no GitHub request"
    assert Path(env["GITHUB_OUTPUT"]).read_text(encoding="utf-8") == ""
    assert action_support.summary(env) == ""
    assert action_support.artifacts(env) == {}


# --- IC-I4.14: exit 3 beats exit 1 -----------------------------------------------------------


@pytest.mark.parametrize("fail_on", ["new-stale", "any-stale"])
def test_i4_action_internal_error_beats_gating_findings_exit_1(
    tmp_path: Path, fail_on: str
) -> None:
    """CON-99 / I-4: 3 beats 1 when the same run has a gating finding and an internal error."""
    control, control_env, _, _ = _run_action(tmp_path / "control", fail_on=fail_on)
    assert control == 1, (fail_on, control, action_support.summary(control_env))
    assert INTERNAL_ERROR_SECTION not in action_support.summary(control_env)

    code, env, _, _ = _run_action(tmp_path / "fault", fail_on=fail_on, hook=_faulty_logging_checker)
    assert code == 3, (fail_on, code, action_support.summary(env))
    summary = action_support.summary(env)
    assert INTERNAL_ERROR_SECTION in summary, summary
    assert INTERNAL_ERROR_LINE in summary, summary
