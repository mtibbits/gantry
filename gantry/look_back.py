"""One week, or any other stretch of time, worked out from devagent's records (#298).

    look_back(sites, actuals, start, end, reference) -> LookBack

gives the issues that finished in the stretch, the machines they ran on, each machine's time per site,
the totals and what was not measured, from the sites' leaves and the actuals part of devagent's
portfolio JSON (gantry.portfolio_json's ActualsInput). It draws nothing and decides no words of a page.
docs/look-back.md states the rules.

    last_weeks(week_start, count, reference, zone) -> (WeekSpan, ...)

gives the weeks that a build writes a page for (#300): the week in progress and `count` before it.

Nothing here reads a file or the clock: every time is passed. Times are compared and subtracted in UTC
only: Python subtracts two times that share a zone by their wall clocks, which loses the hour of a
clock change. A zone of None asks the machine for its own zone, which reads its settings and no clock.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from typing import NamedTuple

from gantry.actuals import (DONE, NO_ACTUALS, NO_EVENTS, Coverage, coverage, event_date, finish_date, leaf_issues,
                            no_data_reason)
from gantry.phases import PHASE_NAMES, STEP_PHASES
from gantry.portfolio_json import SPAN_KINDS, instant

# The state of a leaf that was dropped (Leaf.state): its issue is returned apart.
SKIPPED = "skipped"
# A date with no time stands for the last second of its UTC day.
DAY_END = time(23, 59, 59, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
# devagent's name for the build machine in a session's host. Its spans never use it (devagent#1343).
LOCAL = "local"


@dataclass(frozen=True)
class Stretch:
    """A part of an issue's life in one phase, or parked, cut to the stretch of time looked at."""

    start: datetime
    end: datetime
    phase: int | None  # an index into phases.PHASE_NAMES; None when parked, or when no step name is known
    parked: bool


@dataclass(frozen=True)
class OnMachine:
    """An issue's time on one machine, inside the stretch and up to the issue's end. Hours that are None
    are not measured: both of a machine that only its sessions name, and those of a kind (busy or
    waiting) that the reader could not read (IssueSpans)."""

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
    revisions: int  # its `revision_started` rows: 0 for one that was never revised
    stretches: tuple[Stretch, ...]  # in order, with no gap; () with no start
    # Hours inside the time looked at, parked time apart. None, not measured: no start, or for the phases no step name.
    phase_h: tuple[float, ...] | None  # one per phase of phases.PHASE_NAMES
    parked_h: float | None
    machine: str | None  # where it was worked on most, over its whole life; None: machine not known
    machines: tuple[OnMachine, ...]  # every machine that a span or a session names, by name
    busy_h: float | None  # over its machines; None, not measured, when none of them has it, as `waiting_h`
    waiting_h: float | None


@dataclass(frozen=True)
class SiteWeek:
    """A site's counts, both None when its history was not read: unknown, never zero."""

    site: str
    finished: int | None
    day_not_known: int | None  # its done leaves with no finish day, whenever they finished
    # Why it has no counts: actuals.NO_ACTUALS when none of its issues is in the actuals, NO_EVENTS when
    # the events of one were not read, else None.
    reason: str | None


@dataclass(frozen=True)
class Lane:
    """One site's work on one machine: a finished issue belongs to it, or there was busy time in the stretch."""

    machine: str | None  # None: the machine is not known
    site: str
    issues: tuple[str, ...]  # the finished issues whose machine this is, by finish
    worked: tuple[str, ...]  # the issues, finished or not, worked on here in the stretch, in line order
    busy: tuple[tuple[datetime, datetime], ...]  # over every issue of the site, joined, inside the stretch
    waiting: tuple[tuple[datetime, datetime], ...]
    # Over the issues measured here: None when none is, and it can be 0 beside a finished one that is not.
    busy_h: float | None
    waiting_h: float | None


@dataclass(frozen=True)
class Machine:
    """A machine that has a lane."""

    name: str
    # The hours in which no issue of any site was busy or waiting there. None, not measured, when the
    # hours of an issue of the week that belongs there are not.
    no_issue_h: float | None
    # An issue of the week that belongs to another machine ran here for hours that are not measured, or
    # the machine of one is not known. One that belongs to another machine and also ran on an unnamed
    # `local` does not set it.
    may_be_high: bool


