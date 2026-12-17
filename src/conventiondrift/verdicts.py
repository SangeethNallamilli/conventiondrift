"""C9 verdict engine: counts plus thresholds give one verdict per rule per side.

Pure (DESIGN §1, I-11 C9): no I/O, no subprocess, no clock. Everything is
integer math on site counts; percentages exist only for display and are
computed by C11 (I-9, I-13 ``Counts``). It never raises for I-6-valid
thresholds and consistent ``Counts``. ``decide()`` raises ``ValueError`` when
``min_sites < 1``, ``holds < 1``, or a count has ``following`` outside
``0..relevant`` or ``following + contradicting != relevant`` (I-13
``decide()`` guards). T-028 turns that into ``ComponentError("verdicts")``.

The algorithm is DESIGN §10 S1, applied in its fixed order:

1. No checker, or ambiguous: Not verifiable.
2. ``relevant < min-sites``: Insufficient data.
3. ``overall >= holds``: Holds.
4. Recent available (at least one recent relevant site):
   Stale if ``overall < stale.overall`` and ``recent < stale.recent``;
   else Migrating if ``overall < migrating.overall`` and ``recent >= migrating.recent``;
   else Contested.
5. Recent unavailable: Stale if ``overall < stale.overall``, else Contested.
   Migrating is unreachable here, because it needs recent adherence (AC-F4.12).

Threshold validation (``stale.overall <= migrating.overall <= holds`` and
``stale.recent <= migrating.recent``, falling back to defaults, and the I-6
ranges) is C5's job. ``decide()`` still guards ``min_sites >= 1``,
``holds >= 1`` and count consistency, and raises ``ValueError`` otherwise
(I-13).
"""

from collections.abc import Iterable, Sequence
from collections.abc import Set as AbstractSet
from typing import Literal

from conventiondrift.model import (
    Counts,
    Rule,
    RuleMatch,
    SideResult,
    Site,
    SiteResult,
    Thresholds,
    TrustedSiteResults,
    Verdict,
)

__all__ = ["decide", "follows", "pct_ge", "side_result"]

RecentUnavailableReason = Literal["no history", "no relevant sites in the window"]


def pct_ge(following: int, relevant: int, threshold: int) -> bool:
    """True when ``following / relevant`` is at least ``threshold`` percent.

    Exact integer form from S1 and I-9: ``following*100 >= threshold*relevant``.
    With ``relevant == 0`` this is ``0 >= 0``, i.e. True; step 2 normally stops an
    empty count before any threshold is compared.
    """
    return following * 100 >= threshold * relevant


def _counts_are_consistent(counts: Counts) -> bool:
    return (
        0 <= counts.following <= counts.relevant
        and counts.following + counts.contradicting == counts.relevant
    )


def _require_decidable(overall: Counts, recent: Counts | None, thresholds: Thresholds) -> None:
    """Raise ValueError for inputs I-13 forbids ``decide()`` to verdict on."""
    if thresholds.min_sites < 1 or thresholds.holds < 1:
        raise ValueError("thresholds.min_sites and thresholds.holds must be >= 1")
    if not _counts_are_consistent(overall):
        raise ValueError("overall counts are inconsistent")
    if recent is not None and not _counts_are_consistent(recent):
        raise ValueError("recent counts are inconsistent")


def follows(option: str, match: RuleMatch) -> bool:
    """I-10: a site follows when its option is preferred, or, when nothing is
    preferred, when its option is not prohibited. Otherwise it contradicts."""
    if match.preferred:
        return option in match.preferred
    return option not in match.prohibited


def decide(
    *,
    verifiable: bool,
    overall: Counts,
    recent: Counts | None,
    thresholds: Thresholds,
) -> Verdict:
    """Apply S1 in its fixed order.

    ``recent`` is None when recent adherence is unavailable (no history, or no
    relevant site in the window). A ``Counts`` with zero relevant sites is treated
    the same way, since S1 defines "available" as at least one recent relevant site.

    Raises ``ValueError`` (I-13 ``decide()`` guards) for ``min_sites < 1``,
    ``holds < 1``, or inconsistent counts. That error never becomes a verdict,
    including Not verifiable. T-028 maps it to ``ComponentError("verdicts")``.
    """
    _require_decidable(overall, recent, thresholds)
    t = thresholds
    if not verifiable:
        return Verdict.NOT_VERIFIABLE
    if overall.relevant < t.min_sites:
        return Verdict.INSUFFICIENT
    if pct_ge(overall.following, overall.relevant, t.holds):
        return Verdict.HOLDS
    overall_below_stale = not pct_ge(overall.following, overall.relevant, t.stale_overall)
    if recent is None or recent.relevant < 1:
        return Verdict.STALE if overall_below_stale else Verdict.CONTESTED
    if overall_below_stale and not pct_ge(recent.following, recent.relevant, t.stale_recent):
        return Verdict.STALE
    if not pct_ge(overall.following, overall.relevant, t.migrating_overall) and pct_ge(
        recent.following, recent.relevant, t.migrating_recent
    ):
        return Verdict.MIGRATING
    return Verdict.CONTESTED


