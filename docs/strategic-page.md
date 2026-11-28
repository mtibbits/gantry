# The strategic page

The **strategic page** asks whether the operator's attention is going to the
sites their priorities say it should. It shows one panel per configured
project, grouped under the business requirements each built site serves,
and sets each site's open work and intended share against its backlog
share. The index carries its answer without opening it: one headline, and
each built site's backlog share on its line.

Every full `gantry build` writes it to `<output_dir>/strategic.html`, after
the site pages and the week view and before the index ([worksite-page.md](worksite-page.md#every-site-and-the-index)).
A `--site` build does not. The page is titled `Strategic page`. A line at
the top says `plans and estimates only` when every figure comes from the
plans and their estimates. When the build read actuals (#25), that line is
the coverage of the actuals instead
([Effort and attention figures](#effort-and-attention-figures)).

The page reads two things, both once per build: each site's open work, from
the same totals its worksite page uses ([worksite-page.md](worksite-page.md)),
and the portfolio file, from the build's one read of it
([portfolio-file.md](portfolio-file.md)). With no `portfolio_file`
configured, the page renders with one note, `no portfolio file configured`,
every panel shows `no intended share set`, and there are no requirement
groups.

## The groups

A site is **built** when the build wrote its worksite page: its line on the
index links its page. Every other configured project is **not built**, with
the reason the index gives it.

The groups come in this order:

1. **One group per business requirement**, in the order the portfolio
   file's business requirements section lists them, headed `{id}: {text}`,
   for example `life:BR-1: Keep the harbor safe to work in, all year round.`
   The heading holds the requirement's text only. A built site appears under
   every requirement its `serves` list names; an ID the portfolio file's
   reader reports as undefined or misplaced places it nowhere. Every
   requirement group is shown, even one no built site serves, which reads
   `no built site serves this requirement`.
2. **`Serves no listed requirement`**: built sites with an intended share in
   the applying allocation (a share of 0 included) that no requirement group
   places.
3. **`No intended share set`**: built sites with neither a share nor a
   requirement group.
4. **`Not built`**: every project that is not built, with its reason as
   `not built: {reason}`. A project here appears nowhere else, even when it
   has a share or a `serves` list: not built takes precedence.

Groups 2 to 4 are shown only when they have members. So each configured
project appears either in one or more requirement groups, or in exactly one
of the other three, never both. Within a group, panels follow devagent's
config order.

Each group heading carries one sum. It joins the parts that apply with
`; `: `intended {pct} as given`, the members' intended shares as the
operator gave them, when an allocation applies and a member has a share;
and `backlog share {pct}`, the built members' backlog shares, when backlog
shares are shown and the group has a built member. With neither it reads
`nothing to sum`. A site that serves several requirements is in several
groups, so when the page has a requirement group it notes:
`Groups overlap when a site serves several requirements, so group sums do not add up to the total.`

## A panel

A built site's panel links its page and shows:

- **Open work**: `{leaves}, {hours} h{inc}`. `{leaves}` is the index's open
  leaf count (`2 open leaves`, `1 open leaf`), and `{hours}` the site's
  total hours, half up to one decimal. `{inc}` is
  `, includes N unestimated leaves` (or `, includes 1 unestimated leaf`)
  whenever N is above 0. Leaves held out by a cycle are open but in no hour
  figure; when there are any the line adds
  `; {n} held out by a cycle, not in hours`.
- **Site-only units**: one line per unit a site sizes leaves in that is not
  time, such as points:
  `also {quantity} {unit} in this site's own unit, left out of totals across sites; {count}, {parts}`.
  `{count}` is `{n} leaves` or `1 leaf`. `{parts}` says how those leaves are
  already in the hours: `at the default unit (counted as unestimated)` for
  the ones with no estimates-file hours, `at estimates-file hours` for the
  rest. A part that is 0 is left out; the first part kept reads
  `N of them …`, the next `M …`, so
  `2 leaves, 1 of them at the default unit (counted as unestimated), 1 at estimates-file hours`.
- **Intended share**: `intended {pct} (allocation from {date})`, the share
  the allocation that applies on the as-of date gives the site, as the
  operator gave it, naming that allocation's date. A site with no share in
  it, or any site when no allocation applies, shows
  `no intended share set`.
- **Backlog share**: `backlog share, not effort: {pct}{inc}`. When no built
  site has open work, it shows `no open work` instead, and no backlog share
  is shown anywhere on the page.
- **Gap**: `gap {points} points against intended {comparable} rescaled over built sites`,
  when the site has both a backlog share and a comparable intended share
  ([The gap](#the-backlog-share-and-the-gap)).

A not-built project's panel shows its name and reason, its intended share
(or `no intended share set`), the requirement IDs its `serves` list names as
`names {ids} in serves`, and `no page, so no open work counted`. It has no
backlog share and no gap.

## The backlog share and the gap

A site's **backlog share** is its hours divided by the sum of hours over
every built site, as a percent; each site counts once, however many groups
it appears in. It says where the open work is, not where time went, so it is
labelled `backlog share, not effort` everywhere it appears.

A site's hours are the worksite page's totals: the midpoint of each open
leaf's estimate, over the leaves its schedule plans. A leaf with neither a
time `est:` nor an estimates-file row counts at the default unit
(`default_unit_hours`, 6 unless the config says otherwise) and is
unestimated. A leaf sized only in a site-only unit counts the same way, and
its unit's quantity is shown on its own line, left out of every total
across sites. A leaf held out by a cycle is in no hour figure. So changing
`default_unit_hours` moves the backlog share of every site with unestimated
leaves.

The gap compares like with like. Backlog shares sum to 100 over the built
sites, but the allocation may also give shares to projects that are not
built, or to names that are not projects in devagent's config. So each built
site's **comparable intended share** is its share divided by the sum of the
applying allocation's shares on built sites, times 100. The **gap** is the
absolute difference between the backlog share and the comparable intended
share, in percentage points. When the built sites' shares sum to 0, no site
has a comparable share and no gap is shown.

Shares are shown as whole percents, half up (12.5 shows as 13%); the gap's
points are rounded the same way. The gap and the headline use the unrounded
values.

## Totals and notes

Above the groups:

- the totals line, `Open work across built sites: {hours} h{inc}`, each
  site once, then `Site-only units are left out of totals across sites.`;
- when the applying allocation puts a share on projects that are not built
  or on names not in devagent's config, the off-page line,
  `Intended share outside the gap comparison: {parts}.`, whose parts are
  `{pct} on projects not built` and
  `{pct} on projects not in devagent's config`, each only when above 0,
  joined with ` and `;
- whenever an allocation applies,
  `Gaps compare each intended share rescaled over built sites.`

## The index

The strategic page fills the index's headline and line slots and adds its
link to the view links
([worksite-page.md](worksite-page.md#the-index)), from the same model the
page is written from, made once per build:

- **The headline**:
  `Largest share gap: {site}, intended {intended}, backlog share {backlog}{inc} (backlog share, not effort)`.
  The site is the built site with the largest gap, comparing unrounded
  gaps, a share of 0 included; on a tie the first in config order wins.
  Gaps that differ only by floating-point error are a tie: with two built
  sites that both hold a share, the two gaps are always equal.
  `{intended}` is its intended share as given, and `{inc}` its unestimated
  count as above. With no applying allocation (or no portfolio file) it
  reads `no intended shares set`; when an allocation applies but no built
  site has both shares, it reads
  `Largest share gap: none, no built site has both a backlog share and a comparable intended share (backlog share, not effort)`.
  When effort share is complete, the headline is on the effort basis
  ([The effort gap and the gap basis](#the-effort-gap-and-the-gap-basis))
  and names the built site with the largest effort gap, ranked the same
  way:
  `Largest share gap: {site}, intended {intended}, operator-time share {effort} (operator-time share, last {weeks} weeks)`.
  It counts no leaf, so its unestimated count is 0. When an allocation
  applies and no built site has a comparable intended share, it reads
  `Largest share gap: none, no built site has both an operator-time share and a comparable intended share (operator-time share, last {weeks} weeks)`;
  with no applying allocation it stays `no intended shares set`. On the
  backlog basis, whatever the reason, the headline is the one a build
  without actuals writes: the same text and the same attributes.
- **Each built site's line** ends, after a ` · ` separator, with
  `backlog share {pct}`, then ` (includes M unestimated leaves)` when M is
  above 0, or `no open work` when no built site has open work. It is the
  same figure the site's panel shows. A not-built line gets nothing.
- **The view links** gain `Strategic page`, to `strategic.html`, after
  `Week view` when the build wrote the week view.

When `strategic.html` was not written, the index has no headline, no share
on any line and no `Strategic page` link, so it never links a page that is
not there.

## Figures and their sources

Every figure is an element carrying `data-figure`, its kind, and
`data-source`, the record it comes from. On the strategic page a visible
source follows each figure. The kinds:

| `data-figure` | Where | `data-source` |
|---|---|---|
| `hours` | a built site's open work | `WBS.md and {name}`, naming the estimates file read, or `WBS.md, no estimates file read` when none was found or it could not be read |
| `intended` | a panel's intended share | `the portfolio file, allocation from {date}` |
| `backlog` | a built site's backlog share | `computed from open work` |
| `gap` | a built site's gap | `computed from open work` |
| `total` | the totals line | `each built site's WBS.md and estimates file` |
| `group-sum` | each group heading | its parts' sources joined with `; `, or `no intended or backlog share in this group` |
| `headline` | the index's headline | `computed from open work and the portfolio file, allocation from {date}`; on the effort basis `the portfolio JSON's actuals and the portfolio file, allocation from {date}`; with no applying allocation, `the portfolio file`, or `no portfolio file configured` |
| `index-share` | each built site's line on the index | `computed from open work` |
| `thief-wip` | a built panel's thieves row: too much WIP | `WBS.md glyphs and committed checklists; this machine's checklists for the labelled part` |
| `thief-unknown-deps` | the row's unknown dependencies | `WBS.md depends_on entries on open leaves` |
| `thief-unplanned` | the row's unplanned work | `the fire collector: fires list, open P0 leaves and STUCK markers`, ending `; fires list not configured` when none is |
| `thief-priorities` | the row's conflicting priorities | on the backlog basis `the panel's gap: backlog share against intended share, backlog basis`, then `; {reason}`, the gap basis's reason; on the effort basis `the panel's effort gap: operator-time share against intended share, from the portfolio JSON's actuals` |
| `thief-neglect` | the row's neglected work | `WBS.md history in the planning repository` |
| `fires-no-site` | the line above the groups | `the fires list` |
| `coverage` | the page's top line: what the actuals cover, or the reason the page shows none | `the portfolio JSON's actuals` |
| `shares-incomplete` | the line above the totals, when a built site has time not seen here | `the portfolio JSON's actuals` |
| `effort` | a built panel's operator-time share | `the portfolio JSON's actuals` |
| `token` | a built panel's token share | `the portfolio JSON's actuals` |
| `effort-gap` | a built panel's effort gap | `the portfolio JSON's actuals and the portfolio file, allocation from {date}` |
| `actuals-unseen` | a partial site's count of issues worked in the effort window without actuals here | `the portfolio JSON's actuals` |
| `issue-actuals` | each row of a built panel's list of issues worked in the effort window | `the portfolio JSON's actuals` |
| `attention` | each month row of a built panel's attention per finished issue, or the one reason in their place | `the portfolio JSON's actuals` |
| `finished-unseen` | a built panel's count of finished issues without actuals | `the portfolio JSON's actuals` |
| `finished-undated` | a built panel's count of finished issues without a finish date | `the portfolio JSON's actuals` |

A figure element exists only where a value is shown, except that the
headline, every index share and every group heading's `group-sum` are
always figures, including `no intended shares set`, the no-gap headline,
`no open work` and `nothing to sum`, and that every `thief-*` figure and
`fires-no-site` is a figure whether its text is a value or its
`no data: <reason>`. So is every `coverage`, `effort`, `token` and
`attention` figure: a share with no value shows its reason, never a 0.
`no intended share set`, the page's `no open work` and
`no page, so no open work counted` are plain text. A not-built panel with a
share has an `intended` figure and no `gap`.

`data-unestimated` (`data-unestimated="N"`, N the unestimated leaves it includes) is
on every `hours`, `backlog`, `total`, `headline`
and `index-share` figure, including when N is 0, and on `group-sum` (the
summed N of its built members); it is never on `intended` or `gap`, nor on
a figure the actuals give. On the
index, the headline and index shares carry `data-source` with no visible
source. Later views use the same attributes for the figures they add.

The page has no script. Its one `script` element is the embedded data
block (`gantry-data`): the stamp, the as-of date, whether a portfolio file
is configured, the applying allocation as given, the projects, the groups,
one entry per panel with its unrounded figures, the totals and the report.
Each built panel's entry has `thieves` (None on a not-built panel, and when
the build attached none): per thief its `value` (a date as
`YYYY-MM-DD`), `text`, `threshold`, `flagged`, `source`, `no_data` (the
reason, or None), `by_kind`, `parts` (each `text` and `machine`), `label`
and `counts` (WIP's `parked` and `started`, each None when not checked).
Each panel's entry also has `uncommitted` (whether the site's working-tree
`WBS.md` differs from its commit; None when not checked or not built). The
top level has `fires_no_site` (`count`,
None when not known, and `text`).
A thief figure carries `data-source` and its visible source like every
figure, its text being a value or its `no data: <reason>`.

The block also holds the effort figures (#25). The top level has `actuals`
(None when the build attached no effort figures): `state` (`read`, or
`no_data` when the page has no actuals to show), `no_data` (that page's one
reason, or None), `hosts` (the hosts of the sessions the document holds),
`generated_at` (the actuals file's time in UTC, as `YYYY-MM-DDTHH:MM:SSZ`;
None when the document names none, and always in sample mode),
`window_weeks`, `complete` (whether effort share is complete),
`incomplete_sites` (the built sites with time not seen here; 0 when no
share is shown), `gap_basis` and `gap_basis_reason`. Each built panel's
entry has `effort` (None on a not-built panel, and when the build attached
none): `state` (the site's effort state: `complete`, `partial`,
`no_sessions`, `no_actuals`, `no_work` or `no_events`), `effort_share`,
`token_share` and `effort_gap` (unrounded; None when the page shows none),
`unseen` (its issues worked in the effort window with no actuals here),
`issues` (per issue worked in the window its `issue`, the `key` of its leaf,
`seen`, and its `tokens`, `agent_hours` and `operator_hours`, each None when
not seen) and `attention` (`months`, each with its `month` as `YYYY-MM`,
`partial`, `hours` and `count`, beside `finished_unseen` and
`finished_undated`; None when the site's attention is not shown). On a page
with no actuals to show, every panel's `effort` holds no state, no value and
no count.

## Time thieves

Each built site's panel ends with a `Time thieves` row (#29): five lines,
each a figure (`thief-*`) with its source, its threshold, whether it is
flagged and its parts. A thieves row is never shown with zeros it did not
count: a panel the build attached no thieves to has no row (a site whose
derivation raised still has its row, of five "no data" lines). A not-built site
has no panel row, so fires on a site that is not built are on no panel.

Thresholds come from the portfolio file's `[thresholds]`
([portfolio-file.md](portfolio-file.md)), each the same for every site; a
key that is not set, or not read, takes its default. Every thief but
neglected work is flagged when its value is **above** its threshold;
neglected work is flagged at or beyond its window. A thief with no value
says `no data: <reason>` and is never flagged; one whose derivation raised
reads that way for all five lines, and never fails the page; the build
warns `gantry: warning: site <name>: thieves not derived: <Type>` on
standard error, and its exit code is unchanged. A threshold is written as
configured, never rounded. A history read that raises reads
`history read failed: <Type>` on the history's lines.

### Shared records and this build machine's view

The values come from records every build machine shares: each site's
`WBS.md` and its planning repository's committed history
([wbs-history.md](wbs-history.md)). What only this build machine holds,
its working-tree checklists and its STUCK markers, is shown as a part
labelled `as seen by this build machine`. STUCK markers and an
uncommitted `WBS.md` are the only labelled parts that count toward a flag:
a STUCK marker is a fire wherever it is read, so the unplanned-work count
includes it and says how many came from STUCK markers; and the glyphs the
WIP and unknown-dependencies counts read are the working-tree `WBS.md`'s,
as devagent's aggregator read it into the portfolio JSON (#12), so when that
file has uncommitted changes, or could not be checked against
its commit, both lines carry the label. Every other labelled part is
information beside the value.

### Too much WIP (`wip_max`, default 3)

The value counts the open leaves in progress: every leaf whose glyph is
`~`, `!` or `?`, plus every pending leaf (glyph ` `) whose committed
checklist shows progress, less every one of those whose committed checklist
is parked. A `~` alone overcounts: `wbs update` sets `~` for an open issue
whose checklist shows progress, a parked one included (it never writes `P`
for a parked checklist), so the committed checklist is what says it was set
aside. And a pending leaf whose committed
checklist shows progress counts, because the work has started though the
glyph has not caught up. Parts say how many were parked and not counted and
how many started with a pending glyph.

The parked rule is read per leaf, from
`<history directory>/<issue>/checklist.md` at the planning repository's
`HEAD`: a leaf whose checklist is absent at `HEAD` is not parked and shows
no progress, and only that leaf is affected. devagent commits an issue's
checklist to the planning repository only at that issue's own cleanup
([devagent-formats.md](devagent-formats.md#what-only-this-build-machine-sees)),
so an issue still in flight usually has no checklist at `HEAD` and counts by
its glyph alone. A leaf is read only when its
issue id matches `[A-Za-z0-9][A-Za-z0-9_.-]*`; any other id (or none) is
never turned into a path, and counts by its glyph alone. The build lists the
committed checklists with one `git ls-tree` per site, the **`ls-tree`
prefilter**, and reads a checklist's text only when it is listed, so an
issue with no committed checklist costs no git call.

The committed checklists are read at `HEAD` only, so shallow history does
not affect them, nor does a window with no commit. When they cannot be read
(the site has no repository, `git` is not found or failed for its history,
the listing failed, or any one checklist read failed) nothing is counted
from any of them: the parked and started parts say
`no data: <reason>`, the value counts the `~`, `!` and `?` leaves, and the
machine part is labelled `not checked against a commit (<reason>)`. The
machine part names, from this machine's checklists, leaves parked here
(still counted), pending leaves started here (not counted), and checklists
here that could not be read, each list in `WBS.md` order with an issue named
once; `nothing parked or started here` is said only when every one was read
or absent. Lanes in flight are no data: devagent keeps lane records per
machine (mtibbits/devagent#748).

### Unknown dependencies (`unknown_deps_max`, default 0)

The value counts the report's `unresolved_ref`, `malformed_ref`,
`foreign_site_absent` and `foreign_unresolved` entries on open leaves: an
entry counts when it sits on an open leaf's line or on an unfinished row
above an open leaf (the rows whose entries the leaf takes), each entry once,
two identical entries twice. An entry on a done leaf or a finished row is
not counted. A part names each kind's count. Resolved cross-site links on
open leaves are shown and never flagged; with no cross-site entry anywhere
the part says so as no data (mtibbits/devagent#887).

### Unplanned work (`unplanned_max`, default 0)

The value counts the fires the fire collector found on the site
([daily-screen.md](daily-screen.md)): fires-list entries naming it, its open
P0 leaves and its STUCK markers. The count fails closed on the fire
sources' statuses: `read` and `absent` give a plain count;
`not_read` and `read_with_problems`, for the site's source or a source read
for every site, make it `incomplete: <sources> not read`, with the count
before it when one was found, and never a bare 0, which would say nothing
was there; `not_configured` (no fires list set) adds nothing to the count
and the source says the fires list is not configured. The STUCK part gives
the count from STUCK markers whenever the site's STUCK markers were read,
with problems or not, and says
`as seen by this build machine: STUCK markers not read` when they were not.
Fires that name no site are counted once above the groups, not on any
panel.

### Conflicting priorities (`share_gap_points`, default 10)

The value is a gap the panel holds, read from the panel and never
recomputed, on the build's gap basis
([The effort gap and the gap basis](#the-effort-gap-and-the-gap-basis)):
one basis for every site of the page. On the backlog basis it is the
panel's gap, the backlog share against the intended share, and the line
reads `backlog basis`. On the effort basis it is the panel's effort gap,
the operator-time share against the intended share, and the line reads
`effort basis`. The threshold and the flag rule are the same on both. The
points shown are the gap's, rounded half up as the gap figure's are; the
flag is on the unrounded gap, so a 10.4-point gap shows `10 points` and is
flagged above 10 (a gap a float hair from the threshold is not above it).
With no gap on the page's basis the line says why; it never falls back to
the gap of the other basis.

### Neglected work (`neglect_weeks`, default 4)

The value is the last date a leaf's glyph changed in `WBS.md`'s committed
history, read over a window of N weeks: 7 × N days ending on the as-of
date. A change on as-of − 7N + 1 is inside the window and unflagged; a
change a day earlier, or none in the window, is flagged. History that
begins inside the window says so and is judged by its first date.
Uncommitted changes to `WBS.md` are not in the history, and the line says
so. Each no-data reason is one of [wbs-history.md](wbs-history.md)'s.

### The texts

Titles: `Too much WIP`, `Unknown dependencies`, `Unplanned work`,
`Conflicting priorities`, `Neglected work`. Flag texts: `flagged`,
`not flagged`; thresholds `flagged above {n}` (WIP, unknown dependencies,
unplanned work), `flagged above {n} points` (conflicting priorities) and
`flagged at {n} weeks or more` (neglected work). A thief with no value
reads `no data: {reason}`; one whose derivation raised reads
`thieves not derived: {type}` as that reason, and one with no history read
`history not read for this site`.

Labels and machine parts: `as seen by this build machine`,
``as seen by this build machine: `WBS.md` has uncommitted changes``,
`as seen by this build machine: not checked against a commit ({reason})`.

Too much WIP: `{n} parked, not counted`, `{n} started, glyph pending`,
`parked, not counted: no data: {reason}`,
`started, glyph pending: no data: {reason}`,
`{n} parked here only, still counted: {issues}`,
`{n} started here only, glyph pending, not counted: {issues}`,
`{n} parked here, still counted: {issues}`,
`{n} started here, glyph pending, not counted: {issues}`,
`checklists here not read: {n} ({issues})`,
`nothing parked or started here`, `checklists here not read: {reason}`,
`lanes in flight: no data: lane records are per-machine (mtibbits/devagent#748)`;
source `WBS.md glyphs and committed checklists; this machine's checklists for the labelled part`.

Unknown dependencies: `{n} {kind}` (joined with `, `),
`cross-site: no data: no cross-site entries recorded (mtibbits/devagent#887)`,
`resolved cross-site links: {n}, not flagged`; source
`WBS.md depends_on entries on open leaves`.

Unplanned work: `as seen by this build machine: {n} from STUCK markers`,
`as seen by this build machine: STUCK markers not read`,
`incomplete: {sources} not read`, `{n}, incomplete: {sources} not read`,
naming `fires list`, `P0 leaves`, `STUCK markers` or `fires step`; source
`the fire collector: fires list, open P0 leaves and STUCK markers`, with
`; fires list not configured` appended when no fires list is configured.
Above the groups: `Fires with no site: {text}`, its text a count, an
incomplete count or `no data: no fires list configured`; source
`the fires list`.

Conflicting priorities, on the backlog basis:
`{points} points, backlog basis`; source
`the panel's gap: backlog share against intended share, backlog basis`,
with `; {reason}` appended, the reason being the gap basis's. With no gap
the reason is `no intended share set`, `no open work across built sites` or
`the built sites' intended shares sum to 0`, the first that applies. On the
effort basis: `{points} points, effort basis`; source
`the panel's effort gap: operator-time share against intended share, from the portfolio JSON's actuals`.
With no effort gap the reason is `no intended share set` or
`the built sites' intended shares sum to 0`, the first that applies; a
panel with no operator-time share would read
`no operator-time share for this site`, which no build shows: the basis is
effort only when every built site has that share.

Neglected work: `last state change {date}`, `no state change in {n} weeks`,
`no state change since history began {date}`,
``uncommitted changes to `WBS.md` not counted``; source
`WBS.md history in the planning repository`.

## Effort and attention figures

When the build read actuals (#25), the page shows where the operator's time
and the tokens went over the effort window, beside the plans. Every one of
these figures comes from the actuals in devagent's portfolio JSON, and
nothing is shown as 0 that was not seen.

**The top line** is the coverage, in place of `plans and estimates only`:
`actuals as of {time}, covering sessions from hosts: {hosts}; only sessions whose archives reached this build machine are counted; only issues that are leaves of a built site count`.
`{time}` is the actuals file's, written as the stamp writes a time, and
`{hosts}` the hosts of the sessions the document holds, joined with `, `.
In sample mode, and when the document names no time, the line leaves the
time out:
`actuals covering sessions from hosts: {hosts}; only sessions whose archives reached this build machine are counted; only issues that are leaves of a built site count`.

**Two notes** join the page's notes:
`each issue's whole time counts in the window holding its last work event`
and `token share counts only tokens attributed to issues`.

**Each built site's panel** shows, after its gap:

- its operator-time share, `operator time, last {weeks} weeks: {pct}`, and
  its token share, `tokens, last {weeks} weeks: {pct}`. `{weeks}` is the
  effort window's number, always with the word `weeks`;
- its effort gap, when it has one:
  `effort gap {points} points against intended {comparable} rescaled over built sites`
  ([The effort gap and the gap basis](#the-effort-gap-and-the-gap-basis));
- on a site where some of the issues worked in the window have no actuals
  here, `{count} worked in the last {weeks} weeks without actuals here`.
  `{count}` is `1 issue` or `{n} issues`. It is never shown at 0;
- a list of the issues worked in the window, one row each, `{issue}: {actuals}`:
  the issue's id, linked to its leaf on the site's page, then
  `{tokens} tokens, agent {agent} h, operator {operator} h` (tokens whole,
  half up, grouped with commas; hours half up to one decimal), or
  `no actuals here` for an issue with no session with its time and its
  tokens;
- its attention per finished issue, six month rows, oldest first:
  `{month}: {hours} h per finished issue ({count})`, the operator's hours on
  the issues finished in that month over their count, or `{month}: none`.
  `{month}` is `YYYY-MM`; the last row is the as-of date's month, which runs
  only to that date, so its month reads `{month} to {as_of}`, as in
  `2026-01 to 2026-01-20: none`;
- beside the rows, both counts, a 0 included: `{n} finished without actuals`
  and `{n} finished without a finish date`.

A shown share or effort gap carries **marks**, suffixes inside the figure's
text, in this order: `, partial: {count} without actuals here` on a site
some of whose issues worked in the window have no actuals here;
`, no recorded work in the last {weeks} weeks` after the `0%` of a site with
no issue worked in the window (on its shares, not on its effort gap); and,
last, `, incomplete` on every site's shown shares and effort gap when some
built site has, or may have, time not seen here. The page then says so once
above the totals as well:
`shares incomplete: {n} sites have time not seen here, so every share's total misses it`,
or, for one site,
`shares incomplete: 1 site has time not seen here, so every share's total misses it`.
The mark and the line apply to every shown share, the token share too.

## When there are no actuals

Actual effort (#25) is read from the actuals in devagent's portfolio JSON
([worksite-page.md](worksite-page.md#reading-devagents-portfolio-json)).
When that document holds none a page can use, one reason stands for the
whole page, the first that applies:

1. devagent reported its actuals file unavailable:
   `no data: actuals {cause}`. The cause is read from the fixed words of
   devagent's message, in this order: `invalid` (the file is not an actuals
   document devagent can use), `unreadable` (devagent could not read it),
   `missing` (it does not exist) or `stale` (it is more than devagent's
   limit of days older than the portfolio JSON). A message in none of those
   forms, and entries whose causes differ, read `unreadable`. The message
   itself is never shown: it starts with the file's path on the machine
   devagent ran on.
2. The document was written without actuals, or no issue in it has a
   session together with its time and its tokens:
   `no data: no actuals in the portfolio JSON`.

On such a page the top line stays `plans and estimates only`, and the
reason is shown once under it, as the `coverage` figure. Each built site's
panel reads the reason in place of its operator-time share, its token share
and its attention per finished issue, and shows no effort gap, no list of
issues and no count.

When the document has actuals, a share can still have no total to be a
share of. A built site's operator time and tokens are summed over its
issues that were last worked in the effort window (the portfolio file's
`thresholds.effort_window_weeks`, in weeks that end on the as-of date) and
have a session with its time and its tokens. When the built sites' operator
time sums to 0, no operator-time share is shown:
`no data: no operator time recorded in the last {weeks} weeks`. When their
tokens sum to 0, no token share is shown:
`no data: no tokens recorded in the last {weeks} weeks`. Each reason stands
for that one share on every built site, and the other share is still shown.

When a share is shown, a built site can still have none, for its own
reason, which stands for both its shares:

- `no data: no actuals for this site`: no issue of the site has an actuals
  object;
- `no data: event history not read for this site`: devagent did not read
  the event history of one of the site's issues, so when it was last worked
  is not known. Such a site has no list of issues and no count, and its
  attention per finished issue reads the same reason: without the history
  no finish date is known;
- `no data: worked in the last {weeks} weeks with no sessions recorded for those issues here`:
  the site has issues worked in the window, and none has a session with its
  time and its tokens. The list still names each one, as `no actuals here`.

A share with no value shows one reason, the first that applies: the page's
(no actuals to show, or a total of 0), then the site's. A site with no share
has no effort gap.

## The effort gap and the gap basis

A built site's **effort gap** is the distance, in points, between its
operator-time share and its comparable intended share: the same intended
share its gap is taken against. A site with an operator-time share and no
comparable intended share has no effort gap, for the gap's own reason:
`no intended share set`, or `the built sites' intended shares sum to 0`.
A site with no operator-time share has no effort gap either, and its
share's reason is the one that stands.

Effort share is acted on, in place of backlog share, only when it is
complete: an operator-time share is shown, and no built site has, or may
have, time this build machine did not see. The build decides this once, as
the **gap basis**: `effort` when effort share is complete, else `backlog`
with the reason, the first that applies:

1. No operator-time share is shown: `effort share not shown ({reason})`.
   The reason is that share's text after `no data: `, as in
   `effort share not shown (actuals stale)`.
2. Some built site's time is not all seen:
   `effort share incomplete ({parts})`. The parts count the built sites in
   each state, in this order, joined with `, `, and a state no site is in
   has no part: `{n} sites partial` (some of the site's issues worked in
   the effort window have no session with its time and its tokens),
   `{n} sites without sessions` (none of them has one),
   `{n} sites without actuals` (no issue of the site has an actuals object)
   and `{n} sites without event history` (devagent did not read the event
   history of one of the site's issues, so when it was last worked is not
   known). For one site they read `1 site partial`,
   `1 site without sessions`, `1 site without actuals` and
   `1 site without event history`.

The conflicting-priorities thief and the index's headline are the figures
that read the gap basis. On `effort`, the headline names the largest effort
gap ([The index](#the-index)), and every built site's thief line is its
effort gap against the
`share_gap_points` threshold. On `backlog`, every line keeps its value, its
text and its flag from the backlog gap, and its source ends with `; ` and
the reason above, as in
`the panel's gap: backlog share against intended share, backlog basis; effort share incomplete (1 site partial)`.
So a page that cannot act on effort share says why on each site's line, and
no line mixes the two: a site with no effort gap on the effort basis says
why it has none.

## The report panel

A panel headed `missing or unreadable` lists every portfolio entry the
build found, in report order, as `{section}: {entry}`. The section is
`the portfolio file`, `business requirements` or `settings`, and the entry
is the line `gantry portfolio` prints for it
([portfolio-file.md](portfolio-file.md#checking-the-file)), the milestone
leaf's check included: a full build reads every site's leaves (from
devagent's portfolio JSON, #12), so it can look for the leaf. With no entry it reads `nothing missing or unreadable`.
The file is always named "the portfolio file", never by its path.

## When the page cannot be written

The model, the render and the write are one step. If the model or the
render fails, the build prints
`gantry: error: cannot render strategic.html: <type>: <message>` on stderr
(`<type>` alone when the message is empty); if the write fails, it prints
`gantry: error: cannot write strategic.html: <reason>`. These are the week
view's forms ([week-plan.md](week-plan.md#the-week-view-page)). Either way
the build writes the index without the page's headline, shares or link, and
exits 1
([worksite-page.md](worksite-page.md#every-site-and-the-index)). An older
`strategic.html` from an earlier run stays in the output folder, unlinked,
with its old stamp, until the next build that writes the page replaces it.

## Checking placement on an installation

From a checkout, after a build, this prints how many configured projects
the page has and how many are placed in exactly the way the groups above
allow; it prints counts only, no project name, group, share or text:

```
python3 -c "import sys; sys.path.insert(0, 'tests'); from helpers_strategic import placement_line; print(placement_line(sys.argv[1]))" <output_dir>/strategic.html
```

Run it from the repository's top folder (on Windows, `python` in place of
`python3`). A good result reads `N configured projects, N placed`, with N
your devagent config's project count.

The time thieves have a counts-only line too, read from the page's
embedded data (no site name, issue, reason or text):

```
python3 -c "import sys; sys.path.insert(0, 'tests'); from helpers_strategic import thieves_line; print(thieves_line(sys.argv[1]))" <output_dir>/strategic.html
```

It reads `N built sites; neglect from history: H; neglect no data: z;
flagged: ...; parked not counted: p; started with a pending glyph: s;
parked/started no data: q; uncommitted WBS.md: u`. Every built site whose
planning repository has `WBS.md` history reads in H; z counts those that
read no data.

The effort figures (#25) have a counts-only line as well, read from the
page's embedded data (no site name, host name, issue, share or text):

```
python3 -c "import sys; sys.path.insert(0, 'tests'); from helpers_strategic import effort_line; print(effort_line(sys.argv[1]))" <output_dir>/strategic.html
```

It reads `actuals: read; hosts covered: n; effort share complete: yes|no;
built sites: complete a, partial b, no sessions in the window c, no actuals
d, no recorded work e, event history not read f`: how many hosts the
actuals cover, and how many built sites are in each effort state. When the
page has no actuals to show, the line gives that page's one reason in place
of `read`
([When there are no actuals](#when-there-are-no-actuals)), and stops after
`effort share complete: no`: it counts no site's state.

## Serving

The page is built from the operator's private data. As with every page
built from real data, real pages are meant to be served only on a private
network, for example a tailnet; Gantry writes them to your output folder and
publishes nothing itself ([README](../README.md#your-data-stays-private)).
The public demo's strategic page is built from the fictional samples only
([demo.md](demo.md)).
