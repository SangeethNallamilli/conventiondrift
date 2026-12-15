"""T-030 slice 3: ``action.yml`` is the contract users write ``uses:`` against (T-05).

The metadata is an injection surface: expressions in a ``run:`` body are evaluated by the
runner, a ``uses:`` step fetches code, and any extra input becomes an attacker-controlled
value. ``_violations`` is the one checker; it runs against the shipped file and against
tampered copies of it, so a check that stopped working would fail here rather than pass
quietly.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import pytest

from conventiondrift.policy.yamlsafe import YamlRejected, load_yaml
from conventiondrift.sinks import OUTPUT_NAMES

REPO_ROOT = Path(__file__).resolve().parents[2]
ACTION = REPO_ROOT / "action.yml"

EXPECTED_INPUTS: dict[str, str] = {
    "fail-on": "",
    "comment": "true",
    "sarif": "true",
    "history-days": "",
    "paths": "",
    "exclude": "",
    "config": "",
}

EXPECTED_RUN_LINES = [
    "set -euo pipefail",
    'PY="$(bash "$GITHUB_ACTION_PATH/entry/pick-python.sh")"',
    '"$PY" -I "$GITHUB_ACTION_PATH/entry/cd_action.py"',
]

FORBIDDEN_IN_RUN = ("${{", ">", "eval", "curl", "wget")
# ``pip`` as a word: the launcher path ``pick-python.sh`` must not trip a substring check.
FORBIDDEN_PIP = re.compile(r"\bpip3?\b")


def _load(path: Path) -> dict[str, Any]:
    """The document, through the project's own safe loader (no PyYAML in CI)."""
    try:
        document = load_yaml(path.read_bytes())
    except YamlRejected as exc:  # pragma: no cover - action.yml is plain core-schema YAML
        raise AssertionError(f"action.yml was refused by load_yaml: {exc.note}") from exc
    assert isinstance(document, dict), document
    return document


