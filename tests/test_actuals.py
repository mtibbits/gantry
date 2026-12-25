"""Effort and attention from devagent's actuals (#25): gantry/actuals.py's values from constructed
inputs. In order: an event's date, the effort window, an issue's last work and finish dates, why a
page has no actuals to show, the effort summary of a build (each built site's state, sums and
shares over the effort window), and each built site's attention per finished issue (six monthly
rows and the two counts beside them). Then the written strategic page: its data block and the
figures it shows of them, page safety and sample mode, and the demo."""

import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from commit_check import path_form_hits
import helpers_devagent as hd
import helpers_portfolio as hp
import sample_portfolio as sp
from gantry import actuals
from gantry.build import build_all, write_all
from gantry.config import load_config
from gantry.portfolio_json import EventRow, IssueActuals, map_document, read_portfolio
from gantry.roots import directory_roots
from gantry.views.strategic import coverage_line
from helpers_config import copy_samples, demo_build, lands, write_site_tree, written_bytes
from helpers_strategic import effort_line, page_data
from page_safety import HOSTILE, assert_no_external_resources, assert_page_safe
from sample_roles import BUSY, OWN_UNIT, SMALL, UNESTIMATED
from test_strategic_page import figures as page_figures
from test_strategic_page import panel_of
from test_strategic_page import panels as strategic_panels
from test_worksite_page import by_id, find, text_of, tree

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


def test_closed_date_rules():
    # The latest `closed` row on or before the as-of date; `mr_merged` never stands in for one.
    events = rows(("2026-03-10", "closed"), ("2026-03-12", "closed"), ("2026-03-20", "closed"),
                  ("2026-03-14", "mr_merged"))
    assert actuals.closed_date(events, AS_OF) == date(2026, 3, 12)
    assert actuals.closed_date(rows(("2026-03-14", "mr_merged")), AS_OF) is None
    assert actuals.closed_date((), AS_OF) is None
    # Each row keeps its own offset's date: no zone is converted.
    assert actuals.closed_date(rows(("2026-03-15T23:30:00-05:00", "closed")), AS_OF) == date(2026, 3, 15)
    assert actuals.closed_date(rows(("2026-03-16T01:00:00+05:30", "closed")), AS_OF) is None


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


def test_report_cause_is_no_data_reasons_cause(tmp_path):
    path = actuals_path(tmp_path)
    wired = hp.with_actuals(plain(), {}, generated_at=None)
    for cause, message in (
        ("missing", hp.ACTUALS_MISSING.format(path=path)),
        ("unreadable", hp.ACTUALS_UNREADABLE.format(path=path, detail="Expecting value: line 1 column 1 (char 0)")),
        ("invalid", hp.ACTUALS_UNUSABLE.format(path=path, detail="actuals_version 2.0 is not major 1")),
        ("stale", hp.ACTUALS_STALE.format(path=path)),
    ):
        read = map_document(hp.unavailable(wired, message)).actuals
        assert actuals.report_cause(read) == cause
        assert actuals.no_data_reason(read) == actuals.NO_DATA_CAUSE.format(cause=actuals.report_cause(read))
    # Two entries that differ, and a message with none of devagent's forms, are unreadable.
    two = hp.unavailable(hp.unavailable(wired, hp.ACTUALS_MISSING.format(path=path), projects=["alpha"]),
                         hp.ACTUALS_STALE.format(path=path), projects=["beta"])
    assert actuals.report_cause(map_document(two).actuals) == "unreadable"
    assert actuals.report_cause(map_document(hp.unavailable(wired, "reworded")).actuals) == "unreadable"
    # No report: no cause, whatever the slots hold.
    assert actuals.report_cause(map_document(wired).actuals) is None
    assert actuals.report_cause(map_document(plain()).actuals) is None


def wired_at(version, *entries):
    """plain(), wired with no usable file, at `version`, with each (projects, message, cause) as entries."""
    doc = hp.with_actuals(plain(), {}, generated_at=None)
    for projects, message, cause in entries:
        doc = hp.unavailable(doc, message, projects=projects, cause=cause)
    return hp.with_version(doc, version)


# From 1.6 the cause is the entry's `cause`; each message here reads another cause (Issue-118).
@pytest.mark.parametrize("devagent_cause, message, gantry_cause",
                         [("missing", hp.LEAD_STALE, "missing"), ("unreadable", hp.LEAD_STALE, "unreadable"),
                          ("unusable", hp.LEAD_STALE, "invalid"), ("stale", hp.LEAD_MISSING, "stale")])
def test_cause_field_wins_over_message(devagent_cause, message, gantry_cause):
    read = map_document(wired_at("1.6", (None, message, devagent_cause))).actuals
    assert actuals.report_cause(read) == gantry_cause
    assert actuals.no_data_reason(read) == actuals.NO_DATA_CAUSE.format(cause=gantry_cause)


# A cause Gantry does not know is unreadable, never read from the message; so are two causes.
@pytest.mark.parametrize("causes", [("frobbed",), ("",), ("Missing",), ("stale", "frobbed"), ("stale", "missing")],
                         ids=["unknown", "empty", "case", "stale-beside-unknown", "stale-beside-missing"])
def test_unknown_cause_is_unreadable(causes):
    # Every entry carries the same missing message: read from the message alone, the cause is `missing`.
    doc = wired_at("1.6", *(([name], hp.LEAD_MISSING, cause) for name, cause in zip(("alpha", "beta"), causes)))
    assert reason(doc) == "no data: actuals unreadable"


def test_cause_below_1_6_is_the_message(tmp_path):
    # At 1.5 the field is unknown: the message's form is the cause.
    doc = wired_at("1.5", (None, hp.ACTUALS_MISSING.format(path=actuals_path(tmp_path)), "stale"))
    assert reason(doc) == "no data: actuals missing"


def test_1_6_entry_without_cause_reads_the_message():
    # devagent's schema makes `cause` optional; with none, the 1.6 message's form is read.
    message = hp.ACTUALS_UNUSABLE.format(path=hp.ACTUALS_LEAD, detail="actuals_version 2.0 is not major 1")
    assert reason(wired_at("1.6", (None, message, None))) == "no data: actuals invalid"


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
    assert actuals.seen(IssueActuals((), 610.0, 4980.5, 2029120.0, (), **hp.NO_SPLIT)) is False
    assert actuals.seen(IssueActuals(("h1",), None, None, 2029120.0, (), **hp.NO_SPLIT)) is False
    assert actuals.seen(IssueActuals(("h1",), 610.0, 4980.5, None, (), **hp.NO_SPLIT)) is False


@pytest.mark.verifies("gantry:EI-5")
def test_read():
    doc = hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.slot()})
    got = map_document(doc).actuals
    assert got.wired is True and got.report == () and list(got.issues) == [("alpha", "Issue-1")]
    assert actuals.no_data_reason(got) is None
    # One seen slot is enough, beside one that is not; a zero is a value; unread events do not unsee a slot.
    assert reason(hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.EMPTY_SLOT,
                                            ("beta", "Issue-1"): hp.slot(time=(0, 0), tokens=0)})) is None
    assert reason(hp.with_actuals(plain(), {("beta", "Issue-1"): hp.slot(events=None)})) is None
    assert actuals.seen(IssueActuals(("h1",), 0, 0, 0, None, **hp.NO_SPLIT)) is True
    assert actuals.seen(IssueActuals(("h1", "h2"), 610.0, 4980.5, 2029120.0, (), **hp.NO_SPLIT)) is True


@pytest.mark.verifies("gantry:EI-5")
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


# --- the effort summary (AC1, AC2, AC3) -------------------------------------------------------
# Every fixture is read as of 2026-01-20 over 4 weeks: the window is 2025-12-24 to 2026-01-20.

DAY = date(2026, 1, 20)
INSIDE, FIRST_DAY, DAY_BEFORE = "2026-01-10T09:00:00Z", "2025-12-24 08:00", "2025-12-23T23:59:59Z"
NO_TIME = "no data: no operator time recorded in the last 4 weeks"
NO_TOKENS = "no data: no tokens recorded in the last 4 weeks"


def event(at, word="step_done"):
    """One event row as hp.slot takes it: a work row unless `word` says otherwise."""
    return (at, word, "Issue-1/checklist.md:31")


WORK = (event(INSIDE),)


def session(host):
    """One session on `host`, as hp.slot takes its sessions."""
    return ((host, "-work-site", "0b7c2f1e-5d1a-4c55-9a43-3f1d2e8b9c10"),)


def seen_slot(operator_s, tokens, events=WORK, host="h1"):
    """A seen issue's slot: one session on `host`, `operator_s` of operator time beside twice that
    of agent time, `tokens`, and one work row inside the window unless `events` says otherwise."""
    return hp.slot(sessions=session(host), time=(operator_s, 2 * operator_s), tokens=tokens, events=events)


def unseen_slot(events=WORK):
    """An object with no session: devagent made it from the issue's records, and no transcript on
    this build machine was charged to it."""
    return hp.slot(sessions=(), time=None, tokens=None, events=events)


def wbs(*issues, row=None):
    """A site of open leaves, one per id of `issues` in line order (an id may repeat), top-level or
    all under one row holding the id `row`: its WBS.md text and devagent's reading of it."""
    lines = [f"- [ ] Task {n} {{issue: {issue}}}\n" for n, issue in enumerate(issues, start=1)]
    nodes = [hp.node(f"Task {n}", issue=issue) for n, issue in enumerate(issues, start=1)]
    if row is not None:
        lines = [f"- [ ] Row {{issue: {row}}}\n", *(f"  {line}" for line in lines)]
        nodes = [hp.node("Row", *nodes, issue=row)]
    return hp.source("".join(lines).encode("utf-8"), *nodes)


ONE, TWO = wbs("Issue-1"), wbs("Issue-1", "Issue-2")
BETA = {("beta", "Issue-1"): seen_slot(3600, 600)}  # a complete site: 1 h and 600 tokens
COMPLETE = {
    ("alpha", "Issue-1"): seen_slot(3600, 100),
    ("alpha", "Issue-2"): seen_slot(1800, 300, events=(event(FIRST_DAY, "mr_merged"),), host="h2"),
    # Last worked the day before the window: its 3 h and 2000 tokens are in no sum. Issue-4 has no object.
    ("alpha", "Issue-3"): seen_slot(10800, 2000, events=(event(DAY_BEFORE),)),
    ("beta", "Issue-1"): seen_slot(5400, 600),
    # Seen time with no placing row: `opened` and `log` say nothing of when the issue was worked.
    ("gamma", "Issue-1"): seen_slot(7200, 5000, events=(event(INSIDE, "opened"), event(INSIDE, "log"))),
}
# The strays: an hour and 1000 tokens each, worked inside the window, on an id only a row holds, on an
# id no node holds, and on a leaf of a site that is not built (the tests using them fail its render).
STRAYS = {
    ("alpha", "Issue-9"): seen_slot(3600, 1000, host="H3"),
    ("alpha", "Issue-77"): seen_slot(3600, 1000, host="h10"),
    ("delta", "Issue-1"): seen_slot(3600, 1000, host="local"),
}
# {name: (sites, slots)}
FIXTURES = {
    "complete": ({"alpha": wbs("Issue-1", "Issue-2", "Issue-3", "Issue-4"), "beta": ONE, "gamma": ONE}, COMPLETE),
    "partial": ({"alpha": TWO, "beta": ONE},
                {("alpha", "Issue-1"): seen_slot(3600, 200), ("alpha", "Issue-2"): unseen_slot(), **BETA}),
    "no_sessions": ({"alpha": TWO, "beta": ONE},
                    {("alpha", "Issue-1"): unseen_slot(), ("alpha", "Issue-2"): unseen_slot(), **BETA}),
    "no_objects": ({"alpha": TWO, "beta": ONE}, BETA),
    # Every object of alpha with `milestones: null`, one of them seen.
    "no_events": ({"alpha": TWO, "beta": ONE},
                  {("alpha", "Issue-1"): seen_slot(7200, 900, events=None), ("alpha", "Issue-2"): hp.EMPTY_SLOT,
                   **BETA}),
    "zero_time": ({"alpha": ONE, "beta": ONE},
                  {("alpha", "Issue-1"): seen_slot(0, 400), ("beta", "Issue-1"): seen_slot(0, 600)}),
    "zero_tokens": ({"alpha": ONE, "beta": ONE},
                    {("alpha", "Issue-1"): seen_slot(1800, 0), ("beta", "Issue-1"): seen_slot(5400, 0)}),
    "strays": ({"alpha": wbs("Issue-1", "Issue-2", "Issue-3", "Issue-4", row="Issue-9"), "beta": ONE, "gamma": ONE,
                "delta": ONE}, {**COMPLETE, **STRAYS}),
    "whole": ({"alpha": TWO}, {("alpha", "Issue-1"): seen_slot(3600, 400), ("alpha", "Issue-2"): seen_slot(1800, 600)}),
}


def with_slots(doc, slots):
    """hp.with_actuals(doc, slots), each project first given devagent's `issues` list: an entry per
    issue of its nodes, then one per id `slots` names that no node holds (an issue with records and
    no WBS line)."""
    for project in doc["projects"]:
        held = [node["issue"] for node in project["nodes"] if node["issue"] is not None]
        named = [issue for name, issue in slots if name == project["project"]]
        project["issues"] = [{"issue": issue} for issue in dict.fromkeys(held + named)]
    return hp.with_actuals(doc, slots)


