"""Each machine's health on the lane board's page (#289). docs/lane-board.md, "The page", states the words."""

import copy
import json
import re

import helpers_lanes as h
import pytest
from page_safety import HOSTILE, assert_no_external_resources, assert_page_safe
from page_script.harness import Planted, open_page
from test_lane_board import STANDS, full_value, full_value_with_health, value
from test_lanes_page import AGE, AT, LONG_AGE, LONG_AT, SESSIONS_UNREAD, draw, machine_line, planted, row, sheet
from test_leaf_pane import decls, rule, selectors
from test_lanes_script import OLD_AT, opened, shown
from test_worksite_page import by_id, find, text_of, tree, write

from gantry import lane_board as lb
from gantry import machine_health as mh
from gantry.config import LinkSettings
from gantry.live_snapshot import BY_SERVER, NO_ANSWER, UNREADABLE, MachineSnapshot
from gantry.views import lanes as view
from gantry.views import nav

DOWN, AWAY, UP, STRAINED, UNKNOWN = mh.DOWN, mh.AWAY, mh.UP, mh.STRAINED, mh.UNKNOWN
NOBODY = mh.NOBODY.format(n=90)
NO_LABEL = mh.NO_LABEL
ADDRESS = "https://monitor.example/gannet"
BESIDE = " History" + nav.OUTSIDE_MARK
LINKS = {"gannet": LinkSettings("History", ADDRESS, False)}

pytestmark = pytest.mark.verifies("gantry:FR-35", "gantry:EI-16")


def page(*args, **parts):
    return view.render_lanes(value(*args, **parts))


def cue(t, lane=0):
    """The class that says how the lane's state looks."""
    (at,) = find(t, "div", ["now"], within=by_id(t, f"lane-{lane}"))
    (name,) = [name for name in t.elements[at]["classes"] if name != "now"]
    return name


def main_of(text):
    return text[text.index("<main"):text.index("</main>")]


# --- a machine's line ---------------------------------------------------------------------------

STANDING = {
    "current": (h.read("gannet"), None, f"snapshot taken {AT}, {AGE}"),
    "in_part": (h.read("gannet", not_read=[SESSIONS_UNREAD]), None,
                f"snapshot taken {AT}, {AGE}, read in part; not read: sessions: a reason"),
    "old": (h.old("gannet"), None, f"old snapshot, taken {LONG_AT}, {LONG_AGE}"),
    "last_read": (h.missing("gannet"), h.snapshot("gannet", taken_at=h.LONG_AGO),
                  f"no snapshot now (a reason); the last one read was taken {LONG_AT}, {LONG_AGE}"),
    "never": (h.missing("gannet"), None, "no snapshot (a reason)"),
    "by_server": (h.missing("gannet", BY_SERVER), None, "snapshot not read by a build"),
}
LOAD = mh.Figure(mh.LOAD, 3.4, 2, None)
MEMORY = mh.Figure(mh.MEMORY, 93.1, 90, None)
NO_SENSOR = mh.NO_FIGURE.format(figure="sensor")
OVERS = [mh.OVER.format(figure=kind) for kind in (mh.LOAD, mh.MEMORY, mh.DISK)]
MACHINES = [
    (h.health("gannet", UP), "up"),
    (h.health("gannet", UP, NO_SENSOR), f"up ({NO_SENSOR})"),
    (h.health("gannet", STRAINED), "strained (disk C: at 97.2%, limit 95%)"),
    (h.health("gannet", STRAINED, *OVERS, NO_SENSOR, figures=[LOAD, MEMORY, h.FULL_DISK]),
     "strained (load per core at 3.4, limit 2; memory at 93.1%, limit 90%; disk C: at 97.2%, limit 95%; "
     f"{NO_SENSOR})"),
    (h.health("gannet", DOWN), f"down ({NOBODY})"),
    (h.health("gannet", AWAY), f"away ({NOBODY})"),
    (h.health("gannet", UNKNOWN), f"health unknown ({NO_LABEL})"),
]


