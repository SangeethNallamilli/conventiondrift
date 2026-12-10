"""Test-only shim: make ``os.scandir`` yield names in reversed order.

Injected into the CLI subprocess through ``PYTHONPATH`` by
``tests/fixtures/clirun.py`` and never imported by the product. Modern
filesystems return directory entries in a name-hash order that copying files in
a different sequence does not change, so this shim supplies the adversarial
filesystem order AC-N4.1 describes: every directory is listed in reverse name
order, and the product's own sorting must make the bytes identical anyway.

When ``CONVENTIONDRIFT_SCANDIR_LOG`` names a file, every call is appended as one
JSON line (``path`` and the names returned) so a test can prove that the repo was
really listed under the shim. That is test-only evidence, not a product seam.
``path`` is resolved from the descriptor when the caller passes an fd, which is
how ``safefs.walk_worktree`` lists folders on POSIX.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterator

_real_scandir = os.scandir


def _describe(path: object) -> str:
    """A readable path for a path argument or an open folder descriptor."""
    if isinstance(path, int):
        for probe in (f"/proc/self/fd/{path}", f"/dev/fd/{path}"):
            try:
                return os.readlink(probe)
            except OSError:
                pass
        if sys.platform == "darwin":
            try:
                import fcntl

                raw = fcntl.fcntl(path, fcntl.F_GETPATH, b"\0" * 1024)
            except (ImportError, OSError, ValueError):
                return f"fd:{path}"
            return os.fsdecode(raw.split(b"\0", 1)[0])
        return f"fd:{path}"
    try:
        return os.fspath(path)  # type: ignore[arg-type]
    except TypeError:
        return repr(path)


def _record(path: object, names: list[str]) -> None:
    target = os.environ.get("CONVENTIONDRIFT_SCANDIR_LOG")
    if not target:
        return
    try:
        with open(target, "a", encoding="utf-8") as log:
            log.write(json.dumps({"path": _describe(path), "names": names}) + "\n")
    except OSError:
        # A broken log must not change the run under test; the test asserts the log.
        pass


class _ReversedScandir(Iterator["os.DirEntry[str]"]):
    """The entries materialised in the order the shim chooses."""

    def __init__(self, entries: list[os.DirEntry[str]]) -> None:
        self._entries = iter(entries)

    def __iter__(self) -> _ReversedScandir:
        return self

    def __next__(self) -> os.DirEntry[str]:
        return next(self._entries)

    def __enter__(self) -> _ReversedScandir:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def close(self) -> None:
        return None


def _scandir(path: object = ".") -> _ReversedScandir:
    with _real_scandir(path) as listing:  # type: ignore[arg-type]
        entries = sorted(listing, key=lambda entry: entry.name, reverse=True)
    _record(path, [entry.name for entry in entries])
    return _ReversedScandir(entries)


os.scandir = _scandir  # type: ignore[assignment]
