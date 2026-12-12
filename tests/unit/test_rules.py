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


# --- CON-40 S2: AC-E.4, E.20, E.21 -----------------------------------------------------------

import render_support as rs  # noqa: E402

from conventiondrift.checkers import registry  # noqa: E402
from conventiondrift.model import Extraction, InstructionFile  # noqa: E402
from conventiondrift.rules.mapping import extract_rules  # noqa: E402


def _extract(*files: tuple[str, str, str]) -> Extraction:
    instructions = tuple(
        InstructionFile(
            path=path, data=text.encode("utf-8"), scope_dir=scope, via_paths_input=False
        )
        for path, scope, text in files
    )
    return extract_rules(instructions, rs.policy(), registry())


def test_ac_e_4_overlapping_scope_conflict() -> None:
    """AC-E.4: a root rule and a nested rule with disjoint preferences conflict."""
    extraction = _extract(
        ("AGENTS.md", "", "- Use requests for HTTP calls\n"),
        ("services/billing/AGENTS.md", "services/billing", "- Use httpx for HTTP calls\n"),
    )

    assert [(pair.rules, pair.checker) for pair in extraction.conflicts] == [
        (("AGENTS.md:1", "services/billing/AGENTS.md:1"), "http-client")
    ]


def test_ac_e_20_duplicate_merge_also_at() -> None:
    """AC-E.20: the same text on lines 3 and 20 is one rule at line 3 with also_at 20."""
    text = "# Rules\n\n- Use httpx for HTTP calls\n" + "\n" * 16 + "- Use httpx for HTTP calls\n"
    extraction = _extract(("AGENTS.md", "", text))

    assert [(rule.id, rule.line, rule.also_at) for rule in extraction.rules] == [
        ("AGENTS.md:3", 3, (20,))
    ]


def test_ac_e_21_same_file_conflict() -> None:
    """AC-E.21: 'Use requests' and 'Never use requests' in one file conflict."""
    text = "# Rules\n\n- Use requests for HTTP calls\n" + "\n" * 4 + "- Never use requests.\n"
    extraction = _extract(("AGENTS.md", "", text))

    assert [(pair.rules, pair.checker) for pair in extraction.conflicts] == [
        (("AGENTS.md:3", "AGENTS.md:8"), "http-client")
    ]
