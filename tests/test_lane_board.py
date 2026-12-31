"""The lane board's one plain value (#320). docs/lane-board.md, "The page's value", states its shape.

Most values come from helpers_lanes' records and machines, through the real prefer_records and decide_lanes.
The rest are read from a damaged copy of the samples, as a build reads them.
"""

import builtins
import copy as copies
import json
import os
import re
import shutil
import types
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePath

import helpers_lanes as h
import helpers_portfolio as hp
import pytest
from helpers_config import append_bytes, copy_samples, replace_bytes
from helpers_docs import markdown_text, section
from helpers_links import symlink
from test_build import spy_on
from test_samples import md_tables

from gantry import devagent_records as dr
from gantry import lane_board as lb
from gantry import lane_states, live_snapshot, phases
from gantry.build import build_all
from gantry.config import LinkSettings, load_config
from gantry.lane_plan import PLAN_UNREADABLE, LaneProblem
from gantry.live_records import NOT_READ, OLDER, PARTED, SAME_LOG
from gantry.live_snapshot import BY_SERVER, MachineSnapshot, NotRead
from gantry.roots import Root, Roots

pytestmark = pytest.mark.verifies("gantry:EI-12", "gantry:EI-13")

DOC = Path(__file__).resolve().parent.parent / "docs" / "lane-board.md"
NO_ROOTS = Roots(())
PAGE = {"stamp": "a stamp", "sample": True, "limit": 120}
TAKEN, LONG_AGO = "2026-01-20T11:59:00Z", "2026-01-20T03:00:00Z"  # h.TAKEN and h.LONG_AGO
CI = "waiting (16): tests: pending"
# Log lines, a minute apart; a later letter is a later entry.
A, B, C = (h.entry(f"entry {n}", 100 - n, step="draft") for n in range(3))


def inputs(*args, health=None, links=None, answered_within=90, heard_since=None, **parts):
    """What read_lanes gives for these. `health` lists each machine's; with None, health is not configured."""
    known = None if health is None else {one.machine: one for one in health}
    return lb.LaneInputs(*h.decide_parts(*args, **parts), health=known, links=links or {},
                         answered_within=None if health is None else answered_within, heard_since=heard_since,
                         planning=None)


def value(*args, roots=NO_ROOTS, pages=("harbor", "quarry"), **parts):
    return lb.lane_value(inputs(*args, **parts), roots=roots, pages=pages, **PAGE)


def lane_of(*args, **parts):
    return value(*args, **parts)["lanes"][0]


def issue_of(*args, **parts):
    """The first issue drawn in the first lane."""
    return lane_of(*args, **parts)["issues"][0]


def ref(issue, site="harbor"):
    return {"site": site, "issue": h.name(issue)}


def names(lane):
    return [issue["issue"] for issue in lane["issues"]]


def row(text):
    looks, why = phases.checklist_row(dr.read_checklist(text))
    return {"looks": list(looks), "why": why}


def unknown(why):
    return {"looks": ["unknown"] * 5, "why": why}


def logged(*log, steps=("x pull", "~ draft")):
    return h.checklist(*steps, log=log)


def full_board():
    """A lane in each state, and something in every list of the value."""
    parted = [h.record(20, logged(A, B)), h.record(20, logged(A, C))]
    return dict(
        lanes=[h.lane(1, machine="tern", title="far"), h.lane(6, title="asks"), h.lane(7, title="works"),
               h.lane(8, title="waits"), h.lane(9, 13, title="could"), h.lane(h.held(10), title="held"),
               h.lane(11, title="done")],
        machines=[
            h.read("gannet", h.record(6, stuck=h.QUESTION), h.record(7), h.record(8, h.merging(CI, minutes=9)),
                   parted[0], h.session("working", 7), h.session("idle"), waits=[(13, "Issue-9")]),
            h.missing("tern"),
            h.read("plover", not_read=[("checklist", "a reason", "harbor", "Issue-12")])],
        parts=dict(planning=[parted[1]], glyphs={11: "x"}, problems=[LaneProblem("bad_lane", "lane[8]", "a fault")]))


def full_value(**parts):
    board = full_board()
    return value(board["lanes"], *board["machines"], **board["parts"], **parts)


FULL_HEALTH = (h.health("gannet", "strained"), h.health("tern", "down"), h.health("plover", "up"))


def full_value_with_health():
    return full_value(health=FULL_HEALTH,
                      links={"gannet": LinkSettings("History", "https://monitor.example/gannet", False)},
                      heard_since=h.LONG_AGO)


# --- the shape --------------------------------------------------------------------------------


def test_the_value_is_plain_json():
    got = full_value()
    assert [lane["state"] for lane in got["lanes"]] == [
        "unknown", "needs_you", "working", "waiting", "idle", "blocked", "empty"]
    assert {lane["state"] for lane in got["lanes"]} == set(lane_states.STATES)
    assert json.loads(json.dumps(got)) == got


def objects(got):
    """{the docs' heading: the objects of that kind in the value}."""
    lanes, issues = got["lanes"], [issue for lane in got["lanes"] for issue in lane["issues"]]
    return {
        "The value": [got],
        "A machine": got["machines"],
        "An unread part": [part for machine in got["machines"] for part in machine["not_read"]],
        "A lane": lanes,
        "A ref": [lane[key] for lane in lanes for key in ("on", "next") if lane[key] is not None],
        "An issue": issues,
        "Phases": [issue["phases"] for issue in issues if issue["phases"] is not None],
        "A wait": [wait for issue in issues for wait in issue["waits_for"]],
        "A session": [*got["sessions"], *(session for lane in lanes for session in lane["sessions"])],
        "A problem": got["problems"],
        "A notice": got["notices"],
        "A machine's health": [one["health"] for one in got["machines"] if one["health"] is not None],
        "A figure": [figure for one in got["machines"] if one["health"] for figure in one["health"]["over"]],
        "A machine's link": [one["link"] for one in got["machines"] if one["link"] is not None],
        "A lane's health": [lane["health"] for lane in lanes if lane["health"] is not None],
    }


