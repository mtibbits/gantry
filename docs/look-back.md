# The look-back

A look-back is an account of one past week, or of any other stretch of
time: which issues finished in it, on which machine, in which phases, and
when each was worked on or waited for the operator. `gantry/look_back.py`
works it out (#298), and `gantry/views/look_back.py` draws it as
[a page](#the-page) (#299). A full build writes
[one page for each of the last weeks](#the-pages-a-build-writes) when the
installation config asks for them (#300).

`look_back(sites, actuals, start, end, reference)` reads no file and no
clock. The caller passes the sites' leaves, the actuals part of devagent's
portfolio JSON, the start and the end, and the reference time, which is the
time the account is as of.

## What it reads

Everything comes from the portfolio JSON
([worksite-page.md](worksite-page.md#reading-devagents-portfolio-json)):
each issue's dated event rows, its sessions' machines and, when they are
there, its `time.spans` and the `step` and `revision` of a row. The last
three are devagent's to add (mtibbits/devagent#1343), which is not released.

`time.spans` says when an issue was worked on (`busy`) and when it waited
for the operator (`waiting`). devagent#1343 names the two lists and says
that each span names its machine. The key names below are Gantry's
assumption until a release fixes them:

```json
{"busy": [{"start": "2026-11-10T14:00:00Z", "end": "2026-11-10T15:30:00Z", "host": "laptop"}],
 "waiting": [{"start": "2026-11-10T15:30:00Z", "end": "2026-11-10T16:10:00Z", "host": "laptop"}]}
```

A span with no machine, with no readable start or end, or that ends before
it starts is dropped and counted. A missing list, or a value that is not a
list, counts as one. None of them refuses the document. A list that is
missing, is not a list, or holds nothing that can be read was not read. Its
time is not known, while an empty list says that there was no such time.

Times are devagent's, with the zone it gives them. A time with no zone is
read as UTC. Every time in the result is in UTC.

Nothing is known after the time the actuals were made, which the result
gives in `coverage`. A caller whose reference time is later sees too few
hours, and too many with no issue worked on. The time the actuals were made
is itself a reference time that has neither.

## The week

The stretch runs from its start to just before its end, of any length. One
that ends after the reference time is open: it ends at the reference time,
and an issue that finished at that very time is in it. Rows and spans after
the reference time are ignored; a row that has only a date is ignored when
its UTC date is later.

## Finished issues

An issue is finished when its leaf is done. Its finish day is the strategic
page's ([strategic-page.md](strategic-page.md#attention-per-finished-issue)):
the latest `closed` row, else the latest `mr_merged` row. devagent gives
`closed` as a date alone, which is read as a UTC date. The finish time is
then the first of these:

1. the latest `mr_merged` row on that UTC date;
2. the latest other row on it that has a time;
3. the end of that date, 23:59:59 UTC, marked "day only". It is never later
   than the reference time.

devagent writes merge times in UTC. With no `closed` row, a merge time in
another zone gives the finish day of its own zone.

The finish time alone decides the week, so two weeks in a row hold every
finished issue once.

- An issue on two leaves of a site counts once, at the first.
- One whose leaf is skipped (`[-]`) is returned apart and is in no count.
- A done leaf with no finish day is counted for its site as "finished, day
  not known": one with no `issue:` value, with no actuals, or with neither a
  `closed` nor an `mr_merged` row.
- When none of a site's issues is in the actuals, or the event history of
  any of them was not read, the site gives no issues and no counts, and says
  why, as on the strategic page.
- An issue with no session is kept, unlike on the strategic page.

An issue's start is the earlier of its first row with a time and its first
busy span, and never later than its finish. With neither, its start is not
known: it has a finish and no start, no phases and no parked hours. One that
started before the stretch, or whose end is after it, is marked as cut on
that side; its start and end times are given whole.

An issue's revisions are its `revision_started` rows. devagent writes them
from the second revision on, so an issue that was never revised has 0.

When the document has no actuals to show, the result holds the strategic
page's reason in place of the week, beside its times and `coverage`
([strategic-page.md](strategic-page.md#effort-share-and-attention-per-finished-issue)).

## Phases

Each finished issue has a list of stretches, each in one of the five phases
of the phase row ([worksite-page.md](worksite-page.md#the-phase-row)): plan, implement,
check, merge and wrap up. `gantry/phases.py` holds the table of step names.

- The first stretch begins at the issue's start. A finished step (a
  `step_done` row, and no other) ends the stretch that began at the step
  before it, and gives it its phase. Rows of the same time are taken in
  devagent's order.
- Wrap-up follows the merge, so an issue's end is the later of its finish
  and its last finished step. The stretches run to the end, and the last one
  keeps the last phase.
- A step whose name is not in the table keeps the phase of the stretch
  before it. A first step with such a name is plan.
- From a `parked` row to the next `resumed` one, or to the end, the issue is
  parked and in no phase. The time on each side of a park takes the phase of
  the step that ends it. A step that finishes inside a park does not end the
  park. So when devagent parked an issue, worked on it again and wrote no
  `resumed` row, all that later time is shown as parked.
- When no finished step has a name, the phases are not measured, and the
  parked time still is.

devagent writes `step_done` at a step's first log line in a revision, not at
its last. So when a merge waited after that line, the wait counts as wrap
up.

Phase and parked hours are those inside the stretch of time looked at. They
are time that passed, not time worked: waits and nights are in them.

## Hours

An issue's busy and waiting hours are those of its spans inside the stretch
of time looked at and before the issue's end. Later spans add nothing to
them. On one machine, spans that overlap count once, and an issue's hours
are the sum over its machines. Busy and waiting are apart: a time that is in
both counts in both.

Only a span says on which machine there was time. So an issue is measured on
the machines that its spans name, for busy time when its busy list was read
and for waiting when its waiting list was. A machine that only its sessions
name is listed with no hours. An issue with no span that can be used, two
empty lists included, is still a finished issue, with the same finish, and
its hours are not measured.

A week with a clock change is an hour shorter or longer than 168 hours, and
its hours are counted as they passed.

## Lanes

A lane is one site's work on one machine. There is one for each machine and
site that has a finished issue or busy time in the stretch.

- An issue belongs to the machine with most of its busy time, counted over
  its whole life up to the reference time and not only the stretch. Of
  machines with equal time, the first by name. The result names every
  machine the issue ran on, with its hours.
- An issue whose busy time is not measured belongs to the machine its
  sessions name, when they all name one. Otherwise it is in its site's lane
  named "machine not known".
- A lane's times are those of all the site's issues on that machine,
  finished or not, joined where they overlap. So a lane can hold time of an
  issue that finished in another week, or that is drawn on another machine.
  The lane lists the issues that were worked on in it.
- A lane's hours cover the issues measured there. So they can be 0 beside a
  finished issue whose own hours are not measured.
- Waiting alone makes no lane. In a week in which a machine only waited, it
  has no lane, and its waiting is still in the [week's total](#totals).
- The machines that the actuals name and that have no lane are listed.

A session's machine is `local` when it ran on the build machine, while a
span carries that machine's own name (devagent#1343), and the document does
not say that they are the same. Gantry works it out: when the spans of all
the issues whose sessions are all `local` name one machine, that machine is
the build machine, and `local` is read as its name everywhere in the result.
The strategic page still says `local`. When those spans name no machine, or
two, `local` stays a machine of its own. That happens after a change of the
machine's `host_id`, until the old name is gone from the actuals.

## Totals

- Finished issues are counted per site.
- The week's busy and waiting hours are the sum of its lanes'. To the waiting
  is added that on a machine and site with no lane: an issue can be worked on
  on one machine and wait on another, and one that did not finish can wait all
  week.
- So the week's waiting can be larger than the sum over its finished issues:
  it has the waits of the other issues, and time after an issue's end. It can
  be smaller, because spans that overlap in one lane count once.
- For each machine that has a lane, "no issue worked on" is the part of the
  stretch in which no issue of any site was busy or waiting there. It counts
  spans on issues that no leaf holds too, which are in no lane. Work that
  devagent charges to no issue has no times, so the figure does not say that
  the machine was idle.

## What was not measured

A figure that was not measured is absent and never 0:

- the busy or waiting hours of an issue whose spans give none, and those of a
  lane when no issue in it has them;
- an issue's phase hours, when no finished step has a name, and both its
  phase and its parked hours, when its start is not known;
- the week's hours, when no lane has a figure, or when there is no lane and
  they were measured for no leaf's issue. Waiting with no lane is a figure too;
- a machine's "no issue worked on", when a finished or skipped issue of the
  week belongs there and its hours are not measured.

A finished issue can be measured on one of its machines and not on another.
Its hours are then those that were measured, and the totals can be too low. The
result counts such issues apart from those that are measured nowhere.

With no lane, a week whose hours are 0 is one in which no measured issue was
worked on. An issue with no spans may still have been.

A machine's "no issue worked on" is marked as perhaps too high when an issue
of the week that belongs to another machine ran there too, for hours that
are not measured. Every machine's is marked while an issue of the week whose
hours are not measured is in "machine not known", or ran on `local` and
Gantry could not work out which machine that is.

The mark covers the issues of the week only. These leave a figure too high
with no mark:

- an issue with no spans that did not finish, or that is in no week because
  its history was not read or its finish day is not known;
- an issue measured on another machine that also has a session on `local`,
  while Gantry cannot work out which machine that is;
- a damaged span. Spans are counted as dropped over the whole document, and
  while that count is above 0 any hours can be too low as well;
- a reference time after the time the actuals were made.

## The page

`render_look_back(look, *, zone, stamp, sample_mode)` in
`gantry/views/look_back.py` gives the page as one HTML text, for the output
folder's top level. It works no figure out again. The page's heading is
`Look-back`, and its first line is the [build stamp](worksite-page.md). The
window's title names the week too, as `Look-back, week from <day and time>`
with the start of the page's stretch, so the tabs and bookmarks of several
weeks can be told apart.

`zone` is the zone that the page writes days and times in: a `tzinfo`, or
None for the zone of the machine that runs it. The caller always names it, as
the result's own times are in UTC. The page has:

- **The navigation bar**, first, and under the heading **links to the weeks
  on each side**, as `Week before, from {start}` and
  `Week after, from {start}`, such as `Week before, from Mon 2026-11-09 00:00`.
  The page is drawn with an empty place for each, and the build fills both
  as it writes the page (`nav.place` and `place_weeks`). A week with no page
  has no link, and with neither link the line is left out. `{start}` is the
  day and time the week opens at, as the config names it. The links are not
  printed.
- **The time shown**, as `{start} to {end}`, or
  `{start} to {end}, not over yet` for an open stretch.
- **Its zone**, as `24-hour times, at offset {offset}`. When the clock
  changes in it, `24-hour times, at offset {offset}, then {after} after the clock change`.
  A time that this does not settle carries its own offset, such as
  `Sat 2026-10-31 12:00 -04:00`: one outside the time shown whose offset is
  not that of the nearer end, one inside it whose offset is that of neither
  end, and one in an hour that the clock shows twice.
- **What the actuals cover**, in the strategic page's words
  ([strategic-page.md](strategic-page.md)): the machines, and the time the
  actuals were made, which is left out in sample mode (with the line that
  reads it, below). It ends with
  `; only issues that are leaves of a built site are shown`. The machine that
  Gantry knows to be the build machine is `{name} (the build machine)` there.
  A machine still called `local` is `the build machine` everywhere.
- **A strip of figures**: `issues finished` (`1 issue finished`), hours
  `busy`, hours `waiting for the operator`, and for each machine hours with
  `no issue worked on, {machine}`.
- **A timeline**, with a row for each lane. A screen reader says
  `Timeline of when issues were worked on, with a row for each machine and site`,
  and where there is a table,
  `Timeline of when issues were worked on, with a row for each machine and site; the table of finished issues says the same in words`.
- **The finished issues** as a table, and **what the figures leave out**.

### Figures that are missing

A figure that was not measured is `not measured` in the table. In the strip
it is `busy hours: not measured`,
`hours waiting for the operator: not measured` or
`no issue worked on, {machine}: not measured`. When some sites could not be
counted, the number of finished issues goes on with
`, leaving out {n} sites`; when none could, it is
`issues finished: not known`.

A machine's figure with the mark ` (perhaps too high)` is one that
[What was not measured](#what-was-not-measured) calls perhaps too high. Then a line under the strip says
`"Perhaps too high" means that some hours on that machine are not measured.`

Under the strip there is always:
`Waiting counts every hour from the end of a turn to the reply, nights included; waits under three minutes are left out. Hours in which an issue waited do not count as "no issue worked on". Work with no issue is not seen here, so "no issue worked on" does not mean that the machine was idle.`

When the actuals were made before the end of the time shown, a line says so:
`The actuals were made before the end of the time shown, and nothing later is in these figures. So hours can be too low, and "no issue worked on" too high.`
In sample mode the line is left out, as the time is: that time is when the
sample tool ran, so a page that read it would differ from one sample document
to the next.
That is usual for a week that is not over, by the time between the actuals and
the build. It puts no `(perhaps too high)` on a machine's figure, which is
about that machine's own records.

### The timeline

A row is a lane: a machine and a site. The days are marked at each midnight of
the page's zone, so a day with a clock change is narrower or wider. A week has
6 units to the hour, and the drawing is 1200 wide at any length of time.

Each finished issue is one bar in its machine's row, and links to its leaf on
the worksite page. Bars that would touch are on separate lines of the row. The
legend under the timeline names what a bar is made of:

- a fill and a number for each phase: `1 plan`, `2 implement`, `3 check`,
  `4 merge` and `5 wrap up`. White is `phase not known`. A line stands between
  two pieces. A piece narrower than 12 units, two hours of a week, has no
  number: the bar's title names all its pieces in order, and the table has
  their hours;
- hatching over the bar, for `waiting for the operator`;
- dots, for `parked`;
- a diamond, for `finished`. A hollow one is `finished, day only`: it stands at
  the end of the UTC day that the records gave, so east of UTC it can be in the
  next day's column;
- an open arrowhead at the edge, for `goes on outside the time shown`;
- the thin line at the foot of a row, for `any issue worked on`: whether that
  issue finished or not, and wherever it is drawn.

An issue whose start is not known has only its waits and its finish mark. An
issue that ran on several machines is drawn once, in its main machine's row. So
a row can have the thin line and no bar, and says why:

- `worked on issues that did not finish in this time`;
- `worked on issues not known to have finished in this time`, when the site could not be
  counted or has a finished issue whose day is not known;
- `worked on issues drawn on another machine`;
- `{worked}, and on issues drawn on another machine`, for both.

A row with no thin line says `work times not measured` in its place, when that
is so of the lane or of a finished issue in it. Names are cut to their column; the whole ones show on
pointing at them.

Under the legend a script says
`Point at a bar, or reach it with the Tab key, to see its row of the table at the top or bottom of the window. Escape closes it.`
It then shows a copy of the bar's row in a box over the half of the window
that the bar is not in, and outlines the row in the table. The box closes on
pointing at or reaching anything outside the timeline, and on Escape. With
scripts off the page is whole, without the box.

### The table

`Finished issues, in order of finishing` has a row for each issue, with the
columns `Issue`, `Machine`, `Started`, `Finished`, `Ended`, `Busy, h`,
`Waiting, h`, `Parked, h`, `1 plan, h`, `2 implement, h`, `3 check, h`,
`4 merge, h`, `5 wrap up, h` and `Revisions`. The issue's id links to its leaf
on the worksite page. Under the heading:
`Waiting overlaps the phases, so the columns do not add up. The waiting at the top can be larger than the sum of this column, because it has the waits of issues not in this table and waits after an issue's end. It can be smaller, because waits at the same time on one machine and site count once there. "Day only" means that the records give a date and no time.`

- An issue that is cut has `before the time shown` under its start or
  `after the time shown` under its end.
- An issue that ran on several machines has a line for each:
  `{machine}: busy {busy}, waiting {waiting}`. One whose machine is not known
  has `machine not known`.
- A finish with no time is `{day}, day only`. The day is the UTC date that the
  records gave, in every zone. So is a start or an end that is that finish.

### What the figures leave out

`Left out of these figures` lists what no figure holds, and is absent when
there is nothing:

- `{site}: finished issues not counted: {reason}`
- `{site}: {n} finished, day not known`
- `{n} finished issues without busy or waiting hours, so the totals miss them`
- `{n} finished issues with a machine whose hours are not measured, so the totals can be too low`
- `{n} skipped issues, not counted as finished`
- `machines the actuals name that have no row here: {names}`
- `{n} damaged time records dropped, so busy and waiting hours can be too low and "no issue worked on" too high`

### With little or nothing to show

- With no actuals the page has its heading, the time shown, its zone and the
  one reason, and nothing else.
- A stretch that has only just begun has no length, and in place of its
  timeline `This time has only just begun, so there is no timeline yet.`
- With no lane:
  `No issue finished in this time, and no work on an issue was measured in it.`
  It is true too of a week whose hours were not measured. When a site could not
  be counted, or has a finished issue whose day is not known, it is
  `No issue is known to have finished in this time, and no work on an issue was measured in it.`
- With lanes and no finished issue: `No issue finished in this time.` When a
  site could not be counted, or has a finished issue whose day is not known,
  it is `No issue is known to have finished in this time.`

### Printing

Print the page in landscape, on letter or A4 paper: no page of Gantry's sets
the paper itself, so the browser's Layout choice stays. The time shown, the
figures and the timeline are on the first page, and the table starts on the
next. The timeline is made smaller to fit, so a very busy week prints with
small text, about 5 points at thirty issues that all overlap. The printed page
is always light.

## The pages a build writes

When the installation config has a [`[look_back]` table](config.md), a full
`gantry build` writes a look-back page for the week in progress and for each
of the `weeks` weeks before it: five pages by default (#300). With no table
it writes none, and every other page is the same byte for byte. A `--site`
build writes none.

- **Which weeks.** A week starts at `week_start`, a local day and time such
  as `"friday 09:00"`. The weeks count back from the reference time: the
  time of the build, or, when the config sets `as_of`, the local midnight
  that ends that day. The week in progress is the week whose start is before
  the reference time, never at it, so no page covers no time. Its page ends
  at the reference time and says `not over yet`. When `as_of` is the last
  day of a week, that week is the week in progress and is already over.
- **The zone.** Local time is the build machine's, as for `as_of`. In sample
  mode it is UTC, so every machine writes the same sample pages. A week
  across a clock change is 167 or 169 hours long, and still starts and ends
  at the configured day and time. When the configured time is one that the
  clock skips on that day, the week starts within the hour of it: the file
  name and the links between weeks give the configured time, and the page's
  own heading gives the instant, so the two can differ on that one week.
- **The name.** A page is `look-back-week-<start>.html` in the output
  folder's top level. `<start>` is the local day and time the week opens at,
  as the config names it: `look-back-week-20261116T0000.html` for the week
  from Monday 2026-11-16 at 00:00. The name is the same from build to build,
  so a bookmark keeps working while the page is written.
- **The links.** Each page links the week before it and the week after it,
  when that week has a page. A gap is not bridged: when the week between two
  others has no page, neither links the other. The index's list of views
  ends with `Look-back, week from {start}`, to the newest finished week that
  has a page. The [navigation bar](worksite-page.md#the-navigation-bar) ends
  with `Look-back`, to the newest finished week that was drawn. The
  [strategic page](strategic-page.md#agent-time-operator-time-and-tokens-per-finished-issue-week-by-week)
  links each week's row, or the newest finished week once.
- **A row of the strategic page and a look-back page can differ.** The
  strategic page places an issue in a week by the date it finished, and
  leaves out an issue with no session on a machine the actuals cover. The
  look-back page places an issue by the time it finished, in the build
  machine's zone, and keeps an issue with no session. So an issue that
  finished near midnight, or one with no session, can be on one and not on
  the other. The links give no count for that reason.
- **With no actuals** the pages are still written, each with the reason in
  place of its figures.
- **Older pages.** `gantry build` deletes nothing, so the page of an older
  week from an earlier build stays in the output folder. No page links it.
  `gantry refresh` builds each generation in a new folder, so such pages are
  not there.
- **When a week fails.** A week that cannot be drawn or written is reported
  on stderr, and the build exits 1, as for the week view:
  `gantry: error: cannot render look-back-week-<start>.html: <type>: <message>`
  (or `gantry: error: cannot render look-back-week-<start>.html: <type>`
  when there is no message), or
  `gantry: error: cannot write look-back-week-<start>.html: <reason>`. The
  other weeks are written, and no page's own links lead to the missing one.
  The bar can still name it: its link is fixed before the first page is
  written, so after the newest finished week fails to be written the bar
  opens the page an earlier build left, or none; the index names the next
  older week.
- **When the weeks cannot be worked out.** With `as_of` at the edge of the
  calendar, or on Windows with a day that the machine's own zone does not
  cover (before about 1970 or after about 3001), stderr has one line,
  `gantry: error: cannot work out the look-back weeks: <type>: <message>`.
  No look-back page is written, every other view is, and the build exits 1.