def built(folder, sites, slots, edit=None, **raw):
    """The build of a write_site_tree installation of `sites` in the new `folder`, its document
    given `slots` (None: left as written, without actuals) and then `edit`'s change. `raw` is
    write_site_tree's: config keys as raw TOML literals."""
    path = write_site_tree(folder, sites, **raw)

    def add_actuals(doc):
        doc = with_slots(doc, slots)
        return doc if edit is None else edit(doc)

    if slots is not None:
        hp.rewrite_document(folder, add_actuals)
    return build_all(load_config(path))


def summarize(folder, sites, slots, weeks=4, edit=None):
    """effort_summary, as of DAY over `weeks`, of built(folder, sites, slots, edit)."""
    return actuals.effort_summary(built(folder, sites, slots, edit), DAY, weeks)


def summary_of(tmp_path, name, weeks=4):
    """summarize over the fixture `name`, in the new folder of that name under `tmp_path`."""
    return summarize(tmp_path / name, *FIXTURES[name], weeks=weeks)


def not_rendered(monkeypatch, *names):
    """Fail the render of the sites `names` in the builds that follow: each is read, leaves and
    all, and is not built."""
    from gantry.views import worksite

    render_model = worksite.render_model

    def failing(m, **kw):
        if m["site"] in names:
            raise ValueError("forced")
        return render_model(m, **kw)

    monkeypatch.setattr(worksite, "render_model", failing)


def per_site(summary, field):
    """`field` of each built site's SiteEffort, in config order."""
    return [getattr(site, field) for site in summary.sites.values()]


def figures(site):
    """(issue, seen, operator hours, agent hours, tokens) of each window issue of a SiteEffort."""
    return [(i.issue, i.seen, i.operator_hours, i.agent_hours, i.tokens) for i in site.issues]


def shown(summary):
    return (summary.effort_shown, summary.effort_reason, summary.token_shown, summary.token_reason)


@pytest.mark.verifies("gantry:FR-13")
def test_sums_and_shares(tmp_path):
    got = summary_of(tmp_path, "complete")
    assert list(got.sites) == ["alpha", "beta", "gamma"]
    assert per_site(got, "state") == ["complete", "complete", "no_work"]
    # alpha: 1 h and 0.5 h on its two window issues. gamma's 2 h has no placing row, so it is in no share.
    assert per_site(got, "operator_hours") == pytest.approx([1.5, 1.5, 0])
    assert per_site(got, "effort_share") == pytest.approx([50, 50, 0])
    assert per_site(got, "tokens") == [400, 600, 0]
    assert per_site(got, "token_share") == pytest.approx([40, 60, 0])
    assert per_site(got, "unseen") == [0, 0, 0]
    alpha, beta, gamma = got.sites.values()
    # The window issues in line order, each with its first leaf's key; the window's first day is in it.
    assert figures(alpha) == [("Issue-1", True, 1.0, 2.0, 100), ("Issue-2", True, 0.5, 1.0, 300)]
    assert [i.key for i in alpha.issues] == ["Issue-1", "Issue-2"]
    assert figures(beta) == [("Issue-1", True, 1.5, 3.0, 600)] and gamma.issues == ()
    assert shown(got) == (True, None, True, None)
    assert got.complete is True and got.incomplete_sites == 0
    assert got.no_data is None and got.window_weeks == 4
    # The window is the caller's: over 5 weeks alpha's third issue, 3 h and 2000 tokens, is in it.
    wider = summary_of(tmp_path / "wider", "complete", weeks=5)
    assert wider.window_weeks == 5 and [i.issue for i in wider.sites["alpha"].issues] == [
        "Issue-1", "Issue-2", "Issue-3"]
    assert per_site(wider, "operator_hours") == pytest.approx([4.5, 1.5, 0])
    assert per_site(wider, "effort_share") == pytest.approx([75, 25, 0])
    assert per_site(wider, "tokens") == [2400, 600, 0]
    assert per_site(wider, "token_share") == pytest.approx([80, 20, 0])


def test_strays_are_in_no_total(tmp_path, monkeypatch):
    base = summary_of(tmp_path, "complete")
    not_rendered(monkeypatch, "delta")
    got = summary_of(tmp_path, "strays")
    # The strays were read (their hosts are covered) and delta is not built: nothing of them is in a sum.
    assert {"H3", "h10", "local"} <= set(got.coverage.hosts)
    assert list(got.sites) == ["alpha", "beta", "gamma"]
    assert per_site(got, "operator_hours") == pytest.approx([1.5, 1.5, 0])
    assert per_site(got, "tokens") == [400, 600, 0]
    assert per_site(got, "effort_share") == pytest.approx([50, 50, 0])
    assert per_site(got, "token_share") == pytest.approx([40, 60, 0])
    assert got.sites == base.sites and got.complete is True


def test_issue_on_two_leaves_counts_once(tmp_path):
    sites = {"alpha": wbs("Issue-1", "Issue-1", "Issue-2"), "beta": ONE}
    got = summarize(tmp_path, sites, {("alpha", "Issue-1"): seen_slot(3600, 400), **BETA})
    alpha = got.sites["alpha"]
    assert figures(alpha) == [("Issue-1", True, 1.0, 2.0, 400)] and alpha.issues[0].key == "Issue-1"
    assert (alpha.state, alpha.operator_hours, alpha.tokens) == ("complete", 1.0, 400)
    assert per_site(got, "effort_share") == pytest.approx([50, 50])
    assert per_site(got, "token_share") == pytest.approx([40, 60])


@pytest.mark.verifies("gantry:SR-6")
def test_no_sessions_site(tmp_path):
    got = summary_of(tmp_path, "no_sessions")
    alpha, beta = got.sites.values()
    assert (alpha.state, alpha.unseen) == ("no_sessions", 2)
    # Unknown, never zero: no share and no sum, and each issue is listed without figures.
    assert (alpha.effort_share, alpha.token_share, alpha.operator_hours, alpha.tokens) == (None, None, None, None)
    assert figures(alpha) == [("Issue-1", False, None, None, None), ("Issue-2", False, None, None, None)]
    assert (beta.state, beta.unseen) == ("complete", 0)
    assert (beta.effort_share, beta.token_share) == pytest.approx((100, 100))
    assert shown(got) == (True, None, True, None)
    assert got.complete is False and got.incomplete_sites == 1


def test_partial_site(tmp_path):
    got = summary_of(tmp_path, "partial")
    alpha, beta = got.sites.values()
    assert (alpha.state, alpha.unseen) == ("partial", 1)
    assert figures(alpha) == [("Issue-1", True, 1.0, 2.0, 200), ("Issue-2", False, None, None, None)]
    # Its shares are over its seen time only: 1 h of 2 h, 200 of 800 tokens.
    assert (alpha.operator_hours, alpha.tokens) == (1.0, 200)
    assert per_site(got, "effort_share") == pytest.approx([50, 50])
    assert per_site(got, "token_share") == pytest.approx([25, 75])
    assert beta.state == "complete"
    assert got.complete is False and got.incomplete_sites == 1


def test_site_without_objects(tmp_path):
    got = summary_of(tmp_path, "no_objects")
    alpha, beta = got.sites.values()
    assert (alpha.state, alpha.unseen, alpha.issues) == ("no_actuals", 0, ())
    assert (alpha.effort_share, alpha.token_share, alpha.operator_hours, alpha.tokens) == (None, None, None, None)
    assert (beta.state, beta.effort_share, beta.token_share) == ("complete", pytest.approx(100), pytest.approx(100))
    assert got.complete is False and got.incomplete_sites == 1


def test_site_without_event_history(tmp_path):
    got = summary_of(tmp_path, "no_events")
    alpha, beta = got.sites.values()
    # D14: alpha's first issue is seen (2 h, 900 tokens), and its events were not read.
    assert (alpha.state, alpha.unseen, alpha.issues) == ("no_events", 0, ())
    assert (alpha.effort_share, alpha.token_share, alpha.operator_hours, alpha.tokens) == (None, None, None, None)
    # Its time is in no total: beta's 1 h and 600 tokens are the whole of each.
    assert (beta.state, beta.operator_hours, beta.tokens) == ("complete", 1.0, 600)
    assert (beta.effort_share, beta.token_share) == pytest.approx((100, 100))
    assert got.complete is False and got.incomplete_sites == 1
    # One object with `milestones: null` among dated ones gives the same.
    slots = {**FIXTURES["no_events"][1], ("alpha", "Issue-1"): seen_slot(7200, 900)}
    mixed = summarize(tmp_path / "mixed", FIXTURES["no_events"][0], slots)
    assert mixed.sites == got.sites
    assert mixed.complete is False and mixed.incomplete_sites == 1


def test_every_state_is_reached(tmp_path):
    reached = set()
    for name in FIXTURES:
        reached.update(per_site(summary_of(tmp_path, name), "state"))
    assert reached == {"no_actuals", "no_events", "no_sessions", "partial", "no_work", "complete"}
    assert reached == set(actuals.STATES)


def test_zero_operator_time(tmp_path):
    got = summary_of(tmp_path, "zero_time")
    # Seen, with no operator time: a zero is a value, and no share can be taken of a total of 0.
    assert per_site(got, "state") == ["complete", "complete"]
    assert per_site(got, "operator_hours") == [0, 0]
    assert (got.effort_shown, got.effort_reason) == (False, NO_TIME)
    assert per_site(got, "effort_share") == [None, None]
    # The token share is still shown.
    assert (got.token_shown, got.token_reason) == (True, None)
    assert per_site(got, "token_share") == pytest.approx([40, 60])
    assert got.complete is False and got.incomplete_sites == 0
    # The texts name the window: over 1 week no issue was worked, so neither total has anything.
    week = summary_of(tmp_path / "week", "zero_time", weeks=1)
    assert per_site(week, "state") == ["no_work", "no_work"]
    assert shown(week) == (False, "no data: no operator time recorded in the last 1 weeks",
                           False, "no data: no tokens recorded in the last 1 weeks")
    assert per_site(week, "effort_share") == per_site(week, "token_share") == [None, None]


def test_zero_tokens(tmp_path):
    got = summary_of(tmp_path, "zero_tokens")
    assert per_site(got, "tokens") == [0, 0]
    assert (got.token_shown, got.token_reason) == (False, NO_TOKENS)
    assert per_site(got, "token_share") == [None, None]
    # The effort share is still shown: 0.5 h and 1.5 h.
    assert (got.effort_shown, got.effort_reason) == (True, None)
    assert per_site(got, "effort_share") == pytest.approx([25, 75])
    assert got.complete is True and got.incomplete_sites == 0


def test_whole_and_none(tmp_path, monkeypatch):
    got = summary_of(tmp_path, "whole")
    (alpha,) = got.sites.values()
    assert (alpha.state, alpha.operator_hours, alpha.tokens) == ("complete", 1.5, 1000)
    assert (alpha.effort_share, alpha.token_share) == pytest.approx((100, 100))
    assert got.complete is True
    # No built site: the document's slots are seen, and no total has anything in it.
    not_rendered(monkeypatch, "alpha")
    none = summary_of(tmp_path / "none", "whole")
    assert none.sites == {} and none.no_data is None
    assert shown(none) == (False, NO_TIME, False, NO_TOKENS)
    assert none.complete is False and none.incomplete_sites == 0


def test_coverage_hosts(tmp_path, monkeypatch):
    base = summary_of(tmp_path, "complete")
    assert base.coverage.hosts == ("h1", "h2")
    assert base.coverage.generated_at == datetime(2026, 1, 12, 9, 0, tzinfo=timezone.utc)
    # Sorted by code point, each host once, with the hosts seen only on a stray.
    not_rendered(monkeypatch, "delta")
    assert summary_of(tmp_path, "strays").coverage.hosts == ("H3", "h1", "h10", "h2", "local")


def test_seen_needs_time_and_tokens(tmp_path):
    sites = {"alpha": wbs("Issue-1", "Issue-2", "Issue-3"), "beta": ONE}
    slots = {
        ("alpha", "Issue-1"): seen_slot(3600, 400),
        # A session with `time` null, and one with `tokens` null: neither is seen (D2).
        ("alpha", "Issue-2"): hp.slot(sessions=session("h7"), time=None, tokens=900, events=WORK),
        ("alpha", "Issue-3"): hp.slot(sessions=session("h8"), time=(7200, 7200), tokens=None, events=WORK),
        **BETA,
    }
    got = summarize(tmp_path, sites, slots)
    alpha = got.sites["alpha"]
    assert (alpha.state, alpha.unseen) == ("partial", 2)
    # Neither the 900 tokens nor the 2 h is in a sum, or shown as the issue's.
    assert (alpha.operator_hours, alpha.tokens) == (1.0, 400)
    assert figures(alpha) == [("Issue-1", True, 1.0, 2.0, 400), ("Issue-2", False, None, None, None),
                              ("Issue-3", False, None, None, None)]
    assert per_site(got, "effort_share") == pytest.approx([50, 50])
    assert per_site(got, "token_share") == pytest.approx([40, 60])
    # A session is covered whether or not its slot is seen.
    assert got.coverage.hosts == ("h1", "h7", "h8")


