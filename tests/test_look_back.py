"""One week worked out from the records (#298): gantry/look_back.py, from constructed documents.

In order: the week and the finish time, the counts and the reasons for no figures, an issue's start,
end and phases, and its hours. Every input goes
through the portfolio reader (account), and the default week is Monday to Monday in a -05:00 zone.
docs/look-back.md states the rules.
"""

import json
from datetime import datetime, timedelta, timezone, tzinfo

import pytest

import helpers_portfolio as hp
from gantry import actuals, phases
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
    early = account([("x", "Issue-1", work(*DONE_AT_14, spans=busy((on(12), on(13), "h1"))))], reference=on(11, 20))
    assert hours(early.week.issues[0]) == (None, None)


def test_dropped_spans_are_counted_over_the_document():
    bad = {"busy": [7], "waiting": []}
    doc = written({"alpha": [("x", "Issue-1", work(*DONE_AT_14)), (" ", "Issue-2", work(spans=bad))]})
    doc["projects"][0]["issues"].append({"issue": "Issue-77", "actuals": work(spans=bad)})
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
