"""devagent_records.document_stuck (#202): the portfolio JSON's `stuck` as the fire code's STUCK
Record, and where its reading differs from read_stuck's.

docs/devagent-formats.md "What comes from the portfolio JSON" states the rules.
"""

import dataclasses
import json
import subprocess
import sys
from datetime import datetime

import pytest

import helpers_devagent as hd
import sample_portfolio as sp
from gantry import fires
from gantry.devagent_records import (
    ISO_OFFSET,
    LOCAL_MINUTES,
    PRESENT,
    STUCK_NO_REASON,
    KindMarker,
    StuckMarker,
    document_stuck,
    document_stuck_usable,
    read_stuck,
    stuck_kind,
)
from gantry.portfolio_json import IssueStuck, map_document

# The fields the two readers must agree on; `last_good` is not in the document, and no consumer reads it.
COMPARED = tuple(f.name for f in dataclasses.fields(StuckMarker) if f.name != "last_good")


def marker(record):
    assert record.status == PRESENT and record.reason is None
    return record.value


def test_compared_fields_name_every_field_but_last_good():
    assert set(COMPARED) | {"last_good"} == {f.name for f in dataclasses.fields(StuckMarker)}
    assert len(COMPARED) == 6


def test_document_stuck_matches_read_stuck():
    got = map_document(sp.sample_doc())
    carried = {key: facts.stuck for key, facts in got.issue_facts.items() if facts.stuck is not None}
    assert sorted(carried) == [("harbor", "Issue-13"), ("harbor", "Issue-14"), ("harbor", "Issue-16"),
                               ("quarry", "Issue-9")]
    for (site, issue), stuck in carried.items():
        ours = marker(document_stuck(stuck))
        theirs = read_stuck((sp.SAMPLES / site / issue / "STUCK").read_bytes().decode("utf-8"))
        for name in COMPARED:
            assert getattr(ours, name) == getattr(theirs, name), (site, issue, name)
        assert ours.last_good is None


@pytest.mark.parametrize(("stuck", "fields"), [
    (IssueStuck("2 draft", "r", "2026-01-12 09:30"),
     {"step": 2, "step_name": "draft", "created": datetime(2026, 1, 12, 9, 30), "created_format": LOCAL_MINUTES,
      "problems": ()}),
    (IssueStuck("15 review", "r", "2026-01-12T09:30:00+00:00"),
     {"step": 15, "step_name": "review", "created": datetime.fromisoformat("2026-01-12T09:30:00+00:00"),
      "created_format": ISO_OFFSET, "problems": ()}),
    (IssueStuck("2 draft", None, "2026-01-12 09:30"), {"reason": None, "problems": (STUCK_NO_REASON,)}),
    (IssueStuck("2 draft", "two words", "2026-01-12 09:30"), {"reason": "two words", "last_good": None}),
])
def test_document_stuck_fields(stuck, fields):
    got = marker(document_stuck(stuck))
    assert {name: getattr(got, name) for name in fields} == fields


@pytest.mark.parametrize(("kind", "expected"), [(None, StuckMarker), ("stuck", StuckMarker),
                                                ("watchdog", KindMarker)])
def test_document_stuck_keeps_only_a_kind_of_its_own(kind, expected):
    """"stuck" is devagent's word for a marker with no `Kind:` line, so it reads as the file does."""
    got = marker(document_stuck(IssueStuck("2 draft", "r", "2026-01-12 09:30", kind=kind)))
    assert type(got) is expected
    assert stuck_kind(got) == (kind if expected is KindMarker else None) and getattr(got, "body", None) is None


def test_document_stuck_empty_reason_reads_unknown():
    record = document_stuck(IssueStuck("2 draft", "", "2026-01-12 09:30"))
    assert marker(record).reason == "" and marker(record).problems == ()
    assert fires.marker_why(record) == "step 2 draft: reason unknown"


@pytest.mark.parametrize("stuck", [
    None,
    IssueStuck(None, None, None),
    IssueStuck("", "", ""),
    IssueStuck("  ", "r", "2026-01-12 09:30"),
    IssueStuck("draft", "r", "2026-01-12 09:30"),
    IssueStuck("1234567890 draft", "r", "2026-01-12 09:30"),
    IssueStuck("2 draft", "r", None),
    IssueStuck("2 draft", "r", ""),
    IssueStuck("2 draft", "r", "yesterday"),
    IssueStuck("2 draft", "r", "2026-13-45 09:30"),
    IssueStuck(None, "r", "2026-01-12 09:30"),
])
def test_document_stuck_refuses_unusable(stuck):
    assert document_stuck_usable(stuck) is False
    with pytest.raises(ValueError, match="document_stuck needs a stuck with content"):
        document_stuck(stuck)


# --- where the document's reading differs from read_stuck's (pothole devagent Issue-738/909) ---------------

