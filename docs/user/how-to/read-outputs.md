# Read the outputs

A run can produce a pull request comment, workflow annotations, a job summary, a SARIF report, step outputs and CLI report formats. They all come from the same result.

## Pull request comment

One sticky comment carries the findings. On later pushes the same comment is updated; a pull request never has more than one conventiondrift comment. The first line is the identification line `<!-- conventiondrift:sticky v1 -->`, which is not visible when GitHub renders Markdown. The next line is a heading such as "this PR makes 1 agent rule stale" or, when everything is fixed, "resolved, this PR no longer changes any agent rule's status".

Each warning finding has a fenced block with:

- the rule file, line and text
- the before and after adherence counts, and the causing files
- one sentence on why the rule matters
- a suggested fix when a replacement can be generated, a tie note when two alternatives tie, or "Consider removing or rewriting this rule." for a prohibition-only rule

A fixed rule appears under a heading containing "fixed" with no warning marker and no annotation. The last non-empty line is a count line such as `1 rule changed status · 8 unchanged · details in the job summary`. A comment over 65,536 characters keeps whole entries only and says how many more findings are in the job summary. See [I-3 Pull request comment](../reference/i-3-comment.md).

## Annotations

Each warning finding gets a warning annotation at the instruction file and line, capped at 10 finding annotations per step. The summary states how many findings were not annotated. Annotations contain the rule text as plain text.

## Job summary

The job summary lists every rule with its verdict, overall and recent adherence, and sections for:

- **Rules:** every evaluated rule, with head and base verdicts in compare mode
- **Not verifiable:** rules no checker could map or that tied
- **Skipped files:** files skipped with a reason (syntax error, not decodable, binary, size limit, symlink, outside repository, special file, cap exceeded, walk limit, manifest parse error, unsupported path, unreadable)
- **Ignored:** rules ignored by config or an inline marker
- **Conflicting rules:** rules in overlapping scopes that prefer different options
- **Removed** and **Excluded:** rules deleted by the pull request, or dropped by policy
- **Notes:** invalid config values, rejected paths, unattached markers, disabled checkers
- **Takes effect after merge:** policy changes a gated pull request makes
- **Head-only report:** when there was no comparison, with the reason, analyzed commit, `fetch-depth: 0` hint and a statement that gating was not applied

It also shows the recent-window anchor, analyzer Python version, policy source, pre-existing stale rule count and any internal error section.

## SARIF and step outputs

With `sarif: true` the Action writes a SARIF 2.1.0 report artifact. On a writable compare run it also uploads the report to GitHub code scanning; on a read-only run (fork pull request, Dependabot pull request or unreadable event) it still writes `results.sarif` and sets `sarif-path`, but no upload is attempted. Each PR-caused Stale finding is one SARIF result at the instruction file and line. With `sarif: false`, no file is written, nothing is uploaded and `sarif-path` is empty.

The Action writes exactly four step outputs: `stale-count` (all Stale rules after the pull request), `new-stale-count` (Stale findings caused by the pull request), `report-path` (JSON report path) and `sarif-path` (SARIF path or empty).

## CLI formats

`--format text` prints a plain-text report; `--format json` prints the I-9 report; `--format sarif` prints SARIF. `--output FILE` saves the chosen report. `--comment-out FILE` saves the raw comment Markdown in compare mode and `--summary-out FILE` saves the job summary. See [I-9 JSON report](../reference/i-9-json-report.md).
