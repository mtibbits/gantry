"""The lane board's page (#288): gantry/views/lanes.py, drawn from values that gantry/lane_board.py made.

docs/lane-board.md, "The page", states the words. The script's own tests are in test_lanes_script.py.
"""

import ast
import copy
import json
import re
from dataclasses import replace

import helpers_lanes as h
import pytest
from helpers_docs import markdown_text, section
from page_safety import HOSTILE, assert_no_external_resources, assert_page_safe
from test_lane_board import DOC, STANDS, UNREAD, full_value, full_value_with_health, value
from test_leaf_pane import blocks, decls, media, rule, selectors
from test_leafbox import page_style
from test_samples import ROOT
from test_worksite_page import by_id, find, text_of, tree
from test_worksite_print import strip_comments

from gantry import lane_board as lb
from gantry import lane_states
from gantry.lane_plan import LaneProblem
from gantry.live_snapshot import BY_SERVER, STATES
from gantry.views import lanes as view

TEMPLATE = ROOT / "gantry" / "templates" / "lanes.html"
AT, LONG_AT = "2026-01-20 11:59 UTC", "2026-01-20 03:00 UTC"  # h.TAKEN and h.LONG_AGO
AGE, LONG_AGE = "60 seconds before the sample's time", "9 hours before the sample's time"
SESSIONS_UNREAD = ("sessions", "a reason")

pytestmark = pytest.mark.verifies("gantry:FR-35")


def draw(*args, **parts):
    return tree(view.render_lanes(value(*args, **parts)))


def said(t, tag, classes, within):
    """The text of the one element with this tag and classes, without what is hidden in it; None when there is none."""
    found = find(t, tag, classes, within=within)
    if not found:
        return None
    (one,) = found
    text = text_of(t, one)
    for i in find(t, None, ["gone"], within=one):
        text = text.replace(text_of(t, i), "", 1)
    return text


def row(t, lane=0, block="now"):
    """(state word, reason, second line) of a lane's row."""
    (at,) = find(t, "div", [block], within=by_id(t, f"lane-{lane}"))
    word, why = said(t, "b", ["word"], at), said(t, "p", ["why"], at)
    assert why.startswith(word + " ")
    return word, why[len(word) + 1:], said(t, "p", ["more"], at) or ""


def machine_line(t, n=0):
    return text_of(t, by_id(t, f"machine-{n}"))


def box(t, n=0, lane=0):
    """{part of the box: its text}; `phases` is the phase row's tooltip."""
    at = find(t, "div", ["box"], within=by_id(t, f"lane-{lane}"))[n]
    phases = find(t, "title", within=at)
    return {
        "id": said(t, "span", ["id"], at), "next": said(t, "span", ["next"], at),
        "title": said(t, "p", ["name"], at), "status": said(t, "span", ["status"], at),
        "facts": said(t, "p", ["facts"], at), "phases": text_of(t, phases[0]) if phases else None,
        "href": next((t.elements[i]["attrs"]["href"] for i in find(t, "a", within=at)), None)}


def with_notes(lane, *notes):
    return replace(lane, issues=tuple(replace(issue, note=note)
                                      for issue, note in zip(lane.issues, notes, strict=True)))


def sheet():
    """The template's own rules, with no comment."""
    return blocks(re.sub(r"\{\{[A-Z_]+\}\}", "", strip_comments(page_style(TEMPLATE.read_text(encoding="utf-8")))))


# --- the states -------------------------------------------------------------------------------

STATE_ROWS = {
    "unknown": ("unknown", "tern gives no current snapshot: a reason",
                "What it was doing is not known: tern was never heard from."),
    "needs_you": ("needs you", "Issue-6 holds a question for you", "since 2026-01-20 09:00 UTC"),
    "working": ("working", "a session is working on Issue-7", f"since {LONG_AT}"),
    "waiting": ("waiting", "Issue-8 waits at its merge step (rule 16)", "since 2026-01-20 11:51 UTC"),
    "idle": ("idle", "no session is working, and Issue-9 could start", ""),
    "blocked": ("blocked", "every open issue is held back", ""),
    "empty": ("empty", "the lane has no open issue", ""),
}


def test_each_state_in_words():
    got = full_value()
    t = tree(view.render_lanes(got))
    assert STATE_ROWS.keys() == set(lane_states.STATES) == view.STATE_WORDS.keys()
    assert {lane["state"]: row(t, n) for n, lane in enumerate(got["lanes"])} == STATE_ROWS
    names = [text_of(t, i) for i in find(t, "h2", ["lane-name"])]
    assert names == [f"{lane['name']} on {lane['machine']}" for lane in got["lanes"]]


