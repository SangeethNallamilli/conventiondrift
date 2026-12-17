# I-6 Config file

The config file is `.conventiondrift.yml` at the repository root by default, or the path given by the Action `config` input or CLI `--config` flag. It is YAML and must set `version: 1`.

## Top-level keys

| Key | Type | Default | Notes |
|---|---|---|---|
| `version` | integer | required | Must be exactly `1`. A missing or other version ignores the whole file with a note. |
| `fail-on` | string | `none` | `none`, `new-stale` or `any-stale`. An explicit Action input or CLI flag beats this key. |
| `history-days` | integer | `90` | Recent window length, 1 to 3650. |
| `thresholds` | mapping | values below | Thresholds in percent and minimum sites. |
| `exclude` | list of strings | empty | Repo-relative paths or globs added to the effective excludes. Absolute paths, `..`, drive letters, backslashes and NUL are rejected with a note. |
| `limits` | mapping | `max-file-bytes: 1048576` | Only `max-file-bytes`, integer 1024 to 1048576; it can only lower the 1 MiB default. |
| `checkers` | mapping | all enabled except `money` | Per-checker `enabled`; `logging` also accepts `script-paths`. |
| `ignore` | list of entries | empty | Per-rule ignore entries, each with `file` and `line`, or `text`. |

## `thresholds`

| Key | Default | Range | Meaning |
|---|---:|---:|---|
| `holds` | `80` | 1 to 100 | Overall adherence at or above this is Holds. |
| `stale.overall` | `20` | 0 to 100 | Stale requires overall adherence below this. |
| `stale.recent` | `20` | 0 to 100 | Stale requires recent adherence below this. |
| `migrating.overall` | `50` | 0 to 100 | Migrating requires overall adherence below this. |
| `migrating.recent` | `70` | 0 to 100 | Migrating requires recent adherence at or above this. |
| `min-sites` | `5` | 1 to 1000 | Fewer relevant sites gives Insufficient data. |

The order must satisfy `stale.overall <= migrating.overall <= holds` and `stale.recent <= migrating.recent`. If the order fails, the whole `thresholds` block falls back to the defaults with a note. Each out-of-range value independently gets its default and a note.

## `checkers`

The checker ids are `logging`, `http-client`, `test-framework`, `money`, `string-format`, `exceptions`, `type-hints` and `package-manager`.

```yaml
version: 1
checkers:
  logging:
    enabled: true
    script-paths:
      - "**/tests/**"
      - "**/test/**"
      - "**/scripts/**"
      - "**/bin/**"
      - "**/test_*.py"
      - "**/*_test.py"
      - "**/conftest.py"
  type-hints:
    enabled: false
  money:
    enabled: true
```

- `enabled` is `true` or `false`. Every checker defaults to enabled except `money`, which is experimental and off by default.
- `script-paths` exists only under `logging` and must be a list of strings. It replaces the default list shown above. For any other checker it is an unknown key and is ignored with a note.
- Unknown checker ids and unknown keys inside a checker are ignored with a note.

## `ignore`

Each entry has either `file` and `line`, or `text`, never both and never neither:

```yaml
version: 1
ignore:
  - file: AGENTS.md
    line: 4
  - text: Use pytest, not unittest.
```

- `file` is a repo-relative path; a path that would leave the repository is rejected and the entry is ignored with a note. `line` is a positive integer.
- `text` is a non-blank string matching a rule's normalized text.
- Ignored rules produce no warning and are listed as "ignored" in the summary. Ignore entries follow the policy side: the base-branch tip in a gated compare run, the PR head in an ungated compare run, and the analyzed commit or scanned working tree in head-only and scan modes.

## File limits and YAML safety

- The config file must be at most 65,536 bytes (64 KiB). A larger file is ignored as a whole with a note; defaults apply.
- Anchors, aliases and custom YAML tags are rejected. Multiple YAML documents are rejected. Nesting depth over 10 is rejected.
- A file that is not a YAML mapping, cannot be decoded, or lacks `version: 1` is ignored as a whole; defaults apply and the summary carries the reason.
- Unknown keys at any defined level are ignored with a note naming the key, capped at 20 notes plus one count line.
- Invalid values never crash the run and never fail it (AC-F9.11).

## Precedence and policy side

1. An explicit Action input or CLI flag.
2. The config file on the policy side.
3. Built-in defaults.

For `fail-on`, an explicit input or flag wins; otherwise a compare run takes the gate setting from the base-branch config, and head-only or scan takes it from the analyzed commit or scanned working tree, defaulting to `none`. In a compare run, an effective `fail-on` other than `none` makes the policy side the base-branch tip: all policy settings and inline markers come from base, and HEAD-side changes are listed under "Takes effect after merge". An explicit `fail-on: none` overrides a base gate and makes the compare run use the PR head as its policy side; an ungated compare run (`fail-on: none`) also uses head policy. Head-only and scan modes have no base side: they always read policy from the analyzed commit or scanned working tree, report policy source `head`, and never fail on verdicts, whatever `fail-on` is set.

For `exclude`, the explicit `exclude` input or `--exclude` replaces the default list when given; otherwise the default excludes apply. Config `exclude` entries are added on top of whichever list applies. `.git/` and `node_modules/` are always excluded in every mode.
