#!/usr/bin/env python3
"""Deterministic generator for the CON-33 synthetic evaluation fixtures.

Eight checkers: three Stale cells and one cell for each of the other five
verdicts (Holds, Migrating, Contested, Insufficient data, Not verifiable), plus
the four AC-N1.5 doubtful-evidence shapes. Every fixture is a tiny git
repository with an instruction file, fixed author and committer dates, and code
or manifests whose sites decide the rule.

Migrating fixtures have two commits: an old commit dated 2010-01-01, outside any
3650-day window, and a fixed 2026-12-01 commit that adds the recent sites. The
``history-days: 3650`` pin keeps the fixed date inside the window for about ten
years from 2026-12-01; the old commit stays outside it.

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

__all__ = ["DEFAULT_OUT", "FIXED_DATE", "OLD_DATE", "Fixture", "Label", "generate", "main"]

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT: Path = REPO_ROOT / "eval"
FIXED_DATE = "2026-12-01T00:00:00Z"
OLD_DATE = "2010-01-01T00:00:00Z"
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
    """One generated fixture: its id below ``synthetic/``, labels, files, and commits."""

    rel: str
    labels: tuple[Label, ...]
    files: Mapping[str, bytes]
    stages: tuple[tuple[str, Mapping[str, bytes]], ...] = ()
    """The commits, oldest first, as (date, full file map). Empty means one fixed commit."""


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


def _logging_mixed(follow: int, contra: int) -> bytes:
    calls = "".join(f'    print("site {i}", value)\n' for i in range(1, contra + 1))
    calls += "".join(f'    logging.info("site {i} %s", value)\n' for i in range(1, follow + 1))
    return f"import logging\n\n\ndef run(value: str) -> None:\n{calls}".encode()


def _requests_mixed(follow: int, contra: int) -> bytes:
    calls = "".join(f'    urllib.request.urlopen(url + "/{i}")\n' for i in range(1, contra + 1))
    calls += "".join(f'    requests.get(url + "/{i}")\n' for i in range(1, follow + 1))
    header = "import requests\nimport urllib.request\n\n\ndef fetch(url: str) -> None:\n"
    return f"{header}{calls}".encode()


def _test_framework_mixed(follow: int, contra: int) -> bytes:
    blocks = [
        f"class Test{i}(unittest.TestCase):\n"
        f"    def test_{i}(self) -> None:\n"
        f"        self.assertTrue(True)"
        for i in range(1, contra + 1)
    ]
    blocks.extend(f"def test_{i}() -> None:\n    assert True" for i in range(1, follow + 1))
    body = "\n\n\n".join(blocks) + "\n"
    if contra:
        body = "import unittest\n\n\n" + body
    return body.encode()


MONEY_NAMES = (
    "price",
    "total",
    "amount",
    "cost",
    "fee",
    "tax",
    "balance",
    "payment",
    "refund",
    "discount",
)


def _money_mixed(follow: int, contra: int) -> bytes:
    lines = "".join(f"    {MONEY_NAMES[i]} = {1.5 + i}\n" for i in range(contra))
    lines += "".join(
        f"    {MONEY_NAMES[contra + i]}_cents = {100 * (i + 1)}\n" for i in range(follow)
    )
    return f"def totals() -> None:\n{lines}".encode()


def _percent_labels(count: int) -> bytes:
    lines = "".join(f'        "site {i} %s" % value,\n' for i in range(1, count + 1))
    return ("def labels(value: int) -> list[str]:\n    return [\n" + lines + "    ]\n").encode()


def _string_format_mixed(follow: int, contra: int) -> bytes:
    lines = "".join(f'        "site {i} {{}}".format(value),\n' for i in range(1, contra + 1))
    lines += "".join(f'        f"site {i} {{value}}",\n' for i in range(1, follow + 1))
    return ("def labels(value: int) -> list[str]:\n    return [\n" + lines + "    ]\n").encode()


def _except_mixed(follow: int, contra: int, *, broad: bool = False) -> bytes:
    handler = "    except Exception:\n" if broad else "    except:\n"
    blocks = [
        f"def parse_{i}(value: str) -> int:\n"
        "    try:\n"
        "        return int(value)\n"
        f"{handler}"
        f"        return {i}"
        for i in range(1, contra + 1)
    ]
    blocks.extend(
        f"def parse_ok_{i}(value: str) -> int:\n"
        "    try:\n"
        "        return int(value)\n"
        "    except ValueError:\n"
        f"        return {i}"
        for i in range(1, follow + 1)
    )
    return ("\n\n\n".join(blocks) + "\n").encode()


def _type_hints_mixed(follow: int, contra: int) -> bytes:
    blocks = [f"def f{i}(value):\n    return value + {i}" for i in range(1, contra + 1)]
    blocks.extend(
        f"def g{i}(value: int) -> int:\n    return value + {i}" for i in range(1, follow + 1)
    )
    return ("\n\n\n".join(blocks) + "\n").encode()


def _pm_files(uv_count: int, pip_count: int) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for i in range(uv_count):
        path = "uv.lock" if i == 0 else f"pkg{i}/uv.lock"
        files[path] = b"version = 1\n"
    for i in range(pip_count):
        files[f"req{i}/requirements.txt"] = b"requests==2.0\n"
    files["src/app.py"] = b"def main() -> None:\n    return None\n"
    return files


def _fixtures() -> tuple[Fixture, ...]:
    fixtures: list[Fixture] = []
    cells = (
        (
            "logging",
            "Use logging, not print.",
            {"src/app.py": _logging_calls()},
            {"src/app.py": _print_calls()},
            ("Avoid print.", {"src/app.py": _print_calls()}),
            ("Never use print.", {"src/app.py": _print_calls()}),
            {"src/app.py": _logging_mixed(1, 6)},
            {"src/app.py": _logging_mixed(4, 6)},
            {"src/app.py": _logging_mixed(4, 6)},
            {"src/app.py": _logging_mixed(1, 1)},
            "Print never in library code.",
            {"src/app.py": _print_calls(2)},
        ),
        (
            "http-client",
            "Use requests for HTTP calls.",
            {"src/app.py": _requests_calls()},
            {"src/app.py": _urllib_calls()},
            ("Prefer httpx over requests.", {"src/app.py": _requests_calls()}),
            ("Never use urllib for HTTP.", {"src/app.py": _urllib_calls()}),
            {"src/app.py": _requests_mixed(1, 6)},
            {"src/app.py": _requests_mixed(4, 6)},
            {"src/app.py": _requests_mixed(4, 6)},
            {"src/app.py": _requests_mixed(1, 1)},
            "httpx is better than requests.",
            {"src/app.py": _requests_calls(2)},
        ),
        (
            "test-framework",
            "Use pytest, not unittest.",
            {"tests/test_app.py": _pytest_functions()},
            {"tests/test_app.py": _unittest_classes()},
            ("Avoid unittest.", {"tests/test_app.py": _unittest_classes()}),
            ("Prefer pytest over unittest.", {"tests/test_app.py": _unittest_classes()}),
            {"tests/test_app.py": _test_framework_mixed(1, 6)},
            {"tests/test_app.py": _test_framework_mixed(4, 6)},
            {"tests/test_app.py": _test_framework_mixed(4, 6)},
            {"tests/test_app.py": _test_framework_mixed(1, 1)},
            "pytest or unittest.",
            {"tests/test_app.py": _pytest_functions(2)},
        ),
        (
            "money",
            "Store money as integer cents.",
            {"src/app.py": _money_ints()},
            {"src/app.py": _money_floats()},
            ("Store money as integer cents.", {"src/app.py": _money_mixed(0, 6)}),
            ("Store money as integer cents.", {"src/app.py": _money_mixed(0, 6)}),
            {"src/app.py": _money_mixed(1, 6)},
            {"src/app.py": _money_mixed(4, 6)},
            {"src/app.py": _money_mixed(4, 6)},
            {"src/app.py": _money_mixed(1, 1)},
            "Store money as Decimal.",
            {"src/app.py": _money_mixed(0, 2)},
        ),
        (
            "string-format",
            "Use f-strings for string formatting.",
            {"src/app.py": _fstring_labels()},
            {"src/app.py": _format_labels()},
            ("Use f-strings, not .format().", {"src/app.py": _format_labels()}),
            ("Don't use the % operator.", {"src/app.py": _percent_labels(6)}),
            {"src/app.py": _string_format_mixed(1, 6)},
            {"src/app.py": _string_format_mixed(4, 6)},
            {"src/app.py": _string_format_mixed(4, 6)},
            {"src/app.py": _string_format_mixed(1, 1)},
            "Log messages are f-strings.",
            {"src/app.py": _fstring_labels(2)},
        ),
        (
            "exceptions",
            "Do not use bare except.",
            {"src/app.py": _except_blocks(bare=False)},
            {"src/app.py": _except_blocks(bare=True)},
            ("Never catch Exception.", {"src/app.py": _except_mixed(0, 6, broad=True)}),
            (
                "Do not use bare except or catch Exception.",
                {"src/app.py": _except_mixed(0, 6)},
            ),
            {"src/app.py": _except_mixed(1, 6)},
            {"src/app.py": _except_mixed(4, 6)},
            {"src/app.py": _except_mixed(4, 6)},
            {"src/app.py": _except_mixed(1, 1)},
            "Always catch Exception.",
            {"src/app.py": _except_mixed(0, 2, broad=True)},
        ),
        (
            "type-hints",
            "Always use type hints.",
            {"src/app.py": _annotated_functions()},
            {"src/app.py": _unannotated_functions()},
            ("Use type annotations.", {"src/app.py": _unannotated_functions()}),
            ("Always add type hints.", {"src/app.py": _unannotated_functions()}),
            {"src/app.py": _type_hints_mixed(1, 6)},
            {"src/app.py": _type_hints_mixed(4, 6)},
            {"src/app.py": _type_hints_mixed(4, 6)},
            {"src/app.py": _type_hints_mixed(1, 1)},
            "Use type hints in public APIs.",
            {"src/app.py": _annotated_functions(2)},
        ),
        (
            "package-manager",
            "Use uv for dependencies.",
            _uv_manifests(),
            _pip_manifests(),
            ("Use Poetry for dependencies.", _pm_files(6, 0)),
            ("Never use pip.", _pm_files(0, 6)),
            _pm_files(1, 6),
            _pm_files(4, 6),
            _pm_files(4, 6),
            _pm_files(1, 1),
            "Use pip-tools for dependencies.",
            _pm_files(0, 2),
        ),
    )
    for (
        checker,
        rule,
        holds_files,
        stale_files,
        stale_two,
        stale_three,
        migrating_old,
        migrating_final,
        contested_files,
        insufficient_files,
        nv_rule,
        nv_files,
    ) in cells:
        fixtures.append(
            Fixture(f"{checker}/holds-01", (Label(checker, rule, "Holds"),), holds_files)
        )
        fixtures.append(
            Fixture(f"{checker}/stale-01", (Label(checker, rule, "Stale"),), stale_files)
        )
        fixtures.append(
            Fixture(f"{checker}/stale-02", (Label(checker, stale_two[0], "Stale"),), stale_two[1])
        )
        fixtures.append(
            Fixture(
                f"{checker}/stale-03", (Label(checker, stale_three[0], "Stale"),), stale_three[1]
            )
        )
        fixtures.append(
            Fixture(
                f"{checker}/migrating-01",
                (Label(checker, rule, "Migrating"),),
                migrating_final,
                stages=((OLD_DATE, migrating_old), (FIXED_DATE, migrating_final)),
            )
        )
        fixtures.append(
            Fixture(
                f"{checker}/contested-01", (Label(checker, rule, "Contested"),), contested_files
            )
        )
        fixtures.append(
            Fixture(
                f"{checker}/insufficient-01",
                (Label(checker, rule, "Insufficient data"),),
                insufficient_files,
            )
        )
        fixtures.append(
            Fixture(
                f"{checker}/not-verifiable-01",
                (Label(None, nv_rule, "Not verifiable"),),
                nv_files,
            )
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


def _files(fixture: Fixture, stage: Mapping[str, bytes] | None = None) -> dict[str, bytes]:
    files = {
        "AGENTS.md": _agents_md(fixture.labels),
        ".conventiondrift.yml": _config(fixture.labels),
    }
    files.update(fixture.files if stage is None else stage)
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


def _git_env(config: Path, date: str) -> dict[str, str]:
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
            "GIT_AUTHOR_DATE": date,
            "GIT_COMMITTER_DATE": date,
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


def _init_fixture(repo: Path, config: Path, date: str) -> None:
    _git(repo, ["init", "-q", "-b", "main"], _git_env(config, date))


def _commit_fixture(repo: Path, rel: str, config: Path, date: str) -> None:
    env = _git_env(config, date)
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
            stages = fixture.stages or ((FIXED_DATE, fixture.files),)
            for index, (date, stage) in enumerate(stages):
                if index == 0:
                    _init_fixture(dest, config, date)
                for name, data in _files(fixture, stage).items():
                    path = dest.joinpath(*name.split("/"))
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
                _commit_fixture(dest, fixture.rel, config, date)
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
