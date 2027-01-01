"""The daily page (#34): gantry/views/daily.py, drawn from a build's fires, update record and newer sites.

docs/daily-screen.md, "The page", states the states and the words.
"""

import json
import os
import re
import shutil
from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path

import helpers_daily as h
import helpers_lanes as hl
import helpers_portfolio as hp
import pytest
from helpers_config import DOCUMENT_TIME_NS, demo_build, home_of, home_stamp, run_main, sample_build, write_site_tree
from helpers_docs import section
from page_safety import CONNECT_CSP_CONTENT, CSP_CONTENT, HOSTILE, assert_no_external_resources, assert_page_safe
from page_script.harness import Planted, open_page
from sample_roles import UNREADABLE as UNREADABLE_SITE
from sample_roles import UNREADABLE_REASON
from test_build import raise_on, spy_on, view_links
from test_do_list import ANSWER_EAST, ANSWER_WEST, NEEDS_ONE, NEXT, NOTHING, START_ONE, commands, inputs, items
from test_index_page import data_strings
from test_leaf_pane import blocks, decls, rule
from test_leafbox import page_style
from test_samples import ROOT
from test_week_page import children
from test_worksite_page import by_id, find, text_of, tree
from test_worksite_print import strip_comments

from gantry import (
    build,
    cli,
    devagent_commands,
    devagent_records,
    do_list,
    fires,
    lane_states,
    live_snapshot,
    machine_health,
    phases,
    refresh,
    stamp,
    warmup,
)
from gantry.config import load_config
from gantry.links import item_anchor, leaf_href
from gantry.machine_health import AWAY, DOWN, UP
from gantry.views import daily as view
from gantry.views import nav, worksite

UNREAD_RECORD = "the data-root update record could not be read"
NO_RECORD = "no data-root update recorded"
FAILED_AT = "2026-01-20 06:44 (UTC+01:00)"

# --- the states -------------------------------------------------------------------------------

# One row for each thing that stops confirmation: (what is not clear, the reason).
UPDATE_ROWS = {
    "no refresh dir": (None, NO_RECORD),
    "missing": ("missing", NO_RECORD),
    "unreadable": ("unreadable", UNREAD_RECORD),
    "unknown version": ("unknown-version", UNREAD_RECORD),
    "failed": ("failed", f"the data-root update failed at step 2 (git): exit 128; data last updated {FAILED_AT}"),
    "failed, never updated": ("failed-never",
                              "the data-root update failed at step 1 (git): timed out; data last updated never"),
    "old": ("old", "the last data-root update is older than two refresh intervals; "
                   "data last updated 2026-01-20 06:00 (UTC+01:00)"),
    "no last_ok_at": ("no-last-ok", "the data-root update record does not say when data was last updated"),
    "after the build": ("after-the-build", "the data-root update record is dated after this build"),
}
SOURCE_ROWS = {
    "list-not-configured": "fires list: not configured",
    "list-not-read": "fires list not read: fires_list: not valid UTF-8",
    "list-problems": "fires list read with problems: fires list report entries: 2",
    "p0-not-read": "quarry: P0 leaves not read: WBS.md is not valid UTF-8",
    "p0-problems": "harbor: P0 leaves read with problems: WBS.md lines not read as leaves: 1",
    "p0-no-reason": "quarry: P0 leaves not read",
    "p0-no-site": "P0 leaves not read: source failed: KeyError",
    "stuck-not-read": "quarry: STUCK markers not read: records not read",
    "stuck-no-site": "STUCK markers not read: source failed: KeyError",
    "fires-step": "fires not read: fires step failed: ValueError",
    "another-source": "harbor: tides not read: no table",
}
ROWS = {
    **{f"update {name}": ({"record": shape}, [reason]) for name, (shape, reason) in UPDATE_ROWS.items()},
    **{name: ({"sources": (*h.CLEAR, name)}, [reason]) for name, reason in SOURCE_ROWS.items()},
    "newer WBS.md": ({"newer": ("harbor",)}, ["harbor: WBS.md is newer than devagent's data"]),
    "no source at all": ({"sources": ()}, ["fires not read"]),
    "a status not known": ({"sources": (*h.CLEAR, ("stuck", "harbor", "half_read", "a reason"))},
                           ["harbor: STUCK markers: half_read: a reason"]),
}
THREE = ("listed", "p0", "stuck")


@pytest.mark.verifies("gantry:FR-10")
@pytest.mark.parametrize("parts, reasons", [({}, []), *ROWS.values()], ids=["clear", *ROWS])
def test_headline_states(parts, reasons):
    three, one, none = (h.value(fires, **parts) for fires in (THREE, THREE[:1], ()))
    assert three["reasons"] == one["reasons"] == none["reasons"] == reasons
    got = [(v["state"], v["headline"]) for v in (three, one, none)]
    if reasons:
        assert got == [("fires-unconfirmed", "3 fires; cannot confirm the list is complete"),
                       ("fires-unconfirmed", "1 fire; cannot confirm the list is complete"),
                       ("cannot-confirm", f"cannot confirm: {reasons[0]}")]
    else:
        assert got == [("fires", "3 fires"), ("fires", "1 fire"),
                       ("unchecked", "cannot confirm: this page has not checked its age")]


def test_every_status_has_a_row():
    named = {h.source(name).status for name in (*h.CLEAR, *SOURCE_ROWS)}
    assert named == set(fires.STATUSES)
    assert {h.update(shape).status for shape, _ in UPDATE_ROWS.values() if shape} == set(refresh.READ_STATUSES)


def test_sample_mode_ignores_the_update_record():
    """In sample mode a clear build says "nothing on fire"; a source not read still stops it."""
    for record in (None, "missing", "failed", "fresh"):
        got = h.value(record=record, sample=True)
        assert (got["state"], got["headline"], got["reasons"]) == ("none", "nothing on fire", [])
        assert got["stamp"] == h.SAMPLE_STAMP
        assert [got[key] for key in ("built_at", "interval_minutes", "foot")] == [None, None, None]
    got = h.value(sources=("p0-not-read",), record=None, sample=True)
    assert (got["state"], got["reasons"]) == ("cannot-confirm", [SOURCE_ROWS["p0-not-read"]])


def test_reasons_in_order():
    """The update record, the sites with a newer WBS.md as given, then the sources in the collector's order."""
    names = ("list-problems", "p0-not-read", "p0-read", "stuck-not-read")
    got = h.value(sources=names, record="failed", newer=("quarry", "harbor"))
    assert got["reasons"] == [
        UPDATE_ROWS["failed"][1], "quarry: WBS.md is newer than devagent's data",
        "harbor: WBS.md is newer than devagent's data",
        *(SOURCE_ROWS[name] for name in names if name in SOURCE_ROWS)]
    assert got["headline"] == f"cannot confirm: {UPDATE_ROWS['failed'][1]}"


def test_update_age_boundary():
    """Fresh up to two intervals, the record's own; and up to five minutes after the build."""
    def state(age, **parts):
        at = (h.BUILT - age).isoformat()
        return h.value(record=h.update("fresh", last_ok_at=at, interval_minutes=20), **parts)["state"]

    second = timedelta(seconds=1)
    assert state(timedelta(minutes=40), interval=1) == "unchecked"
    assert state(timedelta(minutes=40) + second, interval=1000) == "cannot-confirm"
    assert state(timedelta(minutes=-5)) == "unchecked"
    assert state(timedelta(minutes=-5) - second) == "cannot-confirm"


class ClocksGoBack(tzinfo):
    """A named zone at its autumn change: UTC+02:00 until 01:00 UTC on 2026-10-25, then UTC+01:00. Not a
    ZoneInfo, which has no data on Windows."""

    def utcoffset(self, at):
        summer = at.replace(tzinfo=None, fold=0) < datetime(2026, 10, 25, 2 if at.fold else 3)
        return timedelta(hours=2 if summer else 1)

    def dst(self, at):
        return self.utcoffset(at) - timedelta(hours=1)

    def fromutc(self, at):
        summer = at.replace(tzinfo=None) < datetime(2026, 10, 25, 1)
        return (at + timedelta(hours=2 if summer else 1)).replace(fold=0 if summer else 1)


