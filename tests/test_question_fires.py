"""The fire of a held question (#284): its one-line text, its age, the finish command of an answer that
stopped part way, and what a documented STUCK file that could not be opened says.

docs/daily-screen.md "STUCK markers" states the rules.
"""

from datetime import timedelta

import pytest

from gantry import devagent_records as dr
from gantry import fires
from gantry.devagent_commands import FORMS, NO_COMMAND_WHY, PARTS, command
from gantry.portfolio_json import IssueStuck
from test_fires import (
    PARKED,
    REFERENCE,
    UNPARKED,
    UNREAD,
    by_source,
    collect,
    daily_screen_text,
    document_facts,
    fake_result,
    folder,
    leaf,
    present,
    site,
    site_records,
    stuck,
)
from test_question_markers import NOON, answer_block, kind_text, question_text

ASKED = "step 2 draft: Two berths fit the plan."
COMMAND = "/devagent:answer harbor Issue-13 01 --finish"
NOT_FINISHED = "answered, but the answer was not finished"


def read(text):
    return present(dr.read_stuck(text))


def report_of(record, *, state="pending", checklist=UNPARKED, name="harbor", issue="Issue-13", leaves=None,
              issue_facts=()):
    leaves = [leaf(issue, state)] if leaves is None else leaves
    result = fake_result(site(name, leaves), issue_facts=dict(issue_facts))
    return stuck(result, {name: site_records(folder(issue, record, checklist))})


def only_fire(report):
    assert len(report.fires) == 1
    return report.fires[0]


@pytest.mark.verifies("gantry:FR-10")
def test_question_fire_has_one_line_and_an_age():
    report = report_of(read(question_text()))
    fire = only_fire(report)
    assert fire.why == ("question 01: " + ASKED,) and "\n" not in fire.why[0]
    assert (fire.since, fire.age) == (NOON, REFERENCE - NOON) and fire.age == timedelta(days=7, hours=14, minutes=30)
    assert fire.unreadable is False
    assert by_source(report, "stuck") == [("harbor", "read", None)]


def test_question_with_no_number_says_so_by_its_absence():
    fire = only_fire(report_of(read(question_text(How_to_answer=None))))
    assert fire.why == ("question: " + ASKED,)


@pytest.mark.parametrize(("state", "checklist"), [("parked", UNPARKED), ("pending", PARKED), ("pending", UNREAD),
                                                  ("parked", UNREAD)],
                         ids=["leaf_parked", "checklist_parked", "checklist_unread", "both"])
@pytest.mark.verifies("gantry:FR-10")
def test_question_is_held_when_parked(state, checklist):
    report = report_of(read(question_text()), state=state, checklist=checklist)
    fire = only_fire(report)
    assert fire.why == ("question 01: " + ASKED,) and fire.fail_closed is None
    assert report.stuck_parked == {}
    assert by_source(report, "stuck") == [("harbor", "read", None)]


@pytest.mark.parametrize("text", [kind_text(), "Step:        2 draft\nReason:      r\nCreated:     2026-01-12 09:30\n"],
                         ids=["watchdog", "plain"])
@pytest.mark.parametrize(("state", "checklist"), [("parked", UNPARKED), ("pending", PARKED)])
def test_other_marker_still_parks(text, state, checklist):
    report = report_of(read(text), state=state, checklist=checklist)
    assert report.fires == () and report.stuck_parked == {"harbor": ("Issue-13",)}


@pytest.mark.parametrize("leaves", [[], [leaf("Issue-13", "done")]], ids=["no_leaf", "finished_leaf"])
def test_question_with_no_open_leaf_is_counted(leaves):
    report = report_of(read(question_text()), leaves=leaves)
    assert report.fires == () and report.stuck_no_open_leaf == {"harbor": ("Issue-13",)}


def test_question_in_an_unread_site_fails_closed():
    result = fake_result(site("harbor", read=False, reason="WBS.md is not valid UTF-8 at byte 7"))
    fire = only_fire(stuck(result, {"harbor": site_records(folder("Issue-13", read(question_text())))}))
    assert fire.fail_closed == "leaf_unknown"
    assert fire.why == ("leaf unknown: WBS.md was not read into the build; question 01: " + ASKED,)


def test_answered_question_names_the_finish_command():
    fire = only_fire(report_of(read(question_text(answer_block())), checklist=PARKED))
    assert fire.why == (f"question 01: {NOT_FINISHED}; finish it with {COMMAND}; {ASKED}",)


def test_damaged_answer_has_no_command():
    fire = only_fire(report_of(read(question_text(answer_block(By=None)))))
    assert fire.why == (f"question 01: {NOT_FINISHED}; no command, because the answer block is not in the form the "
                        f"command takes; {ASKED}",)


def test_unknown_option_beside_a_repeated_section_says_why():
    repeated = "\n\n## Evidence\n\nOnce more." + answer_block(Option="gone")
    fire = only_fire(report_of(read(question_text(repeated))))
    assert fire.why == (f"question 01: {NOT_FINISHED}; no command, because the answer block is not in the form the "
                        f"command takes; {ASKED}",)


def test_finish_command_from_three_checked_parts():
    assert command("finish", project="harbor", issue="Issue-13", number="01") == (COMMAND, None)
    assert command("finish", project="dock_2.x", issue="I" * 64, number="1234") == (
        f"/devagent:answer dock_2.x {'I' * 64} 1234 --finish", None)


