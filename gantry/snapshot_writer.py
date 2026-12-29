"""One machine's live snapshot, taken and written (#279).

    take_snapshot(projects, machine=..., environ=..., seconds=..., text=..., stop=...) -> Snapshot
    to_json(snapshot) -> bytes

take_snapshot joins claude's list of sessions (gantry.claude_sessions) and what
each one's transcript says (gantry.claude_transcripts) with devagent's records
of the named projects (gantry.devagent_state) and the checklist.md and STUCK
file of each issue in work there. It changes nothing.
What cannot be read is named in the snapshot's `not_read`, and the rest is
kept. A session outside the named projects is a state and nothing else.
docs/live-snapshot.md states the rules, and the format, which
gantry.live_snapshot reads.

`gantry snapshot` ends by its time limit and passes no `stop`. #281 is to be the
first user of `stop`, which ends a snapshot that is being taken.
"""

import json
import os
import re
import time
from dataclasses import dataclass, fields, is_dataclass
from datetime import datetime, timedelta, timezone

from gantry.claude_sessions import list_sessions
from gantry.claude_transcripts import LATE, MISSING, NO_FACTS, NO_FOLDER, Transcripts, facts_of
from gantry.devagent_records import (
    CHECKLIST_FILE,
    FILE_CANNOT_READ,
    FILE_IS_LINK,
    FILE_NOT_FILE,
    FILE_NOT_UTF8,
    FOLDER_CANNOT_READ,
    FOLDER_IS_LINK,
    FOLDER_NOT_DIR,
    PLANNING_CANNOT_LIST,
    PLANNING_MISSING,
    PLANNING_NOT_DIR,
    STUCK_FILE,
    _list,
    _why,
)
from gantry.devagent_state import ISSUE_RE, KEY, RETRY_SECONDS, devagent_home, read_state
from gantry.live_snapshot import SNAPSHOT_VERSION, IssueRecord, NotRead, Session, Snapshot, time_text
from gantry.roots import (
    OutsideRoots,
    entry_confined,
    read_bytes_confined,
)

# Of the time limit: claude's share, counted from the start, and what ending it may
# take after that, never more than a second. Transcripts are read until their share,
# counted from the start too, is over. The rest is left for the issues.
CLAUDE_SHARE, GRACE_SHARE, GRACE_SECONDS = 0.7, 0.1, 1.0
TRANSCRIPT_SHARE = 0.85

SAID_CHARACTERS = 2000  # of a session's last message, its end
SILENT_AFTER = timedelta(hours=3)  # a background job with no word for this long may be gone

MAX_FILE_BYTES = 1024 * 1024
REPLACING_REFUSES = os.name == "nt"  # Windows refuses a file while devagent replaces it
REREADS = 3  # how often a pair that changed while it was read is read again
# An entry of such a name that cannot be looked into may hide a STUCK file.
ISSUE_LIKE_RE = re.compile(r"Issue-.*|.*-[0-9]+")

CHANGED = "changed while it was read"
TIME_LIMIT = "the time limit was reached"
FILE_TOO_LARGE = "{name} is larger than {limit} bytes"
SHARED = "its folder is another project's too"  # one that was not named
NO_TRANSCRIPTS = "Claude Code's folder of transcripts could not be read"
SOME_TRANSCRIPTS = "{bad} of {total} transcripts could not be read"
UNKNOWN_STEP = "the step it stopped before does not have the form Gantry knows"
REASONS = (CHANGED, TIME_LIMIT, FILE_TOO_LARGE, SHARED, NO_TRANSCRIPTS, SOME_TRANSCRIPTS, UNKNOWN_STEP)

# The part of the format each file is.
PARTS = {CHECKLIST_FILE: "checklist", STUCK_FILE: "stuck"}


def _now() -> datetime:
    """The time, with this machine's offset from UTC."""
    return datetime.now().astimezone()


# --- the sessions ---------------------------------------------------------------------------


