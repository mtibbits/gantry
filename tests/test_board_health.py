"""Each machine's health in the lane board's value (#289). docs/lane-board.md, "The page's value", states the shape."""

import itertools
from pathlib import PurePath

import helpers_lanes as h
import pytest

from gantry import lane_board as lb
from gantry import machine_health as mh
from gantry.config import LinkSettings
from gantry.live_snapshot import BY_SERVER, NO_ANSWER, STATES, UNREADABLE, MachineSnapshot
from gantry.roots import Root, Roots
from helpers_config import copy_samples, replace_bytes
from test_lane_board import full_value, lane_of, read, value, value_of
from test_week_page import without_table

pytestmark = pytest.mark.verifies("gantry:EI-12", "gantry:EI-16")

DOWN, AWAY, UP, STRAINED, UNKNOWN = mh.DOWN, mh.AWAY, mh.UP, mh.STRAINED, mh.UNKNOWN
NO_SNAPSHOT = "{} gives no current snapshot: " + h.REASON


def healths(**kinds):
    return [h.health(name, kind) for name, kind in kinds.items()]


def health_of(*args, **parts):
    return lane_of(*args, **parts)["health"]


def on(**machines):
    """The value's `stranded`: the issues of each machine."""
    return [{"machine": name, "issues": issues} for name, issues in machines.items()]


# --- the machines a lane runs on ----------------------------------------------------------------

ON_TERN = h.old("tern", h.session("idle", 6))
RUNS_ON = {
    "live-here": ([h.read("gannet", h.session("working", 6))], [("gannet", None)]),
    "live-elsewhere": ([h.missing("gannet"), h.read("tern", h.session("working", 6))], [("tern", None)]),
    "live-hides-past": ([h.read("gannet", h.session("idle", 7)), ON_TERN], [("gannet", None)]),
    "past-elsewhere-own-current": ([h.read("gannet"), ON_TERN], [("tern", NO_SNAPSHOT.format("tern"))]),
    "past-elsewhere-own-missing": ([h.missing("gannet"), ON_TERN],
                                   [("gannet", NO_SNAPSHOT.format("gannet")), ("tern", NO_SNAPSHOT.format("tern"))]),
    "past-on-two": ([h.read("gannet"), h.old("tern", h.session("idle", 7)), h.old("plover", h.session("working", 6))],
                    [("plover", NO_SNAPSHOT.format("plover")), ("tern", NO_SNAPSHOT.format("tern"))]),
    "none": ([h.read("gannet"), h.old("tern")], [("gannet", None)]),
    "none-and-missing": ([h.missing("gannet"), h.old("tern")], [("gannet", NO_SNAPSHOT.format("gannet"))]),
    "idle-on-a-finished-issue": ([h.read("gannet"), h.old("tern", h.session("idle", 8))], [("gannet", None)]),
    "in-part": ([h.read("gannet", not_read=[("sessions", "no list")])],
                [("gannet", "gannet could not read its sessions: no list")]),
    "not-configured": ([h.read("tern")],
                       [("gannet", "gannet gives no current snapshot: it is not one of the machines")]),
}


@pytest.mark.parametrize("name", RUNS_ON)
def test_runs_on(name):
    machines, expected = RUNS_ON[name]
    got = h.one(h.lane(6, 7, 8), *machines, glyphs={8: "x"})
    assert [(one.machine, one.silent) for one in got.runs_on] == expected
    silent = {one.silent is not None for one in got.runs_on}
    assert len(silent) == 1 and (not silent.pop() or got.state == "unknown")


# --- the value ------------------------------------------------------------------------------------


def test_health_is_null_when_it_is_not_configured():
    got = full_value(links={"gannet": LinkSettings("History", "https://monitor.example/a", False)})
    assert (got["answered_within"], got["heard_since"]) == (None, None)
    assert [(one["health"], one["link"]) for one in got["machines"]] == [(None, None)] * 3
    assert [lane["health"] for lane in got["lanes"]] == [None] * 7


