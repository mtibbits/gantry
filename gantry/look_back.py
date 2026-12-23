"""One week, or any other stretch of time, worked out from devagent's records (#298).

    look_back(sites, actuals, start, end, reference) -> LookBack

gives the issues that finished in the stretch and what was not known, from the sites' leaves and the
actuals part of devagent's portfolio JSON (gantry.portfolio_json's ActualsInput). It draws nothing and
decides no words of a page. docs/look-back.md states the rules.

Nothing here reads a file or the clock: every time is passed. Times are compared and subtracted in UTC
only: Python subtracts two times that share a zone by their wall clocks, which loses the hour of a
clock change.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from itertools import pairwise
from typing import NamedTuple

from gantry.actuals import (DONE, NO_EVENTS, Coverage, coverage, event_date, finish_date, leaf_issues,
                            no_data_reason)
from gantry.phases import PHASE_NAMES, STEP_PHASES
from gantry.portfolio_json import instant

# The state of a leaf that was dropped (Leaf.state): its issue is returned apart.
SKIPPED = "skipped"
# A date with no time stands for the last second of its UTC day.
DAY_END = time(23, 59, 59, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class Stretch:
    """A part of an issue's life in one phase, or parked, cut to the stretch of time looked at."""

    start: datetime
    end: datetime
    phase: int | None  # an index into phases.PHASE_NAMES; None when parked, or when no step name is known
    parked: bool


@dataclass(frozen=True)
class OnMachine:
    """An issue's time on one machine, inside the stretch and up to the issue's end. A machine that only
    its sessions name has no span: its hours are None, not measured."""

    name: str
    busy: tuple[tuple[datetime, datetime], ...]  # (start, end) pairs in order, joined where they overlap
    waiting: tuple[tuple[datetime, datetime], ...]
    busy_h: float | None
    waiting_h: float | None


@dataclass(frozen=True)
class Issue:
    """One issue that finished in the stretch."""

    site: str
    issue: str
    key: str  # its first leaf's key, in line order: the anchor of that leaf on the site's page
    title: str
    start: datetime | None  # its first timed row or busy span; None with neither
    finish: datetime
    day_only: bool  # its finish day has no time: `finish` is the end of that UTC date, or the reference time
    end: datetime  # the later of its finish and its last finished step
    cut_start: bool  # it started before the time looked at
    cut_end: bool  # its end is after it
    revisions: int
    stretches: tuple[Stretch, ...]  # in order, with no gap; () with no start
    # Hours inside the time looked at, parked time apart. None, not measured: no start, or for the phases no step name.
    phase_h: tuple[float, ...] | None  # one per phase of phases.PHASE_NAMES
    parked_h: float | None
    machines: tuple[OnMachine, ...]  # every machine that a span or a session names, by name
    busy_h: float | None  # over its machines; None, not measured, when it has no span, as `waiting_h`
    waiting_h: float | None


@dataclass(frozen=True)
class SiteWeek:
    """A site's counts, both None when its event history was not read: unknown, never zero."""

    site: str
    finished: int | None
    day_not_known: int | None  # its done leaves with no finish day, whenever they finished
    reason: str | None  # actuals.NO_EVENTS when its history was not read, else None


@dataclass(frozen=True)
class Week:
    issues: tuple[Issue, ...]  # by finish, then the order of the sites, then line order
    skipped: tuple[Issue, ...]  # the same of skipped leaves, in no count
    sites: tuple[SiteWeek, ...]  # every site passed, in order
    unmeasured: int  # the finished issues with no span, whose hours are not measured
    dropped_spans: int  # the damaged spans the reader dropped, over every issue of the document


@dataclass(frozen=True)
class LookBack:
    """The account of a stretch: `week`, or the one `reason` there is none. Every time is in UTC. Its
    shape is provisional until the page that draws it (#299), its first caller, lands."""

    start: datetime
    end: datetime  # the reference time when the stretch is open
    open: bool  # the stretch goes on after the reference time
    coverage: Coverage
    reason: str | None  # why there are no figures (actuals.no_data_reason)
    week: Week | None

    def __post_init__(self):
        if (self.reason is None) == (self.week is None):
            raise ValueError("a LookBack has a reason or a week, and not both")


class _Stretch(NamedTuple):
    """The stretch asked for, in UTC, cut at the reference time."""

    start: datetime
    end: datetime
    open: bool
    reference: datetime

    def holds(self, when) -> bool:
        """Whether an issue that finished at `when` is in the stretch: from its start to before its
        end, or to its very end while it is open."""
        return self.start <= when < self.end or (self.open and when == self.end)