@dataclass(frozen=True)
class Week:
    issues: tuple[Issue, ...]  # by finish, then the order of the sites, then line order
    skipped: tuple[Issue, ...]  # the same of skipped leaves, in no count
    sites: tuple[SiteWeek, ...]  # every site passed, in order
    lanes: tuple[Lane, ...]  # by machine, then the order of the sites; machine not known last
    machines: tuple[Machine, ...]  # by name
    without_lane: tuple[str, ...]  # the other machines the actuals name, by name
    busy_h: float | None  # the sum of the lanes'; None when nothing was measured, as `waiting_h`
    waiting_h: float | None  # the same, and the waiting on a machine and site that has no lane
    unmeasured: int  # the finished issues whose busy or waiting hours are not measured
    partly: int  # the other finished issues that ran on a machine where those hours are not measured
    dropped_spans: int  # the damaged spans the reader dropped, over every issue of the document


@dataclass(frozen=True)
class LookBack:
    """The account of a stretch: `week`, or the one `reason` there is none. Every time is in UTC. The page
    that draws it is gantry/views/look_back.py."""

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


def _clip(intervals, low, high) -> list:
    """The part of each (start, end) pair inside [low, high]; one of no length is dropped."""
    parts = ((max(start, low), min(end, high)) for start, end in intervals)
    return [part for part in parts if part[0] < part[1]]


def _length(intervals) -> timedelta:
    return sum((end - start for start, end in intervals), timedelta())


def _hours(intervals) -> float:
    return _length(intervals) / HOUR


def _both_hours(parts) -> tuple:
    """The (busy, waiting) hours of OnMachines or Lanes together, each None when no part has it."""
    out = []
    for kind in SPAN_KINDS:
        measured = [getattr(part, kind) for part in parts if getattr(part, f"{kind}_h") is not None]
        out.append(_hours(pair for pairs in measured for pair in pairs) if measured else None)
    return tuple(out)


def _kinds(slot) -> tuple:
    """A slot's (busy, waiting) HostSpans, each None when it was not read."""
    return (None, None) if slot.spans is None else (slot.spans.busy, slot.spans.waiting)


def _build_machine(actuals) -> str | None:
    """The name that the spans of the build machine carry: the one machine named by the spans of the
    issues whose sessions are all `local`. None when they name none or several. The time looked at plays
    no part, so every stretch of one document gets the same answer."""
    names = {span.host for slot in actuals.issues.values() if slot.hosts == (LOCAL,)
             for spans in _kinds(slot) for span in spans or ()}
    return names.pop() if len(names) == 1 and LOCAL not in names else None


def _mapped(hosts, build_machine) -> set:
    """The machines that session hosts name, `local` read as the build machine's name when it is known."""
    return {build_machine if host == LOCAL and build_machine is not None else host for host in hosts}


def _by_host(slot, reference) -> dict:
    """{machine: (busy, waiting)} of a slot, each its joined (start, end) pairs up to the reference time,
    or None when it was not read. Empty when no span of it had begun by then: not measured."""
    kinds, out = _kinds(slot), {}
    for n, spans in enumerate(kinds):
        for span in spans or ():
            if span.start <= reference:
                own = out.setdefault(span.host, tuple(None if kind is None else [] for kind in kinds))
                own[n].append((span.start, min(span.end, reference)))
    return {host: tuple(None if pairs is None else _union(pairs) for pairs in own) for host, own in out.items()}


def _on_machine(name, held, stretch, end) -> OnMachine:
    """A machine's part of an issue that ended at `end`; `held` is its (busy, waiting) of _by_host."""
    parts = [None if pairs is None else tuple(_clip(pairs, stretch.start, min(stretch.end, end))) for pairs in held]
    return OnMachine(name, *(part or () for part in parts), *(None if part is None else _hours(part) for part in parts))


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
    parks = _union(_clip(_parks(rows, end), start, end))
    # What is left between the parks, each free part cut at the steps inside it.
    free = list(zip([start, *(last for _, last in parks)], [*(first for first, _ in parks), end], strict=True))
    made = [Stretch(*pair, None, True) for pair in _clip(parks, stretch.start, stretch.end)]
    for first, last, phase in _phases(rows, start, end):
        made += [Stretch(*pair, phase, False)
                 for pair in _clip(free, max(first, stretch.start), min(last, stretch.end))]
    return tuple(sorted(made, key=lambda part: part.start))