def test_no_data_shows_no_share(tmp_path):
    # A document written without actuals: the page-level reason is each share's reason.
    got = summarize(tmp_path / "plain", {"alpha": TWO}, None)
    assert got.no_data == NO_ACTUALS and shown(got) == (False, NO_ACTUALS, False, NO_ACTUALS)
    assert per_site(got, "state") == ["no_actuals"]
    assert per_site(got, "effort_share") == per_site(got, "token_share") == [None]
    assert got.complete is False and got.coverage == actuals.Coverage((), None)
    # devagent reported its file unavailable beside seen slots: its reason wins, and no share is shown.
    stale = hp.ACTUALS_STALE.format(path="devagent-home/actuals.json")
    got = summarize(tmp_path / "stale", *FIXTURES["whole"], edit=lambda doc: hp.unavailable(doc, stale))
    assert got.no_data == "no data: actuals stale"
    assert shown(got) == (False, "no data: actuals stale", False, "no data: actuals stale")
    assert per_site(got, "effort_share") == per_site(got, "token_share") == [None]
    assert got.complete is False


# --- attention per finished issue (AC4) -------------------------------------------------------
# Every fixture is read as of 2026-01-20 unless a test says otherwise: the six months are 2025-08
# to 2026-01.

IN_DECEMBER = event("2025-12-09T10:00:00Z", "closed")
# The rows of empty months, as month_rows gives them: August to November, and all six.
EMPTY_TO_NOVEMBER = [("2025-08", None, 0), ("2025-09", None, 0), ("2025-10", None, 0), ("2025-11", None, 0)]
ALL_EMPTY = [*EMPTY_TO_NOVEMBER, ("2025-12", None, 0), ("2026-01", None, 0)]


def leaves(*pairs, row=None):
    """A site of leaves, one per (glyph, issue) of `pairs` in line order (an id may repeat; None
    is a leaf with no id), top-level or all under one row of the (glyph, issue) `row`: its WBS.md
    text and devagent's reading of it."""

    def line(glyph, issue, text):
        return f"- [{glyph}] {text}" + ("" if issue is None else f" {{issue: {issue}}}") + "\n"

    def node(glyph, issue, text, *children):
        return hp.node(text, *children, glyph=glyph, **({} if issue is None else {"issue": issue}))

    lines = [line(glyph, issue, f"Task {n}") for n, (glyph, issue) in enumerate(pairs, start=1)]
    nodes = [node(glyph, issue, f"Task {n}") for n, (glyph, issue) in enumerate(pairs, start=1)]
    if row is not None:
        lines = [line(*row, "Row"), *(f"  {text}" for text in lines)]
        nodes = [node(*row, "Row", *nodes)]
    return hp.source("".join(lines).encode("utf-8"), *nodes)


def done(*issues):
    """A site of done leaves (`[x]`), one per id of `issues` in line order."""
    return leaves(*(("x", issue) for issue in issues))


def spent(operator_s, *events):
    """A seen issue's slot: `operator_s` of operator time (beside twice that of agent time) and
    the event rows `events`."""
    return seen_slot(operator_s, 100, events=events)


def attention(folder, sites, slots, as_of=DAY):
    """attention_per_finished_issue, as of `as_of`, of built(folder, sites, slots)."""
    return actuals.attention_per_finished_issue(built(folder, sites, slots), as_of)


def month_rows(site):
    """(`yyyy-mm`, hours, count) of each month row of a SiteAttention, in its order."""
    return [(f"{row.year}-{row.month:02d}", row.hours, row.count) for row in site.months]


def counts(site):
    return (site.finished_unseen, site.finished_undated)


@pytest.mark.verifies("gantry:FR-16")
def test_month_value(tmp_path):
    sites = {"alpha": done("Issue-1", "Issue-2", "Issue-3"), "beta": done("Issue-1", "Issue-2", "Issue-3")}
    slots = {
        # 1 h and 2 h, closed on the first and the last day of December.
        ("alpha", "Issue-1"): spent(3600, event("2025-12-01T00:00:00Z", "closed")),
        ("alpha", "Issue-2"): spent(7200, event("2025-12-31 23:59", "closed")),
        # Half an hour, closed the day before December: November's, alone.
        ("alpha", "Issue-3"): spent(1800, event("2025-11-30T23:59:59Z", "closed")),
        # The same ids on another site are that site's issues: 1 h, 1 h and 2 h closed in January.
        ("beta", "Issue-1"): spent(3600, event("2026-01-02", "closed")),
        ("beta", "Issue-2"): spent(3600, event("2026-01-05", "closed")),
        ("beta", "Issue-3"): spent(7200, event("2026-01-20", "closed")),
    }
    got = attention(tmp_path, sites, slots)
    assert list(got) == ["alpha", "beta"]
    alpha, beta = got.values()
    # The operator's hours over the count: 1.5, not the 3 of the agent's time beside them.
    assert month_rows(alpha) == [("2025-08", None, 0), ("2025-09", None, 0), ("2025-10", None, 0),
                                 ("2025-11", 0.5, 1), ("2025-12", 1.5, 2), ("2026-01", None, 0)]
    assert counts(alpha) == (0, 0)
    # Unrounded: 4 h over three issues.
    assert month_rows(beta) == [*EMPTY_TO_NOVEMBER, ("2025-12", None, 0), ("2026-01", pytest.approx(1.3333333333), 3)]
    assert counts(beta) == (0, 0)


def test_dated_by_close_merge_and_last_close(tmp_path):
    sites = {"alpha": done("Issue-1", "Issue-2", "Issue-3", "Issue-4")}
    slots = {
        # A `closed` row dates the issue, whatever a later `mr_merged` says: 1 h in October.
        ("alpha", "Issue-1"): spent(3600, event("2025-10-05T12:00:00Z", "closed"),
                                    event("2025-11-08T09:00:00Z", "mr_merged")),
        # Only `mr_merged` rows: the latest one. 2 h in November.
        ("alpha", "Issue-2"): spent(7200, event("2025-11-08T09:00:00Z", "mr_merged"),
                                    event("2025-09-02T09:00:00Z", "mr_merged")),
        # Closed, reopened and closed again, and once more after the as-of date: 3 h in December.
        ("alpha", "Issue-3"): spent(10800, event("2025-09-02", "closed"), event("2025-09-04", "reopened"),
                                    event("2025-12-09", "closed"), event("2026-01-12", "reopened"),
                                    event("2026-01-25", "closed")),
        # Its one close is after the as-of date, so its merge dates it: half an hour in January.
        ("alpha", "Issue-4"): spent(1800, event("2026-01-10 08:00", "mr_merged"),
                                    event("2026-01-21T00:00:00Z", "closed")),
    }
    result = built(tmp_path, sites, slots)
    (alpha,) = actuals.attention_per_finished_issue(result, DAY).values()
    assert month_rows(alpha) == [("2025-08", None, 0), ("2025-09", None, 0), ("2025-10", 1.0, 1),
                                 ("2025-11", 2.0, 1), ("2025-12", 3.0, 1), ("2026-01", 0.5, 1)]
    assert counts(alpha) == (0, 0)
    # Read as of the month's last day, the later closes count: the third issue's 3 h moves to January.
    (later,) = actuals.attention_per_finished_issue(result, date(2026, 1, 31)).values()
    assert month_rows(later) == [("2025-08", None, 0), ("2025-09", None, 0), ("2025-10", 1.0, 1),
                                 ("2025-11", 2.0, 1), ("2025-12", None, 0), ("2026-01", 1.75, 2)]
    assert counts(later) == (0, 0)


def test_side_counts_never_overlap(tmp_path):
    sites = {"alpha": done(*(f"Issue-{n}" for n in range(1, 11)))}  # ten finished issues
    slots = {
        # Not seen, 5: event rows and no session; no object (Issue-2); no session and neither finish
        # row; the empty form of an object; a session and 2 h with no tokens (D2).
        ("alpha", "Issue-1"): unseen_slot(events=(IN_DECEMBER,)),
        ("alpha", "Issue-3"): unseen_slot(),
        ("alpha", "Issue-4"): hp.EMPTY_SLOT,
        ("alpha", "Issue-5"): hp.slot(sessions=session("h7"), time=(7200, 7200), tokens=None, events=(IN_DECEMBER,)),
        # Seen with no finish date, 3: neither row; `milestones: null`; a close after the as-of date.
        ("alpha", "Issue-6"): spent(3600, event(INSIDE)),
        ("alpha", "Issue-7"): seen_slot(3600, 100, events=None),
        ("alpha", "Issue-8"): spent(3600, event("2026-01-21", "closed")),
        # Seen and dated, 2: in December, and on the last day before the six months.
        ("alpha", "Issue-9"): spent(5400, IN_DECEMBER),
        ("alpha", "Issue-10"): spent(9000, event("2025-07-31T23:59:59Z", "closed")),
    }
    (alpha,) = attention(tmp_path, sites, slots).values()
    assert counts(alpha) == (5, 3)
    # December holds the one seen issue dated in it: no unseen issue's close, or time, is in the row.
    assert month_rows(alpha) == [*EMPTY_TO_NOVEMBER, ("2025-12", 1.5, 1), ("2026-01", None, 0)]
    # Each of the ten is in one place: the two counts, a row, or (the one seen issue that finished
    # before the six months) nowhere.
    assert alpha.finished_unseen + alpha.finished_undated + sum(row.count for row in alpha.months) + 1 == 10
    # In a document written without actuals no issue has an object: each is unseen, once.
    (bare,) = attention(tmp_path / "bare", {"alpha": done("Issue-1", "Issue-2")}, None).values()
    assert counts(bare) == (2, 0) and month_rows(bare) == ALL_EMPTY


def test_skipped_leaf_is_nowhere(tmp_path):
    sites = {
        "alpha": leaves(("-", "Issue-1"), ("-", "Issue-2"), ("-", "Issue-3"), ("-", None), ("x", "Issue-4")),
        # Leaves that are not finished, one per glyph: an issue closed on the tracker with its leaf still open.
        "beta": leaves((" ", "Issue-1"), ("~", "Issue-2"), ("!", "Issue-3"), ("?", "Issue-4"), ("P", "Issue-5")),
    }
    slots = {
        # Skipped, each with what would place a finished issue: a dated close, no object (Issue-2),
        # no finish row; and a skipped leaf with no id.
        ("alpha", "Issue-1"): spent(7200, IN_DECEMBER),
        ("alpha", "Issue-3"): spent(7200, event(INSIDE)),
        ("alpha", "Issue-4"): spent(3600, IN_DECEMBER),
        ("beta", "Issue-1"): spent(7200, IN_DECEMBER),
        ("beta", "Issue-2"): spent(7200, event(INSIDE)),
        ("beta", "Issue-3"): unseen_slot(events=(IN_DECEMBER,)),
        ("beta", "Issue-4"): spent(7200, IN_DECEMBER),
    }
    alpha, beta = attention(tmp_path, sites, slots).values()
    # December is the done leaf's hour alone: the skipped leaf's 2 h is not averaged in.
    assert month_rows(alpha) == [*EMPTY_TO_NOVEMBER, ("2025-12", 1.0, 1), ("2026-01", None, 0)]
    assert counts(alpha) == (0, 0)
    assert month_rows(beta) == ALL_EMPTY
    assert counts(beta) == (0, 0)


def test_finished_issue_counts_once_per_site(tmp_path):
    sites = {
        # Issue-1 on two done leaves; Issue-2 open on its first leaf and done on a later one; Issue-3
        # done on its first leaf and in progress on a later one; two done leaves with no id.
        "alpha": leaves(("x", "Issue-1"), ("x", "Issue-1"), (" ", "Issue-2"), ("x", "Issue-2"), ("x", "Issue-3"),
                        ("~", "Issue-3"), ("x", None), ("x", None)),
        # A done row holding an id, over one done leaf.
        "beta": leaves(("x", "Issue-1"), row=("x", "Issue-9")),
    }
    slots = {
        ("alpha", "Issue-1"): spent(3600, IN_DECEMBER),
        ("alpha", "Issue-2"): spent(7200, IN_DECEMBER),
        ("alpha", "Issue-3"): spent(10800, IN_DECEMBER),
        ("beta", "Issue-1"): spent(3600, IN_DECEMBER),
        ("beta", "Issue-9"): spent(18000, IN_DECEMBER),
    }
    alpha, beta = attention(tmp_path, sites, slots).values()
    # An issue is its first leaf (D6): the first counts once, the second is not finished, the third
    # is. 1 h and 3 h over two issues.
    assert month_rows(alpha) == [*EMPTY_TO_NOVEMBER, ("2025-12", 2.0, 2), ("2026-01", None, 0)]
    # A finished leaf with no id has no issue to have actuals: each is finished without them.
    assert counts(alpha) == (2, 0)
    # A row's id is not a leaf's: its 5 h is in no row and it is in no count.
    assert month_rows(beta) == [*EMPTY_TO_NOVEMBER, ("2025-12", 1.0, 1), ("2026-01", None, 0)]
    assert counts(beta) == (0, 0)


