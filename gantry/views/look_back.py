"""The look-back page (#299): one stretch of past time, as gantry/look_back.py worked it out.

render_look_back writes a heading, a strip of figures, a timeline with a row per lane, the same issues
as a table, and what the figures leave out. It works no figure out again: it words, places and links
what the LookBack holds. A figure that is None is written as not measured, never as 0 or as nothing.

It reads no clock and no file but its template and script. The caller passes the zone that days and
times are written in; times are placed by the UTC time that passed. Record text reaches the page only
through esc, fill and embed_json, and no class, id or number comes from it.
docs/look-back.md states the page and its words, which WORDS lists.

A full build writes one page for each of the last weeks (#300). week_file names a week's page,
place_weeks fills the page's links to the weeks on each side, and index_link is the index's link.
"""

from dataclasses import dataclass, fields, is_dataclass, replace
from datetime import datetime, time, timedelta, timezone

from gantry import render
from gantry.links import leaf_href
from gantry.look_back import LOCAL
from gantry.phases import PHASE_NAMES
from gantry.render import Markup, embed_json, esc, fill, hours_text, hundredths, num
from gantry.views import nav
from gantry.views.leafbox import ELLIPSIS
from gantry.views.strategic import DATA_TIME, STATE_REASONS, coverage_line
from gantry.views.week import WEEKDAY_NAMES
from gantry.views.worksite import _count_line, _script, _text

TITLE = "Look-back"
# The links to the pages of the weeks on each side (#300), under the heading; {start} is the local time
# that week opens at, as the config names it.
WEEK_BEFORE = "Week before, from {start}"
WEEK_AFTER = "Week after, from {start}"
WEEKS_JOIN = " \u00b7 "
# The index's link to the newest finished week, in its list of views.
INDEX_LINK = "Look-back, week from {start}"
# The one empty place a page holds for those links: place_weeks fills or removes it as the build writes
# the page, because a page is drawn before the build knows which weeks get a page.
WEEKS_SLOT = '<p class="label" id="weeks"></p>'
RANGE = "{start} to {end}"
RANGE_OPEN = RANGE + ", not over yet"
ZONE = "24-hour times, at offset {offset}"
ZONE_CHANGE = "24-hour times, at offset {offset}, then {after} after the clock change"
DAY_ONLY = "{day}, day only"
NOT_MEASURED = "not measured"
NO_MACHINE = "machine not known"
SCOPE = "; only issues that are leaves of a built site are shown"
BUILD_MACHINE = "the build machine"
BUILD_MACHINE_NAMED = "{name} (the build machine)"

# The strip. A figure is set apart from its words: (its words, and the text when it is not measured).
FINISHED = "issues finished"
FINISHED_ONE = "issue finished"
FINISHED_NONE = "issues finished: not known"
LEFT_OUT = ", leaving out {n} sites"
LEFT_OUT_ONE = ", leaving out 1 site"
BUSY = "busy"
BUSY_NONE = "busy hours: not measured"
WAITING = "waiting for the operator"
WAITING_NONE = "hours waiting for the operator: not measured"
NO_ISSUE = "no issue worked on, {machine}"
NO_ISSUE_NONE = "no issue worked on, {machine}: not measured"
HIGH = " (perhaps too high)"
WAITING_NOTE = ("Waiting counts every hour from the end of a turn to the reply, nights included; waits under three "
                "minutes are left out. Hours in which an issue waited do not count as \"no issue worked on\". Work with "
                "no issue is not seen here, so \"no issue worked on\" does not mean that the machine was idle.")
MADE_NOTE = ("The actuals were made before the end of the time shown, and nothing later is in these figures. So hours "
             "can be too low, and \"no issue worked on\" too high.")
HIGH_NOTE = '"Perhaps too high" means that some hours on that machine are not measured.'

# The timeline. A row with no bar says what was worked on there, by whether any of it is drawn elsewhere.
TIMELINE = "Timeline of when issues were worked on, with a row for each machine and site"
TIMELINE_TABLE = TIMELINE + "; the table of finished issues says the same in words"
UNFINISHED = "worked on issues that did not finish in this time"
UNKNOWN = "worked on issues not known to have finished in this time"
ELSEWHERE = "worked on issues drawn on another machine"
AND_ELSEWHERE = "{worked}, and on issues drawn on another machine"
NO_WORK_TIMES = "work times not measured"
KEY_NO_PHASE = "phase not known"
KEY_PARKED = "parked"
KEY_FINISHED = "finished"
KEY_DAY_ONLY = "finished, day only"
KEY_CUT = "goes on outside the time shown"
KEY_WORK = "any issue worked on"
HINT = ("Point at a bar, or reach it with the Tab key, to see its row of the table at the top or bottom of the "
        "window. Escape closes it.")

