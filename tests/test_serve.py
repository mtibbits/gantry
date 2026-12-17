"""The page server (#64): its three rules, and the server over a real socket.

No path form appears literally in this source (test_every_test_source_holds_no_path_form):
drive-letter, UNC and absolute targets are assembled at run time, and no literal target has a
one-letter first segment.
"""

import dataclasses
import ipaddress
import time

import pytest

from gantry import config as cfg
from gantry import serve
from helpers_config import write_config

CON_3 = pytest.mark.verifies("gantry:CON-3")
SR_3 = pytest.mark.verifies("gantry:SR-3")

SLASH = "/"
DRIVE = "C" + ":"


def with_serve(config, address, port=8080, hostnames=()):
    return dataclasses.replace(config, serve=cfg.ServeSettings(address, port, tuple(hostnames)))


@pytest.fixture
def base_config(tmp_path):
    return cfg.load_config(write_config(tmp_path / "inst"))


# --- the address rule -------------------------------------------------------------------

UNSPECIFIED_TEXT = "key 'serve.address' is the unspecified address "
MAPPED_TEXT = "key 'serve.address' is an IPv4-mapped IPv6 address ("
NOT_LITERAL_TEXT = "key 'serve.address' must be an IP address (no host name, no zone, not empty), not "
NO_ADDRESS_TEXT = "[serve] address is not set; add a [serve] table with address = "

REFUSED_ADDRESSES = {
    "none": (None, NO_ADDRESS_TEXT),
    "v4-unspecified": ("0.0.0.0", UNSPECIFIED_TEXT),
    "v6-unspecified": ("::", UNSPECIFIED_TEXT),
    "v6-unspecified-0": ("::0", UNSPECIFIED_TEXT),
    "mapped-unspecified": ("::ffff:0.0.0.0", UNSPECIFIED_TEXT),
    "mapped": ("::ffff:127.0.0.1", MAPPED_TEXT),
    "empty": ("", NOT_LITERAL_TEXT),
    "name": ("localhost", NOT_LITERAL_TEXT),
    "leading-space": (" 127.0.0.1", NOT_LITERAL_TEXT),
    "short-form": ("127.1", NOT_LITERAL_TEXT),
    "zone": ("fe80::1%eth0", NOT_LITERAL_TEXT),
    "newline": ("127.0.0.1\nx", NOT_LITERAL_TEXT),
}
ACCEPTED_ADDRESSES = {
    "v4-loopback": ("127.0.0.1", "127.0.0.1"),
    "v4-documentation": ("192.0.2.1", "192.0.2.1"),
    "v6-loopback": ("::1", "::1"),
    "v6-long": ("0:0:0:0:0:0:0:1", "::1"),
}


@CON_3
@pytest.mark.parametrize("row", sorted(REFUSED_ADDRESSES), ids=sorted(REFUSED_ADDRESSES))
def test_bind_address_refuses(base_config, row):
    assert len(REFUSED_ADDRESSES) == 12
    address, text = REFUSED_ADDRESSES[row]
    with pytest.raises(cfg.ConfigError) as refused:
        serve.bind_address(with_serve(base_config, address))
    message = str(refused.value)
    assert message.startswith(f"{base_config.path}: {text}"), message
    assert "\n" not in message
    if text == NOT_LITERAL_TEXT:
        assert message.endswith(cfg.quoted(address))
    if text == UNSPECIFIED_TEXT:
        assert message.endswith("; gantry serve never listens on every interface")


@CON_3
@pytest.mark.parametrize("row", sorted(ACCEPTED_ADDRESSES), ids=sorted(ACCEPTED_ADDRESSES))
def test_bind_address_accepts(base_config, row):
    assert len(ACCEPTED_ADDRESSES) == 4
    address, shown = ACCEPTED_ADDRESSES[row]
    bound = serve.bind_address(with_serve(base_config, address))
    assert bound == ipaddress.ip_address(shown) and str(bound) == shown


# --- the Host rule ----------------------------------------------------------------------

V4 = ipaddress.ip_address("127.0.0.1")
V6 = ipaddress.ip_address("::1")
NAMES = ("Build.Example",)
LONG_PORT = "127.0.0.1:" + "9" * 5000