@pytest.mark.verifies("gantry:FR-16")
def test_six_rows(tmp_path, monkeypatch):
    sites = {"alpha": done("Issue-1", "Issue-2"), "beta": wbs("Issue-1"), "delta": done("Issue-1")}
    slots = {
        # Closed on the first day of the six months, and on the as-of day.
        ("alpha", "Issue-1"): spent(3600, event("2025-08-01T00:00:00Z", "closed")),
        ("alpha", "Issue-2"): spent(7200, event("2026-01-20T23:59:59Z", "closed")),
        ("delta", "Issue-1"): spent(3600, IN_DECEMBER),
    }
    not_rendered(monkeypatch, "delta")
    result = built(tmp_path, sites, slots)
    got = actuals.attention_per_finished_issue(result, DAY)
    # The built sites, in config order: delta was read and is not built.
    assert list(got) == ["alpha", "beta"]
    row = actuals.MonthRow
    # Oldest first, the as-of month last and partial; an empty month has count 0 and no hours.
    assert got["alpha"] == actuals.SiteAttention(
        (row(2025, 8, False, 1.0, 1), row(2025, 9, False, None, 0), row(2025, 10, False, None, 0),
         row(2025, 11, False, None, 0), row(2025, 12, False, None, 0), row(2026, 1, True, 2.0, 1)), 0, 0)
    # A site with no finished issue has the same six months, each empty.
    assert got["beta"] == actuals.SiteAttention(
        (row(2025, 8, False, None, 0), row(2025, 9, False, None, 0), row(2025, 10, False, None, 0),
         row(2025, 11, False, None, 0), row(2025, 12, False, None, 0), row(2026, 1, True, None, 0)), 0, 0)
    # The months follow the as-of date. As of a month's last day that month is still the partial
    # one; January's close is now in the first row and August's is before the six months.
    june = actuals.attention_per_finished_issue(result, date(2026, 6, 30))["alpha"]
    assert june == actuals.SiteAttention(
        (row(2026, 1, False, 2.0, 1), row(2026, 2, False, None, 0), row(2026, 3, False, None, 0),
         row(2026, 4, False, None, 0), row(2026, 5, False, None, 0), row(2026, 6, True, None, 0)), 0, 0)
    # A year's last month, and a count of months that is not six.
    december = actuals.attention_per_finished_issue(result, date(2026, 12, 1))["alpha"]
    assert [(r.year, r.month, r.partial) for r in december.months] == [
        (2026, 7, False), (2026, 8, False), (2026, 9, False), (2026, 10, False), (2026, 11, False), (2026, 12, True)]
    assert [r.count for r in december.months] == [0, 0, 0, 0, 0, 0]
    three = actuals.attention_per_finished_issue(result, DAY, months=3)["alpha"]
    assert three == actuals.SiteAttention(
        (row(2025, 11, False, None, 0), row(2025, 12, False, None, 0), row(2026, 1, True, 2.0, 1)), 0, 0)


# --- the strategic page, the index and the count line (AC2 to AC5, AC7, AC8, AC10, AC12) ------
# Every page is built and written as of 2026-01-20, over 4 weeks unless a test says otherwise.

ACTUALS_SOURCE = "the portfolio JSON's actuals"
GAP_SOURCE = "the portfolio JSON's actuals and the portfolio file, allocation from 2026-01-01"
# The ten figure kinds of the effort and attention figures.
KINDS = ("effort", "token", "effort-gap", "issue-actuals", "attention", "actuals-unseen", "finished-unseen",
         "finished-undated", "coverage", "shares-incomplete")


def written(folder, sites, slots, shares=None, weeks=None, edit=None, **raw):
    """The pages write_all writes for built(folder, sites, slots, edit), as of DAY: (strategic.html's
    text, the BuildResult). With `shares` the installation has a portfolio file, test_strategic's
    allocation(shares, weeks): one allocation from 2026-01-01. `raw` is write_site_tree's."""
    from test_strategic import allocation

    if shares is not None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "portfolio.md").write_bytes(allocation(shares, weeks).encode("utf-8"))
        raw = {"portfolio_file": '"portfolio.md"', **raw}
    result, _, error = write_all(built(folder, sites, slots, edit, as_of="2026-01-20", **raw))
    assert error is None and result.strategic_error is None
    return (folder / "out" / "strategic.html").read_bytes().decode("utf-8"), result


def page_of(tmp_path, name, shares=None, weeks=None, edit=None):
    """written() over the fixture `name`, in the new folder of that name under `tmp_path`."""
    return written(tmp_path / name, *FIXTURES[name], shares=shares, weeks=weeks, edit=edit)


def effort_of(data):
    """{site: its panel's `effort`} of a strategic page's embedded data, in panel order."""
    return {panel["site"]: panel["effort"] for panel in data["panels"]}


NO_MONTHS = [{"month": month, "partial": month == "2026-01", "hours": None, "count": 0}
             for month in ("2025-08", "2025-09", "2025-10", "2025-11", "2025-12", "2026-01")]
NOTHING_FINISHED = {"months": NO_MONTHS, "finished_unseen": 0, "finished_undated": 0}
# A panel's `effort` on a page with no actuals to show: no state, no value and no count.
NOT_SHOWN = {"state": None, "effort_share": None, "token_share": None, "effort_gap": None, "unseen": 0,
             "issues": [], "attention": None}


def issue_entry(issue, tokens=None, agent_hours=None, operator_hours=None):
    """A window issue in the data block: seen when it has figures."""
    return {"issue": issue, "key": issue, "seen": tokens is not None, "tokens": tokens,
            "agent_hours": agent_hours, "operator_hours": operator_hours}


@pytest.mark.verifies("gantry:FR-13")
def test_data_block_holds_effort(tmp_path, monkeypatch):
    # Complete, on the effort basis: alpha 1.5 h of 3 h against an intended 70, beta against 20, gamma 0 against 10.
    not_rendered(monkeypatch, "delta")
    text, _ = written(tmp_path / "complete", {**FIXTURES["complete"][0], "delta": ONE}, COMPLETE,
                      shares="alpha = 70, beta = 20, gamma = 10")
    data = page_data(text)
    assert data["actuals"] == {
        "state": "read", "no_data": None, "hosts": ["h1", "h2"], "generated_at": "2026-01-12T09:00:00Z",
        "window_weeks": 4, "complete": True, "incomplete_sites": 0, "gap_basis": "effort", "gap_basis_reason": None}
    effort = effort_of(data)
    assert list(effort) == ["alpha", "beta", "gamma", "delta"]
    assert effort["alpha"] == {
        "state": "complete", "effort_share": pytest.approx(50), "token_share": pytest.approx(40),
        "effort_gap": pytest.approx(20), "unseen": 0,
        "issues": [issue_entry("Issue-1", 100, 2.0, 1.0), issue_entry("Issue-2", 300, 1.0, 0.5)],
        "attention": NOTHING_FINISHED}
    assert effort["beta"] == {
        "state": "complete", "effort_share": pytest.approx(50), "token_share": pytest.approx(60),
        "effort_gap": pytest.approx(30), "unseen": 0, "issues": [issue_entry("Issue-1", 600, 3.0, 1.5)],
        "attention": NOTHING_FINISHED}
    assert effort["gamma"] == {"state": "no_work", "effort_share": 0, "token_share": 0, "effort_gap": pytest.approx(10),
                               "unseen": 0, "issues": [], "attention": NOTHING_FINISHED}
    # A site that is not built has no effort.
    assert effort["delta"] is None

    # Partial, with no portfolio file: no gap, the unseen issue listed without figures, the backlog basis.
    data = page_data(page_of(tmp_path, "partial")[0])
    assert data["actuals"] == {
        "state": "read", "no_data": None, "hosts": ["h1"], "generated_at": "2026-01-12T09:00:00Z",
        "window_weeks": 4, "complete": False, "incomplete_sites": 1, "gap_basis": "backlog",
        "gap_basis_reason": "effort share incomplete (1 site partial)"}
    assert effort_of(data) == {
        "alpha": {"state": "partial", "effort_share": pytest.approx(50), "token_share": pytest.approx(25),
                  "effort_gap": None, "unseen": 1,
                  "issues": [issue_entry("Issue-1", 200, 2.0, 1.0), issue_entry("Issue-2")],
                  "attention": NOTHING_FINISHED},
        "beta": {"state": "complete", "effort_share": pytest.approx(50), "token_share": pytest.approx(75),
                 "effort_gap": None, "unseen": 0, "issues": [issue_entry("Issue-1", 600, 2.0, 1.0)],
                 "attention": NOTHING_FINISHED}}

    # A site whose event history was not read: its state, and nothing else of it (D14).
    effort = effort_of(page_data(page_of(tmp_path, "no_events")[0]))
    assert effort["alpha"] == {"state": "no_events", "effort_share": None, "token_share": None, "effort_gap": None,
                               "unseen": 0, "issues": [], "attention": None}
    assert (effort["beta"]["state"], effort["beta"]["attention"]) == ("complete", NOTHING_FINISHED)
    # A site with no sessions lists its window issues, each without figures.
    alpha = effort_of(page_data(page_of(tmp_path, "no_sessions")[0]))["alpha"]
    assert alpha == {"state": "no_sessions", "effort_share": None, "token_share": None, "effort_gap": None,
                     "unseen": 2, "issues": [issue_entry("Issue-1"), issue_entry("Issue-2")],
                     "attention": NOTHING_FINISHED}

    # No actuals to show: the page's reason, and no state or count of a site, though the summary has them.
    # Nor a host or the actuals' time, which the summary has too: the page names neither.
    stale = hp.ACTUALS_STALE.format(path="devagent-home/actuals.json")
    text, result = page_of(tmp_path, "whole", shares="alpha = 100", edit=lambda doc: hp.unavailable(doc, stale))
    summary = actuals.effort_summary(result, DAY, 4)
    assert per_site(summary, "state") == ["complete"] and len(summary.sites["alpha"].issues) == 2
    assert summary.coverage == actuals.Coverage(("h1",), datetime(2026, 1, 12, 9, 0, tzinfo=timezone.utc))
    data = page_data(text)
    assert data["actuals"] == {
        "state": "no_data", "no_data": "no data: actuals stale", "hosts": [], "generated_at": None,
        "window_weeks": 4, "complete": False, "incomplete_sites": 0,
        "gap_basis": "backlog", "gap_basis_reason": "effort share not shown (actuals stale)"}
    assert effort_of(data) == {"alpha": NOT_SHOWN}
    # A document written without actuals covers no host and names no time.
    data = page_data(written(tmp_path / "plain", {"alpha": TWO}, None)[0])
    assert (data["actuals"]["no_data"], data["actuals"]["hosts"], data["actuals"]["generated_at"]) == (
        NO_ACTUALS, [], None)
    assert effort_of(data) == {"alpha": NOT_SHOWN}


# --- the figures on the page (AC2 to AC5, AC7, AC8) -------------------------------------------

COVERAGE = ("actuals as of 2026-01-12 09:00 UTC, covering sessions from hosts: {hosts}; only sessions whose "
            "archives reached this build machine are counted; only issues that are leaves of a built site count")
NOTES = ["each issue's whole time counts in the window holding its last work event",
         "token share counts only tokens attributed to issues"]
NONE_TO_DECEMBER = ["2025-08: none", "2025-09: none", "2025-10: none", "2025-11: none", "2025-12: none"]
ALL_NONE = [*NONE_TO_DECEMBER, "2026-01 to 2026-01-20: none"]
# The attention figures of a site with no finished issue.
NOTHING_FINISHED_SHOWN = {"attention": ALL_NONE, "finished-unseen": ["0 finished without actuals"],
                          "finished-undated": ["0 finished without a finish date"]}
BACKLOG_SOURCE = "the panel's gap: backlog share against intended share, backlog basis"


def texts(t, kind, within=None):
    """The text of each figure of `kind` under `within` (the whole page when None), in page order."""
    return [text_of(t, i) for i in page_figures(t, kind, within)]


def shown_in(t, site):
    """{kind: its figures' texts} in a site's panel, for each of this issue's kinds the panel has."""
    li = panel_of(t, site)
    return {kind: found for kind in KINDS if (found := texts(t, kind, li))}


def priorities(t, site):
    """(text, data-source) of a site's conflicting-priorities figure."""
    (fig,) = page_figures(t, "thief-priorities", panel_of(t, site))
    return text_of(t, fig), t.elements[fig]["attrs"]["data-source"]


def notes(t):
    return [text_of(t, li) for li in find(t, "li", within=by_id(t, "notes"))]


