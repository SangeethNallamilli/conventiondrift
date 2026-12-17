"""The production output sinks (I-2 ``Sinks``; CON-73).

``EnvSinks`` writes the runner-side outputs: the four ``GITHUB_OUTPUT`` values, the
``GITHUB_STEP_SUMMARY`` sections (the fallback writer's last path, I-14), the workflow-command
annotations on stdout, and ``$RUNNER_TEMP`` artifacts. It never raises for a refused or
unavailable destination: every method returns a ``SinkStatus`` (or ``None`` from ``artifact``),
so the fallback can call it last without losing the stderr report. ``ActionSinks`` adds
``publish``, which delegates unchanged to the C12 ``GitHubClient.publish``; this module never
imports ``github`` at runtime, so the fallback path does not load the HTTP stack.

The file rules are the ones the summary writer already had (SR ruling on T-006b): open without
following a symlink where ``O_NOFOLLOW`` exists, ``lstat`` first where it does not (Windows),
refuse anything that is not a regular file, append, and never inherit the descriptor. The flags
are injectable so ``fallback`` can pass its own module-level values, which the existing tests
monkeypatch to simulate a platform without ``O_NOFOLLOW``.
"""

from __future__ import annotations

import os
import re
import stat
import sys
import tempfile
import threading
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, Final, cast

from conventiondrift.model import Outputs, SinkStatus
from conventiondrift.render.escape import output_heredoc

if TYPE_CHECKING:  # pragma: no cover - typing only, keeps ``github`` out of this import path
    from conventiondrift.components import GitHubClient, PublishOutcome

__all__ = [
    "ANNOTATIONS_INCOMPLETE",
    "ARTIFACT_DIR",
    "NOFOLLOW",
    "OUTPUTS_INCOMPLETE",
    "OUTPUT_ENV",
    "OUTPUT_NAMES",
    "REPARSE_POINT",
    "SUMMARY_ENV",
    "SUMMARY_INCOMPLETE",
    "SUMMARY_OPEN_FLAGS",
    "SUMMARY_REFUSED",
    "TEMP_ENV",
    "ActionSinks",
    "EnvSinks",
    "stream_json_chunks",
]

SUMMARY_ENV: Final = "GITHUB_STEP_SUMMARY"
OUTPUT_ENV: Final = "GITHUB_OUTPUT"
TEMP_ENV: Final = "RUNNER_TEMP"
ARTIFACT_DIR: Final = "conventiondrift"
"""The subdirectory of ``RUNNER_TEMP`` that holds the run's artifacts."""

SUMMARY_REFUSED: Final = (
    "conventiondrift: the job summary file could not be used; writing to stderr instead"
)
"""The warning when the summary file is refused or can't be written; never the path or OS text."""

SUMMARY_INCOMPLETE: Final = (
    "conventiondrift: the job summary write was refused; the job summary may be incomplete"
)
OUTPUTS_INCOMPLETE: Final = (
    "conventiondrift: the job outputs write was refused; the run outputs may be missing"
)
ANNOTATIONS_INCOMPLETE: Final = (
    "conventiondrift: the workflow annotations write was refused; annotations may be missing"
)
"""Fixed stderr warnings when publish's sink reports a refused write (CON-102).

They never name the path or the OS error, and they do not change the exit status.
"""

NOFOLLOW: Final[int] = getattr(os, "O_NOFOLLOW", 0)
"""The platform's ``O_NOFOLLOW`` (0 where there is none, as on Windows)."""
REPARSE_POINT: Final[int] = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
"""The Windows reparse-point attribute bit, checked where ``O_NOFOLLOW`` is missing."""

_APPEND_FLAGS: Final = (
    os.O_WRONLY
    | os.O_APPEND
    | os.O_CREAT
    | NOFOLLOW
    | getattr(os, "O_CLOEXEC", 0)
    | getattr(os, "O_NONBLOCK", 0)
    | getattr(os, "O_BINARY", 0)
)
SUMMARY_OPEN_FLAGS: Final = _APPEND_FLAGS
"""How the summary and output files are opened (SR ruling on T-006b).

Append, created if missing; a symlink is refused where ``O_NOFOLLOW`` exists; the fd is not
inherited. ``O_NONBLOCK`` keeps a FIFO from blocking the open (it fails, or is refused by the
regular-file check); it changes nothing for a regular file. ``O_BINARY`` matters on Windows.
"""

