#!/usr/bin/env bash
# Fill, or check, the directory that tools/runner_suite.sh reads: Node.js, the page-script modules, the
# devagent checkouts and a Python environment, at the versions this commit asks for (#323).
#
# Usage: tools/runner_deps.sh [--check] <dir>
#   --check: change nothing. Print the path of each item, one <name>=<path> line each (node, modules,
#            python, floor, and latest when the commit has that pin), or name the first bad one and exit 1.
#
# What the commit asks for is read from .github/workflows/test.yml (the Node.js major), pyproject.toml (the
# dev extra), the lock file of tests/page_script, and tests/devagent.pin and tests/devagent-latest.pin.
# docs/runner-suite.md says what to read before running this as root.
#
# Exit 0 done; 1 an item is missing, wrong or refused, or a step failed; 2 usage.
set -euo pipefail
shopt -s nullglob
export LC_ALL=C

NODE_FLOOR=24.15.0

say() { printf 'runner_deps: %s\n' "$*" >&2; }
die() { say "$*"; exit 1; }

checking=''
if [ "${1-}" = --check ]; then checking=1; shift; fi
if [ $# -ne 1 ] || [[ $1 == -* || -z $1 ]]; then
  echo "usage: tools/runner_deps.sh [--check] <dir>" >&2
  exit 2
fi
store=$1
root=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P) || die "cannot find the checkout"

# --- what this commit asks for ---------------------------------------------------------------------------

release_of() { # <pin file>: the release tag it names; the tag becomes a path, so its form is fixed
  local tag
  tag=$(<"$root/$1") || die "cannot read $1"
  [[ $tag =~ ^devagent--v[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "$1 does not name a devagent release"
  printf '%s\n' "$tag"
}

# shellcheck disable=SC2034  # look reads floor and latest by name
read_wants() { # sets node_major lock floor latest dev items
  local line list
  line=$(grep -E '^[ -]*node-version:' "$root/.github/workflows/test.yml") || line=''
  [[ $line =~ ^[\ -]*node-version:\ \"([0-9]+)\"$ ]] || die ".github/workflows/test.yml does not name one Node.js major"
  node_major=${BASH_REMATCH[1]}
  lock=$(sha256sum <"$root/tests/page_script/package-lock.json") || die "cannot read tests/page_script/package-lock.json"
  lock=${lock:0:16}
  floor=$(release_of tests/devagent.pin)
  latest=''
  items=(node modules python floor)
  if [ -e "$root/tests/devagent-latest.pin" ]; then
    latest=$(release_of tests/devagent-latest.pin)
    items+=(latest)
  fi
  # A requirement starts with a letter or a digit, so none can be an option of pip's.
  list=$(python3 -I -c '
import re, sys, tomllib
with open(sys.argv[1], "rb") as file:
    dev = tomllib.load(file)["project"]["optional-dependencies"]["dev"]
if not dev or not all(re.fullmatch(r"[A-Za-z0-9][ -~]*", item) for item in dev):
    sys.exit(1)
print("\n".join(dev))' "$root/pyproject.toml" 2>/dev/null) ||
    die "cannot read the dev extra of pyproject.toml (this needs Python 3.11 or later)"
  mapfile -t dev <<<"$list"
}

# --- is an item there, and right? ------------------------------------------------------------------------
# Each *_ok <folder> sets why when it returns 1. They run nothing that writes in the directory.
# shellcheck disable=SC2329  # any_of calls them by name

node_ok() {
  local version want
  why="$1: bin/node does not run"
  version=$("$1/bin/node" --version 2>/dev/null) || return 1
  why="$1: bin/node is ${version:-of no known version}"
  [[ $version =~ ^v([0-9]+)\.([0-9]+)\.([0-9]+)$ ]] || return 1
  IFS=. read -ra want <<<"$NODE_FLOOR"
  ((BASH_REMATCH[1] == node_major)) || return 1
  ((BASH_REMATCH[1] != want[0] ? BASH_REMATCH[1] > want[0] :
    BASH_REMATCH[2] != want[1] ? BASH_REMATCH[2] > want[1] : BASH_REMATCH[3] >= want[2]))
}

python_ok() {
  local out held=("$1"/lib/python3*/site-packages/*gantry*)
  why="$1: it holds gantry itself"
  [ ${#held[@]} -eq 0 ] || return 1
  why="$1: bin/python does not run"
  "$1/bin/python" -I -B -c '' 2>/dev/null || return 1
  # pip judges the extra's own bounds: with no index, a dry run succeeds only when all of them are met.
  out=$("$1/bin/python" -I -B -m pip --isolated install --dry-run --no-index --disable-pip-version-check "${dev[@]}" 2>&1) && return
  why="$1: ${out##*$'\n'}"
  return 1
}

any_of() { # <test> <parent>: the first folder of <parent> that passes, the last name first
  local all=("$2"/*/) i
  why="there is none in $2"
  for ((i = ${#all[@]} - 1; i >= 0; i--)); do
    found=${all[i]%/}
    if "$1" "$found"; then return; fi
  done
  found=''
}

at_place() { # <folder> <file that must be in it>
  found=$1
  if [ ! -e "$1/$2" ]; then found='' why="there is no $1/$2"; fi
}

look() { # <item>: sets label, and found, or why it is not there
  found='' why=''
  case $1 in
    node) label="Node.js $node_major (at least $NODE_FLOOR)"; any_of node_ok "$store/node" ;;
    modules) label='page-script modules (jsdom)'; at_place "$store/page-script/$lock/node_modules" jsdom/package.json ;;
    python) label="Python environment (${dev[*]})"; any_of python_ok "$store/python" ;;
    *) label="devagent checkout ${!1}"; at_place "$store/devagent/${!1}" .claude-plugin/plugin.json ;;
  esac
}

check() {
  local item lines=()
  for item in "${items[@]}"; do
    look "$item"
    [ -n "$found" ] || die "$label: $why; install it with: sudo tools/runner_deps.sh $store"
    lines+=("$item=$found")
  done
  printf '%s\n' "${lines[@]}"
}

read_wants
if [ -d "$store" ]; then store=$(CDPATH='' cd -- "$store" && pwd -P) || die "cannot enter $store"; fi
if [ -n "$checking" ]; then check; exit; fi
die "filling is not written yet"
