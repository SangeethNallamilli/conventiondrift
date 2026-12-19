# PERFORMANCE.md: CON-59 / T-034 benchmark evidence

**Scope:** DESIGN §5 per-stage budgets and 125% tolerance in `tests/bench/benchlib.py`, and the
60 s (B10k / AC-E.12) and 15 s (B500) hard limits. Thresholds and budgets are unchanged.
**Seed / generator:** `20261112`; `tools/gen_bench_repo.py` at the commit under test.
**Stages:** startup, discover, head-analyze, base-analyze, history, report (I-12).

## Method

- CLI benchmark command: `conventiondrift check --repo <seeded repo> --base main --head <ref>
  --format json --output <report.json> --stats-out <stats.json>` (same command as
  `tests/bench/benchlib.py::run_check`), with `PYTHONSAFEPATH=1`, no `GITHUB_*`/`GIT_*`
  environment, and `stdout` discarded because the JSON report is large (about 99 MB on B10k
  in schema v3; 590 MB in schema v2; the v1 pretty-printed report was about 1.95 GB) and is
  never used for timing
  assertions. `load_report=False` keeps the parent process from parsing that file when only
  stats/wall are checked (`test_ac_e_12_large_pr_expected_findings` keeps the default parsed
  report).
- Local runner: Apple M1 Max, 10 CPUs, macOS 15.6, Python 3.11.7, Git 2.46.0. **Caveat:** the
  local host is shared with other agents (load varied from ~5 to ~36 across runs), so absolute
  local numbers are noisy; before/after pairs were taken on the same host and the latest
  retune run is labelled with its load average (~14).
- Hosted runner: GitHub `ubuntu-latest` jobs (job logs report image ubuntu-24.04), seed
  `20261112`, evidence supplied by the DevOps Engineer. Hosted performance gates are
  **green**: PR #263 exact head `0412be83` (merged as `355bb32d`; promoted to main
  `7438fa76`) passed all 14 bench tests on rerun `50257807816` attempt 2 (14 passed first
  time, 0 rerun, 0 skipped), including the AC-N2.3 regression gates against the five-run
  main baseline. Earlier Slice 1 (`689f479f`/`a3961868`) and Slice 2A
  (`9d016bad`/`4e362db4`) hosted runs failed B10k `report` and E12 `base-analyze`/`report`
  as listed below; the pure-Python analysis floor, earlier `bd1f071` evidence and native
  walker path are documented below.

## Hosted report write-floor format changes (schema v2 then v3)

- **Approved decision (2026-12-18):** the owner approved a product-side report format change
  with a spec update and byte-parity review, to bring the real hosted report stage inside its
  unchanged 3.75 s tolerance on B10k and AC-E.12. No budget, tolerance, 60 s / 15 s hard limit,
  125% rule, retry rule or benchmark command changed; no tmpfs, dropped `--output` or other
  write shortcut was used. v2 was implemented and hosted-benchmarked first; because hosted v2
  still missed the tolerance, the same approved format change was carried forward to schema v3
  (columnar, normalized sites), described below.

### Schema v2 hosted result (superseded)

- **Format:** `REPORT_SCHEMA` was `conventiondrift-report/2`, compact JSON with each side's
  `sites` as fixed-order six-element arrays `[col, file, follows, line, option, recent]`.
  Every field/value was preserved from v1; native and pure-Python writers emitted identical
  bytes. `tests/unit/test_render_json.py` and `test_render_native_report.py` covered it.
