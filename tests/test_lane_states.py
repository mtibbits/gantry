"""Each lane's state, its reason and what needs the operator (#286). docs/lane-board.md states the rules;
tests/test_lane_next.py tests the facts under them.
"""

import dataclasses
import itertools
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import helpers_lanes as h
from helpers_devagent import require_devagent
from helpers_docs import markdown_text, section
from page_safety import HOSTILE as HOSTILE_TEXTS
from test_fires import GONE, fake_result, folder, present, site_records, stuck
from test_fires import leaf as fires_leaf
from test_fires import site as fires_site
from test_samples import md_tables

from gantry import devagent_records as dr
from gantry import lane_states as ls
from gantry.lane_states import NEEDS, STATES, STATUSES, Need
from gantry.model import STATE_GLYPHS

pytestmark = pytest.mark.verifies("gantry:EI-12", "gantry:EI-13")

NINE = datetime(2026, 1, 20, 9, 0, tzinfo=timezone.utc)  # h.STUCK's and h.QUESTION's time
CI = "waiting (16): tests: pending"
UNTIMED = "- 2026-02-30 11:00  mergemr: " + CI


def ago(minutes):
    return h.NOW - timedelta(minutes=minutes)


def kinds(got, past=False):
    return [need.kind for need in got.needs if need.past is past]


def on(got):
    return got.on and got.on.issue


# --- each state -------------------------------------------------------------------------------

ALONE = {
    "unknown": (h.lane(6), [h.missing("gannet")], {},
                "gannet gives no current snapshot: a reason", None, None),
    "needs_you": (h.lane(6), [h.read("gannet", h.record(6, stuck=h.QUESTION))], {},
                  "Issue-6 holds a question for you", NINE, "Issue-6"),
    "working": (h.lane(6), [h.read("gannet", h.record(6), h.session("working", 6))], {},
                "a session is working on Issue-6", h.LONG_AGO, "Issue-6"),
    "waiting": (h.lane(6), [h.read("gannet", h.record(6, h.merging(CI, minutes=9)))], {},
                "Issue-6 waits at its merge step (rule 16)", ago(9), "Issue-6"),
    "idle": (h.lane(6), [h.read("gannet")], {},
             "no session is working, and Issue-6 could start", None, None),
    "blocked": (h.lane(h.held(6)), [h.read("gannet")], {},
                "every open issue is held back", None, None),
    "empty": (h.lane(6), [h.read("gannet", h.record(6, h.DONE))], {},
              "the lane has no open issue", None, None),
}


@pytest.mark.parametrize("state", STATES)
def test_each_state_alone(state):
    lane, machines, options, reason, since, issue = ALONE[state]
    got = h.one(lane, *machines, **options)
    assert (got.state, got.reason, got.since, on(got)) == (state, reason, since, issue)


def test_other_reasons():
    def reason(*content):
        got = h.one(h.lane(6), h.read("gannet", *content))
        return got.state, got.reason

    got = h.one(h.lane(6), h.read("gannet", not_read=[("sessions", "no list")]))
    assert (got.state, got.reason) == ("unknown", "gannet could not read its sessions: no list")
    assert reason(h.record(6), h.session("unknown", 6, name="crane work")) == (
        "unknown", "what the session crane work on Issue-6 is doing is not known")
    assert reason(h.record(6), h.session("unknown", 6, id="a1")) == (
        "unknown", "what the session a1 on Issue-6 is doing is not known")
    assert reason(h.record(6), h.session("unknown", 6)) == (
        "unknown", "what the session with no name on Issue-6 is doing is not known")
    got = h.one(h.lane(6), h.read("gannet", not_read=[("checklist", "a bad byte", "harbor", "Issue-6")]))
    assert (got.state, got.reason) == ("unknown", "the records of Issue-6 are not known: a bad byte")
    assert reason(h.record(6)) == ("idle", "no session is working, and Issue-6 could go on")
    assert reason(h.record(6, h.OUTSIDE)) == ("waiting", "Issue-6 is blocked outside")
    # In a lane with two sites, each issue is named with its site.
    got = h.one(h.lane(6, sites=("harbor", "quarry")))
    assert got.reason == "no session is working, and harbor:Issue-6 could start"


def test_since_of_a_quiet_lane_is_the_latest_session():
    sessions = [h.session("idle", 7, since=ago(50)), h.session("idle", 8, since=ago(40)), h.session("idle", 9, since=None)]
    records = [h.record(n, h.DONE) for n in (7, 8, 9)]
    for lane, state in ((h.lane(6, 7, 8, 9), "idle"), (h.lane(h.held(6), 7, 8, 9), "blocked"),
                        (h.lane(7, 8, 9), "empty")):
        got = h.one(lane, h.read("gannet", *records, *sessions))
        assert (got.state, got.since) == (state, ago(40))


# --- every pair of states ---------------------------------------------------------------------

ASKED = h.record(6, stuck=h.QUESTION)
AT_CI = h.record(6, h.merging(CI, minutes=9))
FINISHED = h.record(6, h.DONE)
TWO, HELD = h.lane(6, 7), h.lane(6, h.held(7))
OTHER_LANE = [h.lane(6), h.lane(7, title="stone")]
WAITS_FOR_7 = {"waits": [(6, "Issue-7")]}
UNREAD_7 = {"not_read": [("checklist", "a bad byte", "harbor", "Issue-7")]}


def busy(state="working", issue=6):
    return h.session(state, issue)


