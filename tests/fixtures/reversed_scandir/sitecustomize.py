"""Test-only shim: make ``os.scandir`` yield names in reversed order.

Injected into the CLI subprocess through ``PYTHONPATH`` by
``tests/fixtures/clirun.py`` and never imported by the product. Modern
filesystems return directory entries in a name-hash order that copying files in
a different sequence does not change, so this shim supplies the adversarial
filesystem order AC-N4.1 describes: every directory is listed in reverse name
order, and the product's own sorting must make the bytes identical anyway.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

_real_scandir = os.scandir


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
    return _ReversedScandir(entries)


os.scandir = _scandir  # type: ignore[assignment]
