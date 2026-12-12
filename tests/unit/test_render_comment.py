"""AC-F6.3 to F6.5 at the comment renderer boundary (CON-40 slice S2).

The tie/swap/prohibition wording comes from ``compare.suggest`` over real site results, so
these tests fail if either the suggestion rule or the renderer drifts.
"""

from __future__ import annotations

import re

import pytest
import render_support as rs

from conventiondrift.compare import suggest
from conventiondrift.model import CausingFile, ReportCounts, SideResult, Suggestion, Verdict
from conventiondrift.render.comment import finding_lines, render_comment

_COUNT_LINE = re.compile(
    r"^\d+ rules? changed status · \d+ unchanged · details in the job summary$"
)


def _side(options: list[str], follows: set[str]) -> SideResult:
    sites = tuple(
        rs.site("src/app.py", line, 0, option, follows=option in follows)
        for line, option in enumerate(options, 1)
    )
    following = sum(1 for option in options if option in follows)
    return rs.side(following, len(options), verdict=Verdict.STALE, sites=sites)


# --- AC-F6.4 ---------------------------------------------------------------------------------


def test_ac_f6_4_tie_names_both() -> None:
    """AC-F6.4: a tie names both options and proposes no single replacement."""
    rule = rs.rule("Use requests for HTTP calls.", preferred=frozenset({"requests"}))
    head = _side(["httpx"] * 10 + ["aiohttp"] * 10, follows=set())
    suggestion = suggest(rule, head)
    assert suggestion.kind == "tie"
    item = rs.item(rule, head=head, suggestion=suggestion)

    body = render_comment(rs.result((item,)), previous_comment=False)

    assert body is not None
    assert "No single replacement:" in body
    assert "httpx" in body and "aiohttp" in body
    assert "tied at 10 sites each" in body
    assert "Suggested fix:" not in body


def test_ac_f6_4_two_option_rule_swaps_both() -> None:
    """AC-F6.4: "Use logging, not print." becomes "Use print, not logging."."""
    rule = rs.rule(
        "Use logging, not print.",
        checker="logging",
        preferred=frozenset({"logging"}),
        prohibited=frozenset({"print"}),
    )
    head = _side(["logging"] * 2 + ["print"] * 18, follows={"logging"})
    suggestion = suggest(rule, head)
    assert suggestion.kind == "replace"
    assert suggestion.new_text == "Use print, not logging."
    item = rs.item(rule, head=head, suggestion=suggestion)

    body = render_comment(rs.result((item,)), previous_comment=False)

    assert body is not None
    assert "Suggested fix:" in body
    assert "- Use logging, not print." in body
    assert "+ Use print, not logging." in body


def test_ac_f6_4_prohibition_only_never_inverted() -> None:
    """AC-F6.4: a prohibition-only rule shows observed practice and no new prohibition."""
    rule = rs.rule(
        "Never use print().",
        checker="logging",
        preferred=frozenset(),
        prohibited=frozenset({"print"}),
    )
    head = _side(["logging"] * 2 + ["print"] * 18, follows={"logging"})
    suggestion = suggest(rule, head)
    assert suggestion.kind == "remove-or-rewrite"
    assert suggestion.new_text is None
    item = rs.item(rule, head=head, suggestion=suggestion)

    body = render_comment(rs.result((item,)), previous_comment=False)

    assert body is not None
    assert "Observed now: print: 18 of 20 sites" in body
    assert "Consider removing or rewriting this rule." in body
    assert "Never use logging" not in body
    assert "+ " not in body


# --- AC-F6.3 ---------------------------------------------------------------------------------


def test_ac_f6_3_why_single_sentence() -> None:
    """AC-F6.3: the why paragraph has exactly one sentence-terminating period."""
    rule = rs.rule()
    item = rs.item(rule, causing=(CausingFile("src/api/client.py", -3, 3),))

    assert item.head is not None
    lines = finding_lines(item, rule, item.head)
    start = lines.index("Agents treat this file as an instruction and will likely")
    why = lines[start : start + 2]

    assert " ".join(why).endswith("reintroduce requests in future changes.")
    assert " ".join(why).count(".") == 1


# --- AC-F6.5 ---------------------------------------------------------------------------------


@pytest.mark.parametrize("mixed", [False, True], ids=["confirmation-only", "mixed"])
def test_ac_f6_5_count_line_regex(mixed: bool) -> None:
    """AC-F6.5: the last non-empty line is the count line, for confirmation-only and mixed."""
    fixed = rs.item(
        rs.rule("Use logging, not print.", line=9),
        case="fixed",
        base=rs.side(2, 20, verdict=Verdict.STALE),
        head=rs.side(18, 20, verdict=Verdict.HOLDS),
        suggestion=Suggestion("none", None, (), None),
    )
    items = (fixed,) if not mixed else (rs.item(), fixed)
    counts = ReportCounts(1, 1, len(items), 0, 0, 0)
    result = rs.result(items, counts=counts)

    body = render_comment(result, previous_comment=False)

    assert body is not None
    assert _COUNT_LINE.match(body.rstrip("\n").splitlines()[-1])
