"""S5: lookup strictly before render, then publish, artifacts, outputs, summary, annotations."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from render_support import item, policy, result

from conventiondrift.components import Components, PublishOutcome, Rendered, SinkStatus
from conventiondrift.model import Outputs, Result
from conventiondrift.pipeline.assemble import Assembled
from conventiondrift.pipeline.builders import render_context, window_for
from conventiondrift.pipeline.publish import publish


@dataclass
class Order:
    """Every sink and client call, in order, so the sequence can be asserted by value."""

    calls: list[str] = field(default_factory=list)


class Client:
    """A ``GitHubClient`` double: C12 never raises, but the failing variant proves ordering."""

    def __init__(self, order: Order, *, fail: bool = False) -> None:
        self.order = order
        self.fail = fail

    def lookup(self, *, repo: str, pr_number: int) -> tuple[bool, str | None]:
        self.order.calls.append("lookup")
        if self.fail:
            raise RuntimeError("lookup blew up")
        return False, None

    def publish(
        self,
        *,
        repo: str,
        pr_number: int,
        run_head_sha: str,
        comment: str | None,
        sarif: str | None,
        sarif_commit_sha: str,
        sarif_ref: str,
    ) -> tuple[PublishOutcome, str | None]:
        self.order.calls.append("client-publish")
        return "posted", None


class Renderer:
    def __init__(self, order: Order, *, sarif: str | None = "{}") -> None:
        self.order = order
        self.sarif = sarif

    def render(self, result: Result, *, previous_comment: bool) -> Rendered:
        self.order.calls.append("render")
        return Rendered("c", "s", (), self.sarif, "{}", "t")


class Sinks:
    def __init__(self, order: Order) -> None:
        self.order = order

    def publish(
        self,
        *,
        repo: str,
        pr_number: int,
        run_head_sha: str,
        comment: str | None,
        sarif: str | None,
        sarif_commit_sha: str,
        sarif_ref: str,
    ) -> tuple[PublishOutcome, str | None]:
        self.order.calls.append("publish")
        return "skipped", None

    def artifact(self, *, name: str, data: bytes) -> Path | None:
        self.order.calls.append(f"artifact:{name}")
        return Path("artifact-dir") / name

    def outputs(self, outputs: Outputs) -> SinkStatus:
        self.order.calls.append("outputs")
        return "written"

    def summary_section(self, text: str) -> SinkStatus:
        self.order.calls.append("summary")
        return "written"

    def annotations(self, lines: Sequence[str]) -> SinkStatus:
        self.order.calls.append("annotations")
        return "written"


def _assembled() -> Assembled:
    context = render_context(
        mode="compare",
        analyzed_sha="b" * 40,
        head_kind=None,
        read_only_reason=None,
        analyzer_python="3.11.7",
        policy_source="base",
        window=window_for(None, 90),
        python_files_found=True,
    )
    return Assembled(result=result([item()], the_policy=policy()), context=context)


def test_lookup_happens_strictly_before_render_and_writes_after() -> None:
    order = Order()
    publish(
        _assembled(),
        env={},
        repo="o/r",
        pr_number=1,
        run_head_sha="b" * 40,
        sarif_commit_sha="c" * 40,
        sarif_ref="refs/pull/1/merge",
        client=Client(order),
        sinks=Sinks(order),
        components=Components(renderer=Renderer(order)),
    )
    assert order.calls == [
        "lookup",
        "render",
        "publish",
        "artifact:report.json",
        "artifact:results.sarif",
        "outputs",
        "summary",
        "annotations",
    ]


def test_a_failing_lookup_never_renders() -> None:
    order = Order()
    with pytest.raises(RuntimeError, match="lookup blew up"):
        publish(
            _assembled(),
            env={},
            repo="o/r",
            pr_number=1,
            run_head_sha="b" * 40,
            sarif_commit_sha="c" * 40,
            sarif_ref="refs/pull/1/merge",
            client=Client(order, fail=True),
            sinks=Sinks(order),
            components=Components(renderer=Renderer(order)),
        )
    assert order.calls == ["lookup"]


def test_a_run_without_sarif_still_sets_all_four_outputs() -> None:
    order = Order()
    published = publish(
        _assembled(),
        env={},
        repo="o/r",
        pr_number=1,
        run_head_sha="b" * 40,
        sarif_commit_sha="c" * 40,
        sarif_ref="refs/pull/1/merge",
        client=Client(order),
        sinks=Sinks(order),
        components=Components(renderer=Renderer(order, sarif=None)),
    )
    assert published.outcome == "skipped"
    assert "artifact:results.sarif" not in order.calls  # nothing to write for a None SARIF body
    assert order.calls.count("outputs") == 1


def test_the_client_honours_github_api_url_when_no_override_is_set() -> None:
    """The normal Action path (``github_base_url is None``) must not disable GitHub I/O.

    ``base_url_override=""`` reads as an override and installs the skipping client, so the
    comment lookup, the PR comment and the SARIF write would silently vanish.
    """
    from conventiondrift.github import GitHubApiClient
    from conventiondrift.pipeline.publish import _client

    client = _client(
        Components(), {"GITHUB_API_URL": "https://api.github.example", "GITHUB_TOKEN": "tok"}
    )
    assert isinstance(client, GitHubApiClient)


def test_an_explicit_github_base_url_is_still_passed_to_the_factory() -> None:
    from conventiondrift.pipeline.publish import _client

    seen: list[tuple[str, str]] = []

    def factory(base_url: str, token: str) -> Client:
        seen.append((base_url, token))
        return Client(Order())

    _client(
        Components(github_client=factory, github_base_url="http://api.test"),
        {"GITHUB_API_URL": "https://api.github.example", "GITHUB_TOKEN": "tok"},
    )
    assert seen == [("http://api.test", "tok")]


def test_the_factory_falls_back_to_github_api_url_when_no_override_is_set() -> None:
    from conventiondrift.pipeline.publish import _client

    seen: list[tuple[str, str]] = []

    def factory(base_url: str, token: str) -> Client:
        seen.append((base_url, token))
        return Client(Order())

    _client(
        Components(github_client=factory),
        {"GITHUB_API_URL": "https://api.github.example", "GITHUB_TOKEN": "tok"},
    )
    assert seen == [("https://api.github.example", "tok")]
