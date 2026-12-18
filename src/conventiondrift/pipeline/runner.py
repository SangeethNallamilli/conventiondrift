"""S0-S5 wiring into ``core.run`` (T-028): compare and head-only are wired; scan is next."""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from operator import attrgetter
from pathlib import Path
from typing import Literal, cast

from conventiondrift.checkers.pool import Analysis
from conventiondrift.compare import rename_map
from conventiondrift.components import Components, GitReaderProtocol
from conventiondrift.core import (
    AnalysisOutcome,
    RefusedTriggerOutcome,
    RunContext,
    RunOutcome,
    UsageErrorOutcome,
    internal_error,
)
from conventiondrift.discover import Discovery
from conventiondrift.errors import ComponentError, FileSkipped, UnresolvableRevision
from conventiondrift.model import HistoryResult, Policy, Side, SkippedFile
from conventiondrift.pipeline.args import ParsedArgs
from conventiondrift.pipeline.assemble import Assembled, assemble
from conventiondrift.pipeline.builders import window_for
from conventiondrift.pipeline.publish import publish
from conventiondrift.pipeline.resolve import resolve_mode
from conventiondrift.pipeline.sides import read_base, read_head
from conventiondrift.pipeline.stats import (
    CountingGit,
    RunStats,
    add_stage,
    mark,
    stage_or_null,
)
from conventiondrift.pipeline.verdicts import compare_sides, side_results
from conventiondrift.policy import Inputs, PolicySide
from conventiondrift.policy.validate import checked_config_path

__all__ = ["pipeline_run"]

# ---------------------------------------------------------------------------
# DEMO ONLY - DO NOT MERGE.
# T-N2.3 / CON-60 deliberate production slowdown for the standing AC-N2.3
# benchmark-regression demo (T-037 / CON-63, Release/DevOps). It exists only on
# the t-n2.3/benchmark-slowdown branch and must never be merged.
#
# A compare run adds a fixed wall-clock delay per discovered head Python file.
# On the seeded benchmarks this is 10,000 files for B10k (about +50 s on the
# roughly 84 s pre-optimization main baseline, ~1.6x) and 500 files for B500
# (about +2.5 s on the roughly 4.6-7.7 s main baseline, ~1.3-1.5x), so the
# AC-N2.3 median regression gate rejects the branch (>1.20x). Findings, sites,
# stage budgets and counters are unchanged; this is not a parser/checker bug.
_DEMO_ONLY_DO_NOT_MERGE_SLOWDOWN_PER_FILE_S = 0.005

#: The Action trigger this run refuses (I-4 exit 4).
REFUSED_EVENT = "pull_request_target"


class _BlobCache:
    """Per-run cache of small git blobs, keyed by object id.

    The compare pipeline discovers the base and head trees separately. Most blobs are
    identical between them, so without a cache every unchanged file crosses the
    ``cat-file --batch`` pipe twice. Cached values are the exact bytes ``GitReader.blob``
    returned; the size limit is still enforced for every caller, and calls are not counted
    as git calls when served from memory.
    """

    _MAX_CACHED_BYTES = 1_048_576

    def __init__(self, inner: GitReaderProtocol) -> None:
        self._inner = inner
        self._blobs: dict[str, bytes] = {}

    def blob(self, oid: str, max_bytes: int) -> bytes:
        if max_bytes < 0:
            return self._inner.blob(oid, max_bytes)
        cached = self._blobs.get(oid)
        if cached is not None:
            if len(cached) > max_bytes:
                raise FileSkipped("size limit")
            return cached
        data = self._inner.blob(oid, max_bytes)
        if len(data) <= self._MAX_CACHED_BYTES:
            self._blobs[oid] = data
        return data

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)


