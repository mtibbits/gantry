"""gantry/claude_sessions.py (#279): `claude agents --json` started, bounded, stopped and read.

The program is always a stand-in under tmp_path (helpers_snapshot.claude_stand_in); no test
runs the real one.
"""

import json
import os
import signal
import subprocess
import sys
import time

import pytest

from gantry import claude_sessions as cs
from gantry.claude_sessions import ClaudeSession, SessionList, list_sessions, parse_sessions
from helpers_demo import child_env
from helpers_refresh import assert_heartbeat_stopped
from helpers_snapshot import (
    WINDOWS,
    assert_beats_stop,
    beating,
    claude_stand_in,
    hung_claude,
    path_only,
    wait_for_beats,
    with_grandchild,
)
from test_samples import ROOT

PLANTED = "PLANTED-7f3a"
ENTRY = {"kind": "interactive", "pid": 7, "sessionId": "s-1", "name": "harbor crane", "cwd": "harbor",
         "startedAt": 1, "status": "busy"}
ONE = [ClaudeSession("working", "s-1", "harbor crane", None, "harbor", at_rest=False)]
UNKNOWN_FORM = "{bad} of {total} sessions have a form Gantry does not know"


def read(entries) -> SessionList:
    return parse_sessions(json.dumps(entries).encode("utf-8"))


# --- the list -----------------------------------------------------------------------------


@pytest.mark.parametrize("keys, state", [
    ({"status": "waiting"}, "needs_operator"),
    ({"state": "blocked"}, "needs_operator"),
    ({"status": "busy", "state": "blocked"}, "needs_operator"),
    ({"status": "busy"}, "working"),
    ({"state": "working"}, "working"),
    ({"status": "idle", "state": "working"}, "working"),
    ({"status": "idle"}, "unknown"),
    ({"state": "done"}, "unknown"),
    ({"state": "failed"}, "unknown"),
    ({"state": "stopped"}, "unknown"),
    ({"status": "thinking"}, "unknown"),
    ({}, "unknown"),
    ({"status": ["busy"]}, "unknown"),
], ids=str)
def test_state_table(keys, state):
    result = read([{"sessionId": "s-1", **keys}])
    assert result.problem is None
    assert [s.state for s in result.sessions] == [state]


@pytest.mark.parametrize("keys, at_rest", [
    ({"status": "idle"}, True),
    ({"state": "done"}, True),
    ({"state": "failed"}, True),
    ({"state": "stopped"}, True),
    ({"status": "idle", "state": "done"}, True),
    ({"status": "idle", "state": "working"}, False),
    ({"status": "idle", "state": "blocked"}, False),
    ({"status": "busy", "state": "done"}, False),
    ({"status": "waiting"}, False),
    ({"status": "thinking"}, False),
    ({"state": "paused"}, False),
    ({"status": ["idle"]}, False),
    ({}, False),
], ids=str)
def test_at_rest_words(keys, at_rest):
    """Only a word that is known to mean rest does: any other leaves the session's state unknown."""
    session, = read([{"sessionId": "s-1", **keys}]).sessions
    assert session.at_rest is at_rest


def test_waiting_session_says_what_for():
    session, = read([{**ENTRY, "status": "waiting", "waitingFor": "permission prompt"}]).sessions
    assert session == ClaudeSession("needs_operator", "s-1", "harbor crane", "permission prompt", "harbor", at_rest=False)
    assert read([{**ENTRY, "waitingFor": "permission prompt"}]).sessions[0].waiting_for is None


def test_blocked_background_session_without_a_process():
    result = read([{"id": "b-2", "kind": "background", "state": "blocked", "cwd": "quarry", "startedAt": 1}])
    assert result == SessionList((ClaudeSession("needs_operator", "b-2", None, None, "quarry", at_rest=False),), None)


def test_wrong_types_and_empty_texts_read_as_not_known():
    entry = {"sessionId": 3, "id": "", "name": ["x"], "cwd": None, "status": "waiting", "waitingFor": ""}
    assert read([entry]).sessions == (ClaudeSession("needs_operator", None, None, None, None, at_rest=False),)


