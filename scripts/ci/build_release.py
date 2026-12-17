#!/usr/bin/env python3
"""Build, source-match, package-check and checksum the release artifacts (T-041).

Subcommands:
  check-tag --root . --tag v0.1.0
      Verify the release tag exactly matches ``src/conventiondrift/__init__.py``.
  build --root . --out dist --tag v0.1.0 [--commit SHA] [--repository OWNER/REPO]
      Build the wheel, sdist and Action archive offline from a temp copy of the
      checkout, prove all three carry byte-identical ``src/`` payloads, scan
      them for shipped test code or fault-injection/testkit identifiers, and
      write ``release-manifest.json`` and ``SHA256SUMS``.

The release workflow runs this on a protected tag, then attests the three
artifacts with actions/attest-build-provenance and keeps a draft GitHub release.
PyPI publishing is a separate, manually dispatched job after the release gate.
Standard library only; the offline build commands use the hash-pinned build
lock installed by the workflow (pip, build).
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tokenize
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parents[2]
ACTION_ENTRIES = ("action.yml", "entry", "src")
TESTKIT_PACKAGE = "conventiondrift_testkit"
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
MECHANISM_NAMES = SEAM_SYMBOLS | {TESTKIT_PACKAGE}
BUILD_TIMEOUT_S = 300
MANIFEST_SCHEMA = "conventiondrift-release-manifest/1"
COPY_IGNORE = frozenset(
    {
        ".git",
        "build",
        "dist",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".venv",
        "__pycache__",
    }
)


class ReleaseError(ValueError):
    """The release tag, artifacts, provenance or packaging check failed."""


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_version(root: Path = REPO_ROOT) -> str:
    """Read the single-source package version without importing repository code."""
    init = root / "src" / "conventiondrift" / "__init__.py"
    try:
        tree = ast.parse(init.read_text(encoding="utf-8"))
    except (OSError, SyntaxError) as exc:
        raise ReleaseError(f"cannot read package version from {init}: {exc}") from exc
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__version__" for target in node.targets
        ):
            try:
                value = ast.literal_eval(node.value)
            except (ValueError, TypeError) as exc:
                raise ReleaseError(f"{init}: __version__ is not a literal") from exc
            if isinstance(value, str) and value:
                return value
    raise ReleaseError(f"{init} declares no string __version__")


def check_tag(root: Path, tag: str) -> str:
    """Return the version after proving `tag` is exactly `v<version>`."""
    version = read_version(root)
    if tag != f"v{version}":
        raise ReleaseError(f"release tag {tag!r} does not match package version {version!r}")
    return version


def tree_hash(files: Mapping[str, bytes]) -> str:
    """Canonical hash of a relative-path -> bytes tree (sorted path and content hashes)."""
    digest = hashlib.sha256()
    for rel in sorted(files):
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(_sha256_bytes(files[rel]).encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def source_tree(root: Path) -> dict[str, bytes]:
    """Every regular non-cache file under `src/`, keyed relative to `src/`."""
    src = root / "src"
    if not src.is_dir():
        raise ReleaseError(f"missing src/ directory: {src}")
    files: dict[str, bytes] = {}
    for path in sorted(src.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(src).parts
        if "__pycache__" in rel_parts or path.suffix in {".pyc", ".pyo"}:
            continue
        files[path.relative_to(src).as_posix()] = path.read_bytes()
    if not files:
        raise ReleaseError(f"src/ is empty: {src}")
    return files


def action_tree(root: Path) -> dict[str, bytes]:
    """The tagged Action contents (`action.yml`, `entry/`, `src/`), with their paths."""
    files: dict[str, bytes] = {}
    for entry in ACTION_ENTRIES:
        path = root / entry
        if path.is_file():
            files[entry] = path.read_bytes()
            continue
        if not path.is_dir():
            raise ReleaseError(f"missing Action entry: {entry}")
        for file in sorted(path.rglob("*")):
            if not file.is_file() or "__pycache__" in file.parts or file.suffix in {".pyc", ".pyo"}:
                continue
            files[file.relative_to(root).as_posix()] = file.read_bytes()
    return files


def _without_comments(path: str, data: bytes) -> str:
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


def mechanism_hits(
    files: Mapping[str, bytes], names: frozenset[str] = MECHANISM_NAMES
) -> list[str]:
    """Artifact paths that name a testkit/fault-seam identifier in path or live code."""
    found: list[str] = []
    for path, data in sorted(files.items()):
        code = _without_comments(path, data)
        for name in sorted(names):
            if name in path or name in code:
                found.append(f"{path}: {name}")
    return found


def test_code_paths(files: Mapping[str, bytes]) -> list[str]:
    """Artifact paths under a `tests/` directory or a `conventiondrift_testkit` package."""
    found: list[str] = []
    for path in sorted(files):
        parts = PurePosixPath(path).parts
        if any(part in {"tests", TESTKIT_PACKAGE} for part in parts):
            found.append(path)
        elif TESTKIT_PACKAGE in path:
            found.append(path)
    return found


def check_packaging(label: str, files: Mapping[str, bytes]) -> None:
    """Fail if an artifact ships test code, the testkit or the fault injection mechanism."""
    tests = test_code_paths(files)
    if tests:
        raise ReleaseError(f"{label} ships test code: {tests[:5]}")
    hits = mechanism_hits(files)
    if hits:
        raise ReleaseError(f"{label} ships the fault-injection/testkit mechanism: {hits[:5]}")


def wheel_files(wheel: Path) -> dict[str, bytes]:
    try:
        with zipfile.ZipFile(wheel) as archive:
            return {
                info.filename: archive.read(info)
                for info in archive.infolist()
                if not info.is_dir()
            }
    except (OSError, zipfile.BadZipFile) as exc:
        raise ReleaseError(f"cannot read wheel {wheel}: {exc}") from exc


def sdist_files(sdist: Path) -> dict[str, bytes]:
    import tarfile

    try:
        with tarfile.open(sdist) as archive:
            files: dict[str, bytes] = {}
            for member in archive.getmembers():
                if not member.isfile():
                    continue
                handle = archive.extractfile(member)
                if handle is None:
                    raise ReleaseError(f"cannot read sdist member {member.name}")
                files[member.name] = handle.read()
            return files
    except (OSError, tarfile.TarError) as exc:
        raise ReleaseError(f"cannot read sdist {sdist}: {exc}") from exc


def source_from_wheel(files: Mapping[str, bytes]) -> dict[str, bytes]:
    """The package payload members of a wheel, keyed relative to `src/`."""
    out: dict[str, bytes] = {}
    for name, data in files.items():
        parts = PurePosixPath(name).parts
        if not parts or parts[0] != "conventiondrift":
            continue
        if "__pycache__" in parts or name.endswith((".pyc", ".pyo")):
            continue
        out[name] = data
    return out


def source_from_sdist(files: Mapping[str, bytes]) -> dict[str, bytes]:
    """The `.../src/conventiondrift/...` payload of an sdist, keyed relative to `src/`."""
    out: dict[str, bytes] = {}
    for name, data in files.items():
        if "/src/" not in name:
            continue
        rel = name.split("/src/", 1)[1]
        parts = PurePosixPath(rel).parts
        if not parts or parts[0] != "conventiondrift":
            continue
        if "__pycache__" in parts or rel.endswith((".pyc", ".pyo")):
            continue
        out[rel] = data
    return out


def source_from_action(files: Mapping[str, bytes]) -> dict[str, bytes]:
    """The Action archive's `src/` payload, keyed relative to `src/`."""
    out: dict[str, bytes] = {}
    for name, data in files.items():
        if not name.startswith("src/"):
            continue
        rel = name[len("src/") :]
        parts = PurePosixPath(rel).parts
        if "__pycache__" in parts or rel.endswith((".pyc", ".pyo")):
            continue
        out[rel] = data
    return out


