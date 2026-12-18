"""Differential, bypass, security and fallback tests for Slice 2B native parsing.

The optional ``_native_parse`` extension parses a certified ASCII Python subset into an
arena AST and runs the exact built-in extractors. These tests require native results to
be identical to the Python ``ast.parse`` + walker oracle, force the Python path for
custom/faulty checkers and uncertified syntax, and check hostile bytes never crash or
escape parsing into code execution.
"""

from __future__ import annotations

import ast
import random
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, cast

import pytest
from checker_standins import (
    CallChecker,
    ContextChecker,
    FaultyChecker,
    NodeCounter,
)
from hypothesis import given, settings
from hypothesis import strategies as st

from conventiondrift.checkers import REGISTRY, walk
from conventiondrift.checkers.base import Checker
from conventiondrift.checkers.walk import FileJob, FileOutcome, Walker, is_test_file
from conventiondrift.model import Site

BUILTINS: tuple[Checker, ...] = tuple(REGISTRY)
NATIVE_IDS = (
    "exceptions",
    "http-client",
    "logging",
    "money",
    "string-format",
    "test-framework",
    "type-hints",
)
needs_native = pytest.mark.skipif(
    not walk.NATIVE_PARSE_AVAILABLE, reason="optional _native_parse extension not built"
)

_RSS_HELPER = (
    "import sys\n"
    "if sys.platform == 'win32':\n"
    "    import ctypes\n"
    "    from ctypes import wintypes\n"
    "    class _PMC(ctypes.Structure):\n"
    "        _fields_ = [\n"
    "            ('cb', wintypes.DWORD),\n"
    "            ('PageFaultCount', wintypes.DWORD),\n"
    "            ('PeakWorkingSetSize', ctypes.c_size_t),\n"
    "            ('WorkingSetSize', ctypes.c_size_t),\n"
    "            ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),\n"
    "            ('QuotaPagedPoolUsage', ctypes.c_size_t),\n"
    "            ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),\n"
    "            ('QuotaNonPagedPoolUsage', ctypes.c_size_t),\n"
    "            ('PagefileUsage', ctypes.c_size_t),\n"
    "            ('PeakPagefileUsage', ctypes.c_size_t),\n"
    "        ]\n"
    "    _k32 = ctypes.windll.kernel32\n"
    "    _psapi = ctypes.windll.psapi\n"
    "    _k32.GetCurrentProcess.restype = wintypes.HANDLE\n"
    "    _psapi.GetProcessMemoryInfo.argtypes = [\n"
    "        wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD\n"
    "    ]\n"
    "    _psapi.GetProcessMemoryInfo.restype = wintypes.BOOL\n"
    "    def rss():\n"
    "        counters = _PMC()\n"
    "        counters.cb = ctypes.sizeof(counters)\n"
    "        if not _psapi.GetProcessMemoryInfo(\n"
    "            _k32.GetCurrentProcess(), ctypes.byref(counters), counters.cb\n"
    "        ):\n"
    "            raise OSError('GetProcessMemoryInfo failed')\n"
    "        return counters.PeakWorkingSetSize\n"
    "else:\n"
    "    import resource\n"
    "    def rss():\n"
    "        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
    "        return value if sys.platform == 'darwin' else value * 1024\n"
)


def _run_script(root: Path, script: str) -> subprocess.CompletedProcess[str]:
    """Run a child script with file-backed output so Windows spawns no pipe reader threads."""
    with tempfile.TemporaryDirectory(prefix="cd-native-parse-") as tmp:
        stdout_path = Path(tmp) / "stdout"
        stderr_path = Path(tmp) / "stderr"
        with stdout_path.open("wb") as out, stderr_path.open("wb") as err:
            proc = subprocess.run(  # noqa: S603 - fixed argv, our own interpreter
                [sys.executable, "-c", script],
                cwd=root,
                env={"PYTHONPATH": str(root / "src"), "PATH": "/usr/bin:/bin"},
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                check=False,
            )
        return subprocess.CompletedProcess(
            proc.args,
            proc.returncode,
            stdout=stdout_path.read_text(encoding="utf-8", errors="replace"),
            stderr=stderr_path.read_text(encoding="utf-8", errors="replace"),
        )


def job(path: str, src: str | bytes, *, test: bool | None = None, script: bool = False) -> FileJob:
    data = src.encode() if isinstance(src, str) else src
    if test is None:
        test = is_test_file(path)
    return FileJob(path, data, test, script)


def _pure_outcomes(
    checkers: Sequence[Checker], jobs: Sequence[FileJob]
) -> tuple[list[FileOutcome], dict[str, str]]:
    saved = walk._native_parse
    walk._native_parse = None
    try:
        w = Walker(checkers)
        return [w.walk(item) for item in jobs], dict(w.failed)
    finally:
        walk._native_parse = saved


