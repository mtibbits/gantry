"""The page server (#64): `gantry serve --config <file>`.

It listens only on `[serve] address`, answers only requests addressed to it
(the Host rule) and serves only regular files of the generation `current`
names at request time. Three pure rules decide a request before any file is
touched: the address rule, the Host rule and the target rule. Every file it
serves is read through gantry/roots.py under the roots of the "serve"
purpose, which has no writable root (docs/refresh-and-serve.md).
"""

import ipaddress
import re
import urllib.parse

from gantry.config import ConfigError, quoted

# --- the texts --------------------------------------------------------------------------

NO_ADDRESS = ('{config}: [serve] address is not set; add a [serve] table with address = '
              '"<IP address>" to run gantry serve (docs/refresh-and-serve.md)')
NOT_LITERAL = ("{config}: key 'serve.address' must be an IP address (no host name, no zone, "
               "not empty), not {value}")
UNSPECIFIED = ("{config}: key 'serve.address' is the unspecified address {address}; "
               "gantry serve never listens on every interface")
MAPPED = ("{config}: key 'serve.address' is an IPv4-mapped IPv6 address ({address}); "
          "write the IPv4 address itself")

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
