"""The page server (#64): its three rules, and the server over a real socket.

No path form appears literally in this source (test_every_test_source_holds_no_path_form):
drive-letter, UNC and absolute targets are assembled at run time, and no literal target has a
one-letter first segment.
"""

import builtins
import dataclasses
import inspect
import ipaddress
import os
import select
import shutil
import socket
import struct
import sys
import threading
import time
import urllib.parse
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

import pytest

import gantry.refresh
import gantry.roots
from gantry import config as cfg
from gantry import serve
from gantry.sites import config_roots
from helpers_config import literal, write_config, write_site_tree
from helpers_demo import child_env
from helpers_links import link_dir, symlink
from helpers_refresh import installation, rdir, stand_in  # noqa: F401 (stand_in is a fixture)

CON_3 = pytest.mark.verifies("gantry:CON-3")
SR_3 = pytest.mark.verifies("gantry:SR-3")
BRULE_3 = pytest.mark.verifies("gantry:BRule-3")

SLASH = "/"
DRIVE = "C" + ":"
# struct linger: two shorts on Windows, two ints elsewhere.
LINGER = "hh" if os.name == "nt" else "ii"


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


# --- the server over a socket -----------------------------------------------------------

DEADLINE_SECONDS = 30
GENERATION = "20261217T120000Z-0a1b2c3d"
PAGES = {
    "index.html": b"<p>index A</p>",
    "sites/harbor.html": b"<p>harbor A</p>",
    "daily.html": b"<p>daily A</p>",
    "week-plan.json": b'{"plan": "A"}',
    "rtm.csv": b"id,state\n",
}
# The refresh folder's own files, and the secrets planted beside the generation.
TOP_FILES = {
    "update.json": b'{"planted": "update-record-bytes"}',
    "lock": b"planted-lock-bytes",
    "last-run.log": b"planted-log-bytes",
    "secret.txt": b"planted-refresh-secret",
}
# Named for the plant: CodeQL reads a name with "secret" in it as a real one, stored in clear text.
PLANNING_PLANT = b"planted-planning-secret"
FIRES_PLANT = b"planted-fires-secret"
PLANTED = tuple(TOP_FILES.values()) + (PLANNING_PLANT, FIRES_PLANT)


class Deadline:
    """One elapsed-time deadline shared by every wait of a test."""

    def __init__(self, seconds=DEADLINE_SECONDS):
        self.end = time.monotonic() + seconds

    def left(self) -> float:
        left = self.end - time.monotonic()
        assert left > 0, "timed out"
        return left


class Site(NamedTuple):
    config: object
    refresh: Path  # [refresh] dir
    generation: Path  # the live generation's folder
    planning: Path  # the one site's planning directory
    fires: Path  # the fires list


def plant_generation(refresh, name, pages):
    generation = refresh / "generations" / name
    for page, data in pages.items():
        path = generation / page
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return generation


def make_site(tmp_path, *, address="127.0.0.1", hostnames=()) -> Site:
    """An installation whose refresh folder holds one live generation, with secrets planted
    in the refresh folder, in a planning directory and as the fires list."""
    folder = Path(os.path.realpath(tmp_path)) / "inst"
    serve_table = f"\n[serve]\naddress = {literal(address)}\nhostnames = [{', '.join(literal(h) for h in hostnames)}]\n"
    path = write_site_tree(folder, {"harbor": None}, tail='\n[refresh]\ndir = "refresh"\n' + serve_table,
                           fires_list='"fires/fires.md"')
    config = cfg.load_config(path)
    refresh = folder / "refresh"
    generation = plant_generation(refresh, GENERATION, PAGES)
    (refresh / "current").write_bytes(GENERATION.encode("ascii"))
    for name, data in TOP_FILES.items():
        (refresh / name).write_bytes(data)
    planning = folder / "0"
    (planning / "secret.md").write_bytes(PLANNING_PLANT)
    (folder / "fires").mkdir()
    fires = folder / "fires" / "fires.md"
    fires.write_bytes(FIRES_PLANT)
    return Site(config, refresh, generation, planning, fires)


@pytest.fixture
def site(tmp_path):
    return make_site(tmp_path)


def before_each_request(server, hook):
    """Run `hook` on each request's own thread, before the request is read."""
    handler = server.RequestHandlerClass  # made per start_server call, so nothing to restore
    real = handler.setup

    def setup(self):
        hook()
        real(self)

    handler.setup = setup


@pytest.fixture(autouse=True)
def quick_shutdown(monkeypatch):
    """shutdown() waits for serve_forever's next poll: the library's 0.5 s, some 60 times over, is most
    of this file's run time."""
    real = serve._Server.serve_forever
    monkeypatch.setattr(serve._Server, "serve_forever", lambda self: real(self, poll_interval=0.01))


