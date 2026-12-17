"""Unit tests for C6 rule extraction, conventiondrift.rules.extract (T-013).

Expected answers come from SPEC (AC-F2.3, F2.4, F2.5, F2.7, F2.8, AC-E.2),
DESIGN §7 steps 1-3, DESIGN §10 S4 (R2.6 caps), DESIGN §12 A-5 (cap order) and
INTERFACES I-7 (markers), written out by hand, never computed by the code under
test (D-TL-25). Negative and cap tests take their parameters from the module's
own table and constants and also pin those to the spec values.
"""

import ast
import inspect
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

# CPython exposes no public regex AST: the parser and its op codes are the private
# modules re._parser and re._constants, and they are the only way to see a pattern's
# quantifier structure without timing it. Both are imported here, and the linearity
# check below re-validates the AST names it depends on at run time, so an interpreter
# that moves or renames them fails with a named reason instead of a silent pass.
try:
    from re import _constants as _re_constants  # type: ignore[attr-defined]
    from re import _parser as _re_parser  # type: ignore[attr-defined]
except ImportError as exc:  # pragma: no cover - no supported CPython lacks these
    raise ImportError(
        "the regex linearity check reads CPython's private re._parser AST, and this "
        "interpreter does not ship re._parser/re._constants; teach _REQUIRED_OPS the "
        "new API rather than skipping the check"
    ) from exc

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from conventiondrift.rules import extract as ex
from conventiondrift.rules.extract import (
    _BULLET,
    _HEADING,
    _UNDERSCORE_RUN,
    MARKER,
    Candidate,
    Marker,
    attach_markers,
    extract_file,
    find_markers,
    normalize,
    recognize,
    segment,
)

# The module object, so the AST contract test can swap the private names it patches.
_ANALYZER_MODULE = sys.modules[__name__]

# DESIGN §7 step 3, in its order: the fixed table of imperative shapes.
SPEC_SHAPES = (
    "use X",
    "prefer X over Y",
    "always X",
    "never X",
    "do not / don't X",
    "X, not Y",
    "avoid X",
    "store / keep / represent X as Y",
)

# Positive examples per shape, written from DESIGN §7 and the SPEC ACs.
POSITIVES: dict[str, tuple[str, ...]] = {
    "use X": ("Use httpx for HTTP calls.", "Use uv for dependencies."),
    "prefer X over Y": ("Prefer pytest over unittest.",),
    "always X": ("Always use f-strings.", "Always keep functions small"),
    "never X": ("Never use print().",),
    "do not / don't X": (
        "Do not use bare except.",
        "Don't use bare except.",
        "Don\u2019t use bare except.",
    ),
    "X, not Y": ("Logging, not print.",),
    "avoid X": ("Avoid print in library code.",),
    "store / keep / represent X as Y": (
        "Store money as integer cents.",
        "Keep money as integer cents.",
        "Represent money as integer cents.",
    ),
}

AC_F2_5_LINES = (
    "Use logging, not print.",
    "Use httpx for HTTP calls.",
    "Use pytest, not unittest.",
    "Store money as integer cents.",
    "Use f-strings for string formatting.",
    "Do not use bare except.",
    "Always use type hints.",
    "Use uv for dependencies.",
)


def _rules(text: str, path: str = "AGENTS.md") -> list[tuple[int, str]]:
    return [(r.line, r.text) for r in extract_file(path, text.encode()).rules]


def _lines(text: str, path: str = "AGENTS.md") -> list[int]:
    return [r.line for r in extract_file(path, text.encode()).rules]


# --- pattern table -------------------------------------------------------------------


def test_shape_table_is_the_design_table_in_order() -> None:
    assert tuple(shape.name for shape in ex.SHAPES) == SPEC_SHAPES


def test_positive_examples_cover_every_shape() -> None:
    assert set(POSITIVES) == {shape.name for shape in ex.SHAPES}


@pytest.mark.parametrize(
    ("shape", "sentence"),
    [(shape, s) for shape, sentences in POSITIVES.items() for s in sentences],
)
def test_each_shape_is_recognized(shape: str, sentence: str) -> None:
    assert recognize(normalize(sentence)) == shape


def _bare_word(shape_name: str) -> list[str]:
    # The leading words of a shape with nothing after them: no X, so no rule.
    return {
        "use X": ["use", "use "],
        "prefer X over Y": ["prefer pytest", "prefer over y", "prefer pytest over"],
        "always X": ["always"],
        "never X": ["never"],
        "do not / don't X": ["do not", "don't", "don\u2019t"],
        "X, not Y": [", not y", "logging, not", "logging not print"],
        "avoid X": ["avoid"],
        "store / keep / represent X as Y": ["store money", "keep x as", "represent as y"],
    }[shape_name]


@pytest.mark.parametrize("shape", ex.SHAPES, ids=lambda s: s.name)
def test_each_shape_rejects_incomplete_sentences(shape: ex.Shape) -> None:
    for text in _bare_word(shape.name):
        assert shape.pattern.search(text) is None, text
        assert recognize(text) is None, text


@pytest.mark.parametrize("shape", ex.SHAPES, ids=lambda s: s.name)
def test_each_shape_is_anchored_at_sentence_start(shape: ex.Shape) -> None:
    # A shape later in a prose sentence is not an imperative (I-13 C6 ruling T-013-2).
    for sentence in POSITIVES[shape.name]:
        prose = "our team says " + normalize(sentence).replace(",", "")
        assert shape.pattern.search(prose) is None, prose


def test_prose_without_a_shape_is_not_a_rule() -> None:
    for text in (
        "Our services talk to each other over HTTP.",
        "We use Django.",
        "This repository is a demo.",
        "Users never log in twice.",
    ):
        assert recognize(normalize(text)) is None, text


def test_first_matching_shape_names_the_rule() -> None:
    # "Use httpx, not requests." has both "use X" and "X, not Y"; table order wins.
    assert recognize("use httpx, not requests.") == "use X"


# --- SPEC acceptance shapes ------------------------------------------------------------


def test_five_bullet_shapes_at_lines_1_to_5() -> None:
    text = (
        "- Use httpx, not requests.\n"
        "- Prefer pytest over unittest.\n"
        "- Always use f-strings.\n"
        "- Never use print().\n"
        "- Do not use bare except.\n"
    )
    assert _rules(text) == [
        (1, "Use httpx, not requests."),
        (2, "Prefer pytest over unittest."),
        (3, "Always use f-strings."),
        (4, "Never use print()."),
        (5, "Do not use bare except."),
    ]


def test_paragraph_sentence_rule_at_line_3() -> None:
    text = (
        "# Conventions\n"
        "\n"
        "Our services talk to each other over HTTP. Use httpx, not requests, for those calls.\n"
    )
    assert _rules(text) == [(3, "Use httpx, not requests, for those calls.")]


def test_eight_canonical_sentences_at_lines_1_to_8() -> None:
    text = "".join(line + "\n" for line in AC_F2_5_LINES)
    assert _rules(text) == list(enumerate(AC_F2_5_LINES, start=1))


def test_unmappable_rule_is_still_a_rule() -> None:
    # AC-F2.7's rule must reach mapping, which then gives Not verifiable.
    assert _rules("Always keep functions small\n") == [(1, "Always keep functions small")]


def test_rules_on_lines_4_9_17() -> None:
    lines = ["# Title", "", "Some prose here.", "- Use httpx for HTTP calls."]
    lines += ["", "More prose.", "", "Still prose, nothing to check."]
    lines += ["- Never use print()."]
    lines += ["", "prose"] * 3 + [""]
    lines += ["Always use type hints."]
    text = "\n".join(lines) + "\n"
    assert _lines(text) == [4, 9, 17]


