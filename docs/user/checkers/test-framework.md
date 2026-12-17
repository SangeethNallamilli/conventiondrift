# `test-framework` checker

Compares pytest-style test functions with `unittest.TestCase` classes in test files. Rule sentences name `pytest` (or `py.test`) or `unittest` (or `unittest.TestCase`).

Examples: "Use pytest, not unittest."; "Prefer pytest over unittest."; "Avoid unittest."

## What it detects

Only test files have sites. A path is a test file when a folder named `tests` or `test` appears at any depth, or the file is `conftest.py`, or its name starts with `test_` or ends with `_test.py` (all case-sensitive).

In a test file:

- A class with `TestCase` or `IsolatedAsyncioTestCase` among its bases (by name or as `unittest.TestCase` / `unittest.IsolatedAsyncioTestCase`) is one `unittest` site at the `class` line.
- A module-level `def test_*` or `async def test_*` is one `pytest` site at its `def` line.
- A `test_*` method of a pytest-style class, meaning a class whose name starts with `Test` and has no base other than `object`, is one `pytest` site at its `def` line.

## Limits

- Names are matched as written with no import tracking. A subclass of a project's own `TestCase` subclass is not recognized as a `unittest` site.
- Methods of a `TestCase` subclass are part of that class's one site and are not separate sites.
- Test functions under a module-level `if` or inside a function are not sites.
- Files outside the test-file patterns are not scanned for sites, even if they contain functions named `test_*`.

## How to silence it

- **Silence one rule:** use the inline marker or a config `ignore` entry by `file` and `line` or by `text`.
- **Exclude test paths:** add a path or glob under `exclude`, or use the Action's `exclude` input or the CLI `--exclude` flag.
- **Disable the checker:** set `checkers.test-framework.enabled: false`.
