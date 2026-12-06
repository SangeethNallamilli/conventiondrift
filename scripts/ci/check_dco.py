#!/usr/bin/env python3
"""Fail if any commit in the PR range is missing a Signed-off-by trailer (AC-R.2).

Exemption (2026-12-06, owner instruction: PRs into release/develop land as
squash commits): a GitHub-authored squash commit is exempt on the push path
only. GitHub writes the squash commit itself, with committer "GitHub
<noreply@github.com>", and never adds a Signed-off-by trailer, so every
squashed PR would otherwise turn `dco` red on release/develop the moment it
landed (the failure that hit b9ab0e5 on 2026-12-06). This is a real gap, not
a formality: GitHub's squash commits are NOT DCO-signed, and this exemption
accepts that for the integration branch's landing commits.

What is still checked: on the `pull_request` path (the PR's own CI) the
exemption never applies, so every commit the PR authors is still required to
carry its own Signed-off-by before the PR can merge. On the push path, only
commits whose committer is GitHub's squash identity are skipped; authored
commits in the range and locally created signed merge commits are checked as
before."""

from __future__ import annotations

import os
import subprocess
import sys

SIGNED_OFF = "signed-off-by:"
# GitHub's own commit identity, used for squash (and other) commits it writes.
GITHUB_COMMITTER_NAME = "GitHub"
GITHUB_COMMITTER_EMAIL = "noreply@github.com"


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def main() -> int:
    base = os.environ.get("DCO_BASE_SHA", "").strip()
    head = os.environ.get("DCO_HEAD_SHA", "").strip()
    if not base or not head:
        print("DCO_BASE_SHA and DCO_HEAD_SHA must be set", file=sys.stderr)
        return 2

    # Uniform exclusion rule (2026-11-26): a commit that already exists
    # on an exclusion ref (e.g. main, release/develop) needs no new
    # trailer — only commits the PR introduces (reachable from neither
    # the base nor any exclusion ref) are checked. The caller passes
    # space-separated refs via DCO_EXCLUDE_REFS; fail closed if any of
    # them cannot be resolved.
    exclude_refs = os.environ.get("DCO_EXCLUDE_REFS", "").split()
    for ref in exclude_refs:
        subprocess.run(["git", "rev-parse", "--verify", ref], check=True, capture_output=True)

    # Make sure both ends exist in the local clone.
    subprocess.run(["git", "rev-parse", "--verify", base], check=True, capture_output=True)
    subprocess.run(["git", "rev-parse", "--verify", head], check=True, capture_output=True)

    shas = git("rev-list", "--reverse", head, "--not", base, *exclude_refs).splitlines()
    if not shas:
        print(f"ok: no commits in {base[:12]}..{head[:12]} beyond the exclusion refs")
        return 0

    # The exemption is for landing commits GitHub authored, never for the
    # commits a PR itself adds, so it is confined to the push path. On a
    # pull_request the event name is passed in by ci.yml; an unset name is
    # treated as "not a push" and therefore exempts nothing (fail closed).
    event = os.environ.get("EVENT_NAME", "").strip()
    exempt_github_squash = event == "push"

    def is_github_authored(sha: str) -> bool:
        name = git("log", "-1", "--format=%cn", sha)
        email = git("log", "-1", "--format=%ce", sha)
        return name == GITHUB_COMMITTER_NAME and email == GITHUB_COMMITTER_EMAIL

    missing: list[str] = []
    exempted: list[str] = []
    for sha in shas:
        body = git("log", "-1", "--format=%B", sha)
        trailers = [line for line in body.splitlines() if line.lower().startswith(SIGNED_OFF)]
        if not trailers:
            if exempt_github_squash and is_github_authored(sha):
                exempted.append(sha)
                continue
            subject = git("log", "-1", "--format=%s", sha)
            missing.append(f"{sha} {subject}")

    if missing:
        print("DCO check failed: these commits have no Signed-off-by line:", file=sys.stderr)
        for line in missing:
            print(line, file=sys.stderr)
        return 1

    if exempted:
        print(
            f"ok: {len(exempted)} GitHub-authored squash commit(s) exempt on push "
            f"(unsigned by GitHub): {', '.join(s[:12] for s in exempted)}"
        )
    print(f"ok: {len(shas)} checked commit(s) in {base[:12]}..{head[:12]} have Signed-off-by")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
