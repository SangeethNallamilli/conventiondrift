"""Fail-closed preflight and JUnit verification for the opt-in live sandbox workflow.

The live workflow (``.github/workflows/e2e-sandbox.yml``) runs ``preflight`` before pytest so
missing sandbox secrets or configuration fail the job before any test is skipped, and runs
``junit`` afterwards so a green job requires all 29 live tests executed with 0 skipped, 0
failed and 0 errored. Local ``pytest tests/e2e`` without ``CD_E2E_REQUIRE_LIVE=1`` still skips
cleanly with the CON-28/T-038 guard. This module never prints secret values.
"""

from __future__ import annotations

import argparse
import os
import sys
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from e2e.config import SandboxConfig, SandboxConfigError

EXPECTED_LIVE_TESTS: Final = 29


@dataclass(frozen=True, slots=True)
class JunitCounts:
    total: int
    passed: int
    skipped: int
    failures: int
    errors: int


def preflight_problems(env: Mapping[str, str]) -> tuple[str, ...]:
    """Configuration problems that must fail the live workflow before pytest runs."""
    try:
        config = SandboxConfig.from_env(env)
    except SandboxConfigError as error:
        return (str(error),)
    problems: list[str] = []
    if not config.live:
        problems.append("CD_E2E_LIVE must be 1 (live sandbox mode is off)")
    if not config.require_live:
        problems.append("CD_E2E_REQUIRE_LIVE must be 1 so missing sandbox config fails the job")
    if not config.owner:
        problems.append("missing required repository variable CD_E2E_SANDBOX_OWNER")
    if not config.token:
        problems.append("missing required repository secret CD_E2E_GITHUB_TOKEN")
    if not config.bot_token:
        problems.append(
            "missing required repository secret CD_E2E_BOT_TOKEN "
            "(needed by the App-bot and SEC-T12 live drivers)"
        )
    if not config.main_repo:
        problems.append(
            "CD_E2E_MAIN_REPO or CD_E2E_SANDBOX_OWNER must identify the main sandbox repository"
        )
    if not config.bot_repo:
        problems.append(
            "CD_E2E_BOT_REPO or CD_E2E_SANDBOX_OWNER must identify the bot sandbox repository"
        )
    if not env.get("CD_E2E_FORK_OWNER", "").strip():
        problems.append("missing required repository variable CD_E2E_FORK_OWNER")
    if config.transport == "gh":
        problems.append(
            "CD_E2E_TRANSPORT=gh has no authenticated gh CLI in this workflow; "
            "use token (or leave auto with the CD_E2E_GITHUB_TOKEN secret)"
        )
    return tuple(problems)


def inspect_junit(
    path: Path, expected: int = EXPECTED_LIVE_TESTS
) -> tuple[JunitCounts | None, tuple[str, ...]]:
    """Read JUnit XML and require exactly ``expected`` passed tests and no skips/failures/errors."""
    if expected <= 0:
        return None, (f"--expected must be positive, got {expected}",)
    if not path.is_file():
        return None, (f"JUnit XML not found: {path}",)
    try:
        root = ET.parse(path).getroot()  # noqa: S314 - input is our own JUnit artifact
    except (OSError, ET.ParseError) as error:
        return None, (f"cannot parse JUnit XML {path}: {error}",)
    if not list(root.iter("testsuite")):
        return None, (f"{path} has no testsuite element",)
    cases = list(root.iter("testcase"))
    passed = skipped = failures = errors = 0
    for case in cases:
        if case.find("failure") is not None:
            failures += 1
        elif case.find("error") is not None:
            errors += 1
        elif case.find("skipped") is not None:
            skipped += 1
        else:
            passed += 1
    counts = JunitCounts(
        total=len(cases),
        passed=passed,
        skipped=skipped,
        failures=failures,
        errors=errors,
    )
    problems: list[str] = []
    if counts.total != expected:
        problems.append(f"expected {expected} executed live tests, got {counts.total} testcase(s)")
    if counts.skipped:
        problems.append(
            f"{counts.skipped} skipped live test(s); the live workflow requires 0 skips"
        )
    if counts.failures:
        problems.append(f"{counts.failures} failed live test(s); expected 0")
    if counts.errors:
        problems.append(f"{counts.errors} errored live test(s); expected 0")
    return counts, tuple(problems)


def junit_problems(path: Path, expected: int = EXPECTED_LIVE_TESTS) -> tuple[str, ...]:
    """Problems reported by :func:`inspect_junit`."""
    return inspect_junit(path, expected)[1]


def main(argv: Sequence[str] | None = None, *, env: Mapping[str, str] | None = None) -> int:
    """CLI: ``preflight`` or ``junit --path FILE [--expected 29]``."""
    parser = argparse.ArgumentParser(
        prog="python -m e2e.livecheck",
        description="Fail-closed preflight and JUnit checks for the opt-in live sandbox workflow",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("preflight", help="check required live sandbox configuration")
    junit_parser = subparsers.add_parser("junit", help="check live JUnit counts")
    junit_parser.add_argument("--path", required=True, type=Path)
    junit_parser.add_argument("--expected", type=int, default=EXPECTED_LIVE_TESTS)
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "preflight":
        source = os.environ if env is None else env
        problems = preflight_problems(source)
        if problems:
            for problem in problems:
                print(f"preflight failed: {problem}", file=sys.stderr)
            return 1
        config = SandboxConfig.from_env(source)
        print(
            "ok: live sandbox configuration is complete for "
            f"owner={config.owner} bot_repo={config.bot_repo} "
            f"fork_owner={config.fork_owner} action={config.action_repo}@{config.action_ref} "
            "(secrets not printed)"
        )
        return 0

    counts, problems = inspect_junit(args.path, args.expected)
    if problems:
        for problem in problems:
            print(f"junit check failed: {problem}", file=sys.stderr)
        if counts is not None:
            print(
                "junit counts: "
                f"total={counts.total} passed={counts.passed} skipped={counts.skipped} "
                f"failures={counts.failures} errors={counts.errors}",
                file=sys.stderr,
            )
        return 1
    assert counts is not None
    print(
        f"ok: {counts.passed}/{counts.total} live sandbox tests executed "
        "with 0 skipped, 0 failed, 0 errors"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
