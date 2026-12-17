"""S5: lookup strictly before render, then publish, artifacts, outputs, summary, annotations."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from render_support import item, policy, result

from conventiondrift.components import Components, PublishOutcome, Rendered, SinkStatus
from conventiondrift.model import Outputs, Result
from conventiondrift.pipeline.assemble import Assembled
from conventiondrift.pipeline.builders import render_context, window_for
from conventiondrift.pipeline.publish import Published, publish
from conventiondrift.render.jsonreport import REPORT_SCHEMA, render_json
from conventiondrift.sinks import ANNOTATIONS_INCOMPLETE, OUTPUTS_INCOMPLETE, SUMMARY_INCOMPLETE
from conventiondrift_testkit import MemorySinks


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


# --- the streaming JSON seam (CON-87 review B3 and the high follow-up) -----------------------


class ArtifactSink(Sinks):
    """``Sinks`` that also records the ``report.json`` bytes it was handed."""

    def __init__(self, order: Order) -> None:
        super().__init__(order)
        self.report_bytes: bytes | None = None

    def artifact(self, *, name: str, data: bytes) -> Path | None:
        self.order.calls.append(f"artifact:{name}")
        if name == "report.json":
            self.report_bytes = data
        return Path("artifact-dir") / name


class StreamingSink(ArtifactSink):
    """An Action-shaped sink: it can stream the report artifact, with no ``report`` method."""

    def artifact_stream(
        self, *, name: str, write: Callable[[Callable[[bytes], None]], None]
    ) -> Path | None:
        self.order.calls.append(f"artifact-stream:{name}")
        chunks: list[bytes] = []
        write(chunks.append)
        self.report_bytes = b"".join(chunks)
        return Path("artifact-dir") / name


class StreamsJsonOnly(ArtifactSink):
    """The B3 duck sink: it claims ``streams_json`` but has no ``artifact_stream``."""

    streams_json = True


class ReportingSink(StreamingSink):
    """A CLI-shaped sink: it can stream the artifact and its ``report`` output."""

    streams_json = True

    def __init__(self, order: Order) -> None:
        super().__init__(order)
        self.reported: bytes | None = None
        self.rendered: Rendered | None = None
        self.json_writer_used = False

    def report(self, rendered: Rendered, *, json_writer: Callable[..., None] | None = None) -> None:
        self.order.calls.append("report")
        self.rendered = rendered
        self.json_writer_used = json_writer is not None
        if json_writer is not None:
            chunks: list[bytes] = []
            json_writer(chunks.append)
            self.reported = b"".join(chunks)


class ReportOnlySink(ArtifactSink):
    """A sink with ``report`` but no streaming, so the eager JSON must reach it."""

    def __init__(self, order: Order) -> None:
        super().__init__(order)
        self.rendered: Rendered | None = None
        self.json_writer_used = False

    def report(self, rendered: Rendered, *, json_writer: Callable[..., None] | None = None) -> None:
        self.rendered = rendered
        self.json_writer_used = json_writer is not None


def test_publish_streams_the_report_artifact_when_the_sink_can_stream() -> None:
    order = Order()
    sink = StreamingSink(order)
    assembled = _assembled()
    publish(
        assembled,
        env={},
        repo="o/r",
        pr_number=1,
        run_head_sha="b" * 40,
        sarif_commit_sha="c" * 40,
        sarif_ref="refs/pull/1/merge",
        client=Client(order),
        sinks=sink,
        components=Components(),
    )
    assert "artifact-stream:report.json" in order.calls
    assert "artifact:report.json" not in order.calls  # not the eager copy
    assert sink.report_bytes is not None
    assert sink.report_bytes == render_json(assembled.result).encode("utf-8")
    assert json.loads(sink.report_bytes)["schema"] == REPORT_SCHEMA


def test_publish_uses_the_eager_report_for_a_non_streaming_sink() -> None:
    order = Order()
    sink = ArtifactSink(order)
    assembled = _assembled()
    publish(
        assembled,
        env={},
        repo="o/r",
        pr_number=1,
        run_head_sha="b" * 40,
        sarif_commit_sha="c" * 40,
        sarif_ref="refs/pull/1/merge",
        client=Client(order),
        sinks=sink,
        components=Components(),
    )
    assert "artifact:report.json" in order.calls
    assert sink.report_bytes == render_json(assembled.result).encode("utf-8")


def test_a_streams_json_only_sink_still_publishes_a_full_report() -> None:
    """B3: claiming ``streams_json`` without ``artifact_stream`` must not yield 0 bytes."""
    order = Order()
    sink = StreamsJsonOnly(order)
    assembled = _assembled()
    publish(
        assembled,
        env={},
        repo="o/r",
        pr_number=1,
        run_head_sha="b" * 40,
        sarif_commit_sha="c" * 40,
        sarif_ref="refs/pull/1/merge",
        client=Client(order),
        sinks=sink,
        components=Components(),
    )
    assert sink.report_bytes
    assert json.loads(sink.report_bytes)["schema"] == REPORT_SCHEMA
    assert sink.report_bytes == render_json(assembled.result).encode("utf-8")


def test_publish_streams_the_report_to_a_reporting_sink() -> None:
    """A CLI-shaped sink gets ``json_writer`` and the exact bytes, not ``rendered.json``."""
    order = Order()
    sink = ReportingSink(order)
    assembled = _assembled()
    publish(
        assembled,
        env={},
        repo="o/r",
        pr_number=1,
        run_head_sha="b" * 40,
        sarif_commit_sha="c" * 40,
        sarif_ref="refs/pull/1/merge",
        client=Client(order),
        sinks=sink,
        components=Components(),
    )
    assert sink.json_writer_used
    assert sink.reported == render_json(assembled.result).encode("utf-8")
    assert sink.reported == sink.report_bytes


def test_a_report_only_sink_gets_the_eager_json() -> None:
    """No ``artifact_stream`` means ``streams_json`` alone cannot disable the eager string."""
    order = Order()
    sink = ReportOnlySink(order)
    assembled = _assembled()
    publish(
        assembled,
        env={},
        repo="o/r",
        pr_number=1,
        run_head_sha="b" * 40,
        sarif_commit_sha="c" * 40,
        sarif_ref="refs/pull/1/merge",
        client=Client(order),
        sinks=sink,
        components=Components(),
    )
    assert not sink.json_writer_used
    assert sink.rendered is not None
    assert sink.rendered.json == render_json(assembled.result)


def test_a_custom_renderer_keeps_the_eager_json_path_even_for_a_streaming_sink() -> None:
    order = Order()
    sink = StreamingSink(order)
    publish(
        _assembled(),
        env={},
        repo="o/r",
        pr_number=1,
        run_head_sha="b" * 40,
        sarif_commit_sha="c" * 40,
        sarif_ref="refs/pull/1/merge",
        client=Client(order),
        sinks=sink,
        components=Components(renderer=Renderer(order)),
    )
    assert "artifact-stream:report.json" not in order.calls
    assert sink.report_bytes == b"{}"  # the custom renderer's rendered.json


# --- CON-102: a refused sink write must not be silent -----------------------------------------


def _publish_into(sinks: MemorySinks) -> Published:
    order = Order()
    return publish(
        _assembled(),
        env={},
        repo="o/r",
        pr_number=1,
        run_head_sha="b" * 40,
        sarif_commit_sha="c" * 40,
        sarif_ref="refs/pull/1/merge",
        client=Client(order),
        sinks=sinks,
        components=Components(renderer=Renderer(order)),
    )


def test_a_refused_summary_write_warns_on_stderr_and_keeps_the_other_outputs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CON-102: a truncated or refused summary is reported, not silent; nothing else is lost."""
    sinks = MemorySinks(summary_status="refused")
    published = _publish_into(sinks)
    captured = capsys.readouterr()
    assert captured.err == SUMMARY_INCOMPLETE + "\n"
    assert captured.out == ""
    assert published.outcome == "skipped"
    assert len(sinks.summaries) == 1
    assert len(sinks.outputs_written) == 1
    assert set(sinks.artifacts) == {"report.json", "results.sarif"}


def test_written_or_unavailable_sinks_emit_no_stderr_warning(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Only "refused" warns: "written" is normal, and "unavailable" means nothing configured."""
    for status in ("written", "unavailable"):
        sinks = MemorySinks(
            summary_status=status,
            outputs_status=status,
            annotations_status=status,
        )
        _publish_into(sinks)
        assert capsys.readouterr() == ("", "")


def test_a_refused_outputs_write_warns_on_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    sinks = MemorySinks(outputs_status="refused")
    _publish_into(sinks)
    assert capsys.readouterr().err == OUTPUTS_INCOMPLETE + "\n"


def test_a_refused_annotations_write_warns_on_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    sinks = MemorySinks(annotations_status="refused")
    _publish_into(sinks)
    assert capsys.readouterr().err == ANNOTATIONS_INCOMPLETE + "\n"