# In place of the timeline, the table or both.
NO_LENGTH = "This time has only just begun, so there is no timeline yet."
NO_LANE = "No issue finished in this time, and no work on an issue was measured in it."
NO_LANE_KNOWN = "No issue is known to have finished in this time, and no work on an issue was measured in it."
NO_FINISHED = "No issue finished in this time."
NO_FINISHED_KNOWN = "No issue is known to have finished in this time."

TABLE_HEADING = "Finished issues, in order of finishing"
TABLE_NOTE = ("Waiting overlaps the phases, so the columns do not add up. The waiting at the top can be larger than "
              "the sum of this column, because it has the waits of issues not in this table and waits after an issue's "
              "end. It can be smaller, because waits at the same time on one machine and site count once there. "
              "\"Day only\" means that the records give a date and no time.")
PHASE = "{n} {name}"
HEADS = ("Issue", "Machine", "Started", "Finished", "Ended")
HOUR_HEADS = tuple(f"{name}, h" for name in ("Busy", "Waiting", "Parked", *(
    PHASE.format(n=n, name=name) for n, name in enumerate(PHASE_NAMES, 1))))
REVISIONS = "Revisions"
CUT_START = "before the time shown"
CUT_END = "after the time shown"
ON_MACHINE = "{machine}: busy {busy}, waiting {waiting}"

OUT_HEADING = "Left out of these figures"
OUT_SITE = "{site}: finished issues not counted: {reason}"
OUT_DAY = "{site}: {n} finished, day not known"
OUT_HOURS = "{n} finished issues without busy or waiting hours, so the totals miss them"
OUT_HOURS_ONE = "1 finished issue without busy or waiting hours, so the totals miss it"
OUT_PARTLY = "{n} finished issues with a machine whose hours are not measured, so the totals can be too low"
OUT_PARTLY_ONE = "1 finished issue with a machine whose hours are not measured, so the totals can be too low"
OUT_SKIPPED = "{n} skipped issues, not counted as finished"
OUT_SKIPPED_ONE = "1 skipped issue, not counted as finished"
OUT_MACHINES = "machines the actuals name that have no row here: {names}"
OUT_DAMAGED = ("{n} damaged time records dropped, so busy and waiting hours can be too low and \"no issue worked on\" "
               "too high")
OUT_DAMAGED_ONE = OUT_DAMAGED.replace("{n} damaged time records", "1 damaged time record")

# Every text of the page's own but PHASE's pattern and the singular forms, as docs/look-back.md gives it.
WORDS = (TITLE, WEEK_BEFORE, WEEK_AFTER, RANGE, RANGE_OPEN, ZONE, ZONE_CHANGE, DAY_ONLY, NOT_MEASURED, NO_MACHINE, SCOPE, BUILD_MACHINE,
         BUILD_MACHINE_NAMED, FINISHED, FINISHED_NONE, LEFT_OUT, BUSY, BUSY_NONE, WAITING, WAITING_NONE, NO_ISSUE,
         NO_ISSUE_NONE, HIGH, WAITING_NOTE, MADE_NOTE, HIGH_NOTE, TIMELINE, TIMELINE_TABLE, UNFINISHED, UNKNOWN,
         ELSEWHERE, AND_ELSEWHERE, NO_WORK_TIMES, KEY_NO_PHASE, KEY_PARKED, KEY_FINISHED, KEY_DAY_ONLY, KEY_CUT,
         KEY_WORK, HINT, NO_LENGTH, NO_LANE, NO_LANE_KNOWN, NO_FINISHED, NO_FINISHED_KNOWN,
         TABLE_HEADING, TABLE_NOTE, *HEADS, *HOUR_HEADS, REVISIONS, CUT_START, CUT_END, ON_MACHINE, OUT_HEADING,
         OUT_SITE, OUT_DAY, OUT_HOURS, OUT_PARTLY, OUT_SKIPPED, OUT_MACHINES, OUT_DAMAGED)

