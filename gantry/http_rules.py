"""The request rules that every Gantry server shares (#338).

    listen_address(text) -> the address, or AddressRefused
    host_allowed(values, bound, hostnames) -> bool
    class Listener: the settings of a listening server
    class Answers: the checks before an answer, the fixed headers, the refusals
    serve_until_stopped(server, line, until=..., wait=...)

A server may not listen on every interface, answers only requests addressed to
it, and ends cleanly on a stop signal. The users are gantry/serve.py and
gantry/machine_serve.py. This module imports no server part of the standard
library, and must not: the confine scan admits those in these two alone
(tests/test_confine_scan.py).
"""

import ipaddress
import os
import re
import signal
import time

from gantry.config import HOSTNAME_RE

# Why listen_address refused a text. Each server words its own message.
WHY_NOT_LITERAL, WHY_UNSPECIFIED, WHY_MAPPED = "not_literal", "unspecified", "mapped"

# Every response carries these, the library's own error responses included.
HEADERS = (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
           ("Referrer-Policy", "no-referrer"))
ALLOWED_METHODS = ("GET", "HEAD")
# The fixed body of each refusal made here, served as PLAIN.
BODIES = {421: b"421 Misdirected Request\n", 405: b"405 Method Not Allowed\n"}
PLAIN = "text/plain; charset=utf-8"
# The most bytes of a response body offered to one send.
WRITE_SLICE = 16 * 1024
# A connection that sends nothing, or takes nothing, for this long is closed. For gantry
# machine-serve it is the limit of a whole connection.
READ_TIMEOUT_SECONDS = 10
# What a server's command prints once it listens, and why it does not.
SERVING = "serving on {address} port {port}"
CANNOT_LISTEN = "cannot listen on {address} port {port}: {reason}"
# How often a command's wait wakes, so Ctrl+C reaches it on Windows too.
WAIT_STEP = 0.5

# One Host value: a bracketed IPv6 address or a name (or IPv4 address) in the form the loader
# takes in `hostnames`, then any port; fullmatch.
HOST_RE = re.compile(rf"(?:\[(?P<v6>[0-9A-Fa-f:.]{{2,45}})\]|(?P<name>{HOSTNAME_RE.pattern}))"
                     r"(?::[0-9]{0,5})?")


# --- the address rule -------------------------------------------------------------------


class AddressRefused(ValueError):
    """An address no server may listen on: `why` is a WHY_ constant, and `address` the
    parsed address, or None for WHY_NOT_LITERAL."""

    def __init__(self, why, address=None):
        super().__init__(why)
        self.why, self.address = why, address


def listen_address(text):
    """The parsed address a server may listen on, or AddressRefused.

    Not an IP address as written (a host name, a zone, the empty string, a short
    form); the unspecified address in any spelling, an IPv4-mapped one included;
    and any other IPv4-mapped IPv6 address are each refused, so a server never
    listens on every interface.
    """
    try:
        if "%" in text:
            raise ValueError("a zone")
        address = ipaddress.ip_address(text)
    except ValueError:
        raise AddressRefused(WHY_NOT_LITERAL) from None
    # The mapped address is judged by its IPv4 part here, so the refusal does not
    # depend on how a Python release reads is_unspecified for a mapped address.
    mapped = getattr(address, "ipv4_mapped", None)
    if address.is_unspecified or (mapped is not None and mapped.is_unspecified):
        raise AddressRefused(WHY_UNSPECIFIED, address)
    if mapped is not None:
        raise AddressRefused(WHY_MAPPED, address)
    return address


# --- the Host rule ----------------------------------------------------------------------


def host_allowed(values, bound, hostnames) -> bool:
    """Whether a request's Host header values name this server.

    Exactly one value, matching HOST_RE. A bracketed part must be an IPv6
    address equal to `bound`; a bare part that is an IPv4 address must equal
    `bound`; any other bare part must be a listed name, compared without
    regard to case. The port is never converted or compared.
    """
    if len(values) != 1:
        return False
    match = HOST_RE.fullmatch(values[0])
    if match is None:
        return False
    if match["v6"] is not None:
        try:
            return ipaddress.IPv6Address(match["v6"]) == bound
        except ValueError:
            return False
    name = match["name"]
    try:
        return ipaddress.IPv4Address(name) == bound
    except ValueError:
        pass
    return name.lower() in {listed.lower() for listed in hostnames}


# --- the listener -----------------------------------------------------------------------


