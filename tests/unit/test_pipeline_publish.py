"""S5: lookup strictly before render, and a failing lookup renders nothing."""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from render_support import item, policy, result

from conventiondrift.components import Components, Rendered
from conventiondrift.pipeline.assemble import Assembled
from conventiondrift.pipeline.builders import render_context, window_for
from conventiondrift.pipeline.publish import publish


@dataclass
class Order:
    calls: list[str]


class Client:
    def __init__(self, order: Order, *, fail: bool = False) -> None:
        self.order = order
        self.fail = fail

    def lookup(self, *, repo: str, pr_number: int):
        self.order.calls.append("lookup")
        if self.fail:
            raise RuntimeError("lookup blew up")
        return False, None


class Renderer:
    def __init__(self, order: Order) -> None:
        self.order = order

    def render(self, result, *, previous_comment):
        self.order.calls.append("render")
        return Rendered(None, "s", (), None, "{}", "t")


class Sinks:
    def __init__(self, order: Order) -> None:
        self.order = order

    def publish(self, **kwargs):
        self.order.calls.append("publish")
        return "skipped", None

    def summary_section(self, text: str):
        self.order.calls.append("summary")
        return "written"

    def annotations(self, lines):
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
    order = Order([])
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
        components=Components(renderer=Renderer(order)),  # type: ignore[arg-type]
    )
    assert order.calls[:3] == ["lookup", "render", "publish"]


def test_a_failing_lookup_never_renders() -> None:
    order = Order([])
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
            components=Components(renderer=Renderer(order)),  # type: ignore[arg-type]
        )
    assert order.calls == ["lookup"]