# (the pair), its result, the lane in which both apply, and the same lane with the winner's cause taken away:
# each lane is (lanes, machines, options).
PAIRS = {
    "unknown+needs_you a": ("unknown", (h.lane(6), [h.missing("gannet")], {"planning": [ASKED]}),
                            (h.lane(6), [h.read("gannet", ASKED)], {})),
    "unknown+needs_you b": ("needs_you", (TWO, [h.read("gannet", ASKED, h.record(7), busy("unknown", 7))], {}),
                            (TWO, [h.read("gannet", h.record(6), h.record(7), busy("unknown", 7))], {})),
    "unknown+working a": ("unknown", (h.lane(6), [h.old("gannet", h.record(6), busy())], {}),
                          (h.lane(6), [h.read("gannet", h.record(6), busy())], {})),
    "unknown+working b": ("working", (TWO, [h.read("gannet", h.record(6), h.record(7), busy(), busy("unknown", 7))], {}),
                          (TWO, [h.read("gannet", h.record(6), h.record(7), busy("unknown", 7))], {})),
    "unknown+waiting a": ("unknown", (h.lane(6), [h.missing("gannet")], {"planning": [h.record(6, h.OUTSIDE)]}),
                          (h.lane(6), [h.read("gannet")], {"planning": [h.record(6, h.OUTSIDE)]})),
    "unknown+waiting b": ("unknown", (TWO, [h.read("gannet", AT_CI, **UNREAD_7)], {}),
                          (TWO, [h.read("gannet", AT_CI)], {})),
    "unknown+idle a": ("unknown", (h.lane(6), [h.missing("gannet")], {}), (h.lane(6), [h.read("gannet")], {})),
    "unknown+idle b": ("unknown", (TWO, [h.read("gannet", **UNREAD_7)], {}), (TWO, [h.read("gannet")], {})),
    "unknown+blocked a": ("unknown", (h.lane(h.held(6)), [h.missing("gannet")], {}),
                          (h.lane(h.held(6)), [h.read("gannet")], {})),
    "unknown+blocked b": ("unknown", (h.lane(h.held(6), 7), [h.read("gannet", **UNREAD_7)], {}),
                          (h.lane(h.held(6), 7), [h.read("gannet")], {"glyphs": {7: "x"}})),
    "unknown+empty a": ("unknown", (h.lane(6), [h.missing("gannet")], {"glyphs": {6: "x"}}),
                        (h.lane(6), [h.read("gannet")], {"glyphs": {6: "x"}})),
    "unknown+empty b": ("unknown", (h.lane(6), [h.read("gannet", FINISHED, busy("unknown"))], {}),
                        (h.lane(6), [h.read("gannet", FINISHED)], {})),
    "needs_you+working": ("needs_you", (TWO, [h.read("gannet", ASKED, h.record(7), busy("working", 7))], {}),
                          (TWO, [h.read("gannet", h.record(6), h.record(7), busy("working", 7))], {})),
    "needs_you+waiting": ("needs_you", (TWO, [h.read("gannet", AT_CI, h.record(7, h.PARKED, h.QUESTION))], {}),
                          (TWO, [h.read("gannet", AT_CI, h.record(7, h.PARKED))], {})),
    "needs_you+idle": ("needs_you", (TWO, [h.read("gannet", ASKED)], {}), (TWO, [h.read("gannet")], {})),
    "needs_you+blocked": ("needs_you", (HELD, [h.read("gannet", ASKED)], {}),
                          (HELD, [h.read("gannet")], {"glyphs": {6: "x"}})),
    "needs_you+empty": ("needs_you", (h.lane(6), [h.read("gannet", FINISHED, busy("needs_operator"))], {}),
                        (h.lane(6), [h.read("gannet", FINISHED)], {})),
    "working+waiting": ("working", (OTHER_LANE, [h.read("gannet", h.record(6), busy(), **WAITS_FOR_7)], {}),
                        (OTHER_LANE, [h.read("gannet", h.record(6), **WAITS_FOR_7)], {})),
    "working+empty": ("working", (h.lane(6), [h.read("gannet", FINISHED, busy())], {}),
                      (h.lane(6), [h.read("gannet", FINISHED)], {})),
    "waiting+idle": ("waiting", (TWO, [h.read("gannet", AT_CI)], {}), (TWO, [h.read("gannet", FINISHED)], {})),
    "waiting+blocked": ("waiting", (HELD, [h.read("gannet", AT_CI)], {}), (HELD, [h.read("gannet", FINISHED)], {})),
}
CANNOT = {
    ("working", "idle"): "idle needs that no session is working",
    ("working", "blocked"): "blocked needs that no session is working",
    ("waiting", "empty"): "the issue that waits is open",
    ("idle", "blocked"): "one needs an issue that could start, the other that there is none",
    ("idle", "empty"): "idle needs an open issue",
    ("blocked", "empty"): "blocked needs an open issue",
}


def pair_of(case):
    return tuple(case.split(" ")[0].split("+"))


@pytest.mark.parametrize("case", PAIRS)
def test_pairs(case):
    want, (lanes, machines, options), (lanes_2, machines_2, options_2) = PAIRS[case]
    first, second = pair_of(case)
    assert h.one(lanes, *machines, **options).state == want
    # With the winner's cause taken away the other state is left, so both applied.
    assert h.one(lanes_2, *machines_2, **options_2).state == (second if want == first else first)


def test_every_pair_has_a_row_or_a_reason():
    tested = {pair_of(case) for case in PAIRS}
    assert not tested & set(CANNOT)
    assert tested | set(CANNOT) == set(itertools.combinations(STATES, 2))


# --- what needs the operator ------------------------------------------------------------------

STOPPED = h.session("idle", 6)
AT_BREAK = h.session("idle", 6, stopped_before=h.BREAK)
AT_BREAKS = {"idle": AT_BREAK, "asks": h.session("needs_operator", 6, stopped_before=h.BREAK)}
EACH_NEED = {
    "question": ([ASKED], NINE, None, "Issue-6 holds a question for you"),
    "stuck": ([h.record(6, stuck=h.STUCK)], NINE, None, "Issue-6 is stuck"),
    "asked": ([h.record(6), h.session("needs_operator", 6)], h.LONG_AGO, None, "the session on Issue-6 waits for you"),
    "stopped": ([h.record(6), STOPPED], h.LONG_AGO, None,
                "the session on Issue-6 stopped, and the issue is not finished"),
    "phase_break": ([h.record(6), AT_BREAK], h.LONG_AGO, None, "the session on Issue-6 stopped at a phase break"),
    "merge": ([h.record(6, h.merging("waiting (5): draft PR", minutes=1))], ago(1), "5",
              "Issue-6 has a pull request that waits for you (rule 5)"),
    "merge_again": ([h.record(6, h.merging(CI, minutes=45))], ago(45), "16",
                    "Issue-6 has waited at its merge step for 30 minutes or more, and nothing checks again by itself: "
                    "run the step again"),
}


@pytest.mark.parametrize("kind", NEEDS)
def test_each_need(kind):
    content, since, rule, reason = EACH_NEED[kind]
    got = h.one(h.lane(6), h.read("gannet", *content))
    assert got.needs == (ls.Need(kind, "harbor", "Issue-6", "gannet", since, False, rule),)
    assert (got.state, got.reason, got.since) == ("needs_you", reason, since)


def test_a_held_question_counts_when_its_issue_is_parked_or_held_back():
    machine = h.read("gannet", h.record(6, h.PARKED, h.QUESTION))
    assert kinds(h.one(h.lane(6), machine)) == kinds(h.one(h.lane(h.held(6)), machine)) == ["question"]


def test_an_answered_question_still_counts():
    answered = h.QUESTION + "\n## Answer\n\nOption:      east\nText:        (none)\nAnswered:    2026-01-20\nBy:          Jo\n"
    got = h.one(h.lane(6), h.read("gannet", h.record(6, stuck=answered)))
    assert (kinds(got), got.issues[0].stuck.answered) == (["question"], True)


def test_a_question_held_at_the_merge_step_is_one_thing_to_do():
    got = at_merge("waiting (5): draft PR", minutes=1)
    held = h.one(h.lane(6), h.read("gannet", h.record(6, h.merging("waiting (5): draft PR", minutes=1), h.QUESTION)))
    assert (kinds(got), kinds(held)) == (["merge"], ["question"])


def test_a_stuck_file_in_an_unused_record_changes_nothing():
    newer = h.checklist("x pull", "~ draft", log=[h.entry("began", 9, step="pull")])
    machine = h.read("gannet", h.record(6, newer))
    want = h.one(h.lane(6), machine)
    got = h.one(h.lane(6), machine, planning=[h.record(6, stuck=h.QUESTION)])
    assert got == want and (got.state, got.needs, got.issues[0].stuck) == ("idle", (), None)


@pytest.mark.parametrize("lane, text, glyph", [(h.lane(h.held(6)), h.merging("waiting (8): no", minutes=1), " "),
                                               (h.lane(6), h.merging("waiting (8): no", minutes=1), "P")])
def test_a_merge_counts_on_a_parked_or_held_back_issue(lane, text, glyph):
    got = h.one(lane, h.read("gannet", h.record(6, text)), glyphs={6: glyph})
    assert (got.state, kinds(got)) == ("needs_you", ["merge"])


def test_the_needs_come_in_their_order():
    lanes = h.lane(1, 2, 3, 4, 5, 6, 7)
    got = h.one(lanes, h.read(
        "gannet", h.record(1, h.merging(CI, minutes=45)), h.record(2, h.merging("waiting (2): no PR", minutes=1)),
        h.record(3), h.session("idle", 3, stopped_before=h.BREAK), h.record(4), h.session("idle", 4),
        h.record(5), h.session("needs_operator", 5), h.record(6, stuck=h.STUCK), h.record(7, stuck=h.QUESTION)))
    # The asking session holds back nothing: only one that may be working stops merge_again.
    assert tuple(kinds(got)) == NEEDS
    assert got.reason == "Issue-7 holds a question for you"


