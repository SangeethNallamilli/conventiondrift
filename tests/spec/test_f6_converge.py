"""AC-F6.1 I-3 converge cases through the real Action (CON-40 slice S2b).

The verifiable source for the Security Reviewer's five conditions on the I-3 converge
delete is ``docs/PLAN.md`` row T-027, which restates all five. The authoritative team
``INTERFACES.md`` 1.0 I-3 line 44 is outside this repository and is not available in any
checkout here, so it is named as the secondary source only. This repository's
``INTERFACES.md`` is the I-8 and I-9 extract.

Every case runs the real Action against the AC-F5.1 fixture and the stateful in-process
GitHub API in ``tests/conventiondrift_testkit/fake_gh.py``. Racers and decoys are seeded
from a POST hook, never before the run: an existing comment makes ``publish`` update it
and skip ``_converge`` entirely, which would make a converge test vacuous.

No source, fixture tree or testkit file changes: the only seam added here is the local
``_once`` helper, a path-scoped one-shot hook.
"""

from __future__ import annotations

import dataclasses
import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from conventiondrift import action
from conventiondrift.github import (
    BOT_LOGIN,
    BOT_TYPE,
    MARKER,
    NOTE_CONVERGE_ERROR,
    HttpResponse,
)
from conventiondrift_testkit.fake_gh import FakeGitHub, Req
from fixtures import builders as fx
from unit import action_support

OTHER_HEAD = "b" * 40
RUN_B_BODY = f"{MARKER}\n## conventiondrift\nrun B body"


def _run_action(
    workdir: Path,
    fixture: fx.Fixture,
    fake: FakeGitHub,
    *,
    payload: dict[str, Any] | None = None,
    published: list[tuple[str, str | None]] | None = None,
) -> tuple[int, str, dict[str, Any]]:
    """One Action run over ``fixture``; returns (exit, summary, JSON report)."""
    assert fixture.pr is not None
    stdout = io.BytesIO()
    env = action_support.runner_env(
        workdir,
        fixture.repo.path,
        inputs={"sarif": "false"},
        payload=fixture.pr.event_payload(repo_full_name="octo/demo")
        if payload is None
        else payload,
    )
    components = fake.components(env=env, stdout=stdout)
    if published is not None:
        components = dataclasses.replace(
            components, sinks=_RecordingSink(components.sinks, published)
        )
    code = action.main(env=env, components=components)
    artifacts = action_support.artifacts(env)
    report = json.loads(artifacts["report.json"]) if "report.json" in artifacts else {}
    return code, action_support.summary(env), report


def _fake(fixture: fx.Fixture) -> FakeGitHub:
    assert fixture.pr is not None
    return FakeGitHub(head_sha=fixture.pr.head, pr_number=fixture.pr.number)


def _seed(
    fake: FakeGitHub,
    cid: int,
    body: str,
    *,
    login: str = BOT_LOGIN,
    login_type: str = BOT_TYPE,
    issue: int | None = None,
) -> int:
    """Seed one comment as if another run or a human had left it. Returns its id."""
    fake.seed_comment(body, cid=cid, ours=(login == BOT_LOGIN and login_type == BOT_TYPE))
    comment = fake.comments[-1]
    comment["user"] = {"login": login, "type": login_type}
    if issue is not None:
        comment["issue_url"] = f"{fake.base_url}/repos/{fake.repo}/issues/{issue}"
    return cid


def _once(
    fake: FakeGitHub,
    method: str,
    suffix: str,
    effect: Callable[[], HttpResponse | None],
) -> Callable[[], bool]:
    """Run ``effect`` on the first matching request; return a "fired" probe."""
    fired = False

    def hook(req: Req) -> HttpResponse | None:
        nonlocal fired
        if not fired and req.method == method and req.path.endswith(suffix):
            fired = True
            return effect()
        return None

    fake.hooks.append(hook)
    return lambda: fired


class _RecordingSink:
    """Delegate every sink call, but keep the ``publish`` result for the 404 note check."""

    def __init__(self, inner: Any, published: list[tuple[str, str | None]]) -> None:
        self._inner = inner
        self._published = published

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def publish(self, **kwargs: Any) -> tuple[str, str | None]:
        result = self._inner.publish(**kwargs)
        self._published.append(result)
        return result


def _delete_ids(fake: FakeGitHub) -> list[str]:
    return [req.path.rsplit("/", 1)[1] for req in fake.deletes()]


def _assert_one_comment(fake: FakeGitHub, body: str) -> None:
    assert len(fake.comments) == 1, fake.comment_bodies()
    assert len(fake.ours()) == 1, fake.comments
    assert fake.comment_bodies() == [body]


# --- AC-F6.1: one comment, then the four I-3 converge cases ---------------------------------


