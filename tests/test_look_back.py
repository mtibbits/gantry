"""One week worked out from the records (#298): gantry/look_back.py, from constructed documents.

In order: the week and the finish time, the counts and the reasons for no figures, an issue's start,
end and phases, its hours, and the machines, lanes and totals. Every input goes
through the portfolio reader (account), and the default week is Monday to Monday in a -05:00 zone.
docs/look-back.md states the rules.
"""

import ast
import builtins
import copy
import json
from datetime import datetime, timedelta, timezone, tzinfo

import pytest

import helpers_portfolio as hp
from gantry import actuals, phases
from gantry.look_back import look_back
from gantry.portfolio_json import map_document
from page_safety import HOSTILE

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


def written(sites, made=hp.ACTUALS_AT):
    """The document of `sites`, {site: (glyph, issue or None, slot or None) rows}, one leaf per row, with
    its actuals `made` at that time."""
    doc = hp.document(*(
        hp.project(name, *(hp.node(f"Title of {issue}", glyph=glyph, **({} if issue is None else {"issue": issue}))
                           for glyph, issue, _ in rows)) for name, rows in sites.items()))
    slots = {(name, issue): slot for name, rows in sites.items() for _, issue, slot in rows if slot is not None}
    return hp.with_actuals(doc, slots, generated_at=made)


def with_stray(doc, slot):
    """Adds to the first site's actuals an issue that no leaf holds."""
    doc["projects"][0]["issues"].append({"issue": "Issue-77", "actuals": slot})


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
    # With none closed the day is the merge's own date, as on the strategic page: devagent writes merges in UTC.
    ([merged("2026-11-11T22:00:00-05:00")], END_OF_DAY, True),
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
    got = account({"alpha": [("x", "Issue-1", opened), ("x", "Issue-2", None), ("x", None, None), (" ", None, None), SEEN,
                             ("x", "Issue-3", work(*FINISHED)), ("x", "Issue-3", None)],
                   "beta": [("x", None, None)]}).week
    # An issue on two leaves counts once, at its first.
    assert [(site.site, site.finished, site.day_not_known) for site in got.sites] == [("alpha", 1, 3), ("beta", 0, 1)]


def test_site_with_no_actuals():
    # None of its issues is in the actuals: its counts are not known, and never 0.
    got = account({"alpha": [("x", "Issue-1", work(*FINISHED))], "beta": [("x", "Issue-1", None), (" ", "Issue-2", None)]})
    beta = got.week.sites[1]
    assert (beta.site, beta.finished, beta.day_not_known, beta.reason) == ("beta", None, None, actuals.NO_ACTUALS)
    assert ids(got.week.issues) == ["Issue-1"]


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


# --- an issue's start, end and phases -----------------------------------------------------------


def on(day, hour=0, minute=0):
    """A UTC time in November 2026."""
    return utc(2026, 11, day, hour, minute)


def step(day, hour, name, minute=0, revision=1):
    more = (name, revision) if name is not None else ()
    return ev(stamp(on(day, hour, minute)), "step_done", *more)


def row(day, hour, event, minute=0):
    return ev(stamp(on(day, hour, minute)), event)


def busy(*spans, waiting=()):
    """time.spans of (start, end, host) rows."""
    kinds = {"busy": spans, "waiting": waiting}
    return {kind: [{"start": stamp(a), "end": stamp(b), "host": host} for a, b, host in rows]
            for kind, rows in kinds.items()}


PLAN, IMPLEMENT, CHECK, MERGE, WRAP_UP = range(5)
PARKED = "parked"
# Merged on Wednesday the 11th at 14:00 and closed that day; first seen at 08:00.
MERGE_ROWS = (closed(DAY), merged(on(11, 14)))
OPENED = row(11, 8, "revision_started")


def flat(issue):
    """An issue's stretches as (start, end, its phase or PARKED)."""
    return [(s.start, s.end, PARKED if s.parked else s.phase) for s in issue.stretches]


