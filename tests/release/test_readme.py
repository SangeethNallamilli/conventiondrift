"""README contract checks (CON-57 / T-057; AC-R.5, AC-F10.2 pre-check, AC-N3.4, AC-R.7).

These static checks guard the user-facing README: its quickstart must equal the rendered
SPEC Appendix A workflow, and its required sections must retain the limits and hardening
advice the release checklist relies on. The manual QA-only run and the final comparison
against the team's DECISIONS.md D-PM-02 remain release-time checks.
"""

from __future__ import annotations

import re
from pathlib import Path

import conventiondrift._vendor.yaml as vendored_yaml
from e2e.templates import render_appendix_a_workflow

REPO = Path(__file__).resolve().parents[2]
README = REPO / "README.md"
_YAML_BLOCK = re.compile(r"```ya?ml\n(.*?)```", re.S)


def _readme() -> str:
    return README.read_text(encoding="utf-8")


def _yaml_blocks() -> list[str]:
    return _YAML_BLOCK.findall(_readme())


def _section(heading: str) -> str:
    text = _readme()
    assert text.count(f"\n{heading}\n") == 1, f"README must contain one {heading!r} heading"
    start = text.index(heading) + len(heading)
    next_heading = re.search(r"^## ", text[start:], re.M)
    return text[start : start + next_heading.start()] if next_heading else text[start:]


def test_t057_readme_quickstart_matches_appendix_a() -> None:
    """AC-F10.2 / AC-N3.4: one YAML block, verbatim Appendix A with the real owner and tag."""
    blocks = _yaml_blocks()
    assert len(blocks) == 1, "the README must show exactly one documented workflow example"
    expected = render_appendix_a_workflow("SangeethNallamilli/conventiondrift", "v1")
    assert blocks[0].strip() == expected.strip()

    assert blocks[0].startswith("name: conventiondrift\non: pull_request\n")
    readme = _readme()
    assert "`v1` is the release tag for the Action." in readme
    assert "it is not published yet" in readme
    workflow = vendored_yaml.safe_load(blocks[0])
    assert isinstance(workflow, dict), workflow
    assert workflow["permissions"] == {
        "contents": "read",
        "pull-requests": "write",
        "security-events": "write",
    }


def test_t057_readme_known_limits_and_sections() -> None:
    """AC-R.5 / AC-R.7: required sections, user-facing limits, hardening and no-telemetry claim."""
    limits = _section("## What it does not do / known limits")
    for required in (
        "Package manager",
        "1 to 3 sites per repository",
        "Insufficient data",
        "almost never warn in v1",
        "no per-checker minimum",
        "`fetch-depth: 1` gives no pull request warnings",
        "Dependabot pull requests get no comment",
        "runner's preinstalled Python 3.11 or newer",
        "syntax is newer than that runner interpreter",
        "money checker is off by default",
        'labelled "experimental"',
        "Logging calls are matched by receiver name",
        "counts even when the logger comes from a third-party library such as `structlog`",
        "chained calls such as `structlog.get_logger().info()` are not counted",
        "only the `getLogger` factory name is recognized",
    ):
        assert required in limits, f"known limits no longer state: {required}"

    compare = _section("## How this compares")
    assert "DECISIONS.md" in compare and "D-PM-02" in compare
    assert (
        "we did not find a tool that measures, per written rule, how much of a Python "
        "codebase follows it and reports only what a pull request changed" in compare
    )

    security = _section("## Security")
    assert "[SECURITY.md](SECURITY.md)" in security
    assert "No telemetry." in security
    assert "no telemetry" in security
    assert "no other network calls" in security
    for required in (
        "required status check",
        "branch protection",
        "CODEOWNERS",
        "`fail-on: new-stale` or `fail-on: any-stale`",
    ):
        assert required in security, f"Security hardening no longer states: {required}"
