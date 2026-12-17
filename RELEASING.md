# Releasing conventiondrift

The protected release workflow is `.github/workflows/release.yml` (T-041 / CON-54).
It builds the wheel, sdist and Action archive from one tag, proves all three carry
the same `src/` contents, checks that no test code or fault-injection testkit ships,
signs build provenance, keeps a draft GitHub release and publishes to PyPI only
through trusted publishing after the release gate. No release has been tagged or
published yet: AC-N3.12, AC-N3.15 and AC-R.9 remain release-time checks.

## One-time GitHub and PyPI setup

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

## Version and tag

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

## What a tag push does (no publication)

`push` of a protected `vX.Y.Z` tag runs three jobs:

- **verify**: protected final tag, commit on `main`, tag matches `__version__`.
- **build**: installs the hash-pinned build lock, runs
  `python scripts/ci/build_release.py build --root . --out dist --tag v0.1.0
  --commit <sha> --repository <owner/repo>`, verifies `sha256sum -c SHA256SUMS`,
  then attests the wheel, sdist and Action archive with
  `actions/attest-build-provenance` (a Sigstore-signed SLSA build provenance
  attestation naming this repository and `release.yml`). The signed bundle is kept
  as `attestation.json`; the run artifacts are uploaded as `release-artifacts`.
- **draft-release**: creates (or refreshes, only if still a draft) a **draft**
  GitHub release carrying the wheel, sdist, Action archive, `SHA256SUMS`,
  `release-manifest.json` and `attestation.json`.

The tag push never publishes the GitHub release and never uploads to PyPI. Nothing
in the build is published before the release gate.

## Verify the artifacts

Download the draft release assets (or the `release-artifacts` artifact from the
run), then verify the checksums and the signed provenance. `gh attestation verify`
checks the Sigstore signature and prints the SLSA provenance, including the
repository and workflow (`release.yml`) that built the artifact.

```bash
mkdir -p release-assets
gh release download v0.1.0 --repo SangeethNallamilli/conventiondrift \
  --pattern '*' --dir release-assets
(cd release-assets && sha256sum -c SHA256SUMS)

gh attestation verify release-assets/conventiondrift-0.1.0-py3-none-any.whl \
  --repo SangeethNallamilli/conventiondrift
gh attestation verify release-assets/conventiondrift-0.1.0.tar.gz \
  --repo SangeethNallamilli/conventiondrift
gh attestation verify release-assets/conventiondrift-action-0.1.0.zip \
  --repo SangeethNallamilli/conventiondrift
```

`release-manifest.json` records the version, tag, commit, repository, the canonical
`source_tree_sha256` and each artifact's own SHA-256. The build script proved that
the wheel, sdist and Action archive each contain byte-identical `src/` payloads
matching the tagged checkout, and that none contains a `tests/` path,
`conventiondrift_testkit` or the fault-injection seam identifiers
(`InjectedFault`, `FaultyComponent`, `REPLACEABLE_PARTS`, `replace_checker`,
`make_components`, `components_class`). The Action archive contains only
`action.yml`, `entry/` and `src/`.

The complete member list of the wheel and sdist is also allowlisted, not just the
`conventiondrift/` payload. A wheel may contain only the `conventiondrift/` package
files plus `conventiondrift-<version>.dist-info/{METADATA,WHEEL,entry_points.txt,
top_level.txt,RECORD,licenses/LICENSE,licenses/src/conventiondrift/_vendor/LICENSE}`;
an sdist may contain only `conventiondrift-<version>/{LICENSE,PKG-INFO,README.md,
pyproject.toml,setup.cfg}`, `conventiondrift-<version>/src/conventiondrift.egg-info/
{PKG-INFO,SOURCES.txt,dependency_links.txt,entry_points.txt,top_level.txt}` and
`conventiondrift-<version>/src/conventiondrift/...`. Any other file (for example a
top-level `sitecustomize.py`, an extra module, or a second top-level directory) is
rejected before anything is signed or released.

## Release gate and PyPI publish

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

## Packaged files and limits

- The wheel and sdist are built offline in a temp copy of the checkout with only
  the hash-pinned build lock; the sdist is not stripped, because the same
  `src/`-match and packaging checks run against it and the Action archive.
- The Action archive is a deterministic zip of the tagged `action.yml`, `entry/`
  and `src/`; the release tag itself is the Action ref users pin.
- The workflow runs only on protected final tags and manual dispatches on a tag;
  it never runs on pull requests and never uses `pull_request_target` or
  `workflow_run`.
- The release-time evidence for AC-N3.12 (signature/provenance verification), the
  released-artifact half of AC-N3.15 and AC-R.9 (tag, PyPI/Marketplace or parked
  STATUS.md) still has to be recorded against the real `v0.1.0` artifacts.
