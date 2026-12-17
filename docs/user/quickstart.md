# Quickstart

This page gets you to a first completed run. A run is complete when a command exits with its documented status and writes the output file the page names.

## 1. Install the command-line tool from a checkout

The package is not published on PyPI yet. Install it from the repository checkout. You need Python 3.11 or newer and Git 2.30 or newer.

```sh
git clone https://github.com/SangeethNallamilli/conventiondrift.git
cd conventiondrift
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
conventiondrift --version
```

On Windows activate the environment with `.venv\Scripts\activate` instead of the `. .venv/bin/activate` line. `conventiondrift --version` prints one line and exits 0.

## 2. Run your first scan

Go to a Git repository that has an instruction file such as `AGENTS.md` and some Python files. Scan the working tree:

```sh
mkdir -p out
conventiondrift scan --repo /path/to/your/repo --format json --output out/report.json --summary-out out/summary.md
```

Record the commit you are looking at:

```sh
git -C /path/to/your/repo rev-parse HEAD
```

A scan writes a report and summary and never posts a comment. Its verdicts never fail the run, so this command exits 0 when it completes and writes `out/report.json` and `out/summary.md`. Open `out/summary.md` for every rule with its verdict and adherence, or `out/report.json` for the machine-readable report described in [I-9 JSON report](reference/i-9-json-report.md).

## 3. Compare two revisions

To measure what a pull request changed, compare its base and head revisions:

```sh
mkdir -p out
conventiondrift check --repo /path/to/your/repo \
  --base origin/main --head HEAD \
  --format json --output out/report.json \
  --comment-out out/comment.md --summary-out out/summary.md
```

`check` compares the head against the merge-base of the two revisions, so commits that landed on the base branch after the branch started are not attributed to the pull request. `--comment-out` writes the exact raw Markdown comment body that the Action would post, including its identification line. If the pull request changed no rule's status, no comment is written.

`check` exits 0 when `fail-on` is `none`, or when the configured gate is not met. It exits 1 when the configured gate is met. See [I-4 Exit status](reference/i-4-exit-status.md) for every code.

## 4. Add the GitHub Action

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

**Not published yet:** `v1` is the release tag for the Action, and it becomes available when the `v1` release is published. Until then, replace `@v1` with a published branch, tag or full commit SHA from the repository.

The workflow requests exactly the permissions conventiondrift needs. Do not add broader permissions. On a pull request that changes code governed by a rule, the run produces:

- one sticky comment, updated on later pushes, with each finding and its suggested fix
- inline annotations on the instruction file's lines
- a job summary listing every rule and its verdict
- a SARIF report uploaded to GitHub code scanning
- four step outputs: `stale-count`, `new-stale-count`, `report-path` and `sarif-path`

The default `fail-on` is `none`, so findings are reported without failing the check. Read [Gate pull requests safely](how-to/gate-prs.md) before using `fail-on` as a required gate.

`fetch-depth: 0` is required for a pull request comparison. A shallow checkout (`fetch-depth: 1`) produces a head-only report and summary with no comment and no annotations.

## 5. Optional: add a precedence sentence

Print a one-sentence recommendation that tells coding agents to follow the existing code when documentation disagrees, and where to place it:

```sh
conventiondrift suggest-precedence
```

It writes no files and always exits 0. See [Suggest precedence](how-to/suggest-precedence.md).
