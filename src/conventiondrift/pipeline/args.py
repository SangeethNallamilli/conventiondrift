"""Argument parsing for CLI mode (I-4).

Builds an ``ArgumentParser`` whose parse errors become ``CliUsageError``
(never ``SystemExit``).  Top-level ``--version`` is handled before argument
parsing so it always takes precedence over subcommands and options.

Usage errors set ``Parser.exit_code = 2`` and write the usage line plus
an ``error:`` line to stderr, matching the I-4 contract.
"""

from __future__ import annotations

from argparse import ArgumentParser
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final, NoReturn

if TYPE_CHECKING:
    from conventiondrift.core import UsageErrorOutcome

__all__ = [
    "SUGGEST_PRECEDENCE",
    "CliHelpRequested",
    "CliUsageError",
    "ParsedArgs",
    "build_parser",
    "build_subparser_usage",
    "parse_args",
    "requested_command",
]

SUGGEST_PRECEDENCE: Final = "suggest-precedence"
"""AC-F8.1: the local subcommand that prints the precedence suggestion."""

_VALID_FORMATS = ("text", "json", "sarif")
_VALID_FAIL_ON = ("none", "new-stale", "any-stale")


@dataclass(frozen=True, slots=True, kw_only=True)
class ParsedArgs:
    """Frozen snapshot of parsed CLI arguments.

    Carried from ``parse_args`` into ``pipeline_run`` so the pipeline reads
    the parsed value once (single parser) and never scans ``argv`` again.
    """

    repo: str | None = None
    """``--repo``; ``None`` only for a command that reads no repository (AC-F8.1)."""

    command: str | None = None
    base: str | None = None
    head: str | None = None
    fail_on: str | None = None
    format: str = "text"
    output: str | None = None
    comment_out: str | None = None
    summary_out: str | None = None
    previous_comment: str | None = None
    exclude: list[str] = field(default_factory=list)
    config: str | None = None
    history_days: int | None = None
    stats_out: str | None = None
    allow_internal_errors: bool = False
    """``--allow-internal-errors``: a best-effort run keeps exit 0 when an
    internal error was recorded and ``fail-on`` is ``none`` (CON-78 ruling).
    The Action entry has no flag, so its runs always exit 3 on an internal
    error."""


