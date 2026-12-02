"""The base phase token's only production construction site (SR-015, I-13 C4)."""

from __future__ import annotations

from conventiondrift.core import BasePhaseDone

__all__ = ["base_phase_done"]


def base_phase_done(*, config_known: bool) -> BasePhaseDone:
    """The proof that the base config load has run, built once per run from base-side data.

    ``config_known`` is True only when a base-side config file was seen to exist: it is never
    inferred from head-side data or from an input, so it can only close the gate (D-PM-32).
    This function is the production construction site; ``tests/unit/test_base_phase_token.py``
    pins that no other ``src/`` module builds the token.
    """
    return BasePhaseDone(base_config_known=config_known)
