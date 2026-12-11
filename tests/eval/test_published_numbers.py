"""Guard the numbers published in ``eval/real/README.md`` against ``eval/output.json``.

The four CON-33 B floors are prose in the README. This test is what fails when
the prose and the measured output drift apart, so the README's claim that
``eval/output.json`` is the only source for a published number is checked, not
asserted.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
README = REPO_ROOT / "eval" / "real" / "README.md"
OUTPUT = REPO_ROOT / "eval" / "output.json"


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