def _report_skipped(discovery: Discovery, analysis: Analysis) -> tuple[SkippedFile, ...]:
    """Every file the report lists under "Skipped files", one entry per path (AC-E.14/F3.13).

    Discovery drops a file before analysis (not decodable, binary, generated, walk limit),
    so such a path never reaches the parser. Analysis adds the files the parser skipped
    (syntax error, cap exceeded), which the report used to omit. If both stages name one
    path anyway, discovery's reason wins: that is why the file was never parsed. The
    report itself sorts by ``(path, reason)`` and the list stays stable.
    """
    merged: dict[str, SkippedFile] = {}
    for item in (*discovery.skipped, *analysis.skipped):
        merged.setdefault(item.path, item)
    return tuple(merged.values())


def _base_skipped_note(
    base_discovery: Discovery,
    base_analysis: Analysis,
    reported: Sequence[SkippedFile],
) -> str | None:
    """Name base-side parse skips the head report does not already list (CON-83).

    "Skipped files" describes the analyzed head tree, as AC-E.14 requires. A file the
    base could not parse (syntax error, parser cap exceeded, or undecodable bytes) is
    therefore not added there: ``SkippedFile`` has no side field (I-11), so it would read
    as a skip in the head tree. It still lowers the base counts, so the compare report
    gets this note when base discovery or analysis skipped such a path and the head report
    did not already name it. Undecodable Python files are skipped earlier in discovery
    with reason ``not decodable``; include only that discovery reason alongside analysis
    skips, deduplicated by path. Paths already listed from the head need no note. The
    note lists paths in repo UTF-8 byte order (A-5), like discovery.
    """
    listed = {item.path for item in reported}
    base_paths = {
        item.path for item in base_discovery.skipped if item.reason == "not decodable"
    } | {item.path for item in base_analysis.skipped}
    paths = sorted(
        base_paths - listed,
        key=lambda path: path.encode("utf-8", "surrogateescape"),
    )
    if not paths:
        return None
    noun = "file" if len(paths) == 1 else "files"
    return (
        f"Base-side analysis skipped {len(paths)} {noun} it could not parse "
        f"({', '.join(paths)}); before counts may be incomplete."
    )


