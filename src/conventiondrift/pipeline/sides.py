"""S1: the base side's material for a compare run (no policy yet - see the note)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from types import MappingProxyType

from conventiondrift.checkers.pool import (
    Analysis,
    analyze,
    context_changed_paths,
    incremental_base,
)
from conventiondrift.components import Checker, Extractor
from conventiondrift.core import BasePhaseDone
from conventiondrift.defaults import DEFAULT_EXCLUDES
from conventiondrift.discover import Discovery, TreeReader, discover_tree
from conventiondrift.discover.globmatch import GlobSet
from conventiondrift.discover.safefs import (
    WALK_MAX_DEPTH,
    has_hard_excluded_component,
    size_limit,
)
from conventiondrift.model import Extraction, Policy
from conventiondrift.pipeline.stats import RunStats, stage_or_null
from conventiondrift.policy import DEFAULT_CONFIG_PATH, Inputs, Mode, PolicySide, build_policy
from conventiondrift.policy.config import SideConfig
from conventiondrift.policy.validate import parse_side_config

__all__ = ["BaseSide", "HeadSide", "base_phase_done", "read_base", "read_head"]


def base_phase_done(*, config_known: bool) -> BasePhaseDone:
    """The single production construction site of the token (SR-015, D-PM-32).

    ``config_known`` is True only when a base-side config file was seen to exist; it is never
    inferred from head data or an input, so it can only close the gate.
    """
    return BasePhaseDone(base_config_known=config_known)


@dataclass(frozen=True, slots=True, kw_only=True)
class BaseSide:
    """What the base stage produces; policy and extraction wait for the head side.

    ``build_policy`` needs a head ``PolicySide``, and ``RuleExtractor.extract`` needs a policy,
    so neither can run here without inventing a provisional policy. The policy is built once in
    ``read_head``, and extraction follows it there.
    """

    phase: BasePhaseDone
    sha: str
    """The comparison base: the merge base of the PR head and the base-branch tip."""
    config: SideConfig | None
    """The gated policy's config, read from the base-branch tip (SPEC "Base / head")."""
    discovery: Discovery
    analysis: Analysis
    policy_instruction_files: Mapping[str, bytes] = field(default_factory=dict)
    """Instruction files as they are at the base-branch tip, for the gated policy's markers.

    Rule extraction and the before counts use ``discovery`` at the merge base; only the
    policy's ignore markers come from the tip, because a PR must not fall back to an older
    policy (SPEC "Base / head", D-PM-22, SC-2.39).
    """
    deferred_analysis: bool = False
    """True when ``read_base(..., defer_analysis=True)`` left ``analysis`` empty for
    ``read_head`` to build incrementally after the full head analysis."""


@dataclass(frozen=True, slots=True, kw_only=True)
class HeadSide:
    """The head material plus the one ``Policy`` the run uses."""

    policy: Policy
    discovery: Discovery
    extraction: Extraction
    analysis: Analysis
    base: BaseSide | None
    """The base material; ``None`` in head-only mode, where no base revision is read."""
    base_extraction: Extraction | None = None
    """The base side's rules, extracted here because extraction needs the one built policy.

    ``None`` outside compare mode. C10 must compare base rules with base sites: reusing the
    head extraction for the base side silently reports head rules against base counts.
    """
    excluded_base_paths: frozenset[str] = frozenset()
    """Base instruction paths that still exist at the head but the final head policy excludes.

    Only the three policy scope reasons are listed: exclude globs, a narrowed ``paths`` scope,
    and the size limit. Everything else keeps C10's ``removed`` fallback (honesty rule).
    """


