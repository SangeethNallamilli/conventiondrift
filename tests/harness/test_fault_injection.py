"""AC-F7.4 and AC-N4.2: internal faults through the I-2 ``components`` seam.

Both ACs are harness-only (D-PM-20). The fault is injected with
``conventiondrift_testkit.FaultyComponent`` through ``action.main``, so the real
Action error path runs: the summary is produced by the production writer, and no
stack trace, file content or token value reaches a user-visible surface.

CON-78 amends AC-F7.4 and AC-N4.2: an internal error exits 3 under every
``fail-on`` (including ``none``), because ``fail-on`` turns off gating on
findings, not on whether the run worked. The tests below pin that amended
contract; the SPEC text that still says exit 0 under ``none`` is stale.
"""

from __future__ import annotations

import dataclasses
import io
import json
import re
from pathlib import Path
from typing import Any

import pytest

from conventiondrift import action
from conventiondrift.checkers import registry
from conventiondrift_testkit import FaultyComponent, replace_checker
from conventiondrift_testkit.fake_gh import FakeGitHub
from fixtures import builders as fx
from unit import action_support

TOKEN = "ghp_FAKE0000000000000000000000000000canary"  # noqa: S105 - dummy test value
CANARY = "FILE-CANARY-2f5a: do not print this"
WITHHELD = "this part of the analysis could not finish; details are withheld"

# The stable shape of one error line: the phrase, a component name and a non-empty
# description. Deliberately not the exact exception class: I-14 Q6 allows any ASCII
# identifier there, and a harmless rename must not red the suite.
_SECTION_LINE = re.compile(r"Internal error in `[^`]+`: \S.+")


def _run(
    tmp_path: Path,
    repo: Path,
    *,
    fail_on: str,
    payload: dict[str, Any] | None,
    hook: Any = None,
) -> tuple[int, str, dict[str, Any], dict[str, bytes], str]:
    """Run one Action invocation and return exit, summary, report, artifacts and stdout."""
    fake = FakeGitHub()
    stdout = io.BytesIO()
    env = action_support.runner_env(
        tmp_path,
        repo,
        inputs={"fail-on": fail_on, "sarif": "false"},
        payload=payload,
    )
    components = fake.components(env=env, stdout=stdout)
    if hook is not None:
        components = hook(components)
    code = action.main(env=env, components=components)
    artifacts = action_support.artifacts(env)
    report = json.loads(artifacts["report.json"]) if "report.json" in artifacts else {}
    return code, action_support.summary(env), report, artifacts, stdout.getvalue().decode("utf-8")


def _faulty_logging_checker(components: Any) -> Any:
    """Replace the logging checker with one that fails as soon as it reads the tree."""
    broken = replace_checker(
        registry(),
        "logging",
        lambda checker: FaultyComponent(checker, fail_on="ast_handlers"),
    )
    return dataclasses.replace(components, checkers=broken)


class _Renderer:
    """A stand-in C11 renderer; the FaultyComponent raises before this is called."""

    def render(self, result: object, *, previous_comment: bool) -> object:
        raise AssertionError("the reporting fault must fire before render")


class _HalfWriteSink:
    """A ``Sinks`` proxy that writes part of the summary, then raises.

    This is the reporting half-write the SPEC does not name: the production summary writer
    appends to ``GITHUB_STEP_SUMMARY`` and a write can stop part-way, leaving a truncated
    section. The proxy delegates every other sink method to the real runner sink, so the
    report artifact and the outputs are written normally before the summary fails.
    """

    def __init__(self, wrapped: Any, path: Path, *, limit: int) -> None:
        self._wrapped = wrapped
        self._path = path
        self._limit = limit
        self.received = ""
        self.prefix = ""

    def __getattr__(self, name: str) -> Any:
        return getattr(self._wrapped, name)

    def summary_section(self, text: str) -> str:
        """Write the first ``limit`` characters, then fail like a broken destination."""
        self.received = text
        self.prefix = text[: self._limit]
        with self._path.open("a", encoding="utf-8") as stream:
            stream.write(self.prefix)
        raise RuntimeError(f"{TOKEN} {CANARY}")


# --- AC-F7.4 ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fail_on", ["none", "new-stale", "any-stale"], ids=["none", "new-stale", "any-stale"]
)
def test_ac_f7_4_checker_fault(tmp_path: Path, fail_on: str) -> None:
    """SPEC AC-F7.4 (CON-78): a failing checker is named in the summary and exits 3."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)

    code, summary, report, artifacts, stdout = _run(
        tmp_path / fail_on,
        fixture.repo.path,
        fail_on=fail_on,
        payload=fixture.pr.event_payload(repo_full_name="octo/demo") if fixture.pr else None,
        hook=_faulty_logging_checker,
    )

    # CON-78: an internal error exits 3 under every fail-on, including none.
    assert code == 3, (fail_on, summary)
    assert "## Internal error" in summary, summary
    assert "Internal error in `checker:logging`" in summary, summary
    assert "details are withheld" in summary, summary
    assert "Traceback" not in summary
    assert 'File "' not in summary

    assert report["internal_errors"][0]["component"] == "checker:logging"
    assert WITHHELD in report["internal_errors"][0]["message"]
    # The failure is inside analysis, so the report artifact is still written.
    assert "report.json" in artifacts
    # The helper collects stdout, so it is examined: no error detail or canary may leak there.
    for forbidden in (WITHHELD, "Traceback", 'File "'):
        assert forbidden not in stdout, forbidden


# --- AC-N4.2 ---------------------------------------------------------------------------------


@pytest.mark.parametrize("fail_on", ["none", "new-stale"], ids=["none", "new-stale"])
def test_ac_n4_2_report_fault(tmp_path: Path, fail_on: str) -> None:
    """SPEC AC-N4.2 (CON-78): a reporting fault exits 3 and keeps a clean section."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)

    code, summary, _report, _artifacts, stdout = _run(
        tmp_path / fail_on,
        fixture.repo.path,
        fail_on=fail_on,
        payload=fixture.pr.event_payload(repo_full_name="octo/demo") if fixture.pr else None,
        hook=lambda components: dataclasses.replace(
            components, renderer=FaultyComponent(_Renderer(), fail_on="render")
        ),
    )

    assert code == 3, (fail_on, summary)
    assert "## Internal error" in summary, summary
    assert _SECTION_LINE.search(summary), summary
    assert "details are withheld" in summary, summary
    assert "Traceback" not in summary
    assert 'File "' not in summary
    for forbidden in ("Traceback", 'File "'):
        assert forbidden not in stdout, forbidden


