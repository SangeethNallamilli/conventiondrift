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

- Scan-mode discovery reuses a folder handle within one pass instead of reopening the folder chain for every file, and revalidates the handle on every read (path lstat, inode match, no symlinked component). On the 10k-file discovery fixture the median drops from 0.926 s to 0.841 s over three cycles on one quiet host (CON-77); there is no measurable gain on a slow shared runner. File lists, bytes and skip reasons are unchanged; a folder moved, replaced or relinked during a scan is reopened or refused as before.

### Deprecated

### Removed

### Security
