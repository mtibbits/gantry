"""Agent time, operator time and tokens per finished issue, week by week (#234, FR-31).

In order: the derivation (gantry/actuals.py's week rows, built with test_actuals' builders and
read directly), the model the build attaches them to, the two blocks and the data block on the
strategic page, and the demo.
"""

from datetime import date

import pytest

import helpers_portfolio as hp
from gantry import actuals, strategic
from gantry.build import write_all
from gantry.strategic import strategic_model
from gantry.views import strategic as view
from test_actuals import DAY, built, done, event, leaves, not_rendered, seen_slot, spent, unseen_slot
from test_strategic import effort_build, spied

MONDAYS = [date(2025, 12, 1), date(2025, 12, 8), date(2025, 12, 15), date(2025, 12, 22), date(2025, 12, 29),
           date(2026, 1, 5), date(2026, 1, 12), date(2026, 1, 19)]  # the eight weeks of DAY and of 2026-01-21


AS_OF = date(2026, 1, 21)  # the `dated` page's as-of date, a Wednesday


def closed(day):
    return event(day, "closed")


# The `dated` page: two built sites whose rows differ and are not empty. alpha has the AC Figures pair in
# the week of 2026-01-12; beta has one issue in the week of 2025-12-29 and one in the as-of week.
DATED = (
    {"alpha": done("Issue-1", "Issue-2"), "beta": done("Issue-1", "Issue-2")},
    {("alpha", "Issue-1"): hp.slot(time=(600, 3600), tokens=1000000, events=(closed("2026-01-13"),)),
     ("alpha", "Issue-2"): hp.slot(time=(1200, 7200), tokens=2000001, events=(closed("2026-01-16"),)),
     ("beta", "Issue-1"): seen_slot(3600, 500, events=(closed("2025-12-30"),)),
     ("beta", "Issue-2"): seen_slot(32400, 6000000, events=(closed("2026-01-20"),))},
)


def dated_build(folder, sites=None, slots=None):
    """The build, as of AS_OF, of the `dated` page's installation, with `sites` and `slots` added."""
    return built(folder, {**DATED[0], **(sites or {})}, {**DATED[1], **(slots or {})}, as_of="2026-01-21")


def placed(rows):
    """(Monday, partial, [(site, issue) of its issues]) of each week row, in order."""
    return [(row.monday, row.partial, [(f.site, f.issue) for f in row.issues]) for row in rows]


def members(rows):
    """[(site, issue) of its issues] of each week row, in order."""
    return [[(f.site, f.issue) for f in row.issues] for row in rows]


# --- the derivation (Task 1) ----------------------------------------------------------------


