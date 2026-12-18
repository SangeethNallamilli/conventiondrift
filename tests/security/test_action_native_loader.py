"""CON-59 Slice 2C: the Action launcher loads stable-ABI native binaries safely.

The shipped launcher may append ``<action-tree>/native/<platform-tag>/`` to
``conventiondrift.__path__`` only when that directory is a real, non-symlink directory
under the resolved Action root, holds exactly the three expected stable-ABI extension files
as real non-symlink files, and is for the current interpreter's OS/architecture tag.
Anything else leaves the pure-Python package in place. These tests run the shipped
``entry/cd_action.py`` as a subprocess against throwaway Action trees, plus direct checks
of its platform-tag helper.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = REPO_ROOT / "entry" / "cd_action.py"

PURE = 7
NATIVE_APPENDED = 11
NATIVE_IMPORTED = 21


def _load_launcher() -> ModuleType:
    spec = importlib.util.spec_from_file_location("_cd_action_native_under_test", LAUNCHER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _env(**values: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GITHUB_"))}
    env.update(values)
    return env


def _run(tree: Path, work: Path, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed argv, our own interpreter, no shell
        [sys.executable, "-I", str(tree / "entry" / "cd_action.py")],
        cwd=work,
        env=_env(GITHUB_ACTION_PATH=str(tree), **env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )


def _write_launcher(tree: Path) -> None:
    (tree / "entry").mkdir(parents=True)
    (tree / "entry" / "cd_action.py").write_bytes(LAUNCHER.read_bytes())
    (tree / "src" / "conventiondrift").mkdir(parents=True)
    (tree / "src" / "conventiondrift" / "__init__.py").write_text("", encoding="utf-8")


def _write_path_probe_action(tree: Path, native_dir: Path) -> None:
    """Stub action: returns NATIVE_APPENDED if the expected native dir is on __path__."""
    (tree / "src" / "conventiondrift" / "action.py").write_text(
        "def main() -> int:\n"
        "    import sys\n"
        "    package = sys.modules['conventiondrift']\n"
        f"    return {NATIVE_APPENDED} if {str(native_dir)!r} in package.__path__ else {PURE}\n",
        encoding="utf-8",
    )


def _write_extension_import_action(tree: Path, names: tuple[str, str, str]) -> None:
    """Stub action: imports all three native extensions and checks where they loaded from."""
    expected = {
        "_native_walk": names[0],
        "_native_report": names[1],
        "_native_parse": names[2],
    }
    (tree / "src" / "conventiondrift" / "action.py").write_text(
        "def main() -> int:\n"
        "    import importlib\n"
        f"    expected = {expected!r}\n"
        "    try:\n"
        "        modules = {\n"
        "            name: importlib.import_module('conventiondrift.' + name)\n"
        "            for name in expected\n"
        "        }\n"
        "    except Exception:\n"
        f"        return {PURE}\n"
        "    for name, module in modules.items():\n"
        "        loaded = getattr(module, '__file__', None)\n"
        "        if not loaded:\n"
        "            return 99\n"
        "        normalized = loaded.replace('\\\\', '/')\n"
        "        if not normalized.endswith(expected[name]):\n"
        "            return 99\n"
        f"    return {NATIVE_IMPORTED}\n",
        encoding="utf-8",
    )


def _native_files(tag: str) -> tuple[str, str, str]:
    suffix = ".pyd" if tag.startswith("windows-") else ".abi3.so"
    return (
        f"_native_walk{suffix}",
        f"_native_report{suffix}",
        f"_native_parse{suffix}",
    )


def _make_valid_native(tree: Path, tag: str, *, payload: bytes = b"placeholder") -> Path:
    native = tree / "native" / tag
    native.mkdir(parents=True)
    for name in _native_files(tag):
        (native / name).write_bytes(payload)
    return native


# --- platform tag mapping --------------------------------------------------------------


@pytest.mark.parametrize(
    ("platform_value", "machine", "expected"),
    [
        ("linux", "x86_64", "linux-x86_64"),
        ("linux", "amd64", "linux-x86_64"),
        ("linux", "aarch64", "linux-aarch64"),
        ("linux", "arm64", "linux-aarch64"),
        ("darwin", "arm64", "macos-arm64"),
        ("darwin", "x86_64", "macos-x86_64"),
        ("win32", "AMD64", "windows-x86_64"),
        ("win32", "ARM64", "windows-arm64"),
        ("linux", "riscv64", None),
        ("freebsd", "x86_64", None),
    ],
)
def test_platform_tag_maps_supported_os_and_architectures(
    monkeypatch: pytest.MonkeyPatch,
    platform_value: str,
    machine: str,
    expected: str | None,
) -> None:
    module = _load_launcher()
    monkeypatch.setattr(module.sys, "platform", platform_value)
    monkeypatch.setattr(module.platform, "machine", lambda: machine)
    monkeypatch.setattr(module.sys, "maxsize", (1 << 63) - 1)
    assert module._platform_tag() == expected


def test_platform_tag_rejects_32_bit_interpreters(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _load_launcher()
    monkeypatch.setattr(module.sys, "maxsize", (1 << 31) - 1)
    assert module._platform_tag() is None


def test_link_like_rejects_windows_reparse_points(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import stat

    module = _load_launcher()
    target = tmp_path / "native"
    target.mkdir()

    class _ReparseStat:
        st_mode = stat.S_IFDIR
        st_file_attributes = module.REPARSE_POINT

    monkeypatch.setattr(module.os, "lstat", lambda _path: _ReparseStat())
    assert module._is_link_like(target) is True


# --- valid native directory ------------------------------------------------------------


def test_valid_native_directory_is_appended_to_package_path(tmp_path: Path) -> None:
    module = _load_launcher()
    tag = module._platform_tag()
    assert tag is not None
    tree = tmp_path / "action"
    _write_launcher(tree)
    native = _make_valid_native(tree, tag)
    _write_path_probe_action(tree, native.resolve())
    work = tmp_path / "work"
    work.mkdir()
    proc = _run(tree, work)
    assert proc.returncode == NATIVE_APPENDED, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stderr == ""


def test_real_stable_abi_extension_loads_from_the_native_directory(tmp_path: Path) -> None:
    from conventiondrift.checkers import walk
    from conventiondrift.render import jsonreport

    if walk._native_walk is None or jsonreport._native_report is None:
        return  # source tree built without a compiler: the fallback is already tested above
    if walk._native_parse is None:
        return
    module = _load_launcher()
    tag = module._platform_tag()
    assert tag is not None
    tree = tmp_path / "action"
    _write_launcher(tree)
    native = tree / "native" / tag
    native.mkdir(parents=True)
    names = _native_files(tag)
    binaries = (
        Path(walk._native_walk.__file__).read_bytes(),
        Path(jsonreport._native_report.__file__).read_bytes(),
        Path(walk._native_parse.__file__).read_bytes(),
    )
    for name, binary in zip(names, binaries, strict=True):
        (native / name).write_bytes(binary)
    _write_extension_import_action(tree, names)
    work = tmp_path / "work"
    work.mkdir()
    proc = _run(tree, work)
    assert proc.returncode == NATIVE_IMPORTED, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stderr == ""


# --- safe fallback for missing, wrong, incomplete or untrusted native dirs -------------


def test_missing_native_directory_falls_back_to_pure_python(tmp_path: Path) -> None:
    module = _load_launcher()
    tag = module._platform_tag()
    assert tag is not None
    tree = tmp_path / "action"
    _write_launcher(tree)
    (tree / "src" / "conventiondrift" / "action.py").write_text(
        f"def main() -> int:\n    return {PURE}\n", encoding="utf-8"
    )
    work = tmp_path / "work"
    work.mkdir()
    proc = _run(tree, work)
    assert proc.returncode == PURE, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stderr == ""


def test_wrong_platform_directory_is_not_used(tmp_path: Path) -> None:
    module = _load_launcher()
    tag = module._platform_tag()
    assert tag is not None
    other = next(
        candidate
        for candidate in ("linux-x86_64", "linux-aarch64", "macos-arm64", "windows-x86_64")
        if candidate != tag
    )
    tree = tmp_path / "action"
    _write_launcher(tree)
    native = _make_valid_native(tree, other)
    _write_path_probe_action(tree, native.resolve())
    work = tmp_path / "work"
    work.mkdir()
    proc = _run(tree, work)
    assert proc.returncode == PURE


def test_incomplete_native_directory_is_ignored(tmp_path: Path) -> None:
    module = _load_launcher()
    tag = module._platform_tag()
    assert tag is not None
    tree = tmp_path / "action"
    _write_launcher(tree)
    native = tree / "native" / tag
    native.mkdir(parents=True)
    walk_name, _report_name, _parse_name = _native_files(tag)
    (native / walk_name).write_bytes(b"only one")
    _write_path_probe_action(tree, native.resolve())
    work = tmp_path / "work"
    work.mkdir()
    proc = _run(tree, work)
    assert proc.returncode == PURE


def test_native_directory_missing_parse_extension_is_ignored(tmp_path: Path) -> None:
    module = _load_launcher()
    tag = module._platform_tag()
    assert tag is not None
    tree = tmp_path / "action"
    _write_launcher(tree)
    native = _make_valid_native(tree, tag)
    (native / _native_files(tag)[2]).unlink()
    _write_path_probe_action(tree, native.resolve())
    work = tmp_path / "work"
    work.mkdir()
    proc = _run(tree, work)
    assert proc.returncode == PURE


def test_extra_file_in_native_directory_is_ignored(tmp_path: Path) -> None:
    module = _load_launcher()
    tag = module._platform_tag()
    assert tag is not None
    tree = tmp_path / "action"
    _write_launcher(tree)
    native = _make_valid_native(tree, tag)
    (native / "extra.py").write_text("raise SystemExit(99)\n", encoding="utf-8")
    _write_path_probe_action(tree, native.resolve())
    work = tmp_path / "work"
    work.mkdir()
    proc = _run(tree, work)
    assert proc.returncode == PURE


def test_symlinked_native_root_is_refused(tmp_path: Path) -> None:
    module = _load_launcher()
    tag = module._platform_tag()
    assert tag is not None
    tree = tmp_path / "action"
    _write_launcher(tree)
    foreign = tmp_path / "foreign-native"
    (foreign / tag).mkdir(parents=True)
    for name in _native_files(tag):
        (foreign / tag / name).write_bytes(b"foreign")
    (tree / "native").symlink_to(foreign, target_is_directory=True)
    _write_path_probe_action(tree, (tree / "native" / tag).resolve())
    work = tmp_path / "work"
    work.mkdir()
    proc = _run(tree, work)
    assert proc.returncode == PURE


def test_symlinked_native_platform_directory_is_refused(tmp_path: Path) -> None:
    module = _load_launcher()
    tag = module._platform_tag()
    assert tag is not None
    tree = tmp_path / "action"
    _write_launcher(tree)
    (tree / "native").mkdir()
    foreign = tmp_path / "foreign-platform"
    foreign.mkdir()
    for name in _native_files(tag):
        (foreign / name).write_bytes(b"foreign")
    (tree / "native" / tag).symlink_to(foreign, target_is_directory=True)
    _write_path_probe_action(tree, (tree / "native" / tag).resolve())
    work = tmp_path / "work"
    work.mkdir()
    proc = _run(tree, work)
    assert proc.returncode == PURE


def test_symlinked_native_extension_file_is_refused(tmp_path: Path) -> None:
    module = _load_launcher()
    tag = module._platform_tag()
    assert tag is not None
    tree = tmp_path / "action"
    _write_launcher(tree)
    native = _make_valid_native(tree, tag)
    walk_name = _native_files(tag)[0]
    foreign = tmp_path / "foreign.so"
    foreign.write_bytes(b"foreign")
    (native / walk_name).unlink()
    (native / walk_name).symlink_to(foreign)
    _write_path_probe_action(tree, native.resolve())
    work = tmp_path / "work"
    work.mkdir()
    proc = _run(tree, work)
    assert proc.returncode == PURE
