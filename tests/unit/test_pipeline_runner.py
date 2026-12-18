"""S0-S5 end to end through ``core.run``: exit codes, comment, artifacts and outputs (T-028)."""

from __future__ import annotations

import ast
import hashlib
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast

import pytest

from conventiondrift.checkers import registry
from conventiondrift.checkers.pool import Analysis
from conventiondrift.components import (
    ChangedFile,
    Components,
    GitReaderProtocol,
    PublishOutcome,
    Rendered,
    SinkStatus,
    TreeEntry,
)
from conventiondrift.core import RunContext, run
from conventiondrift.discover import Discovery
from conventiondrift.model import (
    CheckerId,
    FileContext,
    HistoryResult,
    Outputs,
    PyFile,
    Result,
    Side,
    Site,
    SkippedFile,
    TrackedState,
    Verdict,
    Window,
)
from conventiondrift.pipeline.args import ParsedArgs
from conventiondrift.pipeline.assemble import Assembled
from conventiondrift.pipeline.runner import _base_skipped_note, _report_skipped
from conventiondrift.render.context import RenderContext
from conventiondrift.render.strings import PRT_BODY
from conventiondrift.render.summary import render_summary
from conventiondrift.render.text import render_text
from conventiondrift.rules.mapping import RuleExtractor

SHA_BASE = "a" * 40
SHA_HEAD = "b" * 40
WHEN = datetime(2026, 11, 12, 15, 4, 5, tzinfo=UTC)

CONFIG = b"version: 1\nfail-on: none\n"
INSTRUCTION = b"# Rules\n\nUse requests for HTTP calls.\n"


def _py(option: str) -> bytes:
    """Six real HTTP-client sites (a site is a call, not an import), clearing min-sites."""
    if option == "requests":
        return b"import requests\n" + b'requests.get("http://x")\n' * 6
    return b"import urllib.request\n" + b'urllib.request.urlopen("http://x")\n' * 6


@dataclass
class TwoRevGit:
    """A C3 reader over two trees: base (following) and head (contradicting)."""

    files: dict[str, dict[str, bytes]] = field(
        default_factory=lambda: {
            SHA_BASE: {
                "AGENTS.md": INSTRUCTION,
                ".conventiondrift.yml": CONFIG,
                "src/api/client.py": _py("requests"),
            },
            SHA_HEAD: {
                "AGENTS.md": INSTRUCTION,
                ".conventiondrift.yml": CONFIG,
                "src/api/client.py": _py("urllib"),
            },
        }
    )
    closed: int = 0

    def _blobs(self, sha: str) -> dict[str, bytes]:
        return self.files[sha]

    def _oid(self, sha: str, path: str) -> str:
        # git object ids are sha1-shaped hex, not a security hash: this only has to be stable.
        return hashlib.sha1(f"{sha}:{path}".encode(), usedforsecurity=False).hexdigest()

    def resolve(self, rev: str) -> str:
        if rev in (SHA_BASE, SHA_HEAD):
            return rev
        if rev == "HEAD":
            return SHA_HEAD
        from conventiondrift.errors import UnresolvableRevision

        raise UnresolvableRevision()

    def is_shallow(self) -> bool:
        return False

    def has_object(self, sha: str) -> bool:
        return sha in self.files

    def merge_base(self, a: str, b: str) -> str | None:
        # These doubles model a base branch with no commit after the fork, so the merge base is
        # the base tip and both reads use SHA_BASE's tree.
        return SHA_BASE

    def commit_date(self, sha: str) -> datetime:
        return WHEN

    def first_parent_chain(self, sha: str, limit: int) -> Sequence[tuple[str, datetime]]:
        return ()

    def patches(self, from_sha: str | None, to_sha: str) -> Generator[bytes, None, None]:
        yield from ()  # a full clone with no recent edits: an empty stream

    def tree(self, sha: str) -> Sequence[TreeEntry]:
        return tuple(
            ("100644", self._oid(sha, path), len(data), path)
            for path, data in sorted(self._blobs(sha).items())
        )

    def blob(self, oid: str, max_bytes: int) -> bytes:
        for sha, blobs in self.files.items():
            for path, data in blobs.items():
                if self._oid(sha, path) == oid:
                    return data
        raise KeyError(oid)

    def changed_files(self, base: str, head: str) -> Sequence[ChangedFile]:
        return (("M", None, "src/api/client.py"),)

    def close(self) -> None:
        self.closed += 1


class HistoryDouble:
    """C8 double: no recent lines, so the verdicts come from overall adherence only."""

    def recent(
        self,
        git: GitReaderProtocol | None,
        window: Window,
        sites: Mapping[Side, Mapping[str, frozenset[int]]],
        *,
        tips: Mapping[Side, str] = {},
        scan_mode: bool = False,
        scan_files: Sequence[PyFile] = (),
        scan_tracked: Mapping[str, TrackedState] = {},
        max_file_bytes: int | None = None,
    ) -> HistoryResult:
        return HistoryResult(recent=frozenset(), available=False, notes=(), stats={})


class Client:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def lookup(self, *, repo: str, pr_number: int) -> tuple[bool, str | None]:
        self.calls.append("lookup")
        return False, None

    def publish(
        self,
        *,
        repo: str,
        pr_number: int,
        run_head_sha: str,
        comment: str | None,
        sarif: str | None,
        sarif_commit_sha: str,
        sarif_ref: str,
    ) -> tuple[PublishOutcome, str | None]:
        self.calls.append("publish")
        return "posted", None


