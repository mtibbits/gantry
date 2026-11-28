"""Effort and attention from devagent's actuals (#25): gantry/actuals.py's values from constructed
inputs. So far: an event's date, the effort window, an issue's last work and finish dates, and why
a page has no actuals to show."""

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import helpers_devagent as hd
import helpers_portfolio as hp
import sample_portfolio as sp
from gantry import actuals
from gantry.portfolio_json import EventRow, IssueActuals, map_document, read_portfolio
from gantry.roots import directory_roots

AS_OF = date(2026, 3, 15)
NO_ACTUALS = "no data: no actuals in the portfolio JSON"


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


# --- why there is no data (AC5) ---------------------------------------------------------------


def actuals_path(tmp_path) -> str:
    """An absolute path, as devagent starts each actuals_unavailable message with its home's actuals.json."""
    path = tmp_path / "da" / "actuals.json"
    assert path.is_absolute()
    return str(path)


def plain():
    """A document of two projects, one issue each, built without actuals."""
    return hp.document(hp.project("alpha", hp.node("A", issue="Issue-1")),
                       hp.project("beta", hp.node("B", issue="Issue-1")))


def reason(doc):
    return actuals.no_data_reason(map_document(doc).actuals)


def test_cause_of_each_form(tmp_path):
    path = actuals_path(tmp_path)
    assert actuals.cause_of(hp.ACTUALS_MISSING.format(path=path)) == "missing"
    unreadable = hp.ACTUALS_UNREADABLE.format(path=path, detail="Expecting value: line 1 column 1 (char 0)")
    assert actuals.cause_of(unreadable) == "unreadable"
    unusable = hp.ACTUALS_UNUSABLE.format(path=path, detail="actuals_version 2.0 is not major 1")
    assert actuals.cause_of(unusable) == "invalid"
    assert actuals.cause_of(hp.ACTUALS_STALE.format(path=path)) == "stale"
    # The days are devagent's own limit, whatever its number; the path may be a fixture's placeholder.
    assert actuals.cause_of(f"{path} was generated at 2026-01-01T00:00:00Z, more than 14 days before this document; "
                            "actuals are empty; run /devagent:actuals") == "stale"
    assert actuals.cause_of(
        "devagent-home/actuals.json does not exist; actuals are empty; run /devagent:actuals") == "missing"
    # A reworded message has no cause: a new wording, a changed ending, a number that is not digits.
    for message in (
        "reworded by a later release",
        "",
        f"{path} is absent; actuals are empty; run /devagent:actuals",
        f"{path} does not exist; actuals are empty",
        f"{path} cannot be read: PermissionError: Permission denied; actuals are empty",
        f"{path} is not a usable actuals document: not a JSON object; actuals are empty",
        f"{path} was generated at 2026-01-01T00:00:00Z, more than seven days before this document; "
        "actuals are empty; run /devagent:actuals",
        f"{path} was made at 2026-01-01T00:00:00Z, more than 7 days before this document; "
        "actuals are empty; run /devagent:actuals",
    ):
        assert actuals.cause_of(message) is None, message


def test_detail_cannot_pose(tmp_path):
    path = actuals_path(tmp_path)
    # A detail is devagent's free text. In a not-usable message it can end as the missing form does ...
    posing = hp.ACTUALS_UNUSABLE.format(path=path, detail="the file it names does not exist")
    assert posing.endswith(" does not exist; actuals are empty; run /devagent:actuals")
    assert actuals.cause_of(posing) == "invalid"
    # ... or hold the stale form's words and its whole ending.
    posing = hp.ACTUALS_UNUSABLE.format(
        path=path, detail="it was generated at 2026-01-01T00:00:00Z, more than 7 days before this document")
    assert posing.endswith(", more than 7 days before this document; actuals are empty; run /devagent:actuals")
    assert actuals.cause_of(posing) == "invalid"
    # In a could-not-be-read message it can hold the not-usable marker, with or without that form's ending.
    for detail in ("x is not a usable actuals document: y",
                   "x is not a usable actuals document: y; actuals are empty; run /devagent:actuals"):
        posing = hp.ACTUALS_UNREADABLE.format(path=path, detail=detail)
        assert " is not a usable actuals document: " in posing and posing.endswith("; actuals are empty")
        assert actuals.cause_of(posing) == "unreadable"


def test_entries_that_differ_are_unreadable(tmp_path):
    path = actuals_path(tmp_path)
    missing, stale = hp.ACTUALS_MISSING.format(path=path), hp.ACTUALS_STALE.format(path=path)
    wired = hp.with_actuals(plain(), {}, generated_at=None)
    # Two causes: devagent writes one message for every project, so entries that differ are not its own.
    doc = hp.unavailable(hp.unavailable(wired, missing, projects=["alpha"]), stale, projects=["beta"])
    assert [actuals.cause_of(e.message) for e in map_document(doc).actuals.report] == ["missing", "stale"]
    assert reason(doc) == "no data: actuals unreadable"
    # One entry with no cause beside one with a cause, and entries that all have none.
    doc = hp.unavailable(hp.unavailable(wired, missing, projects=["alpha"]), "reworded", projects=["beta"])
    assert reason(doc) == "no data: actuals unreadable"
    assert reason(hp.unavailable(wired, "reworded by a later release")) == "no data: actuals unreadable"
    # The same cause for every project is that cause.
    assert reason(hp.unavailable(wired, stale)) == "no data: actuals stale"


