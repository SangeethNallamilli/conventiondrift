"""C7 analysis: the process pool, merging, failure isolation and the incremental base.

(INTERFACES I-10, I-11 C7; ADR-0003, ADR-0004; DESIGN §2 step 5, §4, §5.)

Files go to a ``ProcessPoolExecutor`` in batches of about 64, in path order.
Workers only parse and check the bytes they are handed: no git, no network,
no file reads (DESIGN §3a). The pool uses the ``spawn`` start method on every
platform, so a worker never inherits the main process's threads, locks or git
pipes. Results are merged and sorted by (path, line, col, option), so the
output doesn't depend on scheduling.

A checker that raises, or returns an invalid site, on any file is dropped as
a whole and reported as ``ComponentError("checker:<id>")``; the others carry
on (DESIGN §4). A file that doesn't parse is skipped and listed (AC-E.14).
Each batch's ``Walker`` uses the optional Slice 2B native parser only when the
enabled ``python-ast`` checkers are exact built-in identities with built-in
options; custom, standin or fault-injection wrapper checkers keep
``ast.parse`` + the Python/AST walker. Uncertified source also falls back.

Worker isolation (I-13 C7 ruling 8, SR C-1 on #31): before any process is
created, ``conventiondrift.isolation.pool_allowed`` decides whether the pool may
run (setting ``PYTHONSAFEPATH=1`` for the children when needed); otherwise the
batches run inline. Each worker runs ``worker_backstop`` before its first task,
and a pool whose ``PYTHONSAFEPATH`` was removed while it was alive fails closed.
``concurrent.futures.process`` is only imported after that decision.
"""

import concurrent.futures
import gc
import multiprocessing
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import get_args

from conventiondrift.checkers.base import Checker
from conventiondrift.checkers.walk import (
    FileJob,
    FileOutcome,
    FileOutcomeWire,
    Walker,
    WireSiteRow,
    collect,
    is_test_file,
    site_key,
)
from conventiondrift.errors import ComponentError
from conventiondrift.isolation import pool_allowed, safe_path_still_set, worker_backstop
from conventiondrift.model import CheckerId, ManifestFile, PyFile, Site, SkippedFile

BATCH_SIZE = 64
"""Files per pool task (DESIGN §5: about 64, to cut pickling)."""

_CHECKER_IDS = frozenset(get_args(CheckerId))
_EMPTY: Mapping[str, tuple[Site, ...]] = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class BatchOutcome:
    """One batch's results and the checkers that failed while running it."""

    files: tuple[FileOutcome, ...]
    failed: tuple[tuple[str, str], ...]
    """(checker id, exception class name), sorted by id."""


def analyze_batch(checkers: tuple[Checker, ...], jobs: tuple[FileJob, ...]) -> BatchOutcome:
    """Walk each file of one batch once (the pool's task; also run inline)."""
    # Parsed trees and Site rows are acyclic and dropped by refcounting after each file;
    # cyclic GC during large batches only adds pauses (observed ~20% of walker CPU).
    gc_was_enabled = gc.isenabled()
    if gc_was_enabled:
        gc.disable()
    try:
        walker = Walker(checkers)
        files = tuple(walker.walk(job) for job in jobs)
        return BatchOutcome(files, tuple(sorted(walker.failed.items())))
    finally:
        if gc_was_enabled:
            gc.enable()


BatchWire = tuple[tuple[FileOutcomeWire, ...], tuple[tuple[str, str], ...]]
"""One pool batch's primitive results: (file rows, failed checker names)."""


def _analyze_batch_wire(checkers: tuple[Checker, ...], jobs: tuple[FileJob, ...]) -> BatchWire:
    """Pool worker task: same walk, primitive rows instead of pickled ``Site`` objects."""
    gc_was_enabled = gc.isenabled()
    if gc_was_enabled:
        gc.disable()
    try:
        walker = Walker(checkers)
        files = tuple(walker.walk_wire(job) for job in jobs)
        return (files, tuple(sorted(walker.failed.items())))
    finally:
        if gc_was_enabled:
            gc.enable()


@dataclass(frozen=True, slots=True)
class _BuiltinCheckerRef:
    """Wire marker for an exact built-in checker, resolved to REGISTRY in the worker."""

    id: CheckerId


