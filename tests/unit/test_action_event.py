"""T-029 slice 1: ``event.read_event`` maps the Action payload to ``ActionEvent``.

Each case asserts the exact field value, so a wrong-but-plausible mapping (the merge-ref
SHA, a string number, a non-fork that is really a fork) fails rather than passes. The
hostile cases follow the same rule: every unusable payload gives the zero event and
raises nothing (the payload is untrusted input; nothing is logged from it).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conventiondrift.event import (
    DEPENDABOT_ACTOR,
    MAX_EVENT_BYTES,
    ZERO_SHA,
    ActionEvent,
    read_event,
)

BASE_SHA = "a" * 40
HEAD_SHA = "b" * 40
FORK_SHA = "c" * 40


def _write(tmp_path: Path, payload: object) -> Path:
    path = tmp_path / "event.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _pr_payload(
    *,
    head_repo: object = None,
    base_repo: str = "octo/repo",
    number: object = 7,
    draft: object = False,
    actor: str = "alice",
) -> dict[str, object]:
    """A ``pull_request`` payload; ``head_repo=None`` means "same repository"."""
    if head_repo is None:
        head_repo = {"full_name": base_repo}
    return {
        "action": "opened",
        "number": number,
        "pull_request": {
            "number": number,
            "draft": draft,
            "user": {"login": actor},
            "base": {"sha": BASE_SHA, "repo": {"full_name": base_repo}},
            "head": {"sha": HEAD_SHA, "repo": head_repo},
            "merge_commit_sha": "e" * 40,
        },
        "sender": {"login": actor},
    }


def _env(path: Path, name: str, **extra: str) -> dict[str, str]:
    env = {"GITHUB_EVENT_PATH": str(path), "GITHUB_EVENT_NAME": name}
    env.update(extra)
    return env


def test_a_same_repository_pull_request_maps_every_field(tmp_path: Path) -> None:
    this_env = _env(_write(tmp_path, _pr_payload()), "pull_request")
    event = read_event(this_env)
    assert event == ActionEvent(
        name="pull_request",
        base_sha=BASE_SHA,
        head_sha=HEAD_SHA,
        pr_number=7,
        is_fork=False,
        is_draft=False,
        actor="alice",
        read_only=False,
    )


def test_a_fork_pull_request_is_read_only(tmp_path: Path) -> None:
    payload = _pr_payload(head_repo={"full_name": "someone/fork"})
    event = read_event(_env(_write(tmp_path, payload), "pull_request"))
    assert event.is_fork is True
    assert event.read_only is True
    assert event.head_sha == HEAD_SHA


def test_a_deleted_fork_head_repo_is_a_fork(tmp_path: Path) -> None:
    payload = _pr_payload(head_repo=None)
    payload["pull_request"]["head"]["repo"] = None  # type: ignore[index]
    event = read_event(_env(_write(tmp_path, payload), "pull_request"))
    assert event.is_fork is True
    assert event.read_only is True


def test_a_draft_pull_request_is_a_draft(tmp_path: Path) -> None:
    event = read_event(_env(_write(tmp_path, _pr_payload(draft=True)), "pull_request"))
    assert event.is_draft is True
    assert event.read_only is False


def test_dependabot_on_a_same_repository_pr_is_read_only(tmp_path: Path) -> None:
    payload = _pr_payload(actor=DEPENDABOT_ACTOR)
    event = read_event(_env(_write(tmp_path, payload), "pull_request"))
    assert event.is_fork is False
    assert event.actor == "dependabot[bot]"
    assert event.read_only is True


def test_a_push_uses_before_and_after(tmp_path: Path) -> None:
    payload = {"before": BASE_SHA, "after": HEAD_SHA, "sender": {"login": "bob"}}
    event = read_event(_env(_write(tmp_path, payload), "push"))
    assert event == ActionEvent(
        name="push",
        base_sha=BASE_SHA,
        head_sha=HEAD_SHA,
        pr_number=0,
        is_fork=False,
        is_draft=False,
        actor="bob",
        read_only=False,
    )


def test_a_push_on_a_new_branch_has_no_base(tmp_path: Path) -> None:
    payload = {"before": ZERO_SHA, "after": HEAD_SHA, "sender": {"login": "bob"}}
    event = read_event(_env(_write(tmp_path, payload), "push"))
    assert event.base_sha is None
    assert event.head_sha == HEAD_SHA


@pytest.mark.parametrize("name", ["workflow_dispatch", "schedule"])
def test_a_manual_or_scheduled_run_has_no_revisions(tmp_path: Path, name: str) -> None:
    payload = {"sender": {"login": "carol"}, "ref": "refs/heads/main"}
    event = read_event(_env(_write(tmp_path, payload), name))
    assert event.name == name
    assert event.base_sha is None
    assert event.head_sha is None
    assert event.pr_number == 0
    assert event.actor == "carol"


def test_the_head_is_the_events_head_not_github_sha(tmp_path: Path) -> None:
    """AC-N3.5: ``GITHUB_SHA`` names the merge ref, so it is never the analysed head."""
    this_env = _env(
        _write(tmp_path, _pr_payload()),
        "pull_request",
        GITHUB_SHA="d" * 40,
        GITHUB_HEAD_SHA="d" * 40,
        GITHUB_BASE_SHA="d" * 40,
        PR_NUMBER="99",
    )
    event = read_event(this_env)
    assert event.head_sha == HEAD_SHA
    assert event.base_sha == BASE_SHA
    assert event.pr_number == 7


# --- hostile input: always the zero event, never an exception ------------------------------


def _assert_zero(event: ActionEvent, name: str = "") -> None:
    """The zero event — and, for a pull request, the fail-closed read-only flags (AC-N3.6)."""
    expected = ActionEvent(name=name)
    if name == "pull_request":
        expected = ActionEvent(name=name, payload_unreadable=True, read_only=True)
    assert event == expected


def test_a_missing_file_is_the_zero_event(tmp_path: Path) -> None:
    _assert_zero(read_event(_env(tmp_path / "absent.json", "pull_request")), "pull_request")


def test_an_unset_event_path_is_the_zero_event() -> None:
    _assert_zero(read_event({"GITHUB_EVENT_NAME": "push"}), "push")
    _assert_zero(read_event({}))


def test_invalid_json_is_the_zero_event(tmp_path: Path) -> None:
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    _assert_zero(read_event(_env(path, "pull_request")), "pull_request")


def test_a_non_object_document_is_the_zero_event(tmp_path: Path) -> None:
    for payload in ([1, 2], "text", 7, None):
        _assert_zero(read_event(_env(_write(tmp_path, payload), "push")), "push")


def test_a_wrong_typed_pull_request_is_the_zero_event(tmp_path: Path) -> None:
    payload = {"pull_request": "not-an-object"}
    _assert_zero(read_event(_env(_write(tmp_path, payload), "pull_request")), "pull_request")


def test_a_string_pr_number_is_not_a_number(tmp_path: Path) -> None:
    payload = _pr_payload(number="7")
    event = read_event(_env(_write(tmp_path, payload), "pull_request"))
    assert event.pr_number == 0
    assert event.head_sha == HEAD_SHA  # the other fields are still mapped


def test_a_wrong_typed_sha_is_ignored(tmp_path: Path) -> None:
    payload = _pr_payload()
    payload["pull_request"]["base"]["sha"] = 123  # type: ignore[index]
    payload["pull_request"]["head"]["sha"] = None  # type: ignore[index]
    event = read_event(_env(_write(tmp_path, payload), "pull_request"))
    assert event.base_sha is None
    assert event.head_sha is None


def test_an_oversized_document_is_the_zero_event(tmp_path: Path) -> None:
    path = tmp_path / "huge.json"
    path.write_bytes(b'{"padding": "' + b"x" * MAX_EVENT_BYTES + b'"}')
    _assert_zero(read_event(_env(path, "push")), "push")


def test_a_directory_as_the_event_path_is_the_zero_event(tmp_path: Path) -> None:
    directory = tmp_path / "a-directory"
    directory.mkdir()
    _assert_zero(read_event(_env(directory, "pull_request")), "pull_request")


# --- env_overrides ---------------------------------------------------------------------------


def test_env_overrides_has_only_known_pipeline_keys(tmp_path: Path) -> None:
    event = read_event(_env(_write(tmp_path, _pr_payload()), "pull_request"))
    assert event.env_overrides() == {
        "GITHUB_BASE_SHA": BASE_SHA,
        "GITHUB_HEAD_SHA": HEAD_SHA,
        "PR_NUMBER": "7",
    }


def test_env_overrides_omits_a_zero_pr_number_and_empty_values(tmp_path: Path) -> None:
    payload = {"before": ZERO_SHA, "after": HEAD_SHA}
    event = read_event(_env(_write(tmp_path, payload), "push"))
    assert event.env_overrides() == {"GITHUB_HEAD_SHA": HEAD_SHA}


def test_env_overrides_on_the_zero_event_is_empty() -> None:
    assert ActionEvent().env_overrides() == {}
    assert all(value != "" for value in ActionEvent().env_overrides().values())


# --- unreadable provenance: a PR whose payload cannot be read fails closed -------------------

_UNUSABLE = ("missing", "invalid_json", "array", "oversized")


def _unusable_payload(tmp_path: Path, kind: str) -> Path:
    path = tmp_path / f"{kind}.json"
    if kind == "invalid_json":
        path.write_text("{not json", encoding="utf-8")
    elif kind == "array":
        path.write_text("[1, 2]", encoding="utf-8")
    elif kind == "oversized":
        path.write_bytes(b'{"padding": "' + b"x" * MAX_EVENT_BYTES + b'"}')
    return path  # "missing": never created


@pytest.mark.parametrize("kind", _UNUSABLE)
def test_an_unreadable_pull_request_payload_is_read_only(tmp_path: Path, kind: str) -> None:
    event = read_event(_env(_unusable_payload(tmp_path, kind), "pull_request"))
    assert event.payload_unreadable is True
    assert event.read_only is True


@pytest.mark.parametrize("kind", _UNUSABLE)
@pytest.mark.parametrize("name", ["push", "workflow_dispatch"])
def test_an_unreadable_payload_on_another_event_is_not_read_only(
    tmp_path: Path, kind: str, name: str
) -> None:
    event = read_event(_env(_unusable_payload(tmp_path, kind), name))
    assert event.payload_unreadable is False
    assert event.read_only is False


def test_a_decoded_but_wrong_typed_pull_request_is_also_unreadable(tmp_path: Path) -> None:
    """A document that decodes but has no PR object cannot prove its provenance either."""
    payload = {"pull_request": "not-an-object", "sender": {"login": "alice"}}
    event = read_event(_env(_write(tmp_path, payload), "pull_request"))
    assert event.payload_unreadable is True
    assert event.read_only is True