def _stretch(start, end, reference) -> _Stretch:
    start, end, reference = _utc(start), _utc(end), _utc(reference)
    if start >= end:
        raise ValueError("the stretch does not start before it ends")
    if start > reference:
        raise ValueError("the stretch starts after the reference time")
    return _Stretch(start, min(end, reference), end > reference, reference)


def _utc(when) -> datetime:
    if when.utcoffset() is None:
        raise ValueError(f"{when.isoformat()} has no time zone")
    return when.astimezone(timezone.utc)


def _rows(events, reference) -> list:
    """(row, its instant or None) for each of an issue's EventRows that is not after the reference
    time: by its time, or by its date when it has no time that can be read. A row with neither is out."""
    out = []
    for row in events:
        when = instant(row.at)
        if when is not None:
            if when <= reference:
                out.append((row, when))
        elif (day := event_date(row.at)) is not None and day <= reference.date():
            out.append((row, None))
    return out


def _finish(rows, reference):
    """(finish, day only) of an issue's _rows, or None when they name no finish day. The day is the
    strategic page's (finish_date). The time is the latest merge on that UTC date, else the latest other
    timed row on it, else the end of it, which is never later than the reference time."""
    day = finish_date([row for row, _ in rows], date.max)
    if day is None:
        return None
    timed = [(row.event == "mr_merged", when) for row, when in rows if when is not None and when.date() == day]
    if timed:
        return max(timed)[1], False
    return min(datetime.combine(day, DAY_END), reference), True


def _union(intervals) -> list:
    """(start, end) pairs sorted and joined where they touch or overlap; one of no length is dropped."""
    out = []
    for start, end in sorted(pair for pair in intervals if pair[0] < pair[1]):
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def _cut(start, end, low, high):
    """The part of [start, end] inside [low, high] as a list of one pair, or [] when it has no length."""
    start, end = max(start, low), min(end, high)
    return [(start, end)] if start < end else []


def _clip(intervals, low, high) -> list:
    return [pair for start, end in intervals for pair in _cut(start, end, low, high)]


def _hours(intervals) -> float:
    return sum((end - start for start, end in intervals), timedelta()) / HOUR


def _by_host(slot, reference) -> dict:
    """{machine: (busy, waiting)} of a slot, each its joined (start, end) pairs up to the reference time.
    Empty when no span of it had begun by then: not measured."""
    out = {}
    for kind, spans in enumerate((slot.spans.busy, slot.spans.waiting) if slot.spans is not None else ()):
        for span in spans:
            if span.start <= reference:
                out.setdefault(span.host, ([], []))[kind].append((span.start, min(span.end, reference)))
    return {host: (_union(busy), _union(waiting)) for host, (busy, waiting) in out.items()}


def _on_machine(name, held, stretch, end) -> OnMachine:
    """A machine's part of an issue that ended at `end`; `held` is its (busy, waiting), or None."""
    if held is None:
        return OnMachine(name, (), (), None, None)
    busy, waiting = (tuple(_clip(kind, stretch.start, min(stretch.end, end))) for kind in held)
    return OnMachine(name, busy, waiting, _hours(busy), _hours(waiting))


def _parks(rows, end) -> list:
    """The parked (start, end) pairs of an issue's timed rows, in time order: from a `parked` row to the
    next `resumed` one, or to `end`. A second `parked` and a `resumed` with none change nothing."""
    out, since = [], None
    for row, when in rows:
        if row.event == "parked" and since is None:
            since = when
        elif row.event == "resumed" and since is not None:
            out.append((since, when))
            since = None
    if since is not None:
        out.append((since, end))
    return out


def _phases(rows, start, end) -> list:
    """(start, end, phase) for each part of [start, end] that a finished step ends, and the rest, which
    keeps the last phase. A step whose name is not in the table keeps the phase before it, plan for the
    first. Every phase is None when no step has a name."""
    steps = [(row.step, when) for row, when in rows if row.event == "step_done"]
    phase = None if all(name is None for name, _ in steps) else 0
    out = []
    for name, when in steps:
        phase = STEP_PHASES.get(name, phase)
        out.append((start, when, phase))
        start = when
    out.append((start, end, phase))
    return out


