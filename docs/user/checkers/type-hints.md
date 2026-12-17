# `type-hints` checker

Compares functions with type annotations against functions without them. Rule sentences say "type hint(s)" or "type annotation(s)", as two words or joined by a hyphen, for example "Always use type hints." or "Don't use type hints."

## What it detects

Every `def` and `async def` is one site at its `def` line:

- `annotated`: the function has at least one annotation on a counted parameter or on its return value. A first positional parameter named `self` or `cls` is ignored, so annotating only `self` does not make a method annotated.
- `unannotated`: the function has no counted annotation.

Both tester and script files count like any other file.

## Limits

- Lambdas cannot be annotated and are not sites.
- Only "type hint(s)", "type-hints" and "type annotation(s)" / "type-annotations" name the option. Other words such as "annotate", "typed" or "mypy" are not read, so rules using them are Not verifiable.
- A rule that limits type hints to some functions or files is Not verifiable and never warns. The limiting words are `public`, `private`, `internal`, `exported`, `api(s)`, `interface(s)`, `endpoint(s)`, `new`, `test(s)`, `script(s)` and `library`/`libraries`. For example, "Use type hints in public APIs." and "Add type hints to new code." are Not verifiable. Words that do not narrow the scope below the whole tree, such as `function(s)`, `method(s)`, `class(es)`, `code`, `module(s)`, `package(s)`, `all` and `every`, still map.
- The checker does not check annotation correctness or coverage of individual parameters; a function is annotated when any counted parameter or the return has an annotation.

## How to silence it

- **Silence one rule:** use the inline marker or a config `ignore` entry by `file` and `line` or by `text`.
- **Narrow a rule in words:** a sentence naming a subset such as public APIs or new code is Not verifiable and never warns.
- **Exclude paths:** add a path or glob under `exclude`, or use the Action's `exclude` input or the CLI `--exclude` flag.
- **Disable the checker:** set `checkers.type-hints.enabled: false`.