@pytest.mark.parametrize("data", [
    b"", b"{}", b"null", b'[{"status": "busy"}', b'["\xff"]', b'[{"id": "a", "id": "b"}]', b"[NaN]",
    b"[" * 200 + b"]" * 200,
], ids=["empty", "object", "null", "cut-off", "not-utf8", "key-twice", "nan", "deep"])
def test_parse_refuses(data):
    assert parse_sessions(data) == SessionList((), "claude's output is not a JSON list")


def test_an_empty_list_is_whole():
    assert parse_sessions(b"[]\n") == SessionList((), None)


def test_unknown_entries_are_counted_and_the_rest_kept():
    result = read([ENTRY, 3, PLANTED])
    assert list(result.sessions) == ONE
    assert result.problem == UNKNOWN_FORM.format(bad=2, total=3)


# --- the program --------------------------------------------------------------------------

PRINT = f"print({json.dumps([ENTRY])!r}, flush=True)\n"


def run(tmp_path, environ, seconds=60, grace=5, **keys):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    return list_sessions(environ, cwd=home, seconds=seconds, grace=grace, **keys)


def test_reads_the_list(tmp_path):
    assert run(tmp_path, claude_stand_in(tmp_path / "bin", PRINT)) == SessionList(tuple(ONE), None)


def test_environment_given_is_the_childs(tmp_path):
    env = claude_stand_in(tmp_path / "bin", f"""
import os, sys
if os.environ.get("BERTH") != "east":
    sys.exit(3)
{PRINT}""")
    assert run(tmp_path, {**env, "BERTH": "east"}).problem is None


def test_runs_only_agents_json(tmp_path):
    seen = tmp_path / "seen.json"
    env = claude_stand_in(tmp_path / "bin", f"""
        import json, os, sys
        with open({str(seen)!r}, "w") as handle:
            json.dump([sys.argv[1:], os.getcwd(), sys.stdin.read()], handle)
        print("[]")
    """)
    # This process has something to read, as over ssh: claude must not be given it.
    given = tmp_path / "given"
    given.write_bytes(b"typed by the caller")
    kept = os.dup(0)
    with open(given, "rb") as handle:
        os.dup2(handle.fileno(), 0)
    try:
        assert run(tmp_path, env) == SessionList((), None)
    finally:
        os.dup2(kept, 0)
        os.close(kept)
    argv, cwd, stdin = json.loads(seen.read_bytes())
    assert argv == ["agents", "--json"] and stdin == ""
    assert os.path.samefile(cwd, tmp_path / "home")


def test_missing_program(tmp_path):
    (tmp_path / "bin").mkdir()
    assert run(tmp_path, path_only(tmp_path / "bin")) == SessionList((), "claude was not found on PATH")


def test_program_that_cannot_start(tmp_path):
    (tmp_path / "bin").mkdir()
    broken = tmp_path / "bin" / ("claude.exe" if WINDOWS else "claude")
    broken.write_bytes(b"\x01\x02 no program\n")
    broken.chmod(0o755)
    assert run(tmp_path, path_only(tmp_path / "bin")) == SessionList((), "claude could not be started")


def test_no_folder_to_run_in(tmp_path):
    marker = tmp_path / "ran"
    env = claude_stand_in(tmp_path / "bin", f"open({str(marker)!r}, 'w').close()\nprint('[]')\n")
    result = list_sessions(env, cwd=None, seconds=60, grace=5)
    assert result == SessionList((), "claude could not be started") and not marker.exists()


def test_exit_code_is_reported(tmp_path):
    env = claude_stand_in(tmp_path / "bin", PRINT + f"""
import sys
print({PLANTED!r}, file=sys.stderr)
sys.exit(3)
""")
    assert run(tmp_path, env) == SessionList((), "claude exited with code 3")