def compare_source_trees(
    label: str, expected: Mapping[str, bytes], actual: Mapping[str, bytes]
) -> str:
    """Prove an artifact's src payload equals the expected tree; return its hash."""
    expected_hash = tree_hash(expected)
    actual_hash = tree_hash(actual)
    if expected_hash == actual_hash:
        return expected_hash
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    differing = sorted(
        name for name in set(expected) & set(actual) if expected[name] != actual[name]
    )
    raise ReleaseError(
        f"{label} src payload does not match the checkout: expected {expected_hash}, "
        f"got {actual_hash}; missing={missing[:5]}, extra={extra[:5]}, differing={differing[:5]}"
    )


def verify_artifacts(
    wheel: Path,
    sdist: Path,
    action_archive: Path,
    expected_source: Mapping[str, bytes],
    expected_action: Mapping[str, bytes],
) -> str:
    """Run packaging/source-match checks on built artifacts; return their src hash."""
    w_files = wheel_files(wheel)
    s_files = sdist_files(sdist)
    a_files = wheel_files(action_archive)

    if len(w_files) <= 20 or "conventiondrift/__init__.py" not in w_files:
        raise ReleaseError(f"wheel {wheel.name} does not carry the product (non-vacuity)")
    if len(s_files) <= 20 or not any(
        name.endswith("/src/conventiondrift/__init__.py") for name in s_files
    ):
        raise ReleaseError(f"sdist {sdist.name} does not carry the product (non-vacuity)")
    if (
        "action.yml" not in a_files
        or "entry/cd_action.py" not in a_files
        or "src/conventiondrift/__init__.py" not in a_files
    ):
        raise ReleaseError(f"Action archive {action_archive.name} misses Action entries")

    for label, files in (
        ("wheel", w_files),
        ("sdist", s_files),
        ("Action archive", a_files),
    ):
        check_packaging(label, files)

    source_hash = tree_hash(expected_source)
    compare_source_trees("wheel", expected_source, source_from_wheel(w_files))
    compare_source_trees("sdist", expected_source, source_from_sdist(s_files))
    compare_source_trees("Action archive", expected_source, source_from_action(a_files))

    if set(a_files) != set(expected_action) or any(
        a_files[name] != expected_action[name] for name in expected_action
    ):
        missing = sorted(set(expected_action) - set(a_files))
        extra = sorted(set(a_files) - set(expected_action))
        differing = sorted(
            name
            for name in set(expected_action) & set(a_files)
            if expected_action[name] != a_files[name]
        )
        raise ReleaseError(
            "Action archive tree differs from the checkout: "
            f"missing={missing[:5]}, extra={extra[:5]}, differing={differing[:5]}"
        )
    return source_hash


