"""One week worked out from the records (#298): gantry/look_back.py, from constructed documents.

In order: the week and the finish time, the counts and the reasons for no figures. Every input goes
through the portfolio reader (account), and the default week is Monday to Monday in a -05:00 zone.
docs/look-back.md states the rules.
"""

import json
from datetime import datetime, timedelta, timezone

import pytest

import helpers_portfolio as hp
from gantry import actuals
from gantry.look_back import look_back
from gantry.portfolio_json import map_document

EST = timezone(timedelta(hours=-5))
START, END = datetime(2026, 11, 9, tzinfo=EST), datetime(2026, 11, 16, tzinfo=EST)
AFTER = datetime(2026, 12, 1, tzinfo=timezone.utc)  # the reference time of a week long over
SECOND = timedelta(seconds=1)


def utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc)


def stamp(when):
    """A time as devagent writes a merge's: UTC, whole seconds, `Z`."""
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ev(at, event, *more):
    """An event row; `more` is its step and its revision."""
    return (at, event, "source", *more)


def merged(when):
    return ev(when if isinstance(when, str) else stamp(when), "mr_merged")


def closed(day):
    return ev(day, "closed")


def work(*events, hosts=("h1",), spans=hp.ABSENT, **more):
    """A slot with these event rows and one session on each of `hosts`."""
    return hp.slot(events=events, sessions=tuple((host, "-work", f"id-{n}") for n, host in enumerate(hosts)),
                   spans=spans, **more)


def written(sites):
    """The document of `sites`, {site: (glyph, issue or None, slot or None) rows}, one leaf per row."""
    doc = hp.document(*(
        hp.project(name, *(hp.node(f"Title of {issue}", glyph=glyph, **({} if issue is None else {"issue": issue}))
                           for glyph, issue, _ in rows)) for name, rows in sites.items()))
    slots = {(name, issue): slot for name, rows in sites.items() for _, issue, slot in rows if slot is not None}
    return hp.with_actuals(doc, slots)


def of_document(doc, start=START, end=END, reference=AFTER):
    read = map_document(doc)
    return look_back({p.name: p.data for p in read.projects}, read.actuals, start, end, reference)


def account(sites, start=START, end=END, reference=AFTER):
    """look_back over `sites` (written); a list of rows is the site `alpha`'s."""
    return of_document(written(sites if isinstance(sites, dict) else {"alpha": sites}), start, end, reference)


def ids(issues):
    return [issue.issue for issue in issues]


def one(*events, start=START, end=END, reference=AFTER, **more):
    """The one finished issue of a week whose document holds just it, or None when it is not in the week."""
    got = account([("x", "Issue-1", work(*events, **more))], start, end, reference).week.issues
    return got[0] if got else None


# --- the week and the finish time -------------------------------------------------------------

DAY = "2026-11-11"
END_OF_DAY = utc(2026, 11, 11, 23, 59, 59)


@pytest.mark.parametrize("events, finish, day_only", [
    ([closed(DAY), merged("2026-11-11T14:00:00Z")], utc(2026, 11, 11, 14), False),
    ([closed(DAY), merged("2026-11-11T14:00:00Z"), merged("2026-11-11T09:00:00Z")], utc(2026, 11, 11, 14), False),
    # A merge wins over a later row of the day; a merge on another day is not used.
    ([closed(DAY), merged("2026-11-11T14:00:00Z"), ev("2026-11-11T20:00:00Z", "step_done")],
     utc(2026, 11, 11, 14), False),
    ([merged("2026-11-10T14:00:00Z"), closed(DAY)], END_OF_DAY, True),
    ([merged("2026-11-10T14:00:00Z"), closed(DAY), ev("2026-11-11T08:00:00Z", "step_done"),
      ev("2026-11-11T09:30:00Z", "step_note")], utc(2026, 11, 11, 9, 30), False),
    ([closed(DAY)], END_OF_DAY, True),
    ([closed("2026-11-10"), closed(DAY)], END_OF_DAY, True),  # the latest `closed` row
    ([merged("2026-11-10T14:00:00Z"), merged("2026-11-12T14:00:00Z")], utc(2026, 11, 12, 14), False),  # none closed
    ([ev("2026-11-11T16:00:00Z", "closed")], utc(2026, 11, 11, 16), False),
    # 20:00 at -05:00 is the next UTC date, so it says nothing of this one.
    ([closed(DAY), ev("2026-11-11T20:00:00-05:00", "step_done")], END_OF_DAY, True),
    ([closed(DAY), ev("2026-11-10T20:00:00-05:00", "step_done")], utc(2026, 11, 11, 1), False),
    # The same for a merge: the day is matched in UTC.
    ([closed(DAY), merged("2026-11-10T22:00:00-05:00")], utc(2026, 11, 11, 3), False),
    ([closed(DAY), ev("2026-11-11T25:00:00Z", "mr_merged")], END_OF_DAY, True),  # an unreadable time, a good date
    ([closed(DAY), ev(DAY, "log")], END_OF_DAY, True),
    ([closed(DAY), ev("2026-11-11 10:15", "step_done")], utc(2026, 11, 11, 10, 15), False),  # no zone is UTC
])
def test_finish_time(events, finish, day_only):
    for rows in (events, events[::-1]):
        got = one(*rows)
        assert (got.finish, got.day_only) == (finish, day_only)


