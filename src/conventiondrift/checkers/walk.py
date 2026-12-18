"""The shared AST walk for C7 (INTERFACES I-10, ADR-0003; DESIGN §5, §12 A-1).

Each Python file is parsed once with ``ast.parse`` and walked once. Every node
is handed to the handlers that the checkers registered for its type, so no
checker walks the tree itself. Repo code is only ever parsed, never imported
or run (SECURITY-RULES R1.2).

A parse failure skips the file with a reason (R2.4, AC-E.14). A checker that
fails, or that returns something that is not a valid ``Site`` for this file,
is a checker bug: it is recorded as failed and not called again, and the
caller drops that checker (I-11 C7, DESIGN §4). Other checkers carry on.
"""

import ast
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

from conventiondrift.checkers.base import Checker
from conventiondrift.errors import FileSkipped
from conventiondrift.model import FileContext, Site, SkipReason

_native_walk: Any = None
try:  # optional CPython C-API accelerator; the pure-Python walker below is the fallback
    from conventiondrift import _native_walk as _native_extension
except ImportError:  # pragma: no cover - exercised where the extension is not built
    pass
else:
    _native_walk = _native_extension

NATIVE_WALK_AVAILABLE = _native_walk is not None

_native_parse: Any = None
try:  # optional CPython C-API arena parser + built-in extractors (Slice 2B)
    from conventiondrift import _native_parse as _native_parse_extension
except ImportError:  # pragma: no cover - exercised where the extension is not built
    pass
else:
    _native_parse = _native_parse_extension

NATIVE_PARSE_AVAILABLE = _native_parse is not None

_NATIVE_PARSE_BITS: dict[str, int] = {
    "exceptions": 1 << 0,
    "http-client": 1 << 1,
    "logging": 1 << 2,
    "money": 1 << 3,
    "string-format": 1 << 4,
    "test-framework": 1 << 5,
    "type-hints": 1 << 6,
}
_NATIVE_PARSE_IDS: tuple[str, ...] = (
    "exceptions",
    "http-client",
    "logging",
    "money",
    "string-format",
    "test-framework",
    "type-hints",
)

Handler = Callable[[ast.AST, FileContext], Iterable[Site]]

PARSE_SKIP_REASONS: tuple[tuple[type[BaseException], SkipReason], ...] = (
    (SyntaxError, "syntax error"),
    (RecursionError, "cap exceeded"),
    (UnicodeDecodeError, "not decodable"),
    (ValueError, "syntax error"),
)
"""What ``ast.parse`` may raise on hostile input, and the skip reason for each (R2.4).

Checked in order, so ``UnicodeDecodeError`` is matched before its base
``ValueError``. ``SyntaxError`` covers ``IndentationError`` and "too many nested
parentheses"; every ``SyntaxError`` is ``"syntax error"`` in v1, and
``"syntax newer than analyzer"`` is reserved and never emitted (I-13 C7
ruling 1). A ``RecursionError`` is ``"cap exceeded"`` (ruling 2). A
``MemoryError`` is not in this table: it propagates and becomes
``ComponentError("checkers")`` at the pool.
"""

SiteDefect = Literal["not a site", "wrong file", "unknown option", "bad position"]
"""Ways a value returned by a checker can fail to be a valid ``Site`` for its file."""

TEST_DIRS = frozenset({"tests", "test"})
"""Folder names that make a file a test file at any depth (DESIGN §10 B2)."""


def parse(data: bytes) -> ast.Module:
    """Parse one file's bytes, or raise ``FileSkipped`` with the reason (R1.2, R2.4).

    The bytes go to ``ast.parse`` as they are, so a PEP 263 coding cookie and a
    UTF-8 BOM are honoured exactly as Python would.
    """
    try:
        return ast.parse(data)
    except BaseException as exc:
        for kind, reason in PARSE_SKIP_REASONS:
            if isinstance(exc, kind):
                raise FileSkipped(reason) from None
        raise


def is_test_file(path: str) -> bool:
    """DESIGN §10 B2 "is-test-file", matched at any depth and case-sensitively.

    The patterns are ``**/tests/**``, ``**/test/**``, ``**/test_*.py``,
    ``**/*_test.py`` and ``**/conftest.py``.
    """
    *dirs, name = path.split("/")
    if TEST_DIRS.intersection(dirs):
        return True
    if name == "conftest.py":
        return True
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def _is_main_guard(test: ast.expr) -> bool:
    if not (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], ast.Eq)
        and len(test.comparators) == 1
    ):
        return False
    pair = (test.left, test.comparators[0])

    def is_name(node: ast.expr) -> bool:
        return isinstance(node, ast.Name) and node.id == "__name__"

    def is_main(node: ast.expr) -> bool:
        return isinstance(node, ast.Constant) and node.value == "__main__"

    return (is_name(pair[0]) and is_main(pair[1])) or (is_main(pair[0]) and is_name(pair[1]))


