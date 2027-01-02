"""The Do list as one plain value (#296). docs/daily-screen.md, "The Do list", states the rules.

The records, machines and lanes come from helpers_lanes, through the real prefer_records and decide_lanes.
"""

import itertools
import json
import types
from dataclasses import replace
from pathlib import PurePath

import helpers_lanes as h
import pytest
import test_lane_board
import test_lane_states
from test_devagent_commands import HOSTILE
from test_index_page import data_strings
from test_lane_states import ago, hostile_board, hostile_text

from gantry import devagent_commands as dc
from gantry import do_list, lane_board, lane_plan, phases
from gantry.lane_states import NEEDS, PERSON_RULES, STATES, Need
from gantry.links import item_anchor
from gantry.live_snapshot import BY_SERVER
from gantry.machine_health import AWAY, DOWN, UP
from gantry.roots import Root, Roots

pytestmark = pytest.mark.verifies("gantry:FR-42")

NO_ROOTS = Roots(())
PAGES = ("harbor", "quarry")
OPTIONS = {"roots": NO_ROOTS, "pages": PAGES, "fires": False, "reasons": [], "limit": 120, "sample": False}
CI = "waiting (16): tests: pending"
WAIT = "waiting (8): waiting for merge"
SHIPPED = h.entry("MR https://example.org/o/harbor/pull/41", 90, step="ship")
ANSWERED = h.QUESTION + ("\n## Answer\n\nOption:      east\nText:        (none)\n"
                         "Answered:    2026-01-20T10:00:00+00:00\nBy:          in session\n")
ANSWER_EAST, ANSWER_WEST = (f"/devagent:answer harbor Issue-6 01 {one}" for one in ("east", "west"))
NEXT, WHERE, CLEAR = "/devagent:next harbor --auto", "/devagent:where harbor", "/clear"


def opened(issue):
    return f"DEVAGENT_ACTIVE_PROJECT=harbor DEVAGENT_ACTIVE_ISSUE={h.name(issue)} claude"


def question(issue, text=h.QUESTION):
    return text.replace("Issue-6", h.name(issue))


def inputs(lanes, *machines, health=None, sites=None, glyphs=None, **parts):
    """What read_lanes gives for these, with the sites' data that the links of loose issues come from."""
    listed = list(lanes) if isinstance(lanes, (list, tuple)) else [lanes]
    data = {"harbor": h.leaves_for(listed, glyphs or {}), "quarry": None, **(sites or {})}
    sites = {name: one and lane_board.plain_site(one) for name, one in data.items()}
    return replace(test_lane_board.inputs(listed, *machines, sites=data, health=health, **parts),
                   planning=types.SimpleNamespace(sites=sites))


def do(*args, options=None, **parts):
    return do_list.do_value(inputs(*args, **parts), **{**OPTIONS, **(options or {})})


def items(value):
    return [*value["decide"], *value["quick"], *value["start"]]


def only(value):
    (item,) = items(value)
    return item


def rows(value):
    return [(group, item["kind"], item["issue"] or item["machine"])
            for group in ("decide", "quick", "start") for item in value[group]]


def commands(item):
    """Every command of the item, in the order the page shows them."""
    return [c for c in [option["command"] for option in item["options"]] + [step["command"] for step in item["steps"]]
            if c is not None]


# --- groups and order -------------------------------------------------------------------------


def test_group_and_order():
    lanes = [h.lane(1, title="a"), h.lane(2, title="b"), h.lane(3, title="c"), h.lane(4, title="d"),
             h.lane(5, title="e"), h.lane(6, title="f"), h.lane(7, title="g"), h.lane(8, title="h"),
             h.lane(9, title="i"), h.lane(10, title="j"), h.lane(11, machine="tern", title="k")]
    leaves = [*(h.leaf(n) for n in range(1, 10)), h.leaf(10, depends_on=["Issue-1"]), h.leaf(11)]
    got = do(lanes, h.read(
        "gannet",
        h.record(1, stuck=question(1).replace("09:00", "08:00")),
        h.record(2, stuck=h.stuck_text("2026-01-20T08:30:00+00:00")),
        h.record(3), h.session("needs_operator", 3, since=ago(100)),
        h.record(4), h.session("idle", 4, since=ago(90)),
        h.record(5), h.session("idle", 5, since=ago(80), stopped_before=h.BREAK),
        h.record(6, h.merging(WAIT, minutes=70)),
        h.record(7, h.merging(CI, minutes=60)),
        h.record(8, stuck=question(8, ANSWERED).replace("09:00", "11:30"))),
        h.missing("tern"), sites={"harbor": h.site(*leaves)},
        health=[h.health("gannet", UP), h.health("tern", DOWN)])
    assert rows(got) == [
        ("decide", "question", "Issue-1"),  # Issue-10 waits for it
        ("decide", "stuck", "Issue-2"), ("decide", "asked", "Issue-3"), ("decide", "stopped", "Issue-4"),
        ("decide", "down", "tern"),  # no snapshot says since when
        ("quick", "phase_break", "Issue-5"), ("quick", "merge", "Issue-6"), ("quick", "merge_again", "Issue-7"),
        ("quick", "unfinished", "Issue-8"),
        ("start", "next", "Issue-9")]
    assert got["reference"] == "2026-01-20T12:00:00Z"


def test_items_that_hold_up_others_come_first():
    def order(*waits):
        return [issue for *_, issue in rows(do(
            h.lane(5, 6, 7, 8), h.read("gannet", *(h.record(n, stuck=h.stuck_text(f"2026-01-20T0{n}:00:00+00:00"))
                                                  for n in (5, 6, 7)), waits=waits)))]

    assert order() == ["Issue-5", "Issue-6", "Issue-7"]
    assert order((8, "Issue-7")) == ["Issue-7", "Issue-5", "Issue-6"]
    # A machine that is down holds up what an issue stranded on it holds up.
    got = do([h.lane(5), h.lane(6, machine="tern", title="stone"), h.lane(8, title="late")],
             h.read("gannet", h.record(5, stuck=h.STUCK), waits=[(8, "Issue-6")]), h.missing("tern"),
             health=[h.health("gannet", UP), h.health("tern", DOWN)])
    assert [item["kind"] for item in got["decide"]] == ["down", "stuck"]