def _strings(node: Any) -> list[str]:
    """Every string in the document, keys included."""
    found: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            found.append(str(key))
            found.extend(_strings(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_strings(item))
    elif isinstance(node, str):
        found.append(node)
    return found


def _has_uses(node: Any) -> bool:
    if isinstance(node, dict):
        return "uses" in node or any(_has_uses(value) for value in node.values())
    if isinstance(node, list):
        return any(_has_uses(item) for item in node)
    return False


def _violations(doc: Any) -> list[str]:
    """Every way *doc* breaks the Action contract; empty means it satisfies it."""
    problems: list[str] = []
    if not isinstance(doc, dict):
        return ["the document is not a mapping"]
    if not str(doc.get("name") or "").strip():
        problems.append("name is missing")
    if not str(doc.get("description") or "").strip():
        problems.append("description is missing")

    inputs = doc.get("inputs")
    if not isinstance(inputs, dict):
        problems.append("inputs is not a mapping")
        inputs = {}
    if set(inputs) != set(EXPECTED_INPUTS):
        problems.append(f"input names are {sorted(inputs)}")
    for name, default in EXPECTED_INPUTS.items():
        entry = inputs.get(name)
        if not isinstance(entry, dict):
            problems.append(f"input {name} is not a mapping")
            continue
        if entry.get("default") != default:
            problems.append(f"input {name} default is {entry.get('default')!r}")
        if not str(entry.get("description") or "").strip():
            problems.append(f"input {name} has no description")

    outputs = doc.get("outputs")
    if not isinstance(outputs, dict):
        problems.append("outputs is not a mapping")
        outputs = {}
    if set(outputs) != set(OUTPUT_NAMES):
        problems.append(f"output names are {sorted(outputs)}")
    for name in OUTPUT_NAMES:
        entry = outputs.get(name)
        expected = "${{ steps.cd.outputs." + name + " }}"
        if not isinstance(entry, dict) or entry.get("value") != expected:
            problems.append(f"output {name} is not {expected!r}")

    runs = doc.get("runs")
    if not isinstance(runs, dict):
        problems.append("runs is not a mapping")
        runs = {}
    if runs.get("using") != "composite":
        problems.append(f"runs.using is {runs.get('using')!r}")
    steps = runs.get("steps")
    if not isinstance(steps, list) or len(steps) != 1:
        problems.append("runs.steps must hold exactly one step")
        steps = steps if isinstance(steps, list) else []
    step: dict[str, Any] = steps[0] if steps and isinstance(steps[0], dict) else {}
    if step.get("id") != "cd":
        problems.append(f"step id is {step.get('id')!r}")
    if step.get("shell") != "bash":
        problems.append(f"step shell is {step.get('shell')!r}")
    if "working-directory" in step:
        problems.append("the step sets working-directory")

    expected_env = {
        f"INPUT_{name.upper().replace('-', '_')}": "${{ inputs." + name + " }}"
        for name in EXPECTED_INPUTS
    }
    if step.get("env") != expected_env:
        problems.append(f"step env is {step.get('env')!r}")

    body = step.get("run")
    if not isinstance(body, str):
        problems.append("the step has no run body")
        body = ""
    for token in FORBIDDEN_IN_RUN:
        if token in body:
            problems.append(f"the run body contains {token!r}")
    if FORBIDDEN_PIP.search(body):
        problems.append("the run body installs with pip")
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    if lines != EXPECTED_RUN_LINES:
        problems.append(f"the run body is {lines!r}")

    if _has_uses(doc):
        problems.append("the document uses a 'uses' key")
    for text in _strings(doc):
        if "secrets." in text:
            problems.append(f"a string mentions secrets: {text!r}")
    allowed_expressions = {"${{ steps.cd.outputs." + name + " }}" for name in OUTPUT_NAMES} | set(
        expected_env.values()
    )
    for text in _strings(doc):
        if "${{" in text and text not in allowed_expressions:
            problems.append(f"unexpected expression: {text!r}")
    return problems


def _tampered(mutate) -> Any:
    doc = _load(ACTION)
    changed = copy.deepcopy(doc)
    mutate(changed)
    return changed


# --- the shipped file -----------------------------------------------------------------------


def test_action_metadata_satisfies_the_contract() -> None:
    doc = _load(ACTION)
    assert _violations(doc) == []


def test_the_run_body_is_the_three_launch_lines() -> None:
    doc = _load(ACTION)
    body = doc["runs"]["steps"][0]["run"]
    assert [line.strip() for line in body.splitlines() if line.strip()] == EXPECTED_RUN_LINES


def test_input_names_and_defaults_are_exact() -> None:
    doc = _load(ACTION)
    assert set(doc["inputs"]) == set(EXPECTED_INPUTS)
    assert {name: entry["default"] for name, entry in doc["inputs"].items()} == EXPECTED_INPUTS


def test_outputs_are_the_pipeline_outputs() -> None:
    doc = _load(ACTION)
    assert tuple(doc["outputs"]) == OUTPUT_NAMES
    for name in OUTPUT_NAMES:
        assert doc["outputs"][name]["value"] == "${{ steps.cd.outputs." + name + " }}"


def test_the_step_maps_every_input_to_its_input_env() -> None:
    doc = _load(ACTION)
    env = doc["runs"]["steps"][0]["env"]
    assert env == {
        f"INPUT_{name.upper().replace('-', '_')}": "${{ inputs." + name + " }}"
        for name in EXPECTED_INPUTS
    }


# --- tampering must be caught ---------------------------------------------------------------


def _inject_expression(doc: dict[str, Any]) -> None:
    doc["runs"]["steps"][0]["run"] += "\n        echo ${{ github.event.pull_request.title }}\n"


def _add_secret_input(doc: dict[str, Any]) -> None:
    doc["inputs"]["token"] = {"description": "a token", "default": ""}


def _add_uses_step(doc: dict[str, Any]) -> None:
    doc["runs"]["steps"][0]["uses"] = "actions/setup-python@v5"


def _edit_in_place(doc: dict[str, Any]) -> None:
    doc["runs"]["steps"][0]["run"] += "\n        sed -i s/a/b/ file\n"


def _rename_output(doc: dict[str, Any]) -> None:
    doc["outputs"]["stale_count"] = doc["outputs"].pop("stale-count")


def _mention_secrets(doc: dict[str, Any]) -> None:
    doc["runs"]["steps"][0]["env"]["INPUT_TOKEN"] = "${{ secrets.GITHUB_TOKEN }}"  # noqa: S105


@pytest.mark.parametrize(
    "mutate",
    [
        _inject_expression,
        _add_secret_input,
        _add_uses_step,
        _edit_in_place,
        _rename_output,
        _mention_secrets,
    ],
    ids=[
        "expression-in-run",
        "extra-input",
        "uses-step",
        "in-place-edit",
        "renamed-output",
        "secrets-reference",
    ],
)
def test_a_tampered_metadata_file_is_rejected(mutate) -> None:
    assert _violations(_tampered(mutate)), "the checker missed a violation it must catch"


def test_the_checker_is_not_vacuous() -> None:
    """The same function on the real file and on a tampered copy must disagree."""
    real = _load(ACTION)
    tampered = _tampered(_add_uses_step)
    assert _violations(real) == []
    assert _violations(tampered) != []


def test_the_launch_lines_have_no_shell_metacharacters_beyond_the_two_variables() -> None:
    """The body is a fixed launcher: no redirection, no substitution besides the two vars."""
    doc = _load(ACTION)
    body = doc["runs"]["steps"][0]["run"]
    assert not re.search(r"(?<!\$)\$\(", body.replace('$(bash "$GITHUB_ACTION_PATH', "")), body
