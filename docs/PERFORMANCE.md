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
  local host is shared with other agents (load varied from ~5 to ~36 across runs), so absolute
  local numbers are noisy; before/after pairs were taken on the same host and the latest
  retune run is labelled with its load average (~14).
- Hosted runner: GitHub `ubuntu-latest` jobs (job logs report image ubuntu-26.04), seed
  `20261112`, evidence supplied by the DevOps Engineer. Hosted confirmation is **not green**:
  B10k and E.12 failures on the recorded heads are listed below; the latest measured head
  `d35b31f` failed B10k wall/head-analyze on slow-host jobs, and E.12 on `d35b31f` was held.

## Hosted baseline before tuning (base `c82938f`)

| Case | Run | Wall | Startup | Discover | Head-analyze | Base-analyze | History | Report | Result |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| B10k sequential | `49975055431` | **84.821 s** | 0.008 | 3.527 | 0.382 | **35.310** | 1.987 | 0.030 | Wall >60 s and base-analyze >6.25 s fail |
| B10k parallel 5 jobs | `49974053031` | 99.598-135.269 s | — | — | — | — | — | — | Every run >60 s (host contention) |
| B500 5 jobs | `49973883214` | 5.789-10.272 s (median 7.704) | — | — | — | **1.961-3.666 s** | — | — | Wall <15 s passes; base-analyze >1.25 s fails |
| AC-E.12 large PR | `49975777690` | **153.778 s** | 0.011 | 5.321 | **26.108** | **55.353** | 3.473 | 0.024 | Wall >60 s, head >31.25 s and base >6.25 s fail; findings correct |

The hosted Action wall also included 43-64 s outside the six stages (verdict/compare object
construction and process teardown); this is visible in the wall minus stage sum.

## Hosted diagnostic after first tuning attempt (head `c7db2a42`)

| Case | Runs | Result |
|---|---|---|
| B10k sequential | `49978192417` job 1 | Wall **82.920 s** (still >60 s); stages: startup 0.011, discover 3.221, head-analyze **43.426**, base-analyze 0.566, history 2.506, report 0.040; text-run stage sum 49.770 s, leaving ~33 s outside recorded stages. `workers=4`, files_parsed 10050, ast_nodes 37300213. |
| B500 sequential, 5 fresh jobs | `49978778050` | All walls under 15 s (8.951, 8.636, 5.400, 7.564, 5.743 s; median 7.564 s); stages within B500 tolerance (head-analyze 1.765-2.445, base-analyze 0.034-0.062). Reports were invalid JSON from the trusted-chunk bug fixed below. |
| AC-E.12 | held | Not run against `c7db2a42`; held for the next tuned head. |

The diagnostic showed two separate costs: stage-labelled analysis work (now full head parsing
under `head-analyze`) and unlabelled verdict construction in the wall gap. The next head fixes
both the JSON chunk corruption and the hidden verdict cost.

## Hosted retune on `d6848fe` (run `49981502196`, B10k 5 fresh jobs)

| Job | Wall | Startup | Discover | Head-analyze | Base-analyze | History | Report (text) | Result |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | **63.457 s** | 0.010 | 3.163 | **39.788** | 0.511 | 2.042 | 0.183 | Wall >60 s and head >31.25 s fail |
| 2 | 54.449 s | 0.009 | 2.446 | **32.087** | 0.354 | 1.780 | 0.182 | Head >31.25 s fails |
| 3 | 53.293 s | 0.007 | 3.194 | **31.557** | 0.393 | 1.668 | 0.170 | Head >31.25 s fails |
| 4 | 54.296 s | 0.008 | 3.235 | **32.546** | 0.409 | 1.711 | 0.171 | Head >31.25 s fails |
| 5 | **67.775 s** | 0.010 | 3.204 | **43.218** | 1.824 | 2.133 | 0.202 | Wall >60 s and head >31.25 s fail |

The `d6848fe` JSON reports parse cleanly (chunk corruption fixed), and B500 on `d6848fe` had
5/5 walls under 15 s (4.995, 6.802, 4.732, 5.482, 6.490 s) with all stages under tolerance
(head-analyze 1.917-3.022 s, base-analyze 0.037-0.060 s). The B10k gap between Action wall and
text-run stage sum is ~16-18 s, dominated by streaming/writing the ~1.9 GB `report.json`
artifact on the hosted runner.