def test_unknown_time_is_last():
    got = do([h.lane(5), h.lane(6, title="stone")], h.read(
        "gannet", h.record(5), h.session("needs_operator", 5, since=None), h.record(6, stuck=h.STUCK)))
    assert rows(got) == [("decide", "stuck", "Issue-6"), ("decide", "asked", "Issue-5")]
    assert got["decide"][1]["since"] is None


def test_start_next_is_in_plan_order():
    got = do([h.lane(8), h.lane(7, title="stone"), h.lane(h.held(6), title="late")], h.read("gannet"))
    assert rows(got) == [("start", "next", "Issue-8"), ("start", "next", "Issue-7")]
    got = do(h.lane(6), h.read("gannet", waits=[(6, "quarry:Issue-2")]))
    assert got["start"] == []  # a lane whose next issue waits is not listed


# --- what each item says ----------------------------------------------------------------------

ITEMS = {
    "question": ([h.record(6, stuck=h.QUESTION)], [ANSWER_EAST, ANSWER_WEST]),
    "unfinished": ([h.record(6, stuck=ANSWERED)], ["/devagent:answer harbor Issue-6 01 --finish"]),
    "stuck": ([h.record(6, stuck=h.STUCK)], []),
    "asked": ([h.record(6), h.session("needs_operator", 6)], []),
    "stopped": ([h.record(6), h.session("idle", 6)], []),
    "phase_break": ([h.record(6), h.session("idle", 6, stopped_before=h.BREAK)], [CLEAR, NEXT]),
    "merge": ([h.record(6, h.merging(WAIT))], []),
    "merge_again": ([h.record(6, h.merging(CI, minutes=40))], ["/devagent:mergemr harbor Issue-6"]),
}


@pytest.mark.parametrize("kind", ITEMS)
def test_commands_of_each_item(kind):
    content, expected = ITEMS[kind]
    item = only(do(h.lane(6), h.read("gannet", *content)))
    assert (item["kind"], commands(item), item["no_command"]) == (kind, expected, None)
    assert (item["site"], item["issue"], item["machine"], item["seen"]) == ("harbor", "Issue-6", "gannet", None)
    assert (item["title"], item["href"]) == ("Work Issue-6", "sites/harbor.html#leaf-Issue-6")
    assert item["anchor"] == "item-harbor%3AIssue-6" and item["why"]


@pytest.mark.parametrize(("issue", "text", "expected"), [
    (6, h.NEW, [opened(6), "/devagent:pull harbor 6 --origin", NEXT]),
    ("Issue-Fork-6", h.NEW, [opened("Issue-Fork-6"), "/devagent:pull harbor 6 --fork", NEXT]),
    (6, h.PARKED, [opened(6), "/devagent:resume harbor Issue-6", NEXT]),
    (6, h.OPEN, [opened(6), NEXT]),
])
def test_commands_that_start_an_issue(issue, text, expected):
    item = only(do(h.lane(issue), h.read("gannet", h.record(issue, text))))
    assert (item["kind"], commands(item)) == ("next", expected)
    assert item["steps"][0]["say"] == "in the project's folder on gannet, in Git Bash on Windows"


def test_every_kind_is_covered():
    assert {*ITEMS, "next", "down", "away"} == set(do_list.KINDS)
    assert {*ITEMS} == {*NEEDS, "unfinished"}


@pytest.mark.parametrize("rule", [*sorted(PERSON_RULES), "9"])
def test_pull_request_words(rule):
    def said(*log):
        text = h.checklist("x pull", "? mergemr", log=[*log, h.entry(f"waiting ({rule}): a reason")])
        kept = inputs(h.lane(6), h.read("gannet", h.record(6, text)))
        if rule not in PERSON_RULES:  # a rule that a later Gantry may make one that waits for a person
            (lane,) = kept.board.lanes
            needs = (Need("merge", "harbor", "Issue-6", "gannet", None, False, rule),)
            kept = replace(kept, board=replace(kept.board, lanes=(replace(lane, needs=needs),)))
        return only(do_list.do_value(kept, **OPTIONS))["why"][0]

    words = {"2": "merge {pull} by hand: devagent has no address for it",
             "5": "merge {pull}: it is a draft, so make it ready first",
             "6": "merge {pull}: it is stacked on another branch, so that one comes first",
             "8": "merge {pull}: devagent waits for you to do it",
             "gate": "settle its merge gate in mr.md (it is open or cannot be read), then run the merge step again",
             "9": "its merge step waits for you (rule 9)"}
    assert said(SHIPPED) == words[rule].format(pull="pull request 41")
    assert said() == words[rule].format(pull="its pull request")
    # A later line in another form hides the number, rather than let an older one stand for it.
    assert said(SHIPPED, h.entry("see pull 7", 80, step="ship")) == words[rule].format(pull="its pull request")


# --- each kind of source ----------------------------------------------------------------------

NEED_KINDS = {kind: content for kind, (content, _) in ITEMS.items()}
HELD_KINDS = ("question", "unfinished", "stuck")
PART = [("transcripts", "a reason")]


@pytest.mark.parametrize("kind", ITEMS)
def test_source_table(kind):
    content = NEED_KINDS[kind]
    lane = h.lane(6)
    for machine in (h.read("gannet", *content), h.read("gannet", *content, not_read=PART)):
        item = only(do(lane, machine))
        assert (item["kind"], item["seen"], item["machine"]) == (kind, None, "gannet")
    kept = h.snapshot("gannet", *content, taken_at=h.LONG_AGO)
    for got in (do(lane, h.old("gannet", *content)), do(lane, h.missing("gannet"), last_read=[kept])):
        if kind in HELD_KINDS:
            item = only(got)
            assert (item["kind"], item["seen"], item["machine"]) == (kind, "2026-01-20T03:00:00Z", "gannet")
        else:
            assert items(got) == []
    assert items(do(lane, h.missing("gannet"))) == []
    assert items(do(lane, h.missing("gannet", BY_SERVER))) == []


@pytest.mark.parametrize("kind", [*HELD_KINDS, "merge"])
def test_only_the_planning_copy_has_it(kind):
    item = only(do(h.lane(6), h.missing("gannet"), planning=NEED_KINDS[kind]))
    assert (item["kind"], item["machine"], item["seen"]) == (kind, None, None)


def test_start_next_needs_a_current_machine():
    for machine in (h.old("gannet"), h.missing("gannet"), h.read("gannet", not_read=[("sessions", "a reason")])):
        assert items(do(h.lane(6), machine)) == []
    assert only(do(h.lane(6), h.read("gannet", not_read=PART)))["kind"] == "next"


