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
      - added, modified or type-changed: <head>'s entry at that path must have the same
        mode and the same object id, where the mode carries the type as well (100644 and
        100755 are both regular files, 120000 is a symlink, 160000 is a gitlink).
        Identical bytes with a different mode or type are NOT contained: the sync step
        then retires the branch with an exit 0 and nothing ever copies the change over,
        and because the promotion compares tree SHAs (which include modes) the two trees
        never converge.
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

# Entry kinds a path can hold. Trees are not compared as entries: recursion is done by
# ls-tree -r, so only blobs (regular files and symlinks) and gitlinks appear here.
BLOB_KIND = b"blob"
COMMIT_KIND = b"commit"
NON_TREE_KINDS = frozenset({BLOB_KIND, COMMIT_KIND})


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


@dataclass(frozen=True)
class Entry:
    """One path's tree entry: its kind, its mode and its object id.

    The mode is kept separate from the id on purpose. Two regular files can hold byte-identical
    content with different modes (100644 vs 100755), and a symlink (120000) can point at text
    that is also a small regular file's content; comparing ids alone calls those contained and
    the mode or type change is then never synced. A gitlink (160000) is a ``commit`` entry, so
    an identical gitlink compares equal instead of looking like a missing file.
    """

    kind: bytes
    mode: bytes
    sha: bytes


def _head_entries(repo: Path, rev: str) -> dict[bytes, Entry]:
    """path -> entry for every non-tree entry in ``rev``'s tree, from one ``ls-tree`` call."""
    entries: dict[bytes, Entry] = {}
    for record in _zsplit(_git(repo, "ls-tree", "-r", "-z", "--full-tree", rev)):
        meta, _, path = record.partition(b"\t")
        fields = meta.split(b" ")
        if len(fields) != 3:
            raise GitError(f"unexpected ls-tree record: {record!r}")
        mode, kind, sha = fields
        if kind in NON_TREE_KINDS:
            entries[path] = Entry(kind=kind, mode=mode, sha=sha)
    return entries


@dataclass(frozen=True)
class Difference:
    """One path that differs between the merge base and ``base``."""

    status: str
    path: bytes
    base_entry: Entry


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
        _old_mode, new_mode, _old_sha, new_sha, status = fields
        # The entry kind is carried by the mode: 160000 is a gitlink, everything else that
        # survives ls-tree -r is a blob (regular file or symlink).
        kind = COMMIT_KIND if new_mode == b"160000" else BLOB_KIND
        differences.append(
            Difference(
                status=status.decode("ascii"),
                path=path,
                base_entry=Entry(kind=kind, mode=new_mode, sha=new_sha),
            )
        )
    return differences


def missing_from_head(repo: Path, base: str, head: str) -> list[str]:
    """Paths whose ``base`` content ``head`` does not already have.

    An empty list means ``head`` contains everything ``base`` does, so the sync has nothing
    to do. Raises :class:`GitError` when git cannot answer.
    """
    base_point = _git(repo, "merge-base", base, head).decode("ascii").strip()
    if not base_point:
        raise GitError(f"no merge base between {base} and {head}")
    head_entries = _head_entries(repo, head)
    missing: list[str] = []
    for difference in _base_differences(repo, base_point, base):
        if difference.status == "D":
            # Deleted in base: head must have deleted it too.
            if difference.path in head_entries:
                missing.append(difference.path.decode("utf-8", "backslashreplace"))
            continue
        # Kind, mode and id must all match. The kind can only differ from the mode when the
        # sides disagree about a gitlink, since the mode encodes the type; comparing the
        # whole entry keeps that explicit rather than relying on the mode alone.
        if head_entries.get(difference.path) != difference.base_entry:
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
