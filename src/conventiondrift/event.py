"""T-029 slice 1: the GitHub Action event as one inert, typed value (I-3, AC-E.23, AC-E.24).

The Action entry must know which event it runs for — the base and head SHAs, the PR
number, whether the head is a fork, whether the PR is a draft, and who acted — without
trusting ``GITHUB_SHA`` (it names the merge ref, never the head being analysed; AC-N3.5)
and without letting any of the payload reach a note, summary, annotation or log line.

:func:`read_event` reads ``GITHUB_EVENT_PATH`` once and never raises: a missing path, an
unreadable file, invalid JSON, a document that is not an object, or a field of the wrong
type all degrade to the zero-valued event, so the runner can treat "no event" and "bad
event" the same way and still fail closed on the inputs it does have.

The payload is untrusted input. Only the fields below are read, each through a type
check, and only SHAs, a number and a login ever leave this module; nothing logs the
path or the document.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, cast

__all__ = ["DEPENDABOT_ACTOR", "MAX_EVENT_BYTES", "ZERO_SHA", "ActionEvent", "read_event"]

MAX_EVENT_BYTES: Final = 1_048_576
"""The largest event document read (I-9 A-8 size rule): anything bigger is ignored."""

ZERO_SHA: Final = "0" * 40
"""A push's ``before`` on a branch's first push; not a revision to diff against."""

DEPENDABOT_ACTOR: Final = "dependabot[bot]"
"""AC-E.24: a Dependabot run is read-only whatever the token grants."""


@dataclass(frozen=True, slots=True)
class ActionEvent:
    """What the event says, and nothing that the environment merely claims.

    Every field has a zero value, so ``ActionEvent()`` is the safe answer for a missing
    or unusable payload. ``read_only`` is decided here, once, from ``is_fork`` and
    ``actor`` (AC-E.24), so a caller cannot forget the Dependabot case.
    """

    name: str = ""
    base_sha: str | None = None
    head_sha: str | None = None
    pr_number: int = 0
    is_fork: bool = False
    is_draft: bool = False
    actor: str = ""
    read_only: bool = False
    payload_unreadable: bool = False
    """A ``pull_request`` whose payload could not be used: the provenance is unknown.

    A missing, unreadable, oversized, invalid or wrong-typed payload says nothing about
    the head repository, so such a run must not write to GitHub (AC-N3.6): the safe side
    is the read-only side. A ``push`` or manual run with no payload is ordinary.
    """

    def env_overrides(self) -> dict[str, str]:
        """The pipeline's env keys this event can fill, and only when it knows them.

        ``pipeline.runner`` already reads ``GITHUB_BASE_SHA``, ``GITHUB_HEAD_SHA`` and
        ``PR_NUMBER``; this returns exactly those three, omitting an unknown SHA and a
        zero PR number, and never an empty string.
        """
        overrides: dict[str, str] = {}
        if self.base_sha:
            overrides["GITHUB_BASE_SHA"] = self.base_sha
        if self.head_sha:
            overrides["GITHUB_HEAD_SHA"] = self.head_sha
        if self.pr_number:
            overrides["PR_NUMBER"] = str(self.pr_number)
        return overrides


def read_event(env: Mapping[str, str]) -> ActionEvent:
    """The event described by ``env``; the zero event when the payload cannot be used.

    Reads ``GITHUB_EVENT_NAME`` and opens ``GITHUB_EVENT_PATH`` read-only, at most
    :data:`MAX_EVENT_BYTES`. Never raises and never prints.
    """
    name = env.get("GITHUB_EVENT_NAME", "")
    payload = _payload(env.get("GITHUB_EVENT_PATH", ""))
    if payload is None:
        # A pull request whose payload cannot be read has unknown provenance: fail closed
        # by treating it as read-only. Other events have nothing to prove and stay ordinary.
        unreadable = name == "pull_request"
        return ActionEvent(name=name, payload_unreadable=unreadable, read_only=unreadable)
    if name == "pull_request":
        return _pull_request(name, payload)
    if name == "push":
        return _push(name, payload)
    return ActionEvent(name=name, actor=_sender(payload))


def _pull_request(name: str, payload: Mapping[str, object]) -> ActionEvent:
    raw_pull = payload.get("pull_request")
    if not isinstance(raw_pull, dict):
        # A decoded ``pull_request`` document with no PR object is just as unusable as one
        # that would not decode: unknown provenance, so read-only (never a guessed fork).
        return ActionEvent(
            name=name,
            actor=_sender(payload),
            payload_unreadable=True,
            read_only=True,
        )
    pull = _object(raw_pull)
    base = _object(pull.get("base"))
    head = _object(pull.get("head"))
    # A deleted fork sends ``head.repo: null``, and an absent ``full_name`` on either side
    # cannot prove "same repository"; both count as a fork, the read-only side.
    head_name = _full_name(_object(head.get("repo")))
    base_name = _full_name(_object(base.get("repo")))
    is_fork = head_name is None or base_name is None or head_name != base_name
    actor = _text(_object(pull.get("user")).get("login")) or _sender(payload)
    return ActionEvent(
        name=name,
        base_sha=_text(base.get("sha")),
        head_sha=_text(head.get("sha")),
        pr_number=_number(pull.get("number")),
        is_fork=is_fork,
        is_draft=pull.get("draft") is True,
        actor=actor,
        read_only=is_fork or actor == DEPENDABOT_ACTOR,
    )


def _push(name: str, payload: Mapping[str, object]) -> ActionEvent:
    before = _text(payload.get("before"))
    return ActionEvent(
        name=name,
        base_sha=None if before is None or before == ZERO_SHA else before,
        head_sha=_text(payload.get("after")),
        actor=_sender(payload),
    )


def _payload(path: str) -> Mapping[str, object] | None:
    """The decoded event document, or ``None`` for every unusable case."""
    if not path:
        return None
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_EVENT_BYTES + 1)
    except OSError:  # missing, a directory, unreadable, a broken link
        return None
    if len(raw) > MAX_EVENT_BYTES:
        return None
    try:
        document = json.loads(raw)
    except (ValueError, RecursionError):  # invalid UTF-8, invalid JSON, too deep
        return None
    if not isinstance(document, dict):
        return None
    return cast("Mapping[str, object]", document)


def _sender(payload: Mapping[str, object]) -> str:
    return _text(_object(payload.get("sender")).get("login")) or ""


def _object(value: object) -> Mapping[str, object]:
    return cast("Mapping[str, object]", value) if isinstance(value, dict) else {}


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _number(value: object) -> int:
    # bool is an int subclass, but ``true`` is not a PR number.
    return value if type(value) is int else 0


def _full_name(repo: Mapping[str, object]) -> str | None:
    return _text(repo.get("full_name")) or None
