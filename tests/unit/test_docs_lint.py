"""Docs lint for the Action's permissions (CON-34 S3 docs part; AC-N3.4).

AC-N3.4 is two claims in one sentence: the Action runs with exactly ``contents: read``,
``pull-requests: write`` and ``security-events: write``, and the docs ask for nothing broader.
The oracle for "exactly" is the AC itself; what the repository actually grants is read from the
files (the docs' workflow examples, THREAT-MODEL.md's token row, and every workflow job that
runs the composite through ``uses: ./``), never copied into a second constant.

Both mismatch directions fail: a documented example that asks for more than the AC (a
``write-all`` shorthand, an extra scope, a second workflow snippet) and a job that runs the
Action but grants less than the docs promise (including an explicit ``permissions: {}``, which
must not inherit the workflow block). Extra scopes on this repository's own test job are
allowed, but pinned exactly: ``ALLOWED_EXTRA_SCOPES`` below.

A GitHub job-level ``permissions:`` key replaces the workflow-level block entirely. That is why
the effective permissions below branch on key presence, not on truthiness: ``permissions: {}``
is a deliberate "grant nothing", not a missing value.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import conventiondrift._vendor.yaml as vendored_yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
SPEC = REPO / "docs" / "SPEC.md"
THREAT_MODEL = REPO / "THREAT-MODEL.md"

# AC-N3.4's own words; the only place this triple is written twice is here and in the AC.
AC_N3_4 = {"contents": "read", "pull-requests": "write", "security-events": "write"}

# The one scope this repository's own end-to-end job needs on top of the documented minimum:
# updating the sticky PR comment is PATCH /issues/comments/{id}, which needs `issues: write`
# (measured in ci.yml's comment, run 47940452525 and #134's final head). It is test mechanics,
# never something the docs ask a user to grant.
ALLOWED_EXTRA_SCOPES = {"issues": "write"}

PERMISSION_SCOPES = (
    "actions",
    "attestations",
    "checks",
    "contents",
    "deployments",
    "discussions",
    "id-token",
    "issues",
    "models",
    "packages",
    "pages",
    "pull-requests",
    "repository-projects",
    "security-events",
    "statuses",
)
PERMISSION_PAIR = re.compile(r"`(" + "|".join(PERMISSION_SCOPES) + r"): (read|write|none)`")
# The shorthands apply to every scope at once, and prose may name them without backticks.
SHORTHAND = re.compile(r"permissions:\s*(write-all|read-all)\b")
YAML_BLOCK = re.compile(r"```ya?ml\n(.*?)```", re.S)


def _markdown_documents() -> dict[str, str]:
    """Every prose document a user or contributor reads, not the bookkeeping tables."""
    documents = {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(REPO.glob("*.md"))
        if path.name not in {"TRACEABILITY.md"}
    }
    documents.update(
        {
            f"docs/{path.name}": path.read_text(encoding="utf-8")
            for path in sorted((REPO / "docs").glob("*.md"))
        }
    )
    return documents


def _documented_blocks(text: str) -> list[object]:
    """The raw ``permissions`` value of every documented workflow example in ``text``."""
    values: list[object] = []
    for block in YAML_BLOCK.findall(text):
        document = vendored_yaml.safe_load(block)
        if isinstance(document, dict) and "permissions" in document:
            values.append(document["permissions"])
    return values


def _permission_value_problems(label: str, permissions: object) -> list[str]:
    """Judge one permissions value, whether a mapping or a GitHub shorthand string."""
    if isinstance(permissions, str):
        if permissions == "write-all":
            return [
                f"{label}: permissions: write-all grants write on every scope, "
                f"broader than AC-N3.4 {AC_N3_4}"
            ]
        if permissions == "read-all":
            return [
                f"{label}: permissions: read-all grants read everywhere, less than the "
                f"documented pull-requests/security-events write in AC-N3.4"
            ]
        return [f"{label}: permissions: {permissions!r} is not a recognised permission value"]
    if not isinstance(permissions, dict):
        return [f"{label}: permissions must be a mapping or a GitHub shorthand string"]
    if not permissions:
        return [f"{label}: permissions: {{}} grants nothing; the docs promise AC-N3.4"]
    if dict(permissions) != AC_N3_4:
        return [f"{label}: documented permissions {permissions} differ from AC-N3.4 {AC_N3_4}"]
    return []


def _documentation_problems(name: str, text: str) -> list[str]:
    """Every place a document asks for a permission AC-N3.4 does not allow."""
    problems: list[str] = []
    for scope, level in PERMISSION_PAIR.findall(text):
        if (scope, level) not in AC_N3_4.items():
            problems.append(
                f"{name} documents a permission AC-N3.4 does not ask for: {scope}: {level}"
            )
    for match in SHORTHAND.finditer(text):
        problems.append(
            f"{name} names the {match.group(1)!r} shorthand, which grants every scope at once"
        )
    for permissions in _documented_blocks(text):
        problems.extend(_permission_value_problems(f"{name} example", permissions))
    return problems


def _effective_job_permissions(job: dict[str, Any], workflow_permissions: object) -> object:
    """A job's permissions, honouring an explicit ``permissions: {}`` over the workflow block."""
    if "permissions" in job:
        return job["permissions"]
    return workflow_permissions


