"""T-029 slice 2: the GitHub Action entry point (I-2, I-4, AC-F9.1).

The Action takes no CLI arguments. It reads the event once, merges the event's own
revisions and PR number over the runner environment, validates the ``fail-on`` input,
and hands the run to :func:`conventiondrift.core.run` with ``entry="action"``.

Two rules shape this module:

- **The event, not the merge-ref sha** (AC-N3.5): the workflow's ``sha`` context names the
  merge ref, so the event's base and head SHAs are merged *over* the environment
  (``{**env, **event.env_overrides()}``). A conflicting merge-ref value cannot become the
  analysed head.
- **An invalid ``fail-on`` is a usage error, before anything runs** (AC-F9.1): an absent,
  unset or empty ``INPUT_FAIL_ON`` means "unset" and is passed through untouched, so the
  policy default (``none``) applies. Any other value outside the three I-6 values writes
  one fixed stderr line and exits 2 without calling ``run()`` — no summary, no annotation,
  no output value.

Nothing else happens here: no event, payload, token or path is printed, there is no
network call and no file of our own.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from typing import Final, get_args

from conventiondrift import core
from conventiondrift.components import Components
from conventiondrift.core import FailOn
from conventiondrift.event import DEPENDABOT_ACTOR, read_event

__all__ = ["FAIL_ON_ERROR", "main"]

FAIL_ON_ERROR: Final = "conventiondrift: error: fail-on must be none, new-stale or any-stale"
"""The one stderr line for an invalid ``fail-on`` input (AC-F9.1, I-4)."""

_VALID_FAIL_ON: Final = tuple(get_args(FailOn))
"""I-6's three values, taken from the type so the message and the check cannot drift."""


def main(
    argv: list[str] | None = None,
    env: Mapping[str, str] | None = None,
    components: Components | None = None,
) -> int:
    """Run one Action invocation and return the process exit status.

    ``argv`` exists only to match the console-script shape and is ignored: the Action
    passes its settings as inputs, never as arguments. ``env`` defaults to the process
    environment and ``components`` to the production seam (I-11).
    """
    del argv  # the Action has no arguments; settings arrive as INPUT_* / the event
    environ: Mapping[str, str] = os.environ if env is None else env
    event = read_event(environ)
    # The event wins over the environment: the merge-ref sha is never the head.
    merged = {**environ, **event.env_overrides()}
    # AC-N3.6 / AC-E.6 / AC-E.24: the one read-only decision, written once for the
    # pipeline to read once. Precedence: Dependabot (always read-only), then an
    # unreadable pull request (provenance unknown, so fail closed), then a fork.
    # "Unreadable fork" cannot occur: an unreadable payload is also where the fork flag
    # would come from, so there is nothing to distinguish.
    if event.actor == DEPENDABOT_ACTOR:
        merged["CONVENTIONDRIFT_READ_ONLY"] = "dependabot"
    elif event.payload_unreadable:
        merged["CONVENTIONDRIFT_READ_ONLY"] = "unreadable"
    elif event.is_fork:
        merged["CONVENTIONDRIFT_READ_ONLY"] = "fork"
    fail_on = merged.get("INPUT_FAIL_ON", "")
    if fail_on and fail_on not in _VALID_FAIL_ON:
        sys.stderr.write(FAIL_ON_ERROR + "\n")
        return core.EXIT_USAGE
    return core.run([], merged, entry="action", components=components)


if __name__ == "__main__":  # pragma: no cover - the Action runs ``main`` from its entry point
    raise SystemExit(main())