def test_update_age_when_the_clocks_go_back():
    """An age is real time: 70 minutes, though the clock shows 10. Both times are in the build's one offset."""
    updated, built = (datetime(2026, 10, 25, *at, tzinfo=timezone.utc) for at in ((0, 20), (1, 30)))
    made = h.result(record=h.update("fresh", last_ok_at=updated.isoformat()), built=built)
    got = view.daily_value(made, local=ClocksGoBack())
    assert got["stamp"] == "built 02:30, data updated 01:20 (UTC+01:00)"
    assert got["reasons"] == ["the last data-root update is older than two refresh intervals; "
                              "data last updated 2026-10-25 01:20 (UTC+01:00)"]


@pytest.mark.parametrize("parts", ({"newer": None}, {"built": None}))
def test_a_check_that_was_not_made_raises(parts):
    """Outside sample mode only: the build then writes the fallback page."""
    with pytest.raises(ValueError):
        h.value(**parts)
    assert h.value(sample=True, **parts)["state"] == "none"


def test_what_the_page_carries():
    assert h.value(record="fresh", interval=30)["interval_minutes"] == 15  # the record's
    assert h.value(record="missing", interval=30)["interval_minutes"] == 30
    got = h.value(record=None)
    assert (got["built_at"], got["foot"]) == ("2026-01-20T07:45:00+01:00", h.STAMP)
    assert got["warm_up"] == {"status": "planned", "says": None, "day": None, "tasks": [{
        "site": "harbor", "leaf": "Issue-8", "title": "Mend the net", "href": "sites/harbor.html#leaf-Issue-8",
        "estimate": "2-4 h", "place": "block 1, 2 h", "context": ["next: step 2 draft (not started)", "no plan yet"]}]}


# --- the words of a time ----------------------------------------------------------------------


@pytest.mark.parametrize("age, date_only, words", [
    (timedelta(0), True, "today"), (timedelta(hours=23), True, "today"), (timedelta(days=1), True, "1 day"),
    (timedelta(days=3, hours=5), True, "3 days"),
    (timedelta(0), False, "under a minute"), (timedelta(seconds=59), False, "under a minute"),
    (timedelta(minutes=1), False, "1 minute"), (timedelta(minutes=40, seconds=59), False, "40 minutes"),
    (timedelta(hours=1), False, "1 hour"), (timedelta(hours=5), False, "5 hours"),
    (timedelta(hours=24), False, "1 day"), (timedelta(days=3), False, "3 days"),
    (None, False, "age unknown"), (None, True, "age unknown"),
])
def test_age_words(age, date_only, words):
    assert view.age_words(age, date_only) == words


@pytest.mark.parametrize("record, words", [
    ("fresh", "built 07:45, data updated 07:44 (UTC+01:00)"),
    ("earlier-day", "built 07:45, data updated 2026-01-19 07:44 (UTC+01:00)"),
    ("failed", "built 07:45, data updated 06:44 (UTC+01:00)"),
    ("failed-never", "built 07:45, data never updated (UTC+01:00)"),
    *((name, "built 07:45, data update time unknown (UTC+01:00)")
      for name in (None, "missing", "unreadable", "unknown-version", "no-last-ok")),
])
def test_stamp_line(record, words):
    assert h.value(record=record)["stamp"] == words


# --- the page ---------------------------------------------------------------------------------


def draw(*args, **parts):
    return tree(view.render_daily(h.value(*args, **parts)))


def fallback(*args, **parts):
    return view.fallback_page(h.result(*args, **parts), local=h.ZONE)


def words(t, i):
    """An element's text, with its runs of whitespace as one space."""
    return " ".join(text_of(t, i).split())


def rows(t, ident):
    return [words(t, i) for i in find(t, "li", ["fire"], within=by_id(t, ident))]


def many(n):
    return tuple(h.fire("listed", why=[f"reason {i}"]) for i in range(1, n + 1))


@pytest.mark.verifies("gantry:FR-10")
@pytest.mark.parametrize("n", (3, 5, 6, 7))
def test_order_and_full_list(n):
    """The first screen, then everything else; the full list only above five fires."""
    t = draw(many(n), record="missing")
    (main,), (h1,) = find(t, "main"), find(t, "h1")
    assert t.elements[find(t, "body")[0] + 1]["tag"] == "nav"
    first = children(t, main)[:5 + (n > 5)]
    said = [words(t, i) for i in first]
    assert first[1] == h1
    assert said[:4] == ["", f"{n} fires; cannot confirm the list is complete", "every reason",
                        "built 07:45, data update time unknown (UTC+01:00)"]
    assert t.elements[first[4]]["attrs"]["id"] == "fires"
    shown = rows(t, "fires")
    assert [f"reason {i}" in row for i, row in enumerate(shown, 1)] == [True] * min(n, 5)
    full = [i for i, el in enumerate(t.elements) if el["attrs"].get("id") == "all-fires"]
    if n > 5:
        assert said[5] == f"and {n - 5} more"
        assert t.elements[find(t, "a", within=first[5])[0]]["attrs"]["href"] == "#all-fires"
        listed = rows(t, "all-fires")
        assert listed[:5] == shown and len(listed) == n and f"reason {n}" in listed[-1]
    else:
        assert not full and "more" not in " ".join(said)


UNKNOWN = "age unknown"
HERE = "as seen by this build machine"
UNREAD_ENTRY = "this entry could not be read"
FIRE_ROWS = {
    "listed": ["harbor", "3 days", "the pump failed", "still a fire?"],
    "listed-today": ["harbor", "today", "the gate is stuck"],
    "listed-timed": ["no site", "40 minutes", "call the yard"],
    "undated": ["no site", UNKNOWN, "a fire with no date"],
    "not-a-site": ["@habor (not a site here)", "1 day", "the crane is down"],
    "bad-entry": ["no site", UNKNOWN, "- [?] no date here", UNREAD_ENTRY],
    "p0": ["harbor", UNKNOWN, "Pump the bilge", "P0 leaf"],
    "p0-no-title": ["harbor", UNKNOWN, "a key/9", "P0 leaf"],
    "p0-no-page": ["quarry", UNKNOWN, "Drain the pit", "P0 leaf"],
    "stuck": ["harbor", "5 hours", "Mend the net", "step 9 implement: the tests fail", HERE],
    "stuck-no-created": ["harbor", UNKNOWN, "Mend the net", "step unknown: reason unknown", HERE],
    "stuck-unreadable": ["harbor", UNKNOWN, "Mend the net", fires.MARKER_UNKNOWN_WHY, UNREAD_ENTRY, HERE],
    "merged": ["harbor", "3 days", "Pump the bilge", "P0 leaf", "step 9 implement: the tests fail", HERE],
    "leaf-unknown": ["quarry", UNKNOWN, "Issue-3", f"{fires.LEAF_UNKNOWN_WHY}; step 9 implement: the tests fail", HERE],
    "leaf-unknown-dated": ["quarry", "2 days", "Issue-3",
                           f"{fires.LEAF_UNKNOWN_WHY}; step 9 implement: the tests fail", HERE],
    "parked-unknown": ["harbor", "1 minute", "Mend the net", f"{fires.PARKED_UNKNOWN_WHY}; step 2 draft: a question",
                       HERE],
}
LINKS = {"p0-no-title": "sites/harbor.html#leaf-a%20key%2F9", "p0": "sites/harbor.html#leaf-Issue-7",
         "merged": "sites/harbor.html#leaf-Issue-7",
         **dict.fromkeys(("stuck", "stuck-no-created", "stuck-unreadable", "parked-unknown"),
                         "sites/harbor.html#leaf-Issue-8")}


@pytest.mark.parametrize("shape", h.SHAPES["fires"])
def test_fire_shapes(shape):
    """Each part of a fire in its own element; a leaf links only to a page that was written."""
    t = draw((shape,))
    (row,) = find(t, "li", ["fire"])
    parts = [words(t, i) for i in find(t, None, ["part"], within=row)]
    assert parts == FIRE_ROWS[shape]
    assert t.elements[row]["attrs"]["data-kind"] == " ".join(h.SHAPES["fires"][shape]["kinds"])
    links = [t.elements[i]["attrs"]["href"] for i in find(t, "a", within=row)]
    assert links == ([LINKS[shape]] if shape in LINKS else [])