_CheckerSpec = Checker | _BuiltinCheckerRef


def _encode_checker_specs(checkers: Sequence[Checker]) -> tuple[_CheckerSpec, ...]:
    """Send exact built-ins by id so workers keep REGISTRY identity for native parsing.

    Pickling a checker normally reconstructs an equal but distinct instance in the
    spawned worker. ``native_parse_checker_mask`` deliberately certifies only exact
    built-in identities, so without this marker every pooled worker fell back to
    ``ast.parse``. Custom, stand-in and wrapper checkers still cross the boundary as
    themselves and stay on the Python path.
    """
    from conventiondrift.checkers import REGISTRY

    by_identity = {id(checker): checker.id for checker in REGISTRY}
    specs: list[_CheckerSpec] = []
    for checker in checkers:
        cid = by_identity.get(id(checker))
        specs.append(_BuiltinCheckerRef(cid) if cid is not None else checker)
    return tuple(specs)


def _decode_checker_specs(specs: Sequence[_CheckerSpec]) -> tuple[Checker, ...]:
    """Resolve worker wire specs to the exact checker objects in this process."""
    from conventiondrift.checkers import REGISTRY

    by_id = {checker.id: checker for checker in REGISTRY}
    checkers: list[Checker] = []
    for spec in specs:
        if isinstance(spec, _BuiltinCheckerRef):
            checkers.append(by_id[spec.id])
        else:
            checkers.append(spec)
    return tuple(checkers)


def _analyze_batch_wire_task(
    specs: tuple[_CheckerSpec, ...], jobs: tuple[FileJob, ...]
) -> BatchWire:
    """Process-pool entry point: resolve checker specs, then analyze the batch."""
    return _analyze_batch_wire(_decode_checker_specs(specs), jobs)


def _decode_sites(path: str, rows: tuple[WireSiteRow, ...]) -> tuple[Site, ...]:
    """Materialise already-validated site rows as the exact frozen slotted ``Site``.

    Calling ``Site``'s generated ``__init__`` millions of times costs about 60% more
    CPU than allocating the same slots directly; the values were already validated by
    the worker's ``Walker`` and ``rows`` is never exposed before this construction.
    """
    new = Site.__new__
    put = object.__setattr__
    sites: list[Site] = []
    append = sites.append
    for line, col, option in rows:
        site = new(Site)
        put(site, "file", path)
        put(site, "line", line)
        put(site, "col", col)
        put(site, "option", option)
        append(site)
    return tuple(sites)


def _decode_batch_wire(wire: BatchWire) -> BatchOutcome:
    """Rebuild the exact ``BatchOutcome`` shape from the compact worker rows."""
    files_wire, failed = wire
    files: list[FileOutcome] = []
    append = files.append
    for path, skipped, nodes, sites in files_wire:
        decoded: list[tuple[str, tuple[Site, ...]]] = []
        for cid, rows in sites:
            if rows:
                decoded.append((cid, _decode_sites(path, rows)))
            else:
                decoded.append((cid, ()))
        append(FileOutcome(path, skipped, tuple(decoded), nodes))
    return BatchOutcome(tuple(files), failed)


def batches(jobs: Sequence[FileJob], size: int = BATCH_SIZE) -> list[tuple[FileJob, ...]]:
    """Split ``jobs`` into consecutive batches of at most ``size`` (``size`` >= 1)."""
    if size < 1:
        raise ValueError("batch size must be at least 1")
    return [tuple(jobs[i : i + size]) for i in range(0, len(jobs), size)]


