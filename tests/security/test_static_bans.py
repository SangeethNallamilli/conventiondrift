"""SEC-T01 and the SEC-T02 static TOML check (CON-42 slice A).

The scan is an AST walk over ``src/``, not a text grep: comments and docstrings that
mention a banned name do not count, and a real call or import is reported with its file
and line. The same scanner runs over a planted temporary tree so the ban cannot rot into
a test that always passes.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "src"

GITREAD = "conventiondrift/gitread.py"

BANNED_CALL_NAMES = frozenset({"exec", "eval", "compile", "__import__"})
BANNED_MODULES = frozenset(
    {"runpy", "pkg_resources", "pip", "setuptools", "pickle", "marshal", "shelve", "subprocess"}
)
BANNED_IMPORTS = frozenset({"importlib.import_module", "importlib.metadata", "os.system"})
THIRD_PARTY_TOML = frozenset({"tomli", "toml", "tomlkit", "pytoml", "rtoml", "qtoml"})

# The vendored PyYAML is byte-identical to the pinned sdist (its hash is in _vendor/MANIFEST)
# and its UnsafeConstructor is never selected. Its two upstream ``__import__`` definitions are
# therefore the only allowed exception, pinned by exact path, line and name: a new vendored use,
# a moved line, or a patched vendor all fail the test and force a new review.
_PINNED_VENDOR = frozenset(
    {
        ("conventiondrift/_vendor/yaml/constructor.py", 531, "__import__"),
        ("conventiondrift/_vendor/yaml/constructor.py", 551, "__import__"),
    }
)


@dataclass(frozen=True, slots=True)
class Violation:
    """One banned use, at the path relative to the scanned root and its source line."""

    path: str
    line: int
    name: str


def _dotted(node: ast.AST) -> str | None:
    """``a.b.c`` for a Name/Attribute chain, else None."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return ".".join(reversed(parts))


def _call_name(node: ast.Call) -> str | None:
    """The dotted callee name for a Name or Attribute call, else None."""
    return _dotted(node.func)


