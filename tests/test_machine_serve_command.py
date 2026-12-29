"""`gantry machine-serve` (#281): its command line, and one run of it as a child process.

How the server answers is tests/test_machine_serve.py's to judge, and what is in a snapshot
tests/test_snapshot_writer.py's.
"""

import json
import os
import queue
import signal
import socket
import subprocess
import sys
import threading

import pytest

from gantry import cli, devagent_state, metrics, snapshot_writer
from gantry import machine_serve as ms
from helpers_snapshot import assert_beats_stop, claude_stand_in, hung_claude, read_back, until, wait_for_beats
from helpers_transcripts import STATES
from test_metrics import parsed
from test_samples import ROOT
from test_serve import SIGNALS, Deadline, exchange_to, free_port, parse_reply
from test_snapshot_command import healthy, listing, made, session_id, write_transcripts  # noqa: F401 (a fixture)

PATH = "/snapshot.json"


def arguments(port=9200, *more, address="127.0.0.1", projects=("harbor",)):
    named = [word for name in projects for word in ("--project", name)]
    return ["machine-serve", "--address", address, "--port", str(port), *named, "--machine", "gannet", *more]


def ask(port, target=PATH, *, host="127.0.0.1", extra=(), body=b""):
    head = "\r\n".join([f"GET {target} HTTP/1.1", f"Host: {host}", *extra]) + "\r\n\r\n"
    return parse_reply(exchange_to(("127.0.0.1", port), head.encode("latin-1") + body))


@pytest.fixture
def home(made, tmp_path, monkeypatch):  # noqa: F811
    """The home folder of tests/test_snapshot_command.py, this process's own, and a session in quarry too."""
    write_transcripts(made)
    sessions = [*listing(made), {"sessionId": session_id(9), "cwd": str(made.source("quarry")), "status": "busy",
                                 "name": "quarry crane"}]
    env = claude_stand_in(tmp_path / "bin", f"print({json.dumps(sessions)!r})\n")
    monkeypatch.setenv("PATH", env["PATH"])
    return made


def during(monkeypatch, action):
    """Run `action` once the server listens, in place of the wait for a stop signal."""
    monkeypatch.setattr(ms, "wait_for_stop", lambda caught: action())


@pytest.mark.verifies("gantry:FR-39")
def test_every_interface_is_refused(home, monkeypatch, capsys):
    class Reached(Exception):
        pass

    def bound(self):
        raise Reached

    monkeypatch.setattr(ms._Server, "server_bind", bound)  # so a lost rule fails here and never listens
    for address in ("0.0.0.0", "::", "::0", "::ffff:0.0.0.0", "::ffff:0:0"):
        with pytest.raises(SystemExit) as stop:
            cli.main(arguments(address=address))
        out, err = capsys.readouterr()
        assert (stop.value.code, out) == (2, ""), address
        assert err.splitlines()[-1].endswith("error: argument --address: is the unspecified address; gantry "
                                             "machine-serve never listens on every interface"), address
    with pytest.raises(Reached):  # control
        cli.main(arguments())


LITERAL = "argument --address: must be an IP address (no host name, no zone, not empty)"
PORT = "argument --port: must be a whole number from 1 to 65535"
HOSTNAME = ("argument --hostname: must be a DNS name of letters, digits, '-' and '.', with no port, "
            "and not an IP address")