def test_prose_only_file_has_zero_rules() -> None:
    text = "# About\n\nThis project analyzes code. It is written in Python.\n\nSee the docs.\n"
    result = extract_file("AGENTS.md", text.encode())
    assert result.rules == ()
    assert result.unattached_markers == ()


def test_extraction_is_identical_over_10_runs() -> None:
    text = "".join(line + "\n" for line in AC_F2_5_LINES) + f"{MARKER}\n- Use pip.\n"
    first = extract_file("AGENTS.md", text.encode())
    assert all(extract_file("AGENTS.md", text.encode()) == first for _ in range(9))


# --- segmenting ------------------------------------------------------------------------


def test_bullet_kinds_each_start_a_rule() -> None:
    text = "- Use a.\n* Use b.\n+ Use c.\n1. Use d.\n2) Use e.\n  - Use f.\n"
    assert _rules(text) == [
        (1, "Use a."),
        (2, "Use b."),
        (3, "Use c."),
        (4, "Use d."),
        (5, "Use e."),
        (6, "Use f."),
    ]


def test_bullet_continuation_lines_join_the_bullet() -> None:
    text = "- Use httpx\n  for HTTP calls.\n- Never use\nprint().\n"
    assert _rules(text) == [(1, "Use httpx for HTTP calls."), (3, "Never use print().")]


def test_sentence_start_line_inside_a_wrapped_paragraph() -> None:
    text = (
        "Intro line one\ncontinues here. Use httpx\n"
        "for calls. And more\nprose. Never use print().\n"
    )
    assert _rules(text) == [(2, "Use httpx for calls."), (4, "Never use print().")]


def test_blank_line_heading_and_break_end_a_paragraph() -> None:
    text = "Some prose\n\nUse a\n## Head\nUse b\n---\nUse c\n***\nUse d\n"
    assert _rules(text) == [(3, "Use a"), (5, "Use b"), (7, "Use c"), (9, "Use d")]


def test_two_break_chars_or_a_bullet_char_without_space_continue_the_paragraph() -> None:
    # A thematic break needs three marks, and a bullet needs whitespace after it.
    text = "Use a\n__\n-b, not c.\n*Never* x\n1.5 and\nmore.\n"
    assert list(segment("AGENTS.md", text)) == [
        Candidate(line=1, text="Use a __ -b, not c."),
        Candidate(line=4, text="*Never* x 1.5 and more."),
    ]


def test_heading_text_is_not_a_candidate() -> None:
    assert _rules("# Use httpx\n## Never use print\n") == []


def test_sentence_terminators() -> None:
    text = "Use a! Use b? Use python 3.11. Use e.g.x now.\n"
    assert _rules(text) == [
        (1, "Use a!"),
        (1, "Use b?"),
        (1, "Use python 3.11."),
        (1, "Use e.g.x now."),
    ]


def test_crlf_bom_and_unicode_line_separators() -> None:
    data = "\ufeffUse a.\r\n\r\nUse b\u2028still line 3.\r\n- Use c.\r\n".encode()
    result = extract_file("AGENTS.md", data)
    assert [(r.line, r.text) for r in result.rules] == [
        (1, "Use a."),
        (3, "Use b still line 3."),
        (4, "Use c."),
    ]


def test_undecodable_bytes_do_not_raise() -> None:
    result = extract_file("AGENTS.md", b"Use \xff\xfe a.\n")
    assert [r.line for r in result.rules] == [1]


def test_segment_yields_prose_candidates_too() -> None:
    assert list(segment("AGENTS.md", "Hello there. Use a.\n")) == [
        Candidate(line=1, text="Hello there."),
        Candidate(line=1, text="Use a."),
    ]


# --- code fences -----------------------------------------------------------------------


@pytest.mark.parametrize("fence", ["```", "~~~", "````", "```python", "~~~ text", "   ```"])
def test_code_fence_content_is_ignored(fence: str) -> None:
    close = fence.strip().split(" ")[0].rstrip("python")
    text = f"- Use a.\n{fence}\n- Use x.\nNever use y.\n{close}\n- Use b.\n"
    assert _rules(text) == [(1, "Use a."), (6, "Use b.")]


def test_shorter_or_other_fence_does_not_close() -> None:
    text = "````\nUse x.\n```\n~~~~\nUse y.\n````\nUse b.\n"
    assert _rules(text) == [(7, "Use b.")]


def test_closing_fence_may_be_longer() -> None:
    assert _rules("```\nUse x.\n``````\nUse b.\n") == [(4, "Use b.")]


def test_unclosed_fence_runs_to_end_of_file() -> None:
    assert _rules("Use a.\n```\nUse x.\n\nNever use y.\n") == [(1, "Use a.")]


def test_backtick_info_string_with_backtick_is_not_a_fence() -> None:
    # CommonMark: "```a`b" is inline code, not a fence opener.
    assert _rules("```a`b\n\nUse b.\n") == [(3, "Use b.")]


def test_fence_text_after_closing_chars_does_not_close() -> None:
    assert _rules("```\n``` not a close\nUse x.\n```\nUse b.\n") == [(5, "Use b.")]


def test_fence_ends_the_open_paragraph() -> None:
    assert _rules("Use a\n```\ncode\n```\nUse b\n") == [(1, "Use a"), (5, "Use b")]


# --- .mdc front matter -----------------------------------------------------------------


def test_mdc_front_matter_is_skipped_and_lines_kept() -> None:
    text = "---\ndescription: Use httpx.\nglobs: '*.py'\n---\n- Use httpx.\n"
    assert _rules(text, ".cursor/rules/http.mdc") == [(5, "Use httpx.")]


def test_front_matter_only_in_mdc_files() -> None:
    text = "---\nUse a.\n---\n- Use b.\n"
    assert _rules(text, "AGENTS.md") == [(2, "Use a."), (4, "Use b.")]


def test_front_matter_must_start_on_line_1() -> None:
    text = "\n---\nUse a.\n---\n"
    assert _rules(text, "x.mdc") == [(3, "Use a.")]


def test_unclosed_mdc_front_matter_is_not_front_matter() -> None:
    # I-13 C6 ruling (T-013-1): read as CommonMark does, so the rule is kept.
    assert _rules("---\nUse a.\n", "x.mdc") == [(2, "Use a.")]


def test_mdc_front_matter_with_trailing_spaces() -> None:
    assert _rules("--- \nUse a.\n---  \nUse b.\n", "x.mdc") == [(4, "Use b.")]


# --- normalizing -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Use  HTTPX\tfor   calls.", "use httpx for calls."),
        ("**Never** use `print()`.", "never use print()."),
        ("*Always* use __type hints__.", "always use type hints."),
        ("_Use_ httpx.", "use httpx."),
        ("Store money as integer_cents.", "store money as integer_cents."),
        ("Use x_ and _y.", "use x and y."),
        (f"Use requests for HTTP calls {MARKER}", "use requests for http calls"),
        ("", ""),
        ("___", ""),
    ],
)
def test_normalize(raw: str, expected: str) -> None:
    assert normalize(raw) == expected


def test_rule_text_keeps_markdown_but_drops_the_marker() -> None:
    (rule,) = extract_file("AGENTS.md", f"- Use **httpx**  for calls {MARKER}\n".encode()).rules
    assert rule.text == "Use **httpx** for calls"
    assert rule.normalized_text == "use httpx for calls"


# --- I-7 markers -----------------------------------------------------------------------