def test_below_the_fires():
    """The reasons, the sources with nothing to read, the update, both counts, and the warm-up list."""
    t = draw(("listed",), sources=("list-not-configured", "p0-absent", "stuck-not-read"), record="failed",
             parked={"harbor": ("Issue-3", "Issue-4"), "quarry": ("Issue-1",)})
    reasons = [UPDATE_ROWS["failed"][1], SOURCE_ROWS["list-not-configured"], SOURCE_ROWS["stuck-not-read"]]
    assert [words(t, i) for i in children(t, by_id(t, "reasons"))] == reasons
    assert [words(t, i) for i in children(t, by_id(t, "absent"))] == ["quarry: no WBS.md in the planning directory"]
    assert words(t, by_id(t, "update")) == f"data root last updated {FAILED_AT}"
    figures = {el["attrs"]["data-figure"]: i for i, el in enumerate(t.elements) if "data-figure" in el["attrs"]}
    assert list(figures) == ["stuck-no-open-leaf", "stuck-parked"]
    assert all(t.elements[i]["attrs"]["data-source"] for i in figures.values())
    none, parked = figures.values()
    part = "; not every marker could be counted"  # quarry's were not read
    assert words(t, none) == f"0 STUCK markers on issues with no open leaf, {HERE}{part}"
    assert words(t, find(t, "p", within=parked)[0]) == f"3 STUCK markers on parked issues, {HERE}{part}"
    assert [words(t, i) for i in find(t, "summary", within=parked)] == ["harbor: 2", "quarry: 1"]
    assert [[words(t, i) for i in find(t, "li", within=one)] for one in find(t, "details", within=parked)] == [
        ["Issue-3", "Issue-4"], ["Issue-1"]]
    order = ("reasons", "absent", "update", "warm-up")
    assert words(t, find(t, "h2", within=by_id(t, "warm-up"))[0]) == "Warm-up"
    assert [by_id(t, one) for one in order] == sorted(by_id(t, one) for one in order)
    assert by_id(t, "update") < none < parked < by_id(t, "warm-up")


def test_no_update_line_without_a_time():
    for parts in ({"record": None}, {"record": "failed-never"}, {"sample": True}):
        assert not [el for el in draw(**parts).elements if el["attrs"].get("id") == "update"]


def test_one_marker_is_one_marker():
    assert "1 STUCK marker on issues with no open leaf" in "".join(draw(no_leaf={"harbor": ("Issue-3",)}).visible)


@pytest.mark.parametrize("sources, all_counted", [
    (h.CLEAR, True), (("p0-not-read", "stuck-read"), True), (("stuck-read", "stuck-not-read"), False),
    (("stuck-problems",), False), (("stuck-no-site",), False), (("fires-step",), False), ((), False)])
def test_a_count_says_when_it_is_not_whole(sources, all_counted):
    """A zero is not shown bare when the markers were not read, were read with problems, or the fires step failed."""
    t = draw(sources=sources)
    lines = [words(t, find(t, "p", within=i)[0]) for i, el in enumerate(t.elements) if "data-figure" in el["attrs"]]
    assert len(lines) == 2
    assert [line.endswith(f"{HERE}; not every marker could be counted") for line in lines] == [not all_counted] * 2


# --- the Do list (#296) -----------------------------------------------------------------------

DO_ATTRS = ("data-checked-state", "data-checked-text", "data-late-text", "data-limit-seconds", "data-oldest")
COMFORT = ("nothing on fire", "nothing needs you", "nothing to decide", "only the fires above")


def do_inputs(given, **parts):
    lanes, machines = given
    return inputs(lanes, *machines, **parts)


def asks(issue=6, text=hl.QUESTION):
    return hl.lane(issue), [hl.read("gannet", hl.record(issue, stuck=text))]


def drawn(given, fires=(), **parts):
    return tree(view.render_daily(h.value_with_do(given, fires, **parts)))


def shown(t):
    return " ".join("".join(t.visible).split())


def attrs_of(t, ident):
    return t.elements[by_id(t, ident)]["attrs"]


def do_rows(t):
    """{the id of an item: its element}, in the page's order."""
    return {t.elements[i]["attrs"]["id"]: i for i in find(t, "li", ["item"])}


def command_texts(t, i=None):
    return [text_of(t, one) for one in find(t, None, ["command"], within=i)]


@pytest.mark.verifies("gantry:FR-42")
@pytest.mark.parametrize("n", (3, 5, 7))
def test_do_list_place(n):
    """Straight after the first five fires and the link to the rest, and before what was not confirmed."""
    t = drawn(do_inputs(asks()), many(n))
    (main,) = find(t, "main")
    there = [t.elements[i]["attrs"].get("id") for i in children(t, main)]
    at = there.index("do")
    assert there[at - 1 - (n > 5)] == "fires" and there[at + 1:at + 3] == ["reasons-head", "reasons"]
    assert n <= 5 or "more" in words(t, children(t, main)[at - 1])


@pytest.mark.verifies("gantry:FR-42")
def test_do_list_groups():
    """Each group under its heading, an empty one left out; then what runs, and what could not be confirmed."""
    t = drawn(inputs([hl.lane(6, 7), hl.lane(8, title="stone")], hl.read(
        "gannet", hl.record(6, stuck=hl.STUCK), hl.record(7), hl.session("working", 7)),
        hl.read("tern", not_read=[("sessions", "a reason")])))
    section = by_id(t, "do")
    assert [words(t, i) for i in find(t, "h3", within=section)] == ["Decide", "Start next", "Could not confirm"]
    assert list(do_rows(t)) == ["item-harbor%3AIssue-6", "item-harbor%3AIssue-8"]
    assert [words(t, i) for i in find(t, "li", within=by_id(t, "do-unconfirmed"))] == [
        "tern: sessions not read: a reason"]
    running = by_id(t, "running")
    assert "open" not in t.elements[running]["attrs"]
    assert [words(t, i) for i in children(t, running)] == ["1 running without you", "harbor:Issue-7, on gannet"]
    empty = drawn(do_inputs(NOTHING), sample=True)
    section = by_id(empty, "do")
    assert [words(empty, i) for i in children(empty, section)] == ["Do list", "nothing needs you"]


@pytest.mark.verifies("gantry:FR-42")
def test_what_an_item_shows():
    t = drawn(inputs(hl.lane(6), hl.old("gannet", hl.record(6, stuck=hl.QUESTION))))
    (row,) = do_rows(t).values()
    said = [words(t, i) for i in find(t, None, ["part"], within=row)]
    seen = hl.LONG_AGO.astimezone(h.ZONE)
    assert said[:4] == ["harbor", "Issue-6", "3 hours", "Work Issue-6"]
    assert f"on gannet, last seen {seen:%Y-%m-%d %H:%M} (UTC+01:00)" in said
    assert t.elements[row]["attrs"] == {"class": "item", "id": "item-harbor%3AIssue-6", "data-kind": "question"}
    (link,) = find(t, "a", within=row)
    assert t.elements[link]["attrs"]["href"] == "sites/harbor.html#leaf-Issue-6"
    (more,) = find(t, "details", within=row)
    assert t.elements[more]["attrs"] == {"id": "more-item-harbor%3AIssue-6"}
    assert words(t, find(t, "summary", within=more)[0]) == "Evidence"


def test_times_of_a_sample_page_are_in_utc():
    given = inputs(hl.lane(6), hl.old("gannet", hl.record(6, stuck=hl.STUCK)))
    page = view.render_daily(h.value_with_do(given, sample=True))
    assert "(UTC+00:00)" in page and " UTC" not in page and "(UTC+01:00)" not in page


@pytest.mark.verifies("gantry:FR-42")
def test_a_machine_is_an_item():
    t = drawn(inputs([hl.lane(6, machine="tern")], hl.missing("tern"), health=[hl.health("tern", DOWN)]))
    ((ident, row),) = do_rows(t).items()
    said = [words(t, i) for i in find(t, None, ["part"], within=row)]
    assert ident == "item-tern" and said[:2] == ["tern", "age unknown"] and "the machine is down" in said
    assert not any(one.startswith("on ") or "machine not known" in one for one in said)


def test_an_item_of_the_planning_copy_alone_has_no_machine():
    t = drawn(inputs(hl.lane(6), hl.missing("gannet"), planning=[hl.record(6, stuck=hl.STUCK)]))
    (row,) = do_rows(t).values()
    assert "machine not known: only the planning copy shows it" in words(t, row)


