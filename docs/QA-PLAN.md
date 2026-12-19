# QA-PLAN.md: conventiondrift v1 QA plan (DRAFT for owner/QA review)

**Status:** DRAFT, 2026-12-18. Not approved and not a QA result. No outcome is claimed by
this file; results belong in `docs/QA-REPORT.md`.

**Why this is a draft from the specification:** the team documents cited by
`docs/TRACEABILITY.md` name an earlier `QA-PLAN.md` v0.3, but no version of that file exists
in this repository or its history. Under the owner's **"Draft from spec for review"**
decision (CON-62, 2026-12-18), this plan reconstructs the QA scope and the QA scenario IDs
from the available specification and repository records for owner and QA review. Every point
that only the owner or QA can confirm is marked **TBD-owner/QA** in §7; this draft does not
pretend those answers already exist.

**Sources inspected (at `release/develop` `22c430590650a772bd19b7bca686aa9d64ed7e4e`):**
`docs/SPEC.md` (rev 2, 144 acceptance criteria), `docs/TRACEABILITY.md` (§2 QA scenario
column and §5–§6), `docs/PLAN.md` (Q-7, phases, T-043, benchmark rulings), `docs/GATES.md`,
`TEST-STRATEGY.md`, `RELEASING.md`, `tests/manual/CHECKLIST.md`, `docs/RELEASE-LOG.md`,
`docs/PERFORMANCE.md`, `README.md`, `tests/e2e/README.md`, the Set T egress templates under
`tests/e2e/templates/`, and CON-62 comments. `docs/DESIGN.md` is not present in the
repository or any ref (recorded in `docs/PLAN.md` §"Restored bench budget rulings"), so no
claim in this draft relies on reading it.

## 1. Purpose, authority and guardrails

- **Purpose:** give QA one scenario for every acceptance criterion (AC), define the evidence
  that makes each scenario pass or fail, and record independent QA outcomes for the release
  gate. `docs/GATES.md` requires `QA-REPORT.md` to show every AC passing, each with its own
  QA scenario.
- **Authority:** QA independently validates the release candidate. QA does not fix product
  code, modify tests to obtain a pass, merge pull requests, change thresholds, budgets,
  workflow permissions or sandbox settings, or publish a tag, release, PyPI package or
  Marketplace listing. The Manager makes the release decision; QA supplies evidence and a
  recommendation.
- **Truth rule:** only an observed result on a named candidate commit counts. Expected values
  come from `docs/SPEC.md`, never from the implementation's own output. `PENDING`, `not run`
  and `BLOCKED` are not passes. A `FAIL` stays in the report with its evidence; nothing is
  retried until green silently, and no result is fabricated.
- **Read-only discipline:** QA work is read-only against product code and shared Set T
  fixtures. QA writes only to its own Set Q repositories or local throwaway areas, and only
  as the approved plan requires. No secret, token or credential value is written to this
  plan, to `QA-REPORT.md`, to a comment or to a log.
- **No invented evidence:** a historical TE or DevOps run cited in this plan is context, not
  a QA pass. Where an original plan input is missing, this file labels a proposed shape as an
  assumption and leaves it for owner/QA confirmation.

## 2. Scope, current state and entry conditions

### 2.1 Scope

There are 144 acceptance criteria in `docs/SPEC.md`: features F1–F10, non-functional N1–N5,
edge cases E.1–E.24 and release deliverables R.1–R.9. All 144 are in scope for release QA.
The scenario IDs in §4 are the IDs already recorded in the **QA scenario** column of
`docs/TRACEABILITY.md` §2; this draft supplies the missing scenario descriptions for those
IDs and keeps the mapping unchanged.

### 2.2 Current state at the time of drafting (facts, not QA results)

- **Set T (TE-owned):** provisioned; the official live sandbox run `49951271027` on `main`
  at `6bc2a24` passed 29/29 live tests (0 skipped, 0 failed, 0 errored). This is TE evidence
  recorded in `docs/RELEASE-LOG.md`; QA may cite it where TRACEABILITY maps a row to TE
  evidence, but it does not turn any QA scenario below into a pass.
- **Set Q (QA-owned, CON-62):** `qa-history`, `qa-matrix`, `qa-fresh` and the fork
  `conventiondrift-forks/qa-fresh` exist as public, README-only repositories with a default
  `main` branch and GitHub default settings. `qa-fresh` and its fork were verified
  unconfigured. QA's F4.2 soak, AC-F10.2 README-only run and any `egress-audit.yml` Modes A/B
  are **not yet run or configured**.
- **Soak handoff:** recorded at `2026-12-17T17:10:52Z` after release-candidate commit
  `629fbc5a2d61a2d32b45932174ab7ead1e43f19b` (PR #243 merge, merged
  `2026-12-17T17:08:34Z`). `qa-history` was created `2026-12-17T16:50:13Z`. No live
  workflow was dispatched by DevOps and no first F4.2 run URL exists yet.
