"""Small pure builders for the structs T-028 owns (D-TL-85, D-TL-86; report counts, I-9)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Literal

from conventiondrift.model import Case, ReportCounts, RuleResult, Verdict, Window
from conventiondrift.render.context import RenderContext, WindowAnchor

__all__ = [
    "NEW_STALE_CASES",
    "render_context",
    "report_counts",
    "window_anchor",
    "window_for",
]

#: The C10 cases a PR caused; only these count as a ``new-stale`` finding (I-9, I-13 C10 ruling 7).
NEW_STALE_CASES: tuple[Case, ...] = ("made-stale-by-code", "stale-rule-added")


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
    rule_results: Iterable[RuleResult],
    *,
    conflicts_incomplete: int = 0,
    compared: bool = True,
) -> ReportCounts:
    """I-9 counts from the compared results.

    ``stale`` counts every Stale head side; ``new_stale`` only PR-caused cases (a finding case),
    so pre-existing stale rules are counted but never gated. ``rules_changed``/``rules_unchanged``
    split on whether the rule's STATUS changed, which is what the comment renders ("N changed
    status"): a rule whose verdict moved, or that the PR added or removed, is changed even when
    its text did not move. Outside compare mode there is no previous status to differ from, so
    every rule is unchanged (``compared=False``).
    """
    stale = new_stale = changed = unchanged = 0
    for item in rule_results:
        # An ignored rule keeps its verdict in the report but never counts or gates, by
        # construction here rather than by a caller remembering to filter it (T-028 ruling).
        if _ignored(item):
            continue
        verdict = item.head.verdict if item.head is not None else None
        # ``Verdict`` is a StrEnum of the exact I-9 strings, so identity is the exact test.
        if verdict is Verdict.STALE:
            stale += 1
            # Only the two cases this PR caused are findings. ``pre-existing-stale`` is a
            # stale head rule, so it counts in ``stale`` but must never gate ``new-stale``
            # (I-9, AC-F5.6, AC-F7.2).
            if item.case in NEW_STALE_CASES:
                new_stale += 1
        if not compared:
            unchanged += 1
        elif item.base is not None and item.head is not None:
            if item.base.verdict is item.head.verdict:
                unchanged += 1
            else:
                changed += 1
        else:
            changed += 1  # the PR added this rule, or removed it: its status changed
    return ReportCounts(
        stale=stale,
        new_stale=new_stale,
        rules_changed=changed,
        rules_unchanged=unchanged,
        conflicts_incomplete=conflicts_incomplete,
    )


def _ignored(item: RuleResult) -> bool:
    rule = item.head_rule or item.base_rule
    return bool(rule is not None and rule.ignored)


def window_anchor(window: Window, sha: str) -> WindowAnchor | None:
    """The summary's window display fields, or ``None`` when the window is unavailable.

    ``sha`` is the commit the window ends at (the analysed head in compare and head-only, the
    reader's ``HEAD`` in scan). It is always named: a summary that says "PR head " with no commit
    cannot tell the reader which revision the window was measured from (D-TL-85).
    """
    if not window.available or window.end is None:
        return None
    return WindowAnchor(sha=sha, iso=window.end.isoformat(), days=window.days)


def render_context(
    *,
    mode: str,
    analyzed_sha: str,
    head_kind: str | None,
    read_only_reason: Literal["fork", "dependabot", "unreadable"] | None,
    analyzer_python: str,
    policy_source: str,
    window: Window,
    python_files_found: bool,
) -> RenderContext:
    """Build C11's frozen input from decided facts; the only place T-028 assembles it."""
    return RenderContext(
        mode=mode,  # type: ignore[arg-type]
        analyzed_sha=analyzed_sha,
        head_kind=head_kind,  # type: ignore[arg-type]
        read_only_reason=read_only_reason,
        analyzer_python=analyzer_python,
        policy_source=policy_source,  # type: ignore[arg-type]
        window_anchor=window_anchor(window, analyzed_sha),
        python_files_found=python_files_found,
    )
