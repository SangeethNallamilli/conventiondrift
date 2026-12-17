"""Equivalence tests for the optional C-API walker and the pure-Python fallback (CON-59).

The native extension only replaces generic traversal, dispatch and Site validation;
parsing stays in Python. Each comparison runs the same checkers through both backends
and requires identical outcomes and failure records.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path

import pytest
from checker_standins import (
    CallChecker,
    ContextChecker,
    FaultMode,
    FaultyChecker,
    NodeCounter,
)

from conventiondrift.checkers import registry, walk
from conventiondrift.checkers.base import Checker
from conventiondrift.checkers.walk import FileJob, FileOutcome, Walker
from conventiondrift.model import FileContext, RuleMatch, Site

PRINT = CallChecker("logging", frozenset({"print", "log"}))

SOURCES = [
    "import os\n\ndef f(a, b=1):\n    return [a + b for _ in range(3)]\n",
    "print(1)\nif __name__ == '__main__':\n    print(2)\n    log(3)\n",
    "async def f(x):\n    async for y in x:\n        await y\n",
    "class C:\n    def m(self, x: int) -> str:\n        return f'{x!r:>4}'\n",
    "try:\n    x = a % b\nexcept ValueError as exc:\n    raise RuntimeError() from exc\n",
    "match x:\n    case [1, 2]:\n        print(1)\n    case _:\n        pass\n",
    "x = lambda a: a + 1\ny = (i for i in range(3))\n",
    "a = 'hello %s' % name\nb = '{}'.format(x)\nc = b'%d' % n\n",
    "if __name__ == '__main__':\n    def nested():\n        print('inside')\n",
    "def broken(:\n",
]


def job(path: str, src: str | bytes, *, test: bool = False, script: bool = False) -> FileJob:
    data = src.encode() if isinstance(src, str) else src
    return FileJob(path, data, test, script)


def _outcomes(
    checkers: Sequence[Checker], jobs: list[FileJob], native: bool
) -> tuple[list[FileOutcome], dict[str, str]]:
    saved = walk._native_walk
    if not native:
        walk._native_walk = None
    try:
        walker = Walker(checkers)
        outcomes = [walker.walk(job) for job in jobs]
        return outcomes, dict(walker.failed)
    finally:
        walk._native_walk = saved


def test_python_fallback_branch_matches_ast_walk_without_extension(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Forcing the module reference to None selects the pure-Python path."""
    assert walk.NATIVE_WALK_AVAILABLE is True or walk._native_walk is None
    monkeypatch.setattr(walk, "_native_walk", None)
    checkers: list[Checker] = [PRINT, ContextChecker(), NodeCounter()]
    jobs = [job("src/a.py", SOURCES[0]), job("src/b.py", SOURCES[1]), job("src/c.py", SOURCES[9])]
    walker = Walker(checkers)
    outcomes = [walker.walk(item) for item in jobs]
    assert outcomes[0].skipped is None
    assert outcomes[0].nodes == sum(1 for _ in ast.walk(ast.parse(SOURCES[0])))
    assert dict(outcomes[1].sites)["type-hints"][0] == Site("src/b.py", 1, 0, "plain")
    assert outcomes[2].skipped == "syntax error"
    assert walker.failed == {}


