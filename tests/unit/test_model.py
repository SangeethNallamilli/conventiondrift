"""Unit tests for the boundary types in conventiondrift.model (T-005; I-10, I-11, I-13)."""

import dataclasses
import re
from collections.abc import Callable
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any, Literal, TypeVar, get_args, get_type_hints

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from conventiondrift import model
from conventiondrift.model import (
    MAX_CONFLICT_WITH,
    Alternative,
    CausingFile,
    CheckerId,
    CheckerPolicy,
    Conflict,
    ConflictIndex,
    Counts,
    ExtractedRule,
    Extraction,
    FileContext,
    FileRules,
    GroupKey,
    HistoryResult,
    IgnoreEntry,
    InstructionFile,
    InternalError,
    ManifestFile,
    Outputs,
    Policy,
    PyFile,
    ReportCounts,
    Result,
    Rule,
    RuleMatch,
    RuleResult,
    SideResult,
    Site,
    SiteResult,
    SkippedFile,
    Suggestion,
    Thresholds,
    TrackedState,
    Verdict,
    Window,
    group_key_order,
)

CHECKER_IDS: tuple[CheckerId, ...] = get_args(CheckerId)
MATCH = RuleMatch(preferred=frozenset({"httpx"}), prohibited=frozenset({"requests"}), specificity=2)
SITE = Site(file="src/a.py", line=12, col=4, option="requests")
RULE = Rule(
    id="AGENTS.md:9",
    file="AGENTS.md",
    line=9,
    also_at=(20,),
    text="Use httpx, not requests",
    normalized_text="use httpx, not requests",
    checker="http-client",
    match=MATCH,
    scope_dir="",
    ignored=False,
    disabled=False,
)
THRESHOLDS = Thresholds(
    holds=80,
    stale_overall=20,
    stale_recent=20,
    migrating_overall=50,
    migrating_recent=70,
    min_sites=5,
)
LOGGING = CheckerPolicy(enabled=True, script_paths=("**/tests/**",))
POLICY = Policy(
    effective_fail_on="new-stale",
    gated=True,
    source="base",
    history_days=90,
    thresholds=THRESHOLDS,
    excludes=("legacy/**",),
    max_file_bytes=1048576,
    checkers=MappingProxyType(
        {cid: LOGGING if cid == "logging" else CheckerPolicy(True, ()) for cid in CHECKER_IDS}
    ),
    ignores=(IgnoreEntry(file="AGENTS.md", line=9, text=None),),
    markers=MappingProxyType({"AGENTS.md": ((4, True),)}),
    paths=None,
    comment=True,
    sarif=True,
    after_merge_notes=(),
    notes=("n",),
)
SIDE = SideResult(
    verdict=Verdict.STALE,
    sites=(SiteResult(site=SITE, follows=False, recent=True),),
    overall=Counts(following=0, contradicting=1, relevant=1),
    recent=None,
    recent_unavailable_reason="no history",
)
SUGGESTION = Suggestion(
    kind="replace",
    named_option="httpx",
    alternatives=(Alternative(option="requests", sites=40),),
    new_text="Use requests, not httpx",
)
RULE_RESULT = RuleResult(
    rule_id="AGENTS.md:9",
    base_rule=None,
    head_rule=RULE,
    base=None,
    head=SIDE,
    conflict_with=("CLAUDE.md:3",),
    conflict_with_total=1,
    conflict_incomplete=False,
    case="stale-rule-added",
    causing_files=(CausingFile(file="src/a.py", following_delta=-3, contradicting_delta=3),),
    suggestion=SUGGESTION,
)
EXTRACTED_RULE = ExtractedRule(
    line=9, column=1, text="Use httpx.", normalized_text="use httpx.", shape="use", ignored=False
)
FILE_RULES = FileRules(
    path="AGENTS.md",
    rules=(EXTRACTED_RULE,),
    unattached_markers=(30,),
    candidates_dropped=0,
    rules_dropped=0,
)
CONFLICT_INDEX = ConflictIndex(
    ids=(("AGENTS.md:9",), ("CLAUDE.md:3",)),
    keys=(
        ("http-client", frozenset({"httpx"}), frozenset(), ""),
        ("http-client", frozenset({"requests"}), frozenset(), ""),
    ),
    adjacent=((1,), (0,)),
    incomplete_ids=frozenset({"CLAUDE.md:3"}),
)
EXTRACTION = Extraction(
    rules=(RULE,),
    conflicts=(Conflict(rules=("AGENTS.md:9", "CLAUDE.md:3"), checker="http-client"),),
    files=(FILE_RULES,),
    conflicts_dropped=0,
    unattached_markers=(("AGENTS.md", 30),),
    conflict_lookup=CONFLICT_INDEX,
    notes=("conflict check stopped at the limit; 1 rule not fully checked",),
)
WINDOW = Window(
    end=datetime(2026, 11, 12, 9, 0, tzinfo=UTC), days=90, available=True, unavailable_reason=None
)
RESULT = Result(
    mode="compare",
    base_sha="a" * 40,
    head_sha="b" * 40,
    head_only_reason=None,
    window=WINDOW,
    policy=POLICY,
    instruction_files=(),
    skipped_files=(SkippedFile(path="x.py", reason="binary"),),
    rule_results=(RULE_RESULT,),
    conflicts=(),
    unattached_markers=(("AGENTS.md", 30),),
    internal_errors=(InternalError(component="checker:logging", message="Internal error"),),
    counts=ReportCounts(stale=1, new_stale=1, rules_changed=1, rules_unchanged=0),
    notes=(),
    analyzer_python="3.13.5",
    recognized_rule_files=("AGENTS.md",),
)

