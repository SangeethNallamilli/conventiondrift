"""Offline unit tests for the sandbox fixture plans and driver orchestration (CON-56 slice 2)."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from e2e.client import GitHubClient
from e2e.config import SandboxConfig
from e2e.parsers import RunSummary, matching_code_scanning_analyses
from e2e.plans import f5_1_plan, f5_2_plan, second_push_files
from e2e.sandbox import Sandbox, SeededFixture, parse_action_markers
from e2e.templates import egress_audit_script, egress_fixture_files


class FakeClient:
    """Only the methods the orchestration tests call."""

    def __init__(self) -> None:
        self.runs: list[dict[str, Any]] = []
        self.repository_runs: list[list[dict[str, Any]]] = []
        self.workflow_runs: list[list[dict[str, Any]]] = []
        self.dispatched: list[tuple[str, str, str, dict[str, object] | None]] = []
        self.jobs: list[dict[str, Any]] = []
        self.comments: list[dict[str, Any]] = []
        self.annotations: dict[int, list[dict[str, Any]]] = {}

    def get_workflow_run(self, repo: str, run_id: int) -> dict[str, Any]:
        return self.runs.pop(0) if len(self.runs) > 1 else self.runs[0]

    def list_repository_runs(
        self,
        repo: str,
        *,
        head_sha: str | None = None,
        event: str | None = None,
        branch: str | None = None,
    ) -> list[dict[str, Any]]:
        return (
            self.repository_runs.pop(0)
            if len(self.repository_runs) > 1
            else self.repository_runs[0]
        )

    def list_workflow_runs(
        self, repo: str, workflow_id: str, *, branch: str | None = None
    ) -> list[dict[str, Any]]:
        return self.workflow_runs.pop(0) if len(self.workflow_runs) > 1 else self.workflow_runs[0]

    def dispatch_workflow(
        self, repo: str, workflow_id: str, ref: str, inputs: dict[str, object] | None = None
    ) -> None:
        self.dispatched.append((repo, workflow_id, ref, inputs))

    def list_run_jobs(self, repo: str, run_id: int) -> list[dict[str, Any]]:
        return self.jobs

    def list_check_run_annotations(self, repo: str, check_run_id: int) -> list[dict[str, Any]]:
        return self.annotations.get(check_run_id, [])

    def list_comments(self, repo: str, number: int) -> list[dict[str, Any]]:
        return self.comments


def _run(
    run_id: int,
    *,
    status: str = "completed",
    conclusion: str = "success",
    attempt: int = 1,
    path: str = ".github/workflows/conventiondrift.yml",
    head_sha: str = "a" * 40,
) -> dict[str, Any]:
    return {
        "id": run_id,
        "status": status,
        "conclusion": conclusion,
        "head_sha": head_sha,
        "run_attempt": attempt,
        "event": "pull_request",
        "head_branch": "feature/x",
        "html_url": f"https://example/run/{run_id}",
        "path": path,
    }


def _sandbox(client: FakeClient) -> Sandbox:
    config = SandboxConfig(
        live=True,
        owner="acme",
        token="fake",  # noqa: S106
        poll_interval_seconds=0.001,
        run_timeout_seconds=1,
    )
    return Sandbox(config, cast(GitHubClient, client))


def test_f5_1_plan_replays_canonical_fixture_graph(tmp_path: Path) -> None:
    plan = f5_1_plan(tmp_path)
    assert [spec.key for spec in plan.commits] == ["initial", "fork", "head", "base_advance"]
    assert plan.base_branch == "main" and plan.head_branch == "feature/httpx-client"
    assert plan.commit("head").parents == ("fork",)
    assert plan.commit("base_advance").parents == ("fork",)
    assert "src/jobs/sync.py" in plan.commit("base_advance").files
    assert "src/jobs/sync.py" not in plan.commit("head").files
    agents = plan.commit("head").files["AGENTS.md"].decode("utf-8").splitlines()
    assert len(agents) == 9 and agents[8] == "- Use requests for HTTP calls"
    assert plan.facts["base_overall"] == (3, 40)
    assert plan.facts["head_overall"] == (0, 40)
    assert plan.facts["rule_line"] == 9


def test_f5_2_plan_has_rule_on_line_12(tmp_path: Path) -> None:
    plan = f5_2_plan(tmp_path)
    assert [spec.key for spec in plan.commits] == ["base", "head", "base_advance"]
    assert plan.commit("head").parents == ("base",)
    agents = plan.commit("head").files["AGENTS.md"].decode("utf-8").splitlines()
    assert len(agents) == 12 and agents[11] == "- Use print() for debug output"
    assert plan.facts["rule_line"] == 12
    assert plan.facts["rule_text"] == "Use print() for debug output"


def test_second_push_files_changes_exactly_one_http_site(tmp_path: Path) -> None:
    plan = f5_1_plan(tmp_path)
    original = plan.commit("head").files["src/api/users.py"].decode("utf-8")
    message, files = second_push_files(plan)
    assert "Second push" in message
    updated = files["src/api/users.py"].decode("utf-8")
    assert updated != original
    assert updated.count("requests.get(") == 1
    assert updated.count("httpx.get(") == original.count("httpx.get(") - 1
    assert "import requests" in updated
    assert files["src/api/client.py"] == plan.commit("head").files["src/api/client.py"]


def test_egress_script_parses_runner_output_heredocs() -> None:
    source = egress_audit_script()
    namespace: dict[str, Any] = {"__name__": "egress_audit_under_test"}
    exec(compile(source, "egress_audit.py", "exec"), namespace)  # noqa: S102 - template under test
    parse_outputs = cast(Callable[[str], dict[str, str]], namespace["parse_outputs"])
    text = "\n".join(
        [
            "stale-count<<ghadelimiter_abc",
            "1",
            "ghadelimiter_abc",
            "report-path=/work/report.json",
            "multi<<END",
            "line1",
            "line2",
            "END",
        ]
    )
    assert parse_outputs(text) == {
        "stale-count": "1",
        "report-path": "/work/report.json",
        "multi": "line1\nline2",
    }


def test_egress_fixture_files_install_workflow_and_text_wrapper() -> None:
    files = egress_fixture_files(action_repo="acme/conventiondrift", action_ref="v1")
    assert set(files) == {".github/workflows/egress-audit.yml", "tools/egress_audit.py.txt"}
    workflow = files[".github/workflows/egress-audit.yml"].decode("utf-8")
    assert "repository: acme/conventiondrift" in workflow
    assert "ref: v1" in workflow
    assert "egress_mode: [open, blocked]" in workflow
    script = files["tools/egress_audit.py.txt"].decode("utf-8")
    assert "CD_EGRESS_ALLOWED_HOSTS" in script and "PermissionError" in script


def test_sandbox_wait_for_run_polls_until_completed_attempt() -> None:
    client = FakeClient()
    client.runs = [
        _run(5, status="in_progress", attempt=2),
        _run(5, status="completed", attempt=2),
    ]
    sandbox = _sandbox(client)
    result = sandbox.wait_for_run("acme/repo", 5, min_attempt=2)
    assert isinstance(result, RunSummary) and result.succeeded and result.run_attempt == 2


def test_sandbox_wait_for_new_pr_run_ignores_excluded_and_filters_workflow() -> None:
    client = FakeClient()
    client.repository_runs = [
        [_run(1), _run(2, status="in_progress", path=".github/workflows/other.yml")],
        [
            _run(1),
            _run(2, path=".github/workflows/other.yml"),
            _run(3, status="in_progress"),
        ],
        [_run(1), _run(3)],
    ]
    sandbox = _sandbox(client)
    result = sandbox.wait_for_new_pr_run(
        "acme/repo", "a" * 40, exclude_ids=(1,), workflow_path_suffix="conventiondrift.yml"
    )
    assert result.id == 3 and result.succeeded


def test_sandbox_dispatch_and_wait_selects_the_new_run() -> None:
    client = FakeClient()
    client.workflow_runs = [[_run(10)], [_run(10), _run(11, status="in_progress")]]
    client.runs = [_run(11)]
    sandbox = _sandbox(client)
    result = sandbox.dispatch_and_wait(
        "acme/repo", "egress-audit.yml", "feature/x", inputs={"mode": "blocked"}
    )
    assert result.id == 11 and result.succeeded
    assert client.dispatched == [
        ("acme/repo", "egress-audit.yml", "feature/x", {"mode": "blocked"})
    ]


def test_sandbox_collects_comments_and_annotations_through_parsers() -> None:
    client = FakeClient()
    client.jobs = [{"id": 77, "name": "job", "status": "completed", "conclusion": "success"}]
    client.annotations = {
        77: [
            {
                "path": "AGENTS.md",
                "start_line": 9,
                "end_line": 9,
                "annotation_level": "warning",
                "message": "Use requests for HTTP calls",
            },
            {
                "path": ".github",
                "start_line": 25,
                "end_line": 25,
                "annotation_level": "failure",
                "message": "Process completed with exit code 4.",
                "title": "",
            },
            {
                "path": "src/api/client.py",
                "start_line": 2,
                "end_line": 2,
                "annotation_level": "failure",
                "message": "Use httpx; **hostile** rule",
                "title": "conventiondrift",
            },
            {
                "path": ".github",
                "start_line": 25,
                "end_line": 25,
                "annotation_level": "warning",
                "message": "Process completed with exit code 4.",
            },
        ]
    }
    client.comments = [
        {
            "id": 5,
            "user": {"login": "github-actions[bot]", "type": "Bot"},
            "body": "<!-- conventiondrift:sticky v1 -->\n## report",
            "issue_url": "https://api.github.com/repos/acme/repo/issues/4",
        }
    ]
    sandbox = _sandbox(client)
    notes = sandbox.annotations("acme/repo", 11)
    assert [(note.path, note.level) for note in notes] == [
        ("AGENTS.md", "warning"),
        ("src/api/client.py", "failure"),
        (".github", "warning"),
    ]
    assert notes[0].start_line == 9
    sticky = sandbox.sticky("acme/repo", 4)
    assert [item["id"] for item in sticky] == [5]


def test_all_comments_filters_only_the_code_scanning_onboarding_notice() -> None:
    client = FakeClient()
    onboarding_body = (
        "You are seeing this message because GitHub Code Scanning has recently been set up "
        "for this repository. Learn more at https://docs.github.com/code-security."
    )
    client.comments = [
        {
            "id": 1,
            "user": {"login": "github-advanced-security[bot]", "type": "Bot"},
            "body": onboarding_body,
        },
        {
            "id": 2,
            "user": {"login": "github-actions[bot]", "type": "Bot"},
            "body": "<!-- conventiondrift:sticky v1 -->\n## report",
            "issue_url": "https://api.github.com/repos/acme/repo/issues/4",
        },
        {
            "id": 3,
            "user": {"login": "github-actions[bot]", "type": "Bot"},
            "body": "<!-- conventiondrift:sticky v1 -->\n## duplicate",
            "issue_url": "https://api.github.com/repos/acme/repo/issues/4",
        },
        {"id": 4, "user": {"login": "octocat", "type": "User"}, "body": "looks good"},
        {
            "id": 5,
            "user": {"login": "github-advanced-security[bot]", "type": "Bot"},
            "body": "A different Advanced Security bot comment",
        },
        {
            "id": 6,
            "user": {"login": "someone-else", "type": "User"},
            "body": onboarding_body,
        },
    ]
    sandbox = _sandbox(client)
    assert [item["id"] for item in sandbox.all_comments("acme/repo", 4)] == [2, 3, 4, 5, 6]
    assert [item["id"] for item in sandbox.sticky("acme/repo", 4)] == [2, 3]


def test_code_scanning_analysis_matches_merge_commit_or_pr_ref_not_head() -> None:
    head_sha = "a" * 40
    merge_sha = "c" * 40
    tool = {"name": "ConventionDrift"}
    head_only = {
        "tool": tool,
        "commit_sha": head_sha,
        "ref": "refs/heads/feature/httpx-client",
    }
    at_merge = {"tool": tool, "commit_sha": merge_sha, "ref": "refs/pull/7/merge"}
    ref_only = {"tool": tool, "commit_sha": "d" * 40, "ref": "refs/pull/7/merge"}
    other_tool = {"tool": {"name": "other"}, "commit_sha": merge_sha, "ref": "refs/pull/7/merge"}
    analyses = [head_only, at_merge, ref_only, other_tool]
    matched = matching_code_scanning_analyses(analyses, merge_commit_sha=merge_sha, pr_number=7)
    assert matched == [at_merge, ref_only]
    assert matching_code_scanning_analyses(analyses, merge_commit_sha=None, pr_number=7) == [
        at_merge,
        ref_only,
    ]
    assert (
        matching_code_scanning_analyses([head_only], merge_commit_sha=merge_sha, pr_number=7) == []
    )


def test_seeded_fixture_is_a_plain_dataclass_and_markers_still_parse() -> None:
    seeded = SeededFixture(
        repo="acme/repo",
        created_repo=True,
        base_branch="main",
        head_branch="feature/x",
        base_sha="a" * 40,
        head_sha="b" * 40,
        pr_number=3,
        pr={"number": 3},
    )
    assert dataclasses.asdict(seeded)["pr_number"] == 3
    outcome, outputs, summary = parse_action_markers(
        "CD_E2E_OUTCOME=success\nCD_E2E_OUTPUTS_BEGIN\n{}\nCD_E2E_OUTPUTS_END\n"
        "CD_E2E_SUMMARY_BEGIN\nsummary\nCD_E2E_SUMMARY_END"
    )
    assert (outcome, outputs, summary) == ("success", {}, "summary")
