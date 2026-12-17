# Troubleshooting

Find the symptom, then the likely cause and fix. Exact values live in the [full reference](reference/index.md).

## The check ran but there is no comment

| Likely cause | What to check | Fix |
|---|---|---|
| Nothing changed a rule's status | The summary shows every rule as unchanged or pre-existing | This is expected: no comment is posted when there is nothing to report and no earlier comment exists |
| Shallow checkout | The summary says "Head-only report" and names `fetch-depth: 0` | Add `fetch-depth: 0` to `actions/checkout` |
| Fork or Dependabot pull request | The summary says the comment was skipped because the token is read-only | This is expected for v1; annotations and summary still report findings, and the `results.sarif` artifact is still written when `sarif: true`, but no comment or SARIF upload is attempted |
| `comment` input is `false` | Workflow inputs | Remove `comment: false` or set it to `true` |
| No instruction file found | Summary says "No instruction files found" | Add a supported instruction file or name one with `paths` |
| Invalid GitHub API token or API error | The summary has a fixed note about the GitHub API | Check `GITHUB_TOKEN` is passed in `env` as in the quickstart; no repository secret is needed |
| GitHub API deadline | The summary says GitHub API stopped within its 3 second limit | Re-run the job; the analysis itself is unaffected |

## A real rule says "Insufficient data"

This means the checker found fewer relevant sites than the default minimum of 5. The `package-manager` checker is usually the cause: its sites are manifest and lockfile evidence, usually 1 to 3 per repository, so with the default minimum of 5 it reports Insufficient data in almost every real repository and will almost never warn in v1. v1 has no per-checker minimum.

Fixes: add more real evidence, or lower `thresholds.min-sites` in `.conventiondrift.yml` (range 1 to 1000). Lowering `min-sites` affects every checker, so check the summary. Fewer than 5 sites cannot be tuned per checker in v1.

## A rule says "Not verifiable"

The rule is listed under "Not verifiable" and never warns. Causes:

- no checker recognizes the sentence;
- two checkers tie on the sentence (for example "Never use print or requests");
- the sentence is a conflict with another rule in overlapping scope;
- a checker deliberately declines a limited or positive rule (for example a type-hint rule limited to public APIs, or "Always catch Exception").

Fix the rule text to name one convention explicitly, or remove the conflicting rule. Use the checker pages to see which sentences each checker maps.

## A rule is listed as ignored, disabled, excluded or removed

- **Ignored:** an inline `<!-- conventiondrift: ignore -->` marker or a config `ignore` entry matches it. In a gated compare run, check the base-side config and markers; a marker or ignore added in the pull request is listed under "Takes effect after merge". Head-only and scan modes read policy from the analyzed commit or scanned tree.
- **Disabled:** `checkers.<id>.enabled` is `false` in the effective policy, or the rule belongs to `money`, which is experimental and off by default.
- **Excluded:** an `exclude` glob, a `paths` narrowing or a size limit removed its file.
- **Removed:** the pull request deleted the instruction file or the rule line.

## My config file is not taking effect

- The file must set `version: 1`, be a YAML mapping and be at most 65,536 bytes. Check the summary Notes section: an ignored config is named there.
- Anchors, aliases, custom tags, multiple documents or nesting deeper than 10 cause the file to be rejected with a note.
- If the run is a gated compare run (effective `fail-on` is not `none`), policy comes from the base-branch tip. Changes in the pull request take effect after merge and appear under "Takes effect after merge". Use `fail-on: none` to apply head policy immediately in a compare run. Head-only and scan modes have no base side and always read policy from the analyzed commit or scanned tree.
- An explicit Action input or CLI flag beats the config file. In particular, `exclude` replaces the default excludes when given, while config `exclude` entries are added on top.
- `limits.max-file-bytes` can only lower the default 1 MiB: allowed values are 1024 to 1048576, and a larger value is ignored with a note.
- A `config` path outside the repository is rejected and the defaults are used.

## Files are listed under "Skipped files"

| Reason | Meaning | What to do |
|---|---|---|
| `syntax error` | Python could not parse the file, including syntax newer than the Python running the analyzer | Fix the syntax, or use a newer Python or Action runner if the file uses newer syntax; on the Action the runner's preinstalled Python 3.11+ is used |
| `not decodable` | Bytes do not decode as text or declared encoding | Save as UTF-8 or add a valid encoding declaration |
| `binary` | File contains NUL bytes | Remove the binary file from Python scope |
| `size limit` | File exceeds the 1 MiB default limit, or a lower `limits.max-file-bytes` you set | Split the file. If you lowered `limits.max-file-bytes`, you can raise it back up to 1048576 (1 MiB); files over 1 MiB cannot be analyzed. |
| `symlink` | File or folder is a symlink | Symlinks are never followed; use the real file inside the repository |
| `outside repository` | Path could leave the repository | Keep paths repo-relative |
| `special file` | FIFO, socket, device or other non-regular file | Replace with a regular file |
| `cap exceeded` | Over 200 instruction files or 100,000 Python files in the repository, or over 500 rules or 5,000 candidate sentences in one file | Reduce the file or repository scope |
| `walk limit` | Path is too deep | Flatten the folder |
| `manifest parse error` | `pyproject.toml` could not be parsed | Fix the TOML |
| `unsupported path` | File name cannot be represented safely (for example raw non-UTF-8 bytes on Linux) | Rename the file |
| `unreadable` | Permission or I/O error reading the file | Check file permissions |

In compare mode, "Skipped files" describes the analyzed head tree. A file skipped only on the base is named in a Note saying before counts may be incomplete.

## Exit status problems

- **Exit 1:** the `fail-on` gate was met. Check whether `fail-on` is set in the workflow input or the base config. Change it to `none` if you do not want findings to fail the job. See [Gate pull requests safely](how-to/gate-prs.md).
- **Exit 2:** a usage error. Read the last stderr line `conventiondrift: error: <message>`. Common cases: a bogus `fail-on` (must be lowercase `none`, `new-stale` or `any-stale`), `--base` without `--head`, a nonexistent `--repo`, an unresolvable revision, or a missing `--previous-comment` path.
- **Exit 3:** an internal error. The summary or stderr names the component with a withheld-details message. The CLI can opt out with `--allow-internal-errors` only when `fail-on` is `none`; the Action always exits 3.
- **Exit 4:** the Action was triggered by `pull_request_target`. Change the workflow trigger to `pull_request`.

## Git, history and network messages

- **"git 2.30 or newer is required":** upgrade Git. The Action and CLI need Git 2.30 or newer.
- **Head-only report:** the summary says "No before/after comparison was made." The cause is a shallow clone (`fetch-depth: 1`), a missing Git object or no merge-base. For the Action, set `fetch-depth: 0`; for the CLI, fetch full history before comparing.
- **Recent adherence "not available (no relevant sites in the window)":** no relevant site's line changed inside `history-days`. The verdict uses overall adherence only; this is expected.
- **"Unattached ignore marker at FILE line N":** the marker is not on a rule line and not alone directly above a rule. Move it beside the rule or onto the line directly above.
- **"Checker X is experimental, off by default" or "disabled, off by default":** enable it under `checkers.X.enabled` if you want it evaluated.
- **No telemetry:** conventiondrift contacts no host except the GitHub API for the comment and SARIF upload.

For operating system and version limits, see [Platform notes](platform-notes.md).
