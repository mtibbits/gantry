"""The machine service (#281), gantry/machine_serve.py, over a real socket on the loopback address.

The rules it shares with `gantry serve` are tests/test_http_rules.py's and tests/test_serve.py's to judge in
full; here each is seen to hold for this server too. Snapshots come from a stand-in that a test lets go, but
where a hung `claude` must end. The command line is tests/test_machine_serve_command.py's.

A client sees the end of its connection before the server has its place back, so a test that needs
a place again asks until it is answered.
"""

import dataclasses
import json
import os
import signal
import socket
import socketserver
import struct
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone

import pytest

from gantry import http_rules, live_fetch, metrics
from gantry import machine_serve as ms
from gantry import snapshot_keeper as sk
from gantry.live_snapshot import MAX_BYTES, Dependency, IssueRecord, NotRead, Session, Snapshot, StoppedBefore
from gantry.snapshot_writer import take_snapshot, to_json
from helpers_snapshot import assert_beats_stop, hung_claude, made_up_home, read_back, until, wait_for_beats
from test_metrics import parsed
from test_serve import (
    LINGER,
    THREE_HEADERS,
    Deadline,
    _raw_reply,
    assert_port_free,
    exchange,
    exchange_to,
    free_port,
    parse_reply,
    request,
)
from test_snapshot_keeper import Clocks, Full, Taker, clocks, ends  # noqa: F401 (two are fixtures)

PLANTED = "PLANTED-7f3a"
PATH = "/snapshot.json"
ASKING = f"GET {PATH} HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n".encode()
NONE_RECENT = b"503 No recent snapshot\n"
TAKEN = datetime(2026, 12, 20, 10, 11, 12, tzinfo=timezone.utc)
LONG = 30  # a wait that no passing test sits out


def snapshot(taken_at=TAKEN, text="ready"):
    """A snapshot with `text` in every field that can hold a session's or an issue's own words."""
    return Snapshot(
        machine="gannet", taken_at=taken_at, utc_offset_minutes=60, projects=("harbor",), text_left_out=False,
        sessions=(Session("idle", id=text, name=text, waiting_for=text, site="harbor", issue=text, last_said=text,
                          stopped_before=StoppedBefore(4, text)),),
        issues=(IssueRecord("harbor", text, text, text),),
        dependencies=(Dependency("harbor", text, (text,)),),
        not_read=(NotRead("sessions", text, "harbor", text),))


class Snapshots(Taker):
    """A `take` whose every call waits for its own end(), and then gives a real Snapshot."""

    def __call__(self, stop):
        return snapshot(super().__call__(stop).taken_at)


@pytest.fixture
def taker(clocks):  # noqa: F811
    made = Snapshots(clocks)
    yield made
    for call in made.calls:
        call.go.set()


@pytest.fixture(autouse=True)
def quick_shutdown(monkeypatch):
    """shutdown() waits for serve_forever's next poll, 0.5 s by default."""
    real = ms._Server.serve_forever
    monkeypatch.setattr(ms._Server, "serve_forever", lambda self: real(self, poll_interval=0.01))


def at_once(stop):
    return snapshot()


@contextmanager
def serving(take=at_once, *, address="127.0.0.1", clocks=sk._clocks, **kwargs):  # noqa: F811
    """The server on a free port, with a keeper of its own; always stopped and closed."""
    server = ms.start_server(address, 0, sk.Keeper(take, clocks=clocks), **kwargs)
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def never(stop):
    raise AssertionError("a snapshot was taken")


class Asking(threading.Thread):
    """One request, for the snapshot unless `path` says otherwise, on a thread of its own."""

    def __init__(self, address, path=PATH):
        super().__init__(daemon=True)
        self.address, self.asking = address, ASKING.replace(PATH.encode(), path.encode())
        self.start()

    def run(self):
        self.reply = parse_reply(exchange_to(self.address, self.asking))

    def got(self):
        self.join(LONG)
        assert not self.is_alive()
        return self.reply


