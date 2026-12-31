"""devagent_records.read_stuck on a marker whose first line is `Kind:` (#284): the header every kind
shares, and a question's own parts.

docs/devagent-formats.md "Operator questions and other kinds" states the rules.
"""

import time
from datetime import datetime, timezone

import pytest

from gantry import devagent_records as dr
from test_devagent_records import bom_crlf
from test_samples import ROOT

NOON = datetime(2026, 1, 12, 9, 30, tzinfo=timezone.utc)

HEADER = {
    "Kind": "watchdog",
    "Step": "3 implement",
    "Reason": "No progress for 40 minutes.",
    "Last good": "2 draft",
    "Created": "2026-01-12T09:30:00+00:00",
}
BODY = "The session printed nothing after its last test run.\n\nIts process is still there."


def kind_text(body=BODY, **changes):
    """A marker with a `Kind:` header; a change to None leaves that line out."""
    header = {**HEADER, **{name.replace("_", " "): value for name, value in changes.items()}}
    lines = [f"{name + ':':<13}{value}" for name, value in header.items() if value is not None]
    return "\n".join(lines) + "\n\n" + body + "\n"


def fields(marker):
    return {"step": marker.step, "step_name": marker.step_name, "reason": marker.reason,
            "last_good": marker.last_good, "created": marker.created, "created_format": marker.created_format,
            "problems": marker.problems}


WHOLE = {"step": 3, "step_name": "implement", "reason": "No progress for 40 minutes.", "last_good": "2 draft",
         "created": NOON, "created_format": "iso_offset", "problems": ()}


# --- the header every kind shares --------------------------------------------------------------------------


def test_watchdog_marker_reads_its_header():
    got = dr.read_stuck(kind_text())
    assert type(got) is dr.KindMarker and dr.stuck_kind(got) == "watchdog"
    assert fields(got) == WHOLE
    assert got.body == BODY


@pytest.mark.parametrize(("changes", "problem", "lost"), [
    ({"Step": None}, "stuck_no_step", {"step": None, "step_name": None}),
    ({"Step": "draft"}, "stuck_no_step", {"step": None, "step_name": None}),
    ({"Reason": None}, "stuck_no_reason", {"reason": None}),
    ({"Created": None}, "stuck_no_created", {"created": None, "created_format": "unparseable"}),
    ({"Created": "yesterday"}, "stuck_created_unparseable", {"created": None, "created_format": "unparseable"}),
])
def test_kind_header_problems(changes, problem, lost):
    got = dr.read_stuck(kind_text(**changes))
    assert fields(got) == {**WHOLE, **lost, "problems": (problem,)}
    assert got.kind == "watchdog" and got.body == BODY


def test_kind_header_values_are_stripped_and_the_first_counts():
    text = ("Kind: \t watchdog \t\nStep:        3 implement  \nReason:\nReason:      First.  \nReason:      Second.\n"
            "Last good:   (none)\nCreated:     2026-01-12T09:30:00+00:00 \t\n"
            "## Notes\n\nCreated:     2025-01-01 00:00\n")
    got = dr.read_stuck(text)
    assert got.kind == "watchdog"
    assert fields(got) == {**WHOLE, "reason": "First.", "last_good": None}
    assert got.body == "## Notes\n\nCreated:     2025-01-01 00:00"


def test_kind_marker_with_no_body():
    got = dr.read_stuck(kind_text(body="\n \t\n"))
    assert fields(got) == WHOLE and got.body == ""


OLD_PROBLEMS = ("stuck_no_step", "stuck_no_created")


@pytest.mark.parametrize(("text", "expected"), [
    ("Kind:   \t\nStep:        2 draft\nReason:      r\nCreated:     2026-01-12 09:30\n",
     dr.StuckMarker(None, None, "r", None, datetime(2026, 1, 12, 9, 30), "local_minutes", ("stuck_no_step",))),
    ("Step:        2 draft\nKind:        question\nReason:      r\nCreated:     2026-01-12 09:30\n",
     dr.StuckMarker(2, "draft", "r", None, datetime(2026, 1, 12, 9, 30), "local_minutes", ())),
    ("\nKind:        question\nStep:        2 draft\nReason:      r\nCreated:     2026-01-12 09:30\n",
     dr.StuckMarker(None, None, "r", None, datetime(2026, 1, 12, 9, 30), "local_minutes", ("stuck_no_step",))),
    ("kind:        question\nStep:        2 draft\nReason:      r\n\nmore\n",
     dr.StuckMarker(None, None, "r\n\nmore", None, None, "unparseable", OLD_PROBLEMS)),
], ids=["empty_value", "second_line", "blank_first_line", "lower_case"])
def test_kind_only_counts_on_the_first_line(text, expected):
    got = dr.read_stuck(text)
    assert type(got) is dr.StuckMarker and got == expected
    assert dr.stuck_kind(got) is None


