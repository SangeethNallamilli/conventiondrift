"""AC-N1.5 spec half: doubtful evidence stays silent at every sink (T-049 slice S4).

The rule (REQ-8.1.5): a warning must never rest on doubtful evidence. This suite
builds one fixture per condition the AC names and drives the real Action entrypoint
over a real git repository with the stateful fake GitHub API, so the assertions sit
at the user-visible sinks rather than inside the renderer:

* no ``::warning`` workflow command (annotation),
* no comment body and no GitHub write of any kind,
* no rule carrying a finding case in the report,
* a summary that shows the doubtful verdict and never a warning entry,
* no Stale or new-Stale count for a standalone doubtful rule.

``conflict`` is the one case that also carries a pre-existing Stale rule: the pair
conflicts, so neither may warn, and a pre-existing Stale is not a PR warning.

The eval half of AC-N1.5 (synthetic corpus) is not claimed here.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from fixtures import builders as fx
from fixtures.gitrepo import GitRepo, days_before
from spec import output_support as out

T = fx.T
FINDING_CASES = frozenset({"made-stale-by-code", "stale-rule-added"})


def _py(lines: list[str]) -> str:
    """A Python module whose lines are the given statements."""
    return (
        '"""Fixture module."""\nimport logging\n\nlogger = logging.getLogger(__name__)\n\n\n'
        + "".join(f"{line}\n" for line in lines)
    )


def _logger(prefix: str, n: int) -> list[str]:
    return [f'logger.info("{prefix} {k}")' for k in range(1, n + 1)]


def _print(prefix: str, n: int) -> list[str]:
    return [f'print("{prefix} {k}")' for k in range(1, n + 1)]


def _http_module(requests_n: int, httpx_n: int) -> str:
    lines = ['"""HTTP calls."""', "import httpx", "import requests", ""]
    for k in range(1, requests_n + 1):
        lines += [f"def r{k}(url: str) -> object:", "    return requests.get(url)", "", ""]
    for k in range(1, httpx_n + 1):
        lines += [f"def h{k}(url: str) -> object:", "    return httpx.get(url)", "", ""]
    return "\n".join(lines)


def _tests_module(pytest_n: int, unittest_n: int) -> str:
    lines = ['"""Test module."""', "import pytest", "import unittest", ""]
    for k in range(1, pytest_n + 1):
        lines += [f"def test_p{k}():", "    assert True", "", ""]
    for k in range(1, unittest_n + 1):
        lines += [f"class U{k}(unittest.TestCase):", "    pass", "", ""]
    return "\n".join(lines)


def _repo_with_rule(
    root: Path,
    name: str,
    rule: str,
    base_files: dict[str, str],
    head_files: dict[str, str],
    *,
    head_date: dt.datetime,
) -> fx.Fixture:
    """A PR that starts from ``base_files`` and adds ``head_files`` at ``head_date``."""
    repo = GitRepo.init(root / name)
    repo.commit_files(
        f"{name}: base sites",
        {"AGENTS.md": f"- {rule}\n", **base_files},
        date=days_before(T, 200),
    )
    repo.start_pr_branch("feature", "main")
    repo.commit_files(f"{name}: head sites", head_files, date=head_date)
    repo.commit_files(f"{name}: head docs", {"docs/pr.md": "PR docs\n"}, date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=1, base_branch="main", head_branch="feature")
    return fx.Fixture(name, repo, pr)


def n1_5_doubtful(variant: str, root: Path) -> fx.Fixture:
    """The AC-N1.5 spec fixtures, one per condition.

    ``ambiguous``: the AC-F2.6 example sentence maps to two checkers with equal
    specificity, so the rule is Not verifiable.
    ``conflict``: the AC-E.21 pair, one rule stated both ways in one file; the pair
    conflicts and neither may warn.
    ``insufficient``: five following sites become four contradicting sites, below the
    minimum of five, so the head verdict is Insufficient data.
    ``holds``: twenty following sites, unchanged by a docs-only PR.
    ``migrating``: nine of twenty overall, but three of four recent following sites,
    so the head verdict is Migrating.
    ``contested``: ten requests and ten httpx sites, so the rule is Contested.
    ``not_verifiable``: a sentence no checker maps.
    """
    if variant == "ambiguous":
        return _repo_with_rule(
            root,
            "n1_5_ambiguous",
            "Never use print or requests",
            {"src/api.py": _http_module(6, 0), "src/app.py": _py(_print("base", 6))},
            {"docs/head.md": "head\n"},
            head_date=T,
        )
    if variant == "conflict":
        return fx.e_21_both_ways(root)
    if variant == "insufficient":
        return _repo_with_rule(
            root,
            "n1_5_insufficient",
            "Use logging, not print.",
            {"src/app.py": _py(_logger("base", 5))},
            {"src/app.py": _py(_print("head", 4))},
            head_date=days_before(T, 30),
        )
    if variant == "holds":
        return _repo_with_rule(
            root,
            "n1_5_holds",
            "Use logging, not print.",
            {"src/app.py": _py(_logger("head", 20))},
            {"docs/head.md": "head\n"},
            head_date=T,
        )
    if variant == "migrating":
        return _repo_with_rule(
            root,
            "n1_5_migrating",
            "Use pytest, not unittest.",
            {"tests/test_old.py": _tests_module(6, 10)},
            {"tests/test_recent.py": _tests_module(3, 1)},
            head_date=days_before(T, 30),
        )
    if variant == "contested":
        return _repo_with_rule(
            root,
            "n1_5_contested",
            "Use requests for HTTP calls.",
            {"src/api.py": _http_module(10, 10)},
            {"docs/head.md": "head\n"},
            head_date=T,
        )
    if variant == "not_verifiable":
        return _repo_with_rule(
            root,
            "n1_5_not_verifiable",
            "Always keep functions small",
            {"src/app.py": _py(_logger("head", 6))},
            {"docs/head.md": "head\n"},
            head_date=T,
        )
    raise ValueError(variant)


# The ids and their order are the ones TRACEABILITY.md pins for AC-N1.5.
@pytest.mark.parametrize(
    "variant",
    ["ambiguous", "conflict", "insufficient", "holds", "migrating", "contested", "not_verifiable"],
)
def test_ac_n1_5_no_warning(variant: str, tmp_path: Path) -> None:
    """AC-N1.5: a doubtful rule produces no annotation, comment, finding or warning summary."""
    fixture = n1_5_doubtful(variant, tmp_path)
    fake = out.fake_for(fixture)

    code, summary, report, stdout = out.run_action(tmp_path / "run", fixture, fake)

    assert code == 0, f"the run must succeed: {summary}"
    warnings = [item for item in out.commands(stdout) if item[0] == "warning"]
    assert warnings == [], f"no annotation may warn: {warnings!r}"
    assert fake.comment_bodies() == [], "no comment entry may exist"
    fake.assert_no_writes()
    assert "\u26a0" not in summary, "the summary must not invent a warning entry"

    rules = out.rules(report)
    findings = {rid: rule for rid, rule in rules.items() if rule.get("case") in FINDING_CASES}
    assert findings == {}, f"no rule may carry a finding case: {findings!r}"
    assert report["counts"]["new_stale"] == 0
    if variant != "conflict":
        assert report["counts"]["stale"] == 0
        assert all(rule.get("case") is None for rule in rules.values())

    if variant == "conflict":
        assert "## Conflicting rules" in summary
        assert "`AGENTS.md` line 3" in summary
        assert "`AGENTS.md` line 8" in summary
        assert {rule.get("case") for rule in rules.values()} <= {"pre-existing-stale", None}
        assert report["counts"]["stale"] == 1, "the pair keeps its pre-existing Stale count"
    elif variant in {"ambiguous", "not_verifiable"}:
        assert "## Not verifiable" in summary
        expected = {
            "ambiguous": "Never use print or requests",
            "not_verifiable": "Always keep functions small",
        }[variant]
        assert f"`AGENTS.md` line 1: `{expected}`" in summary
        assert rules["AGENTS.md:1"]["head"]["verdict"] == "Not verifiable"
        assert rules["AGENTS.md:1"].get("checker") is None
    else:
        assert "## Rules" in summary
        expected = {
            "insufficient": ("Use logging, not print.", "Insufficient data"),
            "holds": ("Use logging, not print.", "Holds"),
            "migrating": ("Use pytest, not unittest.", "Migrating"),
            "contested": ("Use requests for HTTP calls.", "Contested"),
        }[variant]
        text, verdict = expected
        assert f"`AGENTS.md` line 1: `{text}` — head {verdict}" in summary
        assert rules["AGENTS.md:1"]["head"]["verdict"] == verdict
