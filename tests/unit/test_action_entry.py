"""T-029 slice 2: the Action entry (AC-F9.1, AC-F9.4, AC-F9.5, AC-F9.8, AC-N3.5).

These drive ``action.main`` the way the runner does: an emulated environment whose
"runner paths" (``GITHUB_OUTPUT``, ``GITHUB_STEP_SUMMARY``, ``RUNNER_TEMP``) are real
files under ``tmp_path``, a real git repository and event payload, and the testkit's
fake GitHub where an HTTP write must be observable. The production sinks are the real
``ActionSinks``, so the assertions read what a runner would see.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import pytest

from conventiondrift import action
from conventiondrift.components import Components, GitReaderProtocol
from conventiondrift.sinks import OUTPUT_NAMES
from conventiondrift_testkit.fake_gh import FakeGitHub
from conventiondrift_testkit.github_env import parse_outputs

REPO = "octo/demo"
PR_NUMBER = 7
WRONG_HEAD = "d" * 40  # GITHUB_SHA: the merge ref, never the analysed head

# The pipeline_runner recipe for a stale rule: the instruction asks for requests and the
# head uses urllib with six sites, so the logging-free HTTP rule is contradicted and the
# run produces findings (and therefore annotations).
INSTRUCTION = "- Use requests for HTTP calls.\n"


def _py(option: str) -> str:
    if option == "requests":
        return "import requests\n" + 'requests.get("http://x")\n' * 6
    return "import urllib.request\n" + 'urllib.request.urlopen("http://x")\n' * 6


def _git(repo: Path, *args: str, date: str = "2026-01-01T12:00:00+00:00") -> str:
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


def _repo(tmp_path: Path) -> Path:
    """Base follows the rule, head contradicts it: a compare run with findings.

    The repo is built here rather than through ``tests/fixtures/gitrepo.py``: that module
    is importable as ``fixtures.gitrepo`` only because pytest puts ``tests`` on
    ``sys.path``, and CI's strict mypy then sees the same file as both ``fixtures.gitrepo``
    and ``tests.fixtures.gitrepo`` and refuses to check. A unit test may not break the
    ``types`` job, so it keeps its own three-commit-free two-commit setup.
    """
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    (repo.parent / "gitconfig").write_text("", encoding="utf-8")
    for name, content in (("AGENTS.md", INSTRUCTION), ("src/app.py", _py("requests"))):
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    (repo / "src/app.py").write_text(_py("urllib"), encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "head", date="2026-01-02T12:00:00+00:00")
    return repo


def _rev(repo: Path, ref: str) -> str:
    return _git(repo, "rev-parse", ref)


def _event(repo: Path, *, head_repo: object = None) -> dict[str, object]:
    same_repo: object = head_repo if head_repo is not None else {"full_name": REPO}
    return {
        "number": PR_NUMBER,
        "pull_request": {
            "number": PR_NUMBER,
            "draft": False,
            "user": {"login": "alice"},
            "base": {"sha": _rev(repo, "HEAD~1"), "repo": {"full_name": REPO}},
            "head": {"sha": _rev(repo, "HEAD"), "repo": same_repo},
        },
        "sender": {"login": "alice"},
    }


def _env(
    tmp_path: Path,
    repo: Path,
    *,
    inputs: Mapping[str, str] | None = None,
    event: Mapping[str, object] | None = None,
    event_name: str = "pull_request",
) -> dict[str, str]:
    """The runner environment with real paths, as the Action receives it."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    event_file = tmp_path / "event.json"
    event_file.write_text(json.dumps(_event(repo) if event is None else event), encoding="utf-8")
    (tmp_path / "output").write_text("", encoding="utf-8")
    (tmp_path / "summary").write_text("", encoding="utf-8")
    (tmp_path / "temp").mkdir(exist_ok=True)
    env = {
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
        env[f"INPUT_{name.upper().replace('-', '_')}"] = value
    return env


def _outputs(env: Mapping[str, str]) -> dict[str, str]:
    return parse_outputs(Path(env["GITHUB_OUTPUT"]).read_text(encoding="utf-8"))


def _artifacts(env: Mapping[str, str]) -> dict[str, bytes]:
    folder = Path(env["RUNNER_TEMP"]) / "conventiondrift"
    if not folder.is_dir():
        return {}
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir()) if p.is_file()}


def _summary(env: Mapping[str, str]) -> str:
    return Path(env["GITHUB_STEP_SUMMARY"]).read_text(encoding="utf-8")


# --- the happy path (AC-F9.8, AC-F9.5) ------------------------------------------------------