OUTPUT_NAMES: Final = ("stale-count", "new-stale-count", "report-path", "sarif-path")
"""The four ``GITHUB_OUTPUT`` names, in the order they are written."""

_ARTIFACT_NAME: Final = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
_NONBLOCK: Final = getattr(os, "O_NONBLOCK", 0)


def _no_link_before_open(path: str, *, nofollow: int) -> bool:
    """False if ``path`` must be refused before the open (SR ruling for Windows).

    Only where the open flags have no ``O_NOFOLLOW``: ``lstat`` the path; a missing file is
    created as before, any other error refuses, and so does a symlink or a reparse point.
    """
    if nofollow:
        return True
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return True
    except (OSError, ValueError):  # ValueError: a NUL byte in the path
        return False
    if stat.S_ISLNK(st.st_mode):
        return False
    return not getattr(st, "st_file_attributes", 0) & REPARSE_POINT


def _artifact_target_replaceable(path: Path) -> bool:
    """False when ``path`` exists and is not a plain regular file (CON-87 review B2).

    The streaming writer replaces ``path`` with ``os.replace`` after the last chunk. A
    missing path is fine; an existing regular file is replaced atomically; a symlink,
    reparse point, FIFO or folder is refused, so the atomic rename can never publish over a
    link someone planted at the artifact name.
    """
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False
    if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & REPARSE_POINT:
        return False
    return stat.S_ISREG(st.st_mode)


def _write_file(
    path: str,
    data: bytes,
    *,
    flags: int,
    nofollow: int,
    mode: str,
    permission: int,
) -> bool:
    """One-shot :func:`_write_file_stream`."""

    def write_all(target: BinaryIO) -> None:
        target.write(data)

    return _write_file_stream(
        path,
        write_all,
        flags=flags,
        nofollow=nofollow,
        mode=mode,
        permission=permission,
    )


def stream_json_chunks(
    target: BinaryIO,
    produce: Callable[[Callable[[bytes], None]], None],
    *,
    write_target: Callable[[BinaryIO, bytes], object] | None = None,
) -> None:
    """Run ``produce`` while a writer thread writes its chunks to ``target``.

    Large JSON artifacts are CPU-bound to serialize and bandwidth-bound to write; doing both
    in one thread makes their times add. The bounded queue keeps memory small, propagates
    writer errors, and joins the thread before returning so the caller's temp-file/rename
    path still only sees complete output.
    """
    queued: deque[bytes] = deque()
    room = threading.Condition()
    max_chunks = 4  # bounded queue: at most four large chunks in flight
    done = False
    failure: list[BaseException] = []
    writer_target = write_target or (lambda stream, data: stream.write(data))

    def writer() -> None:
        nonlocal done
        try:
            while True:
                with room:
                    while not queued and not done:
                        room.wait()
                    if not queued and done:
                        break
                    chunk = queued.popleft()
                    room.notify_all()
                writer_target(target, chunk)
            target.flush()
        except BaseException as exc:  # noqa: BLE001 -- re-raised to the producer/caller
            with room:
                failure.append(exc)
                done = True
                room.notify_all()

    thread = threading.Thread(target=writer, name="conventiondrift-json-writer", daemon=True)
    thread.start()

    def emit(chunk: bytes) -> None:
        with room:
            while len(queued) >= max_chunks and not failure:
                room.wait()
            if failure:
                raise failure[0]
            queued.append(chunk)
            room.notify_all()

    try:
        produce(emit)
    finally:
        with room:
            done = True
            room.notify_all()
        thread.join()
    if failure:
        raise failure[0]