# The drawing's geometry in its own units, a CSS pixel each on screen: a week has 6 to the hour. The names
# are left of LEFT, and time runs from LEFT to RIGHT.
WIDTH, LEFT, RIGHT = 1200, 180, 1188
# The widest character of the sheet's 11px monospace stack. Nothing can be measured here, so labels are
# placed by it; one outside ASCII is taken to be twice as wide.
CELL = 6.7
NAME_CELLS, LABEL_CELLS = 24, 16
DAYS_HEIGHT = 22  # the days' labels, above the lanes
LANE_PAD, LINE_HEIGHT, BAR_HEIGHT, WORK_HEIGHT = 5, 17, 12, 13
MARK = 5  # half a finish mark's width
CUT_INSIDE, CUT_OUTSIDE = 5, 2  # how far a cut mark reaches into the time shown and out of it
LABEL_GAP = 4  # between a bar and its label
APART = 8  # between two bars, labels included, on one line
NUMBER_ROOM, NUMBER_HALF = 12, 3  # the narrowest piece that holds its phase's number, and half a number


# How far before or after a time the clock can show it again: zones change by an hour, and one by half of it.
CLOCK_CHANGES = tuple(timedelta(minutes=n) for n in (-60, -30, 30, 60))


def _offset(when) -> str:
    """A zoned time's UTC offset, as `-05:00`."""
    return when.isoformat(timespec="minutes")[len("2026-11-09T00:00"):]


def _day_text(day) -> str:
    return f"{WEEKDAY_NAMES[day.weekday()][:3]} {day:%Y-%m-%d}"


def _day_time(local) -> str:
    return f"{_day_text(local)} {local:%H:%M}"


def _hours(hours) -> str:
    return NOT_MEASURED if hours is None else hundredths(hours)


def _figure(hours) -> str:
    return NOT_MEASURED if hours is None else hours_text(hours)


def _machine(name) -> str:
    return NO_MACHINE if name is None else BUILD_MACHINE if name == LOCAL else name


class _Page:
    """A LookBack and the zone its days and times are written in."""

    def __init__(self, look, zone):
        self.look, self.week, self.zone = look, look.week, zone

    def local(self, when) -> datetime:
        return when.astimezone(self.zone)

    def when(self, when) -> str:
        """A time in the page's zone. It carries its offset when a reader could not tell it from what the
        page states: outside the stretch, when it is not the one at the nearer end; inside, when it is at
        neither end; and in an hour that the clock shows twice."""
        local, look = self.local(when), self.look
        ends = [look.start] if when < look.start else [look.end] if when > look.end else [look.start, look.end]
        stated = _offset(local) in {_offset(self.local(end)) for end in ends}
        again = any(self.local(when + near).replace(tzinfo=None) == local.replace(tzinfo=None) for near in CLOCK_CHANGES)
        text = _day_time(local)
        return text if stated and not again else f"{text} {_offset(local)}"

    def moment(self, issue, when) -> str:
        """An issue's start, finish or end. A finish that is only a date is written as the records give
        it, by its UTC date, wherever it stands: no record says a time."""
        if issue.day_only and when == issue.finish:
            return DAY_ONLY.format(day=_day_text(when))
        return self.when(when)

    def x(self, when) -> float:
        return LEFT + (RIGHT - LEFT) * ((when - self.look.start) / (self.look.end - self.look.start))

    def midnights(self) -> list:
        """(day, UTC time) of each midnight of the page's zone inside the stretch."""
        out, day = [], self.local(self.look.start).date()
        while True:
            day += timedelta(days=1)
            when = datetime.combine(day, time(), tzinfo=self.zone).astimezone(timezone.utc)
            if when >= self.look.end:
                return out
            if when > self.look.start:
                out.append((day, when))


def _cells(text) -> int:
    """How many characters wide `text` is taken to be."""
    return sum(1 if c.isascii() else 2 for c in text)


def _cut(text, cells) -> str:
    """`text` in at most this many cells."""
    if _cells(text) <= cells:
        return text
    while _cells(text + ELLIPSIS) > cells:
        text = text[:-1]
    return text.rstrip() + ELLIPSIS


def _p(ident, text) -> str:
    return f'<p class="label" id="{ident}">{esc(text)}</p>'


def _heading(page) -> str:
    look = page.look
    start, end = page.when(look.start), page.when(look.end)
    first, last = (_offset(page.local(when)) for when in (look.start, look.end))
    return (f'<p id="range">{esc((RANGE_OPEN if look.open else RANGE).format(start=start, end=end))}</p>'
            + _p("zone", (ZONE if first == last else ZONE_CHANGE).format(offset=first, after=last)))


