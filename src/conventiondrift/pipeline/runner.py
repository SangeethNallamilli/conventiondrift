"""S0-S5 wiring into ``core.run`` (T-028): compare and head-only are wired; scan is next."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from conventiondrift.checkers.pool import Analysis
from conventiondrift.components import Components, GitReaderProtocol
from conventiondrift.core import (
    AnalysisOutcome,
    RefusedTriggerOutcome,
    RunContext,
    RunOutcome,
    UsageErrorOutcome,
    internal_error,
)
from conventiondrift.errors import ComponentError, UnresolvableRevision
from conventiondrift.model import HistoryResult, Policy, Side
from conventiondrift.pipeline.assemble import Assembled, assemble
from conventiondrift.pipeline.builders import window_for
from conventiondrift.pipeline.publish import publish
from conventiondrift.pipeline.resolve import resolve_mode
from conventiondrift.pipeline.sides import read_base, read_head
from conventiondrift.pipeline.verdicts import compare_sides, side_results
from conventiondrift.policy import Inputs, PolicySide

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
    """Sequence the stages, using only ``Components`` seams.

    ``entry`` is the caller's, never inferred from ``env`` (I-2). The facts the resolver needs
    come from the git reader, so mode selection and the head-only reason stay the resolver's
    decision, and the runner only obeys it.
    """
    if entry == "action" and env.get("GITHUB_EVENT_NAME") == REFUSED_EVENT:
        return RefusedTriggerOutcome()
    # The requested fail-on is recorded before anything can fail: an internal error anywhere
    # later must still gate as the input asked (I-4, D-PM-32), never fail open as "none".
    context.explicit_fail_on = _inputs(env).fail_on
    repo_root = Path(env.get("GITHUB_WORKSPACE") or ".")
    owned = components.git_reader is None
    git = _git_reader(components, repo_root)
    try:
        base_rev, head_rev = _revisions(argv, env, entry=entry)
        if head_rev is None:
            return UsageErrorOutcome()  # an explicit head that the arguments did not carry
        facts = _Facts.read(git, base_rev, head_rev)
        resolved = resolve_mode(
            argv=argv,
            entry=entry,
            base=facts.base_sha,
            head=facts.head_sha,
            pr_head_present=facts.head_sha is not None,
            base_available=facts.base_sha is not None,
            shallow=facts.shallow,
            missing_object=facts.missing,
            merge_base=facts.merge_base,
            # Provenance: a revision the user typed (CLI) must fail closed (exit 2) when it
            # does not resolve; an environment-supplied one is the shallow-cloud head-only case.
            explicit_revs=entry == "cli" and base_rev is not None,
        )
        if resolved.usage_error:
            return UsageErrorOutcome()
        if resolved.mode == "scan":
            return _Run(
                git=git,
                components=components,
                env=env,
                context=context,
                repo_root=str(repo_root),
            ).scan(head_sha=facts.head_sha)
        run = _Run(
            git=git,
            components=components,
            env=env,
            context=context,
            repo_root=str(repo_root),
        )
        if resolved.mode == "head-only":
            return run.head_only(
                head_sha=facts.head_sha,
                reason=resolved.head_only_reason or "no merge base",
                analyzed_pr_head=resolved.analyzed_pr_head,
            )
        if facts.base_sha is None or facts.head_sha is None:
            # The resolver cannot say "compare" without both revisions; this is a contract
            # guard, not a reachable state.
            raise AssertionError("compare mode needs both revisions")
        return run.compare(base_sha=facts.base_sha, head_sha=facts.head_sha)
    finally:
        if owned:
            git.close()


@dataclass(frozen=True, slots=True, kw_only=True)
class _Facts:
    """The facts the resolver needs, read once from the git reader (S0's inputs)."""

    shallow: bool
    base_sha: str | None
    head_sha: str | None
    merge_base: str | None
    missing: bool

    @classmethod
    def read(cls, git: GitReaderProtocol, base_rev: str | None, head_rev: str) -> _Facts:
        shallow = git.is_shallow()
        missing = False
        head_sha: str | None = None
        base_sha: str | None = None
        try:
            head_sha = git.resolve(head_rev)
            base_sha = git.resolve(base_rev) if base_rev is not None else None
        except UnresolvableRevision:
            missing = True
        merge_base = (
            git.merge_base(base_sha, head_sha)
            if base_sha is not None and head_sha is not None
            else None
        )
        return cls(
            shallow=shallow,
            base_sha=base_sha,
            head_sha=head_sha,
            merge_base=merge_base,
            missing=missing,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class _Run:
    """One run's seams and stages, shared by the modes so the tail cannot drift."""

    git: GitReaderProtocol
    components: Components
    env: Mapping[str, str]
    context: RunContext
    repo_root: str

    def compare(self, *, base_sha: str, head_sha: str) -> RunOutcome:
        from conventiondrift.checkers import registry
        from conventiondrift.rules.mapping import RuleExtractor

        checkers = dict(self.components.checkers or registry())
        extractor = self.components.extractor or RuleExtractor()
        base = read_base(git=self.git, sha=base_sha, checkers=checkers, repo_root=self.repo_root)
        self.context.base_fail_on = base.config.fail_on if base.config is not None else None
        self.context.config_known_present = base.phase.base_config_known
        head = read_head(
            git=self.git,
            sha=head_sha,
            mode="compare",
            inputs=_inputs(self.env),
            checkers=checkers,
            extractor=extractor,
            base=base,
            repo_root=self.repo_root,
        )
        if head.base_extraction is None:  # compare mode always extracts the base rules
            raise AssertionError("compare mode must carry the base extraction")
        self._record_checker_failures(base.analysis, head.analysis)
        window_end = self.git.commit_date(head_sha)
        history = self._history(
            window_end,
            head.policy,
            {"base": _site_lines(base.analysis), "head": _site_lines(head.analysis)},
            tips={"base": base_sha, "head": head_sha},
        )
        rows = compare_sides(
            side_results(
                head.base_extraction.rules,
                base.analysis,
                head.policy,
                checkers,
                recent_lines=_recent_lines(history, "base"),
            ),
            side_results(
                head.extraction.rules,
                head.analysis,
                head.policy,
                checkers,
                recent_lines=_recent_lines(history, "head"),
            ),
            self.git.changed_files(base_sha, head_sha),
            base_conflicts=head.base_extraction.conflict_lookup,
            head_conflicts=head.extraction.conflict_lookup,
        )
        assembled = assemble(
            mode="compare",
            head_sha=head_sha,
            base_sha=base_sha,
            head_only_reason=None,
            head_kind="pr_head",
            window_end=window_end,
            policy=head.policy,
            rule_results=rows,
            instruction_files=head.discovery.instruction_files,
            skipped=head.discovery.skipped,
            markers=head.extraction.unattached_markers,
            conflicts=head.extraction.conflicts,
            conflicts_incomplete=head.extraction.conflicts_dropped,
            python_files_found=bool(head.discovery.py_files),
            notes=(*head.discovery.notes, *head.policy.notes, *_notes(history)),
            errors=self.context.internal_errors,
        )
        self._publish(assembled, head_sha=head_sha)
        return AnalysisOutcome(
            fail_on=head.policy.effective_fail_on,
            head_only=False,
            new_stale_met=assembled.result.counts.new_stale > 0,
            any_stale_met=assembled.result.counts.stale > 0,
            internal_error=bool(assembled.result.internal_errors),
        )

    def head_only(
        self,
        *,
        head_sha: str | None,
        reason: Literal["shallow clone", "missing object", "no merge base"],
        analyzed_pr_head: bool,
    ) -> RunOutcome:
        """The head side alone: a summary only, never a comment, and never a failing verdict."""
        from conventiondrift.checkers import registry
        from conventiondrift.rules.mapping import RuleExtractor

        if head_sha is None:  # the head could not be resolved: nothing to analyse
            return UsageErrorOutcome()
        checkers = dict(self.components.checkers or registry())
        extractor = self.components.extractor or RuleExtractor()
        head = read_head(
            git=self.git,
            sha=head_sha,
            mode="head-only",
            inputs=_inputs(self.env),
            checkers=checkers,
            extractor=extractor,
            base=None,
            repo_root=self.repo_root,
        )
        self._record_checker_failures(head.analysis)
        window_end = self.git.commit_date(head_sha)
        history = self._history(
            window_end,
            head.policy,
            {"head": _site_lines(head.analysis)},
            tips={"head": head_sha},
        )
        rows = compare_sides(
            None,
            side_results(
                head.extraction.rules,
                head.analysis,
                head.policy,
                checkers,
                recent_lines=_recent_lines(history, "head"),
            ),
            (),
            head_conflicts=head.extraction.conflict_lookup,
        )
        assembled = assemble(
            mode="head-only",
            head_sha=head_sha,
            base_sha=None,
            head_only_reason=reason,
            head_kind="pr_head" if analyzed_pr_head else "checkout",
            window_end=window_end,
            policy=head.policy,
            rule_results=rows,
            instruction_files=head.discovery.instruction_files,
            skipped=head.discovery.skipped,
            markers=head.extraction.unattached_markers,
            conflicts=head.extraction.conflicts,
            conflicts_incomplete=head.extraction.conflicts_dropped,
            python_files_found=bool(head.discovery.py_files),
            notes=(*head.discovery.notes, *head.policy.notes, *_notes(history)),
            errors=self.context.internal_errors,
        )
        self._publish(assembled, head_sha=head_sha)
        return AnalysisOutcome(
            fail_on=head.policy.effective_fail_on,
            head_only=True,
            new_stale_met=assembled.result.counts.new_stale > 0,
            any_stale_met=assembled.result.counts.stale > 0,
            internal_error=bool(assembled.result.internal_errors),
        )

    def scan(self, *, head_sha: str | None) -> RunOutcome:
        """Scan the working tree: a report only, never a comment, and its verdicts never fail."""
        from conventiondrift.checkers import registry
        from conventiondrift.checkers.pool import analyze
        from conventiondrift.defaults import DEFAULT_EXCLUDES
        from conventiondrift.discover.scan import discover_worktree
        from conventiondrift.pipeline.sides import (
            base_phase_done,
            enabled_checkers,
            is_script,
            scope_for,
        )
        from conventiondrift.policy import build_policy
        from conventiondrift.policy.validate import parse_side_config
        from conventiondrift.rules.mapping import RuleExtractor

        inputs = _inputs(self.env)
        checkers = dict(self.components.checkers or registry())
        extractor = self.components.extractor or RuleExtractor()
        phase = base_phase_done(config_known=False)
        config_path = Path(self.repo_root) / ".conventiondrift.yml"
        config = parse_side_config(config_path.read_bytes()) if config_path.is_file() else None
        # The working tree is walked with the same scope the policy will describe (I-5, I-6):
        # user excludes, `paths`, the size limit and this tree's own config excludes.
        excludes, paths, max_bytes = scope_for(inputs, config, DEFAULT_EXCLUDES, None, None)
        git = self.git if head_sha is not None else None
        found = discover_worktree(
            phase,
            self.repo_root,
            git,
            head_sha,
            excludes=excludes,
            paths=paths,
            max_file_bytes=max_bytes,
        )
        policy = build_policy("scan", inputs, head=_policy_side(config, found))
        if (
            policy.excludes != excludes
            or policy.paths not in (None, paths)
            or policy.max_file_bytes != max_bytes
        ):
            # The effective policy composes more than the provisional scope: re-walk once.
            found = discover_worktree(
                phase,
                self.repo_root,
                git,
                head_sha,
                excludes=policy.excludes,
                paths=policy.paths or paths,
                max_file_bytes=policy.max_file_bytes,
            )
            policy = build_policy("scan", inputs, head=_policy_side(config, found))
        enabled = enabled_checkers(checkers, policy)
        extraction = extractor.extract(found.discovery.instruction_files, policy, enabled)
        analysis = analyze(
            found.discovery.py_files,
            checkers=enabled,
            is_script=is_script(policy),
            entry_points=found.discovery.entry_points,
            manifests=found.discovery.manifest_files,
            repo_root=self.repo_root,
        )
        self._record_checker_failures(analysis)
        window_end = self.git.commit_date(head_sha) if head_sha is not None else None
        history = self._scan_history(window_end, policy, found, analysis, phase)
        assembled = assemble(
            mode="scan",
            head_sha=head_sha or "",
            base_sha=None,
            head_only_reason=None,
            window_end=window_end,
            policy=policy,
            rule_results=compare_sides(
                None,
                side_results(
                    extraction.rules,
                    analysis,
                    policy,
                    enabled,
                    recent_lines=_recent_lines(history, "head"),
                ),
                (),
                head_conflicts=extraction.conflict_lookup,
            ),
            instruction_files=found.discovery.instruction_files,
            skipped=found.discovery.skipped,
            markers=extraction.unattached_markers,
            conflicts=extraction.conflicts,
            conflicts_incomplete=extraction.conflicts_dropped,
            python_files_found=bool(found.discovery.py_files),
            notes=(*found.discovery.notes, *policy.notes, *_notes(history)),
            errors=self.context.internal_errors,
        )
        self._publish(assembled, head_sha=head_sha or "")
        return AnalysisOutcome(
            fail_on=policy.effective_fail_on,
            # Scan verdicts never fail a run (the same rule as head-only); an internal error
            # still exits 3, because exit_code() reads internal_error before head_only.
            head_only=True,
            new_stale_met=assembled.result.counts.new_stale > 0,
            any_stale_met=assembled.result.counts.stale > 0,
            internal_error=bool(assembled.result.internal_errors),
        )

    def _scan_history(
        self,
        window_end: datetime | None,
        policy: Policy,
        found: object,
        analysis: Analysis,
        phase: object,
    ) -> HistoryResult | None:
        """C8 for a working tree: the scan files and their tracked state (I-14)."""
        from conventiondrift.discover.scan import ScanDiscovery
        from conventiondrift.history import GitHistory

        if not isinstance(found, ScanDiscovery):
            raise AssertionError("discover_worktree must produce a ScanDiscovery")
        window = window_for(window_end, policy.history_days, reason=None)
        try:
            return (self.components.history or GitHistory()).recent(
                self.git,
                window,
                {"head": _site_lines(analysis)},
                scan_files=found.discovery.py_files,
                scan_tracked=found.scan_tracked,
            )
        except ComponentError as exc:
            self.context.internal_errors += (internal_error(exc),)
            return None

    def _record_checker_failures(self, *analyses: Analysis) -> None:
        """A failed checker is an internal error, so a gating run cannot pass on partial data."""
        for analysis in analyses:
            for exc in analysis.errors():
                error = internal_error(exc)
                # The same checker fails on both sides in compare mode; report it once.
                if error not in self.context.internal_errors:
                    self.context.internal_errors += (error,)

    def _history(
        self,
        window_end: datetime,
        policy: Policy,
        sites: Mapping[Side, Mapping[str, frozenset[int]]],
        *,
        tips: Mapping[Side, str],
    ) -> HistoryResult | None:
        """C8 over the sides that exist; a failure is reported and never becomes a verdict."""
        from conventiondrift.history import GitHistory

        window = window_for(window_end, policy.history_days)
        try:
            return (self.components.history or GitHistory()).recent(
                self.git, window, sites, tips=tips
            )
        except ComponentError as exc:
            self.context.internal_errors += (internal_error(exc),)
            return None

    def _publish(self, assembled: Assembled, *, head_sha: str) -> None:
        publish(
            assembled,
            env=self.env,
            repo=self.env.get("GITHUB_REPOSITORY", ""),
            pr_number=_pr_number(self.env),
            run_head_sha=head_sha,
            sarif_commit_sha=self.env.get("GITHUB_SHA", head_sha),
            sarif_ref=self.env.get("GITHUB_REF", ""),
            components=self.components,
        )


def _git_reader(components: Components, repo_root: Path) -> GitReaderProtocol:
    from conventiondrift.gitread import GitReader

    if components.git_reader is not None:
        return components.git_reader(repo_root)
    return GitReader(repo_root)


def _revisions(
    argv: list[str], env: Mapping[str, str], *, entry: Literal["action", "cli"]
) -> tuple[str | None, str | None]:
    """The base and head revisions this run asks git to resolve.

    Action mode reads only what the runner proves (I-5); the explicit-revision CLI syntax is
    T-031's, so a CLI run uses ``HEAD`` against the environment's base when present.
    """
    if entry == "action":
        return env.get("GITHUB_BASE_SHA"), env.get("GITHUB_HEAD_SHA") or "HEAD"
    base = argv[1] if len(argv) > 1 else None
    head = argv[2] if len(argv) > 2 else "HEAD"
    return base, head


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


def _recent_lines(history: HistoryResult | None, side: Side) -> list[tuple[str, int]] | None:
    """The dated lines C9 reads for one side; ``None`` is "recent unavailable" (I-13)."""
    if history is None or not history.available:
        # An unavailable window is a modelled state (I-14): never report "no recent sites".
        return None
    return sorted((path, line) for (dated_side, path, line) in history.recent if dated_side == side)


def _notes(history: HistoryResult | None) -> tuple[str, ...]:
    return () if history is None else history.notes


def _policy_side(config: object, found: object) -> PolicySide:
    """The ``PolicySide`` for a working-tree scan (both arguments are validated by callers)."""
    from conventiondrift.discover.scan import ScanDiscovery
    from conventiondrift.policy import PolicySide
    from conventiondrift.policy.config import SideConfig

    if not isinstance(found, ScanDiscovery):
        raise AssertionError("discover_worktree must produce a ScanDiscovery")
    if config is not None and not isinstance(config, SideConfig):
        raise AssertionError("config must be a SideConfig or None")
    return PolicySide(
        config=config,
        instruction_files={f.path: f.data for f in found.discovery.instruction_files},
    )
