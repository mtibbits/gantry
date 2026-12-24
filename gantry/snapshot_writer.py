"""One machine's live snapshot, taken and written (#279).

    take_snapshot(projects, machine=..., environ=..., seconds=...) -> Snapshot
    to_json(snapshot) -> bytes

take_snapshot joins claude's list of sessions (gantry.claude_sessions) with
devagent's records of the named projects (gantry.devagent_state) and the
checklist.md and STUCK file of each issue in work there. It changes nothing.
What cannot be read is named in the snapshot's `not_read`, and the rest is
kept. A session outside the named projects is a state and nothing else.
docs/live-snapshot.md states the rules, and the format, which
gantry.live_snapshot reads.

`gantry snapshot` is the only caller. What each session is doing (#280) and
the machine service (#281) build on these two, and may still change them.
"""

import json
import os
import re
import time
from dataclasses import dataclass, fields, is_dataclass
from datetime import datetime, timedelta, timezone

from gantry.claude_sessions import list_sessions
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
from gantry.live_snapshot import SNAPSHOT_VERSION, IssueRecord, NotRead, Session, Snapshot
from gantry.roots import (
    OutsideRoots,
    entry_confined,
    read_bytes_confined,
)

# Of the time limit: claude's share, counted from the start, and what ending it may
# take after that, never more than a second. The rest is left for the files.
CLAUDE_SHARE, GRACE_SHARE, GRACE_SECONDS = 0.7, 0.1, 1.0

MAX_FILE_BYTES = 1024 * 1024
REPLACING_REFUSES = os.name == "nt"  # Windows refuses a file while devagent replaces it
REREADS = 3  # how often a pair that changed while it was read is read again
# An entry of such a name that cannot be looked into may hide a STUCK file.
ISSUE_LIKE_RE = re.compile(r"Issue-.*|.*-[0-9]+")

CHANGED = "changed while it was read"
TIME_LIMIT = "the time limit was reached"
FILE_TOO_LARGE = "{name} is larger than {limit} bytes"
SHARED = "its folder is another project's too"  # one that was not named
REASONS = (CHANGED, TIME_LIMIT, FILE_TOO_LARGE, SHARED)

# The part of the format each file is.
PARTS = {CHECKLIST_FILE: "checklist", STUCK_FILE: "stuck"}


def _now() -> datetime:
    """The time, with this machine's offset from UTC."""
    return datetime.now().astimezone()


# --- the sessions ---------------------------------------------------------------------------


def _placed(found, state) -> Session:
    """The session with its project and issue, or its state alone when it is in no named project."""
    site, issue = state.owner_of(found.cwd)
    if site is None:
        return Session(found.state)
    return Session(found.state, id=found.id, name=found.name, waiting_for=found.waiting_for, site=site, issue=issue)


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


def take_snapshot(projects, *, machine: str, environ, seconds: float) -> Snapshot:
    """This machine's snapshot, covering `projects`, within about `seconds`.

    `machine` is the name the reader's [machine.<name>] table gives it. Raises
    gantry.devagent_state.UnknownProject, before claude is started, and
    nothing else for a fault of what it reads."""
    started, taken = time.monotonic(), _now()
    state = read_state(projects, environ)
    listed = list_sessions(environ, cwd=_working_folder(environ),
                           seconds=max(0.0, started + CLAUDE_SHARE * seconds - time.monotonic()),
                           grace=min(GRACE_SECONDS, GRACE_SHARE * seconds))
    sessions = tuple(_placed(found, state) for found in listed.sessions)
    issues, not_read = [], []
    if listed.problem is not None:
        not_read.append(NotRead("sessions", listed.problem))
    for project in state.projects:
        tied = {s.issue for s in sessions if s.site == project.name and s.issue is not None}
        records, faults = _read_issues(project, tied, state, lambda: time.monotonic() >= started + seconds)
        issues += records
        not_read += faults
    return Snapshot(
        machine=machine,
        taken_at=taken.astimezone(timezone.utc).replace(microsecond=0),
        utc_offset_minutes=taken.utcoffset() // timedelta(minutes=1),
        projects=tuple(project.name for project in state.projects),
        text_left_out=False,  # nothing is left out on purpose: no session's text is read yet (#280)
        sessions=sessions,
        issues=tuple(issues),
        dependencies=tuple(d for project in state.projects for d in project.dependencies),
        not_read=tuple(not_read),
    )


def _plain(value):
    """The value as JSON holds it. A record gives the fields that are known: an
    absent key and null mean the same where a key is optional."""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%SZ")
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
