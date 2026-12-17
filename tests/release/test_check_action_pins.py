"""Unit tests for scripts/ci/check_action_pins.py (AC-N3.11 pin lint).

CON-63 found the pin lint matched only `uses:` at the start of a line and
missed the standard workflow-step form `- uses: owner/action@v1`, letting the
action-pin demo pass pin-lint. These tests load the script against a temp repo
and pin both the sequence-item form and the existing direct form.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Protocol, cast

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "ci" / "check_action_pins.py"
_spec = importlib.util.spec_from_file_location("check_action_pins", SCRIPT)
assert _spec is not None and _spec.loader is not None
_module = importlib.util.module_from_spec(_spec)
sys.modules["check_action_pins"] = _module
_spec.loader.exec_module(_module)

SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"


class _PinsModule(Protocol):
    REPO: Path

    def check_file(self, path: Path) -> list[str]: ...

    def iter_workflow_files(self) -> list[Path]: ...

    def main(self) -> int: ...


cp: _PinsModule = cast(_PinsModule, _module)


def _workflow(tmp_path: Path, body: str) -> Path:
    workflow = tmp_path / ".github" / "workflows" / "demo.yml"
    workflow.parent.mkdir(parents=True, exist_ok=True)
    workflow.write_text(
        "name: demo\non:\n  workflow_dispatch:\n"
        "permissions:\n  contents: read\n"
        "jobs:\n  demo:\n    runs-on: ubuntu-latest\n    steps:\n" + body,
        encoding="utf-8",
    )
    return workflow


def test_sequence_item_unpinned_action_fails(tmp_path: Path) -> None:
    workflow = _workflow(tmp_path, "      - uses: actions/checkout@v4\n")
    cp.REPO = tmp_path
    errors = cp.check_file(workflow)
    assert len(errors) == 1
    assert "not pinned to a 40-character commit SHA" in errors[0]
    assert "v4" in errors[0]


def test_sequence_item_pinned_action_with_comment_passes(tmp_path: Path) -> None:
    workflow = _workflow(tmp_path, f"      - uses: actions/checkout@{SHA} # v7.0.1\n")
    cp.REPO = tmp_path
    assert cp.check_file(workflow) == []


def test_sequence_item_pinned_without_version_comment_fails(tmp_path: Path) -> None:
    workflow = _workflow(tmp_path, f"      - uses: actions/checkout@{SHA}\n")
    cp.REPO = tmp_path
    errors = cp.check_file(workflow)
    assert len(errors) == 1 and "missing a version comment" in errors[0]


def test_direct_and_sequence_uses_are_both_linted(tmp_path: Path) -> None:
    workflow = _workflow(
        tmp_path,
        f"      - uses: actions/checkout@v4\n      - uses: actions/setup-python@{SHA} # v7.1.0\n",
    )
    cp.REPO = tmp_path
    errors = cp.check_file(workflow)
    assert len(errors) == 1 and "actions/checkout" in errors[0]


def test_local_action_docker_digest_and_forbidden_trigger(tmp_path: Path) -> None:
    local = _workflow(tmp_path, "      - uses: ./local\n")
    cp.REPO = tmp_path
    assert cp.check_file(local) == []
    docker_bad = _workflow(tmp_path, "      - uses: docker://alpine:3.19\n")
    errors = cp.check_file(docker_bad)
    assert len(errors) == 1 and "sha256 digest" in errors[0]
    docker_ok = _workflow(tmp_path, "      - uses: docker://alpine@sha256:" + "a" * 64 + "\n")
    assert cp.check_file(docker_ok) == []
    # A trigger key itself is caught wherever it appears outside comments.
    triggers = tmp_path / ".github" / "workflows" / "trigger.yml"
    triggers.write_text("name: x\non:\n  pull_request_target:\n", encoding="utf-8")
    errors = cp.check_file(triggers)
    assert any("pull_request_target" in err for err in errors)


def test_quoted_block_uses_keys_are_linted(tmp_path: Path) -> None:
    body = (
        "      - 'uses': actions/checkout@v4\n"
        f'      - "uses": actions/setup-python@{SHA} # v7.0.1\n'
    )
    workflow = _workflow(tmp_path, body)
    cp.REPO = tmp_path
    errors = cp.check_file(workflow)
    assert len(errors) == 1 and "actions/checkout" in errors[0]
    assert "not pinned" in errors[0]


def test_flow_mapping_unpinned_uses_fails(tmp_path: Path) -> None:
    workflow = _workflow(tmp_path, "      - {uses: actions/checkout@v4, with: {fetch-depth: 0}}\n")
    cp.REPO = tmp_path
    errors = cp.check_file(workflow)
    assert len(errors) == 1
    assert "not pinned to a 40-character commit SHA" in errors[0]
    quoted = _workflow(tmp_path, "      - {'uses': actions/checkout@v4}\n")
    errors = cp.check_file(quoted)
    assert len(errors) == 1 and "actions/checkout" in errors[0]


def test_flow_mapping_pinned_requires_same_line_comment(tmp_path: Path) -> None:
    pinned = _workflow(tmp_path, f'      - {{"uses": "actions/checkout@{SHA}"}} # v7.0.1\n')
    cp.REPO = tmp_path
    assert cp.check_file(pinned) == []
    missing_comment = _workflow(tmp_path, f"      - {{uses: actions/checkout@{SHA}}}\n")
    errors = cp.check_file(missing_comment)
    assert len(errors) == 1 and "missing a version comment" in errors[0]
