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
from datetime import date, datetime, time, timezone
from typing import NamedTuple

from gantry.actuals import (DONE, NO_EVENTS, Coverage, coverage, event_date, finish_date, leaf_issues,
                            no_data_reason)
from gantry.portfolio_json import instant

# The state of a leaf that was dropped (Leaf.state): its issue is returned apart.
SKIPPED = "skipped"
# A date with no time stands for the last second of its UTC day.
DAY_END = time(23, 59, 59, tzinfo=timezone.utc)


@dataclass(frozen=True)
class Issue:
    """One issue that finished in the stretch."""

    site: str
    issue: str
    key: str  # its first leaf's key, in line order: the anchor of that leaf on the site's page
    title: str
    finish: datetime
    day_only: bool  # its finish day has no time: `finish` is the end of that UTC date, or the reference time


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
            found[leaf.state].append(Issue(name, issue, leaf.key, leaf.title, *finished))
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
    return LookBack(*known, None, Week(_by_finish(issues), _by_finish(skipped), tuple(counts)))
