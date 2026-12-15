"""SEC-T09 / R2.5: every compiled regex under ``src/`` is registered for ReDoS review.

The registry is the one the per-module tests already enforce: a module that applies regexes
to repository text exposes a ``REGEXES`` tuple holding every compiled pattern. Those tests
check one module each; this sweep walks the whole ``src/`` tree, ``_vendor/`` included, so a
new module or a new pattern cannot slip past every module-scoped check.

A second group of modules compiles regexes that the module-level registry does not (yet)
carry. ``REVIEWED_MODULES`` says why each is reviewed and ``REVIEWED_SOURCES`` pins every
source it compiles, so a new or edited pattern fails until it is reviewed; the construction
must also stay a reviewed form (a literal, an escaped value, a constant, or another
pattern). A pattern assembled at runtime is reported, not trusted. The vendored
PyYAML is byte-identical to the pinned sdist (``_vendor/MANIFEST``), so its upstream patterns
are excluded from the form check and from the registry requirement.

The scan is an AST walk, not a text grep: a comment or docstring that mentions
``re.compile`` does not count, and a real construction is reported with its file and line.
The same scanner runs over a planted temporary tree, so the checks cannot rot into a test
that always passes.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "src"

VENDOR_PREFIX = "conventiondrift/_vendor/"

#: Modules whose ``REGEXES`` tuple is the registry (the same lookup the per-module tests use).
REGISTERED_MODULES = frozenset(
    {
        "conventiondrift/discover/safefs.py",
        "conventiondrift/rules/extract.py",
    }
)

#: Modules with compiled regexes outside a ``REGEXES`` tuple, and why that is reviewed.
REVIEWED_MODULES: dict[str, str] = {
    "conventiondrift/checkers/http_client/match.py": (
        "the shared phrases.TOKEN pattern plus one literal alternative"
    ),
    "conventiondrift/checkers/money/sites.py": ("word-part split, bounded character classes"),
    "conventiondrift/checkers/package_manager/sites.py": ("one literal TOML table prefix"),
    "conventiondrift/checkers/phrases.py": ("the clause tokenizer literals (R2.5 comments)"),
    "conventiondrift/checkers/string_format/match.py": ("one literal str.format spelling"),
    "conventiondrift/compare.py": ("built from re.escape'd rule tokens"),
    "conventiondrift/core.py": ("the component-id validator literal"),
    "conventiondrift/fallback.py": ("built from re.escape'd literals"),
    "conventiondrift/github.py": ("API identifier literals"),
    "conventiondrift/gitread.py": ("literal git plumbing formats; tests/unit/test_gitread_pins.py"),
    "conventiondrift/history.py": ("literal numstat and log formats"),
    "conventiondrift/render/escape.py": (
        "renderer input literals; tests/unit/test_render_escape.py"
    ),
    "conventiondrift/sinks.py": ("the artifact-name literal"),
}

#: The exact pattern sources reviewed in those modules. A new or edited pattern
#: fails until this list is updated; an entry that no longer compiles fails too.
REVIEWED_SOURCES: dict[str, frozenset[str]] = {
    "conventiondrift/checkers/http_client/match.py": frozenset(
        {
            "TOKEN.pattern + '|`'",
        }
    ),
    "conventiondrift/checkers/money/sites.py": frozenset(
        {
            "'[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+'",
        }
    ),
    "conventiondrift/checkers/package_manager/sites.py": frozenset(
        {
            'f"""[ \\\\t]*\\\\[\\\\[?[ \\\\t]*tool[ \\\\t]*\\\\.[ \\\\t]*'
            '(?:{name}|"{name}"|\'{name}\')[ \\\\t]*[.\\\\]]"""',
        }
    ),
    "conventiondrift/checkers/phrases.py": frozenset(
        {
            '"[a-z0-9_\']+(?:[.-][a-z0-9_]+)*|[;:().,\\\\u2013\\\\u2014]|(?<=\\\\s)-(?=\\\\s)|--+"',
            "'(?<=[a-z0-9_`])\\\\(\\\\)'",
        }
    ),
    "conventiondrift/checkers/string_format/match.py": frozenset(
        {
            "".join(
                (
                    "'(?<![a-z0-9_.])(?:str)?\\\\.format(?![a-z0-9_])|",
                    "(?<![a-z0-9_])%(?:[sdr](?![a-z0-9_])| operator| formatting|-formatting"
                    "|-style| style)'",
                )
            ),
        }
    ),
    "conventiondrift/compare.py": frozenset(
        {
            "'(?<!\\\\w)' + re.escape(token) + '(?!\\\\w)'",
            "'(?<!\\\\w)(?:' + '|'.join((f'({re.escape(t)})' for t in tokens)) + ')(?!\\\\w)'",
        }
    ),
    "conventiondrift/core.py": frozenset(
        {
            "'[a-z][a-z0-9_]*(:[a-z0-9_-]+)?'",
        }
    ),
    "conventiondrift/fallback.py": frozenset(
        {
            "'[A-Za-z_][A-Za-z0-9_]*: ' + re.escape(WITHHELD)",
            "'[a-z][a-z0-9_]*(:[a-z0-9_-]+)?'",
        }
    ),
    "conventiondrift/github.py": frozenset(
        {
            "'[0-9a-fA-F]{40}|[0-9a-fA-F]{64}'",
            "'[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}'",
            "'[\\\\x21-\\\\x7e]{1,4096}'",
            "'refs/[\\\\x21-\\\\x7e]{1,250}'",
        }
    ),
    "conventiondrift/gitread.py": frozenset(
        {
            "'--max-count=([1-9][0-9]*)'",
            "'[0-9a-f]{40}|[0-9a-f]{64}'",
            "'^git version (\\\\d+)\\\\.(\\\\d+)'",
            "b'(' + _OID + b') ([a-z]{1,8}) ([0-9]{1,20})\\\\n'",
            "b'(-?[0-9]{1,20}) (' + _OID + b')'",
            "b'([0-7]{6}) (blob|commit) (' + _OID + b') +(-|[0-9]{1,20})\\\\t(.+)'",
            "b'([ADMT])|([RC])[0-9]{1,3}'",
        }
    ),
    "conventiondrift/history.py": frozenset(
        {
            "b'@@ -([0-9]{1,12})(?:,([0-9]{1,12}))? \\\\+([0-9]{1,12})(?:,([0-9]{1,12}))? @@'",
            "b'\\\\\\\\(?:([abtnvfr\"\\\\\\\\])|([0-7]{3}))'",
            "b'\\\\r(?!\\\\n)'",
            "b'\\\\x00([0-9a-f]{40}|[0-9a-f]{64})'",
        }
    ),
    "conventiondrift/render/escape.py": frozenset(
        {
            "'/+'",
            "'[a-z0-9-]{0,32}'",
            "'[a-z][a-z0-9-]{0,63}'",
            "'`+'",
        }
    ),
    "conventiondrift/sinks.py": frozenset(
        {
            "'[a-z0-9][a-z0-9._-]{0,63}'",
        }
    ),
}


