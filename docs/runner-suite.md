# The suite on a runner

A **runner** is a Linux host with a locked-down account that takes a commit
over ssh, runs a named suite on it with no network, and keeps the result as
TAP counts. This page says how such a host runs gantry's whole test suite. The
same command works in any Linux checkout.

Two scripts do it:

| Script | Run by | Network | What it does |
|---|---|---|---|
| `tools/runner_deps.sh <dir>` | the host's administrator | yes | fills one directory with everything the suite needs |
| `tools/runner_suite.sh` | the account that runs the suite | no | runs the suite from that directory and prints TAP |

## The directory

Its default place is `/opt/gantry-suite-deps`. `GANTRY_SUITE_DEPS` names
another one for `tools/runner_suite.sh`. It holds, each beside the older ones:

| Item | Place | Which one a commit uses |
|---|---|---|
| Node.js | `node/` | the major that `.github/workflows/test.yml` names, at or above the floor in [page-safety.md](page-safety.md#nodejs) |
| the page-script modules | `page-script/<hash>/` | the one made from its `tests/page_script/package-lock.json` |
| devagent, one checkout per release | `devagent/<tag>/` | `tests/devagent.pin`, and `tests/devagent-latest.pin` when the commit has it |
| Python tools | `python/<time>/` | the newest that meets the `dev` extra's bounds; it never holds gantry itself |

`versions.txt` in each Python folder lists the exact versions installed there.

Another account than the one that runs the suite must own the directory. That,
and not file modes, is what keeps a commit under test from changing it: the
modes stay normal, because a test copies a devagent checkout with its modes and
writes into the copy.

## Filling it

```
sudo tools/runner_deps.sh /opt/gantry-suite-deps
```

It adds what the checked-out commit asks for and is not there, and changes
nothing when all of it is. Each item is built aside and moved into place whole.
The Node.js archive is checked against its published checksum, the floor's
devagent checkout against the commit the fixtures were written at, and the
latest one against its version. Every package in the page-script lock file must
come from the npm registry, because npm can run a program that a package from a
git address names. No install or build script of a package runs: npm runs no
package script, and pip takes wheels only. The fill does start the new Python
environment, and a package can add code to that start, so you trust the packages
that the `dev` extra names, and theirs.

It never replaces or removes a folder. When one is there but is not right, the
script stops and names it: remove that folder and run the script again. A fill
that was killed outright (SIGKILL) leaves a `.new.*` folder in the directory;
remove that too.

**Read before you run it.** It runs as root on files of the commit. Run it
only from a commit whose own copies of these you have read, which is `main` or
the branch of a pin change:

- `tools/runner_deps.sh`;
- `tests/devagent.pin` and `tests/devagent-latest.pin`;
- `tests/page_script/package.json` and `tests/page_script/package-lock.json`;
- the `dev` extra in `pyproject.toml`, which may hold names and version bounds
  only;
- the `node-version` line in `.github/workflows/test.yml`;
- `tests/fixtures/devagent_records/written/Issue-6/provenance.json`.

It runs no other file of the commit.

`tools/runner_deps.sh --check <dir>` changes nothing: it prints the path of each
item, or names the first one that is missing or that it finds wrong. It does not
compare the version of jsdom or of the devagent checkouts. The fill does, and so
does `tools/suite_results.py` at the start of each run.

**After a pin change**, or a change of the lock file, the Node.js major or the
`dev` extra, run it again on each host, from that change's branch, before the
branch's own run there. The older versions stay, so other branches still run.

## The host

It needs `git`, `bash`, `curl`, `tar`, `gzip`, GNU coreutils and a `python3` of
3.11 or later that can make a virtual environment (`python3-venv` on Debian and
Ubuntu), on x64 or arm64. The suite uses the host's `python3` and `git` too. A
few tests also skip, and so fail the run, on a host without IPv6 loopback
(`::1`) or on a file system that refuses a file name that is not UTF-8.

The runner's entry for the suite, where its configuration takes these keys:

```
[gantry/full]
origin = https://github.com/mtibbits/gantry
root = f085324db4e6f0743c123b2a9719269b4de21228
command = tools/runner_suite.sh
jobs = 1
timeout_min = 90
parser = tap
```

The suite runs serially. On a machine busy with other work one run took 46
minutes, so the limit leaves room for that.

A runner clears the environment, so a host whose directory is elsewhere names it
in the command: `command = env GANTRY_SUITE_DEPS=<dir> tools/runner_suite.sh`.

A branch cut before this script landed does not have it, and its run ends in an
error that says so. Merge `main` into the branch.

## What a run does

`tools/runner_suite.sh` takes no arguments. It:

1. asks `tools/runner_deps.sh --check` for this commit's items, and stops before
   the suite starts when one is missing, with the command that adds it;
2. links the modules at `tests/page_script/node_modules` and removes the link at
   the end;
3. puts Node.js on `PATH`, and a `gantry` command that runs the checkout's own
   code;
4. sets `CI`, so that the gates that honour it fail and do not skip, and tells
   `git` through the environment to trust the devagent checkouts;
5. runs `tools/suite_results.py`, which refuses a run that would be thinned;
6. turns its results file into TAP, and compares its skips with
   `tools/runner_allowed_skips.txt`;
7. compares `git status` with what it was at the start.

Before the suite starts it says which commit and tools it uses, and whether the
account can write to the directory or to the folder of any item in it.

Standard output is the TAP and nothing else. All other lines go to standard
error, behind `suite: ` (pytest's own output), `runner_suite: ` or
`runner_deps: `, so the two streams can share one log. Only an error line of a
system tool, such as `git`, can come without a prefix.

| Exit code | Meaning |
|---|---|
| 0 | every test passed, or skipped as the list allows |
| 1 | a test failed, a skip is not on the list, or the run changed `git status` or made it fail |
| 2 | there is no result, and no TAP: something is missing, or the suite did not start or did not run to its end |

It refuses a checkout whose `tests/page_script/node_modules` is a real folder,
as `npm ci` makes it: move the folder away, or run `tools/suite_results.py`
there, which is all such a checkout needs. A run that was killed outright
(SIGKILL) leaves its link behind. Remove the link before any `npm ci` in that
checkout, which would otherwise work inside the directory. To stop a run, signal
its whole process group, as Ctrl-C does: a signal to the script alone waits for
the suite to end.

## The allowed skips

`tools/runner_allowed_skips.txt` lists each test that may skip, with its reason.
Both must match. A skip that is not on it fails the run and is named, so a gate
added later cannot thin a run unseen. Only two kinds of test belong on it: those
that need Windows, which the Windows CI job runs, and the print test that needs
Chrome.

A new Windows-only test needs a line there. CI does not notice a missing one;
the next runner run does. A line whose test no longer skips, or was renamed,
fails `tests/test_runner_tap.py`.