UNKNOWN_WHY = "gannet gives no current snapshot: a reason"
SOURCE_ROWS = {
    "current": (f"gannet: snapshot taken {AT}, {AGE}", ("idle", "no session is working, and Issue-6 could start", "")),
    "in_part": (f"gannet: snapshot taken {AT}, {AGE}, read in part; not read: stuck harbor Issue-9: it changed",
                ("idle", "no session is working, and Issue-6 could start", "")),
    "old": (f"gannet: old snapshot, taken {LONG_AT}, {LONG_AGE}",
            ("unknown", UNKNOWN_WHY, f"Last heard from gannet at {LONG_AT}: no session was on its issues.")),
    "last_read": (f"gannet: no snapshot now (a reason); the last one read was taken {LONG_AT}, {LONG_AGE}",
                  ("unknown", UNKNOWN_WHY, f"Last heard from gannet at {LONG_AT}: no session was on its issues.")),
    "never": ("gannet: no snapshot (a reason)",
              ("unknown", UNKNOWN_WHY, "What it was doing is not known: gannet was never heard from.")),
    "by_server": ("gannet: not read by a build",
                  ("not read by a build", "only the server reads gannet; the issues and phases are the planning copy's",
                   "")),
}


def test_each_source_in_words():
    assert SOURCE_ROWS.keys() == set(lb.KINDS) == view.MACHINE_WORDS.keys()
    seen = set()
    for machine, last, kind, taken_at, reason, _ in STANDS:
        if reason == BY_SERVER and kind == "last_read":
            continue  # the same words with another reason
        t = draw(h.lane(6), machine, last_read=[last] if last else [])
        assert (machine_line(t), row(t)) == SOURCE_ROWS[kind], kind
        seen.add(kind)
    assert seen == set(lb.KINDS)


def test_an_old_machines_sessions_were_not_read():
    t = draw(h.lane(6), h.old("gannet", not_read=[SESSIONS_UNREAD]))
    assert row(t)[2] == f"Last heard from gannet at {LONG_AT}: its sessions could not be read."


@pytest.mark.parametrize("state, doing", [
    ("working", "working"), ("waiting_on_job", "waiting for its own background job"),
    ("needs_operator", "waiting for you"), ("idle", "idle"), ("unknown", "in a state that is not known")])
def test_what_an_old_machine_was_doing(state, doing):
    t = draw(h.lane(6, 7), h.old("gannet", h.session(state, 6), h.session("idle", 7)))
    told = row(t)[2]
    assert told.startswith(f"Last heard from gannet at {LONG_AT}: ")
    assert f"a session was {doing} on Issue-6" in told and "a session was idle on Issue-7" in told
    assert view.SESSION_WORDS.keys() == set(STATES)


def test_sessions_read_in_part():
    t = draw(h.lane(6), h.read("gannet", h.session("working", 6), not_read=[SESSIONS_UNREAD]))
    assert row(t) == ("unknown", "gannet could not read its sessions: a reason",
                      "gannet's sessions were read in part: a session is working on Issue-6.")
    t = draw(h.lane(6), h.read("gannet", not_read=[SESSIONS_UNREAD]),
             last_read=[h.snapshot("gannet", h.session("idle", 6), taken_at=h.LONG_AGO)])
    assert row(t) == ("unknown", "gannet could not read its sessions: a reason",
                      "gannet's sessions were read in part: a session was idle on Issue-6.")
    t = draw(h.lane(6), h.read("gannet", not_read=[SESSIONS_UNREAD]))
    assert row(t) == ("unknown", "gannet could not read its sessions: a reason", "")
    # Another part that was not read says nothing about the sessions.
    unread = ("checklist", "a reason", "harbor", "Issue-9")
    t = draw(h.lane(6), h.read("gannet", h.session("working", 6), not_read=[unread]))
    assert row(t) == ("working", "a session is working on Issue-6", f"since {LONG_AT}")


@pytest.mark.parametrize("own, last, told", [
    (h.old("gannet", h.session("idle", 6)), None,
     f" Last heard from gannet at {LONG_AT}: a session was idle on Issue-6."),
    (h.missing("gannet"), h.snapshot("gannet", taken_at=h.LONG_AGO),
     f" Last heard from gannet at {LONG_AT}: no session was on its issues."),
    (h.missing("gannet"), None, " What it was doing is not known: gannet was never heard from."),
    (h.missing("gannet", BY_SERVER), None, ""),
])
def test_a_state_from_another_machine_is_kept(own, last, told):
    t = draw(h.lane(6), own, h.read("plover", h.session("working", 6)), last_read=[last] if last else [])
    assert row(t) == ("working", "a session is working on Issue-6 (on plover)",
                      f"since {LONG_AT}. gannet has no current snapshot.{told}")


def test_unknown_from_another_machine_keeps_its_reason():
    """The lane's own machine is one that only the server reads, but the state does not come from it."""
    t = draw(h.lane(6), h.missing("gannet", BY_SERVER), h.read("plover", h.session("unknown", 6, name="crane")))
    word, why, _ = row(t)
    assert word == "unknown" and "crane" in why and "(on plover)" in why


def test_an_unknown_lane_counts_no_needs():
    stuck = [h.record(n, stuck=h.QUESTION) for n in (6, 7)]
    got = value(h.lane(6, 7), h.missing("gannet"), planning=stuck)
    assert (got["lanes"][0]["state"], got["lanes"][0]["needs"]) == ("unknown", 2)
    assert row(tree(view.render_lanes(got)))[2] == "What it was doing is not known: gannet was never heard from."


