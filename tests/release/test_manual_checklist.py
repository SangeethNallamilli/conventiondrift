"""Manual release checklist is present and its TRACEABILITY anchors resolve.

This is a file-and-anchor check only. It does not claim that any manual step was run.
"""

from __future__ import annotations

from pathlib import Path

import pytest

CHECKLIST = Path(__file__).resolve().parents[2] / "tests" / "manual" / "CHECKLIST.md"

ANCHORS = (
    "manual_ac_r_5_readme_sections",
    "manual_ac_r_6_docs_set_and_reference_items",
    "manual_ac_f10_2_readme_only_setup",
)


def test_manual_checklist_exists() -> None:
    assert CHECKLIST.is_file(), f"manual checklist is missing: {CHECKLIST}"


@pytest.mark.parametrize("anchor", ANCHORS)
def test_manual_checklist_contains_anchor(anchor: str) -> None:
    text = CHECKLIST.read_text(encoding="utf-8")
    assert f'id="{anchor}"' in text, (
        f"tests/manual/CHECKLIST.md has no anchor id={anchor!r}; TRACEABILITY.md links to it"
    )
