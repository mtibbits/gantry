# The daily screen

The daily screen is the operator's phone view: anything on fire first, then
what the operator must do now, and today's tasks to start warming up on. This document states what a full build
collects for it ([Fires](#fires), [The warm-up list](#the-warm-up-list)) and
what its page shows ([The page](#the-page)).

## Fires

<!-- Editor note: tests/test_fires.py::test_doc_names_every_token pins the
status, kind and fail-closed names, the two count names, `this_machine` and
the stdout line's form in this section. -->

A **fire** is something that needs the operator now. Every full build
(`gantry build` without `--site`) collects the installation's fires once,
across every site, into one ordered report with a read status for every
source it read. A `--site` build collects none. The build reads every
site's devagent issue folders once, before the pages, and the pages' phase
rows (#173, [worksite-page.md](worksite-page.md#the-phase-row)) and the
fire collector share that read: a site whose read fails gets unknown rows
and one more panel line, so the read does change its page and the index's
count for it. Collecting itself reads the fires list and never changes a
page, the plan file or the exit status. A source, or one site of a source,
that fails gets a `not_read` status and the others keep their fires; a
fault outside the sources gives a report with no fires and one `not_read`
status from the source `fires`. Either way the build goes on.

### What is a fire

A fire comes from one of three sources, in this order:

- `fires_list`: every entry of the [fires list](fires-list.md) that has not
  ended (its box is not `[x]`, `[X]` or `[>]`), unreadable entries included. A
  fires-list fire carries the entry's reason as written, or, for an
  unreadable entry, the whole line as written. It is flagged "still a
  fire?" exactly as `gantry fires` flags it
  ([Still a fire?](fires-list.md#still-a-fire)).
- `p0_leaf`: every open leaf whose own `priority:` is P0. A leaf that is P0
  only because an open P0 leaf waits on it is not a fire, and neither is a
  parent row (an epic) marked P0: only its open leaves can be. P0 is Gantry's
  rule ([Priority](worksite-page.md#priority)): the value read as
  devagent reads metadata, then exactly `P0`; so `"P0"` is P0 and `p0`,
  `P00` and `[P0]` are not. Gantry keeps its own rule; FR-9 says when that
  changes.
- `stuck`: every devagent STUCK marker in a site's issue folders whose
  outcome is a fire ([STUCK markers](#stuck-markers)).

A leaf is **open** when its state is `pending`, `in_progress`, `stuck` or
`blocked_external`. A `parked` leaf is not open here, although its page
counts it as open work, and a `done` or `skipped` leaf never is. The state
comes from the leaf's glyph; a `[!]` glyph alone never makes a STUCK fire:
only a STUCK marker does.

An open P0 leaf that also holds a STUCK fire is one fire with both kinds,
`p0_leaf` then `stuck`, and both reasons; it takes the marker's time.

### STUCK markers

A STUCK marker is the `STUCK` file devagent writes in an issue folder
(`<planning directory>/<issue>/STUCK`;
[devagent-formats.md](devagent-formats.md)). The folder is joined to the
first leaf in `WBS.md` order whose `issue:` is exactly the folder's name.
Each marker has exactly one outcome, tested in this order:

1. When the site's `WBS.md` was not read, the marker is a fire, failed
   closed as `leaf_unknown`: Gantry cannot tell whether its leaf is open, so
   it does not assume it is finished.
2. Unless an earlier one applies: when the site has no `WBS.md`, no leaf
   names the folder, or that leaf is `done` or `skipped`, the marker is
   counted in `stuck_no_open_leaf`, not a fire. A parent row is not a leaf,
   so a marker in an epic's folder is counted here even while its children
   are open.
3. Unless an earlier one applies: when the marker is a question for the
   operator (#284), it is a fire. devagent parks an issue it holds on a
   question, and the question stays open while its `STUCK` file is there, so
   a parked leaf or checklist does not hide it.
4. Unless an earlier one applies: when that leaf is `parked`, or the
   folder's `checklist.md` shows a parked step, the marker is counted in
   `stuck_parked`, not a fire.
5. Unless an earlier one applies, the marker is a fire. When the folder's
   `checklist.md` could not be read it fails closed as `parked_unknown`:
   Gantry cannot tell whether the issue is parked, so it keeps the fire. A
   folder with no `checklist.md` is not parked.

The two counts name the folders per site, so a page can say "2 stuck on
parked issues" without calling them fires. A marker that could not be read
is still a marker: it is a fire, `step and reason unknown`, when it sits on
an open, unparked leaf. A folder that vanished while the build listed it
holds no marker, as a STUCK file deleted mid-read is absent; any other
folder that could not be listed holds an unreadable one.

Where a marker's step, reason and time come from (#202):

| Field | Source when the portfolio JSON documents the marker | Source otherwise |
|---|---|---|
| whether the folder holds a STUCK | the folder's listing | the folder's listing |
| step, reason and time | the portfolio JSON's `projects[].issues[].stuck`; for a question, the `STUCK` file | the `STUCK` file, read from disk |
| a question's number, and whether it is answered | the `STUCK` file | the same |
| the leaf, and whether it is parked | `WBS.md` and the folder's `checklist.md` | the same |

The portfolio JSON documents a marker when its read project carries the
issue with a `stuck` whose step and time parse, and the folder's listing
shows a plain `STUCK` file not modified after the document's `generated_at`
(sample mode makes no time check). Every other marker is opened and read from
disk as before: one the document does not name (a folder no node names, an
issue devagent refused, a site Gantry did not match with a read project), one
the document says is absent, one changed after the document was written, and
one that is a link. A documented marker the listing no longer shows is absent:
the listing decides whether a marker exists. devagent keeps only the first
`Reason:` line of a marker, stripped, so a documented marker's reason is that
line. [devagent-formats.md](devagent-formats.md#documented-stuck-markers-in-a-build)
states the site read's rules, and
[What comes from the portfolio JSON](devagent-formats.md#what-comes-from-the-portfolio-json)
the source of every per-issue field.

The build also opens a documented marker when the JSON calls it a question,
or does not give its kind (before schema 1.4 it never does): a question's
parts are in its file alone. When the file turns out to be no question, the
JSON's step, reason and time are still used.

A STUCK fire's reason reads `step N name: reason`, with `step unknown` or
`reason unknown` for what the marker does not say, after
`leaf unknown: WBS.md was not read into the build` (it could not be read,
or its site failed after the read) or
`parked unknown: checklist.md could not be read` when it failed closed.

A question's fire says that it is one, with its number when the marker gives
it: `question 01: step 2 draft: Two berths fit the plan.` One that has an
answer and is still in place is an answer that stopped part way
([devagent-formats.md](devagent-formats.md#operator-questions-and-other-kinds)).
Its fire says so after the number, and names the command that finishes it:

- `answered, but the answer was not finished; finish it with /devagent:answer <site> <issue> <number> --finish`
- `answered, but the answer was not finished; no command, because the <part> is not in the form the command takes`

Gantry builds the command, and never copies one from the file. `<part>` is the
first part that is not in the form the command takes (`site name`, `issue name`
or `question number`), or `answer block` when the answer itself is damaged and
devagent would refuse to finish it. An issue's name must match
`[A-Za-z][A-Za-z0-9_-]{0,63}`, so one that starts with a digit gets no command.
The forms and the patterns of all parts are the same for every command that
Gantry shows ([devagent-formats.md](devagent-formats.md#the-commands-gantry-shows)).

A documented marker whose file had to be opened and could not be read keeps
the JSON's step, reason and time, and its fire says what is not known: `its
options are unknown: STUCK could not be read` for a question, and `not known
whether it is a question: STUCK could not be read` when the JSON gives no
kind. One of no known kind on a parked issue is counted in `stuck_parked`,
as an unreadable marker is, although it may be a held question. The site's
status counts it either way.

Every STUCK fire has `this_machine` set: STUCK markers are read from this
build machine's planning directories, and the portfolio JSON is written from
the same directories when every `devdoc_dir` is absolute
([config.md](config.md#where-a-build-may-read-and-write)), so a page labels
them "as seen by this build machine".
A marker on another machine is not seen.

### The order of fires

Fires come in source order: the fires list, then P0 leaves, then STUCK
markers.

- Fires-list fires with no date first, in file order, then dated ones
  newest first, ties in file order.
- P0 fires by site in devagent's config order, then in `WBS.md` order; a
  merged P0 and STUCK fire stays here.
- STUCK fires newest first, ties by site order then folder name (by code
  point); then those whose time is unknown, by site order then folder name.

The order does not depend on the order a folder listing returns.

### The reference time

Ages are measured against one reference time per build, the same rule
`gantry fires` uses ([The reference time](fires-list.md#the-reference-time)):
the config's `as_of` at 00:00 when the config sets it, else the moment the
build started. A time written with no zone (a fires-list date, a STUCK
marker's `Created:` in `stuck.sh`'s local-minutes form) is read in the
reference's zone: UTC when `as_of` is set, else the build machine's UTC
offset at build start. A `Created:` with an offset keeps it. An age is never
below 0.

Without `as_of`, a time with no zone can be read off in two ways: by up to
one hour when it was written under the other daylight-saving offset, and by
the full zone difference when it was written on a machine in another zone
and pulled in. Set `as_of` for builds that must agree.

### Statuses and "nothing on fire"

Every source gives a status: the fires list one for the file, and the P0
and STUCK sources one per site, in config order. A source that could not
be read at all gives one `not_read` status with no site instead, and so
does a fires step that failed outside the sources (the source `fires`);
the build names each such status on stderr, as
`gantry: warning: fires source <name> is not read: <reason>` or
`gantry: warning: fires not collected: <reason>`. After that failure
`BuildResult.fires_list` is `None` when it came before the list was read;
`BuildResult.records`, read before the pages (#173), keeps every site's
records.

| Status | Meaning |
|---|---|
| `read` | read in full |
| `read_with_problems` | read, but some of it could not be: a fire may be hidden |
| `absent` | there is nothing to read: a site with no `WBS.md` has no leaves |
| `not_read` | it could not be read: a fire may be hidden |
| `not_configured` | the fires list is not set |

The report confirms that there is no fire (`confirmed_none`) only when there
are no fires and every status is `read` or `absent`; any other status stops
it, and so does a report with no status at all. That is one part of the rule
for "nothing on fire" on the page, which also asks how fresh the records are
([What stops confirmation](#what-stops-confirmation)). For each source:

- The fires list's status is the one `gantry fires` prints
  ([Statuses](fires-list.md#statuses)).
- A site's P0 status is `read` when its `WBS.md` was read, `absent` when it
  has none, and `not_read` (with the site's reason) otherwise, a case clash
  and an invalid site name included. It is `read_with_problems` when the
  `WBS.md` holds a line that was not read as a leaf (a `bad_priority` entry,
  or a `skipped_line` entry: devagent's near miss, a list marker then `[`
  that is not a node), or no node line at all (a `no_nodes` entry), or a
  line whose metadata devagent could not read as written, since a mistyped
  P0 may hide there. That last is a `meta_unreadable` entry (a metadata
  block it could not read as written: text after the braces, or a brace
  with no closing one), or an `unknown_meta_key` entry whose key is
  `priority` or `issue` in another case (`{Priority: P0}`), since a P0 or an
  `issue:` may be there; both are shown on the site's page, and each entry
  is counted for both the P0 and the STUCK status. An `unknown_meta_key`
  entry for any other key (`{note: x}`) is not counted; one whose message
  Gantry cannot read a key from is. Since #12 devagent's parser reads every
  `WBS.md` (its portfolio JSON), and its near-miss rule decides which lines
  are reported: `* [ ] Fix the crane {priority: P0}`, `+ [ ] ...`,
  `-[ ] ...` and `- [xx] ...` are now reported and fail closed. It reports
  only some mistyped lines, so a P0 can still be missed with every status
  `read`: on a line it neither reads as a node nor reports, or in metadata
  it reads with the P0 under another key or overwritten by a repeated one.
  Examples, not a complete list:
  `1. [ ] Fix the crane {priority: P0}` (not a list marker devagent reads),
  a misspelled key (`{prioirty: P0}`, an `unknown_meta_key` entry that is
  not counted), a repeated key (`{priority: P0, priority: P2}`, a
  `meta_duplicate_key` entry: devagent keeps the last value), and a
  `- [X] ...`, `- [ ]Fix ...` or `- [] ...` line indented with no-break
  spaces, which the stopgap parser reported and devagent's near-miss rule
  does not (it counts only spaces and tabs as indentation).
  The same shapes hide a STUCK fire: when the leaf a marker names is on
  such a line, or its `issue:` is not read for another reason (a misspelled
  `issue` key, or an `issue:` devagent reports as `issue_malformed`), the
  marker is counted in `stuck_no_open_leaf` with every status `read`.
- A site's STUCK status is `not_read` when it has no planning directory, or
  its planning directory or its records could not be read. It is `read_with_problems`
  when a STUCK fire's marker could not be read, failed closed as
  `parked_unknown` or has no readable time, when a documented marker's file
  had to be opened and could not be read (`documented STUCK files not read:
  1`), or when the planning directory
  holds a linked issue folder: Gantry never follows a link, so a linked
  folder is never read. It is also `read_with_problems` when a marker is
  counted in `stuck_no_open_leaf` while the site's P0 status is
  `read_with_problems` for its `WBS.md` lines, since the marker's leaf may
  be the line that was not read. The reason gives counts only, never a
  folder name.

### The stdout line

The build's read of the issue folders reads every checklist, opens no plan
(#171) and opens only the STUCK markers the portfolio JSON does not document
(#202), calls a question or gives no kind for (#284). After it, the warm-up
list reads the few folders of the day's tasks in full
([What it reads](#what-it-reads)). The pages need every
folder's checklist for their phase rows (#173), so reading only the folders
that hold a STUCK file would not do.
On an installation with hundreds of issue folders that read is still most
of a warm build. To time a build there, run
`python3 tools/time_build.py --config <config> --profile`: it prints a cold
build time, five warm build times, the records read's share of each and
the input's counts, never a name or a path, so its output can be pasted
into an issue. The cold run is only the first in its process: it is
disk-cold only when nothing has read the planning directories since the
machine started.

A full build prints one line last on stdout:

```
fires: 9; sources not fully read: 1
```

`fires:` is the number of fires and `sources not fully read:` the number of
statuses that are not `read` or `absent`. The line names no fire and no
site. With nothing on fire and every source read it is:

```
fires: 0; sources not fully read: 0
```

Its form is `fires: N; sources not fully read: M`. It prints whenever the
build got as far as collecting, even when nothing could be written; the
exit status does not change. The first example is the sample installation's
build: quarry's open P0 leaf, the fires list's four open entries, harbor's
three STUCK markers and quarry's held question, with marsh's unreadable
`WBS.md` as the one source not fully read.

To find which source is behind a non-zero M, read the report's statuses
(`BuildResult.fires.sources`; a reason never names a path), or run
`gantry fires` for the fires list. Its own `fires: N, ended: M` line
counts the fires list alone, so its N can be smaller than the build's. A
script that read the last stdout line of `gantry build` reads this line
now.

### The report

`gantry.fires.collect_fires` returns a `FireReport`: `fires` in the order
above, `sources` (every status), `stuck_parked` and `stuck_no_open_leaf`
(`{site: folder names}`, sites in config order), `all_read`,
`confirmed_none` and `by_site()`. A fire records its `kinds` (`fires_list`,
`p0_leaf`, `stuck`), one reason per kind, its site (or the `@name` as
written when that names no site), its issue, leaf and title, whether it is
`unreadable`, its fail-closed value (`leaf_unknown` or `parked_unknown`),
when it began and its age, and `this_machine`. Text is kept as written:
escaping happens where a page shows it.

### Adding a source

The sources are an ordered registry, `gantry.fires.SOURCES`. A source is a
`FireSource` with a `name` and a `collect(context)` that returns a
`SourceResult` of fires and statuses; the context holds the build's result,
config, fires list, issue records and reference time. A source that
raises, returns something that is not a `SourceResult`, or gives no status
gets one `not_read` status and loses its fires; the others still run. Its
fires follow the STUCK fires. The order and the P0 and STUCK merge key on
the names `fires_list`, `p0_leaf` and `stuck`, so a new source takes a
name of its own. This interface is provisional until a second
source outside `gantry/fires.py` binds to it.

## The page

<!-- Editor note: tests/test_daily_page.py::test_doc_states_the_page pins every
state, headline, reason and note of this section, read from
gantry/views/daily.py, and the texts of the page's script, read from
tests/helpers_daily.py. -->

Every full build writes `<output_dir>/daily.html`, one column for a phone. It
is drawn from [the report](#the-report), [the warm-up list](#the-warm-up-list),
the refresh job's [update record](refresh-and-serve.md#the-update-record) and
the sites whose `WBS.md` is newer than devagent's data. With a lane plan and a
machine it also holds [the Do list](#the-do-list). Text from a record is shown as text.
The page loads nothing. Outside sample mode it asks its own address whether
it still answers, and nothing else.

A page cannot know when it is built how old it will be when someone reads it.
So outside sample mode it [checks its age](#the-page-checks-its-age) while it
is open: only a fresh page says "nothing on fire", and a page left open
reloads itself.

### What it shows

From the top, below [the navigation bar](worksite-page.md#the-navigation-bar):

1. The headline ([below](#the-headline)). When something could not be
   confirmed, a link "every reason" leads to the whole list.
2. The stamp: `built <built>, <data> (<zone>)`. `<built>` is the time of the
   build and `<data>` is `data updated <time>`, from the update record's last
   success, with its date when that is another day. It is `data never updated`
   when the last update failed and none has succeeded, and `data update time
   unknown` when there is no record, it could not be read or it does not say.
   The stamp names the build machine's zone, such as `UTC+01:00`, and every
   time on the page but the one at its foot is in it. In sample mode the stamp
   is `sample data as of <date>`, and the "About Gantry" link follows it
   ([the build stamp](worksite-page.md#the-build-stamp-and-sample-mode), #90).
3. The first five fires, in [the order of fires](#the-order-of-fires). With
   more, a link `and <n> more` leads to `All <n> fires`, the whole list at the
   end of the page.
4. [The Do list](#the-do-list): what you must do now, when the config has a lane plan
   and a machine.
5. "Not confirmed": every reason, in the order below.
6. "Nothing to read": the sources whose status is `absent`, such as a site
   with no `WBS.md`. They stop nothing.
7. "Data": `data root last updated <time>`, when the record holds a time.
8. "STUCK markers that are not fires": `<markers> on issues with no open leaf`
   and `<markers> on parked issues`, each opening to its sites and issues. Both
   are always shown, a zero too. When a site's markers were not read or were
   read with problems, or the fires could not be collected, both add
   `not every marker could be counted`.
9. "Warm-up": the day's tasks to start warming up on
   ([The warm-up list](#the-warm-up-list)).
10. Outside sample mode, [the build stamp](worksite-page.md#the-build-stamp-and-sample-mode)
   of every page, which holds the date of the build. Its times are UTC.

A fire's row holds its site, its age, its leaf, every reason it is a fire, and
notes:

- **Site.** `no site` when the entry names none, and `@<name> (not a site
  here)` when it names one devagent's config does not have.
- **Age.** The largest whole unit: days, hours or minutes, `under a minute`
  below that. An entry with a date and no time counts whole days, and says
  `today` for today's date. `age unknown` when the fire has no time that can be
  read.
- **Leaf.** It links to the leaf on its site's page when that page was
  written. A STUCK marker whose leaf is not known shows its issue folder's
  name, with no link.
- **Notes.** `this entry could not be read`, `still a fire?`
  ([when](fires-list.md#still-a-fire)) and `as seen by this build machine` for
  a STUCK marker, since a marker on another machine is not seen.

A character that UTF-8 cannot hold, as in a folder name in another encoding,
is shown as its code, such as `\udcff`, as on
[every page](worksite-page.md#text-that-utf-8-cannot-hold).

### The headline

| State | Headline | When |
|---|---|---|
| `fires` | `1 fire`, `<n> fires` | there are fires and nothing stops confirmation |
| `fires-unconfirmed` | `<fires>; cannot confirm the list is complete` | there are fires, and at least one reason |
| `cannot-confirm` | `cannot confirm: <reason>` | no fire, and at least one reason: the first one is shown |
| `unchecked` | `cannot confirm: this page has not checked its age` | no fire and no reason, outside sample mode: what the build writes, and what a page with scripts off keeps |
| `none` | `nothing on fire` | no fire and no reason: written by the build in sample mode only, and otherwise what a fresh `unchecked` page becomes when it [checks its age](#the-page-checks-its-age) |
| `none-at-build` | `nothing on fire at the last build; <text>` | in place of `none`, when the [Do list](#the-do-list) holds a question or another STUCK. `<text>` is how many things need the operator, such as `2 things need you` |

### The Do list

<!-- Editor note: tests/test_daily_page.py::test_doc_states_the_do_list pins
every state, text and sentence of this section, read from gantry/do_list.py,
gantry/views/daily.py and gantry/lane_states.py. -->

Below the first five fires the page lists what you must do now, with the
commands for it. The page has the list only when the config has a
[lane plan](lane-plan.md) and at least one machine; without them it is as the
rest of this section describes it.

Whether an issue needs you is decided in one place, for this list and for the
lane board alike ([What needs you](lane-board.md#what-needs-you)). When a merge
step waits by a rule that Gantry does not know, this list also says, under "Could
not confirm", that what it waits for is not known. The list adds the machines that
are down or away, and the next issue of each idle lane. It also has the issues
[in no lane](lane-board.md#an-issue-in-no-lane), which the lane board's page
does not show.

The page runs no command and sends nothing. You copy a command: one tap or
click on it selects the whole of it.

#### The items

An issue has one item, however many things it needs: the first row of the table
that applies gives its group, its machine and its commands, and each other need
adds a sentence, which names its machine when that is another one: `<why> (on
<machine>)`. An empty group is left out.

| Group | Item | `data-kind` | Commands |
|---|---|---|---|
| Decide | a held question | `question` | one for each option, which records that answer |
| Decide | another STUCK file | `stuck` | none: its step, its reason and its text |
| Decide | a session that waits for you | `asked` | none: `reply in that session` |
| Decide | a session that stopped on an unfinished issue | `stopped` | none: `reply in that session` |
| Decide | a machine that is down | `down` | none: the issues stranded on it, of every lane |
| Decide | a machine that is away, when a session was working there | `away` | none |
| Quick commands | a question whose answer stopped part way | `unfinished` | the one that finishes the answer |
| Quick commands | a session that stopped at a phase break | `phase_break` | `/clear`, then the one that goes on |
| Quick commands | a pull request that you must merge, or a merge gate that you must settle | `merge` | none: the sentence says what to do |
| Quick commands | a merge step to run again | `merge_again` | the one that runs it |
| Start next | the next issue of an idle lane | `next` | the line that opens a session for the issue, then the ones that start it or go on with it |

In Decide and Quick commands, an item that another open issue waits for comes
first; a machine counts when an issue stranded on it does. Then comes the one
that has waited longest, with an unknown time last, then the plan's order. An item with
several needs has waited as long as the one that waits longest. Start
next is in the plan's order. An idle lane whose next issue has to wait is not in
the list.

A fire that has an item here keeps its row among the fires. The row gets a link,
`what to do`, to the item.

**Each item shows** its project and issue, how long it has waited, a link to its
leaf when the leaf's page was written, the machine to act on, and why it is
there:

- The machine is `on <machine>`, or `machine not known: only the planning copy
  shows it`. A question or STUCK file that only an old snapshot has is there too,
  with `last seen <time>`.
- A question shows `Question`, `Impediment`, and each option with its id, its
  text, its tags and `(recommended)`. `Evidence` is in a part that you open.
- Another STUCK file shows `Step`, `Reason` and, when it has one, its `Text`. A
  question that cannot be read in full shows its `Text` too, in the part that you
  open.
- A session shows its name as `Session`, when the snapshot has one.
- A waiting or stopped session shows `It waits for`, when the snapshot says it,
  and, in a part that you open, `The last thing it said`. Without that the item
  says `the machine service leaves out what sessions said` or `what it last said
  is not known`.
- A machine shows `Stranded on it` when it is down, and `At work when last heard
  from` when it is away.

| Why it is there | Sentence |
|---|---|
| a question | `<issue> holds a question for you` |
| its answer is not finished | `the answer to the question of <issue> stopped part way` |
| another STUCK file | `<issue> is stuck` |
| a session asks | `the session on <issue> waits for you` |
| a session stopped | `the session on <issue> stopped, and the issue is not finished` |
| a phase break | `the session on <issue> stopped at a phase break` |
| a merge, rule 2 of devagent's merge step | `merge <pull> by hand: devagent has no address for it` |
| rule 5 | `merge <pull>: it is a draft, so make it ready first` |
| rule 6 | `merge <pull>: it is stacked on another branch, so that one comes first` |
| rule 8 | `merge <pull>: devagent waits for you to do it` |
| rule `gate`, a merge gate | `settle its merge gate in mr.md (it is open or cannot be read), then run the merge step again` |
| any other rule that needs a person | `its merge step waits for you (rule <rule>)` |
| a merge step to run again | `<issue> has waited at its merge step for 30 minutes or more, and nothing checks again by itself: run the step again` |
| the next issue, a new one | `no session is working in the lane <lane>, and <issue> could start` |
| one that is parked | `no session is working in the lane <lane>, and <issue>, which is parked, could go on` |
| one in progress | `no session is working in the lane <lane>, and <issue> could go on` |
| a machine that is down | `the machine is down` |
| a machine that is away | `the machine is away, and a session was working on it when it was last heard from` |

`<pull>` is `pull request <number>`, from the last `ship` line of the
checklist's log, or `its pull request` when no such line gives a number. Two
more sentences can follow:

- `it may wait for another issue: the recorded dependencies of <machines> were not
  read`, on a next issue.
- `another session of this project is on <machine>; both work in one checkout
  unless the project uses worktrees`, on a next issue or a phase break.

#### The commands

Gantry builds every command itself.
[The commands Gantry shows](devagent-formats.md#the-commands-gantry-shows) lists
the forms and the devagent release that each needs. Text from a question, a STUCK
file, a snapshot or a session is never shown as a command, and a command stands in
a box of its own.

- **To start an issue**, run the first line `in the project's folder on <machine>,
  in Git Bash on Windows`. It opens a session that is on that issue. Give the
  others `in that session`, in order, with `then` between them.
- **At a phase break**, the commands belong in the session that stopped. When
  another issue of the project may be in progress on the machine,
  `/devagent:where <project>` comes first, `in that session; go on only when it
  prints <issue>`.
- **The others**, those that answer a question among them, work `in a session of
  this project`, whichever issue it is on.

**A pin in the project's folder wins.** When `.claude/settings.local.json` in the
project's folder sets `DEVAGENT_ACTIVE_PROJECT` or `DEVAGENT_ACTIVE_ISSUE`, the new
session is on the issue that the file names, not on the one in the line that
opened it. Gantry cannot see that file. So in a folder that may have one, run
`/devagent:where <project>` in the new session, and run `/devagent:next` only when
it prints the issue you want.

An item has no command, and says so, in these cases. The first that applies is
shown:

- `no command, because the <part> is not in the form the command takes`.
- `no command, because not every option could be read`: the file may hold an option
  that is not in the list.
- `no command, because its answer could not be read`.
- `no command, because its checklist cannot be used: <why>`, also when the issue's
  records are not known.
- `no command, because another session is on it, on <machine>`: the issue of a phase
  break was picked up elsewhere.

#### What the list says

The line under the heading is the list's own state. `<n>` counts the items in
Decide and Quick commands, and `<lanes>` the items in Start next: `1 lane can
start` or `<n> lanes can start`. A lane that can start is not a thing that needs
you. The first row that applies:

| State | Text | When |
|---|---|---|
| `needs` | `1 thing needs you`, `<n> things need you` | there is such an item, and everything was confirmed |
| `needs-unconfirmed` | `<text>; cannot confirm the list is complete` | there is one, and something was not confirmed |
| `cannot-confirm` | `cannot confirm: <reason>` | there is none, and something was not confirmed: the first thing is shown |
| `fires-only` | `only the fires above`, `only the fires above; <lanes>` | there is none, and there is a fire |
| `can-start` | `nothing to decide; <lanes>` | no item, no fire, and a lane can start |
| `none` | `nothing needs you` | none of these |
| `unchecked` | `cannot confirm: this page has not checked its age` | what the build writes outside sample mode in place of each of the last three |

"Everything was confirmed" means that every machine of the config was read, is
current and left nothing unread, that nothing is under "Could not confirm", and that
nothing [stops the fires from being confirmed](#what-stops-confirmation). When the
lanes could not be worked out at all, the reason is `the lanes could not be worked
out`.

With no fire, and nothing that stops the fires from being confirmed, a question or another STUCK file in the list
changes [the headline](#the-headline) to `nothing on fire at the last build;
<text>`: a STUCK file on another machine is no fire, since a build reads only its
own machine's files.

**`<n> running without you`** opens to the issues that a session is at work on, or
waits on a job of its own for, and that have no item in Decide or Quick commands:
`<issue>, on <machine>`. A session with no known issue is `a session of <site> whose
issue is not known, on <machine>`, or `a session whose issue is not known, on
<machine>`.

**Could not confirm** names each thing that was not:

| What | Line |
|---|---|
| a machine that was not read, is old or is read in part, unless it has an item | `<machine>: <why>` |
| one that is away | the same, with `it travels and is out of reach` |
| each part that its snapshot could not read | the same, with `<part> not read: <reason>` or `<part> of <of> not read: <reason>` |
| the lanes that depend on it | at the end of its line or in its item: `nothing is known of the lane <lanes>`, `nothing is known of the lanes <lanes>` |
| a session of unknown state | `what the session <session> on <issue> is doing is not known`, `what the session <session> on <machine> is doing is not known` |
| a session that asks, with no known issue | `the session <session> on <machine> waits for you, and its issue is not known` |
| one at a phase break, with no known issue | `the session <session> on <machine> stopped at a phase break, and its issue is not known` |
| an open issue whose records are not known | `the records of <issue> are not known: <why>` |
| one whose checklist cannot be used | `the checklist of <issue> cannot be used: <why>` |
| one at its merge step, when Gantry does not know what for, or since when | `<issue> waits at its merge step, and for <what> is not known` |
| a fault in the lane plan that may hide a lane or an issue | `the lane plan, <where>: <message>`, `the lane plan: <message>` |
| a STUCK file in a machine's copy of the records that was not used, when the issue is open and the file is not the one used | `another copy of <issue>, on <machine>, has a STUCK file` |
| one in a copy, on a machine or in the planning files, that has [parted](live-snapshot.md#the-rules) from the one used | the same |

Where a fact comes from decides what it can do:

| Source | A question or STUCK file | A session or a merge step | Start next | Could not confirm |
|---|---|---|---|---|
| a current snapshot, read whole | an item | an item | an item | no |
| a current one, read in part | an item | an item, unless what is missing could change it | only when the lane is known to be idle | the machine, with each part |
| an old one, or the last one read | an item, with the time it was seen | no item | no item | the machine |
| a machine that gave none | no item | no item | no item | the machine |
| a machine that only a server asks | no item | no item | no item | the machine: a build asks nobody |
| the planning copy alone | an item, with no machine | a merge step: an item, with no machine | no item | no |

#### While the page is open

The script checks the list together with [the page's age](#the-page-checks-its-age),
each second. It compares the time of the oldest snapshot with the device's clock. A
snapshot is in doubt when that time is further off than `[live] max_age_seconds`
([config.md](config.md)), before or after, or cannot be read.

| The build wrote | With no doubt | A snapshot in doubt | The page's age in doubt |
|---|---|---|---|
| `unchecked` | `fires-only`, `can-start` or `none`, as the build worked it out | `cannot-confirm`: `cannot confirm: <machine>'s snapshot is no longer current` | `cannot-confirm`: `cannot confirm: <reason>` |
| `needs` | as built | `needs-unconfirmed` | `needs-unconfirmed` |
| `needs-unconfirmed`, `cannot-confirm` | as built | as built | as built |

A snapshot in doubt does not change the headline. When the page does not hold what
the script needs in a form it knows, the line, or the headline, says `cannot confirm:
this page's own data cannot be read`.

A snapshot is old after two minutes unless the config says otherwise. So a page that a
build wrote soon stops saying "nothing needs you", and a page opened some minutes
after the build never says it.

What is open stays open when the page reloads itself.

#### What the list does not say

- It does not say what a merge step waits for when the last wait in its log is by a rule
  that Gantry does not know or cannot read. It names the issue under "Could not confirm",
  and never gives the sentence of an older wait. 30 minutes after that last wait the issue
  is an item too, to run the step again.
- A merge gate that you settled is still asked for until the merge step has run again:
  Gantry does not read `mr.md`, and shows none of the gate's text.
- It does not list an issue in no lane whose merge step waits for you when only the
  planning copy has the issue.
- When a session picked an issue up on another machine after a phase break, and both
  machines' lists of sessions were read in part, the item stays, without commands.
- Each item is as old as the page. An answer that you gave since the build is still
  asked for.

#### Who may see it

**The page is private.** With this list it holds the text of held questions and of
STUCK files, the names of sessions, and the last thing that a session said. That is more
than [the lane board](lane-board.md#who-may-see-it) holds, so keep the output folder as
private as a snapshot. The browser's history entry for the page keeps
which parts are open, by the id of the issue, and nothing else.

### What stops confirmation

Each of these is one reason. They are listed in this order: the update, then
the sites with a newer `WBS.md` in config order, then the sources in the
report's order.

**The update.** One reason at most, the first that holds:

- `no data-root update recorded`: the config has no `[refresh] dir`, or that
  folder has no `update.json` yet. Without the refresh job nothing says how old
  the records are, so such an installation can never be confirmed.
- `the data-root update record could not be read`: its status is `unreadable`
  or `unknown_version`.
- `the data-root update failed at step <index> (<program>): <reason>; data last
  updated <time>`: the last run failed. `<time>` is `never` when none has
  succeeded.
- `the data-root update record does not say when data was last updated`.
- `the data-root update record is dated after this build`: by more than five
  minutes, so the clock was changed or the record is wrong.
- `the last data-root update is older than two refresh intervals; data last
  updated <time>`: older when the page was built, by the interval in the
  record.

**A newer `WBS.md`.** `<site>: WBS.md is newer than devagent's data`: the
site's `WBS.md` was modified after devagent wrote its portfolio JSON, so a P0
leaf added since is not in it. Run devagent's aggregator after each update of
the records, and before the build, and this reason does not appear. It
compares file times and trusts them: a copy or a restore that keeps an old
time hides the change, and a checkout that sets a new time on an unchanged
file shows the reason until the aggregator runs. A `WBS.md` whose time cannot
be read is not named here. The age of the portfolio JSON alone is no reason.

**The sources.** One reason for each source that is not `read` or `absent`
([Statuses](#statuses-and-nothing-on-fire)). `<what>` is `fires list`,
`P0 leaves` or `STUCK markers`, after the site's name for a source of one site:

- `<what> not read`, `<what> read with problems`, each with its reason after a
  colon;
- `<what>: not configured`: the fires list is not set;
- `<what>: <status>` for a status the page does not know;
- `fires not read`, with the failed step's reason after a colon, when the fires
  could not be collected at all. The page then shows no fire.

### The page checks its age

Outside sample mode the page holds a script that compares the time of the
build with the device's clock. It checks when the page loads, every minute,
and as soon as a hidden page is shown again. On a page with
[a Do list](#while-the-page-is-open) it checks every second. The refresh interval is the one
the build wrote on the page. The first row that holds gives the doubt:

| When | Reason | Banner, above the headline |
|---|---|---|
| the build time or the refresh interval cannot be read | `page is stale` | `this page is stale: its build time or refresh interval cannot be read; the refresh job may have stopped` |
| the page was built more than two refresh intervals ago | `page is stale` | `this page is stale: built <time>, <minutes> minutes ago; the refresh job may have stopped` |
| the device's clock is more than five minutes behind the build time | `device clock is behind` | `this page's age cannot be checked: this device's clock is behind the time the page was built` |
| otherwise | none | none |

The minutes are whole and rounded down. An age is real time, so a clock change
in the build machine's zone does not move it. What the headline becomes
depends on the state the build wrote:

| The build wrote | With no doubt | In doubt |
|---|---|---|
| `unchecked` | `none`: `nothing on fire`, or `none-at-build` with its text | `cannot-confirm`: `cannot confirm: <reason>` |
| `fires` | as built | `fires-unconfirmed`: `<fires>; cannot confirm the list is complete` |
| `fires-unconfirmed` | as built | as built |
| `cannot-confirm` | as built | the state as built, and the headline names the doubt: `cannot confirm: <reason>` |

In doubt, the reason also goes first under "Not confirmed", before the
build's own. Each check starts from what the build wrote, so a corrected clock
clears what a wrong one caused, and what the build could not confirm stays
unconfirmed until a new build.

**The page reloads itself.** One refresh interval after it loads, and then
once each interval, the page asks its own address with a `HEAD` request that
bypasses the cache. It reloads when the answer is a 2xx from that address
itself. A redirect, for example to a sign-in page, is not one. After any other
answer, or none, the page stays as it is and asks again an interval later, so
a wall screen never lands on an error page. The answer never changes the
headline or the banner: only the age does.

What to expect:

- An open page can be up to one interval behind the page that is served.
- A phone that wakes with an old page shows the stale banner until the page's
  next request is answered, even when the refresh job is healthy. Reload the
  page to see the new one at once.
- One request that gets no answer can have the same effect: the open page may
  show the stale banner until the next one is answered.
- A page loaded while the next build was being made can show the stale banner
  just before it reloads, even when the refresh job is healthy: it is then a
  little over two intervals old. This is usually brief, but lasts a minute or
  more when a build takes that long. It can come back at each interval, since
  the page reloads at the same point of the next build. The shorter the
  interval, the more often it happens.
- A page opened from a file, not from a server, never reloads. After two
  intervals it says that it is stale.
- A device whose clock is set ahead makes a fresh page look stale.
- With scripts off, the page stays as built: it never says "nothing on fire",
  and it does not say that it is old. The stamp shows when it was built.

**There is no offline copy.** The page uses no service worker, no web app
manifest and no browser storage. It holds private records, which must not
outlive the open page on a phone, and a kept copy could say "nothing on fire"
long after that stopped being true. The page's own entry in the browser's history
keeps which parts of the Do list are open, by the ids of their issues.

### When the page fails

- When only the Do list cannot be drawn, or the lanes could not be worked out, the page is
  written with its fires. The list says `cannot confirm: the lanes could not be worked out`,
  and the build reports the error and exits 1.
- When the page cannot be rendered, the build writes a fallback page in its
  place: the headline `cannot confirm: the daily page could not be built`, the
  build stamp, and no fire and no record text. The build reports the error and
  exits 1. It has no Do list. Outside sample mode this page checks its age and reloads itself too,
  so the next good build replaces it on an open screen. Its headline stays, in
  doubt or not: only the banner changes.
- When `daily.html` cannot be written, the build reports it, exits 1 and leaves
  the page out of the index's list of views. In a fixed output folder an
  earlier build's `daily.html` stays there, with its own stamp, and
  [the bar](worksite-page.md#the-navigation-bar) of every page still links to
  it: once that page is stale, its banner says so. `gantry refresh` builds each
  generation in a new folder, so none is left behind there.

### In sample mode

The page's one stamp is `sample data as of <date>`. It holds no time of the
build and nothing of the update record, so that the demo is the same on any
day. The update and the newer `WBS.md` are not
looked at. A source that was not read still stops confirmation. The page has
no script, so it makes no request, never reloads and shows no banner.

### For the page's script (#330)

What the page carries for its script, `gantry/static/daily.js`. It is the
same on the page and on the fallback page, unless it says otherwise.

| Item | Form |
|---|---|
| `data-built-at` | on `<body>`, outside sample mode only: the build time in ISO 8601, in whole seconds, with the build machine's offset |
| `data-interval-minutes` | on `<body>`, outside sample mode only: the record's interval, else the config's |
| `data-state` | on the page's one `<h1>`, whose whole text is the headline; one of the states above. The script reads a built `none` or `none-at-build` as `unchecked`, since a page saved from a browser holds the state of its last check, and leaves a state it does not know as it is |
| `data-checked-state`, `data-checked-text` | on the `<h1>` of a page with a Do list, when it is built `unchecked`: the state and the headline to show when nothing is in doubt |
| `<p id="do-state">` | the Do list's line, with its own `data-state`. Built `unchecked`, it has the same two attributes. Built `unchecked` or `needs`, it also has `data-oldest`, the time of the oldest snapshot in UTC, `data-limit-seconds`, and `data-late-text`, what to say when that snapshot is old. Not on a page with no Do list, nor on the fallback page |
| `<details id="…">` | a part of the Do list that the script opens again after a reload: `running`, and `more-` with the id of its item |
| `<p id="banner" role="alert">` | first in `<main>`; empty as built, and hidden while it is |
| `<ul id="reasons">` | one `<li>` for each reason, in order; always on the page, and hidden while it is empty |
| `<h2 id="reasons-head">` | the list's heading; hidden in the states with no reason (`fires`, `unchecked`, `none`, `none-at-build`), so a script that adds a reason must set the state too. The fallback page has none |
| the fallback page | state `cannot-confirm`, no `#reasons` and no `#reasons-head`: a page with no `#reasons` is the fallback page |

The page's data block holds the value it was drawn from. It is not part of
this contract.

## The warm-up list

<!-- Editor note: tests/test_daily_page.py::test_doc_states_the_warm_up_list
pins every wording of gantry/warmup.py in this section, and the order of the
checklist lines. -->

The warm-up list says what to start thinking about before sitting down: the
day's planned tasks, each with where it stands. It is today's slice of
[the week plan](week-plan.md) that the same build made, never a second plan:
the tasks are the as-of date's planned leaves, in the plan's order (each block
in turn, then the leaves of the lanes row), and a leaf is listed once, at its
first place. A full build makes the list once, after it plans the week
(`gantry.warmup.warm_up`), and keeps it on `BuildResult.warm_up`. A `--site`
build makes none.

### Which day

The section's `data-status` says which of these it is:

| `data-status` | The section says | When |
|---|---|---|
| `planned` | the tasks | the as-of date has a planned leaf |
| `nothing_today` | `nothing planned for today`, then the next planned day as `<weekday> <date>` and its tasks | the as-of date has none: a day off, or nothing fits |
| `nothing_planned` | `nothing planned in the next 10 working days` | no day of the plan has a planned leaf |
| `no_plan` | `no week plan: <reason>` | the build has no week plan; the reason is [the planner's](week-plan.md#when-there-is-no-plan) |
| `failed` | `the warm-up list could not be made: <reason>` | a fault in this step |

The last three show no task. A fault in this step stops nothing else: the
build also prints
`gantry: warning: the warm-up list could not be made: warm-up step failed: <type>`
on stderr, and the exit code does not change.

### What each task shows

- **Its site and its title.** The title links to the leaf on its site's page
  when that page was written. A leaf with a blank title shows its key.
- **Its estimate** in agent hours, for the whole leaf: each end to the nearest
  half hour, a quarter up, as `2.5-4 h`, or `3 h` when both ends agree. A leaf
  on the default unit is `unestimated`, with its value when that is not a time:
  `unestimated (3 pr)`.
- **Its place in the day**: `block <number>, <hours>`, or
  `blocks <numbers> and <last>` when the plan puts it in more than one, or
  `runs in a lane; no block needed`. When the plan also puts it on a later day,
  `continues <weekday>` follows, for the next one. A block has an order and a
  length, not a clock time: nothing says when a working day starts.
- **One or two context lines** from devagent's records of its issue: the
  checklist line, then the plan line.

Above the tasks is the label `context as seen by this build machine`: the
checklists, plans and STUCK markers are read from this machine's copy of the
planning directories, and one that exists only on another machine is not seen.
No context line is ever blank. The checklist line stops at the first rule that
applies, so a held question or a STUCK marker is shown without a word on a
checklist that is missing or could not be read. With no such marker, that
record is named.

### The checklist line

The first line of this table that applies:

| Line | When |
|---|---|
| `devagent records could not be read: <reason>` | the site's records were not read, with their reason, or `records not read` when the build has none for the site; or the issue's folder is a link, which Gantry never follows, or could not be read: `issue folder <reason>`, as `issue folder is a link`. The only line |
| `no issue id, so no devagent records` | the leaf has no `issue:`. The only line |
| `issue: is a list, so no devagent records` | the leaf's `issue:` is a list, from which Gantry reads no id. The only line |
| `no devagent records yet` | the issue has no folder, or its folder holds no checklist, STUCK marker or plan, or it vanished while the build ran. The only line |
| `holds a question for you at step <number> <name>: <reason>` | the STUCK marker is a question for the operator, not answered |
| `holds a question for you (step not recorded): <reason>` | the same, when the marker does not say its step |
| `question answered, but the answer was not finished, at step <number> <name>: <reason>` | the question has an answer and its marker is still there |
| `question answered, but the answer was not finished (step not recorded): <reason>` | the same, when the marker does not say its step |
| `parked at step <number> <name>` | the checklist shows a parked step, in an earlier revision too |
| `parked at step <number> <name>; a STUCK marker is also present` | the same, with a marker that is no question or could not be read |
| `stuck at step <number> <name>: <reason>` | any other STUCK marker |
| `stuck (step not recorded): <reason>` | the same, when the marker does not say its step |
| `STUCK marker could not be read` | there is a marker, and it could not be read |
| `checklist could not be read` | |
| `no checklist yet` | the folder has none |
| `checklist lists no steps` | its current revision has no step line |
| `all workflow steps done` | every step is done or skipped |
| `next: step <number> <name> (<state>)` | otherwise: the first step not done or skipped |

A reason that is not there, or blank, is `no reason recorded`. The state of the
next step is `not started`, `in progress`, `blocked externally` or, for a step
marked stuck in a folder with no marker, `marked stuck; no STUCK marker`; it is
`state not known` for a mark that is not one of devagent's.

A question comes before parked because devagent parks an issue it holds on a
question, and an open question is [a fire](#stuck-markers), parked or not: the
two parts of the page then agree. Any other marker on a parked issue is no
fire. A marker's reason comes from its file in full, so it can be longer than
the first line that a fire shows.

### The plan line

| Line | When |
|---|---|
| `next task: <task>` | a check-box plan with a task ticked: the first task not ticked |
| `all plan tasks ticked` | a check-box plan with every task ticked |
| `first task: <task> (this plan does not mark tasks done)` | a check-box plan with no task ticked, a plan of `Task` headings, or a numbered one: which task is next is not known |
| `the plan's task list is in a shape Gantry does not read` | its `## Tasks` section has no task in a known form |
| `the plan lists no tasks` | |
| `no plan yet` | the folder has none |
| `plan could not be read` | |

A task with no text is `(no text)`.
[Plans](devagent-formats.md#plans) states the shapes.

### Long lines

Each context line is one line: a run of spaces, tabs and line ends in a reason
or a task is one space. The whole line, its first words included, is cut to 160 characters
(Unicode code points), the last of them `…`.

### What it reads

The build's own read of the issue folders opens no plan (#171), so this step
reads the folders of the tasks it lists again, each once, with its plan: a
handful, not the hundreds a build lists. It reads no other folder, and none
that the build did not list.
