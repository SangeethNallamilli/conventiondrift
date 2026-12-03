"""S4: the assembled Result carries the window end, the counts and the defined order."""

from __future__ import annotations

from datetime import UTC, datetime

from render_support import item, policy, rule

from conventiondrift.model import InstructionFile
from conventiondrift.pipeline.assemble import assemble


def test_a_compare_run_assembles_window_counts_and_defined_order() -> None:
    end = datetime(2026, 11, 12, 15, 4, 5, tzinfo=UTC)
    first = item(rule(line=9), case="made-stale-by-code")
    second = item(rule(line=3), case="made-stale-by-code")
    assembled = assemble(
        mode="compare",
        head_sha="b" * 40,
        base_sha="a" * 40,
        head_only_reason=None,
        window_end=end,
        policy=policy(),
        rule_results=[first, second],
        instruction_files=[InstructionFile("AGENTS.md", b"# Use requests\n", "", False)],
    )
    assert assembled.result.window.end == end
    assert assembled.context.window_anchor is not None
    assert assembled.result.counts.stale == 2
    lines = []
    for result in assembled.result.rule_results:
        assert result.head_rule is not None
        lines.append(result.head_rule.line)
    assert lines == [3, 9]
    # The renderers branch on this: an empty tuple renders "no instruction files".
    assert [f.path for f in assembled.result.instruction_files] == ["AGENTS.md"]
