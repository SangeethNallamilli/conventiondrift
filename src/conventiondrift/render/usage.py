"""Render a usage error to stderr (I-4 exit 2), for both entries.

:func:`render_usage_error` is the CLI shape. It takes the ``UsageErrorOutcome`` produced
when a ``CliUsageError`` is caught at the CLI entry point, or the one a pipeline stage
returns, and writes:

1. The usage line for the invoked subcommand (the top-level synopsis when no
   subcommand is known)
2. The error line (``conventiondrift: error: <message>``)

The synopsis comes from the real parser (``pipeline.args``), so the pipeline path
and the parse-error path cannot disagree, and a ``scan`` run is never labelled
``check``.

:func:`render_action_usage_error` is the Action shape: one error line and no synopsis.
An Action run has no subcommand to name, and a runner log that told the user to run
``conventiondrift scan ...`` would be advice they cannot follow; before this existed an
Action run that ended in a usage error exited 2 with nothing on stdout or stderr at all,
so a runner showed only "Process completed with exit code 2" with no reason.

Both write to stderr by default. No files are written, stdout stays empty, and neither
raises.
"""

from __future__ import annotations

import sys
from typing import TextIO

from conventiondrift.core import UsageErrorOutcome


def render_usage_error(outcome: UsageErrorOutcome, file: TextIO | None = None) -> None:
    """Write the usage line and error line to *file* (default: the current stderr)."""
    # Resolved at call time, not bound at import: a redirected sys.stderr must be honoured.
    out = sys.stderr if file is None else file
    message = outcome.message or ""
    # If there's no message, this is an argparse-level CliUsageError that
    # cli.py has already handled; write a single newline (backwards compat).
    if not message:
        out.write("\n")
        return

    # Construct the usage line from the invoked subcommand.  When called from
    # cli.py (parse_error path) the message already starts with "usage:"
    # so we skip adding another line; otherwise we prepend the parser's own
    # synopsis for this run's command (top-level when it is unknown).
    if message.startswith("usage: "):
        # cli.py has already included the usage line in the message.
        out.write(message + "\n")
    else:
        from conventiondrift.pipeline.args import build_parser, build_subparser_usage

        out.write(build_subparser_usage(build_parser(), outcome.command) + "\n")
        out.write(f"conventiondrift: error: {message}" + "\n")


def render_action_usage_error(outcome: UsageErrorOutcome, file: TextIO | None = None) -> None:
    """Write the Action entry's one error line to *file* (default: the current stderr).

    The line is exactly ``conventiondrift: error: <message>``, the same shape the fallback
    writer uses for an internal error on both entries. There is no synopsis: the Action has
    no subcommand to offer, and printing one would only tell the user to run a command that
    is not what ran.

    Two edge cases, both deliberate:

    * an empty message writes nothing — the CLI's single-newline legacy (for an
      argparse-level ``CliUsageError`` the CLI has already rendered) stays CLI-only;
    * a message that already starts with ``usage: `` is not given a second prefix: it is
      written once, verbatim, after ``conventiondrift: error: ``. Nothing in production
      sends such a message to the Action entry; the rule is here so this renderer can never
      mint a synopsis of its own.
    """
    # Resolved at call time, not bound at import: a redirected sys.stderr must be honoured.
    out = sys.stderr if file is None else file
    message = outcome.message or ""
    if not message:
        return
    out.write(f"conventiondrift: error: {message}\n")
