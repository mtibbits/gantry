"""The facts under a lane's state (#286): an issue's status and waits, where each session goes, the issue a
lane is on and the next one. docs/lane-board.md states the rules; tests/test_lane_states.py tests the states.
"""

import builtins
import copy
from datetime import datetime
from types import MappingProxyType

import pytest
import helpers_lanes as h
import helpers_portfolio as hp
from helpers_config import sample_build

from gantry import devagent_records as dr
from gantry import fires, lane_states
from gantry.crosssite import issue_holders
from gantry.deps import inside
from gantry.lane_plan import Lane, LaneIssue, LanePlan
from gantry.model import Row
from test_fires import PARKED, UNPARKED, fake_result, folder, leaf, site, site_records, stuck

pytestmark = pytest.mark.verifies("gantry:EI-12", "gantry:EI-13")


# --- the parked rule, shared with the fires ---------------------------------------------------


@pytest.mark.parametrize("state, checklist, want", [
    ("parked", None, True), ("parked", UNPARKED, True), ("parked", PARKED, True),
    ("pending", None, False), ("pending", UNPARKED, False), ("pending", PARKED, True),
    (None, None, False), (None, UNPARKED, False), (None, PARKED, True),
])
def test_parked_by_leaf_or_checklist(state, checklist, want):
    assert dr.is_parked(state, checklist and checklist.value) is want


def test_the_fires_use_the_shared_rule(monkeypatch):
    result, records = fake_result(site("harbor", [leaf("Issue-1", "pending")])), {
        "harbor": site_records(folder("Issue-1", checklist=UNPARKED))}
    assert len(stuck(result, records).fires) == 1
    monkeypatch.setattr(fires, "is_parked", lambda state, checklist: True)
    report = stuck(result, records)
    assert (report.fires, report.stuck_parked) == ((), {"harbor": ("Issue-1",)})


# --- each session is placed once --------------------------------------------------------------


def test_every_session_is_in_the_result_once():
    here = [h.session("working", 6), h.session("idle", 7), h.session("idle"), h.session("unknown")]
    there = [h.session("idle", 6), h.session("working", 99), h.session("needs_operator", 7)]
    gone = [h.session("working", 6), h.session("idle", 3, site="quarry")]
    unused = h.snapshot("gannet", h.session("working", 6))
    last = h.snapshot("heron", *gone, taken_at=h.LONG_AGO)
    machines = (h.read("gannet", *here), h.old("tern", *there), h.missing("heron"))
    board = h.decide([h.lane(6), h.lane(7, machine="tern")], *machines, last_read=(unused, last))

    placed = [*board.lanes[0].sessions, *board.lanes[1].sessions, *board.sessions]
    given = [*here, *there, *gone]
    assert len(placed) == len(given) == 9
    assert all(sum(got.session is want for got in placed) == 1 for want in given)
    assert [(s.machine, s.past, s.seen_at) for s in board.lanes[0].sessions] == [
        ("gannet", False, h.TAKEN), ("tern", True, h.LONG_AGO), ("heron", True, h.LONG_AGO)]
    assert [s.session for s in board.lanes[1].sessions] == [here[1], there[2]]
    assert [s.session for s in board.sessions] == [here[2], here[3], there[1], gone[1]]


# --- an issue's status ------------------------------------------------------------------------


@pytest.mark.parametrize("glyph, text, want", [
    (" ", None, "new"), (" ", h.NEW, "new"), (" ", h.OPEN, "in_progress"), (" ", h.PARKED, "parked"),
    (" ", h.DONE, "finished"), ("~", None, "in_progress"), ("!", None, "in_progress"), ("?", None, "in_progress"),
    ("P", None, "parked"), ("P", h.OPEN, "parked"), ("P", h.DONE, "finished"), ("x", h.OPEN, "finished"),
    ("-", None, "finished"), (None, None, "new"), (None, h.OPEN, "in_progress"), (None, h.DONE, "finished"),
])
def test_an_issues_status(glyph, text, want):
    sites = {"harbor": h.site(h.leaf(1) if glyph is None else h.leaf(6, glyph))}
    got = h.one(h.lane(6), h.read("gannet", *([] if text is None else [h.record(6, text)])), sites=sites)
    (issue,) = got.issues
    assert (issue.site, issue.issue, issue.status) == ("harbor", "Issue-6", want)
    assert issue.has_leaf is (glyph is not None)
    assert issue.held_back is False


