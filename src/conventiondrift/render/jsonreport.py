"""C11 JSON report: INTERFACES I-9, ``--format json`` and ``report-path`` (T-026).

The report is one JSON object with sorted keys, 2-space indentation, LF line endings and one
final newline. It has no wall-clock timestamp and no absolute path, so the same input gives
the same bytes (AC-N4.1). ``Result`` maps to I-9 one-to-one (I-13): field names follow I-9,
``percent`` is computed here for display only, and instruction files are listed as paths.

Repository text (rule text, paths, options, ``new_text``) is data here, not markup: the
serializer encodes it as JSON strings with ``ensure_ascii``, so every non-ASCII character,
including bidi, zero-width, separator and lone-surrogate code points, is written as a
``\\uXXXX`` escape and the output is pure ASCII (valid UTF-8). Nothing in this module
escapes text itself (SECURITY-RULES R3.2). Internal errors pass the same I-14 validation as
every other sink, so only fixed messages are written.

The report's contract - including that its strings are raw data a consumer must escape for its own
sink, and that a lone surrogate makes the document valid JSON but not strict I-JSON - is
``INTERFACES.md`` I-9.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from typing import Any, Final, TypeAlias

from conventiondrift import __version__
from conventiondrift.checkers import REGISTRY
from conventiondrift.fallback import safe_error
from conventiondrift.model import (
    Alternative,
    CausingFile,
    CompactSiteResults,
    Conflict,
    Counts,
    InternalError,
    Result,
    RuleResult,
    SideResult,
    SiteResult,
    SkippedFile,
    Suggestion,
    TrustedSiteResults,
    Window,
)
from conventiondrift.render.display import display_rule

_native_report: Any = None
try:  # optional CPython C-API site-row writer; pure-Python writer below is the fallback
    from conventiondrift import _native_report as _native_report_extension
except ImportError:  # pragma: no cover - exercised where the extension is not built
    pass
else:
    _native_report = _native_report_extension

NATIVE_REPORT_AVAILABLE = _native_report is not None
_MIN_I64 = -(1 << 63)
_MAX_I64 = (1 << 63) - 1

__all__ = [
    "EXPERIMENTAL_CHECKERS",
    "NATIVE_REPORT_AVAILABLE",
    "REPORT_SCHEMA",
    "dump_json",
    "ordered_rule_results",
    "percent",
    "render_json",
    "report_object",
    "write_report_json",
]

REPORT_SCHEMA: Final = "conventiondrift-report/1"
"""I-9 ``schema``."""

EXPERIMENTAL_CHECKERS: Final = frozenset(c.id for c in REGISTRY if c.experimental)
"""Built-in checkers marked ``experimental`` (I-10); drives the I-9 ``experimental`` flag."""

JsonValue: TypeAlias = (
    bool | int | float | str | Sequence["JsonValue"] | Mapping[str, "JsonValue"] | None
)


def dump_json(obj: Mapping[str, JsonValue]) -> str:
    """The I-9 JSON style: sorted keys, 2-space indent, ASCII only, LF, one final newline.

    ``allow_nan=False`` keeps the output strict JSON; no value here can be NaN or infinite.
    """
    return json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=True, allow_nan=False) + "\n"


class _SiteRows:
    """A side's sites, streamed straight from ``SiteResult`` (never a list of dicts)."""

    __slots__ = ("cache_key", "sites")

    def __init__(self, sites: Sequence[SiteResult], cache_key: int | None = None) -> None:
        self.sites = sites
        self.cache_key = cache_key


_SIDE_CHUNK_CACHE: dict[int, tuple[bytes, ...]] = {}


class _StreamRows:
    """A lazily produced list the writer streams; ``json.dumps`` never sees it."""

    __slots__ = ("_factory",)

    def __init__(self, factory: Callable[[], Iterable[JsonValue]]) -> None:
        self._factory = factory

    def __iter__(self) -> Iterator[JsonValue]:
        return iter(self._factory())


# The two caches below live for the process: the writer is single-run and single-threaded,
# and the small caps bound their entry count, not their bytes. Do not reuse a thread.
_STRING_CACHE: dict[str, bytes] = {}
_INT_CACHE: dict[int, bytes] = {}
_INT_TABLE: tuple[bytes, ...] = tuple(str(value).encode("ascii") for value in range(8192))
_CACHE_LIMIT: Final = 100_000