def test_an_issue_in_no_lane_has_an_item():
    site = h.site(h.leaf(1), h.leaf(6))
    item = only(do(h.lane(h.held(1)), h.read("gannet", h.record(6, stuck=h.QUESTION)), sites={"harbor": site}))
    assert (item["kind"], item["title"]) == ("question", "Issue-6")
    assert item["href"] == "sites/harbor.html#leaf-Issue-6" and commands(item) == [ANSWER_EAST, ANSWER_WEST]


def test_no_link_to_a_page_that_is_not_there():
    content = [h.record(6, stuck=h.QUESTION)]
    assert only(do(h.lane(6), h.read("gannet", *content), options={"pages": ()}))["href"] is None
    item = only(do(h.lane(6), h.read("gannet", *content), sites={"harbor": h.site(h.leaf(1))}))
    assert (item["title"], item["href"]) == ("Issue-6", None)


# --- one item for an issue --------------------------------------------------------------------


def test_one_item_for_an_issue_with_two_needs():
    machine = h.read("gannet", h.record(6, stuck=h.QUESTION), h.session("idle", 6, stopped_before=h.BREAK))
    # A lane plan never has an issue in two lanes: read_lane_plan leaves the second one out.
    for lanes in (h.lane(6), [h.lane(6), h.lane(6, title="stone")]):
        item = only(do(lanes, machine))
        assert (item["kind"], commands(item)) == ("question", [ANSWER_EAST, ANSWER_WEST])
        assert item["why"] == ["Issue-6 holds a question for you", "the session on Issue-6 stopped at a phase break"]


def test_a_need_on_another_machine_names_it():
    """The item is on the machine of its first need; each other machine is in the sentence of its own need."""
    asks = "the session on Issue-6 waits for you"
    question_on_tern = h.old("tern", h.record(6, stuck=h.QUESTION))
    item = only(do(h.lane(6), h.read("gannet", h.record(6), h.session("needs_operator", 6)), question_on_tern,
                   last_read=[question_on_tern.snapshot]))
    assert (item["kind"], item["machine"], item["seen"] is None) == ("question", "tern", False)
    assert item["why"][:3] == ["Issue-6 holds a question for you", f"{asks} (on gannet)", "reply in that session"]
    item = only(do(h.lane(6), *(h.read(name, h.record(6), h.session("needs_operator", 6, since=ago(minutes)))
                                for name, minutes in (("gannet", 5), ("tern", 50)))))
    others = {"gannet": "tern", "tern": "gannet"}[item["machine"]]
    assert [why for why in item["why"] if why.startswith(asks)] == [asks, f"{asks} (on {others})"]


@pytest.mark.parametrize("minutes", [(5, 50), (5, 5)])
def test_two_sessions_on_one_issue_are_told_apart(minutes):
    """Also when both wait since the same moment; what is the same for both is said once."""
    sessions = [h.session("needs_operator", 6, since=ago(since), waiting_for=f"a {name} permit", id=name, name=name)
                for name, since in zip(("quay", "crane"), minutes, strict=True)]
    item = only(do(h.lane(6), h.read("gannet", h.record(6), *sessions)))
    told = [(part["label"], part["text"]) for part in item["parts"]]
    for name in ("quay", "crane"):
        assert told[told.index(("Session", name)) + 1] == ("It waits for", f"a {name} permit")
    assert len(told) == 4 and len(set(item["why"])) == len(item["why"])
    stopped = h.session("idle", 6, stopped_before=h.BREAK, name="quay")
    assert only(do(h.lane(6), h.read("gannet", h.record(6), stopped)))["parts"] == [{"label": "Session", "text": "quay"}]


def test_an_item_waits_since_its_longest_wait():
    late = h.session("needs_operator", 6, since=ago(50))
    got = do([h.lane(6), h.lane(5, title="stone")], h.read(
        "gannet", h.record(6), h.session("needs_operator", 6, since=ago(5)), replace(late, id="late"),
        h.record(5), h.session("needs_operator", 5, since=ago(20))))
    assert [(item["issue"], item["since"]) for item in got["decide"]] == [
        ("Issue-6", "2026-01-20T11:10:00Z"), ("Issue-5", "2026-01-20T11:40:00Z")]


# --- what comes before a command --------------------------------------------------------------


def stopped_with(*content, **parts):
    return do([h.lane(6), h.lane(7, title="stone")], h.read(
        "gannet", h.record(6), h.session("idle", 6, stopped_before=h.BREAK), *content, **parts))["quick"][0]


@pytest.mark.parametrize(("content", "parts", "first"), [
    ([h.record(7)], {}, True),
    ([h.session("working", 7)], {}, True),
    ([h.session("working", None)], {}, False),
    ([replace(h.session("working", 7), issue=None)], {}, True),
    ([], {"not_read": PART}, True),
    ([], {}, False),
    ([h.record(7, h.PARKED)], {}, False),
    ([h.record(7, h.DONE)], {}, False),
    ([h.record(7, h.NEW)], {}, False),
    ([h.record(7, site="quarry")], {}, False),
])
def test_the_check_comes_first_when_another_issue_may_be_in_progress(content, parts, first):
    item = stopped_with(*content, **parts)
    assert commands(item) == ([WHERE] if first else []) + [CLEAR, NEXT]
    if first:
        assert item["steps"][0]["say"].endswith("go on only when it prints Issue-6")


def test_another_session_of_the_project_is_named():
    words = ("another session of this project is on gannet; both work in one checkout unless the project uses "
             "worktrees")
    assert words not in stopped_with()["why"]  # its own session does not count
    assert words in stopped_with(h.session("working", 7))["why"]
    lanes = [h.lane(6), h.lane(7, title="stone")]
    got = do(lanes, h.read("gannet", h.record(7), h.session("working", 7)))
    assert words in got["start"][0]["why"]
    assert words not in do(lanes, h.read("gannet", h.session("working", 2, site="quarry")))["start"][0]["why"]


# --- when there is no command -----------------------------------------------------------------