@pytest.mark.parametrize("args, says", [
    (["machine-serve", "--port", "9200", "--project", "harbor"], "are required: --address"),
    (["machine-serve", "--address", "127.0.0.1", "--project", "harbor"], "are required: --port"),
    (["machine-serve", "--address", "127.0.0.1", "--port", "9200"], "are required: --project"),
    (arguments(address="::ffff:127.0.0.1"),
     "argument --address: is an IPv4-mapped IPv6 address; write the IPv4 address itself"),
    (arguments(address="localhost"), LITERAL),
    (arguments(address=""), LITERAL),
    (arguments(0), PORT),
    (arguments(65536), PORT),
    (arguments("x"), PORT),
    (arguments("9" * 5000), PORT),
    (arguments(9200, "--hostname", "gannet.example:9200"), HOSTNAME),
    (arguments(9200, "--hostname", "two words"), HOSTNAME),
    (arguments(9200, "--hostname", "192.0.2.7"), HOSTNAME),
    (arguments(projects=("ferry",)), "argument --project: no project named ferry in devagent's config"),
    (arguments(9200, "--config", "x.toml"), "unrecognized arguments: --config x.toml"),
    (arguments(9200, "--timeout", "5"), "unrecognized arguments: --timeout 5"),
])
def test_usage_errors(made, tmp_path, monkeypatch, capsys, args, says):  # noqa: F811
    env, marker = healthy(tmp_path, made)
    monkeypatch.setenv("PATH", env["PATH"])
    monkeypatch.setattr(ms, "run", lambda *args, **kw: pytest.fail("it went on to serve"))
    with pytest.raises(SystemExit) as stop:
        cli.main(args)
    out, err = capsys.readouterr()
    assert (stop.value.code, out) == (2, "")
    assert err.startswith("usage: gantry") and says in err.splitlines()[-1]
    assert "quarry" not in err  # the known names are private
    assert not marker.exists()


ASKS_FOR_MORE = {
    "query": {"target": PATH + "?project=quarry"},
    "text": {"target": PATH + "?no-text=0"},
    "header": {"extra": ("X-Project: quarry", "X-No-Text: 0")},
    "body": {"extra": ("Content-Length: 14",), "body": b"project=quarry"},
}


@pytest.mark.verifies("gantry:FR-39")
def test_the_command_line_alone_decides_what_is_served(home, monkeypatch, capsys):
    monkeypatch.setattr(ms, "KEEP_SECONDS", -1)  # so that every answer is from a snapshot of its own
    taken, stops, real = [], [], snapshot_writer.take_snapshot

    def take(projects, **kw):
        taken.append((tuple(projects), kw["text"], kw["machine"], kw["seconds"]))
        stops.append(kw["stop"])
        return real(projects, **kw)

    monkeypatch.setattr(snapshot_writer, "take_snapshot", take)
    port, bodies = free_port(), []

    def answered(**request):
        """A 200, however long a slow machine takes over its first snapshot."""
        replies = []
        until(lambda: replies.append(ask(port, **request)) or replies[-1].status == 200)
        return replies[-1].body

    def requests():
        bodies.append(answered())
        for name, request in ASKS_FOR_MORE.items():
            if "target" in request:
                assert ask(port, **request).status == 404, name
            else:
                bodies.append(answered(**request))

    during(monkeypatch, requests)
    assert cli.main(arguments(port, "--no-text")) == 0
    assert len(bodies) == 3 and len(taken) >= 3
    assert set(taken) == {(("harbor",), False, "gannet", cli.TIMEOUT_DEFAULT)}
    assert all(stop() for stop in stops)  # each was told that the service stopped
    for body in bodies:
        got = read_back(body)
        assert got.projects == ("harbor",) and got.text_left_out is True
        assert len(got.sessions) == 9 and {session.last_said for session in got.sessions} == {None}
        assert {session.site for session in got.sessions} == {"harbor", None}
        assert STATES.encode() not in body and b"quarry crane" not in body
        # A recorded dependency's own words are all that is left of the other project (docs/live-snapshot.md).
        assert body.count(b"quarry") == body.count(b'"quarry:Issue-3"') == 1

    bodies.clear()
    during(monkeypatch, lambda: bodies.append(answered()))
    assert cli.main(arguments(port, projects=("harbor", "quarry"))) == 0  # control: without the two limits
    assert read_back(bodies[0]).projects == ("harbor", "quarry")
    assert STATES.encode() in bodies[0] and b"quarry crane" in bodies[0]
    assert capsys.readouterr().err == ""