@pytest.mark.parametrize("lane, text", [(h.lane(6, 7), h.PARKED), (h.lane(h.held(6), 7), h.OPEN)])
def test_a_stuck_file_on_a_parked_or_held_back_issue(lane, text):
    got = h.one(lane, h.read("gannet", h.record(6, text, h.STUCK)))
    without = h.one(lane, h.read("gannet", h.record(6, text)))
    assert got.issues[0].stuck.reason == "no crane" and got.needs == ()
    assert got.state == without.state == "idle"


def test_the_lanes_and_the_fires_agree():
    texts = {"none": None, "plain": h.STUCK, "question": h.QUESTION}
    cases = fired = 0
    for (glyph, state), checklist, marker in itertools.product(STATE_GLYPHS.items(), (None, h.OPEN, h.PARKED), texts.values()):
        content = [h.record(6, checklist, marker)]
        got = h.one(h.lane(6), h.read("gannet", *content), glyphs={6: glyph})
        report = stuck(fake_result(fires_site("harbor", [fires_leaf("Issue-6", state)])), {"harbor": site_records(folder(
            "Issue-6", GONE if marker is None else present(dr.read_stuck(marker)),
            GONE if checklist is None else present(dr.read_checklist(checklist))))})
        needs = [kind for kind in kinds(got) if kind in ("question", "stuck")]
        assert len(needs) == len(report.fires), (state, checklist, marker)
        cases, fired = cases + 1, fired + len(needs)
    # Per question: 5 open states by 3 checklists; per plain marker: 4 that are not parked by 2.
    assert (cases, fired) == (63, 15 + 8)


def test_where_the_lanes_differ_from_the_fires():
    marked = [h.record(6, h.DONE, h.QUESTION)]
    assert h.one(h.lane(6), h.read("gannet", *marked)).needs == ()  # a finished checklist
    assert h.one(h.lane(h.held(6)), h.read("gannet", h.record(6, stuck=h.STUCK))).needs == ()  # held back
    no_leaf = {"harbor": h.site(h.leaf(1))}
    assert kinds(h.one(h.lane(6), h.read("gannet", h.record(6, stuck=h.STUCK)), sites=no_leaf)) == ["stuck"]


# --- the merge step ---------------------------------------------------------------------------


def at_merge(*messages, minutes, offset=0, **options):
    text = h.merging(*messages, minutes=minutes, offset=offset)
    return h.one(h.lane(6), h.read("gannet", h.record(6, text), offset=offset), **options)


@pytest.mark.parametrize("rule", ["2", "5", "6", "8"])
def test_a_merge_that_waits_for_a_person(rule):
    got = at_merge(f"waiting ({rule}): a reason", minutes=1)
    assert [(n.kind, n.rule) for n in got.needs] == [("merge", rule)]


@pytest.mark.parametrize("rule", ["7", "12", "13", "16", "19", "read"])
def test_a_merge_that_waits_for_something_else(rule):
    message = f"waiting ({rule}): a reason"
    early, late = at_merge(message, minutes=29), at_merge(message, minutes=30)
    assert (early.state, early.reason, early.needs) == (
        "waiting", f"Issue-6 waits at its merge step (rule {rule})", ())
    assert (late.state, [(n.kind, n.rule, n.since) for n in late.needs]) == (
        "needs_you", [("merge_again", rule, ago(30))])


# Written by hand, as devagent commit 0dc06392 (#911) logs them: no pinned release does.
GATE_TEXT = "check the crane"
GATE = f"waiting (gate): merge gate open: {GATE_TEXT}"
GATE_UNREAD = "waiting (gate): merge gate unreadable: cannot read mr.md"


def merge_log(*entries):
    """(last_merge_wait's answer, the lane) for a merge step with each (message, minutes ago) in its log."""
    text = h.checklist("x pull", "? mergemr", log=[h.entry(message, minutes) for message, minutes in entries])
    return dr.last_merge_wait(dr.read_log(text)), h.one(h.lane(6), h.read("gannet", h.record(6, text)))


def logged(minutes):
    """The time that an entry written `minutes` before NOW shows."""
    return ago(minutes).replace(tzinfo=None)


@pytest.mark.parametrize("before", [[("waiting (8): waiting for merge", 45)], [(CI, 45)], []])
def test_an_open_merge_gate_needs_you_at_once(before):
    wait, got = merge_log(*before, (GATE, 5))
    assert wait == ("gate", logged(5))
    assert got.state == "needs_you" and got.since == ago(5)
    assert got.needs == (Need("merge", "harbor", "Issue-6", "gannet", ago(5), False, "gate"),)


@pytest.mark.parametrize("message", [GATE, GATE_UNREAD])
def test_the_reason_of_a_merge_gate(message):
    """Its text is devagent's or the operator's own, and no lane shows it; nor is there a merge to do yet."""
    _, got = merge_log((message, 5))
    assert got.reason == "Issue-6 has a merge gate that is open or cannot be read, and only you can settle it"
    assert "pull request" not in got.reason and message.partition(": ")[2] not in got.reason
    assert GATE_TEXT not in got.reason


@pytest.mark.parametrize("message, rule", [
    ("waiting (tide): a reason", "tide"), ("waiting (two words): a reason", None),
    ("waiting (1234): a reason", None), ("waiting (8) a reason", None)])
def test_an_older_rule_never_stands_in_for_one_that_is_not_known(message, rule):
    wait, got = merge_log(("waiting (8): waiting for merge", 45), (message, 29))
    assert wait == (rule, logged(29))
    assert (got.state, got.needs, got.since) == ("waiting", (), ago(29))
    assert got.reason == "Issue-6 waits at its merge step" + (f" (rule {rule})" if rule else "")
    wait, got = merge_log(("waiting (8): waiting for merge", 45), (message, 30))
    assert wait == (rule, logged(30)) and got.state == "needs_you"
    assert got.needs == (Need("merge_again", "harbor", "Issue-6", "gannet", ago(30), False, rule),)


@pytest.mark.parametrize("word", ["met", "waived"])
def test_a_settled_gate_is_no_wait(word):
    wait, got = merge_log((GATE, 9), (f"merge gate {word}: {GATE_TEXT}", 5))
    assert wait == ("gate", logged(9))
    assert [(need.kind, need.rule, need.since) for need in got.needs] == [("merge", "gate", ago(9))]


def test_the_last_merge_entry_counts():
    assert at_merge("waiting (5): draft PR", CI, minutes=1).state == "waiting"
    assert kinds(at_merge(CI, "waiting (5): draft PR", minutes=1)) == ["merge"]
    accepted = "merge accepted https://example.org/1 by squash at abc1234; PR still open"
    got = at_merge("waiting (5): draft PR", accepted, minutes=1)
    assert (got.state, got.reason) == ("waiting", "Issue-6 waits at its merge step (rule 19)")
    # An entry of another step, and one that is no wait, are passed over.
    text = h.merging(CI, minutes=9) + h.entry("waiting (5): draft PR", step="ship") + "\n" + h.entry("begun") + "\n"
    assert h.one(h.lane(6), h.read("gannet", h.record(6, text))).since == ago(9)


@pytest.mark.parametrize("log, reason", [
    ([], "Issue-6 waits at its merge step; for how long is not known"),
    ([UNTIMED], "Issue-6 waits at its merge step (rule 16); for how long is not known"),
])
def test_a_merge_wait_with_no_time(log, reason):
    got = h.one(h.lane(6), h.read("gannet", h.record(6, h.checklist("x pull", "? mergemr", log=log))))
    assert (got.state, got.reason, got.since) == ("waiting", reason, None)


