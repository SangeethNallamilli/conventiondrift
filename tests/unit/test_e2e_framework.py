"""Offline unit tests for the Set T sandbox driver framework (CON-56 slice 1).

No network and no sandbox are needed: transports are faked in memory, and the config/guard,
request building, REST client paths, parsers, polling, templates and fixture plans are
exercised directly. Live drivers in ``tests/e2e`` are covered by their explicit invocation.
"""

from __future__ import annotations

import io
import json
import threading
import zipfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from e2e import http as http_module
from e2e.client import GitHubClient
from e2e.config import SandboxConfig, SandboxConfigError
from e2e.http import (
    GhCliTransport,
    GitHubApiError,
    GitHubTransportError,
    HttpRequest,
    HttpResponse,
    UrllibTokenTransport,
    extract_zip_bytes,
    parse_gh_include_output,
    prepare_request,
)
from e2e.parsers import (
    DriverError,
    DriverTimeout,
    is_sticky_comment,
    non_allowed_destinations,
    parse_annotations,
    parse_artifacts,
    parse_comments,
    parse_egress_log,
    parse_jobs,
    parse_run,
    poll_until,
    sticky_comments,
)
from e2e.sandbox import Sandbox, parse_action_markers
from e2e.templates import (
    MIN_PERMISSIONS,
    TemplateError,
    egress_fixture_files,
    parse_workflow_permissions,
    render_action_workflow,
    render_appendix_a_workflow,
    render_shallow_workflow,
)

TOKEN = "fake-sandbox-token-0000"  # noqa: S105 - obviously fake test value
REPO = "acme/e2e-fixture"


def _json(payload: object, status: int = 200) -> HttpResponse:
    return HttpResponse(
        status=status,
        headers={"content-type": "application/json"},
        body=json.dumps(payload).encode("utf-8"),
    )


