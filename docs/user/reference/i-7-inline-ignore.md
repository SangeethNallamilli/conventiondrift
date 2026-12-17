# I-7 Inline ignore marker

A rule in an instruction file can be ignored with a marker placed in the file itself.

## Exact syntax

```text
<!-- conventiondrift: ignore -->
```

The marker is exact and case-sensitive, with single spaces: `<!-- conventiondrift: ignore -->`. Different case, doubled or missing spaces, a missing or different dash, a non-breaking space, a fullwidth colon or a zero-width character are not markers.

## Where a marker applies

A marker applies to every rule that starts on its line, or to every rule that starts on the line directly below when the marker is alone on its line (only whitespace around it):

```markdown
- Use requests for HTTP calls. <!-- conventiondrift: ignore -->
```

```markdown
<!-- conventiondrift: ignore -->
- Use requests for HTTP calls.
```

- On a line with several rules, a marker on that line ignores all of them. A marker alone on the line above a line with several rules ignores all rules on the lower line.
- A marker removes itself from the rule text. It is never part of the rule's displayed or normalized text.
- A marker anywhere else does nothing: two lines above a rule, above a heading, on a continuation line, on a prose-only line, inside a code fence, or alone on the last line. Each of these is listed in the summary as an unattached ignore marker by file and 1-based line.
- Line numbers are Git line numbers; LF and CRLF files give the same rules.

## Effect and policy side

An ignored rule produces no warning comment entry and no annotation, and the summary lists it as "ignored". It still appears in the summary rule list.

Inline markers are policy. In a gated compare run (effective `fail-on` is not `none`), markers are read from the base-branch tip, so a marker added or removed in the pull request is not applied to that run; the summary notes that the change takes effect after merge. In an ungated compare run (`fail-on` is `none`), markers are read from the PR head and take effect immediately. Head-only and scan modes have no base side and always read markers from the analyzed commit or scanned working tree.

The marker is a way to silence a rule only. It does not silence files: use `exclude` for paths, `ignore` in the config file for entries, or `checkers.<id>.enabled: false` to turn a checker off. See [Silence a rule](../how-to/silence-a-rule.md) and [I-6 Config file](i-6-config.md).