@pytest.mark.parametrize("offset", [-300, 0, 330])
def test_the_offset_ages_the_entry(offset):
    early, late = (at_merge(CI, minutes=n, offset=offset) for n in (29, 31))
    assert (early.state, early.since, late.state, late.since) == ("waiting", ago(29), "needs_you", ago(31))
    # The planning copy has no offset, so its entry has no age.
    planned = h.one(h.lane(6), planning=[h.record(6, h.merging(CI, minutes=999, offset=offset))])
    assert (planned.state, planned.reason, planned.since) == (
        "waiting", "Issue-6 waits at its merge step (rule 16); for how long is not known", None)


def test_every_since_is_aware():
    for offset, created in ((-300, "2026-01-20 04:00"), (330, "2026-01-20 14:30")):
        got = h.one(h.lane(6), h.read("gannet", h.record(6, stuck=h.stuck_text(created)), offset=offset))
        assert got.since == got.needs[0].since == NINE
    # tern was not read, so the planning copy's STUCK file may still be there.
    got = h.one(h.lane(6), h.read("gannet"), h.missing("tern"),
                planning=[h.record(6, stuck=h.stuck_text("2026-01-20 04:00"))])
    assert (got.state, got.since, got.needs[0].since) == ("needs_you", None, None)
    for _, (lanes, machines, options), _ in PAIRS.values():
        got = h.one(lanes, *machines, **options)
        assert all(t is None or t.utcoffset() is not None for t in (got.since, *(n.since for n in got.needs)))


# --- sessions ---------------------------------------------------------------------------------


@pytest.mark.parametrize("content, waits, state", [
    ([AT_CI], (), "waiting"),
    ([h.record(6, h.PARKED)], (), "idle"),
    ([h.record(6)], [(6, "Issue-7")], "waiting"),
    ([h.record(6, h.merging(CI, minutes=1440))], [(6, "Issue-7")], "waiting"),
], ids=["ci", "parked", "another-lane", "another-lane-and-ci"])
def test_an_open_idle_session(content, waits, state):
    got = h.one(OTHER_LANE, h.read("gannet", *content, STOPPED, waits=waits))
    assert (got.state, got.needs) == (state, ())


def test_an_open_idle_session_after_30_minutes_of_ci():
    got = h.one(h.lane(6), h.read("gannet", h.record(6, h.merging(CI, minutes=30)), STOPPED))
    assert (got.state, kinds(got)) == ("needs_you", ["merge_again"])


@pytest.mark.parametrize("state", ["working", "waiting_on_job", "needs_operator", "idle", "unknown"])
def test_an_old_session_does_not_hide_that_one_has_stopped_now(state):
    old = h.old("tern", h.record(6), h.session(state, 6, since=ago(700)))
    for lane in (h.lane(6), h.lane(6, 7)):
        now = h.read("gannet", h.record(6), h.session("idle", 6))
        for machines in ((now, old), (old, now)):
            got = h.one(lane, *machines)
            assert (got.state, got.reason, got.since) == (
                "needs_you", "the session on Issue-6 stopped, and the issue is not finished", h.LONG_AGO)
            assert kinds(got) == ["stopped"]
            assert kinds(got, past=True) == (["asked"] if state == "needs_operator" else [])


@pytest.mark.parametrize("text, mine, state", [
    (h.OPEN, h.session("working", 7), "working"), (h.merging(CI, minutes=10), h.session("idle", 7), "waiting")])
def test_what_is_past_does_not_hide_a_stop_that_a_partly_read_machine_gives(text, mine, state):
    """gannet's session is on Issue-7, and tern's stopped on Issue-6 now, whatever is past there."""
    def of(*tern, others=(), last=()):
        part = h.read("tern", h.record(6), *tern, not_read=[("sessions", "no list")])
        return h.one(h.lane(7, 6), h.read("gannet", h.record(7, text), mine), part, *others, last_read=last)

    stopped, busy = h.session("idle", 6, id="a1"), h.session("working", 6, id="b2")
    assert of().state == state
    for got in (of(stopped), of(stopped, last=[h.snapshot("tern", busy)]),
                of(stopped, others=[h.old("heron", h.record(6), busy)])):
        assert (got.state, got.reason) == (
            "needs_you", "the session on Issue-6 (on tern) stopped, and the issue is not finished")
    assert of(stopped, busy).needs == ()  # the other one is not past


def test_a_session_stopped_on_an_issue_that_waits_in_its_own_lane():
    got = h.one(h.lane(6, 7), h.read("gannet", h.record(6), STOPPED, waits=[(6, "Issue-7")]))
    assert (got.state, kinds(got)) == ("needs_you", ["stopped"])


@pytest.mark.parametrize("state, want", [
    ("working", "working"), ("waiting_on_job", "working"), ("unknown", "unknown"), ("idle", "needs_you")])
def test_a_busy_or_unknown_session_holds_back_merge_again(state, want):
    late = h.record(6, h.merging(CI, minutes=45))
    got = h.one(h.lane(6, 7), h.read("gannet", late, h.record(7), h.session(state, 7)))
    assert (got.state, "merge_again" in kinds(got)) == (want, state == "idle")


@pytest.mark.parametrize("state", ["working", "waiting_on_job", "unknown"])
def test_an_old_session_holds_back_merge_again_only_when_no_current_one_says_more(state):
    late = h.record(6, h.merging(CI, minutes=45))
    old = h.old("tern", late, h.session(state, 6))
    got = h.one(h.lane(6), h.read("gannet", late, h.session("idle", 6)), old)
    assert (got.state, kinds(got)) == ("needs_you", ["merge_again"])
    got = h.one(h.lane(6), h.read("gannet", late), old)
    assert (got.state, got.reason, got.needs) == ("unknown", "tern gives no current snapshot: a reason", ())
    # One that heron lists now counts, although heron could not read them all.
    part = h.read("heron", late, h.session(state, 6), not_read=[("sessions", "no list")])
    got = h.one(h.lane(6), h.read("gannet", late, h.session("idle", 6)), part, old)
    assert (got.state, got.reason, got.needs) == ("waiting", "Issue-6 waits at its merge step (rule 16)", ())


@pytest.mark.parametrize("content", [[], [STOPPED], [h.session("idle", 7)]], ids=["alone", "beside-idle", "idle-parked"])
@pytest.mark.parametrize("text", [h.OPEN, h.DONE])
def test_a_background_job(content, text):
    job = h.session("waiting_on_job", 6, job_started=ago(5))
    got = h.one(h.lane(6, 7), h.read("gannet", h.record(6, text), h.record(7, h.PARKED), *content, job))
    assert (got.state, got.reason, got.since, got.needs) == (
        "working", "a session on Issue-6 waits for its own background job", ago(5), ())


def test_a_busy_session_has_worked_since_its_own_time():
    got = h.one(h.lane(6), h.read("gannet", h.record(6), h.session("working", 6, since=ago(9), job_started=ago(20))))
    assert (got.state, got.since) == ("working", ago(9))


@pytest.mark.parametrize("gannet", [h.read("gannet"), h.old("gannet"), h.missing("gannet")],
                         ids=["read", "old", "missing"])
def test_a_session_on_another_machine(gannet):
    def with_tern(state, make=h.read):
        got = h.one(h.lane(6), gannet, make("tern", h.record(6), h.session(state, 6)))
        return got.state, got.reason

    assert with_tern("working") == ("working", "a session is working on Issue-6 (on tern)")
    assert with_tern("needs_operator") == ("needs_you", "the session on Issue-6 (on tern) waits for you")
    state, reason = with_tern("working", h.old)
    assert state == "unknown"
    assert reason == f"{'tern' if gannet.status == 'read' else 'gannet'} gives no current snapshot: a reason"


