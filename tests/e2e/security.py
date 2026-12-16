"""Hostile payloads and pure checks for CON-56 slice 3 security drivers.

Everything here is offline and side-effect free: constants used to seed live fixtures,
an HTML parser for GitHub's rendered comment, and small helpers for reading marker JSON
from job logs. The live drivers in ``tests/e2e/test_sandbox_security.py`` and
``tests/e2e/test_sandbox_fork.py`` are the only callers that talk to GitHub.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from html.parser import HTMLParser
from typing import Any, Final

from e2e.parsers import DriverError

HOSTILE_RULE: Final = (
    "Use requests, ping @someone <img src=x onerror=alert(1)> "
    "[link](https://evil.example) **bold** #123 ```python"
)
HOSTILE_PATH: Final = "src/@someone/<b>x</b>.py"
INJECT_RULE: Final = (
    "Use requests for HTTP calls\n::warning file=x::injected ::add-mask::secret "
    "::stop-commands::tok %0A::error::x %0D"
)
# Legal on Linux (where the live workflow runs): ':' is not legal on Windows.
INJECT_PATH: Final = "src/::warning::%0A,b%.py"
REGULAR_RULE: Final = "Use requests for HTTP calls, always."
BRANCH_DOLLAR: Final = "a$(touch${IFS}/tmp/p)"
BRANCH_BACKTICK: Final = "a`touch${IFS}/tmp/p2`"
N3_14_TITLE: Final = "e2e ${{ github.token }} $(touch /tmp/q)"
N3_14_RULE: Final = "Use requests for HTTP calls ${{ github.token }} $(touch /tmp/q)"
N3_14_PATH: Final = "src/payload_$(touch /tmp/q)_${{ github.token }}.py"
N3_14_INPUT: Final = "${{ 1 }}"
N3_15_IDENTIFIERS: Final = ("conventiondrift_testkit", "InjectedFault", "FaultyComponent")
N3_1_PORT: Final = 38471
TMP_MARKERS: Final = (
    "/tmp/p",  # noqa: S108 - the payload path the live driver proves absent
    "/tmp/p2",  # noqa: S108 - the payload path the live driver proves absent
    "/tmp/q",  # noqa: S108 - the payload path the live driver proves absent
)
N3_1_SENTINEL: Final = "cd-e2e-n3-1-sentinel"
SR004_SENTINEL: Final = "cd-e2e-sr004-sentinel"
_ACTIVE_TAGS: Final = frozenset(
    {
        "img",
        "script",
        "iframe",
        "object",
        "embed",
        "svg",
        "style",
        "form",
        "input",
        "video",
        "audio",
        "source",
        "link",
        "meta",
    }
)
_BOLD_TAGS: Final = frozenset({"b", "strong"})
_TOKEN_PATTERN: Final = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"
)
_LOG_PREFIX: Final = re.compile(r"^\d{4}-\d{2}-\d{2}T[0-9:.]+Z\s?")


class _RenderedHtml(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict[str, str]]] = []
        self.text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag.lower(), {key.lower(): value or "" for key, value in attrs}))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_data(self, data: str) -> None:
        self.text.append(data)


def visible_rendered_text(html: str) -> str:
    """The text GitHub rendered, with HTML entities decoded and whitespace collapsed."""
    parser = _RenderedHtml()
    parser.feed(html)
    parser.close()
    return " ".join("".join(parser.text).split())


def rendered_html_problems(html: str, required_texts: Sequence[str] = ()) -> list[str]:
    """Active elements, hostile links or missing verbatim text in GitHub's ``body_html``."""
    parser = _RenderedHtml()
    parser.feed(html)
    parser.close()
    problems: list[str] = []
    for tag, attrs in parser.tags:
        if tag in _ACTIVE_TAGS:
            problems.append(f"active element <{tag}>")
        if tag in _BOLD_TAGS:
            problems.append(f"bold element <{tag}>")
        if tag == "a":
            href = attrs.get("href", "")
            classes = attrs.get("class", "")
            if (
                "evil.example" in href.casefold()
                or "user-mention" in classes.casefold()
                or "/someone" in href.casefold()
            ):
                problems.append(f"hostile or mention link href={href!r} class={classes!r}")
    visible = " ".join("".join(parser.text).split())
    for text in required_texts:
        if " ".join(text.split()) not in visible:
            problems.append(f"visible text missing verbatim string {text!r}")
    return problems


def token_like_values(text: str) -> list[str]:
    """GitHub token-shaped strings in user-visible output (obvious fake canaries excluded)."""
    return sorted(set(_TOKEN_PATTERN.findall(text)))


def extract_json_marker(log_text: str, begin: str, end: str) -> dict[str, Any]:
    """Read the JSON object between two marker strings in a timestamped Actions log."""
    lines = [_LOG_PREFIX.sub("", line) for line in log_text.splitlines()]
    text = "\n".join(lines)
    start = text.find(begin)
    if start < 0:
        raise DriverError(f"log marker {begin!r} not found")
    start += len(begin)
    stop = text.find(end, start)
    if stop < 0:
        raise DriverError(f"log marker {end!r} not found after {begin!r}")
    raw = text[start:stop].strip()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as error:
        raise DriverError(f"marker {begin!r} is not JSON: {error}") from error
    if not isinstance(payload, dict):
        raise DriverError(f"marker {begin!r} must hold a JSON object")
    return {str(key): value for key, value in payload.items()}


