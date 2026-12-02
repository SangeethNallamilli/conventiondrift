"""CON-72 close-path follow-ups: the reporting seam, one thread per group, shutdown guards."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from conventiondrift import gitread
from conventiondrift.errors import GitUnavailable


def test_a_close_failure_is_one_sanitised_line(capfd: pytest.CaptureFixture[str]) -> None:
    gitread._report_close_error(OSError("bad\ndetail with \x00 bytes and some/path"))
    gitread._drain_close_reports()
    err = capfd.readouterr().err
    assert err.count("\n") == 1
    assert "gitread: close failed: OSError" in err
    assert "detail" not in err and "some/path" not in err  # never the message, bytes or path


def test_a_raising_reporter_cannot_break_the_close_path(monkeypatch: pytest.MonkeyPatch) -> None:
    class Broken:
        def write(self, _text: str) -> int:
            raise RuntimeError("stderr is gone")

        def flush(self) -> None:
            raise RuntimeError("stderr is gone")

    monkeypatch.setattr(sys, "stderr", Broken())
    # The reporter owns its own safety: even a dead stderr must not reach the close path.
    gitread._report_close_error(OSError("late"))  # must not raise
    gitread._drain_close_reports()


def test_close_raw_reports_and_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[BaseException] = []
    monkeypatch.setattr(gitread, "_report_close_error", seen.append)

    class Raw:
        def close(self) -> None:
            raise OSError("late")

    gitread._close_raw(Raw())  # must not raise
    assert len(seen) == 1 and isinstance(seen[0], OSError)


def test_a_close_group_uses_one_thread_for_all_streams(monkeypatch: pytest.MonkeyPatch) -> None:
    """CR1 S3: one bounded thread closes the whole group, not one thread per close."""
    started: list[threading.Thread] = []

    class CountingThread(threading.Thread):
        def run(self) -> None:
            started.append(self)
            super().run()

    readers: list[threading.Thread] = []
    for _ in range(2):
        thread = threading.Thread(target=lambda: None)
        thread.start()
        thread.join()
        readers.append(thread)  # already finished, so _close_pipe's join returns at once
    first, second = io.BytesIO(), io.BytesIO()
    monkeypatch.setattr(threading, "Thread", CountingThread)
    assert gitread._close_pipes([(first, readers[0]), (second, readers[1])]) is True
    assert len(started) == 1, "one thread object closes both streams"
    assert first.closed and second.closed


@pytest.mark.parametrize("entry", ["run_bounded", "start_batch"])
def test_both_entry_points_refuse_to_start_while_finalizing(
    monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    monkeypatch.setattr(sys, "is_finalizing", lambda: True)
    with pytest.raises(GitUnavailable, match="interpreter shutdown"):
        if entry == "run_bounded":
            gitread._run_bounded(
                ["git", "version"], cwd=Path("/"), env={}, label="v", max_stdout=10, timeout=1.0
            )
        else:
            gitread._start_batch(["git", "version"], cwd=Path("/"), env={}, label="v")


def test_the_test_helper_git_setup_has_a_timeout() -> None:
    """TE N5: a hung git in a helper must fail the test, not wedge the suite."""
    source = (Path(__file__).parent / "test_gitread_blob_failures.py").read_text(encoding="utf-8")
    assert "timeout=" in source


@pytest.mark.skipif(
    os.name != "nt", reason="real Windows close path; runs on the windows-latest CI legs"
)
def test_the_real_nt_close_path_returns_and_closes(tmp_path: Path) -> None:
    """On Windows only: a real pipe pair is closed through the bounded close path.

    Everything else in this file drives the nt branches with doubles; this test executes the
    real thing - ``CancelSynchronousIo`` plus the raw close inside one bounded group - and
    proves it returns and yields the process output instead of hanging.
    """
    out = gitread._run_bounded(
        ["git", "version"],
        cwd=tmp_path,
        env=dict(os.environ),
        label="version",
        max_stdout=4096,
        timeout=15.0,
    )
    assert out.stdout.startswith(b"git version")


@pytest.mark.timing  # D-TL-59b: asserts a wall-clock bound
def test_a_stalled_stderr_cannot_extend_the_close_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Macroscope finding on #110: delivery is off the caller's thread, so a blocked stderr
    (consumer gone) cannot extend a close. Only the enqueue is on the close's path."""
    release = threading.Event()

    class Stalled:
        def write(self, _text: str) -> int:
            release.wait(5.0)
            return 0

        def flush(self) -> None:
            return None

    monkeypatch.setattr(sys, "stderr", Stalled())
    begin = time.monotonic()
    gitread._report_close_error(OSError("late"))
    elapsed = time.monotonic() - begin
    release.set()
    assert elapsed < 0.2, elapsed


_BLOCKED_STDERR_CHILD = r"""
import os, sys, threading, time
from conventiondrift import gitread

read_fd, write_fd = os.pipe()


def fill() -> None:
    # Portable fill, no non-blocking mode: this daemon blocks on write once the pipe is full.
    while True:
        os.write(write_fd, b"x" * 4096)


os.dup2(write_fd, 2)  # stderr is now a pipe this process never reads
threading.Thread(target=fill, daemon=True).start()
time.sleep(0.2)  # the pipe is full before the report; the filler now blocks forever
gitread._report_close_error(OSError("late"))
gitread._drain_close_reports(1.0)
sys.exit(0)
"""


def test_a_blocked_stderr_pipe_cannot_hang_interpreter_exit() -> None:
    """Macroscope High on #110: buffered stderr I/O on the reporter daemon holds the buffered
    lock, so a full pipe makes interpreter shutdown hang. Delivery must use the descriptor."""
    source_root = Path(__file__).resolve().parents[2] / "src"
    proc = subprocess.run(  # noqa: S603 - fixed argv, our own interpreter and literal script
        [sys.executable, "-c", _BLOCKED_STDERR_CHILD],
        env={**os.environ, "PYTHONPATH": str(source_root)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=25,
        check=False,
    )
    assert proc.returncode == 0
    assert b"Fatal Python error" not in proc.stderr
    assert b"could not acquire lock" not in proc.stderr