def test_a_machines_health_in_the_value():
    load = mh.Figure(mh.LOAD, 3.4, 2, None)
    fine = mh.Figure(mh.MEMORY, 40.0, 90, None)
    missing = mh.NO_FIGURE.format(figure="sensor")
    cases = {
        UP: (h.health("gannet", UP, missing, figures=[fine]), [], [missing]),
        STRAINED: (h.health("gannet", STRAINED, mh.OVER.format(figure=mh.LOAD), mh.OVER.format(figure=mh.DISK), missing,
                            figures=[load, fine, h.FULL_DISK]),
                   [{"kind": "load per core", "where": None, "value": 3.4, "limit": 2, "unit": ""},
                    {"kind": "disk", "where": "C:", "value": 97.2, "limit": 95, "unit": "%"}], [missing]),
        DOWN: (h.health("gannet", DOWN), [], [mh.NOBODY.format(n=90)]),
        AWAY: (h.health("gannet", AWAY), [], [mh.NOBODY.format(n=90)]),
        # A sensor over its limit does not make a machine strained when nothing else is known of it.
        UNKNOWN: (h.health("gannet", UNKNOWN, mh.NO_FIGURES, figures=[mh.Figure(mh.SENSOR, 99, 98, "x")]), [],
                  [mh.NO_FIGURES]),
    }
    assert set(cases) == set(mh.HEALTHS)
    for kind, (health, over, why) in cases.items():
        got = value(h.lane(6), h.missing("gannet"), health=[health], answered_within=180)
        assert got["machines"][0]["health"] == {"health": kind, "over": over, "why": why}
        assert got["answered_within"] == 180


def test_a_lane_takes_the_health_of_the_machine_its_session_is_on():
    lane, gone = h.lane(6, 7), h.missing("gannet")
    live = health_of(lane, gone, h.read("tern", h.session("working", 6)), health=healths(gannet=DOWN, tern=STRAINED))
    assert (live["machine"], live["health"], live["silent"], live["stranded"]) == ("tern", STRAINED, None, [])
    # A past session elsewhere does not hide that the lane's own machine is down, nor what is stranded there.
    past = health_of(lane, gone, ON_TERN, health=healths(gannet=DOWN, tern=UP))
    assert (past["machine"], past["health"], past["stranded"]) == ("gannet", DOWN, on(gannet=["Issue-7"]))
    past = health_of(lane, h.read("gannet"), ON_TERN, health=healths(gannet=UP, tern=UP))
    assert (past["machine"], past["health"], past["silent"]) == ("tern", UP, NO_SNAPSHOT.format("tern"))


def test_a_lane_on_a_machine_that_is_not_configured():
    got = health_of(h.lane(6, machine="heron"), health=healths(gannet=DOWN))
    assert (got["machine"], got["health"]) == ("heron", UNKNOWN)


# What gives a lane its words, the worst first; None is "no session was working".
WORST = [(DOWN, "idle"), (AWAY, "working"), (AWAY, "idle"), (STRAINED, "working"), (UP, "working"),
         (UNKNOWN, "working")]


@pytest.mark.parametrize("worse, better", list(itertools.combinations(WORST, 2)),
                         ids=lambda pair: "-".join(pair))
def test_the_worst_health_counts(worse, better):
    for pair in ((worse, better), (better, worse)):
        machines = [h.old(name, h.session(state, n))
                    for name, n, (_, state) in zip(("tern", "plover"), (6, 7), pair, strict=True)]
        got = health_of(h.lane(6, 7), h.read("gannet"), *machines,
                        health=healths(gannet=UP, tern=pair[0][0], plover=pair[1][0]))
        assert (got["machine"], got["health"]) == (("tern", "plover")[pair.index(worse)], worse[0])


def test_stranded_issues():
    lane = h.lane(1, 2, h.held(3), 4, 5, 6)
    planning = [h.record(1, h.DONE), h.record(2, h.PARKED), h.record(4, h.NEW), h.record(5, stuck=h.QUESTION),
                h.record(6, stuck=h.STUCK)]
    got = health_of(lane, h.missing("gannet"), planning=planning, health=healths(gannet=DOWN))
    assert got["stranded"] == on(gannet=["Issue-4", "Issue-5", "Issue-6"])
    for kind in (AWAY, UP, STRAINED, UNKNOWN):
        assert health_of(lane, h.missing("gannet"), health=healths(gannet=kind))["stranded"] == []
    # One that only a session on another machine holds is that machine's.
    machines = [h.missing("gannet"), h.old("tern", h.session("idle", 6)), h.old("plover", h.session("idle", 7))]
    kinds = dict(gannet=UP, tern=UP, plover=UP)
    for name, stranded in (("gannet", ["Issue-8"]), ("tern", ["Issue-6"]), ("plover", ["Issue-7"])):
        got = health_of(h.lane(6, 7, 8), *machines, health=healths(**{**kinds, name: DOWN}))
        assert (got["machine"], got["stranded"]) == (name, on(**{name: stranded}))
    # One that two machines held is stranded on the one that is down.
    machines = [h.read("gannet"), h.old("tern", h.session("idle", 6)), h.old("plover", h.session("working", 6))]
    got = health_of(h.lane(6), *machines, health=healths(gannet=UP, tern=DOWN, plover=UP))
    assert got["stranded"] == on(tern=["Issue-6"])
    two = health_of(h.lane(6, sites=("harbor", "quarry")), h.missing("gannet"), health=healths(gannet=DOWN))
    assert two["stranded"] == on(gannet=["harbor:Issue-6"])


