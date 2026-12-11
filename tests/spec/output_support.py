"""Shared helpers for the AC-F6 and AC-F7 output suites (CON-40 slice S2).

Every suite drives the real Action entrypoint over a real-git fixture and reads the
runner's own surfaces (report, comment bodies, stdout commands, summary) or the
stateful fake GitHub API. Nothing here is a product seam.
"""

from __future__ import annotations

import io
import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

from conventiondrift import action
from conventiondrift.cli import main as cli_main
from conventiondrift.components import Rendered
from conventiondrift.model import Result
from conventiondrift.render.context import RenderContext, WindowAnchor
from conventiondrift.render.default import DefaultRenderer
from conventiondrift_testkit.fake_gh import FakeGitHub
from fixtures import builders as fx
from unit import action_support

_PROP = re.compile(r"^::(?P<command>[a-z-]+) (?P<props>[^:]*)::(?P<message>.*)$")


def fake_for(fixture: fx.Fixture) -> FakeGitHub:
    assert fixture.pr is not None
    return FakeGitHub(head_sha=fixture.pr.head, pr_number=fixture.pr.number)


def run_action(
    workdir: Path,
    fixture: fx.Fixture,
    fake: FakeGitHub,
    *,
    inputs: dict[str, str] | None = None,
    components: Any = None,
    payload: dict[str, Any] | None = None,
) -> tuple[int, str, dict[str, Any], str]:
    """One Action run over ``fixture``; returns (exit, summary, report, stdout)."""
    assert fixture.pr is not None
    stdout = io.BytesIO()
    env = action_support.runner_env(
        workdir,
        fixture.repo.path,
        inputs={"sarif": "false"} if inputs is None else inputs,
        payload=payload or fixture.pr.event_payload(repo_full_name="octo/demo"),
    )
    wired = fake.components(env=env, stdout=stdout)
    if components is not None:
        wired = replace(wired, renderer=components)
    code = action.main(env=env, components=wired)
    artifacts = action_support.artifacts(env)
    report = json.loads(artifacts["report.json"]) if "report.json" in artifacts else {}
    return code, action_support.summary(env), report, stdout.getvalue().decode("utf-8")


def rules(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {rule["id"]: rule for rule in report.get("rules", ())}


def commands(stdout: str) -> list[tuple[str, dict[str, str], str]]:
    parsed: list[tuple[str, dict[str, str], str]] = []
    for line in stdout.splitlines():
        match = _PROP.match(line)
        if match is None:
            continue
        props = dict(item.split("=", 1) for item in match.group("props").split(",") if item)
        parsed.append((match.group("command"), props, match.group("message")))
    return parsed


def run_cli(
    fixture: fx.Fixture,
    out: Path,
    *extra: str,
) -> tuple[int, bytes, bytes]:
    """Run ``check`` through the CLI; returns (exit, report bytes, comment bytes)."""
    assert fixture.pr is not None
    out.mkdir(parents=True, exist_ok=True)
    report = out / "report.json"
    comment = out / "comment.md"
    code = cli_main(
        [
            "check",
            "--repo",
            str(fixture.repo.path),
            "--base",
            fixture.pr.base_tip,
            "--head",
            fixture.pr.head,
            "--format",
            "json",
            "--output",
            str(report),
            "--comment-out",
            str(comment),
            *extra,
        ]
    )
    return code, report.read_bytes(), comment.read_bytes()


class CapturingRenderer:
    """A renderer that records the run's ``Result`` and pins the analyzer version.

    The snapshot suite needs the real ``Result`` the pipeline built, but the summary's
    ``Analyzer Python`` line varies by host. Every other context field is reconstructed
    exactly as ``pipeline.builders.render_context`` builds it; only ``analyzer_python``
    is pinned to 3.11.7, which the snapshot file records.
    """

    def __init__(self) -> None:
        self.result: Result | None = None

    def _context(self, result: Result) -> RenderContext:
        anchor = (
            WindowAnchor(
                sha=result.head_sha,
                iso=result.window.end.isoformat(),
                days=result.window.days,
            )
            if result.window.available and result.window.end is not None
            else None
        )
        return RenderContext(
            mode=result.mode,
            analyzed_sha=result.head_sha,
            head_kind=None,
            read_only_reason=None,
            analyzer_python="3.11.7",
            policy_source=result.policy.source,
            window_anchor=anchor,
            python_files_found=True,
        )

    def render(self, result: Result, *, previous_comment: bool) -> Rendered:
        self.result = result
        return DefaultRenderer(self._context(result)).render(
            result, previous_comment=previous_comment
        )
