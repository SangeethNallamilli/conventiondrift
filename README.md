# conventiondrift

conventiondrift checks whether a Python codebase still follows the rules written in its AI agent instruction files, such as `AGENTS.md` and `CLAUDE.md`. On each pull request it reports where code changes made a written rule stale, posts a review comment and annotations, writes a job summary and a SARIF report, and can fail the check when configured to do so.

It is a static checker: it parses repository files as data and never runs or imports your code.

Longer user documentation, including one page per checker, how-to guides and the full stable reference, starts at [docs/user/index.md](docs/user/index.md).

## Quickstart

Add this workflow as `.github/workflows/conventiondrift.yml`:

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
      - uses: SangeethNallamilli/conventiondrift@v1
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
```

`GITHUB_TOKEN` is GitHub's automatic token for the workflow run. It is not a repository or organization secret, and there is nothing to create in repository settings.

`v1` is the release tag for the Action. It becomes available when the `v1` release is published; it is not published yet. To try an unreleased revision before then, replace `@v1` with a published branch, tag or full commit SHA from the `conventiondrift` repository.

Open a pull request that changes code governed by a rule in an instruction file, for example `AGENTS.md`. When the workflow finishes you get:

- a single comment on the pull request, updated on later pushes, with each finding and its suggested fix
- inline workflow annotations on the instruction file's lines
- a job summary listing every rule and verdict
- a SARIF file uploaded to GitHub code scanning
- four step outputs: `stale-count`, `new-stale-count`, `report-path` and `sarif-path`

The default `fail-on` is `none`, so findings are reported without failing the check. See [Harden the workflow](#harden-the-workflow) before using `fail-on` as a required gate.

### Permissions

The quickstart requests exactly the permissions the full Action needs:

| Permission | Why it is needed |
|---|---|
| `contents: read` | Read repository files, commits and the instruction files at the pull request base and head. |
| `pull-requests: write` | Find, create or update the conventiondrift comment on the pull request. |
| `security-events: write` | Upload the SARIF report to GitHub code scanning. |

Do not add broader permissions. No other scopes are needed.

### Inputs

| Input | Default | What it does |
|---|---|---|
| `fail-on` | `none` | `none` reports findings without failing the check. `new-stale` fails when the pull request causes a new Stale finding. `any-stale` fails on any Stale rule. Leave it empty to use the config file's value, or `none` if the config does not set one. |
| `comment` | `true` | Create or update the pull request comment. Set to `false` to skip the comment and its lookup. |
| `sarif` | `true` | Write the SARIF report and upload it to code scanning. Set to `false` to skip both. |
| `history-days` | `90` | Length of the recent history window in days, ending at the pull request head commit's date. |
| `paths` | auto-detect | Comma-separated instruction file paths to analyze. Leave empty to find supported instruction files in the repository. |
| `exclude` | default excludes | Comma-separated glob patterns to leave out. When set, this replaces the default excludes; excludes in the config file are added on top. |
| `config` | `.conventiondrift.yml` | Path to the configuration file. Leave empty to use the default root config when it exists. |

Configuration covers thresholds, excludes, enabled checkers and per-rule ignores. An explicit Action input takes precedence over the config file.

### Outputs

| Output | Meaning |
|---|---|
| `stale-count` | Number of Stale rules after this pull request. |
| `new-stale-count` | Number of Stale findings this pull request caused. |
| `report-path` | Path to the JSON report written for this run. |
| `sarif-path` | Path to the SARIF report, or an empty string when `sarif: false`. |

## What it does not do / known limits

- **Python only.** The checkers analyze Python source and package-manager manifests and lockfiles. They do not run, import or execute repository code, and they do not call an AI model.
- **Package manager.** The package-manager checker counts manifest and lockfile evidence, which is usually only 1 to 3 sites per repository. With the default minimum of 5 relevant sites it reports **Insufficient data** in almost every real repository, so it will almost never warn in v1. v1 has no per-checker minimum. For example, a Poetry rule in a repository with only a `[tool.uv]` table in `pyproject.toml` and a `uv.lock` does count `uv.lock` as a contradicting site, but normally has too few sites to reach a warning.
- **Shallow checkout.** `fetch-depth: 1` gives no pull request warnings: GitHub's shallow clone does not contain the base commit and history needed for a before/after comparison. The Action then writes a head-only report to the job summary, with no pull request comment or annotations, and says that `fetch-depth: 0` is needed and that no before/after comparison was made. The quickstart already sets `fetch-depth: 0`.
- **Dependabot and fork pull requests.** Dependabot pull requests get no comment, whatever permissions the workflow grants; the job summary and SARIF report still contain the findings. Pull requests from forks are also read-only and get no comment; annotations and the job summary are still produced.
- **Runner Python.** The Action runs on the runner's preinstalled Python 3.11 or newer and does not download another Python. A file whose syntax is newer than that runner interpreter is listed under skipped files as a syntax error and is not analyzed.
- **Money checker is experimental.** The money checker is off by default. If you enable it in the config file, its results are labelled "experimental".
- **Static name matching.** The checkers match calls by name and do not follow aliases, rebound names or whole-program type information. In v0.1, aliased or rebound calls such as `from logging import info; info()`, `p = print`, or `from builtins import print as p` are not counted as sites. Logging calls are matched by receiver name, so `logger.info(...)` or `log.warning(...)` counts even when the logger comes from a third-party library such as `structlog`; chained calls such as `structlog.get_logger().info()` are not counted because only the `getLogger` factory name is recognized.

## How this compares

The project review recorded in `DECISIONS.md` D-PM-02 states: we did not find a tool that measures, per written rule, how much of a Python codebase follows it and reports only what a pull request changed.

That is the comparison this project makes, and it makes no other comparison, benchmark or superiority claims.

## Security

- **No telemetry.** conventiondrift sends no telemetry. At run time the Action contacts only the GitHub API needed for the pull request comment and SARIF upload, and it makes no other network calls. It does not call AI models or external services.
- **No secrets to add.** Use GitHub's automatic `GITHUB_TOKEN` as in the quickstart. The Action needs no repository or organization secrets, personal access tokens or API keys.
- **Repository code is never executed.** Source files, manifests and lockfiles are parsed as data only.
- **Use `pull_request`, never `pull_request_target`.** The Action refuses `pull_request_target` with exit code 4 and a message that the trigger is not supported.
- **Report vulnerabilities privately.** Please follow [SECURITY.md](SECURITY.md); do not open a public issue for a security problem.

### Harden the workflow

On a `pull_request` event, GitHub runs the workflow file from the pull request's branch. A contributor can therefore weaken or remove the check in their own pull request. Before you rely on conventiondrift as a merge gate:

- Make the conventiondrift check a **required status check** in branch protection.
- Protect `.github/workflows/` with **CODEOWNERS** review, so a pull request cannot change workflow files without a maintainer's approval.
- Use `fail-on: new-stale` or `fail-on: any-stale` only together with those branch-protection controls.

`SECURITY.md` and `THREAT-MODEL.md` describe the security design in more detail.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup, local checks and the pull request workflow. The [Code of Conduct](CODE_OF_CONDUCT.md) describes how to participate in the project.

Every commit needs a `Signed-off-by:` line (DCO). For your first contribution, look for issues labeled `good first issue`.

Report security problems privately as described in [SECURITY.md](SECURITY.md). Never report a vulnerability in a public issue.
