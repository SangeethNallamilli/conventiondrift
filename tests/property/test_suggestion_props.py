"""AC-F6.4 property: a prohibition-only suggestion never invents a new prohibition (CON-40 S2)."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from conventiondrift.compare import suggest
from conventiondrift.model import Verdict
from conventiondrift.render.comment import render_comment
from unit import render_support as rs


def _side(print_sites: int, logging_sites: int):
    options = ["print"] * print_sites + ["logging"] * logging_sites
    sites = tuple(
        rs.site("src/app.py", line, 0, option, follows=option == "logging")
        for line, option in enumerate(options, 1)
    )
    return rs.side(logging_sites, len(options), verdict=Verdict.STALE, sites=sites)


@given(
    st.integers(min_value=1, max_value=40),
    st.integers(min_value=0, max_value=40),
)
@settings(max_examples=40, deadline=None)
def test_ac_f6_4_suggestion_never_prohibits_observed_majority(
    print_sites: int, logging_sites: int
) -> None:
    """AC-F6.4: prohibition-only keeps observed practice and never prohibits another option."""
    rule = rs.rule(
        "Never use print().",
        checker="logging",
        preferred=frozenset(),
        prohibited=frozenset({"print"}),
    )
    head = _side(print_sites, logging_sites)
    suggestion = suggest(rule, head)

    assert suggestion.kind == "remove-or-rewrite"
    assert suggestion.new_text is None
    body = render_comment(
        rs.result((rs.item(rule, head=head, suggestion=suggestion),)), previous_comment=False
    )
    assert body is not None
    assert "Never use logging" not in body
    assert "+ " not in body
    if print_sites > logging_sites:
        assert f"print: {print_sites} of {print_sites + logging_sites} sites" in body