def _leaf_ast_types() -> frozenset[type[ast.AST]]:
    """Concrete AST node types that never carry child nodes during a walk."""
    roots: tuple[type[ast.AST], ...] = (
        ast.Constant,
        ast.Pass,
        ast.Break,
        ast.Continue,
        ast.expr_context,
        ast.operator,
        ast.unaryop,
        ast.boolop,
        ast.cmpop,
    )
    out: set[type[ast.AST]] = set()
    pending: list[type[ast.AST]] = list(roots)
    while pending:
        kind = pending.pop()
        if kind in out:
            continue
        out.add(kind)
        pending.extend(kind.__subclasses__())
    return frozenset(out)


_LEAF_AST_TYPES = _leaf_ast_types()
_EXPR_CONTEXT_TYPES = frozenset(k for k in _LEAF_AST_TYPES if issubclass(k, ast.expr_context))

_SKIP_NESTING = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
"""A ``__main__`` guard nested in one of these does not count (I-13 C7 ruling 6)."""


def _statement_blocks(node: ast.AST) -> tuple[list[ast.stmt], ...]:
    """Statement lists on ``node``, in source order; expressions are not walked.

    Walking only statement lists means a ``lambda`` in a test or iterator is
    never entered, which is what ruling 6 requires.
    """
    if isinstance(node, ast.If):
        return (node.body, node.orelse)
    if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
        return (node.body, node.orelse)
    if isinstance(node, (ast.With, ast.AsyncWith)):
        return (node.body,)
    if isinstance(node, (ast.Try, ast.TryStar)):
        return (node.body, *(h.body for h in node.handlers), node.orelse, node.finalbody)
    if isinstance(node, ast.Match):
        return tuple(c.body for c in node.cases)
    return ()


def main_guard_spans(tree: ast.Module) -> tuple[tuple[int, int], ...]:
    """(first, last) lines of the body of each counted ``if __name__ == "__main__":``.

    A guard counts unless it is nested inside a ``def``, ``async def``,
    ``class`` or ``lambda``. Guards inside module-level ``try``, ``with``,
    ``if`` or ``else`` (and other compound statements) count. Both operand
    orders are accepted. Only the body is in the span: an ``else`` branch
    runs on import too, but is still searched for nested guards. Spans are
    in file order (I-13 C7 ruling 6).
    """
    spans: list[tuple[int, int]] = []
    stack: list[ast.stmt] = list(reversed(tree.body))
    while stack:
        stmt = stack.pop()
        if isinstance(stmt, _SKIP_NESTING):
            continue
        if isinstance(stmt, ast.If) and _is_main_guard(stmt.test):
            first, last = stmt.body[0], stmt.body[-1]
            spans.append((first.lineno, last.end_lineno or last.lineno))
        for block in reversed(_statement_blocks(stmt)):
            stack.extend(reversed(block))
    return tuple(spans)


def file_context(
    path: str, tree: ast.Module, *, is_test_file: bool, is_script: bool
) -> FileContext:
    """The I-13 ``FileContext`` for one Python file (C7 ruling 3).

    C7 exposes this builder; T-028 compares base and head contexts and adds
    every ``.py`` whose context differs to the reparse set (ADR-0004
    Amendment 1).
    """
    return FileContext(
        path=path,
        is_test_file=is_test_file,
        is_script=is_script,
        main_guard_spans=main_guard_spans(tree),
    )


def in_main_guard(ctx: FileContext, line: int) -> bool:
    """Whether ``line`` is inside one of the file's ``__main__`` guard bodies."""
    return any(first <= line <= last for first, last in ctx.main_guard_spans)


def site_defect(value: object, files: frozenset[str], options: frozenset[str]) -> SiteDefect | None:
    """Why ``value`` isn't a valid site in one of ``files`` under ``options``, or None if it is."""
    if not isinstance(value, Site):
        return "not a site"
    if value.file not in files:
        return "wrong file"
    if value.option not in options:
        return "unknown option"
    if type(value.line) is not int or type(value.col) is not int or value.line < 1 or value.col < 0:
        return "bad position"
    return None