- **Official release tag:** not created at the 2026-12-17 handoff (blocked then by
  `__version__ = "0.1.0.dev0"`, no tag ruleset for `refs/tags/v*`, no `release` environment
  and no published PyPI package). By 2026-12-18 PR #262 (merge commit
  `3fc58c23f6c25de2219c10a64c9dff5eefe31421`) bumped `__version__` and `CHANGELOG.md` to
  `0.1.0`; the bump was promoted to `main` `987470a8`, and `docs/RELEASE-LOG.md` records the
  active `release-tags-protected` ruleset and the `release` environment with required
  reviewer and `v*.*.*` tag policy (no secrets). On 2026-12-19 the protected annotated
  `v0.1.0` tag was created at `main` `987470a8` and `release.yml` run `50423429799` built and
  verified the draft release artifacts (isDraft=true; no PyPI or Marketplace publication).
  Public release publication, PyPI trusted publisher/publication and release-time QA items
  remain pending.
- **Benchmarks:** at the base commit of this draft `docs/PERFORMANCE.md` recorded
  T-034/CON-59 as not hosted-green. It now records the hosted project-CI bench green in
  run `50257807816` attempt 2 at `0412be83` (14/14, five-run `main` baseline ready), but the
  T-040 sandbox absolute benchmark on the released `v0.1.0` archive ran on 2026-12-19 and
  FAILED the unchanged stage budgets (docs/PERFORMANCE.md). No QA benchmark acceptance result
  is recorded in the template.

### 2.3 Entry conditions for executing this plan

1. This draft, or the owner/QA-confirmed revision of it, is approved for use.
2. The release-candidate commit and the Action ref under test are fixed and recorded
   (official `vX.Y.Z` tag when available, otherwise an owner-approved pinned commit; never a
   moving branch).
3. Set Q repositories are in the recorded state; QA re-verifies them read-only before use.
   `qa-fresh` and its fork stay unconfigured until the README-only run.
4. Required TE automated evidence is available for the same candidate commit, and the
   release-time prerequisites are either satisfied or recorded as blockers.

## 3. Roles and evidence rules

| Role | QA-relevant responsibility |
|---|---|
| QA / Verifier | Owns this plan and `QA-REPORT.md`; runs QA scenarios; records PASS/FAIL/BLOCKED with raw evidence; requests Set Q changes through RD only when needed. |
| Test Engineer (TE) | Owns automated suites, Set T live drivers and TRACEABILITY mapping; fixes test defects. TE evidence is an input QA can cite, not a substitute for QA's own scenario where the AC is manual. |
| Release/DevOps (RD) | Provisions and maintains sandbox repositories and release settings; records sandbox state in `docs/RELEASE-LOG.md`; does not fabricate QA results. |
| Security Reviewer (SR) | Reviews security-sensitive actions and signs off the final release; joint TE+SR rows remain joint. |
| Manager / owner | Confirm unresolved plan questions; approve actions that touch public repositories or release settings; Manager records the release-gate decision. |

**Evidence required for every recorded QA result:**

- AC ID(s) and QA scenario ID (for example `AC-F4.2` / `S-07`).
- Candidate commit/tag and Action ref tested, with full SHA.
- Date and time in UTC; runner or environment; operator (QA agent or human).
- Repository, PR number, workflow run URL/ID, and artifact name/hash where applicable.
- Exact command or documented steps, expected result from `docs/SPEC.md`, observed result,
  and outcome `PASS`, `FAIL` or `BLOCKED` (otherwise `PENDING` / `not run`).
- For any failure: a defect entry with severity, reproduction details and evidence links.
- No secret values, tokens, personal access tokens or private keys anywhere in the record.

## 4. QA scenario catalogue

The IDs below are the QA scenario IDs copied in `docs/TRACEABILITY.md` §2. Scenario wording is
a draft reconstruction from `docs/SPEC.md`; owner/QA should confirm it (TBD-01). **Every
scenario starts as `PENDING / not run`.** A scenario passes only when all conditions listed
for its ACs in `docs/SPEC.md` are observed, not merely because the corresponding automated
test is green.

