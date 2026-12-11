"""Tests for tools/run_eval.py (CON-33 C1): comparison, floors and deterministic output.

Every case injects a fake runner, so the suite runs no subprocess and touches no network.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from fixtures.gitrepo import GitRepo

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
    checker: str | None = "logging",
    file: str = "AGENTS.md",
    expected: str = "Stale",
) -> dict[str, Any]:
    return {"checker": checker, "file": file, "rule_text": text, "expected": expected}


def entry(tmp: Path, index: int, labels: list[dict[str, Any]]) -> dict[str, Any]:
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


def rule(item: dict[str, Any], verdict: str) -> dict[str, Any]:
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


def _stale_grid(tmp_path: Path, recovered: int) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """20 Stale-labelled synthetic fixtures; only the first ``recovered`` get Stale.

    A few recovered fixtures carry a second Stale label so the combined Stale
    count stays at 20 and only the recall floor decides the gate.
    """
    extra = 20 - recovered
    entries = [
        entry(
            tmp_path,
            index,
            [label(f"rule {index}")]
            + ([label(f"rule {index} second")] if index < recovered and index < extra else []),
        )
        for index in range(20)
    ]
    verdicts = {f"rule {index}": "Holds" for index in range(recovered, 20)}
    return entries, verdicts


def test_recall_at_65_percent_fails_with_recall_floor(tmp_path: Path) -> None:
    """13 of 20 synthetic Stale fixtures is 65%, below the 70% AC-N1.3 floor."""
    entries, verdicts = _stale_grid(tmp_path, recovered=13)
    document, status = evaluate(tmp_path, entries, fake_runner(verdicts=verdicts))

    assert status == 1
    assert document["gate"]["passed"] is False
    recall = document["metrics"]["recall"]["synthetic"]
    assert recall["stale_fixtures"] == 20
    assert recall["recovered"] == 13
    assert recall["recall_percent"] == 65.0
    assert failure_codes(document) == {"recall_floor"}


def test_recall_at_70_percent_passes(tmp_path: Path) -> None:
    """14 of 20 synthetic Stale fixtures is exactly 70%, which clears the floor."""
    entries, verdicts = _stale_grid(tmp_path, recovered=14)
    document, status = evaluate(tmp_path, entries, fake_runner(verdicts=verdicts))

    assert status == 0
    assert document["gate"]["passed"] is True
    assert document["gate"]["failures"] == []
    recall = document["metrics"]["recall"]["synthetic"]
    assert recall["stale_fixtures"] == 20
    assert recall["recovered"] == 14
    assert recall["recall_percent"] == 70.0


def test_zero_stale_fixtures_fails_closed(tmp_path: Path) -> None:
    """20 non-Stale fixtures give a zero recall denominator, which must fail, not pass."""
    entries = [
        entry(tmp_path, index, [label(f"holds {index}", expected="Holds")]) for index in range(20)
    ]
    document, status = evaluate(tmp_path, entries, fake_runner())

    assert status == 1
    assert document["gate"]["passed"] is False
    recall = document["metrics"]["recall"]["synthetic"]
    assert recall["stale_fixtures"] == 0
    assert recall["recovered"] == 0
    assert recall["recall_percent"] is None
    assert recall["label_recall_percent"] is None
    assert "recall_floor" in failure_codes(document)


def test_whitespace_and_line_wrapping_normalise_to_one_key(tmp_path: Path) -> None:
    """A wrapped, multi-space rule still matches a label written on one line."""
    text = "Use logging, not print."
    entries = [entry(tmp_path, 0, [label(text)])]

    def run(item: dict[str, Any], _target: Path) -> dict[str, Any]:
        wrapped = {**item["labels"][0], "rule_text": "Use  logging,\nnot   print."}
        return {"internal_errors": [], "rules": [rule(wrapped, "Stale")]}

    document, _status = evaluate(tmp_path, entries, run)

    assert document["defects"] == []
    assert document["entries"][0]["labels"][0]["correct"] is True


def test_whitespace_variants_cannot_stand_as_two_labels(tmp_path: Path) -> None:
    """Two labels differing only in spacing collapse to one key and are rejected."""
    entries = [
        entry(
            tmp_path,
            0,
            [label("Use logging, not print."), label("Use  logging,\nnot print.")],
        )
    ]
    runner = fake_runner()

    document, status = evaluate(tmp_path, entries, runner)

    assert status == 2
    assert runner.calls == []
    assert any("duplicates another label key" in item["detail"] for item in document["defects"])


def test_one_word_difference_does_not_match(tmp_path: Path) -> None:
    """A one-word difference is a different rule in both matching directions."""
    report_side = tmp_path / "report-side"
    label_side = tmp_path / "label-side"
    report_side.mkdir()
    label_side.mkdir()

    text = "Use logging, not print."
    entries = [entry(report_side, 0, [label(text)])]
    extra = rule({**entries[0]["labels"][0], "rule_text": "Use logging, not logging."}, "Stale")
    document, status = evaluate(report_side, entries, fake_runner(extras=[extra]))

    assert status == 2
    assert any(
        item["kind"] == "unmatched_report_rule" and item["rule_text"] == "Use logging, not logging."
        for item in document["defects"]
    )

    entries = [entry(label_side, 0, [label("Use logging, not printing.")])]

    def run(item: dict[str, Any], _target: Path) -> dict[str, Any]:
        altered = {**item["labels"][0], "rule_text": text}
        return {"internal_errors": [], "rules": [rule(altered, "Stale")]}

    document, status = evaluate(label_side, entries, run)

    assert status == 2
    assert any(
        item["kind"] == "unused_label" and item["rule_text"] == "Use logging, not printing."
        for item in document["defects"]
    )


def test_duplicate_report_rule_is_a_defect_and_counted_once(tmp_path: Path) -> None:
    """An identical rule emitted twice is a defect and is not two correct Stale verdicts."""
    entries = [entry(tmp_path, 0, [label("stable rule")])]
    duplicate = rule(entries[0]["labels"][0], "Stale")
    document, status = evaluate(tmp_path, entries, fake_runner(extras=[duplicate]))

    assert status == 2
    assert document["gate"]["passed"] is False
    entry_out = document["entries"][0]
    assert entry_out["duplicate_report_rules"] == [
        {
            "checker": "logging",
            "file": "AGENTS.md",
            "rule_text": "stable rule",
            "verdict": "Stale",
        }
    ]
    assert entry_out["stale_verdicts"] == 2
    assert entry_out["correct_stale_verdicts"] == 1
    assert {item["kind"] for item in document["defects"]} == {"duplicate_report_rule"}


def test_nested_instruction_paths_do_not_collide_by_basename(tmp_path: Path) -> None:
    """Root and sub/AGENTS.md are different labels even when their rule text is identical."""
    text = "Use logging, not print."
    labels = [
        label(text, file="AGENTS.md", expected="Stale"),
        label(text, file="sub/AGENTS.md", expected="Holds"),
    ]
    entries = [entry(tmp_path, 0, labels)]

    def run(item: dict[str, Any], _target: Path) -> dict[str, Any]:
        rules = [
            rule(item_label, "Stale" if item_label["file"] == "AGENTS.md" else "Holds")
            for item_label in item["labels"]
        ]
        return {"internal_errors": [], "rules": rules}

    document, status = evaluate(tmp_path, entries, run)

    assert status == 1  # one Stale verdict is below the validity floor, not a defect
    assert document["defects"] == []
    entry_out = document["entries"][0]
    assert {item["file"]: item["correct"] for item in entry_out["labels"]} == {
        "AGENTS.md": True,
        "sub/AGENTS.md": True,
    }
    assert entry_out["unmatched_report_rules"] == []
    assert entry_out["unused_labels"] == []


def test_ambiguous_label_matches_by_file_and_text_and_stays_null(tmp_path: Path) -> None:
    """The A1 ambiguous rule (http-client vs test-framework) is accepted, never guessed."""
    real = json.loads((REPO_ROOT / "eval" / "manifest.json").read_text(encoding="utf-8"))
    ambiguous = next(item for item in real["entries"] if item["id"] == "synthetic/n1-5/ambiguous")
    assert ambiguous["labels"][0]["checker"] is None
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps({"schema_version": 1, "entries": [ambiguous]}, indent=2) + "\n",
        encoding="utf-8",
    )

    document, status = run_eval.evaluate(
        manifest,
        runner=fake_runner(),
        repo_root=REPO_ROOT,
        work_dir=tmp_path / "checkouts",
    )

    assert document["defects"] == []
    assert document["run_errors"] == []
    entry_out = document["entries"][0]
    label_out = entry_out["labels"][0]
    assert label_out["checker"] is None
    assert label_out["correct"] is True
    assert document["metrics"]["ambiguous"] == {"labels": 1, "entries": 1}
    assert status == 1  # floors, not a defect


def test_checkout_only_does_not_clone_without_allow_clone(
    tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    """A real entry through --checkout-only reports the missing checkout and runs no git."""
    real = {
        "id": "real/example/repo",
        "kind": "real",
        "mode": "scan",
        "url": "https://example.invalid/repo.git",
        "sha": "a" * 40,
        "instruction_files": ["AGENTS.md"],
        "labels": [label("Use logging, not print.")],
        "label_provenance": {
            "labeled_by": "test",
            "labeled_at": "2026-12-11",
            "blind": True,
            "method": "fixed labels for the harness test",
        },
    }
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps({"schema_version": 1, "entries": [real]}, indent=2) + "\n",
        encoding="utf-8",
    )
    calls: list[tuple[str, ...]] = []

    def forbidden_git(args: list[str], *, cwd: Path | None = None) -> Any:
        calls.append(tuple(args))
        raise AssertionError("git must not run without --allow-clone")

    monkeypatch.setattr(run_eval, "_git", forbidden_git)
    work_dir = tmp_path / "checkouts"

    status = run_eval.main(
        [
            "--checkout-only",
            "--manifest",
            str(manifest),
            "--work-dir",
            str(work_dir),
        ]
    )
    out = capsys.readouterr().out

    assert status == 1
    assert calls == []
    assert "checkout missing; pass --allow-clone to create it" in out
    assert "checkout ready" not in out
    assert not work_dir.exists()


def _passing_ac_metrics() -> dict[str, Any]:
    """Metrics that clear the AC-N1.2 / AC-N1.3 floors, so only B floors can fail."""
    return {
        "precision": {
            "combined": {
                "stale_verdicts": 20,
                "correct_stale_verdicts": 20,
                "precision_percent": 100.0,
            }
        },
        "recall": {
            "synthetic": {
                "stale_fixtures": 20,
                "recovered": 20,
                "recall_percent": 100.0,
            }
        },
    }


def _passing_b_counts() -> dict[str, Any]:
    return {
        "repos_total": 27,
        "labels_total": 292,
        "stale_labels_total": 20,
        "stale_repos": 10,
        "labels_per_repo_floor": 2,
        "repos_meeting_labels_per_repo_floor": 27,
        "shortfalls": [],
    }


def test_all_b_floors_pass_on_a_document_that_meets_them() -> None:
    """Four B floors pass independently of the AC floors when every value clears."""
    checked = run_eval.gate(
        _passing_ac_metrics(), defects=0, run_errors=0, real_blind=_passing_b_counts()
    )

    assert checked["passed"] is True
    assert checked["failures"] == []
    assert checked["floors"]["real_labels_total"] == 120
    assert checked["floors"]["real_stale_labels"] == 20
    assert checked["floors"]["real_stale_repos"] == 10
    assert checked["floors"]["real_labels_per_repo"] == 2
    assert checked["real_set"]["repos_total"] == 27


@pytest.mark.parametrize(
    ("override", "code"),
    [
        ({"labels_total": 119}, "real_labels_total_floor"),
        ({"stale_labels_total": 19}, "real_stale_labels_floor"),
        ({"stale_repos": 9}, "real_stale_repos_floor"),
        (
            {
                "repos_meeting_labels_per_repo_floor": 26,
                "shortfalls": [{"repo": "example/one-label", "labels": 1}],
            },
            "real_labels_per_repo_floor",
        ),
    ],
)
def test_each_b_floor_fails_closed_on_a_synthetic_document(
    override: dict[str, Any], code: str
) -> None:
    """Lowering one B value below its floor names exactly that code and fails the gate."""
    counts = {**_passing_b_counts(), **override}
    checked = run_eval.gate(_passing_ac_metrics(), defects=0, run_errors=0, real_blind=counts)

    assert checked["passed"] is False
    assert [item["code"] for item in checked["failures"]] == [code]


def test_measured_b_document_publishes_the_three_real_misses() -> None:
    """The measured B document fails Stale labels, Stale repos and per-repo; total passes."""
    measured = {
        "repos_total": 27,
        "labels_total": 292,
        "stale_labels_total": 0,
        "stale_repos": 0,
        "labels_per_repo_floor": 2,
        "repos_meeting_labels_per_repo_floor": 23,
        "shortfalls": [
            {"repo": "github/spec-kit", "labels": 1},
            {"repo": "usestrix/strix", "labels": 1},
            {"repo": "google-research/timesfm", "labels": 0},
            {"repo": "Usagi-org/ai-goofish-monitor", "labels": 0},
        ],
    }
    checked = run_eval.gate(_passing_ac_metrics(), defects=0, run_errors=0, real_blind=measured)

    assert [item["code"] for item in checked["failures"]] == [
        "real_labels_per_repo_floor",
        "real_stale_labels_floor",
        "real_stale_repos_floor",
    ]
    per_repo = next(
        item for item in checked["failures"] if item["code"] == "real_labels_per_repo_floor"
    )
    assert per_repo["required"] == 27
    assert per_repo["actual"] == 23
    assert per_repo["minimum_per_repo"] == 2


def test_zero_label_repository_stays_in_the_b_denominator(tmp_path: Path) -> None:
    """A selected repository absent from the manifest counts as zero, not as excluded."""
    real_dir = tmp_path / "eval" / "real"
    (real_dir / "labels").mkdir(parents=True)
    (real_dir / "selection.json").write_text(
        json.dumps(
            {
                "selected": [
                    {"full_name": "example/with-labels"},
                    {"full_name": "example/zero-labels"},
                    {"full_name": "example/audit-only"},
                ]
            }
        ),
        encoding="utf-8",
    )
    (real_dir / "labels" / "audit-3.json").write_text(
        json.dumps({"entries": [{"id": "real/example/audit-only"}]}), encoding="utf-8"
    )
    manifest = {
        "entries": [
            {
                "id": "real/example/with-labels",
                "kind": "real",
                "labels": [label("one"), label("two")],
            }
        ]
    }

    counts = run_eval.real_blind_metrics(manifest, repo_root=tmp_path)

    assert counts is not None
    assert counts["repos_total"] == 2
    assert counts["labels_total"] == 2
    assert counts["repos_meeting_labels_per_repo_floor"] == 1
    assert counts["shortfalls"] == [{"repo": "example/zero-labels", "labels": 0}]


def test_real_entries_without_the_selection_record_are_a_defect(tmp_path: Path) -> None:
    """A real manifest with no committed selection record fails closed, not silently."""
    entries = [
        {
            **entry(tmp_path, 0, [label("real rule")]),
            "kind": "real",
            "id": "real/example/repo",
            "url": "https://example.invalid/repo.git",
            "sha": "a" * 40,
        }
    ]

    document, status = evaluate(tmp_path, entries, fake_runner())

    assert status == 2
    assert document["gate"]["passed"] is False
    assert any(item["kind"] == "real_set_record_missing" for item in document["defects"])


def test_prepare_entry_materialises_a_no_checkout_clone_at_the_pinned_sha(
    tmp_path: Path,
) -> None:
    """A clone whose HEAD already equals the pin still gets its working tree checked out.

    ``git clone --no-checkout`` leaves an empty working tree while HEAD points at
    the default-branch tip. When the pinned SHA happened to be that tip, the old
    routine skipped the checkout and scanned an empty repository.
    """
    source = GitRepo.init(tmp_path / "source")
    sha = source.commit_files(
        "c1", {"AGENTS.md": "Use logging, not print.\n"}, date="2026-01-01T00:00:00+00:00"
    )
    target = tmp_path / "checkouts" / "real" / "example" / "repo"
    target.parent.mkdir(parents=True)
    source.git("clone", "--quiet", "--no-checkout", str(source.path), str(target))
    entry = {
        "kind": "real",
        "id": "real/example/repo",
        "url": str(source.path),
        "sha": sha,
    }
    assert not (target / "AGENTS.md").exists()

    run_eval.prepare_entry(entry, target, allow_clone=True)
    run_eval.prepare_entry(entry, target, allow_clone=True)

    assert (target / "AGENTS.md").read_text(encoding="utf-8") == "Use logging, not print.\n"
    assert run_eval._head_sha(target) == sha