UNREAD = ("checklist", "a bad byte", "harbor", "Issue-6")
STATE = ("state", "no state file", "harbor")


@pytest.mark.parametrize("machines, why", [
    ([h.read("gannet", not_read=[UNREAD])], "a bad byte"),
    ([h.read("gannet", h.session("working", 6))], "a session works on the issue, and the snapshot does not list it"),
    ([h.read("gannet"), h.old("tern", h.record(6))], "only an old snapshot of tern has them"),
    ([h.read("gannet", not_read=[STATE])], "no state file"),
    ([h.read("gannet", not_read=[("weather", "no mast")])], "no mast"),
    ([h.read("gannet", not_read=[("weather", "no mast", "harbor")])], "no mast"),
    ([h.read("gannet", projects=["quarry"])], "gannet does not report harbor"),
], ids=["part", "unlisted", "past", "state", "unknown-part", "unknown-part-of-site", "project"])
def test_an_issue_that_is_not_known(machines, why):
    assert h.one(h.lane(6), *machines).issues[0].not_known == why


@pytest.mark.parametrize("glyph, machine", [
    (" ", h.read("gannet")),
    (" ", h.read("gannet", h.record(6), not_read=[STATE])),
    (" ", h.read("gannet", not_read=[("state", "no state file", "quarry"), ("weather", "no mast", "quarry")])),
    ("x", h.read("gannet", not_read=[STATE])),
], ids=["nothing-unread", "listed", "another-site", "finished"])
def test_an_issue_that_is_known(glyph, machine):
    assert h.one(h.lane(6), machine, glyphs={6: glyph}).issues[0].not_known is None


# --- what an issue waits for ------------------------------------------------------------------


def waits(got, issue=0):
    return [(w.text, w.site, w.issue, w.lane) for w in got.issues[issue].waits_for]


BERTH = ("Issue-7", "harbor", "Issue-7", 1)


@pytest.mark.parametrize("nodes, want", [
    ([h.leaf(6, depends_on="Issue-7"), h.leaf(7)], [BERTH]),
    ([hp.node("Row", h.leaf(6), depends_on="Issue-7"), h.leaf(7)], [BERTH]),
    ([hp.node("Done row", h.leaf(6), glyph="x", depends_on="Issue-7"), h.leaf(7)], []),
    ([h.leaf(6, depends_on="Issue-1"), hp.node("Row", h.leaf(7), h.leaf(8), h.leaf(9, "x"), issue="Issue-1")],
     [BERTH, ("Issue-8", "harbor", "Issue-8", None)]),
    ([h.leaf(6, depends_on="Issue-6")], []),
    ([hp.node("Row", h.leaf(6, depends_on="Issue-1"), h.leaf(7), issue="Issue-1")], []),
    ([hp.node("Row", h.leaf(6), h.leaf(7), issue="Issue-1", depends_on="Issue-6")], []),
    ([hp.node("Row", h.leaf(7), h.leaf(6), issue="Issue-1", depends_on="Issue-7")], []),
    ([h.leaf(6, depends_on="Issue-7"), h.leaf(7, "x")], []),
    ([h.leaf(6, depends_on="Issue-5"), h.leaf(5)], []),
    ([h.leaf(6, depends_on="Issue-70")], [("Issue-70", "harbor", "Issue-70", None)]),
    ([h.leaf(6, depends_on="a:b:c")], [("a:b:c", None, None, None)]),
    ([h.leaf(6, depends_on="quarry:Issue-3")], [("quarry:Issue-3", "quarry", "Issue-3", None)]),
    ([h.leaf(6, depends_on="nowhere:Issue-3")], [("nowhere:Issue-3", "nowhere", "Issue-3", None)]),
    ([h.leaf(6, depends_on="harbor:Issue-7"), h.leaf(7)], [BERTH]),
], ids=["own", "row", "finished-row", "names-a-row", "itself", "a-row-above", "a-node-inside", "a-sibling-inside",
        "closed", "checklist-finished", "no-such-leaf", "malformed", "not-built", "no-such-site", "own-site-named"])
