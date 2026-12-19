# E2E-SANDBOX-PLAN.md: Set Q and egress audit draft (owner/QA review)

**Status:** PARTIAL DRAFT, 2026-12-18. Not approved and not a record of completed QA work.

**Scope of this file:** the team documents cite `E2E-SANDBOX-PLAN.md` rev 3 for the sandbox
setup and operation, but no version of that file exists in this repository or its history.
Under the owner's **"Draft from spec for review"** decision (CON-62, 2026-12-18), this file
drafts only the requested parts:

- **§4 step 6** — Set Q sandbox (`qa-history`, `qa-matrix`, `qa-fresh` and its fork), and
- **§7** — the optional `egress-audit.yml` Modes A/B.

Sections §1–§3, §4 steps 1–5 (Set T provisioning, already completed by CON-28/CON-56), §5
(orgs/Apps/PyPI names), §6 and §8 (standing failing-PR demos) are **not present in this
draft** and must not be assumed to exist because of this file. If the team recovers the
original rev 3, that text wins over this draft after owner/QA review; every gap here is
marked **TBD-owner/QA**. This draft changes no repository setting, workflow, secret, budget
or threshold.

**Sources inspected (at `release/develop` `22c430590650a772bd19b7bca686aa9d64ed7e4e`):**
`docs/SPEC.md` (AC-F4.2, AC-F10.1, AC-F10.2, AC-F2.1, AC-N3.2, AC-R.7, AC-N5.1, AC-N5.2,
§6.1), `docs/PLAN.md` (T-043, T-038, T-054, schedule constraints), `docs/TRACEABILITY.md`
(§5.5 and §6 mapping notes 5 and 7), `docs/RELEASE-LOG.md` (Set Q record), CON-62 comments,
`tests/e2e/README.md`, `tests/e2e/templates/egress_audit.yml`,
`tests/e2e/templates/egress_audit.py.txt`, `tests/e2e/test_sandbox_egress.py`, and
`tests/manual/CHECKLIST.md` (AC-F10.2). `docs/DESIGN.md` is not present in the repository or
any ref; no claim here relies on reading it.

## §4 step 6 — Set Q sandbox (QA-owned)

### 6.1 Purpose and ownership

Set Q is the QA-owned public sandbox for independent QA scenarios that need their own
repositories: the real 10-day AC-F4.2 soak in `qa-history`, the proposed compatibility matrix
in `qa-matrix`, and the clean README-only AC-F10.2 setup in `qa-fresh` (with its fork kept
unconfigured pending role confirmation). It is separate from Set T (`e2e-main`, `bench-10k`,
`bench-500`), which remains TE-owned and is not modified by QA work.

- **Owner/Manager:** approves provisioning and any new public side effect.
- **Release/DevOps (RD):** provisions and records the repositories and their read-only
  verification; does not dispatch QA runs or invent QA results.
- **QA / Verifier:** owns runs after handoff, records results in `docs/QA-REPORT.md`, and
  requests optional egress workflow Modes A/B only when needed (T-043).
- **Security Reviewer:** reviews setup changes and the optional egress mechanisms.
- **No changes without need:** no secrets, variables, workflow files, branch protection,
  topics, environments or extra settings are added to the provisioned repositories merely
  because they exist. `qa-fresh` and its fork stay unconfigured until the README-only run;
  `egress-audit.yml` is added only on QA request.

### 6.2 Recorded repository state (CON-62, 2026-12-17)

These are setup facts copied from `docs/RELEASE-LOG.md`; they are **not** QA run results.
QA should re-verify them read-only before using a repository.