def excluded_base_instruction_paths(
    git: TreeReader,
    sha: str,
    base_files: Mapping[str, bytes],
    discovery: Discovery,
    policy: Policy,
    renames: Mapping[str, str] | None = None,
) -> frozenset[str]:
    """Head-tree instruction paths the head policy excludes while the file still exists.

    ``base_files`` is the base side's instruction material at the comparison base. A path is
    returned only when the head tree still has it and the exclusion is one of the policy
    scope reasons. A deletion, a hard ``.git``/``node_modules`` exclusion, a walk-depth or
    cap skip, an unreadable entry, or any reason this check cannot prove falls back to
    ``removed`` instead of guessing.

    ``renames`` is the same old-path -> head-path map ``compare`` builds from the PR's
    changed files. A moved instruction file is looked up under its head name, so an
    excluded destination is excluded rather than reported as fixed; the returned set holds
    head paths, which is what ``compare(..., excluded_paths=...)`` matches.
    """
    rename = renames or {}
    kept = {f.path for f in discovery.instruction_files}
    skipped = {s.path: s.reason for s in discovery.skipped}
    tree = {entry[3]: entry for entry in git.tree(sha)}
    excludes = GlobSet(policy.excludes)
    limit = size_limit("instruction", policy.max_file_bytes)
    out: set[str] = set()
    for base_path in base_files:
        path = rename.get(base_path, base_path)
        if path in kept:
            continue
        entry = tree.get(path)
        if entry is None:
            continue  # deleted in the PR (or moved away): C10 says removed
        mode, _oid, size, _ = entry
        if mode not in ("100644", "100755") or size is None:
            continue  # symlink or special file: not a policy exclusion
        if has_hard_excluded_component(path) or path.count("/") > WALK_MAX_DEPTH:
            continue  # not one of the policy reasons the owner named
        reason = skipped.get(path)
        if reason is not None:
            if reason == "size limit":
                out.add(path)
            continue  # cap/walk/content/unreadable: fall back to removed
        if size > limit:
            out.add(path)
        elif policy.paths:
            out.add(path)  # narrowed paths scope: the file exists but was not named
        elif excludes.excludes(path):
            out.add(path)
    return frozenset(out)