class CheckerFault(Exception):
    """A checker broke the I-10 contract; the message is fixed and never quotes input."""


@dataclass(frozen=True, slots=True)
class FileJob:
    """One file to analyze, with the scope flags the main process worked out (I-13 Q10)."""

    path: str
    data: bytes
    is_test_file: bool
    is_script: bool


@dataclass(frozen=True, slots=True)
class FileOutcome:
    """What the walk found in one file.

    ``sites`` holds one ``(checker id, sites)`` pair per checker still healthy
    after this file, in sorted id order, with each site list sorted and unique.
    """

    path: str
    skipped: SkipReason | None
    sites: tuple[tuple[str, tuple[Site, ...]], ...]
    nodes: int


WireSiteRow = tuple[int, int, str]
"""One site row on the compact worker wire: (line, col, option); file comes from the file."""
FileOutcomeWire = tuple[
    str, SkipReason | None, int, tuple[tuple[str, tuple[WireSiteRow, ...]], ...]
]
"""A ``FileOutcome`` with primitive site rows instead of ``Site`` objects.

``Site`` is a frozen slotted dataclass, so pickling millions of them from pool workers
dominated C7 (about 35 MB and 3.2 s of parent unpickling on E.12). The wire keeps the
exact same values in plain tuples; the parent rebuilds the ``Site`` objects once.
"""

NativeRaw = tuple[int, tuple[tuple[str, tuple[WireSiteRow, ...]] | None, ...]]


def site_key(site: Site) -> tuple[str, int, int, str]:
    """The I-9 site order: (file, line, col, option)."""
    return (site.file, site.line, site.col, site.option)


def collect(values: Iterable[object], files: frozenset[str], options: frozenset[str]) -> list[Site]:
    """Validate a checker's returned values; raise ``CheckerFault`` on the first bad one."""
    sites: list[Site] = []
    for value in values:
        defect = site_defect(value, files, options)
        if defect is not None or not isinstance(value, Site):
            raise CheckerFault(defect or "not a site")
        sites.append(value)
    return sites


def native_parse_checker_mask(checkers: Sequence[Checker]) -> int | None:
    """The native-parser checker mask, or None when the Python path must run.

    Exact built-in checker identities with their built-in options are required.
    A custom checker, fault-injection/standin wrapper, unsupported id, changed
    options or a manifest-only checker cannot certify extraction semantics, so
    the caller keeps ``ast.parse`` + the Python native/AST walker.
    """
    from conventiondrift.checkers import REGISTRY

    builtins = {checker.id: checker for checker in REGISTRY}
    mask = 0
    for checker in checkers:
        if "python-ast" not in checker.inputs:
            continue
        cid = checker.id
        bit = _NATIVE_PARSE_BITS.get(cid)
        builtin = builtins.get(cid)
        if (
            bit is None
            or builtin is None
            or checker is not builtin
            or type(checker) is not type(builtin)
            or checker.options != builtin.options
        ):
            return None
        mask |= bit
    return mask