def test_a_machines_words_for_each_health():
    assert STANDING.keys() == set(lb.KINDS)
    assert {health.health for health, _ in MACHINES} == set(mh.HEALTHS) == view.HEALTH_WORDS.keys()
    for health, words in MACHINES:
        for kind, (machine, last, snapshot) in STANDING.items():
            if health.health in (DOWN, AWAY) and kind in ("current", "in_part"):
                continue  # a snapshot that was just read makes such a health unknown
            t = draw(h.lane(6), machine, last_read=[last] if last else [], health=[health], links=LINKS)
            item = by_id(t, "machine-0")
            assert machine_line(t).replace(BESIDE, "", 1) == f"gannet: {words}; {snapshot}"
            title = t.elements[item]["attrs"]["title"]
            assert title == f"gannet: {words}; {snapshot}".replace(f", {AGE}", "").replace(f", {LONG_AGE}", "")
            (said,) = find(t, "span", ["health", f"h-{health.health}"], within=item)
            assert text_of(t, *find(t, "b", within=said)) == view.HEALTH_WORDS[health.health]


@pytest.mark.parametrize("figure, words", [
    (mh.Figure(mh.DISK, 95.04, 95, "/"), "disk / at 95.04%, limit 95%"),
    (mh.Figure(mh.DISK, 97.2, 95, "/"), "disk / at 97.2%, limit 95%"),
    (mh.Figure(mh.DISK, 97.26, 95, None), "disk at 97.3%, limit 95%"),
    (mh.Figure(mh.SENSOR, 97.0, 90.5, "chip temp1"), "sensor chip temp1 at 97.0%, limit 90.5%"),
    (mh.Figure(mh.LOAD, 2.0000001, 2, None), "load per core at 2.0000001, limit 2"),
    (mh.Figure(mh.CPU, 99.5, 95, None), "CPU use at 99.5%, limit 95%"),
])
def test_a_figure_is_never_shown_at_its_limit(figure, words):
    t = draw(h.lane(6), h.read("gannet"), health=[h.health("gannet", STRAINED, figures=[figure])])
    assert f"gannet: strained ({words}" in machine_line(t)


def test_a_huge_figure_draws_a_page():
    huge = mh.Figure(mh.LOAD, 1e300, 2, None)
    assert "load per core at 1" in machine_line(
        draw(h.lane(6), h.read("gannet"), health=[h.health("gannet", STRAINED, figures=[huge])]))


# --- a lane -------------------------------------------------------------------------------------

GIVES_NONE = "gannet gives no current snapshot: a reason"
UNSAID = "gannet gives no current snapshot: no answer"
ANSWERED = "the machine answered Prometheus in the last 90 seconds, but Gantry's service is not answering"
HEARD = f"Last heard from gannet at {LONG_AT}: a session was idle on Issue-6."
NEVER = "What it was doing is not known: gannet was never heard from."
SERVER = "What it was doing is not known: only the server reads gannet."
SERVER_WHY = "only the server reads gannet; the issues and phases are the planning copy's"
UNREAD_WHY = "gannet could not read its sessions: a reason"
IDLE = "no session is working, and Issue-6 could start"
ON_SIX = h.session("idle", 6)
# How the lane's machine stands -> (its snapshot, the last one read, what the lane says with no health).
LANES = {
    "no answer": (h.missing("gannet", NO_ANSWER), None, ("unknown", UNSAID, NEVER)),
    "no answer, last read": (h.missing("gannet", NO_ANSWER), h.snapshot("gannet", ON_SIX, taken_at=h.LONG_AGO),
                             ("unknown", UNSAID, HEARD)),
    "unreadable": (MachineSnapshot("gannet", UNREADABLE, None, h.REASON), None, ("unknown", GIVES_NONE, NEVER)),
    "refused": (h.missing("gannet", "refused"), None,
                ("unknown", "gannet gives no current snapshot: refused", NEVER)),
    "old": (h.old("gannet", ON_SIX), None, ("unknown", GIVES_NONE, HEARD)),
    "last read": (h.missing("gannet"), h.snapshot("gannet", ON_SIX, taken_at=h.LONG_AGO),
                  ("unknown", GIVES_NONE, HEARD)),
    "by the server": (h.missing("gannet", BY_SERVER), None, ("not read by a build", SERVER_WHY, "")),
    "sessions not read": (h.read("gannet", not_read=[SESSIONS_UNREAD]), None, ("unknown", UNREAD_WHY, "")),
    "current": (h.read("gannet"), None, ("idle", IDLE, "")),
}
STRANDED = "stranded on gannet: Issue-6"
OUT_OF_REACH = "gannet travels and is out of reach"


