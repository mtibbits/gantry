"""`gantry serve` with [serve] live_pages (#290): real builds, a real server and machine services on loopback."""

import json
import os
import re
import shutil
import socket
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from helpers_config import copy_samples, demo_build, literal, replace_bytes, run_main, written_bytes
from helpers_links import symlink
from helpers_live_fetch import body_of, never, says, serving
from page_safety import assert_page_safe
from page_script.harness import open_url
from test_live_data_build import live
from test_live_page import DATA, MACHINES, PAGE, SAMPLES, breaks, copied, drawn, line, reason_line
from test_serve import (  # noqa: F401 (quick_shutdown is a fixture)
    GENERATION,
    SLASH,
    before_each_request,
    plant_generation,
    quick_shutdown,
    request,
    running,
)

from gantry import lane_board, live_page
from gantry.config import load_config
from gantry.views import lanes

pytestmark = pytest.mark.verifies("gantry:FR-41")

START = datetime(2026, 3, 4, 5, 6, 7, tzinfo=timezone.utc)
HEALTH = "prometheus"
SERVE = '\n[serve]\naddress = "127.0.0.1"\nlive_pages = {on}\n\n[refresh]\ndir = {refresh}\n'


def placeholder(name):
    return f"http://{name}.example"


@pytest.fixture(scope="module")
def install(tmp_path_factory):
    """(the config's text with an address for each service, the folder it is for, {file: bytes} of its build)."""
    copy = copy_samples(tmp_path_factory.mktemp("serve-live"))
    path = copy / "gantry.sample.toml"
    for name in MACHINES:
        replace_bytes(path, f'file = "live/{name}.json"', f'url = "{placeholder(name)}/snapshot.json"')
    replace_bytes(path, 'file = "live/health.json"', f'url = "{placeholder(HEALTH)}"')
    text = path.read_text(encoding="utf-8")
    path.write_text(text + SERVE.format(on="true", refresh=literal("refresh")), encoding="utf-8", newline="")
    out = copy.parent / "generation"
    code, _, err = run_main("--config", str(path), "--output-dir", str(out))
    assert code == 0, err
    files = written_bytes(out)
    assert {PAGE, DATA, "build.json", "index.html"} <= set(files)
    return text, copy, files


def answer(name):
    """What a machine's service answers, or what Prometheus answers for any machine."""
    if name != HEALTH:
        return (SAMPLES / f"{'tern' if name == 'plover' else name}.json").read_bytes().replace(
            b'"machine": "tern"', f'"machine": "{name}"'.encode())
    return json.dumps(json.loads((SAMPLES / "health.json").read_bytes())["gannet"]).encode()


class Place:
    """One installation with a live generation, and a service for each machine and for Prometheus."""

    def __init__(self, install, tmp_path, start):
        self.text, self.copy, files = install
        self.files, self.refresh = dict(files), tmp_path / "refresh"
        self.generation = plant_generation(self.refresh, GENERATION, self.files)
        self.live(GENERATION)
        self.services = {name: start(says(body_of(answer(name)))) for name in (*MACHINES, HEALTH)}

    def live(self, name):
        (self.refresh / "current").write_bytes(name.encode("ascii"))

    def config(self, *, on=True, change=lambda text: text):
        text = self.text
        for name, service in self.services.items():
            text = text.replace(placeholder(name), service.url(""))
        path = self.copy / f"{self.refresh.parent.name}.toml"
        path.write_text(change(text) + SERVE.format(on=str(on).lower(), refresh=literal(str(self.refresh))),
                        encoding="utf-8", newline="")
        return load_config(path)

    def asked(self):
        return {name: service.connections for name, service in self.services.items()}


@pytest.fixture
def place(install, tmp_path):
    with serving() as start:
        yield Place(install, tmp_path, start)


ONCE = {"gannet": 1, "tern": 1, "plover": 1, HEALTH: 3}
NEVER = dict.fromkeys(ONCE, 0)


