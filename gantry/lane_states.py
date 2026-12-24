"""Each lane's state, the issue it is on and the next one (#286).

    decide_lanes(plan, records, machines, reference, last_read=..., sites=...) -> LaneBoard

The lane board (#288) and the Do list (#296) both ask here whether a lane needs the operator, so that they
agree. It is pure: it opens no file, reads no clock and changes nothing it is given. docs/lane-board.md states
the rules. No command calls it yet. Text comes back as it was written: a page that shows it escapes it.
"""

from dataclasses import dataclass
from datetime import datetime

from gantry.crosssite import issue_holders
from gantry.deps import classify, inside, open_sources, refs
from gantry.devagent_records import StuckMarker, is_parked
from gantry.live_snapshot import PARTS, READ, Session
from gantry.model import Row

NEW, IN_PROGRESS, PARKED, FINISHED = "new", "in_progress", "parked", "finished"
STATUSES = (NEW, IN_PROGRESS, PARKED, FINISHED)

STARTED_STATES = frozenset({"in_progress", "stuck", "blocked_external"})  # Leaf.state of a leaf that was started

PAST_WHY = "only an old snapshot of {machine} has them"
NOT_REPORTED_WHY = "{machine} does not report {site}"


@dataclass(frozen=True)
class Wait:
    """One thing an issue waits for."""

    text: str  # as a page shows it
    site: str | None  # None for an entry that is not an issue's name
    issue: str | None  # None for such an entry, and for a leaf with no issue
    lane: int | None  # the index of the lane that lists it


@dataclass(frozen=True)
class IssueState:
    site: str
    issue: str
    status: str  # one of STATUSES
    held_back: bool
    has_leaf: bool
    not_known: str | None  # why its records are not known; None when they are, and for a finished issue
    stuck: StuckMarker | None
    stuck_past: bool  # whether `stuck` comes from an old snapshot
    waits_for: tuple[Wait, ...]  # () for a finished issue


@dataclass(frozen=True)
class LaneSession:
    machine: str
    seen_at: datetime  # when its snapshot was taken
    past: bool  # from a snapshot that is old, or the last one read from a machine that gives none now
    session: Session  # as the snapshot has it


@dataclass(frozen=True)
class LaneState:
    name: str
    machine: str
    issues: tuple[IssueState, ...]  # in the plan's order
    sessions: tuple[LaneSession, ...]  # by machine, then in the snapshot's order


@dataclass(frozen=True)
class LaneBoard:
    lanes: tuple[LaneState, ...]  # in the plan's order
    sessions: tuple[LaneSession, ...]  # those whose issue is not known or in no lane


# --- what the machines say --------------------------------------------------------------------


def _sessions(machines, last_read):
    for name, result in machines.items():
        snapshot = result.snapshot or last_read.get(name)
        if snapshot is not None:
            for session in snapshot.sessions:
                yield LaneSession(name, snapshot.taken_at, result.status != READ, session)


def _recorded(machines, last_read) -> dict[tuple[str, str], dict[str, None]]:
    """{(site, issue): its entries}: every machine's recorded dependencies, joined."""
    entries = {}
    for name, result in machines.items():
        snapshot = result.snapshot or last_read.get(name)
        for record in () if snapshot is None else snapshot.dependencies:
            entries.setdefault((record.site, record.issue), {}).update(dict.fromkeys(record.depends_on))
    return entries


def _hidden(result, site, issue) -> str | None:
    """Why the machine may have files of the issue that its current snapshot does not show, or None."""
    if result is None or result.status != READ:
        return None  # the lane's state says so
    snapshot = result.snapshot
    if any((record.site, record.issue) == (site, issue) for record in snapshot.issues):
        return None
    for part in snapshot.not_read:
        if part.part == "state" and part.site == site or (
                part.part not in PARTS and part.site in (None, site) and part.issue in (None, issue)):
            return part.reason
    return None if site in snapshot.projects else NOT_REPORTED_WHY.format(machine=result.machine, site=site)


# --- an issue ---------------------------------------------------------------------------------


