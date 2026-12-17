"""Response parsers and polling helpers for the sandbox drivers (CON-56 slice 1).

All parsing here is pure and covered by offline unit tests. The live drivers never report a
pass from cached or guessed state: every assertion reads an API response or run log through
these parsers, and polling fails closed on timeout.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, TypeVar
from urllib.parse import urlsplit

T = TypeVar("T")
STICKY_MARKER = "<!-- conventiondrift:sticky v1 -->"
BOT_LOGIN = "github-actions[bot]"
BOT_TYPE = "Bot"


class DriverError(RuntimeError):
    """A live driver precondition or observation is not usable."""


class DriverTimeout(DriverError):
    """Polling did not reach the expected state before the deadline."""


_LOG_PREFIX: Final = re.compile(r"^\d{4}-\d{2}-\d{2}T[0-9:.]+Z\s?")
_ANSI_CSI: Final = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def clean_log_lines(log_text: str) -> list[str]:
    """Strip BOM, Actions timestamp prefixes and ANSI CSI sequences from every log line."""
    lines: list[str] = []
    for raw in log_text.splitlines():
        line = raw.replace("\ufeff", "")
        line = _LOG_PREFIX.sub("", line)
        lines.append(_ANSI_CSI.sub("", line))
    return lines


def marker_block(lines: Sequence[str], begin: str, end: str) -> str:
    """Text between standalone ``begin`` and ``end`` marker lines.

    Matching the stripped line exactly ignores echoed shell commands such as
    ``echo "CD_E2E_OUTPUTS_BEGIN"`` that GitHub prints before the real output.
    """
    start: int | None = None
    for index, line in enumerate(lines):
        candidate = line.strip()
        if start is None:
            if candidate == begin:
                start = index
            continue
        if candidate == end:
            return "\n".join(lines[start + 1 : index]).strip()
    if start is None:
        raise DriverError(f"log marker {begin!r} not found")
    raise DriverError(f"log marker {end!r} not found after {begin!r}")


def _mapping(value: object, what: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise DriverError(f"{what} must be a JSON object")
    return value


def _string(payload: Mapping[str, Any], key: str, what: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str):
        raise DriverError(f"{what}.{key} must be a string")
    return value


def _int(payload: Mapping[str, Any], key: str, what: str) -> int:
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise DriverError(f"{what}.{key} must be an integer")
    return value


@dataclass(frozen=True, slots=True)
class RunSummary:
    id: int
    status: str
    conclusion: str | None
    head_sha: str
    run_attempt: int
    event: str
    head_branch: str | None
    html_url: str
    path: str

    @property
    def completed(self) -> bool:
        return self.status == "completed"

    @property
    def succeeded(self) -> bool:
        return self.completed and self.conclusion == "success"


def parse_run(payload: object) -> RunSummary:
    data = _mapping(payload, "workflow run")
    conclusion = data.get("conclusion")
    if conclusion is not None and not isinstance(conclusion, str):
        raise DriverError("workflow run.conclusion must be a string or null")
    head_branch = data.get("head_branch")
    if head_branch is not None and not isinstance(head_branch, str):
        raise DriverError("workflow run.head_branch must be a string or null")
    return RunSummary(
        id=_int(data, "id", "workflow run"),
        status=_string(data, "status", "workflow run"),
        conclusion=conclusion,
        head_sha=_string(data, "head_sha", "workflow run"),
        run_attempt=int(data.get("run_attempt", 1) or 1),
        event=_string(data, "event", "workflow run"),
        head_branch=head_branch,
        html_url=str(data.get("html_url", "")),
        path=str(data.get("path", "")),
    )


@dataclass(frozen=True, slots=True)
class JobSummary:
    id: int
    name: str
    status: str
    conclusion: str | None

    @property
    def succeeded(self) -> bool:
        return self.status == "completed" and self.conclusion == "success"


def parse_jobs(payload: object) -> tuple[JobSummary, ...]:
    data = _mapping(payload, "jobs payload")
    raw = data.get("jobs")
    if not isinstance(raw, list):
        raise DriverError("jobs payload.jobs must be a list")
    jobs: list[JobSummary] = []
    for index, item in enumerate(raw):
        entry = _mapping(item, f"jobs[{index}]")
        conclusion = entry.get("conclusion")
        if conclusion is not None and not isinstance(conclusion, str):
            raise DriverError(f"jobs[{index}].conclusion must be a string or null")
        jobs.append(
            JobSummary(
                id=_int(entry, "id", f"jobs[{index}]"),
                name=_string(entry, "name", f"jobs[{index}]"),
                status=_string(entry, "status", f"jobs[{index}]"),
                conclusion=conclusion,
            )
        )
    return tuple(jobs)


@dataclass(frozen=True, slots=True)
class Annotation:
    path: str
    start_line: int
    end_line: int
    level: str
    message: str
    title: str


_RUNNER_STEP_FAILURE: Final = re.compile(r"Process completed with exit code \d+\.?")


def is_runner_step_failure_annotation(annotation: Annotation) -> bool:
    """Whether GitHub's runner generated its generic failed-step exit-code annotation.

    A step that exits non-zero makes GitHub attach a failure annotation at ``.github``
    with the exit status. It is a runner artifact, not an Action annotation, so live
    drivers filter it out and assert against product output only.
    """
    return (
        annotation.level == "failure"
        and annotation.path == ".github"
        and _RUNNER_STEP_FAILURE.fullmatch(annotation.message) is not None
    )


def parse_annotations(payload: object) -> tuple[Annotation, ...]:
    if not isinstance(payload, list):
        raise DriverError("annotations payload must be a list")
    out: list[Annotation] = []
    for index, item in enumerate(payload):
        entry = _mapping(item, f"annotations[{index}]")
        start = _int(entry, "start_line", f"annotations[{index}]")
        end_raw = entry.get("end_line")
        end = start if end_raw is None else _int(entry, "end_line", f"annotations[{index}]")
        out.append(
            Annotation(
                path=_string(entry, "path", f"annotations[{index}]"),
                start_line=start,
                end_line=end,
                level=_string(entry, "annotation_level", f"annotations[{index}]"),
                message=_string(entry, "message", f"annotations[{index}]"),
                title=str(entry.get("title") or ""),
            )
        )
    return tuple(out)


@dataclass(frozen=True, slots=True)
class ArtifactInfo:
    id: int
    name: str
    size_in_bytes: int
    expired: bool
    run_id: int | None


def parse_artifacts(payload: object) -> tuple[ArtifactInfo, ...]:
    data = _mapping(payload, "artifacts payload")
    raw = data.get("artifacts")
    if not isinstance(raw, list):
        raise DriverError("artifacts payload.artifacts must be a list")
    out: list[ArtifactInfo] = []
    for index, item in enumerate(raw):
        entry = _mapping(item, f"artifacts[{index}]")
        run = entry.get("workflow_run")
        run_id: int | None = None
        if isinstance(run, Mapping) and isinstance(run.get("id"), int):
            run_id = int(run["id"])
        out.append(
            ArtifactInfo(
                id=_int(entry, "id", f"artifacts[{index}]"),
                name=_string(entry, "name", f"artifacts[{index}]"),
                size_in_bytes=int(entry.get("size_in_bytes", 0) or 0),
                expired=bool(entry.get("expired", False)),
                run_id=run_id,
            )
        )
    return tuple(out)


def parse_comments(payload: object) -> tuple[Mapping[str, Any], ...]:
    if not isinstance(payload, list):
        raise DriverError("comments payload must be a list")
    return tuple(_mapping(item, f"comments[{index}]") for index, item in enumerate(payload))


def is_sticky_comment(comment: Mapping[str, Any], repo: str, number: int) -> bool:
    """Mirror the product's I-3 identity: bot author, sticky line 1, issue URL for this PR."""
    try:
        user = comment.get("user")
        body = comment.get("body")
        issue_url = comment.get("issue_url")
        if not isinstance(body, str) or not isinstance(issue_url, str):
            return False
        first = body.split("\n", 1)[0].rstrip("\r")
        path = urlsplit(issue_url).path.casefold()
        cid = comment.get("id")
        return (
            type(cid) is int
            and cid >= 1
            and isinstance(user, Mapping)
            and user.get("login") == BOT_LOGIN
            and user.get("type") == BOT_TYPE
            and first == STICKY_MARKER
            and path.endswith(f"/repos/{repo}/issues/{number}".casefold())
        )
    except (AttributeError, ValueError, TypeError):
        return False


