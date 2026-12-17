"""Offline tests for the T-037 / CON-63 ci-demo creator and its safety invariants.

No GitHub call is made: a stateful fake gh records every request and the
dry-run test fails if `_gh` is called at all. The apply tests prove the script
creates only missing labels, branches, commits, PRs and PR labels, that a
second run makes zero writes, and that the demo fixtures cannot run unsafe
actions or install the introduced dependency.
"""

from __future__ import annotations

import base64
import dataclasses
import importlib.util
import json
import sys
import urllib.parse
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol, cast

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "ci" / "demo_prs.py"
RELEASING = REPO_ROOT / "RELEASING.md"


class _DemoModule(Protocol):
    DEMOS: tuple[Any, ...]
    LABEL_SPECS: dict[str, tuple[str, str]]
    DemoError: type[ValueError]

    def validate_specs(self, specs: Sequence[Any]) -> None: ...

    def plan_text(self, repo: str, base: str, benchmark_branch: str | None) -> str: ...

    def _gh(self, args: Sequence[str], stdin: bytes | None = ...) -> bytes: ...

    def _ensure_labels(self, repo: str) -> list[str]: ...

    def apply_demos(
        self,
        repo: str,
        base: str,
        *,
        author_name: str,
        author_email: str,
        benchmark_branch: str | None = ...,
    ) -> list[str]: ...

    def main(self, argv: list[str] | None = ...) -> int: ...


_spec = importlib.util.spec_from_file_location("demo_prs", SCRIPT)
assert _spec is not None and _spec.loader is not None
_module = importlib.util.module_from_spec(_spec)
sys.modules["demo_prs"] = _module
_spec.loader.exec_module(_module)
dp: _DemoModule = cast(_DemoModule, _module)

AUTHOR = "SangeethNallamilli"
EMAIL = "355671903+SangeethNallamilli@users.noreply.github.com"
BASE_SHA = "1" * 40
BASE_TREE = "2" * 40
MUTATION_IN = "mutmut==3.8.1\nhypothesis==6.170.15\nsetuptools==84.2.1\n"


def _spec(key: str) -> Any:
    return next(spec for spec in dp.DEMOS if spec.key == key)


def _commit_message(commit: Mapping[str, object]) -> str:
    message = commit.get("message")
    assert isinstance(message, str)
    return message


