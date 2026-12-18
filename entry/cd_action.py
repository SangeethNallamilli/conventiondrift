"""The Action's launcher: start the entry from the Action's own tree only (T-030).

GitHub runs this file with an isolated interpreter (``python -I``), so the caller's
``PYTHONPATH``, the working directory and the user's site directory are not on
``sys.path``. That alone does not decide which ``conventiondrift`` is imported, so this
launcher does:

1. read ``GITHUB_ACTION_PATH`` (the Action's checkout) and require it to be a directory;
2. require ``<action_path>/src`` to be a real directory and resolve it (a symlinked action
   path must not smuggle in a different tree);
3. put exactly that one entry at the front of ``sys.path`` — no cwd, no script directory,
   no ``PYTHONPATH``, nothing else;
4. import the package and verify it really came from that tree, failing closed otherwise;
5. if the archive carries a complete, real, non-symlink ``native/<platform-tag>/``
   directory for this interpreter, append it to ``conventiondrift.__path__`` so the
   optional stable-ABI extensions load from there; a missing, incomplete, unsupported
   or symlinked native directory is ignored and the pure-Python fallback runs;
6. hand over to ``conventiondrift.action.main``.

Why this exists: a repository under analysis can contain ``conventiondrift/``, ``json.py``
or a ``PYTHONPATH`` setting, and a launcher that trusted the working directory could run
attacker code with the workflow's token (SEC-SR004, THREAT-MODEL T-24). Every failure
below is one fixed stderr line and a non-zero status: never a traceback, never a fallback
to whatever ``conventiondrift`` the environment happens to have.
"""

from __future__ import annotations

import os
import platform
import stat
import sys
from pathlib import Path
from typing import Final

EXIT_USAGE: Final = 2
"""A usage error, as everywhere else in the CLI (I-4)."""
EXIT_UNTRUSTED: Final = 3
"""The package could not be proven to come from the Action tree; refuse to run."""

NO_ACTION_PATH: Final = "conventiondrift: error: GITHUB_ACTION_PATH is not set"
NO_SRC_DIR: Final = "conventiondrift: error: the Action tree has no src directory"
SYMLINKED_SRC: Final = "conventiondrift: error: the Action tree's src directory is a symlink"
WRONG_PACKAGE: Final = "conventiondrift: error: the package did not load from the Action tree"

NATIVE_ROOT_NAME: Final = "native"
NATIVE_MODULES: Final = ("_native_walk", "_native_report", "_native_parse")
NATIVE_SUFFIX_UNIX: Final = ".abi3.so"
NATIVE_SUFFIX_WINDOWS: Final = ".pyd"
REPARSE_POINT: Final = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def _is_link_like(path: Path) -> bool:
    """True for symlinks, Windows junctions/reparse points, or unreadable paths."""
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    if callable(is_junction) and is_junction():
        return True
    try:
        info = os.lstat(path)
    except OSError:
        return True
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & REPARSE_POINT
    )


def _platform_tag() -> str | None:
    """The Action archive's native directory tag for this 64-bit interpreter, or None."""
    if sys.maxsize <= 2**32:
        return None
    machine = platform.machine().lower()
    system = str(sys.platform)
    if system.startswith("linux"):
        if machine in {"x86_64", "amd64"}:
            return "linux-x86_64"
        if machine in {"aarch64", "arm64"}:
            return "linux-aarch64"
        return None
    if system == "darwin":
        if machine == "arm64":
            return "macos-arm64"
        if machine in {"x86_64", "amd64"}:
            return "macos-x86_64"
        return None
    if system == "win32":
        if machine in {"amd64", "x86_64"}:
            return "windows-x86_64"
        if machine in {"arm64", "aarch64"}:
            return "windows-arm64"
        return None
    return None


def _expected_native_names(tag: str) -> frozenset[str]:
    suffix = NATIVE_SUFFIX_WINDOWS if tag.startswith("windows-") else NATIVE_SUFFIX_UNIX
    return frozenset(f"{module}{suffix}" for module in NATIVE_MODULES)


