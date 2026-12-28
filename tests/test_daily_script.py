"""The daily page's script (#330): gantry/static/daily.js, run through the page-script harness.

docs/daily-screen.md, "The page checks its age", states the checks and the words.
"""

import re
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import helpers_daily as h
import pytest
from page_safety import HOSTILE
from page_script.harness import Planted, open_page
from test_daily_page import THREE, ClocksGoBack, fallback

from gantry import render
from gantry.views import daily as view

pytestmark = pytest.mark.verifies("gantry:QA-3")

MINUTE = timedelta(minutes=1)
NEWER = {"newer": ("harbor",)}
BUILDS = {"unchecked": {}, "fires": {"fires": THREE}, "cannot-confirm": NEWER, "fires-unconfirmed": {"fires": THREE, **NEWER}}
CONFIRMED = ("none", "nothing on fire", "", [])
BANNERS = {"stale": h.STALE_BANNER, "unreadable": h.UNREADABLE_BANNER, "behind": h.BEHIND_BANNER}
REASONS = {"stale": h.STALE_REASON, "unreadable": h.STALE_REASON, "behind": h.BEHIND_REASON}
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
    path = folder / "daily.html"
    path.write_bytes(page.encode("utf-8"))
    with open_page(path, clock=clock) as live:
        yield live


def seen(page):
    """(state, headline, banner, reasons) as the page shows them."""
    (head,), (banner,) = page.query("h1"), page.query("#banner")
    return head.attrs["data-state"], head.text, banner.text, [one.text for one in page.query("#reasons > li")]


def show_again(page):
    """Hide and show: the page checks itself at this very instant, and no timer runs."""
    page.set_visible(False)
    page.set_visible(True)


def stale(minutes, time="2026-01-20 07:45 (UTC+01:00)"):
    return h.STALE_BANNER.format(time=time, minutes=minutes)


def table(value, doubt=None, minutes=None):
    """What the page of this value shows, by the two tables of docs/daily-screen.md."""
    state, headline, reasons = value["state"], value["headline"], value["reasons"]
    if doubt is None:
        return (*(CONFIRMED[:2] if state == "unchecked" else (state, headline)), "", reasons)
    reason = REASONS[doubt]
    if state in ("unchecked", "cannot-confirm"):
        state, headline = "cannot-confirm", view.HEADLINES["cannot-confirm"].format(reason=reason)
    elif state == "fires":
        state, headline = "fires-unconfirmed", view.HEADLINES["fires-unconfirmed"].format(fires=headline)
    return state, headline, stale(minutes) if doubt == "stale" else BANNERS[doubt], [reason, *reasons]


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
    (timedelta(0), None), (30 * MINUTE, None), (30 * MINUTE + timedelta(seconds=1), "stale"), (-4 * MINUTE, None),
    (-5 * MINUTE, None), (-5 * MINUTE - timedelta(seconds=1), "behind"), (-6 * MINUTE, "behind")])
def test_age_limits(node, tmp_path, age, doubt):
    """Both limits are strict, and the minutes are rounded down: 30 at 30:01."""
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
        assert seen(page) == ("cannot-confirm", "cannot confirm: page is stale", stale(180), ["page is stale"])


def test_stale_when_shown_again(node, tmp_path):
    with opened(tmp_path, draw(), h.BUILT) as page:
        page.set_visible(False)
        page.advance(31 * 60)
        assert seen(page) == CONFIRMED  # a hidden page runs no timer
        page.set_visible(True)
        assert seen(page) == ("cannot-confirm", "cannot confirm: page is stale", stale(31), ["page is stale"])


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
        "", "0", "0000", "1441", "x", "-15", "1.5", "15 "))])
def test_unreadable_times(node, tmp_path, old, new):
    """Each counts as stale, at an instant when the page as built is fresh."""
    with opened(tmp_path, swap(draw(), old, new), h.BUILT) as page:
        assert seen(page) == table(h.value(), "unreadable")
        page.advance(60)
        assert seen(page) == table(h.value(), "unreadable")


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
            (saved, CONFIRMED, ("cannot-confirm", "cannot confirm: page is stale", stale(31), ["page is stale"])),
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
