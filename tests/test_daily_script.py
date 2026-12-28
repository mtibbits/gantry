"""The daily page's script (#330): gantry/static/daily.js, run through the page-script harness.

docs/daily-screen.md, "The page checks its age", states the checks and the words.
"""

import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import helpers_daily as h
import pytest
from helpers_daily import CONFIRMED, seen, show_again
from page_safety import HOSTILE
from page_script.harness import Planted, Request, open_page
from test_daily_page import THREE, ClocksGoBack, fallback
from test_worksite_page import find, tree, write

from gantry import config, render
from gantry.views import daily as view

pytestmark = pytest.mark.verifies("gantry:QA-3")

MINUTE = timedelta(minutes=1)
NEWER = {"newer": ("harbor",)}
BUILDS = {"unchecked": {}, "fires": {"fires": THREE}, "cannot-confirm": NEWER, "fires-unconfirmed": {"fires": THREE, **NEWER}}
DOUBTS = {"stale": (h.STALE_REASON, h.STALE_BANNER), "unreadable": (h.STALE_REASON, h.UNREADABLE_BANNER),
          "behind": (h.BEHIND_REASON, h.BEHIND_BANNER)}
TIME = "2026-01-20 07:45 (UTC+01:00)"
BUILT_AT = ' data-built-at="2026-01-20T07:45:00+01:00"'
INTERVAL = ' data-interval-minutes="15"'
SCRIPT = '<script id="gantry-page">'


def draw(**parts):
    return view.render_daily(h.value(**parts))


def swap(page, old, new):
    """The page with one text of it replaced, which must be there once."""
    assert page.count(old) == 1, old
    return page.replace(old, new)


def before_the_script(page, stub):
    return swap(page, SCRIPT, f"<script>{stub}</script>{SCRIPT}")


@contextmanager
def opened(folder, page, clock):
    with open_page(write(folder, page, name="daily.html"), clock=clock) as live:
        yield live


def stale(minutes, time=TIME):
    return h.STALE_BANNER.format(time=time, minutes=minutes)


def table(value, doubt=None, minutes=None):
    """What the page of this value shows, by the two tables of docs/daily-screen.md."""
    state, headline, reasons = value["state"], value["headline"], value["reasons"]
    if doubt is None:
        return (*(CONFIRMED[:2] if state == "unchecked" else (state, headline)), "", reasons)
    reason, banner = DOUBTS[doubt]
    if state in ("unchecked", "cannot-confirm"):
        state, headline = "cannot-confirm", view.HEADLINES["cannot-confirm"].format(reason=reason)
    elif state == "fires":
        state, headline = "fires-unconfirmed", view.HEADLINES["fires-unconfirmed"].format(fires=headline)
    return state, headline, banner.format(time=TIME, minutes=minutes), [reason, *reasons]


# --- the check --------------------------------------------------------------------------------


@pytest.mark.parametrize("built", BUILDS)
def test_states_by_age(node, tmp_path, built):
    """One page moved through every doubt and back: each check starts from what the build wrote."""
    value = h.value(**BUILDS[built])
    assert value["state"] == built
    with opened(tmp_path, view.render_daily(value), h.BUILT + 10 * MINUTE) as page:
        assert seen(page) == table(value)
        for minutes, doubt in ((31, "stale"), (-8, "behind"), (10, None), (-8, "behind"), (45, "stale"), (10, None)):
            page.set_clock(h.BUILT + minutes * MINUTE)
            show_again(page)
            assert seen(page) == table(value, doubt, minutes)
            page.advance(60)
            assert seen(page) == table(value, doubt, minutes + 1)
        assert page.requests() == [] and page.reloads() == 0


@pytest.mark.parametrize("age, doubt", [
    (timedelta(0), None), (30 * MINUTE, None), (30 * MINUTE + timedelta(seconds=1), "stale"),
    (30 * MINUTE + timedelta(seconds=45), "stale"), (-4 * MINUTE, None),
    (-5 * MINUTE, None), (-5 * MINUTE - timedelta(seconds=1), "behind"), (-6 * MINUTE, "behind")])
def test_age_limits(node, tmp_path, age, doubt):
    """Both limits are strict, and the minutes are rounded down: 30 at 30:45."""
    with opened(tmp_path, draw(), h.BUILT + age) as page:
        assert seen(page) == table(h.value(), doubt, 30)