class Sinks:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.captured: Outputs | None = None

    def publish(
        self,
        *,
        repo: str,
        pr_number: int,
        run_head_sha: str,
        comment: str | None,
        sarif: str | None,
        sarif_commit_sha: str,
        sarif_ref: str,
    ) -> tuple[PublishOutcome, str | None]:
        self.calls.append("publish")
        return "posted", None

    def artifact(self, *, name: str, data: bytes) -> Path | None:
        self.calls.append(f"artifact:{name}")
        return Path("artifact-dir") / name

    def outputs(self, outputs: Outputs) -> SinkStatus:
        self.calls.append("outputs")
        self.captured = outputs
        return "written"

    def summary_section(self, text: str) -> SinkStatus:
        self.calls.append("summary")
        return "written"

    def annotations(self, lines: Sequence[str]) -> SinkStatus:
        self.calls.append("annotations")
        return "written"


class Renderer:
    def __init__(self) -> None:
        self.previous: bool | None = None
        self.result: Result | None = None

    def render(self, result: Result, *, previous_comment: bool) -> Rendered:
        self.previous = previous_comment
        self.result = result
        return Rendered("comment body", "summary body", (), "{}", "{}", "text")


def _run(*, fail_on: str, git: TwoRevGit | None = None) -> tuple[int, Client, Sinks, Renderer]:
    git = TwoRevGit() if git is None else git
    client, sinks, renderer = Client(), Sinks(), Renderer()
    components = Components(
        git_reader=lambda _root: git,
        checkers=registry(),
        extractor=RuleExtractor(),
        history=HistoryDouble(),
        renderer=renderer,
        github_client=lambda _url, _token: client,
        sinks=sinks,
    )
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_WORKSPACE": "/repo",
        "GITHUB_BASE_SHA": SHA_BASE,
        "GITHUB_HEAD_SHA": SHA_HEAD,
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_SHA": SHA_HEAD,
        "GITHUB_REF": "refs/pull/1/merge",
        "PR_NUMBER": "1",
        "INPUT_FAIL_ON": fail_on,
    }
    return run([], env, entry="action", components=components), client, sinks, renderer


def test_a_pr_that_makes_a_rule_stale_fails_new_stale() -> None:
    code, client, sinks, renderer = _run(fail_on="new-stale")
    assert code == 1  # the head side is Stale and the PR caused it
    # The sinks are the only writer; the client is read once, for the lookup.
    assert client.calls == ["lookup"]
    assert renderer.previous is False  # the lookup result reached the renderer
    assert sinks.calls == [
        "publish",
        "artifact:report.json",
        "artifact:results.sarif",
        "outputs",
        "summary",
        "annotations",
    ]
    assert sinks.captured is not None
    assert (sinks.captured.stale_count, sinks.captured.new_stale_count) == (1, 1)


def test_the_same_pr_passes_when_the_gate_is_none() -> None:
    code, _client, sinks, _renderer = _run(fail_on="none")
    assert code == 0
    assert sinks.captured is not None
    assert sinks.captured.stale_count == 1  # still reported, just not gated


class ShallowGit(TwoRevGit):
    def is_shallow(self) -> bool:
        return True


class NoMergeBaseGit(TwoRevGit):
    def merge_base(self, a: str, b: str) -> str | None:
        return None


class LosingBaseGit(TwoRevGit):
    """The base object is absent from an otherwise complete clone."""

    def resolve(self, rev: str) -> str:
        from conventiondrift.errors import UnresolvableRevision

        if rev == SHA_BASE:
            raise UnresolvableRevision()
        return super().resolve(rev)


class RaisingHistory(HistoryDouble):
    def recent(self, *args: object, **kwargs: object) -> HistoryResult:
        from conventiondrift.errors import ComponentError

        raise ComponentError("history", "history failed")


def _head_only(
    git: TwoRevGit,
    *,
    fail_on: str,
    history: HistoryDouble | None = None,
    checkers: Mapping[str, object] | None = None,
) -> tuple[int, Client, Sinks, Renderer]:
    client, sinks, renderer = Client(), Sinks(), Renderer()
    components = Components(
        git_reader=lambda _root: git,
        checkers=checkers or registry(),  # type: ignore[arg-type]
        extractor=RuleExtractor(),
        history=history or HistoryDouble(),
        renderer=renderer,
        github_client=lambda _url, _token: client,
        sinks=sinks,
    )
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_WORKSPACE": "/repo",
        "GITHUB_BASE_SHA": SHA_BASE,
        "GITHUB_HEAD_SHA": SHA_HEAD,
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_SHA": SHA_HEAD,
        "GITHUB_REF": "refs/pull/1/merge",
        "PR_NUMBER": "1",
        "INPUT_FAIL_ON": fail_on,
    }
    return run([], env, entry="action", components=components), client, sinks, renderer


def test_a_shallow_clone_is_head_only_and_never_posts_a_comment() -> None:
    code, client, sinks, renderer = _head_only(ShallowGit(), fail_on="new-stale")
    assert code == 0  # head-only verdicts never fail the run (AC-F4.11, D-PM-11)
    assert client.calls == []  # no lookup: there is no comment to look for
    assert "publish" not in sinks.calls
    assert "annotations" not in sinks.calls
    assert sinks.calls == [
        "artifact:report.json",
        "artifact:results.sarif",
        "outputs",
        "summary",
    ]
    assert renderer.result is not None
    assert renderer.result.mode == "head-only"
    assert renderer.result.head_only_reason == "shallow clone"
    assert renderer.result.base_sha is None
    assert sinks.captured is not None
    assert sinks.captured.new_stale_count == 0  # no base side, so no PR-caused case exists


def test_a_missing_base_object_is_head_only_not_a_usage_error() -> None:
    code, client, sinks, renderer = _head_only(LosingBaseGit(), fail_on="new-stale")
    assert code == 0  # missing object is an availability fact, not a typo (provenance rule)
    assert client.calls == []
    assert renderer.result is not None
    assert renderer.result.head_only_reason == "missing object"
    assert sinks.captured is not None
    assert sinks.captured.stale_count == 1  # the head rule is still reported