class _Sites:
    """The sites' leaves and rows, looked up by issue. A site that was not built has none."""

    def __init__(self, sites, records):
        self.records = records
        self.data = {name: data for name, data in sites.items() if data is not None}
        self.holders = {name: issue_holders(data) for name, data in self.data.items()}
        self.rows = {name: {row.outline: row for row in data.rows} for name, data in self.data.items()}
        self.leaves = {name: {} for name in self.data}
        for name, data in self.data.items():
            for leaf in data.leaves:
                self.leaves[name].setdefault(leaf.issue, leaf)

    def leaf(self, site, issue):
        return self.leaves.get(site, {}).get(issue)

    def checklist(self, site, issue):
        record = self.records.get((site, issue))
        return None if record is None else record.checklist

    def finished(self, site, issue, leaf) -> bool:
        """By its leaf, or by its checklist even when the leaf is still open."""
        checklist = self.checklist(site, issue)
        return leaf is not None and not leaf.open or checklist is not None and checklist.all_done

    def waits(self, site, leaf, recorded):
        """(entry, site, issue) for each thing that is not closed: the entries of the leaf, then of its open
        parent rows, then the recorded ones. A row stands for the open leaves under it."""
        sources = [] if leaf is None else open_sources(leaf, self.rows[site])
        entries = [(source, ref) for source in sources for ref in refs(source.meta, site)]
        for source, ref in entries + [(leaf, classify(entry, site)) for entry in recorded]:
            holder = self.holders.get(ref.site, {}).get(ref.issue)
            if holder is None:
                yield ref.raw, ref.site, ref.issue
            elif ref.site == site and leaf is not None and self.no_wait(leaf, source, holder):
                continue
            elif isinstance(holder, Row):
                yield from ((ref.raw, ref.site, one.issue) for one in self.data[ref.site].leaves
                            if inside(one, holder) and not self.finished(ref.site, one.issue, one))
            elif not self.finished(ref.site, ref.issue, holder):
                yield ref.raw, ref.site, ref.issue

    @staticmethod
    def no_wait(leaf, source, holder) -> bool:
        """The entries that gantry.deps.resolve passes over: one that names the leaf itself, or a row above it,
        and a row's own entry that names a node inside that row."""
        return (holder.key == leaf.key or isinstance(holder, Row) and inside(leaf, holder)
                or isinstance(source, Row) and inside(holder, source))


def _not_known(record, result, site, issue) -> str | None:
    if record is not None and record.unknown:
        # A machine's reason first: a planning copy that was not read is no fault when a machine's was.
        return min(record.not_read, key=lambda part: part.source.machine is None).reason
    if record is not None and record.source.past:
        return PAST_WHY.format(machine=record.source.machine)
    return _hidden(result, site, issue)


def _shown(lane, entry, site, issue) -> str:
    """An issue's name in a lane: with its site, unless that is the lane's only one."""
    if issue is None:
        return entry
    return issue if lane.sites == (site,) else f"{site}:{issue}"


def _issue(lane, planned, result, sites, recorded, lane_of) -> IssueState:
    site, issue = key = planned.site, planned.issue
    leaf, record, checklist = sites.leaf(*key), sites.records.get(key), sites.checklist(*key)
    finished = sites.finished(site, issue, leaf)
    if finished:
        status = FINISHED
    elif is_parked(leaf and leaf.state, checklist):
        status = PARKED
    elif leaf is not None and leaf.state in STARTED_STATES or checklist is not None and checklist.shows_progress:
        status = IN_PROGRESS
    else:
        status = NEW
    waits = {}
    for entry, *target in () if finished else sites.waits(site, leaf, recorded.get(key, ())):
        wait = Wait(_shown(lane, entry, *target), *target, lane_of.get(tuple(target)))
        waits.setdefault(wait.text, wait)
    stuck = None if record is None else record.stuck
    return IssueState(site, issue, status, planned.held_back, leaf is not None,
                      None if finished else _not_known(record, result, site, issue),
                      stuck, stuck is not None and record.source.past, tuple(waits.values()))


# --- the board --------------------------------------------------------------------------------


def decide_lanes(plan, records, machines, reference, *, last_read, sites) -> LaneBoard:
    """The state of every lane of `plan` at `reference`, an aware time.

    `records` is what live_records.prefer_records gives and `machines` what live_snapshot.read_machines gives.
    `last_read` is {machine: Snapshot}, the last one that was read from each; it counts for a machine that has
    no snapshot now. `sites` is {site: SiteData}, None for a site that was not built."""
    if reference.utcoffset() is None:
        raise ValueError("reference must be an aware time")
    lane_of = {}
    for i, lane in enumerate(plan.lanes):
        for planned in lane.issues:
            lane_of.setdefault((planned.site, planned.issue), i)
    placed = {}
    for session in _sessions(machines, last_read):
        placed.setdefault(lane_of.get((session.session.site, session.session.issue)), []).append(session)
    sites, recorded = _Sites(sites, records), _recorded(machines, last_read)
    lanes = []
    for i, lane in enumerate(plan.lanes):
        issues = tuple(_issue(lane, planned, machines.get(lane.machine), sites, recorded, lane_of)
                       for planned in lane.issues)
        lanes.append(LaneState(lane.name, lane.machine, issues, tuple(placed.get(i, ()))))
    return LaneBoard(tuple(lanes), tuple(placed.get(None, ())))