def test_report_wins_over_slots(tmp_path):
    path = actuals_path(tmp_path)
    filled = hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.slot()})
    assert reason(filled) is None
    # Entries beside a seen slot: the page has no data, and says devagent's cause.
    stale = hp.ACTUALS_STALE.format(path=path)
    for text, message in (
        ("no data: actuals missing", hp.ACTUALS_MISSING.format(path=path)),
        ("no data: actuals unreadable", hp.ACTUALS_UNREADABLE.format(path=path, detail="not valid JSON")),
        ("no data: actuals invalid", hp.ACTUALS_UNUSABLE.format(path=path, detail="inputs is not an object")),
        ("no data: actuals stale", stale),
    ):
        assert reason(hp.unavailable(filled, message)) == text
    # Stale with no seen slot is stale, not "no actuals"; so is an entry in a document built without actuals.
    assert reason(hp.unavailable(hp.with_actuals(plain(), {}, generated_at=None), stale)) == "no data: actuals stale"
    bare = hp.unavailable(plain(), stale)
    assert map_document(bare).actuals.wired is False and reason(bare) == "no data: actuals stale"


def test_not_wired_and_no_session():
    got = map_document(plain()).actuals
    assert got.wired is False and got.report == ()
    assert actuals.no_data_reason(got) == NO_ACTUALS
    # Wired, with every slot null; with a slot that has no session; with the empty form of a slot.
    assert reason(hp.with_actuals(plain(), {})) == NO_ACTUALS
    assert reason(hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.slot(sessions=())})) == NO_ACTUALS
    assert reason(hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.EMPTY_SLOT,
                                            ("beta", "Issue-1"): hp.EMPTY_SLOT})) == NO_ACTUALS
    # A session with no time, or with no tokens, is not seen either: unknown, never zero.
    assert reason(hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.slot(time=None)})) == NO_ACTUALS
    assert reason(hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.slot(tokens=None)})) == NO_ACTUALS
    assert actuals.seen(IssueActuals((), 610.0, 4980.5, 2029120.0, ())) is False
    assert actuals.seen(IssueActuals(("h1",), None, None, 2029120.0, ())) is False
    assert actuals.seen(IssueActuals(("h1",), 610.0, 4980.5, None, ())) is False


def test_read():
    doc = hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.slot()})
    got = map_document(doc).actuals
    assert got.wired is True and got.report == () and list(got.issues) == [("alpha", "Issue-1")]
    assert actuals.no_data_reason(got) is None
    # One seen slot is enough, beside one that is not; a zero is a value; unread events do not unsee a slot.
    assert reason(hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.EMPTY_SLOT,
                                            ("beta", "Issue-1"): hp.slot(time=(0, 0), tokens=0)})) is None
    assert reason(hp.with_actuals(plain(), {("beta", "Issue-1"): hp.slot(events=None)})) is None
    assert actuals.seen(IssueActuals(("h1",), 0, 0, 0, None)) is True
    assert actuals.seen(IssueActuals(("h1", "h2"), 610.0, 4980.5, 2029120.0, ())) is True


def test_causes_match_the_pinned_aggregator(tmp_path):
    """The pinned aggregator's own message for an absent, a non-JSON, a wrong-version and an 8-day-old
    actuals.json, one run each over a scratch home: every project's entry has its cause, never None,
    so a devagent rewording fails here instead of mislabelling a page."""
    checkout = hd.require_devagent()
    cwd = tmp_path / "tree"
    for name in ("alpha", "beta"):
        (cwd / name).mkdir(parents=True)
        (cwd / name / "WBS.md").write_bytes(b"- [ ] One {issue: Issue-1}\n")
    home = cwd / "da"
    (home / "home").mkdir(parents=True)
    (home / "config.toml").write_bytes(
        b'[project.alpha]\ndevdoc_dir = "alpha"\n\n[project.beta]\ndevdoc_dir = "beta"\n')
    now = datetime.now(timezone.utc).replace(microsecond=0)
    # A file devagent calls usable, but for the one field each case changes.
    usable = {"actuals_version": "1.0", "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "inputs": {"project": None}, "issues": [], "projects": [], "unassigned": []}
    old = (now - timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cases = (
        ("missing", "no data: actuals missing", None),
        ("unreadable", "no data: actuals unreadable", b"{not JSON"),
        ("invalid", "no data: actuals invalid", sp.dumps({**usable, "actuals_version": "2.0"})),
        ("stale", "no data: actuals stale", sp.dumps({**usable, "generated_at": old})),
    )
    file = home / "actuals.json"
    for cause, text, content in cases:
        if content is None:
            assert not file.exists()
        else:
            file.write_bytes(content)
        got = read_portfolio(directory_roots([cwd]), sp.run_aggregator(checkout, cwd, home)).actuals
        assert [e.project for e in got.report] == ["alpha", "beta"], cause
        assert [actuals.cause_of(e.message) for e in got.report] == [cause, cause]
        assert all(e.message.startswith(f"{sp.home_text(home)}/actuals.json ") for e in got.report), cause
        assert got.wired is True and dict(got.issues) == {} and actuals.no_data_reason(got) == text