def test_waits_in_wbs(nodes, want):
    machine = h.read("gannet", h.record(5, h.DONE))
    assert waits(h.one([h.lane(6), h.lane(7)], machine, sites={"harbor": h.site(*nodes)})) == want


def test_a_finished_issue_and_one_with_no_leaf():
    sites = {"harbor": h.site(h.leaf(6, "x", depends_on="Issue-7"), h.leaf(7))}
    got = h.one(h.lane(6, 8), h.read("gannet", waits=[(8, "Issue-7")]), sites=sites)
    assert waits(got) == []
    assert waits(got, 1) == [("Issue-7", "harbor", "Issue-7", None)]


def test_recorded_dependencies_are_joined():
    sites = {"harbor": h.site(hp.node("Row", h.leaf(6, depends_on="Issue-7"), issue="Issue-1"),
                              h.leaf(7), h.leaf(8), h.leaf(9))}
    got = h.one(h.lane(6), h.read("gannet", waits=[(6, "Issue-8", "Issue-7", "Issue-6", "Issue-1")]),
                h.read("tern", waits=[(6, "Issue-9", "Issue-8")]), sites=sites)
    assert [w.issue for w in got.issues[0].waits_for] == ["Issue-7", "Issue-8", "Issue-9"]


def test_waits_agree_with_the_worksite_page(tmp_path):
    data = {name: found.data for name, found in sample_build(tmp_path).inputs.items()}
    lanes = tuple(Lane(name, "gannet", (name,), tuple(
        LaneIssue(name, issue, False, None, None, None) for issue in dict.fromkeys(
            one.issue for one in found.leaves if one.open and one.issue)), True) for name, found in data.items())
    board = lane_states.decide_lanes(LanePlan(lanes, (), True), {}, {}, h.NOW, last_read={}, sites=data)
    compared = 0
    for lane in board.lanes:
        found = data[lane.name]
        by_key = {one.key: one for one in found.leaves}
        for issue in lane.issues:
            node = next(one for one in found.leaves if one.issue == issue.issue)
            got = {(w.site, w.issue) for w in issue.waits_for}
            page = {(lane.name, by_key[a].issue) for a, b in found.links if b == node.key}
            named = set()
            for target in node.foreign_targets:
                holder = issue_holders(data[target.target_site]).get(target.target_issue) \
                    if target.target_site in data else None
                if target.status == "open" and isinstance(holder, Row):
                    named |= {(target.target_site, one.issue) for one in data[target.target_site].leaves
                              if one.open and inside(one, holder)}
                elif target.status != "satisfied":
                    named.add((target.target_site, target.target_issue))
            assert page | named <= got
            extra = [w for w in issue.waits_for if (w.site, w.issue) not in page | named]
            assert all(w.site is None or w.issue not in issue_holders(data[w.site]) for w in extra)
            compared += len(got)
    assert compared > 20


# --- the next issue ---------------------------------------------------------------------------


def next_of(got):
    return got.next and (got.next.issue, got.next.status, got.next.dependencies_not_read)


@pytest.mark.parametrize("content, options", [
    ([], {"lanes": h.lane(h.held(6), 7)}),
    ([h.record(6, stuck=h.STUCK)], {}),
    ([h.record(6, h.PARKED, h.QUESTION)], {}),
    ([h.record(6), h.session("working", 6)], {}),
    ([h.record(6), h.session("idle", 6)], {}),
    ([h.record(6, h.OUTSIDE)], {}),
    ([h.record(6, h.DONE)], {}),
    ([], {"glyphs": {6: "?"}}),
    ([], {"glyphs": {6: "x"}}),
    ([], {"sites": {"harbor": h.site(h.leaf(7))}}),
    ([], {"sites": {"harbor": h.site(h.leaf(6, depends_on="Issue-8"), h.leaf(7), h.leaf(8))}}),
    ([], {"not_read": [UNREAD]}),
], ids=["held-back", "stuck", "question", "working", "stopped", "outside", "finished-checklist", "outside-by-leaf",
        "finished-leaf", "no-leaf", "waits", "unread"])
