"""One week, or any other stretch of time, worked out from devagent's records (#298).

    look_back(sites, actuals, start, end, reference) -> LookBack

gives the issues that finished in the stretch, the machines they ran on, each machine's time per site,
the totals and what was not measured, from the sites' leaves and the actuals part of devagent's
portfolio JSON (gantry.portfolio_json's ActualsInput). It draws nothing and decides no words of a page.
docs/look-back.md states the rules.

Nothing here reads a file or the clock: every time is passed. Times are compared and subtracted in UTC
only: Python subtracts two times that share a zone by their wall clocks, which loses the hour of a
clock change.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from itertools import chain, pairwise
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
# devagent's name for the build machine in a session's host. Its spans never use it (devagent#1343).
LOCAL = "local"
# The words for what a figure or a lane of a LookBack is when it is None, and for Machine.no_issue_h.
NOT_MEASURED = "not measured"
MACHINE_NOT_KNOWN = "machine not known"
NO_ISSUE = "no issue worked on"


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
    machine: str | None  # where it was worked on most, over its whole life; None: machine not known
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
class Lane:
    """One site's work on one machine: a finished issue belongs to it, or there was busy time in the stretch."""

    machine: str | None  # None: the machine is not known
    site: str
    issues: tuple[str, ...]  # the finished issues whose machine this is, by finish
    worked: tuple[str, ...]  # the issues, finished or not, worked on here in the stretch, in line order
    busy: tuple[tuple[datetime, datetime], ...]  # over every issue of the site, joined, inside the stretch
    waiting: tuple[tuple[datetime, datetime], ...]
    busy_h: float | None  # None, not measured, when no issue of the lane has a span, as `waiting_h`
    waiting_h: float | None


@dataclass(frozen=True)
class Machine:
    """A machine that has a lane."""

    name: str
    # The hours in which no issue of any site was busy or waiting there. None, not measured, when an issue
    # of the week that ran there has no span.
    no_issue_h: float | None
    may_be_high: bool  # an issue of the week has no span and may have run here


@dataclass(frozen=True)
class Week:
    issues: tuple[Issue, ...]  # by finish, then the order of the sites, then line order
    skipped: tuple[Issue, ...]  # the same of skipped leaves, in no count
    sites: tuple[SiteWeek, ...]  # every site passed, in order
    lanes: tuple[Lane, ...]  # by machine, then the order of the sites; machine not known last
    machines: tuple[Machine, ...]  # by name
    without_lane: tuple[str, ...]  # the other machines the actuals name, by name
    busy_h: float | None  # the sum of the lanes'; None when nothing was measured, as `waiting_h`
    waiting_h: float | None
    unmeasured: int  # the finished issues with no span, whose hours are not measured
    dropped_spans: int  # the damaged spans the reader dropped, over every issue of the document


@dataclass(frozen=True)
class LookBack:
    """The account of a stretch: `week`, or the one `reason` there is none. Every time is in UTC. Its
    shape is provisional until the page that draws it (#299), its first caller, lands."""

    start: datetime
    end: datetime  # the reference time when the stretch is open
    open: bool  # the stretch goes on after the reference time
    coverage: Coverage  # `local` read as the build machine's name when that is known
    build_machine: str | None  # the machine that `local` is, when the document shows it (_build_machine)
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


def _length(intervals) -> timedelta:
    return sum((end - start for start, end in intervals), timedelta())


def _hours(intervals) -> float:
    return _length(intervals) / HOUR


def _build_machine(actuals) -> str | None:
    """The name that the spans of the build machine carry: the one machine named by the spans of the
    issues whose sessions are all `local`. None when they name none or several. The time looked at plays
    no part, so every stretch of one document gets the same answer."""
    names = {span.host for slot in actuals.issues.values() if slot.hosts == (LOCAL,) and slot.spans is not None
             for span in slot.spans.busy + slot.spans.waiting}
    return names.pop() if len(names) == 1 and LOCAL not in names else None


def _mapped(hosts, build_machine) -> set:
    """The machines that session hosts name, `local` read as the build machine's name when it is known."""
    return {build_machine if host == LOCAL and build_machine is not None else host for host in hosts}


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


def _main_machine(held, hosts) -> str | None:
    """Where an issue belongs: the machine with most of its busy time, the first by name of equal ones.
    With no spans (_by_host gave none) it is the one machine its sessions name, or None."""
    if held:
        return max(sorted(held), key=lambda name: _length(held[name][0]))
    return next(iter(hosts)) if len(hosts) == 1 else None


def _issue(site, leaf, slot, held, hosts, rows, finish, day_only, stretch) -> Issue:
    """The Issue of a leaf that finished in `stretch`, from its slot, its _by_host, the machines its
    sessions name and its _rows."""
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
    machines = tuple(_on_machine(name, held.get(name), stretch, end) for name in sorted({*held, *hosts}))
    busy_h, waiting_h = (_hours(pair for machine in machines for pair in getattr(machine, kind)) if held else None
                         for kind in ("busy", "waiting"))
    return Issue(site, leaf.issue, leaf.key, leaf.title, start, finish, day_only, end,
                 start is not None and start < stretch.start, end > stretch.end,
                 sum(row.event == "revision_started" for row, _ in rows), parts, phase_h, parked_h,
                 _main_machine(held, hosts), machines, busy_h, waiting_h)


