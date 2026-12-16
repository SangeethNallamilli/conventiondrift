"""Shared harness for the CON-42 slice C secret-leak tests (SEC-T12, SEC-T13).

One full Action run over the AC-F5.1 fixture, wired to the stateful fake GitHub API and to
the runner's real sink paths, so a test can read every output surface the Action writes:
the comment body, the job summary, the workflow commands (annotations), stdout, stderr, the
report JSON, the SARIF document, the step outputs and the artifacts. Nothing here is a
product seam; the only replacements are the fake transport and the renderer, and the
renderer replacement is used only where a test has to look at what the renderer received.
"""

from __future__ import annotations

import base64
import io
from contextlib import redirect_stderr
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import quote

from conventiondrift import action
from conventiondrift.components import Rendered
from conventiondrift.model import Result
from conventiondrift.render.context import RenderContext, WindowAnchor
from conventiondrift.render.default import DefaultRenderer
from conventiondrift_testkit.fake_gh import TOKEN, FakeGitHub
from fixtures import builders as fx
from unit import action_support

ENCODINGS: dict[str, Any] = {
    "raw": lambda value: value,
    "url-encoded": lambda value: quote(value, safe=""),
    "base64": lambda value: base64.b64encode(value.encode("utf-8")).decode("ascii"),
}
"""The three encodings a token could survive in: as written, percent-encoded, base64."""

ENCODED_CANARY = "ghp_canary+with/reserved?chars&and=more"
"""A canary that needs percent-encoding, so the encoded leg exercises the encoder.

A GitHub token is ``[A-Za-z0-9_]``, and ``quote`` escapes none of those, so encoding the real
token shape would repeat the raw leg byte for byte. Raw and base64 keep the token shape; the
URL-encoded leg searches this value instead, which contains ``+ / ? & =``.
"""


def needles(canary: str) -> list[tuple[str, str]]:
    """The three needles to search for, with a URL-encoded leg that is genuinely encoded."""
    url_needle = ENCODINGS["url-encoded"](ENCODED_CANARY)
    assert url_needle != ENCODED_CANARY, "the URL-encoded leg must really encode its value"
    return [
        ("raw", ENCODINGS["raw"](canary)),
        ("base64", ENCODINGS["base64"](canary)),
        ("url-encoded", url_needle),
    ]


@dataclass(slots=True)
class RunCapture:
    """Everything one Action run wrote, kept as the runner would see it."""

    root: Path
    env: dict[str, str]
    code: int
    stdout: str
    stderr: str
    fake: FakeGitHub
    renderer: RecordingRenderer | None = None

    def normalized(self, text: str) -> str:
        """The text with this run's own root folded away, so two runs can be compared."""
        return text.replace(str(self.root), "<run>")

    @property
    def summary(self) -> str:
        return self.normalized(action_support.summary(self.env))

    @property
    def outputs(self) -> dict[str, str]:
        read = action_support.outputs(self.env)
        return {name: self.normalized(value) for name, value in read.items()}

    @property
    def artifacts(self) -> dict[str, bytes]:
        return action_support.artifacts(self.env)

    @property
    def annotations(self) -> str:
        return "\n".join(line for line in self.stdout.splitlines() if line.startswith("::"))

    @property
    def comment(self) -> str:
        """The sticky comment this run wrote, not the raw API state (decoys included)."""
        return "\n".join(str(comment.get("body", "")) for comment in self.fake.ours())

    @property
    def sarif(self) -> str:
        """The SARIF the run produced, from the uploaded payload and any local artifact."""
        parts = list(self.fake.sarif_texts())
        for name, data in self.artifacts.items():
            if name.endswith(".sarif"):
                parts.append(data.decode("utf-8", "replace"))
        return "\n".join(parts)

    @property
    def log(self) -> str:
        return self.stdout + self.stderr

    def artifacts_text(self) -> str:
        return "\n".join(
            f"{name}\n{data.decode('utf-8', 'replace')}" for name, data in self.artifacts.items()
        )

    def surfaces(self) -> dict[str, str]:
        """Every place a secret must never appear, named as a reviewer would name it."""
        return {
            "comment body": self.comment,
            "job summary": self.summary,
            "annotations": self.annotations,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "log": self.log,
            "report.json": self.artifacts.get("report.json", b"").decode("utf-8", "replace"),
            "SARIF": self.sarif,
            "step outputs": "\n".join(f"{k}={v}" for k, v in self.outputs.items()),
            "artifacts": self.artifacts_text(),
            "request bodies": "\n".join(
                request.body.decode("utf-8", "replace")
                for request in self.fake.requests
                if request.body is not None
            ),
            "request urls": "\n".join(request.url for request in self.fake.requests),
        }