def _native_extension_dir(tree: Path) -> Path | None:
    """Return the validated real ``native/<tag>`` directory, or None to use pure Python.

    The directory must be a real directory under the resolved Action root, contain
    exactly the three stable-ABI extension files for this platform, and contain no
    symlinks or unexpected entries. Any failure is a safe fallback to the package's
    built-in pure-Python implementation rather than executing an unverified path.
    """
    tag = _platform_tag()
    if tag is None:
        return None
    raw_root = tree / NATIVE_ROOT_NAME
    try:
        if _is_link_like(raw_root) or not raw_root.is_dir():
            return None
        root = raw_root.resolve(strict=True)
        if root != raw_root or not root.is_relative_to(tree):
            return None
        raw_native = root / tag
        if _is_link_like(raw_native) or not raw_native.is_dir():
            return None
        native = raw_native.resolve(strict=True)
        if native != raw_native or not native.is_relative_to(tree):
            return None
        entries = list(native.iterdir())
        if {entry.name for entry in entries} != _expected_native_names(tag):
            return None
        for entry in entries:
            if _is_link_like(entry) or not entry.is_file():
                return None
            resolved = entry.resolve(strict=True)
            if resolved != entry or not resolved.is_relative_to(native):
                return None
        return native
    except (OSError, RuntimeError):
        return None


def _enable_native_extensions(tree: Path, package: object) -> None:
    """Append the validated Action native directory to the package search path."""
    native = _native_extension_dir(tree)
    if native is None:
        return
    package_path = getattr(package, "__path__", None)
    if isinstance(package_path, list):
        package_path.append(str(native))


def _loaded_from(src: Path, module_file: object) -> bool:
    """True when *module_file* is a path under *src* (the resolved module, not a name)."""
    if not isinstance(module_file, str):
        return False
    return Path(module_file).resolve().is_relative_to(src)


def _fail(message: str, status: int) -> int:
    sys.stderr.write(message + "\n")
    return status


def main() -> int:
    """Run the Action entry from ``GITHUB_ACTION_PATH``; return the process status."""
    action_path = os.environ.get("GITHUB_ACTION_PATH", "")
    if not action_path:
        return _fail(NO_ACTION_PATH, EXIT_USAGE)
    # ``resolve`` first: a symlinked action path must not point the import elsewhere.
    tree = Path(action_path).resolve()
    if not tree.is_dir():
        return _fail(NO_ACTION_PATH, EXIT_USAGE)
    raw_src = tree / "src"
    if not raw_src.is_dir():
        return _fail(NO_SRC_DIR, EXIT_USAGE)
    # A symlinked ``src`` names another tree, so the containment check below would agree
    # with the very link that smuggles it in: refuse the link itself (exit 3, untrusted).
    if raw_src.is_symlink():
        return _fail(SYMLINKED_SRC, EXIT_UNTRUSTED)
    src = raw_src.resolve()
    if src != raw_src:
        return _fail(SYMLINKED_SRC, EXIT_UNTRUSTED)
    # The one path entry this launcher adds, and the only one: the Action's own source.
    sys.path.insert(0, str(src))
    try:
        import conventiondrift
    except Exception:  # noqa: BLE001 - any failure to load is "not from the tree"
        return _fail(WRONG_PACKAGE, EXIT_UNTRUSTED)
    if not _loaded_from(src, getattr(conventiondrift, "__file__", None)):
        # Something else answered the import first; running it would run unknown code.
        return _fail(WRONG_PACKAGE, EXIT_UNTRUSTED)
    _enable_native_extensions(tree, conventiondrift)
    try:
        from conventiondrift.action import main as action_main
    except Exception:  # noqa: BLE001 - a broken or injected module must not traceback
        return _fail(WRONG_PACKAGE, EXIT_UNTRUSTED)
    # The invoked module too, not just the package root: ``__init__`` could have replaced
    # ``sys.modules["conventiondrift.action"]`` with a module from somewhere else.
    action_module = sys.modules.get(action_main.__module__)
    if not _loaded_from(src, getattr(action_module, "__file__", None)):
        return _fail(WRONG_PACKAGE, EXIT_UNTRUSTED)
    return action_main()


if __name__ == "__main__":
    raise SystemExit(main())
