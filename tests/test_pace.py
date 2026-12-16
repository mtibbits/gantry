"""Agent time, operator time and tokens per finished issue, week by week (#234, FR-31).

In order: the derivation (gantry/actuals.py's week rows, built with test_actuals' builders and
read directly), the model the build attaches them to, the two blocks and the data block on the
strategic page, and the demo.
"""

import json
import re
from dataclasses import replace
from datetime import date

import pytest

import helpers_portfolio as hp
from gantry import actuals, strategic
from gantry.build import write_all
from gantry.strategic import strategic_model
from gantry.views import strategic as view
from helpers_strategic import page_data
from page_safety import HOSTILE, assert_page_safe
from test_actuals import (ACTUALS_SOURCE, DAY, FIXTURES, NO_ACTUALS, NO_SEEN_SLOT, actuals_path, built, demo_pages,
                          done, event, half_up, leaves, not_rendered, one_decimal, page_of, seen_slot, spent, texts,
                          unseen_slot, without_weeks, written)
from test_strategic import effort_build, spied
from test_strategic_page import figures as page_figures
from test_strategic_page import panel_of, panels
from test_worksite_page import by_id, find, text_of, tree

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


@pytest.mark.verifies("gantry:FR-31")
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
    # A close on the first Monday is in the first row: the window's start is inclusive.
    (one,) = actuals.pace_per_finished_issue(result, date(2026, 1, 21), weeks=1).values()
    assert placed(one) == [(date(2026, 1, 19), True, [("alpha", "Issue-2")])]


@pytest.mark.verifies("gantry:FR-31", "gantry:EI-5")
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


@pytest.mark.verifies("gantry:FR-31")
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
    assert tmp_path / "out" / "strategic.html" not in written and not (tmp_path / "out" / "strategic.html").exists()


# --- the page and the data block (Task 3) --------------------------------------------------------

NOTE = ("each issue counts whole in the week it finished; per issue, not per line of change; "
        "weeks with few issues swing widely")
EVENTS_REASON = "no data: event history not read for this site"
NO_SITE = "no data: no site's finished issues can be dated here"
STALE = hp.ACTUALS_STALE.format(path="devagent-home/actuals.json")
NONE_TO = [f"week of {monday}: none" for monday in MONDAYS[:-1]]
ALPHA_ROW = "week of 2026-01-12: agent 1.5 h, operator 0.3 h, 1,500,001 tokens per finished issue (2 issues)"
BETA_DECEMBER = "week of 2025-12-29: agent 2 h, operator 1 h, 500 tokens per finished issue (1 issue)"
BETA_LAST = "week of 2026-01-19 to 2026-01-21: agent 18 h, operator 9 h, 6,000,000 tokens per finished issue (1 issue)"
ALPHA = [*NONE_TO[:6], ALPHA_ROW, "week of 2026-01-19 to 2026-01-21: none"]
BETA = [*NONE_TO[:4], BETA_DECEMBER, NONE_TO[5], NONE_TO[6], BETA_LAST]
ACROSS = [*NONE_TO[:4], BETA_DECEMBER, NONE_TO[5], ALPHA_ROW, BETA_LAST]
# A site whose event history was not read for one object: no_events, with a dated issue all the same.
NO_EVENTS_SITE = (done("Issue-1", "Issue-2"),
                  {"Issue-1": seen_slot(36000, 9000, events=(closed("2026-01-13"),)),
                   "Issue-2": seen_slot(3600, 100, events=None)})
PACE_TEXT = re.compile(r"week of [0-9-]+( to [0-9-]+)?: (none|agent .* per finished issue \([0-9]+ issues?\))\Z")


def no_events(*names):
    """(sites, slots) adding a no_events site of each of `names`."""
    return ({name: NO_EVENTS_SITE[0] for name in names},
            {(name, issue): slot for name in names for issue, slot in NO_EVENTS_SITE[1].items()})


def page(folder, sites, slots, edit=None, as_of="2026-01-21"):
    """strategic.html's text, written for built(folder, sites, slots, edit) as of `as_of`."""
    result, _, error = write_all(built(folder, sites, slots, edit, as_of=as_of))
    assert error is None and result.strategic_error is None
    return (folder / "out" / "strategic.html").read_bytes().decode("utf-8")