| Scenario | QA objective and observable pass condition (summary from SPEC) | Acceptance criteria | Evidence source |
|---|---|---|---|
| S-01 | First-run setup and permissions. With no instruction file the check succeeds and the summary says "No instruction files found" with no comment (AC-F1.4, AC-E.1). A fresh public repo with only the Appendix A workflow (owner replaced) runs the AC-F5.1 scenario to a completed check and comment, with no extra files, secrets or settings (AC-F10.1). The workflow uses exactly the minimum permissions and passes comment, annotation, summary, SARIF and outputs (AC-N3.4); no repository or organization secrets exist or are needed (AC-N3.3). A clean QA agent with only the public README sets up a fresh repo and gets a completed check and an AC-F6.7-structured comment with no other help; outcome recorded in `QA-REPORT.md` (AC-F10.2). | AC-F1.4, AC-F10.1, AC-F10.2, AC-N3.3, AC-N3.4, AC-E.1 | Set T live evidence for AC-F10.1/AC-N3.3/AC-N3.4; Set Q `qa-fresh` README-only run for AC-F10.2; local/spec evidence for AC-F1.4/AC-E.1 |
| S-02 | Discovery and scope. Exactly the 12 listed instruction-file patterns are detected with no decoys (AC-F1.1); a subfolder file counts only its folder's 6 sites, not 16 (AC-F1.2); a root file counts all 7 sites (AC-F1.3); a custom `paths` file replaces auto-detection and applies repo-wide (AC-F9.2); in a monorepo a PR touching one service reports nothing for another service's pre-existing rule (AC-E.5). | AC-F1.1, AC-F1.2, AC-F1.3, AC-F9.2, AC-E.5 | Local fixture / CLI/Action evidence; review TE traceability rows |
| S-03 | Deterministic extraction and mapping. Ten extraction runs give identical rules; 5 bullet shapes, a paragraph sentence, 8 canonical sentences, ambiguity, unmappable text, JSON file/line fields and a prose-only file behave as specified (AC-F2.2–F2.8); a recognized rule with no matching checker is Not verifiable (AC-F4.8); a file with no recognizable rule reports "0 rules recognized" with no comment (AC-E.2). | AC-F2.2, AC-F2.3, AC-F2.4, AC-F2.5, AC-F2.6, AC-F2.7, AC-F2.8, AC-F4.8, AC-E.2 | Local fixture / CLI/Action evidence; review TE traceability rows |
| S-04 | All eight checkers and counting rules. Each checker reports following/contradicting counts and matching sites; logging 7/3, HTTP 3/4, test framework 6/2, money 3/1 with the full money-word list, string formatting 4/3, exceptions 5/2, type hints 4/2, and package-manager evidence for pip/Poetry/uv/PDM including `uv.lock` contradicting a Poetry rule (AC-F3.1–F3.9). Default excludes, script/test contexts and money off-by-default labelled "experimental" behave as specified (AC-F3.11, F3.12, F3.14). | AC-F3.1, AC-F3.2, AC-F3.3, AC-F3.4, AC-F3.5, AC-F3.6, AC-F3.7, AC-F3.8, AC-F3.9, AC-F3.11, AC-F3.12, AC-F3.14 | Local fixture / CLI/Action evidence; review TE traceability rows |
| S-05 | Static analysis safety. Every checker parses only; a fixture whose import or execution would create a sentinel outside the repo and contact a local listener leaves no sentinel and delivers no request (AC-F3.10, AC-N3.1). | AC-F3.10, AC-N3.1 | Local spec/unit evidence; Set T live AC-N3.1 evidence; joint with SR |
| S-06 | Verdict engine and window basics. Holds/Contested at 80%/79% overall with 0% recent; Stale/Contested at 10/10, 10/20, 20/0; Migrating/Contested at 40/70, 50/90, 40/69; Contested at 60/60 and 30/40; 4 sites Insufficient data with no warning and 5 sites Stale; custom thresholds/min-sites/window; 30-day `history-days` excludes a 45-day-old site; empty recent window shows "not available" and uses overall only; summary states the head-date anchor and window length; forged 2099/1971 commit dates complete without internal error and follow the first-parent oracle (AC-F4.15 joint with SR). QA also checks a recent-window boundary case and insufficient-data no-warning in the running product. | AC-F4.1, AC-F4.3, AC-F4.4, AC-F4.5, AC-F4.6, AC-F4.7, AC-F4.10, AC-F4.13, AC-F4.14, AC-F4.15, AC-F9.6, AC-E.19 | Local fixture / CLI/Action evidence; joint TE+SR evidence for AC-F4.15 |
| S-07 | Real-time AC-F4.2 soak in `qa-history`: same PR with unchanged head commit, two Action runs at least 10×24 h apart, base branch gains a new commit between runs so GitHub re-creates the merge commit with a new date. Both runs report the same window end (the PR head commit's date) and identical recent adherence for every rule (head and base). The no-relevant-code PR uses the same window end for base and head, with no rule verdict differing between base and head because of the window. Details in §4.1; all results PENDING. | AC-F4.2 | Set Q `qa-history` live runs; JSON reports and step summaries; QA-REPORT |
| S-08 | Shallow clone / head-only. With `fetch-depth: 1`, summary gives head-only report with the literal `fetch-depth: 0`, says no before/after comparison was made, shows recent adherence unavailable, names the analyzed commit and which commit it is; no comment or annotation; succeeds in every `fail-on` mode unless an internal error occurs; Stale/Contested cases use overall only and never Migrating. | AC-F4.11, AC-F4.12, AC-E.7 | Set T live evidence for AC-F4.11; local/spec evidence for AC-F4.12/AC-E.7 |
| S-09 | PR findings, comment and sticky behaviour. Only Stale status changes warn; an Holds→Migrating or Holds→Contested change is summary-only while Contested→Stale appears in comment/annotations (AC-F4.9). The canonical AC-F5.1 fixture produces one comment with the required file/line, rule text, 3-of-40→0-of-40 counts, causing file and suggested-fix diff (AC-F5.1, F6.3, F6.4); a second push updates the same comment ID/body and keeps one comment (AC-F6.2, E.22 with S-17); a wording change or code fix is confirmed with a "fixed" heading and no warning (AC-F5.3); pre-existing stale rules are summary-only with count; no verdict change gives no comment; reverting to no finding updates the same comment to resolved; code edits, renames/moves, instruction-file deletion/edit-only changes, duplicate wording lines and conflicting rules behave as specified (AC-F5.2, F5.4–F5.7, F6.1, F6.5, F6.8, E.8–E.11, E.20, E.21). | AC-F4.9, AC-F5.1, AC-F5.2, AC-F5.3, AC-F5.4, AC-F5.5, AC-F5.6, AC-F5.7, AC-F6.1, AC-F6.2, AC-F6.3, AC-F6.4, AC-F6.5, AC-F6.8, AC-E.8, AC-E.9, AC-E.10, AC-E.11, AC-E.20, AC-E.21, AC-E.22 | Local + Set T live evidence; QA reviews actual comment/annotation/summary evidence |
| S-10 | Tone, exact snapshot and determinism. Excluding quoted rule text and paths, comments use none of the forbidden blame phrases; the AC-F5.1 comment body matches the approved AC-F6.7 snapshot byte-for-byte (excluding the identification line); five CLI JSON runs from different working directories, wall-clock times and file-system orderings are byte-identical, and five comment bodies are byte-identical (AC-N4.1). | AC-F6.6, AC-F6.7, AC-N4.1 | Local snapshot/property/CLI evidence; review TE traceability rows |
| S-11 | Reports, SARIF, annotations and large outputs. Summary lists every rule/verdict/adherence, Not verifiable, Skipped files and pre-existing stale count; SARIF 2.1.0 validates and uploads to code scanning; CLI text/JSON/SARIF outputs work; 12 findings cap annotations at 10 while comment/SARIF/summary keep all 12 and say "2 findings not annotated"; 500 findings keep the comment at ≤65,536 characters ending with the count line and list all 500 in the summary (AC-E.12 is shared with S-20). | AC-F6.9, AC-F6.10, AC-F6.11, AC-F6.12, AC-F6.13, AC-E.13, AC-E.12 | Local/release evidence; Set T live evidence for AC-F6.11; benchmark evidence for AC-E.12 timing |
| S-12 | Pass/fail policy. Default `fail-on: none` succeeds on case 1, case 2 and pre-existing stale while still producing warnings; `new-stale` fails on new case 1/2 and succeeds for pre-existing-only; `any-stale` fails on pre-existing stale and succeeds with none; invalid `fail-on` fails with the three valid values listed; a config-only `fail-on` change is governed by base policy and an explicit Action input takes precedence. | AC-F7.1, AC-F7.2, AC-F7.3, AC-F9.1, AC-F9.15 | Local/spec/Action evidence; QA cross-check of observed check conclusions |
| S-13 | Fault injection (harness-only, D-PM-20). With a checker fault, the Action reports an "Internal error" section naming the checker and exits 3 under every `fail-on` including `none` (CON-78 amendment); with a reporting fault the section gives an error description with no stack trace, file contents or token value, and exits 3 under every `fail-on`, including `none`, per the same CON-78 amendment. QA cites TE harness evidence; this is not a user-observable hand-run scenario. | AC-F7.4, AC-N4.2 | TE harness evidence (`tests/harness/test_fault_injection.py`); QA cites results, does not re-implement the fault seam |
| S-14 | `suggest-precedence`. Prints the exact sentence, Xu/Wu/arXiv:2610.30571 attribution and at least one placement location, exit 0; running it creates, modifies or deletes no repo or home file. | AC-F8.1, AC-F8.2 | Local CLI evidence; QA may observe on candidate CLI |
| S-15 | Configuration, ignores, outputs and skips. Unparseable files are skipped/listed while valid files analyze and the run succeeds (AC-F3.13, E.14, including the base-only skip note); `exclude`, `comment: false`, `sarif: false/true`, default and custom config, the four outputs, config thresholds/excludes/disabled checker/ignored rule, inline ignore marker, invalid config fallback, and base-policy vs head-policy behaviour for gating, inline ignores and `fail-on` all match SPEC (AC-F9.3–F9.14). | AC-F3.13, AC-F9.3, AC-F9.4, AC-F9.5, AC-F9.7, AC-F9.8, AC-F9.9, AC-F9.10, AC-F9.11, AC-F9.12, AC-F9.13, AC-F9.14, AC-E.14 | Local/spec/Action evidence; joint TE+SR for AC-F9.12; QA reviews observable evidence where applicable |
| S-16 | Hostile input and bounds. Oversized instruction/Python/manifest/lockfile/config by one byte is skipped with "size limit" (or config fallback); traversal paths rejected; symlinked instruction/Python/folder/config never read and listed as skipped; hostile rule text/path renders with no active HTML/mention/link and verbatim plain text in summary/annotations/SARIF; workflow-command injection produces only expected outputs/annotations and no env/mask/path changes; branch/expression payloads create none of the three `/tmp` injection marker files named in the AC and leak no token; undecodable and binary files are skipped and valid PEP 263 decodes. | AC-N3.7, AC-N3.8, AC-N3.9, AC-N3.10, AC-N3.13, AC-N3.14, AC-E.15, AC-E.16, AC-E.17 | Local/spec/release evidence; Set T live evidence for AC-N3.10/N3.13/N3.14; joint with SR |
| S-17 | Fork, bot, draft and trigger security. No `pull_request_target` in repo workflows; a test using `pull_request_target` makes the Action refuse with unsupported-trigger message, exit 4, zero writes. A fork PR succeeds with no comment/comment-write attempt, annotations and summary say comment skipped because token is read-only. Bot write-token PR comments; Dependabot PR is read-only with summary/SARIF finding; draft PR comments; a repeated run keeps one unchanged comment (AC-E.22 shared with S-09). Released artifacts contain no fault-injection identifiers and the trigger matrix produces no Internal error/same results (AC-N3.15, joint with SR; draft `v0.1.0` release artifacts were built/verified on 2026-12-19, see `docs/RELEASE-LOG.md`, with QA acceptance pending). | AC-N3.5, AC-N3.6, AC-N3.15, AC-E.6, AC-E.23, AC-E.24, AC-E.22 | Set T live evidence for AC-N3.5/N3.6/N3.15/E.6/E.22/E.23/E.24; draft `v0.1.0` artifact evidence 2026-12-19; QA acceptance pending; joint with SR |
| S-18 | Egress and no telemetry. With non-GitHub network blocked, the run produces the same outputs/summary as open mode and zero non-GitHub connection attempts; network logging records only the GitHub API host; across both modes no host beyond AC-N3.2 receives data, and docs state "no telemetry". Details in `docs/E2E-SANDBOX-PLAN.md` §7; Set Q Modes A/B are optional and not yet configured. | AC-F2.1, AC-N3.2, AC-R.7 | Set T live run `49951271027` evidence; Set Q optional egress Modes A/B when QA requests; local net-monitor evidence; joint with SR |
| S-19 | Accuracy evaluation. Evaluation set lists ≥30 distinct real public repos with instruction file, pinned SHA and labels, plus synthetic fixtures for every checker and verdict; Stale precision ≥95% with ≥20 Stale verdicts; synthetic Stale recall ≥70% with ≥20 Stale-labeled fixtures; published precision/recall page shows counts, set version and method matching the evaluation output; ambiguous/conflicting/insufficient/non-Stale cases never warn. | AC-N1.1, AC-N1.2, AC-N1.3, AC-N1.4, AC-N1.5 | Project CI eval job and published eval output; QA reviews numbers and method (release-time verification as applicable) |
| S-20 | Performance and regression benchmarks. B10k Action step wall-clock under 60 s and B500 under 15 s, each on five fresh standard `ubuntu-latest` jobs with every run under the hard limit and per-stage budgets/125% tolerance as recorded in `docs/PLAN.md`; AC-E.12 large-PR timing (shared with S-11) under the B10k limit with expected findings; PR benchmark >20% slower than the median of the last 5 successful `main` runs fails the bench gate. Record only observed hosted runs; `docs/PERFORMANCE.md` now records CON-59 hosted project-CI green on 2026-12-18 and T-040 sandbox absolute benchmark FAILED unchanged stage budgets on 2026-12-19; the template marks QA acceptance runs PENDING. | AC-N2.1, AC-N2.2, AC-N2.3, AC-E.12 | Hosted benchmark runs/artifacts; `docs/PERFORMANCE.md`; QA-REPORT benchmark tables |
| S-21 | Compatibility. The AC-F5.1 Action scenario passes on each supported Ubuntu runner (`ubuntu-latest`, `ubuntu-24.04`, `ubuntu-26.04`, `ubuntu-22.04`) with byte-identical JSON report and comment body across runners; the CLI test suite passes on every supported OS × Python combination (Linux/macOS/Windows × supported Python versions as reconfirmed at release), allowing only registered platform-specific skips. `qa-matrix` exact matrix rows are proposed in `docs/E2E-SANDBOX-PLAN.md` §4 step 6 and marked TBD-owner/QA. | AC-N5.1, AC-N5.2 | Set T live and project CI runner-matrix evidence for AC-N5.1; project `cli-matrix` evidence and/or `qa-matrix` for AC-N5.2 |
| S-22 | Conflicts, no code and no Python. Conflicting overlapping rules produce a summary "Conflicting rules" entry naming both files/lines with base/head verdicts and no comment entry or annotation; scope-conflicting rules are listed and neither warns; a repo with no Python files has all five code checkers Insufficient data, summary says no Python files were found, no comment, step succeeds. | AC-E.3, AC-E.4, AC-E.18 | Local/spec/Action evidence; review TE traceability rows |
| S-23 | Release deliverables. Runtime/build dependencies pinned with hashes and third-party actions SHA-pinned with a failing CI check; v0.1.0 artifacts carry verifiable signature and build provenance naming this repo/workflow; LICENSE is Apache-2.0; CONTRIBUTING requires DCO, unsigned PR fails and no CLA; bug, false-positive and new-checker issue templates exist; at least 5 open issues labelled "good first issue" at launch; README sections, docs pages/quickstart/how-tos/reference and full-reference items are present; SECURITY.md, CODE_OF_CONDUCT.md, CHANGELOG.md, THREAT-MODEL.md exist; v0.1.0 tag plus PyPI/Marketplace or parked STATUS.md per AC-R.9. Public issue creation for AC-R.4 requires owner approval and is not done by QA. | AC-N3.11, AC-N3.12, AC-R.1, AC-R.2, AC-R.3, AC-R.4, AC-R.5, AC-R.6, AC-R.8, AC-R.9 | Project CI/RELEASING evidence; `v0.1.0` draft release artifacts recorded 2026-12-19; PyPI/Marketplace publication, manual checklist and QA-REPORT evidence pending |

### 4.1 S-07: real AC-F4.2 soak — draft recipe for `qa-history` (ASSUMPTION / TBD-owner/QA)

The original recipe was in the missing plan text, so this is a **proposed** shape derived
from AC-F4.2 and the TE fixture `fx.f4_2_pr_with_moving_base` in
`tests/fixtures/builders.py` (and its spec tests in `tests/spec/test_ac_f4_window.py`).
Owner/QA must confirm it before a run is accepted as S-07 evidence. The TE unit/spec test
that simulates the 10-day gap does **not** replace this real soak.

**Draft fixture shape (proposed, not yet created):**

- Repository: `SangeethNallamilli/qa-history`, using a dedicated fixture branch/PR. Do not
  touch Set T repositories. The initial repository is currently README-only, so QA/owner
  must approve how the fixture is seeded (by QA in its own repo or by RD on request).
- Instruction file and code: `AGENTS.md` line 1 contains the rule
  `Use requests for HTTP calls.`; Python modules carry HTTP call sites in the rule's scope,
  built in the same shape as the TE fixture: 15 old sites (2 `requests`, 13 `httpx`) last
  changed at `T−200d`, and 5 recent sites (4 `requests`, 1 `httpx`) last changed at `T−30d`.
  The PR head commit at `T` changes documentation only (`docs/pr.md`); a base-branch commit
  at `T−2d` changes documentation only (`docs/base.md`). Base and head therefore carry the
  same 20 relevant sites (overall 6/20 = 30%, recent 4/5 = 80%, default `history-days: 90`),
  and the PR changes no relevant code.
- `T` is the timestamp of the first actual QA run (UTC). If the first run lands after the
  CON-62 handoff of `2026-12-17T17:10:52Z`, the 10-day clock and earliest gate date start at
  the first actual run, not at the handoff. The handoff itself is not a run.
- Open PR from the docs-only feature branch to `main`. Confirm via GitHub API that the PR
  head commit SHA/date stay unchanged, the base branch advances by one docs-only commit
  between runs, and the GitHub PR merge commit (`refs/pull/<n>/merge`) is re-created with a
  new date after that base advance.

**Draft run procedure (proposed; exact trigger mechanics TBD-owner/QA):**

1. Record the frozen Action ref (TBD-02: official release-candidate tag when available, or
   the owner-approved pinned candidate commit such as `629fbc5a...`), workflow inputs
   (defaults unless a documented override is needed), and the PR/base/head/merge SHAs and
   dates before run 1.
2. Run the Action on the `pull_request` event for the PR with full history
   (`fetch-depth: 0`). Record run URL, UTC time, action ref, event payload/commit SHAs,
   `report.json` (or the JSON output artifact) and the job summary.
3. Wait at least 10×24 hours of real wall-clock time. Push the docs-only new commit to
   `main` so GitHub re-creates the PR merge commit with a new date; confirm that the PR head
   SHA is unchanged and the merge commit date changed. Do not push to the feature branch.
4. Run the Action again on the same PR with the same frozen Action ref and inputs. Record
   run URL, UTC time, the new merge commit SHA/date and the second JSON report and summary.
5. Compare the two reports: `window.end` (or the summary anchor) must equal the PR head
   commit's date `T` in both runs, and for every rule the head and base recent adherence
   and verdicts must be identical between runs. Check that base and head in each report use
   the same window end and that no rule verdict differs between base and head because of the
   window.
6. Record only observed values in `docs/QA-REPORT.md` §4 and the S-07 row. A missing second
   run before the 10×24 h point is `PENDING`, not pass. Any mismatch is `FAIL` with both run
   URLs, timestamps and the differing rule fields.

**Earliest release-gate date:** CON-62 records `2026-12-27` (exactly
`2026-12-27T17:10:52Z`) as the earliest gate date only under the assumption that QA records
the first F4.2 run at the handoff/RC commit on 2026-12-17. Because no run URL exists yet,
the binding date in `QA-REPORT.md` is **PENDING** and must be recomputed from the first
actual run's UTC timestamp.

### 4.2 S-18 and S-20 notes

- **S-18:** follow `docs/E2E-SANDBOX-PLAN.md` §7 for the optional QA-side egress audit. Existing
  TE Set T run `49951271027` evidence covers the TE drivers, but QA records its own result
  only when its requested audit has run.
- **S-20:** do not copy local-device timings or older failing hosted runs as a QA pass. The
  QA-REPORT benchmark tables are the only QA acceptance record; `docs/PERFORMANCE.md` remains
  the engineering evidence log. It records CON-59 hosted project-CI green on 2026-12-18 and
  the T-040 sandbox absolute benchmark on the released `v0.1.0` archive FAILED unchanged
  stage budgets on 2026-12-19; QA acceptance remains PENDING.

## 5. Environments and evidence sources

### 5.1 Set T (TE-owned; QA does not modify)

Set T consists of `SangeethNallamilli/e2e-main`, `bench-10k`, `bench-500`, the
`conventiondrift-forks` fork owner and the `conventiondrift-e2e-bot` GitHub App. Its official
documented values, secrets (names only) and live-run evidence are in `docs/RELEASE-LOG.md`.
QA cites Set T results where TRACEABILITY maps a row to TE evidence and never writes to,
reconfigures or repurposes Set T fixtures.

### 5.2 Set Q (QA-owned; recorded state at draft time)

| Repository | Recorded state | QA use |
|---|---|---|
| `SangeethNallamilli/qa-history` | Public, `main`, created `2026-12-17T16:50:13Z`, initial main `2542dd9c070b39410bc6a04813213e1ab2c56daf`, README-only, unconfigured | AC-F4.2 real soak S-07; handoff recorded `2026-12-17T17:10:52Z`; first run PENDING. |
| `SangeethNallamilli/qa-matrix` | Public, `main`, created `2026-12-17T16:50:26Z`, initial main `8558fdc0ceb0a52e2006104a5bd26d6e93c9612a`, README-only, no matrix/workflow yet | Compatibility matrix S-21; exact rows TBD-03. |
| `SangeethNallamilli/qa-fresh` | Public, `main`, created `2026-12-17T16:50:32Z`, initial main `c9ead77fe56df2293dd0d4a714d1257f693bc219`, README-only, verified unconfigured | README-only AC-F10.2 run S-01 at release-time, after `v1` is published; no pre-configuration. |
| `conventiondrift-forks/qa-fresh` | Public fork, created `2026-12-17T16:50:58Z`, same `main` `c9ead77f...`, README-only, verified unconfigured, parent `SangeethNallamilli/qa-fresh` | Fork role TBD-04; keep unconfigured until confirmed; fork has GitHub default `has_issues=false`. |

Recorded read-only verification of `qa-fresh` and its fork (CON-62): zero Actions secrets,
zero variables, zero rulesets, zero environments, zero hooks, zero deploy keys, zero
workflows, zero topics, no branch protection on `main`, owner-only collaborators, default
Actions settings. This is setup context, not a QA result. Re-verify read-only before the
README-only run; do not add secrets, variables, workflows, egress workflow or settings to
these two repositories beforehand.

### 5.3 Local/CI and release-time evidence

- **Local/CI:** TE tests, coverage gates, traceability/provenance checks and required CI
  runs on the exact candidate commit. QA may read reports and reproduce command-line
  scenarios locally without modifying the repository.
- **Release-time:** official `v0.1.0` tag, wheel/sdist/Action archive, `SHA256SUMS`,
  `release-manifest.json`, Sigstore attestation verification, PyPI trusted publishing or
  parked note, Marketplace listing or parked note, final public README, docs site and manual
  checklist checks. At drafting none existed; on 2026-12-19 the protected `v0.1.0` tag at
  `main` `987470a8` and draft release artifacts were built and verified by `release.yml` run
  `50423429799` (`docs/RELEASE-LOG.md`). Publication, final docs/manual QA checks and
  release-gate approval remain pending.

## 6. Execution sequence, schedule and release-gate relationship

1. **Before the candidate is fixed:** confirm this plan's TBDs, verify Set Q state read-only,
   confirm the candidate Action ref/tag and prepare the approved `qa-history` fixture.
2. **Start the real soak as early as an approved candidate exists:** run S-07 run 1 on the
   fixed candidate, record UTC timestamp and URL, then schedule run 2 no earlier than
   10×24 hours later. The handoff is not a run; the gate date moves with the first actual
   run. Keep `qa-history` usable for that period.
3. **While the soak clock runs:** execute all other applicable QA scenarios on the same
   candidate commit, including compatibility, egress audit (if requested), benchmark
   evidence review, evaluation results review and release deliverables; record failures
   immediately as defects.
4. **Complete the soak:** advance the base branch with a docs-only commit, verify the PR
   head is unchanged and the merge commit date changed, run S-07 run 2 and compare the two
   reports.
5. **Complete release-time checks:** only after the official tag and published `v1` exist,
   run the AC-F10.2 README-only scenario in `qa-fresh` using only the public README, and
   record the release artifact/PyPI/Marketplace checks as applicable.
6. **Report and hand off:** `docs/QA-REPORT.md` shows every AC with its scenario and observed
   result, the real soak dates/URLs, benchmark tables, defects/deviations and blockers.
   QA sends its recommendation to the Manager. The Manager, not QA, records the final
   release-gate decision; QA does not merge, tag or publish.

**Definition of QA complete (for the gate input):** every AC in `docs/QA-REPORT.md` has an
observed `PASS` with its own QA scenario and evidence, or the report explicitly records a
blocker/FAIL for the Manager; the real AC-F4.2 soak has passed with both runs at least
10×24 h apart on the same unchanged head; benchmark results meet AC-N2.1–N2.3 and AC-E.12;
all release-time items are verified; there is no outstanding QA FAIL or unrecorded manual
item. Until then the QA recommendation is `PENDING` or `BLOCKED`, never `PASS`.

## 7. Open questions / TBDs for owner or QA

| ID | Question that only owner/QA can confirm | Draft position (not approved) |
|---|---|---|
| TBD-01 | Confirm this reconstructed scenario catalogue and wording matches the intended original `QA-PLAN.md` v0.3 §4; the original is absent from the repo. | Use the 23 IDs in §4 mapped exactly as TRACEABILITY lists them. |
| TBD-02 | For S-07: approve the exact `qa-history` fixture files/commit recipe; choose the frozen Action ref (official RC tag when available versus pinned candidate commit such as `629fbc5a...`); choose how run 2 is triggered after the base advance while keeping the head unchanged; confirm when the 10×24 h clock starts. | Proposed shape in §4.1 using TE fixture geometry; clock starts at first actual QA run, not handoff. |
| TBD-03 | What is `qa-matrix` for? Confirm exact OS/Python matrix rows, workflow shape, expected evidence and whether it covers Action compatibility (AC-N5.1), CLI matrix (AC-N5.2) or another QA matrix. | Proposed in `E2E-SANDBOX-PLAN.md` §4 step 6 from SPEC §6.1; no workflow exists. |
| TBD-04 | Role of `qa-fresh` versus `conventiondrift-forks/qa-fresh` in AC-F10.2 (primary clean README-only setup and/or fork/read-only check); who approves any repo creation beyond the provisioned pair. | `qa-fresh` is the README-only target; fork kept unconfigured until clarified. |
| TBD-05 | Egress audit Modes A/B: confirm the official letter mapping, target QA repo, whether to use the existing `tests/e2e/templates/egress_audit.yml` wrapper or an OS/UID-level block, and who applies it on QA request. | Mode A = open/logging, Mode B = blocked; use existing template only if owner/QA approve; not OS-level firewall. |
| TBD-06 | `QA-REPORT.md` approval/sign-off format, who signs QA recommendation, how updates are versioned, and where artifacts are retained. | This draft's template; append-only updates. |
| TBD-07 | Which hosted benchmark runs count as QA acceptance for AC-N2.1/AC-N2.2/AC-E.12 (Set T `bench-10k`/`bench-500` T-040 versus project CI bench) and when the 5-run `main` baseline is ready for AC-N2.3. | Record only fresh hosted runs meeting SPEC/PLAN limits; hosted CON-59 project-CI bench passed 14/14 on 2026-12-18, but T-040 sandbox absolute benchmark FAILED unchanged stage budgets on 2026-12-19 (docs/PERFORMANCE.md); QA acceptance remains TBD/PENDING. |
| TBD-08 | Resolution of official release prerequisites (promotion of the `0.1.0` bump to `main`, tag push and release artifacts, published `v1`/PyPI trusted publisher) and who confirms each date. | Version/ruleset/environment setup is recorded in `docs/RELEASE-LOG.md`; `0.1.0` was promoted to `main` `987470a8`, the protected `v0.1.0` tag was created on 2026-12-19 and release run `50423429799` built/verified draft artifacts (isDraft=true; no PyPI/Marketplace publication). Remaining publication/QA release items stay BLOCKED/PENDING until verified; no settings changed by this docs draft. |
| TBD-09 | AC-R.4 needs at least 5 public "good first issue" issues at launch; who approves creating them and when they are verified. | Not created by QA; remains PENDING for owner/Manager. |

## 8. Document control

This is a draft for review on branch `docs/qa-release-plan-drafts` from `release/develop`
`22c430590650a772bd19b7bca686aa9d64ed7e4e`. It changes no code, workflow, budget, threshold,
repository setting or secret. After owner/QA review, any approved revision should be
committed with DCO sign-off and the normal review gates; until approved, this file and
`docs/QA-REPORT.md` are templates only.
