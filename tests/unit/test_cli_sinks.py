"""CLI sink report output: the streaming JSON path with and without ``--output`` (CON-87)."""

from __future__ import annotations

import json
from io import StringIO
from pathlib import Path

import pytest
from render_support import item, policy, result

from conventiondrift.cli_sinks import CliSinks
from conventiondrift.components import Rendered
from conventiondrift.model import Result
from conventiondrift.pipeline.args import ParsedArgs
from conventiondrift.render.jsonreport import render_json, write_report_json


def _result() -> Result:
    return result([item()], the_policy=policy())


def _rendered(res: Result) -> Rendered:
    return Rendered(
        comment=None,
        summary="summary\n",
        annotations=(),
        sarif=None,
        json=render_json(res),
        text="text\n",
    )


def test_json_report_streams_to_stdout_without_output() -> None:
    res = _result()
    stdout = StringIO()
    sink = CliSinks(ParsedArgs(command="check", format="json"), stdout=stdout)
    sink.report(_rendered(res), json_writer=lambda write: write_report_json(res, write))
    assert stdout.getvalue() == render_json(res)
    assert json.loads(stdout.getvalue())["schema"] == "conventiondrift-report/1"


def test_json_report_streams_the_same_bytes_to_stdout_and_output(tmp_path: Path) -> None:
    res = _result()
    output = tmp_path / "report.json"
    stdout = StringIO()
    sink = CliSinks(
        ParsedArgs(command="check", format="json", output=str(output)),
        stdout=stdout,
    )
    sink.report(_rendered(res), json_writer=lambda write: write_report_json(res, write))
    assert stdout.getvalue() == output.read_text(encoding="ascii") == render_json(res)
    assert json.loads(output.read_bytes())["schema"] == "conventiondrift-report/1"


def test_json_report_streams_to_a_binary_stdout_buffer_and_output(tmp_path: Path) -> None:
    from io import BytesIO
    from typing import cast

    res = _result()
    output = tmp_path / "report.json"

    class BinaryStdout:
        def __init__(self) -> None:
            self.buffer = BytesIO()

    stdout = BinaryStdout()
    sink = CliSinks(
        ParsedArgs(command="check", format="json", output=str(output)),
        stdout=cast("object", stdout),  # type: ignore[arg-type]
    )
    sink.report(_rendered(res), json_writer=lambda write: write_report_json(res, write))
    expected = render_json(res)
    assert stdout.buffer.getvalue().decode("ascii") == expected
    assert output.read_text(encoding="ascii") == expected


def test_a_serializer_error_leaves_no_output_file_and_no_temporary(tmp_path: Path) -> None:
    """CON-87 review B2: ``--output`` is written atomically and the error propagates."""
    res = _result()
    output = tmp_path / "report.json"
    stdout = StringIO()
    sink = CliSinks(
        ParsedArgs(command="check", format="json", output=str(output)),
        stdout=stdout,
    )

    def explode(write_chunk: object) -> None:
        write_chunk(b'{"schema":')  # type: ignore[operator]
        raise ValueError("nan is not JSON")

    with pytest.raises(ValueError, match="nan is not JSON"):
        sink.report(_rendered(res), json_writer=explode)
    assert not output.exists()
    assert list(tmp_path.iterdir()) == []