class FakeGitHub:
    """In-memory subset of the GitHub API used by demo_prs.py (GET/POST only)."""

    def __init__(self) -> None:
        self.labels: dict[str, dict[str, object]] = {}
        self.refs: dict[str, dict[str, object]] = {
            "release/develop": {"ref": "refs/heads/release/develop", "object": {"sha": BASE_SHA}}
        }
        self.commits: dict[str, dict[str, object]] = {
            BASE_SHA: {"sha": BASE_SHA, "tree": {"sha": BASE_TREE}, "message": "base"}
        }
        self.contents: dict[str, str] = {"requirements/mutation.in": MUTATION_IN}
        self.pulls: list[dict[str, object]] = []
        self.issue_labels: dict[int, set[str]] = {}
        self.calls: list[tuple[str, str, object]] = []
        self._counter = 100

    def _new_sha(self) -> str:
        self._counter += 1
        return f"{self._counter:040x}"

    def _error_404(self, endpoint: str) -> Any:
        raise dp.DemoError(f"gh api failed (exit 1): Not Found (HTTP 404) for {endpoint}")

    def __call__(self, args: Sequence[str], stdin: bytes | None = None) -> bytes:
        method = "GET"
        if "-X" in args:
            method = str(args[list(args).index("-X") + 1])
        endpoint = str(args[-1])
        payload: object = json.loads(stdin.decode("utf-8")) if stdin else None
        self.calls.append((method, endpoint, payload))
        if method not in {"GET", "POST"}:
            raise AssertionError(f"demo_prs made a non-GET/POST request: {method} {endpoint}")
        path, _, query = endpoint.partition("?")
        repo_prefix = "/repos/example/repo"
        assert path.startswith(repo_prefix), endpoint
        path = path[len(repo_prefix) :]
        data: object
        if method == "GET":
            if path == "/labels":
                params = urllib.parse.parse_qs(query)
                page = max(1, int(params.get("page", ["1"])[0]))
                per_page = max(1, int(params.get("per_page", ["100"])[0]))
                labels = list(self.labels.values())
                start = (page - 1) * per_page
                data = labels[start : start + per_page]
            elif path.startswith("/git/ref/heads/"):
                branch = path[len("/git/ref/heads/") :]
                if branch not in self.refs:
                    return self._error_404(endpoint)
                data = self.refs[branch]
            elif path.startswith("/git/commits/"):
                sha = path[len("/git/commits/") :]
                if sha not in self.commits:
                    return self._error_404(endpoint)
                data = self.commits[sha]
            elif path.startswith("/contents/"):
                file_path = path[len("/contents/") :]
                if file_path not in self.contents:
                    return self._error_404(endpoint)
                data = {
                    "content": base64.b64encode(self.contents[file_path].encode()).decode(),
                    "encoding": "base64",
                }
            elif path == "/pulls":
                params = urllib.parse.parse_qs(query)
                head = params.get("head", [""])[0]
                base = params.get("base", [""])[0]
                data = [
                    pr
                    for pr in self.pulls
                    if f"example:{pr['head']}" == head and pr["base"] == base
                ]
            elif path.startswith("/issues/") and path.endswith("/labels"):
                number = int(path.split("/")[2])
                data = [{"name": name} for name in sorted(self.issue_labels.get(number, set()))]
            else:
                raise AssertionError(f"unexpected GET {endpoint}")
        elif path == "/labels":
            assert isinstance(payload, dict)
            name = str(payload["name"])
            self.labels[name] = {"name": name, "color": payload["color"]}
            data = self.labels[name]
        elif path == "/git/blobs":
            assert isinstance(payload, dict)
            data = {"sha": self._new_sha()}
        elif path == "/git/trees":
            assert isinstance(payload, dict)
            data = {"sha": self._new_sha()}
        elif path == "/git/commits":
            assert isinstance(payload, dict)
            sha = self._new_sha()
            self.commits[sha] = {"sha": sha, **payload}
            data = self.commits[sha]
        elif path == "/git/refs":
            assert isinstance(payload, dict)
            ref = str(payload["ref"])
            branch = ref.removeprefix("refs/heads/")
            self.refs[branch] = {"ref": ref, "object": {"sha": payload["sha"]}}
            data = self.refs[branch]
        elif path == "/pulls":
            assert isinstance(payload, dict)
            number = len(self.pulls) + 1
            pr = {"number": number, "html_url": f"https://example.test/pull/{number}", **payload}
            self.pulls.append(pr)
            self.issue_labels[number] = set()
            data = pr
        elif path.startswith("/issues/") and path.endswith("/labels"):
            assert isinstance(payload, dict)
            number = int(path.split("/")[2])
            self.issue_labels.setdefault(number, set()).update(
                str(label) for label in payload["labels"]
            )
            data = [{"name": name} for name in sorted(self.issue_labels[number])]
        else:
            raise AssertionError(f"unexpected POST {endpoint}")
        return json.dumps(data).encode("utf-8")


