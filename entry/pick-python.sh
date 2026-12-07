#!/usr/bin/env bash
# T-030 slice 2: choose the interpreter the Action runs under, or refuse to run.
#
# The caller does `PY="$(bash entry/pick-python.sh)"`, so this script prints exactly one
# absolute interpreter path on stdout and nothing else; every diagnostic goes to stderr.
#
# Selection order:
#   1. the runner tool cache ($RUNNER_TOOL_CACHE/Python, or $AGENT_TOOLSDIRECTORY/Python):
#      version-named directories only, real directories only (no symlinks), each with an
#      interpreter inside; the highest version wins;
#   2. PATH: `python3`, then `python`, resolved once to an absolute path;
#   and in both cases the candidate must answer `-I -c` with Python 3.11 or newer. `-I`
#   matters (SEC-SR004): without it a repository's PYTHONPATH or cwd package could answer
#   the check with a lie, and could then be the interpreter we hand the Action to.
#
# Nothing is persisted at all: no runner environment or output file is touched, and no
# file is created anywhere.
# The only external commands it runs are `command -v` (a builtin), `command -p readlink`
# (resolved from the system default PATH, never the repository's) and the candidate
# interpreter itself; everything else is a shell builtin. `BASH_ENV` is
# workflow-environment level and is not read or set by this script or by action.yml, so
# that is the outer limit of what the script can guarantee.
# No network, no pip, no download. Bash 3.2-compatible (macOS): no associative arrays,
# no mapfile, no ${var,,}; IFS is left untouched; nothing is eval'd.
#
# The failure text below is DERIVED for this ticket: ADR-0002 Amendment 3 (the source the
# ticket cites) is not in this repository, so this wording is ours, not a quoted spec line.
set -euo pipefail

NO_PYTHON="conventiondrift: error: Python 3.11 or newer is required; none was found in the runner tool cache or on PATH"
MIN_MAJOR=3
MIN_MINOR=11

fail() {
  printf '%s\n' "$NO_PYTHON" >&2
  exit 2
}

# The interpreter inside one version directory that actually answers as 3.11+, or nothing.
interpreter_in() {
  local dir="$1" name
  # Flat POSIX/Windows names first, then the architecture-qualified layouts the runner
  # tool cache uses: <version>/x64/... on Intel and <version>/arm64/... on ARM64 runners
  # (both spellings exist for the Windows `.exe` names too).
  for name in \
    bin/python3 bin/python python3.exe python.exe \
    x64/bin/python3 x64/bin/python x64/python3.exe x64/python.exe \
    arm64/bin/python3 arm64/bin/python arm64/python3.exe arm64/python.exe; do
    # Probe inside the loop: a broken, stubbed or too-old ``bin/python3`` must not cost
    # the whole version directory when ``bin/python`` beside it is a working 3.11. The
    # version always comes from the interpreter's own ``-I`` answer, never the name.
    if [ -f "$dir/$name" ] && [ -x "$dir/$name" ] && interpreter_is_new_enough "$dir/$name"; then
      printf '%s\n' "$dir/$name"
      return 0
    fi
  done
  return 1
}

# True when <cand> -I reports Python >= 3.11. The version is parsed from the interpreter's
# own answer, never from a directory name.
interpreter_is_new_enough() {
  local cand="$1" reported major minor
  # No trailing newline in the probe, and a trailing CR is stripped anyway: a Windows
  # interpreter writes CRLF, and a leftover CR would make the digits unparseable and
  # reject every real Windows python.
  reported="$("$cand" -I -c 'import sys; sys.stdout.write("%d.%d" % sys.version_info[:2])' 2>/dev/null)" || return 1
  reported="${reported%$'\r'}"
  case "$reported" in
    [0-9]*.[0-9]*) ;;
    *) return 1 ;;
  esac
  major="${reported%%.*}"
  minor="${reported#*.}"
  case "$major$minor" in
    *[!0-9]*) return 1 ;;
  esac
  if [ "$((10#$major))" -gt "$MIN_MAJOR" ]; then
    return 0
  fi
  if [ "$((10#$major))" -eq "$MIN_MAJOR" ] && [ "$((10#$minor))" -ge "$MIN_MINOR" ]; then
    return 0
  fi
  return 1
}

# A version name as a monotonic integer: 3.13.1 -> 3013001 (major*10^6 + minor*10^3 + patch).
version_key() {
  local name="$1" major minor patch
  IFS=. read -r major minor patch <<<"$name"
  printf '%s\n' "$((10#$major * 1000000 + 10#$minor * 1000 + 10#$patch))"
}

