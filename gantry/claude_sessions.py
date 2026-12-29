"""Claude Code's own list of the machine's sessions (#279).

    list_sessions(environ, cwd=..., seconds=..., grace=..., stop=...) -> SessionList
    parse_sessions(data) -> SessionList

list_sessions runs `claude agents --json`, the one program that `gantry
snapshot` and `gantry machine-serve` start, for at most `seconds` or until
`stop()` is true, and stops it and every process it left behind on every way
out, within `grace` more. It never raises for a fault of claude: the result
says what is wrong, in fixed words that quote neither its output nor a path.
docs/live-snapshot.md states the rules, and what a stop cannot reach.
"""

import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass

from gantry.roots import find_program
from gantry.strict_json import NotJson, RepeatedKey, loads

ARGUMENTS = ("agents", "--json")
MAX_OUTPUT_BYTES = 1024 * 1024
AT_REST = ("done", "failed", "stopped")  # what `state` says of a background session that has ended
POLL_SECONDS = 0.01

NOT_FOUND = "claude was not found on PATH"
NOT_STARTED = "claude could not be started"
EXITED = "claude exited with code {code}"
TIMED_OUT = "claude did not answer within the time limit"
TOO_LARGE = "claude's output is larger than {limit} bytes"
NOT_ENDED = "claude's output did not end"
NOT_A_LIST = "claude's output is not a JSON list"
UNKNOWN_FORM = "{bad} of {total} sessions have a form Gantry does not know"
NOT_TIED = "claude was stopped: its child processes could not be tied to it"
NOT_SAFE = "claude cannot be run safely on this system"
REASONS = (NOT_FOUND, NOT_STARTED, EXITED, TIMED_OUT, TOO_LARGE, NOT_ENDED, NOT_A_LIST, UNKNOWN_FORM, NOT_TIED,
           NOT_SAFE)


@dataclass(frozen=True)
class ClaudeSession:
    """One entry of the list, before it is tied to a project. None means "not known"."""

    state: str  # one of live_snapshot.STATES
    id: str | None
    name: str | None
    waiting_for: str | None
    cwd: str | None
    at_rest: bool  # claude's own word that it does nothing now; whether it finished or asked, a transcript tells


@dataclass(frozen=True)
class SessionList:
    sessions: tuple[ClaudeSession, ...]
    problem: str | None  # one of REASONS, filled; None when the whole list was read


# --- the list -------------------------------------------------------------------------


def _text(value) -> str | None:
    return value if isinstance(value, str) and value else None


def _state(entry) -> str:
    """`status` is a live process's; `state` is a background session's, with a process or without."""
    if entry.get("status") == "waiting" or entry.get("state") == "blocked":
        return "needs_operator"
    if entry.get("status") == "busy" or entry.get("state") == "working":
        return "working"
    return "unknown"  # idle too: gantry.snapshot_writer asks the session's transcript


def _session(entry) -> ClaudeSession:
    state = _state(entry)
    return ClaudeSession(
        state=state,
        id=_text(entry.get("sessionId")) or _text(entry.get("id")),
        name=_text(entry.get("name")),
        waiting_for=_text(entry.get("waitingFor")) if state == "needs_operator" else None,
        cwd=_text(entry.get("cwd")),
        at_rest=state == "unknown" and (entry.get("status") == "idle" or entry.get("state") in AT_REST),
    )


def parse_sessions(data: bytes) -> SessionList:
    """The list in claude's output; an entry that is no object is counted, and the others are kept."""
    try:
        entries = loads(data)
    except (NotJson, RepeatedKey):
        entries = None
    if not isinstance(entries, list):
        return SessionList((), NOT_A_LIST)
    sessions = tuple(_session(entry) for entry in entries if isinstance(entry, dict))
    bad = len(entries) - len(sessions)
    return SessionList(sessions, UNKNOWN_FORM.format(bad=bad, total=len(entries)) if bad else None)


# --- the process tree -----------------------------------------------------------------


class _Drain(threading.Thread):
    """Reads the child's output, so that a full pipe never blocks it; stops past the limit.

    A daemon: a process that outlived the stop can hold the pipe open, and then
    neither a join nor a close would return."""

    def __init__(self, pipe):
        super().__init__(daemon=True)
        self.pipe, self.data = pipe, bytearray()

    @property
    def too_large(self) -> bool:
        return len(self.data) > MAX_OUTPUT_BYTES

    def run(self):
        while not self.too_large and (chunk := self.pipe.read(65536)):
            self.data += chunk


