# Evaluation fixtures (CON-33 A1)

This directory holds the synthetic evaluation set: one `Holds` and one `Stale`
fixture for each of the eight checkers, plus the four AC-N1.5 doubtful-evidence
shapes under `n1-5/`. Real repositories arrive in a later slice.

## Layout

- `eval/manifest.json` — `schema_version: 1` and one entry per fixture.
- `eval/synthetic/<checker>/<holds-01|stale-01>/` — the 16 checker cells.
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
report rule, or the expected verdict differs. `checker` is `null` only for the
ambiguous AC-N1.5 shape, where the tool maps the sentence to no single checker.

## Blind labelling

Labels were written from each `AGENTS.md` and its fixture code before the tool
was run on that fixture. The first commit SHA containing the labels is recorded
in the PR. If a fixture later disagrees with its label, the label is not edited
to fit the tool; the mismatch is reported instead.

## History

Every fixture carries `history-days: 3650` in `.conventiondrift.yml`. The fixed
commit date is `2026-12-01T00:00:00+00:00`, so the sites stay inside the recent
window for about ten years without generation reading the clock.