def test_relative_path_entry_never_runs(tmp_path, monkeypatch):
    marker = tmp_path / "ran"
    env = claude_stand_in(tmp_path / "bin", f"open({str(marker)!r}, 'w').close()\nprint('[]')\n")
    monkeypatch.chdir(tmp_path / "bin")
    assert run(tmp_path, {**env, "PATH": "."}).problem == "claude was not found on PATH"
    assert not marker.exists()
    assert run(tmp_path, env).problem is None and marker.exists()  # the control


# --- stopping the tree --------------------------------------------------------------------


def test_hang_is_stopped_with_its_tree(tmp_path):
    env, beat = with_grandchild(tmp_path, "time.sleep(60)")
    started = time.monotonic()
    result = run(tmp_path, env, seconds=4, grace=1)
    assert time.monotonic() - started < 10
    assert result == SessionList((), "claude did not answer within the time limit")
    assert_heartbeat_stopped(beat)


@pytest.mark.verifies("gantry:FR-33")
def test_stop_ends_a_hung_claude_and_its_child(tmp_path):
    env, beats = hung_claude(tmp_path)
    said = []  # when `stop` first said true: a deadline from the return would pass with the stop ignored

    def stop():
        if not said and beating(beats):
            said.append(time.monotonic())
        return bool(said)

    assert run(tmp_path, env, stop=stop) == SessionList((), "claude did not answer within the time limit")
    assert_beats_stop(beats, said[0] + 10 - time.monotonic())


@pytest.mark.verifies("gantry:FR-33")
def test_no_claude_is_started_after_the_stop(tmp_path, monkeypatch):
    started, popen = [], subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **keys: started.append(args) or popen(*args, **keys))
    env = claude_stand_in(tmp_path / "bin", PRINT)
    assert run(tmp_path, env, stop=lambda: True) == SessionList((), "claude did not answer within the time limit")
    assert started == []
    assert run(tmp_path, env) == SessionList(tuple(ONE), None) and len(started) == 1  # the control


@pytest.mark.verifies("gantry:FR-33")
@pytest.mark.skipif(not WINDOWS, reason="on Linux nothing ends them")
def test_forced_end_of_gantry_ends_claude_and_its_child(tmp_path):
    env, beats = hung_claude(tmp_path)
    code = ("import os, sys; from gantry.claude_sessions import list_sessions; "
            "list_sessions(dict(os.environ), cwd=sys.argv[1], seconds=60, grace=5)")
    gantry = subprocess.Popen([sys.executable, "-c", code, str(tmp_path)], env={**child_env(ROOT), **env},
                              stdin=subprocess.DEVNULL)
    try:
        wait_for_beats(beats)
    finally:
        gantry.kill()  # TerminateProcess: no handler of Gantry's runs
        gantry.wait(30)
    assert_beats_stop(beats)


def test_leftover_child_is_stopped_after_a_good_exit(tmp_path):
    env, beat = with_grandchild(tmp_path, PRINT)
    started = time.monotonic()
    result = run(tmp_path, env, seconds=50)
    assert time.monotonic() - started < 30
    assert result == SessionList(tuple(ONE), None)
    assert_heartbeat_stopped(beat)


def test_failing_exit_stops_its_tree(tmp_path):
    env, beat = with_grandchild(tmp_path, "sys.exit(1)")
    assert run(tmp_path, env) == SessionList((), "claude exited with code 1")
    assert_heartbeat_stopped(beat)


def test_output_over_the_limit_is_stopped(tmp_path):
    env = claude_stand_in(tmp_path / "bin", """
        import sys
        while True:
            sys.stdout.write("x" * 65536)
    """)
    started = time.monotonic()
    result = run(tmp_path, env, seconds=60)
    assert time.monotonic() - started < 40
    assert result == SessionList((), f"claude's output is larger than {cs.MAX_OUTPUT_BYTES} bytes")
    assert cs.MAX_OUTPUT_BYTES == 1024 * 1024