HOSTILE = {
    "nul": "Kind:\x00\nStep: \x00 x\nReason: \x00\n",
    "surrogate": "Kind: \ud800\nReason: \udfff\n\n\ud800",
    "no_newline": "Kind:x",
    "headings_only": "Kind: question\n" + "## \n" * 50,
    "separators": "Kind: a\u2028b\nStep: 1 a\u2029\nCreated: \u0661\n",
    "long_step": "Kind: x\nStep: " + "9" * 5000 + " draft\n",
}


@pytest.mark.parametrize("name", sorted(HOSTILE))
def test_kind_reader_never_raises(name):
    assert isinstance(dr.read_stuck(HOSTILE[name]), dr.KindMarker)


@pytest.mark.parametrize("text", [
    "Kind:" + " " * 200_000,
    "Kind:" + " " * 200_000 + "x" + " " * 200_000 + "y",
    "Kind: x\nReason: a" + " \t" * 100_000 + "b\n",
], ids=["only_blanks", "blanks_twice", "blanks_in_reason"])
def test_kind_reader_is_linear_in_blanks(text):
    start = time.process_time()
    assert isinstance(dr.read_stuck(text), dr.StuckMarker)
    assert time.process_time() - start < 2


# --- a question's own parts --------------------------------------------------------------------------------

QUESTION_HEADER = {"Kind": "question", "Step": "2 draft", "Reason": "Two berths fit the plan.",
                   "Last good": "0 pull"}
SECTIONS = {
    "Question": "Which berth takes the relief crane?",
    "Impediment": "The north quay plan names two berths.\n\nNeither is marked as preferred.",
    "Options": "- `north` (recommended) Berth the crane on the north quay.\n- `south` Berth it on the south quay.",
    "Evidence": "The tide table allows either.",
    "How to answer": "/devagent:answer harbor Issue-13 01 north\nOther options: south",
}
NORTH = dr.Option("north", "Berth the crane on the north quay.", (), True)
SOUTH = dr.Option("south", "Berth it on the south quay.", (), False)
ANSWER = {"Option": "north", "Text": "-", "Answered": "2026-01-12T10:00:00+00:00", "By": "operator"}


def question_text(extra="", **changes):
    """A question marker in hold.sh's layout. A header line or section changed to None is left out; `extra`
    follows the last section."""
    changes = {name.replace("_", " "): value for name, value in changes.items()}
    header = {**QUESTION_HEADER, **{name: changes.pop(name) for name in HEADER if name in changes}}
    sections = {**SECTIONS, **changes}
    body = "\n\n".join(f"## {name}\n\n{value}" for name, value in sections.items() if value is not None)
    return kind_text(body=body + extra, **header)


def answer_block(**changes):
    keys = {**ANSWER, **changes}
    lines = "\n".join(f"{name + ':':<13}{value}" for name, value in keys.items() if value is not None)
    return "\n\n## Answer\n\n" + lines


def parts(marker):
    return {name: getattr(marker, name) for name in
            ("number", "question", "impediment", "options", "evidence", "answered", "problems")}


WHOLE_QUESTION = {
    "number": "01", "question": SECTIONS["Question"], "impediment": SECTIONS["Impediment"],
    "options": (NORTH, SOUTH), "evidence": SECTIONS["Evidence"], "answered": False, "problems": (),
}


def test_question_reads_every_part():
    got = dr.read_stuck(question_text())
    assert type(got) is dr.QuestionMarker and dr.stuck_kind(got) == dr.QUESTION
    assert parts(got) == WHOLE_QUESTION
    assert (got.step, got.step_name, got.reason, got.created) == (2, "draft", "Two berths fit the plan.", NOON)
    assert got.body.startswith("## Question\n") and got.body.endswith("Other options: south")