def pipeline_run(
    argv: list[str],
    env: Mapping[str, str],
    *,
    entry: Literal["action", "cli"],
    components: Components,
    context: RunContext,
    parsed_cli: ParsedArgs | None = None,
    _return_result: bool = False,
) -> RunOutcome | tuple[RunOutcome, Assembled]:
    """Sequence the stages, using only ``Components`` seams.

    ``entry`` is the caller's, never inferred from ``env`` (I-2). The facts the resolver needs
    come from the git reader, so mode selection and the head-only reason stay the resolver's
    decision, and the runner only obeys it.

    When ``entry == "cli"`` and ``parsed_cli`` is provided, the pipeline reads
    the parsed arguments once (``repo`` from the dataclass, not re-scanning argv)
    and uses ``--repo`` to drive the analysis instead of ``GITHUB_WORKSPACE``.
    """
    if entry == "action" and env.get("GITHUB_EVENT_NAME") == REFUSED_EVENT:
        return RefusedTriggerOutcome()
    # The requested fail-on is recorded before anything can fail: an internal error anywhere
    # later must still gate as the input asked (I-4, D-PM-32), never fail open as "none".
    context.explicit_fail_on = _inputs(env, parsed_cli).fail_on
    if entry == "cli" and parsed_cli is not None:
        if parsed_cli.repo is None:
            # Only a local command (suggest-precedence) parses without --repo, and cli.py
            # answers it before the pipeline exists; a pipeline run without one fails
            # closed rather than analysing whatever directory it was started in (I-4).
            return UsageErrorOutcome(
                message="the argument is missing: --repo must be specified",
                command=parsed_cli.command,
            )
        repo_root = Path(parsed_cli.repo)
    else:
        repo_root = Path(env.get("GITHUB_WORKSPACE") or ".")
    owned = components.git_reader is None
    git = _git_reader(components, repo_root)
    stats = RunStats() if parsed_cli is not None and parsed_cli.stats_out else None
    if stats is not None:
        git = cast("GitReaderProtocol", CountingGit(git, stats.counters))
    git = cast("GitReaderProtocol", _BlobCache(git))
    try:
        base_rev, head_rev = _revisions(argv, env, parsed_cli=parsed_cli, entry=entry)
        command = parsed_cli.command if parsed_cli is not None else None
        if head_rev is None:
            return UsageErrorOutcome(
                message="the argument is missing: --head must be specified", command=command
            )
        facts = _Facts.read(git, base_rev, head_rev)
        analyzed_pr_head = facts.head_sha is not None
        if entry == "action" and facts.shallow and facts.head_sha is None:
            # AC-F4.11 / CON-92: `actions/checkout` with fetch-depth 1 may leave only the
            # merge commit (refs/pull/N/merge), so the event's PR head is absent. The Action
            # analyses the checked-out commit and says so; an explicit CLI revision that does
            # not resolve still fails closed below, and the fallback never widens past the
            # Action path.
            try:
                checkout_head = git.resolve("HEAD")
            except UnresolvableRevision:
                pass
            else:
                facts = replace(facts, head_sha=checkout_head)
                analyzed_pr_head = False
        resolved = resolve_mode(
            argv=argv,
            entry=entry,
            base=facts.base_sha,
            head=facts.head_sha,
            pr_head_present=analyzed_pr_head,
            base_available=facts.base_sha is not None,
            shallow=facts.shallow,
            missing_object=facts.missing,
            merge_base=facts.merge_base,
            # Provenance: a revision the user typed (CLI) must fail closed (exit 2) when it
            # does not resolve; an environment-supplied one is the shallow-cloud head-only case.
            explicit_revs=entry == "cli" and base_rev is not None,
        )
        if resolved.usage_error:
            return UsageErrorOutcome(
                message="an explicitly specified revision did not resolve in a non-shallow clone",
                command=command,
            )
        if resolved.mode == "scan":
            result = _Run(
                git=git,
                components=components,
                env=env,
                context=context,
                repo_root=str(repo_root),
                _parsed_cli=parsed_cli,
                stats=stats,
            ).scan(head_sha=facts.head_sha, _return_result=_return_result)
            _finish_stats(stats, parsed_cli, result)
            if _return_result and isinstance(result, tuple):
                return result
            return result
        run = _Run(
            git=git,
            components=components,
            env=env,
            context=context,
            repo_root=str(repo_root),
            _parsed_cli=parsed_cli,
            stats=stats,
        )
        if resolved.mode == "head-only":
            result = run.head_only(
                head_sha=facts.head_sha,
                reason=resolved.head_only_reason or "no merge base",
                analyzed_pr_head=resolved.analyzed_pr_head,
                _return_result=_return_result,
            )
            _finish_stats(stats, parsed_cli, result)
            if _return_result and isinstance(result, tuple):
                return result
            return result
        if facts.base_sha is None or facts.head_sha is None or facts.merge_base is None:
            # The resolver cannot say "compare" without both revisions and their merge base;
            # this is a contract guard, not a reachable state.
            raise AssertionError("compare mode needs both revisions and a merge base")
        result = run.compare(
            base_sha=facts.merge_base,
            base_tip_sha=facts.base_sha,
            head_sha=facts.head_sha,
            _return_result=_return_result,
        )
        _finish_stats(stats, parsed_cli, result)
        if _return_result and isinstance(result, tuple):
            return result
        return result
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
    _parsed_cli: ParsedArgs | None = None
    stats: RunStats | None = None

    def _command(self) -> str | None:
        """The subcommand this run was invoked with (``None`` for an Action run)."""
        return self._parsed_cli.command if self._parsed_cli is not None else None

    def _count_analysis(self, *analyses: object) -> None:
        """Add one side's C7 counters to I-12 (the stage timings come from ``read_head``)."""
        stats = self.stats
        if stats is None:
            return
        parsed = [int(getattr(a, "files_parsed", 0)) for a in analyses]
        nodes = [int(getattr(a, "ast_nodes", 0)) for a in analyses]
        workers = [int(getattr(a, "workers", 0)) for a in analyses]
        stats.counters.files_parsed = sum(parsed)
        stats.counters.ast_nodes = sum(nodes)
        stats.counters.workers = max(workers, default=0)

    def _config_path(self, *, from_worktree: bool = False) -> tuple[str | None, list[str]]:
        """Resolve the ``--config`` path once and collect any notes.

        Returns (path, notes) where:
        - ``path`` is the I-5 default name when no ``--config`` was given, the
          resolved name when one was, or ``None`` when the chosen path is
          outside the repository — then no config file is read at all and the
          built-in defaults apply, as the note says (AC-N3.8)
        - ``notes`` lists any rejection/validation notes for the policy.

        ``from_worktree`` is set by scan mode, the one mode that opens the config
        from the working tree: the path is then containment-checked with its
        symlinks followed, so a link inside the repository cannot read a file
        outside it (AC-N3.8, R2.1). Compare and head-only read the config blob
        from the git tree, where a committed link is content, not a path
        (AC-N3.9), so they keep the lexical check alone.
        """
        # ``Inputs.config`` is the single source: ``_inputs`` reads ``INPUT_CONFIG``
        # for an Action run and the parsed flag for the CLI, and ``build_policy``
        # consumes the same value. There is no second env read here.
        inputs = _inputs(self.env, self._parsed_cli)
        path, note = checked_config_path(
            inputs.config, repo_root=self.repo_root if from_worktree else None
        )
        notes: list[str] = []
        if note is not None:
            notes.append(note)
        return path, notes

    def compare(
        self,
        *,
        base_sha: str,
        base_tip_sha: str,
        head_sha: str,
        _return_result: bool = False,
    ) -> RunOutcome | tuple[RunOutcome, Assembled]:
        from conventiondrift.checkers import registry
        from conventiondrift.rules.mapping import RuleExtractor

        checkers = dict(self.components.checkers or registry())
        extractor = self.components.extractor or RuleExtractor()
        if self.stats is not None:
            self.stats.startup()
        config_name, config_notes = self._config_path()
        base = read_base(
            git=self.git,
            sha=base_sha,
            checkers=checkers,
            repo_root=self.repo_root,
            config_name=config_name,
            stats=self.stats,
            policy_sha=base_tip_sha,
            defer_analysis=True,
        )
        self.context.base_fail_on = base.config.fail_on if base.config is not None else None
        self.context.config_known_present = base.phase.base_config_known
        # One ChangedFile list, one rename map: read_head uses it to name a moved
        # instruction file by its head path, and compare_sides gets the same list.
        changes = self.git.changed_files(base_sha, head_sha)
        head = read_head(
            git=self.git,
            sha=head_sha,
            mode="compare",
            inputs=_inputs(self.env, self._parsed_cli),
            config_name=config_name,
            checkers=checkers,
            extractor=extractor,
            base=base,
            repo_root=self.repo_root,
            renames=rename_map(changes),
            stats=self.stats,
        )
        if head.base is not None:
            base = head.base
        self._count_analysis(base.analysis, head.analysis)
        if head.base_extraction is None:  # compare mode always extracts the base rules
            raise AssertionError("compare mode must carry the base extraction")
        self._record_checker_failures(base.analysis, head.analysis)
        # DEMO ONLY - DO NOT MERGE: deliberate production slowdown for AC-N2.3.
        time.sleep(_DEMO_ONLY_DO_NOT_MERGE_SLOWDOWN_PER_FILE_S * len(head.discovery.py_files))
        window_end = self.git.commit_date(head_sha)
        history_started = mark(self.stats)
        history = self._history(
            window_end,
            head.policy,
            {"base": _site_lines(base.analysis), "head": _site_lines(head.analysis)},
            tips={"base": base_sha, "head": head_sha},
        )
        add_stage(self.stats, "history", history_started)
        if self.stats is not None:
            self.stats.counters.changed_files = len(changes)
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
            changes,
            base_conflicts=head.base_extraction.conflict_lookup,
            head_conflicts=head.extraction.conflict_lookup,
            excluded_paths=head.excluded_base_paths,
        )
        report_started = mark(self.stats)
        reported_skipped = _report_skipped(head.discovery, head.analysis)
        base_note = _base_skipped_note(base.discovery, base.analysis, reported_skipped)
        assembled = assemble(
            mode="compare",
            head_sha=head_sha,
            base_sha=base_sha,
            head_only_reason=None,
            head_kind="pr_head",
            read_only_reason=_read_only_reason(self.env),
            window_end=window_end,
            policy=head.policy,
            rule_results=rows,
            instruction_files=head.discovery.instruction_files,
            recognized_rule_files=tuple(
                sorted(
                    {rule.file for rule in (*head.base_extraction.rules, *head.extraction.rules)}
                )
            ),
            skipped=reported_skipped,
            markers=head.extraction.unattached_markers,
            conflicts=head.extraction.conflicts,
            conflicts_incomplete=head.extraction.conflicts_dropped,
            python_files_found=bool(head.discovery.py_files),
            notes=(
                *head.discovery.notes,
                *config_notes,
                *head.policy.notes,
                *_notes(history),
                *((base_note,) if base_note is not None else ()),
            ),
            errors=self.context.internal_errors,
        )
        publish_result = self._publish(assembled, head_sha=head_sha)
        add_stage(self.stats, "report", report_started)
        if isinstance(publish_result, UsageErrorOutcome):
            return publish_result
        outcome = AnalysisOutcome(
            fail_on=head.policy.effective_fail_on,
            head_only=False,
            new_stale_met=assembled.result.counts.new_stale > 0,
            any_stale_met=assembled.result.counts.stale > 0,
            internal_error=bool(assembled.result.internal_errors),
        )
        if _return_result:
            return (outcome, assembled)
        return outcome

    def head_only(
        self,
        *,
        head_sha: str | None,
        reason: Literal["shallow clone", "missing object", "no merge base"],
        analyzed_pr_head: bool,
        _return_result: bool = False,
    ) -> RunOutcome | tuple[RunOutcome, Assembled]:
        """The head side alone: a summary only, never a comment, and never a failing verdict."""
        from conventiondrift.checkers import registry
        from conventiondrift.rules.mapping import RuleExtractor

        if head_sha is None:  # the head could not be resolved: nothing to analyse
            return UsageErrorOutcome(
                message="the head revision could not be resolved", command=self._command()
            )
        checkers = dict(self.components.checkers or registry())
        extractor = self.components.extractor or RuleExtractor()
        if self.stats is not None:
            self.stats.startup()
        config_name, config_notes = self._config_path()
        head = read_head(
            git=self.git,
            sha=head_sha,
            mode="head-only",
            inputs=_inputs(self.env, self._parsed_cli),
            config_name=config_name,
            checkers=checkers,
            extractor=extractor,
            base=None,
            repo_root=self.repo_root,
            stats=self.stats,
        )
        self._record_checker_failures(head.analysis)
        self._count_analysis(head.analysis)
        history_started = mark(self.stats)
        # AC-F4.11 / CON-92: head-only never computes recent adherence. A shallow clone's
        # single checked-out commit cannot date the PR's lines, so every rule reports it
        # unavailable and the verdict uses overall adherence only.
        add_stage(self.stats, "history", history_started)
        rows = compare_sides(
            None,
            side_results(
                head.extraction.rules,
                head.analysis,
                head.policy,
                checkers,
                recent_lines=None,
            ),
            (),
            head_conflicts=head.extraction.conflict_lookup,
        )
        report_started = mark(self.stats)
        assembled = assemble(
            mode="head-only",
            head_sha=head_sha,
            base_sha=None,
            head_only_reason=reason,
            head_kind="pr_head" if analyzed_pr_head else "checkout",
            read_only_reason=_read_only_reason(self.env),
            window_end=None,
            policy=head.policy,
            rule_results=rows,
            instruction_files=head.discovery.instruction_files,
            recognized_rule_files=tuple(sorted({rule.file for rule in head.extraction.rules})),
            skipped=_report_skipped(head.discovery, head.analysis),
            markers=head.extraction.unattached_markers,
            conflicts=head.extraction.conflicts,
            conflicts_incomplete=head.extraction.conflicts_dropped,
            python_files_found=bool(head.discovery.py_files),
            notes=(*head.discovery.notes, *config_notes, *head.policy.notes),
            errors=self.context.internal_errors,
        )
        publish_result = self._publish(assembled, head_sha=head_sha)
        add_stage(self.stats, "report", report_started)
        if isinstance(publish_result, UsageErrorOutcome):
            return publish_result
        outcome = AnalysisOutcome(
            fail_on=head.policy.effective_fail_on,
            head_only=True,
            new_stale_met=assembled.result.counts.new_stale > 0,
            any_stale_met=assembled.result.counts.stale > 0,
            internal_error=bool(assembled.result.internal_errors),
        )
        if _return_result:
            return (outcome, assembled)
        return outcome

    def scan(
        self, *, head_sha: str | None, _return_result: bool = False
    ) -> RunOutcome | tuple[RunOutcome, Assembled]:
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

        inputs = _inputs(self.env, self._parsed_cli)
        checkers = dict(self.components.checkers or registry())
        extractor = self.components.extractor or RuleExtractor()
        if self.stats is not None:
            self.stats.startup()
        phase = base_phase_done(config_known=False)
        config_name, scan_config_notes = self._config_path(from_worktree=True)
        config_path = Path(self.repo_root) / config_name if config_name else None
        config = (
            parse_side_config(config_path.read_bytes())
            if config_path and config_path.is_file()
            else None
        )
        # The working tree is walked with the same scope the policy will describe (I-5, I-6):
        # user excludes, `paths`, the size limit and this tree's own config excludes.
        excludes, paths, max_bytes = scope_for(inputs, config, DEFAULT_EXCLUDES, None, None)
        git = self.git if head_sha is not None else None
        with stage_or_null(self.stats, "discover"):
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
        # CON-76: the provisional scope above and the policy here come from the same inputs,
        # config and defaults through the same normalisation, so they cannot diverge in scan
        # mode. Unlike compare mode under a gating ``--fail-on``, where the policy is read from
        # the base side while the head walk used the head config, scan mode has one side, so
        # there is no second walk and no second build_policy.
        enabled = enabled_checkers(checkers, policy)
        extraction = extractor.extract(found.discovery.instruction_files, policy, enabled)
        with stage_or_null(self.stats, "head-analyze"):
            analysis = analyze(
                found.discovery.py_files,
                checkers=enabled,
                is_script=is_script(policy),
                entry_points=found.discovery.entry_points,
                manifests=found.discovery.manifest_files,
                repo_root=self.repo_root,
            )
        self._record_checker_failures(analysis)
        self._count_analysis(analysis)
        if self.stats is not None:
            # C4's four walk counters, then C8's three bounds below; nothing is compared in
            # scan mode, so there are no changed files.
            self.stats.counters.changed_files = 0
            self.stats.counters.scan_walk_entries = int(found.stats["scan_walk_entries"])
            self.stats.counters.scan_walk_skipped = int(found.stats["scan_walk_skipped"])
            self.stats.counters.gitignore_patterns_loaded = int(
                found.stats["gitignore_patterns_loaded"]
            )
            self.stats.counters.gitignore_patterns_skipped = int(
                found.stats["gitignore_patterns_skipped"]
            )
        window_end = self.git.commit_date(head_sha) if head_sha is not None else None
        history_started = mark(self.stats)
        history = self._scan_history(window_end, policy, found, analysis, phase)
        add_stage(self.stats, "history", history_started)
        if self.stats is not None:
            # C8's three bounds: real, and 0 when C8 itself failed (no history to bound).
            bounds: Mapping[str, int] = history.stats if history is not None else {}
            self.stats.counters.scan_all_recent_line_limit = int(
                bounds.get("scan_all_recent_line_limit") or 0
            )
            self.stats.counters.scan_all_recent_diff_budget = int(
                bounds.get("scan_all_recent_diff_budget") or 0
            )
            self.stats.counters.scan_diff_work = int(bounds.get("scan_diff_work") or 0)
        report_started = mark(self.stats)
        assembled = assemble(
            mode="scan",
            head_sha=head_sha or "",
            base_sha=None,
            head_only_reason=None,
            read_only_reason=_read_only_reason(self.env),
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
            recognized_rule_files=tuple(sorted({rule.file for rule in extraction.rules})),
            skipped=_report_skipped(found.discovery, analysis),
            markers=extraction.unattached_markers,
            conflicts=extraction.conflicts,
            conflicts_incomplete=extraction.conflicts_dropped,
            python_files_found=bool(found.discovery.py_files),
            notes=(*found.discovery.notes, *scan_config_notes, *policy.notes, *_notes(history)),
            errors=self.context.internal_errors,
        )
        publish_result = self._publish(assembled, head_sha=head_sha or "")
        add_stage(self.stats, "report", report_started)
        if isinstance(publish_result, UsageErrorOutcome):
            return publish_result
        outcome = AnalysisOutcome(
            fail_on=policy.effective_fail_on,
            # Scan verdicts never fail a run (the same rule as head-only); an internal error
            # still exits 3, because exit_code() reads internal_error before head_only.
            head_only=True,
            new_stale_met=assembled.result.counts.new_stale > 0,
            any_stale_met=assembled.result.counts.stale > 0,
            internal_error=bool(assembled.result.internal_errors),
        )
        if _return_result:
            return (outcome, assembled)
        return outcome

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
                # Explicit scan mode: a manifest-only working tree has no Python files,
                # but its package-manager sites still date against the reader's HEAD.
                scan_mode=True,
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

    def _publish(self, assembled: Assembled, *, head_sha: str) -> RunOutcome | None:
        from pathlib import Path

        from conventiondrift.cli_sinks import CliSinks

        parsed = self._parsed_cli
        prev_comment_file = None
        if parsed is not None and parsed.previous_comment:
            prev_path = Path(parsed.previous_comment)
            if prev_path.is_file():
                prev_comment_file = str(prev_path)
            else:
                # --previous-comment with a non-existent path is a usage error.
                return UsageErrorOutcome(
                    message=(f"the --previous-comment path does not exist: {prev_path}"),
                    command=self._command(),
                )
        # Only a CLI run gets the CLI sink. An Action run must fall through to
        # ``publish()``'s own Action sink: an inert ``CliSinks()`` here would
        # silently drop the comment lookup, the comment, the SARIF upload, the
        # workflow outputs, the job summary and the annotations (I-9, AC-F5.2).
        sink = self.components.sinks or (CliSinks(parsed=parsed) if parsed is not None else None)
        publish(
            assembled,
            env=self.env,
            repo=self.env.get("GITHUB_REPOSITORY", ""),
            pr_number=_pr_number(self.env),
            run_head_sha=head_sha,
            sarif_commit_sha=self.env.get("GITHUB_SHA", head_sha),
            sarif_ref=self.env.get("GITHUB_REF", ""),
            components=self.components,
            sinks=sink,
            previous_comment_file=prev_comment_file,
        )
        return None