def test_dry_run_makes_no_network_calls(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> bytes:
        raise AssertionError("dry-run called gh")

    monkeypatch.setattr(dp, "_gh", forbidden)
    assert dp.main([]) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out
    for phrase in (
        "ci-demo PR 'action pin'",
        "ci-demo PR 'dependency pin'",
        "ci-demo PR 'DCO'",
        "ci-demo PR 'benchmark slowdown'",
    ):
        assert phrase in out
    assert "pending" in out


def test_apply_requires_author_and_valid_repo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(dp, "_gh", lambda *a, **k: (_ for _ in ()).throw(AssertionError("gh")))
    assert dp.main(["--apply"]) == 1
    assert "--author-name" in capsys.readouterr().err
    assert (
        dp.main(["--apply", "--author-name", AUTHOR, "--author-email", EMAIL, "--repo", "bad"]) == 1
    )
    assert "invalid repository" in capsys.readouterr().err


def test_demo_specs_satisfy_safety_invariants() -> None:
    dp.validate_specs(dp.DEMOS)
    keys = [spec.key for spec in dp.DEMOS]
    assert keys == [
        "action-pin",
        "action-pin-control",
        "dependency-pin",
        "dependency-pin-control",
        "dco",
        "dco-control",
        "benchmark-slowdown",
    ]
    for spec in dp.DEMOS:
        assert "do-not-merge" in spec.labels
        assert "DO NOT MERGE" in spec.body


def test_action_pin_demo_is_safe_and_control_is_pinned() -> None:
    failing = _spec("action-pin")
    control = _spec("action-pin-control")
    assert failing.writes[0][0] == ".github/workflows/ci-demo-action-pin.yml"
    fail_text = failing.writes[0][1]
    assert "workflow_dispatch:" in fail_text
    assert "pull_request" not in fail_text and "\n  push:" not in fail_text
    assert "uses: actions/checkout@v4" in fail_text
    assert "actions/" in fail_text and "evil/" not in fail_text
    control_text = control.writes[0][1]
    assert "workflow_dispatch:" in control_text and "pull_request" not in control_text
    assert "@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1" in control_text


def test_dependency_pin_demo_only_edits_the_uninstalled_mutation_input() -> None:
    failing = _spec("dependency-pin")
    control = _spec("dependency-pin-control")
    assert dict(failing.appends) == {"requirements/mutation.in": "requests\n"}
    assert all(not path.endswith(".txt") for path, _ in failing.appends)
    assert not any("requirements/" in path for path, _ in failing.writes)
    control_text = control.appends[0][1]
    assert all(
        not line.strip() or line.lstrip().startswith("#") for line in control_text.splitlines()
    )


def test_dco_demo_is_unsigned_and_control_signs_off() -> None:
    failing = _spec("dco")
    control = _spec("dco-control")
    assert failing.signed_off is False
    assert "signed-off-by:" not in failing.commit_message.lower()
    assert control.signed_off is True
    assert "signed-off-by:" not in control.commit_message.lower()
    # The sign-off trailer is appended only by _commit_message for signed specs.
    assert failing.signed_off is False and control.signed_off is True


def test_validate_specs_rejects_unsafe_mutations() -> None:
    base = dp.DEMOS
    unpinned = (
        "on:\n  workflow_dispatch:\njobs:\n  x:\n    steps:\n      - uses: actions/checkout@v4\n"
    )
    pinned = (
        "on:\n  workflow_dispatch:\njobs:\n  x:\n    steps:\n"
        f"      - uses: actions/checkout@{'a' * 40} # v1\n"
    )
    cases = [
        (0, dataclasses.replace(base[0], labels=("ci-demo",))),
        (0, dataclasses.replace(base[0], body="demo")),
        (
            0,
            dataclasses.replace(
                base[0], writes=((".github/workflows/x.yml", "on:\n  pull_request:\njobs: {}\n"),)
            ),
        ),
        (
            0,
            dataclasses.replace(
                base[0],
                writes=(
                    (
                        ".github/workflows/x.yml",
                        "on:\n  workflow_dispatch:\njobs:\n  x:\n    steps:\n"
                        "      - uses: evil/action@v1\n",
                    ),
                ),
            ),
        ),
        (0, dataclasses.replace(base[0], writes=((".github/workflows/x.yml", pinned),))),
        (
            1,
            dataclasses.replace(base[1], writes=((".github/workflows/x.yml", unpinned),)),
        ),
        (2, dataclasses.replace(base[2], appends=(("requirements/dev.txt", "requests\n"),))),
        (2, dataclasses.replace(base[2], appends=(("requirements/dev.in", "requests\n"),))),
        (4, dataclasses.replace(base[4], signed_off=True)),
        (5, dataclasses.replace(base[5], signed_off=False)),
        (3, dataclasses.replace(base[3], appends=(("requirements/mutation.in", "requests\n"),))),
        (6, dataclasses.replace(base[6], writes=(("ci-demo/x.txt", "x\n"),))),
    ]
    for index, mutant in cases:
        specs = list(base)
        specs[index] = mutant
        with pytest.raises(ValueError):
            dp.validate_specs(tuple(specs))


def test_ensure_labels_reads_every_page(monkeypatch: pytest.MonkeyPatch) -> None:
    gh = FakeGitHub()
    for index in range(100):
        name = f"filler-{index:03d}"
        gh.labels[name] = {"name": name}
    gh.labels["do-not-merge"] = {"name": "do-not-merge"}
    monkeypatch.setattr(dp, "_gh", gh)
    created = dp._ensure_labels("example/repo")
    assert created == ["ci-demo", "ci-demo-control"]
    label_gets = [
        endpoint
        for method, endpoint, _payload in gh.calls
        if method == "GET" and "/labels?" in endpoint
    ]
    assert any("page=1" in endpoint for endpoint in label_gets)
    assert any("page=2" in endpoint for endpoint in label_gets)
    assert "do-not-merge" in gh.labels
    assert len(gh.labels) == 103


def test_apply_creates_missing_labels_branches_prs_and_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gh = FakeGitHub()
    monkeypatch.setattr(dp, "_gh", gh)
    results = dp.apply_demos(
        "example/repo", "release/develop", author_name=AUTHOR, author_email=EMAIL
    )
    assert len(results) == 8  # labels line + 6 authored demos + pending benchmark line
    assert results[-1].endswith("(skipped)")
    assert set(gh.labels) == {"ci-demo", "ci-demo-control", "do-not-merge"}
    expected_branches = {
        "ci-demo/action-pin",
        "ci-demo/action-pin-control",
        "ci-demo/dependency-pin",
        "ci-demo/dependency-pin-control",
        "ci-demo/dco",
        "ci-demo/dco-control",
    }
    assert set(gh.refs) == {"release/develop", *expected_branches}
    assert len(gh.pulls) == 6
    assert all("DO NOT MERGE" in str(pr["body"]) for pr in gh.pulls)
    assert all(pr["base"] == "release/develop" for pr in gh.pulls)
    pr_by_head = {str(pr["head"]): pr for pr in gh.pulls}
    assert gh.issue_labels[int(str(pr_by_head["ci-demo/action-pin"]["number"]))] == {
        "ci-demo",
        "do-not-merge",
    }
    assert gh.issue_labels[int(str(pr_by_head["ci-demo/action-pin-control"]["number"]))] == {
        "ci-demo-control",
        "do-not-merge",
    }
    # Commit messages: only the DCO failing demo lacks Signed-off-by.
    for branch in expected_branches:
        sha = str(gh.refs[branch]["object"]["sha"])
        message = _commit_message(gh.commits[sha])
        signed = "signed-off-by:" in message.lower()
        assert signed == (branch != "ci-demo/dco"), branch
        assert message.count("Signed-off-by:") == (0 if branch == "ci-demo/dco" else 1)
    # The dependency demo append was computed from the base content.
    tree_calls = [payload for m, e, payload in gh.calls if m == "POST" and e.endswith("/git/trees")]
    assert len(tree_calls) == 6
    blob_calls = [payload for m, e, payload in gh.calls if m == "POST" and e.endswith("/git/blobs")]
    appended = [p for p in blob_calls if isinstance(p, dict) and "requests" in str(p["content"])]
    assert len(appended) == 1 and "mutation.in" not in appended[0]
    assert MUTATION_IN + "requests\n" in [
        str(p["content"]) for p in blob_calls if isinstance(p, dict)
    ]
    assert all(m not in {"DELETE", "PATCH", "PUT"} for m, _e, _p in gh.calls)

    # Re-running the apply makes zero write calls.
    gh.calls.clear()
    results2 = dp.apply_demos(
        "example/repo", "release/develop", author_name=AUTHOR, author_email=EMAIL
    )
    assert "all present" in results2[0]
    assert all(method == "GET" for method, _e, _p in gh.calls)
    assert len(gh.pulls) == 6


def test_apply_repairs_missing_label_without_touching_existing_branch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gh = FakeGitHub()
    monkeypatch.setattr(dp, "_gh", gh)
    dp.apply_demos("example/repo", "release/develop", author_name=AUTHOR, author_email=EMAIL)
    pr_number = next(iter(gh.issue_labels))
    gh.issue_labels[pr_number].discard("do-not-merge")
    before_refs = {k: v for k, v in gh.refs.items()}
    before_pulls = list(gh.pulls)
    gh.calls.clear()
    dp.apply_demos("example/repo", "release/develop", author_name=AUTHOR, author_email=EMAIL)
    writes = [(m, e) for m, e, _p in gh.calls if m == "POST"]
    assert writes == [(m, e) for m, e in writes if e.endswith(f"/issues/{pr_number}/labels")]
    assert len(writes) == 1
    assert "do-not-merge" in gh.issue_labels[pr_number]
    assert gh.refs == before_refs
    assert gh.pulls == before_pulls


def test_benchmark_branch_opens_labelled_pr_without_authoring_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gh = FakeGitHub()
    gh.refs["t-n2.3/slowdown"] = {
        "ref": "refs/heads/t-n2.3/slowdown",
        "object": {"sha": "9" * 40},
    }
    monkeypatch.setattr(dp, "_gh", gh)
    results = dp.apply_demos(
        "example/repo",
        "release/develop",
        author_name=AUTHOR,
        author_email=EMAIL,
        benchmark_branch="t-n2.3/slowdown",
    )
    assert any(
        "ci-demo PR 'benchmark slowdown': existing benchmark branch" in line for line in results
    )
    slowdown = [pr for pr in gh.pulls if pr["head"] == "t-n2.3/slowdown"]
    assert len(slowdown) == 1 and slowdown[0]["base"] == "release/develop"
    assert gh.issue_labels[int(str(slowdown[0]["number"]))] == {"ci-demo", "do-not-merge"}
    # The benchmark demo created no commit or ref for its branch.
    assert gh.refs["t-n2.3/slowdown"]["object"] == {"sha": "9" * 40}
    assert not any(
        m == "POST" and e.endswith("/git/refs") and "slowdown" in str(p) for m, e, p in gh.calls
    )
    # A missing benchmark branch fails closed.
    with pytest.raises(ValueError, match="does not exist"):
        dp.apply_demos(
            "example/repo",
            "release/develop",
            author_name=AUTHOR,
            author_email=EMAIL,
            benchmark_branch="t-n2.3/missing",
        )


def test_releasing_doc_names_all_traceability_demo_phrases_and_gate_status() -> None:
    text = RELEASING.read_text(encoding="utf-8")
    for phrase in (
        "ci-demo PR 'action pin'",
        "ci-demo PR 'dependency pin'",
        "ci-demo PR 'DCO'",
        "ci-demo PR 'benchmark slowdown'",
    ):
        assert phrase in text, phrase
    for needle in (
        "DO NOT MERGE",
        "do-not-merge",
        "ci-demo-control",
        "scripts/ci/demo_prs.py",
        "--apply",
        "approval",
        "pending",
        "never installed",
        "workflow_dispatch",
    ):
        assert needle.lower() in text.lower(), needle