@contextmanager
def running(config, **kwargs):
    """A server started through start_server on a free port; always stopped and closed."""
    server = serve.start_server(config, port=0, **kwargs)
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


class Reply(NamedTuple):
    raw: bytes
    status: int | None
    headers: list
    body: bytes

    def header(self, name):
        found = [value for key, value in self.headers if key.lower() == name.lower()]
        assert len(found) == 1, (name, self.headers)
        return found[0]


def parse_reply(raw) -> Reply:
    head, sep, body = raw.partition(b"\r\n\r\n")
    if not raw.startswith(b"HTTP/") or not sep:
        return Reply(raw, None, [], raw)
    lines = head.decode("latin-1").split("\r\n")
    status = int(lines[0].split()[1])
    headers = [tuple(part.strip() for part in line.split(":", 1)) for line in lines[1:]]
    return Reply(raw, status, headers, body)


def exchange_to(address, data: bytes, deadline=None) -> bytes:
    """Send `data` on a new connection to (host, port) and read until it closes."""
    deadline = deadline or Deadline()
    with socket.create_connection(address, timeout=deadline.left()) as sock:
        sock.sendall(data)
        chunks = []
        while True:
            sock.settimeout(deadline.left())
            try:
                chunk = sock.recv(65536)
            except (ConnectionResetError, ConnectionAbortedError):
                break
            if not chunk:
                break
            chunks.append(chunk)
    return b"".join(chunks)


def seconds_until_closed(sock, deadline) -> float:
    """Read until the server closes the connection; how long that took."""
    start = time.monotonic()
    while True:
        sock.settimeout(deadline.left())
        try:
            if sock.recv(1024) == b"":
                return time.monotonic() - start
        except (ConnectionResetError, ConnectionAbortedError):
            return time.monotonic() - start


def exchange(server, data: bytes, deadline=None) -> bytes:
    return exchange_to(server.server_address[:2], data, deadline)


def request(server, target, *, method="GET", hosts=("127.0.0.1",), extra=(), deadline=None) -> Reply:
    """One request; `target` is sent as raw text, `hosts` as that many Host headers."""
    lines = [f"{method} {target} HTTP/1.1"] + [f"Host: {host}" for host in hosts] + list(extra)
    data = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")
    return parse_reply(exchange(server, data, deadline))


def assert_no_planted(reply):
    for planted in PLANTED:
        assert planted not in reply.raw, planted
    assert b"Traceback" not in reply.raw


@CON_3
def test_port_0_binds_a_free_port(site):
    with running(site.config) as one, running(site.config) as two:
        port = one.server_address[1]
        assert port != 0 and two.server_address[1] not in (0, port)
        assert one.server_address[0] == "127.0.0.1"
    # Shut down and closed: the port binds again.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as again:
        again.bind(("127.0.0.1", port))


@CON_3
def test_start_server_refuses_a_config_it_cannot_serve(site):
    with pytest.raises(cfg.ConfigError) as refused:
        serve.start_server(with_serve(site.config, None), port=0)
    assert str(refused.value).startswith(f"{site.config.path}: {NO_ADDRESS_TEXT}")
    no_dir = dataclasses.replace(site.config, refresh=dataclasses.replace(site.config.refresh, dir=None))
    with pytest.raises(cfg.ConfigError) as refused:
        serve.start_server(no_dir, port=0)
    assert str(refused.value) == serve.NO_DIR.format(config=site.config.path)
    assert "[refresh] dir is not set" in str(refused.value)


@BRULE_3
def test_serve_makes_no_name_lookup(site, monkeypatch):
    lookups = []
    for name in ("getfqdn", "gethostbyaddr"):
        real = getattr(socket, name)
        monkeypatch.setattr(socket, name, lambda *a, _real=real, _name=name, **k: lookups.append(_name) or _real(*a, **k))
    with running(site.config) as server:
        assert request(server, "/").status == 200
    assert lookups == []


SERVED = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/index.html?t=1": ("index.html", "text/html; charset=utf-8"),
    "/sites/harbor.html": ("sites/harbor.html", "text/html; charset=utf-8"),
    "/daily.html": ("daily.html", "text/html; charset=utf-8"),
    "/week-plan.json": ("week-plan.json", "application/json"),
    "/rtm.csv": ("rtm.csv", "application/octet-stream"),
}


@CON_3
def test_serves_the_live_generation(site):
    assert len(SERVED) == 7
    with running(site.config) as server:
        for target, (page, kind) in SERVED.items():
            reply = request(server, target)
            assert (reply.status, reply.body) == (200, PAGES[page]), target
            assert reply.header("Content-Type") == kind, target
            assert reply.header("Content-Length") == str(len(PAGES[page])), target


