"""Each lane's state, the issue it is on and the next one (#286).

    decide_lanes(plan, records, machines, reference, last_read=..., sites=...) -> LaneBoard

The lane board (gantry/lane_board.py) and the Do list (#296) both ask here whether a lane needs the operator, so that they
agree. It is pure: it opens no file, reads no clock and changes nothing it is given. docs/lane-board.md states
the rules. Text comes back as it was written: a page that shows it escapes it.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from gantry.actuals import leaf_issues
from gantry.deps import classify, inside, issue_holders, open_sources, passed_over, refs
from gantry.devagent_records import (MERGE_ACCEPTED_RULE, MERGE_STEP, QUESTION, WAITING_GLYPH, StuckMarker, is_parked,
                                     last_merge_wait, stuck_kind)
from gantry.lane_plan import Lane, LaneIssue
from gantry.live_snapshot import PARTS, READ, Session, lists_sessions
from gantry.model import Row

UNKNOWN, NEEDS_YOU, WORKING, WAITING = "unknown", "needs_you", "working", "waiting"
IDLE, BLOCKED, EMPTY = "idle", "blocked", "empty"
STATES = (UNKNOWN, NEEDS_YOU, WORKING, WAITING, IDLE, BLOCKED, EMPTY)
# What needs the operator, the first thing first: a held question, another STUCK file, a session that asks, one
# that stopped, one that stopped at a phase break, a merge (or its gate to settle), a merge step to run again.
STUCK, ASKED, STOPPED, PHASE_BREAK = "stuck", "asked", "stopped", "phase_break"
MERGE, MERGE_AGAIN = "merge", "merge_again"
NEEDS = (QUESTION, STUCK, ASKED, STOPPED, PHASE_BREAK, MERGE, MERGE_AGAIN)
NEW, IN_PROGRESS, PARKED, FINISHED = "new", "in_progress", "parked", "finished"
STATUSES = (NEW, IN_PROGRESS, PARKED, FINISHED)

# Which session a lane is on, when several hold an issue: the first of these states.
SESSION_ORDER = ("working", "waiting_on_job", "needs_operator", "idle", "unknown")
BUSY = ("working", "waiting_on_job", "unknown")  # the states of a session that is, or may be, at work
STARTED_STATES = frozenset({"in_progress", "stuck", "blocked_external"})  # Leaf.state of a leaf that was started

MERGE_GATE = "gate"  # the rule of a merge gate: a check that only the operator can make before the merge
PERSON_RULES = frozenset({"2", "5", "6", "8", MERGE_GATE})  # the merge step's rules that wait for a person
MERGE_RULES = PERSON_RULES | {"7", "12", "13", "16", MERGE_ACCEPTED_RULE, "read"}  # every rule that Gantry knows
MERGE_AGAIN_AFTER = timedelta(minutes=30)  # devagent does not check again by itself

NO_SNAPSHOT_WHY = "{machine} gives no current snapshot: {reason}"
NO_SESSIONS_WHY = "{machine} could not read its sessions: {reason}"
NOT_CONFIGURED = "it is not one of the machines"
SESSION_WHY = "what the session {session} on {issue} is doing is not known"
RECORDS_WHY = "the records of {issue} are not known: {why}"
INCOMPLETE_WHY = "some entries of this lane could not be read from the lane plan"
NEED_WHY = {
    QUESTION: "{issue} holds a question for you",
    STUCK: "{issue} is stuck",
    ASKED: "the session on {issue} waits for you",
    STOPPED: "the session on {issue} stopped, and the issue is not finished",
    PHASE_BREAK: "the session on {issue} stopped at a phase break",
    MERGE: "{issue} has a pull request that waits for you (rule {rule})",
    MERGE_AGAIN: "{issue} has waited at its merge step for 30 minutes or more, and nothing checks again by itself: "
                 "run the step again",
}
GATE_WHY = "{issue} has a merge gate that is open or cannot be read, and only you can settle it"  # MERGE, by MERGE_GATE
WORKING_WHY = {"working": "a session is working on {issue}",
               "waiting_on_job": "a session on {issue} waits for its own background job"}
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
    past: bool  # from a snapshot that is old, or the last one read, for what the machine does not give now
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
class Need:
    """One thing that needs the operator."""

    kind: str  # one of NEEDS
    site: str
    issue: str
    machine: str | None  # where to act; None when only the planning copy says so
    since: datetime | None  # aware
    past: bool  # from an old snapshot: it does not decide the state
    rule: str | None  # the merge step's rule, for MERGE and MERGE_AGAIN; None too when it cannot be read


@dataclass(frozen=True)
class LaneMachine:
    """A machine that a lane runs on."""

    machine: str
    silent: str | None  # why it does not say what its sessions do now; None when it does


@dataclass(frozen=True)
class LaneState:
    name: str
    machine: str
    state: str  # one of STATES
    reason: str  # one line, but for what it quotes
    since: datetime | None  # aware
    on: IssueRef | None  # the issue its session works on, or else the first one that was started
    next: NextIssue | None
    needs: tuple[Need, ...]  # in the order of NEEDS, then of the lane
    issues: tuple[IssueState, ...]  # in the plan's order
    sessions: tuple[LaneSession, ...]  # by machine, then in the snapshot's order
    rests_on: tuple[str, ...]  # the machines whose snapshots gave the state
    # Those of its live sessions; else the silent ones that its state needs; else its own. Never empty.
    runs_on: tuple[LaneMachine, ...]


@dataclass(frozen=True)
class LooseIssue:
    """An issue that is in no lane, with what about it needs the operator: by the rules of a lane."""

    issue: IssueState
    needs: tuple[Need, ...]  # in the order of NEEDS
    sessions: tuple[LaneSession, ...]  # those on it; the board's `sessions` have them too


@dataclass(frozen=True)
class LaneBoard:
    lanes: tuple[LaneState, ...]  # in the plan's order
    sessions: tuple[LaneSession, ...]  # those whose issue is not known or in no lane
    loose: tuple[LooseIssue, ...]  # by site, then by issue: those of the sites that have records or a session


# --- what the machines say --------------------------------------------------------------------


def _sessions(machines, last_read):
    """Every session. The last snapshot read completes a list that the current one lacks or has in part."""
    for name, result in machines.items():
        snapshot, last = result.snapshot, last_read.get(name)
        listed = () if snapshot is None else snapshot.sessions
        for session in listed:
            yield LaneSession(name, snapshot.taken_at, result.status != READ, session)
        if last not in (None, snapshot) and (snapshot is None or not lists_sessions(snapshot)):
            ids = {session.id for session in listed} - {None}
            yield from (LaneSession(name, last.taken_at, True, one) for one in last.sessions if one.id not in ids)


def _may_concern(part, site) -> bool:
    """Whether an unread part of a kind that this reader does not know may be about the site."""
    return part.part not in PARTS and part.site in (None, site)


def _covers(snapshot, site) -> bool | None:
    """Whether the snapshot holds the site's recorded dependencies; None when it could not be read, or when the
    machine could not tell."""
    for part in snapshot.not_read:
        if _may_concern(part, site) or part.part == "dependencies" and part.site == site:
            return None
        if part.part == "state" and part.site == site and site not in snapshot.projects:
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
            if snapshot is None:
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
    return result is not None and result.status == READ and lists_sessions(result.snapshot)


def _hidden(result, site, issue) -> str | None:
    """Why the machine may have files of the issue that its current snapshot does not show, or None."""
    if result is None or result.status != READ:
        return None  # the lane's state says so
    snapshot = result.snapshot
    if any(record.issue == issue and record.site == site for record in snapshot.issues):
        return None
    for part in snapshot.not_read:
        if part.part == "state" and part.site == site or _may_concern(part, site) and part.issue in (None, issue):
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
        self.leaves = {name: leaf_issues(data) for name, data in self.data.items()}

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
            elif ref.site == site and leaf is not None and passed_over(leaf, source, holder):
                continue
            elif isinstance(holder, Row):
                yield from ((ref.raw, ref.site, one.issue) for one in self.data[ref.site].leaves
                            if inside(one, holder) and not self.finished(ref.site, one.issue, one))
            elif not self.finished(ref.site, ref.issue, holder):
                yield ref.raw, ref.site, ref.issue


def _not_known(record, results, site, issue) -> str | None:
    """Why the issue's records are not known: what its record says, else the first of the machines' `results`."""
    if record is not None and record.unknown:
        # A machine's reason first: a planning copy that was not read is no fault when a machine's was.
        return min(record.not_read, key=lambda part: part.source.machine is None).reason
    if record is not None and record.source.past:
        return PAST_WHY.format(machine=record.source.machine)
    return next(filter(None, (_hidden(result, site, issue) for result in results)), None)


def _judges(lane, machines, sessions) -> list:
    """What the machines gave that say whether an issue's records are known: the lane's own machine or, for an issue
    in no lane, those of its `sessions`."""
    names = [lane.machine] if lane.machine is not None else dict.fromkeys(one.machine for one in sessions)
    return [machines.get(name) for name in names]


def shown_issue(lane, site, issue) -> str:
    """An issue's name in a lane: with its site, unless that is the lane's only one."""
    return issue if lane.sites == (site,) else f"{site}:{issue}"


def stuck_need(marker) -> str:
    """The need that a STUCK marker is: a held question, or another stop."""
    return QUESTION if stuck_kind(marker) == QUESTION else STUCK


def _issue(lane, planned, results, sites, recorded, lane_of) -> IssueState:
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
        shown = entry if target[1] is None else shown_issue(lane, *target)
        wait = Wait(shown, *target, lane_of.get(tuple(target)))
        waits.setdefault(wait.text, wait)
    stuck = None if record is None else record.stuck
    return IssueState(site, issue, status, planned.held_back, leaf is not None,
                      None if finished else _not_known(record, results, site, issue),
                      stuck, stuck is not None and record.source.past, tuple(waits.values()))


# --- a lane -----------------------------------------------------------------------------------


def _blocked_outside(state, checklist, leaf) -> bool:
    """Whether the issue waits for something that is not an issue. A held question also leaves its step waiting."""
    if checklist is None:
        return leaf is not None and leaf.state == "blocked_external"
    return (checklist.next_step is not None and checklist.next_step.glyph == WAITING_GLYPH
            and not (state.stuck is not None and stuck_need(state.stuck) == QUESTION))


class _Lane:
    """One lane while its state is worked out. An issue in no lane is the one issue of a lane that has no machine and
    no index: only its needs are asked for."""

    def __init__(self, lane, index, machines, last_read, sites, issues, sessions):
        self.lane, self.index, self.machines, self.last_read = lane, index, machines, last_read
        self.records, self.issues, self.sessions = sites.records, issues, sessions
        self.by_key = {(issue.site, issue.issue): issue for issue in issues}
        self.place = {key: i for i, key in enumerate(self.by_key)}
        self.open = {key: issue for key, issue in self.by_key.items() if issue.status != FINISHED}
        self.outside = {key for key, issue in self.open.items()
                        if _blocked_outside(issue, sites.checklist(*key), sites.leaf(*key))}
        self.merges = {}  # {key: (rule, since)}
        for key in self.outside:
            checklist, record = sites.checklist(*key), self.records.get(key)
            if checklist is not None and checklist.next_step.name == MERGE_STEP:
                rule, at = last_merge_wait(record.log)
                self.merges[key] = rule, record.source.aware(at)
        # A session that was left open on a finished or parked issue works on nothing.
        self.holding = sorted((s for s in sessions if s.session.state != "idle"
                               or self.by_key[self.key(s)].status not in (FINISHED, PARKED)),
                              key=lambda s: (SESSION_ORDER.index(s.session.state), self.place[self.key(s)]))
        self.live = [s for s in self.holding if _current(machines[s.machine])]
        # The sessions that say what the lane does: a current one before all that are not.
        self.telling = self.live or self.holding
        self.now = [s for s in self.holding if not s.past]  # the live ones, and those in a list read in part

    @staticmethod
    def key(session):
        return session.session.site, session.session.issue

    def name(self, key, machine=None) -> str:
        shown = shown_issue(self.lane, *key)
        return shown if machine in (None, self.lane.machine) else f"{shown} (on {machine})"

    def other_lanes(self, issue) -> list[Wait]:
        return [wait for wait in issue.waits_for if wait.lane not in (None, self.index)]

    def on(self):
        """The key of the issue the lane is on, or None."""
        if self.telling:
            return self.key(self.telling[0])
        return next((key for key, issue in self.open.items() if issue.status == IN_PROGRESS and not issue.held_back),
                    None)

    def next(self) -> IssueState | None:
        if not _current(self.machines.get(self.lane.machine)):
            return None  # its files there were not read, or a session may already be on it
        held = set(map(self.key, self.holding))
        return next((issue for key, issue in self.open.items()
                     if self.bar(key, issue) is None and issue.not_known is None and key not in held), None)

    # What needs the operator.

    def known(self, one) -> bool:
        """Whether the records of a session's issue are known, as far as that session goes."""
        key = self.key(one)
        return _not_known(self.records.get(key), _judges(self.lane, self.machines, [one]), *key) is None

    def carried_on(self, one) -> bool:
        """Whether another session carried on what `one` stopped at a phase break. The lane's live sessions say; with
        none, what is past does not end a break that is known now."""
        telling = self.live or (self.holding if one.past else self.now)
        return any(s.session.state in BUSY and self.key(s) == self.key(one) for s in telling)

    def needs(self, reference) -> tuple[Need, ...]:
        found = [*self.record_needs(reference), *self.session_needs()]
        # What is less current does not hide that a session has stopped.
        for sessions in (self.live, self.now, self.holding):
            # One thing to do for an issue, not two; and an issue that waits, or that another session is on, has
            # not stopped.
            told = {(need.site, need.issue) for need in found if sessions is self.holding or not need.past}
            told |= self.outside | {self.key(s) for s in sessions if s.session.state != "idle"}
            for one in sessions:
                key = self.key(one)
                if (one.session.state == "idle" and key not in told and self.known(one)
                        and not self.other_lanes(self.open[key])):
                    told.add(key)
                    found.append(Need(STOPPED, *key, one.machine, one.session.since, one.past, None))
        return tuple(sorted(found, key=lambda need: (NEEDS.index(need.kind), self.place[need.site, need.issue])))

    def record_needs(self, reference):
        busy = any(s.session.state in BUSY for s in self.now or self.holding)
        for key, issue in self.open.items():
            if issue.stuck is not None:
                kind = stuck_need(issue.stuck)
                if kind == QUESTION or issue.status != PARKED and not issue.held_back:
                    source = self.records[key].source
                    yield Need(kind, *key, source.machine, source.aware(issue.stuck.created), source.past, None)
            if key in self.merges:
                (rule, at), source = self.merges[key], self.records[key].source
                if rule in PERSON_RULES:
                    yield Need(MERGE, *key, source.machine, at, source.past, rule)
                elif (at is not None and reference - at >= MERGE_AGAIN_AFTER and not busy
                      and not self.other_lanes(issue)):
                    yield Need(MERGE_AGAIN, *key, source.machine, at, source.past, rule)

    def session_needs(self):
        for one in self.sessions:
            session, key = one.session, self.key(one)
            asks = session.state == "needs_operator"
            if (session.stopped_before is not None and self.by_key[key].status not in (FINISHED, PARKED)
                    and (session.state == "idle" or asks and not session.waiting_for)):
                if not self.carried_on(one):
                    yield Need(PHASE_BREAK, *key, one.machine, session.since, one.past, None)
            elif asks:
                yield Need(ASKED, *key, one.machine, session.since, one.past, None)

    # The state.

    def silent(self) -> list[str]:
        """The machines that the lane's state needs and that do not say what their sessions do now."""
        if self.live:
            return []
        asked = dict.fromkeys([self.lane.machine, *(s.machine for s in self.holding)])
        return [name for name in asked if not _current(self.machines.get(name))]

    def silence(self, name):
        """(reason, since) for a machine that is silent."""
        result = self.machines.get(name)
        if result is None:
            return NO_SNAPSHOT_WHY.format(machine=name, reason=NOT_CONFIGURED), None
        now, last = result.snapshot, self.last_read.get(name)
        if result.status != READ:
            snapshot = now or last
            return NO_SNAPSHOT_WHY.format(machine=name, reason=result.reason), snapshot and snapshot.taken_at
        why = next(part.reason for part in now.not_read if part.part == "sessions")
        return NO_SESSIONS_WHY.format(machine=name, reason=why), (last or now).taken_at

    def not_known(self):
        """(reason, since) for the first session or issue that is not known, or None."""
        for one in self.live:
            if one.session.state == "unknown":
                shown = one.session.name or one.session.id or "with no name"
                return SESSION_WHY.format(session=shown, issue=self.name(self.key(one), one.machine)), one.session.since
        for key, issue in self.open.items():
            if issue.not_known is not None:
                return RECORDS_WHY.format(issue=self.name(key), why=issue.not_known), None
        return None

    def waiting(self, on):
        """(reason, since) when the issue the lane is on waits, or None."""
        if on not in self.open:
            return None
        name = self.name(on, self.live[0].machine if self.live else None)
        others = self.other_lanes(self.open[on])
        if others:
            return f"{name} waits for {', '.join(wait.text for wait in others)} in another lane", None
        if on in self.merges:
            rule, at = self.merges[on]
            return (f"{name} waits at its merge step" + (f" (rule {rule})" if rule else "")
                    + ("" if at else "; for how long is not known")), at
        return (f"{name} is blocked outside", None) if on in self.outside else None

    def blocked(self) -> str:
        if all(issue.held_back for issue in self.open.values()):
            return "every open issue is held back"
        return "; ".join(f"{self.name(key)} {self.bar(key, issue)}" for key, issue in self.open.items())

    def bar(self, key, issue) -> str | None:
        """Why the issue could not start, or None. A session that holds it is another reason, but then the lane is
        never blocked."""
        if issue.held_back:
            return "is held back"
        if issue.stuck is not None:
            return "has a STUCK file"
        if not issue.has_leaf:
            return "has no leaf"
        if issue.waits_for:
            return "waits for " + ", ".join(wait.text for wait in issue.waits_for)
        return "is blocked outside" if key in self.outside else None

    def state(self, on, following, need, silent):
        """(state, reason, since): the first that applies. `need` is the first that is not past."""
        if silent:
            return UNKNOWN, *self.silence(silent[0])
        if need:
            name = self.name((need.site, need.issue), need.machine)
            why = GATE_WHY if need.rule == MERGE_GATE else NEED_WHY[need.kind]
            return NEEDS_YOU, why.format(issue=name, rule=need.rule), need.since
        for one in self.live:
            if one.session.state in WORKING_WHY:
                reason = WORKING_WHY[one.session.state].format(issue=self.name(self.key(one), one.machine))
                job = one.session.job_started if one.session.state == "waiting_on_job" else None
                return WORKING, reason, job or one.session.since
        found = self.not_known()
        if found:
            return UNKNOWN, *found
        found = self.waiting(on)
        if found:
            return WAITING, *found
        since = max((s.session.since for s in self.sessions if s.session.since is not None), default=None)
        if following:
            could = "start" if following.status == NEW else "go on"
            name = self.name((following.site, following.issue))
            return IDLE, f"no session is working, and {name} could {could}", since
        if not self.lane.complete:
            return UNKNOWN, INCOMPLETE_WHY, None
        if self.open:
            return BLOCKED, self.blocked(), since
        return EMPTY, "the lane has no open issue", since

    def rests_on(self, state, need, silent, runs_on) -> tuple[str, ...]:
        """The machines whose snapshots gave the state: when one of them gets old, it may no longer hold."""
        names = {one.machine for one in runs_on}
        if state == NEEDS_YOU:
            names.add(need.machine)
        elif state != WORKING and not silent:
            names |= {self.records[key].source.machine for key in self.open
                      if key in self.records and self.records[key].source is not None}
        return tuple(name for name in dict.fromkeys([*self.machines, self.lane.machine]) if name in names)

    def runs_on(self, silent) -> tuple[LaneMachine, ...]:
        """The machines whose health is the lane's. `rests_on` also names those that only hold a copy of files."""
        if silent:
            return tuple(LaneMachine(name, self.silence(name)[0]) for name in silent)
        names = dict.fromkeys(one.machine for one in self.live) or (self.lane.machine,)
        return tuple(LaneMachine(name, None) for name in names)

    def decide(self, reference, lacking) -> LaneState:
        on, following, needs = self.on(), self.next(), self.needs(reference)
        need, silent = next((need for need in needs if not need.past), None), self.silent()
        runs_on, (state, reason, since) = self.runs_on(silent), self.state(on, following, need, silent)
        return LaneState(
            self.lane.name, self.lane.machine, state, reason, since, on and IssueRef(*on),
            following and NextIssue(following.site, following.issue, following.status, lacking[following.site]),
            needs, self.issues, self.sessions, self.rests_on(state, need, silent, runs_on), runs_on)