@pytest.mark.verifies("gantry:FR-42")
@pytest.mark.parametrize("before", (0, 6))
def test_a_fire_that_is_a_question_has_one_row_and_one_item(before):
    """AC3: the fire's row links to the one item, which holds every option and its command."""
    fire = h.fire("stuck", issue="Issue-6", leaf_key="Issue-6")
    t = drawn(do_inputs(asks()), (*many(before), fire))
    lists = ["fires", "all-fires"] if before else ["fires"]
    linked = []
    for ident in lists:
        within = by_id(t, ident)
        linked.append([t.elements[i]["attrs"]["href"] for i in find(t, "a", within=within)
                       if words(t, i) == "what to do"])
    target = item_anchor("harbor:Issue-6")
    assert linked == ([[], [f"#{target}"]] if before else [[f"#{target}"]])
    assert [el["attrs"].get("id") for el in t.elements].count(target) == 1
    (row,) = do_rows(t).values()
    assert command_texts(t, row) == [ANSWER_EAST, ANSWER_WEST]
    options = [words(t, i) for i in find(t, "li", ["option"], within=row)]
    assert len(options) == 2 and options[0].startswith("east") and options[1].startswith("west")
    assert words(t, row).count("in a session of this project") == 1
    t = drawn(do_inputs(asks(text=hl.QUESTION.replace("- `west`", "- west"))))
    (row,) = do_rows(t).values()
    assert "not every option could be read" in words(t, row) and command_texts(t, row) == []
    assert "in a session of this project" not in words(t, row)
    assert sum("(recommended)" in one for one in options) == 1


def test_a_fire_with_no_item_has_no_link():
    odd = h.fire("leaf-unknown", issue="Issue-9\udcff")
    for fire in (h.fire("stuck"), h.fire("listed"), h.fire("listed-timed"), odd):
        assert "what to do" not in shown(drawn(do_inputs(asks()), (fire,)))


@pytest.mark.verifies("gantry:FR-42")
def test_no_do_list_without_a_lane_plan():
    """I5: with no lane plan or no machine the page is as it was (#34)."""
    for parts in ({}, {"sample": True}, {"record": "missing"}):
        value = h.value(("stuck",), **parts)
        page = view.render_daily(value)
        assert not {"do", "checked"} & value.keys() and "anchor" not in value["fires"][0]
        ids = {el["attrs"].get("id", "") for el in tree(page).elements}
        assert not ids & {"do", "do-state", "running", "do-unconfirmed"}
        assert not any(ident.startswith(("item-", "more-")) for ident in ids)
        assert not [name for el in tree(page).elements for name in el["attrs"] if name in DO_ATTRS]


PAIRS = {
    "none": (NOTHING, (), ("none", "nothing on fire"), ("none", "nothing needs you")),
    "can-start": (START_ONE, (), ("none", "nothing on fire"), ("can-start", "nothing to decide; 1 lane can start")),
    "fires-only": (NOTHING, ("listed",), None, ("fires-only", "only the fires above")),
    "none-at-build": (NEEDS_ONE, (), ("none-at-build", "nothing on fire at the last build; 1 thing needs you"), None),
}


@pytest.mark.verifies("gantry:FR-42")
@pytest.mark.parametrize("given, fires, head, do", PAIRS.values(), ids=PAIRS)
def test_a_built_page_shows_no_comforting_text(given, fires, head, do):
    """Outside sample mode the build says that the page has not checked its age; the words wait in attributes."""
    t = drawn(do_inputs(given), fires)
    assert not [one for one in COMFORT if one in shown(t)]
    (h1,) = find(t, "h1")
    for got, pair in ((t.elements[h1]["attrs"], head), (attrs_of(t, "do-state"), do)):
        if pair is None:
            assert got["data-state"] != "unchecked" and not {"data-checked-state", "data-checked-text"} & got.keys()
        else:
            assert (got["data-state"], got["data-checked-state"], got["data-checked-text"]) == ("unchecked", *pair)
    state = attrs_of(t, "do-state")
    assert (state["data-oldest"], state["data-limit-seconds"], state["data-late-text"]) == (
        "2026-01-20T11:59:00Z", "120", "cannot confirm: gannet's snapshot is no longer current")


def test_a_state_that_no_check_changes_carries_nothing():
    for given in (inputs(hl.lane(6), hl.missing("gannet")), None):
        t = drawn(given)
        assert attrs_of(t, "do-state") == {"id": "do-state", "data-state": "cannot-confirm"}


@pytest.mark.verifies("gantry:FR-42")
@pytest.mark.parametrize("given, fires, head, do", PAIRS.values(), ids=PAIRS)
def test_sample_page_writes_its_final_state(given, fires, head, do):
    value = h.value_with_do(do_inputs(given), fires, sample=True)
    t = tree(view.render_daily(value))
    (h1,) = find(t, "h1")
    assert (t.elements[h1]["attrs"]["data-state"], words(t, h1)) == (head or ("fires", "1 fire"))
    assert (value["state"], value["headline"]) == (head or ("fires", "1 fire"))
    said = attrs_of(t, "do-state")["data-state"], words(t, by_id(t, "do-state"))
    assert said == (do or ("needs", "1 thing needs you"))
    assert not [name for el in t.elements for name in el["attrs"] if name in DO_ATTRS]


def test_the_headline_never_hides_a_doubt():
    """What #34 could not confirm stays the headline, whatever the Do list holds."""
    value = h.value_with_do(do_inputs(asks()), record="missing")
    assert (value["state"], value["headline"]) == ("cannot-confirm", f"cannot confirm: {NO_RECORD}")
    assert "checked" not in value and value["do"]["state"] == "needs-unconfirmed"


def command_forms():
    """A pattern for each form of a command, with its parts' own patterns in it."""
    forms = []
    for form in devagent_commands.FORMS.values():
        made = re.escape(form.template)
        for field, part in form.parts.items():
            made = made.replace(re.escape(f"{{{field}}}"), f"(?:{part.pattern.pattern})")
        forms.append(re.compile(made))
    return forms


def hostile_do(text):
    """Lane inputs with `text` in every place that a snapshot, a STUCK file or a session can put it."""
    one = text.replace("\n", " ")
    question = hl.QUESTION.replace("`east` (recommended) The", f"`east` (recommended) [berth: {one}] {one} the")
    for planted in ("two berths fit", "Which berth?", "Two fit.", "The tide table."):
        question = question.replace(planted, f"{planted} {one}")
    broken = hl.QUESTION.replace("Issue-6", "Issue-7") + f"\n## Options\n\n- {one}\n{text}\n"
    stuck = hl.stuck_text().replace("Reason:", f"Reason:      {one}", 1) + f"\n{text}\n"
    return inputs(
        [hl.lane(6, 7, 8, title=text), hl.lane(9, 10, title=text), hl.lane(text, title="stone"),
         hl.lane(12, machine="tern", title=text), hl.lane(13, title=text)],
        hl.read("gannet", hl.record(6, stuck=question), hl.record(7, stuck=broken), hl.record(8, stuck=stuck),
                hl.record(9), hl.session("needs_operator", 9, name=text, waiting_for=text, last_said=text),
                hl.record(10), hl.session("idle", 10, name=text, last_said=text),
                hl.record(13), hl.session("idle", 13, name=text, last_said=text, stopped_before=hl.BREAK),
                hl.record(text, stuck=hl.STUCK), hl.session("unknown", name=text), not_read=[("sessions", text)]),
        hl.missing("tern", text), hl.missing("plover", text),
        health=[hl.health("gannet", UP), hl.health("tern", DOWN), hl.health("plover", AWAY)])


@pytest.mark.verifies("gantry:FR-42")
@pytest.mark.parametrize("text", HOSTILE)
def test_commands_hold_no_source_text(text):
    """I1: each command on the page is one that Gantry built, in one of its forms."""
    value = h.value_with_do(hostile_do(text))
    t = tree(view.render_daily(value))
    built = [one for item in items(value["do"]) for one in commands(item)]
    assert command_texts(t) == built and {ANSWER_EAST, ANSWER_WEST, NEXT} <= set(built)
    forms = command_forms()
    assert all(any(form.fullmatch(one) for form in forms) for one in built)
    assert not [one for one in built if "gantrypwn" in one]


@pytest.mark.verifies("gantry:QA-5", "gantry:FR-42")
@pytest.mark.parametrize("text", HOSTILE)
def test_hostile_do_list_is_safe(text):
    value = h.value_with_do(hostile_do(text))
    page = view.render_daily(value)
    planted = [one for one in data_strings(value["do"]) if "gantrypwn" in one]
    assert assert_page_safe(page, planted) == value
    assert_no_external_resources(page, page_name=view.PAGE)
    kinds = {item["kind"] for item in items(value["do"])}
    assert kinds >= {"question", "stuck", "asked", "stopped", "phase_break", "down"}
    assert len(do_rows(tree(page))) == len(items(value["do"]))


# --- the warm-up list (#33) -------------------------------------------------------------------

