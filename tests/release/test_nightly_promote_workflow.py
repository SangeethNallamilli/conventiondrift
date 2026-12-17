"""Static invariants of the nightly promotion workflow (CON-74; gates re-set by owner
instruction 2026-12-03).

The workflow cannot be run in the offline suite, so its invariants are pinned as text and
YAML-shape invariants instead: a regression that reintroduces any of them fails here, on every
PR, without needing the nightly schedule or a repository token.

F1  the sync PR's unsupported `pulls/{n}/auto-merge` PUT (an API call that never worked)
F2  a GITHUB_TOKEN PR triggers no useful `pull_request` run of its own
F3  the no-work guard deciding on content (tree SHA), not on ancestry counts
F5  the sync guard deciding on content CONTAINMENT (does main hold a path change
    release/develop lacks?), not on compare's commit counts, which never return to 0
after a merge-commit promotion (PR #123, 2026-12-06)
F4  a dispatched `ci` run is never protection-counted (check runs carry "pull_requests: []"),
    so the promotion PR's counted run is fired by the standing DevOps step (close/reopen or a
    real push) and the promotion lands through merge-commit auto-merge armed by the job
F6  GitHub's default auto-merge message drops the PR body's Signed-off-by trailer (PR #243),
    so arming passes an explicit commitHeadline/commitBody carrying the trailer via GraphQL
    enablePullRequestAutoMerge

Promotion gates (owner instruction 2026-12-03): the promotion PR mergeable with no conflicts
and up to date, and `ci` green on its exact head. Macroscope and the Tester's PASS are NOT
gates for main. The behavioural acceptance is manual and documented in the PR body: run the
workflow with `workflow_dispatch`, then check the promotion PR is open, `ci` attaches to its
head as a protection-counted check, and the merge commit lands once `ci` is green.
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
    # The sync guard's checkout is an action step; the steps pinned below are the two shell
    # steps that do the syncing and the promoting.
    return [step["run"] for step in jobs["promote"]["steps"] if "run" in step]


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
    }


def test_the_sync_and_promotion_steps_both_exist() -> None:
    steps = _steps()
    assert len(steps) == 2
    assert "sync/main-into-release-develop" in steps[0]
    assert "nightly/promote" in steps[1]


# --- F1: no REST auto-merge endpoint; the only merge call is the armed merge commit ---------


def test_no_auto_merge_endpoint_or_uncontrolled_merge_call_remains() -> None:
    """F1 was an unsupported `PUT /pulls/{n}/auto-merge`; that REST path must never return.
    The only merge call is the armed merge-commit auto-merge on the promotion PR (owner
    instruction 2026-12-06: a squash onto main destroys ancestry, which is what made the
    nightly merge 409); the sync PR must never auto-merge - it merges through
    release/develop's own protocol. Arming uses GraphQL enablePullRequestAutoMerge with an
    explicit commitHeadline/commitBody (F6) rather than a bare gh pr merge call."""
    assert "/auto-merge" not in TEXT
    sync_step, promotion_step = _steps()
    assert "gh pr merge" not in sync_step
    assert "gh pr merge" not in promotion_step
    assert "enablePullRequestAutoMerge" in promotion_step
    assert "mergeMethod: MERGE" in promotion_step
    assert "--squash" not in promotion_step  # a squash landing would destroy ancestry


# --- F2/F4: sync CI is dispatched; the promotion's counted run is fired by DevOps ----------


def test_no_step_dispatches_ci() -> None:
    """F2/F4: a GITHUB_TOKEN PR triggers no pull_request run, and a dispatched run is never
    protection-counted (check runs carry \"pull_requests: []\"), so dispatching CI anywhere in
    this job is dead weight; the counted runs are fired by the standing DevOps step."""
    sync_step, promotion_step = _steps()
    assert "gh workflow run" not in sync_step
    assert "gh workflow run" not in promotion_step
    assert 'gh workflow run ci.yml --repo "$REPO" --ref "$SB"' not in sync_step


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


def test_the_sync_guard_decides_on_content_containment_not_commit_counts() -> None:
    """F5 (2026-12-06): `behind_by` never returns to 0 after a merge-commit promotion, so it
    opened a sync PR every night whose content release/develop already had (PR #123). The
    decision is now path-level containment, made by scripts/ci/check_sync_needed.py, and an
    undecidable answer fails the job instead of silently skipping a real sync."""
    sync = _steps()[0]
    assert "python3 scripts/ci/check_sync_needed.py origin/main origin/release/develop" in sync
    assert 'compare/main...release/develop" --jq .behind_by' not in sync
    assert "failing closed" in sync
    # Both early exits still retire a stale PR before exiting.
    assert sync.count('retire_pr "$SB" release/develop') == 2


def test_the_sync_guard_checks_out_both_refs_without_credentials() -> None:
    """The containment helper needs both trees and their merge base locally, so the job
    checks out main at full depth and keeps the token out of .git/config."""
    document = vendored_yaml.safe_load(TEXT)
    checkouts = [step for step in document["jobs"]["promote"]["steps"] if "uses" in step]
    assert len(checkouts) == 1
    assert checkouts[0]["uses"].startswith("actions/checkout@")
    assert checkouts[0]["with"] == {
        "ref": "main",
        "fetch-depth": 0,
        "persist-credentials": False,
    }


def test_the_promotion_title_cannot_match_the_sync_prefix() -> None:
    """The old count excluded `Sync main into release/develop (nightly)` titles; the count is
    gone, so the property is pinned directly instead of left implicit."""
    promotion = _steps()[1]
    assert '--title "Nightly: promote release/develop to main"' in promotion
    assert '--title "Sync main into release/develop' not in promotion


def test_the_built_branch_is_checked_against_main_before_opening_the_pr() -> None:
    promotion = _steps()[1]
    assert 'if [ "$(tree_of "$built")" = "$main_tree" ]' in promotion
    # The tree check must come before the PR is opened (and auto-merge armed) so a no-op
    # promotion costs no PR and no counted run.
    assert promotion.index('tree_of "$built"') < promotion.index("gh pr create")


# --- F4: the end state is an open PR with squash auto-merge armed ---------------------------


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


def test_the_promotion_arms_merge_commit_auto_merge_with_a_signed_body() -> None:
    """Owner rule 2026-12-03 (method reversed 2026-12-06): once the DevOps-fired counted run
    goes green, the promotion lands by itself, as a MERGE COMMIT so release/develop stays an
    ancestor of main and the nightly merge stops conflicting. GitHub's default auto-merge
    message dropped the PR body's trailer (PR #243), so the explicit commit body carries the
    Signed-off-by - ci.yml's dco job skips push to main, so on main that line is convention,
    not an enforced gate."""
    promotion = _steps()[1]
    assert "gh pr create" in promotion
    assert "WARN: could not arm auto-merge" in promotion  # arming must not fail the job closed
    assert (
        "Signed-off-by: SangeethNallamilli <355671903+SangeethNallamilli@users.noreply.github.com>"
        in promotion
    )
    assert "standing DevOps step" in promotion


def test_the_armed_auto_merge_passes_an_explicit_signed_commit_message() -> None:
    """F6 (PR #243): GitHub auto-merge used its default message and lost the body trailer.
    Arming must pass commitHeadline and commitBody to enablePullRequestAutoMerge, and the
    body must be the promo_body carrying Signed-off-by, so future landing commits stay
    DCO-signed."""
    promotion = _steps()[1]
    assert 'promo_subject="Nightly: promote release/develop to main"' in promotion
    promo_body_line = next(
        line for line in promotion.splitlines() if line.strip().startswith("promo_body=")
    )
    assert (
        "Signed-off-by: SangeethNallamilli <355671903+SangeethNallamilli@users.noreply.github.com>"
        in promo_body_line
    )
    assert '-f query="mutation(\\$pullRequestId: ID!' in promotion
    # SC2016: shellcheck requires escaped $ inside double quotes.
    assert "query='mutation(" not in promotion
    assert "enablePullRequestAutoMerge(input: {" in promotion
    assert "pullRequestId: \\$pullRequestId" in promotion
    assert "mergeMethod: MERGE" in promotion
    assert "commitHeadline: \\$commitHeadline" in promotion
    assert "commitBody: \\$commitBody" in promotion
    assert '-f commitHeadline="$promo_subject"' in promotion
    assert '-f commitBody="$promo_body"' in promotion
    assert "gh pr merge" not in promotion
    # The PR body and the landing commit body share the same signed promo_body.
    assert promotion.index("promo_body=") < promotion.index("gh pr create")
    assert promotion.index("promo_body=") < promotion.index("enablePullRequestAutoMerge")
    assert "could not arm auto-merge on #$pr" in promotion


def test_the_workflow_documents_the_promotion_gates_and_firing_mechanism() -> None:
    assert "pull_requests: []" in TEXT
    assert "GITHUB_TOKEN" in TEXT
    assert "closes and reopens" in TEXT  # the DevOps step that fires the counted run
    # Owner instruction 2026-12-03: exactly two promotion gates, with Macroscope and the
    # Tester's PASS named as NOT gates for main.
    assert "Macroscope plays no part in the promotion" in TEXT
    assert "NOT gates for main" in TEXT


def test_the_workflow_states_why_the_promotion_is_a_merge_commit() -> None:
    """Owner instruction 2026-12-06: the promotion lands as a merge commit, and the file says
    why (a squash destroys ancestry, which is what made the nightly merge 409)."""
    assert "arms MERGE-COMMIT auto-merge" in TEXT
    assert "Why the promotion is a merge commit and not a squash" in TEXT
    assert "preserves ancestry" in TEXT


def test_the_sync_step_is_documented_as_a_no_op_guard() -> None:
    """After the first merge-commit promotion main's tree equals release/develop's, so the
    sync step exits at its content-equality check instead of building anything."""
    assert "NO-OP GUARD" in TEXT