def expected(kind, health):
    """(word, reason, second line, class) of the lane, by the table in docs/lane-board.md."""
    word, reason, more = LANES[kind][2]
    look = "l-idle" if kind == "current" else "l-unknown"
    if health in (DOWN, AWAY):
        more = SERVER if kind == "by the server" else more
        return ("machine down", STRANDED, more, "l-stopped") if health == DOWN else (
            "machine away", OUT_OF_REACH, more, "l-away")
    if health in (UP, STRAINED) and kind.startswith("no answer"):
        reason = ANSWERED
    if health == STRAINED:
        more = f"gannet is strained. {more}".strip()
    return word, reason, more, look


# A snapshot that was just read makes such a health unknown, so those pairs are left out. Not skipped: a run on
# a runner takes only the skips of tools/runner_allowed_skips.txt.
@pytest.mark.parametrize("kind, health", [
    (kind, health) for health in mh.HEALTHS for kind in LANES
    if not (health in (DOWN, AWAY) and kind in ("current", "sessions not read"))])
def test_a_lanes_words_for_each_health(kind, health):
    machine, last, without = LANES[kind]
    parts = {"last_read": [last] if last else []}
    assert row(draw(h.lane(6), machine, **parts)) == without
    t = draw(h.lane(6), machine, health=[h.health("gannet", health)], **parts)
    assert (*row(t), cue(t)) == expected(kind, health)


def test_the_table_covers_every_kind():
    kinds = set()
    for machine, last, _ in LANES.values():
        kinds.add(value(h.lane(6), machine, last_read=[last] if last else [])["machines"][0]["kind"])
    assert kinds == set(lb.KINDS)


def test_the_reason_follows_the_machine_with_the_health():
    """The lane's own machine is one that only the server reads, but another gives the health."""
    healths = [h.health("gannet", UNKNOWN), h.health("tern", UP)]
    t = draw(h.lane(6), h.missing("gannet", BY_SERVER), h.old("tern", h.session("idle", 6)), health=healths)
    assert row(t)[:2] == ("unknown", "tern gives no current snapshot: a reason")


def test_no_issue_is_stranded():
    t = draw(h.lane(h.held(6)), h.missing("gannet"), health=[h.health("gannet", DOWN)])
    assert (*row(t)[:2], cue(t)) == ("machine down", "no issue is stranded on gannet", "l-stopped")
    t = draw(h.lane(6, 7), h.missing("gannet"), health=[h.health("gannet", DOWN)])
    assert row(t)[1] == "stranded on gannet: Issue-6, Issue-7"


def test_issues_stranded_on_two_machines():
    machines, both = (h.missing("gannet"), h.old("tern", h.session("working", 6))), [
        h.health("gannet", DOWN), h.health("tern", DOWN)]
    t = draw(h.lane(6, 7), *machines, health=both)
    assert row(t)[:2] == ("machine down", "stranded on tern: Issue-6; stranded on gannet: Issue-7")
    assert row(draw(h.lane(6), *machines, health=both))[:2] == ("machine down", "stranded on tern: Issue-6")