def _count(results: Sequence[SiteResult]) -> Counts:
    following = sum(1 for r in results if r.follows)
    return Counts(
        following=following, contradicting=len(results) - following, relevant=len(results)
    )


def _match_is_valid(match: RuleMatch, options: AbstractSet[str]) -> bool:
    """I-10: non-empty disjoint preferred | prohibited, both subsets of options."""
    preferred = match.preferred
    prohibited = match.prohibited
    return (
        bool(preferred | prohibited)
        and not (preferred & prohibited)
        and preferred <= options
        and prohibited <= options
    )


def side_result(
    rule: Rule,
    sites: Iterable[Site],
    *,
    options: AbstractSet[str],
    recent_lines: Iterable[tuple[str, int]] | None,
    thresholds: Thresholds,
    _sites_sorted: bool = False,
) -> SideResult:
    """Build the C9 ``SideResult`` for one rule on one side.

    - ``sites``: this checker's sites on this side that fall inside the rule's
      scope. C9 counts every site it is given; T-028 filters by ``scope_dir``
      (I-13).
    - ``options``: the checker's ``options`` (I-10). Only sites whose option is in
      it are relevant; any other site is dropped.
    - ``recent_lines``: the ``(file, line)`` pairs C8 dated as recent on this side,
      or None when recent adherence is unavailable for the run (head-only mode, no
      ``HEAD`` in scan mode, or a C8 failure). A C8 failure is reported here as
      ``recent=None`` with reason ``"no history"``; the cause appears only in the
      Internal error section (I-13).
    - ``thresholds``: the effective, already validated thresholds.

    A rule with no checker or no match (no mapping, or an ambiguous one) is
    Not verifiable, carries no sites, and has ``recent=None`` and
    ``recent_unavailable_reason=None``, because recent does not apply (I-13).
    The same path is taken for an invalid match (I-10): an empty
    ``preferred | prohibited``, a non-empty ``preferred & prohibited``, or any
    option in either set that is outside the checker's ``options``. That is a
    defensive backstop and is never Holds. Disabled rules are dropped by T-028
    before C9; an ignored rule gets its normal verdict.
    """
    # I-13: C9 is pure and counts every site it is given. T-028 filters sites
    # by scope_dir, and drops disabled rules, before C9. An ignored rule still
    # gets its normal verdict here (it only stops counting for fail-on).
    match = rule.match if rule.checker is not None else None
    # I-10 defence in depth: an invalid stand-in match is Not verifiable, never Holds.
    if match is not None and not _match_is_valid(match, options):
        match = None
    results: list[SiteResult] = []
    overall = Counts(0, 0, 0)
    recent_counts: Counts | None = None
    reason: RecentUnavailableReason | None
    if match is None:
        # I-13: recent does not apply to a Not verifiable side.
        reason = None
    else:
        # Precompute the option-to-follows map once; per-site ``follows()`` calls and
        # tuple-key allocations in recent lookups dominate on large repositories.
        follow_map = {option: follows(option, match) for option in options}
        recent_set = frozenset(recent_lines) if recent_lines is not None else None
        recent_by_file: dict[str, frozenset[int]] = {}
        if recent_set:
            grouped: dict[str, set[int]] = {}
            for file, line in recent_set:
                grouped.setdefault(file, set()).add(line)
            recent_by_file = {file: frozenset(lines) for file, lines in grouped.items()}
        following = 0
        recent_following = 0
        recent_relevant = 0
        append = results.append
        empty_lines: frozenset[int] = frozenset()
        for site in sites:
            option_follows = follow_map.get(site.option)
            if option_follows is None:
                continue
            recent = (
                site.line in recent_by_file.get(site.file, empty_lines)
                if recent_set is not None
                else False
            )
            append(SiteResult(site=site, follows=option_follows, recent=recent))
            following += option_follows
            if recent:
                recent_relevant += 1
                recent_following += option_follows
        if not _sites_sorted:
            results.sort(key=lambda r: (r.site.file, r.site.line, r.site.col, r.site.option))
        relevant = len(results)
        overall = Counts(following=following, contradicting=relevant - following, relevant=relevant)
        if recent_set is None:
            # I-13: a C8 failure (and head-only / no HEAD) is "no history" here.
            # The cause of a C8 failure appears only in the Internal error section.
            reason = "no history"
        elif recent_relevant:
            recent_counts = Counts(
                following=recent_following,
                contradicting=recent_relevant - recent_following,
                relevant=recent_relevant,
            )
            reason = None
        else:
            reason = "no relevant sites in the window"
    verdict = decide(
        verifiable=match is not None, overall=overall, recent=recent_counts, thresholds=thresholds
    )
    return SideResult(
        verdict=verdict,
        sites=TrustedSiteResults(results),
        overall=overall,
        recent=recent_counts,
        recent_unavailable_reason=reason,
    )
