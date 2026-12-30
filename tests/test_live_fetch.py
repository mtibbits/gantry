"""The fetch (#282): gantry/live_fetch.py against servers on this machine.

The slow cases run at the same time, in two batches that each run once: `ended`, whose cases all end by
themselves, and `hanging`, whose cases end only by the time limit. A hanging case asserts its reason, not a time.
The certificate and key are helpers_live_fetch.PEM: made up, for gannet.example, trusted by nothing but these tests.
"""

import ssl
import subprocess
import sys
import threading
import time
from datetime import timedelta

import pytest

import helpers_lanes as lanes
import helpers_live_fetch as h
from gantry import live_fetch as lf
from gantry import live_snapshot as ls
from gantry.config import load_config
from gantry.live_records import PlanningRecords, prefer_records
from gantry.sites import config_roots
from helpers_config import copy_samples, replace_bytes, write_config
from helpers_demo import child_env
from test_lanes_page import machine_line
from test_live_snapshot import REFERENCE, SITES, named
from test_samples import ROOT
from test_worksite_page import tree

pytestmark = pytest.mark.verifies("gantry:EI-12")

LIMIT = 1000  # the size limit of batch A
GOOD = b'{"good": true}'
FLOOD = 64 * 1024 * 1024


@pytest.fixture
def serve():
    with h.serving() as start:
        yield start


def alive(name):
    return [thread for thread in threading.enumerate() if thread.name == name]


def left(name, seconds, besides=0):
    """The threads of that name, once there are no more than `besides` or the seconds are over."""
    until = time.monotonic() + seconds
    while len(alive(name)) > besides and time.monotonic() < until:
        time.sleep(0.01)
    return alive(name)


def one(address, seconds=10, limit=LIMIT):
    return lf.fetch_all({"it": address}, seconds, limit)["it"]


# --- batch A: cases that end by themselves ----------------------------------------------------

ANSWERS = {
    "good": (h.body_of(GOOD), (GOOD, None)),
    "good_chunked": (h.chunked(GOOD[:5], GOOD[5:]), (GOOD, None)),
    "good_no_length": (h.head() + GOOD, (GOOD, None)),
    "good_identity": (h.body_of(GOOD, "Content-Encoding: identity"), (GOOD, None)),
    "exact_limit": (h.body_of(b"x" * LIMIT), (b"x" * LIMIT, None)),
    "exact_limit_chunked": (h.chunked(b"x" * LIMIT), (b"x" * LIMIT, None)),
    "redirect_304": (h.head("304 Not Modified"), (None, lf.REFUSED)),
    "error_404": (h.head("404 Not Found", "Content-Length: 0"), (None, lf.WRONG_STATUS)),
    "error_503": (h.head("503 Busy", "Content-Length: 4") + b"busy", (None, lf.WRONG_STATUS)),
    "error_204": (h.head("204 No Content"), (None, lf.WRONG_STATUS)),
    "oversized_declared": (h.head("200 OK", f"Content-Length: {LIMIT + 1}"), (None, lf.TOO_LARGE)),
    "oversized_undeclared": (h.head() + b"x" * (LIMIT + 1), (None, lf.TOO_LARGE)),
    "oversized_chunked": (h.chunked(b"x" * LIMIT, b"x"), (None, lf.TOO_LARGE)),
    # The body is small: the bound on the whole answer is what ends this one.
    "oversized_headers": (h.head("200 OK", *(f"X-{i}: " + "x" * 60000 for i in range(6)), "Content-Length: 14") + GOOD,
                          (None, lf.TOO_LARGE)),
    "chunk_minus_five": (h.head("200 OK", "Transfer-Encoding: chunked") + b"-5\r\n" + GOOD, (None, lf.NO_ANSWER)),
    "compressed_content": (h.body_of(GOOD, "Content-Encoding: gzip"), (None, lf.REFUSED)),
    "compressed_transfer": (h.head("200 OK", "Transfer-Encoding: gzip, chunked") + b"0\r\n\r\n", (None, lf.REFUSED)),
    # http.client leaves the chunk marks in the first of these, and reads only the first header of the second.
    "chunked_and_a_space": (h.head("200 OK", "Transfer-Encoding: chunked ") + b"0\r\n\r\n", (None, lf.REFUSED)),
    "chunked_and_another": (h.head("200 OK", "Transfer-Encoding: chunked", "Transfer-Encoding: gzip") + b"0\r\n\r\n",
                            (None, lf.REFUSED)),
    "cut_short_declared": (h.head("200 OK", "Content-Length: 50") + GOOD, (None, lf.NO_ANSWER)),
    "cut_short_chunked": (h.chunked(GOOD, end=b"50\r\nhalf"), (None, lf.NO_ANSWER)),
    "cut_short_headers": (b"HTTP/1.1 200 OK\r\nContent-Le", (None, lf.NO_ANSWER)),
    "not_http": (b"SSH-2.0-nothing\r\n", (None, lf.NO_ANSWER)),
    "closed_at_once": (b"", (None, lf.NO_ANSWER)),
}
OTHERS = {
    "redirect_301": lf.REFUSED,
    "no_listener": lf.REFUSED,
    "closed_in_handshake": lf.NO_ANSWER,
    "name_not_found": lf.NO_ANSWER,
    "label_too_long": lf.NO_ANSWER,
}


