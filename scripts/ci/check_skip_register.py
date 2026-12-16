#!/usr/bin/env python3
"""Check every JUnit skip against the machine-readable skip register (CON-51, AC-N5.2).

``scripts/ci/skip_register.json`` is the source of truth for why a test may be skipped on a
leg. Each entry scopes an allow-list to legs (OS, optional Python version range, optional git
version range), to test files and to test names and parameters (glob patterns: a parameterized
test's name is matched on the part before ``[``, and the bracketed parameter text is matched
separately against ``params``; an unparametrized test has empty parameter text). This checker
reads the same JUnit XML as ``check_skip_ledger.py``, selects the legs the CI event ran from
``events`` in ``tests/ci_shards.json``, resolves each leg's OS, Python and git version there,
and fails on:

* a skipped testcase that no entry allows (an identity swap, a new skip, a wrong leg),
* a required entry that matches no skip in the supplied tree (a stale register row),
* an entry or schema error, a missing JUnit file, or unparsable XML (fail closed).

The skip/failure/error semantics mirror ``check_skip_ledger.py``: a ``<skipped>`` element marks
a skip, a testcase that is both skipped and failing/erroring is not a usable skip, and a file
must hold a ``<testsuite>``. Exit codes: 0 ok, 1 register mismatch, 2 unusable input.

Policy, not identity: the register declares which legs a skip may occur on, code proves each
claim leg by leg, and a fabricated JUnit is indistinguishable from a real one, so artifact
provenance (CI-generated, keyed to the run) is the control for that, not the detector. Entries
may only claim legs where the skip is observed; widening a leg is a policy change reviewed in
the diff. A required entry whose scope covers a leg with no matching skip there fails, naming
the entry and the leg.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Final

_SCRIPTS_DIR: Final = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
from ci_events import select_legs  # noqa: E402

REPO: Final = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST: Final = REPO / "tests" / "ci_shards.json"
DEFAULT_REGISTER: Final = REPO / "scripts" / "ci" / "skip_register.json"

SCHEMA_VERSION: Final = 1
LEG_OS: Final = {"ubuntu", "windows", "macos", "linux"}
CLASSES: Final = {"platform-precondition", "version-gated", "host-gated", "test-intent"}
ENTRY_KEYS: Final = {
    "id",
    "class",
    "legs",
    "files",
    "tests",
    "params",
    "reason",
    "guarantee",
    "optional",
}
LEG_KEYS: Final = {"os", "python", "git"}
TOP_KEYS: Final = {"schema_version", "entries"}
CONSTRAINT: Final = re.compile(r"^(?:(<=|>=|==|!=|<|>)\s*)?(\d+(?:\.\d+)*)$")
PRINT_LIMIT: Final = 20


class RegisterError(ValueError):
    """The register, the manifest, an XML file, or the observed skips are not usable."""


def _read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise RegisterError(f"cannot read {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise RegisterError(f"{path} is not valid JSON: {error}") from error


def _string(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RegisterError(f"{name} must be a non-empty string")
    return value


def _string_list(value: object, name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise RegisterError(f"{name} must be a non-empty list of strings")
    return tuple(_string(item, f"{name}[]") for item in value)


def _param_list(value: object, name: str) -> tuple[str, ...]:
    """Parameter globs; ``""`` is a valid pattern (it means an unparametrized test)."""
    if not isinstance(value, list) or not value:
        raise RegisterError(f"{name} must be a non-empty list of strings")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise RegisterError(f"{name}[] must be a string")
        out.append(item)
    return tuple(out)


@dataclass(frozen=True)
class Constraint:
    """One ``<op><version>`` clause; several clauses are joined with commas."""

    op: str
    version: tuple[int, ...]

    def holds(self, actual: tuple[int, ...]) -> bool:
        width = max(len(actual), len(self.version))
        left = actual + (0,) * (width - len(actual))
        right = self.version + (0,) * (width - len(self.version))
        if self.op == "<":
            return left < right
        if self.op == "<=":
            return left <= right
        if self.op == ">":
            return left > right
        if self.op == ">=":
            return left >= right
        if self.op == "==":
            return left == right
        return left != right


def parse_version(text: str, name: str) -> tuple[int, ...]:
    if not re.fullmatch(r"\d+(?:\.\d+)*", text):
        raise RegisterError(f"{name} must be a dotted numeric version, got {text!r}")
    return tuple(int(part) for part in text.split("."))


def parse_constraint(text: str, name: str) -> tuple[Constraint, ...]:
    clauses: list[Constraint] = []
    for raw in text.split(","):
        match = CONSTRAINT.fullmatch(raw.strip())
        if match is None:
            raise RegisterError(f"{name} has an invalid version constraint: {text!r}")
        # A bare version is an equality constraint: ``"3.12"`` means exactly 3.12.
        clauses.append(Constraint(match.group(1) or "==", parse_version(match.group(2), name)))
    return tuple(clauses)


@dataclass(frozen=True)
class Entry:
    id: str
    klass: str
    os: tuple[str, ...]
    python_constraint: tuple[Constraint, ...] | None
    git_constraint: tuple[Constraint, ...] | None
    files: tuple[str, ...]
    tests: tuple[str, ...]
    params: tuple[str, ...]
    reason: str
    guarantee: str
    optional: bool

    def applies_to(self, leg: Leg) -> bool:
        """True when this entry's leg scope (OS, Python, git) covers *leg*."""
        if leg.os not in self.os:
            return False
        if self.python_constraint is not None:
            if not leg.pythons:
                return False
            if not any(
                all(
                    clause.holds(parse_version(v, "leg python"))
                    for clause in self.python_constraint
                )
                for v in leg.pythons
            ):
                return False
        if self.git_constraint is not None:
            if not leg.gits:
                return False
            if not any(
                all(clause.holds(parse_version(v, "leg git")) for clause in self.git_constraint)
                for v in leg.gits
            ):
                return False
        return True

    def allows(self, leg: Leg, file: str, test: str, param: str) -> bool:
        if not self.applies_to(leg):
            return False
        return (
            any(fnmatch.fnmatchcase(file, pattern) for pattern in self.files)
            and any(fnmatch.fnmatchcase(test, pattern) for pattern in self.tests)
            and any(fnmatch.fnmatchcase(param, pattern) for pattern in self.params)
        )