class Clock:
    """The live page's two clocks, moved by hand."""

    def __init__(self, monkeypatch):
        self.passed = 0.0
        monkeypatch.setattr(live_page, "_now", lambda: START + timedelta(seconds=self.passed))
        monkeypatch.setattr(live_page, "_monotonic", lambda: 1000.0 + self.passed)


@pytest.fixture
def clock(monkeypatch):
    return Clock(monkeypatch)


# --- the data file is never sent --------------------------------------------------------------


def short_name(path):
    """The file's 8.3 name, or None where the system gives it none."""
    if os.name != "nt":
        return None
    import ctypes

    found = ctypes.create_unicode_buffer(1024)
    assert ctypes.windll.kernel32.GetShortPathNameW(str(path), found, len(found))
    name = os.path.basename(found.value)
    return None if name.lower() == path.name.lower() else name


@pytest.mark.verifies("gantry:SR-3")
@pytest.mark.parametrize("on", [True, False])
def test_the_data_file_is_404(place, on):
    data = place.generation / DATA
    os.link(data, place.generation / "linked.json")
    for name in (f"sites/{DATA}", "sites/other.json", f"other-{DATA}"):
        (place.generation / name).write_bytes(place.files[DATA])
    windows = {"/LIVE-DATA.JSON": "LIVE-DATA.JSON", "/live-data.json.": DATA + ".", "/live-data.json%20": DATA + " "}
    short = short_name(data)
    if short is not None:
        windows["/" + short.replace("~", "%7E")] = windows["/" + short] = short
    if os.name == "nt":  # so that no row passes only because there is no such file
        for name in windows.values():
            with open(os.path.join(place.generation, name), "rb") as f:
                assert f.read() == place.files[DATA], name
    targets = ["/live-data.json", "/live-data.json?x", "/live-data.json#x", "/live%2Ddata.json", "/linked.json",
               f"/sites/{DATA}", *windows]
    with running(place.config(on=on)) as server:
        for target in targets:
            for method in ("GET", "HEAD"):
                reply = request(server, target, method=method)
                assert reply.status == 404 and b"live_data_version" not in reply.raw, (method, target)
        # A control: a file is refused for what it is, not for what is in it.
        for target in ("/sites/other.json", f"/other-{DATA}"):
            assert request(server, target).body == place.files[DATA]


@pytest.mark.verifies("gantry:SR-3")
def test_a_link_to_the_data_file_is_404(place):
    symlink(place.generation / DATA, place.generation / "link.json")
    symlink(place.generation / "build.json", place.generation / "other.json")
    with running(place.config()) as server:
        assert request(server, "/link.json").status == 404 and request(server, "/other.json").status == 200


def test_a_generation_without_the_data_file_is_served(place):
    (place.generation / DATA).unlink()
    with running(place.config(on=False)) as server:
        assert request(server, "/index.html").body == place.files["index.html"]
        assert request(server, "/live-data.json").status == 404


# --- when it is live --------------------------------------------------------------------------


@pytest.fixture
def connects(monkeypatch):
    """Every connection and name lookup of a thread other than the test's own, which is the client's."""
    made, own = [], threading.get_ident()

    def recorded(name, real):
        def call(*args, **kwargs):
            if threading.get_ident() != own:
                made.append(name)
            return real(*args, **kwargs)
        return call

    monkeypatch.setattr(socket.socket, "connect", recorded("connect", socket.socket.connect))
    monkeypatch.setattr(socket, "getaddrinfo", recorded("getaddrinfo", socket.getaddrinfo))
    return made


def without_machines(text):
    start, end = text.index("[machine.gannet]"), text.index("[look_back]")
    return text[:start] + text[end:]


def test_key_off_opens_no_connection(place, connects):
    with running(place.config(on=False)) as server:
        assert request(server, "/lanes.html").body == place.files[PAGE]
    assert connects == [] and place.asked() == NEVER
    # A control: the same installation with the key on.
    with running(place.config()) as server:
        assert drawn(request(server, "/lanes.html").body.decode())
    assert "connect" in connects and place.asked() == ONCE


