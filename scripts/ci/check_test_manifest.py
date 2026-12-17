#!/usr/bin/env python3
"""Select CI test shards from one committed manifest and prove the split is complete.

The manifest (default ``tests/ci_shards.json``) defines the fixed file groups used by
``.github/workflows/ci.yml``. The last group of each split is the catch-all: it is every
test file not named by an earlier group and not in ``coverage_free``, so a new test file
cannot be left out.

``--paths --group NAME`` prints the space-separated files for one group; the workflow
passes them to pytest. ``--check`` runs pytest ``--collect-only`` for the timing lane, the
coverage-free files and every traced group, and fails unless the union is exactly the full
non-network collection with no duplicate test ID. It proves the same partition for the
``git-a``/``git-b`` file halves.

``--collect --leg LEG --groups NAME... --out FILE`` writes a small collection report for
the skip ledger (CON-90): the number of collected test IDs in each named group, measured
on this interpreter. The test jobs run it next to the JUnit-producing pytest steps and
upload the report in the same artifact, so ``check_skip_ledger.py`` can sum the manifest
groups a leg runs without pinning a raw test total in ``tests/ci_shards.json``. This is
what keeps the ledger correct when CPython patch releases change the size of
``encodings.aliases``. The requested groups must be declared for that leg in
``skip_ledger.<leg>.groups``.

This is a CI guard rail (CON-86, CON-90), not a test: it runs in the ``lint`` job so a
missing or duplicated shard fails before any runner spends time on the suite.

``tests/e2e`` (the live Set T sandbox drivers, CON-56) is not part of the default CI suite:
it is excluded from :func:`all_test_files` and every collection here passes
``--ignore=tests/e2e``, matching the default CI pytest invocations. The live suite has its
own explicit invocation.
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from pathlib import Path
from typing import Final

REPO: Final = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST: Final = REPO / "tests" / "ci_shards.json"
E2E_DIR: Final = (REPO / "tests" / "e2e").resolve()
IGNORE_ARGS: Final = ("--ignore=tests/e2e",)
MARKER_TRACED: Final = "not network and not timing"
MARKER_TIMING: Final = "timing and not network"
MARKER_FULL: Final = "not network"
COLLECT_SCHEMA_VERSION: Final = 1
LEDGER_GROUPS: Final = (
    "timing",
    "coverage-free",
    "traced-a",
    "traced-b",
    "traced-all",
    "git-a",
    "git-b",
    "git-all",
)


class ManifestError(ValueError):
    """The manifest is missing a key, a file, or a valid group."""


def load_manifest(path: Path) -> dict[str, object]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ManifestError(f"cannot read {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise ManifestError(f"{path} is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise ManifestError(f"{path} must contain a JSON object")
    return data


def _strings(value: object, name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ManifestError(f"{name} must be a list of strings")
    return tuple(value)


def _split(data: dict[str, object], name: str) -> dict[str, tuple[str, ...]]:
    value = data.get(name)
    if not isinstance(value, dict):
        raise ManifestError(f"{name} must be an object of group -> file list")
    groups: dict[str, tuple[str, ...]] = {}
    for group, files in value.items():
        if not isinstance(group, str):
            raise ManifestError(f"{name} group names must be strings")
        groups[group] = _strings(files, f"{name}.{group}")
    return groups


def all_test_files() -> tuple[str, ...]:
    """Every ``test_*.py`` under ``tests`` except the live ``tests/e2e`` suite."""
    return tuple(
        sorted(
            path.relative_to(REPO).as_posix()
            for path in (REPO / "tests").rglob("test_*.py")
            if not path.resolve().is_relative_to(E2E_DIR)
        )
    )


def _require_files(files: tuple[str, ...], label: str) -> None:
    for rel in files:
        if not (REPO / rel).is_file():
            raise ManifestError(f"{label} names a file that does not exist: {rel}")


def resolve_groups(data: dict[str, object]) -> dict[str, tuple[str, ...]]:
    """Every selectable group, with the catch-all groups computed from the tree."""
    coverage_free = _strings(data.get("coverage_free"), "coverage_free")
    _require_files(coverage_free, "coverage_free")
    traced = _split(data, "windows_traced")
    git_min = _split(data, "git_minimum")
    if "a" not in traced or "b" not in traced:
        raise ManifestError("windows_traced needs groups 'a' and 'b' (b is the catch-all)")
    if "a" not in git_min or "b" not in git_min:
        raise ManifestError("git_minimum needs groups 'a' and 'b' (b is the catch-all)")
    _require_files(traced["a"], "windows_traced.a")
    _require_files(git_min["a"], "git_minimum.a")

    every = all_test_files()
    traced_a = traced["a"]
    traced_b = tuple(
        rel for rel in every if rel not in set(traced_a) and rel not in set(coverage_free)
    )
    git_a = git_min["a"]
    git_b = tuple(rel for rel in every if rel not in set(git_a))
    if traced["b"]:
        raise ManifestError("windows_traced.b must be empty: it is the catch-all group")
    if git_min["b"]:
        raise ManifestError("git_minimum.b must be empty: it is the catch-all group")

    groups: dict[str, tuple[str, ...]] = {
        "coverage-free": coverage_free,
        "traced-a": traced_a,
        "traced-b": traced_b,
        "traced-all": traced_a + traced_b,
        "git-a": git_a,
        "git-b": git_b,
        "git-all": every,
    }
    if len(set(groups["traced-all"])) != len(groups["traced-all"]):
        raise ManifestError("windows_traced.a overlaps the catch-all group")
    return groups


def _print_paths(groups: dict[str, tuple[str, ...]], name: str) -> int:
    files = groups.get(name)
    if files is None:
        print(f"unknown group {name!r}; known: {', '.join(sorted(groups))}", file=sys.stderr)
        return 2
    if not files:
        print(f"group {name!r} is empty", file=sys.stderr)
        return 2
    print(" ".join(files))
    return 0


def _collect(arguments: list[str]) -> set[str]:
    command = [
        sys.executable,
        "-m",
        "pytest",
        *arguments,
        *IGNORE_ARGS,
        "--collect-only",
        "-q",
        "--disable-warnings",
    ]
    completed = subprocess.run(command, cwd=REPO, text=True, capture_output=True, check=False)
    if completed.returncode != 0:
        print(completed.stdout, file=sys.stderr)
        print(completed.stderr, file=sys.stderr)
        raise ManifestError(f"pytest --collect-only failed for {arguments!r}")
    ids: set[str] = set()
    for line in completed.stdout.splitlines():
        candidate = line.strip()
        if candidate.startswith("tests/") and "::" in candidate:
            ids.add(candidate)
    if not ids:
        raise ManifestError(f"pytest --collect-only returned no test IDs for {arguments!r}")
    return ids


def collect_group_ids(data: dict[str, object], name: str) -> frozenset[str]:
    """The collected test IDs in one ledger group of the manifest (CON-90)."""
    if name not in LEDGER_GROUPS:
        raise ManifestError(f"unknown ledger group {name!r}; known: {', '.join(LEDGER_GROUPS)}")
    groups = resolve_groups(data)
    if name == "timing":
        ids = _collect(["tests", "-m", MARKER_TIMING])
    elif name == "coverage-free":
        ids = _collect([*groups["coverage-free"], "-m", MARKER_TRACED])
    elif name == "traced-a":
        ids = _collect([*groups["traced-a"], "-m", MARKER_TRACED])
    elif name == "traced-b":
        ids = _collect([*groups["traced-b"], "-m", MARKER_TRACED])
    elif name == "traced-all":
        ids = _collect([*groups["traced-a"], *groups["traced-b"], "-m", MARKER_TRACED])
    elif name == "git-a":
        ids = _collect([*groups["git-a"], "-m", MARKER_FULL])
    elif name == "git-b":
        ids = _collect([*groups["git-b"], "-m", MARKER_FULL])
    else:
        ids = _collect(["tests", "-m", MARKER_FULL])
    return frozenset(ids)


def _declared_ledger_groups(data: dict[str, object], leg: str) -> tuple[str, ...]:
    raw = data.get("skip_ledger")
    if not isinstance(raw, dict):
        raise ManifestError("skip_ledger must be an object keyed by leg")
    entry = raw.get(leg)
    if not isinstance(entry, dict):
        raise ManifestError(f"unknown ledger leg {leg!r}")
    declared = entry.get("groups")
    if (
        not isinstance(declared, list)
        or not declared
        or not all(isinstance(item, str) for item in declared)
    ):
        raise ManifestError(f"skip_ledger.{leg}.groups must be a non-empty list of strings")
    return tuple(declared)


def write_collection_report(
    data: dict[str, object], leg: str, group_names: list[str], out_path: Path
) -> int:
    """Write the collected-ID counts for one leg's manifest groups (CON-90)."""
    declared = _declared_ledger_groups(data, leg)
    if not group_names:
        raise ManifestError("--collect needs at least one group")
    if len(set(group_names)) != len(group_names):
        raise ManifestError("--groups lists a group twice")
    unknown = [name for name in group_names if name not in declared]
    if unknown:
        raise ManifestError(
            f"leg {leg!r} does not declare ledger groups {unknown}; declares {list(declared)}"
        )
    counts = {name: len(collect_group_ids(data, name)) for name in group_names}
    report = {
        "schema_version": COLLECT_SCHEMA_VERSION,
        "leg": leg,
        "os": platform.system(),
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
        "groups": counts,
        "total": sum(counts.values()),
    }
    try:
        out_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as error:
        raise ManifestError(f"cannot write {out_path}: {error}") from error
    detail = ", ".join(f"{name}={count}" for name, count in counts.items())
    print(f"collected test IDs for {leg}: {detail} (total {report['total']})")
    return 0