def test_needs_you_second_line():
    asks, unsaid = h.session("needs_operator", 6), h.session("needs_operator", 6, since=None)
    assert row(draw(h.lane(6), h.read("gannet", asks)))[2] == f"since {LONG_AT}"
    assert row(draw(h.lane(6), h.read("gannet", unsaid)))[2] == ""
    two = [h.record(7, stuck=h.STUCK), h.record(8, stuck=h.STUCK)]
    got = value(h.lane(6, 7, 8), h.read("gannet", *two, asks))
    assert got["lanes"][0]["needs"] == 3
    assert row(tree(view.render_lanes(got)))[2].endswith("; 2 more")
    lane = got["lanes"][0]
    lane["since"], lane["needs"] = None, 2
    assert row(tree(view.render_lanes(got)))[2] == "1 more"


def test_no_state_by_color_alone():
    t = tree(view.render_lanes(full_value()))
    assert len({row(t, n)[0] for n in range(7)}) == 7
    rules = sheet()
    assert "solid" in rule(rules, ".l-needs_you::before")["border-left"]
    assert "dotted" in rule(rules, ".l-unknown::before")["border-left"]
    assert rule(rules, ".l-needs_you .word")["text-transform"] == "uppercase"
    for state in ("idle", "blocked"):
        assert rule(rules, f".l-{state} .word")["text-decoration"] == "underline"
    for state in ("working", "waiting", "empty"):
        assert rule(rules, f".l-{state} .word")["color"] == "var(--muted)"


def test_only_these_are_loud():
    filled = {s for prelude, body in sheet() if not prelude.startswith("@") and "background" in decls(body)
              for s in selectors(prelude) if ".l-" in s}
    assert filled == {".l-needs_you .word", ".l-stopped .word"}


def test_late_resets_every_state():
    """A state's class stands on the block that says the state, so nothing of it is left when the late one is shown."""
    got = full_value()
    t = tree(view.render_lanes(got))
    marked = [el for el in t.elements if any(c.startswith("l-") for c in el["classes"])]
    assert marked and all({"now", "late"} & set(el["classes"]) for el in marked)
    late = [el["classes"] for el in marked if "late" in el["classes"]]
    assert late and all(classes == ["late", "l-unknown", "gone"] for classes in late)


def test_the_words_for_a_snapshot_that_gets_old():
    fresh = [h.read("gannet", h.record(6, stuck=h.QUESTION), taken_at=h.NOW), h.read("plover", h.session("working", 6))]
    got = value(h.lane(6), *fresh)
    assert got["lanes"][0]["rests_on"] == ["gannet", "plover"]
    assert row(tree(view.render_lanes(got)), block="late") == (
        "unknown", "a snapshot that the state rests on is no longer current: gannet, plover",
        "Before that: needs you: Issue-6 holds a question for you")
    # Its own machine gives no state here, so that machine's age changes only one line.
    t = draw(h.lane(6), h.read("gannet", not_read=[SESSIONS_UNREAD]), h.read("plover", h.session("working", 6)))
    (own,) = find(t, "span", ["own-late", "gone"])
    assert text_of(t, own).strip() == t.elements[own]["attrs"]["title"] == "gannet's snapshot is no longer current."
    # Nothing can go late when no machine it rests on is current.
    t = draw(h.lane(6), h.old("gannet"))
    assert not find(t, "div", ["late"]) and not find(t, "span", ["own-late"])


# --- the boxes --------------------------------------------------------------------------------


def test_boxes():
    records = [h.record(1, h.NEW), h.record(2, h.OPEN, h.QUESTION), h.record(3, h.PARKED, h.STUCK), h.record(4)]
    lane = with_notes(h.lane(1, 2, 3, 4), "Ask first.", None, None, None)
    got = value(lane, h.read("gannet", *records, waits=[(3, "Issue-1", "no crane at all")]),
                h.read("plover", not_read=[("dependencies", "a reason", "harbor")]))
    key = got["lanes"][0]["issues"][0]["href"]
    t = tree(view.render_lanes(got))
    assert box(t, 0) == {
        "id": "Issue-1", "next": "next", "title": "Work Issue-1", "status": "new", "href": key,
        "facts": "plover's list of dependencies was not read; Ask first.",
        "phases": "phases: plan current; implement, check, merge, wrap up not in this workflow"}
    assert [box(t, n)["status"] for n in range(1, 4)] == ["holds a question", "stuck", "in progress"]
    assert [text_of(t, i) for i in find(t, "span", ["status", "stuck"])] == ["holds a question", "stuck"]
    assert [box(t, n)["next"] for n in range(1, 4)] == [None] * 3
    assert box(t, 2)["facts"] == "waits for Issue-1, no crane at all"
    assert box(t, 3)["facts"] == ""
    assert box(draw(h.lane(1), h.read("gannet", h.record(1, h.PARKED))))["status"] == "parked"