@SR_3
def test_a_swap_takes_effect_on_the_next_request(site):
    old = site.generation
    plant_generation(site.refresh, "next-generation", {"index.html": b"<p>index B</p>",
                                                        "sites/harbor.html": b"<p>harbor B</p>"})
    with running(site.config) as server:
        assert request(server, "/").body == PAGES["index.html"]
        (site.refresh / "current").write_bytes(b"next-generation")
        assert request(server, "/").body == b"<p>index B</p>"
        assert request(server, "/daily.html").status == 404  # only the old generation has it
        shutil.rmtree(old / "sites")
        reply = request(server, "/sites/harbor.html")
        assert (reply.status, reply.body) == (200, b"<p>harbor B</p>")
        # A half-deleted generation, made live again: what is gone is gone.
        (site.refresh / "current").write_bytes(GENERATION.encode("ascii"))
        assert request(server, "/sites/harbor.html").status == 404
        assert request(server, "/").body == PAGES["index.html"]


def _current(data):
    def make(site):
        (site.refresh / "current").write_bytes(data)
    return make


def _no_current(site):
    (site.refresh / "current").unlink()


def _beside(site):
    (site.refresh / "beside").mkdir()
    (site.refresh / "beside" / "index.html").write_bytes(b"<p>beside</p>")
    (site.refresh / "current").write_bytes(b"beside")


def _current_is_a_folder(site):
    (site.refresh / "current").unlink()
    (site.refresh / "current").mkdir()


def _generation_is_a_file(site):
    (site.refresh / "generations" / "flat").write_bytes(b"<p>flat</p>")
    (site.refresh / "current").write_bytes(b"flat")


def _generation_is_a_link(site):
    link_dir(site.refresh, site.refresh / "generations" / "linked")
    (site.refresh / "current").write_bytes(b"linked")


NO_LIVE = {
    "missing": _no_current,
    "empty": _current(b""),
    "dot": _current(b"."),
    "dotdot": _current(b".."),
    "dotdot-x": _current(b"../x"),
    "id-newline": _current(GENERATION.encode("ascii") + b"\n"),
    "beside-generations": _beside,
    "current-is-a-folder": _current_is_a_folder,
    "generation-is-a-file": _generation_is_a_file,
    "generation-is-a-link": _generation_is_a_link,
}


@SR_3
@pytest.mark.parametrize("row", sorted(NO_LIVE), ids=sorted(NO_LIVE))
def test_no_live_generation_is_503(site, row, monkeypatch):
    assert len(NO_LIVE) == 10
    monkeypatch.setattr(serve, "CURRENT_STEP", 0)
    with running(site.config) as server:
        assert request(server, "/").status == 200  # control: the same fixture, a good current
        NO_LIVE[row](site)
        for target in ("/", "/index.html", "/update.json"):
            reply = request(server, target)
            assert (reply.status, reply.body) == (503, serve.BODIES[503]), target
            assert_no_planted(reply)


def _reads(*results):
    """A stand-in for serve.read_current giving `results` in turn, then the last forever."""
    calls = []

    def read(roots, folder):
        calls.append(folder)
        return results[min(len(calls), len(results)) - 1]
    return read, calls


RETRIES = {
    "undetermined-twice": ((gantry.refresh.UNDETERMINED, gantry.refresh.UNDETERMINED, GENERATION), 200, 3),
    "missing-once": ((None, GENERATION), 200, 2),
    "always-undetermined": ((gantry.refresh.UNDETERMINED,), 503, None),  # None: CURRENT_TRIES calls
}


@pytest.mark.parametrize("row", sorted(RETRIES), ids=sorted(RETRIES))
def test_current_read_is_retried(site, monkeypatch, row):
    assert len(RETRIES) == 3
    results, status, count = RETRIES[row]
    read, calls = _reads(*results)
    monkeypatch.setattr(serve, "read_current", read)
    with running(site.config) as server:
        assert request(server, "/").status == status
    assert len(calls) == (serve.CURRENT_TRIES if count is None else count)


# --- the file-system spy ----------------------------------------------------------------

SPIED_OS = ("stat", "lstat", "open", "scandir", "listdir")
SPIED_OS_PATH = ("realpath", "exists", "isfile", "isdir")


def confined_names():
    return sorted(name for name, value in vars(gantry.roots).items()
                  if name.endswith("_confined") and not name.startswith("_") and inspect.isfunction(value))


def _norm(path):
    return os.path.normcase(os.path.abspath(os.fspath(path)))


