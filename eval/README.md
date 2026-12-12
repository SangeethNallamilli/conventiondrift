# Evaluation fixtures (CON-33 A1 + A2)

This directory holds the synthetic evaluation set. Every checker has one
`Holds`, three `Stale`, one `Migrating`, one `Contested`, one `Insufficient
data` and one `Not verifiable` cell, plus the four AC-N1.5 doubtful-evidence
shapes under `n1-5/`. CON-33 B adds 27 selected real repositories; 25 carry
labels and 2 yield no recognised rule (see `eval/real/README.md`).

## Layout

- `eval/manifest.json` — `schema_version: 1`, 68 synthetic entries and 25
  labelled real entries (CON-33 B); the three adjudicated audit repositories
  are separate in `eval/real/labels/audit-3.json`.
- `eval/synthetic/<checker>/<holds-01|stale-01|stale-02|stale-03|migrating-01|contested-01|insufficient-01|not-verifiable-01>/`
  — the eight cells for each checker.
- `eval/synthetic/n1-5/{ambiguous,conflict,insufficient,non-stale}/` — the four
  shapes that must not warn.

The committed fixture directories are the generated working trees. Each one is
also a git repository when generated; `tools/gen_eval_fixtures.py` initializes
it with fixed author and committer dates, so `scan` can read history without a
wall-clock dependency. Running the generator leaves the tracked files
unchanged and recreates only the ignored `.git` metadata.

## Reproduce

```sh
python tools/gen_eval_fixtures.py
python -m conventiondrift scan --repo eval/synthetic/logging/holds-01 \
  --format json --output /tmp/report.json
pytest tests/eval/test_manifest_integrity.py
```

`--out DIR` writes `DIR/synthetic/` and `DIR/manifest.json`; the integrity test
uses it to prove regeneration is byte-identical to what is committed.

## Labels

Each manifest entry is a `scan` entry with `kind: synthetic`, `url: null`,
`sha: null`, and a `labels` list:

```json
{"checker": "logging", "file": "AGENTS.md",
 "rule_text": "Use logging, not print.", "expected": "Holds"}
```

Matching is exact on `(checker, instruction file path, whitespace-normalised
rule sentence)`. The test fails when a report rule has no label, a label has no
report rule, or the expected verdict differs.

`checker` is `null` for a rule the tool cannot map to one checker: the AC-N1.5
ambiguous shape and the eight per-checker `Not verifiable` cells. Those labels
match on file and normalised sentence only, as the contract addendum says; the
harness never guesses a checker id.

## Blind labelling

Labels were written from each `AGENTS.md` and its fixture code before the tool
was run on that fixture. The first commit SHA containing the labels is recorded
in the PR. The expected verdict is never changed to fit the tool; a fixture
whose label disagrees with its verdict is reported, not relabelled.

One narrow correction is allowed. A label's `rule_text` may be corrected when
the sentence is not a rule the extractor recognises at all, because a fixture
that produces no report rule proves nothing. In that correction the expected
verdict must not change, and `checker: null` must stay null. The correction
must be disclosed in the PR that makes it, with the reason. The named instance
is `9c08cab`, which corrected the `rule_text` of the four `not-verifiable-01`
fixtures for logging, http-client, test-framework and string-format; their
expected verdict stayed `Not verifiable` and all other 44 new labels were
unchanged.

## History

Every fixture carries `history-days: 3650` in `.conventiondrift.yml`. The fixed
commit date is `2026-12-01T00:00:00+00:00`, so the sites stay inside the recent
window for about ten years without generation reading the clock.

Migrating fixtures have a second, older commit dated `2010-01-01T00:00:00Z`.
Its sites stay outside the 3650-day window, while the 2026 commit adds the three
recent following sites, so recent adherence differs from overall adherence and
the fixture cannot reach `Migrating` by accident of a missing window.