def _write_file_stream(
    path: str,
    write: Callable[[BinaryIO], None],
    *,
    flags: int,
    nofollow: int,
    mode: str,
    permission: int,
    raise_value_error: bool = False,
) -> bool:
    """Write ``data`` to ``path`` as a regular file; False if it was refused.

    The one hardened writer for every file sink (the summary, the outputs and the artifacts).
    The file must open with ``flags`` and ``fstat`` as a regular file, so a FIFO is refused
    instead of blocking the open (``O_NONBLOCK`` is in the flags). Without ``O_NOFOLLOW``,
    ``_no_link_before_open`` runs first. The descriptor is closed on every path, including a
    failed ``fdopen``; a write that fails part-way can leave a truncated file, and the caller
    reports that through its return value.

    An ``OSError`` from ``write`` is a refused destination. A ``ValueError`` is a refused
    destination too, unless ``raise_value_error`` is set: the summary and outputs writers
    keep the fallback contract, while the streamed report must let a serializer
    ``ValueError`` fail the run instead of looking like a refused sink (CON-87 review B2).
    Any other exception always propagates.
    """
    if not _no_link_before_open(path, nofollow=nofollow):
        return False
    try:
        fd = os.open(path, flags, permission)
    except (OSError, ValueError):  # ValueError: a NUL byte in the path
        return False
    try:
        regular = stat.S_ISREG(os.fstat(fd).st_mode)
    except OSError:
        regular = False
    if not regular:
        os.close(fd)
        return False
    try:
        target = cast("BinaryIO", os.fdopen(fd, mode))
    except (OSError, ValueError):  # never leak the descriptor if the wrapper cannot be made
        os.close(fd)
        return False
    try:
        with target:
            write(target)
    except OSError:  # the context manager has closed the descriptor
        return False
    except ValueError:
        if raise_value_error:
            raise
        return False
    return True


def _stdout_binary() -> BinaryIO | None:
    """``sys.stdout``'s byte stream, or None when the current stdout has no buffer."""
    buffer: object = getattr(sys.stdout, "buffer", None)
    return cast("BinaryIO", buffer) if buffer is not None else None