GRID_TEXT = {
    "two_line_reason": "Step:        2 draft\nReason:      First line.\nSecond line.\nLast good:   1 research\n"
                       "Created:     2026-01-12 09:30\n",
    "kind_first": "Kind:        question\nStep:        2 draft\nReason:      Which berth?\n"
                  "Created:     2026-01-12 09:30\n\n## Question\n\nWhich berth takes the ferry?\n",
    "bom": "\ufeffStep:        2 draft\nReason:      r\nCreated:     2026-01-12 09:30\n",
    "inner_created": "Step:        2 draft\nReason:      r\nCreated:     2025-01-01 00:00\nmore\n"
                     "Created:     2026-01-12 09:30\n",
    "trailing_spaces": "Step:        2 draft\nReason:      r\nCreated:     2026-01-12 09:30   \n",
    "nbsp_ends": "Step:        2 draft\u00a0\nReason:      \u00a0r\u00a0\nCreated:     2026-01-12 09:30\n",
    "ls_ends": "Step:        2 draft\u2028\nReason:      r\u2028\nCreated:     2026-01-12 09:30\n",
    "crlf": "Step:        2 draft\r\nReason:      r\r\nCreated:     2026-01-12 09:30\r\n",
    "blank_first": "\nStep:        2 draft\nReason:      r\nCreated:     2026-01-12 09:30\n",
}
# devagent's reading of each (its portfolio.py read_stuck, the same at tests/devagent.pin and
# tests/devagent-latest.pin): the document's `stuck`. test_grid_is_devagents_reading re-derives it.
GRID_DOCUMENT = {
    "two_line_reason": ("2 draft", "First line.", "2026-01-12 09:30"),
    "kind_first": ("2 draft", "Which berth?", "2026-01-12 09:30"),
    "bom": (None, "r", "2026-01-12 09:30"),
    "inner_created": ("2 draft", "r", "2025-01-01 00:00"),
    "trailing_spaces": ("2 draft", "r", "2026-01-12 09:30"),
    "nbsp_ends": ("2 draft", "r", "2026-01-12 09:30"),
    "ls_ends": ("2 draft", "r", "2026-01-12 09:30"),
    "crlf": ("2 draft", "r", "2026-01-12 09:30"),
    "blank_first": ("2 draft", "r", "2026-01-12 09:30"),
}
NOON = datetime(2026, 1, 12, 9, 30)
# The decided outcome for each shape: (the STUCK the fire reads from, its step, step name, reason, created).
# "document": the marker is usable, so the fire takes the document's values. "disk": it is not, so the
# STUCK file is opened and read_stuck's values stand (Task 4 never lists it).
DECIDED = {
    "two_line_reason": ("document", 2, "draft", "First line.", NOON),  # changelogged: first Reason: line only
    "kind_first": ("document", 2, "draft", "Which berth?", NOON),  # both readers agree (#284)
    "bom": ("disk", 2, "draft", "r", NOON),  # devagent gives no step: read from disk, no regression
    "inner_created": ("document", 2, "draft", "r", datetime(2025, 1, 1)),  # accepted residual, changelogged
    "trailing_spaces": ("document", 2, "draft", "r", NOON),  # changelogged: the time now reads
    "nbsp_ends": ("document", 2, "draft", "r", NOON),  # changelogged: stripped
    "ls_ends": ("document", 2, "draft", "r", NOON),  # changelogged: stripped
    "crlf": ("document", 2, "draft", "r", NOON),  # both readers agree
    "blank_first": ("document", 2, "draft", "r", NOON),  # changelogged: the step now reads
}
# read_stuck's own reading of the same bytes, named beside the decision.
DISK = {
    "two_line_reason": (2, "draft", "First line.\nSecond line.", NOON),
    "kind_first": (2, "draft", "Which berth?", NOON),
    "bom": (2, "draft", "r", NOON),
    "inner_created": (2, "draft", "r\nCreated:     2025-01-01 00:00\nmore", NOON),
    "trailing_spaces": (2, "draft", "r", None),
    "nbsp_ends": (2, "draft\u00a0", "\u00a0r\u00a0", NOON),
    "ls_ends": (2, "draft\u2028", "r\u2028", NOON),
    "crlf": (2, "draft", "r", NOON),
    "blank_first": (None, None, "r", NOON),
}


def test_grid_tables_name_the_same_shapes():
    assert set(GRID_TEXT) == set(GRID_DOCUMENT) == set(DECIDED) == set(DISK)


@pytest.mark.parametrize("shape", sorted(GRID_TEXT))
def test_document_reading_differs_from_read_stuck(shape):
    stuck = IssueStuck(*GRID_DOCUMENT[shape])
    disk = read_stuck(GRID_TEXT[shape])
    assert (disk.step, disk.step_name, disk.reason, disk.created) == DISK[shape]
    source, *expected = DECIDED[shape]
    assert document_stuck_usable(stuck) is (source == "document")
    used = marker(document_stuck(stuck)) if source == "document" else disk
    assert [used.step, used.step_name, used.reason, used.created] == expected
    differs = [name for name in ("step", "step_name", "reason", "created")
               if getattr(used, name) != getattr(disk, name)]
    # crlf, kind_first and the disk-read bom read alike; every other shape is a changelogged difference.
    assert (differs == []) is (shape in ("crlf", "bom", "kind_first")), (shape, differs)


DEVAGENT_READ = """
import importlib.util, json, sys
lib = sys.argv[1] + "/scripts/lib"
sys.path.insert(0, lib)
spec = importlib.util.spec_from_file_location("devagent_portfolio", lib + "/portfolio.py")
module = importlib.util.module_from_spec(spec)
sys.modules["devagent_portfolio"] = module
spec.loader.exec_module(module)
print(json.dumps([module.read_stuck(path) for path in sys.argv[2:]]))
"""


@pytest.mark.parametrize("pin", sorted(hd.PINS))
def test_grid_is_devagents_reading(pin, tmp_path):
    # GRID_DOCUMENT is what devagent's aggregator reads from each shape's bytes, at both pins.
    checkout = hd.require_devagent(pin=pin)
    paths = []
    for shape, text in sorted(GRID_TEXT.items()):
        path = tmp_path / shape
        path.write_bytes(text.encode("utf-8"))
        paths.append(str(path))
    done = subprocess.run([sys.executable, "-I", "-c", DEVAGENT_READ, str(checkout), *paths], capture_output=True,
                          check=True)
    read = json.loads(done.stdout)
    got = {shape: (r["step"], r["reason"], r["since"]) for shape, r in zip(sorted(GRID_TEXT), read)}
    assert got == GRID_DOCUMENT