def test_a_phase_break():
    def of(session, text=h.OPEN):
        return kinds(h.one(h.lane(6), h.read("gannet", h.record(6, text), session)))

    asks = h.session("needs_operator", 6, stopped_before=h.BREAK)
    named = h.session("needs_operator", 6, stopped_before=h.BREAK, waiting_for="a permission")
    assert of(AT_BREAK) == of(asks) == ["phase_break"]
    assert of(named) == ["asked"]
    assert of(h.session("working", 6, stopped_before=h.BREAK)) == []
    for text in (h.PARKED, h.DONE):
        assert of(AT_BREAK, text) == []
        assert of(asks, text) == ["asked"]


@pytest.mark.parametrize("state, want", [
    ("working", "working"), ("waiting_on_job", "working"), ("unknown", "unknown"), ("idle", "needs_you"),
    ("needs_operator", "needs_you")])
def test_a_phase_break_that_another_session_carried_on(state, want):
    for at_break in (AT_BREAK, h.session("needs_operator", 6, stopped_before=h.BREAK)):
        got = h.one(h.lane(6), h.read("gannet", h.record(6), at_break, h.session(state, 6)))
        assert (got.state, "phase_break" in kinds(got), bool(got.needs)) == (want, *[want == "needs_you"] * 2)
    # An old snapshot does not say that the work goes on now.
    got = h.one(h.lane(6), h.read("gannet", h.record(6), AT_BREAK), h.old("tern", h.record(6), h.session(state, 6)))
    assert (got.state, kinds(got)) == ("needs_you", ["phase_break"])
    # With nothing newer, what the old one shows counts.
    got = h.one(h.lane(6), h.old("gannet", h.record(6), AT_BREAK, h.session(state, 6)))
    assert (got.state, "phase_break" in kinds(got, past=True)) == ("unknown", want == "needs_you")


# How current a list of sessions is: the first word of docs/lane-board.md's rules for a stop and a phase break.
CURRENT, PART, OLD, LAST = "current", "part", "old", "last"
LISTS = (CURRENT, PART, OLD, LAST)


def listing(kind, machine, *content):
    """(the machine, the last snapshot read from it or None), whose list of sessions is of the kind."""
    if kind == LAST:
        return h.missing(machine), h.snapshot(machine, *content, taken_at=h.LONG_AGO)
    if kind == OLD:
        return h.old(machine, *content), None
    return h.read(machine, *content, not_read=[("sessions", "no list")] if kind == PART else []), None


def beside(kind, session, other, others, third=None):
    """The lane of Issue-6 and Issue-7 with `session` on Issue-6 on gannet, `others` on tern, whose lists are of the
    two kinds, and, with `third`, a session at work on Issue-7 on heron, whose list is of that kind."""
    found = [listing(kind, "gannet", h.record(6), session), listing(other, "tern", h.record(6), *others)]
    if third is not None:
        found.append(listing(third, "heron", h.record(7), h.session("working", 7)))
    return h.one(h.lane(6, 7), *(machine for machine, _ in found), last_read=[last for _, last in found if last])


def on_gannet(got, kind):
    return any(need.kind == kind and need.machine == "gannet" for need in got.needs)


@pytest.mark.parametrize("at_break", AT_BREAKS.values(), ids=AT_BREAKS)
@pytest.mark.parametrize("state", ls.BUSY)
@pytest.mark.parametrize("other", [OLD, LAST])
def test_an_old_session_does_not_end_a_phase_break_on_a_machine_read_in_part(at_break, state, other):
    got = beside(PART, at_break, other, [h.session(state, 6)])
    assert (kinds(got), kinds(got, past=True)) == (["phase_break"], [])


@pytest.mark.parametrize("at_break", AT_BREAKS.values(), ids=AT_BREAKS)
@pytest.mark.parametrize("state", ls.BUSY)
def test_a_current_session_ends_it(at_break, state):
    assert beside(PART, at_break, CURRENT, [h.session(state, 6)]).needs == ()


@pytest.mark.parametrize("third", [None, *LISTS])
@pytest.mark.parametrize("other", LISTS)
@pytest.mark.parametrize("mine", LISTS)
def test_which_session_ends_a_phase_break(mine, other, third):
    """The lane's most current sessions decide, but what is old never ends a break that a machine gives now."""
    by_old = mine in (OLD, LAST) and third != CURRENT
    ended = {CURRENT: True, PART: CURRENT not in (mine, third), OLD: by_old, LAST: by_old}[other]
    for state in ls.BUSY:
        assert on_gannet(beside(mine, AT_BREAK, other, [h.session(state, 6)], third), "phase_break") is not ended, state
    assert on_gannet(beside(mine, AT_BREAK, other, [h.session("idle", 6)], third), "phase_break")


def test_an_old_break_is_judged_as_before():
    """Another machine that was read in part, and works on another issue, does not bring it back."""
    machines = [h.read("gannet", h.record(7), h.session("working", 7), not_read=[("sessions", "no list")]),
                h.old("tern", h.record(6), AT_BREAK, h.session("working", 6))]
    assert h.one(h.lane(6, 7), *machines).needs == ()


@pytest.mark.parametrize("third", [None, *LISTS])
@pytest.mark.parametrize("other", LISTS)
@pytest.mark.parametrize("mine", LISTS)
def test_which_session_hides_a_stop(mine, other, third):
    """One in a list that is at least as current. An old list and the last one read are alike. A session that asks
    is left out: it is a need of its own, which replaces the stop."""
    rank = {CURRENT: 0, PART: 1, OLD: 2, LAST: 2}
    for state in ls.BUSY:
        got = beside(mine, h.session("idle", 6), other, [h.session(state, 6)], third)
        assert on_gannet(got, "stopped") is not (rank[other] <= rank[mine]), state


# --- what is past -----------------------------------------------------------------------------


@pytest.mark.parametrize("machine, last", [
    (h.old("gannet", ASKED, h.session("working", 6)), []),
    (h.missing("gannet"), [h.snapshot("gannet", ASKED, h.session("working", 6), taken_at=h.LONG_AGO)]),
], ids=["old", "missing"])
def test_what_a_silent_machine_was_doing(machine, last):
    got = h.one(h.lane(6), machine, last_read=last)
    assert (got.state, got.since, on(got)) == ("unknown", h.LONG_AGO, "Issue-6")
    assert [(s.machine, s.past, s.session.state) for s in got.sessions] == [("gannet", True, "working")]
    assert got.needs == (ls.Need("question", "harbor", "Issue-6", "gannet", NINE, True, None),)
    assert got.issues[0].stuck.question == "Which berth?" and got.issues[0].stuck_past is True


def test_the_last_sessions_read_stand_in_for_a_list_that_could_not_be_read():
    unread = {"not_read": [("sessions", "no list")]}
    last = [h.snapshot("gannet", h.session("working", 6), taken_at=h.LONG_AGO)]
    got = h.one(h.lane(6), h.read("gannet", h.record(6), **unread), last_read=last)
    assert (got.state, got.reason) == ("unknown", "gannet could not read its sessions: no list")
    assert (got.since, on(got)) == (h.LONG_AGO, "Issue-6")
    assert [(s.machine, s.past, s.seen_at) for s in got.sessions] == [("gannet", True, h.LONG_AGO)]
    # On another machine: that session may still work on the issue, so it is not the next one.
    tern = h.read("tern", h.record(6), **unread)
    last = [h.snapshot("tern", h.session("working", 6), taken_at=h.LONG_AGO)]
    got = h.one(h.lane(6), h.read("gannet", h.record(6)), tern, last_read=last)
    assert (got.state, got.reason, got.next) == ("unknown", "tern could not read its sessions: no list", None)
    # They complete a list that was read in part, and repeat nothing. A whole list needs none of them.
    part = h.read("gannet", h.record(6), h.session("idle", 6, id="a1"), **unread)
    last = h.snapshot("gannet", h.session("working", 6, id="a1"), h.session("needs_operator", 7, id="b2"),
                      h.session("idle", 7))
    got = h.one(h.lane(6, 7), part, last_read=[last])
    assert [(s.session.state, s.past) for s in got.sessions] == [("idle", False), ("needs_operator", True), ("idle", True)]
    no_id = h.read("gannet", h.session("idle", 6), **unread)
    assert len(h.one(h.lane(6), no_id, last_read=[no_id.snapshot]).sessions) == 1
    assert h.one(h.lane(6), h.read("gannet", h.record(6)), last_read=[last]).sessions == ()