def _string_bytes(value: str) -> bytes:
    """The JSON string bytes for ``value``; ASCII only, cached because paths repeat."""
    cached = _STRING_CACHE.get(value)
    if cached is not None:
        return cached
    encoded = json.dumps(value, ensure_ascii=True).encode("ascii")
    if len(_STRING_CACHE) < _CACHE_LIMIT:
        _STRING_CACHE[value] = encoded
    return encoded


def _int_bytes(value: int) -> bytes:
    """``str(value).encode("ascii")`` cached: site line/column numbers repeat constantly."""
    if 0 <= value < len(_INT_TABLE):
        return _INT_TABLE[value]
    cached = _INT_CACHE.get(value)
    if cached is None:
        cached = str(value).encode("ascii")
        if len(_INT_CACHE) < _CACHE_LIMIT:
            _INT_CACHE[value] = cached
    return cached


def _scalar_bytes(value: object) -> bytes:
    """``json.dumps`` bytes for one scalar, with exact fast paths for the hot site types.

    A site row is emitted millions of times, and ``json.dumps`` costs about 0.9 us a call.
    ``None``, ``bool`` and ``int`` return the bytes ``json.dumps`` would return without
    calling it: ``bool`` is checked before ``int`` because it is an ``int`` subclass, so
    ``True`` is ``true``, never ``1``. Strings and floats (including NaN) go through the
    encoder, which carries ``ensure_ascii`` and ``allow_nan=False`` (CON-87 review B1).
    """
    if value is None:
        return b"null"
    if value is True:
        return b"true"
    if value is False:
        return b"false"
    if type(value) is int:
        return _int_bytes(value)
    return json.dumps(value, ensure_ascii=True, allow_nan=False).encode("ascii")


def _site_scalar_bytes(value: object) -> bytes:
    """One site scalar exactly as ``json.dumps`` writes it (CON-87 review B1).

    A string keeps the path cache; every other value goes through ``_scalar_bytes``. So a
    ``bool`` is ``true``/``false`` (not ``True``/``False``), ``None`` is ``null``, a string
    is quoted, and NaN raises where the eager path raises.
    """
    return _string_bytes(value) if isinstance(value, str) else _scalar_bytes(value)


def _site_template(item_level: int) -> bytes:
    # Keep these keys in step with _site and model.Site/SiteResult. The streaming writer
    # emits directly from SiteResult, so a field added to _site alone would change the
    # eager bytes; the byte-identity test fails loudly if either side drifts.
    key_indent = b" " * (2 * (item_level + 1))
    close_indent = b" " * (2 * item_level)
    return (
        b"{\n"
        + key_indent
        + b'"col": %s,\n'
        + key_indent
        + b'"file": %s,\n'
        + key_indent
        + b'"follows": %s,\n'
        + key_indent
        + b'"line": %s,\n'
        + key_indent
        + b'"option": %s,\n'
        + key_indent
        + b'"recent": %s\n'
        + close_indent
        + b"}"
    )


_SITE_TEMPLATES: dict[int, bytes] = {}
_SITE_TAIL_CACHES: dict[int, dict[tuple[int, int, str | None, bool, bool], bytes]] = {}
_SITE_TAIL_LIMIT: Final = 100_000


def _cached_site_template(
    item_level: int, col: int, line: int, option: str | None, follows: bool, recent: bool
) -> bytes:
    cache = _SITE_TAIL_CACHES.setdefault(item_level, {})
    key = (col, line, option, follows, recent)
    template = cache.get(key)
    if template is None:
        key_indent = b" " * (2 * (item_level + 1))
        close_indent = b" " * (2 * item_level)
        template = (
            b"{\n"
            + key_indent
            + b'"col": '
            + _int_bytes(col)
            + b",\n"
            + key_indent
            + b'"file": %s,\n'
            + key_indent
            + b'"follows": '
            + (b"true" if follows else b"false")
            + b",\n"
            + key_indent
            + b'"line": '
            + _int_bytes(line)
            + b",\n"
            + key_indent
            + b'"option": '
            + (b"null" if option is None else _string_bytes(option))
            + b",\n"
            + key_indent
            + b'"recent": '
            + (b"true" if recent else b"false")
            + b"\n"
            + close_indent
            + b"}"
        )
        if len(cache) < _SITE_TAIL_LIMIT:
            cache[key] = template
    return template