def _finish_stats(
    stats: RunStats | None,
    parsed_cli: ParsedArgs | None,
    outcome: RunOutcome | tuple[RunOutcome, Assembled],
) -> None:
    """Write ``--stats-out`` for a finished run, through the pipeline's own error path.

    I-4 (IC-I4.5) makes "a usage error writes no file" a contract, ``--stats-out`` included,
    so a ``UsageErrorOutcome`` from the run body writes nothing. An unwritable path is a
    component failure (``ComponentError("stats")``): ``core.run`` reports it like any other
    and the run never ends in a traceback.
    """
    if stats is None or parsed_cli is None or not parsed_cli.stats_out:
        return
    finished = outcome[0] if isinstance(outcome, tuple) else outcome
    if isinstance(finished, UsageErrorOutcome):
        return
    try:
        stats.write(parsed_cli.stats_out)
    except OSError as exc:
        raise ComponentError("stats", "the --stats-out file could not be written") from exc


def _read_only_reason(
    env: Mapping[str, str],
) -> Literal["fork", "dependabot", "unreadable"] | None:
    """The read-only reason the Action entry recorded, if any (AC-N3.6, AC-E.6, AC-E.24).

    One env key carries the decision across the entry boundary; only its two exact values
    are accepted, and anything else means "not read-only", so a stray value cannot silence
    the comment or the SARIF upload.
    """
    value = env.get("CONVENTIONDRIFT_READ_ONLY")
    if value == "fork":
        return "fork"
    if value == "dependabot":
        return "dependabot"
    if value == "unreadable":
        return "unreadable"
    return None


