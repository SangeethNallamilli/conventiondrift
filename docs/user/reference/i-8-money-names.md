# I-8 Money-name list

The `money` checker treats a value as "named like money" when its identifier is split into words at `_` and camelCase boundaries, each word is lowercased, and at least one word is on this fixed v1 list:

`price`, `prices`, `amount`, `amounts`, `total`, `totals`, `subtotal`, `cost`, `costs`, `cents`, `fee`, `fees`, `balance`, `payment`, `refund`, `tax`, `discount`, `salary`, `wage`, `revenue`

That is 20 words. `size` and `sizes` are deliberately not on the list. The list is data, not a promise about every English money word.

## Splitting examples

- `total_cents` splits to `total`, `cents`; both are on the list.
- `unitPrice` splits to `unit`, `price`; `price` is on the list.
- `amountDue` splits to `amount`, `due`; `amount` is on the list.
- `subtotal2` splits to `subtotal`, `2`; `subtotal` is on the list.
- `size` splits to `size`, which is not on the list, so it is never a site even when assigned a float.

## What follows or contradicts "Store money as integer cents."

For a target whose name contains a money word:

- **`integer-cents` (follows):** an integer literal (with optional unary `+` or `-`), a `Decimal(...)` call, or a name or attribute ending in `_cents`.
- **`float` (contradicts):** a float literal (with optional unary `+` or `-`). Boolean literals are not integers and are not sites.

Other values such as strings or non-`Decimal` calls are not sites. See [`money` checker](../checkers/money.md) for evaluated targets and limits.