def read_head(
    *,
    git: TreeReader,
    sha: str,
    mode: Mode,
    inputs: Inputs,
    checkers: Mapping[str, Checker],
    extractor: Extractor,
    base: BaseSide | None,
    repo_root: str,
    config_name: str | None = DEFAULT_CONFIG_PATH,
    excludes: Sequence[str] = DEFAULT_EXCLUDES,
    paths: Sequence[str] | None = None,
    max_file_bytes: int | None = None,
    renames: Mapping[str, str] | None = None,
    stats: RunStats | None = None,
) -> HeadSide:
    """Read the head side, build the policy exactly once, then extract and analyse.

    ``config_name`` has three states (I-5, AC-N3.8): the I-5 default when the caller
    does not choose a file, the chosen name, or ``None`` when that choice was rejected
    as outside the repository — then no config blob is read at all and the built-in
    defaults govern the run, exactly as the rejection note says.

    ``renames`` is the PR's old-path -> head-path map, so a base instruction file moved
    under an excluded head path is listed in ``excluded_base_paths`` by its head name.
    """
    entries = {entry[3]: entry for entry in git.tree(sha)}
    blob = entries.get(config_name) if config_name is not None else None
    data = git.blob(blob[1], max_file_bytes or 1_048_576) if blob is not None else None
    config = parse_side_config(data) if data is not None else None
    # I-13 SR-015: the phase token is the only proof head content may be read, and outside
    # compare mode nothing can have been read from a base tree, so it can only say "unknown".
    phase = base.phase if base is not None else base_phase_done(config_known=False)
    # The Action inputs and this side's config decide the scope C4 walks (I-5, I-6): user
    # excludes, `paths` and the size limit were being ignored, so an excluded file's sites
    # still counted and a `paths` input silently did nothing.
    scope_excludes, scope_paths, scope_max = scope_for(
        inputs, config, excludes, paths, max_file_bytes
    )
    with stage_or_null(stats, "discover"):
        discovery = discover_tree(
            phase, git, sha, excludes=scope_excludes, paths=scope_paths, max_file_bytes=scope_max
        )
    head_material = PolicySide(
        config=config, instruction_files={f.path: f.data for f in discovery.instruction_files}
    )
    base_material = (
        PolicySide(
            config=base.config,
            instruction_files=dict(base.policy_instruction_files),
        )
        if base is not None
        else None
    )
    # build_policy takes a base side in compare mode and only then (C5 check).
    policy = build_policy(
        mode, inputs, head=head_material, base=base_material if mode == "compare" else None
    )
    if (
        policy.excludes != scope_excludes
        or policy.paths not in (None, scope_paths)
        or policy.max_file_bytes != scope_max
    ):
        # The effective policy composes more than the provisional scope (a marker or a validated
        # value can add to it). Re-walk once with the policy's own values; the policy depends on
        # the instruction files, so rebuild it on the new discovery and stop there.
        with stage_or_null(stats, "discover"):
            discovery = discover_tree(
                phase,
                git,
                sha,
                excludes=policy.excludes,
                paths=policy.paths or scope_paths,
                max_file_bytes=policy.max_file_bytes,
            )
        head_material = PolicySide(
            config=config,
            instruction_files={f.path: f.data for f in discovery.instruction_files},
        )
        policy = build_policy(
            mode, inputs, head=head_material, base=base_material if mode == "compare" else None
        )
    # I-6/I-10: a checker the policy disables must not run at all, so its sites, its failures
    # and its rules cannot reach the report or the gate.
    enabled = enabled_checkers(checkers, policy)
    extraction = extractor.extract(discovery.instruction_files, policy, enabled)
    base_extraction = (
        extractor.extract(base.discovery.instruction_files, policy, enabled)
        if mode == "compare" and base is not None
        else None
    )
    analysis: Analysis | None = None
    if mode == "compare" and base is not None and base.deferred_analysis:
        # Full head parse under head-analyze (25 s budget), then changed base files only
        # under base-analyze (5 s budget): the inverse split exceeds both DESIGN §5 budgets.
        with stage_or_null(stats, "head-analyze"):
            analysis = analyze(
                discovery.py_files,
                checkers=enabled,
                is_script=is_script(policy),
                entry_points=discovery.entry_points,
                manifests=discovery.manifest_files,
                repo_root=repo_root,
            )
        rebuilt = _base_from_full_head(
            git=git,
            base=base,
            head_sha=sha,
            discovery=discovery,
            policy=policy,
            checkers=checkers,
            enabled=enabled,
            head_analysis=analysis,
            repo_root=repo_root,
            stats=stats,
        )
        if rebuilt is not None:
            base = rebuilt
        else:
            # Unchanged config is the common case; on a checker-set change, script-path
            # change or a base-side parse fault keep the legacy full-base path and its
            # exact failure/counter behaviour. This is rare and never the benchmark case.
            with stage_or_null(stats, "base-analyze"):
                full_base_analysis = analyze(
                    base.discovery.py_files,
                    checkers=enabled_from_config(checkers, base.config),
                    is_script=is_script_from_config(base.config),
                    entry_points=base.discovery.entry_points,
                    manifests=base.discovery.manifest_files,
                    repo_root=repo_root,
                )
            base = replace(base, analysis=full_base_analysis, deferred_analysis=False)
            analysis = None
    # Compare-mode incremental head analysis: reuse unchanged base files whenever the
    # changed set is known, base has no failed checkers, every enabled head checker was
    # analyzed in base, and logging script-paths match base. Fall back to full head
    # analysis otherwise.
    if analysis is None and mode == "compare" and base is not None and not base.analysis.failed:
        base_checker_set = (
            frozenset(base.analysis.py_sites)
            | frozenset(base.analysis.manifest_sites)
            | frozenset(base.analysis.failed)
        )
        enabled_ids = frozenset(enabled)
        if enabled_ids <= base_checker_set and _script_paths_from_policy(
            policy
        ) == _script_paths_from_config(base.config):
            changed = _changed_head_paths(git, base.sha, sha)
            if changed is not None:
                flips = context_changed_paths(
                    (f.path for f in discovery.py_files),
                    discovery.entry_points,
                    base.discovery.entry_points,
                )
                base_paths = frozenset(f.path for f in base.discovery.py_files)
                head_paths = frozenset(f.path for f in discovery.py_files)
                reanalyze = (head_paths & (changed | flips)) | (head_paths - base_paths)
                drop_from_base = reanalyze | (base_paths - head_paths)
                if (
                    not reanalyze
                    and not drop_from_base
                    and discovery.manifest_files == base.discovery.manifest_files
                ):
                    analysis = base.analysis
                else:
                    base_for_merge = base.analysis
                    if enabled_ids < base_checker_set:
                        base_for_merge = Analysis(
                            py_sites=MappingProxyType(
                                {
                                    cid: files
                                    for cid, files in base.analysis.py_sites.items()
                                    if cid in enabled_ids
                                }
                            ),
                            manifest_sites=MappingProxyType(
                                {
                                    cid: sites
                                    for cid, sites in base.analysis.manifest_sites.items()
                                    if cid in enabled_ids
                                }
                            ),
                            skipped=base.analysis.skipped,
                            failed=tuple(cid for cid in base.analysis.failed if cid in enabled_ids),
                            files_parsed=base.analysis.files_parsed,
                            ast_nodes=base.analysis.ast_nodes,
                            workers=base.analysis.workers,
                        )
                    with stage_or_null(stats, "head-analyze"):
                        head_changed = analyze(
                            [f for f in discovery.py_files if f.path in reanalyze],
                            checkers=enabled,
                            is_script=is_script(policy),
                            entry_points=discovery.entry_points,
                            manifests=discovery.manifest_files,
                            repo_root=repo_root,
                        )
                    analysis = incremental_base(base_for_merge, head_changed, drop_from_base)
    if analysis is None:
        with stage_or_null(stats, "head-analyze"):
            analysis = analyze(
                discovery.py_files,
                checkers=enabled,
                is_script=is_script(policy),
                entry_points=discovery.entry_points,
                manifests=discovery.manifest_files,
                repo_root=repo_root,
            )
    excluded_base_paths = (
        excluded_base_instruction_paths(
            git,
            sha,
            {f.path: f.data for f in base.discovery.instruction_files},
            discovery,
            policy,
            renames,
        )
        if base is not None
        else frozenset()
    )
    return HeadSide(
        policy=policy,
        discovery=discovery,
        extraction=extraction,
        analysis=analysis,
        base=base,
        base_extraction=base_extraction,
        excluded_base_paths=excluded_base_paths,
    )


