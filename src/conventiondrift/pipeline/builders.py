"""Small pure builders for the structs T-028 owns (D-TL-85, D-TL-86; report counts, I-9)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from conventiondrift.model import ReportCounts, RuleResult, Window

__all__ = ["report_counts", "window_for"]


def window_for(end: datetime | None, days: int, *, reason: str | None = None) -> Window:
    """The recent-adherence window, with "no history" as a modelled state (T-028 ruling).

    ``end=None`` or a ``reason`` means the window is unavailable: the summary then says recent
    adherence is unavailable for every rule instead of rendering an empty window as "zero recent
    sites". ``end`` must be timezone-aware when present (``Window`` enforces it).
    """
    if end is None or reason is not None:
        return Window(end=end, days=days, available=False, unavailable_reason="no history")
    return Window(end=end, days=days, available=True, unavailable_reason=None)


def report_counts(
    rule_results: Iterable[RuleResult], *, conflicts_incomplete: int = 0
) -> ReportCounts:
    """I-9 counts from the compared results.

    ``stale`` counts every Stale head side; ``new_stale`` only PR-caused cases (a finding case),
    so pre-existing stale rules are counted but never gated; ``rules_changed``/``rules_unchanged``
    split on whether the instruction text moved.
    """
    stale = new_stale = changed = unchanged = 0
    for item in rule_results:
        verdict = item.head.verdict if item.head is not None else None
        if verdict is not None and str(getattr(verdict, "value", verdict)) == "stale":
            stale += 1
            if item.case is not None:
                new_stale += 1
        if item.base_rule is not None and item.head_rule is not None:
            if item.base_rule.normalized_text != item.head_rule.normalized_text:
                changed += 1
            else:
                unchanged += 1
    return ReportCounts(
        stale=stale,
        new_stale=new_stale,
        rules_changed=changed,
        rules_unchanged=unchanged,
        conflicts_incomplete=conflicts_incomplete,
    )
