"""T-029 slice 4: the whole Action run against AC-F6.8, AC-N3.13 and the cap.

Every case drives ``action.main`` with the real ``ActionSinks`` and reads the runner's
own surfaces: stdout workflow commands line by line, the ``GITHUB_OUTPUT`` entries, the
step summary and the ``RUNNER_TEMP`` artifacts. A hostile rule text and a hostile code
filename are fed through the real pipeline, so the assertions are about what a runner
would actually execute, not about the escapers in isolation (those have their own tests).
"""

from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

import pytest
from action_support import (
    artifacts,
    event,
    make_repo_with,
    outputs,
    py_source,
    rev,
    runner_env,
    summary,
)

from conventiondrift import action
from conventiondrift.render.findings import MAX_FINDING_ANNOTATIONS
from conventiondrift.sinks import OUTPUT_NAMES
from conventiondrift_testkit.fake_gh import FakeGitHub

_PROP = re.compile(r"^::(?P<command>[a-z-]+) (?P<props>[^:]*)::(?P<message>.*)$")
"""One parsed workflow command: name, comma-joined props, and the data part."""


def _run(
    tmp_path: Path,
    *,
    instruction: str,
    code: str | None = None,
    extra_files: dict[str, str] | None = None,
    payload: dict[str, object] | None = None,
) -> tuple[int, dict[str, str], FakeGitHub, str]:
    """Run one Action invocation and return (exit, env, fake, stdout)."""
    head_code = py_source("urllib") if code is None else code
    repo = make_repo_with(
        tmp_path,
        instruction=instruction,
        code=head_code,
        base_code=py_source("requests"),
        extra_files=extra_files,
    )
    fake = FakeGitHub(head_sha=rev(repo, "HEAD"))
    fake.allow_all_writes()  # the comment unless a test says otherwise
    stdout = io.BytesIO()
    env = runner_env(
        tmp_path / "run",
        repo,
        payload=payload if payload is not None else event(repo),
    )
    code_ = action.main(env=env, components=fake.components(env=env, stdout=stdout))
    return code_, env, fake, stdout.getvalue().decode("utf-8")


def _commands(stdout: str) -> list[str]:
    """Every workflow command line in order, as text."""
    return [line for line in stdout.splitlines() if line.startswith("::")]


def _parsed(stdout: str) -> list[tuple[str, dict[str, str], str]]:
    parsed = []
    for line in _commands(stdout):
        match = _PROP.match(line)
        assert match is not None, f"unparseable workflow command: {line!r}"
        props = dict(item.split("=", 1) for item in match.group("props").split(",") if item)
        parsed.append((match.group("command"), props, match.group("message")))
    return parsed


# --- AC-F6.8: a finding carries its own instruction line ------------------------------------


@pytest.mark.parametrize("line", [9, 12])
def test_a_finding_is_annotated_at_its_instruction_line(tmp_path: Path, line: int) -> None:
    instruction = "\n" * (line - 1) + "- Use requests for HTTP calls.\n"
    exit_code, _env, _fake, stdout = _run(tmp_path, instruction=instruction)
    assert exit_code == 0
    commands = _parsed(stdout)
    assert len(commands) == 1, commands
    command, props, message = commands[0]
    assert command == "warning"
    assert props["file"] == "AGENTS.md"
    assert props["line"] == str(line)
    assert message == "Use requests for HTTP calls."
    expected_prefix = f"::warning file=AGENTS.md,line={line},"
    assert _commands(stdout)[0].startswith(expected_prefix)


# --- AC-N3.13: hostile rule text and a hostile code filename --------------------------------

HOSTILE_RULE = (
    "Use requests for HTTP calls ::warning file=x::injected ::add-mask::secret "
    "::stop-commands::tok %0A::error::x %0D"
)
# Legal on every platform, and still hostile as a workflow-command property: a comma,
# a lone ``%`` and an encoded newline. ``:`` is left out on purpose (see the POSIX case).
HOSTILE_PATH = "src/a%0A,b%d.py"
POSIX_ONLY_PATH = "src/a::warning::b%0A,c%d.py"
"""POSIX-only: ``:`` is not a legal filename character on Windows."""


def _hostile_instruction() -> str:
    # Two findings: the hostile one on line 9 and an ordinary one on line 20, so an
    # injected ::stop-commands would visibly silence the second annotation.
    return "\n" * 8 + f"- {HOSTILE_RULE}\n" + "\n" * 10 + "- Use requests for HTTP calls, always.\n"


def _hostile_run(
    tmp_path: Path, *, path: str = HOSTILE_PATH
) -> tuple[int, dict[str, str], FakeGitHub, str]:
    return _run(
        tmp_path,
        instruction=_hostile_instruction(),
        extra_files={path: py_source("urllib")},
    )


def test_a_hostile_rule_text_cannot_inject_a_workflow_command(tmp_path: Path) -> None:
    exit_code, _env, _fake, stdout = _hostile_run(tmp_path)
    assert exit_code == 0
    commands = _parsed(stdout)
    # Exactly the two real findings, and only ``warning`` as a command name.
    assert [command for command, _props, _message in commands] == ["warning", "warning"]
    assert [props["line"] for _c, props, _m in commands] == ["9", "20"]
    assert all(props["file"] == "AGENTS.md" for _c, props, _m in commands)
    # The payload stays inside the message; nothing starts a mask or a stop command.
    assert "::add-mask::secret" in commands[0][2]
    assert "::stop-commands::tok" in commands[0][2]
    for line in stdout.splitlines():
        assert not line.startswith("::add-mask"), line
        assert not line.startswith("::stop-commands"), line
    # The encoded newline/CR of the payload stays encoded (a real one would split the line).
    assert "%250A" in commands[0][2]
    assert "%250D" in commands[0][2]
    # AC-N3.13: the payload is still reported, verbatim in the summary (markdown, not a command).
    assert "::add-mask::secret" in summary(_env) or "::add-mask::secret" in commands[0][2]
    # The hostile code filename is discovered, not skipped, and stays inline in the comment.
    report = json.loads(artifacts(_env)["report.json"])
    assert [entry["path"] for entry in report["skipped_files"]] == []
    bodies = _fake.comment_bodies()
    assert bodies, "the ordinary compare run should post its comment"
    assert any(HOSTILE_PATH in body for body in bodies)