def dated_page(folder, sites=None, slots=None, edit=None):
    return page(folder, {**DATED[0], **(sites or {})}, {**DATED[1], **(slots or {})}, edit)


def all_no_events_page(folder):
    return page(folder, *no_events("alpha", "beta"))


def stale_page(tmp_path):
    return page_of(tmp_path, "whole", edit=lambda doc: hp.unavailable(doc, STALE))[0]


def site_block(t, site):
    (div,) = find(t, "div", ("pace",), panel_of(t, site))
    return div


def labels(t, within):
    return [text_of(t, i) for i in find(t, "p", ("label",), within)]


def siblings(t, i):
    parent = t.elements[i]["parent"]
    return [j for j, el in enumerate(t.elements) if el["parent"] == parent]


@pytest.mark.verifies("gantry:FR-31")
def test_site_block_rows_on_page(tmp_path):
    t = tree(dated_page(tmp_path, {"sun": done("Issue-1")},
                        {("sun", "Issue-1"): spent(3600, closed("2026-01-18T23:59:59Z"))}))
    assert texts(t, "pace", panel_of(t, "alpha")) == ALPHA
    assert texts(t, "pace", panel_of(t, "beta")) == BETA
    rows = texts(t, "pace", panel_of(t, "sun"))
    assert len(rows) == 8 and rows[0] == "week of 2025-12-01: none"
    assert rows[-1].startswith("week of 2026-01-19 to 2026-01-21")
    # Closed on the Sunday: in the week of its Monday.
    assert rows[6] == "week of 2026-01-12: agent 2 h, operator 1 h, 100 tokens per finished issue (1 issue)"
    li = panel_of(t, "alpha")
    for fig in page_figures(t, "pace", li):
        row = t.elements[fig]["parent"]
        assert t.elements[row]["tag"] == "li"
        assert find(t, "ul", ("pace",)).count(t.elements[row]["parent"]) == 1
    # The block comes after the attention counts, its heading first.
    block = site_block(t, "alpha")
    (undated,) = page_figures(t, "finished-undated", li)
    heading = find(t, "p", ("label",), block)[0]
    assert text_of(t, heading) == "per finished issue, week by week" and heading > undated


def test_row_text_rounds_half_up(tmp_path):
    t = tree(dated_page(tmp_path))
    # 0.25 h reads 0.3, and 1,500,000.5 tokens read 1,500,001.
    assert texts(t, "pace", panel_of(t, "alpha"))[6] == ALPHA_ROW
    beta = texts(t, "pace", panel_of(t, "beta"))
    assert beta[4].endswith("(1 issue)")
    # Whole hours read bare.
    assert ", operator 9 h, " in beta[7]


def test_pace_note_text(tmp_path):
    t = t_events = tree(dated_page(tmp_path, *no_events("gamma")))
    block = site_block(t, "alpha")
    (ul,) = find(t, "ul", ("pace",), block)
    assert labels(t, block) == ["per finished issue, week by week", NOTE]
    assert find(t, "p", ("label",), block)[1] > ul
    # Across sites, with no site left out, the same note.
    t = tree(dated_page(tmp_path / "all"))
    assert labels(t, by_id(t, "pace-all")) == ["per finished issue across built sites, week by week", NOTE]
    # A block that reads a reason has its heading and its reason, and no note.
    t = t_events
    gamma = site_block(t, "gamma")
    assert labels(t, gamma) == ["per finished issue, week by week"]
    assert texts(t, "pace", gamma) == [EVENTS_REASON] and NOTE not in text_of(t, gamma)
    t = tree(all_no_events_page(tmp_path / "fallback"))
    section = by_id(t, "pace-all")
    assert labels(t, section) == ["per finished issue across built sites, week by week"]
    assert texts(t, "pace-all", section) == [NO_SITE] and NOTE not in text_of(t, section)


@pytest.mark.verifies("gantry:FR-31")
def test_across_block_on_page(tmp_path):
    for name, extra in (("two", ({}, {})), ("events", no_events("gamma"))):
        t = tree(dated_page(tmp_path / name, *extra))
        section = by_id(t, "pace-all")
        assert t.elements[section]["tag"] == "section" and len(find(t, "ul", ("pace",), section)) == 1
        around = siblings(t, section)
        at = around.index(section)
        assert (around[at - 1], around[at + 1]) == (by_id(t, "fires-no-site"), by_id(t, "groups"))
        # The pooled weeks: a no_events site adds nothing to them.
        assert texts(t, "pace-all", section) == ACROSS, name
        assert texts(t, "pace-all") == ACROSS


