# Refreshing the data and serving the pages

The **refresh job** keeps an installation's pages current without a Claude
session: an OS scheduler runs `gantry refresh --config <config>` every
`interval_minutes`, and each run updates the data root, records the update,
builds a fresh set of pages and swaps it in whole. The **page server**,
`gantry serve --config <config>`, serves that live build to the operator's
own devices on the installation's private network, and nothing else
([Serving the pages](#serving-the-pages)). This page covers both.

<!-- Editor note: tests/test_docs.py's test_refresh_doc_covers_the_setup_points,
test_refresh_doc_commands_parse, test_refresh_doc_scheduler_examples_hold_no_path_or_host
and test_refresh_doc_record_examples_read read this page: its seven headings,
the folder entries, the record's fields and statuses, both JSON examples, the
exit-code table and every `gantry refresh` line in the examples. Its
test_serve_doc_* tests read the serving sections: their tokens, the `[serve]`
example, the read timeout and every `gantry serve` line. Reword them
together. -->

The `[refresh]` table of the installation config sets the job
([its keys](config.md#keys)):

```toml
[refresh]
dir = "<refresh folder>"
interval_minutes = 15
update = [["git", "-C", "<data clone>", "pull", "--ff-only"]]
step_timeout_minutes = 10
```

The `[serve]` table sets the page server ([its keys](config.md#keys)):

```toml
[serve]
address = "<private network address>"
port = 8080
hostnames = ["<private network name>"]
```

## What one run does

One run is:

```
gantry refresh --config <config>
```

or, from a virtual environment, `<python> -P -m gantry refresh --config <config>`.
Run it from an install pinned at a release (a clone checked out at a release
tag and installed, as in [Scheduling](#scheduling)), not from a development
checkout whose code changes under the scheduler. It needs only Python and
the programs the update list names. In order, it:

1. **Takes the lock.** It creates `[refresh] dir` and its `generations/`
   folder when they are missing, then takes an exclusive OS lock on
   `lock` in that folder. When another run holds it, it prints
   `skipped: a refresh is still running`, exits 0 and changes nothing. The
   OS frees the lock when its holder ends, so a run that crashed never
   blocks the next one. Stopping the job from outside (a hand `kill`, or a
   wrapper's own time limit) does not stop an update command that is
   running: it goes on outside the lock and with no time limit, and a pull
   may still hold `.git/index.lock`.
2. **Updates the data root.** It runs each command of `[refresh] update` in
   order, without a shell, in the installation config's folder, each for at
   most `step_timeout_minutes`. A command that runs longer is stopped with
   every process it started: on Linux and other POSIX systems the command
   leads its own process group, which is killed; on Windows
   `taskkill.exe /T /F` is run by its full path under `SYSTEMROOT`, so a
   scheduler's short `PATH` cannot hide it. The first command that exits
   non-zero, runs out of time or cannot be started ends the update; later
   commands do not run. Every command's output, and the build's, goes to
   `last-run.log`.
3. **Records the update.** It writes `update.json` with this run's update
   and the previous record's last build, so the build that follows can show
   a failed update on the very next page.
4. **Builds a new generation.** Whether or not the update succeeded, it runs
   the build in a child process, with the Python that runs the refresh and
   the folder holding the running `gantry` package on `PYTHONPATH`:
   `<python> -P -m gantry build --config <config> --output-dir <refresh folder>/generations/<id>`,
   in `[refresh] dir`, with the same time limit. `-P` keeps the working
   folder off Python's import path, so a `json.py` in a pulled repository or
   the refresh folder never runs inside the build. A build with
   `--output-dir` writes its completion marker, `build.json`, last
   ([the marker](worksite-page.md#every-site-and-the-index)).
5. **Swaps it in whole.** When the build exited 0 or 1 and its `build.json`
   holds that same exit code, the run rewrites `current` to name the new
   generation (a reader on Windows can hold `current` open, so the rewrite
   is retried for 2 seconds; when it still fails, the live generation stays,
   the new one is deleted and the record says `swap failed`). A build that
   exits 1 on purpose (no site page was written, say) is swapped in: its
   pages say why. So is one that could not make the lane board: its other
   pages are new, and it has no `lanes.html`. Any other build (no
   marker, a marker that does not match, another exit code, a crash after
   the index, a timeout) leaves the live generation as it was, and its own
   generation is deleted.
6. **Records the build.** It writes `update.json` again, adding this run's
   build and swap.
7. **Sweeps.** After a swap it deletes every generation but the new one and
   the one `current` named before. A generation that cannot be deleted (a
   file in it is open on Windows) is left for the next run and never fails
   this one. When `current` held something that is not a generation id, the
   sweep is skipped.

Each generation is built from nothing, so a page for a site that is no
longer built is gone from the live generation after the next refresh.

**Freshness.** With the scheduler running the job every `interval_minutes`,
a change pushed to a copy the update pulls is in the live generation by the
end of the first refresh that starts after the push, is not skipped, and
whose update succeeds. That bound holds only while a run finishes within one
interval: keep the update's and the build's time well inside it. When an
update fails, the generation swapped in and the record name the failure and
when data was last updated.

## The refresh folder

`[refresh] dir` holds only the job's own files. It may not equal or contain
the installation config, the devagent config, a planning directory, a
site's `history` directory or the `gantry` package: that is a config error
naming `refresh.dir` ([the rule](config.md#where-a-build-may-read-and-write)).
Gantry itself writes nothing outside it; the update commands write where
they are pointed (the data clones).

- `lock`: the file the run locks; it stays empty.
- `update.json`: [the update record](#the-update-record).
- `last-run.log`: the output of every update command and of the build, with
  Gantry's own warning and error lines, replaced each run. It is where to
  look when a run fails; the record holds no output.
- `current`: the live generation's id and nothing else (no path, no
  newline).
- `generations/<id>`: one folder per generation, each a complete output
  folder (`index.html`, `sites/`, `daily.html`, `week.html`, `lanes.html` when there is a lane
  plan, `strategic.html`, `rtm.html`, `rtm.csv`, `week-plan.json`,
  `build.json`, the look-back pages, `look-back-week-<start>.html`, when
  the config has a `[look_back]` table, and `live-data.json`, a private file, for
  [the live lane board](#the-live-lane-board)). An id is the run's UTC time and a random
  suffix, such as `20261119T124503Z-0a1b2c3d`, made only of ASCII letters,
  digits and `-`, and never reused. The live generation and the one before
  it are kept.

`gantry serve` serves only files of the live generation, the one `current`
names when a request arrives: never `lock`, `update.json`, `last-run.log`
or `current`, nor anything else at the top of the refresh folder. One file of
the generation is never served either: `live-data.json`. The lane board can be
[drawn on request](#the-live-lane-board) in place of its file.

## The update record

`update.json` is written through a temporary file and a rename, twice per
run: before the build, with this run's update and the previous record's
`last_build`, then after the swap or the failed build, with this run's
`last_build`. Every time is ISO 8601 with its UTC offset. The record holds
no absolute path and no command output. An example, after a run whose pull
failed but whose build was swapped in:

```json
{
  "record_version": 1,
  "attempted_at": "2026-11-19T12:45:03+00:00",
  "ok": false,
  "steps_run": 2,
  "failed_step": {
    "index": 2,
    "program": "git",
    "reason": "exit 1"
  },
  "last_ok_at": "2026-11-19T12:30:02+00:00",
  "interval_minutes": 15,
  "last_build": {
    "at": "2026-11-19T12:45:09+00:00",
    "ok": true,
    "exit": 0,
    "swap": "swapped"
  }
}
```

- `record_version`: the record's format version, `1`.
- `attempted_at`: when this run's update started.
- `ok`: whether every update command exited 0 (an empty `update` list is a
  successful update of zero steps).
- `steps_run`: how many commands were tried, the failing one included.
- `failed_step`: `null` when `ok`; else `index`, the failing command's
  position from 1, `program`, the file name of its first word, and
  `reason`: `exit N` (any integer: a POSIX process killed by a signal
  exits negative, and a Windows code can reach ten digits), `timed out` or
  `could not start`.
- `last_ok_at`: when the data was last updated: this run's `attempted_at`
  on success, else the previous record's, else `null`.
- `interval_minutes`: the configured interval, for a reader judging how
  fresh the data is.
- `last_build`: `null` before any build; else `at`, when the build ended,
  `ok`, true only for a build that exited 0 and was swapped in, `exit`, its
  exit code (`null` when it timed out or could not start), and `swap`:
  `swapped`, `swap failed` or `not swapped`.

The first record of the first run, when its update failed, has its empty
forms:

```json
{
  "record_version": 1,
  "attempted_at": "2026-11-19T12:45:03+00:00",
  "ok": false,
  "steps_run": 1,
  "failed_step": {
    "index": 1,
    "program": "git",
    "reason": "could not start"
  },
  "last_ok_at": null,
  "interval_minutes": 15,
  "last_build": null
}
```

A reader (the daily page, [daily-screen.md](daily-screen.md#what-stops-confirmation);
`gantry.refresh.read_update_record(roots, path)`)
gets one of four statuses, and never an exception:

- `ok`: a well-formed version-1 record;
- `missing`: there is no `update.json` yet;
- `unreadable`: the file cannot be read, lies outside the run's roots, is
  not strict JSON (duplicate keys, `NaN`, invalid UTF-8 and the like are
  refused), or is not a well-formed version-1 record;
- `unknown_version`: an integer `record_version` other than 1, checked
  first, so a newer record is never misread as a bad one.

A run that finds the previous record `unreadable` or `unknown_version`
prints `gantry: warning: previous update.json is <status>: <reason>;
last_ok_at starts again` and goes on.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | the update succeeded, the build exited 0 and its generation was swapped in; or the run was skipped because another run holds the lock |
| 1 | anything else: a config error (no `[refresh] dir` included), a failed update (even though a generation naming the failure was swapped in, so a scheduler shows the run as failed), a build that failed or exited 1, a failed swap, or a failure of the job's own files |
| 2 | a usage error, such as a missing `--config` |

Each of these failures prints one line on stderr, also written to
`last-run.log`:
`gantry: error: update step <index> (<program>): <reason>`,
`gantry: error: build failed: <why>`,
`gantry: error: build exited 1; its generation was swapped in`, or
`gantry: error: swap failed: current could not be replaced in 2 s`.

`gantry serve` has its own exit codes, under
[Serving the pages](#serving-the-pages).

## Scheduling

Install Gantry for the job from a clone checked out at a release tag, into
a virtual environment of its own, so that a later checkout of the clone
does not change the running job (`<python>` is that environment's Python,
by its full path; `<config>` is the installation config, by its full path):

```
git -C <clone> checkout gantry--v<version>
<python> -m pip install <clone>
```

Then have the OS scheduler run the job every `interval_minutes`. Quote a
path that holds a space, as the examples do. The job must also run after a
reboot with no one logged in, so on Linux run `loginctl enable-linger` once
for the job's user (a user timer otherwise runs only while that user has a
session), and on Windows create the task with `/RU <user>` and that user's
password (`/RP`), so it runs whether or not the user is logged on.

On Linux, a systemd user service and timer (in the user unit folder, then
`systemctl --user enable --now gantry-refresh.timer`). `gantry-refresh.service`:

```ini
[Unit]
Description=Gantry refresh

[Service]
Type=oneshot
ExecStart="<python>" -P -m gantry refresh --config "<config>"
```

`gantry-refresh.timer`, for an `interval_minutes` of 15:

```ini
[Unit]
Description=Run Gantry refresh every 15 minutes

[Timer]
OnCalendar=*:0/15

[Install]
WantedBy=timers.target
```

On Windows, a Task Scheduler task, for an `interval_minutes` of 15:

```
schtasks /Create /TN "Gantry refresh" /SC MINUTE /MO 15 /TR "\"<python>\" -P -m gantry refresh --config \"<config>\""
```

A run the scheduler starts while the last one is still going is skipped
(exit 0), so a slow run is never doubled.

The lane board gets old faster than that. Its lanes turn `unknown` when their
snapshot is more than `[live] max_age_seconds` old, 120 seconds by default, so
with a run every 15 minutes most of them say `unknown` most of the time
([lane-board.md](lane-board.md#what-the-page-does-not-say)). To keep it current,
let the server draw it ([the live lane board](#the-live-lane-board)).

## The update list

`[refresh] update` is the list of commands that bring the data root up to
date. Each command is a list of words, run without a shell, so no word is
expanded or split. On Windows a `.bat` or `.cmd` program may still be run
through `cmd.exe`, which parses its words by shell rules, so name an
`.exe` there. Typically it is one pull per repository the data root
needs, the planning repository and the fires list's included:

```toml
update = [
  ["git", "-C", "<data clone>", "pull", "--ff-only"],
  ["git", "-C", "<fires clone>", "pull", "--ff-only"],
]
```

The build reads devagent's portfolio JSON (#12), so devagent's aggregator
goes last, after the pulls, and a failed aggregator run is a failed update
(the build still runs, on the document already there, and its pages show
that document's data time):

```toml
update = [
  ["git", "-C", "<data clone>", "pull", "--ff-only"],
  ["bash", "<devagent checkout>/scripts/portfolio.sh"],
]
```

Name the devagent checkout's `scripts/portfolio.sh` by its absolute path.
On Windows, where devagent's toolchain does not run, run `gantry refresh`
itself under WSL, so the aggregator step and the build read every
`devdoc_dir` the same way, as [config.md](config.md#supported-platforms)
says.
devagent's plugin cache path carries its version, so re-point the step after
each devagent update. The aggregator writes `<devagent home>/portfolio/portfolio.json`
(the home is `DA_HOME`, by default `.claude/devagent` in the home folder); the installation
config's `portfolio_json` names that file. It resolves a relative
`devdoc_dir` against the folder it runs in, the installation config's
folder, so give every `devdoc_dir` absolutely
([config.md](config.md#sites)).

- **Nothing commits to these copies on the build machine.** Then a pull can
  always fast-forward; one that cannot (`--ff-only` refuses it) is a failed
  update, and is shown as one.
- **Clone in full, with no `--depth`, and keep pulling that way.** The build
  reads each site's `WBS.md` history, and reports shallow history as no data
  ([the history rules](wbs-history.md)).
- **A bare program name is looked up only in the absolute entries of
  `PATH`**, never in the current folder or a relative `PATH` entry. A
  scheduler's `PATH` is short, so name each program by its full path when
  it is not on that `PATH`; a program that cannot be found is
  `could not start`. Name a program by a bare name or its full path, never
  a relative path such as `bin/pull`: Linux reads that from the
  installation config's folder, Windows from the job's own working folder.

## Serving the pages

`gantry serve` is a long-lived service, not a scheduled job:

```
gantry serve --config <config>
```

or, from a virtual environment, `<python> -P -m gantry serve --config <config>`.
It needs `[serve] address` and `[refresh] dir` ([the keys](config.md#keys)),
and reads the installation config and the devagent config once, at start.

- **It listens on one address.** It binds exactly `[serve] address` on
  `[serve] port`, over IPv6 for an IPv6 address and IPv4 otherwise. The
  address must be written as an IP address: the unspecified address
  (`0.0.0.0`, or `::` in any spelling), an IPv4-mapped IPv6 address
  (`::ffff:a.b.c.d`), an empty value or a host name is refused at start,
  naming `serve.address`, so it never listens on every interface. Once it
  listens it prints one line, `serving on <address> port <port>`, so a
  service manager's log shows it is ready.
- **It answers only requests addressed to it.** A request must carry exactly
  one `Host` header naming the bound address (an IPv6 address in brackets)
  or a name listed in `[serve] hostnames`, compared without regard to case
  and with any `:<port>` ignored. Any other `Host`, two of them or none gets
  421 with a short fixed body ([why](#who-can-reach-the-pages)).
- **Its checks run in this order:** `Host` (421), method (405), live
  generation (503), path (404), so a request with a foreign `Host` learns
  nothing of the server's state. Only `GET` and `HEAD` are allowed: any
  other method gets 405 with `Allow: GET, HEAD`, and `HEAD` answers as `GET`
  would, with no body.
- **It serves only the live build**, except that it can
  [draw the lane board](#the-live-lane-board). It reads `current` on each
  request and serves from the generation it names, so a swap takes effect on the
  next request with no restart. A read of `current` that names no generation is
  tried again a few times over about 100 ms, since on Windows a read that
  meets the swap can fail for a moment. With no live generation (no
  `current`, one that does not hold a generation id, or a `generations/<id>`
  that is not a folder or is a link) every request is 503 with a short
  fixed body.
- **A request's path is judged on its text alone, before any file is
  touched.** The target must start with a single `/`; its query and
  fragment are ignored, and `/` is `index.html`. Each segment is
  percent-decoded as UTF-8; an escape that does not decode, or a segment
  that is empty, `.` or `..`, or holds `/`, `\`, `:` or a control character,
  is 404. So no request can name a drive or a share. The file
  must then be a regular file inside the live generation, with links
  followed: a folder, a missing file or a link out of the generation is
  404, with no listing.
- **Every response** carries `Cache-Control: no-store`,
  `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`, the
  server's own error answers included, so a phone keeps no copy and no page
  leaks its address. `Content-Type` is Gantry's own:
  `text/html; charset=utf-8` for `.html`, `application/json` for `.json` and
  `application/octet-stream` for anything else.
- **A request with no HTTP version** gets no answer: its connection is
  closed.
- **Each connection has a read timeout of 10 seconds**: one that sends
  nothing for that long is closed, so idle connections cannot pile up. So
  is one that takes a page so slowly that the system can pass it nothing
  more for that long.
- It has no write endpoint, no login and no request log. Who may reach it
  is the private network's rule ([Who can reach the pages](#who-can-reach-the-pages)).

Ctrl+C, or SIGTERM where the system sends it, ends `gantry serve` with
exit 0; a forced end, such as ending its Windows task, ends it with the code
the scheduler sets. It ends with exit 1, after one `gantry: error:` line,
for a config error (a config with no `[serve] address` or no
`[refresh] dir` included) or an address it cannot listen on
(`cannot listen on <address> port <port>: <reason>`), and with exit 2 for a
usage error, such as a missing `--config`. Tests start the same server in
process with `start_server(config, port=0)`, which binds a free port.

### The live lane board

With `live_pages = true` in the `[serve]` table, the server draws the
[lane board](lane-board.md), `lanes.html`, when it is asked for: from the machines
and Prometheus as they are then, and from the planning data of the last build. The
config must have a `lane_plan` and at least one `[machine.<name>]` table. Without
them the key changes nothing. Every other page stays a file of the live build.
[Setting up the live lane board](#setting-up-the-live-lane-board) has the steps in
order, each with a check.

- **What it asks.** The server asks each machine that has a `url`, and the
  `[prometheus]` server if that has one, all at the same time and each for at most
  `[live] fetch_timeout_seconds`. So machines that are off delay the page by that
  time once, not once each. A machine or a `[prometheus]` table with a `file` is
  read from the file. A request cannot choose an address, and with the key off the
  server opens no connection.
- **Readers share the work.** While a page is drawn, others who ask wait for the
  same one. A drawn page is then given to everybody for 5 seconds.
- **An open page keeps itself current.** While it is visible and no text on it is
  selected, it asks its own address every 30 seconds and loads itself again when
  that answers. The scroll position stays as it was. When the server refuses or
  gives an error, the page stays as it is and asks again 30 seconds later. A
  question that gets no answer at all is given up after two minutes.
- **Keep `max_age_seconds` well over 70 seconds.** A page can be 30 seconds old,
  plus the 5 for which it is kept, plus the time that the machines took to answer.
  A snapshot can be 30 seconds old when it comes: a machine that needs more than 2
  seconds to take one answers with the one from the question before
  ([one snapshot for many readers](machine-service.md#one-snapshot-for-many-readers)).
  With a lower limit the lanes turn `unknown` between two loads. The default is 120.
- **Such a machine can be missing on the first page.** When nobody asked it for two
  minutes, it has no snapshot to give, and its line says `wrong status`. The open
  page has it after the next load, 30 seconds later.
- **A change to the config needs a restart.** The server reads the config once, at
  start. After you add, remove or rename a machine, the lane board shows the page
  of the last build until you restart the server. Any other change takes effect
  at a restart too, without a word on the page. Restart it after an update of
  Gantry as well.

A line at the top of the page says when its data was read
([the words](lane-board.md#when-a-server-draws-it)). When the page cannot be drawn,
the server sends the lane board of the last build with the reason in that line. It
does not keep such a page: the next request tries again.

| Reason | What to do |
|---|---|
| `the last build wrote no data for it` | the last build ran before the key was set: wait for the next refresh; if the line stays, the build could not write `live-data.json` (its output says why), or the server's user cannot read it |
| `the data of the last build cannot be read` | the file is damaged: wait for the next refresh; if the line stays, report the line that the server wrote to stderr |
| `the data of the last build is from another version of Gantry, and the server needs a restart` | restart the server; if the line stays, refresh with the same version of Gantry |
| `the configured machines have changed, and the server needs a restart` | restart the server; if the line stays, wait for the next refresh |
| `an error stopped the drawing` | the server's stderr has one line with the kind of error and its place in Gantry's code: report it |

**`live-data.json` is private.** With the key on, each build writes it beside the
pages. It holds what the server needs of the planning side: the lane plan, the
sites' leaves, and the whole checklist and STUCK file of every issue. The server
answers 404 for it, under any spelling and in any folder. Its format can change in
any release. Do not publish or copy a folder that was built with the key on. On a
machine that others use too, they can read the file wherever they can read the
pages: the build sets no rights of its own. After
you turn the key off, the generation before the live one still has the file until
the next refresh that swaps new pages in.

## Starting the server at boot

Run `gantry serve` from the install the refresh job uses (a clone checked
out at a release, as in [Scheduling](#scheduling)) and as the job's user,
who can read the refresh folder. It must start after a reboot with no one
logged in, and it must not start before its address is up: binding the
private address fails until the network interface has it
([First-day failures](#first-day-failures)). The systemd unit below
restarts a server that stops with exit 1; the Windows task does not, so
it waits after boot instead. On Linux, `loginctl enable-linger`, run once for that user as
in [Scheduling](#scheduling), lets its user service start at boot.

On Linux, a systemd user service (in the user unit folder, then
`systemctl --user enable --now gantry-serve.service`). `gantry-serve.service`:

```ini
[Unit]
Description=Gantry serve
StartLimitIntervalSec=0

[Service]
ExecStart="<python>" -P -m gantry serve --config "<config>"
Restart=on-failure
RestartSec=10s

[Install]
WantedBy=default.target
```

`Restart=on-failure` with `RestartSec=10s` starts it again ten seconds
after it exits 1, as it does while the address is not up yet, and
`StartLimitIntervalSec=0` keeps systemd from giving up after a few quick
failures. `systemctl --user stop gantry-serve.service` sends SIGTERM, which
ends it with exit 0.

On Windows, a Task Scheduler task that starts at boot, created from an
administrator prompt with `/RU <user>` and that user's password (`/RP`), so
it runs whether or not the user is logged on:

```
schtasks /Create /TN "Gantry serve" /SC ONSTART /DELAY 0001:00 /RU <user> /RP /TR "\"<python>\" -P -m gantry serve --config \"<config>\""
```

`/DELAY 0001:00` waits a minute after boot, for the network. Then open the
task in Task Scheduler and, under Settings, clear "Stop the task if it runs
longer than", whose default of 3 days would end the server. Task
Scheduler's "If the task fails, restart every" setting covers a task that
cannot start, not a program that ends with exit 1, so a server that exits
1 at boot stays down until the next boot or a hand start. When the task's
last run result is 1 after a reboot, the server started before its address
was up: lengthen the `/DELAY`, and start the task by hand (`schtasks /Run
/TN "Gantry serve"`).

## Who can reach the pages

- **Bind the private network's address.** Set `[serve] address` to the
  build machine's address on the private network (for example a tailnet),
  or to a loopback address when the private network's own proxy forwards
  to it.
- **List the private network's names.** If devices open the pages by a
  name, list it in `[serve] hostnames`. Any other `Host` is refused (421)
  because a browser on the private network sends requests to a private
  address for any web page it opens: a public page that re-points its own
  name at the build machine's address (DNS rebinding) could otherwise read
  the pages through the browser.
- **Behind a proxy**, list the name the proxy forwards in `Host` too, or
  every request is 421. The proxy must pass the client's `Host` through
  unchanged (or refuse other names itself): a proxy that rewrites it to the
  bound address turns this check off.
- **Limit the port to the operator's own devices** with the private
  network's access rules. On a private network shared with other people or
  their devices, restrict it to the operator's devices. No port forwarding,
  and no public route to the port.
- **Real pages are never published** on GitHub Pages or any other public
  host; this repository's Pages site carries only the demo.
- **Setup is per installation.** An installation used for paid work follows
  that organization's network and device policy, not a personal private
  network or phone.

## Setting up the live lane board

<!-- Editor note: tests/test_live_setup_doc.py reads this section. Write every config
key as `[table] key` and every command as `gantry <command>`, each in a code span: a
name outside a code span is not checked. A code span that is neither must hold words
that Gantry shows. Keep the example indented inside step 5: a test of the page's own
`[serve]` example counts the unindented ones. -->

These steps are for an installation whose pages the [refresh job](#scheduling)
already builds and the [page server](#starting-the-server-at-boot) already serves.
After them the [lane board](lane-board.md) shows what each machine's Claude sessions
are doing when you look at it.

The refresh job and the server run on one machine that does not sleep, "the server"
below. It must be able to reach every machine in the lane plan, and Prometheus if you
have it. The config must not set `as_of`: with a fixed date, a real snapshot reads as
[taken in the future](live-snapshot.md#the-status).

Do steps 1 and 2 on each machine that has a lane, step 3 in Prometheus's configuration
for each of them, and steps 4 to 7 on the server.

1. **Take one snapshot by hand.** Install Gantry on the machine, and run
   [`gantry snapshot`](live-snapshot.md#writing-one-gantry-snapshot) as the user whose
   sessions it is to report. Name the projects of the machine's lanes with
   `gantry snapshot --project`, and the machine with `gantry snapshot --machine`. The
   config and the lane plan must use exactly that name. The output is private.

   **Check:** it prints one JSON object. Its `machine` is the name you gave, and its
   `not_read` list is empty.
2. **Start the machine service.** Let [`gantry machine-serve`](machine-service.md#starting-it-at-boot)
   start at boot, with the same projects and the same machine name. Give it each name
   that the server and Prometheus use for the machine, with
   `gantry machine-serve --hostname`. Let
   [only those two reach its port](machine-service.md#who-can-reach-it).

   **Check:** it prints `serving on <address> port <port>`. From the server, ask for
   `/snapshot.json` with the name or the address that step 5 will put into
   `[machine.<name>] url`: `machine` is right and `not_read` is empty here too.
   Step 1 does not prove that, since a service can have a shorter PATH than your terminal.
   An error 421 means that the name you asked with is not among the
   `gantry machine-serve --hostname` names. Asking with the address does not show this:
   the service always takes its own address. If the first answer is an error 503, ask again
   a few seconds later. From a device that is neither the server nor Prometheus there is no
   answer.
3. **Label the machine in Prometheus.** Without a Prometheus server, skip this step, and
   leave the two label keys and `[prometheus]` out in step 5. The board then shows no
   machine's health. Otherwise let Prometheus
   [collect the service's numbers](machine-service.md#the-metrics), and put
   [one label](machine-health.md#setting-it-up) that names the machine on that target and
   on every other target that runs on the machine.

   **Check:** Prometheus's own list of targets shows each of them as up, with the label.
4. **Write the lane plan.** It is [one file](lane-plan.md) that says which lanes there are,
   on which machine, and which issues each takes in which order. Give each issue a leaf in
   WBS.md: an issue with none stays on the board without a title, is never offered as next,
   and is listed as a problem in step 6. The board knows a dependency only when it is in a
   leaf or was [recorded with devagent](lane-board.md#the-next-issue).

   **Check:** steps 1 and 2 are done on every machine that the plan names. Gantry itself
   reads the file in step 6, and lists what is wrong with it there.
5. **Add the keys to the installation config** ([every key](config.md#keys)):
   `lane_plan`, `[machine.<name>] url` for each machine, `[serve] live_pages`, and for
   Prometheus `[machine.<name>] prometheus_label`, `[machine.<name>] prometheus_value` and
   `[prometheus] url`. For one machine:

   ```toml
   lane_plan = "lane-plan.toml"

   [machine.gannet]
   url = "http://gannet.example:8377/snapshot.json"
   prometheus_label = "host"
   prometheus_value = "gannet"

   [prometheus]
   url = "https://prometheus.example:9090"

   [serve]
   live_pages = true
   ```

   Put `lane_plan` above the first table, and `[serve] live_pages` into the `[serve]` table
   that you have: TOML allows each table once. From now on every build also writes
   [a private data file](#the-live-lane-board) beside the pages, so do not publish or copy
   that folder.

   **Check:** step 6 ends with an error that names a key when it is misspelt or has a wrong
   value. It cannot see a key that you left out: without `lane_plan` there is no lane board
   in step 6, without `[serve] live_pages` the line `Live data read` is missing in step 7,
   and without `[prometheus]` no machine's line has a health there.
6. **Refresh once.** Run `gantry refresh` by hand, or wait for the scheduler. Do this before
   step 7: until a build has read the lane plan, the server has no lane board to show.

   **Check:** it prints no error and exits 0. If it says
   `skipped: a refresh is still running`, it did nothing: run it again. The index page now has
   a link `Lane board`, which opens `lanes.html`. That page has no list with the heading
   `Problems in the lane plan`: if it has one, each line of it says what is wrong. Each
   machine says `not read by a build`, and with Prometheus `health unknown` too. Both are
   right here: only the server asks the machines and Prometheus.
7. **Restart the server.** [`gantry serve`](#the-live-lane-board) reads the config once, at
   start.

   **Check:** open the lane board from one of your devices.

   - The line at the top starts with `Live data read`. Leave the page open, and the time in
     it moves on by itself.
   - Each machine says `snapshot taken` with a time, and does not go on with `read in part`.
     One that is missing at first can be there the next time the page loads. If one still
     says `wrong status` a minute later, ask from the server for exactly the address in its
     `[machine.<name>] url`. [The status](machine-service.md#what-it-answers) says why: an
     error 421 is the one of step 2, and an error 404 means that the address does not end
     in `/snapshot.json`.
   - With Prometheus, each machine's line has its health before the snapshot's words, `up`
     when all is well, and none says `health unknown`. A line with no health at all means
     that the config has no `[prometheus]` table.
   - In a session where devagent's next command has started a step of an issue in a lane,
     let Claude ask you something. The lane turns to `needs you`. A session that Gantry
     [cannot tie to an issue](live-snapshot.md#which-project-and-issue-a-session-is-in)
     changes no lane.

When a check fails, look up the words you see: a machine's reason under
[Fetching one](live-snapshot.md#fetching-one), a page that could not be drawn live under
[The live lane board](#the-live-lane-board), and the rest under
[First-day failures](#first-day-failures). A later change to the lane plan shows after the
next refresh, since the server takes the plan from the last build.

The daily page lists [the fires](daily-screen.md#fires) and [what you must do
now](daily-screen.md#the-do-list) as the last build read them, and no server draws it live. A
build asks no machine, so the list names each machine that has an address as not
confirmed. Until the page is drawn live, the lane board says which lanes need you.

## First-day failures

- **The pull's credentials must work under the scheduler**, which runs with
  no login session, no SSH agent and no desktop credential prompt. Use a
  credential the job's user can read unattended, such as a deploy key or a
  stored token, and run the job once by hand from a plain shell to check.
- **The build machine's devagent config must name planning directories that
  exist on that machine**: the clones the update list pulls, at the paths
  that config names.
- **The installation config and the devagent config must not arrive through
  the update list.** A bad push to either would stop the job before it
  records anything; keep them as files on the build machine.
- **A stale `.git/index.lock`.** A pull that is stopped (a timeout, a
  reboot) can leave `.git/index.lock` in its clone. Every later pull then
  fetches and fails, so every update fails, and `last-run.log` names
  `index.lock`. To clear it, check that no git process is running in that
  clone, delete `.git/index.lock`, and let the next run pull.
- **`gantry serve` ends with `cannot listen on <address> port <port>`**
  when it starts before the private network is up: the address does not
  exist on the machine until the interface has it. Start it after the
  private network is up. Of the [boot examples](#starting-the-server-at-boot),
  the systemd unit starts it again on failure; the Windows task does not, so
  lengthen its delay and start it by hand. The same line with another reason
  can mean another program holds the port.
- **If every request is 421**, the `Host` the devices or the proxy send is
  neither the bound address nor a name in `[serve] hostnames`: list the
  name ([Who can reach the pages](#who-can-reach-the-pages)).
- **`gantry serve` reads the installation config and the devagent config
  once, at start**: both must be readable by the server's user then, as
  they are by the job's.
- **Trust.** Whoever can write the installation config's folder,
  `[refresh] dir` or the scheduler's start-in folder can make the job run
  programs as its user: keep those folders writable only by that user.
