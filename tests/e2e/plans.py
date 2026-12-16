"""Fixture plans for the Set T sandbox drivers (CON-56 slice 2).

The plans are extracted from the canonical offline builders in ``tests/fixtures/builders.py``
so the live fixtures use the same trees, commit dates and expected facts as the local specs.
Each plan is a small commit graph that the sandbox driver replays through the GitHub Git Data
API.
"""

from __future__ import annotations

import importlib
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any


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
