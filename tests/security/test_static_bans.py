"""SEC-T01 and the SEC-T02 static TOML check (CON-42 slice A).

The scan is an AST walk over ``src/``, not a text grep: comments and docstrings that
mention a banned name do not count, and a real call or import is reported with its file
and line. The same scanners run over a planted temporary tree so a ban cannot rot into a
test that always passes.

Limit of the walk, stated so nobody reads more into it than it proves: an AST sees names
and attribute chains, not values. ``getattr(builtins, "eval")`` and
``getattr(builtins, "exec")`` are matched as the constant-string form of a banned builtin,
but a callable reached through a plain alias (``f = builtins.eval``), a module reached
through ``importlib`` indirection, or a name assembled at runtime is not resolved here.
Those forms still need a human review; this suite covers the direct and constant-string
spellings that a mechanical rewrite would introduce.
"""

from __future__ import annotations

import ast
import hashlib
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

# ``getattr`` on the builtins namespace with a constant banned name is the same call.
BANNED_GETATTR_NAMES = frozenset({"exec", "eval", "compile", "__import__"})
BUILTINS_ROOTS = frozenset({"builtins", "__builtins__"})

# The vendored PyYAML is byte-identical to the pinned sdist, and its UnsafeConstructor is
# never selected. Its two upstream ``__import__`` definitions are therefore the only allowed
# exception, pinned by exact path, line and name. The exception is only valid while the file
# still matches the sha256 recorded in ``_vendor/MANIFEST``: a patched vendor (even one byte
# on an excused line) fails the scan offline instead of waiting for the network vendor job.
PINNED_VENDOR_FILE = "conventiondrift/_vendor/yaml/constructor.py"
VENDOR_MANIFEST = "conventiondrift/_vendor/MANIFEST"
VENDOR_MANIFEST_NAME = "yaml/constructor.py"
_PINNED_VENDOR = frozenset(
    {
        (PINNED_VENDOR_FILE, 531, "__import__"),
        (PINNED_VENDOR_FILE, 551, "__import__"),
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


def _getattr_banned_name(node: ast.Call) -> str | None:
    """The banned builtin named by ``getattr(builtins, "eval")``, else None."""
    if _dotted(node.func) != "getattr" or len(node.args) < 2:
        return None
    namespace = _dotted(node.args[0])
    constant = node.args[1]
    if namespace not in BUILTINS_ROOTS or not isinstance(constant, ast.Constant):
        return None
    value = constant.value
    if isinstance(value, str) and value in BANNED_GETATTR_NAMES:
        return f"getattr({namespace}, {value!r})"
    return None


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
        if name in BANNED_CALL_NAMES or name in BANNED_IMPORTS:
            found.append(Violation(path, node.lineno, name))
        elif name is not None and name.split(".")[0] == "subprocess" and not subprocess_exempt:
            found.append(Violation(path, node.lineno, name))
        else:
            getattr_name = _getattr_banned_name(node)
            if getattr_name is not None:
                found.append(Violation(path, node.lineno, getattr_name))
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


def manifest_hash(manifest: Path, name: str) -> str | None:
    """The sha256 recorded for ``name`` in a ``_vendor/MANIFEST`` file, or None."""
    for raw in manifest.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) == 2 and parts[1] == name:
            return parts[0].lower()
    return None


def vendor_pin_problem(root: Path) -> str | None:
    """None when the vendored file still matches its MANIFEST hash, else the mismatch.

    ``root`` is a source root, so a copied tree can be checked without touching ``src/``.
    """
    manifest = root / VENDOR_MANIFEST
    vendored = root / PINNED_VENDOR_FILE
    expected = manifest_hash(manifest, VENDOR_MANIFEST_NAME)
    if expected is None:
        return f"{VENDOR_MANIFEST}: no sha256 entry for {VENDOR_MANIFEST_NAME}"
    actual = hashlib.sha256(vendored.read_bytes()).hexdigest()
    if actual != expected:
        return (
            f"{PINNED_VENDOR_FILE}: sha256 {actual} != MANIFEST {expected}; "
            "the pinned __import__ exception only covers the unmodified vendored file "
            "(a CRLF checkout breaks the pin too: .gitattributes keeps the vendor tree LF)"
        )
    return None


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
    unexpected = [v for v in found if (v.path, v.line, v.name) not in _PINNED_VENDOR]
    assert unexpected == [], "\n".join(f"{v.path}:{v.line}: {v.name}" for v in unexpected)
    pinned = {(v.path, v.line, v.name) for v in found} & _PINNED_VENDOR
    assert pinned == _PINNED_VENDOR, (
        f"the vendor exception must excuse exactly {sorted(_PINNED_VENDOR)}, not {sorted(pinned)}"
    )
    # The exception is a content pin, not an allowlist: the file must still be the
    # vendored bytes whose hash MANIFEST records, or the excused lines may have changed.
    problem = vendor_pin_problem(SRC)
    assert problem is None, problem


def test_sec_t01_subprocess_only_in_gitread() -> None:
    """SEC-T01: subprocess is confined to gitread.py and never uses shell=True."""
    found = subprocess_violations(SRC)
    assert found == [], "\n".join(f"{v.path}:{v.line}: {v.name}" for v in found)


def test_sec_t01_ban_scanner_detects_planted_violations(tmp_path: Path) -> None:
    """SEC-T01: the scanners report planted calls and imports with file and line."""
    planted = tmp_path / "src" / "planted"
    planted.mkdir(parents=True)
    (planted / "bad.py").write_text(
        "import os\n"
        "import builtins\n"
        "\n"
        "def demo() -> None:\n"
        "    eval('1')\n"
        "    os.system('x')\n"
        "    getattr(builtins, 'eval')('2')\n"
        "    getattr(builtins, 'compile')\n",
        encoding="utf-8",
    )
    (planted / "imports_subprocess.py").write_text(
        "import subprocess\n"
        "\n"
        "def demo() -> None:\n"
        "    subprocess.run(['git', 'status'], check=True)\n"
        "    subprocess.run('git status', shell=True)\n",
        encoding="utf-8",
    )
    gitread = tmp_path / "src" / "conventiondrift" / "gitread.py"
    gitread.parent.mkdir(parents=True)
    gitread.write_text(
        "import subprocess\n"
        "\n"
        "def demo() -> None:\n"
        "    subprocess.run(['git', 'rev-parse'], check=True)\n",
        encoding="utf-8",
    )

    found = scan(tmp_path / "src")

    assert {(v.path, v.line, v.name) for v in found} == {
        ("planted/bad.py", 5, "eval"),
        ("planted/bad.py", 6, "os.system"),
        ("planted/bad.py", 7, "getattr(builtins, 'eval')"),
        ("planted/bad.py", 8, "getattr(builtins, 'compile')"),
        ("planted/imports_subprocess.py", 1, "subprocess"),
        ("planted/imports_subprocess.py", 4, "subprocess.run"),
        ("planted/imports_subprocess.py", 5, "subprocess.run"),
    }

    # The exclusivity helper needs its own planted tree, or a broken helper would also
    # pass: only the non-gitread subprocess use and the shell=True call may be reported.
    exclusivity = subprocess_violations(tmp_path / "src")
    assert {(v.path, v.line, v.name) for v in exclusivity} == {
        ("planted/imports_subprocess.py", 1, "subprocess"),
        ("planted/imports_subprocess.py", 5, "shell=True"),
    }


def test_sec_t02_toml_parsed_by_stdlib_only(tmp_path: Path) -> None:
    """SEC-T02: no third-party TOML package, and every TOML parse uses tomllib."""
    imported = toml_import_violations(SRC)
    assert imported == [], "\n".join(f"{v.path}:{v.line}: {v.name}" for v in imported)
    parses = toml_parse_sites(SRC)
    assert parses, "no TOML parser call found: the test would be vacuous"
    not_stdlib = [v for v in parses if not v.name.startswith("tomllib.")]
    assert not_stdlib == [], "\n".join(f"{v.path}:{v.line}: {v.name}" for v in not_stdlib)
    assert {v.name for v in parses} <= {"tomllib.load", "tomllib.loads"}, parses

    # Both stdlib entry points are legal, and both third-party spellings are reported:
    # ``tomllib.load`` was rejected by an exact equality before this self-test existed.
    planted = tmp_path / "src" / "toml"
    planted.mkdir(parents=True)
    (planted / "good.py").write_text(
        "import tomllib\n"
        "\n"
        "def demo(handle: object) -> object:\n"
        "    return tomllib.load(handle), tomllib.loads('a = 1')\n",
        encoding="utf-8",
    )
    assert toml_import_violations(tmp_path / "src") == []
    assert {(v.path, v.line, v.name) for v in toml_parse_sites(tmp_path / "src")} == {
        ("toml/good.py", 4, "tomllib.load"),
        ("toml/good.py", 4, "tomllib.loads"),
    }

    (planted / "bad.py").write_text(
        "import tomli\n\ndef demo(handle: object) -> object:\n    return tomli.load(handle)\n",
        encoding="utf-8",
    )
    # ``toml`` is planted next to ``tomli``: dropping either name from the ban set has to
    # redden this test, and one third-party spelling would not prove the other.
    (planted / "bad_toml.py").write_text(
        "import toml\n\ndef demo(text: str) -> object:\n    return toml.loads(text)\n",
        encoding="utf-8",
    )
    assert {(v.path, v.line, v.name) for v in toml_import_violations(tmp_path / "src")} == {
        ("toml/bad.py", 1, "tomli"),
        ("toml/bad_toml.py", 1, "toml"),
    }
    assert {(v.path, v.line, v.name) for v in toml_parse_sites(tmp_path / "src")} == {
        ("toml/bad.py", 4, "tomli.load"),
        ("toml/bad_toml.py", 4, "toml.loads"),
        ("toml/good.py", 4, "tomllib.load"),
        ("toml/good.py", 4, "tomllib.loads"),
    }