def _run_batches(
    checkers: tuple[Checker, ...],
    work: list[tuple[FileJob, ...]],
    max_workers: int | None,
    root: str | None = None,
) -> tuple[list[BatchOutcome], int]:
    """Run the batches inline (one batch, ``max_workers=1``, or the isolation
    pre-check refuses the pool) or in a spawn pool.

    ``root`` is the analyzed repo root for the isolation checks (``analyze``'s
    ``repo_root``; with ``None`` only ``""``, ``"."`` and the current folder are
    compared). Returns the outcomes in batch order and the number of
    pool workers (0 inline).
    """
    if max_workers is not None and max_workers < 1:
        raise ValueError("max_workers must be at least 1")
    # The inline path (<= one batch, or max_workers=1) uses the same mapping
    # as the pool path: KeyboardInterrupt propagates; every other
    # BaseException, including MemoryError and SystemExit, becomes
    # ComponentError("checkers") and fails closed (I-13 C7 ruling 2).
    try:
        if len(work) <= 1 or max_workers == 1 or not pool_allowed(root):
            return [analyze_batch(checkers, batch) for batch in work], 0
        context = multiprocessing.get_context("spawn")
        workers = min(len(work), max_workers or context.cpu_count())
        checker_specs = _encode_checker_specs(checkers)
        with concurrent.futures.ProcessPoolExecutor(
            max_workers=workers,
            mp_context=context,
            initializer=worker_backstop,
            initargs=(root,),
        ) as pool:
            # Decode each batch as it arrives: the parent rebuilds Site rows while the
            # workers are still busy with later batches, instead of making them wait.
            outcomes = [
                _decode_batch_wire(item)
                for item in pool.map(_analyze_batch_wire_task, [checker_specs] * len(work), work)
            ]
    except KeyboardInterrupt:
        raise
    except BaseException as exc:  # noqa: BLE001 -- a broken pool fails closed as C7's own error
        raise ComponentError("checkers", f"process pool failed: {type(exc).__name__}") from None
    # PYTHONSAFEPATH must have stayed set for the pool's whole lifetime: the
    # pool may start a replacement worker at any point while it is alive.
    if not safe_path_still_set():
        raise ComponentError("checkers", "PYTHONSAFEPATH changed while the pool ran")
    return outcomes, workers


@dataclass(frozen=True, slots=True)
class Analysis:
    """C7's output for one side (I-11 C7).

    ``py_sites`` maps each healthy checker id to its sites per Python file, and
    ``manifest_sites`` to its manifest sites; a checker in ``failed`` has no
    entry in either. Every site list is sorted (file, line, col, option) and
    unique (SR F3 on #25).
    """

    py_sites: Mapping[str, Mapping[str, tuple[Site, ...]]]
    manifest_sites: Mapping[str, tuple[Site, ...]]
    skipped: tuple[SkippedFile, ...]
    """Sorted by path (I-9)."""
    failed: tuple[str, ...]
    """Ids of the checkers dropped because they failed, sorted."""
    files_parsed: int = 0
    """Python files parsed on this side (I-12 ``files_parsed``)."""
    ast_nodes: int = 0
    """AST nodes visited, each exactly once (I-12 ``ast_nodes``; ADR-0003 walk count)."""
    workers: int = 0
    """Pool workers used; 0 when the batches ran inline (I-12 ``workers``)."""

    def checker_ids(self) -> tuple[str, ...]:
        """Ids of the healthy checkers, sorted."""
        return tuple(sorted(set(self.py_sites) | set(self.manifest_sites)))

    def sites(self, checker_id: str) -> tuple[Site, ...]:
        """All of one checker's sites on this side, sorted (file, line, col, option)."""
        files = self.py_sites.get(checker_id, _EMPTY)
        manifests = self.manifest_sites.get(checker_id, ())
        if not manifests:
            if not files:
                return ()
            if len(files) == 1:
                return next(iter(files.values()))
            # Per-file tuples are already sorted by site_key and the file map is sorted
            # by path (``_build``), so concatenation is globally sorted and duplicate-free.
            return tuple(site for per_file in files.values() for site in per_file)
        merged = [s for per_file in files.values() for s in per_file]
        merged.extend(manifests)
        return tuple(sorted(set(merged), key=site_key))

    def errors(self) -> tuple[ComponentError, ...]:
        """One ``ComponentError("checker:<id>")`` per failed checker, for T-028 to report."""
        return tuple(ComponentError(f"checker:{cid}", "checker failed") for cid in self.failed)


def _validate(checkers: Mapping[str, Checker]) -> tuple[Checker, ...]:
    ordered: list[Checker] = []
    for key in sorted(checkers):
        checker = checkers[key]
        if key not in _CHECKER_IDS or checker.id != key:
            raise ValueError("checker registry keys must be I-10 ids matching checker.id")
        ordered.append(checker)
    return tuple(ordered)