def test_week_edges():
    assert one(closed("2026-11-16"), merged(END - SECOND)).finish == END - SECOND
    assert one(closed("2026-11-16"), merged(END)) is None
    assert one(closed("2026-11-09"), merged(START)).finish == START
    assert one(closed("2026-11-09"), merged(START - SECOND)) is None


def test_utc_date_across_the_local_week_end():
    # 2026-11-16 begins in UTC five hours before the week ends.
    assert one(closed("2026-11-16"), merged("2026-11-16T03:00:00Z")).finish == utc(2026, 11, 16, 3)
    assert one(closed("2026-11-16")) is None
    later = one(closed("2026-11-16"), start=END, end=END + timedelta(days=7))
    assert (later.finish, later.day_only) == (utc(2026, 11, 16, 23, 59, 59), True)


def test_closed_today_is_in_the_open_week():
    now = utc(2026, 11, 12, 15)
    got = one(closed("2026-11-12"), reference=now)
    assert (got.finish, got.day_only) == (now, True)


def test_open_week():
    now = utc(2026, 11, 12, 15)
    rows = [("x", "Issue-1", work(closed("2026-11-12"), merged(now)))]
    got = account(rows, reference=now)
    assert (got.start, got.end, got.open, ids(got.week.issues)) == (START, now, True, ["Issue-1"])
    # A week that ends at the reference time is over: what finished then is in the next one.
    over = account(rows, end=now, reference=now)
    assert (over.end, over.open, over.week.issues) == (now, False, ())
    following = account(rows, start=now, end=now + timedelta(days=7), reference=now)
    assert (following.open, ids(following.week.issues)) == (True, ["Issue-1"])
    done = account(rows)
    assert (done.end, done.open) == (END, False)
    assert {when.tzinfo for when in (got.start, got.end, done.start, done.end)} == {timezone.utc}


def test_rows_after_the_reference_are_ignored():
    now = utc(2026, 11, 12, 15)

    def counts(*events):
        got = account([("x", "Issue-1", work(*events))], reference=now).week
        return len(got.issues), got.sites[0].day_not_known

    assert counts(merged(now + SECOND)) == (0, 1)
    assert counts(closed("2026-11-13")) == (0, 1)
    assert counts(closed("2026-11-12"), merged(now + SECOND)) == (1, 0)  # closed that day, the merge not yet
    assert counts(closed("2026-11-11"), closed("2026-11-13")) == (1, 0)


def test_two_weeks_hold_each_issue_once():
    week = timedelta(days=7)
    edges = [START, START + week, START + 2 * week]
    now = edges[2] + timedelta(days=2)
    finishes = [edge + n * SECOND for edge in edges for n in range(-2, 3)] + [now]
    slots = [work(closed(stamp(when)[:10]), merged(when)) for when in finishes]
    slots += [work(closed(f"2026-11-{day:02}")) for day in range(8, 26)]
    rows = [("x", f"Issue-{n}", slot) for n, slot in enumerate(slots, 1)]
    held = []
    for start in (edges[0] - week, *edges):
        held += ids(account(rows, start=start, end=start + week, reference=now).week.issues)
    assert len(held) == len(set(held)) == len(rows) == 34


def test_any_length():
    start = datetime(2026, 11, 12, 9, tzinfo=EST)
    hours = one(closed("2026-11-12"), merged(start), start=start, end=start + timedelta(hours=3))
    assert hours.finish == start
    month = account([("x", "Issue-1", work(closed("2026-12-10")))], start, start + timedelta(days=31), utc(2027, 1, 1))
    assert month.end - month.start == timedelta(days=31) and ids(month.week.issues) == ["Issue-1"]


def test_bad_times_are_refused():
    naive = datetime(2026, 11, 9)
    for start, end, reference in ((naive, END, AFTER), (START, naive, AFTER), (START, END, naive)):
        with pytest.raises(ValueError, match="no time zone"):
            account([], start, end, reference)
    for start, end, reference in ((END, START, AFTER), (START, START, AFTER)):
        with pytest.raises(ValueError, match="does not start before it ends"):
            account([], start, end, reference)
    with pytest.raises(ValueError, match="after the reference time"):
        account([], START, END, START - SECOND)