def _native_outcomes(
    checkers: Sequence[Checker], jobs: Sequence[FileJob]
) -> tuple[list[FileOutcome], dict[str, str]]:
    assert walk.NATIVE_PARSE_AVAILABLE
    w = Walker(checkers)
    assert w.native_parse_eligible
    return [w.walk(item) for item in jobs], dict(w.failed)


def _analyze(data: bytes, test: bool = False, script: bool = False, mask: int = 127) -> Any:
    assert walk._native_parse is not None
    return walk._native_parse.analyze(data, test, script, mask)


def _native_arrays(
    data: bytes, test: bool = False, script: bool = False
) -> tuple[int, dict[str, list[tuple[int, int, str]]]] | None:
    raw = _analyze(data, test, script)
    if raw is None:
        return None
    nodes, entries = raw
    sites: dict[str, list[tuple[int, int, str]]] = {}
    for cid, entry in zip(NATIVE_IDS, entries, strict=True):
        assert entry is None or entry[0] == cid
        sites[cid] = [] if entry is None else list(entry[1])
    return nodes, sites


CERTIFIED: list[tuple[str, str, bool]] = [
    (
        "src/a.py",
        "import logging\n"
        "logger = logging.getLogger(__name__)\n"
        "def compute(a: int, b: int = 2, /, c: str = 'x', *args, d: float, **kw) -> str:\n"
        "    if a > b:\n"
        "        logger.info(f'value {a}')\n"
        "        return '{}'.format(c)\n"
        "    return '%s' % c\n",
        False,
    ),
    (
        "src/a.py",
        "print(1)\n"
        "if __name__ == '__main__':\n"
        "    print(2)\n"
        '    if __name__ == "__main__":\n'
        "        log(3)\n"
        "else:\n"
        "    print(4)\n",
        False,
    ),
    (
        "src/a.py",
        "if '__main__' == __name__:\n"
        "    print(1)\n"
        "def f():\n"
        "    if __name__ == '__main__':\n"
        "        print(2)\n"
        "class C:\n"
        "    if __name__ == '__main__':\n"
        "        print(3)\n",
        False,
    ),
    (
        "src/a.py",
        "import requests\nimport httpx as hx\n"
        "from urllib import request\nfrom aiohttp import ClientSession as CS\n"
        "if flag:\n    import requests as r2\n"
        "try:\n    import httpx as h2\nexcept ImportError:\n    import requests as h2\n"
        "requests.get(url, timeout=5)\nrequests.Session()\nhx.AsyncClient()\n"
        "request.urlopen(u)\nCS()\nh2.post(u)\nrequests.codes.ok\n",
        False,
    ),
    (
        "src/a.py",
        "try:\n    work()\nexcept KeyError as exc:\n    raise RuntimeError() from exc\n"
        "except (BaseException, ValueError):\n    pass\nexcept builtins.Exception:\n    pass\n"
        "except Exception:\n    pass\nexcept:\n    pass\nelse:\n    ok()\nfinally:\n    done()\n",
        False,
    ),
    (
        "tests/test_mod.py",
        "import unittest\n"
        "class T(unittest.TestCase):\n    def test_x(self):\n        pass\n"
        "class A(TestCase):\n    pass\n"
        "class TestPlain(object):\n"
        "    def test_one(self):\n        pass\n"
        "    def helper(self):\n        pass\n"
        "def test_top() -> None:\n    assert 1 == 1\n"
        "async def test_async():\n    pass\n",
        False,
    ),
    (
        "tests/test_mod.py",
        "class TestNot(unittest.TestCase):\n    def test_method(self):\n        pass\n"
        "class TestChild(Thing):\n    def test_method(self):\n        pass\n"
        "if flag:\n    def test_nested():\n        pass\n",
        False,
    ),
    (
        "src/a.py",
        "price = 5\namount = 1.5\ntotal_cents = 3\ncost: int = 2\nsalary -= 1.5\n"
        "cost = -5\nfee = +1.25\nbalance = Decimal('1')\ntax = shop.Decimal(2)\n"
        "revenue = value_cents\ndiscount = obj.value_cents\nbool_value = True\n"
        "call(cost=1.5, amount=2)\ncall(**{'price': 1})\n",
        False,
    ),
    (
        "src/a.py",
        "class C(Base, metaclass=Meta):\n"
        "    def __init__(self, size: int) -> None:\n"
        "        self.size = size\n"
        "        self.price = 1.5\n"
        "    def grow(self, by: int) -> int:\n"
        "        self.size += by\n"
        "        return self.size\n",
        False,
    ),
    (
        "src/a.py",
        "def deco(fn):\n    return fn\n@deco\ndef f(x):\n    return x\nclass One:\n    pass\n",
        False,
    ),
    (
        "src/a.py",
        "async def f(x):\n"
        "    await x\n"
        "    async for y in x:\n"
        "        if y:\n            break\n"
        "    async with x as z:\n"
        "        pass\n"
        "    return f'{z}:{x}'\n",
        False,
    ),
    (
        "src/a.py",
        "values = [a + b for a, b in items if a]\n"
        "mapping = {k: v for k, v in items}\n"
        "unique = {x for x in items}\n"
        "gen = (i for i in range(3))\n"
        "slices = data[1:2:3] + data[:2] + data[::1] + data[1, 2]\n"
        "nested = ((a and b) or (c if d else e)) + (x < y < z)\n",
        False,
    ),
    (
        "src/a.py",
        "def f(a, b=1, *args, c, d=2, **kw):\n"
        "    x = a + b * 2 - 1 // 2 % 3 ** 2\n"
        "    y = {'a': 1, 'b': 2}\n"
        "    z = [1, *args, 3]\n"
        "    return call(a, b, key=1, *args, **kw)\n",
        False,
    ),
    (
        "src/a.py",
        "import logging\nlogger = logging.getLogger('x')\n"
        "def f():\n    logger.warning('w')\n    logging.getLogger('y').error('e')\n"
        "    self.logger.debug('d')\n    myLogger.info('i')\n    self.log.warn('w')\n"
        "    print('p')\n",
        False,
    ),
    ("src/a.py", "x = 1\n", True),
]


