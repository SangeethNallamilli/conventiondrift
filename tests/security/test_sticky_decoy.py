"""SEC-T12: another user's comment body is never rendered (CON-42 C).

The sticky comment's body is not ours to show. The only thing the product needs from a
comment it did not write is whether line 1 carries the exact marker, so a decoy body full
of markup must leave the run's output byte-identical to a run where that comment does not
exist, and must never appear in what the renderer receives.

``tests/unit/test_github.py::test_decoy_is_never_edited_and_ours_is_created`` and
``::test_marker_must_be_exact_line_1`` prove the API side and the marker rule; this file
proves the render and summary side.
"""

from __future__ import annotations

from pathlib import Path

from conventiondrift.github import BOT_LOGIN, MARKER, is_marked, is_ours
from security import security_support as sec

DECOY_NEEDLE = "decoy-body-must-never-render"
DECOY_BODY = (
    "## Not our comment\n"
    '<img src=x onerror="alert(1)">\n'
    "<script>alert('xss')</script>\n"
    f"{DECOY_NEEDLE}\n"
    f"{MARKER}\n"
    "**rendered?** never\n"
)
"""Markup and a marker on the wrong line: readable only to test ``is_marked``."""


def _texts(capture: sec.RunCapture) -> dict[str, str]:
    """The surfaces two runs must agree on, with their own temp roots folded away."""
    return {
        "comment": capture.comment,
        "summary": capture.summary,
        "annotations": capture.annotations,
        "stdout": capture.normalized(capture.stdout),
        "stderr": capture.normalized(capture.stderr),
        "report": capture.normalized(
            capture.artifacts.get("report.json", b"").decode("utf-8", "replace")
        ),
        "sarif": capture.normalized(capture.sarif),
        "outputs": "\n".join(f"{k}={v}" for k, v in capture.outputs.items()),
    }


def test_sec_t12_other_comment_bodies_never_rendered(tmp_path: Path) -> None:
    """SEC-T12: a foreign body changes no output, and the renderer never sees it."""
    fixture = sec.f5_1_fixture(tmp_path)
    clean_spy = sec.RecordingRenderer()
    decoy_spy = sec.RecordingRenderer()

    clean = sec.run_action(tmp_path / "clean", fixture, renderer=clean_spy)
    decoy = sec.run_action(
        tmp_path / "decoy",
        fixture,
        comments=[sec.decoy_comment(DECOY_BODY)],
        renderer=decoy_spy,
    )

    # The decoy is genuinely foreign: another user, and the marker is not line 1.
    decoy_comment = decoy.fake.comments[0]
    assert decoy_comment["user"]["login"] != BOT_LOGIN
    assert is_marked(DECOY_BODY) is False
    assert is_ours(decoy_comment, repo=decoy.fake.repo, pr_number=decoy.fake.pr_number) is False

    assert clean.code == 0, clean.stderr
    assert decoy.code == 0, decoy.stderr
    # Non-vacuity: both runs rendered, and both posted a comment with real content.
    assert clean_spy.results and decoy_spy.results
    assert "conventiondrift" in decoy.comment
    assert decoy.summary.strip()
    # The two artefact surfaces are read with an empty default, so assert they exist:
    # an absent report or SARIF would otherwise pass every search below.
    for label, run in (("clean", clean), ("decoy", decoy)):
        assert run.artifacts.get("report.json"), f"the {label} run wrote no report.json"
        assert run.sarif.strip(), f"the {label} run wrote no SARIF document"

    # The renderer is the only consumer of the body, and it never received it.
    assert DECOY_NEEDLE not in decoy_spy.seen_text()
    assert "onerror" not in decoy_spy.seen_text()

    # Nothing the decoy contained reached any output surface.
    for surface, text in decoy.surfaces().items():
        assert DECOY_NEEDLE not in text, f"the decoy body reached the {surface}"
        assert "onerror" not in text, f"the decoy markup reached the {surface}"

    # And the decoy changed nothing: same bytes as the run without it.
    clean_texts, decoy_texts = _texts(clean), _texts(decoy)
    for name in clean_texts:
        assert clean_texts[name] == decoy_texts[name], f"the decoy changed the {name} output"
