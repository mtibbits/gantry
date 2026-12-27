"""The warm-up list as text (#33): each task's context lines, its place and estimate, and the day's slice.

docs/daily-screen.md, "The warm-up list", states the rules.
"""

import dataclasses

import pytest

import helpers_portfolio as hp
from gantry import devagent_records as dr
from gantry.warmup import context_lines, one_line_cut
from helpers_config import sample_build
from helpers_warmup import ISSUE, UNREAD, checklist, folder, records, site_records, stuck
from test_question_markers import answer_block, kind_text, question_text

pytestmark = pytest.mark.verifies("gantry:FR-11")

LEAF = hp.site(hp.node("Dredge the berth", issue=ISSUE)).leaves[0]
NO_ISSUE_LEAF = hp.site(hp.node("Tidy the yard")).leaves[0]

NEXT = checklist(("x", "pull"), ("-", "research"), (" ", "draft"), (" ", "scope"))
PARKED = checklist(("x", "pull"), ("-", "research"), ("P", "draft"), (" ", "scope"))
DONE = checklist(("x", "pull"), ("-", "research"))
NO_STEPS = "## Revision 1\n\nnothing here\n"
MARKER = stuck()
QUESTION = question_text(Step="4 scope", Reason="Two berths fit.")
HOLDS = "holds a question for you at step 4 scope: Two berths fit."


def lines(site, leaf=LEAF):
    return context_lines(leaf, site)


def first(**files):
    return lines(records(**files))[0]


# --- the checklist line -----------------------------------------------------------------------


def test_records_not_read():
    not_read = dr.SiteRecords(dr.NOT_READ, "planning directory does not exist", {}, {})
    linked = site_records(skipped={ISSUE: dr.SKIPPED_LINK})
    # The site's rule comes before the one for a leaf with no issue.
    for leaf in (LEAF, NO_ISSUE_LEAF):
        assert lines(not_read, leaf) == ["devagent records could not be read: planning directory does not exist"]
        assert lines(None, leaf) == ["devagent records could not be read: records not read"]
    assert lines(linked) == ["devagent records could not be read: issue folder is a link"]


def test_no_issue_and_no_folder():
    gone = dr.Record(dr.UNREADABLE, None, dr.FOLDER_MISSING)
    assert lines(records(checklist=NEXT), NO_ISSUE_LEAF) == ["no issue id, so no devagent records"]
    assert lines(site_records()) == ["no devagent records yet"]
    assert lines(site_records(dr.IssueRecords(ISSUE, gone, gone, gone))) == ["no devagent records yet"]


def test_parked():
    earlier = PARKED + "\n## Revision 2\n\n- [ ]  2. draft\n"
    also = "parked at step 2 draft; a STUCK marker is also present"
    assert first(checklist=PARKED) == first(checklist=earlier) == "parked at step 2 draft"
    assert first(checklist=PARKED, stuck=MARKER) == first(checklist=PARKED, stuck=UNREAD) == also


@pytest.mark.parametrize("marker, line", [
    (MARKER, "stuck at step 2 draft: no berth"),
    (stuck(step=None), "stuck (step not recorded): no berth"),
    (stuck(step=None, reason=None), "stuck (step not recorded): no reason recorded"),
    (stuck(reason=None), "stuck at step 2 draft: no reason recorded"),
    (stuck(reason=" \t"), "stuck at step 2 draft: no reason recorded"),
    (UNREAD, "STUCK marker could not be read"),
])
def test_stuck(marker, line):
    got = lines(records(checklist=NEXT, stuck=marker))
    assert got[0] == line
    assert not any(one.startswith("next:") for one in got)