def test_each_bar_to_being_next(content, options):
    options = dict(options)
    lanes, not_read = options.pop("lanes", h.lane(6, 7)), options.pop("not_read", ())
    assert next_of(h.one(lanes, h.read("gannet", *content, not_read=not_read), **options)) == ("Issue-7", "new", ())
    assert next_of(h.one(h.lane(6, 7))) == ("Issue-6", "new", ())


@pytest.mark.parametrize("text, glyph, want", [
    (None, " ", "new"), (h.OPEN, " ", "in_progress"), (h.PARKED, " ", "parked"), (None, "P", "parked")])
def test_a_next_issue_says_what_it_is(text, glyph, want):
    content = [] if text is None else [h.record(6, text)]
    assert next_of(h.one(h.lane(6), h.read("gannet", *content), glyphs={6: glyph})) == ("Issue-6", want, ())


@pytest.mark.parametrize("gannet", [
    h.old("gannet"), h.missing("gannet"), h.read("gannet", not_read=[("sessions", "no list")])],
    ids=["old", "missing", "no-sessions"])
def test_no_next_when_the_lanes_machine_is_not_current(gannet):
    last = [h.snapshot("gannet")]
    assert h.one(h.lane(6), gannet, last_read=last).next is None
    assert next_of(h.one(h.lane(6), gannet, h.read("tern"), last_read=last)) is None
    assert next_of(h.one(h.lane(6), h.read("gannet"), h.read("tern"))) == ("Issue-6", "new", ())


WAITS = {"waits": [(6, "Issue-8")]}


@pytest.mark.parametrize("machines, last", [
    ([h.read("gannet", **WAITS)], []),
    ([h.read("gannet"), h.read("tern", **WAITS)], []),
    ([h.read("gannet"), h.old("tern", **WAITS)], []),
    ([h.read("gannet"), h.missing("tern")], [h.snapshot("tern", **WAITS)]),
    ([h.read("gannet", not_read=[("dependencies", "no file", "harbor")])], [h.snapshot("gannet", **WAITS)]),
], ids=["own-machine", "another", "old", "last-read", "list-not-read"])
def test_a_dependency_recorded_only_with_depends(machines, last):
    assert next_of(h.one(h.lane(6, 7), *machines, last_read=last))[0] == "Issue-7"
    closed = {"harbor": h.site(h.leaf(6), h.leaf(7), h.leaf(8, "x"))}
    assert next_of(h.one(h.lane(6, 7), *machines, last_read=last, sites=closed))[0] == "Issue-6"


NO_LIST = [("dependencies", "no file", "harbor")]


@pytest.mark.parametrize("tern, last, want", [
    (h.missing("tern"), [], ("tern",)),
    (h.missing("tern"), [h.snapshot("tern")], ()),
    (h.old("tern"), [], ()),
    (h.read("tern", not_read=NO_LIST), [], ("tern",)),
    (h.read("tern", not_read=NO_LIST), [h.snapshot("tern", not_read=NO_LIST)], ("tern",)),
    (h.read("tern", not_read=NO_LIST), [h.snapshot("tern")], ()),
    (h.read("tern", projects=["quarry"]), [], ()),
    (h.read("tern", projects=["quarry"], not_read=[STATE]), [], ("tern",)),
    (h.read("tern", not_read=[STATE]), [], ()),
    (h.read("tern", not_read=[("weather", "no mast")]), [], ("tern",)),
    (h.read("tern", not_read=[("weather", "no mast", "quarry")]), [], ()),
], ids=["missing", "missing-with-last", "old", "not-read", "never-read", "not-read-with-last", "not-covered",
        "cannot-tell", "covered-without-state", "unknown-part", "unknown-part-elsewhere"])
def test_dependencies_that_may_be_incomplete(tern, last, want):
    assert next_of(h.one(h.lane(6), h.read("gannet"), tern, last_read=last)) == ("Issue-6", "new", want)


def test_dependencies_that_no_machine_gives():
    # gannet lists the issue, so that its records are known; neither machine says that it covers harbor.
    gannet = h.read("gannet", h.record(6), projects=["quarry"])
    got = h.one(h.lane(6), gannet, h.read("tern", projects=["quarry"]))
    assert next_of(got) == ("Issue-6", "in_progress", ("gannet", "tern"))


