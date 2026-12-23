"""The look-back page (#299): one stretch of past time, as gantry/look_back.py worked it out.

render_look_back writes a heading, a strip of figures, a timeline with a row per lane, the same issues
as a table, and what the figures leave out. It works no figure out again: it words, places and links
what the LookBack holds. A figure that is None is written as not measured, never as 0 or as nothing.

It reads no clock and no file but its template and script. The caller passes the zone that days and
times are written in; times are placed by the UTC time that passed. Record text reaches the page only
through esc, fill and embed_json, and no class, id or number comes from it.
docs/look-back.md states the page and its words, which WORDS lists.
"""

from dataclasses import asdict
from datetime import datetime, timezone

from gantry import render
from gantry.links import leaf_href
from gantry.look_back import LOCAL
from gantry.phases import PHASE_NAMES
from gantry.render import Markup, embed_json, esc, fill, hours_text, hundredths
from gantry.views.strategic import DATA_TIME, STATE_REASONS, coverage_line
from gantry.views.week import WEEKDAY_NAMES
from gantry.views.worksite import _count_line

TITLE = "Look-back"
RANGE = "{start} to {end}"
RANGE_OPEN = RANGE + ", not over yet"
ZONE = "24-hour times, at offset {offset}"
ZONE_CHANGE = "24-hour times, at offset {offset}, then {after} after the clock change"
DAY_ONLY = "{day}, day only"
NOT_MEASURED = "not measured"
NO_MACHINE = "machine not known"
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
                "minutes are left out. Work with no issue is not seen here, so \"no issue worked on\" does not mean "
                "that the machine was idle.")
HIGH_NOTE = '"Perhaps too high" means that some hours on that machine are not measured.'

# In place of the timeline, the table or both.
NO_LENGTH = "This time has only just begun, so there is no timeline yet."
NO_LANE = "The records show no issue worked on or finished in this time."
NO_FINISHED = "No issue finished in this time."
NO_FINISHED_KNOWN = "No issue is known to have finished in this time."

TABLE_HEADING = "Finished issues, in order of finishing"
TABLE_NOTE = ("Waiting overlaps the phases, so the columns do not add up. The waiting at the top can be larger than "
              "the sum of this column. \"Day only\" means that the records give a date and no time.")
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
OUT_SKIPPED = "{n} skipped issues, not counted as finished"
OUT_SKIPPED_ONE = "1 skipped issue, not counted as finished"
OUT_MACHINES = "machines the actuals name that have no row here: {names}"
OUT_DAMAGED = "{n} damaged time records dropped, so hours can be too low"
OUT_DAMAGED_ONE = "1 damaged time record dropped, so hours can be too low"

# Every text of the page's own, as docs/look-back.md gives it.
WORDS = (TITLE, RANGE, RANGE_OPEN, ZONE, ZONE_CHANGE, DAY_ONLY, NOT_MEASURED, NO_MACHINE, BUILD_MACHINE,
         BUILD_MACHINE_NAMED, FINISHED, FINISHED_NONE, LEFT_OUT, BUSY, BUSY_NONE, WAITING, WAITING_NONE, NO_ISSUE,
         NO_ISSUE_NONE, HIGH, WAITING_NOTE, HIGH_NOTE, NO_LENGTH, NO_LANE, NO_FINISHED, NO_FINISHED_KNOWN,
         TABLE_HEADING, TABLE_NOTE, *HEADS, *HOUR_HEADS, REVISIONS, CUT_START, CUT_END, ON_MACHINE, OUT_HEADING,
         OUT_SITE, OUT_DAY, OUT_HOURS, OUT_SKIPPED, OUT_MACHINES, OUT_DAMAGED)


def _offset(when) -> str:
    """A zoned time's UTC offset, as `-05:00`."""
    return when.isoformat(timespec="minutes")[len("2026-11-09T00:00"):]


def _day_text(day) -> str:
    return f"{WEEKDAY_NAMES[day.weekday()][:3]} {day:%Y-%m-%d}"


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
        """A time in the page's zone. One outside the stretch carries its offset when that is not the one
        at the stretch's nearer end, which the page states."""
        local = self.local(when)
        text = f"{_day_text(local)} {local:%H:%M}"
        near = min(max(when, self.look.start), self.look.end)
        return text if _offset(local) == _offset(self.local(near)) else f"{text} {_offset(local)}"

    def moment(self, issue, when) -> str:
        """An issue's start, finish or end. A finish that is only a date is written as the records give
        it, by its UTC date, wherever it stands: no record says a time."""
        if issue.day_only and when == issue.finish:
            return DAY_ONLY.format(day=_day_text(when))
        return self.when(when)


def _p(ident, text) -> str:
    return f'<p class="label" id="{ident}">{esc(text)}</p>'


def _heading(page) -> str:
    look = page.look
    start, end = page.when(look.start), page.when(look.end)
    first, last = (_offset(page.local(when)) for when in (look.start, look.end))
    return (f'<p id="range">{esc((RANGE_OPEN if look.open else RANGE).format(start=start, end=end))}</p>'
            + _p("zone", (ZONE if first == last else ZONE_CHANGE).format(offset=first, after=last)))


def _coverage(look, sample_mode) -> str:
    def named(host):
        known = look.build_machine is not None and host == look.build_machine
        return BUILD_MACHINE_NAMED.format(name=host) if known else _machine(host)
    return coverage_line([named(host) for host in look.coverage.hosts],
                         None if sample_mode else look.coverage.generated_at)


