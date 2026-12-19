# QA-REPORT.md: QA evidence record (TEMPLATE — ALL RESULTS PENDING / NOT RUN)

**Status:** TEMPLATE ONLY, 2026-12-18. Draft for owner/QA review. **No QA scenario or
benchmark has a recorded result in this report; every entry is `PENDING / not run` and
nothing in this file is `PASS`.** Do not treat this template as evidence that any acceptance
criterion passed.

**Owner:** QA / Verifier. **Release authorization:** Manager (not QA).

**Truth rules for this report:**

- Record only real observed results on a named candidate commit/tag and Action ref. Never
  fabricate numbers, copy expected values as observed results, or copy local developer
  timings or TE/DevOps historical runs as QA passes.
- Before a run, the field is `PENDING / not run` (or `BLOCKED` with the blocker). Only an
  actual run with evidence can become `PASS`, `FAIL` or `BLOCKED`.
- Every result names: AC ID, QA scenario, UTC time, candidate commit/tag, Action ref full
  SHA, environment/runner, repository/PR/workflow run URL/ID, artifact SHA-256 where
  applicable, exact command/steps, expected result from `docs/SPEC.md`, observed result and
  outcome.
- Never write secret values, tokens, PATs, private keys or credentials in this report or in
  evidence links. Do not paste raw environment dumps or logs containing tokens.
- A `FAIL` is recorded immediately with a defect entry and evidence; it is never overwritten
  or hidden by a later pass. Retests append a new result and reference the defect.
- This report does not merge, tag, publish or change settings. `docs/QA-PLAN.md` defines the
  scenarios; `docs/E2E-SANDBOX-PLAN.md` drafts the Set Q and egress procedures.

## 1. Report control and recommendation

| Field | Value |
|---|---|
| QA-PLAN.md revision / commit | PENDING (draft for review on `docs/qa-release-plan-drafts`) |
| Candidate release version | PENDING |
| Candidate commit / tag (full SHA) | PENDING |
| Action ref tested (full SHA; frozen) | PENDING |
| QA environment / runner image | PENDING |
| First QA run (UTC) | PENDING |
| Last report update (UTC) | PENDING |
| QA overall recommendation (`PASS` / `FAIL` / `BLOCKED`) | PENDING — no scenarios run |
| QA sign-off / date | PENDING |
| Manager release-gate decision / date | PENDING (Manager-owned; not QA) |

**Template state:** 144 acceptance criteria `PENDING / not run`; 0 recorded `PASS`; 0
recorded `FAIL`; 0 recorded `BLOCKED` outcomes (blockers and prerequisites are listed in §7).

## 2. Candidate, environment and evidence sources

| Item | Value / evidence |
|---|---|
| Repository under test | `SangeethNallamilli/conventiondrift` |
| Candidate commit/tag | PENDING for QA acceptance (`v0.1.0` tag exists at `main` `987470a8`, created 2026-12-19) |
| Required CI run on exact candidate head | PENDING (run URL not recorded in this template) |
| Release artifacts / checksums / attestation | Draft `v0.1.0` release artifacts recorded 2026-12-19 (release run `50423429799`; `docs/RELEASE-LOG.md`); QA verification PENDING |
| Local / CI command transcript or report | PENDING |
| Set T historical TE evidence (context only, not QA result) | Official live run `49951271027` on `main` at `6bc2a24`: 29/29 passed, 0 skipped/failed/errored (`docs/RELEASE-LOG.md`) |
| Engineering benchmark record (context only, not QA result) | `docs/PERFORMANCE.md`; records hosted CON-59 project-CI bench green in run `50257807816` attempt 2 at `0412be83` (14/14, five-run `main` baseline ready), and T-040 sandbox absolute benchmark FAILED unchanged stage budgets on 2026-12-19; QA acceptance PENDING |

## 3. Set Q sandbox record and soak status (AC-F4.2 / S-07)

### 3.1 Recorded provisioning state (CON-62, setup facts, not QA results)

