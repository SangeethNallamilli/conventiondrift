"""Manual release checklist is present and its TRACEABILITY anchors resolve.

This is a file-and-anchor check only. It does not claim that any manual step was run.

The anchor set is read from `docs/TRACEABILITY.md`, not hardcoded here, so renaming an
anchor on either side fails. Each anchor must also open a non-empty section: an empty
shell (anchor plus heading, no body) is not a checklist item.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CHECKLIST = ROOT / "tests" / "manual" / "CHECKLIST.md"
TRACEABILITY = ROOT / "docs" / "TRACEABILITY.md"

# `tests/manual/CHECKLIST.md#manual_ac_r_5_readme_sections` in TRACEABILITY.md.
# The `<id>` placeholder in the prose at the top of TRACEABILITY.md is not a link.
ANCHOR_LINK = re.compile(r"tests/manual/CHECKLIST\.md#(manual_ac_[a-z0-9_]+)(?![A-Za-z0-9_<])")
ANCHOR_ID = re.compile(r'<a id="([A-Za-z0-9_]+)"></a>')

MIN_BODY_LINES = 3


def traceability_anchors() -> list[str]:
    anchors = ANCHOR_LINK.findall(TRACEABILITY.read_text(encoding="utf-8"))
    return sorted(set(anchors))


def checklist_sections() -> dict[str, str]:
    """Map anchor id -> the section body between that anchor and the next one."""
    text = CHECKLIST.read_text(encoding="utf-8")
    matches = list(ANCHOR_ID.finditer(text))
    sections: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        sections[match.group(1)] = text[match.end() : end]
    return sections


def test_manual_checklist_exists() -> None:
    assert CHECKLIST.is_file(), f"manual checklist is missing: {CHECKLIST}"


def test_traceability_names_manual_anchors() -> None:
    anchors = traceability_anchors()
    assert anchors, f"{TRACEABILITY} names no tests/manual/CHECKLIST.md#anchors"


@pytest.mark.parametrize("anchor", traceability_anchors())
def test_manual_checklist_contains_anchor(anchor: str) -> None:
    assert anchor in checklist_sections(), (
        f"tests/manual/CHECKLIST.md has no anchor id={anchor!r}; TRACEABILITY.md links to it"
    )


@pytest.mark.parametrize("anchor", traceability_anchors())
def test_anchor_opens_a_non_empty_section(anchor: str) -> None:
    body = checklist_sections()[anchor]
    assert re.search(r"^## \S", body, re.MULTILINE), (
        f"anchor id={anchor!r} is not followed by a section heading"
    )
    non_blank = [line for line in body.splitlines() if line.strip()]
    # The heading itself is one line; the rest is the body.
    assert len(non_blank) > MIN_BODY_LINES, (
        f"anchor id={anchor!r} opens an empty or near-empty section "
        f"({len(non_blank)} non-blank lines)"
    )


def test_every_checklist_anchor_is_referenced_by_traceability() -> None:
    undeclared = sorted(set(checklist_sections()) - set(traceability_anchors()))
    assert not undeclared, (
        f"tests/manual/CHECKLIST.md has anchors TRACEABILITY.md does not link to: {undeclared}"
    )


def test_ac_r_5_requires_the_real_package_manager_limit() -> None:
    """AC-F3.9's known limit is the manifest/lockfile evidence limit (D-PM-10).

    The uv scenario is a fixture fact: it is an optional check, not the pass condition.
    """
    body = re.sub(r"\s+", " ", checklist_sections()["manual_ac_r_5_readme_sections"])
    required = (
        "usually 1 to 3 per repository",
        "almost never warn in v1",
        "no per-checker minimum",
        "`fetch-depth: 1`",
        "Dependabot pull requests get no comment",
        "runner-Python syntax limit",
    )
    missing = [phrase for phrase in required if phrase not in body]
    assert not missing, f"AC-R.5 step 1 no longer requires: {missing}"
    assert "Optional extra check" in body, (
        "AC-R.5 step 1 must mark the uv example as an optional extra check"
    )
    assert "still passes step 1" in body, (
        "AC-R.5 step 1 must say a README without the uv example still passes"
    )
