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
WRONG_PACKAGE: Final = "conventiondrift: error: the package did not load from the Action tree"


def _fail(message: str, status: int) -> int:
    sys.stderr.write(message + "\n")
    return status


def main() -> int:
    """Run the Action entry from ``GITHUB_ACTION_PATH``; return the process status."""
    action_path = os.environ.get("GITHUB_ACTION_PATH", "")
    if not action_path or not Path(action_path).is_dir():
        return _fail(NO_ACTION_PATH, EXIT_USAGE)
    # ``resolve`` before use: a symlinked action path must not point the import elsewhere.
    src = (Path(action_path) / "src").resolve()
    if not src.is_dir():
        return _fail(NO_SRC_DIR, EXIT_USAGE)
    # The one path entry this launcher adds, and the only one: the Action's own source.
    sys.path.insert(0, str(src))
    try:
        import conventiondrift
    except ImportError:
        return _fail(WRONG_PACKAGE, EXIT_UNTRUSTED)
    module_file = getattr(conventiondrift, "__file__", None)
    if module_file is None or not Path(module_file).resolve().is_relative_to(src):
        # Something else answered the import first; running it would run unknown code.
        return _fail(WRONG_PACKAGE, EXIT_UNTRUSTED)
    from conventiondrift.action import main as action_main

    return action_main()


if __name__ == "__main__":
    raise SystemExit(main())
