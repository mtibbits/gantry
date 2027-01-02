# devagent's per-issue records

devagent keeps a folder per issue in each site's planning directory, holding
that issue's STUCK marker, checklist and plan. Gantry reads them to find
fires and parked issues and to draw each leaf's phase row; where devagent's
portfolio JSON already holds a STUCK marker's step, reason and time, Gantry
takes them from there
([What comes from the portfolio JSON](#what-comes-from-the-portfolio-json)).
The warm-up list (#33) words what the three files say of each task planned for
the day ([daily-screen.md](daily-screen.md#the-warm-up-list)). These are devagent's internal formats, which devagent
owns and may change, so one module, `gantry/devagent_records.py`, is the only
Gantry code that parses them. The live snapshot's writer copies two of them,
`checklist.md` and `STUCK`, into a [live snapshot](live-snapshot.md) without
parsing either. This page lists every format it depends on, the devagent
source lines each mirrors, what it does with each malformed case, and how a
contract test notices when devagent's writers change shape.

Two formats on this page are not per-issue records, and a module of its own
reads each: the capacity declaration in devagent's config, for the week plan
([The capacity declaration](#the-capacity-declaration)), and devagent's state
files, for the live snapshot
([Config, state and dependencies](#config-state-and-dependencies)).

**A planning directory is private data.** The records in this repository
(`samples/<site>/Issue-N/`, `tests/fixtures/devagent_records/` and the week
view fixture's issue folders) are fictional, or template step rows (names
and glyphs only) taken from real checklists, as the phase rule's old-scheme
test blocks are.

The full build reads each site's records once, before its pages: the
pages draw each leaf's workflow phase row from its checklist
([worksite-page.md](worksite-page.md#the-phase-row), #173), the fire
collector (#32) reads the STUCK markers and checklists from the same read
([daily-screen.md](daily-screen.md#stuck-markers)), and the time thieves
(#29) read each WIP leaf's checklist from it. That read opens no plan: each
plan in it is `listed` ([Plans in a build](#plans-in-a-build)). The warm-up
list (#33) then reads the folders of the day's tasks again, plans included. A `--site`
build reads its one site's records for its rows.

## The pinned release

Gantry depends on devagent's formats as of one release, named in
`tests/devagent.pin`: today `devagent--v3.5.0`, whose
`.claude-plugin/plugin.json` version is `3.5.0`, the oldest devagent the
README supports. Every source line cited on this page is a line of that
release. Moving the pin is a change of its own, made with every file that
records the pin regenerated
([Fixtures and the contract test](#fixtures-and-the-contract-test)).

A test that needs a newer devagent contract than this release uses a second
pin, `tests/devagent-latest.pin`, for its own checkout, named by
`GANTRY_DEVAGENT_LATEST_DIR`; the test workflow clones that tag after the
floor's, with no commit to check, since nothing committed is written at
it: the release tag is trusted not to move. No committed fixture uses it
and no tool runs devagent at it: `tools/suite_results.py` only checks the
checkout's version against it. "Latest" means later than the floor, not
devagent's newest release. It names the first release that writes each
issue's busy time by kind and tokens by model, and the contract test of
those two fields (#235) runs devagent's own aggregator there
([worksite-page.md](worksite-page.md#reading-devagents-portfolio-json)).
It is never bumped: it goes when this pin moves to that release or past
it, as #39's second pin did when the pin moved.

`tools/runner_deps.sh` clones both releases too, for the hosts that run the
suite with no network. Moving a pin means running it again on each of them
([runner-suite.md](runner-suite.md#filling-it)).

## Where the records are

devagent keeps an issue's records in `<planning directory>/<issue>/`
(`scripts/lib/config.sh:506-511`), where the planning directory is the
site's `devdoc_dir` and `<issue>` is a leaf's `issue:` value. An **issue
folder** may hold three records: `STUCK`, `checklist.md` and `imPlan.md`.

`read_site_records(roots, planning_dir, *, site=None, stuck_listed=frozenset(),
stuck_newer_than=None)` lists the planning directory's direct subfolders and
reads each one that holds at least one of the three, keyed by its name
exactly as on disk. It does not descend further, so captures and other
folders holding none of the three are left out. It reads each folder's
`STUCK` and `checklist.md` and never opens `imPlan.md`: a plan its listing
shows as a plain file is `listed`. A `STUCK` marker the portfolio JSON
documents is `listed` too, under the rules in
[Documented STUCK markers in a build](#documented-stuck-markers-in-a-build).
A folder holding only `imPlan.md` is kept. A subfolder that cannot be
listed is kept, with all three records `unreadable`: it is not known to hold
none of them, so the reader fails closed.
`read_issue_records(roots, issue_dir, *, site=None)` reads one folder, all
three records, the plan included. Both read through the run's roots under
the `devdoc_dir` key
([config reference](config.md#where-a-build-may-read-and-write)).

### Plans in a build

The site read opens no plan (#171): a full build reads several hundred issue
folders, and only the warm-up list needs a plan's text, for a few of them. A plain
`imPlan.md` the folder's listing shows is `listed`, never `absent`, so no
caller can take an unread plan for a missing one; a plan that is a link or
not a file is `unreadable` with its reason, as before, decided by the
listing alone. A caller that needs a plan reads that issue folder with
`read_issue_records`. The warm-up list (#33) reads the folders of the shown
day's leaves that way, each once, and no other. The time thieves
(#29) read checklists from the build's records and no plan.

### Documented STUCK markers in a build

The full build gives the site read the folders whose STUCK marker devagent's
portfolio JSON already holds (#202): the issues a read project carries in
`projects[].issues` with a `stuck` whose step and time parse by this page's
grammar ([How `read_stuck` reads a marker](#how-read_stuck-reads-a-marker)).
Such a folder's `STUCK` is `listed`, not opened, when its listing shows a
plain file and the file was not modified in a later whole second than the
document's `generated_at` (the rule `wbs_newer` applies to WBS.md; sample
mode makes no such check). The listing decides whether the marker exists:

- a named folder whose listing shows no `STUCK` gets `absent`, as before;
- a `STUCK` in a folder not named, one newer than the document, and one that
  is a link or not a file are read as before, so the document is never used
  through a link;
- a site that is not matched with a read project (out of date, disagreeing
  with the document, or not compared) names no folder.

This is the site read's rule. The warm-up list (#33) later opens the `STUCK`
of each folder it reads, a documented one too, since it reads whole folders
([Plans in a build](#plans-in-a-build)).

One group of named folders has its `STUCK` opened all the same (#284). The
document gives a marker's kind from schema 1.4 on, and never a question's
options. So the build opens the file of a marker the document calls a
`question`, and of one it gives no kind for. At a lower schema that is every
documented marker. At 1.4 or later devagent gives a null `kind` only for a
file it could not read, with no step or time either, so that marker is not a
named one and is read from disk as before; a null or missing kind beside a
usable step and time is opened to be safe. What the record then holds:

| The document's kind | The file | The record |
|---|---|---|
| given, not `question` | not opened | `listed`, with no reason |
| `question`, or not given | a question | `present`, read from the file |
| not given | not a question | `present`: the document's step, reason and time, with the file's kind and `body` when it names a kind |
| `question` | not a question | `present`, read from the file: the document no longer describes it |
| `question`, or not given | cannot be read | `listed`, with the reason; the fire says what is not known |
| `question`, or not given | gone when it is opened | `absent` |

The freshness check has the WBS.md check's limits
([worksite-page.md](worksite-page.md#the-build-stamp-and-sample-mode)): it
trusts modification times, so a file clock behind the aggregator's, or a
time kept or set into the past (`cp -p`, `touch -d`), can hide an edit, and
then the fire shows the document's step, reason and time with no warning.
With a relative `devdoc_dir` that devagent resolves elsewhere, the folder
the build lists may not be the one devagent read
([config.md](config.md#where-a-build-may-read-and-write)).

A `listed` STUCK carries no value in `BuildResult.records`. The fire
collector takes its marker from the document
([daily-screen.md](daily-screen.md#stuck-markers)), and any other reader of
the build's records must do the same, through
`devagent_records.document_stuck`. Checklists are opened as before: the
phase rows, the parked test and the time thieves read them.
`read_issue_records` still opens all three files. A `--site` build names no
folder: it collects no fires.

### Links

**The record reader follows no link at all.** A subfolder of the planning
directory that is a link (a symlink or a Windows junction) is not read and
is listed in `skipped` with the reason `is a link`, as is any other link in
it that is not a link to a file inside the roots (a dangling link, or a
link out of the roots). A record file that is a
link is `unreadable` with `<name> is a link`, and its target is never
opened. An issue folder given to `read_issue_records` that is itself a link
gives `issue folder is a link`. This is stricter than the rest of Gantry,
which follows a link that stays inside the roots.

A listing's entry data decides only how an entry is reported: every record
file is opened through its own resolved and checked path, so a link there is
refused at the open whatever the listing said. The plan is the one record
the listing alone decides, since the site read never opens it
([Plans in a build](#plans-in-a-build)).

### What only this build machine sees

Gantry reads whatever this build machine's copy of the planning directory
holds. devagent's STUCK writers commit nothing, and `scripts/unstuck.sh:66`
and `scripts/checklist-unstuck.sh:42` delete the file. devagent's cleanup
stages and commits only the paths it owns: the folder of the issue it
cleans up, and `WBS.md` when that has changed (`scripts/cleanup.sh:297`,
`scripts/lib/devdoc-repo.sh:59-72`). So a STUCK marker or checklist change
reaches the planning repository only at the cleanup of its own issue, on
the machine that wrote it; the cleanup of another issue leaves it out. A
STUCK marker written on another machine is invisible here until then, and
devagent never commits one that is deleted before that cleanup. How such
records reach the build machine is outside Gantry. For the lane board alone,
a machine's snapshot brings them ([which copy
counts](live-snapshot.md#which-copy-of-an-issue-counts)); every other page still
sees only the build's own copy. `/devagent:status`
reads a STUCK marker only for each project's active issue, from its own
machine's state (`scripts/status.sh:28-51`); Gantry reads every issue
folder.

## STUCK markers

devagent writes `STUCK` when a step cannot go on. Two writers write the two
shapes below; both mark the step `!` in the checklist first and put
`Created:` last. A third writer, new in devagent 3.5.0, writes an operator
question in a shape of its own
([Operator questions and other kinds](#operator-questions-and-other-kinds)).

`scripts/stuck.sh` marks the step (`scripts/stuck.sh:59`) and writes
(`scripts/stuck.sh:61-69`):

```
Step:        2 draft
Reason:      The harbour crane is waiting for a spare part.
Last good:   step 0 pull
Created:     2026-01-12 09:30
```

`Created:` is local time to the minute with no zone. `Last good:` names the
last done step before the current one, prefixed `step`. At the pin this
writer cannot write a marker without a `Last good:` line: with no done step
before the current one its `last_good` variable is never set
(`scripts/stuck.sh:41`), and the test of it (`scripts/stuck.sh:55`) stops
the script under `set -u` before anything is written.

`scripts/checklist-stuck.sh` marks the step
(`scripts/checklist-stuck.sh:66-70`) and writes
(`scripts/checklist-stuck.sh:72-77`):

```
Step:        2 draft
Reason:      The tide table for the north quay is missing.
Last good:   0 pull
Created:     2026-01-12T09:30:00+00:00
```

`Created:` comes from `date -Iseconds`, with a UTC offset. `Last good:` is
`N name`, or `(none)` with no done step before the current one.

**A reason can run over several lines.** Both writers write the reason as
given. Given a reason of more than one line, each writes the whole file and
marks the step, then exits 1 when its log refuses the message
(`scripts/lib/log.sh:17-19`); the marker stays.

### How `read_stuck` reads a marker

`read_stuck(text)` never raises. It drops trailing blank lines and reads the
**trailer** from the end: the last line, when it is a `Created:` line, is the
key; then the line now last, when it is a `Last good:` line, is the key.
`Step:` is the first line, when it is one. The reason is the first `Reason:`
line left and every line after it, joined with a newline and kept as
written, so a line starting `Created:` or `Last good:` inside a reason is
reason text. Keys are matched with any spaces or tabs after the colon.

It returns `step` (the number), `step_name` (the rest of the `Step:` line, as
written), `reason`, `last_good` (as written, without its key; `None` for no
line and for `(none)`), `created`, `created_format` and `problems`:

| `Created:` value | `created` | `created_format` |
|---|---|---|
| `YYYY-MM-DD HH:MM` | a naive datetime; Gantry never applies a zone, the collector reads it in the build machine's zone | `local_minutes` |
| `YYYY-MM-DDTHH:MM:SS±HH:MM` | an offset-aware datetime | `iso_offset` |
| anything else, a date that does not exist, or no `Created:` line | `None` | `unparseable` |

Problem kinds, each at most once: `stuck_no_step` (no first `Step:` line with
a number of at most nine digits and a name), `stuck_no_reason`,
`stuck_no_created` and `stuck_created_unparseable`. A marker whose text
cannot be parsed at all still reads as present, with its step and reason
`None`: the file's existence is the signal, and the collector fails closed.

**The trailer limit.** A reason whose last line starts `Last good:`, in a
marker with no `Last good:` line of its own, gives that line as the last good
step. Neither of the two writers above can produce such a marker, since both
always write `Last good:` before `Created:`.

### Operator questions and other kinds

devagent 3.5.0 adds `scripts/hold.sh` (mtibbits/devagent#962), which stops a
step on a question for the operator. It writes a third STUCK shape, whose
first line names its kind, and parks the issue another way. Later releases
write other kinds with the same header, such as `watchdog`. Gantry reads
them all (#284), except for the held park, which stays a limit (below).

**The header.** `scripts/hold.sh` writes `Kind:        question` first, then
the four header lines the other writers write
(`scripts/lib/question-actions.sh:177-178`):

```
Kind:        question
Step:        2 draft
Reason:      Two berths fit the plan.
Last good:   0 pull
Created:     2026-01-12T09:30:00+00:00
```

`read_stuck` reads a marker this way when its first line is `Kind:` with a
value. Every other marker, one with a `Kind:` line further down included, is
read by its trailer, as above. The header ends at the first blank line or
the first line that starts `## `. Each key is one line of it: the first with
a value counts, stripped of spaces and tabs. The fields, the forms of
`Created:` and the problem kinds are the ones above. The marker also gets
its `kind`, and its `body`: the text after the header, without the blank
lines at both ends. For a kind other than `question`, that text is all
Gantry keeps of it.

**A question's parts.** A blank line follows the header, then the sections
`## Question`, `## Impediment`, `## Options`, `## Evidence` and
`## How to answer`. An option is one line, with at most one tag:

```
- `north` (recommended) [grant: improve +1] Berth the crane on the north quay.
```

A question gets these fields as well:

- `question`, `impediment` and `evidence`: the section's text, or `None`.
- `options`: each option's `id`, `text`, `tags` (name and value pairs) and
  whether it is `recommended`, in file order.
- `number`: the question's number as written (`01`), from the
  `/devagent:answer` line under `## How to answer`.
- `answered`: whether the file holds a `## Answer` line. devagent 5.0.0 adds
  `scripts/answer.sh`, which writes the answer into the marker and then moves
  the file out of the way. So an answered question still in place is an
  answer that stopped part way, and the script's `--finish` completes it.

Each section is read on its own. A damaged one is named in `problems`, after
the header's, and costs only itself; its text is still in `body`:

| Problem | When |
|---|---|
| `question_no_question`, `question_no_impediment`, `question_no_options`, `question_no_evidence` | the section is missing or empty |
| `question_section_repeated` | a section, or `## Answer`, appears twice; the first counts |
| `question_unknown_section` | another `## ` heading |
| `question_option_malformed` | a line under `## Options` that is not an option, or an id used twice; the other options are kept |
| `question_no_recommended`, `question_many_recommended` | there are options, and none or more than one is recommended |
| `question_no_number` | no line under `## How to answer` gives the number |
| `question_answer_damaged` | the text after `## Answer` has no value for `Option:`, `Text:`, `Answered:` or `By:`, or has one for `Done:`; or its option is not one of the question's, unless an option line is malformed or `## Options` is repeated; or it has neither an option nor a text. `--finish` refuses such an answer |

The fires use the number and whether the question is answered
([daily-screen.md](daily-screen.md#stuck-markers)). The Do list on the daily
page shows the other parts, and `body` when a part could not be read.

**The held park.** `scripts/hold.sh` marks the step's row `?`
(`scripts/hold.sh:207`) and parks the issue, and for an issue whose STUCK is
a question `scripts/park.sh:94` marks no row `P`: the `?` row stays. So
`read_checklist` gives `parked` false for a held issue, with the `?` row as
its `next_step`; the park is only in the machine's own state, which Gantry
does not read.

No fixture recipe runs `hold.sh`: the question markers in the unit tests and
in the sample are written by hand to the cited layout.
`tests/test_question_contract.py` runs the real `hold.sh` of both pinned
releases, and the `answer.sh` of the later one, and reads back what they
write.

## Checklists

A step line matches devagent's pattern
`^- \[(.)\][[:space:]]+([0-9]+)\.[[:space:]]+([A-Za-z][A-Za-z0-9_-]*)`
(`scripts/lib/checklist.sh:68`); the name is that token only, so text after
it is not part of the name. The seven glyphs are space (pending), `x` (done),
`-` (skipped), `!` (stuck), `~` (in progress), `?` (blocked outside) and `P`
(parked) (`scripts/lib/checklist.sh:326-331`).

A checklist holds one block per **revision**. The **active block** is every
line after the last line starting `## Revision `, or the whole file with
none (`scripts/lib/checklist.sh:77-79`). Revision blocks reuse step numbers.
The `Active revision:` header is not read.

`read_checklist(text)` never raises and returns:

- `next_step`: the first step in the active block whose glyph is not `x` or
  `-`, as `Step(number, name, glyph)` (`scripts/lib/checklist.sh:133-155`
  calls it the current step); `None` with `all_done` true when every step
  there is done or skipped and there is at least one.
- `parked_step`: the first `P` step in the active block, else the first in
  the file, else `None` (`scripts/lib/checklist.sh:382-399`, the rule
  devagent's resume uses at `scripts/resume.sh:53-56`); `parked` is
  `parked_step is not None`. `scripts/park.sh:99` marks the current step `P`,
  unless the issue's STUCK is an operator question
  ([Operator questions and other kinds](#operator-questions-and-other-kinds)),
  and `scripts/park.sh:110` records the park in the machine's own state,
  which Gantry does not read.
- `stuck_step`: the first `!` step, by the same rule.
- `shows_progress`: true when any step in the whole file is `x` or `~`, the
  rule devagent's WBS update uses to set a leaf to `~`
  (`scripts/lib/wbs-tracker.py:172`, `scripts/lib/wbs-tracker.py:201`).
- `revision`: the number in the last `## Revision ` heading, or `None` with
  no heading or a number of more than nine digits.
- `problems`: `checklist_no_steps` (no step line in the file; `all_done`
  false), `checklist_active_block_empty` (steps exist but none after the
  last heading, where devagent itself stops; `next_step` `None`, `all_done`
  false) and `checklist_bad_glyph` (a step glyph outside the seven,
  reported once).
- `steps`: every step of the active block, in file order, as `Step`s, a
  step with a bad glyph included; `()` when the active block has none.

The same function reads a working-copy file and a committed version passed
in as text: the time thieves (#29) read each WIP leaf's committed checklist
through it.

### The log

devagent adds one line to the `## Log` section for each thing it does:
`- <time>  <step>: <message>` (`scripts/lib/log.sh:24`). It adds each at the
section's end and changes no line that is there
(`scripts/lib/log.sh:35-58`), so of two copies of one checklist, the one whose
log holds the other's lines and more is the newer ([which copy
counts](live-snapshot.md#which-copy-of-an-issue-counts)). The time is the
writer's local time to the minute, with no zone.

`read_log(text)` never raises. It returns one `LogEntry` for each line that is
not blank in a section whose heading starts `## Log`, up to the next line that
starts `## `, in file order:

- `text`: the line as written.
- `at`: its time, with no zone; `step`: the text before the first colon after
  it; `message`: the rest.

A line of another form, such as one written by hand, is still an entry: only
its `text` is set. A time that does not exist, such as `2026-02-30 09:30` or
`24:00`, gives `at` `None`, and the step and the message are read all the same.
A build reads the log only for the lane board.

**A merge that waits.** When devagent's merge step cannot merge yet, it leaves
its row at `?` and logs why, in one of two forms: `waiting (<rule>): <reason>`
(`scripts/mergemr.sh:143`), whose rule is a number, `read` or `gate`, or, when the
merge was accepted and the pull request is still open, `merge accepted <url> ...`
(`scripts/mergemr.sh:741-742`), which is rule 19. `gate` is a merge gate that is
open or that devagent cannot read. devagent writes it since commit 0dc06392
(mtibbits/devagent#911), which is in no release up to 6.0.0. It logs a repeated
wait only when the text changes. [lane-board.md](lane-board.md#what-needs-you) says which
rules wait for a person.

**The pull request's number.** devagent's ship step logs `ship: MR <address>`,
with ` — <note>` after it when it was given one (`scripts/ship.sh:359`).
`gantry.devagent_commands.ship_number` reads the number from the last `ship`
line, whose message must match
`MR https?://(?:(?!://)\S)+/(?:pull|merge_requests)/([0-9]{1,9})(?:\s.*)?` as a whole. A
last `ship` line of any other form gives none, even when it holds an address,
since that can be another pull request's. So no number does not mean that there
is no pull request.

## Plans

devagent's plan template puts tasks under `## Tasks` as `- [ ] Task N` lines
(`templates/imPlan_template.md:30-33`), and a dispatched plan carries two
provenance lines (`context:` and `model:`) above its H1
(`templates/imPlan_template.md:1-2`). Real plans also use `Task N` headings
and numbered lists.

`read_plan(text)` never raises. It takes the `## Tasks` section, from the
first `## Tasks` line to the next line starting `## `, and looks at lines
starting in column 0 of three **task shapes**: a check box (`- [ ] text`,
ticked by `x` or `X`), a `Task N` heading (`##` to `####`, then `Task`, space
and a digit, so `### Task ordering` is not one) and a numbered item (`1.` or
`1)`). **The first task-shaped line in the section fixes the shape**, and
only lines of that shape are tasks: check-box steps under `Task N` headings
are not tasks, and neither are numbered steps under them.

| `shape` | When | `next_task` | `marks_done` |
|---|---|---|---|
| `checkbox` | the first task line is a check box | the first unticked line's text, or `None` when all are ticked | true when any line is ticked |
| `headings` | the first task line is a `Task N` heading; or no `## Tasks` section, or one with no task line that a level-2 `## Task N` heading ends, and a `Task N` heading anywhere | the first heading's text | false: these plans do not mark tasks done |
| `numbered` | the first task line is a numbered item | the first item's text | false |
| `unrecognised` | a `## Tasks` section with no task line, problem `plan_tasks_unrecognised` | `None` | false |
| `none` | no `## Tasks` section and no `Task N` heading | `None` | false |

Task text is one line, kept as written; trimming for display is the page's
job. The provenance lines need no special case. **The fence limit:** code
fences are not interpreted, so a task-shaped line inside a fenced block in
the section counts.

## Text rules

Every reader takes text. A leading byte-order mark is dropped, lines are
split on line feed only, and one carriage return at a line's end is dropped,
so a CRLF file reads like its LF form. U+2028, U+2029 and other characters
are kept inside a line. Every digit run read as a number is at most nine
ASCII digits; a longer one is never an error. In a STUCK `Step:` line it
gives `stuck_no_step`; a checklist row or `## Revision` heading holding one
is not read as a step or a revision, with no problem recorded. Reasons, step
names, task text and folder names are returned byte for byte: escaping
happens once, where a page renders them.

## Files and reasons

`read_issue_records` returns the folder's name and a `Record` per file, with
`status` `present` (and the parsed value), `absent`, or `unreadable` (and a
reason). `read_site_records` gives the same, except that a plain plan file,
and a documented STUCK marker, is `listed`, with no value and no reason: it
was not opened. A documented marker the build had to open and could not read
is `listed` too, with the reason
([Documented STUCK markers in a build](#documented-stuck-markers-in-a-build)).
A STUCK marker with unparseable text is still `present`. No reason holds a path:

| Case | Reason |
|---|---|
| a record file that is a link | `<name> is a link` |
| a record file that is not a regular file | `<name> is not a file` |
| a record file that cannot be read | `<name> cannot be read: <error>` |
| a record file deleted between the listing and the read | none: it is `absent` |
| a record file that is not UTF-8 | `<name> is not valid UTF-8 at byte <offset>` |
| the issue folder is missing (all three records) | `issue folder does not exist` |
| the issue folder is not a directory | `issue folder is not a directory` |
| the issue folder is a link | `issue folder is a link` |
| the issue folder cannot be listed, or is outside the roots | `issue folder cannot be read: <error>` |

`<error>` is the operating system's own text, or the roots refusal, or
`unknown error` when there is none. `read_site_records` returns `status`
`read`, or `not_read` with a reason, the records by folder name, and
`skipped`:

| Case | Reason |
|---|---|
| the planning directory is missing | `planning directory does not exist` |
| the planning path is not a directory | `planning directory is not a directory` |
| it cannot be listed, or is outside the roots | `planning directory cannot be listed: <error>` |
| a link that is not a link to a file inside the roots (in `skipped`) | `is a link` |

## The capacity declaration

devagent's config may declare the operator's capacity for a week
(mtibbits/devagent#743): a shared `[capacity]` table and, for any project,
a `[project.<name>.capacity]` table. Gantry plans the week from it
([week-plan.md](week-plan.md#declared-capacity-from-devagent), #39). It is
a config format, not a per-issue record, and a module of its own reads it:
`gantry/capacity.py`, through the same confined TOML read as the site list.
`gantry build` runs no devagent command.

The tables, their rules and devagent's reader of them exist since devagent
3.4.0, the first release that has them; the pin's release,
`devagent--v3.5.0`, has them. There `scripts/capacity.sh` is the reader's
command, `scripts/lib/capacity.py` holds every rule, the document and the
text, and devagent's `docs/configuration.md` states them under "Capacity".
This section cites no source line: the agreement test below holds Gantry
to that reader.

`gantry/capacity.py` is a port of those rules, not a paraphrase of them:
the rule strings, the order of the lines, one line per key, which rule an
invalid value switches off, the pool sums and the token rounding are
devagent's. A change there follows a change in devagent, never the
reverse.

### The keys

In `[capacity]`, every key but `operator_hours_per_agent_hour` is required:

| Key | Type | Range | Default | What Gantry does with it |
|---|---|---|---|---|
| `operator_hours_per_week` | number | `0 < x <= 168` | required | the week's attention hours, laid on the portfolio file's weekdays |
| `lane_hours_per_week` | number | `0 < x <= 168` | required | a lane's day: these hours over the week's working days |
| `max_lanes` | integer | `1 <= x <= 9007199254740991` | required | the lanes of each working day |
| `tokens_per_week` | integer | `0 < x <= 9007199254740991` | required | the token budget, with the two keys below: shown, never scheduled |
| `tokens_per_window` | integer | `0 < x <= 9007199254740991` | required | the token budget |
| `windows_per_week` | number | `0 < x <= 33.6` | required | the token budget |
| `operator_hours_per_agent_hour` | number | `0 <= x <= 9007199254740991` | none | every site's declared ratio; one above 24 is not used |

In `[project.<name>.capacity]`, every key is optional:

| Key | Type | Range | Default | What Gantry does with it |
|---|---|---|---|---|
| `priority` | integer | `1 <= x <= 9007199254740991` | `5` | checks it; the plan does not use it |
| `max_lanes` | integer | `1 <= x <= 9007199254740991` | none | checks it, against `capacity.max_lanes` too; the plan does not use it |
| `paused` | boolean | none | `false` | `true` pauses the site: none of its leaves is planned |
| `deadline` | date | none | none | checks it; the plan does not use it |
| `reserve_operator_hours_per_week` | number | `0 <= x <= 9007199254740991` | none | checks it, and its sum over the unpaused projects; the plan does not use it |
| `reserve_tokens_per_week` | integer | `0 <= x <= 9007199254740991` | none | checks it, and its sum over the unpaused projects; the plan does not use it |

`integer` is a TOML integer: `3.0` and `true` are wrong types. `number` is a
TOML integer or float, never a boolean, and one that is not finite (`nan`,
`inf`) is out of range. `date` is a TOML local date, or a string that is
exactly `YYYY-MM-DD` in ASCII digits and names a real day; a date-time is a
wrong type. Where a number has no upper bound of its own, the bound is
2^53 − 1, which is 9007199254740991.

### The lines

A broken rule is one line, `capacity: <where>: <rule>`, and one such line
makes the whole declaration invalid: Gantry then uses nothing it declares.
`<rule>` is one of sixteen strings. They are devagent's contract, and Gantry
writes them as devagent does:

```
missing required key
wrong type: expected number
wrong type: expected integer
wrong type: expected boolean
wrong type: expected date
wrong type: expected table
out of range: 0 < x <= 168
out of range: 1 <= x <= 9007199254740991
out of range: 0 < x <= 9007199254740991
out of range: 0 < x <= 33.6
out of range: 0 <= x <= 9007199254740991
not a calendar date
exceeds capacity.max_lanes
[capacity] table missing
reserve_operator_hours_per_week sum exceeds capacity.operator_hours_per_week
reserve_tokens_per_week sum exceeds the effective weekly token budget
```

- A required key that is absent is `missing required key`.
- A value of the wrong type is `wrong type: expected` and its key's type. A
  `capacity` that is not a table, shared or a project's, expects `table`.
- A number outside its key's range is `out of range:` and that range.
- A `deadline` string that names no real day is `not a calendar date`.
- A project's `max_lanes` above the shared one is
  `exceeds capacity.max_lanes`, whether or not the project is paused.
- A project's capacity table in a config with no `[capacity]` table is
  `[capacity] table missing`.
- The last two are the pool rules, and their `<where>` is `pool`. The
  hours rule: the unpaused projects' reserved operator hours add up to more
  than `operator_hours_per_week` plus 1e-9. That fixed tolerance takes up
  binary rounding, so reservations that fill the hours exactly pass. The
  token rule is strict: their reserved tokens, whole numbers, add up to
  more than the effective weekly token budget.

The lines come in devagent's order: the shared table's keys in the order
above, then each project in file order with its keys in the order above,
then `pool`. A key gets at most one line, and a pool rule runs only when
every value it reads is valid.

`<where>` is the dotted path of the key, such as `capacity.max_lanes`. A
part that matches `[A-Za-z0-9_-]+` in full is written bare. Any other part
is written as a JSON string, its non-ASCII characters kept as they are:
`project."my proj".capacity.priority`, `project."a.b".capacity.paused`. So
a name that holds a line feed stays on one line in Gantry's own lines
(devagent's reader does not read such a project; see the project list
below). A line reaches the week
view as plain text, through the page's safe render path.

### Warnings

A key devagent does not know is a warning, not a violation:
`capacity: warning: <where>: unknown key (ignored)`. Gantry mirrors it. The
key is ignored, the declaration stays valid, and the line is a
`capacity_unknown_key` entry of the plan's report. Warnings follow the
violations: the unknown keys of `[capacity]` in file order, then each
project's.

devagent's reader writes one more warning, which Gantry does not mirror:
`capacity: warning: project.<name>: only key is capacity (misspelled project name?)`.
Such a project has no `devdoc_dir`, so Gantry already lists it as a site it
cannot build (#7), and adds no line of its own.

### The document and `capacity_schema`

For a config that breaks no rule, devagent's reader prints a JSON document.
With a violation it prints none. The document's `capacity_schema` is
`"1.0"`, and that is the version Gantry's port implements. It has six
fields: `capacity_schema`; `declared`, whether the config has a
`[capacity]` table; `token_unit`, which is
`weighted_input_token_equivalents`; `shared`; `effective_tokens_per_week`;
and `projects`. The effective weekly token budget is the smaller of
`tokens_per_week` and `tokens_per_window` × `windows_per_week`, that
product rounded half up to whole tokens. Its `binding` names the term that
sets it: `tokens_per_week`, on a tie too, or
`tokens_per_window_x_windows_per_week`.

Gantry never reads that document: it reads the config. It can write the
same document from its own reading (`document_text` in
`gantry/capacity.py`), which is how the two readers are compared. The plan
records the schema as its `capacity.capacity_schema` whenever the config
sets a `capacity`, shared or a project's, valid or not.

### The agreement test

`tests/test_capacity.py` holds the port to devagent's reader. For each
fixture config under `tests/fixtures/capacity/config/`, the one with
hostile project names included, it runs devagent's own
`scripts/capacity.sh` from the checkout that `GANTRY_DEVAGENT_DIR` names, a
checkout of the release `tests/devagent.pin` names, and has Gantry read the
same file. For every fixture but one
([The project list](#the-project-list)) it compares devagent's standard
output with Gantry's document byte for byte, so `20` against `20.0`, the
key order and `capacity_schema` are all seen. It compares devagent's
violation lines and its unknown-key warnings with Gantry's, as bytes too.
The fixtures are fictional and written by hand: none stores devagent's
output. The test skips, warns and fails by the contract test's rules
([Fixtures and the contract test](#fixtures-and-the-contract-test)).

### The project list

One fixture, with a project named `a.b`, is read differently on purpose.
Gantry takes the projects from the config itself: every key of `[project]`
whose value is a table, in file order, whatever its name. devagent's reader
takes them from devagent's own project list, which holds only a name it
prints as one `project.<name>` line: it leaves out a name with a dot or a
line feed in it, and the empty name, so such a project's capacity table gets
no line from devagent and no place in its document. Gantry reads it like any other.
`[project."a.b".capacity]` with `paused = true` pauses the site `a.b` in
Gantry's plan, and a broken rule in that table makes the declaration
invalid for Gantry, though devagent's reader accepts the config. A test
pins the difference.

## Config, state and dependencies

`gantry snapshot` and `gantry machine-serve` alone read devagent's state files
(#279). The module that does is
`gantry/devagent_state.py`, and `test_state_formats_of_devagent` holds it to
devagent's own writers at both pinned releases. devagent's folder is `DA_HOME`
when that is not empty, else `.claude/devagent` in the home folder
(`scripts/lib/paths.sh:9-11`).

**`config.toml`.** Of each `[project.<name>]` table, `source_dir`, `devdoc_dir`
and `worktree_root`. With no `worktree_root`, or an empty one, a project's
worktrees are in `<source_dir>-wt` (`scripts/lib/config.sh:50-54`).

**`state/<project>.toml`.** What is in work on this machine. A file that does
not exist means nothing is.

- `active_issue` is the active issue, and an empty string is none.
- Each key of `[parked]` is a parked issue (`scripts/lib/state.sh:388-392`).
  Each key of `[displaced]` is one that a pull or a resume parked to make room
  (`scripts/lib/state.sh:411-415`). Gantry reads both as parked.
- `worktree_path` and `spike_worktree_path` are kept for each issue, in its
  `[context.<issue>]` table. A key there counts, even when it is empty. Without
  it, the top-level value is the active issue's, and any other issue has none
  (`scripts/lib/state.sh:169-172`).
- An issue's id holds letters, digits, `_` and `-` only
  (`scripts/lib/state.sh:189-194`).

**`state/<project>.depends.toml`.** One table per issue that waits, whose
`depends_on` lists what it waits for (`scripts/lib/depends.sh:3-5`), as
`<issue>` or `<project>:<issue>`. Gantry copies each entry as written.

One entry of a wrong shape is left out and the rest is kept, and the snapshot
says that the part was not fully read. On Windows, devagent's scripts run in
Git Bash and may record a folder in its spelling, where the drive is a first
folder of one letter. Gantry reads that letter as the drive, on Windows only.

### Two lines of `next.sh`

`gantry snapshot` and `gantry machine-serve` take two more things from
devagent, out of a session's
[transcript](live-snapshot.md#what-a-transcript-tells): two lines that
`scripts/next.sh` prints when the session runs it. Its module is
`gantry/claude_transcripts.py`, and `test_next_lines_at_both_pins` holds it to
both pinned releases.

- `dispatch: <project>/<issue> — step <n> (<name>), …` hands over a step
  (`scripts/next.sh:428`). It names the project and the issue the session works
  on. devagent 3.5.0 and 5.0.0 print the same line.
- `PHASE BREAK before step <n> (<name>): …` ends a chain
  (`scripts/next.sh:381`). The step's number must be from 1 to 99, and its name
  1 to 40 letters, digits and hyphens. Any other is dropped, and the snapshot
  says that a step was not read.

Only the output of a command that runs `next.sh` counts. Nothing else on
either line is kept.

## The commands Gantry shows

Gantry shows commands for you to run, and runs none itself. Each is built in
`gantry/devagent_commands.py`, from this list only. `<number>` is the digits of
the issue's id.

| Command | For | Oldest release |
|---|---|---|
| `/devagent:answer <project> <issue> <NN> <option-id>` | answering a held question | devagent 5.0.0 |
| `/devagent:answer <project> <issue> <NN> --finish` | finishing an answer that stopped part way | devagent 5.0.0 |
| `/devagent:mergemr <project> <issue>` | running a merge step again | devagent 3.0.0 |
| `/devagent:where <project>` | seeing which issue a session is on | devagent 1.0.0 |
| `/clear` | starting the next phase | Claude Code's own |
| `/devagent:next <project> --auto` | going on | devagent 1.0.0 |
| `DEVAGENT_ACTIVE_PROJECT=<project> DEVAGENT_ACTIVE_ISSUE=<issue> claude` | opening a session pinned to an issue | both variables devagent 1.0.0; `claude` is Claude Code's own |
| `/devagent:pull <project> <number> --origin` | starting a new issue of the origin's tracker | devagent 3.1.0 |
| `/devagent:pull <project> <number> --fork` | starting a new issue of the fork's tracker | devagent 3.1.0 |
| `/devagent:resume <project> <issue>` | going on with a parked issue | devagent 1.0.0 |

Each part must match its pattern as a whole. When one does not, there is no
command, and the message names the part and never its value.

- The project: `[A-Za-z0-9][A-Za-z0-9_.-]*`.
- The issue: `[A-Za-z][A-Za-z0-9_-]{0,63}`. It starts with a letter, because some
  devagent commands read a bare number as an issue's number.
- The question's number, `<NN>`: `[0-9]{2,4}`.
- The option's id: `[a-z0-9][a-z0-9-]{0,31}`.
- The issue to pull: `Issue-([0-9]{1,9})` for `--origin` and
  `Issue-Fork-([0-9]{1,9})` for `--fork`. These are devagent's usual folder
  prefixes. An issue of a project that has others gets no `pull` command, unless
  its ids have one of these two shapes.

`/devagent:next` takes no issue at the releases above: it goes on with the one
that the session is on. A session opened with the two variables is on the issue
they name, unless the project folder's own Claude settings set them too, since
those can win. `/devagent:where` shows which issue it is.
`tests/test_command_contract.py` runs each devagent command at the release that
`tests/devagent-latest.pin` names.

## Fixtures and the contract test

The STUCK and checklist fixtures under
`tests/fixtures/devagent_records/written/` are written by devagent's own
scripts, never by hand. `tools/devagent_record_fixtures.py` runs seventeen
recipes (`checklist-init.sh`, `checklist-mark.sh`, `stuck.sh`,
`checklist-stuck.sh`, `park.sh`, `resume.sh` and `revise.sh`) against a
devagent checkout at the pin, each in a throwaway devagent home with one
configured project and no network. It replaces every timestamp with a fixed
one in the writer's own form (`2026-01-12T09:30:00+00:00` or
`2026-01-12 09:30`), so the fixtures still parse `created`, and writes a
`provenance.json` beside each folder naming the pin, the devagent commit and
version, the writer and its steps. Three recipes expect exit 1: the two
multi-line reasons, which must still leave a marker, and `stuck.sh` at step
0, which must leave none. The edge cases the writers cannot produce are
derived from these fixtures inside the tests. The plan fixtures
(`tests/fixtures/devagent_records/plans/`) are hand-written to the template
and the shapes above.

To regenerate, with a devagent checkout at the pin (a clone, so the commit
is known; for an extracted archive pass `--commit`):

```
python3 tools/devagent_record_fixtures.py --devagent <checkout>
python3 tools/devagent_record_fixtures.py --devagent <checkout> --samples samples
python3 tools/devagent_record_fixtures.py --devagent <checkout> --check
python3 tools/sample_portfolio.py --fixtures --devagent <checkout>
python3 tools/sample_portfolio.py --fixtures --check --devagent <checkout>
python3 tools/update_expected_leaves.py --devagent <checkout>
python3 tools/update_expected_leaves.py --check --devagent <checkout>
python3 tools/week_plan_trees.py --devagent <checkout>
python3 tools/week_plan_trees.py --check --devagent <checkout>
```

A pin move regenerates all of these in one change, because each records the
pin and a test holds it equal to `tests/devagent.pin`:

- `tests/fixtures/devagent_records/written/`, each folder's record files and
  its `provenance.json`, and the copies under `samples/<site>/` (each
  recipe names its site; `--samples` takes the samples root, the folder that
  holds `gantry.sample.toml`, and refuses any other): the first two
  commands.
- `tests/fixtures/portfolio/written.json` and
  `tests/fixtures/portfolio/provenance.json`: devagent's portfolio JSON over
  Gantry's `WBS.md` fixtures; `tests/fixtures/portfolio/samples.json` and
  `tests/fixtures/portfolio/samples_provenance.json`: its document over
  `samples/`, which the sample-site unit tests read, and the hash of each
  input (`tools/sample_portfolio.py --fixtures` writes all four).
- `tests/fixtures/expected_leaves/`: the six sample snapshots and the 20
  under `fixture/` (`tools/update_expected_leaves.py`). Run it after the
  line above, since the fixture snapshots are read from `written.json`.
- `tests/fixtures/week_plan/trees.json`: devagent's reading of every tree
  the week-plan tests install, with the pin and the hash of each input
  (`tests/test_site_builder.py` holds both to the tree).
  `tools/week_plan_trees.py` writes it (the last two commands above), and
  leaves out the `actuals_unavailable` entries, whose messages would carry
  the throwaway devagent home's absolute path. It runs the aggregator
  itself, so its place in the order does not matter.
- The fixture snapshots and the tests that quote a report message: three
  of the reader's rules key on devagent's message text (a near miss's
  `WBS.md line N: ` text, the `depends_on '<entry>'` a `dep_unresolved` is
  about, a `dep_cycle`'s members). The `dep_unresolved` rule only decides
  whether devagent's entry is suppressed or shown: Gantry's `unresolved_ref`
  comes from its own pass (#203), and a reworded message leaves it in place
  and shows devagent's entry beside it. All three fail soft, as a shown
  entry, so a reworded message changes no page silently:
  `update_expected_leaves.py --check` reddens and names each snapshot it
  moved (#12). The fires key
  on one more (#204): an `unknown_meta_key` entry's key, read from
  devagent's `unknown metadata key '<key>'` (`scripts/lib/portfolio.py:1118`).
  A reworded message fails closed, as an unread line on the site's P0 and
  STUCK statuses; the contract test's cite row and the fires test of
  `written.json`'s nesting line 10 redden.
- The cause of unavailable actuals (#25): from devagent's schema 1.6
  Gantry reads the entry's `cause` when present (devagent #1271, read since
  #260), and the message only for an entry without one; below 1.6, and for
  such an entry, it is another dependence on message text, and not the
  reader's. Below 1.6 the strategic page says why
  devagent's actuals file was unavailable in one word, read from the fixed
  text of devagent's `actuals_unavailable` message: the file's path, then
  one of four wordings, `ACTUALS_MISSING`, `ACTUALS_UNREADABLE`,
  `ACTUALS_UNUSABLE` and `ACTUALS_STALE` in devagent's
  `scripts/lib/portfolio.py`
  ([strategic-page.md](strategic-page.md#when-there-are-no-actuals)). So
  those four wordings are a format Gantry depends on. A message in none of
  them reads `unreadable`, which fails soft but would name the wrong
  cause, so two tests that need a checkout hold the wordings at the pin:
  `test_actuals_message_is_the_tags`
  (`tests/test_portfolio_equivalence.py`) holds the test builder's copies
  equal to the release's four texts, and
  `test_causes_match_the_pinned_aggregator` (`tests/test_actuals.py`) runs
  the pinned aggregator over a home whose `actuals.json` is absent, not
  JSON, of another version and eight days old, and requires every entry
  of each run to read `missing`, `unreadable`, `invalid` and `stale` in
  turn. A release that rewords one of the four reddens them at the pin
  move, before any page names the wrong cause. Both tests hold the floor
  pin's pre-1.6 texts; they move when the floor moves to a release that
  writes 1.6, tracked in #268.

A pin move also re-runs the build-side differential that #195's and #197's
pull requests describe, since the build-side test source
`tests/helpers_portfolio.py` models devagent's reading by hand and no gated
test re-checks it (`tests/fixtures/week_plan/trees.json` is devagent's own
reading, re-checked by the gated `test_stored_trees_regenerate`, #206). #195's
`verify_plugin.py` runs as published. Its `differential.py` and #197's
`differential197.py` run with the small changes #213's pull request
records, since #12 removed two names they used (`build.read_wbs`,
`ue.diff_snapshots`). #197's `cyclecheck197.py` compared against the
stopgap reader #12 deleted and no longer runs.

[worksite-page.md](worksite-page.md#reading-devagents-portfolio-json)
describes the portfolio fixture, the snapshots and their tests.

The writers need devagent's own toolchain: bash, awk, sed, `mktemp`, GNU
`date -Iseconds`, GNU `chmod --reference` (`scripts/lib/log.sh:60`) and
`python3` 3.11 or later; the tool checks each first and exits 2 naming the
one missing. A devagent host trust policy must not be installed on the
machine, since the writers would consult it; the tool asks devagent's own
lookup and refuses. On Windows it runs under Git Bash.

**The contract test** (`tests/test_devagent_contract.py`) regenerates every
fixture from the checkout named by `GANTRY_DEVAGENT_DIR`, masks the
timestamps on both sides, and compares them byte for byte. A difference
fails naming the fixture, the script that wrote it and the first differing
line. It also checks that the plan template still lists check-box tasks
under `## Tasks`, and that each devagent line this page cites still holds
the text it is cited for. Locally it skips when `GANTRY_DEVAGENT_DIR` is
unset or is not a devagent checkout, and warns when the checkout's
`plugin.json` version differs from the pin's, naming both; with `CI` set
each of these fails the run. On Windows it always skips with the reason
"needs devagent's own toolchain (bash and GNU coreutils)". Every CI leg
clones devagent at the pin and checks the tag's commit against the
fixtures' `provenance.json`, because the test workflow has no conditional
steps; only the Ubuntu legs run the test.

## What comes from the portfolio JSON

Gantry has asked devagent for a per-issue stuck flag and next-step field in
its portfolio JSON (mtibbits/devagent#725, emitted by mtibbits/devagent#726).
devagent writes them, as each issue's `stuck`, `checklist`, `next_step` and
`next_step_number` under `projects[].issues`, and Gantry reads them (#202).
Gantry reads that JSON for every site's nodes (#12). The portfolio reader
(`gantry/portfolio_json.py`) reads the document's nodes and report and, of
its per-issue entries (`projects[].issues`), each issue's `actuals` (#213),
of which it also reads `time.agent_busy_s`, `time.kinds` and
`tokens.by_model` where they are present (#235; the rules are in
[worksite-page.md](worksite-page.md#reading-devagents-portfolio-json)); it
reads their `stuck`, `checklist`, `next_step` and `next_step_number` too.
Using them, and narrowing this module's adapter, is mtibbits/gantry#202, a
follow-up issue filed from #12. The callers' types do not change shape when
a source moves.

Each field's source, when the document carries the issue (a read project's
entry with all four keys, not refused) and the folder's listing agrees with
it, and otherwise:

| Field | Source when the document carries it and the listing agrees | Source otherwise | Why |
|---|---|---|---|
| whether the issue holds a STUCK | the folder's listing | the folder's listing, then the file read from disk | the listing is read at build time; the document can be older |
| the STUCK step, reason and time | the document's `stuck` | the `STUCK` file, read from disk | one reader per fact; a marker changed after the document, a link, or one whose step or time does not parse is read from disk, and so is a question, whichever the document says ([Documented STUCK markers in a build](#documented-stuck-markers-in-a-build)) |
| a STUCK's kind | the document's `stuck.kind` from schema 1.4 on, else the `STUCK` file | the `STUCK` file | a document at a lower schema does not carry it |
| a question's number, sections, options and answer | the `STUCK` file | the `STUCK` file | the document does not carry them (#284) |
| the checklist's state and next step | read (`checklist`, `next_step`, `next_step_number`), provisional, used by no build output | not read | the warm-up list (#33) reads the checklist file itself; `absent` also covers an issue devagent refused and a folder or checklist it could not read |
| the phase row (the steps and their glyphs) | the checklist | the checklist | the document carries only the next step, not every step a row shows |
| the parked state | the leaf's glyph and the checklist | the same | the pinned release's document has no `parked` (devagent writes it from 4.0.0) |
| checklist progress | the checklist | the checklist | the document does not carry it |
| the plan's next task | `read_issue_records` only (#171) | the same | the site read opens no plan; the warm-up list (#33) reads those of the day's tasks |

The parked state, whether a checklist shows progress, and the plan's next
task stay with this module unless devagent emits them too.