@pytest.mark.parametrize("events, want", [
    # A finished step ends the stretch since the step before it, and the last one's phase goes on to the end.
    ([step(11, 10, "draft"), step(11, 12, "implement")],
     [(on(11, 8), on(11, 10), PLAN), (on(11, 10), on(11, 12), IMPLEMENT), (on(11, 12), on(11, 14), IMPLEMENT)]),
    ([row(11, 9, "step_note"), step(11, 12, "implement")],
     [(on(11, 8), on(11, 12), IMPLEMENT), (on(11, 12), on(11, 14), IMPLEMENT)]),
    # A name outside the table keeps the phase before it; a first one is plan, and so are steps with no other.
    ([step(11, 10, "implement"), step(11, 12, "polish"), step(11, 13, None)],
     [(on(11, 8), on(11, 10), IMPLEMENT), (on(11, 10), on(11, 12), IMPLEMENT), (on(11, 12), on(11, 13), IMPLEMENT),
      (on(11, 13), on(11, 14), IMPLEMENT)]),
    ([step(11, 10, "polish"), step(11, 12, "ship")],
     [(on(11, 8), on(11, 10), PLAN), (on(11, 10), on(11, 12), CHECK), (on(11, 12), on(11, 14), CHECK)]),
    ([step(11, 10, "polish")], [(on(11, 8), on(11, 10), PLAN), (on(11, 10), on(11, 14), PLAN)]),
    # A park inside a phase, and one that a step ended in: the time around it is that of the step that ends it.
    ([row(11, 9, "parked"), row(11, 10, "resumed"), step(11, 12, "implement")],
     [(on(11, 8), on(11, 9), IMPLEMENT), (on(11, 9), on(11, 10), PARKED), (on(11, 10), on(11, 12), IMPLEMENT),
      (on(11, 12), on(11, 14), IMPLEMENT)]),
    ([row(11, 9, "parked"), step(11, 10, "draft"), row(11, 11, "resumed"), step(11, 12, "implement")],
     [(on(11, 8), on(11, 9), PLAN), (on(11, 9), on(11, 11), PARKED), (on(11, 11), on(11, 12), IMPLEMENT),
      (on(11, 12), on(11, 14), IMPLEMENT)]),
    # No `resumed`: parked to the end. A second `parked` and a stray `resumed` change nothing.
    ([step(11, 10, "draft"), row(11, 12, "parked")],
     [(on(11, 8), on(11, 10), PLAN), (on(11, 10), on(11, 12), PLAN), (on(11, 12), on(11, 14), PARKED)]),
    ([row(11, 9, "resumed"), row(11, 10, "parked"), row(11, 11, "parked"), row(11, 12, "resumed"),
      step(11, 13, "draft")],
     [(on(11, 8), on(11, 10), PLAN), (on(11, 10), on(11, 12), PARKED), (on(11, 12), on(11, 13), PLAN),
      (on(11, 13), on(11, 14), PLAN)]),
    # Wrap-up after the merge moves the end.
    ([step(11, 13, "ship"), step(11, 15, "mergemr"), step(11, 17, "cleanup")],
     [(on(11, 8), on(11, 13), CHECK), (on(11, 13), on(11, 15), MERGE), (on(11, 15), on(11, 17), WRAP_UP)]),
    # Rows of one minute keep the document's order.
    ([step(11, 12, "ship"), step(11, 12, "mergemr")], [(on(11, 8), on(11, 12), CHECK), (on(11, 12), on(11, 14), MERGE)]),
    ([row(11, 9, "parked"), row(11, 9, "resumed"), step(11, 14, "draft")], [(on(11, 8), on(11, 14), PLAN)]),
])
def test_stretches(events, want):
    got = one(OPENED, *events, *MERGE_ROWS)
    assert flat(got) == want
    assert (got.start, got.end, got.finish) == (want[0][0], want[-1][1], on(11, 14))


@pytest.mark.parametrize("name, phase", phases.STEP_PHASES.items())
def test_every_step_name_gets_its_phase(name, phase):
    got = one(OPENED, step(11, 12, name), *MERGE_ROWS)
    assert [s.phase for s in got.stretches] == [phase, phase]
    assert got.phase_h == tuple(6.0 if n == phase else 0.0 for n in range(5))


def test_the_step_table_is_whole():
    assert len(phases.STEP_PHASES) == 25


def test_start():
    # The first row with a time, whatever its word; a date alone gives none.
    assert one(ev("2026-11-10", "opened"), ev("2026-11-10", "log"), OPENED, *MERGE_ROWS).start == on(11, 8)
    # An earlier busy span; a waiting one, a later one and one that is damaged do not count.
    spans = busy((on(11, 6), on(11, 7), "h1"), (on(11, 9), on(11, 10), "h1"), waiting=[(on(11, 1), on(11, 2), "h1")])
    assert one(OPENED, *MERGE_ROWS, spans=spans).start == on(11, 6)
    spans["busy"][0]["host"] = ""
    assert one(OPENED, *MERGE_ROWS, spans=spans).start == on(11, 8)
    # With a busy span alone, that; with neither, no start is known and nothing is measured from it.
    assert one(closed(DAY), spans=busy((on(11, 6), on(11, 7), "h1"))).start == on(11, 6)
    bare = one(closed(DAY))
    assert (bare.start, bare.stretches, bare.phase_h, bare.parked_h, bare.cut_start) == (None, (), None, None, False)
    assert bare.end == END_OF_DAY
    assert one(closed(DAY), spans=busy((on(13), on(14), "h1")), reference=on(12, 12)).start is None  # not begun yet
    # Never after the finish, though the steps go on.
    late = one(closed(DAY), step(12, 9, "cleanup"))
    assert (late.start, late.finish, late.end) == (END_OF_DAY, END_OF_DAY, on(12, 9))


def test_cut_marks():
    def marks(first, last):
        got = one(ev(stamp(first), "step_note"), *MERGE_ROWS, ev(stamp(last), "step_done", "cleanup", 1))
        return got.cut_start, got.cut_end

    assert marks(START, END) == (False, False)
    assert marks(START - SECOND, END) == (True, False)
    assert marks(START, END + SECOND) == (False, True)
    # The times stay whole, the stretches stop at the week's edges.
    got = one(step(8, 0, "draft"), *MERGE_ROWS, step(17, 0, "cleanup"))
    assert (got.start, got.end, got.cut_start, got.cut_end) == (on(8), on(17), True, True)
    assert flat(got) == [(START, END, WRAP_UP)]


