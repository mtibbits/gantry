"""`gantry snapshot` (#279): its grammar, its exit codes, and what one run leaves behind.

Each run is a child process over a made-up home folder, with a stand-in for claude, unless
a test says otherwise. What is in a snapshot is tests/test_snapshot_writer.py's to judge.
"""

import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone

import pytest

from gantry import cli, live_snapshot, snapshot_writer
from gantry.live_snapshot import STATES as SESSION_STATES
from gantry.live_snapshot import Dependency, NotRead, Session
from helpers_config import append_bytes
from helpers_refresh import assert_heartbeat_stopped
from helpers_snapshot import CHECKLIST, claude_stand_in, made_up_home, path_only, read_back, with_grandchild
from helpers_transcripts import ASKS, ORDER, SENTENCES, STATES, at, dispatch, operator, says, shell_job
from test_samples import ROOT

QUESTION = b"Kind: question\r\nReason: Two berths fit.\r\n"


@pytest.fixture
def made(tmp_path, monkeypatch):
    """The issue's cases in one home folder: harbor with work in it, quarry with its planning folder gone."""
    made = made_up_home(tmp_path, monkeypatch)
    made.write_state("harbor", active="Issue-6", worktree=str(made.worktree("harbor", "Issue-6")), parked=["Issue-7"],
                     context={"Issue-8": {"worktree_path": str(made.worktree("harbor", "Issue-8"))}})
    made.write_issue("harbor", "Issue-6", CHECKLIST)
    made.write_issue("harbor", "Issue-7", CHECKLIST, QUESTION)
    made.write_issue("harbor", "Issue-8", CHECKLIST)
    made.write_depends("harbor", {"Issue-9": ["Issue-6", "quarry:Issue-3"]})
    made.write_state("quarry", active="Issue-3")
    made.planning("quarry").rmdir()
    return made


def session_id(number):
    """An id of the form that names a transcript."""
    return f"00000000-0000-4000-8000-{number:012d}"


def write_transcripts(made):
    """Session 6 waits for a job, 7 is idle and works on an issue that nothing else names, and 8 has none."""
    now = datetime.now(timezone.utc)
    made.transcript(session_id(6), operator(ORDER, at(9, now)), shell_job("j1", at(8, now)), says(ASKS[:22], at(7, now)))
    made.write_issue("harbor", "Issue-4", CHECKLIST)
    made.transcript(session_id(7), operator(ORDER, at(9, now)), dispatch("harbor", "Issue-4", at(8, now)),
                    says(STATES, at(7, now)))


def listing(made):
    """A claude that lists eight sessions: all in harbor but the seventh, which is in no project's folder."""
    def entry(number, cwd, **keys):
        return {"sessionId": session_id(number), "cwd": str(cwd), "status": "busy", **keys}
    return [entry(1, made.worktree("harbor", "Issue-6")), entry(2, made.source("harbor")),
            entry(3, made.source("harbor"), status="waiting", waitingFor="permission prompt"),
            {"id": "b-4", "sessionId": session_id(4), "state": "blocked", "cwd": str(made.source("harbor"))},
            entry(5, made.worktree("harbor", "Issue-8")),
            *(entry(n, made.home if n == 7 else made.source("harbor"), status="idle")
              for n in (6, 7, 8))]


def healthy(tmp_path, made):
    """(environment, marker): a claude that lists the sessions and leaves the marker file when it runs."""
    marker = tmp_path / "claude-ran"
    text = json.dumps(listing(made))
    return claude_stand_in(tmp_path / "bin", f"open({str(marker)!r}, 'w').close()\nprint({text!r})\n"), marker


def snapshot(*args, env, cwd):
    """One `gantry snapshot` run in a child process."""
    kept = {k: v for k, v in os.environ.items() if k.upper() != "PATH"}
    return subprocess.run([sys.executable, "-P", "-m", "gantry", "snapshot", *map(str, args)], cwd=cwd,
                          env={**kept, **env, "PYTHONPATH": str(ROOT)}, capture_output=True, timeout=120)


BOTH = ("--project", "harbor", "--project", "quarry", "--machine", "gannet")


