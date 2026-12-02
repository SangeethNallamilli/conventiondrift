"""M1: the production seams resolve, and the default renderer produces every artefact."""

from __future__ import annotations

import dataclasses

from render_support import item, policy, result

from conventiondrift.pipeline.builders import render_context, window_for
from conventiondrift.pipeline.wiring import default_components
from conventiondrift.render.default import DefaultRenderer

CONTEXT = render_context(
    mode="compare",
    analyzed_sha="b" * 40,
    head_kind=None,
    read_only_reason=None,
    analyzer_python="3.11.7",
    policy_source="base",
    window=window_for(None, 90),
    python_files_found=True,
)


def test_every_seam_is_either_concrete_or_documented_as_env_resolved() -> None:
    components = default_components(CONTEXT)
    fields = {
        field.name: getattr(components, field.name) for field in dataclasses.fields(components)
    }
    assert len(fields) == 8
    for name in ("git_reader", "checkers", "extractor", "history", "renderer"):
        assert fields[name] is not None, name
    for name in ("github_client", "github_base_url", "sinks"):
        assert fields[name] is None, name  # resolved at publish time from the run env
    assert fields["checkers"] and "logging" in fields["checkers"]


def test_the_default_renderer_produces_every_artefact() -> None:
    rendered = DefaultRenderer(CONTEXT).render(
        result([item()], the_policy=policy()), previous_comment=False
    )
    assert rendered.comment is not None and rendered.summary and rendered.json and rendered.text
    assert isinstance(rendered.annotations, tuple)
