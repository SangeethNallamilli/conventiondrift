"""Static invariants for the optional native walker build matrix (CON-59)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import conventiondrift._vendor.yaml as vendored_yaml

REPO = Path(__file__).resolve().parents[2]
CI = REPO / ".github" / "workflows" / "ci.yml"
BENCH = REPO / ".github" / "workflows" / "bench.yml"
CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
SETUP_PYTHON = "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0"


def _workflow(path: Path) -> dict[str, Any]:
    document = vendored_yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    steps = job["steps"]
    assert isinstance(steps, list)
    return [step for step in steps if isinstance(step, dict)]


def test_native_build_compiles_on_all_supported_os_and_python_versions() -> None:
    jobs = _workflow(CI)["jobs"]
    job = jobs["native-build"]
    matrix = job["strategy"]["matrix"]
    assert matrix["os"] == ["ubuntu-latest", "macos-latest", "windows-latest"]
    assert matrix["python-version"] == ["3.11", "3.12", "3.13", "3.14", "3.15"]
    steps = _steps(job)
    assert steps[0]["uses"] == CHECKOUT
    assert steps[1]["uses"] == SETUP_PYTHON
    run_text = "\n".join(str(step.get("run", "")) for step in steps)
    assert "python -m pip install --no-deps --no-build-isolation -e ." in run_text
    assert "NATIVE_WALK_AVAILABLE" in run_text
    assert "NATIVE_PARSE_AVAILABLE" in run_text
    assert "NATIVE_REPORT_AVAILABLE" in run_text
    assert "walk._native_walk = None" in run_text
    assert "walk._native_parse = None" in run_text
    assert "native walker ok" in run_text
    assert "native report ok" in run_text
    assert "native parse ok" in run_text
    assert "render_support" not in run_text
    assert "TrustedSiteResults" in run_text
    names = [step.get("name") for step in steps]
    assert "Verify stable-ABI (abi3) native wheel" in names
    assert "-abi3-" in run_text
    assert 'name.startswith(f"conventiondrift/{module}.")' in run_text
    assert 'name.endswith((".so", ".pyd"))' in run_text
    assert 'for module in ("_native_walk", "_native_report", "_native_parse"):' in run_text
    assert "native-build" in jobs["ci"]["needs"]
    assert "native-build" in jobs["fast-stage-budget"]["needs"]


def test_native_build_checks_compiler_unavailable_fallback() -> None:
    job = _workflow(CI)["jobs"]["native-build"]
    steps = _steps(job)
    fallback = next(
        step
        for step in steps
        if step.get("name") == "Verify source-install fallback without a C compiler"
    )
    assert "matrix.os == 'ubuntu-latest' && matrix.python-version == '3.11'" in fallback["if"]
    run_text = fallback["run"]
    assert "CC=/nonexistent/cc" in run_text
    assert "conventiondrift-*.whl" in run_text
    assert '"_native_walk." in n' in run_text
    assert '"_native_report." in n' in run_text
    assert '"_native_parse." in n' in run_text
    assert "py3-none-any" in run_text
    assert "NATIVE_PARSE_AVAILABLE is False" in run_text
    assert "fallback wheel has no native binary" in run_text


def test_extensions_are_built_as_limited_api_stable_abi() -> None:
    setup_text = (REPO / "setup.py").read_text(encoding="utf-8")
    assert '("Py_LIMITED_API", "0x030B0000")' in setup_text
    assert setup_text.count("py_limited_api=True") >= 3
    assert '"py_limited_api": "cp311"' in setup_text
    assert '"_native_parse."' in setup_text
    for source in ("_native_walk.c", "_native_report.c", "_native_parse.c"):
        text = (REPO / "src" / "conventiondrift" / source).read_text(encoding="utf-8")
        assert "Py_LIMITED_API 0x030B0000" in text


def test_bench_workflow_rebuilds_when_build_config_or_native_source_changes() -> None:
    triggers = _workflow(BENCH)[True]
    paths = triggers["pull_request"]["paths"]
    assert "src/**" in paths
    assert "pyproject.toml" in paths
    assert "setup.py" in paths


def test_bench_workflow_asserts_native_extensions_are_active() -> None:
    job = _workflow(BENCH)["jobs"]["bench"]
    steps = _steps(job)
    names = [step.get("name") for step in steps]
    install = names.index("Install the package (no deps, no build isolation)")
    verify = names.index("Verify native extensions are active for the benchmark")
    assert install < verify
    run_text = str(steps[verify]["run"])
    assert "walk.NATIVE_WALK_AVAILABLE" in run_text
    assert "walk.NATIVE_PARSE_AVAILABLE" in run_text
    assert "jsonreport.NATIVE_REPORT_AVAILABLE" in run_text
    assert 'endswith((".so", ".pyd"))' in run_text
    assert "native report:" in run_text
    assert "native parse:" in run_text
