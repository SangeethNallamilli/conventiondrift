# RELEASE-LOG.md: Set T and Set Q sandboxes (T-038 / CON-28, T-054 / CON-56, T-043 / CON-62)

**Status:** Set T provisioned; official live sandbox run passed 29/29 on `main` at `6bc2a24`. Set Q provisioned on 2026-12-17; QA soak handoff started, official release-candidate tag blocked by release prerequisites.
**Recorded:** 2026-12-17. No secret values or tokens are recorded in this document.

## Set T sandbox (T-038 / CON-28, T-054 / CON-56)

### Sandbox setup

| Resource | State |
|---|---|
| Sandbox account | `SangeethNallamilli` |
| Main repository | Public `SangeethNallamilli/e2e-main`; `main` at `b9cd9f4`; code scanning default setup enabled; Dependabot PR #1 open at head `af5719a`; green `pull_request` run `49926960297` |
| Benchmark repositories | Public `bench-10k` and `bench-500` |
| Fork owner / org | `conventiondrift-forks` |
| GitHub App | `conventiondrift-e2e-bot` (App ID `6251667`), installed on `e2e-main` only (installation ID `193716782`); private key held in the OpenBot Vault |

### Repository variables

| Variable | Value |
|---|---|
| `CD_E2E_SANDBOX_OWNER` | `SangeethNallamilli` |
| `CD_E2E_FORK_OWNER` | `conventiondrift-forks` |
| `CD_E2E_ACTION_REF` | `ec34d79a48764875a5be0d90a5092102f9be65c1` |
| `CD_E2E_TRANSPORT` | `token` |

### Repository secrets

Configured by name only: `CD_E2E_GITHUB_TOKEN` and `CD_E2E_BOT_TOKEN`. Values are never recorded here.

### Official live run

- **Workflow:** `.github/workflows/e2e-sandbox.yml`, event `workflow_dispatch`, manual and opt-in.
- **Commit:** `main` at `6bc2a24`.
- **Run:** [49951271027](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/49951271027), 2026-12-17T01:31-01:56Z.
- **Result:** 29 passed in 1494.90s; 0 skipped, 0 failed, 0 errors.
- **Live check:** `ok: 29/29 live sandbox tests executed with 0 skipped, 0 failed, 0 errors`.
- **JUnit artifact:** `e2e-sandbox-junit` (artifact ID `17071097359`), file `junit-e2e-sandbox.xml`: total=29, passed=29, skipped=0, failed=0, errored=0.

Default CI still excludes `tests/e2e`; the live workflow stays manual `workflow_dispatch` only. Local live runs set `CD_E2E_REQUIRE_LIVE=1` so missing configuration fails instead of skipping.

### Product and driver fixes live-verified