def test_metrics_count_the_named_projects_alone(home, monkeypatch, capsys):
    folder = home.planning("quarry") / "Issue-7"
    folder.mkdir(parents=True)
    (folder / "STUCK").write_bytes(b"Kind: question\nReason: Which crane?\n")
    counts = []

    def ask_both():
        """Once a snapshot is there, however long a slow machine takes over its first: both answers are 200 or
        say that there is none."""
        found = []
        until(lambda: found.append(parsed(ask(port, "/metrics").body)) or found[-1][metrics.OK, None, None] == 1)
        replies = []
        until(lambda: replies.append(ask(port)) or replies[-1].status == 200)
        sessions = sum(number for (name, _, _), number in found[-1].items() if name == metrics.SESSIONS)
        assert sessions == len(json.loads(replies[-1].body)["sessions"])
        counts.append((found[-1][metrics.QUESTIONS, None, None], sessions))

    during(monkeypatch, ask_both)
    for projects in (("harbor",), ("harbor", "quarry")):
        port = free_port()
        assert cli.main(arguments(port, projects=projects)) == 0
    assert counts == [(1, 9), (2, 9)]
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("named", [True, False])
def test_names_and_machine_are_passed_on(home, monkeypatch, named):
    port, statuses = free_port(), []
    during(monkeypatch, lambda: statuses.append(ask(port, "/other", host="Gannet.example:9200").status))
    more = ("--hostname", "crane.example", "--hostname", "gannet.example") if named else ()
    assert cli.main(arguments(port, *more)) == 0
    assert statuses == [404 if named else 421]


def test_ctrl_c_before_listening(home, monkeypatch, capsys):
    def interrupted(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(devagent_state, "read_state", interrupted)
    monkeypatch.setattr(ms, "run", lambda *args, **kw: pytest.fail("it went on to serve"))
    assert cli.main(arguments()) == 130
    assert capsys.readouterr() == ("", "")


def test_an_address_in_use_is_exit_1(home, capsys):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        assert cli.main(arguments(held.getsockname()[1])) == 1
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("gantry: error: cannot listen on 127.0.0.1 port ") and err.count("\n") == 1


def start(port, env, cwd, deadline):
    """(the command as a child process, its first line of output)."""
    kept = {k: v for k, v in os.environ.items() if k.upper() != "PATH"}
    child = subprocess.Popen([sys.executable, "-P", "-m", "gantry", *arguments(port)], cwd=cwd,
                             env={**kept, **env, "PYTHONPATH": str(ROOT)}, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0)
    lines = queue.Queue()
    threading.Thread(target=lambda: lines.put(child.stdout.readline()), daemon=True).start()
    try:
        return child, lines.get(timeout=deadline.left())
    except queue.Empty:
        child.kill()
        raise


@pytest.mark.verifies("gantry:FR-39")
@pytest.mark.parametrize("ending", SIGNALS)
def test_child_ends_a_hung_claude(made, tmp_path, ending):  # noqa: F811
    env, beats = hung_claude(tmp_path)
    deadline = Deadline(90)
    for attempt in range(3):  # another process may take the free port first
        port = free_port()
        child, first = start(port, env, tmp_path, deadline)
        if first:
            break
        _, err = child.communicate(timeout=deadline.left())
        assert b"cannot listen" in err and attempt < 2, err
    try:
        assert first.decode().rstrip("\r\n") == f"serving on 127.0.0.1 port {port}"
        with socket.create_connection(("127.0.0.1", port), timeout=deadline.left()) as reader:
            reader.sendall(f"GET {PATH} HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n".encode())
            # Stopped at once, not after the answer: `claude` would then soon reach its own time limit.
            wait_for_beats(beats)
            if ending == "forced":
                child.kill()
                child.wait(timeout=deadline.left())
            else:
                child.send_signal(getattr(signal, ending))
                _, err = child.communicate(timeout=deadline.left())
                assert (child.returncode, err) == (0, b"")
            assert_beats_stop(beats)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=10)
