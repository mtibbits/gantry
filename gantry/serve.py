"""The page server (#64): `gantry serve --config <file>`.

It listens only on `[serve] address`, answers only requests addressed to it
(the Host rule) and serves only regular files of the generation `current`
names at request time. The address rule, the Host rule, the methods, the
fixed headers and the clean end are the ones every Gantry server shares
(gantry/http_rules.py, #338); the target rule here decides on the text alone,
before any file is touched. Every file it serves is read through
gantry/roots.py under the roots of the "serve" purpose, which has no writable
root (docs/refresh-and-serve.md).

With [serve] live_pages it draws the lane board on request (#290,
gantry/live_page.py). Then, and only then, it opens connections: to the
machines and the Prometheus server that the config names. It never sends the
file it draws from, gantry/live_data.py's, which holds private text.
"""

import os
import re
import socket
import stat
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

from gantry import http_rules, live_data, live_fetch
from gantry.config import ConfigError, error_reason, live_pages_on, quoted
from gantry.http_rules import (
    CANNOT_LISTEN,
    READ_TIMEOUT_SECONDS,
    SERVING,
    WHY_MAPPED,
    WHY_NOT_LITERAL,
    WHY_UNSPECIFIED,
    AddressRefused,
    Answers,
    Listener,
    host_allowed,  # noqa: F401 (the rule's name here, for its tests)
    listen_address,
    serve_until_stopped,
)
from gantry.http_rules import wait_for_stop as _wait
from gantry.live_page import LiveBoard
from gantry.refresh import GENERATIONS, REFRESH_KEY, read_current
from gantry.roots import OutsideRoots, entry_confined, is_within, read_bytes_confined, resolve_confined, stat_confined
from gantry.sites import config_roots
from gantry.views import lanes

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

# Each refusal's fixed body, served as text/plain; charset=utf-8.
BODIES = {**http_rules.BODIES, 503: b"503 No live build\n", 404: b"404 Not Found\n"}
TYPES = ((".html", "text/html; charset=utf-8"), (".json", "application/json"))
OTHER_TYPE = "application/octet-stream"

# The raw request target: printable ASCII, no space; used with fullmatch.
TARGET_RE = re.compile(r"[\x21-\x7e]+")
# A % that does not start two hex digits; searched in each raw segment.
BAD_ESCAPE_RE = re.compile(r"%(?![0-9A-Fa-f]{2})")
# What a decoded segment may never hold: a control character, a separator or a drive's colon.
BAD_SEGMENT_RE = re.compile(r"[\x00-\x1f\x7f-\x9f/\\:]")


# --- the address rule -------------------------------------------------------------------


REFUSALS = {WHY_NOT_LITERAL: NOT_LITERAL, WHY_UNSPECIFIED: UNSPECIFIED, WHY_MAPPED: MAPPED}


def bind_address(config):
    """The parsed `[serve] address` gantry serve may bind, or ConfigError when it is not
    set or the shared address rule refuses it."""
    text = config.serve.address
    if text is None:
        raise ConfigError(NO_ADDRESS.format(config=config.path))
    try:
        return listen_address(text)
    except AddressRefused as e:
        raise ConfigError(REFUSALS[e.why].format(config=config.path, value=quoted(text), address=e.address)) from None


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


class _Handler(Answers, BaseHTTPRequestHandler):
    """One request: the shared checks (Answers), then in this order the live generation
    (503), the target rule and the live page or the file (404), then 200.

    start_server makes a subclass per call that carries the run's roots, the refresh
    folder, the live pages, the bound address, the listed names and the read timeout, so
    nothing leaks between servers.
    """

    roots = None
    folder = None
    live = {}  # the segments of a page drawn on request -> what draws it, from the generation's files
    bodies = BODIES

    def answer(self, target):
        generation = self._live_generation()
        if generation is None:
            return self.refuse(503)
        segments = target_segments(target)
        if segments is None:
            data = None
        elif segments in self.live:
            data = self.live[segments](lambda name: self._file(generation, (name,), own=True))
        else:
            data = self._file(generation, segments)
        if data is None:
            return self.refuse(404)
        self.reply(200, data, content_type(segments[-1]))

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

    def _file(self, generation, segments, *, own=False):
        """A regular file's bytes, when it lies inside the generation with links followed;
        else None. A file gone from a half-deleted generation is gone. The live data file is
        None too, whatever it is called, unless the server asks for its `own` use."""
        try:
            base = resolve_confined(self.roots, generation, key=REFRESH_KEY)
            path = resolve_confined(self.roots, os.path.join(generation, *segments), key=REFRESH_KEY)
            if not is_within(path, base):
                return None
            found = stat_confined(self.roots, path, key=REFRESH_KEY)
            if not stat.S_ISREG(found.st_mode) or not own and self._is_live_data(base, path, found):
                return None
            return read_bytes_confined(self.roots, path, key=REFRESH_KEY)
        except (OSError, OutsideRoots, ValueError):
            return None

    def _is_live_data(self, base, path, found) -> bool:
        """Whether the file, at `path` with the stat result `found`, is live data: by its name, for one in any
        folder, or as the same file, for a short name, a trailing dot or a hard link."""
        if path.name.casefold() == live_data.FILE:
            return True
        try:
            return os.path.samestat(found, stat_confined(self.roots, base / live_data.FILE, key=REFRESH_KEY))
        except FileNotFoundError:
            return False


class _Server(Listener, ThreadingHTTPServer):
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
    live = {(lanes.PAGE,): LiveBoard(config, roots, live_fetch).page} if live_pages_on(config) else {}
    handler = type("Handler", (_Handler,), {
        "roots": roots, "folder": config.refresh.dir, "live": live, "bound": address,
        "hostnames": config.serve.hostnames,
        "timeout": READ_TIMEOUT_SECONDS if read_timeout is None else read_timeout})
    server_class = type("Server", (_Server,), {"address_family": socket.AF_INET6} if address.version == 6 else {})
    server = server_class((str(address), config.serve.port if port is None else port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# --- the command ------------------------------------------------------------------------


def run(config, *, until=None) -> int:
    """`gantry serve`: start the server, print SERVING once it listens, wait, then stop.

    The wait is `until()` (a test's), or by default until SIGINT or SIGTERM
    (serve_until_stopped). 0 then; 1 with one `gantry: error:` line for a config error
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
    line = SERVING.format(address=address, port=server.server_address[1])
    serve_until_stopped(server, line, until=until, wait=_wait)
    return 0