class Spy:
    """Every call, on the server's threads, to a public *_confined function where gantry.serve and
    gantry.refresh call it, and to the os, os.path and open functions that touch a path."""

    def __init__(self, monkeypatch):
        self.calls = []  # (name, path text or the argument as given)
        self.threads = set()
        self.extra = None  # run on a server thread after it registers (a control)
        names = confined_names()
        assert len(names) == 14, names
        for module in (serve, gantry.refresh):
            for name in names:
                if hasattr(module, name):
                    monkeypatch.setattr(module, name, self._wrap(name, getattr(module, name), 1))
        for name in SPIED_OS:
            monkeypatch.setattr(os, name, self._wrap(f"os.{name}", getattr(os, name), 0))
        for name in SPIED_OS_PATH:
            monkeypatch.setattr(os.path, name, self._wrap(f"os.path.{name}", getattr(os.path, name), 0))
        monkeypatch.setattr(builtins, "open", self._wrap("open", builtins.open, 0))

    def _wrap(self, name, real, index):
        def spied(*args, **kwargs):
            if threading.get_ident() in self.threads:
                arg = args[index] if len(args) > index else kwargs.get("path", kwargs.get("file"))
                self.calls.append((name, arg))
            return real(*args, **kwargs)
        return spied

    def hook(self):
        """The handler's thread hook: register this server thread, then run the control."""
        self.threads.add(threading.get_ident())
        if self.extra is not None:
            self.extra()

    def take(self):
        calls, self.calls = self.calls, []
        return calls


def file_target(path):
    """`//` and a file's absolute path, with every byte a request line cannot carry escaped."""
    return SLASH * 2 + urllib.parse.quote(str(path).lstrip(SLASH), safe=SLASH)


TARGET_LIMB = ("dotdot", "escaped-dotdot", "escaped-slash-dotdot", "drive-letter", "absolute-form", "asterisk",
               "backslash", "escaped-nul", "bad-escape", "colon", "escaped-unc-slash", "escaped-unc-backslash")


def target_limb(site):
    """The sixth criterion's target limb: each must be 404 before any file call."""
    refused = refused_targets()
    return {row: refused[row] for row in TARGET_LIMB} | {
        "double-slash-update": file_target(site.refresh / "update.json"),
        "double-slash-planning": file_target(site.planning / "secret.md"),
        "double-slash-fires": file_target(site.fires),
    }


@SR_3
def test_target_rule_refuses_before_any_file_call(site, monkeypatch):
    spy = Spy(monkeypatch)
    current, generation = _norm(site.refresh / "current"), _norm(site.generation)

    def allowed(arg):
        if not isinstance(arg, (str, os.PathLike)):
            return False
        text = _norm(arg)
        return any(text == kept or kept.startswith(text.rstrip(os.sep) + os.sep) for kept in (current, generation))

    with running(site.config) as server:
        before_each_request(server, spy.hook)
        # Controls: each layer sees a served file, and a direct os.stat on a server thread is seen.
        assert request(server, "/index.html").status == 200
        calls = spy.take()
        index = _norm(site.generation / "index.html")
        assert any(name.endswith("_confined") and _norm(arg) == index for name, arg in calls), calls
        assert any(not name.endswith("_confined") and isinstance(arg, (str, os.PathLike)) and _norm(arg) == index
                   for name, arg in calls), calls
        spy.extra = lambda: os.stat(site.planning / "secret.md")
        request(server, "/")
        spy.extra = None
        assert ("os.stat", site.planning / "secret.md") in spy.take()

        limb = target_limb(site)
        assert len(limb) == 15
        for row, target in limb.items():
            start = time.monotonic()
            reply = request(server, target)
            assert time.monotonic() - start < 1.0, row
            assert (reply.status, reply.body) == (404, serve.BODIES[404]), (row, reply.raw)
            assert_no_planted(reply)
            calls = spy.take()
            assert [call for call in calls if not allowed(call[1])] == [], (row, calls)
            assert ("read_bytes_confined", site.refresh / "current") in calls, (row, calls)
            assert ("entry_confined", site.generation) in [(n, Path(a)) for n, a in calls], (row, calls)


LINKS = {
    # (the link's maker, what it points to, its name, the file asked for below it)
    "file-to-planning": (symlink, lambda s: s.planning / "secret.md", "to-planning.md", ""),
    "file-to-fires": (symlink, lambda s: s.fires, "to-fires.md", ""),
    "file-to-update": (symlink, lambda s: s.refresh / "update.json", "to-update.json", ""),
    "folder-to-planning": (link_dir, lambda s: s.planning, "planning", "secret.md"),
    "folder-to-refresh": (link_dir, lambda s: s.refresh, "refresh", "update.json"),
}


@SR_3
@pytest.mark.parametrize("row", sorted(LINKS), ids=sorted(LINKS))
def test_links_out_of_the_generation_are_404(site, row):
    assert len(LINKS) == 5
    link, source, name, below = LINKS[row]
    link(source(site), site.generation / name)
    target = SLASH + name + (SLASH + below if below else "")
    # Precondition: the server's own roots read the target through the link, so only D5 refuses it.
    roots = config_roots(site.config, purpose="serve")
    planted = (source(site) / below).read_bytes()
    assert gantry.roots.read_bytes_confined(roots, site.generation / name / below, key="x") == planted
    with running(site.config) as server:
        reply = request(server, target)
        assert (reply.status, reply.body) == (404, serve.BODIES[404])
        assert_no_planted(reply)