def test_the_action_writes_the_four_outputs_and_both_artifacts(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    env = _env(tmp_path, repo)
    assert action.main(env=env) == 0
    outputs = _outputs(env)
    # AC-F9.8: the four documented names, in the documented order.
    assert list(outputs) == list(OUTPUT_NAMES)
    assert outputs["stale-count"] == "1"
    assert outputs["new-stale-count"] == "1"
    # The paths name files that exist (AC-F9.8), and the default keeps SARIF on (AC-F9.5).
    assert Path(outputs["report-path"]).is_file()
    assert Path(outputs["sarif-path"]).is_file()
    artifacts = _artifacts(env)
    assert set(artifacts) == {"report.json", "results.sarif"}
    assert json.loads(artifacts["report.json"])["schema"] == "conventiondrift-report/1"
    assert _summary(env) != ""


def test_sarif_false_writes_no_sarif_and_uploads_nothing(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    fake = FakeGitHub()
    env = _env(tmp_path, repo, inputs={"sarif": "false"})
    components = fake.components(env=env, stdout=io.BytesIO())
    assert action.main(env=env, components=components) == 0
    assert "results.sarif" not in _artifacts(env)
    assert _outputs(env)["sarif-path"] == ""
    assert fake.sarif_payloads() == []


def test_comment_false_posts_nothing_and_keeps_annotations_and_summary(tmp_path: Path) -> None:
    """AC-F9.4: opting out of the comment silences only the comment."""
    repo = _repo(tmp_path)
    fake = FakeGitHub()
    stdout = io.BytesIO()
    # SARIF is off too, so the only thing that could write is the comment (AC-F9.4).
    env = _env(tmp_path, repo, inputs={"comment": "false", "sarif": "false"})
    components = fake.components(env=env, stdout=stdout)
    assert action.main(env=env, components=components) == 0
    assert fake.comment_requests() == []
    assert fake.writes() == []
    # Annotations and the summary still happen.
    assert "::warning" in stdout.getvalue().decode("utf-8")
    assert _summary(env) != ""


# --- the fail-on input (AC-F9.1) ------------------------------------------------------------


class _Untouchable:
    """A git reader that fails loudly if the pipeline gets as far as reading it."""

    def __getattr__(self, name: str) -> object:
        raise AssertionError(f"the pipeline must not run: it asked the git reader for {name!r}")


def _untouchable(_root: Path) -> GitReaderProtocol:
    return cast(GitReaderProtocol, _Untouchable())


def test_an_invalid_fail_on_is_a_usage_error_before_any_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path)
    env = _env(tmp_path, repo, inputs={"fail-on": "bogus"})
    components = Components(git_reader=_untouchable)
    assert action.main(env=env, components=components) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "conventiondrift: error: fail-on must be none, new-stale or any-stale\n"
    # AC-F9.1: no output value was written for the refused run.
    assert Path(env["GITHUB_OUTPUT"]).read_text(encoding="utf-8") == ""


@pytest.mark.parametrize("value", [None, ""])
def test_absent_or_empty_fail_on_behaves_as_none(tmp_path: Path, value: str | None) -> None:
    """AC-F9.1: unset means "unset"; the policy default (none) applies, so exit 0."""
    repo = _repo(tmp_path)
    inputs = {} if value is None else {"fail-on": value}
    # The same fixture fails under an explicit gate, so exit 0 proves the default applied.
    assert action.main(env=_env(tmp_path / "gated", repo, inputs={"fail-on": "new-stale"})) == 1
    assert action.main(env=_env(tmp_path / "default", repo, inputs=inputs)) == 0


# --- the event, not GITHUB_SHA (AC-N3.5) ----------------------------------------------------


def test_the_event_overrides_a_conflicting_github_sha(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    env = _env(tmp_path, repo)  # no GITHUB_BASE_SHA / GITHUB_HEAD_SHA, GITHUB_SHA is WRONG_HEAD
    assert env["GITHUB_SHA"] == WRONG_HEAD
    assert action.main(env=env) == 0
    report = json.loads(_artifacts(env)["report.json"])
    head = _rev(repo, "HEAD")
    assert report["head"] == head
    assert report["base"] == _rev(repo, "HEAD~1")
    assert WRONG_HEAD not in json.dumps(report)


# --- the seam is forwarded ------------------------------------------------------------------


def test_the_components_seam_reaches_the_run(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    seen: list[str] = []

    def git_reader(root: Path) -> GitReaderProtocol:
        seen.append(str(root))
        from conventiondrift.gitread import GitReader

        return GitReader(root)

    env = _env(tmp_path, repo)
    assert action.main(env=env, components=Components(git_reader=git_reader)) == 0
    assert seen == [str(repo)]
