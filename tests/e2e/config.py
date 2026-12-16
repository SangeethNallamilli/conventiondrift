"""Environment-based sandbox configuration and the live guard (CON-56 slice 1).

Live mode is opt-in and explicit. Without ``CD_E2E_LIVE=1``, a sandbox owner and usable
credentials every live driver is skipped with a reason naming CON-28/T-038. Nothing here
touches the network or the filesystem when it is imported.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final

LIVE_SKIP_PREFIX: Final = "Set T sandbox not configured; CON-28/T-038"
DEFAULT_API_URL: Final = "https://api.github.com"
DEFAULT_ACTION_REPO: Final = "SangeethNallamilli/conventiondrift"
DEFAULT_ACTION_REF: Final = "v1"
DEFAULT_EGRESS_WORKFLOW: Final = "egress-audit.yml"
DEFAULT_ALLOWED_HOSTS: Final = ("api.github.com",)
DEFAULT_FORK_OWNER: Final = "conventiondrift-forks"
DEFAULT_BOT_LOGIN: Final = "conventiondrift-e2e-bot[bot]"
MATRIX_RUNNERS: Final = (
    "ubuntu-latest",
    "ubuntu-24.04",
    "ubuntu-26.04",
    "ubuntu-22.04",
)

_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_BOT_LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,89}[A-Za-z0-9])?\[bot\]$")
_TRANSPORTS = frozenset({"auto", "gh", "token"})
_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off"})


class SandboxConfigError(ValueError):
    """An environment variable has an unusable value."""


def _flag(env: Mapping[str, str], name: str) -> bool:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return False
    low = raw.strip().lower()
    if low in _TRUE:
        return True
    if low in _FALSE:
        return False
    raise SandboxConfigError(f"{name} must be a boolean (1/0, true/false), got {raw!r}")


def _positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError as error:
        raise SandboxConfigError(f"{name} must be a positive integer, got {raw!r}") from error
    if value <= 0:
        raise SandboxConfigError(f"{name} must be a positive integer, got {raw!r}")
    return value


def _positive_float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
    except ValueError as error:
        raise SandboxConfigError(f"{name} must be a positive number, got {raw!r}") from error
    if value <= 0:
        raise SandboxConfigError(f"{name} must be a positive number, got {raw!r}")
    return value


def _validated(value: str, pattern: re.Pattern[str], name: str) -> str:
    if not pattern.fullmatch(value):
        raise SandboxConfigError(f"{name} has an invalid value: {value!r}")
    return value


@dataclass(frozen=True, slots=True)
class SandboxConfig:
    """Parsed ``CD_E2E_*`` environment. The token is never shown in ``repr``."""

    live: bool = False
    owner: str = ""
    main_repo: str = ""
    action_repo: str = DEFAULT_ACTION_REPO
    action_ref: str = DEFAULT_ACTION_REF
    token: str | None = field(default=None, repr=False)
    api_url: str = DEFAULT_API_URL
    transport: str = "auto"
    fixture_prefix: str = "cd-e2e"
    run_timeout_seconds: int = 1800
    poll_interval_seconds: float = 10.0
    egress_workflow: str = DEFAULT_EGRESS_WORKFLOW
    allowed_hosts: tuple[str, ...] = DEFAULT_ALLOWED_HOSTS
    fork_owner: str = DEFAULT_FORK_OWNER
    bot_token: str | None = field(default=None, repr=False)
    bot_login: str = DEFAULT_BOT_LOGIN
    bot_repo: str = ""
    matrix_runners: tuple[str, ...] = MATRIX_RUNNERS
    require_live: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> SandboxConfig:
        live = _flag(env, "CD_E2E_LIVE")
        require_live = _flag(env, "CD_E2E_REQUIRE_LIVE")
        owner = env.get("CD_E2E_SANDBOX_OWNER", "").strip()
        if owner:
            _validated(owner, _OWNER, "CD_E2E_SANDBOX_OWNER")
        main_repo = env.get("CD_E2E_MAIN_REPO", "").strip()
        if not main_repo and owner:
            main_repo = f"{owner}/e2e-main"
        if main_repo:
            _validated(main_repo, _REPO, "CD_E2E_MAIN_REPO")
        action_repo = env.get("CD_E2E_ACTION_REPO", "").strip() or DEFAULT_ACTION_REPO
        _validated(action_repo, _REPO, "CD_E2E_ACTION_REPO")
        action_ref = env.get("CD_E2E_ACTION_REF", "").strip() or DEFAULT_ACTION_REF
        if not re.fullmatch(r"[A-Za-z0-9_./-]{1,200}", action_ref):
            raise SandboxConfigError(f"CD_E2E_ACTION_REF has an invalid value: {action_ref!r}")
        token = (
            env.get("CD_E2E_GITHUB_TOKEN", "").strip()
            or env.get("GITHUB_TOKEN", "").strip()
            or None
        )
        api_url = env.get("CD_E2E_API_URL", "").strip() or DEFAULT_API_URL
        if not api_url.startswith("https://") or any(c.isspace() for c in api_url):
            raise SandboxConfigError("CD_E2E_API_URL must be an https URL")
        transport = env.get("CD_E2E_TRANSPORT", "").strip().lower() or "auto"
        if transport not in _TRANSPORTS:
            raise SandboxConfigError(
                f"CD_E2E_TRANSPORT must be one of {sorted(_TRANSPORTS)}, got {transport!r}"
            )
        prefix = env.get("CD_E2E_FIXTURE_PREFIX", "").strip() or "cd-e2e"
        _validated(prefix, _NAME, "CD_E2E_FIXTURE_PREFIX")
        egress = env.get("CD_E2E_EGRESS_WORKFLOW", "").strip() or DEFAULT_EGRESS_WORKFLOW
        _validated(egress, _NAME, "CD_E2E_EGRESS_WORKFLOW")
        hosts_raw = env.get("CD_E2E_ALLOWED_HOSTS", "").strip()
        hosts = (
            tuple(h.strip().lower() for h in hosts_raw.split(",") if h.strip())
            if hosts_raw
            else DEFAULT_ALLOWED_HOSTS
        )
        fork_owner = env.get("CD_E2E_FORK_OWNER", "").strip() or DEFAULT_FORK_OWNER
        _validated(fork_owner, _OWNER, "CD_E2E_FORK_OWNER")
        bot_token = env.get("CD_E2E_BOT_TOKEN", "").strip() or None
        bot_login = env.get("CD_E2E_BOT_LOGIN", "").strip() or DEFAULT_BOT_LOGIN
        _validated(bot_login, _BOT_LOGIN, "CD_E2E_BOT_LOGIN")
        bot_repo = env.get("CD_E2E_BOT_REPO", "").strip() or main_repo
        if bot_repo:
            _validated(bot_repo, _REPO, "CD_E2E_BOT_REPO")
        return cls(
            live=live,
            owner=owner,
            main_repo=main_repo,
            action_repo=action_repo,
            action_ref=action_ref,
            token=token,
            api_url=api_url.rstrip("/"),
            transport=transport,
            fixture_prefix=prefix,
            run_timeout_seconds=_positive_int(env, "CD_E2E_RUN_TIMEOUT_SECONDS", 1800),
            poll_interval_seconds=_positive_float(env, "CD_E2E_POLL_INTERVAL_SECONDS", 10.0),
            egress_workflow=egress,
            allowed_hosts=hosts,
            fork_owner=fork_owner,
            bot_token=bot_token,
            bot_login=bot_login,
            bot_repo=bot_repo,
            require_live=require_live,
        )

    def missing_requirements(self, *, gh_available: bool = False) -> tuple[str, ...]:
        """What prevents a live run, as short human-readable items."""
        if not self.live:
            return ("live mode is off (set CD_E2E_LIVE=1)",)
        missing: list[str] = []
        if not self.owner:
            missing.append("CD_E2E_SANDBOX_OWNER")
        if not self.token and not gh_available:
            missing.append(
                "credentials: set CD_E2E_GITHUB_TOKEN (or GITHUB_TOKEN) or authenticate gh"
            )
        return tuple(missing)

    def skip_reason(self, *, gh_available: bool = False) -> str | None:
        """``None`` when live mode is ready, else the pytest skip reason."""
        missing = self.missing_requirements(gh_available=gh_available)
        if not missing:
            return None
        return f"{LIVE_SKIP_PREFIX}: " + "; ".join(missing)


def live_required(env: Mapping[str, str] | None = None) -> bool:
    """True when ``CD_E2E_REQUIRE_LIVE`` asks for fail-closed live execution."""
    source = os.environ if env is None else env
    return _flag(source, "CD_E2E_REQUIRE_LIVE")


def gh_cli_authenticated(env: Mapping[str, str] | None = None) -> bool:
    """True when an authenticated ``gh`` CLI is on PATH (``gh auth token`` succeeds)."""
    if shutil.which("gh") is None:
        return False
    try:
        completed = subprocess.run(
            ["gh", "auth", "token"],  # noqa: S607 - gh from PATH by design
            env=dict(os.environ if env is None else env),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0 and bool(completed.stdout.strip())