def test_a_session_that_had_stopped_is_told_as_past():
    got = h.one(h.lane(6), h.old("gannet", h.record(6), h.session("idle", 6)), h.read("tern", h.record(6)))
    assert (got.state, kinds(got), kinds(got, past=True)) == ("unknown", [], ["stopped"])


def test_a_past_need_decides_nothing():
    gannet = h.old("gannet", h.record(7, stuck=h.QUESTION))
    got = h.one(h.lane(6, 7), gannet, h.read("tern", h.record(6), h.session("working", 6)))
    assert (got.state, kinds(got), kinds(got, past=True)) == ("working", [], ["question"])


def test_rests_on():
    gannet = h.read("gannet", h.record(6), h.record(7), h.session("working", 6))
    assert h.one(h.lane(6)).rests_on == ("gannet",)
    assert h.one(h.lane(6), h.read("gannet"), h.read("tern", h.record(6), busy())).rests_on == ("tern",)
    assert h.one(h.lane(6, 7), gannet, h.read("tern", busy("working", 7))).rests_on == ("gannet", "tern")
    assert h.one(h.lane(6), h.missing("gannet"), h.read("tern")).rests_on == ("gannet",)
    assert h.one(h.lane(6), h.read("gannet"), h.old("tern", busy())).rests_on == ("tern",)
    # The state also rests on a machine that has the only copy of an open issue, and on the one with the need.
    assert h.one(h.lane(6), h.read("gannet"), h.read("tern", h.record(6))).rests_on == ("gannet", "tern")
    asked = h.one(h.lane(6, 7), h.read("gannet", h.record(7), busy("working", 7)), h.read("tern", ASKED))
    assert (asked.state, asked.rests_on) == ("needs_you", ("gannet", "tern"))


# --- no leaf, blocked, and a lane not read whole ----------------------------------------------


@pytest.mark.parametrize("harbor", [h.site(h.leaf(1)), None], ids=["no-leaf", "not-built"])
def test_an_issue_with_no_leaf(harbor):
    def of(*content):
        return h.one(h.lane(6), h.read("gannet", *content), sites={"harbor": harbor})

    got = of()
    assert (got.state, got.reason, got.next) == ("blocked", "Issue-6 has no leaf", None)
    assert of(h.record(6), busy()).state == "working"
    assert kinds(of(h.record(6, stuck=h.QUESTION))) == ["question"]
    assert kinds(of(h.record(6, stuck=h.STUCK))) == ["stuck"]
    assert of(h.record(6, h.DONE)).state == "empty"


def test_blocked_names_every_issue():
    sites = {"harbor": h.site(h.leaf(1, depends_on=["Issue-9", "a:b:c"]), h.leaf(2), h.leaf(3), h.leaf(5, "P"),
                              h.leaf(9), h.leaf(6, "x"))}
    got = h.one(h.lane(1, h.held(2), 3, 4, 5, 6), h.read("gannet", h.record(3, h.PARKED, h.STUCK),
                                                      h.record(5, h.checklist("x pull", "? scope"))),
                sites=sites)
    assert got.state == "blocked"
    assert got.reason == (
        "Issue-1 waits for Issue-9, a:b:c; Issue-2 is held back; Issue-3 has a STUCK file; Issue-4 has no leaf; "
        "Issue-5 is blocked outside")


def test_a_lane_that_was_not_read_whole():
    def of(*issues, **options):
        return h.one(h.lane(*issues, complete=False), h.read("gannet"), **options)

    assert of(6).state == "idle"
    for got in (of(h.held(6)), of(6, glyphs={6: "x"}), of()):
        assert (got.state, got.reason) == (
            "unknown", "some entries of this lane could not be read from the lane plan")


# --- many lanes, hostile text and JSON --------------------------------------------------------


RECORDS = {"none": None, "open": (h.OPEN,), "parked": (h.PARKED,), "ci": (h.merging(CI, minutes=10),),
           "late": (h.merging(CI, minutes=40),), "asks": (h.OPEN, h.QUESTION), "finished": (h.DONE,)}
MORE_RECORDS = {"person": (h.merging("waiting (5): draft PR", minutes=1),), "stuck": (h.OPEN, h.STUCK)}
SITES = {"harbor": h.site(h.leaf(1), h.leaf(6), h.leaf(7))}


def one_machine_cases(records, sessions):
    """(case, gannet, last_read, its sessions): Issue-6 and Issue-7 with each pair of the records and each session,
    None for none, on Issue-6, for each way that a machine can be read."""
    machines = {
        "read": lambda *c: (h.read("gannet", *c), []), "old": lambda *c: (h.old("gannet", *c), []),
        "missing": lambda *c: (h.missing("gannet"), []),
        "last": lambda *c: (h.missing("gannet"), [h.snapshot("gannet", *c)]),
        "no-sessions": lambda *c: (h.read("gannet", *c, not_read=[("sessions", "no list")]), [])}
    for (how, make), session, first, second in itertools.product(machines.items(), sessions, records, records):
        content = [h.record(n, *records[name]) for n, name in ((6, first), (7, second)) if records[name] is not None]
        found = [] if session is None else [session]
        yield (how, session and session.state, first, second), *make(*content, *found), found


ANY_SESSION = (None, *(h.session(state, 6) for state in ls.SESSION_ORDER))


def test_generated_lanes_keep_the_promises():
    sites = {"harbor": h.site(h.leaf(6), h.leaf(7))}
    seen, count = set(), 0
    for (case, machine, last, sessions), back in itertools.product(
            one_machine_cases(RECORDS, ANY_SESSION), (False, True)):
        how, state, *_ = case = (*case, back)
        got = h.one(h.lane(6, h.held(7) if back else 7), machine, last_read=last, sites=sites)
        assert got.state in STATES and "None" not in got.reason, case
        if how != "read":
            assert got.state == "unknown" and got.next is None, case
        elif state == "unknown":
            assert got.state in ("unknown", "needs_you"), case
            assert set(kinds(got)) <= {"question"}, case
        elif state == "waiting_on_job":
            assert got.state in ("working", "needs_you") and set(kinds(got)) <= {"question"}, case
        assert (got.state == "needs_you") == (how == "read" and bool(kinds(got))), case
        if got.next is not None:
            issue = next(i for i in got.issues if i.issue == got.next.issue)
            assert issue.status != "finished" and not issue.held_back and issue.stuck is None, case
            assert not (state is not None and issue.issue == "Issue-6" and state != "idle"), case
        assert [s.session for s in got.sessions] == (sessions if how != "missing" else []), case
        seen.add(got.state)
        count += 1
    assert (count, seen) == (5 * 6 * 7 * 7 * 2, set(STATES))


MERGE_TEXTS = (h.OPEN, h.PARKED, h.merging(CI, minutes=10), h.merging(CI, minutes=40), h.OUTSIDE)