- **CON-104 (AC-N3.5):** PR #208, merged as release/develop `ec34d79`. The `pull_request_target` refusal is emitted on stderr naming `pull_request_target` and "not supported", exits 4, and performs zero writes.
- **CON-105 (AC-N3.10):** PR #208. The job summary shows the escaped hostile rule and causing path verbatim, with no active markup in the rendered comment and plain summary/SARIF.
- **CON-106 (AC-F10.1, AC-N3.3, AC-F6.11):** PR #208. SPEC Appendix A and the pinned template pass GitHub's automatic `GITHUB_TOKEN`; no configured repository or organization secrets are needed and `action.yml` is unchanged.
- **Test drivers:** PR #206 (`1bf7947`) fixed the CON-56 sandbox harness and PR #210 (`18843e7`) filtered GitHub's runner-generated step-failure annotation so the AC-N3.5 driver asserts only product annotations, comments and writes.
- **Promotions:** `1bf7947` to `main` `30fcb2e` (PR #207); `ec34d79` to `main` `11bc845` (PR #209); `18843e7` to `main` `6bc2a24` (PR #211).
- **CI:** release/develop push CI green on `18843e7` (run `49942270252`); `main` push CI green on `6bc2a24` (run `49944845422`).

### Fixture cleanup

Verified after the official run:

- `e2e-main` has only the branches `main` and `dependabot/pip/idna-3.22`, only PR #1 open, and 0 comments.
- Zero `cd-e2e-*` repositories remain under the sandbox user and under `conventiondrift-forks`.

## Set Q sandbox (T-043 / CON-62)

**Provisioned:** 2026-12-17 (owner-approved U2 provisioning; public repositories only).
**Recorded:** 2026-12-17. No secret values or tokens are recorded in this document.
**Verification:** read-only GitHub API checks were run before and after creation and fork; a local snapshot was kept uncommitted outside this repository.

### Repositories

| Resource | URL | Visibility / default branch | Created (UTC) | Initial `main` commit | Contents |
|---|---|---|---|---|---|
| `qa-history` | https://github.com/SangeethNallamilli/qa-history | Public / `main` | 2026-12-17T16:50:13Z | `2542dd9c070b39410bc6a04813213e1ab2c56daf` | `README.md` only |
| `qa-matrix` | https://github.com/SangeethNallamilli/qa-matrix | Public / `main` | 2026-12-17T16:50:26Z | `8558fdc0ceb0a52e2006104a5bd26d6e93c9612a` | `README.md` only |
| `qa-fresh` | https://github.com/SangeethNallamilli/qa-fresh | Public / `main` | 2026-12-17T16:50:32Z | `c9ead77fe56df2293dd0d4a714d1257f693bc219` | `README.md` only |
| `qa-fresh` fork | https://github.com/conventiondrift-forks/qa-fresh | Public fork / `main` | 2026-12-17T16:50:58Z | `c9ead77fe56df2293dd0d4a714d1257f693bc219` | `README.md` only; parent/source `SangeethNallamilli/qa-fresh` |

All four repositories were created public with GitHub defaults and an auto-initialized `README.md` on `main`; no optional settings were added.

### QA soak handoff (Q-7 / AC-F4.2)

- **Release-candidate commit:** `629fbc5a2d61a2d32b45932174ab7ead1e43f19b` (latest promoted `main`, PR #243 merge commit, merged 2026-12-17T17:08:34Z).
- **Official release-candidate tag:** not created at the 2026-12-17 handoff (blocked then by `0.1.0.dev0`, no tag ruleset or `release` environment, and no published PyPI package). Later the `0.1.0` version/changelog bump merged and was promoted to `main` `987470a8`; on 2026-12-19 the protected annotated `v0.1.0` tag was created at that commit and `release.yml` run `50423429799` built and verified the draft release artifacts (see Release artifact build below). Nothing has been published to PyPI or Marketplace.
- **`qa-history` repository created_at (UTC):** `2026-12-17T16:50:13Z` (repository creation time; distinct from the handoff time below).
- **Soak handoff timestamp (UTC):** `2026-12-17T17:10:52Z` (recorded after the release-candidate commit merged at 2026-12-17T17:08:34Z).
- **Earliest release-gate date:** `2026-12-27` (at least 10 calendar days after the handoff on 2026-12-17; exactly 10×24 h after handoff is `2026-12-27T17:10:52Z`). This assumes QA records the first F4.2 run at the handoff/RC commit on 2026-12-17; if the first QA run lands later, the earliest gate date moves with that run.
- **First F4.2 run:** handed to QA at the handoff timestamp `2026-12-17T17:10:52Z`; no live workflow was dispatched by DevOps and the QA run URL is pending QA. `qa-history` is left README-only and untouched for the soak pending the missing `E2E-SANDBOX-PLAN.md §4 step 6/§7` and `QA-PLAN.md` fixture recipe.

### `qa-fresh` and fork: unconfigured verification (2026-12-17)

Verified read-only on both `SangeethNallamilli/qa-fresh` and `conventiondrift-forks/qa-fresh` after fork creation:

- Actions secrets: `total_count: 0`; Actions variables: `total_count: 0`.
- Repository rulesets: none; branch protection on `main`: 404 "Branch not protected"; environments: `total_count: 0`.
- Webhooks: none; deploy keys: none; topics: none; description/homepage: null; collaborators: owner only.
- Actions defaults unchanged (enabled, allowed actions `all`, SHA-pinning not required); `main` has the README-only initial commit and no workflows directory.
- `conventiondrift-forks/qa-fresh` has GitHub's default fork setting `has_issues=false`; no setting was changed. No secrets, variables, workflows, egress workflow, or extra repository settings were added. QA owns the README-only AC-F10.2 run.

### Release-tag setup and status (updated 2026-12-19)

The release-tag requirements from `RELEASING.md` and `.github/workflows/release.yml`, with current status:

1. `src/conventiondrift/__init__.py` is bumped to the final version `0.1.0`, with `CHANGELOG.md` updated, merged into `release/develop` and promoted to `main` `987470a8`; `verify` accepts only final `vX.Y.Z` and `scripts/ci/build_release.py check-tag` requires `v<version>`.
2. A tag ruleset protecting `refs/tags/v*` (block updates/deletions, restrict tag creation to release managers): active `release-tags-protected` ruleset id `29879409` covers `refs/tags/v*` with creation, update and deletion rules; repository-admin role bypass (`actor_id: 5`, `bypass_mode: always`) lets release managers bypass it, and `github.ref_protected` must still be true at tag-push time. Existing branch rulesets `main-merge-only` (id `28142725`) and `release-develop-squash-only` (id `27675422`) are unchanged.
3. A `release` environment with required reviewers and deployment tag policy `v*.*.*`: created with id `31252041654`, required reviewer `SangeethNallamilli` (user id `355671903`, `prevent_self_review: false`), custom tag deployment policy `v*.*.*` (id `71519920`), `can_admins_bypass: true`, and zero secrets or variables; the existing `copilot` environment is unchanged.
4. For PyPI publication later (not part of this provisioning): the PyPI trusted publisher for `conventiondrift` (`owner SangeethNallamilli`, repository `conventiondrift`, workflow `release.yml`, environment `release`).

**Release artifact build (2026-12-19):** with explicit owner approval, annotated tag `v0.1.0` was created at `main` `9874708803015be0820e8645efafaabcc5f8739` (2026-12-19T01:10:33Z). `release.yml` run `50423429799` completed SUCCESS: protected-tag verify, six native matrix builds, build/verify/attest and draft release succeeded; `publish-pypi` was skipped. The draft GitHub release `v0.1.0` remains `isDraft=true` with `attestation.json`, `SHA256SUMS`, `release-manifest.json`, wheel, sdist and `conventiondrift-action-0.1.0.zip` (SHA256 `096ee9b7d6fbb8a401a89efe2f1f65eadace77cc07805d2bfcd5d2743b1e7335`; manifest commit `987470a8`; source tree SHA256 `081bccd6c7dbcab38ead8b018ed1f9a41a132094fde9ce92fc716a8b3faae809`; six-platform native members including `native/linux-x86_64`). No PyPI publish, public release publication or Marketplace change was performed; the PyPI trusted publisher and publication remain manual release-gate work.

**T-040 sandbox absolute benchmark (2026-12-19):** executed against the released native archive in `bench-500` (run `50423923113`) and `bench-10k` (runs `50424254358` B10k and `50425336281` E.12), five fresh `ubuntu-latest` jobs each with native modules verified. B500 passed 5/5 (walls 5.197-7.776 s <15 s, stages within 125%). B10k walls 38.427-51.108 s all under 60 s, but 3/5 failed the unchanged `head-analyze` 31.25 s ceiling (2/5 pass). E.12 failed 0/5 (three walls >=60 s, all five `base-analyze` 10.073-18.650 s >6.25 s, two `head-analyze` also over ceiling; expected finding matched). No budgets, tolerances or retry rules changed. T-040 remains failed/open for remediation; full evidence is in `docs/PERFORMANCE.md`.

### Minimal-shape assumptions and deviations

`E2E-SANDBOX-PLAN.md §4 step 6 / §7`, `QA-PLAN.md` and `QA-REPORT.md` are absent from the workspace and Linear documents. Per Manager/owner direction, Set Q was provisioned with the minimal shapes supported by CON-62, `docs/PLAN.md` T-043 and `docs/TRACEABILITY.md`:

- **Assumption:** an initialized public repository with a default `main` branch and a `README.md` is the minimal usable Set Q repository shape; no matrix definitions, historical fixture commits/PRs, QA workflow files, or egress Modes A/B workflow were invented.
- **Deviation:** `qa-history` has only its initial README commit and no seeded AC-F4.2 PR/fixture; QA must create/run the F4.2 fixture once the missing plan recipe is supplied. The soak handoff timestamp and RC commit are recorded here; first run evidence URL stays pending QA.
- **Deviation:** `qa-matrix` has no configured OS/Python matrix or workflow; its matrix shape must come from the missing plan text.
- **Not configured:** `qa-fresh` and its fork remain completely unconfigured for QA's README-only AC-F10.2 run. `egress-audit.yml` Modes A/B were not added (only on QA request per T-043).
- **Set T state for T-040 (2026-12-19):** `e2e-main` remains untouched at `b9cd9f49a2b48666fc16b88ce1f0f6e4eab49598`. `bench-10k` main is `da50c60550a08c4ffdfb63df6651a50deace8ede` with read-only archive branch `bench-action-v0.1.0-987470a8` at `5fe7369f8922710cba7b1bf93e25c7335469b446`, PR #1 `bench-pr` at `e159c8e50227ed229316d7f201be53c450fbd2a2`, PR #2 `bench-pr-5000` at `e96618faf9a4dde809662988bdb4efa003661862`. `bench-500` main is `3baeb47b4a00638b406f029857c6984459a50745` with archive branch at `5483236d9518022e9325634cec7d764ef7459347` and PR #1 `bench-pr` at `ed353b67d5f758b2b56f71a6e5985dc22ce49a2b`. These updates were made only for the owner-approved T-040 archive benchmark; no secrets or variables were added.