def test_left_out_note_and_count(tmp_path):
    text = dated_page(tmp_path / "one", *no_events("gamma"))
    t = tree(text)
    assert labels(t, by_id(t, "pace-all"))[-1] == NOTE + ", leaving out 1 site whose finished issues cannot be dated here"
    assert page_data(text)["pace_all"]["left_out"] == 1
    gamma = site_block(t, "gamma")
    assert texts(t, "pace", gamma) == [EVENTS_REASON] and labels(t, gamma) == ["per finished issue, week by week"]
    text = dated_page(tmp_path / "two", *no_events("gamma", "delta"))
    t = tree(text)
    assert labels(t, by_id(t, "pace-all"))[-1] == NOTE + ", leaving out 2 sites whose finished issues cannot be dated here"
    assert page_data(text)["pace_all"]["left_out"] == 2


def test_across_fallback_reason(tmp_path):
    text = all_no_events_page(tmp_path)
    t = tree(text)
    section = by_id(t, "pace-all")
    assert texts(t, "pace-all") == [NO_SITE]
    assert find(t, "li", (), section) == [] and find(t, "ul", (), section) == []
    assert page_data(text)["pace_all"]["left_out"] == 2


@pytest.mark.parametrize("message, slots, reason", [
    (hp.ACTUALS_UNUSABLE.format(path="{path}", detail="actuals_version 2.0 is not major 1"), FIXTURES["partial"][1],
     "no data: actuals invalid"),
    (hp.ACTUALS_UNREADABLE.format(path="{path}", detail="Expecting value: line 1 column 1 (char 0)"),
     FIXTURES["partial"][1], "no data: actuals unreadable"),
    (hp.ACTUALS_MISSING, FIXTURES["partial"][1], "no data: actuals missing"),
    (hp.ACTUALS_STALE, FIXTURES["partial"][1], "no data: actuals stale"),
    (None, NO_SEEN_SLOT, NO_ACTUALS),
    (None, None, NO_ACTUALS),
], ids=["invalid", "unreadable", "missing", "stale", "no-seen-slot", "without-actuals"])
@pytest.mark.verifies("gantry:FR-31", "gantry:SR-6")
def test_pace_no_data_pages(tmp_path, message, slots, reason):
    path = actuals_path(tmp_path)
    edit = None if message is None else (lambda doc: hp.unavailable(doc, message.format(path=path)))
    text, _ = written(tmp_path / "tree", FIXTURES["partial"][0], slots, edit=edit)
    t = tree(text)
    assert texts(t, "pace") == [reason, reason] and texts(t, "pace-all") == [reason]
    assert [fig for kind in ("pace", "pace-all") for fig in texts(t, kind) if PACE_TEXT.match(fig)] == []
    assert find(t, "ul", ("pace",)) == []
    data = page_data(text)
    assert data["pace_all"]["left_out"] == 0


@pytest.mark.verifies("gantry:SR-6")
def test_no_events_site_reads_its_reason(tmp_path):
    text, _ = page_of(tmp_path, "no_events")
    t = tree(text)
    alpha = panel_of(t, "alpha")
    assert texts(t, "pace", alpha) == [EVENTS_REASON] == texts(t, "attention", alpha)
    assert len(texts(t, "pace", panel_of(t, "beta"))) == 8


def test_no_built_site_draws_no_across_block(tmp_path, monkeypatch):
    not_rendered(monkeypatch, "alpha", "beta")
    text = dated_page(tmp_path)
    t = tree(text)
    assert [el for el in t.elements if el["attrs"].get("id") == "pace-all"] == []
    data = page_data(text)
    assert data["pace_all"] is None and [entry["pace"] for entry in data["panels"]] == [None, None]