@pytest.mark.parametrize(("name", "issue", "number", "part"), [
    ("har bor", "Issue-13", "01", "site name"),
    ("harbor\n", "Issue-13", "01", "site name"),
    ("--capture", "Issue-13", "01", "site name"),
    ("", "Issue-13", "01", "site name"),
    ("harbor", "Issue-5.1", "01", "issue name"),
    ("harbor", "I" * 65, "01", "issue name"),
    ("harbor", "Issue-13\n", "01", "issue name"),
    ("harbor", "Issue-13;id", "01", "issue name"),
    ("harbor", "\u0406ssue-13", "01", "issue name"),
    ("harbor", "Issue-13", None, "question number"),
    ("harbor", "Issue-13", "1", "question number"),
    ("harbor", "Issue-13", "12345", "question number"),
    ("harbor", "Issue-13", "\u0660\u0661", "question number"),
])
def test_no_command_says_why(name, issue, number, part):
    assert command("finish", project=name, issue=issue, number=number) == (None, part)


def test_fire_with_no_command_does_not_repeat_the_value():
    fire = only_fire(report_of(read(question_text(answer_block())), issue="Issue-5.1"))
    assert "Issue-5.1" not in fire.why[0]
    assert fire.why == (f"question 01: {NOT_FINISHED}; no command, because the issue name is not in the form the "
                        f"command takes; {ASKED}",)


def test_fire_of_an_issue_that_starts_with_a_digit_says_why():
    """Some devagent commands read a bare number as an issue's number, so no command takes such a name (#361)."""
    fire = only_fire(report_of(read(question_text(answer_block())), issue="13"))
    assert fire.why == (f"question 01: {NOT_FINISHED}; no command, because the issue name is not in the form the "
                        f"command takes; {ASKED}",)


def test_question_on_a_p0_leaf_merges():
    result = fake_result(site("harbor", [leaf("Issue-13", "pending", "P0")]))
    report = collect(result, {"harbor": site_records(folder("Issue-13", read(question_text(answer_block())), PARKED))})
    fire = only_fire(report)
    assert fire.kinds == ("p0_leaf", "stuck") and fire.why[0] == "P0 leaf"
    assert COMMAND in fire.why[1] and (fire.since, fire.age) == (NOON, REFERENCE - NOON)


# --- a documented STUCK file that could not be opened ------------------------------------------------------

UNOPENED = dr.Record(dr.LISTED, None, "STUCK cannot be read: Permission denied")


def documented(kind):
    stuck_ = IssueStuck("2 draft", "Two berths fit the plan.", "2026-01-12T09:30:00+00:00", kind)
    return document_facts({"Issue-13": stuck_})


@pytest.mark.parametrize("state", ["pending", "parked"])
def test_unopened_question_says_so(state):
    report = report_of(UNOPENED, state=state, issue_facts=documented("question"))
    fire = only_fire(report)
    assert fire.why == (f"question: {ASKED}; its options are unknown: STUCK could not be read",)
    assert (fire.since, fire.unreadable) == (NOON, False)
    assert by_source(report, "stuck") == [("harbor", "read_with_problems", "documented STUCK files not read: 1")]


def test_unopened_marker_of_unknown_kind_says_so():
    report = report_of(UNOPENED, issue_facts=documented(None))
    fire = only_fire(report)
    assert fire.why == (f"{ASKED}; not known whether it is a question: STUCK could not be read",)
    assert (fire.since, fire.unreadable) == (NOON, False)
    assert by_source(report, "stuck") == [("harbor", "read_with_problems", "documented STUCK files not read: 1")]


def test_unopened_marker_of_unknown_kind_still_parks_and_is_reported():
    report = report_of(UNOPENED, state="parked", issue_facts=documented(None))
    assert report.fires == () and report.stuck_parked == {"harbor": ("Issue-13",)}
    assert by_source(report, "stuck") == [("harbor", "read_with_problems", "documented STUCK files not read: 1")]


def test_listed_marker_with_no_reason_reads_as_before():
    report = report_of(dr.Record(dr.LISTED, None, None), issue_facts=documented("watchdog"))
    assert only_fire(report).why == (ASKED,)
    assert by_source(report, "stuck") == [("harbor", "read", None)]


def test_watchdog_fire_reads_as_before():
    fire = only_fire(report_of(read(kind_text())))
    assert fire.why == ("step 3 implement: No progress for 40 minutes.",)
    assert (fire.since, fire.unreadable) == (NOON, False)


# --- the doc ----------------------------------------------------------------------------------------------


def test_daily_screen_doc_states_the_question_texts():
    text = daily_screen_text()
    finish = FORMS["finish"].template.format(project="<site>", issue="<issue>", number="<number>")
    for said in (f"{fires.NOT_FINISHED_WHY}; {fires.FINISH_WHY.format(command=finish)}",
                 f"{fires.NOT_FINISHED_WHY}; {NO_COMMAND_WHY.format(part='<part>')}",
                 fires.OPTIONS_UNKNOWN_WHY, fires.KIND_UNKNOWN_WHY, "documented STUCK files not read: 1",
                 *(f"`{PARTS[field].pattern.pattern}`" for field in FORMS["finish"].parts), "`answer block`"):
        assert said in text, said
