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

import os
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import IO, TYPE_CHECKING

from conventiondrift.model import Outputs, SinkStatus
from conventiondrift.sinks import stream_json_chunks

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

    streams_json = True
    """The report.json bytes can be streamed here; ``publish`` then skips the eager string."""

    def artifact_stream(self, *, name: str, write: object) -> None:
        """CLI and artifacts: a no-op, but present so the publisher streams instead of copying."""
        return None

    def report(self, rendered: Rendered, *, json_writer: object = None) -> None:
        """Write the chosen format (text/json/sarif) to stdout and ``--output``.

        Only runs when ``CliSinks`` was constructed with ``parsed``.  The format
        is selected from ``parsed.format`` — one of ``("text", "json", "sarif")``.
        When ``parsed.output`` is set, the same bytes are also written to that file.
        """
        parsed = self._parsed
        if parsed is None:
            return

        if parsed.format == "json" and json_writer is not None:
            # Stream the I-9 bytes to stdout and --output without a whole-document string.
            self._write_json_stream(json_writer, parsed.output)
            self._write_side_files(rendered, parsed)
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

        self._write_side_files(rendered, parsed)

    def _write_stdout_chunk(self, chunk: bytes) -> None:
        """Write ASCII JSON bytes to stdout without a decode/encode round trip when possible.

        ``sys.stdout`` is a ``TextIOWrapper`` in production and exposes its binary
        ``buffer``; tests inject a ``StringIO``, which has no buffer and takes the text path.
        """
        buffer = getattr(self._stdout, "buffer", None)
        if buffer is not None:
            buffer.write(chunk)
        else:
            self._stdout.write(chunk.decode("ascii"))

    def _write_json_stream(self, json_writer: object, output_path: str | None) -> None:
        """Stream the JSON chunks once, to stdout and ``--output`` as they arrive.

        ``--output`` is written to a temporary file in the same directory and renamed into
        place only after the last chunk, so a serializer error never leaves a truncated
        output file (CON-87 review B2). The exception still propagates and the CLI fails.
        """
        stdout_buffer = getattr(self._stdout, "buffer", None)
        if output_path is None:
            if stdout_buffer is not None:
                stream_json_chunks(stdout_buffer, json_writer)  # type: ignore[arg-type]
            else:
                json_writer(self._write_stdout_chunk)  # type: ignore[operator]
            return
        target_path = Path(output_path)
        fd, temp_name = tempfile.mkstemp(
            dir=target_path.parent, prefix=f".{target_path.name}.", suffix=".tmp"
        )
        os.close(fd)
        temporary = Path(temp_name)
        try:
            with temporary.open("wb") as target:
                write_stdout = self._write_stdout_chunk
                write_file = target.write

                def both(_stream: object, chunk: bytes) -> None:
                    write_stdout(chunk)
                    write_file(chunk)

                stream_json_chunks(
                    target,
                    json_writer,  # type: ignore[arg-type]
                    write_target=both,
                )
            os.replace(temporary, target_path)
        finally:
            temporary.unlink(missing_ok=True)

    def _write_side_files(self, rendered: Rendered, parsed: ParsedArgs) -> None:
        """``--comment-out`` and ``--summary-out``, shared by both report paths."""
        if parsed.comment_out is not None and rendered.comment is not None:
            Path(parsed.comment_out).write_bytes(rendered.comment.encode("utf-8"))
        if parsed.summary_out is not None:
            Path(parsed.summary_out).write_bytes(rendered.summary.encode("utf-8"))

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
