# `eval/output.json` schema and rerun command

C1 of CON-33 (T-053) defines this file. The manifest itself is owned by the eval-set
slices (A/B); the harness only reads it. The output is a single JSON object with sorted
keys, two-space indentation, LF line endings, one final newline, no timestamp, and no
absolute paths.

## Rerun command

From the repository root:

```sh
python tools/run_eval.py --manifest eval/manifest.json --out eval/output.json
```

Real entries need their checkouts. Point at a directory of pinned clones, and opt in to
cloning only when you intend to use the network:

```sh
python tools/run_eval.py \
  --manifest eval/manifest.json \
  --out eval/output.json \
  --work-dir /path/to/eval-checkouts \
  --allow-clone
```

`tools/run_eval.py` also accepts `--checkout-only` (prepare real checkouts, run nothing,
write no output file) and `--json` (machine-readable summary on stdout).

The harness uses one subprocess per entry:

```sh
python -m conventiondrift scan --repo <checkout> --format json --output <tmp>
```

It never imports the tool into the harness process. It pins `PYTHONPATH` to this
checkout's `src/` and sets `TZ=UTC` for the child.

## Exit status

| Status | Meaning |
|---|---|
| 0 | All floors pass and the eval set is sound. |
| 1 | The numbers fail a floor, or a tool run failed. The numbers are still written. |
| 2 | The eval set is defective: manifest/schema problem, an unmatched report rule, an unused label, or a duplicate report rule. Defects are listed in the output. |

A defect takes precedence over a numeric failure.

## Manifest (input, for reference)

`eval/manifest.json` has `schema_version: 1` and `entries`. Each entry has:

| Field | Type | Meaning |
|---|---|---|
| `id` | string | Unique id; synthetic ids are repo-relative, real ids become path segments under `--work-dir`. |
| `kind` | `synthetic` or `real` | Which half of the eval set. |
| `path` | string | Synthetic entries only: repo-relative fixture directory. |
| `url` | string | Real entries only: public repository URL. |
| `sha` | 40-hex string | Real entries only: pinned commit. |
| `mode` | `scan` | The only v1 mode. Any other value is a manifest defect. |
| `instruction_files` | list of strings | Instruction files the fixture declares. Every label's `file` must be listed. |
| `labels` | list of label objects | Blind labels, matched exactly as described below. |
| `label_provenance` | object | `labeled_by`, `labeled_at`, `method` strings and `blind: true`. |

A label object has `checker` (one of the eight checker ids, or null when the rule maps
ambiguously to more than one checker and no single id can be written), `file`
(instruction file path), `rule_text` (the sentence, compared whitespace-normalised), and
`expected` (one of the six verdict strings).

A report rule matches a label exactly on `(checker, file, whitespace-normalised rule
text)`. A label with `checker: null` has no single checker to assert, so it matches on
`(file, whitespace-normalised rule text)` alone. The label stays null in the output and
is counted under `metrics.ambiguous`; the harness never guesses a checker for it. A
report rule with no label is an `unmatched_report_rule` defect; a label with no report
rule is an `unused_label` defect. Neither is skipped. More than one report rule with the
same key is a `duplicate_report_rule` defect and those rows are not matched.

## Output object

### Top level

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | integer | Always `1`. |
| `eval_set` | object | Version evidence, see below. |
| `totals` | object | `entries`, `synthetic`, `real`: how many entries produced a report. |
| `entries` | list of entry results | One per entry that ran, sorted by `id`. |
| `defects` | list of defect objects | Eval-set defects, sorted. |
| `run_errors` | list of `{entry, detail}` | Entries whose tool run or report read failed. |
| `metrics` | object | Precision and recall, see below. |
| `gate` | object | Floor results, see below. |

### `eval_set`

| Field | Type | Meaning |
|---|---|---|
| `commit` | 40-hex string or null | `git rev-parse HEAD` of the harness checkout; null when not in a git repository. |
| `manifest_sha256` | 64-hex string | SHA-256 of the manifest bytes exactly as read. A dirty manifest changes this. |
| `manifest_dirty` | boolean or null | True when the manifest bytes differ from the version at `commit`, false when they match, null when the harness cannot tell (manifest outside the repo or git unavailable). |

### Entry result