# One sample per model type, with the field names I-13 gives it, in order.
SAMPLES: dict[str, tuple[Any, tuple[str, ...]]] = {
    "Outputs": (
        Outputs(
            stale_count=3,
            new_stale_count=1,
            report_path="/runner-temp/conventiondrift/report.json",
            sarif_path="",
        ),
        ("stale_count", "new_stale_count", "report_path", "sarif_path"),
    ),
    "RuleMatch": (MATCH, ("preferred", "prohibited", "specificity")),
    "Site": (SITE, ("file", "line", "col", "option")),
    "FileContext": (
        FileContext(
            path="t/test_a.py", is_test_file=True, is_script=False, main_guard_spans=((3, 5),)
        ),
        ("path", "is_test_file", "is_script", "main_guard_spans"),
    ),
    "InstructionFile": (
        InstructionFile(
            path="docs/RULES.md", data=b"- Use httpx", scope_dir="", via_paths_input=True
        ),
        ("path", "data", "scope_dir", "via_paths_input"),
    ),
    "PyFile": (PyFile(path="src/a.py", data=b"import httpx\n"), ("path", "data")),
    "ManifestFile": (ManifestFile(path="uv.lock", data=b"version = 1\n"), ("path", "data")),
    "SkippedFile": (SkippedFile(path="src/b.py", reason="syntax error"), ("path", "reason")),
    "Thresholds": (
        THRESHOLDS,
        (
            "holds",
            "stale_overall",
            "stale_recent",
            "migrating_overall",
            "migrating_recent",
            "min_sites",
        ),
    ),
    "CheckerPolicy": (LOGGING, ("enabled", "script_paths")),
    "IgnoreEntry": (
        IgnoreEntry(file=None, line=None, text="use requests"),
        ("file", "line", "text"),
    ),
    "Policy": (
        POLICY,
        (
            "effective_fail_on",
            "gated",
            "source",
            "history_days",
            "thresholds",
            "excludes",
            "max_file_bytes",
            "checkers",
            "ignores",
            "markers",
            "paths",
            "comment",
            "sarif",
            "after_merge_notes",
            "notes",
        ),
    ),
    "Rule": (
        RULE,
        (
            "id",
            "file",
            "line",
            "also_at",
            "text",
            "normalized_text",
            "checker",
            "match",
            "scope_dir",
            "ignored",
            "disabled",
        ),
    ),
    "Conflict": (
        Conflict(rules=("AGENTS.md:3", "CLAUDE.md:3"), checker="http-client"),
        ("rules", "checker"),
    ),
    "ExtractedRule": (
        EXTRACTED_RULE,
        ("line", "column", "text", "normalized_text", "shape", "ignored"),
    ),
    "FileRules": (
        FILE_RULES,
        ("path", "rules", "unattached_markers", "candidates_dropped", "rules_dropped"),
    ),
    "ConflictIndex": (CONFLICT_INDEX, ("ids", "keys", "adjacent", "incomplete_ids", "_by_rule")),
    "Extraction": (
        EXTRACTION,
        (
            "rules",
            "conflicts",
            "files",
            "conflicts_dropped",
            "unattached_markers",
            "conflict_lookup",
            "notes",
        ),
    ),
    "Counts": (SIDE.overall, ("following", "contradicting", "relevant")),
    "SiteResult": (SIDE.sites[0], ("site", "follows", "recent")),
    "SideResult": (
        SIDE,
        ("verdict", "sites", "overall", "recent", "recent_unavailable_reason"),
    ),
    "CausingFile": (
        RULE_RESULT.causing_files[0],
        ("file", "following_delta", "contradicting_delta"),
    ),
    "Alternative": (SUGGESTION.alternatives[0], ("option", "sites")),
    "Suggestion": (SUGGESTION, ("kind", "named_option", "alternatives", "new_text")),
    "RuleResult": (
        RULE_RESULT,
        (
            "rule_id",
            "base_rule",
            "head_rule",
            "base",
            "head",
            "conflict_with",
            "conflict_with_total",
            "conflict_incomplete",
            "case",
            "causing_files",
            "suggestion",
        ),
    ),
    "Window": (WINDOW, ("end", "days", "available", "unavailable_reason")),
    "TrackedState": (TrackedState(head_blob="c" * 40, unchanged=True), ("head_blob", "unchanged")),
    "HistoryResult": (
        HistoryResult(
            recent=frozenset({("head", "a.py", 3)}),
            available=True,
            notes=("a note",),
            stats={"scan_diff_work": 4},
        ),
        ("recent", "available", "notes", "stats"),
    ),
    "InternalError": (RESULT.internal_errors[0], ("component", "message")),
    "ReportCounts": (
        RESULT.counts,
        (
            "stale",
            "new_stale",
            "rules_changed",
            "rules_unchanged",
            "conflicts_unlisted",
            "conflicts_incomplete",
        ),
    ),
    "Result": (
        RESULT,
        (
            "mode",
            "base_sha",
            "head_sha",
            "head_only_reason",
            "window",
            "policy",
            "instruction_files",
            "skipped_files",
            "rule_results",
            "conflicts",
            "unattached_markers",
            "internal_errors",
            "counts",
            "notes",
            "analyzer_python",
            "recognized_rule_files",
        ),
    ),
}
# Policy and Result are frozen but unhashable by design (I-13, code review A1), and so is
# HistoryResult, which holds a mapping (I-14); every other type is hashable.
UNHASHABLE = {"Policy", "Result", "HistoryResult"}


