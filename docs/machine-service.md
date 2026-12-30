# The machine service

`gantry machine-serve` answers readers on a private network with one machine's
[live snapshot](live-snapshot.md): what
[`gantry snapshot`](live-snapshot.md#writing-one-gantry-snapshot) prints there.
It also gives a Prometheus server [counts from it](#the-metrics), with no text.
It runs on the machine where the work is, takes no installation config, and
writes no file.

```sh
gantry machine-serve --address <address> --port <port> --project <project>
```

**The snapshot is private text**, and it has no login. Read
[Who can reach it](#who-can-reach-it) before you start it.

<!-- Editor note: tests/test_docs.py's test_machine_service_* tests read this
page: its section headings, the status and flag tables, the numbers, the exit
codes, and the sentences they name. test_machine_service_doc_commands_parse
gives every `gantry machine-serve` line in a code block to the command's own
parser, with the placeholders filled in from its table: a new placeholder needs
an entry there. The test_metrics_* tests read "The metrics": its table, its
example, and the sentence on what hides no question. Reword them together. -->

## What it answers

Two paths, for `GET` and `HEAD`: `/snapshot.json`, the snapshot, and `/metrics`,
[counts from it](#the-metrics). A request must be addressed to
the service: it carries exactly one `Host` header, which names the address the
service listens on (an IPv6 address in brackets) or a `--hostname`. Case does
not count, and any `:<port>` is ignored.

The checks run in this order, and the first that fails decides:

| Status | When |
|---|---|
| 421 | `Host` is missing, doubled or names something else |
| 405 | the method is neither `GET` nor `HEAD`; the answer has `Allow: GET, HEAD` |
| 404 | the path is not exactly `/snapshot.json` or `/metrics`, with no query |
| 503 | the path is `/snapshot.json` and there is [no recent snapshot](#one-snapshot-for-many-readers); `/metrics` answers 200 then |
| 200 | the snapshot, as `application/json`, or the metrics, as `text/plain; version=0.0.4; charset=utf-8` |

Each of these refusals has a short fixed body. `HEAD` answers as `GET` would,
with no body. A request whose HTTP version is missing, malformed or not
supported, such as `HTTP/2.0`, gets no answer. One that is otherwise malformed or
too long gets the error of Python's own server, before any of these checks.

Every answer carries `Cache-Control: no-store`,
`X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`.

**A request changes nothing.** The command line alone decides which projects
are reported and whether text is left out. The body of a request is not read,
no address writes anything, and no request is logged. When something fails, one
line on standard error gives the kind of the failure, and nothing from a
snapshot.

The snapshot's `taken_at` is always its true time, so a reader can tell how old
it is.

## The flags

| Flag | Meaning |
|---|---|
| `--address <address>` | the one IP address to listen on; required. A host name, the unspecified address (`0.0.0.0`, or `::` in any spelling) and an IPv4-mapped IPv6 address are refused, so it never listens on every interface |
| `--port <port>` | the port, from 1 to 65535; required |
| `--hostname <hostname>` | a name that readers use for this machine in place of the address; repeat it for more. Without one, only the address is accepted in `Host` |
| `--project <project>` | a project in devagent's config; required, and repeated for more than one |
| `--machine <machine>` | the machine's name. It must equal the reader's `[machine.<name>]` table, or the reader refuses the snapshot. The default is the host name up to its first dot |
| `--no-text` | leave out what sessions said, and set `text_left_out`. Session names, what a session waits for and STUCK texts stay |

The last three are `gantry snapshot`'s own. In the reader's
`[machine.<name>]` table, `url` is `http://<hostname>:<port>/snapshot.json`.
When the host in that `url` is a name, it must be one of the `--hostname`s, or
every request is 421.

## One snapshot for many readers

Taking a snapshot starts `claude agents --json` and reads devagent's records, so
the service takes one only when a reader asks, one at a time, and keeps the last
one in memory.

- A kept snapshot is the answer at once while it is at most 5 seconds old for
  `/snapshot.json`, or 30 seconds for `/metrics`. Both paths share it.
- Otherwise a new one is taken, or the one being taken is joined: ten readers at
  the same moment cost one snapshot. A reader waits 2 seconds at most, and then
  gets the newest there is, when that is less than two minutes old.
- With none that recent, `/snapshot.json` answers 503, and `/metrics` gives
  `gantry_snapshot_ok 0` and nothing else. The snapshot goes on being taken,
  so a later request can have it. Taking one can need more than 2 seconds, so
  the first request may get 503. Where it does, a reader that asks less often
  than every two minutes gets 503 each time, unless it asks again a few seconds
  later.
- A snapshot gets 10 seconds, as with `gantry snapshot`'s default time limit.
  With a `claude` that hangs it still ends, and `not_read` says what is missing.

## The metrics

`/metrics` gives counts in Prometheus's text format. No label or value holds a
session name, an issue, a site, a path or a message: the one label is the
session's state. Every metric is a gauge.

| Metric | Value | Left out when |
|---|---|---|
| `gantry_snapshot_ok` | 1 when there is a snapshot less than two minutes old whose session list was read, otherwise 0 | never |
| `gantry_snapshot_taken_timestamp_seconds` | when the snapshot was taken, in seconds since the Unix epoch | there is no such snapshot |
| `gantry_snapshot_duration_seconds` | how long taking it took | there is no such snapshot |
| `gantry_snapshot_unread_parts` | the number of entries in the snapshot's `not_read` list | there is no such snapshot |
| `gantry_sessions{state="<state>"}` | the sessions in each [state](live-snapshot.md#sessions), 0 included | there is no such snapshot, or its session list was not read, or was read only in part |
| `gantry_held_questions` | the issues, in the projects the service was told to report, whose STUCK file is a question | there is no such snapshot, or the count is 0 and an unread part could hide a question |

**What the snapshot names as not read is never given as 0.**

- Only `stopped_before` and `dependencies` hide no question. With any other part
  in `not_read`, a count of 0 questions is left out, and a count above 0 is given
  and can be too low.
- One thing is not named: a folder in a planning folder that is a link or cannot
  be opened, has [a name unlike an issue's](live-snapshot.md#the-issues-and-a-pair-that-changes),
  and is neither an active or parked issue nor tied to a listed session. A
  question in such a folder is not counted, and the count can then be 0.
- `gantry_snapshot_ok` is about the session list alone. It is 1 also when
  devagent's records or the transcripts could not be read:
  `gantry_snapshot_unread_parts` is above 0 then.
- With transcripts unread, a session whose state only its transcript tells
  counts as `unknown`, so the other states can be too low.
- One entry of `not_read` is not one issue or one file: an issue folder can make
  two entries, and any number of transcripts makes one.
- Sessions of projects the service was not told to report count too, by their
  state alone.
- A question that has an answer counts until devagent moves its file.

In Prometheus's configuration:

```yaml
scrape_configs:
  - job_name: gantry
    scrape_interval: 20s
    static_configs:
      - targets: ["<hostname>:<port>"]
```

- Prometheus sends the name in `targets` as `Host`. Give the service that name
  with `--hostname`, without the port, or every scrape is 421 and the target
  counts as down. An address in `targets` needs no `--hostname`.
- At 20 seconds, about every second scrape takes a new snapshot, which starts
  `claude`. At 30 seconds or more nearly every scrape does. Keep the interval well
  under two minutes: where a snapshot needs more than 2 seconds, a scrape gives the
  one before it, which must not be too old by then.
- The first scrape after a start can give `gantry_snapshot_ok 0`.
- `gantry_snapshot_ok` can be 1 for a snapshot up to two minutes old. So an alert
  should look at `gantry_snapshot_taken_timestamp_seconds` too, which is missing
  when there is no snapshot.
- When the installation uses [machine health](machine-health.md#setting-it-up),
  give this target the machine's label, as every target on it. It answers while
  the service runs, so a machine whose exporter alone has stopped is then
  `unknown`, not `down`.

## Who can reach it

**It has no login.** Whoever can reach the port, other users of the same machine
included, reads what sessions said, session names, checklists and STUCK files.
`--no-text` leaves out only what sessions said.

- **Run it only on a private network that encrypts traffic**, such as a tailnet:
  the service speaks plain HTTP. Give `--address` the machine's address there.
- **Let only the reading server and the Prometheus server reach the port**, with
  the private network's access rules. No port forwarding, and no public route to
  the port.
- **The Prometheus server can then read `/snapshot.json` too**: both paths are on
  one port, with no login. `/metrics` keeps the text out of what Prometheus
  collects, not away from that server. Without a Prometheus server, let only the
  other one reach the port.
- **List the names readers use** with `--hostname`. Any other `Host` is refused
  because a web page that a browser on the private network opens could otherwise
  point its own name at this address (DNS rebinding) and read the snapshot.
- **On a machine shared with other people**, the network's rules do not hold
  its own users back. Do not run it where they must not read this.

The reading server is the one that serves the installation's pages: `gantry serve`
fetches the snapshot for
[the live lane board](refresh-and-serve.md#the-live-lane-board)
([Fetching one](live-snapshot.md#fetching-one) says what it asks).

## Starting it at boot

Run it as the user whose sessions it reports: it finds devagent's folder and
Claude Code's in that user's home folder. It must start after a reboot with no
one logged in, and only when its address is up.

Install Gantry on that machine from a clone checked out at a release tag, into
a virtual environment of its own, as [Scheduling](refresh-and-serve.md#scheduling)
shows. `<python>` below is that environment's Python, by its full path.

A service's `PATH` is often shorter than a terminal's. When the snapshot's
`not_read` says `claude was not found on PATH`, that is why. `<PATH>` below is
the folder of `claude` and the system's own program folders. A service does not
read a shell profile either: when yours sets `DA_HOME` or `CLAUDE_CONFIG_DIR`,
set it for the service too, such as with a further `Environment=` line.
Otherwise it looks in the home folder, and the snapshot lacks what is not there.

On Linux, a systemd user service (in the user unit folder, then
`systemctl --user enable --now gantry-machine-serve.service`), with
`loginctl enable-linger` run once for that user, so that it starts at boot.
`gantry-machine-serve.service`:

```ini
[Unit]
Description=Gantry machine-serve
StartLimitIntervalSec=0

[Service]
Environment="PATH=<PATH>"
ExecStart="<python>" -P -m gantry machine-serve --address <address> --port <port> --hostname <hostname> --machine <machine> --project <project>
Restart=on-failure
RestartSec=10s

[Install]
WantedBy=default.target
```

`Restart=on-failure` with `RestartSec=10s` starts it again ten seconds after it
fails, as it does while the address is not up yet, and
`StartLimitIntervalSec=0` keeps systemd from giving up. A mistake in the command
line is tried again in the same way: `systemctl --user status
gantry-machine-serve.service` shows the message.

On Windows, a Task Scheduler task that starts at boot, created from an
administrator prompt with `/RU <user>` and that user's password (`/RP`), so it
runs whether or not the user is logged on:

```
schtasks /Create /TN "Gantry machine-serve" /SC ONSTART /DELAY 0001:00 /RU <user> /RP /TR "\"<python>\" -P -m gantry machine-serve --address <address> --port <port> --hostname <hostname> --machine <machine> --project <project>"
```

- `schtasks` takes about 260 characters after `/TR`. Enter a longer command in
  Task Scheduler itself, under Actions.
- `/DELAY 0001:00` waits a minute after boot, for the network. A service that
  ends with exit 1 at boot stays down until the next boot or a hand start:
  lengthen the delay then, and start the task by hand.
- In the task's Settings, clear "Stop the task if it runs longer than", whose
  default of 3 days would end the service.
- The task has the `PATH` of the system and of its user. Add the folder of
  `claude` to the user's `PATH` when it is missing there.

## Stopping it

Ctrl+C, or SIGTERM where the system sends it, ends the service. It first stops
the snapshot being taken, a hung `claude` and the processes it started included,
and waits 5 seconds at most for that. `systemctl --user stop
gantry-machine-serve.service` sends SIGTERM.

Task Scheduler ends the task by force. Windows then ends `claude` and the
processes it started too. What a stop cannot reach is under
[Limits](live-snapshot.md#limits) on the snapshot's page.

A new version of Gantry, or a changed project list, needs a restart.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | it was stopped, by Ctrl+C or SIGTERM, once it listened |
| 1 | it cannot listen on the address and port. One line on standard error says `cannot listen on <address> port <port>: <reason>` |
| 2 | a usage error, such as an address that is refused or a project that is not in devagent's config |
| 130 | Ctrl+C before it listened |

Once it listens it prints one line, `serving on <address> port <port>`. A forced
end gives the code the system sets.

## Limits

- A read from a drive that does not answer blocks every later snapshot until it
  ends or the service is restarted. Readers get the last snapshot until it is
  two minutes old, and then 503, or `gantry_snapshot_ok 0` from `/metrics`. A
  start waits for such a drive too, before the service listens.
- It serves 32 connections at a time, and closes one more without an answer.
  Nothing limits how many of them one client holds, so a client that can reach
  the port can keep the reading server and the Prometheus server out.
- Each connection lasts 10 seconds in all, from the moment the service takes it up
  to the last byte of the answer. An answer that takes longer is cut off.
- A snapshot larger than 8 MB is served, and its reader refuses it: name fewer
  projects then.
- When a project leaves devagent's config while the service runs, no new
  snapshot can be taken. Readers get 503, or `gantry_snapshot_ok 0` from
  `/metrics`, once the last one is two minutes old, and standard error names
  `UnknownProject`.
- A process that `claude` leaves in a session of its own, holding `claude`'s
  output open, costs the service one thread and one open file for each snapshot,
  until that process ends.
- When standard error is a pipe that nobody reads, and it is full, the service
  can stay alive after a stop, with its port closed. End it by force then.
- When the `serving on` line cannot be printed, such as to a full disk, the
  service ends with Python's own error text and exit code 120.
- Every [limit of the snapshot itself](live-snapshot.md#limits) holds here too.