class Walker:
    """One shared walk for a fixed set of checkers (ADR-0003).

    It asks each checker with the ``python-ast`` input for its handlers once.
    ``failed`` maps a checker id to the exception class name of its first
    failure; a failed checker is never called again by this walker. When every
    enabled AST checker is an exact built-in identity with built-in options, an
    available Slice 2B native parser may parse/extract the file; any
    uncertified source returns None and uses the existing parse/walk path.
    """

    def __init__(self, checkers: Sequence[Checker]) -> None:
        self.failed: dict[str, str] = {}
        self._checkers = sorted(checkers, key=lambda c: c.id)
        self._handlers: dict[str, Mapping[type[ast.AST], Handler]] = {}
        self._options: dict[str, frozenset[str]] = {}
        self._dispatch: dict[type[ast.AST], list[tuple[str, Handler]]] = {}
        self._name_fast = False
        self._fresh = True
        for checker in self._checkers:
            if "python-ast" not in checker.inputs:
                continue
            self._options[checker.id] = checker.options
            self._load(checker)
        self._native_mask = (
            native_parse_checker_mask(self._checkers) if _native_parse is not None else None
        )

    def _load(self, checker: Checker) -> None:
        """Ask ``checker`` for a new handler table; a failure marks it failed."""
        try:
            handlers = checker.ast_handlers()
            if not isinstance(handlers, Mapping) or not all(
                isinstance(k, type) and issubclass(k, ast.AST) and callable(v)
                for k, v in handlers.items()
            ):
                raise CheckerFault("bad handler table")
            self._handlers[checker.id] = dict(handlers)
        except KeyboardInterrupt:
            raise
        except BaseException as exc:  # noqa: BLE001 -- I-11: a failing checker is isolated
            self.failed[checker.id] = type(exc).__name__

    def _renew(self) -> None:
        """New handler tables for the next file (I-10, "Per-file handler state").

        The tables made when the walker was built serve the first file. After that every
        file gets new ones and the old ones are dropped, so memory that a checker's
        handlers keep for one file's tree never reaches the next.
        """
        if self._fresh:
            self._fresh = False
        else:
            self._dispatch.clear()
            for checker in self._checkers:
                if checker.id in self._options and checker.id not in self.failed:
                    self._load(checker)
        self._name_fast = (
            not self._handlers_for(ast.Name)
            and not any(self._handlers_for(t) for t in _EXPR_CONTEXT_TYPES)
            and ast.Name._fields == ("id", "ctx")
        )

    @property
    def ast_checker_ids(self) -> tuple[str, ...]:
        """Ids of the checkers this walker runs on Python files, sorted."""
        return tuple(sorted(self._options))

    def _handlers_for(self, kind: type[ast.AST]) -> list[tuple[str, Handler]]:
        found = self._dispatch.get(kind)
        if found is None:
            mro = kind.__mro__
            found = [
                (cid, table[key])
                for cid, table in sorted(self._handlers.items())
                for key in table
                if key in mro
            ]
            self._dispatch[kind] = found
        return found

    @property
    def native_parse_eligible(self) -> bool:
        """Whether this walker may use the optional Slice 2B native parser."""
        return _native_parse is not None and self._native_mask is not None and not self.failed

    def _native_raw(self, job: FileJob) -> NativeRaw | None:
        native = _native_parse
        if self.native_parse_eligible and native is not None and self._native_mask is not None:
            return cast(
                NativeRaw | None,
                native.analyze(job.data, job.is_test_file, job.is_script, self._native_mask),
            )
        return None

    def _native_wire(self, path: str, raw: NativeRaw) -> FileOutcomeWire:
        """Turn native ``(nodes, entries)`` into the compact primitive wire shape."""
        nodes, entries = raw
        by_id = dict(zip(_NATIVE_PARSE_IDS, entries, strict=True))
        rows: list[tuple[str, tuple[WireSiteRow, ...]]] = []
        for cid in sorted(self._options):
            if cid in self.failed:
                continue
            entry = by_id.get(cid)
            site_rows = () if entry is None else tuple(sorted(set(entry[1])))
            rows.append((cid, site_rows))
        return (path, None, nodes, tuple(rows))

    def _native_walk_outcome(self, path: str, raw: NativeRaw) -> FileOutcome:
        """Turn native ``(nodes, entries)`` into the exact ``FileOutcome`` shape."""
        _, skipped, nodes, wire_sites = self._native_wire(path, raw)
        sites = tuple(
            (cid, tuple(Site(path, line, col, option) for line, col, option in rows))
            for cid, rows in wire_sites
        )
        return FileOutcome(path, skipped, sites, nodes)

    def walk(self, job: FileJob) -> FileOutcome:
        """Parse ``job`` once, walk it once, and gather each healthy checker's sites."""
        self._renew()
        raw = self._native_raw(job)
        if raw is not None:
            return self._native_walk_outcome(job.path, raw)
        return self._walk_python_file(job)

    def walk_wire(self, job: FileJob) -> FileOutcomeWire:
        """Like :meth:`walk`, but with primitive rows for the pool's compact transport."""
        self._renew()
        raw = self._native_raw(job)
        if raw is not None:
            return self._native_wire(job.path, raw)
        outcome = self._walk_python_file(job)
        return (
            outcome.path,
            outcome.skipped,
            outcome.nodes,
            tuple(
                (cid, tuple((site.line, site.col, site.option) for site in sites))
                for cid, sites in outcome.sites
            ),
        )

    def _walk_python_file(self, job: FileJob) -> FileOutcome:
        try:
            tree = parse(job.data)
        except FileSkipped as skip:
            return FileOutcome(job.path, skip.reason, (), 0)
        found: dict[str, set[Site]] = {cid: set() for cid in self._options}
        nodes = 0
        try:
            ctx = file_context(
                job.path, tree, is_test_file=job.is_test_file, is_script=job.is_script
            )
            if _native_walk is not None:
                checkers_table = tuple(
                    (cid, table, self._options[cid], found[cid])
                    for cid, table in sorted(self._handlers.items())
                )
                nodes = _native_walk.walk(
                    tree,
                    ctx,
                    job.path,
                    checkers_table,
                    self.failed,
                    Site,
                    ast.AST,
                    ast.Name,
                    self._name_fast,
                )
            else:
                nodes = self._walk_python(tree, ctx, found, job.path)
        except RecursionError:
            # From the walk itself, not from a checker (those are isolated above).
            return FileOutcome(job.path, "cap exceeded", (), 0)
        sites = tuple(
            (cid, tuple(sorted(found[cid], key=site_key)))
            for cid in sorted(found)
            if cid not in self.failed
        )
        return FileOutcome(job.path, None, sites, nodes)

    def _walk_python(
        self,
        tree: ast.Module,
        ctx: FileContext,
        found: dict[str, set[Site]],
        path: str,
    ) -> int:
        """Pure-Python pre-order walk over one parsed tree (the fallback path)."""
        nodes = 0
        files = frozenset((path,))
        # An explicit stack, not recursion: hostile nesting can't overflow the walk (SEC-T09).
        # Local bindings keep the per-node cost low: B10k has ~37 million AST nodes.
        stack: list[ast.AST] = [tree]
        pop = stack.pop
        append_node = stack.append
        handlers_for = self._handlers_for
        failed = self.failed
        options = self._options
        leaf_types = _LEAF_AST_TYPES
        info_cache: dict[
            type[ast.AST], tuple[list[tuple[str, Handler]], tuple[str, ...] | None]
        ] = {}
        info_get = info_cache.get
        shortcuts: dict[type[ast.AST], int] = {}
        shortcuts_get = shortcuts.get
        name_fast = self._name_fast
        ast_type = ast.AST
        site_type = Site
        int_type = int
        while stack:
            node = pop()
            nodes += 1
            kind = type(node)
            info = info_get(kind)
            if info is None:
                info = (handlers_for(kind), tuple(reversed(node._fields)))
                info_cache[kind] = info
            handlers, node_fields = info
            if handlers:
                for cid, handler in handlers:
                    if cid in failed:
                        continue
                    try:
                        opts = options[cid]
                        target = found[cid]
                        for site_value in handler(node, ctx):
                            if not isinstance(site_value, site_type):
                                raise CheckerFault("not a site")
                            if site_value.file not in files:
                                raise CheckerFault("wrong file")
                            if site_value.option not in opts:
                                raise CheckerFault("unknown option")
                            if (
                                type(site_value.line) is not int_type
                                or type(site_value.col) is not int_type
                                or site_value.line < 1
                                or site_value.col < 0
                            ):
                                raise CheckerFault("bad position")
                            target.add(site_value)
                    except KeyboardInterrupt:
                        raise
                    except BaseException as exc:  # noqa: BLE001 -- I-11: failing checker isolated
                        failed[cid] = type(exc).__name__
            if node_fields is None:
                continue
            for field_name in node_fields:
                field_value = getattr(node, field_name, None)
                if type(field_value) is list:
                    for child in reversed(field_value):
                        if not isinstance(child, ast_type):
                            continue
                        child_kind = type(child)
                        shortcut = shortcuts_get(child_kind)
                        if shortcut is None:
                            if child_kind is ast.Name and name_fast:
                                shortcut = 2
                            elif child_kind in leaf_types:
                                shortcut = 0 if handlers_for(child_kind) else 1
                            else:
                                shortcut = 0
                            shortcuts[child_kind] = shortcut
                        if shortcut:
                            nodes += shortcut
                        else:
                            append_node(child)
                elif isinstance(field_value, ast_type):
                    child_kind = type(field_value)
                    shortcut = shortcuts_get(child_kind)
                    if shortcut is None:
                        if child_kind is ast.Name and name_fast:
                            shortcut = 2
                        elif child_kind in leaf_types:
                            shortcut = 0 if handlers_for(child_kind) else 1
                        else:
                            shortcut = 0
                        shortcuts[child_kind] = shortcut
                    if shortcut:
                        nodes += shortcut
                    else:
                        append_node(field_value)
        return nodes