def _site_bytes(item: SiteResult, item_level: int) -> bytes:
    """One I-9 site object, byte-identical to ``json.dumps(indent=2)``.

    This runs once per site, so the common field types take exact no-encoder fast paths:
    a plain ``int`` is ``str`` (never a ``bool``, which is checked by identity), a ``str``
    uses the path cache, and ``None``/``bool`` map to their literals. Everything else
    falls back to :func:`_site_scalar_bytes`, so the emitted bytes are always the JSON
    encoder's (CON-87 review B1).
    """
    template = _SITE_TEMPLATES.get(item_level)
    if template is None:
        template = _SITE_TEMPLATES[item_level] = _site_template(item_level)
    site = item.site
    col = site.col
    line = site.line
    file = site.file
    option = site.option
    follows = item.follows
    recent = item.recent
    if (
        type(col) is int
        and type(line) is int
        and isinstance(file, str)
        and (option is None or isinstance(option, str))
        and (follows is True or follows is False)
        and (recent is True or recent is False)
    ):
        return _cached_site_template(
            item_level, col, line, option, follows, recent
        ) % _string_bytes(file)
    return template % (
        _int_bytes(col) if type(col) is int else _site_scalar_bytes(col),
        _string_bytes(file) if isinstance(file, str) else _site_scalar_bytes(file),
        b"true"
        if follows is True
        else b"false"
        if follows is False
        else _site_scalar_bytes(follows),
        _int_bytes(line) if type(line) is int else _site_scalar_bytes(line),
        b"null"
        if option is None
        else _string_bytes(option)
        if isinstance(option, str)
        else _site_scalar_bytes(option),
        b"null"
        if recent is None
        else b"true"
        if recent is True
        else b"false"
        if recent is False
        else _site_scalar_bytes(recent),
    )


def _indent(level: int) -> bytes:
    return b" " * (2 * level)


def _iter_json(value: object, level: int) -> Iterator[bytes]:
    """Exactly the bytes ``json.dumps(..., sort_keys=True, indent=2, ensure_ascii=True)``.

    Containers are walked here; scalars go through the C encoder. A side's ``sites`` is
    the only large list, and it has a tight per-item path, so the document never exists as
    one string or one bytes object.
    """
    if isinstance(value, _SiteRows):
        yield from _iter_sites(value, level)
        return
    if isinstance(value, _StreamRows):
        yield from _iter_sequence(value, level)
        return
    if isinstance(value, Mapping):
        yield from _iter_mapping(value, level)
        return
    if isinstance(value, (list, tuple)):
        yield from _iter_sequence(value, level)
        return
    yield _scalar_bytes(value)


def _iter_mapping(value: Mapping[str, object], level: int) -> Iterator[bytes]:
    if not value:
        yield b"{}"
        return
    inner = _indent(level + 1)
    yield b"{"
    first = True
    for key in sorted(value):
        if first:
            first = False
        else:
            yield b","
        yield b"\n"
        yield inner
        yield _string_bytes(key)
        yield b": "
        yield from _iter_json(value[key], level + 1)
    yield b"\n"
    yield _indent(level)
    yield b"}"


def _iter_sequence(value: Iterable[object], level: int) -> Iterator[bytes]:
    items = iter(value)
    try:
        first_item = next(items)
    except StopIteration:
        yield b"[]"
        return
    inner = _indent(level + 1)
    yield b"["
    yield b"\n"
    yield inner
    yield from _iter_json(first_item, level + 1)
    for item in items:
        yield b",\n"
        yield inner
        yield from _iter_json(item, level + 1)
    yield b"\n"
    yield _indent(level)
    yield b"]"


def _trusted_rows_are_fast(sites: Sequence[SiteResult]) -> bool:
    """True when every trusted row has the exact scalar types the fast writers expect."""
    for item in sites:
        site = item.site
        if not (
            type(site.col) is int
            and _MIN_I64 <= site.col <= _MAX_I64
            and type(site.line) is int
            and _MIN_I64 <= site.line <= _MAX_I64
            and isinstance(site.file, str)
            and (site.option is None or isinstance(site.option, str))
            and type(item.follows) is bool
            and type(item.recent) is bool
        ):
            return False
    return True