@pytest.mark.parametrize("hostile", HOSTILE.values(), ids=HOSTILE)
def test_a_hostile_part_leaves_the_item_without_a_command(hostile):
    bad = "Issue-6" + hostile
    for kind, content in NEED_KINDS.items():
        if not ITEMS[kind][1]:
            continue
        moved = [replace(one, issue=bad) for one in content]
        item = only(do(h.lane(bad), h.read("gannet", *moved)))
        assert (item["kind"], commands(item)) == (kind, [])
        assert item["no_command"] == dc.NO_COMMAND_WHY.format(part="issue name")
    for text in (h.NEW, h.PARKED, h.OPEN):
        item = only(do(h.lane(bad), h.read("gannet", h.record(bad, text))))
        assert (commands(item), item["no_command"]) == ([], dc.NO_COMMAND_WHY.format(part="issue name"))
    # The site's name is devagent's own, and the config refuses such a one. The form refuses it too.
    name = "har" + hostile + "bor"
    lane = h.lane(6, sites=(name,))
    data = {name: h.site(h.leaf(6), site_name=name)}
    for kind, content in NEED_KINDS.items():
        if ITEMS[kind][1]:
            item = only(do(lane, h.read("gannet", *(replace(one, site=name) for one in content),
                                        projects=(name,)), sites=data))
            assert (commands(item), item["no_command"]) == ([], dc.NO_COMMAND_WHY.format(part="site name"))
    # A question's own parts: a bad number is no number, and a bad option is no option.
    for old, new, why in (
            ("Issue-6 01 east", f"Issue-6 0{hostile}1 east", dc.NO_COMMAND_WHY.format(part="question number")),
            ("`west`", f"`we{hostile}st`", do_list.OPTIONS_NOT_READ)):
        item = only(do(h.lane(6), h.read("gannet", h.record(6, stuck=h.QUESTION.replace(old, new)))))
        assert (item["kind"], commands(item), item["no_command"]) == ("question", [], why)


@pytest.mark.parametrize("change", [
    lambda text: text.replace("- `west` The west quay.", "- west The west quay."),
    lambda text: text.replace("## Evidence", "## Options\n\n- `north` The north quay.\n\n## Evidence"),
    lambda text: text.replace("- `east` (recommended) The east quay.\n- `west` The west quay.\n", ""),
], ids=["malformed", "repeated", "none"])
def test_an_option_that_could_not_be_read_withholds_all(change):
    item = only(do(h.lane(6), h.read("gannet", h.record(6, stuck=change(h.QUESTION)))))
    assert (item["kind"], commands(item)) == ("question", [])
    assert item["no_command"] == "no command, because not every option could be read"
    assert "Which berth?" in item["more"][-1]["text"]  # the text as it is, since a part was not read


def test_a_damaged_answer_has_no_finish_command():
    damaged = ANSWERED.replace("Option:      east", "Option:      south")
    item = only(do(h.lane(6), h.read("gannet", h.record(6, stuck=damaged))))
    assert (item["kind"], commands(item)) == ("unfinished", [])
    assert item["no_command"] == "no command, because its answer could not be read"


UNUSABLE = {
    "checklist_no_steps": "## Revision 1\n\nno step\n",
    "checklist_active_block_empty": "## Revision 1\n\n-  [x] pull\n- [x]  0. pull\n\n## Revision 2\n",
    "checklist_bad_glyph": "## Revision 1\n\n- [Q]  0. pull\n- [~]  1. draft\n",
}


@pytest.mark.parametrize("problem", phases.WHY_PROBLEM)
def test_an_unusable_checklist_gives_no_command(problem):
    words = f"no command, because its checklist cannot be used: {phases.WHY_PROBLEM[problem]}"
    record = h.record(6, UNUSABLE[problem])
    stop = do(h.lane(6), h.read("gannet", record, h.session("idle", 6, stopped_before=h.BREAK)))
    for item in (only(stop), *do(h.lane(6), h.read("gannet", record))["start"]):
        assert (commands(item), item["no_command"]) == ([], words)
    assert only(stop)["kind"] == "phase_break"


def test_records_that_are_not_known_give_no_command():
    machine = h.read("gannet", h.session("idle", 6, stopped_before=h.BREAK),
                     not_read=[("checklist", "a bad byte", "harbor", "Issue-6")])
    item = only(do(h.lane(6), machine))
    assert (item["kind"], commands(item)) == ("phase_break", [])
    assert item["no_command"] == "no command, because its checklist cannot be used: a bad byte"


def test_a_phase_break_that_another_machine_may_have_picked_up():
    """#361 left this open: both lists were read in part, and a third, current machine works elsewhere in the lane."""
    part = {"not_read": [("sessions", "a reason")]}
    got = do(h.lane(6, 7), h.read("gannet", h.record(6), h.session("idle", 6, stopped_before=h.BREAK), **part),
             h.read("tern", h.record(6), h.session("working", 6), **part),
             h.read("plover", h.record(7), h.session("working", 7)))
    item = only(got)
    assert (item["kind"], item["machine"], commands(item)) == ("phase_break", "gannet", [])
    assert item["no_command"] == "no command, because another session is on it, on tern"


# --- texts ------------------------------------------------------------------------------------


def test_what_a_question_shows():
    item = only(do(h.lane(6), h.read("gannet", h.record(6, stuck=h.QUESTION.replace(
        "- `west` The", "- `west` [grant: scope +1] The")))))
    assert item["parts"] == [{"label": "Question", "text": "Which berth?"}, {"label": "Impediment", "text": "Two fit."}]
    assert item["options"] == [
        {"id": "east", "text": "The east quay.", "tags": [], "recommended": True, "command": ANSWER_EAST},
        {"id": "west", "text": "The west quay.", "tags": ["grant: scope +1"], "recommended": False,
         "command": ANSWER_WEST}]
    assert item["more"] == [{"label": "Evidence", "text": "The tide table."}]


def test_a_past_question_keeps_its_options_and_says_when_it_was_seen():
    item = only(do(h.lane(6), h.old("gannet", h.record(6, stuck=h.QUESTION))))
    assert (item["seen"], item["since"]) == ("2026-01-20T03:00:00Z", "2026-01-20T09:00:00Z")
    assert commands(item) == [ANSWER_EAST, ANSWER_WEST] and item["no_command"] is None


def test_what_a_stuck_file_shows():
    item = only(do(h.lane(6), h.read("gannet", h.record(6, stuck=h.STUCK))))
    assert item["parts"] == [{"label": "Step", "text": "2 draft"}, {"label": "Reason", "text": "no crane"}]
    told = "Kind:        alarm\n" + h.STUCK + "\nThe quay."
    item = only(do(h.lane(6), h.read("gannet", h.record(6, stuck=told))))
    assert item["parts"][-1] == {"label": "Text", "text": "The quay."}


