"""The daily page's script (#330, #296): gantry/static/daily.js, run through the page-script harness.

docs/daily-screen.md, "The page checks its age", states the checks and the words.
"""

import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import helpers_daily as h
import helpers_lanes as hl
import pytest
from helpers_daily import CONFIRMED, seen, show_again
from page_safety import HOSTILE
from page_script.harness import Planted, Request, open_page
from test_daily_page import COMFORT, THREE, ClocksGoBack, asks, do_inputs, fallback, many
from test_do_list import IN_PART, NEEDS_ONE, NEEDS_TWO, NOTHING, SILENT, START_ONE, START_TWO, inputs
from test_worksite_page import find, tree, write

from gantry import config, do_list, render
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
  for (const el of document.querySelectorAll("#banner, h1, #reasons, #do-state")) {
    watch.observe(el, { attributes: true, characterData: true, childList: true, subtree: true });
  }
})();
"""


def changed(live):
    return live.query("body")[0].attrs.get("data-changed", "").split()


def test_order_and_quiet_checks(node, tmp_path):
    """The first check runs before any timer is set, and a check that finds nothing new writes nothing:
    the banner is an alert, so a rewrite would be read aloud every minute."""
    page = before_the_script(draw(), WATCH)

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


# --- the Do list (#296) -----------------------------------------------------------------------

LISTS = {  # {the state the list has once it is checked: (lane inputs, fires)}
    "needs": (NEEDS_TWO, ()), "needs-unconfirmed": (IN_PART, ()), "cannot-confirm": (SILENT, ()),
    "fires-only": (START_ONE, THREE), "can-start": (START_TWO, ()), "none": (NOTHING, ())}
SAYS_NOT_CURRENT = "cannot confirm: gannet's snapshot is no longer current"
NOT_COMPLETE = "; cannot confirm the list is complete"


def do_page(given=NOTHING, fires=(), **parts):
    return view.render_daily(h.value_with_do(do_inputs(given), fires, **parts))


def listed(page):
    """(state, text) of the Do list on an open page."""
    (one,) = page.query("#do-state")
    return one.attrs["data-state"], one.text


def comforts(page):
    return [one for one in COMFORT if one in page.query("main")[0].text]


@pytest.mark.verifies("gantry:FR-42")
@pytest.mark.parametrize("limit", (600, 86400))
@pytest.mark.parametrize("state", LISTS)
def test_do_state_table(node, tmp_path, state, limit):
    """Each state in every doubt and back: each check starts from what the build wrote (I2), and no comforting text
    outlives a doubt (I3). With the long limit the page's age alone is in doubt."""
    given, fires = LISTS[state]
    value = h.value_with_do(do_inputs(given), fires, limit=limit)
    built, checked = value["do"], value["do"]["checked"]
    assert (checked or built)["state"] == state
    clear = (state, (checked or built)["text"])

    def want(late, reason):
        if state == "needs" and (late or reason):
            return "needs-unconfirmed", built["text"] + NOT_COMPLETE
        if checked is None or not (late or reason):
            return clear
        return "cannot-confirm", f"cannot confirm: {reason}" if reason else SAYS_NOT_CURRENT

    with opened(tmp_path, view.render_daily(value), hl.NOW) as page:
        assert listed(page) == clear
        for minutes, reason in ((15, None), (31, h.STALE_REASON), (0, None), (-20, h.BEHIND_REASON), (15, None),
                                (0, None), (31, h.STALE_REASON), (15, None), (5, None)):
            late = limit == 600 and minutes not in (0, 5)
            page.set_clock(hl.NOW + minutes * MINUTE)
            page.advance(1)
            assert listed(page) == want(late, reason), minutes
            if late or reason:
                assert not set(comforts(page)) - ({"nothing on fire"} if reason is None else set())


def test_every_do_state_has_a_row():
    assert {*LISTS, "unchecked"} == set(do_list.DO_STATES)


@pytest.mark.verifies("gantry:FR-42")
@pytest.mark.parametrize("age, current", [(120, True), (121, False), (-120, True), (-121, False)])
def test_snapshot_age_limits(node, tmp_path, age, current):
    """At the limit a snapshot is current, by a device's clock that is ahead or behind."""
    with opened(tmp_path, do_page(), hl.TAKEN + timedelta(seconds=age)) as page:
        assert listed(page) == (("none", "nothing needs you") if current else ("cannot-confirm", SAYS_NOT_CURRENT))


@pytest.mark.verifies("gantry:FR-42")
def test_left_open_until_a_snapshot_is_old(node, tmp_path):
    """AC6, to the second; the fires are as sure as before."""
    with opened(tmp_path, do_page(), hl.TAKEN) as page:
        assert listed(page) == ("none", "nothing needs you")
        page.advance(120)
        assert listed(page) == ("none", "nothing needs you")
        page.advance(1)
        assert listed(page) == ("cannot-confirm", SAYS_NOT_CURRENT)
        assert seen(page) == CONFIRMED


