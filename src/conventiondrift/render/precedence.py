"""The ``suggest-precedence`` text: one recommendation, its source, and where to put it.

AC-F8.1: the command prints one fixed sentence telling a coding agent to follow the
repository's existing code over its documentation and to report every inconsistency
between the two, with the source that sentence comes from and at least one
instruction-file location where it can be placed.

AC-F8.2: printing it writes nothing — no file in the repository and none under the
user's home directory is created, modified or deleted. This module only builds a
string: no filesystem access, no environment, no writer, so the command cannot write
even by accident.

The sentence lives in :data:`PRECEDENCE_SENTENCE` alone, so the command and the
tests that pin it read the same string and cannot drift apart.
"""

from __future__ import annotations

from typing import Final

__all__ = [
    "ATTRIBUTION",
    "INSTRUCTION_FILES",
    "PRECEDENCE_SENTENCE",
    "render_suggestion",
]

PRECEDENCE_SENTENCE: Final = (
    "When a repository's documentation and its existing code disagree, follow the "
    "conventions used in the existing code, and in your final reply point out each "
    "inconsistency you found between the documentation and the code."
)
"""The recommendation, verbatim (AC-F8.1). One sentence, no trailing newline."""

ATTRIBUTION: Final = "Xu & Wu, arXiv:2610.30571"
"""Where the recommendation comes from (AC-F8.1: the source names all three)."""

INSTRUCTION_FILES: Final = (
    "AGENTS.md",
    "CLAUDE.md",
    ".github/copilot-instructions.md",
)
"""Instruction files a coding agent reads, so the sentence can be placed in one."""

_LEAD_IN: Final = "Put it in an instruction file the coding agent reads, for example:"


def render_suggestion() -> str:
    """The command's whole stdout body: the sentence, its source, and where to put it.

    Plain text, no ANSI, no trailing spaces, one final newline. Nothing is written
    anywhere else (AC-F8.2).
    """
    lines = [PRECEDENCE_SENTENCE, "", f"Source: {ATTRIBUTION}.", "", _LEAD_IN]
    lines.extend(f"  {name}" for name in INSTRUCTION_FILES)
    return "\n".join(lines) + "\n"