@pytest.mark.parametrize("state", ["needs_operator", "idle"])
def test_said_and_left_out(state):
    def item(left_out=False, **fields):
        machine = h.read("gannet", h.record(6), h.session(state, 6, **fields))
        return only(do(h.lane(6), replace(machine, snapshot=replace(machine.snapshot, text_left_out=left_out))))

    left_out = "the machine service leaves out what sessions said"
    told = item(last_said="Shall I go on?", waiting_for="a permission")
    assert told["more"] == [{"label": "The last thing it said", "text": "Shall I go on?"}]
    assert {"label": "It waits for", "text": "a permission"} in told["parts"] and left_out not in told["why"]
    assert item()["more"] == [] and "what it last said is not known" in item()["why"]
    assert item(left_out=True)["more"] == [] and left_out in item(left_out=True)["why"]


def test_evidence_and_last_words_are_both_there():
    item = only(do(h.lane(6), h.read("gannet", h.record(6, stuck=h.QUESTION),
                                     h.session("needs_operator", 6, last_said="Help."))))
    assert [more["label"] for more in item["more"]] == ["Evidence", "The last thing it said"]


# --- machines ---------------------------------------------------------------------------------


def test_down_is_one_item_with_every_lanes_issues():
    lanes = [h.lane(1, 2, machine="tern"), h.lane(3, machine="tern", title="stone"), h.lane(h.held(4), title="late")]
    last = h.snapshot("tern", h.record(5), h.session("working", 5), taken_at=h.LONG_AGO)
    got = do(lanes, h.read("gannet"), h.missing("tern"), last_read=[last],
             sites={"harbor": h.site(*(h.leaf(n) for n in range(1, 6)))},
             health=[h.health("gannet", UP), h.health("tern", DOWN)])
    item = only(got)
    assert (item["kind"], item["machine"], item["issue"], commands(item)) == ("down", "tern", None, [])
    assert item["parts"] == [{"label": "Stranded on it", "text": "harbor:Issue-1, harbor:Issue-2, harbor:Issue-3, "
                                                                 "harbor:Issue-5"}]
    assert item["anchor"] == "item-tern" and item["since"] == "2026-01-20T03:00:00Z"
    # It is there when nothing is stranded on it, too.
    got = do(h.lane(h.held(4)), h.read("gannet"), h.missing("tern"),
             health=[h.health("gannet", UP), h.health("tern", DOWN)])
    assert only(got)["parts"] == []


def test_away_is_an_item_only_when_a_session_was_working():
    healths = [h.health("tern", AWAY)]
    for state, there in (("working", True), ("waiting_on_job", True), ("idle", False), ("needs_operator", False)):
        last = h.snapshot("tern", h.record(6), h.session(state, 6), taken_at=h.LONG_AGO)
        got = do(h.lane(6, machine="tern"), h.missing("tern"), last_read=[last], health=healths)
        assert [item["kind"] for item in items(got)] == (["away"] if there else [])
    assert items(do(h.lane(6, machine="tern"), h.missing("tern"), health=healths)) == []


# --- the value as a whole ---------------------------------------------------------------------


def test_a_command_is_not_rewritten():
    roots = Roots(tuple(Root(PurePath(path), PurePath(path), name, "directory", False)
                        for name, path in (("devagent", "/devagent"), ("other", "/clear"))))
    told = h.QUESTION.replace("Two fit.", "See /devagent:answer and /clear.")
    options = {"roots": roots}
    item = only(do(h.lane(6), h.read("gannet", h.record(6, stuck=told)), options=options))
    assert commands(item) == [ANSWER_EAST, ANSWER_WEST]
    assert "/devagent" not in item["parts"][1]["text"] and "/clear" not in item["parts"][1]["text"]
    item = only(do(h.lane(6), h.read("gannet", *NEED_KINDS["phase_break"]), options=options))
    assert commands(item) == [CLEAR, NEXT]


def test_hostile_text_never_raises():
    text = hostile_text()
    for board_inputs in hostile_board(build=inputs):
        value = do_list.do_value(board_inputs, **OPTIONS)
        json.dumps(value).encode("ascii")
        assert all(one.encode("utf-8") for one in data_strings(value))  # a page can write each
        assert not any(text in command for item in items(value) for command in commands(item))
    assert item_anchor("a b") == "item-a%20b"


def test_it_changes_nothing_it_is_given():
    given = inputs(h.lane(6, 7), h.read("gannet", *NEED_KINDS["question"], h.record(7)))
    before = repr(given)
    assert do_list.do_value(given, **OPTIONS) == do_list.do_value(given, **OPTIONS) and repr(given) == before


# --- what is running --------------------------------------------------------------------------


def running(value):
    return [one["text"] for one in value["running"]]


def test_waiting_on_its_own_job_is_running():
    got = do(h.lane(6, 7, 8), h.read("gannet", h.record(6), h.session("waiting_on_job", 6), h.record(7),
                                     h.session("working", 7), h.session("working", 7), h.session("working"),
                                     replace(h.session("working"), site="harbor")))
    assert items(got) == [] and got["state"] == "unchecked"
    assert running(got) == ["harbor:Issue-6, on gannet", "harbor:Issue-7, on gannet",
                            "a session whose issue is not known, on gannet",
                            "a session of harbor whose issue is not known, on gannet"]
    assert got["running"][0]["href"] == "sites/harbor.html#leaf-Issue-6" and got["running"][2]["href"] is None
    # What an old snapshot says is no longer running, and an issue with an item is not listed twice.
    assert running(do(h.lane(6), h.old("gannet", h.record(6), h.session("working", 6)))) == []
    got = do(h.lane(6), h.read("gannet", h.record(6, stuck=h.STUCK), h.session("working", 6)))
    assert running(got) == [] and only(got)["kind"] == "stuck"


# --- what could not be confirmed --------------------------------------------------------------

NO_ISSUE = "the session berth on gannet {what}, and its issue is not known"


def test_a_machine_that_is_missing_old_or_read_in_part_is_named():
    lanes = [h.lane(6), h.lane(7, title="stone")]
    late = ", so nothing is known of the lanes cranes, stone"
    for machine, line in (
            (h.missing("gannet"), "gannet: a reason" + late),
            (h.old("gannet"), "gannet: a reason" + late),
            (h.read("gannet", not_read=[("sessions", "no list")]), "gannet: sessions not read: no list" + late),
            (h.read("gannet", not_read=[("transcripts", "no folder")]), "gannet: transcripts not read: no folder"),
            (h.read("gannet", not_read=[("dependencies", "a bad byte", "harbor")]),
             "gannet: dependencies of harbor not read: a bad byte"),
            (h.missing("gannet", BY_SERVER), "gannet: not read by a build" + late)):
        got = do(lanes, machine)
        assert got["unconfirmed"] == [line]
        if "transcripts" not in line and "dependencies" not in line:
            assert (got["state"], got["text"]) == ("cannot-confirm", f"cannot confirm: {line}")
        assert got["checked"] is None and got["state"] != "none"