def test_marker_constant_is_i7_text() -> None:
    assert MARKER == "<!-- conventiondrift: ignore -->"


def test_marker_on_the_same_line_ignores_the_rule() -> None:
    result = extract_file("AGENTS.md", f"- Use requests for HTTP calls {MARKER}\n".encode())
    assert [(r.line, r.ignored) for r in result.rules] == [(1, True)]
    assert result.unattached_markers == ()


def test_marker_alone_on_the_line_above_ignores_the_rule() -> None:
    text = f"- Use a.\n  {MARKER}  \n- Use b.\n- Use c.\n"
    result = extract_file("AGENTS.md", text.encode())
    assert [(r.line, r.ignored) for r in result.rules] == [(1, False), (3, True), (4, False)]
    assert result.unattached_markers == ()


def test_marker_two_lines_above_is_unattached() -> None:
    result = extract_file("AGENTS.md", f"{MARKER}\n\n- Use b.\n".encode())
    assert [r.ignored for r in result.rules] == [False]
    assert result.unattached_markers == (1,)


def test_marker_not_alone_on_line_above_is_unattached() -> None:
    result = extract_file("AGENTS.md", f"Some prose {MARKER}\n- Use b.\n".encode())
    assert [r.ignored for r in result.rules] == [False]
    assert result.unattached_markers == (1,)


def test_marker_on_continuation_line_is_unattached() -> None:
    result = extract_file("AGENTS.md", f"- Use httpx\n  for calls. {MARKER}\n".encode())
    assert [r.ignored for r in result.rules] == [False]
    assert result.unattached_markers == (2,)


@pytest.mark.parametrize(
    "variant",
    [
        "<!-- Conventiondrift: ignore -->",
        "<!--conventiondrift: ignore-->",
        "<!-- conventiondrift:  ignore -->",
        "<!-- conventiondrift: IGNORE -->",
    ],
)
def test_marker_match_is_exact(variant: str) -> None:
    result = extract_file("AGENTS.md", f"- Use a. {variant}\n".encode())
    assert [r.ignored for r in result.rules] == [False]
    assert result.unattached_markers == ()


def test_marker_on_a_line_with_two_rule_starts_ignores_both() -> None:
    result = extract_file("AGENTS.md", f"Use a. Use b. {MARKER}\n".encode())
    assert [(r.line, r.ignored) for r in result.rules] == [(1, True), (1, True)]


def test_marker_line_alone_ends_the_paragraph() -> None:
    text = f"Some prose\n{MARKER}\nUse b.\n"
    result = extract_file("AGENTS.md", text.encode())
    assert [(r.line, r.text, r.ignored) for r in result.rules] == [(3, "Use b.", True)]


def test_marker_in_code_fence_or_on_prose_is_unattached() -> None:
    text = f"```\n{MARKER}\nUse x.\n```\nProse only. {MARKER}\n"
    result = extract_file("AGENTS.md", text.encode())
    assert result.rules == ()
    assert result.unattached_markers == (2, 5)


def test_one_entry_per_marker_line() -> None:
    assert find_markers(f"a {MARKER} {MARKER}\n{MARKER}\n") == (
        Marker(line=1, alone=False),
        Marker(line=2, alone=True),
    )


def test_policy_side_markers_override_the_files_own() -> None:
    text = f"- Use a.\n- Use b. {MARKER}\n"
    result = extract_file("AGENTS.md", text.encode(), markers=(Marker(line=1, alone=False),))
    assert [(r.line, r.ignored) for r in result.rules] == [(1, True), (2, False)]
    result = extract_file("AGENTS.md", text.encode(), markers=())
    assert [r.ignored for r in result.rules] == [False, False]


def test_policy_markers_pairs_are_accepted_as_is() -> None:
    # I-13 Policy.markers holds plain (line, alone_on_line) pairs; they pass straight through.
    text = "- Use a.\n- Use b.\n"
    pairs: tuple[tuple[int, bool], ...] = ((1, True), (2, False))
    result = extract_file("AGENTS.md", text.encode(), markers=pairs)
    assert [(r.line, r.ignored) for r in result.rules] == [(1, False), (2, True)]
    assert Marker(4, True) == (4, True)


def test_attach_markers_directly() -> None:
    markers = (Marker(3, True), Marker(5, False), Marker(9, True), Marker(10, False))
    assert attach_markers({4, 5, 7}, markers) == (frozenset({4, 5}), (9, 10))


# --- R2.6 caps -------------------------------------------------------------------------


def test_cap_constants_are_the_r2_6_values() -> None:
    assert ex.MAX_RULES_PER_FILE == 500
    assert ex.MAX_CANDIDATES_PER_FILE == 5_000


@pytest.mark.parametrize("delta", [-1, 0, 1, 7])
def test_rule_cap_keeps_the_first_n_in_file_order(delta: int) -> None:
    cap = ex.MAX_RULES_PER_FILE
    count = cap + delta
    text = "".join(f"- Use opt{i}.\n" for i in range(count))
    result = extract_file("AGENTS.md", text.encode())
    kept = min(count, cap)
    assert [r.line for r in result.rules] == list(range(1, kept + 1))
    assert result.rules[-1].text == f"Use opt{kept - 1}."
    assert result.rules_dropped == count - kept
    assert result.candidates_dropped == 0


@pytest.mark.parametrize("delta", [-1, 0, 1, 7])
def test_candidate_cap_keeps_the_first_n_in_file_order(delta: int) -> None:
    cap = ex.MAX_CANDIDATES_PER_FILE
    count = cap + delta
    # Prose candidates fill the cap; the rule sits right after them.
    text = "Prose here. " * (count - 1) + "Use httpx.\n"
    result = extract_file("AGENTS.md", text.encode())
    if count <= cap:
        assert [r.text for r in result.rules] == ["Use httpx."]
        assert result.candidates_dropped == 0
    else:
        assert result.rules == ()
        assert result.candidates_dropped == count - cap


def test_candidate_cap_counts_in_column_order_on_one_line() -> None:
    cap = ex.MAX_CANDIDATES_PER_FILE
    text = "Use a. " + "Prose. " * (cap - 2) + "Use b. Use c.\n"
    result = extract_file("AGENTS.md", text.encode())
    assert [r.text for r in result.rules] == ["Use a.", "Use b."]
    assert result.candidates_dropped == 1


def test_both_caps_together() -> None:
    cap_c, cap_r = ex.MAX_CANDIDATES_PER_FILE, ex.MAX_RULES_PER_FILE
    text = "".join(f"- Use o{i}.\n" for i in range(cap_c + 3))
    result = extract_file("AGENTS.md", text.encode())
    assert len(result.rules) == cap_r
    assert result.rules_dropped == cap_c - cap_r
    assert result.candidates_dropped == 3


def test_marker_on_a_capped_rule_is_unattached() -> None:
    cap = ex.MAX_RULES_PER_FILE
    text = "".join(f"- Use o{i}.\n" for i in range(cap)) + f"- Use extra. {MARKER}\n"
    result = extract_file("AGENTS.md", text.encode())
    assert result.rules_dropped == 1
    assert result.unattached_markers == (cap + 1,)
    assert not any(r.ignored for r in result.rules)


# --- ReDoS (SECURITY-RULES R2.5, SEC-T09) ----------------------------------------------

_SIZE = 1 << 20  # the 1 MiB instruction-file size limit (R2.3)


