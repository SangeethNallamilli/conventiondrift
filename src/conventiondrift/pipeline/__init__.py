"""The staged C3-to-C12 pipeline (T-028, DESIGN §2): ``core._pipeline`` only sequences stages.

Each stage is a small object with ``name`` and ``run(state)``; ``run_stages`` applies them in
order and returns the final state. Stages own one concern each (resolve, base, head, verdicts,
assemble, publish) so the pipeline cannot grow into a single function, and every dependency is
reached through the ``Components`` seams rather than a concrete import.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar

__all__ = ["Stage", "StageResult", "run_stages", "stages"]

State = TypeVar("State")


class Stage(Protocol, Generic[State]):
    """One pipeline stage: a stable name for diagnostics and a pure state transition."""

    name: str

    def run(self, state: State) -> State: ...


@dataclass(frozen=True, slots=True)
class StageResult(Generic[State]):
    """What a run produced, plus the stages that ran, in order (for the internal-error note)."""

    state: State
    completed: tuple[str, ...]


def run_stages(sequence: Iterable[Stage[State]], state: State) -> StageResult[State]:
    """Apply ``sequence`` in order. A raising stage stops the run and its name is not recorded."""
    completed: list[str] = []
    for stage in sequence:
        state = stage.run(state)
        completed.append(stage.name)
    return StageResult(state, tuple(completed))


def stages(*items: Stage[State]) -> tuple[Stage[State], ...]:
    """A pipeline as a tuple, so the order is written once and is easy to assert in tests."""
    return tuple(items)
