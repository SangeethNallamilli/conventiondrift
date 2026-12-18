"""T-041 / CON-54 protected release workflow, build script and documentation checks.

These tests are offline: they build real wheel/sdist/Action artifacts in a temp
directory with the hash-pinned build environment, then pin the release
workflow's trust boundaries (protected tag on main, same-src hash match, no
test code or fault seam shipped, signed provenance, draft release only, PyPI
trusted publishing only after a manual post-release-gate dispatch).
"""

from __future__ import annotations

import importlib.util
import io
import json
import re
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import Any, Protocol, cast

import pytest

import conventiondrift._vendor.yaml as vendored_yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "ci" / "build_release.py"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release.yml"


class _BuildRelease(Protocol):
    ReleaseError: type[ValueError]
    MECHANISM_NAMES: frozenset[str]
    ACTION_NATIVE_PLATFORMS: tuple[str, ...]
    ACTION_NATIVE_MODULES: tuple[str, ...]

    def read_version(self, root: Path = ...) -> str: ...

    def check_tag(self, root: Path, tag: str) -> str: ...

    def detect_action_platform(self) -> str | None: ...

    def action_native_filename(self, module: str, platform_tag: str) -> str: ...

    def expected_action_native_members(self) -> set[str]: ...

    def action_native_tree(self, native_dir: Path) -> dict[str, bytes]: ...

    def validate_action_native_members(self, files: dict[str, bytes]) -> None: ...

    def source_tree(self, root: Path) -> dict[str, bytes]: ...

    def action_tree(self, root: Path, native_dir: Path | None = ...) -> dict[str, bytes]: ...

    def stage_action_native(
        self, root: Path = ..., out: Path = ..., *, platform_tag: str | None = ...
    ) -> list[Path]: ...

    def tree_hash(self, files: dict[str, bytes]) -> str: ...

    def mechanism_hits(self, files: dict[str, bytes], names: frozenset[str] = ...) -> list[str]: ...

    def test_code_paths(self, files: dict[str, bytes]) -> list[str]: ...

    def check_packaging(self, label: str, files: dict[str, bytes]) -> None: ...

    def compare_source_trees(
        self, label: str, expected: dict[str, bytes], actual: dict[str, bytes]
    ) -> str: ...

    def wheel_files(self, wheel: Path) -> dict[str, bytes]: ...

    def verify_artifacts(
        self,
        wheel: Path,
        sdist: Path,
        action_archive: Path,
        expected_source: dict[str, bytes],
        expected_action: dict[str, bytes],
    ) -> str: ...

    def build_release(
        self,
        root: Path = ...,
        out: Path = ...,
        *,
        native_dir: Path,
        tag: str | None = ...,
        commit: str | None = ...,
        repository: str | None = ...,
    ) -> dict[str, object]: ...

    def main(self, argv: list[str] | None = ...) -> int: ...


_spec = importlib.util.spec_from_file_location("build_release", SCRIPT)
assert _spec is not None and _spec.loader is not None
_module = importlib.util.module_from_spec(_spec)
sys.modules["build_release"] = _module
_spec.loader.exec_module(_module)
br: _BuildRelease = cast(_BuildRelease, _module)

COMMIT = "0123456789abcdef0123456789abcdef01234567"
PYPI_ACTION = "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086"
ATTEST_ACTION = "actions/attest-build-provenance@4d101475d8b20a2381f78447822ac1eab6504dd8"
DOWNLOAD_ARTIFACT = "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333"
UPLOAD_ARTIFACT = "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
SETUP_PYTHON = "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0"


def _workflow() -> dict[str, Any]:
    document = vendored_yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def _triggers(document: dict[str, Any]) -> dict[str, Any]:
    triggers = document[True] if True in document else document["on"]
    assert isinstance(triggers, dict)
    return triggers


def _job(name: str) -> dict[str, Any]:
    jobs = _workflow()["jobs"]
    assert isinstance(jobs, dict)
    job = jobs[name]
    assert isinstance(job, dict)
    return job


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    steps = job["steps"]
    assert isinstance(steps, list)
    return [step for step in steps if isinstance(step, dict)]


def _synthetic_native_dir(root: Path) -> Path:
    """A complete native staging tree for archive-parity tests (bytes need not be loadable)."""
    native = root / "native-binaries"
    for tag in br.ACTION_NATIVE_PLATFORMS:
        platform_dir = native / tag
        platform_dir.mkdir(parents=True)
        for module in br.ACTION_NATIVE_MODULES:
            name = br.action_native_filename(module, tag)
            (platform_dir / name).write_bytes(f"{tag}:{module}".encode())
    return native


# --- build_release.py pure helpers -------------------------------------------


def test_read_version_and_check_tag() -> None:
    version = br.read_version(REPO_ROOT)
    assert version
    assert br.check_tag(REPO_ROOT, f"v{version}") == version
    with pytest.raises(ValueError, match="does not match package version"):
        br.check_tag(REPO_ROOT, "v99.99.99")
    with pytest.raises(ValueError, match="does not match package version"):
        br.check_tag(REPO_ROOT, version)