LABEL = "context as seen by this build machine"
TWO_TASKS = (
    h.warm_item(context=("stuck at step 9 implement: the tests fail", "next task: Mend it"), continues="Wednesday"),
    h.warm_item(site="quarry", leaf_key="1.5", issue=None, title="Drain the pit", estimate_text="unestimated (3 pr)",
                blocks=(), context=("no issue id, so no devagent records",)))


def drawn_warm_up(warm, **parts):
    """(the section's own attributes, the text of each of its children, its tasks) on the page."""
    t = draw(warm=warm, **parts)
    section = by_id(t, "warm-up")
    tasks = [(t.elements[i]["attrs"]["data-site"], t.elements[i]["attrs"]["data-leaf"],
              [words(t, part) for part in find(t, None, ["part"], within=i)],
              [t.elements[a]["attrs"]["href"] for a in find(t, "a", within=i)]) for i in find(t, "li", within=section)]
    assert "no week plan yet" not in "".join(t.visible)
    return t.elements[section]["attrs"], [words(t, i) for i in children(t, section)], tasks


@pytest.mark.verifies("gantry:FR-11")
def test_warm_up_section():
    """Each task in plan order, each part in its own element, under the build-machine label."""
    attrs, said, tasks = drawn_warm_up(h.warm_up(*TWO_TASKS), pages=("harbor", "quarry"))
    assert attrs == {"id": "warm-up", "data-status": "planned"}
    assert said[:2] == ["Warm-up", LABEL] and len(said) == 3
    assert tasks == [
        ("harbor", "Issue-8", ["harbor", "2-4 h", "Mend the net", "block 1, 2 h; continues Wednesday",
                               "stuck at step 9 implement: the tests fail", "next task: Mend it"],
         ["sites/harbor.html#leaf-Issue-8"]),
        ("quarry", "1.5", ["quarry", "unestimated (3 pr)", "Drain the pit", "runs in a lane; no block needed",
                           "no issue id, so no devagent records"], ["sites/quarry.html#leaf-1.5"]),
    ]


@pytest.mark.verifies("gantry:FR-11")
def test_warm_up_states():
    later = h.warm_up(*TWO_TASKS, day=date(2026, 1, 22), status="nothing_today")
    attrs, said, tasks = drawn_warm_up(later)
    assert attrs["data-status"] == "nothing_today"
    assert said[:4] == ["Warm-up", "nothing planned for today", "Thursday 2026-01-22", LABEL]
    assert [task[:2] for task in tasks] == [("harbor", "Issue-8"), ("quarry", "1.5")]
    for status, reason, text in (
            ("nothing_planned", None, "nothing planned in the next 10 working days"),
            ("no_plan", "no portfolio_file is configured", "no week plan: no portfolio_file is configured"),
            ("failed", "warm-up step failed: KeyError",
             "the warm-up list could not be made: warm-up step failed: KeyError")):
        attrs, said, tasks = drawn_warm_up(h.warm_up(day=None, status=status, reason=reason))
        assert (attrs["data-status"], said, tasks) == (status, ["Warm-up", text], [])


def test_warm_up_link_needs_its_page():
    _, _, tasks = drawn_warm_up(h.warm_up(*TWO_TASKS), pages=("harbor",))
    assert [hrefs for *_, hrefs in tasks] == [["sites/harbor.html#leaf-Issue-8"], []]
    assert "Drain the pit" in tasks[1][2]


def test_no_warm_up_raises():
    """A list that was not collected is never shown as an empty one: the build then writes the fallback page."""
    with pytest.raises(ValueError, match="warm-up"):
        h.value(warm=None)


def test_a_failed_page_loses_its_links(tmp_path):
    """The page drawn again after harbor's could not be written keeps harbor's tasks and drops their links."""
    before = sample_build(tmp_path)
    out = Path(before.config.output_dir)
    (out / "sites" / "harbor.html").mkdir(parents=True)
    after, _, _ = build.write_all(before)
    assert after.warm_up is before.warm_up and after.daily_error is None
    page, data = daily_in(out)
    tasks = data["warm_up"]["tasks"]
    assert [(task["site"], task["leaf"]) for task in tasks] == [
        (item.site, item.leaf_key) for item in before.warm_up.items]
    assert {task["site"]: task["href"] is not None for task in tasks} == {
        "orchard": True, "harbor": False, "quarry": True}
    assert 'href="sites/harbor.html' not in page


@pytest.mark.parametrize("call", (1, 2))
def test_a_failed_draw_has_no_warm_up(tmp_path, monkeypatch, call):
    """The fallback page has no warm-up section, and the list the build made is as it was."""
    made = spy_on(monkeypatch, build, "warm_up")
    before = sample_build(tmp_path)
    out = Path(before.config.output_dir)
    (out / "sites" / "harbor.html").mkdir(parents=True)
    raise_on(monkeypatch, call)
    after, _, _ = build.write_all(before)
    assert after.warm_up is before.warm_up and len(made) == 1
    page, data = daily_in(out)
    assert data == {"fallback": True} and view.FALLBACK in page and "warm-up" not in "".join(
        el["attrs"].get("id", "") for el in tree(page).elements)


# --- the sheet --------------------------------------------------------------------------------

TEMPLATE = ROOT / "gantry" / "templates" / "daily.html"
DATA_BLOCK = {"type": "application/json", "id": "gantry-data"}


def sheet():
    """The page's own rules, with no comment, those inside a media query too."""
    css = strip_comments(page_style(TEMPLATE.read_text(encoding="utf-8")))
    top = blocks(re.sub(r"\{\{[A-Z_]+\}\}", "", css))
    return [one for prelude, body in top for one in (blocks(body) if prelude.startswith("@") else [(prelude, body)])]


def test_page_css():
    """AC6: 16 px text, 44 px targets, nothing wider than 320 px, long words wrapped."""
    rules = sheet()
    assert "16px" in rule(rules, "body")["font"] and rule(rules, "body")["overflow-wrap"] == "anywhere"
    for prelude, body in rules:
        for prop, given in decls(body).items():
            sizes = [float(n) * (16 if unit == "rem" else 1) for n, unit in re.findall(r"([\d.]+)(px|rem)", given)]
            if prop in ("font", "font-size"):
                assert re.findall(r"[\d.]+(?:em|%|pt|vw)\b", given) == [] and min(sizes, default=16) >= 16, prelude
            if prop in ("width", "min-width"):
                assert max(sizes, default=0) <= 320, prelude
            if ".command" in prelude and prop == "white-space":
                assert given in ("normal", "pre-wrap", "break-spaces"), prelude
    assert rule(rules, ".command")["-webkit-user-select"] == "all"  # Safari has no other
    assert rule(rules, ".command")["user-select"] == "all" and "monospace" in rule(rules, ".command")["font-family"]
    for selector in ("main a", "summary"):
        assert rule(rules, selector)["min-height"] == "44px"
    page = view.render_daily(h.value(many(7)))
    t = tree(page)
    assert [t.elements[i]["attrs"] for i in find(t, "script")] == [DATA_BLOCK, {"id": "gantry-page"}]
    assert not find(t, "link")
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in page


def test_the_heading_goes_with_the_reasons():
    """Each state that has no reason hides the heading, by the state alone: not every browser knows :has()."""
    (hidden,) = [prelude for prelude, body in sheet() if "#reasons-head" in prelude]
    assert all(rule(sheet(), one.strip())["display"] == "none" for one in hidden.split(","))
    assert {one.strip() for one in hidden.split(",")} == {
        f'[data-state="{state}"] ~ #reasons-head' for state in ("fires", "unchecked", "none", "none-at-build")}
    assert ":has(" not in TEMPLATE.read_text(encoding="utf-8")
    t = draw()
    assert words(t, by_id(t, "reasons-head")) == "Not confirmed"


# --- what #330 can rely on, and the fallback page ---------------------------------------------


def contract(page):
    """What docs/daily-screen.md says that the page carries for its script."""
    t = tree(page)
    body, (h1,), (main,) = t.elements[find(t, "body")[0]]["attrs"], find(t, "h1"), find(t, "main")
    banner = by_id(t, "banner")
    assert children(t, main)[0] == banner and children(t, h1) == []
    assert t.elements[banner]["attrs"] == {"id": "banner", "role": "alert"} and text_of(t, banner) == ""
    assert page.count(nav.SLOT) == 1
    return body, t.elements[h1]["attrs"]["data-state"], text_of(t, h1)


