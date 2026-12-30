"""The live snapshot: one machine described at one moment (#278).

    read_snapshot(data, machine, reference, sites=..., max_age_seconds=...) -> MachineSnapshot
    read_machines(config, roots, sites, reference, answers=...) -> {machine: MachineSnapshot}

read_snapshot turns the bytes of one snapshot into a result with a status. It
takes bytes, not a path, so a snapshot fetched from a machine reads like a
file. It never raises on any bytes. read_machines reads the file of every
`[machine.<name>]` table that names one, under the run's roots only. For a
machine with an address it reads the answer its caller fetched
(gantry/live_fetch.py, #282); this module fetches nothing, so a build that
imports it cannot. Neither function reads a clock: the reference time is
passed. docs/live-snapshot.md is the format's contract. The lane board
(gantry/lane_board.py) reads them in a build; gantry/snapshot_writer.py writes
the format (#279).

Every string comes back exactly as the snapshot holds it, markup, control
characters and lone surrogates included: a page that shows one escapes it.
"""

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from gantry.config import describe
from gantry.roots import UNREAD_REASONS, Unread, read_utf8_bytes_confined
from gantry.strict_json import NotJson, RepeatedKey, loads

SNAPSHOT_VERSION = 1
MAX_BYTES = 8 * 1024 * 1024

# What a session is doing. A closed list: a new state needs a new snapshot_version.
STATES = ("working", "needs_operator", "waiting_on_job", "idle", "unknown")
# What a machine may say it could not read -> the keys that say whose. An open
# list: a part this reader does not know is kept, since it still means "not read".
PARTS = {
    "sessions": (),
    "state": ("site",),
    "dependencies": ("site",),
    "checklist": ("site", "issue"),
    "stuck": ("site", "issue"),
    "stopped_before": ("site",),
    "transcripts": (),
}
# The parts that are an issue's own record: an issue cannot be listed and lack one.
RECORD_PARTS = ("checklist", "stuck")
# The parts that are about sessions alone: with one of them, every issue's record is still there.
HIDE_NO_RECORD = ("stopped_before", "transcripts")

READ, OLD, UNREADABLE, UNKNOWN_VERSION, MISSING = "read", "old", "unreadable", "unknown_version", "missing"
STATUSES = (READ, OLD, UNREADABLE, UNKNOWN_VERSION, MISSING)

# The reason of a missing machine that has an address: a build asks nobody (#282).
BY_SERVER = "not read by a build"
NO_ANSWER = "no answer"  # a fetch's reason for it: docs/live-snapshot.md, "Fetching one"

LABEL = "the snapshot"
NOT_JSON = "the snapshot is not valid JSON: {reason}"
REPEATED = "the snapshot uses a key twice in one object"
SHAPE = "the snapshot does not have the format's shape: {where}: {problem}"
VERSION = "the snapshot has snapshot_version {found}; this Gantry reads {version}"
OTHER_MACHINE = "the snapshot names another machine than '{machine}'"
CLOCK = ("the snapshot was taken {n} seconds after the reference time: check the clock of the machine and of the "
         "computer Gantry runs on")
TOO_OLD = "the snapshot was taken {n} seconds before the reference time; the limit is {limit}"

# Used with fullmatch. The hour is bounded because newer Pythons read 24:00 and older ones refuse it.
TIME_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]Z")