def test_ac_n4_2_section_no_trace_content_token(tmp_path: Path) -> None:
    """SPEC AC-N4.2: the error section never echoes a token, file content or a stack trace.

    The fault is injected at the summary sink, after ``report.json`` has been written, so
    both the summary and the report can be inspected; an absent report would make the
    report half of the prohibition vacuous. The fault's own message carries the planted
    token and the contents of a real canary file, the realistic leak vector.
    """
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    canary = tmp_path / "canary.txt"
    canary.write_text(CANARY, encoding="utf-8")

    assert canary.read_text(encoding="utf-8") == CANARY

    def hook(components: Any) -> Any:
        sink = FaultyComponent(
            components.sinks,
            fail_on="summary_section",
            fault=lambda point: RuntimeError(f"{TOKEN} {canary.read_text()} at {point}"),
        )
        return dataclasses.replace(components, sinks=sink)

    code, summary, report, artifacts, stdout = _run(
        tmp_path / "run",
        fixture.repo.path,
        fail_on="none",
        payload=fixture.pr.event_payload(repo_full_name="octo/demo") if fixture.pr else None,
        hook=hook,
    )

    assert code == 3, summary
    # Positive proof that the section and its description are present, so the absences
    # below cannot pass because the run produced nothing.
    assert "## Internal error" in summary, summary
    assert _SECTION_LINE.search(summary), summary
    assert "details are withheld" in summary, summary
    assert report["rules"], "the report must be a real report, not an empty file"

    for forbidden in (TOKEN, CANARY, "Traceback", 'File "'):
        assert forbidden not in summary, forbidden
        assert forbidden not in json.dumps(report), forbidden
        assert forbidden not in stdout, forbidden
        assert all(forbidden.encode() not in blob for blob in artifacts.values()), forbidden

    assert "report.json" in artifacts


@pytest.mark.parametrize("fail_on", ["none", "new-stale"], ids=["none", "new-stale"])
def test_ac_n4_2_half_written_summary(tmp_path: Path, fail_on: str) -> None:
    """SPEC AC-N4.2: a summary write that stops part-way still ends in a clean error section.

    The SPEC names the fault only as "during reporting" and does not say what happens to a
    partially written artifact. This test records the choice rather than inventing a rule:
    the bytes already appended stay, and the fallback writer appends the "Internal error"
    section after them, so the truncated section is explicitly marked as a failed run. We do
    not truncate or delete the summary because (a) the production writer only appends
    (DESIGN A-8), (b) earlier sections in the same file may be legitimate, and (c) a rewrite
    is product behaviour the SPEC has not asked for. The partial bytes are the tool's own
    rendered summary, never the fault message, so keeping them cannot leak the token or file
    canary that the fault carries. If the SPEC later requires removal or truncation, this
    test is the place to pin it.
    """
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    run_dir = tmp_path / fail_on
    summary_path = run_dir / "summary"
    probe: dict[str, _HalfWriteSink] = {}

    def hook(components: Any) -> Any:
        sink = _HalfWriteSink(components.sinks, summary_path, limit=40)
        probe["sink"] = sink
        return dataclasses.replace(components, sinks=sink)

    code, summary, report, artifacts, stdout = _run(
        run_dir,
        fixture.repo.path,
        fail_on=fail_on,
        payload=fixture.pr.event_payload(repo_full_name="octo/demo") if fixture.pr else None,
        hook=hook,
    )

    sink = probe["sink"]
    assert code == 3, summary
    # The fault really was a half write: some normal summary bytes landed before the raise.
    assert sink.received, "the normal summary must have reached the sink"
    assert sink.prefix and len(sink.prefix) == 40
    assert summary.startswith(sink.prefix), "the written prefix must survive"
    # The truncation is clearly marked by the error section that follows it.
    assert "## Internal error" in summary, summary
    assert summary.index("## Internal error") >= len(sink.prefix)
    assert _SECTION_LINE.search(summary), summary
    assert "details are withheld" in summary, summary
    assert report["rules"], "report.json is written before the summary sink fails"
    assert "report.json" in artifacts

    for forbidden in (TOKEN, CANARY, "Traceback", 'File "'):
        assert forbidden not in summary, forbidden
        assert forbidden not in json.dumps(report), forbidden
        assert forbidden not in stdout, forbidden
        assert all(forbidden.encode() not in blob for blob in artifacts.values()), forbidden