def test_pace_figures_kind_and_source(tmp_path):
    assert "pace" in view.FIGURE_KINDS and "pace-all" in view.FIGURE_KINDS
    pages = {"complete": page_of(tmp_path, "complete")[0], "no_events": page_of(tmp_path, "no_events")[0],
             "all_no_events": all_no_events_page(tmp_path / "fallback"), "stale": stale_page(tmp_path / "stale"),
             "dated": dated_page(tmp_path / "dated", *no_events("gamma"))}
    for name, text in pages.items():
        t = tree(text)
        for kind in ("pace", "pace-all"):
            for fig in page_figures(t, kind):
                attrs = t.elements[fig]["attrs"]
                assert attrs["data-source"] == ACTUALS_SOURCE and "data-unestimated" not in attrs, name
                after = t.elements[fig + 1]
                assert after["classes"] == ["source"] and text_of(t, fig + 1) == ACTUALS_SOURCE, name
        drawn = 0
        for _, li in panels(t):
            count = len(page_figures(t, "pace", li))
            if find(t, "div", ("effort",), li):
                assert count in (8, 1), name
            else:
                assert count == 0, name
            drawn += count
        assert drawn == len(page_figures(t, "pace")) and drawn > 0, name
        assert len(page_figures(t, "pace-all")) in (8, 1), name


def test_pace_data_block(tmp_path, monkeypatch):
    not_rendered(monkeypatch, "epsilon")
    text = dated_page(tmp_path / "dated", {**no_events("delta")[0], "epsilon": done("Issue-1")}, no_events("delta")[1])
    data = page_data(text)
    entry = {p["site"]: p["pace"] for p in data["panels"]}
    keys = {"monday", "partial", "count", "agent_h", "operator_h", "tokens", "no_data", "tests_pct", "ci_pct",
            "model_pct", "fable_pct", "split_no_data"}
    no_split = dict.fromkeys(("tests_pct", "ci_pct", "model_pct", "fable_pct", "split_no_data"))  # #235
    assert set(entry["alpha"]) == {"weeks"} and len(entry["alpha"]["weeks"]) == 8
    assert all(set(week) == keys for site in ("alpha", "beta", "delta") for week in entry[site]["weeks"])
    assert set(data["pace_all"]) == {"weeks", "left_out"} and all(set(w) == keys for w in data["pace_all"]["weeks"])
    week = entry["alpha"]["weeks"][6]
    assert week == {"monday": "2026-01-12", "partial": False, "count": 2, "agent_h": 1.5, "operator_h": 0.25,
                    "tokens": 1500000.5, "no_data": None, **no_split,
                    "split_no_data": ["no breakdown of busy time", "no breakdown of tokens"]}
    assert entry["alpha"]["weeks"][7] == {"monday": "2026-01-19", "partial": True, "count": 0, "agent_h": None,
                                          "operator_h": None, "tokens": None, "no_data": None, **no_split}
    assert entry["epsilon"] is None
    # Under the site's reason: no count and no mean, though the site has a dated issue.
    assert [(w["count"], w["agent_h"], w["operator_h"], w["tokens"], w["no_data"]) for w in entry["delta"]["weeks"]] == [
        (0, None, None, None, EVENTS_REASON)] * 8
    assert [w["count"] for w in data["pace_all"]["weeks"]] == [0, 0, 0, 0, 1, 0, 2, 1]
    assert data["pace_all"]["left_out"] == 1
    # The stale page: every entry carries the page's reason, and no site is left out.
    data = page_data(stale_page(tmp_path / "stale"))
    weeks = [w for p in data["panels"] for w in p["pace"]["weeks"]] + data["pace_all"]["weeks"]
    assert len(weeks) == 16 and {(w["no_data"], w["count"], w["agent_h"]) for w in weeks} == {
        ("no data: actuals stale", 0, None)}
    assert data["pace_all"]["left_out"] == 0
    # A model the build attached nothing to.
    result = built(tmp_path / "bare", *DATED, as_of="2026-01-21")
    data = page_data(view.render_strategic(result, strategic_model(result), week_link=None))
    assert data["pace_all"] is None and [p["pace"] for p in data["panels"]] == [None, None]


def week_label(week, as_of):
    return f"week of {week['monday']}" + (f" to {as_of}" if week["partial"] else "")


def rebuilt(week, as_of):
    """A week entry's figure text, rebuilt from its numbers as the page rounds them."""
    if not week["count"]:
        assert (week["agent_h"], week["operator_h"], week["tokens"]) == (None, None, None)
        return f"{week_label(week, as_of)}: none"
    n = week["count"]
    return (f"{week_label(week, as_of)}: agent {one_decimal(week['agent_h'])} h, operator "
            f"{one_decimal(week['operator_h'])} h, {half_up(week['tokens']):,} tokens per finished issue "
            f"({n} issue{'s' if n != 1 else ''})")