@pytest.fixture(scope="module")
def ended():
    """(results, servers) of batch A: every case at once, with ten seconds for each."""
    with h.serving() as start, h.closed_port() as closed, pytest.MonkeyPatch.context() as patch:
        h.names(patch, {})
        servers = {name: start(h.says(data)) for name, (data, _) in ANSWERS.items()}
        target = servers["target"] = start(h.says(h.body_of(GOOD)))
        location = f"Location: {target.url()}"
        servers["redirect_301"] = start(h.says(h.head("301 Moved Permanently", location, "Content-Length: 0")))
        servers["chunk_minus_one"] = start(
            h.flood(h.head("200 OK", "Transfer-Encoding: chunked") + b"-1\r\n", FLOOD))
        servers["closed_in_handshake"] = start(h.reads_then_closes, raw=True)
        addresses = {name: servers[name].url() for name in (*ANSWERS, "redirect_301", "chunk_minus_one")}
        addresses["no_listener"] = f"http://{h.LOOPBACK}:{closed}/"
        addresses["closed_in_handshake"] = servers["closed_in_handshake"].url(scheme="https")
        addresses["name_not_found"] = "http://heron.example/"
        addresses["label_too_long"] = "http://" + "a" * 64 + "/"
        yield lf.fetch_all(addresses, 10, LIMIT), servers


@pytest.mark.parametrize("case", [*ANSWERS, *OTHERS])
def test_answer(ended, case):
    results, _ = ended
    assert results[case] == (ANSWERS[case][1] if case in ANSWERS else (None, OTHERS[case]))


def test_results_are_in_the_order_asked(ended):
    results, _ = ended
    assert list(results)[:len(ANSWERS)] == list(ANSWERS)


def test_redirect_is_not_followed(ended):
    _, servers = ended
    assert (servers["redirect_301"].connections, servers["target"].connections) == (1, 0)


def test_an_endless_chunk_is_not_read_to_its_end(ended):
    # An older http.client reads a chunk of size -1 without a limit, so the bound on the whole answer ends it. A
    # newer one (3.15.3) refuses the size itself, as each does for -5.
    results, servers = ended
    assert results["chunk_minus_one"] in ((None, lf.TOO_LARGE), (None, lf.NO_ANSWER))
    assert servers["chunk_minus_one"].sent < FLOOD / 2


def test_the_request(serve, monkeypatch):
    server = serve(h.says(h.body_of(GOOD)))
    h.names(monkeypatch, {"gannet.example": [h.LOOPBACK], "::1": [h.LOOPBACK]})
    assert one(server.url("/api/v1/query?query=up", host="gannet.example")) == (GOOD, None)
    assert one(server.url("", host="[::1]")) == (GOOD, None)
    named, bracketed = [data.decode("ascii").split("\r\n") for data in server.received]
    assert named[0] == "GET /api/v1/query?query=up HTTP/1.1" and bracketed[0] == "GET / HTTP/1.1"
    assert sorted(named[1:]) == ["", "", "Accept-Encoding: identity", "Accept: application/json", "Connection: close",
                                 f"Host: gannet.example:{server.port}"]
    assert f"Host: [::1]:{server.port}" in bracketed


# --- batch B: cases that only the time limit ends ----------------------------------------------

SECONDS = 1.5
HANGING = ("silent", "drip_headers", "drip_body", "drip_chunks", "silent_tls", "drip_tls", "lookup_hangs")


