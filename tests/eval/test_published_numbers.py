"""Guard the numbers published in ``docs/accuracy.md`` and ``eval/real/README.md``.

AC-N1.4 (SC-2.36): the published page must quote the precision/recall figures,
the Stale counts behind them, the evaluation-set commit and the rerun command,
and every measured number must equal ``eval/output.json``. The page is prose,
so these tests are what fail when the prose and the committed output drift
apart. The earlier CON-33 B README checks stay here for the same reason.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
README = REPO_ROOT / "eval" / "real" / "README.md"
OUTPUT = REPO_ROOT / "eval" / "output.json"
ACCURACY = REPO_ROOT / "docs" / "accuracy.md"
RUN_EVAL = REPO_ROOT / "tools" / "run_eval.py"


def _load() -> tuple[str, dict[str, Any]]:
    return (
        README.read_text(encoding="utf-8"),
        json.loads(OUTPUT.read_text(encoding="utf-8")),
    )


def _published_section(text: str) -> str:
    marker = "## Published result"
    start = text.index(marker) + len(marker)
    rest = text[start:]
    end = rest.find("\n## ")
    return marker + (rest if end == -1 else rest[:end])


def _table_rows(section: str) -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {}
    for line in section.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != 4:
            continue
        label = cells[0].lower()
        if not label or label == "floor" or all(set(cell) <= set("-: ") for cell in cells):
            continue
        rows[label] = cells
    return rows


def _result(cell: str) -> str:
    return cell.replace("*", "").strip()


def _expected(measured: int, required: int) -> str:
    return "PASS" if measured >= required else "FAIL"


def _load_accuracy() -> tuple[str, dict[str, Any]]:
    return (
        ACCURACY.read_text(encoding="utf-8"),
        json.loads(OUTPUT.read_text(encoding="utf-8")),
    )


def _accuracy_rows(text: str) -> dict[str, str]:
    """The two-column "Measured numbers" table, lower-cased label -> value.

    Every non-blank line in the section must be a two-cell table row (header and
    separator included). A row the parser cannot read is a published number the
    test would otherwise ignore, so it fails instead of being skipped.
    """
    section = text.split("## Measured numbers", 1)[1].split("\n## ", 1)[0]
    rows: dict[str, str] = {}
    for line in section.splitlines():
        line = line.strip()
        if not line:
            continue
        assert line.startswith("|") and line.endswith("|"), (
            f"docs/accuracy.md Measured numbers has a line that is not a table row: {line!r}"
        )
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        assert len(cells) == 2, (
            f"docs/accuracy.md Measured numbers row has {len(cells)} cells, expected 2: {line!r}"
        )
        label, value = cells[0].lower(), cells[1]
        if not label or label == "metric" or set(label) <= set("-: "):
            continue
        assert label not in rows, f"docs/accuracy.md Measured numbers repeats the label {label!r}"
        rows[label] = value
    return rows


def _run_eval_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("published_run_eval", RUN_EVAL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_published_table_matches_output_json() -> None:
    """Each measured cell equals ``gate.real_set`` and each result follows from its floor."""
    text, output = _load()
    rows = _table_rows(_published_section(text))
    real_set = output["gate"]["real_set"]
    floors = output["gate"]["floors"]

    total = rows["labels in the real-repo set"]
    assert total[1] == f"≥ {floors['real_labels_total']}"
    assert int(total[2]) == real_set["labels_total"]
    assert _result(total[3]) == _expected(real_set["labels_total"], floors["real_labels_total"])

    stale = rows["stale-labelled rules"]
    assert stale[1] == f"≥ {floors['real_stale_labels']}"
    assert int(stale[2]) == real_set["stale_labels_total"]
    assert _result(stale[3]) == _expected(
        real_set["stale_labels_total"], floors["real_stale_labels"]
    )

    stale_repos = rows["repositories with at least one stale label"]
    assert stale_repos[1] == f"≥ {floors['real_stale_repos']}"
    assert int(stale_repos[2]) == real_set["stale_repos"]
    assert _result(stale_repos[3]) == _expected(real_set["stale_repos"], floors["real_stale_repos"])


def test_published_per_repository_row_matches_output_json() -> None:
    """``23 of 27`` is the measured pair and is PASS only when all 27 meet the floor."""
    text, output = _load()
    rows = _table_rows(_published_section(text))
    real_set = output["gate"]["real_set"]
    row = rows["labels per included repository"]
    match = re.fullmatch(r"(\d+) of (\d+)", row[2])
    assert match is not None

    assert row[1] == f"≥ {output['gate']['floors']['real_labels_per_repo']}"
    assert int(match.group(1)) == real_set["repos_meeting_labels_per_repo_floor"]
    assert int(match.group(2)) == real_set["repos_total"]
    expected = "PASS" if match.group(1) == match.group(2) else "FAIL"
    assert _result(row[3]) == expected


def test_not_computable_matches_a_zero_real_stale_denominator() -> None:
    """The README says "not computable" exactly when there are no real Stale verdicts."""
    text, output = _load()
    section = _published_section(text).lower()
    stale = output["metrics"]["precision"]["real"]["stale_verdicts"]

    assert ("not computable" in section) == (stale == 0)


def test_ac_n1_4_docs_match_eval_output() -> None:
    """AC-N1.4: every measured number on docs/accuracy.md equals eval/output.json."""
    text, output = _load_accuracy()
    rows = _accuracy_rows(text)
    precision = output["metrics"]["precision"]
    recall = output["metrics"]["recall"]["synthetic"]
    gate = output["gate"]
    real_set = gate["real_set"]

    real_precision = precision["real"]["precision_percent"]
    real_precision_cell = (
        "not computable (null)" if real_precision is None else f"{real_precision:.1f}%"
    )
    expected = {
        "entries": str(output["totals"]["entries"]),
        "synthetic entries": str(output["totals"]["synthetic"]),
        "real entries": str(output["totals"]["real"]),
        "combined stale verdicts": str(precision["combined"]["stale_verdicts"]),
        "combined correct stale verdicts": str(precision["combined"]["correct_stale_verdicts"]),
        "combined stale precision": f"{precision['combined']['precision_percent']:.1f}%",
        "synthetic stale verdicts": str(precision["synthetic"]["stale_verdicts"]),
        "synthetic correct stale verdicts": str(precision["synthetic"]["correct_stale_verdicts"]),
        "synthetic stale precision": f"{precision['synthetic']['precision_percent']:.1f}%",
        "real stale verdicts": str(precision["real"]["stale_verdicts"]),
        "real correct stale verdicts": str(precision["real"]["correct_stale_verdicts"]),
        "real stale precision": real_precision_cell,
        "synthetic stale fixtures": str(recall["stale_fixtures"]),
        "synthetic stale labels": str(recall["stale_labels"]),
        "synthetic stale recovered": str(recall["recovered"]),
        "synthetic stale recall": f"{recall['recall_percent']:.1f}%",
        "synthetic label recall": f"{recall['label_recall_percent']:.1f}%",
        "gate passed": str(gate["passed"]).lower(),
        "real labels total": str(real_set["labels_total"]),
        "real stale labels": str(real_set["stale_labels_total"]),
        "real stale repositories": str(real_set["stale_repos"]),
        "real repositories meeting the labels-per-repo floor": str(
            real_set["repos_meeting_labels_per_repo_floor"]
        ),
        "real repositories total": str(real_set["repos_total"]),
    }
    unpinned = sorted(set(rows) - set(expected))
    missing = sorted(set(expected) - set(rows))
    assert not unpinned and not missing, (
        "docs/accuracy.md has rows this test does not pin, so they can publish an "
        f"unchecked number: {unpinned}; expected rows missing from the page: {missing}"
    )
    for label, value in expected.items():
        assert rows[label] == value, f"docs/accuracy.md row {label!r} drifted from output.json"

    prose = text.lower()
    assert "all 24 correct stale verdicts are synthetic" in prose
    assert "not computable (null)" in prose
    assert "says nothing about real-world precision" in prose
    assert "ac-n1.2 and ac-n1.3" in prose and "not met" in prose
    for run_error in output["run_errors"]:
        assert run_error["entry"] in text


def test_ac_n1_4_docs_give_rerun_command_and_set_commit() -> None:
    """AC-N1.4: the rerun command is real and the published commit resolves here."""
    text, output = _load_accuracy()
    match = re.search(r"python3 tools/run_eval\.py [^\n`]+", text)
    assert match is not None, "docs/accuracy.md has no rerun command"
    command = match.group(0).strip()
    assert command == (
        "python3 tools/run_eval.py --manifest eval/manifest.json --allow-clone --json"
    )

    args = shlex.split(command)
    assert args[:2] == ["python3", "tools/run_eval.py"]
    parsed = _run_eval_module()._parser().parse_args(args[2:])
    assert parsed.manifest == "eval/manifest.json"
    assert parsed.allow_clone is True
    assert parsed.json is True
    assert parsed.out is None

    assert "eval/output.json" in text
    assert "--out" in text

    commit = output["eval_set"]["commit"]
    assert commit in text
    completed = subprocess.run(  # noqa: S603 - argv list, no shell
        ["git", "cat-file", "-e", f"{commit}^{{commit}}"],  # noqa: S607 - git from PATH
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, (
        f"the published evaluation-set commit {commit} does not resolve in this repository"
    )
    assert output["eval_set"]["manifest_sha256"] in text
