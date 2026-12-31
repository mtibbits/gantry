"""The lane board that is drawn on request (#290): what is kept, what is said, and what a failure gives."""

import json
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from helpers_config import append_bytes, copy_samples, replace_bytes
from page_safety import HOSTILE, assert_no_external_resources, assert_page_safe
from test_live_data_build import KEY
from test_samples import ROOT

from gantry import build, lane_board, live_fetch
from gantry import live_page as lp
from gantry.config import load_config
from gantry.sites import config_roots
from gantry.views import lanes

pytestmark = pytest.mark.verifies("gantry:FR-41")

MACHINES = ("gannet", "tern", "plover")
START = datetime(2026, 3, 4, 5, 6, 7, tzinfo=timezone.utc)
NOTHING = (None, "no answer")
PAGE, DATA = "lanes.html", "live-data.json"
SAMPLES = ROOT / "samples" / "live"


def answers():
    """({machine: what its service answers}, {machine: what Prometheus answers about it}), from the sample's files."""
    health = json.loads((SAMPLES / "health.json").read_bytes())
    return ({name: ((SAMPLES / f"{name}.json").read_bytes(), None) for name in ("gannet", "tern")} | {
        "plover": NOTHING}, {name: (json.dumps(health[name]).encode(), None) for name in MACHINES})


class Fetch:
    """gantry.live_fetch without a network. `during` runs in the fetch of the machines, `asking` in Prometheus's."""

    LastSnapshots = live_fetch.LastSnapshots

    def __init__(self):
        (self.machines, self.health), self.calls = answers(), []
        self.during = self.asking = lambda: None

    def fetch_machines(self, config):
        self.calls.append("machines")
        self.during()
        return dict(self.machines)

    def fetch_all(self, addresses, seconds, limit):
        self.calls.append("health")
        self.asking()
        return {name: self.health[name] for name in addresses}


class Clock:
    def __init__(self):
        self.passed = 0.0

    def now(self):
        return START + timedelta(seconds=self.passed)

    def monotonic(self):
        return 1000.0 + self.passed


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """(config, {file: bytes}) of a build whose machines and Prometheus have addresses."""
    path = copy_samples(tmp_path_factory.mktemp("live-page")) / "gantry.sample.toml"
    append_bytes(path, KEY)
    for name in MACHINES:
        replace_bytes(path, f'file = "live/{name}.json"', f'url = "http://{name}.example/snapshot.json"')
    replace_bytes(path, 'file = "live/health.json"', 'url = "http://prometheus.example"')
    config = load_config(path)
    build.write_all(build.build_all(config))
    return config, {name: (path.parent / "out" / name).read_bytes() for name in (PAGE, DATA)}


class Case:
    """A LiveBoard with what it is given and what it said."""

    def __init__(self, built):
        self.config, files = built
        self.files, self.asked, self.fetch, self.said = dict(files), [], Fetch(), []
        self.restart()

    def restart(self):
        self.board = lp.LiveBoard(self.config, config_roots(self.config, purpose="serve"), self.fetch,
                                  said=self.said.append)

    def read(self, name):
        self.asked.append(name)
        return self.files.get(name)

    def page(self):
        return self.board.page(self.read).decode("utf-8")

    def data(self, change):
        doc = json.loads(self.files[DATA])
        change(doc)
        self.files[DATA] = json.dumps(doc).encode()

    def checked(self, page):
        """The page's embedded value, after the page passed both checkers."""
        links = [machine.link.address if machine.link else None for machine in self.config.machines.values()]
        assert_no_external_resources(page, links=[link.address for link in self.config.links], page_name=PAGE,
                                     machine_links=links)
        return assert_page_safe(page, ())


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(lp, "_now", clock.now)
    monkeypatch.setattr(lp, "_monotonic", clock.monotonic)
    return clock


@pytest.fixture
def case(built, clock):
    return Case(built)


def drawn(page):
    return 'id="live" data-live="drawn"' in page


def copied(page):
    return 'id="live" data-live="copy"' in page


def line(page):
    return page.partition('id="live" data-live="')[2].partition(">")[2].partition("</p>")[0]


def reason_line(reason):
    return f"The live version could not be drawn: {reason}. This is the page of the last build."


def breaks(message="it broke", kind=RuntimeError):
    def broken(*args, **kwargs):
        raise kind(message)
    return broken


# --- one page for many readers ----------------------------------------------------------------


def test_a_page_is_drawn_from_the_machines(case):
    page = case.page()
    value = case.checked(page)
    assert drawn(page) and case.said == [] and sorted(case.fetch.calls) == ["health", "machines"]
    assert {one["name"]: one["kind"] for one in value["machines"]} == {
        "gannet": "in_part", "tern": "old", "plover": "never"}
    assert case.files[PAGE].decode("utf-8").count("by_server") and "by_server" not in json.dumps(value)
    # The bar is the one of the built page.
    bar = case.files[PAGE].decode("utf-8").partition("<nav")[2].partition("</nav>")[0]
    assert bar and f"<nav{bar}</nav>" in page


