"""Unit tests for ``render.precedence`` and the ``suggest-precedence`` route (AC-F8.1).

The spec tests run the command as a subprocess, which coverage.py does not measure;
these in-process tests cover the renderer and the entry-point branch, and pin the
pieces of the text the contract names (the sentence, its source, a location).
"""

from __future__ import annotations

import pytest

from conventiondrift.cli import main
from conventiondrift.pipeline.args import (
    SUGGEST_PRECEDENCE,
    build_subparser_names,
    parse_args,
)
from conventiondrift.render.precedence import (
    ATTRIBUTION,
    INSTRUCTION_FILES,
    PRECEDENCE_SENTENCE,
    render_suggestion,
)


def test_the_sentence_is_one_line_of_plain_prose() -> None:
    assert "\n" not in PRECEDENCE_SENTENCE
    assert PRECEDENCE_SENTENCE.startswith("When a repository's documentation")
    assert PRECEDENCE_SENTENCE.endswith("the documentation and the code.")


def test_the_attribution_names_the_three_required_parts() -> None:
    for part in ("Xu", "Wu", "arXiv:2610.30571"):
        assert part in ATTRIBUTION, part


def test_the_locations_include_the_three_instruction_files() -> None:
    assert set(INSTRUCTION_FILES) >= {"AGENTS.md", "CLAUDE.md", ".github/copilot-instructions.md"}


def test_the_rendered_text_starts_with_the_sentence() -> None:
    text = render_suggestion()
    assert text.splitlines()[0] == PRECEDENCE_SENTENCE
    assert text.endswith("\n")
    assert "\x1b[" not in text  # no ANSI
    # Exactly one concrete location is needed by the contract; all three are offered.
    assert any(name in text for name in INSTRUCTION_FILES)


@pytest.mark.parametrize("name", INSTRUCTION_FILES)
def test_every_offered_location_appears_in_the_text(name: str) -> None:
    assert name in render_suggestion()


def test_main_prints_the_suggestion_and_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([SUGGEST_PRECEDENCE]) == 0
    captured = capsys.readouterr()
    assert captured.out == render_suggestion()
    assert captured.err == ""


def test_main_rejects_an_unknown_flag_for_the_new_command(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([SUGGEST_PRECEDENCE, "--no-such-flag-cd"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    first_line = captured.err.splitlines()[0]
    assert first_line.startswith(f"usage: conventiondrift {SUGGEST_PRECEDENCE}")
    assert "conventiondrift: error:" in captured.err


def test_the_command_is_parsed_without_a_repository() -> None:
    parsed = parse_args([SUGGEST_PRECEDENCE])
    assert parsed.command == SUGGEST_PRECEDENCE
    assert parsed.repo is None


def test_the_command_is_in_the_synopsis() -> None:
    assert SUGGEST_PRECEDENCE in build_subparser_names()
