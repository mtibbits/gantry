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
import socket
import stat
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

from gantry.config import ConfigError, quoted
from gantry.refresh import GENERATIONS, REFRESH_KEY, read_current
from gantry.roots import OutsideRoots, entry_confined, is_within, read_bytes_confined, resolve_confined, stat_confined
from gantry.sites import config_roots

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
BODIES = {421: b"421 Misdirected Request\n", 405: b"405 Method Not Allowed\n",
          503: b"503 No live build\n", 404: b"404 Not Found\n"}
PLAIN = "text/plain; charset=utf-8"
TYPES = ((".html", "text/html; charset=utf-8"), (".json", "application/json"))
OTHER_TYPE = "application/octet-stream"

# The raw request target: printable ASCII, no space; used with fullmatch.
TARGET_RE = re.compile(r"[\x21-\x7e]+")
# A % that does not start two hex digits; searched in each raw segment.
BAD_ESCAPE_RE = re.compile(r"%(?![0-9A-Fa-f]{2})")
# What a decoded segment may never hold: a control character, a separator or a drive's colon.
BAD_SEGMENT_RE = re.compile(r"[\x00-\x1f\x7f-\x9f/\\:]")
# One Host value: a bracketed IPv6 address or a name (or IPv4 address), then any port; fullmatch.
HOST_RE = re.compile(r"(?:\[(?P<v6>[0-9A-Fa-f:.]{2,45})\]|(?P<name>[A-Za-z0-9.-]{1,253}))"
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
    control character. So no target can name a drive, a share or a device.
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
    """One request: the live generation (503), the target rule and the file (404), then 200.

    start_server makes a subclass per call that carries the run's roots and the
    refresh folder, so nothing leaks between servers.
    """

    roots = None
    folder = None
    # A test-only hook, called on the request's thread before it is read.
    thread_hook = None

    def setup(self):
        hook = type(self).thread_hook
        if hook is not None:
            hook()
        super().setup()

    def do_GET(self):
        generation = self._live_generation()
        if generation is None:
            return self._reply(503, BODIES[503])
        words = self.requestline.split()
        segments = target_segments(words[1]) if len(words) >= 2 else None
        data = None if segments is None else self._file(generation, segments)
        if data is None:
            return self._reply(404, BODIES[404])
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

    def _reply(self, status, body, kind=PLAIN):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        """TCPServer's bind, without HTTPServer's own, which looks the address's name up
        (socket.getfqdn): the server makes no name lookup."""
        super(HTTPServer, self).server_bind()
        self.server_name, self.server_port = self.server_address[:2]


def start_server(config, *, port=None, read_timeout=None):
    """Bind `[serve] address` on `port` (None: `[serve] port`; 0: a free port), start serving
    on a daemon thread and return the running server; stop it with shutdown() then
    server_close(). ConfigError for an address it may not bind or no `[refresh] dir`; the
    bind's OSError is let out."""
    address = bind_address(config)
    if config.refresh.dir is None:
        raise ConfigError(NO_DIR.format(config=config.path))
    roots = config_roots(config, purpose="serve")
    handler = type("Handler", (_Handler,), {"roots": roots, "folder": config.refresh.dir})
    server_class = type("Server", (_Server,), {"address_family": socket.AF_INET6} if address.version == 6 else {})
    server = server_class((str(address), config.serve.port if port is None else port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
