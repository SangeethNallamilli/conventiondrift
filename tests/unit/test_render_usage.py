"""I-4: the usage line names the run's real subcommand, and resolves stderr at call time."""

from __future__ import annotations

import io

import pytest

from conventiondrift.core import UsageErrorOutcome
from conventiondrift.render.usage import render_action_usage_error, render_usage_error


@pytest.mark.parametrize("command", ["check", "scan", "suggest-precedence"])
def test_the_usage_line_names_the_invoked_subcommand(command: str) -> None:
    out = io.StringIO()
    render_usage_error(
        UsageErrorOutcome(message="the --previous-comment path does not exist", command=command),
        out,
    )
    lines = out.getvalue().splitlines()
    assert lines[0].startswith(f"usage: conventiondrift {command} "), lines
    assert lines[0] != "usage: conventiondrift check", "never a hardcoded subcommand"
    assert lines[-1] == "conventiondrift: error: the --previous-comment path does not exist"


def test_an_unknown_command_falls_back_to_the_top_level_synopsis() -> None:
    out = io.StringIO()
    render_usage_error(UsageErrorOutcome(message="the head revision could not be resolved"), out)
    first = out.getvalue().splitlines()[0]
    # The synopsis lists every subcommand the parser accepts; T-032 added the third.
    assert first == "usage: conventiondrift [-h] {check,scan,suggest-precedence} ...", first


def test_stderr_is_resolved_at_call_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """A redirected ``sys.stderr`` must be honoured (the default is not bound at import)."""
    redirected = io.StringIO()
    monkeypatch.setattr("sys.stderr", redirected)
    render_usage_error(UsageErrorOutcome(message="boom", command="scan"))
    assert "conventiondrift: error: boom" in redirected.getvalue()


def test_an_empty_message_keeps_the_legacy_single_newline() -> None:
    out = io.StringIO()
    render_usage_error(UsageErrorOutcome(), out)
    assert out.getvalue() == "\n"


def test_an_outcome_that_already_carries_the_usage_line_is_written_verbatim() -> None:
    out = io.StringIO()
    render_usage_error(
        UsageErrorOutcome(message="usage: conventiondrift check\nconventiondrift: error: x"), out
    )
    assert out.getvalue() == "usage: conventiondrift check\nconventiondrift: error: x\n"


# --- the Action entry: one error line, never a synopsis ------------------------------------


def test_the_action_renderer_writes_one_line_and_no_synopsis() -> None:
    out = io.StringIO()
    render_action_usage_error(
        UsageErrorOutcome(message="the head revision could not be resolved"), out
    )
    text = out.getvalue()
    assert text == "conventiondrift: error: the head revision could not be resolved\n"
    assert "usage:" not in text


def test_the_action_renderer_does_not_re_prefix_a_usage_message() -> None:
    """A message that already carries a usage line is written once, verbatim.

    No production path sends one to the Action entry; the rule exists so this renderer can
    never add a synopsis of its own and produce two usage lines.
    """
    out = io.StringIO()
    message = "usage: conventiondrift check [-h] ..."
    render_action_usage_error(UsageErrorOutcome(message=message), out)
    text = out.getvalue()
    assert text == f"conventiondrift: error: {message}\n"
    assert text.count("usage:") == 1


def test_the_action_renderer_honours_an_explicit_file_and_a_redirected_stderr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    explicit = io.StringIO()
    render_action_usage_error(UsageErrorOutcome(message="boom"), explicit)
    assert explicit.getvalue() == "conventiondrift: error: boom\n"

    redirected = io.StringIO()
    monkeypatch.setattr("sys.stderr", redirected)
    render_action_usage_error(UsageErrorOutcome(message="redirected"))
    assert redirected.getvalue() == "conventiondrift: error: redirected\n"
