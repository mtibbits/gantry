"""Loopback servers and names for the fetch tests (#282).

A plain module, not a test module; it resolves like helpers_config. Every server listens on a free port of the
loopback address, and `names` answers for made-up hosts, so no test asks a real resolver or leaves this machine.
"""

import socket
import ssl
import threading
import time
from contextlib import contextmanager, suppress
from pathlib import Path

LOOPBACK = "127.0.0.1"
# A made-up, self-signed certificate for gannet.example with its key, in the repository on purpose: nothing trusts
# it but these tests, so it protects nothing.
PEM = Path(__file__).parent / "fixtures" / "live_fetch" / "gannet.example.pem"


class Server:
    """One loopback server: `handler(conn, server)` runs in a thread of its own for each connection.

    The whole request is read first, into `received`: a socket closed on unread bytes gives a Windows client a
    reset, now and then, in place of the answer. With `raw`, the handler gets the connection unread. With `tls`,
    a server context, the handshake comes first."""

    def __init__(self, handler, *, raw=False, tls=None):
        self.handler, self.raw, self.tls = handler, raw, tls
        self.stop, self.connections, self.received, self.sent = threading.Event(), 0, [], 0
        self.listener = socket.create_server((LOOPBACK, 0))
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def url(self, path="/snapshot.json", *, host=LOOPBACK, scheme="http"):
        return f"{scheme}://{host}:{self.port}{path}"

    def _accept(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:  # closed
                return
            self.connections += 1
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        try:
            with conn:
                if self.tls is not None:
                    conn = self.tls.wrap_socket(conn, server_side=True)
                with conn:
                    if not self.raw:
                        self.received.append(read_request(conn))
                    self.handler(conn, self)
        except OSError:  # the client went, or refused the certificate
            pass

    def close(self):
        self.stop.set()
        with suppress(OSError):  # Windows, where the close alone ends the accept
            self.listener.shutdown(socket.SHUT_RDWR)
        self.listener.close()


@contextmanager
def serving():
    """A function that starts a Server, each one closed at the end."""
    started = []

    def start(handler, **options):
        started.append(Server(handler, **options))
        return started[-1]

    try:
        yield start
    finally:
        for server in started:
            server.close()


def read_request(conn):
    data = b""
    while b"\r\n\r\n" not in data and (piece := conn.recv(65536)):
        data += piece
    return data


# --- handlers ---------------------------------------------------------------------------------


def head(status="200 OK", *fields):
    return "\r\n".join((f"HTTP/1.1 {status}", *fields, "", "")).encode("ascii")


def body_of(data, *fields):
    """A whole answer 200 that declares its length."""
    return head("200 OK", f"Content-Length: {len(data)}", *fields) + data


def chunked(*pieces, end=b"0\r\n\r\n"):
    return head("200 OK", "Transfer-Encoding: chunked") + b"".join(
        b"%x\r\n%s\r\n" % (len(piece), piece) for piece in pieces) + end


def says(data):
    def handler(conn, server):
        conn.sendall(data)
    return handler


def never(conn, server):
    """Reads what comes and says nothing, until the client goes or the test ends."""
    conn.settimeout(0.05)
    while not server.stop.is_set():
        try:
            if not conn.recv(65536):
                return
        except TimeoutError:
            pass


def drip(before, piece):
    """Sends `before`, then `piece` every 50 ms, until the client goes or the test ends."""
    def handler(conn, server):
        conn.sendall(before)
        while not server.stop.wait(0.05):
            conn.sendall(piece)
    return handler


def flood(before, total):
    """Sends `before`, then up to `total` bytes; `server.sent` counts what the client's side took."""
    def handler(conn, server):
        conn.sendall(before)
        block = b" " * 65536
        while server.sent < total:
            conn.sendall(block)
            server.sent += len(block)
    return handler


def reads_then_closes(conn, server):
    server.received.append(conn.recv(65536))


# --- TLS ----------------------------------------------------------------------------------------


def server_context():
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(PEM)
    return context


# --- names and addresses ------------------------------------------------------------------------


def names(monkeypatch, hosts):
    """socket.getaddrinfo answers from `hosts` for its hosts and refuses every other .example name: {host: its
    IPv4 addresses, or a function to call, whose return value they are}. The list of the hosts asked."""
    asked, real = [], socket.getaddrinfo

    def getaddrinfo(host, port, *args, **kwargs):
        if host not in hosts:
            if host.endswith(".example"):
                raise socket.gaierror(socket.EAI_NONAME, "a name no test gave")
            return real(host, port, *args, **kwargs)
        asked.append(host)
        found = hosts[host]
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, port))
                for address in (found() if callable(found) else found)]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    return asked


def stuck(released, *found):
    """A lookup for `names` that finds nothing until the event `released` is set, then the addresses `found`."""
    def lookup():
        released.wait()
        return found

    return lookup


def connects(monkeypatch, refuse=(), silent=()):
    """socket.connect refuses at once for the addresses in `refuse` (Windows takes two seconds for a real one) and
    waits out the socket's own timeout for those in `silent`. {address: the timeout it had}."""
    waits, real = {}, socket.socket.connect

    def connect(sock, address):
        if address[0] in refuse:
            raise ConnectionRefusedError
        if address[0] in silent:
            waits[address[0]] = sock.gettimeout()
            time.sleep(sock.gettimeout())
            raise TimeoutError
        return real(sock, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    return waits


@contextmanager
def closed_port():
    """The port of a socket that is bound and does not listen, so nothing else can take it: it refuses."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as held:
        held.bind((LOOPBACK, 0))
        yield held.getsockname()[1]