# --- the issue a lane is on -------------------------------------------------------------------


@pytest.mark.parametrize("content, want", [
    ([h.record(6), h.record(7), h.session("idle", 6), h.session("working", 7)], 7),
    ([h.record(6), h.record(7), h.session("needs_operator", 6), h.session("waiting_on_job", 7)], 7),
    ([h.record(6), h.record(7), h.session("idle", 6), h.session("needs_operator", 7)], 7),
    ([h.record(6), h.record(7), h.session("unknown", 6), h.session("idle", 7)], 7),
    ([h.record(6), h.record(7), h.session("working", 7), h.session("working", 6)], 6),
    ([h.record(6), h.record(7, h.DONE), h.session("working", 7)], 7),
    ([h.record(6), h.record(7, h.DONE), h.session("idle", 7)], 6),
    ([h.record(6), h.record(7, h.PARKED), h.session("idle", 7)], 6),
    ([h.record(6, h.DONE), h.record(7, h.PARKED), h.record(9)], 9),
    ([h.record(7, h.PARKED)], None),
    ([], None),
], ids=["working", "job", "asks", "unknown-last", "lane-order", "finished-but-busy", "left-open-finished",
        "left-open-parked", "first-started", "parked-only", "none"])
def test_what_a_lane_is_on(content, want):
    got = h.one(h.lane(6, 7, h.held(8), 9), h.read("gannet", h.record(8), *content))
    assert (got.on and (got.on.site, got.on.issue)) == (want and ("harbor", f"Issue-{want}"))


def test_a_session_left_open_on_a_parked_issue_does_not_hold_it():
    got = h.one(h.lane(6), h.read("gannet", h.record(6, h.PARKED), h.session("idle", 6)))
    assert (got.on, next_of(got)) == (None, ("Issue-6", "parked", ()))


def test_a_current_session_puts_the_lane_on_its_issue_before_a_past_one():
    tern = h.old("tern", h.session("working", 6))
    assert h.one(h.lane(6, 7), h.read("gannet", h.record(7), h.session("idle", 7)), tern).on.issue == "Issue-7"
    assert h.one(h.lane(6, 7), h.read("gannet", h.record(7)), tern).on.issue == "Issue-6"


# --- purity -----------------------------------------------------------------------------------


class NoClock(datetime):
    @classmethod
    def now(cls, tz=None):
        raise AssertionError("the function read a clock")

    utcnow = today = now


def refused(*args, **kwargs):
    raise AssertionError("the function opened a file")


def test_no_clock_no_file_no_change(monkeypatch):
    seen = []
    decide = lane_states.decide_lanes

    def watched(plan, records, machines, reference, *, last_read, sites):
        given = (plan, records, machines, last_read, sites)
        before = copy.deepcopy(given)
        with monkeypatch.context() as patch:
            patch.setattr(lane_states, "datetime", NoClock)
            patch.setattr(builtins, "open", refused)
            got = decide(plan, MappingProxyType(records), MappingProxyType(machines), reference,
                         last_read=MappingProxyType(last_read), sites=MappingProxyType(sites))
        assert given == before
        seen.append(got)
        return got

    monkeypatch.setattr(h, "decide_lanes", watched)
    machines = [
        h.read("gannet", h.record(1, stuck=h.STUCK), h.record(2), h.session("working", 2),
               h.record(3, h.merging("waiting (16): x", minutes=9)), h.record(8, h.merging("waiting (16): x", minutes=45)),
               waits=[(4, "Issue-1")]),
        h.missing("tern")]
    h.decide([h.lane(1), h.lane(2), h.lane(3), h.lane(4), h.lane(5), h.lane(h.held(6)), h.lane(7), h.lane(8),
              h.lane(9, machine="tern")], *machines, glyphs={7: "x"},
             last_read=[h.snapshot("tern", h.record(9, stuck=h.QUESTION))])
    (board,) = seen
    assert {lane.state for lane in board.lanes} == set(lane_states.STATES)


def test_a_naive_reference_is_refused():
    with pytest.raises(ValueError, match="aware"):
        h.decide(h.lane(6), reference=h.NOW.replace(tzinfo=None))