def test_pace_eight_weeks(tmp_path):
    sites = {"alpha": done("Issue-1", "Issue-2", "Issue-3", "Issue-4")}
    slots = {
        ("alpha", "Issue-1"): spent(3600, closed("2026-01-18T23:59:59Z")),  # a Sunday: the week of 2026-01-12
        ("alpha", "Issue-2"): spent(3600, closed("2026-01-19T00:00:00Z")),  # a Monday: the as-of week
        ("alpha", "Issue-3"): spent(3600, closed("2025-11-30")),  # the Sunday before the eight weeks
        ("alpha", "Issue-4"): spent(3600, closed("2026-01-01")),
    }
    result = built(tmp_path, sites, slots)
    (rows,) = actuals.pace_per_finished_issue(result, date(2026, 1, 21)).values()
    assert [row.monday for row in rows] == MONDAYS
    assert [row.partial for row in rows] == [False] * 7 + [True]
    assert members(rows) == [[], [], [], [], [("alpha", "Issue-4")], [], [("alpha", "Issue-1")],
                             [("alpha", "Issue-2")]]
    # The close before the first Monday is in no row.
    assert sum(row.count for row in rows) == 3
    # As of a Monday, the last week starts on it and is partial.
    (monday,) = actuals.pace_per_finished_issue(result, date(2026, 1, 19)).values()
    assert placed(monday)[-1] == (date(2026, 1, 19), True, [("alpha", "Issue-2")])
    assert [row.monday for row in monday] == MONDAYS
    # As of a Sunday, the week is whole and still the partial one.
    (sunday,) = actuals.pace_per_finished_issue(result, date(2026, 1, 25)).values()
    assert placed(sunday)[-1] == (date(2026, 1, 19), True, [("alpha", "Issue-2")])
    assert [row.monday for row in sunday] == MONDAYS
    # Across the year's end: the as-of week starts in December and holds a close in January.
    (new_year,) = actuals.pace_per_finished_issue(result, date(2026, 1, 2)).values()
    assert [row.monday for row in new_year] == [
        date(2025, 11, 10), date(2025, 11, 17), date(2025, 11, 24), date(2025, 12, 1), date(2025, 12, 8),
        date(2025, 12, 15), date(2025, 12, 22), date(2025, 12, 29)]
    assert members(new_year) == [[], [], [("alpha", "Issue-3")], [], [], [], [], [("alpha", "Issue-4")]]
    (three,) = actuals.pace_per_finished_issue(result, date(2026, 1, 21), weeks=3).values()
    assert placed(three) == [(date(2026, 1, 5), False, []), (date(2026, 1, 12), False, [("alpha", "Issue-1")]),
                             (date(2026, 1, 19), True, [("alpha", "Issue-2")])]


def test_pace_means_unrounded(tmp_path):
    sites = {"alpha": done("Issue-1", "Issue-2")}
    slots = {  # time is (operator_s, agent_wall_s)
        ("alpha", "Issue-1"): hp.slot(time=(600, 3600), tokens=1000000, events=(closed("2026-01-13"),)),
        ("alpha", "Issue-2"): hp.slot(time=(1200, 7200), tokens=2000001, events=(closed("2026-01-16"),)),
    }
    (rows,) = actuals.pace_per_finished_issue(built(tmp_path, sites, slots), date(2026, 1, 21)).values()
    week = rows[6]
    assert week.monday == date(2026, 1, 12)
    # The agent's wall-clock hours, the operator's hours and the tokens, each over the count, unrounded.
    assert (week.count, week.agent_h, week.operator_h, week.tokens) == (2, 1.5, 0.25, 1500000.5)
    empty = rows[0]
    assert (empty.count, empty.agent_h, empty.operator_h, empty.tokens) == (0, None, None, None)


def test_pace_membership(tmp_path):
    sites = {"alpha": leaves(
        ("-", "Issue-1"), ("x", "Issue-2"), ("x", "Issue-3"), ("x", "Issue-4"), ("x", "Issue-5"),
        ("x", "Issue-6"), ("x", "Issue-6"), (" ", "Issue-7"), ("x", "Issue-7"), ("x", "Issue-8"),
        ("x", "Issue-9"), ("x", "Issue-10"), ("x", "Issue-11"), ("x", None))}
    slots = {
        # In no row: a skipped leaf with a dated close; no object (Issue-2); an unseen slot with a dated
        # close; `milestones: null`; no finish row.
        ("alpha", "Issue-1"): spent(3600, closed("2025-12-09")),
        ("alpha", "Issue-3"): unseen_slot(events=(closed("2025-12-09"),)),
        ("alpha", "Issue-4"): seen_slot(3600, 100, events=None),
        ("alpha", "Issue-5"): spent(3600, event("2025-12-09")),
        # On two done leaves: once.
        ("alpha", "Issue-6"): spent(3600, closed("2025-12-09")),
        # Open on its first leaf: not finished.
        ("alpha", "Issue-7"): spent(3600, closed("2025-12-09")),
        # Closed, reopened and closed again: the last close.
        ("alpha", "Issue-8"): spent(3600, closed("2025-12-02"), event("2025-12-04", "reopened"),
                                    closed("2025-12-16")),
        ("alpha", "Issue-9"): spent(3600, event("2025-12-23", "mr_merged")),
        # A close after the as-of date: the merge places it, or nothing does.
        ("alpha", "Issue-10"): spent(3600, event("2026-01-06", "mr_merged"), closed("2026-01-21")),
        ("alpha", "Issue-11"): spent(3600, closed("2026-01-21")),
    }
    (rows,) = actuals.pace_per_finished_issue(built(tmp_path, sites, slots), DAY).values()
    assert placed(rows) == [
        (date(2025, 12, 1), False, []), (date(2025, 12, 8), False, [("alpha", "Issue-6")]),
        (date(2025, 12, 15), False, [("alpha", "Issue-8")]), (date(2025, 12, 22), False, [("alpha", "Issue-9")]),
        (date(2025, 12, 29), False, []), (date(2026, 1, 5), False, [("alpha", "Issue-10")]),
        (date(2026, 1, 12), False, []), (date(2026, 1, 19), True, [])]