@pytest.mark.verifies("gantry:EI-12", "gantry:FR-33", "gantry:FR-34")
def test_output_passes_the_reader(made, tmp_path):
    write_transcripts(made)
    env, marker = healthy(tmp_path, made)
    ran = snapshot(*BOTH, "--project", "harbor", "--timeout", 60, env=env, cwd=tmp_path)
    assert (ran.returncode, ran.stderr) == (0, b"") and marker.exists()
    assert b"\r" not in ran.stdout and ran.stdout.endswith(b"}\n")
    got = read_back(ran.stdout)
    assert got.projects == ("harbor", "quarry")  # a name given twice counts once
    assert got.sessions[:5] == (
        Session("working", id=session_id(1), site="harbor", issue="Issue-6"),
        Session("working", id=session_id(2), site="harbor"),
        Session("needs_operator", id=session_id(3), waiting_for="permission prompt", site="harbor"),
        Session("needs_operator", id=session_id(4), site="harbor"),
        Session("working", id=session_id(5), site="harbor", issue="Issue-8"))
    assert [(s.state, s.site, s.issue, s.last_said) for s in got.sessions[5:]] == [
        ("waiting_on_job", "harbor", None, "The crane stands ready"), ("idle", "harbor", "Issue-4", STATES),
        ("unknown", "harbor", None, None)]
    assert {session.state for session in got.sessions} == set(SESSION_STATES)
    assert [(i.site, i.issue, i.stuck) for i in got.issues] == [
        ("harbor", "Issue-4", None), ("harbor", "Issue-6", None), ("harbor", "Issue-7", QUESTION.decode()), ("harbor", "Issue-8", None)]
    assert got.dependencies == (Dependency("harbor", "Issue-9", ("Issue-6", "quarry:Issue-3")),)
    assert [(p.part, p.site, p.issue) for p in got.not_read] == [
        ("state", "quarry", None), ("checklist", "quarry", "Issue-3"), ("stuck", "quarry", "Issue-3")]


@pytest.mark.parametrize("args, says", [
    ([], "the following arguments are required: --project"),
    (["--project", "ferry"], "argument --project: no project named ferry in devagent's config"),
    (["--project", "harbor", "--project", "ferry"], "no project named ferry in devagent's config"),
    (["--project", "a\n<b>"], "argument --project: no project named a\\n<b> in devagent's config"),
    (["--project", "../harbor"], "argument --project: no project named ../harbor in devagent's config"),
    (["--project", ""], "argument --project: "),
    (["--project", "harbor", "--timeout", "0"], "argument --timeout: must be a whole number from 1 to 600"),
    (["--project", "harbor", "--timeout", "601"], "argument --timeout: must be a whole number from 1 to 600"),
    (["--project", "harbor", "--timeout", "x"], "argument --timeout: must be a whole number from 1 to 600"),
    (["--project", "harbor", "--timeout", "00010"], "argument --timeout: must be a whole number from 1 to 600"),
    (["--project", "harbor", "--machine", ""], "argument --machine: must be a name"),
    (["--project", "harbor", "--machine", "two words"], "argument --machine: must be a name"),
    (["--project", "harbor", "--config", "x.toml"], "unrecognized arguments: --config x.toml"),
])
def test_usage_errors(made, tmp_path, monkeypatch, capsys, args, says):
    env, marker = healthy(tmp_path, made)
    monkeypatch.setenv("PATH", env["PATH"])
    with pytest.raises(SystemExit) as stop:
        cli.main(["snapshot", *args])
    out, error = capsys.readouterr()
    assert (stop.value.code, out) == (2, "")
    assert error.startswith("usage: gantry") and says in error.splitlines()[-1]
    assert "quarry" not in error  # the known names are private
    assert not marker.exists()


def test_usage_error_of_a_run(made, tmp_path):
    env, marker = healthy(tmp_path, made)
    ran = snapshot("--project", "ferry", env=env, cwd=tmp_path)
    assert (ran.returncode, ran.stdout) == (2, b"") and not marker.exists()
    assert b"no project named ferry in devagent's config" in ran.stderr.splitlines()[-1]


def test_no_installation_config_is_needed(made, tmp_path):
    env, _ = healthy(tmp_path, made)
    empty = tmp_path / "empty"
    empty.mkdir()
    assert snapshot(*BOTH, env=env, cwd=empty).returncode == 0
    assert list(empty.iterdir()) == []


