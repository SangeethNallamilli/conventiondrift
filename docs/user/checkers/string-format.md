# `string-format` checker

Compares f-strings, `str.format` calls and `%` formatting. Rule sentences name one of those options.

Examples: "Use f-strings for string formatting."; "Use f-strings, not .format()."; "Don't use the % operator or .format()."

## What it detects

| Option | Sites |
|---|---|
| `f-string` | An f-string literal. The format spec inside a replacement field (`f"{x:>{w}}"`) is part of its f-string, not a separate site. |
| `format` | A call to `.format(...)` on a string literal, such as `"{}".format(x)`. |
| `percent` | A `%` expression whose left side is a string literal, such as `"%s" % x`. |

A rule names an option through these spellings: `f-string`, `f-strings`, `fstring`, `fstrings`, `f string`, `f strings`; `.format()` or `str.format`; `%s`, `%d`, `%r`, `% operator`, `% formatting`, `%-formatting`, `percent formatting`, `printf-style` or `printf style`. A bare `%` such as "90% coverage" is not read. Whole words only: `.format_map`, `config.formatter` and "100% style" name nothing.

## Limits

- Formatting through a name cannot be told from other code without types, so `template.format(x)` and `text % x` are not sites.
- Bytes literals are not sites, and logging arguments such as `logger.info("%s", x)` are not `%` expressions.
- A rule that limits the choice to some strings is Not verifiable and never warns. The limiting words are `log(s)`, `logging`, `logger(s)`, `message(s)`, `error(s)`, `exception(s)`, `sql`, `query`/`queries`, `url(s)`, `path(s)`, `template(s)`, `docstring(s)`, `comment(s)` and `output`. For example, "Log messages are f-strings." and "Error messages use %-formatting." are Not verifiable.
- The words "string formatting" alone name no option.

## How to silence it

- **Silence one rule:** use the inline marker or a config `ignore` entry by `file` and `line` or by `text`.
- **Narrow a rule in words:** a sentence that names the kind of strings it covers, such as "Log messages are f-strings.", is Not verifiable and never warns.
- **Exclude paths:** add a path or glob under `exclude`, or use the Action's `exclude` input or the CLI `--exclude` flag.
- **Disable the checker:** set `checkers.string-format.enabled: false`.