| Field | Type | Meaning |
|---|---|---|
| `id`, `kind`, `mode` | strings | Copied from the manifest. |
| `labels` | list | One per declared label that had a matching rule: `checker` (null for an ambiguous label), `file`, `rule_text`, `expected`, `actual`, `correct`. |
| `unmatched_report_rules` | list | `checker`, `file`, `rule_text`, `verdict` for rules with no label. |
| `unused_labels` | list | `checker`, `file`, `rule_text`, `expected` for labels with no rule. |
| `duplicate_report_rules` | list | Keys reported more than once by the tool. |
| `stale_verdicts` | integer | Report rules whose head verdict is `Stale`, matched or not. |
| `correct_stale_verdicts` | integer | `Stale` verdicts whose label also expects `Stale`. |
| `synthetic_stale_fixture` | boolean | Synthetic entry with at least one `Stale`-labelled rule. |
| `synthetic_stale_recovered` | boolean | That entry got `Stale` for every `Stale`-labelled rule. |

### `metrics`

`precision` has `combined`, `real` and `synthetic` objects, each with:

| Field | Meaning |
|---|---|
| `stale_verdicts` | Denominator: every `Stale` head verdict in that slice. |
| `correct_stale_verdicts` | Numerator: `Stale` verdicts whose label expects `Stale`. |
| `precision_percent` | `100 * correct / stale`, rounded to 6 decimals; null when the denominator is 0. |

`recall.synthetic` reports the AC-N1.3 figure at fixture level, plus label counts for
transparency:

| Field | Meaning |
|---|---|
| `stale_fixtures` | Synthetic entries with at least one `Stale`-labelled rule. |
| `recovered` | Those entries where every `Stale`-labelled rule got `Stale`. |
| `recall_percent` | `100 * recovered / stale_fixtures`, rounded to 6 decimals. |
| `stale_labels`, `recovered_labels` | The same figure counted per label, for diagnosis only. |
| `label_recall_percent` | `100 * recovered_labels / stale_labels`, rounded to 6 decimals. |

`ambiguous` reports how many matched labels relied on text-only matching because their
`checker` is null:

| Field | Meaning |
|---|---|
| `labels` | Matched labels whose `checker` is null. |
| `entries` | Entries with at least one such label. |

### `gate`

`floors` repeats the constants: combined `Stale` verdicts >= 20, synthetic
`Stale`-labelled fixtures >= 20, combined precision >= 95%, synthetic recall >= 70%.
When the manifest has a real slice, `floors` also carries the four CON-33 B
constants: `real_labels_total` 120, `real_stale_labels` 20, `real_stale_repos`
10 and `real_labels_per_repo` 2.

`failures` is a sorted-by-code list of objects with `code`, `required` and `actual`.
Codes: `combined_stale_floor`, `synthetic_stale_floor`, `precision_floor`,
`recall_floor`, and the B-only codes `real_labels_total_floor`,
`real_stale_labels_floor`, `real_stale_repos_floor` and
`real_labels_per_repo_floor`. The per-repository failure also carries
`minimum_per_repo` and the `shortfalls` list (`repo`, `labels`). `passed` is true
only when there are no failures, no defects and no run errors. Percentages are
compared with integers (`numerator * 100 >= floor * denominator`), so a boundary
cannot drift through a float.

When the manifest has a real slice, `gate.real_set` records the measured B
counts: `repos_total` (the committed blind selection minus the adjudicated audit
repositories), `labels_total`, `stale_labels_total`, `stale_repos`,
`labels_per_repo_floor`, `repos_meeting_labels_per_repo_floor` and `shortfalls`.
A selected repository with no label counts as 0 and stays in `repos_total`. A
real manifest without the committed selection record is a defect, not a skipped
check.

### Defect objects

Common fields are `entry` (id or null), `kind`, and a `detail` for manifest defects.
Rule defects add `checker` (a checker id or null), `file`, `rule_text` and
`verdict`/`expected` where relevant.
Kinds: `manifest_defect`, `unmatched_report_rule`, `unused_label`,
`duplicate_report_rule`, `real_set_record_missing`.

## Determinism

Two runs on the same manifest, checkouts and tool produce identical bytes. Entry,
defect and run-error lists are sorted, all mapping keys are sorted, percentages are the
only floats, and nothing records a wall-clock time. Paths in the output are relative to
the repository or to the fixture. The child environment is fixed at `TZ=UTC` and pins
`PYTHONPATH` to the checkout so a stale installed copy cannot change a result.