def check(groups: dict[str, tuple[str, ...]]) -> int:
    full = _collect(["tests", "-m", MARKER_FULL])
    timing = _collect(["tests", "-m", MARKER_TIMING])
    traced_a = _collect([*groups["traced-a"], "-m", MARKER_TRACED])
    traced_b = _collect([*groups["traced-b"], "-m", MARKER_TRACED])
    extras = _collect([*groups["coverage-free"], "-m", MARKER_TRACED])
    git_a = _collect([*groups["git-a"], "-m", MARKER_FULL])
    git_b = _collect([*groups["git-b"], "-m", MARKER_FULL])

    lanes: dict[str, set[str]] = {
        "timing": timing,
        "coverage-free": extras,
        "traced-a": traced_a,
        "traced-b": traced_b,
    }
    problems: list[str] = []
    seen: dict[str, str] = {}
    for lane, ids in lanes.items():
        for test_id in sorted(ids):
            previous = seen.get(test_id)
            if previous is not None:
                problems.append(f"{test_id} is selected by both {previous} and {lane}")
            else:
                seen[test_id] = lane
    missing = sorted(full - set(seen))
    unexpected = sorted(set(seen) - full)
    if missing:
        problems.append(f"{len(missing)} collected tests are in no group, e.g. {missing[:5]}")
    if unexpected:
        problems.append(f"{len(unexpected)} grouped tests are not in the full collection")
    git_overlap = sorted(git_a & git_b)
    git_missing = sorted(full - (git_a | git_b))
    git_unexpected = sorted((git_a | git_b) - full)
    if git_overlap:
        problems.append(
            f"{len(git_overlap)} test IDs are selected by both git-a and git-b, "
            f"e.g. {git_overlap[:5]}"
        )
    if git_missing:
        problems.append(
            f"{len(git_missing)} collected tests are in no git group, e.g. {git_missing[:5]}"
        )
    if git_unexpected:
        problems.append(f"{len(git_unexpected)} git-grouped tests are not in the full collection")
    if problems:
        print("test shard manifest check failed:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1

    print(f"full non-network collection: {len(full)} test IDs")
    for lane in ("timing", "coverage-free", "traced-a", "traced-b"):
        print(f"  {lane}: {len(lanes[lane])}")
    print(f"  git-a: {len(git_a)}")
    print(f"  git-b: {len(git_b)}")
    print(f"ok: {len(seen)} test IDs are in exactly one group")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--group", help="print the files of one group")
    parser.add_argument("--paths", action="store_true", help="print paths instead of checking")
    parser.add_argument("--check", action="store_true", help="prove the split is complete")
    parser.add_argument(
        "--collect", action="store_true", help="write a ledger collection report for one leg"
    )
    parser.add_argument("--leg", help="ledger leg name for --collect")
    parser.add_argument("--groups", nargs="+", help="ledger group names for --collect")
    parser.add_argument("--out", type=Path, help="collection report path for --collect")
    args = parser.parse_args(argv)
    if args.collect:
        if args.paths or args.check:
            parser.error("choose one of --paths --group NAME, --check or --collect")
        if not args.leg or not args.groups or args.out is None:
            parser.error("--collect needs --leg, --groups and --out")
    else:
        if not args.paths and not args.check:
            parser.error("choose --paths --group NAME, --check or --collect")
        if args.paths and not args.group:
            parser.error("--paths needs --group")
    try:
        data = load_manifest(args.manifest)
        if args.collect:
            if args.leg is None or args.groups is None or args.out is None:
                parser.error("--collect needs --leg, --groups and --out")
            return write_collection_report(data, args.leg, list(args.groups), args.out)
        groups = resolve_groups(data)
    except ManifestError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if args.paths:
        if args.group is None:
            parser.error("--paths needs --group")
        return _print_paths(groups, args.group)
    try:
        return check(groups)
    except ManifestError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
