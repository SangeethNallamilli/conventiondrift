#!/usr/bin/env python3
"""Decide whether the nightly sync has anything to do, by content containment.

The nightly job syncs ``main`` into ``release/develop``. It must open that PR only when
``main`` carries a path change that ``release/develop`` does **not** already have.

Commit counting cannot answer that question. Once ``release/develop`` lands PRs as squashes
and the promotion onto ``main`` is a merge commit, the two branches share no usable ancestry
for ``compare``: ``behind_by`` never returns to zero, so every night looked like work and the
job opened a sync PR whose content ``release/develop`` already had. PR #123 (2026-12-06) was
that false positive; the squash-only ruleset could not have used it to import ancestry either.

The rule implemented here, in plumbing only (no file is ever materialised):

    base_point = git merge-base <base> <head>          # base = main, head = release/develop
    for every path that differs between base_point and <base>:
      - added, modified or type-changed: <head>'s blob at that path must be identical
      - deleted: <head> must not have that path either

Anything else means ``<base>`` holds content ``<head>`` lacks, so the sync has real work.

Exit codes: 0 = nothing to sync, 1 = sync needed, 2 = could not decide (the caller fails
closed). One line is printed either way, so a no-op night is diagnosable in the job log.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ZERO_SHA = b"0" * 40


class GitError(RuntimeError):
    """A git plumbing call failed, so containment cannot be decided."""


def _git(repo: Path, *args: str) -> bytes:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=False,
        capture_output=True,
    )
    if proc.returncode != 0:
        message = proc.stderr.decode("utf-8", "replace").strip() or "git exited non-zero"
        raise GitError(f"git {' '.join(args)}: {message}")
    return proc.stdout


def _zsplit(payload: bytes) -> list[bytes]:
    """Split NUL-terminated git output, dropping the trailing empty field."""
    fields = payload.split(b"\0")
    if fields and fields[-1] == b"":
        fields.pop()
    return fields


def _head_blobs(repo: Path, rev: str) -> dict[bytes, bytes]:
    """path -> blob sha for every file in ``rev``'s tree, from one ``ls-tree`` call."""
    blobs: dict[bytes, bytes] = {}
    for record in _zsplit(_git(repo, "ls-tree", "-r", "-z", "--full-tree", rev)):
        meta, _, path = record.partition(b"\t")
        fields = meta.split(b" ")
        if len(fields) != 3:
            raise GitError(f"unexpected ls-tree record: {record!r}")
        _mode, kind, sha = fields
        if kind == b"blob":
            blobs[path] = sha
    return blobs


@dataclass(frozen=True)
class Difference:
    """One path that differs between the merge base and ``base``."""

    status: str
    path: bytes
    base_blob: bytes


def _base_differences(repo: Path, base_point: str, base: str) -> list[Difference]:
    """Paths ``base`` changed relative to ``base_point``, with ``base``'s blob for each."""
    raw = _git(
        repo,
        "diff-tree",
        "-r",
        "-z",
        "--no-commit-id",
        "--no-renames",
        "--raw",
        base_point,
        base,
    )
    records = _zsplit(raw)
    differences: list[Difference] = []
    index = 0
    while index < len(records):
        meta = records[index]
        if not meta.startswith(b":"):
            raise GitError(f"unexpected diff-tree record: {meta!r}")
        if index + 1 >= len(records):
            raise GitError("diff-tree record without a path")
        path = records[index + 1]
        index += 2
        fields = meta[1:].split(b" ")
        if len(fields) != 5:
            raise GitError(f"unexpected diff-tree meta: {meta!r}")
        _old_mode, _new_mode, _old_sha, new_sha, status = fields
        differences.append(Difference(status=status.decode("ascii"), path=path, base_blob=new_sha))
    return differences


def missing_from_head(repo: Path, base: str, head: str) -> list[str]:
    """Paths whose ``base`` content ``head`` does not already have.

    An empty list means ``head`` contains everything ``base`` does, so the sync has nothing
    to do. Raises :class:`GitError` when git cannot answer.
    """
    base_point = _git(repo, "merge-base", base, head).decode("ascii").strip()
    if not base_point:
        raise GitError(f"no merge base between {base} and {head}")
    head_blobs = _head_blobs(repo, head)
    missing: list[str] = []
    for difference in _base_differences(repo, base_point, base):
        if difference.status == "D":
            # Deleted in base: head must have deleted it too.
            if difference.path in head_blobs:
                missing.append(difference.path.decode("utf-8", "backslashreplace"))
            continue
        if head_blobs.get(difference.path) != difference.base_blob:
            missing.append(difference.path.decode("utf-8", "backslashreplace"))
    return missing


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: check_sync_needed.py <base> <head>", file=sys.stderr)
        return 2
    base, head = argv[1], argv[2]
    try:
        missing = missing_from_head(Path.cwd(), base, head)
    except GitError as error:
        # Fail closed: an undecidable night must not silently skip a real sync.
        print(f"error: cannot decide sync need: {error}", file=sys.stderr)
        return 2
    if not missing:
        print(f"nothing to sync: {head} already has every path change {base} has")
        return 0
    print(f"sync needed: {len(missing)} path(s) in {base} differ from {head}, e.g. {missing[0]}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