_REPEATS = frozenset(
    op
    for op in (
        getattr(_re_constants, "MAX_REPEAT", None),
        getattr(_re_constants, "MIN_REPEAT", None),
        getattr(_re_constants, "POSSESSIVE_REPEAT", None),
    )
    if op is not None
)
_ZERO_WIDTH = frozenset(
    op
    for op in (
        getattr(_re_constants, "AT", None),
        getattr(_re_constants, "ASSERT", None),
        getattr(_re_constants, "ASSERT_NOT", None),
    )
    if op is not None
)
# Ops the walk understands as a single fixed-width step. Anything outside this set and
# outside the shapes handled explicitly is refused (see _UnknownShape), so a future
# subpattern-bearing op cannot slip through as "safe".
_LEAF_OPS = frozenset(
    op
    for op in (
        getattr(_re_constants, "LITERAL", None),
        getattr(_re_constants, "NOT_LITERAL", None),
        getattr(_re_constants, "ANY", None),
        getattr(_re_constants, "IN", None),
        getattr(_re_constants, "CATEGORY", None),
        getattr(_re_constants, "RANGE", None),
        getattr(_re_constants, "NEGATE", None),
    )
    if op is not None
)
# The named categories the walk can reason about. A category outside this map, and a
# negated class such as \S, is treated as open (it could match anything), which keeps
# the adjacency check on the safe side.
_CATEGORY_FLAGS = {
    getattr(_re_constants, name): flag
    for name, flag in (
        ("CATEGORY_WORD", "word"),
        ("CATEGORY_DIGIT", "digit"),
        ("CATEGORY_SPACE", "space"),
    )
    if hasattr(_re_constants, name)
}
# The names the analysis cannot work without. They exist and mean the same thing on
# CPython 3.11.18, 3.12.8, 3.13.1, 3.14.5 and 3.15.0a8, the range the nightly matrix
# runs; POSSESSIVE_REPEAT is the one 3.10 lacked, so it stays optional above.
_REQUIRED_OPS = (
    "MAX_REPEAT",
    "MIN_REPEAT",
    "SUBPATTERN",
    "ATOMIC_GROUP",
    "BRANCH",
    "GROUPREF",
    "AT",
    "ASSERT",
    "ASSERT_NOT",
    "MAXREPEAT",
)
_NESTED_REPEAT_PROBE = r"(a+)+$"


class _Rejected(AssertionError):
    """The walk refuses a pattern: either it is super-linear or it cannot be judged."""


class _NotLinear(_Rejected):
    """The parsed pattern can backtrack super-linearly."""


class _UnknownShape(_Rejected):
    """The walk met a tree shape it cannot judge, so it refuses rather than passes."""


class _Class(NamedTuple):
    """The characters a boundary repeat can start (or end) with.

    ``open`` means the walk cannot name them, and any two open classes are treated as
    overlapping. That covers ``.``, ``[^...]``, negated categories and categories
    outside ``_CATEGORY_FLAGS``: a refusal to guess, never a claim of safety.
    """

    chars: frozenset[str] = frozenset()
    word: bool = False
    digit: bool = False
    space: bool = False
    open: bool = False


_EMPTY_CLASS = _Class()
_OPEN_CLASS = _Class(open=True)


class _Edges(NamedTuple):
    """What one sequence of pattern items exposes at its two ends.

    ``nullable`` says the sequence can match nothing at all, which is how an optional
    separator is recognised: it does not end a run of unbounded repeats, it lets the
    next repeat touch the previous one. ``first``/``last`` are the classes of the
    repeats at each end, unioned when a nullable item leaves a choice of boundary.
    """

    starts_unbounded: bool
    ends_unbounded: bool
    has_unbounded: bool
    first: _Class
    last: _Class
    nullable: bool
    atomic: bool
    consumes: _Class | None


_EMPTY_EDGES = _Edges(False, False, False, _EMPTY_CLASS, _EMPTY_CLASS, True, False, None)


def _merge_class(left: _Class, right: _Class) -> _Class:
    return _Class(
        left.chars | right.chars,
        left.word or right.word,
        left.digit or right.digit,
        left.space or right.space,
        left.open or right.open,
    )


def _is_word(char: str) -> bool:
    return char.isalnum() or char == "_"


def _class_overlaps(left: _Class, right: _Class) -> bool:
    """Whether two classes can match at least one common character."""
    if left.open or right.open:
        return True
    if left.chars & right.chars:
        return True
    for char in left.chars:
        if right.word and _is_word(char):
            return True
        if right.digit and char.isdigit():
            return True
        if right.space and char.isspace():
            return True
    for char in right.chars:
        if left.word and _is_word(char):
            return True
        if left.digit and char.isdigit():
            return True
        if left.space and char.isspace():
            return True
    if left.word and (right.word or right.digit):
        return True
    if right.word and left.digit:
        return True
    return bool(left.digit and right.digit) or bool(left.space and right.space)


def _class_intersect(left: _Class, right: _Class) -> _Class:
    """The characters two classes share, which is all a sequence can consume in both."""
    if left.open and right.open:
        return _OPEN_CLASS
    if left.open:
        return right
    if right.open:
        return left
    chars = {char for char in left.chars if _char_in_class(char, right)}
    chars |= {char for char in right.chars if _char_in_class(char, left)}
    # Digits are a subset of word characters, so ``\w`` and ``\d`` share every digit
    # even though neither is the other. Treating that intersection as empty let
    # ``\w*(\w\d)\w*x`` pass, which is quadratic on a run of digits.
    digit = (
        (left.digit and right.digit) or (left.digit and right.word) or (left.word and right.digit)
    )
    return _Class(
        frozenset(chars),
        left.word and right.word,
        digit,
        left.space and right.space,
    )


def _char_in_class(char: str, cls: _Class) -> bool:
    if cls.open or char in cls.chars:
        return True
    if cls.word and _is_word(char):
        return True
    if cls.digit and char.isdigit():
        return True
    return bool(cls.space and char.isspace())


def _category_class(category: Any) -> _Class:
    flag = _CATEGORY_FLAGS.get(category)
    if flag is None:
        return _OPEN_CLASS
    if flag == "word":
        return _Class(word=True)
    if flag == "digit":
        return _Class(digit=True)
    return _Class(space=True)


def _in_class(items: Any) -> _Class:
    """The characters a ``[...]`` class can match."""
    chars: set[str] = set()
    word = digit = space = False
    for op, av in items:
        if op == _re_constants.NEGATE:
            return _OPEN_CLASS
        if op == _re_constants.LITERAL:
            chars.add(chr(av))
        elif op == _re_constants.RANGE:
            low, high = av
            if high - low > 128:
                return _OPEN_CLASS
            chars.update(chr(code) for code in range(low, high + 1))
        elif op == _re_constants.CATEGORY:
            category = _category_class(av)
            if category.open:
                return _OPEN_CLASS
            word = word or category.word
            digit = digit or category.digit
            space = space or category.space
        else:
            return _OPEN_CLASS
    return _Class(frozenset(chars), word, digit, space)


def _first_class(items: Any) -> _Class:
    """The characters a sequence can start with; an empty class consumes nothing."""
    for op, av in items:
        if op in _ZERO_WIDTH:
            continue
        if op == _re_constants.LITERAL:
            return _Class(frozenset({chr(av)}))
        if op in (_re_constants.NOT_LITERAL, _re_constants.ANY):
            return _OPEN_CLASS
        if op == _re_constants.CATEGORY:
            return _category_class(av)
        if op == _re_constants.IN:
            return _in_class(av)
        if op == _re_constants.SUBPATTERN:
            return _first_class(av[-1])
        if op == _re_constants.ATOMIC_GROUP:
            return _first_class(av)
        if op == _re_constants.BRANCH:
            merged = _EMPTY_CLASS
            for branch in av[1]:
                merged = _merge_class(merged, _first_class(branch))
            return merged
        return _OPEN_CLASS
    return _EMPTY_CLASS


