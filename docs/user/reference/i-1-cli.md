# I-1 Command-line interface

The `conventiondrift` command is the local interface to the same analysis the Action runs. It never posts a comment and never uploads SARIF.

## Synopsis

```text
conventiondrift --version
conventiondrift check --repo PATH [--base REV --head REV] [options]
conventiondrift scan --repo PATH [options]
conventiondrift suggest-precedence
```

`--version` is handled before any subcommand or option. It prints exactly one line, `conventiondrift <version>`, writes nothing to stderr, exits 0, and reads neither Git nor the repository.

`--help` and `-h` are normal parser options: when parsed, they print help to stdout, write nothing to stderr and exit 0. A usage error encountered before help (for example `check --format bogus --help`) still exits 2. A missing subcommand, an unknown flag or an invalid choice is a usage error with exit 2.

## Commands

- `check --repo PATH --base REV --head REV` runs compare mode: it resolves both revisions and compares head against their merge-base. Giving only one of `--base` and `--head` is a usage error.
- `check --repo PATH` with no revisions resolves `HEAD` and runs a head-only report: it writes the selected report and summary, no comment or annotations, and verdicts never fail the run.
- `scan --repo PATH` walks the working tree, including uncommitted and untracked files. It produces a report and summary only, never a comment, and verdicts never fail the run. `new-stale` can never be met in scan mode and the summary says so.
- `suggest-precedence` reads no repository, takes no options and prints the fixed recommendation, source and example instruction files. It writes no files and exits 0.

## Options for `check` and `scan`

| Option | Meaning |
|---|---|
| `--repo PATH` | Repository path. Required for `check` and `scan`; it must be an existing directory. |
| `--base REV` | Base revision. Must be given together with `--head`. |
| `--head REV` | Head revision. Must be given together with `--base`. |
| `--fail-on VALUE` | `none`, `new-stale` or `any-stale`. Beats the config file. |
| `--format VALUE` | `text` (default), `json` or `sarif`. |
| `--output FILE` | Write the selected report format to `FILE` as well as stdout. |
| `--comment-out FILE` | Write the raw pull request comment body to `FILE` when compare mode renders one. |
| `--summary-out FILE` | Write the job summary Markdown to `FILE`. |
| `--previous-comment FILE` | Path to an earlier raw comment body, used to decide when to update a comment to resolved. A missing path is a usage error (exit 2). |
| `--exclude GLOB` | Exclude glob; repeatable. When given, replaces the default exclude list. |
| `--config FILE` | Config file path. Default: `.conventiondrift.yml` at the repository root. |
| `--history-days N` | Recent window in days, integer 1 to 3650. |
| `--allow-internal-errors` | Best-effort CLI run: exit 0 when an internal error was recorded and `fail-on` is `none`. Still exit 3 in a gating mode. |

An empty or whitespace-only `--fail-on` value is invalid on the CLI: the valid values are exact, lowercase `none`, `new-stale` and `any-stale`.

## Comment-body output

The comment-body option is `--comment-out FILE`. In compare mode, when a comment is rendered, the CLI writes the exact raw UTF-8 Markdown body that the Action posts, byte for byte, with no rendering or normalization. Its first line is the identification line `<!-- conventiondrift:sticky v1 -->`; it ends with one newline. Nothing is written when there is no comment: head-only mode, scan mode, or a compare run with no finding, no fixed rule and no `--previous-comment`. The file is the body used by AC-N4.1's byte-identical determinism check.

`--format` has only three values: `text`, `json` and `sarif`. It does not have a `comment` value.

## Report formats

- `--format text` prints a plain-text report of every rule with its verdict and adherence. It is the default.
- `--format json` prints one I-9 JSON object (see [I-9 JSON report](i-9-json-report.md)). With `--output`, it is written through a temporary file and replaced into place only after the complete document is written.
- `--format sarif` prints a SARIF 2.1.0 log. One result is emitted per PR-caused Stale finding, located at the instruction file and line.

## Usage errors

A usage error writes the relevant synopsis line to stderr followed by one final line `conventiondrift: error: <message>`, leaves stdout empty, exits 2 and writes no report, comment, summary or stats file. Usage errors include: no subcommand, an unknown flag, an invalid `--fail-on` or `--format`, a non-integer `--history-days`, a missing or nonexistent `--repo`, an unresolvable explicit revision, only one of `--base`/`--head`, and a missing `--previous-comment` path. A usage error raised during a gating run still exits 2 and writes no file.

Exit statuses are documented in [I-4 Exit status](i-4-exit-status.md).
