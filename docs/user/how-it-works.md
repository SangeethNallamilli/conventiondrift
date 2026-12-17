# How it works

conventiondrift answers one question on each pull request: did this change make a written rule in an instruction file stale? It reads files as data and never executes repository code.

New here? Run the [Quickstart](quickstart.md) first. For exact flags, config keys and output shapes, use the [Full reference](reference/index.md).

## The pipeline

1. **Find instruction files.** It looks for the supported instruction files in the repository, or uses the files named by `paths`. See [Instruction file discovery](#instruction-file-discovery).
2. **Extract rules.** It splits instruction files into sentences and bullets, recognizes imperative rule shapes, normalizes them, maps each to a checker and drops duplicates and conflicts. Inline ignore markers are attached to the rule they precede or share a line with.
3. **Analyze Python code.** It parses Python files into syntax trees and calls each enabled checker on the relevant nodes. It also reads package-manager manifests and lockfiles. Files that cannot be read or parsed are listed as skipped, never treated as an error.
4. **Measure adherence.** For each rule, the checker's sites in the rule's scope are counted. A site either follows the rule or contradicts it. `overall adherence = following sites / relevant sites`. `recent adherence` uses only sites whose line was added or changed inside the recent window.
5. **Assign a verdict.** Default thresholds: Holds at 80% or more; Stale when overall and recent adherence are both below 20%; Migrating when overall is below 50% and recent is 70% or more; everything else is Contested. Fewer than 5 relevant sites gives Insufficient data. A rule that no checker can map gives Not verifiable.
6. **Compare base and head.** In `check` mode and in the Action, the base is the merge-base of the head and the base-branch tip. The recent window ends at the pull request head commit's date and uses the same `history-days` length on both sides. A rule becomes a warning finding only when the pull request itself caused the change:
   - **Case 1, made stale by code:** the rule was not Stale at base and is Stale at head, with code changes causing it.
   - **Case 2, stale rule added:** the pull request adds a rule that is already Stale at head.
   - **Case 3, fixed:** the rule was Stale at base and now Holds at head. This is shown as a confirmation, not a warning.
   - Rules that were already Stale at both sides are pre-existing: counted in the summary, not in the comment.
7. **Render outputs.** One `Result` feeds the pull request comment, annotations, job summary, SARIF, JSON report and text report. Outputs are deterministic: no wall-clock timestamp, no absolute path, sorted keys and lists, and repository text is treated as data, not markup.

## Instruction file discovery

By default, these paths are recognized:

- `AGENTS.md`, `AGENT.md`, `AGENTS.override.md`, `CLAUDE.md`, `CLAUDE.local.md` and `GEMINI.md` at any depth
- `.cursorrules` at the repository root
- `.github/copilot-instructions.md` at the repository root
- Markdown (`.md`) files under `.claude/rules/`, `.cursor/rules/` and `.github/instructions/`; `.mdc` files are recognized only under `.cursor/rules/`

A root-file or tool-folder rule applies to the whole repository. A nested `AGENTS.md` or `CLAUDE.md` applies only to its own folder and below. A file named through `paths` that is not a default instruction file name applies to the whole repository. Without `paths`, auto-detection applies.

Default excludes cover virtual environments, vendored code, generated files, build output, migrations and common caches; `.git/` and `node_modules/` are always excluded. Two content rules also always apply: a folder holding `pyvenv.cfg` is treated as a virtual environment, and a Python file whose first five lines contain both "generated" and "do not edit" (case-insensitive) is skipped as generated.

## Rule shapes and mapping

A candidate is recognized when its normalized sentence starts with one of the imperative shapes: `use X`, `prefer X over Y`, `always X`, `never X`, `do not / don't X`, `X, not Y`, `avoid X`, and `store / keep / represent X as Y`. Sentences inside code fences and `.mdc` front matter are ignored; Markdown emphasis and backticks are stripped for matching; the original text is kept for display.

Each checker's `match_rule` reads the sentence's options and polarity. If one checker matches clearly, the rule maps to it. If two checkers tie, or no checker matches, the rule is Not verifiable and never warns. Two rules in overlapping scopes that map to the same checker and prefer different options are listed as a conflict and neither warns.

## Site counting

Only what a checker recognizes counts as a site. A site has a file, line, column, option, whether it follows the rule, and whether its line is recent. Python files with syntax errors, parser limits, binary content, undecodable bytes or sizes over the limit are skipped and listed in the summary. Checker failures are isolated and reported as internal errors. The checkers are described in [Checkers](checkers/index.md).

## Policy and history

The config file `.conventiondrift.yml` sets thresholds, excludes, enabled checkers, per-rule ignores, the maximum file size, `history-days` and `fail-on`. An explicit Action input or CLI flag beats the config file, and the config file beats the defaults.

In a gated compare run (effective `fail-on` is not `none`), policy is read from the base-branch tip so a pull request cannot loosen its own gate; in an ungated compare run (`fail-on` is `none`), policy is read from the PR head. Inline ignore markers follow the same policy side. A policy change in a gated compare run is listed under "Takes effect after merge". Head-only and scan modes have no base side: they always read policy from the analyzed commit or scanned tree, report policy source `head`, and never fail on verdicts, whatever `fail-on` is set.

`recent adherence` uses the first-parent history of the head commit, up to the recent window ending at the head commit's date. Lines added by commits dated after the window end are not recent. In scan mode, uncommitted and untracked lines count as recent.

## Modes

| Mode | How it starts | Outputs |
|---|---|---|
| Compare | PR Action event; CLI `check --base REV --head REV` | All outputs, including a comment when findings or fixes exist |
| Head-only | Shallow clone, missing object or no merge-base; CLI `check` without revisions | Report and summary, no comment or annotations, never fails on verdicts |
| Scan | CLI `scan --repo PATH` | Report and summary only, never fails on verdicts |

## Security and privacy

No telemetry. At run time the Action contacts only the GitHub API for the comment and SARIF upload. It needs no secrets beyond `GITHUB_TOKEN`, never executes repository code, refuses `pull_request_target`, and treats repository text as untrusted data in every output.