def answered(server):
    """Whether a request is answered now; a connection that found no place is closed or reset instead."""
    try:
        return request(server, PATH).status == 200
    except OSError:
        return False


def taken_at(reply):
    assert reply.status == 200, reply.raw[:200]
    return datetime.fromisoformat(json.loads(reply.body)["taken_at"])


def closed_after(sock, start, deadline):
    """The seconds from `start` until the server ends the connection, which must send nothing."""
    sock.settimeout(deadline.left())
    try:
        assert sock.recv(1024) == b""
    except ConnectionError:
        pass
    return time.monotonic() - start


# --- the answers --------------------------------------------------------------------------


@pytest.mark.verifies("gantry:FR-39")
def test_snapshot_is_answered():
    with serving() as server:
        got, head = request(server, PATH), request(server, PATH, method="HEAD")
    assert got.status == 200 and got.body == to_json(snapshot())
    assert got.header("Content-Type") == "application/json"
    assert got.header("Content-Length") == str(len(got.body))
    assert read_back(got.body, TAKEN).taken_at == TAKEN
    assert (head.status, head.body) == (200, b"")
    for name in ("Content-Type", "Content-Length"):
        assert head.header(name) == got.header(name)


@pytest.mark.verifies("gantry:FR-39")
def test_gantrys_own_fetch_reads_it():
    """The two ends together: gantry/live_fetch.py is the reader this service is for."""
    with serving() as server:
        url = f"http://127.0.0.1:{server.server_address[1]}{PATH}"
        body, reason = live_fetch.fetch_all({"gannet": url}, LONG, MAX_BYTES)["gannet"]
    assert reason is None and read_back(body, TAKEN).taken_at == TAKEN


@pytest.mark.verifies("gantry:FR-39")
def test_other_paths_are_404():
    with serving(never) as server:
        for target in ("/", "/index.html", PATH + "/", "/" + PATH, PATH + "?project=quarry", PATH + "#x",
                       "/%73napshot.json", "http" + "://127.0.0.1" + PATH, "*"):
            reply = request(server, target)
            assert (reply.status, reply.body) == (404, b"404 Not Found\n"), target


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "BREW", "get"])
def test_other_methods_are_405(method):
    with serving(never) as server:
        for target in (PATH, "/other"):
            reply = request(server, target, method=method, extra=("Content-Length: 0",))
            assert reply.status == 405 and reply.header("Allow") == "GET, HEAD"


@pytest.mark.verifies("gantry:FR-39")
def test_host_rule():
    with serving(hostnames=("gannet.example",)) as server:
        for host in ("127.0.0.1", f"127.0.0.1:{server.server_address[1]}", "GANNET.example:9200"):
            assert request(server, PATH, hosts=(host,)).status == 200, host
        for hosts in (("other.example",), (), ("127.0.0.1", "other.example"), ("127.0.0.1", "127.0.0.1")):
            for target, method in ((PATH, "GET"), ("/other", "GET"), (PATH, "POST")):
                assert request(server, target, hosts=hosts, method=method).status == 421, (hosts, target, method)


EVERY_STATUS = {
    200: lambda server: request(server, PATH),
    400: _raw_reply([f"GET {PATH} extra HTTP/1.1", "Host: 127.0.0.1"]),
    404: lambda server: request(server, "/other"),
    405: lambda server: request(server, PATH, method="PUT"),
    414: lambda server: request(server, "/" + "a" * 70000),
    421: lambda server: request(server, PATH, hosts=("other.example",)),
    431: _raw_reply([f"GET {PATH} HTTP/1.1", "Host: 127.0.0.1", *(f"X-Many-{n}: 1" for n in range(150))]),
    503: lambda server: request(server, PATH),
}


@pytest.mark.parametrize("status", sorted(EVERY_STATUS))
def test_every_response_carries_the_three_headers(status):
    def failing(stop):
        raise OSError

    with serving(failing if status == 503 else at_once) as server:
        reply = EVERY_STATUS[status](server)
    assert reply.status == status, reply.raw[:200]
    for name, value in THREE_HEADERS:
        assert reply.header(name) == value, name