def value_tables():
    text = section(markdown_text(DOC), "## The page's value")
    return {(table.heading, table.header[0]): [name for line in table.rows for name in re.findall(r"`(\w+)`", line[0])]
            for table in md_tables(text)}


def test_the_keys_are_the_ones_the_docs_state():
    stated = {heading: keys for (heading, first), keys in value_tables().items() if first == "Key"}
    found = objects(full_value_with_health())
    assert stated.keys() == found.keys()
    for heading, made in found.items():
        assert made, heading
        for one in made:
            assert list(one) == stated[heading], heading


def test_the_docs_list_the_closed_sets():
    tables = {first: tuple(words) for (_, first), words in value_tables().items() if first != "Key"}
    assert tables == {"Kind of machine": lb.KINDS, "No link": lb.NO_LINKS, "Kind of notice": lb.NOTICES}


def times(item):
    """Every value under a time's key."""
    if isinstance(item, dict):
        for key, one in item.items():
            if key in ("reference", "taken_at", "seen_at", "since", "heard_since"):
                yield one
            else:
                yield from times(one)
    elif isinstance(item, list):
        for one in item:
            yield from times(one)


def test_every_time_has_one_form():
    created = h.stuck_text("2026-01-20T14:30:00+05:30")
    got = value(
        [h.lane(6), h.lane(7, machine="plover"), h.lane(8)],
        h.read("gannet", h.record(6, h.merging(CI, minutes=9, offset=-300)), h.record(8, stuck=created), offset=-300),
        h.read("plover", h.record(7, h.merging(CI, minutes=9, offset=330)), h.session("idle"), offset=330),
        reference=h.NOW.astimezone(timezone(timedelta(hours=-5))))
    assert [lane["since"] for lane in got["lanes"]] == ["2026-01-20T11:51:00Z"] * 2 + ["2026-01-20T09:00:00Z"]
    assert got["reference"] == "2026-01-20T12:00:00Z"
    assert (got["sessions"][0]["since"], got["sessions"][0]["seen_at"]) == (LONG_AGO, TAKEN)
    for one in (got, full_value_with_health()):
        written = [time for time in times(one) if time is not None]
        assert len(written) >= 7
        assert all(live_snapshot.TIME_RE.fullmatch(time) for time in written), written


@pytest.mark.parametrize("created, since", [
    ("0001-01-01T00:00:00+05:00", None),
    ("9999-12-31T23:59:59-05:00", None),
    ("0001-01-01T00:00:00-05:00", "0001-01-01T05:00:00Z"),
])
def test_a_time_that_utc_cannot_hold_is_null(created, since):
    got = lane_of(h.lane(6), h.read("gannet", h.record(6, stuck=h.stuck_text(created))))
    assert (got["state"], got["since"]) == ("needs_you", since)


def test_the_page_facts():
    got = lb.lane_value(inputs(h.lane(6)), roots=NO_ROOTS, stamp="built then", sample=False, limit=77, pages=())
    assert (got["stamp"], got["sample"], got["limit"], got["reference"]) == (
        "built then", False, 77, "2026-01-20T12:00:00Z")


def test_the_value_is_made_from_its_inputs_alone(monkeypatch):
    class NoClock(datetime):
        @classmethod
        def now(cls, tz=None):
            raise AssertionError("the function read the clock")

        utcnow = today = now

    def no_open(*args, **kwargs):
        raise AssertionError("the function opened a file")

    board = full_board()
    given = inputs(board["lanes"], *board["machines"], **board["parts"], health=FULL_HEALTH)
    before = copies.deepcopy(given)
    frozen = replace(given, **{name: types.MappingProxyType(getattr(given, name))
                               for name in ("machines", "last_read", "records", "health", "links")})
    monkeypatch.setattr(lb, "datetime", NoClock)
    monkeypatch.setattr(live_snapshot, "datetime", NoClock)
    monkeypatch.setattr(builtins, "open", no_open)
    got = lb.lane_value(frozen, roots=NO_ROOTS, pages=("harbor", "quarry"), **PAGE)
    monkeypatch.undo()
    assert got == full_value(health=FULL_HEALTH)
    assert given == before


# --- lanes and issues -------------------------------------------------------------------------


def test_a_lane_has_what_was_decided():
    parts = dict(planning=[h.record(8)], sites={"harbor": h.site(h.leaf(6), h.leaf(7), h.leaf(8))})
    machines = [h.read("gannet", h.record(6), h.session("idle", 6)),
                h.old("tern", h.session("needs_operator", 7)),
                h.read("plover", not_read=[("dependencies", "a reason", "harbor")])]
    lane = h.lane(6, 7, 8)
    got, board = lane_of(lane, *machines, **parts), inputs(lane, *machines, **parts).board.lanes[0]
    assert {key: got[key] for key in ("name", "machine", "state", "reason", "since", "on", "next", "next_unsure",
                                      "needs", "rests_on")} == {
        "name": "cranes", "machine": "gannet", "state": "needs_you", "reason": board.reason, "since": LONG_AGO,
        "on": ref(6), "next": ref(8), "next_unsure": ["plover"], "needs": 1, "rests_on": ["gannet"]}
    assert [need.past for need in board.needs] == [True, False]  # so one of the two was left out
    assert [(s["machine"], s["past"], s["issue"]) for s in got["sessions"]] == [
        ("gannet", False, "Issue-6"), ("tern", True, "Issue-7")]