def _native_site_chunks(
    sites: object,
    template6: bytes,
    inner: bytes,
    separating: bytes,
    closing: bytes,
) -> Iterator[bytes] | None:
    """Native chunk iterator for validated compact/trusted rows, or None for fallback."""
    native = _native_report
    if native is None:
        return None
    if isinstance(sites, CompactSiteResults) and sites.fast_json:
        follow_map = sites.follow_map
        recent_by_file = sites.recent_by_file
        if type(sites.sites) is tuple and type(follow_map) is dict and type(recent_by_file) is dict:
            chunks: Iterator[bytes] = native.iter_sites(
                0,
                sites.sites,
                follow_map,
                recent_by_file,
                template6,
                inner,
                separating,
                closing,
                _string_bytes,
            )
            return chunks
        return None
    if type(sites) is TrustedSiteResults and _trusted_rows_are_fast(sites):
        chunks = native.iter_sites(
            1,
            sites,
            {},
            {},
            template6,
            inner,
            separating,
            closing,
            _string_bytes,
        )
        return chunks
    return None


def _iter_sites(rows: _SiteRows, level: int) -> Iterator[bytes]:
    sites = rows.sites
    if not sites:
        yield b"[]"
        return
    cached = _SIDE_CHUNK_CACHE.get(rows.cache_key) if rows.cache_key is not None else None
    if cached is not None:
        yield from cached
        return
    item_level = level + 1
    inner = _indent(item_level)
    separating = b",\n" + inner
    closing = b"\n" + _indent(level) + b"]"
    output: list[bytes] | None = [] if rows.cache_key is not None else None
    template6 = _SITE_TEMPLATES.get(item_level)
    if template6 is None:
        template6 = _SITE_TEMPLATES[item_level] = _site_template(item_level)
    native_chunks = _native_site_chunks(sites, template6, inner, separating, closing)
    if native_chunks is not None:
        for chunk in native_chunks:
            if output is not None:
                output.append(chunk)
            yield chunk
        if output is not None and rows.cache_key is not None:
            _SIDE_CHUNK_CACHE[rows.cache_key] = tuple(output)
        return
    type_ = type
    int_type = int
    str_type = str
    bool_type = bool
    b_true = b"true"
    b_false = b"false"
    total = len(sites)
    chunk_size = 4096
    if isinstance(sites, CompactSiteResults) and sites.fast_json:
        raw_sites = sites.sites
        follow_map = sites.follow_map
        recent_by_file = sites.recent_by_file
        int_table = _INT_TABLE
        int_table_len = len(int_table)
        string_bytes = _string_bytes
        string_get = _STRING_CACHE.get
        for start in range(0, total, chunk_size):
            end = min(start + chunk_size, total)
            if recent_by_file:
                recent_get = recent_by_file.get
                empty: frozenset[int] = frozenset()
                pieces = [
                    template6
                    % (
                        int_table[site.col]
                        if 0 <= site.col < int_table_len
                        else str(site.col).encode("ascii"),
                        string_get(site.file) or string_bytes(site.file),
                        b_true if follow_map[site.option] else b_false,
                        int_table[site.line]
                        if 0 <= site.line < int_table_len
                        else str(site.line).encode("ascii"),
                        string_get(site.option) or string_bytes(site.option),
                        b_true if site.line in recent_get(site.file, empty) else b_false,
                    )
                    for site in raw_sites[start:end]
                ]
            else:
                pieces = [
                    template6
                    % (
                        int_table[site.col]
                        if 0 <= site.col < int_table_len
                        else str(site.col).encode("ascii"),
                        string_get(site.file) or string_bytes(site.file),
                        b_true if follow_map[site.option] else b_false,
                        int_table[site.line]
                        if 0 <= site.line < int_table_len
                        else str(site.line).encode("ascii"),
                        string_get(site.option) or string_bytes(site.option),
                        b_false,
                    )
                    for site in raw_sites[start:end]
                ]
            prefix = b"[\n" if start == 0 else b",\n"
            chunk = prefix + inner + separating.join(pieces) + (closing if end >= total else b"")
            if output is not None:
                output.append(chunk)
            yield chunk
        if output is not None and rows.cache_key is not None:
            _SIDE_CHUNK_CACHE[rows.cache_key] = tuple(output)
        return
    if type_(sites) is TrustedSiteResults and _trusted_rows_are_fast(sites):
        # Rows from the tuple marker have validated int/str/bool fields: format 4096
        # rows per list comprehension and join in C, avoiding per-row checks/caches.
        int_table = _INT_TABLE
        int_table_len = len(int_table)
        string_bytes = _string_bytes
        string_get = _STRING_CACHE.get
        for start in range(0, total, chunk_size):
            end = min(start + chunk_size, total)
            pieces = [
                template6
                % (
                    int_table[item.site.col]
                    if 0 <= item.site.col < int_table_len
                    else str(item.site.col).encode("ascii"),
                    string_get(item.site.file) or string_bytes(item.site.file),
                    b_true if item.follows else b_false,
                    int_table[item.site.line]
                    if 0 <= item.site.line < int_table_len
                    else str(item.site.line).encode("ascii"),
                    b"null"
                    if item.site.option is None
                    else string_get(item.site.option) or string_bytes(item.site.option),
                    b_true if item.recent else b_false,
                )
                for item in sites[start:end]
            ]
            prefix = b"[\n" if start == 0 else b",\n"
            chunk = prefix + inner + separating.join(pieces) + (closing if end >= total else b"")
            if output is not None:
                output.append(chunk)
            yield chunk
        if output is not None and rows.cache_key is not None:
            _SIDE_CHUNK_CACHE[rows.cache_key] = tuple(output)
        return
    buffer = bytearray(b"[\n" + inner)
    extend = buffer.extend
    str_get = _STRING_CACHE.get
    string_bytes = _string_bytes
    current_file: object = None
    current_file_bytes = b""
    current_option: object = None
    current_option_bytes = b""
    first = True
    for start in range(0, total, chunk_size):
        for item in sites[start : start + chunk_size]:
            site = item.site
            col = site.col
            line = site.line
            file = site.file
            option = site.option
            follows = item.follows
            recent = item.recent
            if (
                type_(col) is int_type
                and type_(line) is int_type
                and type_(file) is str_type
                and (option is None or type_(option) is str_type)
                and type_(follows) is bool_type
                and type_(recent) is bool_type
            ):
                col_bytes = str(col).encode("ascii")
                line_bytes = str(line).encode("ascii")
                if file is current_file:
                    file_bytes = current_file_bytes
                else:
                    cached_file_bytes = str_get(file)
                    file_bytes = (
                        cached_file_bytes if cached_file_bytes is not None else string_bytes(file)
                    )
                    current_file = file
                    current_file_bytes = file_bytes
                if option is current_option:
                    option_bytes = current_option_bytes
                else:
                    option_bytes = (
                        b"null" if option is None else str_get(option) or string_bytes(option)
                    )
                    current_option = option
                    current_option_bytes = option_bytes
                piece = template6 % (
                    col_bytes,
                    file_bytes,
                    b_true if follows else b_false,
                    line_bytes,
                    option_bytes,
                    b_true if recent else b_false,
                )
            else:
                piece = _site_bytes(item, item_level)
            if first:
                first = False
            else:
                extend(separating)
            extend(piece)
        if start + chunk_size >= total:
            extend(closing)
        chunk = bytes(buffer)
        if output is not None:
            output.append(chunk)
        yield chunk
        buffer.clear()
    if output is not None and rows.cache_key is not None:
        _SIDE_CHUNK_CACHE[rows.cache_key] = tuple(output)


