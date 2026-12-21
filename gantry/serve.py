"""The page server (#64): `gantry serve --config <file>`.

It listens only on `[serve] address`, answers only requests addressed to it
(the Host rule) and serves only regular files of the generation `current`
names at request time. Three pure rules decide a request before any file is
touched: the address rule, the Host rule and the target rule. Every file it
serves is read through gantry/roots.py under the roots of the "serve"
purpose, which has no writable root (docs/refresh-and-serve.md).
"""

import ipaddress
import os
import re
import signal
import socket
import stat
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

from gantry.config import HOSTNAME_RE, ConfigError, error_reason, quoted
from gantry.refresh import GENERATIONS, REFRESH_KEY, read_current
from gantry.roots import OutsideRoots, entry_confined, is_within, read_bytes_confined, resolve_confined, stat_confined
from gantry.sites import config_roots

# A connection that sends nothing for this long is closed.
READ_TIMEOUT_SECONDS = 10
# How many times `current` is read while it names no generation, and the seconds between
# tries: on Windows a read that meets the refresh job's swap can fail for a moment (#35).
CURRENT_TRIES, CURRENT_STEP = 5, 0.025

# --- the texts --------------------------------------------------------------------------

NO_ADDRESS = ('{config}: [serve] address is not set; add a [serve] table with address = '
              '"<IP address>" to run gantry serve (docs/refresh-and-serve.md)')
NOT_LITERAL = ("{config}: key 'serve.address' must be an IP address (no host name, no zone, "
               "not empty), not {value}")
UNSPECIFIED = ("{config}: key 'serve.address' is the unspecified address {address}; "
               "gantry serve never listens on every interface")
MAPPED = ("{config}: key 'serve.address' is an IPv4-mapped IPv6 address ({address}); "
          "write the IPv4 address itself")

NO_DIR = ('{config}: [refresh] dir is not set; add a [refresh] table with dir = "<path>" '
          "to run gantry serve (docs/refresh-and-serve.md)")

# Every response carries these, the library's own error responses included.
HEADERS = (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
           ("Referrer-Policy", "no-referrer"))
ALLOWED_METHODS = ("GET", "HEAD")
# Each refusal's fixed body, served as text/plain; charset=utf-8.
BODIES = {421: b"421 Misdirected Request\n", 405: b"405 Method Not Allowed\n",
          503: b"503 No live build\n", 404: b"404 Not Found\n"}
PLAIN = "text/plain; charset=utf-8"
SERVING = "serving on {address} port {port}"
CANNOT_LISTEN = "cannot listen on {address} port {port}: {reason}"
# The most bytes of a response body offered to one send.
WRITE_SLICE = 16 * 1024
# How often the command's wait wakes, so Ctrl+C reaches it on Windows too.
WAIT_STEP = 0.5
TYPES = ((".html", "text/html; charset=utf-8"), (".json", "application/json"))
OTHER_TYPE = "application/octet-stream"

# The raw request target: printable ASCII, no space; used with fullmatch.
TARGET_RE = re.compile(r"[\x21-\x7e]+")
# A % that does not start two hex digits; searched in each raw segment.
BAD_ESCAPE_RE = re.compile(r"%(?![0-9A-Fa-f]{2})")
# What a decoded segment may never hold: a control character, a separator or a drive's colon.
BAD_SEGMENT_RE = re.compile(r"[\x00-\x1f\x7f-\x9f/\\:]")
# One Host value: a bracketed IPv6 address or a name (or IPv4 address) in the form the loader
# takes in `hostnames`, then any port; fullmatch.
HOST_RE = re.compile(rf"(?:\[(?P<v6>[0-9A-Fa-f:.]{{2,45}})\]|(?P<name>{HOSTNAME_RE.pattern}))"
                     r"(?::[0-9]{0,5})?")


# --- the address rule -------------------------------------------------------------------


