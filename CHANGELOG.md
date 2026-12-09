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

- Scan-mode discovery reuses a folder handle within one pass instead of reopening the folder chain for every file, and revalidates the handle on every read (no-follow lstat and an inode match; the containment check still refuses any path that leaves the root). On the 10k-file discovery fixture the median drops from 0.972 s to 0.831 s over five interleaved cycles, and the full scan from 1.499 s to 1.348 s (CON-77). File lists and bytes are unchanged for a static tree; a folder moved outside the root or replaced by a link is reopened or refused as before.

### Deprecated

### Removed

### Security
