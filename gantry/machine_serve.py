"""The machine service (#281): `gantry machine-serve`.

    start_server(address, port, keeper, hostnames=...) -> the running server
    run(address, port, hostnames=..., take=...) -> the exit code

It answers two paths, on one address and only to requests addressed to it:
SNAPSHOT_PATH with this machine's live snapshot, and METRICS_PATH with counts
from it for Prometheus (gantry/metrics.py, #339). The request rules and the clean
end are the ones every Gantry server shares (gantry/http_rules.py); the readers
share one snapshot (gantry/snapshot_keeper.py). What is new here is the time
limit for a whole connection, the limit on connections, and a stop that ends
the snapshot under way (docs/machine-service.md).

It must not import gantry/serve.py, the one module that may lead to the fetch
(tests/test_confine_scan.py).
"""

import io
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingTCPServer

from gantry import http_rules, metrics
from gantry.config import error_reason
from gantry.http_rules import (
    CANNOT_LISTEN,
    READ_TIMEOUT_SECONDS,
    SERVING,
    Answers,
    Listener,
    listen_address,
    serve_until_stopped,
    wait_for_stop,
)
from gantry.snapshot_keeper import Keeper, warn
from gantry.snapshot_writer import to_json

SNAPSHOT_PATH, METRICS_PATH = "/snapshot.json", "/metrics"
# A snapshot this old, in seconds, still answers a new reader of the one path or the other.
KEEP_SECONDS, METRICS_KEEP_SECONDS = 5, 30
# Connections at one time; one more is closed unanswered.
MAX_CONNECTIONS = 32
# How long a stop waits for the snapshot under way.
STOP_SECONDS = 5

BODIES = {**http_rules.BODIES, 404: b"404 Not Found\n", 503: b"503 No recent snapshot\n"}
# The kind of a failure alone: its message could hold private text.
FAILED = "gantry: error: a request failed: {kind}"


class _Timed(io.RawIOBase):
    """A connection's socket with one end time for all its reads and sends together.

    A limit on each wait alone would let a client that sends a byte now and then hold its
    place for good. `settimeout`, which the library calls once with the handler's
    `timeout`, sets the end time; before that, no time is left."""

    def __init__(self, sock):
        self._sock, self._end = sock, 0.0

    def settimeout(self, seconds):
        self._end = time.monotonic() + seconds

    def _limited(self):
        left = self._end - time.monotonic()
        if left <= 0:
            raise TimeoutError
        self._sock.settimeout(left)
        return self._sock

    def makefile(self, mode, buffering):
        """The reading side; the library writes through sendall."""
        return io.BufferedReader(self)

    def readable(self):
        return True

    def readinto(self, buffer):
        return self._limited().recv_into(buffer)

    def send(self, data):
        return self._limited().send(data)

    def sendall(self, data):
        self._limited().sendall(data)  # the socket's own limit is for the whole call


class _Handler(Answers, BaseHTTPRequestHandler):
    """One request: the shared checks (Answers), then the path (404), then a recent snapshot. Without one
    the snapshot's path is a 503; the metrics are a 200 that says so, since Prometheus drops an error's body.

    start_server makes a subclass per call that carries the keeper, the bound address,
    the listed names and the time limit."""

    keeper = None
    bodies = BODIES

    def answer(self, target):
        if target == METRICS_PATH:
            return self.reply(200, metrics.metrics_text(self.keeper.get(METRICS_KEEP_SECONDS)), metrics.CONTENT_TYPE)
        if target != SNAPSHOT_PATH:
            return self.refuse(404)
        kept = self.keeper.get(KEEP_SECONDS)
        if kept is None:
            return self.refuse(503)
        self.reply(200, to_json(kept.snapshot), "application/json")


class _Server(Listener, ThreadingTCPServer):
    """`slots` holds a place for each connection. Nothing is printed on the thread that accepts
    connections: a standard error that blocks would stop them all."""

    slots = None

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except Exception:  # the system has no thread to give: as if there were no place
            self.slots.release()
            raise  # to the library, which calls handle_error and closes the connection

    def process_request_thread(self, request, client_address):
        try:
            try:
                self.finish_request(request, client_address)
            finally:
                self.shutdown_request(request)
                self.slots.release()
        except ConnectionError:
            pass  # the client went away
        except Exception as e:
            warn(FAILED.format(kind=type(e).__name__))  # with the place given back, since it may block

    def finish_request(self, request, client_address):
        super().finish_request(_Timed(request), client_address)

    def handle_error(self, request, client_address):
        pass  # not the library's traceback; process_request_thread names a request's failure


def start_server(address, port, keeper, *, hostnames=(), seconds=READ_TIMEOUT_SECONDS,
                 connections=MAX_CONNECTIONS):
    """Bind `address` (text) on `port` (0: a free one), start serving on a daemon thread and
    return the running server; stop it with shutdown() then server_close(). A connection
    lasts `seconds` at most. AddressRefused for an address no server may listen on; the
    bind's OSError is let out."""
    bound = listen_address(address)
    handler = type("Handler", (_Handler,), {
        "keeper": keeper, "bound": bound, "hostnames": tuple(hostnames), "timeout": seconds})
    server_class = type("Server", (_Server,), {"address_family": socket.AF_INET6} if bound.version == 6 else {})
    server = server_class((str(bound), port), handler)
    server.slots = threading.Semaphore(connections)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def run(address, port, *, hostnames, take, until=None) -> int:
    """`gantry machine-serve`: start the server, print SERVING once it listens, wait, then stop.

    `take(stop)` takes a snapshot. The wait is `until()` (a test's), or by default until SIGINT
    or SIGTERM. 0 then, with the snapshot under way ended; 1 with one `gantry: error:` line for
    an address it cannot listen on.
    """
    keeper, stopped = Keeper(take), False
    try:
        server = start_server(address, port, keeper, hostnames=hostnames)
    except OSError as e:
        warn("gantry: error: " + CANNOT_LISTEN.format(address=address, port=port, reason=error_reason(e)))
        return 1

    def wait(caught):
        nonlocal stopped
        wait_for_stop(caught)
        stopped = True
        keeper.stop(STOP_SECONDS)  # while the signals are still caught

    try:
        serve_until_stopped(server, SERVING.format(address=address, port=server.server_address[1]),
                            until=until, wait=wait)
    finally:
        # A snapshot that ignores the stop, as when a drive does not answer, is waited for once.
        keeper.stop(0 if stopped else STOP_SECONDS)
    return 0