def bind_address(config):
    """The parsed `[serve] address` gantry serve may bind, or ConfigError.

    Not set; not an IP address as written (a host name, a zone, the empty
    string, a short form); the unspecified address in any spelling, an
    IPv4-mapped one included; and any other IPv4-mapped IPv6 address are each
    refused, so the server never listens on every interface.
    """
    text = config.serve.address
    if text is None:
        raise ConfigError(NO_ADDRESS.format(config=config.path))
    try:
        if "%" in text:
            raise ValueError("a zone")
        address = ipaddress.ip_address(text)
    except ValueError:
        raise ConfigError(NOT_LITERAL.format(config=config.path, value=quoted(text))) from None
    # The mapped address is judged by its IPv4 part here, so the refusal does not
    # depend on how a Python release reads is_unspecified for a mapped address.
    mapped = getattr(address, "ipv4_mapped", None)
    if address.is_unspecified or (mapped is not None and mapped.is_unspecified):
        raise ConfigError(UNSPECIFIED.format(config=config.path, address=address))
    if mapped is not None:
        raise ConfigError(MAPPED.format(config=config.path, address=address))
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


# --- the target rule --------------------------------------------------------------------


def target_segments(target) -> tuple[str, ...] | None:
    """The decoded path segments a raw request target names, or None (404).

    Decided on the target text alone, before any file-system call: printable
    ASCII only; the query and fragment cut off; a single leading `/`; `/` is
    index.html. Each segment must decode (percent escapes, strict UTF-8) to a
    non-empty name other than `.` and `..`, holding no `/`, `\\`, `:` or
    control character. So no target can name a drive or a share.
    """
    if TARGET_RE.fullmatch(target) is None:
        return None
    path = re.split(r"[?#]", target, maxsplit=1)[0]
    if not path.startswith("/"):
        return None
    if path == "/":
        return ("index.html",)
    segments = []
    for raw in path[1:].split("/"):
        if BAD_ESCAPE_RE.search(raw):
            return None
        try:
            name = urllib.parse.unquote_to_bytes(raw).decode("utf-8")
        except UnicodeDecodeError:
            return None
        if name in ("", ".", "..") or BAD_SEGMENT_RE.search(name):
            return None
        segments.append(name)
    return tuple(segments)


def content_type(name) -> str:
    """Gantry's own Content-Type for a served file's name: never the system's guess."""
    for suffix, kind in TYPES:
        if name.endswith(suffix):
            return kind
    return OTHER_TYPE


# --- the server -------------------------------------------------------------------------


class _Handler(BaseHTTPRequestHandler):
    """One request, its checks in this order: no HTTP version (nothing written; the
    connection closes), Host (421), method (405), the live generation (503), the target
    rule and the file (404), then 200. A request with a foreign Host learns nothing else.

    The library parses the request; this class uses only its seams: every do_<METHOD>
    lookup gives the one handler, end_headers adds HEADERS, send_error is silent for a
    request with no version, and `timeout` is the read timeout. start_server makes a
    subclass per call that carries the run's roots, the refresh folder, the bound
    address, the listed names and the timeout, so nothing leaks between servers.
    """

    roots = None
    folder = None
    bound = None
    hostnames = ()
    timeout = READ_TIMEOUT_SECONDS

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
            return self._refuse(421)
        if self.command not in ALLOWED_METHODS:
            return self._refuse(405)
        generation = self._live_generation()
        if generation is None:
            return self._refuse(503)
        segments = target_segments(self.requestline.split()[1])
        data = None if segments is None else self._file(generation, segments)
        if data is None:
            return self._refuse(404)
        self._reply(200, data, content_type(segments[-1]))

    def _live_generation(self):
        """The live generation's folder, or None: `current` is read again, up to CURRENT_TRIES
        times, while it names none, and `generations/<id>` must be a folder, not a link."""
        for attempt in range(CURRENT_TRIES):
            if attempt:
                time.sleep(CURRENT_STEP)
            found = read_current(self.roots, self.folder)
            if isinstance(found, str):
                break
        else:
            return None
        generation = os.path.join(self.folder, GENERATIONS, found)
        try:
            entry = entry_confined(self.roots, generation, key=REFRESH_KEY)
        except (OSError, OutsideRoots, ValueError):
            return None
        return generation if entry.is_dir and not entry.is_link else None

    def _file(self, generation, segments):
        """A regular file's bytes, when it lies inside the generation with links followed;
        else None. A file gone from a half-deleted generation is gone."""
        try:
            base = resolve_confined(self.roots, generation, key=REFRESH_KEY)
            path = resolve_confined(self.roots, os.path.join(generation, *segments), key=REFRESH_KEY)
            if not is_within(path, base):
                return None
            if not stat.S_ISREG(stat_confined(self.roots, path, key=REFRESH_KEY).st_mode):
                return None
            return read_bytes_confined(self.roots, path, key=REFRESH_KEY)
        except (OSError, OutsideRoots, ValueError):
            return None

    def _refuse(self, status):
        self._reply(status, BODIES[status], PLAIN)

    def _reply(self, status, body, kind):
        """The status, Gantry's own Content-Type and a true Content-Length; HEAD gets no body."""
        self.send_response(status)
        if status == 405:
            self.send_header("Allow", ", ".join(ALLOWED_METHODS))
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            # send, not sendall (which wfile.write is): the connection's timeout then bounds each
            # wait for the system to take more, never the whole page. A reader so slow that its
            # full buffers free no room for that long is still cut off.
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


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # Connections waiting to be accepted: the library's 5 stalls a burst for a second or more.
    request_queue_size = 128
    # On Windows the flag would let a second listener take the same port.
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        """TCPServer's bind, without HTTPServer's own, which looks the address's name up
        (socket.getfqdn): the server makes no name lookup."""
        super(HTTPServer, self).server_bind()
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        """Silent for a client that went away; the library's traceback for anything else."""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