@pytest.mark.verifies("gantry:EI-12", "gantry:FR-33")
@pytest.mark.parametrize("fault, reason", [
    ("missing", "claude was not found on PATH"),
    ("failing", "claude exited with code 3"),
    ("hanging", "claude did not answer within the time limit"),
])
def test_claude_missing_failing_and_hanging(made, tmp_path, fault, reason):
    env, beat = with_grandchild(tmp_path, "sys.exit(3)" if fault == "failing" else "time.sleep(60)")
    if fault == "missing":
        env = path_only(tmp_path)
    started = time.monotonic()
    # Only the hanging one waits for the limit: the others get time for a slow machine's start.
    ran = snapshot(*BOTH, "--timeout", 8 if fault == "hanging" else 60, env=env, cwd=tmp_path)
    assert fault != "hanging" or time.monotonic() - started < 20
    assert (ran.returncode, ran.stderr) == (0, b"")
    got = read_back(ran.stdout)
    assert got.sessions == () and got.not_read[0] == NotRead("sessions", reason)
    assert [p.part for p in got.not_read].count("sessions") == 1
    assert [i.issue for i in got.issues] == ["Issue-6", "Issue-7"] and len(got.dependencies) == 1
    if fault != "missing":
        assert_heartbeat_stopped(beat)


def picture(root):
    """{relative path: (type and mode, size, modification time, bytes)} of all under `root`."""
    found = {}
    for path in sorted(root.rglob("*")):
        info = path.lstat()
        found[path.relative_to(root).as_posix()] = (
            info.st_mode, info.st_size, info.st_mtime_ns, path.read_bytes() if path.is_file() else None)
    return found


@pytest.mark.verifies("gantry:FR-33")
@pytest.mark.parametrize("case", ["healthy", "hanging", "unreadable"])
def test_changes_nothing_in_the_home_folder(made, tmp_path, case):
    env, _ = with_grandchild(tmp_path, "time.sleep(60)") if case == "hanging" else healthy(tmp_path, made)
    write_transcripts(made)
    if case == "unreadable":
        made.transcript(session_id(6), folder="-twice")
        made.state_file("harbor").write_bytes(b"[")
        made.write_issue("harbor", "Issue-7", b"\xff", b"\xff")
    before = picture(made.home)
    assert len(before) > 15
    ran = snapshot(*BOTH, "--timeout", 4, env=env, cwd=tmp_path)
    assert (ran.returncode, ran.stderr) == (0, b"")
    assert picture(made.home) == before
    # Control: one byte more in one file shows.
    append_bytes(made.planning("harbor") / "Issue-6" / "checklist.md", "\n")
    assert picture(made.home) != before


@pytest.mark.verifies("gantry:FR-33")
def test_no_text_command(made, tmp_path):
    write_transcripts(made)
    env, _ = healthy(tmp_path, made)
    said = [text.encode() for text in (*SENTENCES, ASKS[:22])]
    ran = snapshot(*BOTH, "--timeout", 60, "--no-text", env=env, cwd=tmp_path)
    assert (ran.returncode, ran.stderr) == (0, b"")
    got = read_back(ran.stdout)
    assert got.text_left_out is True and {session.last_said for session in got.sessions} == {None}
    assert [text for text in said if text in ran.stdout] == []
    assert got.sessions[2].waiting_for == "permission prompt" and QUESTION.decode() in [i.stuck for i in got.issues]
    full = snapshot(*BOTH, "--timeout", 60, env=env, cwd=tmp_path)
    assert read_back(full.stdout).text_left_out is False and STATES.encode() in full.stdout  # the control