def _changed_files(
    git: TreeReader, base_sha: str, head_sha: str
) -> Sequence[tuple[str, str | None, str]] | None:
    """``git.changed_files`` when the reader has it, else ``None`` (cannot prove a delta)."""
    changes = getattr(git, "changed_files", None)
    if changes is None:
        return None
    return changes(base_sha, head_sha)  # type: ignore[no-any-return]


def _changed_head_paths(git: TreeReader, base_sha: str, head_sha: str) -> frozenset[str] | None:
    """Head paths that may differ from base, or ``None`` when the reader cannot say.

    ``None`` must never be read as "nothing changed": a reader without ``changed_files`` cannot
    prove the head analysis equals the base one, so the caller keeps the fresh head analysis
    instead of reporting base counts for a different head.
    """
    changes = _changed_files(git, base_sha, head_sha)
    if changes is None:
        return None
    return frozenset(new for _status, _old, new in changes if new)


def _base_from_full_head(
    *,
    git: TreeReader,
    base: BaseSide,
    head_sha: str,
    discovery: Discovery,
    policy: Policy,
    checkers: Mapping[str, Checker],
    enabled: Mapping[str, Checker],
    head_analysis: Analysis,
    repo_root: str,
    stats: RunStats | None,
) -> BaseSide | None:
    """Build the comparison-base analysis from a full head analysis plus changed base files.

    Returns ``None`` when the fast incremental path cannot prove the result equals the
    legacy full-base path (checker set, script paths, manifest of changed paths, or no
    ``changed_files`` support), so ``read_head`` can fall back to the legacy path.
    """
    # A checker fault on the full head analysis belongs to the head side only. Do not
    # fold it into the base through incremental_base: fall back to the legacy full-base
    # path so healthy base sites and verdicts stay identical to the eager comparison.
    if head_analysis.failed:
        return None
    enabled_ids = frozenset(enabled)
    base_enabled_ids = frozenset(enabled_from_config(checkers, base.config))
    if not enabled_ids <= base_enabled_ids:
        return None
    if _script_paths_from_policy(policy) != _script_paths_from_config(base.config):
        return None
    changes = _changed_files(git, base.sha, head_sha)
    if changes is None:
        return None
    base_paths = frozenset(f.path for f in base.discovery.py_files)
    head_paths = frozenset(f.path for f in discovery.py_files)
    changed_new = frozenset(new for _status, _old, new in changes if new)
    flips = context_changed_paths(
        (f.path for f in discovery.py_files),
        discovery.entry_points,
        base.discovery.entry_points,
    )
    reanalyze = (head_paths & (changed_new | flips)) | (head_paths - base_paths)
    changed_head_paths = reanalyze | (base_paths - head_paths)
    base_reanalyze: set[str] = set()
    for status, old, new in changes:
        if status == "R" and old is not None:
            base_reanalyze.add(old)
        elif status == "C":
            continue
        else:
            base_reanalyze.add(new)
    base_reanalyze.update(base_paths & flips)
    # A head-side policy/marker change can narrow or empty the discovered scope (for
    # example deleting AGENTS.md leaves no head instruction scope). Base files absent
    # from the head discovery still need their own base-analysis below; ordinary
    # deleted/renamed Python files are already in base_reanalyze via the diff.
    base_reanalyze.update(base_paths - head_paths)
    base_files = [f for f in base.discovery.py_files if f.path in base_reanalyze]
    with stage_or_null(stats, "base-analyze"):
        base_changed = analyze(
            base_files,
            checkers=enabled,
            is_script=is_script(policy),
            entry_points=base.discovery.entry_points,
            manifests=base.discovery.manifest_files,
            repo_root=repo_root,
        )
        if base_changed.failed:
            return None
        base_analysis = incremental_base(head_analysis, base_changed, changed_head_paths)
    return replace(base, analysis=base_analysis, deferred_analysis=False)


