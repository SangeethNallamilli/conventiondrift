# Platform notes

These notes cover supported runners, operating systems, Python and Git versions, and the platform limits recorded in the project's skip register.

## Supported platforms

### GitHub Action

GitHub-hosted Linux x64 runners:

| Runner label | Image |
|---|---|
| `ubuntu-latest` | Ubuntu 24.04 on 2026-11-12 |
| `ubuntu-24.04` | Ubuntu 24.04 |
| `ubuntu-26.04` | Ubuntu 26.04 |
| `ubuntu-22.04` | Ubuntu 22.04 |

Not supported in v1: arm64 Linux runners, `ubuntu-slim`, self-hosted runners, and macOS or Windows runners for the Action.

### Command-line tool

| OS | Version tested in CI |
|---|---|
| Linux | Ubuntu 24.04 x64 (`ubuntu-latest`) |
| macOS | macOS 26 arm64 (`macos-latest` on 2026-11-12) |
| Windows | Windows Server 2025 x64 (`windows-latest` on 2026-11-12) |

### Python and Git

- **Python:** 3.11, 3.12, 3.13, 3.14 and 3.15 are the supported versions at release time. The list is re-confirmed at release.
- **Git:** 2.30 or newer is required. The git-minimum CI leg runs Git 2.30.9. The reader passes all hardening settings on every Git subcommand call, including `log.diffMerges=first-parent` and `safe.bareRepository=explicit`, and sets `GIT_NO_LAZY_FETCH=1` in its fixed environment. Those settings take effect on Git 2.31, 2.38 and 2.44 respectively. Older supported Git ignores keys or variables it does not understand, and the Git 2.30 floor contract still runs and passes.
- **Action Python:** the Action runs on the runner's preinstalled Python 3.11 or newer and never downloads another Python. A file whose syntax is newer than that runner interpreter is listed under skipped files as a syntax error and is not analyzed. For nested f-string forms (PEP 701) that means Python 3.12 or newer is needed to analyze them.

## Platform notes from the skip register

The test suite keeps a platform skip register so a test is skipped only when its precondition cannot be set up on that platform. The entries below summarize the register; the behavior they cover is still verified on another leg or by a platform-specific variant.

### Host-gated checks

- Benchmark and near-cap timing tests run only in the dedicated `bench` job (`CD_BENCH=1`), not in ordinary test legs, where a wall-clock timing would measure the runner instead. The product time budgets are unchanged.
- The traceability check against real project documents runs in the CI jobs that set `CD_TEAM_DOCS`: `test` and `test-macos` on non-pull-request runs, and `test-traced` on pull requests. It does not run in the Git-minimum job, which does not set that variable; it is a project CI check, not a product limit.

### Python version-gated checks

- PEP 701 nested f-strings are parsed only on Python 3.12 and newer; the 3.11 legs run the forms that interpreter supports, and a 3.12+ leg runs the nested forms.
- `ntpath.isreserved` exists only on Python 3.13+; the agreement check runs on 3.13+ legs.
- CPython 3.12 has a known quadratic `ast.parse` path for f-string-heavy modules (CPython issue gh-155525); the linear-time budget test is skipped on the 3.12 leg, while correctness tests still run there and other interpreters verify the linear budget.

### Git version-gated checks

The Git 2.30 floor job runs the safety pins and the floor contract, and the product still passes all three settings there. Three feature-specific behavior checks are skipped below the Git version that understands the setting: `log.diffMerges` below 2.31, `safe.bareRepository` below 2.38 and `GIT_NO_LAZY_FETCH` below 2.44. Newer legs verify those features.

### Windows

- Windows has no POSIX mode bits or execute bit, so POSIX permission, read-only and `chmod 000` fixtures cannot deny access there; POSIX non-root legs verify permission enforcement and mode preservation. The Windows exact-name Git test covers the non-executable POSIX Git contract.
- Windows has no `dir_fd`, `openat`, `O_NOFOLLOW`, FIFOs, `AF_UNIX` sockets, `/dev/null`, `/dev/fd`, `/proc` or POSIX sessions. Tests whose fixture needs one of those are skipped on Windows and run on POSIX legs; Windows variants cover the corresponding Windows path (reparse points and junctions, process groups, PATHEXT Git resolution, `CREATE_NEW_PROCESS_GROUP`).
- NTFS and Win32 forbid `:`, tab, newline, reserved device names (such as `CON` and `NUL`), a raw `0xff` byte and 255-character names without long-path support. Fixtures needing those names run on POSIX or macOS; Windows runners verify refusal and escaping for names they can create.
- Windows names are UTF-16, so a fixture made of raw non-UTF-8 bytes is built on Linux; Windows verifies unsupported-path reporting for names that can occur there.
- Creating symlinks on Windows runners may need Developer Mode. The symlink-capability skip is optional: when a runner cannot create a symlink fixture, that fixture is skipped as optional, not failed.

### macOS and Linux-specific checks

- macOS has no `/proc`, so open descriptor counting and zombie detection are not available there; the Linux legs verify them. Desktop counts are still checked where the platform provides them.
- APFS on macOS rejects non-UTF-8 file names (`EILSEQ`), so the raw-byte name fixture runs on Linux; macOS verifies unsupported-path handling for names it accepts.
- The Git-minimum container runs as root, so permission-denial fixtures cannot deny access there; non-root legs verify them.
- The Git-minimum container filesystem refuses very long tree names (`ENAMETOOLONG`); Ubuntu and macOS legs cover the long-path walk.
- Windows, macOS and Linux all exercise the same product code for reading files safely: symlinks and reparse points are never followed, special files are skipped, and files over the size limit or with unsupported names are listed as skipped instead of being read.

## Output portability

- Outputs use LF line endings in JSON, Markdown and SARIF; input files may use LF or CRLF and give the same rule lines.
- Paths inside reports are repo-relative POSIX paths, never absolute paths.
- The JSON report is ASCII-only with `\uXXXX` escapes, so it is valid UTF-8 on every platform.
- The Action supports only the GitHub-hosted Linux x64 runners listed above; use the CLI for macOS and Windows local runs.