def sticky_comments(
    comments: Sequence[Mapping[str, Any]], repo: str, number: int
) -> list[dict[str, Any]]:
    return [dict(c) for c in comments if is_sticky_comment(c, repo, number)]


@dataclass(frozen=True, slots=True)
class EgressDestination:
    host: str
    port: int | None
    via: str
    allowed: bool | None = None


@dataclass(frozen=True, slots=True)
class EgressLog:
    mode: str
    destinations: tuple[EgressDestination, ...]
    blocked_attempts: tuple[EgressDestination, ...]


def _egress_item(item: object) -> EgressDestination:
    if isinstance(item, str):
        host = item.strip()
        if not host:
            raise DriverError("egress destination string is empty")
        return EgressDestination(host=host, port=None, via="unknown")
    entry = _mapping(item, "egress destination")
    host = _string(entry, "host", "egress destination").strip()
    if not host:
        raise DriverError("egress destination host is empty")
    port_raw = entry.get("port")
    port = int(port_raw) if isinstance(port_raw, int) and not isinstance(port_raw, bool) else None
    allowed_raw = entry.get("allowed")
    allowed = allowed_raw if isinstance(allowed_raw, bool) else None
    return EgressDestination(
        host=host, port=port, via=str(entry.get("via") or "unknown"), allowed=allowed
    )