class RecordingRenderer:
    """The production renderer, remembering the results and the text it was asked to render.

    The context is rebuilt from the ``Result`` the pipeline hands to the seam, exactly as the
    snapshot suite does it, with the analyzer version taken from the run itself. Two runs of
    the same fixture therefore render through one identical context, which is what lets the
    decoy test compare their bytes.
    """

    def __init__(self) -> None:
        self.results: list[Result] = []
        self.bodies: list[str] = []

    def render(self, result: Result, *, previous_comment: bool) -> Rendered:
        self.results.append(result)
        anchor = (
            WindowAnchor(
                sha=result.head_sha,
                iso=result.window.end.isoformat(),
                days=result.window.days,
            )
            if result.window.available and result.window.end is not None
            else None
        )
        context = RenderContext(
            mode=result.mode,
            analyzed_sha=result.head_sha,
            head_kind=None,
            read_only_reason=None,
            analyzer_python=result.analyzer_python,
            policy_source=result.policy.source,
            window_anchor=anchor,
            python_files_found=True,
        )
        rendered = DefaultRenderer(context).render(result, previous_comment=previous_comment)
        self.bodies.append(rendered.comment)
        return rendered

    def seen_text(self) -> str:
        """Everything the renderer was given, as one searchable string."""
        return "\n".join(repr(result) for result in self.results) + "\n" + "\n".join(self.bodies)


@dataclass(slots=True)
class _Side:
    """The mutable half of a capture, filled in after ``action.main`` returns."""

    code: int = 0
    stdout: str = ""
    stderr: str = ""


def f5_1_fixture(root: Path) -> fx.Fixture:
    """The AC-F5.1 fixture: a PR that makes one rule stale, so every sink gets content."""
    return fx.f5_1_requests_to_httpx(root / "fixture")


def decoy_comment(body: str, *, comment_id: int = 41) -> dict[str, Any]:
    """Another user's comment, in the shape the API returns."""
    return {
        "id": comment_id,
        "user": {"login": "mallory", "type": "User"},
        "body": body,
        "issue_url": "https://api.github.test/repos/octo/demo/issues/1",
    }


def run_action(
    root: Path,
    fixture: fx.Fixture,
    *,
    token: str | None = None,
    comments: list[dict[str, Any]] | None = None,
    renderer: RecordingRenderer | None = None,
    inputs: dict[str, str] | None = None,
) -> RunCapture:
    """One full Action run over *fixture*, with every runner surface kept."""
    assert fixture.pr is not None
    fake = FakeGitHub(head_sha=fixture.pr.head, pr_number=fixture.pr.number)
    fake.comments.extend(comments or [])
    fake.allow_all_writes()
    env = action_support.runner_env(
        root / "run",
        fixture.repo.path,
        inputs={"sarif": "true"} if inputs is None else inputs,
        payload=fixture.pr.event_payload(repo_full_name="octo/demo"),
    )
    if token is not None:
        env["GITHUB_TOKEN"] = token
    out = io.BytesIO()
    wired = fake.components(env=env, stdout=out, token=TOKEN if token is None else token)
    if renderer is not None:
        wired = replace(wired, renderer=renderer)
    side = _Side()
    stderr = io.StringIO()
    with redirect_stderr(stderr):
        side.code = action.main(env=env, components=wired)
    side.stderr = stderr.getvalue()
    side.stdout = out.getvalue().decode("utf-8", "replace")
    return RunCapture(
        root=root,
        env=env,
        code=side.code,
        stdout=side.stdout,
        stderr=side.stderr,
        fake=fake,
        renderer=renderer,
    )


def run_f5_1(root: Path, **kwargs: Any) -> RunCapture:
    """A run over a fresh AC-F5.1 fixture."""
    return run_action(root, f5_1_fixture(root), **kwargs)