@needs_native
@pytest.mark.parametrize(("path", "source", "script"), CERTIFIED)
def test_native_parse_matches_python_oracle_on_certified_sources(
    path: str, source: str, script: bool
) -> None:
    data = source.encode()
    test = is_test_file(path)
    raw = _native_arrays(data, test, script)
    assert raw is not None, "certified source unexpectedly used fallback"
    nodes, arrays = raw
    py_out, _ = _pure_outcomes(BUILTINS, [job(path, data, test=test, script=script)])
    expected = py_out[0]
    assert expected.skipped is None
    assert nodes == expected.nodes == sum(1 for _ in ast.walk(ast.parse(data)))
    expected_sites: dict[str, list[tuple[int, int, str]]] = {cid: [] for cid in NATIVE_IDS}
    for cid, sites in expected.sites:
        expected_sites[cid] = [(s.line, s.col, s.option) for s in sites]
    for cid in NATIVE_IDS:
        assert sorted(set(arrays[cid])) == sorted(set(expected_sites[cid])), cid
    nat_out, nat_failed = _native_outcomes(BUILTINS, [job(path, data, test=test, script=script)])
    assert nat_failed == {}
    assert nat_out == py_out


@needs_native
def test_native_parse_preserves_configurable_script_and_test_context() -> None:
    source = b"print(1)\nclass T(unittest.TestCase):\n    pass\ndef test_a(): pass\n"
    cases = [
        job("tests/test_a.py", source, test=True, script=False),
        job("bin/tool.py", source, test=False, script=True),
        job("src/a.py", source, test=False, script=False),
    ]
    nat, _ = _native_outcomes(BUILTINS, cases)
    py, _ = _pure_outcomes(BUILTINS, cases)
    assert nat == py


@needs_native
def test_native_parse_extracts_only_requested_checker_mask() -> None:
    data = b"print(1)\n"
    raw = _analyze(data, False, False, 1 << 2)
    assert raw is not None
    nodes, entries = raw
    assert nodes == sum(1 for _ in ast.walk(ast.parse(data)))
    assert entries[2] == ("logging", ((1, 0, "print"),))
    assert all(entry is None for idx, entry in enumerate(entries) if idx != 2)


@needs_native
@pytest.mark.parametrize(
    "source",
    [
        b"match x:\n    case [1, 2]:\n        pass\n",
        b"try:\n    pass\nexcept* ValueError:\n    pass\n",
        b"x = lambda a: a + 1\n",
        b"def f():\n    yield 1\n",
        b"def f():\n    nonlocal x\n",
        b"(x := 1)\n",
        b"x = f'{a!r}'\n",
        b"x = f'{a:>4}'\n",
        b"x = f'{a=}'\n",
        b"x = 'line\\nnext'\n",
        b"def f[T](x: T) -> T:\n    return x\n",
        b"x = 1\x00\n",
        b"\xef\xbb\xbfx = 1\n",
        "x = 'caf\u00e9'\n".encode("utf-8"),
        "# coding: latin-1\nx = '\u00e9'\n".encode("latin-1"),
        b"def broken(:\n",
        b"if x:\npass\n",
        b"(" * 300 + b"1" + b")" * 300 + b"\n",
        b"a" + b".b" * 500 + b"\n",
        b"-" * 3000 + b"1\n",
        b"x = 0123\n",
        b"def f(a=1, b): pass\n",
    ],
)
def test_uncertified_and_hostile_sources_fall_back_with_exact_python_outcome(
    source: bytes,
) -> None:
    raw = _analyze(source)
    if raw is not None:
        # A future certified addition must still agree with Python, never accept invalid syntax.
        ast.parse(source)
    item = job("src/a.py", source)
    nat_out, nat_failed = _native_outcomes(BUILTINS, [item])
    py_out, py_failed = _pure_outcomes(BUILTINS, [item])
    assert nat_out == py_out and nat_failed == py_failed


