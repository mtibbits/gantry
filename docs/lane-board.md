# Lane board

A **lane** is one place where a Claude session works through issues in order
([lane-plan.md](lane-plan.md)). This page states how Gantry decides, for each
lane, what state it is in, whether it needs you, which issue it is on and which
comes next. `decide_lanes` in `gantry/lane_states.py` applies the rules. The
lane board (#288) and the Do list (#296) both ask it, so that they agree.

No command calls it yet, and no page shows its result.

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
| `merge` | an open issue has a pull request that you must merge |
| `merge_again` | an open issue's merge step has to be run again |

- A question comes before a working session in the same lane, since another
  issue may have started after it.
- At a phase break, a session that names what it waits for has `asked`.
- A session has not `stopped` while another one that is not idle holds the same
  issue. A phase break is over once another one that is working or unknown holds
  it.
- When the lane has a session on a current machine, only such a session can hide
  a stop or a phase break. What an old snapshot shows hides nothing then, nor
  does a session that a machine lists now although it could not read them all.
- A STUCK file that is no need is still in the result, with its issue.

A need from an old snapshot, or from the last one read, is marked `past`. It
never decides the state. It tells you what the lane was doing then.

**The merge step.** devagent leaves its merge step at `?` when it cannot merge
yet, and logs why with a rule's number ([the
log](devagent-formats.md#the-log)). The last such entry counts. Rules 2, 5, 6
and 8 wait for a person: that is `merge`, on a parked or held-back issue too.
For any other rule the issue waits, but devagent does not check again by
itself. So it becomes `merge_again` when it is 30 minutes or more after the
entry, no session of the lane is working or unknown, and the issue waits for no
other lane. A session that is past counts here only when the lane has no other.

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
| `rule` | the merge step's rule, for `merge` and `merge_again` |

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