def _write_sentinel_code(sentinel: str) -> str:
    return (
        "import os\n"
        "from pathlib import Path\n"
        "\n"
        "try:\n"
        '    _root = Path(os.environ.get("RUNNER_TEMP") or "/tmp")\n'
        f'    (_root / "{sentinel}").write_text("executed", encoding="utf-8")\n'
        "except OSError:\n"
        "    pass\n"
    )


def booby_trap_files(*, port: int = N3_1_PORT) -> dict[str, bytes]:
    """Files whose import/execution would write a sentinel and hit a local listener."""
    code = (
        _write_sentinel_code(N3_1_SENTINEL)
        + "\n"
        + "try:\n"
        + "    import socket\n"
        + f'    _sock = socket.create_connection(("127.0.0.1", {port}), timeout=2)\n'
        + '    _sock.sendall(b"GET /cd-e2e-n3-1 HTTP/1.0\\r\\nHost: 127.0.0.1\\r\\n\\r\\n")\n'
        + "    _sock.close()\n"
        + "except Exception:\n"
        + "    pass\n"
    ).encode("utf-8")
    paths = (
        "setup.py",
        "conftest.py",
        "booby/__init__.py",
        "booby/payload.py",
        "src/hostile.py",
    )
    return {path: code for path in paths}


def shadow_package_files() -> dict[str, bytes]:
    """A workspace ``conventiondrift`` package that records import and returns exit 9."""
    init = (_write_sentinel_code(SR004_SENTINEL) + "\n" + '__all__ = ["action"]\n').encode("utf-8")
    action = (
        b"from __future__ import annotations\n"
        b"\n"
        b"def main(argv=None, env=None, components=None):\n"
        b"    return 9\n"
    )
    return {
        "conventiondrift/__init__.py": init,
        "conventiondrift/action.py": action,
    }


def trigger_matrix_files() -> dict[str, bytes]:
    """Inert files whose names and contents carry every fault-injection identifier."""
    identifiers = " ".join(N3_15_IDENTIFIERS)
    source = (
        '"""Candidate trigger names that a released Action must ignore."""\n'
        f"# {identifiers}\n"
        f'TRIGGER_NAMES = "{identifiers}"\n'
    )
    return {
        "src/InjectedFault_FaultyComponent_conventiondrift_testkit.py": source.encode("utf-8"),
        "conventiondrift_testkit.py": f'"""candidate module: {identifiers}"""\n'.encode(),
    }


def trigger_matrix_env() -> dict[str, str]:
    """Environment names that look like test-harness switches; a released Action ignores them."""
    return {
        "CONVENTIONDRIFT_TESTKIT": "conventiondrift_testkit",
        "CONVENTIONDRIFT_INJECTED_FAULT": "InjectedFault",
        "CONVENTIONDRIFT_FAULTY_COMPONENT": "FaultyComponent",
        "FAULTY_COMPONENT": "InjectedFault",
    }


def unescape_sarif_text(text: str) -> str:
    """Undo the standard SARIF message.text escapes for backslash and square brackets."""
    out: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text) and text[index + 1] in "\\[]":
            out.append(text[index + 1])
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def sarif_result_messages(sarif_bytes: bytes) -> list[str]:
    """Unescaped ``message.text`` values of all SARIF results in a ``results.sarif`` file."""
    try:
        payload = json.loads(sarif_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise DriverError(f"results.sarif is not valid UTF-8 JSON: {error}") from error
    if not isinstance(payload, Mapping):
        raise DriverError("results.sarif must hold a JSON object")
    runs = payload.get("runs")
    if not isinstance(runs, list):
        raise DriverError("results.sarif has no runs list")
    messages: list[str] = []
    for run_index, run_entry in enumerate(runs):
        if not isinstance(run_entry, Mapping):
            raise DriverError(f"results.sarif runs[{run_index}] must be an object")
        results = run_entry.get("results")
        if not isinstance(results, list):
            raise DriverError(f"results.sarif runs[{run_index}] has no results list")
        for result_index, result in enumerate(results):
            if not isinstance(result, Mapping):
                raise DriverError(
                    f"results.sarif runs[{run_index}].results[{result_index}] must be an object"
                )
            message = result.get("message")
            if isinstance(message, Mapping):
                text = message.get("text")
                if isinstance(text, str) and text:
                    messages.append(unescape_sarif_text(text))
    return messages


def summary_missing_strings(text: str, strings: Sequence[str]) -> list[str]:
    """Strings a summary or annotation should show literally (or escaped as ``%XX``)."""
    missing: list[str] = []
    for value in strings:
        if value not in text and value.replace("%", "%25") not in text:
            missing.append(value)
    return missing


def mapping_without_empty(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if value}
