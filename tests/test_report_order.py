"""Report order (#115): every report in gantry/ sorts whole-file entries
first, then by line, then by its kind table's order."""

from gantry.model import ReportEntry, report_order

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
