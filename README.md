# Gantry

Gantry is a planning tool for people who run many projects at once. Each
project is a worksite with its own tower crane. Gantry reads the work
breakdowns (`WBS.md`) that the [devagent](https://github.com/mtibbits/devagent)
plugin keeps for each project and builds static planning pages from them.
Every number on those pages comes from records already kept.

## What it shows

- **Worksite page**: one per project, the dependency network with its
  critical path, a rolling-wave zoom, and a schedule across parallel
  worklanes. See [docs/worksite-page.md](docs/worksite-page.md).
- **Strategic page**: across all your projects, each site's open work and
  the share of your attention your priorities give it, set against its share
  of all open work (its backlog share, not effort) and, from devagent's
  per-issue actuals, against its share of your time and of the tokens over
  the last weeks, with your hours per finished issue month by month, and
  agent time, operator time and tokens per finished issue week by week and
  how busy time and tokens divide. Sites are grouped under the requirements
  they serve, each with its five time thieves (too much work in progress,
  unknown dependencies, unplanned work, conflicting priorities, neglected
  work), each flagged against its threshold, under a band showing whether
  your autonomy milestone is reached and which resource binds the planned
  week; the index shows the largest gap and the binding resource. Actuals
  cover only the sessions that reached the build machine, and the page says
  which hosts those are. See
  [docs/strategic-page.md](docs/strategic-page.md).
- **Daily screen**: for your phone, anything on fire first, then what you must do
  now, with the commands for it, and what could not be confirmed; then today's
  planned tasks to start warming up on, each with where it stands. An open page
  checks its own age, warns when the refresh job has stopped, and reloads itself
  to show a new build. See
  [The page](docs/daily-screen.md#the-page),
  [The Do list](docs/daily-screen.md#the-do-list) and
  [The warm-up list](docs/daily-screen.md#the-warm-up-list).
- **Week view**: the week plan as a page, laid out over the operator's
  attention. See [The week view page](docs/week-plan.md#the-week-view-page).
- **Lane board**: one row for each place where a Claude session works through
  issues in order: what it is doing, whether it needs you and why, and what it
  takes next. With Prometheus's answers it also shows how each machine is.
  See [The page](docs/lane-board.md#the-page).
- **Look-back**: one page for each of the last weeks, showing which issues
  finished, on which machine and in which phases, when each was worked on or
  waited, and what was not measured. A build writes them when the
  installation config asks for them, and links each week to the next. See
  [docs/look-back.md](docs/look-back.md).
- **Requirements trace**: an overlay on worksite pages linking each leaf to
  the requirements it satisfies. See
  [Reading the trace](docs/worksite-page.md#reading-the-trace).
- **Requirements traceability matrix**: every requirement in the
  installation with the leaves that serve it and the tests that verify it,
  filterable to the gaps, and a CSV copy for a spreadsheet. See
  [docs/rtm.md](docs/rtm.md).

A live demo, built only from fictional sample projects, is at
<https://mtibbits.github.io/gantry/demo/>.

## Try it

Prerequisites: Python 3.11 or later as `python3`, git, bash, and network access to github.com: the demo build fetches devagent at a pinned release and runs it (see [docs/demo.md](docs/demo.md)).

<!-- Editor note: .github/workflows/quickstart.yml runs the second block below verbatim on a fresh clone, and tests/test_docs.py pins both blocks and the lines around them. -->
<!-- quickstart:begin -->

Get the code:

```sh
git clone https://github.com/mtibbits/gantry.git
cd gantry
```

Build the demo, from the clone:

```sh
python3 tools/demo_build.py
```

The script prints the demo's output folder last (`samples/out`); open
`index.html` there in a browser. The demo build is proven on Linux; it
refuses Windows, where devagent's toolchain does not run.

<!-- quickstart:end -->

## Install

Gantry needs Python 3.11 or later and no third-party package at run time.
From a clone, run it in place:

```sh
python3 -m gantry build --config <file>
```

Or install the `gantry` command into a virtual environment (stock Debian and
Ubuntu refuse `pip install` into the system Python, and provide `venv` in the
`python3-venv` package):

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install .
gantry build --config <file>
```

On Windows, `py -3 -m venv .venv` and `.venv\Scripts\activate` take the place
of the first two lines.

<!-- Editor note: tests/test_plugin_versioning.py pins the plugin install lines between the two markers below, and the commands under Versioning & releases. -->
<!-- plugin-install:begin -->
As a Claude Code plugin, Gantry installs from this repository's marketplace
and needs no pip install. Its `/gantry:build` runs the command `python`, or
`python3` when there is no `python`, which must be Python 3.11 or later.

```
claude plugin marketplace add mtibbits/gantry
claude plugin install gantry@gantry
```

Then, in a Claude Code session:

```
/gantry:build <installation config>
```

To upgrade or remove it, see [Upgrade](#upgrade) and
[Uninstall](#uninstall); for how a marketplace install gets a new version,
see [Versioning & releases](#versioning--releases).

Or load a clone in place, which runs whatever the clone has checked out:

```
claude --plugin-dir <clone>
/gantry:build <installation config>
```
<!-- plugin-install:end -->

What a run does (`gantry` here is `python3 -m gantry` when you run in place):

- `gantry build --config <file>` builds every site's worksite page, the
  daily page `daily.html` ([docs/daily-screen.md](docs/daily-screen.md#the-page)), the
  week view `week.html`, the lane board `lanes.html` when the config names a
  lane plan ([docs/lane-board.md](docs/lane-board.md#the-page)), a look-back
  page for each of the last weeks when the config asks for them
  (`look-back-week-<start>.html`,
  [docs/look-back.md](docs/look-back.md#the-pages-a-build-writes)), the
  strategic page (`strategic.html`), the
  requirements traceability matrix (`rtm.html`, with a spreadsheet copy
  `rtm.csv`, [docs/rtm.md](docs/rtm.md)) and the index that links them, and writes the week plan to `week-plan.json`
  ([docs/week-plan.md](docs/week-plan.md)); its last line counts the
  installation's fires, `fires: N; sources not fully read: M`
  ([docs/daily-screen.md](docs/daily-screen.md#fires)). Every page starts with a
  navigation bar that links the index and the views, and any links of your own
  ([docs/worksite-page.md](docs/worksite-page.md#the-navigation-bar)); `--site <name>`
  builds one site's page, with no bar.
- `gantry portfolio --config <file>` checks the installation's portfolio
  file without building ([docs/portfolio-file.md](docs/portfolio-file.md)).
- `gantry fires --config <file>` checks the installation's fires list
  without building ([docs/fires-list.md](docs/fires-list.md)).
- `gantry refresh --config <file>` is the job an OS scheduler runs: it
  updates the data with the commands the config lists, builds a new set of
  pages and swaps it in whole
  ([docs/refresh-and-serve.md](docs/refresh-and-serve.md)).
- `gantry serve --config <file>` serves that live build on the
  installation's private network until it is stopped, answering only
  requests addressed to it. With one key it draws the lane board live
  ([docs/refresh-and-serve.md](docs/refresh-and-serve.md#serving-the-pages)).
- `gantry snapshot --project <name>` prints one machine's Claude sessions,
  what each is doing and devagent's state, for the projects you name, as JSON.
  It runs on the machine where the work is, takes no config and itself changes
  nothing
  ([docs/live-snapshot.md](docs/live-snapshot.md#writing-one-gantry-snapshot)).
- `gantry machine-serve` answers readers on a private network with that same
  JSON, and a Prometheus server with counts from it, on the one address it is
  given, until it is stopped. It takes no config and has no login
  ([docs/machine-service.md](docs/machine-service.md)).
- Every key of the installation config is in [docs/config.md](docs/config.md).

<!-- Editor note: tests/test_plugin_versioning.py pins each way's commands between the upgrade markers and between the uninstall markers below. -->
### Upgrade

<!-- upgrade:begin -->
Upgrade Gantry the way it was installed:

- **From a clone, in place:** in the clone, run

  ```sh
  git pull
  ```

  This brings the clone to `main`'s latest commit, which may be ahead of
  the latest release.
- **With pip, in a virtual environment:** in the clone, with the virtual
  environment active, run

  ```sh
  git pull
  rm -rf build
  pip install --upgrade .
  ```

  As with the clone way, `git pull` brings the clone to `main`'s latest
  commit, which may be ahead of the latest release. The last install left
  the `build` folder in the clone; without deleting it, a module that
  `main` has removed stays installed. On Windows, delete the `build` folder
  by hand in place of `rm -rf build`.
- **As a marketplace plugin:** run

  ```
  claude plugin marketplace update gantry
  claude plugin update gantry@gantry
  ```

  then restart Claude Code, which `claude plugin update` says the update
  needs. The version string changes only at a release
  ([Versioning & releases](#versioning--releases)). Each release runs this
  update from an install of the previous release; it first ran at 0.1.1,
  where it moved an install of 0.1.0 to 0.1.1 (the record is on #174; see
  [Checks every release runs](#checks-every-release-runs)).
- **As a clone loaded with `--plugin-dir`:** in the clone, run

  ```
  git pull
  ```

  The flag runs whatever the clone has checked out.

A refresh job installed from a clone pinned at a release, as
[Scheduling](docs/refresh-and-serve.md#scheduling) installs it, upgrades
while it is stopped (its timer or task disabled), so that no run starts
while pip replaces the package: fetch the new release's tag with
`git -C <clone> fetch --tags`, check it out with Scheduling's checkout
line, delete the clone's `build` folder, run Scheduling's pip line again,
then start the job again. A `gantry serve` started from that install runs
the code it started with: stop it before the pip line and start it again
after, as [Starting the server at boot](docs/refresh-and-serve.md#starting-the-server-at-boot)
set it up. The same holds for a `gantry machine-serve`, on each machine that
has one ([Starting it at boot](docs/machine-service.md#starting-it-at-boot)).
<!-- upgrade:end -->

### Uninstall

<!-- uninstall:begin -->
Before deleting a clone or a folder, move out any file the installation
config names that sits inside it: such a file may sit inside the output
folder
([where a build may write](docs/config.md#where-a-build-may-read-and-write)),
and so may a config kept inside the clone against the advice under
[Your data stays private](#your-data-stays-private). Then uninstall Gantry
the way it was installed:

- **From a clone, in place:** delete the clone.
- **With pip, in a virtual environment:** with the virtual environment
  active, run

  ```sh
  pip uninstall gantry
  ```

  or delete the virtual environment's folder; then delete the clone if it
  is no longer wanted.
- **As a marketplace plugin:** run

  ```
  claude plugin uninstall gantry@gantry
  claude plugin marketplace remove gantry --scope user
  ```

  The install above declares the marketplace in the user settings, and
  `--scope user` removes it from there only; without `--scope`, the command
  removes it from every settings scope, a project's included. These steps
  were run end to end on Claude Code 2.1.332.
- **As a clone loaded with `--plugin-dir`:** stop passing `--plugin-dir`,
  then delete the clone if it is no longer wanted.

Uninstalling removes only the program. What stays:

- The installation config and the private files it names or finds
  (requirements files, the portfolio file, the fires list, estimates
  files, test results files, live snapshots, a
  [health file](docs/machine-health.md#the-health-file), the lane plan), and
  the data clones the refresh job's update commands keep current. Gantry creates none of them.
- devagent's own files: its config, its `WBS.md` files, its portfolio JSON
  and the records it writes.
- The refresh job, if one was set up: stop and remove it before deleting
  the refresh folder, or its next run would create it again.
  Disable and remove `gantry-refresh.timer` and `gantry-refresh.service`,
  and turn linger off if it was enabled only for the job, or delete the
  "Gantry refresh" Task Scheduler task; then delete the job's own virtual
  environment, and its clone if it is a separate one.
  [Scheduling](docs/refresh-and-serve.md#scheduling) shows how each was
  created.
- The page server, if one was set up: stop it, then disable and remove
  `gantry-serve.service`, or delete the "Gantry serve" Task Scheduler task
  ([Starting the server at boot](docs/refresh-and-serve.md#starting-the-server-at-boot)
  shows how each was created).
- The machine service, on each machine that has one: stop it, then disable and
  remove `gantry-machine-serve.service`, or delete the "Gantry machine-serve"
  Task Scheduler task
  ([Starting it at boot](docs/machine-service.md#starting-it-at-boot) shows how
  each was created).
- The two folders Gantry writes, which are deleted by hand: the output
  folder (`output_dir`) and the refresh job's refresh folder
  (`[refresh] dir`).
<!-- uninstall:end -->

## Your data stays private

Gantry is one public tool with many private installations. This repository
holds only the tool, its documentation and made-up sample data.

- Every data path comes from an installation config that lives outside this
  repository and is named on every run; there is no default location
  ([docs/config.md](docs/config.md)). There is one exception.
  Only `gantry snapshot` and `gantry machine-serve` read without an installation
  config. They find devagent's folder and Claude Code's through the environment
  or the home folder, and read devagent's config, the state files and planning
  folders of the projects they are given, the session list that
  `claude agents --json` prints, and a part of the transcript of each session in
  that list. No other command finds either folder by itself, reads devagent's
  state files or a transcript, or starts `claude`; the others read only what an
  installation config names. They open the transcript of every listed
  session, whatever its project, since that is where the issue it works on is
  found. Of a session they find to be in a project that is not named, they give
  the state alone.
- What `gantry snapshot` prints is private: session names, what a session
  waits for, the end of what each one last said (`--no-text` leaves that out),
  and whole checklists and STUCK files. It goes to standard output
  and nowhere else, so where it ends up is your choice
  ([docs/live-snapshot.md](docs/live-snapshot.md#writing-one-gantry-snapshot)).
  What `gantry machine-serve` answers at `/snapshot.json` is the same, and as
  private. It has no login: whoever can reach its port can read it. Its
  `/metrics` gives counts for Prometheus, and no text
  ([docs/machine-service.md](docs/machine-service.md#who-can-reach-it)).
- A build opens files only under the roots that config names, plus its own
  package files, and checks this on every access; the linked section also
  says where git, reading a site's history repository, may read above them
  ([docs/config.md](docs/config.md#where-a-build-may-read-and-write)).
- The demo is built from the samples only
  ([docs/demo.md](docs/demo.md)), and this repository's Pages site carries
  only the demo and a page that links to it. Pages built from real data are meant to be served only as
  private pages or on a private network, never on a public site; Gantry
  writes them to your output folder and publishes nothing itself.
- Gantry itself connects only to addresses the installation config names,
  and only from `gantry serve`. It answers only on the address
  `gantry serve` or `gantry machine-serve` is given. It has no telemetry and no
  update check. `gantry refresh` runs the update commands the config lists,
  which connect only where the operator points them. The promise needs git 2.45
  or later: history reads tell git not to fetch missing objects
  (`GIT_NO_LAZY_FETCH`), and older git ignores that, so in a partial clone
  it may fetch them from the clone's remote.
- `gantry build` opens no connection, and a page loads nothing from outside
  itself. `gantry serve` listens only on the address your installation
  config names, and answers only requests addressed to it
  ([serving the pages](docs/refresh-and-serve.md#serving-the-pages)). It opens a
  connection only to draw
  [the live lane board](docs/refresh-and-serve.md#the-live-lane-board), when that is
  turned on. Each build then also writes `live-data.json` in the output folder: it
  holds whole checklists and STUCK files, and no request can get it.
  [docs/refresh-and-serve.md](docs/refresh-and-serve.md) describes it and
  `gantry refresh`.
  `gantry machine-serve` answers readers on the one address it is given, and
  only requests addressed to it.
  `gantry snapshot` and `gantry machine-serve` run `claude agents --json`, which
  may connect as Claude Code does, and open no connection of their own.
- A commit check, in CI and as an optional local hook, checks what is
  committed here for real pages, configs, lane plans, snapshots, local paths
  and, in the local hook, private names; what it can and cannot catch is in
  [docs/commit-check.md](docs/commit-check.md).

## Documentation

Every document is listed in [docs/README.md](docs/README.md). The ideas
behind Gantry, for a first reading, are in [docs/concepts.md](docs/concepts.md).

## Development

Install Gantry with its test tools, in an activated virtual environment
(above), where `python` is that environment's interpreter:

```
python -m pip install -e ".[dev]"
```

The page-script tests also need Node.js 24 and the harness's pinned jsdom:

```
npm ci --prefix tests/page_script
```

Node.js is for development only; installed Gantry never needs it. Without
it the page-script tests skip, except under `CI`, where they fail. See
[docs/page-safety.md](docs/page-safety.md).

The WBS.md history tests need `git` on the path, and follow the same rule:
without it they skip, except under `CI`, where they fail. Those tests
rebuild the git-ignored `samples/history/out` in the checkout once per
pytest session (`python tools/sample_history.py` builds it by hand). The
workers of one parallel session share the checkout's outputs safely: the
first worker that needs `samples/history/out` or the sample portfolio
builds it, and the rest wait. Two pytest sessions in one checkout at once
are still unsafe, so run one pytest session per checkout at a time, with
any number of workers inside it (see [Parallel runs](#parallel-runs)). See
[docs/wbs-history.md](docs/wbs-history.md).

The launcher's tests (`tests/test_cli.py`, the `test_launcher_*` tests)
need `bash` on the path and follow the same rule: without it they skip,
except under `CI`, where they fail. On Windows they always skip; the
launcher there is checked by hand.

The git floor's download tests (`tests/test_git_floor_workflow.py`, the
`test_fetch_*` tests) run that CI job's own download code with a stand-in for
curl. They need `bash`, GNU coreutils, `xz` and `file`. On Windows they
always skip; anywhere else they fail without them.

The devagent contract test, and the portfolio tests that run devagent's
aggregator (`tests/test_portfolio_equivalence.py`), need a devagent checkout
at the release named in `tests/devagent.pin`, given by
`GANTRY_DEVAGENT_DIR`, and devagent's own toolchain (bash and GNU
coreutils). So does the capacity agreement test
(`tests/test_capacity.py`). The contract test of the actuals' busy time by
kind and tokens by model (`tests/test_pace_split.py`) needs a second
checkout, at the release named in `tests/devagent-latest.pin`, given by
`GANTRY_DEVAGENT_LATEST_DIR`. They follow the same rule: without the checkout
they skip, except under `CI`, where they fail. On Windows they always skip.
See
[docs/devagent-formats.md](docs/devagent-formats.md#fixtures-and-the-contract-test)
and
[docs/worksite-page.md](docs/worksite-page.md#reading-devagents-portfolio-json).

Gantry's own tests name the requirements they verify (see
[docs/verification.md](docs/verification.md)). This command runs the whole
suite and writes its results file:

```
python tools/suite_results.py
```

It needs everything a full run needs: Node.js with the harness installed,
the `gantry` console script on `PATH` (an active virtual environment),
`bash`, `git` and a git work tree, both devagent checkouts above, and
pytest-xdist (the `dev` extra installs it). When any
is missing it refuses before running, since a run thinned by skips is a
partial run. It checks the suite's skip gates it knows, so a new skip gate
in the suite needs its check in the tool too. It writes
the git-ignored `out/test-results/pytest.xml`, and only when every test ran
to the end, passed or failed. It takes no arguments, so a run of some tests
(`-k`, one file) is plain `python -m pytest` and never writes that file.
The file reflects the last full run in that checkout, whichever branch it
was on. An installation reads it through the `verification` key
([docs/verification.md](docs/verification.md#the-config-key)), and the RTM
page shows each requirement's state ([docs/rtm.md](docs/rtm.md)).
`tools/suite_results.py` runs the suite serially: its own command has no
`-n`, and it refuses arguments and `PYTEST_ADDOPTS`. On Linux, CI runs
`python -m pytest -q -rs -n 4 --dist loadfile` and writes no results file.
On Windows, CI runs `python tools/suite_results.py` and checks that the file
is there; it keeps no copy of it. Ctrl+C was measured on Linux only. The
command's exit code says whether it wrote the file:

- 0 or 1: written, and pytest's own code (1: some tests failed);
- 3: the file could not be replaced;
- 4: an argument was given, or `PYTEST_ADDOPTS` is set;
- 5: not a full run (the line names what is missing);
- 6: another run in this checkout holds `out/test-results/.lock` (the line
  names its pid; delete the file once that run, and any pytest it started,
  is gone);
- 7: pytest ended without a publishable file (interrupted, or another
  pytest code);
- 8: an internal error.

`tools/runner_suite.sh` runs that command on Linux with no network and prints
its results as one TAP stream. It takes everything the suite needs from a
directory that `tools/runner_deps.sh` fills beforehand, so a locked-down host
can run it, and it fails on any skip that `tools/runner_allowed_skips.txt` does
not list. It refuses a checkout whose `tests/page_script/node_modules` came from
`npm ci`; run `tools/suite_results.py` there. See
[docs/runner-suite.md](docs/runner-suite.md).

The tests of those two scripts (`tests/test_runner_deps.py` and
`tests/test_runner_suite.py`) use local stand-ins for every download. They need
`bash`, `git`, GNU coreutils, `tar`, `gzip` and a Python that can make a virtual
environment (`python3-venv` on Debian and Ubuntu). On Windows they always skip;
anywhere else they fail without them.

`tests/test_docs.py` checks every relative link and anchor in this README and under
`docs/`, so a new doc needs its line in `docs/README.md`, and the change that
adds a view turns its line above into a link.
`.github/workflows/quickstart.yml` runs the quickstart above verbatim on a
fresh clone.

### Parallel runs

With the `dev` extra installed (it brings pytest-xdist), the suite runs on
several workers; 4 is an example:

```
python -m pytest -n 4 --dist loadfile
```

`--dist loadfile` is required. `demo_runs` (`tests/test_demo_reads.py`)
builds into the real `samples/out` and needs its tests on one worker. Under
xdist's default mode a `demo_runs` test can land on a second worker, which
fails and names `--dist loadfile`, so a bare `-n auto` can fail.

A bare `python -m pytest` stays serial whether or not xdist is installed.
In a shell whose `PYTEST_ADDOPTS` carries `-n` (on a devagent lane host, a
machine that runs devagent's issue lanes for gantry, as below), add `-n 0` for
a serial run, or clear the variable (`PYTEST_ADDOPTS= python -m pytest`):
`-p no:xdist` there makes `-n` and `--dist` unknown arguments. With
`PYTEST_ADDOPTS` free of them, `-p no:xdist` rules xdist out entirely.

The parallel-run tests in `tests/test_parallel_build.py` grade a clean clone
of HEAD. They fail with "commit <paths> first: …" while `tools/`,
`samples/` or a `tests/` module the child run imports has an uncommitted
change or an untracked file. Commit or stash it, then run them again.

A devagent lane host runs the suite in parallel through its config's
`suite_env` table:

```
[project.gantry.suite_env]
PYTEST_ADDOPTS = "-n <N> --dist loadfile"
```

For N, take the cores the host can spare for one suite while its other
lanes work, and check its memory: each worker may start its own Node.js
page-script driver, so measure one run's peak at that N against the host's
free memory. The value holds only `-n` and `--dist`, never `-q`: devagent's
run-suite (4.0.0) passes `-q` itself, and a second one hides the summary
line it counts (mtibbits/devagent#709). Before adding the line, reinstall
`.[dev]` in every virtual environment run-suite uses. Without pytest-xdist,
`-n` is an unknown argument: run-suite (4.0.0) records `pytest: (error)`,
and claims-check reports its pytest counts NOT CHECKED. The line goes in
the host's devagent config (`config.toml` in devagent's home).

## Versioning & releases

<!-- Editor note: tests/test_plugin_versioning.py pins the commands in this section and the plugin install lines under Install, tests/test_changelog.py parses each tools/changelog.py command in this section, and tests/test_manifest_check_workflow.py pins release step 3's CI paragraph and ties it to the workflow's triggers. -->

Gantry follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html),
with plain `X.Y.Z` versions (no pre-release or build suffix), so one version
string is valid in both files that carry it. `.claude-plugin/plugin.json`
carries the version, `pyproject.toml`'s `[project] version` mirrors it, and
`tests/test_cli.py` keeps the two equal. The plugin's entry in
`.claude-plugin/marketplace.json` carries no version, because Claude Code
uses plugin.json's value. [CHANGELOG.md](CHANGELOG.md) follows Keep a
Changelog. Each user-visible change adds its entry as a file,
`changelog.d/<key>.<kind>.md`, so two open pull requests never edit the same
CHANGELOG.md lines, and each release compiles the waiting files into its
section with `tools/changelog.py`:

- `<key>` is the issue number, positive with no leading zero (`79`), or, for
  a change with no issue, a slug that starts with a letter and holds lowercase
  letters, digits and single hyphens (`security-policy`).
- `<kind>` is one of `added`, `changed`, `deprecated`, `removed`, `fixed` and
  `security`; it becomes the `### Added` … `### Security` heading.
- The body is one or more Markdown list items, written as they read in
  CHANGELOG.md, wrapped lines indented two spaces, with blank lines between
  items allowed and any code fence closed.

An issue with entries of two kinds has two files, and a later change for the
same issue edits that issue's file. `## [Unreleased]` holds only its pointer
line and the lines carried from before this rule. The suite fails on prose
or a heading other than the six kinds there, as it does on an entry file
that breaks the rules above; review keeps new entries out of
`## [Unreleased]`. `python3 tools/changelog.py check` reports those files, and
`python3 tools/changelog.py preview` prints the section the next release
would write.

A break is a change that makes something an existing installation depends
on fail. An installation depends on:

- its installation config: a change that bumps `config_version` is a break
  ([the version rule](docs/config.md#the-version-rule));
- the private files that config names or finds, in formats Gantry defines:
  today the [requirements file](docs/requirements-format.md), the
  [portfolio file](docs/portfolio-file.md), the
  [fires list](docs/fires-list.md), the
  [estimates file](docs/worksite-page.md#the-estimates-file), a machine's
  [live snapshot](docs/live-snapshot.md), the
  [health file](docs/machine-health.md#the-health-file), the
  [lane plan](docs/lane-plan.md) and the
  [`verifies` links](docs/verification.md) a project's tests write into
  their JUnit XML results files (the JUnit format itself is not Gantry's). Files in
  devagent's formats, such as `WBS.md`, follow devagent's compatibility,
  not this rule;
- the output folder: its page paths (`daily.html`, `index.html`, `lanes.html`, `rtm.html`,
  `strategic.html`, `sites/<name>.html`, `week.html`,
  `look-back-week-<start>.html`), `rtm.csv` by name only (not its
  columns), and `week-plan.json`, where a change that bumps `plan_version` is a break
  ([its version rule](docs/week-plan.md#the-version-rule));
- the refresh folder: `current`, `generations/<id>` and `update.json`,
  where a change that bumps `record_version` is a break
  ([the update record](docs/refresh-and-serve.md#the-update-record));
- a command's contract: `gantry build`, `gantry portfolio`, `gantry fires`,
  `gantry refresh`, `gantry serve`, `gantry snapshot`, `gantry machine-serve` and
  `/gantry:build`;
- the names of the metrics that `gantry machine-serve` gives, and their label
  ([the metrics](docs/machine-service.md#the-metrics));
- the tools it runs on: raising a stated oldest supported version of a tool
  under [Supported versions](#supported-versions) is a break.

One exception covers both the private files and `gantry fires`: a fires
list change that reports a line it did not report before, so a list that
read `read` now reads `read_with_problems` and `gantry fires` exits 1.
Reporting more lines is how the fires list fails closed, so reporting more
lines is not a break
([which lines are reported](docs/fires-list.md#entry-like-lines)).

A second exception covers the portfolio file and `gantry portfolio`: a rule
tightened against degenerate values, under the portfolio file's
[version rule](docs/portfolio-file.md#the-version-rule). A file that passed
may then report the offending key, and `gantry portfolio` exits 1, but the
key's default is used, with any key whose rule names it, and every other
setting still reads. That is how the portfolio file fails closed, so
tightening a rule against degenerate values is not a break.

A release with a break says, in its CHANGELOG section, what broke and what
an operator changes.

Before 1.0.0, a break bumps the minor version and any other change the
patch. From 1.0.0, a fix bumps the patch; an added view, command or optional
config key bumps the minor; and a break bumps the major.

A change reaches installed users as a release, under a new version string.
Whether `claude plugin update` also delivers a merge that leaves the version
unchanged to an install from GitHub is not checked. The 0.1.1 release's
update check moved an install of 0.1.0 to 0.1.1 across a version change,
but no update ran between those releases, so it could not show this. A fresh install between releases is
expected to take `main`'s tree as it is then, under the last released
version string, so the release checks below run while `main` is still at
the tag; the first release's install check is the first to confirm it. A
clone loaded with
`--plugin-dir` is not pinned: it runs whatever the clone has checked out.

### Cutting a release

1. In one change, bump `version` in `.claude-plugin/plugin.json`, set the
   same value as `pyproject.toml`'s `[project] version`, and write the
   release's CHANGELOG section, where `<date>` is the day you tag:

   ```
   python3 tools/changelog.py release <version> <date>
   ```

   It writes `## [<version>] — <date>` from the lines carried under
   `## [Unreleased]` and the files in `changelog.d/`, leaves
   `## [Unreleased]` holding only its pointer line, and deletes the files it
   used. When it refuses, it says why and changes nothing. A break note
   (above) goes in as an item in an entry file; added by hand after
   `release`, it leaves a section that `--fold` refuses to add to, and a late
   entry then needs a new version. Merge the change.
2. Tag `main` only while its head is the release commit, the last commit
   that changed the release section, and only while this, run on `main`,
   prints `## [Unreleased]` and nothing else:

   ```
   python3 tools/changelog.py preview
   ```

   An entry file merged after the release change would otherwise be in the
   tagged code but missing from its notes. If anything merged after the
   release commit, first add what it left waiting to the release section
   (that commit is then the release commit), or cut a new version:

   ```
   python3 tools/changelog.py release <version> --fold
   ```
3. On a clean, up-to-date `main`, validate both manifests with warnings
   treated as errors. The tag command does not do this; it checks only that
   `plugin.json` and the marketplace entry agree:

   ```
   claude plugin validate --strict .
   ```

   CI runs this validation, and a dry run of the tag command, on every pull
   request and every push to `main`, with the latest Claude Code release
   (`.github/workflows/manifest-check.yml`). This step stays: it checks the
   commit being tagged, with the Claude Code that tags it. When a new Claude
   Code release turns that CI job red, that is a defect (see
   [Supported versions](#supported-versions)): an issue is opened, and the
   job stays a required check. To unblock unrelated merges, the maintainer
   may pin the job to the last release that passed until the fix merges, by
   writing `@anthropic-ai/claude-code@<version>` in place of
   `@anthropic-ai/claude-code@latest` in the workflow, and records the pin
   in that issue. The fix's pull request restores the `@latest` spec, so the
   fix is checked with the release that turned the job red. The same job also
   runs the two install commands with the oldest supported Claude Code, the
   release `FLOOR_CLAUDE_CODE` names in the workflow, with no login. That
   release moves only with the Claude Code row under Supported versions, and
   it is never raised to make the job pass.

4. Then push the annotated tag `gantry--v<version>`:

   ```
   claude plugin tag --push
   ```

5. Save that version's CHANGELOG section to `<section file>` and publish the
   GitHub release on the tag. `--verify-tag` stops the release when the tag
   is missing, instead of letting `gh` create a tag of its own that skipped
   the steps above:

   ```
   gh release create gantry--v<version> --verify-tag --title "gantry <version>" --notes-file "<section file>"
   ```

### Checks every release runs

Run these while `main` is still at the tag.

- Private vulnerability reporting is on: this prints `true`.

  ```
  gh api repos/mtibbits/gantry/private-vulnerability-reporting --jq .enabled
  ```

- The plugin check below runs on the latest Claude Code release: run
  `claude update` first. What is posted about the release records the
  machine's operating system, `claude --version`, `git --version` and
  `bash --version`, and the `claude --version` of the check at the oldest
  supported Claude Code.

- The quickstart job at the tag: its run for the tag push, or this:

  ```
  gh workflow run quickstart.yml --ref gantry--v<version>
  ```

- The plugin, by hand. At the first release, a fresh install with the two
  commands under [Install](#install). At each later release, the update
  path from an install of the previous release. It first ran at 0.1.1,
  where it updated an install of 0.1.0 to 0.1.1 (the record is on #174):

  ```
  claude plugin marketplace update gantry
  claude plugin update gantry@gantry
  ```

  `claude plugin update` says a restart is required to apply the update.
  Either way, `claude plugin list` then shows the new version. Then build
  the demo with the installed plugin:

  1. In a folder that is in no git work tree, clone the tag, then run the
     demo build in `<clone>`, which runs every preparation step the demo
     needs:

     ```
     git clone --branch gantry--v<version> https://github.com/mtibbits/gantry.git "<clone>"
     cd "<clone>"
     python3 tools/demo_build.py
     ```

  2. Remove `<clone>/.git`, so the history-less sample site is in no
     repository and its history reads "no data: in no repository": after
     step 4, that site's `Neglected work` line on the strategic page says so
     (docs/wbs-history.md). First check that this fails with
     "not a git repository":

     ```
     git -C "<clone>/samples" rev-parse --show-toplevel
     ```

  3. Delete `<clone>/samples/out`, the sample config's output folder.
  4. Start a Claude Code session in a new, empty folder `<start>` and run:

     ```
     /gantry:build <clone>/samples/gantry.sample.toml
     ```

  5. Check that every page written carries `built <time>; data as of
     <date>`, not `sample data as of <date>`: that shows the installed
     plugin wrote them. Each built site's
     `WBS.md was modified after the portfolio JSON was written` line and
     warning are expected here: the clone's files are newer than the sample
     document's fixed `generated_at`
     (docs/worksite-page.md#the-build-stamp-and-sample-mode).

- The plugin at the oldest supported Claude Code (see
  [Supported versions](#supported-versions)), by hand, after the check
  above. Install that release into a scratch folder `<cc>`, and run it with
  a config folder `<cc-config>` and a home folder `<cc-home>` of its own,
  both new and empty. Then install Gantry from its marketplace as an
  operator does:

  ```
  npm install --prefix "<cc>" @anthropic-ai/claude-code@2.1.89
  export PATH="<cc>/node_modules/.bin:$PATH" CLAUDE_CONFIG_DIR="<cc-config>" HOME="<cc-home>" DISABLE_AUTOUPDATER=1
  claude --version
  claude plugin marketplace add mtibbits/gantry
  claude plugin install gantry@gantry
  ```

  Then repeat steps 3 to 5 of the check above from that shell; the session
  asks to log in once. `/gantry:build` must run its launcher without asking
  to approve the Bash call, and step 5's pages must be written. Then close
  that shell and delete `<cc>`, `<cc-config>` and `<cc-home>`, which may hold
  the login.

- On Windows, by hand, with the latest Git for Windows: steps 4 and 5 of
  the plugin check run too, with the latest Claude Code (`claude update`
  first) and Gantry installed as under [Install](#install). The demo build
  does not run on Windows, so `<clone>` there is a copy of the one prepared
  on Linux by steps 1 to 3. `claude --version`, `git --version` and
  `bash --version` there, run in Git Bash, are recorded with the rest.

- What is posted about a release (the issue comment, and the PR's record of
  the manifest checks) writes every local path as `<start>`, `<clone>`,
  `<home>`, `<cc>`, `<cc-config>` or `<cc-home>`, and must pass this with
  exit 0 before it is posted:

  ```
  python3 tools/commit_check.py names --text "<file>"
  ```

  The command checks for local paths as well as names.
  It prints the line and the form of each path, never the path.

## Support

Gantry has one maintainer and is offered as is, under the MIT license. It
supports Linux (checked on Ubuntu) and Windows.

### What is promised

For the latest release:

- No silent breaks: a break ships only under the version rule above, and
  its CHANGELOG section says what to change.
- Every user-visible change is in [CHANGELOG.md](CHANGELOG.md), and every
  release is a tag and a GitHub release.
- Gantry connects only where
  [Your data stays private](#your-data-stays-private) says.
- Gantry needs no third-party Python package at run time.
- The tool versions below work.
- Security reports have a private route, are acknowledged within seven
  days, and have a published policy ([SECURITY.md](SECURITY.md)).

### What is not promised

No deadline for a fix, no release cadence, no backports to older releases,
no commitment to a requested feature, and no platform but Linux and
Windows. Gantry may run elsewhere, such as macOS, but nothing checks it.

For now, only collaborators can open issues and pull requests or comment
on this repository. Outside issues and pull requests will open later, and
will be read when the maintainer can. Security reports go through
[SECURITY.md](SECURITY.md) in the meantime.

### Supported versions

| Tool | Oldest supported | How it is checked |
|---|---|---|
| Python | 3.11 | On every change: 3.11 and the latest 3.x release, on Ubuntu and Windows (`.github/workflows/test.yml`). |
| git | 2.45 | Latest: on every change, the git on the CI runners, Ubuntu and Windows, which may trail git's latest release; each release records the git it ran on. Oldest: on every change, on the Ubuntu CI runner, the whole test suite runs with git 2.45.0 as the only `git` on `PATH`, built from git's release tarball checked against its SHA-256 (`.github/workflows/git-floor.yml`), including a test that a history read in a partial clone fetches no object (`tests/test_partial_clone.py`). 2.45 is the oldest git that honours `GIT_NO_LAZY_FETCH` (see [Your data stays private](#your-data-stays-private)). |
| Claude Code | 2.1.89 | Latest: on every change, `claude plugin validate --strict` and a dry run of `claude plugin tag` check the plugin manifests with the latest release (`.github/workflows/manifest-check.yml`); at every release, the plugin check under [Checks every release runs](#checks-every-release-runs) runs on the latest release. Oldest: on every change, the same job installs 2.1.89 from npm and runs the two install commands with it, `claude plugin marketplace add` on the checkout and `claude plugin install gantry@gantry`, with no login; at every release, by hand, `/gantry:build` runs on the samples in a 2.1.89 session. 2.1.89 is the oldest release found where `/gantry:build` runs its launcher without asking each time and a command chained after the launcher still needs approval; both were measured on 2.1.6, 2.1.7, 2.1.87, 2.1.89 and the latest release of December 2026. Before 2.1.7, a wildcard permission rule also matched a compound command ([Claude Code's CHANGELOG](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md), 2.1.7), so the chained command ran without asking; 2.1.7 and 2.1.87 ask on every run with a config. |
| bash | 4.1 | `/gantry:build` runs its launcher, `tools/gantry-build.sh`, with bash. Latest: on every change, the launcher's tests run with the bash on the Ubuntu CI runner, which may trail bash's latest release; at every release, the plugin check runs with the bash Claude Code uses there. Oldest, on Linux: on every change, on the Ubuntu CI runner, the launcher's tests run with bash 4.1 first on `PATH`, built from bash's release tarball checked against its SHA-256 (`.github/workflows/bash-floor.yml`). 4.1 is the oldest release checked from which every later release passes the launcher's tests: 4.0 stops on `"$@"` with no arguments under `set -u` (bash's COMPAT file, item 44), which the launcher's no-argument path hits. On Windows, only the bash that comes with the latest Git for Windows is supported, checked by hand at every release. |
| devagent | 3.5.0 | Gantry reads the portfolio JSON (devagent's reading of every `WBS.md`), config and records devagent writes. Latest: the maintainer's own installation runs the latest devagent release. Oldest: on every change, on the Ubuntu CI runners, the contract test runs devagent's own record writers at the release `tests/devagent.pin` names (3.5.0) and compares their output with Gantry's fixtures ([devagent-formats.md](docs/devagent-formats.md#fixtures-and-the-contract-test)), and the portfolio tests run its aggregator over Gantry's `WBS.md` fixtures and samples and compare what Gantry reads from its portfolio JSON with committed snapshots ([worksite-page.md](docs/worksite-page.md#reading-devagents-portfolio-json)); the config format is not yet tested against it. The capacity declaration in that config is tested at the same release: on every change, on the Ubuntu CI runners, the agreement test runs devagent's own capacity reader on Gantry's config fixtures and compares what it prints with what Gantry reads from the same files ([devagent-formats.md](docs/devagent-formats.md#the-capacity-declaration)). Each issue's busy time by kind and tokens by model, which the oldest supported release does not write, are tested at a newer one: on every change, on the Ubuntu CI runners, the contract test runs devagent's own aggregator at the release `tests/devagent-latest.pin` names and checks what Gantry reads from its portfolio JSON ([devagent-formats.md](docs/devagent-formats.md#the-pinned-release)). |

Until a tool's oldest version is stated, only its latest release is
supported. That moves with each upstream release and is not a break.
Stating an oldest version widens support; raising a stated one is a break.
A failure on a tool's latest release is a defect, fixed in a release under
the version rule.

Python needs one more rule. Gantry drops a Python version only after
Python's own support for it has ended, and only in a release that says so,
as a break. Python 3.11's support is scheduled to end in October 2027
([PEP 664](https://peps.python.org/pep-0664/)).

devagent needs one more rule. Gantry's full function needs devagent's
latest release. With an older supported devagent, every page still builds,
and anything that needs a newer devagent contract is shown as missing,
never filled in by Gantry. For example, a portfolio document whose
schema minor predates leaf model tiers (1.1) leaves each leaf's tiers to
its estimates-file row, and a site with neither says so (#14).
A new Gantry feature that needs a newer devagent contract is not a break.

## License

MIT. See [LICENSE](LICENSE).
