# Set T live sandbox drivers (T-054 / CON-56)

**Current status (truthful, 2026-12-17):** T-038/CON-28 is **provisioned**, and the opt-in
workflow `.github/workflows/e2e-sandbox.yml` executed successfully against the live sandbox
on `main` at `6bc2a24` (official run `49951271027`, `workflow_dispatch`,
2026-12-17T01:31-01:56Z): **29/29 passed**, 0 skipped, 0 failed, 0 errored, with JUnit
artifact `e2e-sandbox-junit` (`junit-e2e-sandbox.xml`). All 29 live tests remain
**skip-guarded** offline with `Set T sandbox not configured; CON-28/T-038` when live
configuration is absent; default CI still ignores `tests/e2e`, and local live runs set
`CD_E2E_REQUIRE_LIVE=1` so missing configuration fails instead of skipping. **CON-104**,
**CON-105** and **CON-106** are fixed and live-verified in that run: the `pull_request_target`
refusal names `pull_request_target` and "not supported" on stderr with exit 4 and zero
writes; the summary shows the escaped hostile rule and causing path verbatim; and Appendix A
passes GitHub's automatic `GITHUB_TOKEN` with no configured secrets. The drivers keep the
full AC assertions. Fixtures were cleaned up after the run; setup facts and evidence are in
`docs/RELEASE-LOG.md`.

## What each driver covers

| File | Live tests | Acceptance criteria / security rows |
|---|---:|---|
| `test_sandbox_setup.py` | 2 | AC-F10.1 Appendix A only; AC-N3.3 no repo/org secrets |
| `test_sandbox_action.py` | 8 | AC-F5.1, AC-F6.2 second push, AC-F6.8 annotations, AC-F6.11 code scanning, AC-N3.4 minimum permissions, AC-E.22 reruns, AC-E.23 draft PR, AC-F4.11 fetch-depth 1 |
| `test_sandbox_egress.py` | 3 | AC-F2.1 blocked egress, AC-N3.2 egress log, AC-R.7 network log |
| `test_sandbox_security.py` | 10 | AC-N3.1 no execution, AC-N3.5 `pull_request_target` refused, AC-N3.10 rendered HTML/plain summary/SARIF, AC-N3.13 later steps unaffected, AC-N3.14 branch/expression payloads and token absence (4), SEC-T12 decoy comment, SEC-SR004 shadow package |
| `test_sandbox_fork.py` | 3 | AC-N3.6 fork PR read-only, AC-E.6 fork PR behavior, AC-N3.15 trigger matrix in fork and same-repo PR |
| `test_sandbox_bot.py` | 2 | AC-E.24 App-bot write-token PR; Dependabot read-only PR with summary and SARIF finding |
| `test_sandbox_matrix.py` | 1 | AC-N5.1 four-runner matrix with byte-identical `report.json` and comment body |
| **Total** | **29** | Every test is marked `e2e_live` |

The same AC-F5.1 four-runner matrix (ubuntu-latest, ubuntu-24.04, ubuntu-26.04, ubuntu-22.04)
also runs in the required CI workflow as `action-runner-matrix` plus
`action-runner-matrix-verify` (T-035/CON-52): the shim selects Python with no setup-python
step or download, the Action entry runs the canonical F5.1 fixture against an in-process fake
GitHub API, and the verifier requires byte-identical `report.json` and comment body across the
four runners. That job needs no sandbox secrets; this live driver remains the full sandbox
proof.

**AC-N3.5 fixture privacy:** `test_ac_n3_5_prt_workflow_refused` creates its fresh fixture
repository with `private=True` (all other fresh fixture repos stay public). Since 2026-12-02
GitHub blocks `pull_request_target` workflows in public repositories by default, failing the
run immediately with `startup_failure` and 0 jobs before the product can exercise its refusal
path. GitHub reports the PR head commit as the run's `head_sha` for `pull_request_target`,
so `e2e.checks.run_fixture` matches that SHA for the AC-N3.5 run.

## Prerequisites (T-038 / CON-28)

