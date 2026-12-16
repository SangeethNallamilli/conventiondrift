"""Offline unit tests for CON-56 slice 3 sandbox helpers, templates and plans."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, cast

import pytest

from conventiondrift._vendor import yaml
from e2e.checks import DEPENDABOT_READ_ONLY_LINE, FORK_READ_ONLY_LINE, skip_missing_resource
from e2e.client import GitHubClient
from e2e.config import MATRIX_RUNNERS, SandboxConfig, SandboxConfigError
from e2e.http import HttpResponse
from e2e.parsers import DriverError
from e2e.plans import (
    CommitSpec,
    FixturePlan,
    expression_injection_plan,
    hostile_markdown_plan,
    injection_plan,
    trigger_matrix_plan,
)
from e2e.sandbox import Sandbox
from e2e.security import (
    BRANCH_BACKTICK,
    BRANCH_DOLLAR,
    HOSTILE_PATH,
    HOSTILE_RULE,
    INJECT_PATH,
    INJECT_RULE,
    N3_14_PATH,
    N3_14_RULE,
    N3_15_IDENTIFIERS,
    REGULAR_RULE,
    SR004_SENTINEL,
    TMP_MARKERS,
    booby_trap_files,
    extract_json_marker,
    rendered_html_problems,
    shadow_package_files,
    summary_missing_strings,
    token_like_values,
    trigger_matrix_env,
    trigger_matrix_files,
    unescape_sarif_text,
    visible_rendered_text,
)
from e2e.templates import (
    MIN_PERMISSIONS,
    TemplateError,
    render_artifact_action_workflow,
    render_injection_command_workflow,
    render_injection_n314_workflow,
    render_labeled_action_workflow,
    render_no_execution_workflow,
    render_prt_workflow,
    render_shadow_package_workflow,
    render_trigger_matrix_workflow,
)

_PLACEHOLDER = re.compile(r"\{\{[A-Z][A-Z0-9_]*\}\}")
REPO = "acme/demo"
TOKEN = "fake-bot-token-0000"  # noqa: S105 - obviously fake test value


def _json(payload: object, status: int = 200) -> HttpResponse:
    return HttpResponse(status, {"content-type": "application/json"}, json.dumps(payload).encode())


class RecordingTransport:
    def __init__(self, handler: Any) -> None:
        self.handler = handler
        self.requests: list[Any] = []

    def send(self, request: Any) -> HttpResponse:
        self.requests.append(request)
        return cast(HttpResponse, self.handler(request))

    def fetch_external(self, url: str) -> HttpResponse:
        raise AssertionError(url)

    def download_artifact(self, repo: str, run_id: int, artifact: Any, dest: Path) -> list[Path]:
        raise NotImplementedError


# --------------------------------------------------------------------------- config


def test_config_slice3_defaults_and_environment_overrides() -> None:
    default = SandboxConfig.from_env({})
    assert default.fork_owner == "conventiondrift-forks"
    assert default.bot_token is None
    assert default.bot_login == "conventiondrift-e2e-bot[bot]"
    assert default.bot_repo == ""
    assert default.matrix_runners == MATRIX_RUNNERS
    assert len(MATRIX_RUNNERS) == 4

    configured = SandboxConfig.from_env(
        {
            "CD_E2E_SANDBOX_OWNER": "acme",
            "CD_E2E_BOT_TOKEN": TOKEN,
            "CD_E2E_BOT_LOGIN": "my-bot[bot]",
            "CD_E2E_FORK_OWNER": "acme-forks",
        }
    )
    assert configured.bot_token == TOKEN
    assert configured.bot_login == "my-bot[bot]"
    assert configured.bot_repo == "acme/e2e-main"
    assert configured.fork_owner == "acme-forks"
    assert TOKEN not in repr(configured)


def test_config_rejects_invalid_fork_owner_bot_login_and_bot_repo() -> None:
    for env in (
        {"CD_E2E_FORK_OWNER": "bad owner!"},
        {"CD_E2E_BOT_LOGIN": "not-a-bot"},
        {"CD_E2E_BOT_REPO": "not-a-repo"},
    ):
        with pytest.raises(SandboxConfigError):
            SandboxConfig.from_env(env)


def test_resource_skip_reason_is_named_and_mentions_guard() -> None:
    with pytest.raises(pytest.skip.Exception) as caught:
        skip_missing_resource("CD_E2E_BOT_TOKEN is required")
    message = str(caught.value)
    assert "Set T sandbox resource not configured; CON-28/T-038" in message
    assert "CD_E2E_BOT_TOKEN" in message
    assert "fork pull request" in FORK_READ_ONLY_LINE
    assert "Dependabot" in DEPENDABOT_READ_ONLY_LINE


# --------------------------------------------------------------------------- client


def test_client_fork_pull_comments_labels_and_approval() -> None:
    def handler(request: Any) -> HttpResponse:
        path = request.url.split("api.github.com", 1)[1]
        if path.endswith("/forks") and request.method == "POST":
            return _json({"full_name": "acme-forks/demo", "name": "demo"}, 202)
        if "/pulls?" in path and request.method == "GET":
            return _json([{"number": 4, "user": {"login": "dependabot[bot]"}}])
        if "/issues/comments/9" in path and request.method == "GET":
            assert request.headers["Accept"] == "application/vnd.github.full+json"
            return _json({"id": 9, "body_html": "<p>ok</p>"})
        if path.endswith("/labels") and request.method == "POST":
            body = json.loads(request.body)
            if "labels" in body:
                return _json([{"name": "e2e"}])
            return _json({"name": "e2e", "color": "ededed"}, 201)
        if path.endswith("/approve") and request.method == "POST":
            return HttpResponse(201, {}, b"")
        raise AssertionError(f"{request.method} {path}")

    transport = RecordingTransport(handler)
    client = GitHubClient(cast(Any, transport), token="fake")  # noqa: S106 - fake
    forked = client.create_fork("acme/demo", organization="acme-forks")
    assert forked["full_name"] == "acme-forks/demo"
    fork_body = json.loads(transport.requests[0].body)
    assert fork_body == {"default_branch_only": False, "organization": "acme-forks"}
    assert client.list_pull_requests(REPO) == [{"number": 4, "user": {"login": "dependabot[bot]"}}]
    assert "state=open" in transport.requests[1].url
    assert client.get_issue_comment(REPO, 9)["body_html"] == "<p>ok</p>"
    assert client.create_label(REPO, "e2e")["name"] == "e2e"
    assert client.add_issue_labels(REPO, 4, ["e2e"]) == [{"name": "e2e"}]
    client.approve_workflow_run(REPO, 77)
    assert transport.requests[-1].url.endswith("/repos/acme/demo/actions/runs/77/approve")


# --------------------------------------------------------------------------- sandbox lifecycle


class LifecycleClient:
    def __init__(self) -> None:
        self.deleted: list[str] = []
        self.fail: set[str] = set()
        self.created: list[dict[str, Any]] = []
        self.git_refs: dict[str, tuple[str, str]] = {}
        self.pulls: list[dict[str, Any]] = []
        self.pr_client_pulls: list[dict[str, Any]] = []
        self.runs: list[dict[str, Any]] = []
        self.repository_runs: list[list[dict[str, Any]]] = []
        self.events: list[str | None] = []
        self.approved: list[int] = []
        self.owner_type = "Organization"
        self.fork_payload: dict[str, Any] = {"name": "demo"}
        self.repo_info: dict[str, Any] = {}

    def create_repo(self, owner: str, name: str, **_: Any) -> dict[str, Any]:
        full = f"{owner}/{name}"
        self.created.append({"full_name": full})
        return {"full_name": full}

    def create_commit_with_files(
        self, repo: str, files: Any, message: str, *, parents: Any = (), **_: Any
    ) -> str:
        del files, message
        return f"{len(parents) + 1}" * 40

    def delete_repo(self, repo: str) -> None:
        self.deleted.append(repo)
        if repo in self.fail:
            raise RuntimeError("delete failed")

    def get_owner(self, owner: str) -> dict[str, Any]:
        return {"login": owner, "type": self.owner_type}

    def create_fork(self, repo: str, *, organization: str | None = None) -> dict[str, Any]:
        assert repo == "acme/cd-e2e-x"
        assert organization == "conventiondrift-forks"
        return self.fork_payload

    def get_repo(self, repo: str) -> dict[str, Any]:
        return {"full_name": repo, **self.repo_info}

    def get_ref(self, repo: str, ref: str) -> dict[str, Any]:
        return {"ref": ref}

    def create_blob(self, repo: str, data: bytes) -> str:
        return "b" * 40

    def create_tree(self, repo: str, entries: Any, *, base_tree: str | None = None) -> str:
        del entries
        assert base_tree is None
        return "t" * 40

    def create_commit(self, repo: str, message: str, tree: str, parents: Any, **_: Any) -> str:
        del message
        assert tree == "t" * 40
        return f"{len(parents) + 1}" * 40

    def create_ref(self, repo: str, ref: str, sha: str) -> dict[str, Any]:
        self.git_refs[f"{repo}:{ref}"] = (ref, sha)
        return {"ref": ref, "object": {"sha": sha}}

    def create_pull_request(self, repo: str, **kwargs: Any) -> dict[str, Any]:
        self.pulls.append(kwargs)
        return {"number": len(self.pulls), **kwargs}

    def list_repository_runs(
        self,
        repo: str,
        *,
        head_sha: str | None = None,
        event: str | None = None,
        branch: str | None = None,
    ) -> list[dict[str, Any]]:
        del repo, head_sha, branch
        self.events.append(event)
        return (
            self.repository_runs.pop(0)
            if len(self.repository_runs) > 1
            else self.repository_runs[0]
        )

    def approve_workflow_run(self, repo: str, run_id: int) -> None:
        self.approved.append(run_id)


def _lifecycle_sandbox(client: LifecycleClient) -> Sandbox:
    config = SandboxConfig(
        live=True,
        owner="acme",
        token="fake",  # noqa: S106 - fake
        poll_interval_seconds=0.001,
        run_timeout_seconds=1,
    )
    return Sandbox(config, cast(GitHubClient, client))


def test_sandbox_cleanup_deletes_every_created_repo_best_effort() -> None:
    client = LifecycleClient()
    sandbox = _lifecycle_sandbox(client)
    first, _ = sandbox.repo(slug="one")
    second, _ = sandbox.repo(slug="two")
    assert sandbox.created_repos == (first, second)
    client.fail.add(first)
    sandbox.cleanup_created_repos()
    assert client.deleted == [second, first]
    assert not sandbox.created_repos


def test_sandbox_fork_repo_waits_and_tracks_created_fork() -> None:
    client = LifecycleClient()
    sandbox = _lifecycle_sandbox(client)
    fork, created = sandbox.fork_repo("acme/cd-e2e-x", slug="x")
    assert fork == "conventiondrift-forks/demo"
    assert created is True
    assert sandbox.created_repos == (fork,)
    sandbox.cleanup_created_repos()
    assert client.deleted == [fork]
    client.fork_payload = {"full_name": "someone-else/demo", "name": "demo"}
    with pytest.raises(DriverError, match="not under"):
        sandbox.fork_repo("acme/cd-e2e-x", slug="x")


def test_sandbox_seed_fixture_skips_pr_when_requested_and_uses_custom_branch() -> None:
    client = LifecycleClient()
    sandbox = _lifecycle_sandbox(client)
    spec = CommitSpec(
        key="base",
        message="base",
        files={"AGENTS.md": b"- Use requests for HTTP calls\n"},
        parents=(),
        author_name="A",
        author_email="a@example.invalid",
        author_date="2026-06-15T12:00:00+00:00",
        committer_name="A",
        committer_email="a@example.invalid",
        committer_date="2026-06-15T12:00:00+00:00",
    )
    tiny = FixturePlan(
        name="tiny",
        commits=(spec,),
        base_branch="main",
        head_branch="feature/x",
        base_key="base",
        head_key="base",
        facts={},
    )
    seeded = sandbox.seed_fixture(
        tiny,
        workflow_text="name: x\n",
        head_branch_name=BRANCH_DOLLAR,
        create_pr=False,
    )
    assert seeded.pr_number == 0 and seeded.pr == {}
    assert seeded.head_branch == BRANCH_DOLLAR
    assert client.pulls == []
    assert f"{seeded.repo}:refs/heads/{BRANCH_DOLLAR}" in client.git_refs


def test_sandbox_wait_for_new_pr_run_passes_event_and_approves_fork_run() -> None:
    client = LifecycleClient()
    client.repository_runs = [
        [
            {
                "id": 9,
                "status": "completed",
                "conclusion": "success",
                "head_sha": "a" * 40,
                "run_attempt": 1,
                "event": "pull_request",
                "head_branch": "feature/x",
                "html_url": "https://example/run/9",
                "path": ".github/workflows/conventiondrift.yml",
            }
        ]
    ]
    sandbox = _lifecycle_sandbox(client)
    run = sandbox.wait_for_new_pr_run(
        "acme/demo", "a" * 40, approve=True, workflow_path_suffix="conventiondrift.yml"
    )
    assert run.id == 9 and run.succeeded
    assert client.events == ["pull_request"]
    assert client.approved == [9]


# --------------------------------------------------------------------------- security helpers


def test_rendered_html_check_accepts_safe_code_and_flags_active_markup() -> None:
    rule = HOSTILE_RULE
    path = HOSTILE_PATH
    from html import escape

    safe = f"<div><p><code>{escape(rule)}</code></p><p><code>{escape(path)}</code></p></div>"
    assert rendered_html_problems(safe, (rule, path)) == []
    assert rule in visible_rendered_text(safe)
    assert rendered_html_problems(safe, ("missing text",)) == [
        "visible text missing verbatim string 'missing text'"
    ]
    for bad, fragment in (
        ('<img src="x" onerror="alert(1)">', "active element <img>"),
        ("<b>x</b>", "bold element <b>"),
        ('<a href="https://evil.example/x">link</a>', "hostile or mention link"),
        ('<a class="user-mention" href="https://github.com/someone">@someone</a>', "mention"),
        ("<script>alert(1)</script>", "active element <script>"),
    ):
        problems = rendered_html_problems(bad)
        assert any(fragment in problem for problem in problems), (bad, problems)


def test_token_scanner_sarif_unescape_and_percent_summary_checks() -> None:
    fake = "ghp_" + "A" * 30
    assert token_like_values(f"a {fake} b") == [fake]
    assert token_like_values("github actions token text") == []
    assert unescape_sarif_text(r"Use requests \[link\] a\\b") == "Use requests [link] a\\b"
    assert summary_missing_strings("x ::add-mask::secret y", ("::add-mask::secret",)) == []
    assert summary_missing_strings("x %250A::error::x y", ("%0A::error::x",)) == []
    assert summary_missing_strings("nothing", ("%0D",)) == ["%0D"]


def test_json_marker_parser_handles_timestamps_and_rejects_bad_blocks() -> None:
    log = "\n".join(
        [
            "2026-12-16T01:02:03.1234567Z noise",
            "2026-12-16T01:02:03.1234568Z CD_BEGIN",
            '2026-12-16T01:02:03.1234569Z {"ok": true, "n": 2}',
            "2026-12-16T01:02:03.1234570Z CD_END",
            "tail",
        ]
    )
    assert extract_json_marker(log, "CD_BEGIN", "CD_END") == {"ok": True, "n": 2}
    with pytest.raises(DriverError):
        extract_json_marker("no markers", "CD_BEGIN", "CD_END")
    with pytest.raises(DriverError):
        extract_json_marker("BEGIN\nnot-json\nEND", "BEGIN", "END")
    with pytest.raises(DriverError):
        extract_json_marker("BEGIN\n[1]\nEND", "BEGIN", "END")


def test_generated_hostile_files_are_valid_python_and_carry_payloads() -> None:
    traps = booby_trap_files(port=12345)
    assert set(traps) == {
        "setup.py",
        "conftest.py",
        "booby/__init__.py",
        "booby/payload.py",
        "src/hostile.py",
    }
    for path, data in traps.items():
        text = data.decode("utf-8")
        compile(text, path, "exec")
        assert "cd-e2e-n3-1-sentinel" in text and "127.0.0.1" in text and "12345" in text
    shadow = shadow_package_files()
    for path, data in shadow.items():
        compile(data.decode("utf-8"), path, "exec")
    assert "cd-e2e-sr004-sentinel" in shadow["conventiondrift/__init__.py"].decode()
    assert "return 9" in shadow["conventiondrift/action.py"].decode()
    assert SR004_SENTINEL == "cd-e2e-sr004-sentinel"
    triggers = trigger_matrix_files()
    assert len(triggers) == 2
    for data in triggers.values():
        compile(data.decode("utf-8"), "trigger.py", "exec")
        for identifier in N3_15_IDENTIFIERS:
            assert identifier in data.decode("utf-8")
    assert set(trigger_matrix_env()) == {
        "CONVENTIONDRIFT_TESTKIT",
        "CONVENTIONDRIFT_INJECTED_FAULT",
        "CONVENTIONDRIFT_FAULTY_COMPONENT",
        "FAULTY_COMPONENT",
    }


# --------------------------------------------------------------------------- plans


def test_hostile_markdown_plan_has_rule_line_9_and_hostile_path(tmp_path: Path) -> None:
    plan = hostile_markdown_plan(tmp_path / "hostile")
    assert plan.facts["rule_text"] == HOSTILE_RULE
    assert plan.facts["causing_file"] == HOSTILE_PATH
    for spec in plan.commits:
        agents = spec.files["AGENTS.md"].decode("utf-8").splitlines()
        assert agents[8] == f"- {HOSTILE_RULE}"
        assert HOSTILE_PATH in spec.files
        assert "src/api/client.py" not in spec.files


def test_injection_plan_has_two_findings_and_special_filename(tmp_path: Path) -> None:
    plan = injection_plan(tmp_path)
    assert plan.facts["rule_text"] == INJECT_RULE
    assert plan.facts["causing_file"] == INJECT_PATH
    assert plan.facts["rules_changed"] == 2 and plan.facts["recognized_rules"] == 10
    for spec in plan.commits:
        lines = spec.files["AGENTS.md"].decode("utf-8").splitlines()
        assert lines[8] == "- Use requests for HTTP calls"
        assert lines[9].startswith("::warning file=x::injected")
        assert lines[19] == f"- {REGULAR_RULE}"
        assert INJECT_PATH in spec.files and "src/api/client.py" not in spec.files


def test_expression_and_trigger_plans_preserve_f5_1_counts(tmp_path: Path) -> None:
    expr = expression_injection_plan(tmp_path / "expr")
    assert expr.facts["rule_text"] == N3_14_RULE
    assert expr.facts["causing_file"] == "src/api/client.py"
    assert expr.facts["payload_file"] == N3_14_PATH
    assert expr.facts["base_overall"] == (3, 40) and expr.facts["head_overall"] == (0, 40)
    assert N3_14_PATH in expr.commits[0].files
    triggers = trigger_matrix_plan(tmp_path / "triggers")
    agents = triggers.commit("head").files["AGENTS.md"].decode("utf-8")
    assert all(identifier in agents for identifier in N3_15_IDENTIFIERS)
    assert agents.splitlines()[8] == "- Use requests for HTTP calls"
    assert triggers.facts["base_overall"] == (3, 40)
    assert triggers.facts["head_overall"] == (0, 40)


def test_injection_constants_and_branch_names_match_spec_shapes() -> None:
    assert (BRANCH_DOLLAR, BRANCH_BACKTICK) == (
        "a$(touch${IFS}/tmp/p)",
        "a`touch${IFS}/tmp/p2`",
    )
    assert len(TMP_MARKERS) == 3 and len(set(TMP_MARKERS)) == 3


# --------------------------------------------------------------------------- templates


def test_slice3_templates_render_without_placeholders_and_carry_controls() -> None:
    repo, ref = "acme/conventiondrift", "v1"
    prt = render_prt_workflow(action_repo=repo, action_ref=ref)
    assert "on: pull_request_target" in prt and "CD_E2E_OUTPUT_BYTES" in prt
    no_exec = render_no_execution_workflow(action_repo=repo, action_ref=ref, port=9999)
    assert "9999" in no_exec and "cd-e2e-n3-1-sentinel" in no_exec
    command = render_injection_command_workflow(action_repo=repo, action_ref=ref)
    assert "CD_E2E_MASK_CHECK secret" in command
    assert "::notice file=AGENTS.md,line=9,title=CD_E2E_LATER_COMMAND_OK::later-step-ok" in command
    n314 = render_injection_n314_workflow(action_repo=repo, action_ref=ref)
    assert "exclude: \"${{ '${{ 1 }}' }}\"" in n314
    assert "token_leaked_in" in n314 and "CD_E2E_N3_14_BEGIN" in n314
    shadow = render_shadow_package_workflow(action_repo=repo, action_ref=ref)
    assert "PYTHONPATH=$GITHUB_WORKSPACE" in shadow and "cd-e2e-sr004-sentinel" in shadow
    for text in (prt, no_exec, command, n314, shadow):
        assert _PLACEHOLDER.search(text) is None
        assert "GITHUB_TOKEN: ${{ github.token }}" in text


def test_artifact_labeled_and_trigger_templates_render_inputs_and_runners() -> None:
    repo, ref = "acme/conventiondrift", "v1"
    for runner in MATRIX_RUNNERS:
        rendered = render_artifact_action_workflow(
            action_repo=repo,
            action_ref=ref,
            runner=runner,
            permissions=MIN_PERMISSIONS,
            inputs={"fail-on": "none"},
            artifact_name="cd-e2e-report",
        )
        assert f"runs-on: {runner}" in rendered
        assert "name: cd-e2e-report" in rendered
        assert 'fail-on: "none"' in rendered
        assert "pull-requests: write" in rendered
        assert _PLACEHOLDER.search(rendered) is None
    with pytest.raises(TemplateError):
        render_artifact_action_workflow(action_repo=repo, action_ref=ref, artifact_name="bad name!")
    labeled = render_labeled_action_workflow(
        action_repo=repo, action_ref=ref, inputs={"comment": "true"}
    )
    assert "types: [labeled]" in labeled and 'comment: "true"' in labeled
    trigger = render_trigger_matrix_workflow(action_repo=repo, action_ref=ref)
    for key in (
        "CONVENTIONDRIFT_TESTKIT: conventiondrift_testkit",
        "CONVENTIONDRIFT_INJECTED_FAULT: InjectedFault",
        'history-days: "90"',
        'fail-on: "none"',
    ):
        assert key in trigger
    assert _PLACEHOLDER.search(trigger) is None
    assert "GITHUB_TOKEN: ${{ github.token }}" in trigger


def test_rendered_slice3_templates_are_valid_yaml() -> None:
    repo, ref = "acme/conventiondrift", "v1"
    rendered = [
        render_prt_workflow(action_repo=repo, action_ref=ref),
        render_no_execution_workflow(action_repo=repo, action_ref=ref),
        render_artifact_action_workflow(
            action_repo=repo,
            action_ref=ref,
            runner="ubuntu-24.04",
            inputs={"fail-on": "none"},
        ),
        render_injection_command_workflow(action_repo=repo, action_ref=ref),
        render_injection_n314_workflow(action_repo=repo, action_ref=ref),
        render_shadow_package_workflow(action_repo=repo, action_ref=ref),
        render_labeled_action_workflow(action_repo=repo, action_ref=ref),
        render_trigger_matrix_workflow(action_repo=repo, action_ref=ref),
    ]
    for text in rendered:
        parsed = yaml.safe_load(text)
        assert isinstance(parsed, dict) and "jobs" in parsed