def read_base(
    *,
    git: TreeReader,
    sha: str,
    checkers: Mapping[str, Checker],
    repo_root: str,
    config_name: str | None = DEFAULT_CONFIG_PATH,
    excludes: Sequence[str] = DEFAULT_EXCLUDES,
    paths: Sequence[str] | None = None,
    max_file_bytes: int | None = None,
    stats: RunStats | None = None,
    policy_sha: str | None = None,
    defer_analysis: bool = False,
) -> BaseSide:
    """Read the base side: config blob, discovery, and C7's analysis.

    ``sha`` is the comparison base (the merge base). The gated policy - the config and the
    instruction files' ignore markers - is read at ``policy_sha``, the base-branch tip named
    by the pull request event (defaults to ``sha``): a PR cannot fall back to an older,
    looser policy (SPEC "Base / head", D-PM-22, SC-2.39). Rule extraction and the before
    counts stay at ``sha``.

    The config is read only from the policy tree, and only its presence closes the phase
    gate: ``config_known`` never comes from head data or an input (SR-015, D-PM-32).
    ``config_name`` is the I-5 default, the chosen name, or ``None`` for a rejected choice
    (AC-N3.8): then no blob is read and the phase gate stays closed.
    """
    policy_sha = sha if policy_sha is None else policy_sha
    entries = {entry[3]: entry for entry in git.tree(policy_sha)}
    blob = entries.get(config_name) if config_name is not None else None
    data = git.blob(blob[1], max_file_bytes or 1_048_576) if blob is not None else None
    config = parse_side_config(data) if data is not None else None
    phase = base_phase_done(config_known=data is not None)
    scope_excludes, scope_paths, scope_max = scope_for(
        Inputs(), config, excludes, paths, max_file_bytes
    )
    if policy_sha == sha:
        with stage_or_null(stats, "discover"):
            discovery = discover_tree(
                phase,
                git,
                sha,
                excludes=scope_excludes,
                paths=scope_paths,
                max_file_bytes=scope_max,
            )
        policy_instruction_files = {item.path: item.data for item in discovery.instruction_files}
    else:
        with stage_or_null(stats, "discover"):
            policy_discovery = discover_tree(
                phase,
                git,
                policy_sha,
                excludes=scope_excludes,
                paths=scope_paths,
                max_file_bytes=scope_max,
            )
        policy_instruction_files = {
            item.path: item.data for item in policy_discovery.instruction_files
        }
        with stage_or_null(stats, "discover"):
            discovery = discover_tree(
                phase,
                git,
                sha,
                excludes=scope_excludes,
                paths=scope_paths,
                max_file_bytes=scope_max,
            )
    if defer_analysis:
        # The compare runner asks read_head to analyse the head in full and then derive the
        # base from it incrementally (FEASIBILITY F-3): full head parsing belongs to the
        # 25 s head-analyze budget and the changed base files to the 5 s base-analyze one.
        analysis = Analysis(
            py_sites=MappingProxyType({}),
            manifest_sites=MappingProxyType({}),
            skipped=(),
            failed=(),
        )
    else:
        with stage_or_null(stats, "base-analyze"):
            analysis = analyze(
                discovery.py_files,
                checkers=enabled_from_config(checkers, config),
                is_script=is_script_from_config(config),
                entry_points=discovery.entry_points,
                manifests=discovery.manifest_files,
                repo_root=repo_root,
            )
    return BaseSide(
        phase=phase,
        sha=sha,
        config=config,
        discovery=discovery,
        analysis=analysis,
        policy_instruction_files=policy_instruction_files,
        deferred_analysis=defer_analysis,
    )