def test_a_session_that_worked_elsewhere_is_not_called_down():
    """The own machine is down with nothing stranded; the one where a session worked is up and does not answer."""
    healths = [h.health("gannet", DOWN), h.health("tern", UP)]
    t = draw(h.lane(6), h.missing("gannet"), h.missing("tern", NO_ANSWER), health=healths,
             last_read=[h.snapshot("tern", h.session("working", 6), taken_at=h.LONG_AGO)])
    assert (*row(t)[:2], cue(t)) == ("unknown", f"{ANSWERED} (on tern)", "l-unknown")
    # Of a machine whose health is not known the lane could say only that its snapshot is missing.
    t = draw(h.lane(6), h.missing("gannet"), h.old("tern", h.session("working", 6)),
             health=[h.health("gannet", DOWN), h.health("tern", UNKNOWN)])
    assert (*row(t)[:2], cue(t)) == ("machine down", "no issue is stranded on gannet", "l-stopped")


@pytest.mark.parametrize("state, reason, look", [
    ("working", f"{OUT_OF_REACH}; a session was working when it was last heard from", "l-stopped"),
    ("waiting_on_job", f"{OUT_OF_REACH}; a session was working when it was last heard from", "l-stopped"),
    ("idle", OUT_OF_REACH, "l-away"), ("needs_operator", OUT_OF_REACH, "l-away"), ("unknown", OUT_OF_REACH, "l-away")])
def test_away_with_and_without_a_working_session(state, reason, look):
    t = draw(h.lane(6), h.old("gannet", h.session(state, 6)), health=[h.health("gannet", AWAY)])
    word, why, more = row(t)
    assert (word, why, cue(t)) == ("machine away", reason, look)
    assert more.startswith(f"Last heard from gannet at {LONG_AT}: a session was ")


def test_up_with_no_answer_unreadable_or_old():
    up = [h.health("gannet", UP), h.health("tern", UP)]
    t = draw(h.lane(6), h.missing("gannet", NO_ANSWER), health=up, answered_within=180)
    assert row(t)[1] == ANSWERED.replace("90", "180")
    for reason in ("refused", "wrong status", "too large"):
        assert "Prometheus" not in row(draw(h.lane(6), h.missing("gannet", reason), health=up))[1]
    t = draw(h.lane(6), h.read("gannet"), h.missing("tern", NO_ANSWER), health=up,
             last_read=[h.snapshot("tern", h.session("idle", 6), taken_at=h.LONG_AGO)])
    assert row(t)[1] == f"{ANSWERED} (on tern)"


def test_a_strained_lane_keeps_its_state():
    t = draw(h.lane(6), h.read("gannet", h.session("working", 6)), health=[h.health("gannet", STRAINED)])
    assert (*row(t), cue(t)) == ("working", "a session is working on Issue-6",
                                 f"since {LONG_AT}. gannet is strained.", "l-working")
    healths = [h.health("gannet", UP), h.health("tern", STRAINED)]
    t = draw(h.lane(6), h.missing("gannet"), h.read("tern", h.session("working", 6)), health=healths)
    assert row(t)[2] == f"since {LONG_AT}. tern is strained. gannet has no current snapshot. {NEVER}"


RESTARTED = (f"What it was doing is not known: gannet has given no usable snapshot since the server started at "
             f"{LONG_AT}.")


@pytest.mark.parametrize("machine", [LANES["no answer"][0], LANES["unreadable"][0]], ids=["no answer", "unreadable"])
def test_a_down_machine_after_a_server_restart(machine):
    for health in (None, [h.health("gannet", DOWN)], [h.health("gannet", AWAY)], [h.health("gannet", UP)]):
        assert row(draw(h.lane(6), machine, health=health, heard_since=h.LONG_AGO))[2] == RESTARTED
        assert row(draw(h.lane(6), machine, health=health))[2] == NEVER
    # It says nothing about a machine that was heard from.
    t = draw(h.lane(6), h.old("gannet", ON_SIX), health=[h.health("gannet", DOWN)], heard_since=h.LONG_AGO)
    assert row(t)[2] == HEARD


