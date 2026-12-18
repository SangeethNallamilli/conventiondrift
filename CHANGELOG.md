# Changelog

All notable changes to conventiondrift are listed here, newest first.
Each release groups its changes under Added, Changed, Fixed, Deprecated, Removed and Security.
Breaking changes are marked **Breaking** and come with the steps you need to take.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Version numbers are set by the release engineer.

## [Unreleased]

## [0.1.0] - 2026-12-18

### Added

- `--allow-internal-errors` on `check` and `scan`: a best-effort run keeps exit 0 when an internal error was recorded and `fail-on` is `none`. The Action entry has no opt-out.
- Optional native arena parser and built-in extractors (CON-59 Slice 2B): when `_native_parse` is built and every enabled AST checker is an exact built-in identity with built-in options, the walker parses a certified ASCII Python subset in C, computes `main_guard_spans`, the `ast_nodes` inventory and exact built-in checker sites. Custom, standin or faulty checkers, uncertified syntax and hostile or undecodable bytes keep the existing Python parse/walk path and skip reasons; the pure-Python fallback and outputs are unchanged. The extension is built as an optional stable-ABI (abi3) binary alongside the native walker and report writer. Local 500-file B10k slice: 0.398 s native vs 3.118 s pure Python (7.83x, local developer measurement).

### Changed

- **Breaking (report format):** `--format json` and the Action JSON report now emit schema `conventiondrift-report/3`, with compact columnar site data (`cols`, `flags`, `lines`, `option_ids`, `option_names`, `paths`). All fields, values, ordering, raw-string escaping and determinism are unchanged; the B10k report is about 99 MB instead of 590 MB in v2 and 1.95 GB in v1. JSON report consumers must read site rows from the v3 columns; schemas `conventiondrift-report/1` and `/2` are no longer emitted. See [`docs/user/reference/i-9-json-report.md`](docs/user/reference/i-9-json-report.md) (CON-59).
- Compare-mode discovery reads git blobs in bounded pipelined chunks through the long-lived `cat-file` processes, shares one read across paths with the same blob ID, streams results so large or duplicate generated files stay memory-bounded, and checks generated-file headers without splitting each whole file. File lists, skip reasons, reports and limits are unchanged; on the E.12 benchmark layout local discovery fell from 4.04 s to 2.29 s (CON-59).
- The I-9 JSON report is streamed in bounded chunks instead of being built as one string and then a second byte copy (CON-87). The bytes are unchanged (same size and SHA-256 on the benchmark report). On the 10k-file benchmark repo the report stage fell from 49.9 s to 11.2 s (medians of five runs) and peak memory from 12.3 GB to 2.1 GB. `--output` still echoes the JSON to stdout, as AC-F6.12 requires.
- **Breaking (behavior change, CON-78):** an internal error now exits 3 under every `fail-on`, including `none`. `fail-on` turns off gating on findings, never on whether the run worked; previously a run with `fail-on: none` exited 0 even when a component failed and the report was incomplete. The error is still reported in the job summary's Internal error section (or stderr). To keep the old exit 0 for a best-effort run, pass `--allow-internal-errors` (CLI only).

### Fixed

- Scan mode no longer fails with an internal `ValueError` on a manifest-only repository (a package-manager rule with `requirements.txt` or `poetry.lock` evidence but no Python files). Scan mode is now passed to history explicitly, so manifest sites are dated against `HEAD` and the run exits 0 with a normal verdict (CON-84).
- Compare-mode reports now add a note when base-side analysis skipped a file it could not parse (syntax error, parser cap exceeded, or undecodable bytes) that the head report does not already list, so incomplete before counts are visible; "Skipped files" still lists the analyzed head tree only (CON-83).
- History now notes when the S4 pre-window stop (200 consecutive commits dated before the window) ends the walk before older commits are read, so the summary's Notes section and the text report say recent adherence may be incomplete; the JSON report intentionally omits `Result.notes` (CON-98).
- When a new PR comment was posted but a concurrent run and a new push left an older comment in place, the run now reports that it posted the comment and keeps the head-moved note, including when the time limit runs out (CON-80).
- Scan-mode discovery reuses a folder handle within one pass instead of reopening the folder chain for every file, and revalidates the handle on every read (no-follow lstat and an inode match; the containment check still refuses any path that leaves the root). On the 10k-file discovery fixture it is roughly 10 to 20 percent faster over five interleaved cycles (CON-77). File lists and bytes are unchanged for a static tree; a folder moved outside the root or replaced by a link is reopened or refused as before.

### Deprecated

### Removed

### Security

- Protected release workflow (T-041 / CON-54): a protected final `vX.Y.Z` tag on `main` builds the wheel, sdist and Action archive from one `src/` with a byte-identical hash match, rejects shipped `tests/` code or testkit/fault-seam identifiers, writes `SHA256SUMS` and a release manifest, signs a Sigstore build provenance attestation, and creates only a draft GitHub release. PyPI trusted publishing (OIDC only, no password or token) is a separate manual `publish=true` dispatch inside the `release` environment after the release gate. See `RELEASING.md`.
