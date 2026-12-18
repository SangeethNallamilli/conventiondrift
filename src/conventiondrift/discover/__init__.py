"""C4 discover (DESIGN §12 A-1, §10 S6, A-4, T-010a, T-010c): instruction files,
Python files, package-manager manifests and console-script entry points in a
commit's tree.

The path and file-read primitives live in :mod:`conventiondrift.discover.safefs` and the
gitignore-style matcher in :mod:`conventiondrift.discover.globmatch`. :func:`discover_tree`
lists a commit through C3 (``tree`` then bounded batched ``blob_many`` when available,
with a per-blob ``blob`` fallback), so no working-tree path is touched and ``.git/`` is never
read (SEC-T10, SC-2.43). Problems with a file are
:class:`~conventiondrift.model.SkippedFile` entries, never errors (I-11).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol, cast

from conventiondrift.core import BasePhaseDone
from conventiondrift.defaults import DEFAULT_EXCLUDES
from conventiondrift.discover import safefs
from conventiondrift.discover.entrypoints import (
    REASON_MANIFEST_PARSE,
    entry_points_from_scripts,
    is_manifest_name,
    manifest_kind,
    scripts_from_toml,
)
from conventiondrift.discover.globmatch import GlobSet, compile_glob
from conventiondrift.discover.safefs import (
    REASON_WALK_LIMIT,
    AlwaysExcluded,
    FileKind,
    check_size,
    decode_text,
    escape_unsupported_path,
    has_hard_excluded_component,
    size_limit,
    validate_relpath,
)
from conventiondrift.errors import ComponentError, FileSkipped
from conventiondrift.model import InstructionFile, ManifestFile, PyFile, SkippedFile, SkipReason

if TYPE_CHECKING:
    from conventiondrift.components import TreeEntry

__all__ = [
    "MAX_INSTRUCTION_FILES",
    "MAX_PY_FILES",
    "Discovery",
    "TreeReader",
    "discover_tree",
    "instruction_scope",
    "is_generated",
    "is_manifest_name",
]

MAX_INSTRUCTION_FILES: Final = 200  # R2.6
MAX_PY_FILES: Final = 100_000  # R2.6

# DESIGN §10 S6. The root tool folders come first: they configure the tool, not the
# code under them, so a file such as ``.claude/rules/CLAUDE.md`` is whole-repo.
_WHOLE_REPO: Final = tuple(
    compile_glob(p)
    for p in (
        "/.cursorrules",
        "/.github/copilot-instructions.md",
        "/.claude/rules/**/*.md",
        "/.cursor/rules/**/*.md",
        "/.cursor/rules/**/*.mdc",
        "/.github/instructions/**/*.md",
    )
)
_OWN_FOLDER: Final = tuple(
    compile_glob(f"**/{name}")
    for name in (
        "AGENTS.md",
        "AGENT.md",
        "AGENTS.override.md",
        "CLAUDE.md",
        "CLAUDE.local.md",
        "GEMINI.md",
    )
)
_GENERATED_LINES: Final = 5
_REGULAR_MODES: Final = frozenset({"100644", "100755", "100664"})
#: Every line boundary ``str.splitlines`` recognises, in its longest-first form for CRLF.
_LINE_BREAK: Final = re.compile(r"\r\n|[\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029]")
#: At most this many requests are prepared for one bounded read batch. It matches the
#: pipelining chunk in ``GitReader.blob_many``; it is an internal memory bound, not a
#: discovery limit.
_READ_BATCH_ITEMS: Final = 256
#: Cap on declared bytes of distinct blobs held by one batch (four max-size files).
#: Like the item bound this is an internal memory bound, not a discovery limit.
_READ_BATCH_BYTES: Final = 4 * safefs.FILE_MAX_BYTES
#: Marks a decoded Python file dropped by the generated-header check.
_GENERATED: Final = object()


def instruction_scope(path: str) -> str | None:
    """The S6 scope folder (``""`` is the whole repo) of an instruction file, else ``None``."""
    if any(g.match(path) for g in _WHOLE_REPO):
        return ""
    if any(g.match(path) for g in _OWN_FOLDER):
        return path.rpartition("/")[0]
    return None


def is_generated(text: str) -> bool:
    """True if the first 5 lines hold both "generated" and "do not edit", ignoring case (S6).

    ``text`` is the whole decoded blob, which C4 has already read up to the size limit
    (1 MiB); only its first 5 lines are inspected. Locate the fifth boundary instead of
    splitting the whole file, matching every ``str.splitlines`` line separator.
    """
    end = len(text)
    for count, boundary in enumerate(_LINE_BREAK.finditer(text), start=1):
        if count == _GENERATED_LINES:
            end = boundary.start()
            break
    head = "\n".join(text[:end].splitlines()[:_GENERATED_LINES]).casefold()
    return "generated" in head and "do not edit" in head


class TreeReader(Protocol):
    """The two C3 calls C4 makes; ``GitReaderProtocol`` and ``GitReader`` satisfy it."""

    def tree(self, sha: str) -> Sequence[TreeEntry]: ...

    def blob(self, oid: str, max_bytes: int) -> bytes: ...


@dataclass(frozen=True, slots=True)
class Discovery:
    """What C4 found at one commit. Each tuple is sorted by path as UTF-8 bytes (A-5)."""

    instruction_files: tuple[InstructionFile, ...]
    py_files: tuple[PyFile, ...]
    manifest_files: tuple[ManifestFile, ...]  # A-4 package-manager names, in scope
    entry_points: frozenset[str]  # discovered .py paths of console scripts (A-4)
    skipped: tuple[SkippedFile, ...]
    notes: tuple[str, ...]  # summary notes: "`x` is always excluded", "`x` was not found"


def _sort_key(path: str) -> bytes:
    return path.encode("utf-8", "surrogateescape")


def _in_scope(path: str, scopes: frozenset[str]) -> bool:
    if "" in scopes:
        return True
    return any(path.startswith(f"{scope}/") for scope in scopes)


def _venv_roots(paths: Iterable[str]) -> frozenset[str]:
    """Folders (never the repo root) that hold a ``pyvenv.cfg`` (S6 default exclude)."""
    found = set()
    for path in paths:
        folder, _, name = path.rpartition("/")
        if folder and name == "pyvenv.cfg":
            found.add(folder)
    return frozenset(found)


def _inside(path: str, folders: frozenset[str]) -> bool:
    """True if any folder above ``path`` is in ``folders``; prefixes are sliced, not rejoined."""
    end = path.find("/")
    while end != -1:
        if path[:end] in folders:
            return True
        end = path.find("/", end + 1)
    return False


def _head(path: str, components: int) -> str:
    """The first ``components`` components of ``path`` (which has more) as a folder path."""
    end = -1
    for _ in range(components):
        end = path.find("/", end + 1)
    return path[:end]


class _Reader:
    """Reads tree entries through C3, turning every per-file problem into a reason."""

    def __init__(self, git: TreeReader, max_file_bytes: int | None) -> None:
        self._git = git
        self._max = max_file_bytes

    def _check(self, entry: TreeEntry, kind: FileKind) -> tuple[str, int, int] | SkipReason:
        """Validate mode and declared size, or return (oid, byte limit, declared size)."""
        mode, oid, size, _ = entry
        if mode == "120000":
            return "symlink"
        if mode not in _REGULAR_MODES or size is None:
            return "special file"
        try:
            check_size(size, kind, self._max)  # known before any read (R2.3)
        except FileSkipped as exc:
            return exc.reason
        return oid, size_limit(kind, self._max), size

    def precheck(self, entry: TreeEntry, kind: FileKind) -> tuple[str, int, int] | SkipReason:
        """The pre-read validation ``discover_tree`` uses before grouping Python paths."""
        return self._check(entry, kind)

    def _decode(self, data: bytes, kind: FileKind) -> tuple[bytes, str] | SkipReason:
        try:
            text = decode_text(data, "python" if kind == "python" else "instruction")
        except FileSkipped as exc:
            return exc.reason
        return data, text

    def read(self, entry: TreeEntry, kind: FileKind) -> tuple[bytes, str] | SkipReason:
        """The bytes and their decoded text, or the reason the file is skipped."""
        checked = self._check(entry, kind)
        if isinstance(checked, str):
            return checked
        oid, limit, _size = checked
        try:
            data = self._git.blob(oid, limit)
        except FileSkipped as exc:
            return exc.reason
        return self._decode(data, kind)

    def read_many(
        self, items: Sequence[tuple[TreeEntry, FileKind]]
    ) -> Iterator[tuple[bytes, str] | SkipReason]:
        """Yield results in order, reading blobs in bounded, deduplicated batches.

        ``GitReader.blob_many`` is optional; other ``TreeReader`` implementations keep
        the per-blob ``read`` path with identical skip reasons and error behavior. With
        a batch reader, at most :data:`_READ_BATCH_ITEMS` requests and
        :data:`_READ_BATCH_BYTES` declared bytes of distinct blobs are held at once.
        Identical (OID, limit, kind) entries in a batch share one request and one decoded
        result. Results are yielded lazily, so decoded text is released as the caller
        consumes each file instead of being retained for the whole tree.
        """
        if not items:
            return
        batch = getattr(self._git, "blob_many", None)
        if not callable(batch):
            for entry, kind in items:
                yield self.read(entry, kind)
            return
        pending: list[tuple[str, int, FileKind]] = []
        pending_keys: set[tuple[str, int, FileKind]] = set()
        pending_bytes = 0

        def emit(
            group: list[tuple[str, int, FileKind]],
        ) -> Iterator[tuple[bytes, str] | SkipReason]:
            unique: list[tuple[str, int]] = []
            kinds: list[FileKind] = []
            index_by_key: dict[tuple[str, int, FileKind], int] = {}
            item_index: list[int] = []
            for key in group:
                index = index_by_key.get(key)
                if index is None:
                    index = len(unique)
                    index_by_key[key] = index
                    unique.append((key[0], key[1]))
                    kinds.append(key[2])
                item_index.append(index)
            counts = [0] * len(unique)
            for index in item_index:
                counts[index] += 1
            read = batch(unique)
            if len(read) != len(unique):
                raise ComponentError("gitread", "unexpected git output")

            def decode_one(index: int) -> tuple[bytes, str] | SkipReason:
                data = read[index]
                if data is None:
                    return "size limit"
                return self._decode(data, kinds[index])

            cached: list[tuple[bytes, str] | SkipReason | None] = [None] * len(unique)
            for index in item_index:
                if counts[index] == 1:
                    yield decode_one(index)
                    continue
                outcome = cached[index]
                if outcome is None:
                    outcome = decode_one(index)
                    cached[index] = outcome
                yield outcome

        for entry, kind in items:
            checked = self._check(entry, kind)
            if isinstance(checked, str):
                if pending:
                    yield from emit(pending)
                    pending = []
                    pending_keys = set()
                    pending_bytes = 0
                yield checked
                continue
            oid, limit, size = checked
            key = (oid, limit, kind)
            weight = max(size, 0)
            if pending and (
                len(pending) >= _READ_BATCH_ITEMS
                or (
                    key not in pending_keys
                    and (
                        len(pending_keys) >= _READ_BATCH_ITEMS
                        or pending_bytes + weight > _READ_BATCH_BYTES
                    )
                )
            ):
                yield from emit(pending)
                pending = []
                pending_keys = set()
                pending_bytes = 0
            if key not in pending_keys:
                pending_keys.add(key)
                pending_bytes += weight
            pending.append(key)
        if pending:
            yield from emit(pending)


def discover_tree(
    phase: BasePhaseDone,
    git: TreeReader,
    sha: str,
    *,
    excludes: Sequence[str] = DEFAULT_EXCLUDES,
    paths: Sequence[str] | None = None,
    max_file_bytes: int | None = None,
) -> Discovery:
    """List instruction files, Python files and manifests in scope at commit ``sha``.

    ``phase`` is the SR-015 token: the base config load has already run (I-13 C4 rulings).

    * ``excludes`` is the effective glob set (``Policy.excludes``). The hard ``.git/`` and
      ``node_modules/`` exclusions (any component, I-5) and the two content rules, a
      folder holding ``pyvenv.cfg`` and the generated-file header, always apply and are
      silent: an excluded file is not a ``SkippedFile``. The header check needs the
      decoded blob, so C4 reads each ``.py`` file (up to the size limit, 1 MiB) and
      inspects its first 5 lines.
    * ``paths`` (``Policy.paths``; ``None`` or empty means auto-detect, AC-F9.2) names the
      only instruction files. An entry that matches an S6 pattern keeps its scope, any
      other scopes to the whole repo (A-6). Named files are not subject to ``excludes``;
      one that is hard-excluded, or missing from the tree (SC-2.54), is dropped with a
      note, not a ``SkippedFile``, and a missing one never falls back to auto-detection.
    * A ``.py`` file or a package-manager manifest (A-4) is kept only if some kept
      instruction file's scope contains it. A manifest belongs to its folder, the
      same as a ``.py`` file. ``setup.py`` / ``setup.cfg`` are stored as text only.
    * At most ``MAX_INSTRUCTION_FILES`` and ``MAX_PY_FILES`` files are read, first by path
      bytes (A-5), so the kept set is never larger; the rest are ``"cap exceeded"`` and are
      never read. A file dropped after its read, such as a generated one, still used a slot.
    * A file whose folder is deeper than ``safefs.WALK_MAX_DEPTH`` components (so a path of
      more than ``WALK_MAX_DEPTH + 1`` components), the scan-mode walker's rule, is never
      read or fully matched (SR M-50-1). It is ``"walk limit"`` only if it would otherwise
      be analyzed (I-13 ruling 6): an instruction-file pattern, a ``.py`` in scope, or a
      manifest name in scope, that the excludes do not drop, judged on its first
      ``WALK_MAX_DEPTH + 1`` levels. A named
      ``paths`` entry in the tree is ``"walk limit"``; a missing one is "not found".
    * Symlinks, special files and bad names are reported only when the file would
      otherwise be analyzed (I-13 ruling 6).
    """
    if not isinstance(phase, BasePhaseDone):
        raise TypeError("discover_tree needs the BasePhaseDone token as its first argument")
    reader = _Reader(git, max_file_bytes)
    skipped: list[SkippedFile] = []
    notes: list[str] = []
    # The walker's rule (T-010b): a folder is entered if it is at most WALK_MAX_DEPTH
    # components deep, so a file path may have WALK_MAX_DEPTH + 1 components. Read per call.
    max_folder_depth = safefs.WALK_MAX_DEPTH
    skip_paths: set[str] = set()

    def skip(path: str, reason: SkipReason) -> None:
        # setup.py is both a manifest and a .py file (I-9, D-TL-65 #5): record one skip.
        if path in skip_paths:
            return
        skip_paths.add(path)
        skipped.append(SkippedFile(path, reason))

    # Deeper paths are set aside before any matching (SR M-50-1) and never read.
    listed: list[TreeEntry] = []
    deep: list[str] = []
    for entry in git.tree(sha):
        if entry[0] == "160000" or has_hard_excluded_component(entry[3]):
            continue
        if entry[3].count("/") > max_folder_depth:
            deep.append(entry[3])
        else:
            listed.append(entry)
    deep_set = frozenset(deep)
    live = sorted(listed, key=lambda e: _sort_key(e[3]))
    by_path = {e[3]: e for e in live}
    excluded = GlobSet(excludes)
    venvs = _venv_roots(by_path)

    def deep_wanted(path: str) -> bool:
        """The exclusion test for a deep path, on its first levels only, never the whole path."""
        head = _head(path, max_folder_depth + 1)
        return not (_inside(f"{head}/_", venvs) or excluded.excludes(head, is_dir=True))

    def usable(path: str) -> bool:
        try:
            validate_relpath(path, origin="tree")
        except FileSkipped as exc:
            skip(escape_unsupported_path(path), exc.reason)
            return False
        return True

    named: dict[str, str] = {}  # path -> scope, for `paths` mode
    named_deep: set[str] = set()  # named entries already reported as "walk limit"
    if paths:
        for raw in dict.fromkeys(paths):
            try:
                rel = validate_relpath(raw, origin="input")
            except FileSkipped as exc:
                skip(escape_unsupported_path(raw), exc.reason)
                continue
            label = escape_unsupported_path(rel)
            if has_hard_excluded_component(rel):
                notes.append(AlwaysExcluded(label).note)
            elif rel in deep_set:
                skip(label, REASON_WALK_LIMIT)
                named_deep.add(rel)
            elif rel not in by_path:
                notes.append(f"`{label}` was not found")  # also for a missing deep entry
            else:
                scope = instruction_scope(rel)
                named.setdefault(rel, "" if scope is None else scope)

    def wanted(path: str) -> bool:
        return not (_inside(path, venvs) or excluded.excludes(path))

    instruction_candidates = (
        sorted(named, key=_sort_key)
        if paths
        else [p for p in by_path if instruction_scope(p) is not None and wanted(p)]
    )
    if not paths:  # I-13 ruling 6: only what would otherwise be analyzed is reported
        for path in deep:
            if instruction_scope(path) is not None and deep_wanted(path):
                skip(escape_unsupported_path(path), REASON_WALK_LIMIT)
    instructions: list[InstructionFile] = []
    instruction_reads: list[tuple[str, TreeEntry]] = []
    reads = 0  # the R2.6 cap bounds blob reads, so a file dropped later still uses a slot
    for path in instruction_candidates:
        if reads >= MAX_INSTRUCTION_FILES:
            skip(path, "cap exceeded")
        elif path in named or usable(path):
            reads += 1
            instruction_reads.append((path, by_path[path]))
    instruction_results = reader.read_many(
        [(entry, "instruction") for _path, entry in instruction_reads]
    )
    for (path, _entry), got in zip(instruction_reads, instruction_results, strict=True):
        if isinstance(got, tuple):
            scope = named[path] if path in named else instruction_scope(path) or ""
            instructions.append(InstructionFile(path, got[0], scope, path in named))
        else:
            skip(path, got)

    scopes = frozenset(f.scope_dir for f in instructions)
    for path in deep:
        if (
            path not in named_deep
            and _in_scope(path, scopes)
            and (path.endswith(".py") or is_manifest_name(path))
        ):
            if deep_wanted(path):
                skip(escape_unsupported_path(path), REASON_WALK_LIMIT)
    pys: list[PyFile] = []
    py_reads: list[tuple[str, TreeEntry]] = []
    reads = 0
    for path in by_path:
        if (
            not path.endswith(".py")
            or path in named
            or not _in_scope(path, scopes)
            or not wanted(path)
        ):
            continue
        if reads >= MAX_PY_FILES:
            skip(path, "cap exceeded")
        elif usable(path):
            reads += 1
            py_reads.append((path, by_path[path]))
    if py_reads:
        # Git blob IDs are content-addressed and immutable: read each distinct
        # (oid, limit) blob once and reuse its outcome for every path that points at
        # it. Kept bytes are retained by the PyFile objects anyway; dropped/skipped
        # blobs keep only a small reason or marker, never the data or decoded text.
        py_slots: list[tuple[str, int | SkipReason]] = []
        unique_py: list[tuple[TreeEntry, FileKind]] = []
        slot_by_key: dict[tuple[str, int], int] = {}
        for path, entry in py_reads:
            checked = reader.precheck(entry, "python")
            if isinstance(checked, str):
                py_slots.append((path, checked))
                continue
            oid, limit, _size = checked
            key = (oid, limit)
            slot_index = slot_by_key.get(key)
            if slot_index is None:
                slot_index = len(unique_py)
                slot_by_key[key] = slot_index
                unique_py.append((entry, "python"))
            py_slots.append((path, slot_index))
        py_outcomes: list[object] = [None] * len(unique_py)
        for index, got in enumerate(reader.read_many(unique_py)):
            if not isinstance(got, tuple):
                py_outcomes[index] = got
            elif is_generated(got[1]):
                py_outcomes[index] = _GENERATED
            else:
                py_outcomes[index] = got[0]
        for path, slot_ref in py_slots:
            if isinstance(slot_ref, str):
                skip(path, slot_ref)
                continue
            outcome = py_outcomes[slot_ref]
            if outcome is _GENERATED:
                continue
            if isinstance(outcome, str):
                skip(path, cast(SkipReason, outcome))
            elif isinstance(outcome, bytes):
                pys.append(PyFile(path, outcome))
            else:
                raise AssertionError("python blob read left an entry without an outcome")
    manifests, entry_points = _manifests(
        by_path, scopes, wanted, usable, reader, skip, frozenset(p.path for p in pys)
    )
    return Discovery(
        tuple(instructions),
        tuple(pys),
        tuple(manifests),
        entry_points,
        tuple(sorted(skipped, key=lambda s: _sort_key(s.path))),
        tuple(notes),
    )


def _manifests(
    by_path: dict[str, TreeEntry],
    scopes: frozenset[str],
    wanted: Callable[[str], bool],
    usable: Callable[[str], bool],
    reader: _Reader,
    skip: Callable[[str, SkipReason], None],
    py_paths: frozenset[str],
) -> tuple[list[ManifestFile], frozenset[str]]:
    """Kept manifests in path-byte order, plus console-script paths from well-formed TOML."""
    manifests: list[ManifestFile] = []
    points: set[str] = set()
    manifest_paths: list[str] = []
    for path in by_path:
        if not is_manifest_name(path) or not _in_scope(path, scopes) or not wanted(path):
            continue
        if not usable(path):
            continue
        manifest_paths.append(path)
    results = reader.read_many([(by_path[path], manifest_kind(path)) for path in manifest_paths])
    for path, got in zip(manifest_paths, results, strict=True):
        if not isinstance(got, tuple):
            skip(path, got)
            continue
        data, text = got
        if path.rsplit("/", 1)[-1] == "pyproject.toml":
            refs = scripts_from_toml(text)
            if refs is False:
                skip(path, REASON_MANIFEST_PARSE)
                continue
            points.update(entry_points_from_scripts(refs, py_paths, path))
        manifests.append(ManifestFile(path, data))
    return manifests, frozenset(points)