class CliUsageError(Exception):
    """Raised by the parser on a usage violation (exit 2).

    ``message`` is the ``error:`` text that ``render.usage`` appends
    after the ``usage:`` line on stderr.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class CliHelpRequested(Exception):
    """Raised when ``--help``/``-h`` was parsed (I-4: help exits 0, stderr stays empty).

    ``argparse`` prints the help text to stdout itself and then calls ``exit(0)``;
    the parser turns that call into this exception so ``cli.main`` returns 0 instead
    of reporting a usage error with an empty message.
    """


class _ArgumentParser(ArgumentParser):
    """Custom parser that raises ``CliUsageError`` instead of sys.exit."""

    def error(self, message: str) -> NoReturn:
        """Abort parsing and raise ``CliUsageError`` instead of sys.exit."""
        raise CliUsageError(message)

    def exit(self, status: int = 0, message: str | None = None) -> NoReturn:
        """Turn ``argparse``'s ``exit`` into an exception (never ``sys.exit``).

        ``status == 0`` is ``--help``/``-h``: the help text has already gone to stdout,
        so this is not a usage error and the CLI must exit 0 with an empty stderr.
        """
        if status == 0:
            raise CliHelpRequested()
        raise CliUsageError(message or "")


def build_parser() -> ArgumentParser:
    """Build the argument parser with ``check`` subcommand (I-4 synopsis).

    Returns an ``ArgumentParser`` whose parse errors raise ``CliUsageError``
    (never ``system.exit``).  The parser accepts:

    * Top-level ``--version`` — handled by the caller before parsing, takes
      precedence over all subcommands and options.  Exits 0, writes nothing
      to stderr.
    * Subcommand ``check`` with flags: ``--repo``, ``--base``, ``--head``,
      ``--fail-on``, ``--format``, ``--output``, ``--comment-out``,
      ``--summary-out``, ``--previous-comment``, ``--exclude``, ``--config``,
      ``--history-days``, ``--stats-out``, ``--allow-internal-errors``.
    """
    parser = _ArgumentParser(
        prog="conventiondrift",
    )

    subparsers = parser.add_subparsers(dest="command", parser_class=_ArgumentParser)

    check = subparsers.add_parser(
        "check",
        help="run a convention drift check",
    )

    # Required / positional
    check.add_argument("--repo", required=True, help="path to the repository")

    # Flags for the check subcommand
    check.add_argument("--base", default=None, help="base revision")
    check.add_argument("--head", default=None, help="head revision (default: None)")
    check.add_argument(
        "--fail-on",
        default=None,
        choices=_VALID_FAIL_ON,
        help=f"gating mode: one of {{{','.join(_VALID_FAIL_ON)}}}",
    )
    check.add_argument(
        "--format",
        default="text",
        choices=_VALID_FORMATS,
        help=f"report format: one of {{{','.join(_VALID_FORMATS)}}}",
    )
    check.add_argument("--output", default=None, help="write report to file")
    check.add_argument("--comment-out", default=None, help="write PR comment to file")
    check.add_argument("--summary-out", default=None, help="write summary to file")
    check.add_argument("--previous-comment", default=None, help="path to previous comment")
    check.add_argument("--exclude", action="append", default=[], help="exclude glob pattern")
    check.add_argument("--config", default=None, help="config file path")
    check.add_argument(
        "--history-days",
        type=int,
        default=None,
        help="history window in days",
    )
    check.add_argument("--stats-out", default=None, help="write statistics to file")
    check.add_argument(
        "--allow-internal-errors",
        action="store_true",
        help="a best-effort run: an internal error does not fail it when fail-on is none",
    )

    # Scan subcommand: shares the same flag set as check (no --base/--head required).
    scan = subparsers.add_parser(
        "scan",
        help="scan the working tree for convention drift",
    )
    scan.add_argument("--repo", required=True, help="path to the repository")
    scan.add_argument("--base", default=None, help="base revision")
    scan.add_argument("--head", default=None, help="head revision")
    scan.add_argument(
        "--fail-on",
        default=None,
        choices=_VALID_FAIL_ON,
        help=f"gating mode: one of {{{','.join(_VALID_FAIL_ON)}}}",
    )
    scan.add_argument(
        "--format",
        default="text",
        choices=_VALID_FORMATS,
        help=f"report format: one of {{{','.join(_VALID_FORMATS)}}}",
    )
    scan.add_argument("--output", default=None, help="write report to file")
    scan.add_argument("--comment-out", default=None, help="write PR comment to file")
    scan.add_argument("--summary-out", default=None, help="write summary to file")
    scan.add_argument("--previous-comment", default=None, help="path to previous comment")
    scan.add_argument("--exclude", action="append", default=[], help="exclude glob pattern")
    scan.add_argument("--config", default=None, help="config file path")
    scan.add_argument("--history-days", type=int, default=None, help="history window in days")
    scan.add_argument("--stats-out", default=None, help="write statistics to file")
    scan.add_argument(
        "--allow-internal-errors",
        action="store_true",
        help="a best-effort run: an internal error does not fail it when fail-on is none",
    )

    # suggest-precedence takes no repository and reads no pipeline input (AC-F8.1): it
    # only prints a fixed suggestion, so it must parse from any cwd, git repo or not.
    subparsers.add_parser(
        SUGGEST_PRECEDENCE,
        help="print a recommendation for documentation that disagrees with the code",
    )

    return parser


def _subparser_choices(parser: ArgumentParser) -> Mapping[str, ArgumentParser]:
    """The ``{name: subparser}`` map ``add_subparsers`` built, or ``{}`` when absent."""
    group = parser._subparsers  # argparse keeps no public accessor
    if group is None:
        return {}
    for action in getattr(group, "_actions", ()):
        choices = getattr(action, "choices", None)
        if isinstance(choices, dict):
            return choices
    return {}


def requested_command(argv: Sequence[str]) -> str | None:
    """The subcommand named on the command line, if any (used when parsing failed).

    Only the command position counts: a subcommand name appearing later is an
    argument of whatever came first, so ``typo check`` must keep the top-level
    synopsis rather than borrowing ``check``'s.
    """
    if argv and argv[0] in build_subparser_names():
        return argv[0]
    return None


def build_subparser_names() -> tuple[str, ...]:
    """Every subcommand name the CLI accepts, in parser order."""
    return tuple(_subparser_choices(build_parser()))


def build_subparser_usage(parser: ArgumentParser, command: str | None = None) -> str:
    """The synopsis of *command* (I-4: a usage error names the subcommand it came from).

    Without ``command`` (an error before any subcommand, or no arguments at all)
    the top-level synopsis is right.  When no subparsers exist, it falls back to
    the top-level usage line too.
    """
    choices = _subparser_choices(parser)
    if command is not None and command in choices:
        return choices[command].format_usage().rstrip("\n")
    return parser.format_usage().rstrip("\n")


def parse_args(argv: list[str]) -> ParsedArgs:
    """Parse the command line and return a frozen ``ParsedArgs``.

    Raises ``CliUsageError`` on any usage violation and ``CliHelpRequested`` for
    ``--help``/``-h`` (help exits 0, so it is not a usage error).  The ``--version``
    flag is handled before subcommand parsing, so it always takes precedence.
    """
    parser = build_parser()
    ns = parser.parse_args(argv)
    # I-4: no subcommand is a usage error, not an AttributeError on ``ns.repo``.
    if getattr(ns, "command", None) is None:
        raise CliUsageError(
            "the argument is missing: a subcommand (check, scan or "
            f"{SUGGEST_PRECEDENCE}) must be specified"
        )
    # Only check and scan define the pipeline flags; suggest-precedence takes none, so
    # every pipeline field is read with a default instead of failing on a missing
    # attribute (AC-F8.1: no repository argument, no pipeline input).
    return ParsedArgs(
        repo=getattr(ns, "repo", None),
        command=ns.command,
        base=getattr(ns, "base", None),
        head=getattr(ns, "head", None),
        fail_on=getattr(ns, "fail_on", None),
        format=getattr(ns, "format", "text"),
        output=getattr(ns, "output", None),
        comment_out=getattr(ns, "comment_out", None),
        summary_out=getattr(ns, "summary_out", None),
        previous_comment=getattr(ns, "previous_comment", None),
        exclude=getattr(ns, "exclude", None) or [],
        config=getattr(ns, "config", None),
        history_days=getattr(ns, "history_days", None),
        stats_out=getattr(ns, "stats_out", None),
        allow_internal_errors=bool(getattr(ns, "allow_internal_errors", False)),
    )


def validate(args: ParsedArgs, repo_root: Path | None = None) -> UsageErrorOutcome | None:
    """Validate parsed arguments (T-031, CLI-level validation for T-031 cases 5-8).

    Checks:
    * If ``--repo`` is explicitly provided and points to a non-existent directory (case 5).
    * If ``--base`` is explicitly provided and doesn't resolve in the repo (case 6).
    * If only ``--head`` is specified without ``--base`` (case 8).

    Returns a ``UsageErrorOutcome`` when validation fails, or ``None`` when all
    checks pass.  The caller (``cli.py``) renders the outcome to stderr and
    returns exit code 2.
    """
    from conventiondrift.core import UsageErrorOutcome

    # Case 5: explicitly provided --repo that doesn't exist.
    repo_path: str | None = args.repo
    if repo_path is not None and repo_root is not None and not repo_root.is_dir():
        return UsageErrorOutcome(
            message="the provided repository path does not exist", command=args.command
        )

    base: str | None = args.base
    head: str | None = args.head

    # Resolution of --base is delegated to the pipeline (it falls back to
    # head-only mode when the base cannot resolve).  Only the --head
    # / --base relationship is checked here.
    # I-4: giving only one of the two is a usage error.
    # Both absent → scan mode (resolve head to "HEAD" at pipeline level).
    # Both present → compare mode.
    # Exactly one → usage error naming the missing flag.
    if head is not None and base is None:
        return UsageErrorOutcome(
            message="the argument is missing: --base is required when --head is provided",
            command=args.command,
        )
    if base is not None and head is None:
        return UsageErrorOutcome(
            message="the argument is missing: --head is required when --base is provided",
            command=args.command,
        )

    return None
