# Lane board

A **lane** is one place where a Claude session works through issues in order
([lane-plan.md](lane-plan.md)). This page states how Gantry decides, for each
lane, what state it is in, whether it needs you, which issue it is on and which
comes next. `decide_lanes` in `gantry/lane_states.py` applies the rules. The
lane board, `lanes.html`, shows its result, and
[the Do list](daily-screen.md#the-do-list) of the daily page asks it too, so that
they agree. `gantry build` writes [the page](#the-page) when the installation
config names a lane plan.

```
decide_lanes(plan, records, machines, reference, last_read=..., sites=...)
```

- `plan`: the lane plan, from `read_lane_plan`.
- `records`: each issue's checklist and STUCK file, from `prefer_records`
  ([which copy counts](live-snapshot.md#which-copy-of-an-issue-counts)).
- `machines`: each machine's snapshot, from `read_machines`.
- `reference`: the time that ages are measured from. It must have a zone.
- `last_read`: the last snapshot from each machine that could read its sessions.
  It stands in for a machine that gives none now, and completes a list of
  sessions or dependencies that the current one could not read. All of these come
  from this one snapshot. With one that could not read its sessions, an issue
  that the machine works on may be offered as the next one.
- `sites`: each site's leaves and rows, or `None` for a site that was not built.

It opens no file, reads no clock and changes nothing it is given.

## The states

The first row that applies gives the state, so each row holds only where none
above it does.

| State | When |
|---|---|
| `unknown` | a machine that the lane depends on is not current (below) |
| `needs_you` | something in the lane [needs you](#what-needs-you) |
| `working` | a session is busy, or waits for its own background job |
| `unknown` | what a session does is not known, or the records of an open issue are not |
| `waiting` | the issue the lane is on is blocked outside, or waits for an issue in another lane |
| `idle` | there is a [next issue](#the-next-issue) |
| `unknown` | an entry of the lane was left out of the plan, so it might hold more |
| `blocked` | an issue is open, and none could start |
| `empty` | no issue is open |

Here a machine is **current** when its snapshot was read, is not old, and could
read its sessions. When a session on a current machine holds an issue of the
lane, that machine decides, even if it is not the lane's own; the reason then
names it, as in `Issue-6 (on tern)`. With no such session, the lane depends on
its own machine, and on each machine whose older snapshot has a session on one
of its issues.

A session **holds** its issue unless it is idle and the issue is finished or
parked: a session left open there works on nothing.

An issue is **finished when its leaf or its checklist is**, even if the leaf is
still open. It is **blocked outside** when its checklist's current step is `?`
and it holds no question, or when it has no checklist and its leaf is
`blocked_external`.

The records of an open issue are not known in these cases:

- no copy of its files could be read whole, or a machine could not read its own;
- only an old snapshot has the copy that counts;
- the lane's machine does not list the issue, and either could not read a part
  that might say why, or does not report the issue's site.

Each issue is named by its id, with its site in front when the lane has more
than one.

## What needs you

Each thing is returned, in this order, and the first one gives the reason.

| Need | When |
|---|---|
| `question` | an open issue holds a question, parked or not |
| `stuck` | an open issue has another STUCK file, and is neither parked nor held back |
| `asked` | a session asked something |
| `stopped` | a session is idle on an open issue that is not parked and does not wait, and nothing else about the issue needs you |
| `phase_break` | a session's chain stopped at a phase break, its issue is neither finished nor parked, and no other session carried it on |
| `merge` | an open issue has a pull request that you must merge, or a merge gate that you must settle |
| `merge_again` | an open issue's merge step has to be run again |

- A question comes before a working session in the same lane, since another
  issue may have started after it.
- At a phase break, a session that names what it waits for has `asked`.
- A session has not `stopped` while another one that is not idle holds the same
  issue. Its stop is hidden only by one whose list is at least as current as its
  own. The list of a current machine comes first, then one that a machine gives
  now but could read only in part, then an old one or the last one read.
- A phase break is over once another session that is working, waits for its job or
  is unknown holds the issue. When the lane has a session on a current machine,
  only such a session can end a phase break. With none, one in a list read in
  part can, and one in an old list can end only a phase break that is itself
  `past`.
- A STUCK file that is no need is still in the result, with its issue.

A need from an old snapshot, or from the last one read, is marked `past`. It
never decides the state. It tells you what the lane was doing then.

**The merge step.** devagent leaves its merge step at `?` when it cannot merge
yet, and logs why with a rule's number or a word ([the
log](devagent-formats.md#the-log)). The last such entry counts. Rules 2, 5, 6, 8
and `gate` wait for a person: that is `merge`, on a parked or held-back issue too.
`gate` is a merge gate, a check that only you can make before the merge: it is
open, or devagent cannot read it. Gantry does not read the gate, so the need stays
until the step has run again after you settled it.

For any other rule the issue waits, but devagent does not check again by itself.
So it becomes `merge_again` when it is 30 minutes or more after the entry, no
session of the lane is working or unknown, and the issue waits for no other lane.
A session that is past counts here only when the lane has no other. A rule that
Gantry does not know is treated the same, and so is one that it cannot read: an
older entry never stands in for it.

### An issue in no lane

An issue that the plan puts in no lane can need you too. The board's `loose` has
each such issue that has a record or a session, with what it
[needs](#what-needs-you) by the same rules, as if it had a lane of its own. Three
things differ:

- It has no machine of its own, so whether its records are known is judged by the
  machine that the session runs on, for each session.
- It has no state, no next issue and no place in an order.
- An issue of a project that Gantry does not know, one that the config has no
  site for, is left out. Its sessions are still in the board's `sessions`, as are
  those of every loose issue.

`lanes.html` does not show these needs. [The Do list](daily-screen.md#the-do-list)
of the daily page does.

## The issue a lane is on

It is the one that a session holds. Of several, the first in this order:
working, waiting for its job, asking, idle, unknown; then the lane's own order.
A session on a current machine comes before one that is past. With no session, it
is the first issue that was started and is not finished, parked or held back. A
lane can be on no issue, and then it is never `waiting`.

## The next issue

It is the first open issue in the lane's order that is not held back, has a leaf
and no STUCK file, is not blocked outside, is held by no session, and has every
dependency closed. Its records must be known, and the lane's machine current:
otherwise a session may already be on it.

Its dependencies are the entries of its leaf in `WBS.md` and of the open rows
above it, and those recorded with `/devagent:depends`, joined over all machines.
As on the worksite page, a row stands for the open leaves under it, and an entry
is passed over when it names the issue itself, a row above it, or, on a row, a
node inside that row. A dependency that matches no leaf counts as not closed, as
does one on a site that was not built.

For a machine that gives no list, the last one read is used.
`dependencies_not_read` names each machine whose list was never read, or that
could not tell whether it covers the site. With any there, the issue may have
more dependencies than the result shows.

An issue with no leaf counts as open, and is never the next issue, since its
dependencies are not known. A session, a question or a STUCK file on it counts
as on any other.

## The result

Every value can be written as JSON once its times are. Text is as it was
written: a page escapes what it shows ([page-safety.md](page-safety.md)). A
reason quotes names, ids and a machine's own reasons. It never quotes a
question, a STUCK file's reason or what a session said: those are in the fields.

| `LaneBoard` | |
|---|---|
| `lanes` | a `LaneState` for each lane, in the plan's order |
| `sessions` | the sessions whose issue is not known or in no lane |
| `loose` | a `LooseIssue` for each [issue in no lane](#an-issue-in-no-lane), by site and then by id |

| `LaneState` | |
|---|---|
| `name` | the lane's name |
| `machine` | its own machine |
| `state` | one of the states above |
| `reason` | why, in one line |
| `since` | since when, or `None` when that is not known |
| `on` | the issue it is on, or `None` |
| `next` | the next issue, or `None` |
| `needs` | what needs you, past needs too |
| `issues` | every issue of the lane, in its order |
| `sessions` | the sessions on its issues |
| `rests_on` | the machines whose snapshots gave the state: when one of them gets old, it may no longer hold |
| `runs_on` | the machines the lane runs on, at least one: those of its live sessions; with none, those that its state needs and that do not say what their sessions do now; else its own |

| `LaneMachine` | |
|---|---|
| `machine` | the machine |
| `silent` | why it does not say what its sessions do now, or `None` |

| `IssueRef` | |
|---|---|
| `site` | the issue's site |
| `issue` | its id |

| `NextIssue` | |
|---|---|
| `site` | the issue's site |
| `issue` | its id |
| `status` | `new`, `in_progress` or `parked` |
| `dependencies_not_read` | the machines whose list of dependencies is not known |

| `Need` | |
|---|---|
| `kind` | one of the needs above |
| `site` | the issue's site |
| `issue` | its id |
| `machine` | where to act, or `None` when only the planning copy says so |
| `since` | since when, or `None` when that is not known |
| `past` | whether it comes from an old snapshot |
| `rule` | the merge step's rule, for `merge` and `merge_again`; `None` also when it cannot be read |

| `IssueState` | |
|---|---|
| `site` | the issue's site |
| `issue` | its id |
| `status` | its status, below |
| `held_back` | whether the plan holds it back |
| `has_leaf` | whether its site's `WBS.md` has it |
| `not_known` | why its records are not known, or `None` |
| `stuck` | its STUCK file's marker ([devagent-formats.md](devagent-formats.md)), or `None` |
| `stuck_past` | whether that comes from an old snapshot |
| `waits_for` | what it waits for; nothing for a finished issue |

| Status | When |
|---|---|
| `new` | none of the others |
| `in_progress` | its checklist shows progress, or its leaf is in progress, stuck or blocked |
| `parked` | its leaf or its checklist is parked |
| `finished` | its leaf or its checklist is finished |

| `Wait` | |
|---|---|
| `text` | the issue as a page shows it, or the entry as written |
| `site` | the site it names, or `None` for an entry that is not an issue's name |
| `issue` | the issue, or `None` |
| `lane` | the index of the lane that lists it, or `None` |

| `LooseIssue` | |
|---|---|
| `issue` | its `IssueState`; `not_known` is why its records are not known, or else why those of a machine with a session on it are not |
| `needs` | what needs you, past needs too |
| `sessions` | the sessions on it |

A machine whose snapshot is old or missing adds nothing to that `not_known`:
`past` on the issue's sessions and needs says it.

| `LaneSession` | |
|---|---|
| `machine` | the machine it runs on |
| `seen_at` | when that machine's snapshot was taken |
| `past` | whether the snapshot is old, or the last one read |
| `session` | the session as the snapshot has it ([live-snapshot.md](live-snapshot.md)) |

## What the result does not say

- A session whose issue is not known is in the board's `sessions`, and changes no
  lane. Any lane may be the one it works in.
- An empty `dependencies_not_read` says that each machine's list was read once,
  not that it is current.
- A merge step's wait or a STUCK file that only the planning copy has has no
  `since` when its time has no zone, and such a wait never becomes `merge_again`.
- Records that only an old snapshot holds are not known, even when the planning
  copy has the same log.
- When a machine other than the lane's own gives no snapshot or could not read
  its sessions, and no session of the lane was ever read from it, nothing says
  so: the lane does not depend on it. A session there goes unseen.
- A session with no id can be in `sessions` twice, now and past, when its machine
  could read only a part of its list.

## The page's value

`gantry/lane_board.py` puts everything the lane board shows into one plain value:
objects, lists, texts, numbers, true, false and null, which can be written as
JSON. The page is drawn from it alone.

- `read_lanes(result, config, sites, now)` does the reading, once, after a
  build's pages are drawn. With no `lane_plan` in the config it reads nothing
  and returns `None`.
- `lane_value(inputs, roots=..., stamp=..., sample=..., limit=..., pages=...)`
  makes the value. It opens no file and reads no clock.

A build keeps no text of a checklist or a STUCK file, so `read_lanes` reads both
again for three groups of issues: those in a lane, those that a snapshot names,
and those with a STUCK file.

Every time is text in UTC, `YYYY-MM-DDTHH:MM:SSZ`, or null when it is not known
or has no form in UTC.

### The value

| Key | Holds | When null or empty |
|---|---|---|
| `stamp` | the build's stamp, as every page shows it | |
| `sample` | whether this is the sample: the page's stamp then ends with the "About Gantry" link | |
| `reference` | the time that ages are measured from | |
| `limit` | the age in seconds past which a snapshot is old | |
| `machines` | every configured machine, in the config's order | none is configured |
| `lanes` | every lane, in the plan's order | the plan has none, or none could be read |
| `sessions` | the sessions whose issue is not known or in no lane | there is none |
| `problems` | the lane plan's problems, in its order | there is none |
| `notices` | what you should know of the copies of issues' files | there is nothing |
| `answered_within` | the config's `answered_within_seconds`: how far back Prometheus was asked | health is not configured |
| `heard_since` | since when the server listens to the machines | in a build |

Health is configured when the config has a `[prometheus]` table
([config.md](config.md#keys)). Without one, nothing about
health or a machine's link is in the value.

### A machine

| Key | Holds | When null or empty |
|---|---|---|
| `name` | its name in the config | |
| `kind` | how its snapshot stands, below | |
| `taken_at` | when the snapshot was taken | `never` and `by_server` |
| `reason` | why there is no current snapshot | `current` and `in_part` |
| `not_read` | what that snapshot says it could not read | nothing, or there is no snapshot |
| `health` | how the machine is, below | health is not configured |
| `link` | the link beside its health, below | its config table has none, or health is not configured |

| Kind of machine | When |
|---|---|
| `current` | its snapshot is recent and was read whole |
| `in_part` | its snapshot is recent and names parts that it could not read |
| `old` | its snapshot is older than the limit |
| `last_read` | it gives none now, and the last one read is used; never in a build |
| `never` | it gives none, and none is left from before |
| `by_server` | it has an address, which only a running server reads, not a build |

### A machine's health

| Key | Holds | When empty |
|---|---|---|
| `health` | `up`, `strained`, `down`, `away` or `unknown` ([machine-health.md](machine-health.md)) | |
| `over` | the figures over their limits | it is not `strained` |
| `why` | the other reasons for its health | there is none |

### A figure

| Key | Holds | When null |
|---|---|---|
| `kind` | `load per core`, `CPU use`, `memory`, `disk` or `sensor` | |
| `where` | the disk's mount point or volume, or the sensor's name | it is about the whole machine |
| `value` | the figure, in percent but for the load | |
| `limit` | its limit in the config | |
| `unit` | what stands after both: `%`, or nothing for the load | |

### A machine's link

| Key | Holds |
|---|---|
| `label` | its text |
| `href` | its address, as the config has it |

### An unread part

| Key | Holds | When null |
|---|---|---|
| `part` | its name ([live-snapshot.md](live-snapshot.md)) | |
| `reason` | the machine's own reason | |
| `site` | the site it is about, as the machine wrote it, even one that is not here | it is about no one site |
| `issue` | the issue it is about | it is about no one issue |

### A lane

| Key | Holds | When null or empty |
|---|---|---|
| `name` | its name | |
| `machine` | its own machine | |
| `state` | one of the [states](#the-states) | |
| `reason` | why, in one line | |
| `since` | since when | that is not known |
| `on` | a ref to the issue it is on, which can be a finished one | it is on none |
| `next` | a ref to the next issue | there is none, or its machine's snapshot is missing or old, or could not read its sessions |
| `next_unsure` | the machines whose list of dependencies was never read | `next` is null, or each was read |
| `needs` | how many things need you now; past ones are not counted | |
| `rests_on` | the machines whose snapshots gave the state | |
| `sessions` | the sessions on its issues, finished ones too | there is none |
| `issues` | its open issues in the plan's order, the held-back ones last | none is open |
| `health` | the health of the machine it runs on, below | health is not configured |

### A lane's health

| Key | Holds | When null or empty |
|---|---|---|
| `machine` | the machine it is about | |
| `health` | that machine's health; `unknown` for one that is not configured | |
| `silent` | why that machine does not say what its sessions do now | it does |
| `no_answer` | whether that is for the reason [`no answer`](live-snapshot.md#fetching-one) | |
| `was_working` | whether a session of the lane there was at work, or waited for its own job, when last heard from | |
| `stranded` | for each machine in `runs_on` that is `down` and has some, its name in `machine` and in `issues` the issues stranded there, as the lane shows them | the machine is not `down`, or none is stranded |

- Of several machines in `runs_on`, one gives the lane its health: the first that
  is `down`, then `away` with `was_working`, `away`, `strained`, `up`, `unknown`.
  Of two that are `down`, one with stranded issues comes first, then one with
  `was_working`; of two alike, the first in `runs_on`. `stranded` has the same
  order.
- When that one is `down`, nothing is stranded there and no session was working
  there, it gives way to one where a session was working and whose health is
  neither `down` nor `unknown`.
- So a lane whose live session is on another machine never takes the health of
  its own. A past session elsewhere does not hide what is stranded on the own
  machine.
- A stranded issue is an open one that is neither held back nor parked, and that
  a session of the lane on that machine holds, now or when last heard from. One
  that no session holds is stranded on the lane's own machine. It need not have
  been started: with the machine gone, the planning copy may still call it `new`.

### A ref

| Key | Holds |
|---|---|
| `site` | the issue's site |
| `issue` | its id |

### An issue

| Key | Holds | When null or empty |
|---|---|---|
| `site` | its site | |
| `issue` | its id | |
| `shown` | its name in this lane, with its site when the lane has several | |
| `title` | its leaf's title | it has no leaf, or its site was not built |
| `href` | the address of its leaf, from the output folder | `no_link` is set |
| `no_link` | why it has no link, below | `href` is set |
| `note` | the plan's note | none is written |
| `status` | `new`, `in_progress` or `parked` | its records are not known, or its checklist has no step, no step in its last revision, or an unknown glyph, and nothing says that it was started |
| `held_back` | whether the plan holds it back | |
| `stuck` | `question` or `stuck`: what its STUCK file is | the copy that counts has none |
| `not_known` | why its records are not known | they are known |
| `past` | whether the copy that counts comes from an old snapshot, or the last one read | |
| `phases` | how its five phases look | it has no checklist, and nothing says that one went unread |
| `waits_for` | what it waits for | nothing |

| No link | When |
|---|---|
| `no_leaf` | its site's `WBS.md` does not have it |
| `not_built` | its site was not built |
| `not_written` | its site has no page in this build |

### Phases

| Key | Holds | When null |
|---|---|---|
| `looks` | five words, one for each phase, as on the [worksite page](worksite-page.md) | |
| `why` | why they are not known | at least one is known |

### A wait

| Key | Holds | When null |
|---|---|---|
| `text` | the issue as the page shows it, or the entry as written | |
| `at` | `[lane, place]`: where the value's `lanes` and that lane's `issues` have it | no lane draws it |

### A session

| Key | Holds | When null |
|---|---|---|
| `machine` | the machine it runs on | |
| `seen_at` | when that machine's snapshot was taken | |
| `past` | whether the snapshot is old, or the last one read | |
| `state` | what it is doing ([live-snapshot.md](live-snapshot.md)) | |
| `name` | its name | not known |
| `waiting_for` | what it waits for | not known |
| `site` | the site it works on | not known |
| `issue` | the issue it works on | not known |
| `since` | since when it is in that state | not known |
| `shown` | its issue's name, as in its lane; with its site when in no lane | `issue` is null |

### A problem

| Key | Holds | When null |
|---|---|---|
| `where` | the place in the lane plan | it is about the whole file |
| `message` | what is wrong ([lane-plan.md](lane-plan.md)) | |

### A notice

| Key | Holds | When null |
|---|---|---|
| `kind` | what it is about, below | |
| `site` | the issue's site | |
| `issue` | its id | |
| `machine` | the machine that has the copy | it is the planning copy |
| `past` | whether the copy comes from an old snapshot, or the last one read | |
| `why` | why the copy is not the one that counts: `older`, `same_log`, `parted` or `not_read` | `left_over` |

| Kind of notice | When |
|---|---|
| `conflict` | the copy and the one that counts have parted: each log has an entry that the other lacks |
| `left_over` | only the planning copy still has the STUCK file, and every machine shows that it is gone |
| `unused_stuck` | the copy has a STUCK file that differs from the one that counts |

### What the value leaves out

What a session last said, the text and options of a question, and a STUCK file's
reason are never in it. A session's name and what it waits for are.

No path of this run's own folders is in it: each is replaced by its config key.
Two kinds of path stay. One is any path outside this run's own folders, on this
machine or another, such as in what a session waits for. The other is one of
this run's paths that a lane plan problem shows escaped, as with a letter
outside ASCII or a backslash, as on the other pages. A character that UTF-8
cannot write is shown as its code, `\udc80`. All other text is as it was written,
and the page escapes it.

### What the value does not say

- `current` says that the snapshot is recent and was read whole. It does not say
  that the machine reports every site of its lanes.
- An issue whose `not_known` is null can still have newer files on a machine with
  no current snapshot. That machine's `kind` says so.
- An issue can be `not_known` although a copy of its files was read, and its
  `phases` then come from that copy. [The states](#the-states) lists the cases.
- An issue whose `not_known` is null can have a checklist with no step, with no
  step in its last revision, or with a glyph that devagent does not write. Its `phases` are then unknown, with the
  reason in `why`, and `decide_lanes` can still offer it as the next issue. A step
  name that Gantry does not know also leaves `phases` unknown, but not `status`.

## The page

`gantry build` writes `<output_dir>/lanes.html` when the config has the
`lane_plan` key. With no such key there is no page, no link to one, and no other
change. A lane plan that cannot be read still gives a page: it shows the problem
and no lane. `gantry/views/lanes.py` draws the page from
[the value](#the-pages-value) and
nothing else. In the texts below, a word in braces is a place for a name, a time
or another text. [Setting up the live lane board](refresh-and-serve.md#setting-up-the-live-lane-board)
says how to get one that keeps itself current.

At the top, one line for each machine says how old its snapshot is. Under it is
one row for each lane, in the plan's order: the lane's name and machine, its
state and why, and its open issues in boxes. The plan's held-back issues come
last, after a divider that says `held back`. A row holds six boxes, and a seventh
starts another line. A line that does not fit is cut, and its tooltip has the
whole text.

### The words of a row

| State's key | Word | Cue beside color |
|---|---|---|
| `needs_you` | `needs you` | a filled badge in capitals, and a solid bar at the left |
| `unknown` | `unknown` | a dotted bar at the left |
| `idle` | `idle` | underlined |
| `blocked` | `blocked` | underlined |
| `working` | `working` | muted |
| `waiting` | `waiting` | muted |
| `empty` | `empty` | muted |

After the word comes the `reason` of the value. The second line says since when,
and how many more things need you: `since 2026-01-20 09:00 UTC; 2 more`.

An unknown state says no time. When it rests on the lane's own machine, and that
is one that only a server reads, its word is `not read by a build`, and its reason
is `only the server reads {machine}; the issues and phases are the planning
copy's`.

A state that another machine gave is kept when the lane's own machine has no
current snapshot, and the second line then says `{machine} has no current
snapshot.`

For the lane's own machine, and for each one that the state rests on, the second
line also says what it was doing when its snapshot is old or gone:

- `Last heard from {machine} at {at}: {what}.` Here `{what}` names each session on
  the lane's issues, as in `a session was idle on Issue-6`. It is `no session was
  on its issues` when there was none, and `its sessions could not be read` when
  the snapshot says so.
- `What it was doing is not known: {machine} was never heard from.`
- `{machine}'s sessions were read in part: {what}.` This is for a recent snapshot
  that could not read all its sessions, and only when it gave one.

After a server restart, a machine that gave nothing usable since then has another
sentence: `What it was doing is not known: {machine} has given no usable snapshot
since the server started at {at}.` A build never says it.

| Session's state | Words |
|---|---|
| `working` | `working` |
| `waiting_on_job` | `waiting for its own background job` |
| `needs_operator` | `waiting for you` |
| `idle` | `idle` |
| `unknown` | `in a state that is not known` |

### What a machine's health changes in a row

Each lane takes the health of [one machine](#a-lanes-health), which need not be
its own. When health is not configured or `unknown`, the row is as above.

| Health | The machine's snapshot | Word | Reason |
|---|---|---|---|
| `up`, `strained` | current, or its sessions could be read | as above | as above |
| `up`, `strained` | missing, with the reason [`no answer`](live-snapshot.md#fetching-one) | `unknown` | `the machine answered Prometheus in the last {n} seconds, but Gantry's service is not answering` |
| `up`, `strained` | missing for another reason, old or unreadable, or with no sessions | `unknown` | the snapshot's own |
| `up`, `strained` | only a server reads it | as above | as above |
| `down` | any | `machine down` | `stranded on {machine}: {issues}`, once for each machine of the lane that is down and has some, with `; ` between; or `no issue is stranded on {machine}` |
| `away` | any | `machine away` | `{machine} travels and is out of reach`, and `; a session was working when it was last heard from` if one was |

- Here `{n}` is the config's `answered_within_seconds`. The sentence ends with ` (on
  {machine})` when that is not the lane's own machine.
- `machine down`, and `machine away` with a session that was working, look like
  `needs you`: a filled badge in capitals and a solid bar. Another `machine away`
  has a dotted bar and a muted word.
- An issue is stranded when it is open, neither held back nor parked, and was the
  work of that machine. A session was working when it was `working` or
  `waiting_on_job`.
- The second line of a lane on a strained machine also says `{machine} is
  strained.`, after since when.
- For `down` and `away`, the second line says first what that machine was doing. For
  one that only a server reads: `What it was doing is not known: only the server
  reads {machine}.`

### The words of a box

A box has the issue's id, which links to its leaf, and `next` when it is the
lane's next issue; its title; its [phases](worksite-page.md) and its status; and
what else is known of it.

| Status in the value | Words |
|---|---|
| `stuck` is `question` | `holds a question` |
| `stuck` is `stuck` | `stuck` |
| `new` | `new` |
| `in_progress` | `in progress` |
| `parked` | `parked` |
| null | `status not known` |

An issue that is next with no known status has `next, but its status is not known`.
The last line of a box has, in this order, those that apply:

- `no leaf, so no link`, `its site is not built, so no link` or `its site has no
  page, so no link`
- `records not known: {why}`, else `phases not known: {why}` and `only an old copy
  of its records`
- `waits for {issues}`
- `{machine}'s list of dependencies was not read`, on the next issue
- the lane plan's note

An issue that waits for one in another lane also has a dashed arrow from that one.
An arrow that skips a lane passes through a gap between its boxes, and arrows from
different issues stand apart there.
A lane with nothing open says `no open issue`, and a plan with no lane `The lane
plan gives no lane.`

### The words of a machine

| Machine's kind | Line |
|---|---|
| `current` | `{name}: snapshot taken {at}` |
| `in_part` | `{name}: snapshot taken {at}, read in part; not read: {parts}` |
| `old` | `{name}: old snapshot, taken {at}` |
| `last_read` | `{name}: no snapshot now ({reason}); the last one read was taken {at}` |
| `never` | `{name}: no snapshot ({reason})` |
| `by_server` | `{name}: not read by a build` |

When [health is configured](config.md#keys), the machine's health stands before
that, as in `tern: down (no target of the machine answered Prometheus in the last
90 seconds); old snapshot, taken …`. `by_server` then reads `snapshot not read by a
build`.

| Health | Words | Cue beside color |
|---|---|---|
| `up` | `up` | bold |
| `strained` | `strained` | bold and underlined |
| `down` | `down` | a filled badge in capitals |
| `away` | `away` | bold |
| `unknown` | `health unknown` | bold |

In brackets after the word are the reasons ([machine-health.md](machine-health.md)).
For each figure over its limit, that is `{what} at {value}, limit {limit}`: `disk
C: at 97.2%, limit 95%`. A value has one decimal, or more when it would else read
as its limit.

A machine's own link, from the `link` table of its config, stands right after the
word, so that a line cut to fit still shows it. It is not shown without health.

After `{at}` stands the snapshot's age. The sample has a fixed one: `40 seconds
before the sample's time`. On every other page the script writes it, by the clock
of the device that shows the page: `40 seconds ago`.

### When a snapshot gets old

The page's script looks at each snapshot's age every second, and when a hidden
page is shown again. A snapshot is late when it is more than `limit` seconds old,
or as far ahead of the device's clock. Its line then says `now old`, or `after
this device's time: check the clocks`.

A lane whose state rests on a late snapshot turns `unknown`. Its reason is `a
snapshot that the state rests on is no longer current: {machines}`, which names
every machine that the state rests on, and its second line keeps the state from
before: `Before that: {word}: {reason}`. A lane whose own machine is late, but whose
state rests on others, keeps its state and says `{machine}'s snapshot is no longer
current.` Neither shows a next issue.

Nothing else changes until the page is built again and loaded again. The sample's
page never changes.

### Below the lanes

| Notice | Line under "Issue records" |
|---|---|
| `conflict` | `{issue}: the copy in {source} has parted from the one used` |
| `left_over` | `{issue}: a STUCK file is left over in {source}; no machine has it any more` |
| `unused_stuck` | `{issue}: a STUCK file in {source} is not used: {why}` |

Here `{source}` is a machine's snapshot, its old snapshot, or the planning copy.

| Why | Words |
|---|---|
| `older` | `a newer copy counts` |
| `same_log` | `another copy with the same log counts` |
| `parted` | `the copies have parted` |
| `not_read` | `a part of the copy was not read` |

The other two lists are the lane plan's problems, and the sessions whose issue is
not known or in no lane. A session without a name is `a session with no name`. An
empty list is left out.

### When a server draws it

`gantry serve` can draw the page when it is asked for
([the live lane board](refresh-and-serve.md#the-live-lane-board)). It is the page
that a build would write at that moment, except that the server knows more: what
the machines and Prometheus answer, and what each machine said last since the
server started. One line at the top is new:

- `Live data read {at}. Planning data last updated {at}.` The second time is that of
  the last update that succeeded, as [the update record](refresh-and-serve.md#the-update-record)
  has it.
- When there is no such record, the second sentence is `Planning data read by the
  last build {at}; when it was last updated is not known.`
- `The live version could not be drawn: {reason}. This is the page of the last
  build.` The page under this line is as old as that build. It keeps asking, so it
  gets a drawn page by itself once there is one.

A page that `gantry build` writes has no such line, with the key on or off.

### Who may see it

**The page is private.** It and the data block in it hold the names of sessions,
what they wait for and the lane plan's notes. With health, they also hold the
machines' mount points or volumes, the names of their sensors, and the addresses
of their links. Keep the output folder as private as
a snapshot. What a session last said is not in it.

A build deletes no page. After you take the `lane_plan` key out, delete the
`lanes.html` of an earlier `gantry build` yourself: no page links to it, but it is
still there. `gantry refresh` leaves it out of the new pages, but the generation
before them still has it until the next refresh that swaps new pages in.

### What the page does not say

- A page that `gantry build` writes is a picture of one moment. When a snapshot
  passes `[live] max_age_seconds`, 120 seconds unless the config says otherwise,
  the lanes that rest on it turn `unknown` and stay so until a page from a newer
  build is loaded. A page that [a server draws](#when-a-server-draws-it) loads
  itself again before that.
- An open page looks again at the age of the snapshots and at nothing else. A
  merge step that reaches its 30 minutes there does not turn to `needs you`.
- A config that pins `as_of` outside sample mode judges each snapshot at 00:00 UTC
  of that day, but the page's script uses the device's clock. Such lanes turn
  `unknown` as soon as the page opens.
- The words of a late lane are fixed when the page is built. They name every
  machine that the state rests on, not only the late one.
- A machine's health is as old as the page, and nothing on an open page says that
  it got old. On a page that a server draws, the line at the top gives the time.
- A checklist of more than 262,144 characters counts as not read, whoever draws
  the page ([which copy counts](live-snapshot.md#which-copy-of-an-issue-counts)).
- With a server's address in the `[prometheus]` table, a build reads no health:
  each machine with a Prometheus label says `health unknown (not read by a
  build)`.
- A build fetches no snapshot either, so the sentence about Prometheus comes only
  from [a server](#when-a-server-draws-it). It stands for the reason `no answer`, which a wrong host
  name in the config also gives ([the reasons](live-snapshot.md#fetching-one)). A
  machine that is up and refuses the connection, as Linux does when the service
  is stopped, gives `refused` as the snapshot's reason.
- A lane does not always say that its own machine is down, since its health can
  come [from another machine](#a-lanes-health). The line of its own machine at the
  top always says so.
- A lane that says `machine down` can also rest on another machine's recent
  snapshot, one that could not read its sessions. When that gets old on an open
  page, the lane turns to the quiet `unknown`, with `Before that: machine down: …`
  on its second line. A lane that needs you does the same.
- Two devices whose clocks differ can show the same page differently.
- With scripts off, no age is shown and no lane turns `unknown`: the page still
  gives the time at which each snapshot was taken.
- Text that is cut to fit has its whole text only in a tooltip, which needs a
  mouse. On a phone, open the issue's link instead.
- Seven lanes fit a window of 1536 by 780 without scrolling when each has at most
  six open issues and there are at most three machines, or two on a page that a
  server draws, whose line at the top takes the room of one. Each further machine
  takes one more line.
- Print it on its side (landscape): the page asks for no paper size.

## Known limits

- devagent logs a repeated wait only when its text changes. Running the merge
  step again with the same answer adds no entry, so the 30 minutes do not start
  again, and the lane needs you as soon as that session stops.
- An entry written before a change to or from summer time is read with the
  machine's present offset, so it is an hour off.
- The lanes differ from the fires ([daily-screen.md](daily-screen.md)) in three
  cases. A STUCK file on an issue whose checklist is finished is a fire and no
  need, and so is one that holds no question on a held-back issue. One on an
  issue with no leaf is a need and no fire.
- An issue in no lane can show a past `stopped` or a past `phase_break` although
  its checklist says that it is finished. This happens when only the last sessions
  read from a machine name the issue: its planning copy is then not looked at.