def test_a_session_elsewhere_hides_the_own_machines_health():
    healths = [h.health("gannet", DOWN), h.health("plover", UP)]
    t = draw(h.lane(6), h.missing("gannet"), h.read("plover", h.session("working", 6)), health=healths)
    assert row(t) == ("working", "a session is working on Issue-6 (on plover)",
                      f"since {LONG_AT}. gannet has no current snapshot. {NEVER}")
    assert cue(t) == "l-working" and "machine down" not in text_of(t, by_id(t, "lane-0"))
    assert machine_line(t).startswith("gannet: down (")


def test_the_machine_that_is_down_is_told_of_first():
    healths = [h.health("gannet", UP), h.health("tern", DOWN)]
    t = draw(h.lane(6), h.old("gannet"), h.old("tern", h.session("working", 6)), health=healths)
    word, why, more = row(t)
    assert (word, why) == ("machine down", "stranded on tern: Issue-6")
    assert more == (f"Last heard from tern at {LONG_AT}: a session was working on Issue-6. "
                    f"Last heard from gannet at {LONG_AT}: no session was on its issues.")


# --- no health, and unknown health --------------------------------------------------------------


def rows(text):
    return text[text.index('<section class="lane"'):text.index("</main>")]


def test_unknown_health_leaves_the_lanes_alone():
    names = ("gannet", "tern", "plover")
    unknown = [h.health(name, UNKNOWN) for name in names]
    pairs = [(page(h.lane(6), machine, last_read=[last] if last else []),
              page(h.lane(6), machine, last_read=[last] if last else [], health=unknown))
             for machine, last, *_ in STANDS]
    pairs.append((view.render_lanes(full_value()), view.render_lanes(full_value(health=unknown))))
    for without, with_unknown in pairs:
        assert rows(with_unknown) == rows(without)
        t = tree(with_unknown)
        lines = [text_of(t, i) for i in find(t, "li") if t.elements[i]["attrs"].get("id", "").startswith("machine-")]
        assert lines and all(": health unknown (" in line for line in lines)


def test_no_health_draws_no_health():
    values = [value(h.lane(6), machine, last_read=[last] if last else [], links=LINKS) for machine, last, *_ in STANDS]
    for got in (*values, full_value()):
        text = main_of(view.render_lanes(got))
        assert not re.search(r'class="[^"]*\b(health|h-\w+|l-stopped|l-away)\b', text)
        assert "monitor.example" not in text


# --- how it looks -------------------------------------------------------------------------------


def shared(selector, *others):
    """Whether one rule of the sheet has the selector and all the others."""
    return any({selector, *others} <= set(selectors(prelude)) for prelude, _ in sheet() if not prelude.startswith("@"))


def test_health_is_never_color_alone():
    assert len(set(view.HEALTH_WORDS.values())) == len(mh.HEALTHS)
    rules = sheet()
    badge = rule(rules, ".h-down b")
    assert badge["text-transform"] == "uppercase" and badge["background"] == "var(--loud)"
    assert badge["padding"].split()[0] == "0"  # a taller line would push the last lane off the screen
    assert rule(rules, ".h-strained b")["text-decoration"] == "underline"
    assert shared(".l-stopped::before", ".l-needs_you::before") and shared(".l-stopped .word", ".l-needs_you .word")
    assert "dotted" in rule(rules, ".l-away::before")["border-left"]
    assert rule(rules, ".l-away .word")["color"] == "var(--muted)"


def test_the_badge_prints():
    for name in (".machines", ".board"):
        found = [decls(body) for prelude, body in sheet() if not prelude.startswith("@") and name in selectors(prelude)]
        for prop in ("print-color-adjust", "-webkit-print-color-adjust"):
            assert [one[prop] for one in found if prop in one] == ["exact"], (name, prop)


# --- the link -----------------------------------------------------------------------------------


