# PERFORMANCE.md: CON-59 / T-034 benchmark evidence

**Scope:** DESIGN §5 per-stage budgets and 125% tolerance in `tests/bench/benchlib.py`, and the
60 s (B10k / AC-E.12) and 15 s (B500) hard limits. Thresholds and budgets are unchanged.
**Seed / generator:** `20261112`; `tools/gen_bench_repo.py` at the commit under test.
**Stages:** startup, discover, head-analyze, base-analyze, history, report (I-12).

## Method

- CLI benchmark command: `conventiondrift check --repo <seeded repo> --base main --head <ref>
  --format json --output <report.json> --stats-out <stats.json>` (same command as
  `tests/bench/benchlib.py::run_check`), with `PYTHONSAFEPATH=1`, no `GITHUB_*`/`GIT_*`
  environment, and `stdout` discarded because the pretty-printed JSON report is about 2 GB on
  B10k and is never used for timing assertions. `load_report=False` keeps the parent process from
  parsing that file when only stats/wall are checked (`test_ac_e_12_large_pr_expected_findings`
  keeps the default parsed report).
- Local runner: Apple M1 Max, 10 CPUs, macOS 15.6, Python 3.11.7, Git 2.46.0. **Caveat:** the
  local host was shared with other agents during these measurements (load average was often
  25-36), so absolute local numbers are noisy; before/after pairs were taken on the same host
  under the same load pattern.
- Hosted runner: GitHub `ubuntu-latest` / `ubuntu-24.04`, seed `20261112`, Action ref base
  `c82938f`; evidence supplied by the DevOps Engineer (runs named below). Hosted post-tuning
  confirmation is pending the CON-59 branch head.

## Hosted baseline before tuning (base `c82938f`)

| Case | Run | Wall | Startup | Discover | Head-analyze | Base-analyze | History | Report | Result |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| B10k sequential | `49975055431` | **84.821 s** | 0.008 | 3.527 | 0.382 | **35.310** | 1.987 | 0.030 | Wall >60 s and base-analyze >6.25 s fail |
| B10k parallel 5 jobs | `49974053031` | 99.598-135.269 s | — | — | — | — | — | — | Every run >60 s (host contention) |
| B500 5 jobs | `49973883214` | 5.789-10.272 s (median 7.704) | — | — | — | **1.961-3.666 s** | — | — | Wall <15 s passes; base-analyze >1.25 s fails |
| AC-E.12 large PR | `49975777690` | **153.778 s** | 0.011 | 5.321 | **26.108** | **55.353** | 3.473 | 0.024 | Wall >60 s, head >31.25 s and base >6.25 s fail; findings correct |

The hosted Action wall also included 43-64 s outside the six stages (verdict/compare object
construction and process teardown); this is visible in the wall minus stage sum.

## Local baseline before tuning (base branch `c82938f`)

| Case | Runs | Wall | Startup | Discover | Head-analyze | Base-analyze | History | Report |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| B10k `bench-pr` (pytest harness) | 5 | 84.479 s median (73.31-130.385) | 0.060 | 3.978 | 0.372 | **21.072** | 2.582 | **21.629** |
| B500 `bench-pr` (direct CLI, DEVNULL stdout) | 5 | 4.601 s median | 0.077 | 0.266 | 0.038 | **1.652** | 0.272 | 0.776 |
| B10k `bench-pr-5000` (1 run, loaded host) | 1 | not captured | 0.113 | 9.188 | 18.446 | **49.247** | 5.205 | **32.758** |

Baseline violations (>125% of budget): B10k base-analyze (21.072 vs 6.25), B10k report
(21.629/32.758 vs 3.75); B500 base-analyze (1.652 vs 1.25); E.12 base-analyze and report, and
local E.12 wall >60. Baseline B10k also exceeded the 60 s hard limit (median 84.479 s).

## Changes in CON-59

- **Analysis stage split:** compare runs now parse the full head tree under `head-analyze`
  (25 s budget) and only changed base files under `base-analyze` (5 s budget), deriving the
  base analysis with the existing `incremental_base` merge. Previously the full base tree was
  parsed under `base-analyze` and only changed head files under `head-analyze`.
- **Blob cache:** a per-run cache of small blobs by object id avoids reading every unchanged
  file through `git cat-file --batch` twice during base and head discovery; size limits are
  enforced for every caller.
- **AST walker:** inline handler dispatch, leaf-node child skipping, and direct child-field
  iteration keep the same one-parse/one-walk contract and node counts while cutting walk CPU
  (microbench on 80 B500 files: 0.545 s -> 0.383 s CPU, 280,620 nodes unchanged).
- **Verdicts / side results:** `Analysis.sites` flattens already-sorted per-file tuples without
  re-hashing/sorting; `side_result` counts in one pass with a precomputed follows map, cached
  recent-line lookup, and no second sort for sorted input; identical checker/match/scope rules
  share one immutable `SideResult`; the `SideResult.sites` sorted check is inline.
- **JSON report streaming:** 1 MiB chunks, binary stdout buffer writes, an exact fast path for
  `TrustedSiteResults` built by `side_result`, cached serialized chunks for duplicated sides,
  and unchanged defensive formatting for hand-built `SideResult` rows (all byte-identity tests
  compare against `render_json`).
- **Benchmark harness:** `run_check` discards the huge JSON stdout instead of capturing it as a
  Python string, and accepts `load_report=False` so timing assertions do not parse the ~2 GB
  report. `tests/spec/test_edge_cases.py` (E.12 findings) keeps the parsed report. Budgets and limits unchanged.

## Local before/after (same host, loaded)

| Case | Version | Wall | Startup | Discover | Head-analyze | Base-analyze | History | Report |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| B10k `bench-pr` | before | 84.479 s median | 0.060 | 3.978 | 0.372 | 21.072 | 2.582 | 21.629 |
| B10k `bench-pr` | after (1 run) | **40.091 s** | 0.053 | 2.441 | 15.679 | 0.326 | 2.348 | **3.154** |
| B10k `bench-pr-5000` | after (1 run) | 62.951 s | 0.050 | 3.011 | 20.419 | **12.000** | 3.035 | 4.075 |
| B500 `bench-pr` | before | 4.601 s median | 0.077 | 0.266 | 0.038 | 1.652 | 0.272 | 0.776 |
| B500 `bench-pr` | after (3 runs, median) | **2.949 s** | 0.061 | 0.252 | 1.250 | 0.033 | 0.321 | 0.191 |

Local after status: B10k and B500 stages are within budget/tolerance in these runs, and B10k
wall is under the 60 s hard limit. **Known residual on the loaded local host:** E.12
`base-analyze` was 12.0 s vs the 6.25 s tolerance, `report` 4.075 s vs 3.75 s, and wall
62.951 s vs 60 s; the host load was ~36 during that single run. These E.12 numbers are not yet
confirmed on a dedicated GitHub runner; the hosted rerun against the CON-59 head is the
remaining gate, and E.12 base-analyze is not claimed passing until that evidence exists.