HOST_ROWS = {
    # (bound, Host values, allowed)
    "v4": (V4, ["127.0.0.1"], True),
    "v4-port": (V4, ["127.0.0.1:8080"], True),
    "v4-other-port": (V4, ["127.0.0.1:1"], True),
    "v4-empty-port": (V4, ["127.0.0.1:"], True),
    "name": (V4, ["build.example"], True),
    "name-upper-port": (V4, ["BUILD.EXAMPLE:443"], True),
    "none": (V4, [], False),
    "two": (V4, ["127.0.0.1", "other.example"], False),
    "two-equal": (V4, ["127.0.0.1", "127.0.0.1"], False),
    "foreign": (V4, ["other.example"], False),
    "other-v4": (V4, ["127.0.0.2"], False),
    "v6-on-v4": (V4, ["[::1]"], False),
    "v4-in-brackets": (V4, ["[127.0.0.1]"], False),
    "trailing-dot": (V4, ["build.example."], False),
    "userinfo": (V4, ["user@127.0.0.1"], False),
    "two-ports": (V4, ["127.0.0.1:80:80"], False),
    "long-port": (V4, [LONG_PORT], False),
    "v6": (V6, ["[::1]"], True),
    "v6-port": (V6, ["[::1]:8080"], True),
    "v6-long": (V6, ["[0:0:0:0:0:0:0:1]"], True),
    "v6-bare": (V6, ["::1"], False),
    "v6-other": (V6, ["[::2]"], False),
    "v6-unclosed": (V6, ["[::1"], False),
    "v6-v4-in-brackets": (V6, ["[127.0.0.1]"], False),
    "v4-on-v6": (V6, ["127.0.0.1"], False),
}


@CON_3
@pytest.mark.parametrize("row", sorted(HOST_ROWS), ids=sorted(HOST_ROWS))
def test_host_rows(row):
    assert len(HOST_ROWS) == 25
    bound, values, allowed = HOST_ROWS[row]
    assert serve.host_allowed(values, bound, NAMES) is allowed


# --- the target rule --------------------------------------------------------------------

ACCEPTED_TARGETS = {
    "root": ("/", ("index.html",)),
    "index": ("/index.html", ("index.html",)),
    "query": ("/index.html?t=1", ("index.html",)),
    "fragment": ("/sites/harbor.html#top", ("sites", "harbor.html")),
    "escaped-letter": ("/%69ndex.html", ("index.html",)),
    "escaped-two-byte": ("/caf%C3%A9.html", ("café.html",)),
}


def refused_targets():
    """Every refused target; the sixth criterion's forms first, assembled at run time."""
    return {
        "dotdot": "/../update.json",
        "escaped-dotdot": "/%2e%2e/update.json",
        "escaped-slash-dotdot": "/..%2fupdate.json",
        "double-slash-absolute": SLASH * 2 + "srv" + SLASH + "secret.txt",
        "drive-letter": SLASH + DRIVE + SLASH + "secret.txt",
        "absolute-form": "http" + ":" + SLASH * 2 + "other" + SLASH + "index.html",
        "asterisk": "*",
        "backslash": "/sites\\harbor.html",
        "escaped-nul": "/index%00.html",
        "bad-escape": "/%zz",
        "colon": "/index.html:stream",
        "escaped-unc-slash": "/%2F192.0.2.1/share/x",
        "escaped-unc-backslash": "/%5C192.0.2.1%5Cshare%5Cx",
        "empty": "",
        "trailing-slash": "/sites/",
        "dot": "/./index.html",
        "short-escape": "/%2",
        "not-utf8": "/%ff",
        "overlong-dotdot": "/%c0%ae%c0%ae/update.json",
        "escaped-c0": "/page%01.html",
        "escaped-del": "/page%7f.html",
        "escaped-c1": "/page%c2%85.html",
        "raw-nul": "/page\x00.html",
        "raw-above-tilde": "/café.html",
        "escaped-backslash": "/sites%5Charbor.html",
        "escaped-drive": SLASH + "C%3A" + SLASH + "x",
    }


@SR_3
@pytest.mark.parametrize("row", sorted(ACCEPTED_TARGETS), ids=sorted(ACCEPTED_TARGETS))
def test_target_accepted(row):
    assert len(ACCEPTED_TARGETS) == 6
    target, segments = ACCEPTED_TARGETS[row]
    assert serve.target_segments(target) == segments


@SR_3
@pytest.mark.parametrize("row", sorted(refused_targets()), ids=sorted(refused_targets()))
def test_target_refused(row):
    assert len(refused_targets()) == 26
    assert serve.target_segments(refused_targets()[row]) is None


@SR_3
@pytest.mark.parametrize("target", ["/" + "a" * 59999, "/" + "%" * 59999, "/" * 60000],
                         ids=["letters", "percents", "slashes"])
def test_target_rule_cost_is_bounded(target):
    assert len(target) == 60000
    start = time.monotonic()
    serve.target_segments(target)
    assert time.monotonic() - start < 1.0


CONTENT_TYPES = {
    "page.html": "text/html; charset=utf-8",
    "week-plan.json": "application/json",
    "rtm.csv": "application/octet-stream",
    "README": "application/octet-stream",
    "PAGE.HTML": "application/octet-stream",
}


@pytest.mark.parametrize("name", sorted(CONTENT_TYPES), ids=sorted(CONTENT_TYPES))
def test_content_type_rows(name):
    assert len(CONTENT_TYPES) == 5
    assert serve.content_type(name) == CONTENT_TYPES[name]