| Resource | URL | Visibility / default branch | Created (UTC) | Initial `main` | Recorded contents / state | Draft QA use |
|---|---|---|---|---|---|---|
| `qa-history` | https://github.com/SangeethNallamilli/qa-history | Public / `main` | 2026-12-17T16:50:13Z | `2542dd9c070b39410bc6a04813213e1ab2c56daf` | `README.md` only; untouched; zero workflows | AC-F4.2 real soak (S-07); first run PENDING |
| `qa-matrix` | https://github.com/SangeethNallamilli/qa-matrix | Public / `main` | 2026-12-17T16:50:26Z | `8558fdc0ceb0a52e2006104a5bd26d6e93c9612a` | `README.md` only; no matrix or workflow configured | Proposed compatibility matrix (S-21); TBD-03 |
| `qa-fresh` | https://github.com/SangeethNallamilli/qa-fresh | Public / `main` | 2026-12-17T16:50:32Z | `c9ead77fe56df2293dd0d4a714d1257f693bc219` | `README.md` only; verified unconfigured | README-only AC-F10.2 setup (S-01) at release-time |
| `qa-fresh` fork | https://github.com/conventiondrift-forks/qa-fresh | Public fork / `main` | 2026-12-17T16:50:58Z | `c9ead77fe56df2293dd0d4a714d1257f693bc219` | `README.md` only; verified unconfigured; parent/source `SangeethNallamilli/qa-fresh` | Fork role TBD-04; keep unconfigured |

**Recorded unconfigured verification for `qa-fresh` and `conventiondrift-forks/qa-fresh`:**
zero Actions secrets, zero Actions variables, zero repository rulesets, zero environments,
zero webhooks, zero deploy keys, zero topics, branch protection on `main` absent (404
"Branch not protected"), owner-only collaborators, Actions defaults unchanged (enabled,
allowed actions `all`, SHA-pinning not required, default workflow permissions read with no
approval), README-only `main` with no workflows directory, description/homepage null. The
fork uses GitHub's default `has_issues=false`. At handoff Set T fixtures were recorded
untouched: `e2e-main` main `b9cd9f49a2b48666fc16b88ce1f0f6e4eab49598`, `bench-10k` main
`8bc00876efc660e0c6f73ccebf907566c1073494`, `bench-500` main
`c874ed2417332ded3e2e9bee7fe5401caf4516d3`. Later TE-owned T-040 updates to
`bench-10k`/`bench-500` are recorded in `docs/RELEASE-LOG.md`; `e2e-main` is unchanged.

### 6.3 Handoff record and gate clock (Q-7 / AC-F4.2)

