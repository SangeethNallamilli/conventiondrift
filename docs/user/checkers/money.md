# `money` checker

**Experimental and off by default.** When enabled, it compares integer-cents values with float literals on assignments whose name is on the fixed money-name list. Rule sentences say "integer cent(s)", as two words or joined by a hyphen or underscore, for example "Store money as integer cents." or "Store money as integer-cents."

## What it detects

A target is a site only when its identifier, split into words at `_` and camelCase boundaries and lowercased, contains a word from the [I-8 money-name list](../reference/i-8-money-names.md). Named targets include assignment targets (`price = ...`, `obj.price = ...`) and keyword argument names (`charge(amount=...)`).

- **Following (`integer-cents`):** the value is an integer literal (a leading unary `+` or `-` is allowed), a `Decimal(...)` call (by name or attribute ending in `Decimal`), or a name or attribute ending in `_cents`.
- **Contradicting (`float`):** the value is a float literal, with or without a leading unary sign. `bool` literals are not integers and are not sites.

Plain assignments, annotated assignments, augmented assignments (`price += 0.5`), assignment expressions and keyword arguments are inspected. Other values such as strings or calls other than `Decimal(...)` are not sites, and targets not named like money are not sites even when they hold a float.

## Limits

- The name list is fixed and small. `size` and `sizes` are deliberately not on it. The list is data, not a promise to cover every English money word.
- This checker is experimental and off by default. Leaving it off means its rules are not evaluated and produce no warning; the summary marks the checker "experimental, off by default". When it is enabled, its results are labelled "experimental".
- Only direct assignments and keyword arguments are inspected; a money value returned from a helper or stored through a computed key is not a site.
- `Decimal(...)` is recognized by name without import tracking. Other exact-money types are not counted as `integer-cents`.
- A rule naming a different money convention, or one that prefers floats, is not mapped by this checker.

## How to silence it

- **Leave it off:** it is disabled by default. An explicit `checkers.money.enabled: false` states the same thing.
- **Silence one rule:** use the inline marker or a config `ignore` entry by `file` and `line` or by `text`.
- **Exclude paths or narrow scope:** add an `exclude` glob or place the rule in a nested instruction file so its scope is that folder.
- **Disable after enabling:** set `checkers.money.enabled: false`.
