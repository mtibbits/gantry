"""What a Claude Code transcript says of its session: the one module that knows the format (#280).

    Transcripts(environ).lines(session_id, late) -> (Ends, None) or (None, why not)
    facts_of(ends, now, late) -> Facts
    asks(text) -> bool

Transcripts finds a session's file in Claude Code's own folder and reads the
start and a bounded part of the end of it. Nothing is written, no link is
followed, and a file of another session or of a subagent is never opened.

facts_of says what the lines hold. A fact counts only from a field that Claude
Code itself writes (who sent a line, which tool ran), never from text that
merely looks right: a transcript holds text from files and web pages. A line it
does not understand is skipped. It knows no project and no state of a session:
gantry.snapshot_writer decides those.

The format is Claude Code's own and no promised interface. docs/live-snapshot.md
states what is read, how much of it, and what each fact decides.
"""

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import cached_property
from pathlib import PurePath

from gantry.config import ID_TOKEN_RE, classify_path
from gantry.devagent_records import _list
from gantry.devagent_state import ISSUE_RE
from gantry.live_snapshot import StoppedBefore
from gantry.roots import OutsideRoots, Roots, add_root, entry_confined, open_confined

KEY = "Claude Code's transcripts"  # what a refusal calls every path here
START_BYTES, END_BYTES = 1024 * 1024, 8 * 1024 * 1024

# Why there are no lines.
MISSING, UNREADABLE, LATE, NO_FOLDER = "missing", "unreadable", "late", "no folder"

SESSION_ID_RE = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


@dataclass(frozen=True)
class Ends:
    """The whole lines of a transcript's two ends, without their newlines."""

    start: tuple[bytes, ...]  # () when `end` holds the whole file
    end: tuple[bytes, ...]


# --- the file -----------------------------------------------------------------------------


def claude_folder(environ) -> PurePath | None:
    """Claude Code's folder: CLAUDE_CONFIG_DIR when it is not empty, else .claude
    in the home folder; None when that is no absolute path."""
    text = environ.get("CLAUDE_CONFIG_DIR", "") or os.path.join(os.path.expanduser("~"), ".claude")
    return PurePath(text) if classify_path(text, os.name) == "absolute" else None


def _split(data: bytes) -> tuple[bytes, ...]:
    return tuple(line for line in data.split(b"\n") if line)


def _read_ends(handle) -> Ends:
    """The two ends of an open file, as large as it is now: a session may write to it meanwhile."""
    size = handle.seek(0, 2)
    handle.seek(0)
    if size <= END_BYTES:
        return Ends((), _split(handle.read(size)))
    start = handle.read(START_BYTES)
    handle.seek(size - END_BYTES)
    end = handle.read(END_BYTES)
    # The line that each border cuts is dropped.
    return Ends(_split(start[:start.rfind(b"\n") + 1]), _split(end.partition(b"\n")[2]))


class Transcripts:
    """The transcripts of one machine, for one snapshot. Nothing is opened before the first `lines`."""

    def __init__(self, environ):
        folder = claude_folder(environ)
        self._projects = None if folder is None else folder / "projects"

    @cached_property
    def _listing(self) -> tuple[Roots, tuple[str, ...], bool] | None:
        """(the roots, the subfolders, whether there is a link too), or None when the folder cannot be used."""
        if self._projects is None:
            return None
        try:
            roots = add_root(Roots(()), self._projects, key=KEY, kind="directory", is_input=True)
            entries = _list(roots, self._projects, None, KEY)
        except (OSError, ValueError, OutsideRoots):
            return None
        return roots, tuple(e.name for e in entries if e.is_dir and not e.is_link), any(e.is_link for e in entries)

    def _find(self, name) -> tuple[PurePath | None, str | None]:
        """(the one file of this name in the subfolders, None), or (None, why there is none)."""
        roots, folders, refused = self._listing  # what is behind a link is not looked at, and may be the file
        found = []
        for folder in folders:
            path = self._projects / folder / name
            try:
                entry = entry_confined(roots, path, key=KEY)
            except FileNotFoundError:
                continue
            except (OSError, ValueError, OutsideRoots):
                refused = True  # it may be there
                continue
            found.append((path, entry.is_file and not entry.is_link))
        if not found:
            return None, UNREADABLE if refused else MISSING
        path, usable = found[0]
        return (path, None) if usable and len(found) == 1 else (None, UNREADABLE)

    def lines(self, session_id, late) -> tuple[Ends | None, str | None]:
        """(the session's Ends, None), or (None, one of MISSING, UNREADABLE, LATE and NO_FOLDER).

        `late()` says whether the time for transcripts is over."""
        if not isinstance(session_id, str) or not SESSION_ID_RE.fullmatch(session_id):
            return None, UNREADABLE  # there may be a transcript, and this id does not say which
        if late():
            return None, LATE
        if self._listing is None:
            return None, NO_FOLDER
        path, fault = self._find(f"{session_id}.jsonl")
        if fault is not None:
            return None, fault
        try:
            with open_confined(self._listing[0], path, "rb", key=KEY, follow_links=False) as handle:
                return _read_ends(handle), None
        except FileNotFoundError:
            return None, MISSING
        except (OSError, ValueError, OutsideRoots):
            return None, UNREADABLE