@pytest.mark.verifies("gantry:FR-39")
def test_a_request_body_is_never_read():
    # A server that waited for the body would wait longer than this client does.
    with serving(seconds=60) as server:
        for method, status in (("GET", 200), ("POST", 405)):
            reply = request(server, PATH, method=method, extra=("Content-Length: 1000",), deadline=Deadline(20))
            assert reply.status == status


def test_ipv6_with_a_bracketed_host():
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as probe:
            probe.bind(("::1", 0))
    except OSError:
        pytest.skip("IPv6 loopback is not available here")
    with serving(address="::1") as server:
        assert request(server, PATH, hosts=("[::1]:9200",)).status == 200
        assert request(server, PATH, hosts=("::1",)).status == 421


@pytest.mark.verifies("gantry:FR-39")
@pytest.mark.parametrize("address", ["0.0.0.0", "::", "::ffff:0.0.0.0"])
def test_start_server_refuses_every_interface(address, monkeypatch):
    def bound(self):
        raise AssertionError("a refused address reached the bind")

    monkeypatch.setattr(ms._Server, "server_bind", bound)  # so a lost rule fails here and never listens
    with pytest.raises(http_rules.AddressRefused):
        ms.start_server(address, 0, sk.Keeper(never))


# --- one snapshot for many readers --------------------------------------------------------


@pytest.mark.verifies("gantry:FR-39")
def test_ten_readers_cause_one_snapshot(taker, clocks, ends):  # noqa: F811
    with serving(taker, clocks=clocks) as server:
        asking = [Asking(server.server_address) for _ in range(10)]
        until(lambda: ends and ends[0].waiting == 10)
        taker.call(1).end()
        bodies = {reader.got().body for reader in asking}
        assert len(bodies) == 1 and len(taker.calls) == 1
        assert taken_at(asking[0].reply).timestamp() == int(clocks.wall)


@pytest.mark.parametrize("age, status", [(60, 200), (120, 503), (None, 503)])
def test_a_hanging_snapshot(taker, clocks, ends, age, status):  # noqa: F811
    first = int(clocks.wall)
    with serving(taker, clocks=clocks) as server:
        if age is not None:
            asking = Asking(server.server_address)
            taker.call(1).end()
            assert asking.got().status == 200
            clocks.go(age)
        start = time.monotonic()
        reply = request(server, PATH)
        assert time.monotonic() - start < 10  # the wait below is the bound; this one leaves a slow machine room
        assert ends[-1].timeouts == [2] and not ends[-1].is_set()
        assert reply.status == status
        if status == 200:
            assert taken_at(reply).timestamp() == first
        else:
            assert reply.body == NONE_RECENT


def test_a_slow_snapshot_is_not_reused(taker, clocks, ends):  # noqa: F811
    with serving(taker, clocks=clocks) as server:
        asking = Asking(server.server_address)
        until(lambda: ends and ends[0].waiting == 1)
        clocks.go(6)
        taker.call(1).end()
        waited = asking.got()
        assert waited.status == 200
        again = request(server, PATH)  # it starts a second, which hangs
        assert len(taker.calls) == 2 and again.body == waited.body


# --- the metrics --------------------------------------------------------------------------

METRICS = "/metrics"


def whole(taken_at=TAKEN):
    """A snapshot with everything read: one session at work and one held question, with PLANTED in every text."""
    return dataclasses.replace(
        snapshot(taken_at, PLANTED), not_read=(), sessions=(Session("working", name=PLANTED, last_said=PLANTED),),
        issues=(IssueRecord("harbor", PLANTED, PLANTED, f"Kind: question\nReason: {PLANTED}\n"),))


class Whole(Taker):
    """As Snapshots, but nothing is missing from what it gives."""

    def __call__(self, stop):
        return whole(super().__call__(stop).taken_at)


