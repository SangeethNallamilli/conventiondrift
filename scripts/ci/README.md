# CI helper scripts (T-003)

**Owner:** Release / DevOps.

These scripts are invoked by `.github/workflows/ci.yml`. They are not part of
the shipped package and must not be imported by `src/`.

## Release / vendor checks

PR #12 (`tests/release`) is on `main`. The scripts/ci vendor and import
fallbacks are no longer invoked by CI.

- The fast, offline `test` job runs the whole `tests/` tree under coverage,
  with the TE's default deselection (`-m "not network"`). That includes
  import-resolution, wheel-contents, the traceability tool tests, and
  `tests/security` when present (D-TL-19: Windows legs must run the SR-013
  PATH-hijack tests).
- The network-enabled `vendor-network` job always runs
  `pytest -m network tests/release` so `test_vendor_manifest` can fetch the
  pinned PyYAML 6.0.3 sdist.

`check_vendor.py` and `check_import_resolution.py` are kept in this tree but
are unused by CI. `tests/release` already covers sdist re-extract, the
SR-011 `cyaml.py` / `_yaml*` ban, MANIFEST equality, decoy-`yaml` import
resolution, no-libyaml probes, and wheel vendor contents. The scripts still
have two extras the TE tests do not spell out separately: Debian
`sitecustomize` handling in isolated-mode import resolution, and treating
`yaml/__pycache__` as a banned extra in the vendor tree. CI checkouts are
clean, and those extras are not invoked as a fallback.

Ruff excludes `src/conventiondrift/_vendor/`, so the S506 unsafe-loader lint
covers only our own code.

`check_no_pypi_yaml.py` is an assertion on the test, lint, and
vendor-network jobs: `importlib.util.find_spec('yaml')` /
`find_spec('yaml_ft')` must not resolve to a top-level install outside the
vendored package. PyPI PyYAML and pyyaml-ft are allowed only in the mutation
job (via libcst).

`install_git_min.py` builds the Tech Lead's minimum Git (2.30.9, D-TL-18)
from the kernel.org tarball. The version, tarball sha256, and signer
fingerprint are job-level env vars (`GIT_MIN_VERSION`, `GIT_MIN_SHA256`,
`GIT_MIN_SIGNER_FPR`) in the `git-minimum` job. The script imports only the
pinned key in `scripts/ci/keys/kernelorg-autosigner.asc` into a temporary
`GNUPGHOME`, requires a `gpg --status-fd` `VALIDSIG` matching that
fingerprint, then checks the `sha256sums.asc` line and the tarball hash.
There is no keyserver fetch at runtime. See `scripts/ci/keys/README.md`.

`check_mutation.py` runs mutmut 3.8.1 from the separate hashed lock
`requirements/mutation.txt` and enforces GATES.md (overall ≥80%; critical
modules ≥90% when present). That lock is a new dependency and needs Security
Review. The job runs on pull requests and on pushes to `main`. Before
mutmut, and again at pytest session start inside the mutated tree
(`-p mutation_yaml_guard`), `check_mutation_yaml.py` requires that
conventiondrift's yaml import resolves under `_vendor/yaml/` and that no
`_yaml` / `cyaml` module is in `sys.modules`.

## Standing ci-demo PRs (T-037 / CON-63)

`demo_prs.py` creates and maintains the standing failing-PR demos documented in
`RELEASING.md`: action pin (unpinned GitHub-owned action in a
`workflow_dispatch`-only workflow), dependency pin (unpinned dependency
appended to `requirements/mutation.in`, never installed by PR jobs) and DCO
(commit without `Signed-off-by`), each with a passing control. The
benchmark-slowdown demo opens the existing T-N2.3/CON-60 branch supplied with
`--benchmark-branch`; it authors no code there. Dry-run is the default and
makes zero network calls; `--apply` uses `gh api` to create only missing
labels (`ci-demo`, `ci-demo-control`, `do-not-merge`), branches, commits, PRs
and missing PR labels. It never deletes, edits, force-updates or merges an
existing branch/PR. Creating the public demo PRs requires approval; see
`RELEASING.md` for the exact traceability phrases and creation status.
Standard library only.

## Benchmark scripts