**E.12 on `d6848fe` (run `49983357844`) also failed, 5/5 walls >60 s:** walls 104.739, 101.201,
91.539, 85.881, 103.578 s (median 101.201 s); per-run stages (startup/discover/head-analyze/
base-analyze/history/report): run 1 0.011/5.390/**53.317**/**28.753**/3.205/0.028; run 2
0.010/5.143/**46.452**/**23.710**/5.594/0.027; run 3 0.009/3.925/**41.766**/**20.884**/2.898/0.025;
run 4 0.010/3.843/**39.138**/**20.242**/4.888/0.022; run 5
0.011/5.475/**54.589**/**29.411**/3.168/0.028. All five reports were valid JSON with the expected
finding `("AGENTS.md:6", "made-stale-by-code")`; `workers=4`, files_parsed=15000,
ast_nodes=55,374,637. The wall gaps were ~10.9-22.0 s. This failed run is recorded honestly:
T-034 is **not** performance-green.

## Hosted retune on `d35b31f` (B10k run `49985908010`, B500 run `49987535146`)

B10k 5 fresh sequential `ubuntu-latest` jobs, Action ref `d35b31f`, workers=4, files_parsed
10050, ast_nodes 37300213, all reports valid JSON with the expected findings:

| Job | Wall | Startup | Discover | Head-analyze | Base-analyze | History | Report (text) | Result |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | **63.275 s** | 0.012 | 4.233 | **43.988** | 0.503 | 2.156 | 0.182 | Wall >60 s and head >31.25 s fail |
| 2 | 47.007 s | 0.008 | 3.195 | 24.695 | 0.340 | 1.739 | 0.183 | Pass |
| 3 | 49.026 s | 0.009 | 3.238 | 24.905 | 0.362 | 1.792 | 0.195 | Pass |
| 4 | 56.433 s | 0.010 | 3.190 | **32.112** | 0.418 | 2.202 | 0.197 | Head >31.25 s fails |
| 5 | **68.290 s** | 0.010 | 4.078 | **46.250** | 0.558 | 2.299 | 0.239 | Wall >60 s and head >31.25 s fail |

The slow-run host variance (head 24.7-46.3 s, wall 47.0-68.3 s; wall gap 12.2-18.5 s) still
breaks AC-N2.1 on 2/5 walls and 3/5 head-analyze budgets. B500 on `d35b31f` passed 5/5 walls
under 15 s (5.164, 6.716, 6.612, 6.986, 5.914 s; median 6.612 s) with all stages inside
tolerance (head-analyze 1.444-2.701 s, base-analyze 0.048-0.084 s) and valid reports/findings.
**E.12 on `d35b31f` was not run** (held after the B10k failure), so hosted E.12 remains
unmeasured on the retuned analysis.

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
  When a head policy/marker change narrows the discovered Python scope (for example deleting
  `AGENTS.md` leaves no head instruction scope), the deferred path now also analyses every
  base file missing from the head discovery, matching the eager base analysis (AC-E.10).
- **Blob cache:** a per-run cache of small blobs by object id avoids reading every unchanged
  file through `git cat-file --batch` twice during base and head discovery; size limits are
  enforced for every caller.
- **AST walker:** inline handler dispatch and validation, cached handler/field info, direct
  child pushing, a no-handler `Name` subtree shortcut, and leaf-node accounting keep the same
  one-parse/one-walk contract and node counts. Built-in checker handlers return small tuples
  instead of allocating generator objects on every node, and cyclic GC is paused (and restored)
  around analysis batches and the parent merge of acyclic Site rows; these were the largest
  hosted retune gains.
- **Verdicts / side results:** `Analysis.sites` flattens already-sorted per-file tuples without
  re-hashing/sorting; `side_result` counts with `Counter`, derives recent counts by binary
  search over sorted sites, and returns a compact lazy `CompactSiteResults` view instead of
  materialising millions of `SiteResult` objects. `compare` uses per-changed-file counts and
  suggestion option counts directly from the compact view; identical checker/match/scope rules
  share one immutable `SideResult`; `_site_lines` uses C-level `set(map(...))`. This removed the
  previously unlabelled ~16 s local / ~30 s hosted verdict cost from wall time.
