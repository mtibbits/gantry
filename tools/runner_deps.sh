#!/usr/bin/env bash
# Fill, or check, the directory that tools/runner_suite.sh reads: Node.js, the page-script modules, the
# devagent checkouts and a Python environment, at the versions this commit asks for (#323).
#
# Usage: tools/runner_deps.sh [--check] <dir>
#   --check: change nothing. Print the path of each item, one <name>=<path> line each (node, modules,
#            python, floor, and latest when the commit has that pin), or name the first bad one and exit 1.
#
# What the commit asks for is read from its own files. docs/runner-suite.md, "Filling it", lists them: read them
# all, and this script, before running it as root. Python always starts with -I here: without it, a venv.py or
# pip.py in the checkout would run too.
#
# Without --check it adds the items that are missing, each built aside and moved into place whole. It never
# replaces or removes what is there: a folder that is not right is named, for the administrator to remove.
#
# Exit 0 done; 1 an item is missing, wrong or refused, or a step failed; 2 usage.
set -euo pipefail
shopt -s nullglob
export LC_ALL=C

NODE_FLOOR=24.15.0
NODE_SITE=https://nodejs.org/dist
DEVAGENT=https://github.com/mtibbits/devagent
PROVENANCE=tests/fixtures/devagent_records/written/Issue-6/provenance.json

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
  # A name, its extras and its version bounds: pip would take an option, a folder, an archive or a link as well, and
  # build what that names.
  list=$(python3 -I -c '
import re, sys, tomllib
with open(sys.argv[1], "rb") as file:
    dev = tomllib.load(file)["project"]["optional-dependencies"]["dev"]
bound = r"([<>]=?|[=!~]=)[0-9]+(\.[0-9]+)*(\.\*)?"
form = rf"[A-Za-z0-9][A-Za-z0-9_-]*(\[[A-Za-z0-9_,-]+\])?({bound}(,{bound})*)?"
if not dev or not all(re.fullmatch(form, item) for item in dev):
    sys.exit(1)
print("\n".join(dev))' "$root/pyproject.toml" 2>/dev/null) ||
    die "cannot use the dev extra of pyproject.toml: it takes names with version bounds only, and Python 3.11 or later"
  mapfile -t dev <<<"$list"
}

# --- is an item there, and right? ------------------------------------------------------------------------
# Each *_ok <folder> sets why when it returns 1. They run nothing that writes in the directory.

# shellcheck disable=SC2329  # any_of calls it by name
node_ok() {
  local version want
  why="$1: bin/node does not run"
  version=$("$1/bin/node" --version 2>/dev/null) || return 1
  why="$1: bin/node is ${version:-of no known version}"
  [[ $version =~ ^v([0-9]+)\.([0-9]+)\.([0-9]+)$ ]] || return 1
  IFS=. read -ra want <<<"$NODE_FLOOR"
  ((BASH_REMATCH[1] == node_major &&
    (BASH_REMATCH[1] * 1000 + BASH_REMATCH[2]) * 1000 + BASH_REMATCH[3] >= (want[0] * 1000 + want[1]) * 1000 + want[2]))
}

# shellcheck disable=SC2329  # any_of calls it by name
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

place() { # <item>: its one folder, or nothing for an item with candidates (Node.js, Python)
  case $1 in
    modules) printf '%s\n' "$store/page-script/$lock" ;;
    floor | latest) printf '%s\n' "$store/devagent/${!1}" ;;
  esac
}

at_place() { # <folder> <file that must be in it>
  found=$1
  if [ ! -e "$1/$2" ]; then found='' why="there is no $1/$2"; fi
}

look() { # <item>: sets label, and found, or why it is not there
  found='' why=''
  case $1 in
    node) label="Node.js $node_major (at least $NODE_FLOOR)"; any_of node_ok "$store/node" ;;
    modules) label='page-script modules (jsdom)'; at_place "$(place modules)/node_modules" jsdom/package.json ;;
    python) label="Python environment (${dev[*]})"; any_of python_ok "$store/python" ;;
    *) label="devagent checkout ${!1}"; at_place "$(place "$1")" .claude-plugin/plugin.json ;;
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

# --- the fill ----------------------------------------------------------------------------------------------

json_of() { # <file> <key>...: the string there
  python3 -I -c '
import json, sys
with open(sys.argv[1], encoding="utf-8") as file:
    data = json.load(file)
for key in sys.argv[2:]:
    data = data[key]
print(data)' "$@" 2>/dev/null || die "cannot read ${*:2} in $1"
}

same() { # <got> <want> <words>: else sets why
  why="it $3 $1, not $2"
  [ -n "$1" ] && [ "$1" = "$2" ]
}

exact() { # <item> <folder>: is it exactly what the commit pins? --check leaves this to tools/suite_results.py
  local got want
  why='it cannot be read'
  case $1 in
    modules)
      got=$(json_of "$2/jsdom/package.json" version) || return 1
      want=$(json_of "$root/tests/page_script/package.json" dependencies jsdom) || return 1
      same "$got" "$want" 'holds jsdom' ;;
    floor)
      got=$(git -c safe.directory="$2" -C "$2" rev-parse HEAD) || return 1
      want=$(json_of "$root/$PROVENANCE" devagent_commit) || return 1
      same "$got" "$want" 'is at' ;;
    latest)
      got=$(json_of "$2/.claude-plugin/plugin.json" version) || return 1
      same "$got" "${latest#devagent--v}" 'is at' ;;
  esac
}

keep_or_refuse() { # <item>: a folder that is there, at an item's one place, must be right
  local folder
  folder=$(place "$1")
  if [ -z "$folder" ] || [ ! -e "$folder" ]; then return; fi
  look "$1"
  if [ -n "$found" ] && exact "$1" "$found"; then return; fi
  die "$label: $folder is there but $why; remove it and run this again"
}

