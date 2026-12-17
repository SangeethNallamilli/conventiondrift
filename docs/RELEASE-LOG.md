# RELEASE-LOG.md: Set T sandbox (T-038 / CON-28, T-054 / CON-56)

**Status:** Set T provisioned; official live sandbox run passed 29/29 on `main` at `6bc2a24`.
**Recorded:** 2026-12-17. No secret values or tokens are recorded in this document.

## Sandbox setup

| Resource | State |
|---|---|
| Sandbox account | `SangeethNallamilli` |
| Main repository | Public `SangeethNallamilli/e2e-main`; `main` at `b9cd9f4`; code scanning default setup enabled; Dependabot PR #1 open at head `af5719a`; green `pull_request` run `49926960297` |
| Benchmark repositories | Public `bench-10k` and `bench-500` |
| Fork owner / org | `conventiondrift-forks` |
| GitHub App | `conventiondrift-e2e-bot` (App ID `6251667`), installed on `e2e-main` only (installation ID `193716782`); private key held in the OpenBot Vault |

### Repository variables

| Variable | Value |
|---|---|
| `CD_E2E_SANDBOX_OWNER` | `SangeethNallamilli` |
| `CD_E2E_FORK_OWNER` | `conventiondrift-forks` |
| `CD_E2E_ACTION_REF` | `ec34d79a48764875a5be0d90a5092102f9be65c1` |
| `CD_E2E_TRANSPORT` | `token` |

### Repository secrets

Configured by name only: `CD_E2E_GITHUB_TOKEN` and `CD_E2E_BOT_TOKEN`. Values are never recorded here.

## Official live run

- **Workflow:** `.github/workflows/e2e-sandbox.yml`, event `workflow_dispatch`, manual and opt-in.
- **Commit:** `main` at `6bc2a24`.
- **Run:** [49951271027](https://github.com/SangeethNallamilli/conventiondrift/actions/runs/49951271027), 2026-12-17T01:31-01:56Z.
- **Result:** 29 passed in 1494.90s; 0 skipped, 0 failed, 0 errors.
- **Live check:** `ok: 29/29 live sandbox tests executed with 0 skipped, 0 failed, 0 errors`.
- **JUnit artifact:** `e2e-sandbox-junit` (artifact ID `17071097359`), file `junit-e2e-sandbox.xml`: total=29, passed=29, skipped=0, failed=0, errored=0.

Default CI still excludes `tests/e2e`; the live workflow stays manual `workflow_dispatch` only. Local live runs set `CD_E2E_REQUIRE_LIVE=1` so missing configuration fails instead of skipping.

## Product and driver fixes live-verified

- **CON-104 (AC-N3.5):** PR #208, merged as release/develop `ec34d79`. The `pull_request_target` refusal is emitted on stderr naming `pull_request_target` and "not supported", exits 4, and performs zero writes.
- **CON-105 (AC-N3.10):** PR #208. The job summary shows the escaped hostile rule and causing path verbatim, with no active markup in the rendered comment and plain summary/SARIF.
- **CON-106 (AC-F10.1, AC-N3.3, AC-F6.11):** PR #208. SPEC Appendix A and the pinned template pass GitHub's automatic `GITHUB_TOKEN`; no configured repository or organization secrets are needed and `action.yml` is unchanged.
- **Test drivers:** PR #206 (`1bf7947`) fixed the CON-56 sandbox harness and PR #210 (`18843e7`) filtered GitHub's runner-generated step-failure annotation so the AC-N3.5 driver asserts only product annotations, comments and writes.
- **Promotions:** `1bf7947` to `main` `30fcb2e` (PR #207); `ec34d79` to `main` `11bc845` (PR #209); `18843e7` to `main` `6bc2a24` (PR #211).
- **CI:** release/develop push CI green on `18843e7` (run `49942270252`); `main` push CI green on `6bc2a24` (run `49944845422`).

## Fixture cleanup

Verified after the official run:

- `e2e-main` has only the branches `main` and `dependabot/pip/idna-3.22`, only PR #1 open, and 0 comments.
- Zero `cd-e2e-*` repositories remain under the sandbox user and under `conventiondrift-forks`.