# --- the facts ----------------------------------------------------------------------------

LINES_PER_LOOK = 4096  # how often the clock is asked
OLDEST = datetime(2000, 1, 1, tzinfo=timezone.utc)

# devagent's next.sh names the issue and the step in two of the lines it prints.
RUNS_NEXT = re.compile(r"""(?:^|[\s;&|(])(?:bash|sh)\s+(?:"[^"\n]*|'[^'\n]*|\S*)\bnext\.sh(?=["'\s;&|)]|$)""")
DISPATCH = re.compile(
    rf"dispatch: ({ID_TOKEN_RE.pattern})/({ISSUE_RE.pattern}) (?:\S+ )?step [0-9]+ \([A-Za-z0-9-]+\)")
BREAK_HEAD = "PHASE BREAK before step "
BREAK_STEP = re.compile(r"([1-9][0-9]?) \(([A-Za-z0-9-]{1,40})\)(?::.*)?")  # used with fullmatch
STEP_COMMANDS = "devagent:"

# The line Claude Code writes, with no sender, when the operator stops a turn.
INTERRUPTS = ("[Request interrupted by user]", "[Request interrupted by user for tool use]")

NEWS = re.compile(r"<task-notification>\s*<task-id>")
JOB_ID = re.compile(r"<task-id>([^<>\s]{1,100})</task-id>")
JOB_STATUS = re.compile(r"<status>([a-z]+)</status>")
ENDED = ("completed", "failed", "stopped", "killed")

QUESTION = re.compile(r"""[?\N{FULLWIDTH QUESTION MARK}]["')\]*_\u2019\u201d]*(?=\s|$)""")
# A code fence, perhaps in a quote or a list item: what stands before it, the fence, the rest.
FENCE = re.compile(r"((?:\s*(?:>|[-*+]\s|[0-9]{1,9}[.)]\s))*)\s*(`{3,}|~{3,})(.*)")
INLINE_CODE = re.compile(r"`+[^`]*`+")


@dataclass(frozen=True)
class Job:
    """A background job of the session with no end reported."""

    started: datetime | None  # None when its start was not read
    heard: datetime | None  # the last word from it


@dataclass(frozen=True)
class Facts:
    """What the lines say. Each fact but the issue comes from the end part alone."""

    last_said: str | None  # the session's last message, whole
    said_at: datetime | None
    asks: bool  # that message asks, and no word of the operator follows it
    answered: bool  # the operator's last word was read, the session spoke after it, and its turn ended there
    jobs: tuple[Job, ...]
    project: str | None  # set together with `issue`: the last one devagent handed a step of
    issue: str | None
    from_start: bool  # the issue comes from the start part, so the session may have gone on to another
    stopped_before: StoppedBefore | None  # of a phase break that nothing has ended
    break_dropped: bool  # there is such a break, and its step does not have the known form
    last_line_whole: bool  # False too when there is no line at all
    last_activity: datetime | None


NO_FACTS = Facts(last_said=None, said_at=None, asks=False, answered=False, jobs=(), project=None, issue=None,
                 from_start=False, stopped_before=None, break_dropped=False, last_line_whole=False, last_activity=None)