@needs_native
def test_native_parse_returns_none_for_recursion_and_encoding_cases() -> None:
    assert _analyze(b"a" + b".b" * 500 + b"\n") is None
    assert _analyze(b"x = 1\x00\n") is None
    assert _analyze(b"\xef\xbb\xbfx = 1\n") is None
    assert _analyze(b"x = 'caf\xc3\xa9'\n") is None


@needs_native
def test_native_parse_called_and_python_parse_skipped_for_certified_builtins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[bytes] = []
    real_parse = walk.parse

    def spy_parse(data: bytes) -> ast.Module:
        calls.append(data)
        return real_parse(data)

    monkeypatch.setattr(walk, "parse", spy_parse)
    w = Walker(BUILTINS)
    assert w.native_parse_eligible
    outcome = w.walk(job("src/a.py", "print(1)\n"))
    assert calls == []
    assert dict(outcome.sites)["logging"] == (Site("src/a.py", 1, 0, "print"),)
    # Uncertified syntax falls through to the Python parser in the same walker.
    fallback = w.walk(job("src/b.py", "x = lambda a: a\n"))
    assert calls == [b"x = lambda a: a\n"]
    assert fallback.skipped is None


@needs_native
def test_native_parse_parse_failure_falls_back_to_exact_skip_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[bytes] = []
    real_parse = walk.parse

    def spy_parse(data: bytes) -> ast.Module:
        seen.append(data)
        return real_parse(data)

    monkeypatch.setattr(walk, "parse", spy_parse)
    outcome = Walker(BUILTINS).walk(job("src/bad.py", b"def broken(:\n"))
    assert seen == [b"def broken(:\n"]
    assert outcome.skipped == "syntax error" and outcome.nodes == 0


@needs_native
@pytest.mark.parametrize(
    "checker",
    [
        CallChecker("logging", frozenset({"print"})),
        NodeCounter(),
        ContextChecker(),
        FaultyChecker("handler raises"),
    ],
)
def test_custom_and_faulty_checkers_disable_native_parse(
    checker: Checker, monkeypatch: pytest.MonkeyPatch
) -> None:
    called: list[object] = []
    native = walk._native_parse
    assert native is not None

    class Spy:
        def analyze(self, *args: object) -> object:
            called.append(args)
            raise AssertionError("native parser must not run for non-built-in checkers")

    monkeypatch.setattr(walk, "_native_parse", Spy())
    w = Walker((checker,))
    assert not w.native_parse_eligible
    out = w.walk(job("a.py", "print(1)\n"))
    assert out.skipped is None
    assert called == []
    assert native is not None


@needs_native
def test_testkit_faulty_component_forces_python_path(monkeypatch: pytest.MonkeyPatch) -> None:
    from conventiondrift_testkit import FaultyComponent

    checkers = {"http-client": FaultyComponent(REGISTRY[1], fail_on={"ast_handlers"})}
    w = Walker(tuple(checkers.values()))
    assert not w.native_parse_eligible
    assert "http-client" in w.failed
    out = w.walk(job("a.py", "import requests\nrequests.get(u)\n"))
    assert out.skipped is None
    assert out.sites == ()


@needs_native
def test_copied_or_modified_builtin_checker_disables_native_parse() -> None:
    class Modified:
        id = "logging"
        experimental = False
        inputs = frozenset({"python-ast"})
        options = frozenset({"print", "logging", "extra"})

        def match_rule(self, text: str) -> None:
            return None

        def ast_handlers(self) -> dict[type[ast.AST], Callable[..., Any]]:
            return {}

        def manifest_sites(self, files: Any) -> tuple[()]:
            return ()

    assert not Walker(cast(Sequence[Checker], (Modified(),))).native_parse_eligible
    from types import SimpleNamespace

    copied = SimpleNamespace(
        id=REGISTRY[0].id,
        experimental=False,
        inputs=REGISTRY[0].inputs,
        options=REGISTRY[0].options,
        ast_handlers=REGISTRY[0].ast_handlers,
        manifest_sites=REGISTRY[0].manifest_sites,
    )
    assert not Walker(cast(Sequence[Checker], (copied,))).native_parse_eligible


@needs_native
def test_native_parse_never_executes_or_imports_analyzed_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "marker"
    marker_text = marker.as_posix()
    source = (
        f"import os\nos.system('touch {marker_text}')\n"
        f"__import__('pathlib').Path('{marker_text}').write_text('x')\n"
        f"raise SystemExit(1)\nprint('not executed')\n"
    ).encode()
    raw = _analyze(source)
    assert raw is not None
    assert not marker.exists()
    nat, _ = _native_outcomes(BUILTINS, [job("a.py", source)])
    py, _ = _pure_outcomes(BUILTINS, [job("a.py", source)])
    assert nat == py
    assert not marker.exists()


