"""S1: read_base returns the base material, and the phase gate comes only from base data."""

from __future__ import annotations

from conventiondrift.checkers import registry
from conventiondrift.core import BasePhaseDone
from conventiondrift.discover import Discovery
from conventiondrift.pipeline.sides import BaseSide, read_base

SHA = "a" * 40
FILES = {
    "AGENTS.md": b"# Rules\n\nUse requests for HTTP calls.\n",
    "src/app.py": b"import requests\n",
}


class FakeGit:
    """A tiny TreeReader over a dict (a fixture builder, not a whole-seam double)."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self._files = files

    def tree(self, sha: str) -> list[tuple[str, str, int | None, str]]:
        return [("100644", f"oid:{path}", len(data), path) for path, data in self._files.items()]

    def blob(self, oid: str, max_bytes: int) -> bytes:
        path = oid.split(":", 1)[1]
        return self._files[path][:max_bytes]


def test_read_base_returns_the_base_material_with_a_base_only_phase_gate() -> None:
    side = read_base(git=FakeGit(FILES), sha=SHA, checkers=registry(), repo_root="/repo")
    assert isinstance(side, BaseSide)
    assert isinstance(side.phase, BasePhaseDone)
    assert side.phase.base_config_known is False  # no config in this fixture
    assert isinstance(side.discovery, Discovery)
    assert [f.path for f in side.discovery.instruction_files] == ["AGENTS.md"]
    assert side.analysis.files_parsed == 1
