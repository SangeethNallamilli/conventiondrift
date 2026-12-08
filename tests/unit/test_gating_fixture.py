"""The gating fixture behind `action-e2e`, and the property that keeps the repo clean.

`action-e2e` proves that a real finding fails the calling job, which needs a finding in
the analysed checkout on every run. The fixture lives in `tests/e2e/gating/`, and the
repository's own policy excludes its instruction file, so a normal whole-repository run
never reports it. A run that *names* the file (`INPUT_PATHS`) is not subject to `exclude`,
which is what makes the fixture visible exactly where the e2e needs it.

These tests build a throwaway repository from the *shipped* fixture files and config, so
they follow the real content rather than a copy of it.
"""

from __future__ import annotations

import io
from pathlib import Path

from action_support import REPO, git, runner_env, summary

from conventiondrift import action
from conventiondrift.policy.yamlsafe import load_yaml
from conventiondrift_testkit.fake_gh import FakeGitHub

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = "tests/e2e/gating"
FIXTURE_INSTRUCTION = f"{FIXTURE_DIR}/AGENTS.md"
FIXTURE_RULE = "Use requests for HTTP calls."
CONFIG = REPO_ROOT / ".conventiondrift.yml"


def _payload(base: str, head: str) -> dict[str, object]:
    return {
        "number": 7,
        "pull_request": {
            "number": 7,
            "draft": False,
            "user": {"login": "alice"},
            "base": {"sha": base, "repo": {"full_name": REPO}},
            "head": {"sha": head, "repo": {"full_name": REPO}},
        },
        "sender": {"login": "alice"},
    }


def _fixture_repo(tmp_path: Path) -> tuple[Path, str, str]:
    """The shipped config and fixture, committed on a base and a head commit."""
    repo = tmp_path / "repo"
    (repo / FIXTURE_DIR).mkdir(parents=True)
    (tmp_path / "gitconfig").write_text("", encoding="utf-8")
    (repo / ".conventiondrift.yml").write_bytes(CONFIG.read_bytes())
    for name in ("AGENTS.md", "sites.py"):
        (repo / FIXTURE_DIR / name).write_bytes((REPO_ROOT / FIXTURE_DIR / name).read_bytes())
    (repo / "README.md").write_text("readme\n", encoding="utf-8")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    base = git(repo, "rev-parse", "HEAD")
    (repo / "README.md").write_text("readme change\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "head", date="2026-01-02T12:00:00+00:00")
    head = git(repo, "rev-parse", "HEAD")
    return repo, base, head


def _run(tmp_path: Path, repo: Path, base: str, head: str, *, paths: str | None) -> tuple[int, str]:
    """One Action run; returns the exit status and the step summary."""
    inputs = {"fail-on": "any-stale", "comment": "false", "sarif": "false"}
    if paths is not None:
        inputs["paths"] = paths
    env = runner_env(tmp_path / "run", repo, inputs=inputs, payload=_payload(base, head))
    fake = FakeGitHub(head_sha=head)
    stdout = io.BytesIO()
    code = action.main(env=env, components=fake.components(env=env, stdout=stdout))
    return code, summary(env)


def test_the_repository_policy_excludes_the_fixture_instruction_file() -> None:
    """A normal whole-repository run must never see the fixture (the repo stays clean)."""
    document = load_yaml(CONFIG.read_bytes())
    assert isinstance(document, dict), document
    excludes = document.get("exclude") or []
    assert FIXTURE_INSTRUCTION in excludes, excludes


def test_the_fixture_is_clean_without_naming_it(tmp_path: Path) -> None:
    repo, base, head = _fixture_repo(tmp_path)
    code, text = _run(tmp_path, repo, base, head, paths=None)
    assert code == 0, text
    assert FIXTURE_RULE not in text


def test_naming_the_fixture_gates_the_run(tmp_path: Path) -> None:
    """`INPUT_PATHS` is not subject to `exclude`, so the fixture is analysed and fails."""
    repo, base, head = _fixture_repo(tmp_path)
    code, text = _run(tmp_path, repo, base, head, paths=FIXTURE_INSTRUCTION)
    assert code == 1, text
    assert FIXTURE_RULE in text
    assert f"`{FIXTURE_INSTRUCTION}`" in text


def test_the_fixture_repo_uses_the_shipped_files_verbatim(tmp_path: Path) -> None:
    """The test repository is built from the committed files, not from a drifting copy."""
    repo, _base, _head = _fixture_repo(tmp_path)
    for name in (".conventiondrift.yml", FIXTURE_INSTRUCTION, f"{FIXTURE_DIR}/sites.py"):
        assert (repo / name).read_bytes() == (REPO_ROOT / name).read_bytes(), name