@pytest.fixture
def whole_taker(clocks):  # noqa: F811
    made = Whole(clocks)
    yield made
    for call in made.calls:
        call.go.set()


def metric(reply, name, *label):
    assert reply.status == 200, reply.raw[:200]
    return parsed(reply.body).get((name, *(label or (None, None))))


def first_kept(server, taker):  # noqa: F811
    """Have the keeper take its first snapshot."""
    asking = Asking(server.server_address)
    taker.call(1).end()
    assert asking.got().status == 200


@pytest.mark.verifies("gantry:FR-40", "gantry:EI-15")
def test_metrics_are_answered(clocks):  # noqa: F811
    with serving(lambda stop: whole(), clocks=clocks) as server:
        got, head = request(server, METRICS), request(server, METRICS, method="HEAD")
    assert got.status == 200
    assert got.body == metrics.metrics_text(sk.Kept(whole(), 0.0, clocks()))
    assert got.header("Content-Type") == "text/plain; version=0.0.4; charset=utf-8"
    assert got.header("Content-Length") == str(len(got.body))
    assert (head.status, head.body) == (200, b"")
    for name in ("Content-Type", "Content-Length"):
        assert head.header(name) == got.header(name)
    assert PLANTED.encode() not in got.raw and PLANTED.encode() in to_json(whole())


def test_metrics_follow_the_request_rules():
    def failing(stop):
        raise OSError

    def check(server, status, target=METRICS, **asked):
        reply = request(server, target, **asked)
        assert reply.status == status, (target, asked)
        for name, value in THREE_HEADERS:
            assert reply.header(name) == value, (name, target, asked)
        return reply

    with serving(lambda stop: whole(), hostnames=("gannet.example",)) as server:
        for host in ("127.0.0.1", "Gannet.example:9200"):  # the second as Prometheus sends it
            check(server, 200, hosts=(host,))
        for hosts in (("other.example",), (), ("127.0.0.1", "other.example"), ("127.0.0.1", "127.0.0.1")):
            check(server, 421, hosts=hosts)
        for method in ("POST", "PUT", "get"):
            assert check(server, 405, method=method).header("Allow") == "GET, HEAD"
        for target in (METRICS + "/", "/" + METRICS, METRICS + "?project=quarry", "/%6detrics", "/Metrics"):
            check(server, 404, target)
    with serving(failing) as server:
        assert check(server, 200).body == metrics.metrics_text(None)


@pytest.mark.verifies("gantry:FR-40")
def test_metrics_use_a_snapshot_up_to_30_seconds_old(whole_taker, clocks):  # noqa: F811
    first = int(clocks.wall)
    with serving(whole_taker, clocks=clocks) as server:
        first_kept(server, whole_taker)
        for age in (20, 30):
            clocks.go(age - (clocks.steady - 1000))
            assert metric(request(server, METRICS), metrics.TAKEN) == first
        assert len(whole_taker.calls) == 1
        clocks.go(1)
        asking = Asking(server.server_address, METRICS)
        whole_taker.call(2).end()
        assert metric(asking.got(), metrics.TAKEN) == first + 31


def test_both_addresses_share_one_snapshot(whole_taker, clocks):  # noqa: F811
    first = int(clocks.wall)
    with serving(whole_taker, clocks=clocks) as server:
        first_kept(server, whole_taker)
        clocks.go(20)
        assert metric(request(server, METRICS), metrics.TAKEN) == first
        assert len(whole_taker.calls) == 1
        asking = Asking(server.server_address)
        whole_taker.call(2).end()
        assert taken_at(asking.got()).timestamp() == first + 20
        assert metric(request(server, METRICS), metrics.TAKEN) == first + 20
        assert len(whole_taker.calls) == 2