def _strip(week) -> str:
    """The figures of the whole stretch, and what waiting and the figures' marks mean."""
    uncounted = sum(site.finished is None for site in week.sites)
    figures = []  # (the figure or None, its words, the text when it is None)
    if week.sites and uncounted == len(week.sites):
        figures.append((None, "", FINISHED_NONE))
    else:
        words = FINISHED_ONE if len(week.issues) == 1 else FINISHED
        figures.append((str(len(week.issues)),
                        words + (_count_line(uncounted, LEFT_OUT, LEFT_OUT_ONE) if uncounted else ""), ""))
    parts = [(week.busy_h, BUSY, BUSY_NONE, False), (week.waiting_h, WAITING, WAITING_NONE, False)]
    parts += [(m.no_issue_h, NO_ISSUE.format(machine=_machine(m.name)),
               NO_ISSUE_NONE.format(machine=_machine(m.name)), m.may_be_high) for m in week.machines]
    figures += [(None if hours is None else hours_text(hours), words + (HIGH if high else ""), none)
                for hours, words, none, high in parts]
    lines = "".join(f"<li>{esc(none)}</li>" if figure is None else f"<li><b>{esc(figure)}</b> {esc(words)}</li>"
                    for figure, words, none in figures)
    marked = any(m.may_be_high and m.no_issue_h is not None for m in week.machines)
    return (f'<ul id="strip">{lines}</ul>' + _p("waiting-note", WAITING_NOTE)
            + (_p("high-note", HIGH_NOTE) if marked else ""))


def _cell(*lines, number=False) -> str:
    """A table cell: its first line, and any others under it."""
    first, *more = lines
    return (('<td class="n">' if number else "<td>")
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
                   *([CUT_START] if issue.cut_start else [])),
             _cell(page.moment(issue, issue.finish)),
             _cell(page.moment(issue, issue.end), *([CUT_END] if issue.cut_end else []))]
    cells += [_cell(_hours(hours), number=True)
              for hours in (issue.busy_h, issue.waiting_h, issue.parked_h, *phases)]
    return f'<tr data-item="{n}">{"".join(cells)}{_cell(str(issue.revisions), number=True)}</tr>'


def _table(page) -> str:
    """The finished issues as a table: the timeline's text version."""
    week = page.week
    if not week.issues:
        unsure = any(site.reason is not None or site.day_not_known for site in week.sites)
        return f'<p id="none-finished">{esc(NO_FINISHED_KNOWN if unsure else NO_FINISHED)}</p>'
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
    for n, many, one in ((week.unmeasured, OUT_HOURS, OUT_HOURS_ONE), (len(week.skipped), OUT_SKIPPED, OUT_SKIPPED_ONE)):
        if n:
            lines.append(_count_line(n, many, one))
    if week.without_lane:
        lines.append(OUT_MACHINES.format(names=", ".join(map(_machine, week.without_lane))))
    if week.dropped_spans:
        lines.append(_count_line(week.dropped_spans, OUT_DAMAGED, OUT_DAMAGED_ONE))
    if not lines:
        return ""
    return (f'<section id="left-out"><h2>{esc(OUT_HEADING)}</h2>'
            f'<ul>{"".join(f"<li>{esc(line)}</li>" for line in lines)}</ul></section>')


def _body(page, sample_mode) -> str:
    look, week = page.look, page.week
    if week is None:
        return _heading(page) + f'<p id="reason">{esc(look.reason)}</p>'
    out = [_heading(page), _p("coverage", _coverage(look, sample_mode)), _strip(week)]
    if look.start == look.end:
        out.append(f'<p id="time">{esc(NO_LENGTH)}</p>')
        out.append(_table(page) if week.issues else "")
    elif not week.lanes:
        out.append(f'<p id="nothing">{esc(NO_LANE)}</p>')
    else:
        out.append(_table(page))
    return "".join(out) + _left_out(week)


def _plain(value):
    """`value` with each time as JSON writes it here: UTC, whole seconds."""
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).strftime(DATA_TIME)
    if isinstance(value, dict):
        return {key: _plain(one) for key, one in value.items()}
    return [_plain(one) for one in value] if isinstance(value, (list, tuple)) else value


def _data(look, sample_mode) -> dict:
    """The LookBack as data. It names no host and no time beside a reason, as the page names none, and
    leaves the actuals' time out in sample mode."""
    out = _plain(asdict(look))
    if look.reason is not None:
        out["coverage"] = {"hosts": [], "generated_at": None}
    elif sample_mode:
        out["coverage"]["generated_at"] = None
    return out


def render_look_back(look, *, zone, stamp, sample_mode) -> str:
    """The page of a LookBack, for the output folder's top level, as one HTML text.

    `zone` is the zone that days and times are written in, a tzinfo, or None for the zone of the machine
    that runs this. `stamp` is the build's, or an empty text. In `sample_mode` the time that the actuals
    were made is left out."""
    return fill(render.asset("templates/look_back.html"), TITLE=TITLE, STAMP=render.stamp_html(stamp),
                BODY=Markup(_body(_Page(look, zone), sample_mode)),
                DATA=embed_json({"stamp": stamp, "look": _data(look, sample_mode)}))
