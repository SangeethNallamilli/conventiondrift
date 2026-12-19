# Releasing and standing demos

This file covers the protected release workflow and the standing Project-CI
demonstrations that prove the supply-chain, DCO and benchmark gates fail a bad pull
request and pass a conforming control (T-041 / CON-54; T-037 / CON-63; AC-N3.11,
AC-R.2 and the AC-N2.3 demo).

## Protected release workflow (T-041 / CON-54)

The protected release workflow is `.github/workflows/release.yml` (T-041 / CON-54).
It builds the wheel, sdist and Action archive from one tag, proves all three carry
the same `src/` contents, checks that no test code or fault-injection testkit ships,
signs build provenance, keeps a draft GitHub release and publishes to PyPI only
through trusted publishing after the release gate. `v0.1.0` is tagged at `main`
`987470a8` with a draft GitHub release and verified attestation/artifact evidence; nothing
has been published to PyPI or Marketplace yet, so the PyPI/Marketplace and release-gate
verification side of AC-N3.12, AC-N3.15 and AC-R.9 remains open.

### One-time GitHub and PyPI setup

These are repository/account settings, not workflow inputs. The workflow fails
closed when the first two are missing.

1. **Protect the release tags.** Add a repository ruleset targeting `refs/tags/v*`
   that blocks tag updates and deletions and restricts tag creation to release
   managers. The verify job refuses any tag for which `github.ref_protected` is not
   true, any tag that is not a final `vX.Y.Z`, and any tag whose commit is not on
   `main`.
2. **Create the `release` environment.** In repository Settings -> Environments,
   create `release` with required reviewers (the release gate approver) and limit
   deployment to protected tags matching `v*.*.*`. The PyPI publish job runs in
   this environment; without the approval it never starts.
3. **Configure PyPI trusted publishing.** On PyPI, add a trusted publisher for
   project `conventiondrift`: owner `SangeethNallamilli`, repository
   `conventiondrift`, workflow `release.yml`, environment `release`. Do not create
   a PyPI API token or store a password: the publish job uses OIDC only.

### Version and tag

1. Set `__version__ = "0.1.0"` (the released version) in
   `src/conventiondrift/__init__.py` and update `CHANGELOG.md`; merge that change to
   `main` through the normal PR and nightly-promotion path.
2. Create and push a protected final tag on that exact `main` commit:

   ```bash
   git tag -s v0.1.0 <main-commit-sha> -m "conventiondrift v0.1.0"
   git push origin v0.1.0
   ```

The verify job runs `scripts/ci/build_release.py check-tag`, which requires the tag
to be exactly `v<__version__>` (for example `v0.1.0` matches `0.1.0`; moving tags
such as `v1` are refused).

### What a tag push does (no publication)

`push` of a protected `vX.Y.Z` tag runs four jobs:

- **verify**: protected final tag, commit on `main`, tag matches `__version__`.
- **native**: six runners (`linux-x86_64`, `linux-aarch64`, `macos-x86_64`,
  `macos-arm64`, `windows-x86_64`, `windows-arm64`) each run
  `python scripts/ci/build_release.py stage-native --root . --out <dir>
  --platform <tag>` to build stable-ABI (`Py_LIMITED_API=0x030B0000`, `abi3`)
  walker and report-writer binaries and upload them as `action-native-<tag>`.
- **build**: downloads those native artifacts, installs the hash-pinned build
  lock, and runs `python scripts/ci/build_release.py build --root . --out dist
  --native-dir <downloaded-native> --tag v0.1.0 --commit <sha> --repository
  <owner/repo>`. The reviewed script injects the binaries into the Action
  archive under `native/<platform-tag>/`, proves the three artifacts carry
  byte-identical `src/` payloads, verifies the native-member allowlist, and
  checks `sha256sum -c SHA256SUMS`. The job then attests the wheel, sdist and
  Action archive with `actions/attest-build-provenance` (a Sigstore-signed SLSA
  build provenance attestation naming this repository and `release.yml`). The
  signed bundle is kept as `attestation.json`; the run artifacts are uploaded as
  `release-artifacts`.