def test_stranded_on_several_machines():
    """An outage takes several machines down together: the lane has what is stranded on each."""
    gone, tern = h.missing("gannet"), h.old("tern", h.session("working", 6))
    both = healths(gannet=DOWN, tern=DOWN)
    got = health_of(h.lane(6), gone, tern, health=both)  # nothing on the own one, so the other comes first
    assert (got["machine"], got["was_working"], got["stranded"]) == ("tern", True, on(tern=["Issue-6"]))
    # With something on both, the one where a session was working comes first, in the list too.
    got = health_of(h.lane(6, 7), gone, tern, health=both)
    assert (got["machine"], got["stranded"]) == ("tern", on(tern=["Issue-6"], gannet=["Issue-7"]))
    got = health_of(h.lane(6, 7), gone, ON_TERN, health=both)  # of two alike, the first
    assert (got["machine"], got["stranded"]) == ("gannet", on(gannet=["Issue-7"], tern=["Issue-6"]))
    got = health_of(h.lane(6), gone, ON_TERN, health=both)  # something on the other only, and nobody at work
    assert (got["machine"], got["stranded"]) == ("tern", on(tern=["Issue-6"]))
    got = health_of(h.lane(6, 7), h.read("gannet"), tern, h.old("plover", h.session("working", 7)),
                    health=healths(gannet=UP, tern=DOWN, plover=DOWN))
    assert {one["machine"]: one["issues"] for one in got["stranded"]} == {"tern": ["Issue-6"], "plover": ["Issue-7"]}
    for other, first in ((tern, "tern"), (ON_TERN, "gannet")):  # nothing on either
        got = health_of(h.lane(h.held(6)), gone, other, health=both)
        assert (got["machine"], got["health"], got["stranded"]) == (first, DOWN, [])


def test_a_down_machine_with_nothing_stranded_gives_way_to_one_where_a_session_worked():
    lane, gone, tern = h.lane(6), h.missing("gannet"), h.old("tern", h.session("working", 6))
    for kind in (AWAY, STRAINED, UP):
        got = health_of(lane, gone, tern, health=healths(gannet=DOWN, tern=kind))
        assert (got["machine"], got["health"], got["stranded"]) == ("tern", kind, []), kind
    # One whose health is not known has nothing better to say than that the own one is down.
    got = health_of(lane, gone, tern, health=healths(gannet=DOWN, tern=UNKNOWN))
    assert (got["machine"], got["health"], got["stranded"]) == ("gannet", DOWN, [])
    # Not to a third machine with worse news, where nobody was at work.
    got = health_of(lane, gone, tern, h.old("plover", h.session("idle", 6)),
                    health=healths(gannet=DOWN, tern=UP, plover=AWAY))
    assert (got["machine"], got["health"]) == ("tern", UP)
    # With something stranded, or with nobody at work on the other, it does not.
    got = health_of(h.lane(6, 7), gone, tern, health=healths(gannet=DOWN, tern=UP))
    assert (got["machine"], got["stranded"]) == ("gannet", on(gannet=["Issue-7"]))
    assert health_of(lane, gone, ON_TERN, health=healths(gannet=DOWN, tern=UP))["machine"] == "gannet"
    # Nor when a session was working on it too, on an issue that is held back.
    held = [h.old("gannet", h.session("working", 7)), tern]
    assert health_of(h.lane(6, h.held(7)), *held, health=healths(gannet=DOWN, tern=UP))["machine"] == "gannet"


def test_of_two_that_are_away_the_one_where_a_session_worked():
    both = healths(gannet=AWAY, tern=AWAY)
    for tern, first in ((h.old("tern", h.session("working", 6)), "tern"), (ON_TERN, "gannet")):
        assert health_of(h.lane(6), h.missing("gannet"), tern, health=both)["machine"] == first