@pytest.mark.parametrize("state", [PARKED, NEXT], ids=["parked", "unparked"])
@pytest.mark.parametrize("changes, where, reason", [
    ({}, " at step 4 scope", "Two berths fit."),
    ({"Step": None}, " (step not recorded)", "Two berths fit."),
    ({"Reason": None}, " at step 4 scope", "no reason recorded"),
    ({"Step": None, "Reason": None}, " (step not recorded)", "no reason recorded"),
])
def test_held_question(state, changes, where, reason):
    header = {"Step": "4 scope", "Reason": "Two berths fit.", **changes}
    comma = "," if where.startswith(" at") else ""
    for extra, line in (("", f"holds a question for you{where}: {reason}"),
                        (answer_block(), f"question answered, but the answer was not finished{comma}{where}: {reason}")):
        got = lines(records(checklist=state, stuck=question_text(extra, **header)))
        assert got[0] == line
        assert not any(word in one for one in got for word in ("parked", "stuck", "next:"))


def test_another_kind_is_not_a_question():
    marker = kind_text(Step="2 draft", Reason="no progress")
    assert first(checklist=PARKED, stuck=marker) == "parked at step 2 draft; a STUCK marker is also present"
    assert first(checklist=NEXT, stuck=marker) == "stuck at step 2 draft: no progress"


def test_question_agrees_with_the_fires(tmp_path):
    """The list and the fires call one marker the same thing: a question, though its issue is parked."""
    built = sample_build(tmp_path)
    quarry = next(site for site in built.sites if site.name == "quarry")
    read = dr.read_issue_records(built.roots, quarry.planning_dir / "Issue-9", site="quarry")
    leaf = next(leaf for leaf in built.inputs["quarry"].data.leaves if leaf.issue == "Issue-9")
    assert read.checklist.value.parked
    assert lines(site_records(read), leaf)[0] == (
        "holds a question for you at step 4 scope: The calibration weights are on loan to another site.")
    assert [one.kinds for one in built.fires.fires if (one.site, one.issue) == ("quarry", "Issue-9")] == [("stuck",)]


def test_checklist_states():
    assert first(checklist=UNREAD) == "checklist could not be read"
    assert first(plan="") == "no checklist yet"
    assert first(checklist=NO_STEPS) == first(checklist=NEXT + "\n## Revision 2\n") == "checklist lists no steps"
    assert first(checklist=DONE) == "all workflow steps done"


@pytest.mark.parametrize("glyph, state", [
    (" ", "not started"), ("~", "in progress"), ("?", "blocked externally"), ("!", "marked stuck; no STUCK marker"),
    ("o", "state not known")])
def test_next_step(glyph, state):
    assert first(checklist=checklist(("x", "pull"), (glyph, "draft"))) == f"next: step 1 draft ({state})"


@pytest.mark.parametrize("files, line", [
    # A question comes before parked, stuck and every checklist state.
    ({"checklist": PARKED, "stuck": QUESTION}, HOLDS),
    ({"checklist": NEXT, "stuck": QUESTION}, HOLDS),
    ({"checklist": UNREAD, "stuck": QUESTION}, HOLDS),
    # Parked comes before a STUCK marker; a STUCK marker before what the checklist says.
    ({"checklist": PARKED, "stuck": MARKER}, "parked at step 2 draft; a STUCK marker is also present"),
    ({"checklist": UNREAD, "stuck": MARKER}, "stuck at step 2 draft: no berth"),
    ({"stuck": MARKER}, "stuck at step 2 draft: no berth"),
    ({"checklist": NO_STEPS, "stuck": MARKER}, "stuck at step 2 draft: no berth"),
    ({"checklist": DONE, "stuck": MARKER}, "stuck at step 2 draft: no berth"),
    ({"checklist": NEXT, "stuck": MARKER}, "stuck at step 2 draft: no berth"),
    # Parked in an earlier block comes before what the active block says.
    ({"checklist": PARKED + "\n## Revision 2\n"}, "parked at step 2 draft"),
    ({"checklist": PARKED + "\n## Revision 2\n\n- [x]  2. draft\n"}, "parked at step 2 draft"),
])
def test_first_rule_wins(files, line):
    """Each pair of rules that one record can satisfy; the first two rules' pairs are in their own tests."""
    assert first(**files) == line