def _git_reader(components: Components, repo_root: Path) -> GitReaderProtocol:
    from conventiondrift.gitread import GitReader

    if components.git_reader is not None:
        return components.git_reader(repo_root)
    return GitReader(repo_root)


def _revisions(
    argv: list[str],
    env: Mapping[str, str],
    *,
    parsed_cli: ParsedArgs | None,
    entry: Literal["action", "cli"],
) -> tuple[str | None, str | None]:
    """The base and head revisions this run asks git to resolve.

    Action mode reads only what the runner proves (I-5); CLI mode reads from the
    already-parsed ``ParsedArgs`` so the pipeline never re-scans ``argv``.
    When ``parsed_cli`` is not provided, falls back to the env-based path
    (backward-compatible with tests that bypass CLI parsing).
    """
    if entry == "action":
        return env.get("GITHUB_BASE_SHA"), env.get("GITHUB_HEAD_SHA") or "HEAD"
    # CLI mode: use the pre-parsed dataclass, or fall back to env (backward compat).
    if parsed_cli is not None:
        base_rev: str | None = parsed_cli.base
        head_rev: str | None = parsed_cli.head
    else:
        return env.get("GITHUB_BASE_SHA"), env.get("GITHUB_HEAD_SHA") or "HEAD"
    # Scan mode: both absent → resolve head to "HEAD" (pipeline-level default).
    if head_rev is None:
        head_rev = "HEAD"
    return base_rev, head_rev


