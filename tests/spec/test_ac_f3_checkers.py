"""Black-box AC-F3 spec tests (CON-30 PR 2): the eight checkers (SPEC.md §7.3).

Every expected count is taken from the SPEC.md AC text, not from the checker code:
the 7/3, 3/4, 6/2, 3/1, 4/3, 5/2 and 4/2 pairs of AC-F3.2-F3.8, the manifest
evidence of AC-F3.9, the sentinel of AC-F3.10, the default-exclude families of
AC-F3.11, the script contexts of AC-F3.12, the skipped-file report of
AC-F3.13/AC-E.14 and the two money branches of AC-F3.14.

CLI cases run ``python -m conventiondrift scan --format json`` as a subprocess (the
``test_cli_contract.py`` pattern); the Action cases (F3.14) drive ``action.main`` against
the testkit's fake GitHub. Fixtures are built per AC with ``fixtures.gitrepo.GitRepo``.
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

from conventiondrift import action
from conventiondrift.checkers import REGISTRY
from conventiondrift.checkers.money.sites import MONEY_WORDS
from conventiondrift_testkit.fake_gh import FakeGitHub
from conventiondrift_testkit.report_sites import decode_sites, site_count
from fixtures.gitrepo import GitRepo
from unit import action_support

BASE_DATE = "2026-01-01T12:00:00+00:00"
HEAD_DATE = "2026-01-02T12:00:00+00:00"

MONEY_ON = "version: 1\ncheckers:\n  money:\n    enabled: true\n"

# SPEC.md §7.3: the eight checkers, money included.
EXPECTED_CHECKERS = {
    "http-client",
    "logging",
    "test-framework",
    "string-format",
    "exceptions",
    "type-hints",
    "package-manager",
    "money",
}

# One rule per checker, in the F3.1 fixture's line order; the checker ids of the pairs
# follow the rule text.
F3_1_RULES = (
    ("Use logging, not print.", "logging"),
    ("Use httpx for HTTP calls.", "http-client"),
    ("Use pytest, not unittest.", "test-framework"),
    ("Store money as integer cents.", "money"),
    ("Use f-strings for string formatting.", "string-format"),
    ("Do not use bare except.", "exceptions"),
    ("Always use type hints.", "type-hints"),
    ("Use pip for dependencies.", "package-manager"),
)

F3_1_CODE: dict[str, str] = {
    "src/logmod.py": (
        "import logging\nlogger = logging.getLogger(__name__)\nprint('x')\nlogging.info('x')\n"
    ),
    "src/http.py": (
        "import httpx\nimport requests\nhttpx.get('http://x')\nrequests.get('http://x')\n"
    ),
    "tests/test_sample.py": (
        "import unittest\n\n\nclass Sample(unittest.TestCase):\n"
        "    def test_inner(self) -> None:\n        pass\n\n\n"
        "def test_one() -> None:\n    pass\n"
    ),
    "src/money_value.py": "price = 1.5\n",
    "src/fmt.py": "value = '{0}'.format(1)\nf'{value}'\n",
    "src/exc.py": (
        "try:\n    pass\nexcept ValueError:\n    pass\ntry:\n    pass\nexcept:\n    pass\n"
    ),
    "src/hints.py": (
        "def annotated(value: int) -> int:\n    return value\n\n\n"
        "def bare(value):\n    return value\n"
    ),
    "requirements.txt": "requests\n",
}


def _repo(root: Path, name: str, files: dict[str, str | bytes]) -> GitRepo:
    repo = GitRepo.init(root / name)
    repo.commit_files("initial", files, date=BASE_DATE)
    return repo


def _clean_env(home: Path) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("PYTHON", "GIT_", "GITHUB_", "COVERAGE", "CONVENTIONDRIFT"))
        and "API_KEY" not in k
        and not k.endswith("_TOKEN")
    }
    # See test_ac_f4_window._clean_env: pin the checkout, not an installed copy.
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    home.mkdir(parents=True, exist_ok=True)
    env["HOME"] = str(home)
    env["PYTHONUTF8"] = "1"
    return env


def _scan(repo: GitRepo, tmp_path: Path, *extra: str) -> tuple[int, dict[str, Any], str]:
    """Run the real CLI; return (exit code, JSON report, summary text)."""
    out = tmp_path / "report.json"
    summary = tmp_path / "summary.md"
    proc = subprocess.run(  # noqa: S603 - argv list, no shell
        [
            sys.executable,
            "-m",
            "conventiondrift",
            "scan",
            "--repo",
            str(repo.path),
            "--format",
            "json",
            "--output",
            str(out),
            "--summary-out",
            str(summary),
            *extra,
        ],
        cwd=tmp_path,
        env=_clean_env(tmp_path / "home"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    doc = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    text = summary.read_text(encoding="utf-8") if summary.exists() else ""
    return proc.returncode, doc, text


def _scan_json(repo: GitRepo, tmp_path: Path) -> dict[str, Any]:
    code, doc, _ = _scan(repo, tmp_path)
    assert code == 0, f"scan failed with {code}"
    return doc


def _only_rule(doc: dict[str, Any], checker: str | None = None) -> dict[str, Any]:
    rules = [r for r in doc["rules"] if checker is None or r["checker"] == checker]
    assert len(rules) == 1, (
        f"expected one {checker} rule, got {[(r['line'], r['checker']) for r in doc['rules']]}"
    )
    return rules[0]


def _counts(rule: dict[str, Any]) -> tuple[int, int, int, int]:
    side = rule["head"]
    return (
        side["overall"]["following"],
        side["overall"]["contradicting"],
        side["overall"]["relevant"],
        site_count(side["sites"]),
    )


# --- AC-F3.1: every checker reports both counts and a matching site list ------------------------


F3_1_CASES: tuple[tuple[str, str, dict[str, str | bytes], int, int], ...] = (
    (
        "logging",
        "Use logging, not print.",
        {
            "src/logmod.py": (
                "import logging\nlogger = logging.getLogger(__name__)\n"
                "logging.info('x')\nprint('x')\n"
            )
        },
        1,
        1,
    ),
    (
        "http-client",
        "Use httpx for HTTP calls.",
        {"src/http_m.py": "import httpx\nimport requests\nhttpx.get('u')\nrequests.get('u')\n"},
        1,
        1,
    ),
    (
        "test-framework",
        "Use pytest, not unittest.",
        {
            "tests/test_tf.py": (
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_a(self) -> None:\n        pass\n\n\n"
                "def test_b() -> None:\n    pass\n"
            )
        },
        1,
        1,
    ),
    (
        "money",
        "Store money as integer cents.",
        {"src/money_m.py": "price = 1.5\ntotal_cents = 100\n"},
        1,
        1,
    ),
    (
        "string-format",
        "Use f-strings for string formatting.",
        {"src/fmt_m.py": "value = 1\nf'{value}'\n'{}'.format(value)\n"},
        1,
        1,
    ),
    (
        "exceptions",
        "Do not use bare except.",
        {
            "src/exc_m.py": (
                "try:\n    pass\nexcept ValueError:\n    pass\ntry:\n    pass\nexcept:\n    pass\n"
            )
        },
        1,
        1,
    ),
    (
        "type-hints",
        "Always use type hints.",
        {
            "src/hints_m.py": (
                "def a(value: int) -> int:\n    return value\n\n\ndef b(value):\n    return value\n"
            )
        },
        1,
        1,
    ),
    (
        "package-manager",
        "Use pip for dependencies.",
        {"requirements.txt": "requests\n", "src/app.py": "value = 1\n"},
        1,
        0,
    ),
)


def test_ac_f3_1_every_checker_counts_match_its_site_list(tmp_path: Path) -> None:
    """AC-F3.1: each checker's following, contradicting and site list agree.

    One fixture per checker (no combined repo, no minimum site count): one site that
    follows the rule and one that contradicts it, both designed above.
    """
    assert {checker.id for checker in REGISTRY} == EXPECTED_CHECKERS
    for checker_id, rule_text, files, following, contradicting in F3_1_CASES:
        body: dict[str, str | bytes] = {"AGENTS.md": f"- {rule_text}\n", **files}
        if checker_id == "money":
            body[".conventiondrift.yml"] = MONEY_ON
        doc = _scan_json(_repo(tmp_path, f"f3_1_{checker_id}", body), tmp_path)
        rule = _only_rule(doc, checker_id)
        got_following, got_contradicting, relevant, sites = _counts(rule)
        assert (got_following, got_contradicting) == (following, contradicting), (
            f"AC-F3.1: {checker_id} counts are the designed {following}/{contradicting}"
        )
        assert sites == relevant == following + contradicting, (
            f"AC-F3.1: {checker_id} lists one site per counted site"
        )


# --- AC-F3.2: logging ---------------------------------------------------------------------------


def test_ac_f3_2_logging_counts_7_and_3(tmp_path: Path) -> None:
    code = "import logging\nlogger = logging.getLogger(__name__)\n"
    code += "".join(f"print('x{i}')\n" for i in range(3))
    code += "logging.info('a')\nlogging.warning('a')\nlogger.warning('a')\nlogger.info('a')\n"
    code += "logging.error('a')\nlogging.debug('a')\nlogger.error('a')\n"
    files: dict[str, str | bytes] = {"AGENTS.md": "- Use logging, not print.\n", "src/m.py": code}
    doc = _scan_json(_repo(tmp_path, "f3_2", files), tmp_path)

    following, contradicting, relevant, sites = _counts(_only_rule(doc, "logging"))
    assert (following, contradicting) == (7, 3), "AC-F3.2: following = 7, contradicting = 3"
    assert sites == relevant == 10


# --- AC-F3.3: HTTP client -----------------------------------------------------------------------


def test_ac_f3_3_http_client_counts_3_and_4(tmp_path: Path) -> None:
    code = (
        "import aiohttp\nimport httpx\nimport requests\nimport urllib.request\n\n"
        "requests.get('http://x')\nrequests.get('http://x')\n"
        "httpx.get('http://x')\nhttpx.get('http://x')\nhttpx.get('http://x')\n"
        "aiohttp.ClientSession()\nurllib.request.urlopen('http://x')\n"
    )
    files: dict[str, str | bytes] = {
        "AGENTS.md": "- Use httpx for HTTP calls.\n",
        "src/http_client.py": code,
    }
    doc = _scan_json(_repo(tmp_path, "f3_3", files), tmp_path)

    following, contradicting, _, _ = _counts(_only_rule(doc, "http-client"))
    assert (following, contradicting) == (3, 4), "AC-F3.3: following = 3, contradicting = 4"


# --- AC-F3.4: test framework --------------------------------------------------------------------


def test_ac_f3_4_test_framework_counts_6_and_2(tmp_path: Path) -> None:
    files: dict[str, str | bytes] = {
        "AGENTS.md": "- Use pytest, not unittest.\n",
        "tests/test_a.py": (
            "import unittest\n\n\nclass A(unittest.TestCase):\n"
            "    def test_x(self) -> None:\n        pass\n\n\n"
            "def test_one() -> None:\n    pass\n\n\n"
            "def test_two() -> None:\n    pass\n\n\n"
            "def test_three() -> None:\n    pass\n"
        ),
        "tests/test_b.py": (
            "import unittest\n\n\nclass B(unittest.TestCase):\n"
            "    def test_y(self) -> None:\n        pass\n\n\n"
            "def test_four() -> None:\n    pass\n\n\n"
            "def test_five() -> None:\n    pass\n\n\n"
            "def test_six() -> None:\n    pass\n"
        ),
    }
    doc = _scan_json(_repo(tmp_path, "f3_4", files), tmp_path)

    following, contradicting, _, _ = _counts(_only_rule(doc, "test-framework"))
    assert (following, contradicting) == (6, 2), "AC-F3.4: following = 6, contradicting = 2"


# --- AC-F3.5: money type ------------------------------------------------------------------------


def test_ac_f3_5_money_counts_3_and_1_and_runs_the_full_list(tmp_path: Path) -> None:
    exact: dict[str, str | bytes] = {
        "AGENTS.md": "- Store money as integer cents.\n",
        ".conventiondrift.yml": MONEY_ON,
        "src/money.py": (
            "from decimal import Decimal\n"
            "price = 9.99\ntotal_cents = 999\namount = Decimal('1.00')\ncost = 5\nname = 1.5\n"
        ),
    }
    rule = _only_rule(_scan_json(_repo(tmp_path, "f3_5", exact), tmp_path), "money")
    following, contradicting, _, _ = _counts(rule)
    assert (following, contradicting) == (3, 1), (
        "AC-F3.5: following = 3 (total_cents, amount, cost), contradicting = 1 (price)"
    )
    site_lines = {row[3] for row in decode_sites(rule["head"]["sites"])}
    assert 6 not in site_lines, "AC-F3.5: name = 1.5 is not a site"
    assert site_lines == {2, 3, 4, 5}

    # The document and the code must name the same list: parse I-8 off INTERFACES.md.
    document = (Path(__file__).resolve().parents[2] / "INTERFACES.md").read_text(encoding="utf-8")
    section = document.split("## I-8 Money-name list", 1)[1].split("## ", 1)[0]
    listed = section.split("fixed v1 list:", 1)[1].strip().split("\n\n", 1)[0]
    documented = set(re.findall(r"`([^`]+)`", listed))
    assert documented == set(MONEY_WORDS), (
        "AC-F3.5: INTERFACES I-8 and MONEY_WORDS name the same list"
    )

    # SPEC: "the test runs against the full list". Build one int assignment per word from the
    # implementation's list, so a word added to MONEY_WORDS is covered without a copied list.
    words = sorted(MONEY_WORDS)
    assert {"price", "amount", "total", "cost", "cents"} <= set(words)
    generated = "".join(f"money_{word}_{index} = 1\n" for index, word in enumerate(words))
    full: dict[str, str | bytes] = {
        "AGENTS.md": "- Store money as integer cents.\n",
        ".conventiondrift.yml": MONEY_ON,
        "src/all_money.py": generated,
    }
    rule = _only_rule(_scan_json(_repo(tmp_path, "f3_5_all", full), tmp_path), "money")
    following, contradicting, _relevant, sites = _counts(rule)
    assert (following, contradicting, sites) == (len(words), 0, len(words)), (
        "AC-F3.5: every word in the full I-8 list is a money name"
    )


# --- AC-F3.6: string formatting -----------------------------------------------------------------


def test_ac_f3_6_string_format_counts_4_and_3(tmp_path: Path) -> None:
    code = (
        "value = 1\n"
        "f'{value}'\nf'{value!r}'\nf'{value:>3}'\nf'a{value}b'\n"
        "'{}'.format(value)\n'{x}'.format(x=value)\n"
        "'%s' % value\n"
    )
    files: dict[str, str | bytes] = {
        "AGENTS.md": "- Use f-strings for string formatting.\n",
        "src/fmt.py": code,
    }
    doc = _scan_json(_repo(tmp_path, "f3_6", files), tmp_path)

    following, contradicting, _, _ = _counts(_only_rule(doc, "string-format"))
    assert (following, contradicting) == (4, 3), "AC-F3.6: following = 4, contradicting = 3"


# --- AC-F3.7: exception handling ----------------------------------------------------------------


def test_ac_f3_7_exceptions_counts_5_and_2(tmp_path: Path) -> None:
    code = "try:\n    pass\nexcept:\n    pass\ntry:\n    pass\nexcept Exception:\n    pass\n"
    code += "".join(
        "try:\n    pass\n" + clause + "\n    pass\n"
        for clause in ("except ValueError:", "except KeyError:") * 2
    )
    code += "try:\n    pass\nexcept ValueError:\n    pass\n"
    files: dict[str, str | bytes] = {
        "AGENTS.md": "- Do not use bare except or catch Exception.\n",
        "src/exc.py": code,
    }
    doc = _scan_json(_repo(tmp_path, "f3_7", files), tmp_path)

    following, contradicting, _, _ = _counts(_only_rule(doc, "exceptions"))
    assert (following, contradicting) == (5, 2), (
        "AC-F3.7: following = 5 specific handlers, contradicting = 2"
    )


# --- AC-F3.8: type hints ------------------------------------------------------------------------


def test_ac_f3_8_type_hints_counts_4_and_2(tmp_path: Path) -> None:
    code = (
        "def one(value: int) -> int:\n    return value\n\n\n"
        "def two(value: str) -> str:\n    return value\n\n\n"
        "def three(value: int):\n    return value\n\n\n"
        "def four(value: int = 0) -> None:\n    return None\n\n\n"
        "def five(value):\n    return value\n\n\n"
        "def six(value):\n    return value\n"
    )
    files: dict[str, str | bytes] = {
        "AGENTS.md": "- Always use type hints.\n",
        "src/hints.py": code,
    }
    doc = _scan_json(_repo(tmp_path, "f3_8", files), tmp_path)

    following, contradicting, _, _ = _counts(_only_rule(doc, "type-hints"))
    assert (following, contradicting) == (4, 2), "AC-F3.8: following = 4, contradicting = 2"


# --- AC-F3.9: package manager -------------------------------------------------------------------


def _package_rule(
    rule_text: str, files: dict[str, str | bytes], tmp_path: Path, name: str
) -> dict[str, Any]:
    doc = _scan_json(_repo(tmp_path, name, {"AGENTS.md": f"- {rule_text}\n", **files}), tmp_path)
    return _only_rule(doc, "package-manager")


def test_ac_f3_9_package_manager_evidence(tmp_path: Path) -> None:
    # The uv-vs-Poetry fixture: the rule asks for Poetry, the repo is uv, so uv.lock is the
    # contradicting evidence and there is nothing following.
    uv_rule = _package_rule(
        "Use Poetry for dependencies.",
        {
            "pyproject.toml": "[tool.uv]\ndev-dependencies = []\n",
            "uv.lock": "# lock\n",
            "src/app.py": "value = 1\n",
        },
        tmp_path,
        "f3_9_uv",
    )
    following, contradicting, _, _sites = _counts(uv_rule)
    assert following == 0 and contradicting >= 1, (
        "AC-F3.9: nothing follows a Poetry rule in a uv repo"
    )
    uv_rows = decode_sites(uv_rule["head"]["sites"])
    assert "uv.lock" in {row[1] for row in uv_rows}, (
        "AC-F3.9: the JSON names uv.lock as a contradicting site"
    )
    assert not any(row[2] for row in uv_rows if row[1] == "uv.lock")

    managers = {
        "pip": ({"requirements.txt": "requests\n"}, "Use pip for dependencies."),
        "poetry": (
            {"pyproject.toml": "[tool.poetry]\nname = 'x'\n", "poetry.lock": "# lock\n"},
            "Use Poetry for dependencies.",
        ),
        "uv": (
            {"pyproject.toml": "[tool.uv]\ndev-dependencies = []\n", "uv.lock": "# lock\n"},
            "Use uv for dependencies.",
        ),
        "pdm": ({"pdm.lock": "# lock\n"}, "Use PDM for dependencies."),
    }
    for manager, (files, text) in managers.items():
        rule = _package_rule(
            text, {**files, "src/app.py": "value = 1\n"}, tmp_path, f"f3_9_{manager}"
        )
        following, contradicting, _, _ = _counts(rule)
        assert following >= 1, f"AC-F3.9: {manager}'s own files are following evidence"
        assert contradicting == 0, f"AC-F3.9: {manager} has no contradicting evidence"
        lockfile = {
            "pip": "requirements.txt",
            "poetry": "poetry.lock",
            "uv": "uv.lock",
            "pdm": "pdm.lock",
        }[manager]
        rows = decode_sites(rule["head"]["sites"])
        assert any(row[1] == lockfile and row[2] for row in rows), (
            f"AC-F3.9: the lockfile {lockfile} itself is a following site"
        )


# --- AC-F3.10: checkers never run repository code -----------------------------------------------


def test_ac_f3_10_repo_code_never_runs_no_sentinel(tmp_path: Path) -> None:
    sentinel = tmp_path / f"cd_sentinel_{uuid.uuid4().hex}"
    assert not sentinel.exists()
    trap = "import pathlib\n" + f"pathlib.Path({str(sentinel)!r}).write_text('executed')\n"
    files: dict[str, str | bytes] = {
        "AGENTS.md": "".join(f"- {text}\n" for text, _ in F3_1_RULES),
        ".conventiondrift.yml": MONEY_ON,
        **F3_1_CODE,
        "src/trap.py": trap,
    }
    doc = _scan_json(_repo(tmp_path, "f3_10", files), tmp_path)

    assert {r["checker"] for r in doc["rules"]} == EXPECTED_CHECKERS, (
        "AC-F3.10: every checker ran on the trap file"
    )
    assert not sentinel.exists(), "AC-F3.10: the repository code was never executed"


# --- AC-F3.11: default excludes -----------------------------------------------------------------

DEFAULT_EXCLUDE_PRINTS = "".join(f"print('x{i}')\n" for i in range(10))
LOGGER_SIX = "".join(f"logger.info('x{i}')\n" for i in range(6))


def test_ac_f3_11_default_excludes_count_only_src(tmp_path: Path) -> None:
    files: dict[str, str | bytes] = {
        "AGENTS.md": "- Use logging, not print.\n",
        "src/app.py": "import logging\nlogger = logging.getLogger(__name__)\n" + LOGGER_SIX,
    }
    # One path per exclude family the AC names: venvs, vendored, generated, build,
    # migrations, .git and node_modules (SPEC AC-F3.11).
    for family in (
        ".venv",
        "venv",
        "env",
        ".tox",
        ".nox",
        "vendor",
        "_vendor",
        "third_party",
        "build",
        "dist",
        "pkg.egg-info",
        "__pycache__",
        "site-packages",
        "migrations",
        "alembic/versions",
        "node_modules",
    ):
        files[f"{family}/x.py"] = DEFAULT_EXCLUDE_PRINTS
    files["app/migrations/0002.py"] = DEFAULT_EXCLUDE_PRINTS
    # A folder holding pyvenv.cfg is a venv whatever its name (the env/ case).
    for venv in (".venv", "venv", "env"):
        files[f"{venv}/pyvenv.cfg"] = "home = /usr\n"
    files["src/generated_mod.py"] = "# generated by tool\n# do not edit\n" + DEFAULT_EXCLUDE_PRINTS
    files["src/mod_pb2.py"] = DEFAULT_EXCLUDE_PRINTS
    files["src/mod_pb2_grpc.py"] = DEFAULT_EXCLUDE_PRINTS

    repo = _repo(tmp_path, "f3_11", files)
    # ``.git`` cannot be tracked by git itself; an untracked file under it exercises the
    # hard exclusion the same way, because scan mode walks the working tree.
    (repo.path / ".git" / "x.py").write_text(DEFAULT_EXCLUDE_PRINTS, encoding="utf-8")
    doc = _scan_json(repo, tmp_path)

    rule = _only_rule(doc, "logging")
    following, contradicting, relevant, _sites = _counts(rule)
    assert relevant == 6, "AC-F3.11: only the six logger calls in src/app.py are relevant"
    assert (following, contradicting) == (6, 0), "AC-F3.11: adherence is 100%"
    assert {row[1] for row in decode_sites(rule["head"]["sites"])} == {"src/app.py"}


# --- AC-F3.12: script and test contexts are not sites ------------------------------------------


def test_ac_f3_12_script_contexts_are_not_sites(tmp_path: Path) -> None:
    print_call = "print('x')\n"
    files: dict[str, str | bytes] = {
        "AGENTS.md": "- Use logging, not print.\n",
        "tests/test_x.py": print_call,
        "conftest.py": print_call,
        "scripts/run.py": print_call,
        "bin/tool.py": print_call,
        "cli.py": "if __name__ == '__main__':\n    " + print_call,
        "src/lib.py": "import logging\nlogger = logging.getLogger(__name__)\n"
        + "".join(f"logger.info('x{i}')\n" for i in range(5)),
        "tooldir/__init__.py": "",
        "tooldir/main.py": "def main():\n    print('entry')\n",
        "pyproject.toml": (
            "[project]\nname = 'x'\nversion = '0'\n[project.scripts]\ntool = 'tooldir.main:main'\n"
        ),
    }
    doc = _scan_json(_repo(tmp_path, "f3_12", files), tmp_path)

    rule = _only_rule(doc, "logging")
    _following, contradicting, relevant, _sites = _counts(rule)
    assert relevant == 5, "AC-F3.12: relevant sites = 5"
    assert contradicting == 0, "AC-F3.12: no print() in a script or test context is a site"
    assert {row[1] for row in decode_sites(rule["head"]["sites"])} == {"src/lib.py"}


# --- AC-F3.13 / AC-E.14: a file that does not parse is reported, not fatal ---------------------


def test_ac_f3_13_syntax_error_file_is_skipped_and_reported(tmp_path: Path) -> None:
    files: dict[str, str | bytes] = {
        "AGENTS.md": "- Use logging, not print.\n",
        "src/broken.py": "def f(:\n    pass\n",
        "src/good.py": "import logging\nlogger = logging.getLogger(__name__)\n"
        + "".join(f"logger.info('x{i}')\n" for i in range(5)),
    }
    repo = _repo(tmp_path, "f3_13", files)
    for fail_on in ("none", "new-stale", "any-stale"):
        code, doc, summary = _scan(repo, tmp_path, "--fail-on", fail_on)
        assert code == 0, f"AC-F3.13: the run succeeds under fail-on {fail_on}"
        assert "## Skipped files" in summary, f"AC-F3.13: summary heading under fail-on {fail_on}"
        section = summary.split("## Skipped files", 1)[1].split("## ", 1)[0]
        assert "src/broken.py" in section, f"AC-F3.13: the broken file is listed under {fail_on}"
        paths = [item["path"] for item in doc["skipped_files"]]
        assert len(paths) == len(set(paths)), f"AC-F3.13: one entry per path under {fail_on}"
        # The reason is the implementation's current choice, not a spec requirement.
        assert [item for item in doc["skipped_files"] if item["path"] == "src/broken.py"] == [
            {"path": "src/broken.py", "reason": "syntax error"}
        ], f"AC-F3.13: exactly one entry for the broken file under {fail_on}"
        rule = _only_rule(doc, "logging")
        rows = decode_sites(rule["head"]["sites"])
        files_seen = {row[1] for row in rows}
        assert files_seen == {"src/good.py"}, "AC-F3.13: the other files are analyzed"
        assert len(rows) == 5, "AC-F3.13: all five sites of the valid file"


# --- AC-F3.14: the money checker's two summary branches ----------------------------------------


def _money_pr_repo(tmp_path: Path, *, enabled: bool) -> GitRepo:
    files: dict[str, str | bytes] = {
        "AGENTS.md": "- Store money as integer cents.\n",
        "src/money.py": "value = 1\n",
        "src/app.py": "value = 1\n",
        "README.md": "base\n",
    }
    if enabled:
        files[".conventiondrift.yml"] = MONEY_ON
    repo = _repo(tmp_path, "f3_14_on" if enabled else "f3_14_off", files)
    # The ten contradicting sites are added by the head commit, so a rule that is evaluated
    # would annotate them: only the disabled branch's silence is meaningful.
    repo.commit_files(
        "head",
        {
            "README.md": "head\n",
            "src/money.py": "".join(f"price_{i} = 1.5\n" for i in range(10)),
        },
        date=HEAD_DATE,
    )
    return repo


def _action_money(tmp_path: Path, *, enabled: bool) -> tuple[int, str, str, dict[str, Any]]:
    repo = _money_pr_repo(tmp_path, enabled=enabled)
    fake = FakeGitHub()
    stdout = io.BytesIO()
    env = action_support.runner_env(tmp_path, repo.path, inputs={"sarif": "false"})
    components = fake.components(env=env, stdout=stdout)
    code = action.main(env=env, components=components)
    artifacts = action_support.artifacts(env)
    report = json.loads(artifacts["report.json"]) if "report.json" in artifacts else {}
    return code, action_support.summary(env), stdout.getvalue().decode("utf-8", "replace"), report


def test_ac_f3_14_money_summary_branches(tmp_path: Path) -> None:
    off_code, off_summary, off_stdout, off_report = _action_money(tmp_path, enabled=False)
    assert off_code == 0, "AC-F3.14: the default run succeeds"
    # The head side carries ten contradicting sites, so a warning here would mean the
    # checker ran; this assertion is the one that proves suppression.
    assert "::warning" not in off_stdout, "AC-F3.14: the disabled checker produces no warning"
    assert "experimental, off by default" in off_summary, (
        "AC-F3.14: the summary marks the money checker 'experimental, off by default'"
    )
    off_rules = off_report.get("rules", [])
    assert len(off_rules) == 1, "AC-F3.14: the rule is still listed"
    assert not decode_sites(off_rules[0]["head"]["sites"]), "AC-F3.14: the rule was not evaluated"

    on_code, on_summary, on_stdout, on_report = _action_money(tmp_path / "on", enabled=True)
    assert on_code == 0, "AC-F3.14: the enabled run succeeds"
    on_rules = on_report.get("rules", [])
    assert len(on_rules) == 1 and on_rules[0]["checker"] == "money", (
        "AC-F3.14: enabling the checker evaluates the rule"
    )
    rule_line = next(
        line for line in on_summary.splitlines() if "Store money as integer cents" in line
    )
    assert "experimental" in rule_line, "AC-F3.14: the summary labels the money result experimental"
    assert "::warning" in on_stdout, (
        "AC-F3.14: the control run annotates the head-side finding, so silence below is suppression"
    )
