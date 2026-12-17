#!/usr/bin/env python3
"""Static lint: every third-party uses: is pinned to a 40-char SHA plus a version comment.

Also fails if a workflow uses pull_request_target or workflow_run (R5.2, AC-N3.5).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")
IMAGE_RE = re.compile(
    r"^(?P<indent>\s*)image:\s*[\'\"]?(?P<value>[^\'\"\s#]+)[\'\"]?\s*(?P<comment>#.*)?\s*$"
)
BLOCK_USES_RE = re.compile(
    r"^\s*(?:-\s*)?(?:(?P<key_quote>['\"])uses(?P=key_quote)|uses)\s*:\s*(?P<rest>.*)$"
)
FLOW_USES_RE = re.compile(
    r"[{,]\s*(?:(?P<key_quote>['\"])uses(?P=key_quote)|uses)\s*:\s*(?P<rest>[^}\],]*)"
)
BANNED_TRIGGERS = ("pull_request_target", "workflow_run")


def iter_workflow_files() -> list[Path]:
    files = sorted((REPO / ".github" / "workflows").glob("*.yml"))
    files += sorted((REPO / ".github" / "workflows").glob("*.yaml"))
    action = REPO / "action.yml"
    if action.is_file():
        files.append(action)
    action2 = REPO / "action.yaml"
    if action2.is_file():
        files.append(action2)
    return files


def is_local(value: str) -> bool:
    return value.startswith("./") or value.startswith(".\\")


def is_docker(value: str) -> bool:
    return value.startswith("docker://")


def check_uses(path: Path, line_no: int, value: str, comment: str | None) -> list[str]:
    errors: list[str] = []
    loc = f"{path.relative_to(REPO)}:{line_no}"
    if is_local(value):
        return errors
    if is_docker(value):
        if "@sha256:" not in value:
            errors.append(f"{loc}: docker uses: must be pinned to a sha256 digest: {value}")
        return errors
    if "@" not in value:
        errors.append(f"{loc}: uses: is unpinned (no ref): {value}")
        return errors
    action, ref = value.rsplit("@", 1)
    if not SHA_RE.fullmatch(ref):
        errors.append(
            f"{loc}: uses: {action} is not pinned to a 40-character commit SHA (got {ref!r})"
        )
        return errors
    if not comment or not comment.strip().lstrip("#").strip():
        errors.append(f"{loc}: uses: {action}@{ref} is missing a version comment on the same line")
    return errors


def split_yaml_comment(raw: str) -> tuple[str, str | None]:
    """Split a YAML line into code and trailing comment, ignoring quoted ``#``."""
    quote: str | None = None
    escaped = False
    for index, ch in enumerate(raw):
        if quote == '"':
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if quote == "'":
            if ch == "'":
                quote = None
            continue
        if ch in {"'", '"'}:
            quote = ch
        elif ch == "#" and (index == 0 or raw[index - 1].isspace()):
            return raw[:index], raw[index:]
    return raw, None


def parse_uses_value(rest: str) -> str:
    """Extract the action reference from the text after a ``uses:`` key."""
    value = rest.strip()
    if not value:
        return ""
    if value[0] in {"'", '"'}:
        quote = value[0]
        end = value.find(quote, 1)
        return value[1:end] if end != -1 else value[1:]
    match = re.match(r"[^\s,}\]]+", value)
    return match.group(0) if match else ""


def iter_uses(raw: str) -> list[tuple[str, str | None]]:
    """Yield ``(value, comment)`` for block, sequence and flow-mapping uses keys."""
    code, comment = split_yaml_comment(raw)
    entries: list[tuple[str, str | None]] = []
    block = BLOCK_USES_RE.match(code)
    if block:
        entries.append((parse_uses_value(block.group("rest")), comment))
    for match in FLOW_USES_RE.finditer(code):
        entries.append((parse_uses_value(match.group("rest")), comment))
    return entries


def check_image(path: Path, line_no: int, value: str) -> list[str]:
    """Require container images to be pinned by sha256 digest."""
    loc = f"{path.relative_to(REPO)}:{line_no}"
    if "@sha256:" in value:
        digest = value.rsplit("@sha256:", 1)[1]
        if re.fullmatch(r"[0-9a-fA-F]{64}", digest):
            return []
        return [f"{loc}: container image digest is not a 64-char sha256: {value}"]
    return [f"{loc}: container image is not pinned by sha256 digest: {value}"]


def check_file(path: Path) -> list[str]:
    errors: list[str] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    for i, raw in enumerate(lines, start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        for banned in BANNED_TRIGGERS:
            # Word-ish match so we catch keys and values.
            if re.search(rf"(^|[^\w]){banned}([^\w]|$)", stripped):
                errors.append(
                    f"{path.relative_to(REPO)}:{i}: forbidden {banned!r} (R5.2 / AC-N3.5)"
                )
        for value, comment in iter_uses(raw):
            errors.extend(check_uses(path, i, value, comment))
        img = IMAGE_RE.match(raw)
        if img:
            errors.extend(check_image(path, i, img.group("value")))
    return errors


def main() -> int:
    files = iter_workflow_files()
    if not files:
        print("no workflow files found", file=sys.stderr)
        return 1
    errors: list[str] = []
    for path in files:
        errors.extend(check_file(path))
    if errors:
        print("pin lint failed:", file=sys.stderr)
        for err in errors:
            print(err, file=sys.stderr)
        return 1
    print(f"ok: {len(files)} file(s) have SHA-pinned uses: and no forbidden triggers")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