The sandbox owner must first provision the Set T sandbox: the sandbox account/org and main
repository (`e2e-main`) with code scanning and an open Dependabot PR that carries a
conventiondrift finding; the bot repository (`CD_E2E_BOT_REPO`, defaulting to the main
repository) with the sandbox GitHub App installed; a fork-capable owner/org; and a published
Action repository/ref. This repository does not create accounts, repos, Apps, secrets, or
environments automatically. The owner configures the credentials below in repository
settings; the workflow only maps them.

## Secrets and variables the owner must configure

The live workflow passes tokens only to the single live preflight + pytest step as explicit
step environment variables (never at workflow/job level, never echoed). Required values:

| Kind | Name | Purpose |
|---|---|---|
| Repository secret | `CD_E2E_GITHUB_TOKEN` | Sandbox admin token used to create/delete fixture repos, branches, PRs, comments, labels and Actions variables, and to read runs, logs, annotations and artifacts |
| Repository secret | `CD_E2E_BOT_TOKEN` | App installation token for the sandbox bot (App-bot PR author, decoy bot comment); the App must be installed on `CD_E2E_BOT_REPO` |
| Repository variable | `CD_E2E_SANDBOX_OWNER` | Account/org that owns the sandbox repos and receives freshly created fixture repos |
| Repository variable | `CD_E2E_FORK_OWNER` | Fork-capable owner/org for AC-N3.6/AC-E.6/AC-N3.15 (for example `conventiondrift-forks`) |

Optional repository variables (blank means the default shown):

| Variable | Default / meaning |
|---|---|
| `CD_E2E_MAIN_REPO` | `<CD_E2E_SANDBOX_OWNER>/e2e-main` |
| `CD_E2E_BOT_REPO` | same as main repo |
| `CD_E2E_BOT_LOGIN` | `conventiondrift-e2e-bot[bot]` |
| `CD_E2E_ACTION_REPO` | `SangeethNallamilli/conventiondrift` |
| `CD_E2E_ACTION_REF` | `v1` (published release tag) |
| `CD_E2E_API_URL` | `https://api.github.com` |
| `CD_E2E_TRANSPORT` | `auto` (uses the token when present); `token` is recommended; `gh` is rejected by preflight |
| `CD_E2E_FIXTURE_PREFIX` | `cd-e2e` |
| `CD_E2E_EGRESS_WORKFLOW` | `egress-audit.yml` |
| `CD_E2E_ALLOWED_HOSTS` | `api.github.com` |
| `CD_E2E_RUN_TIMEOUT_SECONDS` | `1800` |
| `CD_E2E_POLL_INTERVAL_SECONDS` | `10` |

The workflow itself sets `CD_E2E_LIVE=1` and `CD_E2E_REQUIRE_LIVE=1` in the live step.
Every `CD_E2E_*` name read by `tests/e2e/config.py` is mapped explicitly in that step; an
offline contract test fails if a new config variable is added to the code without being
mapped in `.github/workflows/e2e-sandbox.yml` and documented here.

## Dispatching the live workflow

`.github/workflows/e2e-sandbox.yml` is **manual `workflow_dispatch` only**. It has no
pull-request, push, or schedule trigger, so sandbox secrets are never exposed to untrusted
PR code. It has a minimal top-level `permissions` block (`contents: read`), SHA-pinned
actions, and uploads results as an artifact.

**Default-branch prerequisite:** GitHub only fires `workflow_dispatch` when the workflow
file exists on the repository's default branch, which is `main` here (this repository's PRs
target `release/develop`). The workflow file must first land on `main` through the normal
`release/develop` promotion/merge. Until it is on `main`, the Actions **Run workflow**
button is unavailable and `gh workflow run e2e-sandbox.yml --ref release/develop` fails;
`gh run list --workflow e2e-sandbox.yml` returns **HTTP 404: workflow e2e-sandbox.yml not
found on the default branch**. Dispatching before promotion/merge will not find the
workflow. This is a GitHub platform rule for `workflow_dispatch`, not a repository setting.

1. Ensure `.github/workflows/e2e-sandbox.yml` exists on `main` (promote/merge from
   `release/develop`), then configure the secrets and variables above in repository
   settings.
