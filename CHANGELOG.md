# Changelog

All notable changes to conventiondrift are listed here, newest first.
Each release groups its changes under Added, Changed, Fixed, Deprecated, Removed and Security.
Breaking changes are marked **Breaking** and come with the steps you need to take.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Version numbers are set by the release engineer.

## [Unreleased]

### Added

- `--allow-internal-errors` on `check` and `scan`: a best-effort run keeps exit 0 when an internal error was recorded and `fail-on` is `none`. The Action entry has no opt-out.

### Changed

- **Breaking (behavior change, CON-78):** an internal error now exits 3 under every `fail-on`, including `none`. `fail-on` turns off gating on findings, never on whether the run worked; previously a run with `fail-on: none` exited 0 even when a component failed and the report was incomplete. The error is still reported in the job summary's Internal error section (or stderr). To keep the old exit 0 for a best-effort run, pass `--allow-internal-errors` (CLI only).

### Fixed

- Scan-mode discovery reuses the validated folder handle for every file read in the same folder, instead of reopening the folder chain per file. The near-cap B10k discovery stage drops by about 30% (CON-77), keeping the 5 s ceiling on shared runners; no behavior or skip reason changes.

### Deprecated

### Removed

### Security
