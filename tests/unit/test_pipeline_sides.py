"""S1: read_base returns the base material, and the phase gate comes only from base data."""

from __future__ import annotations

import pytest

from conventiondrift.checkers import registry
from conventiondrift.core import BasePhaseDone
from conventiondrift.discover import Discovery
from conventiondrift.model import Policy
from conventiondrift.pipeline.sides import BaseSide, read_base, read_head
from conventiondrift.policy import Inputs
from conventiondrift.rules.mapping import RuleExtractor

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


def test_read_base_analyses_the_merge_base_but_reads_policy_from_the_tip() -> None:
    """SC-2.39: before counts/rules from the merge base, gated policy from the base tip."""
    merge_sha = "c" * 40
    tip_sha = "d" * 40
    merge_files = {
        "AGENTS.md": b"# Rules\n\nUse requests for HTTP calls.\n",
        "src/app.py": b'import requests\nrequests.get("http://x")\n',
    }
    tip_files = {
        "AGENTS.md": b"# Rules at the tip\n\nUse requests for HTTP calls.\n",
        ".conventiondrift.yml": b"version: 1\nfail-on: new-stale\n",
        "src/app.py": b"import urllib.request\n",
    }

    class TwoTreeGit(FakeGit):
        def __init__(self) -> None:
            super().__init__({})
            self.trees = {merge_sha: merge_files, tip_sha: tip_files}

        def tree(self, sha: str) -> list[tuple[str, str, int | None, str]]:
            return [
                ("100644", f"{sha}:{path}", len(data), path)
                for path, data in self.trees[sha].items()
            ]

        def blob(self, oid: str, max_bytes: int) -> bytes:
            sha, path = oid.split(":", 1)
            return self.trees[sha][path][:max_bytes]

    side = read_base(
        git=TwoTreeGit(),
        sha=merge_sha,
        policy_sha=tip_sha,
        checkers=registry(),
        repo_root="/repo",
    )

    assert side.sha == merge_sha
    assert side.config is not None and side.config.fail_on == "new-stale"
    assert side.phase.base_config_known is True  # the tip's config closes the gate
    assert side.policy_instruction_files["AGENTS.md"] == tip_files["AGENTS.md"]
    assert side.discovery.instruction_files[0].data == merge_files["AGENTS.md"]
    assert side.analysis.files_parsed == 1
    assert side.analysis.sites("http-client")[0].option == "requests"


def _run(base_cfg: bytes, head_cfg: bytes | None, fail_on: str | None) -> Policy:
    from conventiondrift.policy import Inputs
    from conventiondrift.rules.mapping import RuleExtractor

    rules = b"# Rules\n\nUse requests for HTTP calls.\n"
    base_files = {"AGENTS.md": rules, ".conventiondrift.yml": base_cfg}
    head_files = {
        "AGENTS.md": rules,
        ".conventiondrift.yml": head_cfg or b"version: 1\nfail-on: none\n",
    }
    base = read_base(git=FakeGit(base_files), sha=SHA, checkers=registry(), repo_root="/repo")
    return read_head(
        git=FakeGit(head_files),
        sha=SHA,
        mode="compare",
        inputs=Inputs(fail_on=fail_on),
        checkers=registry(),
        extractor=RuleExtractor(),
        base=base,
        repo_root="/repo",
    ).policy


def test_a_gated_compare_takes_source_from_the_base_config() -> None:
    policy = _run(b"version: 1\nfail-on: new-stale\n", b"version: 1\nfail-on: none\n", None)
    assert (policy.source, policy.effective_fail_on, policy.gated) == ("base", "new-stale", True)


def test_an_ungated_compare_reports_head_as_the_source() -> None:
    policy = _run(b"version: 1\nfail-on: none\n", b"version: 1\nfail-on: any-stale\n", None)
    assert (policy.source, policy.effective_fail_on, policy.gated) == ("head", "none", False)