# The canonical form of a directory: "." and ".." and every symlinked prefix resolved.
# ``cd`` and ``pwd -P`` are shell builtins and the subshell leaves this script's cwd alone.
canonical_dir() {
  ( cd -- "$1" 2>/dev/null && pwd -P )
}

# An absolute path for a command found on PATH, following leaf symlinks.
resolve_path() {
  local target="$1" link
  case "$target" in
    /*) ;;
    *) target="$(pwd)/$target" ;;
  esac
  while [ -L "$target" ]; do
    # ``command -p`` resolves readlink from the default system PATH, never from the
    # repository's own PATH entries; an unresolvable link skips the candidate.
    link="$(command -p readlink "$target" 2>/dev/null)" || return 1
    [ -n "$link" ] || return 1
    case "$link" in
      /*) target="$link" ;;
      *) target="${target%/*}/$link" ;;
    esac
  done
  printf '%s\n' "$target"
}

found_path=""
found_key=0

cache="${RUNNER_TOOL_CACHE:-${AGENT_TOOLSDIRECTORY:-}}"
if [ -n "$cache" ] && [ -d "$cache/Python" ]; then
  for candidate in "$cache"/Python/*; do
    [ -d "$candidate" ] || continue
    [ -L "$candidate" ] && continue
    name="${candidate##*/}"
    # Exactly 3.<digits>.<digits>: not 3.12, not 3.12.4.1, not v3.12.4, not 3.12.4-rc1.
    [[ "$name" =~ ^3\.[0-9]+\.[0-9]+$ ]] || continue
    # ``interpreter_in`` already probed the binary it returns, so there is no second
    # probe here; the returned path is the one to use.
    interp="$(interpreter_in "$candidate")" || continue
    key="$(version_key "$name")"
    if [ -z "$found_path" ] || [ "$key" -gt "$found_key" ]; then
      found_path="$interp"
      found_key="$key"
    fi
  done
fi

workspace_real=""
path_trusted=1
if [ -n "${GITHUB_WORKSPACE:-}" ]; then
  # The question "is this the filesystem root?" is asked of a canonical path, never of the
  # variable's text: "//", "/.", "/./" and a trailing slash all name the root or the same
  # directory, and a text comparison would match none of them. `cd` and `pwd -P` are shell
  # builtins, the subshell keeps this script's cwd, and `pwd -P` resolves "." and symlinks.
  canonical="$(canonical_dir "$GITHUB_WORKSPACE")" || canonical=""
  case "$canonical" in
    "") ;;
    # Only slashes: the filesystem root (some shells print "//" for it). The repository is
    # then every directory there is, so no PATH entry is trustworthy and only the tool
    # cache — outside the workspace by construction — can answer.
    *[!/]*) workspace_real="${canonical%/}" ;;
    *) path_trusted=0 ;;
  esac
fi

if [ -z "$found_path" ] && [ "$path_trusted" -eq 1 ]; then
  for command_name in python3 python; do
    path_hit="$(command -v "$command_name" 2>/dev/null || true)"
    [ -n "$path_hit" ] || continue
    # Only an absolute hit: "." or an empty PATH component yields "./python3", which would
    # resolve inside the repository under analysis and hand it the version check.
    case "$path_hit" in
      /*) ;;
      *) continue ;;
    esac
    resolved="$(resolve_path "$path_hit")" || continue
    # Canonicalise the candidate's directory too: resolving only the leaf leaves a
    # symlinked *prefix* in place (``/tmp`` -> ``/private/tmp`` on macOS), and comparing
    # that against a canonical workspace would not match. Both sides are canonical here.
    candidate_dir="${resolved%/*}"
    candidate_name="${resolved##*/}"
    [ -n "$candidate_dir" ] || candidate_dir="/"
    candidate_dir="$(canonical_dir "$candidate_dir")" || continue
    canonical_resolved="${candidate_dir%/}/$candidate_name"
    # A PATH entry can point into the checkout under analysis; ``-I`` does not make an
    # untrusted executable safe. The comparison is canonical on both sides, so a symlinked
    # workspace or a symlinked prefix is refused as well, and the next candidate is tried.
    if [ -n "$workspace_real" ]; then
      case "$canonical_resolved" in
        "$workspace_real" | "$workspace_real"/*) continue ;;
      esac
    fi
    if interpreter_is_new_enough "$canonical_resolved"; then
      found_path="$canonical_resolved"
      break
    fi
  done
fi

[ -n "$found_path" ] || fail
printf '%s\n' "$found_path"
