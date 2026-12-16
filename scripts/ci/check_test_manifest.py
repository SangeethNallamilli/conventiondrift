#!/usr/bin/env python3
"""Select CI test shards from one committed manifest and prove the split is complete.

The manifest (default ``tests/ci_shards.json``) defines the fixed file groups used by
``.github/workflows/ci.yml``. The last group of each split is the catch-all: it is every
test file not named by an earlier group and not in ``coverage_free``, so a new test file
cannot be left out.

``--paths --group NAME`` prints the space-separated files for one group; the workflow
passes them to pytest. ``--check`` runs pytest ``--collect-only`` for the timing lane, the
coverage-free files and every traced group, and fails unless the union is exactly the full
non-network collection with no duplicate test ID.

This is a CI guard rail (CON-86), not a test: it runs in the ``lint`` job so a missing or
duplicated shard fails before any runner spends time on the suite.

``tests/e2e`` (the live Set T sandbox drivers, CON-56) is not part of the default CI suite:
it is excluded from :func:`all_test_files` and every collection here passes
``--ignore=tests/e2e``, matching the default CI pytest invocations. The live suite has its
own explicit invocation.
"""

from __future__ import annotations

import argparse
import json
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


def check(groups: dict[str, tuple[str, ...]]) -> int:
    full = _collect(["tests", "-m", MARKER_FULL])
    timing = _collect(["tests", "-m", MARKER_TIMING])
    traced_a = _collect([*groups["traced-a"], "-m", MARKER_TRACED])
    traced_b = _collect([*groups["traced-b"], "-m", MARKER_TRACED])
    extras = _collect([*groups["coverage-free"], "-m", MARKER_TRACED])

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
    if problems:
        print("test shard manifest check failed:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1

    print(f"full non-network collection: {len(full)} test IDs")
    for lane in ("timing", "coverage-free", "traced-a", "traced-b"):
        print(f"  {lane}: {len(lanes[lane])}")
    print(f"ok: {len(seen)} test IDs are in exactly one group")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--group", help="print the files of one group")
    parser.add_argument("--paths", action="store_true", help="print paths instead of checking")
    parser.add_argument("--check", action="store_true", help="prove the split is complete")
    args = parser.parse_args(argv)
    if not args.paths and not args.check:
        parser.error("choose --paths --group NAME or --check")
    if args.paths and not args.group:
        parser.error("--paths needs --group")
    try:
        data = load_manifest(args.manifest)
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
