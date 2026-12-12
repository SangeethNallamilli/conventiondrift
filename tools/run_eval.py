#!/usr/bin/env python3
"""Evaluation harness for the T-053 eval set (CON-33 slice C1). Test tooling, not shipped.

The harness reads ``eval/manifest.json`` (schema in ``eval/OUTPUT-SCHEMA.md``), runs
``python -m conventiondrift scan`` once per entry in a subprocess, compares the report
against the labels, writes ``eval/output.json`` and enforces the AC-N1.2 / AC-N1.3
release floors.

Exit status:
  0  the floors pass and the eval set is sound
  1  the numbers fail a floor, or a tool run failed (numbers are still reported)
  2  the eval set is defective (schema, unmatched report rule, unused label) or usage
     failed; the defects are listed in the output file

``scan`` is the only run mode in v1. It is deterministic from the working tree, needs no
base revision, and still exercises every verdict. A later entry that genuinely needs a
base comparison sets ``mode: check`` in the manifest; this harness does not silently
invent that mode.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

SCHEMA_VERSION: Final = 1
CHECKERS: Final = (
    "logging",
    "http-client",
    "test-framework",
    "money",
    "string-format",
    "exceptions",
    "type-hints",
    "package-manager",
)
VERDICTS: Final = (
    "Holds",
    "Stale",
    "Migrating",
    "Contested",
    "Insufficient data",
    "Not verifiable",
)
KINDS: Final = ("synthetic", "real")
MODES: Final = ("scan",)

MIN_COMBINED_STALE: Final = 20
MIN_SYNTHETIC_STALE_FIXTURES: Final = 20
PRECISION_FLOOR: Final = 95
RECALL_FLOOR: Final = 70

# CON-33 B pre-registered floors. They apply to the blind real repositories only;
# the adjudicated audit repositories are a separate record and never enter this count.
B_REAL_LABELS_TOTAL: Final = 120
B_REAL_STALE_LABELS: Final = 20
B_REAL_STALE_REPOS: Final = 10
B_REAL_LABELS_PER_REPO: Final = 2

_SHA = re.compile(r"[0-9a-f]{40}")
_WS = re.compile(r"[ \t\r\n]+")
TIMEOUT_S: Final = 900

Runner = Callable[[Mapping[str, Any], Path], Mapping[str, Any]]


class RunFailure(Exception):
    """One entry could not be run or its report could not be read."""


class RealSetRecordMissing(Exception):
    """A manifest with real entries has no committed blind-selection record."""


def _norm(text: str) -> str:
    """Whitespace-normalise a rule sentence (the shared contract's comparison key)."""
    return _WS.sub(" ", text).strip()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_parts(identifier: str) -> tuple[str, ...]:
    """Path segments for a real entry id; refuse absolute or escaping ids."""
    parts = tuple(part for part in identifier.split("/") if part)
    if not parts or any(part in (".", "..") for part in parts):
        raise ValueError("entry id is not a safe relative path")
    return parts


def load_manifest(path: Path) -> tuple[dict[str, Any] | None, bytes, list[str]]:
    """Read the manifest bytes and JSON; load errors are eval-set defects."""
    try:
        raw = path.read_bytes()
    except OSError:
        return None, b"", ["cannot read the manifest"]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, raw, ["the manifest is not valid UTF-8"]
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None, raw, ["the manifest is not valid JSON"]
    if not isinstance(data, dict):
        return None, raw, ["the manifest root must be an object"]
    return data, raw, []


def validate_manifest(
    manifest: Mapping[str, Any], *, repo_root: Path | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (valid entries, defects). Each invalid entry is excluded and named."""
    defects: list[dict[str, Any]] = []
    if manifest.get("schema_version") != SCHEMA_VERSION:
        defects.append(
            {
                "entry": None,
                "kind": "manifest_defect",
                "detail": f"schema_version must be {SCHEMA_VERSION}",
            }
        )
    raw_entries = manifest.get("entries")
    if not isinstance(raw_entries, list):
        defects.append(
            {"entry": None, "kind": "manifest_defect", "detail": "entries must be a list"}
        )
        return [], defects
    if not raw_entries:
        defects.append(
            {"entry": None, "kind": "manifest_defect", "detail": "entries must not be empty"}
        )
        return [], defects

    valid: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, entry in enumerate(raw_entries):
        label = f"entries[{index}]"
        if not isinstance(entry, Mapping):
            defects.append(
                {"entry": None, "kind": "manifest_defect", "detail": f"{label} must be an object"}
            )
            continue
        eid = entry.get("id")
        if not isinstance(eid, str) or not eid:
            defects.append(
                {"entry": None, "kind": "manifest_defect", "detail": f"{label} has no id"}
            )
            continue
        problems = _entry_problems(entry, repo_root=repo_root)
        if eid in seen_ids:
            problems.append("duplicate entry id")
        if problems:
            for problem in problems:
                defects.append(
                    {"entry": eid, "kind": "manifest_defect", "detail": f"{eid}: {problem}"}
                )
            continue
        seen_ids.add(eid)
        valid.append(entry)
    return valid, defects


def _entry_problems(entry: Mapping[str, Any], *, repo_root: Path | None = None) -> list[str]:
    """Schema problems for one entry, in a stable order."""
    problems: list[str] = []
    kind = entry.get("kind")
    if kind not in KINDS:
        problems.append("kind must be synthetic or real")
    mode = entry.get("mode")
    if mode not in MODES:
        problems.append("mode must be scan for v1")
    if kind == "real":
        identifier = entry.get("id")
        try:
            _safe_parts(str(identifier))
        except ValueError:
            problems.append("a real entry id must be a safe relative path")
        url = entry.get("url")
        if not isinstance(url, str) or not url:
            problems.append("a real entry needs a url")
        sha = entry.get("sha")
        if not isinstance(sha, str) or _SHA.fullmatch(sha) is None:
            problems.append("a real entry needs a 40-hex sha")
    if kind == "synthetic":
        path = entry.get("path")
        if not isinstance(path, str) or not path:
            problems.append("a synthetic entry needs a path")
        elif Path(path).is_absolute() or any(part == ".." for part in Path(path).parts):
            problems.append("a synthetic path must be relative and may not escape the repo")
        elif repo_root is not None and not (repo_root / path).is_dir():
            problems.append("fixture path does not exist")

    files = entry.get("instruction_files")
    if (
        not isinstance(files, list)
        or not files
        or any(not isinstance(item, str) or not item for item in files)
    ):
        problems.append("instruction_files must be a non-empty list of paths")

    labels = entry.get("labels")
    if not isinstance(labels, list) or not labels:
        problems.append("labels must be a non-empty list")
        labels = []
    keys: set[tuple[str | None, str, str]] = set()
    for index, label in enumerate(labels):
        where = f"labels[{index}]"
        if not isinstance(label, Mapping):
            problems.append(f"{where} must be an object")
            continue
        checker = label.get("checker")
        file_name = label.get("file")
        rule_text = label.get("rule_text")
        expected = label.get("expected")
        if checker is not None and checker not in CHECKERS:
            problems.append(f"{where}.checker must be one of the eight checker ids or null")
        if not isinstance(file_name, str) or not file_name or Path(file_name).is_absolute():
            problems.append(f"{where}.file must be a relative path")
        elif isinstance(files, list) and file_name not in files:
            problems.append(f"{where}.file is not listed in instruction_files")
        if not isinstance(rule_text, str) or not _norm(rule_text):
            problems.append(f"{where}.rule_text must be a non-empty string")
        if expected not in VERDICTS:
            problems.append(f"{where}.expected is not one of the six verdicts")
        if (
            (checker is None or isinstance(checker, str))
            and isinstance(file_name, str)
            and isinstance(rule_text, str)
        ):
            key = (checker, file_name, _norm(rule_text))
            if key in keys:
                problems.append(f"{where} duplicates another label key")
            keys.add(key)

    provenance = entry.get("label_provenance")
    if not isinstance(provenance, Mapping):
        problems.append("label_provenance must be an object")
    else:
        if provenance.get("blind") is not True:
            problems.append("label_provenance.blind must be true")
        for field in ("labeled_by", "labeled_at", "method"):
            if not isinstance(provenance.get(field), str) or not provenance.get(field):
                problems.append(f"label_provenance.{field} must be a non-empty string")
    return problems


def eval_set_version(manifest_path: Path, raw: bytes, repo_root: Path) -> dict[str, Any]:
    """The commit the harness runs at, the manifest bytes' hash, and whether it is dirty."""
    commit: str | None = None
    dirty: bool | None = None
    try:
        found = subprocess.run(  # noqa: S603 - argv list, no shell
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"],  # noqa: S607 - git on PATH
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        found = None
    if found is not None and found.returncode == 0:
        commit = found.stdout.strip() or None
    if commit is not None:
        try:
            relative = manifest_path.resolve().relative_to(repo_root.resolve()).as_posix()
        except ValueError:
            dirty = None
        else:
            try:
                shown = subprocess.run(  # noqa: S603 - argv list, no shell
                    ["git", "-C", str(repo_root), "show", f"{commit}:{relative}"],  # noqa: S607
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                dirty = None
            else:
                dirty = shown.returncode != 0 or _sha256(shown.stdout) != _sha256(raw)
    return {
        "commit": commit,
        "manifest_sha256": _sha256(raw),
        "manifest_dirty": dirty,
    }


@dataclass(frozen=True)
class Paths:
    """Where the harness reads the eval set and writes its output."""

    repo_root: Path
    manifest: Path
    out: Path
    work_dir: Path


def _target(entry: Mapping[str, Any], repo_root: Path, work_dir: Path) -> Path:
    if entry["kind"] == "synthetic":
        return repo_root / str(entry["path"])
    return work_dir.joinpath(*_safe_parts(str(entry["id"])))


def _git(args: Sequence[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - argv list, no shell
        ["git", *args],  # noqa: S607 - git on PATH
        cwd=None if cwd is None else str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TIMEOUT_S,
        check=False,
    )


def _head_sha(target: Path) -> str | None:
    heads = _git(["rev-parse", "HEAD"], cwd=target)
    return heads.stdout.strip() if heads.returncode == 0 else None


def prepare_entry(entry: Mapping[str, Any], target: Path, *, allow_clone: bool) -> None:
    """Make a real checkout match the pinned SHA; synthetic entries only need to exist.

    Cloning and fetching are opt-in (``--allow-clone``) so tests and CI never touch the
    network by accident. The pinned SHA is verified after every path.
    """
    if entry["kind"] == "synthetic":
        if not target.is_dir():
            raise RunFailure(f"fixture path does not exist: {entry['path']}")
        return
    sha = str(entry["sha"])
    if not target.exists():
        if not allow_clone:
            raise RunFailure("checkout missing; pass --allow-clone to create it")
        target.parent.mkdir(parents=True, exist_ok=True)
        cloned = _git(["clone", "--quiet", "--no-checkout", str(entry["url"]), str(target)])
        if cloned.returncode != 0:
            raise RunFailure("git clone failed")
    elif not (target / ".git").exists():
        raise RunFailure("checkout exists but is not a git repository")
    if _head_sha(target) != sha:
        if not allow_clone:
            raise RunFailure("checkout is at a different revision; pass --allow-clone to update")
        fetched = _git(["fetch", "--quiet", "origin", sha], cwd=target)
        if fetched.returncode != 0 and _git(["fetch", "--quiet", "origin"], cwd=target).returncode:
            raise RunFailure("git fetch failed")
    # A ``--no-checkout`` clone can already point HEAD at the pinned SHA while
    # the working tree is empty, so materialise the tree even when HEAD matches.
    # The checkout is idempotent for a clean checkout that is already there.
    switched = _git(["checkout", "--quiet", "--detach", sha], cwd=target)
    if switched.returncode != 0:
        raise RunFailure("git checkout of the pinned SHA failed")
    if _head_sha(target) != sha:
        raise RunFailure("checkout does not match the pinned SHA")


def _tool_env(repo_root: Path) -> dict[str, str]:
    """A hermetic child environment that resolves the checkout, not an installed copy."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("CONVENTIONDRIFT", "INPUT_"))
    }
    env.update({"PYTHONPATH": str(repo_root / "src"), "PYTHONUTF8": "1", "TZ": "UTC"})
    return env


def scan_runner(repo_root: Path) -> Runner:
    """The production runner: one real CLI subprocess per entry, no in-process import."""

    def run(entry: Mapping[str, Any], target: Path) -> Mapping[str, Any]:
        with tempfile.TemporaryDirectory(prefix="conventiondrift-eval-") as tmp:
            report_path = Path(tmp) / "report.json"
            try:
                completed = subprocess.run(  # noqa: S603 - argv list, no shell
                    [
                        sys.executable,
                        "-m",
                        "conventiondrift",
                        "scan",
                        "--repo",
                        str(target),
                        "--format",
                        "json",
                        "--output",
                        str(report_path),
                    ],
                    cwd=str(repo_root),
                    env=_tool_env(repo_root),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=TIMEOUT_S,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                raise RunFailure("the tool timed out") from None
            if completed.returncode != 0:
                raise RunFailure(f"the tool exited with status {completed.returncode}")
            try:
                return json.loads(report_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                raise RunFailure("the tool did not write a readable JSON report") from None

    return run


def report_rules(report: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The report's rules as comparison rows; a malformed report fails the run."""
    if not isinstance(report, Mapping) or not isinstance(report.get("rules"), list):
        raise RunFailure("the report has no rules list")
    if report.get("internal_errors"):
        raise RunFailure("the tool reported internal errors")
    rows: list[dict[str, Any]] = []
    for rule in report["rules"]:
        if not isinstance(rule, Mapping):
            raise RunFailure("a report rule is not an object")
        checker = rule.get("checker")
        file_name = rule.get("file")
        text = rule.get("text")
        head = rule.get("head")
        if checker is not None and (not isinstance(checker, str) or checker not in CHECKERS):
            raise RunFailure("a report rule has an unknown checker")
        if not isinstance(file_name, str) or not file_name:
            raise RunFailure("a report rule has no file")
        if not isinstance(text, str) or not _norm(text):
            raise RunFailure("a report rule has no rule text")
        if not isinstance(head, Mapping) or head.get("verdict") not in VERDICTS:
            raise RunFailure("a report rule has no known head verdict")
        rows.append(
            {
                "checker": checker,
                "file": file_name,
                "rule_text": _norm(text),
                "verdict": str(head["verdict"]),
            }
        )
    return rows


def _key(checker: str | None, file_name: str, rule_text: str) -> tuple[str | None, str, str]:
    return (checker, file_name, _norm(rule_text))


def match_entry(entry: Mapping[str, Any], report: Mapping[str, Any]) -> dict[str, Any]:
    """Compare one report against one entry's labels; defects never get skipped."""
    rows = report_rules(report)
    by_rule: dict[tuple[str | None, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_rule[_key(row["checker"], row["file"], row["rule_text"])].append(row)
    by_label: dict[tuple[str | None, str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for label in entry["labels"]:
        checker = label["checker"]
        by_label[
            _key(
                checker if checker is None else str(checker),
                str(label["file"]),
                str(label["rule_text"]),
            )
        ].append(label)

    unmatched: list[dict[str, Any]] = []
    duplicate_rules: list[dict[str, Any]] = []
    for key, found_rows in by_rule.items():
        if len(found_rows) > 1:
            duplicate_rules.append(
                {
                    "checker": key[0],
                    "file": key[1],
                    "rule_text": key[2],
                    "verdict": found_rows[0]["verdict"],
                }
            )
        if key not in by_label:
            for row in found_rows:
                unmatched.append(
                    {
                        "checker": row["checker"],
                        "file": row["file"],
                        "rule_text": row["rule_text"],
                        "verdict": row["verdict"],
                    }
                )

    labels_out: list[dict[str, Any]] = []
    unused: list[dict[str, Any]] = []
    for key, found_labels in by_label.items():
        for label in found_labels:
            found_rows = by_rule.get(key, [])
            if not found_rows:
                unused.append(
                    {
                        "checker": key[0],
                        "file": key[1],
                        "rule_text": key[2],
                        "expected": str(label["expected"]),
                    }
                )
                continue
            actual = found_rows[0]["verdict"]
            labels_out.append(
                {
                    "checker": key[0],
                    "file": key[1],
                    "rule_text": key[2],
                    "expected": str(label["expected"]),
                    "actual": actual,
                    "correct": actual == str(label["expected"]),
                }
            )

    labels_out.sort(key=lambda item: (str(item["checker"] or ""), item["file"], item["rule_text"]))
    unmatched.sort(key=lambda item: (str(item["checker"] or ""), item["file"], item["rule_text"]))
    unused.sort(key=lambda item: (str(item["checker"] or ""), item["file"], item["rule_text"]))
    duplicate_rules.sort(
        key=lambda item: (str(item["checker"] or ""), item["file"], item["rule_text"])
    )

    stale_verdicts = sum(1 for row in rows if row["verdict"] == "Stale")
    correct_stale = sum(
        1 for label in labels_out if label["actual"] == "Stale" and label["expected"] == "Stale"
    )
    stale_labels = [label for label in labels_out if label["expected"] == "Stale"]
    stale_unused = [label for label in unused if label["expected"] == "Stale"]
    synthetic_fixture = entry["kind"] == "synthetic" and bool(stale_labels or stale_unused)
    synthetic_recovered = (
        synthetic_fixture
        and not stale_unused
        and all(label["actual"] == "Stale" for label in stale_labels)
    )
    return {
        "id": str(entry["id"]),
        "kind": str(entry["kind"]),
        "mode": str(entry["mode"]),
        "labels": labels_out,
        "unmatched_report_rules": unmatched,
        "unused_labels": unused,
        "duplicate_report_rules": duplicate_rules,
        "stale_verdicts": stale_verdicts,
        "correct_stale_verdicts": correct_stale,
        "_stale_label_count": len(stale_labels) + len(stale_unused),
        "_stale_label_hits": sum(1 for label in stale_labels if label["actual"] == "Stale"),
        "_synthetic_stale_fixture": synthetic_fixture,
        "_synthetic_stale_recovered": synthetic_recovered,
    }


def _percent(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(100 * numerator / denominator, 6)


def _below(numerator: int, denominator: int, floor: int) -> bool:
    """Integer comparison, so a percentage boundary cannot drift through a float."""
    return denominator == 0 or numerator * 100 < floor * denominator


def compute_metrics(results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Stale precision (combined, real, synthetic) and synthetic Stale recall."""
    buckets = {
        "combined": {"stale_verdicts": 0, "correct_stale_verdicts": 0},
        "real": {"stale_verdicts": 0, "correct_stale_verdicts": 0},
        "synthetic": {"stale_verdicts": 0, "correct_stale_verdicts": 0},
    }
    for result in results:
        for name in ("combined", str(result["kind"])):
            buckets[name]["stale_verdicts"] += int(result["stale_verdicts"])
            buckets[name]["correct_stale_verdicts"] += int(result["correct_stale_verdicts"])
    for bucket in buckets.values():
        bucket["precision_percent"] = _percent(
            bucket["correct_stale_verdicts"], bucket["stale_verdicts"]
        )

    stale_fixtures = sum(1 for result in results if result["_synthetic_stale_fixture"])
    recovered = sum(1 for result in results if result["_synthetic_stale_recovered"])
    stale_labels = sum(int(result["_stale_label_count"]) for result in results)
    recovered_labels = sum(int(result["_stale_label_hits"]) for result in results)
    ambiguous_labels = sum(
        1 for result in results for label in result["labels"] if label["checker"] is None
    )
    ambiguous_entries = sum(
        1 for result in results if any(label["checker"] is None for label in result["labels"])
    )
    return {
        "precision": buckets,
        "recall": {
            "synthetic": {
                "stale_fixtures": stale_fixtures,
                "recovered": recovered,
                "recall_percent": _percent(recovered, stale_fixtures),
                "stale_labels": stale_labels,
                "recovered_labels": recovered_labels,
                "label_recall_percent": _percent(recovered_labels, stale_labels),
            }
        },
        "ambiguous": {
            "labels": ambiguous_labels,
            "entries": ambiguous_entries,
        },
    }


def real_blind_metrics(manifest: Mapping[str, Any], *, repo_root: Path) -> dict[str, Any] | None:
    """Count the B floors over the blind real repositories.

    The denominator is the committed selection minus the adjudicated audit
    repositories, not the entries that happened to run. A selected repository
    with no recognisable rule is counted with zero labels instead of being
    dropped, so a zero-label repository cannot hide from the per-repository
    floor. Returns ``None`` for a synthetic-only manifest.
    """
    raw_entries = manifest.get("entries")
    if not isinstance(raw_entries, list):
        return None
    real_entries = [
        entry for entry in raw_entries if isinstance(entry, Mapping) and entry.get("kind") == "real"
    ]
    if not real_entries:
        return None
    real_dir = repo_root / "eval" / "real"
    selection_path = real_dir / "selection.json"
    audit_path = real_dir / "labels" / "audit-3.json"
    if not selection_path.is_file() or not audit_path.is_file():
        raise RealSetRecordMissing(
            "real entries exist but eval/real/selection.json or "
            "eval/real/labels/audit-3.json is missing"
        )
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    audit_ids = {str(entry["id"]) for entry in audit.get("entries", [])}
    blind_ids = [
        f"real/{item['full_name']}"
        for item in selection.get("selected", [])
        if f"real/{item['full_name']}" not in audit_ids
    ]
    labels_by_id = {str(entry["id"]): list(entry.get("labels", [])) for entry in real_entries}

    labels_total = 0
    stale_labels_total = 0
    stale_repos = 0
    repos_meeting_floor = 0
    shortfalls: list[dict[str, Any]] = []
    for identifier in blind_ids:
        labels = labels_by_id.get(identifier, [])
        count = len(labels)
        stale = sum(1 for label in labels if str(label["expected"]) == "Stale")
        labels_total += count
        stale_labels_total += stale
        stale_repos += 1 if stale else 0
        if count >= B_REAL_LABELS_PER_REPO:
            repos_meeting_floor += 1
        else:
            shortfalls.append({"repo": identifier.removeprefix("real/"), "labels": count})
    shortfalls.sort(key=lambda item: str(item["repo"]))
    return {
        "repos_total": len(blind_ids),
        "labels_total": labels_total,
        "stale_labels_total": stale_labels_total,
        "stale_repos": stale_repos,
        "labels_per_repo_floor": B_REAL_LABELS_PER_REPO,
        "repos_meeting_labels_per_repo_floor": repos_meeting_floor,
        "shortfalls": shortfalls,
    }


def _real_blind_failures(real_blind: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Name every missed B floor; values are published, never rounded or tuned."""
    failures: list[dict[str, Any]] = []
    if int(real_blind["labels_total"]) < B_REAL_LABELS_TOTAL:
        failures.append(
            {
                "code": "real_labels_total_floor",
                "required": B_REAL_LABELS_TOTAL,
                "actual": int(real_blind["labels_total"]),
            }
        )
    if int(real_blind["stale_labels_total"]) < B_REAL_STALE_LABELS:
        failures.append(
            {
                "code": "real_stale_labels_floor",
                "required": B_REAL_STALE_LABELS,
                "actual": int(real_blind["stale_labels_total"]),
            }
        )
    if int(real_blind["stale_repos"]) < B_REAL_STALE_REPOS:
        failures.append(
            {
                "code": "real_stale_repos_floor",
                "required": B_REAL_STALE_REPOS,
                "actual": int(real_blind["stale_repos"]),
            }
        )
    if int(real_blind["repos_meeting_labels_per_repo_floor"]) < int(real_blind["repos_total"]):
        failures.append(
            {
                "code": "real_labels_per_repo_floor",
                "required": int(real_blind["repos_total"]),
                "actual": int(real_blind["repos_meeting_labels_per_repo_floor"]),
                "minimum_per_repo": B_REAL_LABELS_PER_REPO,
                "shortfalls": list(real_blind["shortfalls"]),
            }
        )
    return failures


def gate(
    metrics: Mapping[str, Any],
    *,
    defects: int,
    run_errors: int,
    real_blind: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Apply the AC-N1.2 / AC-N1.3 floors and the B real-only floors.

    ``real_blind`` carries the counts from :func:`real_blind_metrics`; when it
    is ``None`` the run has no real slice and the B floors do not apply.
    """
    precision = metrics["precision"]["combined"]
    recall = metrics["recall"]["synthetic"]
    failures: list[dict[str, Any]] = []
    stale = int(precision["stale_verdicts"])
    correct = int(precision["correct_stale_verdicts"])
    fixtures = int(recall["stale_fixtures"])
    recovered = int(recall["recovered"])
    if stale < MIN_COMBINED_STALE:
        failures.append(
            {
                "code": "combined_stale_floor",
                "required": MIN_COMBINED_STALE,
                "actual": stale,
            }
        )
    if fixtures < MIN_SYNTHETIC_STALE_FIXTURES:
        failures.append(
            {
                "code": "synthetic_stale_floor",
                "required": MIN_SYNTHETIC_STALE_FIXTURES,
                "actual": fixtures,
            }
        )
    if _below(correct, stale, PRECISION_FLOOR):
        failures.append(
            {
                "code": "precision_floor",
                "required": PRECISION_FLOOR,
                "actual": _percent(correct, stale),
            }
        )
    if _below(recovered, fixtures, RECALL_FLOOR):
        failures.append(
            {
                "code": "recall_floor",
                "required": RECALL_FLOOR,
                "actual": _percent(recovered, fixtures),
            }
        )
    floors: dict[str, Any] = {
        "combined_stale_verdicts": MIN_COMBINED_STALE,
        "synthetic_stale_fixtures": MIN_SYNTHETIC_STALE_FIXTURES,
        "precision_percent": PRECISION_FLOOR,
        "recall_percent": RECALL_FLOOR,
    }
    if real_blind is not None:
        failures.extend(_real_blind_failures(real_blind))
        floors.update(
            {
                "real_labels_total": B_REAL_LABELS_TOTAL,
                "real_stale_labels": B_REAL_STALE_LABELS,
                "real_stale_repos": B_REAL_STALE_REPOS,
                "real_labels_per_repo": B_REAL_LABELS_PER_REPO,
            }
        )
    failures.sort(key=lambda item: str(item["code"]))
    passed = not failures and defects == 0 and run_errors == 0
    checked: dict[str, Any] = {"passed": passed, "failures": failures, "floors": floors}
    if real_blind is not None:
        checked["real_set"] = dict(real_blind)
    return checked


def _public_entry(result: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": result["id"],
        "kind": result["kind"],
        "mode": result["mode"],
        "labels": result["labels"],
        "unmatched_report_rules": result["unmatched_report_rules"],
        "unused_labels": result["unused_labels"],
        "duplicate_report_rules": result["duplicate_report_rules"],
        "stale_verdicts": result["stale_verdicts"],
        "correct_stale_verdicts": result["correct_stale_verdicts"],
        "synthetic_stale_fixture": result["_synthetic_stale_fixture"],
        "synthetic_stale_recovered": result["_synthetic_stale_recovered"],
    }


def evaluate(
    manifest_path: Path,
    *,
    runner: Runner | None = None,
    repo_root: Path | None = None,
    work_dir: Path | None = None,
    allow_clone: bool = False,
) -> tuple[dict[str, Any], int]:
    """Evaluate one manifest and return (output document, exit status). Writes nothing."""
    root = Path(__file__).resolve().parents[1] if repo_root is None else repo_root
    checkouts = root / "eval" / "checkouts" if work_dir is None else work_dir
    manifest_path = Path(manifest_path)
    manifest, raw, load_errors = load_manifest(manifest_path)
    defects: list[dict[str, Any]] = [
        {"entry": None, "kind": "manifest_defect", "detail": detail} for detail in load_errors
    ]
    valid: list[dict[str, Any]] = []
    if manifest is not None:
        valid, schema_defects = validate_manifest(manifest, repo_root=root)
        defects.extend(schema_defects)

    run_errors: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    run = runner if runner is not None else scan_runner(root)
    for entry in valid:
        target = _target(entry, root, checkouts)
        try:
            prepare_entry(entry, target, allow_clone=allow_clone)
            report = run(entry, target)
            result = match_entry(entry, report)
        except RunFailure as exc:
            run_errors.append({"entry": str(entry["id"]), "detail": str(exc)})
            continue
        results.append(result)
        for item in result["unmatched_report_rules"]:
            defects.append(
                {
                    "entry": result["id"],
                    "kind": "unmatched_report_rule",
                    "checker": item["checker"],
                    "file": item["file"],
                    "rule_text": item["rule_text"],
                    "verdict": item["verdict"],
                }
            )
        for item in result["unused_labels"]:
            defects.append(
                {
                    "entry": result["id"],
                    "kind": "unused_label",
                    "checker": item["checker"],
                    "file": item["file"],
                    "rule_text": item["rule_text"],
                    "expected": item["expected"],
                }
            )
        for item in result["duplicate_report_rules"]:
            defects.append(
                {
                    "entry": result["id"],
                    "kind": "duplicate_report_rule",
                    "checker": item["checker"],
                    "file": item["file"],
                    "rule_text": item["rule_text"],
                }
            )

    if manifest is None:
        real_blind: dict[str, Any] | None = None
    else:
        try:
            real_blind = real_blind_metrics(manifest, repo_root=root)
        except RealSetRecordMissing as exc:
            defects.append(
                {
                    "entry": None,
                    "kind": "real_set_record_missing",
                    "detail": str(exc),
                }
            )
            real_blind = None
    defects.sort(
        key=lambda item: (
            str(item.get("entry") or ""),
            str(item["kind"]),
            str(item.get("checker") or ""),
            str(item.get("file") or ""),
            str(item.get("rule_text") or ""),
            str(item.get("detail") or ""),
        )
    )
    run_errors.sort(key=lambda item: (item["entry"], item["detail"]))
    results.sort(key=lambda item: item["id"])
    metrics = compute_metrics(results)
    checked = gate(
        metrics,
        defects=len(defects),
        run_errors=len(run_errors),
        real_blind=real_blind,
    )
    document: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "eval_set": eval_set_version(manifest_path, raw, root),
        "totals": {
            "entries": len(results),
            "synthetic": sum(1 for result in results if result["kind"] == "synthetic"),
            "real": sum(1 for result in results if result["kind"] == "real"),
        },
        "entries": [_public_entry(result) for result in results],
        "defects": defects,
        "run_errors": run_errors,
        "metrics": metrics,
        "gate": checked,
    }
    if defects:
        status = 2
    elif run_errors or not checked["passed"]:
        status = 1
    else:
        status = 0
    return document, status


def checkout_all(
    manifest_path: Path,
    *,
    repo_root: Path | None = None,
    work_dir: Path | None = None,
    allow_clone: bool = False,
) -> tuple[dict[str, Any], int]:
    """Prepare real checkouts without running the tool or writing output.json."""
    root = Path(__file__).resolve().parents[1] if repo_root is None else repo_root
    checkouts = root / "eval" / "checkouts" if work_dir is None else work_dir
    manifest, _raw, load_errors = load_manifest(Path(manifest_path))
    defects: list[dict[str, Any]] = [
        {"entry": None, "kind": "manifest_defect", "detail": detail} for detail in load_errors
    ]
    valid: list[dict[str, Any]] = []
    if manifest is not None:
        valid, schema_defects = validate_manifest(manifest, repo_root=root)
        defects.extend(schema_defects)
    prepared: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    for entry in valid:
        if entry["kind"] != "real":
            continue
        target = _target(entry, root, checkouts)
        try:
            prepare_entry(entry, target, allow_clone=allow_clone)
        except RunFailure as exc:
            errors.append({"entry": str(entry["id"]), "detail": str(exc)})
        else:
            prepared.append({"id": str(entry["id"]), "status": "ready"})
    prepared.sort(key=lambda item: item["id"])
    errors.sort(key=lambda item: (item["entry"], item["detail"]))
    document = {"checkouts": prepared, "errors": errors, "manifest_errors": len(defects)}
    if defects:
        status = 2
    elif errors:
        status = 1
    else:
        status = 0
    return document, status


def render_output(document: Mapping[str, Any]) -> str:
    """Canonical bytes: sorted keys, two-space indent, LF, one final newline."""
    body = json.dumps(document, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False)
    return body + "\n"


def write_output(path: Path, document: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_output(document), encoding="utf-8", newline="\n")


def _display(path: Path, repo_root: Path) -> str | None:
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return None


def _fmt_percent(value: Any) -> str:
    return "n/a" if value is None else f"{float(value):.2f}%"


def human_summary(document: Mapping[str, Any], status: int, out: str | None) -> str:
    metrics = document["metrics"]
    combined = metrics["precision"]["combined"]
    real = metrics["precision"]["real"]
    synthetic = metrics["precision"]["synthetic"]
    recall = metrics["recall"]["synthetic"]
    lines = [
        "conventiondrift eval: "
        f"{document['totals']['entries']} entries "
        f"({document['totals']['synthetic']} synthetic, {document['totals']['real']} real)",
        "Stale precision: "
        f"combined {combined['correct_stale_verdicts']}/{combined['stale_verdicts']} "
        f"= {_fmt_percent(combined['precision_percent'])}; "
        f"real {real['correct_stale_verdicts']}/{real['stale_verdicts']} "
        f"= {_fmt_percent(real['precision_percent'])}; "
        f"synthetic {synthetic['correct_stale_verdicts']}/{synthetic['stale_verdicts']} "
        f"= {_fmt_percent(synthetic['precision_percent'])}",
        "Synthetic Stale recall: "
        f"{recall['recovered']}/{recall['stale_fixtures']} fixtures "
        f"= {_fmt_percent(recall['recall_percent'])} "
        f"({recall['recovered_labels']}/{recall['stale_labels']} labels)",
        "Ambiguous labels: "
        f"{metrics['ambiguous']['labels']} in {metrics['ambiguous']['entries']} entries "
        "(matched on file and rule text only)",
    ]
    for failure in document["gate"]["failures"]:
        lines.append(
            f"floor failed: {failure['code']} "
            f"(required {failure['required']}, actual {failure['actual']})"
        )
    for defect in document["defects"]:
        lines.append(f"eval-set defect: {defect}")
    for error in document["run_errors"]:
        lines.append(f"run error: {error['entry']}: {error['detail']}")
    lines.append(f"gate: {'PASS' if document['gate']['passed'] else 'FAIL'}")
    if out is not None:
        lines.append(f"wrote {out}")
    lines.append(f"exit: {status}")
    return "\n".join(lines)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_eval.py",
        description="Run the T-053 evaluation set and enforce the Stale precision/recall floors.",
    )
    parser.add_argument("--manifest", help="manifest path (default: eval/manifest.json)")
    parser.add_argument("--out", help="output path (default: eval/output.json)")
    parser.add_argument(
        "--work-dir",
        help="where real repo checkouts live (default: eval/checkouts)",
    )
    parser.add_argument(
        "--checkout-only",
        action="store_true",
        help="prepare real checkouts, do not run the tool or write output.json",
    )
    parser.add_argument(
        "--allow-clone",
        action="store_true",
        help="allow git clone/fetch for real entries (network; opt-in)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="write a machine-readable summary to stdout",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    repo_root = Path(__file__).resolve().parents[1]
    manifest = Path(args.manifest) if args.manifest else repo_root / "eval" / "manifest.json"
    out = Path(args.out) if args.out else repo_root / "eval" / "output.json"
    work_dir = Path(args.work_dir) if args.work_dir else repo_root / "eval" / "checkouts"

    if args.checkout_only:
        document, status = checkout_all(
            manifest, repo_root=repo_root, work_dir=work_dir, allow_clone=args.allow_clone
        )
        if args.json:
            sys.stdout.write(
                json.dumps(
                    {**document, "exit_code": status},
                    sort_keys=True,
                    indent=2,
                    ensure_ascii=False,
                )
                + "\n"
            )
        else:
            for item in document["checkouts"]:
                sys.stdout.write(f"checkout ready: {item['id']}\n")
            for error in document["errors"]:
                sys.stdout.write(f"checkout error: {error['entry']}: {error['detail']}\n")
            if document["manifest_errors"]:
                sys.stdout.write(f"manifest defects: {document['manifest_errors']}\n")
            sys.stdout.write(f"exit: {status}\n")
        return status

    document, status = evaluate(
        manifest,
        repo_root=repo_root,
        work_dir=work_dir,
        allow_clone=args.allow_clone,
    )
    try:
        write_output(out, document)
    except OSError:
        sys.stderr.write("run_eval.py: cannot write the output file\n")
        return 2
    if args.json:
        summary = {
            "exit_code": status,
            "gate": document["gate"],
            "metrics": document["metrics"],
            "defects": len(document["defects"]),
            "run_errors": len(document["run_errors"]),
            "totals": document["totals"],
        }
        sys.stdout.write(json.dumps(summary, sort_keys=True, indent=2, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(human_summary(document, status, _display(out, repo_root)) + "\n")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
