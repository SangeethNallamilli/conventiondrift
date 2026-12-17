# Releasing and standing demos

This file lists the standing Project-CI demonstrations that prove the supply-chain, DCO and
benchmark gates fail a bad pull request and pass a conforming control (T-037 / CON-63;
AC-N3.11, AC-R.2 and the AC-N2.3 demo). The protected release commands live in the release
workflow section when that workflow lands.

## Standing failing-PR demos (T-037 / CON-63)

Every demo and every passing control is a **standing PR into `release/develop` that must
never be merged**. They are labelled `do-not-merge`; failing demos also carry `ci-demo`, and
passing controls carry `ci-demo-control`. The PR body repeats **DO NOT MERGE** and names the
expected check result.

| Traceability phrase | Branch / standing PR | Labels | Expected result | What it introduces / demonstrates |
|---|---|---|---|---|
| ci-demo PR 'action pin' | [`ci-demo/action-pin` (#233)](https://github.com/SangeethNallamilli/conventiondrift/pull/233) | `ci-demo`, `do-not-merge` | `pin-lint` fails; required `ci` fails | Adds a `workflow_dispatch`-only workflow using the GitHub-owned `actions/checkout` by mutable tag (`@v4`), which is not a 40-character SHA. The workflow is never triggered by a PR, and the only action it names is GitHub-owned. |
| ci-demo PR 'action pin control' | [`ci-demo/action-pin-control` (#234)](https://github.com/SangeethNallamilli/conventiondrift/pull/234) | `ci-demo-control`, `do-not-merge` | all required checks pass | The same untriggered workflow with `actions/checkout` pinned to a full 40-character commit SHA and a version comment. |
| ci-demo PR 'dependency pin' | [`ci-demo/dependency-pin` (#235)](https://github.com/SangeethNallamilli/conventiondrift/pull/235) | `ci-demo`, `do-not-merge` | `lockfile` fails; required `ci` fails | Appends unpinned `requests` to `requirements/mutation.in`. The `lockfile` job's uv compile compare no longer matches `requirements/mutation.txt`. PR jobs never install `requirements/mutation.in` (and the mutation lock is schedule/report-only), so the introduced dependency is never installed; no installed lockfile is edited. |
| ci-demo PR 'dependency pin control' | [`ci-demo/dependency-pin-control` (#236)](https://github.com/SangeethNallamilli/conventiondrift/pull/236) | `ci-demo-control`, `do-not-merge` | all required checks pass | Appends a comment-only line to `requirements/mutation.in`; the compiled lock stays identical, so `lockfile` passes. |
| ci-demo PR 'DCO' | [`ci-demo/dco` (#237)](https://github.com/SangeethNallamilli/conventiondrift/pull/237) | `ci-demo`, `do-not-merge` | `dco` fails; required `ci` fails | Adds `ci-demo/dco.txt` in a commit with no `Signed-off-by:` trailer; `scripts/ci/check_dco.py` rejects the PR commit range. |
| ci-demo PR 'DCO control' | [`ci-demo/dco-control` (#238)](https://github.com/SangeethNallamilli/conventiondrift/pull/238) | `ci-demo-control`, `do-not-merge` | all required checks pass | Adds the same `ci-demo/dco.txt` in a commit carrying `Signed-off-by:`. |
| ci-demo PR 'benchmark slowdown' | existing T-N2.3 / CON-60 branch, supplied with `--benchmark-branch` | `ci-demo`, `do-not-merge` | `bench` regression gate fails (the bench workflow is non-blocking until RD promotes it after 5 green hosted runs; required `ci` is unaffected) | The deliberate production-code slowdown branch authored by T-N2.3/CON-60, measured by T-039 against the last 5 successful main-run medians. T-037 authors no code on that branch; it only opens and labels the standing PR. |

The controls differ from their failing peers in exactly one property (pin vs unpinned, comment
vs dependency, signed vs unsigned), so a green control next to a red demo shows the gate is
selective rather than broken.

### Creation and maintenance

`scripts/ci/demo_prs.py` is the dry-run-by-default creator:

```bash
# Plan only: no network calls, no tokens required.
python3 scripts/ci/demo_prs.py

# Create missing labels, branches, commits, PRs and PR labels (idempotent; requires approval):
python3 scripts/ci/demo_prs.py --apply \
  --author-name "SangeethNallamilli" \
  --author-email "355671903+SangeethNallamilli@users.noreply.github.com"
```

Add `--benchmark-branch <branch>` once T-N2.3/CON-60 has pushed the slowdown branch. The script:

- creates only missing labels (`ci-demo`, `ci-demo-control`, `do-not-merge`), branches and PRs,
  and reads every page of existing labels before deciding which are missing;
- leaves an existing branch completely untouched (no force-push, update, reset or deletion);
- adds only missing labels to an existing open PR and never edits or closes it;
- never merges, never touches `main` or `release/develop`, and never prints a token;
- makes the two N3.11 demos safe even if Actions were triggered: the action-pin workflow is
  `workflow_dispatch` only and names only a GitHub-owned action, and the dependency-pin demo
  changes only `requirements/mutation.in`, which no PR job installs.

**Current status (2026-12-17):** with approval, `scripts/ci/demo_prs.py --apply` created the
labels `ci-demo`, `ci-demo-control`, `do-not-merge` and the six action-pin, dependency-pin and
DCO demo/control branches and PRs #233-#238 listed above. The benchmark-slowdown demo is still
pending the T-N2.3/CON-60 slowdown branch; `--apply --benchmark-branch <branch>` will open it
when that branch exists. Expected check outcomes must be recorded from fresh runs on each PR's
exact head (and run IDs added here) before the demo evidence is marked complete; the first runs
below were later cancelled.

**Gate bug found by the action-pin demo:** PR #233's first `pin-lint` run passed because
`scripts/ci/check_action_pins.py` matched `uses:` only at the start of a line and skipped the
standard `- uses:` step form. This branch fixes the lint to also catch quoted `uses` keys and
YAML flow mappings, with regression tests in `tests/release/test_check_action_pins.py`; once
the fix lands on `release/develop`, PR #233 must be re-run on its exact head and is expected
to fail `pin-lint` while control PR #234 stays green.

**First-run job observations (2026-12-17, exact PR heads):** all six workflow runs below were
later cancelled, so none is a current gate result; the controls' overall `ci` aggregate is red
even though their named jobs reported before cancellation. After this branch lands, rerun each
PR on its exact head and replace these run IDs with the fresh runs.

| Demo / control | Job | Named job result before cancellation | Cancelled CI run |
|---|---|---|---|
| ci-demo PR 'dependency pin' (#235) | `lockfile` | **fail** (expected) | [49978972971](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/49978972971) |
| ci-demo PR 'dependency pin control' (#236) | `lockfile` | pass (expected); aggregate `ci` not green | [49978983374](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/49978983374) |
| ci-demo PR 'DCO' (#237) | `dco` | **fail** (expected) | [49978994869](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/49978994869) |
| ci-demo PR 'DCO control' (#238) | `dco` | pass (expected); aggregate `ci` not green | [49979006012](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/49979006012) |
| ci-demo PR 'action pin control' (#234) | `pin-lint` | pass (expected); aggregate `ci` not green | [49978959989](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/49978959989) |
| ci-demo PR 'action pin' (#233) | `pin-lint` | passed on the first run **before** this gate fix; cancelled; rerun expected to fail | [49978945761](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/49978945761) |

The benchmark-slowdown demo has no run yet (pending T-N2.3/CON-60).

### What to check after creation

For each pair, confirm the named job result on the PR's exact head and record the run IDs in
the release/demo log:

- action pin: `pin-lint` red on `ci-demo/action-pin`, green on `ci-demo/action-pin-control`;
- dependency pin: `lockfile` red on `ci-demo/dependency-pin`, green on the control;
- DCO: `dco` red on `ci-demo/dco`, green on the control;
- benchmark slowdown: B10k/B500 run on the PR and the N2.3 regression gate reports the
  deliberate slowdown on `bench` (a required `ci` failure only after RD promotes bench).
