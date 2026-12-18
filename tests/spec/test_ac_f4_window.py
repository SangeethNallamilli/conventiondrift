"""AC-F4.1, AC-F4.2 and AC-F4.15: real-git window dating (CON-31 slice 1).

Each fixture builds a real repository with explicit committer dates (``fixtures.gitrepo``),
so the window is exercised through git, not through mocked clocks. F4.1 asserts the CLI
JSON contract; F4.2 drives the Action twice and compares the window after GitHub recreates
the merge commit; F4.15 checks forged and out-of-order dates against an independent
first-parent oracle.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from conventiondrift import action
from conventiondrift_testkit.fake_gh import FakeGitHub
from conventiondrift_testkit.report_sites import decode_sites
from fixtures import builders as fx
from fixtures.gitrepo import GitRepo, line_dates_first_parent
from unit import action_support

TIMEOUT_S = 120
RULE_ID = "AGENTS.md:1"


def _clean_env(home: Path, *, tz: str = "UTC") -> dict[str, str]:
    """A subprocess environment with isolated git config and an explicit timezone."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("PYTHON", "GIT_", "GITHUB_", "CONVENTIONDRIFT", "COVERAGE"))
    }
    # Stripping PYTHON* keeps the child hermetic, but without a replacement PYTHONPATH
    # ``python -m conventiondrift`` resolves an installed copy, which may be stale. Pin
    # this checkout so a local mutation reaches the subprocess.
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    home.mkdir(parents=True, exist_ok=True)
    config = home / "isolated.gitconfig"
    config.write_text("", encoding="utf-8")
    env.update(
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(config),
            "PYTHONUTF8": "1",
            "TZ": tz,
        }
    )
    return env