def test_revisions_are_counted():
    rows = (OPENED, row(11, 9, "revision_started"), row(11, 10, "step_done"), *MERGE_ROWS)
    assert one(*rows).revisions == 2 and one(*MERGE_ROWS).revisions == 0
    assert one(*rows, ev(DAY, "revision_started")).revisions == 3  # a date alone will do
    assert one(*rows, row(12, 9, "revision_started"), reference=on(12, 8)).revisions == 2


def test_phase_hours_are_the_stretches():
    got = one(step(8, 0, "draft"), row(9, 6, "parked"), row(10, 5, "resumed"), step(11, 5, "implement"),
              step(11, 12, "ship"), *MERGE_ROWS, step(17, 0, "cleanup"))
    # From the week's start, 05:00 UTC on the 9th: 1 h, parked 23 h, 24 h, 7 h, and wrap-up to the week's end.
    assert flat(got) == [(START, on(9, 6), IMPLEMENT), (on(9, 6), on(10, 5), PARKED), (on(10, 5), on(11, 5), IMPLEMENT),
                         (on(11, 5), on(11, 12), CHECK), (on(11, 12), END, WRAP_UP)]
    assert (got.phase_h, got.parked_h) == ((0.0, 25.0, 7.0, 0.0, 113.0), 23.0)
    assert sum(got.phase_h) + got.parked_h == 168


def test_no_step_names():
    rows = [("x", "Issue-1", (OPENED, step(11, 10, "draft"), row(11, 12, "parked"), row(11, 13, "resumed"), *MERGE_ROWS)),
            ("x", "Issue-2", (step(12, 10, "ship"), closed("2026-11-12")))]

    def week(bare):
        return account([(glyph, issue, work(*(event[:3] if bare else event for event in events)))
                        for glyph, issue, events in rows]).week.issues

    def dated(issues):
        return [(issue.issue, issue.finish, issue.day_only, issue.end) for issue in issues]

    named, bare = week(False), week(True)
    assert dated(bare) == dated(named) and [issue.phase_h is None for issue in named] == [False, False]
    # Phases are not measured, never zero; the park still is.
    assert [issue.phase_h for issue in bare] == [None, None] and bare[0].parked_h == 1.0
    assert flat(bare[0]) == [(on(11, 8), on(11, 10), None), (on(11, 10), on(11, 12), None), (on(11, 12), on(11, 13), PARKED),
                             (on(11, 13), on(11, 14), None)]


# --- an issue's hours --------------------------------------------------------------------------

DONE_AT_14 = (OPENED, step(11, 12, "ship"), *MERGE_ROWS)  # from 08:00 to 14:00 on the 11th


def hours(issue):
    return issue.busy_h, issue.waiting_h


@pytest.mark.parametrize("spans, want", [
    (busy((on(11, 8), on(11, 10), "h1"), (on(11, 9), on(11, 11), "h1"), (on(11, 11), on(11, 12), "h1")), (4.0, 0.0)),
    (busy((on(11, 8), on(11, 10), "h1"), (on(11, 9), on(11, 11), "h2")), (4.0, 0.0)),  # on two machines both count
    (busy((on(11, 8), on(11, 10), "h1"), waiting=[(on(11, 9), on(11, 12), "h1")]), (2.0, 3.0)),
    (busy((on(8), on(9, 6), "h1")), (1.0, 0.0)),  # from the week's start, 05:00 UTC on the 9th
    (busy((on(11, 13), on(11, 20), "h1"), waiting=[(on(11, 13, 30), on(12), "h1")]), (1.0, 0.5)),  # to its end
    (busy((on(11, 9), on(11, 10), "h1"), (on(12), on(12, 5), "h1"), waiting=[(on(11, 14), on(13), "h1")]), (1.0, 0.0)),
    (busy(waiting=[(on(11, 9), on(11, 10), "h1")]), (0.0, 1.0)),
])
def test_issue_hours(spans, want):
    got = one(*DONE_AT_14, spans=spans)
    assert hours(got) == want
    assert want == tuple(sum(getattr(machine, name) for machine in got.machines) for name in ("busy_h", "waiting_h"))


def test_hours_stop_at_the_week_end():
    got = one(OPENED, *MERGE_ROWS, step(17, 0, "cleanup"), spans=busy((on(16), on(16, 12), "h1")))
    assert got.end == on(17) and hours(got) == (5.0, 0.0)


def test_the_machines_of_an_issue():
    got = one(*DONE_AT_14, hosts=("h3", "h1"), spans=busy(
        (on(11, 9), on(11, 10), "h2"), (on(11, 8), on(11, 9, 30), "h2"), (on(2), on(3), "h1"),
        waiting=[(on(11, 13), on(11, 15), "h2")]))
    # Every machine it has a span or a session on, by name, its times joined and cut; with no span, no hours.
    assert [(m.name, m.busy, m.waiting, m.busy_h, m.waiting_h) for m in got.machines] == [
        ("h1", (), (), 0.0, 0.0),
        ("h2", ((on(11, 8), on(11, 10)),), ((on(11, 13), on(11, 14)),), 2.0, 1.0),
        ("h3", (), (), None, None)]


