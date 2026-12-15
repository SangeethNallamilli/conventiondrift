"""SEC-T13: the Actions token never reaches an output surface or a child argv (CON-42 C).

One full Action run with an obviously fake ``GITHUB_TOKEN`` canary, over the fixture whose
findings make every sink write something: a stale rule means a comment, a summary, an
annotation, a report and a SARIF document. The canary is planted in the environment only,
where the product legitimately reads it, and the run must then keep it out of everything it
writes. ``tests/unit/test_github.py::test_token_only_in_authorization_header`` proves the
API side; this file proves the runner side plus the child-process argv.

Each test asserts the run really produced the surface it inspects, so a run that posted
nothing would fail instead of passing vacuously.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from security import security_support as sec

CANARY = "ghp_canaryFAKE0000000000000000000000000000"
"""A token-shaped value: usable by the client, recognisable in a diff, never a real secret."""

_AUTHORIZATION = "Authorization"


def _surfaces(capture: sec.RunCapture) -> dict[str, str]:
    return capture.surfaces()


def test_sec_t13_canary_absent_everywhere(tmp_path: Path) -> None:
    """SEC-T13: no output surface carries the token, in raw, URL-encoded or base64 form."""
    capture = sec.run_f5_1(tmp_path, token=CANARY)

    assert capture.code == 0, capture.stderr
    # Non-vacuity: the token was the live credential, and every surface is populated.
    assert capture.fake.requests, "the run made no API request"
    assert any(
        request.headers.get(_AUTHORIZATION) == f"Bearer {CANARY}"
        for request in capture.fake.requests
    ), "the canary never reached the Authorization header, so the run did not use it"
    assert "conventiondrift" in capture.comment, capture.comment
    assert capture.summary.strip(), "no job summary was written"
    assert capture.annotations.strip(), "no workflow command (annotation) was written"
    assert capture.outputs, "no step output was written"
    assert capture.artifacts.get("report.json"), "no report.json artifact"
    assert capture.sarif.strip(), "no SARIF document"

    # A real token is [A-Za-z0-9_], so its URL-encoded form is itself; the encoded leg
    # below therefore searches a value with reserved characters, not the same bytes twice.
    for surface, text in _surfaces(capture).items():
        for encoding, needle in sec.needles(CANARY):
            assert needle not in text, f"the token appears in the {surface} as {encoding}: {needle}"


def test_sec_t13_token_not_in_argv(tmp_path: Path, monkeypatch: Any) -> None:
    """SEC-T13: no child process, git included, receives the token on its command line.

    The environment is where the token belongs, and a child inherits it there; argv is the
    surface that leaks it into the runner log, so every ``Popen`` in the run is recorded.
    """
    recorded: list[tuple[str, ...]] = []
    real_popen = subprocess.Popen

    def recording_popen(args: Any, *rest: Any, **kwargs: Any) -> Any:
        if isinstance(args, (str, bytes)):
            recorded.append((str(args),))
        else:
            recorded.append(tuple(str(part) for part in args))
        return real_popen(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", recording_popen)

    capture = sec.run_f5_1(tmp_path, token=CANARY)

    assert capture.code == 0, capture.stderr
    assert capture.env["GITHUB_TOKEN"] == CANARY, "the canary was not the run's token"
    # Non-vacuity: the run really launched children, and at least one was git.
    assert recorded, "the run launched no child process"
    assert any(Path(argv[0]).name in {"git", "git.exe"} for argv in recorded), (
        f"no git child was recorded: {recorded[:3]}"
    )

    for encoding, needle in sec.needles(CANARY):
        leaked = [
            (Path(argv[0]).name, part) for argv in recorded for part in argv if needle in part
        ]
        assert leaked == [], f"the token appears in argv as {encoding}: {leaked[:3]}"