def _coverage(look) -> str:
    def named(host):
        known = look.build_machine is not None and host == look.build_machine
        return BUILD_MACHINE_NAMED.format(name=host) if known else _machine(host)
    return coverage_line([named(host) for host in look.coverage.hosts], look.coverage.generated_at, SCOPE)


def _strip(look) -> str:
    """The figures of the whole stretch, and what waiting and the figures' marks mean, with a note when
    the actuals were made before the stretch's end."""
    week, made = look.week, look.coverage.generated_at
    uncounted = sum(site.finished is None for site in week.sites)
    n = None if week.sites and uncounted == len(week.sites) else len(week.issues)

    def item(figure, words, none):
        return f"<li>{esc(none)}</li>" if figure is None else f"<li><b>{esc(figure)}</b> {esc(words)}</li>"

    def hours(figure, words, none):
        return item(None if figure is None else hours_text(figure), words, none)

    lines = [item(n, (FINISHED_ONE if n == 1 else FINISHED)
                  + (_count_line(uncounted, LEFT_OUT, LEFT_OUT_ONE) if uncounted else ""), FINISHED_NONE),
             hours(week.busy_h, BUSY, BUSY_NONE), hours(week.waiting_h, WAITING, WAITING_NONE)]
    for m in week.machines:
        name = _machine(m.name)
        lines.append(hours(m.no_issue_h, NO_ISSUE.format(machine=name) + (HIGH if m.may_be_high else ""),
                           NO_ISSUE_NONE.format(machine=name)))
    marked = any(m.may_be_high and m.no_issue_h is not None for m in week.machines)
    return (f'<ul id="strip">{"".join(lines)}</ul>' + _p("waiting-note", WAITING_NOTE)
            + (_p("made-note", MADE_NOTE) if made is not None and made < look.end else "")
            + (_p("high-note", HIGH_NOTE) if marked else ""))


@dataclass(frozen=True)
class _Drawing:
    """Where an issue's bar goes, in the drawing's units from its left edge."""

    pieces: list  # (left, right, phase, parked), touching ones of one phase joined
    waits: list  # (left, right)
    finish: float
    label: str
    side: str  # "right" or "left" of the bar, or "on" it
    label_left: float
    label_right: float
    left: float  # of the bar and its label together
    right: float


def _drawing(page, issue) -> _Drawing:
    joined = []
    for part in issue.stretches:
        if joined and joined[-1][2:] == [part.phase, part.parked]:
            joined[-1][1] = part.end
        else:
            joined.append([part.start, part.end, part.phase, part.parked])
    pieces = [(page.x(start), page.x(end), phase, parked) for start, end, phase, parked in joined]
    waits = [(page.x(start), page.x(end)) for machine in issue.machines for start, end in machine.waiting]
    finish = page.x(issue.finish)
    edges = [finish - MARK, finish + MARK, *(x for part in [*pieces, *waits] for x in part[:2])]
    left, right = min(edges), max(edges)
    label = _cut(issue.issue, LABEL_CELLS)
    width = _cells(label) * CELL
    if right + LABEL_GAP + width <= RIGHT:
        side, start = "right", right + LABEL_GAP
    elif left - LABEL_GAP - width >= LEFT:
        side, start = "left", left - LABEL_GAP - width
    else:
        side, start = "on", left + 12
        if start - LABEL_GAP < finish + MARK and finish - MARK < start + width + LABEL_GAP:
            start = finish + MARK + LABEL_GAP
    return _Drawing(pieces, waits, finish, label, side, start, start + width,
                    min(left, start), max(right, start + width))


def _pack(boxes) -> list:
    """The line of each (left, right) box: from the left, the first line with room. Boxes that start at
    the same place keep their order."""
    ends, out = [], [0] * len(boxes)
    for n in sorted(range(len(boxes)), key=lambda n: boxes[n][0]):
        left, right = boxes[n]
        line = next((k for k, end in enumerate(ends) if left - end >= APART), len(ends))
        ends[line:line + 1] = [right]
        out[n] = line
    return out