# --- the board --------------------------------------------------------------------------------


def decide_lanes(plan, records, machines, reference, *, last_read, sites) -> LaneBoard:
    """The state of every lane of `plan` at `reference`, an aware time.

    `records` is what live_records.prefer_records gives and `machines` what live_snapshot.read_machines gives.
    `last_read` is {machine: Snapshot}, the last one from each that could read its sessions; it completes what the
    machine does not give now. `sites` is {site: SiteData}, None for a site that was not built."""
    if reference.utcoffset() is None:
        raise ValueError("reference must be an aware time")
    lane_of = {}
    for i, lane in enumerate(plan.lanes):
        for planned in lane.issues:
            lane_of.setdefault((planned.site, planned.issue), i)
    placed, loose = {}, {key: [] for key in records}
    for session in _sessions(machines, last_read):
        key = session.session.site, session.session.issue
        placed.setdefault(lane_of.get(key), []).append(session)
        loose.setdefault(key, []).append(session)
    loose = {key: tuple(found) for key, found in loose.items()
             if key not in lane_of and key[0] in sites and key[1] is not None}
    recorded, lacking = _recorded(machines, last_read, {site for site, _ in [*lane_of, *loose]})
    sites, lanes = _Sites(sites, records), []
    for i, lane in enumerate(plan.lanes):
        results = _judges(lane, machines, ())
        issues = tuple(_issue(lane, planned, results, sites, recorded, lane_of) for planned in lane.issues)
        one = _Lane(lane, i, machines, last_read, sites, issues, tuple(placed.get(i, ())))
        lanes.append(one.decide(reference, lacking))
    return LaneBoard(tuple(lanes), tuple(placed.get(None, ())), tuple(
        _loose(key, loose[key], machines, last_read, sites, recorded, lane_of, reference) for key in sorted(loose)))


def _loose(key, sessions, machines, last_read, sites, recorded, lane_of, reference) -> LooseIssue:
    site, issue = key
    planned = LaneIssue(site, issue, held_back=False, note=None, leaf=None, unmatched=None)
    lane = Lane("", None, (site,), (planned,), complete=True)
    state = _issue(lane, planned, _judges(lane, machines, sessions), sites, recorded, lane_of)
    needs = _Lane(lane, None, machines, last_read, sites, (state,), sessions).needs(reference)
    return LooseIssue(state, needs, sessions)