@pytest.mark.parametrize("name", ["stuck", "checklist", "plan"])
def test_a_record_that_was_not_opened_raises(name):
    """A `listed` record says a file is there and was not opened: worded as a missing one it would be a lie."""
    listed = dataclasses.replace(folder(checklist=NEXT), **{name: dr.Record(dr.LISTED, None, None)})
    with pytest.raises(ValueError, match=f"{name} of {ISSUE} was not opened"):
        lines(site_records(listed))


# --- the plan line and the cut ----------------------------------------------------------------


BOXES = "## Tasks\n\n- [x] Sound the channel\n- [ ] Dredge the berth\n- [ ] Lay the fenders\n"
UNMARKED = "first task: Sound the channel (this plan does not mark tasks done)"


@pytest.mark.parametrize("plan, line", [
    (BOXES, "next task: Dredge the berth"),
    (BOXES.replace("[ ]", "[X]"), "all plan tasks ticked"),
    (BOXES.replace("[x]", "[ ]"), UNMARKED),
    ("## Tasks\n\n### Task 1: Sound the channel\n", UNMARKED.replace("Sound", "Task 1: Sound")),
    ("## Tasks\n\n1. Sound the channel\n2. Dredge the berth\n", UNMARKED),
    ("## Tasks\n\nSound the channel, then dredge.\n", "the plan's task list is in a shape Gantry does not read"),
    ("# Plan\n\nDredge it.\n", "the plan lists no tasks"),
    (None, "no plan yet"),
    (UNREAD, "plan could not be read"),
    ("## Tasks\n\n- [x] Sound the channel\n- [ ] \n", "next task: (no text)"),
    ("## Tasks\n\n- [ ]  \t\n", UNMARKED.replace("Sound the channel", "(no text)")),
])
def test_plan_line(plan, line):
    assert lines(records(checklist=NEXT, plan=plan)) == ["next: step 2 draft (not started)", line]


def test_two_lines_at_most():
    """A site or a leaf with no records to read gets one line; every other checklist line is followed by the plan's."""
    one = [lines(None), lines(records(), NO_ISSUE_LEAF), lines(site_records()),
           lines(site_records(skipped={ISSUE: dr.SKIPPED_LINK}))]
    assert [len(got) for got in one] == [1, 1, 1, 1]
    states = [{"checklist": state, "stuck": marker} for state in (PARKED, NEXT, DONE, NO_STEPS, UNREAD, None)
              for marker in (None, MARKER, UNREAD, QUESTION, question_text(answer_block()))]
    for files in states:
        got = lines(records(**files, plan=BOXES))
        assert len(got) == 2 and got[1] == "next task: Dredge the berth", files


@pytest.mark.parametrize("letter", ["a", "\U0001f6a2"], ids=["ascii", "outside_bmp"])
def test_line_cut(letter):
    got = lines(records(checklist=NEXT, plan=f"## Tasks\n\n- [x] done\n- [ ] {letter * 200}\n"))[1]
    assert got == "next task: " + letter * 148 + "\u2026" and len(got) == 160
    assert one_line_cut(letter * 160) == letter * 160
    assert one_line_cut(letter * 161) == letter * 159 + "\u2026"
    # The cut never strips: a space as the 159th character stays, so a cut line is always 160 long.
    assert one_line_cut(letter * 158 + " " + letter * 9) == letter * 158 + " \u2026"


def test_one_line():
    reason = "no berth:\nthe quay\tis\r\n \n full"
    got = lines(records(checklist=NEXT, stuck=stuck(reason=reason), plan="## Tasks\n\n- [x] a\n- [ ] lay\t \tit\n"))
    assert got == ["stuck at step 2 draft: no berth: the quay is full", "next task: lay it"]
    kept = "a\u2028b\u2029c\u00a0d"
    assert one_line_cut(kept) == kept
    assert one_line_cut("a\v\f b") == "a b"