def parse_egress_log(data: str | bytes | Mapping[str, Any]) -> EgressLog:
    """Parse the ``egress-log.json`` artifact written by ``templates/egress_audit.py``."""
    if isinstance(data, (str, bytes)):
        try:
            payload = json.loads(data)
        except json.JSONDecodeError as error:
            raise DriverError(f"egress log is not valid JSON: {error}") from error
    else:
        payload = dict(data)
    if not isinstance(payload, Mapping):
        raise DriverError("egress log must be a JSON object")
    mode = str(payload.get("mode") or "")
    if not mode:
        raise DriverError("egress log.mode must be a non-empty string")
    destinations_raw = payload.get("destinations")
    if not isinstance(destinations_raw, list):
        raise DriverError("egress log.destinations must be a list")
    blocked_raw = payload.get("blocked_attempts") or []
    if not isinstance(blocked_raw, list):
        raise DriverError("egress log.blocked_attempts must be a list")
    return EgressLog(
        mode=mode,
        destinations=tuple(_egress_item(item) for item in destinations_raw),
        blocked_attempts=tuple(_egress_item(item) for item in blocked_raw),
    )


def _normalise_host(host: str) -> str:
    return host.strip().strip("[]").casefold().rstrip(".")


def non_allowed_destinations(
    log: EgressLog, allowed_hosts: Sequence[str], *, include_blocked: bool = True
) -> list[EgressDestination]:
    """Destinations outside the allow-list (empty list means only allowed hosts were seen)."""
    allowed = {_normalise_host(host) for host in allowed_hosts}
    unexpected = [d for d in log.destinations if _normalise_host(d.host) not in allowed]
    if include_blocked:
        unexpected.extend(d for d in log.blocked_attempts if _normalise_host(d.host) not in allowed)
    return unexpected


def poll_until(
    fetch: Callable[[], T],
    predicate: Callable[[T], bool],
    *,
    timeout: float,
    interval: float,
    description: str,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> T:
    """Poll ``fetch`` until ``predicate`` holds; raise :class:`DriverTimeout` on the deadline."""
    deadline = monotonic() + timeout
    while True:
        value = fetch()
        if predicate(value):
            return value
        if monotonic() >= deadline:
            raise DriverTimeout(f"timed out after {timeout:g}s waiting for {description}")
        sleep(interval)


def matching_code_scanning_analyses(
    analyses: Sequence[Mapping[str, Any]], *, merge_commit_sha: str | None, pr_number: int
) -> list[dict[str, Any]]:
    """Analyses from our Action for the PR: uploaded at the merge commit or PR merge ref."""
    expected_ref = f"refs/pull/{pr_number}/merge"
    matching: list[dict[str, Any]] = []
    for item in analyses:
        tool = item.get("tool")
        if not isinstance(tool, Mapping):
            continue
        if str(tool.get("name", "")).casefold() != "conventiondrift":
            continue
        at_merge_commit = (
            bool(merge_commit_sha) and str(item.get("commit_sha", "")) == merge_commit_sha
        )
        at_merge_ref = item.get("ref") == expected_ref
        if at_merge_commit or at_merge_ref:
            matching.append(dict(item))
    return matching


def extract_marked(text: str, begin: str, end: str, *, what: str) -> str:
    """Return the text between two literal markers in a job log."""
    start = text.find(begin)
    if start < 0:
        raise DriverError(f"{what}: marker {begin!r} not found in log")
    start += len(begin)
    stop = text.find(end, start)
    if stop < 0:
        raise DriverError(f"{what}: marker {end!r} not found after {begin!r}")
    return text[start:stop].strip()