@pytest.mark.verifies("gantry:FR-13", "gantry:EI-5")
def test_complete_page(tmp_path):
    text, _ = page_of(tmp_path, "complete", shares="alpha = 70, beta = 20, gamma = 10")
    t = tree(text)
    # 1.5 h of 3 h and 400 of 1000 tokens, against an intended 70; beta's against 20.
    assert shown_in(t, "alpha") == {
        "effort": ["operator time, last 4 weeks: 50%"], "token": ["tokens, last 4 weeks: 40%"],
        "effort-gap": ["effort gap 20 points against intended 70% rescaled over built sites"],
        "issue-actuals": ["Issue-1: 100 tokens, agent 2 h, operator 1 h",
                          "Issue-2: 300 tokens, agent 1 h, operator 0.5 h"],
        **NOTHING_FINISHED_SHOWN}
    assert shown_in(t, "beta") == {
        "effort": ["operator time, last 4 weeks: 50%"], "token": ["tokens, last 4 weeks: 60%"],
        "effort-gap": ["effort gap 30 points against intended 20% rescaled over built sites"],
        "issue-actuals": ["Issue-1: 600 tokens, agent 3 h, operator 1.5 h"], **NOTHING_FINISHED_SHOWN}
    # No work in the window is a share of 0, said so, and a gap from its intended 10.
    assert shown_in(t, "gamma") == {
        "effort": ["operator time, last 4 weeks: 0%, no recorded work in the last 4 weeks"],
        "token": ["tokens, last 4 weeks: 0%, no recorded work in the last 4 weeks"],
        "effort-gap": ["effort gap 10 points against intended 10% rescaled over built sites"],
        **NOTHING_FINISHED_SHOWN}
    # Complete: nothing is marked incomplete, and the page has no shares-incomplete line.
    assert [fig for kind in KINDS for fig in texts(t, kind) if "incomplete" in fig] == []
    assert texts(t, "shares-incomplete") == [] and text_of(t, by_id(t, "shares-incomplete")) == ""
    # The top line is the coverage: the actuals' time and both hosts. Nothing says plans only.
    assert texts(t, "coverage") == [COVERAGE.format(hosts="h1, h2")]
    assert texts(t, "coverage", by_id(t, "coverage")) == texts(t, "coverage")
    assert text_of(t, by_id(t, "plans-only")) == ""
    assert by_id(t, "plans-only") < by_id(t, "coverage") < by_id(t, "notes") < by_id(t, "shares-incomplete")
    assert notes(t)[-2:] == NOTES
    # The thief acts on the effort gap the panel shows.
    assert priorities(t, "alpha") == ("20 points, effort basis", "the panel's effort gap: operator-time share "
                                      "against intended share, from the portfolio JSON's actuals")
    # The window is the portfolio file's: over 5 weeks alpha's third issue, 3 h and 2000 tokens, is in it.
    text, _ = page_of(tmp_path / "wider", "complete", shares="alpha = 70, beta = 20, gamma = 10", weeks=5)
    t = tree(text)
    assert shown_in(t, "alpha") == {
        "effort": ["operator time, last 5 weeks: 75%"], "token": ["tokens, last 5 weeks: 80%"],
        "effort-gap": ["effort gap 5 points against intended 70% rescaled over built sites"],
        "issue-actuals": ["Issue-1: 100 tokens, agent 2 h, operator 1 h",
                          "Issue-2: 300 tokens, agent 1 h, operator 0.5 h",
                          "Issue-3: 2,000 tokens, agent 6 h, operator 3 h"],
        **NOTHING_FINISHED_SHOWN}
    assert shown_in(t, "gamma")["effort"] == ["operator time, last 5 weeks: 0%, no recorded work in the last 5 weeks"]


def test_partial_page(tmp_path):
    text, _ = page_of(tmp_path, "partial", shares="alpha = 60, beta = 40")
    t = tree(text)
    mark = ", partial: 1 issue without actuals here, incomplete"
    # The partial site: its shares are over its seen time only, and say so; then the page-wide mark.
    assert shown_in(t, "alpha") == {
        "effort": ["operator time, last 4 weeks: 50%" + mark], "token": ["tokens, last 4 weeks: 25%" + mark],
        "effort-gap": ["effort gap 10 points against intended 60% rescaled over built sites" + mark],
        "issue-actuals": ["Issue-1: 200 tokens, agent 2 h, operator 1 h", "Issue-2: no actuals here"],
        "actuals-unseen": ["1 issue worked in the last 4 weeks without actuals here"], **NOTHING_FINISHED_SHOWN}
    # The complete site: every share's total misses the unseen time, so its figures are incomplete too.
    assert shown_in(t, "beta") == {
        "effort": ["operator time, last 4 weeks: 50%, incomplete"],
        "token": ["tokens, last 4 weeks: 75%, incomplete"],
        "effort-gap": ["effort gap 10 points against intended 40% rescaled over built sites, incomplete"],
        "issue-actuals": ["Issue-1: 600 tokens, agent 2 h, operator 1 h"], **NOTHING_FINISHED_SHOWN}
    assert texts(t, "shares-incomplete") == [
        "shares incomplete: 1 site has time not seen here, so every share's total misses it"]
    assert texts(t, "shares-incomplete", by_id(t, "shares-incomplete")) == texts(t, "shares-incomplete")
    assert texts(t, "coverage") == [COVERAGE.format(hosts="h1")] and notes(t)[-2:] == NOTES
    # Each row of the list links its issue's leaf on the site's page, the unseen issue's too.
    rows = page_figures(t, "issue-actuals", panel_of(t, "alpha"))
    links = [find(t, "a", within=row) for row in rows]
    assert [(text_of(t, link), t.elements[link]["attrs"]["href"]) for (link,) in links] == [
        ("Issue-1", "sites/alpha.html#leaf-Issue-1"), ("Issue-2", "sites/alpha.html#leaf-Issue-2")]
    assert all(lands(tmp_path / "partial" / "out", "strategic.html", t.elements[link]["attrs"]["href"])
               for (link,) in links)
    # The list is a plain list: its rows are items, and the page has no element that folds.
    assert all(t.elements[t.elements[row]["parent"]]["tag"] == "li" for row in rows)
    assert find(t, "details") == []
    # Effort share is not acted on: the thief keeps the backlog gap, and its source says why.
    for site in ("alpha", "beta"):
        assert priorities(t, site) == ("7 points, backlog basis",
                                       BACKLOG_SOURCE + "; effort share incomplete (1 site partial)"), site

    # Two unseen issues on one site, and a second site with time not seen here.
    sites = {"alpha": wbs("Issue-1", "Issue-2", "Issue-3"), "beta": ONE, "gamma": ONE}
    slots = {("alpha", "Issue-1"): seen_slot(3600, 200), ("alpha", "Issue-2"): unseen_slot(),
             ("alpha", "Issue-3"): unseen_slot(), **BETA}
    text, _ = written(tmp_path / "two", sites, slots)
    t = tree(text)
    mark = ", partial: 2 issues without actuals here, incomplete"
    alpha = shown_in(t, "alpha")
    assert (alpha["effort"], alpha["token"]) == (["operator time, last 4 weeks: 50%" + mark],
                                                 ["tokens, last 4 weeks: 25%" + mark])
    assert alpha["actuals-unseen"] == ["2 issues worked in the last 4 weeks without actuals here"]
    assert "effort-gap" not in alpha  # no portfolio file, so no intended share to set it against
    assert texts(t, "shares-incomplete") == [
        "shares incomplete: 2 sites have time not seen here, so every share's total misses it"]


def site_without_a_share(tmp_path, name, reason, part):
    """The page of the fixture `name`, whose site alpha has no share for `reason` (its text): the
    tree, after the checks the three such states share. `part` is the gap basis's part for it."""
    text, _ = page_of(tmp_path, name, shares="alpha = 60, beta = 40")
    t = tree(text)
    alpha = shown_in(t, "alpha")
    # The reason in place of each share: never a 0%, which would say the site was not worked.
    assert (alpha["effort"], alpha["token"]) == ([reason], [reason])
    assert "effort-gap" not in alpha and "actuals-unseen" not in alpha
    # The other site's shares are of its own time alone, and marked: the total misses alpha's.
    beta = shown_in(t, "beta")
    assert (beta["effort"], beta["token"], beta["effort-gap"]) == (
        ["operator time, last 4 weeks: 100%, incomplete"], ["tokens, last 4 weeks: 100%, incomplete"],
        ["effort gap 60 points against intended 40% rescaled over built sites, incomplete"])
    assert texts(t, "shares-incomplete") == [
        "shares incomplete: 1 site has time not seen here, so every share's total misses it"]
    # AC2: the thief keeps the backlog gap on every site, and its source states why.
    for site in ("alpha", "beta"):
        assert priorities(t, site) == ("7 points, backlog basis", f"{BACKLOG_SOURCE}; effort share incomplete ({part})")
    return t


def test_no_sessions_page(tmp_path):
    t = site_without_a_share(
        tmp_path, "no_sessions",
        "no data: worked in the last 4 weeks with no sessions recorded for those issues here",
        "1 site without sessions")
    # Its window issues are listed, each without figures; nothing of it is finished.
    assert shown_in(t, "alpha") == {
        "effort": ["no data: worked in the last 4 weeks with no sessions recorded for those issues here"],
        "token": ["no data: worked in the last 4 weeks with no sessions recorded for those issues here"],
        "issue-actuals": ["Issue-1: no actuals here", "Issue-2: no actuals here"], **NOTHING_FINISHED_SHOWN}


def test_no_objects_page(tmp_path):
    t = site_without_a_share(tmp_path, "no_objects", "no data: no actuals for this site", "1 site without actuals")
    assert shown_in(t, "alpha") == {"effort": ["no data: no actuals for this site"],
                                    "token": ["no data: no actuals for this site"], **NOTHING_FINISHED_SHOWN}


def test_no_events_page(tmp_path):
    reason = "no data: event history not read for this site"
    t = site_without_a_share(tmp_path, "no_events", reason, "1 site without event history")
    # D14: no list, no unseen count, and its attention reads the reason: no month row, no side count.
    assert shown_in(t, "alpha") == {"effort": [reason], "token": [reason], "attention": [reason]}
    assert shown_in(t, "beta")["attention"] == ALL_NONE


def test_zero_time_page(tmp_path):
    text, _ = page_of(tmp_path, "zero_time", shares="alpha = 60, beta = 40")
    t = tree(text)
    reason = "no data: no operator time recorded in the last 4 weeks"
    # Seen issues with no operator time: no share of a total of 0, on any site, and so no effort gap.
    assert texts(t, "effort") == [reason, reason] and texts(t, "effort-gap") == []
    # The token share is still shown, and a zero is a value in the list.
    assert texts(t, "token") == ["tokens, last 4 weeks: 40%", "tokens, last 4 weeks: 60%"]
    assert texts(t, "issue-actuals") == ["Issue-1: 400 tokens, agent 0 h, operator 0 h",
                                         "Issue-1: 600 tokens, agent 0 h, operator 0 h"]
    assert texts(t, "shares-incomplete") == [] and texts(t, "coverage") == [COVERAGE.format(hosts="h1")]
    # One open leaf each: backlog shares of 50 against 60 and 40.
    for site in ("alpha", "beta"):
        assert priorities(t, site) == (
            "10 points, backlog basis",
            f"{BACKLOG_SOURCE}; effort share not shown (no operator time recorded in the last 4 weeks)")
    # No tokens: the other share's reason, and the effort share and its gap are shown (0.5 h and 1.5 h).
    text, _ = page_of(tmp_path, "zero_tokens", shares="alpha = 60, beta = 40")
    t = tree(text)
    reason = "no data: no tokens recorded in the last 4 weeks"
    assert texts(t, "token") == [reason, reason]
    assert texts(t, "effort") == ["operator time, last 4 weeks: 25%", "operator time, last 4 weeks: 75%"]
    assert texts(t, "effort-gap") == ["effort gap 35 points against intended 60% rescaled over built sites",
                                      "effort gap 35 points against intended 40% rescaled over built sites"]
    assert priorities(t, "alpha")[0] == "35 points, effort basis"
    # A site with time not seen here, and no operator time anywhere: the share that is not shown has
    # no mark, and the token share, which is shown, has them; the page says shares are incomplete.
    sites = {"alpha": TWO, "beta": ONE}
    slots = {("alpha", "Issue-1"): seen_slot(0, 400), ("alpha", "Issue-2"): unseen_slot(),
             ("beta", "Issue-1"): seen_slot(0, 600)}
    text, _ = written(tmp_path / "idle", sites, slots, shares="alpha = 60, beta = 40")
    t = tree(text)
    reason = "no data: no operator time recorded in the last 4 weeks"
    assert texts(t, "effort") == [reason, reason] and texts(t, "effort-gap") == []
    assert texts(t, "token") == ["tokens, last 4 weeks: 40%, partial: 1 issue without actuals here, incomplete",
                                 "tokens, last 4 weeks: 60%, incomplete"]
    assert texts(t, "shares-incomplete") == [
        "shares incomplete: 1 site has time not seen here, so every share's total misses it"]
    assert texts(t, "actuals-unseen") == ["1 issue worked in the last 4 weeks without actuals here"]
    # The basis names alpha's unseen time, which comes before the total of 0.
    assert priorities(t, "alpha")[1] == f"{BACKLOG_SOURCE}; effort share incomplete (1 site partial)"