def write_report_json(result: Result, write: Callable[[bytes], None]) -> None:
    """Stream the I-9 report to ``write`` in bounded chunks, byte-identical to ``render_json``.

    The document is never materialised as one ``str`` or one ``bytes``: containers are
    walked, native compact/trusted site chunks are about 4 MiB, and >=1 MiB chunks pass
    straight through without a join/copy; small structural pieces are joined once.
    """
    threshold = 1 << 20
    pending: list[bytes] = []
    pending_size = 0

    def flush() -> None:
        nonlocal pending_size
        if pending:
            write(b"".join(pending))
            pending.clear()
            pending_size = 0

    _SIDE_CHUNK_CACHE.clear()
    try:
        for chunk in _iter_json(_report_document(result), 0):
            if not chunk:
                continue
            if len(chunk) >= threshold:
                flush()
                write(chunk)
                continue
            pending.append(chunk)
            pending_size += len(chunk)
            if pending_size >= threshold:
                flush()
        pending.append(b"\n")
        flush()
    finally:
        _SIDE_CHUNK_CACHE.clear()


def ordered_rule_results(result: Result) -> tuple[RuleResult, ...]:
    """The results in the report's defined order: ``(file, line, rule_id)``, ascending.

    The order is defined here, not inherited from ``Result``: the model guarantees only
    ``(file, line)``, so two rules on one line would otherwise fall back to C10's internal
    tie-break. ``rule_id`` is unique, so the key is total, and both the JSON report and the
    SARIF log use it, so their rules and results always agree (CR1 S1 on #90). The file and
    line are the head rule's, or the base rule's for a rule the PR removed.
    """
    return tuple(sorted(result.rule_results, key=_report_order_key))