def _numbers(issue, drawing) -> list:
    """(x, phase) of each phase number that has room: in the middle of its piece, clear of the finish
    mark, the cut marks and a label on the bar."""
    taken = [(drawing.finish - MARK - 2, drawing.finish + MARK + 2)]
    taken += [(LEFT - CUT_OUTSIDE, LEFT + CUT_INSIDE)] if issue.cut_start else []
    taken += [(RIGHT - CUT_INSIDE, RIGHT + CUT_OUTSIDE)] if issue.cut_end else []
    taken += [(drawing.label_left, drawing.label_right)] if drawing.side == "on" else []
    out = []
    for left, right, phase, _ in drawing.pieces:
        x = (left + right) / 2
        if phase is not None and right - left >= NUMBER_ROOM and all(
                x + NUMBER_HALF <= low or x - NUMBER_HALF >= high for low, high in taken):
            out.append((x, phase))
    return out


def _rect(cls, left, right, y, height=BAR_HEIGHT) -> str:
    return f'<rect class="{cls}" x="{num(left)}" y="{num(y)}" width="{num(max(right - left, 1))}" height="{height}"/>'


def _diamond(cls, x, y) -> str:
    """A finish mark in the middle of a bar whose top is `y`."""
    middle = y + BAR_HEIGHT / 2
    return (f'<path class="{cls}" d="M{num(x)},{num(middle - MARK - 1)}L{num(x + MARK)},{num(middle)}'
            f'L{num(x)},{num(middle + MARK + 1)}L{num(x - MARK)},{num(middle)}Z"/>')


def _chevron(x, inward, y) -> str:
    """A cut mark at `x`, open to the side of the bar: `inward` is 1 at its start and -1 at its end."""
    arm, tip = num(x + inward * CUT_INSIDE), num(x - inward * CUT_OUTSIDE)
    return f'<path class="cut" d="M{arm},{num(y - 1)}L{tip},{num(y + BAR_HEIGHT / 2)}L{arm},{num(y + BAR_HEIGHT + 1)}"/>'


def _phase_class(phase, parked) -> str:
    return "parked" if parked else f"p{0 if phase is None else phase + 1}"


def _piece(phase, parked) -> str:
    """A piece of a bar in the legend's words."""
    return (KEY_PARKED if parked else KEY_NO_PHASE if phase is None
            else PHASE.format(n=phase + 1, name=PHASE_NAMES[phase]))


def _number(x, y, phase) -> str:
    return _text("ph", x, y + 9.5, phase + 1, "middle")


def _bar(n, issue, drawing, y) -> str:
    out = [_rect("hit", drawing.left, drawing.right, y - 1, BAR_HEIGHT + 2)]
    out += [_rect(_phase_class(phase, parked), left, right, y) for left, right, phase, parked in drawing.pieces]
    if drawing.pieces:
        out.append(_rect("frame", drawing.pieces[0][0], drawing.pieces[-1][1], y))
    edges = "".join(f"M{num(left)},{num(y)}v{BAR_HEIGHT}" for left, *_ in drawing.pieces[1:])
    out += [f'<path class="part" d="{edges}"/>'] if edges else []
    out += [_rect("wait", left, right, y) for left, right in drawing.waits]
    out += [_number(x, y, phase) for x, phase in _numbers(issue, drawing)]
    out += [_chevron(LEFT, 1, y)] if issue.cut_start else []
    out += [_chevron(RIGHT, -1, y)] if issue.cut_end else []
    out.append(_diamond("finday" if issue.day_only else "fin", drawing.finish, y))
    # A label left of its bar ends there however wide its font turns out to be.
    x, anchor = (drawing.label_right, "end") if drawing.side == "left" else (drawing.label_left, "start")
    out.append(_text("num on" if drawing.side == "on" else "num", x, y + 10, drawing.label, anchor))
    # A narrow piece has no number, so the title says every one, in order.
    pieces = ", ".join(_piece(phase, parked) for _, _, phase, parked in drawing.pieces)
    title = f"{issue.issue}, {issue.site}: {issue.title}" + (f" ({pieces})" if pieces else "")
    return f'<a class="bar" href="{_href(issue)}" data-item="{n}"><title>{esc(title)}</title>{"".join(out)}</a>'


def _unsure(site) -> bool:
    """Whether an issue of a SiteWeek's site may have finished that the week does not hold."""
    return site.reason is not None or bool(site.day_not_known)


def _no_bar(week, lane) -> str:
    """What a lane with no finished issue of its own was worked on."""
    finished = {issue.issue for issue in week.issues if issue.site == lane.site}
    if finished.issuperset(lane.worked):
        return ELSEWHERE
    unsure = any(_unsure(site) for site in week.sites if site.site == lane.site)
    worked = UNKNOWN if unsure else UNFINISHED
    return worked if finished.isdisjoint(lane.worked) else AND_ELSEWHERE.format(worked=worked)