def test_unseen_sites_under_a_zero_total(tmp_path):
    sessions = "no data: worked in the last 4 weeks with no sessions recorded for those issues here"
    incomplete = f"{BACKLOG_SOURCE}; effort share incomplete (2 sites without sessions)"
    # Both built sites were worked in the window with no session here, and the one seen slot was last
    # worked the day before it. Each total is 0 only because nothing could be summed, so each site says
    # what was not seen (AC2), never that no time was recorded.
    sites = {"alpha": TWO, "beta": ONE}
    slots = {("alpha", "Issue-1"): unseen_slot(),
             ("alpha", "Issue-2"): seen_slot(3600, 500, events=(event(DAY_BEFORE),)),
             ("beta", "Issue-1"): unseen_slot()}
    text, _ = written(tmp_path / "unseen", sites, slots, shares="alpha = 60, beta = 40")
    t = tree(text)
    assert shown_in(t, "alpha") == {"effort": [sessions], "token": [sessions],
                                    "issue-actuals": ["Issue-1: no actuals here"], **NOTHING_FINISHED_SHOWN}
    assert shown_in(t, "beta") == {"effort": [sessions], "token": [sessions],
                                   "issue-actuals": ["Issue-1: no actuals here"], **NOTHING_FINISHED_SHOWN}
    assert "no data: no operator time recorded in the last 4 weeks" not in texts(t, "effort")
    assert "no data: no tokens recorded in the last 4 weeks" not in texts(t, "token")
    # The page has actuals, and no share is shown: none to mark, and no shares-incomplete line.
    assert texts(t, "coverage") == [COVERAGE.format(hosts="h1")] and text_of(t, by_id(t, "plans-only")) == ""
    assert texts(t, "shares-incomplete") == [] and texts(t, "effort-gap") == []
    # The gap basis names what was not seen too, as each site does, never that no time was recorded.
    for site in ("alpha", "beta"):
        assert priorities(t, site) == ("7 points, backlog basis", incomplete), site
    assert page_data(text)["actuals"]["gap_basis_reason"] == "effort share incomplete (2 sites without sessions)"
    assert effort_line(tmp_path / "unseen" / "out" / "strategic.html") == (
        "actuals: read; hosts covered: 1; effort share complete: no; built sites: complete 0, partial 0, "
        "no sessions in the window 2, no actuals 0, no recorded work 0, event history not read 0")

    # One site in each state a total of 0 can hold. The first three read their own reason; the site
    # with no recorded work is summed, at 0, so each of its shares reads that share's total of 0.
    sites = {"alpha": TWO, "beta": ONE, "gamma": ONE, "delta": ONE}
    slots = {("alpha", "Issue-1"): unseen_slot(), ("alpha", "Issue-2"): unseen_slot(),
             ("gamma", "Issue-1"): seen_slot(7200, 900, events=None),
             ("delta", "Issue-1"): seen_slot(3600, 500, events=(event(DAY_BEFORE),))}
    text, _ = written(tmp_path / "each", sites, slots)
    t = tree(text)
    assert texts(t, "effort") == [sessions, "no data: no actuals for this site",
                                  "no data: event history not read for this site",
                                  "no data: no operator time recorded in the last 4 weeks"]
    assert texts(t, "token") == [sessions, "no data: no actuals for this site",
                                 "no data: event history not read for this site",
                                 "no data: no tokens recorded in the last 4 weeks"]
    assert effort_line(tmp_path / "each" / "out" / "strategic.html") == (
        "actuals: read; hosts covered: 1; effort share complete: no; built sites: complete 0, partial 0, "
        "no sessions in the window 1, no actuals 1, no recorded work 1, event history not read 1")

    # The only seen object is on an id no leaf holds. The page has actuals, its top line naming that
    # object's host, and the built site, which has no object of its own, says so.
    text, _ = written(tmp_path / "stray", {"alpha": TWO}, {("alpha", "Issue-77"): seen_slot(3600, 1000, host="h10")})
    t = tree(text)
    assert shown_in(t, "alpha") == {"effort": ["no data: no actuals for this site"],
                                    "token": ["no data: no actuals for this site"], **NOTHING_FINISHED_SHOWN}
    assert texts(t, "coverage") == [COVERAGE.format(hosts="h10")] and text_of(t, by_id(t, "plans-only")) == ""
    assert effort_line(tmp_path / "stray" / "out" / "strategic.html") == (
        "actuals: read; hosts covered: 1; effort share complete: no; built sites: complete 0, partial 0, "
        "no sessions in the window 0, no actuals 1, no recorded work 0, event history not read 0")


NO_SEEN_SLOT = {("alpha", "Issue-1"): unseen_slot(), ("alpha", "Issue-2"): hp.EMPTY_SLOT,
                ("beta", "Issue-1"): hp.slot(sessions=session("h7"), time=None, tokens=900, events=WORK)}


@pytest.mark.parametrize("message, slots, reason", [
    # D13's four causes, each beside seen slots: devagent's report wins.
    (hp.ACTUALS_UNUSABLE.format(path="{path}", detail="actuals_version 2.0 is not major 1"), FIXTURES["partial"][1],
     "no data: actuals invalid"),
    (hp.ACTUALS_UNREADABLE.format(path="{path}", detail="Expecting value: line 1 column 1 (char 0)"),
     FIXTURES["partial"][1], "no data: actuals unreadable"),
    (hp.ACTUALS_MISSING, FIXTURES["partial"][1], "no data: actuals missing"),
    (hp.ACTUALS_STALE, FIXTURES["partial"][1], "no data: actuals stale"),
    # No slot is seen; and stale with no seen slot is stale.
    (None, NO_SEEN_SLOT, NO_ACTUALS),
    (hp.ACTUALS_STALE, NO_SEEN_SLOT, "no data: actuals stale"),
], ids=["invalid", "unreadable", "missing", "stale", "no-seen-slot", "stale-no-seen-slot"])
@pytest.mark.verifies("gantry:SR-6")
def test_no_data_pages(tmp_path, message, slots, reason):
    path = actuals_path(tmp_path)
    edit = None if message is None else (lambda doc: hp.unavailable(doc, message.format(path=path)))
    text, result = written(tmp_path / "tree", FIXTURES["partial"][0], slots, shares="alpha = 60, beta = 40", edit=edit)
    if message is not None:
        # The entry's message starts with an absolute path, on the machine devagent ran on.
        assert [entry.message.startswith(path) for entry in result.document.actuals.report] == [True, True]
    t = tree(text)
    # Every figure of this issue reads the page's one reason: no share, no gap, no list and no month.
    assert {kind: texts(t, kind) for kind in KINDS} == {
        "coverage": [reason], "effort": [reason, reason], "token": [reason, reason], "attention": [reason, reason],
        "effort-gap": [], "issue-actuals": [], "actuals-unseen": [], "finished-unseen": [], "finished-undated": [],
        "shares-incomplete": []}
    assert all("%" not in fig for kind in KINDS for fig in texts(t, kind))
    # The reason is once at the top, under the line that says what the page is made from.
    assert text_of(t, by_id(t, "plans-only")) == "plans and estimates only"
    assert texts(t, "coverage", by_id(t, "coverage")) == [reason]
    assert by_id(t, "coverage") == by_id(t, "plans-only") + 1
    assert [note for note in notes(t) if note in NOTES] == []
    # The thief says why it acts on the backlog; the message, and its path, are nowhere.
    assert priorities(t, "alpha") == ("7 points, backlog basis",
                                      f"{BACKLOG_SOURCE}; effort share not shown ({reason.removeprefix('no data: ')})")
    assert path_form_hits(text) == []
    assert "actuals.json" not in text and str(tmp_path) not in text and tmp_path.as_posix() not in text


def test_new_figures_have_kind_and_source(tmp_path):
    from gantry.views.strategic import FIGURE_KINDS

    pages = [tree(page_of(tmp_path, name, shares="alpha = 60, beta = 40, gamma = 0")[0])
             for name in ("complete", "partial")]
    for kind in KINDS:
        assert kind in FIGURE_KINDS
        found = [(t, fig) for t in pages for fig in page_figures(t, kind)]
        assert found, kind
        for t, fig in found:
            attrs = t.elements[fig]["attrs"]
            assert attrs["data-source"] == (GAP_SOURCE if kind == "effort-gap" else ACTUALS_SOURCE), kind
            assert "data-unestimated" not in attrs, kind
            # Its visible source follows it, after the list row's link when it holds one.
            after = fig + 1 + len(find(t, None, within=fig))
            assert t.elements[after]["classes"] == ["source"], kind
            assert text_of(t, after) == attrs["data-source"], kind


@pytest.mark.verifies("gantry:FR-16")
def test_attention_on_page(tmp_path):
    sites = {
        "alpha": done("Issue-1", "Issue-2", "Issue-3"), "beta": done("Issue-1", "Issue-2", "Issue-3"),
        # Three finished without actuals (rows and no session, no object, a done leaf with no id), one
        # finished and seen with no finish row, and an open leaf.
        "gamma": leaves(("x", "Issue-1"), ("x", "Issue-2"), ("x", "Issue-3"), ("x", None), (" ", "Issue-4")),
    }
    slots = {
        # 1 h and 2 h closed in December; half an hour closed the day before it.
        ("alpha", "Issue-1"): spent(3600, event("2025-12-01T00:00:00Z", "closed")),
        ("alpha", "Issue-2"): spent(7200, event("2025-12-31 23:59", "closed")),
        ("alpha", "Issue-3"): spent(1800, event("2025-11-30T23:59:59Z", "closed")),
        # 1 h, 1 h and 2 h closed in January, the last on the as-of day.
        ("beta", "Issue-1"): spent(3600, event("2026-01-02", "closed")),
        ("beta", "Issue-2"): spent(3600, event("2026-01-05", "closed")),
        ("beta", "Issue-3"): spent(7200, event("2026-01-20", "closed")),
        ("gamma", "Issue-1"): unseen_slot(events=(IN_DECEMBER,)),
        ("gamma", "Issue-3"): spent(3600, event(INSIDE)),
    }
    text, _ = written(tmp_path, sites, slots)
    t = tree(text)
    alpha, beta, gamma = (shown_in(t, site) for site in sites)
    # Six rows, oldest first; the as-of month's runs to the as-of date. 3 h over two issues is 1.5.
    assert alpha["attention"] == ["2025-08: none", "2025-09: none", "2025-10: none",
                                  "2025-11: 0.5 h per finished issue (1 issue)",
                                  "2025-12: 1.5 h per finished issue (2 issues)", "2026-01 to 2026-01-20: none"]
    # 4 h over three issues, to one decimal.
    assert beta["attention"] == [*NONE_TO_DECEMBER, "2026-01 to 2026-01-20: 1.3 h per finished issue (3 issues)"]
    # Both counts are shown beside the rows, a 0 too.
    for found in (alpha, beta):
        assert (found["finished-unseen"], found["finished-undated"]) == (
            ["0 finished without actuals"], ["0 finished without a finish date"])
    assert gamma["attention"] == ALL_NONE
    assert (gamma["finished-unseen"], gamma["finished-undated"]) == (
        ["3 finished without actuals"], ["1 finished without a finish date"])
    # The rows are a list's items.
    rows = page_figures(t, "attention", panel_of(t, "alpha"))
    assert len(rows) == 6 and all(t.elements[t.elements[row]["parent"]]["tag"] == "li" for row in rows)


def test_nothing_attached_shows_no_effort(tmp_path):
    """A model the build attached no effort to (the model's fail-safe default) renders as a page
    made from plans alone: no figure of this issue, and nothing of them in the data block."""
    from gantry.strategic import strategic_model
    from gantry.views.strategic import index_slots, render_strategic
    from test_strategic import allocation

    folder = tmp_path / "complete"
    folder.mkdir()
    (folder / "portfolio.md").write_bytes(allocation("alpha = 70, beta = 20, gamma = 10").encode("utf-8"))
    result = built(folder, *FIXTURES["complete"], as_of="2026-01-20", portfolio_file='"portfolio.md"')
    model = strategic_model(result)
    text = render_strategic(result, model, week_link=None)
    t = tree(text)
    assert {kind: texts(t, kind) for kind in KINDS} == {kind: [] for kind in KINDS}
    assert text_of(t, by_id(t, "plans-only")) == "plans and estimates only"
    assert text_of(t, by_id(t, "coverage")) == "" and [note for note in notes(t) if note in NOTES] == []
    data = assert_page_safe(text, [])
    assert data["actuals"] is None and effort_of(data) == {"alpha": None, "beta": None, "gamma": None}
    # The headline is the backlog one, though the document's actuals would make effort share complete.
    assert actuals.effort_summary(result, DAY, 4).complete is True
    assert "backlog share 17%, includes 1 unestimated leaf (backlog share, not effort)" in index_slots(model)["headline"]


def half_up(x):
    return math.floor(x + 0.5)


def one_decimal(x):
    """Half up to one decimal, a whole number bare: 1.5, 2, 0."""
    return f"{half_up(x * 10) / 10:g}"


