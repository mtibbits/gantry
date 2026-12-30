#!/usr/bin/env bash
# Run gantry's whole test suite with no network and print the result as one TAP stream (#323).
#
# Usage: tools/runner_suite.sh
#
# What the suite needs is read from one prepared directory, GANTRY_SUITE_DEPS (default
# /opt/gantry-suite-deps), which tools/runner_deps.sh fills. The suite is run by tools/suite_results.py.
# The TAP is the only thing on standard output; all else goes to standard error, the suite's own output behind
# a prefix, so the two can share a log. It writes only in the checkout and in TMPDIR. docs/runner-suite.md has the rest.
#
# Exit 0 every test passed or skipped as tools/runner_allowed_skips.txt allows; 1 a test failed, a skip is
# not allowed, or the run changed `git status` or broke it; 2 no result, and then no TAP: usage, something missing or
# wrong in the directory, or a suite that did not run to its end.
set -uo pipefail

store=${GANTRY_SUITE_DEPS:-/opt/gantry-suite-deps}
if [[ $store != /* ]]; then store=$PWD/$store; fi
modules_link=tests/page_script/node_modules
results=out/test-results/pytest.xml
temp='' linked=''

say() { printf 'runner_suite: %s\n' "$*" >&2; }
die() { say "$*"; exit 2; }

prefixed() { # each line of the input behind "suite: ", an unfinished last line too; the last one kept in $temp/last
  local line last=''
  while IFS= read -r line || [ -n "$line" ]; do
    printf 'suite: %s\n' "$line"
    last=$line
  done
  printf '%s\n' "$last" >"$temp/last"
}

unlink_modules() {
  if [ -n "$linked" ]; then rm -f -- "$modules_link"; fi
  linked=''
}

link_modules() { # a link, not a copy; it goes at the end, since an npm ci through it would empty the directory
  if [ -L "$modules_link" ]; then
    if [ "$(readlink -- "$modules_link")" = "$modules" ]; then return; fi
    rm -f -- "$modules_link" || die "cannot replace the link $modules_link"
  elif [ -e "$modules_link" ]; then
    die "$modules_link is a real folder, not this script's link; move it away, or run tools/suite_results.py yourself"
  fi
  ln -s -- "$modules" "$modules_link" || die "cannot make the link $modules_link"
  linked=1
}

put_gantry_on_path() { # the commit under test, not installed: a command that imports it from the checkout
  local command=$temp/bin/gantry
  mkdir "$temp/bin" || die "cannot write in $temp"
  # shellcheck disable=SC2016  # the command expands its own variables, not this script
  printf '#!%s\nPYTHONPATH=%q${PYTHONPATH:+:$PYTHONPATH} exec %q -P -m gantry "$@"\n' "$BASH" "$root" "$python/bin/python" \
    >"$command" || die "cannot write in $temp"
  chmod +x "$command" || die "cannot write in $temp"
  export PATH="$temp/bin:$node/bin:$PATH"
}

trust() { # <checkout>: another account owns it, so git asks; answered here and not in a configuration file
  local n=${GIT_CONFIG_COUNT:-0}
  export "GIT_CONFIG_KEY_$n=safe.directory" "GIT_CONFIG_VALUE_$n=$1" GIT_CONFIG_COUNT=$((n + 1))
}

can_write() { # is the directory, or an item this run uses, writable for this account?
  local path
  for path in "$store" "$store"/* "$node" "$modules" "$python" "$floor" "$latest"; do
    if [ -w "$path" ]; then return; fi
  done
  return 1
}

inode() { stat -c %i -- "$results" 2>/dev/null; } # suite_results.py moves a new file into place, so its number changes

if [ $# -ne 0 ]; then
  echo "usage: tools/runner_suite.sh  (no arguments: it runs the whole suite)" >&2
  exit 2
fi
root=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P) || die "cannot find the checkout"
cd -- "$root" || die "cannot enter $root"
status_before=$(git status --porcelain) || die "git status failed in this checkout"

node='' modules='' python='' floor='' latest=''
paths=$(tools/runner_deps.sh --check "$store") || exit 2
while IFS='=' read -r name path; do
  case $name in node | modules | python | floor | latest) printf -v "$name" '%s' "$path" ;; esac
done <<<"$paths"

trap 'unlink_modules; rm -rf -- "$temp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
temp=$(mktemp -d "${TMPDIR:-/tmp}/gantry-suite.XXXXXX") || die "cannot write in ${TMPDIR:-/tmp}"
link_modules
put_gantry_on_path
export CI=true # the gates that honour it fail then, and do not skip
export GANTRY_DEVAGENT_DIR=$floor
trust "$floor"
unset GANTRY_DEVAGENT_LATEST_DIR
if [ -n "$latest" ]; then
  export GANTRY_DEVAGENT_LATEST_DIR=$latest
  trust "$latest"
fi

if can_write; then access=writable; else access='not writable'; fi
say "commit $(git rev-parse HEAD); Node.js $(node --version); ${floor##*/}${latest:+ ${latest##*/}}; $store is $access for this account"

earlier=$(inode)
"$python/bin/python" tools/suite_results.py 2>&1 | prefixed >&2
code=${PIPESTATUS[0]}
if [[ $code == [01] && $(inode) == "$earlier" ]]; then code="$code and wrote no results file"; fi # Python's own 1, say
result=0
case $code in
  0 | 1)
    "$python/bin/python" tools/runner_tap.py "$results" tools/runner_allowed_skips.txt || result=$?
    if [ "$result" -eq 0 ]; then result=$code; fi
    ;;
  5)
    say "$(<"$temp/last"); if the directory holds it, run: sudo tools/runner_deps.sh $store" \
      "(it adds what is missing, or names the folder to remove first)"
    result=2
    ;;
  *)
    say "tools/suite_results.py exited $code, so there is no result"
    result=2
    ;;
esac

unlink_modules
if ! status_after=$(git status --porcelain); then
  say "git status failed, so what the run left behind is not known"
  if [ "$result" -eq 0 ]; then result=1; fi
elif [ "$status_after" != "$status_before" ]; then
  say "the run changed git status:"
  while IFS= read -r line; do say "  $line"; done < <(diff <(echo "$status_before") <(echo "$status_after") | sed -n 's/^[<>] //p' | grep .)
  if [ "$result" -eq 0 ]; then result=1; fi
elif [ -n "$status_after" ]; then
  say "git status: unchanged ($(grep -c . <<<"$status_after") paths were there before)"
else
  say "git status: clean"
fi
exit "$result"