def test_every_model_dataclass_has_a_sample() -> None:
    defined = {n for n, v in vars(model).items() if dataclasses.is_dataclass(v)}
    assert defined == set(SAMPLES)


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_fields_match_contract(name: str) -> None:
    sample, expected = SAMPLES[name]
    assert type(sample) is getattr(model, name)
    assert tuple(f.name for f in dataclasses.fields(sample)) == expected


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_is_frozen_and_slotted(name: str) -> None:
    sample, fields = SAMPLES[name]
    assert type(sample).__slots__ == fields
    assert not hasattr(sample, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(sample, fields[0], None)
    with pytest.raises(dataclasses.FrozenInstanceError):
        delattr(sample, fields[0])
    with pytest.raises((AttributeError, TypeError)):
        sample.extra = 1


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_equal_copies_are_equal(name: str) -> None:
    sample, _ = SAMPLES[name]
    copy = dataclasses.replace(sample)
    assert copy is not sample
    assert copy == sample


@pytest.mark.parametrize("name", sorted(set(SAMPLES) - UNHASHABLE))
def test_equal_copies_hash_equal(name: str) -> None:
    sample, _ = SAMPLES[name]
    copy = dataclasses.replace(sample)
    assert hash(copy) == hash(sample)
    assert len({sample, copy}) == 1


@pytest.mark.parametrize("name", sorted(UNHASHABLE))
def test_policy_and_result_are_unhashable(name: str) -> None:
    sample, _ = SAMPLES[name]
    with pytest.raises(TypeError):
        hash(sample)


# Changes that would break an I-13 invariant get a valid alternative instead.
OVERRIDES: dict[tuple[str, str], dict[str, Any]] = {
    ("Policy", "gated"): {"gated": False, "effective_fail_on": "none"},
    ("Policy", "checkers"): {
        "checkers": {cid: CheckerPolicy(enabled=False, script_paths=()) for cid in CHECKER_IDS}
    },
    ("Policy", "markers"): {"markers": {}},
    ("Conflict", "rules"): {"rules": ("AGENTS.md:1", "AGENTS.md:2")},
    ("RuleResult", "head_rule"): {"head_rule": dataclasses.replace(RULE, line=10)},
    ("RuleResult", "conflict_with"): {"conflict_with": ("CLAUDE.md:4",)},
    ("RuleResult", "conflict_with_total"): {"conflict_with_total": 2},
    ("ConflictIndex", "ids"): {"ids": (("AGENTS.md:9",), ("CLAUDE.md:4",))},
    ("ConflictIndex", "keys"): {
        "keys": (
            ("http-client", frozenset({"httpx"}), frozenset(), ""),
            ("http-client", frozenset({"urllib"}), frozenset(), ""),
        )
    },
    ("ConflictIndex", "adjacent"): {"adjacent": ((), ())},
    ("HistoryResult", "stats"): {"stats": {"scan_diff_work": 5}},
}


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_changing_a_field_breaks_equality(name: str) -> None:
    sample, fields = SAMPLES[name]
    for field in fields:
        if field.startswith("_"):  # derived (ConflictIndex._by_rule): not a constructor input
            continue
        changes = OVERRIDES.get((name, field), {field: _different(getattr(sample, field))})
        assert dataclasses.replace(sample, **changes) != sample, field


def _different(value: Any) -> Any:
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 1
    if isinstance(value, str):
        return value + "x"
    if isinstance(value, bytes):
        return value + b"x"
    if isinstance(value, tuple):
        return (*value, value[0]) if value else ("x",)
    if isinstance(value, frozenset):
        return value | {"x"}
    if value is None:
        return "x"
    return None


def test_unhashable_types_declare_hash_none() -> None:
    assert all(cls.__hash__ is None for cls in (Policy, Result, HistoryResult))


def test_history_result_stats_are_read_only_and_copied() -> None:
    source = {"scan_diff_work": 4}
    result = HistoryResult(frozenset(), True, (), source)
    assert isinstance(result.stats, MappingProxyType)
    source["scan_diff_work"] = 9
    assert result.stats == {"scan_diff_work": 4}
    with pytest.raises(TypeError):
        result.stats["scan_diff_work"] = 1  # type: ignore[index]


def test_policy_mappings_are_read_only() -> None:
    assert set(POLICY.checkers) == set(CHECKER_IDS)
    with pytest.raises(TypeError):
        POLICY.checkers["logging"] = CheckerPolicy(False, ())  # type: ignore[index]
    with pytest.raises(TypeError):
        POLICY.markers["AGENTS.md"] = ()  # type: ignore[index]


def test_not_verifiable_rule_has_no_checker_or_match() -> None:
    rule = dataclasses.replace(RULE, checker=None, match=None)
    assert (rule.checker, rule.match) == (None, None)


def test_rule_result_side_may_be_missing() -> None:
    removed = dataclasses.replace(
        RULE_RESULT, base_rule=RULE, head_rule=None, base=SIDE, head=None, case="removed"
    )
    assert removed.head_rule is None
    assert removed.head is None


def test_checker_ids_are_the_eight_fixed_ids() -> None:
    assert CHECKER_IDS == (
        "logging",
        "http-client",
        "test-framework",
        "money",
        "string-format",
        "exceptions",
        "type-hints",
        "package-manager",
    )


def test_skip_reasons_are_the_report_list() -> None:
    assert get_args(model.SkipReason) == (
        "syntax error",
        "not decodable",
        "binary",
        "size limit",
        "symlink",
        "outside repository",
        "syntax newer than analyzer",
        "special file",
        "cap exceeded",
        "walk limit",
        "manifest parse error",
        "unsupported path",
        "unreadable",
    )


def test_cases() -> None:
    assert get_args(model.Case) == (
        "made-stale-by-code",
        "stale-rule-added",
        "fixed",
        "pre-existing-stale",
        "removed",
        "excluded",
    )


@pytest.mark.parametrize(
    ("cls", "field", "values"),
    [
        (Policy, "effective_fail_on", ("none", "new-stale", "any-stale")),
        (Policy, "source", ("base", "head")),
        (Suggestion, "kind", ("replace", "tie", "remove-or-rewrite", "none")),
        (Result, "mode", ("compare", "head-only", "scan")),
        (
            Result,
            "head_only_reason",
            ("shallow clone", "missing object", "no merge base", type(None)),
        ),
        (Window, "unavailable_reason", ("no history", "internal error", type(None))),
        (
            SideResult,
            "recent_unavailable_reason",
            ("no history", "no relevant sites in the window", type(None)),
        ),
    ],
)
def test_literal_fields(cls: type, field: str, values: tuple[Any, ...]) -> None:
    hint = get_type_hints(cls)[field]
    flat: list[Any] = []
    for arg in get_args(hint):
        flat.extend(get_args(arg) or (arg,))
    assert tuple(flat) == values


def test_verdict_values_are_the_report_strings() -> None:
    assert [v.value for v in Verdict] == [
        "Holds",
        "Stale",
        "Migrating",
        "Contested",
        "Insufficient data",
        "Not verifiable",
    ]
    assert Verdict("Insufficient data") is Verdict.INSUFFICIENT
    assert str(Verdict.NOT_VERIFIABLE) == "Not verifiable"


def test_unknown_verdict_is_rejected() -> None:
    with pytest.raises(ValueError, match="not a valid Verdict"):
        Verdict("holds")


def test_missing_field_is_rejected() -> None:
    with pytest.raises(TypeError):
        Site(file="a.py", line=1, col=0)  # type: ignore[call-arg]


# --- I-13 invariants checked in __post_init__ -------------------------------------------


def test_policy_wraps_mappings_in_read_only_copies() -> None:
    checkers = {cid: CheckerPolicy(enabled=True, script_paths=()) for cid in CHECKER_IDS}
    markers = {"AGENTS.md": ((4, False),)}
    policy = dataclasses.replace(POLICY, checkers=checkers, markers=markers)
    assert isinstance(policy.checkers, MappingProxyType)
    assert isinstance(policy.markers, MappingProxyType)
    checkers.clear()
    markers["CLAUDE.md"] = ((1, True),)
    assert set(policy.checkers) == set(CHECKER_IDS)
    assert dict(policy.markers) == {"AGENTS.md": ((4, False),)}


@pytest.mark.parametrize(
    "pairs",
    [(), ((4, True),), ((1, False), (2, True), (9, False))],
)
def test_policy_accepts_sorted_marker_pairs(pairs: tuple[tuple[int, bool], ...]) -> None:
    policy = dataclasses.replace(POLICY, markers={"AGENTS.md": pairs})
    assert policy.markers["AGENTS.md"] == pairs


@pytest.mark.parametrize(
    "pairs",
    [((9, False), (2, True)), ((1, False), (3, True), (2, False))],
)
def test_policy_rejects_unsorted_marker_pairs(pairs: tuple[tuple[int, bool], ...]) -> None:
    # I-13: each file's markers are sorted (line, alone_on_line) pairs.
    with pytest.raises(ValueError, match=r"Policy\.markers must be sorted"):
        dataclasses.replace(POLICY, markers={"CLAUDE.md": ((1, True),), "AGENTS.md": pairs})


@pytest.mark.parametrize("missing", CHECKER_IDS)
def test_policy_rejects_a_missing_checker_id(missing: CheckerId) -> None:
    checkers = {cid: p for cid, p in POLICY.checkers.items() if cid != missing}
    with pytest.raises(ValueError, match=r"^Policy\.checkers must have exactly the 8 checker ids$"):
        dataclasses.replace(POLICY, checkers=checkers)


@pytest.mark.parametrize("extra", ["print", "Logging", "logging ", ""])
def test_policy_rejects_an_extra_checker_key(extra: str) -> None:
    checkers: dict[Any, CheckerPolicy] = dict(POLICY.checkers)
    checkers[extra] = CheckerPolicy(enabled=True, script_paths=())
    with pytest.raises(ValueError, match=r"^Policy\.checkers must have exactly the 8 checker ids$"):
        dataclasses.replace(POLICY, checkers=checkers)


def test_policy_rejects_a_swapped_checker_key() -> None:
    checkers: dict[Any, CheckerPolicy] = {
        cid: p for cid, p in POLICY.checkers.items() if cid != "money"
    }
    checkers["print"] = CheckerPolicy(enabled=False, script_paths=())
    with pytest.raises(ValueError, match=r"^Policy\.checkers must have exactly the 8 checker ids$"):
        dataclasses.replace(POLICY, checkers=checkers)


@pytest.mark.parametrize(
    ("fail_on", "gated", "ok"),
    [
        ("none", False, True),
        ("new-stale", True, True),
        ("any-stale", True, True),
        ("none", True, False),
        ("new-stale", False, False),
        ("any-stale", False, False),
    ],
)
def test_policy_gated_matches_fail_on(
    fail_on: Literal["none", "new-stale", "any-stale"], gated: bool, ok: bool
) -> None:
    if ok:
        policy = dataclasses.replace(POLICY, effective_fail_on=fail_on, gated=gated)
        assert policy.gated is gated
    else:
        with pytest.raises(ValueError, match="gated"):
            dataclasses.replace(POLICY, effective_fail_on=fail_on, gated=gated)


def test_window_end_may_be_none_or_aware() -> None:
    assert dataclasses.replace(WINDOW, end=None).end is None
    assert WINDOW.end is not None


def test_window_rejects_naive_end() -> None:
    with pytest.raises(ValueError, match=r"^Window\.end must be timezone-aware$"):
        dataclasses.replace(WINDOW, end=datetime(2026, 11, 12, 9, 0))


def test_conflict_rules_must_be_sorted() -> None:
    assert Conflict(rules=("A.md:1", "A.md:1"), checker="money").rules == ("A.md:1", "A.md:1")
    with pytest.raises(ValueError, match=r"Conflict\.rules must be sorted"):
        Conflict(rules=("CLAUDE.md:3", "AGENTS.md:3"), checker="http-client")


def _site_result(file: str, line: int, col: int, option: str) -> SiteResult:
    return SiteResult(site=Site(file, line, col, option), follows=True, recent=False)


SORTED_SITES = (
    _site_result("a.py", 1, 0, "print"),
    _site_result("a.py", 1, 0, "print"),
    _site_result("a.py", 1, 2, "logging"),
    _site_result("a.py", 1, 2, "print"),
    _site_result("a.py", 3, 0, "logging"),
    _site_result("b.py", 1, 0, "logging"),
)


@pytest.mark.parametrize("sites", [(), SORTED_SITES[:1], SORTED_SITES])
def test_side_result_accepts_sorted_sites(sites: tuple[SiteResult, ...]) -> None:
    assert dataclasses.replace(SIDE, sites=sites).sites == sites


@pytest.mark.parametrize(
    "pair",
    [
        ("b.py", 1, 0, "x", "a.py", 9, 9, "z"),  # file out of order
        ("a.py", 2, 0, "x", "a.py", 1, 9, "z"),  # line out of order
        ("a.py", 1, 5, "x", "a.py", 1, 4, "z"),  # col out of order
        ("a.py", 1, 0, "print", "a.py", 1, 0, "logging"),  # option out of order
    ],
)
def test_side_result_rejects_unsorted_sites(pair: tuple[Any, ...]) -> None:
    first, second = _site_result(*pair[:4]), _site_result(*pair[4:])
    with pytest.raises(ValueError, match=r"SideResult\.sites must be sorted"):
        dataclasses.replace(SIDE, sites=(first, second))


def _rule_result(file: str, line: int, *, side: str = "head") -> RuleResult:
    rule = dataclasses.replace(RULE, id=f"{file}:{line}", file=file, line=line)
    if side == "head":
        return dataclasses.replace(RULE_RESULT, rule_id=rule.id, head_rule=rule, base_rule=None)
    return dataclasses.replace(RULE_RESULT, rule_id=rule.id, head_rule=None, base_rule=rule)


def test_result_accepts_rule_results_sorted_by_head_else_base_rule() -> None:
    ordered = (
        _rule_result("AGENTS.md", 3),
        _rule_result("AGENTS.md", 7, side="base"),
        _rule_result("AGENTS.md", 10),
        _rule_result("CLAUDE.md", 1, side="base"),
    )
    assert dataclasses.replace(RESULT, rule_results=ordered).rule_results == ordered
    assert dataclasses.replace(RESULT, rule_results=()).rule_results == ()


def test_result_head_rule_wins_over_base_rule_for_order() -> None:
    late_base = dataclasses.replace(RULE, file="Z.md", line=99)
    both = dataclasses.replace(_rule_result("AGENTS.md", 5), base_rule=late_base)
    ordered = (both, _rule_result("AGENTS.md", 6))
    assert dataclasses.replace(RESULT, rule_results=ordered).rule_results == ordered


@pytest.mark.parametrize(
    "results",
    [
        (("CLAUDE.md", 1, "head"), ("AGENTS.md", 9, "head")),  # file out of order
        (("AGENTS.md", 9, "head"), ("AGENTS.md", 2, "base")),  # line out of order
    ],
)
def test_result_rejects_unsorted_rule_results(results: tuple[tuple[str, int, str], ...]) -> None:
    rule_results = tuple(_rule_result(f, n, side=side) for f, n, side in results)
    with pytest.raises(ValueError, match=r"Result\.rule_results must be sorted"):
        dataclasses.replace(RESULT, rule_results=rule_results)


@pytest.mark.parametrize(("base_rule", "head_rule"), [(RULE, None), (None, RULE), (RULE, RULE)])
def test_rule_result_accepts_at_least_one_rule(
    base_rule: Rule | None, head_rule: Rule | None
) -> None:
    result = dataclasses.replace(RULE_RESULT, base_rule=base_rule, head_rule=head_rule)
    assert (result.base_rule, result.head_rule) == (base_rule, head_rule)


def test_rule_result_rejects_neither_rule() -> None:
    with pytest.raises(
        ValueError, match=r"^RuleResult must have at least one of base_rule/head_rule$"
    ):
        dataclasses.replace(RULE_RESULT, head_rule=None, base_rule=None)


def test_skipped_file_accepts_unreadable() -> None:
    assert SkippedFile(path="src/gone.py", reason="unreadable").reason == "unreadable"


def test_policy_allows_script_paths_only_for_logging() -> None:
    assert POLICY.checkers["logging"].script_paths == ("**/tests/**",)
    no_paths = {cid: CheckerPolicy(enabled=True, script_paths=()) for cid in CHECKER_IDS}
    assert dataclasses.replace(POLICY, checkers=no_paths).checkers["logging"].script_paths == ()


@pytest.mark.parametrize("checker", [cid for cid in CHECKER_IDS if cid != "logging"])
def test_policy_rejects_script_paths_on_other_checkers(checker: CheckerId) -> None:
    checkers = dict(POLICY.checkers)
    checkers[checker] = CheckerPolicy(enabled=True, script_paths=("**/bin/**",))
    with pytest.raises(ValueError, match="script_paths"):
        dataclasses.replace(POLICY, checkers=checkers)


@pytest.mark.parametrize("scope_dir", ["", "src", "src/billing", "a/b/c", "src.d"])
def test_rule_accepts_scope_dir_without_edge_slashes(scope_dir: str) -> None:
    assert dataclasses.replace(RULE, scope_dir=scope_dir).scope_dir == scope_dir


@pytest.mark.parametrize("scope_dir", ["/", "/src", "src/", "/src/", "src/billing/", "//"])
def test_rule_rejects_scope_dir_with_edge_slash(scope_dir: str) -> None:
    with pytest.raises(ValueError, match="leading or trailing slash"):
        dataclasses.replace(RULE, scope_dir=scope_dir)


# --- I-10 RuleMatch validity (CR2 B1 on #25) ----------------------------------------


def test_rule_match_rejects_empty_preferred_and_prohibited() -> None:
    with pytest.raises(
        ValueError, match=r"^RuleMatch preferred and prohibited must not both be empty$"
    ):
        RuleMatch(preferred=frozenset(), prohibited=frozenset(), specificity=1)


@pytest.mark.parametrize(
    ("preferred", "prohibited"),
    [
        (frozenset({"httpx"}), frozenset({"httpx"})),
        (frozenset({"httpx", "requests", "urllib"}), frozenset({"requests", "urllib", "aiohttp"})),
    ],
)
def test_rule_match_rejects_overlapping_preferred_and_prohibited(
    preferred: frozenset[str], prohibited: frozenset[str]
) -> None:
    with pytest.raises(ValueError, match=r"^RuleMatch preferred and prohibited must be disjoint$"):
        RuleMatch(preferred=preferred, prohibited=prohibited, specificity=1)


def test_rule_match_accepts_only_preferred() -> None:
    match = RuleMatch(preferred=frozenset({"httpx"}), prohibited=frozenset(), specificity=1)
    assert match.preferred == frozenset({"httpx"})
    assert match.prohibited == frozenset()


def test_rule_match_accepts_only_prohibited() -> None:
    match = RuleMatch(preferred=frozenset(), prohibited=frozenset({"print"}), specificity=1)
    assert match.preferred == frozenset()
    assert match.prohibited == frozenset({"print"})


def test_rule_match_accepts_disjoint_nonempty_sets() -> None:
    match = RuleMatch(
        preferred=frozenset({"httpx"}), prohibited=frozenset({"requests"}), specificity=2
    )
    assert match == MATCH


def test_rule_match_error_does_not_echo_option_values() -> None:
    hostile = "untrusted-option<SECRET>"
    with pytest.raises(ValueError) as excinfo:
        RuleMatch(preferred=frozenset({hostile}), prohibited=frozenset({hostile}), specificity=0)
    assert hostile not in str(excinfo.value)


# D-TL-25: the two I-10 invalid classes. This oracle restates the I-10 rule
# element by element ("at least one option named"; "no option both preferred
# and prohibited") instead of reusing __post_init__'s set operations, so a bug
# in those operations cannot also hide in the expected answer.
def _rule_match_invalid_class(preferred: frozenset[str], prohibited: frozenset[str]) -> str | None:
    if len(preferred) == 0 and len(prohibited) == 0:
        return "empty_union"
    for option in sorted(preferred):
        if option in prohibited:
            return "overlap"
    return None


_RULEMATCH_INVALID_CLASSES = frozenset({"empty_union", "overlap"})
_RULEMATCH_INVALID_MATCH = {
    "empty_union": "must not both be empty",
    "overlap": "must be disjoint",
}

# replace() a valid MATCH (preferred={httpx}, prohibited={requests}) into each class.
_REPLACE_INVALID_CASES: tuple[tuple[str, frozenset[str], frozenset[str]], ...] = (
    ("empty_union", frozenset(), frozenset()),
    ("overlap", MATCH.preferred, frozenset({"httpx"})),
)

# Explicit property inputs so both invalid classes are always drawn, plus valid cases.
_PROPERTY_EXAMPLES: tuple[tuple[frozenset[str], frozenset[str], int], ...] = (
    (frozenset(), frozenset(), 0),
    (frozenset({"a"}), frozenset({"a"}), 1),
    (frozenset({"a", "b"}), frozenset({"b", "c"}), 2),
    (frozenset({"a"}), frozenset(), 1),
    (frozenset(), frozenset({"b"}), 1),
    (frozenset({"a"}), frozenset({"b"}), 2),
)

_F = TypeVar("_F", bound=Callable[..., None])


def _with_property_examples(test: _F) -> _F:
    """Attach every ``_PROPERTY_EXAMPLES`` entry as a Hypothesis ``@example`` (one source)."""
    for preferred, prohibited, specificity in _PROPERTY_EXAMPLES:
        test = example(preferred=preferred, prohibited=prohibited, specificity=specificity)(test)
    return test


_OPTION_SETS = st.frozensets(st.sampled_from(("a", "b", "c", "d")), max_size=4)


def test_rule_match_replace_cases_cover_invalid_classes() -> None:
    covered = set()
    for invalid_class, preferred, prohibited in _REPLACE_INVALID_CASES:
        assert _rule_match_invalid_class(preferred, prohibited) == invalid_class
        covered.add(invalid_class)
    assert covered == _RULEMATCH_INVALID_CLASSES


@pytest.mark.parametrize(("invalid_class", "preferred", "prohibited"), _REPLACE_INVALID_CASES)
def test_rule_match_replace_rejects_invalid_state(
    invalid_class: str, preferred: frozenset[str], prohibited: frozenset[str]
) -> None:
    with pytest.raises(ValueError, match=_RULEMATCH_INVALID_MATCH[invalid_class]):
        dataclasses.replace(MATCH, preferred=preferred, prohibited=prohibited)


def test_rule_match_property_examples_cover_invalid_classes() -> None:
    covered = {
        cls
        for preferred, prohibited, _ in _PROPERTY_EXAMPLES
        if (cls := _rule_match_invalid_class(preferred, prohibited)) is not None
    }
    assert covered == _RULEMATCH_INVALID_CLASSES


@given(
    preferred=_OPTION_SETS,
    prohibited=_OPTION_SETS,
    specificity=st.integers(min_value=-100, max_value=100),
)
@_with_property_examples
@settings(max_examples=80, deadline=None, derandomize=True)
def test_rule_match_constructs_iff_union_nonempty_and_disjoint(
    preferred: frozenset[str], prohibited: frozenset[str], specificity: int
) -> None:
    invalid_class = _rule_match_invalid_class(preferred, prohibited)
    if invalid_class is None:
        match = RuleMatch(preferred=preferred, prohibited=prohibited, specificity=specificity)
        assert match.preferred == preferred
        assert match.prohibited == prohibited
        assert match.specificity == specificity
    else:
        assert invalid_class in _RULEMATCH_INVALID_CLASSES
        with pytest.raises(ValueError, match=_RULEMATCH_INVALID_MATCH[invalid_class]):
            RuleMatch(preferred=preferred, prohibited=prohibited, specificity=specificity)


# CR2 #27 F1: a wrong argument type is a TypeError, whichever field it is in and whatever
# the other field holds; only the two I-10 value conditions are ValueError.
_NOT_FROZENSETS: tuple[Any, ...] = (None, [], ["a"], set(), {"a"}, (), ("a",), "a", {"a": 1})


@pytest.mark.parametrize("bad", _NOT_FROZENSETS)
@pytest.mark.parametrize("other", [frozenset(), frozenset({"b"})])
@pytest.mark.parametrize("field", ["preferred", "prohibited"])
def test_rule_match_rejects_non_frozensets_with_type_error(
    field: str, other: Any, bad: Any
) -> None:
    kwargs: dict[str, Any] = {"preferred": other, "prohibited": other, "specificity": 1}
    kwargs[field] = bad
    with pytest.raises(TypeError, match=r"^RuleMatch preferred and prohibited must be frozensets$"):
        RuleMatch(**kwargs)
    with pytest.raises(TypeError, match=r"^RuleMatch preferred and prohibited must be frozensets$"):
        dataclasses.replace(MATCH, **{field: bad})


def test_rule_match_type_error_does_not_echo_values() -> None:
    hostile = ["untrusted-option<SECRET>"]
    with pytest.raises(TypeError) as excinfo:
        RuleMatch(preferred=hostile, prohibited=frozenset(), specificity=0)  # type: ignore[arg-type]
    assert "SECRET" not in str(excinfo.value)


# SR #32 C-1 / L2: each invalid class of Policy.markers pairs, tested on its own. The
# expected messages restate I-13 ("sorted (line, alone_on_line) pairs") per class.
_MARKER_INVALID: dict[str, tuple[Any, str]] = {
    "values not a tuple": ([(1, True)], "values must be tuples of pairs"),
    "entry not a pair": (((1, True, False),), "must be .line, alone_on_line. pairs"),
    "entry not a tuple": (([1, True],), "must be .line, alone_on_line. pairs"),
    "line is a bool": (((True, True),), "lines must be integers >= 1"),
    "line is zero": (((0, True),), "lines must be integers >= 1"),
    "line is negative": (((-3, False),), "lines must be integers >= 1"),
    "line not an int": ((("4", False),), "lines must be integers >= 1"),
    "line is a float": (((4.0, False),), "lines must be integers >= 1"),
    "alone is an int": (((4, 1),), "alone_on_line must be a bool"),
    "alone is None": (((4, None),), "alone_on_line must be a bool"),
    "unsorted": (((9, False), (2, True)), "must be sorted with no duplicate lines"),
    "duplicate line": (((2, False), (2, True)), "must be sorted with no duplicate lines"),
}


@pytest.mark.parametrize("name", sorted(_MARKER_INVALID))
def test_policy_rejects_each_invalid_marker_class(name: str) -> None:
    pairs, message = _MARKER_INVALID[name]
    markers = {"CLAUDE.md": ((1, True),), "AGENTS.md": pairs}
    with pytest.raises(ValueError, match=message):
        dataclasses.replace(POLICY, markers=markers)


def test_policy_marker_classes_are_covered() -> None:
    # D-TL-25: every SR C-1 condition has at least one case above.
    conditions = {"pair", "line >= 1", "line not bool", "alone bool", "sorted", "unique"}
    covers = {
        "pair": {"values not a tuple", "entry not a pair", "entry not a tuple"},
        "line >= 1": {"line is zero", "line is negative"},
        "line not bool": {"line is a bool"},
        "alone bool": {"alone is an int", "alone is None"},
        "sorted": {"unsorted"},
        "unique": {"duplicate line"},
    }
    assert set(covers) == conditions
    assert set().union(*covers.values()) <= set(_MARKER_INVALID)


def test_policy_accepts_named_tuple_pairs() -> None:
    # T-013's Marker is a NamedTuple(line, alone); it is a valid pair too.
    from typing import NamedTuple

    class Marker(NamedTuple):
        line: int
        alone: bool

    policy = dataclasses.replace(POLICY, markers={"AGENTS.md": (Marker(3, True),)})
    assert policy.markers["AGENTS.md"] == ((3, True),)


def test_report_counts_conflicts_unlisted_defaults_to_zero_and_is_never_negative() -> None:
    # I-9 counts.conflicts_unlisted (I-13 "C6 conflict cap and rule ids"): additive, 0 when none.
    assert (
        ReportCounts(stale=0, new_stale=0, rules_changed=0, rules_unchanged=0).conflicts_unlisted
        == 0
    )
    assert dataclasses.replace(RESULT.counts, conflicts_unlisted=7).conflicts_unlisted == 7
    assert dataclasses.replace(RESULT.counts, conflicts_unlisted=0).conflicts_unlisted == 0
    with pytest.raises(
        ValueError, match=r"^ReportCounts\.conflicts_unlisted must not be negative$"
    ):
        dataclasses.replace(RESULT.counts, conflicts_unlisted=-1)


def _result_with(**changes: Any) -> RuleResult:
    return dataclasses.replace(RULE_RESULT, **changes)


def test_rule_result_accepts_the_most_partners_and_any_larger_total() -> None:
    ids = tuple(f"A.md:{n:02}" for n in range(MAX_CONFLICT_WITH))
    assert _result_with(conflict_with=ids, conflict_with_total=len(ids)).conflict_with == ids
    assert _result_with(conflict_with=ids, conflict_with_total=10_000).conflict_with_total == 10_000
    assert _result_with(conflict_with=(), conflict_with_total=0).conflict_with == ()
    assert _result_with(conflict_with=(), conflict_with_total=3, conflict_incomplete=True)


def test_rule_result_rejects_more_than_the_most_partners() -> None:
    ids = tuple(f"A.md:{n:02}" for n in range(MAX_CONFLICT_WITH + 1))
    with pytest.raises(
        ValueError, match=f"^RuleResult.conflict_with holds at most {MAX_CONFLICT_WITH} ids$"
    ):
        _result_with(conflict_with=ids, conflict_with_total=len(ids))


def test_rule_result_rejects_a_total_below_the_partners_shown() -> None:
    with pytest.raises(
        ValueError, match=r"^RuleResult.conflict_with_total must be at least len\(conflict_with\)$"
    ):
        _result_with(conflict_with=("A.md:1", "A.md:2"), conflict_with_total=1)


def test_rule_result_rejects_a_negative_total() -> None:
    with pytest.raises(ValueError, match=r"^RuleResult\.conflict_with_total must not be negative$"):
        _result_with(conflict_with=(), conflict_with_total=-1)


@pytest.mark.parametrize("ids", [("B.md:1", "A.md:1"), ("A.md:1", "A.md:1")])
def test_rule_result_rejects_partners_unsorted_or_repeated(ids: tuple[str, ...]) -> None:
    with pytest.raises(
        ValueError, match=r"^RuleResult\.conflict_with must be sorted with no duplicates$"
    ):
        _result_with(conflict_with=ids, conflict_with_total=len(ids))


def test_report_counts_conflicts_incomplete_defaults_to_zero_and_is_never_negative() -> None:
    plain = ReportCounts(stale=0, new_stale=0, rules_changed=0, rules_unchanged=0)
    assert plain.conflicts_incomplete == 0
    assert dataclasses.replace(RESULT.counts, conflicts_incomplete=4).conflicts_incomplete == 4
    with pytest.raises(
        ValueError, match=r"^ReportCounts\.conflicts_incomplete must not be negative$"
    ):
        dataclasses.replace(RESULT.counts, conflicts_incomplete=-1)


# --- ConflictIndex (I-13 C6 items 5 and 6) ---------------------------------------------------


def _group_key(name: str) -> GroupKey:
    return ("http-client", frozenset({name}), frozenset(), "")


def _index(
    members: dict[str, tuple[str, ...]], edges: tuple[tuple[str, str], ...], incomplete: set[str]
) -> ConflictIndex:
    """Groups named by key, each holding its sorted ids; ``edges`` join two groups."""
    names = sorted(members)
    adjacent: list[list[int]] = [[] for _ in names]
    for a, b in edges:
        adjacent[names.index(a)].append(names.index(b))
        adjacent[names.index(b)].append(names.index(a))
    return ConflictIndex(
        ids=tuple(members[n] for n in names),
        keys=tuple(_group_key(n) for n in names),
        adjacent=tuple(tuple(sorted(g)) for g in adjacent),
        incomplete_ids=frozenset(incomplete),
    )


def test_the_empty_index_knows_nothing() -> None:
    index = ConflictIndex()
    assert (index.partners("A.md:1"), index.total("A.md:1")) == ((), 0)
    assert not index.is_incomplete("A.md:1")
    assert index.incomplete == 0


def test_index_partners_total_and_incomplete() -> None:
    index = _index(
        {"x": ("A:1", "A:5"), "y": ("B:2",), "z": ("C:3", "C:4"), "w": ("D:1",)},
        (("x", "y"), ("x", "z")),
        {"D:1", "C:4"},
    )
    assert index.partners("A:1") == ("B:2", "C:3", "C:4")
    assert index.partners("B:2") == ("A:1", "A:5")
    assert [index.total(i) for i in ("A:1", "A:5", "B:2", "C:3", "C:4")] == [3, 3, 2, 2, 2]
    assert (index.partners("D:1"), index.total("D:1")) == ((), 0)
    assert [index.is_incomplete(i) for i in ("A:1", "C:4", "D:1")] == [False, True, True]
    assert index.incomplete == 2


def test_index_partners_are_capped_and_total_is_not() -> None:
    many = tuple(f"B:{n:03}" for n in range(MAX_CONFLICT_WITH + 7))
    index = _index({"x": ("A:1",), "y": many[:15], "z": many[15:]}, (("x", "y"), ("x", "z")), set())
    assert index.partners("A:1") == many[:MAX_CONFLICT_WITH]
    assert index.total("A:1") == len(many)
    assert len(index.partners("B:000")) == 1


def test_index_for_an_unknown_id_is_empty_even_beside_known_ones() -> None:
    index = _index({"x": ("A:1",), "y": ("B:1",)}, (("x", "y"),), set())
    assert (index.partners("nope"), index.total("nope")) == ((), 0)
    assert not index.is_incomplete("nope")


def test_index_is_a_value_type() -> None:
    first = _index({"x": ("A:1",), "y": ("B:1",)}, (("x", "y"),), {"A:1"})
    second = _index({"x": ("A:1",), "y": ("B:1",)}, (("x", "y"),), {"A:1"})
    assert first is not second
    assert first == second
    assert hash(first) == hash(second)
    assert first != _index({"x": ("A:1",), "y": ("B:1",)}, (("x", "y"),), set())
    assert first != _index({"x": ("A:1",), "y": ("B:1",)}, (), {"A:1"})
    assert "_by_rule" not in repr(first)


def test_index_rejects_lists_that_do_not_match_the_groups() -> None:
    # Built from the sample's own parts: dropping the last entry of each list in turn.
    good = CONFLICT_INDEX
    for field in ("ids", "keys", "adjacent"):
        short = {field: getattr(good, field)[:1]}
        with pytest.raises(
            ValueError,
            match=r"^ConflictIndex\.ids, keys and adjacent must have one entry per group$",
        ):
            dataclasses.replace(good, **short)


def _built(**changes: Any) -> ConflictIndex:
    """A valid three-group index (``a`` conflicts with ``b`` and ``c``), with ``changes``."""
    parts: dict[str, Any] = {
        "ids": (("A:1", "A:2"), ("B:1",), ("C:1",)),
        "keys": tuple(_group_key(n) for n in "abc"),
        "adjacent": ((1, 2), (0,), (0,)),
        "incomplete_ids": frozenset(),
    }
    return ConflictIndex(**{**parts, **changes})


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        (
            {"ids": (("A:1", "A:2"), ("B:1",), ("A:2",))},
            "ConflictIndex rule ids must be unique across groups",
        ),
        (
            {"ids": (("A:2", "A:1"), ("B:1",), ("C:1",))},
            "ConflictIndex group ids must be sorted with no duplicates",
        ),
        (
            {"ids": (("A:1", "A:1"), ("B:1",), ("C:1",))},
            "ConflictIndex group ids must be sorted with no duplicates",
        ),
        (
            {"keys": tuple(_group_key(n) for n in "bac")},
            "ConflictIndex groups must be in sorted key order",
        ),
        (
            {"keys": tuple(_group_key(n) for n in "aac")},
            "ConflictIndex groups must be in sorted key order",
        ),
        ({"adjacent": ((1, 2), (0,), (3,))}, "ConflictIndex adjacency index out of range"),
        ({"adjacent": ((1, 2), (0,), (-1,))}, "ConflictIndex adjacency index out of range"),
        ({"adjacent": ((1, 1, 2), (0,), (0,))}, "ConflictIndex adjacency must have no duplicates"),
        ({"adjacent": ((1, 2), (0,), ())}, "ConflictIndex adjacency must be symmetric"),
        ({"adjacent": ((1,), (0,), (0,))}, "ConflictIndex adjacency must be symmetric"),
        (
            {"adjacent": ((0, 1, 2), (0,), (0,))},
            "ConflictIndex group must not conflict with itself",
        ),
    ],
)
def test_index_rejects_a_broken_structure(changes: dict[str, Any], message: str) -> None:
    assert _built().total("A:1") == 2  # the unchanged parts are valid
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        _built(**changes)


