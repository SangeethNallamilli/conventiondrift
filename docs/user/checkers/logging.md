# `logging` checker

Compares logging calls with `print()` calls. Rule sentences mention `logging`, `logger` or `print`.

Examples: "Use logging, not print."; "Never use print()."; "Use print() for debug output."

## What it detects

- **Following sites (`logging`):** a call to one of the logging methods `debug`, `info`, `warning`, `warn`, `error`, `exception`, `critical`, `fatal` or `log` on a receiver whose name looks like a logger. The receiver is the module or an object named `log` or `logging` (case-insensitive, surrounding underscores ignored), any name containing `logger`, `self.logger`, or a call to a factory named `getLogger(...)`.
- **Contradicting sites (`print`):** a call to the built-in name `print(...)`.

`print()` calls in script files are not sites. The default `script-paths` patterns are `**/tests/**`, `**/test/**`, `**/scripts/**`, `**/bin/**`, `**/test_*.py`, `**/*_test.py` and `**/conftest.py`; a module declared as a console-script entry point in `pyproject.toml` and code inside an `if __name__ == "__main__":` block are also script context. Logging calls always count, in script files too.

## Limits

- Matching is static and by name. Aliases and rebound names are not followed: `from logging import info; info()`, `p = print` and `from builtins import print as p` are not counted as sites.
- Logging calls are matched by receiver name, so `logger.info(...)` or `log.warning(...)` counts even when the logger comes from a third-party library such as `structlog`.
- Chained calls such as `structlog.get_logger().info()` are not counted, because only the `getLogger` factory name is recognized.
- Only the built-in name `print` is recognized; `builtins.print(...)` is not counted.
- A print inside a `__main__` block nested inside a function or class does not count as a main guard.

## How to silence it

- **Silence one rule:** add `<!-- conventiondrift: ignore -->` to the rule's line or alone on the line above it, or list it under `ignore:` in `.conventiondrift.yml` by `file` and `line`, or by `text`.
- **Change what counts as a script:** set `checkers.logging.script-paths` in the config file to the glob patterns whose `print()` calls should be ignored; this replaces the default list. Logging calls still count everywhere.
- **Disable the checker:** set `checkers.logging.enabled: false`.
- **Exclude files:** add a path or glob under `exclude` in the config file, or use the Action's `exclude` input or the CLI `--exclude` flag. Use `paths` or the Action's `paths` input to choose a different instruction file.