def _inputs(env: Mapping[str, str], parsed_cli: ParsedArgs | None = None) -> Inputs:
    if parsed_cli is not None:
        return Inputs(
            fail_on=parsed_cli.fail_on,
            comment=None,  # CLI: no event inputs
            sarif=None,
            history_days=(
                str(parsed_cli.history_days) if parsed_cli.history_days is not None else None
            ),
            paths=(env["INPUT_PATHS"],) if env.get("INPUT_PATHS") else None,
            exclude=tuple(parsed_cli.exclude) if parsed_cli.exclude else None,
            config=parsed_cli.config,
            previous_comment=parsed_cli.previous_comment,
        )
    return Inputs(
        fail_on=env.get("INPUT_FAIL_ON"),
        comment=env.get("INPUT_COMMENT"),
        sarif=env.get("INPUT_SARIF"),
        history_days=env.get("INPUT_HISTORY_DAYS"),
        paths=(env["INPUT_PATHS"],) if env.get("INPUT_PATHS") else None,
        exclude=(env["INPUT_EXCLUDE"],) if env.get("INPUT_EXCLUDE") else None,
        config=env.get("INPUT_CONFIG") or None,
    )


def _pr_number(env: Mapping[str, str]) -> int:
    raw = env.get("PR_NUMBER") or ""
    return int(raw) if raw.isdigit() else 0


def _site_lines(analysis: Analysis) -> dict[str, frozenset[int]]:
    """Every site line on one side, per file, in the shape C8 dates (I-14)."""
    lines: dict[str, set[int]] = {}
    line_of = attrgetter("line")
    for per_file in analysis.py_sites.values():
        for path, sites in per_file.items():
            if not sites:
                continue
            found = lines.get(path)
            if found is None:
                lines[path] = set(map(line_of, sites))
            else:
                found.update(map(line_of, sites))
    for sites in analysis.manifest_sites.values():
        for site in sites:
            found = lines.get(site.file)
            if found is None:
                lines[site.file] = {site.line}
            else:
                found.add(site.line)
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