def time_text(at: datetime) -> str:
    """An aware time as the format writes it. Not by strftime: its %Y does not pad an early year on every
    Python. OverflowError when UTC cannot hold it."""
    return at.astimezone(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") + "Z"


@dataclass(frozen=True)
class StoppedBefore:
    """The step before which a session's devagent chain stopped at a phase break."""

    step: int
    name: str


@dataclass(frozen=True)
class Session:
    """One Claude session. None means "not known", in every field."""

    state: str  # one of STATES
    id: str | None = None
    name: str | None = None
    waiting_for: str | None = None
    since: datetime | None = None
    job_started: datetime | None = None
    site: str | None = None
    issue: str | None = None  # never without a site
    last_activity: datetime | None = None
    last_said: str | None = None
    stopped_before: StoppedBefore | None = None


@dataclass(frozen=True)
class IssueRecord:
    """An issue's checklist and STUCK file, exactly as on disk and read together; None: no such file."""

    site: str
    issue: str
    checklist: str | None
    stuck: str | None


@dataclass(frozen=True)
class Dependency:
    """What an issue waits for: `<issue>` of its own site, or `<project>:<issue>`, as written."""

    site: str
    issue: str
    depends_on: tuple[str, ...]


@dataclass(frozen=True)
class NotRead:
    """A part the machine could not read: one of PARTS, or a name this reader does not know."""

    part: str
    reason: str
    site: str | None = None
    issue: str | None = None


@dataclass(frozen=True)
class Snapshot:
    """A snapshot's content, each list in document order. Times are aware, in UTC."""

    machine: str
    taken_at: datetime
    utc_offset_minutes: int
    projects: tuple[str, ...]  # the projects the snapshot covers
    text_left_out: bool  # whether what sessions said was left out
    sessions: tuple[Session, ...]
    issues: tuple[IssueRecord, ...]
    dependencies: tuple[Dependency, ...]
    not_read: tuple[NotRead, ...]
    # Counts, not in the JSON: the sessions reduced to their state and the issues
    # dropped, because this installation does not have their site.
    foreign_sessions: int = 0
    foreign_issues: int = 0


@dataclass(frozen=True)
class MachineSnapshot:
    machine: str  # the configured name
    status: str  # one of STATUSES
    snapshot: Snapshot | None  # set for READ and OLD only
    reason: str | None  # None for READ only; it never quotes the snapshot's text


# --- the shape --------------------------------------------------------------------------------


class _Shape(Exception):
    """A value the format does not allow; `where` holds the format's own names and indexes only."""

    def __init__(self, where, problem):
        super().__init__(where, problem)
        self.where, self.problem = where, problem


def _check(test, problem):
    def convert(value, where):
        if not test(value):
            raise _Shape(where, problem)
        return value
    return convert


def _integer(low, high):
    return _check(lambda value: type(value) is int and low <= value <= high, f"must be an integer from {low} to {high}")


def _time(value, where):
    try:
        if isinstance(value, str) and TIME_RE.fullmatch(value):
            return datetime.fromisoformat(value[:-1]).replace(tzinfo=timezone.utc)
    except ValueError:  # no such date
        pass
    raise _Shape(where, "must be a UTC time as YYYY-MM-DDTHH:MM:SSZ")


def _optional(convert):
    return lambda value, where: None if value is None else convert(value, where)


def _list(convert):
    def convert_all(value, where):
        if not isinstance(value, list):
            raise _Shape(where, "must be a list")
        return tuple(convert(item, f"{where}[{i}]") for i, item in enumerate(value))
    return convert_all


def _record(build, required, optional=None):
    """A converter of an object: {key: converter}, a missing optional key left to `build`'s default."""
    def convert(value, where):
        if not isinstance(value, dict):
            raise _Shape(where, "must be an object")
        found = {}
        for key, convert_one in required.items():
            if key not in value:
                raise _Shape(f"{where}.{key}", "is missing")
            found[key] = convert_one(value[key], f"{where}.{key}")
        for key, convert_one in (optional or {}).items():
            if value.get(key) is not None:
                found[key] = convert_one(value[key], f"{where}.{key}")
        return build(**found)
    return convert


_NAME = _check(lambda value: isinstance(value, str) and value != "", "must be a non-empty string")
_TEXT = _check(lambda value: isinstance(value, str), "must be a string")
_FLAG = _check(lambda value: isinstance(value, bool), "must be true or false")
_STATE = _check(lambda value: isinstance(value, str) and value in STATES, f"must be one of {', '.join(STATES)}")

_SESSION = _record(Session, {"state": _STATE}, {
    "id": _TEXT,
    "name": _TEXT,
    "waiting_for": _TEXT,
    "since": _time,
    "job_started": _time,
    "site": _NAME,
    "issue": _NAME,
    "last_activity": _time,
    "last_said": _TEXT,
    "stopped_before": _record(StoppedBefore, {"step": _integer(1, 99), "name": _TEXT}),
})
_ISSUE = _record(IssueRecord, {
    "site": _NAME, "issue": _NAME, "checklist": _optional(_TEXT), "stuck": _optional(_TEXT)})
_DEPENDENCY = _record(Dependency, {"site": _NAME, "issue": _NAME, "depends_on": _list(_NAME)})
_NOT_READ = _record(NotRead, {"part": _NAME, "reason": _TEXT}, {"site": _NAME, "issue": _NAME})
_SNAPSHOT = _record(Snapshot, {
    "machine": _NAME,
    "taken_at": _time,
    "utc_offset_minutes": _integer(-1439, 1439),
    "projects": _list(_NAME),
    "text_left_out": _FLAG,
    "sessions": _list(_SESSION),
    "issues": _list(_ISSUE),
    "dependencies": _list(_DEPENDENCY),
    "not_read": _list(_NOT_READ),
})


def _once(values, where, what):
    """The values as a set; the first one that comes twice is refused."""
    seen = set()
    for i, value in enumerate(values):
        if value in seen:
            raise _Shape(f"{where}[{i}]", f"repeats an earlier {what}")
        seen.add(value)
    return seen


def _parse(doc) -> Snapshot:
    """The document as a Snapshot, or _Shape for the first thing the format does not allow."""
    snapshot = _SNAPSHOT(doc, "$")
    covered = _once(snapshot.projects, "$.projects", "project")
    listed = _once([(i.site, i.issue) for i in snapshot.issues], "$.issues", "issue")
    _once([(d.site, d.issue) for d in snapshot.dependencies], "$.dependencies", "issue")
    for name in ("sessions", "not_read"):
        for i, record in enumerate(getattr(snapshot, name)):
            if record.issue is not None and record.site is None:
                raise _Shape(f"$.{name}[{i}].site", "is missing, and an issue needs it")
    # The machine left these out on purpose: a snapshot that holds one says more than it was meant to.
    for name in ("sessions", "issues", "dependencies"):
        for i, record in enumerate(getattr(snapshot, name)):
            if record.site is not None and record.site not in covered:
                raise _Shape(f"$.{name}[{i}].site", "is not in $.projects")
    for i, session in enumerate(snapshot.sessions):
        if snapshot.text_left_out and session.last_said is not None:
            raise _Shape(f"$.sessions[{i}].last_said", "is given, and $.text_left_out is true")
    for i, entry in enumerate(snapshot.not_read):
        for key in PARTS.get(entry.part, ()):
            if getattr(entry, key) is None:
                raise _Shape(f"$.not_read[{i}].{key}", "is missing for this part")
        if entry.part in RECORD_PARTS and (entry.site, entry.issue) in listed:
            raise _Shape(f"$.not_read[{i}]", "names an issue that $.issues lists")
    return snapshot


def lists_sessions(snapshot) -> bool:
    """Whether the machine could read its list of sessions."""
    return all(part.part != "sessions" for part in snapshot.not_read)


# --- the installation's sites and the age -----------------------------------------------------


def _own_sites(snapshot, sites) -> Snapshot:
    """The snapshot with a session of another site reduced to its state, and an issue of one dropped."""
    sites = frozenset(sites)

    def foreign(record):
        return record.site is not None and record.site not in sites

    sessions = tuple(Session(s.state) if foreign(s) else s for s in snapshot.sessions)
    issues = tuple(i for i in snapshot.issues if not foreign(i))
    return replace(
        snapshot,
        sessions=sessions,
        issues=issues,
        foreign_sessions=sum(map(foreign, snapshot.sessions)),
        foreign_issues=len(snapshot.issues) - len(issues),
    )


def _whole_seconds(span) -> int:
    """The span in seconds, rounded up, so one past a limit never reads as the limit."""
    return -(-span // timedelta(seconds=1))


# --- the reader -------------------------------------------------------------------------------


def _sentence(unread) -> str:
    return UNREAD_REASONS[unread.kind].format(label=LABEL, detail=unread.detail)


def read_snapshot(data: bytes, machine: str, reference: datetime, *, sites, max_age_seconds) -> MachineSnapshot:
    """One machine's snapshot from its bytes; the first check that fails decides the status.

    `machine` is the configured name, `reference` the aware time that ages are
    measured from, and `sites` the names of the installation's sites."""
    if reference.utcoffset() is None:
        raise ValueError("reference must be an aware time")

    def result(status, reason, snapshot=None):
        return MachineSnapshot(machine, status, snapshot, reason)

    if len(data) > MAX_BYTES:
        return result(UNREADABLE, _sentence(Unread("too_large", MAX_BYTES)))
    try:
        data.decode("utf-8")  # first, so a fetched snapshot and a file have one sentence for it
        doc = loads(data)
        if not isinstance(doc, dict):
            raise _Shape("$", "must be an object")
        if "snapshot_version" not in doc:
            raise _Shape("$.snapshot_version", "is missing")
        version = doc["snapshot_version"]
        if type(version) is not int:
            raise _Shape("$.snapshot_version", "must be an integer")
        if version != SNAPSHOT_VERSION:
            return result(UNKNOWN_VERSION, VERSION.format(found=describe(version), version=SNAPSHOT_VERSION))
        snapshot = _parse(doc)
    except UnicodeDecodeError as e:
        return result(UNREADABLE, _sentence(Unread("not_utf8", e.start)))
    except NotJson as e:
        return result(UNREADABLE, NOT_JSON.format(reason=e.reason))
    except RepeatedKey:
        return result(UNREADABLE, REPEATED)
    except _Shape as e:
        return result(UNREADABLE, SHAPE.format(where=e.where, problem=e.problem))
    if snapshot.machine != machine:
        return result(UNREADABLE, OTHER_MACHINE.format(machine=machine))
    # taken_at is in UTC, so this is the true age whatever zone the reference is in.
    age, limit = reference - snapshot.taken_at, timedelta(seconds=max_age_seconds)
    if -age > limit:
        return result(UNREADABLE, CLOCK.format(n=_whole_seconds(-age)))
    snapshot = _own_sites(snapshot, sites)
    if age > limit:
        return result(OLD, TOO_OLD.format(n=_whole_seconds(age), limit=max_age_seconds), snapshot)
    return result(READ, None, snapshot)


def read_machines(config, roots, sites, reference, *, answers) -> dict[str, MachineSnapshot]:
    """Every configured machine's result, in config order; one machine's fault never hides another.

    `answers` is what live_fetch.fetch_machines gave, {machine: (bytes, None) or (None, reason)}, and holds every
    machine with a `url`. A build passes None: it asks nobody. The caller takes `reference` after the fetch, so a
    snapshot made while it was fetched is not in the future."""
    sites, results = frozenset(sites), {}
    for name, machine in config.machines.items():
        status = MISSING
        if machine.url is not None:
            data, reason = (None, BY_SERVER) if answers is None else answers[name]
        else:
            data, unread = read_utf8_bytes_confined(roots, machine.file, key=f"machine.{name}.file", limit=MAX_BYTES)
            if unread is not None:
                reason = _sentence(unread)
                status = MISSING if unread.kind == "missing" else UNREADABLE
        if data is None:
            results[name] = MachineSnapshot(name, status, None, reason)
        else:
            results[name] = read_snapshot(data, name, reference, sites=sites,
                                          max_age_seconds=config.live.max_age_seconds)
    return results
