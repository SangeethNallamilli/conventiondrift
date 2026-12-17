# `package-manager` checker

Compares the package manager a rule names with manifest and lockfile evidence in the repository. Rule sentences name `pip`, `poetry`, `uv` or `pdm` as a whole word, for example "Use uv for dependencies.", "Use Poetry for dependencies." or "Never use pip, use uv."

## What it detects

This checker reads manifests and lockfiles only; it does not read Python syntax. One evidence file or one evidence table is one site:

| Option | Evidence counted |
|---|---|
| `pip` | A file whose basename starts with `requirements` and ends with `.txt`, at line 1. |
| `poetry` | `poetry.lock` at line 1, or a `[tool.poetry]` (or sub-table) in `pyproject.toml` at its first table header. |
| `uv` | `uv.lock` at line 1, or a `[tool.uv]` (or sub-table) in `pyproject.toml`. |
| `pdm` | `pdm.lock` at line 1, or a `[tool.pdm]` (or sub-table) in `pyproject.toml`. |

Lockfiles are evidence by their presence and are never parsed. `pyproject.toml` is parsed with Python's standard-library `tomllib`; a dotted key or inline table for a manager table still counts at line 1. `setup.py` and `setup.cfg` are not evidence. File names such as `uv.lock` or `pip-tools` in a rule sentence do not name an option because they are not whole-word manager names.

## Limits

- **Known v1 limit:** this checker's sites are manifest and lockfile evidence, usually 1 to 3 sites per repository. With the default minimum of 5 relevant sites it reports **Insufficient data** in almost every real repository, so it will almost never warn in v1. v1 has no per-checker minimum. For example, a Poetry rule in a repository with only a `[tool.uv]` table in `pyproject.toml` and a `uv.lock` counts `uv.lock` as a contradicting site, but normally has too few sites to reach a warning.
- A `pyproject.toml` that cannot be parsed or is over the size limit is skipped and listed as a skipped file; it contributes no sites.
- Manifest sites are scoped like Python files: a root instruction file covers the whole repository; a nested instruction file only covers manifests in its folder and below.
- Both `[tool.uv]` and `uv.lock` count as separate sites when both exist, so a repository can have more than one site for the same manager.

## How to silence it

- **Silence one rule:** use the inline marker or a config `ignore` entry by `file` and `line` or by `text`.
- **Exclude evidence:** remove an unused lockfile or manifest table from the repository, or exclude its path under `exclude` if it should not be counted. Excluding a whole folder removes the manifests inside it.
- **Disable the checker:** set `checkers.package-manager.enabled: false`.