class FakeTransport:
    """In-memory transport implementing the driver Transport protocol."""

    def __init__(self, handler: Callable[[HttpRequest], HttpResponse]) -> None:
        self.handler = handler
        self.requests: list[HttpRequest] = []
        self.external: list[str] = []
        self.external_response = HttpResponse(200, {}, b"external")
        self.downloads: list[tuple[str, int, Mapping[str, Any], Path]] = []

    def send(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        return self.handler(request)

    def fetch_external(self, url: str) -> HttpResponse:
        self.external.append(url)
        return self.external_response

    def download_artifact(
        self, repo: str, run_id: int, artifact: Mapping[str, Any], dest: Path
    ) -> list[Path]:
        self.downloads.append((repo, run_id, artifact, dest))
        raise NotImplementedError


def _client(handler: Callable[[HttpRequest], HttpResponse]) -> tuple[GitHubClient, FakeTransport]:
    transport = FakeTransport(handler)
    client = GitHubClient(transport, token=TOKEN)
    return client, transport


# --------------------------------------------------------------------------- config / guard


def test_config_defaults_are_off_and_skip_clearly() -> None:
    config = SandboxConfig.from_env({})
    assert config.live is False
    assert config.token is None
    assert config.skip_reason(gh_available=True) == (
        "Set T sandbox not configured; CON-28/T-038: live mode is off (set CD_E2E_LIVE=1)"
    )


def test_config_parses_explicit_live_environment() -> None:
    config = SandboxConfig.from_env(
        {
            "CD_E2E_LIVE": "true",
            "CD_E2E_SANDBOX_OWNER": "conventiondrift-forks",
            "CD_E2E_GITHUB_TOKEN": TOKEN,
            "CD_E2E_ACTION_REF": "v1.0.0-rc1",
            "CD_E2E_RUN_TIMEOUT_SECONDS": "30",
            "CD_E2E_POLL_INTERVAL_SECONDS": "0.5",
            "CD_E2E_ALLOWED_HOSTS": "api.github.com, uploads.github.com",
        }
    )
    assert config.live is True
    assert config.main_repo == "conventiondrift-forks/e2e-main"
    assert config.action_ref == "v1.0.0-rc1"
    assert config.run_timeout_seconds == 30
    assert config.poll_interval_seconds == 0.5
    assert config.allowed_hosts == ("api.github.com", "uploads.github.com")
    assert config.skip_reason(gh_available=False) is None
    assert TOKEN not in repr(config)


def test_config_falls_back_to_github_token_and_accepts_gh_credentials() -> None:
    with_env_token = SandboxConfig.from_env(
        {"CD_E2E_LIVE": "1", "CD_E2E_SANDBOX_OWNER": "acme", "GITHUB_TOKEN": TOKEN}
    )
    assert with_env_token.token == TOKEN
    gh_only = SandboxConfig.from_env({"CD_E2E_LIVE": "1", "CD_E2E_SANDBOX_OWNER": "acme"})
    assert gh_only.token is None
    missing = gh_only.skip_reason(gh_available=False)
    assert missing is not None and "credentials" in missing and "CON-28/T-038" in missing
    assert gh_only.skip_reason(gh_available=True) is None


def test_config_live_without_owner_or_without_credentials_skips() -> None:
    no_owner = SandboxConfig.from_env({"CD_E2E_LIVE": "1", "CD_E2E_GITHUB_TOKEN": TOKEN})
    reason = no_owner.skip_reason(gh_available=False)
    assert reason is not None and "CD_E2E_SANDBOX_OWNER" in reason
    no_creds = SandboxConfig.from_env({"CD_E2E_LIVE": "1", "CD_E2E_SANDBOX_OWNER": "acme"})
    reason = no_creds.skip_reason(gh_available=False)
    assert reason is not None and "credentials" in reason


def test_config_rejects_bad_values() -> None:
    bad = [
        {"CD_E2E_LIVE": "maybe"},
        {"CD_E2E_SANDBOX_OWNER": "bad owner!"},
        {"CD_E2E_MAIN_REPO": "not-a-repo"},
        {"CD_E2E_ACTION_REPO": "bad"},
        {"CD_E2E_API_URL": "http://api.github.com"},
        {"CD_E2E_TRANSPORT": "carrier-pigeon"},
        {"CD_E2E_RUN_TIMEOUT_SECONDS": "0"},
        {"CD_E2E_POLL_INTERVAL_SECONDS": "-1"},
        {"CD_E2E_ALLOWED_HOSTS": ""},
        {"CD_E2E_ACTION_REF": "bad ref"},
    ]
    for env in bad:
        if env == {"CD_E2E_ALLOWED_HOSTS": ""}:
            assert SandboxConfig.from_env(env).allowed_hosts == ("api.github.com",)
            continue
        with pytest.raises(SandboxConfigError):
            SandboxConfig.from_env(env)


# --------------------------------------------------------------------------- request building


def test_prepare_request_builds_url_headers_and_deterministic_json_body() -> None:
    request = prepare_request(
        "https://api.github.com/",
        "post",
        "/repos/acme/demo/issues",
        token=TOKEN,
        query={"b": 2, "a": None, "flag": True},
        body={"z": 1, "a": 2},
    )
    assert request.method == "POST"
    assert request.url == "https://api.github.com/repos/acme/demo/issues?b=2&flag=true"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.headers["Accept"] == "application/vnd.github+json"
    assert request.body == b'{"a":2,"z":1}'
    assert TOKEN not in repr(request)


def test_prepare_request_without_token_has_no_authorization_header() -> None:
    request = prepare_request("https://api.github.com", "GET", "/rate_limit")
    assert "Authorization" not in request.headers


def test_prepare_request_rejects_unsafe_inputs() -> None:
    with pytest.raises(ValueError):
        prepare_request("http://api.github.com", "GET", "/x")
    with pytest.raises(ValueError):
        prepare_request("https://api.github.com", "TRACE", "/x")
    with pytest.raises(ValueError):
        prepare_request("https://api.github.com", "GET", "repos/acme/demo")
    with pytest.raises(ValueError):
        prepare_request("https://api.github.com", "GET", "/repos/../secrets")


def test_parse_gh_include_output_reads_status_headers_and_body() -> None:
    raw = b'HTTP/2.0 200 OK\r\nContent-Type: application/json\r\nX-Test: yes\r\n\r\n{"ok":true}'
    response = parse_gh_include_output(raw)
    assert response.status == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"ok": True}


def test_parse_gh_include_output_skips_continue_block() -> None:
    raw = b"HTTP/1.1 100 Continue\r\n\r\nHTTP/2 201 Created\r\nLocation: /x\r\n\r\ncreated"
    response = parse_gh_include_output(raw)
    assert response.status == 201
    assert response.headers["location"] == "/x"
    assert response.body == b"created"