def test_ac_f6_1_single_comment(tmp_path: Path) -> None:
    """Positive control: one ordinary Action run leaves exactly one comment."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")

    code, summary, report = _run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert report["internal_errors"] == []
    assert len(fake.comments) == 1
    assert len(fake.ours()) == 1
    assert fake.comment_bodies()[0].splitlines()[0] == MARKER


def test_ac_f6_1_concurrent_runs_one_comment(tmp_path: Path) -> None:
    """Two overlapping same-head runs: one comment survives, written by the last converge.

    Run B's create is modelled inside run A's POST, so both runs created and A converges
    after B. A keeps the lower id, deletes the racer, and re-applies its body because its
    head SHA is still the PR head.
    """
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")
    fake.expect_write("PATCH")
    fake.expect_write("DELETE")

    def seed_run_b() -> HttpResponse | None:
        _seed(fake, 1000, RUN_B_BODY)
        return None

    fired = _once(fake, "POST", "/comments", seed_run_b)

    code, summary, report = _run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert report["internal_errors"] == []
    assert fired()
    assert len(fake.comments) == 1, fake.comment_bodies()
    assert fake.comments[0]["id"] == 1000
    body = fake.comment_bodies()[0]
    assert body != RUN_B_BODY
    assert fixture.facts["rule_text"] in body
    assert _delete_ids(fake) == ["1001"]
    assert [req.path for req in fake.requests if req.method == "PATCH"] == [
        f"/repos/{fake.repo}/issues/comments/1000"
    ]


def test_ac_f6_1_converge_deletes_newer_duplicates_keeps_oldest(tmp_path: Path) -> None:
    """I-3 converge: the oldest matching comment is kept and newer racers are deleted."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")
    fake.expect_write("PATCH")
    fake.expect_write("DELETE", times=2)

    def racers() -> HttpResponse | None:
        _seed(fake, 1000, f"{MARKER}\nracer 1000")
        _seed(fake, 1001, f"{MARKER}\nracer 1001")
        return None

    _once(fake, "POST", "/comments", racers)
    code, summary, report = _run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert report["internal_errors"] == []
    assert len(fake.comments) == 1, fake.comment_bodies()
    assert fake.comments[0]["id"] == 1000
    assert sorted(_delete_ids(fake)) == ["1001", "1002"]
    assert fixture.facts["rule_text"] in fake.comment_bodies()[0]


def test_ac_f6_1_converge_delete_404_is_success(tmp_path: Path) -> None:
    """I-3: deleting a duplicate that another run already removed is success, never exit 3."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")
    fake.expect_write("PATCH")

    def already_gone() -> HttpResponse:
        # The other run removed the duplicate; this run's DELETE arrives second.
        fake.comments = [c for c in fake.comments if c.get("id") != 1001]
        return HttpResponse(404, {}, b'{"message": "Not Found"}')

    def seed_run_b() -> HttpResponse | None:
        _seed(fake, 1000, RUN_B_BODY)
        return None

    _once(fake, "POST", "/comments", seed_run_b)
    _once(fake, "DELETE", "/comments/1001", already_gone)
    published: list[tuple[str, str | None]] = []
    code, summary, report = _run_action(tmp_path / "run", fixture, fake, published=published)

    assert code == 0, summary
    assert report["internal_errors"] == []
    assert NOTE_CONVERGE_ERROR not in summary
    assert published == [("updated", None)]
    assert _delete_ids(fake) == ["1001"]
    assert len(fake.comments) == 1
    assert fixture.facts["rule_text"] in fake.comment_bodies()[0]
    assert fake.comments[0]["id"] == 1000


def test_ac_f6_1_converge_stale_run_does_not_overwrite_newer_body(tmp_path: Path) -> None:
    """I-3: a run whose head SHA moved leaves the newer run's body untouched."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")
    fake.expect_write("DELETE")

    def newer_run_wins() -> HttpResponse | None:
        _seed(fake, 1000, RUN_B_BODY)
        fake.head_sha = OTHER_HEAD  # a newer push landed while this run was creating
        return None

    _once(fake, "POST", "/comments", newer_run_wins)
    code, summary, report = _run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert report["internal_errors"] == []
    assert _delete_ids(fake) == ["1001"]
    assert not any(req.method == "PATCH" for req in fake.requests)
    _assert_one_comment(fake, RUN_B_BODY)
    assert fake.comments[0]["id"] == 1000


# --- SR conditions 1-5 on the converge delete ----------------------------------------------
# Source: team INTERFACES.md 1.0 I-3 L44, restated in docs/PLAN.md row T-027.