def test_left_open(node, tmp_path):
    for built, fresh, doubtful in (
            ("unchecked", ("none", "nothing on fire"), ("cannot-confirm", "cannot confirm: page is stale")),
            ("fires", ("fires", "3 fires"), ("fires-unconfirmed", "3 fires; cannot confirm the list is complete"))):
        with opened(tmp_path, draw(**BUILDS[built]), h.BUILT) as page:
            page.advance(30 * 60)
            assert seen(page) == (*fresh, "", [])
            page.advance(60)
            assert seen(page) == (*doubtful, stale(31), ["page is stale"])
            assert page.reloads() == 0


def test_stale_when_loaded(node, tmp_path):
    with opened(tmp_path, draw(), h.BUILT + 3 * 60 * MINUTE) as page:
        assert seen(page) == table(h.value(), "stale", 180)


def test_stale_when_shown_again(node, tmp_path):
    with opened(tmp_path, draw(), h.BUILT) as page:
        page.set_visible(False)
        page.advance(31 * 60)
        assert seen(page) == CONFIRMED  # a hidden page runs no timer
        page.set_visible(True)
        assert seen(page) == table(h.value(), "stale", 31)


@pytest.mark.parametrize("built", ("cannot-confirm", "fires-unconfirmed"))
@pytest.mark.parametrize("age, doubt", ((0, None), (180, "stale")))
def test_unconfirmed_states_stay(node, tmp_path, built, age, doubt):
    """Only a new build clears what the build could not confirm."""
    value = h.value(record=h.update("fresh", interval_minutes=60), **BUILDS[built])
    with opened(tmp_path, view.render_daily(value), h.BUILT + age * MINUTE) as page:
        for minutes in range(age, age + 41):
            assert seen(page) == table(value, doubt, minutes) and seen(page)[0] == built
            page.advance(60)
        for _ in range(3):
            show_again(page)
            assert seen(page) == table(value, doubt, age + 41)


def test_without_its_script(node, tmp_path):
    page = swap(draw(), f'{SCRIPT}{render.asset("static/daily.js")}</script>', "")
    with opened(tmp_path, page, h.BUILT) as live:
        live.advance(60)
        assert seen(live) == ("unchecked", "cannot confirm: this page has not checked its age", "", [])


def test_age_across_a_clock_change(node, tmp_path):
    """An age is real time: the zone's clock goes back an hour ten minutes after this build."""
    built = datetime(2026, 10, 25, 0, 50, tzinfo=timezone.utc)
    made = h.result(record=h.update("fresh", last_ok_at=built.isoformat()), built=built)
    page = view.render_daily(view.daily_value(made, local=ClocksGoBack()))
    with opened(tmp_path, page, built + 29 * MINUTE) as live:
        assert seen(live) == CONFIRMED
        live.advance(2 * 60)
        assert seen(live)[::2] == ("cannot-confirm", stale(31, "2026-10-25 02:50 (UTC+02:00)"))


@pytest.mark.parametrize("old, new", [
    (BUILT_AT, ""), *((BUILT_AT, f' data-built-at="{one}"') for one in (
        "", "soon", "2026-01-20T07:45:00", "2026-01-20T07:45:00Z", "2026-13-20T07:45:00+01:00",
        "2026-02-30T07:45:00+01:00", "2026-01-20T25:45:00+01:00")),
    (INTERVAL, ""), *((INTERVAL, f' data-interval-minutes="{one}"') for one in (
        "", "0", "0000", str(config.REFRESH_MINUTES_MAX + 1), "x", "-15", "1.5", "15 "))])
def test_unreadable_times(node, tmp_path, old, new):
    """Each counts as stale, at an instant when the page as built is fresh."""
    with opened(tmp_path, swap(draw(), old, new), h.BUILT) as page:
        assert seen(page) == table(h.value(), "unreadable")
        page.advance(60)
        assert seen(page) == table(h.value(), "unreadable")


def test_the_longest_interval_is_readable(node, tmp_path):
    page = draw(record=h.update("fresh", interval_minutes=config.REFRESH_MINUTES_MAX))
    with opened(tmp_path, page, h.BUILT) as live:
        assert seen(live) == CONFIRMED


@pytest.mark.parametrize("parts, age, banner", [
    ({}, 0, ""), ({}, 31, stale(31)), ({}, -6, h.BEHIND_BANNER), ({"built": None}, 0, h.UNREADABLE_BANNER)],
    ids=["fresh", "stale", "behind", "no build time"])
