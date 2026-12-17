# SPEC.md: conventiondrift v1

**Owner:** Product Manager · **Status:** rev 2, spec gate PASSED (baseline, D-TL-05), changes since then via SPEC-CHANGES.md (through SC-2.53), 2026-11-12 · **Source:** project-brief.md (sole input) · **Decisions:** DECISIONS.md (D-PM-01…31) · **Change log:** SPEC-CHANGES.md

> **conventiondrift** is a GitHub Action, plus the command-line tool it wraps. It runs on every pull request and warns, quietly and only when it is confident, when a convention written in an AI agent instruction file (AGENTS.md, CLAUDE.md and similar) no longer matches what the project's Python code actually does.
> Pitch: **"Catch the rules your coding agent will follow that your codebase stopped following."**

## 0. Read this first (two-minute summary)

- **Problem:** Agents obey instruction files even when the code disagrees. Instruction files go stale silently.
- **What v1 does:** It finds the instruction files and extracts the rules it can recognize. For each rule, it measures what share of the Python code follows it, before and after the PR. It reports only status changes caused by the PR: one sticky comment, line annotations, a job summary, and SARIF.
- **What v1 never does:**
  - run repository code
  - call any AI model or any non-GitHub network service
  - need secrets
  - block merges by default
  - edit files
  - guess
- **Worst bug:** a false warning. Precision ≥95% is a release gate. When in doubt, it stays silent.
- **Final name:** `conventiondrift` (the placeholder `driftcheck` was taken; see DECISIONS.md D-PM-01).
- **Acceptance criteria** have stable IDs:
  - `AC-F<n>.<m>`: features, where F1…F10 = brief §7.1…§7.10
  - `AC-N<n>.<m>`: non-functional, where N1…N5 = §8.1…§8.5
  - `AC-E.<m>`: edge cases (§9)
  - `AC-R.<m>`: release deliverables (§6, §13)

  The traceability table is in §8.

## 1. Problem statement

AI coding agents read a repository's instruction file at the start of every session, and teams use it to record conventions such as "use `logging`, not `print`". The files are written once and rarely updated, while the code keeps changing, and nothing fails when a rule goes out of date. This matters because agents follow the file rather than the code. In a controlled study of 40 Python projects and 320 runs, 90.1% of agents' choices followed a stale instruction file, and Claude Code pointed out the conflict in 79 of 80 runs yet still followed the file. The authors attribute this to the file reaching the model as an instruction while the code arrives as tool output [R1]. Stale rules can cause real bugs: [R1] reports agents writing floating-point arithmetic for money where the code used integer cents. A second study found that agents worked around stale instructions but none repaired the instruction file [R2]. Existing linters check facts such as whether a path or script exists, and [R2] notes that a stale path can be detected without deciding whether the file or the code is right. Conventions are harder: in our review (DECISIONS.md D-PM-02) we did not find a tool that measures, per written rule, how much of a Python codebase follows it and reports only what a pull request changed.

**References (verified 2026-11-12, see D-PM-03):**
- [R1] Xu & Wu, *Stale Instruction Files Override the Code in Coding Agents: A One-Sentence Fix*, arXiv:2610.30571, Oct 2026. https://arxiv.org/abs/2610.30571
- [R2] Mehtiyev, Tadesse, Arkoh & Assunção, *When Instruction Files Go Stale: Documentation Debt and Hidden Cost in Coding Agents*, arXiv:2611.09802, Nov 2026. https://arxiv.org/abs/2611.09802
- [R3] Treude & Baltes, *Context Rot in AI-Assisted Software Development…*, arXiv:2606.09090, Jun 2026. https://arxiv.org/abs/2606.09090. It reports that, of 9,470 context files in the Galster et al. dataset, 42.7% are AGENTS.md, 30.3% CLAUDE.md and 13.7% copilot-instructions.md.

## 2. Users

**Primary user:** maintainers and engineers of Python repositories that use AI coding agents and keep an instruction file.

| User need (from brief §5) | Measurable definition used in this spec |
|---|---|
| Agents follow the project's real conventions | Rules the code no longer follows are surfaced on the PR that caused it (F5) |
| No surprise regressions from outdated notes | A PR that makes a rule stale gets a warning before merge (F5, F6) |
| No extra maintenance work | Setup is one workflow file (F10), and nothing to report means no comment (AC-F5.5) |
| One file to copy | AC-F10.1 |
| No secrets or API keys | AC-N3.3 |
| Never blocks merges by default | `fail-on: none` is the default (AC-F7.1) |
| Almost no false alarms | Stale precision ≥95% (AC-N1.2); only Stale warns (AC-F4.9) |

**Not for (v1):** teams without an instruction file; non-Python codebases; people who want a general style linter.

## 3. Glossary (normative)

