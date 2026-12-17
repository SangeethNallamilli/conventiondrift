# Configure policy

Policy lives in `.conventiondrift.yml` at the repository root, or at the path given by the Action's `config` input or the CLI `--config` flag. An explicit Action input or CLI flag takes precedence over the config file, and the config file takes precedence over built-in defaults.

## A complete example

```yaml
version: 1
fail-on: none
history-days: 90
thresholds:
  holds: 80
  stale:
    overall: 20
    recent: 20
  migrating:
    overall: 50
    recent: 70
  min-sites: 5
exclude:
  - legacy/**
limits:
  max-file-bytes: 1048576
checkers:
  logging:
    enabled: true
    script-paths:
      - "**/scripts/**"
      - "**/conftest.py"
  type-hints:
    enabled: false
  money:
    enabled: true
ignore:
  - file: AGENTS.md
    line: 4
  - text: Use pytest, not unittest.
```

`version: 1` is required. A file without it, a file that is not a YAML mapping, or a file over 64 KiB is ignored as a whole and the built-in defaults apply; the summary carries a note saying why. Anchors, aliases, custom YAML tags, multiple documents and nesting deeper than 10 are rejected the same way.

## Precedence and which side wins

- **Input beats config beats defaults** for `fail-on`, `paths`, `exclude`, `history-days` and `config`. The `exclude` input or `--exclude` flag, when given, replaces the default excludes; config `exclude` entries are added on top. `.git/` and `node_modules/` are always excluded.
- **Gated compare runs use base policy.** In a compare run, when the effective `fail-on` is not `none`, thresholds, enabled checkers, ignores and inline markers are read from the base-branch tip, so a pull request cannot loosen the gate that judges it. A change to those settings in the pull request is listed under "Takes effect after merge".
- **Ungated compare runs use head policy.** In a compare run with `fail-on: none`, head policy applies and a threshold or ignore change takes effect immediately in that run.
- **Head-only and scan modes use the analyzed tree.** With no base side, policy always comes from the analyzed commit (head-only) or scanned working tree (scan), is reported as policy source `head`, and verdicts never fail the run whatever `fail-on` is set.
- **Effective `fail-on`:** an explicit Action input or CLI flag wins; otherwise a compare run takes it from the base-branch config, and head-only or scan takes it from the analyzed commit or scanned working tree; otherwise `none`. An invalid explicit value is a usage error (exit 2) and names the valid values `none`, `new-stale` and `any-stale`.

## Common changes

- **Change a threshold:** set `thresholds.holds`, `thresholds.stale.overall`, `thresholds.stale.recent`, `thresholds.migrating.overall`, `thresholds.migrating.recent` or `thresholds.min-sites`. Ranges are 1 to 100 for `holds`, 0 to 100 for stale and migrating percentages, and 1 to 1000 for `min-sites`. The order must satisfy `stale.overall <= migrating.overall <= holds` and `stale.recent <= migrating.recent`; a violation falls back to the default thresholds with a note.
- **Ignore a folder:** list a repo-relative path or glob under `exclude`. The Action's `exclude` input and the CLI's `--exclude` flag replace the default exclude list.
- **Change the recent window:** set `history-days` from 1 to 3650, or pass the Action input or CLI flag.
- **Lower the file size cap:** set `limits.max-file-bytes` from 1024 to 1048576. It can only lower the default 1 MiB, so files over 1 MiB cannot be analyzed.
- **Enable the experimental money checker:** set `checkers.money.enabled: true`. Its results are then labelled "experimental".
- **Disable a checker:** set `checkers.<id>.enabled: false`. The ids are `logging`, `http-client`, `test-framework`, `money`, `string-format`, `exceptions`, `type-hints` and `package-manager`. `script-paths` exists only under `checkers.logging`.
- **Ignore one rule:** use `ignore` with either `file` and `line`, or `text`. See [Silence a rule](silence-a-rule.md).

## Invalid values do not crash the run

An unknown key or an invalid value produces a note naming the setting and the setting's default is used (AC-F9.11). The run never fails because of a bad config value. Paths in `exclude` or `ignore[].file` that would leave the repository are rejected and listed; a rejected `config` path means defaults are used. A committed config symlink is not followed, and in scan mode a config symlink pointing outside the repository is rejected; a symlink whose target stays inside the repository is read in scan mode. See [I-6 Config file](../reference/i-6-config.md) for the full schema.
