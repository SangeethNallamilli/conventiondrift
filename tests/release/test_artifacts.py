"""AC-N3.15: the fault-injection mechanism is absent from released artefacts (CON-42 D).

The AC asks for a check on the released files: the wheel, the sdist for the tag, and the
tagged Action contents must not contain the mechanism that AC-F7.4 and AC-N4.2 use to inject
an internal fault, named by its identifiers. The wheel and the sdist are built here the way
the release workflow builds them: from a copy of the whole tree (packaging config included)
in a temp directory, offline, with ``pip wheel --no-deps --no-build-isolation --no-index``
and ``python -m build --sdist --no-isolation``, so nothing is left in the checkout and no
index is contacted. The copy is the real tree, not a stripped ``src/``, so a `MANIFEST.in` or
package-data rule takes effect; the test also checks that the sdist carries every packaged
module, so a subset build cannot pass.

The identifier list is the mechanism's, not the whole testkit: the testkit also exports generic
harness names (``Command``, ``REPO``, ``req``-shaped helpers) that ordinary product code may
legitimately use, and scanning for those would make the check meaningless. The list is checked
against the testkit's own ``__all__`` so a rename cannot silently make the scan look for a
stale name.
"""

from __future__ import annotations

import ast
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tokenize
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
TESTKIT_INIT = Path("tests") / "conventiondrift_testkit" / "__init__.py"
TIMEOUT_S = 300

ACTION_TREE = ("action.yml", "entry", "src")
"""The Action contents that would be tagged: the metadata, the launcher tree and the package."""

PACKAGE_NAME = "conventiondrift_testkit"
"""The testkit package itself; it is a module path, so it is never in ``__all__``."""

SEAM_SYMBOLS = frozenset(
    {
        "InjectedFault",
        "FaultyComponent",
        "REPLACEABLE_PARTS",
        "replace_checker",
        "make_components",
        "components_class",
    }
)
"""The fault seam's own symbols: the exception, the wrapper and its builders."""

MECHANISM_NAMES = SEAM_SYMBOLS | {PACKAGE_NAME}
"""Every identifier a released artefact must not contain."""


def seam_exports(root: Path = REPO_ROOT) -> frozenset[str]:
    """The testkit's ``__all__``, read statically so no test module is imported."""
    tree = ast.parse((root / TESTKIT_INIT).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets
        ):
            exports = ast.literal_eval(node.value)
            assert isinstance(exports, list | tuple)
            return frozenset(str(name) for name in exports)
    raise AssertionError(f"{TESTKIT_INIT} declares no __all__, so the mechanism names are unknown")


def mechanism_names(root: Path = REPO_ROOT) -> frozenset[str]:
    """The names to scan for, guarded against a testkit rename."""
    missing = sorted(SEAM_SYMBOLS - seam_exports(root))
    assert missing == [], (
        f"the testkit no longer exports these fault-seam names; update MECHANISM_NAMES: {missing}"
    )
    return MECHANISM_NAMES


def without_comments(path: str, data: bytes) -> str:
    """The file's text with its comments removed.

    A comment cannot hook anything, and the sdist carries one legitimate mention:
    ``pyproject.toml`` says the testkit lives under ``tests/`` and is never shipped. Every
    other occurrence, including a docstring or a string literal, still counts; ``.py`` files
    are stripped with ``tokenize`` so a trailing comment is not a false positive either.
    """
    text = data.decode("utf-8", "replace")
    if path.endswith(".py"):
        try:
            tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
        except (SyntaxError, tokenize.TokenError):
            return text
        lines = text.splitlines()
        for token in tokens:
            if token.type == tokenize.COMMENT:
                row, column = token.start
                lines[row - 1] = lines[row - 1][:column]
        return "\n".join(lines)
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def hits(files: dict[str, bytes], names: frozenset[str]) -> list[str]:
    """Every artefact path that mentions a mechanism name, in its path or in its code."""
    found: list[str] = []
    for path, data in sorted(files.items()):
        code = without_comments(path, data)
        for name in sorted(names):
            if name in path or name in code:
                found.append(f"{path}: {name}")
    return found


