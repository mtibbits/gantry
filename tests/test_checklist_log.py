"""read_log (#285): the entries of a checklist's `## Log`. docs/devagent-formats.md states the rules."""

from datetime import datetime

import pytest

from gantry.devagent_records import LogEntry, read_log
from test_devagent_records import WRITTEN, bom_crlf

pytestmark = pytest.mark.verifies("gantry:EI-4")

HEAD = "# Issue-6\n\n## Revision 1\n\n- [x]  0. pull\n- [ ]  2. draft\n\n"
PULL = "- 2026-01-12 09:30  pull: fetched harbor#6"
DRAFT = "- 2026-01-12 11:05  draft: imPlan.md written (4 steps); note: "


def log(*lines):
    return HEAD + "## Log\n" + "".join(line + "\n" for line in lines)


def test_entries_in_file_order():
    pull = LogEntry(PULL, datetime(2026, 1, 12, 9, 30), "pull", "fetched harbor#6")
    draft = LogEntry(DRAFT, datetime(2026, 1, 12, 11, 5), "draft", "imPlan.md written (4 steps); note: ")
    assert read_log(log(PULL, DRAFT, PULL)) == (pull, draft, pull)
    assert read_log(log(DRAFT, PULL)) == (draft, pull)  # never sorted by time


def test_what_is_not_the_log_is_left_out():
    text = log(PULL, "", " \t") + "## Revision 2\n\n- [ ]  2. draft\n- 2026-01-13 08:00  no: entry\n"
    assert [entry.text for entry in read_log(text)] == [PULL]
    assert [entry.text for entry in read_log(text + "\n## Log (more)\n" + DRAFT + "\n")] == [PULL, DRAFT]
    assert read_log(HEAD) == read_log("") == read_log(log()) == ()


def test_a_line_that_is_not_an_entry_is_kept():
    odd = ("see the note below", "- [x]  2. draft", "- 2026-01-12 09:30 no colon", "- ٢٠٢٦-01-12 09:30  pull: x",
           "- 2026-01-12T09:30  pull: x", "- 2026-01-12 09:30   : x", "### Aside")
    assert read_log(log(*odd)) == tuple(LogEntry(line, None, None, None) for line in odd)
    # No such time, on any version of Python: newer ones read 24:00 as the next day.
    for time in ("2026-02-30 09:30", "2026-01-12 24:00", "2026-01-12 09:60"):
        line = f"- {time}  pull: x"
        assert read_log(log(line)) == (LogEntry(line, None, "pull", "x"),)


def test_a_message_keeps_its_colons():
    line = "- 2026-01-12 09:30  mergemr: waiting (16): CI PENDING: 4 of 5"
    assert read_log(log(line)) == (
        LogEntry(line, datetime(2026, 1, 12, 9, 30), "mergemr", "waiting (16): CI PENDING: 4 of 5"),)


def test_crlf_bom_and_odd_line_ends():
    assert read_log(bom_crlf(log(PULL, DRAFT))) == read_log(log(PULL, DRAFT))
    assert read_log("\ufeff## Log\n" + PULL) == read_log(log(PULL))
    (entry,) = read_log(log(PULL + "\u2028- 2026-01-12 10:00  x: y\r- z"))
    assert entry.message == "fetched harbor#6\u2028- 2026-01-12 10:00  x: y\r- z"


def test_every_written_checklist_reads():
    entries = [entry for path in sorted(WRITTEN.rglob("checklist.md"))
               for entry in read_log(path.read_bytes().decode("utf-8"))]
    assert len(entries) == 9
    assert all(entry.at and entry.step and entry.message for entry in entries)


def test_hostile_text_comes_back_unchanged():
    hostile = "<script>\x1b[31m\u202e\ud800</script>"
    entry, other = read_log(log(f"- 2026-01-12 09:30  {hostile}: {hostile}", hostile))
    assert (entry.step, entry.message, other.text) == (hostile, hostile, hostile)


def test_one_long_line_takes_linear_time():
    """No time limit is stated: two repeats that match the same character would need hours for these."""
    for tail in (" " * 1_000_000, " a" * 500_000, "a" * 1_000_000, "\t " * 500_000):
        line = "- 2026-01-12 09:30 " + tail
        assert read_log(log(line)) == (LogEntry(line, None, None, None),)


def test_an_entry_has_no_room_for_more():
    """A hostile log holds millions of entries, so each one is small."""
    assert not hasattr(read_log(log(PULL))[0], "__dict__")