def test_build_policy_is_called_once_per_run_and_compare_passes_the_base(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from conventiondrift.pipeline import sides as module
    from conventiondrift.policy import Inputs, Mode, PolicySide
    from conventiondrift.policy import build_policy as real
    from conventiondrift.rules.mapping import RuleExtractor

    calls: list[object] = []

    def counting(
        mode: Mode, inputs: Inputs, *, head: PolicySide, base: PolicySide | None = None
    ) -> Policy:
        calls.append(base)
        return real(mode, inputs, head=head, base=base)

    monkeypatch.setattr(module, "build_policy", counting)
    rules = b"# r\n"
    files = {"AGENTS.md": rules}
    base = read_base(git=FakeGit(files), sha=SHA, checkers=registry(), repo_root="/repo")
    modes: tuple[tuple[Mode, bool], ...] = (("compare", True), ("head-only", False))
    for mode, expect_base in modes:
        calls.clear()
        read_head(
            git=FakeGit(files),
            sha=SHA,
            mode=mode,
            inputs=Inputs(),
            checkers=registry(),
            extractor=RuleExtractor(),
            base=base,
            repo_root="/repo",
        )
        assert len(calls) == 1, mode
        assert (calls[0] is not None) is expect_base, mode


def test_an_unchanged_compare_reuses_the_base_analysis_object() -> None:
    from conventiondrift.policy import Inputs
    from conventiondrift.rules.mapping import RuleExtractor

    class SameGit(FakeGit):
        def changed_files(self, base_sha: str, head_sha: str) -> list[object]:
            return []

    files = {"AGENTS.md": b"# r\n", "src/app.py": b"import requests\n"}
    base = read_base(git=FakeGit(files), sha=SHA, checkers=registry(), repo_root="/repo")
    head = read_head(
        git=SameGit(files),
        sha=SHA,
        mode="compare",
        inputs=Inputs(),
        checkers=registry(),
        extractor=RuleExtractor(),
        base=base,
        repo_root="/repo",
    )
    assert head.analysis is base.analysis


def test_print_in_a_script_path_is_not_a_logging_site() -> None:
    """I-6 B2: `script-paths` says where `print` is allowed, so a script's print is not a site."""
    files = {
        "AGENTS.md": b"# Rules\n\nUse logging.\n",
        ".conventiondrift.yml": b"version: 1\nfail-on: none\n",
        "src/app.py": b'print("x")\n',
        "scripts/tool.py": b'print("allowed in a script")\n',
    }
    base = read_base(git=FakeGit(files), sha=SHA, checkers=registry(), repo_root="/repo")
    head = read_head(
        git=FakeGit(files),
        sha=SHA,
        mode="head-only",
        inputs=Inputs(),
        checkers=registry(),
        extractor=RuleExtractor(),
        base=None,
        repo_root="/repo",
    )
    files_with_sites = {site.file for site in head.analysis.sites("logging")}
    assert "src/app.py" in files_with_sites
    assert "scripts/tool.py" not in files_with_sites
    assert base.analysis.files_parsed == 2  # both files were still analysed


def test_a_disabled_checker_does_not_run() -> None:
    """I-6: `checkers.logging.enabled: false` must keep the logging checker out entirely."""
    files = {
        "AGENTS.md": b"# Rules\n\nUse logging.\n",
        ".conventiondrift.yml": (
            b"version: 1\nfail-on: none\ncheckers:\n  logging:\n    enabled: false\n"
        ),
        "src/app.py": b'print("x")\n',
    }
    head = read_head(
        git=FakeGit(files),
        sha=SHA,
        mode="head-only",
        inputs=Inputs(),
        checkers=registry(),
        extractor=RuleExtractor(),
        base=None,
        repo_root="/repo",
    )
    assert "logging" not in head.analysis.checker_ids()
    assert head.analysis.sites("logging") == ()


def test_a_reader_without_changed_files_keeps_the_head_analysis() -> None:
    """Reuse must be proven; an unprovable comparison keeps the fresh head analysis."""
    files = {"AGENTS.md": b"# r\n", "src/app.py": b"import requests\n"}
    base = read_base(git=FakeGit(files), sha=SHA, checkers=registry(), repo_root="/repo")

    class Blind(FakeGit):
        """No changed_files attribute at all, like a reader that cannot report paths."""

        changed_files = None

    head = read_head(
        git=Blind(files),
        sha=SHA,
        mode="compare",
        inputs=Inputs(),
        checkers=registry(),
        extractor=RuleExtractor(),
        base=base,
        repo_root="/repo",
    )
    assert head.analysis is not base.analysis


def test_an_input_exclude_keeps_that_file_out_of_the_analysis() -> None:
    """INPUT_EXCLUDE reaches the policy AND C4: an excluded file's sites never count."""
    files = {
        "AGENTS.md": b"# Rules\n\nUse requests for HTTP calls.\n",
        ".conventiondrift.yml": b"version: 1\nfail-on: none\n",
        "src/app.py": b'import requests\nrequests.get("http://x")\n',
        "src/legacy/old.py": b'import urllib.request\nurllib.request.urlopen("http://x")\n',
    }
    inputs = Inputs(exclude=("src/legacy/**",))
    head = read_head(
        git=FakeGit(files),
        sha=SHA,
        mode="head-only",
        inputs=inputs,
        checkers=registry(),
        extractor=RuleExtractor(),
        base=None,
        repo_root="/repo",
    )
    assert {f.path for f in head.discovery.py_files} == {"src/app.py"}
    assert head.analysis.sites("http-client") and all(
        site.file == "src/app.py" for site in head.analysis.sites("http-client")
    )
    assert "src/legacy/**" in head.policy.excludes


def test_the_scope_inputs_reach_the_discovery_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """`paths`, user excludes and the size limit are passed to C4, not silently dropped.

    C4's own semantics for `paths` are tested with C4; this pins the wiring between the inputs
    and the walk, which is where the policy used to say one thing and the discovery another.
    """
    from conventiondrift.discover import discover_tree as real

    calls: list[dict[str, object]] = []

    def spy(*args: object, **kwargs: object) -> object:
        calls.append(dict(kwargs))
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("conventiondrift.pipeline.sides.discover_tree", spy)
    files = {
        "AGENTS.md": b"# Rules\n\nUse requests for HTTP calls.\n",
        ".conventiondrift.yml": b"version: 1\nfail-on: none\n",
        "src/app.py": b"import requests\n",
        "docs/tool.py": b"import requests\n",
    }
    read_head(
        git=FakeGit(files),
        sha=SHA,
        mode="head-only",
        inputs=Inputs(paths=("src/app.py",), exclude=("docs/**",)),
        checkers=registry(),
        extractor=RuleExtractor(),
        base=None,
        repo_root="/repo",
    )
    assert calls, "discovery was never called"
    assert calls[0]["paths"] == ("src/app.py",)
    assert "docs/**" in calls[0]["excludes"]  # type: ignore[operator]
    assert calls[0]["max_file_bytes"] is not None


def test_policy_is_still_built_once_when_the_scope_inputs_are_set() -> None:
    """The re-walk must not turn into a second build_policy on an unchanged scope."""
    files = {
        "AGENTS.md": b"# r\n",
        ".conventiondrift.yml": b"version: 1\nfail-on: none\n",
        "src/app.py": b"import requests\n",
    }
    head = read_head(
        git=FakeGit(files),
        sha=SHA,
        mode="head-only",
        inputs=Inputs(exclude=("docs/**",)),
        checkers=registry(),
        extractor=RuleExtractor(),
        base=None,
        repo_root="/repo",
    )
    assert head.policy.excludes
    assert "docs/**" in head.policy.excludes


def test_the_scope_re_walks_once_when_the_policy_composes_more(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Defence in depth: if the built policy widens the scope, C4 re-walks exactly once.

    The current composition makes ``scope_for`` and ``Policy.excludes`` equal, so this branch is
    unreachable today; the test drives it through the seam so a future composition change cannot
    silently leave the walk on the old scope.
    """
    from dataclasses import replace

    from conventiondrift.discover import discover_tree as real
    from conventiondrift.policy import build_policy as real_build

    calls: list[dict[str, object]] = []

    def spy(*args: object, **kwargs: object) -> object:
        calls.append(dict(kwargs))
        return real(*args, **kwargs)  # type: ignore[arg-type]

    def widening(*args: object, **kwargs: object) -> object:
        policy = real_build(*args, **kwargs)  # type: ignore[arg-type]
        return replace(policy, excludes=(*policy.excludes, "extra/**"))

    monkeypatch.setattr("conventiondrift.pipeline.sides.discover_tree", spy)
    monkeypatch.setattr("conventiondrift.pipeline.sides.build_policy", widening)
    files = {"AGENTS.md": b"# r\n", ".conventiondrift.yml": b"version: 1\nfail-on: none\n"}
    head = read_head(
        git=FakeGit(files),
        sha=SHA,
        mode="head-only",
        inputs=Inputs(),
        checkers=registry(),
        extractor=RuleExtractor(),
        base=None,
        repo_root="/repo",
    )
    assert len(calls) == 2  # the provisional walk, then one re-walk with the policy's scope
    assert "extra/**" in calls[1]["excludes"]  # type: ignore[operator]
    assert "extra/**" in head.policy.excludes


def test_partial_compare_reanalyzes_only_changed_head_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Compare mode reuses unchanged base files and analyzes only changed head files."""
    from conventiondrift.checkers.pool import analyze as real_analyze

    base_files = {
        "AGENTS.md": b"# Rules\n\nUse requests for HTTP calls.\n",
        "src/unchanged.py": b'import requests\nrequests.get("http://a")\n',
        "src/changed.py": b'import requests\nrequests.get("http://b")\n',
        "src/deleted.py": b'import urllib.request\nurllib.request.urlopen("http://c")\n',
    }
    head_files = {
        "AGENTS.md": b"# Rules\n\nUse requests for HTTP calls.\n",
        "src/unchanged.py": b'import requests\nrequests.get("http://a")\n',
        "src/changed.py": b'import httpx\nhttpx.get("http://b")\n',
    }

    class DiffGit(FakeGit):
        def changed_files(self, base_sha: str, head_sha: str) -> list[tuple[str, str | None, str]]:
            return [("M", None, "src/changed.py"), ("D", None, "src/deleted.py")]

    base = read_base(git=FakeGit(base_files), sha=SHA, checkers=registry(), repo_root="/repo")
    seen_paths: list[list[str]] = []

    def spy_analyze(py_files: object, **kwargs: object) -> object:
        seen_paths.append([f.path for f in py_files])  # type: ignore[attr-defined]
        return real_analyze(py_files, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("conventiondrift.pipeline.sides.analyze", spy_analyze)
    head = read_head(
        git=DiffGit(head_files),
        sha="b" * 40,
        mode="compare",
        inputs=Inputs(),
        checkers=registry(),
        extractor=RuleExtractor(),
        base=base,
        repo_root="/repo",
    )
    assert seen_paths == [["src/changed.py"]]
    http_by_file = {s.file: s.option for s in head.analysis.sites("http-client")}
    assert http_by_file == {"src/unchanged.py": "requests", "src/changed.py": "httpx"}


def test_compare_falls_back_to_full_analysis_when_script_paths_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Changing logging.script-paths between base and head forces a full head analysis."""
    from conventiondrift.checkers.pool import analyze as real_analyze

    base_files = {
        "AGENTS.md": b"# Rules\n\nUse logging.\n",
        ".conventiondrift.yml": b"version: 1\nfail-on: none\n",
        "src/app.py": b'print("a")\n',
        "tools/cli.py": b'print("b")\n',
    }
    head_files = {
        "AGENTS.md": b"# Rules\n\nUse logging.\n",
        ".conventiondrift.yml": (
            b"version: 1\nfail-on: none\ncheckers:\n  logging:\n    script-paths:\n"
            b'      - "tools/**"\n'
        ),
        "src/app.py": b'print("a")\n',
        "tools/cli.py": b'print("b")\n',
    }

    class ConfigDiffGit(FakeGit):
        def changed_files(self, base_sha: str, head_sha: str) -> list[tuple[str, str | None, str]]:
            return [("M", None, ".conventiondrift.yml")]

    base = read_base(git=FakeGit(base_files), sha=SHA, checkers=registry(), repo_root="/repo")
    seen_paths: list[list[str]] = []

    def spy_analyze(py_files: object, **kwargs: object) -> object:
        seen_paths.append(sorted(f.path for f in py_files))  # type: ignore[attr-defined]
        return real_analyze(py_files, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("conventiondrift.pipeline.sides.analyze", spy_analyze)
    head = read_head(
        git=ConfigDiffGit(head_files),
        sha="b" * 40,
        mode="compare",
        inputs=Inputs(),
        checkers=registry(),
        extractor=RuleExtractor(),
        base=base,
        repo_root="/repo",
    )
    assert seen_paths == [["src/app.py", "tools/cli.py"]]
    assert {s.file for s in head.analysis.sites("logging")} == {"src/app.py"}


def test_deferred_compare_matches_eager_analysis_and_splits_the_stages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deferred compare parses the full head and only changed base files, matching eager."""
    from conventiondrift.checkers.pool import analyze as real_analyze

    base_files = {
        "AGENTS.md": b"# Rules\n\nUse requests for HTTP calls.\n",
        "src/unchanged.py": b'import requests\nrequests.get("http://a")\n',
        "src/changed.py": b'import requests\nrequests.get("http://b")\n',
        "src/deleted.py": b'import urllib.request\nurllib.request.urlopen("http://c")\n',
        "src/renamed_old.py": b'import requests\nrequests.get("http://d")\n',
    }
    head_files = {
        "AGENTS.md": b"# Rules\n\nUse requests for HTTP calls.\n",
        "src/unchanged.py": b'import requests\nrequests.get("http://a")\n',
        "src/changed.py": b'import httpx\nhttpx.get("http://b")\n',
        "src/renamed_new.py": b'import httpx\nhttpx.get("http://d")\n',
    }

    class DiffGit(FakeGit):
        def changed_files(self, base_sha: str, head_sha: str) -> list[tuple[str, str | None, str]]:
            return [
                ("M", None, "src/changed.py"),
                ("D", None, "src/deleted.py"),
                ("R", "src/renamed_old.py", "src/renamed_new.py"),
            ]

    eager_base = read_base(git=FakeGit(base_files), sha=SHA, checkers=registry(), repo_root="/repo")
    eager_head = read_head(
        git=DiffGit(head_files),
        sha="b" * 40,
        mode="compare",
        inputs=Inputs(),
        checkers=registry(),
        extractor=RuleExtractor(),
        base=eager_base,
        repo_root="/repo",
    )

    deferred_base = read_base(
        git=FakeGit(base_files),
        sha=SHA,
        checkers=registry(),
        repo_root="/repo",
        defer_analysis=True,
    )
    assert deferred_base.deferred_analysis is True
    assert deferred_base.analysis.files_parsed == 0
    seen_paths: list[list[str]] = []

    def spy_analyze(py_files: object, **kwargs: object) -> object:
        seen_paths.append(sorted(f.path for f in py_files))  # type: ignore[attr-defined]
        return real_analyze(py_files, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("conventiondrift.pipeline.sides.analyze", spy_analyze)
    head = read_head(
        git=DiffGit(head_files),
        sha="b" * 40,
        mode="compare",
        inputs=Inputs(),
        checkers=registry(),
        extractor=RuleExtractor(),
        base=deferred_base,
        repo_root="/repo",
    )
    assert seen_paths == [
        ["src/changed.py", "src/renamed_new.py", "src/unchanged.py"],
        ["src/changed.py", "src/deleted.py", "src/renamed_old.py"],
    ]
    assert head.base is not None and head.base.deferred_analysis is False
    assert head.analysis.py_sites == eager_head.analysis.py_sites
    assert head.analysis.skipped == eager_head.analysis.skipped
    # Disabled checkers are not run in the deferred path; every enabled checker matches.
    assert set(head.base.analysis.py_sites) == set(head.analysis.py_sites)
    for checker_id, files in head.base.analysis.py_sites.items():
        assert files == eager_base.analysis.py_sites[checker_id]
    assert head.base.analysis.skipped == eager_base.analysis.skipped
    assert head.base.analysis.manifest_sites == eager_base.analysis.manifest_sites
    assert head.analysis.files_parsed + head.base.analysis.files_parsed == (
        eager_head.analysis.files_parsed + eager_base.analysis.files_parsed
    )


def test_deferred_compare_keeps_base_sites_when_head_deletes_instruction_file() -> None:
    """AC-E.10: no head instruction scope must not drop base Python sites."""
    base_files = {
        "AGENTS.md": b"# Rules\n\nUse requests for HTTP calls.\n",
        "src/app.py": b'import requests\nrequests.get("http://x")\n',
    }
    head_files = {"src/app.py": b'import requests\nrequests.get("http://x")\n'}

    class DeleteInstructionGit(FakeGit):
        def changed_files(self, base_sha: str, head_sha: str) -> list[tuple[str, str | None, str]]:
            return [("D", None, "AGENTS.md")]

    eager_base = read_base(git=FakeGit(base_files), sha=SHA, checkers=registry(), repo_root="/repo")
    eager_head = read_head(
        git=DeleteInstructionGit(head_files),
        sha="b" * 40,
        mode="compare",
        inputs=Inputs(),
        checkers=registry(),
        extractor=RuleExtractor(),
        base=eager_base,
        repo_root="/repo",
    )
    deferred_base = read_base(
        git=FakeGit(base_files),
        sha=SHA,
        checkers=registry(),
        repo_root="/repo",
        defer_analysis=True,
    )
    head = read_head(
        git=DeleteInstructionGit(head_files),
        sha="b" * 40,
        mode="compare",
        inputs=Inputs(),
        checkers=registry(),
        extractor=RuleExtractor(),
        base=deferred_base,
        repo_root="/repo",
    )
    assert head.base is not None
    assert head.base.discovery.py_files == eager_base.discovery.py_files
    assert set(head.base.analysis.py_sites) == set(head.analysis.py_sites)
    for checker_id, files in head.base.analysis.py_sites.items():
        assert files == eager_base.analysis.py_sites[checker_id]
    assert head.analysis.py_sites == eager_head.analysis.py_sites
    assert head.base.analysis.sites("http-client") == eager_base.analysis.sites("http-client")
