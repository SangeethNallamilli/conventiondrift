"""Test helpers for decoding I-9 v3 columnar site objects (CON-59)."""

from __future__ import annotations

from typing import Any


def decode_sites(sites: dict[str, Any]) -> list[list[Any]]:
    """Decode a v3 ``sites`` object into ordered v1-style rows.

    Rows are ``[col, file, follows, line, option, recent]``, matching the semantic site
    fields of v1/v2. The helper is intentionally strict so a malformed test report fails
    loudly instead of being silently skipped.
    """
    cols = sites["cols"]
    flags = sites["flags"]
    lines = sites["lines"]
    option_ids = sites["option_ids"]
    option_names = sites["option_names"]
    paths = sites["paths"]
    files: list[str] = []
    for path, count in paths:
        files.extend([path] * count)
    assert len(files) == len(cols) == len(flags) == len(lines) == len(option_ids)
    rows: list[list[Any]] = []
    for col, file, flag, line, option_id in zip(cols, files, flags, lines, option_ids, strict=True):
        assert flag in (0, 1, 2, 3), flag
        rows.append([col, file, bool(flag & 1), line, option_names[option_id], bool(flag & 2)])
    return rows


def site_count(sites: dict[str, Any]) -> int:
    """Number of sites in a v3 ``sites`` object."""
    return len(sites["cols"])