def test_contract_for_the_script():
    given = {"data-built-at": "2026-01-20T07:45:00+01:00", "data-interval-minutes": "15"}
    clear, unclear = (view.render_daily(h.value(record=one)) for one in ("fresh", "missing"))
    assert contract(clear) == (given, "unchecked", "cannot confirm: this page has not checked its age")
    assert contract(unclear) == (given, "cannot-confirm", f"cannot confirm: {NO_RECORD}")
    assert '<ul id="reasons"></ul>' in clear and f'<ul id="reasons"><li>{NO_RECORD}</li></ul>' in unclear
    failed = fallback(("p0",), record="missing", interval=30)
    text = "cannot confirm: the daily page could not be built"
    assert contract(failed) == ({**given, "data-interval-minutes": "30"}, "cannot-confirm", text)
    assert contract(fallback(built=None, newer=None))[0] == {"data-interval-minutes": "15"}
    for page in (view.render_daily(h.value(sample=True)), fallback(sample=True)):
        assert contract(page)[0] == {}
    for page in (failed, fallback(sample=True)):
        assert not [el for el in tree(page).elements if el["attrs"].get("id") in ("reasons", "reasons-head")]
    assert 'id="reasons"' not in failed and "#reasons" not in "".join(
        el["attrs"].get("href", "") for el in tree(failed).elements)
    rules = sheet()
    for selector in ("#banner:empty", "#reasons:empty", "#every-reason"):
        assert rule(rules, selector)["display"] == "none"
    for state in ("cannot-confirm", "fires-unconfirmed"):
        assert rule(rules, f'[data-state="{state}"] + #every-reason')["display"] != "none"


def test_the_fallback_page_holds_no_record_text():
    page = fallback(("p0",), record="failed", newer=("quarry",), sources=("p0-not-read",))
    assert_no_external_resources(page, page_name=view.PAGE)
    assert assert_page_safe(page, []) == {"fallback": True}
    said = " ".join("".join(tree(page).visible).split())
    assert said == f"Daily screen cannot confirm: the daily page could not be built {h.STAMP}"


def test_fallback_has_no_do_list():
    page = fallback(("stuck",))
    ids = {el["attrs"].get("id") for el in tree(page).elements}
    assert not ids & {"do", "do-state"} and not [name for name in DO_ATTRS if name in page.split("<script")[0]]


def test_the_stamps():
    """The standard stamp once, at the foot; in sample mode it is the top line, and the page holds no build time.
    Only the sample's ends with the home link (#90), on the page and on the fallback page."""
    for sample, stamp in ((False, f'<p class="label stamp">{h.STAMP}</p>'), (True, home_stamp(home_of(view.PAGE)))):
        for page in (view.render_daily(h.value(sample=sample)), fallback(sample=sample)):
            assert page.count(stamp) == page.count('class="label stamp"') == 1
            assert page.count("home-link") == int(sample)
    page = view.render_daily(h.value(sample=True, record="failed"))
    assert "UTC" not in page and "07:4" not in page and "git" not in page


# --- record text is text ----------------------------------------------------------------------


def hostile(text):
    """(the value with `text` in every place a record can put it, the texts it is part of there).

    The warm-up lines are typed as they are, not made by the records' reader: its step names are a token, so
    none of these strings can be one there."""
    lines = [f"next: step 2 {text} (not started)", f"next task: {text}", f"stuck at step 2 draft: {text}",
             f"holds a question for you at step 2 draft: {text}"]
    given = {
        "warm": h.warm_up(h.warm_item(site=text, leaf_key=text, title=text, context=tuple(lines))),
        "fires": (h.fire("listed", why=[text]), h.fire("bad-entry", why=[text]), h.fire("not-a-site", site_as_written=text),
                  h.fire("merged", site=text, leaf_key=text, title=text, why=["P0 leaf", f"step 9 {text}: {text}"]),
                  h.fire("p0-no-title", site=text, leaf_key=text), h.fire("leaf-unknown", issue=text)),
        "sources": (("p0_leaf", text, "not_read", text), ("stuck", text, "absent", text), (text, None, "not_read", None)),
        "record": h.update("failed", failed_step={"index": 1, "program": text, "reason": "exit 1"}),
        "newer": (text,), "pages": (text,), "parked": {text: (text,)}, "no_leaf": {text: (text,)},
    }
    assert given["record"].status == "ok"  # the reader takes any program name
    return h.value(**given), [
        *lines, text, f"@{text} (not a site here)", f"step 9 {text}: {text}", f"{text}: P0 leaves not read: {text}",
        f"{text}: {text}", f"{text} not read", f"{text}: WBS.md is newer than devagent's data",
        UPDATE_ROWS["failed"][1].replace("step 2 (git): exit 128", f"step 1 ({text}): exit 1")]


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("text", HOSTILE)
def test_hostile_strings(node, tmp_path, text):
    value, planted = hostile(text)
    page = view.render_daily(value)
    assert assert_page_safe(page, planted) == value
    (task,) = value["warm_up"]["tasks"]
    (row,) = [el["attrs"] for el in tree(page).elements if "data-leaf" in el["attrs"]]
    assert (row["data-site"], row["data-leaf"]) == (text, text)
    assert task["href"] == leaf_href(text, text, from_top=True) and f'href="{task["href"]}"' in page
    assert_no_external_resources(page, page_name=view.PAGE)
    path = tmp_path / "daily.html"
    path.write_bytes(page.encode("utf-8"))
    with open_page(path, clock=h.BUILT) as opened:
        toggles = opened.query("details")
        assert len(toggles) == 2 and not any("open" in one.attrs for one in toggles)
        for i in range(len(toggles)):
            opened.click(("summary", i))
        assert all("open" in one.attrs for one in opened.query("details"))
        assert opened.planted_nodes(planted) == Planted([], [], [])


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("text", HOSTILE)
def test_hostile_planner_reason(node, tmp_path, text):
    """The planner's reason is on a page with no task."""
    planted = [f"no week plan: {text}"]
    page = view.render_daily(h.value(warm=h.warm_up(day=None, status="no_plan", reason=text)))
    assert_page_safe(page, planted)
    path = tmp_path / "daily.html"
    path.write_bytes(page.encode("utf-8"))
    with open_page(path, clock=h.BUILT) as opened:
        assert opened.planted_nodes(planted) == Planted([], [], [])


def test_an_unescaped_string_is_found(monkeypatch):
    """The control: the same page with one sink that does not escape."""
    value, planted = hostile(HOSTILE[2])
    monkeypatch.setattr(view, "esc", str)
    with pytest.raises(AssertionError, match="page breaks the page rules"):
        assert_page_safe(view.render_daily(value), planted)


def test_it_draws_from_json_alone():
    shapes = tuple(h.SHAPES["fires"])
    for value in (h.value(shapes, record="failed", parked={"harbor": ("Issue-3",)}),
                  h.value_with_do(do_inputs(asks(8)), shapes)):
        page = view.render_daily(value)
        assert view.render_daily(json.loads(json.dumps(value))) == page
        assert assert_page_safe(page, []) == value


# --- real builds, outside sample mode ---------------------------------------------------------

NOW = datetime(2026, 1, 13, 9, 30, tzinfo=timezone.utc)
SITE = hp.fixture_source("page")
BAD = hp.source(b"\xff\xfe")


def write_record(folder, now, **changes):
    record = {**h.RECORD, "attempted_at": now.isoformat(), "last_ok_at": (now - timedelta(minutes=1)).isoformat()}
    (folder / "refresh").mkdir(exist_ok=True)
    (folder / "refresh" / "update.json").write_bytes(json.dumps({**record, **changes}).encode("utf-8"))


def install(folder, now=NOW, tail="", **raw):
    """The config of two sites, an empty fires list and a fresh update record: a build of it confirms everything."""
    config = write_site_tree(folder, {"alpha": SITE, "beta": SITE}, tail='\n[refresh]\ndir = "refresh"\n' + tail,
                             fires_list='"fires.md"', **raw)
    (folder / "fires.md").write_bytes(b"")
    write_record(folder, now)
    return config


def make_newer(folder):
    when = DOCUMENT_TIME_NS + 60 * 10**9
    os.utime(folder / "0" / "WBS.md", ns=(when, when))


def spoil_wbs(folder):
    """alpha's WBS.md is not UTF-8, and devagent's document says so."""
    (folder / "0" / "WBS.md").write_bytes(BAD.text)
    hp.rewrite_document(folder, lambda doc: hp.site_document({"alpha": BAD, "beta": SITE}))