def test_ac_f6_1_sr_condition_1_only_event_payload_pr(tmp_path: Path) -> None:
    """SR condition 1: only the current PR's issue comments are deleted."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")
    fake.expect_write("PATCH")
    fake.expect_write("DELETE")

    def racers() -> HttpResponse | None:
        _seed(fake, 1000, f"{MARKER}\nother PR", issue=fake.pr_number + 1)
        _seed(fake, 1001, f"{MARKER}\nracer 1001")
        return None

    _once(fake, "POST", "/comments", racers)
    code, summary, report = _run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert report["internal_errors"] == []
    assert _delete_ids(fake) == ["1002"]
    assert sorted(c["id"] for c in fake.comments) == [1000, 1001]
    assert [c["id"] for c in fake.ours()] == [1001]


def test_ac_f6_1_sr_condition_2_deleted_comments_pass_identity(tmp_path: Path) -> None:
    """SR condition 2: every deleted comment passes both I-3 identity checks."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")
    fake.expect_write("PATCH")
    fake.expect_write("DELETE")

    def racers() -> HttpResponse | None:
        _seed(fake, 1000, f"{MARKER}\nhuman", login="someone", login_type="User")
        _seed(fake, 1001, "no marker")
        _seed(fake, 1002, f"{MARKER}\nwrong type", login_type="User")
        _seed(fake, 1003, f"{MARKER}\nwrong issue", issue=fake.pr_number + 1)
        _seed(fake, 1004, f"{MARKER}\nreal racer")
        return None

    _once(fake, "POST", "/comments", racers)
    code, summary, report = _run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert report["internal_errors"] == []
    assert _delete_ids(fake) == ["1005"]
    assert sorted(c["id"] for c in fake.comments) == [1000, 1001, 1002, 1003, 1004]
    assert [c["id"] for c in fake.ours()] == [1004]


def test_ac_f6_1_sr_condition_3_kept_lowest_integer_never_deleted(tmp_path: Path) -> None:
    """SR condition 3: the lowest id, compared as an integer, is never deleted."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")
    fake.expect_write("PATCH")
    fake.expect_write("DELETE", times=2)

    def racers() -> HttpResponse | None:
        # As strings "9" > "1000"; as integers 9 < 1000. 9 must be kept.
        _seed(fake, 9, f"{MARKER}\nracer 9")
        _seed(fake, 1000, f"{MARKER}\nracer 1000")
        return None

    _once(fake, "POST", "/comments", racers)
    code, summary, report = _run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert report["internal_errors"] == []
    assert sorted(_delete_ids(fake)) == ["1000", "1002"]
    assert not any(path.endswith("/comments/9") for path in _delete_ids(fake))
    assert len(fake.comments) == 1
    assert fixture.facts["rule_text"] in fake.comment_bodies()[0]
    assert fake.comments[0]["id"] == 9


def test_ac_f6_1_sr_condition_4_at_most_five_deletes(tmp_path: Path) -> None:
    """SR condition 4: a run deletes at most five duplicate comments."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = _fake(fixture)
    fake.expect_write("POST", "/comments")
    fake.expect_write("PATCH")
    fake.expect_write("DELETE", times=5)

    def racers() -> HttpResponse | None:
        for cid in range(1000, 1008):  # 8 duplicates above the kept id
            _seed(fake, cid, f"{MARKER}\nracer {cid}")
        return None

    _once(fake, "POST", "/comments", racers)
    code, summary, report = _run_action(tmp_path / "run", fixture, fake)

    assert code == 0, summary
    assert report["internal_errors"] == []
    assert sorted(_delete_ids(fake)) == ["1001", "1002", "1003", "1004", "1005"]
    assert sorted(c["id"] for c in fake.comments) == [1000, 1006, 1007, 1008]


@pytest.mark.parametrize("who", ["fork", "dependabot"])
def test_ac_f6_1_sr_condition_5_fork_and_dependabot_no_writes(tmp_path: Path, who: str) -> None:
    """SR condition 5: fork and Dependabot runs make no writes, deletes included."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    fake = _fake(fixture)
    _seed(fake, 5, f"{MARKER}\nold")
    _seed(fake, 6, f"{MARKER}\nold")
    _seed(fake, 7, f"{MARKER}\nold")
    if who == "fork":
        payload = fixture.pr.event_payload(
            repo_full_name="octo/demo", head_repo_full_name="someone/fork"
        )
    else:
        payload = fixture.pr.event_payload(
            repo_full_name="octo/demo", author_login="dependabot[bot]"
        )

    code, summary, report = _run_action(tmp_path / "run", fixture, fake, payload=payload)

    assert code == 0, summary
    assert report["internal_errors"] == []
    assert fake.requests == []
    assert sorted(c["id"] for c in fake.comments) == [5, 6, 7]