@pytest.fixture(scope="module")
def hanging():
    """(results, the seconds the call took, the fetch threads alive a second later) of batch B."""
    released = threading.Event()
    with h.serving() as start, pytest.MonkeyPatch.context() as patch:
        h.names(patch, {"heron.example": h.stuck(released), "tern.example": ["192.0.2.10", "192.0.2.11"]})
        h.connects(patch, refuse=["192.0.2.10"], silent=["192.0.2.11"])
        addresses = {
            "silent": start(h.never).url(),
            "drip_headers": start(h.drip(b"HTTP/1.1 200 OK\r\nX-Slow: ", b"x")).url(),
            "drip_body": start(h.drip(h.head("200 OK", "Content-Length: 900"), b"x")).url(),
            "drip_chunks": start(h.drip(h.head("200 OK", "Transfer-Encoding: chunked"), b"1\r\nx\r\n")).url(),
            "silent_tls": start(h.never, raw=True).url(scheme="https"),
            "drip_tls": start(h.drip(b"\x16\x03\x03\x40\x00", b"\x02"), raw=True).url(scheme="https"),
            "lookup_hangs": "http://heron.example/",
            "refused_then_silent": "http://tern.example/",
            "good": start(h.says(h.body_of(GOOD))).url(),
        }
        lf.fetch_all({"warm": addresses["silent_tls"]}, 0.01, LIMIT)  # the trust store is read once per process
        began = time.monotonic()
        results = lf.fetch_all(addresses, SECONDS, LIMIT)
        took = time.monotonic() - began
        try:
            yield results, took, left("gantry-fetch", 1)
        finally:
            released.set()


@pytest.mark.parametrize("case", HANGING)
def test_hanging_machine_gives_no_answer(hanging, case):
    results, _, _ = hanging
    assert results[case] == (None, lf.NO_ANSWER)


def test_refused_then_silent_is_refused(hanging):
    """The second address ends at the time limit itself: the refusal must be told before it."""
    results, _, _ = hanging
    assert results["refused_then_silent"] == (None, lf.REFUSED)


def test_others_are_ready_within_the_limit_plus_one_second(hanging):
    results, took, _ = hanging
    assert results["good"] == (GOOD, None)
    assert SECONDS * 0.9 < took < SECONDS + 1


def test_fetch_threads_end(hanging):
    _, _, late = hanging
    assert late == []


# --- names --------------------------------------------------------------------------------------


def test_a_stuck_lookup_is_not_repeated(serve, monkeypatch):
    server, released = serve(h.says(h.body_of(GOOD))), threading.Event()
    asked = h.names(monkeypatch, {"plover.example": h.stuck(released, h.LOOPBACK)})
    before = len(alive("gantry-lookup"))
    addresses = {path: server.url(path, host="plover.example") for path in ("/one", "/two")}
    try:
        for _ in range(5):
            assert set(lf.fetch_all(addresses, 0.05, LIMIT).values()) == {(None, lf.NO_ANSWER)}
        assert asked == ["plover.example"] and len(alive("gantry-lookup")) == before + 1
    finally:
        released.set()
    assert len(left("gantry-lookup", 5, besides=before)) <= before
    # Nothing is kept from it: the next fetch looks the name up again.
    assert lf.fetch_all(addresses, 10, LIMIT) == dict.fromkeys(addresses, (GOOD, None))
    assert len(asked) > 1


EXITS = """
import socket, time
socket.getaddrinfo = lambda *args, **kwargs: time.sleep(60)
from gantry import live_fetch
print(live_fetch.fetch_all({"gannet": "http://gannet.example/"}, 0.2, 1000)["gannet"][1])
"""


def test_a_stuck_lookup_does_not_hold_the_exit():
    ran = subprocess.run([sys.executable, "-P", "-B", "-c", EXITS], env=child_env(ROOT), capture_output=True,
                         timeout=20)
    assert (ran.returncode, ran.stdout.split(), ran.stderr) == (0, [b"no", b"answer"], b"")


def test_next_address_is_tried(serve, monkeypatch):
    server = serve(h.says(h.body_of(GOOD)))
    h.names(monkeypatch, {"tern.example": ["192.0.2.11", h.LOOPBACK]})
    waits = h.connects(monkeypatch, silent=["192.0.2.11"])
    assert one(server.url(host="tern.example"), 1) == (GOOD, None)
    assert 0 < waits["192.0.2.11"] <= 0.25


def test_an_answer_replaces_a_refusal(serve, monkeypatch):
    """One address refuses, the next answers with nothing: what the one that answered did is told."""
    server = serve(h.says(b""))
    h.names(monkeypatch, {"tern.example": ["192.0.2.10", h.LOOPBACK]})
    h.connects(monkeypatch, refuse=["192.0.2.10"])
    assert one(server.url(host="tern.example")) == (None, lf.NO_ANSWER)