def _manifest_sites(
    checkers: tuple[Checker, ...], manifests: Sequence[ManifestFile], failed: dict[str, str]
) -> dict[str, tuple[Site, ...]]:
    files = MappingProxyType({m.path: m.data for m in manifests})
    allowed = frozenset(files)
    out: dict[str, tuple[Site, ...]] = {}
    for checker in checkers:
        if "manifest" not in checker.inputs or checker.id in failed:
            continue
        try:
            found = collect(checker.manifest_sites(files), allowed, checker.options)
        except KeyboardInterrupt:
            raise
        except BaseException as exc:  # noqa: BLE001 -- I-11: a failing checker is isolated
            failed[checker.id] = type(exc).__name__
            continue
        out[checker.id] = tuple(sorted(set(found), key=site_key))
    return out


def analyze(
    py_files: Sequence[PyFile],
    *,
    checkers: Mapping[str, Checker],
    is_script: Callable[[str], bool],
    entry_points: frozenset[str] = frozenset(),
    manifests: Sequence[ManifestFile] = (),
    max_workers: int | None = None,
    repo_root: str | None = None,
) -> Analysis:
    """Run every checker over one side's files (I-11 C7).

    ``checkers`` is the registry, keyed by I-10 id (I-11; T-028 passes only the
    enabled ones). ``is_script(path)`` says whether a path matches the effective
    logging ``script-paths`` (I-6, B2); a path in ``entry_points`` (console
    scripts, A-4) is a script too. ``max_workers=None`` sizes the pool to the
    CPU count; ``1`` runs inline. Paths must be unique. ``repo_root`` is the
    absolute analyzed root (T-028 always passes it): the isolation pre-check
    and every worker's check also refuse it on ``sys.path`` (I-13 C7 ruling 8).

    Raises ``ValueError`` for a malformed registry or duplicate paths (caller
    bugs) and ``ComponentError("checkers")`` if the pool itself breaks.
    """
    # Workers pause GC around parsing batches; the parent also unpickles and merges a
    # few million Site rows, so pause it for the whole analysis (acyclic ephemeral data).
    gc_was_enabled = gc.isenabled()
    if gc_was_enabled:
        gc.disable()
    try:
        ordered = _validate(checkers)
        paths = [f.path for f in py_files]
        if len(set(paths)) != len(paths):
            raise ValueError("duplicate Python file paths")
        jobs = [
            FileJob(
                f.path, f.data, is_test_file(f.path), f.path in entry_points or is_script(f.path)
            )
            for f in sorted(py_files, key=lambda f: f.path.encode("utf-8", "surrogateescape"))
        ]
        outcomes, workers = _run_batches(ordered, batches(jobs), max_workers, repo_root)

        failed: dict[str, str] = {}
        for outcome in outcomes:
            for cid, name in outcome.failed:
                failed.setdefault(cid, name)
        manifest = _manifest_sites(ordered, manifests, failed)

        ast_ids = [c.id for c in ordered if "python-ast" in c.inputs and c.id not in failed]
        per_checker: dict[str, dict[str, tuple[Site, ...]]] = {cid: {} for cid in ast_ids}
        skipped: list[SkippedFile] = []
        parsed = nodes = 0
        for outcome in outcomes:
            for file in outcome.files:
                if file.skipped is not None:
                    skipped.append(SkippedFile(file.path, file.skipped))
                    continue
                parsed += 1
                nodes += file.nodes
                for cid, sites in file.sites:
                    if cid in per_checker and sites:
                        per_checker[cid][file.path] = sites
        return _build(per_checker, manifest, skipped, failed, parsed, nodes, workers)
    finally:
        if gc_was_enabled:
            gc.enable()


