# Vendored test schemas

`sarif-2.1.0.json` is the official OASIS SARIF 2.1.0 (errata 01) JSON schema.

- Source: <https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json>
- SHA-256: `c3b4bb2d6093897483348925aaa73af03b3e3f4bd4ca38cef26dcb4212a2682e`
- Size: 112,768 bytes

`test_ac_f6_10_schema_valid` validates the renderer's document against this file.
`test_vendored_sarif_schema_sha256_matches_record` fails if the file drifts from the
recorded digest. The schema is test-only: it is not packaged and is not a runtime
dependency.
