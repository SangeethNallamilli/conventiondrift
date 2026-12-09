"""AC-F4.9, AC-F4.14 and AC-E.7 through the real Action entrypoint (CON-31 slice 2a).

Every case drives ``action.main`` against a real-git fixture (explicit committer dates) and
reads the runner's own surfaces: the JSON report artifact, the step summary, the workflow
commands on stdout and the fake GitHub API writes. AC-F4.11's shallow cases are held for
the product-fix PR, so this file does not claim them.
"""

from __future__ import annotations

import dataclasses
import io
import json
import re
from pathlib import Path
from typing import Any

from conventiondrift import action
from conventiondrift.errors import ComponentError
from conventiondrift_testkit.fake_gh import FakeGitHub
from fixtures import builders as fx
from unit import action_support

_WORKFLOW_COMMAND = re.compile(r"^::(?P<command>[a-z-]+) (?P<props>[^:]*)::(?P<message>.*)$")
_ISO_8601 = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}")


def _run(
    workdir: Path,
    repo: Path,
    *,
    inputs: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    hook: Any = None,
) -> tuple[int, str, dict[str, Any], FakeGitHub, str, dict[str, bytes]]:
    """Run one Action invocation and return (exit, summary, report, fake, stdout, artifacts)."""
    head_sha = None
    if payload is not None:
        head_sha = payload.get("pull_request", {}).get("head", {}).get("sha")
    fake = FakeGitHub(head_sha=head_sha) if head_sha else FakeGitHub()
    fake.allow_all_writes()  # a regression that writes is then visible, not an exception
    stdout = io.BytesIO()
    env = action_support.runner_env(
        workdir,
        repo,
        inputs={"sarif": "false"} if inputs is None else inputs,
        payload=payload,
    )
    components = fake.components(env=env, stdout=stdout)
    if hook is not None:
        components = hook(components)
    code = action.main(env=env, components=components)
    artifacts = action_support.artifacts(env)
    report = json.loads(artifacts["report.json"]) if "report.json" in artifacts else {}
    return (
        code,
        action_support.summary(env),
        report,
        fake,
        stdout.getvalue().decode("utf-8"),
        artifacts,
    )


def _warnings(stdout: str) -> list[str]:
    messages: list[str] = []
    for line in stdout.splitlines():
        match = _WORKFLOW_COMMAND.match(line)
        if match is not None and match.group("command") == "warning":
            messages.append(match.group("message"))
    return messages


def _rules(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {rule["id"]: rule for rule in report["rules"]}


# --- AC-F4.9 ---------------------------------------------------------------------------------


def test_ac_f4_9_only_stale_warns(tmp_path: Path) -> None:
    """SPEC AC-F4.9: comment and annotations name only C; the summary lists A and B."""
    fixture = fx.f4_9_three_transitions(tmp_path)
    facts = fixture.facts
    code, summary, report, fake, stdout, _artifacts = _run(
        tmp_path / "run",
        fixture.repo.path,
        payload=fixture.pr.event_payload(repo_full_name="octo/demo") if fixture.pr else None,
    )

    assert code == 0, summary
    assert report["internal_errors"] == []

    rules = _rules(report)
    for key, rule_id in (
        ("A", "AGENTS.md:1"),
        ("B", "AGENTS.md:2"),
        ("C", "AGENTS.md:3"),
    ):
        rule = rules[rule_id]
        assert rule["head"]["verdict"] == facts["head_verdicts"][key], key
        assert rule["base"]["verdict"] == facts["base_verdicts"][key], key
        following, relevant = facts["head_counts"][key]
        assert rule["head"]["overall"]["following"] == following, key
        assert rule["head"]["overall"]["relevant"] == relevant, key
        recent_following, recent_relevant = facts["head_recent"][key]
        assert rule["head"]["recent"]["following"] == recent_following, key
        assert rule["head"]["recent"]["relevant"] == recent_relevant, key

    assert facts["head_verdicts"]["A"] == "Migrating"
    assert facts["head_verdicts"]["B"] == "Contested"
    assert facts["head_verdicts"]["C"] == "Stale"

    bodies = fake.comment_bodies()
    assert len(bodies) == 1, bodies
    comment = bodies[0]
    assert facts["rules"]["C"]["text"] in comment
    assert facts["rules"]["A"]["text"] not in comment
    assert facts["rules"]["B"]["text"] not in comment

    assert _warnings(stdout) == [facts["rules"]["C"]["text"]]

    summary_lines = summary.splitlines()
    for key in ("A", "B"):
        text = facts["rules"][key]["text"]
        bullet = next(line for line in summary_lines if text in line)
        assert facts["head_verdicts"][key] in bullet, bullet


# --- AC-F4.14 --------------------------------------------------------------------------------


def test_ac_f4_14_summary_anchor_iso8601(tmp_path: Path) -> None:
    """SPEC AC-F4.14: the summary states the ISO 8601 anchor with offset and the days."""
    fixture = fx.f4_1_dated_history(tmp_path)
    code, summary, _report, _fake, _stdout, _artifacts = _run(
        tmp_path / "run",
        fixture.repo.path,
        payload=fixture.pr.event_payload(repo_full_name="octo/demo") if fixture.pr else None,
    )

    assert code == 0, summary
    anchor = fixture.facts["window_end"]
    assert f"{fixture.facts['window_days']} days ending at {anchor}" in summary
    found = _ISO_8601.search(summary)
    assert found is not None
    assert found.group(0) == anchor


# --- AC-E.7 ----------------------------------------------------------------------------------


class _RaisingHistory:
    """A C8 stand-in whose one call raises, to prove an internal error still fails (SC-2.50)."""

    def recent(self, *_args: object, **_kwargs: object) -> object:
        raise ComponentError("history", "injected failure")


def test_ac_e_7_shallow_clone_all_modes(tmp_path: Path) -> None:
    """SPEC AC-E.7: never fails because of verdicts; an internal error still fails."""
    for fail_on in ("none", "new-stale", "any-stale"):
        fixture = fx.f4_11_shallow_clone(tmp_path / fail_on, "pr_head_in_clone")
        assert fixture.checkout is not None and fixture.event_path is not None
        code, summary, report, fake, stdout, _artifacts = _run(
            tmp_path / fail_on / "run",
            fixture.checkout.path,
            inputs={"fail-on": fail_on, "sarif": "false"},
            payload=json.loads(fixture.event_path.read_text(encoding="utf-8")),
        )
        assert code == 0, (fail_on, summary)
        assert fake.writes() == [], fail_on
        assert _warnings(stdout) == [], fail_on
        assert _rules(report)["AGENTS.md:1"]["head"]["verdict"] == "Stale"

    for fail_on in ("new-stale", "any-stale"):
        fixture = fx.f4_11_shallow_clone(tmp_path / f"error-{fail_on}", "pr_head_in_clone")
        assert fixture.checkout is not None and fixture.event_path is not None

        def hook(components: Any) -> Any:
            return dataclasses.replace(components, history=_RaisingHistory())

        code, summary, _report, fake, _stdout, _artifacts = _run(
            tmp_path / f"error-{fail_on}" / "run",
            fixture.checkout.path,
            inputs={"fail-on": fail_on, "sarif": "false"},
            payload=json.loads(fixture.event_path.read_text(encoding="utf-8")),
            hook=hook,
        )
        assert code == 3, (fail_on, summary)
        assert fake.writes() == [], fail_on
