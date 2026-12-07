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

# The interpreter inside one version directory, or nothing.
interpreter_in() {
  local dir="$1" name
  for name in bin/python3 bin/python python3.exe python.exe; do
    if [ -f "$dir/$name" ] && [ -x "$dir/$name" ]; then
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
  reported="$("$cand" -I -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)" || return 1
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

# An absolute path for a command found on PATH, following symlinks once and for all.
resolve_path() {
  local target="$1" link
  case "$target" in
    /*) ;;
    *) target="$(pwd)/$target" ;;
  esac
  while [ -L "$target" ]; do
    link="$(readlink "$target")"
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
    interp="$(interpreter_in "$candidate")" || continue
    interpreter_is_new_enough "$interp" || continue
    key="$(version_key "$name")"
    if [ -z "$found_path" ] || [ "$key" -gt "$found_key" ]; then
      found_path="$interp"
      found_key="$key"
    fi
  done
fi

if [ -z "$found_path" ]; then
  for command_name in python3 python; do
    path_hit="$(command -v "$command_name" 2>/dev/null || true)"
    [ -n "$path_hit" ] || continue
    # Only an absolute hit: "." or an empty PATH component yields "./python3", which would
    # resolve inside the repository under analysis and hand it the version check.
    case "$path_hit" in
      /*) ;;
      *) continue ;;
    esac
    resolved="$(resolve_path "$path_hit")"
    if interpreter_is_new_enough "$resolved"; then
      found_path="$resolved"
      break
    fi
  done
fi

[ -n "$found_path" ] || fail
printf '%s\n' "$found_path"
