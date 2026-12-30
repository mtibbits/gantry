"""Which copy of an issue's checklist and STUCK file counts (#285).

    prefer_records(planning, machines, last_read=..., sites=...) -> {(site, issue): LiveRecords}

An issue's two files exist on the machine where the work runs, and in the planning repository as of the last
push. For each issue this picks one copy, uses it whole, and names every other one. The checklist's log says
which copy is newer, since devagent only adds to it: never a file time, and never a snapshot's time.

It is pure: it opens no file, reads no clock and changes nothing it is given. Only the lane board uses it.
docs/live-snapshot.md states the rules. Text comes back as it was written: a page that shows it escapes it.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from gantry.devagent_records import ChecklistState, LogEntry, StuckMarker, read_checklist, read_log, read_stuck
from gantry.live_snapshot import HIDE_NO_RECORD, READ, RECORD_PARTS, IssueRecord, NotRead

# Why a copy is not the one used, against the one that is: its log holds less, or the same, or each log has
# an entry the other lacks, or one of its files could not be read.
OLDER, SAME_LOG, PARTED, NOT_READ = "older", "same_log", "parted", "not_read"
WHYS = (OLDER, SAME_LOG, PARTED, NOT_READ)

# The reason for an issue that a session works on and its snapshot neither lists nor names as not read.
NOT_LISTED = "a session works on the issue, and the snapshot does not list it"

# A longer checklist, in characters, is not compared: two hostile logs of 4 MB took 10 to 28 seconds (#285). The
# longest real one seen had 31 KB.
MAX_CHECKLIST = 262_144
TOO_LARGE = "the checklist is too large to compare"

# Logs give local times with no zone, so two that are closer than this cannot be put in order by them.
ZONES_APART = timedelta(days=1)


@dataclass(frozen=True)
class PlanningRecords:
    """The planning repository's copies. An issue that `not_read` names may be in `issues` too, with the file
    that was read."""

    taken_at: datetime  # aware: when the repository was last read, never a file's time
    issues: tuple[IssueRecord, ...]
    not_read: tuple[NotRead, ...]


@dataclass(frozen=True)
class Source:
    """Where a copy came from."""

    machine: str | None  # None: the planning repository
    taken_at: datetime
    utc_offset_minutes: int | None  # the zone of the log's times; None for the planning copy, which has no record of it
    past: bool  # from a snapshot that is old, or the last one read from a machine that gives none now

    def aware(self, at) -> datetime | None:
        """A time from this copy. One with no zone is local to the machine; the planning copy's zone is not known."""
        if at is None or at.utcoffset() is not None:
            return at
        if self.utc_offset_minutes is None:
            return None
        return at.replace(tzinfo=timezone(timedelta(minutes=self.utc_offset_minutes)))


@dataclass(frozen=True)
class PartNotRead:
    source: Source
    part: str | None  # "checklist" or "stuck"; None when the snapshot only shows that it lacks the issue
    reason: str  # the source's own text


@dataclass(frozen=True)
class UnusedCopy:
    source: Source
    why: str  # one of WHYS
    stuck: StuckMarker | None  # its STUCK file, which holds nothing


@dataclass(frozen=True)
class LiveRecords:
    """One issue. The checklist, the log and the STUCK marker all come from `source`."""

    source: Source | None  # None: no copy could be read whole
    checklist: ChecklistState | None  # None: no such file
    log: tuple[LogEntry, ...]
    stuck: StuckMarker | None
    left_over: StuckMarker | None  # a marker that only the planning copy has, and that no machine has any more
    unused: tuple[UnusedCopy, ...]
    not_read: tuple[PartNotRead, ...]

    @property
    def conflict(self) -> tuple[UnusedCopy, ...]:
        """The copies that have parted from the one used."""
        return tuple(copy for copy in self.unused if copy.why == PARTED)

    @property
    def unknown(self) -> bool:
        """Whether a copy of this issue's files is known to have gone unread: there is none to use, or a machine
        has one that it could not read. That can be true beside a copy that was read well. It does not say
        whether the machines' lists are complete: their own status and `not_read` do."""
        return self.source is None or any(part.source.machine is not None for part in self.not_read)

    @property
    def unconfirmed(self) -> bool:
        """Whether the planning copy is used where a machine could not read its own."""
        return self.source is not None and self.source.machine is None and self.unknown


@dataclass(frozen=True)
class _Copy:
    source: Source
    checklist: ChecklistState | None
    log: tuple[LogEntry, ...]
    lines: tuple[str, ...]  # the log's lines, which are what is compared
    last: datetime | None  # the time of the last entry that has one
    stuck: StuckMarker | None


def _copy(source, record) -> _Copy:
    log = read_log(record.checklist or "")
    return _Copy(
        source=source,
        checklist=None if record.checklist is None else read_checklist(record.checklist),
        log=log,
        lines=tuple(entry.text for entry in log),
        last=next((entry.at for entry in reversed(log) if entry.at is not None), None),
        stuck=None if record.stuck is None else read_stuck(record.stuck),
    )


