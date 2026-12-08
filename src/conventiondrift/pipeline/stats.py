"""I-12 run statistics (T-033, CON-50): the six stage timings and the twelve counters.

The file format is fixed by ``tests/bench/benchlib.py`` (``STAGES``, ``COUNT_KEYS``,
``validate_stats``); this module is the production side of it. ``INTERFACES.md`` I-12 is
not in this repository, so ``benchlib.validate_stats`` is the authority, not a document.

Where each counter is taken (one line, so a reader can check the definition):

* ``files_parsed`` — C7's ``Analysis.files_parsed`` for the base and the head side, summed:
  the ``.py`` files the checker pool actually parsed on this run.
* ``ast_nodes`` — C7's ``Analysis.ast_nodes``, summed the same way: every node the walk
  visited exactly once (ADR-0003's walk count).
* ``git_calls`` — incremented by :class:`CountingGit`, which wraps the run's tree reader:
  one increment per call into git, which is what a reader can honestly count.
* ``changed_files`` — the length of the list compare mode hands to ``compare_sides`` (the
  same list C10 uses to decide "made stale by code"), so it is exactly what the run
  treats as changed; ``0`` in scan mode, where nothing is compared.
* ``workers`` — C7's ``Analysis.workers``, the larger of the two sides: the pool size that
  ran, ``0`` when the batches ran inline (I-12's own definition).
* ``scan_walk_entries``, ``scan_walk_skipped``, ``gitignore_patterns_loaded``,
  ``gitignore_patterns_skipped`` — C4's ``ScanDiscovery.stats`` (scan mode only).
* ``scan_all_recent_line_limit``, ``scan_all_recent_diff_budget``, ``scan_diff_work`` —
  C8's ``HistoryResult.stats``, the history walk's own count of the files it had to treat
  as entirely recent (over ``SCAN_LINE_LIMIT`` lines, over ``SCAN_DIFF_BUDGET`` diff work,
  or the diff work it did spend); ``0`` when C8 failed and returned no history.

In compare mode ``files_parsed`` and ``ast_nodes`` count only what the incremental head parse
actually touched, so they are not comparable with a head-only run of the same tree (which
parses every file); this is a property of the parse, not of the counter.

Outside scan mode every ``scan_*`` and ``gitignore_*`` counter is 0, as I-12 requires.

Stages are measured where the work happens: ``startup`` from the recorder's creation to
the end of revision resolution, ``discover`` around C4's tree walks on both sides,
``base-analyze``/``head-analyze`` around C7's analysis of each side, ``history`` around
C8, and ``report`` around assembly, rendering and publishing. A stage that did not run
(a head-side stage in head-only mode, say) stays 0.0 rather than pretending.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

__all__ = [
    "COUNT_KEYS",
    "SCAN_COUNT_KEYS",
    "SCHEMA",
    "STAGES",
    "CountingGit",
    "RunStats",
    "StatsCounters",
    "add_stage",
    "mark",
    "stage_or_null",
    "write_stats",
]

SCHEMA: Final = "conventiondrift-stats/1"
"""The only schema string I-12 accepts."""

STAGES: Final[tuple[str, ...]] = (
    "startup",
    "discover",
    "head-analyze",
    "base-analyze",
    "history",
    "report",
)
"""The six stage names, in the order the file writes them (I-12)."""

SCAN_COUNT_KEYS: Final[tuple[str, ...]] = (
    "scan_all_recent_line_limit",
    "scan_all_recent_diff_budget",
    "scan_diff_work",
    "scan_walk_entries",
    "scan_walk_skipped",
    "gitignore_patterns_loaded",
    "gitignore_patterns_skipped",
)
"""Counters that may only be non-zero in scan mode (I-12)."""

COUNT_KEYS: Final[tuple[str, ...]] = (
    "files_parsed",
    "ast_nodes",
    "git_calls",
    "changed_files",
    "workers",
    *SCAN_COUNT_KEYS,
)
"""Every counter, always present."""


@dataclass(slots=True)
class StatsCounters:
    """The twelve I-12 counters; zero is the honest value for "not measured"."""

    files_parsed: int = 0
    ast_nodes: int = 0
    git_calls: int = 0
    changed_files: int = 0
    workers: int = 0
    scan_all_recent_line_limit: int = 0
    scan_all_recent_diff_budget: int = 0
    scan_diff_work: int = 0
    scan_walk_entries: int = 0
    scan_walk_skipped: int = 0
    gitignore_patterns_loaded: int = 0
    gitignore_patterns_skipped: int = 0


@dataclass(slots=True)
class RunStats:
    """One run's timings and counters, and the I-12 document built from them."""

    counters: StatsCounters = field(default_factory=StatsCounters)
    _seconds: dict[str, float] = field(default_factory=lambda: dict.fromkeys(STAGES, 0.0))
    _created: float = field(default_factory=time.perf_counter)
    _started: bool = False

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        """Time one stage; a stage may be entered more than once and its time adds up."""
        started = time.perf_counter()
        try:
            yield
        finally:
            self._seconds[name] += time.perf_counter() - started

    def mark(self) -> float:
        """A timestamp for :meth:`add_stage`, so a caller need not re-indent its block."""
        return time.perf_counter()

    def add_stage(self, name: str, started: float) -> None:
        """Add the time since *started* to stage *name*."""
        self._seconds[name] += time.perf_counter() - started

    def startup(self) -> None:
        """Close the ``startup`` stage: everything before the first piece of real work."""
        if self._started:
            return
        self._started = True
        self._seconds["startup"] = time.perf_counter() - self._created

    def document(self) -> dict[str, object]:
        """The I-12 object: ``schema``, the six stages in order, and the twelve counters."""
        return {
            "schema": SCHEMA,
            "stages": [
                {"name": name, "seconds": round(float(self._seconds[name]), 3)} for name in STAGES
            ],
            "counts": {key: int(getattr(self.counters, key)) for key in COUNT_KEYS},
        }

    def write(self, path: str) -> None:
        """Write the document to *path*; an unwritable path raises ``OSError``."""
        write_stats(path, self)


