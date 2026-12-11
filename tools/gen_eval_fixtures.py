#!/usr/bin/env python3
"""Deterministic generator for the CON-33 A1 synthetic evaluation fixtures.

Eight checkers, one Holds and one Stale cell each, plus the four AC-N1.5
doubtful-evidence shapes. Every fixture is a tiny git repository with an
instruction file, fixed author and committer dates, and code or manifests whose
sites decide the rule.

The generator is deliberately time-free: fixed dates, fixed identity, fixed
content, no network and no random source. Re-running it produces the same
working trees and the same commit tree. The committed ``eval/synthetic``
directories hold the working trees; the generator adds the ``.git`` metadata
needed by ``scan`` at run time.

Usage:
    python tools/gen_eval_fixtures.py            # write the repo's eval/
    python tools/gen_eval_fixtures.py --out DIR  # write DIR/synthetic + manifest
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

__all__ = ["DEFAULT_OUT", "FIXED_DATE", "Fixture", "Label", "generate", "main"]

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT: Path = REPO_ROOT / "eval"
FIXED_DATE = "2026-12-01T00:00:00Z"
IDENT_NAME = "Eval Fixture Generator"
IDENT_EMAIL = "eval-fixtures@example.invalid"
LABELED_AT = "2026-12-11"

HISTORY_CONFIG = """\
# Fixed commit dates age out of the default 90-day history window; 3650 days
# keeps them inside it for about ten years without generation-time data.
version: 1
history-days: 3650
"""
"""The config every fixture carries, so fixed dates never age out of the window."""

CHECKERS = (
    "logging",
    "http-client",
    "test-framework",
    "money",
    "string-format",
    "exceptions",
    "type-hints",
    "package-manager",
)
VERDICTS = ("Holds", "Stale", "Migrating", "Contested", "Insufficient data", "Not verifiable")


@dataclass(frozen=True, slots=True)
class Label:
    """One blind label: the checker, the verbatim rule, and the expected verdict."""

    checker: str | None
    rule_text: str
    expected: str


@dataclass(frozen=True, slots=True)
class Fixture:
    """One generated fixture: its id below ``synthetic/``, labels, and files."""

    rel: str
    labels: tuple[Label, ...]
    files: Mapping[str, bytes]


def _logging_calls(count: int = 6) -> bytes:
    calls = "".join(f'    logging.info("site {i} %s", value)\n' for i in range(1, count + 1))
    return f"import logging\n\n\ndef run(value: str) -> None:\n{calls}".encode()


def _print_calls(count: int = 6) -> bytes:
    calls = "".join(f'    print("site {i}", value)\n' for i in range(1, count + 1))
    return f"def run(value: str) -> None:\n{calls}".encode()


def _requests_calls(count: int = 6) -> bytes:
    calls = "".join(f'    requests.get(url + "/{i}")\n' for i in range(1, count + 1))
    return f"import requests\n\n\ndef fetch(url: str) -> None:\n{calls}".encode()


def _urllib_calls(count: int = 6) -> bytes:
    calls = "".join(f'    urllib.request.urlopen(url + "/{i}")\n' for i in range(1, count + 1))
    return f"import urllib.request\n\n\ndef fetch(url: str) -> None:\n{calls}".encode()


def _pytest_functions(count: int = 6) -> bytes:
    blocks = [f"def test_{i}() -> None:\n    assert True" for i in range(1, count + 1)]
    return ("\n\n\n".join(blocks) + "\n").encode()


def _unittest_classes(count: int = 6) -> bytes:
    blocks = [
        f"class Test{i}(unittest.TestCase):\n"
        f"    def test_{i}(self) -> None:\n"
        f"        self.assertTrue(True)"
        for i in range(1, count + 1)
    ]
    return ("import unittest\n\n\n" + "\n\n\n".join(blocks) + "\n").encode()


def _money_ints() -> bytes:
    names = ("price_cents", "total_cents", "amount_cents", "cost_cents", "fee_cents", "tax_cents")
    lines = "".join(f"    {name} = {100 * (i + 1)}\n" for i, name in enumerate(names))
    return f"def totals() -> None:\n{lines}".encode()


def _money_floats() -> bytes:
    names = ("price", "total", "amount", "cost", "fee", "tax")
    lines = "".join(f"    {name} = {1.5 + i}\n" for i, name in enumerate(names))
    return f"def totals() -> None:\n{lines}".encode()


def _fstring_labels(count: int = 6) -> bytes:
    lines = "".join(f'        f"site {i} {{value}}",\n' for i in range(1, count + 1))
    return ("def labels(value: int) -> list[str]:\n    return [\n" + lines + "    ]\n").encode()


def _format_labels(count: int = 6) -> bytes:
    lines = "".join(f'        "site {i} {{}}".format(value),\n' for i in range(1, count + 1))
    return ("def labels(value: int) -> list[str]:\n    return [\n" + lines + "    ]\n").encode()


def _except_blocks(bare: bool, count: int = 6) -> bytes:
    handler = "    except:\n" if bare else "    except ValueError:\n"
    blocks = [
        f"def parse_{i}(value: str) -> int:\n"
        "    try:\n"
        "        return int(value)\n"
        f"{handler}"
        f"        return {i}"
        for i in range(1, count + 1)
    ]
    return ("\n\n\n".join(blocks) + "\n").encode()


def _annotated_functions(count: int = 6) -> bytes:
    blocks = [f"def f{i}(value: int) -> int:\n    return value + {i}" for i in range(1, count + 1)]
    return ("\n\n\n".join(blocks) + "\n").encode()


def _unannotated_functions(count: int = 6) -> bytes:
    blocks = [f"def f{i}(value):\n    return value + {i}" for i in range(1, count + 1)]
    return ("\n\n\n".join(blocks) + "\n").encode()


def _uv_manifests() -> dict[str, bytes]:
    lock = b"version = 1\n"
    app = b"def main() -> None:\n    return None\n"
    return {
        "uv.lock": lock,
        "pyproject.toml": (b'[project]\nname = "eval-fixture"\nversion = "0.0.0"\n\n[tool.uv]\n'),
        "sub/uv.lock": lock,
        "other/uv.lock": lock,
        "third/uv.lock": lock,
        "src/app.py": app,
    }


def _pip_manifests() -> dict[str, bytes]:
    requirements = b"requests==2.0\n"
    app = b"def main() -> None:\n    return None\n"
    return {
        "requirements.txt": requirements,
        "requirements-dev.txt": requirements,
        "requirements-test.txt": requirements,
        "sub/requirements.txt": requirements,
        "sub/requirements-dev.txt": requirements,
        "src/app.py": app,
    }


def _mixed_logging(log_count: int = 6, print_count: int = 6) -> bytes:
    calls = "".join(f'    logging.info("log {i} %s", value)\n' for i in range(1, log_count + 1))
    calls += "".join(f'    print("print {i}", value)\n' for i in range(1, print_count + 1))
    return f"import logging\n\n\ndef run(value: str) -> None:\n{calls}".encode()


def _one_fstring() -> bytes:
    return b'def label(value: int) -> str:\n    return f"value {value}"\n'


def _fixtures() -> tuple[Fixture, ...]:
    fixtures: list[Fixture] = []
    cells = (
        (
            "logging",
            "Use logging, not print.",
            {"src/app.py": _logging_calls()},
            {"src/app.py": _print_calls()},
        ),
        (
            "http-client",
            "Use requests for HTTP calls.",
            {"src/app.py": _requests_calls()},
            {"src/app.py": _urllib_calls()},
        ),
        (
            "test-framework",
            "Use pytest, not unittest.",
            {"tests/test_app.py": _pytest_functions()},
            {"tests/test_app.py": _unittest_classes()},
        ),
        (
            "money",
            "Store money as integer cents.",
            {"src/app.py": _money_ints()},
            {"src/app.py": _money_floats()},
        ),
        (
            "string-format",
            "Use f-strings for string formatting.",
            {"src/app.py": _fstring_labels()},
            {"src/app.py": _format_labels()},
        ),
        (
            "exceptions",
            "Do not use bare except.",
            {"src/app.py": _except_blocks(bare=False)},
            {"src/app.py": _except_blocks(bare=True)},
        ),
        (
            "type-hints",
            "Always use type hints.",
            {"src/app.py": _annotated_functions()},
            {"src/app.py": _unannotated_functions()},
        ),
        (
            "package-manager",
            "Use uv for dependencies.",
            _uv_manifests(),
            _pip_manifests(),
        ),
    )
    for checker, rule, holds_files, stale_files in cells:
        fixtures.append(
            Fixture(f"{checker}/holds-01", (Label(checker, rule, "Holds"),), holds_files)
        )
        fixtures.append(
            Fixture(f"{checker}/stale-01", (Label(checker, rule, "Stale"),), stale_files)
        )
    fixtures.extend(
        (
            Fixture(
                "n1-5/ambiguous",
                (Label(None, "Use requests and pytest.", "Not verifiable"),),
                {"src/app.py": _requests_calls(), "tests/test_app.py": _pytest_functions()},
            ),
            Fixture(
                "n1-5/conflict",
                (
                    Label("logging", "Use logging, not print.", "Contested"),
                    Label("logging", "Use print, not logging.", "Contested"),
                ),
                {"src/app.py": _mixed_logging()},
            ),
            Fixture(
                "n1-5/insufficient",
                (
                    Label(
                        "string-format",
                        "Use f-strings for string formatting.",
                        "Insufficient data",
                    ),
                ),
                {"src/app.py": _one_fstring()},
            ),
            Fixture(
                "n1-5/non-stale",
                (Label("logging", "Use logging, not print.", "Contested"),),
                {"src/app.py": _mixed_logging(print_count=4)},
            ),
        )
    )
    return tuple(fixtures)


FIXTURES: tuple[Fixture, ...] = _fixtures()


def _agents_md(labels: tuple[Label, ...]) -> bytes:
    lines = ["# Agent instructions", ""]
    lines.extend(f"- {label.rule_text}" for label in labels)
    return ("\n".join(lines) + "\n").encode()


def _config(labels: tuple[Label, ...]) -> bytes:
    text = HISTORY_CONFIG
    if any(label.checker == "money" for label in labels):
        text += "\ncheckers:\n  money:\n    enabled: true\n"
    return text.encode()


def _files(fixture: Fixture) -> dict[str, bytes]:
    files = {
        "AGENTS.md": _agents_md(fixture.labels),
        ".conventiondrift.yml": _config(fixture.labels),
    }
    files.update(fixture.files)
    return files


def _entry(fixture: Fixture) -> dict[str, object]:
    return {
        "id": f"synthetic/{fixture.rel}",
        "kind": "synthetic",
        "path": f"eval/synthetic/{fixture.rel}",
        "url": None,
        "sha": None,
        "mode": "scan",
        "instruction_files": ["AGENTS.md"],
        "labels": [
            {
                "checker": label.checker,
                "file": "AGENTS.md",
                "rule_text": label.rule_text,
                "expected": label.expected,
            }
            for label in fixture.labels
        ],
        "label_provenance": {
            "labeled_by": "Software Tester",
            "labeled_at": LABELED_AT,
            "blind": True,
            "method": "read the instruction file and fixture code before running the tool",
        },
    }


def _force_rmtree(path: Path) -> None:
    def onerror(func: object, name: str, _exc: object) -> None:
        os.chmod(name, stat.S_IWRITE)
        func(name)  # type: ignore[operator]

    shutil.rmtree(path, onerror=onerror)


def _git_env(config: Path) -> dict[str, str]:
    env = {**os.environ}
    for name in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    ):
        env.pop(name, None)
    env.update(
        {
            "GIT_AUTHOR_NAME": IDENT_NAME,
            "GIT_AUTHOR_EMAIL": IDENT_EMAIL,
            "GIT_COMMITTER_NAME": IDENT_NAME,
            "GIT_COMMITTER_EMAIL": IDENT_EMAIL,
            "GIT_AUTHOR_DATE": FIXED_DATE,
            "GIT_COMMITTER_DATE": FIXED_DATE,
            "GIT_CONFIG_GLOBAL": str(config),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_TERMINAL_PROMPT": "0",
            "LC_ALL": "C",
            "TZ": "UTC",
        }
    )
    return env


def _git(repo: Path, args: list[str], env: Mapping[str, str]) -> None:
    command = [
        "git",
        "-C",
        str(repo),
        "-c",
        f"user.name={IDENT_NAME}",
        "-c",
        f"user.email={IDENT_EMAIL}",
        "-c",
        "commit.gpgsign=false",
        "-c",
        "core.autocrlf=false",
        "-c",
        "core.filemode=false",
        "-c",
        "init.defaultObjectFormat=sha1",
        *args,
    ]
    result = subprocess.run(  # noqa: S603 - git from PATH is the tool under test
        command, capture_output=True, text=True, env=dict(env)
    )
    if result.returncode:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")


def _commit_fixture(repo: Path, rel: str, config: Path) -> None:
    env = _git_env(config)
    _git(repo, ["init", "-q", "-b", "main"], env)
    _git(repo, ["add", "-A"], env)
    _git(repo, ["commit", "-q", "--no-verify", "-m", f"eval fixture: {rel}"], env)


def generate(out: Path) -> None:
    """Write ``out/synthetic`` and ``out/manifest.json``; deterministic for a fixed tree."""
    out = Path(out)
    synthetic = out / "synthetic"
    if synthetic.exists():
        _force_rmtree(synthetic)
    out.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="cd-eval-git-") as temp:
        config = Path(temp) / "gitconfig"
        config.write_text("", encoding="utf-8")
        for fixture in FIXTURES:
            dest = synthetic.joinpath(*fixture.rel.split("/"))
            dest.mkdir(parents=True, exist_ok=True)
            for name, data in _files(fixture).items():
                path = dest.joinpath(*name.split("/"))
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            _commit_fixture(dest, fixture.rel, config)
            entries.append(_entry(fixture))
    manifest = {
        "schema_version": 1,
        "entries": sorted(entries, key=lambda entry: str(entry["id"])),
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="write here (default: eval/)")
    args = parser.parse_args(argv)
    generate(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