def _main_machine(held, hosts) -> str | None:
    """Where an issue belongs: the machine with most of its busy time, the first by name of equal ones.
    When that is not measured it is the one machine its sessions name, or None."""
    busy = {name: kinds[0] for name, kinds in held.items() if kinds[0] is not None}
    if busy:
        return max(sorted(busy), key=lambda name: _length(busy[name]))
    return next(iter(hosts)) if len(hosts) == 1 else None


def _issue(site, leaf, slot, held, hosts, rows, finish, day_only, stretch) -> Issue:
    """The Issue of a leaf that finished in `stretch`, from its slot, its _by_host, the machines its
    sessions name and its _rows."""
    # By time alone: checklist times have whole minutes, and rows of one minute keep the document's order.
    timed = sorted(((row, when) for row, when in rows if when is not None), key=lambda pair: pair[1])
    begun = [span.start for span in _kinds(slot)[0] or () if span.start <= stretch.reference]
    starts = [when for _, when in timed] + begun
    start = min(*starts, finish) if starts else None
    end = max([finish] + [when for row, when in timed if row.event == "step_done"])
    parts = _stretches(timed, start, end, stretch) if start is not None else ()
    phase_h = parked_h = None
    if start is not None:
        parked_h = _hours((part.start, part.end) for part in parts if part.parked)
        if any(row.event == "step_done" and row.step is not None for row, _ in timed):
            phase_h = tuple(_hours((part.start, part.end) for part in parts if part.phase == phase)
                            for phase in range(len(PHASE_NAMES)))
    machines = tuple(_on_machine(name, held.get(name, (None, None)), stretch, end) for name in sorted({*held, *hosts}))
    return Issue(site, leaf.issue, leaf.key, leaf.title, start, finish, day_only, end,
                 start is not None and start < stretch.start, end > stretch.end,
                 sum(row.event == "revision_started" for row, _ in rows), parts, phase_h, parked_h,
                 _main_machine(held, hosts), machines, *_both_hours(machines))


def _site_week(name, data, slots, held, build_machine, stretch):
    """A site's SiteWeek, and its finished and its skipped issues, in line order. `slots` is the
    document's {(site, issue): IssueActuals}, and `held` the same of each slot's _by_host."""
    leaves = leaf_issues(data)
    own = {issue: slots[name, issue] for issue in leaves if (name, issue) in slots}
    if leaves and not own:
        return SiteWeek(name, None, None, NO_ACTUALS), [], []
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
    """The Lanes of the finished `issues` and of every leaf's busy time in `stretch`, and the hours of
    waiting in it on each machine and site that has no lane."""
    # {(machine, site, kind): (start, end) pairs}, with a key only for a kind that was measured there.
    times, worked, finished = {}, {}, {}
    for site, data in sites.items():
        for issue in leaf_issues(data):
            for machine, own in held.get((site, issue), {}).items():
                inside = {kind: _clip(pairs, stretch.start, stretch.end)
                          for kind, pairs in zip(SPAN_KINDS, own, strict=True) if pairs is not None}
                if inside.get("busy"):
                    worked.setdefault((machine, site), []).append(issue)
                if any(inside.values()):
                    for kind, pairs in inside.items():
                        times.setdefault((machine, site, kind), []).extend(pairs)
    for issue in issues:
        finished.setdefault((issue.machine, issue.site), []).append(issue)
        for part in issue.machines:
            for kind in SPAN_KINDS:
                if part.name == issue.machine and getattr(part, f"{kind}_h") is not None:
                    times.setdefault((issue.machine, issue.site, kind), [])
    order = {site: n for n, site in enumerate(sites)}
    keys, out = finished.keys() | worked.keys(), []
    for key in sorted(keys, key=lambda key: (key[0] is None, key[0] or "", order[key[1]])):
        parts = [tuple(_union(times[*key, kind])) if (*key, kind) in times else None for kind in SPAN_KINDS]
        out.append(Lane(*key, tuple(issue.issue for issue in finished.get(key, ())), tuple(worked.get(key, ())),
                        *(part or () for part in parts), *(None if part is None else _hours(part) for part in parts)))
    apart = [_hours(_union(pairs)) for (*key, kind), pairs in times.items()
             if kind == "waiting" and pairs and tuple(key) not in keys]
    return tuple(out), apart


def _unmeasured(part) -> bool:
    """Whether the busy or the waiting hours of an Issue or an OnMachine are not measured."""
    return part.busy_h is None or part.waiting_h is None