def write_stats(path: str, stats: RunStats) -> None:
    """Write ``stats`` as the I-12 JSON document at *path*.

    ``OSError`` is left to the caller: the pipeline turns it into its own internal-error
    path, so a bad ``--stats-out`` is reported like any other component failure and never
    escapes as a traceback.
    """
    Path(path).write_text(json.dumps(stats.document(), indent=2) + "\n", encoding="utf-8")


def mark(stats: RunStats | None) -> float | None:
    """``stats.mark()``, or ``None`` when the run is not collecting stats."""
    return None if stats is None else stats.mark()


def add_stage(stats: RunStats | None, name: str, started: float | None) -> None:
    """``stats.add_stage`` when both are present; a no-op otherwise."""
    if stats is not None and started is not None:
        stats.add_stage(name, started)


def stage_or_null(stats: RunStats | None, name: str) -> AbstractContextManager[None]:
    """``stats.stage(name)``, or a no-op context when the run is not collecting stats."""
    return nullcontext() if stats is None else stats.stage(name)


class CountingGit:
    """A transparent wrapper over the run's tree reader that counts every call into git.

    ``__getattr__`` forwards each attribute; a callable is wrapped so one call adds one to
    ``counters.git_calls``. Nothing else changes: the wrapped object's return values pass
    through untouched, so the pipeline cannot tell the difference.
    """

    def __init__(self, inner: object, counters: StatsCounters) -> None:
        self._inner = inner
        self._counters = counters

    def __getattr__(self, name: str) -> object:
        attribute = getattr(self._inner, name)
        if not callable(attribute):
            return attribute

        def counted(*args: object, **kwargs: object) -> object:
            self._counters.git_calls += 1
            return attribute(*args, **kwargs)

        return counted