@pytest.mark.skipif(WINDOWS, reason="a session of its own is POSIX's; a job object holds every child")
def test_output_held_open_by_a_child_of_another_session(tmp_path):
    # The one child that is not stopped (docs/live-snapshot.md): it must not hold the command up.
    env = claude_stand_in(tmp_path / "bin", PRINT + """
import subprocess, sys
subprocess.Popen([sys.executable, "-c", "import time; time.sleep(8)"], stdout=sys.stdout, start_new_session=True)
""")
    started = time.monotonic()
    result = run(tmp_path, env, grace=0.5)
    assert time.monotonic() - started < 7
    assert result == SessionList((), "claude's output did not end")


@pytest.mark.skipif(WINDOWS, reason="a POSIX process group; Windows has no foreground group to leave")
@pytest.mark.parametrize("moment", ["_Drain", "_leader_exited"], ids=["just-started", "waiting"])
def test_interrupt_stops_the_tree(tmp_path, monkeypatch, moment):
    env, beat = with_grandchild(tmp_path, "time.sleep(60)")

    def interrupted(_):
        deadline = time.monotonic() + 30
        while not (beat.exists() and beat.stat().st_size):
            assert time.monotonic() < deadline
            time.sleep(0.02)
        raise KeyboardInterrupt

    monkeypatch.setattr(cs, moment, interrupted)
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path, env)
    assert_heartbeat_stopped(beat)


@pytest.mark.skipif(WINDOWS, reason="SIGCHLD is POSIX's")
def test_reads_the_list_when_child_signals_are_ignored(tmp_path):
    env = claude_stand_in(tmp_path / "bin", PRINT)
    before = signal.signal(signal.SIGCHLD, signal.SIG_IGN)
    try:
        assert run(tmp_path, env) == SessionList(tuple(ONE), None)
    finally:
        signal.signal(signal.SIGCHLD, before)


@pytest.mark.skipif(WINDOWS, reason="os.waitid is POSIX's")
def test_no_waitid_starts_nothing(tmp_path, monkeypatch):
    marker = tmp_path / "ran"
    env = claude_stand_in(tmp_path / "bin", f"open({str(marker)!r}, 'w').close()\nprint('[]')\n")
    monkeypatch.delattr(os, "waitid")
    assert run(tmp_path, env) == SessionList((), "claude cannot be run safely on this system")
    assert not marker.exists()


def test_refused_kill_is_no_fault(monkeypatch):
    """Windows may refuse to kill a process that the job is already ending; the run goes on to wait for it."""
    class Ending:
        pid = 0

        def poll(self):
            return None

        def kill(self):
            raise PermissionError(5, "Access is denied")

    with monkeypatch.context() as patched:
        patched.setattr(os, "name", "nt")
        cs._stop_tree(Ending(), None)


@pytest.mark.skipif(not WINDOWS, reason="job objects are Windows'")
def test_child_is_tied_before_anything_else(tmp_path, monkeypatch):
    order, assign, drain = [], cs._Job.assign, cs._Drain
    monkeypatch.setattr(cs._Job, "assign", lambda job, proc: order.append("assign") or assign(job, proc))
    monkeypatch.setattr(cs, "_Drain", lambda pipe: order.append("drain") or drain(pipe))
    assert run(tmp_path, claude_stand_in(tmp_path / "bin", PRINT)).problem is None
    assert order == ["assign", "drain"]


@pytest.mark.skipif(not WINDOWS, reason="job objects are Windows'")
def test_failed_assignment_kills_the_child(tmp_path, monkeypatch):
    held = []

    def refuse(job, proc):
        held.append(proc)
        return False

    monkeypatch.setattr(cs._Job, "assign", refuse)
    result = run(tmp_path, claude_stand_in(tmp_path / "bin", "import time\ntime.sleep(60)\n"))
    assert result == SessionList((), "claude was stopped: its child processes could not be tied to it")
    assert held[0].poll() is not None


@pytest.mark.skipif(not WINDOWS, reason="job objects are Windows'")
def test_failed_assignment_after_a_good_exit_keeps_the_list(tmp_path, monkeypatch):
    def too_late(job, proc):
        proc.wait(30)
        return False

    monkeypatch.setattr(cs._Job, "assign", too_late)
    assert run(tmp_path, claude_stand_in(tmp_path / "bin", PRINT)) == SessionList(tuple(ONE), None)
