# Checkers

A checker recognizes rules about one convention family and counts the code sites that follow or contradict those rules. Only rules mapped to a checker are measured; an unrecognized or ambiguous sentence is Not verifiable and never warns.

| Checker id | Compares | Default | Page |
|---|---|---|---|
| `logging` | logging calls and `print()` calls | enabled | [logging](logging.md) |
| `http-client` | `requests`, `httpx`, `aiohttp` and `urllib` calls | enabled | [http-client](http-client.md) |
| `test-framework` | pytest-style tests and `unittest.TestCase` classes | enabled | [test-framework](test-framework.md) |
| `money` | integer cents and floats on money-named values | off, experimental | [money](money.md) |
| `string-format` | f-strings, `.format()` and `%` formatting | enabled | [string-format](string-format.md) |
| `exceptions` | bare, broad and specific `except` clauses | enabled | [exceptions](exceptions.md) |
| `type-hints` | annotated and unannotated functions | enabled | [type-hints](type-hints.md) |
| `package-manager` | pip, Poetry, uv and PDM evidence files | enabled | [package-manager](package-manager.md) |

## Common ways to silence a rule

Every checker can be turned off or its rules ignored. The per-checker pages give the specific notes; the mechanisms are shared:

- **Disable the checker** for the whole run in `.conventiondrift.yml` under `checkers.<id>.enabled: false`.
- **Ignore one rule** in the config file with an entry under `ignore:` naming its `file` and `line`, or matching its `text`.
- **Mark the rule inline** in the instruction file with `<!-- conventiondrift: ignore -->` on its line or alone on the line directly above.
- **Exclude paths** so code in those paths is not counted.
- **Change the rule text** so the checker no longer maps it, or so it states a convention the code actually follows.

See [How to silence a rule](../how-to/silence-a-rule.md), [I-6 Config file](../reference/i-6-config.md) and [I-7 Inline ignore marker](../reference/i-7-inline-ignore.md).
