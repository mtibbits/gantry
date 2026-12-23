"""devagent_records.read_stuck on a marker whose first line is `Kind:` (#284): the header every kind
shares, and a question's own parts.

docs/devagent-formats.md "Operator questions and other kinds" states the rules.
"""

import time
from datetime import datetime, timezone

import pytest

from gantry import devagent_records as dr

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