stage() { # a folder of the fill's own beside the items, so that a move into place is one rename
  if [ -z "$staging" ]; then staging=$(mktemp -d "$store/.new.XXXXXX") || die "cannot write in $store"; fi
}

download() { # <url> <file>
  curl --fail --silent --show-error --location --proto '=https' -o "$2" "$1" || die "$label: cannot download $1"
}

add_node() {
  local site=$NODE_SITE/latest-v$node_major.x arch line archive name
  case $(uname -m) in
    x86_64) arch=x64 ;;
    aarch64 | arm64) arch=arm64 ;;
    *) die "$label: no archive for this processor" ;;
  esac
  download "$site/SHASUMS256.txt" "$staging/SHASUMS256.txt"
  line=$(grep -E "^[0-9a-f]{64}  node-v$node_major\.[0-9]+\.[0-9]+-linux-$arch\.tar\.gz$" "$staging/SHASUMS256.txt") || line=''
  if [ -z "$line" ] || [[ $line == *$'\n'* ]]; then die "$label: $site/SHASUMS256.txt does not list one archive"; fi
  archive=${line##* }
  name=${archive%.tar.gz}
  if [ -e "$store/node/$name" ]; then die "$label: $why; remove $store/node/$name and run this again"; fi
  download "$site/$archive" "$staging/$archive"
  (cd "$staging" && sha256sum --check --status <<<"$line") || die "$label: $archive does not match its published checksum; refused"
  # Run by root, tar would otherwise restore the archive's own owner and modes.
  tar --no-same-owner --no-same-permissions -C "$staging" -xzf "$staging/$archive" || die "$label: cannot unpack $archive"
  node_ok "$staging/$name" || die "$label: ${why#"$staging/"}; refused"
  found=$store/node/$name
  mv -T "$staging/$name" "$found"
}

registry_only() { # does the lock file take every package from the npm registry?
  python3 -I -c '
import json, re, sys
with open(sys.argv[1], encoding="utf-8") as file:
    lock = json.load(file)
packages = [entry for name, entry in lock["packages"].items() if name]
form = r"https://registry\.npmjs\.org/[A-Za-z0-9@._/-]+\.tgz"
if lock["lockfileVersion"] != 3 or not packages or not all(re.fullmatch(form, entry["resolved"]) for entry in packages):
    sys.exit(1)' "$root/tests/page_script/package-lock.json" 2>/dev/null
}

add_modules() {
  local file work=$staging/page-script
  # npm would run a program that a git package names in its own .npmrc, --ignore-scripts or not.
  registry_only ||
    die "$label: tests/page_script/package-lock.json must give each package an address at https://registry.npmjs.org/; refused"
  mkdir "$work"
  # Only these two: a project .npmrc would be read as well. cat, not cp: the modes are this script's own.
  for file in package.json package-lock.json; do cat "$root/tests/page_script/$file" >"$work/$file"; done
  # npm starts `node` from PATH, which must be the directory's own.
  (cd "$work" && PATH="$node/bin:$PATH" npm ci --ignore-scripts --no-audit --no-fund --cache "$staging/npm-cache") >&2 ||
    die "$label: npm ci failed"
  exact modules "$work/node_modules" || die "$label: $why; refused"
  mv -T "$work" "$(place modules)"
}

add_python() {
  local work=$staging/python name
  python3 -I -m venv "$work" >&2 || die "$label: python3 cannot make a virtual environment"
  # Not --isolated: the administrator's proxy or index settings must work here. Wheels only: a build runs the package's code.
  "$work/bin/python" -I -m pip install --quiet --only-binary=:all: --no-cache-dir --disable-pip-version-check "${dev[@]}" >&2 ||
    die "$label: pip install failed"
  "$work/bin/python" -I -m pip --disable-pip-version-check freeze >"$work/versions.txt" || die "$label: pip freeze failed"
  python_ok "$work" || die "$label: ${why#"$work: "}; refused"
  # venv copies the modes of Python's own files, and some installs let anyone write to those.
  chmod -R go-w "$work" || die "$label: cannot set its modes"
  name=$(date -u +%Y%m%dT%H%M%SZ)
  mv -T "$work" "$store/python/$name"
}

add_devagent() { # floor | latest
  local tag=${!1} work=$staging/$1
  git -c advice.detachedHead=false clone -q --depth 1 --branch "$tag" "$DEVAGENT" "$work" || die "$label: cannot clone $DEVAGENT"
  exact "$1" "$work" || die "$label: $why; refused"
  mv -T "$work" "$(place "$1")"
}

fill() {
  local tool item
  for tool in curl tar gzip sha256sum git python3; do
    command -v "$tool" >/dev/null || die "$tool is not on PATH; the fill needs it"
  done
  umask 022 # the account that runs the suite reads all of it
  mkdir -p "$store"/{node,page-script,python,devagent}
  store=$(CDPATH='' cd -- "$store" && pwd -P)
  staging=''
  trap 'rm -rf -- "$staging"' EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  for item in "${items[@]}"; do
    keep_or_refuse "$item"
  done
  for item in "${items[@]}"; do
    look "$item"
    if [ -z "$found" ]; then
      stage
      case $item in
        floor | latest) add_devagent "$item" ;;
        *) "add_$item" ;;
      esac
      say "added $label"
    fi
    if [ "$item" = node ]; then node=$found; fi
  done
  if [ -z "$staging" ]; then say "nothing to add: $store has what this commit needs"; fi
}

read_wants
if [ -d "$store" ]; then store=$(CDPATH='' cd -- "$store" && pwd -P) || die "cannot enter $store"; fi
if [ -n "$checking" ]; then check; else fill; fi
