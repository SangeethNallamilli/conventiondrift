"""Unit tests for the benchmark checks themselves (run in the fast stage, no tool needed)."""

from __future__ import annotations

import copy
import subprocess
from pathlib import Path

import pytest

from bench import benchlib


def _stats(**overrides: float) -> dict:
    stages = [{"name": n, "seconds": overrides.get(n, 0.5)} for n in benchlib.STAGES]
    return {
        "schema": "conventiondrift-stats/1",
        "stages": stages,
        "counts": {
            "files_parsed": 10,
            "ast_nodes": 100,
            "git_calls": 3,
            "changed_files": 50,
            "workers": 4,
            **dict.fromkeys(sorted(benchlib.SCAN_COUNT_KEYS), 0),
        },
    }


def test_valid_stats_accepted() -> None:
    benchlib.validate_stats(_stats())


@pytest.mark.parametrize(
    "mutate",
    [
        "wrong_schema",
        "missing_stage",
        "renamed_stage",
        "reordered",
        "extra_stage",
        "extra_top_key",
        "negative_seconds",
        "unrounded",
        "missing_count",
        "float_count",
        "bool_seconds",
    ],
)
def test_stats_schema_breaks_rejected(mutate: str) -> None:
    d = copy.deepcopy(_stats())
    if mutate == "wrong_schema":
        d["schema"] = "conventiondrift-stats/2"
    elif mutate == "missing_stage":
        d["stages"].pop(3)
    elif mutate == "renamed_stage":
        d["stages"][1]["name"] = "discovery"
    elif mutate == "reordered":
        d["stages"][0], d["stages"][1] = d["stages"][1], d["stages"][0]
    elif mutate == "extra_stage":
        d["stages"].append({"name": "upload", "seconds": 0.0})
    elif mutate == "extra_top_key":
        d["timestamp"] = "2026-11-12"
    elif mutate == "negative_seconds":
        d["stages"][0]["seconds"] = -0.1
    elif mutate == "unrounded":
        d["stages"][0]["seconds"] = 0.12345
    elif mutate == "missing_count":
        del d["counts"]["workers"]
    elif mutate == "float_count":
        d["counts"]["git_calls"] = 3.0
    elif mutate == "bool_seconds":
        d["stages"][0]["seconds"] = True
    with pytest.raises(benchlib.StatsSchemaError):
        benchlib.validate_stats(d)


def test_stage_budget_125_percent_boundary() -> None:
    # head-analyze budget on B10k is 25 s, so 31.25 s is the limit (docs/PLAN.md, CON-82).
    assert benchlib.stage_budget_violations(_stats(**{"head-analyze": 31.25}), "b10k") == []
    v = benchlib.stage_budget_violations(_stats(**{"head-analyze": 31.251}), "b10k")
    assert len(v) == 1 and v[0].startswith("head-analyze")
    # B500 startup budget 1 s -> 1.25 s.
    assert benchlib.stage_budget_violations(_stats(startup=1.251), "b500")


def test_budget_tables_match_design_totals() -> None:
    for profile, budget in benchlib.STAGE_BUDGET_S.items():
        assert tuple(budget) == benchlib.STAGES
        assert sum(budget.values()) == benchlib.TOTAL_BUDGET_S[profile]


def test_near_cap_ceiling_fails_a_run_at_twice_the_baseline() -> None:
    """A 2.0x run fails on the ratio, and the boundary is exactly 1.60x."""
    baseline = 4.0
    assert benchlib.discovery_ceiling_problem(6.4, baseline) is None
    problem = benchlib.discovery_ceiling_problem(8.0, baseline)
    assert problem is not None
    assert problem.startswith("discovery 8.00 s > 6.40 s")
    assert "1.60x the same-run empty-ignore baseline of 4.00 s" in problem
    assert "absolute guard" not in problem
    assert benchlib.discovery_ceiling(baseline).basis == "ratio"


def test_near_cap_absolute_guard_fails_a_slow_run_the_ratio_would_pass() -> None:
    """15 s on a 12.5 s baseline is 1.2x, inside the ratio, and still fails the 10 s guard."""
    baseline = 12.5
    assert 15.0 < baseline * benchlib.NEAR_CAP_RATIO_LIMIT  # the ratio alone would pass it
    problem = benchlib.discovery_ceiling_problem(15.0, baseline)
    assert problem is not None
    assert problem.startswith("discovery 15.00 s > 10.00 s")
    assert "absolute guard 10 s" in problem
    assert benchlib.discovery_ceiling(baseline).basis == "absolute-guard"
    assert benchlib.discovery_ceiling_problem(10.0, baseline) is None