def assert_pace_matches_figures(text, built_sites=None):
    """Each `pace` and `pace_all` entry reads as its figures do; returns how many rows were rebuilt."""
    t, data = tree(text), page_data(text)
    as_of, made = data["as_of"], 0

    def check(weeks, shown):
        nonlocal made
        reasons = {week["no_data"] for week in weeks}
        if reasons != {None}:
            (reason,) = reasons
            assert shown == [reason]
            return
        assert shown == [rebuilt(week, as_of) for week in weeks]
        made += sum(week["count"] > 0 for week in weeks)

    for entry in data["panels"]:
        if entry["pace"] is not None:
            check(entry["pace"]["weeks"], texts(t, "pace", panel_of(t, entry["site"])))
    across = data["pace_all"]
    sections = [el for el in t.elements if el["attrs"].get("id") == "pace-all"]
    assert (across is None) == (sections == [])
    if across is not None:
        section = by_id(t, "pace-all")
        check(across["weeks"], texts(t, "pace-all", section))
        if find(t, "ul", ("pace",), section):
            clause = re.search(r", leaving out ([0-9]+) sites? whose", labels(t, section)[-1])
            assert across["left_out"] == (int(clause.group(1)) if clause else 0)
        elif built_sites is not None:
            assert across["left_out"] == built_sites
    return made


def test_pace_data_matches_figures(tmp_path):
    for name in FIXTURES:
        if name != "strays":  # its delta is built here: the not_rendered patch is the test's own
            assert_pace_matches_figures(page_of(tmp_path, name)[0])
    assert assert_pace_matches_figures(dated_page(tmp_path / "dated")) > 0
    assert_pace_matches_figures(dated_page(tmp_path / "left", *no_events("gamma")))
    assert_pace_matches_figures(all_no_events_page(tmp_path / "fallback"), built_sites=2)
    assert_pace_matches_figures(stale_page(tmp_path / "stale"))


def rendered_twice(monkeypatch):
    """Spy on render_strategic: each call's page, and the same model's page with no weekly rows."""
    real, pages = view.render_strategic, []

    def spy(result, model, **kwargs):
        text = real(result, model, **kwargs)
        bare = strategic.replace_panels(model, {name: replace(p, pace=None) for name, p in model.panels.items()},
                                        pace_all=None)
        pages.append((model, text, real(result, bare, **kwargs)))
        return text

    monkeypatch.setattr(view, "render_strategic", spy)
    return pages


def assert_only_pace_differs(model, text, bare):
    blocks = text.count('<div class="pace">')
    sections = text.count('<section id="pace-all" class="effort">')
    t = tree(bare)
    drawn = len([li for _, li in panels(t) if find(t, "div", ("effort",), li)])
    assert (blocks, sections) == (drawn, int(model.effort is not None and model.pace_all is not None))
    assert without_weeks(text) == without_weeks(bare)
    return blocks + sections


def test_pace_changes_nothing_else(tmp_path, monkeypatch):
    pages = rendered_twice(monkeypatch)
    for name in FIXTURES:
        if name != "strays":
            page_of(tmp_path, name)
    dated_page(tmp_path / "dated", *no_events("gamma"))
    stale_page(tmp_path / "stale")
    demo_pages(tmp_path / "demo", monkeypatch)
    demo_pages(tmp_path / "bare-demo", monkeypatch, actuals=False)
    assert len(pages) == len(FIXTURES) - 1 + 4
    assert all(assert_only_pace_differs(*found) > 0 for found in pages)


