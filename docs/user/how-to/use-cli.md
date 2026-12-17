# Use the command line

The `conventiondrift` command runs the same analysis as the Action without posting comments or uploading SARIF.

## Install from a checkout

The package is not on PyPI yet. From the repository checkout, with Python 3.11 or newer and Git 2.30 or newer:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
conventiondrift --version
```

## Commands

| Command | Use it for |
|---|---|
| `conventiondrift scan --repo PATH` | Scan the working tree as it is now, including uncommitted and untracked files. Report and summary, never a comment; verdicts never fail the run. |
| `conventiondrift check --repo PATH --base REV --head REV` | Compare the head against the merge-base of base and head. |
| `conventiondrift check --repo PATH` | Head-only report when no revisions are given; writes the selected report and summary, no comment or annotations, and exits 0. |
| `conventiondrift suggest-precedence` | Print a one-sentence recommendation and where to place it; reads no repository and writes nothing. |

`--base` and `--head` must be given together; giving only one is a usage error.

## Output options

- `--format text` prints a plain-text report (default). `--format json` prints the I-9 JSON report. `--format sarif` prints a SARIF 2.1.0 log.
- `--output FILE` writes the selected format to `FILE` as well as stdout. For JSON, `--output` is written through a temporary file and renamed into place only after the full document is written.
- `--comment-out FILE` writes the exact raw Markdown comment body, including its identification line, in compare mode when a comment exists. Head-only and scan modes post nothing and write no comment file; a compare run with no finding and no fixes and no previous comment writes no comment file.
- `--summary-out FILE` writes the job-summary Markdown.
- `--previous-comment FILE` gives the path of an earlier comment body. Like the Action, a compare run with no new findings but an earlier comment updates it to the resolved text. A missing path is a usage error (exit 2).
- `--exclude GLOB` may be repeated. When given, it replaces the default excludes.
- `--config FILE` selects a config file; default is `.conventiondrift.yml` at the repository root.
- `--history-days N` sets the recent window, 1 to 3650.
- `--fail-on none|new-stale|any-stale` sets the gate. An explicit flag beats the config file.
- `--allow-internal-errors` lets a best-effort CLI run exit 0 when an internal error was recorded and `fail-on` is `none`. It does not lower exit 3 in a gating mode.

## Exit statuses

`0` success or gate not met; `1` the configured gate was met; `2` usage error; `3` internal error (3 beats 1); `4` refused trigger (`pull_request_target`, Action only). A head-only run never fails on verdicts. See [I-4 Exit status](../reference/i-4-exit-status.md).

## Examples

Compare a pull request and keep every output:

```sh
mkdir -p out
conventiondrift check --repo . --base origin/main --head HEAD \
  --format json --output out/report.json \
  --comment-out out/comment.md --summary-out out/summary.md
```

Scan the working tree and print plain text:

```sh
conventiondrift scan --repo . --format text
```

Fail a local run only on new Stale findings:

```sh
conventiondrift check --repo . --base origin/main --head HEAD --fail-on new-stale
```

Usage errors print the synopsis and one `conventiondrift: error: <message>` line to stderr, leave stdout empty, and write no output files.
