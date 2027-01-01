"""The Do list as one plain value (#296). docs/daily-screen.md, "The Do list", states the rules.

The records, machines and lanes come from helpers_lanes, through the real prefer_records and decide_lanes.
"""

import json
import types
from dataclasses import replace
from datetime import timedelta
from pathlib import PurePath

import helpers_lanes as h
import pytest
from test_devagent_commands import HOSTILE
from test_lane_states import hostile_board, hostile_text

from gantry import devagent_commands as dc
from gantry import do_list, lane_board, phases
from gantry.lane_states import NEEDS, PERSON_RULES
from gantry.links import item_anchor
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


def ago(minutes):
    return h.NOW - timedelta(minutes=minutes)


def question(issue, text=h.QUESTION):
    return text.replace("Issue-6", h.name(issue))


def inputs(lanes, *machines, health=None, sites=None, glyphs=None, **parts):
    """What read_lanes gives for these, with the sites' data that the links of loose issues come from."""
    listed = list(lanes) if isinstance(lanes, (list, tuple)) else [lanes]
    data = {"harbor": h.leaves_for(listed, glyphs or {}), "quarry": None, **(sites or {})}
    plan, *found = h.decide_parts(listed, *machines, sites=data, **parts)
    return lane_board.LaneInputs(
        plan, *found, health=None if health is None else {one.machine: one for one in health}, links={},
        answered_within=None if health is None else 90, heard_since=None, planning=types.SimpleNamespace(
            sites={name: one and lane_board.plain_site(one) for name, one in data.items()}))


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


def texts(given):
    if isinstance(given, str):
        yield given
    elif isinstance(given, dict):
        for one in given.values():
            yield from texts(one)
    elif isinstance(given, (list, tuple)):
        for one in given:
            yield from texts(one)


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
        if rule not in PERSON_RULES:  # a rule that a later Gantry may make one that waits for a person (#371)
            (lane,) = kept.board.lanes
            needs = (do_list.Need("merge", "harbor", "Issue-6", "gannet", None, False, rule),)
            kept = replace(kept, board=replace(kept.board, lanes=(replace(lane, needs=needs),)))
        return only(do_list.do_value(kept, **OPTIONS))["why"][0]

    words = {"2": "merge {pull} by hand: devagent has no address for it",
             "5": "merge {pull}: it is a draft, so make it ready first",
             "6": "merge {pull}: it is stacked on another branch, so that one comes first",
             "8": "merge {pull}: devagent waits for you to do it",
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
    assert items(do(lane, h.missing("gannet", lane_board.BY_SERVER))) == []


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
        assert all(one.encode("utf-8") for one in texts(value))  # a page can write each
        assert not any(text in command for item in items(value) for command in commands(item))
    assert item_anchor("a b") == "item-a%20b"


def test_it_changes_nothing_it_is_given():
    given = inputs(h.lane(6, 7), h.read("gannet", *NEED_KINDS["question"], h.record(7)))
    before = repr(given)
    assert do_list.do_value(given, **OPTIONS) == do_list.do_value(given, **OPTIONS) and repr(given) == before