def load_register(path: Path) -> tuple[Entry, ...]:
    data = _read_json(path)
    if not isinstance(data, dict):
        raise RegisterError(f"{path} must contain a JSON object")
    unknown = set(data) - TOP_KEYS
    missing = TOP_KEYS - set(data)
    if unknown or missing:
        raise RegisterError(
            f"{path}: unknown top-level keys {sorted(unknown)} and missing {sorted(missing)}"
        )
    version = data["schema_version"]
    if isinstance(version, bool) or version != SCHEMA_VERSION:
        raise RegisterError(f"{path}: schema_version must be {SCHEMA_VERSION}")
    raw_entries = data["entries"]
    if not isinstance(raw_entries, list) or not raw_entries:
        raise RegisterError(f"{path}: entries must be a non-empty list")
    entries: list[Entry] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_entries):
        where = f"{path}: entries[{index}]"
        if not isinstance(raw, dict):
            raise RegisterError(f"{where} must be an object")
        unknown = set(raw) - ENTRY_KEYS
        missing = ENTRY_KEYS - set(raw)
        if unknown or missing:
            raise RegisterError(
                f"{where}: unknown keys {sorted(unknown)}, missing {sorted(missing)}"
            )
        entry_id = _string(raw["id"], f"{where}.id")
        if entry_id in seen:
            raise RegisterError(f"{where}.id is duplicated: {entry_id}")
        seen.add(entry_id)
        klass = _string(raw["class"], f"{where}.class")
        if klass not in CLASSES:
            raise RegisterError(f"{where}.class must be one of {sorted(CLASSES)}")
        legs = raw["legs"]
        if not isinstance(legs, dict):
            raise RegisterError(f"{where}.legs must be an object")
        unknown = set(legs) - LEG_KEYS
        missing = LEG_KEYS - set(legs)
        if unknown or missing:
            raise RegisterError(
                f"{where}.legs: unknown keys {sorted(unknown)}, missing {sorted(missing)}"
            )
        os_names = _string_list(legs["os"], f"{where}.legs.os")
        bad_os = [name for name in os_names if name not in LEG_OS]
        if bad_os:
            raise RegisterError(f"{where}.legs.os has unknown values: {bad_os}")
        python = legs["python"]
        python_constraint = None
        if python is not None:
            text = _string(python, f"{where}.legs.python")
            python_constraint = parse_constraint(text, f"{where}.legs.python")
        git = legs["git"]
        git_constraint = None
        if git is not None:
            git_text = _string(git, f"{where}.legs.git")
            git_constraint = parse_constraint(git_text, f"{where}.legs.git")
        optional = raw["optional"]
        if not isinstance(optional, bool):
            raise RegisterError(f"{where}.optional must be a boolean")
        entries.append(
            Entry(
                id=entry_id,
                klass=klass,
                os=os_names,
                python_constraint=python_constraint,
                git_constraint=git_constraint,
                files=_string_list(raw["files"], f"{where}.files"),
                tests=_string_list(raw["tests"], f"{where}.tests"),
                params=_param_list(raw["params"], f"{where}.params"),
                reason=_string(raw["reason"], f"{where}.reason"),
                guarantee=_string(raw["guarantee"], f"{where}.guarantee"),
                optional=optional,
            )
        )
    return tuple(entries)