def test_with_nothing_to_draw_from_it_is_as_with_the_key_off(place, connects):
    with running(place.config(change=without_machines)) as server:
        assert request(server, "/lanes.html").body == place.files[PAGE]
    (place.generation / PAGE).unlink()
    for change in (lambda text: text.replace('lane_plan = "lane-plan.toml"\n', ""), lambda text: text):
        with running(place.config(change=change)) as server:
            assert request(server, "/lanes.html").status == 404
    assert connects == [] and place.asked() == NEVER


def test_other_pages_and_other_spellings_are_the_built_ones(place):
    with running(place.config()) as server:
        for name in ("index.html", "sites/harbor.html", "week.html"):
            assert request(server, "/" + name).body == place.files[name]
        other = request(server, "/LANES.HTML")
        assert other.status == 404 or other.body == place.files[PAGE]
    assert place.asked() == NEVER


def test_head_and_query_use_the_kept_page(place, clock):
    with running(place.config()) as server:
        head = request(server, "/lanes.html", method="HEAD")
        got, query, escaped = (request(server, target) for target in ("/lanes.html", "/lanes.html?x=1", "/lanes%2Ehtml"))
    assert drawn(got.body.decode()) and head.status == 200 and head.body == b""
    assert int(head.header("Content-Length")) == len(got.body)
    assert got.body == query.body == escaped.body and place.asked() == ONCE
    assert got.header("Content-Type") == "text/html; charset=utf-8" and got.header("Cache-Control") == "no-store"


def test_the_shared_rules_hold(place):
    with running(place.config()) as server:
        assert request(server, "/lanes.html", hosts=("other.example",)).status == 421
        assert request(server, "/lanes.html", method="POST").status == 405
        for target in ("/lanes.html/", "/sites/../lanes.html", SLASH * 2 + PAGE):
            assert request(server, target).status == 404
        (place.refresh / "current").write_bytes(b"")
        assert request(server, "/lanes.html").status == 503
        assert place.asked() == NEVER
        place.live(GENERATION)
        assert drawn(request(server, "/lanes.html").body.decode())


@pytest.mark.verifies("gantry:SR-3")
def test_a_request_cannot_choose_an_address(place, clock):
    with serving() as start:
        other = start(says(body_of(answer("gannet"))))
        address = other.url()
        with running(place.config()) as server:
            assert request(server, address).status == 404  # an absolute-form target
            for n, (target, extra) in enumerate((
                    (f"/lanes.html?url={address}", ()), (f"/lanes.html?gannet={address}#{address}", ()),
                    ("/lanes.html", (f"X-Forwarded-Host: 127.0.0.1:{other.port}", f"Referer: {address}",
                                     f"Origin: {address}", f"Forwarded: host=127.0.0.1:{other.port}"))), 1):
                clock.passed += 60
                assert drawn(request(server, target, extra=extra).body.decode())
                assert place.asked() == {name: n * times for name, times in ONCE.items()}
        assert other.connections == 0


def test_a_failed_page_is_the_built_one_with_its_reason(place):
    (place.generation / DATA).unlink()
    with running(place.config()) as server:
        page = request(server, "/lanes.html").body.decode()
    assert copied(page) and live_page.NO_DATA in page and place.asked() == NEVER
    assert_page_safe(page, ())


# --- end to end -------------------------------------------------------------------------------


def page_of(server):
    reply = request(server, "/lanes.html")
    assert reply.status == 200
    return reply.body.decode("utf-8")


def lane_of(page, name):
    return next(one for one in assert_page_safe(page, ())["lanes"] if one["name"] == name)


def asks_about_the_lamp():
    """gannet's snapshot after its idle session at the lighthouse began to ask about Issue-7."""
    doc = json.loads(answer("gannet"))
    session, = (one for one in doc["sessions"] if one.get("site") == "lighthouse")
    assert session.pop("stopped_before") and session["state"] == "idle"
    session.update(state="needs_operator", issue="Issue-7")
    return says(body_of(json.dumps(doc).encode()))


