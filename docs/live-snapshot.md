# Live snapshot

A **live snapshot** is one machine described at one moment: its Claude
sessions, what each is working on, and devagent's records of the issues in
work there. It is one JSON object in the format on this page, version 1.
Gantry defines the format, and `gantry/live_snapshot.py` reads it.

It also says [which copy of an issue counts](#which-copy-of-an-issue-counts): a
machine's, or the planning repository's.

This page is the contract for whatever writes a snapshot.
[`gantry snapshot`](#writing-one-gantry-snapshot) writes one,
[`gantry machine-serve`](machine-service.md) answers readers on a private network
with one, and
`gantry build` reads one for each configured machine when the config names a lane
plan, and shows it on the [lane board](lane-board.md#the-page).

**A snapshot holds private text**, what sessions said included. Keep it out of
public places, and never commit one. `tools/commit_check.py` refuses a snapshot
outside `samples/` ([commit-check.md](commit-check.md#rules)). The two in
[`samples/live/`](../samples/README.md) are made up, as is every name below.

```json
{
  "snapshot_version": 1,
  "machine": "gannet",
  "taken_at": "2026-01-19T23:59:20Z",
  "utc_offset_minutes": -300,
  "projects": ["harbor", "quarry"],
  "text_left_out": false,
  "sessions": [
    {
      "state": "needs_operator",
      "id": "s-1",
      "name": "harbor crane",
      "waiting_for": "permission prompt",
      "since": "2026-01-19T23:41:00Z",
      "job_started": null,
      "site": "harbor",
      "issue": "Issue-6",
      "last_activity": "2026-01-19T23:41:00Z",
      "last_said": "Shall I set up the second crane first?",
      "stopped_before": {"step": 9, "name": "implement"}
    },
    {"state": "idle"}
  ],
  "issues": [
    {"site": "harbor", "issue": "Issue-6", "checklist": "- [x]  0. pull\n", "stuck": null}
  ],
  "dependencies": [
    {"site": "harbor", "issue": "Issue-7", "depends_on": ["Issue-6", "quarry:Issue-3"]}
  ],
  "not_read": [
    {"part": "checklist", "site": "quarry", "issue": "Issue-5", "reason": "changed while it was read"}
  ]
}
```

## The document

Every key is required. An empty list is how a machine says "none", so a part
that is missing can never read as empty.

| Key | Type | Meaning |
|---|---|---|
| `snapshot_version` | integer | the format's version, `1` |
| `machine` | name | the machine, as its `[machine.<name>]` table in the installation config names it |
| `taken_at` | time | when the snapshot was taken |
| `utc_offset_minutes` | integer from -1439 to 1439 | the machine's offset from UTC when it was taken, `-300` for UTC-5; devagent's checklist times carry no offset, and an age needs one |
| `projects` | list of names | the projects the snapshot covers, each once |
| `text_left_out` | boolean | whether what sessions said was left out on purpose; when `true`, no session has a `last_said` |
| `sessions` | list of [sessions](#sessions) | every Claude session on the machine |
| `issues` | list of [issues](#issues) | each devagent issue that is active, parked, stuck or tied to a listed session, once |
| `dependencies` | list of [dependencies](#dependencies) | every dependency recorded with `/devagent:depends` in a covered project, whatever the state of the issue |
| `not_read` | list of [parts](#not_read) | each part the machine could not read |

- A **name** is a non-empty string. A project's name is its site's name in
  Gantry.
- A **time** is UTC, written `YYYY-MM-DDTHH:MM:SSZ` and in no other form.
- A key this page does not name is ignored, in every object.

## `sessions`

Only `state` is required. Any other key may be absent or `null`, and both mean
"not known". A session of a project that is not covered has a state and
nothing else.

| Key | Type | Meaning |
|---|---|---|
| `state` | one of the [states](#states) | what the session is doing |
| `id` | string | the session's id |
| `name` | string | the session's name |
| `waiting_for` | string | what it waits for, when `claude` says so |
| `since` | time | when it entered this state |
| `job_started` | time | when its background job started |
| `site` | name | the project it works in |
| `issue` | name | the issue it works on; it needs a `site`, since an id is unique only within one |
| `last_activity` | time | when it last did something |
| `last_said` | string | the last thing it said |
| `stopped_before` | [object](#stopped_before) | the step before which its devagent chain stopped at a phase break |

### `stopped_before`

Both keys are required.

| Key | Type | Meaning |
|---|---|---|
| `step` | integer from 1 to 99 | the step's number in the checklist |
| `name` | string | the step's name |

### States

| State | Meaning |
|---|---|
| `working` | it is busy |
| `needs_operator` | it waits for the operator |
| `waiting_on_job` | it waits for its own background job |
| `idle` | it does nothing and waits for nothing |
| `unknown` | the machine cannot tell |

## `issues`

Every key is required. The two texts are exactly as on disk, read together, so
one never belongs to another moment than the other.

| Key | Type | Meaning |
|---|---|---|
| `site` | name | the project |
| `issue` | name | the issue's id, such as `Issue-6` |
| `checklist` | string, or `null` when there is no such file | the text of `checklist.md` |
| `stuck` | string, or `null` when there is no such file | the text of the `STUCK` file |

## `dependencies`

Every key is required. An issue comes at most once.

| Key | Type | Meaning |
|---|---|---|
| `site` | name | the project of the issue that waits |
| `issue` | name | the issue that waits |
| `depends_on` | list of names | what it waits for: `<issue>` in the same project, or `<project>:<issue>`, whose project need not be covered |

## `not_read`

| Key | Type | Meaning |
|---|---|---|
| `part` | name | one of the parts below |
| `site` | name | the project, where the part has one |
| `issue` | name | the issue, where the part has one |
| `reason` | string | why it could not be read |

### Parts

| Part | Also needs | What was not read |
|---|---|---|
| `sessions` | nothing | the list of sessions |
| `state` | `site` | the project's devagent state |
| `dependencies` | `site` | the project's recorded dependencies |
| `checklist` | `site` and `issue` | the issue's `checklist.md` |
| `stuck` | `site` and `issue` | the issue's `STUCK` file |
| `stopped_before` | `site` | the step a session stopped before, which does not have the known form; `issue` is there when it is known |
| `transcripts` | nothing | the transcripts of one session or more |

An issue whose `checklist` or `stuck` part was not read is not in `issues`: it
is **unknown**, not free of STUCK. A part with another name is kept as it is.
It still says that something was not read.

## Writing one: gantry snapshot

Run it on the machine to describe. It prints one snapshot on standard output:

```sh
gantry snapshot --project harbor --project quarry
gantry snapshot --project harbor --machine gannet --timeout 30 > gannet.json
```

| Flag | Meaning |
|---|---|
| `--project <name>` | a project in devagent's config; required, and repeated for more than one |
| `--machine <name>` | the machine's name. It must equal the reader's `[machine.<name>]` table, or the reader refuses the snapshot. The default is the host name up to its first dot |
| `--timeout <seconds>` | the time limit, a whole number from 1 to 600, 10 by default |
| `--no-text` | leave out what sessions said, and set `text_left_out`. Session names, what a session waits for and STUCK texts stay |

**The output is private text**: session names, what a session waits for, the
end of what it last said, and whole checklists and STUCK files. With
`--no-text` it is still private. Keep it out of public places: a public
repository, a CI log, a chat.

### What it reads and starts

Only `gantry snapshot` and `gantry machine-serve` read without an installation
config. They find devagent's folder and Claude Code's through the environment
or the home folder, and read devagent's config, the state files and planning
folders of the projects they are given, the session list that
`claude agents --json` prints, and a part of the transcript of each session in
that list. No other command finds either folder by itself, reads devagent's
state files or a transcript, or starts `claude`; the others read only what an
installation config names.

- They open the transcript of every listed session, whatever its project, since
  that is where the issue it works on is found. Of a session they find to be in
  a project that is not named, they give the state alone.
  [What a transcript tells](#what-a-transcript-tells) says how much of it is
  read.
- devagent's folder is `DA_HOME` when that is not empty, else
  `.claude/devagent` in the home folder. [The formats](devagent-formats.md#config-state-and-dependencies)
  of what is read there are devagent's own.
- `claude agents --json` is the one program they start, in the home folder and
  found on `PATH`. A relative entry in `PATH` is passed over. A command run over
  ssh often has a shorter `PATH` than a terminal, and the snapshot then says
  `claude was not found on PATH`.
- Gantry itself changes nothing, and follows no link in a planning folder.
  `claude` may write files of its own, as any run of it does.
- Of a project that is not named it prints nothing, but for a session's state,
  and the project's name and the issue's number when a named project's recorded
  dependency holds them. [Limits](#limits) states the cases where a session of
  such a project is taken for a named one's. A name that is not in devagent's
  config is an error, which does not list the names that are.

### Which project and issue a session is in

A session is in the project whose folder holds the folder it runs in: the
source folder, the planning folder, or the worktree of an issue. Links are
followed first, and the deepest such folder decides. When that is a folder of a
project that is not named, or of two projects at once, the session has a state
and nothing else, unless its transcript names an issue of a named project.

A session that runs in the very folder that devagent recorded as the worktree
of exactly one issue works on that issue. For any other session, the
transcript decides: the last step that devagent's `next` handed to it names a
project and an issue, wherever the session runs.

When the last such step is of a project that is not named, the session has a
state and nothing else, even in a named project's folder or in the worktree of
its issue. When only the start of a large transcript names an issue, it may be
an old one, so it does not take a session out of a folder of a project that is
not named.

With no such step in the part that was read, the session is in the project of
its folder and has no issue, even while one is active: devagent does not say
which session works on it, and the command does not guess.

| What `claude` lists | State |
|---|---|
| `status` is `waiting`, or `state` is `blocked` | `needs_operator` |
| `status` is `busy`, or `state` is `working` | `working` |
| anything else, an idle session included | [the transcript](#what-a-transcript-tells) decides |

The first row that fits decides, so what `claude` reports wins over the
transcript.

### What a transcript tells

For a session that `claude` calls neither waiting nor busy, the first row that
fits decides:

| What the transcript says | State |
|---|---|
| the session's last message asks, and the operator has not spoken since | `needs_operator` |
| a background job has not ended, and was last heard of within three hours | `waiting_on_job` |
| its devagent chain stopped at a phase break, and `claude` says it is at rest | `idle` |
| a background job has not ended, and was last heard of longer ago | `unknown` |
| `claude` says it is at rest, the operator's last message was read, and the session's answer ended with a message | `idle` |
| anything else | `unknown` |

`claude` says that a session is at rest when its `status` is `idle`, or its
`state` is `done`, `failed` or `stopped`. A question, a phase break or a
running job counts wherever the operator's last message is. Only the fifth row
needs that message. There, a last line that does not parse, such as one still
being written, gives `unknown`. So does an answer that broke off: a tool call,
its result or an API error follows the session's last message. An answer that
the operator interrupted is over.

**A message asks** when a line of its last paragraph has a question mark at
the end of a word. Code does not count. In these examples `\n` is a line end:

| The message ends with | Asks |
|---|---|
| `Shall I go on?` | yes |
| `Shall I go on? I can also wait.` | yes |
| `Is that right (the second beam)?` | yes |
| `Pick one:\n- the first beam?\n- the second beam.` | yes |
| `Shall I go on?\n\nThe beam is up.` | no |
| `Which beam?\n\n- the first\n- the second` | no |
| `See /list?page=2 for the beams.` | no |
| `Tell me which beam to lift.` | no |

**The operator's words** are what the operator typed, at once or while the
session was busy, and the answer picked for a question the session asked. A
subagent's lines are neither the operator's nor the session's. The lines that
Claude Code writes in the user's name, such as news of a background job or the
summary after a compaction, are not the operator's. Nor is a text that Claude
Code writes in the session's name the session's message, but a call that the
session makes from inside the REPL tool is the session's own.

**A phase break** counts until the operator speaks or the session runs
another devagent step. In a session that `claude` calls busy it does not count
either. `stopped_before` gives the step's number and name and nothing else of
the line, and no command: a transcript holds text from files and web pages.

**The other keys.** `since` is the time of the session's last message, and is
left out when the state is `unknown` or came from `claude`. `job_started` is
the earliest known start among the jobs heard of within three hours.
`last_said` is the last 2,000 characters of the session's last message,
whatever its state. No time is later than `taken_at`.

**What is read.** A session's transcript is the file named after its id in one
of the subfolders of Claude Code's `projects` folder. That folder is in
`CLAUDE_CONFIG_DIR` when it is not empty, else in `.claude` in the home folder.
Gantry reads the first 1 MB and the last 8 MB of the file, or the whole file
when it is no larger than 8 MB. The first part is asked only for the issue, and
only when the last part names none. A last line larger than the last part is
not read, so its session is `unknown`. Links are not followed. A transcript that
could not be read leaves an entry in `not_read`, and so does one that is not
found while it may be in a linked subfolder, or whose session `claude` lists
without a whole id. A session with no transcript yet leaves none.

The format is Claude Code's own and no promised interface. One module,
`gantry/claude_transcripts.py`, knows it, and skips a line it does not
understand. When what it needs is missing, the state is `unknown`, never
`idle`. The transcripts in Gantry's tests are made up, after shapes measured in
Claude Code 2.1.211 to 2.1.358.

### The issues, and a pair that changes

`issues` holds each named project's active and parked issues, every issue whose
folder has a STUCK file, and every issue that a listed session is tied to. An
issue with no folder has two `null` texts. A folder that is a link or cannot be
opened may hide a STUCK file, so it is in `not_read` when its name looks like an
issue's: it starts with `Issue-`, or ends in a hyphen and a number.

Where the folders of a named project and an unnamed one overlap, the unnamed
one stays private. A planning folder that both use is not searched for STUCK
files, since nobody can tell whose one is. The project's `state` is then in
`not_read` with `its folder is another project's too`, and only the issues that
its own state or a session's transcript names are read. A folder of the unnamed
project inside the planning folder is not taken for an issue. When both
projects are named, an issue that is stuck in a planning folder they share is
listed under each.

`checklist.md` and `STUCK` are read twice, and the pair counts only when both
readings are the same. When they differ, the pair is read again, up to three
times. When it still changes, neither text is given, and both parts are in
`not_read` with `changed while it was read`. A file over 1 MB is not read.

### Time and exit codes

The time limit covers the whole run. `claude` gets at most 70% of it, and when
it has not ended by then it is stopped, with every process it started.
Transcripts are read one after another until 85% of it has passed, and the
issues get the rest. What is not read in time, transcripts or an issue, is in
`not_read`, with `the time limit was reached`.

- Exit 0: a snapshot was printed. That includes one with parts in `not_read`:
  with `claude` missing, failing or hanging, the rest is still there.
- Exit 1: the snapshot could not be written, such as to a full disk or to a
  pipe whose reader has ended. One line on standard error says why, and what
  is on standard output is not whole.
- Exit 2: a usage error, such as a project that is not in devagent's config.
  Nothing is on standard output.
- Exit 130: Ctrl+C. `claude` is stopped first. What is on standard output, if
  the writing had begun, is not whole.

Whole runs took from under one second to more than two on the one machine
measured. A limit of one or two seconds may therefore leave too little time for
`claude`.

### Limits

- On Linux, a process that `claude` started in a session of its own is not
  stopped. On Windows, neither is one started in the moment before `claude` is
  tied to its job object.
- When Gantry itself is ended by force, what happens to a hung `claude` depends
  on the system. On Windows, `claude` and the processes it started end too. On
  Linux Gantry does not stop them, neither after a SIGKILL nor after any other
  signal but Ctrl+C, such as the SIGTERM that `timeout` sends: use `--timeout`
  instead. When Gantry runs as a systemd unit, systemd itself ends them with the
  unit, unless the unit sets `KillMode=process` or `KillMode=none`.
  [`gantry machine-serve`](machine-service.md#stopping-it), unlike
  `gantry snapshot`, stops `claude` on SIGTERM itself.
- A snapshot larger than 8 MB is printed, with a warning on standard error,
  but the reader refuses it. Large checklists and STUCK files in many issues
  at once can make one: name fewer projects then.
- A folder on a drive that does not answer can hold the command past its time
  limit, since the system gives no way to end such a read.
- A session is placed by its folder. When a project's folder in devagent's
  config cannot be used, the project's `state` is in `not_read`, and its
  sessions may have a state only.
- An unnamed project's folders are known from devagent's config alone. When
  one of its worktrees lies inside a named project's folder and outside its
  `worktree_root`, or a folder of its in the config cannot be used, a session
  there counts as the named project's, and is printed with its name.
- An issue is known only from devagent's own `next` run, not from a step command
  typed by hand. A session whose last such run was for a named project, and
  that a typed command then put to work on an unnamed one, is printed as the
  named project's, with its name and what it said for the other.
- A background session that has ended is not in `claude`'s list, so it is not
  in the snapshot either, even when its last message asks.
- Of a transcript over 9 MB, a part in the middle is not read. When a session
  went on to another project's issue there, it is placed by the issue that the
  start names, which may be an old one, or by its folder. A session that now
  works on an unnamed project's issue can then be printed as a named one's,
  with its name and what it said for the other project.
- The other way round, when only the start names an issue, and one of an
  unnamed project, the session has a state and nothing else, even in the
  worktree of a named project's issue that it works on now.
- A job that started in the part that was not read is missed when the
  operator's last message was read, and the session may then read as `idle`.
- A job that ended with its session's process, and reported no end, reads as
  running for up to three hours.
- A session with a timer of its own, or whose last message is a request with
  no question mark, reads as `idle`. So does one whose question has a list of
  options after it, as a paragraph of its own, or whose later message no longer
  asks. So does one whose question comes after a code block that was opened in
  a quote or a list item and never closed.
- A line in devagent's form that a command prints in the same run as `next.sh`
  is taken for devagent's.
- A session whose transcript was not read is placed by its folder alone. One
  that works on an unnamed project's issue in a named project's folder is then
  printed with its name.
- macOS is not tested. There it needs Python 3.13 or later to stop `claude`
  safely, and with an older one it does not start it.
- Whether `claude agents --json` may leave a background service of Claude
  Code's running is not documented. It started none when that was measured.

## The configured machines

The installation config names each machine in a `[machine.<name>]` table, which
has a `file`, the path of that machine's snapshot, or a `url`, the address that
its service gives it at ([the keys](config.md#keys)). `[live] max_age_seconds`
says how old a snapshot may be, two minutes by default.

The file is read only through the run's
[roots](config.md#where-a-build-may-read-and-write). Every configured machine is
in the result, in the config's order, and one that cannot be read never hides
another. A file that does not exist is a `missing` snapshot. One that is there
but cannot be opened, is a folder, or is a link that leads out of the roots is
`unreadable`.

An address is one that a build does not read: `gantry build` opens no
connection, and reports the machine as `missing`, with the reason
`not read by a build`.

## Fetching one

This section is for whoever serves a snapshot at an address, as
[`gantry machine-serve`](machine-service.md) does. `gantry serve` fetches it for
[the live lane board](refresh-and-serve.md#the-live-lane-board), and no other
command does.

All machines are asked at the same time, each with one time limit from the
lookup of its name to the last byte: `[live] fetch_timeout_seconds`, three
seconds by default. It must be more than the two seconds that a machine's
service may wait before it answers. A machine that is off neither delays nor
hides the others.

The request is a `GET` of the address as the config gives it. The answer must
have the status 200, no compression and a body of at most 8 MB, and must come
from the address itself: a redirect is not followed, and the proxy settings of
the environment are not used. Over `https` the certificate and its host name
are checked against the system's trust store, which is read once while Gantry
runs. There is no setting that skips the check. The body is then read like a
file, with the same [statuses](#the-status).

A machine that gives no such answer is `missing`, with one of these reasons:

| Reason | When |
|---|---|
| `no answer` | the time ran out, the name was not found, the machine cannot be reached, the connection broke, or the answer is empty, ends early or is not HTTP |
| `refused` | the machine refused the connection, or Gantry refused the answer: its certificate failed the check or could not be checked, or it is a redirect or compressed |
| `wrong status` | the status is neither 200 nor a redirect |
| `too large` | the body, or the answer as a whole, is over the limit |

- Windows takes about two seconds to report a refused connection. With a short
  time limit, or a name with more than one address, such a machine can read as
  `no answer`.
- The addresses of a name are tried in turn, and each but the last gets at most
  a quarter of the time limit to connect. A name with several addresses may need
  a longer limit, or its address written out in the config.
- The system's own resolver looks the name up, and that cannot be stopped. A
  lookup that hangs is left behind, and later fetches wait for that one rather
  than start another.

The last snapshot read from each machine is kept in memory, with its own time,
until Gantry stops. It is never shown as current.

## The status

Each machine has one status. Every status but `read` has a reason, which never
quotes the snapshot's text.

| Status | When | Has content |
|---|---|---|
| `read` | the snapshot is whole and recent | yes |
| `old` | it was taken longer before the reference time than the limit | yes |
| `unreadable` | it breaks a rule the reader checks (below) | no |
| `unknown_version` | its `snapshot_version` is an integer other than `1` | no |
| `missing` | there is no snapshot: the file does not exist, or the address [could not be fetched](#fetching-one) or is one that a build does not read | no |

JSON is read strictly. A snapshot is unreadable when it is larger than 8 MB
(8,388,608 bytes), is not UTF-8, starts with a byte-order mark, nests deeper
than 100, uses a key twice in one object, holds `NaN` or `Infinity`, or has a
value of another type than this page gives.

So is one that says two things about one issue: an issue twice in `issues` or
in `dependencies`, a project twice in `projects`, or an issue in `issues` whose
`checklist` or `stuck` is named in `not_read`.

So is one that holds what it says it leaves out: a session, an issue or a
dependency whose `site` is not in `projects`, or a session with a `last_said`
when `text_left_out` is `true`. A `not_read` entry may name a project that is
not in `projects`, since a project that could not be read may not be covered.

These rules are the writer's to keep, and the reader does not check them:

- A session of a project that is not covered has no key but `state`. The reader
  refuses its `site`, but cannot tell that a name or a text came from there.
- `sessions`, `issues` and `dependencies` are complete, or `not_read` names what
  is missing. A session's issue that is in neither `issues` nor `not_read` is
  **unknown**, not free of STUCK.
- A `reason` in `not_read` holds nothing that the snapshot says it leaves out.
- The two texts of an issue were read together, and are exactly as on disk.

The age is the time from `taken_at` to a **reference time**: the build's, or,
for a page the server draws, the time of the request. A snapshot exactly as
old as `[live] max_age_seconds` is still `read`. One taken after the reference
time by more than that same limit is unreadable, and its reason names the
clock, since one of the two clocks is wrong. A smaller lead is not a fault. An
installation that pins `as_of` measures from that date, so a real snapshot
then reads as taken in the future.

A snapshot whose `machine` is not the name of the table it was read for is
unreadable. The two must match exactly.

## Sites this installation does not have

A machine may report a project that is not a site of this installation:

- A session of such a site keeps only its `state`.
- An issue of such a site is dropped.
- The result counts both, so a page can say how many there were.
- `projects`, `dependencies` and `not_read` come back as written. They hold
  names, ids and reasons, and whoever uses them looks up its own sites.

A session with no `site` is kept whole.

## Which copy of an issue counts

An issue's checklist and STUCK file exist twice: on the machine where the work
runs, and in the planning repository as of the last push. The planning copy can
show an old step and miss a question that was just held. An old snapshot can
show less than the planning copy already has. `prefer_records` in
`gantry/live_records.py` picks one copy for each issue, and says where it came
from. Only the lane board uses it: every other page a build writes reads the
planning copy alone. `decide_lanes` ([lane-board.md](lane-board.md)) takes its
result.
`gantry/lane_board.py` calls both, once in each build that has a lane plan.

### The rules

- The two files are one unit. They come from one copy, and are never mixed from
  two sources.
- The [log](devagent-formats.md#the-log) says which copy is newer. devagent only
  adds to it, so a log that holds every entry of the other, in order, and more,
  is the newer one. File times are never compared, since copying and pulling
  change them.
- With equal logs, a machine's copy wins over the planning copy. If that machine
  has no STUCK file, the issue is not stuck, whatever the planning copy holds.
- When neither log holds the other, the copies have **parted**, and the result
  names the conflict. If their last entries are more than a day apart, the later
  one wins, compared as written. Closer than that, two time zones could decide
  it, so the copy with a STUCK file wins; if both or neither have one, the one
  with the later last entry does. An entry with no time is passed over, and a
  log with no time at all is never the one that is a day older.
- The same rules choose between two machines. With equal logs, the copy with a
  STUCK file wins, and it is no conflict.
- With three copies or more, one that another is newer than is left out first,
  and the rest are compared by the same rules. The order of the machines in the
  config changes nothing.
- When all of that leaves a tie, such as two parted logs that end in the same
  minute, a machine's copy wins over the planning copy, then a current one over
  a past one, then the one from the later snapshot, then the machine whose name
  sorts first.
- A copy whose checklist or STUCK file was not read is not used. If only the
  planning copy is left, it is used for both files.
- A checklist of more than 262,144 characters counts as not read, in every
  copy: comparing two very long logs can take many seconds. The limit is for one
  checklist. A snapshot with many that are just under it can still hold up the
  lane board for several seconds.
- An old snapshot is compared like any other. So is the last one read from a
  machine that gives none now. What comes from either is **past**, with its time.
- An issue that no machine lists keeps its planning copy. A STUCK file there is
  **left over**, and the issue is not stuck, when every configured machine was
  read in full and covers the issue's project.

**Read in full** means: the machine's status is `read`, and its `not_read` is
empty, down to a part of a project that this installation does not have. The
parts `stopped_before` and `transcripts` do not count: they are about
sessions, and a STUCK file is found without them. At least one machine must be
configured, since with none nobody has said that the STUCK file is gone.

An issue that a session works on, and that is in neither `issues` nor
`not_read`, counts as not read by that machine.

### What the result says

| Field | Meaning |
|---|---|
| `source` | the copy used: its machine, or none for the planning copy; its time; the machine's UTC offset; and whether it is past. `None` when no copy could be read |
| `checklist`, `log`, `stuck` | the records of that copy |
| `left_over` | a STUCK file that is left over; `stuck` is then `None` |
| `unused` | every other copy that was given: its source, why it is not used, and its STUCK file, if it has one. That STUCK file holds nothing, but it is never dropped without a word. A machine's copy with a part that was not read is in `not_read` alone, since a snapshot does not list it; one whose checklist is too large is in both |
| `conflict` | the unused copies that have parted from the one used |
| `not_read` | each of the issue's two files that was not read: its source, the part and the reason. The part is `None` when a session works on the issue and that machine's snapshot does not list it |
| `unknown` | whether a copy of the issue's files is known to have gone unread: no copy could be read, or a machine could not read its own |
| `unconfirmed` | whether the planning copy is used where a machine could not read its own |

`unknown` can be true beside a copy that another machine read well. To ask
whether there is a record to go by, look at `source` and `unconfirmed`.

`unknown` is about one issue's files, not about a whole machine. A machine that
gives no snapshot or an old one, or could not read its sessions or a project's
`state`, does not set it by that alone. Any of these can hide an issue, and its
STUCK file with it. Whoever uses the result must look at each machine's status
and `not_read` too.

### Why a copy is not used

| Why | Meaning |
|---|---|
| `older` | the log of the copy used holds all of its entries, and more |
| `same_log` | the logs are equal |
| `parted` | each log has an entry that the other lacks, or has them in another order |
| `not_read` | its checklist or its STUCK file could not be read; a machine's copy has this only when its checklist is too large |

### Known limits

- An issue that is started afresh on a second machine and finished there within
  a day of a question on the first still shows the old question, with the
  conflict named.
- The planning copy does not say in which zone its log was written, so its
  source has no UTC offset, and the age of an entry in it is not known.

Text in the result is as it was written, like the snapshot's own: a page that
shows any escapes it ([page-safety.md](page-safety.md)).

## Text in a snapshot

The reader returns every string exactly as the snapshot holds it: markup,
control characters and all. Every page that shows one must escape it
([page-safety.md](page-safety.md)). A JSON string can also hold a lone
surrogate, which cannot be written as UTF-8, so a page must replace it first.

## The version rule

- **Compatible (the version stays):** a new key, or a new part in `not_read`.
  An older reader ignores the key and keeps the part.
- **Incompatible (bumps `snapshot_version` by one):** removing a key, changing
  a key's type or meaning, or adding a session state. An older reader then
  reports `unknown_version` and never guesses.