def assert_data_matches_figures(text):
    """Each `actuals` and `effort` field of a strategic page's data block says what the page's
    figures show: a number where a figure shows one (rounded here as the page rounds it), None
    where a figure reads a reason, and a row per list item."""
    t, data = tree(text), page_data(text)
    found = data["actuals"]
    weeks, read = found["window_weeks"], found["state"] == "read"
    (coverage,) = texts(t, "coverage")
    if read:
        assert found["no_data"] is None and f"hosts: {', '.join(found['hosts'])};" in coverage
    else:
        assert coverage == found["no_data"] and found["complete"] is False
        assert (found["hosts"], found["generated_at"]) == ([], None)  # the line names no host and no time
    assert texts(t, "shares-incomplete") == ([] if not found["incomplete_sites"] else [
        f"shares incomplete: {found['incomplete_sites']} sites have time not seen here, so every share's total "
        "misses it".replace("1 sites have", "1 site has")])
    marked = bool(found["incomplete_sites"])
    built = [entry for entry in data["panels"] if entry["status"] == "built"]
    assert built and all(entry["effort"] is None for entry in data["panels"] if entry["status"] != "built")
    for entry in built:
        effort, shown = entry["effort"], shown_in(t, entry["site"])
        assert (effort["state"] is None) == (not read), entry["site"]
        for kind, field, label in (("effort", "effort_share", "operator time"), ("token", "token_share", "tokens")):
            (fig,) = shown[kind]
            if effort[field] is None:
                assert fig.startswith("no data: "), fig
            else:
                assert fig.startswith(f"{label}, last {weeks} weeks: {half_up(effort[field])}%"), fig
                assert fig.endswith(", incomplete") == marked, fig
        gap = shown.get("effort-gap", [])
        assert (effort["effort_gap"] is None) == (gap == []), entry["site"]
        if gap:
            assert gap[0].startswith(f"effort gap {half_up(effort['effort_gap'])} points against intended "), gap
            assert gap[0].endswith(", incomplete") == marked
        # The list: a row per window issue, with its figures or without.
        rows = shown.get("issue-actuals", [])
        assert len(rows) == len(effort["issues"]), entry["site"]
        for row, issue in zip(rows, effort["issues"]):
            if issue["seen"]:
                assert row == (f"{issue['issue']}: {half_up(issue['tokens']):,} tokens, agent "
                               f"{one_decimal(issue['agent_hours'])} h, operator {one_decimal(issue['operator_hours'])} h")
            else:
                assert row == f"{issue['issue']}: no actuals here"
                assert (issue["tokens"], issue["agent_hours"], issue["operator_hours"]) == (None, None, None)
        assert effort["unseen"] == sum(not issue["seen"] for issue in effort["issues"])
        unseen = shown.get("actuals-unseen", [])
        assert (unseen != []) == (effort["state"] == "partial"), entry["site"]
        if unseen:
            assert re.match(r"(\d+) issues? worked ", unseen[0]).group(1) == str(effort["unseen"])
        # Attention: a row per month and both counts, or the one reason.
        attention = effort["attention"]
        if attention is None:
            assert len(shown["attention"]) == 1 and shown["attention"][0].startswith("no data: ")
            assert "finished-unseen" not in shown and "finished-undated" not in shown
            continue
        assert len(shown["attention"]) == len(attention["months"]) == 6
        for row, month in zip(shown["attention"], attention["months"]):
            assert row.startswith(month["month"]) and (" to " in row) == month["partial"]
            if month["count"]:
                assert row.endswith(f": {one_decimal(month['hours'])} h per finished issue "
                                    f"({month['count']} issue{'s' if month['count'] != 1 else ''})"), row
            else:
                assert row.endswith(": none") and month["hours"] is None
        assert shown["finished-unseen"] == [f"{attention['finished_unseen']} finished without actuals"]
        assert shown["finished-undated"] == [f"{attention['finished_undated']} finished without a finish date"]
    # The gap basis is the one the thief's figure names.
    assert all(priorities(t, entry["site"])[0].endswith(f"{found['gap_basis']} basis") for entry in built
               if not priorities(t, entry["site"])[0].startswith("no data: "))
    return data


def test_effort_data_matches_figures(tmp_path):
    shares = "alpha = 60, beta = 40"
    states = set()
    for name in ("complete", "partial", "no_sessions", "no_objects", "no_events", "zero_time", "zero_tokens"):
        data = assert_data_matches_figures(page_of(tmp_path, name, shares=shares)[0])
        assert data["actuals"]["state"] == "read", name
        states.update(effort["state"] for effort in effort_of(data).values())
    assert states == set(actuals.STATES)
    # A page with no actuals to show, and one whose figures hold months with issues.
    stale = hp.ACTUALS_STALE.format(path="devagent-home/actuals.json")
    data = assert_data_matches_figures(
        page_of(tmp_path, "whole", shares="alpha = 100", edit=lambda doc: hp.unavailable(doc, stale))[0])
    assert data["actuals"]["state"] == "no_data"
    sites = {"alpha": done("Issue-1", "Issue-2"), "beta": ONE}
    slots = {("alpha", "Issue-1"): spent(3600, IN_DECEMBER),
             ("alpha", "Issue-2"): spent(9000, event(INSIDE, "closed")), **BETA}
    data = assert_data_matches_figures(written(tmp_path / "months", sites, slots, shares=shares)[0])
    assert [m["count"] for m in effort_of(data)["alpha"]["attention"]["months"]] == [0, 0, 0, 0, 1, 1]


# --- page safety and sample mode (AC10, AC12) -------------------------------------------------


def written_pages(folder):
    """{page path under `folder`/out: its text} of every page written there."""
    pages = {path: data.decode("utf-8") for path, data in written_bytes(folder / "out").items()
             if path.endswith(".html")}
    assert {"strategic.html", "index.html", "sites/alpha.html"} <= set(pages)
    return pages


@pytest.mark.verifies("gantry:QA-5")
def test_actuals_hostile(tmp_path):
    h = HOSTILE
    # Hostile ids on two leaves worked in the window, one seen: each reaches a list row's link, its
    # href and the data block. The hosts are shown; a session's cwd_slug and an event's source are not
    # kept by the reader, and an issue id only the actuals hold is no leaf's.
    sites = {"alpha": wbs(h[1], h[6], "Issue-3"), "beta": ONE}
    slots = {
        ("alpha", h[1]): hp.slot(sessions=((h[0], h[2], "0b7c2f1e-5d1a-4c55-9a43-3f1d2e8b9c10"),),
                                 time=(3600, 7200), tokens=1234567.5, events=((INSIDE, "step_done", h[4]),)),
        ("alpha", h[6]): unseen_slot(events=((INSIDE, "step_done", h[4]),)),
        ("alpha", h[10]): seen_slot(3600, 1000, host=h[3]),
        **BETA,
    }
    shown, hidden = [h[0], h[3], h[1], h[6]], ["gantrypwn(3)", "gantrypwn(5)", "gantrypwn(8)"]
    text, result = written(tmp_path / "hostile", sites, slots, shares="alpha = 60, beta = 40")
    # The document holds each planted value: the reader read them, and kept only what a page may use.
    document = (tmp_path / "hostile" / "portfolio.json").read_bytes().decode("utf-8")
    assert all(marker in document for marker in hidden)
    assert [issue for _, issue in result.document.actuals.issues] == [h[1], h[6], h[10], "Issue-1"]
    data = assert_page_safe(text, shown)
    assert_no_external_resources(text)
    t = tree(text)
    # The hosts, sorted by code point, as text: escaped where the page writes them.
    assert texts(t, "coverage") == [COVERAGE.format(hosts=f"{h[3]}, {h[0]}, h1")]
    assert data["actuals"]["hosts"] == [h[3], h[0], "h1"]
    # The list: the ids as the link's text, each href percent-encoded and landing on the leaf.
    assert shown_in(t, "alpha")["issue-actuals"] == [f"{h[1]}: 1,234,568 tokens, agent 2 h, operator 1 h",
                                                     f"{h[6]}: no actuals here"]
    links = [link for row in page_figures(t, "issue-actuals", panel_of(t, "alpha")) for link in find(t, "a", within=row)]
    hrefs = [t.elements[link]["attrs"]["href"] for link in links]
    assert [text_of(t, link) for link in links] == [h[1], h[6]]
    assert hrefs == ["sites/alpha.html#leaf-%3C%2Fscript%3E%3Cscript%3Egantrypwn%282%29%3C%2Fscript%3E",
                     "sites/alpha.html#leaf-a%E2%80%A8b%E2%80%A9gantrypwn%287%29"]
    assert all(lands(tmp_path / "hostile" / "out", "strategic.html", href) for href in hrefs)
    assert [(i["issue"], i["key"], i["seen"]) for i in effort_of(data)["alpha"]["issues"]] == [
        (h[1], h[1], True), (h[6], h[6], False)]
    # What the reader drops, and the id no leaf holds, are on no page of the build and in no data block.
    for name, page in written_pages(tmp_path / "hostile").items():
        assert [marker for marker in hidden if marker in page] == [], name
        assert_page_safe(page, [])

    # devagent's message: the actuals file's absolute path, then free text. It makes the page's one
    # reason and is nowhere, in either of the forms a message with no cause can take.
    path = actuals_path(tmp_path)
    for name, message, reason in (
        ("reworded", f"{path} {h[5]} gantrypwn(9)", "no data: actuals unreadable"),
        ("detail", hp.ACTUALS_UNUSABLE.format(path=path, detail=f"{h[0]} gantrypwn(9)"), "no data: actuals invalid"),
    ):
        text, result = written(tmp_path / name, sites, slots, shares="alpha = 60, beta = 40",
                               edit=lambda doc: hp.unavailable(doc, message))
        assert [entry.message for entry in result.document.actuals.report] == [message, message]
        assert_page_safe(text, [])
        assert_no_external_resources(text)
        assert texts(tree(text), "coverage") == [reason]
        for file, page in written_pages(tmp_path / name).items():
            assert "gantrypwn(9)" not in page and "actuals.json" not in page and str(tmp_path) not in page, file
            assert [marker for marker in hidden if marker in page] == [], file
            assert path_form_hits(page) == [], file


def without_week_dates(text):
    """A strategic page's text without the one legitimate use of the week of 2026-01-12 (#234): a
    weekly row's label and its data entry's Monday. That week's Monday is the actuals' generation
    date, so a leak of that date anywhere else on the page is still found."""
    return text.replace("week of 2026-01-12", "").replace('"monday":"2026-01-12"', "")


def without_weeks(text):
    """A strategic page's text without its weekly rows (#234): its HTML with the blocks taken out,
    then its data block without `pace` and `pace_all`. A week's Monday is a date of its own, which
    can be the actuals' generation date. The one look-back link that stands in the place of a block
    the page does not draw (#300) goes with the blocks: the rows of a drawn block carry the links."""
    data = page_data(text)
    for entry in data["panels"]:
        entry.pop("pace")
    data.pop("pace_all")
    html = text.split('<script type="application/json" id="gantry-data">')[0]
    html = re.sub(r'<div class="pace">.*?</div>|<section id="pace-all" class="effort">.*?</section>'
                  r'|<p class="label"><a href="look-back-week-[^"]*">Look-back of the newest finished week</a></p>',
                  "", html, flags=re.DOTALL)
    return html + json.dumps(data)


def test_sample_mode_leaves_the_time_out(tmp_path):
    from sample_roles import BUSY
    from test_strategic import samples

    def with_a_seen_issue(doc):
        """The sample document as devagent writes it with a usable actuals file: one issue seen, the
        in-progress leaf of the busy site, and no entry about the file."""
        doc["parse_report"] = [entry for entry in doc["parse_report"] if entry["kind"] != hp.ACTUALS_KIND]
        return hp.with_actuals(doc, {(BUSY, "Issue-6"): seen_slot(3600, 400)})

    def coverage_and_time(copy, **kwargs):
        """(the coverage text, the data block's time, whether the run was in sample mode, the page) of
        a build of `copy`; `kwargs` are build_all's."""
        result, _, error = write_all(build_all(load_config(copy / "gantry.sample.toml"), **kwargs))
        assert error is None and result.strategic_error is None
        text = (copy / "out" / "strategic.html").read_bytes().decode("utf-8")
        (coverage,) = texts(tree(text), "coverage")
        return coverage, page_data(text)["actuals"]["generated_at"], result.sample_mode, text

    copy = samples(tmp_path)
    hp.rewrite_document(copy, with_a_seen_issue)
    no_time = ("actuals covering sessions from hosts: h1; only sessions whose archives reached this build machine "
               "are counted; only issues that are leaves of a built site count")
    # In sample mode the time is in neither the coverage text nor the data block, nor anywhere on the page.
    coverage, time, sample, text = coverage_and_time(copy, samples=copy)
    assert (coverage, time, sample) == (no_time, None, True)
    assert "2026-01-12" not in without_week_dates(text)
    # The same copy outside sample mode names it, as the stamp names the document's.
    coverage, time, sample, text = coverage_and_time(copy)
    assert (coverage, time, sample) == (COVERAGE.format(hosts="h1"), "2026-01-12T09:00:00Z", False)
    # Seen slots in a document that names no actuals time: the same text as in sample mode, and no refusal.
    text, result = page_of(tmp_path, "whole", edit=lambda doc: {**doc, "actuals": None})
    assert result.sample_mode is False and result.document.actuals.generated_at is None
    assert texts(tree(text), "coverage") == [no_time]
    assert page_data(text)["actuals"]["generated_at"] is None and page_data(text)["actuals"]["state"] == "read"


# --- the demo (AC9, AC11) -----------------------------------------------------------------------
# The sample installation as of 2026-01-20. Every literal is hand-derived from samples/.

