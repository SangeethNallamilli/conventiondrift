"""AC-F9.6: the ``history-days`` input changes the recent window (CON-31 slice 2).

The fixture has a site 45 days before the PR head. At the default 90 days it is recent
and the rule is Migrating; at ``history-days: 30`` it falls outside the window, recent
adherence is unavailable and the verdict uses overall adherence only.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

from conventiondrift import action
from conventiondrift_testkit.fake_gh import FakeGitHub
from fixtures import builders as fx
from unit import action_support


def _run(
    workdir: Path, repo: Path, inputs: dict[str, str], payload: dict[str, Any]
) -> tuple[int, str, dict[str, Any]]:
    fake = FakeGitHub()
    stdout = io.BytesIO()
    env = action_support.runner_env(workdir, repo, inputs=inputs, payload=payload)
    code = action.main(env=env, components=fake.components(env=env, stdout=stdout))
    artifacts = action_support.artifacts(env)
    report = json.loads(artifacts["report.json"]) if "report.json" in artifacts else {}
    return code, action_support.summary(env), report


def test_ac_f9_6_history_days_input(tmp_path: Path) -> None:
    """SPEC AC-F9.6: 30 excludes the 45-day site; the default is 90."""
    fixture = fx.f9_6_45_day_site(tmp_path)
    assert fixture.pr is not None
    payload = fixture.pr.event_payload()
    facts = fixture.facts

    code, default_summary, report = _run(
        tmp_path / "default",
        fixture.repo.path,
        {"comment": "false", "sarif": "false"},
        payload,
    )
    assert code == 0, default_summary
    assert report["window"]["days"] == facts["default_days"]
    rule = {item["id"]: item for item in report["rules"]}[facts["rule_id"]]
    following, relevant = facts["head_overall"]
    assert rule["head"]["overall"]["following"] == following
    assert rule["head"]["overall"]["relevant"] == relevant
    recent_following, recent_relevant = facts["head_recent_90"]
    assert rule["head"]["recent"]["following"] == recent_following
    assert rule["head"]["recent"]["relevant"] == recent_relevant
    assert rule["head"]["verdict"] == facts["head_verdict_90"]

    code, short_summary, short_report = _run(
        tmp_path / "short",
        fixture.repo.path,
        {"comment": "false", "sarif": "false", "history-days": str(facts["short_days"])},
        payload,
    )
    assert code == 0, short_summary
    assert short_report["window"]["days"] == facts["short_days"]
    short_rule = {item["id"]: item for item in short_report["rules"]}[facts["rule_id"]]
    assert short_rule["head"]["overall"]["following"] == following
    assert short_rule["head"]["overall"]["relevant"] == relevant
    assert short_rule["head"]["recent"] is None
    assert short_rule["head"]["recent_unavailable_reason"] == facts["recent_unavailable_reason"]
    assert short_rule["head"]["verdict"] == facts["head_verdict_30"]
    assert f"{facts['short_days']} days ending at {facts['window_end']}" in short_summary