def _lane(page, lane, places, top) -> tuple:
    """A lane's markup from `top` down, and its bottom. `places` is {(site, issue id): (its place in the
    week, the issue)}."""
    issues = [places[lane.site, issue] for issue in lane.issues]
    drawings = [_drawing(page, issue) for _, issue in issues]
    lines = _pack([(drawing.left, drawing.right) for drawing in drawings])
    first = top + LANE_PAD
    out = [_bar(n, issue, drawing, first + line * LINE_HEIGHT)
           for (n, issue), drawing, line in zip(issues, drawings, lines, strict=True)]

    def note(text, y):
        out.append(_text("note", LEFT + LABEL_GAP, y, text))

    if not issues:
        note(_no_bar(page.week, lane), first + 10)
    work = first + LINE_HEIGHT * (max(lines, default=0) + 1)
    if lane.busy:
        path = "".join(f"M{num(page.x(start))},{work + 4}h{num(max(page.x(end) - page.x(start), 1))}"
                       for start, end in lane.busy)
        out.append(f'<path class="work" d="{path}"/>')
    elif lane.busy_h is None or any(issue.busy_h is None for _, issue in issues):
        note(NO_WORK_TIMES, work + 9)
    bottom = work + WORK_HEIGHT
    machine = _machine(lane.machine)
    return (f'<g class="lane"><title>{esc(f"{machine}, {lane.site}")}</title>'
            f'<line class="sep" x1="0" y1="{bottom}" x2="{WIDTH}" y2="{bottom}"/>'
            + _text("machine", 4, top + 16, _cut(machine, NAME_CELLS))
            + _text("site", 4, top + 30, _cut(lane.site, NAME_CELLS)) + "".join(out) + "</g>", bottom)


def _axis(page, bottom) -> str:
    """The days: a line at each midnight, and each day's date where it fits."""
    midnights = [(day, page.x(when)) for day, when in page.midnights()]
    out = [f'<line class="edge" x1="{x}" y1="0" x2="{x}" y2="{bottom}"/>' for x in (LEFT, RIGHT)]
    out += [f'<line class="day" x1="{num(x)}" y1="4" x2="{num(x)}" y2="{bottom}"/>' for _, x in midnights]
    # The first day may be cut short: its date stays inside it.
    room = midnights[0][1] if midnights else RIGHT
    taken = 0
    for day, x in [(page.local(page.look.start).date(), LEFT), *midnights]:
        text = _day_text(day)
        end = x + LABEL_GAP + _cells(text) * CELL
        if x >= taken and end <= room:
            out.append(_text("date", x + LABEL_GAP, 14, text))
            taken = end
        room = RIGHT
    return "".join(out)


# What the sheet fills waits and parked time with. The slanted lines meet at each tile's edge.
PATTERNS = ('<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse">'
            '<path class="hatch" d="M-1,1L1,-1M0,6L6,0M5,7L7,5"/></pattern>'
            '<pattern id="dots" width="5" height="5" patternUnits="userSpaceOnUse">'
            '<circle class="dot" cx="2.5" cy="2.5" r="1"/></pattern></defs>')


def _timeline(page) -> str:
    week = page.week
    places = {(issue.site, issue.issue): (n, issue) for n, issue in enumerate(week.issues)}
    lanes, bottom = [], DAYS_HEIGHT
    for lane in week.lanes:
        markup, bottom = _lane(page, lane, places, bottom)
        lanes.append(markup)
    height = bottom + 4
    return (f'<section id="time"><div class="plate"><svg id="timeline" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" '
            f'height="{height}" role="group" aria-label="{esc(TIMELINE_TABLE if week.issues else TIMELINE)}" '
            f'data-control="bar" data-control-items="">{PATTERNS}{_axis(page, bottom)}{"".join(lanes)}</svg></div>'
            f'{_legend()}{_DETAIL if week.issues else ""}</section>')


# Where the script shows a bar's row. Both are hidden until it runs.
_DETAIL = (f'<p class="label gone" id="hint">{esc(HINT)}</p><div class="gone" id="detail" aria-live="polite">'
           '<table><thead></thead><tbody></tbody></table></div>')


