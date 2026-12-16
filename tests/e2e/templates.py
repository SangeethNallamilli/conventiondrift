"""Render the workflow templates used by the sandbox drivers (CON-56 slices 1-3)."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Final

from e2e.security import N3_1_PORT

TEMPLATES_DIR: Final = Path(__file__).resolve().parent / "templates"
_PLACEHOLDER: Final = re.compile(r"\{\{([A-Z][A-Z0-9_]*)\}\}")
_ARTIFACT_NAME: Final = re.compile(r"[A-Za-z0-9_.-]{1,80}")
_VARIABLE_NAME: Final = re.compile(r"[A-Z_][A-Z0-9_]*")
_VARS_REFERENCE: Final = re.compile(r"\$\{\{\s*vars\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
MATRIX_RUNNER_VARIABLE: Final = "CD_E2E_RUNNER"
_PREFERRED_ARTIFACT_NAME: Final = "conventiondrift-artifacts"
MIN_PERMISSIONS: Final[Mapping[str, str]] = {
    "contents": "read",
    "pull-requests": "write",
    "security-events": "write",
}


class TemplateError(ValueError):
    """A template or its rendering is not usable."""


def template_text(name: str) -> str:
    path = TEMPLATES_DIR / name
    if not path.is_file():
        raise TemplateError(f"template not found: {name}")
    return path.read_text(encoding="utf-8")


def render_template(name: str, values: Mapping[str, str]) -> str:
    text = _PLACEHOLDER.sub(
        lambda match: values.get(match.group(1), match.group(0)), template_text(name)
    )
    leftover = _PLACEHOLDER.search(text)
    if leftover is not None:
        raise TemplateError(f"unfilled placeholder in {name}: {leftover.group(0)!r}")
    return text if text.endswith("\n") else text + "\n"


def render_appendix_a_workflow(action_repo: str, action_ref: str) -> str:
    """The SPEC Appendix A workflow with ``OWNER`` replaced by the configured Action repo."""
    return render_template("appendix_a.yml", {"ACTION_REPO": action_repo, "ACTION_REF": action_ref})


def _permissions_lines(permissions: Mapping[str, str]) -> str:
    if not permissions:
        return "  {}"
    return "\n".join(f"  {scope}: {level}" for scope, level in permissions.items())


def _inputs_block(inputs: Mapping[str, object] | None) -> str:
    if not inputs:
        return ""
    lines = ["        with:"]
    for key, value in inputs.items():
        lines.append(f"          {key}: {json.dumps(str(value))}")
    return "\n".join(lines)


def _validated_artifact_name(artifact_name: str) -> str:
    if not _ARTIFACT_NAME.fullmatch(artifact_name):
        raise TemplateError(f"invalid artifact name: {artifact_name!r}")
    return artifact_name


def _validated_variable_name(variable: str) -> str:
    if not _VARIABLE_NAME.fullmatch(variable) or variable.startswith("GITHUB_"):
        raise TemplateError(f"invalid Actions variable name: {variable!r}")
    return variable


def render_action_workflow(
    *,
    action_repo: str,
    action_ref: str,
    fetch_depth: int = 0,
    runner: str = "ubuntu-latest",
    permissions: Mapping[str, str] | None = None,
    inputs: Mapping[str, object] | None = None,
    artifact_name: str = _PREFERRED_ARTIFACT_NAME,
) -> str:
    _validated_artifact_name(artifact_name)
    return render_template(
        "action_workflow.yml",
        {
            "ACTION_REPO": action_repo,
            "ACTION_REF": action_ref,
            "FETCH_DEPTH": str(fetch_depth),
            "RUNNER": runner,
            "PERMISSIONS_LINES": _permissions_lines(
                MIN_PERMISSIONS if permissions is None else permissions
            ),
            "INPUTS_BLOCK": _inputs_block(inputs),
            "ARTIFACT_NAME": artifact_name,
        },
    )


def render_shallow_workflow(*, action_repo: str, action_ref: str) -> str:
    return render_template(
        "shallow_workflow.yml", {"ACTION_REPO": action_repo, "ACTION_REF": action_ref}
    )


def render_egress_workflow(*, action_repo: str, action_ref: str) -> str:
    return render_template(
        "egress_audit.yml", {"ACTION_REPO": action_repo, "ACTION_REF": action_ref}
    )


def _action_values(action_repo: str, action_ref: str, **extra: str) -> dict[str, str]:
    return {"ACTION_REPO": action_repo, "ACTION_REF": action_ref, **extra}


def render_prt_workflow(*, action_repo: str, action_ref: str) -> str:
    return render_template("prt_workflow.yml", _action_values(action_repo, action_ref))


def render_no_execution_workflow(
    *, action_repo: str, action_ref: str, port: int = N3_1_PORT
) -> str:
    return render_template(
        "no_execution_workflow.yml", _action_values(action_repo, action_ref, PORT=str(port))
    )


def required_workflow_variables(workflow_text: str) -> tuple[str, ...]:
    """Repository ``vars.<NAME>`` names referenced by a rendered workflow."""
    return tuple(sorted(set(_VARS_REFERENCE.findall(workflow_text))))


def missing_workflow_variables(
    workflow_text: str, variables: Mapping[str, str] | None
) -> tuple[str, ...]:
    """Referenced ``vars.<NAME>`` names not supplied with a non-empty fixture value."""
    supplied = {name for name, value in (variables or {}).items() if value.strip()}
    return tuple(
        name for name in required_workflow_variables(workflow_text) if name not in supplied
    )


def render_artifact_action_workflow(
    *,
    action_repo: str,
    action_ref: str,
    runner: str = "ubuntu-latest",
    runner_variable: str | None = None,
    permissions: Mapping[str, str] | None = None,
    inputs: Mapping[str, object] | None = None,
    artifact_name: str = "cd-e2e-artifacts",
) -> str:
    """Render the artifact workflow.

    By default ``runs-on`` is a literal runner, so the workflow works on a fresh repository
    with no Actions variables. Pass ``runner_variable=MATRIX_RUNNER_VARIABLE`` (or another
    valid repo variable name) only when the caller creates that variable in the fixture
    repository before the PR opens; the rendered ``runs-on`` then reads
    ``${{ vars.<NAME> }}`` and stays byte-identical across runner repositories.
    """
    _validated_artifact_name(artifact_name)
    if runner_variable is not None:
        _validated_variable_name(runner_variable)
        runs_on = "${{ vars." + runner_variable + " }}"
    else:
        if not runner.strip() or any(char.isspace() for char in runner):
            raise TemplateError(f"invalid runner label: {runner!r}")
        runs_on = runner
    return render_template(
        "artifact_action_workflow.yml",
        _action_values(
            action_repo,
            action_ref,
            RUNNER=runs_on,
            PERMISSIONS_LINES=_permissions_lines(
                MIN_PERMISSIONS if permissions is None else permissions
            ),
            INPUTS_BLOCK=_inputs_block(inputs),
            ARTIFACT_NAME=artifact_name,
        ),
    )


def render_injection_command_workflow(*, action_repo: str, action_ref: str) -> str:
    return render_template(
        "injection_command_workflow.yml", _action_values(action_repo, action_ref)
    )


def render_injection_n314_workflow(*, action_repo: str, action_ref: str) -> str:
    return render_template("injection_n314_workflow.yml", _action_values(action_repo, action_ref))


def render_shadow_package_workflow(*, action_repo: str, action_ref: str) -> str:
    return render_template("shadow_package_workflow.yml", _action_values(action_repo, action_ref))


def render_labeled_action_workflow(
    *,
    action_repo: str,
    action_ref: str,
    permissions: Mapping[str, str] | None = None,
    inputs: Mapping[str, object] | None = None,
) -> str:
    return render_template(
        "labeled_action_workflow.yml",
        _action_values(
            action_repo,
            action_ref,
            PERMISSIONS_LINES=_permissions_lines(
                MIN_PERMISSIONS if permissions is None else permissions
            ),
            INPUTS_BLOCK=_inputs_block(inputs),
        ),
    )


def render_trigger_matrix_workflow(*, action_repo: str, action_ref: str) -> str:
    return render_template("trigger_matrix_workflow.yml", _action_values(action_repo, action_ref))


def egress_audit_script() -> str:
    """The audit wrapper shipped as a .py.txt template so it is never analyzed as repo code."""
    return template_text("egress_audit.py.txt")


def egress_fixture_files(*, action_repo: str, action_ref: str) -> dict[str, bytes]:
    """Files installed in an egress fixture repository (workflow plus non-.py wrapper)."""
    workflow = render_egress_workflow(action_repo=action_repo, action_ref=action_ref)
    return {
        ".github/workflows/egress-audit.yml": workflow.encode("utf-8"),
        "tools/egress_audit.py.txt": egress_audit_script().encode("utf-8"),
    }


def parse_workflow_permissions(text: str) -> dict[str, str] | None:
    """Read a simple ``permissions:`` mapping from rendered test workflow text."""
    lines = text.splitlines()
    try:
        start = lines.index("permissions:")
    except ValueError:
        return None
    result: dict[str, str] = {}
    for line in lines[start + 1 :]:
        if line and not line.startswith("  "):
            break
        stripped = line.strip()
        if not stripped:
            continue
        if ":" not in stripped:
            return None
        key, value = stripped.split(":", 1)
        result[key.strip()] = value.strip()
    return result