def test_open_issues_are_in_drawing_order():
    got = lane_of(h.lane(1, h.held(2), 3, 4, h.held(5), 6), glyphs={3: "x"})
    assert names(got) == ["Issue-1", "Issue-4", "Issue-6", "Issue-2", "Issue-5"]
    assert [issue["held_back"] for issue in got["issues"]] == [False] * 3 + [True] * 2
    assert lane_of(h.lane(3), glyphs={3: "x"})["issues"] == []


def test_a_box_has_its_facts():
    records = [h.record(1, h.NEW), h.record(2, h.OPEN, h.QUESTION), h.record(3, h.PARKED, h.STUCK)]
    lane = h.lane(1, 2, 3)
    lane = replace(lane, issues=(replace(lane.issues[0], note="Ask first."), *lane.issues[1:]))
    got = lane_of(lane, h.read("gannet", *records))["issues"]
    assert [(i["shown"], i["title"], i["note"], i["status"], i["stuck"], i["not_known"], i["past"]) for i in got] == [
        ("Issue-1", "Work Issue-1", "Ask first.", "new", None, None, False),
        ("Issue-2", "Work Issue-2", None, "in_progress", "question", None, False),
        ("Issue-3", "Work Issue-3", None, "parked", "stuck", None, False)]
    assert issue_of(h.lane(1, sites=("harbor", "quarry")))["shown"] == "harbor:Issue-1"


def test_a_session_names_its_issue():
    sessions = [h.session("working", 6, name="one", waiting_for="a tide"), h.session("idle", 7), h.session("idle", 20),
                live_snapshot.Session("idle", site="harbor"), h.session("unknown", since=None)]
    got = value(h.lane(6, 7), h.read("gannet", *sessions), glyphs={7: "x"})
    assert names(got["lanes"][0]) == ["Issue-6"]
    assert got["lanes"][0]["sessions"] == [
        {"machine": "gannet", "seen_at": TAKEN, "past": False, "state": "working", "name": "one",
         "waiting_for": "a tide", "site": "harbor", "issue": "Issue-6", "since": LONG_AGO, "shown": "Issue-6"},
        {"machine": "gannet", "seen_at": TAKEN, "past": False, "state": "idle", "name": None, "waiting_for": None,
         "site": "harbor", "issue": "Issue-7", "since": LONG_AGO, "shown": "Issue-7"}]
    assert [(s["site"], s["issue"], s["shown"], s["since"]) for s in got["sessions"]] == [
        ("harbor", "Issue-20", "harbor:Issue-20", LONG_AGO), ("harbor", None, None, None), (None, None, None, None)]


def test_a_link_or_why_there_is_none():
    lane = h.lane(6, 7, h.held(1, "quarry"), h.held(1, "orchard"), sites=("harbor", "quarry", "orchard"))
    sites = {"harbor": h.site(h.leaf(6)), "orchard": h.site(h.leaf(1), site_name="orchard")}
    parts = dict(sites=sites, pages=("harbor", "quarry"))
    got = {issue["shown"]: issue for issue in lane_of(lane, **parts)["issues"]}
    key = sites["harbor"].leaves[0].key
    assert {shown: (issue["href"], issue["no_link"], issue["title"]) for shown, issue in got.items()} == {
        "harbor:Issue-6": (f"sites/harbor.html#leaf-{key}", None, "Work 6"),
        "harbor:Issue-7": (None, "no_leaf", None),
        "quarry:Issue-1": (None, "not_built", None),
        "orchard:Issue-1": (None, "not_written", "Work 1")}
    assert {issue["no_link"] for issue in got.values()} - {None} == set(lb.NO_LINKS)
    for issue in (*got.values(), *(issue for one in full_value()["lanes"] for issue in one["issues"])):
        assert (issue["href"] is None) != (issue["no_link"] is None)


def test_waits_point_at_the_box():
    waits = ("Issue-7", "Issue-8", "Issue-9", "Issue-30", "Issue-31", "quarry:Issue-1", "no crane at all")
    lanes = [h.lane(6, h.held(8), 7), h.lane(9, h.held(1, "quarry"), sites=("harbor", "quarry"), title="stone")]
    sites = {"harbor": h.site(*(h.leaf(n) for n in (6, 7, 8, 9, 30)), h.leaf(31, "x"))}
    got = value(lanes, h.read("gannet", h.record(1, h.DONE, site="quarry"), waits=[(6, *waits)]), sites=sites)
    found = {wait["text"]: wait["at"] for wait in got["lanes"][0]["issues"][0]["waits_for"]}
    assert found == {"Issue-7": [0, 1], "Issue-8": [0, 2], "Issue-9": [1, 0], "Issue-30": None,
                     "quarry:Issue-1": None, "no crane at all": None}
    for text, at in found.items():
        if at is not None:
            assert got["lanes"][at[0]]["issues"][at[1]]["issue"] == text
    assert names(got["lanes"][1]) == ["Issue-9"]  # quarry's Issue-1 is finished, with no leaf


# --- sources ----------------------------------------------------------------------------------

