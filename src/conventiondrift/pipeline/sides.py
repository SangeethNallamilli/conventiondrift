"""S1: the base side's material for a compare run (no policy yet - see the note)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from conventiondrift.checkers.pool import Analysis, analyze, context_changed_paths
from conventiondrift.components import Checker, Extractor
from conventiondrift.core import BasePhaseDone
from conventiondrift.defaults import DEFAULT_EXCLUDES
from conventiondrift.discover import Discovery, TreeReader, discover_tree
from conventiondrift.model import Extraction, Policy
from conventiondrift.policy import Inputs, Mode, PolicySide, build_policy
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
    config: SideConfig | None
    discovery: Discovery
    analysis: Analysis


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
    config_name: str = ".conventiondrift.yml",
    excludes: Sequence[str] = DEFAULT_EXCLUDES,
    paths: Sequence[str] | None = None,
    max_file_bytes: int | None = None,
) -> HeadSide:
    """Read the head side, build the policy exactly once, then extract and analyse."""
    entries = {entry[3]: entry for entry in git.tree(sha)}
    blob = entries.get(config_name)
    data = git.blob(blob[1], max_file_bytes or 1_048_576) if blob is not None else None
    config = parse_side_config(data) if data is not None else None
    # I-13 SR-015: the phase token is the only proof head content may be read, and outside
    # compare mode nothing can have been read from a base tree, so it can only say "unknown".
    phase = base.phase if base is not None else base_phase_done(config_known=False)
    discovery = discover_tree(
        phase, git, sha, excludes=excludes, paths=paths, max_file_bytes=max_file_bytes
    )
    head_material = PolicySide(
        config=config, instruction_files={f.path: f.data for f in discovery.instruction_files}
    )
    base_material = (
        PolicySide(
            config=base.config,
            instruction_files={f.path: f.data for f in base.discovery.instruction_files},
        )
        if base is not None
        else None
    )
    # build_policy takes a base side in compare mode and only then (C5 check).
    policy = build_policy(
        mode, inputs, head=head_material, base=base_material if mode == "compare" else None
    )
    # I-6/I-10: a checker the policy disables must not run at all, so its sites, its failures
    # and its rules cannot reach the report or the gate.
    enabled = _enabled_checkers(checkers, policy)
    extraction = extractor.extract(discovery.instruction_files, policy, enabled)
    base_extraction = (
        extractor.extract(base.discovery.instruction_files, policy, enabled)
        if mode == "compare" and base is not None
        else None
    )
    analysis = analyze(
        discovery.py_files,
        checkers=enabled,
        is_script=_is_script(policy),
        entry_points=discovery.entry_points,
        manifests=discovery.manifest_files,
        repo_root=repo_root,
    )
    # Compare-mode incremental base: content that did not change on the head side is reused from
    # the base analysis by identity, and an entry-point flip is what forces a re-analysis. An
    # unchanged run therefore does no second pass at all.
    if mode == "compare" and base is not None:
        changed = _changed_head_paths(git, base.sha, sha)
        flips = context_changed_paths(
            (f.path for f in discovery.py_files),
            discovery.entry_points,
            base.discovery.entry_points,
        )
        if changed is not None and not (changed | flips):
            analysis = base.analysis
    return HeadSide(
        policy=policy,
        discovery=discovery,
        extraction=extraction,
        analysis=analysis,
        base=base,
        base_extraction=base_extraction,
    )


def _changed_head_paths(git: TreeReader, base_sha: str, head_sha: str) -> frozenset[str] | None:
    """Head paths that may differ from base, or ``None`` when the reader cannot say.

    ``None`` must never be read as "nothing changed": a reader without ``changed_files`` cannot
    prove the head analysis equals the base one, so the caller keeps the fresh head analysis
    instead of reporting base counts for a different head.
    """
    changes = getattr(git, "changed_files", None)
    if changes is None:
        return None
    return frozenset(new for status, _old, new in changes(base_sha, head_sha) if new)


def read_base(
    *,
    git: TreeReader,
    sha: str,
    checkers: Mapping[str, Checker],
    repo_root: str,
    config_name: str = ".conventiondrift.yml",
    excludes: Sequence[str] = DEFAULT_EXCLUDES,
    paths: Sequence[str] | None = None,
    max_file_bytes: int | None = None,
) -> BaseSide:
    """Read the base side: config blob, discovery, and C7's analysis.

    The config is read only from the base tree, and only its presence closes the phase gate:
    ``config_known`` never comes from head data or an input (SR-015, D-PM-32).
    """
    entries = {entry[3]: entry for entry in git.tree(sha)}
    blob = entries.get(config_name)
    data = git.blob(blob[1], max_file_bytes or 1_048_576) if blob is not None else None
    config = parse_side_config(data) if data is not None else None
    phase = base_phase_done(config_known=data is not None)
    discovery = discover_tree(
        phase, git, sha, excludes=excludes, paths=paths, max_file_bytes=max_file_bytes
    )
    analysis = analyze(
        discovery.py_files,
        checkers=_enabled_from_config(checkers, config),
        is_script=_is_script_from_config(config),
        entry_points=discovery.entry_points,
        manifests=discovery.manifest_files,
        repo_root=repo_root,
    )
    return BaseSide(phase=phase, sha=sha, config=config, discovery=discovery, analysis=analysis)


def _is_script_from_config(config: SideConfig | None) -> Callable[[str], bool]:
    """The script matcher for a side whose effective policy is not built yet (base, S1)."""
    from conventiondrift.discover.globmatch import GlobSet
    from conventiondrift.policy.config import DEFAULT_LOGGING_SCRIPT_PATHS

    logging = config.checkers.get("logging") if config is not None else None
    patterns = logging.script_paths if logging is not None else DEFAULT_LOGGING_SCRIPT_PATHS
    globs = GlobSet(patterns)
    return lambda path: globs.excludes(path)


def _enabled_checkers(checkers: Mapping[str, Checker], policy: Policy) -> dict[str, Checker]:
    """The checkers the effective policy enables; a disabled one never runs (I-6, I-10)."""
    disabled = {cid for cid, settings in policy.checkers.items() if not settings.enabled}
    return {cid: checker for cid, checker in checkers.items() if cid not in disabled}


def _enabled_from_config(
    checkers: Mapping[str, Checker], config: SideConfig | None
) -> dict[str, Checker]:
    """The checkers a side's own config enables, before the effective policy exists (S1)."""
    if config is None:
        return dict(checkers)
    disabled = {cid for cid, settings in config.checkers.items() if not settings.enabled}
    return {cid: checker for cid, checker in checkers.items() if cid not in disabled}


def _is_script(policy: Policy) -> Callable[[str], bool]:
    """Whether a path matches the logging checker's ``script-paths`` (I-6 B2)."""
    from conventiondrift.discover.globmatch import GlobSet

    logging = policy.checkers.get("logging")
    paths = logging.script_paths if logging is not None else ()
    globs = GlobSet(paths)
    return lambda path: globs.excludes(path)