def _read_transcripts(sessions, environ, late) -> tuple[list, tuple]:
    """([each session's facts], NotReads), read one after another until `late`."""
    transcripts, facts, faults = Transcripts(environ), [], []
    for session in sessions:
        known = None
        ends, fault = transcripts.lines(session.id, late)
        if fault is None:
            known = facts_of(ends, _now(), late)
            fault = LATE if known is None else None
        facts.append(known or NO_FACTS)
        if fault not in (None, MISSING):  # a session that has said nothing has no transcript yet
            faults.append(fault)
    if not faults:
        return facts, ()
    if NO_FOLDER in faults:
        reason = NO_TRANSCRIPTS
    elif LATE in faults:
        reason = TIME_LIMIT
    else:
        reason = SOME_TRANSCRIPTS.format(bad=len(faults), total=len(sessions))
    return facts, (NotRead("transcripts", reason),)


def _doing(found, facts, now) -> tuple[str, datetime | None, datetime | None]:
    """(what the session is doing, since when, when its background job started): the
    table in docs/live-snapshot.md, "What a transcript tells", from the top.

    What claude reports wins. A session is idle only when claude says that it is at
    rest and nothing that was not read could say otherwise."""
    if found.state != "unknown":
        return found.state, None, None
    if facts.asks:
        return "needs_operator", facts.said_at, None
    running = [job for job in facts.jobs if job.heard is not None and now - job.heard <= SILENT_AFTER]
    if running:
        started = min((job.started for job in running if job.started is not None), default=None)
        return "waiting_on_job", facts.said_at, started
    if found.at_rest and (facts.stopped_before is not None or facts.break_dropped):
        return "idle", facts.said_at, None
    if found.at_rest and not facts.jobs and facts.answered and facts.last_line_whole:
        return "idle", facts.said_at, None
    return "unknown", None, None


def _place(found, facts, state) -> tuple[str | None, str | None]:
    """The (project, issue) the session is in, None for what is not known; a project that was not named is none.

    A transcript that names a project that was not named is about that project,
    wherever the session runs. Otherwise an issue that the folder settles stands,
    then the issue the transcript names, then the project of the folder. An issue
    from the start of a transcript may be an old one, so it never takes a session
    out of the folder of a project that was not named."""
    site, issue = state.owner_of(found.cwd)
    if facts.issue is None:
        return site, issue
    if all(project.name != facts.project for project in state.projects):
        return None, None
    if issue is not None:
        return site, issue
    if facts.from_start and state.may_be_others(found.cwd):
        return None, None
    return facts.project, facts.issue


def _session(found, facts, state, taken, text) -> tuple[Session, tuple]:
    """(the session, NotReads). In no named project it is a state and nothing else."""
    doing, since, job_started = _doing(found, facts, _now())
    site, issue = _place(found, facts, state)
    if site is None:
        return Session(doing), ()

    def known(time):  # a transcript is read after `taken`, and may be newer
        return None if time is None else min(time, taken)

    stopped = doing != "working"  # a busy session has gone on
    session = Session(doing, id=found.id, name=found.name, waiting_for=found.waiting_for, since=known(since),
                      job_started=known(job_started), site=site, issue=issue, last_activity=known(facts.last_activity),
                      last_said=facts.last_said[-SAID_CHARACTERS:] if text and facts.last_said else None,
                      stopped_before=facts.stopped_before if stopped else None)
    return session, (NotRead("stopped_before", UNKNOWN_STEP, site, issue),) if stopped and facts.break_dropped else ()


# --- one issue's two files --------------------------------------------------------------------


@dataclass(frozen=True)
class _Fault:
    """Why something was not read; two readings with the same fault are equal."""

    reason: str
    refused: bool = False  # the system refused the reading, perhaps for a moment only


def _read_file(roots, folder, name, site):
    """The file's bytes, None when there is no such file, or a _Fault."""
    path = os.path.join(folder, name)
    try:
        entry = entry_confined(roots, path, key=KEY, site=site)
        if entry.is_link:
            return _Fault(FILE_IS_LINK.format(name=name))
        if not entry.is_file:
            return _Fault(FILE_NOT_FILE.format(name=name))
        data = read_bytes_confined(roots, path, key=KEY, site=site, follow_links=False, limit=MAX_FILE_BYTES)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, OutsideRoots) as e:
        return _Fault(FILE_CANNOT_READ.format(name=name, error=_why(e)), refused=True)
    if len(data) > MAX_FILE_BYTES:
        return _Fault(FILE_TOO_LARGE.format(name=name, limit=MAX_FILE_BYTES))
    return data