def test_a_page_is_kept_five_seconds(case, clock):
    def slow():
        clock.passed += 3

    assert lp.KEEP_SECONDS == 5
    case.fetch.during = slow
    first = case.board.page(case.read)
    assert clock.passed == 3
    case.fetch.machines["gannet"] = NOTHING
    clock.passed = 3 + 4.9
    assert case.board.page(case.read) is first and case.fetch.calls.count("machines") == 1
    clock.passed = 3 + 5.1
    assert case.board.page(case.read) != first and case.fetch.calls.count("machines") == 2


def test_both_are_asked_at_the_same_time(case):
    both = threading.Barrier(2)
    case.fetch.during = case.fetch.asking = lambda: both.wait(timeout=10)
    assert drawn(case.page()) and case.said == []


def test_no_built_page_is_none(case):
    page = case.files.pop(PAGE)
    assert case.board.page(case.read) is None and case.board.page(case.read) is None
    assert case.asked == [PAGE, PAGE] and case.fetch.calls == []
    case.files[PAGE] = page
    assert drawn(case.page())


def test_the_files_are_read_before_the_fetch(case):
    def gone():
        case.files.clear()

    case.fetch.during = gone
    assert drawn(case.page()) and case.asked == [PAGE, DATA]


class Turnstile:
    """A lock that tells when `readers` have asked for it."""

    def __init__(self, readers):
        self.lock, self.asked, self.all, self.readers = threading.Lock(), 0, threading.Event(), readers
        self.count = threading.Lock()

    def __enter__(self):
        with self.count:
            self.asked += 1
            if self.asked == self.readers:
                self.all.set()
        self.lock.acquire()

    def __exit__(self, *exc):
        self.lock.release()


