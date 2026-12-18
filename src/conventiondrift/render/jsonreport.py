"""C11 JSON report: INTERFACES I-9, ``--format json`` and ``report-path`` (T-026).

The report is one JSON object in compact form with sorted object keys, LF line endings and one
final newline. Schema v3 stores each side's sites columnar: four per-site arrays
(``cols``, ``flags``, ``lines``, ``option_ids``), an ``option_names`` table and grouped
``paths`` runs. It contains the same semantic site fields and values as v1/v2 (flags preserves
the two booleans bit-for-bit) while keeping millions of sites practical to write. It has no
wall-clock timestamp and no absolute path, so the same input gives the same bytes (AC-N4.1).
``Result`` maps to I-9 one-to-one (I-13): field names follow I-9, ``percent`` is computed here
for display only, and instruction files are listed as paths.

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
from typing import Any, Final, TypeAlias, cast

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
    "dump_report_json",
    "ordered_rule_results",
    "percent",
    "render_json",
    "report_object",
    "write_report_json",
]

REPORT_SCHEMA: Final = "conventiondrift-report/3"
"""I-9 ``schema``."""

EXPERIMENTAL_CHECKERS: Final = frozenset(c.id for c in REGISTRY if c.experimental)
"""Built-in checkers marked ``experimental`` (I-10); drives the I-9 ``experimental`` flag."""

JsonValue: TypeAlias = (
    bool | int | float | str | Sequence["JsonValue"] | Mapping[str, "JsonValue"] | None
)


def dump_json(obj: Mapping[str, JsonValue]) -> str:
    """Pretty JSON for SARIF: sorted keys, 2-space indent, ASCII only, LF, one final newline.

    ``allow_nan=False`` keeps the output strict JSON; no value here can be NaN or infinite.
    """
    return json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=True, allow_nan=False) + "\n"


def dump_report_json(obj: Mapping[str, JsonValue]) -> str:
    """The I-9 v3 report style: sorted keys, compact separators, ASCII only, one final newline.

    ``allow_nan=False`` keeps the output strict JSON; no value here can be NaN or infinite.
    """
    return (
        json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
        + "\n"
    )


class _SiteRows:
    """A side's v3 sites object, streamed straight from ``SiteResult``."""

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


