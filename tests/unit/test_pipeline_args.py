"""Unit tests for the ``--allow-internal-errors`` flag (CON-78)."""

import pytest

from conventiondrift.pipeline.args import CliUsageError, parse_args


def test_flag_is_absent_by_default_on_both_subcommands() -> None:
    for command in ("check", "scan"):
        parsed = parse_args([command, "--repo", "."])
        assert parsed.allow_internal_errors is False


@pytest.mark.parametrize("command", ["check", "scan"])
def test_flag_parses_on_both_subcommands(command: str) -> None:
    parsed = parse_args([command, "--repo", ".", "--allow-internal-errors"])
    assert parsed.allow_internal_errors is True


def test_suggest_precedence_takes_no_flags() -> None:
    with pytest.raises(CliUsageError):
        parse_args(["suggest-precedence", "--allow-internal-errors"])
