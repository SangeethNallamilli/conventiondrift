# I-5 Action inputs and outputs

The Action is the composite action in `action.yml`. It runs on a `pull_request` event, reads its settings from inputs, and writes outputs and reports for the workflow run.

## Inputs

| Input | Default | Meaning |
|---|---|---|
| `fail-on` | empty (not set) | `none`, `new-stale` or `any-stale`. Empty uses the base-branch config value in a compare run, or the analyzed tree's config value in head-only mode; `none` when no value is set. |
| `comment` | `true` | Update the pull request comment. `false` skips the comment and its lookup. |
| `sarif` | `true` | Write the SARIF report and, on a writable compare run, upload it to code scanning. `false` skips both and leaves `sarif-path` empty. On a read-only run with `sarif: true`, `results.sarif` is still written and `sarif-path` set, but the upload is suppressed. |
| `history-days` | empty (not set) | Length of the recent history window in days, 1 to 3650. Empty uses the policy-side config value, or 90. |
| `paths` | empty (not set) | Comma-separated repository paths to analyze. Empty auto-detects supported instruction files. A named file outside the default names is checked against the whole repository. |
| `exclude` | empty (not set) | Comma-separated glob patterns to leave out. When set, replaces the default excludes; config excludes are added on top. `.git/` and `node_modules/` are always excluded. |
| `config` | empty (not set) | Path to a config file. Empty uses `.conventiondrift.yml` at the repository root when present. |

An explicit input takes precedence over the config file, and the config file over the built-in defaults. An invalid explicit `fail-on` fails before analysis with exit 2 and names the valid values. An invalid `history-days`, `comment` or `sarif` value gets a note and is ignored: `history-days` falls back to the config value or default, and `comment` or `sarif` falls back to `true`. A `config` or `paths` value that would leave the repository is rejected and listed; a rejected `config` path means defaults apply.

## Outputs

Exactly four step outputs are written:

| Output | Meaning |
|---|---|
| `stale-count` | Number of Stale rules after this pull request. |
| `new-stale-count` | Number of Stale findings this pull request caused. |
| `report-path` | Path to the JSON report written for this run. |
| `sarif-path` | Path to the SARIF report, or an empty string when `sarif: false`. |

No other workflow outputs, environment variables, masks or paths are written for later steps.

## Permissions

The workflow must grant exactly these three permissions, no more and no fewer:

| Permission | Why |
|---|---|
| `contents: read` | Read repository files, commits and instruction files at base and head. |
| `pull-requests: write` | Find, create or update the conventiondrift comment. |
| `security-events: write` | Upload SARIF to GitHub code scanning. |

The Action needs no secrets: use `GITHUB_TOKEN`, GitHub's automatic token for the workflow run. Do not add repository or organization secrets, personal access tokens or API keys.

## Events and runners

- Supported trigger: `pull_request`. It reads the pull request's base and head SHAs from the event, never the merge-ref SHA from the workflow context.
- `pull_request_target` is refused: exit 4, reads nothing from the pull request, writes nothing.
- On a run with no pull request to compare (for example `workflow_dispatch` or a scheduled event without pull-request revisions), there is no comment or annotation; the head-only report and job summary are still written and the run exits 0 when it completes.
- Supported runners: GitHub-hosted Linux x64 runners `ubuntu-latest`, `ubuntu-24.04`, `ubuntu-26.04` and `ubuntu-22.04`. See [Platform notes](../platform-notes.md).
- `actions/checkout` with `fetch-depth: 0` is required for a comparison. A shallow checkout produces a head-only report and summary with no comment and no annotations.
- The Action runs on the runner's preinstalled Python 3.11 or newer and never downloads another Python. A file with syntax newer than that interpreter is listed under skipped files as a `syntax error`.

## Policy source and read-only runs

In a gated compare run (effective `fail-on` is not `none`), policy (thresholds, enabled checkers, config ignores and inline markers) is read from the base-branch tip; an ungated compare run (`fail-on` is `none`) reads policy from the PR head. A gated pull request that changes policy is still judged by base policy and the summary lists the change under "Takes effect after merge". When the Action falls back to head-only mode (for example a shallow checkout, a missing object or no pull request to compare), there is no base side: policy always comes from the analyzed commit, is reported as policy source `head`, and verdicts never fail the run, whatever `fail-on` is set.

A fork pull request, a Dependabot pull request (`dependabot[bot]`) or an event that cannot be read is treated as read-only whatever permissions the workflow grants: no comment write (including duplicate deletes) and no SARIF upload are attempted. The summary says the comment was skipped because the token is read-only; annotations and the summary still report findings, and the `results.sarif` artifact is still written when `sarif: true`. Other bot authors such as `renovate[bot]` and `github-actions[bot]` are treated like ordinary authors when the token has write access.
