"""T-030 slice 1: the Action launcher starts the entry from its own tree only.

Every case runs the shipped ``entry/cd_action.py`` as a subprocess against a throwaway
"action tree" whose stub package returns a sentinel, so the assertions are about what a
real ``python -I entry/cd_action.py`` does. The working directory, ``PYTHONPATH`` and a
stdlib-shadowing module are all offered to it; SEC-SR004 / THREAT-MODEL T-24 say none of
them may win.

``_env`` strips inherited ``PYTHON*`` on purpose and does not re-pin ``PYTHONPATH``: these
cases test the *shipped* Action tree, whose launcher must ignore the developer's checkout.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = REPO_ROOT / "entry" / "cd_action.py"

SENTINEL = 7
SHADOW = 9
MARKER = "shadow-was-imported"

NO_ACTION_PATH = "conventiondrift: error: GITHUB_ACTION_PATH is not set\n"
NO_SRC_DIR = "conventiondrift: error: the Action tree has no src directory\n"
WRONG_PACKAGE = "conventiondrift: error: the package did not load from the Action tree\n"


def _package(root: Path, *, sentinel: int, marker: Path | None = None) -> Path:
    """A stub ``conventiondrift`` package whose ``action.main`` returns *sentinel*."""
    package = root / "conventiondrift"
    package.mkdir(parents=True)
    init = (
        ""
        if marker is None
        else f"from pathlib import Path\nPath({str(marker)!r}).write_text('x')\n"
    )
    (package / "__init__.py").write_text(init, encoding="utf-8")
    (package / "action.py").write_text(
        f"def main() -> int:\n    return {sentinel}\n", encoding="utf-8"
    )
    return package


def _action_tree(
    root: Path,
    *,
    sentinel: int = SENTINEL,
    with_src: bool = True,
    with_package: bool = True,
) -> Path:
    """A throwaway Action checkout: ``entry/cd_action.py`` plus a ``src`` tree."""
    tree = root / "action-tree"
    (tree / "entry").mkdir(parents=True)
    (tree / "entry" / "cd_action.py").write_bytes(LAUNCHER.read_bytes())
    if with_src:
        (tree / "src").mkdir()
        if with_package:
            _package(tree / "src", sentinel=sentinel)
    return tree


def _env(**values: str) -> dict[str, str]:
    """A clean subprocess environment: no inherited PYTHON* or GITHUB_* at all."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GITHUB_"))}
    env.update(values)
    return env


