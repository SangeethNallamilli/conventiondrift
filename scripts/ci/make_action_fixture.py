#!/usr/bin/env python3
"""Build the throwaway repository and pull_request payload for the ``action-e2e`` job.

The job runs our own Action through ``uses: ./`` on a real runner, so the analysis needs a
repository that a runner can point ``GITHUB_WORKSPACE`` at, and an event file whose
``pull_request`` object names the two revisions. Both are built here, in one place, with the
standard library only and no shell strings (so the same code runs on Linux and Windows):

- ``--repo`` becomes a fresh git repository with exactly two commits: a base commit and a head
  commit that changes one Python file, so the compare run has real content to analyse;
- ``--event`` becomes a ``pull_request`` payload carrying those two SHAs, a PR number, and a
  non-fork ``head``/``base`` repository name (a fork would make the run read-only, which the
  happy-path job does not want).

The two commits are deterministic: fixed identities and fixed dates, so running the script
twice produces the same SHAs and a rerun of the job cannot drift. Running it again over a
previous fixture is safe - the directory is rebuilt - but it refuses to replace a directory it
did not create.

Git is configured in the fixture only: ``core.autocrlf=false`` keeps the checked-in bytes the
same on Windows (no CRLF rewriting between the two commits), and nothing is written outside
``--repo``, ``--event`` and their parents.

Prints two lines on success, which is all the job parses:

    base-sha=<40 hex characters>
    head-sha=<40 hex characters>
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Final

MARKER: Final = ".conventiondrift-e2e"
"""Marks a directory this script owns, so a rerun may replace it and nothing else."""

BASE_DATE: Final = "2026-01-01T00:00:00+0000"
HEAD_DATE: Final = "2026-01-01T00:00:01+0000"
"""Fixed commit dates: identical content plus identical metadata gives identical SHAs."""

IDENTITY: Final = (
    ("GIT_AUTHOR_NAME", "conventiondrift e2e"),
    ("GIT_AUTHOR_EMAIL", "e2e@example.invalid"),
    ("GIT_COMMITTER_NAME", "conventiondrift e2e"),
    ("GIT_COMMITTER_EMAIL", "e2e@example.invalid"),
)

AGENTS_MD: Final = "# Instructions\n\n## HTTP\n\n- Use requests for HTTP calls, not urllib.\n"

BASE_MODULE: Final = '"""A tiny module the fixture commits over."""\n\nimport urllib.request\n'
HEAD_MODULE: Final = (
    '"""A tiny module the fixture commits over."""\n'
    "\n"
    "import urllib.request\n"
    "\n"
    "\n"
    "def fetch(url: str) -> bytes:\n"
    '    """Fetch a URL with urllib - deliberately against the AGENTS.md rule."""\n'
    "    with urllib.request.urlopen(url) as response:\n"
    "        return response.read()\n"
)

REPO_FULL_NAME: Final = "e2e/fixture"
ACTOR: Final = "e2e-user"


class FixtureError(RuntimeError):
    """The fixture could not be built; the caller prints the message and fails."""


def _git(repo: Path, *args: str, date: str | None = None) -> str:
    """Run one git command in *repo* and return its stripped stdout."""
    environment = {name: value for name, value in IDENTITY}
    if date is not None:
        environment["GIT_AUTHOR_DATE"] = date
        environment["GIT_COMMITTER_DATE"] = date
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=False,
        capture_output=True,
        text=True,
        env={**_base_environment(), **environment},
    )
    if proc.returncode != 0:
        raise FixtureError(f"git {' '.join(args)}: {proc.stderr.strip() or 'failed'}")
    return proc.stdout.strip()


def _base_environment() -> dict[str, str]:
    """The ambient environment minus the variables that would change the commit SHAs."""
    import os

    dropped = {
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_AUTHOR_DATE",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
        "GIT_COMMITTER_DATE",
    }
    return {name: value for name, value in os.environ.items() if name not in dropped}


def _prepare_repo(repo: Path) -> None:
    """Create an empty *repo* directory, or rebuild a previous fixture in place."""
    if repo.exists():
        if not repo.is_dir():
            raise FixtureError(f"refusing to replace {repo}: it is not a directory")
        if any(repo.iterdir()) and not (repo / MARKER).is_file():
            raise FixtureError(
                f"refusing to replace {repo}: it is not empty and was not built by this script"
            )
        shutil.rmtree(repo)
    repo.mkdir(parents=True)


def _commit(repo: Path, message: str, date: str) -> str:
    """Commit the current index and return the new commit's SHA."""
    _git(repo, "add", "--all")
    _git(repo, "commit", "--quiet", "-m", message, date=date)
    return _git(repo, "rev-parse", "HEAD")


def build_repo(repo: Path) -> tuple[str, str]:
    """Build the two-commit fixture repository; return ``(base_sha, head_sha)``."""
    _prepare_repo(repo)
    _git(repo, "init", "--quiet", "--initial-branch=main", ".")
    _git(repo, "config", "user.name", "conventiondrift e2e")
    _git(repo, "config", "user.email", "e2e@example.invalid")
    # Windows must check out the same bytes the fixture committed, and must never rewrite
    # line endings between the base and head commits.
    _git(repo, "config", "core.autocrlf", "false")
    _git(repo, "config", "core.safecrlf", "false")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / MARKER).write_text("fixture\n", encoding="utf-8")
    exclude = repo / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text(MARKER + "\n", encoding="utf-8")

    (repo / "AGENTS.md").write_text(AGENTS_MD, encoding="utf-8")
    module = repo / "src" / "http_client.py"
    module.parent.mkdir(parents=True, exist_ok=True)
    module.write_text(BASE_MODULE, encoding="utf-8")
    base_sha = _commit(repo, "fixture: base commit", BASE_DATE)

    module.write_text(HEAD_MODULE, encoding="utf-8")
    head_sha = _commit(repo, "fixture: head commit", HEAD_DATE)
    return base_sha, head_sha


def build_event(event: Path, base_sha: str, head_sha: str) -> None:
    """Write the ``pull_request`` payload naming the two fixture revisions."""
    event.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "action": "opened",
        "number": 1,
        "pull_request": {
            "number": 1,
            "draft": False,
            "user": {"login": ACTOR},
            "base": {"sha": base_sha, "repo": {"full_name": REPO_FULL_NAME}},
            "head": {"sha": head_sha, "repo": {"full_name": REPO_FULL_NAME}},
        },
        "sender": {"login": ACTOR},
    }
    # Same bytes on every run: two-space indent, a trailing newline, no platform newline.
    event.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    """Build the fixture; print the two SHAs; return the process status."""
    parser = argparse.ArgumentParser(
        description="Build the repository and pull_request payload for the action-e2e job.",
    )
    parser.add_argument("--repo", required=True, type=Path, help="directory to build the repo in")
    parser.add_argument("--event", required=True, type=Path, help="path of the event JSON to write")
    args = parser.parse_args(argv)
    try:
        base_sha, head_sha = build_repo(args.repo)
        build_event(args.event, base_sha, head_sha)
    except (FixtureError, OSError) as error:
        sys.stderr.write(f"make_action_fixture: error: {error}\n")
        return 2
    sys.stdout.write(f"base-sha={base_sha}\nhead-sha={head_sha}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