@needs_native
def test_native_parse_does_not_trigger_python_audit_events() -> None:
    """Observe real audit events in a child process: a permanent sys.addaudithook in
    the pytest process runs Python bytecode inside CPython's trace-install window
    (CON-78, tests/unit/test_paths.py), killing new threads under coverage on Windows."""
    root = Path(__file__).resolve().parents[2]
    script = (
        "import sys\n"
        "from conventiondrift.checkers import walk\n"
        "assert walk._native_parse is not None\n"
        "watched = {\n"
        "    'open', 'compile', 'exec', 'import', 'socket.connect',\n"
        "    'subprocess.Popen', 'os.system',\n"
        "}\n"
        "events = []\n"
        "def hook(event, args):\n"
        "    if event in watched:\n"
        "        events.append(event)\n"
        "sys.addaudithook(hook)\n"
        "source = b\"import os\\nprint(1)\\nx = '{}'.format(2)\\n\"\n"
        "raw = walk._native_parse.analyze(source, False, False, 127)\n"
        "assert raw is not None\n"
        "assert events == [], events\n"
        "print('audit-ok')\n"
    )
    proc = _run_script(root, script)
    assert proc.returncode == 0, proc.stderr
    assert "audit-ok" in proc.stdout


def test_native_parse_c_source_has_no_io_network_or_exec_includes() -> None:
    root = Path(__file__).resolve().parents[2]
    source = (root / "src" / "conventiondrift" / "_native_parse.c").read_text(encoding="utf-8")
    includes = {line.strip() for line in source.splitlines() if line.strip().startswith("#include")}
    assert includes == {
        "#include <Python.h>",
        "#include <stdint.h>",
        "#include <stdlib.h>",
        "#include <string.h>",
    }
    for forbidden in (
        "fopen(",
        "popen(",
        "system(",
        "socket(",
        "connect(",
        "dlopen(",
        "execve(",
        "getenv(",
    ):
        assert forbidden not in source, forbidden


def test_missing_native_parse_extension_falls_back_in_fresh_process() -> None:
    script = (
        "import sys\n"
        "class Block:\n"
        "    def find_spec(self, fullname, path, target=None):\n"
        "        if fullname in (\n"
        "            'conventiondrift._native_parse', 'conventiondrift._native_walk'\n"
        "        ):\n"
        "            raise ImportError('blocked for fallback test')\n"
        "sys.meta_path.insert(0, Block())\n"
        "from conventiondrift.checkers import walk, REGISTRY\n"
        "assert walk.NATIVE_WALK_AVAILABLE is False\n"
        "assert walk.NATIVE_PARSE_AVAILABLE is False\n"
        "from conventiondrift.checkers.walk import Walker, FileJob\n"
        "out = Walker(tuple(REGISTRY)).walk(FileJob('a.py', b'x = 1\\n', False, False))\n"
        "assert out.nodes == 5, out\n"
        "print('fallback-ok')\n"
    )
    root = Path(__file__).resolve().parents[2]
    proc = _run_script(root, script)
    assert proc.returncode == 0, proc.stderr
    assert "fallback-ok" in proc.stdout


@needs_native
def test_differential_over_eval_synthetic_fixture_python_files() -> None:
    root = Path(__file__).resolve().parents[2]
    paths = sorted((root / "eval" / "synthetic").rglob("*.py"))
    assert paths
    jobs = [job(p.relative_to(root).as_posix(), p.read_bytes()) for p in paths]
    nat, nat_failed = _native_outcomes(BUILTINS, jobs)
    py, py_failed = _pure_outcomes(BUILTINS, jobs)
    assert nat == py and nat_failed == py_failed


@needs_native
@settings(max_examples=60, deadline=None)
@given(
    name=st.sampled_from(["x", "value", "total", "result_1"]),
    number=st.integers(0, 999),
    use_guard=st.booleans(),
    is_test=st.booleans(),
    async_fn=st.booleans(),
)
def test_hypothesis_generated_valid_programs_match_python_oracle(
    name: str, number: int, use_guard: bool, is_test: bool, async_fn: bool
) -> None:
    path = "tests/test_gen.py" if is_test else "src/gen.py"
    kw = "async " if async_fn else ""
    await_line = "    await work\n" if async_fn else ""
    guard = f"if __name__ == '__main__':\n    print({number})\n" if use_guard else ""
    test_fn = "def test_case():\n    assert 1 == 1\n" if is_test else ""
    source = (
        f"import logging\nlogger = logging.getLogger(__name__)\n"
        f"{guard}"
        f"{kw}def compute({name}: int = {number}) -> int:\n"
        f"{await_line}"
        f"    total = {name} + {number}\n"
        f"    logger.info(f'value {{total}}')\n"
        f"    return total\n"
        f"{test_fn}"
    ).encode()
    raw = _native_arrays(source, test=is_test)
    assert raw is not None
    nodes, arrays = raw
    item = job(path, source, test=is_test)
    py, _ = _pure_outcomes(BUILTINS, [item])
    out = py[0]
    assert out.skipped is None
    assert nodes == out.nodes == sum(1 for _ in ast.walk(ast.parse(source)))
    expected_sites: dict[str, list[tuple[int, int, str]]] = {cid: [] for cid in NATIVE_IDS}
    for cid, sites in out.sites:
        expected_sites[cid] = [(s.line, s.col, s.option) for s in sites]
    for cid in NATIVE_IDS:
        assert sorted(set(arrays[cid])) == sorted(set(expected_sites[cid])), cid