def _stretches(rows, start, end, stretch) -> tuple:
    """An issue's Stretches inside `stretch`: its phases with its parks laid over them."""
    parks = _union(pair for park in _parks(rows, end) for pair in _cut(*park, start, end))
    # What is left between the parks, each free part cut at the steps inside it.
    edges = [start, *(when for park in parks for when in park), end]
    free = list(pairwise(edges))[::2]
    made = [Stretch(*pair, None, True) for park in parks for pair in _cut(*park, stretch.start, stretch.end)]
    for first, last, phase in _phases(rows, start, end):
        for low, high in free:
            for pair in _cut(first, last, max(low, stretch.start), min(high, stretch.end)):
                made.append(Stretch(*pair, phase, False))
    return tuple(sorted(made, key=lambda part: part.start))


def _issue(site, leaf, slot, rows, finish, day_only, stretch) -> Issue:
    """The Issue of a leaf that finished in `stretch`, from its slot and its _rows."""
    # By time alone: checklist times have whole minutes, and rows of one minute keep the document's order.
    timed = sorted(((row, when) for row, when in rows if when is not None), key=lambda pair: pair[1])
    spans = slot.spans.busy if slot.spans is not None else ()
    starts = [when for _, when in timed[:1]] + [span.start for span in spans if span.start <= stretch.reference]
    start = min(*starts, finish) if starts else None
    end = max([finish] + [when for row, when in timed if row.event == "step_done"])
    parts = _stretches(timed, start, end, stretch) if start is not None else ()
    phase_h = parked_h = None
    if start is not None:
        parked_h = _hours((part.start, part.end) for part in parts if part.parked)
        if any(row.event == "step_done" and row.step is not None for row, _ in timed):
            phase_h = tuple(_hours((part.start, part.end) for part in parts if part.phase == phase)
                            for phase in range(len(PHASE_NAMES)))
    hosts = _by_host(slot, stretch.reference)
    machines = tuple(_on_machine(name, hosts.get(name), stretch, end) for name in sorted({*hosts, *slot.hosts}))
    busy_h, waiting_h = (_hours(pair for machine in machines for pair in getattr(machine, kind)) if hosts else None
                         for kind in ("busy", "waiting"))
    return Issue(site, leaf.issue, leaf.key, leaf.title, start, finish, day_only, end,
                 start is not None and start < stretch.start, end > stretch.end,
                 sum(row.event == "revision_started" for row, _ in rows), parts, phase_h, parked_h,
                 machines, busy_h, waiting_h)


def _site_week(name, data, slots, stretch):
    """A site's SiteWeek, and its finished and its skipped issues, in line order. `slots` is the
    document's {(site, issue): IssueActuals}."""
    leaves = leaf_issues(data)
    held = {issue: slots[name, issue] for issue in leaves if (name, issue) in slots}
    if any(slot.events is None for slot in held.values()):
        return SiteWeek(name, None, None, NO_EVENTS), [], []
    found = {DONE: [], SKIPPED: []}
    unknown = sum(leaf.issue is None and leaf.state == DONE for leaf in data.leaves)
    for issue, leaf in leaves.items():
        if leaf.state not in found:
            continue
        rows = _rows(held[issue].events, stretch.reference) if issue in held else []
        finished = _finish(rows, stretch.reference)
        if finished is None:
            unknown += leaf.state == DONE
        elif stretch.holds(finished[0]):
            found[leaf.state].append(_issue(name, leaf, held[issue], rows, *finished, stretch))
    return SiteWeek(name, len(found[DONE]), unknown, None), found[DONE], found[SKIPPED]


def _by_finish(issues) -> tuple:
    return tuple(sorted(issues, key=lambda issue: issue.finish))


def look_back(sites, actuals, start, end, reference) -> LookBack:
    """The account of the time from `start` to before `end`, as known at `reference`: three datetimes
    with a zone. A stretch that ends after the reference time is open and ends there.

    `sites` is {site: SiteData} of the built sites, in the order to keep; `actuals` is the document's
    ActualsInput. ValueError for a time with no zone, a stretch that does not start before it ends, and
    one that starts after the reference time."""
    stretch = _stretch(start, end, reference)
    known = (stretch.start, stretch.end, stretch.open, coverage(actuals))
    reason = no_data_reason(actuals)
    if reason is not None:
        return LookBack(*known, reason, None)
    counts, issues, skipped = [], [], []
    for name, data in sites.items():
        site, done, dropped = _site_week(name, data, actuals.issues, stretch)
        counts.append(site)
        issues += done
        skipped += dropped
    dropped_spans = sum(slot.spans.dropped for slot in actuals.issues.values() if slot.spans is not None)
    return LookBack(*known, None, Week(
        _by_finish(issues), _by_finish(skipped), tuple(counts), sum(issue.busy_h is None for issue in issues),
        dropped_spans))