- **Instruction file:** a file matching a pattern in AC-F1.1.
- **Rule:** one sentence or bullet in an instruction file, recognized by F2, with its file and line.
- **Scope:** the code a rule applies to. For a root file, the whole repository. For a file in folder `D/`, everything under `D/`. A file named through `paths` that is not a default instruction file name scopes to the whole repository (SC-2.46).
- **Site:** one place in the code that a checker counts. It either **follows** the rule or **contradicts** it.
- **Relevant sites:** all sites of the options the rule's checker compares, inside the rule's scope, excluding skipped files.
- **Adherence:** following sites ÷ relevant sites, as a percentage.
- **Overall adherence:** computed over all relevant sites in scope at a given commit.
- **Recent adherence:** computed over recent sites. A site is recent if its line was added or changed by a commit dated within the recent window.
- **Recent window:** `history-days` days (default 90) ending at the commit date of the **PR head commit**, meaning the PR's own head commit as named in the pull request event, never a merge commit. The same window is used for base and head (D-PM-11). The summary shows the anchor date.
- **Base / head:** head is the PR's own head commit (not a merge commit). For the before/after comparison, base is the **merge base** of the PR head and the base-branch tip, so commits that landed on the base branch after the PR branched are never attributed to the PR. **Policy** for gated runs is read from the **base-branch tip** named in the pull request event, so a PR can't fall back to an older, looser policy (D-PM-22, SC-2.39). The CLI comparison mode uses the same rule: it compares the head revision against the merge base of the two named revisions, so the CLI and the Action give the same result for the same PR (SC-2.45).
- **Policy:** the settings that decide what is reported and whether the check fails. These are the config file (thresholds, excludes, enabled checkers, per-rule ignores, and `fail-on` if set there) and inline ignore markers. When `fail-on` is not `none`, policy is read from **base**, and when it is `none`, from **head** (D-PM-12, AC-F9.12–F9.15). **Effective `fail-on`** is the Action input (or CLI flag) when given, otherwise the `fail-on` in the base config. The CLI follows the same rule: in comparison mode it reads the base revision's config, and in scan mode the scanned tree's config. The note that a policy change takes effect after merge requires comparing base and head policy (D-PM-22, SC-2.40).
- **Head-only report:** the summary-only report produced when base cannot be compared, for example on a shallow clone (AC-F4.11).
- **Finding:** a rule whose status changed in the PR under case 1, 2 or 3 (F5).
- **Same rule:** same instruction file (renames followed) and the same text after whitespace and case normalization (D-PM-05 #3).
- **Conflict:** two rules with overlapping scope that map to the same checker and name different preferred options (D-PM-05 #5).
- **Warning:** a PR comment entry plus a warning annotation, subject to GitHub's annotation cap (AC-F6.13). Only cases 1 and 2 produce warnings.

## 4. Features

Each feature lists the user need it serves. Requirements are restated from the brief and are fixed.

| ID | Feature (brief §) | User need served |
|---|---|---|
| F1 | Find instruction files, with folder scope (§7.1) | Works on any repo layout with no setup |
| F2 | Extract rules deterministically (§7.2) | No API keys; never guesses, so no false alarms |
| F3 | 8 convention checkers (§7.3) | Measures what the code actually does |
| F4 | Verdicts per rule (§7.4) | Only clearly stale rules warn |
| F5 | PR before/after comparison (§7.5) | Reports only what this PR changed; no nagging about old issues |
| F6 | Outputs: sticky comment, annotations, job summary, SARIF, CLI formats (§7.6) | One clear, non-blaming message; full detail on demand |
| F7 | Pass/fail policy `fail-on` (§7.7) | Never blocks merges unless the user opts in |
| F8 | `conventiondrift suggest-precedence` (§7.8) | A one-sentence fix users can apply today [R1] |
| F9 | Configuration: Action inputs, config file, inline ignore (§7.9) | Control and silencing without code changes |
| F10 | One-file setup (§7.10) | Adoption in one copy-paste |

## 5. Acceptance criteria

**Conventions used in every criterion:**
- "Fixture repo" means a git repository built by the test suite with controlled file contents and commit dates.
- "Run" means a run of the Action on a `pull_request` event with default inputs, unless stated otherwise. "CLI run" means the command-line tool run locally.
- "Summary" means the job summary.
- "No comment" means that, after the run, the PR has zero comments authored by the workflow token that conventiondrift identifies as its own (how it identifies them is the Architect's choice).
- Default thresholds apply unless stated: Holds ≥80%, Stale overall <20% and recent <20%, Migrating overall <50% and recent ≥70%, minimum 5 sites, window 90 days.

### F1: Find instruction files (§7.1)

- **AC-F1.1** [REQ-7.1.1] **Given** a fixture repo containing exactly one file at each of these paths:
  - `AGENTS.md`, `a/AGENT.md`, `b/AGENTS.override.md`
  - `CLAUDE.md`, `c/CLAUDE.local.md`, `.claude/rules/x.md`
  - `.cursorrules`, `.cursor/rules/y.md`, `.cursor/rules/z.mdc`
  - `.github/copilot-instructions.md`, `.github/instructions/w.md`
  - `d/e/GEMINI.md`

  plus decoys `NOTES.md`, `.claude/other.txt`, `.cursor/rules/sub/q.txt`. **When** a CLI run lists detected files (`--format json`), **then** the detected set is exactly the 12 instruction paths and contains none of the decoys.
- **AC-F1.2** [REQ-7.1.2] **Given** `services/billing/CLAUDE.md` with the rule "Use httpx for HTTP calls" and Python files under `services/billing/` (6 httpx sites) and under `services/web/` (10 requests sites), **when** a CLI run reports that rule, **then** its relevant-site count is 6 and none of the counted sites is outside `services/billing/`.
- **AC-F1.3** [REQ-7.1.3] **Given** a root `AGENTS.md` with "Use httpx for HTTP calls" and httpx sites in `pkg/a.py` (3) and `services/billing/b.py` (4), **when** a CLI run reports the rule, **then** its relevant-site count is 7.
- **AC-F1.4** [REQ-7.1.4] **Given** a repo with Python code and no instruction file, **when** the Action runs on a PR, **then** the step succeeds, the summary contains the text "No instruction files found", and there is no comment.

### F2: Extract rules (§7.2)

- **AC-F2.1** [REQ-7.2.1] **Given** any fixture run in the integration suite, **when** network access other than the GitHub API host is blocked and no model or API-key environment variables are set, **then** every run produces the same results as with network open, and the network monitor records zero connection attempts to non-GitHub hosts.
- **AC-F2.2** [REQ-7.2.1] **Given** the same instruction file and code, **when** rule extraction runs 10 times, **then** the extracted rules (text, file, line, checker) are identical in all 10 runs.
- **AC-F2.3** [REQ-7.2.2] **Given** an AGENTS.md whose lines 1–5 are each a bullet with one of these shapes:
  1. "Use httpx, not requests."
  2. "Prefer pytest over unittest."
  3. "Always use f-strings."
  4. "Never use print()."
  5. "Do not use bare except."

  **When** a CLI run extracts rules, **then** exactly 5 rules are recognized, at lines 1–5, mapped respectively to the HTTP client, test framework, string formatting, logging and exception handling checkers.
- **AC-F2.4** [REQ-7.2.2] **Given** an AGENTS.md paragraph (not a bullet) on line 3: "Our services talk to each other over HTTP. Use httpx, not requests, for those calls.", **when** rules are extracted, **then** one rule is recognized at line 3 and mapped to the HTTP client checker.
- **AC-F2.5** [REQ-7.2.3] **Given** an AGENTS.md whose lines 1–8 are exactly these canonical rule sentences:
  1. "Use logging, not print." (logging)
  2. "Use httpx for HTTP calls." (HTTP client)
  3. "Use pytest, not unittest." (test framework)
  4. "Store money as integer cents." (money type; money checker enabled in config for this test)
  5. "Use f-strings for string formatting." (string formatting)
  6. "Do not use bare except." (exception handling)
  7. "Always use type hints." (type hints)
  8. "Use uv for dependencies." (package manager)

  **When** rules are extracted, **then** exactly 8 rules are recognized, at lines 1–8, each mapped to the checker named in parentheses and to no other checker.
- **AC-F2.6** [REQ-7.2.3] **Given** a rule that matches two checkers with no more specific match, for example "Never use print or requests", **when** rules are extracted, **then** the rule's verdict is Not verifiable and it produces no warning.
- **AC-F2.7** [REQ-7.2.4] **Given** an AGENTS.md with the rule "Always keep functions small" (no checker matches), **when** the Action runs on a PR that edits that line, **then** the summary lists it under "Not verifiable" with its file and line, the comment (if any) does not mention it, and no annotation points at that line.
- **AC-F2.8** [REQ-7.2.5] **Given** an instruction file with recognized rules on lines 4, 9 and 17, **when** a CLI run outputs JSON, **then** each rule object includes the file path and the exact line numbers 4, 9 and 17.

### F3: Checkers (§7.3)

- **AC-F3.1** [REQ-7.3.1] **Given** any checker and a rule for it, **when** a CLI run outputs JSON, **then** the rule reports a following-site count, a contradicting-site count, and a list of site locations (file and line) whose length equals the sum of the two counts.
- **AC-F3.2** [REQ-7.3.2] **Logging.**
  - Given a module with 3 `print()` calls and 7 calls such as `logging.info(...)` or `logger.warning(...)`, and the rule "Use logging, not print"
  - When analyzed
  - Then following = 7, contradicting = 3
- **AC-F3.3** [REQ-7.3.3] **HTTP client.**
  - Given code using `requests.get` ×2, `httpx.get` ×3, `aiohttp.ClientSession` ×1 and `urllib.request.urlopen` ×1, and the rule "Use httpx for HTTP calls"
  - When analyzed
  - Then following = 3, contradicting = 4
- **AC-F3.4** [REQ-7.3.4] **Test framework.**
  - Given 2 `unittest.TestCase` subclasses and 6 pytest-style `test_*` functions in test files, and the rule "Use pytest, not unittest"
  - When analyzed
  - Then following = 6, contradicting = 2
- **AC-F3.5** [REQ-7.3.5] **Money type (experimental).**
  - Given the money checker is enabled, the rule "Store money as integer cents", and assignments `price = 9.99`, `total_cents = 999`, `amount = Decimal("1.00")`, `cost = 5`, `name = 1.5`
  - When analyzed
  - Then following = 3 (`total_cents`, `amount`, `cost`), contradicting = 1 (`price`), and `name` is not a site
  - A value is "named like money" when its name matches the money-name list in INTERFACES.md. That list must include at least `price`, `amount`, `total`, `cost` and `cents`, and the test runs against the full list.
- **AC-F3.6** [REQ-7.3.6] **String formatting.**
  - Given 4 f-strings, 2 `"...".format()` calls and 1 `"%s" % x`, and the rule "Use f-strings"
  - When analyzed
  - Then following = 4, contradicting = 3
- **AC-F3.7** [REQ-7.3.7] **Exception handling.**
  - Given 1 bare `except:`, 1 `except Exception:`, and 5 `except ValueError:`/`except KeyError:` clauses, and the rule "Do not use bare except or catch Exception"
  - When analyzed
  - Then following = 5, contradicting = 2
- **AC-F3.8** [REQ-7.3.8] **Type hints.**
  - Given 4 functions with at least one annotation and 2 with none (`self`/`cls` ignored), and the rule "Always use type hints"
  - When analyzed
  - Then following = 4, contradicting = 2 (D-PM-05 #9)
- **AC-F3.9** [REQ-7.3.9] **Package manager.**
  - Given the rule "Use Poetry for dependencies" in a repo whose root has `pyproject.toml` with a `[tool.uv]` table and `uv.lock`, and no `poetry.lock`
  - When analyzed
  - Then the rule's sites show following = 0 and contradicting ≥ 1, and the JSON names `uv.lock` as a contradicting site
  - Also, for each of pip (`requirements.txt`), Poetry (`poetry.lock`), uv (`uv.lock`) and PDM (`pdm.lock`), a fixture with only that manager's files reports following ≥ 1 and contradicting = 0 for a rule naming that manager
  - **Known v1 limit:** this checker's sites are manifest and lockfile evidence, usually 1–3 per repository. With the brief's minimum of 5 relevant sites, it reports Insufficient data in almost every real repository and so will almost never warn in v1. v1 has no per-checker minimum. The checker's docs page must state this (D-PM-10, ROADMAP).
- **AC-F3.10** [REQ-7.3.10] See AC-N3.1. Also: given a fixture `.py` file whose import or execution would create `/tmp/cd_sentinel_<uuid>`, when every checker runs on it, then the file does not exist after the run.
- **AC-F3.11** [REQ-7.3.11] **Default excludes.** The required minimum set; the Architect may add more.
  - **Given** a fixture repo where each of these paths contains 10 `print()` sites:
    - virtual environments: `.venv/`, `venv/`, `env/` containing `pyvenv.cfg`, `.tox/`, `.nox/`
    - vendored: `vendor/`, `_vendor/`, `third_party/`
    - generated: files whose first 5 lines contain both "generated" and "do not edit" (case-insensitive), `*_pb2.py`, `*_pb2_grpc.py`
    - build output: `build/`, `dist/`, `*.egg-info/`, `__pycache__/`, `site-packages/`
    - migrations: any `migrations/` folder, `alembic/versions/`
    - `.git/`, `node_modules/`

    and `src/app.py` has 6 logger calls,
  - **When** analyzed with default config and the rule "Use logging, not print",
  - **Then** relevant sites = 6 (all in `src/app.py`), adherence = 100%.
- **AC-F3.12** [REQ-7.3.12] **Given** `print()` calls in `tests/test_x.py`, `conftest.py`, `scripts/run.py`, `bin/tool.py`, `cli.py` (which has an `if __name__ == "__main__":` block), and a module declared as a console-script entry point in `pyproject.toml`, plus 5 logger calls in `src/lib.py`, **when** analyzed with the rule "Use logging, not print" and default config, **then** none of those `print()` calls is a site, and relevant sites = 5.
- **AC-F3.13** [REQ-7.3.13] See AC-E.14 (draft criterion 11).
- **AC-F3.14** [REQ-7.3.14] **Given** default config and code with 0 of 10 money-named values (per the INTERFACES.md money-name list) stored as ints, plus the rule "Store money as integer cents", **when** the Action runs, **then** the rule is not evaluated, produces no warning, and the summary marks the money checker "experimental, off by default". **When** the config enables it, **then** the summary labels its results "experimental".

### F4: Verdicts (§7.4)

All F4 fixtures have full history (`fetch-depth: 0`) and ≥5 relevant sites unless stated otherwise.

- **AC-F4.1** [REQ-7.4.1] **Recent window definition.**
  - **Window:** the window ends at the commit date of the **PR head commit**, meaning the PR's own head commit as named in the pull request event, never a merge commit GitHub creates. It starts `history-days` (default 90) before that date. The same window is used to analyze both base and head.
  - **Recent site:** a site is recent if the commit that last changed its line, along the first-parent history of the PR head commit, has a date within the window. Lines brought in by merging a side branch take the merge commit's date.
  - **Test:** given a rule with 20 relevant sites, where 5 are on lines added by commits dated 30 days before the PR head commit (4 of them following) and 15 are on lines last changed 200 days before it (2 following), a CLI run outputs JSON. **Then** overall adherence = 30% (6/20), recent adherence = 80% (4/5), window = 90 days, and the reported window end equals the PR head commit's date.
- **AC-F4.2** [REQ-7.4.1] **Given** a PR whose head commit is unchanged, **when** the Action runs twice, 10 days apart in wall-clock time, and between the runs the base branch gains a new commit (so GitHub re-creates the PR's merge commit with a new date), **then** both runs report the same window end (the PR head commit's date) and identical recent adherence for every rule. **Given** a PR that changes no relevant code, **then** base and head use the same window end, and no rule's verdict differs between base and head because of the window.
- **AC-F4.3** [REQ-7.4.2] **Given** overall adherence 80% (16/20) with recent adherence 0%, the verdict is **Holds**. **Given** overall 79% (79/100) with recent 0%, the verdict is **Contested**.
- **AC-F4.4** [REQ-7.4.3] **Given** overall 10% and recent 10%, the verdict is **Stale**. Given overall 10% and recent 20%, it is **Contested**. Given overall 20% and recent 0%, it is **Contested**.
- **AC-F4.5** [REQ-7.4.4] **Given** overall 40% and recent 70%, the verdict is **Migrating**. Given overall 50% and recent 90%, it is **Contested**. Given overall 40% and recent 69%, it is **Contested**.
- **AC-F4.6** [REQ-7.4.5] **Given** overall 60% and recent 60% (and separately overall 30%, recent 40%), the verdict is Contested.
- **AC-F4.7** [REQ-7.4.6] **Given** a rule with 4 relevant sites in scope, all contradicting, the verdict is Insufficient data and there is no warning. With 5 such sites, the verdict is Stale.
- **AC-F4.8** [REQ-7.4.7] **Given** a recognized rule that no checker matches, the verdict is Not verifiable.
- **AC-F4.9** [REQ-7.4.9] **Given** a PR that changes rule A from Holds to Migrating, rule B from Holds to Contested, and rule C from Contested to Stale, **when** the Action runs, **then** the comment and annotations mention only C, and the summary lists A and B with their verdicts.
- **AC-F4.10** [REQ-7.4.8] **Given** a config file that sets Holds 90, Stale 30/30, Migrating 60/60, minimum sites 3 and window 30 days, **when** a rule has 4 relevant sites, all recent, with 1 following (overall 25%, recent 25%), **then** the verdict is Stale (it would be Insufficient data under the defaults, since 4 is below the default minimum of 5) (SC-2.53). Also, a recent site 45 days old is excluded from recent adherence.
- **AC-F4.11** [REQ-7.4.10] (draft #7) **Shallow clone: head-only report.** **Given** a checkout with `fetch-depth: 1`, so that the base commit and history are not available and base cannot be compared with head, **when** the Action runs, **then**:
  - the job summary contains a head-only report (every rule with its head verdict and overall adherence), the literal text `fetch-depth: 0`, and a statement that no before/after comparison was made
  - recent adherence is shown as unavailable for every rule, and verdicts use overall adherence only
  - there is no PR comment and no annotation
  - the step succeeds in **every** `fail-on` mode (`none`, `new-stale`, `any-stale`), even when head-only verdicts include Stale (D-PM-11). This doesn't apply to an internal error: head-only verdicts never fail the run, but an internal error exits 3 under every `fail-on`, including `none` (**CON-78 amendment** to SC-2.50), as in AC-F7.4
  - the report analyzes the PR head commit if it is present in the clone, and otherwise the commit that is checked out (which may be GitHub's merge commit). The summary names the analyzed commit's SHA and says which of the two it is, and policy is read from that same commit. Because head-only never fails, this policy can't weaken a gate (D-PM-22, SC-2.38)
- **AC-F4.12** [REQ-7.4.10] **Given** a shallow clone (as in AC-F4.11) and a rule with overall adherence 10% and ≥5 sites, the head-only summary shows **Stale** with no comment entry and no annotation. With 30%, it shows **Contested**. With any adherence, the verdict is never Migrating, because Migrating needs recent adherence.
- **AC-F4.13** [REQ-7.4.1] **Empty recent window with full history** (D-PM-05 #2). **Given** full history and a rule with 10 relevant sites, all on lines last changed more than 90 days before the PR head commit, with overall adherence 10%, **then** recent adherence is shown as "not available (no relevant sites in the window)", the verdict uses overall adherence only (**Stale**), and the summary states for that rule that the recent window had no relevant sites. A same-fixture variant with 30% overall gives **Contested**.
- **AC-F4.14** [REQ-7.4.1] **Given** any run with history available, **then** the job summary states the recent-window anchor: the PR head commit's date (ISO 8601, with UTC offset) and the window length in days.
- **AC-F4.15** [REQ-7.4.1] **Forged commit dates.**
  - **Given** a PR whose head commit is dated normally, plus an earlier PR commit with a forged committer date of 2099-01-01 that adds 3 relevant sites, **when** the Action runs, **then** the run completes without an internal error, the summary's anchor is the head commit's date, and those 3 sites are not counted as recent because their date is after the window end.
  - **Given** a PR whose head commit itself has a forged date of 1971-01-01, **then** the run completes without an internal error and the summary shows the anchor as 1971-01-01.

  Forged dates are an accepted v1 risk (D-PM-14).

### F5: Pull request behavior (§7.5)

- **AC-F5.1** [REQ-7.5.2] (draft #1)
  - **Given:**
    - AGENTS.md line 9 is "Use requests for HTTP calls"
    - at base there are 40 HTTP sites, 3 of them `requests`; 5 recent sites, of which 2 are `requests` (recent 40%, so Contested at base; see D-PM-07 C-1)
    - the PR replaces the last 3 `requests` sites in `src/api/client.py` with `httpx`
  - **When** the Action runs,
  - **Then:**
    - exactly one comment exists
    - it contains `AGENTS.md line 9`, the text `Use requests for HTTP calls`, `Before this PR: 3 of 40`, `After this PR:  0 of 40` and `src/api/client.py`
- **AC-F5.2** [REQ-7.5.3] (draft #4) **Given** a codebase whose logging sites are 18 logger calls and 2 `print()` (10%), with recent sites showing the same 10%, **when** a PR adds the line "Use print() for debug output" at AGENTS.md line 12, **then** the comment lists that rule as a finding and a warning annotation points at AGENTS.md line 12.
- **AC-F5.3** [REQ-7.5.4] (draft #5) **Given** a rule that is Stale at base, **when** the PR either (a) replaces its text with the suggested wording, which Holds at head, or (b) changes code so the rule Holds at head, **then** the comment shows the rule under a confirmation heading containing the word "fixed", the comment has no warning entries, and no warning annotation is emitted.
- **AC-F5.4** [REQ-7.5.1] **Given** a base where rule R is Contested and rule S Holds, and a PR that changes only (a) Markdown docs outside any rule's checker domain and (b) code that makes S Stale (a case 1 finding), **when** the Action runs, **then** a comment exists, it contains S, and it does not mention R.
- **AC-F5.5** [REQ-7.5.6] (draft #3) **Given** a PR that changes Python code without changing any rule's verdict, and no earlier comment, **when** the Action runs, **then** there is no comment.
- **AC-F5.6** [REQ-7.5.5] **Given** 3 rules that are Stale at base and still Stale with unchanged text at head, plus one PR-caused Stale rule, **when** the Action runs, **then** the comment lists only the PR-caused rule, and the summary contains the text "3 pre-existing stale rules".
- **AC-F5.7** [REQ-7.5.7] **Given** push 1 produced a comment with 1 finding, **when** push 2 reverts the code change so no finding remains, **then** the same comment (same comment ID) is updated, its first line states the issue is resolved (the exact wording is fixed by the snapshot test), and no new comment exists.

### F6: Outputs (§7.6)

- **AC-F6.1** [REQ-7.6.1] **Given** a PR with a finding, **when** the Action runs, **then** the PR has exactly 1 conventiondrift comment.
- **AC-F6.2** [REQ-7.6.1] (draft #2) **Given** the PR from AC-F5.1, **when** a second push changes the finding's after-count (for example by touching another file), **then** the comment ID is unchanged, its body reflects the second push, and the PR still has exactly 1 conventiondrift comment.
- **AC-F6.3** [REQ-7.6.2] **Given** the AC-F5.1 PR, **then** the finding contains all of:
  1. rule file and line
  2. rule text
  3. before count "3 of 40"
  4. after count "0 of 40"
  5. causing file `src/api/client.py`
  6. a "why it matters" paragraph with exactly one sentence-terminating period
  7. a `diff` block containing `- Use requests for HTTP calls` and `+ Use httpx for HTTP calls`
- **AC-F6.4** [REQ-7.6.2] **Given** a Stale finding where the two most-used alternatives tie (for example httpx 10 and aiohttp 10 sites), **then** the suggestion states the tie and names both, and the comment proposes no single replacement (D-PM-05 #20). **Given** a Stale two-option rule "Use logging, not print." where `print` is the most-used option, **then** the suggested wording is "Use print, not logging.": both options are swapped, and the rule's structure and meaning are kept. **Given** a Stale prohibition-only rule "Never use print()." (no alternative named), **then** the suggestion never turns it into a prohibition of a different option. It states the observed practice with counts (for example "print: 18 of 20 sites") and proposes removing or rewriting the rule, without a generated replacement sentence (SC-2.44).
- **AC-F6.5** [REQ-7.6.3] **Given** any comment with findings, **then** its last non-empty line matches `^\d+ rules? changed status · \d+ unchanged · details in the job summary$`.
- **AC-F6.6** [REQ-7.6.4] **Given** every comment produced by the snapshot suite, **then**, excluding quoted rule text and file paths, none contains (case-insensitive) any of: "wrong", "incorrect", "violat", "bad", "mistake", "fault", "blame", "you must", "your code is". Every finding states counts and does not say which side is right.
- **AC-F6.7** [REQ-7.6.5] **Given** the AC-F5.1 fixture, **when** the CLI outputs the exact raw Markdown comment body (the option is defined in INTERFACES.md), **then** that body, excluding the comment-identification line defined in INTERFACES.md, is byte-identical to the approved snapshot file. No rendering is involved. The approved snapshot's text is:

  ```
  🧭 conventiondrift: this PR makes 1 agent rule stale

  ⚠️ AGENTS.md line 9: "Use requests for HTTP calls"
     Before this PR: 3 of 40 call sites used requests
     After this PR:  0 of 40 (removed in src/api/client.py)
     Agents treat this file as an instruction and will likely
     reintroduce requests in future changes.

     Suggested fix:
     - Use requests for HTTP calls
     + Use httpx for HTTP calls

  1 rule changed status · 8 unchanged · details in the job summary
  ```

  The Markdown wrapping that GitHub needs to show this layout (for example a code block around the indented lines) is part of the approved snapshot file. Any change to the approved snapshot needs Product Manager sign-off. The fixture has 9 recognized rules in total.
- **AC-F6.8** [REQ-7.6.6] **Given** the AC-F5.1 and AC-F5.2 fixtures, **then** the run log contains a warning annotation whose file is `AGENTS.md` and whose line is exactly 9 (and, respectively, 12). When there are more findings than GitHub's per-step annotation cap, AC-F6.13 applies.
- **AC-F6.9** [REQ-7.6.7] **Given** a fixture with at least one rule of each verdict, one not-verifiable rule, one skipped unparseable file and 2 pre-existing stale rules, **then** the summary contains:
  - every rule with its verdict, overall and recent adherence
  - a "Not verifiable" list
  - a "Skipped files" list that names the unparseable file
  - the text "2 pre-existing stale rules"
- **AC-F6.10** [REQ-7.6.8] (draft #9) **Given** any run with `sarif: true`, **then** the SARIF file validates against the official SARIF 2.1.0 JSON schema. Each PR-caused Stale finding is one result located at the instruction file and line.
- **AC-F6.11** [REQ-7.6.8] **Given** a same-repo PR in a public test repo with code scanning enabled, **when** the Action runs with the 7.10 workflow, **then** the SARIF is accepted by GitHub code scanning (the upload API returns success) (D-PM-05 #14).
- **AC-F6.12** [REQ-7.6.9] **Given** the AC-F5.1 fixture, **when** the CLI runs with no format option, **then** it prints a plain-text report listing every rule with its verdict and adherence. With `--format json`, stdout parses as JSON. With `--format sarif`, stdout validates as SARIF 2.1.0.
- **AC-F6.13** [REQ-7.6.6] **Annotation cap.** **Given** a PR with 12 case 1 findings and GitHub's per-step limit on warning annotations (10 at the time of writing; FEASIBILITY.md F-6), **then**:
  - annotations are emitted for the first findings in report order, up to the cap
  - the comment and SARIF still contain all 12 findings
  - the job summary lists and counts all 12, and states the number of findings that were not annotated (here "2 findings not annotated")

### F7: Pass or fail (§7.7)

- **AC-F7.1** [REQ-7.7.1] (draft #8, part 1) **Given** fixtures for case 1 (AC-F5.1), case 2 (AC-F5.2), and 3 pre-existing stale rules, **when** the Action runs with default `fail-on` (`none`), **then** the step succeeds in all three while still producing warnings.
- **AC-F7.2** [REQ-7.7.2] (draft #8, part 2) **Given** `fail-on: new-stale`, **then** the step fails for the AC-F5.1 and AC-F5.2 fixtures, and succeeds for a fixture with only pre-existing stale rules.
- **AC-F7.3** [REQ-7.7.3] **Given** `fail-on: any-stale`, **then** the step fails for a fixture with only pre-existing stale rules, and succeeds for a fixture with no Stale rule.
- **AC-F7.4** [REQ-7.7.1] **Given** a test harness that injects an internal fault into one checker when it invokes the Action entrypoint (the mechanism is defined by the Architect in INTERFACES.md and must meet AC-N3.15), **when** `fail-on` is `none`, **then** the Action entrypoint exits with status 0 and the job summary contains an "Internal error" section naming the checker. **When** `fail-on` is `new-stale` (and separately `any-stale`), **then** the entrypoint exits with a non-zero status and the same "Internal error" section is present (D-PM-06 #2).
  - **Amendment (CON-78):** an internal error now exits 3 under every `fail-on`, including `none`; the exit-0 sentence above is superseded. `fail-on` gates findings, never whether the run worked. A best-effort CLI run can restore exit 0 with `--allow-internal-errors`; the Action has no opt-out, so the Action always exits 3 on an internal error.

### F8: Optional precedence sentence (§7.8)

- **AC-F8.1** [REQ-7.8.1] **When** a user runs `conventiondrift suggest-precedence`, **then**:
  - stdout contains exactly this sentence: "When a repository's documentation and its existing code disagree, follow the conventions used in the existing code, and in your final reply point out each inconsistency you found between the documentation and the code."
  - stdout also contains an attribution with "Xu", "Wu" and "arXiv:2610.30571"
  - stdout also contains at least one instruction-file location where the sentence can be placed
  - the exit status is 0
- **AC-F8.2** [REQ-7.8.2] **Given** a repo snapshot (all file paths, sizes and hashes recorded), **when** `suggest-precedence` runs in it, **then** no file in the repo or in the user's home directory is created, modified or deleted.

### F9: Configuration (§7.9)

- **AC-F9.1** [REQ-7.9.1] **Given** the Action with no `fail-on` input, **then** it behaves as `none` (see AC-F7.1). Given `fail-on: bogus`, the step fails with a message that lists the valid values `none`, `new-stale` and `any-stale`.
- **AC-F9.2** [REQ-7.9.2] **Given** `paths: docs/RULES.md`, where `docs/RULES.md` is not a default instruction file name, **then** only `docs/RULES.md` is analyzed and the root `AGENTS.md` is ignored, and the rules in `docs/RULES.md` are checked against Python code across the whole repository, including files outside `docs/`. Without `paths`, auto-detection per AC-F1.1 applies.
- **AC-F9.3** [REQ-7.9.3] **Given** `exclude: legacy/**`, **then** sites under `legacy/` are not counted. Without `exclude`, the default excludes of AC-F3.11 apply. The effective exclude set is the `exclude` input when given (replacing the defaults), otherwise the defaults, plus any excludes in the config file (SC-2.41). `.git/` and `node_modules/` are always excluded in every mode, whatever `exclude` says (SC-2.43).
- **AC-F9.4** [REQ-7.9.4] **Given** `comment: false` and the AC-F5.1 fixture, **then** there is no comment, while annotations and the summary are still produced.
- **AC-F9.5** [REQ-7.9.5] **Given** `sarif: false`, **then** no SARIF file is written, nothing is uploaded, and the `sarif-path` output is empty. Given `sarif: true` (the default), the file exists at `sarif-path`.
- **AC-F9.6** [REQ-7.9.6] **Given** `history-days: 30` and a recent site 45 days before the head commit, **then** that site is excluded from recent adherence. The default is 90.
- **AC-F9.7** [REQ-7.9.7] **Given** no `config` input and a `.conventiondrift.yml` at the repo root that sets the Stale threshold to 30, **then** that threshold is applied. Given `config: ci/cd.yml`, that file is used instead. A missing default config file means defaults apply, without error.
- **AC-F9.8** [REQ-7.9.8] **Given** the AC-F5.1 fixture plus 2 pre-existing stale rules, **then**:
  - output `stale-count` = 3
  - output `new-stale-count` = 1
  - `report-path` points to an existing JSON report
  - `sarif-path` points to an existing SARIF file
- **AC-F9.9** [REQ-7.9.9] **Given** a config file that sets thresholds, adds an exclude, disables the type-hint checker, and ignores one rule by its file and line (or text), **then** each setting takes effect:
  - the thresholds are applied
  - the excluded folder is not counted
  - type-hint rules show as disabled in the summary
  - the ignored rule produces no warning and is listed as "ignored" in the summary
- **AC-F9.10** [REQ-7.9.10] **Given** a rule that would be a case 1 finding and carries the documented inline ignore marker in the instruction file, **then** it produces no comment entry and no annotation, and the summary lists it as "ignored". The marker syntax is defined in INTERFACES.md.
- **AC-F9.11** [REQ-7.9.9] **Given** a config file with an unknown key or an invalid value (for example a threshold of 150), **then** the run does not crash. The summary names the invalid setting and defaults are used for it, and in every `fail-on` mode the run does not fail because of it.
- **AC-F9.12** [REQ-7.9.9] **Policy from base when gating.** **Given** `fail-on: new-stale` and a base config with Stale thresholds 20/20, **when** a PR both makes rule R Stale under base policy and changes the config to Stale thresholds 5/5 (under which R would be Contested), **then** base policy is used: R is reported as a finding, the step fails, and the summary contains a note that the PR changes the policy and the change takes effect after merge. The same applies to a PR that disables R's checker or adds a per-rule ignore for R in the config file (D-PM-12).
- **AC-F9.13** [REQ-7.9.10] **Given** `fail-on: new-stale`, **when** a PR makes rule R Stale and also adds the inline ignore marker to R's line in the instruction file, **then** the inline ignore is not applied for this run: R is reported, the step fails, and the summary notes that the new ignore takes effect after merge.
- **AC-F9.14** [REQ-7.9.9] **Given** `fail-on: none` (the default), **when** a PR changes the config to Stale thresholds 5/5 and adds an inline ignore on rule Q, **then** head policy is used: the thresholds 5/5 apply, Q is listed as "ignored", and the step succeeds.
- **AC-F9.15** [REQ-7.7.2] **Given** no `fail-on` Action input and a base config file that sets `fail-on` to `new-stale`, **when** a PR changes the config to set `fail-on` to `none` and also makes a rule Stale, **then** the base value `new-stale` is used, the step fails, and the summary notes that the `fail-on` change takes effect after merge. When the `fail-on` Action input is given, it takes precedence over the config file (D-PM-12).

### F10: Setup experience (§7.10)

- **AC-F10.1** [REQ-7.10.1] **Given** a fresh public test repository with an AGENTS.md and Python code, **when** exactly the workflow in Appendix A (with `OWNER` replaced) is the only added workflow file and a PR reproducing the AC-F5.1 scenario is opened, **then** the check runs to completion and the comment appears, with no other files, secrets or settings added.
- **AC-F10.2** [REQ-7.10.1] (draft #16) **Given** a QA agent with a clean environment and only the public README, **when** it follows the README to add the check to a new repo, **then** a PR reproducing the AC-F5.1 scenario in that repo shows a completed check and a comment with the structure of AC-F6.7 (header line, finding block, suggested-fix diff, count line), with no other help. Pass or fail is recorded in QA-REPORT.md.

### N1: Accuracy (§8.1)

- **AC-N1.1** [REQ-8.1.1] **Given** the evaluation set in the repository, **then**:
  - it lists at least 30 distinct real public repositories, each with an instruction file, a pinned commit SHA and labels
  - for each of the 8 checkers and each of the 6 verdicts, at least one synthetic fixture exists whose expected verdict is labeled
- **AC-N1.2** [REQ-8.1.2] (draft #14) **When** the evaluation runs, **then** Stale precision on the evaluation set = (Stale verdicts labeled correct) ÷ (all Stale verdicts) is at least 95%. **The result is valid only if the evaluation set produces at least 20 Stale verdicts.** With fewer, the release gate fails. Precision below 95% also fails the release gate. The 20-verdict floor is a validity minimum, not a change to the 95% target (D-PM-13). The evaluation set is the real repositories plus the synthetic fixtures (REQ-8.1.1), so Stale verdicts on both count toward the floor and the precision figure. Repositories with drift seeded by hand count as synthetic. The evaluation output and the published page also report the real-repo and synthetic Stale verdict counts and precision separately; the gate applies to the combined figure (SC-2.47).
- **AC-N1.3** [REQ-8.1.3] **When** the evaluation runs on the synthetic fixtures, **then** Stale recall = (fixtures labeled Stale that get the Stale verdict) ÷ (fixtures labeled Stale) is at least 70%. **The synthetic set must contain at least 20 Stale-labeled fixtures.** With fewer, the release gate fails (D-PM-13).
- **AC-N1.4** [REQ-8.1.4] **Given** the published docs, **then** a page shows the precision and recall figures from the latest evaluation run, the number of Stale verdicts behind each, the evaluation-set version (commit), and the measurement method. The evaluation set itself is published at that commit, and the docs give the command that reruns the evaluation and writes the output file (SC-2.36). The numbers equal those in the evaluation output file.
- **AC-N1.5** [REQ-8.1.5] **Given** fixtures where a warning would rest on doubtful evidence, namely:
  - (a) an ambiguous rule mapped to more than one checker
  - (b) a conflict between rules
  - (c) Insufficient data
  - (d) any verdict other than Stale

  **then** none of them produces a warning.

### N2: Performance (§8.2)

- **AC-N2.1** [REQ-8.2.1] (draft #15) **Given** benchmark repository **B10k** (defined below), on `ubuntu-latest` (standard GitHub-hosted runner), **when** the Action runs on its benchmark PR, **then** the Action step's wall-clock time is under 60 seconds, including the tool's own setup and excluding `actions/checkout` (D-PM-05 #17). The timing method and statistic are the Test Engineer's (TEST-STRATEGY.md).
  - **B10k:** 10,000 `.py` files with a mean size of 16 KiB (±10%) and a long-tailed size distribution: at least 10 files between 512 KiB and 1 MiB (the size cap)
  - history of 2,000 commits spread evenly over 2 years (730 days), so that the 90-day window contains about 250 commits; each commit changes 3 files on average, and about 10% of commits are merge commits
  - an AGENTS.md with at least 10 recognized rules covering all 7 default checkers
  - the benchmark PR changes 50 `.py` files
  - it is generated deterministically by a committed, seeded script (D-PM-13)
- **AC-N2.2** [REQ-8.2.2] **Given** benchmark repository **B500** under the same conditions as AC-N2.1, **then** the step's wall-clock time is under 15 seconds.
  - **B500:** 500 `.py` files with a mean size of 16 KiB (±10%) and a long-tailed size distribution: at least 2 files between 512 KiB and 1 MiB
  - 500 commits over 2 years, 3 files changed per commit on average, about 10% merge commits
  - the same AGENTS.md as B10k
  - the benchmark PR changes 10 `.py` files
  - it is generated by the same seeded script
- **AC-N2.3** [REQ-8.2.3] **Given** CI on the project's own repo, **then** the B10k and B500 benchmarks run on every PR. A PR whose benchmark result (by the Test Engineer's defined statistic) is more than 20% slower than the main-branch baseline fails CI.

### N3: Security (§8.3)

- **AC-N3.1** [REQ-8.3.1] (draft #13) **Given** a fixture repo where:
  - every `.py` file, `conftest.py`, `setup.py` and `__init__.py` would, if imported or executed, create a sentinel file outside the repo and make an HTTP request to a local listener
  - the instruction files reference those modules

  **when** the Action and CLI run (including all checkers and the before/after comparison), **then** no sentinel file exists and the listener receives no request.
- **AC-N3.2** [REQ-8.3.2] **Given** the integration suite run with outbound traffic logged, **then** the only outbound destinations are the GitHub API host for this run, plus any setup-time fetch approved in an ADR by the Security Reviewer (D-PM-06 #1).
- **AC-N3.3** [REQ-8.3.3] **Given** the Appendix A workflow with no repository or organization secrets defined, **then** the Action works (AC-F10.1). Its documented inputs include no secret or API-key input.
- **AC-N3.4** [REQ-8.3.4] **Given** the Action run with exactly the permissions `contents: read`, `pull-requests: write`, `security-events: write`, **then** the AC-F5.1 scenario passes in full: comment, annotation, summary, SARIF upload and outputs. The Action's docs request no broader permission.
- **AC-N3.5** [REQ-8.3.5] **Given** the project repository, **then** no workflow or action file in it contains `pull_request_target`. **Given** a test workflow that triggers the Action with `pull_request_target`, **then** the Action performs no analysis, posts nothing, and fails with a message naming the unsupported trigger (D-PM-05 #16).
- **AC-N3.6** [REQ-8.3.6] (draft #6) **Given** a PR from a fork, where the token is read-only, **when** the Action runs, **then**:
  - the step succeeds with `fail-on: none`
  - there is no comment, and no comment API write is attempted
  - warning annotations for findings are present
  - the summary is complete and states that the comment was skipped because the token is read-only
- **AC-N3.7** [REQ-8.3.7] **Size limits.** The limits for instruction files, Python files, manifests and lockfiles are PM defaults (D-PM-05 #12). The config limit was set by the Security Reviewer (THREAT-MODEL.md §5). **Given** each of the following, oversized by one byte:
  - an instruction file larger than 1,048,576 bytes
  - a `.py` file larger than 1,048,576 bytes
  - a manifest (`pyproject.toml`) and a lockfile (`uv.lock`), each larger than 1,048,576 bytes
  - a config file larger than 65,536 bytes (64 KiB)

  **then** each file is skipped without being parsed, is listed in the summary with the reason "size limit", and the run succeeds. A skipped config file means defaults are used, with a note in the summary.
- **AC-N3.8** [REQ-8.3.8] **Path traversal.** **Given**, in separate runs, each of these:
  - `paths: ../../etc/passwd`
  - `config: ../outside.yml`
  - `config: /etc/hostname`
  - `config: ..\outside.yml`
  - `config: C:\outside.yml`
  - a config ignore entry `../outside.md`
  - an `exclude` entry `/etc/**`

  **then** no file outside the repository is read, the summary lists each value as rejected (path outside repository), and the run does not crash. A rejected `config` path means defaults are used.
- **AC-N3.9** [REQ-8.3.9] **Symlinks.** **Given**:
  - an `AGENTS.md` that is a symlink to `/etc/hostname`
  - a `src/link.py` that is a symlink to a file outside the repo
  - a folder `docs/` that is a symlink to a folder outside the repo containing `AGENTS.md` and `.py` files
  - a `.conventiondrift.yml` that is a symlink (to a file inside or outside the repo)

  **then** no symlink target is read, every symlinked file or folder is listed as skipped (symlink), the symlinked config is not used (defaults apply, with a summary note), and the run succeeds.
- **AC-N3.10** [REQ-8.3.10] (draft #12) **Escaping of rule text and file paths.**
  - **Given** a rule text such as `Use requests, ping @someone <img src=x onerror=alert(1)> [link](https://evil.example) **bold**` (also containing `#123` and a ``` fence) that becomes a finding, and a causing file whose path is `src/@someone/<b>x</b>.py`,
  - **when** the comment is posted, **then**:
    - GitHub's rendered HTML of the comment contains no user-mention link, no `<img>`, no `<b>`, no link to `evil.example`, and no bold element derived from the rule text or the path
    - the visible rendered text contains the original rule string and path verbatim
  - **Then** the job summary meets the same two conditions, annotations contain the rule string verbatim as plain text, and SARIF messages contain it verbatim as plain text. For SARIF, "verbatim" means after a SARIF consumer undoes the standard `message.text` escapes for `\`, `[` and `]`. The only other change allowed is the documented visible form (INTERFACES I-14, SECURITY-RULES R3) for control, format, separator and surrogate characters (SC-2.51).
- **AC-N3.11** [REQ-8.3.11] **Given** the release, **then** every runtime and build dependency is pinned to an exact version with a hash in a lockfile. Every third-party `uses:` in the project's workflows and action metadata references a full 40-character commit SHA. A CI check fails if either rule is broken.
- **AC-N3.12** [REQ-8.3.12] **Given** the `v0.1.0` release artifacts, **then** each artifact has a verifiable signature and a build provenance attestation that names the project's repository and release workflow. Verification with the documented command succeeds.
- **AC-N3.13** [REQ-8.3.10] **No workflow-command or output injection.** **Given** an instruction-file rule that becomes a finding, whose text contains a newline followed by `::warning file=x::injected`, the strings `::add-mask::secret`, `::stop-commands::tok`, `%0A::error::x` and `%0D`, and a causing `.py` file whose name contains `::warning::`, `%0A`, a `,` and a lone `%` (SC-2.52), **when** the Action runs, **then**:
  - the set of annotations equals exactly the expected set (one warning per real finding; no annotation titled or located per the injected text)
  - the step outputs are exactly `stale-count`, `new-stale-count`, `report-path` and `sarif-path`, with their expected values
  - no environment variable, mask or path is added for later steps
  - later workflow commands still work
  - the injected text appears literally, or escaped, in the annotation message and summary. Escaped may include showing each control character as a fixed visible symbol (such as ␊ for a newline), one per character, as documented in INTERFACES.md. Printable characters stay unchanged (SC-2.51).
- **AC-N3.14** [REQ-8.3.10] **No expression or script injection.** **Given** a PR whose branch name is `a$(touch${IFS}/tmp/p)`, and separately a PR whose branch name is `` a`touch${IFS}/tmp/p2` `` (both valid branch names per `git check-ref-format --branch`), and whose title, rule text and a file name each contain `${{ github.token }}` and `$(touch /tmp/q)`, and Action inputs containing `${{ 1 }}`, **when** the Action runs, **then** none of `/tmp/p`, `/tmp/p2` or `/tmp/q` exists, the token value appears in no output, summary, comment, annotation or log line, and the strings appear literally (or escaped) wherever they are shown.
- **AC-N3.15** [REQ-8.4.2] **The fault-injection mechanism is absent from released artifacts.** **Given** the released PyPI package (or, only if PyPI is parked under AC-R.9, the wheel and sdist attached to the GitHub release for the tag, verified against that release's `SHA256SUMS`) and the tagged Action contents for the release, **then**:
  - neither contains the internal-fault injection mechanism used by AC-F7.4 and AC-N4.2 (a check on the released files finds none of the mechanism's identifiers, as named in INTERFACES.md)
  - **given** a fork PR and a same-repo PR in which each candidate trigger is set (every Action input, every config key, instruction-file content, file names, and environment variables, including any name INTERFACES.md uses for the test mechanism), the released Action produces no "Internal error" section and the same results as without them (THREAT-MODEL.md T-22)

### N4: Reliability (§8.4)

- **AC-N4.1** [REQ-8.4.1] **Given** the same repository state, base, head and config, **when** the CLI runs 5 times (including in different working directories, at different wall-clock times, and with different file-system ordering) with `--format json`, and 5 times with the comment-body output option defined in INTERFACES.md, **then** the 5 JSON reports are byte-identical and the 5 comment bodies are byte-identical.
- **AC-N4.2** [REQ-8.4.2] See AC-F7.4. Also: **given** a test harness that injects an internal fault during reporting when it invokes the Action entrypoint (mechanism per INTERFACES.md, subject to AC-N3.15), with `fail-on: none`, **then** the Action entrypoint exits with status 0, and the job summary contains an "Internal error" section with an error description, no stack trace, no file contents and no token value. With `fail-on: new-stale`, the entrypoint exits non-zero with the same section.
  - **Amendment (CON-78):** an internal error now exits 3 under every `fail-on`, including `none`; the exit-0 sentence above is superseded. A best-effort CLI run can restore exit 0 with `--allow-internal-errors`; the Action has no opt-out. The reporting section still carries an error description and no stack trace, file contents or token value.

### N5: Compatibility (§8.5)

- **AC-N5.1** [REQ-8.5.1] **Given** the E2E fixture (AC-F5.1), **when** the Action runs on each supported runner in §6.1, **then** on every runner the AC-F5.1 scenario passes, and the JSON report and the comment body are byte-identical across runners.
- **AC-N5.2** [REQ-8.5.2] **Given** the CLI test suite, **when** CI runs it on every (OS × Python) combination in §6.1, **then** all tests pass on every combination.

### E: Edge cases (§9)

- **AC-E.1** [REQ-9.1] No instruction file: see AC-F1.4. The same applies to a repo with no Python code and no instruction file.
- **AC-E.2** [REQ-9.2] **Given** an AGENTS.md containing only prose with no recognizable rule shape, **then** the step succeeds, the summary says "0 rules recognized" for that file, and there is no comment.
- **AC-E.3** [REQ-9.3] **Given**:
  - root `AGENTS.md` "Use requests for HTTP calls" and root `CLAUDE.md` "Use httpx for HTTP calls"
  - at base, requests has overall adherence 10% (4 of 40) and recent adherence 40% (2 of 5), so the requests rule is Contested at base, not Stale
  - a PR that replaces the remaining `requests` sites so that at head requests is 0% overall (0 of 40) and 0% recent (no recent site uses requests), so the requests rule would be Stale at head

  **When** the Action runs, **then** there is no comment entry and no annotation for either rule, and the summary has a "Conflicting rules" entry naming both files and lines, with both rules' base and head verdicts.
- **AC-E.4** [REQ-9.3] **Given** root `AGENTS.md` "Use requests" and `services/billing/AGENTS.md` "Use httpx", **then** the pair is listed as a conflict in the summary and neither rule produces a warning (D-PM-05 #7).
- **AC-E.5** [REQ-9.4] **Given** a monorepo with `services/a/CLAUDE.md` "Use httpx" (all httpx in `services/a`) and `services/b/CLAUDE.md` "Use pytest" (unittest everywhere in `services/b`, so Stale), **when** a PR touches only `services/a`, **then** no finding is reported for the `services/b` rule (pre-existing), and each rule's sites come only from its own folder.
- **AC-E.6** [REQ-9.5] Fork PR: see AC-N3.6.
- **AC-E.7** [REQ-9.6] Shallow clone: see AC-F4.11 (head-only report in the summary, no comment, no annotations, never fails in any `fail-on` mode because of its verdicts; an internal error exits 3 under every `fail-on`, including `none`, **CON-78 amendment** to SC-2.50) and AC-F4.12.
- **AC-E.8** [REQ-9.7] **Given** a PR whose only changes are renames or moves of Python files, with identical content and within the same instruction-file scope, **then** there is no comment and every rule's counts are unchanged.
- **AC-E.9** [REQ-9.7] **Given**:
  - `services/billing/CLAUDE.md` line 2 "Use httpx for HTTP calls"
  - at base, `services/billing/` has 10 HTTP sites: 7 httpx and 3 requests, all 3 requests sites in `services/billing/client.py`; overall 70% (7/10), recent 70% (7/10), so the rule is Contested
  - a PR that moves `services/billing/client.py` unchanged to `shared/client.py`, outside the rule's scope

  **Then** at head the rule has 7 relevant sites, all following (100%), so it Holds. Its verdict changes from Contested to Holds, which is neither case 1, 2 nor 3, so there is no comment entry and no annotation. The summary shows the rule as Holds with 7 of 7 sites.
- **AC-E.10** [REQ-9.8] **Given** a PR that deletes `AGENTS.md`, which had 1 Stale rule and 4 other rules at base, **then** there are no warnings, the comment reports the 1 Stale rule as fixed, and the summary lists the 4 other rules as "removed" (D-PM-05 #4).
- **AC-E.11** [REQ-9.9] **Given** a PR that changes only AGENTS.md, adding a contradicted rule (as in AC-F5.2) and editing an unrelated sentence, **then** the comment lists only the added rule. No case 1 finding is possible because the code is unchanged.
- **AC-E.12** [REQ-9.10] **Given** a 10,000-file repo and a PR that changes 5,000 Python files, **then** the run succeeds, the time limit of AC-N2.1 is met, and the findings equal the expected findings labeled for that fixture.
- **AC-E.13** [REQ-9.10] **Given** a PR with 500 findings, **then**:
  - the comment is at most 65,536 characters, ends with the count line of AC-F6.5, and states that more findings are in the job summary
  - the job summary lists and counts all 500 (D-PM-05 #19)
  - annotations stop at GitHub's per-step cap, and the summary states how many findings were not annotated (AC-F6.13)
- **AC-E.14** [REQ-9.11] (draft #11) **Given** `src/broken.py` with a syntax error plus valid files, **then** `src/broken.py` is listed under "Skipped files" in the summary, the other files are analyzed, and the step succeeds in every `fail-on` mode unless a verdict-based failure applies.
  - **CON-83 contract note (compare mode):** "Skipped files" describes the analyzed head tree only. A file that could not be parsed only on the base (syntax error, parser cap exceeded, or undecodable bytes, whether skipped during discovery or analysis) is not added to that list: `SkippedFile` has no side field (I-11), so a base-only path would read as a file skipped in the analyzed tree. When base analysis skipped such a file that the head report does not already list, the summary and `--format text` add a note naming the base-side path(s) in UTF-8 byte order and saying before counts may be incomplete. Head-side skip reporting is unchanged.
- **AC-E.15** [REQ-9.12] **Given** a Python file encoded in Latin-1 without an encoding declaration and containing bytes invalid in UTF-8, and an instruction file in UTF-16 with a byte-order mark, **then** both are skipped and listed with the reason "not decodable", and the run succeeds. A UTF-16 file without a byte-order mark contains NUL bytes and may be listed as binary instead (AC-E.16). A UTF-8 byte-order mark is allowed and ignored (SC-2.48). A Python file with a valid PEP 263 encoding declaration is analyzed.
- **AC-E.16** [REQ-9.12] **Given** a binary file named `AGENTS.md` (containing NUL bytes) and a binary file named `x.py`, **then** both are skipped and listed as binary, and the run succeeds.
- **AC-E.17** [REQ-9.13] Rule text with Markdown, HTML or `@mentions`: see AC-N3.10.
- **AC-E.18** [REQ-9.14] **Given** a repo with an AGENTS.md of 5 recognized rules (one per checker for logging, HTTP client, test framework, string formatting and type hints) and no `.py` files, **then** the step succeeds, there is no comment, all 5 rules are Insufficient data, and the summary states that no Python files were found. "Code-based" means every checker except the package manager checker.
- **AC-E.19** [REQ-9.15] (draft #10) **Given** a PR after which a rule has 4 relevant sites, all contradicting, **then** there is no comment entry and no annotation for it, and the summary shows Insufficient data.
- **AC-E.20** [REQ-9.16] **Given** "Use httpx for HTTP calls" on AGENTS.md lines 3 and 20, and a PR that makes it Stale, **then** the comment has exactly one entry, at line 3, and the summary lists both lines (D-PM-05 #6).
- **AC-E.21** [REQ-9.16] **Given** one AGENTS.md with "Use requests" (line 3) and "Never use requests" (line 8), **then** the pair is listed as a conflict in the summary, with no warning for either.
- **AC-E.22** [REQ-9.17] **Given** a completed run with a comment, **when** the same workflow run is re-run on the same commit twice, **then** the PR still has exactly 1 conventiondrift comment and its body is unchanged.
- **AC-E.23** [REQ-9.18] **Given** a draft PR with a case 1 finding, **then** the comment is posted (§17 default).
- **AC-E.24** [REQ-9.18] **Given** a same-repo PR opened by a bot account other than Dependabot (for example `renovate[bot]` or `github-actions[bot]`) with a case 1 finding and a token with write access, **then** the comment is posted (§17 default). If the token is read-only, AC-N3.6 applies. **Given** a PR opened by `dependabot[bot]`, **then** it is treated as read-only whatever the workflow grants: no comment API write is attempted, and the job summary and SARIF still report the finding (known v1 limit, SCOPE.md, D-PM-22, SC-2.42).

### R: Release deliverables required by §6 and §13 (owned by other roles; PM confirms at release)

- **AC-R.1** The repository root contains a LICENSE file whose text is Apache License 2.0.
- **AC-R.2** CONTRIBUTING.md requires DCO sign-off. A CI check fails any PR whose commits lack a `Signed-off-by:` line. No CLA is requested.
- **AC-R.3** `.github/ISSUE_TEMPLATE/` contains a bug report template, a dedicated false-positive template, and a new-checker-request template.
- **AC-R.4** At launch, at least 5 open issues carry the label "good first issue".
- **AC-R.5** (manual checklist, verified by PM and QA at release; marked manual in TRACEABILITY.md) The README includes:
  - a "What it does not do / known limits" section, including the package-manager checker limit (AC-F3.9)
  - a "How this compares" section that uses only claims recorded in DECISIONS.md D-PM-02
  - a Security section that links SECURITY.md
- **AC-R.6** (manual checklist, verified by PM and QA at release; marked manual in TRACEABILITY.md) Docs include one page per checker (what it detects, limits, how to silence it), a quickstart, how-to guides, a full reference, a "how it works" page and troubleshooting. The full reference documents every user-visible item whose exact form the spec leaves to INTERFACES.md: the money-name list (AC-F3.5), the comment-identification line (AC-F6.7), the inline ignore marker (AC-F9.10) and the comment-body option (AC-N4.1) (SC-2.37).
- **AC-R.7** With network logging enabled, no run sends any data to any host other than per AC-N3.2. The docs state "no telemetry".
- **AC-R.8** SECURITY.md, CODE_OF_CONDUCT.md, CHANGELOG.md and THREAT-MODEL.md exist in the repository.
- **AC-R.9** `v0.1.0` is tagged. The CLI is installable from PyPI as `conventiondrift==0.1.0`, unless parked per brief §15 with a STATUS.md note. A Marketplace listing (name, description, icon, color) exists, unless parked per §15. If PyPI is parked, the GitHub release for the tag carries the wheel, sdist and `SHA256SUMS`, and the README installs the CLI only from that hash-checked release URL, never with a plain `pip install conventiondrift` (SC-2.49).

## 6. Non-functional requirements (summary)

The criteria are in §5 (N1–N5). The numbers below are copied from the brief and must not change.

| Area | Requirement | AC |
|---|---|---|
| Accuracy | Stale precision ≥95% on the evaluation set (≥30 real repos + synthetic fixtures); Stale recall ≥70% on synthetic fixtures; published with method | AC-N1.1–N1.5 |
| Performance | <60 s on a 10,000-file repo; <15 s on a 500-file repo; benchmarks in CI; >20% slowdown fails the build | AC-N2.1–N2.3 |
| Security | See §9 | AC-N3.1–N3.12 |
| Reliability | Deterministic; internal errors reported and exit 3 under every `fail-on`, including `none` (CON-78; the Action always does, the CLI does by default, and a CLI run with `fail-on: none` can restore exit 0 with `--allow-internal-errors`); findings never fail the PR with `fail-on: none` | AC-N4.1–N4.2 |
| Compatibility | See §6.1 | AC-N5.1–N5.2 |

### 6.1 Supported platforms

**Action** (GitHub-hosted Linux runners, x64; checked 2026-11-12 against https://github.com/actions/runner-images):

| Runner label | Image |
|---|---|
| `ubuntu-latest` | Ubuntu 24.04 on 2026-11-12 |
| `ubuntu-24.04` | Ubuntu 24.04 |
| `ubuntu-26.04` | Ubuntu 26.04 |
| `ubuntu-22.04` | Ubuntu 22.04 |

These are not supported in v1: arm64 Linux runners, `ubuntu-slim`, self-hosted runners, and macOS or Windows runners for the Action (see ROADMAP.md).

**Command-line tool:**

| OS | Version tested in CI |
|---|---|
| Linux | Ubuntu 24.04 x64 (`ubuntu-latest`) |
| macOS | macOS 26 arm64 (`macos-latest` on 2026-11-12) |
| Windows | Windows Server 2025 x64 (`windows-latest` on 2026-11-12) |

**Note:** which Python the Action itself uses on the runner is a design matter (FEASIBILITY.md F-5). It does not change the CLI support list below.

**Python:** every version officially supported per https://devguide.python.org/versions/ **at release time**. As of 2026-11-12 that list is **3.11, 3.12, 3.13, 3.14, 3.15**. The list is re-confirmed on the release date: versions past end of life are dropped and new releases added, and the change is logged in SPEC-CHANGES.md (D-PM-07 C-6).

## 7. Action interface (exactly as brief §7.9)

| Input | Default | Meaning |
|---|---|---|
| `fail-on` | `none` | See F7 (`none` / `new-stale` / `any-stale`) |
| `paths` | auto-detect | Instruction files to check |
| `exclude` | sensible defaults (minimum set: AC-F3.11) | Folders and patterns to ignore |
| `comment` | `true` | Post the PR comment |
| `sarif` | `true` | Write the SARIF file |
| `history-days` | `90` | Recent window |
| `config` | `.conventiondrift.yml` | Path to the config file |

**Outputs:** `stale-count`, `new-stale-count`, `report-path`, `sarif-path`.

**Config file** (`.conventiondrift.yml`): thresholds, excludes, enabled checkers, per-rule ignores. A rule can also be ignored with an inline marker in the instruction file. The exact key names and marker syntax go in INTERFACES.md (Architect).

**CLI:** it must offer local runs equivalent to the Action, without posting:
- a full scan of the working tree
- a comparison between two named git revisions
- the `--format json` and `--format sarif` options
- the `suggest-precedence` command
- `fail-on` behavior signalled through the exit status (zero when the fail condition is not met)

The exact flags and exit codes go in INTERFACES.md.

## 8. Traceability (requirement → acceptance criteria)

| Req ID | Requirement (brief) | AC IDs |
|---|---|---|
| REQ-7.1.1 | Detect the listed instruction files anywhere | AC-F1.1 |
| REQ-7.1.2 | Subfolder file applies only to code under that folder | AC-F1.2, AC-E.5 |
| REQ-7.1.3 | Root file applies to whole repository | AC-F1.3 |
| REQ-7.1.4 | No instruction file: success, summary says so, no comment | AC-F1.4, AC-E.1 |
| REQ-7.2.1 | Deterministic pattern matching; no AI, no network, no API keys | AC-F2.1, AC-F2.2 |
| REQ-7.2.2 | Recognize rule shapes across bullets and sentences | AC-F2.3, AC-F2.4 |
| REQ-7.2.3 | Map each rule to one checker | AC-F2.5, AC-F2.6 |
| REQ-7.2.4 | Unmappable → not verifiable, summary only, never guess | AC-F2.7, AC-F4.8 |
| REQ-7.2.5 | Record file and line of every rule | AC-F2.8 |
| REQ-7.3.1 | Checkers count following vs contradicting sites | AC-F3.1 |
| REQ-7.3.2 | Checker 1 Logging | AC-F3.2 |
| REQ-7.3.3 | Checker 2 HTTP client | AC-F3.3 |
| REQ-7.3.4 | Checker 3 Test framework | AC-F3.4 |
| REQ-7.3.5 | Checker 4 Money type | AC-F3.5 |
| REQ-7.3.6 | Checker 5 String formatting | AC-F3.6 |
| REQ-7.3.7 | Checker 6 Exception handling | AC-F3.7 |
| REQ-7.3.8 | Checker 7 Type hints | AC-F3.8 |
| REQ-7.3.9 | Checker 8 Package manager | AC-F3.9 |
| REQ-7.3.10 | Parse only; never import, run, or evaluate repo code | AC-F3.10, AC-N3.1 |
| REQ-7.3.11 | Default skip: venvs, vendored, generated, build output, migrations | AC-F3.11 |
| REQ-7.3.12 | Logging checker ignores print() in CLI scripts/tests by default | AC-F3.12 |
| REQ-7.3.13 | Unparseable files skipped, listed, never crash | AC-F3.13, AC-E.14 |
| REQ-7.3.14 | Money checker experimental, off by default | AC-F3.14 |
| REQ-7.4.1 | Adherence overall and in recent window (default 90 days) | AC-F4.1, AC-F4.2, AC-F4.13, AC-F4.14, AC-F4.15 |
| REQ-7.4.2 | Holds definition | AC-F4.3 |
| REQ-7.4.3 | Stale definition | AC-F4.4 |
| REQ-7.4.4 | Migrating definition | AC-F4.5 |
| REQ-7.4.5 | Contested definition | AC-F4.6 |
| REQ-7.4.6 | Insufficient data (<5 sites) | AC-F4.7, AC-E.19 |
| REQ-7.4.7 | Not verifiable definition | AC-F4.8 |
| REQ-7.4.8 | Thresholds and window configurable | AC-F4.10, AC-F9.6 |
| REQ-7.4.9 | Only Stale warns; Migrating/Contested summary only | AC-F4.9, AC-N1.5 |
| REQ-7.4.10 | Shallow clone: overall only, `fetch-depth: 0` hint, never fail | AC-F4.11, AC-F4.12, AC-E.7 |
| REQ-7.5.1 | Compare base vs head; report only what PR changed | AC-F5.4 |
| REQ-7.5.2 | Case 1: PR makes a rule stale | AC-F5.1 |
| REQ-7.5.3 | Case 2: PR adds/edits a contradicted rule | AC-F5.2, AC-E.11 |
| REQ-7.5.4 | Case 3: PR fixes a stale rule (confirmation) | AC-F5.3, AC-E.10 |
| REQ-7.5.5 | Pre-existing stale: not in comment, count in summary | AC-F5.6 |
| REQ-7.5.6 | Nothing changed → post nothing | AC-F5.5 |
| REQ-7.5.7 | Earlier comment, nothing left → update to resolved | AC-F5.7 |
| REQ-7.6.1 | Exactly one comment, updated in place | AC-F6.1, AC-F6.2, AC-E.22 |
| REQ-7.6.2 | Finding content fields incl. suggested diff | AC-F6.3, AC-F6.4 |
| REQ-7.6.3 | Ends with one-line count and pointer | AC-F6.5 |
| REQ-7.6.4 | Tone: factual, no blame, doesn't decide who's right | AC-F6.6 |
| REQ-7.6.5 | Target format | AC-F6.7 |
| REQ-7.6.6 | Inline annotation on exact instruction-file line | AC-F6.8, AC-F6.13 |
| REQ-7.6.7 | Job summary full report | AC-F6.9 |
| REQ-7.6.8 | SARIF 2.1.0 valid and uploadable | AC-F6.10, AC-F6.11 |
| REQ-7.6.9 | CLI readable report; `--format json`, `--format sarif` | AC-F6.12 |
| REQ-7.7.1 | `fail-on: none` default, never fails on findings; an internal error exits 3 (CON-78; the Action always does, the CLI does by default, and a CLI run can restore exit 0 with `--allow-internal-errors`) | AC-F7.1, AC-F7.4 |
| REQ-7.7.2 | `fail-on: new-stale` | AC-F7.2, AC-F9.15 |
| REQ-7.7.3 | `fail-on: any-stale` | AC-F7.3 |
| REQ-7.8.1 | `suggest-precedence` prints sentence, attribution, placement | AC-F8.1 |
| REQ-7.8.2 | Prints only, never edits files | AC-F8.2 |
| REQ-7.9.1 | Input `fail-on` | AC-F9.1 |
| REQ-7.9.2 | Input `paths` | AC-F9.2 |
| REQ-7.9.3 | Input `exclude` | AC-F9.3 |
| REQ-7.9.4 | Input `comment` | AC-F9.4 |
| REQ-7.9.5 | Input `sarif` | AC-F9.5 |
| REQ-7.9.6 | Input `history-days` | AC-F9.6 |
| REQ-7.9.7 | Input `config` | AC-F9.7 |
| REQ-7.9.8 | Outputs `stale-count`, `new-stale-count`, `report-path`, `sarif-path` | AC-F9.8 |
| REQ-7.9.9 | Config file: thresholds, excludes, enabled checkers, per-rule ignores | AC-F9.9, AC-F9.11, AC-F9.12, AC-F9.14 |
| REQ-7.9.10 | Inline ignore comment in instruction file | AC-F9.10, AC-F9.13 |
| REQ-7.10.1 | One workflow file and it works | AC-F10.1, AC-F10.2 |
| REQ-8.1.1 | Evaluation set: ≥30 real repos + synthetic fixtures for every checker and verdict | AC-N1.1 |
| REQ-8.1.2 | Stale precision ≥95%; lower blocks release | AC-N1.2 |
| REQ-8.1.3 | Stale recall ≥70% on synthetic fixtures | AC-N1.3 |
| REQ-8.1.4 | Publish numbers and method | AC-N1.4 |
| REQ-8.1.5 | Prefer silence over a doubtful warning | AC-N1.5, AC-F2.6 |
| REQ-8.2.1 | <60 s on 10,000-file repo | AC-N2.1, AC-E.12 |
| REQ-8.2.2 | <15 s on 500-file repo | AC-N2.2 |
| REQ-8.2.3 | Benchmarks in CI; >20% slowdown fails build | AC-N2.3 |
| REQ-8.3.1 | Never execute, import, or evaluate repo code | AC-N3.1, AC-F3.10 |
| REQ-8.3.2 | No network calls other than GitHub API | AC-N3.2, AC-F2.1, AC-R.7 |
| REQ-8.3.3 | No secrets or API keys required | AC-N3.3 |
| REQ-8.3.4 | Minimum workflow permissions as 7.10 | AC-N3.4 |
| REQ-8.3.5 | Never use `pull_request_target` | AC-N3.5 |
| REQ-8.3.6 | Fork PRs: read-only token, skip comment, keep annotations + summary, never fail | AC-N3.6, AC-E.6 |
| REQ-8.3.7 | Enforce file-size limits | AC-N3.7 |
| REQ-8.3.8 | Reject path traversal | AC-N3.8 |
| REQ-8.3.9 | Handle symlinks safely | AC-N3.9 |
| REQ-8.3.10 | Escape rule text (no Markdown, HTML, mentions) | AC-N3.10, AC-E.17, AC-N3.13, AC-N3.14 |
| REQ-8.3.11 | Dependencies pinned; third-party actions pinned to SHAs | AC-N3.11 |
| REQ-8.3.12 | Signed releases with build provenance | AC-N3.12 |
| REQ-8.4.1 | Same input → same output | AC-N4.1, AC-F2.2 |
| REQ-8.4.2 | Internal error reported and exits 3 under every `fail-on`, including `none` (CON-78; the Action always does, the CLI does by default, and a CLI run with `fail-on: none` can restore exit 0 with `--allow-internal-errors`); findings never fail the PR with `fail-on: none` | AC-N4.2, AC-F7.4, AC-N3.15 |
| REQ-8.5.1 | Action runs on GitHub-hosted Linux runners | AC-N5.1 |
| REQ-8.5.2 | CLI on supported Python versions, Linux/macOS/Windows | AC-N5.2 |
| REQ-9.1 | No instruction file | AC-E.1 |
| REQ-9.2 | Instruction file with no recognizable rules | AC-E.2 |
| REQ-9.3 | Conflicting rules across files (summary, no warning) | AC-E.3, AC-E.4 |
| REQ-9.4 | Nested instruction files in a monorepo | AC-E.5 |
| REQ-9.5 | PR from a fork | AC-E.6 |
| REQ-9.6 | Shallow clone | AC-E.7 |
| REQ-9.7 | PR that only renames or moves files | AC-E.8, AC-E.9 |
| REQ-9.8 | PR that deletes the instruction file | AC-E.10 |
| REQ-9.9 | PR that touches only the instruction file | AC-E.11 |
| REQ-9.10 | Very large PR (thousands of files) | AC-E.12, AC-E.13, AC-F6.13 |
| REQ-9.11 | Python files with syntax errors | AC-E.14 |
| REQ-9.12 | Non-UTF-8 and binary files | AC-E.15, AC-E.16 |
| REQ-9.13 | Rule text with Markdown, HTML, `@mentions` | AC-E.17 |
| REQ-9.14 | Repository with no Python code | AC-E.18 |
| REQ-9.15 | Rule with too few sites | AC-E.19 |
| REQ-9.16 | Rule stated twice, or both ways in one file | AC-E.20, AC-E.21 |
| REQ-9.17 | Re-run on same commit (no duplicate comment) | AC-E.22 |
| REQ-9.18 | Draft PRs and PRs from bots | AC-E.23, AC-E.24 |
| REQ-6.R | §6/§13 release deliverables (docs, security policy, signed release, Marketplace, license, DCO, templates, no telemetry) | AC-R.1, AC-R.2, AC-R.3, AC-R.4, AC-R.5, AC-R.6, AC-R.7, AC-R.8, AC-R.9 |

**Draft criteria (brief §10) → IDs:**
- #1 → AC-F5.1
- #2 → AC-F6.2
- #3 → AC-F5.5
- #4 → AC-F5.2
- #5 → AC-F5.3
- #6 → AC-N3.6
- #7 → AC-F4.11
- #8 → AC-F7.1 + AC-F7.2
- #9 → AC-F6.10
- #10 → AC-E.19
- #11 → AC-E.14
- #12 → AC-N3.10
- #13 → AC-N3.1
- #14 → AC-N1.2
- #15 → AC-N2.1
- #16 → AC-F10.2

## 9. Security requirements

### 9.1 Requirements

These are restated from brief §8.3 and are fixed; the criteria are AC-N3.1–N3.12.
- Never execute, import or evaluate repository code.
- No network calls other than the GitHub API needed for the comment, annotations and SARIF upload.
- No secrets or API keys.
- Minimum permissions (Appendix A).
- Never `pull_request_target`.
- Fork PRs are read-only: skip the comment, keep the annotations and summary, and never fail because of it.
- All input is hostile:
  - enforce size limits on every file read (instruction, `.py`, manifest, lockfile, config)
  - reject path traversal, including in the `config` input
  - never follow file or folder symlinks
  - escape rule text and file paths everywhere they are shown
  - never let rule text, file names or event data inject workflow commands, step outputs or expressions
- Gating policy is read from base when `fail-on` is not `none`.
- No test-only fault-injection mechanism is present or triggerable in released artifacts.
- Pinned dependencies and SHA-pinned third-party actions.
- Signed releases with build provenance.
- No telemetry (§13).

### 9.2 Inventory for the Security Reviewer (THREAT-MODEL.md input)

**Inputs read**. All are untrusted, and on fork PRs they are attacker-controlled:
1. Instruction files at base and head (every pattern in AC-F1.1, plus any `paths` input).
2. Python source files (`.py`) at base and head, within scope.
3. Package manifests and lockfiles: `pyproject.toml`, `requirements*.txt`, `poetry.lock`, `uv.lock`, `pdm.lock`, and `setup.py`/`setup.cfg` as text only.
4. Packaging metadata that declares console-script entry points (logging checker, AC-F3.12).
5. The config file (`.conventiondrift.yml` or the `config` input), read from the PR head when `fail-on` is `none`, and from the base commit otherwise (D-PM-12).
6. Action inputs (`fail-on`, `paths`, `exclude`, `comment`, `sarif`, `history-days`, `config`).
7. Git metadata: commit graph, committer dates (attacker-controlled), changes and renames between base and head, and which commit last added or changed each line in the recent window.
8. The GitHub event payload: PR number, base and head SHA, head repository (fork detection), draft flag, author, event name.
9. Runner environment variables provided by GitHub Actions, such as the paths for the step summary, outputs and workspace.
10. Existing PR comments (to find and update the sticky comment). Comment bodies written by other users are untrusted.
11. **File and folder names and paths** anywhere in the repository at base and head, including names of instruction files, `.py` files, symlinks and folders. They are attacker-controlled on fork PRs and are escaped everywhere they are shown (AC-N3.10, AC-N3.13).
12. PR title, branch names and author login from the event payload. They are attacker-controlled and are never treated as code (AC-N3.14).

**Tokens held:** only the workflow's `GITHUB_TOKEN`, with `contents: read`, `pull-requests: write` and `security-events: write`. It is read-only on fork PRs. There are no other secrets, no PATs and no API keys.

**Network calls** (GitHub API only):
1. List the PR's comments.
2. Create the comment.
3. Update the comment.
4. Upload SARIF to code scanning (when enabled and permitted).
5. Possibly read PR metadata or files, if the design needs it.

Annotations and the job summary are written through the runner, not the network. Open question for the Security Reviewer and Architect: any setup-time fetch of the tool's own pinned artifacts (D-PM-06 #1).

**Outputs written:** the PR comment, annotations, the job summary, the SARIF file, the JSON report file, step outputs, and stdout/stderr.

**Dependencies:** not chosen here; that is the Architect's call. Every new dependency goes to the Security Reviewer per SECURITY-RULES.md.

## 10. Edge cases

The full list from brief §9, each with its criteria, is in §5 under "E" and in the traceability table (REQ-9.1…9.18).

## 11. Out of scope for v1

See SCOPE.md (won't-have) and ROADMAP.md.

## 12. Notes for the Architect

Brief §11 contains **suggestions, not requirements**, for language, analysis approach, Action packaging, internal checker interface, the before/after method, and sticky-comment identification. Please read it there and decide with ADRs. Nothing in this spec requires any of them.

The spec does require two things from the design:
- third-party checker plugins must be possible later (ROADMAP)
- the behaviors above, including D-PM-05 and D-PM-06 in DECISIONS.md

Please confirm buildability of the must-have scope, in particular:
- AC-N2.1 (60 s on 10,000 files, including setup)
- AC-F4.2 (deterministic window)
- the D-PM-07 C-4 package-manager site count (ruled in D-PM-10: no per-checker minimum in v1)

## Appendix A: Target workflow (brief §7.10, final name)

```yaml
name: conventiondrift
on: pull_request
permissions:
  contents: read
  pull-requests: write
  security-events: write
jobs:
  conventiondrift:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: OWNER/conventiondrift@v1
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
```

Note: the `env` entry passes GitHub's automatic `GITHUB_TOKEN` to the Action step; it is not a repository or organization secret and needs no setup. In the project's **own** workflows, `actions/checkout` must be SHA-pinned (AC-N3.11). This user-facing example keeps the brief's form, and the README may show a SHA-pinned variant.