def _build(
    py: Mapping[str, Mapping[str, tuple[Site, ...]]],
    manifest: Mapping[str, tuple[Site, ...]],
    skipped: Iterable[SkippedFile],
    failed: Iterable[str],
    files_parsed: int,
    ast_nodes: int,
    workers: int,
) -> Analysis:
    dropped = frozenset(failed)
    return Analysis(
        py_sites=MappingProxyType(
            {
                cid: MappingProxyType(dict(sorted(files.items())))
                for cid, files in sorted(py.items())
                if cid not in dropped
            }
        ),
        manifest_sites=MappingProxyType(
            {cid: sites for cid, sites in sorted(manifest.items()) if cid not in dropped}
        ),
        skipped=tuple(sorted(skipped, key=lambda s: s.path)),
        failed=tuple(sorted(dropped)),
        files_parsed=files_parsed,
        ast_nodes=ast_nodes,
        workers=workers,
    )


def context_changed_paths(
    paths: Iterable[str], head_entry_points: frozenset[str], base_entry_points: frozenset[str]
) -> frozenset[str]:
    """Paths among ``paths`` whose console-script status differs between base and head.

    T-028 owns the reparse set: git-changed ``.py`` files plus every ``.py``
    whose ``FileContext`` differs between base and head (I-13 C7 ruling 3,
    ADR-0004 Amendment 1). C7 exposes ``walk.file_context`` for that
    comparison. This helper only covers the entry-point half of
    ``is_script`` and is kept as a convenience.
    """
    flipped = head_entry_points ^ base_entry_points
    return frozenset(p for p in paths if p in flipped)


def _checker_set(analysis: Analysis) -> frozenset[str]:
    """Ids of every checker that produced this analysis, including failed ones."""
    return (
        frozenset(analysis.py_sites)
        | frozenset(analysis.manifest_sites)
        | frozenset(analysis.failed)
    )


def incremental_base(
    head: Analysis, base_changed: Analysis, changed_head_paths: frozenset[str]
) -> Analysis:
    """Base = head - head(changed) + base(changed) (ADR-0004, FEASIBILITY F-3).

    ``base_changed`` is ``analyze()`` over the base side's versions of the
    changed Python files (old paths for renames, deleted files included) plus
    **all** base manifests, since manifest sites are not per file and are always
    recomputed (ADR-0004). ``changed_head_paths`` holds every head path whose
    sites may differ: added, modified, renamed-to and copied-to paths, plus
    every ``.py`` whose ``FileContext`` differs between the two sides
    (I-13 C7 ruling 3, ADR-0004 Amendment 1). Head Python sites and skips
    outside that set are reused as they are. A checker that failed on either
    side is dropped.

    Raises ``ComponentError("checkers")`` if ``head`` and ``base_changed``
    were not produced by the same checker set, so a missing checker cannot
    silently drop base sites. Raises ``ValueError`` if ``base_changed``
    covers a path that head reuses, which means the changed set is
    incomplete (a caller bug).
    """
    # Merging reuses the large head mappings while allocating only acyclic dicts/lists;
    # a cyclic GC pass here would scan millions of live Site rows for no benefit.
    gc_was_enabled = gc.isenabled()
    if gc_was_enabled:
        gc.disable()
    try:
        if _checker_set(head) != _checker_set(base_changed):
            raise ComponentError("checkers", "incremental base used different checker sets")
        reused_paths = {
            path
            for files in head.py_sites.values()
            for path in files
            if path not in changed_head_paths
        } | {s.path for s in head.skipped if s.path not in changed_head_paths}
        base_paths = {p for files in base_changed.py_sites.values() for p in files} | {
            s.path for s in base_changed.skipped
        }
        if reused_paths & base_paths:
            raise ValueError("base_changed overlaps files reused from head")
        ids = set(head.py_sites) | set(base_changed.py_sites)
        py: dict[str, dict[str, tuple[Site, ...]]] = {}
        for cid in ids:
            merged = {
                p: s
                for p, s in head.py_sites.get(cid, MappingProxyType({})).items()
                if p not in changed_head_paths
            }
            merged.update(base_changed.py_sites.get(cid, MappingProxyType({})))
            py[cid] = merged
        skipped = [s for s in head.skipped if s.path not in changed_head_paths]
        skipped.extend(base_changed.skipped)
        return _build(
            py,
            base_changed.manifest_sites,
            skipped,
            set(head.failed) | set(base_changed.failed),
            base_changed.files_parsed,
            base_changed.ast_nodes,
            base_changed.workers,
        )
    finally:
        if gc_was_enabled:
            gc.enable()
