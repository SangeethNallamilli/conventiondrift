# I-4 Exit status

Both the CLI and the Action entrypoint use the statuses below.

| Status | Meaning | When |
|---|---|---|
| `0` | Success | A run completed and the gate was not met; `fail-on: none` completed, a head-only or scan report completed, `--version` or `--help` was printed, or `suggest-precedence` ran. |
| `1` | `fail-on` gate met | The run completed, an explicit or configured gate applied, and its condition was met: `new-stale` with at least one finding caused by the pull request, or `any-stale` with at least one Stale rule. |
| `2` | Usage error | Unknown flag or subcommand, invalid `--fail-on` or `--format`, non-integer `--history-days`, missing or nonexistent `--repo`, unresolvable explicit revision, `--base` without `--head` or `--head` without `--base`, invalid Action `fail-on` input, or missing `--previous-comment` path. |
| `3` | Internal error | Any component or unexpected error recorded in the report. This includes report, checker, history, Git and output failures. `fail-on` gates findings, never whether the run worked. |
| `4` | Refused trigger | The Action was triggered by `pull_request_target`. It reads nothing from the pull request, posts nothing, writes no outputs and no summary. |

## Precedence

- An internal error (`3`) beats a met gate (`1`): if findings would fail the gate and an internal error also occurred, the exit status is `3`.
- `--version` takes precedence over every other argument: when present anywhere, it prints the version and exits `0` without parsing the rest. `--help` and `-h` print help to stdout, write nothing to stderr and exit `0` when the parser reaches them; a usage error encountered first (for example `check --format bogus --help`) still exits `2`.
- A usage error is decided before analysis: it writes no report, comment, summary or stats files.
- Head-only and scan verdicts never fail the run. Head-only exits `0` in every `fail-on` mode. An internal error in head-only still exits `3`.

## The CLI opt-out

`--allow-internal-errors` is CLI-only. With `fail-on: none` and an internal error recorded, it makes the CLI exit `0` instead of `3`; the internal-error report is still written. In a gating mode (`new-stale` or `any-stale`), the status is still `3`. The Action has no equivalent input or environment switch and always exits `3` on an internal error.

## What is written where

- **CLI usage error:** stdout is empty; stderr is the synopsis line and one final `conventiondrift: error: <message>` line. No output files are written.
- **CLI internal error:** stderr carries one internal-error line naming the component and a fixed message; the normal report is still written to stdout; no traceback, file content or token is printed.
- **Action internal error:** exit `3`, the job summary contains an `## Internal error` section naming the component and a fixed message, and no stack trace, file content or token appears.
- **Refused trigger (exit 4):** stdout is empty; stderr is exactly `` `pull_request_target` is not supported. Nothing was read from the pull request. `` plus a newline; GitHub outputs, step summary and artifacts stay untouched.
- **Gate met (exit 1):** the comment, annotations, summary, SARIF and outputs are produced as normal before the step fails.

The Action step fails for exit `1`, `2`, `3` or `4`; the CLI returns the same numeric status to the caller.
