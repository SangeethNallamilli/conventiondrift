"""CLI-specific sinks: inert implementation of the ``Sinks`` Protocol (I-2, CON-73).

Every method is a no-op — no ``GITHUB_*`` reads, no filesystem or env writes,
no ``GitHubClient`` calls.  Returned values keep the type contract so the
publisher's ``publish()`` call never crashes when a CLI invocation runs.

This is the *only* place in the CLI path that creates a ``Sinks`` instance:
``_publish()`` passes ``CliSinks()`` for CLI entry, ``ActionSinks()`` (via
``Components.sinks``) for action entry.  Action behaviour is byte-identical
to the CLI path when ``--format`` / ``--output`` are not involved.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path
from typing import IO, TYPE_CHECKING

from conventiondrift.model import Outputs, SinkStatus

if TYPE_CHECKING:  # pragma: no cover - typing only
    from conventiondrift.components import PublishOutcome, Rendered
    from conventiondrift.pipeline.args import ParsedArgs


class CliSinks:
    """Inert ``Sinks`` for CLI mode: never reads env, never writes files.

    When constructed with ``parsed`` (from ``parse_args``), ``report()`` writes
    the requested format to stdout and, when ``--output`` is given, also to the
    file.  Without ``parsed``, all methods remain no-ops.
    """

    def __init__(
        self,
        parsed: ParsedArgs | None = None,
        stdout: IO[str] | None = None,
    ) -> None:
        """Initialise with optional parsed arguments for ``report()``.

        ``stdout`` defaults to ``sys.stdout`` so that overrides (tests that
        inject a ``StringIO``) are respected without changing the method bodies.
        """
        self._parsed = parsed
        self._stdout = stdout if stdout is not None else sys.stdout

    def publish(
        self,
        *,
        repo: str,
        pr_number: int,
        run_head_sha: str,
        comment: str | None,
        sarif: str | None,
        sarif_commit_sha: str,
        sarif_ref: str,
    ) -> tuple[PublishOutcome, str | None]:
        """No-op: CLI does not post PR comments or upload SARIF."""
        return ("skipped", None)

    def report(self, rendered: Rendered) -> None:
        """Write the chosen format (text/json/sarif) to stdout and ``--output``.

        Only runs when ``CliSinks`` was constructed with ``parsed``.  The format
        is selected from ``parsed.format`` — one of ``("text", "json", "sarif")``.
        When ``parsed.output`` is set, the same bytes are also written to that file.
        """
        parsed = self._parsed
        if parsed is None:
            return

        # Choose which artefact to write based on parsed.format.
        body: str | None = None
        if parsed.format == "json":
            body = rendered.json
        elif parsed.format == "sarif":
            body = rendered.sarif
        else:  # text (default)
            body = rendered.text

        if body is None:
            return

        # Write to stdout.
        self._stdout.write(body)
        if not body.endswith("\n"):
            self._stdout.write("\n")

        # Write to --output file when given.
        output_path = parsed.output
        if output_path is not None:
            Path(output_path).write_bytes(body.encode("utf-8"))

        # Write --comment-out when the format carries a comment body.
        comment_path = parsed.comment_out
        if comment_path is not None and rendered.comment is not None:
            Path(comment_path).write_bytes(
                rendered.comment.encode("utf-8"),
            )

        # Write --summary-out when the format carries a summary.
        summary_path = parsed.summary_out
        if summary_path is not None:
            Path(summary_path).write_bytes(
                rendered.summary.encode("utf-8"),
            )

    def outputs(self, outputs: Outputs) -> SinkStatus:
        """No-op: CLI does not write ``GITHUB_OUTPUT``."""
        return "unavailable"

    def summary_section(self, text: str) -> SinkStatus:
        """No-op: CLI does not write ``GITHUB_STEP_SUMMARY``."""
        return "unavailable"

    def annotations(self, lines: Sequence[str]) -> SinkStatus:
        """No-op: CLI does not write workflow-command annotations."""
        return "unavailable"

    def artifact(self, *, name: str, data: bytes) -> Path | None:
        """No-op: CLI does not write ``$RUNNER_TEMP`` artifacts."""
        return None