def test_a_changed_snapshot_shows_after_the_keep_time(place, clock):
    with running(place.config()) as server:
        first = page_of(server)
        assert lane_of(first, "lamp")["state"] == "idle"
        place.services["gannet"].handler = asks_about_the_lamp()
        clock.passed += live_page.KEEP_SECONDS - 0.1
        assert page_of(server) == first
        clock.passed += 0.2
        second = page_of(server)
        assert lane_of(second, "lamp")["state"] == "needs_you"
        assert second.count(">needs you<") == first.count(">needs you<") + 1
    assert written_bytes(place.generation) == place.files


def test_twenty_readers_cause_one_fetch(place):
    """The services answer only when all twenty have come."""
    here, count, lock, pages = threading.Event(), [0], threading.Lock(), []

    def came():
        with lock:
            count[0] += 1
            if count[0] == 20:
                here.set()

    for name, service in place.services.items():
        def handler(conn, server, data=body_of(answer(name))):
            assert here.wait(20)
            conn.sendall(data)
        service.handler = handler
    config = place.config(change=lambda text: text + "\n[live]\nfetch_timeout_seconds = 25\n")
    with running(config) as server:
        before_each_request(server, came)
        threads = [threading.Thread(target=lambda: pages.append(page_of(server))) for _ in range(20)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
    assert here.is_set() and len(pages) == 20 and len(set(pages)) == 1 and drawn(pages[0])
    assert place.asked() == ONCE


def test_everything_hangs(place):
    place.services["tern"].handler = place.services[HEALTH].handler = never
    config = place.config(change=lambda text: text + "\n[live]\nfetch_timeout_seconds = 3\n")
    with running(config) as server:
        started = time.monotonic()
        page = page_of(server)
        assert time.monotonic() - started < 5
    value = assert_page_safe(page, ())
    machines = {one["name"]: one for one in value["machines"]}
    assert drawn(page) and {one["health"]["health"] for one in machines.values()} == {"unknown"}
    assert "no answer" in machines["tern"]["reason"]
    states = {(one["machine"], one["name"]): one["state"] for one in value["lanes"]}
    assert states["tern", "stone"] == "unknown" and states["gannet", "cranes"] == "working"


def test_a_failed_page_recovers_by_itself(place, clock, monkeypatch):
    real = lane_board.lane_value
    monkeypatch.setattr(lane_board, "lane_value", breaks())
    with running(place.config()) as server:
        with open_url(f"http://127.0.0.1:{server.server_port}/lanes.html", clock=START) as page:
            shown, = page.query("#live")
            assert shown.attrs["data-live"] == "copy" and shown.text == reason_line(live_page.FAILED)
            assert page.query("section.lane")
            monkeypatch.setattr(lane_board, "lane_value", real)
            page.set_status(200)
            page.advance(30)
            shown, = page.query("#live")
            assert page.reloads() == 1 and shown.attrs["data-live"] == "drawn" and "Live data read" in shown.text


def test_a_page_left_open_stays_current(place, clock):
    """Snapshots that change only their time, for ten minutes; the limit is two."""
    def fresh(name):
        def handler(conn, server):
            doc = json.loads(answer(name))
            doc["taken_at"] = f"{live_page._now():%Y-%m-%dT%H:%M:%SZ}"
            conn.sendall(body_of(json.dumps(doc).encode()))
        return handler

    for name in MACHINES:
        place.services[name].handler = fresh(name)

    def late(page):
        return len(page.query(".late:not(.gone)")), sum("now old" in one.text for one in page.query("ul.machines li"))

    with running(place.config(change=lambda text: text.replace("as_of = 2026-01-20\n", ""))) as server:
        with open_url(f"http://127.0.0.1:{server.server_port}/lanes.html", clock=START) as page:
            page.set_status(200)
            for n in range(1, 21):
                clock.passed += 30
                page.advance(30)
                assert page.reloads() == n and late(page) == (0, 0)
            assert f"{live_page._now():%H:%M:%S} UTC" in page.query("#live")[0].text
            # A control: a server that no longer answers.
            page.set_status(None)
            page.advance(600)
            assert page.reloads() == 20 and min(late(page)) > 0


def test_the_drawn_page_equals_the_built_one(tmp_path, monkeypatch):
    """The sample installation, whose machines are files and whose time is fixed."""
    copy = live(copy_samples(tmp_path))
    replace_bytes(copy / "gantry.sample.toml", "live_pages = true\n",
                  'live_pages = true\naddress = "127.0.0.1"\n\n[refresh]\ndir = "refresh"\n')
    code, out, _, err = demo_build(tmp_path, monkeypatch, copy=copy)
    assert code == 0, err
    files = written_bytes(out)
    plant_generation(copy / "refresh", GENERATION, files)
    (copy / "refresh" / "current").write_bytes(GENERATION.encode("ascii"))
    with running(load_config(copy / "gantry.sample.toml")) as server:
        page = page_of(server)
    assert drawn(page) and "live-" not in files[PAGE].decode()
    for added in (r"; connect-src 'self'", r'<p class="label" id="live" data-live="drawn">[^<]*</p>',
                  r'<script id="gantry-live">.*?</script>'):
        page, times = re.subn(added, "", page, flags=re.DOTALL)
        assert times == 1, added
    page, times = re.subn(r'"heard_since":"[^"]*"', '"heard_since":null', page)
    assert times == 1 and page.encode("utf-8") == files[PAGE]


def test_an_unknown_version_gives_the_copy(place):
    doc = json.loads(place.files[DATA])
    (place.generation / DATA).write_text(json.dumps({**doc, "live_data_version": 2}), encoding="ascii")
    with running(place.config()) as server:
        page = page_of(server)
    assert copied(page) and line(page) == reason_line(live_page.OTHER_VERSION) and place.asked() == NEVER


SECOND = "20261217T130000Z-0a1b2c3e"


def second_build(place):
    """The files of a later build: other titles, another stamp and one page fewer in the bar."""
    doc = json.loads(place.files[DATA])
    doc["stamp"], doc["bar"]["views"] = "the second build", [one for one in doc["bar"]["views"] if one != "week.html"]
    for lane in doc["plan"]["lanes"]:
        for issue in lane["issues"]:
            if issue[5] is not None:
                issue[5][1] = "Second " + issue[5][1]
    return {**place.files, DATA: json.dumps(doc).encode("ascii"),
            PAGE: place.files[PAGE].replace(b"<h1>", b"<h1>Second ")}


@pytest.mark.parametrize("fails", [False, True])
def test_a_swap_during_the_fetch(place, clock, monkeypatch, fails):
    """A new build comes, and the old one is deleted, while the machines are asked."""
    def without_line(page):
        return page.replace(line(page), "")

    def swap(conn, server):
        if place.generation.exists():
            plant_generation(place.refresh, SECOND, second_build(place))
            place.live(SECOND)
            shutil.rmtree(place.generation)
        conn.sendall(body_of(answer("gannet")))

    with running(place.config()) as server:
        first = page_of(server)
        clock.passed += 60
        place.services["gannet"].handler = swap
        with monkeypatch.context() as patch:
            if fails:
                patch.setattr(lane_board, "lane_value", breaks())
            during = page_of(server)
        assert not place.generation.exists()
        if fails:
            assert during == lanes.with_live_line(place.files[PAGE].decode(), lanes.COPY, reason_line(live_page.FAILED))
        else:
            assert without_line(during) == without_line(first)
        clock.passed += 60
        after = page_of(server)
    value = assert_page_safe(after, ())
    titles = [issue["title"] for lane in value["lanes"] for issue in lane["issues"] if issue["title"]]
    assert drawn(after) and value["stamp"] == "the second build" and "the second build" not in first
    assert titles and all(title.startswith("Second ") for title in titles) and "Second " not in first
    bars = [re.search(r"<nav.*?</nav>", page, re.DOTALL).group() for page in (first, after)]
    assert "week.html" in bars[0] and "week.html" not in bars[1]