OVERLAP_NOTE = "Groups overlap when a site serves several requirements, so group sums do not add up to the total."
DEMO_BACKLOG = {BUSY: "backlog share, not effort: 24%, includes 1 unestimated leaf",
                OWN_UNIT: "backlog share, not effort: 23%, includes 5 unestimated leaves",
                UNESTIMATED: "backlog share, not effort: 6%, includes 5 unestimated leaves",
                SMALL: "backlog share, not effort: 47%, includes 2 unestimated leaves"}


def demo_pages(tmp_path, monkeypatch, actuals=True):
    """(index.html's tree, strategic.html's tree, strategic.html's text) of the demo: `gantry build`
    in sample mode on a samples copy holding the sample document, with or without its actuals."""
    code, out, _, stderr = demo_build(tmp_path, monkeypatch, copy=copy_samples(tmp_path, actuals=actuals))
    assert code == 0, stderr
    text = (out / "strategic.html").read_bytes().decode("utf-8")
    return tree((out / "index.html").read_bytes().decode("utf-8")), tree(text), text


def headline_of(index):
    """(text, attributes) of the index's headline figure."""
    (fig,) = page_figures(index, "headline", by_id(index, "headline"))
    return text_of(index, fig), index.elements[fig]["attrs"]


def test_coverage_line():
    # The look-back page (#299) names its own hosts with it.
    when = datetime(2026, 1, 12, 4, tzinfo=timezone(timedelta(hours=-5)))
    count = "; only issues that are leaves of a built site count"
    assert coverage_line(("h1", "h2"), when, count) == COVERAGE.format(hosts="h1, h2")
    assert coverage_line(["h1"], None, count) == COVERAGE.format(hosts="h1").replace(" as of 2026-01-12 09:00 UTC,", "")
    assert coverage_line(["h1"], None, "; so").endswith(" are counted; so")
    with pytest.raises(ValueError, match="timezone-aware"):
        coverage_line(["h1"], datetime(2026, 1, 12), count)


DEMO_COVERAGE = ("actuals covering sessions from hosts: gannet, tern; only sessions whose archives reached this "
                 "build machine are counted; only issues that are leaves of a built site count")
DEMO_GAP_SOURCE = "the portfolio JSON's actuals and the portfolio file, allocation from 2026-01-05"
EFFORT_SOURCE = "the panel's effort gap: operator-time share against intended share, from the portfolio JSON's actuals"


def test_demo_effort(tmp_path, monkeypatch):
    """The demo on the committed sample document, which holds samples/actuals/actuals.json's objects:
    effort share is complete. Over the 28 days to 2026-01-20 the operator's 20 h went 9 to harbor,
    6 to orchard and 5 to lighthouse, and the 20,000,000 tokens 11, 5 and 4 million."""
    index, page, text = demo_pages(tmp_path, monkeypatch)
    # harbor (two requirements, so two panels that read alike): two issues worked in the window,
    # 5 h + 4 h; five finished leaves, four with sessions, closed in September (2 h), October
    # (1.5 h and 3.5 h) and January (5 h), and one that has rows and no session.
    harbor = {
        "effort": ["operator time, last 4 weeks: 45%"], "token": ["tokens, last 4 weeks: 55%"],
        "effort-gap": ["effort gap 5 points against intended 50% rescaled over built sites"],
        "issue-actuals": ["Issue-5: 6,000,000 tokens, agent 9 h, operator 5 h",
                          "Issue-6: 5,000,000 tokens, agent 7 h, operator 4 h"],
        "attention": ["2025-08: none", "2025-09: 2 h per finished issue (1 issue)",
                      "2025-10: 2.5 h per finished issue (2 issues)", "2025-11: none", "2025-12: none",
                      "2026-01 to 2026-01-20: 5 h per finished issue (1 issue)"],
        "finished-unseen": ["1 finished without actuals"], "finished-undated": ["0 finished without a finish date"]}
    panels = [li for name, li in strategic_panels(page) if name == BUSY]
    assert len(panels) == 2
    for li in panels:
        assert {kind: found for kind in KINDS if (found := texts(page, kind, li))} == harbor
    # orchard (one requirement): its in-progress issue worked in the window; six finished leaves, three
    # closed in three of the months at 2 h, 3 h and 4 h and three closed before them (#40), in no row.
    assert shown_in(page, OWN_UNIT) == {
        "effort": ["operator time, last 4 weeks: 30%"], "token": ["tokens, last 4 weeks: 25%"],
        "effort-gap": ["effort gap 0 points against intended 30% rescaled over built sites"],
        "issue-actuals": ["Issue-4: 5,000,000 tokens, agent 10 h, operator 6 h"],
        "attention": ["2025-08: 2 h per finished issue (1 issue)", "2025-09: 3 h per finished issue (1 issue)",
                      "2025-10: 4 h per finished issue (1 issue)", "2025-11: none", "2025-12: none",
                      "2026-01 to 2026-01-20: none"],
        "finished-unseen": ["0 finished without actuals"], "finished-undated": ["0 finished without a finish date"]}
    # quarry (a share, no requirement): its objects' only rows are `opened`, so no row places their
    # time: a share of 0, said so, and six empty months. One finished issue has sessions and no
    # finish date; the other two have no object.
    assert shown_in(page, UNESTIMATED) == {
        "effort": ["operator time, last 4 weeks: 0%, no recorded work in the last 4 weeks"],
        "token": ["tokens, last 4 weeks: 0%, no recorded work in the last 4 weeks"],
        "effort-gap": ["effort gap 20 points against intended 20% rescaled over built sites"],
        "attention": ALL_NONE,
        "finished-unseen": ["2 finished without actuals"], "finished-undated": ["1 finished without a finish date"]}
    # lighthouse (no share): one issue worked in the window, so a share and no gap; none of its four
    # finished leaves has an object.
    assert shown_in(page, SMALL) == {
        "effort": ["operator time, last 4 weeks: 25%"], "token": ["tokens, last 4 weeks: 20%"],
        "issue-actuals": ["Issue-9: 4,000,000 tokens, agent 8 h, operator 5 h"],
        "attention": ALL_NONE,
        "finished-unseen": ["4 finished without actuals"], "finished-undated": ["0 finished without a finish date"]}
    # Complete: nothing is marked incomplete or partial, and no site counts issues without actuals here.
    assert [fig for kind in KINDS for fig in texts(page, kind) if "incomplete" in fig or "partial" in fig] == []
    assert texts(page, "shares-incomplete") == [] and texts(page, "actuals-unseen") == []
    assert text_of(page, by_id(page, "shares-incomplete")) == ""
    # The top line is the coverage, with both hosts and (in sample mode) no time; nothing says plans only.
    assert texts(page, "coverage") == [DEMO_COVERAGE]
    assert text_of(page, by_id(page, "plans-only")) == ""
    assert notes(page) == [OVERLAP_NOTE, *NOTES]
    # Each backlog share keeps its label beside the effort share.
    for site, backlog in DEMO_BACKLOG.items():
        assert texts(page, "backlog", panel_of(page, site)) == [backlog], site
    # The headline and the thief act on the effort gap: quarry's 20 points is the largest.
    headline, attrs = headline_of(index)
    assert headline == ("Largest share gap: quarry, intended 20%, operator-time share 0% "
                        "(operator-time share, last 4 weeks)")
    assert (attrs["data-unestimated"], attrs["data-source"]) == ("0", DEMO_GAP_SOURCE)
    assert [priorities(page, site) for site in (BUSY, OWN_UNIT, UNESTIMATED)] == [
        ("5 points, effort basis", EFFORT_SOURCE), ("0 points, effort basis", EFFORT_SOURCE),
        ("20 points, effort basis", EFFORT_SOURCE)]
    # Every issue row lands on its leaf on the site's page.
    out = tmp_path / "samples" / "out"
    rows = [t for site in (BUSY, OWN_UNIT, SMALL) for t in page_figures(page, "issue-actuals", panel_of(page, site))]
    hrefs = [page.elements[a]["attrs"]["href"] for row in rows for a in find(page, "a", within=row)]
    assert hrefs == ["sites/harbor.html#leaf-Issue-5", "sites/harbor.html#leaf-Issue-6",
                     "sites/orchard.html#leaf-Issue-4", "sites/lighthouse.html#leaf-Issue-9"]
    assert all(lands(out, "strategic.html", href) for href in hrefs)
    # The count line and the data block say the same of the whole page; the time is nowhere.
    assert effort_line(out / "strategic.html") == (
        "actuals: read; hosts covered: 2; effort share complete: yes; built sites: complete 3, partial 0, "
        "no sessions in the window 0, no actuals 0, no recorded work 1, event history not read 0")
    data = page_data(text)["actuals"]
    assert [data[key] for key in ("state", "no_data", "complete", "hosts", "gap_basis", "generated_at")] == [
        "read", None, True, ["gannet", "tern"], "effort", None]
    assert "2026-01-12" not in without_week_dates(text) and "UTC" not in text
    assert_data_matches_figures(text)


def test_without_actuals_demo_keeps_23_lines(tmp_path, monkeypatch):
    """The demo on the sample document without actuals (the sample tool's --without-actuals) is the
    page made from plans and estimates alone: #23's lines, unchanged, beside the reason."""
    index, page, text = demo_pages(tmp_path, monkeypatch, actuals=False)
    reason = "no data: actuals missing"
    assert text_of(page, by_id(page, "plans-only")) == "plans and estimates only"
    assert texts(page, "coverage") == texts(page, "coverage", by_id(page, "coverage")) == [reason]
    headline, attrs = headline_of(index)
    assert headline == ("Largest share gap: harbor, intended 50%, backlog share 24%, includes 1 unestimated leaf "
                        "(backlog share, not effort)")
    assert attrs["data-unestimated"] == "1"
    assert attrs["data-source"] == "computed from open work and the portfolio file, allocation from 2026-01-05"
    for site, backlog in DEMO_BACKLOG.items():
        assert texts(page, "backlog", panel_of(page, site)) == [backlog], site
        # The reason stands for each built panel's two shares and its attention; nothing else says effort.
        assert shown_in(page, site) == {"effort": [reason], "token": [reason], "attention": [reason]}, site
    assert notes(page) == [OVERLAP_NOTE]
    assert priorities(page, BUSY) == ("26 points, backlog basis", f"{BACKLOG_SOURCE}; effort share not shown "
                                                                  "(actuals missing)")
    data = page_data(text)["actuals"]
    assert (data["state"], data["no_data"], data["complete"], data["hosts"], data["gap_basis"]) == (
        "no_data", reason, False, [], "backlog")
    # devagent's message names its home's actuals file; the committed form of that path is on no page.
    assert "actuals.json" not in text


def test_effort_problems_name_what_a_demo_lost(tmp_path, monkeypatch):
    """helpers_demo.effort_problems is the guard the demo's clone runs hold their pages to: it finds
    nothing on the demo with the sample actuals, and names each loss on the one without."""
    from helpers_demo import EFFORT_COVERAGE, effort_problems

    code, out, _, stderr = demo_build(tmp_path / "with", monkeypatch)
    assert code == 0, stderr
    assert effort_problems(written_bytes(out)) == []
    assert DEMO_COVERAGE.startswith(EFFORT_COVERAGE)
    code, out, _, stderr = demo_build(tmp_path / "without", monkeypatch,
                                      copy=copy_samples(tmp_path / "without", actuals=False))
    assert code == 0, stderr
    lost = ["strategic.html: no coverage line naming the sample hosts", "strategic.html: says `no data: actuals`",
            "index.html: the headline does not name the effort gap"]
    assert effort_problems(written_bytes(out)) == lost
    # A folder with neither page lacks both.
    assert effort_problems({}) == [lost[0], lost[2]]


def test_demo_repeatable_on_fresh_documents(tmp_path, monkeypatch):
    """Each run of the sample tool stamps the actuals copy with its own time, so two sample documents
    differ there; in sample mode no page shows the time, so the demo's pages do not."""
    checkout = hd.require_devagent()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    made = []
    for name, at in (("earlier", now - timedelta(hours=3)), ("now", now)):
        copy = copy_samples(tmp_path / name, document=False)
        doc = json.loads(sp.make_sample(checkout, copy, now=at).read_bytes().decode("utf-8"))
        assert [entry for entry in doc["parse_report"] if entry["kind"] == hp.ACTUALS_KIND] == []
        code, out, _, stderr = demo_build(tmp_path / name, monkeypatch, copy=copy)
        assert code == 0, stderr
        made.append((doc["actuals"]["generated_at"], written_bytes(out)))
    (first_at, first), (second_at, second) = made
    assert first_at == (now - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert second_at == now.strftime("%Y-%m-%dT%H:%M:%SZ") and first_at != second_at
    assert first["strategic.html"] == second["strategic.html"] and first["index.html"] == second["index.html"]
    # with daily.html (#34), rtm.html and rtm.csv (#73), lanes.html (#288) and five look-backs (#300)
    assert first == second and len(first) == 17
    # The pages show the effort figures, and they are the committed document's pages, byte for byte.
    assert texts(tree(first["strategic.html"].decode("utf-8")), "coverage") == [DEMO_COVERAGE]
    code, out, _, stderr = demo_build(tmp_path / "committed", monkeypatch)
    assert code == 0, stderr
    assert written_bytes(out) == first