def _folder_fault(roots, folder, site) -> _Fault | None:
    """Why an issue's folder cannot be read; a folder that is not there has no files, which is no fault."""
    try:
        entry = entry_confined(roots, folder, key=KEY, site=site)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, OutsideRoots) as e:
        return _Fault(FOLDER_CANNOT_READ.format(error=_why(e)))
    if entry.is_link:
        return _Fault(FOLDER_IS_LINK)
    return None if entry.is_dir else _Fault(FOLDER_NOT_DIR)


def _read_pair(roots, folder, site) -> dict:
    """{file name: its text, None or a _Fault}, the two as they stood at one moment.

    They are read until two readings in a row agree, so that a checklist is
    never paired with the STUCK file of another moment."""
    fault = _folder_fault(roots, folder, site)
    if fault is not None:
        return dict.fromkeys(PARTS, fault)

    def reading():
        return {name: _read_file(roots, folder, name, site) for name in PARTS}

    before = reading()
    for _ in range(1 + REREADS):
        if REPLACING_REFUSES and any(isinstance(value, _Fault) and value.refused for value in before.values()):
            time.sleep(RETRY_SECONDS)
        pair = reading()
        if pair == before:
            return {name: _decoded(name, value) for name, value in pair.items()}
        before = pair
    return dict.fromkeys(PARTS, _Fault(CHANGED))


def _decoded(name, value):
    if not isinstance(value, bytes):
        return value
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError as e:
        return _Fault(FILE_NOT_UTF8.format(name=name, offset=e.start))


# --- one project's issues -----------------------------------------------------------------------


def _stuck_issues(project, state, late) -> tuple[set, str | None]:
    """(the issues with a STUCK file, None), or (those found, why the planning folder was not read in full).

    An issue's folder that is a link or cannot be opened counts too: it is then
    read, and named as not read, instead of being passed over in silence. A folder
    of a project that was not named is no issue."""
    found = set()
    try:
        entries = _list(state.roots, project.planning, project.name, KEY)
    except FileNotFoundError:
        return found, PLANNING_MISSING
    except NotADirectoryError:
        return found, PLANNING_NOT_DIR
    except (OSError, ValueError, OutsideRoots) as e:
        return found, PLANNING_CANNOT_LIST.format(error=_why(e))
    for entry in entries:
        if not ISSUE_RE.fullmatch(entry.name) or not (entry.is_dir or entry.is_link):
            continue
        if state.is_foreign(project, entry.name):
            continue
        if late():
            return found, TIME_LIMIT
        if entry.is_link:
            if ISSUE_LIKE_RE.fullmatch(entry.name):
                found.add(entry.name)
            continue
        try:
            entry_confined(state.roots, os.path.join(project.planning, entry.name, STUCK_FILE), key=KEY,
                           site=project.name)
        except FileNotFoundError:
            continue
        except (OSError, ValueError, OutsideRoots):
            if not ISSUE_LIKE_RE.fullmatch(entry.name):
                continue
        found.add(entry.name)
    return found, None


def _read_issues(project, tied, state, late) -> tuple[list, list]:
    """(IssueRecords, NotReads) of one project: its issues that are active, parked, stuck or `tied` to a session.

    Nothing of a project that was not named is read, where the two projects' folders
    overlap: a planning folder they share is not searched for STUCK files, since
    nobody can tell whose one is, and a folder of the other's own is no issue."""
    records, not_read = [], list(project.not_read)
    state_reason = next((part.reason for part in not_read if part.part == "state"), None)
    issues = {*project.parked, *tied, *([project.active] if project.active else [])}
    unread = None  # why no issue's folder can be read
    if project.planning is None:
        unread = state_reason  # the config did not give the folder
    else:
        stuck, fault = (set(), SHARED) if state.shares_planning(project) else _stuck_issues(project, state, late)
        issues |= stuck
        if fault is not None and state_reason is None:
            not_read.append(NotRead("state", fault, project.name))
        if fault not in (TIME_LIMIT, SHARED):
            unread = fault
    for issue in sorted(issues):
        reason = unread
        if reason is None and state.is_foreign(project, issue):
            reason = SHARED
        if reason is None and late():
            reason = TIME_LIMIT
        if reason is None:
            pair = _read_pair(state.roots, os.path.join(project.planning, issue), project.name)
        else:
            pair = dict.fromkeys(PARTS, _Fault(reason))
        faults = [NotRead(PARTS[name], value.reason, project.name, issue)
                  for name, value in pair.items() if isinstance(value, _Fault)]
        if faults:
            not_read += faults  # the format has no place for the other file alone
        else:
            records.append(IssueRecord(project.name, issue, pair[CHECKLIST_FILE], pair[STUCK_FILE]))
    return records, not_read