def test_no_merge_base_is_head_only() -> None:
    code, _client, sinks, renderer = _head_only(NoMergeBaseGit(), fail_on="any-stale")
    assert code == 0
    assert renderer.result is not None
    assert renderer.result.head_only_reason == "no merge base"
    assert sinks.captured is not None
    assert sinks.captured.stale_count == 1


def test_a_component_failure_under_a_gating_mode_still_exits_three() -> None:
    code, _client, sinks, _renderer = _head_only(
        ShallowGit(), fail_on="any-stale", checkers={"http-client": BrokenChecker()}
    )
    assert code == 3  # SC-2.50: an internal error beats a head-only exit 0
    assert sinks.captured is not None


@dataclass
class BrokenChecker:
    """A checker whose handler table raises: C7 drops it and the run must report it."""

    id: CheckerId = "http-client"
    experimental: bool = False
    options: frozenset[str] = frozenset({"requests", "urllib"})
    inputs: frozenset[Literal["python-ast", "manifest"]] = frozenset({"python-ast"})

    def match_rule(self, normalized_text: str) -> None:
        return None

    def ast_handlers(self) -> Mapping[type[ast.AST], object]:
        raise RuntimeError("handler table blew up")

    def manifest_sites(self, files: Mapping[str, bytes]) -> tuple[()]:
        return ()


def _with_history(
    git: TwoRevGit,
    *,
    fail_on: str,
    history: HistoryDouble,
    checkers: Mapping[str, object] | None = None,
) -> tuple[int, Renderer]:
    renderer = Renderer()
    components = Components(
        git_reader=lambda _root: git,
        checkers=checkers or registry(),  # type: ignore[arg-type]
        extractor=RuleExtractor(),
        history=history,
        renderer=renderer,
        github_client=lambda _url, _token: Client(),
        sinks=Sinks(),
    )
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_WORKSPACE": "/repo",
        "GITHUB_BASE_SHA": SHA_BASE,
        "GITHUB_HEAD_SHA": SHA_HEAD,
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_SHA": SHA_HEAD,
        "GITHUB_REF": "refs/pull/1/merge",
        "PR_NUMBER": "1",
        "INPUT_FAIL_ON": fail_on,
    }
    return run([], env, entry="action", components=components), renderer


def test_an_internal_error_beats_a_met_gate() -> None:
    code, renderer = _with_history(TwoRevGit(), fail_on="new-stale", history=RaisingHistory())
    assert code == 3  # I-4 row 3 beats row 1
    assert renderer.result is not None
    assert [e.component for e in renderer.result.internal_errors] == ["history"]