def _legend() -> str:
    def key(text, *shapes, width=22):
        return (f'<li><svg class="sw" width="{width}" height="14" viewBox="0 0 {width} 14" aria-hidden="true">'
                f'{"".join(shapes)}</svg>{esc(text)}</li>')

    frame = _rect("frame", 0, 22, 1)
    keys = [key(PHASE.format(n=n + 1, name=name), _rect(_phase_class(n, False), 0, 22, 1), frame)
            for n, name in enumerate(PHASE_NAMES)]
    keys += [key(KEY_NO_PHASE, _rect(_phase_class(None, False), 0, 22, 1), frame),
             key(WAITING, frame, _rect("wait", 0, 22, 1)),
             key(KEY_PARKED, _rect(_phase_class(None, True), 0, 22, 1), frame),
             key(KEY_FINISHED, _diamond("fin", 7, 1), width=14),
             key(KEY_DAY_ONLY, _diamond("finday", 7, 1), width=14),
             key(KEY_CUT, _chevron(3, 1, 1), width=10),
             key(KEY_WORK, '<path class="work" d="M0,7h22"/>')]
    return f'<ul id="legend">{"".join(keys)}</ul>'


def _cell(*lines, cls=None) -> str:
    """A table cell: its first line, and any others under it. `cls` is n for a number, t for a time."""
    first, *more = lines
    return (("<td>" if cls is None else f'<td class="{cls}">')
            + f"<div>{first if isinstance(first, Markup) else esc(first)}</div>"
            + "".join(f'<div class="more">{esc(line)}</div>' for line in more) + "</td>")


def _href(issue) -> str:
    return esc(leaf_href(issue.site, issue.key, from_top=True))


def _row(page, n, issue) -> str:
    machines = [ON_MACHINE.format(machine=_machine(m.name), busy=_figure(m.busy_h), waiting=_figure(m.waiting_h))
                for m in issue.machines] if [m.name for m in issue.machines] not in ([], [issue.machine]) else []
    phases = (None,) * len(PHASE_NAMES) if issue.phase_h is None else issue.phase_h
    cells = [_cell(Markup(f'<a href="{_href(issue)}">{esc(issue.issue)}</a>'), issue.site, issue.title),
             _cell(_machine(issue.machine), *machines),
             _cell(NOT_MEASURED if issue.start is None else page.moment(issue, issue.start),
                   *([CUT_START] if issue.cut_start else []), cls="t"),
             _cell(page.moment(issue, issue.finish), cls="t"),
             _cell(page.moment(issue, issue.end), *([CUT_END] if issue.cut_end else []), cls="t")]
    cells += [_cell(_hours(hours), cls="n")
              for hours in (issue.busy_h, issue.waiting_h, issue.parked_h, *phases)]
    return f'<tr data-item="{n}">{"".join(cells)}{_cell(str(issue.revisions), cls="n")}</tr>'


def _table(page) -> str:
    """The finished issues as a table: the timeline's text version."""
    week = page.week
    if not week.issues:
        return f'<p id="none-finished">{esc(NO_FINISHED_KNOWN if any(map(_unsure, week.sites)) else NO_FINISHED)}</p>'
    heads = ("".join(f"<th>{esc(head)}</th>" for head in HEADS)
             + "".join(f'<th class="n">{esc(head)}</th>' for head in (*HOUR_HEADS, REVISIONS)))
    rows = "".join(_row(page, n, issue) for n, issue in enumerate(week.issues))
    return (f'<section id="finished"><h2>{esc(TABLE_HEADING)}</h2>{_p("table-note", TABLE_NOTE)}'
            f'<table id="issues"><thead><tr>{heads}</tr></thead><tbody>{rows}</tbody></table></section>')


def _left_out(week) -> str:
    """What no figure above holds, each with its count or its reason; nothing when that is nothing."""
    lines = []
    for site in week.sites:
        if site.reason is not None:
            lines.append(OUT_SITE.format(site=site.site, reason=STATE_REASONS[site.reason]))
        elif site.day_not_known:
            lines.append(OUT_DAY.format(site=site.site, n=site.day_not_known))
    if week.unmeasured:
        lines.append(_count_line(week.unmeasured, OUT_HOURS, OUT_HOURS_ONE))
    if week.partly:
        lines.append(_count_line(week.partly, OUT_PARTLY, OUT_PARTLY_ONE))
    if week.skipped:
        lines.append(_count_line(len(week.skipped), OUT_SKIPPED, OUT_SKIPPED_ONE))
    if week.without_lane:
        lines.append(OUT_MACHINES.format(names=", ".join(map(_machine, week.without_lane))))
    if week.dropped_spans:
        lines.append(_count_line(week.dropped_spans, OUT_DAMAGED, OUT_DAMAGED_ONE))
    if not lines:
        return ""
    return (f'<section id="left-out"><h2>{esc(OUT_HEADING)}</h2>'
            f'<ul>{"".join(f"<li>{esc(line)}</li>" for line in lines)}</ul></section>')


