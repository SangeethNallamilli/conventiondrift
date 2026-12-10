"""Copy a fixture tree with a caller-chosen file creation order (AC-N4.1).

The product must not depend on the order the filesystem returns directory entries.
Two copies made here hold the same bytes and the same git objects, but their files
are created in a different order, so a readdir-order dependency shows up as a
different report instead of being hidden by a normally sorted tree.
"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from pathlib import Path


def copy_tree_in_order(src: Path, dst: Path, order: Sequence[str]) -> None:
    """Copy ``src`` to ``dst``, creating files named in ``order`` first.

    ``order`` holds repo-relative POSIX paths. Every other file follows in sorted
    path order, so the copy is deterministic and complete. File modes and mtimes
    are preserved; no file content is rewritten.
    """
    source_root = Path(src)
    target_root = Path(dst)
    rank = {rel.replace("\\", "/"): index for index, rel in enumerate(order)}
    fallback = len(rank)

    sources = [path for path in source_root.rglob("*") if path.is_file() or path.is_symlink()]

    def sort_key(path: Path) -> tuple[int, str]:
        rel = path.relative_to(source_root).as_posix()
        return rank.get(rel, fallback), rel

    for source in sorted(sources, key=sort_key):
        target = target_root / source.relative_to(source_root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target, follow_symlinks=False)
