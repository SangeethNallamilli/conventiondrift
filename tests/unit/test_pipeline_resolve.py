"""S0: mode selection, the scan verb, and the three distinct head-only reasons."""

from __future__ import annotations

import pytest

from conventiondrift.pipeline.resolve import resolve_mode, wants_scan


def test_compare_needs_a_base_and_a_merge_base() -> None:
    resolved = resolve_mode(argv=[], entry="cli", base="main", head="pr", merge_base="a" * 40)
    assert (resolved.mode, resolved.head_only_reason) == ("compare", None)


@pytest.mark.parametrize(
    ("facts", "reason"),
    [
        ({"shallow": True}, "shallow clone"),
        ({"missing_object": True}, "missing object"),
        ({"base_available": False}, "missing object"),
        ({"merge_base": None}, "no merge base"),
        ({"base": None}, "no merge base"),
    ],
)
def test_each_head_only_reason_is_distinct(facts: dict[str, object], reason: str) -> None:
    args: dict[str, object] = {
        "argv": [],
        "entry": "action",
        "base": "main",
        "head": "pr",
        "merge_base": "a" * 40,
    }
    args.update(facts)
    resolved = resolve_mode(**args)  # type: ignore[arg-type]
    assert (resolved.mode, resolved.head_only_reason) == ("head-only", reason)


def test_shallow_wins_when_several_facts_point_at_head_only() -> None:
    resolved = resolve_mode(
        argv=[], entry="action", base=None, head=None, shallow=True, missing_object=True
    )
    assert resolved.head_only_reason == "shallow clone"


def test_head_only_says_whether_it_analyses_the_pr_head() -> None:
    assert (
        resolve_mode(
            argv=[], entry="action", base=None, head="pr", merge_base=None, pr_head_present=True
        ).analyzed_pr_head
        is True
    )


def test_scan_needs_the_explicit_verb_and_is_never_inferred_in_action_mode() -> None:
    assert wants_scan(["scan"]) is True and wants_scan([]) is False
    assert resolve_mode(argv=["scan"], entry="cli", base=None, head=None).mode == "scan"
    # Action mode without a base is head-only, never scan.
    assert resolve_mode(argv=["scan"], entry="action", base=None, head=None).mode == "head-only"


def test_an_explicit_unresolvable_rev_is_a_usage_error_not_head_only() -> None:
    # The runner reports a revision that did not resolve as missing_object (see _Facts.read).
    resolved = resolve_mode(
        argv=[],
        entry="cli",
        base="typo",
        head="pr",
        merge_base=None,
        missing_object=True,
        explicit_revs=True,
    )
    assert resolved.usage_error is True


def test_explicit_revisions_with_no_common_ancestor_are_head_only_not_a_usage_error() -> None:
    """Unrelated histories both resolved: an availability fact, not a typo (exit 0, head-only)."""
    resolved = resolve_mode(
        argv=[],
        entry="cli",
        base="a" * 40,
        head="b" * 40,
        merge_base=None,
        explicit_revs=True,
    )
    assert (resolved.usage_error, resolved.mode, resolved.head_only_reason) == (
        False,
        "head-only",
        "no merge base",
    )


def test_an_environment_unresolvable_rev_stays_head_only_missing_object() -> None:
    resolved = resolve_mode(argv=[], entry="action", base="a" * 40, head="pr", missing_object=True)
    assert (resolved.usage_error, resolved.mode, resolved.head_only_reason) == (
        False,
        "head-only",
        "missing object",
    )


def test_shallow_wins_over_provenance() -> None:
    resolved = resolve_mode(
        argv=[], entry="action", base=None, head=None, shallow=True, explicit_revs=True
    )
    assert (resolved.usage_error, resolved.head_only_reason) == (False, "shallow clone")