@dataclass(frozen=True, slots=True)
class Violation:
    """One compiled regex that is not registered or not in a reviewed form."""

    path: str
    line: int
    pattern: str
    reason: str


def _module_assignments(tree: ast.Module) -> dict[str, ast.expr]:
    """Module-level ``NAME = value`` and ``NAME: T = value`` bindings, first one wins."""
    out: dict[str, ast.expr] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    out.setdefault(target.id, node.value)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.value is not None:
                out.setdefault(node.target.id, node.value)
    return out


def _re_aliases(tree: ast.Module) -> tuple[frozenset[str], frozenset[str]]:
    """Names bound to the ``re`` module, and names bound to ``re.compile``."""
    modules: set[str] = set()
    compiles: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "re":
                    modules.add(alias.asname or "re")
        elif isinstance(node, ast.ImportFrom) and node.module == "re":
            for alias in node.names:
                if alias.name == "compile":
                    compiles.add(alias.asname or "compile")
    return frozenset(modules), frozenset(compiles)


def _compile_calls(tree: ast.Module) -> list[ast.Call]:
    """Every direct ``re.compile(...)`` / ``from re import compile`` construction."""
    modules, compiles = _re_aliases(tree)
    found: list[ast.Call] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "compile":
            if isinstance(func.value, ast.Name) and func.value.id in modules:
                found.append(node)
        elif isinstance(func, ast.Name) and func.id in compiles:
            found.append(node)
    return found


