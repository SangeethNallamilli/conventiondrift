# `exceptions` checker

Compares bare, broad and specific `except` clauses. Only prohibitions are mapped, for example "Do not use bare except.", "Never catch Exception." or "Do not use bare except or catch Exception."

## What it detects

Every `except` or `except*` clause is one site at its `except` keyword:

- `bare-except`: `except:` with no type.
- `broad-except`: a clause catching `Exception` or `BaseException`, written by name, as `builtins.Exception` / `builtins.BaseException`, or inside a tuple.
- `specific`: any other `except` clause, such as `except ValueError:` or `except KeyError:`.

Rule phrases recognized as options include "bare except(s)", "bare exception(s)", "bare-except", "catch Exception", "catching Exception", "except Exception", "broad / generic / blanket except or exception(s)" and `BaseException`.

## Limits

- Only rules that forbid an option are mapped. A rule that asks for something, such as "Always catch Exception", or mixes asking and forbidding, is Not verifiable and never warns.
- Test and script files count like any other file; the spec makes no exception for them.
- Exception aliases and re-exports are not resolved: only the names `Exception`, `BaseException` and `builtins.Exception` / `builtins.BaseException` are read as broad.
- A `try` with no `except` clause has no site; `finally` and `else` are not sites.

## How to silence it

- **Silence one rule:** use the inline marker or a config `ignore` entry by `file` and `line` or by `text`.
- **Rewrite as a positive rule or narrow it:** a sentence with no prohibition is Not verifiable.
- **Exclude paths:** add a path or glob under `exclude`, or use the Action's `exclude` input or the CLI `--exclude` flag.
- **Disable the checker:** set `checkers.exceptions.enabled: false`.