def test_why_a_box_has_no_link():
    lane = h.lane(7, h.held(1, "quarry"), h.held(1, "orchard"), sites=("harbor", "quarry", "orchard"))
    sites = {"harbor": h.site(h.leaf(6)), "orchard": h.site(h.leaf(1), site_name="orchard")}
    t = draw(lane, h.read("gannet", projects=("harbor", "quarry", "orchard")), sites=sites)
    found = [box(t, n) for n in range(3)]
    assert [(one["id"], one["href"], one["facts"]) for one in found] == [
        ("harbor:Issue-7", None, "no leaf, so no link"), ("quarry:Issue-1", None, "its site is not built, so no link"),
        ("orchard:Issue-1", None, "its site has no page, so no link")]
    assert view.NO_LINK_WORDS.keys() == set(lb.NO_LINKS)


UNKNOWN_NAME = h.checklist("  pull", "  brandnew")


@pytest.mark.parametrize("machine, status, following, fact", [
    (h.read("gannet", not_read=[UNREAD]), "status not known", None, "records not known: a reason"),
    (h.read("gannet", h.record(6, "")), "status not known", "next, but its status is not known",
     "phases not known: checklist.md has no step line"),
    (h.read("gannet", h.record(6, UNKNOWN_NAME)), "new", "next",
     "phases not known: step 1 has a name this Gantry does not know"),
])
def test_a_box_with_no_status(machine, status, following, fact):
    got = box(draw(h.lane(6), machine))
    assert (got["status"], got["next"], got["facts"]) == (status, following, fact)
    assert got["phases"] == "phases unknown: " + fact.split(": ", 1)[1]


def test_an_old_copy_is_said_once():
    old = h.old("plover", h.record(6, h.NEW))
    got = value(h.lane(6), h.read("gannet"), old)
    assert box(tree(view.render_lanes(got)))["facts"] == (
        "records not known: only an old snapshot of plover has them")
    got["lanes"][0]["issues"][0]["not_known"] = None
    assert box(tree(view.render_lanes(got)))["facts"] == "only an old copy of its records"


def line_shapes(t, lane=0):
    """For each line of boxes: its elements' classes in order."""
    return [[el["classes"][0] for el in t.elements if el["parent"] == line]
            for line in find(t, "div", ["line"], within=by_id(t, f"lane-{lane}"))]


@pytest.mark.parametrize("open_, held, shapes", [
    (2, 1, [["box", "box", "held", "box"]]),
    (6, 2, [["box"] * 6, ["held", "box", "box"]]),
    (0, 7, [["held"] + ["box"] * 6, ["box"]]),
    (3, 0, [["box"] * 3]),
    (6, 0, [["box"] * 6]),
    (7, 0, [["box"] * 6, ["box"]]),
])
def test_six_boxes_to_a_line_and_the_divider_before_the_first_held_back_issue(open_, held, shapes):
    lane = h.lane(*range(1, open_ + 1), *(h.held(n) for n in range(20, 20 + held)))
    t = draw(lane)
    assert line_shapes(t) == shapes
    assert [text_of(t, i) for i in find(t, "div", ["held"])] == ["held back"] * bool(held)


def test_no_open_issue():
    t = draw(h.lane(3), glyphs={3: "x"})
    assert not find(t, "div", ["box"])
    assert said(t, "p", ["none"], by_id(t, "lane-0")) == "no open issue"


def test_no_lane():
    t = draw([], problems=[lane_problem(None)])
    assert text_of(t, *find(t, "p", ["none"])) == "The lane plan gives no lane."
    assert not find(t, "section", ["lane"]) and items(t, "problems") == ["it cannot be read"]


# --- the arrows and the geometry --------------------------------------------------------------


