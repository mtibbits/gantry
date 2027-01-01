# Installation config reference

A Gantry **installation** is one private copy of Gantry with its own data. Its
**installation config** is one TOML file that tells a Gantry run where that
installation's data lives. Keep it outside this repository. If you do keep
one in a clone, name it `*.local.toml`: the `.gitignore` rule for that name
keeps it out of commits, and no other name is covered.

Every run names its config explicitly:

```
gantry build --config <file>
python -m gantry build --config <file>
gantry build --config <file> --output-dir <dir>
gantry portfolio --config <file>
python -m gantry portfolio --config <file>
gantry fires --config <file>
python -m gantry fires --config <file>
gantry refresh --config <file>
python -m gantry refresh --config <file>
gantry serve --config <file>
python -m gantry serve --config <file>
```

`--output-dir` writes one build into another folder, with a completion
marker ([worksite-page.md](worksite-page.md#every-site-and-the-index)).
`gantry portfolio` checks the portfolio file the config names, without
building ([the portfolio file](portfolio-file.md#checking-the-file)), and
`gantry fires` checks the fires list
([the fires list](fires-list.md#checking-the-file)). `gantry refresh` is
the scheduled job that updates the data and swaps in a new build
([refresh-and-serve.md](refresh-and-serve.md)); a scheduler runs it as
`<python> -P -m gantry refresh --config <file>`
([Scheduling](refresh-and-serve.md#scheduling)). `gantry serve` serves
that live build on the installation's private network until it is
interrupted ([serving](refresh-and-serve.md#serving-the-pages)).

There is **no default config location**: no home-folder lookup, no
environment variable and no fallback. A run of any of these commands with no
`--config` is a usage error (exit 2) naming the flag.

Two commands take no installation config, and refuse `--config`:

```
gantry snapshot --project <name>
python -m gantry snapshot --project <name>
gantry machine-serve --address <address> --port <port> --project <name>
python -m gantry machine-serve --address <address> --port <port> --project <name>
```

Both run on the machine where the work is. `gantry snapshot` prints its live
snapshot ([writing one](live-snapshot.md#writing-one-gantry-snapshot)), and
`gantry machine-serve` answers readers on a private network with it
([machine-service.md](machine-service.md)).
Only `gantry snapshot` and `gantry machine-serve` read without an installation
config. They find devagent's folder and Claude Code's through the environment
or the home folder, and read devagent's config, the state files and planning
folders of the projects they are given, the session list that
`claude agents --json` prints, and a part of the transcript of each session in
that list. No other command finds either folder by itself, reads devagent's
state files or a transcript, or starts `claude`; the others read only what an
installation config names.

## Keys

<!-- Editor note: tests/test_portfolio_file.py reads the portfolio_file row
below; an issue that reads more of the settings rewords it and that test
together.
tests/test_config.py::test_config_doc_fires_rows reads the fires_list and
fires_check_days rows; reword them and that test together.
tests/test_config.py::test_config_doc_lane_plan_row reads the lane_plan row;
reword it and that test together. -->

| Key | Type | Required | Default | Meaning | Owner |
|---|---|---|---|---|---|
| `config_version` | integer | yes | none | the format version; this Gantry reads `2` | #7 |
| `devagent_config` | path | yes | none | devagent's `config.toml`, which names the sites; the full build also reads the capacity it declares, for the week plan ([the rules](week-plan.md#declared-capacity-from-devagent), #39) | #7 |
| `portfolio_json` | path | yes | none | devagent's portfolio JSON, the document devagent's aggregator (`/devagent:portfolio`) writes over every project in `devagent_config`; the build reads every site's nodes and devagent's parse report from it, and no working-tree `WBS.md` ([the rules](worksite-page.md#reading-devagents-portfolio-json)). A missing or unreadable document stops the build (exit 1, nothing written); run the aggregator first | #12 |
| `output_dir` | path | yes | none | the folder the build writes pages and the plan file (`week-plan.json`) into | #9 |
| `as_of` | TOML date (a string is refused) | no | the build machine's local date when the run starts | the date a build treats as today | every dated view |
| `default_unit_hours` | positive number, integer or float (0, a negative, infinity, an integer too large to convert to a float, or a boolean is refused) | no | `6` | the agent-hours given to a leaf with no estimate | #9 |
| `portfolio_file` | path | no | none | the installation's portfolio file ([format](portfolio-file.md)); `gantry portfolio` checks it; the build reads its business requirements, for the trace (#20), its capacity settings and allocations, for the week plan (#61, #37), where a capacity declaration in devagent's config, when the plan uses it, resizes the file's attention hours, or supplies them, and replaces its agent lanes (#39), and its allocations, `serves` lists and checks, for the strategic page (#23), its `[thresholds]`, for the strategic page's time thieves (#29), and its `[milestone]`, for the strategic page's band (#24) | #22 |
| `fires_list` | path | no | none | the installation's fires list, its things that need the operator now ([format](fires-list.md)); `gantry fires` checks it; the full build reads it for its fires ([fires](daily-screen.md#fires)); the strategic page counts them per site and those that name no site ([time thieves](strategic-page.md#time-thieves), #29), and the daily page lists them ([the page](daily-screen.md#the-page), #34) | #30 |
| `fires_check_days` | integer, 1 or more (a float or a boolean is refused) | no | `3` | an open fire this many whole days old is flagged "still a fire?"; it is here and not in the portfolio file's `[thresholds]` because the fires list is a fail-closed source, whose flag must not depend on a portfolio file being configured or readable | #30 |
| `[requirements]` | table | no | none | settings for requirements files | #15 |
| `[site.<name>]` | table | no | none | per-site overrides, keyed by the devagent `[project.<name>]` table name | #7 |
| `[refresh]` | table | no | none | the refresh job's settings, which `gantry refresh` reads ([the job](refresh-and-serve.md)); `gantry build` reads the update record in its `dir`, a read-only root, and its `interval_minutes`, both for [the daily page](daily-screen.md#what-stops-confirmation) | #35 |
| `[machine.<name>]` | table | no | none | one table per machine whose live snapshot Gantry reads ([the format](live-snapshot.md)); the name matches `[A-Za-z0-9][A-Za-z0-9_.-]*` (any other is refused) and is the machine's name in its snapshot | #278 |
| `[live]` | table | no | none | settings for every machine's live snapshot | #278 |
| `[prometheus]` | table | no | none | the installation's Prometheus server, or a file of its answers, from which Gantry works out [each machine's health](machine-health.md), and the limits it uses. The [lane board](lane-board.md#the-words-of-a-machine) shows it | #287 |
| `lane_plan` | path | no | none | the operator's lane plan, a TOML file that says which lanes exist, on which machine, and which issues each takes in which order ([format](lane-plan.md)); with it, `gantry build` writes the [lane board](lane-board.md#the-page), `lanes.html`, and, with at least one machine, [the Do list](daily-screen.md#the-do-list) of the daily page; without it there is no such page, no link to one and no Do list | #283 |
| `[serve]` | table | no | none | the page server's settings, which only `gantry serve` reads ([serving](refresh-and-serve.md#serving-the-pages)) | #64 |
| `[look_back]` | table | no | none | the weekly look-back pages that a full `gantry build` writes ([the pages](look-back.md#the-pages-a-build-writes)); with no table no such page is written and every other page is unchanged, and an empty table takes both defaults | #300 |
| `[[link]]` | a list of tables, at most 8 | no | none | the installation's own links, such as a monitoring dashboard: each shows in [the navigation bar](worksite-page.md#the-installations-own-links) of every page, after Gantry's links, in the order written; with none, no page changes | #293 |

Keys of a `[site.<name>]` table:

| Key | Type | Required | Default | Meaning | Owner |
|---|---|---|---|---|---|
| `requirements` | path | no | none | the site's requirements file ([format](requirements-format.md)); the site is in the trace only when this is set | #15 |
| `estimates` | path, or `false` | no | discovery | the site's estimates file, read whatever its name and never replaced by discovery; `false` turns discovery off; absent, the planning directory's latest `estimates-YYYY-MM-DD*.md` is read ([the rules](worksite-page.md#the-estimates-file)). It gives every open leaf its effort bucket and flags, and model tiers only to a leaf with none in the portfolio JSON ([the per-leaf rule](worksite-page.md#which-estimate-a-leaf-uses), #14); it gives no hours: a leaf's hours come from its own `est:` (#13) | #10 |
| `history` | path | no | the planning directory | the directory whose `WBS.md` git history is read ([the rules](wbs-history.md)); it must lie in a git work tree, whose top level may lie above it; the strategic page's time thieves read it ([the thieves](strategic-page.md#time-thieves), #29) | #28 |
| `verification` | path, or a non-empty list of paths (at most 64, no file named twice) | no | none | the site's test results files: JUnit XML that the site's own test runs write ([the conventions](verification.md)). Gantry reads each test's outcome and the requirement IDs it verifies, and runs no test. Pages and reports name a results file by its site and key, `site.<name>.verification` for one path or `site.<name>.verification[2]` for a list's second entry (counted from 1), never by its path. Absent, the site has no results. Each build reads the files once per run and decides each requirement's verification state ([Verification state](verification.md#verification-state)); the requirements traceability matrix shows it ([rtm.md](rtm.md)), and each worksite page shows its site's part ([Reading the trace](worksite-page.md#reading-the-trace), #74) | #71 |

Keys of the `[refresh]` table:

| Key | Type | Required | Default | Meaning | Owner |
|---|---|---|---|---|---|
| `dir` | path | no | none | the refresh folder, which `gantry refresh` creates and is the one folder it writes: its lock, its update record (`update.json`), its log, the `current` pointer and the generations it builds ([the folder](refresh-and-serve.md#the-refresh-folder)); it may not equal or contain an input root; `gantry refresh` refuses to run without it | #35 |
| `interval_minutes` | an integer from 1 to 1440 | no | `15` | how often the operator's scheduler runs `gantry refresh`; Gantry runs no timer, and records this value with each update for a reader judging how fresh the data is | #35 |
| `update` | a list of commands, each a non-empty list of strings (one string, a flat list or an empty command is refused) | no | `[]` (no update step) | the commands `gantry refresh` runs, in order and with no shell, in the installation config's folder, before it builds; the first that fails ends the update ([the update list](refresh-and-serve.md#the-update-list)) | #35 |
| `step_timeout_minutes` | an integer from 1 to 1440 | no | `10` | the limit for each update command and for the build; one that runs longer is stopped with every process it started | #35 |

Keys of a `[machine.<name>]` table:

| Key | Type | Required | Default | Meaning | Owner |
|---|---|---|---|---|---|
| `file` | path | no, but one of `file` and `url` | none | the machine's live snapshot, a JSON file; one that does not exist is a **missing** snapshot, not a config error. `gantry build` reads it for the [lane board](lane-board.md#the-page) and [the Do list](daily-screen.md#the-do-list), and only when `lane_plan` is set. It is a root all the same: a copy of the sample config that names a file outside the samples is not [sample mode](#where-a-build-may-read-and-write), and a path that cannot be resolved stops the run | #278 |
| `url` | a string: an `http` or `https` address of at most 2048 characters: a host of lower-case letters, digits, `-` and `.`, or an IPv6 address in brackets; an optional port; and a path of letters, digits and `._~-`. One with a user name, a query, a fragment, an empty path segment, a `.` or `..` segment, or a host that ends in a number but is not an IP address is refused, and the message never repeats it | no, but one of `file` and `url` | none | the address the machine's service gives its live snapshot at; [what it must answer](live-snapshot.md#fetching-one), and which certificates are accepted. `gantry serve` fetches it with [`live_pages`](refresh-and-serve.md#the-live-lane-board). `gantry build` reports the machine as `not read by a build`, and never connects. A config that has one is not [sample mode](#where-a-build-may-read-and-write) | #282 |
| `prometheus_label` | a string: a Prometheus label name of ASCII letters, digits and `_`, with no digit first and not `__` first (any other name is refused, also the UTF-8 names that Prometheus 3 allows) | no, but together with `prometheus_value` | none | the name of the label that identifies the machine in Prometheus. It must be a target label, one that Prometheus itself puts on every target of the machine, since the `up` series has no other ([setting it up](machine-health.md#setting-it-up)). A machine with none has the health `unknown`. It may be set without a `[prometheus]` table | #287 |
| `prometheus_value` | a string of 1 to 128 printable characters | no, but together with `prometheus_label` | none | that label's value for this machine, compared exactly; quotes and backslashes are allowed, and stand for themselves | #287 |
| `travels` | true or false | no | `false` | `true` for a machine that may be out of reach with nothing wrong, such as a laptop: when no target of it answers Prometheus it is `away`, not `down` | #287 |
| `link` | table | no | none | a link of the machine's own, such as a dashboard with its history: the [lane board](lane-board.md#the-words-of-a-machine) shows it beside the machine's health, so only when there is a `[prometheus]` table. Its keys are those of a `[[link]]` table, below | #289 |

Keys of the `[live]` table:

| Key | Type | Required | Default | Meaning | Owner |
|---|---|---|---|---|---|
| `max_age_seconds` | an integer from 1 to 86400 (a float or a boolean is refused) | no | `120` | a snapshot taken longer than this before the reference time is old, and one taken longer than this after it is unreadable ([the statuses](live-snapshot.md#the-status)). An open lane board or daily page uses the same limit by the device's clock. An answer from Prometheus made longer than this before or after the reference time says nothing, and the machine's health is `unknown` (#287) | #278 |
| `fetch_timeout_seconds` | an integer from 3 to 60 (a float or a boolean is refused) | no | `3` | the time limit for fetching one machine's `url`, or asking Prometheus about one machine (#287), from the lookup of the name to the last byte; it must be more than the two seconds a machine's service may wait before it answers, so less than 3 is refused | #282 |

Keys of the `[prometheus]` table:

| Key | Type | Required | Default | Meaning | Owner |
|---|---|---|---|---|---|
| `url` | a string: an address with the same rules as a machine's `url`, such as `https://prometheus.example:9090`; a path is allowed, for a Prometheus behind a proxy, and the message of a refusal never repeats the address | no, but one of `url` and `file` | none | the address of the one Prometheus server. `gantry serve` asks it with [`live_pages`](refresh-and-serve.md#the-live-lane-board). A build never connects: every machine's health is then `unknown`, `not read by a build`. A config that has one is not [sample mode](#where-a-build-may-read-and-write) | #287 |
| `file` | path | no, but one of `url` and `file` | none | a JSON file of answers ([its form](machine-health.md#the-health-file)) in place of a server, for samples and tests; one that does not exist makes each machine's health `unknown`, and is not a config error. It is a root all the same, as a machine's `file` is | #287 |
| `answered_within_seconds` | an integer from 90 to 3600 (a float or a boolean is refused) | no | `90` | a machine is reachable when one of its targets answered Prometheus in this many last seconds, and its figures are the latest from the same time. Set it longer, to at least three times the scrape interval, for a Prometheus that asks less often than every 30 seconds; its own default is one minute, which needs `180` | #287 |
| `load_per_core_limit` | a number over 0 and at most 1000 | no | `2` | the most load per core over five minutes, on Linux, before the machine is `strained` ([the figures](machine-health.md#the-figures-and-their-limits)); a value equal to a limit is within it, for this key and the four below | #287 |
| `cpu_percent_limit` | a number over 0 and at most 100 | no | `95` | the same for the CPU use of a Windows machine, in percent over five minutes | #287 |
| `memory_percent_limit` | a number over 0 and at most 100 | no | `90` | the same for the memory in use, in percent | #287 |
| `disk_percent_limit` | a number over 0 and at most 100 | no | `95` | the same for the fullest disk that holds files, in percent | #287 |
| `sensor_percent_limit` | a number over 0 and at most 100 | no | `98` | the same for the temperature sensor not left out that is closest to its own critical value, in percent of that value; a busy, healthy machine can run at 94 | #287 |
| `leave_out_disks` | a list of non-empty strings | no | `[]` | the mount points (`/backup`) and volumes (`E:`) that never count as a machine's fullest disk, on every machine, each compared exactly | #287 |
| `leave_out_sensors` | a list of non-empty strings | no | `[]` | the temperature sensors that never count as a machine's sensor figure, on every machine; each entry is a sensor's `chip` and `sensor` labels as Prometheus gives them, separated by one space (`platform_coretemp_0 temp1`), and is compared exactly ([finding a sensor's name](machine-health.md#the-figures-and-their-limits)) | #348 |

Keys of the `[serve]` table:

| Key | Type | Required | Default | Meaning | Owner |
|---|---|---|---|---|---|
| `address` | a string: an IP address, written as the address itself (no host name, no zone such as `%eth0`, not empty), never the unspecified address (`0.0.0.0`, or `::` in any spelling) nor an IPv4-mapped IPv6 address (`::ffff:a.b.c.d`) | no, but `gantry serve` refuses to start without it | none | the one address `gantry serve` listens on: the build machine's private-network address, or a loopback address behind the private network's own proxy ([who can reach the pages](refresh-and-serve.md#who-can-reach-the-pages)). The loader checks only that it is a string; `gantry serve` checks the rest at start (exit 1, naming `serve.address`) | #64 |
| `port` | an integer from 1 to 65535 | no | `8080` | the port `gantry serve` listens on | #64 |
| `hostnames` | a list of DNS names, each of letters, digits, '-' and '.', with no port, scheme or wildcard (an IP address is refused: the bound address is always allowed) | no | `[]` | names besides the bound address that a request's `Host` may give, compared without regard to case and with any port ignored; a request with any other `Host` is refused (421) | #64 |
| `live_pages` | true or false | no | `false` | `true` lets `gantry serve` draw the lane board when it is asked for, from the machines and Prometheus as they are then ([the live lane board](refresh-and-serve.md#the-live-lane-board)). It has an effect only with a `lane_plan` and at least one `[machine.<name>]` table. Each build then also writes `live-data.json`, a private file that no request can get | #290 |

`gantry serve` also needs `[refresh] dir`, the folder it serves the live build
from; without it, or without `address`, it exits 1 naming the missing key.

Keys of the `[look_back]` table:

| Key | Type | Required | Default | Meaning | Owner |
|---|---|---|---|---|---|
| `week_start` | a string: a day and a 24-hour time with one space between, such as `"friday 09:00"`; the day is a full English name in any case, the hour is `00` to `23` and the minute `00` to `59` (a short name, `24:00`, a missing time or a space before or after is refused) | no | `"monday 00:00"` | the local day and time at which a look-back week starts. Local time is the build machine's, as for `as_of`; in [sample mode](demo.md) it is UTC. When the time is one that the clock skips on that day, the week starts within the hour of it: the file name and the links between weeks give the time written here, and the page's own heading gives the instant, so the two can differ on that one week | #300 |
| `weeks` | an integer from 1 to 26 (a float or a boolean is refused) | no | `4` | how many weeks before the week in progress get a page; a build writes one page more than this, for the week in progress | #300 |

Keys of a `[[link]]` table, and of a machine's `link` table:

| Key | Type | Required | Default | Meaning | Owner |
|---|---|---|---|---|---|
| `label` | a string of 1 to 30 printable characters, with no space at either end | yes | none | the link's words | #293 |
| `address` | a string of at most 2048 characters: `https://`, a host of lower-case letters, digits, `-` and `.`, an optional port, a path of letters, digits and `._~-` between slashes, and an optional query, `?` and then letters, digits and `._~&=-` | yes | none | where the link goes. The path may be absent and may end in one `/`. A user name, a fragment (`#`), a `%`, a space, an empty path segment, and a `.` or `..` segment are refused, as is a host that ends in a number but is not an IP address of four numbers from 0 to 255; the message does not repeat the address, which may hold a password. Gantry never opens the address or checks that it answers | #293 |
| `allow_http` | true or false | no | `false` | `true` lets this link's address start with `http://`; it does nothing to an `https` one | #293 |

```toml
[[link]]
label = "Monitoring"
address = "https://monitor.example/computers?view=all"

[[link]]
label = "Garage"
address = "http://garage:3000"
allow_http = true

[machine.gannet.link]
label = "History"
address = "https://monitor.example/gannet"
```

Keys of the `[requirements]` table:

| Key | Type | Required | Default | Meaning | Owner |
|---|---|---|---|---|---|
| `br_namespace` | name matching `[A-Za-z0-9][A-Za-z0-9_.-]*` (any other value is refused) | no | `life` | the installation namespace: the namespace of the operator's business requirements, which live only in the portfolio file ([format](requirements-format.md#namespaces)) | #15 |

A path is a TOML string. The **Owner** column names the issue that reads the
key. Every key is type-checked, accepted and resolved now. `fires_list`
changes no page and no file the build writes: the build reads it only for
its fires, which change the last line it prints (#32).
`lane_plan` is a root like every other path key: a copy of the
sample config that names a lane plan outside the samples is not in
[sample mode](worksite-page.md#the-build-stamp-and-sample-mode).

An example: the repository's sample (`samples/gantry.sample.toml`), which
puts lighthouse and orchard in the trace, names their test results, a lane
plan, three machines and their health, the look-back weeks and one link of its own, plus an optional site table and the `[requirements]` table at its default.

```toml
config_version = 2
devagent_config = "devagent/config.toml"
portfolio_json = "devagent/out/portfolio/portfolio.json"
output_dir = "out"
as_of = 2026-01-20
portfolio_file = "portfolio.md"
fires_list = "fires.md"
lane_plan = "lane-plan.toml"

[requirements]
br_namespace = "life"

[site.lighthouse]
requirements = "lighthouse/requirements.md"
history = "history/out/lighthouse"
verification = ["lighthouse/results-pytest.xml", "lighthouse/results-bats.xml"]

[site.harbor]
history = "history/out/harbor"
estimates = false

[site.orchard]
history = "history/out/orchard"
requirements = "orchard/requirements.md"
verification = "orchard/results-pytest.xml"

[machine.gannet]
file = "live/gannet.json"
prometheus_label = "host"
prometheus_value = "gannet"

[machine.tern]
file = "live/tern.json"
prometheus_label = "host"
prometheus_value = "tern"

[machine.plover]
file = "live/plover.json"
prometheus_label = "host"
prometheus_value = "plover"

[prometheus]
file = "live/health.json"

[look_back]
week_start = "monday 00:00"
weeks = 4

[[link]]
label = "Monitoring (example)"
address = "https://monitor.example/computers?view=all&range=day"
```

## The version rule

`config_version` is an integer, currently `2`. A file with no
`config_version`, or with a number other than the one this Gantry reads, is
refused, naming both numbers.

- **Compatible (no version bump):** adding an optional key. An older Gantry
  then refuses the newer key as an unknown key, which says what to upgrade.
- **Incompatible (bumps `config_version` by one):** making a key required,
  removing a key, or changing a key's type or meaning. This holds before the
  first release as after it. Gantry then refuses a file with the older number,
  naming both numbers, and the history below records what changed.

A release that bumps `config_version` carries a migration note in its
CHANGELOG section: each key added, removed or changed, and what to write
instead.

### Version history

| Version | Change |
|---|---|
| 1 | Initial format (#7). |
| 2 | `portfolio_json` is required (#12): the build reads every site from devagent's portfolio JSON, not from each `WBS.md`. Gantry refuses a version-1 file naming both edits: set `config_version = 2` and add `portfolio_json = "<path>"`. |

## Encoding

Both files are read as UTF-8. A file that starts with a byte-order mark (which
some Windows editors and PowerShell 5.1 write) is refused with a message
saying so: save it without one. A file that is not valid UTF-8, including one
that also starts with a byte-order mark, is refused naming the byte where
decoding failed: `is not valid UTF-8 at byte N`. A path that is not a regular
file, a folder for example, is refused before it is opened, the same on every
operating system: `cannot read the config: not a file`, or
`cannot read the devagent config: not a file`. Any other failure to read names
the operating system's reason, or the refusal of a path outside the configured
roots.

## Unknown keys

An unknown key is refused, naming it, at the top level and inside every
table (for example `unknown key 'site.harbor.foo'`), so a
typo in a private file fails loudly instead of being ignored.

## Paths

These rules hold in every config Gantry reads: this file and devagent's
`config.toml`.

- **A bare `~` expands** to the home folder: `~` alone, or `~` followed by
  `/`, on every operating system. A backslash after `~` counts as a separator
  only on Windows; on Linux such a value is refused as a user-name form.
  `~` followed by a user name is refused on every operating system (only a
  bare `~` is expanded).
- **A relative path resolves against the folder of the file that holds it**,
  never against the working directory. In the installation config that is the
  config's own folder; for a `devdoc_dir` it is the folder of devagent's
  `config.toml`. This base is Gantry's rule: devagent defines none, so a
  relative `devdoc_dir` can behave differently in devagent's own scripts.
- **A path absolute only on another operating system is never re-rooted**
  under the config's folder. A drive-letter path read on Linux, or a
  `/`-rooted path with no drive read on Windows, is an error naming the key
  in the installation config, and that site's problem as a `devdoc_dir`.
- **On Windows, a drive-relative path** (a drive letter and a colon with no
  separator after them) is refused: write it absolute or relative.

Resolution only makes paths absolute; it does not open them, and it does not
confine where a build may read; [Where a build may read and
write](#where-a-build-may-read-and-write) does.

## Where a build may read and write

A run opens files only under its **roots**, checked each time Gantry opens,
lists, stats, writes or deletes a file, not only when it reads the config.
Every file access in Gantry goes through one module, `gantry/roots.py`.

**What a root is.** The roots of a run with an installation config are:

- the installation config itself and the devagent config it names;
- the value of every path key (every key whose kind is a path, a path or
  `false`, or a path or a list of paths, in the [keys table](#keys)), at the
  top level, in `[refresh]` and `[prometheus]`, and in each `[site.<name>]` and `[machine.<name>]` table; a list gives one root per path,
  keyed by its label (`site.<name>.verification[2]`). A key's root kind comes
  from the key, never from the disk: `devagent_config`, `portfolio_file`,
  `fires_list`, `lane_plan`, `requirements`, `estimates`, `verification`, a machine's `file` and `[prometheus] file` are **file**
  roots, which admit only that one file (a file key
  that names a folder makes nothing under it readable, and the folder
  cannot be listed through it); `output_dir`, a site's `history` and
  `[refresh] dir` are **directory** roots, which admit everything under them;
- every site's planning directory (`devdoc_dir`), read from the devagent
  config; a `devdoc_dir` that cannot be resolved adds no root, and that site
  keeps its problem;
- the `gantry` package directory, read-only (the page templates and static
  files).

The roots grow as the config is read: the run first reads only the file
given with `--config`, then only the devagent config that file names, and
only then the planning directories. **No default installation config is ever
read**, from the working directory, the home folder or the environment.

`gantry snapshot` and `gantry machine-serve` have roots of their own, all
read-only: devagent's `config.toml`, the two state files of each project they
are given, and that project's planning directory, and Claude Code's folder of
transcripts, `projects` in `CLAUDE_CONFIG_DIR` or in `.claude` in the home
folder.
They open the transcript of every listed session, whatever its project, since
that is where the issue it works on is found. Of a session they find to be in a
project that is not named, they give the state alone. They compare the folder
each session runs in with the projects' folders, which resolves those paths
and opens none of them.

**Writable roots** depend on the command. `gantry build` may write only under
`output_dir`; `gantry portfolio` and `gantry fires` write nothing;
`gantry refresh` writes only under its `[refresh] dir`, and `gantry serve`,
`gantry snapshot` and `gantry machine-serve` write nothing.
Every other root is read-only. A write,
rename or removal must act below some writable root: at a root's own path it
would change the folder above. Creating the root folder is the one exception.
A root inside a writable root is an ordinary path of the outer one. A writable
root may not equal or contain an input root (either config file, a planning
directory, a site's `history` directory or the package directory): that is a
config error, exit 1, naming the key (`output_dir`, or `refresh.dir` for
`gantry refresh`) and every input it holds. The files the other path keys name
(`portfolio_file`, `fires_list`, `lane_plan`, `requirements`, `estimates`,
`verification`, a machine's `file`, `[prometheus] file`) are not input roots for this rule: one may
sit inside `output_dir`, and a build can then overwrite it.
This refuses some configs that worked before the rule: an `output_dir` of
`.` beside the installation config, for example, now fails `gantry build`
with `key 'output_dir' contains the config file itself`. Point `output_dir` at a
folder of its own, such as `out`. A missing `output_dir` and its missing
parents are still created.

**Git reads a history directory's repository.** To read a site's `WBS.md`
history ([the rules](wbs-history.md)), Gantry starts git, a child process,
in the site's history directory (its `history` key, else its planning
directory), after checking that directory is under a root. Git then reads
the repository that holds it, whose top level may lie above the root, as a
shared planning repository's does. It never reads a repository whose top
level is the gantry root or above it: discovery stops at the gantry root,
and such a repository is refused. A history directory outside every root is
never handed to git: the site's history reads `no data: history directory is
outside the configured roots`. The one working-tree file git is given, the
planning directory's `WBS.md` (to tell whether it is committed), is resolved
and checked against the roots first; outside them the check reads as not
checked, and git never receives the path
([the uncommitted check](wbs-history.md#the-uncommitted-check)).

**The fetch reads the system's trust store.** To check the certificate of a
machine's `https` address, or of Prometheus's, the TLS library reads the certificates the system
trusts, or those that the environment's `SSL_CERT_FILE` and `SSL_CERT_DIR` name,
wherever they are. No build does this: `gantry build` fetches nothing.

**Files are resolved where they are opened.** Each path is resolved at the
moment of use, with symlinks and Windows junctions followed and `..`
collapsed, and compared with each root (case-insensitively on Windows,
exactly elsewhere).
On Windows a path written with the `\\?\` long-path prefix, on a drive or on a
network share, compares as the same path without it; the path opened keeps
the prefix.
A path that lands outside every root is refused, and the refusal names the
config key or file kind and the site, never a path: `WBS.md for site harbor
is outside the configured roots`. The refusal is reported where that file's
other errors are: a planning directory or its `WBS.md` becomes that site's
reason, an estimates file an unreadable-estimates entry (the page still
builds), a config file a config error (exit 1), and a page write a failed
write naming `output_dir` (exit 1 for `--site`). A refused write is a
*write* refusal, a refused read a *read* refusal; neither is an operating
system error.

**A link at a root moves that root.** Because a root is itself resolved with
links followed, a planning directory that is a link (a planning tree kept on
another drive) becomes a root at its target. That is allowed on a real
installation. For the demo it is caught by sample mode (below), by the test
that lists every root of the sample config, and by the Pages stamp check
(docs/demo.md). A
link *below* a root that leads out of every root is what the open-time check
refuses. One reader follows no link at all, inside the roots or out:
devagent's per-issue records ([devagent-formats.md](devagent-formats.md#links)).

**Sample mode** means every root lies in the sample directory, `samples/`
under the gantry root (the folder holding the running `gantry` package),
found from the package itself and never from the working directory or the
config's folder. The package directory is not counted. A copy of the samples
anywhere else is never sample mode, and neither is a config that gives a
machine or Prometheus a `url`: what a service answers is not sample data. See
[the build stamp](worksite-page.md#the-build-stamp-and-sample-mode).

**The threat model.** The check guards against links, `..` segments and stray
paths in data and config, and against reading config the run was not given.
It is not a defence against a concurrent adversary on the build machine who
swaps a path component for a link between the check and the open, and a hard
link is not detected (it is indistinguishable from an ordinary file).

## Sites

The sites come only from devagent's config: they are the keys of its parsed
`project` table, in the order each first appears in the file. A nested table
such as `[project.<name>.permissions]` is a field of its site, never a site.
A site's planning directory is its `devdoc_dir`. Gantry keeps no site list
of its own: a project added to devagent's config appears with no change to
the installation config.

A site is listed with the reason it cannot be read, and does not stop the
others, when:

- its name does not fully match `[A-Za-z0-9][A-Za-z0-9_.-]*` (devagent's
  `ID_TOKEN_RE`; names are used in file names and in `<site>:Issue-N`
  references);
- it has no `devdoc_dir`, or one that is not a usable path;
- its planning directory does not exist or is not a directory;
- there is no `WBS.md` file in it, or Gantry cannot tell;
- devagent's portfolio JSON says its `WBS.md` could not be read
  (`WBS.md unreadable: <devagent's reason>`), or does not hold the project,
  or reads it otherwise than Gantry's own check of the planning directory
  (listed as out of date, [worksite-page.md](worksite-page.md#statuses));
- its `WBS.md` is a link that leads outside the configured roots
  (`WBS.md for site <name> is outside the configured roots`).

**Use an absolute `devdoc_dir`.** Gantry resolves a relative `devdoc_dir`
against the folder of devagent's config; devagent's aggregator resolves it
against the folder it runs in. The two agree only when the aggregator runs
from that folder (as `tools/sample_portfolio.py` does for the samples), so a
real installation should give every `devdoc_dir` as an absolute path. When
they disagree, the site is listed as out of date with both statuses and not
built (#12). With a relative `devdoc_dir` that devagent resolves elsewhere,
the `WBS.md` whose time the build compares with the portfolio JSON's
`generated_at` (#205, [worksite-page.md](worksite-page.md#the-build-stamp-and-sample-mode))
may not be the one devagent read, and a STUCK marker the build lists may
carry the step, reason and time of another folder's marker (#202,
[devagent-formats.md](devagent-formats.md#documented-stuck-markers-in-a-build)).

A `[site.<name>]` table naming no devagent project is a **warning**: it is
printed on stderr and also returned as data with the sites, for later pages
to list.

A site is in the trace only when its `requirements` key is set. Two kinds of
site cannot be in the trace, because their name cannot be a requirements
namespace: a site named like `br_namespace` (exactly, case included), and a
site whose name fails the pattern above. Each is still listed; if its
`requirements` key is set, the key is not read and a warning on stderr
names the site and the key (`key 'site.<name>.requirements' is not read:
... so it cannot be in the trace`). With no key set there is no warning.
The rules are in [requirements-format.md](requirements-format.md#in-the-trace).

A missing or invalid devagent config, or one with no `project` table or an
empty one, is an error: a build with no sites almost always means
a wrong path.

`gantry build` builds every site: each site's worksite page to
`<output_dir>/sites/<name>.html`, then the daily page,
`<output_dir>/daily.html` ([daily-screen.md](daily-screen.md#the-page)), then the week view,
`<output_dir>/week.html`, then, only with the `lane_plan` key, the lane board,
`<output_dir>/lanes.html` ([lane-board.md](lane-board.md#the-page)), then, when the config has a
`[look_back]` table, each look-back page,
`<output_dir>/look-back-week-<start>.html` ([look-back.md](look-back.md#the-pages-a-build-writes)),
then the strategic page,
`<output_dir>/strategic.html` ([strategic-page.md](strategic-page.md)), then the requirements
traceability matrix, `<output_dir>/rtm.csv` and `<output_dir>/rtm.html`
([rtm.md](rtm.md)), then `<output_dir>/index.html`, which
lists every site with its open leaves, finish and report count, or why it
was not built, then the week plan, `<output_dir>/week-plan.json`
([week-plan.md](week-plan.md#the-plan-file)). Every page starts with
[a navigation bar](worksite-page.md#the-navigation-bar) that links the
views and the installation's own links (`[[link]]`). It prints one absolute path
per file written, then one
`trace <site>:` line per written page whose site is in the trace, whose
trace report has an item or that has verification evidence
([worksite-page.md](worksite-page.md#reading-the-trace)), then one
`fires:` line ([daily-screen.md](daily-screen.md#the-stdout-line)). A site that
cannot be built is listed on the index and on stderr with its reason, and
does not stop the others; a name that fails the pattern above is printed
escaped (a tab as `\t`, an ESC as `\x1b`). The reading rules are in
[worksite-page.md](worksite-page.md#reading-wbsmd). When the matrix cannot
be made or written, stderr has `gantry: warning: RTM not built: <reason>`,
neither of its paths is printed, the index names the reason in place of its
link, and the exit code is unchanged ([rtm.md](rtm.md#when-it-cannot-be-built)).

`gantry build --site NAME` writes only that site's worksite page, and no
index and no plan, creating `<output_dir>/sites/` when it is missing;
[worksite-page.md](worksite-page.md#every-site-and-the-index) has the
pages, the index, the reasons and the errors. The page's durations use
`default_unit_hours`.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | the daily page, the week view, the lane board when there is a lane plan, the strategic page and the index were written and at least one site page was written (sites not built and warnings do not change it), or `--site` wrote its page |
| 1 | a config error: the installation config or devagent's config is missing, unreadable, invalid or refused; no site page was written (the index is still written); the index or the output folder cannot be written; daily.html cannot be made or written; the week page cannot be rendered or written; lanes.html cannot be made or written; live-data.json cannot be written or removed; a look-back page cannot be rendered or written, or the look-back weeks cannot be worked out; the plan file cannot be written; strategic.html cannot be made or written; or, with `--site`, a site that is not configured, clashes in case with an earlier site or cannot be built, a render error, or a page that cannot be written |
| 2 | a usage error, such as a missing `--config` |

`gantry refresh` has its own exit codes ([refresh-and-serve.md](refresh-and-serve.md#exit-codes)), and so do
`gantry serve` ([serving the pages](refresh-and-serve.md#serving-the-pages)),
`gantry snapshot` ([its exit codes](live-snapshot.md#time-and-exit-codes)) and
`gantry machine-serve` ([its exit codes](machine-service.md#exit-codes)).

## Supported platforms

Windows and Linux, on Python 3.11 or later (for `tomllib`), with no
third-party package at run time; pytest and pytest-xdist are development
dependencies only. CI runs the tests on both, on Python 3.11 and the newest
release. macOS is not tested, though nothing here is meant to prevent it.

`gantry build` needs devagent's portfolio JSON (`portfolio_json`, #12), and
devagent's aggregator that writes it needs bash and GNU coreutils, which
Windows does not provide. On Windows, run Gantry under WSL as well, beside
the aggregator, and point `portfolio_json` at the document it writes. A
native-Windows Gantry cannot use a document a WSL aggregator wrote: Gantry
refuses a WSL-style absolute `devdoc_dir` as a path for another OS, and
devagent reads a drive-letter one as relative, so no absolute `devdoc_dir`
names the same folder to both, and every site would be listed out of date.

## The Claude Code plugin

The repository is also a thin Claude Code plugin. Load it from a clone and
run the build from a session:

```
claude --plugin-dir <clone>
/gantry:build <installation config>
```

A marketplace install runs the same launcher; see the README's
[Install](../README.md#install).

`/gantry:build` runs `tools/gantry-build.sh`, which runs
`python -P -m gantry build --config <config>` with the plugin's root on
`PYTHONPATH`, so it needs no pip install. It runs the command `python`, or
`python3` when there is no `python` (stock Debian and Ubuntu provide only
`python3`), and first checks that it is Python 3.11 or later. `-P` keeps the
working directory off `sys.path`, so a `gantry` folder there cannot shadow
the plugin's package. The argument is passed as one quoted argument, never
through shell expansion of its contents, and a relative path resolves
against the session's working directory. Because the argument is taken
literally, `~` in it is not expanded: write the path in full, or relative
to the working directory.

The launcher's grammar is `gantry-build.sh [<config>]`: with no argument it
runs `gantry build`, which reports the missing `--config` (exit 2), and an
empty argument counts as none; with one,
it passes it as `--config`; with more, it is a usage error (exit 2). With
neither `python` nor `python3` on `PATH` it exits 127.

On Windows, a Microsoft Store `python` alias that is not a real install fails
the version check; the launcher's message shows what that command reported.
Install Python, or turn the alias off in Windows' app execution alias
settings.

## Adding a key

A later issue that needs a key adds it, in its own change, to:

1. the key registry in `gantry/config.py` (`KEYS`, `SITE_KEYS` for a
   per-site key, `REQUIREMENTS_KEYS` for a key of the `[requirements]`
   table, `REFRESH_KEYS` for a key of the `[refresh]` table, `MACHINE_KEYS`
   for a per-machine key, `LIVE_KEYS` for a key of the `[live]` table,
   `PROMETHEUS_KEYS` for a key of the `[prometheus]` table,
   `SERVE_KEYS` for a key of the `[serve]` table, `LOOK_BACK_KEYS` for
   a key of the `[look_back]` table, or `LINK_KEYS` for a key of a
   `[[link]]` table or of a machine's `link`), with its
   type, whether it is required, its default and its owning issue;
2. a field of the same name on `Config` (or `SiteOverride` for a per-site
   key, `RequirementsSettings` for a `[requirements]` key,
   `RefreshSettings` for a `[refresh]` key, `MachineSettings` for a
   per-machine key, `LiveSettings` for a `[live]` key,
   `PrometheusSettings` for a `[prometheus]` key, `ServeSettings`
   for a `[serve]` key, `LookBackSettings` for a `[look_back]` key, or
   `LinkSettings` for a `[[link]]` key) that
   `load_config` fills; a path key is resolved there like the
   others (a test checks every registry key has its field);
3. a row in the tables above, whose Owner cell is the registry's owner
   exactly (a test checks every registry key has its row);
4. `samples/gantry.sample.toml`, when the key names a file the samples
   provide;
5. for a path key (its kind a path, a path or `false`, or
   a path or a list of paths: `PATH_KINDS` in `gantry/config.py`), its root
   kind (`root="file"` or `root="directory"` on its registry entry; a test
   checks every path key has one; a `[site.<name>]` key with a directory root
   is also an input root, which no writable root may hold). `config_roots` in
   `gantry/sites.py` makes roots only from `KEYS`, `SITE_KEYS`,
   `REFRESH_KEYS`, `MACHINE_KEYS` and `PROMETHEUS_KEYS`, so a path key in another table also needs that table
   walked there, or its value gets no root and every access to it is
   refused. A test sets every path key and fails, naming the key, when one gets
   no root.

A new optional key needs no version bump; anything else follows the version
rule above.