- **JSON report streaming:** 1 MiB chunks, binary stdout buffer writes, validated fast paths
  for `TrustedSiteResults` and `CompactSiteResults` with correct comma/prefix handling across
  every 4096-row chunk boundary, cached serialized chunks for duplicated sides, and unchanged
  defensive formatting for hand-built `SideResult` rows (byte-identity tests compare against
  `render_json`). Serialization and disk writes now overlap through a bounded writer thread in
  `stream_json_chunks` to shorten the hosted wall gap. Regression tests cover 4096/4097/8193
  trusted rows and 4097 compact rows.
- **Benchmark harness:** `run_check` discards the huge JSON stdout instead of capturing it as a
  Python string, and accepts `load_report=False` so timing assertions do not parse the ~2 GB
  report. `tests/spec/test_edge_cases.py` (E.12 findings) keeps the parsed report. Budgets and
  limits unchanged.

## Local before/after (same host, shared load)

| Case | Version | Wall | Startup | Discover | Head-analyze | Base-analyze | History | Report |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| B10k `bench-pr` | before | 84.479 s median | 0.060 | 3.978 | 0.372 | 21.072 | 2.582 | 21.629 |
| B10k `bench-pr` | after first pass | 40.091 s | 0.053 | 2.441 | 15.679 | 0.326 | 2.348 | 3.154 |
| B10k `bench-pr` | **after compact verdicts** (1 run, load ~5-10) | **21.756 s** | 0.050 | 2.194 | 12.464 | 0.312 | 2.113 | 2.888 |
| B10k `bench-pr-5000` | after first pass | 62.951 s | 0.050 | 3.011 | 20.419 | **12.000** | 3.035 | 4.075 |
| B10k `bench-pr-5000` | **after compact verdicts** (1 run, load ~5) | **31.671 s** | 0.056 | 2.709 | 12.287 | **8.040** | 2.746 | 2.831 |
| B500 `bench-pr` | before | 4.601 s median | 0.077 | 0.266 | 0.038 | 1.652 | 0.272 | 0.776 |
| B500 `bench-pr` | after first pass | 2.949 s median | 0.061 | 0.252 | 1.250 | 0.033 | 0.321 | 0.191 |
| B500 `bench-pr` | **after compact verdicts** (3 runs, median) | **1.755 s** | 0.051 | 0.158 | 0.828 | 0.030 | 0.234 | 0.170 |
| B10k `bench-pr` | **after retune** (1 run, load ~14) | **19.688 s** | 0.056 | 2.426 | 6.779 | 1.390 | 3.758 | 2.827 |
| B500 `bench-pr` | **after retune** (3 runs, median) | **1.663 s** | 0.053 | 0.168 | 0.684 | 0.025 | 0.235 | 0.196 |
| B10k `bench-pr-5000` | **after retune** (1 run, load ~14) | **26.393 s** | 0.055 | 2.997 | 6.794 | 5.154 | 4.755 | 2.886 |

Local retune status: B10k, B500 and E.12 walls and all recorded stages are within
budgets/tolerance in these local runs under a shared load average of ~14 (E.12 `base-analyze`
5.154 s is within the 6.25 s tolerance; earlier local 8.040 s was on a different load). This
does **not** establish hosted acceptance: hosted `d35b31f` B10k failed wall/head-analyze on
3/5 slow jobs as recorded above, and hosted E.12 has not been measured on `d35b31f`. The
remaining gate is a hosted rerun on a new retuned commit; host variance (~1.8x in the workflow
notes) still threatens absolute stage and wall budgets.

## Correctness checks for the streaming/scope fixes

- `tests/spec/test_edge_cases.py::test_ac_e_12_large_pr_expected_findings` passes with the full
  ~1.95 GB report parsed as valid JSON and findings equal to the labeled expected set.
- `tests/spec/test_edge_cases.py::test_ac_e_10_delete_instruction_file` passes again; a unit
  regression in `tests/unit/test_pipeline_sides.py` checks deferred base sites equal eager base
  sites when the head has no instruction file.
- Trusted/compact JSON chunk boundary tests compare streamed bytes against `render_json` and
  parse them back with `json.loads`.
