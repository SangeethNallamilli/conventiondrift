# Silence a rule

There are four ways to silence a rule, and one way to stop a code path from counting. Choose the narrowest one that fits.

## 1. Mark the rule inline in the instruction file

Put the exact marker on the rule's line, or alone on the line directly above it:

```markdown
- Use requests for HTTP calls. <!-- conventiondrift: ignore -->
```

or

```markdown
<!-- conventiondrift: ignore -->
- Use requests for HTTP calls.
```

The marker is case-sensitive and must have single spaces: `<!-- conventiondrift: ignore -->`. It applies to every rule that starts on its line, or to rules on the line directly below when it is alone on its line. It is removed from the rule text. A marker anywhere else does nothing and is listed as an unattached ignore marker in the summary.

In a gated compare run (effective `fail-on` is not `none`), a marker added in the pull request is not applied to that run; the summary notes that it takes effect after merge. In an ungated compare run (`fail-on: none`), head policy applies and the marker takes effect immediately. Head-only and scan modes always read markers from the analyzed commit or scanned working tree. See [I-7 Inline ignore marker](../reference/i-7-inline-ignore.md).

## 2. Ignore the rule in the config file

Add an entry under `ignore:` in `.conventiondrift.yml`. Name the rule by file and line, or match its text:

```yaml
version: 1
ignore:
  - file: AGENTS.md
    line: 4
  - text: Use pytest, not unittest.
```

An entry has either `file` and `line`, or `text`; not both. The ignored rule produces no warning and is listed as "ignored" in the summary. Config ignores follow the policy side: the base-branch tip in a gated compare run, the PR head in an ungated compare run, and the analyzed commit or scanned working tree in head-only and scan modes.

## 3. Disable the checker

Turn the whole checker off for the repository:

```yaml
version: 1
checkers:
  type-hints:
    enabled: false
```

The rules mapped to that checker are listed as disabled or, for `money`, "experimental, off by default". The other checkers keep working.

`logging` has one extra setting, `script-paths`, which lists the glob patterns where `print()` calls are treated as script output rather than sites. Setting it replaces the default list; logging calls still count everywhere:

```yaml
version: 1
checkers:
  logging:
    script-paths:
      - "**/scripts/**"
      - "**/cli.py"
```

## 4. Exclude paths from analysis

Use the config file:

```yaml
version: 1
exclude:
  - legacy/**
```

or the Action input `exclude: legacy/**,generated/**`, or the CLI flag `--exclude 'legacy/**'`. An explicit `exclude` input or `--exclude` flag replaces the default excludes; config entries are added on top. `.git/` and `node_modules/` are always excluded whatever you set.

## 5. Reset the rule or turn it into a non-rule

A rule can also stop producing findings because the code now follows it, the rule text is deleted, or the sentence no longer matches a checker (for example, a sentence narrowed to a subset is Not verifiable). None of these is a silence mechanism; they change what the checker measures. To silence an unwanted warning without changing code, use the inline marker, a config `ignore` entry, a disabled checker or an exclude.
