"""S0-S5 wiring into ``core.run`` (T-028). Compare mode is wired; head-only and scan land next."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from conventiondrift.checkers.pool import Analysis
from conventiondrift.components import Components
from conventiondrift.core import (
    AnalysisOutcome,
    RefusedTriggerOutcome,
    RunContext,
    RunOutcome,
    UsageErrorOutcome,
    internal_error,
)
from conventiondrift.errors import ComponentError, UnresolvableRevision
from conventiondrift.model import HistoryResult
from conventiondrift.pipeline.assemble import assemble
from conventiondrift.pipeline.builders import window_for
from conventiondrift.pipeline.publish import publish
from conventiondrift.pipeline.resolve import resolve_mode
from conventiondrift.pipeline.sides import read_base, read_head
from conventiondrift.pipeline.verdicts import compare_sides, side_results
from conventiondrift.policy import Inputs

__all__ = ["pipeline_run"]

#: The Action trigger this run refuses (I-4 exit 4).
REFUSED_EVENT = "pull_request_target"


def pipeline_run(
    argv: list[str],
    env: Mapping[str, str],
    *,
    entry: Literal["action", "cli"],
    components: Components,
    context: RunContext,
) -> RunOutcome:
    """Sequence the stages for a comparable pair, using only ``Components`` seams.

    ``entry`` is the caller's, never inferred from ``env`` (I-2). The facts the resolver needs
    come from the git reader, so mode selection and the reason stay the resolver's decision.
    """
    from conventiondrift.checkers import registry
    from conventiondrift.gitread import GitReader
    from conventiondrift.history import GitHistory
    from conventiondrift.rules.mapping import RuleExtractor

    if entry == "action" and env.get("GITHUB_EVENT_NAME") == REFUSED_EVENT:
        return RefusedTriggerOutcome()
    repo_root = Path(env.get("GITHUB_WORKSPACE") or ".")
    owned = components.git_reader is None
    git = GitReader(repo_root) if owned else components.git_reader(repo_root)  # type: ignore[misc]
    try:
        base_rev, head_rev = _revisions(argv, env, entry=entry)
        shallow = git.is_shallow()
        resolved_base: str | None = None
        resolved_head: str | None = None
        missing = False
        try:
            resolved_head = git.resolve(head_rev)
            resolved_base = git.resolve(base_rev) if base_rev is not None else None
        except UnresolvableRevision:
            missing = True
        merge_base = (
            git.merge_base(resolved_base, resolved_head)
            if resolved_base is not None and resolved_head is not None
            else None
        )
        resolved = resolve_mode(
            argv=argv,
            entry=entry,
            base=resolved_base if base_rev is not None else None,
            head=resolved_head,
            pr_head_present=resolved_head is not None,
            base_available=resolved_base is not None,
            shallow=shallow,
            missing_object=missing,
            merge_base=merge_base,
        )
        if resolved.usage_error:
            return UsageErrorOutcome()
        if resolved.mode != "compare" or resolved_base is None or resolved_head is None:
            # Head-only and scan are the next slice; today only a comparable pair is wired.
            raise NotImplementedError(f"{resolved.mode} mode is not wired yet")
        checkers = dict(components.checkers or registry())
        extractor = components.extractor or RuleExtractor()
        base = read_base(git=git, sha=resolved_base, checkers=checkers, repo_root=str(repo_root))
        head = read_head(
            git=git,
            sha=resolved_head,
            mode="compare",
            inputs=_inputs(env),
            checkers=checkers,
            extractor=extractor,
            base=base,
            repo_root=str(repo_root),
        )
        context.explicit_fail_on = Inputs(fail_on=env.get("INPUT_FAIL_ON")).fail_on
        context.base_fail_on = base.config.fail_on if base.config is not None else None
        context.config_known_present = base.phase.base_config_known
        if head.base_extraction is None:  # compare mode always extracts the base rules
            raise AssertionError("compare mode must carry the base extraction")
        window_end = git.commit_date(resolved_head)
        window = window_for(window_end, head.policy.history_days)
        history: HistoryResult | None
        try:
            history = (components.history or GitHistory()).recent(
                git,
                window,
                {"base": _site_lines(base.analysis), "head": _site_lines(head.analysis)},
                tips={"base": resolved_base, "head": resolved_head},
            )
        except ComponentError as exc:
            # A C8 failure is reported and the run continues without recent adherence: it must
            # never become a verdict (I-13). The cause appears in the Internal error section.
            context.internal_errors += (internal_error(exc),)
            history = None
        recent = {
            side: None if history is None else _recent_lines(history, side)
            for side in ("base", "head")
        }
        base_rows = side_results(
            head.base_extraction.rules,
            base.analysis,
            head.policy,
            checkers,
            recent_lines=recent["base"],
        )
        head_rows = side_results(
            head.extraction.rules,
            head.analysis,
            head.policy,
            checkers,
            recent_lines=recent["head"],
        )
        rows = compare_sides(base_rows, head_rows, git.changed_files(resolved_base, resolved_head))
        assembled = assemble(
            mode="compare",
            head_sha=resolved_head,
            base_sha=resolved_base,
            head_only_reason=None,
            head_kind="pr_head",
            window_end=window_end,
            policy=head.policy,
            rule_results=rows,
            instruction_files=head.discovery.instruction_files,
            python_files_found=bool(head.discovery.py_files),
            notes=() if history is None else history.notes,
            errors=context.internal_errors,
        )
        publish(
            assembled,
            env=env,
            repo=env.get("GITHUB_REPOSITORY", ""),
            pr_number=_pr_number(env),
            run_head_sha=resolved_head,
            sarif_commit_sha=env.get("GITHUB_SHA", ""),
            sarif_ref=env.get("GITHUB_REF", ""),
            components=components,
        )
        return AnalysisOutcome(
            fail_on=head.policy.effective_fail_on,
            head_only=False,
            new_stale_met=assembled.result.counts.new_stale > 0,
            any_stale_met=assembled.result.counts.stale > 0,
            internal_error=bool(assembled.result.internal_errors),
        )
    finally:
        if owned:
            git.close()


def _revisions(
    argv: list[str], env: Mapping[str, str], *, entry: Literal["action", "cli"]
) -> tuple[str | None, str]:
    """The base and head revisions this run asks git to resolve.

    Action mode reads only what the runner proves (I-5); the explicit-revision CLI syntax is
    T-031's, so a CLI run here uses ``HEAD`` against the environment's base when present.
    """
    if entry == "action":
        return env.get("GITHUB_BASE_SHA"), env.get("GITHUB_HEAD_SHA") or "HEAD"
    return (argv[1] if len(argv) > 1 else None), (argv[2] if len(argv) > 2 else "HEAD")


def _inputs(env: Mapping[str, str]) -> Inputs:
    return Inputs(
        fail_on=env.get("INPUT_FAIL_ON"),
        comment=env.get("INPUT_COMMENT"),
        sarif=env.get("INPUT_SARIF"),
        history_days=env.get("INPUT_HISTORY_DAYS"),
        paths=(env["INPUT_PATHS"],) if env.get("INPUT_PATHS") else None,
        exclude=(env["INPUT_EXCLUDE"],) if env.get("INPUT_EXCLUDE") else None,
    )


def _pr_number(env: Mapping[str, str]) -> int:
    raw = env.get("PR_NUMBER") or ""
    return int(raw) if raw.isdigit() else 0


def _site_lines(analysis: Analysis) -> dict[str, frozenset[int]]:
    """Every site line on one side, per file, in the shape C8 dates (I-14)."""
    lines: dict[str, set[int]] = {}
    for checker_id in analysis.checker_ids():
        for site in analysis.sites(checker_id):
            lines.setdefault(site.file, set()).add(site.line)
    return {path: frozenset(found) for path, found in lines.items()}


def _recent_lines(history: HistoryResult, side: str) -> list[tuple[str, int]]:
    """The dated lines C9 reads for one side, sorted for a stable verdict input."""
    return sorted((path, line) for (dated_side, path, line) in history.recent if dated_side == side)
