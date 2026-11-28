"""Effort and attention from devagent's actuals (#25): gantry/actuals.py's values from constructed
inputs. So far: an event's date, the effort window and an issue's last work and finish dates."""

from datetime import date
from types import SimpleNamespace

from gantry import actuals
from gantry.portfolio_json import EventRow

AS_OF = date(2026, 3, 15)


def rows(*pairs):
    """EventRows of (at, event) pairs, as the reader keeps an issue's events."""
    return tuple(EventRow(at, event) for at, event in pairs)


# --- dates, the window and the finish date (AC1) ----------------------------------------------


def test_event_date_shapes():
    # The written date, whatever follows it: no zone is converted (02:00 at +05:30 is the day before in UTC).
    for at in ("2026-03-09", "2026-03-09T14:02", "2026-03-09T23:59:59Z", "2026-03-09T02:00:00+05:30",
               "2026-03-09 09:15"):
        assert actuals.event_date(at) == date(2026, 3, 9), at
    for at in ("2026-02-30", "", "2026-01-01x"):
        assert actuals.event_date(at) is None, at
    # Shapes date.fromisoformat or int() would take: an ISO week date, digits that are not ASCII, a line end.
    for at in ("2026-W11-1", "٢٠٢٦-٠٣-٠٩", "2026-03-09\n"):
        assert actuals.event_date(at) is None, at
    # A row with such an `at` is ignored, wherever it would fall.
    undated = rows(("2026-02-30", "step_done"), ("2026-01-01x", "closed"), ("", "mr_merged"))
    assert actuals.last_work_date(undated, AS_OF) is None
    assert actuals.finish_date(undated, AS_OF) is None


def test_window_edges():
    assert actuals.in_window(date(2026, 3, 15), AS_OF, 4) is True  # the as-of day
    assert actuals.in_window(date(2026, 2, 16), AS_OF, 4) is True  # 27 days before
    assert actuals.in_window(date(2026, 2, 15), AS_OF, 4) is False  # 28 days before
    assert actuals.in_window(date(2026, 3, 16), AS_OF, 4) is False  # the day after
    assert actuals.in_window(date(2026, 3, 9), AS_OF, 1) is True
    assert actuals.in_window(date(2026, 3, 8), AS_OF, 1) is False
    # No date is computed from the weeks, so a count no date could hold raises nothing.
    assert actuals.in_window(date(1, 1, 1), AS_OF, 10**9) is True
    assert actuals.in_window(date(2026, 3, 16), AS_OF, 10**9) is False
    # The weeks are the portfolio file's thresholds.effort_window_weeks, else its default.
    assert actuals.window_weeks(None) == 4
    assert actuals.window_weeks(SimpleNamespace(thresholds=SimpleNamespace(effort_window_weeks=None))) == 4
    assert actuals.window_weeks(SimpleNamespace(thresholds=SimpleNamespace(effort_window_weeks=6))) == 6


def test_opened_and_log_place_nothing():
    assert actuals.last_work_date(rows(("2026-03-01T10:00:00Z", "opened")), AS_OF) is None
    assert actuals.last_work_date(rows(("2026-03-01T10:00:00Z", "opened"), ("2026-03-10 08:00", "log")), AS_OF) is None
    # A log row later than the last work row does not move the date.
    events = rows(("2026-03-01T10:00:00Z", "opened"), ("2026-03-03 09:15", "step_done"), ("2026-03-10 08:00", "log"))
    assert actuals.last_work_date(events, AS_OF) == date(2026, 3, 3)
    assert actuals.last_work_date((), AS_OF) is None
    # The vocabulary is open: any other word places the issue, and the rows need not be in date order.
    events = rows(("2026-03-07", "a_word_of_a_later_release"), ("2026-03-05", "mr_merged"), ("2026-03-06", "closed"))
    assert actuals.last_work_date(events, AS_OF) == date(2026, 3, 7)


def test_rows_after_as_of_are_ignored():
    events = rows(("2026-03-10", "step_done"), ("2026-03-15T23:59:59Z", "mr_opened"),
                  ("2026-03-16T00:00:00Z", "step_done"), ("2026-03-16", "closed"), ("2026-03-20", "mr_merged"))
    assert actuals.last_work_date(events, AS_OF) == date(2026, 3, 15)  # the as-of day itself counts
    assert actuals.finish_date(events, AS_OF) is None
    assert actuals.last_work_date(rows(("2026-03-16", "step_done")), AS_OF) is None
    assert actuals.finish_date(rows(("2026-03-15", "closed"), ("2026-03-16", "closed")), AS_OF) == date(2026, 3, 15)
    assert actuals.finish_date(rows(("2026-03-15", "mr_merged"), ("2026-03-16", "mr_merged")), AS_OF) == date(
        2026, 3, 15)


def test_finish_date_rules():
    # `closed` wins over a later `mr_merged`.
    assert actuals.finish_date(rows(("2026-03-05", "closed"), ("2026-03-08", "mr_merged")), AS_OF) == date(2026, 3, 5)
    # Only `mr_merged`: the latest one.
    assert actuals.finish_date(rows(("2026-03-08", "mr_merged")), AS_OF) == date(2026, 3, 8)
    assert actuals.finish_date(rows(("2026-03-08", "mr_merged"), ("2026-03-02", "mr_merged")), AS_OF) == date(
        2026, 3, 8)
    # Reopened and closed again: the last close on or before the as-of date.
    again = rows(("2026-03-02", "closed"), ("2026-03-04", "reopened"), ("2026-03-09", "closed"),
                 ("2026-03-12", "reopened"), ("2026-03-20", "closed"))
    assert actuals.finish_date(again, AS_OF) == date(2026, 3, 9)
    # A close after the as-of date falls back to an earlier `mr_merged`.
    assert actuals.finish_date(rows(("2026-03-10", "mr_merged"), ("2026-03-16", "closed")), AS_OF) == date(2026, 3, 10)
    # Neither row: no finish date.
    assert actuals.finish_date(rows(("2026-03-01", "opened"), ("2026-03-03", "step_done")), AS_OF) is None
    assert actuals.finish_date((), AS_OF) is None
