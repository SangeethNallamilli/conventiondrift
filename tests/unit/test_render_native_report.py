"""Differential tests for the optional native JSON site-row writer (CON-59 Slice 2A).

The native extension only formats validated CompactSiteResults / TrustedSiteResults rows.
Every case compares the streamed bytes with render_json (compact schema v3) and with the
pure-Python writer forced on, and checks strict JSON / exception parity.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any, cast

import pytest
from render_support import item, policy, result, rule, side, site

from conventiondrift.model import (
    CompactSiteResults,
    Counts,
    Result,
    SideResult,
    Site,
    SiteResult,
    TrustedSiteResults,
    Verdict,
)
from conventiondrift.render import jsonreport
from conventiondrift.verdicts import side_result
from conventiondrift_testkit.report_sites import decode_sites

HOSTILE_STRINGS = (
    "src/a.py",
    "src/b.py",
    "",
    'src/quote"back\\slash.py',
    "src/line\nbreak\ttab.py",
    "src/\x00nul\x1b[31m\x7f.py",
    "src/ünïcode-\u202e-bidi-\u2066\ufeff.py",
    "src/lone-surrogate-\ud800.py",
    "src/surrogateescape-\udc80\udcff.py",
    "src/emoji-😀.py",
)
OPTIONS = ("requests", "httpx", "urllib3", "print", "log")
OPTIONS_WITH_NONE: tuple[str | None, ...] = (*OPTIONS, None)


def _compact(
    sites: tuple[Site, ...],
    follow_map: dict[str, bool],
    recent_by_file: dict[str, frozenset[int]],
) -> CompactSiteResults:
    return CompactSiteResults(
        sites,
        follow_map,
        recent_by_file,
        Counter(site.option for site in sites),
    )


def _result_for(head_sites: object, base_sites: object = None) -> Result:
    def build(sites: object) -> SideResult:
        if isinstance(sites, SideResult):
            return sites
        return side(
            1,
            1,
            verdict=Verdict.STALE,
            recent=Counts(0, 0, 0),
            sites=cast("Any", sites),
        )

    return result(
        [
            item(
                rule(),
                base=build(base_sites) if base_sites is not None else side(0, 0),
                head=build(head_sites),
            )
        ]
    )


def _stream(res: Result, *, native: bool) -> tuple[list[bytes], bytes]:
    saved = jsonreport._native_report
    if not native:
        jsonreport._native_report = None
    chunks: list[bytes] = []
    try:
        jsonreport.write_report_json(res, chunks.append)
    finally:
        jsonreport._native_report = saved
    return chunks, b"".join(chunks)


def _assert_parity(res: Result) -> list[bytes]:
    expected = jsonreport.render_json(res).encode("utf-8")
    native_chunks, native_bytes = _stream(res, native=True)
    py_chunks, py_bytes = _stream(res, native=False)
    assert native_bytes == expected
    assert py_bytes == expected
    assert all(native_chunks) and all(py_chunks)
    json.loads(native_bytes)
    return native_chunks


def test_native_report_extension_is_available_when_built() -> None:
    if jsonreport.NATIVE_REPORT_AVAILABLE:
        assert jsonreport._native_report is not None
        assert hasattr(jsonreport._native_report, "iter_sites")
    else:  # pragma: no cover - source tree without a C compiler
        assert jsonreport._native_report is None


def test_compact_hostile_unicode_and_recent_maps_match_eager_and_python() -> None:
    sites = tuple(
        sorted(
            (
                Site(
                    HOSTILE_STRINGS[i % len(HOSTILE_STRINGS)],
                    i + 1,
                    i % 9,
                    OPTIONS[i % 5],  # never None here: compact options come from the checker
                )
                for i in range(420)
            ),
            key=lambda s: (s.file, s.line, s.col, s.option),
        )
    )
    follow_map = {"requests": True, "httpx": False, "urllib3": False, "print": False, "log": False}
    recent_by_file = {path: frozenset(range(1, 400, 3)) for path in HOSTILE_STRINGS[:7]} | {
        "": frozenset({2, 1000}),
        "src/missing.py": frozenset({1}),
    }
    built = _compact(sites, follow_map, recent_by_file)
    assert built.fast_json
    _assert_parity(_result_for(built))


def test_compact_recent_by_file_empty_and_set_values_match() -> None:
    sites = tuple(Site("src/a.py", i + 1, 0, "requests") for i in range(40))
    recent_maps: tuple[dict[str, frozenset[int] | set[int]], ...] = (
        {},
        {"src/a.py": frozenset()},
        {"src/a.py": {1, 2, 99}},
        {"src/a.py": {1, 2}},
    )
    for recent in recent_maps:
        built = _compact(tuple(sites), {"requests": True, "httpx": False}, recent)  # type: ignore[arg-type]
        assert built.fast_json
        _assert_parity(_result_for(built))


def test_trusted_rows_option_none_flags_and_hostile_strings_match() -> None:
    rows = []
    for i in range(300):
        option = OPTIONS_WITH_NONE[i % len(OPTIONS_WITH_NONE)]
        rows.append(
            SiteResult(
                Site(HOSTILE_STRINGS[i % len(HOSTILE_STRINGS)], i + 1, i % 5, option),  # type: ignore[arg-type]
                follows=(i % 2 == 0),
                recent=(i % 3 == 0),
            )
        )
    rows.sort(key=lambda r: (r.site.file, r.site.line, r.site.col, r.site.option or ""))
    trusted = TrustedSiteResults(rows)
    chunks = _assert_parity(_result_for(trusted))
    joined = b"".join(chunks)
    loaded = json.loads(joined)
    decoded = decode_sites(loaded["rules"][0]["head"]["sites"])
    assert any(row[4] is None for row in decoded), "option table preserves null"
    expected = [
        [r.site.col, r.site.file, r.follows, r.site.line, r.site.option, r.recent] for r in rows
    ]
    assert expected == decoded
    assert b'"option_names":[' in joined and b"null" in joined


def test_native_interns_unique_paths_and_options_once_per_side(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not jsonreport.NATIVE_REPORT_AVAILABLE:
        return
    calls: dict[str, int] = {}
    real = jsonreport._string_bytes

    def spy(value: str) -> bytes:
        calls[value] = calls.get(value, 0) + 1
        return real(value)

    monkeypatch.setattr(jsonreport, "_string_bytes", spy)
    paths = ("src/unique-native-a.py", "src/unique-native-b.py")
    options = ("requests", "httpx")
    sites = tuple(
        sorted(
            (Site(paths[i % 2], i + 1, 0, options[i % 2]) for i in range(600)),
            key=lambda s: (s.file, s.line, s.col, s.option),
        )
    )
    built = _compact(sites, {"requests": True, "httpx": False}, {})
    jsonreport.write_report_json(_result_for(built), lambda chunk: None)
    for value in (*paths, *options):
        assert calls[value] == 1


def test_empty_and_duplicate_sides_stream_the_same_bytes() -> None:
    rows = TrustedSiteResults(
        [
            site("src/a.py", 1, 0, "requests", follows=True),
            site("src/a.py", 2, 4, "httpx", follows=False),
        ]
    )
    shared = side(1, 2, sites=rows, recent=Counts(1, 1, 2))
    empty = side(0, 0, verdict=Verdict.INSUFFICIENT, sites=())
    res = result(
        [
            item(rule("a", line=9), base=shared, head=shared),
            item(rule("b", line=10), base=empty, head=empty),
        ]
    )
    chunks = _assert_parity(res)
    joined = b"".join(chunks)
    assert (
        b'"sites":{"cols":[],"flags":[],"lines":[],"option_ids":[],"option_names":[],"paths":[]}'
        in joined
    )
    assert joined.count(b'"src/a.py"') > 0


def test_big_int_positions_use_64_bit_fast_path_or_generic_fallback() -> None:
    for value in (-(1 << 63), (1 << 63) - 1):
        compact = _compact(
            (Site("src/a.py", value, 0, "requests"),),
            {"requests": True, "httpx": False},
            {},
        )
        assert compact.fast_json
        _assert_parity(_result_for(compact))
    for value in (1 << 63, -(1 << 63) - 1, 1 << 100, -(1 << 100)):
        built = side_result(
            rule(),
            (Site("src/a.py", value, value, "requests"),),
            options=frozenset({"requests", "httpx"}),
            recent_lines=(),
            thresholds=policy().thresholds,
            _sites_sorted=True,
        )
        assert isinstance(built.sites, CompactSiteResults)
        assert not built.sites.fast_json
        _assert_parity(_result_for(built))
        trusted = TrustedSiteResults(
            [SiteResult(Site("src/a.py", value, value, "requests"), follows=True, recent=False)]
        )
        _assert_parity(_result_for(trusted))


@pytest.mark.parametrize(
    "value",
    [True, False, 0, 1, -7, None, 1.5, float("nan"), "5", "\ud800"],
    ids=["true", "false", "zero", "one", "negative", "none", "float", "nan", "str", "surrogate"],
)
def test_non_int_positions_and_nan_keep_defensive_fallback(value: object) -> None:
    scalar = cast("Any", value)
    built = side_result(
        rule(),
        (Site("src/a.py", scalar, scalar, "requests"),),
        options=frozenset({"requests", "httpx"}),
        recent_lines=(),
        thresholds=policy().thresholds,
        _sites_sorted=True,
    )
    assert isinstance(built.sites, CompactSiteResults)
    if type(value) is not int or not (-(1 << 63) <= value <= (1 << 63) - 1):
        assert not built.sites.fast_json
    trusted = TrustedSiteResults(
        [SiteResult(Site("src/a.py", scalar, scalar, "requests"), follows=True, recent=False)]
    )
    generic = (
        SiteResult(Site("src/a.py", scalar, scalar, "requests"), follows=True, recent=False),
    )
    for head in (built, trusted, generic):
        res = _result_for(head)
        chunks_saved = jsonreport._native_report
        jsonreport._native_report = None
        py_chunks: list[bytes] = []
        try:
            try:
                expected = jsonreport.render_json(res).encode("utf-8")
            except ValueError as exc:
                with pytest.raises(type(exc)):
                    jsonreport.write_report_json(res, py_chunks.append)
            else:
                jsonreport.write_report_json(res, py_chunks.append)
                assert b"".join(py_chunks) == expected
                json.loads(expected)
        finally:
            jsonreport._native_report = chunks_saved
        native_chunks: list[bytes] = []
        try:
            expected = jsonreport.render_json(res).encode("utf-8")
        except ValueError as exc:
            with pytest.raises(type(exc)):
                jsonreport.write_report_json(res, native_chunks.append)
            assert not native_chunks or b"".join(native_chunks) != expected
        else:
            jsonreport.write_report_json(res, native_chunks.append)
            assert b"".join(native_chunks) == expected


@pytest.mark.parametrize("count", [16383, 16384, 16385, 32769])
@pytest.mark.parametrize("kind", ["compact", "trusted"])
def test_native_chunk_boundaries_match_eager_bytes(count: int, kind: str) -> None:
    if kind == "compact":
        sites = tuple(Site("src/a.py", i + 1, i % 4, "requests") for i in range(count))
        head: object = _compact(
            sites, {"requests": True, "httpx": False}, {"src/a.py": frozenset({1, count})}
        )
    else:
        rows = TrustedSiteResults(
            [
                SiteResult(Site("src/a.py", i + 1, i % 4, "requests"), True, i % 2 == 0)
                for i in range(count)
            ]
        )
        head = rows
    res = _result_for(head)
    chunks = _assert_parity(res)
    loaded = json.loads(b"".join(chunks))
    assert len(decode_sites(loaded["rules"][0]["head"]["sites"])) == count
    assert all(chunks)


def test_writer_errors_propagate_after_native_chunks_start() -> None:
    sites = tuple(Site("src/a.py", i + 1, 0, "requests") for i in range(20000))
    built = _compact(sites, {"requests": True}, {})
    res = _result_for(built)
    seen: list[int] = []

    def fail(chunk: bytes) -> None:
        seen.append(len(chunk))
        raise OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        jsonreport.write_report_json(res, fail)
    assert seen


def test_large_stream_chunks_pass_through_without_copy_and_small_ones_coalesce(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    res = _result_for(TrustedSiteResults([]))
    big = b"x" * ((1 << 20) + 17)

    monkeypatch.setattr(jsonreport, "_iter_json", lambda value, level: iter([big]))
    writes: list[bytes] = []
    jsonreport.write_report_json(res, writes.append)
    assert len(writes) == 2 and writes[0] is big and writes[1] == b"\n"

    monkeypatch.setattr(jsonreport, "_iter_json", lambda value, level: iter([b"a", b"b", b"c"]))
    writes = []
    jsonreport.write_report_json(res, writes.append)
    assert writes == [b"abc\n"]


def test_missing_extension_import_falls_back_to_python_in_a_fresh_process() -> None:
    root = Path(__file__).resolve().parents[2]
    script = (
        "import sys\n"
        "class Block:\n"
        "    def find_spec(self, fullname, path, target=None):\n"
        "        if fullname == 'conventiondrift._native_report':\n"
        "            raise ImportError('blocked for fallback test')\n"
        "sys.meta_path.insert(0, Block())\n"
        "from conventiondrift.render import jsonreport\n"
        "assert jsonreport.NATIVE_REPORT_AVAILABLE is False\n"
        "from conventiondrift.model import Site, SiteResult, TrustedSiteResults\n"
        "from render_support import item, result, side\n"
        "rows = TrustedSiteResults([SiteResult(Site('a.py', 1, 0, 'requests'), True, False)])\n"
        "res = result([item(head=side(1, 1, sites=rows))])\n"
        "chunks = []\n"
        "jsonreport.write_report_json(res, chunks.append)\n"
        "assert b''.join(chunks) == jsonreport.render_json(res).encode('utf-8')\n"
        "print('report-fallback-ok')\n"
    )
    env = {
        "PYTHONPATH": os.pathsep.join([str(root / "src"), str(root / "tests" / "unit")]),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }
    proc = subprocess.run(  # noqa: S603 - fixed argv, our own interpreter
        [sys.executable, "-c", script],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "report-fallback-ok" in proc.stdout


@pytest.mark.timing
def test_native_report_compact_writer_is_faster_than_python_fallback() -> None:
    """Warm up both writers and compare the best of three interleaved CPU-time runs.

    The byte-parity tests above already prove the native path emits identical JSON. This
    timing check uses process CPU time (excluding time descheduled by a loaded runner), a
    larger 500,000-row workload, and alternating order so a one-off stall cannot decide the
    comparison. Both writers run with the same warm caches.
    """
    if not jsonreport.NATIVE_REPORT_AVAILABLE:
        return
    import time

    count = 500_000
    sites = tuple(
        sorted(
            (
                Site(
                    f"src/package_{i % 50}/module_{i % 300}.py",
                    i + 1,
                    i % 8,
                    "requests" if i % 2 else "logging",
                )
                for i in range(count)
            ),
            key=lambda s: (s.file, s.line, s.col, s.option),
        )
    )
    built = _compact(
        sites,
        {"requests": True, "logging": False},
        {"src/package_0/module_0.py": frozenset(range(1, 1000, 5))},
    )
    assert built.fast_json
    res = _result_for(built)

    def discard(_chunk: bytes) -> None:
        pass

    def cpu_seconds(native: bool) -> float:
        saved = jsonreport._native_report
        if not native:
            jsonreport._native_report = None
        try:
            start = time.process_time()
            jsonreport.write_report_json(res, discard)
            return time.process_time() - start
        finally:
            jsonreport._native_report = saved

    # Warm both paths once so lazy caches and allocator state do not bias the first round.
    cpu_seconds(True)
    cpu_seconds(False)
    native_times: list[float] = []
    py_times: list[float] = []
    for round_index in range(3):
        if round_index % 2 == 0:
            native_times.append(cpu_seconds(True))
            py_times.append(cpu_seconds(False))
        else:
            py_times.append(cpu_seconds(False))
            native_times.append(cpu_seconds(True))
    native_s = min(native_times)
    py_s = min(py_times)
    assert native_s < py_s * 0.95, (native_times, py_times)