def test_was_working():
    def of(*machines, **parts):
        return health_of(h.lane(6), *machines, health=healths(gannet=AWAY, tern=UP), **parts)["was_working"]

    assert {state for state in STATES if of(h.old("gannet", h.session(state, 6)))} == {"working", "waiting_on_job"}
    assert not of(h.old("gannet")) and not of(h.old("gannet", h.session("working", 9)))
    assert not of(h.old("gannet", not_read=[("sessions", "no list")]))
    assert of(h.missing("gannet"), last_read=[h.snapshot("gannet", h.session("working", 6))])
    # Another machine's session does not count.
    assert not of(h.missing("gannet"), h.old("tern", h.session("working", 6)))


def test_no_answer():
    last = [h.snapshot("gannet", h.session("idle", 6))]
    for machine, last_read, expected in (
            (h.missing("gannet", NO_ANSWER), [], True), (h.missing("gannet", NO_ANSWER), last, True),
            (h.missing("gannet", "refused"), [], False), (h.missing("gannet", BY_SERVER), [], False),
            (MachineSnapshot("gannet", UNREADABLE, None, h.REASON), last, False), (h.old("gannet"), [], False),
            (h.read("gannet"), [], False), (h.read("gannet", not_read=[("sessions", NO_ANSWER)]), [], False)):
        got = health_of(h.lane(6), machine, last_read=last_read, health=healths(gannet=UP))
        assert got["no_answer"] is expected, machine


def test_the_link_is_not_rewritten():
    """A root's path in a text becomes its label; an address that holds the same letters stays."""
    path = PurePath("/" + "harbor")
    roots = Roots((Root(path, path, "devdoc_dir", "directory", False, "harbor"),))
    figure = mh.Figure(mh.DISK, 97.2, 95, "/harbor")
    got = value(h.lane(6), health=[h.health("gannet", STRAINED, figures=[figure])], roots=roots,
                links={"gannet": LinkSettings("History", "https://monitor.example/harbor", False)})
    assert got["machines"][0]["link"] == {"label": "History", "href": "https://monitor.example/harbor"}
    assert got["machines"][0]["health"]["over"][0]["where"] != "/harbor"  # the control


# --- a build ---------------------------------------------------------------------------------------


def test_the_sample_has_a_down_machine_with_a_stranded_issue(tmp_path):
    copy = copy_samples(tmp_path)
    got = value_of(*read(copy))
    machines = {one["name"]: one["health"] for one in got["machines"]}
    assert {name: one["health"] for name, one in machines.items()} == {"gannet": UP, "tern": DOWN, "plover": STRAINED}
    assert machines["plover"]["over"] == [
        {"kind": "disk", "where": "C:", "value": 97.2, "limit": 95, "unit": "%"}]
    assert (got["answered_within"], got["heard_since"]) == (90, None)
    lanes = [lane["health"] for lane in got["lanes"]]
    assert [one["machine"] for one in lanes] == [lane["machine"] for lane in got["lanes"]]
    (down,) = [one for one in lanes if one["health"] == DOWN]
    assert down == {"machine": "tern", "health": DOWN, "silent": down["silent"], "no_answer": False,
                    "was_working": True, "stranded": on(tern=["Issue-8"])}


def test_a_build_asks_nobody(tmp_path):
    copy = copy_samples(tmp_path)
    replace_bytes(copy / "gantry.sample.toml", 'file = "live/health.json"', 'url = "https://prometheus.example:9090"')
    replace_bytes(copy / "gantry.sample.toml", "[machine.gannet]",
                  '[machine.gannet.link]\nlabel = "History"\naddress = "https://monitor.example/a"\n\n[machine.gannet]')
    got = value_of(*read(copy))
    assert [one["health"] for one in got["machines"]] == [{"health": UNKNOWN, "over": [], "why": [BY_SERVER]}] * 3
    assert [one["link"] for one in got["machines"]] == [
        {"label": "History", "href": "https://monitor.example/a"}, None, None]


def test_no_prometheus_table_is_no_health(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    path = copy / "gantry.sample.toml"
    path.write_text(without_table(path.read_text(encoding="utf-8"), "prometheus"), encoding="utf-8")

    def refused(*args, **kwargs):
        raise AssertionError("health was read")

    monkeypatch.setattr(lb, "read_health", refused)
    got = value_of(*read(copy))
    assert (got["answered_within"], [one["health"] for one in got["machines"]]) == (None, [None] * 3)
