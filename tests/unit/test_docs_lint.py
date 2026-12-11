"""Docs lint for the Action's permissions (CON-34 S3 docs part; AC-N3.4).

AC-N3.4 is two claims in one sentence: the Action runs with exactly ``contents: read``,
``pull-requests: write`` and ``security-events: write``, and the docs ask for nothing broader.
The oracle for "exactly" is the AC itself; what the repository actually grants is read from the
files (the docs' Appendix A example, THREAT-MODEL.md's token row, and every workflow job that
runs the composite through ``uses: ./``), never copied into a second constant.

A job that runs the Action but is granted less than the docs promise fails here: that is what
"the docs and the workflows disagree" means for a user who follows the documented setup. Extra
scopes granted to this repository's own test jobs are allowed, because they are test mechanics,
not something the docs ask a user to grant.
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


def _documented_example_permissions() -> dict[str, str]:
    """The permissions mapping from the docs' target-workflow example."""
    blocks = []
    for block in YAML_BLOCK.findall(SPEC.read_text(encoding="utf-8")):
        document = vendored_yaml.safe_load(block)
        if isinstance(document, dict) and isinstance(document.get("permissions"), dict):
            blocks.append(document["permissions"])
    assert len(blocks) == 1, f"expected one documented workflow example, found {len(blocks)}"
    return dict(blocks[0])


def _threat_model_permissions() -> dict[str, str]:
    """The permission pairs in THREAT-MODEL.md's A2 (token) row."""
    for line in THREAT_MODEL.read_text(encoding="utf-8").splitlines():
        if line.startswith("| A2 |"):
            pairs = dict(PERMISSION_PAIR.findall(line))
            assert pairs, "the A2 token row lists no permissions"
            return pairs
    raise AssertionError("THREAT-MODEL.md has no A2 token row")


def _action_jobs() -> list[tuple[str, dict[str, Any], dict[str, str]]]:
    """(workflow file, job name, effective permissions) for every job running ``uses: ./``."""
    found: list[tuple[str, dict[str, Any], dict[str, str]]] = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        document = vendored_yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(document, dict), f"{path.name} is not a workflow mapping"
        workflow_permissions = document.get("permissions") or {}
        for job_name, job in (document.get("jobs") or {}).items():
            runs_action = any(
                str(step.get("uses", "")).startswith("./") for step in job.get("steps", [])
            )
            if not runs_action:
                continue
            # Job-level permissions replace the workflow-level block entirely when present.
            effective = job.get("permissions") or workflow_permissions
            found.append((path.name, job_name, dict(effective)))
    return found


def test_ac_n3_4_docs_permissions() -> None:
    """The documented minimum is exactly AC-N3.4, nothing broader, and the repo grants it."""
    documented = _documented_example_permissions()
    assert documented == AC_N3_4, (
        "the documented workflow example has changed; AC-N3.4 asks for exactly "
        f"{AC_N3_4}, docs say {documented}"
    )

    threat_model = _threat_model_permissions()
    assert threat_model == AC_N3_4, f"THREAT-MODEL.md A2 disagrees with AC-N3.4: {threat_model}"

    # No documented instruction anywhere asks for a scope or a level outside the minimum. Every
    # `scope: level` pair in prose and every permissions block in a docs YAML example must fit.
    for name, text in _markdown_documents().items():
        for scope, level in PERMISSION_PAIR.findall(text):
            assert (scope, level) in AC_N3_4.items(), (
                f"{name} documents a permission AC-N3.4 does not ask for: {scope}: {level}"
            )
        for block in YAML_BLOCK.findall(text):
            parsed = vendored_yaml.safe_load(block)
            if isinstance(parsed, dict) and isinstance(parsed.get("permissions"), dict):
                assert dict(parsed["permissions"]) == AC_N3_4, (
                    f"{name} has a documented workflow with broader permissions: "
                    f"{parsed['permissions']}"
                )

    # The composite action itself cannot declare permissions (composite actions have no such
    # key); the caller's workflow does. Assert that instead of pretending action.yml has them.
    action = vendored_yaml.safe_load((REPO / "action.yml").read_text(encoding="utf-8"))
    assert isinstance(action, dict)
    assert "permissions" not in action, "a composite action cannot declare permissions"

    jobs = _action_jobs()
    assert jobs, "no workflow job runs the Action (uses: ./), so the grant check is vacuous"
    for workflow, job_name, granted in jobs:
        for scope, level in AC_N3_4.items():
            assert granted.get(scope) == level, (
                f"{workflow}:{job_name} runs the Action but grants {scope}: "
                f"{granted.get(scope)!r}; the docs promise {level!r}"
            )
