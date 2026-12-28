"""The fetch (#282): the one module of Gantry that opens a network connection.

    fetch_all(addresses, seconds, limit) -> {key: (bytes, None) or (None, reason)}
    fetch_machines(config) -> the same, for each `[machine.<name>]` table with a `url`
    LastSnapshots().keep(results) -> the last snapshots of each machine, for as long as the process runs

It connects only to addresses the installation config names, and only `gantry
serve` may import it (tests/test_confine_scan.py): a module that a build uses
too, such as gantry/live_snapshot.py, takes the answers from its caller.

Every address is asked at the same time, each in a daemon thread of its own,
and one deadline holds for the whole call: the lookup of the name, the
connection, TLS and every read get the time that is left. So a machine that is
off neither delays nor hides another, and one that sends a byte now and then
cannot hold the call. A name lookup cannot be cancelled: one that is stuck
keeps its thread, a later fetch waits for that one in place of starting
another, and no thread holds the process's exit.

Nothing else is trusted or followed: no redirect, no compressed answer, no
proxy setting of the environment, no body over the limit, and no certificate
that the system's trust store does not vouch for. The reasons are fixed words
that quote no address and no answer, since a page shows them.
docs/live-snapshot.md states which failure gives which.
"""

import io
import socket
import ssl
import threading
import time
from functools import cache
from http.client import HTTPConnection, HTTPException
from typing import NamedTuple
from urllib.parse import urlsplit

from gantry.live_snapshot import MAX_BYTES, Snapshot, lists_sessions

NO_ANSWER, REFUSED, WRONG_STATUS, TOO_LARGE = "no answer", "refused", "wrong status", "too large"
REASONS = (NO_ANSWER, REFUSED, WRONG_STATUS, TOO_LARGE)

DEFAULT_PORTS = {"http": 80, "https": 443}
# What an answer may take beside its body: the status line, the headers and the marks between chunks.
EXTRA_BYTES = 256 * 1024
# The most of the time limit that one address of a name gets to connect while another is left to try.
CONNECT_SHARE = 0.25


class _Failed(Exception):
    """The fetch of one address is over, with one of REASONS."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class _Deadline:
    def __init__(self, seconds):
        self._at = time.monotonic() + seconds

    def left(self) -> float:
        return max(0.0, self._at - time.monotonic())

    def need(self) -> float:
        """The time left, for a socket: never 0, which would mean "do not wait" there."""
        left = self.left()
        if left == 0:
            raise TimeoutError
        return left


# --- the name ---------------------------------------------------------------------------------


class _Lookup:
    """One name lookup in a thread of its own; `addresses` is set before `done`."""

    def __init__(self, key):
        self._key, self.addresses, self.done = key, (), threading.Event()

    def run(self):
        host, port = self._key
        try:
            self.addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError):  # no such name; a name DNS cannot hold
            pass
        finally:
            with _lock:
                del _lookups[self._key]
            self.done.set()


_lookups = {}  # (host, port) -> the _Lookup that is running
_lock = threading.Lock()


def _addresses(host, port, deadline):
    """What the name stands for. A lookup that is still running is joined, never repeated, so each configured
    address holds one stuck thread at most."""
    key = (host, port)
    with _lock:
        lookup = _lookups.get(key)
        if lookup is None:
            lookup = _Lookup(key)
            # Started, then stored: a thread that cannot start leaves nothing for a later fetch to wait on.
            threading.Thread(target=lookup.run, name="gantry-lookup", daemon=True).start()
            _lookups[key] = lookup
    if not lookup.done.wait(deadline.left()) or not lookup.addresses:
        raise _Failed(NO_ANSWER)
    return lookup.addresses


# --- the connection ---------------------------------------------------------------------------


@cache
def _trust():
    """The TLS settings: the certificate and its host name are checked against the system's trust store, which is
    read once per process. Not ssl.create_default_context, which also writes the keys to the file that
    SSLKEYLOGFILE names."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    return context


def _connect(slot, addresses, seconds, deadline):
    """A connection to the first address that takes one. A refusal is in `slot` at once: the next address may
    take all the time that is left, and the caller does not wait longer."""
    for i, (family, kind, protocol, _, address) in enumerate(addresses):
        others = len(addresses) - i - 1
        wait = deadline.need()
        if others:
            wait = min(seconds * CONNECT_SHARE, wait / (others + 1))
        connection = None
        try:
            connection = socket.socket(family, kind, protocol)
            connection.settimeout(wait)
            connection.connect(address)
        except OSError as e:
            if connection is not None:
                connection.close()
            if isinstance(e, ConnectionRefusedError):
                slot[0] = (None, REFUSED)
        else:
            slot[0] = (None, NO_ANSWER)
            return connection
    raise _Failed(slot[0][1])


def _secured(connection, host, context, deadline):
    connection.settimeout(deadline.need())
    try:
        return context.wrap_socket(connection, server_hostname=host)
    except (ssl.SSLEOFError, ssl.SSLZeroReturnError):  # it broke off, which is no refusal
        raise _Failed(NO_ANSWER) from None
    except ssl.SSLError:
        raise _Failed(REFUSED) from None


class _Reader(io.RawIOBase):
    """The answer's bytes, each read in the time that is left. It also bounds the whole answer: its
    headers too, and a chunk of size -1, which an older http.client reads without a limit."""

    def __init__(self, connection, deadline, most):
        self._connection, self._deadline, self._left = connection, deadline, most

    def readable(self):
        return True

    def readinto(self, buffer):
        self._connection.settimeout(self._deadline.need())
        count = self._connection.recv_into(buffer)
        self._left -= count
        if self._left < 0:
            raise _Failed(TOO_LARGE)
        return count


