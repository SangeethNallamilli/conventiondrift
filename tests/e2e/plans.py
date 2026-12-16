"""Fixture plans for the Set T sandbox drivers (CON-56 slices 1-3).

The plans are extracted from the canonical offline builders in ``tests/fixtures/builders.py``
so the live fixtures use the same trees, commit dates and expected facts as the local specs.
Each plan is a small commit graph that the sandbox driver replays through the GitHub Git Data
API.
"""

from __future__ import annotations

import importlib
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from e2e.security import (
    HOSTILE_PATH,
    HOSTILE_RULE,
    INJECT_PATH,
    INJECT_RULE,
    N3_14_PATH,
    N3_14_RULE,
    N3_15_IDENTIFIERS,
    REGULAR_RULE,
)


def _builders() -> Any:
    """Load the canonical offline builders without a static package-name collision."""
    return importlib.import_module("fixtures.builders")


@dataclass(frozen=True, slots=True)
class CommitSpec:
    key: str
    message: str
    files: Mapping[str, bytes]
    parents: tuple[str, ...]
    author_name: str
    author_email: str
    author_date: str
    committer_name: str
    committer_email: str
    committer_date: str


@dataclass(frozen=True, slots=True)
class FixturePlan:
    name: str
    commits: tuple[CommitSpec, ...]
    base_branch: str
    head_branch: str
    base_key: str
    head_key: str
    facts: Mapping[str, Any]

    def commit(self, key: str) -> CommitSpec:
        for spec in self.commits:
            if spec.key == key:
                return spec
        raise KeyError(key)


def _git_bytes(repo: Any, *args: str) -> bytes:
    completed = subprocess.run(  # noqa: S603 - argv list, fixed git call
        ["git", *args],  # noqa: S607 - git from PATH by design
        cwd=repo.path,
        env=repo.env(),
        capture_output=True,
        check=True,
    )
    return bytes(completed.stdout)


def _commit_spec(repo: Any, key: str, rev: str, parents: tuple[str, ...]) -> CommitSpec:
    raw = _git_bytes(
        repo, "show", "-s", "--format=%B%x00%an%x00%ae%x00%aI%x00%cn%x00%ce%x00%cI", rev
    ).decode("utf-8")
    message, an, ae, ad, cn, ce, cd = raw.split("\x00")
    paths = _git_bytes(repo, "ls-tree", "-r", "--name-only", rev).decode("utf-8").splitlines()
    files: dict[str, bytes] = {}
    for path in paths:
        if path:
            files[path] = _git_bytes(repo, "show", f"{rev}:{path}")
    return CommitSpec(
        key=key,
        message=message.strip(),
        files=files,
        parents=parents,
        author_name=an,
        author_email=ae,
        author_date=ad.strip(),
        committer_name=cn,
        committer_email=ce,
        committer_date=cd.strip(),
    )


def _f5_1_plan(tmp_path: Path) -> FixturePlan:
    fixture = _builders().f5_1_requests_to_httpx(tmp_path / "plan")
    assert fixture.pr is not None
    repo = fixture.repo
    fork = fixture.pr.merge_base
    parents_of_fork = repo.parents(fork)
    if len(parents_of_fork) != 1:
        raise AssertionError("f5_1 fork must have exactly one parent")
    initial = parents_of_fork[0]
    commits = (
        _commit_spec(repo, "initial", initial, ()),
        _commit_spec(repo, "fork", fork, ("initial",)),
        _commit_spec(repo, "head", fixture.pr.head, ("fork",)),
        _commit_spec(repo, "base_advance", fixture.pr.base_tip, ("fork",)),
    )
    return FixturePlan(
        name=fixture.name,
        commits=commits,
        base_branch=fixture.pr.base_branch,
        head_branch=fixture.pr.head_branch,
        base_key="base_advance",
        head_key="head",
        facts=dict(fixture.facts),
    )


def _f5_2_plan(tmp_path: Path) -> FixturePlan:
    fixture = _builders().f5_2_print_rule_added(tmp_path / "plan")
    assert fixture.pr is not None
    repo = fixture.repo
    fork = fixture.pr.merge_base
    commits = (
        _commit_spec(repo, "base", fork, ()),
        _commit_spec(repo, "head", fixture.pr.head, ("base",)),
        _commit_spec(repo, "base_advance", fixture.pr.base_tip, ("base",)),
    )
    return FixturePlan(
        name=fixture.name,
        commits=commits,
        base_branch=fixture.pr.base_branch,
        head_branch=fixture.pr.head_branch,
        base_key="base_advance",
        head_key="head",
        facts=dict(fixture.facts),
    )


def f5_1_plan(tmp_path: Path) -> FixturePlan:
    """Canonical AC-F5.1 plan (also used by F6.2, F6.8, F6.11, N3.4, E.22, E.23)."""
    return _f5_1_plan(tmp_path)


def f5_2_plan(tmp_path: Path) -> FixturePlan:
    """Canonical AC-F5.2 plan (used by AC-F6.8's line-12 annotation half)."""
    return _f5_2_plan(tmp_path)


