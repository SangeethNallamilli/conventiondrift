"""Request building and HTTP transports for the Set T sandbox drivers (CON-56 slice 1).

Two transports sit behind the same small interface:

* :class:`UrllibTokenTransport` sends a prepared request with a bearer token over stdlib
  ``urllib``. The token is placed only in the ``Authorization`` header of API requests, and
  redirects are returned to the caller rather than followed.
* :class:`GhCliTransport` sends API requests through the already-authenticated ``gh api``
  CLI, so no token ever enters this process. Signed download URLs are fetched without auth,
  following https redirects only.

Both share the same pure request builder (:func:`prepare_request`) and are covered offline by
fake transports and local loopback servers; no test here needs the internet.
"""

from __future__ import annotations

import io
import json
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Protocol

from e2e.config import DEFAULT_API_URL

API_VERSION: Final = "2022-11-28"
USER_AGENT: Final = "conventiondrift-e2e"
JSON_ACCEPT: Final = "application/vnd.github+json"
_METHODS: Final = frozenset({"GET", "POST", "PATCH", "PUT", "DELETE"})
_STATUS_LINE: Final = re.compile(rb"^HTTP/\S+\s+(\d{3})(?:\s.*)?$")
_GH_TIMEOUT_SECONDS: Final = 120.0


class GitHubTransportError(RuntimeError):
    """The request could not be sent or the transport returned an unusable reply."""


class GitHubApiError(RuntimeError):
    """The GitHub API answered with an error status. Never contains request headers."""

    def __init__(self, status: int, method: str, path: str, body: bytes) -> None:
        self.status = status
        self.method = method
        self.path = path
        detail = body[:400].decode("utf-8", "replace").strip()
        suffix = f": {detail}" if detail else ""
        super().__init__(f"GitHub API {method} {path} returned HTTP {status}{suffix}")


@dataclass(frozen=True, slots=True)
class HttpRequest:
    """One prepared HTTP request. Headers are omitted from ``repr`` (they may hold a token)."""

    method: str
    url: str
    headers: Mapping[str, str] = field(repr=False)
    body: bytes | None = None
    timeout: float = 30.0


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes

    def json(self) -> Any:
        try:
            return json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise GitHubTransportError(f"response is not valid JSON: {error}") from error


class Transport(Protocol):
    """How a prepared request is executed. Tests inject an in-memory fake."""

    def send(self, request: HttpRequest) -> HttpResponse: ...

    def fetch_external(self, url: str) -> HttpResponse: ...

    def download_artifact(
        self, repo: str, run_id: int, artifact: Mapping[str, Any], dest: Path
    ) -> list[Path]: ...


def encode_query(query: Mapping[str, object] | Sequence[tuple[str, object]] | None) -> str:
    """Encode a query string, dropping ``None`` values and keeping deterministic order."""
    if query is None:
        return ""
    items = query.items() if isinstance(query, Mapping) else query
    pairs: list[tuple[str, str]] = []
    for key, value in items:
        if value is None:
            continue
        if isinstance(value, bool):
            pairs.append((key, "true" if value else "false"))
        else:
            pairs.append((key, str(value)))
    return urllib.parse.urlencode(sorted(pairs))