@dataclass(frozen=True)
class Leg:
    name: str
    os: str
    pythons: tuple[str, ...]
    gits: tuple[str, ...]
    junit: tuple[str, ...]


def load_legs(path: Path, event: str = "pull_request") -> tuple[Leg, ...]:
    data = _read_json(path)
    if not isinstance(data, dict):
        raise RegisterError(f"{path} must contain a JSON object")
    try:
        raw = select_legs(data, event)
    except ValueError as error:
        raise RegisterError(f"{path}: {error}") from error
    legs: list[Leg] = []
    for name, entry in raw.items():
        where = f"{path}: skip_ledger.{name}"
        if not isinstance(entry, dict):
            raise RegisterError(f"{where} must be an object")
        os_name = _string(entry.get("os"), f"{where}.os")
        if os_name not in LEG_OS:
            raise RegisterError(f"{where}.os must be one of {sorted(LEG_OS)}")
        python = entry.get("python")
        pythons: tuple[str, ...] = ()
        if python is not None:
            pythons = (
                tuple(_string(item, f"{where}.python[]") for item in python)
                if isinstance(python, list)
                else (_string(python, f"{where}.python"),)
            )
            for value in pythons:
                parse_version(value, f"{where}.python")
        git = entry.get("git_version")
        gits: tuple[str, ...] = ()
        if git is not None:
            gits = (
                tuple(_string(item, f"{where}.git_version[]") for item in git)
                if isinstance(git, list)
                else (_string(git, f"{where}.git_version"),)
            )
            for value in gits:
                parse_version(value, f"{where}.git_version")
        junit = entry.get("junit")
        if not isinstance(junit, list) or not junit:
            raise RegisterError(f"{where}.junit must be a non-empty list of file names")
        legs.append(
            Leg(
                name=_string(name, "leg name"),
                os=os_name,
                pythons=pythons,
                gits=gits,
                junit=tuple(_string(item, f"{where}.junit[]") for item in junit),
            )
        )
    return tuple(legs)


@dataclass(frozen=True)
class Skip:
    file: str
    test: str
    param: str
    nodeid: str


def _case_file(classname: str) -> str:
    if classname.endswith(".py"):
        return classname
    return classname.replace(".", "/") + ".py"


def read_junit(path: Path) -> tuple[list[Skip], list[str], list[str]]:
    """``(skips, anomalies, failures)`` for one JUnit file.

    A ``<skipped>`` testcase is a skip unless the same testcase also carries a failure or an
    error; such a testcase is reported as an anomaly instead, so it can neither satisfy an
    entry nor hide a broken run.
    """
    try:
        # Input is our own JUnit artifact from an earlier job in this run, not user data.
        root = ET.parse(path).getroot()  # noqa: S314
    except (OSError, ET.ParseError) as error:
        raise RegisterError(f"cannot parse {path}: {error}") from error
    if not list(root.iter("testsuite")):
        raise RegisterError(f"{path} has no testsuite element")
    skips: list[Skip] = []
    anomalies: list[str] = []
    failures: list[str] = []
    for case in root.iter("testcase"):
        classname = case.get("classname", "")
        name = case.get("name", "")
        if not classname or not name:
            raise RegisterError(f"{path} has a testcase without classname or name")
        test, _sep, rest = name.partition("[")
        param = rest[:-1] if _sep and rest.endswith("]") else ("[" + rest if _sep else "")
        file = _case_file(classname)
        nodeid = f"{file}::{name}"
        failed = case.find("failure") is not None or case.find("error") is not None
        if failed:
            failures.append(nodeid)
        if case.find("skipped") is not None:
            if failed:
                anomalies.append(nodeid)
            else:
                skips.append(Skip(file=file, test=test, param=param, nodeid=nodeid))
    return skips, anomalies, failures