@pytest.mark.verifies("gantry:FR-40")
@pytest.mark.parametrize("age", [60, 120, None])
def test_metrics_with_a_hanging_snapshot(whole_taker, clocks, ends, age):  # noqa: F811
    first = int(clocks.wall)
    with serving(whole_taker, clocks=clocks) as server:
        if age is not None:
            first_kept(server, whole_taker)
            clocks.go(age)
        start = time.monotonic()
        reply = request(server, METRICS)
        assert time.monotonic() - start < 10  # as in test_a_hanging_snapshot: the wait below is the bound
    assert ends[-1].timeouts == [2] and not ends[-1].is_set()
    if age == 60:
        assert metric(reply, metrics.OK) == 1 and metric(reply, metrics.TAKEN) == first
        assert metric(reply, metrics.SESSIONS, "state", "working") == metric(reply, metrics.QUESTIONS) == 1
    else:
        assert (reply.status, reply.body) == (200, metrics.metrics_text(None))


def test_a_failure_of_the_metrics_prints_its_kind_alone(monkeypatch, capfd):
    def fails(kept):
        raise ValueError(PLANTED)

    monkeypatch.setattr(metrics, "metrics_text", fails)
    printed = []

    def whole_line():
        printed.append(capfd.readouterr())
        return "".join(err for _, err in printed).endswith("\n")

    with serving(lambda stop: whole()) as server:
        assert request(server, METRICS).raw == b""
        until(whole_line)
    printed.append(capfd.readouterr())
    assert ("".join(out for out, _ in printed), "".join(err for _, err in printed)) == (
        "", "gantry: error: a request failed: ValueError\n")


# --- the limits ---------------------------------------------------------------------------


def test_silent_and_dripping_clients_are_cut_off():
    deadline = Deadline()
    with serving(seconds=1.5) as server:
        address = server.server_address
        with socket.create_connection(address, timeout=LONG) as silent, \
                socket.create_connection(address, timeout=LONG) as dripping:
            start = time.monotonic()

            def drip():
                try:
                    while time.monotonic() < start + LONG:
                        dripping.sendall(b"G")
                        time.sleep(0.1)
                except OSError:
                    pass  # cut off

            thread = threading.Thread(target=drip, daemon=True)
            thread.start()
            assert request(server, PATH).status == 200
            assert time.monotonic() - start < 1, "too slow to tell: the two may have been cut off by now"
            for sock in (silent, dripping):
                assert 1 < closed_after(sock, start, deadline) < 10
        thread.join(LONG)


@pytest.mark.parametrize("sips", [False, True], ids=["takes nothing", "sips"])
def test_a_client_too_slow_to_take_the_answer_is_cut_off(monkeypatch, sips):
    """One that sips lets each send through in time, so a limit on each wait alone would let it keep its place."""
    bodies = [b"x" * (64 * 1024 * 1024)]
    monkeypatch.setattr(ms, "to_json", lambda taken: bodies.pop() if bodies else to_json(taken))
    with serving(seconds=1.5, connections=1) as server, socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 64 * 1024)
        sock.settimeout(LONG)
        sock.connect(server.server_address)
        start = time.monotonic()
        sock.sendall(ASKING)

        def sip():
            try:
                while time.monotonic() < start + LONG and sock.recv(64 * 1024):
                    time.sleep(0.05)
            except OSError:
                pass  # cut off

        if sips:
            threading.Thread(target=sip, daemon=True).start()
        until(lambda: not bodies)
        until(lambda: answered(server))
        assert 1 < time.monotonic() - start < 10


def test_a_silent_client_does_not_delay_the_stop():
    server = ms.start_server("127.0.0.1", 0, sk.Keeper(at_once), seconds=LONG, connections=1)
    with socket.create_connection(server.server_address, timeout=LONG):
        until(lambda: not answered(server))  # it has the one place
        start = time.monotonic()
        server.shutdown()
        server.server_close()
        assert time.monotonic() - start < 10