def test_rows_keep_their_issues(tmp_path):
    sites = {"alpha": done("Issue-1", "Issue-2", "Issue-3"), "beta": done("Issue-1")}
    slots = {
        ("alpha", "Issue-1"): spent(3600, closed("2026-01-07")),
        ("alpha", "Issue-2"): spent(3600, closed("2026-01-12")),
        ("alpha", "Issue-3"): spent(3600, closed("2026-01-05")),
        ("beta", "Issue-1"): spent(3600, closed("2026-01-06")),
    }
    result = built(tmp_path, sites, slots)
    got = actuals.pace_per_finished_issue(result, DAY)
    assert list(got) == ["alpha", "beta"]
    read = result.document.actuals.issues
    week = got["alpha"][5]  # the week of 2026-01-05: Issue-1 and Issue-3, in line order
    assert [(f.site, f.issue) for f in week.issues] == [("alpha", "Issue-1"), ("alpha", "Issue-3")]
    assert all(isinstance(f, actuals.Finished) for f in week.issues)
    # The reader's own slot, whole, for #235 to pool its later fields from.
    assert [f.slot for f in week.issues] == [read["alpha", "Issue-1"], read["alpha", "Issue-3"]]
    assert week.issues[0].slot is read["alpha", "Issue-1"]
    assert got["beta"][5].issues[0].slot is read["beta", "Issue-1"]


def test_pace_across_pools_dated_sites(tmp_path):
    sites = {"alpha": done("Issue-1", "Issue-2"), "beta": done("Issue-1", "Issue-2"),
             "gamma": done("Issue-1", "Issue-2")}
    slots = {
        ("alpha", "Issue-1"): seen_slot(3600, 1000, events=(closed("2026-01-06"),)),
        ("alpha", "Issue-2"): seen_slot(7200, 3000, events=(closed("2026-01-07"),)),
        ("beta", "Issue-1"): seen_slot(1800, 500, events=(closed("2026-01-08"),)),
        ("beta", "Issue-2"): seen_slot(1800, 500, events=(closed("2025-12-10"),)),
        # gamma's event history was not read for one object, so its site is no_events: its dated issue
        # is in its own rows and in no pooled row.
        ("gamma", "Issue-1"): seen_slot(36000, 9000, events=(closed("2026-01-06"),)),
        ("gamma", "Issue-2"): seen_slot(3600, 100, events=None),
    }
    result = built(tmp_path, sites, slots)
    summary = actuals.effort_summary(result, DAY, 4)
    assert summary.sites["gamma"].state == actuals.NO_EVENTS
    pace = actuals.pace_per_finished_issue(result, DAY)
    assert members(pace["gamma"])[5] == [("gamma", "Issue-1")]
    across = actuals.pace_across(pace, summary, DAY)
    assert [row.monday for row in across.weeks] == MONDAYS
    assert [row.partial for row in across.weeks] == [False] * 7 + [True]
    assert [row.issues for row in across.weeks] == [a.issues + b.issues for a, b in zip(pace["alpha"], pace["beta"])]
    assert members(across.weeks) == [[], [("beta", "Issue-2")], [], [], [],
                                     [("alpha", "Issue-1"), ("alpha", "Issue-2"), ("beta", "Issue-1")], [], []]
    week = across.weeks[5]
    # 1 h, 2 h and half an hour of the operator's time, twice that of the agent's, over three issues.
    assert week.count == 3
    assert week.operator_h == (3600 + 7200 + 1800) / 3600 / 3
    assert week.agent_h == (7200 + 14400 + 3600) / 3600 / 3
    assert week.tokens == 4500 / 3
    assert (across.sites, across.left_out) == (2, 1)
    # No site to pool: eight dated, empty weeks.
    empty = actuals.pace_across({}, summary, DAY)
    assert placed(empty.weeks) == [(monday, monday == MONDAYS[-1], []) for monday in MONDAYS]
    assert (empty.sites, empty.left_out) == (0, 0)