class Listener:
    """The settings of every Gantry server, mixed in before the library's server class."""

    daemon_threads = True
    # Connections waiting to be accepted: the library's 5 stalls a burst for a second or more.
    request_queue_size = 128
    # On Windows the flag would let a second listener take the same port.
    allow_reuse_address = os.name != "nt"


# --- the answers ------------------------------------------------------------------------


class Answers:
    """The shared half of a request handler, mixed in before BaseHTTPRequestHandler.

    Its checks, in this order: no HTTP version (nothing written; the connection
    closes), Host (421), method (405). Then `answer(target)`, the server's own, gets
    the raw request target. A request with a foreign Host learns nothing else.

    The library parses the request; this class uses only its seams: every do_<METHOD>
    lookup gives the one handler, end_headers adds HEADERS, and send_error is silent
    for a request with no version. A server sets the bound address, the listed names
    and the body of each status it refuses with.
    """

    bound = None
    hostnames = ()
    bodies = BODIES
    timeout = READ_TIMEOUT_SECONDS  # the library's default is none

    def __getattr__(self, name):
        # Every method has a handler, so none gets the library's 501 with no Allow header.
        if name.startswith("do_"):
            return self._handle
        raise AttributeError(name)

    def _no_version(self) -> bool:
        """The request line has no HTTP version: two words, or the library still reads
        it as HTTP/0.9."""
        return self.request_version == "HTTP/0.9" or len(self.requestline.split()) == 2

    def _handle(self):
        if self._no_version():
            return
        if not host_allowed(self.headers.get_all("Host") or [], self.bound, self.hostnames):
            return self.refuse(421)
        if self.command not in ALLOWED_METHODS:
            return self.refuse(405)
        self.answer(self.requestline.split()[1])

    def refuse(self, status):
        self.reply(status, self.bodies[status], PLAIN)

    def reply(self, status, body, kind):
        """The status, Gantry's own Content-Type and a true Content-Length; HEAD gets no body."""
        self.send_response(status)
        if status == 405:
            self.send_header("Allow", ", ".join(ALLOWED_METHODS))
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            # send, not sendall (which wfile.write is): in gantry serve the connection's timeout then
            # bounds each wait for the system to take more, never the whole page. A reader so slow that
            # its full buffers free no room for that long is still cut off.
            left = memoryview(body)
            while left:
                left = left[self.connection.send(left[:WRITE_SLICE]):]

    def end_headers(self):
        for name, value in HEADERS:
            self.send_header(name, value)
        super().end_headers()

    def send_error(self, code, message=None, explain=None):
        # The library's own errors (400, 414, 431, ...) carry HEADERS through end_headers;
        # a request with no version gets nothing at all.
        if self._no_version():
            return
        super().send_error(code, message, explain)

    def log_message(self, format, *args):
        pass  # no request log

    def version_string(self):
        return "gantry"


# --- the clean end ----------------------------------------------------------------------


def serve_until_stopped(server, line, *, until=None, wait=None):
    """Print `line` for a server that already listens, wait, then stop and close it.

    The wait is `until()` (a test's), or else `wait(caught)`, by default wait_for_stop:
    until SIGINT or SIGTERM, whose handlers are set before the line is printed and
    restored after; Ctrl+C there is the same clean end. `wait` is where a second server
    stops what it runs: after its own wait_for_stop returns, while the signals are
    still caught. It must do so again in a `finally` around this call, because `wait` is
    never called when `line` cannot be printed.
    """
    caught = []
    previous = {} if until is not None else _catch(caught)
    try:
        print(line, flush=True)
        try:
            if until is not None:
                until()
            else:
                (wait or wait_for_stop)(caught)
        except KeyboardInterrupt:
            pass
    finally:
        server.shutdown()
        server.server_close()
        # Last, so a second Ctrl+C during the stop is still caught.
        for number, handler in previous.items():
            signal.signal(number, handler)


def wait_for_stop(caught):
    while not caught:
        time.sleep(WAIT_STEP)


def _catch(caught) -> dict:
    """Add each SIGINT and SIGTERM to `caught`; the handlers they replace, to restore.

    A list, not an Event: Event.set takes the lock Event.wait holds, so a signal landing
    inside the wait could block its own handler for good."""
    def handler(number, frame):
        caught.append(number)

    return {number: signal.signal(number, handler) for number in (signal.SIGINT, signal.SIGTERM)}