@SR_3
def test_a_link_inside_the_generation_is_served(site):
    symlink(site.generation / "index.html", site.generation / "same.html")
    with running(site.config) as server:
        reply = request(server, "/same.html")
        assert (reply.status, reply.body) == (200, PAGES["index.html"])


MISSING = ("/absent.html", "/sites", "/" + "a" * 59999, "/NUL", "/CON", "/COM1", "/aux.html")


@SR_3
@pytest.mark.parametrize("target", MISSING, ids=["absent", "folder", "long-name", "nul", "con", "com1", "aux"])
def test_missing_file_and_folder_are_404(site, target):
    assert len(MISSING) == 7
    with running(site.config) as server:
        start = time.monotonic()
        reply = request(server, target)
        assert time.monotonic() - start < 1.0
        assert (reply.status, reply.body) == (404, serve.BODIES[404])
        assert b"harbor" not in reply.raw and b"index.html" not in reply.raw


@SR_3
def test_refresh_swaps_are_served(tmp_path, stand_in):
    from gantry.refresh import refresh

    config = installation(tmp_path, tail='\n[serve]\naddress = "127.0.0.1"\n')

    def build(mode):
        return refresh(config, build_command=stand_in(mode))

    with running(config) as server:
        assert request(server, "/").status == 503
        assert build("ok") == 0
        assert request(server, "/").body == b"index ok"
        assert build("exit1") == 1  # a build with some pages missing is still swapped in
        assert request(server, "/").body == b"index exit1"
        build("no-marker")
        assert request(server, "/").body == b"index exit1"
    assert rdir(config).is_dir()


@SR_3
def test_a_fifo_is_404(site):
    if not hasattr(os, "mkfifo"):
        pytest.skip("only POSIX has FIFOs")
    os.mkfifo(site.generation / "pipe.html")
    with running(site.config) as server:
        reply = request(server, "/pipe.html", deadline=Deadline(5))
        assert (reply.status, reply.body) == (404, serve.BODIES[404])


# --- the request rules: no version, Host, method, headers, timeout, exact bind --------------

THREE_HEADERS = (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                 ("Referrer-Policy", "no-referrer"))


@pytest.fixture
def named_site(tmp_path):
    return make_site(tmp_path, hostnames=("Build.Example",))


@pytest.mark.verifies("gantry:CON-3", "gantry:BRule-3")
def test_host_rule_over_a_socket(named_site):
    with running(named_site.config) as server:
        port = server.server_address[1]
        for host in ("127.0.0.1", f"127.0.0.1:{port}", "127.0.0.1:1", "build.example", "BUILD.example:8080"):
            for target, page in (("/", "index.html"), ("/daily.html", "daily.html")):
                reply = request(server, target, hosts=(host,))
                assert (reply.status, reply.body) == (200, PAGES[page]), (host, target)
        for hosts in (("other.example",), ("127.0.0.1", "other.example"), ()):
            for target in ("/", "/daily.html"):
                reply = request(server, target, hosts=hosts)
                assert (reply.status, reply.body) == (421, serve.BODIES[421]), (hosts, target)
                assert all(page not in reply.raw for page in PAGES.values())


@CON_3
def test_checks_run_in_order(site):
    with running(site.config) as server:
        (site.refresh / "current").unlink()
        assert request(server, "/", hosts=("other.example",)).status == 421
        assert request(server, "/", method="POST", hosts=("other.example",),
                       extra=("Content-Length: 0",)).status == 421
        assert request(server, "/", method="POST", extra=("Content-Length: 0",)).status == 405
        assert request(server, "/../update.json").status == 503


@CON_3
@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "BREW", "get"])
def test_other_methods_are_405(site, method):
    with running(site.config) as server:
        reply = request(server, "/", method=method, extra=("Content-Length: 0",))
        assert (reply.status, reply.body) == (405, serve.BODIES[405])
        assert reply.header("Allow") == "GET, HEAD"


@CON_3
def test_head_answers_as_get_without_a_body(site):
    with running(site.config) as server:
        for target in ("/", "/daily.html"):
            got, head = request(server, target), request(server, target, method="HEAD")
            assert (head.status, head.body) == (200, b""), target
            for name in ("Content-Type", "Content-Length"):
                assert head.header(name) == got.header(name), (target, name)
        assert (request(server, "/absent.html", method="HEAD").status,
                request(server, "/absent.html", method="HEAD").body) == (404, b"")
        foreign = request(server, "/", method="HEAD", hosts=("other.example",))
        assert (foreign.status, foreign.body) == (421, b"")


