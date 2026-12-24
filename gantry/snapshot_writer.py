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
import time
from dataclasses import dataclass, fields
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
    UNKNOWN_ERROR,
)
from gantry.devagent_state import ISSUE_RE, KEY, devagent_home, read_state
from gantry.live_snapshot import SNAPSHOT_VERSION, IssueRecord, NotRead, Session, Snapshot
from gantry.roots import (
    OutsideRoots,
    entry_confined,
    error_reason,
    is_within,
    list_confined,
    read_bytes_confined,
    resolved_for_comparison,
)

DEFAULT_SECONDS = 10
# Of the time limit: claude's share, counted from the start, and what ending it may
# take after that, never more than a second. The rest is left for the files.
CLAUDE_SHARE, GRACE_SHARE, GRACE_SECONDS = 0.7, 0.1, 1.0

MAX_FILE_BYTES = 1024 * 1024
REREADS = 3  # how often a pair that changed while it was read is read again
ISSUE_PREFIX = "Issue-"  # an entry of this name that cannot be looked into may hide a STUCK file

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


def _why(e: Exception) -> str:
    return error_reason(e) or UNKNOWN_ERROR


def _same(a, b) -> bool:
    return is_within(a, b) and is_within(b, a)


# --- the sessions ---------------------------------------------------------------------------


def _placed(found, state) -> Session:
    """The session with its project and issue, or its state alone when it is in no named project.

    The deepest folder that holds the session's own decides. When that is a folder
    of a project that was not named, or of two projects, it is in none."""
    alone = Session(found.state)
    folder = resolved_for_comparison(found.cwd) if found.cwd is not None else None
    if folder is None:
        return alone
    candidates = [(other, None) for other in state.other_folders]
    for project in state.projects:
        for own in (project.source, project.planning and resolved_for_comparison(project.planning)):
            if own is not None:
                candidates.append((own, project))
        candidates += [(tree, project) for tree, _ in project.worktrees]
    holding = [(len(outer.parts), project) for outer, project in candidates if is_within(folder, outer)]
    deepest = max((depth for depth, _ in holding), default=None)
    owners = {project.name if project else None: project for depth, project in holding if depth == deepest}
    if len(owners) != 1 or None in owners:
        return alone
    (project,) = owners.values()
    issues = {issue for tree, issue in project.worktrees if _same(folder, tree)}
    return Session(found.state, id=found.id, name=found.name, waiting_for=found.waiting_for, site=project.name,
                   issue=issues.pop() if len(issues) == 1 else None)


# --- one issue's two files --------------------------------------------------------------------


@dataclass(frozen=True)
class _Fault:
    """Why something was not read; two readings with the same fault are equal."""

    reason: str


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
        return _Fault(FILE_CANNOT_READ.format(name=name, error=_why(e)))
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


def _stuck_issues(roots, planning, site, foreign, late) -> tuple[set, str | None]:
    """(the issues with a STUCK file, None), or (those found, why the planning folder was not read in full).

    An issue's folder that is a link or cannot be opened counts too: it is then
    read, and named as not read, instead of being passed over in silence. One that
    is `foreign`, a folder of a project that was not named, is no issue."""
    found = set()
    try:
        entries = list_confined(roots, planning, key=KEY, site=site)
    except FileNotFoundError:
        return found, PLANNING_MISSING
    except NotADirectoryError:
        return found, PLANNING_NOT_DIR
    except (OSError, ValueError, OutsideRoots) as e:
        return found, PLANNING_CANNOT_LIST.format(error=_why(e))
    for entry in entries:
        if not ISSUE_RE.fullmatch(entry.name) or not (entry.is_dir or entry.is_link) or foreign(entry.name):
            continue
        if late():
            return found, TIME_LIMIT
        if entry.is_link:
            if entry.name.startswith(ISSUE_PREFIX):
                found.add(entry.name)
            continue
        try:
            entry_confined(roots, os.path.join(planning, entry.name, STUCK_FILE), key=KEY, site=site)
        except FileNotFoundError:
            continue
        except (OSError, ValueError, OutsideRoots):
            if not entry.name.startswith(ISSUE_PREFIX):
                continue
        found.add(entry.name)
    return found, None


def _read_issues(project, tied, state, late) -> tuple[list, list]:
    """(IssueRecords, NotReads) of one project: its issues that are active, parked, stuck or `tied` to a session.

    Nothing of a project that was not named is read, where the two projects' folders
    overlap: a planning folder they share is not searched for STUCK files, since
    nobody can tell whose one is, and a folder of the other's own is no issue."""
    records, not_read = [], list(project.not_read)
    reasons = {part.part: part.reason for part in not_read}
    issues, unread = {*project.parked, *tied, *([project.active] if project.active else [])}, None
    planning = resolved_for_comparison(project.planning) if project.planning is not None else None

    def foreign(issue):
        return any(_same(planning / issue, other) for other in state.other_folders)

    if planning is None:
        unread = reasons["state"]  # the config did not give the folder
    else:
        if any(_same(planning, other) for other in state.other_planning):
            stuck, fault = set(), SHARED
        else:
            stuck, fault = _stuck_issues(state.roots, project.planning, project.name, foreign, late)
        issues |= stuck
        if fault is not None:
            if "state" not in reasons:
                not_read.append(NotRead("state", fault, project.name))
            unread = fault if fault not in (TIME_LIMIT, SHARED) else None
    for issue in sorted(issues):
        if unread is not None:
            pair = dict.fromkeys(PARTS, _Fault(unread))
        elif foreign(issue):
            pair = dict.fromkeys(PARTS, _Fault(SHARED))
        elif late():
            pair = dict.fromkeys(PARTS, _Fault(TIME_LIMIT))
        else:
            pair = _read_pair(state.roots, os.path.join(project.planning, issue), project.name)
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


def take_snapshot(projects, *, machine: str, environ, seconds: float = DEFAULT_SECONDS) -> Snapshot:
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
    return value.strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(value, datetime) else value


def _known(record) -> dict:
    """The record's fields that are known; an absent key and null mean the same where a key is optional."""
    return {f.name: _plain(getattr(record, f.name)) for f in fields(record) if getattr(record, f.name) is not None}


def _session(session) -> dict:
    stopped = session.stopped_before
    return _known(session) | ({} if stopped is None else {"stopped_before": _known(stopped)})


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
        "sessions": [_session(session) for session in snapshot.sessions],
        "issues": [{"site": i.site, "issue": i.issue, "checklist": i.checklist, "stuck": i.stuck}
                   for i in snapshot.issues],
        "dependencies": [_known(dependency) for dependency in snapshot.dependencies],
        "not_read": [_known(part) for part in snapshot.not_read],
    }
    return (json.dumps(document, ensure_ascii=True, allow_nan=False, indent=2) + "\n").encode("ascii")