- **draft-release**: creates (or refreshes, only if still a draft) a **draft**
  GitHub release carrying the wheel, sdist, Action archive, `SHA256SUMS`,
  `release-manifest.json` and `attestation.json`.

The tag push never publishes the GitHub release and never uploads to PyPI. Nothing
in the build is published before the release gate.

### Verify the artifacts

Download the draft release assets (or the `release-artifacts` artifact from the
run), then verify the checksums and the signed provenance. `gh attestation verify`
checks the Sigstore signature and prints the SLSA provenance, including the
repository and workflow (`release.yml`) that built the artifact.

```bash
mkdir -p release-assets
gh release download v0.1.0 --repo SangeethNallamilli/conventiondrift \
  --pattern '*' --dir release-assets
(cd release-assets && sha256sum -c SHA256SUMS)

gh attestation verify release-assets/conventiondrift-0.1.0-*.whl \
  --repo SangeethNallamilli/conventiondrift
gh attestation verify release-assets/conventiondrift-0.1.0.tar.gz \
  --repo SangeethNallamilli/conventiondrift
gh attestation verify release-assets/conventiondrift-action-0.1.0.zip \
  --repo SangeethNallamilli/conventiondrift
```

`release-manifest.json` records the version, tag, commit, repository, the canonical
`source_tree_sha256`, each artifact's own SHA-256 and the `action_native` list of
injected native members with their SHA-256 hashes. The build script proved that the
wheel, sdist and Action archive each contain byte-identical `src/` payloads
matching the tagged checkout, and that none contains a `tests/` path,
`conventiondrift_testkit` or the fault-injection seam identifiers
(`InjectedFault`, `FaultyComponent`, `REPLACEABLE_PARTS`, `replace_checker`,
`make_components`, `components_class`). The Action archive contains only
`action.yml`, `entry/`, `src/` and the allowlisted `native/<platform-tag>/` members;
the native binaries live outside `src/`, so the source hash parity is unchanged.

The complete member list of the wheel and sdist is also allowlisted, not just the
`conventiondrift/` payload. A wheel may contain only the `conventiondrift/` package
files, the optional compiled native modules `conventiondrift/_native_walk<extension-
suffix>` and `conventiondrift/_native_report<extension-suffix>` (built from the
shipped `_native_walk.c` / `_native_report.c` by `setup.py`), plus
`conventiondrift-<version>.dist-info/{METADATA,WHEEL,entry_points.txt,
top_level.txt,RECORD,licenses/LICENSE,licenses/src/conventiondrift/_vendor/LICENSE}`.
With a compiler the wheel is stable-ABI `cp311-abi3-<platform>`; if no compiler is
available the optional extension is skipped and the wheel is `py3-none-any` with the
pure-Python fallback. An Action archive may carry only the source entries above plus,
for each of the six platform tags (`linux-x86_64`, `linux-aarch64`, `macos-x86_64`,
`macos-arm64`, `windows-x86_64`, `windows-arm64`), exactly
`native/<tag>/_native_walk.abi3.so`, `native/<tag>/_native_report.abi3.so` and
`native/<tag>/_native_parse.abi3.so` on Unix or the matching `.pyd` files on Windows; missing,
partial, extra, empty or non-allowlisted native members are rejected. An sdist may
contain only `conventiondrift-<version>/{LICENSE,PKG-INFO,
README.md,pyproject.toml,setup.cfg,setup.py}`, `conventiondrift-<version>/src/
conventiondrift.egg-info/{PKG-INFO,SOURCES.txt,dependency_links.txt,entry_points.txt,
top_level.txt}` and `conventiondrift-<version>/src/conventiondrift/...` (including
`_native_walk.c`/`.pyi`, `_native_report.c`/`.pyi` and `_native_parse.c`/`.pyi`). Any other file (for example a top-level
`sitecustomize.py`, an extra module, or a second top-level directory) is rejected
before anything is signed or released.

### Release gate and PyPI publish

Do not publish until the release gate in `docs/GATES.md` has been recorded as
passed on the release candidate. Publishing is deliberately a second, manual
action:

1. Approve the release gate in the release record (date, commit/tag, approver,
   evidence), including the QA soak and security sign-off.