def test_fallback_page(node, tmp_path, parts, age, banner):
    """Its headline says why it is there, stale or not."""
    with opened(tmp_path, fallback(**parts), h.BUILT + age * MINUTE) as page:
        for _ in range(2):
            assert seen(page) == ("cannot-confirm", "cannot confirm: the daily page could not be built", banner, [])
            assert page.query("#reasons") == []
            show_again(page)


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("text", HOSTILE)
def test_nothing_is_built_as_markup(node, tmp_path, text):
    """The script writes the built headline back, and that headline holds record text."""
    planted = [f"{text}: WBS.md is newer than devagent's data"]
    with opened(tmp_path, draw(newer=(text,)), h.BUILT + 31 * MINUTE) as page:
        assert seen(page)[1] == "cannot confirm: page is stale"
        assert page.planted_nodes(planted) == Planted([], [], [])
        page.set_clock(h.BUILT)
        show_again(page)
        assert seen(page) == ("cannot-confirm", f"cannot confirm: {planted[0]}", "", planted)
        assert page.planted_nodes(planted) == Planted([], [], [])


def test_built_states_outside_the_table(node, tmp_path):
    """A page saved from a browser holds `none`; a state the script does not know is never improved."""
    head = '<h1 data-state="unchecked">cannot confirm: this page has not checked its age</h1>'
    saved = swap(draw(), head, '<h1 data-state="none">nothing on fire</h1>')
    odd = swap(draw(), head, '<h1 data-state="odd">what the build wrote</h1>')
    for page, fresh, doubtful in (
            (saved, CONFIRMED, table(h.value(), "stale", 31)),
            (odd, ("odd", "what the build wrote", "", []), ("odd", "what the build wrote", stale(31), []))):
        with opened(tmp_path, page, h.BUILT) as live:
            assert seen(live) == fresh
            live.advance(31 * 60)
            assert seen(live) == doubtful


WATCH = """
(function () {
  const body = document.body, real = window.setInterval;
  window.setInterval = function (...args) {
    if (!("firstTimer" in body.dataset)) body.dataset.firstTimer = document.querySelector("h1").dataset.state;
    return real.apply(window, args);
  };
  const watch = new MutationObserver((records) => {
    for (const one of records) {
      const el = one.target.nodeType === 1 ? one.target : one.target.parentNode;
      body.dataset.changed = (body.dataset.changed || "") + " " + el.tagName + ":" + el.getAttribute("aria-live");
    }
  });
  for (const selector of ["#banner", "h1", "#reasons"]) {
    watch.observe(document.querySelector(selector), { attributes: true, characterData: true, childList: true, subtree: true });
  }
})();
"""


def test_order_and_quiet_checks(node, tmp_path):
    """The first check runs before any timer is set, and a check that finds nothing new writes nothing:
    the banner is an alert, so a rewrite would be read aloud every minute."""
    page = before_the_script(draw(), WATCH)

    def changed(live):
        return live.query("body")[0].attrs.get("data-changed", "").split()

    with opened(tmp_path, page, h.BUILT) as live:
        assert live.query("body")[0].attrs["data-first-timer"] == "none"
        before = changed(live)
        assert before != []  # the control: the first check's own changes were seen
        live.advance(10 * 60)
        assert changed(live) == before
    with opened(tmp_path, page, h.BUILT + 31 * MINUTE) as live:
        before = changed(live)
        live.advance(10 * 60)
        assert changed(live)[len(before):] == ["SPAN:off"] * 10
        assert seen(live)[2] == stale(41)
        assert [one.text for one in live.query("#banner > span")] == ["41"]


# --- the reload -------------------------------------------------------------------------------


def later_build(minutes, **parts):
    """A build made this long after h.BUILT, from data updated then."""
    at = h.BUILT + minutes * MINUTE
    return draw(built=at, record=h.update("fresh", last_ok_at=at.isoformat()), **parts)


def own_heads(page, folder, times):
    return page.requests() == [Request("HEAD", (folder / "daily.html").as_uri(), "no-store", "fetch")] * times


@pytest.mark.parametrize("status", (200, 204))
def test_reloads_on_2xx(node, tmp_path, status):
    with opened(tmp_path, draw(), h.BUILT) as page:
        page.set_status(status)
        page.advance(15 * 60 - 1)
        assert (page.requests(), page.reloads()) == ([], 0)
        page.advance(1)
        assert own_heads(page, tmp_path, 1) and page.reloads() == 1


@pytest.mark.parametrize("status", (404, 502, 503, 302, None))
def test_stays_on_any_other_answer(node, tmp_path, status):
    """The answer changes nothing on the page; only the age does."""
    with opened(tmp_path, draw(), h.BUILT) as page:
        page.set_status(status)
        page.advance(14 * 60)
        before = page.query("body, body *")
        page.advance(60)
        assert own_heads(page, tmp_path, 1) and page.query("body, body *") == before
        page.advance(16 * 60)
        assert own_heads(page, tmp_path, 2) and page.reloads() == 0
        assert seen(page) == table(h.value(), "stale", 31)
        page.set_status(200)
        page.advance(14 * 60)
        assert own_heads(page, tmp_path, 3) and page.reloads() == 1


