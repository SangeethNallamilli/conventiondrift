"""SR-015: the base-phase token has one production construction site, and only base data feeds it."""

from __future__ import annotations

import ast
from pathlib import Path

from conventiondrift.pipeline.sides import base_phase_done

SRC = Path(__file__).resolve().parents[2] / "src"
ALLOWED = {"core.py", "sides.py"}  # the definition, and its single construction site


def test_the_token_is_built_only_in_its_allowed_module() -> None:
    offenders: list[str] = []
    for path in SRC.rglob("*.py"):
        if path.name in ALLOWED and path.parent.name in {"conventiondrift", "pipeline"}:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "BasePhaseDone":
                offenders.append(str(path.relative_to(SRC)))
    assert offenders == [], f"BasePhaseDone built outside pipeline/sides.py: {offenders}"


def test_the_known_flag_comes_only_from_the_base_side() -> None:
    assert base_phase_done(config_known=True).base_config_known is True
    assert base_phase_done(config_known=False).base_config_known is False