def two_machine_cases(texts, mine, theirs):
    """(case, gannet, tern, last_read): Issue-6 with each text and a session of `mine`, None for none, on gannet and
    of `theirs` on tern, whose snapshot does not say what is so now."""
    not_current = {
        "old": lambda *c: (h.old("tern", *c), []),
        "missing": lambda *c: (h.missing("tern"), [h.snapshot("tern", *c)]),
        "part": lambda *c: (h.read("tern", *c, not_read=[("sessions", "no list")]), []),
        "last": lambda *c: (h.read("tern", c[0], not_read=[("sessions", "no list")]), [h.snapshot("tern", *c)])}
    for (how, make), one, other, text in itertools.product(not_current.items(), mine, theirs, texts):
        gannet = h.read("gannet", h.record(6, text), *([] if one is None else [one]))
        yield (how, one and one.state, other.state, text), gannet, *make(h.record(6, text), other)


def test_a_second_machine_that_is_not_current_on_the_same_issue():
    """gannet's session on Issue-6 beside tern's, which comes from a snapshot that does not say what is so now."""
    seen, count = set(), 0
    for (case, gannet, tern, last), lane in itertools.product(
            two_machine_cases(MERGE_TEXTS, ANY_SESSION, ANY_SESSION[1:]), (h.lane(6), h.lane(6, 7))):
        how, mine, theirs, text, _ = case = (*case, len(lane.issues))
        got, alone = h.one(lane, gannet, tern, last_read=last), h.one(lane, gannet)
        assert "None" not in got.reason, case
        assert len(got.sessions) == len(alone.sessions) + 1, case
        parked = text == h.PARKED
        held = mine is not None and not (mine == "idle" and parked)
        if held and how == "part" and theirs == "needs_operator":  # it asks now, whatever else was not read
            assert got.state == "needs_you" and "asked" in kinds(got), case
        elif held and how == "part" and "merge_again" in kinds(alone) and theirs in ls.BUSY:  # it is at work now
            left = [kind for kind in kinds(alone) if kind != "merge_again"]
            assert (got.state, kinds(got)) == ("needs_you" if left else "waiting", left), case
        elif held:  # gannet's session holds the issue
            assert (got.state, got.reason, got.since, kinds(got)) == (
                alone.state, alone.reason, alone.since, kinds(alone)), case
        elif not (theirs == "idle" and parked):  # only tern's does
            assert got.state == "unknown" and got.reason.startswith("tern "), case
            assert got.next is None or got.next.issue == "Issue-7", case
        seen.add(got.state)
        count += 1
    assert (count, seen) == (4 * 6 * 5 * 5 * 2, {"unknown", "needs_you", "working", "waiting", "idle"})


# --- an issue in no lane ----------------------------------------------------------------------


def loose_and_in_lanes(lanes, *machines, **options):
    """What an issue needs in no lane, () when nothing is known of it, and in a lane of its own, for each of `lanes`,
    (issue, machine). The board has one other lane, and each site is as SITES has it."""
    other = h.lane(1, title="other")
    *_, records, _, board = h.decide_parts([other], *machines, sites=SITES, **options)
    loose = {got.issue.issue: got.needs for got in board.loose}
    assert loose.keys() == {issue for _, issue in records} | {one.session.issue for one in board.sessions}
    for issue, on in lanes:
        board = h.decide([other, h.lane(issue, machine=on, title="own")], *machines, sites=SITES, **options)
        assert h.name(issue) not in {got.issue.issue for got in board.loose}
        yield loose.get(h.name(issue), ()), board.lanes[1].needs


def test_a_loose_issue_needs_what_it_needs_in_a_lane_of_its_own():
    records, seen = RECORDS | MORE_RECORDS, set()
    for case, machine, last, _ in one_machine_cases(records, (*ANY_SESSION, *AT_BREAKS.values())):
        for loose, own in loose_and_in_lanes([(6, "gannet"), (7, "gannet")], machine, last_read=last):
            assert loose == own, case
            seen |= {need.kind for need in loose}
    assert seen == set(NEEDS)
    for case, gannet, tern, last in two_machine_cases(
            (*MERGE_TEXTS, *records["person"]), (*ANY_SESSION, *AT_BREAKS.values()),
            (*ANY_SESSION[1:], *AT_BREAKS.values())):
        with_session = ("tern",) if case[1] is None else ("gannet", "tern")
        for loose, own in loose_and_in_lanes([(6, on) for on in with_session], gannet, tern, last_read=last):
            assert loose == own, case


def test_the_machine_with_the_session_judges_the_records():
    """tern does not have the project, so a lane there does not know the records."""
    machines = [h.read("gannet", h.record(6), STOPPED), h.read("tern", projects=())]
    (loose, on_gannets_lane), (_, on_terns_lane) = loose_and_in_lanes([(6, "gannet"), (6, "tern")], *machines)
    assert loose == on_gannets_lane == (ls.Need("stopped", "harbor", "Issue-6", "gannet", h.LONG_AGO, False, None),)
    assert on_terns_lane == ()


@pytest.mark.parametrize("one, other", [("gannet", "tern"), ("tern", "gannet")])
def test_each_session_is_judged_by_its_own_machine(one, other):
    """The other machine could read neither its sessions nor the project's state: only the last read has a session."""
    machines = [h.read(one, h.record(6), STOPPED),
                h.read(other, projects=("quarry",), not_read=[("sessions", "no list"), ("state", "no state", "harbor")])]
    (got,) = h.decide(h.lane(1), *machines, sites=SITES,
                      last_read=[h.snapshot(other, STOPPED, taken_at=h.LONG_AGO)]).loose
    assert got.needs == (ls.Need("stopped", "harbor", "Issue-6", one, h.LONG_AGO, False, None),)
    assert (got.issue.not_known, {s.machine for s in got.sessions}) == ("no state", {one, other})


@pytest.mark.parametrize("machine, why", [
    (h.read("gannet", h.record(6), not_read=[("stuck", "it changed", "harbor", "Issue-6")]), "it changed"),
    (h.old("gannet", h.record(6)), "only an old snapshot of gannet has them"),
])
def test_a_loose_issue_whose_record_was_not_read_says_so(machine, why):
    (got,) = h.decide(h.lane(1), machine, sites=SITES).loose
    assert (got.issue.issue, got.issue.not_known, got.needs, got.sessions) == ("Issue-6", why, (), ())


def test_an_issue_of_an_unknown_project():
    mine = h.session("idle", 3, site="elsewhere")
    board = h.decide(h.lane(1), h.read("gannet", h.record(3, site="elsewhere"), mine), sites=SITES)
    assert (board.loose, [s.session for s in board.sessions]) == ((), [mine])


def test_which_issues_are_loose():
    content = [h.record(1), h.session("working", 1), h.record(7), h.session("working", 6),
               h.record(9, site="quarry"), h.session("working")]
    board = h.decide(h.lane(1), h.read("gannet", *content), sites=SITES)
    assert [(one.issue.site, one.issue.issue, len(one.sessions)) for one in board.loose] == [
        ("harbor", "Issue-6", 1), ("harbor", "Issue-7", 0), ("quarry", "Issue-9", 0)]
    assert {s.session.issue for s in board.sessions} == {None, "Issue-6"}


def test_a_loose_issue_waits_for_a_recorded_dependency():
    lane = h.lane(8, sites=("quarry",))
    for waits, want in (([(6, "quarry:Issue-8")], []), ([], ["stopped"])):
        machine = h.read("gannet", h.record(6), STOPPED, waits=waits)
        (got,) = h.decide(lane, machine, sites=SITES).loose
        assert ([need.kind for need in got.needs], [wait.lane for wait in got.issue.waits_for]) == (want, [0] * len(waits))
        own = h.decide([lane, h.lane(6)], machine, sites=SITES).lanes[1]
        assert own.needs == got.needs


