"""CON-69 / AC-F6.10: both SARIF output paths validate against the official 2.1.0 schema.

The schema is the test-only fixture at ``tests/schema/sarif-2.1.0.json``, pinned by upstream
commit and SHA-256. The suite's autouse egress guard fails any network attempt; the schema's
``$ref`` values are all local, and ``jsonschema`` reads only the fixture from disk.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from conventiondrift import action
from conventiondrift.cli import main as cli_main
from fixtures import builders as fx
from spec import output_support as out
from unit import action_support

_SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schema" / "sarif-2.1.0.json"


def _official_schema() -> dict[str, Any]:
    schema: dict[str, Any] = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    return schema


def _assert_one_finding_at_agents_line_9(document: Any) -> None:
    assert document["version"] == "2.1.0"
    runs = document["runs"]
    assert len(runs) == 1
    results = runs[0]["results"]
    assert len(results) == 1
    location = results[0]["locations"][0]["physicalLocation"]
    assert location["artifactLocation"]["uri"] == "AGENTS.md"
    assert location["region"]["startLine"] == 9


def test_ac_f6_10_cli_format_sarif_output_validates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``--format sarif`` stdout is a complete SARIF 2.1.0 log under the official schema."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    assert fixture.pr is not None

    code = cli_main(
        [
            "check",
            "--repo",
            str(fixture.repo.path),
            "--base",
            fixture.pr.base_tip,
            "--head",
            fixture.pr.head,
            "--format",
            "sarif",
        ]
    )

    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""
    document = json.loads(captured.out)
    jsonschema.validate(document, _official_schema())
    _assert_one_finding_at_agents_line_9(document)


def test_ac_f6_10_sarif_true_file_validates(tmp_path: Path) -> None:
    """``sarif: true`` writes a schema-valid file at ``sarif-path`` and uploads the same bytes."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    assert fixture.pr is not None
    fake = out.fake_for(fixture)
    fake.expect_write("POST", "/code-scanning/sarifs")
    stdout = io.BytesIO()
    env = action_support.runner_env(
        tmp_path / "run",
        fixture.repo.path,
        inputs={"comment": "false", "sarif": "true"},
        payload=fixture.pr.event_payload(repo_full_name="octo/demo"),
    )

    code = action.main(env=env, components=fake.components(env=env, stdout=stdout))

    assert code == 0, action_support.summary(env)
    outputs = action_support.outputs(env)
    sarif_path = Path(outputs["sarif-path"])
    assert sarif_path.is_file()
    file_bytes = sarif_path.read_bytes()
    assert file_bytes == action_support.artifacts(env)["results.sarif"]
    assert file_bytes.decode("utf-8") == fake.sarif_texts()[0]
    document = json.loads(file_bytes)
    jsonschema.validate(document, _official_schema())
    _assert_one_finding_at_agents_line_9(document)