def _raw_reply(lines):
    def send(server):
        return parse_reply(exchange(server, ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")))
    return send


EVERY_STATUS = {
    "200": (lambda server: request(server, "/"), 200),
    "404": (lambda server: request(server, "/absent.html"), 404),
    "405": (lambda server: request(server, "/", method="PUT", extra=("Content-Length: 0",)), 405),
    "421": (lambda server: request(server, "/", hosts=("other.example",)), 421),
    "503": (None, 503),
    "400": (_raw_reply(["GET / extra HTTP/1.1", "Host: 127.0.0.1"]), 400),
    "414": (lambda server: request(server, "/" + "a" * 70000), 414),
    "431": (_raw_reply(["GET / HTTP/1.1", "Host: 127.0.0.1"] + [f"X-Many-{n}: 1" for n in range(150)]), 431),
}


@CON_3
@pytest.mark.parametrize("row", sorted(EVERY_STATUS), ids=sorted(EVERY_STATUS))
def test_every_response_carries_the_three_headers(site, row):
    assert len(EVERY_STATUS) == 8
    send, status = EVERY_STATUS[row]
    with running(site.config) as server:
        if send is None:
            (site.refresh / "current").unlink()
            send = lambda server: request(server, "/")  # noqa: E731
        reply = send(server)
        assert reply.status == status, reply.raw[:200]
        for name, value in THREE_HEADERS:
            assert reply.header(name) == value, (row, name)
        assert b"Traceback" not in reply.raw


@SR_3
def test_no_http_version_gets_no_answer(site, capsys):
    # Python 3.11 and 3.12 read header lines after an HTTP/0.9 line before any handler runs,
    # so there a bare line's connection closes at the read timeout; later releases close it at once.
    with running(site.config, read_timeout=1) as server:
        assert request(server, "/").status == 200  # control: a versioned request on the same server
        for line in (b"GET /\r\n", b"POST /\r\n", b"GET /\r\nHost: 127.0.0.1\r\n\r\n", b"GET /\r\n\r\n"):
            assert exchange(server, line) == b"", line
        for line in (b"GET\r\n", b"GET / HTTP/x\r\n\r\n"):
            raw = exchange(server, line)
            if raw:
                reply = parse_reply(raw)
                assert reply.status == 400, (line, raw[:200])
                for name, value in THREE_HEADERS:
                    assert reply.header(name) == value, (line, name)
    assert capsys.readouterr().err == ""


@CON_3
def test_idle_connections_time_out(site):
    deadline = Deadline()
    with running(site.config, read_timeout=1) as server:
        host, port = server.server_address[:2]

        def idle():
            sock = socket.create_connection((host, port), timeout=deadline.left())
            return sock

        one = idle()
        try:
            assert 0.5 < seconds_until_closed(one, deadline) < 5  # the 1 s given, not the 10 s default
        finally:
            one.close()
    with running(site.config, read_timeout=3) as server:
        host, port = server.server_address[:2]
        many = [idle() for _ in range(50)]
        try:
            # Accepted in order, so an answer here means the 50 were accepted before it.
            assert request(server, "/", deadline=deadline).status == 200
            closed, _, _ = select.select(many, [], [], 0)
            assert closed == [], f"{len(closed)} of 50 idle connections were already closed"
            for sock in many:
                seconds_until_closed(sock, deadline)
        finally:
            for sock in many:
                sock.close()
    with running(site.config) as server:
        assert server.RequestHandlerClass.timeout == serve.READ_TIMEOUT_SECONDS == 10


class ScriptedSocket:
    """A connected socket whose recv walks a script of byte strings and exceptions."""

    def __init__(self, *script):
        self.script = list(script)

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        return None

    def sendall(self, data):
        pass

    def settimeout(self, seconds):
        pass

    def recv(self, size):
        if not self.script:
            raise AssertionError("recv was called after the script ran out")
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


ENDED = [ConnectionResetError, ConnectionAbortedError]


@pytest.mark.parametrize("error", ENDED)
def test_exchange_takes_an_ended_connection_as_the_end(monkeypatch, error):
    sock = ScriptedSocket(b"part", error())
    monkeypatch.setattr(socket, "create_connection", lambda *args, **kwargs: sock)
    assert exchange_to(("127.0.0.1", 1), b"x") == b"part"


@pytest.mark.parametrize("error", ENDED)
def test_seconds_until_closed_takes_an_ended_connection_as_closed(error):
    sock = ScriptedSocket(b"x", error())
    assert seconds_until_closed(sock, Deadline()) >= 0
    assert sock.script == []


@pytest.mark.parametrize("reader", ["exchange_to", "seconds_until_closed"])
def test_a_timeout_still_raises_in_the_readers(monkeypatch, reader):
    sock = ScriptedSocket(TimeoutError())
    monkeypatch.setattr(socket, "create_connection", lambda *args, **kwargs: sock)
    with pytest.raises(TimeoutError):
        if reader == "exchange_to":
            exchange_to(("127.0.0.1", 1), b"x")
        else:
            seconds_until_closed(sock, Deadline())


@CON_3
def test_ipv6_loopback_serves_with_a_bracketed_host(tmp_path):
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as probe:
            probe.bind(("::1", 0))
    except OSError:
        pytest.skip("IPv6 loopback is not available here")
    v6 = make_site(tmp_path, address="::1")
    with running(v6.config) as server:
        port = server.server_address[1]
        for host in ("[::1]", f"[::1]:{port}"):
            reply = request(server, "/", hosts=(host,))
            assert (reply.status, reply.body) == (200, PAGES["index.html"]), host
        assert request(server, "/", hosts=("::1",)).status == 421


@pytest.mark.verifies("gantry:CON-3", "gantry:BRule-3")
def test_bound_to_one_address_only(site):
    if sys.platform != "linux":
        pytest.skip("only Linux routes all of 127.0.0.0/8 to the loopback interface")
    with running(site.config) as server:
        port = server.server_address[1]
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.2", port), timeout=5).close()
    # Control: the same connection is accepted when something listens on that address.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as other:
        other.bind(("127.0.0.2", 0))
        other.listen()
        socket.create_connection(("127.0.0.2", other.getsockname()[1]), timeout=5).close()


@CON_3
def test_a_second_bind_fails(site):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        with pytest.raises(OSError):
            serve.start_server(site.config, port=held.getsockname()[1])
    with pytest.raises(OSError):
        serve.start_server(with_serve(site.config, "192.0.2.1"), port=0)


# --- the gantry serve command -------------------------------------------------------------

def free_port() -> int:
    """A port no listener holds now: bound, read and released."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def serve_config(folder, serve_lines, *, refresh=True):
    tail = ('\n[refresh]\ndir = "refresh"\n' if refresh else "") + "\n[serve]\n" + serve_lines
    return write_config(folder, tail=tail)


CLI_REFUSALS = {
    "v4-unspecified": ('address = "0.0.0.0"\n', "'serve.address'"),
    "v6-unspecified": ('address = "::"\n', "'serve.address'"),
    "v6-unspecified-0": ('address = "::0"\n', "'serve.address'"),
    "mapped-unspecified": ('address = "::ffff:0.0.0.0"\n', "'serve.address'"),
    "empty": ('address = ""\n', "'serve.address'"),
    "host-name": ('address = "localhost"\n', "'serve.address'"),
    "no-address": ("port = 8080\n", "[serve] address"),
    "no-refresh-dir": ('address = "127.0.0.1"\n', "[refresh] dir"),
}


@CON_3
@pytest.mark.parametrize("row", sorted(CLI_REFUSALS), ids=sorted(CLI_REFUSALS))
def test_cli_refuses_rows(tmp_path, capsys, monkeypatch, row):
    from gantry.cli import main

    def bound(self):
        raise AssertionError("a refused config reached the bind")

    monkeypatch.setattr(serve._Server, "server_bind", bound)  # so a lost rule fails here and never listens
    assert len(CLI_REFUSALS) == 8
    lines, named = CLI_REFUSALS[row]
    path = serve_config(tmp_path / "inst", lines, refresh=row != "no-refresh-dir")
    assert main(["serve", "--config", str(path)]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith(f"gantry: error: {path}: ") and err.count("\n") == 1 and named in err, err


@CON_3
@pytest.mark.parametrize("ending", ["returns", "interrupt"])
def test_run_prints_the_line_then_stops_clean(site, capsys, ending):
    port = free_port()
    config = with_serve(site.config, "127.0.0.1", port)
    answered = []

    def until():
        reply = parse_reply(exchange_to(("127.0.0.1", port), b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"))
        answered.append(reply.status)
        if ending == "interrupt":
            raise KeyboardInterrupt

    assert serve.run(config, until=until) == 0
    out, err = capsys.readouterr()
    assert out == f"serving on 127.0.0.1 port {port}\n" and err == ""
    assert answered == [200]
    assert_port_free(port)


def assert_port_free(port):
    """No listener holds the port: it binds again, as a restarted server binds it (with
    SO_REUSEADDR off Windows, since the served connection leaves the port in TIME_WAIT)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as again:
        if os.name != "nt":
            again.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        again.bind(("127.0.0.1", port))
        again.listen()


@CON_3
def test_a_second_interrupt_during_the_stop_is_still_a_clean_end(site, monkeypatch, capsys):
    import signal

    numbers = (signal.SIGINT, signal.SIGTERM)
    before = [signal.getsignal(number) for number in numbers]
    real = serve._Server.shutdown

    def shutdown(self):
        signal.raise_signal(signal.SIGINT)  # the second Ctrl+C, while the server is stopping
        real(self)

    monkeypatch.setattr(serve._Server, "shutdown", shutdown)
    monkeypatch.setattr(serve, "_wait", lambda caught: signal.raise_signal(signal.SIGINT))
    try:
        code = serve.run(with_serve(site.config, "127.0.0.1", free_port()))
    except KeyboardInterrupt:  # let out, it would end the whole pytest session
        pytest.fail("the second interrupt was not caught")
    assert code == 0
    assert capsys.readouterr().err == ""
    assert [signal.getsignal(number) for number in numbers] == before


@CON_3
def test_run_bind_error_is_exit_1(site, capsys):
    assert serve.run(with_serve(site.config, "192.0.2.1", free_port()), until=lambda: None) == 1
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("gantry: error: cannot listen on 192.0.2.1 port ")
    assert err.count("\n") == 1 and "Traceback" not in err


def _child(config_path, deadline):
    """`python -m gantry serve` as a child with no PYTHONUNBUFFERED: (process, first stdout line,
    the lines queue), the first line read as bytes under the deadline."""
    import queue
    import subprocess

    from test_samples import ROOT

    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    child = subprocess.Popen([sys.executable, "-m", "gantry", "serve", "--config", str(config_path)],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=child_env(ROOT), creationflags=flags)
    lines = queue.Queue()
    threading.Thread(target=lambda: [lines.put(line) for line in iter(child.stdout.readline, b"")] + [lines.put(b"")],
                     daemon=True).start()
    try:
        first = lines.get(timeout=deadline.left())
    except queue.Empty:
        first = b""
    return child, first


SIGNALS = ["SIGTERM", "SIGINT"] if os.name != "nt" else ["forced"]


@CON_3
@pytest.mark.parametrize("ending", SIGNALS)
def test_cli_child_serves_and_ends_on_a_signal(site, ending):
    import signal

    deadline = Deadline(60)
    for attempt in range(3):
        port = free_port()
        path = serve_config(site.config.path.parent, f'address = "127.0.0.1"\nport = {port}\n')
        child, first = _child(path, deadline)
        try:
            if first == f"serving on 127.0.0.1 port {port}\n".encode("ascii"):
                break
            child.kill()
            _, err = child.communicate(timeout=deadline.left())
            assert b"cannot listen" in err and attempt < 2, (first, err)
        finally:
            if child.poll() is None and first == b"":
                child.kill()
                child.wait(timeout=deadline.left())
    try:
        reply = parse_reply(exchange_to(("127.0.0.1", port), b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n", deadline))
        assert (reply.status, reply.body) == (200, PAGES["index.html"])
        if ending == "forced":
            child.kill()
            child.wait(timeout=deadline.left())
            return
        child.send_signal(getattr(signal, ending))
        _, err = child.communicate(timeout=deadline.left())
        assert child.returncode == 0, err
        assert b"Traceback" not in err
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=10)


def test_a_client_that_goes_away_prints_nothing(site, monkeypatch, capsys):
    (site.generation / "big.html").write_bytes(b"x" * (32 * 1024 * 1024))
    ended = threading.Event()
    real = serve._Server.shutdown_request

    def shutdown_request(self, request):  # runs after handle_error, on the request's thread
        real(self, request)
        ended.set()

    monkeypatch.setattr(serve._Server, "shutdown_request", shutdown_request)
    with running(site.config) as server:
        with socket.create_connection(server.server_address[:2], timeout=5) as sock:
            sock.sendall(b"GET /big.html HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            assert sock.recv(1024).startswith(b"HTTP/1.0 200")
            # Linger 0: closing resets the connection while the page is being written.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack(LINGER, 1, 0))
        assert ended.wait(10)
        assert capsys.readouterr().err == ""

        # Control: any other error on a request's thread is still reported.
        def broken():
            raise RuntimeError("planted")

        ended.clear()
        before_each_request(server, broken)
        assert exchange(server, b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n") == b""
        assert ended.wait(10)
        assert "RuntimeError: planted" in capsys.readouterr().err


@CON_3
def test_a_slow_reader_gets_the_whole_page(site):
    # The timeout bounds each wait for the system to take more, never the whole page: this client
    # takes longer than the timeout over the page and never stops reading. Its row is for these small
    # socket buffers alone. With large ones the system frees room in larger steps, and a reader slower
    # than one step per timeout is cut off.
    page = bytes(range(256)) * (160 * 4)  # 160 KiB
    (site.generation / "big.html").write_bytes(page)
    deadline = Deadline(60)
    timeout = 1.5
    with running(site.config, read_timeout=timeout) as server:
        server.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 16 * 1024)
        start = time.monotonic()
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16 * 1024)
            sock.settimeout(deadline.left())
            sock.connect(server.server_address[:2])
            sock.sendall(b"GET /big.html HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            chunks = []
            while chunk := sock.recv(4 * 1024):
                chunks.append(chunk)
                time.sleep(0.125)
                sock.settimeout(deadline.left())
        reply = parse_reply(b"".join(chunks))
    assert time.monotonic() - start > 2 * timeout  # or the row proves nothing
    assert reply.status == 200 and len(reply.body) == len(page) and reply.body == page