def test_question_reads_the_same_with_bom_and_crlf():
    assert dr.read_stuck(bom_crlf(question_text())) == dr.read_stuck(question_text())


def test_question_reads_a_tag():
    line = "- `west` [grant: improve +1] Follow the west rows."
    got = dr.read_stuck(question_text(Options=SECTIONS["Options"] + "\n" + line))
    assert got.options == (NORTH, SOUTH,
                           dr.Option("west", "Follow the west rows.", (("grant", "improve +1"),), False))
    assert got.problems == ()


def test_question_reads_a_tag_on_the_recommended_option():
    got = dr.read_stuck(question_text(Options="- `a` (recommended) [grant: improve +3] Go on."))
    assert got.options == (dr.Option("a", "Go on.", (("grant", "improve +3"),), True),)


@pytest.mark.parametrize(("options", "expected", "problem"), [
    # devagent refuses to write either: these are hand-made.
    (SECTIONS["Options"].replace(" (recommended)", ""), (False, False), "question_no_recommended"),
    (SECTIONS["Options"].replace("`south`", "`south` (recommended)"), (True, True), "question_many_recommended"),
], ids=["none", "two"])
def test_question_without_a_recommended_option(options, expected, problem):
    got = dr.read_stuck(question_text(Options=options))
    assert [option.id for option in got.options] == ["north", "south"]
    assert tuple(option.recommended for option in got.options) == expected
    assert got.problems == (problem,)


MISSING = [("Question", "question", None, "question_no_question"),
           ("Impediment", "impediment", None, "question_no_impediment"),
           ("Options", "options", (), "question_no_options"),
           ("Evidence", "evidence", None, "question_no_evidence"),
           ("How to answer", "number", None, "question_no_number")]


@pytest.mark.parametrize("value", [None, " \t"], ids=["missing", "empty"])
@pytest.mark.parametrize(("section", "part", "lost", "problem"), MISSING, ids=[row[1] for row in MISSING])
def test_question_missing_section(section, part, lost, problem, value):
    got = dr.read_stuck(question_text(**{section: value}))
    assert parts(got) == {**WHOLE_QUESTION, part: lost, "problems": (problem,)}


@pytest.mark.parametrize("line", [
    "- west Follow the west rows.",
    "- `West` Follow the west rows.",
    "- `west`",
    "- `west` [grant: improve +1 Follow the west rows.",
    "- `north` Follow the west rows.",
    "- `west`  (recommended) Follow the west rows.",
    "- `west` (recommended) (recommended) Follow the west rows.",
    "- `west` [grant: a] [grant: b] Follow the west rows.",
    "  Follow the west rows.",
], ids=["no_backticks", "upper_case_id", "no_text", "unclosed_tag", "repeated_id", "two_blanks",
        "recommended_twice", "two_tags", "not_an_option"])
def test_question_malformed_option_line(line):
    got = dr.read_stuck(question_text(Options=SECTIONS["Options"] + "\n" + line))
    assert parts(got) == {**WHOLE_QUESTION, "problems": ("question_option_malformed",)}
    assert line in got.body


def test_question_whose_options_are_all_malformed():
    got = dr.read_stuck(question_text(Options="- north\n- south"))
    assert got.options == () and got.problems == ("question_option_malformed",)


def test_question_repeated_and_unknown_sections():
    got = dr.read_stuck(question_text("\n\n## Question\n\nA second question?\n\n## Weather\n\nFog."))
    assert parts(got) == {**WHOLE_QUESTION, "problems": ("question_section_repeated", "question_unknown_section")}


def test_question_number_counts_only_under_how_to_answer():
    got = dr.read_stuck(question_text(Evidence="/devagent:answer harbor Issue-13 07 north"))
    assert got.number == "01"
    got = dr.read_stuck(question_text(How_to_answer="See /devagent:answer harbor Issue-13 01 north"))
    assert got.number is None and got.problems == ("question_no_number",)


def test_header_problems_come_first():
    got = dr.read_stuck(question_text(Step=None, Evidence=None))
    assert got.problems == ("stuck_no_step", "question_no_evidence")


def test_answered_question_keeps_its_number():
    got = dr.read_stuck(question_text(answer_block()))
    assert parts(got) == {**WHOLE_QUESTION, "answered": True}