def _granted_problems(workflow: str, job_name: str, granted: object) -> list[str]:
    """Problems with what one Action-running job is actually granted."""
    label = f"{workflow}:{job_name}"
    if isinstance(granted, str):
        return _permission_value_problems(label, granted)
    if not isinstance(granted, dict) or not granted:
        return [f"{label} runs the Action but grants nothing; the docs promise AC-N3.4"]
    expected = {**AC_N3_4, **ALLOWED_EXTRA_SCOPES}
    if dict(granted) != expected:
        return [f"{label} grants {granted}; expected exactly {expected}"]
    return []


def _threat_model_permissions() -> dict[str, str]:
    """The permission pairs in THREAT-MODEL.md's A2 (token) row."""
    for line in THREAT_MODEL.read_text(encoding="utf-8").splitlines():
        if line.startswith("| A2 |"):
            pairs = dict(PERMISSION_PAIR.findall(line))
            assert pairs, "the A2 token row lists no permissions"
            return pairs
    raise AssertionError("THREAT-MODEL.md has no A2 token row")


def _action_jobs() -> list[tuple[str, str, object]]:
    """(workflow file, job name, effective permissions) for every job running ``uses: ./``."""
    found: list[tuple[str, str, object]] = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        document = vendored_yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(document, dict), f"{path.name} is not a workflow mapping"
        workflow_permissions = document.get("permissions")
        for job_name, job in (document.get("jobs") or {}).items():
            runs_action = any(
                str(step.get("uses", "")).startswith("./") for step in job.get("steps", [])
            )
            if runs_action:
                effective = _effective_job_permissions(job, workflow_permissions)
                found.append((path.name, job_name, effective))
    return found


def test_ac_n3_4_docs_permissions() -> None:
    """The documented minimum is exactly AC-N3.4, nothing broader, and the repo grants it."""
    problems = _documentation_problems("docs/SPEC.md", SPEC.read_text(encoding="utf-8"))
    assert problems == [], "the documented workflow examples disagree with AC-N3.4:\n" + "\n".join(
        problems
    )

    # The example's mapping is the one the docs actually show; assert it is the AC triple too,
    # so "no problem" above means the documented example is present and exact, not absent.
    example_values = _documented_blocks(SPEC.read_text(encoding="utf-8"))
    assert AC_N3_4 in example_values, "the docs' target-workflow example no longer lists AC-N3.4"

    threat_model = _threat_model_permissions()
    assert threat_model == AC_N3_4, f"THREAT-MODEL.md A2 disagrees with AC-N3.4: {threat_model}"

    # No documented instruction anywhere asks for a scope or a level outside the minimum.
    for name, text in _markdown_documents().items():
        problems = _documentation_problems(name, text)
        assert problems == [], "\n".join(problems)

    # The composite action itself cannot declare permissions (composite actions have no such
    # key); the caller's workflow does. Assert that instead of pretending action.yml has them.
    action = vendored_yaml.safe_load((REPO / "action.yml").read_text(encoding="utf-8"))
    assert isinstance(action, dict)
    assert "permissions" not in action, "a composite action cannot declare permissions"

    jobs = _action_jobs()
    assert jobs, "no workflow job runs the Action (uses: ./), so the grant check is vacuous"
    for workflow, job_name, granted in jobs:
        problems = _granted_problems(workflow, job_name, granted)
        assert problems == [], "\n".join(problems)


def test_ac_n3_4_rejects_write_all_example() -> None:
    """Regression: a documented example using ``permissions: write-all`` is a mismatch.

    The reviewer's case: appending a second workflow example with ``permissions: write-all``
    to docs/SPEC.md must fail, whether it sits in a fenced YAML block or in prose.
    """
    spec = SPEC.read_text(encoding="utf-8")
    appended_block = spec + "\n```yaml\npermissions: write-all\n```\n"
    block_problems = _documentation_problems("docs/SPEC.md", appended_block)
    assert any("write-all" in problem for problem in block_problems), block_problems

    appended_prose = spec + "\nGrant the job `permissions: write-all` and it will work.\n"
    prose_problems = _documentation_problems("docs/SPEC.md", appended_prose)
    assert any("write-all" in problem for problem in prose_problems), prose_problems

    # And the shorthand must not be smuggled past as read-all either: it grants read
    # everywhere, which is less than the documented pull-requests and security-events write.
    read_all = _documentation_problems(
        "docs/SPEC.md", spec + "\n```yaml\npermissions: read-all\n```\n"
    )
    assert any("read-all" in problem for problem in read_all), read_all


def test_ac_n3_4_empty_job_permissions_do_not_inherit() -> None:
    """Regression: an explicit ``permissions: {}`` on the job must not fall back to the workflow.

    GitHub replaces the workflow-level block with the job-level one when the key is present, so
    a job that declares ``permissions: {}`` is granted nothing even though the workflow grants
    AC-N3.4. Truthiness-based inheritance would wrongly pass it.
    """
    job = {"permissions": {}, "steps": [{"uses": "./"}]}
    granted = _effective_job_permissions(job, AC_N3_4)
    assert granted == {}
    problems = _granted_problems("ci.yml", "action-e2e", granted)
    assert any("grants nothing" in problem for problem in problems), problems

    # The normal case still passes: no job key inherits the workflow block, and the documented
    # minimum plus the pinned extra scope is accepted.
    inherit = {"steps": [{"uses": "./"}]}
    assert _effective_job_permissions(inherit, AC_N3_4) == AC_N3_4
    assert _granted_problems("ci.yml", "action-e2e", {**AC_N3_4, **ALLOWED_EXTRA_SCOPES}) == []