TOKEN_PIECES = [
    b"def",
    b"class",
    b"if",
    b"else",
    b"elif",
    b"try",
    b"except",
    b"finally",
    b"for",
    b"in",
    b"while",
    b"with",
    b"as",
    b"import",
    b"from",
    b"return",
    b"print",
    b"requests",
    b"get",
    b"logging",
    b"logger",
    b"True",
    b"None",
    b"__name__",
    b"__main__",
    b"f'{x}'",
    b"'{}'.format(x)",
    b"'%s' % x",
    b"x",
    b"y",
    b"z",
    b"1",
    b"1.5",
    b"cost",
    b"price",
    b"total_cents",
    b"=",
    b":",
    b",",
    b";",
    b"(",
    b")",
    b"[",
    b"]",
    b"{",
    b"}",
    b".",
    b"+",
    b"-",
    b"*",
    b"/",
    b"%",
    b"**",
    b":=",
    b"->",
    b"!",
    b"==",
    b"<",
    b">",
    b"\n",
    b"    ",
    b"\t",
    b"#c\n",
    b"\\\n",
    b"'",
    b'"',
    b"\\",
    b"\x00",
    b"\xff",
    b"\xef\xbb\xbf",
    b"@",
    b"lambda",
    b"await",
    b"async",
    b"yield",
    b"nonlocal",
    b"global",
    b"break",
    b"continue",
    b"del",
    b"assert",
    b"raise",
]


@needs_native
@settings(max_examples=120, deadline=None)
@given(parts=st.lists(st.sampled_from(TOKEN_PIECES), min_size=0, max_size=24))
def test_hypothesis_token_soup_never_accepts_invalid_and_matches_oracle(
    parts: list[bytes],
) -> None:
    source = b" ".join(parts)
    res = _analyze(source)
    if res is not None:
        tree = ast.parse(source)  # must not accept invalid Python
        assert isinstance(tree, ast.Module)
        nodes, _entries = res
        assert nodes == sum(1 for _ in ast.walk(tree))
    item = job("src/fuzz.py", source)
    nat, nat_failed = _native_outcomes(BUILTINS, [item])
    py, py_failed = _pure_outcomes(BUILTINS, [item])
    assert nat == py and nat_failed == py_failed


@needs_native
def test_deterministic_hostile_byte_fuzz_matches_python_fallback() -> None:
    rng = random.Random(20261217)  # noqa: S311 - deterministic fuzz, not crypto
    seeds = [
        b"def f(x: int = 1) -> str:\n    return f'{x}'\n",
        b"try:\n    x = requests.get(u)\nexcept Exception:\n    raise\n",
        b"if __name__ == '__main__':\n    print(1)\n",
    ]
    corpus: list[bytes] = []
    for _ in range(180):
        n = rng.randrange(0, 80)
        corpus.append(bytes(rng.randrange(256) for _ in range(n)))
    for seed in seeds:
        for _ in range(25):
            mutated = bytearray(seed)
            for _ in range(rng.randrange(1, 5)):
                idx = rng.randrange(len(mutated))
                op = rng.randrange(3)
                if op == 0:
                    mutated[idx] = rng.randrange(256)
                elif op == 1:
                    mutated.insert(idx, rng.choice(TOKEN_PIECES)[0])
                else:
                    del mutated[idx]
            corpus.append(bytes(mutated))
    for index, data in enumerate(corpus):
        res = _analyze(data)
        if res is not None:
            ast.parse(data)
        item = job(f"src/fuzz_{index}.py", data)
        nat, nat_failed = _native_outcomes(BUILTINS, [item])
        py, py_failed = _pure_outcomes(BUILTINS, [item])
        assert nat == py and nat_failed == py_failed, index


@needs_native
def test_native_main_guard_spans_match_python_across_compound_statements() -> None:
    source = (
        b"print(0)\n"
        b"if '__main__' == __name__:\n"
        b"    for i in range(3):\n"
        b"        print(i)\n"
        b"try:\n"
        b"    pass\n"
        b"except Exception:\n"
        b"    if __name__ == '__main__':\n"
        b"        print(2)\n"
        b"with open('x') as f:\n"
        b"    if __name__ == '__main__':\n"
        b"        print(3)\n"
        b"while False:\n"
        b"    if __name__ == '__main__':\n"
        b"        print(4)\n"
    )
    assert _analyze(source, False, False) is not None
    nat, _ = _native_outcomes(BUILTINS, [job("src/a.py", source)])
    py, _ = _pure_outcomes(BUILTINS, [job("src/a.py", source)])
    assert nat == py
    assert dict(nat[0].sites)["logging"] == (Site("src/a.py", 1, 0, "print"),)