def test_request_options(node, tmp_path):
    """The harness does not see `redirect`, so this reads the options themselves: a browser that followed a
    redirect would take a sign-in page's 200 for the page's own."""
    stub = """(function () {
      const real = window.fetch;
      window.fetch = function (url, options) {
        document.body.dataset.asked = JSON.stringify([url === location.href, options]);
        return real.call(window, url, options);
      };
    })();"""
    with opened(tmp_path, before_the_script(draw(), stub), h.BUILT) as page:
        page.advance(15 * 60)
        asked = json.loads(page.query("body")[0].attrs["data-asked"])
        assert asked == [True, {"method": "HEAD", "cache": "no-store", "redirect": "manual"}]


def test_stays_on_a_redirect_as_a_browser_gives_it(node, tmp_path):
    """With `redirect: "manual"` a browser hides a redirect's status: the page sees 0, never the harness's 302."""
    stub = """window.fetch = function () {
      document.body.dataset.asked = "yes";
      return Promise.resolve({ ok: false, status: 0, type: "opaqueredirect" });
    };"""
    with opened(tmp_path, before_the_script(draw(), stub), h.BUILT) as page:
        page.advance(15 * 60)
        assert page.reloads() == 0 and seen(page) == CONFIRMED
        assert page.query("body")[0].attrs["data-asked"] == "yes"


def test_a_request_that_never_ends(node, tmp_path):
    page = before_the_script(draw(), "window.fetch = () => new Promise(() => {});")
    with opened(tmp_path, page, h.BUILT) as live:
        live.advance(31 * 60)
        assert seen(live)[2] == stale(31) and live.reloads() == 0


def test_reload_brings_the_new_build(node, tmp_path):
    with opened(tmp_path, draw(), h.BUILT) as page:
        page.set_status(200)
        write(tmp_path, later_build(14, fires=("p0",)), name="daily.html")
        page.advance(14 * 60)
        assert seen(page) == CONFIRMED
        page.advance(60)
        assert seen(page) == ("fires", "1 fire", "", []) and len(page.query("#fires > li")) == 1


def test_reload_of_the_same_old_build(node, tmp_path):
    """The refresh job has stopped and the server has not."""
    with opened(tmp_path, draw(), h.BUILT) as page:
        page.set_status(200)
        page.advance(30 * 60)
        assert page.reloads() == 2 and seen(page) == CONFIRMED
        page.advance(60)
        assert seen(page)[2] == stale(31)
        page.advance(14 * 60)  # no timer of the new page has run yet
        assert page.reloads() == 3
        assert seen(page) == table(h.value(), "stale", 45)


def test_the_interval_is_the_page_s(node, tmp_path):
    page = draw(record=h.update("fresh", interval_minutes=20))
    with opened(tmp_path, page, h.BUILT) as live:
        for seconds, times in ((20 * 60 - 1, 0), (1, 1), (20 * 60 - 1, 1), (1, 2)):
            live.advance(seconds)
            assert own_heads(live, tmp_path, times)


def test_default_interval(node, tmp_path):
    """A page whose interval cannot be read still asks, every config default."""
    default = config._REFRESH_KEYS_BY_NAME["interval_minutes"].default
    with opened(tmp_path, swap(draw(), INTERVAL, ""), h.BUILT) as page:
        page.advance(default * 60 - 1)
        assert page.requests() == []
        page.advance(1)
        assert own_heads(page, tmp_path, 1)


def test_fallback_reloads(node, tmp_path):
    failed = ("cannot-confirm", "cannot confirm: the daily page could not be built")
    with opened(tmp_path, fallback(), h.BUILT + 31 * MINUTE) as page:
        page.set_status(200)
        for _ in range(3):
            page.advance(15 * 60)
            assert seen(page)[:2] == failed and seen(page)[2] != ""
        assert page.reloads() == 3
        write(tmp_path, later_build(90), name="daily.html")
        page.advance(15 * 60)
        assert page.reloads() == 4 and seen(page) == CONFIRMED


def test_nothing_is_kept():
    """Private data does not outlive the open page: no storage, no worker, no manifest, no other request."""
    text = render.asset("static/daily.js")
    for name in ("serviceWorker", "localStorage", "sessionStorage", "indexedDB", "caches", "XMLHttpRequest", "sendBeacon"):
        assert name not in text, name
    assert not find(tree(draw()), "link")