def prepare_request(
    api_url: str,
    method: str,
    path: str,
    *,
    token: str | None = None,
    query: Mapping[str, object] | Sequence[tuple[str, object]] | None = None,
    body: Any | None = None,
    accept: str = JSON_ACCEPT,
    timeout: float = 30.0,
) -> HttpRequest:
    """Build one API request. Pure; validates the method, path and query shape."""
    verb = method.upper()
    if verb not in _METHODS:
        raise ValueError(f"unsupported HTTP method: {method!r}")
    if not path.startswith("/") or path.startswith("//") or "://" in path or ".." in path:
        raise ValueError(f"unsafe API path: {path!r}")
    if not api_url.startswith("https://"):
        raise ValueError("api_url must be an https URL")
    url = api_url.rstrip("/") + path
    encoded = encode_query(query)
    if encoded:
        url = f"{url}?{encoded}"
    headers: dict[str, str] = {
        "Accept": accept,
        "X-GitHub-Api-Version": API_VERSION,
        "User-Agent": USER_AGENT,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data: bytes | None = None
    if body is not None:
        data = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
        headers["Content-Type"] = "application/json"
    return HttpRequest(method=verb, url=url, headers=headers, body=data, timeout=timeout)


def repo_path(repo: str, *parts: str, query: Mapping[str, object] | None = None) -> str:
    """``/repos/{owner}/{name}/...`` with each trailing part URL-quoted."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError(f"invalid repository: {repo!r}")
    encoded = [urllib.parse.quote(part, safe="") for part in parts]
    base = "/repos/" + repo + ("/" + "/".join(encoded) if encoded else "")
    if query:
        encoded_query = encode_query(query)
        if encoded_query:
            return f"{base}?{encoded_query}"
    return base


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Leave redirects to callers so headers (above all Authorization) are never copied."""

    def redirect_request(
        self,
        req: Any,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        return None


def _open_urllib(request: HttpRequest) -> HttpResponse:
    """Send one request without following redirects; return 3xx replies to the caller."""
    req = urllib.request.Request(  # noqa: S310
        request.url, data=request.body, headers=dict(request.headers), method=request.method
    )
    opener = urllib.request.build_opener(_NoRedirectHandler())
    try:
        with opener.open(req, timeout=request.timeout) as response:
            headers = {key.lower(): value for key, value in response.headers.items()}
            return HttpResponse(status=int(response.status), headers=headers, body=response.read())
    except urllib.error.HTTPError as error:
        try:
            body = error.read()
        finally:
            error.close()
        headers = {key.lower(): value for key, value in (error.headers or {}).items()}
        return HttpResponse(status=int(error.code), headers=headers, body=body)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise GitHubTransportError(
            f"request failed: {request.method} {request.url}: {type(error).__name__}"
        ) from error


def resolve_https_redirect(base_url: str, location: str) -> str:
    """Resolve a Location header and refuse anything but an absolute https URL."""
    target = urllib.parse.urljoin(base_url, location)
    parsed = urllib.parse.urlsplit(target)
    if parsed.scheme != "https" or not parsed.netloc:
        raise GitHubTransportError("refusing to follow a redirect to a non-https URL")
    return target


def fetch_public_url(url: str, *, timeout: float = 60.0) -> HttpResponse:
    """GET a signed download URL without any Authorization header, following https only."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise GitHubTransportError("refusing to fetch a non-https URL")
    current = url
    for _ in range(5):
        request = HttpRequest(
            method="GET", url=current, headers={"User-Agent": USER_AGENT}, timeout=timeout
        )
        response = _open_urllib(request)
        if response.status not in {301, 302, 303, 307, 308}:
            return response
        location = response.headers.get("location")
        if not location:
            raise GitHubTransportError("redirect from public download has no Location header")
        current = resolve_https_redirect(current, location)
    raise GitHubTransportError("too many redirects fetching public download")


def extract_zip_bytes(data: bytes, dest: Path) -> list[Path]:
    """Extract an artifact ZIP under ``dest``, refusing path traversal entries."""
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    written: list[Path] = []
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as error:
        raise GitHubTransportError(f"artifact is not a zip archive: {error}") from error
    with archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            target = (root / info.filename).resolve()
            if not target.is_relative_to(root):
                raise GitHubTransportError(f"artifact entry escapes destination: {info.filename!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(info))
            written.append(target)
    return written


@dataclass(frozen=True, slots=True)
class UrllibTokenTransport:
    """Send prepared requests over stdlib urllib with a bearer token."""

    api_url: str = DEFAULT_API_URL

    def send(self, request: HttpRequest) -> HttpResponse:
        return _open_urllib(request)

    def fetch_external(self, url: str) -> HttpResponse:
        return fetch_public_url(url)

    def download_artifact(
        self, repo: str, run_id: int, artifact: Mapping[str, Any], dest: Path
    ) -> list[Path]:
        raise NotImplementedError("GitHubClient downloads artifacts through the REST client")


def parse_gh_include_output(raw: bytes) -> HttpResponse:
    """Parse ``gh api --include`` output: one or more HTTP status/header blocks plus body."""
    separator = b"\r\n\r\n" if b"\r\n\r\n" in raw else b"\n\n"
    if separator not in raw:
        raise GitHubTransportError("gh api --include output has no header separator")
    header_blob, body = raw.split(separator, 1)
    lines = header_blob.replace(b"\r\n", b"\n").split(b"\n")
    status: int | None = None
    headers: dict[str, str] = {}
    for line in lines:
        match = _STATUS_LINE.match(line)
        if match is not None:
            status = int(match.group(1))
            headers = {}
            continue
        if b":" in line:
            key, value = line.split(b":", 1)
            headers[key.decode("latin-1").strip().lower()] = value.decode("latin-1").strip()
    if status is None:
        raise GitHubTransportError("gh api --include output has no HTTP status line")
    # A proxy CONNECT reply or 100 Continue block can precede the real response.
    while status == 100 or (status == 200 and body.startswith(b"HTTP/")):
        if separator not in body:
            break
        next_header, next_body = body.split(separator, 1)
        parsed_head = parse_gh_include_output(next_header + separator + b"")
        status = parsed_head.status
        headers = dict(parsed_head.headers)
        body = next_body
    return HttpResponse(status=status, headers=headers, body=body)


@dataclass(frozen=True, slots=True)
class GhCliTransport:
    """Send API requests through the authenticated ``gh api`` CLI (no token in-process)."""

    api_url: str = DEFAULT_API_URL

    def __post_init__(self) -> None:
        if self.api_url.rstrip("/") != DEFAULT_API_URL:
            raise GitHubTransportError(
                "the gh CLI transport only supports https://api.github.com; "
                "use CD_E2E_TRANSPORT=token for a custom API URL"
            )

    def send(self, request: HttpRequest) -> HttpResponse:
        parsed = urllib.parse.urlsplit(request.url)
        endpoint = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        accept = request.headers.get("Accept", JSON_ACCEPT)
        command = [
            "gh",
            "api",
            "--method",
            request.method,
            "--header",
            f"Accept: {accept}",
            "--include",
        ]
        stdin: bytes | None = None
        if request.body is not None:
            command += ["--input", "-"]
            stdin = request.body
        command.append(endpoint)
        try:
            completed = subprocess.run(  # noqa: S603 - argv list, no shell
                command,
                input=stdin,
                capture_output=True,
                timeout=_GH_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise GitHubTransportError(f"gh api failed to start: {type(error).__name__}") from error
        if completed.returncode != 0:
            detail = completed.stderr.decode("utf-8", "replace").strip()[:400]
            raise GitHubTransportError(
                f"gh api {request.method} {parsed.path} exited {completed.returncode}: {detail}"
            )
        return parse_gh_include_output(completed.stdout)

    def fetch_external(self, url: str) -> HttpResponse:
        return fetch_public_url(url)

    def download_artifact(
        self, repo: str, run_id: int, artifact: Mapping[str, Any], dest: Path
    ) -> list[Path]:
        name = artifact.get("name")
        if not isinstance(name, str) or not name:
            raise GitHubTransportError("artifact metadata has no usable name")
        dest.mkdir(parents=True, exist_ok=True)
        command = [
            "gh",
            "run",
            "download",
            str(run_id),
            "--repo",
            repo,
            "--name",
            name,
            "--dir",
            str(dest),
        ]
        try:
            completed = subprocess.run(  # noqa: S603 - argv list, no shell
                command, capture_output=True, timeout=_GH_TIMEOUT_SECONDS, check=False
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise GitHubTransportError(f"gh run download failed: {type(error).__name__}") from error
        if completed.returncode != 0:
            detail = completed.stderr.decode("utf-8", "replace").strip()[:400]
            raise GitHubTransportError(
                f"gh run download {run_id} ({name}) exited {completed.returncode}: {detail}"
            )
        return sorted(path for path in dest.rglob("*") if path.is_file())
