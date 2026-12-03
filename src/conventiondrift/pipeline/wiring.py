"""The production seams, wired where importing them is allowed (I-2, T-028).

``components`` is the contract module: I-13 C6 item 5 and
``tests/unit/test_components_imports.py`` forbid it from importing any implementation package.
The factory that names ``GitReader``, ``registry()``, ``RuleExtractor``, ``GitHistory`` and
``DefaultRenderer`` therefore lives here, in the composition layer, not in ``components``.
``core.run`` calls it when a seam is ``None``.
"""

from __future__ import annotations

from conventiondrift.checkers import registry
from conventiondrift.components import Components
from conventiondrift.gitread import GitReader
from conventiondrift.history import GitHistory
from conventiondrift.render.context import RenderContext
from conventiondrift.render.default import DefaultRenderer
from conventiondrift.rules.mapping import RuleExtractor

__all__ = ["default_components"]


def default_components(context: RenderContext) -> Components:
    """The production seams (I-2), built once per run.

    Five seams are concrete defaults (git reader, checker registry, extractor, history,
    renderer). ``github_client``, ``github_base_url`` and ``sinks`` stay ``None`` by design:
    they are resolved at publish time from the run's environment (the token client and the
    runner sinks), so there is no environment-free default to build here - the publish stage
    documents that, and the eight-field test pins it.
    """
    return Components(
        git_reader=GitReader,
        checkers=registry(),
        extractor=RuleExtractor(),
        history=GitHistory(),
        renderer=DefaultRenderer(context),
    )