@needs_native
def test_native_type_hint_self_cls_and_kwonly_rules_match_python() -> None:
    source = (
        b"def f(self: T, x): pass\n"
        b"def g(cls: T, /, x): pass\n"
        b"def h(self: T, /, x: int): pass\n"
        b"def k(*, a: int=1, b=2, **kw): pass\n"
        b"async def a(*, x): pass\n"
    )
    raw = _native_arrays(source)
    assert raw is not None
    assert raw[1]["type-hints"] == [
        (1, 0, "unannotated"),
        (2, 0, "unannotated"),
        (3, 0, "annotated"),
        (4, 0, "annotated"),
        (5, 0, "unannotated"),
    ]
    nat, _ = _native_outcomes(BUILTINS, [job("src/a.py", source)])
    py, _ = _pure_outcomes(BUILTINS, [job("src/a.py", source)])
    assert nat == py


@needs_native
@pytest.mark.parametrize(
    "source",
    [
        b'x = (p for p in files if p.name == "x")\n',
        b'x = (p for p in files if p == "x")\n',
        b"x = (p for p in files if p and q)\n",
        b"x = (p for p in files if p is not None)\n",
        b"x = (p for p in files if p in q)\n",
        b"x = (p for p in files if p in a or b)\n",
        b"x = (p for p in files if not p)\n",
        b"x = (p for p in items if a < p <= b if p != 3)\n",
        b'x = [p for p in files if p.name == "x"]\n',
        b"x = {p for p in files if p is not None}\n",
        b"x = {k: v for k, v in items if k in allowed or v}\n",
    ],
)
def test_generator_and_comprehension_filters_match_python_oracle(source: bytes) -> None:
    raw = _native_arrays(source)
    assert raw is not None, "certified comprehension unexpectedly used fallback"
    nodes, _arrays = raw
    item = job("src/gen.py", source)
    py, _ = _pure_outcomes(BUILTINS, [item])
    assert py[0].skipped is None
    assert nodes == py[0].nodes == sum(1 for _ in ast.walk(ast.parse(source)))
    nat, _ = _native_outcomes(BUILTINS, [item])
    assert nat == py


@needs_native
def test_e2e_sandbox_egress_source_never_aborts_and_matches_python() -> None:
    root = Path(__file__).resolve().parents[2]
    path = root / "tests" / "e2e" / "test_sandbox_egress.py"
    data = path.read_bytes()
    assert b"for path in files if path.name ==" in data
    _analyze(data)  # must return a result or None, never abort
    item = job(path.relative_to(root).as_posix(), data)
    nat, nat_failed = _native_outcomes(BUILTINS, [item])
    py, py_failed = _pure_outcomes(BUILTINS, [item])
    assert nat == py and nat_failed == py_failed


@needs_native
@pytest.mark.parametrize(
    "source",
    [
        b"x = " + b"not " * 300000 + b"a\n",
        b"x = " + b"a+" * 350000 + b"a\n",
    ],
)
def test_hostile_deep_expression_returns_none_without_stack_overflow(source: bytes) -> None:
    assert len(source) < 4 * 1024 * 1024
    assert _analyze(source) is None


@needs_native
def test_malformed_fstring_tokenize_failure_does_not_leak_rss() -> None:
    root = Path(__file__).resolve().parents[2]
    script = (
        _RSS_HELPER + "from conventiondrift import _native_parse\n"
        "payload = b\"x = f'\" + b'a+' * 200_000 + b\"$}'\\n\"\n"
        "assert len(payload) < 4 * 1024 * 1024\n"
        "for _ in range(3):\n"
        "    assert _native_parse.analyze(payload, False, False, 127) is None\n"
        "before = rss()\n"
        "for _ in range(20):\n"
        "    assert _native_parse.analyze(payload, False, False, 127) is None\n"
        "after = rss()\n"
        "assert after - before < 32 * 1024 * 1024, (before, after)\n"
        "print('leak-ok')\n"
    )
    proc = _run_script(root, script)
    assert proc.returncode == 0, proc.stderr
    assert "leak-ok" in proc.stdout


@needs_native
@pytest.mark.parametrize(
    "source",
    [
        b"x = [p for p in a if p if]\n",
        b"x = (p for p in a if p if)\n",
        b"x = {p for p in a if p if}\n",
        b"x = {p: q for p, q in a if p if}\n",
        b"x = [p for p in a if p > 1 and q or r if]\n",
    ],
)
def test_malformed_comprehension_repeated_scans_do_not_leak_rss(source: bytes) -> None:
    root = Path(__file__).resolve().parents[2]
    script = (
        _RSS_HELPER + "from conventiondrift import _native_parse\n"
        f"payload = {source!r}\n"
        "assert _native_parse.analyze(payload, False, False, 127) is None\n"
        "before = rss()\n"
        "for _ in range(200000):\n"
        "    assert _native_parse.analyze(payload, False, False, 127) is None\n"
        "after = rss()\n"
        "assert after - before < 4 * 1024 * 1024, (before, after)\n"
        "print('comp-leak-ok')\n"
    )
    proc = _run_script(root, script)
    assert proc.returncode == 0, proc.stderr
    assert "comp-leak-ok" in proc.stdout


