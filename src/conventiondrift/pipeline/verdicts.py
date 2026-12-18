"""S3: per-rule side results with scope/option filtering, then C10's comparison."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from conventiondrift.checkers.pool import Analysis
from conventiondrift.compare import RuleSide, compare
from conventiondrift.components import Checker
from conventiondrift.errors import ComponentError
from conventiondrift.model import ConflictIndex, Policy, Rule, RuleResult, SideResult, Site
from conventiondrift.verdicts import _group_recent, side_result

__all__ = ["compare_sides", "rule_sites", "side_results"]


def _filter_scope(sites: tuple[Site, ...], scope_dir: str) -> tuple[Site, ...]:
    if not scope_dir:
        return sites
    prefix = f"{scope_dir}/"
    return tuple(site for site in sites if site.file.startswith(prefix))


def rule_sites(rule: Rule, analysis: Analysis) -> tuple[Site, ...]:
    """The checker's sites that fall inside the rule's scope directory.

    C9 counts every site it is given, so the scope filter is the caller's job (I-13): a rule
    scoped to ``src`` must never be judged by a site under ``tests``.
    """
    if rule.checker is None:
        return ()
    return _filter_scope(analysis.sites(rule.checker), rule.scope_dir)


def side_results(
    rules: Iterable[Rule],
    analysis: Analysis,
    policy: Policy,
    checkers: Mapping[str, Checker],
    *,
    recent_lines: Iterable[tuple[str, int]] | None = None,
) -> tuple[RuleSide, ...]:
    """One ``(Rule, SideResult)`` per rule, with the checker's options applied per side."""
    cached_recent = frozenset(recent_lines) if recent_lines is not None else None
    recent_index = _group_recent(cached_recent) if cached_recent is not None else None
    sites_by_checker: dict[str, tuple[Site, ...]] = {}
    result_cache: dict[tuple[object, ...], SideResult] = {}
    out: list[RuleSide] = []
    for rule in rules:
        # I-13: a disabled rule is dropped before C9 — it gets no verdict, so it can never gate.
        if rule.disabled:
            continue
        # Options are the checker's own (I-10); CheckerPolicy carries only enabled/script_paths,
        # which analysis already applied. S3 must not re-filter by them (double-apply).
        checker = checkers.get(rule.checker) if rule.checker is not None else None
        options = frozenset(checker.options) if checker is not None else frozenset()
        if rule.checker is None:
            scoped_sites: tuple[Site, ...] = ()
        else:
            checker_sites = sites_by_checker.get(rule.checker)
            if checker_sites is None:
                checker_sites = analysis.sites(rule.checker)
                sites_by_checker[rule.checker] = checker_sites
            scoped_sites = _filter_scope(checker_sites, rule.scope_dir)
        cache_key = (rule.checker, rule.match, rule.scope_dir)
        cached_verdict = result_cache.get(cache_key)
        if cached_verdict is not None:
            verdict = cached_verdict
        else:
            try:
                verdict = side_result(
                    rule,
                    scoped_sites,
                    options=options,
                    recent_lines=cached_recent,
                    thresholds=policy.thresholds,
                    _sites_sorted=True,
                    _recent_by_file=recent_index,
                )
            except ValueError as exc:
                # decide() raises for impossible thresholds or inconsistent counts. That is a
                # component failure, never a verdict (T-028), so it stops the run here and is
                # reported as ComponentError("verdicts"); the rule id is safe to name because it is
                # a path plus a line, never rule text or file contents (AC-N4.2).
                raise ComponentError(
                    "verdicts", f"verdict calculation failed for {rule.id}"
                ) from exc
            result_cache[cache_key] = verdict
        out.append((rule, verdict))
    return tuple(out)


def compare_sides(
    base: Sequence[RuleSide] | None,
    head: Sequence[RuleSide],
    changed_files: Sequence[tuple[str, str | None, str]],
    *,
    base_conflicts: ConflictIndex | None = None,
    head_conflicts: ConflictIndex | None = None,
    excluded_paths: Iterable[str] = (),
) -> tuple[RuleResult, ...]:
    """C10 over the two sides; ``base=None`` in head-only and scan modes.

    ``base_conflicts``/``head_conflicts`` are C6's indexes for each side. Without them every
    rule reports no conflicts, which reads as "checked and clean" when C6 simply never ran.
    ``excluded_paths`` are base instruction paths the head policy excludes but did not delete.
    """
    return compare(
        base,
        head,
        changed_files,
        base_conflicts=base_conflicts,
        head_conflicts=head_conflicts,
        excluded_paths=excluded_paths,
    )