def test_no_spans_is_not_measured():
    def week(spans):
        return account([("x", "Issue-1", work(*DONE_AT_14, spans=spans)), ("x", "Issue-2", work(closed("2026-11-12")))]).week

    def same(got):
        return [(issue.issue, issue.finish, issue.day_only) for issue in got.issues]

    measured, bare = week(busy((on(11, 6), on(11, 10), "h1"))), week(hp.ABSENT)
    assert same(measured) == same(bare) and [hours(issue) for issue in measured.issues] == [(4.0, 0.0), (None, None)]
    assert [hours(issue) for issue in bare.issues] == [(None, None)] * 2
    assert (measured.unmeasured, bare.unmeasured, measured.dropped_spans, bare.dropped_spans) == (1, 2, 0, 0)
    # Spans that are all damaged, or empty lists, are no spans; so are ones after the reference time.
    damaged = week({"busy": [7, "x"], "waiting": 3})
    assert (hours(damaged.issues[0]), damaged.unmeasured, damaged.dropped_spans) == ((None, None), 2, 3)
    assert week(busy()).unmeasured == 2
    # An empty list beside one that was not read names no machine, so it measures nothing.
    assert hours(week({"busy": [7], "waiting": []}).issues[0]) == (None, None)
    early = account([("x", "Issue-1", work(*DONE_AT_14, spans=busy((on(12), on(13), "h1"))))], reference=on(11, 20))
    assert hours(early.week.issues[0]) == (None, None)


GOOD = (on(11, 9), on(11, 10), "h1")


@pytest.mark.parametrize("unread", [hp.ABSENT, None, 7, ["x", 7]])
def test_a_kind_that_was_not_read_is_not_measured(unread):
    def week(kind, **more):
        spans = {**busy(GOOD, waiting=[GOOD]), kind: unread}
        if unread is hp.ABSENT:
            del spans[kind]
        return account([("x", "Issue-1", work(*DONE_AT_14, spans=spans, **more))]).week

    no_busy, no_waiting = week("busy"), week("waiting")
    for got, want in ((no_busy, (None, 1.0)), (no_waiting, (1.0, None))):
        (issue,), (lane,), (machine,) = got.issues, got.lanes, got.issues[0].machines
        assert [hours(part) for part in (issue, lane, machine, got)] == [want] * 4
        # Some of the machine's time is not known, so neither is its time with no issue.
        assert got.unmeasured == 1 and got.machines[0].no_issue_h is None
    # The machine with most of its busy time is not known either: its sessions say where it belongs.
    assert week("busy", hosts=("h1", "h2")).issues[0].machine is None
    assert hours(week("busy", hosts=("h1", "h2")).lanes[0]) == (None, None)


def test_dropped_spans_are_counted_over_the_document():
    bad = {"busy": [7], "waiting": []}
    doc = written({"alpha": [("x", "Issue-1", work(*DONE_AT_14)), (" ", "Issue-2", work(spans=bad))]})
    with_stray(doc, work(spans=bad))
    assert of_document(doc).week.dropped_spans == 2


class Eastern(tzinfo):
    """New York's zone around the clock changes of 2026: Windows may have no zone database."""

    def utcoffset(self, when):
        return timedelta(hours=-5) + self.dst(when)

    def dst(self, when):
        summer = datetime(2026, 3, 8, 2) <= when.replace(tzinfo=None) < datetime(2026, 11, 1, 2)
        return timedelta(hours=1 if summer else 0)


EDT = timezone(timedelta(hours=-4))


@pytest.mark.parametrize("first, last, want", [((2026, 10, 26), (2026, 11, 2), 169.0), ((2026, 3, 2), (2026, 3, 9), 167.0)])
def test_clock_change(first, last, want):
    zone = Eastern()
    fixed = (EDT, EST) if want == 169 else (EST, EDT)
    for one_zone, other in ((zone, zone), fixed):
        start, end = datetime(*first, tzinfo=one_zone), datetime(*last, tzinfo=other)
        spans = busy((start - timedelta(days=1), end + timedelta(days=1), "h1"))
        got = one(merged(end - timedelta(hours=1)), ev(stamp(end), "step_done", "cleanup"), start=start, end=end, spans=spans)
        assert hours(got) == (want, 0.0) and got.phase_h[WRAP_UP] == want
    # The shared zone is the one that would hide it: its two ends are seven days apart by the wall clock.
    assert datetime(*last, tzinfo=zone) - datetime(*first, tzinfo=zone) == timedelta(days=7)


def test_input_order_does_not_matter():
    rows = [OPENED, row(11, 9, "parked"), row(11, 10, "resumed"), step(11, 11, "draft"), step(11, 12, "ship"),
            *MERGE_ROWS, step(11, 16, "cleanup")]
    spans = busy((on(11, 8), on(11, 10), "h1"), (on(11, 9), on(11, 11), "h2"), (on(11, 10), on(11, 12), "h1"),
                 waiting=[(on(11, 12), on(11, 13), "h2"), (on(11, 15), on(11, 17), "h1")])
    turned = {kind: values[::-1] for kind, values in spans.items()}
    assert one(*rows, spans=spans) == one(*rows[::-1], spans=turned)