class EnvSinks:
    """The runner-side sinks of one run: real env paths, never raising (CON-73).

    ``open_flags`` / ``nofollow`` default to this module's constants; ``fallback`` passes its
    own module-level values, so the tests that simulate a platform without ``O_NOFOLLOW`` by
    patching them keep driving this code.
    """

    def __init__(
        self,
        env: Mapping[str, str],
        *,
        stdout: BinaryIO | None = None,
        open_flags: int | None = None,
        nofollow: int | None = None,
    ) -> None:
        self._env = env
        self._stdout = stdout
        self._open_flags = SUMMARY_OPEN_FLAGS if open_flags is None else open_flags
        self._nofollow = NOFOLLOW if nofollow is None else nofollow
        # The artifact flags are the injected ones with the append semantics swapped for a
        # truncating create, so a platform simulation reaches this path too (CON-73 review 1/5).
        self._artifact_flags = (
            (self._open_flags & ~os.O_APPEND) | os.O_CREAT | os.O_TRUNC | _NONBLOCK
        )

    def outputs(self, outputs: Outputs) -> SinkStatus:
        """Append the four ``GITHUB_OUTPUT`` entries as one heredoc block each (AC-N3.13)."""
        path = self._env.get(OUTPUT_ENV)
        if not path:
            return "unavailable"
        values = (
            str(outputs.stale_count),
            str(outputs.new_stale_count),
            outputs.report_path,
            outputs.sarif_path,
        )
        try:
            block = "".join(
                output_heredoc(name, value)
                for name, value in zip(OUTPUT_NAMES, values, strict=True)
            )
        except ValueError:  # a value the delimiter search could not fit: report, never raise
            return "refused"
        if _write_file(
            path,
            block.encode("utf-8"),
            flags=self._open_flags,
            nofollow=self._nofollow,
            mode="ab",
            permission=0o666,
        ):
            return "written"
        return "refused"

    def summary_section(self, text: str) -> SinkStatus:
        """Append one Markdown section to ``GITHUB_STEP_SUMMARY`` (the fallback writer's sink)."""
        path = self._env.get(SUMMARY_ENV)
        if not path:
            return "unavailable"
        if _write_file(
            path,
            text.encode("utf-8"),
            flags=self._open_flags,
            nofollow=self._nofollow,
            mode="ab",
            permission=0o666,
        ):
            return "written"
        return "refused"

    def annotations(self, lines: Sequence[str]) -> SinkStatus:
        """Write the workflow commands, one per line, to the binary stdout (C11 escaped them).

        The stream is pinned to ``BinaryIO`` (``sys.stdout.buffer`` by default). A stream that
        is not binary, or has no ``flush``, is a programming error: it raises ``TypeError`` or
        ``AttributeError`` here rather than being turned into a status, so a wrong double fails
        its test instead of silently dropping the annotations.
        """
        if not lines:
            return "written"
        payload = "".join(line + "\n" for line in lines).encode("utf-8")
        stream = self._stdout if self._stdout is not None else _stdout_binary()
        try:
            if stream is not None:
                stream.write(payload)
                stream.flush()
            else:  # a text-only stdout (some test captures); write the same text
                sys.stdout.write(payload.decode("utf-8"))
                sys.stdout.flush()
        except (OSError, ValueError):
            return "refused"
        return "written"

    def artifact(self, *, name: str, data: bytes) -> Path | None:
        """Write ``data`` to ``$RUNNER_TEMP/conventiondrift/<name>``; None if it was not written.

        None means "no ``RUNNER_TEMP``" or "refused" (a bad name, a symlinked directory, an
        unwritable path, a FIFO in place of the file); the caller writes an empty path into
        ``Outputs`` either way. The write goes through the same hardened flags as the summary,
        so a FIFO cannot block the run and a platform without ``O_NOFOLLOW`` cannot be
        tricked into following a symlink over an existing file.
        """
        if not _ARTIFACT_NAME.fullmatch(name):
            return None
        temp = self._env.get(TEMP_ENV)
        if not temp:
            return None
        root = Path(temp) / ARTIFACT_DIR
        try:
            root.mkdir(mode=0o700, exist_ok=True)
            info = os.lstat(root)
        except (OSError, ValueError):
            return None
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
            return None
        path = root / name
        if not _write_file(
            str(path),
            data,
            flags=self._artifact_flags,
            nofollow=self._nofollow,
            mode="wb",
            permission=0o600,
        ):
            return None
        return path

    def artifact_stream(
        self, *, name: str, write: Callable[[Callable[[bytes], None]], None]
    ) -> Path | None:
        """Stream an artifact to ``$RUNNER_TEMP/conventiondrift/<name>`` through the same checks.

        ``write`` receives the sink callable: it must write every chunk before returning.
        None means the artifact was refused or there is no ``RUNNER_TEMP``, exactly as
        :meth:`artifact`.

        The bytes go to a temporary file in the same directory and are renamed into place
        only after the last chunk, so a serializer or write failure never leaves a truncated
        ``report.json`` and never returns a path to one (CON-87 review B2). A serializer
        exception propagates: it fails the run instead of looking like a refused sink.
        """
        if not _ARTIFACT_NAME.fullmatch(name):
            return None
        temp_root = self._env.get(TEMP_ENV)
        if not temp_root:
            return None
        root = Path(temp_root) / ARTIFACT_DIR
        try:
            root.mkdir(mode=0o700, exist_ok=True)
            info = os.lstat(root)
        except (OSError, ValueError):
            return None
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
            return None
        path = root / name
        if not _artifact_target_replaceable(path):
            return None
        try:
            fd, temp_name = tempfile.mkstemp(dir=root, prefix=f".{name}.", suffix=".tmp")
        except OSError:
            return None
        os.close(fd)
        temporary = Path(temp_name)

        def stream_to(target: BinaryIO) -> None:
            stream_json_chunks(target, write)

        try:
            if not _write_file_stream(
                str(temporary),
                stream_to,
                flags=self._artifact_flags,
                nofollow=self._nofollow,
                mode="wb",
                permission=0o600,
                raise_value_error=True,
            ):
                return None
            os.replace(temporary, path)
        finally:
            # Gone after a successful replace; removed on refusal or on a propagated
            # serializer error, so no temp file survives a failed run.
            temporary.unlink(missing_ok=True)
        return path


class ActionSinks(EnvSinks):
    """``EnvSinks`` plus the C12 publish call: the production default for ``Components.sinks``."""

    def __init__(
        self,
        env: Mapping[str, str],
        client: GitHubClient,
        *,
        stdout: BinaryIO | None = None,
        open_flags: int | None = None,
        nofollow: int | None = None,
    ) -> None:
        super().__init__(env, stdout=stdout, open_flags=open_flags, nofollow=nofollow)
        self._client = client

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
        """The PR comment write and the SARIF upload, unchanged from C12 (I-13 C12 ruling 7)."""
        return self._client.publish(
            repo=repo,
            pr_number=pr_number,
            run_head_sha=run_head_sha,
            comment=comment,
            sarif=sarif,
            sarif_commit_sha=sarif_commit_sha,
            sarif_ref=sarif_ref,
        )