PART = NotRead("stuck", "it changed", "harbor", "Issue-9")
PART_SHOWN = {"part": "stuck", "reason": "it changed", "site": "harbor", "issue": "Issue-9"}
# How a snapshot can stand: the machine, the last one read from it, and its kind, taken_at, reason and not_read.
STANDS = [
    (h.read("gannet"), None, "current", TAKEN, None, []),
    (h.read("gannet", not_read=[PART]), None, "in_part", TAKEN, None, [PART_SHOWN]),
    (h.old("gannet", not_read=[PART]), None, "old", LONG_AGO, h.REASON, [PART_SHOWN]),
    (h.old("gannet"), None, "old", LONG_AGO, h.REASON, []),
    (h.missing("gannet"), h.snapshot("gannet", not_read=[PART], taken_at=h.LONG_AGO), "last_read", LONG_AGO, h.REASON,
     [PART_SHOWN]),
    (h.missing("gannet", BY_SERVER), h.snapshot("gannet"), "last_read", TAKEN,
     BY_SERVER, []),
    (h.missing("gannet"), None, "never", None, h.REASON, []),
    (MachineSnapshot("gannet", live_snapshot.UNREADABLE, None, h.REASON), None, "never", None, h.REASON, []),
    (MachineSnapshot("gannet", live_snapshot.UNKNOWN_VERSION, None, h.REASON), None, "never", None, h.REASON, []),
    (h.missing("gannet", BY_SERVER), None, "by_server", None, BY_SERVER, []),
]


def test_each_way_a_snapshot_can_stand():
    assert {row[2] for row in STANDS} == set(lb.KINDS)
    assert {row[0].status for row in STANDS} == set(live_snapshot.STATUSES)
    for machine, last, kind, taken_at, reason, not_read in STANDS:
        got = value(h.lane(6), machine, last_read=[last] if last else [])
        assert got["machines"] == [
            {"name": "gannet", "kind": kind, "taken_at": taken_at, "reason": reason, "not_read": not_read,
             "health": None, "link": None}], kind


@pytest.mark.parametrize("own, kind, past", [
    (h.old("gannet", h.session("idle", 6)), "old", [True]),
    (h.missing("gannet"), "never", []),
    (h.missing("gannet", BY_SERVER), "by_server", []),
    (h.read("gannet", not_read=[("sessions", "a reason")]), "in_part", []),
])
def test_a_state_from_another_machine(own, kind, past):
    got = value(h.lane(6), own, h.read("plover", h.session("working", 6)))
    lane = got["lanes"][0]
    assert (lane["state"], lane["rests_on"], lane["next"]) == ("working", ["plover"], None)
    assert [machine["kind"] for machine in got["machines"]] == [kind, "current"]
    assert [session["past"] for session in lane["sessions"]] == [*past, False]
    alone = value(h.lane(6), own)["lanes"][0]
    assert (alone["state"], alone["rests_on"]) == ("unknown", ["gannet"])


def test_phases_come_from_the_copy_that_counts():
    older, newer = logged(A), logged(A, B, steps=("x pull", "x draft", "~ implement"))
    assert row(older) != row(newer)
    got = issue_of(h.lane(6), h.read("gannet", h.record(6, newer)), planning=[h.record(6, older)])
    assert (got["phases"], got["past"], got["not_known"]) == (row(newer), False, None)
    got = issue_of(h.lane(6), h.read("gannet"), h.old("plover", h.record(6, older)), planning=[h.record(6, newer)])
    assert (got["phases"], got["past"], got["not_known"]) == (row(newer), False, None)
    assert issue_of(h.lane(6))["phases"] is None


UNREAD = NotRead("checklist", "a reason", "harbor", "Issue-6")
NOT_REPORTED = "gannet does not report harbor"
# The machines, the planning copies, its unread parts -> status, not_known, past, phases.
PAIRS = {
    "planning unread, a machine's read": (
        [h.read("gannet", h.record(6, h.NEW))], [], [UNREAD], "new", None, False, row(h.NEW)),
    "planning unread, no machine's": (
        [h.read("gannet")], [], [UNREAD], None, "a reason", False, unknown("a reason")),
    "a machine's unread, planning new": (
        [h.read("gannet", not_read=[UNREAD])], [h.record(6, h.NEW)], [], None, "a reason", False, row(h.NEW)),
    "a machine's unread, planning started": (
        [h.read("gannet", not_read=[UNREAD])], [h.record(6, h.OPEN)], [], "in_progress", "a reason", False,
        row(h.OPEN)),
    "a STUCK alone, a machine's unread": (
        [h.read("gannet", not_read=[UNREAD])], [h.record(6, None, h.STUCK)], [], None, "a reason", False,
        unknown("a reason")),
    "a STUCK alone": (
        [h.read("gannet", h.record(6, None, h.STUCK))], [], [], "new", None, False, None),
    "a checklist with no step, a machine's": (
        [h.read("gannet", h.record(6, "<<<<<<< HEAD\n"))], [], [], None, None, False,
        unknown("checklist.md has no step line")),
    "an empty checklist, planning's": (
        [h.read("gannet")], [h.record(6, "")], [], None, None, False, unknown("checklist.md has no step line")),
    "a checklist with no step in its last revision": (
        [h.read("gannet", h.record(6, h.NEW.split("## Log")[0] + "## Revision 2\n"))], [], [], None, None, False,
        unknown("checklist.md has no step after its last revision heading")),
    "a checklist with an odd glyph": (
        [h.read("gannet", h.record(6, h.checklist("/ pull", "  draft")))], [], [], None, None, False,
        unknown("checklist.md has a step glyph devagent does not write")),
    "a checklist with an odd glyph, started": (
        [h.read("gannet", h.record(6, h.checklist("x pull", "/ draft")))], [], [], "in_progress", None, False,
        unknown("checklist.md has a step glyph devagent does not write")),
    "a sound checklist with a step name Gantry does not know": (
        [h.read("gannet", h.record(6, h.checklist("  pull", "  brandnew")))], [], [], "new", None, False,
        unknown("step 1 has a name this Gantry does not know")),
    "the machine's state unread, no copy": (
        [h.read("gannet", not_read=[("state", "a reason", "harbor")])], [], [], None, "a reason", False,
        unknown("a reason")),
    "only an old snapshot has it": (
        [h.read("gannet"), h.old("plover", h.record(6, h.NEW))], [], [], None,
        "only an old snapshot of plover has them", True, row(h.NEW)),
    "site not reported, planning read": (
        [h.read("gannet", projects=())], [h.record(6, h.NEW)], [], None, NOT_REPORTED, False, row(h.NEW)),
    "site not reported, another machine's read": (
        [h.read("gannet", projects=()), h.read("plover", h.record(6, h.NEW))], [], [], None, NOT_REPORTED, False,
        row(h.NEW)),
    "site not reported, planning parked": (
        [h.read("gannet", projects=())], [h.record(6, h.PARKED)], [], "parked", NOT_REPORTED, False, row(h.PARKED)),
}