2. Open **Actions → e2e-sandbox → Run workflow** on the desired branch, or run
   `gh workflow run e2e-sandbox.yml --ref release/develop` (use the branch you want).
3. Watch the single `live-sandbox` job. The preflight command
   `PYTHONPATH=tests python -m e2e.livecheck preflight` fails the job with explicit messages
   before pytest if required secrets/variables are missing or invalid.
4. The live step runs `python -m pytest tests/e2e -m e2e_live -rs -q --junitxml=...`.
5. The post-run check `PYTHONPATH=tests python -m e2e.livecheck junit --path "$JUNIT_PATH" --expected 29`
   always runs: the job stays red unless there are exactly 29 testcases with 0 skipped,
   0 failed, and 0 errored. A healthy-looking run with 0 executed tests is never green.

## Local live mode and default offline behavior

Plain local `pytest tests/e2e` (without live configuration) collects all 29 tests and skips
them cleanly with the `CON-28/T-038` guard. Default CI still ignores `tests/e2e` and needs
no sandbox secrets.

To run live locally, export `CD_E2E_LIVE=1`, `CD_E2E_REQUIRE_LIVE=1`, and the env names from
the tables above (`CD_E2E_SANDBOX_OWNER`, `CD_E2E_GITHUB_TOKEN`, `CD_E2E_BOT_TOKEN`,
`CD_E2E_FORK_OWNER`, plus any optional overrides), then run:

```bash
PYTHONPATH=tests python -m e2e.livecheck preflight
python -m pytest tests/e2e -m e2e_live -rs -q --junitxml=/tmp/junit-e2e-sandbox.xml
PYTHONPATH=tests python -m e2e.livecheck junit --path /tmp/junit-e2e-sandbox.xml --expected 29
```

With `CD_E2E_REQUIRE_LIVE=1`, missing configuration or a missing sandbox resource (bot
token, fork owner, Dependabot PR/finding, and so on) makes the affected test **fail** with
an explicit reason instead of skipping. Without it, the same resource gaps skip with
`CON-28/T-038` and are never reported as passes.

## Cleanup and retention

- Fresh fixture repos created by `Sandbox.repo()` and forks created by `Sandbox.fork_repo()`
  are deleted best effort in session teardown. Forks are recorded before the fork-owner
  validation can raise, so misowned forks are also deleted.
- In a persistent repository (`CD_E2E_BOT_REPO`/`CD_E2E_MAIN_REPO`), the drivers track the
  comments, labels, branches and PRs they create. Seeding snapshots existing run ids so a
  stale completed run is ignored. Teardown deletes tracked comments, deletes remaining
  comments on created PRs, closes those PRs, and deletes created branches and labels, all
  best effort so one API failure never masks a test result. The persistent repository
  itself and the pre-existing Dependabot PR/run are never deleted or modified.
- Cleanup failures can leave a branch/PR/label in the persistent repo; remove leftovers
  manually if necessary. The JUnit artifact is retained for 14 days.

## Reading results and artifacts

- **Job log:** the preflight `ok:` line (non-secret fields only), pytest output and skip
  reasons, and the final JUnit `ok: 29/29 live sandbox tests executed with 0 skipped, 0
  failed, 0 errors` line.
- **Artifact:** `e2e-sandbox-junit` contains `junit-e2e-sandbox.xml`; download it from the
  workflow run's Artifacts section or with `gh run download <run-id> -n e2e-sandbox-junit`.
- **Failure interpretation:** preflight messages name missing configuration before pytest;
  JUnit check messages report total/passed/skipped/failed/error counts and require exactly
  29 passing testcases. Missing JUnit XML (for example after a preflight failure) also fails
  the check.
- **Live evidence:** official run `49951271027` on `main` at `6bc2a24` passed 29/29 with
  JUnit artifact `e2e-sandbox-junit`; setup facts and cleanup are recorded in
  `docs/RELEASE-LOG.md`. See `tests/unit/test_e2e_slice4.py` for the checked contract.