# --- the snapshot ---------------------------------------------------------------------------------


def _working_folder(environ) -> str | None:
    """Where claude runs: the home folder, so that no project's own settings apply to it."""
    home = os.path.expanduser("~")
    if os.path.isabs(home):
        return home
    devagent = devagent_home(environ)
    return None if devagent is None else str(devagent)


def take_snapshot(projects, *, machine: str, environ, seconds: float, text: bool, stop=lambda: False) -> Snapshot:
    """This machine's snapshot, covering `projects`, within about `seconds`.

    `machine` is the name the reader's [machine.<name>] table gives it. `text`
    says whether what sessions said is in it. Once `stop()` is true, the time
    limit counts as reached: `not_read` names what was not read by then. Raises
    gantry.devagent_state.UnknownProject, before claude is started, and
    nothing else for a fault of what it reads."""
    started, now = time.monotonic(), _now()

    def late(share=1.0):
        return stop() or time.monotonic() >= started + share * seconds

    taken = now.astimezone(timezone.utc).replace(microsecond=0)
    state = read_state(projects, environ)
    listed = list_sessions(environ, cwd=_working_folder(environ),
                           seconds=max(0.0, started + CLAUDE_SHARE * seconds - time.monotonic()),
                           grace=min(GRACE_SECONDS, GRACE_SHARE * seconds), stop=stop)
    facts, unread = _read_transcripts(listed.sessions, environ, lambda: late(TRANSCRIPT_SHARE))
    sessions, issues, not_read = [], [], []
    if listed.problem is not None:
        not_read.append(NotRead("sessions", listed.problem))
    not_read += unread
    for found, known in zip(listed.sessions, facts):
        session, dropped = _session(found, known, state, taken, text)
        sessions.append(session)
        not_read += dropped
    for project in state.projects:
        tied = {s.issue for s in sessions if s.site == project.name and s.issue is not None}
        records, faults = _read_issues(project, tied, state, late)
        issues += records
        not_read += faults
    return Snapshot(
        machine=machine,
        taken_at=taken,
        utc_offset_minutes=now.utcoffset() // timedelta(minutes=1),
        projects=tuple(project.name for project in state.projects),
        text_left_out=not text,
        sessions=tuple(sessions),
        issues=tuple(issues),
        dependencies=tuple(d for project in state.projects for d in project.dependencies),
        not_read=tuple(not_read),
    )


def _plain(value):
    """The value as JSON holds it. A record gives the fields that are known: an
    absent key and null mean the same where a key is optional."""
    if isinstance(value, datetime):
        return time_text(value)
    if is_dataclass(value):
        return {f.name: _plain(getattr(value, f.name)) for f in fields(value) if getattr(value, f.name) is not None}
    return value


def to_json(snapshot: Snapshot) -> bytes:
    """The snapshot as the format's one JSON object, in ASCII: no console or
    pipe can change it, and a lone surrogate from a session's name survives."""
    document = {
        "snapshot_version": SNAPSHOT_VERSION,
        "machine": snapshot.machine,
        "taken_at": _plain(snapshot.taken_at),
        "utc_offset_minutes": snapshot.utc_offset_minutes,
        "projects": list(snapshot.projects),
        "text_left_out": snapshot.text_left_out,
        "sessions": [_plain(session) for session in snapshot.sessions],
        "issues": [{"site": i.site, "issue": i.issue, "checklist": i.checklist, "stuck": i.stuck}
                   for i in snapshot.issues],
        "dependencies": [_plain(dependency) for dependency in snapshot.dependencies],
        "not_read": [_plain(part) for part in snapshot.not_read],
    }
    return (json.dumps(document, ensure_ascii=True, allow_nan=False, indent=2) + "\n").encode("ascii")