@pytest.mark.verifies("gantry:QA-5")
def test_pace_hostile(tmp_path):
    h = HOSTILE
    sites = {"alpha": done(h[1], h[6], "Issue-3"), "beta": done("Issue-1")}
    slots = {
        ("alpha", h[1]): hp.slot(sessions=((h[0], h[2], "0b7c2f1e-5d1a-4c55-9a43-3f1d2e8b9c10"),),
                                 time=(3600, 7200), tokens=1234567.5,
                                 events=(("2026-01-13T09:00:00Z", "closed", h[4]),)),
        ("alpha", h[6]): unseen_slot(events=(("2026-01-13T09:00:00Z", "closed", h[4]),)),
        ("alpha", h[10]): seen_slot(3600, 1000, host=h[3]),
        ("beta", "Issue-1"): seen_slot(3600, 600, events=(closed("2026-01-14"),), host=h[3]),
    }
    text = page(tmp_path, sites, slots)
    data = assert_page_safe(text, [h[0], h[3], h[1], h[6]])
    t = tree(text)
    hosts_and_ids = [h[0], h[3], h[1], h[6], h[10], "gantrypwn"]
    for block in [site_block(t, "alpha"), site_block(t, "beta"), by_id(t, "pace-all")]:
        assert [value for value in hosts_and_ids if value in text_of(t, block)] == []
    found = json.dumps([p["pace"] for p in data["panels"]] + [data["pace_all"]])
    assert [value for value in hosts_and_ids if value in found or json.dumps(value)[1:-1] in found] == []
    assert texts(t, "pace", panel_of(t, "alpha"))[6] == (
        "week of 2026-01-12: agent 2 h, operator 1 h, 1,234,568 tokens per finished issue (1 issue)")


# --- the demo (Task 4) --------------------------------------------------------------------------

DEMO_ROW = "week of 2026-01-05: agent 9 h, operator 5 h, 6,000,000 tokens per finished issue (1 issue)"
DEMO_NONE = [f"week of {monday}: none" for monday in MONDAYS[:-1]] + ["week of 2026-01-19 to 2026-01-20: none"]
DEMO_HARBOR = [*DEMO_NONE[:5], DEMO_ROW, *DEMO_NONE[6:]]


def test_demo_pace(tmp_path, monkeypatch):
    _, t, text = demo_pages(tmp_path, monkeypatch)
    harbor = [li for name, li in panels(t) if name == "harbor"]
    assert len(harbor) == 2  # harbor serves two requirements: two panels, each with its block
    assert [texts(t, "pace", li) for li in harbor] == [DEMO_HARBOR, DEMO_HARBOR]
    for site in ("orchard", "quarry", "lighthouse"):
        assert texts(t, "pace", panel_of(t, site)) == DEMO_NONE, site
    section = by_id(t, "pace-all")
    assert texts(t, "pace-all", section) == DEMO_HARBOR and labels(t, section)[-1] == NOTE
    data = page_data(text)
    assert data["pace_all"]["left_out"] == 0
    assert [w["count"] for w in data["pace_all"]["weeks"]] == [0, 0, 0, 0, 0, 1, 0, 0]
    week = data["pace_all"]["weeks"][5]
    assert (week["monday"], week["agent_h"], week["operator_h"], week["tokens"]) == ("2026-01-05", 9, 5, 6000000)
    (entry,) = [p["pace"] for p in data["panels"] if p["site"] == "harbor"]
    assert [(w["count"], w["agent_h"], w["operator_h"], w["tokens"]) for w in entry["weeks"]] == [
        (w["count"], w["agent_h"], w["operator_h"], w["tokens"]) for w in data["pace_all"]["weeks"]]


def test_without_actuals_demo_pace(tmp_path, monkeypatch):
    _, t, text = demo_pages(tmp_path, monkeypatch, actuals=False)
    reason = "no data: actuals missing"
    assert texts(t, "pace") == [reason] * 5 and texts(t, "pace-all") == [reason]
    data = page_data(text)
    weeks = [w for p in data["panels"] if p["pace"] is not None for w in p["pace"]["weeks"]]
    weeks += data["pace_all"]["weeks"]
    assert len(weeks) == 8 * 5 and {(w["count"], w["no_data"]) for w in weeks} == {(0, reason)}
    assert data["pace_all"]["left_out"] == 0


def test_doc_defines_agent_time_as_the_issue_does():
    """The weekly rows' agent time is devagent's agent_wall_s: the spans in which a session worked on
    the issue, idle gaps cut, not the whole time a session was held."""
    from helpers_docs import markdown_text, section
    from test_strategic_page import ROOT

    text = " ".join(section(markdown_text(ROOT / "docs" / "strategic-page.md"),
                            "### Agent time, operator time and tokens per finished issue, week by week").split())
    assert "the wall-clock spans in which a session worked on the issue, idle gaps cut" in text