@needs_native
def test_many_comprehension_filters_repeated_scans_do_not_leak_rss() -> None:
    root = Path(__file__).resolve().parents[2]
    script = (
        _RSS_HELPER + "from conventiondrift import _native_parse\n"
        "payload = b'x = [p for p in a' + b' if p' * 100000 + b' if]\\n'\n"
        "assert len(payload) < 4 * 1024 * 1024\n"
        "for _ in range(100):\n"
        "    assert _native_parse.analyze(payload, False, False, 127) is None\n"
        "before = rss()\n"
        "for _ in range(25):\n"
        "    assert _native_parse.analyze(payload, False, False, 127) is None\n"
        "after = rss()\n"
        "assert after - before < 8 * 1024 * 1024, (before, after)\n"
        "print('filters-leak-ok')\n"
    )
    proc = _run_script(root, script)
    assert proc.returncode == 0, proc.stderr
    assert "filters-leak-ok" in proc.stdout


@needs_native
def test_mixed_native_and_fallback_files_match_python_oracle() -> None:
    checkers = tuple(REGISTRY)
    jobs = [
        job(
            "src/a.py",
            b"import logging\nlogger = logging.getLogger(__name__)\nprint(1)\n",
        ),
        job("src/b.py", b"def (:\n"),
        job("src/c.py", b"x = 'caf\xc3\xa9'\n"),
        job("src/d.py", b"x = 1\x00\n"),
        job("src/e.py", b'import os\nif __name__ == "__main__":\n    print(2)\n'),
    ]
    nat, nat_failed = _native_outcomes(checkers, jobs)
    py, py_failed = _pure_outcomes(checkers, jobs)
    assert nat == py and nat_failed == py_failed
    saved_walk = walk._native_walk
    walk._native_walk = None
    try:
        pure_py, pure_failed = _pure_outcomes(checkers, jobs)
    finally:
        walk._native_walk = saved_walk
    assert nat == pure_py and nat_failed == pure_failed


@needs_native
def test_pool_checker_wire_restores_builtin_identity_for_native_parse() -> None:
    from conventiondrift.checkers import pool

    checkers = tuple(REGISTRY)
    specs = pool._encode_checker_specs(checkers)
    assert all(isinstance(spec, pool._BuiltinCheckerRef) for spec in specs)
    resolved = pool._decode_checker_specs(specs)
    assert all(got is want for got, want in zip(resolved, checkers, strict=True))
    assert Walker(resolved).native_parse_eligible

    jobs = (
        job(
            "src/a.py",
            b'import logging\nlogger = logging.getLogger(__name__)\nprint(f"{1}")\n',
        ),
        job("src/b.py", b"def (:\n"),
        job("src/c.py", b"x = 'caf\xc3\xa9'\n"),
    )
    wire = pool._analyze_batch_wire_task(specs, jobs)
    decoded = pool._decode_batch_wire(wire)
    inline = pool.analyze_batch(checkers, jobs)
    assert decoded.files == inline.files
    assert decoded.failed == inline.failed


@needs_native
def test_pool_checker_wire_never_canonicalises_custom_or_copied_checkers() -> None:
    from conventiondrift.checkers import pool

    custom = CallChecker("logging", frozenset({"print"}))
    copied = type(REGISTRY[0])()
    specs = pool._encode_checker_specs((REGISTRY[0], custom, copied))
    assert isinstance(specs[0], pool._BuiltinCheckerRef)
    assert specs[1] is custom
    assert specs[2] is copied
    resolved = pool._decode_checker_specs(specs)
    assert resolved[0] is REGISTRY[0]
    assert resolved[1] is custom
    assert resolved[2] is copied
    assert not Walker((resolved[1],)).native_parse_eligible
    assert not Walker((resolved[2],)).native_parse_eligible


@needs_native
def test_wire_batch_transport_matches_inline_batch() -> None:
    from conventiondrift.checkers import pool

    checkers = tuple(REGISTRY)
    jobs = (
        job(
            "src/a.py",
            b'import logging\nlogger = logging.getLogger(__name__)\nprint(f"{1}")\n',
        ),
        job("src/b.py", b"def (:\n"),
        job("src/c.py", b"x = 'caf\xc3\xa9'\n"),
        job("src/d.py", b"x = 1\x00\n"),
        job("src/e.py", b"import os\nif __name__ == '__main__':\n    print(2)\n"),
    )
    wire = pool._analyze_batch_wire(checkers, jobs)
    decoded = pool._decode_batch_wire(wire)
    inline = pool.analyze_batch(checkers, jobs)
    assert decoded.files == inline.files
    assert decoded.failed == inline.failed