def fail_render(monkeypatch):
    real = worksite.render_model

    def render_model(m, **kw):
        if m["site"] == "alpha":
            raise ValueError("no page")
        return real(m, **kw)

    monkeypatch.setattr(worksite, "render_model", render_model)


def daily_in(out):
    page = (out / "daily.html").read_bytes().decode("utf-8")
    return page, assert_page_safe(page, [])


def shown_here(at):
    """A time as the page shows it: in this machine's zone."""
    here = at.astimezone()
    offset = here.strftime("%z")
    return f"{here:%Y-%m-%d %H:%M} (UTC{offset[:3]}:{offset[3:5]})"


NEWER = "alpha: WBS.md is newer than devagent's data"
CLOSED = {
    "clear": (lambda folder, patch: None, []),
    "no planning directory": (lambda folder, patch: shutil.rmtree(folder / "0"), [
        "alpha: P0 leaves not read: " + build.DISAGREE.format(doc="WBS.md read", own="no planning directory"),
        "alpha: STUCK markers not read: planning directory does not exist"]),
    "a WBS.md not valid UTF-8": (lambda folder, patch: spoil_wbs(folder), [
        "alpha: P0 leaves not read: WBS.md unreadable: WBS.md could not be read: "
        "UnicodeDecodeError: invalid start byte at byte 0"]),
    "a fires list not read": (lambda folder, patch: (folder / "fires.md").write_bytes(b"\xff\xfe"), [
        "fires list not read: fires_list: the fires list is not valid UTF-8 at byte 0"]),
    "a bad entry": (lambda folder, patch: (folder / "fires.md").write_bytes(b"- [?] what\n"), [
        "fires list read with problems: fires list report entries: 1"]),
    "a failed update": (lambda folder, patch: write_record(
        folder, NOW, ok=False, failed_step={"index": 1, "program": "git", "reason": "exit 1"}), [
            "the data-root update failed at step 1 (git): exit 1; data last updated "
            + shown_here(NOW - timedelta(minutes=1))]),
    "a newer WBS.md": (lambda folder, patch: make_newer(folder), [NEWER]),
    "a newer WBS.md, no page": (lambda folder, patch: (make_newer(folder), fail_render(patch)), [NEWER]),
}


def closed_build(folder, patch, fault):
    config = load_config(install(folder))
    fault(folder, patch)
    result, _, error = build.write_all(build.build_all(config, now=NOW))
    assert error is None and result.daily_error is None
    return daily_in(folder / "out")


@pytest.mark.verifies("gantry:QA-3")
@pytest.mark.parametrize("fault, reasons", CLOSED.values(), ids=CLOSED)
def test_fail_closed_builds(tmp_path, monkeypatch, fault, reasons):
    page, data = closed_build(tmp_path, monkeypatch, fault)
    assert data["reasons"] == reasons
    assert data["state"] == ("unchecked" if not reasons else "fires-unconfirmed" if data["fires"] else "cannot-confirm")
    assert "nothing on fire" not in "".join(tree(page).visible)


def test_every_fault_is_a_row():
    assert len([reasons for _, reasons in CLOSED.values() if reasons]) == 7


@pytest.mark.verifies("gantry:QA-3")
@pytest.mark.parametrize("fault, reasons", CLOSED.values(), ids=CLOSED)
def test_fail_closed_after_the_checks(node, tmp_path, monkeypatch, fault, reasons):
    """The same builds, open in a browser while they are fresh (#330): what a build could not confirm is still
    named, and the whole build says "nothing on fire" each time."""
    _, data = closed_build(tmp_path, monkeypatch, fault)
    want = (data["state"], data["headline"], "", reasons) if reasons else h.CONFIRMED
    with open_page(tmp_path / "out" / "daily.html", clock=NOW) as page:
        for _ in h.moments(page):
            assert h.seen(page) == want
            assert ("nothing on fire" in page.query("body main")[0].text) == (not reasons)


def test_a_build_on_the_real_clock(tmp_path):
    """The control through the command line: nothing stops confirmation but the page's own age."""
    config = install(tmp_path, now=datetime.now(timezone.utc))
    code, _, stderr = run_main("--config", str(config))
    assert code == 0, stderr
    _, data = daily_in(tmp_path / "out")
    assert (data["state"], data["reasons"]) == ("unchecked", [])
    assert datetime.fromisoformat(data["built_at"]).microsecond == 0


def test_a_folder_name_that_is_not_utf8_leaves_the_build_whole(tmp_path):
    """A STUCK marker in such a folder is counted, under a name the page can hold, and every page is written."""
    config = install(tmp_path, now=datetime.now(timezone.utc))
    folder = os.fsencode(tmp_path / "0") + b"/Issue-9\xff"
    try:
        os.mkdir(folder)
    except (OSError, ValueError):  # Windows decodes the name first, and that is a ValueError
        pytest.skip("this file system takes no name that is not UTF-8")
    with open(folder + b"/STUCK", "wb") as marker:
        marker.write(b"Reason: no crane\n")
    if b"Issue-9\xff" not in os.listdir(os.fsencode(tmp_path / "0")):
        pytest.skip("this file system changed the name")
    code, _, stderr = run_main("--config", str(config))
    assert code == 0, stderr
    page, data = daily_in(tmp_path / "out")
    assert [one["total"] for one in data["counts"]] == [1, 0]
    assert "<li>Issue-9\\udcff</li>" in page and (tmp_path / "out" / "index.html").is_file()


# --- the document -----------------------------------------------------------------------------


def in_the_doc(text):
    """A text of the module as the document writes it: <name> where the module fills in a value."""
    return re.sub(r"\{(\w+)\}", r"<\1>", text)


def test_doc_states_the_page():
    """Every state, headline, reason and note the page can show is in "The page", word for word."""
    doc = (ROOT / "docs" / "daily-screen.md").read_bytes().decode("utf-8")
    text = " ".join(section(doc, "## The page").split())
    said = [*view.HEADLINES, *(headline for state, headline in view.HEADLINES.items() if state != "fires"),
            view.FALLBACK, view.NO_RECORD, view.RECORD_NOT_READ, view.UPDATE_FAILED, view.UPDATE_OLD,
            view.RECORD_NO_TIME, view.RECORD_AFTER_BUILD, view.WBS_NEWER, *view.SOURCE_WORDS.values(),
            *view.STATUS_WORDS.values(), view.OTHER_STATUS, view.NO_SOURCES, view.STAMP, view.DATA_UPDATED,
            view.DATA_NEVER, view.DATA_UNKNOWN, view.AGE_UNKNOWN, view.TODAY, view.UNDER_A_MINUTE, view.NO_SITE,
            view.NOT_A_SITE, view.UNREADABLE, view.STILL_A_FIRE, view.THIS_MACHINE, view.EVERY_REASON, view.MORE,
            view.ALL_FIRES, view.UPDATED, *view.COUNTS.values(), view.NOT_ALL_COUNTED,
            h.STALE_REASON, h.BEHIND_REASON, h.STALE_BANNER, h.UNREADABLE_BANNER, h.BEHIND_BANNER]
    assert [one for one in map(in_the_doc, said) if one not in text] == []
    for name in ("data-built-at", "data-interval-minutes", "data-state", "banner", "reasons", "reasons-head", "#330", "HEAD", "2xx",
                 "offline copy"):
        assert name in text, name
    for gone in ("provisional", "does not check its own age"):
        assert gone not in text, gone


def do_words():
    """Every state, text and sentence of the Do list, as the document writes it, by the name of its constant."""
    own = {name: one for name, one in vars(do_list).items()
           if name.isupper() and not any(hasattr(other, name) for other in (
               devagent_records, devagent_commands, lane_states, live_snapshot, machine_health, phases))}
    # No text of the page.
    for name in ("GROUPS", "GROUP", "DECIDE", "QUICK", "START", "NO_COMMAND", "NO_LEAF", "PARTED", "REPEATED_ISSUE"):
        del own[name]
    said = {"NO_COMMAND_WHY": devagent_commands.NO_COMMAND_WHY, "SESSION_WHY": lane_states.SESSION_WHY,
            "RECORDS_WHY": lane_states.RECORDS_WHY, "DO_TITLE": view.DO_TITLE, "WHAT_TO_DO": view.WHAT_TO_DO,
            "RUNNING": view.RUNNING, "UNCONFIRMED_HEAD": view.UNCONFIRMED_HEAD, "ON_MACHINE": view.ON_MACHINE,
            "NO_MACHINE": view.NO_MACHINE, "LAST_SEEN": view.LAST_SEEN, "RECOMMENDED": view.RECOMMENDED,
            "DAMAGED": h.DAMAGED_REASON, **{f"head {name}": one for name, one in view.GROUP_HEADS.items()}}
    for name, one in lane_states.NEED_WHY.items():
        if name != "merge":  # the list has its own sentences for it
            said[f"NEED_WHY {name}"] = one
    for name, one in own.items():
        if isinstance(one, str):
            said[name] = one
        elif isinstance(one, dict):
            said.update({f"{name} {key}": text for key, text in one.items()})
        elif isinstance(one, tuple):
            said.update({f"{name} {text}": f"`{text}`" for text in one})
    return {name: in_the_doc(text) for name, text in said.items()}