def test_source_tree_ignores_caches_and_hashes_content_and_paths(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "src" / "pkg" / "__init__.py").write_text("x = 1\n", encoding="utf-8")
    (root / "src" / "pkg" / "b.py").write_text("b = 2\n", encoding="utf-8")
    (root / "src" / "pkg" / "__pycache__").mkdir()
    (root / "src" / "pkg" / "__pycache__" / "b.cpython-311.pyc").write_bytes(b"cache")
    (root / "src" / "pkg" / "c.pyc").write_bytes(b"cache")
    tree = br.source_tree(root)
    assert sorted(tree) == ["pkg/__init__.py", "pkg/b.py"]
    digest = br.tree_hash(tree)
    (root / "src" / "pkg" / "b.py").write_text("b = 3\n", encoding="utf-8")
    assert br.tree_hash(br.source_tree(root)) != digest
    (root / "src" / "pkg" / "c.py").write_text("c = 1\n", encoding="utf-8")
    assert br.tree_hash(br.source_tree(root)) != digest
    empty = tmp_path / "empty-root"
    (empty / "src").mkdir(parents=True)
    with pytest.raises(ValueError, match="src/ is empty"):
        br.source_tree(empty)


def test_action_tree_contains_only_action_entries(tmp_path: Path) -> None:
    assert set(br.ACTION_ARCHIVE_ENTRIES) == {"action.yml", "entry", "src", "native"}
    root = tmp_path / "repo"
    (root / "entry").mkdir(parents=True)
    (root / "src" / "conventiondrift").mkdir(parents=True)
    (root / "src" / "conventiondrift" / "__init__.py").write_text("x = 1\n", encoding="utf-8")
    (root / "src" / "conventiondrift" / "__pycache__").mkdir()
    (root / "src" / "conventiondrift" / "__pycache__" / "a.pyc").write_bytes(b"x")
    (root / "entry" / "cd_action.py").write_text("pass\n", encoding="utf-8")
    (root / "action.yml").write_text("name: x\n", encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_x.py").write_text("def test_x(): pass\n", encoding="utf-8")
    tree = br.action_tree(root)
    assert sorted(tree) == [
        "action.yml",
        "entry/cd_action.py",
        "src/conventiondrift/__init__.py",
    ]
    native = _synthetic_native_dir(tmp_path)
    with_native = br.action_tree(root, native)
    assert set(with_native) - set(tree) == br.expected_action_native_members()
    assert all(
        with_native[name] == (native / name.removeprefix("native/")).read_bytes()
        for name in br.expected_action_native_members()
    )
    incomplete = tmp_path / "incomplete-native"
    (incomplete / br.ACTION_NATIVE_PLATFORMS[0]).mkdir(parents=True)
    with pytest.raises(ValueError, match="missing platforms"):
        br.action_tree(root, incomplete)
    (native / "linux-x86_64" / "extra.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="has"):
        br.action_tree(root, native)


def test_mechanism_hits_and_test_code_paths_are_precise() -> None:
    clean = {
        "conventiondrift/ok.py": b"x = 1  # FaultyComponent is a comment only\n",
        "pyproject.toml": b"# tests import conventiondrift_testkit, never shipped\n",
    }
    assert br.mechanism_hits(clean) == []
    assert br.test_code_paths(clean) == []

    planted = {
        "conventiondrift/hook.py": b"from conventiondrift_testkit import FaultyComponent\n",
        "tests/test_x.py": b"def test_x(): pass\n",
        "tests/conventiondrift_testkit/__init__.py": b"",
        "conventiondrift/other.py": b"x = InjectedFault\n",
    }
    hits = br.mechanism_hits(planted)
    assert "conventiondrift/hook.py: conventiondrift_testkit" in hits
    assert "conventiondrift/hook.py: FaultyComponent" in hits
    assert "conventiondrift/other.py: InjectedFault" in hits
    assert br.test_code_paths(planted) == [
        "tests/conventiondrift_testkit/__init__.py",
        "tests/test_x.py",
    ]


@pytest.mark.parametrize(
    "files",
    [
        {"tests/test_x.py": b""},
        {"conventiondrift_testkit/__init__.py": b""},
        {"conventiondrift/hook.py": b"FaultyComponent"},
        {"src/tests/test_x.py": b""},
    ],
)
def test_check_packaging_rejects_shipped_tests_or_testkit(files: dict[str, bytes]) -> None:
    with pytest.raises(ValueError):
        br.check_packaging("synthetic", files)
    br.check_packaging("synthetic", {"conventiondrift/__init__.py": b"x = 1\n"})


def test_wheel_tags_allow_pure_or_current_cpython_native_only() -> None:
    version, tag = br.wheel_version_and_tag(
        Path(f"conventiondrift-{br.read_version(REPO_ROOT)}-py3-none-any.whl")
    )
    assert version == br.read_version(REPO_ROOT)
    assert tag == "py3-none-any"
    assert br._allowed_wheel_tag("py3-none-any")
    major, minor = sys.version_info[:2]
    assert br._allowed_wheel_tag(f"cp{major}{minor}-cp{major}{minor}-linux_x86_64")
    assert br._allowed_wheel_tag(f"cp{major}{minor}-abi3-macosx_11_0_arm64")
    assert br._allowed_wheel_tag("cp311-abi3-linux_x86_64")
    assert br._allowed_wheel_tag("cp312-abi3-win_amd64")
    assert not br._allowed_wheel_tag("cp310-abi3-linux_x86_64")
    assert not br._allowed_wheel_tag("cp39-abi3-linux_x86_64")
    assert not br._allowed_wheel_tag("py2-none-any")
    assert not br._allowed_wheel_tag("cp39-cp39-linux_x86_64")
    with pytest.raises(ValueError, match="unexpected artifact name"):
        br.wheel_version_and_tag(Path("conventiondrift.whl"))


def test_native_wheel_allowlist_covers_walker_report_and_parse_modules() -> None:
    members = br.native_wheel_members()
    walker = {m for m in members if m.startswith("conventiondrift/_native_walk")}
    report = {m for m in members if m.startswith("conventiondrift/_native_report")}
    parse = {m for m in members if m.startswith("conventiondrift/_native_parse")}
    assert walker and report and parse
    assert len(walker) == len(report) == len(parse)
    assert "conventiondrift/_native_report.c" not in members
    assert "conventiondrift/_native_parse.c" not in members


def test_action_native_allowlist_covers_all_three_extensions() -> None:
    assert br.ACTION_NATIVE_MODULES == ("_native_walk", "_native_report", "_native_parse")
    expected = br.expected_action_native_members()
    assert len(expected) == len(br.ACTION_NATIVE_PLATFORMS) * 3
    for module in br.ACTION_NATIVE_MODULES:
        for tag in br.ACTION_NATIVE_PLATFORMS:
            assert f"native/{tag}/{br.action_native_filename(module, tag)}" in expected


def test_compare_source_trees_reports_missing_extra_and_changed_files() -> None:
    expected = {"conventiondrift/a.py": b"a", "conventiondrift/b.py": b"b"}
    assert br.compare_source_trees("wheel", expected, dict(expected)) == br.tree_hash(expected)
    cases = [
        ({"conventiondrift/a.py": b"a"}, "missing"),
        ({**expected, "conventiondrift/tests/test_x.py": b""}, "extra"),
        ({"conventiondrift/a.py": b"A", "conventiondrift/b.py": b"b"}, "differing"),
    ]
    for actual, word in cases:
        with pytest.raises(ValueError, match=word):
            br.compare_source_trees("wheel", expected, actual)


def test_manifest_writes_checksums_and_manifest(tmp_path: Path) -> None:
    out = tmp_path / "dist"
    native_dir = _synthetic_native_dir(tmp_path)
    version = br.read_version(REPO_ROOT)
    manifest = br.build_release(
        REPO_ROOT,
        out,
        native_dir=native_dir,
        tag=f"v{version}",
        commit=COMMIT,
        repository="example/repo",
    )
    assert manifest["schema"] == "conventiondrift-release-manifest/1"
    assert manifest["version"] == version
    assert manifest["tag"] == f"v{version}"
    assert manifest["commit"] == COMMIT
    assert manifest["repository"] == "example/repo"
    assert manifest["source_tree_sha256"] == br.tree_hash(br.source_tree(REPO_ROOT))
    assert manifest["packaging_checks"] == {
        "source_hash_match": True,
        "tests_code_absent": True,
        "testkit_and_fault_seam_absent": True,
        "member_allowlist_verified": True,
        "action_native_binaries_verified": True,
    }
    native_manifest = manifest["action_native"]
    assert isinstance(native_manifest, list)
    assert {item["path"] for item in native_manifest} == br.expected_action_native_members()
    for item in native_manifest:
        assert item["size"] > 0
        assert len(item["sha256"]) == 64
    artifacts = manifest["artifacts"]
    assert isinstance(artifacts, list)
    names = [item["name"] for item in artifacts if isinstance(item, dict)]
    built_wheel, built_tag = br.wheel_version_and_tag(out / str(names[0]))
    assert built_wheel == version
    assert built_tag == "py3-none-any" or br._allowed_wheel_tag(built_tag)
    assert names == [
        str(names[0]),
        f"conventiondrift-{version}.tar.gz",
        f"conventiondrift-action-{version}.zip",
    ]
    for item in artifacts:
        assert isinstance(item, dict)
        assert item["source_tree_sha256"] == manifest["source_tree_sha256"]
        assert br.sha256_file(out / str(item["name"])) == item["sha256"]
    sums = (out / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    listed = {}
    for line in sums:
        digest, name = line.split("  ", 1)
        listed[name] = digest
    assert sorted(listed) == sorted([*names, "release-manifest.json"])
    for name, digest in listed.items():
        assert br.sha256_file(out / name) == digest
    assert "conventiondrift/__init__.py" in br.wheel_files(out / names[0])
    assert not br.test_code_paths(br.wheel_files(out / names[0]))
    assert not br.mechanism_hits(br.wheel_files(out / names[0]))
    action_members = br.wheel_files(out / names[2])
    assert br.expected_action_native_members() <= set(action_members)
    manifest_on_disk = json.loads((out / "release-manifest.json").read_text(encoding="utf-8"))
    assert manifest_on_disk == manifest


@pytest.fixture(scope="module")
def built_dist(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str, Path]:
    root = tmp_path_factory.mktemp("release-dist")
    out = root / "dist"
    native_dir = _synthetic_native_dir(root)
    version = br.read_version(REPO_ROOT)
    br.build_release(REPO_ROOT, out, native_dir=native_dir, tag=f"v{version}")
    return out, version, native_dir


def _artifact_paths(out: Path, version: str) -> tuple[Path, Path, Path]:
    wheels = sorted(out.glob(f"conventiondrift-{version}-*.whl"))
    assert len(wheels) == 1, f"expected one built wheel, found {wheels}"
    return (
        wheels[0],
        out / f"conventiondrift-{version}.tar.gz",
        out / f"conventiondrift-action-{version}.zip",
    )


def _rewrite_zip(
    source: Path,
    dest: Path,
    *,
    extra: dict[str, bytes] | None = None,
    changes: dict[str, bytes] | None = None,
    remove: set[str] | None = None,
) -> None:
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(dest, "w") as out:
        for info in src.infolist():
            if info.filename in (remove or set()):
                continue
            data = (changes or {}).get(info.filename, src.read(info))
            out.writestr(info, data)
        for name, data in (extra or {}).items():
            out.writestr(name, data)


def _rewrite_sdist(
    source: Path,
    dest: Path,
    *,
    extra: dict[str, bytes] | None = None,
    changes: dict[str, bytes] | None = None,
    specials: list[tarfile.TarInfo] | None = None,
    replaces: dict[str, tarfile.TarInfo] | None = None,
) -> None:
    with tarfile.open(source) as src, tarfile.open(dest, "w:gz") as out:
        for member in src.getmembers():
            if not member.isfile():
                continue
            replacement = (replaces or {}).get(member.name)
            if replacement is not None:
                out.addfile(replacement)
                continue
            handle = src.extractfile(member)
            assert handle is not None
            data = (changes or {}).get(member.name, handle.read())
            info = tarfile.TarInfo(member.name)
            info.size = len(data)
            info.mode = member.mode
            out.addfile(info, io.BytesIO(data))
        for name, data in (extra or {}).items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            out.addfile(info, io.BytesIO(data))
        for info in specials or []:
            out.addfile(info)


def test_build_release_detects_a_tampered_artifact_source(
    built_dist: tuple[Path, str, Path], tmp_path: Path
) -> None:
    out, version, native_dir = built_dist
    wheel, sdist, action = _artifact_paths(out, version)
    variant = tmp_path / "tampered-wheel"
    variant.mkdir()
    tampered = variant / wheel.name
    _rewrite_zip(
        wheel,
        tampered,
        changes={"conventiondrift/core.py": b"# tampered\n"},
    )
    with pytest.raises(ValueError, match="src payload does not match"):
        br.verify_artifacts(
            tampered,
            sdist,
            action,
            br.source_tree(REPO_ROOT),
            br.action_tree(REPO_ROOT, native_dir),
        )


@pytest.mark.parametrize("extra_name", ["sitecustomize.py", "evil_extra.py"])
def test_build_release_rejects_extra_top_level_wheel_files(
    built_dist: tuple[Path, str, Path], tmp_path: Path, extra_name: str
) -> None:
    out, version, native_dir = built_dist
    wheel, sdist, action = _artifact_paths(out, version)
    variant = tmp_path / f"extra-wheel-{extra_name}"
    variant.mkdir()
    tampered = variant / wheel.name
    _rewrite_zip(wheel, tampered, extra={extra_name: b"raise SystemExit(1)\n"})
    with pytest.raises(ValueError, match="unexpected files"):
        br.verify_artifacts(
            tampered,
            sdist,
            action,
            br.source_tree(REPO_ROOT),
            br.action_tree(REPO_ROOT, native_dir),
        )


def test_build_release_rejects_unlisted_compiled_wheel_member(
    built_dist: tuple[Path, str, Path], tmp_path: Path
) -> None:
    out, version, native_dir = built_dist
    wheel, sdist, action = _artifact_paths(out, version)
    variant = tmp_path / "extra-so"
    variant.mkdir()
    tampered = variant / wheel.name
    _rewrite_zip(
        wheel,
        tampered,
        extra={"conventiondrift/other.cpython-311-darwin.so": b"not allowed"},
    )
    with pytest.raises(ValueError, match="unexpected files"):
        br.verify_artifacts(
            tampered,
            sdist,
            action,
            br.source_tree(REPO_ROOT),
            br.action_tree(REPO_ROOT, native_dir),
        )


def test_build_release_rejects_extra_sdist_files(
    built_dist: tuple[Path, str, Path], tmp_path: Path
) -> None:
    out, version, native_dir = built_dist
    wheel, sdist, action = _artifact_paths(out, version)
    root = f"conventiondrift-{version}"
    for index, extra_name in enumerate(
        ("sitecustomize.py", f"{root}/sitecustomize.py", f"{root}/src/sitecustomize.py")
    ):
        variant = tmp_path / f"extra-sdist-{index}"
        variant.mkdir()
        tampered = variant / sdist.name
        _rewrite_sdist(sdist, tampered, extra={extra_name: b"print('unexpected')\n"})
        with pytest.raises(ValueError, match="unexpected files"):
            br.verify_artifacts(
                wheel,
                tampered,
                action,
                br.source_tree(REPO_ROOT),
                br.action_tree(REPO_ROOT, native_dir),
            )


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "fifo", "chr", "blk"])
def test_build_release_rejects_extra_sdist_special_members(
    built_dist: tuple[Path, str, Path], tmp_path: Path, kind: str
) -> None:
    out, version, native_dir = built_dist
    wheel, sdist, action = _artifact_paths(out, version)
    root = f"conventiondrift-{version}"
    info = tarfile.TarInfo(
        {
            "symlink": f"{root}/sitecustomize.py",
            "hardlink": f"{root}/src/sitecustomize.py",
            "fifo": f"{root}/src/evil_fifo",
            "chr": f"{root}/src/evil_chr",
            "blk": f"{root}/src/evil_blk",
        }[kind]
    )
    if kind == "symlink":
        info.type = tarfile.SYMTYPE
        info.linkname = "pyproject.toml"
    elif kind == "hardlink":
        info.type = tarfile.LNKTYPE
        info.linkname = f"{root}/src/conventiondrift/core.py"
    else:
        info.type = {
            "fifo": tarfile.FIFOTYPE,
            "chr": tarfile.CHRTYPE,
            "blk": tarfile.BLKTYPE,
        }[kind]
    variant = tmp_path / f"special-sdist-{kind}"
    variant.mkdir()
    tampered = variant / sdist.name
    _rewrite_sdist(sdist, tampered, specials=[info])
    with pytest.raises(ValueError, match="not a regular file or directory"):
        br.verify_artifacts(
            wheel,
            tampered,
            action,
            br.source_tree(REPO_ROOT),
            br.action_tree(REPO_ROOT, native_dir),
        )


def test_build_release_rejects_symlink_replacing_allowed_sdist_file(
    built_dist: tuple[Path, str, Path], tmp_path: Path
) -> None:
    out, version, native_dir = built_dist
    wheel, sdist, action = _artifact_paths(out, version)
    root = f"conventiondrift-{version}"
    info = tarfile.TarInfo(f"{root}/pyproject.toml")
    info.type = tarfile.SYMTYPE
    info.linkname = "/etc/passwd"
    variant = tmp_path / "replaced-sdist"
    variant.mkdir()
    tampered = variant / sdist.name
    _rewrite_sdist(sdist, tampered, replaces={f"{root}/pyproject.toml": info})
    with pytest.raises(ValueError, match="not a regular file or directory"):
        br.verify_artifacts(
            wheel,
            tampered,
            action,
            br.source_tree(REPO_ROOT),
            br.action_tree(REPO_ROOT, native_dir),
        )


@pytest.mark.parametrize("case", ["duplicate-file-symlink", "duplicate-file-dir", "duplicate-dirs"])
def test_build_release_rejects_duplicate_sdist_member_names(
    built_dist: tuple[Path, str, Path], tmp_path: Path, case: str
) -> None:
    out, version, native_dir = built_dist
    wheel, sdist, action = _artifact_paths(out, version)
    root = f"conventiondrift-{version}"
    if case == "duplicate-file-symlink":
        info = tarfile.TarInfo(f"{root}/src/conventiondrift/core.py")
        info.type = tarfile.SYMTYPE
        info.linkname = "evil.py"
        specials = [info]
    elif case == "duplicate-file-dir":
        info = tarfile.TarInfo(f"{root}/pyproject.toml")
        info.type = tarfile.DIRTYPE
        specials = [info]
    else:
        first = tarfile.TarInfo(f"{root}/extra-dir")
        first.type = tarfile.DIRTYPE
        second = tarfile.TarInfo(f"{root}/extra-dir")
        second.type = tarfile.DIRTYPE
        specials = [first, second]
    variant = tmp_path / case
    variant.mkdir()
    tampered = variant / sdist.name
    _rewrite_sdist(sdist, tampered, specials=specials)
    with pytest.raises(ValueError, match="duplicate member"):
        br.verify_artifacts(
            wheel,
            tampered,
            action,
            br.source_tree(REPO_ROOT),
            br.action_tree(REPO_ROOT, native_dir),
        )


def test_build_release_rejects_tampered_sdist_source(
    built_dist: tuple[Path, str, Path], tmp_path: Path
) -> None:
    out, version, native_dir = built_dist
    wheel, sdist, action = _artifact_paths(out, version)
    variant = tmp_path / "tampered-sdist"
    variant.mkdir()
    tampered = variant / sdist.name
    _rewrite_sdist(
        sdist,
        tampered,
        changes={f"conventiondrift-{version}/src/conventiondrift/core.py": b"# tampered\n"},
    )
    with pytest.raises(ValueError, match="sdist src payload does not match"):
        br.verify_artifacts(
            wheel,
            tampered,
            action,
            br.source_tree(REPO_ROOT),
            br.action_tree(REPO_ROOT, native_dir),
        )


def test_build_release_rejects_extra_and_tampered_action_archive(
    built_dist: tuple[Path, str, Path], tmp_path: Path
) -> None:
    out, version, native_dir = built_dist
    wheel, sdist, action = _artifact_paths(out, version)
    cases = [
        ("extra-root.zip", {"sitecustomize.py": b"print('unexpected')\n"}, None),
        ("extra-src.zip", {"src/sitecustomize.py": b"print('unexpected')\n"}, None),
        ("tampered-src.zip", None, {"src/conventiondrift/core.py": b"# tampered\n"}),
        ("tampered-action.zip", None, {"action.yml": b"name: evil\n"}),
    ]
    for name, extra, changes in cases:
        variant = tmp_path / name
        variant.mkdir()
        tampered = variant / action.name
        _rewrite_zip(action, tampered, extra=extra, changes=changes)
        with pytest.raises(ValueError, match="Action archive"):
            br.verify_artifacts(
                wheel,
                sdist,
                tampered,
                br.source_tree(REPO_ROOT),
                br.action_tree(REPO_ROOT, native_dir),
            )


def test_build_release_rejects_bad_action_native_members(
    built_dist: tuple[Path, str, Path], tmp_path: Path
) -> None:
    out, version, native_dir = built_dist
    wheel, sdist, action = _artifact_paths(out, version)
    native_name = sorted(br.expected_action_native_members())[0]
    cases = [
        ("tampered-native.zip", None, {native_name: b"tampered"}, set(), "Action archive"),
        (
            "extra-native.zip",
            {"native/linux-x86_64/sitecustomize.py": b"print('no')\n"},
            None,
            set(),
            "unexpected native members",
        ),
        (
            "unknown-platform.zip",
            {"native/linux-riscv64/_native_walk.abi3.so": b"x"},
            None,
            set(),
            "unexpected native members",
        ),
        ("missing-native.zip", None, None, {native_name}, "native set is incomplete"),
        ("empty-native.zip", None, {native_name: b""}, set(), "native member is empty"),
    ]
    for name, extra, changes, remove, needle in cases:
        variant = tmp_path / name
        variant.mkdir()
        tampered = variant / action.name
        _rewrite_zip(action, tampered, extra=extra, changes=changes, remove=remove)
        with pytest.raises(ValueError, match=needle):
            br.verify_artifacts(
                wheel,
                sdist,
                tampered,
                br.source_tree(REPO_ROOT),
                br.action_tree(REPO_ROOT, native_dir),
            )


def test_action_archive_native_member_fault_identifier_is_rejected(
    built_dist: tuple[Path, str, Path], tmp_path: Path
) -> None:
    out, version, native_dir = built_dist
    wheel, sdist, action = _artifact_paths(out, version)
    native_name = sorted(br.expected_action_native_members())[0]
    variant = tmp_path / "faulty-native"
    variant.mkdir()
    tampered = variant / action.name
    _rewrite_zip(action, tampered, changes={native_name: b"FaultyComponent"})
    with pytest.raises(ValueError, match="fault-injection/testkit mechanism"):
        br.verify_artifacts(
            wheel, sdist, tampered, br.source_tree(REPO_ROOT), br.action_tree(REPO_ROOT, native_dir)
        )


def test_stage_action_native_builds_stable_abi_files(tmp_path: Path) -> None:
    tag = br.detect_action_platform()
    assert tag in br.ACTION_NATIVE_PLATFORMS
    out = tmp_path / "staged"
    paths = br.stage_action_native(REPO_ROOT, out, platform_tag=tag)
    expected = {
        out / tag / br.action_native_filename(module, tag) for module in br.ACTION_NATIVE_MODULES
    }
    assert set(paths) == expected
    for path in paths:
        assert len(path.read_bytes()) > 100
    with pytest.raises(ValueError, match="does not match this host"):
        wrong = next(platform for platform in br.ACTION_NATIVE_PLATFORMS if platform != tag)
        br.stage_action_native(REPO_ROOT, tmp_path / "wrong", platform_tag=wrong)


def test_build_release_rejects_tag_mismatch_and_nonempty_output(tmp_path: Path) -> None:
    version = br.read_version(REPO_ROOT)
    native_dir = _synthetic_native_dir(tmp_path)
    with pytest.raises(ValueError, match="does not match package version"):
        br.build_release(REPO_ROOT, tmp_path / "never", native_dir=native_dir, tag="v99.99.99")
    assert not (tmp_path / "never").exists()
    out = tmp_path / "dist"
    out.mkdir()
    (out / "existing.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(ValueError, match="not empty"):
        br.build_release(REPO_ROOT, out, native_dir=native_dir, tag=f"v{version}")
    assert (out / "existing.txt").read_text(encoding="utf-8") == "keep"


def test_cli_check_tag_exit_codes(capsys: pytest.CaptureFixture[str]) -> None:
    version = br.read_version(REPO_ROOT)
    assert br.main(["check-tag", "--root", str(REPO_ROOT), "--tag", f"v{version}"]) == 0
    assert "matches version" in capsys.readouterr().out
    assert br.main(["check-tag", "--root", str(REPO_ROOT), "--tag", "v0.0.0"]) == 1
    assert "does not match" in capsys.readouterr().err


# --- release.yml invariants ---------------------------------------------------


def test_release_workflow_triggers_and_top_level_permissions() -> None:
    document = _workflow()
    triggers = _triggers(document)
    assert sorted(triggers) == ["push", "workflow_dispatch"]
    assert triggers["push"] == {"tags": ["v*.*.*"]}
    publish = triggers["workflow_dispatch"]["inputs"]["publish"]
    assert publish["type"] == "boolean"
    assert publish["default"] is False
    assert document["permissions"] == {}
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "pull_request_target:" not in text and "workflow_run:" not in text
    assert "\n  pull_request" not in text
    assert "secrets." not in text
    assert "write-all" not in text


def test_release_verify_job_requires_protected_final_tag_on_main() -> None:
    verify = _job("verify")
    assert verify["permissions"] == {"contents": "read"}
    steps = _steps(verify)
    assert steps[0]["uses"] == CHECKOUT
    assert steps[0]["with"] == {"fetch-depth": 0, "persist-credentials": False}
    script = steps[1]["run"]
    env = steps[1]["env"]
    assert set(env) == {"REF_TYPE", "REF_NAME", "REF_PROTECTED"}
    assert "REF_TYPE" in script and '"${REF_TYPE}" != "tag"' in script
    assert "^v[0-9]+\\.[0-9]+\\.[0-9]+$" in script
    assert '"${REF_PROTECTED}" != "true"' in script
    assert "git merge-base --is-ancestor" in script
    assert "origin/main" in script
    assert "scripts/ci/build_release.py check-tag" in script


def test_release_native_job_builds_stable_abi_matrix_and_build_consumes_it() -> None:
    native = _job("native")
    assert native["needs"] == ["verify"]
    assert native["permissions"] == {"contents": "read"}
    assert native["strategy"]["fail-fast"] is False
    matrix = native["strategy"]["matrix"]["include"]
    expected = {
        "linux-x86_64": "ubuntu-22.04",
        "linux-aarch64": "ubuntu-22.04-arm",
        "macos-x86_64": "macos-15-intel",
        "macos-arm64": "macos-15",
        "windows-x86_64": "windows-2025",
        "windows-arm64": "windows-11-arm",
    }
    assert {item["platform"]: item["runner"] for item in matrix} == expected
    assert set(expected) == set(br.ACTION_NATIVE_PLATFORMS)
    steps = _steps(native)
    assert steps[0]["uses"] == CHECKOUT
    assert steps[1]["uses"] == SETUP_PYTHON
    run_text = "\n".join(str(step.get("run", "")) for step in steps)
    assert "scripts/ci/install_pinned_pip.py" in run_text
    assert "-r requirements/build.txt" in run_text
    assert "scripts/ci/build_release.py stage-native" in run_text
    assert '--platform "${NATIVE_PLATFORM}"' in run_text
    upload = next(step for step in steps if step.get("uses") == UPLOAD_ARTIFACT)
    assert upload["with"]["name"] == "action-native-${{ matrix.platform }}"
    assert upload["with"]["if-no-files-found"] == "error"
    build = _job("build")
    assert build["needs"] == ["verify", "native"]
    build_steps = _steps(build)
    download = next(step for step in build_steps if step.get("uses") == DOWNLOAD_ARTIFACT)
    assert download["with"]["pattern"] == "action-native-*"
    assert download["with"]["merge-multiple"] is True
    assert "action-native-download" in str(download["with"]["path"])
    build_run = "\n".join(str(step.get("run", "")) for step in build_steps)
    assert '--native-dir "${RUNNER_TEMP}/action-native-download"' in build_run


def test_release_build_job_builds_verifies_and_attests() -> None:
    build = _job("build")
    assert build["needs"] == ["verify", "native"]
    assert build["permissions"] == {
        "contents": "read",
        "id-token": "write",
        "attestations": "write",
        "artifact-metadata": "write",
    }
    steps = _steps(build)
    assert steps[0]["uses"] == CHECKOUT
    assert steps[1]["uses"] == SETUP_PYTHON
    run_text = "\n".join(str(step.get("run", "")) for step in steps)
    assert "scripts/ci/install_pinned_pip.py" in run_text
    assert "-r requirements/build.txt" in run_text
    assert "scripts/ci/build_release.py build" in run_text
    for flag in (
        "--root .",
        "--out dist",
        '--native-dir "${RUNNER_TEMP}/action-native-download"',
        '--tag "${TAG}"',
        '--commit "${COMMIT}"',
    ):
        assert flag in run_text
    assert "sha256sum -c SHA256SUMS" in run_text
    attest = next(step for step in steps if step.get("id") == "attest")
    assert attest["uses"] == ATTEST_ACTION
    assert "dist/*.whl" in attest["with"]["subject-path"]
    assert "dist/*.tar.gz" in attest["with"]["subject-path"]
    assert "dist/*.zip" in attest["with"]["subject-path"]
    assert any("attest.outputs.bundle-path" in str(step.get("env", "")) for step in steps)
    assert any(
        'cp "${BUNDLE_PATH}" dist/attestation.json' in str(step.get("run", "")) for step in steps
    )
    upload = next(step for step in steps if step.get("uses") == UPLOAD_ARTIFACT)
    assert upload["with"]["name"] == "release-artifacts"
    assert upload["with"]["if-no-files-found"] == "error"


def test_release_draft_job_only_creates_a_draft_github_release() -> None:
    draft = _job("draft-release")
    assert draft["needs"] == ["verify", "build"]
    assert draft["if"] == "github.ref_type == 'tag'"
    assert draft["permissions"] == {"contents": "write"}
    steps = _steps(draft)
    assert steps[0]["uses"] == DOWNLOAD_ARTIFACT
    script = steps[1]["run"]
    assert "sha256sum -c SHA256SUMS" in script
    assert "gh release create" in script
    assert "--verify-tag" in script and "--draft" in script
    assert "gh release upload" in script
    assert "isDraft" in script
    assert "pypa/gh-action-pypi-publish" not in script


def test_release_publish_job_is_manual_trusted_publishing_only() -> None:
    publish = _job("publish-pypi")
    assert publish["needs"] == ["verify", "build", "draft-release"]
    assert "github.event_name == 'workflow_dispatch'" in publish["if"]
    assert "github.event.inputs.publish == 'true'" in publish["if"]
    assert publish["environment"]["name"] == "release"
    assert publish["permissions"] == {"contents": "read", "id-token": "write"}
    steps = _steps(publish)
    assert steps[0]["uses"] == DOWNLOAD_ARTIFACT
    script = steps[1]["run"]
    assert "sha256sum -c SHA256SUMS" in script
    assert "cp dist/*.whl dist/*.tar.gz pypi-dist/" in script
    assert 'any("action" in n for n in names)' in script
    pypi_steps = [step for step in steps if str(step.get("uses", "")).startswith("pypa/")]
    assert len(pypi_steps) == 1
    step = pypi_steps[0]
    assert step["uses"] == PYPI_ACTION
    assert step["with"]["packages-dir"] == "pypi-dist"
    assert step["with"]["attestations"] is True
    assert "password" not in step["with"] and "user" not in step["with"]
    # No other job invokes a publishing action or writes the release/PyPI.
    for name, job in _workflow()["jobs"].items():
        assert isinstance(job, dict)
        for other in _steps(job):
            if name != "publish-pypi":
                assert not str(other.get("uses", "")).startswith("pypa/")


def test_every_release_use_is_pinned_and_only_one_third_party_per_action() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    uses = re.findall(r"^\s*(?:-\s+)?uses:\s*(\S+)(.*)$", text, re.M)
    assert uses
    for value, tail in uses:
        if value.startswith("./"):
            continue
        assert re.search(r"@[0-9a-f]{40}$", value), value
        assert "#" in tail and tail.split("#", 1)[1].strip(), value


# --- documentation ------------------------------------------------------------


def test_releasing_doc_documents_verify_commands_and_publish_gate() -> None:
    doc = (REPO_ROOT / "RELEASING.md").read_text(encoding="utf-8")
    for needle in (
        "sha256sum -c SHA256SUMS",
        "gh attestation verify",
        "protected tag",
        "release` environment",
        "draft",
        "workflow_dispatch",
        "publish=true",
        "trusted publishing",
        "no password",
        "release gate",
        "gh workflow run release.yml",
    ):
        assert needle.lower() in doc.lower(), needle
    # The docs-lint guard (AC-N3.4) forbids documenting broader Action permissions.
    assert "id-token: write" not in doc and "attestations: write" not in doc
    assert not (REPO_ROOT / "RELEASING.md").read_text(encoding="utf-8").count("write-all")
