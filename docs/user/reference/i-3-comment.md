# I-3 Pull request comment

The Action posts at most one conventiondrift comment on a pull request. It creates it when a finding appears, updates the same comment on later pushes, and never creates a second one for the same pull request.

## Identification line

Line 1 of every conventiondrift comment body is exactly:

```text
<!-- conventiondrift:sticky v1 -->
```

It is an HTML comment, so GitHub does not show it when rendering the comment. There is no leading whitespace, no other text on line 1, and the spelling and spacing are exact. The line is present in every comment, including a resolved comment. The same line is written by `--comment-out` in the CLI.

## How the Action recognizes its own comment

A comment counts as conventiondrift's only when all of these are true:

- its author login is `github-actions[bot]` and its author type is `Bot`;
- it has an integer comment id;
- line 1 of its body is exactly `<!-- conventiondrift:sticky v1 -->`;
- its `issue_url` names this repository (case-insensitive) and this pull request number.

A comment by any other author that copies the marker is never edited. Among matching comments, the Action updates the one with the lowest id and removes duplicate matching comments created by concurrent runs, at most 5 per run. Before writing, it checks that the pull request head SHA still equals the run's head SHA; a slower older run leaves a newer body untouched.

## Comment structure

The rest of the body is raw Markdown, byte-identical to the approved AC-F6.7 snapshot for the same result:

- a heading line: `🧭 conventiondrift: this PR makes N agent rule(s) stale`, or a "fixed" heading when the pull request fixed stale rules, or the resolved heading when nothing remains;
- one fenced block per warning finding, with the rule file and line, the rule text, the before and after counts, the causing files, the one-sentence why paragraph, and the suggestion;
- an optional tie note or conflict note;
- the last non-empty line: `N rule(s) changed status · N unchanged · details in the job summary`.

Only case 1 (made stale by code) and case 2 (stale rule added) produce warning findings. A rule that was Stale at base and Holds at head is a confirmation under a heading containing "fixed", with no warning marker and no annotation. Ignored and conflicting rules never produce a comment entry.

The comment body is capped at 65,536 characters. If findings do not fit, whole entries are kept in report order, a line says how many more findings are in the job summary, and the count line stays last.

## When a comment is not posted or updated

- No finding and no fixed rule, with no earlier comment: no comment exists.
- No finding and no fixed rule, with an earlier comment: the same comment is updated to the resolved heading.
- Head-only mode (shallow clone, missing object or no merge base): no comment.
- Fork pull request, Dependabot pull request or an unreadable event with a read-only token: no comment write or SARIF upload is attempted; the summary states why, while annotations and the summary still report findings and the `results.sarif` artifact is still written when `sarif: true`.
- Action input `comment: false`: no comment and no lookup.
- No instruction files found: no comment.

The comment body is the same bytes across supported runners for the same result. See [Read the outputs](../how-to/read-outputs.md) for examples.