| Resource | Recorded state |
|---|---|
| `SangeethNallamilli/qa-history` | Public, default `main`, created `2026-12-17T16:50:13Z`, initial main `2542dd9c070b39410bc6a04813213e1ab2c56daf`, README-only, unconfigured at provisioning |
| `SangeethNallamilli/qa-matrix` | Public, default `main`, created `2026-12-17T16:50:26Z`, initial main `8558fdc0ceb0a52e2006104a5bd26d6e93c9612a`, README-only, no matrix/workflow configured |
| `SangeethNallamilli/qa-fresh` | Public, default `main`, created `2026-12-17T16:50:32Z`, initial main `c9ead77fe56df2293dd0d4a714d1257f693bc219`, README-only, verified unconfigured |
| `conventiondrift-forks/qa-fresh` | Public fork, created `2026-12-17T16:50:58Z`, same `main` `c9ead77f...`, README-only, verified unconfigured; parent/source `SangeethNallamilli/qa-fresh` |
| Recorded handoff | QA soak handoff `2026-12-17T17:10:52Z`; release-candidate commit `629fbc5a2d61a2d32b45932174ab7ead1e43f19b` (PR #243 merge, merged `2026-12-17T17:08:34Z`) |
| Recorded earliest gate estimate | `2026-12-27`; exact 10×24 h after handoff is `2026-12-27T17:10:52Z`, only if first F4.2 run lands at handoff/RC commit on 2026-12-17; see §3.2 for actual status |

### 3.2 Real AC-F4.2 soak record (every run/result PENDING / not run)

Fixture recipe is proposed in `docs/QA-PLAN.md` §4.1 and `docs/E2E-SANDBOX-PLAN.md` §6.4
and is **TBD-owner/QA**. No fixture has been seeded and no live QA workflow has been
dispatched in `qa-history`; `qa-history` remained README-only at the recorded handoff.

| Checkpoint / required evidence | Recorded value | Evidence URL / artifact |
|---|---|---|
| First actual F4.2 QA run (run 1) | PENDING / not run | — |
| Run 1 UTC timestamp | PENDING | — |
| Run 1 candidate / Action ref (full SHA) | PENDING | — |
| PR number, head SHA and head commit date | PENDING | — |
| Run 1 base branch SHA, merge commit SHA and date | PENDING | — |
| Run 1 JSON report and step summary | PENDING | — |
| Wait between run 1 and run 2 (must be at least 10×24 h wall-clock time) | PENDING | — |
| Base branch gains a new commit between runs; PR head SHA/date unchanged | PENDING | — |
| GitHub re-creates the PR merge commit with a new date after base advance | PENDING | — |
| Run 2 UTC timestamp / URL | PENDING / not run | — |
| Run 2 Action ref, base/head/merge SHAs and dates | PENDING | — |
| Run 2 JSON report and step summary | PENDING | — |
| Both runs report the same window end = PR head commit's date | PENDING | — |
| Identical recent adherence for every rule (head and base) across both runs | PENDING | — |
| No-relevant-code PR: base and head use same window end and no rule verdict differs because of the window | PENDING | — |
| Earliest release-gate date from actual first run UTC timestamp | PENDING (not anchored by a run; handoff estimate `2026-12-27T17:10:52Z` is conditional only) | — |
| **S-07 / AC-F4.2 overall result** | **PENDING / not run** | — |

## 4. QA scenario results

One row per QA scenario from `docs/QA-PLAN.md` §4. Scenario IDs match the QA scenario column
in `docs/TRACEABILITY.md` §2. **All are PENDING / not run in this template.** The AC-level
ledger is Appendix A.

| Scenario | Focus | ACs (count; shared ACs noted) | Result | Evidence | Defect / blocker |
|---|---|---|---|---|---|
| S-01 | First-run setup, permissions, secrets and README-only AC-F10.2 | 6 | PENDING / not run | — | AC-F10.2 waits on published `v1`; Set Q `qa-fresh` unconfigured |
| S-02 | Discovery and scope | 5 | PENDING / not run | — | — |
| S-03 | Deterministic extraction and mapping | 9 | PENDING / not run | — | — |
| S-04 | All eight checkers and counting rules | 12 | PENDING / not run | — | — |
| S-05 | Static analysis safety (no execution/import) | 2 | PENDING / not run | — | — |
| S-06 | Verdict engine and window basics | 12 | PENDING / not run | — | — |
| S-07 | Real 10-day AC-F4.2 soak in `qa-history` | 1 | PENDING / not run | — | Fixture recipe TBD-owner/QA; no live run dispatched |
| S-08 | Shallow clone / head-only | 3 | PENDING / not run | — | — |
| S-09 | PR findings, comment and sticky behavior | 20 (+ shared AC-E.22) | PENDING / not run | — | — |
| S-10 | Tone, exact snapshot and determinism | 3 | PENDING / not run | — | — |
| S-11 | Reports, SARIF, annotations and large outputs | 6 (+ shared AC-E.12) | PENDING / not run | — | — |
| S-12 | Pass/fail policy (`fail-on`) | 5 | PENDING / not run | — | — |
| S-13 | Fault injection harness-only (D-PM-20) | 2 | PENDING / not run | — | QA cites TE harness evidence when recorded |
| S-14 | `suggest-precedence` | 2 | PENDING / not run | — | — |
| S-15 | Configuration, ignores, outputs and skips | 13 | PENDING / not run | — | — |
| S-16 | Hostile input, bounds, escaping and non-UTF-8 | 9 | PENDING / not run | — | — |
| S-17 | Fork, bot, draft and trigger security | 6 (+ shared AC-E.22) | PENDING / not run | — | AC-N3.15 artifact half release-time |
| S-18 | Egress and no telemetry | 3 | PENDING / not run | — | Set Q egress Modes A/B not configured; optional on QA request |
| S-19 | Accuracy evaluation | 5 | PENDING / not run | — | — |
| S-20 | Performance and regression benchmarks | 3 (+ shared AC-E.12) | PENDING / not run | — | `docs/PERFORMANCE.md`: hosted CON-59 project-CI bench green 2026-12-18; T-040 sandbox absolute benchmark FAILED stage budgets 2026-12-19; QA acceptance PENDING |
| S-21 | Compatibility matrix | 2 | PENDING / not run | — | `qa-matrix` matrix rows TBD-owner/QA; README-only now |
| S-22 | Conflicts, no code and no Python files | 3 | PENDING / not run | — | — |
| S-23 | Release deliverables and artifacts | 10 | PENDING / not run | — | Release-time items pending (see §7) |

## 5. Performance and benchmark records (every run/result PENDING / not run)

**Method and limits (from `docs/SPEC.md`, `TEST-STRATEGY.md` §4 and `docs/PLAN.md` benchmark
rulings):** B10k and B500 each use 5 fresh `ubuntu-latest` jobs, and every run must be under
the hard limit (B10k/AC-E.12 60 s; B500 15 s). Per-stage budgets and the 125% tolerance in
`tests/bench/benchlib.py` also apply; B10k budgets are startup 2 s, discover 4 s,
head-analyze 25 s, base-analyze 5 s, history 6 s, report 3 s; B500 budgets are 1 s, 1 s,
4 s, 1 s, 2 s, 2 s. AC-N2.3 fails a PR when either B10k or B500 is more than 20% slower by
median than the last 5 successful `main` bench runs (or if the baseline is missing, expired
or inconsistent). These are approved limits, not results.

**Recorded context (not QA acceptance):** at the base of this draft `docs/PERFORMANCE.md`
recorded T-034/CON-59 as not hosted-green and the five-run `main` baseline as missing. It
now records the hosted project-CI bench green in run `50257807816` attempt 2 at `0412be83`
(14/14, five-run `main` baseline ready for AC-N2.3) and the T-040 sandbox absolute benchmark
on the released `v0.1.0` archive FAILED unchanged stage budgets on 2026-12-19. Those remain
engineering evidence only; no QA benchmark run has been recorded here.

### 5.1 AC-N2.1: B10k Action wall-clock (every run PENDING / not run)

| Run | UTC timestamp | Candidate commit/tag | Action ref | Runner | Wall clock s (limit <60) | Per-stage budgets within 125% tolerance? | Outcome | Evidence |
|---|---|---|---|---|---|---|---|---|
| 1 | PENDING | PENDING | PENDING | `ubuntu-latest` | PENDING | PENDING | PENDING / not run | — |
| 2 | PENDING | PENDING | PENDING | `ubuntu-latest` | PENDING | PENDING | PENDING / not run | — |
| 3 | PENDING | PENDING | PENDING | `ubuntu-latest` | PENDING | PENDING | PENDING / not run | — |
| 4 | PENDING | PENDING | PENDING | `ubuntu-latest` | PENDING | PENDING | PENDING / not run | — |
| 5 | PENDING | PENDING | PENDING | `ubuntu-latest` | PENDING | PENDING | PENDING / not run | — |

**AC-N2.1 result:** PENDING / not run. Record median/range and whether every run is under
60 s only after real hosted runs.

### 5.2 AC-N2.2: B500 Action wall-clock (every run PENDING / not run)

| Run | UTC timestamp | Candidate commit/tag | Action ref | Runner | Wall clock s (limit <15) | Per-stage budgets within 125% tolerance? | Outcome | Evidence |
|---|---|---|---|---|---|---|---|---|
| 1 | PENDING | PENDING | PENDING | `ubuntu-latest` | PENDING | PENDING | PENDING / not run | — |
| 2 | PENDING | PENDING | PENDING | `ubuntu-latest` | PENDING | PENDING | PENDING / not run | — |
| 3 | PENDING | PENDING | PENDING | `ubuntu-latest` | PENDING | PENDING | PENDING / not run | — |
| 4 | PENDING | PENDING | PENDING | `ubuntu-latest` | PENDING | PENDING | PENDING / not run | — |
| 5 | PENDING | PENDING | PENDING | `ubuntu-latest` | PENDING | PENDING | PENDING / not run | — |

**AC-N2.2 result:** PENDING / not run. Record median/range and whether every run is under
15 s only after real hosted runs.

### 5.3 AC-N2.3: benchmark regression gate (PENDING / not run)

| Item | Run URL | Commit | Median B10k (s) | Median B500 (s) | Status |
|---|---|---|---|---|---|
| Main baseline run 1 of 5 | PENDING | PENDING | PENDING | PENDING | PENDING |
| Main baseline run 2 of 5 | PENDING | PENDING | PENDING | PENDING | PENDING |
| Main baseline run 3 of 5 | PENDING | PENDING | PENDING | PENDING | PENDING |
| Main baseline run 4 of 5 | PENDING | PENDING | PENDING | PENDING | PENDING |
| Main baseline run 5 of 5 | PENDING | PENDING | PENDING | PENDING | PENDING |
| PR benchmark comparison (PR median vs baseline median; fail if >20% slower) | PENDING | PENDING | PENDING | PENDING | PENDING / not run |

**AC-N2.3 result:** PENDING / not run. Do not record a pass until the 5-run successful main
baseline exists and the PR comparison has actually completed.

### 5.4 AC-E.12: large-PR timing (shared S-11 / S-20; every run PENDING / not run)

| Run | UTC timestamp | Candidate commit/tag | Action ref | Runner | Wall clock s (B10k limit <60) | Findings match expected labeled set? | Outcome | Evidence |
|---|---|---|---|---|---|---|---|---|
| 1 | PENDING | PENDING | PENDING | `ubuntu-latest` | PENDING | PENDING | PENDING / not run | — |
| 2 | PENDING | PENDING | PENDING | `ubuntu-latest` | PENDING | PENDING | PENDING / not run | — |
| 3 | PENDING | PENDING | PENDING | `ubuntu-latest` | PENDING | PENDING | PENDING / not run | — |
| 4 | PENDING | PENDING | PENDING | `ubuntu-latest` | PENDING | PENDING | PENDING / not run | — |
| 5 | PENDING | PENDING | PENDING | `ubuntu-latest` | PENDING | PENDING | PENDING / not run | — |

**Additional bench checks (for example near-cap discovery):** PENDING / not run; record only
if QA/Manager include them in acceptance, with method and observed data.

### 5.5 Performance acceptance summary

| AC | Result | Evidence |
|---|---|---|
| AC-N2.1 | PENDING / not run | — |
| AC-N2.2 | PENDING / not run | — |
| AC-N2.3 | PENDING / not run | — |
| AC-E.12 (timing half) | PENDING / not run | — |

## 6. Manual checks and release-time QA records

### 6.1 AC-F10.2: README-only setup (QA-owned, release-time) — PENDING / blocked

| Record field | Value |
|---|---|
| Result (`PASS` / `FAIL` / `BLOCKED`) | PENDING / BLOCKED until final README and published `v1` exist |
| QA environment (clean, only public README) | PENDING |
| `qa-fresh` initial state verified unconfigured read-only | PENDING (re-verify before run) |
| Reader actions using only the public README | PENDING |
| PR reproducing AC-F5.1 in the fresh repo | PENDING |
| Observed check completion | PENDING |
| Observed comment structure: header line, finding block, suggested-fix diff, count line (AC-F6.7) | PENDING |
| Anything needed beyond README (files, secrets, settings, help) | PENDING |
| Evidence URL / screenshot / artifact hash | PENDING |
| What the reader did and what was observed (narrative) | PENDING |

**Blocker at template time:** README quickstart targets
`SangeethNallamilli/conventiondrift@v1` and states `v1` is not published yet; the official
`vX.Y.Z` tag has not been created (see §7). `qa-fresh` and its fork are
unconfigured. Do not record PASS until the README-only run actually completes with the
required comment structure.

### 6.2 Manual checklist items (PM and QA at release) — PENDING

| AC | Manual check | Result | Evidence / note |
|---|---|---|---|
| AC-R.5 | README "What it does not do / known limits", "How this compares", Security section and required content | PENDING | PM and QA at release; see `tests/manual/CHECKLIST.md` |
| AC-R.6 | Docs pages, quickstart, how-tos, full reference, how-it-works, troubleshooting and SC-2.37 items | PENDING | PM and QA at release; see `tests/manual/CHECKLIST.md` |

## 7. Release-time prerequisites and blockers (status to re-verify; no settings changed here)

| Prerequisite | Recorded status (updated 2026-12-19; handoff history noted) | Needed for | Verification owner | Status in this report |
|---|---|---|---|---|
| Final version bump from `0.1.0.dev0` to `v0.1.0` (package and CHANGELOG) | Done and promoted to `main` `987470a8` (PR #262 merge commit `3fc58c23f6c25de2219c10a64c9dff5eefe31421`, promotion merges `7438fa76` and `987470a8`): `__version__` and `CHANGELOG.md` are `0.1.0`; recorded in `docs/RELEASE-LOG.md` | Official tag, release artifacts, AC-R.9 | RD | Recorded done (`main` `987470a8`); QA sign-off PENDING |
| Tag ruleset protecting `refs/tags/v*` | Recorded in `docs/RELEASE-LOG.md` as active on `refs/tags/v*` (`release-tags-protected`, id `29879409`) with admin bypass; not independently re-verified here | `release.yml` verify / `github.ref_protected` | RD / owner | PENDING (recorded configured; re-verify at release) |
| `release` environment with required reviewers and protected tag policy | Recorded in `docs/RELEASE-LOG.md` as created (id `31252041654`) with required reviewer and custom tag policy `v*.*.*`, zero secrets; not independently re-verified here | Protected PyPI publish job | RD / owner | PENDING (recorded configured; re-verify at release) |
| PyPI trusted publisher for `conventiondrift` | Package unpublished (PyPI returned 404 at handoff); publisher pending/private settings not anonymously verifiable | Later PyPI publish path | RD / owner | PENDING / blocked |
| Official protected final `v0.1.0` tag, draft release, `SHA256SUMS`, release manifest, Sigstore attestation | Created 2026-12-19: annotated tag `v0.1.0` at `main` `987470a8`; `release.yml` run `50423429799` SUCCESS; draft release `isDraft=true` with `attestation.json`, `SHA256SUMS`, `release-manifest.json`, wheel, sdist and Action archive SHA256 `096ee9b7d6fbb8a401a89efe2f1f65eadace77cc07805d2bfcd5d2743b1e7335`; no PyPI or Marketplace publication | AC-N3.12, AC-N3.15 artifact half, AC-R.9 | RD / owner / SR | Recorded built/draft (no publication); release-gate/QA sign-off PENDING |
| Published `v1` release tag for the public README quickstart | README states `v1` not published yet | AC-F10.2 README-only run | Owner / RD | PENDING / blocked |
| 5 successful `main` bench runs for AC-N2.3 baseline | Ready: five successful `main` bench runs recorded on `main` `7438fa76`; regression gate green in hosted bench run `50257807816` attempt 2 at `0412be83` (`docs/PERFORMANCE.md`) | AC-N2.3 | RD | Recorded green; QA sign-off PENDING |
| Security Reviewer final sign-off | Not recorded in this template | Release gate | SR | PENDING |
| Docs and CHANGELOG checked against real software | Not recorded in this template | Release gate | Technical Writer / Manager | PENDING |
| AC-R.4 at least 5 open public "good first issue" issues | Not verified here; any public issue creation needs explicit owner approval | Release deliverables | Owner / Manager | PENDING |

Do not mark the release gate passed from this template. QA records results; the Manager
records the release decision once every prerequisite and AC is actually verified.

## 8. Defects, deviations and waivers

No QA defects recorded yet: every scenario and benchmark is `PENDING / not run`.

| Defect ID | Severity | AC / scenario | Candidate commit/tag | Expected | Actual | Evidence | Status |
|---|---|---|---|---|---|---|---|
| — | — | — | — | — | — | — | No entries |

**Deviations / waivers:** none recorded. Thresholds and budgets cannot be lowered; any
approved deviation must be recorded by the owner with its decision reference and must not be
written up as a pass.

## 9. Revision history

| Revision | Date (UTC) | Author | Change | Status |
|---|---|---|---|---|
| 0 | 2026-12-18 | QA docs draft | Initial template; all 144 AC results PENDING / not run; no benchmark or soak results recorded | DRAFT / not approved |

## Appendix A: acceptance-criteria result ledger (all PENDING / not run)

Every acceptance criterion from `docs/SPEC.md` with its QA scenario from
`docs/TRACEABILITY.md` §2. Replace `PENDING / not run` only with actual observed evidence as
defined in §1 and `docs/QA-PLAN.md` §3.

<!-- AC_LEDGER_START -->
| AC | QA scenario | QA result | Evidence / notes |
|---|---|---|---|
| AC-F1.1 | S-02 | PENDING / not run | — |
| AC-F1.2 | S-02 | PENDING / not run | — |
| AC-F1.3 | S-02 | PENDING / not run | — |
| AC-F1.4 | S-01 | PENDING / not run | — |
| AC-F2.1 | S-18 | PENDING / not run | — |
| AC-F2.2 | S-03 | PENDING / not run | — |
| AC-F2.3 | S-03 | PENDING / not run | — |
| AC-F2.4 | S-03 | PENDING / not run | — |
| AC-F2.5 | S-03 | PENDING / not run | — |
| AC-F2.6 | S-03 | PENDING / not run | — |
| AC-F2.7 | S-03 | PENDING / not run | — |
| AC-F2.8 | S-03 | PENDING / not run | — |
| AC-F3.1 | S-04 | PENDING / not run | — |
| AC-F3.2 | S-04 | PENDING / not run | — |
| AC-F3.3 | S-04 | PENDING / not run | — |
| AC-F3.4 | S-04 | PENDING / not run | — |
| AC-F3.5 | S-04 | PENDING / not run | — |
| AC-F3.6 | S-04 | PENDING / not run | — |
| AC-F3.7 | S-04 | PENDING / not run | — |
| AC-F3.8 | S-04 | PENDING / not run | — |
| AC-F3.9 | S-04 | PENDING / not run | — |
| AC-F3.10 | S-05 | PENDING / not run | — |
| AC-F3.11 | S-04 | PENDING / not run | — |
| AC-F3.12 | S-04 | PENDING / not run | — |
| AC-F3.13 | S-15 | PENDING / not run | — |
| AC-F3.14 | S-04 | PENDING / not run | — |
| AC-F4.1 | S-06 | PENDING / not run | — |
| AC-F4.2 | S-07 | PENDING / not run | — |
| AC-F4.3 | S-06 | PENDING / not run | — |
| AC-F4.4 | S-06 | PENDING / not run | — |
| AC-F4.5 | S-06 | PENDING / not run | — |
| AC-F4.6 | S-06 | PENDING / not run | — |
| AC-F4.7 | S-06 | PENDING / not run | — |
| AC-F4.8 | S-03 | PENDING / not run | — |
| AC-F4.9 | S-09 | PENDING / not run | — |
| AC-F4.10 | S-06 | PENDING / not run | — |
| AC-F4.11 | S-08 | PENDING / not run | — |
| AC-F4.12 | S-08 | PENDING / not run | — |
| AC-F4.13 | S-06 | PENDING / not run | — |
| AC-F4.14 | S-06 | PENDING / not run | — |
| AC-F4.15 | S-06 | PENDING / not run | — |
| AC-F5.1 | S-09 | PENDING / not run | — |
| AC-F5.2 | S-09 | PENDING / not run | — |
| AC-F5.3 | S-09 | PENDING / not run | — |
| AC-F5.4 | S-09 | PENDING / not run | — |
| AC-F5.5 | S-09 | PENDING / not run | — |
| AC-F5.6 | S-09 | PENDING / not run | — |
| AC-F5.7 | S-09 | PENDING / not run | — |
| AC-F6.1 | S-09 | PENDING / not run | — |
| AC-F6.2 | S-09 | PENDING / not run | — |
| AC-F6.3 | S-09 | PENDING / not run | — |
| AC-F6.4 | S-09 | PENDING / not run | — |
| AC-F6.5 | S-09 | PENDING / not run | — |
| AC-F6.6 | S-10 | PENDING / not run | — |
| AC-F6.7 | S-10 | PENDING / not run | — |
| AC-F6.8 | S-09 | PENDING / not run | — |
| AC-F6.9 | S-11 | PENDING / not run | — |
| AC-F6.10 | S-11 | PENDING / not run | — |
| AC-F6.11 | S-11 | PENDING / not run | — |
| AC-F6.12 | S-11 | PENDING / not run | — |
| AC-F6.13 | S-11 | PENDING / not run | — |
| AC-F7.1 | S-12 | PENDING / not run | — |
| AC-F7.2 | S-12 | PENDING / not run | — |
| AC-F7.3 | S-12 | PENDING / not run | — |
| AC-F7.4 | S-13 (D-PM-20) | PENDING / not run | — |
| AC-F8.1 | S-14 | PENDING / not run | — |
| AC-F8.2 | S-14 | PENDING / not run | — |
| AC-F9.1 | S-12 | PENDING / not run | — |
| AC-F9.2 | S-02 | PENDING / not run | — |
| AC-F9.3 | S-15 | PENDING / not run | — |
| AC-F9.4 | S-15 | PENDING / not run | — |
| AC-F9.5 | S-15 | PENDING / not run | — |
| AC-F9.6 | S-06 | PENDING / not run | — |
| AC-F9.7 | S-15 | PENDING / not run | — |
| AC-F9.8 | S-15 | PENDING / not run | — |
| AC-F9.9 | S-15 | PENDING / not run | — |
| AC-F9.10 | S-15 | PENDING / not run | — |
| AC-F9.11 | S-15 | PENDING / not run | — |
| AC-F9.12 | S-15 | PENDING / not run | — |
| AC-F9.13 | S-15 | PENDING / not run | — |
| AC-F9.14 | S-15 | PENDING / not run | — |
| AC-F9.15 | S-12 | PENDING / not run | — |
| AC-F10.1 | S-01 | PENDING / not run | — |
| AC-F10.2 | S-01 | PENDING / not run | — |
| AC-N1.1 | S-19 | PENDING / not run | — |
| AC-N1.2 | S-19 | PENDING / not run | — |
| AC-N1.3 | S-19 | PENDING / not run | — |
| AC-N1.4 | S-19 | PENDING / not run | — |
| AC-N1.5 | S-19 | PENDING / not run | — |
| AC-N2.1 | S-20 | PENDING / not run | — |
| AC-N2.2 | S-20 | PENDING / not run | — |
| AC-N2.3 | S-20 | PENDING / not run | — |
| AC-N3.1 | S-05 | PENDING / not run | — |
| AC-N3.2 | S-18 | PENDING / not run | — |
| AC-N3.3 | S-01 | PENDING / not run | — |
| AC-N3.4 | S-01 | PENDING / not run | — |
| AC-N3.5 | S-17 | PENDING / not run | — |
| AC-N3.6 | S-17 | PENDING / not run | — |
| AC-N3.7 | S-16 | PENDING / not run | — |
| AC-N3.8 | S-16 | PENDING / not run | — |
| AC-N3.9 | S-16 | PENDING / not run | — |
| AC-N3.10 | S-16 | PENDING / not run | — |
| AC-N3.11 | S-23 | PENDING / not run | — |
| AC-N3.12 | S-23 | PENDING / not run | — |
| AC-N3.13 | S-16 | PENDING / not run | — |
| AC-N3.14 | S-16 | PENDING / not run | — |
| AC-N3.15 | S-17 | PENDING / not run | — |
| AC-N4.1 | S-10 | PENDING / not run | — |
| AC-N4.2 | S-13 (D-PM-20) | PENDING / not run | — |
| AC-N5.1 | S-21 | PENDING / not run | — |
| AC-N5.2 | S-21 | PENDING / not run | — |
| AC-E.1 | S-01 | PENDING / not run | — |
| AC-E.2 | S-03 | PENDING / not run | — |
| AC-E.3 | S-22 | PENDING / not run | — |
| AC-E.4 | S-22 | PENDING / not run | — |
| AC-E.5 | S-02 | PENDING / not run | — |
| AC-E.6 | S-17 | PENDING / not run | — |
| AC-E.7 | S-08 | PENDING / not run | — |
| AC-E.8 | S-09 | PENDING / not run | — |
| AC-E.9 | S-09 | PENDING / not run | — |
| AC-E.10 | S-09 | PENDING / not run | — |
| AC-E.11 | S-09 | PENDING / not run | — |
| AC-E.12 | S-11, S-20 | PENDING / not run | — |
| AC-E.13 | S-11 | PENDING / not run | — |
| AC-E.14 | S-15 | PENDING / not run | — |
| AC-E.15 | S-16 | PENDING / not run | — |
| AC-E.16 | S-16 | PENDING / not run | — |
| AC-E.17 | S-16 | PENDING / not run | — |
| AC-E.18 | S-22 | PENDING / not run | — |
| AC-E.19 | S-06 | PENDING / not run | — |
| AC-E.20 | S-09 | PENDING / not run | — |
| AC-E.21 | S-09 | PENDING / not run | — |
| AC-E.22 | S-09, S-17 | PENDING / not run | — |
| AC-E.23 | S-17 | PENDING / not run | — |
| AC-E.24 | S-17 | PENDING / not run | — |
| AC-R.1 | S-23 | PENDING / not run | — |
| AC-R.2 | S-23 | PENDING / not run | — |
| AC-R.3 | S-23 | PENDING / not run | — |
| AC-R.4 | S-23 | PENDING / not run | — |
| AC-R.5 | S-23 | PENDING / not run | — |
| AC-R.6 | S-23 | PENDING / not run | — |
| AC-R.7 | S-18 | PENDING / not run | — |
| AC-R.8 | S-23 | PENDING / not run | — |
| AC-R.9 | S-23 | PENDING / not run | — |
<!-- AC_LEDGER_END -->