def test_connections_over_the_limit_are_closed():
    deadline = Deadline()
    with serving(seconds=LONG, connections=3) as server:
        address = server.server_address
        silent = [socket.create_connection(address, timeout=LONG) for _ in range(3)]
        try:
            with socket.create_connection(address, timeout=LONG) as fourth:
                assert closed_after(fourth, time.monotonic(), deadline) < 10
            for sock in silent:
                sock.settimeout(0.05)
                with pytest.raises(TimeoutError):
                    sock.recv(1)  # still open
        finally:
            for sock in silent:
                sock.close()
        until(lambda: answered(server))


def test_a_slot_comes_back_when_no_thread_starts(monkeypatch, capfd):
    real, failures = socketserver.ThreadingMixIn.process_request, [RuntimeError(PLANTED)]

    def process_request(self, *args):
        if failures:
            raise failures.pop()
        real(self, *args)

    monkeypatch.setattr(socketserver.ThreadingMixIn, "process_request", process_request)
    with serving(connections=1) as server:
        with socket.create_connection(server.server_address, timeout=LONG) as sock:
            assert closed_after(sock, time.monotonic(), Deadline()) < 10
        assert failures == []
        until(lambda: answered(server))
    assert capfd.readouterr() == ("", "")


def test_a_standard_error_that_blocks_stops_nobody(monkeypatch):
    full, failures = Full(), [ValueError(PLANTED)]

    def fails_once(taken):
        if failures:
            raise failures.pop()
        return to_json(taken)

    monkeypatch.setattr(ms, "to_json", fails_once)
    monkeypatch.setattr(sys, "stderr", full)
    try:
        with serving(connections=1) as server:
            assert request(server, PATH).raw == b""
            assert full.asked.wait(LONG)
            until(lambda: answered(server))
    finally:
        full.go.set()


def test_the_times():
    assert (ms.SNAPSHOT_PATH, ms.KEEP_SECONDS, ms.MAX_CONNECTIONS, ms.STOP_SECONDS) == (PATH, 5, 32, 5)
    assert "timeout" not in vars(ms._Handler) and ms._Handler.timeout == http_rules.READ_TIMEOUT_SECONDS == 10
    assert sk.WAIT_SECONDS < 3
    with serving() as server:
        assert server.RequestHandlerClass.timeout == 10
        assert [server.slots.acquire(blocking=False) for _ in range(33)] == [True] * 32 + [False]


# --- what it prints -----------------------------------------------------------------------


@pytest.mark.parametrize("fails", [None, "take", "to_json", "client"])
def test_nothing_private_is_printed(monkeypatch, capfd, fails):
    def take(stop):
        if fails == "take":
            raise ValueError(PLANTED)
        return snapshot(text=PLANTED)

    def written(taken):
        if fails == "to_json":
            raise ValueError(PLANTED)
        return to_json(taken) + (b" " * (32 * 1024 * 1024) if fails == "client" else b"")

    monkeypatch.setattr(ms, "to_json", written)
    asked = (f"GET {PATH} HTTP/1.1\r\nHost: 127.0.0.1\r\nX-Note: {PLANTED}\r\n\r\n").encode()
    expected = {"take": "gantry: warning: the snapshot was not taken: ValueError\n",
                "to_json": "gantry: error: a request failed: ValueError\n"}.get(fails, "")
    with serving(take, connections=1) as server:
        if fails == "client":
            with socket.create_connection(server.server_address, timeout=LONG) as sock:
                sock.sendall(asked)
                assert sock.recv(1024).startswith(b"HTTP/1.0 200")
                # Linger 0: closing resets the connection while the answer is being written.
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack(LINGER, 1, 0))
        else:
            body = exchange(server, asked)
            assert (PLANTED.encode() in body) is (fails is None)  # control: it was there to print
        for target, host in (("/" + PLANTED, "127.0.0.1"), (PATH, PLANTED)):
            until(lambda: _refused(server, target, host))
        printed = []

        def whole():
            printed.append(capfd.readouterr())
            return "".join(err for _, err in printed) == expected

        until(whole)
    printed.append(capfd.readouterr())
    assert ("".join(out for out, _ in printed), "".join(err for _, err in printed)) == ("", expected)