@pytest.mark.parametrize("name", PAIRS)
def test_pairs_of_sources(name):
    machines, planning, unread, *expected = PAIRS[name]
    got = issue_of(h.lane(6), *machines, planning=planning, unread=unread)
    assert [got[key] for key in ("status", "not_known", "past", "phases")] == expected


def notice(kind, why, machine=None, past=False):
    return {"kind": kind, "site": "harbor", "issue": "Issue-6", "machine": machine, "past": past, "why": why}


def test_notices():
    def notices(*machines, planning, unread=()):
        return value(h.lane(6), *machines, planning=planning, unread=unread)["notices"]

    mine, other = h.record(6, logged(A, C)), h.record(6, logged(A, B))  # the later one counts
    held = h.read("gannet", h.record(6, logged(A, C), h.STUCK))
    assert notices(h.read("gannet", mine), planning=[other]) == [notice("conflict", PARTED)]
    assert notices(h.read("gannet"), h.old("plover", other), planning=[mine]) == [
        notice("conflict", PARTED, "plover", True)]
    assert notices(h.read("gannet"), planning=[h.record(6, stuck=h.STUCK)]) == [notice("left_over", None)]
    assert notices(h.read("gannet", mine), planning=[h.record(6, logged(A), h.STUCK)]) == [
        notice("unused_stuck", OLDER)]
    assert notices(held, planning=[h.record(6, logged(A, C), h.QUESTION)]) == [notice("unused_stuck", SAME_LOG)]
    assert notices(held, planning=[h.record(6, logged(A, B), h.QUESTION)]) == [
        notice("conflict", PARTED), notice("unused_stuck", PARTED)]
    assert notices(held, planning=[h.record(6, logged(A), h.STUCK)]) == []
    assert notices(h.read("gannet"), planning=[h.record(6, None, h.STUCK)], unread=[UNREAD]) == [
        notice("unused_stuck", NOT_READ)]


# --- a build's own reads ----------------------------------------------------------------------


def config_of(copy):
    return load_config(copy / "gantry.sample.toml")


def build(copy):
    config = config_of(copy)
    return build_all(config, samples=copy, now=h.NOW), config


def read(copy, before=lambda: None):
    """(the build's result, read_lanes' inputs) for a samples copy; `before` runs between the two."""
    result, config = build(copy)
    before()
    return result, lb.read_lanes(result, config, result.sites, h.NOW)


def value_of(result, got):
    return lb.lane_value(got, roots=result.roots, pages=tuple(result.pages), **PAGE)


def write_plan(copy, *lanes):
    """A lane plan: (name, machine, sites, issues) for each lane."""
    text = "lane_plan_version = 1\n" + "".join(
        f"\n[[lane]]\nname = {json.dumps(name)}\nmachine = {json.dumps(machine)}\nsites = {json.dumps(sites)}\n"
        f"issues = {json.dumps(issues)}\n" for name, machine, sites, issues in lanes)
    (copy / "lane-plan.toml").write_bytes(text.encode("utf-8"))


def edit_snapshot(copy, change, machine="gannet"):
    path = copy / "live" / f"{machine}.json"
    data = json.loads(path.read_bytes())
    change(data)
    path.write_bytes(json.dumps(data).encode("utf-8"))


def empty_machines(copy):
    """gannet says it holds no issue; the other two give nothing."""
    edit_snapshot(copy, lambda data: data.update(sessions=[], issues=[], not_read=[], dependencies=[]))
    (copy / "live" / "tern.json").unlink()


def folder_is_gone(copy):
    shutil.rmtree(copy / "quarry")


def folder_is_a_file(copy):
    shutil.rmtree(copy / "quarry")
    (copy / "quarry").write_bytes(b"no folder\n")


def no_devdoc_dir(copy):
    replace_bytes(copy / "devagent" / "config.toml", 'devdoc_dir = "../quarry"\n', "")


def issue_is_a_link(copy):
    os.rename(copy / "quarry" / "Issue-3", copy / "quarry" / "elsewhere")
    symlink("elsewhere", copy / "quarry" / "Issue-3", directory=True)


def checklist_is_not_utf8(copy):
    (copy / "quarry" / "Issue-3" / "checklist.md").write_bytes(b"\xff\n")


def stuck_is_a_link(copy):
    (copy / "quarry" / "Issue-3" / "checklist.md").unlink()
    symlink("elsewhere", copy / "quarry" / "Issue-3" / "STUCK")