@pytest.mark.verifies("gantry:FR-42")
def test_doc_states_the_do_list():
    """Every wording of gantry/do_list.py and of the section is in "The Do list", word for word."""
    doc = (ROOT / "docs" / "daily-screen.md").read_bytes().decode("utf-8")
    text = " ".join(section(doc, "### The Do list").split())
    said = do_words()
    assert len(said) > 90
    assert {name: one for name, one in said.items() if one not in text} == {}
    for state in do_list.DO_STATES:
        assert f"| `{state}` |" in text, state
    for kind in do_list.KINDS:
        assert f"| `{kind}` |" in text, kind
    for source in ("read whole", "read in part", "an old one", "gave none", "only a server asks",
                   "planning copy alone"):
        assert source in text, source
    for name in ("data-checked-state", "data-checked-text", "data-oldest", "data-limit-seconds", "data-late-text"):
        assert f"`{name}`" in section(doc, "### For the page's script (#330)"), name


@pytest.mark.verifies("gantry:FR-42")
def test_doc_states_the_pin_and_its_check():
    """The last criterion of #296: a pin in the project's folder wins, and how to see it."""
    doc = (ROOT / "docs" / "daily-screen.md").read_bytes().decode("utf-8")
    text = " ".join(section(doc, "#### The commands").split())
    pin = text[text.index("**A pin in the project's folder wins.**"):]
    for name in (".claude/settings.local.json", "DEVAGENT_ACTIVE_PROJECT", "DEVAGENT_ACTIVE_ISSUE",
                 "`/devagent:where <project>`"):
        assert name in pin, name
    assert pin.index("/devagent:where") < pin.index("/devagent:next")
    assert "devagent-formats.md#the-commands-gantry-shows" in text


def test_no_stale_296_claim_left():
    """No document or module still calls the Do list a later thing."""
    files = [ROOT / "README.md", *(ROOT / "docs").glob("*.md"), *(ROOT / "gantry").rglob("*.py")]
    assert len(files) > 40
    for path in files:
        text = " ".join(path.read_bytes().decode("utf-8").split())
        for gone in ("no Do list yet", "the Do list (#296) will", "Until it has one", "provisional until #296"):
            assert gone not in text, (path.name, gone)


def test_doc_states_the_warm_up_list():
    """Every wording of gantry/warmup.py and of the section is in "The warm-up list", word for word."""
    doc = (ROOT / "docs" / "daily-screen.md").read_bytes().decode("utf-8")
    text = " ".join(section(doc, "## The warm-up list").split())
    own = {name: one for name, one in vars(warmup).items() if name.isupper() and not hasattr(devagent_records, name)}
    said = [one for one in own.values() if isinstance(one, str)]
    said += [one for table in own.values() if isinstance(table, dict) for one in table.values()]
    said += [view.WARM_UP_LABEL, view.DAY_HEAD]
    assert len(said) > 40
    assert [one for one in map(in_the_doc, said) if one not in text] == []
    order = [text.index(in_the_doc(one)) for one in (
        warmup.NOT_READ, warmup.NO_ISSUE, warmup.LIST_ISSUE, warmup.NO_FOLDER, warmup.QUESTION, warmup.QUESTION_NO_STEP,
        warmup.UNFINISHED, warmup.UNFINISHED_NO_STEP, warmup.PARKED, warmup.PARKED_WITH_MARKER, warmup.STUCK, warmup.STUCK_NO_STEP,
        warmup.STUCK_UNREADABLE, warmup.CHECKLIST_UNREADABLE, warmup.NO_CHECKLIST, warmup.NO_STEPS, warmup.ALL_DONE,
        warmup.NEXT_STEP)]
    assert order == sorted(order)
    assert f"{warmup.LINE_MAX} characters" in text
    assert cli.WARM_UP_LINE.replace("{reason}", "warm-up step failed: <type>") in text


# --- sample mode ------------------------------------------------------------------------------


def assert_sample_page(page, data):
    """One stamp, and nothing that a script would need to work out an age."""
    assert page.count('<p class="label stamp">') == 1 and data["stamp"].startswith("sample data as of ")
    assert "data-built-at" not in page and "data-interval-minutes" not in page
    t = tree(page)
    assert [t.elements[i]["attrs"] for i in find(t, "script")] == [DATA_BLOCK]


def test_sample_pages_have_no_script():
    """The page's script, and the policy that lets it ask the page's own address, are on a live page only (#330)."""
    for draw_page in (lambda **parts: view.render_daily(h.value(**parts)), fallback):
        for sample, scripts, policy in ((True, [DATA_BLOCK], CSP_CONTENT),
                                        (False, [DATA_BLOCK, {"id": "gantry-page"}], CONNECT_CSP_CONTENT)):
            page = draw_page(sample=sample)
            t = tree(page)
            assert [t.elements[i]["attrs"] for i in find(t, "script")] == scripts
            assert page.count(f'content="{policy}"') == 1
            assert_no_external_resources(page, page_name=view.PAGE)


def test_demo_daily_page(tmp_path, monkeypatch):
    """The demo's page, from the index's link to the source it could not read."""
    code, out, stdout, stderr = demo_build(tmp_path, monkeypatch)
    assert code == 0, stderr
    assert view.LINK in view_links(out)
    page, data = daily_in(out)
    assert_sample_page(page, data)
    counted = re.fullmatch(r"fires: (\d+); sources not fully read: 1", stdout.splitlines()[-1])
    assert len(data["fires"]) == int(counted[1]) > view.FIRST_FIRES
    assert data["state"] == "fires-unconfirmed"
    assert data["reasons"] == [f"{UNREADABLE_SITE}: P0 leaves not read: {UNREADABLE_REASON}"]  # not valid UTF-8
    # The parked count is a zero in the demo: no sample issue is both parked and stuck.
    totals = {one["figure"]: one["total"] for one in data["counts"]}
    assert totals["stuck-no-open-leaf"] > 0 and totals["stuck-parked"] == 0
    assert all(f'data-figure="{figure}"' in page for figure in totals)


def clear_sample_build(folder, patch):
    patch.setattr(stamp, "sample_dir", lambda: folder)
    code, _, stderr = run_main("--config", str(install(folder)))
    assert code == 0, stderr
    return daily_in(folder / "out")


def test_a_clear_sample_build_says_nothing_on_fire(tmp_path, monkeypatch):
    page, data = clear_sample_build(tmp_path, monkeypatch)
    assert_sample_page(page, data)
    assert (data["state"], data["headline"], data["reasons"]) == ("none", "nothing on fire", [])


def assert_does_nothing(path, data):
    """A sample page a day later: no request, no reload, and all it shows is as it was built."""
    day = datetime.fromisoformat(data["stamp"].removeprefix("sample data as of ")).replace(tzinfo=timezone.utc)
    with open_page(path, clock=day) as page:
        page.set_status(200)
        built = page.query("body, body *")
        for move in (lambda: page.advance(24 * 60 * 60), lambda: page.set_clock(day + timedelta(days=2)),
                     lambda: h.show_again(page)):
            move()
            assert (page.requests(), page.reloads()) == ([], 0)
            assert h.seen(page) == (data["state"], data["headline"], "", data["reasons"])
            assert page.query("body, body *") == built


def test_the_demo_page_does_nothing(node, tmp_path, monkeypatch):
    (tmp_path / "demo").mkdir()
    code, out, _, stderr = demo_build(tmp_path / "demo", monkeypatch)
    assert code == 0, stderr
    assert_does_nothing(out / "daily.html", daily_in(out)[1])
    clear = tmp_path / "clear"
    clear.mkdir()
    _, data = clear_sample_build(clear, monkeypatch)
    assert data["headline"] == "nothing on fire"
    assert_does_nothing(clear / "out" / "daily.html", data)