def _registered_lines(tree: ast.Module, assignments: dict[str, ast.expr]) -> frozenset[int]:
    """Lines of compile calls that the module's ``REGEXES`` tuple registers.

    Handles the three shapes the registry uses: a direct name (``_BULLET``), a star-unpacked
    comprehension over a shape table (``*(shape.pattern for shape in SHAPES)``), and a plain
    star-unpack of a tuple of names.
    """
    value = assignments.get("REGEXES")
    if value is None:
        return frozenset()
    origins: list[ast.expr] = [value]
    for node in ast.walk(value):
        if isinstance(node, ast.Starred):
            iterator = node.value
            while isinstance(iterator, (ast.GeneratorExp, ast.ListComp)):
                iterator = iterator.generators[0].iter
            if isinstance(iterator, ast.Name):
                target = assignments.get(iterator.id)
                if target is not None:
                    origins.append(target)
    lines: set[int] = set()
    names = {
        node.id for origin in origins for node in ast.walk(origin) if isinstance(node, ast.Name)
    }
    for name in names:
        bound = assignments.get(name)
        if bound is None:
            continue
        for call in ast.walk(bound):
            if isinstance(call, ast.Call):
                lines.add(call.lineno)
    for origin in origins:
        for call in ast.walk(origin):
            if isinstance(call, ast.Call):
                lines.add(call.lineno)
    return frozenset(lines)


def _is_escape_call(node: ast.Call) -> bool:
    func = node.func
    if isinstance(func, ast.Attribute) and func.attr == "escape":
        return True
    return isinstance(func, ast.Name) and func.id == "escape"


def _literal_collection(
    node: ast.expr, assignments: dict[str, ast.expr], seen: frozenset[str] = frozenset()
) -> bool:
    """True for a tuple/set/list/frozenset of string literals, directly or through a name."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    if isinstance(node, (ast.Tuple, ast.Set, ast.List)):
        return all(_literal_collection(item, assignments, seen) for item in node.elts)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id in {"frozenset", "tuple", "list", "set"}:
            return all(_literal_collection(arg, assignments, seen) for arg in node.args)
    if isinstance(node, ast.Name):
        if node.id in seen:
            return False
        bound = assignments.get(node.id)
        if bound is None:
            return False
        return _literal_collection(bound, assignments, seen | {node.id})
    return False


def _constant_bound_names(tree: ast.Module, assignments: dict[str, ast.expr]) -> frozenset[str]:
    """Names bound by a comprehension over a literal collection (``for n in TOOL_TABLES``)."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.GeneratorExp, ast.ListComp, ast.SetComp, ast.DictComp)):
            for generator in node.generators:
                if _literal_collection(generator.iter, assignments):
                    for target in ast.walk(generator.target):
                        if isinstance(target, ast.Name):
                            names.add(target.id)
    return frozenset(names)


