"""S3: scope/option filtering and the before/after classification."""

from __future__ import annotations

from types import MappingProxyType
from typing import get_args

import pytest

from conventiondrift.checkers import registry
from conventiondrift.checkers.pool import Analysis
from conventiondrift.model import (
    CheckerId,
    CheckerPolicy,
    Policy,
    Rule,
    RuleMatch,
    Site,
    Thresholds,
    Verdict,
)
from conventiondrift.pipeline.verdicts import compare_sides, rule_sites, side_results

SITE = Site


def _policy() -> Policy:
    return Policy(
        effective_fail_on="none",
        gated=False,
        source="base",
        history_days=90,
        thresholds=Thresholds(80, 20, 20, 50, 70, 5),
        excludes=(),
        max_file_bytes=1048576,
        checkers=MappingProxyType({cid: CheckerPolicy(True, ()) for cid in get_args(CheckerId)}),
        ignores=(),
        markers=MappingProxyType({}),
        paths=None,
        comment=True,
        sarif=True,
        after_merge_notes=(),
        notes=(),
    )


def _rule(scope: str = "") -> Rule:
    return Rule(
        "AGENTS.md:9",
        "AGENTS.md",
        9,
        (),
        "Use requests for HTTP calls",
        "use requests for http calls",
        "http-client",
        RuleMatch(frozenset({"requests"}), frozenset(), 1),
        scope,
        False,
        False,
    )


def _analysis(*sites: Site) -> Analysis:
    return Analysis(
        py_sites=MappingProxyType({"http-client": {"src/a.py": tuple(sites)}}),
        manifest_sites=MappingProxyType({}),
        skipped=(),
        failed=(),
    )


def test_scope_and_options_filter_the_sites_per_side() -> None:
    inside = Site("src/a.py", 1, 0, "requests")
    outside = Site("tests/b.py", 1, 0, "requests")
    other_option = Site("src/c.py", 1, 0, "urllib")  # a real http-client option
    unknown = Site("src/d.py", 1, 0, "bogus")  # not an option: dropped by C9
    analysis = _analysis(inside, outside, other_option, unknown)
    assert set(rule_sites(_rule(scope="src"), analysis)) == {inside, other_option, unknown}
    # scope is S3's filter; C9 then drops the unknown option and counts the rest
    (pair,) = side_results([_rule(scope="src")], analysis, _policy(), registry())
    counts = pair[1].overall
    assert (counts.following, counts.relevant) == (1, 2)  # urllib contradicts, bogus dropped


def _sites(option: str, count: int = 6) -> tuple[Site, ...]:
    # min_sites is 5, so a side needs at least that many relevant sites to reach a verdict.
    return tuple(Site("src/a.py", line, 0, option) for line in range(1, count + 1))


def test_a_rule_that_stops_being_followed_is_classified_by_value() -> None:
    rule = _rule(scope="src")
    base = side_results([rule], _analysis(*_sites("urllib")), _policy(), registry())
    head = side_results([rule], _analysis(*_sites("requests")), _policy(), registry())
    assert base[0][1].verdict is Verdict.STALE  # the premise, asserted not assumed
    assert head[0][1].verdict is Verdict.HOLDS
    (result,) = compare_sides(base, head, [("M", None, "src/a.py")])
    assert result.case == "fixed"  # base Stale -> head Holds, changed by code


def test_impossible_thresholds_surface_as_a_component_error() -> None:
    from conventiondrift.errors import ComponentError

    policy = _policy()
    bad = Policy(
        effective_fail_on="none",
        gated=False,
        source="base",
        history_days=90,
        thresholds=Thresholds(80, 20, 20, 50, 70, 0),
        excludes=(),
        max_file_bytes=1048576,
        checkers=policy.checkers,
        ignores=(),
        markers=MappingProxyType({}),
        paths=None,
        comment=True,
        sarif=True,
        after_merge_notes=(),
        notes=(),
    )
    with pytest.raises(ComponentError) as caught:
        side_results(
            [_rule(scope="src")], _analysis(Site("src/a.py", 1, 0, "requests")), bad, registry()
        )
    assert caught.value.component == "verdicts"
    assert "AGENTS.md:9" in caught.value.message  # the failing rule is named, not anonymous


def test_a_disabled_rule_gets_no_verdict_and_cannot_gate() -> None:
    """I-13: a disabled rule is dropped before C9, so it can never produce a Stale finding."""
    from dataclasses import replace

    from conventiondrift.pipeline.builders import report_counts

    rule = replace(_rule(scope="src"), disabled=True)
    rows = side_results([rule], _analysis(*_sites("urllib")), _policy(), registry())
    assert rows == ()  # no verdict at all, not a Not-verifiable placeholder
    counts = report_counts(compare_sides(None, rows, ()))
    assert (counts.stale, counts.new_stale) == (0, 0)


def test_c6_conflicts_reach_the_compared_result() -> None:
    """C10 must be told each side's ConflictIndex, or every rule reads as conflict-free."""
    from dataclasses import replace

    from conventiondrift.model import ConflictIndex, Rule, RuleMatch

    preferred = _rule(scope="src")
    prohibited = replace(
        preferred,
        id="AGENTS.md:12",
        line=12,
        text="Do not use requests for HTTP calls",
        normalized_text="do not use requests for http calls",
        match=RuleMatch(frozenset(), frozenset({"requests"}), 1),
    )
    index = ConflictIndex(
        ids=((prohibited.id,), (preferred.id,)),
        keys=(
            ("http-client", frozenset(), frozenset({"requests"}), "src"),
            ("http-client", frozenset({"requests"}), frozenset(), "src"),
        ),
        adjacent=((1,), (0,)),
    )
    rows = compare_sides(
        side_results([preferred], _analysis(*_sites("urllib")), _policy(), registry()),
        side_results([prohibited], _analysis(*_sites("urllib")), _policy(), registry()),
        (("M", None, "src/a.py"),),
        base_conflicts=index,
        head_conflicts=index,
    )
    assert isinstance(prohibited, Rule)
    assert [row.conflict_with for row in rows if row.conflict_with]
    assert all(row.conflict_with_total >= 1 for row in rows if row.conflict_with)
