"""T-029 slice 2: the Action entry (AC-F9.1, AC-F9.4, AC-F9.5, AC-F9.8, AC-N3.5).

These drive ``action.main`` the way the runner does: an emulated environment whose
"runner paths" (``GITHUB_OUTPUT``, ``GITHUB_STEP_SUMMARY``, ``RUNNER_TEMP``) are real
files under ``tmp_path``, a real git repository and event payload, and the testkit's
fake GitHub where an HTTP write must be observable. The production sinks are the real
``ActionSinks``, so the assertions read what a runner would see. The harness itself lives
in ``action_support`` so the read-only tests share it.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import cast

import pytest
from action_support import (
    WRONG_HEAD,
    make_repo,
    rev,
    runner_env,
    summary,
)
from action_support import (
    artifacts as read_artifacts,
)
from action_support import (
    outputs as read_outputs,
)

from conventiondrift import action
from conventiondrift.components import Components, GitReaderProtocol
from conventiondrift.sinks import OUTPUT_NAMES
from conventiondrift_testkit.fake_gh import FakeGitHub

# --- the happy path (AC-F9.8, AC-F9.5) ------------------------------------------------------


def test_the_action_writes_the_four_outputs_and_both_artifacts(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    env = runner_env(tmp_path, repo)
    assert action.main(env=env) == 0
    outputs = read_outputs(env)
    # AC-F9.8: the four documented names, in the documented order.
    assert list(outputs) == list(OUTPUT_NAMES)
    assert outputs["stale-count"] == "1"
    assert outputs["new-stale-count"] == "1"
    # The paths name files that exist (AC-F9.8), and the default keeps SARIF on (AC-F9.5).
    assert Path(outputs["report-path"]).is_file()
    assert Path(outputs["sarif-path"]).is_file()
    artifacts = read_artifacts(env)
    assert set(artifacts) == {"report.json", "results.sarif"}
    assert json.loads(artifacts["report.json"])["schema"] == "conventiondrift-report/1"
    assert summary(env) != ""


def test_sarif_false_writes_no_sarif_and_uploads_nothing(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    fake = FakeGitHub()
    env = runner_env(tmp_path, repo, inputs={"sarif": "false"})
    components = fake.components(env=env, stdout=io.BytesIO())
    assert action.main(env=env, components=components) == 0
    assert "results.sarif" not in read_artifacts(env)
    assert read_outputs(env)["sarif-path"] == ""
    assert fake.sarif_payloads() == []


def test_comment_false_posts_nothing_and_keeps_annotations_and_summary(tmp_path: Path) -> None:
    """AC-F9.4: opting out of the comment silences only the comment."""
    repo = make_repo(tmp_path)
    fake = FakeGitHub()
    stdout = io.BytesIO()
    # SARIF is off too, so the only thing that could write is the comment (AC-F9.4).
    env = runner_env(tmp_path, repo, inputs={"comment": "false", "sarif": "false"})
    components = fake.components(env=env, stdout=stdout)
    assert action.main(env=env, components=components) == 0
    assert fake.comment_requests() == []
    assert fake.writes() == []
    # Annotations and the summary still happen.
    assert "::warning" in stdout.getvalue().decode("utf-8")
    assert summary(env) != ""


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
    repo = make_repo(tmp_path)
    env = runner_env(tmp_path, repo, inputs={"fail-on": "bogus"})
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
    repo = make_repo(tmp_path)
    inputs = {} if value is None else {"fail-on": value}
    # The same fixture fails under an explicit gate, so exit 0 proves the default applied.
    assert (
        action.main(env=runner_env(tmp_path / "gated", repo, inputs={"fail-on": "new-stale"})) == 1
    )
    assert action.main(env=runner_env(tmp_path / "default", repo, inputs=inputs)) == 0


# --- the event, not GITHUB_SHA (AC-N3.5) ----------------------------------------------------


def test_the_event_overrides_a_conflicting_github_sha(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    env = runner_env(
        tmp_path, repo
    )  # no GITHUB_BASE_SHA / GITHUB_HEAD_SHA, GITHUB_SHA is WRONG_HEAD
    assert env["GITHUB_SHA"] == WRONG_HEAD
    assert action.main(env=env) == 0
    report = json.loads(read_artifacts(env)["report.json"])
    head = rev(repo, "HEAD")
    assert report["head"] == head
    assert report["base"] == rev(repo, "HEAD~1")
    assert WRONG_HEAD not in json.dumps(report)


# --- the seam is forwarded ------------------------------------------------------------------


def test_the_components_seam_reaches_the_run(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    seen: list[str] = []

    def git_reader(root: Path) -> GitReaderProtocol:
        seen.append(str(root))
        from conventiondrift.gitread import GitReader

        return GitReader(root)

    env = runner_env(tmp_path, repo)
    assert action.main(env=env, components=Components(git_reader=git_reader)) == 0
    assert seen == [str(repo)]