# --- machines, lanes and totals ------------------------------------------------------------------


def done(day=11, hour=14, first=8, **more):
    """The slot of an issue first seen at `first` and merged at `hour` that day."""
    return work(row(day, first, "revision_started"), closed(f"2026-11-{day:02}"), merged(on(day, hour)), **more)


def lanes(got):
    return [(lane.machine, lane.site, lane.issues, lane.worked, lane.busy_h, lane.waiting_h) for lane in got.week.lanes]


def free(got):
    return {machine.name: (machine.no_issue_h, machine.may_be_high) for machine in got.week.machines}


def test_main_machine_is_chosen_over_the_whole_life():
    got = one(*DONE_AT_14, hosts=("tower",), spans=busy((on(2), on(3), "tower"), (on(11, 8), on(11, 12), "laptop")))
    assert got.machine == "tower"
    assert [(m.name, m.busy_h) for m in got.machines] == [("laptop", 4.0), ("tower", 0.0)]
    # Overlapping spans count once there too: 3 h on tower as two spans of 3 h, 4 h on laptop.
    got = one(*DONE_AT_14, spans=busy((on(11, 8), on(11, 11), "tower"), (on(11, 8), on(11, 11), "tower"),
                                      (on(11, 8), on(11, 12), "laptop")))
    assert got.machine == "laptop"
    # Waiting is not work.
    got = one(*DONE_AT_14, spans=busy((on(11, 8), on(11, 9), "tower"), (on(11, 8), on(11, 10), "laptop"),
                                      waiting=[(on(10, 8), on(11, 8), "tower")]))
    assert got.machine == "laptop"
    # Time after the reference is not known yet.
    got = one(*DONE_AT_14, reference=on(11, 14), spans=busy((on(11, 13), on(12), "tower"), (on(11, 8), on(11, 10), "laptop")))
    assert got.machine == "laptop"


@pytest.mark.parametrize("hosts, spans, machine", [
    (("h1",), hp.ABSENT, "h1"), (("h1", "h1"), hp.ABSENT, "h1"), (("h1", "h2"), hp.ABSENT, None), ((), hp.ABSENT, None),
    # Equal busy time: the first name. Waiting alone: the machine that waited, not one with no span.
    ((), busy((on(11, 8), on(11, 9), "h2"), (on(11, 9), on(11, 10), "h1")), "h1"),
    (("a",), busy(waiting=[(on(11, 8), on(11, 9), "h2")]), "h2"),
])
def test_main_machine_without_spans(hosts, spans, machine):
    got = account([("x", "Issue-1", work(*DONE_AT_14, hosts=hosts, spans=spans)), SEEN])
    assert got.week.issues[0].machine == machine
    assert [lane.machine for lane in got.week.lanes if lane.issues] == [machine]


def test_lanes():
    got = account({
        "beta": [("x", "Issue-1", done(spans=busy((on(11, 8), on(11, 10), "h2"), (on(11, 10), on(11, 11), "h1")))),
                 (" ", "Issue-2", work(spans=busy((on(10, 8), on(10, 9), "h2"))))],
        "alpha": [(" ", "Issue-1", work(spans=busy((on(10, 8), on(10, 9), "h2")))),
                  (" ", "Issue-2", work(spans=busy(waiting=[(on(10, 8), on(10, 9), "h3")]))),
                  (" ", "Issue-3", work(spans=busy((on(2), on(3), "h4")))),
                  ("x", "Issue-4", done(hosts=("h1", "h2")))]})
    # By machine, then the order of the sites; a waiting span alone, or time outside the week, makes no lane.
    assert lanes(got) == [
        ("h1", "beta", (), ("Issue-1",), 1.0, 0.0),
        ("h2", "beta", ("Issue-1",), ("Issue-1", "Issue-2"), 3.0, 0.0),
        ("h2", "alpha", (), ("Issue-1",), 1.0, 0.0),
        (None, "alpha", ("Issue-4",), (), None, None)]
    assert got.week.lanes[1].busy == ((on(10, 8), on(10, 9)), (on(11, 8), on(11, 10)))
    assert got.week.without_lane == ("h3", "h4")


def test_waiting_alone_is_measured_in_a_lane_that_is_there():
    # Issue-1 has no span and makes the lane; Issue-2 only waited there, and its waiting is the lane's.
    waited = (" ", "Issue-2", work(spans=busy(waiting=[(on(11, 8), on(11, 11), "h1")])))
    got = account([("x", "Issue-1", done()), waited, ("x", "Issue-3", done(spans=busy((on(11, 8), on(11, 9), "h2"))))])
    assert lanes(got) == [("h1", "alpha", ("Issue-1",), (), 0.0, 3.0), ("h2", "alpha", ("Issue-3",), ("Issue-3",), 1.0, 0.0)]
    assert (got.week.busy_h, got.week.waiting_h) == (1.0, 3.0)
    # An issue that was measured, all of it before the week, gives its lane 0 and not "not measured".
    before = ("x", "Issue-1", done(spans=busy((on(2), on(3), "h1"))))
    assert lanes(account([before])) == [("h1", "alpha", ("Issue-1",), (), 0.0, 0.0)]
    # Another issue's time there in another week does not make the lane measured.
    far = (" ", "Issue-2", work(spans=busy((on(2), on(3), "h1"))))
    assert lanes(account([("x", "Issue-1", done()), far])) == [("h1", "alpha", ("Issue-1",), (), None, None)]


