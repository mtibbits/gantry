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
from gantry.devagent_records import QUESTION, StuckMarker, is_parked, stuck_kind
from gantry.live_snapshot import PARTS, READ, Session
from gantry.model import Row

NEW, IN_PROGRESS, PARKED, FINISHED = "new", "in_progress", "parked", "finished"
STATUSES = (NEW, IN_PROGRESS, PARKED, FINISHED)

# Which session a lane is on, when several hold an issue: the first of these states.
SESSION_ORDER = ("working", "waiting_on_job", "needs_operator", "idle", "unknown")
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
class IssueRef:
    site: str
    issue: str


@dataclass(frozen=True)
class NextIssue:
    site: str
    issue: str
    status: str  # new, in_progress or parked
    # The machines whose list of the site's recorded dependencies was never read: with any, there may be more.
    dependencies_not_read: tuple[str, ...]


@dataclass(frozen=True)
class LaneState:
    name: str
    machine: str
    on: IssueRef | None  # the issue its session works on, or else the first one that was started
    next: NextIssue | None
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


def _covers(snapshot, site) -> bool | None:
    """Whether the snapshot holds the site's recorded dependencies; None when it could not be read, or when the
    machine could not tell."""
    for part in snapshot.not_read:
        if part.site == site and (part.part == "dependencies" or part.part == "state" and site not in snapshot.projects
                                  ) or part.part not in PARTS and part.site in (None, site):
            return None
    return site in snapshot.projects


def _recorded(machines, last_read, sites):
    """({(site, issue): its entries}, {site: the machines whose list was never read}): the dependencies that
    every machine recorded, joined. The last snapshot read stands in for a list that the current one lacks. When
    no machine covers a site, its list is not known, so all are named."""
    entries, lacking, covered = {}, {site: [] for site in sites}, set()
    for name, result in machines.items():
        left = set(lacking)
        for snapshot in (result.snapshot, last_read.get(name)):
            if snapshot is None or not left:
                continue
            for record in snapshot.dependencies:
                if record.site in left:
                    entries.setdefault((record.site, record.issue), {}).update(dict.fromkeys(record.depends_on))
            covers = {site: _covers(snapshot, site) for site in left}
            covered.update(site for site in left if covers[site])
            left = {site for site in left if covers[site] is None}
        for site in left:
            lacking[site].append(name)
    return entries, {site: tuple(names if site in covered else machines) for site, names in lacking.items()}


def _current(result) -> bool:
    """Whether the machine's sessions are known as they are now."""
    return (result is not None and result.status == READ
            and all(part.part != "sessions" for part in result.snapshot.not_read))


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


# --- a lane -----------------------------------------------------------------------------------


def _blocked_outside(state, checklist, leaf) -> bool:
    """Whether the issue waits for something that is not an issue. A held question also leaves its step at `?`."""
    if checklist is None:
        return leaf is not None and leaf.state == "blocked_external"
    return (checklist.next_step is not None and checklist.next_step.glyph == "?"
            and not (state.stuck is not None and stuck_kind(state.stuck) == QUESTION))


class _Lane:
    """One lane while its state is worked out."""

    def __init__(self, lane, machines, sites, issues, sessions):
        self.lane, self.machines, self.issues, self.sessions = lane, machines, issues, sessions
        self.by_key = {(issue.site, issue.issue): issue for issue in issues}
        self.place = {key: i for i, key in enumerate(self.by_key)}
        self.outside = {key for key, issue in self.by_key.items() if issue.status != FINISHED
                        and _blocked_outside(issue, sites.checklist(*key), sites.leaf(*key))}
        # A session that was left open on a finished or parked issue works on nothing.
        self.holding = sorted((s for s in sessions if s.session.state != "idle"
                               or self.issue_of(s).status not in (FINISHED, PARKED)), key=self.rank)
        self.live = [s for s in self.holding if _current(machines[s.machine])]

    def issue_of(self, session) -> IssueState:
        return self.by_key[session.session.site, session.session.issue]

    def rank(self, session):
        return (SESSION_ORDER.index(session.session.state), self.place[session.session.site, session.session.issue])

    def on(self) -> IssueState | None:
        for session in self.live or self.holding:
            return self.issue_of(session)
        return next((issue for issue in self.issues if issue.status == IN_PROGRESS and not issue.held_back), None)

    def next(self) -> IssueState | None:
        if not _current(self.machines.get(self.lane.machine)):
            return None  # its files there were not read, or a session may already be on it
        held = {(s.session.site, s.session.issue) for s in self.holding}
        return next((issue for key, issue in self.by_key.items() if issue.status != FINISHED
                     and not issue.held_back and issue.has_leaf and issue.stuck is None and issue.not_known is None
                     and key not in self.outside and key not in held and not issue.waits_for), None)

    def state(self, lacking) -> LaneState:
        on, following = self.on(), self.next()
        return LaneState(
            self.lane.name, self.lane.machine, on and IssueRef(on.site, on.issue),
            following and NextIssue(following.site, following.issue, following.status, lacking[following.site]),
            self.issues, self.sessions)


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
    recorded, lacking = _recorded(machines, last_read, {site for site, _ in lane_of})
    sites, lanes = _Sites(sites, records), []
    for i, lane in enumerate(plan.lanes):
        issues = tuple(_issue(lane, planned, machines.get(lane.machine), sites, recorded, lane_of)
                       for planned in lane.issues)
        lanes.append(_Lane(lane, machines, sites, issues, tuple(placed.get(i, ()))).state(lacking))
    return LaneBoard(tuple(lanes), tuple(placed.get(None, ())))
