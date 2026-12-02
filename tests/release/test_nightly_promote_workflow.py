"""Static invariants of the nightly promotion workflow (CON-74).

The workflow cannot be run in the offline suite, so its four defects are pinned as text and
YAML-shape invariants instead: a regression that reintroduces any of them fails here, on every
PR, without needing the nightly schedule or a repository token.

F1  the sync PR's unsupported `pulls/{n}/auto-merge` PUT (an API call that never worked)
F2  the sync PR's CI being dispatched at all (a GITHUB_TOKEN PR triggers no useful run)
F3  the no-work guard deciding on content (tree SHA), not on ancestry counts
F4  no auto-merge on the promotion path, and an explicit "merge is DevOps" end state

The behavioural acceptance for F4 is manual and documented in the PR body: run the workflow with
`workflow_dispatch`, then check the PR is open, `autoMergeRequest` is null, a `ci` run exists on
the head branch, and the job log carries the DevOps-merge line.
"""

from __future__ import annotations

from pathlib import Path

import conventiondrift._vendor.yaml as vendored_yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "nightly-promote.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")


def _steps() -> list[str]:
    document = vendored_yaml.safe_load(TEXT)
    jobs = document["jobs"]
    assert list(jobs) == ["promote"]
    return [step["run"] for step in jobs["promote"]["steps"]]


# --- shape ---------------------------------------------------------------------------------


def test_the_workflow_parses_and_keeps_its_triggers_and_permissions() -> None:
    document = vendored_yaml.safe_load(TEXT)
    triggers = document[True] if True in document else document["on"]
    assert triggers["schedule"] == [{"cron": "0 9 * * *"}]
    assert triggers["workflow_dispatch"] is None
    permissions = document["jobs"]["promote"]["permissions"]
    assert permissions == {
        "contents": "write",
        "pull-requests": "write",
        "actions": "write",
    }


def test_the_sync_and_promotion_steps_both_exist() -> None:
    steps = _steps()
    assert len(steps) == 2
    assert "sync/main-into-release-develop" in steps[0]
    assert "nightly/promote" in steps[1]


# --- F1 / F4: no auto-merge anywhere -------------------------------------------------------


def test_no_auto_merge_endpoint_or_call_remains() -> None:
    """F1 was an unsupported `PUT /pulls/{n}/auto-merge`; F4 shows even a real auto-merge
    would wait forever, so neither path may enable one."""
    assert "/auto-merge" not in TEXT
    assert "--auto" not in TEXT
    assert "gh pr merge" not in TEXT


# --- F2: the sync PR's own CI is dispatched ------------------------------------------------


def test_both_prs_get_a_dispatched_ci_run() -> None:
    sync_step, promotion_step = _steps()
    assert 'gh workflow run ci.yml --repo "$REPO" --ref "$SB"' in sync_step
    assert 'gh workflow run ci.yml --repo "$REPO" --ref "$BR"' in promotion_step


# --- F3: content guard, not ancestry -------------------------------------------------------


def test_the_no_work_guard_compares_trees() -> None:
    promotion = _steps()[1]
    assert 'tree_of() { gh api "repos/$REPO/commits/$1" --jq .commit.tree.sha; }' in promotion
    assert 'main_tree="$(tree_of main)"' in promotion
    assert 'rd_tree="$(tree_of release/develop)"' in promotion
    assert 'if [ "$main_tree" = "$rd_tree" ]' in promotion
    # The old ancestry guard is gone: its count can never reach zero after a squash promotion.
    # (`ahead_by` itself stays in validate(), which is the unrelated H-52-1 partial-list check.)
    assert "single-parent" not in promotion
    assert 'ahead="$(gh api "repos/$REPO/compare/main...release/develop"' not in promotion
    assert "no single-parent non-sync commits" not in promotion


def test_the_sync_step_also_retires_an_empty_pr_by_tree() -> None:
    """A squash promotion leaves rd one commit behind with an identical tree; syncing that would
    open a no-op PR every night, so the sync guard is content-based too (TE checklist 2)."""
    sync = _steps()[0]
    assert 'if [ "$(tree_of main)" = "$(tree_of release/develop)" ]' in sync
    assert "nothing to sync" in sync


def test_the_promotion_title_cannot_match_the_sync_prefix() -> None:
    """The old count excluded `Sync main into release/develop (nightly)` titles; the count is
    gone, so the property is pinned directly instead of left implicit."""
    promotion = _steps()[1]
    assert '--title "Nightly: promote release/develop to main"' in promotion
    assert '--title "Sync main into release/develop' not in promotion


def test_the_built_branch_is_checked_against_main_before_dispatching() -> None:
    promotion = _steps()[1]
    assert 'if [ "$(tree_of "$built")" = "$main_tree" ]' in promotion
    # The tree check must come before the CI dispatch so a no-op promotion costs no matrix.
    assert promotion.index('tree_of "$built"') < promotion.index("gh workflow run ci.yml")


# --- F4: the end state is an open PR plus a dispatched run ----------------------------------


def test_an_early_exit_retires_a_stale_pr_in_both_steps() -> None:
    """Macroscope finding on #107: with no auto-merge, a PR left open by an earlier night could
    be merged with content the target branch has since withdrawn. Every early "nothing to do"
    exit must therefore close the stale PR first."""
    for index, (head, base) in enumerate((('"$SB"', "release/develop"), ('"$BR"', "main"))):
        step = _steps()[index]
        assert "retire_pr() {" in step
        assert "gh pr close" in step
        assert f"retire_pr {head} {base}" in step
        # Each step has exactly two early exits, and both must retire before exiting.
        assert step.count(f"retire_pr {head} {base}") == 2
        for occurrence in _occurrences(step, f"retire_pr {head} {base}"):
            tail = step[occurrence:]
            assert tail.index("exit 0") - occurrence < 400, "retirement must precede the exit"


def _occurrences(text: str, needle: str) -> list[int]:
    found: list[int] = []
    start = text.find(needle)
    while start != -1:
        found.append(start)
        start = text.find(needle, start + 1)
    return found


def test_the_promotion_ends_open_for_devops_without_merging() -> None:
    promotion = _steps()[1]
    assert "gh pr create" in promotion
    assert "promotion PR #$pr is open; full CI dispatched" in promotion
    assert "merge is the standing DevOps step" in promotion
    assert "$SOB" not in promotion or "DevOps" in promotion


def test_the_workflow_documents_why_auto_merge_cannot_work() -> None:
    assert "pull_requests: []" in TEXT or "pull_requests: []" in TEXT.replace("'", "")
    assert "GITHUB_TOKEN" in TEXT
    assert "can_approve_pull_request_reviews" in TEXT