@pytest.mark.parametrize("machines, planning, where", [
    ([h.read("gannet", ASKED)], (), "gannet"), ([h.missing("gannet")], (ASKED,), None)])
def test_a_question_on_a_loose_issue(machines, planning, where):
    (got,) = h.decide(h.lane(1), *machines, planning=planning, sites=SITES).loose
    assert [(need.kind, need.machine) for need in got.needs] == [("question", where)]
    assert [option.id for option in got.issue.stuck.options] == ["east", "west"]


HOSTILE = "".join(HOSTILE_TEXTS)
BIDI, LONE = "\u202e", "\ud800"


def hostile_text():
    return HOSTILE + "\n\x1b[2J" + BIDI + LONE


def hostile_board(build=h.decide):
    text = hostile_text()
    sites = {"harbor": h.site(h.leaf(6, depends_on=[text, "a:b:c"]), h.leaf(7))}
    extreme = h.checklist("x pull", "? mergemr", log=[
        "- 0001-01-01 00:00  mergemr: " + CI, "- 9999-12-31 23:59  mergemr: waiting (16): " + BIDI])
    boards = []
    for created in ("0001-01-01T00:00:00+14:00", "9999-12-31T23:59:00-12:00", "0001-01-01 00:00", "9999-12-31 23:59", text):
        for offset in (-1439, 1439):
            boards.append(build(
                [h.lane(6, 7, title=text), h.lane(text, 8, title=text)],
                h.read("gannet", h.record(6, extreme, h.stuck_text(created)), h.record(7, extreme),
                       h.record(text + "!", extreme, h.stuck_text(created)), h.session("idle", text + "!", name=text),
                       h.session("unknown", 7, name=text, last_said=text, waiting_for=text), h.session("idle", text),
                       waits=[(7, text), (text, text)], not_read=[(text, text), ("checklist", text, "harbor", text)],
                       offset=offset), sites=sites))
    return boards


def test_hostile_text_never_raises():
    for board in hostile_board():
        assert board.lanes[0].state in STATES and len(board.lanes[0].sessions) + len(board.lanes[1].sessions) == 2
        assert [(one.issue.issue, len(one.sessions)) for one in board.loose] == [(HOSTILE + "\n\x1b[2J" + BIDI + LONE + "!", 1)]
        assert "stuck" in [need.kind for need in board.loose[0].needs]
    text = HOSTILE + BIDI + LONE
    got = h.one(h.lane(6), h.read("gannet", h.record(6), h.session("unknown", 6, name=text)))
    assert got.reason == f"what the session {text} on Issue-6 is doing is not known"


def test_the_result_can_be_written_as_json():
    def time(value):
        assert isinstance(value, datetime), value
        return value.isoformat()

    boards = [h.decide(lanes, *machines, **options) for _, (lanes, machines, options), _ in PAIRS.values()]
    for board in boards + hostile_board():
        assert json.loads(json.dumps(dataclasses.asdict(board), default=time))["lanes"][0]["state"] in STATES
    asked = json.dumps(dataclasses.asdict(h.decide(h.lane(6), h.read("gannet", ASKED))), default=time)
    assert [o["id"] for o in json.loads(asked)["lanes"][0]["issues"][0]["stuck"]["options"]] == ["east", "west"]


# --- devagent's own text ----------------------------------------------------------------------


# A call of devagent's `_wait`, with its rule, its reason and its own message; and each line that has one.
WAIT_CALL_RE = re.compile(r'(?<![\w#])_wait ([0-9]+|[a-z]+) +"((?:[^"\\]|\\.)*)"(?: +"((?:[^"\\]|\\.)*)")?')
WAIT_LINE_RE = re.compile(r"^(?!#)(?!_wait\(\)).*?\b_wait [0-9a-z]", re.M)


def test_a_wait_call_whose_rule_is_a_word_is_found():
    """devagent #911 added `_wait gate`: a pin that moves to it must not leave the next test green unread."""
    line = '_wait gate "a reason"'
    assert WAIT_CALL_RE.findall(line) == [("gate", "a reason", "")]
    assert len(WAIT_LINE_RE.findall(line)) == 1


@pytest.mark.parametrize("pin", ["floor", "latest"])
def test_devagent_logs_each_wait_in_a_form_that_is_read(pin):
    text = (require_devagent(pin=pin) / "scripts" / "mergemr.sh").read_text(encoding="utf-8").replace("\\\n", " ")
    assert 'local line="waiting ($1): $2" msg="${3:-waiting ($1): $2}"' in text
    calls = WAIT_CALL_RE.findall(text)
    rules = {"2", "5", "6", "7", "8", "12", "13", "16", "19", "read"}
    assert {rule for rule, _, _ in calls} == rules
    assert dr.MERGE_RULES == rules | {"gate"}  # no pinned release writes `gate` yet
    assert len(calls) == len(WAIT_LINE_RE.findall(text))
    for rule, reason, own in calls:
        logged = own or f"waiting ({rule}): {reason}"
        assert dr.last_merge_wait(dr.read_log(h.merging(logged)))[0] == rule


# --- the docs page ----------------------------------------------------------------------------

DOC = Path(__file__).resolve().parent.parent / "docs" / "lane-board.md"
TYPES = (ls.LaneBoard, ls.LaneState, ls.IssueRef, ls.NextIssue, ls.Need, ls.IssueState, ls.Wait, ls.LaneSession,
         ls.LaneMachine, ls.LooseIssue)


def test_doc_lists_the_states_needs_and_fields():
    tables = {table.header[0]: [row[0].strip("`") for row in table.rows] for table in md_tables(markdown_text(DOC))}
    # Unknown has three rows, since a need and a working session come before two of its causes.
    order = [state for state, _ in itertools.groupby(tables["State"])]
    assert order == ["unknown", "needs_you", "working", "unknown", "waiting", "idle", "unknown", "blocked", "empty"]
    assert set(order) == set(STATES)
    assert tuple(tables["Need"]) == NEEDS and tuple(tables["Status"]) == STATUSES
    for kind in TYPES:
        assert tables[f"`{kind.__name__}`"] == [field.name for field in dataclasses.fields(kind)]


def test_formats_doc_names_the_gate_rule():
    """With the devagent commit that writes it first, since no release does yet."""
    text = " ".join(markdown_text(DOC.with_name("devagent-formats.md")).split())
    assert "a number, `read` or `gate`" in text and "0dc06392" in text


def test_doc_states_the_rules():
    text = " ".join(markdown_text(DOC).split())
    for phrase in (
            "The first row that applies gives the state",
            "a machine is **current** when",
            "30 minutes or more after",
            "2, 5, 6, 8 and `gate` wait for a person",
            "or a merge gate that you must settle",
            "A rule that Gantry does not know is treated the same",
            "finished when its leaf or its checklist is",
            "An issue with no leaf counts as open, and is never the next issue",
            "It never decides the state",
            "A dependency that matches no leaf counts as not closed",
            "`gantry build` writes [the page](#the-page) when",
            "only by one whose list is at least as current as its own",
            "only such a session can end a phase break",
            "judged by the machine that the session runs on",
            "of a project that Gantry does not know"):
        assert phrase in text, phrase
    said = section(markdown_text(DOC), "## What the result does not say")
    assert len(re.findall(r"^- ", said, re.M)) == 6
    for phrase in ("changes no lane", "read once", "has no `since`", "only an old snapshot holds",
                   "was ever read from it", "with no id"):
        assert phrase in " ".join(said.split()), phrase
    limits = section(markdown_text(DOC), "## Known limits")
    assert len(re.findall(r"^- ", limits, re.M)) == 4
    for phrase in ("only when its text changes", "summer time", "differ from the fires", "in no lane can show"):
        assert phrase in " ".join(limits.split()), phrase
