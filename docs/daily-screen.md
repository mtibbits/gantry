# The daily screen

The daily screen is the operator's phone view: anything on fire first, then
today's tasks to start warming up on. Its page is planned (#34); this
document states what a full build already collects for it.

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

Gantry builds the command, and never copies one from the file. The site name
must match `[A-Za-z0-9][A-Za-z0-9_.-]*`, the issue
`[A-Za-z0-9][A-Za-z0-9_-]{0,63}` and the number `[0-9]{2,4}`. `<part>` is the
first that does not (`site name`, `issue name` or `question number`), or
`answer block` when the answer itself is damaged and devagent would refuse to
finish it.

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

"Nothing on fire" (`confirmed_none` in the report) is said only when there
are no fires and every status is `read` or `absent`; any other status stops
it, and so does a report with no status at all. For each source:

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

The build reads the checklist of every issue folder, opens no plan (#171)
and opens only the STUCK markers the portfolio JSON does not document
(#202), calls a question or gives no kind for (#284). The pages need every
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
when it began and its age, `this_machine`, and its `command`: the one that
finishes a stopped answer, else `None` (provisional until the Do list, #296,
reads it). Text is kept as written:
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
