# Evaluation accuracy

**Published run:** `eval/output.json` at evaluation-set commit `1a01809abc8b9955b914b0a7746176404f9cf237` (manifest SHA-256 `a475ada4179df4bba1a00f1fe87104d7951be77bc0212e9e1389f0aec00bd0dc`). Every measured number in the table is read from that file; the evaluation-set counts also come from `eval/real/selection.json`, `eval/real/labels/audit-3.json`, `eval/real/labels/blind-25.json` and `eval/manifest.json`.

## Evaluation set

The committed run has **92 entries: 68 synthetic and 24 real**. The real side started from 30 selected repositories. 3 adjudicated audit repositories are excluded from the blind metrics, leaving 27 blind repositories. 25 carry labels; 2 have no recognised rule at their pinned SHA and stay in the denominator at 0 labels. One labelled entry (`real/nextlevelbuilder/ui-ux-pro-max-skill`) exits 3 with a `history` error, so 24 real entries were evaluated.

The selection rule is B-v1: the top 1,000 Python repositories by stars, archived and forks excluded, at most 80,000 KB, six permissive licences (MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC, MPL-2.0), and a topic gate that removes repositories whose product is one of the modelled facilities. It is Python-only and permissively licensed; that is a limit of the set, not a property of the tool. The full rule and its exclusions are in `eval/real/README.md` and `eval/real/selection.json`.

## Measured numbers

| Metric | Value |
|---|---:|
| Entries | 92 |
| Synthetic entries | 68 |
| Real entries | 24 |
| Combined Stale verdicts | 24 |
| Combined correct Stale verdicts | 24 |
| Combined Stale precision | 100.0% |
| Synthetic Stale verdicts | 24 |
| Synthetic correct Stale verdicts | 24 |
| Synthetic Stale precision | 100.0% |
| Real Stale verdicts | 0 |
| Real correct Stale verdicts | 0 |
| Real Stale precision | not computable (null) |
| Synthetic Stale fixtures | 24 |
| Synthetic Stale labels | 24 |
| Synthetic Stale recovered | 24 |
| Synthetic Stale recall | 100.0% |
| Synthetic label recall | 100.0% |
| Gate passed | false |
| Real labels total | 292 |
| Real Stale labels | 0 |
| Real Stale repositories | 0 |
| Real repositories meeting the labels-per-repo floor | 23 |
| Real repositories total | 27 |

## What the numbers mean

Combined Stale precision is **100.0% (24/24)**. All 24 correct Stale verdicts are synthetic: the synthetic set is **24/24 (100.0%)**. The real corpus produced **0 Stale verdicts**, so real precision is **not computable (null)**. The combined 100.0% therefore says nothing about real-world precision yet; no real-world precision number is published.

Synthetic Stale recall is **24/24 (100.0%)** and synthetic label recall is **24/24 (100.0%)**.

## Gate

The gate did **not** pass (`passed: false`). There are two independent causes:

1. **One run error.** `real/nextlevelbuilder/ui-ux-pro-max-skill` exits 3 with a `history` component error on a full clone, so its labels are not evaluated.
2. **Three B floors fail.** `real_stale_labels` is 0 against 20; `real_stale_repos` is 0 against 10; `real_labels_per_repo` is 23 of 27 repositories against a floor of 2. The `real_labels_total` floor passes at 292 against 120.

AC-N1.2 and AC-N1.3 are **not met** by this run. The floors, labels and fixtures were not changed after the measurement.

## Evaluation-set version

- `eval_set.commit`: `1a01809abc8b9955b914b0a7746176404f9cf237`
- `eval_set.manifest_sha256`: `a475ada4179df4bba1a00f1fe87104d7951be77bc0212e9e1389f0aec00bd0dc`
- `eval_set.manifest_dirty`: false

## Method

Labels were written blind from the instruction file and the code at the pinned SHA, before the tool was run against that repository. Comparison is exact on the tuple `(checker, instruction file path, whitespace-normalised rule sentence)`. Real repositories are cloned at their pinned SHA in `eval/real/selection.json`; the branch is never used. The run uses `scan` mode, and no repository is executed, built or installed. No threshold, label or fixture was changed after the run.

## Rerun

From the repository root:

```sh
python3 tools/run_eval.py --manifest eval/manifest.json --allow-clone --json
```

This writes `eval/output.json` by default (`--out` overrides the path), needs the 25 real manifest entries cloned, and exits 1 on the measured floors above.