def _refused(server, target, host):
    try:
        return request(server, target, hosts=(host,)).status in (404, 421)
    except OSError:
        return False  # no place yet


# --- the stop -----------------------------------------------------------------------------


def run(take, port, **kwargs):
    return ms.run("127.0.0.1", port, hostnames=(), take=take, **kwargs)


def test_run_prints_the_line_then_stops_clean(capfd):
    port, statuses = free_port(), []

    def ask():
        statuses.append(Asking(("127.0.0.1", port)).got().status)

    assert run(at_once, port, until=ask) == 0
    assert statuses == [200]
    assert capfd.readouterr() == (f"serving on 127.0.0.1 port {port}\n", "")
    assert_port_free(port)


@pytest.mark.verifies("gantry:FR-39")
def test_a_stop_signal_ends_a_hung_claude(tmp_path, monkeypatch, capfd):
    made_up_home(tmp_path, monkeypatch)
    env, beats = hung_claude(tmp_path)
    numbers, port, order = (signal.SIGINT, signal.SIGTERM), free_port(), []
    before = [signal.getsignal(number) for number in numbers]

    def take(stop):
        return take_snapshot(["harbor"], machine="gannet", environ={**os.environ, **env}, seconds=60, text=False,
                             stop=stop)

    def spied(owner, name):
        real = getattr(owner, name)

        def call(self, *args):
            order.append(name)
            return real(self, *args)

        monkeypatch.setattr(owner, name, call)

    spied(sk.Keeper, "stop")
    spied(ms._Server, "shutdown")
    real_wait = ms.wait_for_stop

    def wait_for_stop(caught):
        reply = Asking(("127.0.0.1", port)).got()
        assert (reply.status, reply.body) == (503, NONE_RECENT)
        wait_for_beats(beats)
        signal.raise_signal(signal.SIGINT)
        real_wait(caught)

    monkeypatch.setattr(ms, "wait_for_stop", wait_for_stop)
    assert run(take, port) == 0
    assert_beats_stop(beats)
    assert order == ["stop", "shutdown", "stop"]
    assert [signal.getsignal(number) for number in numbers] == before
    assert_port_free(port)
    assert capfd.readouterr() == (f"serving on 127.0.0.1 port {port}\n", "")


def test_a_snapshot_that_ignores_the_stop_is_waited_for_once(taker, ends, monkeypatch):  # noqa: F811
    port = free_port()
    monkeypatch.setattr(ms, "STOP_SECONDS", 0.05)

    def wait_for_stop(caught):
        assert Asking(("127.0.0.1", port)).got().status == 503

    monkeypatch.setattr(ms, "wait_for_stop", wait_for_stop)
    assert run(taker, port) == 0
    assert ends[0].timeouts == [2, 0.05, 0]
    assert len(taker.calls) == 1 and taker.call(1).stop()


def test_the_snapshot_is_stopped_on_every_way_out(ends, monkeypatch):  # noqa: F811
    port, calls, stopped = free_port(), [], []

    def take(stop):
        calls.append(stop)
        until(stop)
        stopped.append(True)
        return snapshot()

    class Closed:
        def write(self, text):
            Asking(("127.0.0.1", port))  # a reader comes before the line can be printed
            until(lambda: calls)
            raise OSError("closed")

        def flush(self):
            pass

    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", Closed())
        with pytest.raises(OSError, match="closed"):
            run(take, port)
    assert stopped == [True] and ms.STOP_SECONDS in ends[0].timeouts
    assert_port_free(port)


def test_run_cannot_listen(capfd):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        port = held.getsockname()[1]
        assert run(never, port, until=never) == 1
    out, err = capfd.readouterr()
    assert out == "" and err.startswith(f"gantry: error: cannot listen on 127.0.0.1 port {port}: ")
    assert err.count("\n") == 1