def _run_cli(
    repo: GitRepo, base: str, head: str, *, days: int = 90, tz: str = "UTC"
) -> dict[str, Any]:
    """Run ``conventiondrift check --format json`` against a real repository."""
    completed = subprocess.run(  # noqa: S603 - argv list, no shell
        [
            sys.executable,
            "-m",
            "conventiondrift",
            "check",
            "--repo",
            str(repo.path),
            "--base",
            base,
            "--head",
            head,
            "--format",
            "json",
            "--history-days",
            str(days),
        ],
        cwd=repo.path,
        env=_clean_env(repo.home, tz=tz),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TIMEOUT_S,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stderr == ""
    return json.loads(completed.stdout)


def _run_action(
    repo: GitRepo, workdir: Path, pr: Any
) -> tuple[int, str, dict[str, Any], list[Any]]:
    """Drive ``action.main`` with the PR event; return code, summary, report and writes."""
    fake = FakeGitHub()
    stdout = io.BytesIO()
    env = action_support.runner_env(
        workdir,
        repo.path,
        inputs={"comment": "false", "sarif": "false"},
        payload=pr.event_payload(repo_full_name="octo/demo"),
    )
    code = action.main(env=env, components=fake.components(env=env, stdout=stdout))
    artifacts = action_support.artifacts(env)
    report = json.loads(artifacts["report.json"]) if "report.json" in artifacts else {}
    return code, action_support.summary(env), report, fake.writes()


def _rule(report: dict[str, Any], rule_id: str = RULE_ID) -> dict[str, Any]:
    matches = [rule for rule in report["rules"] if rule["id"] == rule_id]
    assert len(matches) == 1, f"expected exactly one {rule_id!r} rule, got {len(matches)}"
    return matches[0]


def _sites(rule: dict[str, Any]) -> dict[tuple[str, int], list[Any]]:
    return {(row[1], row[3]): row for row in decode_sites(rule["head"]["sites"])}


# --- AC-F4.1 ---------------------------------------------------------------------------------


def test_ac_f4_1_window_adherence_cli(tmp_path: Path) -> None:
    """SPEC AC-F4.1: 6/20 overall, 4/5 recent, 90 days ending at the PR head date."""
    fixture = fx.f4_1_dated_history(tmp_path)
    report = _run_cli(fixture.repo, fixture.pr.base_tip, fixture.pr.head)

    assert report["internal_errors"] == []
    assert report["mode"] == "compare"
    assert report["window"] == {
        "end": fixture.facts["window_end"],
        "days": fixture.facts["window_days"],
        "available": True,
        "unavailable_reason": None,
    }
    assert report["window"]["end"] == fixture.repo.commit_date(fixture.pr.head).isoformat()

    rule = _rule(report)
    assert rule["head"]["overall"] == {
        "following": 6,
        "contradicting": 14,
        "relevant": 20,
        "percent": 30.0,
    }
    assert rule["head"]["recent"] == {
        "following": 4,
        "contradicting": 1,
        "relevant": 5,
        "percent": 80.0,
    }
    # The five recent sites exist only on the PR branch, so base is 2/15 and its recent
    # window is empty; the head's window end is still the one reported for both sides.
    assert rule["base"]["overall"]["following"] == 2
    assert rule["base"]["overall"]["relevant"] == 15
    assert rule["base"]["recent"] is None
    assert rule["base"]["recent_unavailable_reason"] == "no relevant sites in the window"


# --- AC-F4.2 ---------------------------------------------------------------------------------


def test_ac_f4_2_window_stable_across_merge_recreation(tmp_path: Path) -> None:
    """SPEC AC-F4.2: two runs around a moved base and a re-created merge keep one window."""
    fixture = fx.f4_2_pr_with_moving_base(tmp_path)
    first_code, first_summary, first, first_writes = _run_action(
        fixture.repo, tmp_path / "run-1", fixture.pr
    )
    assert first_code == 0, first_summary
    assert first_writes == []

    head_date = fx.PR_HEAD_DATE
    fixture.repo.advance_base(
        "main", {"docs/base-10d.md": "ten days later\n"}, date=head_date + dt.timedelta(days=10)
    )
    second_pr = fixture.repo.pull_request(number=1, base_branch="main", head_branch="feature")
    second_pr = fixture.repo.github_merge_commit(second_pr, date=head_date + dt.timedelta(days=11))
    assert fixture.pr.merge_commit is not None and second_pr.merge_commit is not None
    assert fixture.pr.merge_commit != second_pr.merge_commit
    assert fixture.repo.commit_date(fixture.pr.merge_commit) != fixture.repo.commit_date(
        second_pr.merge_commit
    )

    second_code, second_summary, second, second_writes = _run_action(
        fixture.repo, tmp_path / "run-2", second_pr
    )
    assert second_code == 0, second_summary
    assert second_writes == []

    expected_end = head_date.isoformat()
    assert first["window"]["end"] == expected_end
    assert second["window"]["end"] == expected_end
    assert f"{fixture.facts['window_days']} days ending at {expected_end}" in first_summary
    assert f"{fixture.facts['window_days']} days ending at {expected_end}" in second_summary

    first_rules = {rule["id"]: rule for rule in first["rules"]}
    assert first_rules, "the fixture must produce at least one rule"
    for rule in second["rules"]:
        before = first_rules[rule["id"]]
        assert rule["head"]["recent"] == before["head"]["recent"]
        assert rule["base"]["recent"] == before["base"]["recent"]
        assert rule["head"]["verdict"] == before["head"]["verdict"]
        assert rule["base"]["verdict"] == before["base"]["verdict"]


def test_ac_f4_2_wall_clock_independent(tmp_path: Path) -> None:
    """SPEC AC-F4.2: the report and window do not depend on the run's wall clock or timezone."""
    fixture = fx.f4_2_pr_with_moving_base(tmp_path)
    first = _run_cli(fixture.repo, fixture.pr.base_tip, fixture.pr.head, tz="UTC")
    second = _run_cli(fixture.repo, fixture.pr.base_tip, fixture.pr.head, tz="Pacific/Kiritimati")
    assert first == second
    assert first["window"]["end"] == fixture.facts["window_end"]


def test_ac_f4_2_no_relevant_change_same_verdicts(tmp_path: Path) -> None:
    """SPEC AC-F4.2: a PR that changes no relevant code has one window and one verdict set."""
    fixture = fx.f4_2_pr_with_moving_base(tmp_path)
    code, summary, report, writes = _run_action(fixture.repo, tmp_path / "run", fixture.pr)

    assert code == 0, summary
    assert writes == []
    assert report["window"]["end"] == fixture.facts["window_end"]
    rules = report["rules"]
    assert rules, "the fixture must produce at least one rule"
    for rule in rules:
        assert rule["base"]["overall"] == rule["head"]["overall"]
        assert rule["base"]["recent"] == rule["head"]["recent"]
        assert rule["base"]["verdict"] == rule["head"]["verdict"]


# --- AC-F4.15 --------------------------------------------------------------------------------


def test_ac_f4_15_future_dated_commit_not_recent(tmp_path: Path) -> None:
    """SPEC AC-F4.15: a 2099 commit completes and its 3 sites are outside the window."""
    fixture = fx.f4_15_forged_dates(tmp_path, "future_dated_commit")
    code, summary, report, writes = _run_action(fixture.repo, tmp_path / "run", fixture.pr)

    assert code == 0, summary
    assert writes == []
    assert report["internal_errors"] == []
    assert report["window"]["end"] == fixture.facts["anchor"]
    assert f"90 days ending at {fixture.facts['anchor']}" in summary

    sites = _sites(_rule(report))
    forged = fixture.facts["not_recent"]["src/feature.py"][: fixture.facts["forged_sites"]]
    assert len(forged) == 3
    for line in forged:
        assert sites[("src/feature.py", line)][5] is False
    for line in fixture.facts["recent"]["src/feature.py"]:
        assert sites[("src/feature.py", line)][5] is True


def test_ac_f4_15_1971_head_anchor(tmp_path: Path) -> None:
    """SPEC AC-F4.15: a 1971 head completes and the summary anchor is that date."""
    fixture = fx.f4_15_forged_dates(tmp_path, "head_1971")
    code, summary, report, writes = _run_action(fixture.repo, tmp_path / "run", fixture.pr)

    assert code == 0, summary
    assert writes == []
    assert report["internal_errors"] == []
    assert report["window"]["end"] == fixture.facts["anchor"]
    assert report["window"]["end"].startswith("1971-01-01")
    assert "1971-01-01" in summary


@pytest.mark.parametrize(
    "variant",
    ["parent_newer_than_child", "out_of_order_overlapping", "merge_older_than_side"],
)
def test_ac_f4_15_out_of_order_dates_first_parent(tmp_path: Path, variant: str) -> None:
    """SPEC AC-F4.15 / CR S4: recent sites equal the first-parent oracle, not date order."""
    fixture = fx.f4_15_forged_dates(tmp_path, variant)
    report = _run_cli(fixture.repo, fixture.pr.base_tip, fixture.pr.head)

    assert report["internal_errors"] == []
    assert report["window"]["end"] == fixture.facts["anchor"]
    end = dt.datetime.fromisoformat(report["window"]["end"])
    start = end - dt.timedelta(days=report["window"]["days"])

    chain = fixture.repo.first_parent_chain(fixture.pr.head)
    if variant == "parent_newer_than_child":
        # p1 (T-10d) is the parent of p2 (T-100d): the parent is newer than its child.
        assert fixture.repo.commit_date(chain[2]) > fixture.repo.commit_date(chain[1])
    elif variant == "out_of_order_overlapping":
        # p1 (T-10d) is the parent of p2 (T-100d), and p2 replaces the two lines p1
        # added at first+1..first+2. Topology dates first, first+3, first+4 and
        # first+5 recent; a date-ordered walk dates the whole p1 block from p1
        # (T-10d), so first+1 and first+2 would also be recent. The facts record both
        # sets so the fixture cannot silently stop distinguishing the two walks.
        assert fixture.repo.commit_date(chain[2]) > fixture.repo.commit_date(chain[1])
        assert set(fixture.facts["recent"]["src/feature.py"]) != set(
            fixture.facts["date_order_recent"]["src/feature.py"]
        )
    else:
        # The merge (T-120d) is older than the side commit it brings in (T-10d).
        assert fixture.repo.commit_date(chain[1]) < fixture.repo.commit_date(chain[2])

    observed_recent = {
        row[3]
        for rule in report["rules"]
        for row in decode_sites(rule["head"]["sites"])
        if row[1] == "src/feature.py" and row[5]
    }
    assert observed_recent == set(fixture.facts["recent"].get("src/feature.py", [])), variant

    oracle = line_dates_first_parent(fixture.repo, fixture.pr.head)
    assert oracle, "the oracle must date the fixture files"
    for rule in report["rules"]:
        for row in decode_sites(rule["head"]["sites"]):
            dates = oracle.get(row[1])
            assert dates is not None, row[1]
            date = dates[row[3] - 1]
            assert row[5] is (start <= date <= end), (row[1], row[3])
