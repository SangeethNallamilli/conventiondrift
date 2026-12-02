"""Compare-mode wiring of S0-S5 into core.run (T-028, compare path only for now)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from conventiondrift.components import Components, GitHubClient, Sinks
from conventiondrift.core import (
    AnalysisOutcome,
    RefusedTriggerOutcome,
    RunContext,
    RunOutcome,
    UsageErrorOutcome,
)
from conventiondrift.errors import UnresolvableRevision
from conventiondrift.pipeline.assemble import Assembled, assemble
from conventiondrift.pipeline.publish import publish
from conventiondrift.pipeline.resolve import resolve_mode
from conventiondrift.pipeline.sides import read_base, read_head
from conventiondrift.pipeline.verdicts import compare_sides, side_results

__all__ = ["compare_run"]


def compare_run(
    env: Mapping[str, str],
    *,
    entry: str,
    components: Components,
    context: RunContext,
) -> RunOutcome:
    """Run S0-S5 for a comparable pair; other modes and failure rows come next."""
    from conventiondrift.checkers import registry
    from conventiondrift.gitread import GitReader
    from conventiondrift.render.default import DefaultRenderer
    from conventiondrift.rules.mapping import RuleExtractor

    if entry == "action" and env.get("GITHUB_EVENT_NAME") == "pull_request_target":
        return RefusedTriggerOutcome()
    repo = Path(env.get("GITHUB_WORKSPACE") or ".")
    git = components.git_reader(repo) if components.git_reader is not None else GitReader(repo)
    try:
        base_sha = git.resolve(env.get("GITHUB_BASE_SHA") or "HEAD~1")
        head_sha = git.resolve(env.get("GITHUB_HEAD_SHA") or "HEAD")
        merge_base = git.merge_base(base_sha, head_sha)
    except UnresolvableRevision:
        return UsageErrorOutcome()
    resolved = resolve_mode(
        argv=[], entry=entry, base=base_sha, head=head_sha, merge_base=merge_base  # type: ignore[arg-type]
    )
    if resolved.mode != "compare":
        return UsageErrorOutcome()  # head-only/scan land in the next slice
    checkers = dict(components.checkers or registry())
    extractor = components.extractor or RuleExtractor()
    base = read_base(git=git, sha=base_sha, checkers=checkers, repo_root=str(repo))
    head = read_head(
        git=git, sha=head_sha, mode="compare", inputs=_inputs(env), checkers=checkers,
        extractor=extractor, base=base, repo_root=str(repo),
    )
    context.base_fail_on = (base.config.fail_on if base.config else None)
    context.explicit_fail_on = env.get("INPUT_FAIL_ON")
    base_rows = side_results(head.extraction.rules, base.analysis, head.policy, checkers=checkers)
    head_rows = side_results(head.extraction.rules, head.analysis, head.policy, checkers=checkers)
    changed = git.changed_files(base_sha, head_sha)
    rows = compare_sides(base_rows, head_rows, changed)
    assembled: Assembled = assemble(
        mode="compare", head_sha=head_sha, base_sha=base_sha, head_only_reason=None,
        window_end=git.commit_date(head_sha), policy=head.policy, rule_results=rows,
        instruction_files=head.discovery.instruction_files,
    )
    published = publish(
        assembled, env=env, repo=env.get("GITHUB_REPOSITORY", ""),
        pr_number=int(env.get("PR_NUMBER") or 0), run_head_sha=head_sha,
        sarif_commit_sha=env.get("GITHUB_SHA", ""), sarif_ref=env.get("GITHUB_REF", ""),
        components=components,
        client=_seam(components.github_client), sinks=None,
    )
    del published
    return AnalysisOutcome(
        fail_on=head.policy.effective_fail_on,
        head_only=False,
        new_stale_met=assembled.result.counts.new_stale > 0,
        any_stale_met=assembled.result.counts.stale > 0,
        internal_error=bool(assembled.result.internal_errors),
    )


def _inputs(env: Mapping[str, str]):  # noqa: ANN202
    from conventiondrift.policy import Inputs

    return Inputs(fail_on=env.get("INPUT_FAIL_ON"), comment=env.get("INPUT_COMMENT"), sarif=env.get("INPUT_SARIF"))


def _seam(factory: object) -> GitHubClient | None:
    return None
