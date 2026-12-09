"""AC-F4.8 unit counterpart: a recognized rule with no matching checker.

The spec case (``tests/spec/test_ac_f4_verdicts.py``) proves the same verdict through
``side_result``. This unit case pins the rule-side contract directly: no checker, no
match, no sites counted, and ``recent`` does not apply (I-13).
"""

from __future__ import annotations

from conventiondrift.model import Counts, Rule, Site, Verdict
from conventiondrift.policy.config import DEFAULT_THRESHOLDS
from conventiondrift.verdicts import side_result


def test_ac_f4_8_no_checker_not_verifiable() -> None:
    """AC-F4.8: a recognized rule that no checker matches is Not verifiable."""
    rule = Rule(
        id="AGENTS.md:1",
        file="AGENTS.md",
        line=1,
        also_at=(),
        text="Use GraphQL for queries.",
        normalized_text="use graphql for queries.",
        checker=None,
        match=None,
        scope_dir="",
        ignored=False,
        disabled=False,
    )
    sites = (Site(file="src/a.py", line=1, col=0, option="graphql"),)

    result = side_result(
        rule,
        sites,
        options=frozenset({"graphql"}),
        recent_lines=None,
        thresholds=DEFAULT_THRESHOLDS,
    )

    assert result.verdict is Verdict.NOT_VERIFIABLE
    assert result.overall == Counts(following=0, contradicting=0, relevant=0)
    assert result.sites == ()
    assert result.recent is None
    assert result.recent_unavailable_reason is None
