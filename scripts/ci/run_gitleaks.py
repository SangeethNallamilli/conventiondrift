#!/usr/bin/env python3
"""Download a checksum-pinned gitleaks release and scan the repository.

CON-95: the fast-stage budget excludes tool downloads, so the workflow runs the
download and the scan as separate steps: ``--download-only DIR`` writes the verified
binary to ``DIR/gitleaks`` and ``--binary PATH`` runs an already downloaded binary.
With no arguments the script still downloads into a temporary directory and scans, which
keeps local use unchanged. The download has a total deadline so a stalled or slow
release fetch fails cleanly instead of hanging a fast-stage job.
"""

from __future__ import annotations

import argparse
import hashlib
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
VERSION = "8.30.1"
URL = (
    f"https://github.com/gitleaks/gitleaks/releases/download/v{VERSION}/"
    f"gitleaks_{VERSION}_linux_x64.tar.gz"
)
SHA256 = "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
DOWNLOAD_DEADLINE_SECONDS = 120


def download(url: str, dest: Path) -> None:
    print(f"downloading {url}", file=sys.stderr)
    deadline = time.monotonic() + DOWNLOAD_DEADLINE_SECONDS
    with urllib.request.urlopen(url, timeout=60) as resp, dest.open("wb") as out:
        while True:
            if time.monotonic() > deadline:
                raise TimeoutError(
                    f"download exceeded {DOWNLOAD_DEADLINE_SECONDS} s deadline: {url}"
                )
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            out.write(chunk)


def download_binary(dest_dir: Path) -> Path:
    """Download, verify and extract gitleaks into ``dest_dir``; return the binary path."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="gitleaks-dl-") as tmp:
        archive = Path(tmp) / "gitleaks.tar.gz"
        download(URL, archive)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        if digest != SHA256:
            raise ValueError(f"gitleaks sha256 mismatch: expected {SHA256}, got {digest}")
        with tarfile.open(archive, "r:gz") as tf:
            # PEP 706 data filter only; no unfiltered fallback (requires Python 3.12+).
            tf.extractall(dest_dir, filter="data")
    binary = dest_dir / "gitleaks"
    if not binary.is_file():
        raise FileNotFoundError("gitleaks binary missing from the archive")
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
    return binary


def scan(binary: Path) -> int:
    if not binary.is_file():
        print(f"gitleaks binary missing: {binary}", file=sys.stderr)
        return 2
    proc = subprocess.run(
        [str(binary), "detect", "--source", str(REPO), "--verbose", "--redact"],
        check=False,
    )
    return proc.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--download-only",
        type=Path,
        metavar="DIR",
        help="download and verify gitleaks into DIR without scanning",
    )
    mode.add_argument(
        "--binary",
        type=Path,
        help="run an already downloaded gitleaks binary without network access",
    )
    args = parser.parse_args(argv)
    if args.binary is not None:
        return scan(args.binary)
    if args.download_only is not None:
        try:
            binary = download_binary(args.download_only)
        except (OSError, ValueError, tarfile.TarError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        print(f"downloaded checksum-verified gitleaks to {binary}", file=sys.stderr)
        return 0
    with tempfile.TemporaryDirectory(prefix="gitleaks-") as tmp:
        try:
            binary = download_binary(Path(tmp))
        except (OSError, ValueError, tarfile.TarError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        return scan(binary)


if __name__ == "__main__":
    raise SystemExit(main())