def test_waiting_with_no_lane_is_in_the_weeks_total():
    # Worked on h1 and waited on h2, which has no lane: the week's waiting is still the issue's.
    apart = busy((on(11, 8), on(11, 10), "h1"), waiting=[(on(11, 10), on(11, 13), "h2")])
    got = account([("x", "Issue-1", done(spans=apart))]).week
    assert ([lane.machine for lane in got.lanes], got.without_lane) == (["h1"], ("h2",))
    assert (got.busy_h, got.waiting_h, got.issues[0].waiting_h) == (2.0, 3.0, 3.0)
    # An open issue that only waited in the week: no lane at all.
    open_leaf = (" ", "Issue-2", work(spans=busy((on(2), on(3), "h1"), waiting=[(on(3), on(12), "h1")])))
    got = account([open_leaf]).week
    assert (got.lanes, got.busy_h, got.waiting_h) == ((), 0.0, 67.0)
    # Waits of one site at the same time on one machine count once there too.
    got = account([open_leaf, (" ", "Issue-3", open_leaf[2])]).week
    assert got.waiting_h == 67.0
    # A lane with nothing measured does not hide the wait, and busy hours stay not measured.
    got = account([open_leaf, ("x", "Issue-1", done(hosts=("h2",)))]).week
    assert (len(got.lanes), got.busy_h, got.waiting_h) == (1, None, 67.0)


def test_an_issue_measured_on_some_of_its_machines_is_counted():
    def counts(*rows):
        got = account([("x", f"Issue-{n}", slot) for n, slot in enumerate(rows, 1)]).week
        return got.unmeasured, got.partly

    work_h1 = busy((on(11, 8), on(11, 9), "h1"))
    assert counts(done(hosts=("h1",), spans=work_h1)) == (0, 0)
    assert counts(done(hosts=("h1", "h2"), spans=work_h1)) == (0, 1)
    assert counts(done(hosts=("h1", "h2"))) == (1, 0)  # measured nowhere: counted once, as that
    assert counts(done(hosts=("h1", "h2"), spans=work_h1), done(hosts=("h2",)), done(hosts=("h1", "h2"), spans=work_h1)) == (1, 2)


def test_a_skipped_issue_makes_no_lane():
    got = account([("-", "Issue-1", done()), SEEN])
    assert (ids(got.week.skipped), got.week.lanes, got.week.machines) == (["Issue-1"], (), ())


def test_lane_counts_overlap_once_and_the_week_sums_lanes():
    spans = busy((on(11, 8), on(11, 10), "h1"), waiting=[(on(11, 10), on(11, 11), "h1")])
    same = account([("x", "Issue-1", done(spans=spans)), ("x", "Issue-2", done(spans=spans))])
    assert [issue.busy_h for issue in same.week.issues] == [2.0, 2.0]
    assert (lanes(same)[0][4:], same.week.busy_h, same.week.waiting_h) == ((2.0, 1.0), 2.0, 1.0)
    apart = account({"alpha": [("x", "Issue-1", done(spans=spans))], "beta": [("x", "Issue-1", done(spans=spans))]})
    assert (len(apart.week.lanes), apart.week.busy_h, apart.week.waiting_h) == (2, 4.0, 2.0)


def test_time_after_an_issues_end_counts_for_the_lane():
    spans = busy((on(11, 8), on(11, 10), "h1"), waiting=[(on(11, 12), on(11, 20), "h1")])
    got = account([("x", "Issue-1", done(spans=spans))]).week
    assert (got.issues[0].waiting_h, got.waiting_h) == (2.0, 8.0)  # the six hours after 14:00


H1_WORK = busy((on(10, 8), on(10, 10), "h1"), waiting=[(on(10, 9), on(10, 12), "h1")])  # 4 h of the machine's time


def test_no_issue_worked_on():
    # Over every site, waiting as well as busy, overlaps once: 08:00 to 12:00 and 11:00 to 13:00.
    got = account({"alpha": [(" ", "Issue-1", work(spans=H1_WORK))],
                   "beta": [("x", "Issue-1", done(10, spans=busy((on(10, 11), on(10, 13), "h1"))))]})
    assert free(got) == {"h1": (163.0, False)}
    # Work on an issue that is no leaf is still work on an issue; it makes no lane.
    doc = written({"alpha": [("x", "Issue-1", done(spans=busy((on(11, 8), on(11, 9), "h1"))))]})
    with_stray(doc, work(spans=H1_WORK))
    stray = of_document(doc)
    assert free(stray) == {"h1": (163.0, False)} and lanes(stray)[0][3:5] == (("Issue-1",), 1.0)
    # An open week is as long as it is so far.
    assert free(account([("x", "Issue-1", done(spans=H1_WORK))], reference=START + timedelta(days=3))) == {
        "h1": (68.0, False)}