def test_the_link_stands_beside_the_health(tmp_path, node):
    healths = [h.health("gannet", STRAINED), h.health("tern", UP)]
    text = page(h.lane(6), h.read("gannet"), h.read("tern"), health=healths, links=LINKS)
    addresses = [ADDRESS, None]
    assert_no_external_resources(text, machine_links=addresses)
    for wrong in ([], [None, ADDRESS]):
        with pytest.raises(AssertionError):
            assert_no_external_resources(text, machine_links=wrong)
    t = tree(text)
    item = by_id(t, "machine-0")
    assert text_of(t, item).startswith(f"gannet: strained{BESIDE} (disk")
    title = t.elements[item]["attrs"]["title"]
    assert "History" not in title and ADDRESS not in title
    assert not find(t, "a", within=by_id(t, "machine-1"))
    with open_page(write(tmp_path, text)) as live:
        assert not live.planted_nodes([], machine_links=addresses).violations
        assert live.planted_nodes([]).violations


def test_a_page_with_health_draws_from_json_alone():
    got = full_value_with_health()
    before = copy.deepcopy(got)
    text = view.render_lanes(got)
    assert view.render_lanes(json.loads(json.dumps(got))) == text and got == before
    assert assert_page_safe(text, []) == got


# --- hostile text, and a page that gets old -----------------------------------------------------


def hostile(text):
    """A value whose first machine is strained and whose first lane's machine is down, with `text` in each place."""
    got = planted(text)
    lane, machine = got["lanes"][0], got["machines"][0]
    figure = {"kind": "disk", "where": text, "value": 97.2, "limit": 95, "unit": "%"}
    machine.update(health={"health": STRAINED, "over": [figure], "why": [text]},
                   link={"label": text, "href": ADDRESS})
    lane["health"] = {"machine": text, "health": DOWN, "silent": text, "no_answer": False, "was_working": False,
                      "stranded": [{"machine": text, "issues": [text]}]}
    lane["state"] = "unknown"
    got["answered_within"] = 90
    return got


@pytest.mark.parametrize("n", range(len(HOSTILE)))
def test_hostile_health(n):
    text, got = HOSTILE[n], hostile(HOSTILE[n])
    lane = got["lanes"][0]
    for kind in (DOWN, AWAY, UP, STRAINED):
        lane["health"]["health"] = kind
        drawn = view.render_lanes(got)
        assert_page_safe(drawn, [text])
        assert_no_external_resources(drawn, machine_links=[ADDRESS])
    t = tree(drawn)
    assert machine_line(t).count(text) == 8  # the five of its snapshot, the figure's place, the reason, the label
    assert row(t)[1] == text and f"{text} is strained." in row(t)[2]
    lane["health"]["health"] = DOWN
    assert row(tree(view.render_lanes(got)))[1] == f"stranded on {text}: {text}"


def test_hostile_health_stays_text(tmp_path, node):
    """One live page with a lane and a machine for each text."""
    each = [hostile(text) for text in HOSTILE]
    got = {**each[0], "sample": False, **{key: [one[key][0] for one in each] for key in ("lanes", "machines")}}
    with opened(tmp_path, got, OLD_AT) as live:
        assert live.planted_nodes(HOSTILE, machine_links=[ADDRESS] * len(HOSTILE)) == Planted([], [], [])


def test_the_late_words_name_a_machine_that_is_down(tmp_path, node):
    """The lane also rests on a recent snapshot whose sessions were read in part. When that one gets old, the lane
    turns unknown and says what it was."""
    machines = [h.missing("gannet"), h.read("tern", h.session("working", 6), not_read=[SESSIONS_UNREAD])]
    got = value(h.lane(6, 7), *machines, health=[h.health("gannet", DOWN), h.health("tern", UP)])
    got["sample"] = False
    t = tree(view.render_lanes(got))
    assert row(t)[0] == "machine down" and got["lanes"][0]["rests_on"] == ["gannet", "tern"]
    assert row(t, block="late")[2] == "Before that: machine down: stranded on gannet: Issue-7"
    with opened(tmp_path, got, h.NOW) as live:
        assert shown(live, 0)[0] == "machine down"
        live.advance(300)
        assert shown(live, 0)[0] == "unknown"
    # With silent machines only, nothing can get old.
    alone = draw(h.lane(6), h.missing("gannet"), health=[h.health("gannet", DOWN)])
    assert not find(alone, "div", ["late"])