2. Dispatch the release workflow with a manual `workflow_dispatch` on the protected
   tag and `publish=true`:

   ```bash
   gh workflow run release.yml --repo SangeethNallamilli/conventiondrift \
     --ref v0.1.0 -f publish=true
   ```

   A dispatch without `publish=true` only rebuilds and refreshes the draft; it does
   not publish to PyPI.
3. Approve the `release` environment deployment in GitHub Actions. This is the
   environment gate; the job waits for it.
4. The dispatch re-runs verify, build and attest, refreshes the draft GitHub
   release from that same run's artifacts, verifies `SHA256SUMS`, stages only the
   wheel and the sdist, and runs `pypa/gh-action-pypi-publish` with OIDC trusted
   publishing and PEP 740 attestations. There is no password, no API token and no
   repository secret in the workflow.
5. Verify the published files with the commands above against the refreshed draft
   release, then un-draft the GitHub release (or keep it as evidence). The
   `conventiondrift` Marketplace listing and `v0.1.0` launch items remain manual
   release-gate work.

### Packaged files and limits

- The wheel and sdist are built offline in a temp copy of the checkout with only
  the hash-pinned build lock; the sdist is not stripped, because the same
  `src/`-match and packaging checks run against it and the Action archive.
- The Action archive is a deterministic zip of the tagged `action.yml`, `entry/`,
  `src/` and `native/<platform-tag>/`; the release tag itself is the Action ref
  users pin. `action.yml` is unchanged and still has no pip/build/setup step
  (T-030). Instead, the release workflow prebuilds the three stable-ABI extensions
  on six OS/architecture runners and injects them under `native/<platform-tag>/`.
  `entry/cd_action.py` validates that the directory for the current platform is a
  real non-symlink directory under the resolved Action root containing exactly the
  three expected non-symlink binary files, then appends it to
  `conventiondrift.__path__` before `action.main()`. Missing, unsupported,
  incomplete or symlinked native layouts are ignored and the pure-Python fallback
  runs, so the Action still works on platforms not in the release matrix.
- The workflow runs only on protected final tags and manual dispatches on a tag;
  it never runs on pull requests and never uses `pull_request_target` or
  `workflow_run`.
- The release-time evidence for AC-N3.12 (signature/provenance verification), the
  released-artifact half of AC-N3.15 and AC-R.9 (tag, PyPI/Marketplace or parked
  STATUS.md) still has to be recorded against the real `v0.1.0` artifacts.

## Standing failing-PR demos (T-037 / CON-63)

Every demo and every passing control is a **standing PR into `release/develop` that must
never be merged**. They are labelled `do-not-merge`; failing demos also carry `ci-demo`, and
passing controls carry `ci-demo-control`. The PR body repeats **DO NOT MERGE** and names the
expected check result.