def _build_env() -> dict[str, str]:
    env = {
        key: value for key, value in os.environ.items() if not key.startswith(("PIP_", "PYTHON"))
    }
    env.update({"PIP_NO_INDEX": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1"})
    return env


def _copy_project(root: Path, project: Path) -> None:
    def ignore(_directory: str, names: list[str]) -> set[str]:
        return {
            name
            for name in names
            if name in COPY_IGNORE or name.endswith((".egg-info", ".pyc", ".pyo"))
        }

    shutil.copytree(root, project, ignore=ignore)


def _run(argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], what: str) -> None:
    completed = subprocess.run(
        list(argv),
        cwd=cwd,
        env=dict(env),
        capture_output=True,
        text=True,
        timeout=BUILD_TIMEOUT_S,
        check=False,
    )
    if completed.returncode != 0:
        raise ReleaseError(f"offline {what} failed:\n{completed.stdout}\n{completed.stderr}")


def write_action_archive(root: Path, version: str, destination: Path) -> Path:
    """Write a deterministic zip of the tagged Action tree."""
    path = destination / f"conventiondrift-action-{version}.zip"
    files = action_tree(root)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for rel in sorted(files):
            info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            mode = 0o755 if (root / rel).stat().st_mode & 0o111 else 0o644
            info.external_attr = (0o100000 | mode) << 16
            archive.writestr(info, files[rel])
    return path


def build_release(
    root: Path = REPO_ROOT,
    out: Path = Path("dist"),
    *,
    tag: str | None = None,
    commit: str | None = None,
    repository: str | None = None,
) -> dict[str, object]:
    """Build release artifacts from a temp copy, verify them and write the manifest and sums."""
    root = root.resolve()
    out = out.resolve()
    version = read_version(root)
    if tag is not None:
        check_tag(root, tag)
    if out.exists():
        if not out.is_dir():
            raise ReleaseError(f"output path is not a directory: {out}")
        if any(out.iterdir()):
            raise ReleaseError(f"output directory is not empty: {out}")

    expected_source = source_tree(root)
    expected_action = action_tree(root)
    with tempfile.TemporaryDirectory(prefix="cd-release-") as tmp:
        tmp_path = Path(tmp)
        project = tmp_path / "project"
        _copy_project(root, project)
        build_dir = tmp_path / "build-dist"
        build_dir.mkdir()
        env = _build_env()
        _run(
            [
                sys.executable,
                "-m",
                "pip",
                "wheel",
                "--no-deps",
                "--no-build-isolation",
                "--no-index",
                "--wheel-dir",
                str(build_dir),
                str(project),
            ],
            cwd=tmp_path,
            env=env,
            what="wheel build",
        )
        _run(
            [
                sys.executable,
                "-m",
                "build",
                "--sdist",
                "--no-isolation",
                "--outdir",
                str(build_dir),
                str(project),
            ],
            cwd=tmp_path,
            env=env,
            what="sdist build",
        )
        wheels = sorted(build_dir.glob("conventiondrift-*.whl"))
        sdists = sorted(build_dir.glob("conventiondrift-*.tar.gz"))
        if len(wheels) != 1 or len(sdists) != 1:
            raise ReleaseError(
                f"expected one wheel and one sdist from the build, got {wheels!r} and {sdists!r}"
            )
        wheel_built, sdist_built = wheels[0], sdists[0]
        if wheel_built.name != f"conventiondrift-{version}-py3-none-any.whl":
            raise ReleaseError(f"unexpected wheel name: {wheel_built.name}")
        if sdist_built.name != f"conventiondrift-{version}.tar.gz":
            raise ReleaseError(f"unexpected sdist name: {sdist_built.name}")
        action_built = write_action_archive(root, version, build_dir)

        out.mkdir(parents=True, exist_ok=True)
        wheel = out / wheel_built.name
        sdist = out / sdist_built.name
        action = out / action_built.name
        shutil.copy2(wheel_built, wheel)
        shutil.copy2(sdist_built, sdist)
        shutil.copy2(action_built, action)

    source_hash = verify_artifacts(wheel, sdist, action, expected_source, expected_action)
    artifacts: list[dict[str, object]] = []
    for kind, path in (("wheel", wheel), ("sdist", sdist), ("action", action)):
        artifacts.append(
            {
                "name": path.name,
                "kind": kind,
                "sha256": sha256_file(path),
                "size": path.stat().st_size,
                "source_tree_sha256": source_hash,
            }
        )
    manifest: dict[str, object] = {
        "schema": MANIFEST_SCHEMA,
        "version": version,
        "tag": tag,
        "commit": commit,
        "repository": repository,
        "source_tree_sha256": source_hash,
        "artifacts": artifacts,
        "packaging_checks": {
            "source_hash_match": True,
            "tests_code_absent": True,
            "testkit_and_fault_seam_absent": True,
        },
    }
    manifest_path = out / "release-manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    sums = sorted((wheel, sdist, action, manifest_path), key=lambda p: p.name)
    lines = [f"{sha256_file(path)}  {path.name}\n" for path in sums]
    (out / "SHA256SUMS").write_text("".join(lines), encoding="utf-8")
    return manifest


def _print_build_summary(manifest: Mapping[str, object], out: Path) -> None:
    print(
        f"release-build: {manifest['tag'] or manifest['version']} "
        f"source={manifest['source_tree_sha256']} -> {out}"
    )
    artifacts = manifest["artifacts"]
    if isinstance(artifacts, list):
        for item in artifacts:
            if isinstance(item, dict):
                print(f"  {item['name']} sha256={item['sha256']} size={item['size']}")
    print("  SHA256SUMS release-manifest.json")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check-tag", help="verify a tag matches the package version")
    check.add_argument("--root", type=Path, default=REPO_ROOT)
    check.add_argument("--tag", required=True)
    build = sub.add_parser("build", help="build and verify the release artifacts")
    build.add_argument("--root", type=Path, default=REPO_ROOT)
    build.add_argument("--out", type=Path, default=Path("dist"))
    build.add_argument("--tag", default=None)
    build.add_argument("--commit", default=None)
    build.add_argument("--repository", default=None)
    args = parser.parse_args(argv)
    try:
        if args.command == "check-tag":
            version = check_tag(args.root.resolve(), args.tag)
            print(f"release-tag: {args.tag} matches version {version}")
            return 0
        if args.command == "build":
            out = args.out
            if not out.is_absolute():
                out = Path.cwd() / out
            manifest = build_release(
                args.root,
                out,
                tag=args.tag,
                commit=args.commit,
                repository=args.repository,
            )
            _print_build_summary(manifest, out.resolve())
            return 0
        parser.error(f"unknown command {args.command!r}")
    except ReleaseError as exc:
        print(f"release-build: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