def test_a_head_only_checker_fault_keeps_deferred_base_verdict_and_case(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deferred head/base split must match eager on a head-only logging checker fault."""
    from conventiondrift.checkers.logging import LoggingChecker
    from conventiondrift.pipeline.sides import read_base as real_read_base

    rule_text = b"- Use logging, not print.\n"
    base_files = {
        "AGENTS.md": rule_text,
        "src/app.py": b"print(1)\n" * 5,
    }
    head_files = {**base_files, "src/failhead.py": b"print('boom')\n"}

    class HeadFaultGit(TwoRevGit):
        def __init__(self) -> None:
            super().__init__(files={SHA_BASE: dict(base_files), SHA_HEAD: dict(head_files)})

        def changed_files(self, base: str, head: str) -> Sequence[ChangedFile]:
            return (("A", None, "src/failhead.py"),)

    class HeadFaultLogging:
        """Healthy logging checker on base files, faults only on the new head file."""

        id: CheckerId = "logging"
        experimental = False
        options = LoggingChecker.options
        inputs = LoggingChecker.inputs

        def __init__(self) -> None:
            self._wrapped = LoggingChecker()

        def match_rule(self, normalized_text: str) -> object:
            return self._wrapped.match_rule(normalized_text)

        def ast_handlers(
            self,
        ) -> Mapping[type[ast.AST], Callable[[ast.AST, FileContext], Iterable[Site]]]:
            handlers = self._wrapped.ast_handlers()

            def wrap(
                handler: Callable[[ast.AST, FileContext], Iterable[Site]],
            ) -> Callable[[ast.AST, FileContext], Iterable[Site]]:
                def wrapped(node: ast.AST, ctx: FileContext) -> Iterable[Site]:
                    if ctx.path == "src/failhead.py":
                        raise RuntimeError("head-only logging fault")
                    return handler(node, ctx)

                return wrapped

            return {node_type: wrap(handler) for node_type, handler in handlers.items()}

        def manifest_sites(self, files: Mapping[str, bytes]) -> tuple[()]:
            return ()

    checkers = dict(registry())
    checkers["logging"] = HeadFaultLogging()  # type: ignore[assignment]

    # Default run uses the deferred head/base split.
    deferred_code, deferred_renderer = _with_history(
        HeadFaultGit(), fail_on="none", history=HistoryDouble(), checkers=checkers
    )

    def eager_read_base(*args: object, **kwargs: object) -> object:
        kwargs["defer_analysis"] = False
        return real_read_base(*args, **kwargs)  # type: ignore[arg-type]

    with monkeypatch.context() as patch:
        patch.setattr("conventiondrift.pipeline.runner.read_base", eager_read_base)
        eager_code, eager_renderer = _with_history(
            HeadFaultGit(), fail_on="none", history=HistoryDouble(), checkers=checkers
        )

    assert eager_code == deferred_code == 3
    assert eager_renderer.result is not None and deferred_renderer.result is not None
    eager_result = eager_renderer.result
    deferred_result = deferred_renderer.result
    assert [e.component for e in eager_result.internal_errors] == ["checker:logging"]
    assert [e.component for e in deferred_result.internal_errors] == ["checker:logging"]
    eager_row = next(r for r in eager_result.rule_results if r.base_rule is not None)
    deferred_row = next(r for r in deferred_result.rule_results if r.base_rule is not None)
    assert eager_row.base is not None and deferred_row.base is not None
    assert eager_row.base.verdict is Verdict.STALE
    assert deferred_row.base.verdict is Verdict.STALE
    assert len(list(eager_row.base.sites)) == 5
    assert list(deferred_row.base.sites) == list(eager_row.base.sites)
    assert eager_row.case == deferred_row.case == "fixed"
    assert (eager_result.counts.rules_changed, deferred_result.counts.rules_changed) == (1, 1)


def test_a_failed_checker_is_reported_and_gates_under_a_gating_mode() -> None:
    failing = {"http-client": BrokenChecker()}
    code, renderer = _with_history(
        TwoRevGit(), fail_on="new-stale", history=HistoryDouble(), checkers=failing
    )
    assert code == 3
    assert renderer.result is not None
    assert [e.component for e in renderer.result.internal_errors] == ["checker:http-client"]


def test_a_failed_checker_fails_an_ungated_run_and_is_still_reported() -> None:
    code, renderer = _with_history(
        TwoRevGit(),
        fail_on="none",
        history=HistoryDouble(),
        checkers={"http-client": BrokenChecker()},
    )
    assert code == 3  # CON-78: an internal error exits 3 even under fail-on none
    assert renderer.result is not None
    assert renderer.result.internal_errors


def test_scan_mode_reports_the_working_tree_and_never_comments(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_bytes(INSTRUCTION)
    (tmp_path / ".conventiondrift.yml").write_bytes(CONFIG)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "client.py").write_bytes(_py("urllib"))
    git, client, sinks, renderer = TwoRevGit(), Client(), Sinks(), Renderer()
    components = Components(
        git_reader=lambda _root: git,
        checkers=registry(),
        extractor=RuleExtractor(),
        history=HistoryDouble(),
        renderer=renderer,
        github_client=lambda _url, _token: client,
        sinks=sinks,
    )
    env = {"GITHUB_WORKSPACE": str(tmp_path), "INPUT_FAIL_ON": "none"}
    code = run(["scan"], env, entry="cli", components=components)
    assert code == 0
    assert client.calls == []  # a scan has no PR comment
    assert "publish" not in sinks.calls
    assert "annotations" not in sinks.calls
    assert renderer.result is not None
    assert renderer.result.mode == "scan"
    assert [f.path for f in renderer.result.instruction_files] == ["AGENTS.md"]
    assert sinks.captured is not None
    assert sinks.captured.stale_count == 1  # the working tree contradicts the rule


class BrokenHeadGit(TwoRevGit):
    """The head tree has a file that does not parse (AC-E.14 / AC-F3.13)."""

    def __init__(self) -> None:
        super().__init__()
        self.files[SHA_HEAD]["src/broken.py"] = b"def f(:\n    pass\n"


class BrokenBaseGit(TwoRevGit):
    """The base tree has a file that does not parse; the head fixed it (CON-83)."""

    def __init__(self) -> None:
        super().__init__()
        self.files[SHA_BASE]["src/broken.py"] = b"def f(:\n    pass\n"
        self.files[SHA_HEAD]["src/broken.py"] = b"value = 1\n"

    def changed_files(self, base: str, head: str) -> Sequence[ChangedFile]:
        return (*super().changed_files(base, head), ("M", None, "src/broken.py"))


class BrokenBothGit(TwoRevGit):
    """Both trees have the same unparseable file (CON-83 no-duplicate control)."""

    def __init__(self) -> None:
        super().__init__()
        broken = b"def f(:\n    pass\n"
        self.files[SHA_BASE]["src/broken.py"] = broken
        self.files[SHA_HEAD]["src/broken.py"] = broken


class NonUtf8BaseGit(TwoRevGit):
    """Base has invalid UTF-8 in a Python file that head fixes (CON-83)."""

    def __init__(self) -> None:
        super().__init__()
        self.files[SHA_BASE]["src/broken.py"] = b"value = '\xff'\n"
        self.files[SHA_HEAD]["src/broken.py"] = b"value = 1\n"

    def changed_files(self, base: str, head: str) -> Sequence[ChangedFile]:
        return (*super().changed_files(base, head), ("M", None, "src/broken.py"))


def _summary_context() -> RenderContext:
    return RenderContext(
        mode="scan",
        analyzed_sha=SHA_HEAD,
        head_kind=None,
        read_only_reason=None,
        analyzer_python="3.11.7",
        policy_source="head",
        window_anchor=None,
        python_files_found=True,
    )


def _compare_summary_context() -> RenderContext:
    return RenderContext(
        mode="compare",
        analyzed_sha=SHA_HEAD,
        head_kind=None,
        read_only_reason=None,
        analyzer_python="3.11.7",
        policy_source="head",
        window_anchor=None,
        python_files_found=True,
    )


def test_a_file_that_fails_to_parse_is_listed_under_skipped_files() -> None:
    """AC-E.14: the parser skip reaches ``Result.skipped_files`` and the summary heading."""
    code, _client, _sinks, renderer = _run(fail_on="none", git=BrokenHeadGit())
    assert code == 0
    assert renderer.result is not None
    assert renderer.result.skipped_files == (SkippedFile("src/broken.py", "syntax error"),)
    body = render_summary(renderer.result, _summary_context())
    assert body.count("## Skipped files") == 1
    assert "`src/broken.py`" in body


def test_compare_reports_a_base_only_parse_failure_as_a_note_not_a_head_skip() -> None:
    """CON-83: Skipped files stays head-only; the base gap is named in Notes."""
    code, _client, _sinks, renderer = _run(fail_on="none", git=BrokenBaseGit())
    assert code == 0
    assert renderer.result is not None
    note = (
        "Base-side analysis skipped 1 file it could not parse (src/broken.py); "
        "before counts may be incomplete."
    )
    assert renderer.result.skipped_files == ()
    assert note in renderer.result.notes
    context = _compare_summary_context()
    body = render_summary(renderer.result, context)
    assert "## Skipped files" not in body
    assert "## Notes" in body
    assert note in body
    assert f"note {note}" in render_text(renderer.result, context)


def test_compare_reports_a_base_only_not_decodable_file_as_a_note_not_a_head_skip() -> None:
    """CON-83: discovery's base-side not-decoding skip reaches the Notes line."""
    code, _client, _sinks, renderer = _run(fail_on="none", git=NonUtf8BaseGit())
    assert code == 0
    assert renderer.result is not None
    note = (
        "Base-side analysis skipped 1 file it could not parse (src/broken.py); "
        "before counts may be incomplete."
    )
    assert renderer.result.skipped_files == ()
    assert note in renderer.result.notes
    context = _compare_summary_context()
    body = render_summary(renderer.result, context)
    assert "## Skipped files" not in body
    assert "## Notes" in body
    assert note in body
    assert f"note {note}" in render_text(renderer.result, context)


def test_compare_does_not_repeat_a_base_parse_failure_already_listed_from_head() -> None:
    """CON-83: a path already in head Skipped files needs no base-side note."""
    code, _client, _sinks, renderer = _run(fail_on="none", git=BrokenBothGit())
    assert code == 0
    assert renderer.result is not None
    assert renderer.result.skipped_files == (SkippedFile("src/broken.py", "syntax error"),)
    assert not any(note.startswith("Base-side analysis skipped") for note in renderer.result.notes)


def _discovery_with_skipped(*skipped: SkippedFile) -> Discovery:
    return Discovery(
        instruction_files=(),
        py_files=(),
        manifest_files=(),
        entry_points=frozenset(),
        skipped=skipped,
        notes=(),
    )


def test_base_skipped_note_names_each_base_only_path_once_in_sorted_order() -> None:
    base = Analysis(
        py_sites={},
        manifest_sites={},
        skipped=(
            SkippedFile("src/z.py", "syntax error"),
            SkippedFile("src/a.py", "syntax error"),
            SkippedFile("src/listed.py", "syntax error"),
        ),
        failed=(),
    )
    reported = (SkippedFile("src/listed.py", "syntax error"),)
    assert _base_skipped_note(_discovery_with_skipped(), base, reported) == (
        "Base-side analysis skipped 2 files it could not parse (src/a.py, src/z.py); "
        "before counts may be incomplete."
    )


def test_base_skipped_note_uses_utf8_byte_order_and_includes_parser_cap_skips() -> None:
    # Raw 0x80 (surrogateescape U+DC80) is byte 0x80, before U+00E9's C3 A9 bytes,
    # but after it in code-point order. Cap-exceeded parser skips are named too.
    base = Analysis(
        py_sites={},
        manifest_sites={},
        skipped=(
            SkippedFile("src/é.py", "syntax error"),
            SkippedFile("src/\udc80.py", "cap exceeded"),
        ),
        failed=(),
    )
    assert _base_skipped_note(_discovery_with_skipped(), base, ()) == (
        "Base-side analysis skipped 2 files it could not parse "
        "(src/\udc80.py, src/é.py); before counts may be incomplete."
    )


def test_base_skipped_note_includes_not_decodable_discovery_skips_once() -> None:
    discovery = _discovery_with_skipped(
        SkippedFile("src/z.py", "not decodable"),
        SkippedFile("src/both.py", "not decodable"),
        SkippedFile("src/binary.py", "binary"),
        SkippedFile("src/listed.py", "not decodable"),
    )
    base = Analysis(
        py_sites={},
        manifest_sites={},
        skipped=(
            SkippedFile("src/both.py", "syntax error"),
            SkippedFile("src/a.py", "syntax error"),
        ),
        failed=(),
    )
    reported = (SkippedFile("src/listed.py", "not decodable"),)
    assert _base_skipped_note(discovery, base, reported) == (
        "Base-side analysis skipped 3 files it could not parse "
        "(src/a.py, src/both.py, src/z.py); before counts may be incomplete."
    )


def test_skipped_files_name_a_path_once_with_the_current_reason() -> None:
    """The merge rule: one entry per path.

    The reason that survives is the implementation's current choice (discovery's, because it
    is listed first), not a SPEC requirement; the merge only promises one entry per path.
    """
    discovery = Discovery(
        instruction_files=(),
        py_files=(),
        manifest_files=(),
        entry_points=frozenset(),
        skipped=(SkippedFile("src/x.py", "not decodable"),),
        notes=(),
    )
    analysis = Analysis(
        py_sites={},
        manifest_sites={},
        skipped=(
            SkippedFile("src/x.py", "syntax error"),
            SkippedFile("src/y.py", "syntax error"),
        ),
        failed=(),
    )
    assert _report_skipped(discovery, analysis) == (
        SkippedFile("src/x.py", "not decodable"),
        SkippedFile("src/y.py", "syntax error"),
    )


class PreExistingGit(TwoRevGit):
    """The rule is contradicted on both sides: stale before the PR, unchanged by it."""

    def __init__(self) -> None:
        super().__init__(
            files={
                SHA_BASE: {
                    "AGENTS.md": INSTRUCTION,
                    ".conventiondrift.yml": CONFIG,
                    "src/api/client.py": _py("urllib"),
                },
                SHA_HEAD: {
                    "AGENTS.md": INSTRUCTION,
                    ".conventiondrift.yml": CONFIG,
                    "src/api/client.py": _py("urllib"),
                },
            }
        )


def _counts(git: TwoRevGit, *, fail_on: str) -> tuple[int, Outputs]:
    """A compare run's exit code and the outputs it wrote."""
    return _compare_with(git, fail_on=fail_on)


def test_a_pre_existing_stale_rule_counts_as_stale_but_never_as_new_stale() -> None:
    code, captured = _counts(PreExistingGit(), fail_on="new-stale")
    assert (captured.stale_count, captured.new_stale_count) == (1, 0)
    assert code == 0  # AC-F7.2 second half: pre-existing stale does not fail new-stale


def test_a_pre_existing_stale_rule_fails_any_stale() -> None:
    code, captured = _counts(PreExistingGit(), fail_on="any-stale")
    assert captured.stale_count == 1
    assert code == 1  # AC-F7.3: any-stale gates on a pre-existing stale rule


def test_an_unresolvable_explicit_revision_is_a_usage_error(tmp_path: Path) -> None:
    from conventiondrift.pipeline.args import ParsedArgs

    git, client, sinks = TwoRevGit(), Client(), Sinks()
    components = Components(
        git_reader=lambda _root: git,
        checkers=registry(),
        extractor=RuleExtractor(),
        history=HistoryDouble(),
        renderer=Renderer(),
        github_client=lambda _url, _token: client,
        sinks=sinks,
    )
    code = run(
        ["check", "no-such-rev", "HEAD"],
        {"GITHUB_WORKSPACE": str(tmp_path)},
        entry="cli",
        components=components,
        parsed_cli=ParsedArgs(
            repo=str(tmp_path),
            command="check",
            base="no-such-rev",
            head="HEAD",
        ),
    )
    assert code == 2  # a typed revision that does not resolve fails closed (exit 2)
    assert client.calls == []
    assert sinks.calls == []


def test_a_cli_unresolvable_head_in_a_shallow_clone_is_not_analysed_as_head(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CON-92: the checked-out-commit fallback is Action-only, never the CLI path.

    A typed head that does not resolve must fail closed with exit 2 even in a shallow
    clone. If the fallback were widened to the CLI, this run would resolve ``HEAD`` and
    analyse it instead of rejecting the typo, so this test guards that gate.
    """
    git, client, sinks = ShallowGit(), Client(), Sinks()
    components = Components(
        git_reader=lambda _root: git,
        checkers=registry(),
        extractor=RuleExtractor(),
        history=HistoryDouble(),
        renderer=Renderer(),
        github_client=lambda _url, _token: client,
        sinks=sinks,
    )
    code = run(
        ["check", "HEAD", "no-such-rev"],
        {"GITHUB_WORKSPACE": "/repo"},
        entry="cli",
        components=components,
        parsed_cli=ParsedArgs(
            repo="/repo",
            command="check",
            base="HEAD",
            head="no-such-rev",
        ),
    )
    captured = capsys.readouterr()
    assert code == 2  # the typo is rejected, not silently replaced with HEAD
    assert "the head revision could not be resolved" in captured.err
    assert client.calls == []
    assert sinks.calls == []  # no summary, artifact or output: nothing was analysed


def _compare_with(git: TwoRevGit, *, fail_on: str) -> tuple[int, Outputs]:
    client, sinks = Client(), Sinks()
    components = Components(
        git_reader=lambda _root: git,
        checkers=registry(),
        extractor=RuleExtractor(),
        history=HistoryDouble(),
        renderer=Renderer(),
        github_client=lambda _url, _token: client,
        sinks=sinks,
    )
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_WORKSPACE": "/repo",
        "GITHUB_BASE_SHA": SHA_BASE,
        "GITHUB_HEAD_SHA": SHA_HEAD,
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_SHA": SHA_HEAD,
        "GITHUB_REF": "refs/pull/1/merge",
        "PR_NUMBER": "1",
        "INPUT_FAIL_ON": fail_on,
    }
    code = run([], env, entry="action", components=components)
    assert sinks.captured is not None
    return code, sinks.captured


TWO_RULES = b"# Rules\n\nUse requests for HTTP calls.\n\nUse requests for API calls.\n"
ONE_RULE = b"# Rules\n\nUse requests for HTTP calls.\n"


class DroppedRuleGit(TwoRevGit):
    """The base instruction file carries a second rule the PR deletes."""

    def __init__(self) -> None:
        super().__init__(
            files={
                SHA_BASE: {
                    "AGENTS.md": TWO_RULES,
                    ".conventiondrift.yml": CONFIG,
                    "src/api/client.py": _py("urllib"),
                },
                SHA_HEAD: {
                    "AGENTS.md": ONE_RULE,
                    ".conventiondrift.yml": CONFIG,
                    "src/api/client.py": _py("urllib"),
                },
            }
        )


def test_the_base_side_is_judged_by_its_own_rules_not_the_head_extraction() -> None:
    renderer = Renderer()
    components = Components(
        git_reader=lambda _root: DroppedRuleGit(),
        checkers=registry(),
        extractor=RuleExtractor(),
        history=HistoryDouble(),
        renderer=renderer,
        github_client=lambda _url, _token: Client(),
        sinks=Sinks(),
    )
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_WORKSPACE": "/repo",
        "GITHUB_BASE_SHA": SHA_BASE,
        "GITHUB_HEAD_SHA": SHA_HEAD,
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_SHA": SHA_HEAD,
        "GITHUB_REF": "refs/pull/1/merge",
        "PR_NUMBER": "1",
        "INPUT_FAIL_ON": "none",
    }
    run([], env, entry="action", components=components)
    assert renderer.result is not None
    # Two base rules: one survives unchanged (pre-existing stale), one the PR deleted (fixed).
    # Reading the base side from the head extraction would drop the deleted rule entirely.
    assert len(renderer.result.rule_results) == 2
    assert sorted(r.case or "" for r in renderer.result.rule_results) == [
        "fixed",
        "pre-existing-stale",
    ]


def test_a_pull_request_target_trigger_is_refused_before_anything_is_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    git, client, sinks = TwoRevGit(), Client(), Sinks()
    components = Components(
        git_reader=lambda _root: git,
        checkers=registry(),
        extractor=RuleExtractor(),
        history=HistoryDouble(),
        renderer=Renderer(),
        github_client=lambda _url, _token: client,
        sinks=sinks,
    )
    output = tmp_path / "github-output"
    summary = tmp_path / "github-step-summary"
    env = {
        "GITHUB_EVENT_NAME": "pull_request_target",
        "GITHUB_WORKSPACE": "/repo",
        "GITHUB_BASE_SHA": SHA_BASE,
        "GITHUB_HEAD_SHA": SHA_HEAD,
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(summary),
        "INPUT_FAIL_ON": "none",
    }
    assert run([], env, entry="action", components=components) == 4
    assert (client.calls, sinks.calls) == ([], [])  # refused before any read or write
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == PRT_BODY + "\n"
    assert "pull_request_target" in captured.err and "not supported" in captured.err
    assert not output.exists() and not summary.exists()


class BrokenTreeGit(TwoRevGit):
    """The tree read fails: a component error before any report is assembled."""

    def tree(self, sha: str) -> Sequence[TreeEntry]:
        from conventiondrift.errors import ComponentError

        raise ComponentError("discover", "tree read failed")


def test_an_error_before_publish_still_honours_a_gating_fail_on() -> None:
    client, sinks = Client(), Sinks()
    components = Components(
        git_reader=lambda _root: BrokenTreeGit(),
        checkers=registry(),
        extractor=RuleExtractor(),
        history=HistoryDouble(),
        renderer=Renderer(),
        github_client=lambda _url, _token: client,
        sinks=sinks,
    )
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_WORKSPACE": "/repo",
        "GITHUB_BASE_SHA": SHA_BASE,
        "GITHUB_HEAD_SHA": SHA_HEAD,
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_SHA": SHA_HEAD,
        "GITHUB_REF": "refs/pull/1/merge",
        "PR_NUMBER": "1",
        "INPUT_FAIL_ON": "new-stale",
    }
    # Fail closed: the input asked for gating, so an internal error is exit 3, never 0.
    assert run([], env, entry="action", components=components) == 3


def test_a_comment_opt_out_posts_nothing_and_still_reports() -> None:
    client, sinks = Client(), Sinks()
    components = Components(
        git_reader=lambda _root: TwoRevGit(),
        checkers=registry(),
        extractor=RuleExtractor(),
        history=HistoryDouble(),
        renderer=Renderer(),
        github_client=lambda _url, _token: client,
        sinks=sinks,
    )
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_WORKSPACE": "/repo",
        "GITHUB_BASE_SHA": SHA_BASE,
        "GITHUB_HEAD_SHA": SHA_HEAD,
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_SHA": SHA_HEAD,
        "GITHUB_REF": "refs/pull/1/merge",
        "PR_NUMBER": "1",
        "INPUT_FAIL_ON": "none",
        "INPUT_COMMENT": "false",
        "INPUT_SARIF": "false",
    }
    assert run([], env, entry="action", components=components) == 0
    assert client.calls == []  # no lookup: nothing is posted
    assert "publish" not in sinks.calls
    assert sinks.calls == [
        "artifact:report.json",
        "artifact:results.sarif",
        "outputs",
        "summary",
        "annotations",
    ]


class UnavailableHistory(HistoryDouble):
    """C8 ran and reported that recent adherence is unavailable (no history)."""

    def recent(self, *args: object, **kwargs: object) -> HistoryResult:
        return HistoryResult(recent=frozenset(), available=False, notes=("no history",), stats={})


def test_an_unavailable_window_is_reported_as_no_history_not_as_no_sites() -> None:
    renderer = Renderer()
    components = Components(
        git_reader=lambda _root: TwoRevGit(),
        checkers=registry(),
        extractor=RuleExtractor(),
        history=UnavailableHistory(),
        renderer=renderer,
        github_client=lambda _url, _token: Client(),
        sinks=Sinks(),
    )
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_WORKSPACE": "/repo",
        "GITHUB_BASE_SHA": SHA_BASE,
        "GITHUB_HEAD_SHA": SHA_HEAD,
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_SHA": SHA_HEAD,
        "GITHUB_REF": "refs/pull/1/merge",
        "PR_NUMBER": "1",
        "INPUT_FAIL_ON": "none",
    }
    run([], env, entry="action", components=components)
    assert renderer.result is not None
    sides = [r.head for r in renderer.result.rule_results if r.head is not None]
    assert sides and {s.recent_unavailable_reason for s in sides} == {"no history"}


def test_scan_uses_the_script_paths_and_the_input_scope(tmp_path: Path) -> None:
    """Scan counts a script's print as allowed, not as a contradicting logging site."""
    (tmp_path / "AGENTS.md").write_bytes(b"# Rules\n\nUse logging for output.\n")
    (tmp_path / ".conventiondrift.yml").write_bytes(CONFIG)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "tool.py").write_bytes(b'print("allowed in a script")\n')
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_bytes(b'print("counted")\n')
    renderer = Renderer()
    components = Components(
        git_reader=lambda _root: TwoRevGit(),
        checkers=registry(),
        extractor=RuleExtractor(),
        history=HistoryDouble(),
        renderer=renderer,
        github_client=lambda _url, _token: Client(),
        sinks=Sinks(),
    )
    env = {"GITHUB_WORKSPACE": str(tmp_path), "INPUT_FAIL_ON": "none"}
    assert run(["scan"], env, entry="cli", components=components) == 0
    assert renderer.result is not None
    logging_sites = [
        site
        for result in renderer.result.rule_results
        if result.head is not None
        for site in result.head.sites
    ]
    assert logging_sites == [] or all(s.site.file != "scripts/tool.py" for s in logging_sites)


def test_a_mid_stream_serializer_error_exits_3_and_leaves_no_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CON-87 review B2: a serializer failure fails the run, never a silent empty report."""
    from conventiondrift.sinks import ActionSinks

    (tmp_path / "AGENTS.md").write_bytes(b"# Rules\n\nUse logging for output.\n")
    (tmp_path / ".conventiondrift.yml").write_bytes(CONFIG)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_bytes(b'print("counted")\n')
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    components = Components(
        git_reader=lambda _root: TwoRevGit(),
        checkers=registry(),
        extractor=RuleExtractor(),
        history=HistoryDouble(),
        github_client=lambda _url, _token: Client(),
        sinks=ActionSinks({"RUNNER_TEMP": str(runner_temp)}, Client()),
    )

    def explode(_result: Result, write: Callable[[bytes], None]) -> None:
        write(b'{"schema":')
        raise ValueError("nan is not JSON")

    monkeypatch.setattr("conventiondrift.pipeline.publish.write_report_json", explode)
    env = {
        "GITHUB_WORKSPACE": str(tmp_path),
        "RUNNER_TEMP": str(runner_temp),
        "INPUT_FAIL_ON": "none",
    }
    assert run(["scan"], env, entry="cli", components=components) == 3
    directory = runner_temp / "conventiondrift"
    assert not (directory / "report.json").exists()
    assert list(directory.iterdir()) == []  # the temporary chunk file was removed too


# --- which sink a run publishes through (I-9, AC-F5.2) ----------------------------------------


def _published_sinks(monkeypatch: pytest.MonkeyPatch, parsed_cli: ParsedArgs | None) -> object:
    """The ``sinks`` argument ``_publish`` hands to ``publish`` for this run."""
    from conventiondrift.pipeline import runner

    seen: dict[str, object] = {}

    def fake_publish(assembled: Assembled, **kwargs: object) -> None:
        seen.update(kwargs)

    monkeypatch.setattr(runner, "publish", fake_publish)
    run_ = runner._Run(
        git=TwoRevGit(),
        components=Components(),
        env={},
        context=RunContext(),
        repo_root="/repo",
        _parsed_cli=parsed_cli,
    )
    # ``_publish`` only forwards the assembled result to ``publish`` (stubbed here).
    assert run_._publish(cast(Assembled, object()), head_sha=SHA_HEAD) is None
    return seen["sinks"]


def test_an_action_run_leaves_the_sink_choice_to_publish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Entry "action" has no parsed CLI, so it must not get an inert ``CliSinks()``.

    A no-op CLI sink there would swallow the comment lookup, the comment, the SARIF
    upload, the outputs, the summary and the annotations while the run still returns a
    normal verdict. ``None`` makes ``publish()`` build its own Action sink (I-9, AC-F5.2).
    """
    from conventiondrift.cli_sinks import CliSinks

    sink = _published_sinks(monkeypatch, None)
    assert sink is None
    assert not isinstance(sink, CliSinks)


def test_a_cli_run_publishes_through_the_cli_sink(monkeypatch: pytest.MonkeyPatch) -> None:
    """A parsed CLI run still gets ``CliSinks`` (it writes the report, not a comment)."""
    from conventiondrift.cli_sinks import CliSinks

    sink = _published_sinks(monkeypatch, ParsedArgs(repo="/repo", command="check"))
    assert isinstance(sink, CliSinks)


def test_a_cli_pipeline_run_without_a_repository_fails_closed() -> None:
    """Only a local command parses without --repo; the pipeline must not guess one.

    ``cli.py`` answers ``suggest-precedence`` before the pipeline exists, so this
    state is defensive: a pipeline run handed no repository is a usage error (I-4),
    never an analysis of whatever directory the process happens to be in.
    """
    code = run(
        ["check"],
        {"GITHUB_WORKSPACE": "/repo"},
        entry="cli",
        components=Components(git_reader=lambda _root: TwoRevGit()),
        parsed_cli=ParsedArgs(repo=None, command="check"),
    )
    assert code == 2


def test_a_real_refused_summary_write_warns_on_stderr_and_keeps_the_exit_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CON-102: a configured summary path that is a directory refuses the write; not silent."""
    from conventiondrift.sinks import SUMMARY_INCOMPLETE, ActionSinks

    for fail_on, expected in (("none", 0), ("new-stale", 1)):
        case = tmp_path / fail_on
        summary_dir = case / "summary-is-a-directory"
        summary_dir.mkdir(parents=True)
        runner_temp = case / "runner"
        runner_temp.mkdir()
        sinks = ActionSinks(
            {
                "GITHUB_STEP_SUMMARY": str(summary_dir),
                "GITHUB_OUTPUT": str(case / "github-output"),
                "RUNNER_TEMP": str(runner_temp),
            },
            Client(),
        )
        components = Components(
            git_reader=lambda _root: TwoRevGit(),
            checkers=registry(),
            extractor=RuleExtractor(),
            history=HistoryDouble(),
            renderer=Renderer(),
            github_client=lambda _url, _token: Client(),
            sinks=sinks,
        )
        env = {
            "GITHUB_EVENT_NAME": "pull_request",
            "GITHUB_WORKSPACE": "/repo",
            "GITHUB_BASE_SHA": SHA_BASE,
            "GITHUB_HEAD_SHA": SHA_HEAD,
            "GITHUB_REPOSITORY": "o/r",
            "GITHUB_SHA": SHA_HEAD,
            "GITHUB_REF": "refs/pull/1/merge",
            "PR_NUMBER": "1",
            "INPUT_FAIL_ON": fail_on,
        }
        assert run([], env, entry="action", components=components) == expected
        captured = capsys.readouterr()
        assert captured.err == SUMMARY_INCOMPLETE + "\n"
        assert captured.out == ""
        assert (runner_temp / "conventiondrift" / "report.json").is_file()
        assert summary_dir.is_dir()  # the refused destination was never replaced