@pytest.mark.parametrize("glyph", ["x", "-"])
def test_an_issue_with_no_spans_leaves_no_figure(glyph):
    measured = [("x", "Issue-1", done(spans=H1_WORK)),
                ("x", "Issue-2", done(hosts=("h2",), spans=busy((on(11, 8), on(11, 9), "h2"))))]
    got = account([*measured, (glyph, "Issue-3", done(hosts=("h1",)))])
    assert free(got) == {"h1": (None, False), "h2": (167.0, False)}
    # On a machine nobody can name it makes every figure too high, perhaps.
    got = account([*measured, (glyph, "Issue-3", done(hosts=("h1", "h2")))])
    assert free(got) == {"h1": (164.0, True), "h2": (167.0, True)}
    # The same when it has no session at all.
    got = account([*measured, (glyph, "Issue-3", done(hosts=()))])
    assert free(got) == {"h1": (164.0, True), "h2": (167.0, True)}
    # One measured on h1 whose sessions name h2 too ran there with no span: h2's figure is perhaps too high.
    got = account([*measured, (glyph, "Issue-3", done(hosts=("h1", "h2"), spans=busy((on(11, 10), on(11, 11), "h1"))))])
    assert free(got) == {"h1": (163.0, False), "h2": (167.0, True)}
    # On an unnamed `local` there is no figure to mark, and the others stay as they are.
    got = account([*measured, (glyph, "Issue-3", done(hosts=("h1", "local"), spans=busy((on(11, 10), on(11, 11), "h1"))))])
    assert got.build_machine is None and free(got) == {"h1": (163.0, False), "h2": (167.0, False)}
    # One that finished in another week says nothing of this one.
    got = account([*measured, (glyph, "Issue-3", done(3, hosts=("h1", "h2")))])
    assert free(got) == {"h1": (164.0, False), "h2": (167.0, False)}


def test_machines_without_a_lane_are_named():
    got = account([("x", "Issue-1", done(spans=busy((on(11, 8), on(11, 9), "h1")))), (" ", "Issue-2", work(hosts=("h9", "h0")))])
    assert (got.week.without_lane, got.coverage.hosts) == (("h0", "h9"), ("h0", "h1", "h9"))


def test_totals_not_measured():
    def totals(*rows):
        got = account(list(rows)).week
        return got.busy_h, got.waiting_h

    assert totals(("x", "Issue-1", done())) == (None, None)  # a lane, and no lane with a figure
    assert totals(SEEN) == (None, None)  # no lane, and nothing was measured
    elsewhere = (" ", "Issue-2", work(spans=busy((on(2), on(3), "h1"))))
    assert totals(elsewhere) == (0.0, 0.0)  # no lane, though spans were measured
    unread = (" ", "Issue-2", work(spans={"busy": busy((on(2), on(3), "h1"))["busy"]}))
    assert totals(unread) == (0.0, None)  # and only the kind that was
    assert totals(elsewhere, ("x", "Issue-1", done(hosts=("h2",)))) == (None, None)  # its one lane has no figure
    assert totals(("x", "Issue-1", done(hosts=("h2",))), ("x", "Issue-3", done(spans=H1_WORK))) == (2.0, 3.0)
    # Spans on an issue that is no leaf do not make the week measured.
    doc = written({"alpha": [SEEN]})
    with_stray(doc, work(spans=H1_WORK))
    assert of_document(doc).week.busy_h is None


ON_LAPTOP = busy((on(11, 8), on(11, 9), "laptop"))
LOCAL = ("x", "Issue-1", done(hosts=("local",), spans=ON_LAPTOP))


def names(got):
    return (got.build_machine, [lane.machine for lane in got.week.lanes], got.coverage.hosts, got.week.without_lane)


def test_local_and_the_build_machine():
    # The spans of an issue whose sessions are all `local` name the build machine.
    assert names(account([LOCAL])) == ("laptop", ["laptop"], ("laptop",), ())
    # An issue with no spans is then in the same lane, also when its sessions give both names.
    for hosts in (("local",), ("local", "laptop"), ("local", "local")):
        got = account([LOCAL, ("x", "Issue-2", done(hosts=hosts))])
        assert names(got) == ("laptop", ["laptop"], ("laptop",), ())
        assert got.week.issues[1].machine == "laptop" and got.week.lanes[0].issues == ("Issue-1", "Issue-2")
        assert [machine.name for machine in got.week.issues[1].machines] == ["laptop"]
    # Evidence outside the week, by a waiting span, or on an issue that is no leaf, is still evidence.
    far = (" ", "Issue-3", work(hosts=("local",), spans=busy(waiting=[(on(2), on(3), "laptop")])))
    assert names(account([far, ("x", "Issue-2", done(hosts=("local",)))])) == ("laptop", ["laptop"], ("laptop",), ())
    doc = written({"alpha": [("x", "Issue-2", done(hosts=("local",)))]})
    with_stray(doc, far[2])
    assert names(of_document(doc)) == ("laptop", ["laptop"], ("laptop",), ())


