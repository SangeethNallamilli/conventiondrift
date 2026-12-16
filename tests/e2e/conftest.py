"""Pytest fixtures for the Set T sandbox drivers (CON-56 slices 1-4).

The autouse guard skips every ``e2e_live`` test unless explicit live mode and the sandbox
variables are present. Default CI ignores ``tests/e2e``; running ``pytest tests/e2e`` locally
collects the drivers and shows them as skipped with the CON-28/T-038 reason. With
``CD_E2E_REQUIRE_LIVE=1`` (the opt-in live workflow) a missing sandbox configuration fails the
tests instead of skipping. A skipped driver is never a pass.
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


def _guard_live(config: SandboxConfig) -> None:
    """Skip or, under ``CD_E2E_REQUIRE_LIVE=1``, fail closed when live config is missing."""
    reason = _skip_reason(config)
    if reason is None:
        return
    if config.require_live:
        pytest.fail(
            f"CD_E2E_REQUIRE_LIVE=1 requires a configured live Set T sandbox: {reason}",
            pytrace=False,
        )
    pytest.skip(reason)


@pytest.fixture(autouse=True)
def _live_sandbox_guard(request: pytest.FixtureRequest, sandbox_config: SandboxConfig) -> None:
    if request.node.get_closest_marker("e2e_live") is None:
        return
    _guard_live(sandbox_config)


@pytest.fixture(scope="session")
def live_sandbox(sandbox_config: SandboxConfig) -> Iterator[Sandbox]:
    _guard_live(sandbox_config)
    sandbox = Sandbox.from_config(sandbox_config)
    try:
        yield sandbox
    finally:
        sandbox.cleanup()
