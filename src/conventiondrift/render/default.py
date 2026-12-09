"""The production C11 renderer: the existing render functions behind the Renderer protocol."""

from __future__ import annotations

from dataclasses import dataclass

from conventiondrift.components import Rendered
from conventiondrift.model import Result
from conventiondrift.render.annotations import render_annotations
from conventiondrift.render.comment import render_comment
from conventiondrift.render.context import RenderContext
from conventiondrift.render.jsonreport import render_json
from conventiondrift.render.sarif import render_sarif
from conventiondrift.render.summary import render_summary
from conventiondrift.render.text import render_text

__all__ = ["DefaultRenderer"]


@dataclass(frozen=True, slots=True)
class DefaultRenderer:
    """C11 over one run's decided facts; it holds the frozen ``RenderContext`` T-028 built.

    ``include_json`` is off only when the caller streams the JSON report itself (CON-87):
    a CLI run in another format, or a sink that writes ``report.json`` chunk by chunk.
    """

    context: RenderContext
    include_json: bool = True

    def render(self, result: Result, *, previous_comment: bool) -> Rendered:
        """Every C11 artefact for ``result``; comment/SARIF follow the policy toggles."""
        return Rendered(
            comment=render_comment(result, previous_comment=previous_comment),
            summary=render_summary(result, self.context),
            annotations=render_annotations(result, self.context),
            sarif=render_sarif(result) if result.policy.sarif else None,
            json=render_json(result) if self.include_json else "",
            text=render_text(result, self.context),
        )