def _report_order_key(item: RuleResult) -> tuple[str, int, str]:
    rule = display_rule(item)
    return (rule.file, rule.line, item.rule_id)


def percent(following: int, relevant: int) -> float | None:
    """``following / relevant`` as a percentage, rounded half-even to 1 decimal (I-9).

    Exact integer arithmetic, so a tie is a real tie and never a binary-float artefact.
    ``None`` when ``relevant`` is 0, because there is no share to show.
    """
    if relevant <= 0:
        return None
    tenths, rest = divmod(following * 1000, relevant)
    twice = rest * 2
    if twice > relevant or (twice == relevant and tenths % 2 == 1):
        tenths += 1
    return tenths / 10


def _counts(counts: Counts) -> dict[str, JsonValue]:
    return {
        "following": counts.following,
        "contradicting": counts.contradicting,
        "relevant": counts.relevant,
        "percent": percent(counts.following, counts.relevant),
    }


def _site(item: SiteResult) -> dict[str, JsonValue]:
    site = item.site
    return {
        "file": site.file,
        "line": site.line,
        "col": site.col,
        "option": site.option,
        "follows": item.follows,
        "recent": item.recent,
    }


def _side(side: SideResult | None) -> dict[str, JsonValue] | None:
    if side is None:
        return None
    return {
        "verdict": str(side.verdict.value),
        "sites": [_site(item) for item in side.sites],
        "overall": _counts(side.overall),
        "recent": _counts(side.recent) if side.recent is not None else None,
        "recent_unavailable_reason": side.recent_unavailable_reason,
    }


def _side_stream(
    side: SideResult | None, duplicate_ids: frozenset[int] = frozenset()
) -> dict[str, JsonValue] | None:
    """``_side`` without materialising the site dicts: the writer streams ``_SiteRows``."""
    if side is None:
        return None
    key = id(side.sites)
    return {
        "verdict": str(side.verdict.value),
        "sites": _SiteRows(side.sites, key if key in duplicate_ids else None),  # type: ignore[dict-item]
        "overall": _counts(side.overall),
        "recent": _counts(side.recent) if side.recent is not None else None,
        "recent_unavailable_reason": side.recent_unavailable_reason,
    }


def _causing(item: CausingFile) -> dict[str, JsonValue]:
    return {
        "file": item.file,
        "following_delta": item.following_delta,
        "contradicting_delta": item.contradicting_delta,
    }


def _alternative(item: Alternative) -> dict[str, JsonValue]:
    return {"option": item.option, "sites": item.sites}


def _suggestion(suggestion: Suggestion) -> dict[str, JsonValue]:
    """I-9 ``suggestion``. ``new_text`` stays ``null`` when C10 gave none (D-PM-38)."""
    return {
        "kind": suggestion.kind,
        "named_option": suggestion.named_option,
        "alternatives": [_alternative(item) for item in suggestion.alternatives],
        "new_text": suggestion.new_text,
    }


def _rule(
    item: RuleResult, *, side_of: Callable[[SideResult | None], dict[str, JsonValue] | None] = _side
) -> dict[str, JsonValue]:
    rule = display_rule(item)
    return {
        "id": item.rule_id,
        "file": rule.file,
        "line": rule.line,
        "also_at": list(rule.also_at),
        "text": rule.text,
        "checker": rule.checker,
        "experimental": rule.checker in EXPERIMENTAL_CHECKERS,
        "ignored": rule.ignored,
        "disabled": rule.disabled,
        "conflict_with": list(item.conflict_with),
        "conflict_with_total": item.conflict_with_total,
        "conflict_incomplete": item.conflict_incomplete,
        "base": side_of(item.base),
        "head": side_of(item.head),
        "case": item.case,
        "causing_files": [_causing(entry) for entry in item.causing_files],
        "suggestion": _suggestion(item.suggestion),
    }