def _build_env() -> dict[str, str]:
    """The build environment: no inherited ``PYTHON*``/``PIP_*``, so a checkout cannot leak in."""
    env = {
        key: value for key, value in os.environ.items() if not key.startswith(("PIP_", "PYTHON"))
    }
    env.update({"PIP_NO_INDEX": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1"})
    return env


def build_artifacts(root: Path, tmp_path: Path) -> tuple[Path, Path]:
    """Build one wheel and one sdist offline from ``root``; return ``(wheel, sdist)``.

    The copy keeps the real packaging configuration, so ``MANIFEST.in`` and the package-data
    rules are honoured; only VCS and build caches are left out.
    """
    project = tmp_path / "project"
    shutil.copytree(
        root,
        project,
        ignore=shutil.ignore_patterns(
            ".git",
            "build",
            "dist",
            "*.egg-info",
            "__pycache__",
            "*.pyc",
            "*.so",
            "*.pyd",
            ".pytest_cache",
            ".mypy_cache",
            ".ruff_cache",
            ".venv",
        ),
    )
    dist = tmp_path / "dist"
    env = _build_env()
    commands = {
        "wheel": [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--no-build-isolation",
            "--no-index",
            "--wheel-dir",
            str(dist),
            str(project),
        ],
        "sdist": [
            sys.executable,
            "-m",
            "build",
            "--sdist",
            "--no-isolation",
            "--outdir",
            str(dist),
            str(project),
        ],
    }
    for kind, argv in commands.items():
        proc = subprocess.run(  # noqa: S603 - fixed argv list, no shell
            argv,
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
        assert proc.returncode == 0, (
            f"offline {kind} build failed (needs requirements/build.txt in this environment):\n"
            f"{proc.stdout}\n{proc.stderr}"
        )
    wheels = sorted(dist.glob("conventiondrift-*.whl"))
    sdists = sorted(dist.glob("conventiondrift-*.tar.gz"))
    assert len(wheels) == 1, f"expected one conventiondrift wheel, found {wheels}"
    assert len(sdists) == 1, f"expected one conventiondrift sdist, found {sdists}"
    return wheels[0], sdists[0]


def wheel_files(wheel: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(wheel) as archive:
        return {
            info.filename: archive.read(info) for info in archive.infolist() if not info.is_dir()
        }


def sdist_files(sdist: Path) -> dict[str, bytes]:
    with tarfile.open(sdist) as archive:
        files: dict[str, bytes] = {}
        for member in archive.getmembers():
            if not member.isfile():
                continue
            handle = archive.extractfile(member)
            assert handle is not None
            files[member.name] = handle.read()
        return files


def action_tree(root: Path = REPO_ROOT) -> dict[str, bytes]:
    """Every file the release tag would publish as the Action."""
    files: dict[str, bytes] = {}
    for entry in ACTION_TREE:
        path = root / entry
        if path.is_file():
            files[entry] = path.read_bytes()
            continue
        for file in sorted(path.rglob("*")):
            if not file.is_file():
                continue
            parts = file.parts
            if (
                "__pycache__" in parts
                or any(part.endswith(".egg-info") for part in parts)
                or file.suffix in {".pyc", ".pyo", ".so", ".pyd"}
            ):
                continue
            files[file.relative_to(root).as_posix()] = file.read_bytes()
    return files


def test_ac_n3_15_no_fault_identifiers_in_wheel_and_action(tmp_path: Path) -> None:
    """AC-N3.15: no released artefact contains the fault-injection mechanism."""
    names = mechanism_names()

    # The scanner is not vacuous: a planted mention is reported, in content and in a path.
    planted = {
        "conventiondrift/hook.py": b"from conventiondrift_testkit import FaultyComponent\n",
        "conventiondrift/notes.py": b"x = 1  # FaultyComponent\n",
        "tests/conventiondrift_testkit/fake_gh.py": b"",
        "pyproject.toml": b"# tests import conventiondrift_testkit, never shipped\n",
    }
    assert hits(planted, names) == [
        "conventiondrift/hook.py: FaultyComponent",
        "conventiondrift/hook.py: conventiondrift_testkit",
        "tests/conventiondrift_testkit/fake_gh.py: conventiondrift_testkit",
    ]

    wheel, sdist = build_artifacts(REPO_ROOT, tmp_path)
    shipped_wheel = wheel_files(wheel)
    shipped_sdist = sdist_files(sdist)
    shipped_action = action_tree()

    # Non-vacuity: each artefact really carries the product, so an empty build cannot pass.
    assert len(shipped_wheel) > 20, f"{wheel.name} has only {len(shipped_wheel)} files"
    assert "conventiondrift/__init__.py" in shipped_wheel
    assert len(shipped_sdist) > 20, f"{sdist.name} has only {len(shipped_sdist)} members"
    assert any(name.endswith("/src/conventiondrift/__init__.py") for name in shipped_sdist)
    packaged = {
        path.relative_to(REPO_ROOT / "src").as_posix()
        for path in (REPO_ROOT / "src" / "conventiondrift").rglob("*.py")
        if "__pycache__" not in path.parts
    }
    sdist_sources = {name.split("/src/", 1)[1] for name in shipped_sdist if "/src/" in name}
    missing = sorted(packaged - sdist_sources)
    assert missing == [], f"the sdist is a subset of the package, missing {missing[:5]}"
    assert "action.yml" in shipped_action, "the Action tree scan found no action.yml"
    assert "entry/cd_action.py" in shipped_action, "the Action tree scan found no launcher"

    for label, files in (
        ("wheel", shipped_wheel),
        ("sdist", shipped_sdist),
        ("Action tree", shipped_action),
    ):
        found = hits(files, names)
        assert found == [], (
            f"the fault-injection mechanism ships in the {label}: {found[:5]}"
            " (AC-N3.15: none of the mechanism's identifiers may appear)"
        )