# --- the counts and the reasons ---------------------------------------------------------------

FINISHED = (closed(DAY), merged("2026-11-11T14:00:00Z"))
SEEN = (" ", "Issue-99", work())  # an open leaf whose slot is seen, so the document has actuals


def test_issue_order_and_leaf():
    late, early = (closed("2026-11-12"), merged("2026-11-12T10:00:00Z")), FINISHED
    got = account({"beta": [("x", "Issue-1", work(*late)), ("x", "Issue-3", work(*early)), ("x", "Issue-2", work(*early))],
                   "alpha": [("x", "Issue-1", work(*early))]}).week
    assert [(issue.site, issue.issue) for issue in got.issues] == [
        ("beta", "Issue-3"), ("beta", "Issue-2"), ("alpha", "Issue-1"), ("beta", "Issue-1")]
    assert [(issue.key, issue.title) for issue in got.issues[:1]] == [("Issue-3", "Title of Issue-3")]
    assert [(site.site, site.finished, site.day_not_known, site.reason) for site in got.sites] == [
        ("beta", 3, 0, None), ("alpha", 1, 0, None)]


def test_skipped_is_apart():
    got = account([("-", "Issue-1", work(*FINISHED)), ("-", "Issue-2", work()), ("x", "Issue-3", work(*FINISHED)),
                   (" ", "Issue-4", work(*FINISHED))]).week
    assert (ids(got.issues), ids(got.skipped)) == (["Issue-3"], ["Issue-1"])
    # A skipped leaf is neither finished nor, with no finish day, "day not known"; nor is an open one.
    assert (got.sites[0].finished, got.sites[0].day_not_known) == (1, 0)


def test_day_not_known_is_counted_per_site():
    opened = work(ev("2026-11-10", "opened"))
    got = account({"alpha": [("x", "Issue-1", opened), ("x", "Issue-2", None), ("x", None, None), SEEN,
                             ("x", "Issue-3", work(*FINISHED)), ("x", "Issue-3", None)],
                   "beta": [("x", "Issue-1", None)]}).week
    # An issue on two leaves counts once, at its first.
    assert [(site.site, site.finished, site.day_not_known) for site in got.sites] == [("alpha", 1, 3), ("beta", 0, 1)]


def test_no_actuals_give_the_reason():
    doc = written({"alpha": [("x", "Issue-1", work(*FINISHED))]})
    bare = hp.without_actuals(doc)
    stale = hp.unavailable(hp.with_actuals(written({"alpha": [("x", "Issue-1", None)]}), {}, generated_at=None),
                           hp.ACTUALS_STALE.format(path="actuals.json"))
    unwired = written({"alpha": [("x", "Issue-1", None)]})
    del unwired["actuals"]
    unseen = written({"alpha": [("x", "Issue-1", work(*FINISHED, hosts=()))]})
    for given, reason in ((bare, "no data: actuals missing"), (stale, "no data: actuals stale"),
                          (unwired, actuals.NO_DATA_NONE), (unseen, actuals.NO_DATA_NONE)):
        got = of_document(given)
        assert (got.reason, got.week) == (reason, None)
        assert reason == actuals.no_data_reason(map_document(given).actuals)
    assert got.coverage.generated_at == utc(2026, 1, 12, 9)  # known with no week
    assert of_document(doc).reason is None and of_document(doc).coverage.hosts == ("h1",)


def test_site_with_no_event_history():
    whole = {"alpha": [("x", "Issue-1", work(*FINISHED))], "beta": [("x", "Issue-1", work(*FINISHED))]}
    unread = {**whole, "beta": whole["beta"] + [(" ", "Issue-2", hp.slot(events=None))]}
    got = account(unread).week
    beta = got.sites[1]
    assert (beta.site, beta.finished, beta.day_not_known, beta.reason) == ("beta", None, None, actuals.NO_EVENTS)
    assert got.issues == tuple(issue for issue in account(whole).week.issues if issue.site == "alpha")


def test_issue_with_no_session_is_kept():
    got = account([("x", "Issue-1", work(*FINISHED, hosts=(), time=None, tokens=None)), SEEN]).week
    assert ids(got.issues) == ["Issue-1"]


def test_doc_example_reads():
    text = (hp.sp.ROOT / "docs" / "look-back.md").read_text(encoding="utf-8")
    (block,) = [part.split("```")[0] for part in text.split("```json\n")[1:]]
    kept = map_document(written({"alpha": [("x", "Issue-1", work(spans=json.loads(block)))]})).actuals
    spans = kept.issues["alpha", "Issue-1"].spans
    assert (len(spans.busy), len(spans.waiting), spans.dropped) == (1, 1, 0)
