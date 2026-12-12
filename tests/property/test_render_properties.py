"""Generated comment bounds: count line, tone and the 65,536-character cap (CON-40 S2)."""

from __future__ import annotations

import re

from hypothesis import given, settings
from hypothesis import strategies as st

from conventiondrift.model import CausingFile, ReportCounts, Suggestion, Verdict
from conventiondrift.render.comment import MAX_COMMENT_CHARS, render_comment
from unit import render_support as rs

_COUNT_LINE = re.compile(
    r"^\d+ rules? changed status · \d+ unchanged · details in the job summary$"
)
_BANNED = (
    "wrong",
    "incorrect",
    "violat",
    "bad",
    "mistake",
    "fault",
    "blame",
    "you must",
    "your code is",
)
_QUOTED = re.compile(r'`[^`]*`|"[^"]*"')


def _finding(index: int) -> object:
    rule = rs.rule(text=f"Use requests for HTTP calls {index}.", line=index)
    return rs.item(
        rule,
        causing=(CausingFile("src/api/client.py", -1, 1),),
        suggestion=rs.replace(f"Use httpx for HTTP calls {index}.", ("httpx", 1)),
    )


def _fixed(index: int) -> object:
    rule = rs.rule(text=f"Use logging, not print {index}.", line=index)
    return rs.item(
        rule,
        case="fixed",
        base=rs.side(2, 20, verdict=Verdict.STALE),
        head=rs.side(18, 20, verdict=Verdict.HOLDS),
        suggestion=Suggestion("none", None, (), None),
    )


def _result(findings: int, fixed: int) -> object:
    items = tuple(
        sorted(
            [
                *(_finding(index) for index in range(1, findings + 1)),
                *(_fixed(index) for index in range(1, fixed + 1)),
            ],
            key=lambda item: (item.base_rule.file, item.base_rule.line),
        )
    )
    counts = ReportCounts(
        stale=findings,
        new_stale=findings,
        rules_changed=len(items),
        rules_unchanged=0,
    )
    return rs.result(items, counts=counts)


@given(st.integers(min_value=0, max_value=6), st.integers(min_value=0, max_value=2))
@settings(max_examples=30, deadline=None)
def test_ac_f6_5_count_line_always_last(findings: int, fixed: int) -> None:
    """AC-F6.5: every body with a finding or a confirmation ends with the count line."""
    if findings == 0 and fixed == 0:
        return
    body = render_comment(_result(findings, fixed), previous_comment=False)

    assert body is not None
    assert _COUNT_LINE.match(body.rstrip("\n").splitlines()[-1])


@given(st.integers(min_value=1, max_value=8))
@settings(max_examples=20, deadline=None)
def test_ac_f6_6_tone_word_list_generated(count: int) -> None:
    """AC-F6.6: generated bodies never contain a banned blame word outside quoted text."""
    body = render_comment(_result(count, 0), previous_comment=False)

    assert body is not None
    text = _QUOTED.sub("", body).lower()
    for word in _BANNED:
        assert word not in text


@given(st.integers(min_value=1, max_value=400))
@settings(max_examples=8, deadline=None)
def test_ac_e_13_comment_length_bound(count: int) -> None:
    """AC-E.13: a generated body never exceeds GitHub's 65,536-character limit."""
    body = render_comment(_result(count, 0), previous_comment=False)

    assert body is not None
    assert len(body) <= MAX_COMMENT_CHARS
    assert _COUNT_LINE.match(body.rstrip("\n").splitlines()[-1])
