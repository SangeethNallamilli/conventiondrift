"""Render a usage error to stderr (I-4 exit 2, CLI-only).

Takes the ``UsageErrorOutcome`` produced when a ``CliUsageError`` is caught
at the CLI entry point, or the one a pipeline stage returns, and writes:

1. The usage line for the invoked subcommand (the top-level synopsis when no
   subcommand is known)
2. The error line (``conventiondrift: error: <message>``)

Both go to stderr. No files are written, stdout stays empty.

The synopsis comes from the real parser (``pipeline.args``), so the pipeline path
and the parse-error path cannot disagree, and a ``scan`` run is never labelled
``check``.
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
