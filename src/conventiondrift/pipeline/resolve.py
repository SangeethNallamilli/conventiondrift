"""S0: mode selection and the head-only reason (T-028; AC-F4.11, AC-E.7)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

__all__ = ["HeadOnlyReason", "Resolved", "resolve_mode", "wants_scan"]

HeadOnlyReason = Literal["shallow clone", "missing object", "no merge base"]


@dataclass(frozen=True, slots=True)
class Resolved:
    """The mode a run takes, and - for head-only - why the comparison is unavailable.

    The three reasons are distinct values, not one message: the summary has to say which
    happened (AC-F4.11), and each is tested on its own.
    """

    mode: Literal["compare", "head-only", "scan"]
    head_only_reason: HeadOnlyReason | None = None
    usage_error: bool = False
    """True when an EXPLICIT revision did not resolve in a non-shallow clone: exit 2, not a
    head-only run. Provenance, not availability: a typo or deleted branch must fail closed."""
    analyzed_pr_head: bool = False
    """True when head-only analyses the PR head because it is present in the clone."""


def wants_scan(argv: list[str]) -> bool:
    """The minimal mode verb (T-028): ``scan`` as the first positional, no option parsing.

    Flag and option parsing is T-031's; this exists so scan mode is reachable and testable
    here, and T-029's event parser must feed ``resolve_mode`` rather than duplicate it.
    """
    return bool(argv) and argv[0] == "scan"


def resolve_mode(
    *,
    argv: list[str],
    entry: Literal["action", "cli"],
    base: str | None,
    head: str | None,
    pr_head_present: bool = False,
    base_available: bool = True,
    shallow: bool = False,
    missing_object: bool = False,
    merge_base: str | None = None,
    explicit_revs: bool = False,
) -> Resolved:
    """Pick the mode. Scan is never inferred: it needs the explicit verb.

    In action mode a missing base is head-only with the documented reason, never scan. The
    reason precedence is shallow, then missing object, then no merge base - the order in which
    the facts become known, and each maps to its own summary sentence.
    """
    if wants_scan(argv) and entry == "cli":
        return Resolved("scan")
    if shallow:
        return Resolved("head-only", "shallow clone", analyzed_pr_head=pr_head_present)
    # Provenance rule: an explicit rev that does not resolve in a non-shallow clone is a usage
    # error (exit 2). An environment-supplied one is the shallow-cloud case and stays head-only
    # with "missing object". Shallow is checked first, because there a typo and an absent object
    # are indistinguishable (do not "simplify" this back into one rule).
    # Only a revision that did not RESOLVE is a usage error. Two revisions that both resolve but
    # share no ancestor are unrelated histories: that is an availability fact (head-only, "no
    # merge base"), not a typo the user typed.
    unresolved = missing_object or not base_available or base is None
    if explicit_revs and unresolved:
        return Resolved("head-only", usage_error=True, analyzed_pr_head=pr_head_present)
    if missing_object or not base_available:
        return Resolved("head-only", "missing object", analyzed_pr_head=pr_head_present)
    if base is None or merge_base is None:
        return Resolved("head-only", "no merge base", analyzed_pr_head=pr_head_present)
    return Resolved("compare")
