"""AC-F6.9 approved summary body (CON-40 slice S2).

The body was approved as proposed. The test pins the analyzer version to 3.11.7 so the
same bytes are produced on every supported Python, and compares the renderer's output
byte for byte with the approved file.
"""

from __future__ import annotations

from pathlib import Path

from fixtures import builders as fx
from spec import output_support as out

_APPROVED = Path(__file__).resolve().parent / "approved"


def test_ac_f6_9_summary_snapshot(tmp_path: Path) -> None:
    """AC-F6.9: the summary for the all-verdict fixture is the approved body."""
    fixture = fx.f6_9_all_verdicts(tmp_path)

    code, summary, _report, _stdout = out.run_action(
        tmp_path / "run", fixture, fake=out.fake_for(fixture), components=out.CapturingRenderer()
    )

    assert code == 0, summary
    approved = (_APPROVED / "ac_f6_9_summary.md").read_text(encoding="utf-8")
    if summary != approved:
        at = _first_difference(summary.encode(), approved.encode())
        raise AssertionError(f"summary differs from the approved body at byte {at}")


def _first_difference(left: bytes, right: bytes) -> int:
    for index, (a, b) in enumerate(zip(left, right, strict=False)):
        if a != b:
            return index
    return min(len(left), len(right))
