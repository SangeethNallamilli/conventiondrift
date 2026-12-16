"""Offline unit tests for CON-56 slice 3 sandbox helpers, templates and plans."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from action_support import artifacts as read_artifacts
from action_support import runner_env

from conventiondrift import action
from conventiondrift._vendor import yaml
from conventiondrift_testkit.fake_gh import FakeGitHub
from e2e.checks import (
    DEPENDABOT_READ_ONLY_LINE,
    FORK_READ_ONLY_LINE,
    download_artifact_containing,
    run_fixture,
    skip_missing_resource,
)
from e2e.client import GitHubClient
from e2e.config import MATRIX_RUNNERS, SandboxConfig, SandboxConfigError
from e2e.http import GitHubApiError, HttpResponse
from e2e.parsers import DriverError
from e2e.plans import (
    CommitSpec,
    FixturePlan,
    expression_injection_plan,
    f5_1_plan,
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
    sarif_result_messages,
    shadow_package_files,
    summary_missing_strings,
    token_like_values,
    trigger_matrix_env,
    trigger_matrix_files,
    unescape_sarif_text,
    visible_rendered_text,
)
from e2e.templates import (
    MATRIX_RUNNER_VARIABLE,
    MIN_PERMISSIONS,
    TemplateError,
    missing_workflow_variables,
    render_action_workflow,
    render_appendix_a_workflow,
    render_artifact_action_workflow,
    render_egress_workflow,
    render_injection_command_workflow,
    render_injection_n314_workflow,
    render_labeled_action_workflow,
    render_no_execution_workflow,
    render_prt_workflow,
    render_shadow_package_workflow,
    render_shallow_workflow,
    render_trigger_matrix_workflow,
    required_workflow_variables,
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
        self.updated_refs: list[tuple[str, str, str, bool]] = []
        self.create_ref_status: int | None = None
        self.pulls: list[dict[str, Any]] = []
        self.pr_client_pulls: list[dict[str, Any]] = []
        self.runs: list[dict[str, Any]] = []
        self.repository_runs: list[list[dict[str, Any]]] = []
        self.events: list[str | None] = []
        self.approved: list[int] = []
        self.owner_type = "Organization"
        self.fork_payload: dict[str, Any] = {"name": "demo"}
        self.repo_info: dict[str, Any] = {}
        self.created_variables: list[tuple[str, str, str]] = []
        self.pr_comments: dict[tuple[str, int], list[dict[str, Any]]] = {}
        self.closed_prs: list[tuple[str, int, str]] = []
        self.deleted_refs: list[tuple[str, str]] = []
        self.deleted_labels: list[tuple[str, str]] = []
        self.deleted_comments: list[tuple[str, int]] = []
        self.fail_cleanup: set[str] = set()
        self.next_comment_id = 100
        self.created_commits: list[dict[str, Any]] = []
        self.created_repo_private: list[bool] = []

    def create_repo(
        self, owner: str, name: str, *, private: bool = False, **_: Any
    ) -> dict[str, Any]:
        full = f"{owner}/{name}"
        self.created.append({"full_name": full})
        self.created_repo_private.append(private)
        # auto_init creates the default branch with an initial README commit.
        self.git_refs[f"{full}:refs/heads/main"] = ("refs/heads/main", "0" * 40)
        return {"full_name": full, "default_branch": "main"}

    def create_commit_with_files(
        self,
        repo: str,
        files: Any,
        message: str,
        *,
        parents: Any = (),
        author: Mapping[str, str] | None = None,
        committer: Mapping[str, str] | None = None,
        **_: Any,
    ) -> str:
        self.created_commits.append(
            {
                "repo": repo,
                "files": files,
                "message": message,
                "parents": parents,
                "author": author,
                "committer": committer,
            }
        )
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
        full = ref if ref.startswith("refs/") else f"refs/{ref}"
        if self.create_ref_status is not None:
            raise GitHubApiError(self.create_ref_status, "POST", f"/repos/{repo}/git/refs", b"")
        if f"{repo}:{full}" in self.git_refs:
            raise GitHubApiError(422, "POST", f"/repos/{repo}/git/refs", b"already exists")
        self.git_refs[f"{repo}:{full}"] = (full, sha)
        return {"ref": full, "object": {"sha": sha}}

    def update_ref(self, repo: str, ref: str, sha: str, *, force: bool = False) -> dict[str, Any]:
        full = ref if ref.startswith("refs/") else f"refs/{ref}"
        if f"{repo}:{full}" not in self.git_refs:
            raise GitHubApiError(404, "PATCH", f"/repos/{repo}/git/refs/{full}", b"")
        self.git_refs[f"{repo}:{full}"] = (full, sha)
        self.updated_refs.append((repo, full, sha, force))
        return {"ref": full, "object": {"sha": sha}}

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

    def create_repo_variable(self, repo: str, name: str, value: str) -> dict[str, Any]:
        self.created_variables.append((repo, name, value))
        return {"name": name, "value": value}

    def create_comment(self, repo: str, number: int, body: str) -> dict[str, Any]:
        del repo, number
        self.next_comment_id += 1
        return {"id": self.next_comment_id, "body": body}

    def create_label(self, repo: str, name: str, *, color: str = "ededed") -> dict[str, Any]:
        return {"name": name, "color": color}

    def list_comments(self, repo: str, number: int) -> list[dict[str, Any]]:
        return list(self.pr_comments.get((repo, number), []))

    def delete_comment(self, repo: str, comment_id: int) -> None:
        self.deleted_comments.append((repo, comment_id))
        if f"comment:{comment_id}" in self.fail_cleanup:
            raise RuntimeError("delete comment failed")

    def update_pull_request(self, repo: str, number: int, *, state: str) -> dict[str, Any]:
        self.closed_prs.append((repo, number, state))
        if "close_pr" in self.fail_cleanup:
            raise RuntimeError("close pull request failed")
        return {"number": number, "state": state}

    def delete_ref(self, repo: str, ref: str) -> None:
        self.deleted_refs.append((repo, ref))
        if f"ref:{ref}" in self.fail_cleanup:
            raise RuntimeError("delete ref failed")

    def delete_label(self, repo: str, name: str) -> None:
        self.deleted_labels.append((repo, name))
        if "label" in self.fail_cleanup:
            raise RuntimeError("delete label failed")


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
    assert sandbox.created_repos == ("someone-else/demo",)
    sandbox.cleanup()
    assert client.deleted == [fork, "someone-else/demo"]


def _tiny_plan() -> FixturePlan:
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
    return FixturePlan(
        name="tiny",
        commits=(spec,),
        base_branch="main",
        head_branch="feature/x",
        base_key="base",
        head_key="base",
        facts={},
    )


def test_sandbox_repo_and_seed_fixture_forward_private_flag() -> None:
    client = LifecycleClient()
    sandbox = _lifecycle_sandbox(client)
    sandbox.repo(slug="public")
    sandbox.repo(slug="private", private=True)
    sandbox.seed_fixture(
        _tiny_plan(), workflow_text="name: x\n", slug="seed-public", create_pr=False
    )
    sandbox.seed_fixture(
        _tiny_plan(),
        workflow_text="name: x\n",
        slug="seed-private",
        private=True,
        create_pr=False,
    )
    assert client.created_repo_private == [False, True, False, True]


class _RunFixtureSandbox:
    def __init__(self) -> None:
        self.seed_kwargs: dict[str, Any] = {}
        self.wait_call: tuple[str, str | None, dict[str, Any]] | None = None

    def seed_fixture(self, plan: FixturePlan, **kwargs: Any) -> Any:
        del plan
        self.seed_kwargs = kwargs
        return SimpleNamespace(
            repo="acme/demo",
            base_sha="b" * 40,
            head_sha="h" * 40,
            pr_number=1,
        )

    def wait_for_new_pr_run(self, repo: str, head_sha: str | None, **kwargs: Any) -> Any:
        self.wait_call = (repo, head_sha, kwargs)
        return SimpleNamespace(id=5)


def test_run_fixture_uses_head_sha_for_pull_request_target_and_forwards_private() -> None:
    fake = _RunFixtureSandbox()
    seeded, run = run_fixture(
        cast(Any, fake),
        _tiny_plan(),
        workflow_text="name: x\n",
        slug="n3-5",
        private=True,
        event="pull_request_target",
    )
    assert seeded.base_sha == "b" * 40 and seeded.head_sha == "h" * 40
    assert run.id == 5
    assert fake.seed_kwargs["private"] is True
    assert fake.wait_call is not None
    repo, expected_sha, kwargs = fake.wait_call
    assert repo == "acme/demo"
    assert expected_sha == seeded.head_sha
    assert kwargs["event"] == "pull_request_target"


def test_sandbox_seed_fixture_skips_pr_when_requested_and_uses_custom_branch() -> None:
    client = LifecycleClient()
    sandbox = _lifecycle_sandbox(client)
    tiny = _tiny_plan()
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


def test_sandbox_seed_fixture_replaces_auto_init_branch_when_create_ref_returns_422() -> None:
    client = LifecycleClient()
    sandbox = _lifecycle_sandbox(client)
    seeded = sandbox.seed_fixture(
        _tiny_plan(),
        workflow_text="name: x\n",
        head_branch_name="feature/auto-init",
        create_pr=False,
    )
    assert seeded.created_repo is True
    assert seeded.base_branch == "main"
    assert seeded.base_sha == "1" * 40
    assert client.updated_refs == [(seeded.repo, "refs/heads/main", seeded.base_sha, True)]
    assert client.git_refs[f"{seeded.repo}:refs/heads/main"] == ("refs/heads/main", seeded.base_sha)
    assert client.git_refs[f"{seeded.repo}:refs/heads/feature/auto-init"] == (
        "refs/heads/feature/auto-init",
        seeded.head_sha,
    )


def test_sandbox_seed_fixture_persistent_repo_keeps_random_refs_and_never_updates() -> None:
    client = LifecycleClient()
    sandbox = _lifecycle_sandbox(client)
    seeded = sandbox.seed_fixture(
        _tiny_plan(),
        workflow_text="name: x\n",
        existing_repo="acme/bot-repo",
        slug="persistent",
        create_pr=False,
    )
    assert seeded.created_repo is False
    assert seeded.base_branch.startswith("e2e-base-")
    assert seeded.head_branch.startswith("e2e-head-")
    assert client.updated_refs == []
    assert client.git_refs[f"{seeded.repo}:refs/heads/{seeded.base_branch}"] == (
        f"refs/heads/{seeded.base_branch}",
        seeded.base_sha,
    )
    assert client.git_refs[f"{seeded.repo}:refs/heads/{seeded.head_branch}"] == (
        f"refs/heads/{seeded.head_branch}",
        seeded.head_sha,
    )


def test_sandbox_seed_fixture_persistent_repo_propagates_create_ref_422_without_fallback() -> None:
    client = LifecycleClient()
    client.create_ref_status = 422
    sandbox = _lifecycle_sandbox(client)
    with pytest.raises(GitHubApiError) as caught:
        sandbox.seed_fixture(
            _tiny_plan(),
            workflow_text="name: x\n",
            existing_repo="acme/bot-repo",
            slug="persistent-422",
            create_pr=False,
        )
    assert caught.value.status == 422
    assert client.updated_refs == []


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


def test_client_variable_ref_close_label_and_comment_delete_endpoints() -> None:
    def handler(request: Any) -> HttpResponse:
        path = request.url.split("api.github.com", 1)[1]
        if path.endswith("/actions/variables") and request.method == "POST":
            assert json.loads(request.body) == {
                "name": "CD_E2E_RUNNER",
                "value": "ubuntu-24.04",
            }
            return _json({"name": "CD_E2E_RUNNER", "value": "ubuntu-24.04"}, 201)
        if path.endswith("/git/refs/heads/feature") and request.method == "DELETE":
            return HttpResponse(204, {}, b"")
        if path.endswith("/pulls/12") and request.method == "PATCH":
            assert json.loads(request.body) == {"state": "closed"}
            return _json({"number": 12, "state": "closed"})
        if path.endswith("/labels/cd-e2e-run-1") and request.method == "DELETE":
            return HttpResponse(204, {}, b"")
        if path.endswith("/issues/comments/44") and request.method == "DELETE":
            return HttpResponse(204, {}, b"")
        raise AssertionError(f"{request.method} {path}")

    transport = RecordingTransport(handler)
    client = GitHubClient(cast(Any, transport), token="fake")  # noqa: S106 - fake
    created = client.create_repo_variable(REPO, "CD_E2E_RUNNER", "ubuntu-24.04")
    assert created == {"name": "CD_E2E_RUNNER", "value": "ubuntu-24.04"}
    client.delete_ref(REPO, "refs/heads/feature")
    assert transport.requests[1].url.endswith("/repos/acme/demo/git/refs/heads/feature")
    assert client.update_pull_request(REPO, 12, state="closed")["state"] == "closed"
    client.delete_label(REPO, "cd-e2e-run-1")
    client.delete_comment(REPO, 44)
    assert [request.method for request in transport.requests] == [
        "POST",
        "DELETE",
        "PATCH",
        "DELETE",
        "DELETE",
    ]


def test_sandbox_run_ids_and_run_fixture_exclude_preexisting_runs() -> None:
    client = LifecycleClient()
    old_run: dict[str, Any] = {
        "id": 9,
        "status": "completed",
        "conclusion": "success",
        "head_sha": "1" * 40,
        "run_attempt": 1,
        "event": "pull_request",
        "head_branch": "feature/x",
        "html_url": "https://example/run/9",
        "path": ".github/workflows/conventiondrift.yml",
    }
    new_run: dict[str, Any] = {**old_run, "id": 10, "html_url": "https://example/run/10"}
    sandbox = _lifecycle_sandbox(client)

    client.repository_runs = [[old_run], [old_run, new_run]]
    assert sandbox.run_ids("acme/bot-repo") == {9}
    client.repository_runs = [[old_run, new_run]]
    selected = sandbox.wait_for_new_pr_run("acme/bot-repo", "1" * 40, exclude_ids=(9,))
    assert selected.id == 10

    client.repository_runs = [[old_run], [old_run, new_run]]
    client.events.clear()
    seeded, run = run_fixture(
        sandbox,
        _tiny_plan(),
        workflow_text="name: x\n",
        slug="snap",
        existing_repo="acme/bot-repo",
        variables={MATRIX_RUNNER_VARIABLE: "ubuntu-latest"},
    )
    assert seeded.created_repo is False and run.id == 10
    assert client.events == ["pull_request", "pull_request"]
    assert client.created_variables == [("acme/bot-repo", MATRIX_RUNNER_VARIABLE, "ubuntu-latest")]


def test_sandbox_push_files_forwards_author_and_committer() -> None:
    client = LifecycleClient()
    sandbox = _lifecycle_sandbox(client)
    seeded = sandbox.seed_fixture(
        _tiny_plan(), workflow_text="name: x\n", existing_repo="acme/bot-repo", slug="push"
    )
    client.created_commits.clear()
    author = {
        "name": "Fixture Author",
        "email": "fixture@example.invalid",
        "date": "2026-06-15T12:00:00+00:00",
    }
    committer = {
        "name": "Fixture Committer",
        "email": "committer@example.invalid",
        "date": "2026-06-15T12:05:00+00:00",
    }
    pushed = sandbox.push_files(
        seeded.repo,
        seeded.head_branch,
        seeded.head_sha,
        {"src/api/users.py": "changed"},
        "Second push",
        author=author,
        committer=committer,
    )
    assert client.created_commits == [
        {
            "repo": seeded.repo,
            "files": {"src/api/users.py": "changed"},
            "message": "Second push",
            "parents": [seeded.head_sha],
            "author": author,
            "committer": committer,
        }
    ]
    assert client.git_refs[f"{seeded.repo}:refs/heads/{seeded.head_branch}"] == (
        f"refs/heads/{seeded.head_branch}",
        pushed,
    )


def test_sandbox_persistent_repo_cleanup_bookkeeping_best_effort() -> None:
    client = LifecycleClient()
    sandbox = _lifecycle_sandbox(client)
    seeded = sandbox.seed_fixture(
        _tiny_plan(), workflow_text="name: x\n", existing_repo="acme/bot-repo", slug="t12"
    )
    assert sandbox.created_repos == ()
    user = sandbox.create_comment(seeded.repo, seeded.pr_number, "decoy user")
    bot = sandbox.create_comment(seeded.repo, seeded.pr_number, "decoy bot")
    client.pr_comments[(seeded.repo, seeded.pr_number)] = [
        {"id": 999, "body": "product"},
        {
            "id": 1000,
            "user": {"login": "github-advanced-security[bot]", "type": "Bot"},
            "body": (
                "You are seeing this message because GitHub Code Scanning has recently "
                "been set up for this repository."
            ),
        },
    ]
    sandbox.create_label(seeded.repo, "cd-e2e-run-1")
    client.fail_cleanup.update(
        {"label", "close_pr", f"ref:refs/heads/{seeded.head_branch}", f"comment:{user['id']}"}
    )
    sandbox.cleanup()
    assert client.deleted_comments == [
        (seeded.repo, bot["id"]),
        (seeded.repo, user["id"]),
        (seeded.repo, 999),
        (seeded.repo, 1000),
    ]
    assert client.closed_prs == [(seeded.repo, seeded.pr_number, "closed")]
    assert set(client.deleted_refs) == {
        (seeded.repo, f"refs/heads/{seeded.base_branch}"),
        (seeded.repo, f"refs/heads/{seeded.head_branch}"),
    }
    assert client.deleted_labels == [(seeded.repo, "cd-e2e-run-1")]
    assert client.deleted == []
    # A second cleanup has nothing left to do.
    client.deleted_comments.clear()
    sandbox.cleanup()
    assert client.deleted_comments == []


def test_sarif_result_messages_parses_runs_and_unescapes() -> None:
    payload = {
        "version": "2.1.0",
        "runs": [
            {
                "results": [
                    {"message": {"text": r"Use requests \[link\] a\\b"}},
                    {"message": {"text": "second"}},
                    {"message": {}},
                ]
            },
            {"results": [{"message": {"text": "third"}}]},
        ],
    }
    assert sarif_result_messages(json.dumps(payload).encode("utf-8")) == [
        "Use requests [link] a\\b",
        "second",
        "third",
    ]
    for bad in (
        b"not json",
        b"[]",
        json.dumps({"runs": {}}).encode(),
        json.dumps({"runs": [{"results": "x"}]}).encode(),
    ):
        with pytest.raises(DriverError):
            sarif_result_messages(bad)


def test_download_artifact_containing_searches_artifacts_for_file(tmp_path: Path) -> None:
    class ArtifactClient:
        def list_run_artifacts(self, repo: str, run_id: int) -> list[dict[str, Any]]:
            assert repo == "acme/demo" and run_id == 5
            return [{"id": 1, "name": "unrelated"}, {"id": 2, "name": "reports"}]

        def download_artifact(
            self, repo: str, run_id: int, artifact: dict[str, Any], dest: Path
        ) -> list[Path]:
            assert repo == "acme/demo" and run_id == 5
            dest.mkdir(parents=True, exist_ok=True)
            filename = "readme.txt" if artifact["name"] == "unrelated" else "results.sarif"
            path = dest / filename
            path.write_text(f"{artifact['name']}:{filename}", encoding="utf-8")
            return [path]

    config = SandboxConfig(live=True, owner="acme", token="fake")  # noqa: S106 - fake
    sandbox = Sandbox(config, cast(GitHubClient, ArtifactClient()))
    data = download_artifact_containing(sandbox, "acme/demo", 5, "results.sarif", tmp_path)
    assert data == b"reports:results.sarif"
    with pytest.raises(AssertionError, match="no artifact"):
        download_artifact_containing(sandbox, "acme/demo", 5, "missing.json", tmp_path)


def test_workflow_variable_guard_fails_closed_for_missing_fixture_variables() -> None:
    matrix_workflow = render_artifact_action_workflow(
        action_repo="acme/conventiondrift",
        action_ref="v1",
        runner_variable=MATRIX_RUNNER_VARIABLE,
    )
    assert required_workflow_variables("runs-on: ${{ vars.CD_E2E_RUNNER }}") == ("CD_E2E_RUNNER",)
    assert missing_workflow_variables("runs-on: ${{ vars.CD_E2E_RUNNER }}", None) == (
        "CD_E2E_RUNNER",
    )
    assert missing_workflow_variables(
        "runs-on: ${{ vars.CD_E2E_RUNNER }}", {MATRIX_RUNNER_VARIABLE: " "}
    ) == ("CD_E2E_RUNNER",)
    assert (
        missing_workflow_variables(
            "runs-on: ${{ vars.CD_E2E_RUNNER }}", {MATRIX_RUNNER_VARIABLE: "ubuntu-latest"}
        )
        == ()
    )
    assert missing_workflow_variables(matrix_workflow, None) == (MATRIX_RUNNER_VARIABLE,)
    default_workflow = render_artifact_action_workflow(
        action_repo="acme/conventiondrift", action_ref="v1"
    )
    assert required_workflow_variables(default_workflow) == ()

    client = LifecycleClient()
    sandbox = _lifecycle_sandbox(client)
    with pytest.raises(DriverError, match=MATRIX_RUNNER_VARIABLE):
        run_fixture(sandbox, _tiny_plan(), workflow_text=matrix_workflow, slug="guard")
    assert client.created == [] and client.git_refs == {}
    with pytest.raises(DriverError, match=MATRIX_RUNNER_VARIABLE):
        sandbox.seed_fixture(_tiny_plan(), workflow_text=matrix_workflow, slug="guard")
    assert client.created == []
    seeded = sandbox.seed_fixture(
        _tiny_plan(),
        workflow_text=matrix_workflow,
        slug="guard",
        variables={MATRIX_RUNNER_VARIABLE: "ubuntu-latest"},
    )
    assert client.created_variables == [(seeded.repo, MATRIX_RUNNER_VARIABLE, "ubuntu-latest")]


# --------------------------------------------------------------------------- matrix offline


def _git(
    repo: Path,
    args: list[str],
    *,
    env_extra: dict[str, str] | None = None,
    input_bytes: bytes | None = None,
) -> str:
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": str(repo.parent / "gitconfig"),
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    if env_extra:
        env.update(env_extra)
    completed = subprocess.run(  # noqa: S603 - argv list, fixed git call
        ["git", "-c", "commit.gpgsign=false", *args],  # noqa: S607 - git from PATH
        cwd=repo,
        env=env,
        input=input_bytes,
        capture_output=True,
        check=True,
    )
    return completed.stdout.decode("utf-8").strip()


def _materialize_git_fixture(plan: FixturePlan, root: Path) -> tuple[Path, str, str]:
    repo = root / "repo"
    repo.mkdir(parents=True)
    (root / "gitconfig").write_text("", encoding="utf-8")
    _git(repo, ["init", "-q"])
    shas: dict[str, str] = {}
    for spec in plan.commits:
        index = root / f"index-{spec.key}"
        index_env = {"GIT_INDEX_FILE": str(index)}
        _git(repo, ["read-tree", "--empty"], env_extra=index_env)
        for path, content in sorted(spec.files.items()):
            blob = _git(repo, ["hash-object", "-w", "--stdin"], input_bytes=content)
            _git(
                repo,
                ["update-index", "--add", "--cacheinfo", f"100644,{blob},{path}"],
                env_extra=index_env,
            )
        tree = _git(repo, ["write-tree"], env_extra=index_env)
        parents: list[str] = []
        for parent in spec.parents:
            parents.extend(["-p", shas[parent]])
        commit_env = {
            "GIT_AUTHOR_NAME": spec.author_name,
            "GIT_AUTHOR_EMAIL": spec.author_email,
            "GIT_AUTHOR_DATE": spec.author_date,
            "GIT_COMMITTER_NAME": spec.committer_name,
            "GIT_COMMITTER_EMAIL": spec.committer_email,
            "GIT_COMMITTER_DATE": spec.committer_date,
        }
        shas[spec.key] = _git(
            repo,
            ["commit-tree", tree, *parents, "-m", spec.message],
            env_extra=commit_env,
        )
    base_sha, head_sha = shas[plan.base_key], shas[plan.head_key]
    _git(repo, ["update-ref", f"refs/heads/{plan.base_branch}", base_sha])
    _git(repo, ["update-ref", f"refs/heads/{plan.head_branch}", head_sha])
    _git(repo, ["checkout", "-q", plan.head_branch])
    return repo, base_sha, head_sha


def _run_plan_action(
    plan: FixturePlan, root: Path, workflow_text: str
) -> tuple[str, str, bytes, str]:
    commits = tuple(
        replace(
            spec,
            files={
                **spec.files,
                ".github/workflows/conventiondrift.yml": workflow_text.encode("utf-8"),
            },
        )
        for spec in plan.commits
    )
    repo, base_sha, head_sha = _materialize_git_fixture(replace(plan, commits=commits), root)
    payload: dict[str, object] = {
        "number": 1,
        "pull_request": {
            "number": 1,
            "draft": False,
            "user": {"login": "alice"},
            "base": {"sha": base_sha, "repo": {"full_name": "octo/demo"}},
            "head": {"sha": head_sha, "repo": {"full_name": "octo/demo"}},
        },
        "sender": {"login": "alice"},
    }
    env = runner_env(root / "run", repo, inputs={"sarif": "true"}, payload=payload)
    env["GIT_CONFIG_GLOBAL"] = str(root / "gitconfig")
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    fake = FakeGitHub(head_sha=head_sha, pr_number=1)
    fake.allow_all_writes()
    stdout = io.BytesIO()
    code = action.main(env=env, components=fake.components(env=env, stdout=stdout))
    assert code == 0, stdout.getvalue().decode("utf-8", "replace")
    artifacts = read_artifacts(env)
    assert {"report.json", "results.sarif"} <= set(artifacts)
    bodies = fake.comment_bodies()
    return base_sha, head_sha, artifacts["report.json"], bodies[0] if bodies else ""


def test_matrix_fixture_shared_workflow_reports_match_for_same_shas(tmp_path: Path) -> None:
    workflow = render_artifact_action_workflow(
        action_repo="acme/conventiondrift",
        action_ref="v1",
        runner_variable=MATRIX_RUNNER_VARIABLE,
        artifact_name="cd-e2e-report",
    )
    assert workflow == render_artifact_action_workflow(
        action_repo="acme/conventiondrift",
        action_ref="v1",
        runner_variable=MATRIX_RUNNER_VARIABLE,
        artifact_name="cd-e2e-report",
    )
    assert required_workflow_variables(workflow) == (MATRIX_RUNNER_VARIABLE,)
    first = _run_plan_action(f5_1_plan(tmp_path / "plan-a"), tmp_path / "a", workflow)
    second = _run_plan_action(f5_1_plan(tmp_path / "plan-b"), tmp_path / "b", workflow)
    assert first[0] == second[0], "shared workflow fixture must produce identical base SHAs"
    assert first[1] == second[1], "shared workflow fixture must produce identical head SHAs"
    parsed = json.loads(first[2])
    assert parsed["counts"]["stale"] == 1 and parsed["counts"]["new_stale"] == 1
    assert parsed["head"] == first[1]
    assert first[2] == second[2], "report.json must be byte-identical when SHAs match"
    assert first[3] == second[3] and "Before this PR: 3 of 40" in first[3]
    assert "After this PR:  0 of 40" in first[3]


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


def test_json_marker_parser_ignores_ansi_echoed_commands_and_bom() -> None:
    log = "\n".join(
        [
            '\ufeff2026-12-16T01:02:03.1234567Z \x1b[36;1mecho "CD_BEGIN"\x1b[0m',
            '2026-12-16T01:02:03.1234568Z echo "CD_END"',
            "2026-12-16T01:02:03.1234569Z \x1b[36;1mCD_BEGIN\x1b[0m",
            '2026-12-16T01:02:03.1234570Z {"ok": true, "n": 2}',
            "2026-12-16T01:02:03.1234571Z CD_END",
        ]
    )
    assert extract_json_marker(log, "CD_BEGIN", "CD_END") == {"ok": True, "n": 2}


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
    rendered = render_artifact_action_workflow(
        action_repo=repo,
        action_ref=ref,
        permissions=MIN_PERMISSIONS,
        inputs={"fail-on": "none"},
        artifact_name="cd-e2e-report",
    )
    assert "runs-on: ubuntu-latest" in rendered
    assert required_workflow_variables(rendered) == ()
    assert MATRIX_RUNNER_VARIABLE == "CD_E2E_RUNNER"
    shared = render_artifact_action_workflow(
        action_repo=repo,
        action_ref=ref,
        runner_variable=MATRIX_RUNNER_VARIABLE,
        permissions=MIN_PERMISSIONS,
        inputs={"fail-on": "none"},
        artifact_name="cd-e2e-report",
    )
    assert "runs-on: ${{ vars.CD_E2E_RUNNER }}" in shared
    assert required_workflow_variables(shared) == (MATRIX_RUNNER_VARIABLE,)
    assert shared == render_artifact_action_workflow(
        action_repo=repo,
        action_ref=ref,
        runner_variable=MATRIX_RUNNER_VARIABLE,
        permissions=MIN_PERMISSIONS,
        inputs={"fail-on": "none"},
        artifact_name="cd-e2e-report",
    ), "matrix workflow bytes must not depend on the runner"
    custom = render_artifact_action_workflow(
        action_repo=repo, action_ref=ref, runner_variable="E2E_RUNNER"
    )
    assert "runs-on: ${{ vars.E2E_RUNNER }}" in custom
    assert "name: cd-e2e-report" in rendered
    assert 'fail-on: "none"' in rendered
    assert "pull-requests: write" in rendered
    assert _PLACEHOLDER.search(rendered) is None
    assert _PLACEHOLDER.search(shared) is None
    action_workflow = render_action_workflow(
        action_repo=repo, action_ref=ref, artifact_name="ci-artifacts"
    )
    assert "name: ci-artifacts" in action_workflow and "results.sarif" in action_workflow
    assert _PLACEHOLDER.search(action_workflow) is None
    with pytest.raises(TemplateError):
        render_artifact_action_workflow(action_repo=repo, action_ref=ref, artifact_name="bad name!")
    with pytest.raises(TemplateError):
        render_artifact_action_workflow(
            action_repo=repo, action_ref=ref, runner_variable="GITHUB_RUNNER"
        )
    with pytest.raises(TemplateError):
        render_artifact_action_workflow(
            action_repo=repo, action_ref=ref, runner_variable="bad name"
        )
    with pytest.raises(TemplateError):
        render_artifact_action_workflow(action_repo=repo, action_ref=ref, runner="bad runner")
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
            inputs={"fail-on": "none"},
        ),
        render_artifact_action_workflow(
            action_repo=repo,
            action_ref=ref,
            runner_variable=MATRIX_RUNNER_VARIABLE,
        ),
        render_action_workflow(action_repo=repo, action_ref=ref),
        render_injection_command_workflow(action_repo=repo, action_ref=ref),
        render_injection_n314_workflow(action_repo=repo, action_ref=ref),
        render_shadow_package_workflow(action_repo=repo, action_ref=ref),
        render_labeled_action_workflow(action_repo=repo, action_ref=ref),
        render_trigger_matrix_workflow(action_repo=repo, action_ref=ref),
    ]
    for text in rendered:
        parsed = yaml.safe_load(text)
        assert isinstance(parsed, dict) and "jobs" in parsed


def test_echo_steps_capture_the_previous_step_summary_file() -> None:
    repo, ref = "acme/conventiondrift", "v1"
    capture = (
        '          summary_file="$(ls -t "$RUNNER_TEMP"/_runner_file_commands/step_summary_* '
        "2>/dev/null | grep -v -F \"${GITHUB_STEP_SUMMARY##*/}\" | grep -v -- '-scrubbed$' "
        '| head -1 || true)"\n'
        '          if [ -n "$summary_file" ]; then cat "$summary_file" || true; fi'
    )
    templates_with_echo = (
        render_action_workflow(action_repo=repo, action_ref=ref),
        render_artifact_action_workflow(action_repo=repo, action_ref=ref),
        render_injection_command_workflow(action_repo=repo, action_ref=ref),
        render_injection_n314_workflow(action_repo=repo, action_ref=ref),
        render_labeled_action_workflow(action_repo=repo, action_ref=ref),
        render_no_execution_workflow(action_repo=repo, action_ref=ref),
        render_shadow_package_workflow(action_repo=repo, action_ref=ref),
        render_shallow_workflow(action_repo=repo, action_ref=ref),
        render_trigger_matrix_workflow(action_repo=repo, action_ref=ref),
    )
    for text in templates_with_echo:
        assert capture in text
        assert 'cat "${GITHUB_STEP_SUMMARY}" || true' not in text
    assert "summary_file" not in render_prt_workflow(action_repo=repo, action_ref=ref)
    assert 'CD_E2E_SUMMARY_BYTES=$(wc -c < "$GITHUB_STEP_SUMMARY"' in render_prt_workflow(
        action_repo=repo, action_ref=ref
    )
    assert "summary_file" not in render_appendix_a_workflow(repo, ref)


def test_non_appendix_fixture_templates_pin_github_actions_by_sha() -> None:
    repo, ref = "acme/conventiondrift", "v1"
    checkout = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1"
    upload = "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2"
    templates = (
        render_action_workflow(action_repo=repo, action_ref=ref),
        render_artifact_action_workflow(action_repo=repo, action_ref=ref),
        render_egress_workflow(action_repo=repo, action_ref=ref),
        render_injection_command_workflow(action_repo=repo, action_ref=ref),
        render_injection_n314_workflow(action_repo=repo, action_ref=ref),
        render_labeled_action_workflow(action_repo=repo, action_ref=ref),
        render_no_execution_workflow(action_repo=repo, action_ref=ref),
        render_shadow_package_workflow(action_repo=repo, action_ref=ref),
        render_shallow_workflow(action_repo=repo, action_ref=ref),
        render_trigger_matrix_workflow(action_repo=repo, action_ref=ref),
    )
    assert len(templates) == 10
    for text in templates:
        assert checkout in text
        assert "actions/checkout@v4" not in text
        assert "actions/upload-artifact@v4" not in text
    for text in templates[:3]:
        assert upload in text
    appendix = render_appendix_a_workflow(repo, ref)
    assert "uses: actions/checkout@v4" in appendix
    assert "GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}" in appendix
    assert appendix.count("secrets.") == 1
    assert "3d3c42e5aac5ba805825da76410c181273ba90b1" not in appendix
    assert "cf430e030ddbb5b0abf93d22962f4752f3646cd9" not in appendix
    prt = render_prt_workflow(action_repo=repo, action_ref=ref)
    assert "actions/checkout" not in prt
    assert "actions/upload-artifact" not in prt