def test_local_is_not_named():
    # No issue whose sessions are all `local` has a usable span: every name is as written.
    bare = ("x", "Issue-2", done(hosts=("local",)))
    damaged = (" ", "Issue-3", work(hosts=("local",), spans={"busy": [7], "waiting": []}))
    assert names(account([bare, damaged])) == (None, ["local"], ("local",), ())
    mixed = ("x", "Issue-4", done(hosts=("local", "tower"), spans=ON_LAPTOP))
    assert names(account([mixed])) == (None, ["laptop"], ("local", "tower"), ("local", "tower"))
    # A mixed issue is no evidence against a name either.
    elsewhere = ("x", "Issue-4", done(hosts=("local", "tower"), spans=busy((on(11, 8), on(11, 9), "tower"))))
    assert names(account([LOCAL, elsewhere]))[0] == "laptop"
    # A span that itself says `local` names nothing.
    assert account([("x", "Issue-1", done(hosts=("local",), spans=busy((on(11, 8), on(11, 9), "local"))))]).build_machine is None


@pytest.mark.parametrize("rows", [
    [LOCAL, ("x", "Issue-5", done(hosts=("local",), spans=busy((on(11, 9), on(11, 10), "old-name"))))],
    [("x", "Issue-1", done(hosts=("local",), spans=busy((on(11, 8), on(11, 9), "laptop"), (on(11, 9), on(11, 10), "old-name"))))],
])
def test_two_names_leave_local_apart_and_mark_the_figures(rows):
    got = account(rows)
    assert got.build_machine is None and "local" in got.week.without_lane
    assert {high for _, high in free(got).values()} == {False}
    # An issue with no spans ran on `local`: one of the named machines, and nothing says which.
    got = account([*rows, ("x", "Issue-2", done(hosts=("local",)))])
    assert [lane.machine for lane in got.week.lanes] == ["laptop", "local", "old-name"]
    assert free(got)["local"] == (None, True) and {high for _, high in free(got).values()} == {True}


# --- the function itself -------------------------------------------------------------------------

CLOCK = ("now", "today", "utcnow", "fromtimestamp")


def reads(source):
    """What `source` holds that could read the clock or open a file: a clock name in any place, the
    `time` module, and the builtin `open` read as a name."""
    found = []
    for node in ast.walk(ast.parse(source)):
        name = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None
        if name in CLOCK or (isinstance(node, ast.Name) and name == "open" and isinstance(node.ctx, ast.Load)):
            found.append(name)
        if isinstance(node, ast.ImportFrom):
            found += [alias.name for alias in node.names if alias.name in CLOCK]
            found += ["time"] if node.module == "time" else []
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names if alias.name == "time"]
    return found


def test_the_scan_finds_each_read():
    for source, want in (("datetime.now(utc)", "now"), ("date.today()", "today"), ("f = datetime.utcnow", "utcnow"),
                         ("date.fromtimestamp(0)", "fromtimestamp"), ("import time", "time"),
                         ("from time import sleep", "time"), ("open('x')", "open"), ("f = open", "open")):
        assert reads(source) == [want], source
    # A field called `open`, set by name and read as an attribute, and datetime's `time` are no reads.
    assert reads("from datetime import time\nclass Kept:\n    open: bool\nKept(open=True).open") == []


def full_document():
    """A document with a bit of everything: two sites, skipped, spanless and undated issues, a stray slot."""
    doc = written({
        "alpha": [LOCAL, ("x", "Issue-2", done(12, hosts=("h1", "h2"))), ("-", "Issue-3", done(spans=H1_WORK)),
                  ("x", "Issue-4", None), (" ", "Issue-5", work(spans=H1_WORK))],
        "beta": [("x", "Issue-1", work(OPENED, step(11, 10, "draft"), row(11, 11, "parked"), *MERGE_ROWS, spans=H1_WORK))]})
    with_stray(doc, work(spans=busy((on(12), on(13), "tower"))))
    return doc


def test_reads_no_clock_and_opens_no_file(monkeypatch):
    for name in ("look_back.py", "actuals.py"):
        assert reads((hp.sp.ROOT / "gantry" / name).read_text(encoding="utf-8")) == [], name
    want = of_document(full_document())
    assert len(want.week.issues) == 3 and len(want.week.lanes) == 4

    def refuse(*args, **kwargs):
        raise AssertionError("a file was opened")

    monkeypatch.setattr(builtins, "open", refuse)
    assert of_document(full_document()) == want


def test_the_inputs_are_not_changed():
    doc = full_document()
    read, again = map_document(doc), map_document(copy.deepcopy(doc))
    sites = {p.name: p.data for p in read.projects}
    look_back(sites, read.actuals, START, END, AFTER)
    assert sites == {p.name: p.data for p in again.projects} and read.actuals == again.actuals


def test_names_are_returned_as_written():
    text = HOSTILE[0]
    spans = busy((on(11, 8), on(11, 9), text))
    doc = hp.document(hp.project(text, hp.node(text, glyph="x", issue="Issue-1")))
    got = of_document(hp.with_actuals(doc, {(text, "Issue-1"): done(spans=spans)}))
    (issue,), (lane,) = got.week.issues, got.week.lanes
    assert {issue.site, issue.title, issue.machine, lane.machine, lane.site, got.week.machines[0].name} == {text}