@pytest.mark.parametrize("damage, why", [
    (folder_is_gone, "devagent records not read: planning directory does not exist"),
    (folder_is_a_file, "devagent records not read: planning directory is not a directory"),
    (no_devdoc_dir, "devagent records not read: portfolio JSON out of date or disagreeing with Gantry: "),
    (issue_is_a_link, "issue folder is a link"),
    (checklist_is_not_utf8, "checklist.md is not valid UTF-8 at byte 0"),
    (stuck_is_a_link, "STUCK is a link"),
])
def test_records_that_were_not_read_are_not_new_work(tmp_path, damage, why):
    copy = copy_samples(tmp_path)
    empty_machines(copy)
    write_plan(copy, ("stone", "gannet", ["quarry"], ["Issue-3"]))
    damage(copy)
    got = value_of(*read(copy))["lanes"][0]["issues"][0]
    assert got["issue"] == "Issue-3" and got["not_known"].startswith(why)
    assert (got["status"], got["phases"]) == (None, unknown(got["not_known"]))
    assert str(tmp_path) not in got["not_known"]


@pytest.mark.parametrize("after", [False, True])
def test_a_folder_that_is_gone_is_no_unread_record(tmp_path, after):
    copy = copy_samples(tmp_path)
    empty_machines(copy)
    write_plan(copy, ("stone", "gannet", ["quarry"], ["Issue-3"]))

    def remove():
        shutil.rmtree(copy / "quarry" / "Issue-3")

    if not after:
        remove()
    got = value_of(*read(copy, remove if after else lambda: None))["lanes"][0]["issues"][0]
    assert (got["issue"], got["not_known"], got["phases"]) == ("Issue-3", None, None)
    assert got["status"] is not None


def spy(monkeypatch, name):
    """The paths that devagent_records passes to its function `name` from now on."""
    asked = []
    spy_on(monkeypatch, dr, name, before=lambda roots, path, **kw: asked.append(Path(path)))
    return asked


