# The strategic page

The **strategic page** asks whether the operator's attention is going to the
sites their priorities say it should. It shows one panel per configured
project, grouped under the business requirements each built site serves,
and sets each site's open work and intended share against its backlog
share and, where devagent's actuals reached the build machine, against its
share of the operator's time. Above the panels, a band shows whether the
autonomy milestone is reached and which resource binds the planned week.
The index carries its answer without opening it: one headline, the largest
share gap and then the binding resource, and each built site's backlog
share on its line.

Every full `gantry build` writes it to `<output_dir>/strategic.html`, after
the site pages and the week view and before the index ([worksite-page.md](worksite-page.md#every-site-and-the-index)).
A `--site` build does not. The page is titled `Strategic page`. A line at
the top says `plans and estimates only` when every figure comes from the
plans and their estimates. When the build read actuals (#25), that line is
the coverage of the actuals instead
([Effort share and attention per finished issue](#effort-share-and-attention-per-finished-issue)).

The page reads three things, each once per build: each site's open work,
from the same totals its worksite page uses
([worksite-page.md](worksite-page.md)), the portfolio file, from the
build's one read of it ([portfolio-file.md](portfolio-file.md)), and the
week plan the same build made, in memory, never its file
([week-plan.md](week-plan.md)). With no `portfolio_file`
configured, the page renders with one note, `no portfolio file configured`,
every panel shows `no intended share set`, and there are no requirement
groups.

## The band

A band above the groups answers two questions before any panel: whether
the autonomy milestone is reached, and which resource binds in the planned
week. The page computes neither answer: the milestone is one leaf's state,
and the binding resource is the week planner's
([week-plan.md](week-plan.md#the-binding-pool)).

### The autonomy milestone

The first line reads `Autonomy milestone`, a colon, and the milestone's
state. The milestone is the leaf the portfolio file's `[milestone]` table
names by project and issue id
([portfolio-file.md](portfolio-file.md#settings-keys)). Its state is the
first of these that applies:

1. `no portfolio file configured`: `portfolio_file` is not set.
2. `milestone not known: the portfolio file's settings were not read`: the
   file or its settings block could not be read, or the block's version is
   not one Gantry knows.
3. `no milestone configured`: the settings were read and hold no
   `[milestone]` table. A misspelt table, such as `[milestones]`, reads the
   same, and the portfolio report names its unknown key.
4. `milestone not readable: see the portfolio report`: a `[milestone]` table
   is there but cannot be used, for example a missing `project` or an
   outline position for its `issue`; the report says why.
5. `names a project not in this installation`: its project is not a site in
   the devagent config.
6. `site not built: {reason}`: its site has no page in this build, with the
   reason the index gives.
7. `names no leaf`: no leaf on its site has the issue id.
8. `reached`: the leaf is done (`x`).
9. `not reached: {state}`: the leaf is open, `{state}` being `pending`,
   `in progress`, `stuck`, `blocked externally` or `parked`.
10. `skipped`: the leaf is skipped (`-`).

From the fifth state on, the state follows `{label} ({site} {issue})` and a
colon: the milestone's label (`autonomy milestone` unless the table gives
one), its project and its issue id. On `reached`, `not reached` and
`skipped`, that part links the leaf on its site page
(`sites/<name>.html#leaf-<key>`, [worksite-page.md](worksite-page.md)).
When several leaves carry the issue id, the first in `WBS.md` order is
used, as a foreign entry naming a duplicated issue is, and the line adds
`; names {n} leaves; the first is shown`.

The leaf's state is its `WBS.md` glyph as devagent's aggregator read it
into the portfolio JSON (#12), the same read every page of the build uses;
no history is read, so the line shows the current state only. The
portfolio report's `milestone_no_leaf` check and this line take each built
site's leaves from the same scan, so on a site built when both ran,
`names no leaf` shows exactly when the report lists `milestone_no_leaf`. On
a site that was not read or not rendered, the report lists
`milestone_no_leaf` too (the site could not be read), and the line keeps
the earlier state, `site not built`. A site whose page could not be written
was still built when the report was made, so the report may list nothing
or `no leaf on …` for it, while the line shows `site not built`.

### The binding resource

The second line names the pool that the week plan of the same build reports
running out first in the planned week:
`binding resource: {pool} (week plan basis)`. `{pool}` is the plan's own
name for it, shown as text (`operator attention hours` or `agent lanes`
today), so a pool the planner adds later needs no change here. The other
forms:

- `binding resource: none ran out in the planned week (week plan basis)`
  when the plan says no pool ran out;
- `binding resource: no data: {reason}` when the planner could not plan,
  with its reason ([week-plan.md](week-plan.md#when-there-is-no-plan)), or
  `binding resource: no data` when the plan gives none;
- `binding resource: no data: {reason}` with the reason
  `week plan version {version} not known` for a plan of a version this
  Gantry does not know, of which nothing else is read;
- `binding resource: no data: {reason}` with the reason
  `this build made no week plan` when the build made none.

The pool comes from the plan this build made, in memory: the line never
reads `week-plan.json`, so a plan file an earlier build left in the output
folder is never shown, and it never takes the pool from a schedule or from
devagent directly. When the build could write the week view, the line ends with a
link to it, `Week view`.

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
  `also {quantity} {unit} in this site's own unit, left out of totals across sites; {count}, {n} of them at the default unit (counted as unestimated)`.
  `{count}` is `{n} leaves` or `1 leaf`. A leaf sized only in a site-only
  unit has no time value, so every one is already in the hours at the
  default unit (#13): `2 leaves, 2 of them at the default unit (counted as unestimated)`.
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
- **Effort and attention**: its operator-time share and its token share,
  its effort gap, the issues worked in the effort window, its attention
  per finished issue and its agent time, operator time and tokens per
  finished issue week by week, with how each week's busy time and tokens
  divide, each from the actuals or with the reason it has none
  ([Effort share and attention per finished issue](#effort-share-and-attention-per-finished-issue)).
- **Time thieves**: a row of five ([Time thieves](#time-thieves)).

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
leaf's estimate, over the leaves its schedule plans. A leaf with no time
value in devagent's reading of its `est:` counts at the default unit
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

- when the page has actuals, two notes on what its shares count and, while
  its shares are incomplete, the `shares incomplete` line
  ([A site's effort state](#a-sites-effort-state));
- the totals line, `Open work across built sites: {hours} h{inc}`, each
  site once, then `Site-only units are left out of totals across sites.`;
- when the applying allocation puts a share on projects that are not built
  or on names not in devagent's config, the off-page line,
  `Intended share outside the gap comparison: {parts}.`, whose parts are
  `{pct} on projects not built` and
  `{pct} on projects not in devagent's config`, each only when above 0,
  joined with ` and `;
- whenever an allocation applies,
  `Gaps compare each intended share rescaled over built sites.`;
- after those lines, which continue the totals line, and before the groups,
  the agent time, operator time and tokens per finished issue across built
  sites, week by week, with how each week's busy time and tokens divide,
  each issue once, whenever the build attached them
  and a site is built
  ([Agent time, operator time and tokens per finished issue, week by week](#agent-time-operator-time-and-tokens-per-finished-issue-week-by-week)).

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
  `{effort}` is the site's operator-time share, and the text has no
  unestimated clause: operator time is measured, and the headline counts no
  leaf. Its element is still the `headline` figure and carries
  `data-unestimated="0"`, so every headline carries the attribute, and its
  `data-source` names the actuals
  ([Figures and their sources](#figures-and-their-sources)). When an allocation
  applies and no built site has a comparable intended share, it reads
  `Largest share gap: none, no built site has both an operator-time share and a comparable intended share (operator-time share, last {weeks} weeks)`;
  with no applying allocation it stays `no intended shares set`. On the
  backlog basis, whatever the reason, the headline is the one a build
  without actuals writes: the same text and the same attributes.
  After the headline, on either basis, `; ` and the **binding clause**, the band's binding resource
  in short: `binding: {pool} (week plan basis)`,
  `binding: none ran out (week plan basis)`, or `binding: no data`. The
  no-data reason is never on the index: the strategic page's band gives it.
  The clause is a `binding` figure with the band's `data-source`, so the
  index, the band and the week view's binding line name one pool from one
  plan.
- **Each built site's line** ends, after a ` · ` separator, with
  `backlog share {pct}`, then ` (includes M unestimated leaves)` when M is
  above 0, or `no open work` when no built site has open work. It is the
  same figure the site's panel shows. A not-built line gets nothing.
- **The view links** gain `Strategic page`, to `strategic.html`, after
  `Week view` when the build wrote the week view.

When `strategic.html` was not written, the index has no headline, no share
on any line and no `Strategic page` link in its list of views. The
[navigation bar](worksite-page.md#the-navigation-bar) still links the page
when it rendered and could not be written.

## Figures and their sources

Every figure is an element carrying `data-figure`, its kind, and
`data-source`, the record it comes from. On the strategic page a visible
source follows each figure. The kinds:

| `data-figure` | Where | `data-source` |
|---|---|---|
| `hours` | a built site's open work | `WBS.md`: a leaf's hours come from its own `est:` (#13); the estimates file gives none |
| `intended` | a panel's intended share | `the portfolio file, allocation from {date}` |
| `backlog` | a built site's backlog share | `computed from open work` |
| `gap` | a built site's gap | `computed from open work` |
| `total` | the totals line | `each built site's WBS.md` |
| `group-sum` | each group heading | its parts' sources joined with `; `, or `no intended or backlog share in this group` |
| `headline` | the index's headline | `computed from open work and the portfolio file, allocation from {date}`; on the effort basis `the portfolio JSON's actuals and the portfolio file, allocation from {date}`; with no applying allocation, `the portfolio file`, or `no portfolio file configured` |
| `index-share` | each built site's line on the index | `computed from open work` |
| `thief-wip` | a built panel's thieves row: too much WIP | `WBS.md glyphs and committed checklists; this machine's checklists for the labelled part` |
| `thief-unknown-deps` | the row's unknown dependencies | `WBS.md depends_on entries on open leaves` |
| `thief-unplanned` | the row's unplanned work | `the fire collector: fires list, open P0 leaves and STUCK markers`, ending `; fires list not configured` when none is |
| `thief-priorities` | the row's conflicting priorities | on the backlog basis `the panel's gap: backlog share against intended share, backlog basis`, then `; {reason}`, the gap basis's reason, when the gap basis has one; on the effort basis `the panel's effort gap: operator-time share against intended share, from the portfolio JSON's actuals` |
| `thief-neglect` | the row's neglected work | `WBS.md history in the planning repository` |
| `fires-no-site` | the line above the groups | `the fires list` |
| `coverage` | the coverage line: the page's top line, saying what the actuals cover; on a page with no actuals to show, the line under `plans and estimates only`, giving the reason | `the portfolio JSON's actuals` |
| `shares-incomplete` | the line above the totals, when a built site has time not seen here | `the portfolio JSON's actuals` |
| `effort` | a built panel's operator-time share | `the portfolio JSON's actuals` |
| `token` | a built panel's token share | `the portfolio JSON's actuals` |
| `effort-gap` | a built panel's effort gap | `the portfolio JSON's actuals and the portfolio file, allocation from {date}` |
| `actuals-unseen` | a partial site's count of issues worked in the effort window without actuals here | `the portfolio JSON's actuals` |
| `issue-actuals` | each row of a built panel's list of issues worked in the effort window | `the portfolio JSON's actuals` |
| `attention` | each month row of a built panel's attention per finished issue, or the one reason in their place | `the portfolio JSON's actuals` |
| `finished-unseen` | a built panel's count of finished issues without actuals | `the portfolio JSON's actuals` |
| `finished-undated` | a built panel's count of finished issues without a finish date | `the portfolio JSON's actuals` |
| `pace` | each week row of a built panel's weekly block, or the one reason in their place | `the portfolio JSON's actuals` |
| `pace-all` | each week row of the block across built sites, or the one reason in their place | `the portfolio JSON's actuals` |
| `pace-split` | the second line of each week row of a built panel's weekly block that is not `none` | `the portfolio JSON's actuals` |
| `pace-split-all` | the second line of each week row of the block across built sites that is not `none` | `the portfolio JSON's actuals` |
| `milestone` | the band's milestone line | `WBS.md of {site} and the portfolio file` from `names no leaf` on; `the portfolio file` for the not known, not configured and not readable states and for `names a project not in this installation` and `site not built`, where no WBS.md was read; `no portfolio file configured` |
| `binding` | the band's binding line, and the index headline's binding clause | `week plan as of {as_of}`, the week view's binding source; `the week plan of this build` when there is no plan of a known version |

A figure element exists only where a value is shown, except that the
headline, every index share and every group heading's `group-sum` are
always figures, including `no intended shares set`, the no-gap headline,
`no open work` and `nothing to sum`, that every `thief-*` figure and
`fires-no-site` is a figure whether its text is a value or its
`no data: <reason>`, and that the band's `milestone` and `binding` figures
and the index headline's binding clause are figures in every state,
`no milestone configured` and `binding: no data` included. Every
`coverage`, `effort`, `token`, `attention`, `pace` and `pace-all` figure is
a figure in every state too: a share with no value shows its reason, never a 0.
Every `pace-split` and `pace-split-all` figure is a figure in every state
it is drawn, a part with no value reading its reason, and neither is drawn
on a `none` row or in a block that reads a reason.
`no intended share set`, the page's `no open work` and
`no page, so no open work counted` are plain text. A not-built panel with a
share has an `intended` figure and no `gap`.

`data-unestimated` (`data-unestimated="N"`, N the unestimated leaves it includes) is
on every `hours`, `backlog`, `total`, `headline`
and `index-share` figure, including when N is 0, and on `group-sum` (the
summed N of its built members); it is never on `intended`, `gap`,
`milestone` or `binding`, nor on a figure the actuals give. On the index,
the headline, its binding clause and the index shares carry `data-source`
with no visible source. Later views use the same attributes for the figures
they add.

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
None when not known, and `text`), and `band`: its `milestone` (`state`, one
of the ten above by code, `text`, `source`, `label`, `site`, `issue`,
`leaf_state`, `href`, `leaves` and `reason`) and its `binding` (`pool`,
`none_ran_out`, `no_data`, `reason`, `as_of`, `text`, `source` and
`week_link`, whether the line links the week view). Every full build sets
it; it is None only on a page rendered without the band.
A thief figure carries `data-source` and its visible source like every
figure, its text being a value or its `no data: <reason>`.

The block also holds the effort figures (#25). The top level has `actuals`
(None when the build attached no effort figures): `state` (`read`, or
`no_data` when the page has no actuals to show), `no_data` (that page's one
reason, or None), `hosts` (the hosts the coverage line names; empty when
the page has no actuals to show), `generated_at` (the actuals file's time in
UTC, as `YYYY-MM-DDTHH:MM:SSZ`; None when the document names none, when the
page has no actuals to show, and always in sample mode),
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
with no actuals to show, every panel's `effort` holds no state and no value:
its `unseen` is 0, its `issues` empty and its `attention` None.

The block holds the weekly rows too (#234). Each built panel's entry has
`pace` beside `effort`: None on a not-built panel and when the build
attached none, else `{"weeks": [...]}` with eight entries, oldest first,
each with `monday` (`YYYY-MM-DD`), `partial`, `count`, the unrounded
`agent_h`, `operator_h` and `tokens` (each None when `count` is 0),
`no_data` (the block's reason, or None), and the second line's figures
(#235): the unrounded `tests_pct`, `ci_pct`, `model_pct` and `fable_pct`
(each None when its part reads a reason) and `split_no_data` (the reasons
the line reads, in line order, or None when it reads none). Under a reason
every entry has `count` 0 and None figures, and all five of these are None
on a week with no issue too. The top level has `pace_all` after `band`: None
when no block across built sites is drawn, else
`{"weeks": [...], "left_out": n}`, with the same entries and `left_out` the
number of built sites left out. When every built site is left out, that is
every built site. It is 0 on a page with no actuals to show.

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
with `; {reason}` appended when the gap basis has one: the reason effort
share is not acted on, which every build gives. With no gap the reason is
`no intended share set`, `no open work across built sites` or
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

## Effort share and attention per finished issue

When the build read actuals (#25), the page shows where the operator's time
and the tokens went over the effort window, beside the plans, the
operator's hours per finished issue, month by month, and the agent's time,
the operator's time and the tokens per finished issue, week by week, for
each site and across sites (#234). Every one of these
figures comes from the actuals in devagent's portfolio JSON
([worksite-page.md](worksite-page.md#reading-devagents-portfolio-json)):
Gantry reads no actuals file itself. The page is written for one build
machine. It shows only what that machine's document holds, names the hosts
that covers, never shows time it did not see as 0, and acts on effort share
only when it is complete.

### Actuals, and what reaches this build machine

devagent records what each issue cost: its tokens, the agent's time and the
operator's time, with the sessions they came from and the issue's dated
events (`/devagent:actuals`). It keeps that file under its own home on each
machine, and its aggregator copies each issue's object into the portfolio
JSON. So actuals reach the build machine only where session archives are
gathered there. Getting other machines' sessions to the build machine is a
devagent-side gap, which Gantry does not close: the page shows what this
machine saw and names the hosts that covers.

An issue **has actuals here** when its object in the document holds at
least one session together with its time and its tokens. Any other issue
has none here: its time and tokens are unknown, never 0, and it enters no
share and no average. A missing session has two causes, and the page never
says which applies: the issue was worked from a host whose archives did not
reach this build machine (a host not seen here), or it was worked in a
session devagent did not attribute to the issue.

A site's issues are the `issue:` ids of its leaves, each id once, at its
first leaf in line order. An id held by a row, a line with children, is
not a leaf's. An object for any other id, or for a leaf of a site that is
not built, is in no sum, share, list or count. It is still read: its
sessions' hosts are named on the coverage line, and it counts when the page
asks whether the document holds any actuals at all
([When there are no actuals](#when-there-are-no-actuals)).

### The coverage line

The page's top line is the coverage, in place of `plans and estimates only`:
`actuals as of {time}, covering sessions from hosts: {hosts}; only sessions whose archives reached this build machine are counted; only issues that are leaves of a built site count`.
`{time}` is the actuals file's generation time, written as the stamp writes
a time. `{hosts}` is the distinct host of every session in every issue's
object the document holds, an issue of no built site included, sorted by
code point and joined with `, `, each as devagent wrote it (its `local`
included). In sample mode, and when the document names no time, the line
leaves the time out:
`actuals covering sessions from hosts: {hosts}; only sessions whose archives reached this build machine are counted; only issues that are leaves of a built site count`.

### Dates and the effort window

**The date rule.** An event row's day is the first ten characters of its
time, when they are a real `YYYY-MM-DD` date and the time ends there or goes
on with `T` or a space. No time zone is converted: a tracker row keeps the
date of its own offset, and a checklist row its date as written, so every
machine reads the same day. A row whose time has any other form is ignored.
A row dated after the as-of date is ignored too, by every rule below.

**The effort window** is 7 × N whole days ending on the as-of date, both
ends included. N is the portfolio file's `thresholds.effort_window_weeks`,
4 when it is not set or not read
([portfolio-file.md](portfolio-file.md#settings-keys)). The window's last
day is the as-of date and its first day is as-of − 7N + 1: with N at 4 and
an as-of date of 2026-01-20 it runs from 2025-12-24 to 2026-01-20, so a row
27 days before the as-of date is inside it and one 28 days before is not.

**An issue's last work event** is its latest event row, on or before the
as-of date, of any kind but `opened` and `log`: those two say nothing of
when the issue was worked, and every other kind does (`step_done`,
`mr_merged`, `closed` and any kind devagent adds). An issue is **worked in
the window** when it has an object and the day of its last work event is in
the window. The actuals hold one total per issue, not one per day, so no
issue's time is split across weeks, and the page notes
`each issue's whole time counts in the window holding its last work event`.

### Effort share and token share

A built site's operator time and tokens are summed over its issues worked in
the window that have actuals here. Its **effort share** is its operator
time as a percent of the built sites' operator time, each site once; its
**token share** is the same for tokens. An issue's tokens are devagent's
weighted total for it (`tokens.total`), not its raw counts per model. Token
share leaves out every token devagent charged to no issue: each project's
overhead and the remainder no project claims, neither of which the reader
keeps. The page notes `token share counts only tokens attributed to issues`.
Time and tokens on an issue that is not a leaf of a built site are in no
total.

Each built site's panel shows, after its gap, its operator-time share,
`operator time, last {weeks} weeks: {pct}`, and its token share,
`tokens, last {weeks} weeks: {pct}`. `{weeks}` is the effort window's
number, always with the word `weeks`. Shares are whole percents, half up,
as the backlog share is, and the backlog share stays on the panel, labelled
as before.

A share needs a total to be a share of. When the built sites' operator time
sums to 0, no operator-time share is shown:
`no data: no operator time recorded in the last {weeks} weeks`. When their
tokens sum to 0, no token share is shown:
`no data: no tokens recorded in the last {weeks} weeks`. Each reason stands
for that one share on every built site whose state gives it no reason of
its own ([A site's effort state](#a-sites-effort-state)), and the other
share is still shown.

### A site's effort state

Each built site is in one of six states, the first that applies. In the
first three the site has no share, and reads the state's reason in place of
each share, never a 0.

1. **No actuals.** No issue of the site has an object in the document:
   `no data: no actuals for this site`.
2. **Event history not read**, unless an earlier reason applies. devagent
   did not read the event history of one of the site's issues, which is not
   the same as an issue with no events, so when the site was last worked is
   not known: `no data: event history not read for this site`. Such a site
   has no list of issues and no count, and its attention per finished issue
   reads the same reason: without the history no finish date is known.
3. **No sessions in the window**, unless an earlier reason applies. The site
   has issues worked in the window, and none has actuals here:
   `no data: worked in the last {weeks} weeks with no sessions recorded for those issues here`.
   Its list still names each one.
4. **Partial**, unless an earlier reason applies. Some of the site's issues
   worked in the window have actuals here and some have none. Its shares are
   of its seen time alone, and each carries the mark
   `, partial: {count} without actuals here`. The panel also counts those
   issues, `{count} worked in the last {weeks} weeks without actuals here`.
   `{count}` is `1 issue` or `{n} issues`, and the count is never shown at 0.
5. **No recorded work**, unless an earlier reason applies. The site has
   objects and no issue worked in the window. Its shares are `0%`, each with
   the mark `, no recorded work in the last {weeks} weeks`.
6. **Complete**, unless an earlier reason applies. Every issue of the site
   worked in the window has actuals here, and its shares carry no mark of
   their own.

A share with no value shows one reason, the first that applies: the page's,
when it has no actuals to show
([When there are no actuals](#when-there-are-no-actuals)); then the site's
state, in the first three; then that share's total of 0. The site's state
comes before the total because a site in one of the first three states adds
to no sum. So when every built site is in one of them, the total is 0 only
because nothing could be summed, and each site says what was not seen here,
never that no time or no tokens were recorded.

**Effort share is complete** when operator-time shares are shown and every
built site is complete or has no recorded work, so no site is in one of the
first four states. Only then is it a basis anything acts on
([The effort gap and the gap basis](#the-effort-gap-and-the-gap-basis)): a
site's unseen time is missing from every other site's total too.

**Every share is marked while incomplete.** When a share is shown and some
built site is in one of the first four states, every shown share and effort
gap, on every panel, a complete site's included, carries the mark
`, incomplete`, and the page says so once above the totals:
`shares incomplete: {n} sites have time not seen here, so every share's total misses it`,
or, for one site,
`shares incomplete: 1 site has time not seen here, so every share's total misses it`.
The mark and the line apply to the token share as to the operator-time
share. On a page whose effort share is complete neither appears.

The marks are suffixes inside the figure's text, in this order: the partial
mark, the no-recorded-work mark (on a share, after its `0%`, and never on an
effort gap) and, last, `, incomplete`.

### The issues worked in the window

Under its shares and its effort gap, a built site's panel lists its issues
worked in the window, in line order, one row each, `{issue}: {actuals}`:
the issue's id, linked to its leaf on the site's page, then
`{tokens} tokens, agent {agent} h, operator {operator} h` (tokens whole,
half up, grouped with commas; the agent's wall-clock hours and the
operator's hours, half up to one decimal). An issue worked in the window
with no actuals here is listed too, as `no actuals here` in place of its
figures, so a partial site's count names its issues. No session's host,
folder or id is shown anywhere but the host names on the coverage line.

### Attention per finished issue

Each built site's panel shows the operator's attention per finished issue
over six calendar months: the as-of date's month and the five before it,
oldest first. A row reads `{month}: {hours} h per finished issue ({count})`:
the operator hours of the site's finished issues that have actuals here and
whose finish date is in that month, divided by their count, with the count
shown (`1 issue` or `{n} issues`); the hours are half up to one decimal. A
month with no such issue reads `{month}: none`. `{month}` is `YYYY-MM`. The
as-of date's month is partial, since it runs only to that date, so the last
row's month reads `{month} to {as_of}`, as in
`2026-01 to 2026-01-20: none`.

An issue is **finished** when its leaf is done (`[x]`): its first leaf in
line order, when several leaves hold its id. A skipped leaf (`[-]`) is not
finished here, although devagent counts it as finished: no work was
delivered, so a skipped leaf is in no row and no count.

An issue's **finish date** is the day of its latest `closed` row on or
before the as-of date, so an issue closed, reopened and closed again is
dated by its last close. When it has no such row, it is the day of its
latest `mr_merged` row on or before the as-of date. The issue's whole
operator time counts in the month it finished, whenever it was spent.

Beside the rows are two counts per site, not per month, each shown at 0 too:

- `{n} finished without actuals`: the site's finished issues with no actuals
  here (no object, or no session with its time and its tokens), and its done
  leaves that hold no `issue:` id, which no object can belong to;
- `{n} finished without a finish date`: the site's finished issues that have
  actuals here and no `closed` or `mr_merged` row on or before the as-of
  date.

The two counts never overlap: a finished issue is placed by the first rule
that takes it, and the first count is tried first, so an issue with no
actuals here and no finish date is counted only as finished without
actuals. Neither count enters a month's figure. A finished issue with
actuals here that finished before the six months is in no row and in
neither count.

### Agent time, operator time and tokens per finished issue, week by week

Each built site's panel also shows, under its attention per finished issue,
the agent's time, the operator's time and the tokens per finished issue
over eight weeks (#234, FR-31), under the heading
`per finished issue, week by week`. A week runs Monday to Sunday. The eight
are the as-of date's week and the seven before it, oldest first. A week
row's week reads `week of {monday}`, its Monday as `YYYY-MM-DD`. The as-of
date's week is partial, since it runs only to that date, so the last row's
week reads `week of {monday} to {as_of}`: it does so even when the as-of
date is a Sunday, as the as-of month stays partial on its last day, and on
a Monday it reads, for example, `week of 2026-01-19 to 2026-01-19`.

The issues a week counts are the site's finished issues that have actuals
here and whose finish date is in the week, by the same definitions as
attention per finished issue: finished, actuals here and the finish date
are those of [Attention per finished issue](#attention-per-finished-issue).
An issue counts whole in the week it finished: all its time and tokens are
in that week, whenever they were spent. A row reads
`{week}: agent {agent} h, operator {operator} h, {tokens} tokens per finished issue ({count})`,
as in
`week of 2026-01-05: agent 9 h, operator 5 h, 6,000,000 tokens per finished issue (1 issue)`:
each figure is the sum over the week's issues divided by their count, shown
with the count (`1 issue` or `{n} issues`). The hours are half up to one
decimal, a whole number bare (`9 h`), and the tokens whole and
comma-grouped, half up. A week with no such issue reads `{week}: none`.

The agent's time is its wall-clock time (devagent's `agent_wall_s`): the
wall-clock spans in which a session worked on the issue, idle gaps cut, as
the list of issues worked in the window shows it. Its busy time
(`agent_busy_s`) is not shown as hours: the second line below divides it.
An issue is placed by its finish date, the rule of
the attention rows, and not by the date of its last `closed` row alone, as
the week page's measured attention ratio places its issues
([week-plan.md](week-plan.md)): an issue with only a merge is in a week here.

**How busy time and tokens divide** (#235). Each week row that is not
`none` gains a second line, under its figure in the same row, in both
blocks: the shares of the agent's busy time spent running tests, waiting on
CI and in the model, and the Fable share of the tokens, as in
`tests 33%, CI 17%, model 33% of busy time; Fable 25% of tokens`. It reads
`{time}; {tokens}`, whose time part is
`tests {tests}%, CI {ci}%, model {model}% of busy time` and whose token part
is `Fable {fable}% of tokens`. Each share is pooled over the row's issues:
`{tests}` is their summed `tests` seconds (devagent's `time.kinds`, main
and subagents added) as a percent of their summed busy seconds
(`time.agent_busy_s`), `{ci}` and `{model}` likewise, and `{fable}` their
summed tokens on Fable models (`tokens.by_model`) as a percent of their
summed `tokens.total`. A share of the pooled sums is not a mean of each
issue's share: with busy times of 3600 and 1800 seconds and tests of 1800
and 0, the tests share is 33%, not 25%. Each share is a whole percent, half
up, as the page's other shares are, and the row's count stays on its first
line. The three kinds need not sum to 100: busy time has other kinds, which
this line does not show. Either part can read its reason in place of its
value (below), so the line has four forms: both values, either part a
reason, and both reasons. The line names no model and no host. Across built
sites, it pools the issues of the row: each issue of every pooled site
once, under the same rules. A `none` row, and a block that reads a reason,
draws no second line. devagent writes these fields from the actuals file
that adds them; an issue whose actuals came from an older file has neither,
and its rows read the reasons. The values need devagent at the release
`tests/devagent-latest.pin` names, or later, and actuals regenerated by it.

A model is a Fable model when its id contains `claude-fable`: Gantry's own
match on the id, as P0 is its own match on the priority (FR-9). The match
changes only here.

Each part of a row's second line takes the first reason that applies, in
place of its value:

- the time part reads `no breakdown of busy time` when any of the row's
  issues lacks its busy time or its `tests`, `ci` and `model` kinds;
  `no busy time` when the issues have them and their busy time sums to 0;
  and `no breakdown of busy time` again when a share would round to more
  than 100% or is not a finite number, which devagent's fields never give;
- the token part reads `no breakdown of tokens` when any of the row's issues
  lacks its tokens by model; `no tokens` when their tokens sum to 0; and
  `no breakdown of tokens` again when the Fable share would round to more
  than 100% or is not a finite number.

An issue lacking a field outranks a zero sum: a row with one issue without
the kinds reads `no breakdown of busy time`, whatever the others' time.

Under the rows, one note says how to read them:
`each issue counts whole in the week it finished; per issue, not per line of change; weeks with few issues swing widely`.
The figures are per issue, not per line of change, and one large or small
issue moves a week with few issues a long way. An issue worked partly on
another host reads low, as its attention does
([Limits](#limits)). The note is drawn only under rows, never beside a
reason.

A site whose attention per finished issue is not shown reads the same
reason in place of its eight rows, one figure, and no note: the page's
reason when it has no actuals to show, else
`no data: event history not read for this site`.

**Across built sites.** Under the totals, after the lines that continue
them, one block pools the week rows of the built sites under the heading
`per finished issue across built sites, week by week`. Each week holds the
issues of every built site whose finished issues can be dated here, each
issue once (a site that serves two requirements has two panels and is
pooled once), and its figures are worked over them all, not averaged over
the sites. A site whose event history was not read
(`no data: event history not read for this site`) is left out, and its
issues are in no pooled week. Under the pooled rows the same note is drawn,
followed, when a site is left out, by
`, leaving out {count} whose finished issues cannot be dated here`, where
`{count}` is `1 site` or `{n} sites`. When every built site is left out the
block reads `no data: no site's finished issues can be dated here` in place
of its rows, and on a page with no actuals to show it reads the page's
reason; neither draws the note. With no built site there is no such block.

**Links to the look-back pages.** When the build wrote
[look-back pages](look-back.md#the-pages-a-build-writes) (#300) and a
look-back week starts on Monday at 00:00, each pooled row whose week has a
page ends with the link `look-back of this week`, after its figure and
outside it. A row of a week with no page has no link, and neither has any
row of a site's own panel, which is one site's. When no row can link (the
weeks start at another day or time, or the block reads a reason), one link,
`Look-back of the newest finished week`, follows the block's note or
reason; with no built site it stands alone in the block's place. With no
finished week that has a page there is no link. Neither link gives a count,
because a week's row and its look-back page can differ by an issue
([why](look-back.md#the-pages-a-build-writes)). The links change no figure
and nothing in the data block.

Neither block names a session, a host, a folder, a model or an issue id: a
row holds only its week, the three figures and the count, and its second
line.

### When there are no actuals

When the document holds no actuals a page can use, one reason stands for
the whole page, the first that applies:

1. devagent reported its actuals file unavailable:
   `no data: actuals {cause}`. From devagent's schema 1.6 the cause is the
   entry's `cause`: devagent's `missing`, `unreadable` and `stale` read as
   written, and `unusable` reads `invalid`; a value Gantry does not know reads
   `unreadable`. An entry with no `cause`, and every entry below 1.6, is read
   from its message. Below 1.6 devagent's message is the file's path and
   then one of four fixed forms, and the cause is read from the fixed words
   after the path, the forms tried in this order (two of them carry
   devagent's own detail, which could hold another form's words):

   | Cause | devagent's message | What devagent found | devagent's `cause` (1.6) |
   |---|---|---|---|
   | `invalid` | `{path} is not a usable actuals document: {detail}; actuals are empty; run /devagent:actuals` | the file is not an actuals document it can use | `unusable` |
   | `unreadable` | `{path} could not be read: {detail}; actuals are empty` | it could not read the file | `unreadable` |
   | `missing` | `{path} does not exist; actuals are empty; run /devagent:actuals` | the file does not exist | `missing` |
   | `stale` | `{path} was generated at {at}, more than {days} days before this document; actuals are empty; run /devagent:actuals` | the file was generated more than devagent's limit in days before the portfolio JSON | `stale` |

   A message in none of those forms, and entries whose causes differ, read
   `unreadable`. The message itself is never shown, on this page or any
   other: below 1.6 it starts with the file's path on the machine devagent
   ran on, and from 1.6 its wording is not devagent's contract.
2. The document was written without actuals, or no object anywhere in it
   has actuals here: `no data: no actuals in the portfolio JSON`. The check
   is over the whole document, not over the built sites' issues: an object
   on a site that is not built, or on an id no leaf holds, counts like any
   other.

devagent's report wins when both apply: a document whose report says stale
and in which no object has a session reads `no data: actuals stale`.

On such a page the top line stays `plans and estimates only`, and the
reason is shown once under it, as the `coverage` figure. Each built site's
panel reads the reason in place of its operator-time share, its token share,
its attention per finished issue and its weekly rows, and shows no effort
gap, no list of issues and no count; the block across built sites reads it
in place of its rows too. No share is shown on such a page, not even a partial
one.

One object with actuals here, anywhere in the document, is enough for the
page to have actuals. So when the only such objects are on a site that is
not built, or on ids no leaf holds, the page is not the one above. Its top
line is the coverage line, naming their hosts. No built site has time or
tokens to sum. A site in one of the first three states reads its state's
reason, as on any page with actuals
([A site's effort state](#a-sites-effort-state)): a site none of whose
issues has an object reads `no data: no actuals for this site`. A site with
no recorded work is summed, at 0, so each of its shares reads its zero-total
reason, `no data: no operator time recorded in the last {weeks} weeks` or
`no data: no tokens recorded in the last {weeks} weeks`. No site reads
`no data: no actuals in the portfolio JSON`.

### The effort gap and the gap basis

A built site's **effort gap** is the distance, in points, between its
operator-time share and its comparable intended share: the same intended
share its gap is taken against, and unrounded values, as the gap's are. The
panel keeps its gap, on backlog share, unchanged, and shows the effort gap
beside it as a figure of its own:
`effort gap {points} points against intended {comparable} rescaled over built sites`,
with the marks the site's shares carry, the no-recorded-work mark apart. A
site with an operator-time share and no comparable intended share has no
effort gap, for the gap's own reason: `no intended share set`, or
`the built sites' intended shares sum to 0`. A site with no operator-time
share has no effort gap either, and its share's reason is the one that
stands.

Effort share is acted on, in place of backlog share, only when it is
complete. The build decides this once, on the model the page and the index
are both written from, as the **gap basis**: `effort` when effort share is
complete, else `backlog` with the reason, the first that applies:

1. The page has no actuals to show
   ([When there are no actuals](#when-there-are-no-actuals)):
   `effort share not shown ({reason})`, the reason being the page's after
   `no data: `, as in `effort share not shown (actuals stale)`.
2. Some built site's time is not all seen:
   `effort share incomplete ({parts})`. The parts count the built sites
   that are partial, without sessions in the window, without actuals and
   without event history, in that order, joined with `, `; a state no site
   is in has no part: `{n} sites partial`, `{n} sites without sessions`,
   `{n} sites without actuals` and `{n} sites without event history`. For
   one site they read `1 site partial`, `1 site without sessions`,
   `1 site without actuals` and `1 site without event history`.
3. The operator-time total is 0:
   `effort share not shown (no operator time recorded in the last {weeks} weeks)`.

A site's unseen time comes before the total of 0, as in a share's own
reason: a site whose time is not seen here adds to no sum, so on a page
where no built site's time is seen the basis says what was not seen, never
that no time was recorded.

The effort gap is worked out once as well, on the same model. Two figures
act on the gap basis, and neither works a gap out again:

- **The conflicting-priorities thief**
  ([Conflicting priorities](#conflicting-priorities-share_gap_points-default-10)).
  On `effort`, every built site's line is its effort gap against the
  `share_gap_points` threshold, and names that basis. On `backlog`, every
  line keeps its value, its text and its flag from the backlog gap, and its
  source ends with `; ` and the reason above, as in
  `the panel's gap: backlog share against intended share, backlog basis; effort share incomplete (1 site partial)`.
  So a page that cannot act on effort share says why on each site's line,
  and no line mixes the two: a site with no effort gap on the effort basis
  says why it has none.
- **The index's headline** ([The index](#the-index)). On `effort` it names
  the built site with the largest effort gap, in its effort form. It is
  still the `headline` figure, it carries `data-unestimated="0"`, since
  operator time is measured and counts no leaf, and its `data-source` names
  the actuals. On `backlog` it is the headline a build without actuals
  writes, text and attributes alike.

### Limits

What these figures cannot show:

1. **The count of issues worked without actuals here is a lower bound.** An
   issue with no session is placed in the window by its event rows alone,
   usually the tracker's (`mr_opened`, `mr_merged`, `closed`). An issue with
   no object, or whose only row is `opened`, cannot be placed, and is not
   counted.
2. **Attention per finished issue is a lower bound.** An issue worked on
   several hosts counts only the part seen here: the sessions whose
   archives reached this build machine. The weekly rows' agent time,
   operator time and tokens are lower bounds in the same way.
3. **A late `closed` row moves an issue's whole time.** No issue's time is
   split by day, so a close recorded long after the work, as when a batch
   of old issues is closed at once, puts the issue's whole time in the
   window holding that row. The same holds for the weekly rows: a batch
   close moves whole issues, with all their time and tokens, into one
   week.
4. **A tracker outage on devagent's side is not shown.** When devagent's
   event-history run could not reach a tracker, an issue's object still
   holds the events devagent did read, without the tracker's rows. devagent
   records the missing source in its own actuals file, not in the portfolio
   JSON, so the document cannot show it: such an issue can read as not
   worked in the window, or as finished without a finish date, and the page
   cannot say why. Such an issue is in no weekly row either.
5. **Seen time that no row places is in no share.** An issue with sessions
   whose only rows are `opened` and `log` has no last work event, so its
   time is in no window. A site whose issues are all like that reads `0%`
   with `, no recorded work in the last {weeks} weeks`. No recorded work is
   not time unseen, so such a site still counts toward effort share being
   complete: on the effort basis the conflicting-priorities thief and the
   index's headline act on that `0%`, and can flag the site as getting less
   than its intended share while its seen hours are in no figure. An issue
   in progress with sessions and no `step_done`, `closed` or `mr_merged`
   row yet is such an issue.
6. **The actuals' age is not judged against the as-of date.** devagent
   refuses an actuals file generated more than its limit in days before the
   portfolio JSON. No rule compares the actuals' time with the as-of date,
   so a build whose as-of date is far from that time still shows them.
   Outside sample mode the coverage line states the time, which is the only
   sign.
7. **Fork-tracker issues are understated at the pinned release.** At the
   release `tests/devagent.pin` names, devagent keys part of the work on a
   fork-tracker issue (one pulled from a fork's tracker) under another
   issue's key. Such an issue does have sessions, so it is not unseen: its
   total is understated, and the missing part is charged to that other key,
   which may be another site's issue. Neither can be detected from the
   actuals, and Gantry uses them as given, until mtibbits/devagent#891
   lands.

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

The model and the render are one step, done before the build writes any
page, and done again when an earlier file could not be written. If the model or the render fails, the build prints
`gantry: error: cannot render strategic.html: <type>: <message>` on stderr
(`<type>` alone when the message is empty); if the write fails later, it prints
`gantry: error: cannot write strategic.html: <reason>`. These are the week
view's forms ([week-plan.md](week-plan.md#the-week-view-page)). Either way
the build writes the index without the page's headline or shares, and with
no link in its list of views, and exits 1
([worksite-page.md](worksite-page.md#every-site-and-the-index)). An older
`strategic.html` from an earlier run stays in the output folder with its old
stamp, until the next build that writes the page replaces it. When the page
failed its first render, nothing links that older file. When it failed
later, the [navigation bar](worksite-page.md#the-navigation-bar) of every
page still links it.

The band is part of the render step, on purpose: a fault while working out
the milestone's state or the binding resource fails the page like any
render fault. The band reads only what the build already read and checked,
in memory, so such a fault is a bug in Gantry, and the page says so loudly
rather than showing a band that only looks right.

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
actuals cover, and how many built sites are in each effort state
([A site's effort state](#a-sites-effort-state)). When the
page has no actuals to show, the line gives that page's one reason in place
of `read`
([When there are no actuals](#when-there-are-no-actuals)), reads
`hosts covered: 0`, since such a page names no host, and stops after
`effort share complete: no`: it counts no site's state.

The band has a line of its own, with the milestone's state as a fixed word
and the binding pool's name, never the milestone's label, site or issue id,
or the planner's reason:

```
python3 -c "import sys; sys.path.insert(0, 'tests'); from helpers_strategic import band_line; print(band_line(sys.argv[1]))" <output_dir>/strategic.html
```

It reads `milestone: <state>; binding: <pool>`, `<state>` being one of
`no portfolio file configured`, `milestone not known`,
`no milestone configured`, `milestone not readable`,
`names a project not in this installation`, `site not built`,
`names no leaf`, `reached`, `not reached` or `skipped`, and `<pool>` the
pool's name, `none ran out` or `no data`. It first checks that the band's
rendered figures show what the page's embedded data says, and fails if
they differ.

## Serving

The page is built from the operator's private data. As with every page
built from real data, real pages are meant to be served only on a private
network, for example a tailnet; Gantry writes them to your output folder and
publishes nothing itself ([README](../README.md#your-data-stays-private)).
The public demo's strategic page is built from the fictional samples only
([demo.md](demo.md)).
