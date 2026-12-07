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
5. hand over to ``conventiondrift.action.main``.

Why this exists: a repository under analysis can contain ``conventiondrift/``, ``json.py``
or a ``PYTHONPATH`` setting, and a launcher that trusted the working directory could run
attacker code with the workflow's token (SEC-SR004, THREAT-MODEL T-24). Every failure
below is one fixed stderr line and a non-zero status: never a traceback, never a fallback
to whatever ``conventiondrift`` the environment happens to have.
"""

from __future__ import annotations

import os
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