@pytest.mark.parametrize("source", SOURCES)
def test_native_and_python_walkers_match_on_representative_sources(
    source: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkers: list[Checker] = [
        *[c for c in registry().values() if not c.experimental],
        ContextChecker(),
    ]
    jobs = [job("src/a.py", source, test=False, script=True)]
    py_outcomes, py_failed = _outcomes(checkers, jobs, native=False)
    nat_outcomes, nat_failed = _outcomes(checkers, jobs, native=True)
    assert nat_outcomes == py_outcomes
    assert nat_failed == py_failed
    if py_outcomes[0].skipped is None:
        expected_nodes = sum(1 for _ in ast.walk(ast.parse(source)))
        assert py_outcomes[0].nodes == expected_nodes


def test_native_and_python_agree_over_builtin_checkers_with_per_file_tables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checkers: list[Checker] = [PRINT, NodeCounter(), ContextChecker()]
    jobs = [
        job("tests/test_a.py", "print(1)\nif __name__ == '__main__':\n    print(2)\n", test=True),
        job("src/b.py", "def f():\n    return print(3)\n", script=True),
        job("src/c.py", "def (:\n"),
        job("src/d.py", b"x = 1\x00\n"),
    ]
    py_outcomes, py_failed = _outcomes(checkers, jobs, native=False)
    nat_outcomes, nat_failed = _outcomes(checkers, jobs, native=True)
    assert nat_outcomes == py_outcomes
    assert nat_failed == py_failed
    assert [o.skipped for o in nat_outcomes] == [None, None, "syntax error", "syntax error"]


@pytest.mark.parametrize(
    "mode",
    [
        "ast_handlers raises",
        "bad handler table",
        "handler raises",
        "iteration raises",
        "not a site",
        "wrong file",
        "unknown option",
        "bad position",
        "raises on one file",
        "system exit",
    ],
)
def test_native_and_python_isolate_every_checker_fault_mode(mode: FaultMode) -> None:
    checkers: list[Checker] = [FaultyChecker(mode), PRINT]
    jobs = [job("src/a.py", "print(1)\n"), job("src/poison.py", "print(2)\n")]
    py_outcomes, py_failed = _outcomes(checkers, jobs, native=False)
    nat_outcomes, nat_failed = _outcomes(checkers, jobs, native=True)
    assert nat_outcomes == py_outcomes
    assert nat_failed == py_failed
    assert set(py_failed) == {"exceptions"}
    assert [cid for cid, _ in nat_outcomes[-1].sites] == ["logging"]


def test_native_dispatches_base_class_handlers_and_duplicate_sites_like_python() -> None:
    class ExprChecker(NodeCounter):
        def ast_handlers(
            self,
        ) -> Mapping[type[ast.AST], Callable[[ast.AST, FileContext], Iterable[Site]]]:
            return {ast.expr: self._on_node}

        def _on_node(self, node: ast.AST, ctx: FileContext) -> list[Site]:
            return [Site(ctx.path, getattr(node, "lineno", 1), getattr(node, "col_offset", 0), "e")]

    jobs = [job("a.py", "a = b\nc = f'{a}'\n")]
    py_outcomes, _ = _outcomes([ExprChecker()], jobs, native=False)
    nat_outcomes, _ = _outcomes([ExprChecker()], jobs, native=True)
    assert nat_outcomes == py_outcomes


def test_native_accepts_large_positive_positions_and_rejects_negative() -> None:
    class BigSite(Checker):
        id = "logging"
        experimental = False
        inputs = frozenset({"python-ast"})
        options = frozenset({"print"})

        def __init__(self, site: Site) -> None:
            self.site = site

        def match_rule(self, normalized_text: str) -> RuleMatch | None:
            return None

        def ast_handlers(
            self,
        ) -> Mapping[type[ast.AST], Callable[[ast.AST, FileContext], Iterable[Site]]]:
            def handler(node: ast.AST, ctx: FileContext) -> Iterable[Site]:
                return [self.site] if isinstance(node, ast.Module) else []

            return {ast.Module: handler}

        def manifest_sites(self, files: Mapping[str, bytes]) -> Iterable[Site]:
            return ()

    for site, expected in [
        (Site("a.py", 1 << 100, 1 << 100, "print"), None),
        (Site("a.py", -(1 << 100), 0, "print"), "CheckerFault"),
        (Site("a.py", 1, -(1 << 100), "print"), "CheckerFault"),
    ]:
        checkers: list[Checker] = [BigSite(site)]
        nat_outcomes, nat_failed = _outcomes(checkers, [job("a.py", "x = 1\n")], native=True)
        py_outcomes, py_failed = _outcomes(checkers, [job("a.py", "x = 1\n")], native=False)
        assert nat_outcomes == py_outcomes
        assert nat_failed == py_failed
        assert nat_failed.get("logging") == expected


def test_walker_releases_tree_references() -> None:
    tree = ast.parse("print(1)\nx = [a + b for a, b in items]\n")
    expected = sum(1 for _ in ast.walk(tree))
    before = sys.getrefcount(tree)
    Walker([PRINT, NodeCounter()]).walk(job("a.py", b"ignored"))
    w = Walker([PRINT])
    w._renew()
    found: dict[str, set[Site]] = {cid: set() for cid in w._options}
    ctx = FileContext("a.py", False, False, ())
    if walk.NATIVE_WALK_AVAILABLE:
        from conventiondrift.model import Site as SiteType

        tables = tuple(
            (cid, table, w._options[cid], found[cid]) for cid, table in sorted(w._handlers.items())
        )
        nodes = walk._native_walk.walk(
            tree, ctx, "a.py", tables, w.failed, SiteType, ast.AST, ast.Name, w._name_fast
        )
    else:
        nodes = w._walk_python(tree, ctx, found, "a.py")
    assert nodes == expected
    assert sys.getrefcount(tree) == before


def test_missing_extension_import_falls_back_to_python_in_a_fresh_process() -> None:
    script = (
        "import sys\n"
        "class Block:\n"
        "    def find_spec(self, fullname, path, target=None):\n"
        "        if fullname == 'conventiondrift._native_walk':\n"
        "            raise ImportError('blocked for fallback test')\n"
        "sys.meta_path.insert(0, Block())\n"
        "from conventiondrift.checkers import walk\n"
        "assert walk.NATIVE_WALK_AVAILABLE is False\n"
        "from conventiondrift.checkers.walk import Walker, FileJob\n"
        "outcome = Walker([]).walk(FileJob('a.py', b'x = 1\\n', False, False))\n"
        "assert outcome.nodes == 5, outcome\n"
        "print('fallback-ok')\n"
    )
    root = Path(__file__).resolve().parents[2]
    proc = subprocess.run(  # noqa: S603 - fixed argv, our own interpreter
        [sys.executable, "-c", script],
        cwd=root,
        env={"PYTHONPATH": str(root / "src"), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "fallback-ok" in proc.stdout
