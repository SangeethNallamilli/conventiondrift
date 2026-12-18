# I-9 JSON report

`--format json` prints the JSON report, `--output` can save it, and the Action writes it to the path in the `report-path` output. The report is one object with `"schema": "conventiondrift-report/3"`.

## Formatting and determinism

- Compact JSON: no whitespace outside JSON string values (no indentation, no spaces after colons or commas, and no embedded newlines), sorted keys at every object level, LF line endings, ASCII-only output with non-ASCII characters escaped as `\uXXXX`, and one final newline (the only newline in the document).
- Schema v3 stores each side's sites columnar so millions of repeated file paths and option names are not written once per site. The `sites` value is an object with six sorted keys: `cols`, `flags`, `lines`, `option_ids`, `option_names`, `paths`.
  - `cols`, `flags`, `lines` and `option_ids` are parallel arrays with one entry per site, in the site sort order `(file, line, col, option)`.
  - `flags` is an integer from 0 to 3: bit 0 (value 1) is `follows` and bit 1 (value 2) is `recent`, so 0 is false/false, 1 true/false, 2 false/true and 3 true/true.
  - `option_names` lists the distinct `option` values in order of first use in the side; each entry is a string or null. `option_ids` indexes into this table, so every site's original option value is preserved exactly.
  - `paths` is an array of `[file, count]` pairs for each contiguous run of sites in that file, in ascending file order; the counts sum to the number of sites. Each file path is written once per run rather than once per site.
  - Every semantic site field and value from v1 and v2 is preserved losslessly: the decoded row `[col, file, follows, line, option, recent]` is identical. The v2 representation (fixed-order six-element site arrays) was 589,762,196 bytes on B10k; v3 is 98,974,460 bytes and is the current emitted format.
- No wall-clock timestamp and no absolute path. The same repository state, base, head and config produce byte-identical bytes across runs, working directories, time zones and filesystem ordering.
- `rules` are sorted by `(file, line, id)`; sites by `(file, line, col, option)`; `skipped_files` by `(path, reason)`; `instruction_files` lexicographically. `option_names` follows first use in the sorted site order, which is deterministic, and `paths` follows ascending file order.

## Top-level fields

| Field | Type | Meaning |
|---|---|---|
| `schema` | string | Always `conventiondrift-report/3`. |
| `tool_version` | string | Package version that produced the report. |
| `mode` | string | `compare`, `head-only` or `scan`. |
| `base` | string or null | Comparison base commit SHA; null when there is no base. |
| `head` | string or null | Analyzed head commit SHA. |
| `window` | object | `{end, days, available, unavailable_reason}` for the recent window. `end` is ISO 8601 with offset or null. |
| `policy` | object | `{source, notes}`; `source` is `base` in a gated compare run and `head` otherwise (including head-only and scan modes), and `notes` lists validation and rejection notes. |
| `instruction_files` | array of strings | Repo-relative instruction file paths analyzed. |
| `skipped_files` | array of objects | `{path, reason}` for each skipped file. Emitted reasons: `syntax error`, `not decodable`, `binary`, `size limit`, `symlink`, `outside repository`, `special file`, `cap exceeded`, `walk limit`, `manifest parse error`, `unsupported path`, `unreadable`. The schema also reserves `syntax newer than analyzer`, which is never emitted: every Python parse failure is `syntax error`. |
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

A side object has `verdict` (Holds, Stale, Migrating, Contested, Insufficient data or Not verifiable), `sites`, `overall` and `recent` counts, and a `recent_unavailable_reason` when recent adherence could not be computed. A counts object is `{following, contradicting, relevant, percent}`; `percent` is rounded half-even to one decimal, or null when `relevant` is 0.

For each site index `i`, the semantic fields are: `col = cols[i]`, `file` is the path of the `paths` run containing index `i`, `follows = bool(flags[i] & 1)`, `line = lines[i]`, `option = option_names[option_ids[i]]`, and `recent = bool(flags[i] & 2)`. `col` and `line` are integers, `file` is a string in `paths`, `option` is a string or null in `option_names`, and `follows` and `recent` are booleans. For an empty side, all six arrays are empty. A consumer should decode the columns once into the v1/v2 row shape if it needs random access per site.

## Report strings are raw data

Every string in the report, including rule text, file paths, option names, `new_text`, notes, and internal-error components and messages, is raw data exactly as it appeared in the repository or as fixed internal text defines it. The report promises no escaping for any destination: it does not HTML-escape, shell-quote, Markdown-escape or terminal-escape a value. A consumer that renders a value into HTML, a shell command, a terminal, Markdown or a log line must escape it for that destination itself. The one guarantee is JSON validity: each value is a JSON string, so `json.loads` returns the original text.

## Lone surrogates

A path or rule text containing a lone (unpaired) UTF-16 surrogate is written as a `\uXXXX` escape rather than rejected or replaced. The document is valid JSON but not strict I-JSON (RFC 7493 §2.1 forbids unpaired surrogates). A consumer requiring I-JSON must reject or sanitise those values itself. This applies equally to strings in the `paths` and `option_names` tables.

## Stability

The report contains no wall-clock time, no absolute path and no `analyzer_python` field. `sys.path` or host details never leak into it. The internal benchmark statistics hook is not part of this user interface.

## Schema history

- `conventiondrift-report/1`: pretty-printed, 2-space indented JSON with each site as a six-key object. No longer emitted.
- `conventiondrift-report/2`: compact JSON with fixed-order six-element site arrays `[col, file, follows, line, option, recent]`. No longer emitted.
- `conventiondrift-report/3`: current compact JSON with per-side columnar sites: `{cols, flags, lines, option_ids, option_names, paths}` as described above. All top-level, rule, side, count, conflict, window, policy, skipped-file and internal-error fields and meanings are unchanged from v1; every site's semantic value is unchanged.
