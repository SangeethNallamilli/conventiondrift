"""Render a usage error to stderr (I-4 exit 2, CLI-only).

Takes the ``UsageErrorOutcome`` produced when a ``CliUsageError`` is caught
at the CLI entry point, and writes:

1. The usage line (``usage: conventiondrift <prog-line>``)
2. The error line (``conventiondrift: error: <message>``)

Both go to stderr. No files are written, stdout stays empty.

When called from the pipeline (where there is no parser), a basic
usage line is constructed from the subcommand name.
"""

from __future__ import annotations

import sys
from typing import TextIO

from conventiondrift.core import UsageErrorOutcome


def render_usage_error(outcome: UsageErrorOutcome, file: TextIO = sys.stderr) -> None:
    """Write the usage line and error line to *file* (default: stderr)."""
    message = outcome.message or ""
    # If there's no message, this is an argparse-level CliUsageError that
    # cli.py has already handled; write a single newline (backwards compat).
    if not message:
        file.write("\n")
        return

    # Construct a usage line from the known subcommand.  When called from
    # cli.py (parse_error path) the message already starts with "usage:"
    # so we skip adding another line; otherwise we prepend a basic one.
    if message.startswith("usage: "):
        # cli.py has already included the usage line in the message.
        file.write(message + "\n")
    else:
        # Pipeline-level error: construct a basic usage line.
        file.write("usage: conventiondrift check" + "\n")
        file.write(f"conventiondrift: error: {message}" + "\n")
