"""Pytest fixtures for the Set T sandbox drivers (CON-56 slices 1-3).

The autouse guard skips every ``e2e_live`` test unless explicit live mode and the sandbox
variables are present. Default CI ignores ``tests/e2e``; running ``pytest tests/e2e`` locally
collects the drivers and shows them as skipped with the CON-28/T-038 reason. A skipped driver
is never a pass.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from e2e.config import SandboxConfig, gh_cli_authenticated
from e2e.sandbox import Sandbox


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "e2e_live: needs the live Set T sandbox (CON-28/T-038); skipped otherwise"
    )
    config.addinivalue_line(
        "markers", "e2e_offline: offline sandbox-driver/template check; runs without sandbox"
    )


def _skip_reason(config: SandboxConfig) -> str | None:
    if not config.live:
        return config.skip_reason(gh_available=False)
    gh_available = config.token is None and gh_cli_authenticated()
    return config.skip_reason(gh_available=gh_available)


@pytest.fixture(scope="session")
def sandbox_config() -> SandboxConfig:
    return SandboxConfig.from_env(os.environ)


@pytest.fixture(autouse=True)
def _live_sandbox_guard(request: pytest.FixtureRequest, sandbox_config: SandboxConfig) -> None:
    if request.node.get_closest_marker("e2e_live") is None:
        return
    reason = _skip_reason(sandbox_config)
    if reason is not None:
        pytest.skip(reason)


@pytest.fixture(scope="session")
def live_sandbox(sandbox_config: SandboxConfig) -> Iterator[Sandbox]:
    reason = _skip_reason(sandbox_config)
    if reason is not None:
        pytest.skip(reason)
    sandbox = Sandbox.from_config(sandbox_config)
    try:
        yield sandbox
    finally:
        sandbox.cleanup_created_repos()