def test_index_group_order_follows_the_whole_key() -> None:
    # Keys differ only in the checker, the preferred set, the prohibited set or the scope.
    base: GroupKey = ("http-client", frozenset({"x"}), frozenset({"y"}), "a")
    ordered: list[GroupKey] = [
        base,
        ("http-client", frozenset({"x"}), frozenset({"y"}), "b"),
        ("http-client", frozenset({"x"}), frozenset({"z"}), "a"),
        ("http-client", frozenset({"w", "x"}), frozenset({"y"}), "a"),
        ("logging", frozenset({"x"}), frozenset({"y"}), "a"),
    ]
    ordered.sort(key=group_key_order)
    assert (
        ConflictIndex(
            ids=tuple((f"r{n}",) for n in range(5)), keys=tuple(ordered), adjacent=((),) * 5
        ).incomplete
        == 0
    )
    assert group_key_order(ordered[0]) < group_key_order(ordered[-1])
    with pytest.raises(ValueError, match="sorted key order"):
        ConflictIndex(
            ids=tuple((f"r{n}",) for n in range(5)),
            keys=tuple(reversed(ordered)),
            adjacent=((),) * 5,
        )


class _Counted(tuple):  # type: ignore[type-arg]
    """A tuple that counts every access, to see whether queries touch the adjacency."""

    reads = 0

    def __getitem__(self, item: Any) -> Any:
        _Counted.reads += 1
        return super().__getitem__(item)

    def __iter__(self) -> Any:
        _Counted.reads += 1
        return super().__iter__()

    def __len__(self) -> int:
        _Counted.reads += 1
        return super().__len__()


def test_queries_never_touch_the_adjacency_after_the_index_is_built() -> None:
    # I-13 C6 item 8.5: partners, total and is_incomplete are lookups, not per-call work.
    ids = _Counted(_Counted(t) for t in (("A:1", "A:2"), ("B:1",), ("C:1",)))
    adjacent = _Counted(_Counted(t) for t in ((1, 2), (0,), (0,)))
    _Counted.reads = 0
    index = ConflictIndex(
        ids=ids,
        keys=tuple(_group_key(n) for n in "abc"),
        adjacent=adjacent,
        incomplete_ids=frozenset({"C:1"}),
    )
    built = _Counted.reads
    assert built > 0  # the counter sees the build (and so would see a per-query walk)
    queried = ("A:1", "A:2", "B:1", "C:1", "nope")
    for _ in range(20_000):
        for rule_id in queried:
            index.partners(rule_id)
            index.total(rule_id)
            index.is_incomplete(rule_id)
    assert _Counted.reads == built


def test_index_has_no_is_conflicting() -> None:
    # The status is ``total(id) > 0`` (I-13 C6 item 7): one source, never a second one.
    assert not hasattr(ConflictIndex, "is_conflicting")