def test_only_three_groups_are_read_again(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    empty_machines(copy)
    write_plan(copy, ("cranes", "gannet", ["harbor"], ["Issue-7", "Issue-99"]))
    edit_snapshot(copy, lambda data: data.update(
        sessions=[{"state": "idle", "site": "harbor", "issue": "Issue-12"}],
        issues=[{"site": "harbor", "issue": "Issue-15", "checklist": h.OPEN, "stuck": None}],
        not_read=[{"part": "checklist", "site": "quarry", "issue": "Issue-5", "reason": "a reason"}]))
    result, config = build(copy)
    # A STUCK that the portfolio JSON documents may be listed only: the build did not open it.
    issues = result.records["harbor"].issues
    issues["Issue-14"] = replace(issues["Issue-14"], stuck=dr.Record(dr.LISTED, None, None))
    opened = spy(monkeypatch, "read_bytes_confined")
    lb.read_lanes(result, config, result.sites, h.NOW)
    groups = {
        "in a lane": ["harbor/Issue-7"],
        "named by a snapshot": ["harbor/Issue-12", "harbor/Issue-15", "quarry/Issue-5"],
        "with a STUCK": ["harbor/Issue-13", "harbor/Issue-14", "harbor/Issue-16", "quarry/Issue-20", "quarry/Issue-9"],
    }
    expected = [copy / folder / name for folders in groups.values() for folder in folders
                for name in ("checklist.md", "STUCK") if (copy / folder / name).exists()]
    assert len(expected) == 14
    assert sorted(opened) == sorted(expected)
    for folder in ("harbor/Issue-6", "quarry/Issue-3", "lighthouse/Issue-9"):  # in no group
        assert (copy / folder / "checklist.md").exists()


# --- the planning side, read apart from the machines (#290) ------------------------------------


def both_ways(result, config, machines=None, last_read=None):
    """The planning side read for these machines alone, and read for whatever a machine may name later."""
    if machines is None:
        machines = lb.read_machines(config, result.roots, [site.name for site in result.sites], h.NOW, answers=None)
    some = lb.read_planning(result, config, result.sites, h.NOW, machines)
    every = lb.read_planning(result, config, result.sites, h.NOW, None)
    made = [lb.lane_inputs(planning, config, result.roots, h.NOW, machines, health_answers=None,
                           last_read=last_read or {}, last_with_sessions={}, heard_since=None)
            for planning in (some, every)]
    return some, every, made


def stuck_is_listed(copy):
    """Nothing on disk: the test marks quarry's Issue-20 as listed only, in the build's records."""


@pytest.mark.parametrize("change", [
    lambda copy: None, folder_is_a_file, folder_is_gone, no_devdoc_dir, issue_is_a_link, checklist_is_not_utf8,
    stuck_is_listed,
], ids=["sample", "folder_is_a_file", "folder_is_gone", "no_devdoc_dir", "issue_is_a_link", "not_utf8", "listed"])
def test_all_folders_read_decides_the_same(tmp_path, change):
    copy = copy_samples(tmp_path)
    write_plan(copy, ("stone", "gannet", ["quarry"], ["Issue-3", "Issue-9"]),
               ("cranes", "tern", ["harbor"], ["Issue-6"]), ("whole", "plover", ["lighthouse"], []))
    edit_snapshot(copy, lambda data: data["not_read"].append(
        {"part": "checklist", "site": "quarry", "issue": "Issue-5", "reason": "a reason"}))
    change(copy)
    result, config = build(copy)
    if change is stuck_is_listed:
        issues = result.records["quarry"].issues
        issues["Issue-20"] = replace(issues["Issue-20"], stuck=dr.Record(dr.LISTED, None, "a reason"))
    some, every, (first, second) = both_ways(result, config)
    assert first == replace(second, planning=first.planning)
    assert value_of(result, first) == value_of(result, second)
    assert len(every.records.issues) > len(some.records.issues)


def test_the_last_snapshot_read_names_issues_too(tmp_path):
    """A machine that gives none now: the planning copy still stands beside the last one read from it."""
    copy = copy_samples(tmp_path)
    write_plan(copy, ("stone", "gannet", ["quarry"], ["Issue-9"]))
    result, config = build(copy)
    machines = {name: h.missing(name) for name in config.machines}
    last = {"gannet": h.snapshot("gannet", h.record(6, logged(A)))}
    some, every, made = both_ways(result, config, machines, last)
    assert ("harbor", "Issue-6") not in {(one.site, one.issue) for one in some.records.issues}
    record = made[1].records["harbor", "Issue-6"]
    assert {None, "gannet"} == {record.source.machine, *(copy.source.machine for copy in record.unused)}
    assert made[1].last_read == last


def nested():
    """harbor: a finished leaf and an open one in a row that waits for the row after it; a leaf with no issue."""
    return h.site(
        hp.node("Quay", h.leaf(1), h.leaf(2, "x"), h.leaf(3, "P", depends_on=["Issue-1", "quarry:Issue-9", "a:b:c"]),
                issue="Issue-10", depends_on=["Issue-11", "Issue-10"]),
        hp.node("Yard", h.leaf(4, "~"), h.leaf(5, "?"), hp.node("no issue"), issue="Issue-11", glyph="~"),
        hp.node("Closed", h.leaf(6), issue="Issue-12", glyph="x", depends_on=["Issue-4"]),
        h.leaf(7, depends_on="Issue-12"))


@pytest.mark.parametrize("lanes", [
    [h.lane(1, 2, 3, 4), h.lane(5, 6, 7, 99, title="more")],
    [h.lane(title="whole"), h.lane(h.held(3), 1, title="part", sites=("harbor", "quarry"))],
], ids=["issues", "whole-project"])
def test_reduced_sites_decide_the_same(lanes):
    full = nested()
    assert len(full.rows) == 3 and any(row.meta.get("depends_on") for row in full.rows)
    small = lb.plain_site(full)
    assert small != full and {field: getattr(small, field) for field in ("links", "held_out", "report")} == {
        "links": (), "held_out": (), "report": ()}
    machines = [h.read("gannet", h.record(1), h.session("working", 4), waits=[(5, "Issue-7", "Issue-10")])]
    whole, reduced = (h.decide(lanes, *machines, sites={"harbor": site}) for site in (full, small))
    assert whole == reduced
    assert any(issue.waits_for for lane in whole.lanes for issue in lane.issues)


def test_key_on_reads_every_folder(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    empty_machines(copy)
    result, config = build(copy)
    opened = spy(monkeypatch, "read_bytes_confined")
    got = lb.read_planning(result, config, result.sites, h.NOW, None)
    names = {(site, issue) for site, records in result.records.items() for issue in records.issues}
    assert {("harbor", "Issue-6"), ("quarry", "Issue-3"), ("lighthouse", "Issue-9")} <= names
    assert {(one.site, one.issue) for one in got.records.issues} == names
    folders = {(path.parent.parent.name, path.parent.name) for path in opened}
    held = {key for key in names if any((copy.joinpath(*key) / name).exists() for name in ("checklist.md", "STUCK"))}
    assert folders == held


@pytest.mark.parametrize("change", ["folder", "checklist"])
def test_a_folder_that_changes_during_the_read(tmp_path, change):
    copy = copy_samples(tmp_path)
    result, config = build(copy)
    folder = copy / "quarry" / "Issue-20"
    assert (folder / "checklist.md").exists() and (folder / "STUCK").exists()
    if change == "folder":
        shutil.rmtree(folder)
    else:
        (folder / "checklist.md").unlink()
        (folder / "checklist.md").mkdir()
    got = lb.read_planning(result, config, result.sites, h.NOW, None).records
    kept = [one for one in got.issues if (one.site, one.issue) == ("quarry", "Issue-20")]
    unread = [one.part for one in got.not_read if (one.site, one.issue) == ("quarry", "Issue-20")]
    if change == "folder":
        assert kept == [] and unread == []  # as a folder that was never there
    else:
        assert [(one.checklist, bool(one.stuck)) for one in kept] == [(None, True)] and unread == ["checklist"]


def test_a_build_reads_every_issue_folder_only_with_the_key(tmp_path):
    copy = copy_samples(tmp_path)
    without = read(copy)[1].planning.records
    append_bytes(copy / "gantry.sample.toml", "\n[serve]\nlive_pages = true\n")
    result, got = read(copy)
    assert got.planning == lb.read_planning(result, config_of(copy), result.sites, got.reference, None)
    assert len(without.issues) < len(got.planning.records.issues)


def test_a_key_that_is_no_issue_here_stops_nothing(tmp_path):
    copy = copy_samples(tmp_path)
    empty_machines(copy)
    write_plan(copy, ("stone", "gannet", ["quarry"], ["Issue-3", "Issue-9"]))
    folder_is_a_file(copy)
    edit_snapshot(copy, lambda data: data.update(
        sessions=[{"state": "idle", "site": "quarry"}],
        not_read=[{"part": "checklist", "site": "ferry", "issue": "Issue-2", "reason": "a reason"},
                  {"part": "state", "site": "quarry", "reason": "a reason"}]))
    got = value_of(*read(copy))
    assert [(issue["issue"], bool(issue["not_known"])) for issue in got["lanes"][0]["issues"]] == [
        ("Issue-3", True), ("Issue-9", True)]
    assert got["machines"][0]["not_read"] == [
        {"part": "checklist", "reason": "a reason", "site": "ferry", "issue": "Issue-2"},
        {"part": "state", "reason": "a reason", "site": "quarry", "issue": None}]


def test_an_id_from_a_snapshot_is_never_a_path(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    empty_machines(copy)
    odd = "../quarry/Issue-20"
    assert (copy / "harbor" / odd / "STUCK").exists()
    edit_snapshot(copy, lambda data: data.update(
        issues=[{"site": "harbor", "issue": odd, "checklist": h.OPEN, "stuck": None}]))
    asked = []
    _, got = read(copy, lambda: asked.extend(spy(monkeypatch, name) for name in ("read_bytes_confined",
                                                                                 "list_confined")))
    assert ("harbor", odd) in got.records
    assert all(asked) and not [path for paths in asked for path in paths if ".." in path.parts]


def test_no_lane_plan_reads_nothing(tmp_path):
    copy = copy_samples(tmp_path)
    replace_bytes(copy / "gantry.sample.toml", 'lane_plan = "lane-plan.toml"\n', "")
    assert lb.read_lanes(None, config_of(copy), None, None) is None


@pytest.mark.parametrize("text, says", [(None, "lane plan"), ("[[lane]\n", "TOML")])
def test_a_lane_plan_that_cannot_be_read(tmp_path, text, says):
    copy = copy_samples(tmp_path)
    if text is None:
        (copy / "lane-plan.toml").unlink()
    else:
        (copy / "lane-plan.toml").write_bytes(text.encode("utf-8"))
    result, got = read(copy)
    assert [problem.kind for problem in got.plan.problems] == [PLAN_UNREADABLE]
    made = value_of(result, got)
    assert made["lanes"] == [] and len(made["problems"]) == 1
    assert made["problems"][0]["where"] is None and says in made["problems"][0]["message"]
    assert [machine["kind"] for machine in made["machines"]] == ["in_part", "old", "never"]
    assert len(made["sessions"]) == 7


# --- text -------------------------------------------------------------------------------------


def test_no_root_path_in_the_value(tmp_path):
    copy = copy_samples(tmp_path)
    folder_is_a_file(copy)
    planted = str(copy / "harbor")

    def plant(data):
        data["sessions"][0].update(name=f"in {planted}", waiting_for=f"a file of {planted}")
        data["not_read"][0]["reason"] = f"{planted} was busy"

    edit_snapshot(copy, plant)
    result, got = read(copy)
    paths = {str(path) for root in result.roots.roots for path in (root.path, root.given)}
    assert planted in paths
    made = value_of(result, got)
    text = json.dumps(made, ensure_ascii=False)
    assert not [path for path in paths if path in text or json.dumps(path)[1:-1] in text]
    session = made["lanes"][0]["sessions"][0]
    assert (session["name"], session["waiting_for"]) == ("in devdoc_dir of harbor", "a file of devdoc_dir of harbor")
    assert made["machines"][0]["not_read"][0]["reason"] == "devdoc_dir of harbor was busy"
    assert any(issue["not_known"] for lane in made["lanes"] for issue in lane["issues"] if issue["site"] == "quarry")


def test_a_link_is_not_rewritten():
    path = PurePath("/" + "harbor")  # a planning directory at the top of a container
    root = Root(path, path, "devdoc_dir", "directory", False, "harbor")
    lane = lane_of(h.lane(6), h.read("gannet", h.session("working", 6, name=f"in {path}")), roots=Roots((root,)))
    assert lane["sessions"][0]["name"] == "in devdoc_dir of harbor"
    assert lane["issues"][0]["href"].startswith("sites/harbor.html#leaf-")


def test_a_lone_surrogate_is_escaped():
    kept = "a\u00a0b\u200dc\td"
    session = h.session("working", 6, name="x\udc80" + kept, waiting_for="\ud800y")
    got = value(h.lane(6), h.read("gannet", session, not_read=[("stuck", "z\udfff", "harbor", "Issue-9")]))
    json.dumps(got, ensure_ascii=False).encode("utf-8")
    shown = got["lanes"][0]["sessions"][0]
    assert (shown["name"], shown["waiting_for"]) == ("x\\udc80" + kept, "\\ud800y")
    assert got["machines"][0]["not_read"][0]["reason"] == "z\\udfff"


def question(tag):
    """A held question, with `tag` in every text of its own."""
    return (f"Kind:        question\nStep:        2 draft\nReason:      {tag}\nLast good:   1 pull\n"
            f"Created:     2026-01-20T09:00:00+00:00\n\n## Question\n\n{tag}\n\n## Impediment\n\n{tag}\n\n"
            f"## Options\n\n- `east` (recommended) {tag}\n- `west` {tag}\n\n## Evidence\n\n{tag}\n\n"
            f"## How to answer\n\n{tag}\n")


def test_private_text_is_left_out():
    private = "sealed words"
    said = h.session("working", 6, name="crane one", waiting_for="the tide", last_said=private)
    plain = h.stuck_text().replace("no crane", private)
    used = value(h.lane(6), h.read("gannet", said, h.record(6, logged(A, B), question(private))),
                 planning=[h.record(6, logged(A), plain)])
    past = value(h.lane(6), h.old("gannet", said, h.record(6, stuck=question(private))))
    left_over = value(h.lane(6), h.read("gannet"), planning=[h.record(6, stuck=question(private))])
    assert [got["lanes"][0]["issues"][0]["stuck"] for got in (used, past, left_over)] == ["question", "question", None]
    assert past["lanes"][0]["issues"][0]["past"]
    assert [one["kind"] for got in (used, left_over) for one in got["notices"]] == ["unused_stuck", "left_over"]
    for got in (used, past, left_over):
        assert private not in json.dumps(got)
    for got in (used, past):
        assert "crane one" in json.dumps(got) and "the tide" in json.dumps(got)
