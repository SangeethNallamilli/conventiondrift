"""Named fixture builders `fx.*` (TRACEABILITY §1.3). Contents come from the AC text.

Usage:  from fixtures import builders as fx;  f = fx.f5_1_requests_to_httpx(tmp_path)

Every builder makes a fresh real git repo under the given directory with explicit
committer and author dates, so it is deterministic: same call, same SHAs. The
returned `Fixture.facts` holds the expected values stated by the AC (and only
those, plus values implied by construction, each marked in a comment).
Values the AC leaves open are chosen here and listed in `Fixture.choices` so a
reviewer can see them (and they are reported as ambiguities).
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
from pathlib import Path
from typing import Any

from fixtures.gitrepo import GitRepo, PullRequest, days_before

# Fixed PR head date used by every builder (never the wall clock).
PR_HEAD_DATE = _dt.datetime(2026, 6, 15, 12, 0, 0, tzinfo=_dt.UTC)
T = PR_HEAD_DATE


@dataclasses.dataclass
class Fixture:
    name: str
    repo: GitRepo
    pr: PullRequest | None = None
    facts: dict[str, Any] = dataclasses.field(default_factory=dict)
    choices: dict[str, str] = dataclasses.field(default_factory=dict)
    checkout: GitRepo | None = None  # e.g. the shallow clone the tool runs in
    event_path: Path | None = None


def _fn(name: str, body: str) -> str:
    return f"def {name}(url: str) -> object:\n    return {body}\n\n\n"


def _http_module(doc: str, imports: list[str], funcs: list[tuple[str, str]]) -> str:
    head = f'"""{doc}"""\n\n' + "".join(f"import {m}\n" for m in imports) + "\n\n"
    return head + "".join(_fn(n, f"{lib}.get(url, timeout=5)") for n, lib in funcs)


# ---------------------------------------------------------------------------- AC-F5.1
F5_1_OTHER_RULES = [
    "Use logging, not print.",
    "Use pytest, not unittest.",
    "Use f-strings for string formatting.",
    "Do not use bare except.",
    "Always use type hints.",
    "Use uv for dependencies.",
    "Prefer pytest over unittest.",
    "Always use f-strings.",
]
F5_1_RULE = "Use requests for HTTP calls"

# D-PM-27 (4): the 8 filler rules must add no finding of their own. Expected verdict at the
# merge base and at the head, from SPEC §7.4 (Holds >= 80%, < 5 relevant sites -> Insufficient
# data): the code is 40 fully annotated HTTP functions and nothing else (no print/logger calls,
# no tests, no string formatting, no except clauses, no manifests). `preferred` is the option
# the rule asks for; rules of one checker conflict only if their preferred options differ, so
# the pytest pair and the f-strings pair do not conflict, and the exceptions rule prefers none.
F5_1_OTHER_RULE_EXPECTATIONS = [
    {"line": 1, "checker": "logging", "preferred": "logging", "verdict": "Insufficient data"},
    {"line": 2, "checker": "test-framework", "preferred": "pytest", "verdict": "Insufficient data"},
    {
        "line": 3,
        "checker": "string-format",
        "preferred": "f-string",
        "verdict": "Insufficient data",
    },
    {"line": 4, "checker": "exceptions", "preferred": None, "verdict": "Insufficient data"},
    {"line": 5, "checker": "type-hints", "preferred": "annotated", "verdict": "Holds"},
    {"line": 6, "checker": "package-manager", "preferred": "uv", "verdict": "Insufficient data"},
    {"line": 7, "checker": "test-framework", "preferred": "pytest", "verdict": "Insufficient data"},
    {
        "line": 8,
        "checker": "string-format",
        "preferred": "f-string",
        "verdict": "Insufficient data",
    },
]


def f5_1_requests_to_httpx(root: Path, *, number: int = 1) -> Fixture:
    """AC-F5.1 (also F6.2, F6.3, F6.7, F6.8, F9.4, F9.8 ...).

    AGENTS.md line 9 "Use requests for HTTP calls"; base has 40 HTTP call sites, 3 requests;
    5 recent sites, 2 of them requests (recent 40% -> Contested at base). The PR replaces the
    last 3 requests sites in src/api/client.py with httpx -> 0 of 40 (Stale at head, case 1).
    9 recognized rules in total (AC-F6.7).
    """
    repo = GitRepo.init(root / "f5_1")
    agents = "".join(f"- {r}\n" for r in F5_1_OTHER_RULES) + f"- {F5_1_RULE}\n"
    old_client = [(f"client_get_{k}", "httpx") for k in range(1, 8)] + [
        ("legacy_fetch", "requests")
    ]
    files_c1 = {
        "AGENTS.md": agents,
        "src/api/client.py": _http_module("API client.", ["httpx", "requests"], old_client),
        "src/api/users.py": _http_module(
            "Users.", ["httpx"], [(f"users_get_{k}", "httpx") for k in range(1, 11)]
        ),
        "src/services/payments.py": _http_module(
            "Payments.", ["httpx"], [(f"payments_get_{k}", "httpx") for k in range(1, 11)]
        ),
        "src/services/search.py": _http_module(
            "Search.", ["httpx"], [(f"search_get_{k}", "httpx") for k in range(1, 8)]
        ),
    }
    repo.commit_files("initial code (old sites)", files_c1, date=days_before(T, 200))
    recent_client = [*old_client, ("recent_fetch_a", "requests"), ("recent_fetch_b", "requests")]
    recent_search = [(f"search_get_{k}", "httpx") for k in range(1, 11)]
    repo.commit_files(
        "add recent sites",
        {
            "src/api/client.py": _http_module("API client.", ["httpx", "requests"], recent_client),
            "src/services/search.py": _http_module("Search.", ["httpx"], recent_search),
        },
        date=days_before(T, 30),
    )
    fork = repo.start_pr_branch("feature/httpx-client", "main")
    # The PR: the last 3 requests sites in src/api/client.py become httpx.
    pr_client = [(n, "httpx") for n, _ in recent_client]
    repo.commit_files(
        "Switch client to httpx",
        {
            "src/api/client.py": _http_module("API client.", ["httpx"], pr_client),
        },
        date=T,
    )
    # Base branch moves on after the merge base (TRACEABILITY §1.5): 2 more requests sites
    # that a tip-vs-merge-base mix-up would wrongly count ("3 of 42"/"5 of 42").
    repo.advance_base(
        "main",
        {
            "src/jobs/sync.py": _http_module(
                "Sync job.", ["requests"], [("sync_a", "requests"), ("sync_b", "requests")]
            ),
        },
        date=days_before(T, 2),
    )
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/httpx-client")
    assert pr.merge_base == fork
    return Fixture(
        "f5_1_requests_to_httpx",
        repo,
        pr,
        facts={
            "rule_file": "AGENTS.md",
            "rule_line": 9,
            "rule_text": F5_1_RULE,
            "recognized_rules": 9,  # AC-F6.7
            "base_overall": (3, 40),
            "head_overall": (0, 40),  # following, relevant
            "base_recent": (2, 5),  # AC-F5.1: 5 recent sites, 2 requests (40%)
            "base_verdict": "Contested",
            "head_verdict": "Stale",
            "case": "made-stale-by-code",
            "causing_file": "src/api/client.py",
            "comments": 1,
            "rules_changed": 1,
            "rules_unchanged": 8,  # AC-F6.7 count line
            "other_rules": [
                {"text": t, "base_verdict": e["verdict"], "head_verdict": e["verdict"], **e}
                for t, e in zip(F5_1_OTHER_RULES, F5_1_OTHER_RULE_EXPECTATIONS, strict=True)
            ],
            "annotated_defs": (40, 40),  # (base, head) all of them; supports type hints Holds
            "suggested_text": "Use httpx for HTTP calls",  # AC-F6.3 #7 / F6.7
            "window_end": T.isoformat(),
            "window_days": 90,
            "base_tip_only_sites": {"src/jobs/sync.py": 2},  # must never be counted
        },
        choices={
            "other_8_rules": "AC-F6.7 says 9 rules but names only line 9; lines 1-8 are the "
            "8 other SPEC canonical sentences above (no sites -> unchanged)",
            "site_files": "40 sites split client 10 / users 10 / payments 10 / search 10",
            "imports": "`import requests`/`import httpx` lines are assumed not to be sites "
            "(snapshot says 'call sites'); the PR drops `import requests`",
            "dates": "old sites T-200d, recent sites T-30d, PR head T, base advance T-2d",
        },
    )


f5_1 = f5_1_requests_to_httpx


# ---------------------------------------------------------------------------- AC-F5.2
# 11 rules before the added line 12, one preference per checker so no pair conflicts.
F5_2_FILLER_RULES = [
    "Use httpx for HTTP calls.",
    "Use pytest, not unittest.",
    "Use f-strings for string formatting.",
    "Do not use bare except.",
    "Always use type hints.",
    "Use uv for dependencies.",
    "Prefer pytest over unittest.",
    "Always use f-strings.",
    "Use uv to manage packages.",
    "Use f-strings for messages.",
    "Prefer pytest for tests.",
]
F5_2_RULE = "Use print() for debug output"


def f5_2_print_rule_added(root: Path, *, number: int = 1) -> Fixture:
    """AC-F5.2: a PR adds a contradicted logging rule at AGENTS.md line 12.

    The code is 18 logger calls and 2 ``print()`` in one recent commit, so the new rule
    prefers ``print`` and has 2 of 20 sites (10% overall and recent) -> Stale. It is a new
    rule with no causing file, so it is case 2 (``stale-rule-added``).
    """
    repo = GitRepo.init(root / "f5_2")
    base_agents = "".join(f"- {rule}\n" for rule in F5_2_FILLER_RULES)
    lines = [*_logger_lines("logged", 18), *_print_lines("debug", 2)]
    repo.commit_files(
        "logging sites (T-30d)",
        {
            "AGENTS.md": base_agents,
            "src/app.py": "".join(
                '"""App module."""\nimport logging\n\n'
                "logger = logging.getLogger(__name__)\n\n\n"
                + "".join(f"{line}\n" for line in lines)
            ),
        },
        date=days_before(T, 30),
    )
    fork = repo.start_pr_branch("feature/print-rule", "main")
    repo.commit_files(
        "Add the print debug rule",
        {"AGENTS.md": base_agents + f"- {F5_2_RULE}\n"},
        date=T,
    )
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/print-rule")
    assert pr.merge_base == fork
    return Fixture(
        "f5_2_print_rule_added",
        repo,
        pr,
        facts={
            "rule_file": "AGENTS.md",
            "rule_line": 12,
            "rule_text": F5_2_RULE,
            "base_rules": len(F5_2_FILLER_RULES),
            "head_rules": len(F5_2_FILLER_RULES) + 1,
            "head_overall": (2, 20),
            "head_recent": (2, 20),
            "head_verdict": "Stale",
            "case": "stale-rule-added",
            "comments": 1,
            "rules_changed": 1,
            "rules_unchanged": len(F5_2_FILLER_RULES),
        },
        choices={
            "filler_rules": "11 recognized rules with no sites and one preference per checker",
            "dates": "sites T-30d, added rule T, base advance T-2d",
            "recent": "all 20 sites are in the same recent commit, so recent is also 2 of 20",
        },
    )


f5_2 = f5_2_print_rule_added


# ---------------------------------------------------------------------------- AC-F5.3
F5_3_RULE = "Use logging, not print."
F5_3_FIXED_TEXT = "Use print, not logging."
F5_3_VARIANTS = ("a", "b")


def f5_3_stale_then_fixed(root: Path, variant: str = "a", *, number: int = 1) -> Fixture:
    """AC-F5.3: a Stale rule is fixed by its text (``a``) or by the code (``b``).

    At the merge base the code has 18 ``print()`` and 2 logger calls, so the rule is Stale
    at 10%. Variant ``a`` replaces the rule text with "Use print, not logging." at the PR
    head; variant ``b`` changes the code to 18 logger and 2 ``print()``. In both the head
    rule Holds, so the base rule is case 3 (``fixed``).
    """
    if variant not in F5_3_VARIANTS:
        raise ValueError(variant)
    repo = GitRepo.init(root / f"f5_3_{variant}")
    base_lines = [*_print_lines("legacy", 18), *_logger_lines("logged", 2)]
    head_lines = [*_logger_lines("logged", 18), *_print_lines("debug", 2)]
    repo.commit_files(
        "stale logging sites (T-30d)",
        {
            "AGENTS.md": f"- {F5_3_RULE}\n",
            "src/app.py": "".join(
                '"""App module."""\nimport logging\n\n'
                "logger = logging.getLogger(__name__)\n\n\n"
                + "".join(f"{line}\n" for line in base_lines)
            ),
        },
        date=days_before(T, 30),
    )
    fork = repo.start_pr_branch(f"feature/fix-{variant}", "main")
    if variant == "a":
        repo.commit_files(
            "Fix the rule text",
            {"AGENTS.md": f"- {F5_3_FIXED_TEXT}\n"},
            date=T,
        )
    else:
        repo.commit_files(
            "Fix the code",
            {
                "src/app.py": "".join(
                    '"""App module."""\nimport logging\n\n'
                    "logger = logging.getLogger(__name__)\n\n\n"
                    + "".join(f"{line}\n" for line in head_lines)
                )
            },
            date=T,
        )
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    branch = f"feature/fix-{variant}"
    pr = repo.pull_request(number=number, base_branch="main", head_branch=branch)
    assert pr.merge_base == fork
    return Fixture(
        f"f5_3_stale_then_fixed[{variant}]",
        repo,
        pr,
        facts={
            "variant": variant,
            "rule_file": "AGENTS.md",
            "rule_line": 1,
            "base_rule_text": F5_3_RULE,
            "head_rule_text": F5_3_FIXED_TEXT if variant == "a" else F5_3_RULE,
            "base_overall": (2, 20),
            "base_verdict": "Stale",
            "head_verdict": "Holds",
            "case": "fixed",
            "comments": 1,
            "rules_changed": 1,
        },
        choices={
            "fix": "a replaces the rule text; b changes the code to follow the same rule",
            "dates": "sites T-30d, fix T, base advance T-2d",
        },
    )


# ---------------------------------------------------------------------------- AC-F5.4
F5_4_R_RULE = "Use pytest, not unittest."
F5_4_S_RULE = "Use requests for HTTP calls."


def _pytest_and_unittest_file(pytest_count: int, unittest_count: int) -> str:
    """A test module with module-level ``test_*`` functions and unittest classes."""
    parts = ['"""Fixture tests."""\nimport unittest\n\n\n']
    for index in range(1, pytest_count + 1):
        parts.append(f"def test_pytest_{index}() -> None:\n    pass\n\n\n")
    for index in range(1, unittest_count + 1):
        parts.append(
            f"class TestUnittest{index}(unittest.TestCase):\n"
            f"    def test_method_{index}(self) -> None:\n        pass\n\n\n"
        )
    return "".join(parts)


def f5_4_r_contested_s_made_stale(root: Path, *, number: int = 1) -> Fixture:
    """AC-F5.4 and SC-2.39: only the PR-caused change is reported.

    At the merge base R (pytest) is Contested (10 of 18), and S (requests) Holds (18 of 20).
    The PR touches docs and rewrites ``src/api.py`` to 2 requests / 18 httpx, so S becomes
    Stale (case 1). The base branch then lands its own commit that makes S Stale too: that
    commit is after the fork, so a tip-vs-merge-base mix-up reads S as pre-existing and
    reports nothing.
    """
    repo = GitRepo.init(root / "f5_4")
    held = [("requests", "requests")] * 18 + [("held_httpx_1", "httpx"), ("held_httpx_2", "httpx")]
    stale = [("requests", "requests")] * 2 + [
        (f"stale_httpx_{index}", "httpx") for index in range(1, 19)
    ]
    repo.commit_files(
        "base: R Contested, S Holds (T-200d)",
        {
            "AGENTS.md": f"- {F5_4_R_RULE}\n- {F5_4_S_RULE}\n",
            "src/api.py": _http_module(
                "API.", ["requests", "httpx"], [(name, option) for name, option in held]
            ),
            "tests/test_app.py": _pytest_and_unittest_file(10, 8),
        },
        date=days_before(T, 200),
    )
    fork = repo.start_pr_branch("feature/stale-api", "main")
    repo.commit_files(
        "PR: docs and a stale API",
        {
            "docs/pr.md": "PR docs\n",
            "src/api.py": _http_module(
                "API.", ["requests", "httpx"], [(name, option) for name, option in stale]
            ),
        },
        date=T,
    )
    repo.advance_base(
        "main",
        {
            "src/api.py": _http_module(
                "API.", ["requests", "httpx"], [(name, option) for name, option in stale]
            )
        },
        date=days_before(T, 2),
        message="base: make S stale after the fork",
    )
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/stale-api")
    assert pr.merge_base == fork
    return Fixture(
        "f5_4_r_contested_s_made_stale",
        repo,
        pr,
        facts={
            "r_line": 1,
            "r_text": F5_4_R_RULE,
            "r_verdict": "Contested",
            "s_line": 2,
            "s_text": F5_4_S_RULE,
            "s_base_overall": (18, 20),
            "s_base_verdict": "Holds",
            "s_head_overall": (2, 20),
            "s_head_verdict": "Stale",
            "case": "made-stale-by-code",
            "causing_file": "src/api.py",
            "comments": 1,
            "rules_changed": 1,
            "rules_unchanged": 1,
        },
        choices={
            "R": "10 pytest functions and 8 unittest classes: 10 of 18 is Contested",
            "S": "18 requests / 20 at the merge base; the PR rewrites it to 2 / 20",
            "base_tip": "the base tip's own commit also makes S stale, which must not count",
            "dates": "base T-200d, PR head T, base advance T-2d",
        },
    )


f5_4 = f5_4_r_contested_s_made_stale


# ---------------------------------------------------------------------------- AC-F5.5
def f5_5_code_change_no_verdict_change(root: Path, *, number: int = 1) -> Fixture:
    """AC-F5.5: a Python change that leaves the only rule Holds posts no comment."""
    repo = GitRepo.init(root / "f5_5")
    lines = _logger_lines("logged", 20)
    repo.commit_files(
        "logging sites (T-200d)",
        {
            "AGENTS.md": f"- {F5_3_RULE}\n",
            "src/app.py": "".join(
                '"""App module."""\nimport logging\n\n'
                "logger = logging.getLogger(__name__)\n\n\n"
                + "".join(f"{line}\n" for line in lines)
            ),
        },
        date=days_before(T, 200),
    )
    fork = repo.start_pr_branch("feature/helper", "main")
    repo.commit_files(
        "Add an unrelated helper",
        {"src/util.py": '"""Helpers."""\n\n\ndef add(a: int, b: int) -> int:\n    return a + b\n'},
        date=T,
    )
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/helper")
    assert pr.merge_base == fork
    return Fixture(
        "f5_5_code_change_no_verdict_change",
        repo,
        pr,
        facts={
            "rule_file": "AGENTS.md",
            "rule_line": 1,
            "rule_text": F5_3_RULE,
            "base_overall": (20, 20),
            "head_overall": (20, 20),
            "verdict": "Holds",
            "comments": 0,
            "rules_changed": 0,
        },
        choices={
            "change": "src/util.py adds a helper with no checker sites",
            "dates": "sites T-200d, PR head T, base advance T-2d",
        },
    )


f5_5 = f5_5_code_change_no_verdict_change


# ---------------------------------------------------------------------------- AC-F5.6
F5_6_RULES = [
    "Use logging, not print.",
    "Use requests for HTTP calls.",
    "Use pytest, not unittest.",
    "Use f-strings for string formatting.",
]


def f5_6_three_preexisting_plus_one(root: Path, *, number: int = 1) -> Fixture:
    """AC-F5.6: three pre-existing stale rules plus one the PR makes stale.

    The logging, HTTP and test-framework rules are Stale at the merge base and at the head
    with unchanged text (all their sites are old). The PR rewrites the formatting module so
    the f-string rule becomes Stale, which is the only finding.
    """
    repo = GitRepo.init(root / "f5_6")
    fmt_base = [f'f"value {index}"' for index in range(1, 19)] + [
        f'"value {index}".format()' for index in range(1, 3)
    ]
    fmt_head = [f'f"value {index}"' for index in range(1, 3)] + [
        f'"value {index}".format()' for index in range(1, 19)
    ]

    def module(doc: str, lines: list[str]) -> str:
        return f'"""{doc}"""\n\n\n' + "".join(f"{line}\n" for line in lines)

    repo.commit_files(
        "three stale rules and one holding rule (T-200d)",
        {
            "AGENTS.md": "".join(f"- {rule}\n" for rule in F5_6_RULES),
            "src/log.py": "".join(
                '"""Logging."""\nimport logging\n\n'
                "logger = logging.getLogger(__name__)\n\n\n"
                + "".join(
                    f"{line}\n"
                    for line in [*_logger_lines("logged", 2), *_print_lines("legacy", 18)]
                )
            ),
            "src/api.py": _http_module(
                "API.",
                ["requests", "httpx"],
                [("requests_1", "requests"), ("requests_2", "requests")]
                + [(f"httpx_{index}", "httpx") for index in range(1, 19)],
            ),
            "tests/test_app.py": _pytest_and_unittest_file(2, 18),
            "src/fmt.py": module("Formatting.", fmt_base),
        },
        date=days_before(T, 200),
    )
    fork = repo.start_pr_branch("feature/stale-format", "main")
    repo.commit_files(
        "PR: make the formatting rule stale",
        {"src/fmt.py": module("Formatting.", fmt_head)},
        date=T,
    )
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/stale-format")
    assert pr.merge_base == fork
    return Fixture(
        "f5_6_three_preexisting_plus_one",
        repo,
        pr,
        facts={
            "preexisting": 3,
            "preexisting_text": "3 pre-existing stale rules",
            "finding_line": 4,
            "finding_text": F5_6_RULES[3],
            "finding_causing_file": "src/fmt.py",
            "case": "made-stale-by-code",
            "comments": 1,
            "rules_changed": 4,
        },
        choices={
            "preexisting": "logging 2/20, HTTP 2/20 and test framework 2/20, all old and unchanged",
            "finding": "the formatting rule goes from 18/20 f-strings to 2/20",
            "dates": "all base sites T-200d, PR head T, base advance T-2d",
        },
    )


f5_6 = f5_6_three_preexisting_plus_one


# ---------------------------------------------------------------------------- AC-F4.1 / F4.2
F4_RULE = "Use requests for HTTP calls."
F4_OLD_SITES = 15
F4_RECENT_SITES = 5


def _http_calls(prefix: str, options: list[str]) -> list[tuple[str, str]]:
    """Named call sites; ``requests`` follows the rule and ``httpx`` contradicts it."""
    return [(f"{prefix}_{index}", option) for index, option in enumerate(options, 1)]


def _f4_old_sites(repo: GitRepo) -> None:
    """15 old sites (2 requests) on ``main``, last changed at T-200d."""
    old = ["requests", "requests", *("httpx" for _ in range(F4_OLD_SITES - 2))]
    repo.commit_files(
        "old sites (T-200d)",
        {
            "AGENTS.md": f"- {F4_RULE}\n",
            "src/old.py": _http_module(
                "Old sites.", ["requests", "httpx"], _http_calls("old", old)
            ),
        },
        date=days_before(T, 200),
    )


def _f4_recent_sites(repo: GitRepo) -> None:
    """5 recent sites (4 requests) on ``main``, last changed at T-30d."""
    recent = ["requests", "requests", "requests", "requests", "httpx"]
    repo.commit_files(
        "recent sites (T-30d)",
        {
            "src/recent.py": _http_module(
                "Recent sites.", ["requests", "httpx"], _http_calls("recent", recent)
            )
        },
        date=days_before(T, 30),
    )


def f4_1_dated_history(root: Path, *, number: int = 1) -> Fixture:
    """AC-F4.1: 20 head sites (6 following, 4 of the 5 recent ones), head dated T.

    The 15 old sites last changed at T-200d (2 following); the 5 recent sites were
    added on the PR branch at T-30d (4 following). The head commit at T changes only
    ``docs/notes.md``, so the recent lines keep their T-30d dates.
    """
    repo = GitRepo.init(root / "f4_1")
    _f4_old_sites(repo)
    repo.start_pr_branch("feature", "main")
    recent = ["requests", "requests", "requests", "requests", "httpx"]
    repo.commit_files(
        "recent PR sites (T-30d)",
        {
            "src/recent.py": _http_module(
                "Recent PR sites.", ["requests", "httpx"], _http_calls("recent", recent)
            )
        },
        date=days_before(T, 30),
    )
    repo.commit_files("PR head (T)", {"docs/notes.md": "PR head\n"}, date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature")
    return Fixture(
        "f4_1_dated_history",
        repo,
        pr,
        facts={
            "rule_id": "AGENTS.md:1",
            "rule_text": F4_RULE,
            "overall": (6, 20),
            "recent": (4, 5),
            "base_overall": (2, 15),
            "window_end": T.isoformat(),
            "window_days": 90,
        },
        choices={
            "contradicting_option": "the other option is httpx, which the rule does not prefer",
            "site_files": "old sites src/old.py; five recent sites src/recent.py on the PR branch",
            "dates": "old T-200d, recent sites T-30d, PR head T (docs only), base advance T-2d",
        },
    )


def f4_2_pr_with_moving_base(root: Path, *, number: int = 1) -> Fixture:
    """AC-F4.2: a docs-only PR whose base moves after the head is dated.

    Base and head carry the same 20 relevant sites (6 following, 4 of 5 recent), so the
    PR touches no relevant code. The first GitHub merge commit is dated T+1d; a test
    that runs again 10 days later advances ``main`` and calls
    :meth:`GitRepo.github_merge_commit` again with a new date.
    """
    repo = GitRepo.init(root / "f4_2")
    _f4_old_sites(repo)
    _f4_recent_sites(repo)
    repo.start_pr_branch("feature", "main")
    repo.commit_files("PR head (T, docs only)", {"docs/pr.md": "PR docs\n"}, date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature")
    pr = repo.github_merge_commit(pr, date=days_before(T, -1))
    return Fixture(
        "f4_2_pr_with_moving_base",
        repo,
        pr,
        facts={
            "rule_id": "AGENTS.md:1",
            "rule_text": F4_RULE,
            "overall": (6, 20),
            "recent": (4, 5),
            "window_end": T.isoformat(),
            "window_days": 90,
            "merge_commit": pr.merge_commit,
            "merge_commit_date": days_before(T, -1).isoformat(),
        },
        choices={
            "base_move": "the base commit adds docs only, so the relevant code is unchanged",
            "head": "a docs-only commit at T; the PR touches no relevant code",
            "merge": "refs/pull/1/merge dated T+1d; the test recreates it at T+11d",
        },
    )


# ---------------------------------------------------------------------------- AC-F4.15
LOGGING_RULE = "Use logging, not print."
F4_15_VARIANTS = (
    "future_dated_commit",
    "head_1971",
    "parent_newer_than_child",
    "out_of_order_overlapping",
    "merge_older_than_side",
)
FORGED_FUTURE = _dt.datetime(2099, 1, 1, tzinfo=_dt.UTC)
FORGED_PAST = _dt.datetime(1971, 1, 1, tzinfo=_dt.UTC)


def _py(lines: list[str]) -> str:
    return (
        '"""Fixture module."""\nimport logging\n\nlogger = logging.getLogger(__name__)\n\n\n'
        + "".join(f"{ln}\n" for ln in lines)
    )


def _logger_lines(prefix: str, n: int) -> list[str]:
    return [f'logger.info("{prefix} {k}")' for k in range(1, n + 1)]


def _print_lines(prefix: str, n: int) -> list[str]:
    return [f'print("{prefix} {k}")' for k in range(1, n + 1)]


PY_HEADER_LINES = 6  # lines before the first site in _py()


def f4_15_forged_dates(
    root: Path, variant: str = "future_dated_commit", *, number: int = 1
) -> Fixture:
    """AC-F4.15 forged committer dates, plus the CR S4 out-of-order-topology variants.

    `facts["recent"]` / `facts["not_recent"]` map file -> site line numbers at the PR head,
    labeled from the AC text (and DESIGN §10 S4 for the S4 variants).
    """
    if variant not in F4_15_VARIANTS:
        raise ValueError(variant)
    repo = GitRepo.init(root / f"f4_15_{variant}")
    repo.commit_files(
        "initial",
        {"AGENTS.md": f"- {LOGGING_RULE}\n", "src/app.py": _py(_logger_lines("app", 10))},
        date=days_before(T, 200),
    )
    repo.start_pr_branch("feature", "main")
    facts: dict[str, Any] = {"rule_line": 1, "rule_text": LOGGING_RULE}
    first = PY_HEADER_LINES + 1
    head_date = T
    if variant == "future_dated_commit":
        # An earlier PR commit, committer date 2099-01-01, adds 3 relevant sites.
        repo.commit_files(
            "forged future date",
            {"src/feature.py": _py(_print_lines("f", 3))},
            date=FORGED_FUTURE,
            author_date=days_before(T, 5),
        )
        repo.commit_files(
            "head, dated normally",
            {"src/feature.py": _py(_print_lines("f", 3) + _logger_lines("h", 2))},
            date=T,
        )
        facts["recent"] = {"src/feature.py": [first + 3, first + 4]}
        facts["not_recent"] = {
            "src/feature.py": [first, first + 1, first + 2],
            "src/app.py": list(range(first, first + 10)),
        }
        facts["forged_sites"] = 3
    elif variant == "head_1971":
        repo.commit_files(
            "normal commit", {"src/feature.py": _py(_print_lines("f", 3))}, date=days_before(T, 5)
        )
        head_date = FORGED_PAST
        repo.commit_files(
            "head with forged 1971 date",
            {"src/feature.py": _py(_print_lines("f", 3) + _logger_lines("h", 2))},
            date=FORGED_PAST,
        )
        # Window [1970-10-03, 1971-01-01]: only the head's own lines fall inside (end inclusive).
        facts["recent"] = {"src/feature.py": [first + 3, first + 4]}
        facts["not_recent"] = {"src/feature.py": [first, first + 1, first + 2]}
    elif variant == "parent_newer_than_child":
        repo.commit_files(
            "p1 (T-10d)", {"src/feature.py": _py(_print_lines("a", 2))}, date=days_before(T, 10)
        )
        repo.commit_files(
            "p2 (T-100d, older than its parent)",
            {"src/feature.py": _py(_print_lines("a", 2) + _print_lines("b", 2))},
            date=days_before(T, 100),
        )
        repo.commit_files(
            "p3 head",
            {
                "src/feature.py": _py(
                    _print_lines("a", 2) + _print_lines("b", 2) + _logger_lines("c", 2)
                )
            },
            date=T,
        )
        facts["recent"] = {"src/feature.py": [first, first + 1, first + 4, first + 5]}
        facts["not_recent"] = {"src/feature.py": [first + 2, first + 3]}
    elif variant == "out_of_order_overlapping":
        # p1 (T-10d) writes four sites; p2 (T-100d, older than its parent) replaces the
        # two middle sites, so the hunks overlap on lines first+1..first+2. p3 (T) adds
        # two normal-dated sites. Topology dates first, first+3, first+4 and first+5
        # recent; date order dates the whole four-line p1 block from p1 (T-10d), so
        # first+1 and first+2 would also be recent under that wrong walk.
        p1_lines = _print_lines("a", 4)
        p2_lines = [p1_lines[0], *_print_lines("b", 4)[1:3], p1_lines[3]]
        repo.commit_files(
            "p1 (T-10d) four overlapping sites",
            {"src/feature.py": _py(p1_lines)},
            date=days_before(T, 10),
        )
        repo.commit_files(
            "p2 (T-100d, older than its parent) replaces the middle sites",
            {"src/feature.py": _py(p2_lines)},
            date=days_before(T, 100),
        )
        repo.commit_files(
            "p3 head",
            {"src/feature.py": _py([*p2_lines, *_logger_lines("c", 2)])},
            date=T,
        )
        facts["recent"] = {"src/feature.py": [first, first + 3, first + 4, first + 5]}
        facts["not_recent"] = {"src/feature.py": [first + 1, first + 2]}
        facts["date_order_recent"] = {
            "src/feature.py": [first, first + 1, first + 2, first + 3, first + 4, first + 5]
        }
    else:  # merge_older_than_side
        repo.commit_files(
            "f1 (T-15d)", {"src/feature.py": _py(_logger_lines("f", 1))}, date=days_before(T, 15)
        )
        repo.git("checkout", "-q", "-b", "side", "HEAD~1")
        repo.commit_files(
            "s1 (T-10d)", {"src/side.py": _py(_print_lines("s", 3))}, date=days_before(T, 10)
        )
        repo.checkout("feature")
        repo.merge("side", date=days_before(T, 120), message="merge side (dated T-120d)")
        repo.commit_files(
            "head", {"src/feature.py": _py(_logger_lines("f", 1) + _logger_lines("h", 2))}, date=T
        )
        # AC-F4.1: lines brought in by a merge take the merge commit's date (T-120d).
        facts["recent"] = {"src/feature.py": [first, first + 1, first + 2]}
        facts["not_recent"] = {"src/side.py": [first, first + 1, first + 2]}
    repo.advance_base("main", {"docs/notes.md": "base moved on\n"}, date=days_before(T, 3))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature")
    facts.update({"anchor": head_date.isoformat(), "window_days": 90, "internal_errors": 0})
    return Fixture(
        f"f4_15_{variant}",
        repo,
        pr,
        facts=facts,
        choices={
            "rule_and_sites": "AC-F4.15 names no rule; 'Use logging, not print.' with 10 old "
            "logger sites in src/app.py; the 3 forged sites are print()",
            "author_date": "forged commit's author date is T-5d (AC forges the committer date)",
        },
    )


# ---------------------------------------------------------------------------- AC-F4.9
F4_9_RULES = (
    "Use logging, not print.",
    "Use requests for HTTP calls.",
    "Use f-strings for string formatting.",
)

_F4_9_LOGGING_HEADER = (
    '"""Logging sites."""\nimport logging\n\nlogger = logging.getLogger(__name__)\n\n\n'
)
_F4_9_HTTP_HEADER = '"""HTTP sites."""\nimport httpx\nimport requests\n\n\n'
_F4_9_FORMAT_HEADER = '"""String-format sites."""\n\n\n'


def _f4_9_file(header: str, calls: list[str]) -> str:
    return header + "\n".join(calls) + "\n"


def _f4_9_logging_calls(following: int, contradicting: int) -> list[str]:
    return [
        *(f'logger.info("follows {index}")' for index in range(1, following + 1)),
        *(f'print("contradicts {index}")' for index in range(1, contradicting + 1)),
    ]


def _f4_9_http_calls(following: int, contradicting: int) -> list[str]:
    return [
        *(
            f'requests.get("http://example.invalid/ok/{index}")'
            for index in range(1, following + 1)
        ),
        *(
            f'httpx.get("http://example.invalid/no/{index}")'
            for index in range(1, contradicting + 1)
        ),
    ]


def _f4_9_format_calls(following: int, contradicting: int) -> list[str]:
    return [
        *(f'ok_{index} = f"{{value}}"' for index in range(1, following + 1)),
        *(f'bad_{index} = "value {{}}".format({index})' for index in range(1, contradicting + 1)),
    ]


def f4_9_three_transitions(root: Path, *, number: int = 1) -> Fixture:
    """AC-F4.9: three rules, only the Contested -> Stale one warns.

    At the base, A (logging) and B (http-client) hold at 10 of 10 and C (string-format)
    is Contested at 4 of 10. The PR adds old-dated contradictions at T-200d (outside the
    window) and recent sites at T-30d (inside it):

    * A, logging: 6 of 16 overall, 6 of 6 recent -> Migrating.
    * B, http-client: 6 of 15 overall, 2 of 5 recent -> Contested.
    * C, string-format: 3 of 25 overall, 0 of 5 recent -> Stale (a finding).

    The head commit itself touches docs only, so the recent lines keep their T-30d dates.
    """
    repo = GitRepo.init(root / "f4_9")
    base_files = {
        "AGENTS.md": "".join(f"- {rule}\n" for rule in F4_9_RULES),
        "src/log_sites.py": _f4_9_file(
            _F4_9_LOGGING_HEADER, _f4_9_logging_calls(following=10, contradicting=0)
        ),
        "src/http_sites.py": _f4_9_file(
            _F4_9_HTTP_HEADER, _f4_9_http_calls(following=10, contradicting=0)
        ),
        "src/format_sites.py": _f4_9_file(
            _F4_9_FORMAT_HEADER, _f4_9_format_calls(following=4, contradicting=6)
        ),
    }
    repo.commit_files("base: A and B hold, C is contested", base_files, date=days_before(T, 200))
    repo.start_pr_branch("feature", "main")

    old_logging = _f4_9_logging_calls(following=0, contradicting=10)
    old_http = _f4_9_http_calls(following=4, contradicting=6)
    old_format = _f4_9_format_calls(following=3, contradicting=17)
    repo.commit_files(
        "old PR sites (T-200d): contradictions outside the window",
        {
            "src/log_sites.py": _f4_9_file(_F4_9_LOGGING_HEADER, old_logging),
            "src/http_sites.py": _f4_9_file(_F4_9_HTTP_HEADER, old_http),
            "src/format_sites.py": _f4_9_file(_F4_9_FORMAT_HEADER, old_format),
        },
        date=days_before(T, 200),
    )
    # Every recent commit appends lines to the exact old text, so the diff dates only the
    # appended sites at T-30d; the old contradictions above keep their T-200d dates.
    repo.commit_files(
        "recent PR sites (T-30d): inside the window",
        {
            "src/log_sites.py": _f4_9_file(
                _F4_9_LOGGING_HEADER,
                [*old_logging, *_f4_9_logging_calls(following=6, contradicting=0)],
            ),
            "src/http_sites.py": _f4_9_file(
                _F4_9_HTTP_HEADER,
                [*old_http, *_f4_9_http_calls(following=2, contradicting=3)],
            ),
            "src/format_sites.py": _f4_9_file(
                _F4_9_FORMAT_HEADER,
                [*old_format, *_f4_9_format_calls(following=0, contradicting=5)],
            ),
        },
        date=days_before(T, 30),
    )
    repo.commit_files("PR head (T, docs only)", {"docs/pr.md": "PR docs\n"}, date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature")
    return Fixture(
        "f4_9_three_transitions",
        repo,
        pr,
        facts={
            "rules": {
                "A": {"line": 1, "text": F4_9_RULES[0], "checker": "logging"},
                "B": {"line": 2, "text": F4_9_RULES[1], "checker": "http-client"},
                "C": {"line": 3, "text": F4_9_RULES[2], "checker": "string-format"},
            },
            "base_verdicts": {"A": "Holds", "B": "Holds", "C": "Contested"},
            "head_verdicts": {"A": "Migrating", "B": "Contested", "C": "Stale"},
            "head_counts": {"A": (6, 16), "B": (6, 15), "C": (3, 25)},
            "head_recent": {"A": (6, 6), "B": (2, 5), "C": (0, 5)},
            "warning": "C",
            "window_end": T.isoformat(),
            "window_days": 90,
        },
        choices={
            "rules": "the three SPEC canonical sentences for logging, http-client and "
            "string-format; three different checkers, so no two rules conflict",
            "dates": "old contradictions T-200d, recent sites T-30d, PR head T (docs only)",
            "sites": "A 10 old print + 6 recent logger; B 4+2 requests and 6+3 httpx; "
            "C 3 f-strings and 17+5 .format calls",
        },
    )


# ---------------------------------------------------------------------------- AC-F4.11
F4_11_VARIANTS = ("pr_head_in_clone", "merge_commit_only")


def f4_11_shallow_clone(
    root: Path, variant: str = "pr_head_in_clone", *, head_config: bool = False, number: int = 7
) -> Fixture:
    """AC-F4.11 / F4.12: a `fetch-depth: 1` checkout, head-only report.

    pr_head_in_clone: the clone holds only the PR head commit.
    merge_commit_only: the clone holds only GitHub's refs/pull/N/merge commit (PR head absent).
    The base tip has a commit after the merge base that changes the logging verdict, so the two
    variants analyze trees with different verdicts (and must name different SHAs).
    """
    if variant not in F4_11_VARIANTS:
        raise ValueError(variant)
    origin = GitRepo.init(root / f"f4_11_origin_{variant}")
    origin.commit_files(
        "initial",
        {
            "AGENTS.md": f"- {LOGGING_RULE}\n- Use requests for HTTP calls.\n",
            "src/app.py": _py(_logger_lines("app", 1) + _print_lines("app", 9)),  # 10% -> Stale
            "src/http.py": _http_module(
                "HTTP.",
                ["httpx", "requests"],
                [(f"r{k}", "requests") for k in range(3)] + [(f"h{k}", "httpx") for k in range(7)],
            ),  # 30%
        },
        date=days_before(T, 200),
    )
    origin.start_pr_branch("feature", "main")
    pr_files = {"src/feature.py": _py(_print_lines("feat", 1))}
    if head_config:
        pr_files[".conventiondrift.yml"] = (
            "version: 1\nthresholds:\n  stale: { overall: 40, recent: 40 }\n"
        )
    origin.commit_files("PR change", pr_files, date=T)
    origin.advance_base(
        "main", {"src/base_extra.py": _py(_logger_lines("base", 12))}, date=days_before(T, 2)
    )
    pr = origin.pull_request(number=number, base_branch="main", head_branch="feature")
    pr = origin.github_merge_commit(pr, date=T + _dt.timedelta(hours=1))
    ref = "refs/heads/feature" if variant == "pr_head_in_clone" else f"refs/pull/{number}/merge"
    clone = origin.shallow_clone(root / f"f4_11_checkout_{variant}", ref, depth=1)
    analyzed = pr.head if variant == "pr_head_in_clone" else pr.merge_commit
    event = pr.write_event(root / f"f4_11_event_{variant}.json")
    # Head-only verdicts use overall adherence only (AC-F4.11, F4.12).
    if variant == "pr_head_in_clone":
        logging_counts, logging_verdict = (1, 11), "Stale"  # app.py 1/10 + feature 0/1
    else:
        logging_counts, logging_verdict = (13, 23), "Contested"  # + base_extra 12 loggers
    http_verdict = "Stale" if head_config else "Contested"  # 30% vs stale.overall 40 / 20
    return Fixture(
        f"f4_11_{variant}",
        origin,
        pr,
        checkout=clone,
        event_path=event,
        facts={
            "analyzed_sha": analyzed,
            "analyzed_is": "PR head" if variant == "pr_head_in_clone" else "checked-out commit",
            "github_sha": pr.merge_commit,
            "summary_contains": ["fetch-depth: 0"],
            "comments": 0,
            "annotations": 0,
            "exit_code_every_fail_on": 0,
            "recent": "unavailable",
            "verdicts": {
                "AGENTS.md:1": (logging_verdict, logging_counts),
                "AGENTS.md:2": (http_verdict, (3, 10)),
            },
            "policy_from": "analyzed commit",
            "head_config": head_config,
        },
        choices={
            "rules": "AC-F4.11 names none; F4.12's 10%-Stale and 30%-Contested shapes are used",
            "merge_commit": "refs/pull/N/merge = (base tip, PR head), dated T+1h like GitHub's",
            "head_config": "optional PR-head config stale 40/40 to show policy comes from the "
            "analyzed commit (both variants contain it, base tip does not)",
        },
    )


def f4_11_nonshallow_missing_object(root: Path, *, number: int = 8) -> Fixture:
    """AC-F4.11 / CON-92: a full (non-shallow) clone whose event base object is absent.

    The head has six logger sites added T-30d and ten old print sites dated T-200d, so
    overall adherence is 6/16 (37.5%) and the recent window holds 6/6. With history the
    head verdict is Migrating (recent >= 70%); head-only withholds recent, so the verdict
    is Contested from overall adherence alone. That difference pins the user-visible
    behaviour for a non-shallow reason ("missing object"), not only for a shallow clone.
    """
    repo = GitRepo.init(root / "f4_11_nonshallow")
    repo.commit_files(
        "old print sites (T-200d)",
        {"AGENTS.md": f"- {LOGGING_RULE}\n", "src/old.py": _py(_print_lines("old", 10))},
        date=days_before(T, 200),
    )
    repo.start_pr_branch("feature", "main")
    repo.commit_files(
        "recent logger sites (T-30d)",
        {"src/recent.py": _py(_logger_lines("recent", 6))},
        date=days_before(T, 30),
    )
    repo.commit_files("PR head (T, docs only)", {"docs/pr.md": "PR docs\n"}, date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature")
    return Fixture(
        "f4_11_nonshallow_missing_object",
        repo,
        pr,
        facts={
            "rule_id": "AGENTS.md:1",
            "overall": (6, 16),
            "recent": (6, 6),
            "normal_verdict": "Migrating",
            "head_only_verdict": "Contested",
            "window_end": T.isoformat(),
            "window_days": 90,
            # A 40-hex revision that is not in the repository: the event's base object is gone.
            "missing_base_sha": "deadbeef" * 5,
        },
        choices={
            "rule": "the ten print calls contradict the logging rule; the six logger calls "
            "follow it",
            "dates": "old T-200d, recent T-30d, PR head T (docs only), base advance T-2d",
            "missing_base": "the run is not shallow; only the event's base revision is absent",
        },
    )


# ---------------------------------------------------------------------------- AC-F9.6
def f9_6_45_day_site(root: Path, *, number: int = 1) -> Fixture:
    """AC-F9.6: a site 45 days before the head is recent at 90 days, absent at 30.

    The base has 10 old print calls (Stale). The PR adds 5 logger calls at T-45d, so the
    head is 5 of 15 overall (33%) and 5 of 5 recent inside the default 90-day window
    (Migrating). With ``history-days: 30`` those five sites fall outside the window, so
    recent adherence is unavailable and the verdict uses overall adherence only (Contested).
    """
    repo = GitRepo.init(root / "f9_6")
    repo.commit_files(
        "base: old print sites (T-200d)",
        {
            "AGENTS.md": f"- {LOGGING_RULE}\n",
            "src/old.py": _f4_9_file(
                _F4_9_LOGGING_HEADER, _f4_9_logging_calls(following=0, contradicting=10)
            ),
        },
        date=days_before(T, 200),
    )
    repo.start_pr_branch("feature", "main")
    repo.commit_files(
        "recent logger sites (T-45d)",
        {
            "src/recent.py": _f4_9_file(
                _F4_9_LOGGING_HEADER, _f4_9_logging_calls(following=5, contradicting=0)
            )
        },
        date=days_before(T, 45),
    )
    repo.commit_files("PR head (T, docs only)", {"docs/pr.md": "PR docs\n"}, date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature")
    return Fixture(
        "f9_6_45_day_site",
        repo,
        pr,
        facts={
            "rule_id": "AGENTS.md:1",
            "window_end": T.isoformat(),
            "default_days": 90,
            "short_days": 30,
            "head_overall": (5, 15),
            "head_recent_90": (5, 5),
            "head_verdict_90": "Migrating",
            "head_verdict_30": "Contested",
            "recent_unavailable_reason": "no relevant sites in the window",
        },
        choices={
            "rule": "the 10 print calls contradict the logging rule; the 5 logger calls follow it",
            "dates": "old T-200d, the 45-day sites T-45d, PR head T (docs only)",
        },
    )


# ---------------------------------------------------------------------------- AC-F4.7
def f4_7_four_vs_five_sites(root: Path, *, sites: int = 4, number: int = 1) -> Fixture:
    """AC-F4.7: the min-sites boundary, four sites Insufficient and five Stale.

    The rule is present at the base and unchanged by a docs-only PR head, so the head
    side is ``sites`` contradicting sites (overall 0 of ``sites``). Four is below the
    default minimum of five, so it is Insufficient data and must not warn; five is Stale
    and does warn.
    """
    if sites not in (4, 5):
        raise ValueError("AC-F4.7 names four and five sites")
    repo = GitRepo.init(root / f"f4_7_{sites}_sites")
    repo.commit_files(
        "rule and contradicting sites",
        {"AGENTS.md": f"- {LOGGING_RULE}\n", "src/app.py": _py(_print_lines("app", sites))},
        date=days_before(T, 200),
    )
    repo.start_pr_branch("feature", "main")
    repo.commit_files("PR head (T, docs only)", {"docs/pr.md": "PR docs\n"}, date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature")
    return Fixture(
        f"f4_7_{sites}_sites",
        repo,
        pr,
        facts={
            "rule_id": "AGENTS.md:1",
            "relevant": sites,
            "following": 0,
            "verdict": "Insufficient data" if sites < 5 else "Stale",
            "warns": sites >= 5,
        },
        choices={
            "sites": "all contradict the logging rule, so overall adherence is 0%",
            "head": "the PR is docs-only; the sites are pre-existing at the merge base",
        },
    )


# ---------------------------------------------------------------------------- AC-F4.10
F4_10_CUSTOM_CONFIG = (
    "version: 1\n"
    "history-days: 30\n"
    "thresholds:\n"
    "  holds: 90\n"
    "  stale: { overall: 30, recent: 30 }\n"
    "  migrating: { overall: 60, recent: 60 }\n"
    "  min-sites: 3\n"
)


def f4_10_custom_config(root: Path, *, number: int = 1) -> Fixture:
    """AC-F4.10 / SC-2.53: four recent sites, one following, under a custom config.

    The config sets Holds 90, Stale 30/30, Migrating 60/60, min-sites 3 and a 30-day
    window. The PR adds four HTTP sites at T-10d, one ``requests`` (following) and three
    ``httpx`` (contradicting), so head overall and recent are both 1 of 4 (25%). Under
    the config that is Stale; under the defaults it is Insufficient data (4 < 5).
    """
    repo = GitRepo.init(root / "f4_10")
    repo.commit_files(
        "rule and custom config",
        {
            "AGENTS.md": "- Use requests for HTTP calls.\n",
            ".conventiondrift.yml": F4_10_CUSTOM_CONFIG,
        },
        date=days_before(T, 200),
    )
    repo.start_pr_branch("feature", "main")
    repo.commit_files(
        "four recent sites, one following (T-10d)",
        {
            "src/recent.py": _http_module(
                "HTTP.",
                ["httpx", "requests"],
                [(f"r{k}", "requests") for k in range(1)] + [(f"h{k}", "httpx") for k in range(3)],
            )
        },
        date=days_before(T, 10),
    )
    repo.commit_files("PR head (T, docs only)", {"docs/pr.md": "PR docs\n"}, date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature")
    return Fixture(
        "f4_10_custom_config",
        repo,
        pr,
        facts={
            "rule_id": "AGENTS.md:1",
            "overall": (1, 4),
            "recent": (1, 4),
            "custom_verdict": "Stale",
            "default_verdict": "Insufficient data",
            "history_days": 30,
            "thresholds": {
                "holds": 90,
                "stale_overall": 30,
                "stale_recent": 30,
                "migrating_overall": 60,
                "migrating_recent": 60,
                "min_sites": 3,
            },
        },
        choices={
            "sites": "one requests call follows, three httpx calls contradict (25% overall)",
            "dates": "sites T-10d (inside the 30-day window), PR head T (docs only)",
            "config": "committed on the base so compare mode takes the base policy",
        },
    )


# ---------------------------------------------------------------------------- AC-F4.13
def f4_13_old_history(root: Path, *, number: int = 1) -> Fixture:
    """AC-F4.13: full history, every relevant site older than the 90-day window.

    Two rules: ten print calls (overall 0 of 10, Stale) and ten HTTP sites with three
    ``requests`` (overall 3 of 10, Contested). All are dated T-200d and the docs-only PR
    head is at T, so the window [T-90d, T] holds no relevant site for either rule. The
    summary must say recent is unavailable because the window has no relevant sites.
    """
    repo = GitRepo.init(root / "f4_13")
    repo.commit_files(
        "old sites for two rules (T-200d)",
        {
            "AGENTS.md": f"- {LOGGING_RULE}\n- Use requests for HTTP calls.\n",
            "src/log.py": _py(_print_lines("log", 10)),
            "src/http.py": _http_module(
                "HTTP.",
                ["httpx", "requests"],
                [(f"r{k}", "requests") for k in range(3)] + [(f"h{k}", "httpx") for k in range(7)],
            ),
        },
        date=days_before(T, 200),
    )
    repo.start_pr_branch("feature", "main")
    repo.commit_files("PR head (T, docs only)", {"docs/pr.md": "PR docs\n"}, date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature")
    return Fixture(
        "f4_13_old_history",
        repo,
        pr,
        facts={
            "window_end": T.isoformat(),
            "window_days": 90,
            "recent_unavailable_reason": "no relevant sites in the window",
            "rules": {
                "10%": {"id": "AGENTS.md:1", "verdict": "Stale", "overall": (0, 10)},
                "30%": {"id": "AGENTS.md:2", "verdict": "Contested", "overall": (3, 10)},
            },
        },
        choices={
            "sites": "ten print calls (0%) and three requests plus seven httpx (30%)",
            "dates": "all sites T-200d; the PR head is a docs-only commit at T",
        },
    )


# ---------------------------------------------------------------------------- AC-E.19
E_19_INSUFFICIENT_RULE = "Use logging, not print."
E_19_STALE_RULE = "Use requests for HTTP calls."


def e_19_four_sites(root: Path, *, number: int = 1) -> Fixture:
    """AC-E.19: a 4-site Insufficient rule beside a Stale control in one PR run.

    Both rules are present and unchanged on ``AGENTS.md``. At the merge base the print
    rule follows in five logger calls (overall 5 of 5, Holds), so the two sides of that
    rule are distinguishable. The PR replaces them with four ``print`` calls (overall 0
    of 4, below the default minimum of 5, so Insufficient data) and adds five ``httpx``
    calls (overall 0 of 5, Stale) at T-30d, inside the 90-day window. The head commit
    itself is docs-only at T. Only the Stale rule is a warning, so the comment and the
    annotations must name it alone while the summary lists both verdicts.
    """
    repo = GitRepo.init(root / "e_19")
    repo.commit_files(
        "rules and following print sites at the merge base",
        {
            "AGENTS.md": f"- {E_19_INSUFFICIENT_RULE}\n- {E_19_STALE_RULE}\n",
            "src/insufficient.py": _py(_logger_lines("base", 5)),
        },
        date=days_before(T, 200),
    )
    repo.start_pr_branch("feature", "main")
    repo.commit_files(
        "PR sites (T-30d): four print and five httpx calls",
        {
            "src/insufficient.py": _py(_print_lines("insufficient", 4)),
            "src/stale.py": _f4_9_file(
                _F4_9_HTTP_HEADER, _f4_9_http_calls(following=0, contradicting=5)
            ),
        },
        date=days_before(T, 30),
    )
    repo.commit_files("PR head (T, docs only)", {"docs/pr.md": "PR docs\n"}, date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature")
    return Fixture(
        "e_19_four_sites",
        repo,
        pr,
        facts={
            "rules": {
                "insufficient": {
                    "id": "AGENTS.md:1",
                    "text": E_19_INSUFFICIENT_RULE,
                    "verdict": "Insufficient data",
                    "overall": (0, 4),
                    "base_verdict": "Holds",
                    "base_overall": (5, 5),
                },
                "stale": {
                    "id": "AGENTS.md:2",
                    "text": E_19_STALE_RULE,
                    "verdict": "Stale",
                    "overall": (0, 5),
                },
            },
            "window_end": T.isoformat(),
            "window_days": 90,
        },
        choices={
            "sites": "base five logger calls become four print calls; five httpx calls added",
            "dates": "head sites at T-30d (inside the 90-day window), PR head T (docs only)",
            "control": "the 5-site rule is Stale, so the run does emit one finding",
        },
    )


# ---------------------------------------------------------------------------- AC-F3.12
F3_12_TEST_FILE_VARIANTS = {
    None: {},
    "root_conftest": {},  # the AC's conftest.py is already at the root
    "test_star": {"src/test_helpers.py": "test_*.py"},
    "star_test": {"src/helpers_test.py": "*_test.py"},
    "nested_pkg_tests": {"src/pkg/tests/helpers.py": "nested tests/ dir"},
    "nested_conftest": {"src/pkg/conftest.py": "nested conftest.py"},
}


def f3_12_script_contexts(root: Path, variant: str | None = None) -> Fixture:
    """AC-F3.12: print() in tests/scripts/bin/__main__/console-script modules is not a site.

    Relevant sites = 5 (the logger calls in src/lib.py), with or without the CR B2 variants.
    """
    if variant not in F3_12_TEST_FILE_VARIANTS:
        raise ValueError(variant)
    repo = GitRepo.init(root / f"f3_12_{variant or 'base'}")
    files = {
        "AGENTS.md": f"- {LOGGING_RULE}\n",
        "tests/test_x.py": 'def test_x() -> None:\n    print("in a test")\n',
        "conftest.py": 'print("conftest")\n',
        "scripts/run.py": 'print("script")\n',
        "bin/tool.py": 'print("bin tool")\n',
        "cli.py": (
            'def main() -> None:\n    print("cli main")\n\n\n'
            'if __name__ == "__main__":\n    print("starting")\n    main()\n'
        ),
        "pyproject.toml": (
            '[project]\nname = "mytool"\nversion = "0.0.0"\n\n'
            '[project.scripts]\nmytool = "mytool.entry:main"\n'
        ),
        "src/mytool/__init__.py": "",
        "src/mytool/entry.py": 'def main() -> None:\n    print("console script")\n',
        "src/lib.py": _py(_logger_lines("lib", 5)),
    }
    for path in F3_12_TEST_FILE_VARIANTS[variant]:
        files[path] = 'print("test-like file")\n'
    repo.commit_files("fixture", files, date=days_before(T, 10))
    print_files = sorted(p for p in files if p.endswith(".py") and "print(" in files[p])
    return Fixture(
        f"f3_12_{variant or 'base'}",
        repo,
        None,
        facts={
            "rule_text": LOGGING_RULE,
            "relevant_sites": 5,
            "following": 5,
            "contradicting": 0,
            "adherence": 100.0,
            "site_files": ["src/lib.py"],
            "print_files_not_sites": print_files,
            "console_script_module": "src/mytool/entry.py",
        },
        choices={
            "cli_prints": "cli.py has a print() in a function and in the __main__ block; the AC "
            "says none of its prints are sites, i.e. the whole file is a script",
            "console_script": "[project.scripts] mytool = 'mytool.entry:main' resolved to "
            "src/mytool/entry.py (DESIGN §12 A-4)",
            "conftest": "AC says `conftest.py` without a folder; placed at the root",
        },
    )


# ---------------------------------------------------------------------------- AC-F6.4
F6_4_VARIANTS = ("tie", "swap", "prohibition")
F6_4_TIE_RULE = "Use requests for HTTP calls."
F6_4_SWAP_RULE = "Use logging, not print."
F6_4_PROHIBITION_RULE = "Never use print()."


def _http_mixed_module(httpx_count: int, aiohttp_count: int) -> str:
    """A module with ``httpx.get`` and ``aiohttp.ClientSession`` sites (both are sites)."""
    lines = ['"""HTTP sites."""', "import aiohttp", "import httpx", "", ""]
    for index in range(1, httpx_count + 1):
        lines.append(
            f"def httpx_{index}(url: str) -> object:\n    return httpx.get(url, timeout=5)"
        )
        lines.append("")
        lines.append("")
    for index in range(1, aiohttp_count + 1):
        lines.append(
            f"def aiohttp_{index}(url: str) -> object:\n    return aiohttp.ClientSession()"
        )
        lines.append("")
        lines.append("")
    return "\n".join(lines)


def f6_4_httpx_aiohttp_tie(root: Path, variant: str = "tie", *, number: int = 1) -> Fixture:
    """AC-F6.4: the tie, the two-option swap and the prohibition-only suggestion.

    ``tie``: base 20 requests (Holds), head 10 httpx and 10 aiohttp, so the two
    alternatives tie and no single replacement is proposed.
    ``swap``: "Use logging, not print." at base is 20 logger calls (Holds); the PR leaves
    18 print and 2 logger calls, so the suggestion swaps both options.
    ``prohibition``: "Never use print()." at base is 20 logger calls (follows); the PR
    leaves 18 print and 2 logger calls, so the observed practice is print and no generated
    replacement sentence is allowed.
    """
    if variant not in F6_4_VARIANTS:
        raise ValueError(variant)
    repo = GitRepo.init(root / f"f6_4_{variant}")
    if variant == "tie":
        rule = F6_4_TIE_RULE
        base_code = _http_module("HTTP.", ["requests"], [(f"r{k}", "requests") for k in range(20)])
        head_code = _http_mixed_module(10, 10)
        code_path = "src/api.py"
    elif variant == "swap":
        rule = F6_4_SWAP_RULE
        base_code = _py(_logger_lines("old", 20))
        head_code = _py([*_print_lines("new", 18), *_logger_lines("new", 2)])
        code_path = "src/app.py"
    else:
        rule = F6_4_PROHIBITION_RULE
        base_code = _py(_logger_lines("old", 20))
        head_code = _py([*_print_lines("new", 18), *_logger_lines("new", 2)])
        code_path = "src/app.py"
    repo.commit_files(
        "rule and following sites (T-200d)",
        {"AGENTS.md": f"- {rule}\n", code_path: base_code},
        date=days_before(T, 200),
    )
    fork = repo.start_pr_branch(f"feature/f6-4-{variant}", "main")
    repo.commit_files(
        "PR contradicts the rule",
        {code_path: head_code},
        date=T,
    )
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch=f"feature/f6-4-{variant}")
    assert pr.merge_base == fork
    return Fixture(
        f"f6_4_{variant}",
        repo,
        pr,
        facts={
            "variant": variant,
            "rule_file": "AGENTS.md",
            "rule_line": 1,
            "rule_text": rule,
            "base_verdict": "Holds",
            "head_verdict": "Stale",
            "case": "made-stale-by-code",
            "causing_file": code_path,
            "tie_options": ("httpx", "aiohttp") if variant == "tie" else (),
            "tie_sites": 10 if variant == "tie" else 0,
            "swap_new_text": "Use print, not logging." if variant == "swap" else None,
            "observed_option": "print" if variant == "prohibition" else None,
            "observed_sites": 18 if variant == "prohibition" else 0,
        },
        choices={
            "scope": "one rule per variant, so no two checkers can conflict",
            "dates": "base T-200d, PR head T, base advance T-2d",
        },
    )


f6_4 = f6_4_httpx_aiohttp_tie


# ---------------------------------------------------------------------------- AC-F6.9
F6_9_RULES = [
    "Use logging, not print.",
    "Prefer logging over print.",
    "Use requests for HTTP calls.",
    "Use pytest, not unittest.",
    "Use f-strings for string formatting.",
    "Store money as integer cents.",
    "Always keep functions small",
]
F6_9_CONFIG = "version: 1\ncheckers:\n  money:\n    enabled: true\n"


def _format_module(prefix: str, fstrings: int, formats: int) -> str:
    lines = [f'{prefix}_f_{index} = f"value {{x}}"' for index in range(1, fstrings + 1)]
    lines += [
        f'{prefix}_fmt_{index} = "value {{}}".format({index})' for index in range(1, formats + 1)
    ]
    return '"""Formatting sites."""\n\n\n' + "\n".join(lines) + "\n"


def _money_module() -> str:
    return '"""Money sites."""\n\n\nprice_1 = 100\ntotal_2 = 250\nfee_3 = 30\ntax_4 = 12\n'


def f6_9_all_verdicts(root: Path, *, number: int = 1) -> Fixture:
    """AC-F6.9: every verdict, one unparseable file and exactly 2 pre-existing stale rules.

    Two logging rules are Stale at both sides (2 of 20 overall, 1 of 10 recent). The HTTP
    rule is Contested (10 of 20, 2 of 4 recent), the test-framework rule Migrating (9 of
    20, 3 of 4 recent), the f-string rule Holds (17 of 20, 4 of 5 recent), the money rule
    Insufficient data (4 of 4, no recent site) and the unrecognized sentence Not
    verifiable. The PR adds only the config that enables the experimental money checker;
    the code is unchanged, so no rule changes status.
    """
    repo = GitRepo.init(root / "f6_9")
    repo.commit_files(
        "old sites for every verdict (T-200d)",
        {
            "AGENTS.md": "".join(f"- {rule}\n" for rule in F6_9_RULES),
            "src/log_old.py": _py([*_logger_lines("old", 1), *_print_lines("old", 9)]),
            "src/http_old.py": _http_module(
                "HTTP.",
                ["httpx", "requests"],
                [(f"r{k}", "requests") for k in range(8)] + [(f"h{k}", "httpx") for k in range(8)],
            ),
            "tests/test_old.py": _pytest_and_unittest_file(6, 10),
            "src/format_old.py": _format_module("old", 13, 2),
            "src/money_old.py": _money_module(),
            "src/broken.py": "def broken(:\n    pass\n",
        },
        date=days_before(T, 200),
    )
    repo.commit_files(
        "recent sites inside the window (T-30d)",
        {
            "src/log_recent.py": _py([*_logger_lines("recent", 1), *_print_lines("recent", 9)]),
            "src/http_recent.py": _http_module(
                "HTTP.",
                ["httpx", "requests"],
                [(f"r{k}", "requests") for k in range(2)] + [(f"h{k}", "httpx") for k in range(2)],
            ),
            "tests/test_recent.py": _pytest_and_unittest_file(3, 1),
            "src/format_recent.py": _format_module("recent", 4, 1),
        },
        date=days_before(T, 30),
    )
    fork = repo.start_pr_branch("feature/money-config", "main")
    repo.commit_files(
        "Enable the money checker",
        {".conventiondrift.yml": F6_9_CONFIG},
        date=T,
    )
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/money-config")
    assert pr.merge_base == fork
    return Fixture(
        "f6_9_all_verdicts",
        repo,
        pr,
        facts={
            "rules": {
                "logging_a": {"line": 1, "verdict": "Stale", "overall": (2, 20), "recent": (1, 10)},
                "logging_b": {"line": 2, "verdict": "Stale", "overall": (2, 20), "recent": (1, 10)},
                "http": {"line": 3, "verdict": "Contested", "overall": (10, 20), "recent": (2, 4)},
                "tests": {"line": 4, "verdict": "Migrating", "overall": (9, 20), "recent": (3, 4)},
                "format": {"line": 5, "verdict": "Holds", "overall": (17, 20), "recent": (4, 5)},
                "money": {
                    "line": 6,
                    "verdict": "Insufficient data",
                    "overall": (4, 4),
                    "recent_reason": "no relevant sites in the window",
                },
                "unrecognized": {
                    "line": 7,
                    "verdict": "Not verifiable",
                    "overall": (0, 0),
                    "recent_reason": "no history",
                },
            },
            "preexisting": 2,
            "preexisting_text": "2 pre-existing stale rules",
            "skipped_file": "src/broken.py",
            "skipped_reason": "syntax error",
            "window_end": T.isoformat(),
            "window_days": 90,
            "policy_source": "head",
        },
        choices={
            "money": "4 old integer-cent sites, below min-sites, with the checker enabled by a "
            "head config; recent is unavailable because no relevant site is in the window",
            "unrecognized": "an instruction sentence no checker maps, so Not verifiable",
            "broken": "src/broken.py is present on both sides and is skipped as a syntax error",
            "dates": "old sites T-200d, recent sites T-30d, PR head T, base advance T-2d",
        },
    )


f6_9 = f6_9_all_verdicts


# ---------------------------------------------------------------------------- AC-F6.13
F6_13_RULE = "Use requests for HTTP calls"


def f6_13_twelve_findings(root: Path, *, number: int = 1) -> Fixture:
    """AC-F6.13: 12 unique case 1 findings at AGENTS.md lines 1 to 12.

    The base has 20 requests sites (every rule Holds); the PR rewrites them all to httpx,
    so every rule is Stale at head and the PR caused it. One preferred option per rule,
    so no two rules conflict.
    """
    repo = GitRepo.init(root / "f6_13")
    rules = [f"{F6_13_RULE} {index}." for index in range(1, 13)]
    repo.commit_files(
        "12 rules and 20 requests sites (T-200d)",
        {
            "AGENTS.md": "".join(f"- {rule}\n" for rule in rules),
            "src/api.py": _http_module(
                "HTTP.", ["requests"], [(f"r{k}", "requests") for k in range(20)]
            ),
        },
        date=days_before(T, 200),
    )
    fork = repo.start_pr_branch("feature/twelve", "main")
    repo.commit_files(
        "Switch all sites to httpx",
        {"src/api.py": _http_module("HTTP.", ["httpx"], [(f"h{k}", "httpx") for k in range(20)])},
        date=T,
    )
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/twelve")
    assert pr.merge_base == fork
    return Fixture(
        "f6_13_twelve_findings",
        repo,
        pr,
        facts={
            "findings": 12,
            "lines": tuple(range(1, 13)),
            "rule_texts": tuple(rules),
            "case": "made-stale-by-code",
            "causing_file": "src/api.py",
            "annotation_cap": 10,
            "not_annotated": 2,
            "not_annotated_text": "2 findings not annotated",
        },
        choices={
            "rules": "12 distinct sentences that all prefer requests; one checker, one option, "
            "so no pair conflicts",
            "dates": "base T-200d, PR head T, base advance T-2d",
        },
    )


f6_13 = f6_13_twelve_findings


# ---------------------------------------------------------------------------- AC-E.3
E_3_REQUESTS_RULE = "Use requests for HTTP calls"
E_3_HTTPX_RULE = "Use httpx for HTTP calls"


def e_3_agents_vs_claude(root: Path, *, number: int = 1) -> Fixture:
    """AC-E.3: root AGENTS.md prefers requests, root CLAUDE.md prefers httpx.

    At the merge base 4 of 40 sites use requests (10%) and 2 of the 5 recent sites do
    (40%), so the requests rule is Contested. The PR replaces the remaining requests
    sites, making it 0 of 40 at head, but the cross-file conflict suppresses the entry.
    """
    repo = GitRepo.init(root / "e_3")
    old = [("requests", "requests")] * 2 + [(f"h{k}", "httpx") for k in range(33)]
    recent = [("requests", "requests")] * 2 + [(f"rh{k}", "httpx") for k in range(3)]
    repo.commit_files(
        "root rules and old sites (T-200d)",
        {
            "AGENTS.md": f"- {E_3_REQUESTS_RULE}\n",
            "CLAUDE.md": f"- {E_3_HTTPX_RULE}\n",
            "src/api.py": _http_module("API.", ["httpx", "requests"], old),
        },
        date=days_before(T, 200),
    )
    repo.commit_files(
        "recent sites (T-30d)",
        {"src/recent.py": _http_module("Recent.", ["httpx", "requests"], recent)},
        date=days_before(T, 30),
    )
    fork = repo.start_pr_branch("feature/all-httpx", "main")
    repo.commit_files(
        "Replace the remaining requests sites",
        {
            "src/api.py": _http_module("API.", ["httpx"], [(f"h{k}", "httpx") for k in range(35)]),
            "src/recent.py": _http_module(
                "Recent.", ["httpx"], [(f"rh{k}", "httpx") for k in range(5)]
            ),
        },
        date=T,
    )
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/all-httpx")
    assert pr.merge_base == fork
    return Fixture(
        "e_3_agents_vs_claude",
        repo,
        pr,
        facts={
            "requests": {
                "file": "AGENTS.md",
                "line": 1,
                "text": E_3_REQUESTS_RULE,
                "base_verdict": "Contested",
                "base_overall": (4, 40),
                "base_recent": (2, 5),
                "head_verdict": "Stale",
                "head_overall": (0, 40),
            },
            "httpx": {
                "file": "CLAUDE.md",
                "line": 1,
                "text": E_3_HTTPX_RULE,
                "base_verdict": "Holds",
                "head_verdict": "Holds",
            },
            "comments": 0,
            "annotations": 0,
        },
        choices={
            "sites": "35 old sites (2 requests) and 5 recent (2 requests): 4 of 40 and 2 of 5",
            "conflict": "both rules are at the repository root, so their scopes overlap",
            "dates": "old T-200d, recent T-30d, PR head T, base advance T-2d",
        },
    )


e_3 = e_3_agents_vs_claude


# ---------------------------------------------------------------------------- AC-E.4
E_4_ROOT_RULE = "Use requests for HTTP calls"
E_4_BILLING_RULE = "Use httpx for HTTP calls"


def e_4_root_vs_billing(root: Path, *, number: int = 1) -> Fixture:
    """AC-E.4: a root rule and a nested rule with disjoint preferred options conflict."""
    repo = GitRepo.init(root / "e_4")
    repo.commit_files(
        "root and billing rules (T-200d)",
        {
            "AGENTS.md": f"- {E_4_ROOT_RULE}\n",
            "services/billing/AGENTS.md": f"# Billing rules\n- {E_4_BILLING_RULE}\n",
            "src/api.py": _http_module(
                "API.", ["requests"], [(f"r{k}", "requests") for k in range(10)]
            ),
            "services/billing/client.py": _http_module(
                "Billing.", ["httpx"], [(f"b{k}", "httpx") for k in range(10)]
            ),
        },
        date=days_before(T, 200),
    )
    fork = repo.start_pr_branch("feature/root-httpx", "main")
    repo.commit_files(
        "Root code moves to httpx",
        {"src/api.py": _http_module("API.", ["httpx"], [(f"h{k}", "httpx") for k in range(10)])},
        date=T,
    )
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/root-httpx")
    assert pr.merge_base == fork
    return Fixture(
        "e_4_root_vs_billing",
        repo,
        pr,
        facts={
            "root": {
                "file": "AGENTS.md",
                "line": 1,
                "text": E_4_ROOT_RULE,
                "head_verdict": "Stale",
            },
            "billing": {
                "file": "services/billing/AGENTS.md",
                "line": 2,
                "text": E_4_BILLING_RULE,
                "head_verdict": "Holds",
            },
            "comments": 0,
            "annotations": 0,
        },
        choices={
            "scopes": "the root rule covers the whole repo, so it overlaps the billing scope",
            "dates": "base T-200d, PR head T, base advance T-2d",
        },
    )


e_4 = e_4_root_vs_billing


# ---------------------------------------------------------------------------- AC-E.8
def e_8_renames(root: Path, *, number: int = 1) -> Fixture:
    """AC-E.8: a rename-only PR leaves every count unchanged and posts no comment."""
    repo = GitRepo.init(root / "e_8")
    repo.commit_files(
        "rule and following sites (T-200d)",
        {"AGENTS.md": f"- {F5_3_RULE}\n", "src/app.py": _py(_logger_lines("app", 20))},
        date=days_before(T, 200),
    )
    fork = repo.start_pr_branch("feature/rename", "main")
    repo.move("src/app.py", "src/moved/app.py")
    repo.commit("Move app.py within the same scope", date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/rename")
    assert pr.merge_base == fork
    return Fixture(
        "e_8_renames",
        repo,
        pr,
        facts={
            "rule_line": 1,
            "rule_text": F5_3_RULE,
            "overall": (20, 20),
            "verdict": "Holds",
            "comments": 0,
            "rules_changed": 0,
        },
        choices={
            "rename": "git mv src/app.py src/moved/app.py, content byte-identical",
            "dates": "sites T-200d, rename T, base advance T-2d",
        },
    )


e_8 = e_8_renames


# ---------------------------------------------------------------------------- AC-E.9
E_9_RULE = "Use httpx for HTTP calls."


def e_9_billing_move(root: Path, *, number: int = 1) -> Fixture:
    """AC-E.9: moving the 3 requests sites out of the billing scope makes the rule Hold.

    ``services/billing/CLAUDE.md`` line 2 prefers httpx. The 10 billing sites are 7 httpx
    in ``api.py`` and 3 requests in ``client.py`` (70% overall and recent -> Contested).
    The PR moves ``client.py`` unchanged to ``shared/client.py``, outside the scope, so at
    head the rule has 7 sites, all httpx (100% -> Holds). Contested to Holds is not case
    1, 2 or 3, so no comment entry and no annotation.
    """
    repo = GitRepo.init(root / "e_9")
    repo.commit_files(
        "billing rule and 10 sites (T-30d)",
        {
            "services/billing/CLAUDE.md": f"# Billing\n- {E_9_RULE}\n",
            "services/billing/api.py": _http_module(
                "Billing API.", ["httpx"], [(f"h{k}", "httpx") for k in range(7)]
            ),
            "services/billing/client.py": _http_module(
                "Billing client.", ["requests"], [(f"r{k}", "requests") for k in range(3)]
            ),
        },
        date=days_before(T, 30),
    )
    fork = repo.start_pr_branch("feature/move-client", "main")
    repo.move("services/billing/client.py", "shared/client.py")
    repo.commit("Move the client out of the billing scope", date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/move-client")
    assert pr.merge_base == fork
    return Fixture(
        "e_9_billing_move",
        repo,
        pr,
        facts={
            "rule_file": "services/billing/CLAUDE.md",
            "rule_line": 2,
            "rule_text": E_9_RULE,
            "base_overall": (7, 10),
            "base_recent": (7, 10),
            "base_verdict": "Contested",
            "head_overall": (7, 7),
            "head_verdict": "Holds",
            "comments": 0,
            "annotations": 0,
        },
        choices={
            "sites": "7 httpx in billing/api.py, 3 requests in billing/client.py, all T-30d",
            "move": "client.py moves to shared/client.py with identical content",
        },
    )


e_9 = e_9_billing_move


# ---------------------------------------------------------------------------- AC-E.10
E_10_OTHER_RULES = [
    "Use requests for HTTP calls.",
    "Use f-strings for string formatting.",
    "Use pytest, not unittest.",
    "Always keep functions small",
]


def e_10_delete_agents(root: Path, *, number: int = 1) -> Fixture:
    """AC-E.10: deleting AGENTS.md reports the one Stale rule as fixed and 4 as removed."""
    repo = GitRepo.init(root / "e_10")
    repo.commit_files(
        "five rules and their sites (T-200d)",
        {
            "AGENTS.md": "".join(f"- {rule}\n" for rule in [F5_3_RULE, *E_10_OTHER_RULES]),
            "src/log.py": _py(_print_lines("log", 20)),
            "src/http.py": _http_module(
                "HTTP.", ["requests"], [(f"r{k}", "requests") for k in range(20)]
            ),
            "src/fmt.py": _format_module("fmt", 20, 0),
            "tests/test_app.py": _pytest_and_unittest_file(20, 0),
        },
        date=days_before(T, 200),
    )
    fork = repo.start_pr_branch("feature/delete-agents", "main")
    repo.delete("AGENTS.md")
    repo.commit("Delete the instruction file", date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/delete-agents")
    assert pr.merge_base == fork
    return Fixture(
        "e_10_delete_agents",
        repo,
        pr,
        facts={
            "fixed_rule": F5_3_RULE,
            "fixed_line": 1,
            "removed_rules": E_10_OTHER_RULES,
            "removed_lines": (2, 3, 4, 5),
            "comments": 1,
            "warnings": 0,
        },
        choices={
            "rules": "one Stale logging rule and four non-Stale rules (Holds, Holds, Holds, "
            "Not verifiable)",
            "dates": "base T-200d, delete T, base advance T-2d",
        },
    )


e_10 = e_10_delete_agents


# ---------------------------------------------------------------------------- AC-E.11
def e_11_doc_only(root: Path, *, number: int = 1) -> Fixture:
    """AC-E.11: an instruction-only PR lists only the added contradicted rule."""
    repo = GitRepo.init(root / "e_11")
    base_agents = "".join(f"- {rule}\n" for rule in F5_2_FILLER_RULES) + "- Be nice to reviewers.\n"
    repo.commit_files(
        "11 rules and an unrelated sentence (T-30d)",
        {
            "AGENTS.md": base_agents,
            "src/app.py": "".join(
                '"""App module."""\nimport logging\n\n'
                "logger = logging.getLogger(__name__)\n\n\n"
                + "".join(
                    f"{line}\n"
                    for line in [*_logger_lines("logged", 18), *_print_lines("debug", 2)]
                )
            ),
        },
        date=days_before(T, 30),
    )
    fork = repo.start_pr_branch("feature/print-rule", "main")
    head_agents = (
        "".join(f"- {rule}\n" for rule in F5_2_FILLER_RULES)
        + f"- {F5_2_RULE}\n"
        + "- Be kind to reviewers.\n"
    )
    repo.commit_files("Add the print rule and edit a sentence", {"AGENTS.md": head_agents}, date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/print-rule")
    assert pr.merge_base == fork
    return Fixture(
        "e_11_doc_only",
        repo,
        pr,
        facts={
            "rule_file": "AGENTS.md",
            "rule_line": 12,
            "rule_text": F5_2_RULE,
            "case": "stale-rule-added",
            "edited_sentence": "Be kind to reviewers.",
            "comments": 1,
        },
        choices={
            "edit": "the unrelated sentence moves from line 12 to line 13 and changes wording",
            "dates": "sites T-30d, PR head T, base advance T-2d",
        },
    )


e_11 = e_11_doc_only


# ---------------------------------------------------------------------------- AC-E.13
def e_13_500_findings(root: Path) -> Fixture:
    """AC-E.13: a generated in-memory fixture hook; the test builds 500 findings itself.

    A 500-rule real repository would be dominated by extraction caps, so the renderer bound
    is tested over a generated ``Result`` instead. The fixture carries no git repository.
    """
    return Fixture(
        "e_13_500_findings",
        GitRepo.init(root / "e_13"),
        None,
        facts={
            "findings": 500,
            "annotation_cap": 10,
            "not_annotated": 490,
            "not_annotated_text": "490 findings not annotated",
            "max_comment_chars": 65_536,
        },
        choices={"shape": "500 in-memory findings; no repository is read"},
    )


e_13 = e_13_500_findings


# ---------------------------------------------------------------------------- AC-E.20
E_20_RULE = "Use httpx for HTTP calls"


def e_20_dup_lines(root: Path, *, number: int = 1) -> Fixture:
    """AC-E.20: the same rule on AGENTS.md lines 3 and 20 is one entry at line 3."""
    repo = GitRepo.init(root / "e_20")
    agents = "# Agent rules\n\n" + f"- {E_20_RULE}\n" + "\n" * 16 + f"- {E_20_RULE}\n"
    repo.commit_files(
        "duplicate rule and following sites (T-200d)",
        {
            "AGENTS.md": agents,
            "src/api.py": _http_module("HTTP.", ["httpx"], [(f"h{k}", "httpx") for k in range(20)]),
        },
        date=days_before(T, 200),
    )
    fork = repo.start_pr_branch("feature/dup", "main")
    repo.commit_files(
        "Make the duplicate rule stale",
        {
            "src/api.py": _http_module(
                "HTTP.", ["requests"], [(f"r{k}", "requests") for k in range(20)]
            )
        },
        date=T,
    )
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/dup")
    assert pr.merge_base == fork
    return Fixture(
        "e_20_dup_lines",
        repo,
        pr,
        facts={
            "rule_file": "AGENTS.md",
            "rule_line": 3,
            "also_at": 20,
            "rule_text": E_20_RULE,
            "case": "made-stale-by-code",
            "comments": 1,
            "entries": 1,
        },
        choices={
            "lines": "line 1 is a heading, line 2 blank, the rule on line 3, 16 blank lines, "
            "the same rule again on line 20",
            "dates": "base T-200d, PR head T, base advance T-2d",
        },
    )


e_20 = e_20_dup_lines


# ---------------------------------------------------------------------------- AC-E.21
E_21_USE = "Use requests for HTTP calls"
E_21_NEVER = "Never use requests."


def e_21_both_ways(root: Path, *, number: int = 1) -> Fixture:
    """AC-E.21: one file states the rule both ways, so the pair conflicts with no warning."""
    repo = GitRepo.init(root / "e_21")
    agents = f"# Agent rules\n\n- {E_21_USE}\n" + "\n" * 4 + f"- {E_21_NEVER}\n"
    repo.commit_files(
        "both rule forms and requests sites (T-200d)",
        {
            "AGENTS.md": agents,
            "src/api.py": _http_module(
                "HTTP.", ["requests"], [(f"r{k}", "requests") for k in range(10)]
            ),
        },
        date=days_before(T, 200),
    )
    fork = repo.start_pr_branch("feature/docs", "main")
    repo.commit_files("Docs only", {"docs/pr.md": "PR docs\n"}, date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/docs")
    assert pr.merge_base == fork
    return Fixture(
        "e_21_both_ways",
        repo,
        pr,
        facts={
            "use_line": 3,
            "never_line": 8,
            "use_text": E_21_USE,
            "never_text": E_21_NEVER,
            "comments": 0,
            "annotations": 0,
        },
        choices={
            "lines": "line 1 heading, line 2 blank, 'Use requests' line 3, four blank lines, "
            "'Never use requests.' line 8",
            "code": "10 requests calls; the prohibition rule is Stale but conflicts",
        },
    )


e_21 = e_21_both_ways


# ---------------------------------------------------------------------------- AC-F7.1/F7.2/F7.3
F7_PREEXISTING_RULES = [
    "Use logging, not print.",
    "Use requests for HTTP calls.",
    "Use pytest, not unittest.",
]


def f7_preexisting_only(root: Path, *, number: int = 1) -> Fixture:
    """F7.1 to F7.3: only pre-existing stale rules, and the PR changes docs only."""
    repo = GitRepo.init(root / "f7_preexisting")
    repo.commit_files(
        "three stale rules (T-200d)",
        {
            "AGENTS.md": "".join(f"- {rule}\n" for rule in F7_PREEXISTING_RULES),
            "src/log.py": _py([*_logger_lines("old", 2), *_print_lines("old", 18)]),
            "src/http.py": _http_module(
                "HTTP.",
                ["requests", "httpx"],
                [(f"r{k}", "requests") for k in range(2)] + [(f"h{k}", "httpx") for k in range(18)],
            ),
            "tests/test_app.py": _pytest_and_unittest_file(2, 18),
        },
        date=days_before(T, 200),
    )
    fork = repo.start_pr_branch("feature/docs", "main")
    repo.commit_files("Docs only", {"docs/pr.md": "PR docs\n"}, date=T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=days_before(T, 2))
    pr = repo.pull_request(number=number, base_branch="main", head_branch="feature/docs")
    assert pr.merge_base == fork
    return Fixture(
        "f7_preexisting_only",
        repo,
        pr,
        facts={
            "preexisting": 3,
            "preexisting_text": "3 pre-existing stale rules",
            "stale": 3,
            "new_stale": 0,
            "comments": 0,
        },
        choices={
            "rules": "all three canonical rules are Stale at the merge base and at head",
            "dates": "sites T-200d, PR head T (docs only), base advance T-2d",
        },
    )


f7_preexisting = f7_preexisting_only