def test_many_large_transcripts_within_the_time_limit(made, tmp_path):
    now = datetime.now(timezone.utc)
    middle = [says("made up " * 100, at(8, now))] * 10_000
    first = made.transcript(session_id(1), operator(ORDER, at(9, now)), middle, says(STATES, at(7, now)))
    assert first.stat().st_size > 10_000_000
    for number in range(2, 21):
        os.link(first, first.with_name(f"{session_id(number)}.jsonl"))
    listed = json.dumps([{"sessionId": session_id(n), "status": "idle", "cwd": str(made.source("harbor"))}
                         for n in range(1, 21)])
    env = claude_stand_in(tmp_path / "bin", f"print({listed!r})\n")
    started = time.monotonic()
    ran = snapshot(*BOTH, "--timeout", 10, env=env, cwd=tmp_path)
    assert time.monotonic() - started < 15 and ran.returncode == 0
    got = read_back(ran.stdout)
    assert [i.issue for i in got.issues] == ["Issue-6", "Issue-7"]
    said = [session.last_said for session in got.sessions]
    # How many are read depends on the machine. The others are never passed over in silence.
    assert len(said) == 20 and STATES in said and set(said) <= {STATES, None}
    assert [n.reason for n in got.not_read if n.part == "transcripts"] == [snapshot_writer.TIME_LIMIT] * (None in said)


@pytest.mark.parametrize("both", [False, True], ids=["output", "output-and-errors"])
def test_output_that_cannot_be_written(made, tmp_path, both):
    env, _ = healthy(tmp_path, made)
    kept = {k: v for k, v in os.environ.items() if k.upper() != "PATH"}
    ran = subprocess.Popen([sys.executable, "-P", "-m", "gantry", "snapshot", *BOTH], cwd=tmp_path,
                           env={**kept, **env, "PYTHONPATH": str(ROOT)}, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT if both else subprocess.PIPE)
    ran.stdout.close()  # as a pipe's reader that has ended does
    if both:
        assert ran.wait(60) == 1
        return
    with ran.stderr:
        error = ran.stderr.read().decode("utf-8")
    assert ran.wait(60) == 1
    assert len(error.splitlines()) == 1 and error.startswith("gantry: error: the snapshot was not written: ")


def test_interrupt_is_quiet(made, monkeypatch, capsys):
    def interrupted(*args, **kw):
        raise KeyboardInterrupt

    monkeypatch.setattr(snapshot_writer, "take_snapshot", interrupted)
    assert cli.main(["snapshot", "--project", "harbor", "--machine", "gannet"]) == 130
    assert capsys.readouterr() == ("", "")


class Interrupted:
    """A standard output on which Ctrl+C arrives during the write."""

    buffer = property(lambda self: self)

    def write(self, data):
        raise KeyboardInterrupt


@pytest.mark.parametrize("stream, code, says", [
    (Interrupted(), 130, ""),
    (None, 1, "gantry: error: the snapshot was not written: standard output is closed\n"),
], ids=["interrupted", "closed-from-the-start"])
def test_output_that_ends_early(made, tmp_path, monkeypatch, capsys, stream, code, says):
    env, _ = healthy(tmp_path, made)
    monkeypatch.setenv("PATH", env["PATH"])
    with monkeypatch.context() as patched:
        patched.setattr(sys, "stdout", stream)
        got = cli.main(["snapshot", "--project", "harbor", "--machine", "gannet"])
    assert (got, capsys.readouterr().err) == (code, says)


def test_output_the_reader_refuses_is_named(made, tmp_path, monkeypatch, capsysbinary):
    env, _ = healthy(tmp_path, made)
    monkeypatch.setenv("PATH", env["PATH"])
    monkeypatch.setattr(live_snapshot, "MAX_BYTES", 100)
    assert cli.main(["snapshot", "--project", "harbor", "--machine", "gannet"]) == 0
    out, err = capsysbinary.readouterr()
    assert json.loads(out)["machine"] == "gannet"
    assert b"larger than 100 bytes" in err and b"fewer projects" in err and len(err.splitlines()) == 1


def test_default_machine_name(made, tmp_path, monkeypatch, capsysbinary):
    """In process: the host's name up to its first dot; a host with no name asks for the flag."""
    env, _ = healthy(tmp_path, made)
    monkeypatch.setenv("PATH", env["PATH"])
    monkeypatch.setattr(socket, "gethostname", lambda: "gannet.example.org")
    assert cli.main(["snapshot", "--project", "harbor"]) == 0
    assert read_back(capsysbinary.readouterr().out).machine == "gannet"
    monkeypatch.setattr(socket, "gethostname", lambda: "")
    with pytest.raises(SystemExit) as stop:
        cli.main(["snapshot", "--project", "harbor"])
    out, err = capsysbinary.readouterr()
    assert (stop.value.code, out) == (2, b"") and b"--machine" in err.splitlines()[-1]