def test_run_check_discards_stdout_and_can_skip_loading_the_large_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Benchmarks never capture the large JSON stdout or parse the report when not needed."""
    import types

    seen: dict[str, object] = {}

    def fake_run(cmd: list[str], **kwargs: object) -> object:
        seen.update(kwargs)
        stats_path = Path(str(cmd[cmd.index("--stats-out") + 1]))
        report_path = Path(str(cmd[cmd.index("--output") + 1]))
        stats_path.write_text('{"schema": "conventiondrift-stats/1"}\n', encoding="utf-8")
        report_path.write_text('{"schema": "conventiondrift-report/3"}\n', encoding="utf-8")
        return types.SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(benchlib.subprocess, "run", fake_run)
    result = benchlib.run_check(tmp_path, "bench-pr", tmp_path / "out", 0, load_report=False)
    assert seen["stdout"] is benchlib.subprocess.DEVNULL
    assert seen["stderr"] is benchlib.subprocess.PIPE
    assert "capture_output" not in seen
    assert result.stats == {"schema": "conventiondrift-stats/1"}
    assert result.report is None
    loaded = benchlib.run_check(tmp_path, "bench-pr", tmp_path / "out", 1)
    assert loaded.report == {"schema": "conventiondrift-report/3"}


def test_regression_statistic_median_vs_median() -> None:
    main = [10.0, 10.0, 10.0, 10.0, 10.0]
    assert benchlib.regression_verdict([12.0] * 5, main)[0]  # exactly 20% slower passes
    assert not benchlib.regression_verdict([12.01] * 5, main)[0]
    # One slow outlier does not fail the median.
    assert benchlib.regression_verdict([10, 10, 10, 30, 30], main)[0]
    # Only the last 5 main runs count.
    history = [100.0] * 5 + main  # median of all 10 would be 55 s; of the last 5, 10 s
    assert not benchlib.regression_verdict([12.5] * 5, history)[0]
    with pytest.raises(ValueError):
        benchlib.regression_verdict([1.0] * 4, main)


def test_counts_has_all_twelve_i12_keys() -> None:
    assert len(benchlib.COUNT_KEYS) == 12
    doc = _stats()
    del doc["counts"]["gitignore_patterns_skipped"]
    with pytest.raises(benchlib.StatsSchemaError, match="counts keys"):
        benchlib.validate_stats(doc)


@pytest.mark.parametrize("key", sorted(benchlib.SCAN_COUNT_KEYS))
def test_scan_counters_must_be_zero_in_compare_mode(key: str) -> None:
    doc = _stats()
    doc["counts"][key] = 1
    with pytest.raises(benchlib.StatsSchemaError, match="outside scan mode"):
        benchlib.validate_stats(doc)
    benchlib.validate_stats(doc, scan_mode=True)


def test_not_implemented_reason_requires_skeleton_marker() -> None:
    """Only the T-001 skeleton is an xfail/skip reason; a plain exit 2 is a failure."""
    skeleton = benchlib.Run(
        0.0, 2, {}, None, "conventiondrift: not implemented yet (package skeleton)\n"
    )
    reason = benchlib.not_implemented_reason(skeleton)
    assert reason is not None and "T-031/T-033" in reason

    regression = benchlib.Run(0.0, 2, {}, None, "conventiondrift: error: unknown flag\n")
    assert benchlib.not_implemented_reason(regression) is None

    # Stats were written: not the skeleton, even if stderr mentions the marker.
    with_stats = benchlib.Run(
        0.0, 2, {"schema": "conventiondrift-stats/1"}, None, "not implemented yet"
    )
    assert benchlib.not_implemented_reason(with_stats) is None

    success = benchlib.Run(0.1, 0, {"schema": "conventiondrift-stats/1"}, {}, "")
    assert benchlib.not_implemented_reason(success) is None


def test_probe_cli_init_without_dash_b_for_old_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """git < 2.28 has no `git init -b`; probe_cli uses the same symbolic-ref fallback."""
    from fixtures import gitrepo

    monkeypatch.setattr(gitrepo, "git_version", lambda: (2, 27, 0))
    calls: list[tuple[str, ...]] = []
    real = gitrepo.init_with_branch

    def wrapped(run, default_branch="main", *, version=None):  # type: ignore[no-untyped-def]
        def spy(*args: str) -> object:
            calls.append(args)
            return run(*args)

        return real(spy, default_branch, version=version)

    monkeypatch.setattr(gitrepo, "init_with_branch", wrapped)
    reason = benchlib.probe_cli(tmp_path)
    # T-031/T-033 replaced the skeleton: the CLI is fully implemented, so probe
    # succeeds and returns None (no skip reason).  The git init behaviour is
    # still what we are testing: for git < 2.28 no ``-b`` flag is used, and
    # ``symbolic-ref`` does the work instead.
    assert reason is None
    repo = tmp_path / "probe"
    branch = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],  # noqa: S607
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert branch == "main"
    assert ("init", "-q", ".") in calls
    assert not any(args[:2] == ("init", "-q") and "-b" in args for args in calls)
    assert any(args[:1] == ("symbolic-ref",) for args in calls)