def asks(text: str) -> bool:
    """Whether a message asks: a line of its last paragraph, code left out, has a
    question mark at the end of a word."""
    fence, paragraph, last = None, [], []
    for line in text.split("\n"):
        mark = FENCE.match(line)
        if fence is not None:
            if mark and not mark[1].strip("> \t") and mark[2].startswith(fence) and not mark[3].strip():
                fence = None
            line = ""
        elif mark and not (mark[2][0] == "`" and "`" in mark[3]):  # that would be code within a line
            fence, line = mark[2], ""
        if line.strip():
            paragraph.append(line)
        elif paragraph:
            paragraph, last = [], paragraph
    return any(QUESTION.search(INLINE_CODE.sub("", line)) for line in paragraph or last)


def _parsed(line: bytes) -> dict | None:
    try:
        record = json.loads(line.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    return record if isinstance(record, dict) else None


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _text(value) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _first_block(content) -> dict:
    return _dict(content[0]) if isinstance(content, list) and content else {}


def _later(one, other):
    return max((time for time in (one, other) if time is not None), default=None)


class _Reader:
    """Takes the lines of one part of a transcript in order, and keeps what they say."""

    def __init__(self, now):
        self.now = now
        self.last_said = self.said_at = None
        self.open_message = False  # no word of the operator has followed the last message
        self.operator_seen = False
        self.turn_over = True  # False while work, or an error, follows the last message
        self.calls = {}  # {the id of a tool call: (tool, input)}
        self.jobs = {}  # {id: Job, or None for one that ended: late news does not revive it}
        self.named = (None, None)
        self.stopped_before, self.break_dropped = None, False
        self.last_line_whole = False
        self.last_activity = None

    @property
    def answered(self) -> bool:
        return self.operator_seen and self.open_message and self.turn_over

    def read(self, lines, late) -> bool:
        """Whether all lines were read in time."""
        for n, line in enumerate(lines):
            if n % LINES_PER_LOOK == 0 and late():
                return False
            record = _parsed(line)
            self.last_line_whole = record is not None
            if record is None or record.get("isSidechain"):
                continue
            kind, time = record.get("type"), self._time(record.get("timestamp"))
            if kind == "assistant":
                self._session_line(record, time)
            elif kind == "user":
                self._user_line(record, time)
            elif kind == "attachment":
                self._attachment(_dict(record.get("attachment")), time)
            elif kind == "queue-operation" and record.get("operation") == "enqueue":
                self._news(record.get("content"), time)
        return True

    def _time(self, value) -> datetime | None:
        try:
            time = datetime.fromisoformat(value)
            if time.tzinfo is None or not OLDEST <= time <= self.now:
                return None
            return time.astimezone(timezone.utc).replace(microsecond=0)
        except (TypeError, ValueError, OverflowError):
            return None

    # who speaks

    def _session_line(self, record, time):
        message = _dict(record.get("message"))
        # Text with no model behind it is Claude Code's own. A call is the session's even
        # then: those it makes from inside the REPL tool are written so.
        own_words = message.get("model") == "<synthetic>" or record.get("isVirtual")
        if record.get("isApiErrorMessage") is True:
            self.turn_over = False
        content = message.get("content")
        for block in content if isinstance(content, list) else ():
            block = _dict(block)
            if block.get("type") == "text" and _text(block.get("text")) and not own_words:
                self.last_said, self.said_at, self.open_message = block["text"], time, True
                self.turn_over = True
                self._active(time)
            elif block.get("type") == "tool_use":
                self._call(block)
                self.turn_over = False
                self._active(time)

    def _user_line(self, record, time):
        if record.get("isMeta") or record.get("isCompactSummary"):
            return
        content = _dict(record.get("message")).get("content")
        block = _first_block(content)
        if block.get("type") == "tool_result":
            self._active(time)
            self.turn_over = False
            self._result(block.get("tool_use_id"), _dict(record.get("toolUseResult")), time)
            return
        text = content if isinstance(content, str) else block.get("text")
        sender = _dict(record.get("origin")).get("kind")
        if sender == "human" or ("origin" not in record and record.get("promptSource") == "sdk"):
            self._operator(time)
        elif sender == "task-notification":
            self._news(text, time)
        elif "origin" not in record and text in INTERRUPTS:
            self.turn_over = True

    def _attachment(self, attachment, time):
        kind = attachment.get("type")
        if kind == "queued_command":
            if attachment.get("commandMode") == "task-notification":
                self._news(attachment.get("prompt"), time)
            elif _dict(attachment.get("origin")).get("kind") == "human":
                self._operator(time)
        elif kind == "task_status":
            if attachment.get("status") == "running":
                self._heard(attachment.get("taskId"), time)
            elif attachment.get("status") in ENDED:
                self._ended(attachment.get("taskId"))

    def _operator(self, time):
        self.operator_seen, self.open_message = True, False
        self._end_break()
        self._active(time)

    def _active(self, time):
        self.last_activity = _later(self.last_activity, time)

    # tools

    def _call(self, block):
        call, given = block.get("id"), _dict(block.get("input"))
        if isinstance(call, str):
            self.calls[call] = (block.get("name"), given)
        if block.get("name") == "Skill" and str(given.get("skill")).startswith(STEP_COMMANDS):
            self._end_break()

    def _result(self, call, result, time):
        tool, given = self.calls.get(call, (None, {})) if isinstance(call, str) else (None, {})
        if tool in ("Bash", "PowerShell"):
            self._started(result.get("backgroundTaskId"), time)
            command, output = given.get("command"), result.get("stdout")
            if isinstance(command, str) and isinstance(output, str) and RUNS_NEXT.search(command):
                self._next_output(output)
        elif tool in ("Agent", "Task") and result.get("status") == "async_launched":
            self._started(result.get("agentId"), time)
        elif tool == "SendMessage":
            self._started(result.get("resumedAgentId"), time)
        elif tool == "Monitor":
            self._started(result.get("taskId"), time)
        elif tool == "TaskStop":
            self._ended(result.get("task_id"))
        elif tool == "AskUserQuestion" and _dict(result.get("answers")):
            self._operator(time)

    def _next_output(self, output):
        for line in output.split("\n"):
            line = line.removesuffix("\r")
            if line.startswith(BREAK_HEAD):
                step = BREAK_STEP.fullmatch(line, len(BREAK_HEAD))
                self.stopped_before = StoppedBefore(int(step[1]), step[2]) if step else None
                self.break_dropped = step is None
            elif named := DISPATCH.match(line):
                self.named = named.groups()
                self._end_break()

    def _end_break(self):
        self.stopped_before, self.break_dropped = None, False

    # background jobs

    def _started(self, job, time):
        """A job starts, or an agent that had not ended is spoken to again."""
        if isinstance(job, str) and self.jobs.get(job) is None:
            self.jobs[job] = Job(time, time)
        else:
            self._heard(job, time)

    def _heard(self, job, time):
        known = self.jobs.get(job, Job(None, None)) if isinstance(job, str) else None
        if known is not None:
            self.jobs[job] = Job(known.started, _later(known.heard, time))

    def _ended(self, job):
        if isinstance(job, str):
            self.jobs[job] = None

    def _news(self, text, time):
        """What Claude Code tells the session of its jobs. The head alone counts: a job's own text follows it."""
        if not isinstance(text, str) or not NEWS.match(text):
            return
        head = text.partition("<summary>")[0]
        status = JOB_STATUS.search(head)
        for job in JOB_ID.findall(head):
            if status and status[1] in ENDED:
                self._ended(job)
            else:
                self._heard(job, time)


def facts_of(ends: Ends, now: datetime, late) -> Facts | None:
    """What the transcript's two ends say at `now`; None when the time for transcripts ended first.

    The start is asked for the issue alone, when the end names none: anything
    else there may have ended in the part that was not read."""
    end = _Reader(now)
    if not end.read(ends.end, late):
        return None
    project, issue = end.named
    from_start = False
    if issue is None and ends.start:
        start = _Reader(now)
        if not start.read(ends.start, late):
            return None
        project, issue = start.named
        from_start = issue is not None
    return Facts(
        last_said=end.last_said,
        said_at=end.said_at,
        asks=end.open_message and asks(end.last_said),
        answered=end.answered,
        jobs=tuple(job for job in end.jobs.values() if job is not None),
        project=project,
        issue=issue,
        from_start=from_start,
        stopped_before=end.stopped_before,
        break_dropped=end.break_dropped,
        last_line_whole=end.last_line_whole,
        last_activity=end.last_activity,
    )
