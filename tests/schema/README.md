# Vendored test schemas

## `sarif-2.1.0.json` provenance header

`sarif-2.1.0.json` is the official OASIS SARIF 2.1.0 (errata 01) JSON schema, vendored
unchanged as a **test-only** fixture (CON-69, D-TL-106). JSON has no comment syntax, so this
README is the header note; the fixture stays byte-identical to upstream so its SHA-256 is a
meaningful pin. Do not edit it by hand.

| Field | Pin |
|---|---|
| Source URL | <https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json> |
| Upstream repository | <https://github.com/oasis-tcs/sarif-spec> |
| Upstream commit | `a560296ca8c921f3bdb8d4a8db57ab83dae968a7` |
| Upstream path | `sarif-2.1/schema/sarif-schema-2.1.0.json` (git blob `0f58372b548f60c84d20fca77687435e71b3b3a3`) |
| SHA-256 | `c3b4bb2d6093897483348925aaa73af03b3e3f4bd4ca38cef26dcb4212a2682e` |
| Size | 112,768 bytes |
| License | OASIS IPR Policy, RF on RAND Terms Mode; see the upstream [LICENSE.md](https://github.com/oasis-tcs/sarif-spec/blob/a560296ca8c921f3bdb8d4a8db57ab83dae968a7/LICENSE.md) |

The bytes match both the OASIS source URL above and the upstream file at the pinned commit.

`tests/schema/sarif-2.1.0.sha256` records the digest. Tests read the fixture from disk through
`jsonschema` (already pinned in `requirements/dev.txt`); they never fetch the schema or any
`$ref` over the network. The schema is not packaged and is not a runtime dependency.