| Traceability phrase | Branch / standing PR | Labels | Expected result | What it introduces / demonstrates |
|---|---|---|---|---|
| ci-demo PR 'action pin' | [`ci-demo/action-pin` (#233)](https://github.com/SangeethNallamilli/conventiondrift/pull/233) | `ci-demo`, `do-not-merge` | `pin-lint` fails; required `ci` fails | Adds a `workflow_dispatch`-only workflow using the GitHub-owned `actions/checkout` by mutable tag (`@v4`), which is not a 40-character SHA. The workflow is never triggered by a PR, and the only action it names is GitHub-owned. |
| ci-demo PR 'action pin control' | [`ci-demo/action-pin-control` (#234)](https://github.com/SangeethNallamilli/conventiondrift/pull/234) | `ci-demo-control`, `do-not-merge` | all required checks pass | The same untriggered workflow with `actions/checkout` pinned to a full 40-character commit SHA and a version comment. |
| ci-demo PR 'dependency pin' | [`ci-demo/dependency-pin` (#235)](https://github.com/SangeethNallamilli/conventiondrift/pull/235) | `ci-demo`, `do-not-merge` | `lockfile` fails; required `ci` fails | Appends unpinned `requests` to `requirements/mutation.in`. The `lockfile` job's uv compile compare no longer matches `requirements/mutation.txt`. PR jobs never install `requirements/mutation.in` (and the mutation lock is schedule/report-only), so the introduced dependency is never installed; no installed lockfile is edited. |
| ci-demo PR 'dependency pin control' | [`ci-demo/dependency-pin-control` (#236)](https://github.com/SangeethNallamilli/conventiondrift/pull/236) | `ci-demo-control`, `do-not-merge` | all required checks pass | Appends a comment-only line to `requirements/mutation.in`; the compiled lock stays identical, so `lockfile` passes. |
| ci-demo PR 'DCO' | [`ci-demo/dco` (#237)](https://github.com/SangeethNallamilli/conventiondrift/pull/237) | `ci-demo`, `do-not-merge` | `dco` fails; required `ci` fails | Adds `ci-demo/dco.txt` in a commit with no `Signed-off-by:` trailer; `scripts/ci/check_dco.py` rejects the PR commit range. |
| ci-demo PR 'DCO control' | [`ci-demo/dco-control` (#238)](https://github.com/SangeethNallamilli/conventiondrift/pull/238) | `ci-demo-control`, `do-not-merge` | all required checks pass | Adds the same `ci-demo/dco.txt` in a commit carrying `Signed-off-by:`. |
| ci-demo PR 'benchmark slowdown' | [PR #244](https://github.com/SangeethNallamilli/conventiondrift/pull/244) from branch `t-n2.3/benchmark-slowdown` at exact head `3a38ea79c59495ac2157425caa0218aa7da99b63` (title: "ci-demo: benchmark slowdown (expected bench regression failure, DO NOT MERGE)") | `ci-demo`, `do-not-merge` | `bench` regression gate is expected to fail once a main baseline exists (the bench workflow is non-blocking until RD promotes it after 5 green hosted runs; required `ci` is unaffected) | The deliberate production-code slowdown branch authored by T-N2.3/CON-60, measured by T-039 against the last 5 successful main-run medians. T-037 authors no code on that branch; it only opens and labels the standing PR. PR #244 is OPEN and must never be merged; its first bench run failed closed on an insufficient baseline, so the slowdown regression is not yet demonstrated. |

The controls differ from their failing peers in exactly one property (pin vs unpinned, comment
vs dependency, signed vs unsigned), so a green control next to a red demo shows the gate is
selective rather than broken.

### Creation and maintenance

`scripts/ci/demo_prs.py` is the dry-run-by-default creator:

```bash
# Plan only: no network calls, no tokens required.
python3 scripts/ci/demo_prs.py

# Create missing labels, branches, commits, PRs and PR labels (idempotent; requires approval):
python3 scripts/ci/demo_prs.py --apply \
  --author-name "SangeethNallamilli" \
  --author-email "355671903+SangeethNallamilli@users.noreply.github.com"
```

The T-N2.3/CON-60 benchmark branch is `t-n2.3/benchmark-slowdown`; passing `--benchmark-branch t-n2.3/benchmark-slowdown` opened standing PR #244 from that existing branch and left it untouched. The script:

- creates only missing labels (`ci-demo`, `ci-demo-control`, `do-not-merge`), branches and PRs,
  and reads every page of existing labels before deciding which are missing;
- leaves an existing branch completely untouched (no force-push, update, reset or deletion);
- adds only missing labels to an existing open PR and never edits or closes it;
- never merges, never touches `main` or `release/develop`, and never prints a token;
- makes the two N3.11 demos safe even if Actions were triggered: the action-pin workflow is
  `workflow_dispatch` only and names only a GitHub-owned action, and the dependency-pin demo
  changes only `requirements/mutation.in`, which no PR job installs.

**Current status (2026-12-17):** with approval, `scripts/ci/demo_prs.py --apply` created the
labels `ci-demo`, `ci-demo-control`, `do-not-merge`, the six action-pin, dependency-pin and
DCO demo/control branches and PRs #233-#238 listed above, and the benchmark-slowdown standing
PR #244. PR #244 is OPEN and must never be merged; its title is "ci-demo: benchmark slowdown
(expected bench regression failure, DO NOT MERGE)", it comes from branch
`t-n2.3/benchmark-slowdown` at exact head `3a38ea79c59495ac2157425caa0218aa7da99b63`, and it
carries labels `ci-demo` and `do-not-merge`. On that exact head, required CI run
`50105060547` completed successfully. Bench run `50105060260` completed with failure but did
not complete the regression comparison: the baseline resolver reported 0 usable successful
main runs (needs 5) and the pytest timing run was canceled, so the deliberate slowdown is not
yet demonstrated by a completed hosted regression run. At the time of that PR #244 run the
baseline was pending; it was later populated by five successful `main` bench runs and the
regression gate passed in hosted bench run `50257807816` attempt 2 at `0412be83`
(`docs/PERFORMANCE.md`). Expected check outcomes must still be recorded from fresh runs on
each PR's exact head (and run IDs added here) before the demo evidence is marked complete;
the earlier runs below were later cancelled.

**Gate bug found by the action-pin demo:** PR #233's first `pin-lint` run passed because
`scripts/ci/check_action_pins.py` matched `uses:` only at the start of a line and skipped the
standard `- uses:` step form. This branch fixes the lint to also catch quoted `uses` keys and
YAML flow mappings, with regression tests in `tests/release/test_check_action_pins.py`; once
the fix lands on `release/develop`, PR #233 must be re-run on its exact head and is expected
to fail `pin-lint` while control PR #234 stays green.

**First-run job observations (2026-12-17, exact PR heads):** all six workflow runs below were
later cancelled, so none is a current gate result; the controls' overall `ci` aggregate is red
even though their named jobs reported before cancellation. After this branch lands, rerun each
PR on its exact head and replace these run IDs with the fresh runs.

| Demo / control | Job | Named job result before cancellation | Cancelled CI run |
|---|---|---|---|
| ci-demo PR 'dependency pin' (#235) | `lockfile` | **fail** (expected) | [49978972971](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/49978972971) |
| ci-demo PR 'dependency pin control' (#236) | `lockfile` | pass (expected); aggregate `ci` not green | [49978983374](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/49978983374) |
| ci-demo PR 'DCO' (#237) | `dco` | **fail** (expected) | [49978994869](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/49978994869) |
| ci-demo PR 'DCO control' (#238) | `dco` | pass (expected); aggregate `ci` not green | [49979006012](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/49979006012) |
| ci-demo PR 'action pin control' (#234) | `pin-lint` | pass (expected); aggregate `ci` not green | [49978959989](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/49978959989) |
| ci-demo PR 'action pin' (#233) | `pin-lint` | passed on the first run **before** this gate fix; cancelled; rerun expected to fail | [49978945761](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/49978945761) |

**Benchmark-slowdown PR #244 run observations (2026-12-17, exact head `3a38ea79c59495ac2157425caa0218aa7da99b63`):**

| Demo / PR | Workflow run | Result | What it showed |
|---|---|---|---|
| ci-demo PR 'benchmark slowdown' (#244) | required CI [50105060547](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/50105060547) | **success** | required `ci` and `dco` passed; expected because the `bench` workflow is non-blocking |
| ci-demo PR 'benchmark slowdown' (#244) | bench [50105060260](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/50105060260) | **failure, not the regression comparison** | baseline resolver reported 0 usable successful main runs (needs 5) and the pytest timing run was canceled; the deliberate slowdown was not yet demonstrated at that run. The baseline is now ready from five successful main runs and the regression gate passed in hosted bench run `50257807816` attempt 2 at `0412be83` (`docs/PERFORMANCE.md`) |

### What to check after creation

For each pair, confirm the named job result on the PR's exact head and record the run IDs in
the release/demo log:

- action pin: `pin-lint` red on `ci-demo/action-pin`, green on `ci-demo/action-pin-control`;
- dependency pin: `lockfile` red on `ci-demo/dependency-pin`, green on the control;
- DCO: `dco` red on `ci-demo/dco`, green on the control;
- benchmark slowdown: B10k/B500 run on the PR and the N2.3 regression gate reports the
  deliberate slowdown on `bench` (a required `ci` failure only after RD promotes bench).
  PR #244's required CI passed, but its bench run failed closed because there were 0 usable
  main baseline runs (needs 5) and the timing run was canceled, so the slowdown regression
  still awaits 5 successful main bench runs.