def test_a_machine_with_an_item_is_not_named_twice():
    healths = [h.health("gannet", DOWN)]
    got = do(h.lane(6), h.missing("gannet"), health=healths)
    assert only(got)["kind"] == "down" and got["unconfirmed"] == []
    assert "nothing is known of the lane cranes" in only(got)["why"]
    assert (got["state"], got["text"]) == ("needs-unconfirmed",
                                           "1 thing needs you; cannot confirm the list is complete")
    got = do(h.lane(6), h.missing("gannet"), health=[h.health("gannet", AWAY)])
    assert items(got) == []
    assert got["unconfirmed"] == ["gannet: it travels and is out of reach, so nothing is known of the lane cranes"]


def test_an_unknown_session_lane_or_record_is_named():
    def lines(*content, lanes=h.lane(6), **parts):
        got = do(lanes, h.read("gannet", *content, **parts))
        assert got["state"] in ("cannot-confirm", "needs-unconfirmed") and got["checked"] is None
        return got["unconfirmed"]

    assert lines(h.record(6), h.session("unknown", 6, name="berth")) == [
        "what the session berth on harbor:Issue-6 is doing is not known"]
    assert lines(h.record(6), h.session("unknown", name="berth")) == [
        "what the session berth on gannet is doing is not known"]
    bad = ("checklist", "a bad byte", "harbor", "Issue-6")
    assert lines(not_read=[bad]) == ["gannet: checklist of harbor:Issue-6 not read: a bad byte",
                                     "the records of harbor:Issue-6 are not known: a bad byte"]
    assert lines(h.record(6, UNUSABLE["checklist_no_steps"])) == [
        "the checklist of harbor:Issue-6 cannot be used: checklist.md has no step line"]
    assert lines(lanes=h.lane(complete=False)) == [
        "cranes: some entries of this lane could not be read from the lane plan"]


@pytest.mark.parametrize(("fields", "what"), [
    ({"state": "needs_operator"}, "waits for you"),
    ({"state": "idle", "stopped_before": h.BREAK}, "stopped at a phase break"),
])
def test_a_session_with_no_issue_that_asks_is_named(fields, what):
    got = do(h.lane(h.held(6)), h.read("gannet", h.session(**fields, name="berth")))
    assert got["unconfirmed"] == [NO_ISSUE.format(what=what)] and got["state"] == "cannot-confirm"
    assert do(h.lane(h.held(6)), h.read("gannet", h.session("idle")))["unconfirmed"] == []


@pytest.mark.parametrize("kind", lane_plan.KINDS)
def test_a_lane_plan_that_hides_something_is_named(kind):
    problem = lane_plan.LaneProblem(kind, "lane[1]", "a fault.")
    got = do(h.lane(h.held(6)), h.read("gannet"), problems=[problem])
    harmless = kind in (lane_plan.REPEATED_ISSUE, lane_plan.NO_LEAF)
    assert got["unconfirmed"] == ([] if harmless else ["the lane plan, lane[1]: a fault."])


def test_a_parted_copy_with_a_stuck_file_is_named():
    a, b, c = (h.entry(f"entry {n}", 100 - n, step="draft") for n in range(3))

    def copy(*log, **more):
        return h.record(6, h.checklist("x pull", "~ draft", log=log), **more)

    other = h.stuck_text("2026-01-20T08:00:00+00:00")
    got = do(h.lane(6), h.read("gannet", copy(a, b, stuck=h.STUCK)), h.read("tern", copy(a, c, stuck=other)))
    unused = {"gannet": "tern", "tern": "gannet"}[only(got)["machine"]]
    assert got["unconfirmed"] == [f"another copy of harbor:Issue-6, on {unused}, has a STUCK file"]
    # A copy that is only older, or whose log is the same, on a machine; an older planning copy lags by design.
    for log in ((a,), (a, b)):
        got = do(h.lane(6), h.read("gannet", copy(a, b, c) if log == (a,) else copy(a, b, stuck=h.STUCK)),
                 h.read("tern", copy(*log, stuck=other)))
        (line,) = got["unconfirmed"]
        assert line.startswith("another copy of harbor:Issue-6, on ") and got["state"] in (
            "cannot-confirm", "needs-unconfirmed")
    got = do(h.lane(6), h.read("gannet", copy(a, b, c)), planning=[copy(a, stuck=other)])
    assert got["unconfirmed"] == []
    got = do(h.lane(6), h.read("gannet", copy(a, c, stuck=h.STUCK)), planning=[copy(a, b, stuck=other)])
    assert only(got)["machine"] == "gannet"
    assert got["unconfirmed"] == ["another copy of harbor:Issue-6, on no machine, has a STUCK file"]
    # An issue that is finished needs nothing that an older copy still has.
    done = h.checklist("x pull", "x cleanup", log=(a, b, c))
    got = do(h.lane(6), h.read("gannet", h.record(6, done)), h.read("tern", copy(a, stuck=other)))
    assert got["unconfirmed"] == []
    # One that is no news: the same STUCK file, or a copy that is only older and has none.
    got = do(h.lane(6), h.read("gannet", copy(a, b, stuck=h.STUCK)), h.read("tern", copy(a, c, stuck=h.STUCK)))
    assert got["unconfirmed"] == []
    got = do(h.lane(6), h.read("gannet", copy(a, b, c)), h.read("tern", copy(a)))
    assert got["unconfirmed"] == []


@pytest.mark.parametrize("loose", [False, True])
def test_a_merge_wait_that_cannot_be_read_is_named(loose):
    """#371: the lane board has no need for one of less than 30 minutes, so nothing else would tell of it."""
    def lines(*messages, minutes=5):
        content = h.record(6, h.merging(*messages, minutes=minutes))
        lane = h.lane(h.held(1)) if loose else h.lane(6)
        return do(lane, h.read("gannet", content))["unconfirmed"]

    for message in ("waiting (tide): a reason", "waiting (two words): a reason", "waiting (22): a reason"):
        assert lines(message) == ["harbor:Issue-6 waits at its merge step, and for what is not known"]
    assert lines() == ["harbor:Issue-6 waits at its merge step, and for what is not known"]
    assert lines(CI) == []
    got = do(h.lane(6), h.missing("gannet"), planning=[h.record(6, h.merging(CI))])
    assert "harbor:Issue-6 waits at its merge step, and for how long is not known" in got["unconfirmed"]