| Item | Recorded value / draft rule |
|---|---|
| Release-candidate commit at handoff | `629fbc5a2d61a2d32b45932174ab7ead1e43f19b` (PR #243 merge commit, merged `2026-12-17T17:08:34Z`; latest promoted `main` at handoff) |
| Official release-candidate tag | **Not created at the 2026-12-17 handoff.** `release.yml` requires a protected final `vX.Y.Z` tag on `main` matching `__version__`; at handoff the package version was `0.1.0.dev0`. Later PR #262 (merge commit `3fc58c23f6c25de2219c10a64c9dff5eefe31421`, 2026-12-18) bumped `__version__` and `CHANGELOG.md` to `0.1.0` and it was promoted to `main` `987470a8`. On 2026-12-19 the protected annotated `v0.1.0` tag was created at that commit and `release.yml` run `50423429799` built/verified draft release artifacts (isDraft=true; docs/RELEASE-LOG.md). Nothing has been published to PyPI or Marketplace. |
| QA soak handoff | `2026-12-17T17:10:52Z`, recorded after the RC merge |
| `qa-history` created_at | `2026-12-17T16:50:13Z` (repository creation time, distinct from handoff) |
| Soak requirement | PLAN Q-7 reserves at least 10 calendar days between the first release-candidate QA run and the release-gate decision; AC-F4.2 requires two Action runs 10 days apart in real wall-clock time (at least 10×24 hours) on the unchanged PR head. |
| Earliest release-gate date recorded at handoff | `2026-12-27`; exactly 10×24 h after the handoff is `2026-12-27T17:10:52Z`. This assumes the first F4.2 run is recorded at the handoff/RC commit on 2026-12-17. |
| Actual first F4.2 run | **PENDING / not run.** No live workflow was dispatched by DevOps; no run URL exists. The handoff is not a QA run. If the first run lands later, the earliest gate date moves with that actual UTC timestamp. |
| First-run / second-run evidence | **PENDING** — record in `docs/QA-REPORT.md` §3–§4. |

### 6.4 Draft S-07 recipe for `qa-history` (proposed; TBD-owner/QA)

The original missing recipe cannot be recovered from the repository. The following is a
proposed shape derived from AC-F4.2 and the TE fixture `fx.f4_2_pr_with_moving_base` in
`tests/fixtures/builders.py` (spec tests in `tests/spec/test_ac_f4_window.py`). It must be
confirmed before a run is accepted as S-07 evidence.

**Fixture shape (proposed, not yet seeded):**

- Use `SangeethNallamilli/qa-history` only. The repository is currently README-only; QA or
  RD must seed the approved fixture in an isolated PR/branch without touching Set T.
- `AGENTS.md` line 1: `Use requests for HTTP calls.`
- HTTP call sites in the rule's scope: 15 old sites (2 `requests`, 13 `httpx`) last changed
  at `T−200d`, and 5 recent sites (4 `requests`, 1 `httpx`) last changed at `T−30d`. With
  default `history-days: 90`, expected overall is 6/20 (30%) and recent is 4/5 (80%).
- A docs-only PR head commit at `T` changes `docs/pr.md`; a base-branch docs-only commit at
  `T−2d` changes `docs/base.md`. Base and head therefore have the same 20 relevant sites,
  and the PR changes no relevant code. `T` is the UTC timestamp of the first actual QA run;
  commits that must predate it may use explicit backdated committer dates, as the TE fixture
  does.
- Open a PR from the docs-only feature branch to `main`; keep the PR head unchanged for the
  whole soak.

**Draft runs (proposed; exact mechanics TBD-02):**

1. Record the frozen Action ref (owner-approved official RC tag when available, or pinned
   candidate commit such as `629fbc5a...`; never a moving branch), PR number, head SHA/date,
   base SHA/date, merge commit SHA/date and workflow inputs.
2. **Run 1** (on or after the actual start timestamp): run the Action on the `pull_request`
   event with `fetch-depth: 0`. Save run URL/ID, UTC timestamp, JSON report and summary.
3. **Wait at least 10×24 hours.** Push one docs-only commit to `main` (the base branch); do
   not push to the PR head branch. Confirm through the GitHub API that the PR head SHA/date
   are unchanged and that GitHub re-created the PR merge commit with a new date. Record the
   base and merge commit SHAs/dates.
4. **Run 2:** run the Action again on the same PR with the same frozen ref/inputs and full
   history. Save run URL/ID, UTC timestamp, JSON report and summary.
5. **Compare:** both runs must report the same window end, equal to the PR head commit date
   `T`, and identical recent adherence for every rule on both head and base. In the same
   report(s), base and head must use the same window end and no rule verdict may differ
   between base and head because of the window. Any mismatch is a FAIL with both run URLs,
   timestamps and the differing rule fields; a missing second run before 10×24 h is
   PENDING, never PASS.

**TBD-02 (owner/QA):** approve fixture files/commit dates, the frozen Action ref, how GitHub
is made to run the unchanged PR again after the base advance (for example whether a base push
triggers a new `pull_request` run, or another GitHub-supported mechanism), and the exact
timestamp/retention convention. Do not claim a run occurred until its URL exists.

### 6.5 `qa-matrix` draft (proposed; TBD-03)

`qa-matrix` is provisioned README-only with no configured matrix or workflow. Neither
`docs/PLAN.md` T-043 nor `docs/RELEASE-LOG.md` preserves the original matrix definition, so
the table below is a **proposal derived from `docs/SPEC.md` §6.1**, not approved text. If the
original intent was a different QA matrix (for example a matrix of scenarios rather than
platforms), owner/QA should replace this subsection.

| Proposed job family | Proposed rows (from SPEC §6.1) | Expected observable result | Acceptance links | Status |
|---|---|---|---|---|
| Action runner matrix | `ubuntu-latest`, `ubuntu-24.04`, `ubuntu-26.04`, `ubuntu-22.04` (GitHub-hosted Linux x64) | Canonical AC-F5.1 fixture completes on each runner with one comment, warning annotation and summary; JSON report and comment body byte-identical across the four runners | AC-N5.1 (QA independent cross-check; Set T live driver and project CI already cover TE/CI evidence) | PENDING / TBD-03 |
| CLI OS × Python matrix | OS: Linux Ubuntu 24.04 x64, macOS 26 arm64, Windows Server 2025 x64; Python: 3.11, 3.12, 3.13, 3.14, 3.15, reconfirmed as officially supported at release time per SPEC §6.1 | Candidate CLI works on every combination; all applicable tests pass with only registered platform-specific skips; failing combinations are defects | AC-N5.2 (QA evidence cross-check) | PENDING / TBD-03 |

**Draft operating rules for `qa-matrix` (if approved):** pinned candidate ref only; no
secrets or repository variables unless owner/QA approves a specific need; any workflow uses
the minimum Action permissions already documented by the project and SHA-pinned third-party
actions; results are stored in QA-REPORT with run URLs/artifacts and no fabricated counts.
No workflow or matrix definition has been added by this draft.

### 6.6 `qa-fresh`, its fork and the README-only AC-F10.2 run (S-01)

- `qa-fresh` and `conventiondrift-forks/qa-fresh` stay **unconfigured** until the final
  public README and the published `v1` release tag exist. The README quickstart targets
  `SangeethNallamilli/conventiondrift@v1` and states that `v1` is not published yet. The
  handoff blockers (package version `0.1.0.dev0`, missing tag ruleset and `release`
  environment) have since been addressed: PR #262 bumped `__version__` and `CHANGELOG.md` to
  `0.1.0` and it was promoted to `main` `987470a8`; `docs/RELEASE-LOG.md` records the active
  tag ruleset and `release` environment. On 2026-12-19 the protected annotated `v0.1.0` tag
  was created at `main` `987470a8` and `release.yml` run `50423429799` built/verified draft
  release artifacts (isDraft=true). Public release publication, `v1`, PyPI trusted publisher
  and publication remain pending.
- **AC-F10.2 (manual, QA-owned, release-time):** in a clean QA environment with only the
  public README, QA follows the README to add the check to a fresh public repo whose
  `AGENTS.md`/Python code reproduce the AC-F5.1 scenario, opens the PR, and observes a
  completed check and a comment with the AC-F6.7 structure: header line, finding block,
  suggested-fix diff and count line, with no other help. QA records PASS/FAIL/BLOCKED, what
  the reader did and what was observed in `docs/QA-REPORT.md` §6. `tests/manual/CHECKLIST.md`
  §AC-F10.2 carries the same procedure and must be read with the TE pre-check note.
- No repository or organization secrets are needed; use only the automatic `GITHUB_TOKEN`
  as the README describes. Do not pre-add a conventiondrift workflow, secrets, variables,
  branch protection, topics or egress workflow to `qa-fresh` or its fork.
- **Fork role (TBD-04):** why the fork was provisioned alongside `qa-fresh` and whether QA
  should use it for a read-only/fork observation is not stated in available records. Keep it
  unconfigured until owner/QA confirm.

### 6.7 Step 6 status checklist

| Item | Status at draft time | Evidence / note |
|---|---|---|
| Set Q repositories and fork provisioned | DONE (setup) | CON-62, `docs/RELEASE-LOG.md` §Set Q |
| `qa-fresh` and fork verified unconfigured | DONE (read-only at creation; re-verify before use) | CON-62 recorded verification |
| Soak handoff timestamp and earliest date recorded | DONE (record) | `2026-12-17T17:10:52Z`; earliest `2026-12-27` only if first run lands at handoff |
| Set Q / QA plan and report texts exist in repo | DRAFT for review | `docs/QA-PLAN.md`, `docs/E2E-SANDBOX-PLAN.md`, `docs/QA-REPORT.md` on this branch |
| S-07 F4.2 first run | PENDING / not run | No URL; QA-REPORT §4 |
| S-07 base advance, merge recreation, second run and comparison | PENDING / not run | QA-REPORT §4 |
| `qa-matrix` definition and runs | PENDING / TBD-03 | Proposed in §6.5; README-only now |
| AC-F10.2 README-only run | PENDING / blocked on published `v1` and final README | `qa-fresh` unconfigured; QA-REPORT §6 |
| `egress-audit.yml` Modes A/B | NOT CONFIGURED / NOT RUN | Only on QA request per T-043; see §7 |

## §7 — Egress audit Modes A/B (optional; only when QA asks)

### 7.1 Purpose and scope

T-043 says `egress-audit.yml` Modes A/B are added to Set Q only when QA asks. The audit gives
QA-side evidence for the egress claims on the Action release candidate:

- **AC-F2.1:** with non-GitHub network blocked, results match open mode and zero connection
  attempts are made to non-GitHub hosts;
- **AC-N3.2:** outbound traffic goes only to the GitHub API host (no approved setup-time
  fetch exists under ADR-0002);
- **AC-R.7 (QA side):** with network logging enabled, no data goes to any host beyond
  AC-N3.2, and the docs state "no telemetry".

These are joint TE+SR rows in TRACEABILITY. TE Set T live run `49951271027` already passed
the egress driver (`tests/e2e/test_sandbox_egress.py`, three tests) on `main` at `6bc2a24`;
that is context, not a QA pass. **Current Set Q state: not configured, not run.**

### 7.2 Existing repository mechanism (facts, not yet a QA run)

The repository already carries a Set T template that the live driver uses; this draft
references it rather than modifying it or inventing a second mechanism:

- `tests/e2e/templates/egress_audit.yml`: triggered by `pull_request`; one `ubuntu-latest`
  job with a two-mode matrix `open` and `blocked`; checks out the fixture repo and the
  conventiondrift Action repo at the configured pinned ref into a separate path; runs the
  wrapper script in-process; uploads one artifact per mode (`egress-audit-open`,
  `egress-audit-blocked`) containing `egress-result.json`; uses the automatic
  `GITHUB_TOKEN` and no repository secrets; its third-party actions are pinned to full
  commit SHAs; declared permissions are exactly the minimum documented by the project
  (`contents: read`, `pull-requests: write`, `security-events: write`).
- `tests/e2e/templates/egress_audit.py.txt`: copied to `$RUNNER_TEMP` and run with the
  mode, Action path and result path. It wraps Python socket entry points (`connect`,
  `connect_ex`, `create_connection`, `sendto`, `getaddrinfo`), ignores local/loopback/
  unspecified hosts, and compares every other destination host against
  `CD_EGRESS_ALLOWED_HOSTS` (template value: `api.github.com`). In **open** mode it records
  allowed destinations and records-but-allows others; in **blocked** mode any non-allowed
  destination raises `PermissionError` before connection and is recorded in
  `blocked_attempts`. It runs `conventiondrift.action.main()` in-process and writes
  `egress-result.json` with fields: `mode`, `destinations`, `blocked_attempts`, `exit_code`,
  `error`, `outputs`, `summary`. It restores all patched socket functions afterwards.
- `tests/e2e/test_sandbox_egress.py`: asserts both modes exit 0, open/blocked
  `stale-count`/`new-stale-count` outputs match (expected `stale-count=1`), open/blocked
  summaries are identical and non-empty, exactly one sticky comment exists with the F5.1
  rule text, blocked mode has zero `blocked_attempts`, neither mode contacts a host outside
  `allowed_hosts`, destinations are non-empty and `blocked_attempts` is empty in both modes.

### 7.3 Draft Mode A / Mode B mapping (ASSUMPTION; TBD-owner/QA)

The available template names its modes `open` and `blocked`; TRACEABILITY refers to "Mode
A", "Mode B" and "Mode A + control job" without preserving their definitions. This draft
proposes the mapping below. **TBD-05:** owner/QA must confirm the letter mapping and whether
an unwrapped control job is required.

| Draft mode | Template equivalent | What it does | Required observed result | AC(s) |
|---|---|---|---|---|
| Mode A (logging) | `open` | Records every non-local destination, allows all, writes JSON and summary | Exit code 0, no error; destinations non-empty and every host is `api.github.com` (or the owner/QA-approved allow-list); `blocked_attempts` empty; F5.1 outputs/summary/comment as expected | AC-N3.2, AC-R.7 |
| Mode B (blocked) | `blocked` | Raises `PermissionError` before any connection outside the allow-list; records blocked attempts | Exit code 0, no error; `blocked_attempts` empty; no non-allowed destination; `stale-count`/`new-stale-count` outputs and step summary identical to Mode A; one expected F5.1 comment | AC-F2.1 |

**Control job question (TBD-05):** TRACEABILITY's AC-N3.2 row says "Mode A + control job". The
existing template runs open and blocked as two matrix legs of one workflow and compares them;
it does not have a separate unwrapped control job. If owner/QA/SR require a separate control
run without the socket wrapper, specify it before the QA audit is accepted. Do not claim it
exists today.

### 7.4 Draft procedure if QA requests the audit

1. **Request and approve:** QA requests the audit under T-043. Owner/QA/SR confirm target QA
   repo (never `qa-fresh` or its fork before the README-only run, never Set T fixtures), the
   frozen candidate Action ref, allow-list (`api.github.com` unless a documented GitHub host
   is approved), and whether the existing template is acceptable.
2. **Add only what is requested:** RD/QA add the approved `egress-audit.yml` and wrapper to
   the agreed QA repo. Do not add secrets, variables, extra permissions or settings; use
   the automatic `GITHUB_TOKEN` as the template does. No workflow is added by this docs PR.
3. **Prepare the fixture:** open a PR reproducing the canonical AC-F5.1 scenario in that QA
   repo, with `fetch-depth: 0` as in the template. Record PR number and head/base SHAs.
4. **Run the workflow:** trigger the `pull_request` workflow on the candidate. Require the
   overall run to succeed and both mode artifacts to be uploaded (the template uploads with
   `if: always()` and fails if the file is missing; still confirm both artifacts exist).
5. **Collect evidence:** download `egress-audit-open/egress-result.json` and
   `egress-audit-blocked/egress-result.json` (or the owner-approved artifact names), record
   run URL/ID, UTC time, Action ref, artifact SHA-256 hashes, and the sticky comment/run logs.
   Never record tokens or full environment values.
6. **Evaluate against §7.5 and record in `QA-REPORT.md`:** S-18 row and per-AC evidence. A
   partial run is `PENDING`/`BLOCKED`; any failed criterion is `FAIL` with the observed
   destination/blocked entry and both modes' data.

### 7.5 Pass / fail criteria

- **PASS requires all of:** overall workflow concluded `success`; both mode artifacts exist
  and parse; each mode `exit_code == 0` and `error` is empty; at least one sticky comment
  exists with the expected AC-F5.1 finding; Mode A destinations are non-empty and contain
  only allowed host(s); Mode B `blocked_attempts` is empty and it lists no non-allowed
  destination; Mode B `stale-count`/`new-stale-count` outputs and step summary equal Mode A;
  both modes have `blocked_attempts == []`; no token appears in artifacts, logs or results.
- **FAIL if any of:** non-zero exit or recorded error; unexpected/foreign host in either
  mode's destinations or blocked attempts; differing stale-count/new-stale-count or summary
  between modes; missing expected comment; missing/empty artifacts; token or secret leakage.
- **Not proof of:** OS-level or UID-level network isolation, TLS/HTTP payload inspection,
  or absence of traffic from non-Python subprocesses. The current wrapper intercepts Python
  socket calls inside the process that invokes `conventiondrift.action.main()`.

### 7.6 Limits and open questions (TBD-owner/QA/SR)

- **Mechanism mismatch to resolve:** TRACEABILITY §6 note 7 says "the E2E-SANDBOX-PLAN §7
  Mode B UID-level block works for Set T as well", but the existing template implements a
  Python socket-audit wrapper with `PermissionError` and runs the Action entry in-process,
  not a UID-level block or the composite `action.yml` shell launcher. Owner/QA/SR must decide
  whether this wrapper is sufficient for QA's S-18 or whether a separate OS/UID-level block
  is required; this draft does not claim a UID-level block exists.
- **Target repo and timing:** which QA repo receives `egress-audit.yml`, and whether it is
  added only for an isolated audit and then removed, are TBD-05. Current state is not
  configured.
- **Allowed hosts:** template value is `api.github.com`; any additional GitHub host or setup
  fetch needs ADR/owner/QA/SR approval. Do not broaden the allow-list casually.
- **Mode letters:** A/B mapping in §7.3 is a draft assumption; the template labels are
  `open`/`blocked`.
- **Current status:** NOT CONFIGURED / NOT RUN; `QA-REPORT.md` S-18 remains PENDING until a
  real QA audit is recorded. TE Set T run `49951271027` evidence remains TE evidence in
  `docs/RELEASE-LOG.md`.