def check(
    directory: Path,
    manifest: Path,
    register: Path,
    event: str = "pull_request",
    summary: Path | None = None,
) -> int:
    entries = load_register(register)
    legs = load_legs(manifest, event)
    per_leg: dict[str, dict[str, int]] = {}
    problems: list[str] = []
    anomalies: list[str] = []
    failures: list[str] = []
    matched_by_leg: dict[str, set[str]] = {leg.name: set() for leg in legs}
    unmatched: list[str] = []
    ambiguous: list[str] = []

    for leg in legs:
        counts = {"skips": 0, "matched": 0, "unmatched": 0}
        for name in leg.junit:
            path = directory / name
            if not path.is_file():
                problems.append(f"{leg.name}: missing JUnit file {name}")
                continue
            skips, leg_anomalies, leg_failures = read_junit(path)
            anomalies.extend(f"{leg.name}: {nodeid}" for nodeid in leg_anomalies)
            failures.extend(f"{leg.name}: {nodeid}" for nodeid in leg_failures)
            for skip in skips:
                counts["skips"] += 1
                hits = [
                    entry
                    for entry in entries
                    if entry.allows(leg, skip.file, skip.test, skip.param)
                ]
                if not hits:
                    counts["unmatched"] += 1
                    unmatched.append(f"{leg.name}: {skip.nodeid}")
                elif len(hits) > 1:
                    counts["unmatched"] += 1
                    ids = ", ".join(sorted(entry.id for entry in hits))
                    ambiguous.append(f"{leg.name}: {skip.nodeid} matches [{ids}]")
                else:
                    counts["matched"] += 1
                    matched_by_leg[leg.name].add(hits[0].id)
        per_leg[leg.name] = counts

    # Per entry and per leg: an entry that claims a leg must be observed on that leg. An
    # entry observed on one leg should narrow its legs; that register edit is the review.
    stale = [
        f"{entry.id} ({leg.name})"
        for leg in legs
        for entry in entries
        if not entry.optional and entry.applies_to(leg) and entry.id not in matched_by_leg[leg.name]
    ]

    print(f"{'leg':<20} {'skips':>6} {'matched':>8} {'unmatched':>10}")
    summary_rows = [
        f"### CI leg skip identities ({event})",
        "",
        "| Leg | OS | Python | git | Skips | Matched | Unmatched |",
        "|---|---|---|---|---:|---:|---:|",
    ]
    for leg in legs:
        counts = per_leg[leg.name]
        print(
            f"{leg.name:<20} {counts['skips']:>6} {counts['matched']:>8} {counts['unmatched']:>10}"
        )
        summary_rows.append(
            f"| {leg.name} | {leg.os} | {', '.join(leg.pythons) or '-'} | "
            f"{', '.join(leg.gits) or '-'} | {counts['skips']} | {counts['matched']} | "
            f"{counts['unmatched']} |"
        )
    if summary is not None:
        with summary.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(summary_rows) + "\n\n")

    def show(label: str, items: list[str]) -> None:
        print(f"{label} ({len(items)}):", file=sys.stderr)
        for item in items[:PRINT_LIMIT]:
            print(f"  {item}", file=sys.stderr)
        if len(items) > PRINT_LIMIT:
            print(f"  ... and {len(items) - PRINT_LIMIT} more", file=sys.stderr)

    if unmatched:
        show("skips with no register entry", unmatched)
    if ambiguous:
        show("skips matching more than one register entry", ambiguous)
    if stale:
        show("required register entries with no matching skip on a claimed leg", stale)
    if anomalies:
        show("testcases both skipped and failing/erroring", anomalies)
    if failures:
        show("failing or erroring testcases", failures)
    if problems:
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
    if unmatched or ambiguous or stale or anomalies or failures or problems:
        print("skip register failed:", file=sys.stderr)
        return 1
    print(f"ok: every skip matches exactly one of {len(entries)} register entries")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", type=Path, required=True, help="directory of JUnit XML files")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--register", type=Path, default=DEFAULT_REGISTER)
    parser.add_argument(
        "--event",
        default="pull_request",
        help="CI event whose legs are expected (pull_request, push, schedule, workflow_dispatch)",
    )
    parser.add_argument(
        "--summary", type=Path, default=None, help="append a markdown per-leg table to this file"
    )
    args = parser.parse_args(argv)
    try:
        return check(args.dir, args.manifest, args.register, args.event, args.summary)
    except RegisterError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