@pytest.mark.parametrize("loose", [False, True])
@pytest.mark.parametrize("unread", ["waiting (tide): a reason", "waiting (two words): a reason",
                                    "waiting (1234): a reason"])
@pytest.mark.parametrize("before", [WAIT, CI])
def test_an_older_merge_wait_never_stands_in_for_one_that_cannot_be_read(before, unread, loose):
    """#371: the older wait's sentence and command are about something else."""
    def got(*log):
        content = h.record(6, h.checklist("x pull", "? mergemr", log=log))
        return do(h.lane(h.held(1)) if loose else h.lane(6), h.read("gannet", content))

    entries = [h.entry(before, 45), h.entry(unread, 5)]
    value = got(*entries)
    assert value["unconfirmed"] == ["harbor:Issue-6 waits at its merge step, and for what is not known"]
    assert items(value) == [] and value["state"] == "cannot-confirm"
    # Read again, and after an entry that is no wait.
    assert only(got(*entries, h.entry(before, 40)))["kind"] in ("merge", "merge_again")
    assert items(got(*entries, h.entry("merge gate met: check the crane", 4))) == []


@pytest.mark.parametrize("loose", [False, True])
@pytest.mark.parametrize("before", [[h.entry(WAIT, 45)], [h.entry(CI, 45)], []])
def test_a_merge_gate_is_a_thing_to_settle(before, loose):
    """#371: the merge comes later, and the gate's own text is not shown."""
    log = [SHIPPED, *before, h.entry("waiting (gate): merge gate open: check the crane", 5)]
    content = h.record(6, h.checklist("x pull", "? mergemr", log=log))
    value = do(h.lane(h.held(1)) if loose else h.lane(6), h.read("gannet", content))
    item = only(value)
    assert item["kind"] == "merge" and value["unconfirmed"] == []
    assert item["why"] == [
        "settle its merge gate in mr.md (it is open or cannot be read), then run the merge step again"]
    assert commands(item) == [] and item["no_command"] is None
    shown = json.dumps(item)
    assert "check the crane" not in shown and "pull request" not in shown


@pytest.mark.parametrize("message", ["waiting (two words): a", "waiting (tide): a"])
def test_a_merge_wait_by_an_unknown_rule_is_run_again_after_30_minutes(message):
    content = h.record(6, h.checklist("x pull", "? mergemr", log=[h.entry(WAIT, 45), h.entry(message, 30)]))
    value = do(h.lane(6), h.read("gannet", content))
    item = only(value)
    assert item["kind"] == "merge_again" and "/devagent:mergemr harbor Issue-6" in commands(item)
    assert value["unconfirmed"] == ["harbor:Issue-6 waits at its merge step, and for what is not known"]


# --- the state --------------------------------------------------------------------------------

NOTHING = (h.lane(h.held(6)), [h.read("gannet")])
START_ONE = (h.lane(6), [h.read("gannet")])
START_TWO = ([h.lane(6), h.lane(7, title="stone")], [h.read("gannet")])
NEEDS_ONE = (h.lane(6), [h.read("gannet", h.record(6, stuck=h.STUCK))])
NEEDS_TWO = (h.lane(6, 7), [h.read("gannet", h.record(6, stuck=h.STUCK), h.record(7, stuck=h.STUCK))])
IN_PART = (h.lane(6, 7), [h.read("gannet", h.record(6, stuck=h.STUCK), h.record(7, stuck=h.STUCK), not_read=PART)])
SILENT = (h.lane(6), [h.missing("gannet")])
OLD_DATA = {"reasons": ["no data-root update recorded"]}
UNCHECKED = ("unchecked", "cannot confirm: this page has not checked its age")


@pytest.mark.parametrize(("given", "options", "state", "text", "comforting"), [
    (NEEDS_ONE, {}, "needs", "1 thing needs you", False),
    (NEEDS_TWO, {"fires": True}, "needs", "2 things need you", False),
    (IN_PART, {}, "needs-unconfirmed", "2 things need you; cannot confirm the list is complete", False),
    (NEEDS_ONE, OLD_DATA, "needs-unconfirmed", "1 thing needs you; cannot confirm the list is complete", False),
    (SILENT, {}, "cannot-confirm",
     "cannot confirm: gannet: a reason, so nothing is known of the lane cranes", False),
    (SILENT, OLD_DATA, "cannot-confirm",
     "cannot confirm: gannet: a reason, so nothing is known of the lane cranes", False),
    (NOTHING, OLD_DATA, "cannot-confirm", "cannot confirm: no data-root update recorded", False),
    (NOTHING, {"fires": True}, "fires-only", "only the fires above", True),
    (START_ONE, {"fires": True}, "fires-only", "only the fires above; 1 lane can start", True),
    (START_TWO, {"fires": True}, "fires-only", "only the fires above; 2 lanes can start", True),
    (START_ONE, {}, "can-start", "nothing to decide; 1 lane can start", True),
    (START_TWO, {}, "can-start", "nothing to decide; 2 lanes can start", True),
    (NOTHING, {}, "none", "nothing needs you", True),
])
def test_state_table(given, options, state, text, comforting):
    lanes, machines = given
    got = do(lanes, *machines, options={**options, "sample": True})
    assert (got["state"], got["text"], got["checked"]) == (state, text, None)
    got = do(lanes, *machines, options=options)
    if comforting:
        assert (got["state"], got["text"]) == UNCHECKED and got["checked"] == {"state": state, "text": text}
    else:
        assert (got["state"], got["text"], got["checked"]) == (state, text, None)


def test_every_state_is_in_the_table():
    rows = next(mark for mark in test_state_table.pytestmark if mark.name == "parametrize").args[1]
    assert {row[2] for row in rows} | {"unchecked"} == set(do_list.DO_STATES)
    assert {row[2] for row in rows if row[4]} == set(do_list.COMFORTING)