def _body(page) -> str:
    look, week = page.look, page.week
    if week is None:
        return _heading(page) + f'<p id="reason">{esc(look.reason)}</p>'
    out = [_heading(page), _p("coverage", _coverage(look)), _strip(look)]
    if look.start == look.end:
        out.append(f'<p id="time">{esc(NO_LENGTH)}</p>')
        out.append(_table(page) if week.issues else "")
    elif not week.lanes:
        out.append(f'<p id="nothing">{esc(NO_LANE_KNOWN if any(map(_unsure, week.sites)) else NO_LANE)}</p>')
    else:
        out += [_timeline(page), _table(page)]
    return "".join(out) + _left_out(week)


def _plain(value):
    """`value` as dicts and lists, with each time as JSON writes it here: UTC, whole seconds."""
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).strftime(DATA_TIME)
    if is_dataclass(value):
        return {field.name: _plain(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, dict):
        return {key: _plain(one) for key, one in value.items()}
    return [_plain(one) for one in value] if isinstance(value, (list, tuple)) else value


def _data(look) -> dict:
    """The LookBack as data. It names no host and no time beside a reason, as the page names none."""
    out = _plain(look)
    if look.reason is not None:
        out["coverage"] = {"hosts": [], "generated_at": None}
    return out


def render_look_back(look, *, zone, stamp, sample_mode) -> str:
    """The page of a LookBack, for the output folder's top level, as one HTML text.

    `zone` is the zone that days and times are written in, a tzinfo, or None for the zone of the machine
    that runs this. `stamp` is the build's, or an empty text. In `sample_mode` the stamp links home (#90).
    The time that the actuals were made is then left out, and so is the note that reads it: that time is
    when the sample tool ran, and a page that read it would change from one sample document to the next.
    The page holds two empty slots, which the build fills as it writes the page: nav.SLOT for the
    navigation bar and WEEKS_SLOT for the links to other weeks (place_weeks)."""
    if sample_mode:
        look = replace(look, coverage=replace(look.coverage, generated_at=None))
    page = _Page(look, zone)
    # The window's title names the week, so tabs, bookmarks and history entries of several weeks differ.
    return fill(render.asset("templates/look_back.html"), NAV_CSS=nav.css(), TITLE=TITLE,
                PAGE_TITLE=INDEX_LINK.format(start=_day_time(page.local(look.start))),
                STAMP=render.stamp_html(stamp, sample=sample_mode, from_top=True),
                BODY=Markup(_body(page)),
                DATA=embed_json({"stamp": stamp, "look": _data(look)}),
                PAGE_JS=_script("static/look_back.js"))


# --- the pages of several weeks (#300) ------------------------------------------------------------


def week_file(opens) -> str:
    """The file of the look-back page of the week that opens at this local time. The name holds the time
    as the config gives it, so it stays the same from build to build and a bookmark keeps working."""
    return f"{nav.LOOK_BACK_PREFIX}{opens:%Y%m%dT%H%M}.html"


def _week_link(words, week) -> str:
    return f'<a href="{esc(week_file(week.opens))}">{esc(words.format(start=_day_time(week.opens)))}</a>'


def index_link(week) -> tuple:
    """The (label, href) of the index's link to this week's page."""
    return INDEX_LINK.format(start=_day_time(week.opens)), week_file(week.opens)


def place_weeks(page, before, after) -> str:
    """`page` with its one WEEKS_SLOT filled: a link to the page of the week `before` and of the week
    `after`, each a WeekSpan that has a page or None. With neither, the slot is removed."""
    if page.count(WEEKS_SLOT) != 1:
        raise ValueError(f"a look-back page must hold one {WEEKS_SLOT}, not {page.count(WEEKS_SLOT)}")
    links = [_week_link(words, week) for words, week in ((WEEK_BEFORE, before), (WEEK_AFTER, after))
             if week is not None]
    return page.replace(WEEKS_SLOT, f'<p class="label" id="weeks">{WEEKS_JOIN.join(links)}</p>' if links else "")