- **Exact-head hosted bench run `50240505531` on PR #263 head `47baf606` (base `211062e5`)
  completed FAILED:** 14 collected tests, 10 passed first time, 0 re-run, 0 skipped.
  - CI run `50240505675` on the same head succeeded (all jobs green).
  - **B10k `bench-pr`:** wall 40.564 / 41.538 / 41.471 / 40.767 / 42.189 s (median 41.471 s,
    under the 60 s hard limit), but `report` was **4.456 / 4.504 / 4.461 / 4.394 / 4.511 s**
    (all five over the unchanged 3.75 s tolerance = 125% of the 3 s budget).
  - **AC-E.12 `bench-pr-5000`:** wall 63.795 / 67.269 / 67.838 / 68.190 / 68.902 s (median
    67.838 s, all five over the 60 s hard limit), `base-analyze` 14.930 / 14.944 / 15.161 /
    15.204 / 15.524 s (over the 6.25 s tolerance; E.12 base-analyze is owned by the merged
    PR #264 `22c43059`, which the v3 branch is rebased onto), and `report` **4.576 / 4.652 /
    4.511 / 4.653 / 4.535 s** (all five over the 3.75 s tolerance).
  - **B500 `bench-pr` passed:** wall 2.420 / 2.378 / 2.414 / 2.457 / 2.473 s (median 2.420 s);
    `report` 0.214 / 0.197 / 0.216 / 0.215 / 0.216 s.
  - **AC-N2.3 regression gates** `b10k` and `b500` failed only because the main-branch baseline
    still had **0 usable successful main runs (needs 5)**; this is a missing-baseline failure,
    not a timing result. At the time of that v2 run the 5-run successful main baseline was still pending; it was later populated after promotion (see schema v3 hosted status above).
  - The 589.8 MB B10k v2 report took ~4.4-4.65 s hosted (~130-140 MB/s effective report-stage
    throughput), so the earlier ~2.3 s estimate was wrong and was not hosted evidence. Parsing
    the B500 v2 report showed ~52% of its bytes were repeated file strings and ~15% repeated
    option strings, which motivated v3.
- **Schema v2 local measurements (historical, superseded by v3; seeded `20261112` repos,
  macOS arm64 Python 3.11.18, shared host including Slice 2B native parsing; directional, not
  hosted evidence; 3 identical runs each):**

  | Case | v1 report bytes | v2 report bytes | v2 local report stage (median of 3) | v2 local wall (median of 3) | v2 SHA-256 (3/3 identical) |
  |---|---:|---:|---:|---:|---|
  | B10k `bench-pr` | 1,954,053,175 | 589,762,196 | 1.262 s (1.305 / 1.220 / 1.262) | 19.080 s | `9e8077397aa62e1e3a166aec5700ab4155ec392e20d7f907e42ade4897f0b04b` |
  | B10k `bench-pr-5000` (AC-E.12) | not re-measured in this change | 590,160,351 | 1.210 s (1.210 / 1.235 / 1.182) | 35.715 s | `2f78a7c1a4c4ce127f5f761a578d75e7df28d487ecd7d91e36ad2343e5d2666c` |
  | B500 `bench-pr` | 98,309,912 | 29,741,749 | 0.065 s (0.065 / 0.065 / 0.064) | 1.487 s | `583e752971b8c48c2cce733c7df2cbcca2fd22f715f33c2a21a641e4d94e2600` |

  B500 v2 converted back row-for-row equaled the v1 report for all 445,206 site rows and every
  other field aside from the schema string; blocked-native pure-Python B500 bytes/SHA matched
  native (`583e7529...`; report stage 0.152 s before / 0.180 s after the Slice 2B rebase).

### Schema v3 (current): columnar normalized sites

- **Format:** `REPORT_SCHEMA` is `conventiondrift-report/3`. The report remains compact JSON
  with sorted object keys, ASCII `\uXXXX` escapes, LF and one final newline; every top-level,
  rule, side, count, conflict, window, policy, skipped-file and internal-error field is
  unchanged. Each side's `sites` value is now an object with sorted keys `cols`, `flags`,
  `lines`, `option_ids`, `option_names`, `paths`: `cols`/`lines` hold each site's position,
  `flags` is a 0-3 integer bitmask (bit 0 `follows`, bit 1 `recent`), `option_ids` indexes the
  per-side distinct `option_names` table in deterministic first-use order (string or null),
  and `paths` lists contiguous `[file, count]` runs in ascending file order. Every semantic
  site value, site sort order, raw-string rule, lone-surrogate rule and deterministic byte
  guarantee is preserved. The native `_native_report.c` writer (column buffers, cached option
  follow flags, grouped path runs) and the pure-Python `jsonreport.py` writer emit identical
  bytes; generic/hand-built rows keep the defensive eager path. `INTERFACES.md` I-9 and
  `docs/user/reference/i-9-json-report.md` document v3 and its schema history. Comments,
  summary and SARIF formats are unchanged.
- **Measured local v3 results** (seeded `20261112` repos; branch rebased onto
  `release/develop` `22c43059`, including merged PR #264 and version `0.1.0`; macOS arm64
  Python 3.11.18; shared host, directional local measurements, not hosted evidence; 3 runs
  each with identical report bytes/SHA-256):

  | Case | v1 report bytes | v2 report bytes | v3 report bytes | v3 local report stage (median of 3) | v3 local wall (median of 3) | v3 SHA-256 (3/3 identical) |
  |---|---:|---:|---:|---:|---:|---|
  | B10k `bench-pr` | 1,954,053,175 | 589,762,196 | **98,974,460** | **0.579 s** (0.581 / 0.579 / 0.574) | 9.581 s | `64b24e1efb3476c69c0d9c6f377ca43f07b5f3dc0bd1aee7d38ade1cf716f39c` |
  | B10k `bench-pr-5000` (AC-E.12) | not re-measured v1 | 590,160,351 | **99,399,649** | **0.599 s** (0.599 / 0.606 / 0.588) | 12.941 s | `27c208eacb08ca1e52c3e8acd8b6693464979896f3ee4fdbb4f994dd4c7d3b14` |
  | B500 `bench-pr` | 98,309,912 | 29,741,749 | **5,073,283** | **0.040 s** (0.040 / 0.040 / 0.041) | 0.946 s | `77bfb5ec2cdb10f53a583f6d1086daa8bad4610562fa1f276dc23759c6cac791` |

  B10k v3 is 16.8% of v2 bytes (5.1% of v1), E12 is 16.8% of v2, and B500 is 17.1% of v2
  (5.2% of v1); B10k sites contain 8,858,980 rows and B500 445,206 rows, all preserved.
- **Semantic and fallback checks:** decoding the B500 v3 report back to rows equals the B500
  v2 report for all 445,206 site rows and every other field apart from schema
  (`/3` vs `/2`) and `tool_version` (`0.1.0` vs the pre-bump v2 capture `0.1.0.dev0`). With
  `conventiondrift._native_report` blocked in a fresh process, pure-Python B500 emitted the
  same 5,073,283 bytes and SHA-256 (`77bfb5ec...`) as native; its report stage was 0.157 s
  versus native 0.040 s median. `tests/unit/test_render_json.py`,
  `tests/unit/test_render_native_report.py` and the spec suites decode v3 and cover columnar
  order, flags bits, option null/table order, path runs, hostile Unicode/lone surrogates,
  chunk boundaries, native/pure byte parity and the blocked-import fallback.
- **Hosted status:** real hosted bench run `50251749932` on PR #263 code head
  `069c5d0f7079a3aa55302dfe4c83aa87912691ee` (base `22c43059`; exact-head CI run
  `50251749941` passed) completed with **12 passed, 0 rerun, 0 skipped, 2 failed**:
  - **B10k `bench-pr` passed:** wall 11.951-12.186 s (median 12.037 s, under 60 s) and
    `report` 1.131-1.211 s (runs 1.204 / 1.131 / 1.146 / 1.211 / 1.192 s; median 1.192 s,
    under the unchanged 3.75 s tolerance); 8,858,980 site rows.
  - **AC-E.12 `bench-pr-5000` passed:** wall 16.54-16.893 s (median 16.813 s, under 60 s),
    `base-analyze` 1.507-1.599 s (median 1.512 s, under 6.25 s) and `report` median 1.158 s
    (runs 1.159 / 1.158 / 1.185 / 1.122 / 1.133 s, under 3.75 s); 8,859,062 site rows.
  - **B500 `bench-pr` passed:** wall median 0.89 s (under 15 s), `report` median 0.046 s
    (runs 0.046-0.047 s); 445,206 site rows.
  - **Baseline gate on the first run (fixed):** run `50257807816` attempt 1 (and the
    earlier exact-head runs at `069c5d0f` and `2d9e0538`) failed only the two AC-N2.3
    regression gates because the main-branch baseline had **0 usable successful main runs
    (needs 5)**. This was missing baseline history, not a timing failure.
  - **Main promotion and five-run baseline:** `release/develop` was promoted to `main` as
    merge commit `7438fa76` on 2026-12-18 (promotion PR #266; main push CI run `50263916069`
    green). Five successful main `workflow_dispatch` bench runs (`50263935190`,
    `50263961799`, `50265245258`, `50267088770`, `50268394851`) recorded their artifacts.
    `bench_baseline.py resolve` reports `status: ready`: main b10k medians
    `[10.035, 15.351, 12.119, 14.873, 15.271]` s and b500 medians
    `[0.771, 1.302, 0.906, 1.261, 1.342]` s.
  - **Rerun with ready baseline - all 14 tests passed:** run `50257807816` attempt 2 at
    exact head `0412be83` (event `pull_request`) completed **14 passed first time, 0 rerun,
    0 skipped** in 403.31 s. B10k wall 10.930-11.051 s (median 10.994 s), `report`
    0.732-0.761 s (median 0.737 s); AC-E.12 wall 15.375-15.426 s (median 15.393 s),
    `base-analyze` 1.487-1.517 s (median 1.504 s), `report` 0.776-0.797 s (median
    0.788 s); B500 wall 0.869-0.885 s (median 0.875 s), `report` 0.049-0.051 s (median
    0.049 s). All timing, stage, near-cap and AC-N2.3 regression gates passed; T-034/CON-59
    hosted budgets are green with no budget, tolerance or hard limit changed.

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
ast_nodes=55,374,637. The wall gaps were ~10.9-22.0 s. This failed run is recorded honestly: at that head
T-034 was **not** performance-green (later schema v3 hosted runs are recorded above).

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

## Hosted retune on `bd1f071` (B10k run `49989209090`, 5 fresh jobs)

Action ref `bd1f071`, workers=4, files_parsed=10050, ast_nodes=37300213; reports valid JSON,
expected findings:

| Job | Wall | Head-analyze | Stage sum | Gap | Result |
|---|---:|---:|---:|---:|---|
| 1 | **64.414 s** | **37.858 s** | 44.895 s | 19.519 s | Wall >60 s and head >31.25 s fail |
| 2 | 46.825 s | 24.560 s | 30.150 s | 16.675 s | Pass |
| 3 | 55.767 s | **32.119 s** | 38.011 s | 17.756 s | Head >31.25 s fails |
| 4 | **63.785 s** | **44.006 s** | 51.093 s | 12.692 s | Wall >60 s and head >31.25 s fail |
| 5 | **64.058 s** | **43.411 s** | 50.618 s | 13.440 s | Wall >60 s and head >31.25 s fail |

Only run 2 is fully inside budget; 3/5 walls and 4/5 head-analyze budgets fail. Host variance
is bimodal: normal hosts land at head ~24.6 s and wall ~47 s, slow hosts at head 38-44 s and
wall 64 s.

**Hosted E.12 on `bd1f071` (run `49991371714`)** also failed 5/5 walls (0/5 under 60 s);
workers=4, files_parsed=15000, ast_nodes=55,374,637, all five reports valid JSON with the
expected finding `("AGENTS.md:6", "made-stale-by-code")`:

| Job | Wall | Startup | Discover | Head-analyze | Base-analyze | History | Report (text) | Gap | Result |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | **93.142 s** | 0.011 | **5.371** | **44.001** | **23.736** | 3.194 | 0.030 | 16.799 | Wall/head/base/discover fail |
| 2 | **92.907 s** | 0.013 | **5.517** | **45.385** | **23.910** | 3.161 | 0.029 | 14.892 | Wall/head/base/discover fail |
| 3 | **67.432 s** | 0.008 | 4.072 | 24.449 | **13.806** | 2.645 | 0.021 | 22.431 | Wall and base fail |
| 4 | **91.147 s** | 0.010 | **5.235** | **37.842** | **20.953** | 3.380 | 0.032 | 23.695 | Wall/head/base/discover fail |
| 5 | **80.577 s** | 0.009 | 4.810 | **33.896** | **18.398** | 2.991 | 0.024 | 20.449 | Wall/head/base fail |

The measured base-analyze range (`13.806-23.910 s` on slow hosts, parse-only floor already
exceeds 6.25 s) matches the profiling blocker below.

## Pure-Python analysis floor (profiling evidence for the blocker)

Local profiling on B10k files (Python 3.11.7, GC disabled, shared host):

- 160 files / 692,462 AST nodes: streaming `ast.parse` 0.36-0.40 s single core; minimal
  `ast.iter_child_nodes` traversal of the parsed trees 0.256 s; the full current walker
  (handlers, sites, shortcuts) 0.30 s; parse + walk total 0.70 s. The unavoidable
  parse + minimal-traversal floor is ~0.62-0.66 s, leaving <=~10-12% headroom in pure Python.
- 1280 files / 4,790,897 nodes with the six benchmark AST checkers: 1 worker 4.469 s,
  4 workers 1.529 s (2.92x efficiency, ~0.4 s spawn/IPC overhead), 8 workers 1.048 s on the
  10-core local host. Pool/IPC overhead is not the dominant hosted cost.
- Hosted slow-host ratio is ~1.74-1.87x on head-analyze (24.6 s normal vs 43-44 s slow).
  Even at the pure-Python traversal floor (head ~0.88x current), slow-host head-analyze would
  remain ~38-39 s, still above the 31.25 s tolerance; normal hosts are already under 25 s.
- E.12 base-analyze budget math: 5,000 changed base files are ~18.1M AST nodes. Local
  parse-only is ~11.3 CPU-s single core; on a slow hosted core (~4.4x slower than the local
  M1 core by the observed head totals), parse-only alone is ~12.4 s wall across 4 workers,
  already above the 6.25 s tolerance before any traversal/handler work. The 5 s base budget
  for 5,000 changed files is therefore unreachable in pure Python on slow hosted hosts.
- The Action wall gap (12.2-19.5 s on B10k; 2.7-7.1 s on B500) is dominated by Action step
  overhead plus streaming the ~1.9 GB JSON artifact to the runner disk; it is not captured by
  the text-format stage run, and threaded overlap removed serialization serialization cost but
  not disk bandwidth.

These measurements mean the remaining hosted failures are a hardware/host-variance and
pure-Python parser/traversal ceiling problem, not a remaining algorithmic defect in the walk
order or handler micro-costs. Options that require an explicit decision outside this task:
(1) change the runner assumption (larger/faster runner or retry/report slow-host jobs),
(2) allow a native/C-accelerated parser/walker or packaging change outside pure Python,
or (3) revisit the E.12 per-stage budgets / absolute stage tolerances for slow hosted hosts.
No thresholds or budgets were changed in this branch.

**Decision (2026-12-17):** the user chose the C-extension walker path (option 1). The
implementation below keeps the pure-Python parser and the pure-Python walker as fallback and
does not change any budget, tolerance, hard limit or threshold.

## Native C-API walker (CON-59 option 1, implemented 2026-12-17)

- **Scope:** `src/conventiondrift/_native_walk.c` is a small CPython C-API extension for the
  generic pre-order AST walk, handler dispatch and `Site` validation only. Parsing stays in
  Python (`ast.parse`); every checker handler and the per-file handler-table renewal stay in
  Python. `conventiondrift.checkers.walk` imports the extension when present and otherwise
  uses the unchanged pure-Python `_walk_python` loop. Behaviour is checked by differential
  tests (`tests/unit/test_checkers_native_walk.py`) against the pure-Python backend: same
  visit order, node counts (`ast.walk` parity), sites, handler failure isolation and `Site`
  defect checks, including >64-bit positive/negative positions and a fresh-process import
  fallback.
- **Build/packaging:** `setup.py` declares all three native extensions as optional and
  stable-ABI (`Py_LIMITED_API=0x030B0000`, `py_limited_api=True`, `cp311-abi3-<platform>`
  wheels); `pyproject.toml` ships their `.c`/`.pyi` sources as package data (so the C source
  remains in the byte-identical `src/` payload of wheel, sdist and Action archive). If no
  compiler is available or compilation fails, setuptools treats the extensions as optional
  and still installs the pure-Python fallback; a wheel built without a compiler carries no
  compiled native member. `.github/workflows/ci.yml` has a `native-build` matrix for Linux,
  macOS and Windows on Python 3.11-3.15 that compiles the extensions, verifies native vs
  fallback parity plus the `-abi3-` wheel tag/names, and checks the compiler-unavailable
  wheel on Ubuntu 3.11. `bench.yml` installs the package from source (`pip install -e .`),
  so its CLI benchmark exercises the extensions when the runner compiler is present.
  `scripts/ci/build_release.py` and the release tests allowlist only the three native modules
  as optional wheel binaries; all other compiled/vendored files remain forbidden and the
  vendored PyYAML stays pure-Python.
- **Action native delivery (Slice 2C):** `entry/cd_action.py` resolves the current 64-bit
  OS/architecture tag and appends `<action-root>/native/<platform-tag>/` to
  `conventiondrift.__path__` only when that directory and all three expected stable-ABI files
  are real, non-symlink entries inside the resolved Action root (no unexpected members).
  Missing, unsupported, incomplete or symlinked native layouts fall back to pure Python;
  `action.yml` stays unchanged and never runs pip/build/setup. The release workflow has a
  six-platform `native` matrix (`linux-x86_64`, `linux-aarch64`, `macos-x86_64`,
  `macos-arm64`, `windows-x86_64`, `windows-arm64`) running
  `scripts/ci/build_release.py stage-native`; the build job downloads those artifacts and
  injects them into the Action archive under `native/<platform-tag>/` outside `src/`, so
  `src/` hash parity stays intact. Archive verification allowlists the exact native member
  set and records their hashes in `release-manifest.json`. At that point no hosted Action
  benchmark had yet exercised the released archive; existing hosted bench runs measured the
  installed CLI. The later T-040 sandbox run below measured the released `v0.1.0` archive
  and FAILED unchanged stage budgets.
- **Local measurements (same shared M1 Max host, Python 3.11.7; load varies, so pairs are
  directional, not hosted evidence):**
  - 160 B10k Python files (692,462 AST nodes, 60,212 sites, all non-experimental AST
    checkers): full `Walker.walk` with parse was **0.600 / 0.605 s** (pure Python) vs
    **0.468 / 0.474 s** (native), about 22% faster end to end. With trees pre-parsed, walk
    only was **0.225 s** Python vs **0.097 s** native (2.3x); with no checkers, traversal was
    **0.131 s** Python vs **0.025 s** native (5.2x).
  - Seeded `b500` `bench-pr` CLI, 3 paired runs each (`--format text` to avoid report-write
    noise; same stats stages): `head-analyze` median **0.529 s** native (0.510-0.533) vs
    **0.587 s** pure (0.585-0.638); wall 1.262-1.324 s vs 1.326-1.457 s.
  - Seeded `b10k` `bench-pr` CLI, 1 paired run each: `head-analyze` **5.163 s** native vs
    **6.015 s** pure (-14.2%); `base-analyze` 1.228 vs 1.280 s; wall **14.670 s** vs
    **15.536 s**.
  - Seeded `b10k` `bench-pr-5000` (AC-E.12) CLI, 1 paired run each: `head-analyze`
    **5.061 s** native vs **5.984 s** pure; `base-analyze` **4.061 s** vs **4.559 s**
    (-10.9%); wall **20.278 s** vs **21.726 s**. All local stages are inside budget on this
    loaded host, as before.
- **What remains unchanged / hosted-only:** this record covers the exact-head hosted bench
  runs: Slice 1 on PR #231 (`689f479f`, merged as `a3961868`) and Slice 2A on PR #255
  (`9d016bad`, merged as `4e362db4`). On both, B500 passed, B10k/E.12 walls passed but B10k
  `report` and E.12 `base-analyze`/`report` failed, and both AC-N2.3 baseline gates failed
  because the main baseline had 0 usable successful runs (needs 5), not on a timing result.
  At that point T-034/CON-59 was **still not hosted-green**; the Slice 2A native report
  baseline had landed and remaining Slice 2 work continued, with budgets/tolerances unchanged. The walker cannot
  reduce the Python parser cost: on the hosted slow host, E.12 `base-analyze` was already
  parse-bound and a C walker alone is not expected to bring 13.806-23.910 s under the 6.25 s
  tolerance (a full native parser would be required). Slice 2C now adds prebuilt
  stable-ABI binaries to the release Action archive under `native/<platform-tag>/` outside
  `src/`, and `entry/cd_action.py` validates that real non-symlink directory and appends it
  to `conventiondrift.__path__` before `action.main()`; `action.yml` remains the unchanged
  no-build contract and unsupported/invalid layouts keep the pure-Python fallback. Hosted
  Action-archive performance was not yet measured at that point; the released `v0.1.0`
  archive was later measured in the T-040 sandbox section below and FAILED unchanged stage
  budgets; the hosted `bench.yml` and installed-CLI paths already compile and use the
  native extensions. No threshold, tolerance, budget or retry rule was changed.

## Hosted exact-head evidence after CON-59 (PR #231 head `689f479f`, merged as `a3961868`)

This section records hosted runs on PR #231's exact head
`689f479f0c6c8cfb2b6ad6e1157a47e9ef828cb8` (merged into `release/develop` as squash
`a39618686872cbeb0c3349166ec013f79934c353`). This records the Slice 1 hosted baseline
evidence; the later Slice 2A native report baseline landed as merge `4e362db4` and its
hosted evidence is below. At that Slice 1 head it was **not performance-green**: T-034/CON-59
was hosted-red, and no budget, tolerance, threshold or retry rule was changed (later schema v3
hosted runs are recorded above).

- **Required CI run `50130666884` completed successfully** on exact head `689f479f`.
- **Bench run `50130666708` completed with failure: 4 failed, 10 passed, 0 skipped**
  (14 collected, 0 re-run).
- **B500:** all timing and wall checks passed; walls **2.178-2.282 s** (under the 15 s hard
  limit).
- **B10k (AC-N2.1):** walls passed 5/5 at **38.438-40.662 s** (under 60 s), but `report`
  failed 5/5 at **10.757-11.014 s** (over the 3.75 s tolerance on the unchanged 3 s budget).
- **AC-E.12 large PR:** walls passed 5/5 at **49.200-52.163 s** (under 60 s), but
  `base-analyze` failed 5/5 at **9.422-10.094 s** (over the 6.25 s tolerance) and `report`
  failed 5/5 at **10.782-13.735 s** (over the 3.75 s tolerance on the unchanged 3 s budget).
- **Both AC-N2.3 regression gates** (`b10k` and `b500`) failed only because the main baseline
  had **0 usable successful main runs (needs 5)**: `main-branch baseline is not ready: found
  0 usable successful main runs, need 5`. This is a missing-baseline failure, not a timing
  result; at that time the 5-run successful main baseline was still pending; it was later populated after promotion (see schema v3 hosted status above).
- **Earlier code-identical head `3d402cc8`:** bench run `50125091990` failed similarly
  (4 failed, 10 passed, 0 skipped; B10k `report` 8.880-9.339 s; E.12 `base-analyze`
  9.933-10.309 s and `report` 8.949-9.582 s). The exact-head run `50130666708` above is the
  primary hosted evidence.

## Native report writer and streaming pass-through (CON-59 Slice 2A)

- **Scope:** optional `src/conventiondrift/_native_report.c` formats validated
  `CompactSiteResults` and `TrustedSiteResults` site rows only. It interns unique `file`
  and `option` strings once through the existing Python `_string_bytes`
  (`json.dumps(ensure_ascii=True)`), packs rows into fixed-size C batches, and renders the
  existing `_site_template` bytes (indent, key order, decimal integers, `true`/`false`,
  `null`) in ~4 MiB chunks while releasing the GIL. Generic/hand-built rows, non-exact or
  >64-bit positions, bool/None/float/NaN positions, non-dict maps and malformed trusted
  rows stay on the defensive Python path; the pure-Python writer remains the fallback when
  the extension is absent or its import is blocked. `jsonreport.NATIVE_REPORT_AVAILABLE`
  exposes availability. `write_report_json` now passes >=1 MiB chunks straight through,
  coalesces small pieces once with `b"".join` (no repeated pending `bytearray` copies), and
  `stream_json_chunks` uses a condition-based bounded queue (no 50 ms timeout polling).
  CLI stdout-only streaming uses the same writer thread through `sys.stdout.buffer`, and
  `--output` writes stdout and the atomic temp file once per chunk.
- **Build/allowlist:** `setup.py` declares both `_native_walk` and `_native_report` as
  `optional=True`; `pyproject.toml` ships both `.c`/`.pyi` files in package data. The
  compiler-unavailable wheel carries neither binary; the release allowlist accepts only
  `conventiondrift/_native_walk<ext-suffix>` and `conventiondrift/_native_report<ext-suffix>`
  as optional wheel members, while `src/` still matches byte-for-byte across wheel, sdist
  and Action archive. The CI `native-build` matrix verifies both extensions and compares
  native vs pure-Python bytes; the compiler-unavailable check asserts both
  `NATIVE_WALK_AVAILABLE` and `NATIVE_REPORT_AVAILABLE` are false and the fallback imports.
- **Differential tests:** `tests/unit/test_render_native_report.py` compares native and
  forced pure-Python streamed bytes against `render_json`/`json.dumps` over hostile
  Unicode, lone surrogates, surrogateescape, control characters and quotes, distinct and
  empty recent maps, duplicate/empty sides, 64-bit boundary and >64-bit integers,
  bool/None/float/NaN/string positions, option `null`, nested fallback rows, writer errors,
  16,384-row chunk boundaries and a fresh-process blocked-import fallback. A
  `@pytest.mark.timing` focused benchmark warms both writers and compares the best of three
  interleaved process CPU-time runs over 500,000 compact rows, requiring the native writer
  to be at least 5% faster than the Python fallback without counting time descheduled by a
  loaded runner; byte-parity and chunk checks are deterministic and unmarked.
- **Local measurements (local developer measurements, not reproducible from committed
  artifacts: same shared M1 Max host, Python 3.11.7; paired same-host runs on seeded `b10k`
  `bench-pr` CLI with JSON `--output`; directional, not hosted evidence):**
  - Full CLI report stage: **1.344 s** native vs **3.472 s** pure Python (2.58x, 2.128 s
    saved); `head-analyze` 5.757 s vs 7.703 s (native walker); the generated 1.8 GB report
    SHA-256 was identical (`1d73929f...11b02b4f7`). All stages and the local wall were inside
    budget on this host.
  - Focused writer-only synthetic rows: 150,000 compact rows 32.5 MB native **0.0325 s** vs
    Python **0.0866 s** (2.66x); 500,000 rows 108.6 MB native **0.1473 s** vs **0.3295 s**
    (2.24x); native chunks were ~3.5 MB vs Python ~1.8 MB, bytes identical.
- **Hosted status (runs `50140823922` at `9caa183` and `50143975134` at `9d016bad`,
  `ubuntu-24.04`, 4 workers, seed `20261112`, same seeded refs as `50130666708`; ranges are
  combined raw per-run min-max unless labelled medians):**
  - B500 passed: report raw range 0.100-0.119 s (per-run medians 0.105-0.113 s; budget 2 s;
    tolerance 2.5 s), wall raw range 1.840-1.912 s (per-run medians 1.844-1.889 s).
  - B10k report raw range was **7.617-8.644 s** across the two runs (per-run medians 7.679
    and 7.731 s; budget 3 s; tolerance 3.75 s), down from 10.757-11.014 s on Slice 1. B10k
    wall raw range was 36.062-38.028 s (per-run medians 36.220-37.321 s) and passed 5/5.
  - E.12 report raw range was **7.759-8.471 s**, and base-analyze raw range was
    **9.901-10.334 s** (per-run medians 9.998 and 10.288 s), both outside tolerance (3.75 s
    and 6.25 s). E.12 wall raw range 48.240-50.104 s (per-run medians 48.877-49.546 s)
    passed 5/5.
  - AC-N2.3 failed closed with 0 usable main baseline runs (needs 5), unchanged.
- **Hosted report-stage diagnosis:** the bench job's editable install compiles and loads both
  extensions in a clean reproduction (`pip install --no-deps --no-build-isolation -e .`
  copies `_native_walk` and `_native_report` `.so` files into `src/conventiondrift`; a fresh
  process outside the repo with `PYTHONSAFEPATH=1` reports both availability flags true).
  The hosted log built the same cp311 editable wheel and the CI native-build matrix asserts
  both flags on all 15 platform/Python legs. A new bench workflow step now asserts both flags
  and prints their `.so`/`.pyd` paths before any benchmark runs.
  - `benchlib.run_check` uses `stdout=subprocess.DEVNULL` and `load_report=False`; the
    harness does not capture or parse the ~2 GB report. The CLI does write each chunk to both
    stdout and the atomic temp file, but the local developer measurement for the stdout
    callback was 0.006 s for the full 1.954 GB file, so duplicate stdout is not the
    bottleneck. These local phase timings and paired runs are local developer measurements,
    not reproducible from committed artifacts.
  - Local phase breakdown on seeded B10k `bench-pr` (native writer, 1,954,053,175-byte
    report; local developer measurement): assembly 0.0001 s, `DefaultRenderer` 0.0005 s,
    `write_report_json` 1.394 s (565 chunks, queue-emit wait 0.051 s), stream 1.395 s,
    publish 1.444 s; max RSS 1.29 GB. Paired local runs (local developer measurements):
    native-with-output 1.314 s, file-only 1.281 s, stdout-only 1.184 s, forced pure Python
    with output 2.888 s. B500 (98,309,912-byte report) was 0.110 s native vs 0.196 s pure.
  - Hosted scaling points to runner storage writeback. B500 (98,309,912 bytes) report,
    median 0.105-0.113 s, passes; B10k (1,954,053,175 bytes) report median is 7.679-7.731 s.
    A derived estimate from the run medians (not a directly observed write rate): subtracting
    the B500 median from the same run's B10k median gives 7.574 and 7.618 s for the extra
    1,855,743,263 bytes, about 244-245 MB/s marginal throughput (about 254 MB/s overall for
    1.954 GB in 7.7 s), versus local developer measurements of ~1.2 s marginal (~1.5 GB/s
    page cache). Even zero serialization CPU would require moving 1.954 GB faster than
    ~521 MB/s to stay within the 3.75 s tolerance; at the estimated hosted ~254 MB/s overall
    that write alone is ~7.7 s. Meeting the report budget hosted needs a decision on artifact
    size/format, runner storage, or benchmark scope; no threshold, tolerance, limit, or
    benchmark command was changed here. Slice 2B native parser is implemented in PR #259;
    Slice 2C Action binary delivery is merged as `05e1ade1bd24b836b827593df2431ad400422438`
    (stable-ABI release matrix, native archive members and validated Action loader); at
    that time hosted Action-archive evidence was still pending, and the later released
    `v0.1.0` archive T-040 sandbox run below FAILED unchanged stage budgets.
- **Hosted status:** recorded run `50143975134` is the exact-head Slice 2A hosted bench run
  on PR #255 (`9d016bad`, merged as `4e362db4`) and exercised the Slice 2A native report
  extension; an earlier bench run `50140823922` on head `9caa1831` (source-identical `src/`;
  workflow/test-only differences) also exercised it. The Slice 2A native report baseline
  landed as merge `4e362db4`, but at that point T-034/CON-59 remained **not hosted-green**
  and remaining Slice 2 work (Slice 2B native parser plus Slice 2C hosted validation)
  continued; later schema v3 hosted runs are recorded above, and no threshold, tolerance,
  budget or hard limit was changed.
  - **Required CI run `50143975157` completed successfully** on exact head `9d016bad`.
  - **Bench run `50143975134` completed with failure: 4 failed, 10 passed, 0 skipped**
    (14 collected, 0 re-run).
  - **B500:** all timing and wall checks passed; walls **1.868-1.912 s** (under the 15 s hard
    limit).
  - **B10k (AC-N2.1):** walls passed 5/5 at **37.033-38.028 s** (under 60 s), but `report`
    failed 5/5 at **7.695-8.644 s** (over the 3.75 s tolerance on the unchanged 3 s budget).
  - **AC-E.12 large PR:** walls passed 5/5 (under 60 s), but `base-analyze` failed 5/5 at
    **10.019-10.334 s** (over the 6.25 s tolerance) and `report` failed 5/5 at
    **7.759-8.354 s** (over the 3.75 s tolerance on the unchanged 3 s budget).
  - **Both AC-N2.3 regression gates** (`b10k` and `b500`) failed only because the main baseline
    had **0 usable successful main runs (needs 5)**: `main-branch baseline is not ready: found
    0 usable successful main runs, need 5`. This is a missing-baseline failure, not a timing
    result; at that time the 5-run successful main baseline was still pending; it was later populated after promotion (see schema v3 hosted status above).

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
- **Native walker (user-selected option 1):** `_native_walk.c` implements the same walk,
  dispatch and Site validation with the CPython C API, keeping the Python parser, checker
  handlers and pure-Python fallback; optional source build plus CI native matrix and release
  member allowlist are described in the section above.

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
does **not** establish hosted acceptance. Recorded run `50143975134` is the exact-head
Slice 2A hosted bench run on PR #255 (`9d016bad`, merged as `4e362db4`): required CI run
`50143975157` passed; bench run `50143975134` failed 4 of 14 tests (10 passed, 0 skipped);
B500 passed; B10k and E.12 walls passed but B10k `report` and E.12 `base-analyze`/`report`
missed their budgets; both AC-N2.3 gates failed only because the main baseline had 0 usable
successful main runs (needs 5), not on a timing result. The Slice 1 exact-head run on PR #231
(`689f479f`, merged as `a3961868`) is also recorded above: required CI run `50130666884`
passed; bench run `50130666708` failed 4 of 14 tests (10 passed, 0 skipped) with the same
stage failures and missing baseline. This record covers the Slice 1 baseline `689f479f` and
Slice 2A `9d016bad`; Slice 2A native report baseline landed as merge `4e362db4`, and at that
point T-034/CON-59 was **not hosted-green** while remaining Slice 2 work continued; later
schema v3 hosted runs are recorded above. The Action `uses:` path still falls back to pure
Python without a compiler step, and E.12 base-analyze was parse-bound on slow hosted hosts
before the native-parser pool fix. Earlier hosted `bd1f071` B10k
failed wall/head-analyze on 3/5 and 4/5 jobs respectively, and E.12 on `bd1f071` failed
wall/base on 5/5 jobs (base-analyze 13.806-23.910 s).

## Native arena parser and built-in extractors (CON-59 Slice 2B)

- **Scope:** optional `src/conventiondrift/_native_parse.c` tokenizes and parses a
  certified ASCII Python subset into an arena AST (1-based lines, UTF-8 byte column offsets,
  node/depth/trailer/input caps) and runs C extractors with the exact semantics of the seven
  built-in AST checkers (`exceptions`, `http-client`, `logging`, `money`, `string-format`,
  `test-framework`, `type-hints`), plus native `main_guard_spans` and the exact `ast_nodes`
  inventory. It has no file, network or process access and never executes or imports analyzed
  code. Uncertified grammar, non-ASCII/BOM/NUL/backslash/escape inputs, indentation or
  encoding edges and parse failures return `None`; the existing `ast.parse` + walker then
  runs and preserves exact skip reasons (including `syntax error`, cap and `RecursionError`),
  while `MemoryError` propagates. The extension is optional; the pure-Python path remains the
  fallback when it is absent or its import is blocked.
- **Wiring/certification:** `walk.py` exposes `NATIVE_PARSE_AVAILABLE`,
  `native_parse_checker_mask` and `Walker.native_parse_eligible`. Native parsing runs only
  when every enabled `python-ast` checker is the exact built-in object with its exact type and
  built-in options; custom checkers, `FaultyComponent`/standin wrappers, modified options,
  unsupported ids and failed checkers keep the Python/AST walker. `pool.py` batches use the
  same `Walker` eligibility per batch.
- **Build/allowlist:** `setup.py` declares `_native_parse` as `optional=True` with the same
  `Py_LIMITED_API=0x030B0000`, `py_limited_api=True` stable-ABI (abi3) flags as the walker
  and report writer; `pyproject.toml` ships `_native_parse.c` and `_native_parse.pyi`; the
  wheel/Action native allowlist, `stage-native`, CI compiler-unavailable/native-build checks
  and bench assertions cover all three extensions, and `entry/cd_action.py` expects the
  three stable-ABI files (`action.yml` remains unchanged).
- **Differential, fallback and security tests:** `tests/unit/test_checkers_native_parse.py`
  (58 tests) compares sites, skipped reasons, node counts and outcomes against `ast.parse` +
  the Python walker across all built-ins and certified sources, configurable script/test
  contexts, eval synthetic `.py` fixtures, Hypothesis generated valid programs, Hypothesis
  token soup and deterministic hostile byte fuzz; it also checks uncertified-syntax fallback,
  parse-error skip parity, custom/FaultyComponent/FaultyChecker/copied-checker bypass, no
  code execution or import, no Python audit events, C source forbidden-I/O includes and a
  fresh-process blocked-import fallback.
- **Local measurements (local developer measurements, not reproducible from committed
  artifacts and not hosted evidence):** on the local generated B10k layout, a 500-file slice
  took **0.398 s** native vs **3.118 s** pure Python (**7.83x**), with equal outcomes and
  2,096,860 nodes; all 120 benchmark files and 21 repository source files accepted natively
  matched Python node/site parity; a 1,500-case random token-soup fuzz produced 126 accepted
  cases with 0 invalid accepted or outcome mismatches. No threshold, tolerance, budget or
  retry limit changed. Slice 2B is implemented locally; Slice 2C Action binary delivery is
  merged as `05e1ade1bd24b836b827593df2431ad400422438`; at that point hosted bench
  confirmation was still pending and T-034/CON-59 was **not hosted-green**; later schema v3
  hosted runs are recorded above.

## Correctness checks for the streaming/scope fixes

- `tests/spec/test_edge_cases.py::test_ac_e_12_large_pr_expected_findings` passes with the full
  ~1.95 GB report parsed as valid JSON and findings equal to the labeled expected set.
- `tests/spec/test_edge_cases.py::test_ac_e_10_delete_instruction_file` passes again; a unit
  regression in `tests/unit/test_pipeline_sides.py` checks deferred base sites equal eager base
  sites when the head has no instruction file.
- Trusted/compact JSON chunk boundary tests compare streamed bytes against `render_json` and
  parse them back with `json.loads`.

## T-040 sandbox absolute benchmarks on released v0.1.0 Action archive (2026-12-19)

**Status: T-040 FAILED the unchanged budgets.** This is evidence from the released native
Action archive on Set T sandbox repos, separate from the CON-59 project-CI hosted bench
above. No budget, 125% tolerance, hard limit or retry rule was changed; no rerun-to-pass was
performed.

**Release artifact used.** Protected annotated tag `v0.1.0` was created at `main`
`9874708803015be0820e8645efafaabcc5f8739` on 2026-12-19T01:10:33Z. `release.yml` run
`50423429799` succeeded: verify, six native matrix jobs, build/verify/attest and draft
release all passed; `publish-pypi` was skipped. The draft release `v0.1.0` remains
`isDraft=true`, with no PyPI publish or Marketplace change. Its verified Action archive is
`conventiondrift-action-0.1.0.zip` (SHA256
`096ee9b7d6fbb8a401a89efe2f1f65eadace77cc07805d2bfcd5d2743b1e7335`; manifest commit
`987470a8`, source tree SHA256
`081bccd6c7dbcab38ead8b018ed1f9a41a132094fde9ce92fc716a8b3faae809`), containing
`native/linux-x86_64/_native_{walk,report,parse}.abi3.so`.

**Sandbox method.** `bench-10k` and `bench-500` each carry a read-only branch
`bench-action-v0.1.0-987470a8` with the unpacked release archive. `absolute-bench.yml`
checks out that tree beside the benchmark PR, verifies the three native modules, runs the
composite Action as `./cd-action` (wall clock starts immediately before the Action step and
excludes checkout/setup), collects I-12 stats with the same native tree, and validates
`benchlib.validate_stats` plus `benchlib.stage_budget_violations` at 125% of `b10k`/`b500`
stage budgets and the E.12 expected finding. No secrets were added. Every job in all three
runs printed `native_walk=True native_parse=True native_report=True`; all jobs used 4
workers. Artifacts are retained for 14 days.

| Case | Sandbox run (all 5 fresh `ubuntu-latest` jobs) | Action wall range (limit) | Stage result | Outcome |
|---|---|---:|---|---|
| B500 (`bench-500` PR #1) | `50423923113` | 5.197-7.776 s (<15 s) | All 125% stage ceilings pass | **5/5 pass** |
| B10k (`bench-10k` PR #1) | `50424254358` | 38.427-51.108 s (<60 s) | `head-analyze` 26.619-37.732 s vs 31.25 s ceiling (125% of 25 s); runs 3 and 5 pass, runs 1, 2 and 4 fail | **2/5 pass, 3/5 fail** |
| E.12 (`bench-10k` PR #2) | `50425336281` | 41.478-72.891 s (<60 s) | All five `base-analyze` values exceed 6.25 s (125% of 5 s); runs 1, 3 and 4 also exceed 60 s wall; runs 3 and 4 exceed the `head-analyze` ceiling | **0/5 pass** |

**Detailed values.**

- **B500:** walls `5.737, 5.197, 7.776, 6.483, 6.648` s (runs 1-5). All stages within
  tolerance (largest `head-analyze` 2.286 s vs 5 s ceiling).
- **B10k:** walls `51.108, 45.454, 40.928, 47.641, 38.427` s (runs 1-5). `head-analyze`
  values `37.732, 31.720, 27.290, 33.964, 26.619` s (runs 1-5); runs 1, 2 and 4 exceed
  the 31.25 s 125% ceiling. Failures list only `head-analyze`; walls and all other stages
  were within limits.
- **E.12:** walls `62.465, 53.655, 72.267, 72.891, 41.478` s (runs 1-5); runs 1, 3 and 4
  meet or exceed the 60 s hard limit. `base-analyze` values `15.492, 11.476, 18.650,
  18.301, 10.073` s all exceed the 6.25 s ceiling. `head-analyze` also fails on runs 3
  and 4 (`37.068`, `37.584` s vs 31.25 s ceiling). The E.12 finding check passed
  (`AGENTS.md:6` `made-stale-by-code`, stale=1/new_stale=1) on every job.
- Artifacts: B500 `17281579788`, `17282831567`, `17283280664`, `17282059407`, `17282159080`;
  B10k `17283590266`, `17283451067`, `17283580748`, `17283566003`, `17282509181`; E.12
  `17283866015`, `17283726604`, `17283048597`, `17283822089`, `17284227313`.

**Consequence.** AC-N2.2 has valid sandbox evidence (5/5 under 15 s and all stages within
tolerance). AC-N2.1 walls passed 5/5 on B10k (<60 s), but T-040 remains failed because 3/5
B10k jobs exceeded the unchanged `head-analyze` stage ceiling. E.12 sandbox timing failed
on all five jobs (wall and `base-analyze`, plus `head-analyze` on two), even though its
expected finding matched. The earlier CON-59 hosted project-CI bench result above remains
unchanged and green; it does not replace this failed Set T absolute benchmark. T-040 stays
open for remediation and re-evidence under unchanged budgets.