@pytest.mark.verifies("gantry:FR-42")
@pytest.mark.parametrize("given, text", [(START_ONE, "nothing to decide; 1 lane can start"),
                                         (START_TWO, "nothing to decide; 2 lanes can start")])
def test_can_start_follows_the_check(node, tmp_path, given, text):
    built = do_page(given)
    page = tree(built)
    (i,) = [n for n, el in enumerate(page.elements) if el["attrs"].get("id") == "do-state"]
    assert page.elements[i]["attrs"]["data-state"] == "unchecked"
    unchecked = "cannot confirm: this page has not checked its age</p>"
    saved = swap(swap(built, '<p id="do-state" data-state="unchecked"', '<p id="do-state" data-state="can-start"'),
                 unchecked, f"{text}</p>")
    for one in (built, saved):
        with opened(tmp_path, one, hl.NOW) as page:
            for minutes, state, said in (
                    (0, "can-start", text), (10, "cannot-confirm", SAYS_NOT_CURRENT),
                    (31, "cannot-confirm", "cannot confirm: page is stale"),
                    (-6, "cannot-confirm", "cannot confirm: device clock is behind"), (0, "can-start", text)):
                page.set_clock(hl.NOW + minutes * MINUTE)
                show_again(page)
                assert listed(page) == (state, said)
                assert (text in page.query("main")[0].text) == (state == "can-start")


@pytest.mark.verifies("gantry:FR-42")
def test_at_build_headline(node, tmp_path):
    """A snapshot that is no longer current leaves the headline; the page's own age does not."""
    text = "nothing on fire at the last build; 1 thing needs you"
    built = do_page(NEEDS_ONE)
    head = "cannot confirm: this page has not checked its age</h1>"
    saved = swap(swap(built, '<h1 data-state="unchecked"', '<h1 data-state="none-at-build"'), head, f"{text}</h1>")
    for one in (built, saved):
        with opened(tmp_path, one, hl.NOW) as page:
            for minutes, want in ((0, ("none-at-build", text, "", [])), (10, ("none-at-build", text, "", [])),
                                  (31, ("cannot-confirm", "cannot confirm: page is stale",
                                        stale(31, "2026-01-20 13:00 (UTC+01:00)"), ["page is stale"])),
                                  (0, ("none-at-build", text, "", []))):
                page.set_clock(hl.NOW + minutes * MINUTE)
                show_again(page)
                assert seen(page) == want


OLDEST, LIMIT = ' data-oldest="2026-01-20T11:59:00Z"', ' data-limit-seconds="120"'
LATE = ' data-late-text="cannot confirm: gannet&#x27;s snapshot is no longer current"'
DO_PAIR = (' data-checked-state="none"', ' data-checked-text="nothing needs you"')
HEAD_TEXT = ' data-checked-text="nothing on fire"'
DAMAGED = ("cannot-confirm", f"cannot confirm: {h.DAMAGED_REASON}")


@pytest.mark.verifies("gantry:FR-42")
@pytest.mark.parametrize("old, new, want", [
    (OLDEST, "", ("cannot-confirm", SAYS_NOT_CURRENT)),
    *((OLDEST, f' data-oldest="{one}"', ("cannot-confirm", SAYS_NOT_CURRENT)) for one in (
        "", "soon", "2026-02-30T11:59:00Z", "2026-01-20T11:59")),
    *((LIMIT, new, ("cannot-confirm", SAYS_NOT_CURRENT)) for new in (
        "", *(f' data-limit-seconds="{one}"' for one in ("", "0", "-5", "1.5", "x", "120 ")))),
    (LATE, "", DAMAGED), (LATE, ' data-late-text=""', DAMAGED), (DO_PAIR[1], "", DAMAGED),
    (DO_PAIR[1], ' data-checked-text=""', DAMAGED)])
def test_unreadable_do_attributes_are_a_doubt(node, tmp_path, old, new, want):
    """Each missing or damaged, on a page that is fresh; the headline does not use them."""
    with opened(tmp_path, swap(do_page(), old, new), hl.NOW) as page:
        for _ in range(2):
            assert listed(page) == want and seen(page) == CONFIRMED
            page.advance(1)


@pytest.mark.verifies("gantry:FR-42")
@pytest.mark.parametrize("state", ("", *(f' data-checked-state="{one}"' for one in ("", "needs", "odd"))))
def test_a_damaged_checked_state_is_a_doubt(node, tmp_path, state):
    built = do_page()
    head, do = (f'{start} data-state="unchecked"{DO_PAIR[0]}' for start in ("<h1", '<p id="do-state"'))
    with opened(tmp_path, swap(built, do, do.replace(DO_PAIR[0], state)), hl.NOW) as page:
        assert listed(page) == DAMAGED and seen(page) == CONFIRMED
    headline_in_doubt(tmp_path, swap(built, head, head.replace(DO_PAIR[0], state)))