def _machines(lanes, held, week, stretch) -> tuple:
    """The Machine of each machine that has a lane. `week` is the issues of the week, finished or skipped."""
    without = {issue.machine for issue in week if _unmeasured(issue)}
    # A machine that an issue ran on, for hours that are not measured, though it belongs to another.
    partly = {part.name for issue in week for part in issue.machines if _unmeasured(part)}
    # `local` is still here only when no name for it is known (_mapped): such an issue, like one with no
    # machine, ran on one of the machines and nothing says which.
    high = not without.isdisjoint({None, LOCAL})
    out = []
    for name in sorted({lane.machine for lane in lanes if lane.machine is not None}):
        used = _union(pair for slot in held.values() for pairs in slot.get(name, ())
                      for pair in _clip(pairs or (), stretch.start, stretch.end))
        free = None if name in without else (stretch.end - stretch.start - _length(used)) / HOUR
        out.append(Machine(name, free, high or (free is not None and name in partly)))
    return tuple(out)


def _totals(sites, held, lanes, apart):
    """The week's busy and waiting hours, each the sum of the lanes that have it, with the waiting `apart`
    from any lane. With no lane at all it is 0 when it was measured for some leaf, and else not measured,
    as when no lane has it."""
    if lanes:
        busy, waiting = _both_hours(lanes)
    else:
        read = [kinds for site, data in sites.items() for issue in leaf_issues(data)
                for kinds in held.get((site, issue), {}).values()]
        busy, waiting = (0.0 if any(kinds[n] is not None for kinds in read) else None for n in range(len(SPAN_KINDS)))
    return busy, (waiting or 0.0) + sum(apart) if apart else waiting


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
    lanes, apart = _lanes(sites, held, issues, stretch)
    named = set(covers.hosts).union(*held.values())
    return LookBack(*known, None, Week(
        issues, skipped, tuple(counts), lanes, _machines(lanes, held, issues + skipped, stretch),
        tuple(sorted(named - {lane.machine for lane in lanes})), *_totals(sites, held, lanes, apart),
        sum(_unmeasured(issue) for issue in issues),
        sum(not _unmeasured(issue) and any(map(_unmeasured, issue.machines)) for issue in issues),
        sum(slot.spans.dropped for slot in actuals.issues.values() if slot.spans is not None)))


# --- the weeks a build writes (#300) -------------------------------------------------------------

WEEK = timedelta(days=7)


class WeekSpan(NamedTuple):
    """One week that a build writes a page for."""

    opens: datetime  # the configured local day and time at which the week starts, with no zone: its name
    start: datetime  # that time as an instant, in UTC
    end: datetime  # the next week's start, in UTC
    open: bool  # it ends after the reference time


def _instant_of(local: datetime, zone) -> datetime:
    """A local time with no zone, as an instant in UTC. `zone` None is the machine's own zone, which
    raises OSError on Windows for a time its C library does not cover."""
    return (local if zone is None else local.replace(tzinfo=zone)).astimezone(timezone.utc)


def reference_time(as_of, built, zone) -> datetime:
    """The time the look-back weeks are counted back from: `built`, the time of the build, when the config
    pins no date (`as_of` None), else the local midnight that ends the `as_of` day."""
    if as_of is None:
        return built
    return _instant_of(datetime.combine(as_of + timedelta(days=1), time()), zone)


def last_weeks(week_start, count, reference, zone) -> tuple:
    """The week in progress at `reference` and the `count` weeks before it, newest first.

    `week_start` has a `weekday` (0 for Monday) and a time `at`, both local to `zone`. The week in progress
    is the one whose start is before the reference time, never at it, so no week has no length. Starts are
    stepped in whole calendar days and each is turned into an instant on its own: a week across a clock
    change is 167 or 169 hours long and still starts and ends at the configured time. ValueError for a
    reference with no zone; OverflowError or ValueError at the calendar's edges, and OSError from the
    machine's own zone."""
    if reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("the reference time has no zone")
    day = reference.astimezone(zone).date()
    opens = datetime.combine(day - timedelta(days=(day.weekday() - week_start.weekday) % 7), week_start.at)
    if _instant_of(opens, zone) >= reference:
        opens -= WEEK
    weeks, end = [], _instant_of(opens + WEEK, zone)
    for _ in range(count + 1):
        start = _instant_of(opens, zone)
        weeks.append(WeekSpan(opens, start, end, end > reference))
        opens, end = opens - WEEK, start
    return tuple(weeks)