def start_server(config, *, port=None, read_timeout=None):
    """Bind `[serve] address` on `port` (None: `[serve] port`; 0: a free port), start serving
    on a daemon thread and return the running server; stop it with shutdown() then
    server_close(). ConfigError for an address it may not bind or no `[refresh] dir`; the
    bind's OSError is let out."""
    address = bind_address(config)
    if config.refresh.dir is None:
        raise ConfigError(NO_DIR.format(config=config.path))
    roots = config_roots(config, purpose="serve")
    handler = type("Handler", (_Handler,), {
        "roots": roots, "folder": config.refresh.dir, "bound": address, "hostnames": config.serve.hostnames,
        "timeout": READ_TIMEOUT_SECONDS if read_timeout is None else read_timeout})
    server_class = type("Server", (_Server,), {"address_family": socket.AF_INET6} if address.version == 6 else {})
    server = server_class((str(address), config.serve.port if port is None else port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# --- the command ------------------------------------------------------------------------


def run(config, *, until=None) -> int:
    """`gantry serve`: start the server, print SERVING once it listens, wait, then stop.

    The wait is `until()` (a test's), or by default until SIGINT or SIGTERM, whose
    handlers are set before the line is printed and restored after; Ctrl+C there is
    the same clean end. 0 then; 1 with one `gantry: error:` line for a config error
    or an address it cannot listen on.
    """
    try:
        address = bind_address(config)
        server = start_server(config)
    except ConfigError as e:
        print(f"gantry: error: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        reason = error_reason(e)
        print("gantry: error: " + CANNOT_LISTEN.format(address=address, port=config.serve.port, reason=reason),
              file=sys.stderr)
        return 1
    caught = []
    previous = {} if until is not None else _catch(caught)
    try:
        print(SERVING.format(address=address, port=server.server_address[1]), flush=True)
        try:
            if until is not None:
                until()
            else:
                _wait(caught)
        except KeyboardInterrupt:
            pass
    finally:
        server.shutdown()
        server.server_close()
        # Last, so a second Ctrl+C during the stop is still caught.
        for number, handler in previous.items():
            signal.signal(number, handler)
    return 0


def _wait(caught):
    while not caught:
        time.sleep(WAIT_STEP)


def _catch(caught) -> dict:
    """Add each SIGINT and SIGTERM to `caught`; the handlers they replace, to restore.

    A list, not an Event: Event.set takes the lock Event.wait holds, so a signal landing
    inside the wait could block its own handler for good."""
    def handler(number, frame):
        caught.append(number)

    return {number: signal.signal(number, handler) for number in (signal.SIGINT, signal.SIGTERM)}