def test_parse_gh_include_output_rejects_missing_headers() -> None:
    with pytest.raises(GitHubTransportError):
        parse_gh_include_output(b"no headers here")
    with pytest.raises(GitHubTransportError):
        parse_gh_include_output(b"X-Test: yes\r\n\r\nbody")


def test_extract_zip_bytes_extracts_and_refuses_traversal(tmp_path: Path) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("sub/result.json", '{"ok": 1}')
    files = extract_zip_bytes(buffer.getvalue(), tmp_path / "out")
    assert [path.name for path in files] == ["result.json"]
    assert files[0].read_text(encoding="utf-8") == '{"ok": 1}'

    evil = io.BytesIO()
    with zipfile.ZipFile(evil, "w") as archive:
        archive.writestr("../escape.txt", "bad")
    with pytest.raises(GitHubTransportError):
        extract_zip_bytes(evil.getvalue(), tmp_path / "evil")


def test_transports_reject_custom_api_url_for_gh_and_external_http() -> None:
    with pytest.raises(GitHubTransportError):
        GhCliTransport(api_url="https://ghe.example/api/v3")
    assert isinstance(UrllibTokenTransport(), UrllibTokenTransport)
    with pytest.raises(GitHubTransportError):
        UrllibTokenTransport().fetch_external("http://insecure.example/file")