def _import_violations(tree: ast.AST) -> list[tuple[int, str]]:
    """Banned import forms, with the name a reader would grep for."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                top = name.split(".")[0]
                if name in BANNED_IMPORTS or top in BANNED_MODULES:
                    found.append((node.lineno, name))
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            module = node.module or ""
            top = module.split(".")[0]
            if module in BANNED_IMPORTS or top in BANNED_MODULES:
                found.append((node.lineno, module))
            for alias in node.names:
                imported = f"{module}.{alias.name}" if module else alias.name
                if imported in BANNED_IMPORTS or alias.name in BANNED_MODULES:
                    found.append((node.lineno, imported))
    return found


def _violations_in(source: str, path: str, *, subprocess_exempt: bool = False) -> list[Violation]:
    """Every banned call or import in one source file."""
    tree = ast.parse(source)
    found = [
        Violation(path, line, name)
        for line, name in _import_violations(tree)
        if not (subprocess_exempt and name.split(".")[0] == "subprocess")
    ]
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node)
        if name is None:
            continue
        if name in BANNED_CALL_NAMES or name in BANNED_IMPORTS:
            found.append(Violation(path, node.lineno, name))
        elif name.split(".")[0] == "subprocess" and not subprocess_exempt:
            found.append(Violation(path, node.lineno, name))
    return sorted(found, key=lambda item: (item.path, item.line, item.name))


def scan(root: Path) -> list[Violation]:
    """The SEC-T01 scan over every ``*.py`` under ``root``.

    The one legitimate subprocess caller (``gitread.py``) is exempt for the subprocess
    name only; ``test_sec_t01_subprocess_only_in_gitread`` owns that exemption's shape.
    """
    violations: list[Violation] = []
    for file in sorted(root.rglob("*.py")):
        relative = file.relative_to(root).as_posix()
        violations.extend(
            _violations_in(
                file.read_text(encoding="utf-8"),
                relative,
                subprocess_exempt=relative == GITREAD,
            )
        )
    return violations


def subprocess_violations(root: Path) -> list[Violation]:
    """Any subprocess import outside gitread.py, or any ``shell=True`` in the tree."""
    found: list[Violation] = []
    for file in sorted(root.rglob("*.py")):
        relative = file.relative_to(root).as_posix()
        tree = ast.parse(file.read_text(encoding="utf-8"))
        for line, name in _import_violations(tree):
            if name.split(".")[0] == "subprocess" and relative != GITREAD:
                found.append(Violation(relative, line, name))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for keyword in node.keywords:
                if keyword.arg == "shell" and isinstance(keyword.value, ast.Constant):
                    if keyword.value.value is True:
                        found.append(
                            Violation(
                                relative,
                                getattr(keyword.value, "lineno", node.lineno),
                                "shell=True",
                            )
                        )
    return sorted(found, key=lambda item: (item.path, item.line, item.name))


def toml_import_violations(root: Path) -> list[Violation]:
    """Third-party TOML imports anywhere under ``root``."""
    found: list[Violation] = []
    for file in sorted(root.rglob("*.py")):
        relative = file.relative_to(root).as_posix()
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in THIRD_PARTY_TOML:
                        found.append(Violation(relative, node.lineno, alias.name))
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                top = (node.module or "").split(".")[0]
                if top in THIRD_PARTY_TOML:
                    found.append(Violation(relative, node.lineno, node.module or top))
    return sorted(found, key=lambda item: (item.path, item.line, item.name))


def toml_parse_sites(root: Path) -> list[Violation]:
    """Every TOML load/loads call, named as ``tomllib.load(s)`` when it uses the stdlib."""
    found: list[Violation] = []
    for file in sorted(root.rglob("*.py")):
        relative = file.relative_to(root).as_posix()
        tree = ast.parse(file.read_text(encoding="utf-8"))
        aliases: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "tomllib":
                        aliases.add(alias.asname or "tomllib")
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr not in {"load", "loads"}:
                continue
            root_name = _dotted(node.func.value)
            if root_name is None:
                continue
            top = root_name.split(".")[0]
            if top in aliases:
                found.append(Violation(relative, node.lineno, f"tomllib.{node.func.attr}"))
            elif top in THIRD_PARTY_TOML:
                found.append(Violation(relative, node.lineno, f"{root_name}.{node.func.attr}"))
    return sorted(found, key=lambda item: (item.path, item.line, item.name))


def test_sec_t01_banned_calls_in_src() -> None:
    """SEC-T01: no banned call or import form in src/, the vendored tree included."""
    assert SRC.is_dir()
    found = scan(SRC)
    pinned = {(v.path, v.line, v.name) for v in found} & _PINNED_VENDOR
    unexpected = [v for v in found if (v.path, v.line, v.name) not in _PINNED_VENDOR]
    assert unexpected == [], "\n".join(f"{v.path}:{v.line}: {v.name}" for v in unexpected)
    assert pinned == _PINNED_VENDOR, "the pinned vendor exception changed; review it"


def test_sec_t01_subprocess_only_in_gitread() -> None:
    """SEC-T01: subprocess is confined to gitread.py and never uses shell=True."""
    found = subprocess_violations(SRC)
    assert found == [], "\n".join(f"{v.path}:{v.line}: {v.name}" for v in found)


def test_sec_t01_ban_scanner_detects_planted_violations(tmp_path: Path) -> None:
    """SEC-T01: the scanner reports planted calls and imports with file and line."""
    planted = tmp_path / "src" / "planted" / "bad.py"
    planted.parent.mkdir(parents=True)
    planted.write_text(
        "import subprocess\n\ndef demo() -> None:\n    eval('1')\n    os.system('x')\n",
        encoding="utf-8",
    )

    found = scan(tmp_path / "src")

    assert {(v.path, v.line, v.name) for v in found} == {
        ("planted/bad.py", 1, "subprocess"),
        ("planted/bad.py", 4, "eval"),
        ("planted/bad.py", 5, "os.system"),
    }


def test_sec_t02_toml_parsed_by_stdlib_only() -> None:
    """SEC-T02: no third-party TOML package, and every TOML parse uses tomllib."""
    imported = toml_import_violations(SRC)
    assert imported == [], "\n".join(f"{v.path}:{v.line}: {v.name}" for v in imported)
    parses = toml_parse_sites(SRC)
    assert parses, "no TOML parser call found: the test would be vacuous"
    assert {v.name for v in parses} == {"tomllib.loads"}, parses