def readers(case, number):
    """The pages that `number` readers get who all ask while the first one's drawing runs."""
    turnstile = case.board._lock = Turnstile(number)
    case.fetch.during, pages = lambda: turnstile.all.wait(timeout=20), []
    threads = [threading.Thread(target=lambda: pages.append(case.board.page(case.read))) for _ in range(number)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert turnstile.all.is_set() and len(pages) == number
    return pages


def test_readers_share_one_drawing(case):
    pages = readers(case, 8)
    assert len(set(pages)) == 1 and drawn(pages[0].decode()) and case.fetch.calls.count("machines") == 1


def test_drawing_the_sample_takes_under_a_second(case, clock):
    """The fetch answers at once here."""
    took = []
    for _ in range(3):
        clock.passed += 60
        started = time.perf_counter()
        page = case.page()
        took.append(time.perf_counter() - started)
        assert drawn(page)
    assert min(took) < 1


# --- the reasons ------------------------------------------------------------------------------


def spoil(case, reason):
    """The real cause of the reason."""
    if reason == lp.NO_DATA:
        del case.files[DATA]
    elif reason == lp.BAD_DATA:
        case.files[DATA] = case.files[DATA][:-20]
    elif reason == lp.OTHER_VERSION:
        case.data(lambda doc: doc.update(live_data_version=2))
    elif reason == lp.OTHER_MACHINES:
        case.data(lambda doc: doc["machines"].pop())
    elif reason == lp.FAILED:
        case.fetch.during = breaks()
    else:
        raise ValueError(reason)


@pytest.mark.parametrize("reason", lp.REASONS)
def test_each_reason(case, reason):
    spoil(case, reason)
    page, whole = case.page(), case.files[PAGE].decode("utf-8")
    assert copied(page) and line(page) == reason_line(reason)
    lanes_part = whole[whole.index('<ul class="machines">'):whole.index("</body>")]
    assert '<section class="lane"' in lanes_part and lanes_part in page
    case.checked(page)
    if reason != lp.FAILED:
        assert case.fetch.calls == []
    # These two alone need somebody to look at Gantry's own code.
    assert len(case.said) == (reason in (lp.BAD_DATA, lp.FAILED))
    # It is not kept.
    case.asked.clear()
    assert copied(case.page()) and PAGE in case.asked


def test_the_reasons_are_told_apart():
    assert len(set(lp.REASONS)) == 5


def other_shape(doc):
    doc["plan"]["lanes"][0]["issues"][0].append("more")


@pytest.mark.parametrize("change", [other_shape, lambda doc: doc.pop("stamp"), lambda doc: doc.update(more=1)])
def test_a_file_that_is_almost_right_cannot_be_read(case, change):
    case.data(change)
    assert line(case.page()) == reason_line(lp.BAD_DATA) and case.fetch.calls == []
    said, = case.said
    assert "ValueError at gantry.live_data:" in said and "more" not in said


def test_a_built_page_with_no_place_for_the_line_is_sent_as_it_is(case):
    """Such as one that another version of Gantry built."""
    del case.files[DATA]
    for page in (b"<html>an older page</html>", b"\xff\xfe no text"):
        case.files[PAGE] = page
        assert case.board.page(case.read) == page


PRIVATE = "C:" + r"\Users\someone\secret.json " + HOSTILE[0]  # split, so that no source holds a path


@pytest.mark.parametrize("where", ["fetch", "health", "value", "render"])
def test_a_reason_quotes_nothing(case, monkeypatch, where):
    broken = breaks(PRIVATE, KeyError)
    if where == "fetch":
        case.fetch.during = broken
    elif where == "health":
        case.fetch.asking = broken
    elif where == "value":
        monkeypatch.setattr(lane_board, "lane_value", broken)
    else:
        monkeypatch.setattr(lanes, "render_lanes", broken)
    pages = [case.page() for _ in range(3)]
    assert [line(page) for page in pages] == [reason_line(lp.FAILED)] * 3
    said, = case.said
    assert "KeyError at gantry." in said and "\n" not in said and PAGE in said
    for part in (PRIVATE, HOSTILE[0], "secret.json", "someone"):
        assert part not in said and all(part not in page for page in pages)


def test_it_says_so_again_after_a_drawn_page(case, clock):
    for _ in range(2):
        case.fetch.during = breaks()
        assert copied(case.page()) and copied(case.page())
        case.fetch.during = lambda: None
        assert drawn(case.page())
        clock.passed += 6
    assert len(case.said) == 2 and len(set(case.said)) == 1


def test_it_says_so_on_stderr(case, capsys):
    case.board = lp.LiveBoard(case.config, config_roots(case.config, purpose="serve"), case.fetch)
    case.fetch.during = breaks()
    assert copied(case.page())
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("gantry: ") and err.count("\n") == 1 and "RuntimeError at gantry.live_page:" in err


def test_after_an_error_the_next_page_is_normal(case, monkeypatch):
    real, failed = lane_board.lane_value, []

    def once(*args, **kwargs):
        if not failed:
            failed.append(1)
            raise RuntimeError("it broke")
        return real(*args, **kwargs)

    monkeypatch.setattr(lane_board, "lane_value", once)
    pages = readers(case, 6)
    assert len(set(pages)) == 1 and copied(pages[0].decode()) and case.fetch.calls.count("machines") == 1
    assert drawn(case.page())


# --- what the line and the lanes say ----------------------------------------------------------


def test_the_two_times(case, clock):
    def slow():
        clock.passed += 2

    case.fetch.during = slow
    read_at = datetime.fromisoformat(json.loads(case.files[DATA])["read_at"]).astimezone(timezone.utc)
    assert line(case.page()) == ("Live data read 2026-03-04 05:06:09 UTC. Planning data read by the last build "
                                 f"{read_at:%Y-%m-%d %H:%M:%S} UTC; when it was last updated is not known.")
    clock.passed += 60
    case.data(lambda doc: doc.update(updated="2026-03-04T04:00:01+05:30"))
    assert line(case.page()) == ("Live data read 2026-03-04 05:07:11 UTC. Planning data last updated "
                                 "2026-03-03 22:30:01 UTC.")


def test_a_machine_that_stops_answering(case, clock):
    assert "gannet" in case.page()
    case.fetch.machines["gannet"] = NOTHING
    clock.passed += 60
    value = case.checked(case.page())
    assert value["machines"][0]["kind"] == "last_read" and value["machines"][0]["taken_at"] == "2026-01-19T23:59:20Z"
    clock.passed += 60
    case.restart()
    page = case.page()
    assert case.checked(page)["machines"][0]["kind"] == "never"
    assert "gannet has given no usable snapshot since the server started at 2026-03-04 05:08 UTC" in page


def test_every_machine_down_together(case, clock):
    before = case.checked(case.page())
    assert {one["name"]: one["health"]["health"] for one in before["machines"]} == {
        "gannet": "up", "tern": "down", "plover": "strained"}
    case.fetch.machines = dict.fromkeys(MACHINES, NOTHING)
    nobody = {"status": "success", "data": {"resultType": "vector", "result": [
        {"metric": {"gantry": "up"}, "value": [1768867180, "0"]}]}}
    case.fetch.health = dict.fromkeys(MACHINES, (json.dumps(nobody).encode(), None))
    clock.passed += 60
    value = case.checked(case.page())
    assert {one["health"]["health"] for one in value["machines"]} == {"down"}
    assert {lane["health"]["health"] for lane in value["lanes"]} == {"down"}
    # Each lane names its own open issues that are neither held back nor parked, on its own machine.
    stranded = {(lane["machine"], lane["name"]): [(one["machine"], one["issues"]) for one in lane["health"]["stranded"]]
                for lane in value["lanes"]}
    assert stranded == {
        ("gannet", "cranes"): [("gannet", ["Issue-6", "Issue-7"])],
        ("gannet", "stone"): [("gannet", ["quarry:Issue-3", "quarry:Issue-5"])],
        ("tern", "stone"): [("tern", ["Issue-8"])],
        ("gannet", "lamp"): [("gannet", ["Issue-7", "Issue-12", "Issue-10"])],
        ("gannet", "keeper"): [("gannet", ["Issue-9", "Issue-8"])],
        ("gannet", "water"): [], ("gannet", "quay"): []}