# --- the model (Task 2) ------------------------------------------------------------------------


def test_build_attaches_pace(tmp_path, monkeypatch):
    seen = {}
    spied(monkeypatch, view, "render_strategic", seen)
    not_rendered(monkeypatch, "gamma")
    result, _, error = write_all(dated_build(tmp_path, {"gamma": done("Issue-1")},
                                             {("gamma", "Issue-1"): spent(3600, closed("2026-01-13"))}))
    assert error is None and result.strategic_error is None
    model = seen["render_strategic"]
    pace = actuals.pace_per_finished_issue(result, AS_OF)
    assert list(pace) == ["alpha", "beta"]
    # Each built panel holds its own site's rows: the two differ.
    assert pace["alpha"] != pace["beta"]
    assert model.panels["alpha"].pace == pace["alpha"] and model.panels["beta"].pace == pace["beta"]
    assert model.panels["gamma"].pace is None
    assert model.pace_all == actuals.pace_across(pace, model.effort, AS_OF)
    assert model.pace_all.sites == 2 and model.pace_all.weeks[6].count == 2


def test_nothing_attached_has_no_pace(tmp_path):
    result = dated_build(tmp_path)
    for model in (strategic_model(result),
                  strategic.attach_effort(strategic_model(result), actuals.effort_summary(result, AS_OF, 4),
                                          actuals.attention_per_finished_issue(result, AS_OF), None, None)):
        assert model.pace_all is None
        assert [panel.pace for panel in model.panels.values()] == [None, None]


def test_attach_effort_requires_pace(tmp_path):
    result = dated_build(tmp_path)
    with pytest.raises(TypeError):
        strategic.attach_effort(strategic_model(result), actuals.effort_summary(result, AS_OF, 4),
                                actuals.attention_per_finished_issue(result, AS_OF))


def test_no_built_site_has_no_pace_all(tmp_path, monkeypatch):
    seen = {}
    spied(monkeypatch, view, "render_strategic", seen)
    not_rendered(monkeypatch, "alpha", "beta")
    result, _, error = write_all(dated_build(tmp_path))
    assert result.strategic_error is None
    model = seen["render_strategic"]
    assert model.pace_all is None
    assert [panel.pace for panel in model.panels.values()] == [None, None]


@pytest.mark.parametrize("name", ["pace_per_finished_issue", "pace_across"])
def test_pace_fault_fails_the_strategic_page(tmp_path, monkeypatch, name):
    """A fault in the weekly rows is a model fault: no strategic page."""
    import test_actuals as ta

    def broken(*args, **kwargs):
        raise ValueError("x")

    built_ = effort_build(tmp_path, "alpha = 50, beta = 50", *ta.FIXTURES["partial"])
    monkeypatch.setattr(actuals, name, broken)
    result, written, error = write_all(built_)
    assert error is None and result.strategic_error == "cannot render strategic.html: ValueError: x"
    assert not (tmp_path / "out" / "strategic.html").exists()