@pytest.mark.parametrize("changes", [
    {"Option": None}, {"Text": None}, {"Answered": None}, {"By": None}, {"By": ""},
    {"Done": "2026-01-12T10:00:01+00:00"}, {"Option": "gone"}, {"Option": "(none)", "Text": "(none)"},
], ids=["no_option", "no_text", "no_answered", "no_by", "empty_by", "done", "unknown_option", "no_reply"])
def test_damaged_answer_block_is_named(changes):
    got = dr.read_stuck(question_text(answer_block(**changes)))
    assert parts(got) == {**WHOLE_QUESTION, "answered": True, "problems": ("question_answer_damaged",)}


def test_answer_by_text_alone_is_whole():
    got = dr.read_stuck(question_text(answer_block(Option="(none)", Text="Use the west berth.")))
    assert parts(got) == {**WHOLE_QUESTION, "answered": True}


@pytest.mark.parametrize(("options", "problem"), [
    ("- `north` (recommended) Berth it north.\n- `west` [slow] Berth it west.", "question_option_malformed"),
    ("- `north` (recommended) Berth it north.\n\n## Options\n\n- `west` Berth it west.", "question_section_repeated"),
], ids=["malformed_line", "repeated_section"])
def test_damaged_options_do_not_damage_the_answer(options, problem):
    """The answer names an option Gantry could not read; devagent, which reads options more leniently, finishes it."""
    got = dr.read_stuck(question_text(answer_block(Option="west"), Options=options))
    assert got.answered and got.problems == (problem,)


@pytest.mark.parametrize("heading", ["Question", "Impediment", "Evidence", "How to answer"])
def test_unknown_option_is_damaged_when_another_section_is_repeated(heading):
    """Every option was read, so the answer's can be checked (#361)."""
    repeated = f"\n\n## {heading}\n\nOnce more." + answer_block(Option="gone")
    got = dr.read_stuck(question_text(repeated))
    assert parts(got) == {**WHOLE_QUESTION, "answered": True,
                          "problems": ("question_section_repeated", "question_answer_damaged")}


@pytest.mark.parametrize("heading", ["Question", "Impediment", "Evidence", "How to answer"])
def test_a_known_option_beside_a_repeated_section_is_whole(heading):
    got = dr.read_stuck(question_text(f"\n\n## {heading}\n\nOnce more." + answer_block()))
    assert parts(got) == {**WHOLE_QUESTION, "answered": True, "problems": ("question_section_repeated",)}


def test_first_value_of_an_answer_counts():
    got = dr.read_stuck(question_text(answer_block() + "\nOption:      gone"))
    assert parts(got) == {**WHOLE_QUESTION, "answered": True}


def test_second_answer_heading_is_a_repeated_section():
    got = dr.read_stuck(question_text(answer_block() + "\n## Answer"))
    assert got.answered and got.problems == ("question_section_repeated",)


@pytest.mark.parametrize(("heading", "problems"), [
    ("## Answers", ("question_unknown_section",)), ("### Answer", ()), (" ## Answer", ()),
])
def test_answer_heading_must_be_exact(heading, problems):
    got = dr.read_stuck(question_text(f"\n\n{heading}\n"))
    assert got.answered is False and got.problems == problems


@pytest.mark.parametrize("line", [
    "- `west` [grant: " + "x" * 200_000,
    "- `west`" + " " * 200_000,
    "- `west` [" + "g" * 200_000 + ": x] y",
    "- `" + "w" * 200_000,
], ids=["long_tag", "blanks", "long_tag_name", "long_id"])
def test_option_pattern_is_linear(line):
    start = time.process_time()
    got = dr.read_stuck(question_text(Options=SECTIONS["Options"] + "\n" + line))
    assert time.process_time() - start < 2
    assert got.options == (NORTH, SOUTH) and got.problems == ("question_option_malformed",)


# --- the doc ----------------------------------------------------------------------------------------------


def test_doc_names_every_question_problem():
    assert len(dr.QUESTION_PROBLEM_KINDS) == len(set(dr.QUESTION_PROBLEM_KINDS)) == 11
    text = (ROOT / "docs" / "devagent-formats.md").read_bytes().decode("utf-8")
    assert [kind for kind in dr.QUESTION_PROBLEM_KINDS if f"`{kind}`" not in text] == []