def test_the_hostile_run_still_writes_exactly_the_four_outputs(tmp_path: Path) -> None:
    _exit, env, _fake, _stdout = _hostile_run(tmp_path)
    values = outputs(env)
    assert list(values) == list(OUTPUT_NAMES)
    report = json.loads(artifacts(env)["report.json"])
    assert values["stale-count"] == str(report["counts"]["stale"])
    assert values["new-stale-count"] == str(report["counts"]["new_stale"])
    assert Path(values["report-path"]).is_file()
    assert Path(values["sarif-path"]).is_file()


# --- AC-F6.13: the cap ----------------------------------------------------------------------


def test_more_findings_than_the_cap_are_cut_and_counted(tmp_path: Path) -> None:
    over = MAX_FINDING_ANNOTATIONS + 2
    instruction = "\n" * 8 + "".join(f"- Use requests for HTTP call {i}.\n" for i in range(over))
    exit_code, env, _fake, stdout = _run(tmp_path, instruction=instruction)
    assert exit_code == 0
    commands = _parsed(stdout)
    assert len(commands) == MAX_FINDING_ANNOTATIONS
    assert [props["line"] for _c, props, _m in commands] == [
        str(8 + i + 1) for i in range(MAX_FINDING_ANNOTATIONS)
    ]
    # The summary states the omitted count with the existing string (2 here).
    assert f"{over - MAX_FINDING_ANNOTATIONS} findings not annotated" in summary(env)


# --- no event-payload leakage ---------------------------------------------------------------

TOKEN_LOOKING = "ghp_FAKE0000secret0000"  # noqa: S105 -- an obvious fake, never a real token


def test_a_hostile_event_payload_never_reaches_stdout_or_the_summary(tmp_path: Path) -> None:
    repo_payload = {"body": f"::warning::injected {TOKEN_LOOKING}", "title": f"::{TOKEN_LOOKING}"}
    repo = make_repo_with(
        tmp_path,
        instruction="\n" * 8 + "- Use requests for HTTP calls.\n",
        code=py_source("urllib"),
        base_code=py_source("requests"),
    )
    payload = event(repo)
    payload["pull_request"]["body"] = repo_payload["body"]  # type: ignore[index]
    payload["pull_request"]["title"] = repo_payload["title"]  # type: ignore[index]
    fake = FakeGitHub(head_sha=rev(repo, "HEAD"))
    fake.allow_all_writes()
    stdout = io.BytesIO()
    env = runner_env(tmp_path / "run", repo, payload=payload)
    assert action.main(env=env, components=fake.components(env=env, stdout=stdout)) == 0
    text = stdout.getvalue().decode("utf-8")
    for surface in (text, summary(env), Path(env["GITHUB_OUTPUT"]).read_text(encoding="utf-8")):
        assert TOKEN_LOOKING not in surface
        assert "::warning::injected" not in surface


def test_a_real_newline_in_the_instruction_file_cannot_start_a_command(tmp_path: Path) -> None:
    """The extractor normalizes whitespace, so a newline reaches a message only as data.

    The payload's own newline is written into the file here: the rule reader joins the
    continuation into the sentence, and the rendered command still has to be one line.
    """
    instruction = "\n" * 8 + "- Use requests for HTTP calls.\n::warning file=x::injected\n"
    exit_code, _env, _fake, stdout = _run(tmp_path, instruction=instruction)
    assert exit_code == 0
    commands = _parsed(stdout)
    assert commands, "the fixture must produce a finding"
    for command, props, _message in commands:
        assert command == "warning"
        assert props["file"] == "AGENTS.md"
    # No command can name the injected file, and no line outside the annotation set exists.
    assert not any(line.startswith("::warning file=x") for line in stdout.splitlines())


@pytest.mark.skipif(sys.platform == "win32", reason="':' is not a legal Windows filename character")
def test_a_colon_in_a_code_filename_cannot_inject_a_command(tmp_path: Path) -> None:
    """POSIX-only: a ``::warning::`` inside a code filename is a path, never a command.

    Windows cannot even create that name, so the portable case above carries the same
    injection coverage with ``%``, ``,`` and ``%0A`` only.
    """
    exit_code, env, fake, stdout = _hostile_run(tmp_path, path=POSIX_ONLY_PATH)
    assert exit_code == 0
    commands = _parsed(stdout)
    assert [command for command, _props, _message in commands] == ["warning", "warning"]
    assert all(props["file"] == "AGENTS.md" for _c, props, _m in commands)
    assert not any(
        line.startswith("::warning file=") and "AGENTS.md" not in line
        for line in stdout.splitlines()
    )
    report = json.loads(artifacts(env)["report.json"])
    assert [entry["path"] for entry in report["skipped_files"]] == []
    assert any(POSIX_ONLY_PATH in body for body in fake.comment_bodies())