def _script_paths_from_config(config: SideConfig | None) -> tuple[str, ...]:
    from conventiondrift.policy.config import DEFAULT_LOGGING_SCRIPT_PATHS

    logging = config.checkers.get("logging") if config is not None else None
    return logging.script_paths if logging is not None else DEFAULT_LOGGING_SCRIPT_PATHS


def _script_paths_from_policy(policy: Policy) -> tuple[str, ...]:
    logging = policy.checkers.get("logging")
    return logging.script_paths if logging is not None else ()


def is_script_from_config(config: SideConfig | None) -> Callable[[str], bool]:
    """The script matcher for a side whose effective policy is not built yet (base, S1)."""
    from conventiondrift.discover.globmatch import GlobSet

    globs = GlobSet(_script_paths_from_config(config))
    return lambda path: globs.excludes(path)


def enabled_checkers(checkers: Mapping[str, Checker], policy: Policy) -> dict[str, Checker]:
    """The checkers the effective policy enables; a disabled one never runs (I-6, I-10)."""
    disabled = {cid for cid, settings in policy.checkers.items() if not settings.enabled}
    return {cid: checker for cid, checker in checkers.items() if cid not in disabled}


def enabled_from_config(
    checkers: Mapping[str, Checker], config: SideConfig | None
) -> dict[str, Checker]:
    """The checkers a side's own config enables, before the effective policy exists (S1)."""
    if config is None:
        return dict(checkers)
    disabled = {cid for cid, settings in config.checkers.items() if not settings.enabled}
    return {cid: checker for cid, checker in checkers.items() if cid not in disabled}


def is_script(policy: Policy) -> Callable[[str], bool]:
    """Whether a path matches the logging checker's ``script-paths`` (I-6 B2)."""
    from conventiondrift.discover.globmatch import GlobSet

    globs = GlobSet(_script_paths_from_policy(policy))
    return lambda path: globs.excludes(path)


def scope_for(
    inputs: Inputs,
    config: SideConfig | None,
    default_excludes: Sequence[str],
    paths: Sequence[str] | None,
    max_file_bytes: int | None,
) -> tuple[tuple[str, ...], Sequence[str] | None, int | None]:
    """The discovery scope C4 walks: user excludes, this side's config, and the inputs.

    ``Policy.excludes`` is composed from exactly these sources, so a discovery that ignores them
    silently reports files the policy excluded (or misses files the policy includes).
    """
    user = inputs.exclude or tuple(default_excludes)
    excludes = tuple(dict.fromkeys((*user, *(config.exclude if config is not None else ()))))
    scope_paths = inputs.paths if inputs.paths is not None else paths
    from conventiondrift.policy.config import DEFAULT_MAX_FILE_BYTES

    scope_max = max_file_bytes
    if scope_max is None:
        scope_max = config.max_file_bytes if config is not None else None
    if scope_max is None:
        scope_max = DEFAULT_MAX_FILE_BYTES
    return excludes, scope_paths, scope_max