`run_bench.py` drives the `bench` job in `.github/workflows/bench.yml`
(docs/PLAN.md D-TL-78 #4, D-TL-80 #2, D-TL-87 #2, D-TL-75 #3 as amended by
CON-93, CON-53/T-039; restored in-repo by CON-82).
It runs `tests/bench/test_bench_near_cap.py` and `tests/bench/test_benchmarks.py`
with `-m "timing and not network" -rs`, `CD_BENCH=1` and `CD_BENCH_REQUIRE=1`,
and reads pytest's JUnit XML. The job fails if no test ran or any test was
skipped. A near-cap set whose only problem is exactly one of its 5 runs over
the ceiling (1.60x its same-run empty-ignore baseline, under a 10 s absolute
guard) is re-run once by itself, and every run of that re-run must pass; any
other failure, or a set that fails twice, fails the job. CLI benchmark failures
(AC-N2.x, AC-E.12) are never re-run. When `CD_BENCH_RECORD_ONLY=1` (used by
the workflow on non-PR events), pytest adds
`-k "not test_ac_n2_3_regression_gate"`, so those runs record their artifacts
without needing a baseline of their own. Only `main` schedule and `main`
workflow_dispatch runs are baseline history: the bench push trigger is
`release/develop` only, and the resolver filters `head_branch == main`, so
push runs record artifacts but never populate the baseline. Limits and run
counts stay in `tests/bench`. Standard library only.

## Benchmark regression baseline (CON-53/T-039)

`bench_baseline.py` resolves the AC-N2.3 baseline from artifacts instead of
checking in moving numbers. On pull requests the bench workflow runs:

```bash
python scripts/ci/bench_baseline.py resolve \
  --repo "${GITHUB_REPOSITORY}" --workflow bench.yml --branch main \
  --output "${RUNNER_TEMP}/bench/baseline.json" --allow-insufficient
```

The script lists successful completed `bench.yml` runs on `main` from
`schedule` or `workflow_dispatch`, downloads each run's
`bench-results-<run_id>-<run_attempt>` artifact through read-only `gh api`
calls, and takes the 5 newest usable runs. (The bench workflow's `push` trigger
is `release/develop` only, so push runs never populate the main baseline.)
A run is usable only when its artifact contains both
`results-1/b10k-bench-pr.json` and `results-1/b500-bench-pr.json` from
`tests/bench/benchlib.py::write_results`, and both validate: profile and
`head_ref == "bench-pr"`, `seed == 20261112`, `script_sha256` equal to the
current `tools/gen_bench_repo.py` hash, `benchmarked_commit` (from
`CD_BENCH_COMMIT`, the actual checked-out commit) a 40-character lowercase
hex SHA equal across both profiles, exactly 5 positive finite `wall_s`
values, `median_s` matching their median (within 0.001 s rounding), 5 complete
I-12 stage maps, and non-empty `refs`. Newer runs with missing, expired,
malformed or mismatched artifacts are listed in `provenance.skipped_runs` with
the reason, and older usable runs fill the five slots. Every accepted run
records its run ID, attempt, workflow `head_sha`/head branch event, timestamp,
artifact ID/name, the `benchmarked_commit` actually checked out (on the
nightly schedule that is `release/develop`, which can differ from the
workflow run's `main` head), and the per-profile medians/wall times in
`provenance.runs`.

The output document (`schema: conventiondrift-bench-baseline/1`) has top-level
`b10k` and `b500` lists of the 5 main-run medians, oldest to newest, plus the
provenance. `tests/bench/benchlib.py::load_baseline` accepts this document and
the original minimal `{"b10k": [...], "b500": [...]}` hook. If fewer than 5
usable main runs exist (including before the first five main runs after this
workflow is promoted, or when artifacts from the last 14 days expired), the
document is still written with `status: "insufficient"`, empty profile lists
and a `provenance.reason`; the regression test then fails closed with that
reason while the rest of the benchmark job still runs. Without
`--allow-insufficient` the CLI exits 1 instead of 0. No token is accepted as
an argument or printed; `gh` uses its normal environment (`GH_TOKEN` is set
from the workflow's automatic token for that read-only step).

To inspect the current history manually (read-only; writes only the local
output file):

```bash
gh auth status
python scripts/ci/bench_baseline.py resolve \
  --repo SangeethNallamilli/conventiondrift --workflow bench.yml --branch main \
  --output /tmp/con53-baseline.json --allow-insufficient
```

After this change merges and is promoted to `main`, the first five successful
`main` runs (`workflow_dispatch` on `main` or the nightly schedule) populate
the baseline; the PR job fails closed until then. The bench job stays out of
the required `ci` aggregate until RD adds it after 5 green hosted runs
(D-TL-87 #3).
