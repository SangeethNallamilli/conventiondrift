"""Shared harness for the Action entry tests (T-029 slices 2-4).

An emulated runner environment with real paths under the test's ``tmp_path``, a real
two-commit repository whose head contradicts its instruction file, and the helpers that
read back what the runner would see. ``test_action_entry`` and ``test_action_read_only``
both drive ``action.main`` through this, so the environment shape is defined once.

The repository is built here rather than through ``tests/fixtures/gitrepo.py``: that
module is importable as ``fixtures.gitrepo`` only because pytest puts ``tests`` on
``sys.path``, and CI's strict mypy then sees one file under two module names and refuses
to check. A unit test may not break the ``types`` job.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Mapping
from pathlib import Path

from conventiondrift_testkit.github_env import parse_outputs

REPO = "octo/demo"
PR_NUMBER = 7
WRONG_HEAD = "d" * 40  # the merge-ref sha: never the analysed head

INSTRUCTION = "- Use requests for HTTP calls.\n"
"""Base follows it and the head uses urllib with six sites, so the rule is stale."""


def py_source(option: str) -> str:
    """Six real HTTP-client sites for *option* (a site is a call, clearing min-sites)."""
    if option == "requests":
        return "import requests\n" + 'requests.get("http://x")\n' * 6
    return "import urllib.request\n" + 'urllib.request.urlopen("http://x")\n' * 6


def git(repo: Path, *args: str, date: str = "2026-01-01T12:00:00+00:00") -> str:
    """Run one git command in *repo* with an isolated, deterministic identity."""
    env = {
        **os.environ,
        "GIT_AUTHOR_DATE": date,
        "GIT_COMMITTER_DATE": date,
        "GIT_CONFIG_GLOBAL": str(repo.parent / "gitconfig"),
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    proc = subprocess.run(  # noqa: S603 - argv list, no shell
        [  # noqa: S607 - git from PATH is the tool under test
            "git",
            "-c",
            "user.name=T",
            "-c",
            "user.email=t@example.com",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def make_repo(tmp_path: Path) -> Path:
    """A base commit that follows the rule and a head commit that contradicts it."""
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    (repo.parent / "gitconfig").write_text("", encoding="utf-8")
    for name, content in (("AGENTS.md", INSTRUCTION), ("src/app.py", py_source("requests"))):
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    (repo / "src/app.py").write_text(py_source("urllib"), encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "head", date="2026-01-02T12:00:00+00:00")
    return repo


def rev(repo: Path, ref: str) -> str:
    """The SHA of *ref* in *repo*."""
    return git(repo, "rev-parse", ref)


def event(
    repo: Path,
    *,
    head_repo: object = None,
    actor: str = "alice",
    draft: bool = False,
) -> dict[str, object]:
    """A ``pull_request`` payload; ``head_repo=None`` means "same repository"."""
    same_repo: object = head_repo if head_repo is not None else {"full_name": REPO}
    return {
        "number": PR_NUMBER,
        "pull_request": {
            "number": PR_NUMBER,
            "draft": draft,
            "user": {"login": actor},
            "base": {"sha": rev(repo, "HEAD~1"), "repo": {"full_name": REPO}},
            "head": {"sha": rev(repo, "HEAD"), "repo": same_repo},
        },
        "sender": {"login": actor},
    }


def runner_env(
    tmp_path: Path,
    repo: Path,
    *,
    inputs: Mapping[str, str] | None = None,
    payload: Mapping[str, object] | None = None,
    event_name: str = "pull_request",
) -> dict[str, str]:
    """The runner environment with real paths, as the Action receives it."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    event_file = tmp_path / "event.json"
    event_file.write_text(json.dumps(event(repo) if payload is None else payload), encoding="utf-8")
    (tmp_path / "output").write_text("", encoding="utf-8")
    (tmp_path / "summary").write_text("", encoding="utf-8")
    (tmp_path / "temp").mkdir(exist_ok=True)
    values = {
        "GITHUB_ACTIONS": "true",
        "GITHUB_EVENT_NAME": event_name,
        "GITHUB_EVENT_PATH": str(event_file),
        "GITHUB_WORKSPACE": str(repo),
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_REF": f"refs/pull/{PR_NUMBER}/merge",
        "GITHUB_SHA": WRONG_HEAD,
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
        "RUNNER_TEMP": str(tmp_path / "temp"),
        "CI": "true",
    }
    for name, value in (inputs or {}).items():
        values[f"INPUT_{name.upper().replace('-', '_')}"] = value
    return values


def outputs(env: Mapping[str, str]) -> dict[str, str]:
    """The ``GITHUB_OUTPUT`` entries, heredoc-parsed."""
    return parse_outputs(Path(env["GITHUB_OUTPUT"]).read_text(encoding="utf-8"))


def artifacts(env: Mapping[str, str]) -> dict[str, bytes]:
    """``$RUNNER_TEMP/conventiondrift/*`` by name."""
    folder = Path(env["RUNNER_TEMP"]) / "conventiondrift"
    if not folder.is_dir():
        return {}
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir()) if p.is_file()}


def summary(env: Mapping[str, str]) -> str:
    """The ``GITHUB_STEP_SUMMARY`` text."""
    return Path(env["GITHUB_STEP_SUMMARY"]).read_text(encoding="utf-8")


def make_repo_with(
    tmp_path: Path,
    *,
    instruction: str,
    code: str,
    base_code: str | None = None,
    extra_files: Mapping[str, str] | None = None,
) -> Path:
    """A repo whose instruction file and head code are given (for annotation fixtures)."""
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    (repo.parent / "gitconfig").write_text("", encoding="utf-8")
    (repo / "AGENTS.md").write_text(instruction, encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src/app.py").write_text(base_code if base_code is not None else code, encoding="utf-8")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    (repo / "src/app.py").write_text(code, encoding="utf-8")
    for name, content in (extra_files or {}).items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "head", date="2026-01-02T12:00:00+00:00")
    return repo
