"""Report order (#115): every report in gantry/ sorts whole-file entries
first, then by line, then by its kind table's order."""

from collections import namedtuple

import pytest

from gantry import fires_list, model, portfolio_file, requirements, trace
from gantry.model import ReportEntry, report_key, report_order

Entry = namedtuple("Entry", "line kind")

# A literal order, written out: whole-file entries (line None) first, then by
# line, then by the kind's place in model.REPORT_KINDS.
EXPECTED = [
    (None, "no_issue"),
    (None, "unresolved_ref"),
    (None, "foreign_unresolved"),
    (None, "waits_on_cycle"),
    (None, "site_unreadable"),
    (None, "estimates_unreadable"),
    (None, "estimates_row_unmatched"),
    (None, "unestimated"),
    (None, "models_from_estimates_file"),
    (1, "key_collision"),
    (1, "foreign_site_absent"),
    (1, "cycle"),
    (1, "no_nodes"),
    (1, "estimates_ignored"),
    (1, "estimates_column_missing"),
    (1, "est_unparseable"),
    (1, "no_model_tiers"),
    (1, "wbs_newer"),
    (2, "duplicate_issue"),
    (2, "malformed_ref"),
    (2, "bad_priority"),
    (2, "skipped_line"),
    (2, "no_estimates_file"),
    (2, "estimates_no_table"),
    (2, "estimates_row_duplicate"),
    (2, "no_priority"),
    (2, "bad_h"),
]


def test_report_order_literal_order():
    entries = [ReportEntry("s", line, kind, "") for line, kind in reversed(EXPECTED)]
    assert [(e.line, e.kind) for e in sorted(entries, key=report_order)] == EXPECTED


def test_report_key_whole_file_then_line_then_kind():
    # The line-0 entry tells "whole-file first" apart from treating None as line 0.
    entries = [Entry(0, "a"), Entry(None, "b"), Entry(2, "a"), Entry(1, "b"), Entry(1, "a"), Entry(None, "a")]
    assert [tuple(e) for e in sorted(entries, key=report_key(("a", "b")))] == [
        (None, "a"), (None, "b"), (0, "a"), (1, "a"), (1, "b"), (2, "a")]


def test_report_key_mixed_lines_never_raise():
    # A key of (line, kind) would compare None with an int and raise TypeError.
    entries = [Entry(3, "a"), Entry(None, "a"), Entry(1, "a")]
    assert [e.line for e in sorted(entries, key=report_key(("a",)))] == [None, 1, 3]


def test_report_key_unknown_kind_is_value_error():
    with pytest.raises(ValueError):
        sorted([Entry(1, "a"), Entry(1, "zz")], key=report_key(("a",)))


@pytest.mark.parametrize("kinds", [model.REPORT_KINDS, requirements.REPORT_KINDS,
                                   portfolio_file.PORTFOLIO_REPORT_KINDS, trace.TRACE_REPORT_KINDS,
                                   fires_list.REPORT_KINDS])
def test_kind_tables_have_no_duplicates(kinds):
    assert len(set(kinds)) == len(kinds)