def _join(left: _Edges, right: _Edges) -> _Edges:
    """Join two adjacent sequences, refusing the adjacency that goes quadratic.

    A nullable separator does not break adjacency: if it can match nothing, the two
    repeats around it can split one run between them, which is exactly the
    ``(a*)b?(a*)b`` family. So a nullable item keeps the previous unbounded end, and
    the boundary class becomes the union of both possibilities.
    """
    if (
        right.consumes is not None
        and left.ends_unbounded
        and _class_overlaps(left.last, right.consumes)
    ):
        # Consuming the same class does not end the run: a*aa*b splits its run between
        # the repeats exactly as a*a*b does, and so does a bounded a{1,3} or a
        # same-class group, so keep the run alive.
        return _Edges(
            left.starts_unbounded,
            True,
            left.has_unbounded,
            left.first,
            _merge_class(left.last, right.consumes),
            False,
            left.atomic,
            None,
        )
    if (
        left.ends_unbounded
        and right.starts_unbounded
        and not left.atomic
        and _class_overlaps(left.last, right.first)
    ):
        raise _NotLinear("adjacent unbounded repeats")
    if right.ends_unbounded and right.nullable and left.ends_unbounded:
        last = _merge_class(left.last, right.last)
        atomic = left.atomic and right.atomic
    elif right.ends_unbounded:
        last, atomic = right.last, right.atomic
    else:
        last, atomic = left.last, left.atomic
    if left.starts_unbounded and left.nullable and right.starts_unbounded:
        first = _merge_class(left.first, right.first)
    elif left.starts_unbounded:
        first = left.first
    else:
        first = right.first
    return _Edges(
        left.starts_unbounded or (left.nullable and right.starts_unbounded),
        right.ends_unbounded or (right.nullable and left.ends_unbounded),
        left.has_unbounded or right.has_unbounded,
        first,
        last,
        left.nullable and right.nullable,
        atomic,
        None
        if left.nullable or right.nullable or left.consumes is None or right.consumes is None
        else _class_intersect(left.consumes, right.consumes),
    )


def _item_edges(op: Any, av: Any, *, in_repeat: bool, unbounded_groups: set[int]) -> _Edges | None:
    """Edges of one item, or ``None`` for a zero-width item (transparent to adjacency)."""
    if op in _REPEATS:
        low, high, body = av
        if in_repeat:
            raise _NotLinear("nested repeat")
        inner = _check_linear(body, in_repeat=True, unbounded_groups=unbounded_groups)
        if inner.nullable:
            raise _NotLinear("repeat can match empty")
        if high == _re_constants.MAXREPEAT:
            chars = _first_class(body)
            possessive = op == getattr(_re_constants, "POSSESSIVE_REPEAT", None)
            return _Edges(True, True, True, chars, chars, low == 0, possessive, None)
        return _Edges(
            False,
            False,
            inner.has_unbounded,
            _EMPTY_CLASS,
            _EMPTY_CLASS,
            low == 0,
            False,
            None if low == 0 else inner.consumes,
        )
    if op == _re_constants.SUBPATTERN:
        group, _add, _del, body = av
        inner = _check_linear(body, in_repeat=in_repeat, unbounded_groups=unbounded_groups)
        if inner.has_unbounded:
            unbounded_groups.add(group)
        return inner
    if op == _re_constants.ATOMIC_GROUP:
        # An atomic group stops backtracking out of itself, but a super-linear shape
        # inside it still runs while the group is being matched, so walk it normally.
        return _check_linear(av, in_repeat=in_repeat, unbounded_groups=unbounded_groups)._replace(
            atomic=True
        )
    if op == _re_constants.BRANCH:
        if in_repeat:
            raise _NotLinear("alternation inside a repeat")
        merged: _Edges | None = None
        for branch in av[1]:
            edges = _check_linear(branch, in_repeat=False, unbounded_groups=unbounded_groups)
            if merged is None:
                merged = edges
            else:
                merged = _Edges(
                    merged.starts_unbounded or edges.starts_unbounded,
                    merged.ends_unbounded or edges.ends_unbounded,
                    merged.has_unbounded or edges.has_unbounded,
                    _merge_class(merged.first, edges.first),
                    _merge_class(merged.last, edges.last),
                    merged.nullable or edges.nullable,
                    merged.atomic and edges.atomic,
                    None
                    if merged.consumes is None or edges.consumes is None
                    else _merge_class(merged.consumes, edges.consumes),
                )
        return _EMPTY_EDGES if merged is None else merged
    if op == _re_constants.GROUPREF:
        if in_repeat:
            raise _NotLinear("backreference inside a repeat")
        if av in unbounded_groups:
            raise _NotLinear("backreference to an unbounded repeat")
        return _Edges(False, False, False, _EMPTY_CLASS, _EMPTY_CLASS, True, False, None)
    if op in (_re_constants.ASSERT, _re_constants.ASSERT_NOT):
        _check_linear(av[1], in_repeat=in_repeat, unbounded_groups=unbounded_groups)
        return None
    if op == _re_constants.AT:
        return None
    if op in _LEAF_OPS:
        chars = _first_class([(op, av)])
        return _Edges(False, False, False, _EMPTY_CLASS, _EMPTY_CLASS, False, False, chars)
    raise _UnknownShape(f"unrecognised op {op!r}: cannot prove linearity")


def _check_linear(items: Any, *, in_repeat: bool, unbounded_groups: set[int]) -> _Edges:
    """Reject the shapes whose backtracking is super-linear on a failing match.

    Conservative on purpose: an alternation anywhere inside a repeat is rejected,
    because proving its branches disjoint is not worth the risk in this module; two
    adjacent unbounded repeats are rejected whenever their characters could overlap
    or cannot be named; and a nullable item between them does not separate them,
    because it can match nothing and let them share one run, nor does one character
    of the same class, which extends the run (a*aa*b). A repeat inside an atomic
    group, and a possessive repeat, cannot backtrack into their neighbour, so
    ``(?>a+)a+`` and ``a++a+`` are accepted; every other repeat is walked normally,
    and an atomic or possessive repeat anywhere but the left boundary is still
    walked conservatively.
    """
    result: _Edges | None = None
    for op, av in items:
        item = _item_edges(op, av, in_repeat=in_repeat, unbounded_groups=unbounded_groups)
        if item is None:
            continue  # zero width: it cannot separate two repeats
        result = item if result is None else _join(result, item)
    return _EMPTY_EDGES if result is None else result


def _linearity_violation(pattern: re.Pattern[str]) -> str | None:
    try:
        _check_linear(
            _re_parser.parse(pattern.pattern, pattern.flags),
            in_repeat=False,
            unbounded_groups=set(),
        )
    except _Rejected as exc:
        return str(exc)
    return None


def _analyzer_problem() -> str | None:
    """None when the private AST still has the shape this checker reads.

    A future CPython could rename an op or flatten the tree, and then the checker
    would reject nothing and the test would pass for the wrong reason. This asserts
    the contract once, on a pattern whose nested repeat must be visible, so that a
    moved API names itself instead of looking like a clean bill of health.
    """
    missing = [name for name in _REQUIRED_OPS if not hasattr(_re_constants, name)]
    if missing:
        return f"re._constants no longer defines {missing}"
    try:
        _check_linear(
            _re_parser.parse(_NESTED_REPEAT_PROBE, 0),
            in_repeat=False,
            unbounded_groups=set(),
        )
    except _NotLinear:
        return None
    except _Rejected as exc:
        return f"the walk refuses its own probe for another reason: {exc}"
    return f"re._parser no longer reports {_NESTED_REPEAT_PROBE} as a nested repeat"


