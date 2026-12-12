"""Approved snapshot bodies and the AC-F6.3/F6.4/F6.6 properties (CON-40 slice S2).

The two approved bodies are byte contracts: AC-F6.7 was signed off unchanged, and AC-F6.9
was approved as proposed. The tie snapshot is generated from AC-F6.4 wording and recorded
for sign-off; no test here rewrites an approved file.
"""

from __future__ import annotations

import re
from pathlib import Path

from fixtures import builders as fx
from spec import output_support as out

_APPROVED = Path(__file__).resolve().parent / "approved"
_BANNED = (
    "wrong",
    "incorrect",
    "violat",
    "bad",
    "mistake",
    "fault",
    "blame",
    "you must",
    "your code is",
)
_QUOTED = re.compile(r'`[^`]*`|"[^"]*"')


def _body(fixture: fx.Fixture, tmp_path: Path) -> bytes:
    code, _report, body = out.run_cli(fixture, tmp_path / "out")
    assert code == 0
    return body.split(b"\n", 1)[1]


# --- AC-F6.3 ---------------------------------------------------------------------------------


def test_ac_f6_3_finding_fields(tmp_path: Path) -> None:
    """AC-F6.3: the finding has all seven fields, including one why sentence and the diff."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    body = _body(fixture, tmp_path).decode("utf-8")

    assert "AGENTS.md line 9" in body
    assert "Use requests for HTTP calls" in body
    assert "Before this PR: 3 of 40" in body
    assert "After this PR:  0 of 40" in body
    assert "src/api/client.py" in body
    why = (
        "Agents treat this file as an instruction and will likely\n"
        "   reintroduce requests in future changes."
    )
    assert why in body
    assert why.count(".") == 1
    assert "Suggested fix:" in body
    assert "- Use requests for HTTP calls" in body
    assert "+ Use httpx for HTTP calls" in body


# --- AC-F6.4 ---------------------------------------------------------------------------------


def test_ac_f6_4_tie_snapshot(tmp_path: Path) -> None:
    """AC-F6.4: the tie body is the approved snapshot for the tie fixture."""
    fixture = fx.f6_4_httpx_aiohttp_tie(tmp_path, "tie")
    body = _body(fixture, tmp_path)

    approved = (_APPROVED / "ac_f6_4_tie.md").read_bytes()
    assert body == approved, f"first difference at byte {_first_difference(body, approved)}"


# --- AC-F6.6 ---------------------------------------------------------------------------------


def test_ac_f6_6_tone_word_list_all_snapshots() -> None:
    """AC-F6.6: no approved snapshot contains a banned blame word outside quoted text."""
    snapshots = sorted(_APPROVED.glob("*.md"))
    assert snapshots, "the approved snapshot directory is empty"
    for path in snapshots:
        text = _QUOTED.sub("", path.read_text(encoding="utf-8")).lower()
        for word in _BANNED:
            assert word not in text, f"{path.name} contains {word!r}"


# --- AC-F6.7 ---------------------------------------------------------------------------------


def test_ac_f6_7_target_format_byte_identical(tmp_path: Path) -> None:
    """AC-F6.7: the raw comment body minus line 1 is the approved snapshot, byte for byte."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    body = _body(fixture, tmp_path)

    approved = (_APPROVED / "ac_f6_7.md").read_bytes()
    assert body == approved, f"first difference at byte {_first_difference(body, approved)}"


def _first_difference(left: bytes, right: bytes) -> int:
    for index, (a, b) in enumerate(zip(left, right, strict=False)):
        if a != b:
            return index
    return min(len(left), len(right))