def corner(top, place, held_at=None):
    """The top left of a lane's box, from the constants; `held_at` is the place of its first held-back box."""
    line, column = divmod(place, view.PER_LINE)
    shifted = held_at is not None and held_at <= place and held_at // view.PER_LINE == line
    return (view.HEAD + column * (view.BOX + view.GAP) + shifted * view.DIVIDER,
            top + line * view.LINE + (view.LINE - view.BOX_HIGH) // 2)


def ends(t):
    """[(x1, y1, x2, y2)] of the arrows."""
    paths = [t.elements[i]["attrs"]["d"] for i in find(t, "path", ["wait"])]
    return [tuple(float(n) for n in (*re.findall(r"[\d.]+", d)[:2], *re.findall(r"[\d.]+", d)[-2:])) for d in paths]


def test_an_arrow_runs_from_the_issue_to_the_one_that_waits():
    lanes = [h.lane(1, 2, title="a"), h.lane(*range(10, 17), h.held(17), title="b"), h.lane(30, title="c")]
    waits = [(2, "Issue-1", "Issue-17", "no crane at all"), (30, "Issue-2"), (16, "Issue-30")]
    second, third = view.LINE + view.RULE, 3 * view.LINE + 2 * view.RULE
    ones = {2: corner(0, 1), 17: corner(second, 7, 7), 30: corner(third, 0), 16: corner(second, 6, 7)}
    half, high = view.BOX / 2, view.BOX_HIGH
    t = draw(lanes, h.read("gannet", waits=waits))
    assert ends(t) == [
        (ones[17][0] + half, ones[17][1], ones[2][0] + half, ones[2][1] + high),  # upwards
        (ones[30][0] + half, ones[30][1], ones[16][0] + half, ones[16][1] + high),
        (ones[2][0] + half, ones[2][1] + high, ones[30][0] + half, ones[30][1])]  # downwards
    (svg,) = find(t, "svg", ["arrows"])
    assert t.elements[svg]["attrs"]["viewbox"] == f"0 0 {view.WIDTH} {third + view.LINE + view.RULE}"
    assert box(t, 1)["facts"] == "waits for Issue-1, Issue-17, no crane at all"


def test_an_arrow_to_a_line_after_the_divider():
    """Only the line that has the divider is moved by it."""
    lanes = [h.lane(1, title="a"), h.lane(2, *(h.held(n) for n in range(10, 17)), title="b")]
    t = draw(lanes, h.read("gannet", waits=[(16, "Issue-1")]))
    ((_, _, x, y),) = ends(t)
    left, top = corner(view.LINE + view.RULE, 7, 1)
    assert (x, y) == (left + view.BOX / 2, top) and left == view.HEAD + view.BOX + view.GAP


def test_no_arrow_without_a_wait_on_another_lane():
    lanes = [h.lane(1, 2, title="a"), h.lane(3, title="b")]
    t = draw(lanes, h.read("gannet", waits=[(2, "Issue-1", "Issue-3")]), glyphs={3: "x"})
    assert not find(t, "svg", ["arrows"])


def points(d):
    """Points along an arrow, close enough together that none can cross a box between two of them."""
    parts, at, found = re.findall(r"([MCV])([^MCV]+)", d), None, []
    for kind, numbers in parts:
        n = [float(one) for one in re.findall(r"-?[\d.]+", numbers)]
        steps = [k / 50 for k in range(51)]
        if kind == "V":
            found += [(at[0], at[1] + k * (n[0] - at[1])) for k in steps]
        elif kind == "C":
            curve = [at, *zip(n[::2], n[1::2])]
            found += [tuple(sum(c * one[axis] for c, one in zip(((1 - k)**3, 3 * k * (1 - k)**2, 3 * k * k * (1 - k), k**3),
                                                                curve)) for axis in (0, 1)) for k in steps]
        at = (at[0], n[0]) if kind == "V" else tuple(n[-2:])
    return found


ROWS_BETWEEN = {"one box": [2], "a full line": range(2, 8), "two lines": range(2, 12),
                "a divider": [2, 3, h.held(4), h.held(5)], "a divider first": [h.held(2), h.held(3)], "no box": []}


@pytest.mark.parametrize("between", ROWS_BETWEEN.values(), ids=ROWS_BETWEEN)
@pytest.mark.parametrize("place", [0, 3, 5])
def test_an_arrow_is_never_hidden_by_a_lane_between(between, place):
    """Behind the box of another issue it would seem to start there."""
    ends_at = range(20, 26)
    lanes = [h.lane(*ends_at, title="a"), h.lane(*between, title="b"), h.lane(*range(30, 36), title="c")]
    t = draw(lanes, h.read("gannet", waits=[(30 + place, "Issue-20"), (20 + place, "Issue-35")]))
    count, tops = len(between), [0, view.LINE + view.RULE]
    held_at = next((n for n, one in enumerate(between) if not isinstance(one, int)), None)
    boxes = [corner(tops[1], n, held_at) for n in range(count)] or [corner(tops[1], 0)]  # the words "no open issue"
    paths = [t.elements[i]["attrs"]["d"] for i in find(t, "path", ["wait"])]
    assert len(paths) == 2
    for d in paths:
        for x, y in points(d):
            assert 0 < x < view.WIDTH
            assert not any(left - 1 < x < left + view.BOX + 1 and top < y < top + view.BOX_HIGH for left, top in boxes)
            assert not (x < view.HEAD - view.GAP), "behind the text of a lane"


def test_an_arrow_takes_the_short_way():
    """Past a lane with fewer boxes it goes on straight, and otherwise to a gap beside it."""
    lanes = [h.lane(*range(20, 26), title="a"), h.lane(1, title="b"), h.lane(*range(30, 36), title="c")]
    t = draw(lanes, h.read("gannet", waits=[(33, "Issue-23"), (31, "Issue-20")]))
    straight, beside = ({x for x, _ in points(t.elements[i]["attrs"]["d"])} for i in reversed(find(t, "path", ["wait"])))
    centre = corner(0, 3)[0] + view.BOX / 2
    assert max(abs(x - centre) for x in straight) <= 3
    assert min(beside) >= corner(0, 0)[0] + view.BOX / 2 and max(beside) <= corner(0, 1)[0] + view.BOX / 2


def test_an_arrow_passes_the_other_line_of_its_own_lanes():
    lanes = [h.lane(*range(1, 13), title="a"), h.lane(*range(20, 32), title="b")]
    t = draw(lanes, h.read("gannet", waits=[(26, "Issue-1")]))
    (d,) = (t.elements[i]["attrs"]["d"] for i in find(t, "path", ["wait"]))
    second = view.LINE * 2 + view.RULE
    boxes = [corner(0, n) for n in range(6, 12)] + [corner(second, n) for n in range(6)]
    assert re.findall("[A-Z]", d) == ["M", "C", "V", "C", "V", "C"]
    assert not any(left < x < left + view.BOX and top < y < top + view.BOX_HIGH for x, y in points(d) for left, top in boxes)


@pytest.mark.parametrize("count", [2, 3, 4, 6])
def test_arrows_that_share_a_gap_stand_apart(count):
    """From different issues, or a reader could not tell which goes where. Those from one issue may share a line."""
    first = range(1, count + 1)
    lanes = [*(h.lane(n, title=f"lane {n}") for n in first), h.lane(*range(10, 16), title="b"), h.lane(20, 21, 22, title="c")]
    t = draw(lanes, h.read("gannet", waits=[(21, *(f"Issue-{n}" for n in first)), (22, "Issue-1")]))
    top, passed = count * (view.LINE + view.RULE), {}
    for d in (t.elements[i]["attrs"]["d"] for i in find(t, "path", ["wait"])):
        (x,) = {x for x, y in points(d) if abs(y - top - view.LINE / 2) < 10}
        passed.setdefault(points(d)[0], set()).add(x)
    lines = sorted(x for ones in passed.values() for x in ones)
    gap = corner(top, 1)[0] - view.GAP / 2
    assert len(passed) == len(lines) == count and min(b - a for a, b in zip(lines, lines[1:])) > 1.4
    assert sum(lines) / count == pytest.approx(gap) and lines[-1] - gap < view.GAP / 2 - 1


def test_an_arrow_to_the_next_lane_is_one_curve():
    t = draw([h.lane(1, title="a"), h.lane(2, title="b")], h.read("gannet", waits=[(2, "Issue-1")]))
    (d,) = (t.elements[i]["attrs"]["d"] for i in find(t, "path", ["wait"]))
    assert re.findall("[A-Z]", d) == ["M", "C"]


def units(selector, prop):
    """The lengths of a declaration, in --u."""
    found = [decls(body) for prelude, body in sheet() if selector in selectors(prelude)]
    (length,) = [one[prop] for one in found if prop in one]
    return [int(n) for n in re.findall(r"calc\((\d+) \* var\(--u\)\)", length)]


def test_the_sheet_and_the_code_agree_on_the_geometry():
    assert view.WIDTH == view.HEAD + view.PER_LINE * (view.BOX + view.GAP) + view.DIVIDER == 1468
    assert units(".board", "width") == [view.WIDTH] and rule(sheet(), ".arrows")["width"] == "100%"
    assert units(".head", "width") == [view.HEAD]
    assert (units(".box", "width"), units(".box", "height")) == ([view.BOX], [view.BOX_HIGH])
    assert units(".box", "margin-right") == units(".held", "margin-right") == [view.GAP]
    assert units(".held", "width") == [view.DIVIDER - view.GAP]
    # The arrows are positioned, so only what is positioned too stands above them.
    assert rule(sheet(), ".box")["position"] == rule(sheet(), ".held")["position"] == "relative"
    assert units(".line", "height") == units(".head", "min-height") == [view.LINE]
    assert units(".line", "padding-top") == [(view.LINE - view.BOX_HIGH) // 2]
    assert units(".lane", "border-bottom") == [view.RULE]
    lines = [units(selector, "height")[0] for selector in (".box .top", ".box .name", ".box .steps", ".box .facts")]
    assert sum(lines) + 2 * units(".box", "padding")[0] + 2 == view.BOX_HIGH  # its border is 1 at each edge
    head = units(".head .lane-name", "height") + units(".head .why", "max-height") + units(".head .more", "max-height")
    assert sum(head) + 2 * units(".head", "padding")[0] == view.LINE


def test_what_is_gone_is_not_shown():
    """The page holds the words for now and for a late snapshot; one of them has to be hidden."""
    assert rule(sheet(), ".gone") == {"display": "none"}


def test_a_line_that_does_not_fit_is_cut():
    rules = [(selectors(prelude), decls(body)) for prelude, body in sheet()]
    for selector in (".machines li", ".head .lane-name", ".box .name", ".box .id", ".box .next"):
        assert any(selector in names and (one.get("white-space"), one.get("overflow")) == ("nowrap", "hidden")
                   for names, one in rules), selector
    for selector in (".head p", ".box .facts"):
        assert any(selector in names and (one.get("-webkit-line-clamp"), one.get("overflow")) == ("2", "hidden")
                   for names, one in rules), selector


def test_a_machines_line_has_its_words_as_the_tooltip():
    """One line for each machine, however many parts it could not read, or the lanes would not fit."""
    unread = tuple(replace(UNREAD, issue=f"Issue-{n}") for n in range(1, 41))
    t = draw([h.lane(1)], h.read("gannet", not_read=unread))
    tooltip = t.elements[by_id(t, "machine-0")]["attrs"]["title"]
    assert tooltip.count("Issue-") == 40
    assert tooltip == machine_line(t).replace(", 60 seconds before the sample's time", "")


def test_the_print_rules():
    rules = media("".join(f"{prelude}{{{body}}}" for prelude, body in sheet()), "@media print")
    assert rule(rules, "@page") == {"margin": "10mm"}
    assert rule(rules, ":root")["--u"] == ".62px"
    assert rule(rules, ".lane")["break-inside"] == "avoid"
    assert rule(rules, ".frame")["overflow"] == "visible"


# --- below the lanes, and the ages ------------------------------------------------------------


def lane_problem(where):
    return LaneProblem("bad_lane", where, "it cannot be read")


def items(t, ident):
    return [text_of(t, i) for i in find(t, "li", within=by_id(t, ident))]


def test_lists_below_the_lanes():
    got = full_value()
    got["problems"] = [{"where": "lane[8]", "message": "a fault"}, {"where": None, "message": "a fault"}]
    base = {"site": "harbor", "issue": "Issue-6", "machine": None, "past": False, "why": None}
    got["notices"] = [
        {**base, "kind": "conflict", "machine": "plover", "past": True, "why": "parted"},
        {**base, "kind": "left_over"},
        *({**base, "kind": "unused_stuck", "machine": "gannet", "why": why}
          for why in ("older", "same_log", "parted", "not_read"))]
    one = {**got["sessions"][0], "machine": "tern", "name": "night", "state": "working", "past": False,
           "waiting_for": None, "site": "harbor", "issue": "Issue-20", "shown": "harbor:Issue-20"}
    got["sessions"] = [one, {**one, "past": True, "waiting_for": "a tide"},
                       {**one, "name": None, "state": "needs_operator", "shown": None},
                       {**one, "state": "idle", "shown": None, "site": None}]
    t = tree(view.render_lanes(got))
    assert items(t, "problems") == ["lane[8]: a fault", "a fault"]
    assert items(t, "records") == [
        "harbor:Issue-6: the copy in plover's old snapshot has parted from the one used",
        "harbor:Issue-6: a STUCK file is left over in the planning copy; no machine has it any more",
        *(f"harbor:Issue-6: a STUCK file in gannet's snapshot is not used: {why}" for why in (
            "a newer copy counts", "another copy with the same log counts", "the copies have parted",
            "a part of the copy was not read"))]
    assert items(t, "sessions") == [
        "night on tern (harbor:Issue-20): working", "night on tern (harbor:Issue-20): was working: a tide",
        "a session with no name on tern (harbor): waiting for you", "night on tern: idle"]
    assert view.NOTICE_WORDS.keys() == set(lb.NOTICES)
    t = draw(h.lane(6))
    assert not [el for el in t.elements if el["attrs"].get("id") in ("problems", "records", "sessions")]


@pytest.mark.parametrize("seconds, words", [
    (-1, "just now"), (0, "just now"), (1, "1 second"), (59, "59 seconds"), (119, "119 seconds"), (120, "2 minutes"),
    (7199, "119 minutes"), (7200, "2 hours"), (172799, "47 hours"), (172800, "2 days")])
def test_age_words(seconds, words):
    assert view.age_words(seconds) == words


def test_sample_ages_are_fixed():
    got = value(h.lane(6))
    for reference, words in (("2026-01-20T11:59:40Z", "40 seconds before the sample's time"),
                             ("2026-01-20T11:59:00Z", "at the sample's time"),
                             ("2026-01-20T11:58:59Z", "after the sample's time")):
        got["reference"] = reference
        assert machine_line(tree(view.render_lanes(got))) == f"gannet: snapshot taken {AT}, {words}"
    got["sample"] = False
    assert machine_line(tree(view.render_lanes(got))) == f"gannet: snapshot taken {AT}"  # the script writes the age


# --- the page ---------------------------------------------------------------------------------


def planted(text):
    """A value with `text` in every place that a record, a plan or a machine can fill."""
    got = copy.deepcopy(full_value())
    (lane, *_), (machine, *_) = got["lanes"], got["machines"]
    issue = lane["issues"][0]
    lane.update(name=text, machine=text, reason=text, state="needs_you", rests_on=[text], next_unsure=[text],
                next={"site": issue["site"], "issue": issue["issue"]})
    issue.update(shown=text, title=text, note=text, not_known=text)
    issue["waits_for"] = [{"text": text, "at": None}]
    machine.update(name=text, kind="in_part", taken_at="2026-01-20T11:59:00Z",
                   not_read=[{"part": text, "reason": text, "site": text, "issue": text}])
    for other in got["lanes"][1:]:  # the machine that has a new name
        if other["machine"] == "gannet":
            other.update(machine=text, rests_on=[text])
    got["problems"] = [{"where": text, "message": text}]
    got["notices"] = [
        {"kind": "conflict", "site": text, "issue": text, "machine": text, "past": False, "why": "parted"}]
    got["sessions"][0].update(name=text, waiting_for=text, machine=text, shown=text)
    got["stamp"] = text
    return got


@pytest.mark.parametrize("n", range(len(HOSTILE)))
def test_hostile_text(n):
    text = HOSTILE[n]
    page = view.render_lanes(planted(text))
    assert_page_safe(page, [text])
    assert_no_external_resources(page)
    t = tree(page)
    assert text_of(t, *find(t, "h2", ["lane-name"], within=by_id(t, "lane-0"))) == f"{text} on {text}"
    assert row(t)[1] == text
    got = box(t)
    assert (got["id"], got["title"]) == (text, text)
    assert got["facts"].count(text) == 4
    assert machine_line(t).count(text) == 5
    assert items(t, "problems") == [f"{text}: {text}"]
    assert items(t, "records")[0].count(text) == 3 and items(t, "sessions")[0].count(text) == 4


# --- what gantry serve adds (#290) ------------------------------------------------------------


def live_script():
    return (ROOT / "gantry" / "static" / "live.js").read_text(encoding="utf-8")


def test_with_live_line_adds_three_things():
    built = view.render_lanes(full_value())
    page = view.with_live_line(built, view.DRAWN, "Live data read then.")
    for added, instead in (("; connect-src 'self'", ""),
                           ('<p class="label" id="live" data-live="drawn">Live data read then.</p>', ""),
                           ('<script id="gantry-live">' + live_script() + "</script>", "")):
        assert page.count(added) == 1
        page = page.replace(added, instead)
    assert page == built


@pytest.mark.parametrize("n", range(len(HOSTILE)))
def test_each_anchor_is_there_once(n):
    """Text from data cannot hold one: it is escaped, and the page's JSON has no `<`."""
    for page in (view.render_lanes(planted(HOSTILE[n])), view.render_lanes(full_value())):
        assert [page.count(anchor) for anchor in view.LIVE_ANCHORS] == [1, 1, 1]
        assert view.with_live_line(page, view.COPY, HOSTILE[n]).count('id="gantry-live"') == 1


def test_a_missing_or_second_anchor_raises():
    page = view.render_lanes(full_value())
    for anchor in view.LIVE_ANCHORS:
        for changed in (page.replace(anchor, ""), page.replace(anchor, anchor + anchor)):
            with pytest.raises(ValueError, match="once"):
                view.with_live_line(changed, view.DRAWN, "x")


@pytest.mark.parametrize("n", range(len(HOSTILE)))
@pytest.mark.parametrize("kind", ["drawn", "copy"])
def test_the_live_line_escapes_its_text(n, kind):
    page = view.with_live_line(view.render_lanes(full_value_with_health()), kind, HOSTILE[n])
    assert_page_safe(page, ())
    assert_no_external_resources(page, page_name=view.PAGE, machine_links=("https://monitor.example/gannet", None, None))
    t = tree(page)
    at = by_id(t, "live")
    assert t.elements[at]["attrs"]["data-live"] == kind and text_of(t, at) == HOSTILE[n]


def test_it_draws_from_json_alone():
    got = full_value()
    page = view.render_lanes(got)
    assert view.render_lanes(json.loads(json.dumps(got))) == page
    assert assert_page_safe(page, []) == got
    assert "<nav></nav>" in page and "<title>Lane board</title>" in page
    assert (view.PAGE, view.LINK) == ("lanes.html", ("Lane board", "lanes.html"))
    imported = set()
    for node in ast.walk(ast.parse((ROOT / "gantry" / "views" / "lanes.py").read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            imported |= {node.module, *(f"{node.module}.{name.name}" for name in node.names)}
        elif isinstance(node, ast.Import):
            imported |= {name.name for name in node.names}
    assert "gantry.phases" in imported or "gantry.phases.PhaseRow" in imported
    assert not {"gantry.build", "gantry.lane_board", "gantry.lane_states"} & imported


def test_doc_states_the_words():
    text = " ".join(section(markdown_text(DOC), "## The page").split())
    for table in (view.STATE_WORDS, view.MACHINE_WORDS, view.HEALTH_WORDS, view.SESSION_WORDS, view.NO_LINK_WORDS,
                  view.STATUS_WORDS, view.NOTICE_WORDS, view.NOTICE_REASONS):
        for words in table.values():
            assert words in text, words
    for words in (view.SERVER_ONLY_WHY, view.LAST_HEARD, view.NEVER_HEARD, view.IN_PART_HEARD, view.NO_SESSION,
                  view.SESSIONS_UNREAD, view.NOT_CURRENT, view.OWN_LATE, view.LATE_WHY, view.LATE_BEFORE, view.NEXT,
                  view.NEXT_UNSURE, view.NO_STATUS, view.NO_ISSUE, view.NO_LANE, view.OLD_COPY, view.NO_NAME,
                  view.SNAPSHOT_BY_SERVER, view.MACHINE_DOWN, view.MACHINE_AWAY, view.STRANDED, view.NONE_STRANDED,
                  view.AWAY_WHY, view.AWAY_WORKING, view.ANSWERED, view.IS_STRAINED, view.RESTARTED, view.SERVER_HEARD):
        assert words in text, words
