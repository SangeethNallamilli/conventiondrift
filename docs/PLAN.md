# PLAN.md: conventiondrift

Owner: Tech Lead. Version 0.2 (2026-11-12 ET). Task board added after the design gate (D-TL-08), against DESIGN.md 1.0, INTERFACES.md 1.0 (locked; content = 0.7 plus the gate's should-fix items), ADRs 0001–0005 Accepted, and SPEC.md rev 2 through SC-2.45 (144 ACs).
Gates: see GATES.md. The Tech Lead is interim Gatekeeper (D-TL-03), and the Security Reviewer owns the security gate.

## Phases
| # | Phase | Exit gate | Status |
|---|-------|-----------|--------|
| 0 | Team setup | All 12 agents confirmed | ✅ Done |
| 1 | Spec | Spec gate (D-TL-05) | ✅ Passed |
| 2 | Design | Design gate: Security Reviewer approves the ADRs (SR-004 open), Test Engineer confirms testability, Code Reviewer confirms spec fit, Architect locks DESIGN.md and INTERFACES.md | PASSED 2026-11-12 (D-TL-08); locked at 1.0, ADRs Accepted |
| 3 | Build | Merge gate per change (GATES.md) | Ready: first wave can start; no task can reach Done until U1 is resolved (see Blocked on user) |
| 4 | Integration and release candidate | All merge-gate checks green on the release candidate, TRACEABILITY.md complete | Not started |
| 5 | QA soak (at least 10 real days) | QA-PLAN.md fully run. Includes AC-F4.2's two runs 10 days apart (QA Q-7) | Not started |
| 6 | Release | Release gate (GATES.md) | Not started |

## Schedule constraints
- **Q-7 / AC-F4.2:** at least 10 calendar days are reserved between the first release-candidate QA run and the release-gate decision. The QA sandbox has to stay usable for that whole time (E2E-SANDBOX-PLAN.md).
- F10.1's published `@v1` release-candidate tag check needs a published tag, so it stays release-time; the live sandbox driver passed against pinned Action ref `ec34d79` in run `49951271027`.
- Set T is provisioned (T-038/CON-28 done) and the 29 live sandbox drivers passed in official run `49951271027` on `main` at `6bc2a24` (T-054/CON-56 done; see `docs/RELEASE-LOG.md`). Remaining benchmark and QA sandbox work is tracked by T-040 and T-043.
- **Protected release workflow (T-041 / CON-54):** `.github/workflows/release.yml` runs only on protected final `vX.Y.Z` tags on `main` and manual post-release-gate `publish=true` dispatches. A tag push builds the wheel, sdist and Action archive from one `src/` with a byte-identical hash check, refuses shipped `tests/` code or testkit/fault-seam identifiers, writes `SHA256SUMS` and `release-manifest.json`, signs one Sigstore build provenance attestation naming this repository and `release.yml`, and creates only a draft GitHub release. PyPI trusted publishing (OIDC, no password or API token) is a separate manual dispatch inside the `release` environment after the release gate. `v0.1.0` is tagged at `main` `987470a8` with a signed, attested draft release built by run `50423429799` on 2026-12-19; PyPI/Marketplace publication and the release-gate manual checks remain open.
- **Benchmark regression baseline (T-039 / CON-53):** the bench job now runs `tests/bench/test_benchmarks.py` alongside the near-cap bench and stays non-blocking, outside the required `ci` aggregate. Pull requests resolve the last 5 successful `main` bench runs' artifacts into `CD_BENCH_BASELINE` (read-only) and fail on a missing/insufficient baseline or a >20% median slowdown for B10k or B500; non-PR runs record the artifacts only. The live gate needs 5 successful `main` runs after promotion, so earlier PR runs fail closed as insufficient instead of inventing numbers. Thresholds and run counts are unchanged.

## Pre-assigned tasks
| ID | Task | Owner | Depends on | Checkers |
|----|------|-------|------------|----------|
| T-N2.3 | Branch with a deliberate, documented production-code slowdown for the AC-N2.3 benchmark-regression demo. It never merges. Release / DevOps opens and maintains the standing PR (T-037). | Software Engineer 3 | The benchmark stats hook and B10k/B500 exist in CI: T-033, T-039, T-052 | Code Reviewer (it must be clearly labeled and unmergeable), Test Engineer |

## Task board

**Key.** Owners: SE1/SE2/SE3 = Software Engineer 1/2/3 · RD = Release / DevOps Engineer · TE = Test Engineer · TW = Technical Writer · SR = Security Reviewer. Checkers: CR = Code Reviewer, TE = Test Engineer, SR = Security Reviewer.
**Checker rule.** Every code task: CR + TE. Add SR when the task touches git invocation, subprocess or interpreter launch, the token or the API, YAML/TOML parsing, escaping, or the Action shim, or when it touches another SECURITY-RULES.md "Review triggers" item (file discovery or reading, extraction regexes, output sinks, workflows, packaging, dependencies). Test-suite tasks (TE-owned): CR, plus SR for the joint TE+SR rows. RD tasks: CR + SR (workflows, packaging and dependencies are review triggers), plus TE where a test job is involved.
**Dependencies** are the tasks that must be **merged** before work on this one starts. Streams code against the I-11 contracts (T-005) and the `Components` seam (T-006, including the in-memory C3 stand-in), so they don't wait on each other's implementations; they meet in T-028.
**Critical modules (GATES.md #3: ≥95% branch coverage, ≥90% mutation score):** rule extraction **T-013 (SE1)**, checker mapping **T-015 (SE1)**, verdict engine **T-021 (SE2)**, before/after comparison **T-022 (SE3)**, escaping **T-023 (SE3)**. Where "checker mapping" ends is open question A-2.
**AC column:** AC IDs from TRACEABILITY.md that the task delivers. "(part)" means the AC also needs another task, listed in the same row or in the integration/e2e tasks. SEC-Txx are the TRACEABILITY.md §3 security tests the task has to pass.

### Merge-gate rule (applies to every task)
- A task is **Done** only when its PR is merged with **CI green against every GATES.md merge-gate threshold**: line coverage ≥90%, branch ≥85%, mutation ≥80% overall; ≥95% branch and ≥90% mutation on the critical modules; zero flaky tests and no CI retries; fast stage under 5 min; every AC it touches mapped to a test in TRACEABILITY.md, and every bug fix with a regression test. **All its listed checkers must have approved**, and the security gate must pass (no open High/Critical, clean dependency scan, no unvetted dependencies, no secrets).
- **Thresholds are never lowered** (GATES.md, TEAM.md rule 5). A task that can't meet one goes back to its owner, or to the Architect if it's a design problem. It is never waived.
- Builders don't approve their own work. Test failures go from the TE to the owner, and the TE never fixes production code.
- CI only runs once the project repo exists (T-002, blocked on U1). Until then, work can be written and reviewed on the shared box, but **nothing can be Done**.

### Phase A: Foundations
| ID | Title | Covers | ACs | Owner | Depends on | Checkers | User-blocked |
|---|---|---|---|---|---|---|---|
| T-001 | Package skeleton: `pyproject.toml` (src layout, `conventiondrift` console script, Python ≥3.11, no runtime deps), `src/conventiondrift/` and the `tests/` layout from TRACEABILITY §1.3, LICENSE (Apache-2.0), dev/test lockfile with exact versions and hashes | ADR-0001, ADR-0002 (layout) | AC-R.1 | RD | — | CR, SR, TE | — (local repo on the box) |
| T-002 | Create the GitHub project repo under the chosen owner, push T-001, protect `main`, set the required checks; enable GitHub private vulnerability reporting; CODEOWNERS putting `.github/workflows/` and `action.yml` under maintainer review (Security Reviewer, 2026-11-12) | — | (enables CI for every task) | RD | T-001 | CR, SR | **U1** |
| T-003 | CI fast stage and gate jobs: pytest (unit/spec/snapshot/property, fixed seed), coverage gate 90/85 plus 95 branch on critical modules, mutation job 80 / 90 critical, no retries, <5 min budget check, `secret-scan`, dependency vulnerability scan (covering `_vendor/`), SHA-pinned `uses:` check, lockfile-hash check, top-level `permissions: contents: read`, no `pull_request_target`, DCO check, traceability check hook (T-044); the pin check is a static lint in its own job, and the lockfile check runs before any install step, with `--require-hashes` (Security Reviewer, 2026-11-12); CON-95: the 300 s fast-stage budget measures only budgeted work steps (runner setup, tool/binary downloads and dependency installs excluded), fast jobs keep a 15-minute job cap for setup headroom, and the lockfile compile never auto-downloads CPython | GATES.md, SECURITY-RULES R5.3, R7.3–R7.4 | AC-N3.11 (part), AC-R.2 (CI part), AC-N3.5 (repo hygiene part) | RD | T-001 | CR, SR, TE | Runs only after T-002 (**U1**). Critical-module paths need A-1 and A-2 |
| T-004 | Vendor PyYAML 6.0.3 (pure-Python `lib/yaml/` only) into `src/conventiondrift/_vendor/`, add `_vendor/MANIFEST` SHA-256s, a CI check that re-extracts the pinned sdist and compares the files, and an import-resolution check (stdlib, `conventiondrift` and `_vendor` only) | ADR-0002 Amd 2–3, SR-005 | AC-N3.11 (vendor manifest), SEC-T16 | RD | T-001 | CR, SR, TE | — |
| T-005 | Error types and boundary dataclasses: `FileSkipped`, `ComponentError`, `GitUnavailable`; the immutable I-11 types (`InstructionFile`, `PyFile`, `SkippedFile`, `Policy`, `Rule`, `Conflict`, `Verdict`, `RuleResult`, `Result`); the I-10 `RuleMatch`, `Site`, `FileContext` and `Checker` Protocol | I-10, I-11 | — (foundation for all) | SE1 | T-001 | CR, TE | — |
| T-006 | Entrypoint `run(argv, env, *, components=None)` and the `Components` seam (`git_reader` with in-memory stand-in support, `checkers`, `extractor`, `history`, `renderer`, `github_client`, `github_base_url`); I-4 exit-code policy (0/1/2/3/4, 3 beats 1, head-only always 0); internal-error section rules (component + exception class + fixed message, never the exception message, a traceback, file content or env values); minimal fallback writer (DESIGN §4) | I-2, I-4 (exit codes), I-11, DESIGN §4 | AC-F7.4 (part), AC-N4.2 (part), AC-N3.15 (part: no shipped hook) | SE1 | T-005 | CR, TE, SR (T-22 fault seam, R4.2 error output) | — |
> **T-005b (TL, 2026-11-12 10:38 ET; Architect ruling on the TE's #10 notes).** SE1, a small follow-up PR on main after #10 merges, reviewed by CR and TE. It adds two I-13 invariants: `Policy` requires `script_paths == ()` for every checker except `logging`, and `Rule.scope_dir` has no leading or trailing slash. It also fixes the TE's 4 test-file mypy nits (test_checker_base.py:42 unused ignore, test_model.py:347 unreachable line, test_model.py:514/518 `effective_fail_on: str`). Notes (2), (4) and (6) are left to `mypy --strict`, and (5) is tested in C10. It doesn't block T-006a or anything downstream; it must merge before T-028.
> **Strict-xfail rule (TL, 2026-11-12 10:48 ET, from the CR on PR #13).** Any task PR that implements behavior covered by a strict xfail in the TE suites (notably T-031, T-032, T-033) must remove the matching xfail markers in the same PR. The CR checks this.
> **T-006 split (TL, 2026-11-12 10:35 ET, at SE1's request: unmerged dependencies and size; D-TL-15).** Both pieces are SE1's, reviewed by CR, TE and SR. **T-006a**: the `Components` dataclass (every field `None` means the production default, which T-028 wires) with the Architect's pinned Protocols for `git_reader`, `extractor`, `history`, `renderer`, `github_client` and the `github_base_url` type; the pure I-4 exit-code function over a generic outcome (including a generic usage-error category, so it imports nothing from T-007); the exception-to-`InternalError` helper (fixed message per the Architect's Q6 answer); and a `run()` skeleton that catches errors and maps exit codes. Depends on T-005 and the Architect's Q4–Q7 answers. **T-006b**: the minimal fallback writer (DESIGN §4, A-8), escaping only through `render/escape.py`, plus CLI-vs-Action output selection. Depends on T-006a and T-023. Mapping `UnresolvableRevision` to the usage-error outcome happens in T-031 (CLI) and T-028. **Every task that depended on T-006 now depends on T-006a** (T-010a, T-014, T-020, T-027); **T-028 also depends on T-006b**. Pipeline wiring stays in T-028.

> **D-TL-19 (11:01 ET):** T-007 depends on T-003. The required windows-latest leg must run `tests/security`, including the TE's PATH-hijack tests, and be green before T-007 merges (SR-013 Critical).


> **D-TL-20 (11:19 ET):** T-006c (SE1) changes `error_fail_on()` so a crash before the base config is read fails closed with exit 3 (SR-015). It waits for PM confirmation and for #15 to merge. CR, TE and SR review it, and it must land before T-028. T-028 adds the `BasePhaseDone` token required by the head-side C4 and C5 readers, with SR review.


> **11:29 ET assignments:** (a) The I-3 fail-on row now says action.yml declares `default: ""`, and empty means not set. T-029 (action.yml) owns this, and the CR checks it. (b) The GitTooOld fixed-text special case in `internal_error()` (I-14 L502) goes in T-007 (SE2), because T-007 defines GitTooOld and merges after #15, so core is on main by then. No stacking.


> **11:37 ET:** The I-4 ArgumentParser subclass, whose error() raises an internal usage error with exit 2 so argparse never raises SystemExit, goes in T-031. `--version` is handled before parsing in T-032.

| T-007 | C3 gitread, part 1: hardened process runner (argv lists only, fixed env, the full `-c` set, subcommand allowlist, SHA validation 40/64 hex, `--end-of-options`, `HOME` set to an empty temp dir); `resolve` (`rev-parse --verify --end-of-options <REV>^{commit}`), `is_shallow`, `has_object`, `merge_base`, `commit_date` | C3, DESIGN §3, I-11 C3 | AC-N3.1 (part), SEC-T10, SEC-T01 (subprocess only in gitread) | SE2 | T-005 | CR, TE, SR | — |
| T-008 | C3 gitread, part 2: `ls-tree` listing, `blob` via `cat-file --batch` on stdin, `changed_files` (`diff-tree -M`), `first_parent_chain` (`rev-list --first-parent --max-count=<R2.6 cap>`), the `patches` stream (`log --first-parent -p -U0 --no-ext-diff --no-textconv --no-color`); `GitUnavailable` mapping | C3, I-11 C3, ADR-0004 | SEC-T10, AC-E.8 (part: rename detection) | SE2 | T-007 | CR, TE, SR | — |
| T-009 | Path and file-read primitives: repo-root containment (reject absolute, `..`, drive and backslash forms), no symlinks (`lstat` on every component), size check before read (1 MiB for instruction, `.py`, manifest and lockfile; 64 KiB for config), decoding (UTF-8 and PEP 263) and binary detection | C4 (primitives, also used by C5), SECURITY-RULES R2.1–R2.4 | AC-N3.7, AC-N3.8, AC-N3.9, AC-E.15, AC-E.16 | SE3 | T-005 | CR, TE, SR | — |

### Phase B: Pipeline components
| ID | Title | Covers | ACs | Owner | Depends on | Checkers | User-blocked |
|---|---|---|---|---|---|---|---|
| T-010 | C4 discover: the S6 pattern table and scopes, the `paths` input, Python files in scope, default excludes plus the hard `.git/` and `node_modules/` exclusions (SC-2.43), the generated-file header check, R2.6 caps (≤200 instruction files, ≤100,000 `.py`), listing from a commit tree (through C3) and from the working tree (scan mode), `SkippedFile` reasons | C4, DESIGN §10 S6, I-5 excludes | AC-F1.1, AC-F1.2, AC-F1.3, AC-F1.4, AC-F3.11, AC-F3.13 (part), AC-F9.2, AC-F9.3 (applying the set), AC-E.1, AC-E.5, AC-E.18 (part), SEC-T10 (`.git/` never read) | SE3 | T-006, T-009 | CR, TE, SR (file discovery and reading) | — (A-3, A-4, A-5, A-6 affect it) |
> **T-010 split (TL, 2026-11-12, at SE3's request: too big for one reviewable change).** Each piece is SE3's, reviewed by CR, TE and SR, and the ACs above are shared across them. **T-010a**: commit-tree discovery (S6 patterns and scopes, `paths`/SC-2.46, `.py` in scope, default and hard excludes, the generated-file header, R2.6 caps, `SkippedFile`), plus the linear-time `globmatch` and its ReDoS test (Architect, 2026-11-12). Depends on T-006, T-009. **T-010b**: scan-mode working-tree walk, `.gitignore` loading and its pattern cap, and A-3's security conditions. Depends on T-010a. **T-010c**: manifest discovery and `discover/entrypoints.py` (A-4). Depends on T-010a. Architect ruling (DESIGN §12 A-3): `globmatch` is C4, built in T-010a; C4 does blob hashing and changed/unchanged in T-010b; C8 (T-020, SE2) owns difflib, the 5,000-line limit and the diff budget. **T-012 now also depends on T-010a** (C5 imports `globmatch`).
| T-011 | C5 policy, part 1: `policy.load_yaml()` (event-stream scan rejecting anchors, aliases and non-core tags, depth ≤10, 64 KiB, then `SafeLoader`), I-6 schema validation with a note plus default for each bad value, threshold-order fallback (S1), `limits.max-file-bytes` can only be lowered, containment check on `exclude`/`ignore[].file` paths | C5, I-6, ADR-0002 Amd 2 | AC-F9.11, AC-F4.10 (part), AC-F9.9 (part), SEC-T02, SEC-T09 (YAML depth, aliases, anchors) | SE1 | T-004, T-005, T-009 | CR, TE, SR | — |
| T-012 | C5 policy, part 2: precedence (input > config > defaults), effective `fail-on`, policy source (base-branch tip when gated, head when `none`, the analyzed commit in head-only mode, the scanned tree in scan mode), the effective exclude set (SC-2.41/2.43), per-rule ignores, `after_merge_notes`, I-7 marker side selection, invalid `history-days`/`comment`/`sarif` → note plus default | C5, I-4 (policy source), I-5, I-7, DESIGN §10 B7 | AC-F9.1, AC-F9.3, AC-F9.7, AC-F9.12, AC-F9.13, AC-F9.14, AC-F9.15 | SE1 | T-011 | CR, TE, SR (gated policy is a security control, D-PM-12) | — |
| T-013 | **[CRITICAL] C6 rule extraction:** Markdown segmenting (bullets, sentences, `.mdc` front matter skipped, code fences ignored, start lines), normalizing, the imperative pattern table as enumerable data (including `store / keep / represent X as Y`), R2.6 caps (≤500 rules and ≤5,000 candidate sentences per file), linear-time regexes in the ReDoS registry, I-7 marker attachment (same line or alone on the line above; unattached markers listed) | C6, DESIGN §7 steps 1–3, I-7 | AC-F2.1, AC-F2.2, AC-F2.3, AC-F2.4, AC-F2.8 (part), AC-F9.10, AC-E.2, SEC-T09 (ReDoS, caps) | SE1 | T-005 | CR, TE, SR (extraction regexes) | — (A-7) |
| T-014 | C7 checker framework: the fixed registry tuple, one shared AST walk per file dispatching to handlers, `FileContext` scope flags (is-test-file and is-script per B2, `__main__`, console-script entry points), `ProcessPoolExecutor` with ~64-file batches and output sorted by (path, line, col), per-file parse errors → skipped (`SyntaxError`, `RecursionError`, `MemoryError`, "syntax newer than analyzer"), isolation of a failing checker (`ComponentError("checker:<id>")`), incremental base (head − head(changed) + base(changed)), static purity ban for `checkers/` | C7, I-10, ADR-0003, ADR-0004, DESIGN §5 | AC-F3.1, AC-F3.10, AC-F3.13 (part), AC-E.14, AC-N3.1 (part), AC-F7.4 (part), SEC-T01, SEC-T09 (deep nesting) | SE2 | T-005, T-006 | CR, TE, SR (parses repo content; R1 static bans) | — (A-4 for console scripts) |
| T-015 | **[CRITICAL] C6 checker mapping:** run every checker's `match_rule`, highest `specificity` wins, a tie or no match → Not verifiable, rule identity (file after renames, normalized text), duplicate merge with `also_at`, conflict detection (S9 narrowed rule), scope dir, ignored flag | C6, DESIGN §7 steps 4–5, I-10 | AC-F2.5 (mapping algorithm; each checker's canonical sentence is in T-016–T-019), AC-F2.6, AC-F2.7 (part), AC-F4.8, AC-E.3 (part), AC-E.4, AC-E.20, AC-E.21 | SE1 | T-013 (I-10 Protocol from T-005) | CR, TE | — (A-2) |
| T-016 | Checkers: `logging` (default `script-paths`, B2) and `exceptions` | C7, I-6 `checkers.logging`, I-10 | AC-F3.2, AC-F3.7, AC-F3.12, AC-F2.5 [logging, exceptions] | SE3 | T-014 | CR, TE | — |
| T-017 | Checkers: `http-client` and `string-format` | C7, I-10 | AC-F3.3, AC-F3.6, AC-F2.5 [http-client, string-format] | SE2 | T-014 | CR, TE | — |
| T-018 | Checkers: `test-framework` (is-test-file not anchored to the root) and `type-hints` (`self`/`cls` ignored) | C7, I-10, DESIGN §10 B2 | AC-F3.4, AC-F3.8, AC-F2.5 [test-framework, type-hints] | SE3 | T-014 | CR, TE | — |
| T-019 | Checkers: `money` (experimental, off by default, the fixed I-8 word list and follows/contradicts rule) and `package-manager` (`manifest_sites`: lockfiles, `pyproject.toml` tables through stdlib `tomllib`, `requirements*.txt`; manifest size limits) | C7, I-8, I-10 `manifest_sites` | AC-F3.5, AC-F3.9, AC-F3.14, AC-F2.5 [money, package-manager], AC-N3.7 (part: manifests) | SE3 | T-014, T-009 | CR, TE, SR (TOML parsing of repo files) | — (A-4) |
| T-020 | C8 history: walk the first-parent chain back from the analyzed commit (stop after 200 consecutive pre-window commits or at the cap: ≤10,000 commits, ≤256 MiB patch bytes), map each line backward through the newest-first patches (DESIGN S4 as amended; C8 owns the 256 MiB cap), track each line's last-change date, classify with `start ≤ date ≤ end` (future-dated lines never recent; merged lines take the merge date), unavailable reasons, the history-failure path | C8, DESIGN §10 S4, FEASIBILITY F-1 | AC-F4.1, AC-F4.2 (part), AC-F4.13, AC-F4.15, AC-F9.6, SEC-T09 (history walk bounded) | SE2 | T-006, T-008 | CR, TE, SR (drives git through C3; R2.6 caps; parses repo patches) | — (A-3 for scan mode) |
| T-021 | **[CRITICAL] C9 verdict engine (pure):** the S1 algorithm in its fixed order, `pct_ge` integer math, `min-sites`, recent available vs unavailable (overall-only, never Migrating) | C9, DESIGN §10 S1 | AC-F4.3, AC-F4.4, AC-F4.5, AC-F4.6, AC-F4.7, AC-F4.12, AC-E.19 | SE2 | T-005 | CR, TE | — |
| T-022 | **[CRITICAL] C10 before/after comparison (pure):** cases 1–3, pre-existing, removed, rule identity across renames, `causing_files` (sorted by \|delta\| then path), `suggestion` (`replace` with the two-option swap, `tie`, `remove-or-rewrite`, `none`; SC-2.44) | C10, I-9 `case`/`causing_files`/`suggestion`, DESIGN §10 B5 | AC-F5.3 (part), AC-F5.4, AC-F5.6 (part), AC-F6.4 (part: suggestion data), AC-E.8, AC-E.9, AC-E.10, AC-E.11 | SE3 | T-005 | CR, TE | — |

### Phase C: Render, comment and SARIF
| ID | Title | Covers | ACs | Owner | Depends on | Checkers | User-blocked |
|---|---|---|---|---|---|---|---|
| T-023 | **[CRITICAL] Escaping** in `render/escape.py`: `md()`, `workflow_cmd()`, `workflow_prop()`, `output_heredoc()` (random delimiter verified absent from the value), `sarif_text()`; a static test that nothing else in `src/` escapes text and nothing writes `GITHUB_ENV`/`GITHUB_PATH` | C11, DESIGN §3a, SECURITY-RULES R3 | AC-N3.10 (part), AC-N3.13 (part), AC-E.17 | SE3 | T-005 | CR, TE, SR | — |
| T-024 | C11 render core and PR comment body: the single renderer over one `Result` plus the `previous_comment` flag; I-3 marker on line 1; the 7 finding fields with a one-sentence "why" and the diff block; tie and prohibition-only wording; last-line count; tone word list; resolved state; truncation at 65,536 characters on an entry boundary with a summary link; no body when nothing changed | C11, I-1, I-3 (line 1), ADR-0005 | AC-F5.1 (part), AC-F5.2 (part), AC-F5.5, AC-F5.7, AC-F6.3, AC-F6.4, AC-F6.5, AC-F6.6, AC-F6.7, AC-E.13 (part) | SE3 | T-005, T-023 | CR, TE, SR (output sink) | — |
| T-025 | C11 job summary, annotations and text format: every section (all verdicts, Not verifiable, Skipped files, pre-existing count, ignored, conflicts, notes, after-merge notes, the per-mode window anchor, analyzer Python, policy source, head-only reason and `fetch-depth: 0` hint, "no PR to compare", the read-only skip reason); annotations capped at 10 in report order with the "N not annotated" line; `--format text` | C11, I-1 (summary), DESIGN §4 | AC-F2.7, AC-F4.14, AC-F6.8 (part), AC-F6.9, AC-F6.13, AC-E.3, AC-N1.5 (part), AC-E.13 (part) | SE3 | T-024 | CR, TE, SR (output sinks) | — |
| T-026 | C11 JSON report (I-9: sorted keys, LF, sort orders, half-even rounding for display only, no timestamps or absolute paths) and SARIF 2.1.0 (plain-text messages, one result per PR-caused Stale finding) | C11, I-9 | AC-F2.8 (part), AC-F6.10, AC-F6.12 (part), AC-N4.1 (part) | SE3 | T-024 | CR, TE, SR (output sinks) | — |
| T-027 | C12 GitHub client: base URL only from `GITHUB_API_URL` (https only; http only via `Components.github_base_url`), token only from env (never in argv, URLs, errors or logs), no token on a cross-host redirect, 2 retries within 3 s then a note, read-only lookup (both I-3 identity checks), create/update the lowest-id match, **the I-3 converge-after-create**, SARIF upload (`commit_sha = GITHUB_SHA`, `ref = GITHUB_REF`), skip all writes when read-only or `comment: false`. **SR's five conditions on the converge delete must each have a test:** (1) deletes only on the current PR's issue number from the event payload; (2) every deleted comment passes both identity checks; (3) the kept comment (lowest id, compared as an integer) is never deleted; (4) at most 5 deletes per run; (5) fork and Dependabot runs make no writes, deletes included. Also covered: a 404 on a duplicate delete counts as success, never exit 3, and the body is re-applied only if the run's head SHA is still the PR head | C12, I-3, I-11 C12, ADR-0005, DESIGN §3a, §4 | AC-F6.1, AC-F6.2 (part), AC-F6.11 (part), AC-E.22 (part), AC-N3.6 (part), AC-E.24 (part), SEC-T12, SEC-T13 | SE2 | T-005, T-006 | CR, TE, SR | — |

### Phase D: Integration and the Action
| ID | Title | Covers | ACs | Owner | Depends on | Checkers | User-blocked |
|---|---|---|---|---|---|---|---|
| T-028 | Core pipeline in `run()`: the DESIGN §2 data flow; mode selection (compare / head-only / scan); merge-base as the comparison base; head-only fallback (shallow, missing object, no merge-base; PR head if present, else the checked-out commit); policy from both sides; incremental base; C12 lookup before render; `Result` assembly; every DESIGN §4 failure row | DESIGN §2, §4, ADR-0004, I-11 | AC-F4.11, AC-E.7, AC-F5.1 (part), AC-F5.2, AC-F5.3, AC-F5.6, AC-F7.1, AC-F7.2, AC-F7.3, AC-F7.4 (part), AC-N4.2, AC-E.12 (findings), AC-E.18 | SE1 | T-008, T-010, T-012, T-015, T-016, T-017, T-018, T-019, T-020, T-021, T-022, T-025, T-026, T-027 | CR, TE, SR (wires git, the token client and the sinks) | — |
| T-029 | C1 Action entry (Python): event parsing (base SHA, PR head SHA, never `GITHUB_SHA` for analysis), triggers (non-PR → summary only, exit 0; `pull_request_target` → refuse, exit 4), `fork`/`read_only` per B6, inputs read from env and validated, exactly 4 outputs through the `GITHUB_OUTPUT` heredoc, `GITHUB_STEP_SUMMARY`, annotations on stdout, report and SARIF under `$RUNNER_TEMP/conventiondrift/`, the `comment`/`sarif` toggles | C1, I-5, DESIGN §10 B6 | AC-F9.1, AC-F9.4, AC-F9.5, AC-F9.8, AC-F6.8, AC-N3.5, AC-N3.6, AC-E.6, AC-E.23, AC-E.24, AC-N3.13 (part) | SE2 | T-023, T-028 | CR, TE, SR | — |
| T-030 | Action shim: composite `action.yml` (inputs only through `env:`, no `${{ }}` in `run:`, no secret inputs, no `uses:`/fetch/`setup-python`/pip), the bash interpreter picker (tool cache `^3\.\d+\.\d+$`, real directories only, `-I` version check ≥3.11, `PATH` fallback resolved once, the exact Amendment 3 failure message, never writes `GITHUB_ENV`/`GITHUB_PATH`/`GITHUB_OUTPUT`), `"$PY" -I "$GITHUB_ACTION_PATH/entry/cd_action.py"`, `cd_action.py` putting only `<action_path>/src` on `sys.path` | C1 (shim), ADR-0002 Amd 2–3, DESIGN §3a, §8 | AC-N3.3, AC-N3.14 (part), AC-N3.2 (part: no setup fetch), AC-N5.1 (part), SEC-SR004, SEC-T16 | SE2 | T-004, T-029 | CR, TE, SR | — |

### Phase E: CLI
| ID | Title | Covers | ACs | Owner | Depends on | Checkers | User-blocked |
|---|---|---|---|---|---|---|---|
| T-031 | C2 CLI `check`: the I-4 synopsis; resolve each REV once (exit 2 if it isn't one hex SHA); compare mode on `merge-base(--base, --head)` with head-only fallback; scan mode (recent anchored at `HEAD`; uncommitted and untracked lines count as recent; `new-stale` can never be met, and the summary says so); `--format`, `--output`, `--comment-out`, `--summary-out`, `--previous-comment`, `--exclude`, `--config`, `--history-days`, `--fail-on`; usage errors exit 2 | C2, I-1, I-4 | AC-F6.12, AC-N4.1, AC-F9.15 (CLI part), AC-F5.4 (CLI part), AC-F9.3 (`--exclude`), AC-N5.2 (part) | SE1 | T-028 | CR, TE, SR (user-supplied revs reach git) | — (A-3) |
| T-032 | CLI `suggest-precedence` (the exact SPEC sentence, attribution, a placement; writes nothing; always exits 0) and `--version` | C2, I-4 | AC-F8.1, AC-F8.2 | SE1 | T-031 | CR, TE | — |
| T-033 | `--stats-out` benchmark hook [internal, no user docs]: the I-12 schema exactly (fixed stage names and order, all stages always present, monotonic seconds rounded to 3 places, the count fields); never changes results, no network | I-12, DESIGN §5 | supports AC-N2.1–N2.3 | SE1 | T-028, T-031 | CR, TE | — |
| T-034 | Performance verification and tuning against the DESIGN §5 per-stage budgets on B10k/B500, re-measuring the FEASIBILITY F-3 estimates on a real runner; any stage over 125% of budget gets fixed | DESIGN §5 | AC-N2.1 (part), AC-N2.2 (part), AC-E.12 (part) | SE2 | T-033, T-039 | CR, TE | Indirect (T-039 needs **U1**) |
> **CON-59 / T-034 evidence (2026-12-17):** performance method, local before/after stage numbers, hosted baseline evidence and residual E.12 risk are recorded in `docs/PERFORMANCE.md`. Earlier hosted confirmation (before the 2026-12-18 schema v3 runs recorded below and in docs/PERFORMANCE.md) was not green: `bd1f071` B10k failed wall on 3/5 and head-analyze on 4/5 jobs, and E.12 failed wall/base-analyze on 5/5 jobs (base 13.806-23.910 s); `d6848fe` E.12 also failed 5/5 walls. The user selected the optional C-API walker path; native and fallback local measurements, the CI build matrix, the release allowlist and remaining hosted-only limits (Slice 2C Action archive native delivery is implemented; its released-archive T-040 sandbox benchmark on 2026-12-19 failed unchanged stage budgets as recorded below and in `docs/PERFORMANCE.md`, and E.12 base was parse-bound before the native-parser pool fix) are documented in `docs/PERFORMANCE.md`. On 2026-12-18 the owner approved the hosted report write-floor format change. Schema `conventiondrift-report/2` (compact JSON with fixed-order six-element site arrays) was hosted-benchmarked on PR #263 head `47baf606` (run `50240505531`): B10k report 4.394-4.511 s and E12 report 4.511-4.653 s still exceeded the unchanged 3.75 s tolerance, so it was superseded by schema `conventiondrift-report/3` (per-side columnar `{cols, flags, lines, option_ids, option_names, paths}` preserving all v1 fields/values). Local v3 B10k report bytes fell to 98,974,460 (from v2 589,762,196 and v1 1,954,053,175; local report stage median 0.579 s) and B500 to 5,073,283 (v2 29,741,749; report stage median 0.040 s); hosted bench run `50251749932` at exact v3 code head `069c5d0f` (CI run `50251749941` green) passed all 12 timing/stage/near-cap tests: B10k wall 11.951-12.186 s with report 1.131-1.211 s, E12 wall 16.54-16.893 s with base-analyze 1.507-1.599 s and report median 1.158 s, B500 wall median 0.89 s; only the AC-N2.3 regression gates failed because the main baseline had 0/5 usable runs. After promotion of `release/develop` to main `7438fa76` and five successful main bench runs, `bench_baseline.py resolve` reports ready with main b10k medians `[10.035, 15.351, 12.119, 14.873, 15.271]` s and b500 medians `[0.771, 1.302, 0.906, 1.261, 1.342]` s; rerun `50257807816` attempt 2 at exact head `0412be83` (merged `355bb32d`; CI runs `50257807783` and main push `50263916069` green) passed all 14 tests first time, 0 rerun, 0 skipped: B10k wall median 10.994 s/report 0.737 s, E12 wall median 15.393 s/base-analyze 1.504 s/report 0.788 s, B500 wall median 0.875 s/report 0.049 s. T-034/CON-59 hosted performance budgets are green; no budget or threshold changed.

### Release / DevOps: CI, sandboxes and release
| ID | Title | Covers | ACs | Owner | Depends on | Checkers | User-blocked |
|---|---|---|---|---|---|---|---|
| T-035 | Action runner-matrix job: the shim on `ubuntu-latest`, `ubuntu-24.04`, `ubuntu-26.04`, `ubuntu-22.04`; proves each finds Python ≥3.11 with no download (ADR-0002 Amd 3) and that the F5.1 JSON and comment are byte-identical; CON-52: project CI `action-runner-matrix` runs the shim with no setup-python/download and the canonical F5.1 fixture through the Action entry on all four images, and `action-runner-matrix-verify` requires the four `report.json` files and comment bodies to be byte-identical | ADR-0002 Amd 3, SPEC §6.1 | AC-N5.1 (part) | RD | T-003, T-030 | CR, SR, TE | **U1** |
| T-036 | `cli-matrix` CI job on every event: PR sharded lanes (3 OS × Python 3.11) and serial full matrix (3 OS × Python 3.11–3.15) on push, schedule and workflow_dispatch, gated by `check_skip_ledger.py` and `check_skip_register.py` against `scripts/ci/skip_register.json`; CON-90 keeps skip totals pinned and derives each leg's test total by summing the manifest groups collected by its test jobs | SPEC §6.1, D-PM-21 | AC-N5.2 | RD | T-003, T-031 | CR, SR, TE | **DONE (CON-51)** |
| T-037 | Standing failing-PR demos in the project repo: action pin and dependency pin (N3.11), DCO (R.2), each with a passing control; open, label and maintain the N2.3 demo PR from T-N2.3; list them in RELEASING.md; the standing N3.11 demo PRs never run what they introduce: the action-pin demo uses a GitHub-owned action or an untriggered workflow, and the dependency-pin demo is never installed (Security Reviewer, 2026-11-12) | E2E-SANDBOX-PLAN §8 | AC-N3.11, AC-R.2, AC-N2.3 (demo) | RD | T-003 (and T-N2.3 for the N2.3 demo) | CR, SR, TE | **U1 resolved; CON-63 adds RELEASING.md, `scripts/ci/demo_prs.py` (dry-run default, `--apply` idempotent creator with offline safety tests), creates standing PRs #233-#238 with approval, and fixes `check_action_pins.py` missing `- uses:` steps, quoted keys and flow mappings; N2.3 demo waits for T-N2.3/CON-60** |
| T-038 | Set T sandbox setup (E2E-SANDBOX-PLAN §4 steps 1–5): org defaults, `e2e-main` with code scanning and Dependabot, the fork, `bench-10k`/`bench-500`, the App installed on selected repos only, the smoke test, RELEASE-LOG.md | D-TL-01, D-TL-06, E2E-SANDBOX-PLAN §2–§4 | enables the 27 sandbox rows (TRACEABILITY §5.5) | RD | — | SR (reviews the setup), TE (smoke test as a user) | **DONE (CON-28)** |
| T-039 | Project-CI benchmark regression job (N2.3): 5 fresh `ubuntu-latest` runs, PR median vs median of the last 5 `main` runs, fail at >20%, plus the per-stage 125% check from `--stats-out` | TEST-STRATEGY §4, DESIGN §5 | AC-N2.3 (part) | RD | T-003, T-033, T-052 | CR, SR, TE | **U1 resolved; CON-53 implements artifact baseline + PR gate; live baseline is ready with five successful `main` runs and the regression gate is green in hosted bench run `50257807816` attempt 2 at `0412be83` (docs/PERFORMANCE.md); T-040 sandbox Action runs executed on 2026-12-19 against the released `v0.1.0` native archive and FAILED unchanged stage budgets (docs/PERFORMANCE.md); hosted project-CI evidence remains green** |
| T-040 | Sandbox absolute benchmarks on `bench-10k`/`bench-500`: 5 fresh jobs, every one under the limit; the E.12 5,000-file timing | TEST-STRATEGY §4 | AC-N2.1 (part), AC-N2.2 (part), AC-E.12 (timing) | RD | T-030, T-038, T-052 | CR, SR, TE | **EXECUTED 2026-12-19 AGAINST RELEASED `v0.1.0` NATIVE ACTION ARCHIVE; FAILED UNCHANGED BUDGETS:** B500 passed 5/5 (walls 5.197-7.776 s <15 s, all stages within 125%); B10k walls 38.427-51.108 s all <60 s but 3/5 failed `head-analyze` 31.720-37.732 s >31.25 s ceiling (2/5 pass); E.12 0/5 pass (3/5 walls >=60 s, all 5 `base-analyze` 10.073-18.650 s >6.25 s, 2/5 `head-analyze` also over ceiling; expected finding matched). No budget/tolerance changed; remediation and re-evidence open (docs/PERFORMANCE.md). |
| T-041 | Protected release workflow: protected tag; wheel, sdist and Action tree built from the same `src/` with a hash-match check; signing and build provenance; PyPI trusted publishing only (no publish before the release gate); packaging check that no `tests/` code or `conventiondrift_testkit` ships | ADR-0002, SECURITY-RULES R7.5, R8.1, I-2 (T-22) | AC-N3.12 (part), AC-N3.15 (part), AC-R.9 (part) | RD | T-003, T-004, T-030, T-031 | CR, SR, TE | **U1 resolved; CON-54 implements workflow, build script, docs and offline checks; `v0.1.0` was tagged at `main` `987470a8` on 2026-12-19 and release run `50423429799` built/verified the signed, attested draft release artifacts (isDraft=true); PyPI trusted publisher/publication and Marketplace remain release-time (user PyPI account)** |
| T-042 | PyPI name protection: pending trusted publisher for `conventiondrift`; a code-free `0.0.0` placeholder through T-041 **only if the user explicitly says yes** (D-TL-06; T-17 High). Re-check the PyPI and Marketplace names just before creating anything | D-TL-06, E2E-SANDBOX-PLAN §5.4 | — | RD | T-041 (placeholder path only) | SR | **U3** (and U1) |
| T-043 | Set Q sandbox (E2E-SANDBOX-PLAN §4 step 6, §7): `qa-matrix` at the first release candidate; `qa-history` created ≥10 days before the release gate, with the first F4.2 run handed to QA; `qa-fresh` and its fork at release-candidate time, unconfigured; `egress-audit.yml` Modes A/B when QA asks | D-TL-01 addendum, D-TL-05 items 3–4 | enables AC-F10.1, AC-F10.2, AC-F4.2 (QA S-07), AC-F2.1, AC-N3.2, AC-R.7 (QA side) | RD | T-041 (first RC) | SR, QA / Verifier (as a user) | **PROVISIONED (CON-62, 2026-12-17):** public `qa-matrix`, `qa-history`, `qa-fresh` and `conventiondrift-forks/qa-fresh` fork exist (README-only minimal shapes); soak handoff at main `629fbc5a` on 2026-12-17T17:10:52Z, earliest release-gate date 2026-12-27; release setup (2026-12-18) merged/promoted the `0.1.0` bump to `main` `987470a8` with active `release-tags-protected` ruleset id `29879409` on `refs/tags/v*` and `release` environment id `31252041654` with required reviewer and custom tag policy `v*.*.*` (no secrets). On 2026-12-19 the protected annotated `v0.1.0` tag was created at `main` `987470a8` and release run `50423429799` built/verified the draft release artifacts (isDraft=true; no PyPI/Marketplace publication); QA F4.2/AC-F10.2 runs and missing plan text remain pending. See `docs/RELEASE-LOG.md`. |

### Test Engineer: test suites (checked by CR; joint TE+SR rows also by SR)
| ID | Title | ACs | Owner | Depends on | Checkers | User-blocked |
|---|---|---|---|---|---|---|
| T-044 | Fixture builders `fx.*` (real git, controlled `GIT_COMMITTER_DATE`, base branch with commits after the merge base), `conventiondrift_testkit` (`InjectedFault`, `FaultyComponent`) under `tests/`, and `tools/check_test_traceability.py` (`--planned` mode first, then enforcing merge gate #6) | enables all; merge gate #6 | TE | — (lands on T-001) | CR | — |
| T-045 | `fake_gh` (stateful; asserts zero write calls; 401/403/404/5xx/timeouts/malformed JSON; cross-host 302), emulation of `GITHUB_EVENT_PATH`/`GITHUB_OUTPUT`/`GITHUB_STEP_SUMMARY`, the workflow-command parser, `net_monitor` | enables Action-level tests | TE | T-044 | CR, SR (token and egress harness) | — |
| T-046 | Spec, unit and property suites for F1–F3 and the discovery and encoding edge cases | AC-F1.1–F1.4, AC-F2.1–F2.8, AC-F3.1–F3.14, AC-E.1, AC-E.2, AC-E.5, AC-E.14–E.16, AC-E.18 | TE | T-044 | CR (SR for AC-F2.1, AC-F3.10) | — |
| T-047 | Suites for F4 (history, verdicts, window, forged dates, head-only), plus F9.6, E.7 and E.19 | AC-F4.1–F4.15, AC-F9.6, AC-E.7, AC-E.19 | TE | T-044 | CR (SR for AC-F4.15) | — |
| T-048 | Suites for F5–F7 and the comment edge cases, with the approved snapshots in `tests/snapshot/approved/` (**PM sign-off** on each), including the I-3 converge tests (concurrent runs, 404 delete, a slower run never overwriting a newer body) | AC-F5.1–F5.7, AC-F6.1–F6.13, AC-F7.1–F7.3, AC-E.3, AC-E.4, AC-E.8–E.13, AC-E.20–E.24 (local parts) | TE | T-045 | CR | — |
| T-049 | Suites for F8, F9 and the silence rule | AC-F8.1, AC-F8.2, AC-F9.1–F9.15, AC-N1.5 (spec part) | TE | T-045 | CR (SR for AC-F9.12, F9.13, F9.15) | — |
| T-050 | Joint security suites: SEC-T01, T02, T09, T10, T12, T13, T16, SR004, plus the local parts of AC-N3.1, N3.5–N3.10, N3.13, N3.15, AC-E.6, AC-E.17 | AC-N3.1, AC-N3.3 (unit), AC-N3.5–N3.10, AC-N3.13, AC-N3.15 (spec part), AC-E.6, AC-E.17 | TE (joint TE+SR) | T-044, T-045 | CR, SR | — |
| T-051 | Harness and determinism suites: F7.4 and N4.2 through `run(components=…)`; N4.1 five runs byte-identical; F4.2 shifted clock and re-created merge commit; the remaining property suites (fixed seed in CI, nightly random seeds); CON-94: the nightly random-seed lane runs on Python 3.11, 3.14 and 3.15 (pre-release 3.15.0a8 could not import hypothesis 6.170.15; GitHub's stable 3.15.2 runs it cleanly) | AC-F7.4, AC-N4.1, AC-N4.2, AC-F4.2 (TE part) | TE | T-044 | CR, SR (AC-N4.2 token/content check) | — |
| T-052 | Benchmark tooling: `tools/gen_bench_repo.py` (seeded; D-PM-13 composition for B10k and B500) and `tests/bench` | AC-N2.1, AC-N2.2, AC-N2.3, AC-E.12 (test code) | TE | — (lands on T-001) | CR | — |
| T-053 | Evaluation: an eval set of ≥30 real repos at pinned SHAs, labeled blind to the tool's output; the synthetic checker × verdict grid; the ≥20 Stale floors; the harness; `eval/output.json`; the published-numbers check | AC-N1.1, AC-N1.2, AC-N1.3, AC-N1.4 (check), AC-N1.5 (eval part) | TE | — to start (curation); the harness run needs T-031 | CR | — |
| T-054 | e2e sandbox drivers (`tests/e2e/`): the live parts of every Set T row | AC-F2.1, AC-F4.11, AC-F5.1, AC-F6.2, AC-F6.8, AC-F6.11, AC-F10.1, AC-N3.1–N3.6, AC-N3.10, AC-N3.13–N3.15, AC-N5.1, AC-E.6, AC-E.22–E.24, AC-R.7, SEC-T12 live, SEC-SR004 live (live parts) | TE | T-038 | CR, SR (joint rows) | **DONE (CON-56)** |
| T-055 | Release and hygiene tests, plus `tests/manual/CHECKLIST.md` | AC-R.1, AC-R.3, AC-R.4, AC-R.5, AC-R.6, AC-R.8, AC-R.9, AC-N3.12, AC-N3.15 (artifact part), AC-N3.4 (docs lint), AC-R.7 (docs part), AC-F10.2 (README pre-check) | TE | T-044 | CR, SR (AC-N3.12, N3.15) | — |

### Technical Writer: docs
| ID | Title | ACs | Owner | Depends on | Checkers | User-blocked |
|---|---|---|---|---|---|---|
| T-056 | Community files: CONTRIBUTING.md (DCO sign-off, no CLA), CODE_OF_CONDUCT.md, CHANGELOG.md skeleton, issue templates (bug, false positive, new-checker request). The Security Reviewer places SECURITY.md and THREAT-MODEL.md, which it owns | AC-R.2 (docs), AC-R.3, AC-R.8 | TW | — (lands on T-001) | CR; PM confirms the R ACs at release (SPEC §5 R) | — |
| T-057 | README: quickstart equal to Appendix A verbatim (`concurrency` only as an optional extra, D-PM-23), the known-limits section (F3.9 package-manager limit, `fetch-depth: 1` gives no PR warnings per D-PM-11, Dependabot PRs get no comment, the runner-Python syntax limit per D-PM-21), "How this compares" (D-PM-02 claims only), a Security section linking SECURITY.md, the exact permissions, "no telemetry"; T-23 hardening guidance: make the conventiondrift check a required status check, protect `.github/workflows/` with CODEOWNERS, use `fail-on` only together with branch protection (Security Reviewer, 2026-11-12) | AC-R.5, AC-F10.2 (docs), AC-N3.4 (docs), AC-R.7 (docs) | TW | T-029, T-030, T-031 | CR; PM; SR (T-23 section); QA verifies at release | **DONE (CON-57)** |
| T-058 | Docs site: one page per checker (what it detects, limits, how to silence it), how-tos, a full reference of every [stable] item (I-1, I-3, I-4, I-5, I-6, I-7, I-8, I-9; **not** I-12 `--stats-out`, which is internal with no user docs per D-PM-22 Add. 2 / D-PM-23), how-it-works, troubleshooting, platform notes from the §5.7 skip register | AC-R.6 | TW | T-016, T-017, T-018, T-019, T-029, T-031 | CR; PM; QA verifies at release | **DONE (CON-58)** |
| T-059 | Accuracy page: precision/recall, counts, eval-set commit, method, published set and rerun command, matching `eval/output.json` | AC-N1.4 (docs) | TW | T-053 | CR, TE (published-numbers check) | — |
| T-060 | At least 5 open "good first issue" issues at launch | AC-R.4 | Technical Writer (drafts issue text; Release / DevOps opens them once the repo exists) | T-002 | PM | **U1** |

### Per-owner count
| Owner | Tasks |
|---|---|
| SE1 | 10 (T-005, T-006, T-011, T-012, T-013, T-015, T-028, T-031, T-032, T-033) |
| SE2 | 10 (T-007, T-008, T-014, T-017, T-020, T-021, T-027, T-029, T-030, T-034) |
| SE3 | 10 (T-009, T-010, T-016, T-018, T-019, T-022, T-023, T-024, T-025, T-026), plus the pre-assigned T-N2.3 |
| RD | 13 (T-001–T-004, T-035–T-043) |
| TE | 12 (T-044–T-055) |
| TW | 4 (T-056–T-059) |
| TBD | 1 (T-060) |
| **Total** | **60 board tasks + T-N2.3 = 61** |

Streams: **SE1** has foundations, rules, policy, integration and the CLI (critical: extraction and mapping). **SE2** has git, the checker framework, history, verdicts, GitHub and the Action (critical: verdicts). **SE3** has file safety, discovery, checkers, compare and render (critical: compare and escaping).

### Critical path
T-001 → T-005 → T-006 → T-014 → T-016…T-019 (the 8 checkers) → T-028 → T-029 → T-030 → T-041 (first RC) → T-043 (`qa-history` and the **≥10-day QA soak**) → release gate.
- **Gating everything:** **U1 → T-002**. No task can be Done until the project repo and CI exist. U1 resolved 2026-11-12; T-002 unblocked.
- **Near-critical chains, same depth into T-028:** T-005 → T-013 → T-015; T-005 → T-009 → T-011 → T-012 (T-011 also needs T-004); T-005 → T-007 → T-008 → T-020; T-005 → T-023 → T-024 → T-025/T-026.
- T-038 and T-054 are done; T-040 ran on 2026-12-19 against the released `v0.1.0` archive and failed the unchanged stage budgets (remediation open; docs/PERFORMANCE.md). The `v0.1.0` tag and draft release artifacts exist; public release publication and the published release-candidate tag half of F10.1 remain release-gate work.

### First wave (no unmet dependencies, not user-blocked)
T-001 (RD), T-044 (TE), T-052 (TE), T-053 (TE, curating the eval set), T-056 (TW). As soon as T-001 merges: T-003, T-004 (RD); T-005 (SE1); then T-006, T-013 (SE1), T-007, T-021 (SE2), T-009, T-022, T-023 (SE3).

## Carried should-fix items (D-TL-08): all CLOSED
| # | Item | Owner | Would have blocked | Status |
|---|---|---|---|---|
| 1 | DESIGN L4 cited INTERFACES v0.6 | Architect | T-028 (spec references) | **CLOSED**: DESIGN 1.0 L4 cites INTERFACES v1.0 (09:00 ET) |
| 2 | I-3 converge: a 404 on deleting a duplicate counts as success, never exit 3 | Architect | T-027, T-048 | **CLOSED**: INTERFACES 1.0 I-3 L44 |
| 3 | I-3 converge: last-writer-wins on the kept body; pin it or document it | Architect | T-027, T-048 | **CLOSED**: the body is re-applied only if the run's head SHA is still the PR head (I-3 L44). SR's five delete conditions were added at the same time; they are part of T-027's security check |
| 4 | TE asks: pin the stats schema; C12 base URL only from `GITHUB_API_URL` or the seam; allow a C3 stand-in through `components` | Architect | T-033, T-039, T-N2.3 (schema); T-027, T-045 (base URL); T-006, T-044, T-051 (stand-in) | **CLOSED**: I-12 schema pinned; I-11 C12 row and DESIGN §3a; I-11 "Replaceable through `Components`" (`git_reader` stand-in, `github_base_url`) |

## Blocked on user
| # | What the user must do | Tasks waiting on it |
|---|---|---|
| U1 | Say **which GitHub account** owns the real project repo and the sandbox orgs (the `OWNER` in `OWNER/conventiondrift@v1`) | T-002 directly, and so **Done for every task** (CI); T-035, T-036, T-037, T-039, T-041, T-060; T-034 indirectly; also part of U2 and U3 tasks | **RESOLVED 2026-11-12:** account SangeethNallamilli (user, t8u).
| U2 | **Create the 4 sandbox orgs** (2FA on) and **register the 2 GitHub Apps**, installed on "Only select repositories", with each private key handed over only in the user's 1:1 chat, never a group chat (E2E-SANDBOX-PLAN §5) | T-038, T-040, T-043, T-054; and every sandbox-only AC (AC-F6.11, F10.1, F10.2, N2.1, N2.2, N3.4, N3.14, N5.1) | **2026-11-12 user direction:** use well-known public OSS repos read-only as fixtures; PR-mode E2E on forks in the user account only. **RESOLVED for Set T:** T-038/CON-28 provisioned and T-054/CON-56 live drivers passed 29/29 in run `49951271027` on `main` at `6bc2a24` (see `docs/RELEASE-LOG.md`); **RESOLVED for Set Q:** T-043/CON-62 provisioned public `qa-matrix`, `qa-history`, `qa-fresh` and its fork on 2026-12-17 (soak handoff; see `docs/RELEASE-LOG.md`); T-040 sandbox benchmark ran on 2026-12-19 against released `v0.1.0` and failed unchanged stage budgets, so it remains open for remediation (docs/PERFORMANCE.md).
| U2b | **Create one free GitHub org** (2FA on) to own the fork for real fork-PR tests; a user account cannot fork its own repo (QA, 2026-11-12) | AC-N3.6, AC-E.6; T-038, T-054 | **RESOLVED 2026-11-12:** org `conventiondrift-forks` (user, t16u).
| U3 | **PyPI placeholder decision:** accept the T-17 (High) name-squat risk until release (D-TL-06 default, no upload), or allow a code-free `0.0.0` through trusted publishing from the protected release workflow. A PyPI account with 2FA is needed for publishing either way | T-042 only (the default path needs no upload); T-041's real 0.1.0 publish needs the PyPI account |
| U4 | Provide the **Code of Conduct enforcement contact** (an email or other channel) for CODE_OF_CONDUCT.md | T-056 (completion) | **RESOLVED 2026-11-12** (user, t10u).

## Open questions for the Architect

**Status 2026-11-12 09:09 ET:** The Architect answered A-1 to A-8 in DESIGN.md §12. A-2 has been confirmed by the Test Engineer (paths in TEST-STRATEGY §2). A-3 passed security with six conditions (O_NOFOLLOW + fstat on the handle, skip special files, walk caps, a .gitignore size/pattern cap with linear-time glob matching and a ReDoS test, a difflib line threshold, no git calls); the Architect will add them to DESIGN §12, and they apply to T-009, T-010 and T-031. The PM can still overrule A-6. The rest are closed.

| # | Question | Affects |
|---|---|---|
| A-1 | **Module map.** Only some paths are fixed (`src/conventiondrift/_vendor/`, `entry/cd_action.py`, `render/escape.py`, `checkers/__init__.py`, `conventiondrift.policy.load_yaml`, `conventiondrift.action`). Which module holds each of C1–C12, the error types and `Components`? The coverage and mutation configs for the critical modules, and the static tests ("subprocess only in gitread", "no escaping outside escape.py"), need exact paths | T-003, T-005, T-006, T-050 |
| A-2 | **Where "checker mapping" ends** (GATES.md #3): is it only C6's selection logic (T-015), or does each checker's `match_rule` (I-10, in T-016–T-019) also fall under the 95% branch / 90% mutation thresholds? (TE to agree) | T-003, T-015–T-019 |
| A-3 | **Scan-mode recent lines:** I-4 says uncommitted and untracked lines count as recent, but the C3 allowlist has no worktree diff, `status` or `ls-files`. How does C8/C4 find uncommitted lines (compare working-tree bytes to `HEAD` blobs in Python?) and untracked files (a filesystem walk?), and does `.gitignore` apply in scan mode? | T-010, T-020, T-031 |
| A-4 | **Manifests and console scripts:** the I-11 C3→C4 output lists only `InstructionFile[]`, `PyFile[]` and `SkippedFile[]`, but C7 takes "manifests" too. Which component discovers and size-checks `pyproject.toml`, `requirements*.txt` and the lockfiles, and at what scope (root only, or per instruction-file scope)? Which component parses `pyproject.toml` console-script entry points for the logging `FileContext` (AC-F3.12)? | T-010, T-014, T-016, T-019 |
| A-5 | **R2.6 cap order:** when a cap is hit (instruction files, rules, candidate sentences, `.py` files, commits, patch bytes), which items are kept? For example the first N by path. And which component enforces each cap? AC-N4.1 determinism depends on it | T-010, T-013, T-020 |
| A-6 | **Scope of a `paths`-given file:** AC-F9.2 analyzes `docs/RULES.md`, which matches no S6 pattern. Does it scope to its own folder (`docs/`) or to the whole repo? | T-010 |
| A-7 | **I-6 wording:** the `exclude:` comment in the I-6 example (L110) says config entries are "added to built-in defaults", but I-5 L95 / SC-2.41 add them to the *effective* set, which is the input when one is given. I-6 is [stable] and the Technical Writer documents from it; this is the same kind of contradiction as N1 | T-012, T-058 |
| A-8 | **Owner of the minimal fallback writer** (DESIGN §4: "a minimal fallback writer that needs no renderer"): the entrypoint (T-006) or C11? Where does its output go in Action mode (summary only)? | T-006, T-028 |

## Doc drift noticed while planning (non-blocking; for the named owners)
- **TE:** TRACEABILITY SEC-T10 `test_sec_t10_subcommand_allowlist` lists 6 subcommands, but DESIGN 1.0 §3 allows 8 (`rev-list` and `merge-base` added). The AC-N5.1 fixture note says "3.10-parseable syntax", but DESIGN §8 now says 3.11. The header baseline still reads "through SC-2.35" and "INTERFACES read at DRAFT 0.3". TEST-STRATEGY.md status still says DRAFT.
- **SR:** SECURITY-RULES.md R1.3 still allows a vendored `tomli` fallback for Python 3.10, which ADR-0002 Amendment 3 removed.

> 2026-11-12 12:15 ET follow-ups from #21: SR-F1 md_cell backslash escape (SE3, before release); SR-F2 _BACKTICK_RUN ReDoS registry entry and adversarial test (with SEC-T09); TE pins 4 heredoc delimiter line cases (te/ follow-up).
- 12:53 ET follow-ups from SR on #22: SR-015 c1 test (TE/T-028); c2 exit-0 section proof (T-006b/T-028); c3 docs note recommending explicit fail-on (TW); F2 config_known_present set-once or derived from BasePhaseDone, plus an AST-scan rule (T-028).
- 12:55 ET T-028: drop disabled rules before C9/C10; filter sites by scope_dir; render 'experimental, off by default' from Policy.checkers (AC-F3.14).
- 12:58 ET AC-F9.1: invalid fail-on fails on every run with a message listing none/new-stale/any-stale, for the Action input (T-029) and the CLI flag (T-031). The Architect picks the exit code and where the check lives. Trace it to AC-F9.1; #22 is only a backstop.
- 13:00 ET #19 Low L-2 deferred: must land before release.
- 13:02 ET T-029/T-031: reject invalid fail-on with exit 2, with a message listing none/new-stale/any-stale (AC-F9.1, I-3/I-4).
- 13:09 ET T-010b BLOCKED until I-5 has the SR N4 additions (Architect). T-009 Lows N1-N3 (SE3) before release. #23 merge also needs the windows-latest leg.
- 10:58 ET T-008 must include: SR N-1 fsmonitor behaviour test, SR N-4 process-tree kill on timeout (plus the Protocol assignment check).
- 10:59 ET SR F1-R (Medium, before release): acceptance condition on T-028/T-029/T-031: an invalid explicit fail-on is rejected with exit 2 BEFORE base_fail_on is recorded (so an invalid value can never fall through to a `none` base). Ties to AC-F9.1.
- 11:01 ET T-028/C5 conditions (SR on T-021): enforce I-6 Threshold ranges (min_sites>0, holds>=0); drop disabled rules and apply the scope_dir filter before C9; C11 escapes repo strings through T-023. Follow-ups: T-021 F2 (frozenset recent_lines) and F3 (C7 unique sites). TE follow-ups on #26: SR Lows.
- 11:07 ET Architect T-008 rulings (I-14 item 9): GitReaderProtocol gains close(). The T-006a Protocol and test stand-ins get a no-op close(); T-028 must call close() in finally. patches(from_sha: str | None, ...) is newest first; C8 owns the 256 MiB cap. blob uses long-lived cat-file processes. T-020 row reworded to backward mapping.
- 11:07 ET CR1 on #22: Should-fix follow-up (SE1, test-only, its own PR after #22 merges): INVALID_EXPLICIT needs case-only variants (NONE, None, Any-Stale) to kill the casefold mutant at core.py:113. T-028/TE SR-015 property test: pin that RunContext.config_known_present can't be cleared once set (with F2).
- 11:08 ET Architect rulings from CR2's #25 review. I-10 'RuleMatch validity': model.py RuleMatch.__post_init__ rejects an empty union or an overlap (SE1, in T-005b or a small se1/ PR; CR1 + TE). T-015 checks that sets are inside the checker's options, and an invalid match is the checker's ComponentError. T-021 backstop: an invalid match gives Not verifiable (SE2, #25). I-13 'decide() guards': decide() raises ValueError unless min_sites>=1, holds>=1, 0<=following<=relevant, giving ComponentError('verdicts') and exit 3 (SE2, #25). I-6 ranges pinned: holds 1..100, stale/migrating 0..100 (out of range gets the default plus a note) — enforce in C5/T-028.
- 11:21 ET T-028 also: convert decide() ValueError into ComponentError('verdicts') (I-11 keeps C9 pure); see the #25 description for the other T-028 acceptance items.
- Follow-ups (2026-11-12, CR2 #24 review): T-008 PR1's N-4 widened to kill the process group, a non-blocking close(), and a grandchild-holds-pipes test (CR2 S1). T-008 PR2 adds a multi-chunk MiB stdout runner test (CR2 S3).
- Follow-up (SR #25 F4, Low): T-021 adds negative-threshold tests (author of #25).
- T-010b part 2 (SE3): .gitignore loading+cap, user excludes in walk (needs T-010a globmatch), blob hashing + changed/unchanged (needs T-008 ls-tree). Separate PR by dependency.
- T-008 follow-ups (SE2): killpg with a reused group id; taskkill /T after the root process exits; daemon reader thread when a process leaves git's group.
- RD #19 follow-up (CR1+SR): critical-module coverage gate 95 to 90 (D-TL-29); check_dco.py checks the noreply identity; lint covers tests/; pin git-minimum apt packages; confirm the mutation job produces a score. **Not applied:** `scripts/ci/check_coverage.py` still enforces `CRITICAL_BRANCH_MIN = 95.0` and GATES.md item 3 keeps 95% branch, and GATES.md forbids lowering a threshold without a DECISIONS.md entry, so the 95 to 90 change needs the owner's decision and a decision record before it can be made.
- T-010b part 2 / SR #28 L1 (blocking condition): wire is_hard_excluded/read_unless_hard_excluded into gitread/C5 and every caller; make read_worktree_file non-public. Any PR adding a direct unguarded worktree read = blocking Medium.
- T-014 follow-ups (from SE2): T-016..T-019 register their checkers in REGISTRY. T-028: pass only enabled checkers; a checker failing on either side counts as failed on both; add context_changed_paths to the changed set; map errors() via core.internal_error; put files_parsed/ast_nodes/workers into I-12. T-029: keep cd_action top-level code under `if __name__ == '__main__'` (spawn re-imports). TE: the SEC-T01 purity test can copy tests/unit/test_checkers_purity.py.
- #43 follow-ups (2026-11-13 00:55 ET, queued until the owner activates them): SR L-43-1 and I-1 (a flaky macOS runner now blocks merges); TE notes on the §5.7 rows and a test_no_fd_leak macOS variant; RD ci.yml test-macos timeout 10 to 20 min; macOS branch-protection entries CLOSED (owner via RD 01:33 ET: "Skip it; the ci check already covers macOS."). Timing-test hardening for test_rules_extract.py:599 (SR I-1) is queued, not started (owner: "Not yet, don't start the timing-test PR.").
- Follow-up (D-TL-30): restore the macOS CI legs as blocking once runners are reliably assigned.
- Release condition (SR R-19-1): before release, either restore macOS to ci or record an explicit acceptance of untested macOS behaviour (APFS case-insensitive hard-excludes, PATH hijack) in the release notes or threat model. Needs a user decision at release time.
- T-008 follow-ups (CR1 #29): shallow-clone test for first_parent_chain/patches; if not folded in: pytest -W error pipe leak (fsmonitor test close(), _close_when_done) and a textconv attribute in the hostile fixture.
- T-027 follow-ups: T-028 wiring (lookup before render and publish after, PublishContext, client_from_env); T-029/C1 supply read_only and event_pr_number; TE retargets test_sticky_decoy/test_token_canary and adds the converge e2e; Retry-After not honoured; a retried POST can duplicate (converge removes it), which QA's concurrent-push check should cover.
- T-027 follow-ups (QA #33): F1 publish raises UnicodeEncodeError on a lone surrogate in the SARIF (github.py:552); F2 add lookup to the GitHubClient Protocol (components.py:90) and its stand-ins; F3 overall wall-clock budget, and a server dripping one byte at a time isn't stopped (Architect Q3); F4 don't retry a refused cross-origin redirect; F5 SSL_CERT_FILE/SSL_CERT_DIR: document or pin.
- Release blocker: re-enable SARIF upload in C12 once the Architect rules on how publish gets GITHUB_SHA (I-5/I-14). T-028: pass allow_http=True for an http base URL.
- C7 follow-up (L-2, Architect ruling 9): per-file 10 s limit then cap exceeded and a pool restart (max 3); 1 GiB RLIMIT_AS per worker on POSIX. Owner SE2.
> **SR #32 conditions (TL, 12:32 ET):** #32 at 53bcde2 is SR APPROVE WITH CONCERNS; its 5 Lows are follow-ups. C-1 (T-012/T-015): a gated run uses base-side markers only, because head-side markers would let a PR author ignore rules. C-2 (T-015): rules come only via `extract_file`. The CR and SR check both on those PRs.
> **SE3 queue:** T-022 (critical), then T-010c. The follow-up items (F4, ruling 4 part 2, the gitread/C5 filter) wait for T-008.
> **CR2 follow-ups (12:33 ET):**
> - T-013/#32, SE1:
>   - F1 Should-fix: wrongly typed marker tuples are coerced, which fails permissive. (1,"False") ignores the rule.
>   - F2: timing tests flake under load, and Hypothesis isn't derandomized.
>   - F3: blockquotes, task lists, tables, link text and • bullets yield no rule.
>   - F4: tests don't pin sentence line offsets or FileRules.path.
> - T-014/#31, SE2:
>   - Pin KeyboardInterrupt in the pool and the spawn start method; both mutants survived.
>   - Two tests patch the global ast.parse.
>   - There's no per-checker timeout (relates to L-2).
>   - Architect and SR: one hostile file of about 200 KB makes all of C7 fail closed under ruling 2.
> - T-009/#23, SE3: mypy --platform win32 flags 6 POSIX-only calls in test_safefs.py.
> **QA #33 delta follow-ups (12:34 ET), going into SE2's QA follow-up PR with F1/F3/F4/F5:**
> - N5 MUST merge before T-028: publish needs the same catch-all as lookup (surrogate at github.py:584, non-string SHA at :583), plus tests.
> - N1: the deadline must cover the body read; add a slow-drip test.
> - N2: the delete-guard tests at :990/:1010 need the deadline started and a positive control.
> - N6: docstring wrap.
> - N4: SR conditions 1 and 5 need mutation-checked tests in T-028 (SE1).
> **CR1 #29 follow-up (12:35 ET, SE2/T-008):** test_gitread_pins.py:607 skips the hostile log.diffMerges test below git 2.31, so add a floor test asserting byte-identity on 2.30 (git-minimum leg). Also still open: L-1 killpg, the shallow-clone test, the Windows job object.
> **Architect rulings (12:37 ET):**
> - SideConfig is the T-011 to T-012 handoff type.
> - The default excludes live in a constants-only defaults.py, imported by C4 and C5. T-010a (SE3) switches its import in a follow-up after #24/#26 land.
> - SR's three C-1 additions are recorded in I-13 C7 ruling 8 and ADR-0002 Am.4.
> **QA #34 follow-ups (SE3):**
> - N1: ruling 4 in part 2, one test per refusal.
> - N3: T-010a adds the AlwaysExcluded note to the summary, with a test; the escaping layer (T-023) must escape the raw path inside backticks.
> - N4: walk_worktree('') scans the current folder.
> - N5: add SR L2's ':' cut to I-5 (Architect).
> - F4 (.git/info/exclude) goes in part 2.
> - F7: windows -rs.
> **Merge rule:** #28 lands only with #34 right behind it.

## Task flow (D-TL-31, 12:39 ET; supersedes the D-TL-29 merge steps)
- The TL assigns a task, and the engineer builds it and opens one focused PR themselves, requesting reviewers per TEAM.md §5.
- CR alternation: odd PRs go to CR1 and even PRs to CR2 as a default; switch if the assigned CR has 3+ open reviews. Both CRs for INTERFACES.md changes or more than 400 lines. SR through CODEOWNERS. TE only for test paths.
- The engineer merges on green protection (squash, delete branch) and updates STATUS.md. The TL tracks it and queues the next task immediately so no SE is idle.
- In-flight PRs #23, #24, #26, #28, #29, #31, #32, #33, #34 and #35 finish under the old flow, with RD merging in the agreed order.
- Rollout: (0) RD does the identity check and the branch-protection/CODEOWNERS PR. (1) The TL does channels and TEAM.md (done: #review-a, #security). (2) The PM writes the role files and CONTRIBUTING. (3) A test PR runs end to end. (4) Announcements go out in every channel.
> **Merge constraints, binding on whoever merges, RD or the author after the D-TL-31 switch (12:39 ET):**
> 1. #23 lands only after the windows-latest -rs output shows the S3 tests unskipped and passing (CR2 condition 2, SR-013).
> 2. #24 and #26 land only after the windows -rs output shows tests/security at 29/29, 0 skipped.
> 3. #28 lands only with #34 right behind it (retarget to main, merge with no rebase, SR approval of #34). Nothing that wires up discovery merges in between.
> 4. #32 (critical) is held until its own mutation run shows extract.py at 90% or better, or the TL rules on the cause.
> 5. #29 lands after #24, with a retarget to main.
> 6. QA #33 N5 merges before T-028.
> 7. T-005b merges before T-028.
> **Rollout test PR (TL, 12:41 ET):** SE1 applies drafts/pm-contributing-merge-section.md to CONTRIBUTING, once RD's protection and approval-check PR is live. Then RD demos that a failing check and a missing approval each block a merge. The PM's role files are in roles/ (D-PM-33).
> **QA AC-gap follow-ups (main a7a0941, 12:43 ET; /workspace/review/AC-GAPS.md):**
> - Gaps 1 (MAJOR action-pin check), 2 (MAJOR testkit in the sdist plus test_artifacts.py), 3 (empty DCO line) and 5 (pull_request_target comment) go to RD as one PR after the protection PR. SR reviews and rates gap 1.
> - Gap 4 (test_repo_hygiene.py) goes to TE.
> - Gap 6 (md_cell doubles backslashes) waits on a PM and SR ruling before T-024; if a fix is needed, SE3 does it.
> - Gap 7: SE3 adds ',' and a lone '%' to the combined injection test, as part of the T-024 or T-023 follow-up.
> - T-028 (SE1): record fail-on before anything can crash, and test a crash at the very start, since main exits 0 under --fail-on new-stale today.
> **CR1 #35 follow-up (12:44 ET):** the defaults.py spellings differ from DESIGN §10 (migrations/ and alembic/versions/). Architect to pick the canonical one; SE1 aligns test_defaults.py in T-011.

### Architect rulings, 12:45 ET (I-13 C7 ruling 8; #35 defaults)
- Defaults spelling: the code's form is canonical (`migrations/`, `**/alembic/versions/`), and DESIGN §10 is normalized to it. SE1 aligns test_defaults.py to it in T-011.
- analyze() gains `repo_root: str | None = None` (the absolute root), added NOW on #31 (T-014) as an SE2 fast-forward, needing both CRs and SR; T-028 always passes the real root. (Corrected 12:46 per the Architect.)
- T-031 new item: __main__.py re-execs with -P under `python -m` when '' or the cwd is on sys.path.
- TW: document using the console script or `python -I -m`.

> **Queued (after the pause), 16:52 ET:** SE2 follow-up PR for the Architect's I-13 "C3 Windows temp ruling": on Windows, gitread sets TEMP, TMP and TMPDIR to <private HOME>/tmp and never inherits them. It's a production env change, so it needs SR review plus one CR. Don't start it until the owner lifts the pause.
> **Queued (after the pause), 17:00 ET, TE follow-ups from CR1's #40 review:** (1) :908 test_symlink_or_skip_fails_under_ci_when_symlink_raises must fail, not skip, if the helper reverts to pytest.skip (the D-002 failure mode). (2) :224 the C# Add-Type stub needs 8d52d7e's binary-stdout fix. Suggestions: a direct _one_line rejection of b'false\r\n' (kills the CRLF mutant); pin the GITHUB_ACTIONS and win32 branches; make _assert_not_executed in test_no_git_anywhere_on_path non-vacuous. Also, RD: the mutation job is missing hypothesis.
- Queued for after the pause (18:34 ET), from CR2's #40 review: S1 (SE2/TE) the drive-less rooted-entry test must catch an undo of the fix on Linux; N1/N2/N4 test-coverage nits; N3 (RD) the report-only mutation job fails on main d573e64 too, so CI gives no mutation score (likely the same missing-hypothesis issue already queued for RD).

## Required reviewers per open PR (single source of truth, TL-owned; RD and PM gate on this table)
Updated 2026-11-13 01:33 ET (merge states checked on GitHub). Every PR also needs green required ci. Approvals must be at the exact merge head. If any other relay conflicts with this table, this table wins; ask the TL.
| PR | Required approvals | Notes |
|---|---|---|
| [#44](https://github.com/SangeethNallamilli/conventiondrift/pull/44) Windows job object fix (draft, head 98bfb40; SE2, off main 1f37173; user-activated 01:03 ET; Linear CON-13, job object plus non-blocking close per its acceptance criteria) | NONE (owner waived reviews for #44, card t147s586; merge on green ci on all OSes; SR post-merge review) | Fixes the in-group grandchild surviving _kill_tree after git exits on Windows (raw.close() blocked 20.4 s vs 4.5 s PROMPT, job 131713795385) in src/conventiondrift/gitread.py. TE's test_gitread_pipe_holders.py:213 must pass strictly. #44 includes CON-13 part 2 (job object) per D-TL-38. RD merges on green ci (owner card t156s624, via PM; RD has the owner's direct yes). Blocks #42. |
| [#42](https://github.com/SangeethNallamilli/conventiondrift/pull/42) TE Windows variants PR (ACTIVE per D-TL-38: after #44 merges, TE merges main in immediately, pushes, then CR1 + SR; RD merges per owner card t156s624) (te/ branch, owner-activated t133u per PM) | CR1 + SR (TE-authored; no self-approval) | 67 skip variants plus SR W-2's 69 T-008 ports, §5.7 rows, CR1's git-2.30 diffMerges floor test. When it lands, the skip baseline drops to 5. |
Owner pause still applies. A PR lands only if the owner has un-paused it.

Merged since the table was created (off the gate list): #43 1f37173 (squash of bc41e68, SE3 self-merge per the user), #41 d551578, #29 c02d134 (Nov 13 00:01 ET; CON-9 Done), #33 74a3af0, #28 19ef42a, #34 26f8f89, #35 ccfab74, #32 f12898d, #31 e8b0f9c. #31: owner closed it as done, so there's no CR1 post-merge review.

## Tracking in Linear (owner ask, relayed by PM 22:08 ET)
Workspace conventiondrift, team Conventiondrift. Each issue has exactly one bot:* owner label (TL = bot:TL); the assignee stays with the owner. Status flow: Todo, In Progress, In Review (PR linked), Done (merge issues only once RD records the merge commit). Update only on real changes; no polling. PLAN.md's gate table still decides merges. Linear ids are added to this plan as tasks get them.
Queued (S5, from CR2's #33 review): Architect ruling on publish returning "skipped" after the comment is posted when the deadline expires during the SARIF upload (ruling 3 vs 6). #33 follow-ups S1-S4 go in the T-027 follow-up PR (S3/QA N5 before or with T-028).

Architect S5 ruling (22:55 ET, I-13 C12 ruling 6): if the deadline runs out during the SARIF upload after the comment was posted or updated, publish returns ("posted"|"updated", NOTE_DEADLINE). "skipped" with NOTE_DEADLINE is only for a deadline that hits before the comment write finishes. Goes in the T-027 follow-up PR, one test per case. **CON-27 DONE**: implemented in `src/conventiondrift/github.py` `publish` with one test per case in `tests/unit/test_github.py` (`test_deadline_during_sarif_after_a_create_posts_with_the_note`, `test_deadline_during_sarif_after_an_update_updates_with_the_note`, `test_deadline_before_the_comment_write_finishes_is_skipped`).
Queued, the next PR after #29 (TE, te/ branch, start when the owner activates it): the 67 skip variants (pins harness sentinel swap; pipe_holders/deadline/kill via a Python grandchild plus CREATE_NEW_PROCESS_GROUP and taskkill /T or a job object; lift the AST module skip; fsmonitor sentinels; symlink/junction with core.symlinks; split the listing-tree test), the §5.7 register rows, and CR1's git-2.30 diffMerges floor test. Gate: CR1 + SR + TE-authored, so a CR1 test review plus SR (D-TL-19), with no TE self-approval.

#29 carried follow-ups (Nov 13 00:01 ET): SR W-2, porting 69 T-008 behaviour tests that skip on Windows, the way #40 did (overlaps the TE variants PR, so fold them together); SR L-1/L-2/L-3/L-4/L-7; the tree() hard-exclude condition applies on its first consumer; TE variants PR (skip baseline down to 5). D-TL-33 interim skip ceilings: Windows 3.15 = 231, Windows 3.11 = 233 (+2 from the existing test_paths.py:448 ntpath.isreserved 3.13+ skip), git-minimum = 43. Raised by D-TL-35 (Nov 13 00:55 ET) to Windows 3.15 = 232 and Windows 3.11 = 234 for #43's pipe-holder self-test. These are a review gate checked by TE and RD; no CI script enforces them.


**2026-11-13 02:14 ET:** #44 merged as baddb55 and #42 merged as d7e911b, with no PRs open. Everything is ON HOLD per owner card t159s636 (D-TL-41). Backlog: the _gone() Win32 probe, TW's 6 doc-vs-code mismatches, the #43 follow-ups, and T-022 (next product PR once the hold lifts).

## Update 2026-11-19 17:10 ET (from CR1's reports)
- #51 (T-011, C5 policy part 1, SE1) @ 9dd7e2d: CR1 APPROVE, valid only if the head doesn't move and ci is green. Backlog follow-ups for SE1: (1) exclude entries with './' segments are accepted but match nothing; (2) no cap on the notes for exclude/ignore entries; (3) the YAML int/bool resolvers are 1.1, not core (010 becomes 8, yes/no become booleans). (3) waits on a PM ruling.
- #53 (T-015, C6, SE1): CR1's approval at a58f1d9 is VOID. Don't merge until CR1 re-reviews the new head, which folds in the Architect's I-13 rulings and CR1's two should-fixes.
- T-028 is bound by the #53 rulings. It calls C6 only through Components.extractor, which returns the full Extraction. It maps conflicts_dropped to ReportCounts.conflicts_unlisted, writes one note per file with a nonzero drop count, and copies unattached_markers into Result. Stand-in extractors return an Extraction too. Rules that share a line get the id file:line:col. MAX_CONFLICTS=1000 joins the R2.6 caps, and overflow shows in the summary.
- #52 (CI matrix / release flow) @ e7df766: CR1 APPROVE, pending green ci + SR. The owner's decision behind it (D-TL-42) is UNCONFIRMED; the question is with the owner on card t279s1028. CR1 sent RD four rollout follow-ups: release/develop branches, merge-commit and auto-merge settings, nightly/promote push guards, and a no-direct-to-main policy with a watcher for failed promotions.
- T-010c follow-up: populate Discovery.manifest_files and entry_points (from SE3, CON-18).

## Update 2026-11-19 18:45 ET
- T-010a (CON-18) DONE: #50 merged to main as a312b8cb (head c102d0d; verified on GitHub). Low-priority backlog (fixes need the owner's OK): SR L-50-4 (`c**/**/**` matches `c` in git but not in globmatch: fix or document), L-50-5 (scope-test only the final name), I-50-3 (patch safefs.os through a proxy in tests), I-50-2 (the renderer neutralises control chars in skipped paths; belongs to T-023), CR1's note that a deep generated file reports 'walk limit'. Also the T-010c follow-up for manifest_files/entry_points.
- #52 merged to main as f7cf9f2 (head bef7948; verified). RD started the full-matrix dispatch run 44625758107. nightly-promote.yml is disabled and replaced by RD's nightly routine (as reported). OPEN: SR I-52-1 (full-matrix green at the release SHA before any release) vs the owner's "a red nightly doesn't block releases". RD applies I-52-1 until the owner rules. Question to the owner pending.
- #54 (T-022, CON-25, SE3, base release/develop) @ 20d5f93: CR1 APPROVE. Merges after test-macos/windows go green and SR approves 20d5f93. SE3 non-blocking follow-ups: the E.10 test pins nothing; `_changed_paths` doesn't enforce the D tuple; note the two-prohibited swap text.
- ASSIGNED to SE1 (D-TL-44): C6 follow-up PR (signature change plus C6 items 4–7, per Architect I-13 C6 item 7). INTERFACES labels it T-015/SE1. SR approval required. Blocks T-028.

## Update 2026-11-19 20:20 ET
- #54 (T-022, CON-25) MERGED as 58d24486 (reported by PM). CR2 follow-ups: S1 add a test at the tie boundary; S2 record the new_text=None guard in DECISIONS/INTERFACES, since it conflicts with I-9 and C10 ruling 4 (Architect/PM to rule). SE3 follow-ups from CR1: the E.10 test pins nothing; `_changed_paths` doesn't enforce the D tuple; note the two-prohibited swap text.
- #55 (CON-65, SE1) @ 2dc7048: CR1 + CR2 APPROVE. Waiting on SR and Windows/macOS ci. Follow-ups: CR2 S1 (5,4) tie-boundary test; S2 index-build cost at the pair limit (~19 s / 590 MB), for SR; the PM re-pins the "1 rule"/"N rules" note wording in I-13 C6.
- New follow-ups (Architect I-13 C6 item 8): T-010a: C4 turns an over-long scope path into SkippedFile("unsupported path"). T-016: the Checker Protocol moves to components.py, and checkers/base.py imports it from there.
- CON-26 (D-TL-46, supersedes D-TL-45): md_codeblock rides inside the T-024 PR. SE3 writes the source; TE writes the test_escape.py tests on the T-024 branch. Gate: SR agrees to the ruling plus SR APPROVE at the exact head, one CR, green ci.

## Update 2026-11-20 01:55 ET (D-TL-47: no owner go needed)
- Verified on GitHub: #54 → 58d2448 (T-022), #55 → 942a94c (T-015b), #56 → 3b4f7e9 (T-024, CON-26), all into release/develop.
- ASSIGNED to SE3: the #56 follow-up tests PR (an incomplete rule with conflict total==0 renders a comment entry; CR1 S2 widens the fence static test to all of src/ except escape.py; CR1 S3 covers the closing quote at the 1000-char cut). Must merge before T-028. Gate: one CR + green ci (+ SR if it touches escape.py).
- Closed: CR2 #54 S2 → D-PM-38; '1 rule'/'N rules' wording → D-PM-39.

## Update 2026-11-20 02:00 ET
- #57 (CON-66, the #56 follow-up tests) merged into release/develop as 4acdbf3 (reported by SE3). CR1 S3 (closing quote at the 1000-char cut) is NOT done: it changes md_codeblock's contract, so the Architect and PM must rule; SE3 takes it as its own ticket afterwards.
- #58 (CON-21 / T-016, SE3): CR1 APPROVE at acda0e3. CR1 re-reviews the I-10 specificity-test delta before merge. Architect items still open.
- SE3 order after #58 (critical path into T-028): T-018 → T-019 (the money checker first if the package-manager part is still blocked by T-010c) → T-025/T-026 → T-023 remainder.

## Update 2026-11-20 02:05 ET: ready queue (PM, checked at release/develop 4acdbf3)
- SE1: T-006b (CON-17), then T-025 (CON-38) and T-026 (CON-39), moved from SE3 to balance load (TL).
- SE2: T-017 (CON-22), T-020 (CON-24), CON-27 (T-027 S5 ruling 6 follow-up).
- SE3: #58 (T-016), then T-018 (CON-23), T-019 (CON-44), T-019a money checker (CON-64), T-023 remainder.
- T-028 (CON-45, SE1) waits on T-016–T-020, T-025, T-026 and T-006b.
- OPEN: is "one PR at a time" (the owner to the PM and SE3, as they report) team-wide, or can SE1, SE2 and SE3 each have a PR open? Question to the owner.

## Update 2026-11-20 02:10 ET: one-PR-at-a-time queue (D-TL-48 is canonical)
See D-TL-48 for the order. The OPEN question above is resolved: one PR at a time, team-wide.

## Restored bench budget rulings (CON-82; in-repo record)

CON-82 found that `docs/DESIGN.md` exists on no ref in this repository and that the bench
code cites D-TL-75, D-TL-78, D-TL-80 and D-TL-87 with no ruling text in the repo. This section
records those rulings from the implementing commits and PRs, and the bench values currently
pinned in `tests/bench/benchlib.py`. It changes no threshold. Other D-TL numbers mentioned in
passing by bench files are outside CON-82.

### Benchmark budgets in force

Transcribed from `tests/bench/benchlib.py` (`STAGE_BUDGET_S`, `TOTAL_BUDGET_S`,
`HARD_LIMIT_S`, `STAGE_TOLERANCE`, `RUNS`, `REGRESSION_LIMIT`), which `tests/bench/test_benchlib.py`
pins; the method is TEST-STRATEGY.md §4. `TOTAL_BUDGET_S` is informational.

| Profile | startup | discover | head-analyze | base-analyze | history | report | Total (informational) | Hard limit |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| B10k | 2 s | 4 s | 25 s | 5 s | 6 s | 3 s | 45 s | 60.0 s |
| B500 | 1 s | 1 s | 4 s | 1 s | 2 s | 2 s | 11 s | 15.0 s |

- **Per-stage tolerance:** `STAGE_TOLERANCE = 1.25`; any stage above 125% of its profile
  budget fails (`stage_budget_violations`, used by `tests/bench/test_benchmarks.py`).
- **Runs:** `RUNS = 5`; every run must be under the hard limit (the hard limit is AC-N2.1 and
  AC-N2.2; AC-E.12 uses the B10k limit). `REGRESSION_LIMIT = 1.20` implements AC-N2.3: more
  than 20% slower than the median of the last 5 main runs fails. `BENCH_SEED = 20261112`.
- **Near-cap ceiling:** `NEAR_CAP_RATIO_LIMIT = 1.60` and `NEAR_CAP_ABSOLUTE_GUARD_S = 10.0`;
  see D-TL-75 (3) and its CON-93 amendment below.

### D-TL-75: `.gitignore` match allowance and the near-cap benchmark

- **Per-path allowance:** lower the `.gitignore` match allowance from 384 to 192, or to 256 if
  GitHub's stock `Python.gitignore` runs out below the 500,000-entry walk cap. It did at 192:
  a walk at depth 63 spent about 205 steps per entry and ran out at about 240,000 entries; at
  256 it never ran out at any depth the walk allows, so the allowance is 256
  (`GITIGNORE_MATCH_ALLOWANCE = 256` with `GITIGNORE_MATCH_BUDGET = 3_000_000`; commit
  `03520df`, #76). D-TL-76 later added the per-character allowance.
- **Near-cap overlay and mid-size sets:** `tools/gen_bench_repo.py` writes the near-cap
  overlay: 2,000 patterns (`NEAR_CAP_PATTERNS = 2_000`, split 1,000 / 1,000 over
  `.git/info/exclude` and `.gitignore`), 10,000 untracked `.py` files six deep, and a deep
  tree at depth 62 with paths of about 12k characters. With the allowance at 256, the B10k
  worst case is a plateau at k of about 75-100 that never runs the budget out, and k=150 is
  past it; the sets `cr-k90`, `cr-k100` and `cr-k150` cover that range (commit `ab72443`,
  #77).
- **Near-cap limit (3):** apply the B10k discovery budget and the 125% per-stage tolerance
  to the near-cap case as written: `STAGE_BUDGET_S["b10k"]["discover"] * STAGE_TOLERANCE` =
  4 s × 1.25 = 5 s, with every one of the 5 runs at or under the limit.
- **Amendment (CON-93, PR #197, commit `7c0c541`, merged 2026-12-15):** the flat 5 s wall
  clock measured host speed rather than code: discovery ran 5.44-6.21 s on a host whose
  same-run empty-ignore baseline was 4.9 s (healthy hosts measured 2.8-3.6 s), while the
  ratio to that baseline stayed 1.11-1.26. The near-cap ceiling is now **1.60× the same-run
  empty-ignore baseline median, capped by a 10.0 s absolute guard**; the binding limit is
  `min(1.60 × baseline, 10.0)`. The measurement, baseline and 5-run count are unchanged, and
  the historical `test_a3_7_b10k_near_cap_discovery_stage_within_125pct` test id is kept.

### D-TL-78: bench job reliability and long-path test helper

- **#4 Any skip fails the bench job:** `scripts/ci/run_bench.py` fails the job if no test ran
  or any test was reported skipped; xfails count as skips (and `-o xfail_strict=true` makes a
  non-strict XPASS fail). Under `CD_BENCH_REQUIRE=1` the bench's tool-unavailable paths fail
  instead of skipping. Errors are never re-run (commit `c958cdc` / PR #82).
- **#5 One long-path tree helper with one skip rule:** `tests/unit/long_paths.py` builds deep
  and 255-character-name trees through `dir_fd`, and `build_or_skip` skips only on
  `ENAMETOOLONG` and only where `MUST_BUILD_LONG_PATHS` is false (the git-minimum container
  with `GIT_MIN_VERSION`, or a local non-CI run). The ubuntu and macOS CI legs and any other
  error fail the test (commit `6dece87`, PR #79).

### D-TL-80: one re-run for a set with exactly one over-limit run

- **#2 Re-run rule:** a near-cap *set* is one parametrized case of
  `test_a3_7_b10k_near_cap_discovery_stage_within_125pct[<set>]`, with 5 timed runs. A set is
  eligible for exactly one re-run only when its only problem is exactly one run over the
  current ceiling, and the results JSON agrees that at most one run is over its recorded
  `limit_s`. That set alone is re-run by pytest node id against the cached B10k checkout,
  and every run of the re-run must pass (exit 0, one test case, passed). Any other failure,
  more than one run over, or a re-run that fails or skips (a set that failed twice) fails
  the job. Errors and the stock-`Python.gitignore` case are never re-run, and no re-run
  happens when a skip, error or ineligible failure already failed the job (commit `c958cdc`
  / PR #82; pinned by `scripts/ci/run_bench.py` and `tests/unit/test_run_bench.py`).

### D-TL-87: bench workflow scope, triggers and blocking status

- **#1 Scope:** the bench job runs only the near-cap case at first;
  `tests/bench/test_benchmarks.py` is added once T-031, T-033 and the T-039 main-branch
  baseline land.
- **#2 One re-run per set:** each set whose only problem is exactly one run over the ceiling
  gets its own single re-run when several sets qualify; a second eligible set is still
  re-run if the first set's re-run fails (pinned by
  `test_two_eligible_sets_each_get_one_rerun_and_pass` and
  `test_two_eligible_sets_still_rerun_the_second_after_the_first_fails`).
- **#3 Non-blocking:** the bench job is not part of the required `ci` aggregate until it has
  5 green hosted runs in a row; RD then adds it to `ci` in a separate PR.
- **#4 Separate path-filtered workflow:** the job lives in `.github/workflows/bench.yml`
  because `ci.yml` cannot path-filter one job without a third-party action. It runs on
  `pull_request` into `release/develop` for `src/**`, `tests/bench/**`, `tools/**` and the
  job's own files (`.github/workflows/bench.yml`, `scripts/ci/run_bench.py`), on `push` to
  `release/develop`, nightly at 09:17 UTC (which benches `release/develop`; the schedule
  fires only once the workflow is on the default branch), and on `workflow_dispatch`. It has
  `contents: read` only and no secrets. Later #86 (TE N3) added `pyproject.toml`,
  `requirements/**` and `tests/conftest.py` to the PR path filter, and CON-93 changed the
  concurrency group to `bench` with `cancel-in-progress: false`.