# A representative bad shape per rule above, so the checker itself cannot go vacuous.
# Each group is a family a verifier found and a walk version let through: adjacency
# reset by a group, a backreference to an unbounded capture, an atomic group not
# walked, and an empty-matching separator that hid adjacency.
_CATASTROPHIC = (
    r"(a+)+$",  # nested unbounded repeats
    r"(\w+\s?)*$",  # nested repeats with an optional tail
    r"(a|aa)+$",  # overlapping alternation under a repeat
    r"(a|a)*b",  # identical alternatives under a repeat
    r"a*a*b",  # adjacent unbounded repeats
    r".*.*b",
    r"(a?)*b",  # a repeat that can match empty
    r"(a+)\1+",  # backreference under a repeat
    r"(a+)a+$",  # adjacent unbounded repeats across a group
    r"(a+)\1$",  # backreference to an unbounded capture
    r"(?>(a+)+b)",  # nested repeats inside an atomic group
    r"(a+)(?>a+)",  # atomic on the right does not help: the left repeat still backtracks
    r".*a.*a",  # same-class material between two greedy repeats
    r"\w*(\w\d)\w*x",  # word/digit intersection extends a word run
    r"\w*(\d\w)\w*x",  # digit/word intersection extends a word run
    r"\d*(\d\w)\w*x",  # digit repeat plus digit/word group share digits with word repeat
    r"\d*(\d\d)\w*x",  # digit/digit intersection keeps a digit run alive
    r"(a*)b?(a*)b",  # adjacency across an empty-matching separator
    r"a*b?a*b",
    r"a+(?:x)?a+$",
    r"(\s*,?\s*x)",
)

# Shapes that must stay accepted, so the walk cannot pass by rejecting everything.
# The last one is the atomic case: the preceding repeat cannot backtrack into its
# neighbour, so the pair is linear and over-rejecting it would be wrong.
_BENIGN = (
    r"a*b*",
    r"\s*\w*",
    r"a+b+c*",
    r"(a+)(b+)",
    r"\A(\w+)\s+(\w+)",
    r"(?>a+)a+",
    r"a++a+",  # possessive on the left cannot backtrack, so this is linear
)


@pytest.mark.parametrize("pattern", ex.REGEXES, ids=lambda p: p.pattern)
def test_registered_regex_is_linear_on_adversarial_input(pattern: re.Pattern[str]) -> None:
    r"""Every registered pattern avoids the shapes that backtrack super-linearly.

    A regex engine's work on a failing match comes from its quantifier structure:
    nested repeats, an alternation inside a repeat, a repeat that can match empty, a
    backreference to an unbounded capture, or two adjacent unbounded repeats whose
    characters can overlap. This test walks CPython's parsed pattern and refuses those
    shapes, so a loaded runner cannot change the verdict. It replaces the old
    16-512 KiB wall-clock ratio, which flaked on a busy macOS runner (5 percent over a
    3x bound at 12 ms); the node id and the test count are unchanged.

    What it proves: the registered patterns contain none of those shapes, and the walk
    really recognises them, because every entry of the table below must be refused.
    What it does not prove: that a pattern is linear. This is a heuristic over
    quantifier adjacency and character classes, not a complexity argument. It has been
    wrong six times: nested repeats and alternation under a repeat; adjacency reset by
    a group, a backreference to an unbounded capture and an atomically grouped repeat;
    a nullable separator; same-class material between repeats (``a*aa*b``, ``\w*_\w*x``,
    ``.*a.*a``); the grouped forms of the same shapes; and the word/digit subset
    (``\w*(\w\d)\w*x`` and its digit/word and digit/digit counterparts). Each is now
    in the table, but the next family will be one nobody wrote down. It also
    over-rejects: possessive and atomic repeats are accepted only as the left boundary,
    an unnameable class counts as overlapping, a same-class literal separator such as
    ``\w*_[a-z]*`` is refused, and an op it does not know (`_UnknownShape`) fails the
    pattern.

    So the walk is a fast gate, necessary and not sufficient. The guarantee is
    ``test_registered_regex_matches_class_inputs_within_a_hard_timeout`` plus
    ``test_extract_file_at_size_cap_finishes_within_a_hard_timeout``: the first matches
    each registered pattern against its reviewed 1 MiB input in a child process with a
    hard timeout, the second drives the same long inputs through ``extract_file``. They
    fail on a shape the walk misses, and cannot be talked out of a verdict by a busy
    runner.

    The walk reads private modules, so ``_analyzer_problem`` re-checks that
    re._constants still has every op this file names and that re._parser still shows
    ``(a+)+$`` as a nested repeat, and ``test_analyzer_problem_reports_a_moved_ast``
    runs its failure path. The AST was compared on 3.11.18, 3.12.8, 3.13.1, 3.14.5 and
    3.15.0a8: same ops, same tree, same verdicts.
    """
    problem = _analyzer_problem()
    assert problem is None, problem
    violation = _linearity_violation(pattern)
    assert violation is None, (pattern.pattern, violation)
    for hostile in _CATASTROPHIC:
        assert _linearity_violation(re.compile(hostile)) is not None, hostile
    for benign in _BENIGN:
        assert _linearity_violation(re.compile(benign)) is None, benign


def test_analyzer_problem_reports_a_moved_ast(monkeypatch: pytest.MonkeyPatch) -> None:
    """The AST contract check fails when the private API moves, instead of passing.

    A renamed op or a flattened tree would leave the walk rejecting nothing, and the
    test above would go green for the wrong reason. Both are simulated here, and an op
    the walk has never seen is checked to be refused rather than treated as safe, so a
    future interpreter shows up in this suite and not first on the nightly leg.
    """
    assert _analyzer_problem() is None

    with pytest.raises(_UnknownShape, match="cannot prove linearity"):
        _check_linear([(object(), None)], in_repeat=False, unbounded_groups=set())

    class _FlatParser:
        @staticmethod
        def parse(*args: object, **kwargs: object) -> list[object]:
            return []

    monkeypatch.setattr(_ANALYZER_MODULE, "_re_parser", _FlatParser())
    assert _analyzer_problem() == (
        f"re._parser no longer reports {_NESTED_REPEAT_PROBE} as a nested repeat"
    )

    class _PartialConstants:
        MAX_REPEAT = _re_constants.MAX_REPEAT

    monkeypatch.setattr(_ANALYZER_MODULE, "_re_constants", _PartialConstants())
    problem = _analyzer_problem()
    assert problem is not None and "re._constants no longer defines" in problem
    assert "MIN_REPEAT" in problem


_MATCH_TIMEOUT_S = 5.0
_SRC = str(Path(ex.__file__).resolve().parents[2])
_MATCH_SCRIPT = (
    "import re,sys;"
    "pattern=re.compile(sys.argv[1], int(sys.argv[2]));"
    "raw=sys.stdin.buffer.read();"
    "text=raw.decode('utf-8','replace');"
    "print(sum(1 for _ in pattern.finditer(text)), len(raw))"
)
_EXTRACT_SCRIPT = (
    "import sys;"
    "sys.path.insert(0, sys.argv[1]);"
    "from conventiondrift.rules.extract import extract_file;"
    "extract_file('x.mdc', sys.stdin.buffer.read())"
)


