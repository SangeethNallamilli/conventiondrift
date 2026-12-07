"""Tests for scripts/ci/make_action_fixture.py (the action-e2e fixture builder).

The e2e job drives our own Action through ``uses: ./``, so it needs a repository with two
revisions and a ``pull_request`` payload that names them. The builder is ordinary code and is
tested here rather than trusted: the job's failure mode otherwise is a YAML-shaped survey of a
runner log.

Everything is built in tmp directories with the real ``git``, as the script does it. The tests
do not assert fixed SHAs (they depend on the git build), only their shape and that a second run
over the same paths produces the same two - the determinism the job relies on for reruns.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ci" / "make_action_fixture.py"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], check=False, text=True, capture_output=True
    )


def _build(dir_: Path) -> tuple[subprocess.CompletedProcess[str], str, str, Path, Path]:
    repo = dir_ / "repo"
    event = dir_ / "event.json"
    result = _run("--repo", str(repo), "--event", str(event))
    base = head = ""
    for line in result.stdout.splitlines():
        key, _, value = line.partition("=")
        if key == "base-sha":
            base = value
        elif key == "head-sha":
            head = value
    return result, base, head, repo, event


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, text=True, capture_output=True
    ).stdout.strip()


def test_the_help_is_usable(tmp_path: Path) -> None:
    result = _run("--help")

    assert result.returncode == 0, result.stderr
    assert "--repo" in result.stdout
    assert "--event" in result.stdout


def test_it_builds_two_commits_and_prints_their_shas(tmp_path: Path) -> None:
    result, base, head, repo, _event = _build(tmp_path)

    assert result.returncode == 0, result.stderr
    assert SHA_RE.fullmatch(base), result.stdout
    assert SHA_RE.fullmatch(head), result.stdout
    assert base != head
    assert _git(repo, "rev-list", "--count", "HEAD") == "2"
    assert _git(repo, "rev-parse", "HEAD") == head
    assert _git(repo, "rev-parse", "HEAD^") == base
    assert _git(repo, "log", "--format=%s") == "fixture: head commit\nfixture: base commit"


def test_the_head_commit_changes_exactly_one_python_file(tmp_path: Path) -> None:
    result, base, head, repo, _event = _build(tmp_path)
    assert result.returncode == 0, result.stderr

    assert _git(repo, "diff", "--name-only", base, head) == "src/http_client.py"
    names = _git(repo, "ls-tree", "-r", "--name-only", head).splitlines()
    assert names == ["AGENTS.md", "src/http_client.py"]
    assert "Use requests for HTTP calls" in _git(repo, "show", f"{head}:AGENTS.md")


def test_the_event_payload_names_the_two_revisions(tmp_path: Path) -> None:
    result, base, head, _repo, event = _build(tmp_path)
    assert result.returncode == 0, result.stderr

    payload = json.loads(event.read_text(encoding="utf-8"))
    pull = payload["pull_request"]
    assert pull["base"]["sha"] == base
    assert pull["head"]["sha"] == head
    assert pull["number"] == 1
    assert pull["draft"] is False
    assert pull["user"]["login"] == "e2e-user"
    # Same repository on both sides: a fork would make the run read-only, which is not the
    # happy path this fixture is for.
    assert pull["head"]["repo"]["full_name"] == pull["base"]["repo"]["full_name"]
    assert payload["sender"]["login"] == "e2e-user"


def test_a_second_run_over_the_same_paths_is_safe_and_deterministic(tmp_path: Path) -> None:
    first, base, head, _repo, _event = _build(tmp_path)
    assert first.returncode == 0, first.stderr

    second, base_again, head_again, _repo, _event = _build(tmp_path)

    assert second.returncode == 0, second.stderr
    assert (base_again, head_again) == (base, head)


def test_it_refuses_to_replace_a_directory_it_did_not_create(tmp_path: Path) -> None:
    repo = tmp_path / "occupied"
    repo.mkdir()
    (repo / "keep.txt").write_text("not a fixture\n", encoding="utf-8")

    result = _run("--repo", str(repo), "--event", str(tmp_path / "event.json"))

    assert result.returncode == 2, result.stdout + result.stderr
    assert "refusing to replace" in result.stderr
    assert (repo / "keep.txt").is_file()