class _Job:
    """A Windows job object: it holds a process and every child it starts from then on.

    Not taskkill, as the refresh job uses: that is a second program, and it
    cannot find the children of a parent that has ended.

    The system ends all of them too when the job's last handle closes. This
    process holds the only one, so they end with it even when it is ended by force."""

    TERMINATE, SET_QUOTA = 0x0001, 0x0100  # the rights AssignProcessToJobObject needs
    EXTENDED_LIMITS, KILL_ON_JOB_CLOSE = 9, 0x2000  # JobObjectExtendedLimitInformation, and its flag

    def __init__(self):
        import ctypes  # Windows only: elsewhere there is no kernel32

        handle, number, flag = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int
        self.kernel = ctypes.WinDLL("kernel32")
        for name, result, arguments in (
            ("CreateJobObjectW", handle, (handle, handle)),
            ("SetInformationJobObject", flag, (handle, flag, handle, number)),
            ("OpenProcess", handle, (number, flag, number)),
            ("AssignProcessToJobObject", flag, (handle, handle)),
            ("TerminateJobObject", flag, (handle, number)),
            ("CloseHandle", flag, (handle,)),
        ):
            function = getattr(self.kernel, name)
            function.restype, function.argtypes = result, arguments
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if self.handle:
            # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, all zero but LimitFlags at byte 16. When the
            # call fails, the job still stops its processes, but not after a forced end.
            size = 144 if ctypes.sizeof(handle) == 8 else 112
            limits = (number * (size // 4))()
            limits[4] = self.KILL_ON_JOB_CLOSE
            self.kernel.SetInformationJobObject(self.handle, self.EXTENDED_LIMITS, limits, size)

    def assign(self, proc) -> bool:
        """Whether the job holds `proc` now. Its number is its own: `proc` keeps the process's handle open."""
        opened = self.kernel.OpenProcess(self.TERMINATE | self.SET_QUOTA, 0, proc.pid)
        if not opened:
            return False
        try:
            return bool(self.handle and self.kernel.AssignProcessToJobObject(self.handle, opened))
        finally:
            self.kernel.CloseHandle(opened)

    def stop(self):
        if self.handle:
            self.kernel.TerminateJobObject(self.handle, 1)
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def _leader_exited(proc) -> bool:
    """Whether claude itself has ended. On POSIX it is not reaped yet, so its
    number, which is its group's too, cannot be reused before the group is stopped."""
    if os.name == "nt":
        return proc.poll() is not None
    try:
        return os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    except ChildProcessError:  # this process ignores SIGCHLD, so the system has reaped it
        return True


def _stop_tree(proc, job):
    if job is not None:
        job.stop()
    if os.name == "nt":
        if proc.poll() is None:  # the job did not hold it, or is still ending it
            try:
                proc.kill()
            except OSError:
                pass  # it is ending already; the caller waits for it
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass  # nothing is left in the group


def _watch(proc, tied, drain, end, stop) -> str | None:
    """Wait until claude ends by itself (None), or for the reason to stop it."""
    if not tied and not _leader_exited(proc):
        return NOT_TIED
    while not _leader_exited(proc) and not drain.too_large:
        if stop() or time.monotonic() >= end:
            return TIMED_OUT
        time.sleep(POLL_SECONDS)
    return None


def list_sessions(environ, *, cwd, seconds: float, grace: float, stop=lambda: False) -> SessionList:
    """The machine's sessions as claude lists them, or why they were not read.

    `environ` finds the program and becomes its environment. It runs in `cwd`
    for at most `seconds`; ending what is left of it then takes at most `grace`.
    Once `stop()` is true, the time counts as over, and no program is started."""
    program = find_program("claude", environ)
    if program is None:
        return SessionList((), NOT_FOUND)
    if cwd is None:
        return SessionList((), NOT_STARTED)
    if os.name != "nt" and getattr(os, "waitid", None) is None:
        return SessionList((), NOT_SAFE)  # macOS before Python 3.13
    if stop():
        return SessionList((), TIMED_OUT)
    end = time.monotonic() + seconds
    job = _Job() if os.name == "nt" else None
    try:
        proc = subprocess.Popen([program, *ARGUMENTS], cwd=str(cwd), env=dict(environ), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
                                start_new_session=(os.name != "nt"))
    except (OSError, ValueError):
        if job is not None:
            job.stop()
        return SessionList((), NOT_STARTED)
    drain = None
    try:
        tied = job is None or job.assign(proc)  # first: a child started before it is not in the job
        drain = _Drain(proc.stdout)
        drain.start()
        problem = _watch(proc, tied, drain, end, stop)
    finally:
        _stop_tree(proc, job)
        end = time.monotonic() + grace
        try:
            proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            pass
        if drain is not None and drain.ident is not None:
            drain.join(max(0.0, end - time.monotonic()))
        if drain is None or not drain.is_alive():
            proc.stdout.close()
    if problem is None:
        if drain.too_large:
            problem = TOO_LARGE.format(limit=MAX_OUTPUT_BYTES)
        elif proc.returncode != 0:
            problem = EXITED.format(code=proc.returncode)
        elif drain.is_alive():
            problem = NOT_ENDED
    if problem is not None:
        return SessionList((), problem)
    return parse_sessions(bytes(drain.data))