# --- where it goes and what it trusts -----------------------------------------------------------


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_no_proxy_variable_is_used(serve, monkeypatch, scheme):
    proxy = serve(h.says(h.body_of(b"the proxy")))
    target = serve(h.says(h.body_of(GOOD))) if scheme == "http" else serve(h.reads_then_closes, raw=True)
    for name in ("http_proxy", "https_proxy", "all_proxy"):
        for variable in (name, name.upper()):
            monkeypatch.setenv(variable, proxy.url(""))
    for variable in ("no_proxy", "NO_PROXY"):
        monkeypatch.setenv(variable, "")
    result = one(target.url(scheme=scheme))
    assert (proxy.connections, target.connections) == (0, 1)
    if scheme == "http":
        assert result == (GOOD, None)
    else:
        assert target.received[0][:1] == b"\x16"  # a TLS record, not a CONNECT for a proxy


def test_certificates_are_checked(serve, monkeypatch):
    server = serve(h.says(h.body_of(GOOD)), tls=h.server_context())
    h.names(monkeypatch, {"gannet.example": [h.LOOPBACK], "heron.example": [h.LOOPBACK]})
    gannet, heron = (server.url(host=host, scheme="https") for host in ("gannet.example", "heron.example"))
    assert one(gannet) == (None, lf.REFUSED)  # the system's trust store does not know it
    context = lf._trust.__wrapped__()
    context.load_verify_locations(h.PEM)
    monkeypatch.setattr(lf, "_trust", lambda: context)
    assert one(gannet) == (GOOD, None)
    assert one(heron) == (None, lf.REFUSED)  # a trusted certificate of another name


def test_trust_settings(tmp_path, monkeypatch):
    log = tmp_path / "keys.log"
    monkeypatch.setenv("SSLKEYLOGFILE", str(log))
    context = lf._trust.__wrapped__()
    assert (context.verify_mode, context.check_hostname) == (ssl.CERT_REQUIRED, True)
    assert context.keylog_filename is None and not log.exists()


def test_no_trust_store(serve, monkeypatch):
    """With no trust store no certificate can be checked; the http machines are fetched all the same."""
    def broken():
        raise ssl.SSLError("no store")

    monkeypatch.setattr(lf, "_trust", broken)
    plain, secure = serve(h.says(h.body_of(GOOD))), serve(h.never, raw=True)
    got = lf.fetch_all({"gannet": secure.url(scheme="https"), "tern": plain.url()}, 10, LIMIT)
    assert got == {"gannet": (None, lf.REFUSED), "tern": (GOOD, None)}
    assert secure.connections == 0


@pytest.mark.parametrize("address", ["file:" + "///snapshot.json", "ftp://gannet.example/s3cret"])
def test_scheme_is_checked(address):
    with pytest.raises(ValueError, match="http or https") as refused:
        lf.fetch_all({"gannet": address}, 1, LIMIT)
    assert address not in str(refused.value)


def test_nothing_to_fetch():
    assert lf.fetch_all({}, 1, LIMIT) == {}


# --- a build ------------------------------------------------------------------------------------------

# In a process of its own: an audit hook cannot be removed. The last lines are the control.
NO_SOCKET = """
import sys

def hook(event, args):
    if event.startswith("socket."):
        raise RuntimeError(event)

sys.addaudithook(hook)
from gantry.cli import main
code = main(["build", "--config", sys.argv[1]])
print("fetch imported:", "gantry.live_fetch" in sys.modules)
import socket
try:
    socket.socket()
except RuntimeError as refused:
    print("the hook raised:", refused)
sys.exit(code)
"""


@pytest.mark.verifies("gantry:BRule-3")
def test_a_build_with_only_addresses_opens_no_socket(tmp_path):
    copy = copy_samples(tmp_path)
    names = ("gannet", "tern", "plover")
    for name in names:
        replace_bytes(copy / "gantry.sample.toml", f'file = "live/{name}.json"',
                      f'url = "http://{name}.example/snapshot.json"')
    replace_bytes(copy / "gantry.sample.toml", 'file = "live/health.json"', 'url = "http://prometheus.example:9090"')
    ran = subprocess.run([sys.executable, "-P", "-B", "-c", NO_SOCKET, str(copy / "gantry.sample.toml")],
                         env=child_env(ROOT), capture_output=True, timeout=60)
    assert ran.returncode == 0, ran.stderr.decode("utf-8", "replace")
    assert ran.stdout.decode("utf-8").splitlines()[-2:] == ["fetch imported: False",
                                                            "the hook raised: socket.__new__"]
    page = tree((copy / "out" / "lanes.html").read_bytes().decode("utf-8"))
    for n, name in enumerate(names):
        assert machine_line(page, n) == (f"{name}: health unknown (not read by a build); "
                                         "snapshot not read by a build")


# --- the configured machines ----------------------------------------------------------------------