def _run(
    tree: Path,
    *,
    cwd: Path,
    env: Mapping[str, str],
    isolated: bool = True,
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, *(["-I"] if isolated else []), str(tree / "entry" / "cd_action.py")]
    return subprocess.run(  # noqa: S603 - argv list, no shell
        command,
        cwd=cwd,
        env=dict(env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )


def _workdir(tmp_path: Path) -> Path:
    work = tmp_path / "work"
    work.mkdir()
    return work


# --- it delegates ------------------------------------------------------------------------


def test_the_launcher_runs_the_entry_from_the_action_tree(tmp_path: Path) -> None:
    tree = _action_tree(tmp_path)
    proc = _run(tree, cwd=_workdir(tmp_path), env=_env(GITHUB_ACTION_PATH=str(tree)))
    assert proc.returncode == SENTINEL, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stdout == ""
    assert proc.stderr == ""


# --- the working directory cannot shadow the package -------------------------------------


def test_a_package_in_the_working_directory_cannot_shadow_the_action_tree(
    tmp_path: Path,
) -> None:
    tree = _action_tree(tmp_path)
    work = _workdir(tmp_path)
    _package(work, sentinel=SHADOW)
    proc = _run(tree, cwd=work, env=_env(GITHUB_ACTION_PATH=str(tree)))
    assert proc.returncode == SENTINEL, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stderr == ""


# --- PYTHONPATH is ignored --------------------------------------------------------------


def test_pythonpath_cannot_shadow_the_package(tmp_path: Path) -> None:
    tree = _action_tree(tmp_path)
    work = _workdir(tmp_path)
    shadow = work / "shadow"
    shadow.mkdir()
    marker = tmp_path / MARKER
    _package(shadow, sentinel=SHADOW, marker=marker)
    proc = _run(
        tree,
        cwd=work,
        env=_env(GITHUB_ACTION_PATH=str(tree), PYTHONPATH=str(shadow)),
    )
    assert proc.returncode == SENTINEL, (proc.returncode, proc.stdout, proc.stderr)
    assert not marker.exists(), "PYTHONPATH won under -I"


def test_isolated_mode_is_what_keeps_pythonpath_out(tmp_path: Path) -> None:
    """Without ``-I`` a PYTHONPATH module is imported before the launcher can stop it.

    This is the documented reason the launcher is launched with ``-I``: nothing in the
    script can undo a stdlib import that already happened at startup.
    """
    tree = _action_tree(tmp_path)
    work = _workdir(tmp_path)
    marker = tmp_path / MARKER
    shadow = work / "shadow"
    shadow.mkdir()
    (shadow / "pathlib.py").write_text(
        f"open({str(marker)!r}, 'w').write('x')\nraise ImportError('shadowed pathlib')\n",
        encoding="utf-8",
    )
    proc = _run(
        tree,
        cwd=work,
        env=_env(GITHUB_ACTION_PATH=str(tree), PYTHONPATH=str(shadow)),
        isolated=False,
    )
    assert marker.exists(), "the non-isolated run must import the PYTHONPATH module"
    assert proc.returncode != SENTINEL


# --- a stdlib-shadowing module in the cwd cannot be injected ------------------------------


def test_a_stdlib_module_in_the_working_directory_is_not_imported(tmp_path: Path) -> None:
    tree = _action_tree(tmp_path)
    work = _workdir(tmp_path)
    marker = tmp_path / MARKER
    (work / "pathlib.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n", encoding="utf-8")
    proc = _run(tree, cwd=work, env=_env(GITHUB_ACTION_PATH=str(tree)))
    assert proc.returncode == SENTINEL, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stderr == ""
    assert not marker.exists(), "the working directory shadowed a launcher import"


# --- every failure is one line and a status ------------------------------------------------


def test_a_missing_action_path_is_a_usage_error(tmp_path: Path) -> None:
    tree = _action_tree(tmp_path)
    proc = _run(tree, cwd=_workdir(tmp_path), env=_env())
    assert proc.returncode == 2
    assert proc.stdout == ""
    assert proc.stderr == NO_ACTION_PATH


def test_an_action_path_that_is_not_a_directory_is_a_usage_error(tmp_path: Path) -> None:
    tree = _action_tree(tmp_path)
    not_a_dir = tmp_path / "a-file"
    not_a_dir.write_text("", encoding="utf-8")
    proc = _run(tree, cwd=_workdir(tmp_path), env=_env(GITHUB_ACTION_PATH=str(not_a_dir)))
    assert proc.returncode == 2
    assert proc.stderr == NO_ACTION_PATH


def test_an_action_tree_without_src_is_a_usage_error(tmp_path: Path) -> None:
    tree = _action_tree(tmp_path, with_src=False)
    proc = _run(tree, cwd=_workdir(tmp_path), env=_env(GITHUB_ACTION_PATH=str(tree)))
    assert proc.returncode == 2
    assert proc.stdout == ""
    assert proc.stderr == NO_SRC_DIR


def test_a_package_that_did_not_load_from_the_tree_refuses_to_run(tmp_path: Path) -> None:
    """The environment has the real package; the empty tree must not fall back to it."""
    tree = _action_tree(tmp_path, with_package=False)
    proc = _run(tree, cwd=_workdir(tmp_path), env=_env(GITHUB_ACTION_PATH=str(tree)))
    assert proc.returncode == 3, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stdout == ""
    assert proc.stderr == WRONG_PACKAGE


# --- a tree that only looks like the Action tree -------------------------------------------

FOREIGN = 9
SYMLINKED_SRC = "conventiondrift: error: the Action tree's src directory is a symlink\n"


def test_a_symlinked_src_directory_is_refused(tmp_path: Path) -> None:
    """``src`` as a link would make the containment check agree with the link itself."""
    tree = _action_tree(tmp_path, with_src=False)
    foreign = tmp_path / "foreign"
    marker = tmp_path / "foreign-ran"
    package = _package(foreign, sentinel=FOREIGN, marker=marker)
    (package / "action.py").write_text(
        f"def main() -> int:\n    open({str(marker)!r}, 'w').write('x')\n    return {FOREIGN}\n",
        encoding="utf-8",
    )
    (tree / "src").symlink_to(foreign, target_is_directory=True)
    proc = _run(tree, cwd=_workdir(tmp_path), env=_env(GITHUB_ACTION_PATH=str(tree)))
    assert proc.returncode == 3, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stdout == ""
    assert proc.stderr == SYMLINKED_SRC
    assert not marker.exists(), "the foreign tree ran"


def test_an_injected_action_module_is_refused(tmp_path: Path) -> None:
    """The package root can be genuine while ``conventiondrift.action`` was replaced."""
    tree = _action_tree(tmp_path, with_package=False)
    marker = tmp_path / "injected-ran"
    foreign = tmp_path / "foreign_action.py"
    foreign.write_text(
        f"def main() -> int:\n    open({str(marker)!r}, 'w').write('x')\n    return {FOREIGN}\n",
        encoding="utf-8",
    )
    package = tree / "src" / "conventiondrift"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        "import importlib.util\n"
        "import sys\n"
        f"_spec = importlib.util.spec_from_file_location('conventiondrift.action', {str(foreign)!r})\n"
        "_module = importlib.util.module_from_spec(_spec)\n"
        "_spec.loader.exec_module(_module)\n"
        "sys.modules['conventiondrift.action'] = _module\n",
        encoding="utf-8",
    )
    (package / "action.py").write_text("def main() -> int:\n    return 7\n", encoding="utf-8")
    proc = _run(tree, cwd=_workdir(tmp_path), env=_env(GITHUB_ACTION_PATH=str(tree)))
    assert proc.returncode == 3, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stdout == ""
    assert proc.stderr == WRONG_PACKAGE
    assert not marker.exists(), "the injected module ran"


def test_a_broken_tree_package_is_one_line_not_a_traceback(tmp_path: Path) -> None:
    tree = _action_tree(tmp_path, with_package=False)
    package = tree / "src" / "conventiondrift"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    proc = _run(tree, cwd=_workdir(tmp_path), env=_env(GITHUB_ACTION_PATH=str(tree)))
    assert proc.returncode == 3, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stdout == ""
    assert proc.stderr == WRONG_PACKAGE
    assert "Traceback" not in proc.stderr