@contextmanager
def _recording_http_server(
    status: int, body: bytes, *, location: str | None = None
) -> Iterator[tuple[str, list[dict[str, str]]]]:
    """One real local HTTP server that records request headers and sends a fixed reply."""
    seen: list[dict[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append({key.lower(): value for key, value in self.headers.items()})
            self.send_response(status)
            if location is not None:
                self.send_header("Location", location)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", seen
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_urllib_transport_returns_redirect_without_contacting_target_or_leaking_token() -> None:
    with _recording_http_server(200, b"signed-log-bytes") as (target_url, target_seen):
        redirect = f"{target_url}/blob"
        with _recording_http_server(302, b"", location=redirect) as (start_url, start_seen):
            request = HttpRequest(
                method="GET",
                url=f"{start_url}/logs",
                headers={
                    "Accept": "application/vnd.github+json",
                    "Authorization": f"Bearer {TOKEN}",
                },
            )
            response = UrllibTokenTransport().send(request)
            assert response.status == 302
            assert response.headers["location"] == redirect
            assert start_seen[0]["authorization"] == f"Bearer {TOKEN}"
            assert target_seen == []


def test_download_redirects_require_https_and_public_fetch_never_sends_authorization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, transport = _client(
        lambda request: HttpResponse(302, {"location": "http://blob.example/log"}, b"")
    )
    with pytest.raises(GitHubTransportError, match="non-https"):
        client.get_job_log(REPO, 5)
    assert transport.external == []

    calls: list[HttpRequest] = []
    replies = iter(
        [
            HttpResponse(302, {"location": "https://signed.example/next"}, b""),
            HttpResponse(200, {}, b"signed log"),
        ]
    )

    def fake_open(request: HttpRequest) -> HttpResponse:
        calls.append(request)
        return next(replies)

    monkeypatch.setattr(http_module, "_open_urllib", fake_open)
    response = http_module.fetch_public_url("https://signed.example/logs")
    assert response.status == 200 and response.body == b"signed log"
    assert [request.url for request in calls] == [
        "https://signed.example/logs",
        "https://signed.example/next",
    ]
    assert all("Authorization" not in request.headers for request in calls)

    monkeypatch.setattr(
        http_module,
        "_open_urllib",
        lambda request: HttpResponse(302, {"location": "http://signed.example/downgrade"}, b""),
    )
    with pytest.raises(GitHubTransportError, match="non-https"):
        http_module.fetch_public_url("https://signed.example/logs")


# --------------------------------------------------------------------------- REST client


def test_client_error_includes_status_and_method_without_headers() -> None:
    client, transport = _client(lambda request: HttpResponse(404, {}, b'{"message":"Not Found"}'))
    with pytest.raises(GitHubApiError) as caught:
        client.get_repo("acme/missing")
    message = str(caught.value)
    assert "GET /repos/acme/missing" in message and "HTTP 404" in message
    assert TOKEN not in message and TOKEN not in repr(transport.requests[0])


def test_create_repo_uses_org_or_user_endpoint_by_owner_type() -> None:
    def handler(request: HttpRequest) -> HttpResponse:
        if request.url.endswith("/users/acme"):
            return _json({"login": "acme", "type": "Organization"})
        if request.url.endswith("/users/alice"):
            return _json({"login": "alice", "type": "User"})
        return _json({"full_name": "ok/repo"}, status=201)

    client, transport = _client(handler)
    client.create_repo("acme", "demo")
    client.create_repo("alice", "demo")
    posts = [r for r in transport.requests if r.method == "POST"]
    assert [r.url.split("api.github.com")[1] for r in posts] == [
        "/orgs/acme/repos",
        "/user/repos",
    ]
    assert json.loads(posts[0].body or b"{}")["private"] is False


def test_create_repo_requests_auto_init_true_for_git_data_seeding() -> None:
    def handler(request: HttpRequest) -> HttpResponse:
        if request.url.endswith("/users/acme"):
            return _json({"login": "acme", "type": "Organization"})
        return _json({"full_name": "acme/demo", "default_branch": "main"}, status=201)

    client, transport = _client(handler)
    client.create_repo("acme", "demo")
    posts = [request for request in transport.requests if request.method == "POST"]
    assert len(posts) == 1
    assert json.loads(posts[0].body or b"{}")["auto_init"] is True


def test_create_commit_with_files_uploads_blobs_tree_and_commit_in_order() -> None:
    calls: list[tuple[str, str, Any]] = []

    def handler(request: HttpRequest) -> HttpResponse:
        body = json.loads(request.body or b"{}")
        calls.append((request.method, request.url.split("api.github.com")[1], body))
        if request.url.endswith("/git/blobs"):
            return _json({"sha": "b" * 40}, status=201)
        if request.url.endswith("/git/trees"):
            return _json({"sha": "c" * 40}, status=201)
        if request.url.endswith("/git/commits"):
            return _json({"sha": "d" * 40}, status=201)
        raise AssertionError(request.url)

    client, _transport = _client(handler)
    sha = client.create_commit_with_files(
        REPO,
        {"b.txt": "two", "a.txt": b"one"},
        "seed",
        parents=["p" * 40],
        author={"name": "A", "email": "a@example.invalid", "date": "2026-01-01T00:00:00+00:00"},
    )
    assert sha == "d" * 40
    assert [call[1].rsplit("/git/", 1)[1] for call in calls] == [
        "blobs",
        "blobs",
        "trees",
        "commits",
    ]
    tree_body = calls[2][2]
    assert tree_body["tree"] == [
        {"path": "a.txt", "mode": "100644", "type": "blob", "sha": "b" * 40},
        {"path": "b.txt", "mode": "100644", "type": "blob", "sha": "b" * 40},
    ]
    assert calls[3][2]["parents"] == ["p" * 40]
    assert calls[3][2]["message"] == "seed"


def test_dispatch_workflow_sends_string_inputs_and_accepts_204() -> None:
    client, transport = _client(lambda request: HttpResponse(204, {}, b""))
    client.dispatch_workflow(REPO, "egress-audit.yml", "main", {"mode": "blocked", "flag": True})
    request = transport.requests[0]
    assert request.url.endswith(
        "/repos/acme/e2e-fixture/actions/workflows/egress-audit.yml/dispatches"
    )
    assert json.loads(request.body or b"{}") == {
        "ref": "main",
        "inputs": {"mode": "blocked", "flag": "True"},
    }


def test_list_comments_paginates_until_short_page() -> None:
    pages: list[int] = []

    def handler(request: HttpRequest) -> HttpResponse:
        page = int(request.url.split("page=")[1].split("&")[0])
        pages.append(page)
        if page == 1:
            return _json([{"id": index + 1, "body": "x"} for index in range(100)])
        return _json([{"id": 101, "body": "y"}])

    client, _transport = _client(handler)
    comments = client.list_comments(REPO, 7)
    assert pages == [1, 2]
    assert len(comments) == 101


def test_update_ref_keeps_branch_slashes_and_quotes_other_characters() -> None:
    client, transport = _client(lambda request: _json({"ref": "ok"}))
    client.update_ref(REPO, "refs/heads/feature/httpx-client", "a" * 40)
    client.update_ref(REPO, "refs/heads/e2e/base", "b" * 40)
    urls = [request.url.split("api.github.com")[1] for request in transport.requests]
    assert urls[0] == "/repos/acme/e2e-fixture/git/refs/heads/feature/httpx-client"
    assert urls[1] == "/repos/acme/e2e-fixture/git/refs/heads/e2e/base"
    assert json.loads(transport.requests[0].body or b"{}") == {"sha": "a" * 40, "force": False}


def test_job_log_follows_redirect_without_authorization_and_artifact_download_extracts(
    tmp_path: Path,
) -> None:
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as archive:
        archive.writestr("egress-result.json", '{"mode":"blocked"}')

    def handler(request: HttpRequest) -> HttpResponse:
        if request.url.endswith("/logs"):
            return HttpResponse(302, {"location": "https://signed.example/logs"}, b"")
        if request.url.endswith("/artifacts/9/zip"):
            return HttpResponse(302, {"location": "https://signed.example/zip"}, b"")
        raise AssertionError(request.url)

    client, transport = _client(handler)
    transport.external_response = HttpResponse(200, {}, b"plain log text")
    assert client.get_job_log(REPO, 5) == "plain log text"
    transport.external_response = HttpResponse(200, {}, zip_buffer.getvalue())
    files = client.download_artifact(REPO, 10, {"id": 9, "name": "art"}, tmp_path / "out")
    assert [path.name for path in files] == ["egress-result.json"]
    assert [request.url.split("api.github.com", 1)[1] for request in transport.requests] == [
        "/repos/acme/e2e-fixture/actions/jobs/5/logs",
        "/repos/acme/e2e-fixture/actions/artifacts/9/zip",
    ]
    assert all(
        request.headers.get("Accept") == "application/vnd.github+json"
        for request in transport.requests
    )
    assert all(
        request.headers.get("Authorization") == f"Bearer {TOKEN}" for request in transport.requests
    )
    assert transport.external == ["https://signed.example/logs", "https://signed.example/zip"]


def test_job_log_direct_200_uses_json_accept_without_external_fetch() -> None:
    client, transport = _client(lambda request: HttpResponse(200, {}, b"direct log bytes"))
    assert client.get_job_log(REPO, 8) == "direct log bytes"
    assert transport.requests[0].headers.get("Accept") == "application/vnd.github+json"
    assert transport.external == []


# --------------------------------------------------------------------------- parsers


def test_parse_run_and_jobs_and_annotations_and_artifacts() -> None:
    run = parse_run(
        {
            "id": 42,
            "status": "completed",
            "conclusion": "success",
            "head_sha": "a" * 40,
            "run_attempt": 2,
            "event": "pull_request",
            "head_branch": "feature/x",
            "html_url": "https://example/run/42",
            "path": ".github/workflows/conventiondrift.yml",
        }
    )
    assert run.succeeded and run.run_attempt == 2
    jobs = parse_jobs(
        {"jobs": [{"id": 1, "name": "job", "status": "completed", "conclusion": "success"}]}
    )
    assert jobs[0].succeeded
    annotations = parse_annotations(
        [
            {
                "path": "AGENTS.md",
                "start_line": 9,
                "end_line": 9,
                "annotation_level": "warning",
                "message": "Use requests for HTTP calls",
                "title": "rule",
            }
        ]
    )
    assert annotations[0].start_line == 9 and annotations[0].level == "warning"
    artifacts = parse_artifacts(
        {
            "artifacts": [
                {
                    "id": 3,
                    "name": "egress-audit-open",
                    "size_in_bytes": 10,
                    "workflow_run": {"id": 42},
                }
            ]
        }
    )
    assert artifacts[0].run_id == 42


def test_parsers_reject_malformed_payloads() -> None:
    with pytest.raises(DriverError):
        parse_run({"id": "not-int"})
    with pytest.raises(DriverError):
        parse_jobs({"jobs": {}})
    with pytest.raises(DriverError):
        parse_annotations({"not": "a list"})
    with pytest.raises(DriverError):
        parse_artifacts({"artifacts": [{"id": 1, "name": 3}]})
    with pytest.raises(DriverError):
        parse_comments({"not": "a list"})


def test_sticky_comment_identity_matches_product_rule() -> None:
    good = {
        "id": 10,
        "user": {"login": "github-actions[bot]", "type": "Bot"},
        "body": "<!-- conventiondrift:sticky v1 -->\n## report",
        "issue_url": "https://api.github.com/repos/Acme/Demo/issues/7",
    }
    assert is_sticky_comment(good, "acme/demo", 7)
    assert sticky_comments([good], "acme/demo", 7) == [good]
    for bad in (
        {**good, "id": True},
        {**good, "id": 0},
        {**good, "user": {"login": "alice", "type": "User"}},
        {**good, "body": "plain\n<!-- conventiondrift:sticky v1 -->"},
        {**good, "issue_url": "https://api.github.com/repos/acme/demo/issues/8"},
        {**good, "issue_url": None},
    ):
        assert not is_sticky_comment(bad, "acme/demo", 7)


def test_egress_log_parser_and_allow_list_normalisation() -> None:
    log = parse_egress_log(
        {
            "mode": "blocked",
            "destinations": [{"host": "API.GitHub.com.", "port": 443, "via": "connect"}],
            "blocked_attempts": [{"host": "evil.example", "port": 443, "via": "connect"}],
        }
    )
    assert log.mode == "blocked"
    assert non_allowed_destinations(log, ["api.github.com"]) == [
        d for d in log.blocked_attempts if d.host == "evil.example"
    ]
    assert non_allowed_destinations(log, ["api.github.com", "evil.example"]) == []
    with pytest.raises(DriverError):
        parse_egress_log("{not json")
    with pytest.raises(DriverError):
        parse_egress_log({"mode": "open", "destinations": "api.github.com"})


def test_poll_until_returns_and_times_out_on_injected_clock() -> None:
    now = [0.0]
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    values = iter([1, 2, 3])
    result = poll_until(
        lambda: next(values),
        lambda value: value == 3,
        timeout=10,
        interval=2,
        description="three",
        sleep=sleep,
        monotonic=lambda: now[0],
    )
    assert result == 3 and sleeps == [2.0, 2.0]

    now[0] = 0.0
    with pytest.raises(DriverTimeout, match="two"):
        poll_until(
            lambda: 1,
            lambda value: value == 2,
            timeout=5,
            interval=2,
            description="two",
            sleep=sleep,
            monotonic=lambda: now[0],
        )


def test_parse_action_markers_reads_outputs_and_summary_with_timestamp_prefixes() -> None:
    log = "\n".join(
        [
            "2026-12-16T01:02:03.1234567Z CD_E2E_OUTCOME=success",
            "2026-12-16T01:02:03.1234568Z CD_E2E_OUTPUTS_BEGIN",
            '2026-12-16T01:02:03.1234569Z {"stale-count":"1"}',
            "2026-12-16T01:02:03.1234570Z CD_E2E_OUTPUTS_END",
            "2026-12-16T01:02:03.1234571Z CD_E2E_SUMMARY_BEGIN",
            "2026-12-16T01:02:03.1234572Z ## Head-only report",
            "2026-12-16T01:02:03.1234573Z CD_E2E_SUMMARY_END",
        ]
    )
    outcome, outputs, summary = parse_action_markers(log)
    assert outcome == "success"
    assert outputs == {"stale-count": "1"}
    assert summary == "## Head-only report"
    with pytest.raises(DriverError):
        parse_action_markers("no markers")


def test_parse_action_markers_ignores_ansi_echoed_shell_lines_and_bom() -> None:
    log = "\n".join(
        [
            (
                "\ufeff2026-12-16T01:02:03.1000000Z "
                '\x1b[36;1mecho "CD_E2E_OUTCOME=${CD_OUTCOME}"\x1b[0m'
            ),
            '2026-12-16T01:02:03.1000001Z \x1b[36;1mecho "CD_E2E_OUTPUTS_BEGIN"\x1b[0m',
            "2026-12-16T01:02:03.1000002Z \x1b[36;1mprintf '%s\\n' \"${CD_OUTPUTS}\"\x1b[0m",
            '2026-12-16T01:02:03.1000003Z \x1b[36;1mecho "CD_E2E_OUTPUTS_END"\x1b[0m',
            '2026-12-16T01:02:03.1000004Z \x1b[36;1mecho "CD_E2E_SUMMARY_BEGIN"\x1b[0m',
            '2026-12-16T01:02:03.1000005Z \x1b[36;1mcat "${GITHUB_STEP_SUMMARY}" || true\x1b[0m',
            '2026-12-16T01:02:03.1000006Z \x1b[36;1mecho ""\x1b[0m',
            '2026-12-16T01:02:03.1000007Z \x1b[36;1mecho "CD_E2E_SUMMARY_END"\x1b[0m',
            '2026-12-16T01:02:03.1000008Z echo "CD_E2E_OUTPUTS_BEGIN"',
            "2026-12-16T01:02:03.1000009Z \x1b[36;1mCD_E2E_OUTCOME=success\x1b[0m",
            "2026-12-16T01:02:03.1000010Z CD_E2E_OUTPUTS_BEGIN",
            '2026-12-16T01:02:03.1000011Z {"new-stale-count":"1","stale-count":"1"}',
            "2026-12-16T01:02:03.1000012Z CD_E2E_OUTPUTS_END",
            "2026-12-16T01:02:03.1000013Z CD_E2E_SUMMARY_BEGIN",
            "2026-12-16T01:02:03.1000014Z \x1b[36;1m## Dependabot report\x1b[0m",
            "2026-12-16T01:02:03.1000015Z ",
            "2026-12-16T01:02:03.1000016Z - **warning**: `AGENTS.md:1`",
            "2026-12-16T01:02:03.1000017Z ",
            "2026-12-16T01:02:03.1000018Z The comment was skipped.",
            "2026-12-16T01:02:03.1000019Z CD_E2E_SUMMARY_END",
        ]
    )
    outcome, outputs, summary = parse_action_markers(log)
    assert outcome == "success"
    assert outputs == {"new-stale-count": "1", "stale-count": "1"}
    assert summary == (
        "## Dependabot report\n\n- **warning**: `AGENTS.md:1`\n\nThe comment was skipped."
    )


# --------------------------------------------------------------------------- templates


def test_appendix_a_template_matches_spec_verbatim_with_owner_replaced() -> None:
    spec = (Path(__file__).resolve().parents[2] / "docs" / "SPEC.md").read_text(encoding="utf-8")
    section = spec.split("## Appendix A: Target workflow", 1)[1]
    block = section.split("```yaml\n", 1)[1].split("```", 1)[0]
    rendered = render_appendix_a_workflow("OWNER/conventiondrift", "v1")
    assert rendered == block
    assert (
        "      - uses: OWNER/conventiondrift@v1\n"
        "        env:\n"
        "          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}\n"
    ) in block
    assert block.count("secrets.") == 1
    assert "secrets:" not in block
    configured = render_appendix_a_workflow("acme/conventiondrift", "v2")
    assert configured == block.replace("OWNER/conventiondrift@v1", "acme/conventiondrift@v2")


def test_action_workflow_template_renders_permissions_inputs_and_fetch_depth() -> None:
    text = render_action_workflow(
        action_repo="acme/conventiondrift",
        action_ref="v1",
        fetch_depth=1,
        inputs={"fail-on": "new-stale", "comment": "true"},
        permissions=MIN_PERMISSIONS,
    )
    assert parse_workflow_permissions(text) == {
        "contents": "read",
        "pull-requests": "write",
        "security-events": "write",
    }
    assert "fetch-depth: 1" in text
    assert 'fail-on: "new-stale"' in text
    assert "CD_E2E_OUTPUTS_BEGIN" in text
    assert parse_workflow_permissions("name: x\n") is None


def test_shallow_and_egress_templates_and_unfilled_placeholder_error() -> None:
    shallow = render_shallow_workflow(action_repo="acme/conventiondrift", action_ref="v1")
    assert "fetch-depth: 1" in shallow
    assert "fail-on: [none, new-stale, any-stale]" in shallow
    assert "name: conventiondrift (${{ matrix.fail-on }})" in shallow

    files = egress_fixture_files(action_repo="acme/conventiondrift", action_ref="v1")
    workflow = files[".github/workflows/egress-audit.yml"].decode("utf-8")
    assert "egress_mode: [open, blocked]" in workflow
    assert "egress-audit-${{ matrix.egress_mode }}" in workflow
    assert all(not path.endswith(".py") for path in files)
    assert "tools/egress_audit.py.txt" in files

    with pytest.raises(TemplateError):
        render_action_workflow(action_repo="{{NOPE}}", action_ref="v1")


def test_sandbox_from_config_selects_transport_without_network() -> None:
    token_config = SandboxConfig(live=True, owner="acme", token=TOKEN, transport="auto")
    sandbox = Sandbox.from_config(token_config)
    assert isinstance(sandbox.client.transport, UrllibTokenTransport)
    gh_config = SandboxConfig(live=True, owner="acme", token=None, transport="gh")
    gh_sandbox = Sandbox.from_config(gh_config)
    assert isinstance(gh_sandbox.client.transport, GhCliTransport)
    with pytest.raises(DriverError):
        Sandbox.from_config(SandboxConfig(live=True, owner="acme", token=None, transport="token"))
