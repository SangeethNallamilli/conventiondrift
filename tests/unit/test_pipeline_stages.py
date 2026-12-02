"""T-028 M1: the stage skeleton and the builders T-028 owns (no pipeline logic yet)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from conventiondrift.pipeline import run_stages, stages
from conventiondrift.pipeline.builders import report_counts, window_for


@dataclass
class Add:
    name: str
    amount: int

    def run(self, state: int) -> int:
        return state + self.amount


def test_stages_run_in_order_and_record_their_names() -> None:
    result = run_stages(stages(Add("a", 1), Add("b", 2)), 0)
    assert result.state == 3
    assert result.completed == ("a", "b")


def test_a_raising_stage_stops_the_run_and_is_not_recorded() -> None:
    class Boom:
        name = "boom"

        def run(self, state: int) -> int:
            raise RuntimeError("no")

    with pytest.raises(RuntimeError):
        run_stages(stages(Add("a", 1), Boom()), 0)


def test_an_available_window_carries_its_end_and_days() -> None:
    end = datetime(2026, 11, 12, 15, 4, 5, tzinfo=UTC)
    window = window_for(end, 90)
    assert (window.available, window.end, window.days, window.unavailable_reason) == (
        True,
        end,
        90,
        None,
    )


@pytest.mark.parametrize(
    "kwargs",
    [{"end": None}, {"end": datetime(2026, 11, 12, tzinfo=UTC), "reason": "C8 failed"}],
)
def test_an_unavailable_window_is_a_modelled_state_not_an_empty_one(kwargs: dict) -> None:
    window = window_for(kwargs["end"], 90, reason=kwargs.get("reason"))
    assert window.available is False
    assert window.unavailable_reason == "no history"


def test_report_counts_split_stale_new_and_changed() -> None:
    def side(verdict: str) -> object:
        from conventiondrift.model import Counts, SideResult

        return SideResult(
            verdict=verdict,  # type: ignore[arg-type]
            sites=(),
            overall=Counts(0, 0, 0),
            recent=None,
            recent_unavailable_reason="no history",
        )

    from conventiondrift.model import Rule, RuleResult

    def rule(text: str) -> Rule:
        return Rule("AGENTS.md:9", "AGENTS.md", 9, (), text, text, None, None, "", False, False)

    base = RuleResult(
        "AGENTS.md:9",
        rule("a"),
        rule("a"),
        side("stale"),
        side("stale"),
        (),
        0,
        False,
        None,
        (),
        None,  # type: ignore[arg-type]
    )
    changed = RuleResult(
        "AGENTS.md:10",
        rule("b"),
        rule("c"),
        side("stale"),
        side("stale"),
        (),
        0,
        False,
        "made-stale-by-code",
        (),
        None,  # type: ignore[arg-type]
    )
    counts = report_counts([base, changed])
    assert (counts.stale, counts.new_stale) == (2, 1)
    assert (counts.rules_changed, counts.rules_unchanged) == (1, 1)
