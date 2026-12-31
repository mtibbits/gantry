# The worksite page

A worksite page shows one site's work: its leaves, the links between them,
their priorities, a schedule across agent lanes, and what Gantry could not
use. `gantry build --config FILE` writes every site's page and the index,
and `--site NAME` writes one site's page
([Every site and the index](#every-site-and-the-index)). This document fixes what the
page is built from ([Reading `WBS.md`](#reading-wbsmd)), what it shows
([The page](#the-page)) and how it keeps record values inert
([Page safety](#page-safety)). Every Gantry view reads the same parsed data
(`gantry/model.py`), read from devagent's portfolio JSON
([Reading devagent's portfolio JSON](#reading-devagents-portfolio-json), #12).

## Reading `WBS.md`

devagent's parser (`scripts/lib/wbs-parser.py`) reads each site's `WBS.md`,
and its aggregator writes what it read into the portfolio JSON the build
reads (#12): Gantry opens no working-tree `WBS.md`. This section states the
grammar devagent applies, as Gantry receives it, and the rules Gantry adds
(names, the report, links), which it applies to the document's nodes.
Nothing in the file stops the read: what cannot be used is reported, and the
rest is read.

### Bytes and lines

devagent reads the file as bytes and decodes it as strict UTF-8. A file it
cannot read, or that is not valid UTF-8, is a project with the status
`unreadable` and devagent's reason (`WBS.md could not be read:
UnicodeDecodeError: ... at byte N`): no nodes, one `site_unreadable` entry,
and the site is not built. A byte-order
mark is kept as text, so a first line that starts with one is not a node.
CRLF reads exactly like LF. Lines are numbered as Python's `str.splitlines`
counts them, which is devagent's convention; an editor may count differently
on a vertical tab, form feed, `\x1c`–`\x1e`, U+0085, U+2028 or U+2029.

### Node lines

A node line is `- [g] text`, after any leading whitespace, where `g` is one
of ` `, `x`, `-`, `!`, `~`, `?` or `P`, followed by whitespace and at least
one more character. Whitespace alone after the glyph, two characters or
more, makes a node with an empty title (a leaf of that shape is reported
`no_issue`, like any other issue-less leaf). The first `# ` heading and
`<!-- wbs-* -->` directives create no nodes; Gantry ignores both.

A line that starts like a node and is not one is reported `skipped_line`:
an unknown glyph (`- [X] text`), an empty `- [] text`, or a valid glyph with
no whitespace and text after it (`- [ ]`, `- [ ] ` with one space,
`- [x]text`). Lines that are not shaped like a node at all are prose and are
not reported: `- [xx] text`, `-[x] text`, `* [ ] text`, and a link item
`- [text](url)` whose text is two or more characters. A link item with
one character of text or none (`- [1](url)`, `- [x](url)`, `- [](url)`) is
node-shaped and reported.

`x` and `-` mark a finished node; every other glyph is open.

### Fences

Lines inside a fenced code block are never nodes. A fence opens on a line of
three or more backticks or tildes, after any spaces or tabs, and closes on
the first later line of the same character with a run at least as long and
nothing but whitespace after it. A backtick opener whose info text holds a
backtick (an inline span such as ```` ``` a`b ````) opens nothing. An opener
with no closer is plain text, and the lines after it are read as usual.
Pairing is devagent's.

### Nesting and outline

A node's depth is its indent, tabs expanded to two columns, divided by two
(rounded down), plus one. Its parent is the nearest earlier node of smaller
depth, so an odd indent rounds down and a jump of several levels still nests
one level. Its outline is its parent's outline, a dot, and its 1-based
position among the parent's children (`2.3.1`); top-level nodes are `1`,
`2`, and so on.

A node with children is a **row**; a node without is a **leaf**. Only leaves
are work: counts, links and priorities are over leaves. A leaf's `epic` is
its top-level ancestor's key (`None` for a top-level leaf); a row's `parent`
is its parent row's key. A row holds every node whose outline starts with
the row's outline and a dot.

### Title and metadata

The metadata block is a trailing `{...}` that holds no other brace; anything
before it is the title, so `Brace {in} title {issue: Issue-7}` has the title
`Brace {in} title`. Gantry finds the block in linear time, with the same
result as devagent's regular expression. Inside it, `key: value` pairs are
separated by commas: a `[...]` value is a list, a quoted value runs to its
closing quote (commas included), a plain value runs to the next comma, and a
later duplicate key wins. So `satisfies: a:X, a:Y` reads as two keys,
`satisfies: a:X` and `a: Y`; write a list as `[a:X, a:Y]`. When such a
key equals a known namespace and comes directly after a `satisfies:` that
is not a bracketed list, the trace reports it as a probable unbracketed
list, and it reports no other key as one
([requirements-format.md](requirements-format.md#the-satisfies-key)).

### Identity

Each node has a key, unique in its file. A node's `issue:` id is a non-empty
single value; a list or an empty value leaves the node issue-less. The first
node holding an id is keyed by it. A later node with the same id is
reported `duplicate_issue`, keyed by its outline, and every reference to the
id resolves to the first. An issue-less node is keyed by its outline. When
an outline key equals any `issue:` id in the file, `~<line>` is appended
until it equals none, and the node is reported `key_collision` with the line
of the id its outline equalled. An issue-less leaf is reported `no_issue`,
unless its `issue:` is a list, which devagent reports as `issue_malformed`;
an issue-less row is not.

Nodes are value objects that hold a `dict`, so they are unhashable: key
collections by `.key`, never by the node.

### `depends_on`

`depends_on` is one entry or a list. An entry is:

- **local** when it has no `:`, or is `<site>:<id>` where `<site>` is exactly
  this site's name and both halves are id tokens (`[A-Za-z0-9][A-Za-z0-9_.-]*`);
- **foreign** when it is `<site>:<id>` with both halves id tokens and another
  site's name (a different case is another name). Reading one `WBS.md`
  draws no link for it: a leaf keeps it in its `deps`, a row only as raw
  text in `meta["depends_on"]`. A full build resolves it against the site
  it names ([Foreign entries](#foreign-entries)), applying a row's entries
  to the open leaves under the row by the rule in
  [Rows in `depends_on`](#rows-in-depends_on);
- **malformed** otherwise (`beta: Issue-1`, `https://x`, `a:b:c`,
  `:Issue-1`), reported `malformed_ref` once and otherwise ignored.

### Resolution

A local entry resolves only to an `issue:` id in the same file; one that
names none is reported `unresolved_ref`. An outline number is never an id,
so an entry such as `2.1` is reported even when `2.1` is an issue-less
leaf's key. Every node's entries are checked this way, open or finished, and
`bad_priority` likewise covers every node.

### Open nodes only

Links, cycles, held-out keys and effective priority are over open leaves. An
entry naming a finished leaf is satisfied and adds no link; a finished
leaf's or row's own entries are checked but give no leaf a link. A link is `(prerequisite, dependent)`, kept
once, in the order of the dependent's line, then the prerequisite's.

### Rows in `depends_on`

An open leaf takes its own entries and those of each open row above it. An
entry that names a row, whatever the row's glyph, means the open leaves
under it; when none is open the entry is satisfied. An entry adds nothing,
and is not reported, when it names the leaf itself or a row above it, or
when it comes from a row and names that row or a node inside it.

### Priority

`priority:` is `P0` (most urgent) to `P4` (#10). Anything else, such as `P5`
or `P-1`, is reported `bad_priority` and counts as P3. A missing priority counts as P3
and is not reported. A row's priority is checked but given to no leaf. A
leaf's effective priority is the most urgent of its own and that of every
open leaf that waits on it, directly or through other open leaves; it does
not pass through a finished leaf or a foreign entry. Compute it over the
leaves a page schedules:
`effective([l for l in s.leaves if l.open and l.key not in s.held_out], s.links)`.

### Cycles

A dependency cycle among open leaves is reported `cycle` once, at its first
member's line. Its members, and every open leaf that waits on one of them,
are held out (`waits_on_cycle`, one per leaf): they get no effective
priority, and the rest of the site is read as if they were absent.
`SiteData.links` stays complete, held-out ends included; a consumer filters
by `held_out`. Every walk is iterative, so a long chain cannot exhaust the
stack.

## The report

Each entry is a site, a line (`None` for the whole file), a kind and a
message; entries are in line order, whole-file entries first, then by kind
in this table's order.

| Kind | When it fires | What a page does |
|---|---|---|
| `no_issue` | an open or finished leaf has no `issue:` id (not a list `issue:`, which devagent reports as `issue_malformed`) | shows the leaf under its outline key and lists it in the report |
| `duplicate_issue` | a second node holds an `issue:` id already used | shows both nodes; references reach the first |
| `key_collision` | an outline key equals an `issue:` id | shows the node under its `~<line>` key |
| `unresolved_ref` | a local `depends_on` entry names no `issue:` id in the file | draws no link and lists the entry |
| `malformed_ref` | a `depends_on` entry is neither an id nor `<site>:<id>` | draws no link and lists the entry |
| `foreign_site_absent` | in a full build, a `<site>:<id>` entry names a site that is not in this installation (exact, case-sensitive match) | draws an unlinked box, flags the waiting open leaves, and lists the entry: `WBS.md line {line}: depends_on entry {entry!r} names a site not in this installation` |
| `foreign_unresolved` | in a full build, a `<site>:<id>` entry names a configured site that is not built, or whose `WBS.md` has no node with that `issue:` id | draws an unlinked box, flags the waiting open leaves, and lists the entry: `WBS.md line {line}: depends_on entry {entry!r} is unresolved: {reason}` ([Foreign entries](#foreign-entries) has the reasons) |
| `bad_priority` | a node's `priority:` is not `P0`–`P4` | treats it as P3 and lists the value |
| `cycle` | open leaves depend on each other in a loop | lists the members |
| `waits_on_cycle` | an open leaf is in, or waits on, a cycle | shows the leaf as held out, with no effective priority |
| `skipped_line` | a line devagent's near-miss rule reports (its `near_miss_line`): at the release `tests/devagent.pin` names, a list marker `-`, `*` or `+` after any spaces or tabs, optional spaces or tabs, then an opening bracket, unless it opens an inline link whose text is neither empty nor one state glyph. So `- [X] text`, `- [] text`, `- [ ]text`, `- [xx] text`, `-[x] text`, `* [ ] text` and `+ [ ] text` are reported, and a link item whose text is neither empty nor one state glyph (`- [1](url)` included) and a line indented with no-break spaces are not. The message is `WBS.md line N: ` and devagent's own text ([Reading devagent's portfolio JSON](#reading-devagents-portfolio-json), #12) | lists the line |
| `no_nodes` | the file has no node lines | shows an empty site |
| `site_unreadable` | devagent's portfolio JSON gives the project status `unreadable` (its `WBS.md` could not be read or decoded as UTF-8, or is not a file) | not built: the index shows `WBS.md unreadable: ` and devagent's reason |
| `no_estimates_file` | the site has no estimates file, or its `estimates` key is `false` | gives no leaf an effort bucket or flags, and reads model tiers from the portfolio JSON only; hours come from each leaf's own `est` as always |
| `estimates_ignored` | a discovered `estimates-*.md` file is not the one read: an earlier date, the same date and an earlier name, no date, or a date that is not a valid date | lists the file and why |
| `estimates_unreadable` | the configured file does not exist, or the file is not a file, cannot be opened, is not valid UTF-8, or leads outside the configured roots | continues as if the site had no estimates file |
| `estimates_no_table` | no line of the file read starts a table whose first header cell is `#` (prose only, other tables only, empty, or a `#` table that is indented or quoted) | reads no rows and continues as if the site had no estimates file; the header names no file |
| `estimates_column_missing` | an estimates table has no `#`-table column Gantry reads (once per file and column) | reads the rest of the table |
| `estimates_row_unmatched` | a row `#N` names no `WBS.md` line | lists the row; a `#N` with a leading zero is read with the zero kept, and its message says so |
| `estimates_row_duplicate` | a second row names the same `#N` | uses the first row |
| `est_unparseable` | an open leaf's `est` is unparseable in devagent's reading, has a class this reader does not know, or has an hour bound that is negative, inverted or too large | lists it in one of three wordings ([The estimate classes](#the-estimate-classes)); the leaf is unestimated |
| `unestimated` | a scheduled leaf has no time value | schedules it at the default unit and labels every figure that counts it |
| `no_priority` | open leaves have no `priority:` (one entry for the file) | counts them as P3 |
| `no_model_tiers` | no scheduled leaf has a model tier | shows "no per-leaf model tiers recorded"; when the portfolio document's schema carries no model tiers (a minor below 1.2), the report line reads `no per-leaf model tiers recorded; the portfolio document's schema version carries no model tiers (they arrive in 1.2)`, and the page's note stays the short form |
| `models_from_estimates_file` | at least one open leaf with no model tier in the portfolio JSON takes its tiers from its estimates-file row (one entry for the file, #14) | lists `model tiers from the estimates file: {n} leaves`, or `model tiers from the estimates file: 1 leaf`; `{n}` counts the open leaves whose tiers came from a row, held-out leaves included. The line informs and warns of nothing: the panel's `Nothing is missing or unreadable.` still shows beside it ([Missing or unreadable](#missing-or-unreadable)), though the index still counts it among the site's report lines |
| `bad_h` | a node's `h:` is not one digit from 0 to 4 written as a scalar, or is on a row with children; any state, finished leaves included | lists the value; the leaf's attention need comes from its next source ([week-plan.md](week-plan.md#attention-need)) |
| `wbs_newer` | outside sample mode, the site's `WBS.md` was modified in a later second than the portfolio JSON's `generated_at` (one entry for the file, #205) | lists `WBS.md was modified after the portfolio JSON was written: later edits are not on this page until devagent runs its aggregator again` under Missing or unreadable, because the page is missing the file's later edits; the build also warns ([The build stamp and sample mode](#the-build-stamp-and-sample-mode)), and the exit code is unchanged |

## Reading devagent's portfolio JSON

devagent writes one JSON document over every configured project's `WBS.md`
(`/devagent:portfolio`, its `scripts/portfolio.sh`; schema 1.3 at the release
`tests/devagent.pin` names). `gantry/portfolio_json.py` reads that document
into the parsed data the sections above describe, and `gantry build` reads
every site from it, once per run, through the installation config's
`portfolio_json` ([config.md](config.md#keys)): devagent's parser is the one
`WBS.md` reader (#12). Gantry names, links and reports what it reads, and
opens no working-tree `WBS.md`. Run devagent's aggregator before the build;
Gantry never runs it.

### What the reader returns

`read_portfolio(roots, path)` reads the file under the run's roots
([config.md](config.md#where-a-build-may-read-and-write)).
`map_document(doc)` takes a document that is already parsed. Both return one
`PortfolioInput`:

- `projects`: one entry per project, in the document's order. Each holds the
  project's name, its status and reason as devagent wrote them, and the
  site's data: leaves, rows, links, held-out keys and a report of Gantry's
  kinds only.
- `devagent_report`: the entries of devagent's own report that Gantry shows
  as devagent wrote them, each with devagent's project, line, kind and
  message. They never enter a site's report. So a devagent kind Gantry does
  not know, and one that shares a Gantry name, cannot collide with a Gantry
  kind.
- `generated_at`, the document's time in UTC, and `schema_version` as
  written.
- `actuals` (#213): what the reader keeps of the actuals schema 1.3 adds.
  `wired` says whether the document has a top-level `actuals` key, which
  devagent writes when it builds the document with its actuals file; a
  document at schema 1.0 to 1.2 has none, and neither has a 1.3 document
  built without actuals. `generated_at` is that file's time in UTC, or
  `None` when the top-level `actuals` is null (devagent found no usable
  file) or the document is not wired. `issues` maps `(project, issue)` to
  what the reader keeps of each issue's slot
  (`projects[].issues[].actuals`) that is not null, in document order: the
  distinct session hosts, first seen first; `time.operator_s`,
  `time.agent_wall_s` and `tokens.total`, each `None` when its object is
  null; and the event rows, or `None` when `milestones` is null (the
  events were not read, which is not an empty list). Of a row the reader
  keeps `at`, `event`, `step` when it is a non-empty string, and
  `revision` when it is an integer from 0 to 999,999,999 (devagent #1343);
  either is `None` when it is not. Five more values say how busy time and
  tokens divide (#235), each read by its own key, whatever the document's
  minor, and `None` (not known, never 0) when that key is absent or null, as
  it is in a slot from an older actuals file: `time.agent_busy_s`; the
  seconds of the `tests`, `ci` and `model` kinds of `time.kinds`, main and
  subagents added, all three `None` when one of them is missing from it; and
  the sum of `tokens.by_model` over the Fable models
  ([the match](strategic-page.md#agent-time-operator-time-and-tokens-per-finished-issue-week-by-week)).
  `spans` (#298) holds the busy and the waiting stretches of
  `time.spans`, or `None` when that key is absent or null: not measured. A
  damaged span is dropped and counted there, and never refuses the
  document ([look-back.md](look-back.md#what-it-reads)).
  The reader never keeps a session's `cwd_slug` or `session`, an
  event's `source`, `tokens.raw`, a model's id, another kind of busy time,
  `projects[].actuals` or `actuals.unassigned`. An issue whose slot is
  null, or that has no `actuals` key, has no entry, and a project with no
  `issues` list has no slots. The map is read-only, and empty when the
  document is not wired: there nothing under `projects[].issues[].actuals`
  is looked at. `report` holds the entries the reader consumes
  ([Report sources](#report-sources)), in document order, in every
  document. Each one's `cause` is devagent's `cause` as written from schema
  1.6 (devagent #1271), a value Gantry does not know included, and `None`
  below 1.6 or where the entry has none; a shown entry's is always `None`.
  The strategic page's effort figures (#25) are derived from
  this part, and it is all they read of the actuals
  ([strategic-page.md](strategic-page.md#effort-share-and-attention-per-finished-issue)).
  The look-back (`gantry/look_back.py`, #298) is its second reader.
- `issue_facts` (#202): `(project, issue)` to what the reader keeps of
  each issue entry (`projects[].issues[]`) of a read project, in document
  order and in every document, wired or not: `stuck` (`None`, or its
  `step`, `reason` and `since` as devagent wrote them, and its `kind` from
  schema 1.4 on), `checklist`
  (`absent`, `open` or `complete`), `next_step` and `next_step_number`.
  An entry carries these only when it holds all four keys; one with none
  of them (Gantry's test builder writes such entries) has no entry here.
  An issue devagent refused to read, named by an `issue_not_id` report
  entry on the line of a node that holds it, has none either: its `stuck`
  means "not read", never "no marker". The STUCK fires take a marker's
  step, reason and time from here, except a question's, which come from its
  file (#284)
  ([daily-screen.md](daily-screen.md#stuck-markers)). `checklist`,
  `next_step` and `next_step_number` are used by no build output: the phase
  rows and the warm-up list (#33) read the checklist itself. `checklist` is `absent` also for a refused
  issue and for a folder or checklist devagent could not read. The map is
  read-only.
- `issue_facts_skipped`: one `(project, issue, place, problem)` per issue
  entry that was not carried because of a value problem; `issue` is `None`
  when the entry's own `issue` is the problem. `gantry build` prints one
  warning when there are any, naming the count and the first:
  `portfolio JSON: N issue entries not read; first: <place>: <problem>`.

The document is never changed. The build calls `read_portfolio`, the test
builder `map_document`.

### Load errors

Neither function raises anything but `PortfolioLoadError`. Its message
starts with the path, and its `kind` is one of four:

| `kind` | When | What the message says |
|---|---|---|
| `unreadable` | the file does not exist | to run devagent's aggregator first (`/devagent:portfolio`) |
| `unreadable` | the file is outside the configured roots | that it is outside them (the path `portfolio_json` names is always a root) |
| `unreadable` | any other failed read | the system's reason |
| `not_json` | the bytes are not UTF-8, or not JSON: a syntax error, `NaN` or `Infinity`, a number that is too long, or nesting deeper than 100 levels (counted by the reader, so every Python version and host agrees) | the cause, in one fixed text each, and to run the aggregator again |
| `version` | `schema_version` names another major than 1 | both versions: the document's, and `major 1 (schema 1.3)` |
| `schema` | the document breaks a rule below | the place, such as `$.projects[0].nodes[2].source_line`, and the first problem |

Any minor of major 1 is read, older or newer, and a field the reader does
not use is ignored. The reader first checks shapes, in document order: the
schema id, the version, the time (RFC 3339, UTC), each project's name,
status and reason, each node's id, parent, text, glyph, state, source line,
issue and `meta`, each project's `issues`, when the key is there (a list of
objects, in every document since #202), and each report entry. In a wired
document (one with a top-level `actuals` key, #213) it also checks the
actuals it keeps: each issue's
`actuals` (`null` or an object); and, for a slot that is not null, its
`issue` (a non-empty string, once per project among those slots), its
`sessions` (a list of objects, each with a string `host`), its `time` and
`tokens` (`null` or an object, with the numbers `operator_s` and
`agent_wall_s`, and `total`) and its `milestones` (`null`, or a list of
objects, each with a string `at` and `event`). The fields that say how busy
time and tokens divide (#235) are checked only where they are there and not
null: `time.agent_busy_s`, a number; `time.kinds`, an object, whose `tests`,
`ci` and `model`, where present, are each an object with the numbers `main`
and `subagents` (a kind of any other name is not looked at); and
`tokens.by_model`, an object whose every value, a Fable model's or not, is a
number. A refusal of one never names the model. A row's `step` and
`revision` and the slot's `time.spans` (#298) are never a reason to refuse
the document: a value of another shape is not read. A number the reader keeps is
an integer or a float, never a boolean, from 0 to 1e18: `1e999` and an
integer hundreds of digits long are refused like any other, as a `schema`
error. The two sums it keeps, a kind's main and subagent seconds and the
Fable models' tokens, are held to the same bound. Last comes the top-level `actuals`: `null`, or an object whose
`generated_at` is a real `YYYY-MM-DDTHH:MM:SSZ` time. A missing key is
refused as a
wrong type, even where `null` is allowed (a node's parent and issue, a read
project's reason, an entry's line; a slot's `time`, `tokens` and
`milestones`). A key used twice in one JSON
object, a project name or node id used twice, and a source line used twice
in one project are refused. From schema minor 6, a consumed
`actuals_unavailable` entry's `cause`, when present, is a string; at a lower
minor the field is unknown and ignored unchecked, as is a `cause` on an
entry of any other kind. Then it checks parent links: a parent is a node of
the same project on an earlier line, and no node nests deeper than 64
levels. A load error stops the whole document, so one project nested deeper
than 64 levels stops every site: `gantry build` exits 1 naming the place
(`$.projects[i].nodes[j].parent`) and writes nothing. A parent cycle always
breaks the earlier-line rule, so no document makes the reader loop.

An issue entry's four per-issue keys (#202) never stop a build. An entry
that holds some of them but not all, or a value outside devagent's shapes,
is not carried, and `issue_facts_skipped` names its place and the first
problem: `stuck` not an object or null; its `step`, `reason` or `since` not
a string or null (a missing one too); `checklist` not one of `absent`,
`open` and `complete` (a value a newer minor adds included); `next_step`
not a string or null; `next_step_number` not an integer from 0 to
999999999 or null (a boolean is not an integer); and the entry's `issue`
not a non-empty string, or used by an earlier carrying entry of the same
project. A `stuck.kind` that is missing, null or not a string is no
problem: the kind is then not known. Other keys of an entry, and of its
`stuck`, are ignored.

### Names and metadata

A node's outline position comes from the document's parent links and source
lines. Top-level nodes count from 1 in line order; a child is its parent's
position, a dot, and its place among that parent's children. Node ids and
the order of the `nodes` array decide nothing, because neither is stable
across runs. A node with a child is a row; any other is a leaf. Keys follow
[Identity](#identity): the first node holding an `issue:` id is keyed by it,
every other node by its outline position, with `~<line>` and
`key_collision` when that position equals an `issue:` id.

The reader takes each node's `meta` from the document. It does not read the
typed `satisfies`, `h`, `depends_on` and `est` fields that schema 1.3 also
carries: Gantry keeps its own reading of `priority:` (P0 included),
`depends_on`, `est:`, `h:`, `satisfies:` and `objective:`.

It does read a leaf's `models` (#14), at schema minor 2 and later; at a
lower minor the field is unknown and ignored unchecked. Each of its two
classes, `thinking` and `checking`, is `null` or `{value, source}`, with a
non-empty string `value` and a string `source`; any other shape is a schema
error. A leaf with at least one class whose `source` is `wbs` (its own
`WBS.md` key) gets `Leaf.models` with source `wbs`: each `wbs` class gives
its value, and so does each `project` class beside it (devagent's
project-level `step_models`). A class with any other source, and `null`,
gives no tier. A leaf with no `wbs` class gets no tiers from the document:
a `project` class alone is not a tier. Values are kept as written, never
checked against devagent's model tokens, so `inherit` and an unknown name
reach the page as text. `Models.classes` records each class's source, for
the tests and the snapshots only. `SiteData.schema_models` records whether
the document's minor carries `models`.

devagent has already parsed each `meta` value into a string or a list of
strings. The reader stores each string as a `ParsedValue`, a `str` subclass
in `gantry/model.py`, and each list as a list of them, in the document's key
order. `meta_value`, `meta_scalar` and `meta_values` return those shapes as
they are and read no quote or bracket a second time, a plain `str` included
(#12 removed the raw-text reading with Gantry's own parser). A page shows a
value through one helper, `render.meta_text`: a list as `[a, b]`, a string
as devagent parsed it, at every page sink of a leaf's metadata, priority
and `est:` (the worksite page's data, the week page's named leaves); a rank
or an `est:` class still reads the stored value. The `{raw!r}` in the
`bad_priority`, `bad_h` and `est_unparseable` texts prints the stored value
as Python writes it: `['3', '4']` for a list.

### Report sources

Every entry of devagent's report gets exactly one of four outcomes. It is
**mapped** onto a Gantry kind in the site's report, **suppressed** because a
Gantry pass reports the same thing about the same node, **shown** as
devagent wrote it in `devagent_report`, or **consumed**: kept in the
reader's `actuals` part and never shown as written. Nothing is dropped
silently: a consumed entry goes to the reader's actuals result, where the
strategic page reads why actuals are unavailable. The one
suppression without a Gantry pass behind it is a leaf's `thinking` or
`checking` warning: devagent's own `bad_model` entry for that key on that
line covers it, and that entry is shown.

Gantry's `no_issue`, `duplicate_issue` and `unresolved_ref` come from its own
passes over the document's nodes (#203), whatever devagent's report holds;
devagent's `leaf_no_issue`, `duplicate_issue` and local `dep_unresolved` are
their twins.

| devagent's kind | What the reader does with it |
|---|---|
| `leaf_no_issue` | Suppressed when Gantry's own `no_issue` is on its line: a leaf with no `issue:` id. A list `issue:` is devagent's `issue_malformed`, shown as written, and Gantry reports no `no_issue` for it. |
| `duplicate_issue` | Suppressed when Gantry's own `duplicate_issue` is on its line: a node holding an id whose first holder is another node. |
| `dep_unresolved` | About a local entry: suppressed when Gantry's own `unresolved_ref` names that entry on that line. About an entry Gantry classes as foreign or malformed: suppressed, since Gantry's `foreign_site_absent`, `foreign_unresolved` or `malformed_ref` reports it (the foreign kinds in a full build only: a `--site` build runs no cross-site pass, so there neither is shown). The entry it is about is the longest `depends_on` entry of the node that its message opens with. An entry whose message names no entry of the node is shown; Gantry's `unresolved_ref` stands either way. |
| `near_miss_line` | Mapped to `skipped_line` when no node is on its line. The message is `WBS.md line N: ` and devagent's own text, because Gantry's reason needs the line's text and the document does not carry it. |
| `est_unparseable` | Suppressed on an open leaf whose typed `est` reads unparseable (its class, not its text, #13): Gantry's `est_unparseable` lists it. Shown on a row or a finished leaf, which Gantry's pass skips. |
| `h_malformed` | Suppressed on a node that holds `h:`: Gantry's `bad_h` reports every one. |
| `dep_cycle` | Suppressed when its members' lines are the lines of one cycle Gantry finds among the project's open leaves, and no member belongs to another project: Gantry's `cycle` reports it. |
| `parser_warning` | Suppressed when its message is about `priority` or `h` on a node holding that key, `depends_on` on an open leaf holding it, `satisfies` or `objective` on a leaf holding it, or `thinking` or `checking` on a leaf holding it when a `bad_model` entry on the same line names that key. |
| `bad_model` | Shown as written: a leaf's malformed `thinking:` or `checking:` key, at its line, or a bad project `step_models` value, with no line (#14). Gantry has no check of its own for either. |
| `actuals_unavailable` | Consumed, in every document and whatever its project, line or status: it goes to `actuals.report`, in document order, and never to `devagent_report`, a "Missing or unreadable" panel or an index warning. Below schema 1.6 its message starts with the absolute path of devagent's `actuals.json`, which is no configured root; from 1.6 it names no path and carries `cause`. The strategic page says why actuals are unavailable in one word, from the entry's `cause` (schema 1.6), else from the fixed text of the message, and never shows the message (#25, [strategic-page.md](strategic-page.md#when-there-are-no-actuals)). |
| any other kind | Shown as written. So is a kind added by a later devagent release. |

An entry above whose condition does not hold is shown as written. So is an
entry with no line, and an entry about a project that the document lacks or
that was not read. A consumed kind is the exception: it is never shown.

The `parser_warning` rule is a defence. At the release `tests/devagent.pin`
names, devagent emits no warning about `priority`, `satisfies:` or
`objective:`, and reports a bad `h:` only as `h_malformed`; its one parser
warning is about a code fence that never closes. The rule keeps a later
release from showing, as devagent's, a problem with one of these keys that
Gantry's own checks already report. For `thinking:` and `checking:` on a
leaf, devagent's own `bad_model` entry is the report, and it is shown.

A model key on a row is a gap at the pin: devagent words no model-key
warning, and reports a parent row's malformed `thinking:` or `checking:`
nowhere, so neither Gantry nor its page can show it. The gap is reported as
mtibbits/devagent#1236; Gantry's rule shows a row's model-key warning as
written if a later release emits one.

Gantry's own entries about the reader's nodes come from its own passes:
`no_issue`, `duplicate_issue`, `key_collision`, `bad_priority`, `no_nodes`,
`unresolved_ref`, `malformed_ref`, `cycle` and `waits_on_cycle` from the
reader, and the foreign kinds, the estimates kinds and `bad_h` from
the passes that run after it ([The report](#the-report)).

### Statuses

Each project's status is returned as devagent wrote it: `read`, `no_wbs`,
`no_devdoc_dir` or `unreadable`, with devagent's reason for the last three.
Only a `read` project has nodes. An `unreadable` project gets one
`site_unreadable` entry carrying devagent's reason as written; the sample
site whose `WBS.md` is not UTF-8 has that status.

The build compares each status with Gantry's own site resolution (a
`devdoc_dir`, an accepted name, and whether a `WBS.md` exists in the
planning directory, checked without reading it):

| Gantry finds | Agrees with the document's |
|---|---|
| a `WBS.md` | `read`, `unreadable` |
| no `WBS.md` | `no_wbs` |
| no `devdoc_dir`, an empty one, or a planning directory that is missing or not a directory | `no_devdoc_dir` |
| a `WBS.md` that is not a file | `unreadable` |
| any other problem (an invalid name, a `devdoc_dir` that is not a string ...) | not compared: Gantry's own reason stands |

A site whose statuses agree is built from its project's nodes, or, when the
document did not read it, is not built and shows the document's words and
reason (`no WBS.md: the devdoc dir has no WBS.md`) on the index and in every
not-built line; the fires and the trace still read Gantry's own problem.
**Out of date.** A site of devagent's config that the document does not
hold is listed as `portfolio JSON out of date with devagent's config: this
project is not in the document; re-run devagent's aggregator`; a project
the document holds and devagent's config does not is a build warning of the
same words; and a site whose statuses disagree is listed as `portfolio JSON
out of date or disagreeing with Gantry: the document says <its status>;
Gantry finds <Gantry's>; re-run devagent's aggregator, and if they still
disagree, use an absolute devdoc_dir and the same devagent config for both`
(most often the document is only stale: a `WBS.md` made or deleted since the
aggregator ran). None of
them is built, so leaves and estimates never come from two directories that
disagree on whether a `WBS.md` exists (an absolute `devdoc_dir` closes the
rest), and
the trace names each in its `sites_not_read`. A project added to devagent's
config is listed out of date until the aggregator runs again, then built,
with no edit to the Gantry config (D1).

devagent's shown entries are lines of their site's "Missing or unreadable"
panel: `devagent <kind>: WBS.md line <n>: <message>`, or
`devagent <kind>: <message>` for an entry with no line. One about a project
with no page in the build is listed among the index's warnings as
`<project>: devagent <kind>: ...`, and the build prints one count line.

### The snapshots

An expected-leaves snapshot records what the reader returns for one site and
what each consumer reads from it: every node's key, issue, outline position,
title, state, priority, epic or parent, its `meta` through the accessors,
its classified `depends_on`, rank, typed `est` (`[kind, lo_h, hi_h, quantity, unit, src]`
from devagent's `est`, null on a row; #13), `h:` score,
`satisfies:` and `objective:` IDs and its `models` (a leaf's
`[thinking, checking, source, classes]` as the reader maps them, or null;
#14), then the site's links, held-out keys,
report and shown devagent entries. `tests/fixtures/expected_leaves/` holds
two sets:

- `<site>.json` for each of the six sample sites, read from the document
  the pinned devagent release writes over `samples/`;
- `fixture/<project>.json` for each of the 20 projects of
  `tests/fixtures/portfolio/written.json`. That file is the same release's
  document over the `WBS.md` texts the parser tests read: the 13 Gantry's
  own reader was tested with until #12 deleted it, `edges` (shapes where
  the two readers differed), `fires` (the fires tests' lines), and
  `models` and `models_project` (#14: one node per model-key role, the
  second beside a `[project.<name>.step_models]` table), `est_json`
  (#13: one leaf per `est` class and `src` shape, a range, a token-only
  leaf, and timed and non-time parent rows), and `print_wide` and
  `print_tall` (#208: a 3,612 px wide and a 2,082 × 5,268 px network for
  the print evidence).

Two tests in `tests/test_portfolio_equivalence.py` stand on them:

1. The reader against the 20 fixture snapshots, byte for byte. It needs no
   devagent checkout, so it runs on every CI leg.
2. The reader against the six sample snapshots, on a document made during
   the test. It needs a devagent checkout (below).

`tests/test_site_builder.py` also checks the committed sample document,
`tests/fixtures/portfolio/samples.json`, against the six sample snapshots,
with no checkout, so the unit tests that read sample sites from it read what
the pinned release writes. When the sample devagent config, a sample
`WBS.md` or the sample actuals file changes, a test there fails and names
the command that regenerates it; any other change under `samples/` that
moves the document is seen only by the gated byte check.

The two committed documents differ in their actuals. `written.json` holds
only null actuals slots: its run has no actuals file, so each project
carries one `actuals_unavailable` entry instead. `samples.json` is made with
the sample actuals (#25): every issue the sample actuals file names has a
filled slot, and the document has no `actuals_unavailable` entry. The tests
that need the sample document without actuals derive it from `samples.json`
and commit no third document; a test that needs a checkout holds the
derived one equal to what the tool's `--without-actuals` writes. One more
test that needs a checkout (#213) covers devagent's own example of a filled
slot. It gives the pinned aggregator a usable `actuals.json` in its
throwaway home, built from the two example slots of devagent's own
`docs/portfolio-schema.md` (a filled one and the empty form), and reads the
document devagent writes: both slots read with the values the file holds.

What changed when the build switched readers (#12): devagent words an
unreadable `WBS.md`, and a near-miss line, in its own text, and its
near-miss rule decides which lines are reported. At the pinned release
`- [xx] text`, `-[x] text`, `* [ ] text` and `+ [ ] text` are reported, and
a link item with one character of text that is not a state glyph, such as
`- [1](url)`, and a `- [X] text` line indented with no-break spaces are not
(the `skipped_line` row of [The report](#the-report)). A list `issue:` is
devagent's `issue_malformed`, shown as written; an unclosed `h: [3` scores
3; and a bad `priority:` that is a list shows in the `bad_priority` text as
`['P1', 'P2']`.

### The tools and the pin

Two tools make the test data from a devagent checkout at the pin:

```
python3 tools/sample_portfolio.py --devagent <checkout>
python3 tools/sample_portfolio.py --without-actuals --devagent <checkout>
python3 tools/sample_portfolio.py --fixtures --devagent <checkout>
python3 tools/sample_portfolio.py --fixtures --check --devagent <checkout>
python3 tools/update_expected_leaves.py --devagent <checkout>
python3 tools/update_expected_leaves.py --check --devagent <checkout>
```

`tools/sample_portfolio.py` runs devagent's aggregator offline. With no
flag but `--devagent` it writes the sample document,
`samples/devagent/out/portfolio/portfolio.json`: it rebuilds the git-ignored
`samples/devagent/out/` as a devagent home holding a copy of
`samples/devagent/config.toml`, and runs the aggregator from
`samples/devagent/`, so devagent and Gantry resolve a relative `devdoc_dir`
alike.

Before the aggregator runs, the tool takes its actuals step (#25): it copies
the fictional `samples/actuals/actuals.json` into that home as
`actuals.json`, with `generated_at` set to the run's time by the system
clock. devagent takes no actuals file more than seven days older than its
document, so a copy stamped at the run is never stale to it; and devagent is
another process, which reads the system clock, so the tool reads that clock
too, even when a test has frozen the tool's own. With the copy in its home,
devagent fills each sample issue's actuals slot. If devagent does not take
the copy, so that its document holds an `actuals_unavailable` entry, the
tool still writes the document and exits 0, and warns of it in one line on
stderr, which names no path. `--without-actuals` skips
the step, and devagent writes the document of a home with no actuals: every
slot null and one `actuals_unavailable` entry per project. That document is
devagent's own, with nothing replaced, so below schema 1.6 each of those
messages names the sample home's `actuals.json` by its absolute path; the
reader consumes them ([Report sources](#report-sources)). A samples folder
whose `actuals/actuals.json` is missing, unreadable or not a JSON object is
refused before anything is deleted, and the tool exits 1: with `--samples`,
a folder that has no actuals file needs `--without-actuals`.

`--fixtures` writes `tests/fixtures/portfolio/written.json` and its
`provenance.json`, then `samples.json`, the aggregator's document over a
copy of `samples/` made with the sample actuals, and
`samples_provenance.json`, the sha256 of the devagent config, of each
configured `WBS.md` it read and of the sample actuals file. Both documents
get a fixed `generated_at`, and a fixed text, `devagent-home/actuals.json`,
for the path each `actuals_unavailable` message below schema 1.6 starts
with: the throwaway devagent home's `actuals.json`, an absolute path that
differs on every run (#213). A 1.6 message names no path and is kept as
written, and the tool still refuses a document that holds the home's path
anywhere. Only `written.json` holds such entries. The sample document's
`actuals.generated_at`, the run's time, is set to the same fixed time, so
`--check` can repeat it; and a sample document that holds an
`actuals_unavailable` entry, or names no actuals file, is refused and never
written, since devagent did not take the sample actuals.
`--without-actuals` cannot be used with `--fixtures`. `--fixtures` is for
Linux, where CI checks the fixtures; macOS is untested.
`tools/update_expected_leaves.py` writes both snapshot
sets; for the sample set it runs the aggregator on a temporary copy of
`samples/`. Each `--check` writes nothing and prints one line per file that
differs, is missing or is extra. `--devagent` defaults to
`GANTRY_DEVAGENT_DIR`, and each tool exits 2 when it is not a devagent
checkout at the pinned release, so no file is stamped with a pin it was not
made at.

A third tool writes a golden that needs no devagent checkout. `tests/fixtures/path_records/records.json`
pins what the page draws from each trace row's path (#136): every row's `path` and
`threshold_path` records, the order of each embedded row's keys, and each leaf's
foreign texts. It covers the sample installation (full and `--site` builds) and three
fixtures, and `tests/test_path_records.py` compares a fresh capture with it.

```
python3 tools/update_path_records.py
python3 tools/update_path_records.py --check
```

The tool rewrites the golden from the current code; `--check` writes nothing and
exits 1 when the capture differs. Any change to the sample installation, a worded
text or a path rule turns the golden red on purpose. Rewrite it only when the
change to the page is intended, and review the golden's diff as you would the
page's.

The pin is `tests/devagent.pin`, the one devagent release Gantry's fixtures
are written at. The tests that run the aggregator take the checkout from
`GANTRY_DEVAGENT_DIR` and follow the contract test's rule: without a
checkout they skip, except under `CI`, where they fail; a checkout at
another version warns, and fails under `CI`; on Windows they always skip
([devagent-formats.md](devagent-formats.md#fixtures-and-the-contract-test),
which also lists what a pin move regenerates).

## The optional inputs

`gantry/inputs.py` (`apply_inputs`) gives every open leaf an estimate,
model tiers and flags from what its site records, and computes the site's
totals (#10). Missing data is the normal case: no missing or bad input stops
a build, and each is a report entry.

### Which estimate a leaf uses

1. A *time* value in the leaf's typed `est` (`source` `est`): its hour
   bounds, a range scheduled at its midpoint
   ([The estimate classes](#the-estimate-classes)).
2. Else the default unit, `default_unit_hours` (`default`): the leaf is
   **unestimated** and counted in the panel's unestimated line, which names
   at most the first 20 of its class.

An estimates-file row never gives hours (#13). The effort bucket and flags
come from the leaf's row whenever it has one. Each leaf's details name the
source of its hours on its `Hours:` line, joined by ` · `:
`Hours: {hours} (from its est: value)` for a single value, or
`Hours: {hours} (from its est: range {lo} to {hi})` for a range, then the
provenance label; `Hours: {hours} (unestimated: the default unit)` on the
default unit, with no label. Then `effort {effort}` when the leaf's row has
one, `Not in the hours: {quantity} {unit}` for a non-time value, and the
leaf's state.

Model tiers come from one source per leaf (#14). A leaf with tiers in the
portfolio JSON (a `wbs` class, [Names and metadata](#names-and-metadata))
keeps them, and its row's `thinking` and `checking` cells are not read for
it: a class the JSON leaves out is never filled from the row. Any other open
leaf takes both tiers from its row when a tier cell is filled, and is
counted in `models_from_estimates_file`. Every row is still read and
checked for every leaf, so a leaf with JSON tiers keeps its row's effort
and flags, and its row's duplicates are still reported.

### The estimate classes

A leaf's estimate is devagent's typed `est` in the portfolio JSON (#13):
its class, its hour bounds, its non-time quantity and unit, and its `src`.
Gantry holds no reading of its own of the `est:` text. devagent's `non-time`
reads as `non_time`, and a class this reader does not know reads as
unparseable.

| Class | Meaning |
|---|---|
| absent | no `est:` |
| time | hour bounds in agent hours at devagent's factors, `h` 1, `d` 8, `w` 40 (unlike the page's 6-hour working day, [Day numbers](#day-numbers)); a range such as `2-3d` is time, scheduled at its midpoint and shown as a range |
| placeholder | `?` or `?w` |
| non-time | a quantity in a unit of the site's own, such as `48pr`; units are case-sensitive, so `3H`, `3D`, `3W` and `2k` are non-time, and `0pr` is non-time 0 |
| unparseable | anything else devagent cannot read, such as `?3d`, `3 h` or free text |

A time value whose midpoint is 0 hours (`0h`) is unestimated, with the `what`
text `a zero-hour est:`; a range from 0, such as `0-4h`, is an ordinary
estimate. A time value whose bound is negative, inverted, not finite or
above 4e10 hours (devagent's largest, `999999999.999999w`) reads as
unparseable and does not stop the build. A `tok:` token estimate is
ignored: a leaf with only `tok:` is on the default unit. An `est:` on a row
with children is never read. A non-time quantity enters no hour figure: the
page sums it per unit in its header.

An `est` estimate carries one of three fixed provenance labels, from
devagent's `est.src`: `confirmed estimate` (`confirmed`),
`derived from history` (`derived`) or `set by the operator` (null: no
`est_src`, or any other value). A leaf on the default unit, a placeholder
included, shows none. A hostile `est_src` reads as null, so it never
becomes a label; the leaf's `Metadata:` line and devagent's
`est_src_invalid` entry show it as escaped text.

An open leaf whose `est` reads unparseable is `est_unparseable`, in one of
three wordings, where `{raw}` is devagent's `est.raw` quoted, or `(none)`:

- `WBS.md line {line}: est {raw} on {key!r} is not a time, a placeholder or a quantity with a unit; it is not used`;
- `WBS.md line {line}: est {raw} on {key!r} has a class this reader does not know; it is not used`;
- `WBS.md line {line}: est {raw} on {key!r} has an hour bound that is negative, inverted or too large; it is not used`.

### The estimates file

A site's `[site.<name>] estimates` key (docs/config.md) names its file, read
whatever its name and never replaced by discovery, or, set to `false`,
turns discovery off. Otherwise Gantry lists the top level of the planning
directory (never below it) for regular files whose names match
`estimates-YYYY-MM-DD*.md`, case-sensitively; a matching link that leads
outside the configured roots is kept too, so its read reports the refusal. The latest date is read; among
files of that date, the name that sorts last. Every other match, and every
`estimates-*.md` whose name holds no valid date, is listed as
`estimates_ignored`, with the reason `its name has no date` or, for a date
that is not a valid date such as `estimates-2026-02-30.md`,
`its name's date {date} is not a valid date`. With none, the panel says
`no estimates file`.

A configured path that does not exist, a path that is not a file (a folder,
for example, which reads `cannot be read: not a file` on every operating
system), a file that cannot be opened, and one that is not valid UTF-8 are
each `estimates_unreadable`, naming the config key or the file's name, never
a path; the site then continues as if it had no file.

The file is read as bytes, decoded as strict UTF-8 (one leading byte-order
mark dropped) and split on line feeds only. A line starting with `|` is a
table line: its outer pipes are dropped, it is split on `|` (a `\|` is not
an escape) and each cell is trimmed. A table whose first header cell is `#`
is read until the first line that does not start with `|`; only its `#`,
`effort`, `thinking`, `checking` and `flags` columns are read, so `hours`
(#13: a leaf's hours come from its own time value, else the default unit),
`P`, `tier` (a checklist tier, not a model tier) and the rest are not. A
table's lines must start at the line's first column: an indented or quoted
table is not read. A file with no such table is `estimates_no_table`,
`estimates file {name!r} has no line that starts a table whose first header cell is '#', so no rows were read`,
and the site continues as if it had no file; the file still wins discovery
by its date, so a notes file named `estimates-<date>*.md` must be renamed or
moved out of the planning directory. A row whose first cell is `#N` joins
the leaf whose key is `Issue-N`:

- a row naming a row with children or a finished leaf is ignored;
- a row naming no `WBS.md` line is `estimates_row_unmatched`; a `#N` with a
  leading zero joins only a leaf whose `issue:` keeps the zero (`#012` joins
  `Issue-012`, never `Issue-12`), and when it names no line its message is
  `estimates file {name!r} line {line}: #{n} names no WBS.md line; it has a leading zero, so it is read as Issue-{n}, not Issue-{bare}`;
- a second row for the same `#N` is `estimates_row_duplicate`, and the
  first is used;
- a read column missing from a table is `estimates_column_missing`, once
  per file and column.

`effort` and `flags` are kept as written.

### The totals

The totals cover the leaves the schedule plans: open, and not held out by a
cycle. They are the contract #11 and the portfolio pages read:

- `hours`: the sum of each leaf's midpoint, the value the schedule uses;
  unestimated leaves count at the default unit;
- `hours_lo` and `hours_hi`: the sums of the low and high ends;
- `unestimated_count`: the leaves on the default unit;
- `non_time`: per unit, `{"quantity": sum, "leaves": count}`, in no hour
  figure.

The panel also counts the open leaves with no priority (`no_priority`, held
out leaves included: it reports input quality, not the schedule) and says
when no leaf records a model tier (`no_model_tiers`).

## The page

`gantry/views/worksite.py` turns a parsed site into the page's data
(`page_model`), draws the network, and fills `gantry/templates/worksite.html`
(`render_page`). The page's own script, `gantry/static/worksite.js`, draws
the schedule and the details. The page is one self-contained file: it works
when opened from a local file, with no server and no network.

The network and the schedule show **open work**: every leaf whose glyph is
open and that no cycle holds out. Finished leaves are listed at the foot of
the page instead ([Finished leaves](#finished-leaves)).

### Lanes and states

The network and the schedule have one row per epic, a top-level row that
holds open work, in `WBS.md` order. A row's label is its `issue:` id, if it
has one, then its title. A last `no epic` lane holds the top-level leaves.

A leaf in the `!`, `?` or `P` state is open work like any other: it is drawn
in the network, takes lane time in the schedule, and holds back the leaves
that wait on it. Its box and its schedule bar carry its state's class from a
fixed set (`st-stuck`, `st-blocked`, `st-parked`; `~` is `st-wip`), and its
details name the state. The box outline and the schedule bar tell the states
apart by line as well as colour: `in progress` is solid, `stuck` dashed,
`blocked` dotted and `parked` dash-dot, and no stuck, blocked or parked bar
uses the dash of a selection mark. The legend's state swatches are small box
outlines drawn by the outline rules themselves, so a swatch always matches
its box:

| State | Glyph | Shown as |
|---|---|---|
| `in_progress` | `~` | `in progress` |
| `stuck` | `!` | `stuck` |
| `blocked_external` | `?` | `blocked` |
| `parked` | `P` | `parked` |

When a site has any stuck, blocked or parked leaf, one line above the
schedule says so: `{n} stuck, blocked or parked leaves are scheduled as if an agent could start them`,
or `1 stuck, blocked or parked leaf is scheduled as if an agent could start it`.

### The network

The network's nodes are the open leaves with a link to another open leaf.
Every link a longer chain already implies is removed (transitive reduction),
and the page says how many. Columns are the earliest slot a leaf can start
in, one slot per leaf; rows are the lanes. A leaf's slack is how many slots
it can slip before the network gets longer. A box is red when it is
[critical](#critical-leaves-and-the-critical-path) (slack 0), tinted at
slack 1 to 3, and plain above. A link between two lanes is dashed, red when
it is critical; a top-level leaf's link to an epic leaf crosses lanes too.
Below the network, the critical path (the one chain the page names), the
near-critical leaves by slack, and the hours-weighted heaviest chain are
listed.

The lane totals, the boxes, the hours note and the Two limits figure round an
hour figure to at most two decimals, as
[the week view](week-plan.md#the-week-view-page) does: `1.83 h`. The path to a
requirement's work, and the figures that the page's script writes in the
schedule and the leaf details, have at most one.

A box shows the leaf's key, its priority as written and its hours, then its
title cut to 40 characters; the full key, title and priority are in the
box's tooltip and in the leaf's details. Rest the pointer on a leaf, tap it
or tab to it to pin it in the [leaf details pane](#the-leaf-details-pane),
which shows its details (state, epic, priority, effective priority, hours,
model tiers, flags, metadata and foreign entries, earliest slot, slack, what
it waits on and unblocks), and to trace everything upstream and downstream.
Below the critical path, the hours note reads `No open leaf waits on another.`
when the network draws nothing. The week view draws each placement as this
same box ([docs/week-plan.md](week-plan.md#the-week-view-page)), and the
cue colours both pages use live in `gantry/templates/leaf_colours.css`.
A box whose leaf has a devagent checklist also draws its
[phase row](#the-phase-row) under the title.

In a full build the network also draws boxes on another site
([Foreign entries](#foreign-entries)). A box takes no slot and is not a node:
it moves no column, slack or critical path. A leaf whose only open
dependencies are on another site is drawn in the first column, beside the
network but not in it, with its boxes below it.

### Critical leaves and the critical path

A leaf or link is **critical** when its slack is 0: it cannot slip a slot
without making the network longer. A red box, a red link between two slack-0
leaves in adjacent slots (`critical link`) and a red schedule bar (the
schedule legend's `critical, slack 0`) are critical in this sense. Red also
marks things that are not: the named chain's bar in Two limits and its
finish mark, the red outline of a near-critical leaf (slack 1 to 3), and the
priority dots. Rolling wave keeps every critical leaf as a full box.

Slack 0 can branch, so more than one chain of critical links can run from
the first slot to the last. The page names one of them: from the first
slack-0 leaf in slot 0, it takes the first critical link each time. That
chain is **the critical path** under the network
(`Critical path ({n} slots):`) and **the critical chain** in the schedule
summary, Two limits, the finish marks and the gantt's `aria-label`. When
other leaves are critical too, the critical path line adds
`(one of the chains with slack 0; also critical: {keys})`
naming them in the network's topological order, ties in WBS order. A
schedule bar's lines in the leaf details pane read
`critical (slack 0), on the critical path`
for a leaf on the named chain and
`critical (slack 0), off the named critical path`
for any other critical leaf.

The hours note says the hours pick the same chain only when the
hours-heaviest chain holds the same leaves as the critical path. Any other
heaviest chain, even one of equal hours, is named.

### Rolling wave

A leaf keeps its full box when it is
[critical](#critical-leaves-and-the-critical-path) (slack 0), its own
priority as written is P0 or P1 (not its effective priority), it is in
progress (`~`), or the schedule starts it within 10 working days
(60 agent-hours at 6 a day) at the default 4 lanes. Every other leaf is a
circle whose area is its hours, up to 100 h; a larger leaf's circle is drawn
at 100 hours' size with an inner ring (legend `over 100 h, drawn at 100 h`),
so it stays below the chip row of a box in the row above, a selection's heavy
outline included. "Every leaf as a box" shows them all as
boxes; "Rolling wave" returns. A circle is shaded by its thinking tier; a
circle with no thinking tier is empty and slashed (legend `no thinking tier
recorded`), and a circle for a leaf that waits on another site carries the
same corner mark as its box, at its upper right. The legend's size-key
circles are plain, so they show size only.

### The model band and table

A leaf's model tiers come from its `WBS.md` `thinking:` and `checking:`
keys through the portfolio JSON, with a project-level `step_models` class
shown only beside such a key on the same leaf; a leaf with none takes them
from its estimates file's `thinking` and `checking` columns (#10, #14;
[Which estimate a leaf uses](#which-estimate-a-leaf-uses) gives the per-leaf
rule). A class with an unknown source is not shown. The bottom band of the
box names its thinking tier (left) and checking tier (right), each shaded
by a class from a fixed set (`m-haiku`, `m-sonnet`, `m-opus`, `m-fable`, and
`m-other`, a lavender tint, for any other value, such as `inherit` or a name
devagent does not know, which is shown as text). A class the leaf does not
record reads `none` on an empty half with a dashed edge (`m-none`; legend
`none: no tier recorded`), never `m-other`'s tint: a leaf with only
`thinking:` shows `check none` on the `m-none` cue. Each lane's label
carries a table of how many of its open
leaves use each of haiku, sonnet, opus and fable, linked or not, from any
source; `inherit` and other values get no row, and a lane with none of the
four draws no table. When no leaf records a tier, there is no band and no
table, and one line says `no per-leaf model tiers recorded`. Finished
leaves carry tiers from the JSON too, so the week view's box for a finished
leaf it names may show a band.

### The phase row

A box whose leaf has an `issue:` value and a `checklist.md` in that issue
folder (#173) draws a row of five small boxes under its title, one per
workflow phase: `plan`, `implement`, `check`, `merge` and `wrap up`. The row
is worked out from the checklist's active block alone (the steps after its
last `## Revision N` heading; [devagent-formats.md](devagent-formats.md)),
so it is the checklist's view: the box outline keeps showing the `WBS.md`
state, and the two may disagree. The row's source is the checklist alone,
never devagent's portfolio JSON: the document carries an issue's next step
but not every step and glyph a row shows
([devagent-formats.md](devagent-formats.md#what-comes-from-the-portfolio-json)).
A leaf with no `issue:` value, no issue folder, or no checklist in it, draws
no row. Every box is 78 high and rows
are 92 apart, row or not.

Steps join phases by **name**, never by number, because devagent #558
renumbered its steps and checklists on disk use three numbering schemes with
the same 25 names (`gantry/phases.py` `STEP_PHASES`):

| Phase | Steps |
|---|---|
| plan | `pull`, `research`, `draft`, `spike`, `scope`, `improve`, `prune`, `tighten`, `branch` |
| implement | `implement` |
| check | `quality`, `document`, `commit`, `analyze`, `draftmr`, `review`, `redmr`, `preship`, `ship`, `mergetoall` |
| merge | `mergemr` |
| wrap up | `updatewbs`, `impact`, `lessonslearned`, `cleanup` |

The next step is the active block's first step that is not `x` or `-`. Each
phase takes the first look that applies:

1. `not in this workflow`: no step of the phase is in the active block, or
   every one there is `-` (a dash);
2. `done`: the phase comes before the next step's phase, or there is no next
   step (a green check);
3. the next step's phase takes that step's glyph: space or `~` is `current`
   (a steady green dot), `!` is `stuck`, `P` is `parked` and `?` is
   `blocked outside` (each its glyph);
4. `ahead`: after the next step's phase (an empty box).

The whole row is `unknown` (a crossed box in every cell), never a check or a
dot, when the checklist has a problem anywhere in the file, a step in the
active block has a name not in the table, the checklist could not be read,
the issue folder was skipped, or the site's records were not read. The green
is the `--done` token in `leaf_colours.css`, distinct from the `xsite` teal;
every paint rule in `gantry/templates/leaf_phases.css` sits under `.ph-row`
(only the `.ph-svg` wrapper rule does not) and outranks the node's text and fill rules. Nothing blinks: a build cannot
know that a step is running now.

The box's full form gets its own tooltip, the node's text and then the
row: `phases: {runs}`, where adjacent phases with one look share it, for
example `phases: plan done; implement current; check, merge, wrap up ahead`,
or `phases unknown: {why}`. `{why}` is one of
`checklist.md has no step line`,
`checklist.md has no step after its last revision heading`,
`checklist.md has a step glyph devagent does not write`,
`step {number} has a name this Gantry does not know`,
`devagent records not read: {reason}` (the site's records),
`issue folder {reason}` (a skipped folder, such as `is a link`), or the
record's own reason (such as `checklist.md is not valid UTF-8 at byte 3`).
The compact (dot) form keeps the node's tooltip. The page's embedded data
carries each leaf's five look names (`phases`), never a leaf's reason or any
checklist text; a site whose records were not read has its panel line
(below), reason included, in the embedded panel as in the page.

The legend, which is not `aria-hidden`, says
`Workflow phase row, left to right: plan, implement, check, merge, wrap up, from each issue's checklist.md`,
shows one cell of each look beside its word (`done`, `current`, `stuck`,
`parked`, `blocked outside`, `ahead`, `not in this workflow`, `unknown`),
and states the build-machine limit:
`The row shows this build machine's copy of each checklist, which may lag an issue running on another machine.`
A checklist's changes usually reach the planning repository only at
devagent's cleanup of its own issue, on the machine that made them
([devagent-formats.md](devagent-formats.md)).

### The schedule

The schedule spreads every open leaf, linked or not, across 1 to 8 agent
lanes (a page control, default 4). The page always uses its own default and
never the portfolio file's lanes: this schedule ignores the operator's
attention. A leaf with an estimate (#10) takes its midpoint; a leaf with
none takes `default_unit_hours` from the installation config and is marked
unestimated. When a lane comes free it takes the ready leaf (every
predecessor finished) with the most urgent effective priority, then the
earliest in `WBS.md`. A lane with nothing ready waits for the next finish.
Leaves with no link appear only here.

Rows group by epic or by lane; by epic, each epic's row expands to list its
leaves ("Expand all epics" and "Collapse all"). One line says which limit
sets the finish: `With {lanes}, the dependency chain sets the finish.` when
the plan ends no later than the heaviest chain of waits, else
`With {lanes}, capacity sets the finish.`; `{lanes}` reads `1 lane` or
`4 lanes`. The schedule is labelled
`agent capacity only; ignores operator attention; the week view is the plan`.
Resting on a bar, tapping it or tabbing to it pins its leaf in the
[leaf details pane](#the-leaf-details-pane), which adds the leaf's lane and
days in the current plan and its role in the schedule.

The scheduler is `gantry/schedule.py`, a plain function over leaf data with no
page or site code in it. The page's copy, `gantry/static/schedule.js`, matches
its `plan` line for line and is inlined into the page, and
`tests/test_schedule_agreement.py` holds the two to the same start, end and
lane for every leaf, calling the page's copy through the page-script harness.
`tools/check_schedulers.py --config FILE --out DIR` runs the same comparison on
real sites; it refuses a `DIR` inside the repository and prints only counts.

### The leaf details pane

One pane, named `Leaf details`, keeps one pinned leaf's details in view,
from either the network or the schedule (#80). Until a leaf is pinned it
reads `Hover over a leaf, tap it or tab to it to see its details here.`

- **What pins.** A mouse or pen resting 300 ms on a box or a bar, a click or
  tap on one, focus moving to one, or a link to the leaf
  ([Anchors and links](#anchors-and-links)). A touch never rests; moving within one
  item, or from a bar onto its priority dot, keeps the rest, and leaving the
  item, pinning another way, `Escape`, or a redraw that replaces the item
  cancels it. A chip is not its leaf:
  focusing or clicking a chip pins nothing, and moving onto a chip leaves
  the box. Two focus moves pin nothing: focus returning to the element that
  last had it (as when the window comes back), and the page's own focus
  when it pins or unpins. Pinning a new leaf while focus is inside the pane
  moves focus to the new `Unpin`. Leaving a pinned leaf changes nothing.
- **Unpinning.** The pane's `Unpin` button, or `Escape` when no requirement
  is selected. If focus was inside the pane, it goes to the item that last
  pinned the leaf, else to the leaf's first drawn item in that item's view,
  then in the other view, else to the pane itself; focus anywhere else
  stays where it is, and the page does not scroll.
- **Content.** In order: the pin line, `Pinned:` with the key and the
  `Unpin` button; the leaf's own lines; when the leaf has a network box, its
  earliest slot, slack, what it waits on and unblocks, and its trace size;
  and its schedule line in the current plan, which a lane change rebuilds
  without moving the pin. The pinned leaf's trace lights in the network and
  its bars are outlined in the schedule, through any regrouping or
  expanding.
- **Status.** One status element (`#pin-status`, polite, visually hidden)
  is never rebuilt. It reads `{key}: {title}.` on each new pin and
  `Unpinned.` on each unpin; pinning the same leaf again, or `Escape` with
  nothing pinned, writes nothing.
- **Layout.** From 900 px wide the pane is a sticky right-hand column 320 px
  wide beside the page, below the [navigation bar](#the-navigation-bar),
  scrolling on its own when it is taller than the window. Below 900 px it is
  a bar fixed to the bottom of the window, at most 45% of its height, shown
  only while a leaf is pinned, and the page gains as much padding at its
  foot so its last lines scroll clear. In print the pane is hidden.
- **Hidden work.** A page whose work section is hidden (`This site has no
  leaves.` and the other status lines) has no pane and no status element.

### Two limits, the summary and the marks

These figures come back from the prototype (#10).

**Two limits on the finish date** sits above the network. One bar sums the
low and high hours of the named critical chain, labelled
`Critical chain ({n} leaves)`; the other sums the scheduled leaves' totals
(`hours_lo` to `hours_hi`), labelled `All {n} scheduled leaves`. Both share
one scale, 560 units for the larger total. Each value carries its N: the
chain's unestimated leaves, and the site's. The caption reads
`At {hpd} agent-hours a day, the critical chain is {a} to {b} working days and all open work is {c} to {d}. With one operator, the total sets the finish date. The chain decides order: its first leaf has to start early enough that the chain is not the last thing left.`
and, when the site's N is above 0, adds ` The total includes {n} unestimated leaves.`

**The schedule summary**, beside the limit line, reads
`With {lanes}, all open work ends around working day {end} and the critical chain around day {crit}. The chain alone needs {chain} days; the work spread evenly across the lanes needs {even}. The lanes are busy {busy}% of the time.`
"Critical chain" here is the critical path the network names
([Critical leaves and the critical path](#critical-leaves-and-the-critical-path));
its day numbers follow [Day numbers](#day-numbers). A site where no open
leaf waits on another has no chain: the summary reads
`With {lanes}, all open work ends around working day {end}. No open leaf waits on another, so there is no critical chain; the work spread evenly across the lanes needs {even}. The lanes are busy {busy}% of the time.`,
the chain row of Two limits says `none: no open leaf waits on another` and
draws no bar, and its caption reads
`At {hpd} agent-hours a day, all open work is {c} to {d} working days. No open leaf waits on another, so there is no critical chain, and with one operator the total sets the finish date.`
These no-chain texts are chosen only when the network draws nothing. When
it draws leaves that wait only on another site and no local link, the
summary reads
`With {lanes}, all open work ends around working day {end}. No open link joins two leaves of this site, so there is no critical chain; the work spread evenly across the lanes needs {even}. The lanes are busy {busy}% of the time.`,
the chain row says `none: no open link joins two leaves of this site`, the
caption reads
`At {hpd} agent-hours a day, all open work is {c} to {d} working days. No open link joins two leaves of this site, so there is no critical chain, and with one operator the total sets the finish date.`
and the hours note reads `No open link joins two leaves of this site.`
The figures are the same either way. When the site's N is above 0 the summary
adds ` The plan ` followed by
`includes {n} unestimated leaves ({m} on the critical chain)` (or
`includes 1 unestimated leaf ({m} on the critical chain)`) and a full stop;
the no-chain summary adds the plain `includes {n} unestimated leaves` (or
`includes 1 unestimated leaf`) instead.
It carries `data-unestimated` (the site's N) and `data-unestimated-chain`
(the chain's). The server writes it for the default lanes and the script
rewrites it on every change; both sum in the same order and round half up,
so the two texts agree.

**The finish marks.** The schedule draws `mk-end` at the day all work ends
and `mk-crit` at the day the critical chain ends, each carrying the site's
N and a tooltip that names it.

**Priority marks.** A bar whose leaf's own priority is P1 or P2 carries a
dot (`pr-hi`); one whose own priority is P0 carries a ringed dot (`pr-p0`).
The schedule's legend names both, `P0` beside `P1 or P2`.

### Day numbers

The page and the index count working days at 6 agent-hours a day and turn a
plan's end into a day number in one of two ways.

- The summary (`around working day {end}`, `around day {crit}`) and the
  gantt's `aria-label` round half up to a whole day, so they can read day 0
  for a plan that ends in its first half day. Python (`_round`) and the page
  script (`Math.round`) round alike, so the server's summary and the
  script's agree. The finish marks' tooltips also say "around" but show up
  to one decimal (`ends around day 1.3`).
- A day the plan ends **in** rounds up, never below 1 (`plan_finish_day`,
  and `gantryTrace.endDay` in the page script): the index's
  `finishes working day {day}`, at the default 4 lanes, and the path box's
  end-day line, at the chosen lane count.

So a plan that needs 8 agent-hours ends around working day 1 on the page
and in working day 2 on the index. When the plan schedules any work, the
schedule's prose says so:
`The index page gives this plan's finish as the working day it ends in at the default {lanes}, counted up; the summary below rounds to the nearest day, so at {lanes} the index can read one day later.`
The index is written by a full build only; a `gantry build --site` build
writes the page and no index.

### Unestimated leaves and their labels

A leaf with no time value in its `est` is scheduled at the default unit and
is **unestimated** (#10, #13). Its box carries the `unest` class
and its tooltip ends `· unestimated`; its rolling-wave circle is drawn at
the default unit. Every figure built on unestimated hours says so and
carries `data-unestimated="N"`, N = 0 included; the fragment shows only
when N is above 0:

- each lane's label in the network's gutter: that epic's own unestimated
  leaves, with `includes {n} unestimated leaves` (or
  `includes 1 unestimated leaf`);
- the hours note under the network: the unestimated leaves on the heaviest
  chain, ending `; includes {n} unestimated leaves`;
- the caption directly above the schedule, `dates include {n} unestimated leaves`
  (or `dates include 1 unestimated leaf`), with the site's N: any leaf's
  start depends on the whole schedule.

The header names the estimates file read, `Estimates read from {name}, dated {date}.`
or `Estimates read from {name} (no date).` for a configured file whose name
has no date, or `Estimates read from {name} (its name's date {date} is not a valid date).`
for a configured file whose name's date is not a valid date, then the
site's non-time quantities, `Not in any hour figure: {parts}`, where each part is
`{quantity} {unit} ({n} leaves)` and parts are joined with `; `.

### Missing or unreadable

The panel lists each report entry's message, in the report's order, with
two changes:

- the issue-less leaves are one count, at the first of them:
  `{n} leaves have no issue: id and are named by outline position`, or
  `1 leaf has no issue: id and is named by outline position`;
- each leaf held out by a cycle reads `WBS.md line {line}: {key!r} waits on a cycle`.
- the unestimated leaves are one line per `est:` class, at the first of
  them: `{n} leaves with {what} are unestimated: {keys}`,
  or `1 leaf with {what} is unestimated: {keys}`,
  where `{what}` is `no est:`, `a placeholder est:`, `a non-time est:`,
  `an unparseable est:` or `a zero-hour est:`. `{keys}` lists at most 20 keys, in report order.
  A longer list is written `{keys} and {more} more`, where that `{keys}` is
  its first 20 and `{more}` counts the keys left out; `{n}` stays the
  class's total.
  It is left out of the network and the schedule, and the rest of the page
  renders.

A site whose devagent records were not read at all (the read failed or
raised) ends its panel with one more line,
`Phase rows show unknown: this site's devagent records were not read ({reason})`,
so the index's count for that site rises by one (#173); a single
unreadable checklist is named only in its box's tooltip.

With nothing to list, the panel says `Nothing is missing or unreadable.`
It says so too when its only lines are informational: the
`models_from_estimates_file` count line (#14) is listed and the all-clear
follows it.
A site whose `WBS.md` has no nodes shows `This site has no leaves.`, one
with leaves but none open shows `This site has no open leaves.`, and one
whose open leaves all wait on a cycle shows
`Every open leaf waits on a dependency cycle, so nothing can be scheduled; the panel lists them.`;
none of them draws a network or a schedule.

### Finished leaves

Below the panel, a plain list headed `Finished leaves` has one line per
finished leaf, in `WBS.md` order: its key, then its issue id or
`no issue id`, then its title, joined by ` · `. It is always shown and never
collapsed, so a link into it lands in every browser. With no finished leaf
it says `No leaf is finished yet.`

### Reading the trace

A site is in the trace when its `[site.<name>]` table sets `requirements`
([requirements-format.md](requirements-format.md)). Every page the build
writes carries the site's trace (#20) in its data, as `trace`, built from
the `SiteTrace` that `gantry/trace.py` computes from the leaves'
`satisfies:` keys; the page never walks the links itself. A site not in
the trace whose leaves name no requirement renders as before: no chips, no
requirements panel and no trace report, unless it has verification
evidence (below), which gives it the trace report.

- **Chips.** Each full box in the network carries, in the gap under it, a
  chip for each ID its leaf's `satisfies:` names that resolves, in the
  order written: up to three, then `+{n}` for the rest. A chip shows an ID
  of the site's own namespace without it (`FR-1`) and any other with it
  (`life:BR-1`). A label over 12 characters keeps its code and number whole
  and shortens its namespace with `…` (`devag…:FR-12`); a code and number of
  10 or more characters is cut plainly, and two namespaces that share a
  prefix can read alike. The full ID is always in the chip's tooltip, and the row stays inside the box's width: what does
  not fit folds into `+{n}`. A circle or a schedule bar lists every ID in
  the leaf details pane, on a `Satisfies:` line. A circle in the row under a
  box stays below its chips: its radius stops at 100 hours' size (see
  [Rolling wave](#rolling-wave)). A lane whose last row carries chips gains
  12 units of room under that row (the chip row and its gap), so the chips
  stay inside their lane; the room is kept in both views, so in
  Rolling wave it shows as a gap when the leaf is a circle. A business
  requirement (the installation's `br_namespace`) is a chip and a row
  only: its text is never on a worksite page.
- **Requirements panel** (element id `requirements`, headed
  `Requirements`). Shown on a site in the trace, and on any site with a
  row: one of its leaves names an ID that resolves and one of its leaves
  serves it. A site outside the trace whose only leaves naming a
  requirement are skipped has no panel. Under the heading, the line
  `Select a requirement, or a chip under a box, to mark the leaves that serve it: a solid outline serves it directly, a dashed one through refinement or a use case's needs. Select it again, or press Escape, to clear. While a leaf in the network is pinned, its trace hides the selection's marks in the network until it is unpinned.`
  and then the line
  `A selection also marks the open leaves its serving leaves wait on, with a dotted outline, and the chain with the most hours with a heavier one. A leaf that serves it at objective only is faded.`
  The panel lists the site's own requirements (when it is in the trace)
  and every other requirement one of its leaves names that one of its
  leaves serves, directly or through refinement or a use case's needs: a
  skipped leaf serves nothing, so a requirement only skipped leaves name has
  no row. The site's own requirements keep their rows, `0 open` included.
  All of them are listed together, grouped by layer under
  `Business requirements`, `Business rules`, `Use cases`,
  `System requirements`, `Functional requirements`, `Quality attributes`,
  `External interfaces` and `Constraints`. A row is the ID, the
  requirement's text and its serving leaves counted: `{n} open` always,
  then `{n} waiting on a cycle` and `{n} finished` when above zero, joined
  by `, `. "Open" counts the serving leaves the page draws: the counts stay
  this site's, and a leaf on another site is shown in the panel below and
  the path box, never counted here. When a row has
  held-out or finished serving leaves, a `serving leaves not drawn` button
  opens a list of them: key, issue id (or `no issue id`), title, then
  `waiting on a cycle` or `finished`, joined by ` · `. A row with neither
  has no such button. In a full build, a row whose ID is another site's
  namespace, when that site has a page in this build, is followed by a link
  to that page, its text the site's name (see the ID links below). After
  the lists comes the path box (element id
  `req-path`; see [The path to a requirement's work](#the-path-to-a-requirements-work)).
- **Served from other sites** (element id `served-elsewhere`, headed
  `Served from other sites`; #21). In a full build, a site in the trace
  lists every leaf on another read site that serves one of its own
  requirements, directly or indirectly, a skipped leaf never. The panel
  follows the requirements panel, and a site with no such leaf has none,
  as does every page of a `--site` build, which reads no other site. The
  leaves come in config order, then in `WBS.md` order. Each item is the
  leaf's site, issue id (or `no issue id`) and title, then its state
  (`open`, `finished`, or the leaf's mark, such as `in progress`), then the
  IDs it names, as written and joined by `, `, all joined by ` · `. The
  site, issue id and title link to the leaf, `<name>.html#leaf-<key>`, when
  its site has a page in this build; else they are plain text. Selecting a
  requirement lights each item that serves it, a solid outline for direct
  and a dashed one for indirect, as the network does; these lights never
  dim the network.
- **ID links** (#21). An ID links to `<name>.html`, the page of the site it
  names, only when that namespace is another site's, is not
  `br_namespace` (a site may share that name), and that site has a page
  in this build: on a requirements row, after its button, and on each ID
  of a panel item. Chips stay unlinked, because a chip is a control and a
  link inside a control is invalid, and so do the script's `Satisfies:`
  lines. A page whose target site fails to render is rendered again
  without the link. A page whose target fails to *write* keeps its link,
  the same limit the boxes on another site carry.
- **Selecting a requirement.** A click or tap on a chip or a panel row, or
  Enter or Space on a focused one, selects it. Every serving leaf the page
  draws is marked, in the network (boxes and circles) and in the schedule:
  a direct one with a solid outline, an indirect one (through `refines:`
  or a use case's `needs:`) with a dashed one, so the two never differ by
  colour alone. Every open leaf those leaves wait on is marked upstream
  (not for a constraint, which gets no path), with a dotted outline, and the chain with the most hours with a heavier
  one (#77, below); the rest dims. A drawn leaf that serves the
  selection at objective only (#79) is also faded to between a marked and
  a dimmed leaf (`req-objective`, opacity alone, so it keeps its outline).
  A collapsed epic row in the schedule
  shows `{n} lit` for its marked leaves, served and upstream together, one
  form for every count. It takes the line under the lane's subtitle,
  right-aligned at the label column's edge, so it overprints neither the
  lane name nor a long subtitle. Its width is taken as 0.6 em a character
  (6.6 px at its 11 px), as the chips' is: alone on its line it fits up to
  43 characters. Selecting the same requirement again, or Escape,
  clears the selection; selecting another replaces it. A requirement with
  no drawn serving leaf and no upstream leaf marks its row and chips and
  dims nothing; one whose serving leaves are all held out but wait on
  leaves the schedule plans marks those leaves upstream.
- **Use cases.** Selecting a use case also marks the panel rows and chips
  of the requirements it needs, and lights its serving set: the leaves
  that name it (direct) and every leaf serving a requirement it needs,
  directly or through refinement (indirect). So a leaf naming an `FR`
  that refines an `SR` the use case needs is lit, marked indirect.
- **Selection and the pin.** A selection persists while a leaf is pinned.
  The pinned leaf's dependency trace shows over the selection, and its look
  wins while the leaf is pinned. Unpinning, not leaving the leaf, restores
  the selection. One `Escape` clears the selection if there is one, and
  otherwise unpins. A chip is not its leaf: focusing or clicking a chip pins
  nothing. While a leaf in the network is pinned, the network shows its
  trace and not the selection's marks, so a selection shows in the network
  only after `Unpin`: with a selection showing, `Escape` clears it instead.
- **Trace report** (element id `trace`, headed `Trace report`). Shown on
  any site whose report has an item, in the trace or not, or with
  verification evidence (below); a site in the
  trace with nothing to report has no `trace` element, though the build
  still prints its line. One line per category, `{label}: {n}`, then its
  items (an empty category reads `{label}:` then `none`, as in
  `Refinement cycles: none`): `Unreadable files`, `Malformed entries`,
  `Duplicate IDs`, `Misplaced requirements`, `Refinement cycles` and
  `Undefined IDs`, each item `{source} line {line}: {message}`, or
  `{source}: {message}` for a whole file; then, for a site in the trace
  in a full build, `Undefined IDs on other sites`, each item
  `{site} WBS.md line {line}: {message}` for another site's leaf naming an
  ID of this site that names no requirement (the report's
  `undefined_foreign`, #21; its source is `{site} WBS.md`); then, for a site in
  the trace, `Unserved requirements`, each item an ID, and `Untraced open leaves`,
  each item a key and its title. The unserved label carries the report's
  scope. In a `--site` build (`site`) it is
  `Unserved requirements (served only within this site)`, the scope worded
  `served only within this site`. In a full build
  (`installation`) it is the bare `Unserved requirements` when every site
  was read, and `Unserved requirements (not counted: {sites})` otherwise,
  the label `not counted: {sites}` naming the sites not read. A scope this
  Gantry does not know reads `scope: {scope}`. A requirements
  file is named `the requirements file`, never by its path. Nothing in the
  report stops the page rendering.
- **Verification** (#74). A site has verification evidence when its
  `[site.<name>]` table has a `verification` key, or another site's results
  file holds a test linking one of its requirements
  ([verification.md](verification.md#verification-state)). Only such a
  site's page shows verification; a page without evidence renders and
  prints as before: no state, no `linked tests` and no verification
  category, and its `trace <site>:` line keeps #20's form. Its embedded data
  still gains `"verification": null`, so its bytes differ from a page made
  before #74 while what it shows does not. The requirements panel keeps the
  condition above: a site with evidence and no requirements row gets the
  trace report and the line, but no requirements panel. When the build
  could not decide the states ([verification.md](verification.md#verification-state)),
  a site with a `verification` key shows
  `Verification states not decided: this build read no states, so no requirement is shown as verified or unverified.`
  in its trace report, before #20's categories, and no state, no
  `linked tests` and no verification category; its line keeps #20's form.
  A site with no key renders as before.
- **A row's state.** On a site with evidence, each requirements row with a
  state shows it after its button and site link: one of #72's words,
  `verified`, `failing`, `results not read` or `unverified`. Then, each
  after ` · `, the row's notes in #72's texts (`some results not read`,
  `1 test errored without a link` or `{n} tests errored without a link`)
  and what sits below it, `below ({via}): {text}`, `{via}` being `needs`
  or `refines` and `{text}` #72's counts (`1 verified, 1 unverified`). A
  business requirement's row has no state. A row of another site's
  requirement, which a leaf of this site names, shows that requirement's
  state, decided across the installation.
- **Linked tests.** A row with at least one test linking it ends with a
  `linked tests` button (`requirement-tests`, `aria-expanded`) that opens
  its list: one line per test, its classname, name, outcome and results
  file joined by ` · ` (an empty classname or name left out), then one line
  per results file those tests come from, in config order:
  `{file}: run {time}{zone}, {commit}`, or `{file}: no run time, {commit}`
  when the file gave no time. `{zone}` is empty for a timestamp with a
  zone, `(no zone, read as +00:00)` for one without, and
  `(the file's modification time)` when the time is the file's;
  `{commit}` reads `commit {commit}` or `no commit`. A results file is
  named by its label (`site.<name>.verification[2]`), never its path. A
  test's classname and name are each cut to 200 characters, a longer one
  keeping 199 and ending with `…`, before they are escaped. Neither list
  is capped: a page costs about 100 bytes per drawn test, each drawn in
  the HTML and in the embedded data, linear in the tests. One 62 MiB
  results file of 938,528 tests made a 90 MiB page; the reader now
  refuses a file of more than 100,000 tests, and a build past 400,000
  ([refusals](verification.md#refusals)), and a requirement's tests are
  drawn again on every page that shows its row.
- **Verification categories.** On a site with decided evidence, the trace
  report lists eight more categories after #20's, in #20's forms, in this
  order: `Failing requirements`, `Unverified requirements`,
  `Use cases with no workflow test run`, `Unreadable results files`,
  `Malformed verifies links`, `Duplicate tests`,
  `Errored tests with no link` and `Verifies links naming no requirement`;
  then `Results files not read, any site`. A requirement item is its
  label. `Failing requirements` lists the site's failing requirements,
  then each of its failed or errored tests whose links name no requirement
  or were not read whole, as its test line. `Unverified requirements` lists
  the site's own requirements whose state is `unverified`, in catalog order,
  constraints included; one reading `results not read` is in no category. A report
  item is `{file} · {test}: {message}`, `{test}` being its classname and
  name joined by ` · `, or `{file}: {message}` for a whole file. The last
  category lists every results file of the installation that was not
  read, each `{file}: {message}`, the message `not read` when #72 gives
  none. A category's count is its items: a reader's closing "more entries"
  line is one item.
- **The `verification` data.** `null` on a page without evidence, and
  `{"decided": false}` on a keyed site whose states were not decided.
  Otherwise an object with exactly the keys `decided` (true), `rows`,
  `files`, `report` and `unread`, every record an array. `rows` has
  `[id, state, notes, contribution, tests]` for each requirements row
  that is not a business requirement's, in row order: `state` is #72's
  key (`results_not_read`, not its word), `contribution` is
  `[via, text]` or null, and `tests` holds `[classname, name, outcome, file]`
  per linked test. `files` has `[file, site, time, time_source, commit]`
  for each results file a row's test names. `report` has
  `[category, items]` per category in the order above: a requirement
  item is `[id, label]`, a failing test `[file, classname, name, outcome]`
  and a report entry `[file, classname, name, message]`, null for a part
  it does not have. `unread` has `[file, message]`.
- **The `trace` data.** An object with exactly the keys `in_trace`,
  `scope`, `requirements` (one record per row: `id`, `label`, `layer`,
  `text`, `threshold` and `objective` (the row's statements, null when it
  has none and always for a business requirement, #79), `needs`,
  `objective_only` (the keys of this site's leaves serving the row at
  objective only, in WBS order, whatever their state) and
  `objective_only_foreign` (such leaves on other sites, as indexes into
  `foreign`), `light`, `held`, `finished`, `foreign`, `counts`, `path` and
  `threshold_path`, below), `leaves` (each
  drawn leaf naming an ID that resolves, with its IDs and labels),
  `report` (each category with its items), `not_read` and `foreign`
  (#21). `not_read` is the sites a full build did not read, in config
  order, and `null` in a `--site` build. `foreign` holds one record per
  leaf in the "Served from other sites" panel:
  `[site, key, issue, title, state, open, ids, href]`, `ids` being
  `[id, label, href]` per ID and each href null when it does not link. A
  row's `foreign` is its light set there, `[index, how]` pairs, the index
  a position in `foreign`, never a key, so a key on two sites never
  meets. Records are arrays, and the
  light sets are computed at build time from the serving sets: the page's
  script maps a selection to marks with `gantryTrace.marks`, a function
  with no DOM access, and looks every key up in a `Map`.

### The path to a requirement's work

Selecting a requirement or a use case (#77) also shows the path to its
serving work: what has to be done, and in what order, before the work that
serves it is finished. The build computes it (`gantry/path.py`) and words
it in each trace row's `path`; the page's script only draws it.

- **The path set.** From each serving leaf the page draws (the row's
  targets) and each held-out serving leaf, the build follows `depends_on`
  links backwards, through open leaves, and keeps every leaf the schedule
  plans. A finished leaf is never in it: a link joins open leaves only.
  The targets keep their mark, direct or indirect; every other leaf of the
  set is upstream, even one that serves another requirement. A use case's
  targets are its serving set, above.
- **The order.** The set is worked in one lane by the schedule's own rule:
  a leaf comes once everything it waits on is done, the most urgent
  effective priority first, then the lowest WBS position, each leaf keeping
  its site-wide effective priority.
- **The chain.** The chain of waits with the most hours over the set, a
  leaf that waits on nothing in it being a chain of one; a tie goes to the
  leaf earlier in `WBS.md`. Its hours are the schedule's own chain walk
  over the same leaves.
- **The marks.** In the network (boxes and circles) and the schedule, an
  upstream leaf has a dotted outline (`req-upstream`) and each chain leaf a
  heavier one (`req-chain`), beside direct (solid) and indirect (dashed);
  the heavier outline composes with the other three. On a circle it is
  drawn outside the shape, so a 1-hour dot keeps its model colour. On a
  schedule bar it is a pair of rails just above and below the bar, as
  wide as the bar, so it lies over no other bar and does not show
  through an unestimated bar's see-through fill. The bar keeps its
  solid, dashed or dotted outline, drawn under its fill, so a bar a pixel
  wide keeps its model colour. Like any marked bar's, that outline
  reaches about 1 px past the bar's ends, so a bar under about 2 px wide
  beside a marked bar, before or after it, can be mostly or entirely
  covered by it, and a bar under about 3 px wide between two marked bars
  can be covered entirely. The path box still lists every leaf. Upstream
  leaves are not dimmed. A pinned leaf's dependency trace wins while it
  is pinned, and the marks return when it is unpinned.
- **The box** (element id `req-path`, after the layer lists, so selecting
  never moves a row). Hidden with no selection and for a constraint. In
  order: the schedule label (`agent capacity only; ...`) when the path has
  leaves; the record's `lines`; the end-day line; the path's leaves in work
  order, each its key, issue id (or `no issue id`), title, hours with
  ` h`, its mark (`direct`, `indirect` or `upstream`), then `chain` for a
  chain leaf, joined by ` · `; then, when the path is not whole,
  `incomplete` and one line per reason. Everything is inserted as text. The
  box is rebuilt when the selection changes; a lane-count change rewrites
  only the end-day line, an `aria-live="polite"` region.
- **The texts.** The heading is
  `{n} leaves, {hours} agent-hours to finish its serving work`, or
  `1 leaf, {hours} agent-hours to finish its serving work`; when every
  serving leaf is held out,
  `{n} upstream leaves, {hours} agent-hours feed its held-out serving work`
  or `1 upstream leaf, {hours} agent-hours feed its held-out serving work`.
  ` ({n} unestimated)` follows when the path holds an unestimated leaf.
  Then `Longest chain: {hours} agent-hours, about {days}`, the days
  `{n} working days` or `1 working day`. Hours are half up to one decimal,
  a whole number bare. The end-day line is
  `In the current schedule on {lanes}, its serving work ends in working day {day}`.
- **D against E.** D, the chain's days, is its hours at 6 a day, half up
  with no floor: a chain under half a day reads "about 0 working days", as
  the summary's chain days can. E is the working day the schedule at the
  chosen lane count ends the targets' work, counted up as the index counts
  ([Day numbers](#day-numbers)), so E can read a day later than the
  summary's "around working day". E follows the lane control; with no
  target (every serving leaf held out) there is no end-day line.
- **The reasons.** `incomplete` lists `{key} waits on a cycle` for each
  held-out serving leaf, then `{key} waits on {text}` once for each
  distinct foreign entry of the path's leaves (`{keys} wait on {text}`
  when several leaves hold it, their keys joined by `, `). The text is the leaf's foreign wording
  ([Foreign entries](#foreign-entries)); in a `--site` build it is followed
  by `not checked in this build`, and in a full build an entry found
  finished is not there to be a reason. A held-out serving leaf's own
  foreign entries are not named, on purpose: its hold is the reason. In a
  full build (#21), each open serving leaf on another site adds
  `also served on {site} by {issue}, which this page does not plan`, and,
  last, when the build did not read every site,
  `sites not read: {sites}`: a site not read may hold leaves that serve the
  row, so even a fully served row says so. Both come only on the site's own
  rows; a row of another namespace keeps the `--site` forms.
- **Empty cases.** With no open serving leaf, the box shows one line and
  no list or figures: `No leaf on this site serves it` or
  `Its serving work on this site is finished`. The unscoped
  `No leaf serves it` is for a site's own row in a full build that read
  every site (#21). `Its serving work is finished` is for a site's own row
  in any full build, since its finished count holds every read site's
  leaves; when a site was not read, the row's `sites not read` reason says
  so. A row with an open serving leaf only on another site
  has the state `path`, no list, and its reasons.
- **The `path` record.** Exactly the keys `state` (`path`, `unserved`,
  `finished` or `constraint`), `lines`, `order` (`[key, mark]` pairs in
  work order), `chain`, `targets`, `end_day` (E at the default lane count,
  or null) and `incomplete` (the worded reasons). The script reads it
  through `gantryTrace.marks`, whose result gains `upstream` (keys in work
  order) and `chain`.

#### Threshold and objective

A requirement may state a threshold and an objective, and a leaf may serve
it at objective only (#79; [requirements-format.md](requirements-format.md#threshold-and-objective)).
The leaves that are not objective-only are its **gating** leaves.

- **When the box splits.** When an open objective-only leaf serves the
  selection (drawn, held out, or, on a row the full build's trace covers,
  on another site), the box has two sections. **Threshold**: the threshold
  statement, when the row has a non-empty one; the schedule label when the
  threshold path has leaves; the threshold's figures; its end-day line,
  E_t; one line per objective-only leaf the threshold work waits on; and
  the threshold's reasons. **Objective**: the objective statement; the
  schedule label; #77's figures worded for all its serving work; the end
  day E; and #77's reasons. Then the work order: the threshold path set,
  in its own work order, a divider, and the rest of the path set in the
  path's work order. There is no divider when either list is empty, and no
  empty list. Both sections are agent capacity only.
- **The threshold path set** is #77's path set built from the gating
  leaves instead of every serving leaf: the scheduled gating leaves are its
  targets, and the walk follows `depends_on` back from them and from the
  held-out gating leaves. An objective-only leaf a gating leaf waits on,
  directly or through other leaves, is in it: the tail is delaying the
  threshold, so the box names it and its figures count it. Every #77 rule
  that names serving leaves uses gating leaves instead: the held-out walk,
  `{key} waits on a cycle`, the other-site reason and the empty cases. So a
  held-out objective-only leaf, or an open one on another site, never makes
  the threshold section incomplete. The objective section keeps #77's
  rules.
- **E_t against E.** E_t is the working day the schedule at the chosen
  lane count ends the gating leaves' work: the end of the last threshold
  target, by `plan_finish_day`'s rule. E is #77's. The schedule is
  unchanged: an objective-only leaf is not ranked lower. E_t equals E
  whenever a gating leaf ends the row's work last, whether the tail ended
  earlier or took the lanes first and delayed the threshold, so E_t equal
  to E alone does not say the tail is delaying it. A lane change rewrites
  both lines (`path-end-t` and `path-end`, each an `aria-live="polite"`
  region). With no scheduled
  gating leaf there is no E_t line.
- **Row marks.** In the threshold list each row takes #77's marks with the
  threshold targets as the targets, then `objective` for an objective-only
  leaf, then `chain` on the threshold's own chain; so an objective-only
  leaf the threshold work waits on reads `upstream · objective`. In the
  rest of the list the rows keep #77's marks, then `objective`, then
  `chain` on the path's chain. The two chains are intended to differ: the
  graph's `req-chain` marks follow the whole selection's path, and the
  threshold list's `chain` word follows the threshold's.
- **No split.** With no open objective-only leaf the box is #77's, with
  each statement the row has shown above it under its section word (an
  empty statement shows the word alone). A constraint has no box.
- **The `threshold_path` record.** null when the row does not split, and
  for a constraint; else exactly the keys of `path` computed over the
  threshold path set (`state`, `lines`, `order`, `chain`, `targets`,
  `end_day` as E_t at the default lane count, `incomplete`), then `waits`
  (the worded waits-on lines), `rest` (`[key, mark]` pairs of the path set
  outside the threshold's, in the path's work order) and `objective_lines`
  (the row's `path` lines with the heading worded for all its serving
  work). `path` itself is unchanged. `gantryTrace.marks`' result gains
  `objective`: the drawn serving leaves in the row's `objective_only`, in
  row order.

- **The texts** (#79). When the box splits, its two sections are headed
  `Threshold` and `Objective`. The threshold's heading is
  `{n} leaves, {hours} agent-hours to finish its threshold work` or
  `1 leaf, {hours} agent-hours to finish its threshold work`; when every
  gating leaf is held out,
  `{n} upstream leaves, {hours} agent-hours feed its held-out threshold work`
  or `1 upstream leaf, {hours} agent-hours feed its held-out threshold work`.
  Its end-day line is
  `In the current schedule on {lanes}, its threshold work ends in working day {day}`,
  and each objective-only leaf the threshold work waits on adds
  `threshold work waits on objective-only {key}`. The objective's heading
  is `{n} leaves, {hours} agent-hours to finish all its serving work` or
  `1 leaf, {hours} agent-hours to finish all its serving work`. With no
  gating leaf open, the threshold section reads `No leaf on this site gates its threshold`
  or `Its threshold work on this site is finished`, and `No leaf gates its threshold`
  or `Its threshold work is finished` under the empty cases' conditions
  above. A row of the work order serving at objective only adds the mark
  `objective`.

### Foreign entries

`--site` never resolves a foreign entry. Its page lists a leaf's foreign
`depends_on` entries, then those of each open row above it, top-down, in
the leaf's details as `{raw} (on another site)`, such as
`beta:Issue-3 (on another site)`, draws no box and reports nothing.

A full build resolves every foreign entry between reading the sites and
rendering them (`gantry/crosssite.py`). Every node's entries are checked,
leaf or row, open or finished, and each entry gets one outcome:

- **Matching.** The site half matches a configured site's name exactly (a
  different case is another name). The issue half names the node whose
  `issue:` id it is and which holds that id first
  ([Identity](#identity)); an outline position such as `1.2` is never an
  issue id, so it names nothing.
- **open**: the site is built and the node is an open leaf, or a row with an
  open leaf under it. Its box links to the leaf, or to the row's first open
  leaf in `WBS.md` order (a row has no anchor).
- **satisfied**: the named leaf is finished, or every leaf under the named
  row is. No box, no flag and no report entry, as for a local entry naming a
  finished leaf.
- **absent**: the site half names no site in this installation. Reported
  `foreign_site_absent`.
- **unresolved**: the site is in this installation but not built, with #11's
  reason (a render error included), or it is built and no node holds the
  issue. Reported `foreign_unresolved`, whose `{reason}` is
  `{site} is not built: {reason}` or `{site}'s WBS.md has no issue: id {issue!r}`.

A row's entry is reported once, at the row's line. An open leaf takes its
own entries, then each open ancestor row's, top-down; each open, absent or
unresolved target among them (one per site and issue, the first kept) is a
box, and the leaf is flagged `waits on another site`. Its details show the
flag and list each target as `{raw}: {title} (open on {site})`,
`{raw} (names a site not in this installation)` or
`{raw} (unresolved: {reason})`. A finished leaf's entries are checked and
reported but flag nothing. A leaf held out by a cycle is flagged on the
resolved leaf only (`waits_on_other_site`): the page draws no box for it.

**The box.** Each box sits in its waiting leaf's lane, in a row of its own
below the lane's leaf rows, in the leaf's column; a lane's boxes follow
their leaves' column and row order, then each leaf's target order, and
only a lane with boxes grows. A box shows `<site>:<issue>` and the target's
title, or `not in this installation` or `unresolved`; its tooltip reads
`{key} waits on {text}`, the waiting leaf's key and its details text. An open
target's box is a link (`a.fbox.fbox-open`); the others are `g.fbox.fbox-none`. A
dashed line with an arrow runs from the box's left side up the gap left of
the column and into its leaf's left side, so it crosses no other box; each
waiting leaf in a lane's column has a line of its own (up to five apart). The
legend names the box `box on another site`. The flagged leaf's box
carries a corner mark of its own (`path.xmark`) at its top-right corner and
keeps every slack and state cue; its tooltip adds `waits on another site`, and
the legend names the mark `waits on another site`.

**The schedule does not move.** A box takes no slot and changes no column,
slack, critical path or schedule figure. A leaf whose only open
dependencies are on another site (no open local link either way) is drawn
in the network's first column: earliest slot 1, slack
`none: waits only on another site`. The count sentence counts it among the
leaves that "have an open link and appear in the network", its lane's
`+N unlinked` no longer counts it, and its schedule lines in the pane say
`waits on another site` rather than that it could move anywhere. The week
plan holds the leaf until the other site's leaf finishes
([week-plan.md](week-plan.md#dependencies-across-sites)).

**A page that fails to render.** Its site is then not built. The pages that
hold an entry naming it are re-resolved, so those entries become
unresolved with the render error as reason, and re-rendered; a page that
fails then is dropped in turn, until no new page fails (at most one pass per
site). No page links to a page that was not rendered. A page that fails to
*write* is not re-resolved: a page that links to it keeps its link.

**The outcome record.** `BuildResult.foreign` maps each read site,
in config order, to the outcomes of its foreign entries, in `WBS.md` line
order. A site with none maps to `()`. An outcome records the waiting site,
the source node's key, line and whether it is a row, the entry as written,
the target site and issue, the status, and, by status: the target's key and
whether it is a row (open, satisfied), its title and href (open), or the
reason (unresolved). A leaf's `foreign_targets` is `None` in a `--site`
build (not resolved) and on every finished leaf, and `()` on an open leaf
in a full build when nothing on another site waits. For example, on the samples:

```
ForeignOutcome(site="orchard", source_key="Issue-5", source_line=10, source_is_row=False,
               raw="harbor:Issue-2", target_site="harbor", target_issue="Issue-2",
               status="open", target_key="Issue-2", target_is_row=True,
               title="Warehouse", href="harbor.html#leaf-Issue-12", reason=None)
```

"Does site S have issue I" here follows rows and the first-holder rule.
`gantry/portfolio_file.py`'s `check_portfolio` answers it from leaves'
`issue:` values only and words an unread site its own way; the two are
separate on purpose for now.

### Anchors and links

Each leaf on a worksite page, open or finished, has the anchor `leaf-<key>`
exactly once. The key is percent-encoded with nothing kept but letters,
digits and `_.-~`, so an anchor holds no whitespace or markup: `Issue-7`
gives `leaf-Issue-7`, and `a b<c>` gives `leaf-a%20b%3Cc%3E`. The anchor
sits on an element in the page's own HTML, never on one a script builds:

- a leaf the network draws: its node (`g.node`) in the network figure;
- an open leaf only the schedule shows: an empty `span.anchor` at the start
  of the "Schedule across agent lanes" heading;
- a leaf held out by a cycle: an empty `span.anchor` at the start of the
  "Missing or unreadable" heading;
- a finished leaf: its line in the finished list
  ([Finished leaves](#finished-leaves)).

A leaf drawn in the first column because it waits only on another site
anchors on its `g.node`, like a network leaf. A box on another site links
to `<name>.html#leaf-<key>` ([Foreign entries](#foreign-entries)).

A site's page is `sites/<name>.html` under the output folder, and every
href is relative to the page that holds it, except the installation's own
links in [the navigation bar](#the-navigation-bar). Between pages in `sites/` (a
cross-site link, or another view's link from a worksite page), a leaf's
href is `<name>.html#leaf-<key>`; from a page at the output folder's top
level, such as the index, it is `sites/<name>.html#leaf-<key>`. A browser
matches the fragment, as written, to the id. `gantry/links.py` builds the
anchor and every href, so every view uses the same encoding, and the folder
works opened from disk and under any path prefix. Besides the installation's
own links, in [the navigation bar](#the-navigation-bar) and beside a machine's
health on the [lane board](lane-board.md#the-words-of-a-machine), the only link that
leaves the folder is "About Gantry", in the stamp of a page built in sample mode
([The build stamp and sample mode](#the-build-stamp-and-sample-mode)). A test
and the demo's check ([demo.md](demo.md)) refuse any other.

A fragment that names an open leaf also pins it (#110), as in
[The leaf details pane](#the-leaf-details-pane), when the page loads and on
each `hashchange`, and the page's script then scrolls the leaf into view:

- a leaf the network draws: the shape its node shows, its box or its circle,
  since Firefox by itself stops at the top of the network;
- a leaf only the schedule shows: the bar in its own row, after opening its
  epic if that is collapsed. With the schedule grouped by lane, the grouping
  stays and the leaf's one bar is used.

The item lands in the middle of the part of the window that the
[navigation bar](#the-navigation-bar) leaves clear, and below 900 px that
the pane's bar leaves clear too at its full height; near an end of the
page, as close to that as the page scrolls. The script moves no focus. The
browser itself focuses a network node that a fragment names, and drops the
focus for a leaf only the schedule shows, whose anchor cannot take it. A
finished leaf and a leaf held out by a cycle keep the browser's scroll to
their anchor, and leave the pin as it is. Any other fragment changes nothing,
one that is not valid percent encoding included.

### Printing

Printing a worksite page from the browser puts every figure on paper whole,
in portrait or landscape as chosen in the print dialog (#208). Gantry sets
no page size, so Chrome's dialog keeps its Layout choice, while Chrome hides
the Layout choice for a page that sets a size.

- **Figures.** A figure wider than the paper scales to its width, keeping
  its proportions; a narrower one keeps its size. A tall figure continues on
  the next page. No figure is clipped, drawn over the text after it or
  printed with a scrollbar, and no page is left blank (checked in Chrome
  160). A figure that does not fit in the rest of a page starts on the next
  one, which can leave the page before it mostly empty.
- **State.** The page prints its current state: the network's mode, the
  selected requirement and its path, the schedule's grouping and its
  expanded epics.
- **Hidden.** The mode buttons, the schedule controls, the Leaf details
  pane and the requirements' more toggles are hidden. The `#detail` box,
  the legends and the captions stay.
- **Palette.** The page prints in its light palette even when the device is
  in dark mode: the dark colours apply on screen only. The week view prints
  light the same way.
- **Legibility.** A wide network shrinks with the paper, and its text with
  it. In Chrome 160 on letter paper with 0.4 in margins, the 3,612 px
  network of the `print_wide` fixture prints at about 27% of screen size in
  landscape and 20% in portrait, so its smallest text is about 2 pt and
  1.5 pt. Printing a network that wide readably is not solved.
- **Evidence tools.** `python3 tools/print_fixture_pages.py --out DIR`
  writes the `print_wide` and `print_tall` fixture pages.
  `node tools/print_pages.mjs --chrome PATH --out DIR [--state REQ]
  [--pin KEY] [--dark] [--no-script] PAGE.html...` (Node 22 or later)
  prints pages in its own headless Chrome over the DevTools protocol, in
  portrait and landscape on letter paper, and appends each figure's scale
  and smallest text to `DIR/print-summary.tsv`. `tests/test_print_tools.py` runs it when
  `GANTRY_CHROME` names a Chrome executable.

### The build stamp and sample mode

Every page and the index carry a stamp under their first line. It reads
`built {when}; data as of {date}; devagent data written {when}`, where the
first `{when}` is the build time in UTC (`2026-11-07 14:03 UTC`), `{date}`
the as-of date, and the second `{when}` the portfolio JSON's `generated_at`,
when devagent's aggregator wrote the data the page shows (#12). The form
without the data time, `built {when}; data as of {date}`, is the stamp's
first part, which every built page starts with. In **sample mode** it
reads `sample data as of {date}` and carries no build time and no data
time, so two builds of the same sample data on the same as-of date write
byte-identical files, whenever the aggregator wrote the sample document.

In sample mode the stamp's line ends with a link, **About Gantry**, to the
folder above the output folder (#90): `../` from a page at the top level,
`../../` from a page in `sites/`. On the published demo, which is served under
`/demo/`, that is the public site. In a copy opened from disk it is whatever
folder holds the output folder, and with `gantry serve` it is the index again,
because the output folder is the top of what is served. The link is not part
of the stamp's text or of the data a page embeds. A page outside sample mode
never has it.

**A `WBS.md` edited after the document is reported.** Gantry never runs
the aggregator: a `WBS.md` edited after the document was written is not on
the pages until the aggregator runs again. Outside sample mode, the build
compares each built site's `WBS.md` modification time with `generated_at`,
without reading the file. When the file's time falls in a later second than
`generated_at`, the page lists `WBS.md was modified after the portfolio JSON
was written: later edits are not on this page until devagent runs its
aggregator again` in its report (`wbs_newer`, [The report](#the-report)).
Stderr then carries `gantry: warning: site <name>: WBS.md was modified
after the portfolio JSON was written: …`, the index lists the same warning
as `site <name>: …`, and the exit code is unchanged. A `--site` build does
the same. The file is `WBS.md` in the planning directory `devdoc_dir`
names, resolved as [config.md](config.md#sites) states; with a relative
`devdoc_dir` that devagent resolves elsewhere, the `WBS.md` compared may
not be the one devagent read. The check trusts modification times: a
checkout or `touch` can report a file whose content did not change, and a
file clock behind the aggregator's, or a time kept or set into the past
(`cp -p`, `touch -d`), can hide an edit. A `WBS.md` whose time cannot be
read gets no report; a missing one already keeps the site from being built
([Statuses](#statuses)). Sample mode never reports it, because a
checkout's files are newer than the sample document. A copy of the samples
built outside sample mode, such as the release check's build with the
installed plugin (README.md), reports it on every built site: the sample
document's `generated_at` is fixed (`2026-01-12 09:30 UTC`), so running the
aggregator again does not clear it there.

Sample mode holds when every root the config names resolves inside the
sample directory: the Gantry config itself, the devagent config, the
portfolio JSON (`portfolio_json`), every
planning directory (`devdoc_dir`) it names, `output_dir`, and each other
configured path (`portfolio_file`, `fires_list`, `lane_plan`, and each
`site.<name>.requirements`, `site.<name>.estimates`,
`site.<name>.history`, `site.<name>.verification` and
`machine.<name>.file` path, and `prometheus.file`). The sample
directory is `samples/` in the Gantry source tree the running package was
loaded from; an installation with no source tree is never in sample mode,
and a copy of the samples anywhere else is not either. It is the same test
the run's file confinement uses ([Where a build may read and
write](config.md#where-a-build-may-read-and-write)). Both sides are compared after links are
resolved and case is folded as the host folds it, so a folder that does not
exist yet (`samples/out` before the first build) is inside, and `samples-x`
or `samples/../x` is not. A config that gives a machine or Prometheus a `url` is
never in sample mode, since what a service answers is not sample data. No
flag or config key switches sample mode on.

## Page safety

Every page follows the rules in [page-safety.md](page-safety.md), and its
tests use that document's checkers and harness. This page applies them so:

- **Text, never markup.** Every record-derived string (titles, ids and
  outline-position names, epic and site names, priorities, metadata values,
  model tiers, flags, and a results file's test classnames, names and
  commit, each classname and name cut to 200 characters first, #74)
  reaches the page as text. `gantry/render.py`'s `esc`
  escapes `&`, `<`, `>`, `"` and `'`; attributes are double-quoted, and a
  text is cut before it is escaped. `fill` replaces each `{{NAME}}` in one
  pass, so a value is never read again as a placeholder, escapes every value
  that is not `Markup` (a fragment the page builder made from escaped
  parts), and refuses a placeholder with no value or a value with no
  placeholder.
- **Embedded data.** The page's data is one
  `<script type="application/json" id="gantry-data">` block, written by
  `embed_json`: ASCII JSON with no `NaN`, and `<`, `>` and `&` as `\u`
  escapes, so no value can end the block. Records are arrays, never objects
  keyed by a record value, so a key such as `__proto__` stays data. A
  leaf's phase row is embedded as its five look names only; its unknown
  reason is left out (it is in the box's tooltip). The panel, embedded
  whole, may hold the not-read records line with its path-free reason.
- **Fixed classes.** A class name is never built from a record value: the
  model-tier and state classes come from fixed sets with a fallback
  (`m-other`, `st-other`) and, for a tier not recorded, `m-none`; slack
  gives `crit`, `near` or `free`. The
  page's script takes a class from the data only when its own fixed set
  holds it, and a test holds that set equal to `CLASS_TOKENS`. The phase
  row's classes (`ph-row`, `ph-cell`, `ph-{look}` and the rest) come from
  the eight fixed looks, and the row adds no tag or attribute the page
  rules did not already allow (#173).
- **The page's script.** It writes details with `textContent`; where it
  writes markup (the schedule), every record value goes through its own
  `esc`, which escapes the same five characters. Lookups by key are `Map`s.
  A leaf element carries `data-item` (a schedule bar's rails, `data-leaf`),
  read with `getAttribute`; no selector is ever built from a record value.
  The URL's fragment is only compared with the page's own leaf keys.
- **Controls.** The page follows the harness's control convention: a
  `select[data-control="lanes"]` (1 to 8, default 4); buttons
  `data-control="zoom"` (`wave`, `all`), `group` (`epic`, `lane`) and
  `expand` (`all`, `none`, disabled when grouped by lane); and two item
  containers, `network-detail` (the network's `g.node` items) and
  `schedule-detail` (the schedule's `rect.seg` items), whose leaf is pinned
  on `focusin`; the pane's `button[data-control="unpin"]` has no
  `data-value` and is pressed with `page.click`. The trace (#20) adds buttons `data-control="requirement"`
  and `requirement-detail`, one per requirements-panel row, valued by the
  requirement's ID, and the chips (`g.chip`, keyed by `data-req`, read with
  `getAttribute`). A selection sets only fixed classes: `req-direct`,
  `req-indirect`, `req-upstream`, `req-chain`, `req-objective`, `req-on`,
  `req-need`, `selecting` and `g-lit`. Verification (#74) adds a button
  `data-control="requirement-tests"` on each row with linked tests, valued
  by the requirement's ID, which only shows or hides that row's list.
  Listeners are delegated on `document`, but for `load` and `hashchange`,
  which only the window gets; there are no inline handlers.
- **No resource from any URL.** The head opens with
  `<meta charset="utf-8">`, then the CSP meta with the content
  `default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'`.
  Fonts are system font stacks, and no `url()` other than `url(#id)`
  appears. The CSP guards against loads only: inline script is allowed, so
  escaping stays the defence against injected markup.
- **Limits the harness sets.** The page uses one timer, the 300 ms rest,
  and no storage and no layout read; an `svg` holds no `script` or `style` of its own; the
  scripts come last in `body` (`gantry-data`, then `gantry-schedule`, then
  `gantry-page`). `render_page` refuses a script asset that holds
  `</script` or `<!--`, and `leafbox.colours()` refuses a cue colour sheet
  (`gantry/templates/leaf_colours.css`, inserted into `<style>`) that holds
  `</style`, as `nav.css()` does the bar's (`gantry/templates/nav.css`). The
  template, both scripts and the sheets are package data, LF everywhere.

## The index

`<output_dir>/index.html` (`gantry/views/index.py`, `gantry/templates/index.html`)
is headed `Worksites` and carries the build stamp. At the top it lists every
warning the build printed on stderr, with each path in it shown by its
config key or file kind (`the Gantry config`, `the devagent config`,
`output_dir`, `devdoc_dir of <site>`). A heading line,
`Finishes at {lanes} agent lanes: {label}`, says what the finishes count:
at the default 4 lanes, agent capacity only. Then there is one line per
site, in devagent's config order. A built site's line links its page and
gives, joined by ` · `:

- its open leaves, held-out leaves included: `{n} open leaves`, or
  `1 open leaf`;
- its finish: `finishes working day {day}, {date}`, or
  `finishes working day {day}, past the last calendar date` when that day
  is past the last date a calendar holds (a leaf's hours come from the
  untrusted portfolio document, #13), then `; ` and
  `includes {n} unestimated leaves` when it has any, or
  `nothing is scheduled` when no leaf is;
- its report count, the panel's line count: `{n} missing or unreadable`, or
  `nothing missing or unreadable`. It counts the line for a `WBS.md`
  modified after the portfolio JSON was written
  ([The build stamp and sample mode](#the-build-stamp-and-sample-mode)).

The finish day is the working day the plan ends in
([Day numbers](#day-numbers)): a plan that needs 8 agent-hours at 6 a day
ends in day 2, which the page's summary calls "around working day 1".
Working days run Monday to Friday, and the as-of date is working day 1,
even on a weekend; so a plan that ends in day 3 from Tuesday 2026-01-20
finishes on Thursday 2026-01-22.

A site that was not built shows its name and `not built: {reason}` instead,
and has no link. The index has three slots. The strategic page fills two
([strategic-page.md](strategic-page.md#the-index)): a headline at the top
(`#headline`), the largest share gap ending with the binding resource, and
one `span.extra` on each site's line, after a ` · `
separator when it is filled. Its list of links to other views
(`#view-links`) holds "Daily screen", to `daily.html`
([the daily page](daily-screen.md#the-page)), "Week view", to `week.html`
([the week view page](week-plan.md#the-week-view-page)), "Lane board", to
`lanes.html` ([the lane board](lane-board.md#the-page)), when the config names
a lane plan, and "Strategic page", to `strategic.html`, each when the build
could write it, then
"Requirements traceability matrix", to `rtm.html`
([rtm.md](rtm.md)). When the matrix was not written, that item is
`RTM not built: <reason>` as text, with no link. Last, when the build wrote
look-back pages (#300), comes `Look-back, week from {start}`, to the page of
the newest finished week that was written
([look-back.md](look-back.md#the-pages-a-build-writes)); the other weeks are
reached from that page. When
`strategic.html` was not written, the headline and line slots stay empty.
The index has no
script; its data block holds the stamp, the as-of date, each site's
summary and the warnings, as shown.

## The navigation bar

Every page a full build writes starts with the same bar (#292,
`gantry/views/nav.py`, `gantry/templates/nav.css`). It links the views of
this build, in this order: `Index`, `Daily`, `Week plan`, `Lanes`,
`Strategic` and `Traceability`. Gantry's own links end with `Look-back` when
the build wrote [look-back pages](look-back.md) (#300), and the
[installation's own links](#the-installations-own-links) follow them. The page's own entry is marked in
bold, with a rule under it and `aria-current="page"`. A worksite page marks
`Index`, which lists it, with `aria-current="true"`.

`Look-back` opens the page of the newest finished week: the newest week that
is over at the build's reference time. That page marks the entry with
`aria-current="page"`. The page of any other week marks it with
`aria-current="true"`, as the entry that leads to it.

- **What it links.** The bar links each view that the build could render, so
  a view with no page has no link. A view that could not be written keeps its
  link in the bar, because the pages written before it already hold it: the
  link opens the page an earlier build left, or none. The build reports the
  view, and the index's own list leaves it out. The `Look-back` link is fixed
  the same way, before the first page is written: after the newest finished
  week's page fails to be written, the bar still names that file, while the
  index's list names the next older week that was written.
- **When it is filled.** Each page template holds one empty `<nav></nav>`,
  first in its body, and the build fills it as it writes the page
  (`nav.place`), once it knows which views rendered. No text from a record
  can make a second one, because every value is escaped.
- **One site.** A `--site` page has no bar, because nothing else is written
  with it.
- **On screen.** The bar stays at the top of the window while the page
  scrolls, on one line, and scrolls sideways when the window is narrower than
  its links. On a phone 390 px wide it does: `Index`, `Daily`, `Week plan` and
  `Strategic` fit, and `Traceability` and what follows it do not. Each link is
  at least 44 px high. The bar's height is the CSS
  variable `--nav`: the page's scroll padding holds it, so a leaf that a link
  jumps to lands below the bar, and the docked details pane starts below it.
  On a page wider than the window, the bar scrolls sideways with the page.
- **Script and print.** The bar is links only and needs no script. It is not
  printed.

### The installation's own links

An installation can list up to 8 links of its own, such as a monitoring
dashboard, as [`[[link]]` tables](config.md) in its config (#293). Every page
with a bar shows them last, in the order written, each marked as an outside
link by an arrow after its label. A screen reader hears the label and then
"outside link, opens in a new tab". Each opens in a new tab
(`target="_blank"`), with `rel="noopener noreferrer"`, so the address of the
private page is not sent to the other site. The build never opens an address
or checks that it answers. With no such table, the bar holds Gantry's own
links only.

Eight links with long labels make the bar about 2,500 px wide, wider than
most windows, so with links of its own a page has a few more rules for the
bar (`gantry/templates/nav_outside.css`):

- the bar stays 45 px high, as `--nav` says, also where the browser shows a
  scrollbar that takes room. The links are then lower than 44 px. A touch
  screen has no such scrollbar;
- `Tab` brings the whole link into view, and not only its first letters.
  While the pointer is on the bar this is off, so a wheel can scroll the bar;
  when the pointer leaves, the bar goes back to the focused link.

[The page checkers](page-safety.md#outside-links) accept each of these addresses in
the bar and nowhere else. The only other links to an address of the
installation's own are those beside a machine's health on the
[lane board](lane-board.md#the-words-of-a-machine).

### Adding a view

A new view needs a row in `nav.VIEWS`, `<nav></nav>` and `{{NAV_CSS}}` in its
template, and its render and write in `write_all`. The look-back pages (#300) have
file names that change with the week, so they are no row of `nav.VIEWS`: the
build passes the file of the newest finished week to `nav.place`, as
`BuildResult.look_back_newest`. `BuildResult.views` holds the files that
rendered.

## Every site and the index

Run devagent's aggregator (`/devagent:portfolio`) first, so the portfolio
JSON is current: the build reads every site's nodes from it and never runs
the aggregator itself. A missing or unreadable document stops the build
with exit 1 and writes nothing ([Load errors](#load-errors)).

`gantry build --config FILE` builds every site devagent's config names, in
its config order. It first reads every site and each site's devagent
records, once, before any page (#173: the pages' phase rows and the fire
collector share that read; a site whose read fails or raises still gets its
page, with unknown rows), then resolves the foreign
entries across them ([Foreign entries](#foreign-entries)), then renders each
site it read, each in its own `try`; after a render failure it re-resolves
and re-renders the pages that wait on or link to the failed site. It then
renders the daily page, the week view, the lane board, the look-back pages
when the config has a `[look_back]` table (#300), the strategic page, the requirements
traceability matrix and the index, each once, before it writes any page
(#292). Then it
writes `<output_dir>/sites/<name>.html` for
each site, then the daily page, `<output_dir>/daily.html`
([daily-screen.md](daily-screen.md#the-page)), then the week view, `<output_dir>/week.html`
([week-plan.md](week-plan.md#the-week-view-page)), then, only when the config
has the `lane_plan` key, the lane board, `<output_dir>/lanes.html`
([lane-board.md](lane-board.md#the-page)), then each look-back page,
`<output_dir>/look-back-week-<start>.html`, newest first
([look-back.md](look-back.md#the-pages-a-build-writes)), then the strategic page,
`<output_dir>/strategic.html` ([strategic-page.md](strategic-page.md)), then
the requirements traceability matrix, `<output_dir>/rtm.csv` and then
`<output_dir>/rtm.html` ([rtm.md](rtm.md)), then
`<output_dir>/index.html` ([The index](#the-index)), each with
[the navigation bar](#the-navigation-bar). After a file that cannot be
written, each of those views still to be written is rendered again, so it
reports the failure (after `daily.html`, only the index, which alone shows it); one that cannot be rendered the second time is reported
and not written, and one that failed the first time is not tried again. The
daily page is the exception: when it cannot be rendered, a fixed fallback page
that confirms nothing is written in its place. It then
writes the week plan to `<output_dir>/week-plan.json`
([week-plan.md](week-plan.md#the-plan-file)). It prints
one absolute path per file it wrote: the pages in config order, then
`daily.html`, then `week.html`, then `lanes.html`, then the look-back pages, newest first, then
the strategic page, then `rtm.html` and `rtm.csv` (both
or neither), then the index, then `live-data.json` when
[the live lane board](refresh-and-serve.md) is on, then the plan file. Then,
for each page it wrote whose site is in the trace or whose
trace report has an item, in config order, one line
`trace <site>: unreadable N, malformed N, duplicate N, misplaced N, cycle N, undefined N, unserved N, untraced N`,
every category in that order, zeros included; a site not in the trace
counts `unserved` and `untraced` as 0. A site with decided verification
evidence ([Reading the trace](#reading-the-trace), #74) gets its line
whether or not it is in the trace, with eight counts after `untraced`:
`trace <site>: unreadable N, malformed N, duplicate N, misplaced N, cycle N, undefined N, unserved N, untraced N, failing N, unverified N, no_workflow_test N, results_unreadable N, malformed_verifies N, duplicate_test N, unlinked_error N, undefined_verifies N`,
each the number of items in that verification category. Last, one
`fires:` line, the count of
the installation's fires and of the sources not fully read
([daily-screen.md](daily-screen.md#the-stdout-line)). The catalog (every requirements
file and the portfolio file) and every site's results files
([verification.md](verification.md#when-the-files-are-read)) are read once per run. In a full build each
site's trace is built before any render, in its own `try`: a fault there is
that site's `render error:`, and the site is listed among the sites not read
(#21). In a `--site` build the trace is built inside the render step
([Reading the trace](#reading-the-trace)). Each file is written to a temporary file in its folder, then renamed
into place, so no partial page is ever left; it gets the mode any new file
gets. The build deletes nothing in the output folder but a `live-data.json` that it does not
write again ([refresh-and-serve.md](refresh-and-serve.md)): a page an earlier run
wrote for a site that is no longer built stays until the output folder is
replaced; `gantry refresh` builds each generation from nothing and swaps it
in whole ([refresh-and-serve.md](refresh-and-serve.md#what-one-run-does)).

`gantry build --output-dir DIR` replaces `output_dir` for one run: the pages,
the plan file and every message name DIR (a relative DIR resolves against the
working directory), sample mode is decided from DIR, and a refusal of its value
names `--output-dir`. With it, a full build that wrote the index writes one
more file, last, after the plan file: `DIR/build.json`, the **completion
marker**, exactly `{"build_version": 1, "exit": N}` and a newline, where N is
the build's exit code (0, or 1 for any of the exit-1 cases below). Its path is
not printed, so the `fires:` line stays last. There is no marker after a
config error, when the index or the output folder cannot be written, after a
build that crashed, or for `--site`; so a marker that matches the exit code
tells a build that finished from one that did not. A marker that cannot be
written is `gantry: error: cannot write build.json: <why>`, exit 1. An empty
DIR is a usage error (exit 2).

Outside sample mode, a built site whose `WBS.md` was modified in a later
second than the portfolio JSON's `generated_at` gets one line on stderr,
`gantry: warning: site <name>: WBS.md was modified after the portfolio JSON
was written: later edits are not on its page until devagent runs its
aggregator again` ([The build stamp and sample mode](#the-build-stamp-and-sample-mode)).
It prints first, with the site list's and the portfolio JSON's other
warnings, before the not-built lines; a site whose page then fails to write
also gets its not-built line. The exit code is unchanged.

A site that cannot be built does not stop the others. It is listed on the
index with its reason and on stderr as
`gantry: warning: site <name> is not built: <reason>`. The reasons are:

- the site list's and the parser's: an invalid name, no usable
  `devdoc_dir`, no planning directory, no `WBS.md`, or a `WBS.md` that
  cannot be read, is not valid UTF-8 or leads outside the configured roots
  ([config.md](config.md#sites));
- a name that differs only in case from an earlier site's, whatever that
  site's own status:
  `name clashes with {earlier} on a case-insensitive file system`;
- `render error: {type}: {message}` (or `render error: {type}` when the
  message is empty): parsing `WBS.md`, reading the optional inputs,
  building the page's data or filling its template failed;
- `cannot write sites/{name}.html: {why}`, where `{why}` is
  `sites/ is not a folder` when a file stands in its place; each page
  then fails on its own and the index is still written.

When devagent's capacity declaration is invalid (#39), stderr also has
`gantry: warning: devagent's capacity declaration is invalid (<count>); it is not used`,
after the not-built lines, where `<count>` is `1 violation` or
`N violations`. The week is then planned from the portfolio file's capacity,
so a site the declaration pauses is planned again; the week view lists the
violations ([week-plan.md](week-plan.md)). The exit code is unchanged.

When the requirements traceability matrix cannot be made or written (#73),
stderr also has `gantry: warning: RTM not built: <reason>`, after the
not-built lines, where `<reason>` is `cannot render rtm.html: <type>: <message>`
(or `cannot render rtm.html: <type>`) or `cannot write <file>: <why>` for
`rtm.csv` or `rtm.html`. The index names the reason in place of the link and
the exit code is unchanged. The new `rtm.csv` is printed when only `rtm.html`
failed; a file left by an earlier build that was not replaced is kept ([rtm.md](rtm.md#when-it-cannot-be-built)).

A reason names the site and a config key or file kind, never an absolute
path. Seventeen more lines can follow on stderr:

- `gantry: error: cannot write <index path>: <reason>`: the index cannot be
  written. When the output folder itself cannot be made, this is the only
  error line (the not-built lines still come first), and nothing is written;
  when `output_dir` is a file, the reason is `output_dir is not a folder`;
- `gantry: error: cannot render daily.html: <type>: <message>`, or
  `gantry: error: cannot render daily.html: <type>` when the message is
  empty: the daily page (#34) cannot be rendered. Its fallback page is
  written in its place, its path is printed and the index links it. When that
  page cannot be made or written either, the same line goes on with `; ` and
  why;
- `gantry: error: cannot write daily.html: <reason>`: the daily page cannot be
  written. Either daily line names no path, comes after the not-built lines
  and before the week view's, and is not attempted when the output folder
  itself cannot be made. After a write failure the index has no "Daily screen"
  link, and a `daily.html` left by an earlier build is not deleted;
- `gantry: error: cannot render week.html: <type>: <message>`, or
  `gantry: error: cannot render week.html: <type>` when the message is
  empty: the week view (#38) cannot be rendered;
- `gantry: error: cannot write week.html: <reason>`: the week view cannot be
  written. Either week line names no path, comes after the not-built lines
  and before the plan file's line, and is not attempted when the output
  folder itself cannot be made. The index is still written, without its
  "Week view" link, and the plan file still is; a `week.html` left by an
  earlier build is not deleted, so the link missing from the index's list is
  the signal: the navigation bar still links a view that rendered and could
  not be written;
- `gantry: error: cannot render lanes.html: <type>: <message>`, or
  `gantry: error: cannot render lanes.html: <type>` when the message is
  empty: the lane board (#288) cannot be made. A lane plan that cannot be read
  is no such fault: the page then shows the problem and no lane;
- `gantry: error: cannot write lanes.html: <reason>`: the lane board cannot be
  written. Either lane board line names no path, comes after the week view's
  line and before the plan file's, and is not attempted when the output folder
  itself cannot be made. The index is still written, without its "Lane board"
  link, and a `lanes.html` left by an earlier build is not deleted;
- `gantry: error: cannot write live-data.json: <type>: <message>`, or
  `gantry: error: cannot write live-data.json: <type>` when the message is
  empty: the live data file (#290) cannot be made;
- `gantry: error: cannot write live-data.json: <reason>`: it cannot be
  written;
- `gantry: error: cannot remove live-data.json: <reason>`: this build writes
  none, and the one of an earlier build is still there. It holds the text of
  checklists. At most one of the live data lines is printed. It names no path
  and comes after the lane board's line, and every page is written;
- `gantry: error: cannot render look-back-week-<start>.html: <type>: <message>`, or
  `gantry: error: cannot render look-back-week-<start>.html: <type>`
  when the message is empty: that week's look-back page (#300) cannot be
  rendered;
- `gantry: error: cannot write look-back-week-<start>.html: <reason>`:
  that week's look-back page cannot be written. There is one line for each
  week that failed, newest first, after the week view's and the lane board's
  lines and before the plan file's. The other weeks are written, no page's own
  links lead to the missing one (the bar can still name it), and every other
  view is written ([look-back.md](look-back.md#the-pages-a-build-writes));
- `gantry: error: cannot work out the look-back weeks: <type>: <message>`
  (`<type>` alone when the message is empty): no look-back page is written
  and every other view is;
- `gantry: error: cannot write week-plan.json: <reason>`: the plan file
  cannot be written. It comes before the index's line, names no path, and
  is not attempted when the output folder itself cannot be made; when only
  the index cannot be written, the plan file still is;
- `gantry: error: cannot render strategic.html: <type>: <message>`, or
  `gantry: error: cannot render strategic.html: <type>` when the message is
  empty: the strategic page (#23) cannot be made or rendered;
- `gantry: error: cannot write strategic.html: <reason>`: the strategic
  page cannot be written. Either strategic line names no path, comes after
  the plan file's line and before the index's, and is not attempted when
  the output folder itself cannot be made. The index is then written
  without the page's headline, shares or link in its list, and an older
  `strategic.html` stays in place with its old stamp, linked only by the
  navigation bar, when the page rendered and could not be written;
- `gantry: error: no site page was written`.

| Exit | When |
|---|---|
| 0 | the daily page, the week view, the lane board when there is a lane plan, the strategic page, every look-back page the config asks for and the index were written and at least one site page was written (sites not built and warnings do not change it); with `--site`, its page was written |
| 1 | a config error; no site page was written (the index is still written); the index or the output folder cannot be written; daily.html cannot be made or written; the week page cannot be rendered or written; lanes.html cannot be made or written; live-data.json cannot be written or removed; a look-back page cannot be rendered or written, or the look-back weeks cannot be worked out; the plan file cannot be written; strategic.html cannot be made or written; with `--site`, any of the errors below |
| 2 | a usage error, such as a missing `--config` |

### Text that UTF-8 cannot hold

An epic's title or a folder name can hold a character that UTF-8 cannot, such
as a byte of a name in another encoding. Every page shows it as its code, such
as `\udcff`, and the build goes on.

### One site: `--site`

`gantry build --config FILE --site NAME` writes only that site's page to
`<output_dir>/sites/<NAME>.html`, with no navigation bar, and no index and no
plan, and prints the page's absolute path, then that site's `trace <site>:`
line when the full build would print one, in the same form. Outside sample
mode, when the site's `WBS.md` was modified in a later second than the
portfolio JSON's `generated_at`, the page carries the full build's report
line and stderr then has the full build's
`gantry: warning: site <NAME>: WBS.md was modified after the portfolio JSON
was written: …` line; the exit code is unchanged. It reads the portfolio JSON (that site's project), that
site's inputs and devagent records (the site list still checks each
planning directory), every
requirements file and the portfolio file, which the trace needs, and every
site's results files ([verification.md](verification.md#when-the-files-are-read)). Its
phase rows equal the full build's on every box both builds draw (#173). It creates `<output_dir>/sites/`
when it is missing and writes the page the same way. Each of these exits 1
with the reason and writes no page (an existing page is kept as it was):

- `--site NAME: no such site in <devagent config>`;
- `--site NAME: cannot build: <reason>`: the site has a problem (an invalid
  name, no planning directory, no `WBS.md`), its `WBS.md` cannot be read,
  its name clashes with an earlier site's
  (`--site NAME: cannot build: name clashes with {earlier} on a case-insensitive file system`),
  or parsing `WBS.md` or reading the inputs failed
  (`--site NAME: cannot build: render error: <type>: <message>`); the
  reason names no absolute path, as in the full build;
- `--site NAME: render error: <type>: <message>`: building the page's
  data or filling its template failed;
- `--site NAME: cannot write <page>: <reason>`.

An invalid name is printed escaped, as on stderr in the full build.
