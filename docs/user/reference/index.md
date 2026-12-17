# Full reference

The pages below document every stable user-facing interface. The internal benchmark statistics hook is not user documentation and has no page.

| Item | What it covers | Page |
|---|---|---|
| I-1 | Command-line interface, commands, flags, formats and the comment-body output option | [I-1 Command-line interface](i-1-cli.md) |
| I-3 | Pull request comment identification line, identity checks and lifecycle | [I-3 Pull request comment](i-3-comment.md) |
| I-4 | Exit status 0 to 4, precedence and when each status applies | [I-4 Exit status](i-4-exit-status.md) |
| I-5 | Action inputs, defaults, outputs, permissions and event rules | [I-5 Action inputs and outputs](i-5-action.md) |
| I-6 | Config file schema, defaults, ranges and validation | [I-6 Config file](i-6-config.md) |
| I-7 | Exact inline ignore marker and attachment rules | [I-7 Inline ignore marker](i-7-inline-ignore.md) |
| I-8 | Exact money-name list and identifier splitting | [I-8 Money-name list](i-8-money-names.md) |
| I-9 | JSON report shape, formatting, sorting and raw-data contract | [I-9 JSON report](i-9-json-report.md) |

## Exact forms to check first

- **Comment identification line (I-3):** `<!-- conventiondrift:sticky v1 -->` on line 1 of every conventiondrift comment, with no leading whitespace. See [I-3 Pull request comment](i-3-comment.md).
- **Inline ignore marker (I-7):** `<!-- conventiondrift: ignore -->`, case-sensitive with single spaces, on the rule's line or alone on the line directly above. See [I-7 Inline ignore marker](i-7-inline-ignore.md).
- **Money-name list (I-8):** `price`, `prices`, `amount`, `amounts`, `total`, `totals`, `subtotal`, `cost`, `costs`, `cents`, `fee`, `fees`, `balance`, `payment`, `refund`, `tax`, `discount`, `salary`, `wage`, `revenue`. `size` and `sizes` are not included. See [I-8 Money-name list](i-8-money-names.md).
- **Comment-body output option (I-1):** `--comment-out PATH` writes the exact raw Markdown body the Action posts, including the identification line as line 1, with no rendering; nothing is written when there is no comment. `--format` accepts `text`, `json` and `sarif`. See [I-1 Command-line interface](i-1-cli.md#comment-body-output).
