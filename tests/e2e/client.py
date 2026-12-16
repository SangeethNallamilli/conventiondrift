"""Small GitHub REST client used only by the Set T sandbox drivers (CON-56 slice 1).

Every method builds a request through :func:`e2e.http.prepare_request` and sends it through
the configured transport. The client is intentionally narrow: fixture repositories, branches,
commits, pull requests, comments, workflow dispatch/runs/jobs/logs/artifacts, annotations,
re-runs and code-scanning analyses. Responses are parsed by :mod:`e2e.parsers`.
"""

from __future__ import annotations

import base64
import urllib.parse
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from e2e.config import DEFAULT_API_URL
from e2e.http import (
    JSON_ACCEPT,
    GitHubApiError,
    GitHubTransportError,
    HttpResponse,
    Transport,
    extract_zip_bytes,
    prepare_request,
    repo_path,
    resolve_https_redirect,
)


def _ref_path(ref: str) -> str:
    if not ref.startswith("refs/"):
        ref = f"refs/{ref}"
    return urllib.parse.quote(ref, safe="/")


class GitHubClient:
    """Minimal REST client. ``token`` is only used to build the Authorization header."""

    def __init__(
        self,
        transport: Transport,
        *,
        api_url: str = DEFAULT_API_URL,
        token: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.transport = transport
        self.api_url = api_url.rstrip("/")
        self._token = token
        self.timeout = timeout

    def request(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, object] | Sequence[tuple[str, object]] | None = None,
        body: Any | None = None,
        accept: str = JSON_ACCEPT,
        allow: Sequence[int] = (200, 201, 204),
    ) -> HttpResponse:
        request = prepare_request(
            self.api_url,
            method,
            path,
            token=self._token,
            query=query,
            body=body,
            accept=accept,
            timeout=self.timeout,
        )
        response = self.transport.send(request)
        if response.status not in allow:
            raise GitHubApiError(response.status, method, path, response.body)
        return response

    def json(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self.request(method, path, **kwargs)
        if response.status == 204 or not response.body:
            return {}
        return response.json()

    def _paged(
        self, path: str, *, key: str | None = None, query: Mapping[str, object] | None = None
    ) -> list[Any]:
        items: list[Any] = []
        for page in range(1, 101):
            params: dict[str, object] = dict(query or {})
            params.update({"per_page": 100, "page": page})
            payload = self.json("GET", path, query=params)
            batch = payload.get(key) if key is not None else payload
            if not isinstance(batch, list):
                raise GitHubTransportError(f"paged response from {path} has no list")
            items.extend(batch)
            if len(batch) < 100:
                return items
        raise GitHubTransportError(f"pagination cap reached for {path}")

    # -- repositories, secrets, branches --------------------------------------------

    def get_owner(self, owner: str) -> dict[str, Any]:
        payload = self.json("GET", f"/users/{urllib.parse.quote(owner, safe='')}")
        if not isinstance(payload, dict):
            raise GitHubTransportError("owner response is not an object")
        return payload

    def create_repo(
        self, owner: str, name: str, *, private: bool = False, description: str = ""
    ) -> dict[str, Any]:
        info = self.get_owner(owner)
        # GitHub's Git Data API refuses blobs/trees/commits in a truly empty repository, so
        # every sandbox repo starts with an auto-init commit that seeding replaces.
        body = {"name": name, "private": private, "description": description, "auto_init": True}
        if info.get("type") == "Organization":
            path = f"/orgs/{urllib.parse.quote(owner, safe='')}/repos"
        else:
            path = "/user/repos"
        payload = self.json("POST", path, body=body)
        if not isinstance(payload, dict):
            raise GitHubTransportError("create repository response is not an object")
        return payload

    def get_repo(self, repo: str) -> dict[str, Any]:
        payload = self.json("GET", repo_path(repo))
        if not isinstance(payload, dict):
            raise GitHubTransportError("repository response is not an object")
        return payload

    def delete_repo(self, repo: str) -> None:
        self.request("DELETE", repo_path(repo), allow=(204, 200))

    def create_fork(self, repo: str, *, organization: str | None = None) -> dict[str, Any]:
        body: dict[str, object] = {"default_branch_only": False}
        if organization:
            body["organization"] = organization
        response = self.request("POST", repo_path(repo, "forks"), body=body, allow=(202, 201, 200))
        payload = response.json()
        if not isinstance(payload, dict):
            raise GitHubTransportError("fork response is not an object")
        return payload

    def list_pull_requests(self, repo: str, *, state: str = "open") -> list[dict[str, Any]]:
        items = self._paged(repo_path(repo, "pulls"), query={"state": state})
        return [dict(item) for item in items if isinstance(item, Mapping)]

    def list_contents(
        self, repo: str, path: str = "", *, ref: str | None = None
    ) -> list[dict[str, Any]]:
        parts = [part for part in path.strip("/").split("/") if part]
        endpoint = repo_path(repo, "contents", *parts)
        payload = self.json("GET", endpoint, query={"ref": ref} if ref else None)
        if not isinstance(payload, list):
            raise GitHubTransportError(f"contents listing for {path!r} is not a list")
        return [dict(item) for item in payload if isinstance(item, Mapping)]

    def create_repo_variable(self, repo: str, name: str, value: str) -> dict[str, Any]:
        payload = self.json(
            "POST",
            repo_path(repo, "actions", "variables"),
            body={"name": name, "value": value},
        )
        return dict(payload) if isinstance(payload, Mapping) else {}

    def list_repo_secrets(self, repo: str) -> list[dict[str, Any]]:
        payload = self.json("GET", repo_path(repo, "actions", "secrets"))
        raw = payload.get("secrets") if isinstance(payload, dict) else None
        if not isinstance(raw, list):
            raise GitHubTransportError("repository secrets response has no secrets list")
        return [dict(item) for item in raw if isinstance(item, Mapping)]

    def list_org_secrets(self, owner: str) -> list[dict[str, Any]]:
        path = f"/orgs/{urllib.parse.quote(owner, safe='')}/actions/secrets"
        payload = self.json("GET", path)
        raw = payload.get("secrets") if isinstance(payload, dict) else None
        if not isinstance(raw, list):
            raise GitHubTransportError("organization secrets response has no secrets list")
        return [dict(item) for item in raw if isinstance(item, Mapping)]

    def create_ref(self, repo: str, ref: str, sha: str) -> dict[str, Any]:
        full = ref if ref.startswith("refs/") else f"refs/{ref}"
        payload = self.json("POST", repo_path(repo, "git", "refs"), body={"ref": full, "sha": sha})
        if not isinstance(payload, dict):
            raise GitHubTransportError("create ref response is not an object")
        return payload

    def update_ref(self, repo: str, ref: str, sha: str, *, force: bool = False) -> dict[str, Any]:
        path = repo_path(repo, "git", "refs") + "/" + _ref_path(ref).removeprefix("refs/")
        payload = self.json("PATCH", path, body={"sha": sha, "force": force})
        if not isinstance(payload, dict):
            raise GitHubTransportError("update ref response is not an object")
        return payload

    def get_ref(self, repo: str, ref: str) -> dict[str, Any]:
        path = repo_path(repo, "git", "ref") + "/" + _ref_path(ref).removeprefix("refs/")
        payload = self.json("GET", path)
        if not isinstance(payload, dict):
            raise GitHubTransportError("ref response is not an object")
        return payload

    def delete_ref(self, repo: str, ref: str) -> None:
        path = repo_path(repo, "git", "refs") + "/" + _ref_path(ref).removeprefix("refs/")
        self.request("DELETE", path, allow=(204,))

    # -- git data API ---------------------------------------------------------------

    def create_blob(self, repo: str, content: bytes) -> str:
        body = {"content": base64.b64encode(content).decode("ascii"), "encoding": "base64"}
        payload = self.json("POST", repo_path(repo, "git", "blobs"), body=body)
        if not isinstance(payload, dict) or not isinstance(payload.get("sha"), str):
            raise GitHubTransportError("blob response has no sha")
        return str(payload["sha"])

    def create_tree(
        self, repo: str, entries: Sequence[Mapping[str, object]], *, base_tree: str | None = None
    ) -> str:
        body: dict[str, object] = {"tree": list(entries)}
        if base_tree:
            body["base_tree"] = base_tree
        payload = self.json("POST", repo_path(repo, "git", "trees"), body=body)
        if not isinstance(payload, dict) or not isinstance(payload.get("sha"), str):
            raise GitHubTransportError("tree response has no sha")
        return str(payload["sha"])

    def create_commit(
        self,
        repo: str,
        message: str,
        tree: str,
        parents: Sequence[str],
        *,
        author: Mapping[str, str] | None = None,
        committer: Mapping[str, str] | None = None,
    ) -> str:
        body: dict[str, object] = {"message": message, "tree": tree, "parents": list(parents)}
        if author is not None:
            body["author"] = dict(author)
        if committer is not None:
            body["committer"] = dict(committer)
        payload = self.json("POST", repo_path(repo, "git", "commits"), body=body)
        if not isinstance(payload, dict) or not isinstance(payload.get("sha"), str):
            raise GitHubTransportError("commit response has no sha")
        return str(payload["sha"])

    def create_commit_with_files(
        self,
        repo: str,
        files: Mapping[str, bytes | str],
        message: str,
        *,
        parents: Sequence[str] = (),
        author: Mapping[str, str] | None = None,
        committer: Mapping[str, str] | None = None,
    ) -> str:
        entries: list[dict[str, object]] = []
        for path, content in sorted(files.items()):
            data = content.encode("utf-8") if isinstance(content, str) else content
            sha = self.create_blob(repo, data)
            entries.append({"path": path, "mode": "100644", "type": "blob", "sha": sha})
        tree = self.create_tree(repo, entries)
        return self.create_commit(repo, message, tree, parents, author=author, committer=committer)

    # -- pull requests, comments, annotations ---------------------------------------

    def create_pull_request(
        self,
        repo: str,
        *,
        title: str,
        head: str,
        base: str,
        body: str = "",
        draft: bool = False,
    ) -> dict[str, Any]:
        payload = self.json(
            "POST",
            repo_path(repo, "pulls"),
            body={"title": title, "head": head, "base": base, "body": body, "draft": draft},
        )
        if not isinstance(payload, dict):
            raise GitHubTransportError("pull request response is not an object")
        return payload

    def get_pull_request(self, repo: str, number: int) -> dict[str, Any]:
        payload = self.json("GET", repo_path(repo, "pulls", str(number)))
        if not isinstance(payload, dict):
            raise GitHubTransportError("pull request response is not an object")
        return payload

    def update_pull_request(self, repo: str, number: int, *, state: str) -> dict[str, Any]:
        payload = self.json("PATCH", repo_path(repo, "pulls", str(number)), body={"state": state})
        return dict(payload) if isinstance(payload, Mapping) else {}

    def list_comments(self, repo: str, number: int) -> list[dict[str, Any]]:
        items = self._paged(repo_path(repo, "issues", str(number), "comments"))
        return [dict(item) for item in items if isinstance(item, Mapping)]

    def create_comment(self, repo: str, number: int, body: str) -> dict[str, Any]:
        payload = self.json(
            "POST", repo_path(repo, "issues", str(number), "comments"), body={"body": body}
        )
        return dict(payload) if isinstance(payload, Mapping) else {}

    def delete_comment(self, repo: str, comment_id: int) -> None:
        self.request("DELETE", repo_path(repo, "issues", "comments", str(comment_id)), allow=(204,))

    def list_check_run_annotations(self, repo: str, check_run_id: int) -> list[dict[str, Any]]:
        items = self._paged(repo_path(repo, "check-runs", str(check_run_id), "annotations"))
        return [dict(item) for item in items if isinstance(item, Mapping)]

    def get_issue_comment(self, repo: str, comment_id: int) -> dict[str, Any]:
        payload = self.json(
            "GET",
            repo_path(repo, "issues", "comments", str(comment_id)),
            accept="application/vnd.github.full+json",
        )
        if not isinstance(payload, dict):
            raise GitHubTransportError("issue comment response is not an object")
        return payload

    def create_label(self, repo: str, name: str, *, color: str = "ededed") -> dict[str, Any]:
        payload = self.json("POST", repo_path(repo, "labels"), body={"name": name, "color": color})
        if not isinstance(payload, dict):
            raise GitHubTransportError("label response is not an object")
        return payload

    def add_issue_labels(self, repo: str, number: int, labels: Sequence[str]) -> list[Any]:
        payload = self.json(
            "POST",
            repo_path(repo, "issues", str(number), "labels"),
            body={"labels": list(labels)},
        )
        if not isinstance(payload, list):
            raise GitHubTransportError("add labels response is not a list")
        return payload

    def delete_label(self, repo: str, name: str) -> None:
        self.request("DELETE", repo_path(repo, "labels", name), allow=(204,))

    # -- workflows, runs, jobs, logs, artifacts -------------------------------------

    def dispatch_workflow(
        self, repo: str, workflow_id: str, ref: str, inputs: Mapping[str, object] | None = None
    ) -> None:
        body: dict[str, object] = {"ref": ref}
        if inputs:
            body["inputs"] = {key: str(value) for key, value in inputs.items()}
        self.request(
            "POST",
            repo_path(repo, "actions", "workflows", workflow_id, "dispatches"),
            body=body,
            allow=(204,),
        )

    def list_workflow_runs(
        self, repo: str, workflow_id: str, *, branch: str | None = None
    ) -> list[dict[str, Any]]:
        query: dict[str, object] = {}
        if branch:
            query["branch"] = branch
        items = self._paged(
            repo_path(repo, "actions", "workflows", workflow_id, "runs"),
            key="workflow_runs",
            query=query,
        )
        return [dict(item) for item in items if isinstance(item, Mapping)]

    def list_repository_runs(
        self,
        repo: str,
        *,
        head_sha: str | None = None,
        event: str | None = None,
        branch: str | None = None,
    ) -> list[dict[str, Any]]:
        query: dict[str, object] = {}
        if head_sha:
            query["head_sha"] = head_sha
        if event:
            query["event"] = event
        if branch:
            query["branch"] = branch
        items = self._paged(repo_path(repo, "actions", "runs"), key="workflow_runs", query=query)
        return [dict(item) for item in items if isinstance(item, Mapping)]

    def get_workflow_run(self, repo: str, run_id: int) -> dict[str, Any]:
        payload = self.json("GET", repo_path(repo, "actions", "runs", str(run_id)))
        if not isinstance(payload, dict):
            raise GitHubTransportError("workflow run response is not an object")
        return payload

    def list_run_jobs(self, repo: str, run_id: int) -> list[dict[str, Any]]:
        items = self._paged(repo_path(repo, "actions", "runs", str(run_id), "jobs"), key="jobs")
        return [dict(item) for item in items if isinstance(item, Mapping)]

    def _download_bytes(self, path: str) -> bytes:
        # The REST API rejects an octet-stream Accept header with HTTP 415; it replies with
        # a redirect (or the bytes), and the signed external URL is fetched without auth.
        response = self.request("GET", path, accept=JSON_ACCEPT, allow=(200, 302, 301, 307, 308))
        if response.status == 200:
            return response.body
        location = response.headers.get("location")
        if not location:
            raise GitHubTransportError(f"redirect from {path} has no Location header")
        target = resolve_https_redirect(self.api_url + path, location)
        external = self.transport.fetch_external(target)
        if external.status != 200:
            raise GitHubTransportError(f"download failed with HTTP {external.status}")
        return external.body

    def get_job_log(self, repo: str, job_id: int) -> str:
        data = self._download_bytes(repo_path(repo, "actions", "jobs", str(job_id), "logs"))
        return data.decode("utf-8", "replace")

    def list_run_artifacts(self, repo: str, run_id: int) -> list[dict[str, Any]]:
        items = self._paged(
            repo_path(repo, "actions", "runs", str(run_id), "artifacts"), key="artifacts"
        )
        return [dict(item) for item in items if isinstance(item, Mapping)]

    def download_artifact(
        self, repo: str, run_id: int, artifact: Mapping[str, Any], dest: Path
    ) -> list[Path]:
        try:
            return self.transport.download_artifact(repo, run_id, artifact, dest)
        except NotImplementedError:
            artifact_id = artifact.get("id")
            if not isinstance(artifact_id, int):
                raise GitHubTransportError("artifact metadata has no integer id") from None
            data = self._download_bytes(
                repo_path(repo, "actions", "artifacts", str(artifact_id), "zip")
            )
            return extract_zip_bytes(data, dest)

    def rerun_workflow(self, repo: str, run_id: int) -> None:
        self.request(
            "POST", repo_path(repo, "actions", "runs", str(run_id), "rerun"), allow=(201, 204)
        )

    def approve_workflow_run(self, repo: str, run_id: int) -> None:
        self.request(
            "POST",
            repo_path(repo, "actions", "runs", str(run_id), "approve"),
            allow=(201, 204, 200),
        )

    def list_code_scanning_analyses(
        self, repo: str, *, ref: str | None = None, pr: int | None = None
    ) -> list[dict[str, Any]]:
        query: dict[str, object] = {}
        if ref:
            query["ref"] = ref
        if pr is not None:
            query["pr"] = pr
        payload = self.json("GET", repo_path(repo, "code-scanning", "analyses"), query=query)
        if not isinstance(payload, list):
            raise GitHubTransportError("code scanning analyses response is not a list")
        return [dict(item) for item in payload if isinstance(item, Mapping)]
