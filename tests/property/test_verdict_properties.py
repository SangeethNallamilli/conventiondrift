"""AC-F4.3 to AC-F4.6: the verdict decision is a total partition of the counts grid.

No new dependency: an explicit integer sweep, not hypothesis. For every point in a grid
of overall counts and both with-recent and without-recent inputs, the real ``decide`` must
agree with an independent oracle written from the SPEC table. That makes each point land
in exactly one verdict branch and makes a wrong boundary or an unreachable Migrating
guard fail on the point that proves it.
"""

from __future__ import annotations

from conventiondrift.model import Counts, Thresholds, Verdict
from conventiondrift.verdicts import decide

# SPEC.md §5 / I-6 defaults: Holds 80, Stale 20/20, Migrating 50/70, minimum 5 sites.
DEFAULTS = Thresholds(
    holds=80,
    stale_overall=20,
    stale_recent=20,
    migrating_overall=50,
    migrating_recent=70,
    min_sites=5,
)

H = Verdict.HOLDS
S = Verdict.STALE
M = Verdict.MIGRATING
C = Verdict.CONTESTED
INSUFF = Verdict.INSUFFICIENT

# Denominators that reach every boundary exactly, plus the full low range.
RELEVANT = (*range(0, 41), 50, 100)
# None is unavailable recent; (0, 0) is the empty recent set. The rest cover 0, 20, 40,
# 50, 60, 70, 80, 90 and 100 percent with a denominator of at least 1.
RECENT: tuple[tuple[int, int] | None, ...] = (
    None,
    (0, 0),
    (0, 1),
    (1, 1),
    (0, 5),
    (1, 5),
    (2, 5),
    (3, 5),
    (4, 5),
    (5, 5),
    (0, 10),
    (2, 10),
    (3, 10),
    (4, 10),
    (5, 10),
    (7, 10),
    (8, 10),
    (9, 10),
    (10, 10),
)


def _counts(following: int, relevant: int) -> Counts:
    return Counts(following=following, contradicting=relevant - following, relevant=relevant)


def _oracle(following: int, relevant: int, rf: int, rn: int | None) -> Verdict:
    """The SPEC table as an independent ordered decision, not the product code."""
    if relevant < DEFAULTS.min_sites:
        return INSUFF
    if following * 100 >= DEFAULTS.holds * relevant:
        return H
    overall_stale = following * 100 < DEFAULTS.stale_overall * relevant
    if rn is None or rn < 1:
        return S if overall_stale else C
    if overall_stale and rf * 100 < DEFAULTS.stale_recent * rn:
        return S
    if (
        following * 100 < DEFAULTS.migrating_overall * relevant
        and rf * 100 >= DEFAULTS.migrating_recent * rn
    ):
        return M
    return C


def _verdict(following: int, relevant: int, rf: int, rn: int | None) -> Verdict:
    return decide(
        verifiable=True,
        overall=_counts(following, relevant),
        recent=None if rn is None else _counts(rf, rn),
        thresholds=DEFAULTS,
    )


def test_ac_f4_3_to_f4_6_verdict_partition() -> None:
    """AC-F4.3 to F4.6: every grid point matches exactly one SPEC-table verdict."""
    seen: set[Verdict] = set()
    for relevant in RELEVANT:
        for following in range(relevant + 1):
            for recent in RECENT:
                rf, rn = (0, None) if recent is None else recent
                if rn is not None and rf > rn:
                    continue
                got = _verdict(following, relevant, rf, rn)
                assert got is _oracle(following, relevant, rf, rn), (
                    following,
                    relevant,
                    rf,
                    rn,
                )
                if rn is None:
                    assert got is not M
                seen.add(got)

    # The grid reaches every verdict, so no branch is dead.
    assert seen == {H, S, M, C, INSUFF}

    # The AC table's exact boundary points, stated once more as literal cases.
    boundaries = (
        (16, 20, 0, 5, H),  # AC-F4.3: 80% / 0%
        (79, 100, 0, 5, C),  # AC-F4.3: 79% / 0%
        (1, 10, 1, 10, S),  # AC-F4.4: 10% / 10%
        (1, 10, 2, 10, C),  # AC-F4.4: 10% / 20%
        (2, 10, 0, 10, C),  # AC-F4.4: 20% / 0%
        (4, 10, 7, 10, M),  # AC-F4.5: 40% / 70%
        (5, 10, 9, 10, C),  # AC-F4.5: 50% / 90%
        (40, 100, 69, 100, C),  # AC-F4.5: 40% / 69%
        (6, 10, 6, 10, C),  # AC-F4.6: 60% / 60%
        (3, 10, 4, 10, C),  # AC-F4.6: 30% / 40%
        (0, 4, 0, 4, INSUFF),  # AC-F4.7: min-sites 4
        (0, 5, 0, 5, S),  # AC-F4.7: min-sites 5
    )
    for following, relevant, rf, rn, expected in boundaries:
        assert _verdict(following, relevant, rf, rn) is expected, (
            following,
            relevant,
            rf,
            rn,
        )