def _reviewed_form(
    node: ast.expr,
    assignments: dict[str, ast.expr],
    constant_bound: frozenset[str] = frozenset(),
    seen: frozenset[str] = frozenset(),
) -> bool:
    """True when a pattern is built only from literals, escapes and other patterns."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, (str, bytes))
    if isinstance(node, ast.JoinedStr):
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                continue
            if isinstance(value, ast.FormattedValue) and _reviewed_form(
                value.value, assignments, constant_bound, seen
            ):
                continue
            return False
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _reviewed_form(node.left, assignments, constant_bound, seen) and _reviewed_form(
            node.right, assignments, constant_bound, seen
        )
    if isinstance(node, ast.Attribute) and node.attr == "pattern":
        return True
    if isinstance(node, ast.Name):
        if node.id in constant_bound:
            return True
        if node.id in seen:
            return False
        bound = assignments.get(node.id)
        if bound is None:
            return False
        return _reviewed_form(bound, assignments, constant_bound, seen | {node.id})
    if isinstance(node, ast.Call):
        if _is_escape_call(node):
            return True
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and func.attr == "join"
            and isinstance(func.value, ast.Constant)
            and isinstance(func.value.value, (str, bytes))
        ):
            return all(_reviewed_form(arg, assignments, constant_bound, seen) for arg in node.args)
    if isinstance(node, ast.GeneratorExp):
        return _reviewed_form(node.elt, assignments, constant_bound, seen)
    return False


def _source(node: ast.expr | None) -> str:
    return ast.unparse(node) if node is not None else "<unknown>"


def scan(root: Path) -> list[Violation]:
    """Every compile construction under ``root`` that is not registered or reviewed."""
    violations: list[Violation] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):  # pragma: no cover - a broken tree is not src
            violations.append(Violation(rel, 0, "", "cannot parse the module"))
            continue
        assignments = _module_assignments(tree)
        constant_bound = _constant_bound_names(tree, assignments)
        registered = _registered_lines(tree, assignments)
        for call in _compile_calls(tree):
            argument = call.args[0] if call.args else None
            pattern = _source(argument)
            if rel.startswith(VENDOR_PREFIX):
                continue  # upstream bytes, hash-pinned by _vendor/MANIFEST
            if rel in REGISTERED_MODULES:
                if call.lineno not in registered:
                    violations.append(
                        Violation(rel, call.lineno, pattern, "not in this module's REGEXES")
                    )
                continue
            if rel in REVIEWED_MODULES:
                if pattern not in REVIEWED_SOURCES[rel]:
                    violations.append(
                        Violation(rel, call.lineno, pattern, "not in the reviewed pattern list")
                    )
                elif argument is None or not _reviewed_form(argument, assignments, constant_bound):
                    violations.append(Violation(rel, call.lineno, pattern, "assembled at runtime"))
                continue
            violations.append(Violation(rel, call.lineno, pattern, "no ReDoS registry entry"))
    for reviewed, pinned in REVIEWED_SOURCES.items():
        path = root / reviewed
        if not path.is_file():
            violations.append(Violation(reviewed, 0, "", "reviewed module is gone"))
            continue
        observed = {
            _source(call.args[0] if call.args else None)
            for call in _compile_calls(ast.parse(path.read_text(encoding="utf-8")))
        }
        for stale in sorted(pinned - observed):
            violations.append(Violation(reviewed, 0, stale, "reviewed but no longer compiled"))
    return violations


def _describe(violations: list[Violation]) -> str:
    return "\n".join(
        f"{item.path}:{item.line}: {item.reason} ({item.pattern})" for item in violations
    )


def _assert_clean(root: Path) -> None:
    violations = scan(root)
    assert not violations, "unregistered compiled regexes:\n" + _describe(violations)


def _write(path: Path, source: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")


def test_sec_t09_every_regex_in_src_is_registered(tmp_path: Path) -> None:
    """Every compiled regex under src/ is registered or reviewed; a planted one fails."""
    assert set(REVIEWED_SOURCES) == set(REVIEWED_MODULES)
    _assert_clean(SRC)

    planted = tmp_path / "src"
    _write(
        planted / "conventiondrift" / "bad.py",
        'import re\n\nPATTERN = re.compile("(a+)+$")\n',
    )
    _write(
        planted / "conventiondrift" / "dynamic.py",
        'import re\n\nNAME = "x"\nPATTERN = re.compile("(" + NAME + ")+$")\n',
    )
    # A reviewed module is pinned by source: a pattern it does not carry is reported too.
    _write(
        planted / "conventiondrift" / "gitread.py",
        'import re\n\nPATTERN = re.compile("(a+)+$")\n',
    )
    with pytest.raises(AssertionError) as caught:
        _assert_clean(planted)
    message = str(caught.value)
    assert "conventiondrift/bad.py:3" in message, message
    assert "(a+)+$" in message
    assert "conventiondrift/dynamic.py:4" in message, message
    assert "conventiondrift/gitread.py:3" in message, message
    assert "not in the reviewed pattern list" in message, message