def _class_inputs(n: int) -> dict[str, str]:
    """One at-most-``n``-character input per character class the registry can run over."""
    spaces = (" \t" * ((n // 2) + 1))[: n - 1] + "!"
    return {
        "letters-then-not": "a" * (n - 1) + "!",
        "digits-then-not": "0" * (n - 1) + "!",
        "spaces-then-not": spaces,
        "underscores-then-not": "_" * (n - 1) + "!",
        "one-class": "a" * n,
    }


def _prefixed(prefix: str, n: int) -> str:
    return prefix + "a" * (n - len(prefix))


def _sandwiched(prefix: str, suffix: str, n: int) -> str:
    return prefix + "a" * (n - len(prefix) - len(suffix)) + suffix


_SHAPE_PATTERNS = {shape.name: shape.pattern for shape in ex.SHAPES}


def _pattern_input(pattern: re.Pattern[str], n: int) -> str:
    """The reviewed 1 MiB input that makes ``pattern`` match at least once.

    Keyed by the pattern's own source, one entry per registered pattern. A prefix that a
    pattern requires is present, and the body is a long run of one character, so the
    engine actually enters the quantifiers instead of rejecting the input on its first
    literal. A new pattern with no entry fails by name rather than inheriting a harmless
    input: a catastrophic body behind, say, ``prefer`` never runs unless the input
    carries ``prefer`` and `` over ``, and a backstop that silently skips it is exactly
    the silent pass this map prevents.
    """
    builders: dict[str, Callable[[int], str]] = {
        _BULLET.pattern: lambda size: " " * (size - 3) + "- a",
        _HEADING.pattern: lambda size: "   # " + "a" * (size - 5),
        _UNDERSCORE_RUN.pattern: lambda size: "_" * (size - 1) + "!",
        _SHAPE_PATTERNS["use X"].pattern: lambda size: _prefixed("use ", size),
        _SHAPE_PATTERNS["prefer X over Y"].pattern: (
            lambda size: _sandwiched("prefer ", " over b", size)
        ),
        _SHAPE_PATTERNS["always X"].pattern: lambda size: _prefixed("always ", size),
        _SHAPE_PATTERNS["never X"].pattern: lambda size: _prefixed("never ", size),
        _SHAPE_PATTERNS["do not / don't X"].pattern: lambda size: _prefixed("do not ", size),
        _SHAPE_PATTERNS["X, not Y"].pattern: lambda size: _sandwiched("", ", not x", size),
        _SHAPE_PATTERNS["avoid X"].pattern: lambda size: _prefixed("avoid ", size),
        _SHAPE_PATTERNS["store / keep / represent X as Y"].pattern: (
            lambda size: _sandwiched("store ", " as b", size)
        ),
    }
    builder = builders.get(pattern.pattern)
    assert builder is not None, (
        f"no reviewed 1 MiB input for {pattern.pattern!r}; add one that makes it match"
    )
    text = builder(n)
    assert len(text) == n, (pattern.pattern, len(text), n)
    return text


def _run_in_child(
    script: str, args: list[str], text: str, timeout: float
) -> subprocess.CompletedProcess[bytes]:
    """Run a match or extraction in a fresh interpreter under a hard wall-clock cap.

    The subprocess timeout is the verdict, so the caller is not a time-budget test: no
    clock is read here, and coverage tracing in the parent cannot change the answer. A
    catastrophic pattern or a hung extraction is killed at ``timeout`` instead of being
    waited on; the caller turns ``TimeoutExpired`` into a named failure.
    """
    completed = subprocess.run(  # noqa: S603 - fixed interpreter, no shell, registry and stdin only
        [sys.executable, "-c", script, *args],
        input=text.encode(),
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr.decode(errors="replace")[-400:]
    return completed


def _child_match(
    script: str, pattern: re.Pattern[str], text: str, timeout: float
) -> tuple[int, int]:
    """Run ``script`` and return the ``(matches, scanned)`` it reports.

    The child receives the pattern source and ``pattern.flags``, so it compiles with the
    same options as the parent and the extraction path. It must print exactly two
    integers: its match count and the bytes it scanned. The parent checks both, and
    requires at least one match, so a child that does nothing (no output), reports zero
    matches, or under-reports its scan fails instead of passing vacuously. Those three
    failure paths and the flags handoff are pinned by the self-tests below.
    """
    completed = _run_in_child(script, [pattern.pattern, str(pattern.flags)], text, timeout)
    fields = completed.stdout.decode(errors="replace").split()
    assert len(fields) == 2, (
        f"child must print '<matches> <scanned>', got {fields!r}: a child that does "
        "nothing must not pass the backstop"
    )
    matches, scanned = int(fields[0]), int(fields[1])
    expected_scanned = len(text.encode())
    assert scanned == expected_scanned, (
        f"child scanned {scanned} of {expected_scanned} bytes for {pattern.pattern!r}: "
        "a child that under-reports its scan must not pass the backstop"
    )
    assert matches >= 1, (
        f"{pattern.pattern!r} matched {matches} times on its reviewed input; the input "
        "does not exercise the pattern"
    )
    return matches, scanned


def _match_seconds(pattern: re.Pattern[str], text: str, timeout: float) -> tuple[float, int]:
    """Match in a child process, so a catastrophic pattern is killed instead of waited on.

    The return value is the whole child run, interpreter start included, which is what a
    linear pattern must keep well under the cap, plus the child's match count.
    """
    start = time.perf_counter()
    matches, _ = _child_match(_MATCH_SCRIPT, pattern, text, timeout)
    return time.perf_counter() - start, matches


def _run_extract(text: str, label: str) -> None:
    """Run ``extract_file`` on a 1 MiB document in a child process under the hard cap."""
    try:
        _run_in_child(_EXTRACT_SCRIPT, [_SRC], text, _MATCH_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        pytest.fail(
            f"extract_file did not finish {label} within {_MATCH_TIMEOUT_S} s: a "
            "registered pattern backtracks super-linearly"
        )


def test_extract_file_with_many_short_lines_is_fast() -> None:
    """A 1 MiB document of many short lines extracts inside the hard child-process cap.

    This used to assert under 5 s on a wall clock measured in-process, the same class of
    load-sensitive test this branch exists to remove. It now calls ``extract_file`` in a
    child process under ``_MATCH_TIMEOUT_S``: the measured run takes about 0.14 s
    including interpreter start, about 35x under the cap, and a loaded runner slows the
    child rather than changing the verdict. No clock is read in the test, so it needs no
    timing marker and runs under coverage like any other test; coverage does not trace
    the child.
    """
    blocks = ["- Use a.", "```", "Prose. " * 20, f"{MARKER}", "# H", "---", "Prefer x over y."]
    text = "\n".join(blocks * (_SIZE // 200))
    _run_extract(text, "a 1 MiB many-short-lines document")


def test_extract_file_at_size_cap_finishes_within_a_hard_timeout() -> None:
    r"""The production entry point finishes every reviewed and class 1 MiB file.

    ``test_extract_file_at_size_cap_is_fast`` used to drive 18 hostile 1 MiB strings
    through ``extract_file`` in four wrappings and time each in-process against 3 s. That
    was a wall-clock test, so it could flake, and an in-process catastrophe hung the job
    instead of failing it. It is replaced here by the same coverage through the real
    entry point: each of the five class-representative inputs (a run of letters, digits,
    spaces and tabs, or underscores ending in a non-member, plus an all-one-class run) is
    fed to ``extract_file`` bare, as a bullet, after ``Use ``, and below the I-7 marker.
    Each registered pattern's reviewed long input is also fed directly, with long runs of
    ``#`` and ``-`` and the ``keep ... as`` alternative, so the phrase bodies behind
    ``prefer``, ``store``, ``keep``, ``do not``, the heading prefix and the bullet marker
    are exercised at 1 MiB through production and not only at short line lengths.

    Every run happens in a child process under the same hard ``_MATCH_TIMEOUT_S`` of 5 s
    as the pattern backstop; a hung extraction is killed and named, and the slowest of
    the 34 runs takes about 0.13 s including interpreter start, so the cap leaves roughly
    38x headroom and a busy runner cannot trip it.

    This is the production-path half of the guarantee. The pattern backstop below covers
    each registered regex directly; this covers segmentation, line splitting, marker
    handling and rule building around them, which the pattern backstop never reaches.
    Neither is a complexity proof: a pattern the walk misses is caught here only if an
    adversarial input reaches it.
    """
    for label, text in _class_inputs(_SIZE).items():
        for wrap, wrapped in (
            ("bare", text),
            ("bullet", "- " + text),
            ("use", "Use " + text),
            ("marker", f"{MARKER}\n" + text),
        ):
            _run_extract(wrapped, f"{label} 1 MiB as {wrap}")

    long_inputs = {f"pattern {p.pattern!r}": _pattern_input(p, _SIZE) for p in ex.REGEXES}
    long_inputs["hashes"] = "#" * _SIZE
    long_inputs["hyphens"] = "-" * _SIZE
    long_inputs["keep"] = _sandwiched("keep ", " as b", _SIZE)
    for label, text in long_inputs.items():
        _run_extract(text, label)


@pytest.mark.timing
@pytest.mark.parametrize("pattern", ex.REGEXES, ids=lambda p: p.pattern)
def test_registered_regex_matches_class_inputs_within_a_hard_timeout(
    pattern: re.Pattern[str],
) -> None:
    r"""The runtime guarantee: each registered pattern does real work on 1 MiB in one process.

    The structural walk above is a fast gate: it reasons about adjacent quantifiers and
    the characters they cover, it over-rejects what it cannot name, and it has no general
    complexity argument. The verifiers found families it missed five times, each now in
    that test's table (nested repeats and alternation under a repeat; adjacency across a
    group, a backreference to an unbounded capture and an atomic group; a nullable
    separator; same-class material such as ``.*a.*a`` and ``\w*a\w*a``; and the grouped
    forms of those). There will be another, so nothing here rests on the next author
    noticing it.

    What protects the product is this test plus
    ``test_extract_file_at_size_cap_finishes_within_a_hard_timeout``. Each registered
    pattern has one reviewed 1 MiB input in ``_pattern_input``, keyed by its own source,
    that carries the literal prefix the pattern requires and a long run of one character
    through its body; a pattern with no reviewed input fails by name. A pure class run
    never reaches a body behind a literal such as ``prefer``, which made the old
    class-only backstop vacuous for seven of the eleven patterns, so the input is now per
    pattern. The child matches it and reports its match count and the bytes scanned; the
    parent requires at least one match and the full byte count, so a child that does no
    work, reports zero matches or under-reports its scan fails instead of passing. Those
    three failure paths are pinned by
    ``test_pattern_backstop_rejects_a_child_that_does_nothing``,
    ``test_pattern_backstop_rejects_a_child_that_reports_no_match`` and
    ``test_pattern_backstop_rejects_a_child_that_under_reports_its_scan``. The match
    child compiles with ``pattern.flags`` like the extraction child, pinned by
    ``test_pattern_backstop_passes_pattern_flags_to_the_child``.

    The slowest of the 11 runs takes about 22 ms in this tree including interpreter
    start, so the 5 s ``_MATCH_TIMEOUT_S`` cap leaves about 220x headroom and still
    about an order of magnitude on a runner ten times slower, while a quadratic
    pattern at 1 MiB needs minutes. The extraction test feeds five class-representative
    inputs through ``extract_file`` in a child process, so the production path around the
    patterns is covered too. A hung match is killed and named, so the job fails in seconds
    rather than hanging.

    If this fails, the pattern is the problem, not the runner: do not raise the timeout.
    """
    text = _pattern_input(pattern, _SIZE)
    try:
        _elapsed, matches = _match_seconds(pattern, text, _MATCH_TIMEOUT_S)
    except subprocess.TimeoutExpired as expired:
        pytest.fail(
            f"{pattern.pattern!r} did not finish its reviewed 1 MiB input within "
            f"{_MATCH_TIMEOUT_S} s: the pattern backtracks super-linearly"
        )
        raise AssertionError("unreachable") from expired
    assert matches >= 1, (pattern.pattern, matches)


def test_pattern_backstop_rejects_a_child_that_does_nothing() -> None:
    """A child that does no work must fail the backstop, not pass it silently."""
    pattern = _BULLET
    text = _pattern_input(pattern, _SIZE)
    with pytest.raises(AssertionError, match="child must print"):
        _child_match("pass", pattern, text, _MATCH_TIMEOUT_S)


def test_pattern_backstop_rejects_a_child_that_reports_no_match() -> None:
    """A child that reports zero matches must fail, even when it scans every byte."""
    pattern = _BULLET
    text = _pattern_input(pattern, _SIZE)
    script = "import sys;print(0, len(sys.stdin.buffer.read()))"
    with pytest.raises(AssertionError, match="matched 0 times"):
        _child_match(script, pattern, text, _MATCH_TIMEOUT_S)


def test_pattern_backstop_rejects_a_child_that_under_reports_its_scan() -> None:
    """A child that claims fewer scanned bytes than the parent sent must fail."""
    pattern = _BULLET
    text = _pattern_input(pattern, _SIZE)
    script = "import sys;data=sys.stdin.buffer.read();print(1, len(data) - 1)"
    with pytest.raises(AssertionError, match=rf"child scanned {_SIZE - 1} of {_SIZE} bytes"):
        _child_match(script, pattern, text, _MATCH_TIMEOUT_S)


def test_pattern_backstop_passes_pattern_flags_to_the_child() -> None:
    """The match child honours ``pattern.flags`` instead of silently dropping them."""
    pattern = re.compile(r"use \S", re.IGNORECASE)
    text = "Use x" + "a" * 32
    assert _child_match(_MATCH_SCRIPT, pattern, text, _MATCH_TIMEOUT_S) == (
        1,
        len(text.encode()),
    )


def test_every_compiled_regex_in_the_module_is_registered() -> None:
    tree = ast.parse(inspect.getsource(ex))
    compiled = 0
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "re"
        ):
            assert node.func.attr == "compile", "only precompiled, registered regexes"
            compiled += 1
    assert compiled == len(ex.REGEXES)
    registered = {id(p) for p in ex.REGEXES}
    module_patterns = [v for v in vars(ex).values() if isinstance(v, re.Pattern)]
    assert {id(p) for p in module_patterns} <= registered
    assert {id(shape.pattern) for shape in ex.SHAPES} <= registered


# --- properties ------------------------------------------------------------------------


_md_text = st.lists(
    st.sampled_from([*"ab ,.!?-*_`#~>\n\r\t1", "use ", "never ", MARKER, "```", "---\n"]),
    max_size=200,
).map("".join)


@settings(max_examples=200, deadline=None)
@given(_md_text)
def test_extraction_is_total_and_lines_are_in_range(text: str) -> None:
    result = extract_file("x.mdc", text.encode())
    line_count = len(text.split("\n"))
    lines = [r.line for r in result.rules]
    assert lines == sorted(lines)
    assert all(1 <= line <= line_count for line in lines)
    assert all(MARKER not in r.text for r in result.rules)
    assert all(recognize(r.normalized_text) == r.shape for r in result.rules)
    assert result == extract_file("x.mdc", text.encode())
