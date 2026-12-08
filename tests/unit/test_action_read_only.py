"""T-029 slice 3: a read-only run writes nothing to GitHub (AC-N3.6, AC-E.6, AC-E.24).

A fork pull request, or any Dependabot run, must not comment and must not upload SARIF,
while the verdict, the artifacts, the outputs, the summary and the annotations are
unchanged. Each test drives ``action.main`` with the real ``ActionSinks`` against tmp
files and the testkit ``FakeGitHub``, so "no API call" is a recorded-request assertion.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from action_support import (
    PR_NUMBER,
    REPO,
    artifacts,
    event,
    make_repo,
    outputs,
    rev,
    runner_env,
    summary,
)

from conventiondrift import action
from conventiondrift.event import ActionEvent
from conventiondrift.render.strings import read_only_line
from conventiondrift_testkit.fake_gh import FakeGitHub

FORK_REPO = {"full_name": "someone/fork"}
DEPENDABOT = "dependabot[bot]"
WRITABLE_TOKEN = "fake-token-for-tests-0000"  # noqa: S105 -- an obvious fake


def _comment_posts(fake: FakeGitHub) -> list[str]:
    """The methods of the writes that are comment posts (the SARIF upload is a write too)."""
    return [r.method for r in fake.writes() if r.path.endswith("/comments")]


def _writable(env: dict[str, str]) -> dict[str, str]:
    env["GITHUB_TOKEN"] = WRITABLE_TOKEN
    return env


def test_a_fork_pr_never_calls_the_api_and_says_so_in_the_summary(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    fake = FakeGitHub()
    stdout = io.BytesIO()
    env = runner_env(
        tmp_path, repo, payload=event(repo, head_repo=FORK_REPO), inputs={"fail-on": "none"}
    )
    components = fake.components(env=env, stdout=stdout)
    assert action.main(env=env, components=components) == 0
    # No lookup, no comment, no SARIF upload: not one request.
    assert fake.requests == []
    assert fake.comment_requests() == []
    assert "::warning" in stdout.getvalue().decode("utf-8")
    assert read_only_line("fork") in summary(env)


def test_a_fork_pr_keeps_its_verdict(tmp_path: Path) -> None:
    """Read-only changes the comment path, never the verdict."""
    repo = make_repo(tmp_path)
    fake = FakeGitHub()
    env = runner_env(
        tmp_path,
        repo,
        payload=event(repo, head_repo=FORK_REPO),
        inputs={"fail-on": "new-stale"},
    )
    components = fake.components(env=env, stdout=io.BytesIO())
    assert action.main(env=env, components=components) == 1
    assert fake.requests == []
    assert summary(env) != ""


def test_dependabot_on_a_same_repo_pr_is_read_only_but_still_reports(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    fake = FakeGitHub()
    env = _writable(runner_env(tmp_path, repo, payload=event(repo, actor=DEPENDABOT)))
    components = fake.components(env=env, stdout=io.BytesIO())
    assert action.main(env=env, components=components) == 0
    assert fake.comment_requests() == []
    assert fake.requests == []
    assert read_only_line("dependabot") in summary(env)
    # AC-E.24: the SARIF artifact and its output value still report.
    files = artifacts(env)
    assert "results.sarif" in files
    sarif_path = Path(outputs(env)["sarif-path"])
    assert sarif_path.is_file()
    assert sarif_path == Path(env["RUNNER_TEMP"]) / "conventiondrift" / "results.sarif"


def test_dependabot_wins_over_fork_in_the_summary(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    fake = FakeGitHub()
    env = runner_env(tmp_path, repo, payload=event(repo, head_repo=FORK_REPO, actor=DEPENDABOT))
    components = fake.components(env=env, stdout=io.BytesIO())
    assert action.main(env=env, components=components) == 0
    text = summary(env)
    assert read_only_line("dependabot") in text
    assert read_only_line("fork") not in text


def test_a_draft_pr_on_a_same_repo_still_comments(tmp_path: Path) -> None:
    """AC-E.23: a draft is not read-only."""
    repo = make_repo(tmp_path)
    fake = FakeGitHub(head_sha=rev(repo, "HEAD"))  # the comment's head-SHA guard (I-3)
    fake.expect_write("POST", "/comments")
    # SARIF is on by default, so its upload is declared too; an undeclared write
    # would be an internal error, which now fails the run (CON-78).
    fake.expect_write("POST", "/code-scanning/sarifs")
    env = _writable(runner_env(tmp_path, repo, payload=event(repo, draft=True)))
    components = fake.components(env=env, stdout=io.BytesIO())
    assert action.main(env=env, components=components) == 0
    assert _comment_posts(fake) == ["POST"]
    assert read_only_line("fork") not in summary(env)
    assert read_only_line("dependabot") not in summary(env)


def test_renovate_on_a_same_repo_pr_still_comments(tmp_path: Path) -> None:
    """AC-E.24: only Dependabot is treated as read-only, not every bot."""
    repo = make_repo(tmp_path)
    fake = FakeGitHub(head_sha=rev(repo, "HEAD"))
    fake.expect_write("POST", "/comments")
    fake.expect_write("POST", "/code-scanning/sarifs")  # SARIF is on by default (CON-78)
    env = _writable(runner_env(tmp_path, repo, payload=event(repo, actor="renovate[bot]")))
    components = fake.components(env=env, stdout=io.BytesIO())
    assert action.main(env=env, components=components) == 0
    assert _comment_posts(fake) == ["POST"]


def test_an_ordinary_pr_still_comments(tmp_path: Path) -> None:
    """Revoke check: the read-only branch did not leak into the normal path."""
    repo = make_repo(tmp_path)
    fake = FakeGitHub(head_sha=rev(repo, "HEAD"))
    fake.expect_write("POST", "/comments")
    fake.expect_write("POST", "/code-scanning/sarifs")  # SARIF is on by default (CON-78)
    env = _writable(runner_env(tmp_path, repo))
    components = fake.components(env=env, stdout=io.BytesIO())
    assert action.main(env=env, components=components) == 0
    assert _comment_posts(fake) == ["POST"]
    assert REPO in fake.writes()[0].url


# --- an unreadable pull_request payload fails closed (AC-N3.6) ------------------------------


def _unreadable_env(
    tmp_path: Path, repo: Path, *, inputs: dict[str, str] | None = None
) -> dict[str, str]:
    """A writable-token compare run whose event payload cannot be read at all."""
    env = runner_env(tmp_path / "run", repo, inputs=inputs)
    env["GITHUB_EVENT_PATH"] = str(tmp_path / "run" / "absent.json")  # never written
    env["GITHUB_BASE_SHA"] = rev(repo, "HEAD~1")
    env["GITHUB_HEAD_SHA"] = rev(repo, "HEAD")
    env["PR_NUMBER"] = str(PR_NUMBER)
    return _writable(env)


def test_an_unreadable_event_writes_nothing_to_github(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    fake = FakeGitHub(head_sha=rev(repo, "HEAD"))
    env = _unreadable_env(tmp_path, repo)
    assert action.main(env=env, components=fake.components(env=env, stdout=io.BytesIO())) == 0
    assert fake.requests == []
    # The report, the SARIF file, the outputs and the summary still happen.
    assert "results.sarif" in artifacts(env)
    assert Path(outputs(env)["report-path"]).is_file()
    assert read_only_line("unreadable") in summary(env)


def test_an_unreadable_event_keeps_its_verdict(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    fake = FakeGitHub(head_sha=rev(repo, "HEAD"))
    env = _unreadable_env(tmp_path, repo, inputs={"fail-on": "new-stale"})
    assert action.main(env=env, components=fake.components(env=env, stdout=io.BytesIO())) == 1
    assert fake.requests == []
    assert read_only_line("unreadable") in summary(env)


def test_dependabot_wins_over_an_unreadable_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Precedence, asserted on the decision itself: a real payload cannot carry both.

    With an unreadable payload the actor is unknown, so Dependabot + unreadable never
    arrives from ``read_event``; the writer's order is still pinned here.
    """
    seen: dict[str, str] = {}

    def fake_run(_argv: list[str], env: dict[str, str], **_kwargs: object) -> int:
        seen.update(env)
        return 0

    monkeypatch.setattr(
        action,
        "read_event",
        lambda _env: ActionEvent(actor=DEPENDABOT, payload_unreadable=True, read_only=True),
    )
    monkeypatch.setattr("conventiondrift.core.run", fake_run)
    assert action.main(env={}) == 0
    assert seen["CONVENTIONDRIFT_READ_ONLY"] == "dependabot"
    # "Unreadable fork" is the same unreachable combination: the fork flag also comes from
    # the payload, so there is no state in which both are known.
