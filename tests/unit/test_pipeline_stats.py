"""I-12 stats (T-033, CON-50): the document, the counters, and a real run of both modes.

``tests/bench/benchlib.py`` is the schema authority, but it is not importable from here
(``tests/bench`` is not on the test path), so the checks below spell the same rules out;
the end-to-end cases run the real pipeline so a wrong hook shows up as a wrong number.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest
from action_support import make_repo_with, py_source, rev

from conventiondrift.core import RefusedTriggerOutcome
from conventiondrift.errors import ComponentError
from conventiondrift.pipeline.runner import _finish_stats
from conventiondrift.pipeline.stats import (
    COUNT_KEYS,
    SCAN_COUNT_KEYS,
    SCHEMA,
    STAGES,
    CountingGit,
    RunStats,
    StatsCounters,
    add_stage,
    mark,
    stage_or_null,
)


def _finished() -> RefusedTriggerOutcome:
    """A run outcome that is not a usage error: the only distinction ``_finish_stats`` makes."""
    return RefusedTriggerOutcome()


def _seconds(document: dict[str, object], index: int) -> float:
    stages = cast("list[dict[str, object]]", document["stages"])
    return float(cast("float", stages[index]["seconds"]))


COUNTER_FIELDS = {
    "files_parsed",
    "ast_nodes",
    "git_calls",
    "changed_files",
    "workers",
    *SCAN_COUNT_KEYS,
}


def test_the_document_has_exactly_the_i12_shape() -> None:
    document = RunStats().document()
    assert set(document) == {"schema", "stages", "counts"}
    assert document["schema"] == SCHEMA
    assert document["schema"] == "conventiondrift-stats/1"
    stages = cast("list[dict[str, object]]", document["stages"])
    assert [stage["name"] for stage in stages] == list(STAGES)
    assert list(STAGES) == [
        "startup",
        "discover",
        "head-analyze",
        "base-analyze",
        "history",
        "report",
    ]
    for stage in stages:
        assert set(stage) == {"name", "seconds"}
        seconds = stage["seconds"]
        assert not isinstance(seconds, bool)
        assert isinstance(seconds, (int, float)) and seconds >= 0
        assert round(float(seconds), 3) == float(seconds)
    counts = cast("dict[str, int]", document["counts"])
    assert set(counts) == set(COUNT_KEYS)
    assert set(COUNTER_FIELDS) == set(COUNT_KEYS)
    for name, value in counts.items():
        assert not isinstance(value, bool), name
        assert isinstance(value, int) and value >= 0, name


def test_a_fresh_document_has_every_scan_counter_at_zero() -> None:
    counts = cast("dict[str, int]", RunStats().document()["counts"])
    assert {key for key in SCAN_COUNT_KEYS if counts[key] != 0} == set()


def test_seconds_are_rounded_to_three_decimals() -> None:
    stats = RunStats()
    stats._seconds["discover"] = 1.23456
    stages = cast("list[dict[str, object]]", stats.document()["stages"])
    stage = next(s for s in stages if s["name"] == "discover")
    assert stage["seconds"] == 1.235
    assert round(float(stage["seconds"]), 3) == float(stage["seconds"])


def test_a_stage_accumulates_and_startup_records_once(monkeypatch: pytest.MonkeyPatch) -> None:
    stats = RunStats()
    with stats.stage("discover"):
        pass
    with stats.stage("discover"):
        pass
    assert _seconds(stats.document(), 1) >= 0.0
    stats.startup()
    first = _seconds(stats.document(), 0)
    stats.startup()  # a second call must not overwrite or add to it
    assert _seconds(stats.document(), 0) == first


def test_mark_and_add_stage_time_a_block() -> None:
    stats = RunStats()
    started = mark(stats)
    assert started is not None
    add_stage(stats, "report", started)
    assert _seconds(stats.document(), 5) >= 0.0
    assert mark(None) is None
    add_stage(None, "report", None)  # no stats: a no-op, not an error


def test_stage_or_null_does_nothing_without_stats() -> None:
    with stage_or_null(None, "history"):
        pass


def test_write_then_read_round_trip(tmp_path: Path) -> None:
    stats = RunStats()
    stats.counters.files_parsed = 3
    stats.counters.git_calls = 11
    path = tmp_path / "stats.json"
    stats.write(str(path))
    document = json.loads(path.read_text(encoding="utf-8"))
    counts = cast("dict[str, int]", document["counts"])
    assert counts["files_parsed"] == 3
    assert counts["git_calls"] == 11
    assert document["schema"] == SCHEMA


def test_an_unwritable_stats_path_raises_oserror(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        RunStats().write(str(tmp_path / "missing" / "stats.json"))


def test_finish_stats_maps_an_unwritable_path_to_the_pipeline_error(tmp_path: Path) -> None:
    from conventiondrift.pipeline.args import ParsedArgs

    stats = RunStats()
    parsed = ParsedArgs(repo=str(tmp_path), command="check", stats_out=str(tmp_path / "no" / "s"))
    with pytest.raises(ComponentError) as caught:
        _finish_stats(stats, parsed, _finished())
    assert caught.value.component == "stats"
    assert "could not be written" in caught.value.message


def test_finish_stats_is_a_no_op_without_the_flag(tmp_path: Path) -> None:
    from conventiondrift.pipeline.args import ParsedArgs

    finished = _finished()
    _finish_stats(None, None, finished)
    _finish_stats(RunStats(), ParsedArgs(repo=str(tmp_path), command="check"), finished)
    _finish_stats(RunStats(), None, finished)


def test_finish_stats_writes_nothing_for_a_usage_error(tmp_path: Path) -> None:
    from conventiondrift.core import UsageErrorOutcome
    from conventiondrift.pipeline.args import ParsedArgs

    stats_file = tmp_path / "never.json"
    parsed = ParsedArgs(repo=str(tmp_path), command="check", stats_out=str(stats_file))
    outcome = UsageErrorOutcome(message="the --previous-comment path does not exist")
    _finish_stats(RunStats(), parsed, outcome)
    assert not stats_file.exists(), "I-4: a usage error writes no file"


def test_counting_git_counts_calls_and_passes_values_through() -> None:
    class FakeGit:
        def __init__(self) -> None:
            self.calls = 0

        def rev(self, sha: str) -> str:
            self.calls += 1
            return sha.upper()

        label = "fake"

    counters = StatsCounters()
    inner = FakeGit()
    counted = CountingGit(inner, counters)
    # ``__getattr__`` forwards members, so the wrapper is typed as the wrapped reader here.
    forwarded = cast(FakeGit, cast(object, counted))
    assert forwarded.label == "fake"
    assert forwarded.rev("abc") == "ABC"
    assert inner.calls == 1
    assert counters.git_calls == 1


# --- the real pipeline ----------------------------------------------------------------


def _assert_i12(document: dict[str, object], *, scan: bool) -> None:
    assert set(document) == {"schema", "stages", "counts"}
    assert document["schema"] == "conventiondrift-stats/1"
    stages = cast("list[dict[str, object]]", document["stages"])
    assert [stage["name"] for stage in stages] == list(STAGES)
    counts = cast("dict[str, int]", document["counts"])
    assert isinstance(counts, dict)
    assert set(counts) == set(COUNT_KEYS)
    for name, value in counts.items():
        assert not isinstance(value, bool) and isinstance(value, int) and value >= 0, name
    if not scan:
        assert {k for k in SCAN_COUNT_KEYS if counts[k] != 0} == set()


def _run_cli(tmp_path: Path, repo: Path, *, args: list[str], stats: Path) -> int:
    from conventiondrift.core import run
    from conventiondrift.pipeline.args import ParsedArgs

    env = {"GITHUB_ACTIONS": "false"}
    parsed = ParsedArgs(
        repo=str(repo),
        command=args[0],
        stats_out=str(stats),
        base=rev(repo, "HEAD~1") if len(args) > 1 else None,
        head="HEAD" if len(args) > 1 else None,
    )
    return run(args, env, entry="cli", parsed_cli=parsed)


def test_a_compare_run_writes_real_counters(tmp_path: Path) -> None:
    repo = make_repo_with(
        tmp_path,
        instruction="- Use requests for HTTP calls.\n",
        code=py_source("urllib"),
        base_code=py_source("requests"),
    )
    stats = tmp_path / "stats.json"
    assert _run_cli(tmp_path, repo, args=["check", "compare"], stats=stats) == 0
    document = json.loads(stats.read_text(encoding="utf-8"))
    _assert_i12(document, scan=False)
    counts = cast("dict[str, int]", document["counts"])
    assert counts["files_parsed"] > 0  # the fixture has a .py in scope
    assert counts["ast_nodes"] > 0
    assert counts["git_calls"] > 0
    assert counts["changed_files"] >= 1


def test_a_scan_run_writes_a_schema_valid_file(tmp_path: Path) -> None:
    repo = make_repo_with(
        tmp_path,
        instruction="- Use requests for HTTP calls.\n",
        code=py_source("urllib"),
        base_code=py_source("requests"),
    )
    stats = tmp_path / "stats.json"
    assert _run_cli(tmp_path, repo, args=["scan"], stats=stats) == 0
    document = json.loads(stats.read_text(encoding="utf-8"))
    _assert_i12(document, scan=True)
    counts = cast("dict[str, int]", document["counts"])
    assert counts["changed_files"] == 0  # nothing is compared in scan mode
    assert counts["scan_walk_entries"] > 0  # C4's real counters are wired


def test_compare_mode_writes_zero_for_every_scan_counter(tmp_path: Path) -> None:
    repo = make_repo_with(
        tmp_path,
        instruction="- Use requests for HTTP calls.\n",
        code=py_source("urllib"),
        base_code=py_source("requests"),
    )
    stats = tmp_path / "stats.json"
    assert _run_cli(tmp_path, repo, args=["check", "compare"], stats=stats) == 0
    counts = cast("dict[str, int]", json.loads(stats.read_text(encoding="utf-8"))["counts"])
    non_zero = {key: counts[key] for key in SCAN_COUNT_KEYS if counts[key] != 0}
    assert non_zero == {}, f"I-12: outside scan mode these stay 0: {non_zero}"


def test_a_scan_run_reports_c8_line_limit_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A changed tracked .py over ``SCAN_LINE_LIMIT`` puts C8's bound in the file.

    C8 counts the files it had to treat as entirely recent instead of diffing them; the
    written I-12 file must carry that number, not a zero.
    """
    from conventiondrift.pipeline.runner import _Run

    site = '    urllib.request.urlopen("http://e")\n'
    filler = "".join(f"    a{i} = {i}\n" for i in range(5198))
    big = "import urllib.request\n\n\ndef f(x):\n" + site + filler
    assert len(big.splitlines()) > 5000
    repo = make_repo_with(
        tmp_path,
        instruction="- Use requests for HTTP calls.\n",
        code=big,
        base_code=py_source("requests"),
    )
    # Committed at head and modified in the working tree: C8 diffs it against HEAD.
    (repo / "src" / "app.py").write_text(big + "    b = 1\n", encoding="utf-8")

    seen: dict[str, dict[str, int]] = {}
    original = _Run._scan_history

    def spy(self: _Run, *args: object, **kwargs: object) -> object:
        result = original(self, *args, **kwargs)  # type: ignore[arg-type]
        seen["stats"] = {} if result is None else dict(result.stats)
        return result

    monkeypatch.setattr(_Run, "_scan_history", spy)
    stats = tmp_path / "stats.json"
    assert _run_cli(tmp_path, repo, args=["scan"], stats=stats) == 0
    counts = cast("dict[str, int]", json.loads(stats.read_text(encoding="utf-8"))["counts"])
    assert seen["stats"]["scan_all_recent_line_limit"] == 1, seen["stats"]
    for key in ("scan_all_recent_line_limit", "scan_all_recent_diff_budget", "scan_diff_work"):
        assert counts[key] == seen["stats"][key], key
