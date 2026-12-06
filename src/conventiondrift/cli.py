"""Console-script entry point (I-4).

This module is the thin bridge between the CLI and the pipeline.  It:

1. Parses arguments (``pipeline.args``) and validates (repo path, base/head
   constraints).
2. Delegates to ``core.run`` which owns the single-entry-point safety net:
   BaseException → InternalError, usage error rendering, exit code.

Usage errors exit 2, ``--version`` exits 0, and all other paths go
through ``core.run``.
"""

from __future__ import annotations

import os
import sys

from conventiondrift import __version__


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv

    # Handle --version first (takes precedence over subcommands).
    if "--version" in args:
        print(f"conventiondrift {__version__}")
        return 0

    # Defer heavy imports to avoid importing standard-library-shadownable
    # modules (SEC-SR004): ``core`` → ``fallback`` → ``render.escape`` →
    # ``struct``.  Only import what ``main()`` actually needs.
    from conventiondrift.core import EXIT_USAGE, run
    from conventiondrift.pipeline.args import (
        SUGGEST_PRECEDENCE,
        CliHelpRequested,
        CliUsageError,
        build_parser,
        build_subparser_usage,
        parse_args,
        requested_command,
        validate,
    )

    # Parse arguments; usage errors raise CliUsageError and --help raises
    # CliHelpRequested (argparse already wrote the help text to stdout).
    try:
        parsed = parse_args(args)
    except CliHelpRequested:
        return 0
    except CliUsageError as exc:
        parser = build_parser()
        # I-4: name the subcommand the error came from, not always the first one.
        usage_line = build_subparser_usage(parser, requested_command(args))
        full_message = usage_line + "\n" + f"conventiondrift: error: {exc.message}"
        sys.stderr.write(full_message + "\n")
        return EXIT_USAGE

    # AC-F8.1/AC-F8.2: a local, read-only command. It is answered here, before any
    # pipeline construction, so it opens no git reader, resolves no repository, reads
    # no config and creates no writer: it prints its fixed text and writes nothing.
    if parsed.command == SUGGEST_PRECEDENCE:
        from conventiondrift.render.precedence import render_suggestion

        sys.stdout.write(render_suggestion())
        return 0

    # CLI-level validation (T-031 cases 5-8).
    from pathlib import Path

    repo_root: Path | None = Path(parsed.repo) if parsed.repo else None

    outcome = validate(parsed, repo_root)
    if outcome is not None:
        parser = build_parser()
        usage_line = build_subparser_usage(parser, parsed.command)
        outcome_message = outcome.message or "usage error"
        full_message = usage_line + "\n" + f"conventiondrift: error: {outcome_message}"
        sys.stderr.write(full_message + "\n")
        return EXIT_USAGE

    # Single entrypoint: core.run owns the safety net (exception handling,
    # usage error rendering, exit code policy).
    return run(
        list(args),
        dict(os.environ),
        entry="cli",
        parsed_cli=parsed,
    )


if __name__ == "__main__":
    raise SystemExit(main())
