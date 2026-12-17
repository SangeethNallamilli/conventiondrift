# I-9 JSON report

`--format json` prints the JSON report, `--output` can save it, and the Action writes it to the path in the `report-path` output. The report is one object with `"schema": "conventiondrift-report/1"`.

## Formatting and determinism

- Sorted keys, 2-space indentation, LF line endings, ASCII-only output with non-ASCII characters escaped as `\uXXXX`, and one final newline.
- No wall-clock timestamp and no absolute path. The same repository state, base, head and config produce byte-identical bytes across runs, working directories, time zones and filesystem ordering.
- `rules` are sorted by `(file, line, id)`; `sites` by `(file, line, col, option)`; `skipped_files` by `(path, reason)`; `instruction_files` lexicographically.

## Top-level fields

| Field | Type | Meaning |
|---|---|---|
| `schema` | string | Always `conventiondrift-report/1`. |
| `tool_version` | string | Package version that produced the report. |
| `mode` | string | `compare`, `head-only` or `scan`. |
| `base` | string or null | Comparison base commit SHA; null when there is no base. |
| `head` | string or null | Analyzed head commit SHA. |
| `window` | object | `{end, days, available, unavailable_reason}` for the recent window. `end` is ISO 8601 with offset or null. |
| `policy` | object | `{source, notes}`; `source` is `base` in a gated compare run and `head` otherwise (including head-only and scan modes), and `notes` lists validation and rejection notes. |
| `instruction_files` | array of strings | Repo-relative instruction file paths analyzed. |
| `skipped_files` | array of objects | `{path, reason}` for each skipped file. Emitted reasons: `syntax error`, `not decodable`, `binary`, `size limit`, `symlink`, `outside repository`, `special file`, `cap exceeded`, `walk limit`, `manifest parse error`, `unsupported path`, `unreadable`. The schema also reserves `syntax newer than analyzer`, which is never emitted in v1: every Python parse failure is `syntax error`. |
| `rules` | array of objects | One object per rule, including rules ignored, disabled, excluded or removed. |
| `conflicts` | array of objects | `{rules, checker}` for conflicting rule pairs. |
| `internal_errors` | array of objects | `{component, message}` with fixed messages only; empty in a normal run. |
| `counts` | object | `{stale, new_stale, rules_changed, rules_unchanged, conflicts_unlisted, conflicts_incomplete}`. |

## Rule object

Each rule object has:

- `id`, `file`, `line`, `also_at`, `text`, `checker`, `experimental`, `ignored`, `disabled`
- `conflict_with` (list of rule ids), `conflict_with_total`, `conflict_incomplete`
- `base` and `head`: each null or `{verdict, sites, overall, recent, recent_unavailable_reason}`
- `case`: one of `made-stale-by-code`, `stale-rule-added`, `fixed`, `pre-existing-stale`, `removed`, `excluded`, or null when no case applies (for example an unchanged rule)
- `causing_files`: list of `{file, following_delta, contradicting_delta}`
- `suggestion`: `{kind, named_option, alternatives, new_text}`, where `kind` is `replace`, `tie`, `remove-or-rewrite` or `none`, and `alternatives` is a list of `{option, sites}`

A side object has `verdict` (Holds, Stale, Migrating, Contested, Insufficient data or Not verifiable), `sites`, `overall` and `recent` counts, and a `recent_unavailable_reason` when recent adherence could not be computed. A counts object is `{following, contradicting, relevant, percent}`; `percent` is rounded half-even to one decimal, or null when `relevant` is 0. Each site is `{file, line, col, option, follows, recent}`.

## Report strings are raw data

Every string in the report, including rule text, file paths, option names, `new_text`, notes, and internal-error components and messages, is raw data exactly as it appeared in the repository or as fixed internal text defines it. The report promises no escaping for any destination: it does not HTML-escape, shell-quote, Markdown-escape or terminal-escape a value. A consumer that renders a value into HTML, a shell command, a terminal, Markdown or a log line must escape it for that destination itself. The one guarantee is JSON validity: each value is a JSON string, so `json.loads` returns the original text.

## Lone surrogates

A path or rule text containing a lone (unpaired) UTF-16 surrogate is written as a `\uXXXX` escape rather than rejected or replaced. The document is valid JSON but not strict I-JSON (RFC 7493 §2.1 forbids unpaired surrogates). A consumer requiring I-JSON must reject or sanitise those values itself.

## Stability

The report contains no wall-clock time, no absolute path and no `analyzer_python` field. `sys.path` or host details never leak into it. The internal benchmark statistics hook is not part of this user interface.