def test_can_start_beside_other_things():
    lanes = [h.lane(6), h.lane(7, title="stone")]
    merging = h.record(6, h.merging(WAIT))
    for machines, options, text in (
            ([h.read("gannet", merging)], {}, "1 thing needs you"),
            ([h.read("gannet", merging)], {"fires": True}, "1 thing needs you"),
            ([h.read("gannet", h.record(6, h.DONE)), h.missing("tern")], {}, "cannot confirm: tern: a reason"),
            ([h.read("gannet", h.record(6, h.DONE))], OLD_DATA, "cannot confirm: no data-root update recorded")):
        got = do(lanes, *machines, options=options)
        assert (got["text"], got["checked"], len(got["start"])) == (text, None, 1)


def test_at_build_counts_questions_and_stuck():
    def pair(*content, options=None):
        return do(h.lane(6, 7), h.read("gannet", *content), options=options)["at_build"]

    for stuck in (h.QUESTION, h.STUCK, ANSWERED):
        assert pair(h.record(6, stuck=stuck)) == {
            "state": "none-at-build", "text": "nothing on fire at the last build; 1 thing needs you"}
    assert pair(h.record(6, stuck=h.STUCK), h.record(7, h.merging(WAIT)))["text"].endswith("; 2 things need you")
    assert pair(h.record(6), h.session("needs_operator", 6)) is None
    assert pair() is None
    for options in ({"fires": True}, OLD_DATA):
        assert pair(h.record(6, stuck=h.STUCK), options=options) is None


def test_oldest_and_late_text():
    def clock(*machines, lanes=h.lane(h.held(6)), **options):
        got = do(lanes, *machines, options=options)
        return got["oldest"], got["late_text"]

    gannet, tern = h.read("gannet"), h.read("tern", taken_at=ago(2))
    late = "cannot confirm: {}'s snapshot is no longer current"
    assert clock(gannet, tern) == ("2026-01-20T11:58:00Z", late.format("tern"))
    assert clock(gannet) == ("2026-01-20T11:59:00Z", late.format("gannet"))
    assert clock(*NEEDS_ONE[1], lanes=NEEDS_ONE[0])[0] == "2026-01-20T11:59:00Z"
    assert do(*NOTHING[:1], *NOTHING[1])["limit"] == 120
    # A page that no check changes has nothing to check: the sample, and what could not be confirmed anyway.
    assert clock(gannet, sample=True) == (None, None)
    assert clock(gannet, h.missing("tern")) == (None, None)


def test_lanes_that_could_not_be_worked_out():
    got = do_list.do_value(None, **OPTIONS)
    assert (got["state"], got["text"]) == ("cannot-confirm", "cannot confirm: the lanes could not be worked out")
    assert items(got) == got["running"] == got["unconfirmed"] == [] and got["checked"] is got["at_build"] is None
    assert got.keys() == do(*NOTHING[:1], *NOTHING[1]).keys()


# --- over every state -------------------------------------------------------------------------


def generated():
    """Two machines, each current, read in part, old or missing, and a third, current one on a sibling issue."""
    content = {
        "question": [h.record(6, stuck=h.QUESTION)], "asks": [h.record(6), h.session("needs_operator", 6)],
        "stopped": [h.record(6), h.session("idle", 6)], "merge": [h.record(6, h.merging(WAIT))],
        "break": [h.record(6), h.session("idle", 6, stopped_before=h.BREAK)],
        "works": [h.record(6), h.session("working", 6)], "nothing": [], "done": [h.record(6, h.DONE)],
        "unread": [h.record(6, h.checklist("x pull", "? mergemr", log=[
            h.entry(WAIT, 20), h.entry("waiting (two words): a", 5)]))],
        "unknown": [h.record(6, h.checklist("x pull", "? mergemr", log=[
            h.entry(WAIT, 20), h.entry("waiting (tide): a", 5)]))],
        "newer": [h.record(6, h.checklist("x pull", "~ draft", log=[h.entry("a", 9, step="draft")])),
                  h.session("working", 6)],
    }
    how = {"current": h.read, "part": lambda *args: h.read(*args, not_read=[("sessions", "a reason")]), "old": h.old,
           "missing": lambda name, *_: h.missing(name)}
    for (_, first), (_, second) in itertools.product(content.items(), repeat=2):
        for one, two in itertools.product(how.values(), repeat=2):
            for third in ([], [h.record(7), h.session("working", 7)], [h.record(7, h.DONE)]):
                yield h.lane(6, 7), [one("gannet", *first), two("tern", *second), h.read("plover", *third)], {}


def test_never_nothing_while_a_lane_needs_you():
    cases = [(lanes, machines, options) for lanes, machines, options, *_ in test_lane_states.ALONE.values()]
    cases += [given for _, *both in test_lane_states.PAIRS.values() for given in both]
    cases += [*generated(), (*NOTHING, {}), (*START_ONE, {})]
    met, comforting, doubted = set(), set(), 0
    for lanes, machines, options in cases:
        given = inputs(lanes, *machines, **options)
        value = do_list.do_value(given, **{**OPTIONS, "sample": True})
        board = given.board
        met |= {lane.state for lane in board.lanes}
        needs = [need for one in [*board.lanes, *board.loose] for need in one.needs]
        # What lane_states and prefer_records do not tell: a wait by a rule that is not known, and a copy not used.
        unread = {key for key, record in given.records.items()
                  if record.log and record.log[-1].message.startswith(("waiting (two words)", "waiting (tide)"))}
        hidden = [key for key, record in given.records.items() for copy in record.unused
                  if copy.source.machine and copy.stuck not in (None, record.stuck)]
        open_ones = {(one.site, one.issue) for lane in board.lanes for one in lane.issues if one.status != "finished"}
        if open_ones.intersection([*unread, *hidden]):
            doubted += 1
            assert value["state"] not in do_list.COMFORTING
        wanted = {(need.site, need.issue) for need in needs if not need.past or need.kind in ("question", "stuck")}
        assert {(item["site"], item["issue"]) for item in value["decide"] + value["quick"]} == wanted
        if any(lane.state == "needs_you" for lane in board.lanes):
            assert value["state"] in ("needs", "needs-unconfirmed")
        if value["state"] in do_list.COMFORTING:
            comforting.add(value["state"])
            assert all(one.status == "read" and not one.snapshot.not_read for one in given.machines.values())
            assert all(lane.state != "unknown" for lane in board.lanes) and not value["unconfirmed"]
        assert not (value["state"] == "none" and value["start"])
    assert met == set(STATES) and comforting == {"none", "can-start"} and doubted > 500