def headline_in_doubt(tmp_path, page):
    with opened(tmp_path, page, hl.NOW) as live:
        assert seen(live) == (*DAMAGED, "", [h.DAMAGED_REASON])
        assert listed(live) == ("none", "nothing needs you")
        live.advance(31 * 60)
        assert seen(live)[:2] == ("cannot-confirm", "cannot confirm: page is stale")


@pytest.mark.verifies("gantry:FR-42")
def test_a_headline_with_no_checked_text_is_a_doubt(node, tmp_path):
    headline_in_doubt(tmp_path, swap(do_page(), HEAD_TEXT, ""))
    with opened(tmp_path, draw(), h.BUILT) as page:  # the control: with no Do list there is no pair to read
        assert "data-checked-state" not in page.query("h1")[0].attrs and seen(page) == CONFIRMED


def test_a_do_state_that_is_not_known_stays(node, tmp_path):
    page = swap(do_page(), '<p id="do-state" data-state="unchecked"', '<p id="do-state" data-state="odd"')
    with opened(tmp_path, page, hl.NOW) as live:
        for minutes in (0, 10, 31):
            live.set_clock(hl.NOW + minutes * MINUTE)
            show_again(live)
            assert listed(live) == ("odd", "cannot confirm: this page has not checked its age")


def parts_of(page):
    return {one.attrs["id"]: "open" in one.attrs for one in page.query("details[id]")}


@pytest.mark.verifies("gantry:FR-42")
def test_an_open_list_stays_open_over_the_reload(node, tmp_path):
    def build(minutes):
        at, working = hl.NOW + minutes * MINUTE, [hl.record(7), hl.session("working", 7)]
        return view.render_daily(h.value_with_do(
            inputs(hl.lane(6, 7), hl.read("gannet", hl.record(6, stuck=hl.QUESTION), *working)),
            built=at, record=h.update("fresh", last_ok_at=at.isoformat())))

    more = "more-item-harbor%3AIssue-6"
    with opened(tmp_path, build(0), hl.NOW) as page:
        page.set_status(200)
        assert parts_of(page) == {more: False, "running": False}
        page.click(("summary", [one.attrs["id"] for one in page.query("details[id]")].index("running")))
        write(tmp_path, build(15), name="daily.html")
        page.advance(15 * 60)
        assert page.reloads() == 1 and parts_of(page) == {more: False, "running": True}
        page.click(("summary", 0))
        page.click(("summary", 1))
        page.advance(15 * 60)
        assert page.reloads() == 2 and parts_of(page) == {more: True, "running": False}


@pytest.mark.parametrize("state", (
    "null", "7", '"open"', "{}", '{"open": "running"}', '{"open": [1, null, "no-such"]}'))
def test_a_strange_history_state_is_ignored(node, tmp_path, state):
    page = view.render_daily(h.value_with_do(do_inputs(asks())))
    with opened(tmp_path, before_the_script(page, f'history.replaceState({state}, "");'), hl.NOW) as live:
        assert set(parts_of(live).values()) == {False} and listed(live)[0] == "needs"


KEPT = "document.body.dataset.kept = JSON.stringify(history.state);"


def test_a_page_with_no_part_to_open_leaves_the_history(node, tmp_path):
    for page, kept in ((draw(), "null"), (do_page(), "null"), (do_page(asks()), '{"open":[]}')):
        with opened(tmp_path, before_the_script(page, KEPT), hl.NOW if "do-state" in page else h.BUILT) as live:
            live.set_status(200)
            assert live.query("body")[0].attrs["data-kept"] == "null"
            live.advance(15 * 60)
            assert live.reloads() == 1 and live.query("body")[0].attrs["data-kept"] == kept


def test_the_reload_itself_keeps_what_is_open(node, tmp_path):
    """A part that was opened just before: its event has not come yet."""
    stub = 'addEventListener("toggle", (event) => event.stopImmediatePropagation(), true);'
    with opened(tmp_path, before_the_script(do_page(asks()), stub), hl.NOW) as live:
        live.set_status(200)
        live.click(("summary", 0))
        live.advance(15 * 60)
        assert live.reloads() == 1 and set(parts_of(live).values()) == {True}


def test_quiet_checks_of_a_do_list(node, tmp_path):
    """The check of each second writes only when something changes."""
    with opened(tmp_path, before_the_script(do_page(), WATCH), hl.NOW) as live:
        assert live.query("body")[0].attrs["data-first-timer"] == "none"
        before = changed(live)
        assert before != []
        live.advance(60)
        assert changed(live) == before
        live.advance(1)
        after = changed(live)
        assert set(after[len(before):]) == {"P:null"}
        live.advance(10 * 60)
        assert changed(live) == after


@pytest.mark.verifies("gantry:FR-42")
@pytest.mark.parametrize("fires", (0, 7))
def test_a_stale_page_says_nothing_comforting(node, tmp_path, fires):
    for given in (NOTHING, START_ONE, NEEDS_ONE):
        with opened(tmp_path, do_page(given, many(fires), limit=86400), hl.NOW + 31 * MINUTE) as page:
            assert comforts(page) == []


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