def _window(window: Window) -> dict[str, JsonValue]:
    return {
        "end": window.end.isoformat() if window.end is not None else None,
        "days": window.days,
        "available": window.available,
        "unavailable_reason": window.unavailable_reason,
    }


def _skipped(item: SkippedFile) -> dict[str, JsonValue]:
    return {"path": item.path, "reason": item.reason}


def _conflict(item: Conflict) -> dict[str, JsonValue]:
    return {"rules": list(item.rules), "checker": item.checker}


def _internal_error(error: InternalError) -> dict[str, JsonValue]:
    """Only the I-14 validated component and fixed message are written (CR1 S1 on #84)."""
    component, message = safe_error(error)
    return {"component": component, "message": message}


def report_object(result: Result) -> dict[str, JsonValue]:
    """The I-9 object for ``result``, before serialization.

    Sort orders (I-9): ``rules`` by (file, line, rule_id) - the defined order, see
    :func:`ordered_rule_results` - ``sites`` by (file, line, col, option) and
    ``skipped_files`` by (path, reason). ``sites`` arrive sorted (I-13 invariants);
    instruction files, rules and skipped files are sorted here so neither file-system order
    nor C10's internal tie-break can leak into the bytes. ``analyzer_python`` is never
    written (DESIGN §10 B3).
    """
    counts = result.counts
    return {
        "schema": REPORT_SCHEMA,
        "tool_version": __version__,
        "mode": result.mode,
        "base": result.base_sha,
        "head": result.head_sha,
        "window": _window(result.window),
        "policy": {"source": result.policy.source, "notes": list(result.policy.notes)},
        "instruction_files": sorted(item.path for item in result.instruction_files),
        "skipped_files": [
            _skipped(item)
            for item in sorted(result.skipped_files, key=lambda s: (s.path, s.reason))
        ],
        "rules": [_rule(item) for item in ordered_rule_results(result)],
        "conflicts": [_conflict(item) for item in result.conflicts],
        "internal_errors": [_internal_error(error) for error in result.internal_errors],
        "counts": {
            "stale": counts.stale,
            "new_stale": counts.new_stale,
            "rules_changed": counts.rules_changed,
            "rules_unchanged": counts.rules_unchanged,
            "conflicts_unlisted": counts.conflicts_unlisted,
            "conflicts_incomplete": counts.conflicts_incomplete,
        },
    }


def _report_document(result: Result) -> dict[str, JsonValue]:
    """``report_object`` with the rules and every side's sites left lazy for the writer."""
    counts = result.counts
    ordered = ordered_rule_results(result)
    side_counts: dict[int, int] = {}
    for item in ordered:
        for side in (item.base, item.head):
            if side is not None:
                side_counts[id(side.sites)] = side_counts.get(id(side.sites), 0) + 1
    duplicate_ids = frozenset(key for key, count in side_counts.items() if count > 1)

    def side_of(side: SideResult | None) -> dict[str, JsonValue] | None:
        return _side_stream(side, duplicate_ids)

    return {
        "schema": REPORT_SCHEMA,
        "tool_version": __version__,
        "mode": result.mode,
        "base": result.base_sha,
        "head": result.head_sha,
        "window": _window(result.window),
        "policy": {"source": result.policy.source, "notes": list(result.policy.notes)},
        "instruction_files": sorted(item.path for item in result.instruction_files),
        "skipped_files": [
            _skipped(item)
            for item in sorted(result.skipped_files, key=lambda s: (s.path, s.reason))
        ],
        "rules": _StreamRows(  # type: ignore[dict-item]
            lambda: (_rule(item, side_of=side_of) for item in ordered)
        ),
        "conflicts": [_conflict(item) for item in result.conflicts],
        "internal_errors": [_internal_error(error) for error in result.internal_errors],
        "counts": {
            "stale": counts.stale,
            "new_stale": counts.new_stale,
            "rules_changed": counts.rules_changed,
            "rules_unchanged": counts.rules_unchanged,
            "conflicts_unlisted": counts.conflicts_unlisted,
            "conflicts_incomplete": counts.conflicts_incomplete,
        },
    }


def render_json(result: Result) -> str:
    """The I-9 report text for ``--format json`` and ``report-path``."""
    return dump_json(report_object(result))