def _is_newer(copy, other) -> bool:
    """Whether the copy's log holds every entry of the other's, in order, and more."""
    if len(copy.lines) <= len(other.lines):
        return False
    lines = iter(copy.lines)
    return all(line in lines for line in other.lines)


def _choose(copies) -> _Copy:
    """The copy to use. For two it is the issue's rule; for more, no step depends on their order, but the last
    tie, which the first one wins."""
    left = [copy for copy in copies if not any(_is_newer(other, copy) for other in copies)]
    on_machines = {copy.lines for copy in left if copy.source.machine is not None}
    left = [copy for copy in left if copy.source.machine is not None or copy.lines not in on_machines]
    latest = max((copy.last for copy in left if copy.last is not None), default=None)
    left = [copy for copy in left if copy.last is None or latest - copy.last <= ZONES_APART]
    return max(left, key=lambda copy: (copy.stuck is not None, copy.last or datetime.min,
                                       copy.source.machine is not None, not copy.source.past, copy.source.taken_at))


def _why(copy, used) -> str:
    if copy.lines == used.lines:
        return SAME_LOG
    return OLDER if _is_newer(used, copy) else PARTED


def _sources(planning, machines, last_read):
    """(Source, its issues, its unread parts, its sessions) for the planning copy, then for each machine that has
    a snapshot, by name."""
    yield Source(None, planning.taken_at, None, False), planning.issues, planning.not_read, ()
    for name in sorted(machines):
        result = machines[name]
        snapshot = result.snapshot or last_read.get(name)
        if snapshot is not None:
            source = Source(name, snapshot.taken_at, snapshot.utc_offset_minutes, result.status != READ)
            yield source, snapshot.issues, snapshot.not_read, snapshot.sessions


def _projects_read_in_full(machines) -> frozenset[str]:
    """The projects that every configured machine covers, when each was read now and lacks nothing that could
    hide a STUCK file. With no machine there is none: nobody has said that a STUCK file is gone."""
    if not machines or any(result.status != READ or any(part.part not in HIDE_NO_RECORD
                                                        for part in result.snapshot.not_read)
                           for result in machines.values()):
        return frozenset()
    return frozenset.intersection(*(frozenset(result.snapshot.projects) for result in machines.values()))


def _result(copies, unread, in_full) -> LiveRecords:
    """One issue's result from its copies and its unread parts. `in_full`: every machine was read in full and
    covers its project."""
    lacking = {part.source for part in unread}
    whole = [copy for copy in copies if copy.source not in lacking]
    used = _choose(whole) if whole else None
    unused = tuple(UnusedCopy(copy.source, NOT_READ if copy.source in lacking else _why(copy, used), copy.stuck)
                   for copy in copies if copy is not used)
    if used is None:
        return LiveRecords(None, None, (), None, None, unused, tuple(unread))
    on_a_machine = any(item.source.machine is not None for item in (*copies, *unread))
    stuck, left_over = (None, used.stuck) if in_full and not on_a_machine else (used.stuck, None)
    return LiveRecords(used.source, used.checklist, used.log, stuck, left_over, unused, tuple(unread))


def prefer_records(planning, machines, *, last_read, sites) -> dict[tuple[str, str], LiveRecords]:
    """{(site, issue): LiveRecords}, sorted, for every issue of `sites` that the planning copy or a machine names.

    `machines` is what live_snapshot.read_machines gives. `last_read` is {machine: Snapshot}, the last one that
    was read from each; it counts only for a configured machine that has no snapshot now."""
    if planning.taken_at.utcoffset() is None:
        raise ValueError("planning.taken_at must be an aware time")
    sites, copies, unread = frozenset(sites), {}, {}
    for source, issues, not_read, sessions in _sources(planning, machines, last_read):
        named = set()
        for record in issues:
            if record.site in sites:
                named.add((record.site, record.issue))
                if len(record.checklist or "") > MAX_CHECKLIST:
                    unread.setdefault((record.site, record.issue), []).append(
                        PartNotRead(source, "checklist", TOO_LARGE))
                    record = replace(record, checklist=None)
                copies.setdefault((record.site, record.issue), []).append(_copy(source, record))
        for entry in not_read:
            if entry.site in sites and entry.part in RECORD_PARTS:
                named.add((entry.site, entry.issue))
                part = PartNotRead(source, entry.part, entry.reason)
                unread.setdefault((entry.site, entry.issue), []).append(part)
        for session in sessions:
            key = (session.site, session.issue)
            if session.site in sites and session.issue is not None and key not in named:
                named.add(key)
                unread.setdefault(key, []).append(PartNotRead(source, None, NOT_LISTED))
    in_full = _projects_read_in_full(machines)
    return {key: _result(copies.get(key, ()), unread.get(key, ()), key[0] in in_full)
            for key in sorted(copies.keys() | unread.keys())}
