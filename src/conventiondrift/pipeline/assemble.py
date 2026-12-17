"""S4: the run's ``Window``, ``RenderContext`` and ``Result`` (T-028)."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from conventiondrift.model import (
    Conflict,
    InstructionFile,
    InternalError,
    Policy,
    Result,
    RuleResult,
    SkippedFile,
)
from conventiondrift.pipeline.builders import render_context, report_counts, window_for
from conventiondrift.render.context import RenderContext

__all__ = ["Assembled", "assemble"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Assembled:
    """What S4 hands to S5: the rendered facts and the result they describe."""

    result: Result
    context: RenderContext


def _order(item: RuleResult) -> tuple[str, int, str]:
    rule = item.head_rule or item.base_rule
    if rule is None:  # RuleResult guarantees one side; this keeps the order total regardless
        raise ValueError("RuleResult has neither a head nor a base rule")
    return (rule.file, rule.line, item.rule_id)


def assemble(
    *,
    mode: Literal["compare", "head-only", "scan"],
    head_sha: str,
    base_sha: str | None,
    head_only_reason: Literal["shallow clone", "missing object", "no merge base"] | None,
    window_end: datetime | None,
    policy: Policy,
    rule_results: Sequence[RuleResult],
    instruction_files: Sequence[InstructionFile],
    recognized_rule_files: Sequence[str] = (),
    analyzer_python: str = sys.version.split()[0],
    head_kind: Literal["pr_head", "checkout"] | None = None,
    read_only_reason: Literal["fork", "dependabot", "unreadable"] | None = None,
    skipped: Sequence[SkippedFile] = (),
    conflicts: Sequence[Conflict] = (),
    markers: Sequence[tuple[str, int]] = (),
    errors: Sequence[InternalError] = (),
    notes: Sequence[str] = (),
    python_files_found: bool = True,
    conflicts_incomplete: int = 0,
) -> Assembled:
    """Assemble the run's structs; rules are sorted in the renderer's defined order."""
    window = window_for(window_end, policy.history_days)
    context = render_context(
        mode=mode,
        analyzed_sha=head_sha,
        head_kind=head_kind,
        read_only_reason=read_only_reason,
        analyzer_python=analyzer_python,
        policy_source=policy.source,
        window=window,
        python_files_found=python_files_found,
    )
    counts = report_counts(
        rule_results,
        conflicts_incomplete=conflicts_incomplete,
        compared=mode == "compare",
    )
    result = Result(
        mode=mode,
        base_sha=base_sha,
        head_sha=head_sha,
        head_only_reason=head_only_reason,
        window=window,
        policy=policy,
        instruction_files=tuple(sorted(instruction_files, key=lambda f: f.path)),
        skipped_files=tuple(sorted(skipped, key=lambda s: (s.path, s.reason))),
        rule_results=tuple(sorted(rule_results, key=_order)),
        conflicts=tuple(conflicts),
        unattached_markers=tuple(sorted(markers)),
        internal_errors=tuple(errors),
        counts=counts,
        notes=tuple(notes),
        analyzer_python=analyzer_python,
        recognized_rule_files=tuple(sorted(set(recognized_rule_files))),
    )
    return Assembled(result=result, context=context)