def _site_week(name, data, slots, held, build_machine, stretch):
    """A site's SiteWeek, and its finished and its skipped issues, in line order. `slots` is the
    document's {(site, issue): IssueActuals}, and `held` the same of each slot's _by_host."""
    leaves = leaf_issues(data)
    own = {issue: slots[name, issue] for issue in leaves if (name, issue) in slots}
    if any(slot.events is None for slot in own.values()):
        return SiteWeek(name, None, None, NO_EVENTS), [], []
    found = {DONE: [], SKIPPED: []}
    unknown = sum(leaf.issue is None and leaf.state == DONE for leaf in data.leaves)
    for issue, leaf in leaves.items():
        if leaf.state not in found:
            continue
        rows = _rows(own[issue].events, stretch.reference) if issue in own else []
        finished = _finish(rows, stretch.reference)
        if finished is None:
            unknown += leaf.state == DONE
        elif stretch.holds(finished[0]):
            found[leaf.state].append(_issue(name, leaf, own[issue], held[name, issue],
                                            _mapped(own[issue].hosts, build_machine), rows, *finished, stretch))
    return SiteWeek(name, len(found[DONE]), unknown, None), found[DONE], found[SKIPPED]


def _lanes(sites, held, issues, stretch) -> tuple:
    """The Lanes of the finished `issues` and of every leaf's busy time in `stretch`."""
    spans, finished = {}, {}
    for site, data in sites.items():
        for issue in leaf_issues(data):
            for machine, (busy, waiting) in held.get((site, issue), {}).items():
                lane = spans.setdefault((machine, site), ([], [], []))
                inside = _clip(busy, stretch.start, stretch.end)
                lane[0].extend(inside)
                lane[1].extend(_clip(waiting, stretch.start, stretch.end))
                lane[2].extend([issue] if inside else [])
    for issue in issues:
        finished.setdefault((issue.machine, issue.site), []).append(issue)
    order = {site: n for n, site in enumerate(sites)}
    out = []
    for key in sorted(finished.keys() | {key for key, lane in spans.items() if lane[2]},
                      key=lambda key: (key[0] is None, key[0] or "", order[key[1]])):
        busy, waiting, worked = spans.get(key, ([], [], []))
        busy, waiting, own = tuple(_union(busy)), tuple(_union(waiting)), finished.get(key, [])
        measured = worked or any(issue.busy_h is not None for issue in own)
        out.append(Lane(*key, tuple(issue.issue for issue in own), tuple(worked), busy, waiting,
                        _hours(busy) if measured else None, _hours(waiting) if measured else None))
    return tuple(out)


def _machines(lanes, held, unmeasured, build_machine, stretch) -> tuple:
    """The Machine of each machine that has a lane. `unmeasured` is the issues of the week, finished or
    skipped, that have no span."""
    # Such an issue on `local`, with no name for it, ran on one of the machines and nothing says which.
    high = any(issue.machine is None or (issue.machine == LOCAL and build_machine is None) for issue in unmeasured)
    without = {issue.machine for issue in unmeasured}
    out = []
    for name in sorted({lane.machine for lane in lanes if lane.machine is not None}):
        used = _union(pair for slot in held.values() for kind in slot.get(name, ())
                      for pair in _clip(kind, stretch.start, stretch.end))
        free = None if name in without else (stretch.end - stretch.start - _length(used)) / HOUR
        out.append(Machine(name, free, high))
    return tuple(out)


def _totals(sites, held, lanes):
    """The week's busy and waiting hours, the sum of the lanes that have a figure. With no lane at all
    they are 0 when some leaf has a span, and else not measured, as when no lane has a figure."""
    measured = [lane for lane in lanes if lane.busy_h is not None]
    if not measured and (lanes or not any(held.get((site, issue)) for site, data in sites.items()
                                          for issue in leaf_issues(data))):
        return None, None
    return tuple(_hours(chain.from_iterable(getattr(lane, kind) for lane in measured)) for kind in ("busy", "waiting"))


def _by_finish(issues) -> tuple:
    return tuple(sorted(issues, key=lambda issue: issue.finish))


def look_back(sites, actuals, start, end, reference) -> LookBack:
    """The account of the time from `start` to before `end`, as known at `reference`: three datetimes
    with a zone. A stretch that ends after the reference time is open and ends there.

    `sites` is {site: SiteData} of the built sites, in the order to keep; `actuals` is the document's
    ActualsInput. ValueError for a time with no zone, a stretch that does not start before it ends, and
    one that starts after the reference time."""
    stretch = _stretch(start, end, reference)
    build_machine, covers = _build_machine(actuals), coverage(actuals)
    covers = replace(covers, hosts=tuple(sorted(_mapped(covers.hosts, build_machine))))
    known = (stretch.start, stretch.end, stretch.open, covers, build_machine)
    reason = no_data_reason(actuals)
    if reason is not None:
        return LookBack(*known, reason, None)
    held = {key: _by_host(slot, stretch.reference) for key, slot in actuals.issues.items()}
    counts, issues, skipped = [], [], []
    for name, data in sites.items():
        site, done, dropped = _site_week(name, data, actuals.issues, held, build_machine, stretch)
        counts.append(site)
        issues += done
        skipped += dropped
    issues, skipped = _by_finish(issues), _by_finish(skipped)
    lanes = _lanes(sites, held, issues, stretch)
    unmeasured = [issue for issue in issues + skipped if issue.busy_h is None]
    named = set(covers.hosts).union(*held.values())
    return LookBack(*known, None, Week(
        issues, skipped, tuple(counts), lanes, _machines(lanes, held, unmeasured, build_machine, stretch),
        tuple(sorted(named - {lane.machine for lane in lanes})), *_totals(sites, held, lanes),
        sum(issue.busy_h is None for issue in issues),
        sum(slot.spans.dropped for slot in actuals.issues.values() if slot.spans is not None)))
