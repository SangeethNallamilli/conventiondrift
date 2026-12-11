"""Tests for tools/run_eval.py (CON-33 C1): comparison, floors and deterministic output.

Every case injects a fake runner, so the suite runs no subprocess and touches no network.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = REPO_ROOT / "tools" / "run_eval.py"


def _load_module() -> Any:
    spec = importlib.util.spec_from_file_location("run_eval", MODULE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("run_eval", module)
    spec.loader.exec_module(module)
    return module


run_eval = _load_module()


def label(
    text: str,
    *,
    checker: str = "logging",
    file: str = "AGENTS.md",
    expected: str = "Stale",
) -> dict[str, str]:
    return {"checker": checker, "file": file, "rule_text": text, "expected": expected}


def entry(tmp: Path, index: int, labels: list[dict[str, str]]) -> dict[str, Any]:
    identifier = f"synthetic/fixture-{index:03d}"
    relative = f"fixtures/fixture-{index:03d}"
    (tmp / relative).mkdir(parents=True, exist_ok=True)
    return {
        "id": identifier,
        "kind": "synthetic",
        "path": relative,
        "mode": "scan",
        "instruction_files": sorted({item["file"] for item in labels}),
        "labels": labels,
        "label_provenance": {
            "labeled_by": "test",
            "labeled_at": "2026-12-11",
            "blind": True,
            "method": "fixed labels for the harness test",
        },
    }


def rule(item: dict[str, str], verdict: str) -> dict[str, Any]:
    return {
        "id": f"rule-{item['checker']}-{item['file']}-{item['rule_text']}",
        "file": item["file"],
        "line": 1,
        "text": item["rule_text"],
        "checker": item["checker"],
        "head": {"verdict": verdict, "counts": {}},
    }


def fake_runner(
    verdicts: dict[str, str] | None = None,
    extras: list[dict[str, Any]] | None = None,
) -> Any:
    verdicts = verdicts or {}
    calls: list[str] = []

    def run(item: dict[str, Any], _target: Path) -> dict[str, Any]:
        calls.append(str(item["id"]))
        rules = [
            rule(label_item, verdicts.get(label_item["rule_text"], label_item["expected"]))
            for label_item in item["labels"]
        ]
        rules.extend(extras or [])
        return {"internal_errors": [], "rules": rules}

    run.calls = calls  # type: ignore[attr-defined]
    return run


def evaluate(tmp: Path, entries: list[dict[str, Any]], runner: Any) -> tuple[dict[str, Any], int]:
    manifest = tmp / "manifest.json"
    manifest.write_text(
        json.dumps({"schema_version": 1, "entries": entries}, indent=2) + "\n",
        encoding="utf-8",
    )
    return run_eval.evaluate(manifest, runner=runner, repo_root=tmp, work_dir=tmp / "checkouts")


def failure_codes(document: dict[str, Any]) -> set[str]:
    return {item["code"] for item in document["gate"]["failures"]}


def test_precision_floor_at_19_stale_fails(tmp_path: Path) -> None:
    """19 combined Stale verdicts is below the AC-N1.2 validity floor."""
    entries = [entry(tmp_path, index, [label(f"rule {index}")]) for index in range(19)]
    document, status = evaluate(tmp_path, entries, fake_runner())

    assert status == 1
    assert document["gate"]["passed"] is False
    precision = document["metrics"]["precision"]["combined"]
    assert precision["stale_verdicts"] == 19
    assert precision["precision_percent"] == 100.0
    assert {"combined_stale_floor", "synthetic_stale_floor"} <= failure_codes(document)


def test_exactly_20_stale_verdicts_passes(tmp_path: Path) -> None:
    """The 20-verdict floor itself passes when precision and recall clear their floors."""
    entries = [entry(tmp_path, index, [label(f"rule {index}")]) for index in range(20)]
    document, status = evaluate(tmp_path, entries, fake_runner())

    assert status == 0
    assert document["gate"]["passed"] is True
    assert document["metrics"]["precision"]["combined"]["stale_verdicts"] == 20
    assert document["metrics"]["recall"]["synthetic"]["stale_fixtures"] == 20


def test_precision_at_96_percent_passes(tmp_path: Path) -> None:
    """25 Stale verdicts with 24 correct is 96%, above the 95% floor; recall still passes."""
    entries = [entry(tmp_path, index, [label(f"stale {index}")]) for index in range(24)]
    entries.append(entry(tmp_path, 24, [label("actually stale", expected="Holds")]))
    document, status = evaluate(
        tmp_path, entries, fake_runner(verdicts={"actually stale": "Stale"})
    )

    assert status == 0
    assert document["gate"]["passed"] is True
    precision = document["metrics"]["precision"]["combined"]
    assert precision["stale_verdicts"] == 25
    assert precision["correct_stale_verdicts"] == 24
    assert precision["precision_percent"] == 96.0


def test_precision_at_94_percent_fails(tmp_path: Path) -> None:
    """50 Stale verdicts with 47 correct is 94%, below the 95% floor."""
    entries = [entry(tmp_path, index, [label(f"stale {index}")]) for index in range(47)]
    mislabelled = [f"stale but labelled holds {index}" for index in range(3)]
    entries.extend(
        entry(tmp_path, 47 + index, [label(text, expected="Holds")])
        for index, text in enumerate(mislabelled)
    )
    document, status = evaluate(
        tmp_path, entries, fake_runner(verdicts={text: "Stale" for text in mislabelled})
    )

    assert status == 1
    precision = document["metrics"]["precision"]["combined"]
    assert precision["stale_verdicts"] == 50
    assert precision["correct_stale_verdicts"] == 47
    assert precision["precision_percent"] == 94.0
    assert failure_codes(document) == {"precision_floor"}


def test_unmatched_report_rule_exits_2(tmp_path: Path) -> None:
    """A report rule with no label is an eval-set defect, listed and never skipped."""
    extra = {
        "id": "orphan",
        "file": "AGENTS.md",
        "line": 2,
        "text": "unlabelled rule",
        "checker": "money",
        "head": {"verdict": "Holds", "counts": {}},
    }
    entries = [entry(tmp_path, 0, [label("labelled rule")])]
    document, status = evaluate(tmp_path, entries, fake_runner(extras=[extra]))

    assert status == 2
    assert document["gate"]["passed"] is False
    kinds = {(item["entry"], item["kind"]) for item in document["defects"]}
    assert ("synthetic/fixture-000", "unmatched_report_rule") in kinds
    assert document["entries"][0]["unmatched_report_rules"] == [
        {
            "checker": "money",
            "file": "AGENTS.md",
            "rule_text": "unlabelled rule",
            "verdict": "Holds",
        }
    ]
    # The numbers are still reported even though the set is defective.
    assert document["metrics"]["precision"]["combined"]["stale_verdicts"] == 1


def test_unused_label_exits_2(tmp_path: Path) -> None:
    """A label with no matching rule is an eval-set defect, listed and never skipped."""
    first = label("first rule", expected="Holds")
    second = label("second rule", expected="Holds")
    entries = [entry(tmp_path, 0, [first, second])]
    runner = fake_runner()

    def only_first(item: dict[str, Any], target: Path) -> dict[str, Any]:
        narrowed = dict(item)
        narrowed["labels"] = [first]
        return runner(narrowed, target)

    document, status = evaluate(tmp_path, entries, only_first)

    assert status == 2
    assert document["gate"]["passed"] is False
    defects = document["defects"]
    assert len(defects) == 1
    assert defects[0]["kind"] == "unused_label"
    assert defects[0]["rule_text"] == "second rule"
    assert document["entries"][0]["unused_labels"] == [
        {
            "checker": "logging",
            "file": "AGENTS.md",
            "rule_text": "second rule",
            "expected": "Holds",
        }
    ]


def test_two_runs_are_byte_identical_and_path_free(tmp_path: Path) -> None:
    """The same input twice gives the same canonical bytes, with no absolute path or clock."""
    entries = [
        entry(tmp_path, 0, [label("stable rule")]),
        entry(tmp_path, 1, [label("second rule", checker="money", expected="Holds")]),
    ]
    first, first_status = evaluate(tmp_path, entries, fake_runner())
    second, second_status = evaluate(tmp_path, entries, fake_runner())

    assert first_status == second_status == 1
    first_bytes = run_eval.render_output(first)
    second_bytes = run_eval.render_output(second)
    assert first_bytes == second_bytes
    assert first_bytes.endswith("\n") and not first_bytes.endswith("\n\n")
    assert "\r" not in first_bytes
    assert str(tmp_path) not in first_bytes
    assert first_bytes == (
        json.dumps(json.loads(first_bytes), sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    )
    assert "timestamp" not in first_bytes


def test_fake_runner_is_used_once_per_entry(tmp_path: Path) -> None:
    """The harness calls the injected runner, never a subprocess, once per entry."""
    entries = [entry(tmp_path, index, [label(f"rule {index}")]) for index in range(3)]
    runner = fake_runner()

    document, status = evaluate(tmp_path, entries, runner)

    assert status == 1  # three entries cannot clear the 20-verdict floor
    assert runner.calls == [item["id"] for item in entries]
    assert document["totals"] == {"entries": 3, "synthetic": 3, "real": 0}


def test_empty_manifest_is_a_defect(tmp_path: Path) -> None:
    """An empty eval set cannot pass; it is a schema defect, not a silent zero."""
    document, status = evaluate(tmp_path, [], fake_runner())

    assert status == 2
    assert document["gate"]["passed"] is False
    assert any(item["kind"] == "manifest_defect" for item in document["defects"])


def test_missing_fixture_is_a_defect(tmp_path: Path) -> None:
    """A manifest path that does not exist is an eval-set defect, not a run failure."""
    item = entry(tmp_path, 0, [label("missing rule")])
    for child in sorted((tmp_path / item["path"]).rglob("*"), reverse=True):
        child.unlink()
    (tmp_path / item["path"]).rmdir()
    runner = fake_runner()

    document, status = evaluate(tmp_path, [item], runner)

    assert status == 2
    assert runner.calls == []
    assert any("does not exist" in item["detail"] for item in document["defects"])
