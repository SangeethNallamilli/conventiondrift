"""AC-F7.1 to F7.3 through the Action entrypoint (CON-40 slice S2).

The three modes are driven by the Action input, not by a CLI flag, because that is the
user-visible gate. A run still writes its comment and annotations when it fails: the
status is the gate, not a suppression of the report.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from fixtures import builders as fx
from spec import output_support as out

_CASES: list[tuple[str, Callable[[Path], fx.Fixture], bool]] = [
    ("case1", fx.f5_1_requests_to_httpx, True),
    ("case2", fx.f5_2_print_rule_added, True),
    ("preexisting", fx.f7_preexisting_only, False),
]


def _run(
    tmp_path: Path, make: Callable[[Path], fx.Fixture], fail_on: str | None
) -> tuple[int, str, fx.Fixture, object, str]:
    fixture = make(tmp_path)
    fake = out.fake_for(fixture)
    if fixture.facts.get("comments") == 1:
        fake.expect_write("POST", "/comments")
    inputs = {"sarif": "false"}
    if fail_on is not None:
        inputs["fail-on"] = fail_on
    code, summary, _report, stdout = out.run_action(tmp_path / "run", fixture, fake, inputs=inputs)
    return code, summary, fixture, fake, stdout


# --- AC-F7.1 ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "make", "warns"), _CASES, ids=[case[0] for case in _CASES])
def test_ac_f7_1_default_none_never_fails(
    name: str, make: Callable[[Path], fx.Fixture], warns: bool, tmp_path: Path
) -> None:
    """AC-F7.1: the default fail-on none succeeds for case 1, case 2 and pre-existing."""
    code, summary, fixture, fake, stdout = _run(tmp_path, make, None)

    assert code == 0, summary
    warnings = [item for item in out.commands(stdout) if item[0] == "warning"]
    if warns:
        assert fake.comment_bodies()
        assert len(warnings) == 1
    else:
        assert fake.comment_bodies() == []
        assert warnings == []
        assert fixture.facts["preexisting_text"] in summary
        fake.assert_no_writes()


# --- AC-F7.2 ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "make", "warns"), _CASES, ids=[case[0] for case in _CASES])
def test_ac_f7_2_new_stale(
    name: str, make: Callable[[Path], fx.Fixture], warns: bool, tmp_path: Path
) -> None:
    """AC-F7.2: new-stale fails for case 1 and case 2, and succeeds for pre-existing only."""
    code, summary, _fixture, fake, _stdout = _run(tmp_path, make, "new-stale")

    assert code == (1 if warns else 0), summary
    if warns:
        assert fake.comment_bodies()
    else:
        fake.assert_no_writes()


# --- AC-F7.3 ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "make"),
    [
        ("preexisting", fx.f7_preexisting_only),
        ("clean", fx.f5_5_code_change_no_verdict_change),
    ],
    ids=["preexisting", "clean"],
)
def test_ac_f7_3_any_stale(name: str, make: Callable[[Path], fx.Fixture], tmp_path: Path) -> None:
    """AC-F7.3: any-stale fails when any Stale rule exists and succeeds when none does."""
    code, summary, _fixture, fake, _stdout = _run(tmp_path, make, "any-stale")

    assert code == (1 if name == "preexisting" else 0), summary
    fake.assert_no_writes()