def _iter_json(value: object, level: int) -> Iterator[bytes]:
    """Exactly the bytes ``json.dumps(..., sort_keys=True, separators=(",", ":"))``.

    Containers are walked here; scalars go through the C encoder. A side's ``sites`` is
    the only large object, and it has a tight streaming path, so the document never exists
    as one string or one bytes object. ``level`` is kept for the internal writer contract.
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
    yield b"{"
    first = True
    for key in sorted(value):
        if first:
            first = False
        else:
            yield b","
        yield _string_bytes(key)
        yield b":"
        yield from _iter_json(value[key], level + 1)
    yield b"}"


def _iter_sequence(value: Iterable[object], level: int) -> Iterator[bytes]:
    items = iter(value)
    try:
        first_item = next(items)
    except StopIteration:
        yield b"[]"
        return
    yield b"["
    yield from _iter_json(first_item, level + 1)
    for item in items:
        yield b","
        yield from _iter_json(item, level + 1)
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


_EMPTY_SITES_OBJECT: Final = (
    b'{"cols":[],"flags":[],"lines":[],"option_ids":[],"option_names":[],"paths":[]}'
)
_FLAG_BYTES: Final = (b"0", b"1", b"2", b"3")


def _sites_object(sites: Sequence[SiteResult] | object) -> dict[str, JsonValue]:
    """The I-9 v3 ``sites`` object for one side, built eagerly for ``report_object``.

    The column arrays keep the sorted site order. ``paths`` lists each contiguous file run
    as ``[file, count]``; ``option_names`` is the distinct option table in first-use order.
    ``flags`` packs follows (bit 0, value 1) and recent (bit 1, value 2). Every raw string
    value appears once in its table and is encoded by the normal JSON string encoder.
    """
    cols: list[JsonValue] = []
    flags: list[JsonValue] = []
    lines: list[JsonValue] = []
    option_ids: list[JsonValue] = []
    option_names: list[JsonValue] = []
    paths: list[JsonValue] = []
    option_lookup: dict[object, int] = {}
    have_file = False
    previous_file: object = None
    run_count = 0
    iterable = cast("Iterable[SiteResult]", sites)
    for item in iterable:
        site = item.site
        follows = item.follows
        recent = item.recent
        if type(follows) is not bool or type(recent) is not bool:
            raise TypeError("site follows/recent must be bool")
        file = site.file
        if not have_file or file != previous_file:
            if have_file:
                paths.append(cast("JsonValue", [previous_file, run_count]))
            previous_file = file
            run_count = 1
            have_file = True
        else:
            run_count += 1
        cols.append(site.col)
        lines.append(site.line)
        option = site.option
        try:
            option_id = option_lookup[option]
        except KeyError:
            option_id = len(option_names)
            option_lookup[option] = option_id
            option_names.append(cast("JsonValue", option))
        option_ids.append(option_id)
        flags.append((1 if follows else 0) | (2 if recent else 0))
    if have_file:
        paths.append(cast("JsonValue", [previous_file, run_count]))
    return {
        "cols": cols,
        "flags": flags,
        "lines": lines,
        "option_ids": option_ids,
        "option_names": option_names,
        "paths": paths,
    }


def _render_sites_compact_py(sites: CompactSiteResults) -> bytes:
    """Pure-Python v3 ``sites`` bytes for validated ``CompactSiteResults``."""
    raw_sites = sites.sites
    follow_map = sites.follow_map
    recent_by_file = sites.recent_by_file
    cols = bytearray()
    flags = bytearray()
    lines = bytearray()
    option_ids = bytearray()
    option_names = bytearray()
    paths = bytearray()
    option_meta: dict[object, tuple[int, int]] = {}
    int_table = _INT_TABLE
    int_limit = len(int_table)
    string_cache_get = _STRING_CACHE.get
    string_bytes = _string_bytes
    flag_bytes = _FLAG_BYTES
    have_file = False
    previous_file: object = None
    previous_file_bytes = b""
    run_count = 0
    path_pairs = 0
    opt_count = 0
    recent_set: frozenset[int] | None = None
    first = True
    for site in raw_sites:
        col = site.col
        line = site.line
        file = site.file
        option = cast("object", site.option)
        if first:
            first = False
        else:
            cols.append(44)
            flags.append(44)
            lines.append(44)
            option_ids.append(44)
        if 0 <= col < int_limit:
            cols.extend(int_table[col])
        else:
            cols.extend(_int_bytes(col))
        if 0 <= line < int_limit:
            lines.extend(int_table[line])
        else:
            lines.extend(_int_bytes(line))
        if not have_file:
            have_file = True
            previous_file = file
            run_count = 1
            cached_file = string_cache_get(file)
            previous_file_bytes = cached_file if cached_file is not None else string_bytes(file)
            recent_set = recent_by_file.get(file) if recent_by_file else None
        elif file != previous_file:
            if path_pairs:
                paths.append(44)
            paths.append(91)
            paths.extend(previous_file_bytes)
            paths.append(44)
            paths.extend(_int_bytes(run_count))
            paths.append(93)
            path_pairs += 1
            previous_file = file
            run_count = 1
            cached_file = string_cache_get(file)
            previous_file_bytes = cached_file if cached_file is not None else string_bytes(file)
            recent_set = recent_by_file.get(file) if recent_by_file else None
        else:
            run_count += 1
        meta = option_meta.get(option)
        if meta is None:
            option_id = opt_count
            opt_count += 1
            follows_flag = 1 if follow_map[cast("str", option)] else 0
            meta = (option_id, follows_flag)
            option_meta[option] = meta
            if option_id:
                option_names.append(44)
            if option is None:
                option_names.extend(b"null")
            else:
                option_text = cast("str", option)
                cached_option = string_cache_get(option_text)
                option_names.extend(
                    cached_option if cached_option is not None else string_bytes(option_text)
                )
        option_id, follows_flag = meta
        if option_id < int_limit:
            option_ids.extend(int_table[option_id])
        else:
            option_ids.extend(_int_bytes(option_id))
        recent_flag = 2 if (recent_set is not None and line in recent_set) else 0
        flags.extend(flag_bytes[follows_flag | recent_flag])
    if have_file:
        if path_pairs:
            paths.append(44)
        paths.append(91)
        paths.extend(previous_file_bytes)
        paths.append(44)
        paths.extend(_int_bytes(run_count))
        paths.append(93)
    return (
        b'{"cols":['
        + bytes(cols)
        + b'],"flags":['
        + bytes(flags)
        + b'],"lines":['
        + bytes(lines)
        + b'],"option_ids":['
        + bytes(option_ids)
        + b'],"option_names":['
        + bytes(option_names)
        + b'],"paths":['
        + bytes(paths)
        + b"]}"
    )


def _render_sites_trusted_py(sites: Sequence[SiteResult]) -> bytes:
    """Pure-Python v3 ``sites`` bytes for validated ``TrustedSiteResults`` rows."""
    cols = bytearray()
    flags = bytearray()
    lines = bytearray()
    option_ids = bytearray()
    option_names = bytearray()
    paths = bytearray()
    option_lookup: dict[object, int] = {}
    int_table = _INT_TABLE
    int_limit = len(int_table)
    string_cache_get = _STRING_CACHE.get
    string_bytes = _string_bytes
    flag_bytes = _FLAG_BYTES
    have_file = False
    previous_file: object = None
    previous_file_bytes = b""
    run_count = 0
    path_pairs = 0
    opt_count = 0
    first = True
    for item in sites:
        site = item.site
        col = site.col
        line = site.line
        file = site.file
        option = cast("object", site.option)
        if first:
            first = False
        else:
            cols.append(44)
            flags.append(44)
            lines.append(44)
            option_ids.append(44)
        if 0 <= col < int_limit:
            cols.extend(int_table[col])
        else:
            cols.extend(_int_bytes(col))
        if 0 <= line < int_limit:
            lines.extend(int_table[line])
        else:
            lines.extend(_int_bytes(line))
        if not have_file:
            have_file = True
            previous_file = file
            run_count = 1
            cached_file = string_cache_get(file)
            previous_file_bytes = cached_file if cached_file is not None else string_bytes(file)
        elif file != previous_file:
            if path_pairs:
                paths.append(44)
            paths.append(91)
            paths.extend(previous_file_bytes)
            paths.append(44)
            paths.extend(_int_bytes(run_count))
            paths.append(93)
            path_pairs += 1
            previous_file = file
            run_count = 1
            cached_file = string_cache_get(file)
            previous_file_bytes = cached_file if cached_file is not None else string_bytes(file)
        else:
            run_count += 1
        option_id = option_lookup.get(option)
        if option_id is None:
            option_id = opt_count
            opt_count += 1
            option_lookup[option] = option_id
            if option_id:
                option_names.append(44)
            if option is None:
                option_names.extend(b"null")
            else:
                option_text = cast("str", option)
                cached_option = string_cache_get(option_text)
                option_names.extend(
                    cached_option if cached_option is not None else string_bytes(option_text)
                )
        if option_id < int_limit:
            option_ids.extend(int_table[option_id])
        else:
            option_ids.extend(_int_bytes(option_id))
        flags.extend(flag_bytes[(1 if item.follows else 0) | (2 if item.recent else 0)])
    if have_file:
        if path_pairs:
            paths.append(44)
        paths.append(91)
        paths.extend(previous_file_bytes)
        paths.append(44)
        paths.extend(_int_bytes(run_count))
        paths.append(93)
    return (
        b'{"cols":['
        + bytes(cols)
        + b'],"flags":['
        + bytes(flags)
        + b'],"lines":['
        + bytes(lines)
        + b'],"option_ids":['
        + bytes(option_ids)
        + b'],"option_names":['
        + bytes(option_names)
        + b'],"paths":['
        + bytes(paths)
        + b"]}"
    )


def _native_site_chunks(sites: object) -> Iterator[bytes] | None:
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
                _string_bytes,
            )
            return chunks
        return None
    if type(sites) is TrustedSiteResults and _trusted_rows_are_fast(sites):
        chunks = native.iter_sites(1, sites, {}, {}, _string_bytes)
        return chunks
    return None


def _iter_sites(rows: _SiteRows, level: int) -> Iterator[bytes]:
    sites = rows.sites
    if not sites:
        yield _EMPTY_SITES_OBJECT
        return
    cached = _SIDE_CHUNK_CACHE.get(rows.cache_key) if rows.cache_key is not None else None
    if cached is not None:
        yield from cached
        return
    output: list[bytes] | None = [] if rows.cache_key is not None else None
    native_chunks = _native_site_chunks(sites)
    if native_chunks is not None:
        for chunk in native_chunks:
            if output is not None:
                output.append(chunk)
            yield chunk
        if output is not None and rows.cache_key is not None:
            _SIDE_CHUNK_CACHE[rows.cache_key] = tuple(output)
        return
    if (
        isinstance(sites, CompactSiteResults)
        and sites.fast_json
        and type(sites.sites) is tuple
        and type(sites.follow_map) is dict
        and type(sites.recent_by_file) is dict
    ):
        chunk = _render_sites_compact_py(sites)
        if output is not None:
            output.append(chunk)
        yield chunk
        if output is not None and rows.cache_key is not None:
            _SIDE_CHUNK_CACHE[rows.cache_key] = tuple(output)
        return
    if type(sites) is TrustedSiteResults and _trusted_rows_are_fast(sites):
        chunk = _render_sites_trusted_py(sites)
        if output is not None:
            output.append(chunk)
        yield chunk
        if output is not None and rows.cache_key is not None:
            _SIDE_CHUNK_CACHE[rows.cache_key] = tuple(output)
        return
    for chunk in _iter_json(_sites_object(sites), level):
        if output is not None:
            output.append(chunk)
        yield chunk
    if output is not None and rows.cache_key is not None:
        _SIDE_CHUNK_CACHE[rows.cache_key] = tuple(output)


def write_report_json(result: Result, write: Callable[[bytes], None]) -> None:
    """Stream the I-9 report to ``write`` in bounded chunks, byte-identical to ``render_json``.

    The document is never materialised as one ``str`` or one ``bytes``: containers are
    walked, native compact/trusted site chunks are written directly, and >=512 KiB chunks
    pass straight through without a join/copy; small structural pieces are joined once.
    """
    threshold = 1 << 19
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


def _side(side: SideResult | None) -> dict[str, JsonValue] | None:
    if side is None:
        return None
    return {
        "verdict": str(side.verdict.value),
        "sites": _sites_object(side.sites),
        "overall": _counts(side.overall),
        "recent": _counts(side.recent) if side.recent is not None else None,
        "recent_unavailable_reason": side.recent_unavailable_reason,
    }


def _side_stream(
    side: SideResult | None, duplicate_ids: frozenset[int] = frozenset()
) -> dict[str, JsonValue] | None:
    """``_side`` with the v3 sites object left lazy as ``_SiteRows`` for the writer."""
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
    :func:`ordered_rule_results` - sites by (file, line, col, option) and
    ``skipped_files`` by (path, reason). Sites arrive sorted (I-13 invariants) and are
    encoded in v3 columnar form; instruction files, rules and skipped files are sorted here
    so neither file-system order nor C10's internal tie-break can leak into the bytes.
    ``analyzer_python`` is never written (DESIGN §10 B3).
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
    """The I-9 v3 report text for ``--format json`` and ``report-path``."""
    return dump_report_json(report_object(result))