def configured(tmp_path, urls, tail=""):
    tail = '\n[machine.plover]\nfile = "plover.json"\n' + "".join(
        f'\n[machine.{name}]\nurl = "{url}"\n' for name, url in urls.items()) + tail
    return load_config(write_config(tmp_path, tail=tail))


def test_fetch_machines_asks_the_configured_addresses(tmp_path, monkeypatch):
    urls = {"tern": "https://tern.example/snapshot.json", "gannet": "http://gannet.example/"}
    asked = []
    monkeypatch.setattr(lf, "fetch_all", lambda *given: asked.append(given) or "the results")
    assert lf.fetch_machines(configured(tmp_path, urls, "\n[live]\nfetch_timeout_seconds = 7\n")) == "the results"
    ((addresses, seconds, limit),) = asked
    assert list(addresses.items()) == list(urls.items()) and (seconds, limit) == (7, ls.MAX_BYTES)


def test_fetched_bytes_are_read(tmp_path, serve):
    config = configured(tmp_path, {"gannet": serve(h.says(h.body_of(named("gannet")))).url()})
    got = ls.read_machines(config, config_roots(config), SITES, REFERENCE, answers=lf.fetch_machines(config))
    assert {name: (m.status, m.reason) for name, m in got.items()} == {
        "plover": (ls.MISSING, "the snapshot does not exist"), "gannet": (ls.READ, None)}


# --- the last snapshots ---------------------------------------------------------------------------

NO_SESSIONS = (ls.NotRead("sessions", "claude did not answer"),)


def snapshot(name="gannet", minutes=0, not_read=()):
    return lanes.snapshot(name, lanes.record(6), taken_at=lanes.TAKEN + timedelta(minutes=minutes), not_read=not_read)


def read(taken, status=ls.READ):
    return {taken.machine: ls.MachineSnapshot(taken.machine, status, taken, None if status == ls.READ else "a reason")}


def gone(status=ls.MISSING, name="gannet"):
    return {name: ls.MachineSnapshot(name, status, None, lf.NO_ANSWER)}


def test_last_snapshot_is_kept_when_a_machine_goes():
    last, taken, missing = lf.LastSnapshots(), snapshot(), gone()
    assert last.keep(read(taken)) == ({"gannet": taken}, {"gannet": taken})
    kept = last.keep(missing)
    assert kept.read == kept.with_sessions == {"gannet": taken} and kept.read["gannet"].taken_at == lanes.TAKEN
    # It is never the machine's own result, and what is read from it is marked as past.
    assert missing == gone()
    got = prefer_records(PlanningRecords(lanes.TAKEN, (), ()), missing, last_read=kept.read, sites=["harbor"])
    assert got["harbor", "Issue-6"].source.past is True


def test_a_snapshot_without_its_sessions_is_kept_for_its_records():
    last, whole, part = lf.LastSnapshots(), snapshot(), snapshot(minutes=1, not_read=NO_SESSIONS)
    last.keep(read(whole))
    assert last.keep(read(part)) == ({"gannet": part}, {"gannet": whole})
    old = snapshot(minutes=2)
    assert last.keep(read(old, ls.OLD)) == ({"gannet": old}, {"gannet": old})
    for status in (ls.UNREADABLE, ls.UNKNOWN_VERSION, ls.MISSING):
        assert last.keep(gone(status)) == ({"gannet": old}, {"gannet": old})


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_an_earlier_snapshot_never_replaces_a_later_one(order):
    last, taken = lf.LastSnapshots(), [snapshot(minutes=n) for n in (0, 1)]
    for n in order:
        kept = last.keep(read(taken[n]))
    assert kept == ({"gannet": taken[1]}, {"gannet": taken[1]})


def test_the_given_mapping_is_a_copy():
    last, taken = lf.LastSnapshots(), snapshot()
    first = last.keep(read(taken))
    first.read.clear()
    first.with_sessions["heron"] = taken
    second = last.keep({})
    assert second == ({"gannet": taken}, {"gannet": taken})
    last.keep(read(snapshot("tern")))
    assert list(second.read) == list(second.with_sessions) == ["gannet"]


def test_keep_from_many_threads():
    """What is kept in the end is right whatever the order; that the lock is needed is not shown here."""
    last, gate, names = lf.LastSnapshots(), threading.Barrier(8), ("gannet", "tern", "plover", "heron")

    def keep(n):
        gate.wait()
        for minutes in range(n, 400, 8):
            last.keep(read(snapshot(names[minutes % 4], minutes)))

    threads = [threading.Thread(target=keep, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    want = {name: snapshot(name, 396 + n) for n, name in enumerate(names)}
    assert last.keep({}) == (want, want)