class _Wire:
    """What http.client gets in place of a socket, so it neither connects nor waits by itself."""

    def __init__(self, connection, deadline, most):
        self._connection, self._deadline, self._most = connection, deadline, most

    def sendall(self, data):
        self._connection.settimeout(self._deadline.need())
        self._connection.sendall(data)

    def makefile(self, mode):
        return io.BufferedReader(_Reader(self._connection, self._deadline, self._most))

    def close(self):
        """The fetch closes the connection itself."""


# --- one answer -------------------------------------------------------------------------------


def _body(response, limit) -> bytes:
    if 300 <= response.status < 400:
        raise _Failed(REFUSED)
    if response.status != 200:
        raise _Failed(WRONG_STATUS)
    for name, plain in (("Content-Encoding", "identity"), ("Transfer-Encoding", "chunked")):
        # Compared as http.client does, which leaves the marks of a coding it does not know in the body.
        if response.getheader(name, plain).lower() != plain:
            raise _Failed(REFUSED)
    if (response.length or 0) > limit:
        raise _Failed(TOO_LARGE)
    data = response.read(limit + 1)
    if len(data) > limit:
        raise _Failed(TOO_LARGE)
    # Cut short in the body, or in the headers. http.client says neither when it is given a size.
    if response.length or not data:
        raise _Failed(NO_ANSWER)
    return data


def _ask(slot, address, context, seconds, limit, deadline) -> bytes:
    if address.scheme == "https" and context is None:  # no certificate can be checked
        raise _Failed(REFUSED)
    port = address.port or DEFAULT_PORTS[address.scheme]
    connection = _connect(slot, _addresses(address.hostname, port, deadline), seconds, deadline)
    try:
        if address.scheme == "https":
            connection = _secured(connection, address.hostname, context, deadline)
        http = HTTPConnection(address.hostname, port)
        http.default_port = DEFAULT_PORTS[address.scheme]
        http.sock = _Wire(connection, deadline, limit + EXTRA_BYTES)
        target = (address.path or "/") + (f"?{address.query}" if address.query else "")
        http.request("GET", target, headers={"Accept": "application/json", "Connection": "close"})
        return _body(http.getresponse(), limit)
    finally:
        connection.close()


def _fetch(slot, *asked):
    """One address, in a thread of its own; `slot` holds its result so far."""
    try:
        slot[0] = (_ask(slot, *asked), None)
    except _Failed as e:
        slot[0] = (None, e.reason)
    except (OSError, HTTPException, ValueError):  # ValueError: http.client on a chunk size of -5
        # The refusal of an address stands when the time ran out before the next one was tried.
        pass


# --- the doors --------------------------------------------------------------------------------


def fetch_all(addresses, seconds, limit) -> dict:
    """{key: (the body, None) or (None, one of REASONS)}, for {key: an http or https address} in its order.

    Every address is asked at once, and the call ends `seconds` after it began at the latest. A body of more than
    `limit` bytes is dropped. The caller takes each address from the installation config."""
    asked = {key: urlsplit(address) for key, address in addresses.items()}
    if any(address.scheme not in DEFAULT_PORTS for address in asked.values()):
        raise ValueError("an address to fetch must be http or https")
    context = None
    if any(address.scheme == "https" for address in asked.values()):
        # Before the clock starts, and once: reading the store is slow on Windows, and holds the other threads.
        try:
            context = _trust()
        except OSError:  # ssl.SSLError is one
            pass
    deadline, slots, threads = _Deadline(seconds), {}, []
    for key, address in asked.items():
        # The result until there is another: a thread that is late, or that breaks, leaves it.
        slot = slots[key] = [(None, NO_ANSWER)]
        threads.append(threading.Thread(target=_fetch, args=(slot, address, context, seconds, limit, deadline),
                                        name="gantry-fetch", daemon=True))
        threads[-1].start()
    for thread in threads:
        thread.join(deadline.left())
    return {key: slot[0] for key, slot in slots.items()}


def fetch_machines(config) -> dict:
    """fetch_all for every machine with a `url`: what live_snapshot.read_machines takes as `answers`."""
    urls = {name: machine.url for name, machine in config.machines.items() if machine.url is not None}
    return fetch_all(urls, config.live.fetch_timeout_seconds, MAX_BYTES)


# --- the last snapshots -------------------------------------------------------------------------


class Last(NamedTuple):
    """The last snapshots of the machines, one mapping for each reader."""

    read: dict[str, Snapshot]  # the last one read: prefer_records' `last_read`, and the board's machine line
    with_sessions: dict[str, Snapshot]  # the last one that could read its sessions: decide_lanes' `last_read`


class LastSnapshots:
    """The last snapshots of each machine, in memory only, so that a page can say what a machine that is gone was
    doing when it was last heard from. Their times are their own `taken_at`. A machine's own result stays what it
    is: nothing here is shown as current. Safe to use from many threads."""

    def __init__(self):
        self._lock = threading.Lock()
        self._last = Last({}, {})

    def keep(self, results) -> Last:
        """Keep what live_snapshot.read_machines gave, and return copies of all that is kept. An earlier snapshot
        never replaces a later one, so two fetches that overlap may end in either order."""
        with self._lock:
            for name, result in results.items():
                if result.snapshot is not None:
                    _keep_later(self._last.read, name, result.snapshot)
                    if lists_sessions(result.snapshot):
                        _keep_later(self._last.with_sessions, name, result.snapshot)
            return Last(dict(self._last.read), dict(self._last.with_sessions))


def _keep_later(kept, name, snapshot):
    if name not in kept or kept[name].taken_at <= snapshot.taken_at:
        kept[name] = snapshot