def second_push_files(plan: FixturePlan) -> tuple[str, dict[str, bytes]]:
    """Files for AC-F6.2's second push: one httpx call in ``src/api/users.py`` becomes requests.

    The total HTTP sites stay 40 and the requests count at head goes from 0 to 1, so the
    finding's after-count changes while the causing file stays ``src/api/client.py``.
    """
    original = dict(plan.commit(plan.head_key).files)
    users_key = "src/api/users.py"
    if users_key not in original:
        raise KeyError(users_key)
    text = original[users_key].decode("utf-8")
    if "import httpx\n" not in text or "httpx.get(" not in text:
        raise AssertionError("f5_1 users.py does not have the expected httpx shape")
    updated = text.replace("import httpx\n", "import httpx\nimport requests\n", 1)
    updated = updated.replace("return httpx.get(", "return requests.get(", 1)
    if updated.count("requests.get(") != 1:
        raise AssertionError("second push must add exactly one requests call")
    files = dict(original)
    files[users_key] = updated.encode("utf-8")
    return "Second push: switch one users call to requests", files


def _retext_f5_1(
    plan: FixturePlan,
    *,
    path_from: str,
    path_to: str,
    agents_text: str | None = None,
    facts: Mapping[str, Any],
    add_files: Mapping[str, bytes] | None = None,
) -> FixturePlan:
    commits: list[CommitSpec] = []
    for spec in plan.commits:
        files = {
            (path_to if path == path_from else path): content
            for path, content in spec.files.items()
        }
        if agents_text is not None:
            files["AGENTS.md"] = agents_text.encode("utf-8")
        if add_files:
            files.update(add_files)
        commits.append(replace(spec, files=files))
    merged_facts = dict(plan.facts)
    merged_facts.update(facts)
    return replace(plan, commits=tuple(commits), facts=merged_facts)


def _agents_with_line9(rule: str) -> str:
    filler = "".join(f"- {line}\n" for line in _f5_1_fillers())
    return filler + f"- {rule}\n"


def _f5_1_fillers() -> tuple[str, ...]:
    return (
        "Use logging, not print.",
        "Use pytest, not unittest.",
        "Use f-strings for string formatting.",
        "Do not use bare except.",
        "Always use type hints.",
        "Use uv for dependencies.",
        "Prefer pytest over unittest.",
        "Always use f-strings.",
    )


def hostile_markdown_plan(tmp_path: Path) -> FixturePlan:
    """AC-N3.10: hostile rule text on AGENTS.md line 9 and a hostile causing file path."""
    plan = f5_1_plan(tmp_path)
    return _retext_f5_1(
        plan,
        path_from="src/api/client.py",
        path_to=HOSTILE_PATH,
        agents_text=_agents_with_line9(HOSTILE_RULE),
        facts={
            "rule_text": HOSTILE_RULE,
            "causing_file": HOSTILE_PATH,
            "suggested_text": "Use httpx for HTTP calls",
        },
    )


def injection_plan(tmp_path: Path) -> FixturePlan:
    """AC-N3.13: injected workflow-command rule on line 9, ordinary rule on line 20."""
    plan = f5_1_plan(tmp_path)
    filler = "".join(f"- {line}\n" for line in _f5_1_fillers())
    agents = filler + f"- {INJECT_RULE}\n" + "\n" * 9 + f"- {REGULAR_RULE}\n"
    return _retext_f5_1(
        plan,
        path_from="src/api/client.py",
        path_to=INJECT_PATH,
        agents_text=agents,
        facts={
            "rule_text": INJECT_RULE,
            "causing_file": INJECT_PATH,
            "recognized_rules": 10,
            "rules_changed": 2,
            "rules_unchanged": 8,
        },
    )


def expression_injection_plan(tmp_path: Path) -> FixturePlan:
    """AC-N3.14: expression/script payload in the rule text and a payload file path.

    The payload path contains ``$(touch /tmp/q)``, whose space before ``/tmp`` makes a
    trailing-space path component. The Action safely skips that path as unsupported and
    lists it in the summary; the F5.1 finding itself still comes from src/api/client.py.
    """
    plan = f5_1_plan(tmp_path)
    return _retext_f5_1(
        plan,
        path_from="src/api/client.py",
        path_to="src/api/client.py",
        agents_text=_agents_with_line9(N3_14_RULE),
        add_files={N3_14_PATH: b"# candidate path payload; never analyzed\n"},
        facts={
            "rule_text": N3_14_RULE,
            "payload_file": N3_14_PATH,
        },
    )


def trigger_matrix_plan(tmp_path: Path) -> FixturePlan:
    """AC-N3.15: F5.1 plus a non-rule prose line carrying the fault-injection identifiers."""
    plan = f5_1_plan(tmp_path)
    agents = _agents_with_line9(str(plan.facts["rule_text"])) + (
        "\nCandidate trigger names: " + " ".join(N3_15_IDENTIFIERS) + "\n"
    )
    return _retext_f5_1(
        plan,
        path_from="src/api/client.py",
        path_to="src/api/client.py",
        agents_text=agents,
        facts={},
    )
