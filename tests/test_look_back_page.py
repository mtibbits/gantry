"""The look-back page (#299): gantry/views/look_back.py, drawn from constructed documents.

The page is only the view's output: tests/test_look_back_build.py has the pages a build writes (#300).
Every page here is drawn from a document that went through the portfolio reader (helpers_look_back).
docs/look-back.md states the page.
"""

import copy
import re
import time as time_module
from datetime import datetime, timedelta, timezone, tzinfo

import pytest

import helpers_portfolio as hp
from gantry import phases
from gantry.actuals import NO_DATA_NONE
from gantry.look_back import WeekSpan
from gantry.portfolio_json import map_document
from gantry.views import look_back as view
from gantry.views import nav
from gantry.views.worksite import render_page
from helpers_look_back import (G, STAMP, T, WEEK, at, draw, long_month, look_of, many, merge, page_of, row, spans,
                               typical_week, worst_week)
from page_safety import HOSTILE, assert_no_external_resources, assert_page_safe, page_findings
from page_script.harness import Planted, open_page
from test_look_back import AFTER, EDT, END, EST, START, Eastern, closed, full_document, of_document, reads, stamp, work, written
from test_leaf_pane import blocks, media, rule
from test_leafbox import page_style
from test_worksite_page import by_id, find, text_of, tree, write

NM = "not measured"


def has_id(t, ident):
    return any(el["attrs"].get("id") == ident for el in t.elements)


def said(t, ident):
    """The text of the element with this id."""
    return text_of(t, by_id(t, ident))


def items(t, ident):
    """The text of each li under the element with this id."""
    return [text_of(t, i) for i in find(t, "li", within=by_id(t, ident))]


def rows(t):
    """The cells of each row of the table of finished issues, each cell its list of lines."""
    out = []
    for r in find(t, "tr", within=by_id(t, "issues"))[1:]:
        cells = []
        for c in find(t, "td", within=r):
            divs = find(t, "div", within=c)
            cells.append([text_of(t, d) for d in divs])
        out.append(cells)
    return out


# --- the page rules -------------------------------------------------------------------------------


def test_rules_allow_a_pattern():
    svg = '<svg><defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse"{}></pattern></defs></svg>'
    assert page_findings(svg.format("")) == []
    (found,) = page_findings(svg.format(' patternTransform="rotate(45)"'))
    assert (found.rule, found.tag, found.attr) == ("attribute", "pattern", "patterntransform")


# --- the heading ----------------------------------------------------------------------------------

COVERING = ("covering sessions from hosts: {}; only sessions whose archives reached this build machine are counted; "
            "only issues that are leaves of a built site are shown")


@pytest.mark.verifies("gantry:FR-32")
def test_heading():
    t = tree(page_of())
    assert text_of(t, find(t, "h1")[0]) == "Look-back"
    assert text_of(t, find(t, "p", ["stamp"])[0]) == STAMP
    assert said(t, "range") == "Mon 2026-11-09 00:00 to Mon 2026-11-16 00:00"
    assert said(t, "zone") == "24-hour times, at offset -05:00"
    assert said(t, "coverage").endswith(COVERING.format("gannet, tern")) and "as of 2026-" in said(t, "coverage")
    assert said(tree(page_of(sample_mode=True)), "coverage") == "actuals " + COVERING.format("gannet, tern")
    assert find(tree(page_of(stamp="")), "p", ["stamp"]) == []


def test_sample_mode_links_home():
    assert page_of(sample_mode=True).count(f'{STAMP} <a class="home-link" href="../">About Gantry</a></p>') == 1
    assert "home-link" not in page_of()


def test_heading_of_an_open_stretch():
    t = tree(page_of(reference=at(63.5)))
    assert said(t, "range") == "Mon 2026-11-09 00:00 to Wed 2026-11-11 15:30, not over yet"


def test_heading_across_a_clock_change():
    zone = Eastern()
    t = tree(page_of(start=datetime(2026, 10, 26, tzinfo=zone), end=datetime(2026, 11, 2, tzinfo=zone), zone=zone))
    assert said(t, "range") == "Mon 2026-10-26 00:00 to Mon 2026-11-02 00:00"
    assert said(t, "zone") == "24-hour times, at offset -04:00, then -05:00 after the clock change"


def test_the_build_machine_is_named():
    known = [("x", "Issue-1", work(*merge(10), hosts=("local",), spans=spans((2, 6, G)))),
             ("x", "Issue-2", work(*merge(12), hosts=(T,), spans=spans((2, 6, T))))]
    t = tree(page_of(known, sample_mode=True))
    assert said(t, "coverage") == "actuals " + COVERING.format("gannet (the build machine), tern")
    unnamed = [("x", "Issue-1", work(*merge(10), hosts=("local",)))]
    t = tree(page_of(unnamed, sample_mode=True))
    assert said(t, "coverage") == "actuals " + COVERING.format("the build machine")
    assert rows(t)[0][1] == ["the build machine"]
    assert items(t, "strip")[-1] == "no issue worked on, the build machine: not measured"


# --- the strip ------------------------------------------------------------------------------------

HIGH = '"Perhaps too high" means that some hours on that machine are not measured.'


@pytest.mark.verifies("gantry:FR-32")
def test_strip():
    t = tree(page_of())
    assert items(t, "strip") == ["5 issues finished", "32 h busy", "20 h waiting for the operator",
                                 "134 h no issue worked on, gannet (perhaps too high)",
                                 "160 h no issue worked on, tern (perhaps too high)"]
    assert said(t, "waiting-note") == (
        "Waiting counts every hour from the end of a turn to the reply, nights included; waits under three minutes "
        "are left out. Hours in which an issue waited do not count as \"no issue worked on\". Work with no issue is not "
        "seen here, so \"no issue worked on\" does not mean that the machine was idle.")
    assert not has_id(t, "made-note")
    assert said(t, "high-note") == HIGH


def strip_of(*slots, **how):
    return items(tree(page_of([("x", f"Issue-{n}", slot) for n, slot in enumerate(slots, 1)], **how)), "strip")


@pytest.mark.verifies("gantry:FR-32", "gantry:SR-6")
def test_strip_when_a_figure_is_not_measured():
    both = work(*merge(10), hosts=(G,), spans=spans((2, 6, G)))
    page = page_of([("x", "Issue-1", both)])
    assert items(tree(page), "strip") == ["1 issue finished", "4 h busy", "0 h waiting for the operator",
                                          "164 h no issue worked on, gannet"]
    assert "erhaps too high" not in page
    no_waiting = {"busy": spans((2, 6, G))["busy"]}
    assert strip_of(work(*merge(10), hosts=(G,), spans=no_waiting)) == [
        "1 issue finished", "4 h busy", "hours waiting for the operator: not measured",
        "no issue worked on, gannet: not measured"]
    no_busy = {"waiting": spans(waiting=[(2, 6, G)])["waiting"]}
    assert strip_of(work(*merge(10), hosts=(G,), spans=no_busy)) == [
        "1 issue finished", "busy hours: not measured", "4 h waiting for the operator",
        "no issue worked on, gannet: not measured"]
    # One machine is measured and the other is not, and the mark is on neither figure that is absent.
    assert strip_of(both, work(*merge(12), hosts=(T,))) == [
        "2 issues finished", "4 h busy", "0 h waiting for the operator", "164 h no issue worked on, gannet",
        "no issue worked on, tern: not measured"]


@pytest.mark.verifies("gantry:FR-32", "gantry:SR-6")
def test_strip_and_table_agree_on_waiting():
    # Worked on gannet and waited on tern, which has no row: the wait is in both.
    slot = work(row(1, "revision_started"), *merge(60), hosts=(G, T), spans=spans((2, 6, G), waiting=[(10, 50, T)]))
    t = tree(page_of([("x", "Issue-1", slot)]))
    assert items(t, "strip")[1:3] == ["4 h busy", "40 h waiting for the operator"]
    assert rows(t)[0][6] == ["40"] and [lane[0] for lane in lane_texts(t)] == ["gannet"]
    # An issue that only waited in the week and is still open.
    t = tree(page_of([(" ", "Issue-1", work(hosts=(G,), spans=spans((-30, -20, G), waiting=[(-20, 100, G)])))]))
    assert items(t, "strip") == ["0 issues finished", "0 h busy", "100 h waiting for the operator"]


def test_actuals_made_before_the_end():
    note = ("The actuals were made before the end of the time shown, and nothing later is in these figures. So hours can "
            "be too low, and \"no issue worked on\" too high.")
    assert said(tree(page_of(made=at(24))), "made-note") == note
    # In sample mode the time the actuals were made is the time the sample tool ran, which is no part
    # of the sample data: the page leaves the note out, as it leaves the time out (#300).
    assert not has_id(tree(page_of(made=at(24), sample_mode=True)), "made-note")
    assert not has_id(tree(page_of(made=END)), "made-note")
    assert said(tree(page_of(reference=at(63.5), made=at(63))), "made-note") == note


NOT_READ = ("x", "Issue-9", hp.slot(events=None, sessions=((G, "-work", "id-0"),)))


@pytest.mark.verifies("gantry:FR-32", "gantry:SR-6")
def test_strip_when_a_site_is_not_counted():
    good = ("x", "Issue-1", work(*merge(10), hosts=(G,), spans=spans((2, 6, G))))
    assert items(tree(page_of({"harbor": [good], "orchard": [NOT_READ]})), "strip")[0] == (
        "1 issue finished, leaving out 1 site")
    assert items(tree(page_of({"harbor": [good], "orchard": [NOT_READ], "quarry": [NOT_READ]})), "strip")[0] == (
        "1 issue finished, leaving out 2 sites")
    assert items(tree(page_of({"orchard": [NOT_READ]})), "strip")[0] == "issues finished: not known"


# --- the table ------------------------------------------------------------------------------------


@pytest.mark.verifies("gantry:FR-32")
def test_table():
    t = tree(page_of())
    heads = [text_of(t, i) for i in find(t, "th", within=by_id(t, "issues"))]
    assert heads == ["Issue", "Machine", "Started", "Finished", "Ended", "Busy, h", "Waiting, h", "Parked, h",
                     "1 plan, h", "2 implement, h", "3 check, h", "4 merge, h", "5 wrap up, h", "Revisions"]
    assert text_of(t, find(t, "h2", within=by_id(t, "finished"))[0]) == "Finished issues, in order of finishing"
    assert said(t, "table-note") == (
        "Waiting overlaps the phases, so the columns do not add up. The waiting at the top can be larger than the sum of "
        "this column, because it has the waits of issues not in this table and waits after an issue's end. It can be "
        "smaller, because waits at the same time on one machine and site count once there. \"Day only\" means that the "
        "records give a date and no time.")
    got = rows(t)
    assert got == [
        [["Issue-7", "quarry", "Title of Issue-7"], ["tern"], ["Sun 2026-11-08 04:00", "before the time shown"],
         ["Mon 2026-11-09 20:00"], ["Mon 2026-11-09 20:00"], ["4"], ["0"], ["0"],
         ["20"], ["0"], ["0"], ["0"], ["0"], ["1"]],
        [["Issue-3", "orchard", "Title of Issue-3"],
         ["gannet", "gannet: busy 10 h, waiting 0 h", "tern: busy 4 h, waiting 0 h"],
         ["Tue 2026-11-10 06:00"], ["Wed 2026-11-11 06:00"], ["Wed 2026-11-11 12:00"], ["14"], ["0"], ["0"],
         ["0"], ["20"], ["0"], ["0"], ["10"], ["1"]],
        [["Issue-4", "harbor", "Title of Issue-4"], ["gannet"], ["Mon 2026-11-09 12:00"], ["Thu 2026-11-12 12:00"],
         ["Thu 2026-11-12 12:00"], ["2"], ["0"], ["24"], ["12"], ["36"], ["0"], ["0"], ["0"], ["1"]],
        [["Issue-11", "harbor", "Title of Issue-11"], ["machine not known"], [NM], ["Fri 2026-11-13, day only"],
         ["Fri 2026-11-13, day only"], [NM], [NM], [NM], [NM], [NM], [NM], [NM], [NM], ["0"]],
        [["Issue-10", "harbor", "Title of Issue-10"], ["gannet"], ["Thu 2026-11-12 18:00"], ["Sat 2026-11-14 06:00"],
         ["Sat 2026-11-14 06:00"], ["2"], ["20"], ["0"], ["0"], ["6"], ["30"], ["0"], ["0"], ["1"]]]
    assert all(line for cells in got for cell in cells for line in cell)
    body = find(t, "tr", within=by_id(t, "issues"))[1:]
    assert [t.elements[i]["attrs"]["data-item"] for i in body] == ["0", "1", "2", "3", "4"]


def test_table_of_an_issue_cut_at_the_end():
    t = tree(page_of([("x", "Issue-1", work(row(160, "revision_started"), *merge(166), row(170, "step_done", "cleanup"),
                                           hosts=(G,)))]))
    assert rows(t)[0][4] == ["Mon 2026-11-16 02:00", "after the time shown"]


def test_day_only_shows_no_time():
    # At +09:00 the end of the UTC date is the next local day: the date is the one the records gave.
    east = timezone(timedelta(hours=9))
    page = page_of([("x", "Issue-1", work(closed("2026-11-13"), row(200, "step_note"), hosts=(G,)))], zone=east)
    assert rows(tree(page))[0][2:5] == [["Fri 2026-11-13, day only"]] * 3
    assert "23:59" not in page.split('<script type="application/json"')[0]


def test_time_across_a_clock_change():
    # The week's own offset is stated at the top; a time outside it that has another carries its own.
    zone = Eastern()
    monday = datetime(2026, 11, 2, tzinfo=zone)
    cut = work(("2026-10-31T16:00:00Z", "revision_started", "source"), ("2026-11-02T15:00:00Z", "mr_merged", "source"),
               hosts=(G,))
    t = tree(page_of([("x", "Issue-1", cut)], start=monday, end=monday + timedelta(days=7), zone=zone))
    assert said(t, "zone") == "24-hour times, at offset -05:00"
    assert rows(t)[0][2:4] == [["Sat 2026-10-31 12:00 -04:00", "before the time shown"], ["Mon 2026-11-02 10:00"]]
    late = work(("2026-10-30T16:00:00Z", "mr_merged", "source"), ("2026-11-01T16:00:00Z", "step_done", "source", "cleanup", 1),
                hosts=(G,))
    t = tree(page_of([("x", "Issue-1", late)], start=datetime(2026, 10, 24, tzinfo=EDT),
                     end=datetime(2026, 10, 31, tzinfo=EDT), zone=zone))
    assert said(t, "zone") == "24-hour times, at offset -04:00"
    assert rows(t)[0][3:5] == [["Fri 2026-10-30 12:00"], ["Sun 2026-11-01 11:00 -05:00", "after the time shown"]]


class Folding(Eastern):
    """Eastern with the hour that the clock shows twice, as zoneinfo has it."""

    def dst(self, when):
        if when.replace(tzinfo=None, minute=0, second=0, fold=0) == datetime(2026, 11, 1, 1):
            return timedelta(hours=1 - when.fold)
        return super().dst(when)

    def fromutc(self, when):
        utc = when.replace(tzinfo=None)
        summer = datetime(2026, 3, 8, 7) <= utc < datetime(2026, 11, 1, 6)
        local = when + timedelta(hours=-4 if summer else -5)
        return local.replace(fold=int(datetime(2026, 11, 1, 6) <= utc < datetime(2026, 11, 1, 7)))


def test_a_time_that_comes_twice_has_its_offset():
    # The clock goes back at 06:00Z on 2026-11-01, so 01:30 and 01:10 there are 40 minutes apart in that order.
    zone = Folding()
    slot = work(("2026-11-01T04:30:00Z", "revision_started", "source"), ("2026-11-01T05:30:00Z", "step_done", "source", "draft", 1),
                ("2026-11-01T06:10:00Z", "mr_merged", "source"), ("2026-11-01T07:10:00Z", "step_done", "source", "cleanup", 1),
                hosts=(G,))
    first = work(("2026-11-01T05:30:00Z", "revision_started", "source"), ("2026-11-01T07:00:00Z", "mr_merged", "source"),
                 hosts=(G,))
    t = tree(page_of([("x", "Issue-1", slot), ("x", "Issue-2", first)], start=datetime(2026, 10, 26, tzinfo=zone),
                     end=datetime(2026, 11, 2, tzinfo=zone), zone=zone))
    assert rows(t)[0][2:5] == [["Sun 2026-11-01 00:30"], ["Sun 2026-11-01 01:10 -05:00"], ["Sun 2026-11-01 02:10"]]
    assert rows(t)[1][2:4] == [["Sun 2026-11-01 01:30 -04:00"], ["Sun 2026-11-01 02:00"]]


def test_a_time_at_neither_ends_offset_has_its_own():
    # From winter to winter: the heading gives -05:00, and a summer time says that it is not that.
    zone = Eastern()
    slot = work(("2026-07-01T16:00:00Z", "revision_started", "source"), ("2026-12-01T17:00:00Z", "mr_merged", "source"),
                hosts=(G,))
    t = tree(page_of([("x", "Issue-1", slot)], start=datetime(2026, 1, 5, tzinfo=zone), end=datetime(2026, 12, 7, tzinfo=zone),
                     reference=AFTER + timedelta(days=30), zone=zone))
    assert said(t, "zone") == "24-hour times, at offset -05:00"
    assert rows(t)[0][2:4] == [["Wed 2026-07-01 12:00 -04:00"], ["Tue 2026-12-01 12:00"]]


@pytest.mark.verifies("gantry:FR-32", "gantry:SR-6")
def test_not_measured_cells():
    no_name = work(row(4, "revision_started"), row(6, "parked"), row(8, "resumed"), *merge(10), hosts=(G,))
    cells = rows(tree(page_of([("x", "Issue-1", no_name)])))[0]
    assert cells[5:13] == [[NM], [NM], ["2"], *[[NM]] * 5]
    no_start = rows(tree(page_of([("x", "Issue-1", work(closed("2026-11-13"), hosts=(G,)))])))[0]
    # The date alone is no start: it is said, and with it go the parked and the phase hours.
    assert no_start[2] == [NM] and no_start[7:13] == [[NM]] * 6 and no_start[13] == ["0"]


# --- what the figures leave out -------------------------------------------------------------------


def left_out(sites):
    t = tree(page_of(sites))
    return items(t, "left-out") if has_id(t, "left-out") else None


@pytest.mark.verifies("gantry:FR-32", "gantry:SR-6")
def test_left_out_list():
    good = ("x", "Issue-1", work(*merge(10), hosts=(G,), spans=spans((2, 6, G))))
    assert left_out([good]) is None
    t = tree(page_of([good, NOT_READ]))
    assert text_of(t, find(t, "h2", within=by_id(t, "left-out"))[0]) == "Left out of these figures"
    assert items(t, "left-out") == ["harbor: finished issues not counted: no data: event history not read for this site"]
    assert left_out({"harbor": [good], "orchard": [("x", "Issue-9", None)]}) == [
        "orchard: finished issues not counted: no data: no actuals for this site"]
    assert left_out([good, ("x", None, None)]) == ["harbor: 1 finished, day not known"]
    spanless = [("x", f"Issue-{n}", work(*merge(10), hosts=(G,))) for n in (2, 3)]
    assert left_out([good, spanless[0]]) == [
        "1 finished issue without busy or waiting hours, so the totals miss it"]
    assert left_out([good, *spanless]) == [
        "2 finished issues without busy or waiting hours, so the totals miss them"]
    partly = [("x", f"Issue-{n}", work(*merge(10), hosts=(G, T), spans=spans((2, 6, G)))) for n in (7, 8)]
    no_row = "machines the actuals name that have no row here: tern"
    assert left_out([partly[0]]) == [
        "1 finished issue with a machine whose hours are not measured, so the totals can be too low", no_row]
    assert left_out(partly) == [
        "2 finished issues with a machine whose hours are not measured, so the totals can be too low", no_row]
    skipped = [("-", f"Issue-{n}", work(*merge(10), hosts=(G,), spans=spans((2, 6, G)))) for n in (4, 5)]
    assert left_out([good, skipped[0]]) == ["1 skipped issue, not counted as finished"]
    assert left_out([good, *skipped]) == ["2 skipped issues, not counted as finished"]
    assert left_out([good, (" ", "Issue-6", work(hosts=(T, "heron")))]) == [
        "machines the actuals name that have no row here: heron, tern"]
    low = "so busy and waiting hours can be too low and \"no issue worked on\" too high"
    for n, text in ((1, f"1 damaged time record dropped, {low}"), (2, f"2 damaged time records dropped, {low}")):
        damaged = spans((2, 6, G))
        damaged["busy"] += [{"start": "x"}] * n
        assert left_out([("x", "Issue-1", work(*merge(10), hosts=(G,), spans=damaged))]) == [text]


# --- pages with little or nothing -----------------------------------------------------------------


@pytest.mark.verifies("gantry:FR-32", "gantry:SR-6")
def test_no_actuals():
    stale = hp.unavailable(hp.with_actuals(written({"harbor": [("x", "Issue-1", None)]}), {}, generated_at=None),
                           hp.ACTUALS_STALE.format(path="actuals.json"))
    unwired = written({"harbor": [("x", "Issue-1", None)]})
    del unwired["actuals"]
    for doc, reason in ((hp.without_actuals(written(WEEK)), "no data: actuals missing"),
                        (stale, "no data: actuals stale"), (unwired, NO_DATA_NONE)):
        look = of_document(doc)
        assert look.reason == reason
        page = draw(look, sample_mode=True)
        t = tree(page)
        assert said(t, "reason") == look.reason and page.split("<script")[0].count(look.reason) == 1
        assert [find(t, tag) for tag in ("table", "svg", "ul", "h2")] == [[], [], [], []]
        assert not any(has_id(t, ident) for ident in ("strip", "coverage", "time", "finished", "left-out"))
        rest = "".join(text_of(t, i) for i in find(t, "p") if t.elements[i]["attrs"].get("id") not in ("range", "zone")
                       and "stamp" not in t.elements[i]["classes"])
        assert not any(c.isdigit() for c in rest)
        assert said(t, "range") == "Mon 2026-11-09 00:00 to Mon 2026-11-16 00:00"
        assert assert_page_safe(page, [])["look"]["coverage"] == {"hosts": [], "generated_at": None}


def test_no_length():
    now = at(63)
    rows_ = [("x", "Issue-1", work(closed(now.astimezone(timezone.utc).date().isoformat()),
                                   ("2026-11-11T20:00:00Z", "mr_merged", "source"), hosts=(G,)))]
    page = page_of(rows_, start=now, end=END, reference=now)
    t = tree(page)
    assert said(t, "time") == "This time has only just begun, so there is no timeline yet."
    assert [cells[0][0] for cells in rows(t)] == ["Issue-1"] and has_id(t, "strip")
    t = tree(page_of([(" ", "Issue-1", work(hosts=(G,)))], start=now, end=END, reference=now))
    assert said(t, "time") == "This time has only just begun, so there is no timeline yet."
    assert not has_id(t, "issues")


def test_empty_week():
    open_leaf = (" ", "Issue-1", work(hosts=(G,), spans=spans((-30, -20, G))))
    t = tree(page_of([open_leaf]))
    assert said(t, "nothing") == "No issue finished in this time, and no work on an issue was measured in it."
    assert not has_id(t, "issues") and not has_id(t, "none-finished") and not has_id(t, "timeline")
    worked = (" ", "Issue-1", work(hosts=(G,), spans=spans((20, 30, G))))
    t = tree(page_of([worked]))
    assert said(t, "none-finished") == "No issue finished in this time."
    assert not has_id(t, "issues") and not has_id(t, "nothing")
    # Steps in the week and no spans, as in every document until devagent#1343: nothing says that no work was done.
    bare = (" ", "Issue-1", work(row(20, "revision_started"), row(30, "step_done", "draft"), hosts=(G,)))
    t = tree(page_of([bare]))
    assert items(t, "strip")[1] == "busy hours: not measured"
    assert said(t, "nothing") == "No issue finished in this time, and no work on an issue was measured in it."
    for more in (NOT_READ, ("x", None, None)):
        assert said(tree(page_of([bare, more])), "nothing") == (
            "No issue is known to have finished in this time, and no work on an issue was measured in it.")
    # A site that could not be counted may have finished one.
    for more in (NOT_READ, ("x", None, None)):
        assert said(tree(page_of([worked, more])), "none-finished") == "No issue is known to have finished in this time."


# --- the timeline ---------------------------------------------------------------------------------


def attr(t, i, name):
    return t.elements[i]["attrs"][name]


def number(t, i, name):
    return float(attr(t, i, name))


def bars(t):
    """{issue id: its a.bar}, in page order."""
    issues = [cells[0][0] for cells in rows(t)]
    return {issues[int(attr(t, i, "data-item"))]: i for i in find(t, "a", ["bar"])}


def rects(t, a, *classes):
    """(class, x, width) of each rect of these classes in a bar."""
    return [(el["classes"][0], float(el["attrs"]["x"]), float(el["attrs"]["width"]))
            for el in (t.elements[i] for i in find(t, "rect", within=a)) if el["classes"][0] in classes]


def mark_x(t, i):
    """The x that a diamond's path starts from, which is its middle."""
    return float(attr(t, i, "d")[1:].split(",")[0])


FILLS = ("p0", "p1", "p2", "p3", "p4", "p5", "parked")


@pytest.mark.verifies("gantry:FR-32")
def test_bar_positions():
    t = tree(page_of())
    got = {}
    for issue, a in bars(t).items():
        (fin,) = [i for i in find(t, "path", within=a) if set(t.elements[i]["classes"]) & {"fin", "finday"}]
        label = find(t, "text", ["num"], within=a)[0]
        got[issue] = (rects(t, a, *FILLS), rects(t, a, "wait"), (t.elements[fin]["classes"][0], mark_x(t, fin)),
                      len(find(t, "path", ["cut"], within=a)), (attr(t, label, "text-anchor"), number(t, label, "x")))
    assert got == {
        "Issue-4": ([("p1", 252, 72), ("p2", 324, 72), ("parked", 396, 144), ("p2", 540, 144)], [], ("fin", 684), 0,
                    ("start", 693)),
        "Issue-10": ([("p2", 720, 36), ("p3", 756, 180)], [("wait", 768, 120)], ("fin", 936), 0, ("start", 945)),
        "Issue-3": ([("p2", 360, 120), ("p5", 480, 60)], [], ("fin", 504), 0, ("start", 544)),
        "Issue-11": ([], [], ("finday", 870), 0, ("start", 879)),
        "Issue-7": ([("p1", 180, 120)], [], ("fin", 300), 1, ("start", 309))}
    # One frame goes round all of a bar's pieces, and an issue with no start has none.
    assert {issue: rects(t, a, "frame") for issue, a in bars(t).items()} == {
        "Issue-4": [("frame", 252, 432)], "Issue-10": [("frame", 720, 216)], "Issue-3": [("frame", 360, 180)],
        "Issue-11": [], "Issue-7": [("frame", 180, 120)]}


def lane_texts(t):
    """[machine, site, any note] of each lane, in order."""
    return [[text_of(t, i) for cls in ("machine", "site", "note") for i in find(t, "text", [cls], within=g)]
            for g in find(t, "g", ["lane"])]


def test_lanes_in_order():
    t = tree(page_of())
    lanes = find(t, "g", ["lane"])
    assert lane_texts(t) == [
        ["gannet", "harbor"], ["gannet", "orchard"], ["gannet", "quarry", "worked on issues that did not finish in this time"],
        ["tern", "orchard", "worked on issues drawn on another machine"], ["tern", "quarry"],
        ["machine not known", "harbor", "work times not measured"]]
    paths = [[attr(t, i, "d") for i in find(t, "path", ["work"], within=g)] for g in lanes]
    # Issue-4's two hours, then Issue-10's: 12 to 14 and 90 to 92 hours in.
    ys = [d[0].split(",")[1].split("h")[0] for d in paths if d]
    assert paths == [[f"M252,{ys[0]}h12M720,{ys[0]}h12"], [f"M360,{ys[1]}h60"], [f"M780,{ys[2]}h60"],
                     [f"M432,{ys[3]}h24"], [f"M192,{ys[4]}h24"], []]
    assert [len(find(t, "a", ["bar"], within=g)) for g in lanes] == [2, 1, 0, 0, 1, 1]


@pytest.mark.verifies("gantry:FR-32")
def test_row_without_a_bar():
    def note(more, extra=()):
        """The words of tern's lane, where Issue-2 of `more` was worked on, beside a bar on gannet."""
        drawn = ("x", "Issue-1", work(*merge(10), hosts=(G, T), spans=spans((2, 6, G), *extra)))
        (lane,) = [texts for texts in lane_texts(tree(page_of([drawn, *more]))) if texts[0] == T]
        return lane[2]

    on_tern = spans((20, 30, T))
    open_leaf = (" ", "Issue-2", work(hosts=(T,), spans=on_tern))
    assert note([open_leaf]) == "worked on issues that did not finish in this time"
    assert note([], extra=[(7, 8, T)]) == "worked on issues drawn on another machine"
    assert note([open_leaf], extra=[(7, 8, T)]) == (
        "worked on issues that did not finish in this time, and on issues drawn on another machine")
    # Nor did one that finished after the time shown, or before it with its wrap-up inside.
    for hours in (200, -4):
        assert note([("x", "Issue-2", work(*merge(hours), hosts=(T,), spans=on_tern))]) == (
            "worked on issues that did not finish in this time")
    # A finished leaf with no known day may be the one that was worked on, so the row does not say it is not.
    undated = ("x", "Issue-2", work(row(30, "step_note"), hosts=(T,), spans=on_tern))
    assert note([undated]) == "worked on issues not known to have finished in this time"
    assert note([undated], extra=[(7, 8, T)]) == (
        "worked on issues not known to have finished in this time, and on issues drawn on another machine")
    # The same for a site whose history was not read.
    unread = [("x", "Issue-2", work(*merge(40), hosts=(T,), spans=on_tern)), NOT_READ]
    (lane,) = [texts for texts in lane_texts(tree(page_of({"harbor": unread, "quarry": WEEK["quarry"]})))
               if texts[:2] == [T, "harbor"]]
    assert lane[2] == "worked on issues not known to have finished in this time"


def test_a_row_says_when_its_finished_issue_is_not_measured():
    # Another issue's wait makes the row's busy hours 0, and the finished one's are still not known.
    waited = (" ", "Issue-2", work(hosts=(G,), spans=spans(waiting=[(20, 30, G)])))
    t = tree(page_of([("x", "Issue-1", work(*merge(10), hosts=(G,))), waited]))
    assert lane_texts(t) == [["gannet", "harbor", "work times not measured"]]


def box(t, a):
    """(line y, left, right) of a bar with its label."""
    (hit,) = find(t, "rect", ["hit"], within=a)
    return number(t, hit, "y"), number(t, hit, "x"), number(t, hit, "x") + number(t, hit, "width")


def test_overlap_takes_a_new_line():
    assert view._pack([(0, 10), (5, 20)]) == [0, 1]
    assert view._pack([(0, 10), (18, 20)]) == [0, 0] and view._pack([(0, 10), (17, 20)]) == [0, 1]
    # The first line with room is taken, and equal left edges keep the order they came in.
    assert view._pack([(0, 50), (0, 10), (18, 20), (58, 60)]) == [0, 1, 1, 0]
    assert view._pack([(30, 40), (0, 10)]) == [0, 0] and view._pack([]) == []
    t = tree(page_of([("x", f"Issue-{n}", work(row(10, "revision_started"), *merge(20 + n), hosts=(G,))) for n in (1, 2)]))
    first, second = (box(t, a) for a in bars(t).values())
    assert (first[0], second[0]) == (first[0], first[0] + 17)


def test_label_sides():
    def label(*slot_rows, issue="Issue-1"):
        t = tree(page_of([("x", issue, work(*slot_rows, hosts=(G,)))]))
        (a,) = find(t, "a", ["bar"])
        (i,) = find(t, "text", ["num"], within=a)
        return attr(t, i, "text-anchor"), number(t, i, "x"), "on" in t.elements[i]["classes"], text_of(t, i)

    assert label(row(10, "revision_started"), *merge(20)) == ("start", 309, False, "Issue-1")
    # 160 hours in, the mark ends at x 1145 and the label at 1195.9: it goes left of the bar's start.
    assert label(row(150, "revision_started"), *merge(160)) == ("end", 1076, False, "Issue-1")
    cut = (row(-5, "revision_started"), row(170, "step_done", "cleanup"))
    assert label(*cut, *merge(160)) == ("start", 192, True, "Issue-1")
    # Its finish mark, 6 hours in, would touch the label, which moves past it.
    assert label(*cut, *merge(6)) == ("start", 225, True, "Issue-1")
    assert label(row(10, "revision_started"), *merge(20), issue="Issue-1234567890123")[3] == "Issue-12345678\u2026"


def test_wide_names():
    wide = "\u6e2f" * 30
    t = tree(page_of({wide: [("x", wide, work(row(1, "revision_started"), *merge(2), hosts=(wide,),
                                             spans=spans((1, 2, wide))))]}))
    (lane,) = lane_texts(t)
    assert lane == ["\u6e2f" * 11 + "\u2026"] * 2  # 11 of 2 cells and the ellipsis's 2: 24
    (a,) = find(t, "a", ["bar"])
    (label,) = find(t, "text", ["num"], within=a)
    assert text_of(t, label) == "\u6e2f" * 7 + "\u2026"
    assert box(t, a)[2] == pytest.approx(number(t, label, "x") + 16 * 6.7, abs=.11)
    # What was cut is whole in the title.
    assert [text_of(t, i) for i in find(t, "title", within=find(t, "g", ["lane"])[0])][0] == f"{wide}, {wide}"
    assert (view._cells("ab"), view._cells("a\u6e2f"), view._cut("abcd", 4), view._cut("abcde", 4)) == (
        2, 3, "abcd", "ab\u2026")


def test_text_width_is_the_sheets():
    # Labels are placed by a width per character that holds for this size and these fonts.
    css = page_style(page_of())
    assert "#timeline text { font: 11px var(--f-mono);" in css
    assert '--f-mono: ui-monospace, "Cascadia Mono", Consolas, Menlo, monospace;' in css


def test_phase_numbers_and_legend():
    t = tree(page_of())
    four = bars(t)["Issue-4"]
    numbers = [(text_of(t, i), number(t, i, "x")) for i in find(t, "text", ["ph"], within=four)]
    assert numbers == [("1", 288), ("2", 360), ("2", 612)]
    want = [f"{n} {name}" for n, name in enumerate(phases.PHASE_NAMES, 1)]
    legend = find(t, "li", within=by_id(t, "legend"))
    assert items(t, "legend") == [*want, "phase not known", "waiting for the operator", "parked", "finished",
                                  "finished, day only", "goes on outside the time shown", "any issue worked on"]
    for n, i in enumerate(legend[:5], 1):
        assert len(find(t, "rect", [f"p{n}"], within=i)) == 1
    heads = [text_of(t, i) for i in find(t, "th", within=by_id(t, "issues"))]
    assert heads[8:13] == [f"{text}, h" for text in want]
    css = page_style(page_of())
    light, dark = css.split("@media screen and (prefers-color-scheme: dark)")
    for n, (day, night) in enumerate((("#cfe0f7", "#274a75"), ("#f6dfa8", "#6b5115"), ("#c9e8c6", "#2b5c33"),
                                      ("#e2ccf0", "#5a3a72"), ("#d5d9df", "#4a5361")), 1):
        assert f"--p{n}: {day};" in light and f"--p{n}: {night};" in dark and f".p{n} {{ fill: var(--p{n}); }}" in css


def test_unknown_phase():
    t = tree(page_of([("x", "Issue-1", work(row(10, "revision_started"), *merge(20), hosts=(G,)))]))
    (a,) = bars(t).values()
    assert rects(t, a, *FILLS) == [("p0", 240, 60)] and find(t, "text", ["ph"], within=a) == []


def test_phases_show_without_color():
    # Where a piece has no room for its number, its edge is drawn, and the bar's title says the phases in order.
    t = tree(page_of())
    parts, titles = {}, {}
    for issue, a in bars(t).items():
        parts[issue] = [attr(t, i, "d") for i in find(t, "path", ["part"], within=a)]
        titles[issue] = text_of(t, find(t, "title", within=a)[0])
    y = number(t, find(t, "rect", ["frame"], within=bars(t)["Issue-4"])[0], "y")
    assert parts["Issue-4"] == ["".join(f"M{x},{y:g}v12" for x in (324, 396, 540))]
    assert parts["Issue-7"] == parts["Issue-11"] == [] and len(parts["Issue-10"]) == len(parts["Issue-3"]) == 1
    assert titles == {
        "Issue-4": "Issue-4, harbor: Title of Issue-4 (1 plan, 2 implement, parked, 2 implement)",
        "Issue-10": "Issue-10, harbor: Title of Issue-10 (2 implement, 3 check)",
        "Issue-3": "Issue-3, orchard: Title of Issue-3 (2 implement, 5 wrap up)",
        "Issue-11": "Issue-11, harbor: Title of Issue-11", "Issue-7": "Issue-7, quarry: Title of Issue-7 (1 plan)"}
    assert ".part { fill: none; stroke: var(--ink); }" in page_style(page_of())


def test_a_short_piece_is_still_seen():
    t = tree(page_of([("x", "Issue-1", work(row(10, "revision_started"), row(10.05, "step_done", "draft"),
                                           row(20, "step_done", "implement"), *merge(20), hosts=(G,)))]))
    (a,) = bars(t).values()
    assert rects(t, a, *FILLS) == [("p1", 240, 1), ("p2", 240.3, 59.7)]


def days(t):
    """(the x of each midnight's line, {label: its x})."""
    return ([number(t, i, "x1") for i in find(t, "line", ["day"])],
            {text_of(t, i): number(t, i, "x") for i in find(t, "text", ["date"])})


def slots_page(start, end, zone):
    return tree(page_of([("x", "Issue-1", work((stamp(start), "mr_merged", "source"), hosts=(G,)))], start=start,
                        end=end, reference=end + timedelta(days=90), zone=zone))


def test_days():
    week = timedelta(days=7)
    lines, labels = days(slots_page(START, END, EST))
    assert lines == [324, 468, 612, 756, 900, 1044]
    assert labels == {f"{day} 2026-11-{n:02}": 184 + 144 * k for k, (day, n) in enumerate(
        zip(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"), range(9, 16)))}
    friday = datetime(2026, 11, 13, 9, tzinfo=EST)
    lines, labels = days(slots_page(friday, friday + week, EST))
    # The first day has 15 hours, 90 units, and its label does not fit in them.
    assert lines == [270 + 144 * k for k in range(7)] and list(labels)[0] == "Sat 2026-11-14"
    assert "Fri 2026-11-20" not in labels  # 9 hours: it would run past the edge
    lines, labels = days(slots_page(friday, friday + timedelta(hours=3), EST))
    assert (lines, labels) == ([], {"Fri 2026-11-13": 184})


@pytest.mark.parametrize("hour, count", [(0, 30), (9, 31)])
def test_days_of_a_month(hour, count):
    start = datetime(2026, 11, 9, hour, tzinfo=EST)
    lines, labels = days(slots_page(start, start + timedelta(days=31), EST))
    assert len(lines) == count
    xs = list(labels.values())
    assert len(xs) >= 7 and min(b - a for a, b in zip(xs, xs[1:])) >= 14 * 6.7
    assert max(xs) + 14 * 6.7 <= 1188


@pytest.mark.parametrize("first, last, midnights", [
    # 169 hours, then 167: the changed day is the last one, an hour longer or shorter.
    ((2026, 10, 26), (2026, 11, 2), [24, 48, 72, 96, 120, 144]), ((2026, 3, 2), (2026, 3, 9), [24, 48, 72, 96, 120, 144]),
    # The change is on the second day here, so every later midnight moves.
    ((2026, 10, 31), (2026, 11, 7), [24, 49, 73, 97, 121, 145]), ((2026, 3, 7), (2026, 3, 14), [24, 47, 71, 95, 119, 143])])
def test_days_across_a_clock_change(first, last, midnights):
    zone = Eastern()
    lines, _ = days(slots_page(datetime(*first, tzinfo=zone), datetime(*last, tzinfo=zone), zone))
    total = 169 if first[1] == 10 else 167
    assert lines == [round(180 + 1008 * hours / total, 1) for hours in midnights]


class SkipsMidnight(tzinfo):
    """-03:00, and -02:00 from 2026-11-11 00:00, when the clock goes to 01:00."""

    def utcoffset(self, when):
        return timedelta(hours=-3) + self.dst(when)

    def dst(self, when):
        return timedelta(hours=when.replace(tzinfo=None) >= datetime(2026, 11, 11, 1))


def test_a_midnight_the_clock_skips():
    zone = SkipsMidnight()
    lines, _ = days(slots_page(datetime(2026, 11, 10, tzinfo=zone), datetime(2026, 11, 13, tzinfo=zone), zone))
    assert lines == [round(180 + 1008 * hours / 71, 1) for hours in (24, 47)]


@pytest.mark.skipif(not hasattr(time_module, "tzset"), reason="time.tzset is missing")
def test_machine_zone(monkeypatch):
    monkeypatch.setenv("TZ", "EST5EDT,M3.2.0,M11.1.0")
    time_module.tzset()
    try:
        zone = Eastern()
        how = dict(start=datetime(2026, 10, 26, tzinfo=zone), end=datetime(2026, 11, 2, tzinfo=zone))
        assert page_of(**how, zone=None) == page_of(**how, zone=zone)
    finally:
        monkeypatch.undo()
        time_module.tzset()


CROWDS = {"typical": (typical_week, 30), "worst": (worst_week, 30), "month": (long_month, 100)}


@pytest.mark.parametrize("name", CROWDS)
def test_many_issues_keep_apart(name):
    made, count = CROWDS[name]
    t = tree(draw(many(made())))
    lanes = find(t, "g", ["lane"])
    assert (len(find(t, "a", ["bar"])), len(lanes)) == (count, 6)
    bottom = 22
    for g in lanes:
        by_line = {}
        for a in find(t, "a", ["bar"], within=g):
            y, left, right = box(t, a)
            by_line.setdefault(y, []).append((left, right))
            assert 175 <= left and right <= 1193
        (sep,) = find(t, "line", ["sep"], within=g)
        for line in map(sorted, by_line.values()):
            assert all(b[0] - a[1] >= 7.9 for a, b in zip(line, line[1:]))
        ys = sorted(by_line)
        assert ys == [bottom + 5 - 1 + 17 * k for k in range(len(ys))]
        assert number(t, sep, "y1") == bottom + 5 + 17 * len(ys) + 13
        bottom = number(t, sep, "y1")
    assert max(len({box(t, a)[0] for a in find(t, "a", ["bar"], within=g)}) for g in lanes) >= (5 if name == "worst" else 1)


@pytest.mark.parametrize("name", [*CROWDS, "made up"])
def test_numbers_stay_clear(name):
    t = tree(page_of() if name == "made up" else draw(many(CROWDS[name][0]())))
    seen = 0
    for a in find(t, "a", ["bar"]):
        (fin,) = [i for i in find(t, "path", within=a) if set(t.elements[i]["classes"]) & {"fin", "finday"}]
        on = find(t, "text", ["num", "on"], within=a)
        for i in find(t, "text", ["ph"], within=a):
            x = number(t, i, "x")
            assert abs(x - mark_x(t, fin)) >= 9.9
            for label in on:
                left = number(t, label, "x")
                assert x + 3 <= left or left + view._cells(text_of(t, label)) * 6.7 <= x - 3
            seen += 1
    assert seen >= 5


def test_a_number_is_not_under_a_label_or_a_cut_mark():
    slot = work(row(-5, "revision_started"), row(4, "step_done", "draft"), row(10, "step_done", "implement"),
                *merge(160), row(170, "step_done", "cleanup"), hosts=(G,))
    t = tree(page_of([("x", "Issue-1", slot)]))
    (a,) = bars(t).values()
    # The label runs from 192 to 238.9: over plan's middle and implement's.
    assert rects(t, a, *FILLS) == [("p1", 180, 24), ("p2", 204, 36), ("p5", 240, 948)]
    assert [text_of(t, i) for i in find(t, "text", ["ph"], within=a)] == ["5"]
    short = work(row(-5, "revision_started"), row(2.5, "step_done", "draft"), row(20, "step_done", "implement"),
                 *merge(20), hosts=(G,))
    t = tree(page_of([("x", "Issue-1", short)]))
    (a,) = bars(t).values()
    # 15 wide, with its middle at 187.5: the cut mark's arms end at 185.
    assert rects(t, a, *FILLS)[0] == ("p1", 180, 15)
    assert [text_of(t, i) for i in find(t, "text", ["ph"], within=a)] == ["2"]


def test_links_land():
    sites = {**WEEK, "quarry": [*WEEK["quarry"], ("x", "Issue 5/a", work(*merge(30), hosts=(G,)))]}
    doc = written(sites)
    t = tree(draw(of_document(doc)))
    built = {f"sites/{p.name}.html": {el["attrs"].get("id") for el in tree(render_page(
        p.name, p.data, default_unit_hours=6)).elements} for p in map_document(doc).projects}
    hrefs = [attr(t, i, "href") for i in find(t, "a")]
    assert len(hrefs) == 12 and any("%" in href for href in hrefs)
    for href in hrefs:
        path, _, anchor = href.partition("#")
        assert anchor in built[path], href


@pytest.mark.verifies("gantry:FR-32")
@pytest.mark.parametrize("name", [*CROWDS, "made up"])
def test_table_matches_bars(name):
    look = look_of() if name == "made up" else many(CROWDS[name][0]())
    t = tree(draw(look))
    drawn = [attr(t, i, "data-item") for i in find(t, "a", ["bar"])]
    listed = [attr(t, i, "data-item") for i in find(t, "tr") if "data-item" in t.elements[i]["attrs"]]
    assert sorted(drawn, key=int) == listed == [str(n) for n in range(len(look.week.issues))]
    page = view._Page(look, EST)
    unit = 1008 / ((look.end - look.start) / timedelta(hours=1))

    def place(cell):
        """Where the drawing has a cell's time: at the page's edge when it is outside the time shown."""
        if cell[0].endswith("day only"):  # the end of that UTC day
            when = datetime.strptime(cell[0][4:14] + " 23:59:59+0000", "%Y-%m-%d %H:%M:%S%z")
        else:
            when = datetime.strptime(cell[0][4:], "%Y-%m-%d %H:%M").replace(tzinfo=EST)
        return min(max(page.x(when), view.LEFT), view.RIGHT)

    minute = unit / 60 + 1e-6
    for issue, cells in zip(look.week.issues, rows(t), strict=True):
        drawing = view._drawing(page, issue)
        hours = [0.0] * 6  # parked, then the phases, as the columns are
        for left, right, phase, parked in drawing.pieces:
            hours[0 if parked else phase + 1] += (right - left) / unit
        waited = sum(right - left for left, right in drawing.waits) / unit
        said_h = [0.0 if cell == [NM] else float(cell[0]) for cell in cells[6:13]]
        assert [waited, *hours] == pytest.approx(said_h, abs=.0051), issue.issue
        assert place(cells[3]) == pytest.approx(drawing.finish, abs=minute)
        if drawing.pieces:
            assert place(cells[2]) == pytest.approx(drawing.pieces[0][0], abs=minute)
            assert place(cells[4]) == pytest.approx(drawing.pieces[-1][1], abs=minute)
        else:
            assert cells[2] == [NM]


# --- the script, and print ------------------------------------------------------------------------

HINT = ("Point at a bar, or reach it with the Tab key, to see its row of the table at the top or bottom of the window. "
        "Escape closes it.")


def shown(page):
    """The cells' texts of the row in the box, or None when the box is hidden."""
    (box_,) = page.query("#detail")
    return None if "gone" in box_.classes else [cell.text for cell in page.query("#detail tbody td")]


def in_table(page, item):
    return [cell.text for cell in page.query(f'#issues tr[data-item="{item}"] td')]


def bar_at(item):
    return f'#timeline a[data-item="{item}"] .hit'


def test_bar_shows_its_row(node, tmp_path):
    with open_page(write(tmp_path, page_of())) as page:
        (hint,) = page.query("#hint")
        assert hint.text == HINT and "gone" not in hint.classes and shown(page) is None
        page.pointer("pointerover", bar_at(2))
        assert shown(page) == in_table(page, 2) and shown(page)[0].startswith("Issue-4")
        heads = [head.text for head in page.query("#issues th")]
        assert [head.text for head in page.query("#detail th")] == heads and len(heads) == 14
        page.focus('#timeline a[data-item="3"]')
        assert shown(page) == in_table(page, 3) and shown(page)[0].startswith("Issue-11")
        assert [row_.attrs["data-item"] for row_ in page.query("#issues tr.marked")] == ["3"]
        page.drive("bar", "0")
        assert shown(page)[0].startswith("Issue-7") and len(page.query("#detail tbody tr")) == 1


def test_other_targets_change_nothing(node, tmp_path):
    with open_page(write(tmp_path, page_of())) as page:
        page.pointer("pointerover", "#timeline .machine")
        assert shown(page) is None
        page.pointer("pointerover", bar_at(2))
        want = shown(page)
        for target in ("#timeline .machine", "#timeline .date", "#legend li", "#detail td"):
            page.pointer("pointerover", target)
            assert shown(page) == want, target


# The box goes to the half of the window that its bar is not in. jsdom does no layout, so the page is told.
def placed(page, middle, height=800):
    stub = (f"<script>Object.defineProperty(window, 'innerHeight', {{value: {height}}});"
            f"Element.prototype.getBoundingClientRect = () => ({{top: {middle - 7}, height: 14}});</script>")
    return page.replace('<script id="gantry-page">', stub + '<script id="gantry-page">')


@pytest.mark.parametrize("middle, top", [(100, False), (399, False), (401, True), (700, True)])
def test_box_side(node, tmp_path, middle, top):
    with open_page(write(tmp_path, placed(page_of(), middle))) as page:
        page.pointer("pointerover", bar_at(2))
        assert ("top" in page.query("#detail")[0].classes) == top
    css = page_style(page_of())
    assert "#detail { position: fixed; left: 0; right: 0; bottom: 0; max-height: 45vh; overflow: auto;" in css
    assert "#detail.top { top: var(--nav, 0px); bottom: auto; max-height: calc(45vh - var(--nav, 0px)); }" in css


def test_box_closes(node, tmp_path):
    with open_page(write(tmp_path, page_of())) as page:
        for leave in (lambda: page.pointer("pointerover", "#issues td"), lambda: page.pointer("pointerover", "h1"),
                      lambda: page.focus("#issues a"), lambda: page.key("Escape")):
            page.pointer("pointerover", bar_at(2))
            assert shown(page) is not None
            leave()
            assert shown(page) is None and page.query("#issues tr.marked") == []
        page.pointer("pointerover", bar_at(2))
        page.key("a")
        assert shown(page) is not None


def test_a_page_with_no_bars_runs_no_script(node, tmp_path):
    empty = page_of([(" ", "Issue-1", work(hosts=(G,), spans=spans((20, 30, G))))])
    with open_page(write(tmp_path, empty)) as page:
        assert page.query("#hint") == [] and page.query("#detail") == [] and len(page.query("#timeline")) == 1


def test_without_script():
    t = tree(page_of())
    for ident in ("hint", "detail"):
        assert "gone" in t.elements[by_id(t, ident)]["classes"]
    assert find(t, "tr", within=by_id(t, "detail")) == [] and "\n.gone { display: none; }" in page_style(page_of())


def own_print(css):
    """The page's own print rules: the bar's sheet (#292) has a print rule of its own before them."""
    return css.split("@media print {")[-1]


def test_text_stays_readable():
    css = page_style(page_of()).removesuffix(own_print(page_style(page_of())))
    # An issue's id and title have room beside thirteen columns, and no day's line runs through a text.
    assert "td:first-child { min-width: 13rem; }" in css
    assert "#timeline text { font: 11px var(--f-mono); fill: var(--ink); paint-order: stroke; stroke: var(--sheet); stroke-width: 3px; }" in css


def test_print_rules():
    css = page_style(page_of())
    printed = own_print(css)
    assert css.count("@media print {") == 2 and "@page" not in css and "nav { display: none; }" not in printed
    for rule in ("#timeline { max-width: 100%; height: auto; max-height: 4.0in; }", "#finished { break-before: page; }",
                 "#hint, #detail, #weeks { display: none; }", "tr { break-inside: avoid; }", ".plate { overflow: visible; }",
                 "td:first-child { min-width: 6.75rem; }"):
        assert rule in printed, rule
    assert "@media screen and (prefers-color-scheme: dark) {" in css and css.count("prefers-color-scheme") == 1
    # Only a section that has a table starts a page.
    empty = tree(page_of([(" ", "Issue-1", work(hosts=(G,), spans=spans((20, 30, G))))]))
    assert not has_id(empty, "finished") and has_id(empty, "none-finished")


# --- the data block and the docs ------------------------------------------------------------------


def test_data_block():
    data = assert_page_safe(page_of(), [])
    assert data["stamp"] == STAMP
    assert (data["look"]["start"], data["look"]["end"]) == ("2026-11-09T05:00:00Z", "2026-11-16T05:00:00Z")
    first = data["look"]["week"]["issues"][0]
    assert (first["issue"], first["finish"], first["busy_h"]) == ("Issue-7", "2026-11-10T01:00:00Z", 4.0)
    assert data["look"]["coverage"]["generated_at"] is not None
    assert assert_page_safe(page_of(sample_mode=True), [])["look"]["coverage"]["generated_at"] is None


def test_doc_states_the_words():
    doc = " ".join((hp.sp.ROOT / "docs" / "look-back.md").read_text(encoding="utf-8").split())
    assert len(view.WORDS) >= 30
    for text in view.WORDS:
        assert f"`{text}`" in doc, text


# --- safety and purity ----------------------------------------------------------------------------


def hostile_week():
    """A week in which each HOSTILE string is a site, a title, an issue's id and a machine. Each site has a
    finished issue, a lane that finished nothing, a finish with no day and a machine with no row here."""
    nodes, slots = {}, {}
    for h in HOSTILE:
        nodes[h] = [hp.node(h, glyph="x", issue=h), hp.node(h, issue="Issue-2"), hp.node(h, issue="Issue-3"),
                    hp.node(h, glyph="x")]
        slots[h, h] = work(row(10, "revision_started"), *merge(40), hosts=(h,), spans=spans((12, 20, h)))
        slots[h, "Issue-2"] = work(hosts=(f"{h} idle",), spans=spans((60, 70, f"{h} idle")))
        slots[h, "Issue-3"] = work(hosts=(f"{h} off",))
    return of_document(hp.with_actuals(hp.document(*(hp.project(h, *own) for h, own in nodes.items())), slots))


def patterns(t):
    return [(t.elements[i]["tag"], t.elements[i]["attrs"]) for i in find(t, "pattern")]


@pytest.mark.verifies("gantry:FR-32", "gantry:QA-5")
def test_hostile_text(node, tmp_path):
    look = hostile_week()
    # The reader passes every one of them on, so each reaches the page in each place.
    assert sorted(i.issue for i in look.week.issues) == sorted(HOSTILE)
    assert sorted(i.title for i in look.week.issues) == sorted(HOSTILE)
    assert {f"{h} idle" for h in HOSTILE} <= {lane.machine for lane in look.week.lanes}
    assert set(look.week.without_lane) == {f"{h} off" for h in HOSTILE}
    page = draw(look)
    assert_page_safe(page, HOSTILE)
    assert_no_external_resources(page)
    t = tree(page)
    cells = rows(t)
    flat = [" ".join(line.split()) for line in items(t, "left-out")]
    for h in HOSTILE:
        shown_h = " ".join(h.split())
        assert any(shown_h in " ".join(" ".join(row_[0]).split()) for row_ in cells), h
        assert f"{shown_h}: 1 finished, day not known" in flat, h
        assert f"{shown_h} off" in flat[-1], h
    assert patterns(t) == patterns(tree(page_of())) and len(patterns(t)) == 2
    with open_page(write(tmp_path, page)) as live:
        assert live.planted_nodes(HOSTILE) == Planted([], [], [])
        for item in range(len(HOSTILE)):
            live.pointer("pointerover", bar_at(item))
            assert shown(live) == in_table(live, item)
            assert live.planted_nodes(HOSTILE) == Planted([], [], []), item


@pytest.mark.verifies("gantry:FR-32")
def test_same_input_same_bytes():
    assert reads((hp.sp.ROOT / "gantry" / "views" / "look_back.py").read_text(encoding="utf-8")) == []
    for look in (look_of(), of_document(full_document()), many(typical_week()), look_of(reference=START)):
        before = copy.deepcopy(look)
        assert draw(look) == draw(look) == draw(before)
        assert look == before


# --- the links between weeks, and the bar (#300) ----------------------------------------------------


def week(*opens):
    """A week that a build wrote, by the local time it opens at."""
    start = datetime(*opens, tzinfo=EST).astimezone(timezone.utc)
    return WeekSpan(datetime(*opens), start, start + timedelta(days=7), False)


def week_links(page):
    """[(text, href)] of the links between weeks; None when the page has no such line."""
    t = tree(page)
    if not has_id(t, "weeks"):
        return None
    return [(text_of(t, a), t.elements[a]["attrs"]["href"]) for a in find(t, "a", within=by_id(t, "weeks"))]


def test_week_file_names_the_time_the_week_opens():
    assert view.week_file(datetime(2026, 11, 16)) == "look-back-week-20261116T0000.html"
    assert view.week_file(datetime(2026, 10, 30, 9)) == "look-back-week-20261030T0900.html"
    assert view.week_file(datetime(2026, 3, 8, 2, 30)).startswith(nav.LOOK_BACK_PREFIX)


def test_week_links():
    page, before, after = page_of(), week(2026, 11, 2), week(2026, 11, 16, 9)
    both = view.place_weeks(page, before, after)
    assert week_links(both) == [("Week before, from Mon 2026-11-02 00:00", "look-back-week-20261102T0000.html"),
                                ("Week after, from Mon 2026-11-16 09:00", "look-back-week-20261116T0900.html")]
    t = tree(both)
    assert text_of(t, by_id(t, "weeks")) == ("Week before, from Mon 2026-11-02 00:00 \u00b7 "
                                              "Week after, from Mon 2026-11-16 09:00")
    assert t.elements[by_id(t, "weeks")]["tag"] == "p" and len(find(t, "nav")) == 1  # not a second bar
    assert week_links(view.place_weeks(page, before, None)) == [
        ("Week before, from Mon 2026-11-02 00:00", "look-back-week-20261102T0000.html")]
    assert week_links(view.place_weeks(page, None, after)) == [
        ("Week after, from Mon 2026-11-16 09:00", "look-back-week-20261116T0900.html")]
    alone = view.place_weeks(page, None, None)
    assert week_links(alone) is None and view.WEEKS_SLOT not in alone
    assert_page_safe(nav.place(both, (), None), ())


def test_place_weeks_needs_exactly_one_slot():
    for page in ("ab", f"a{view.WEEKS_SLOT}{view.WEEKS_SLOT}b"):
        with pytest.raises(ValueError, match="one "):
            view.place_weeks(page, None, None)


def test_a_record_cannot_hold_the_weeks_slot():
    slot = view.WEEKS_SLOT
    page = page_of({slot: [("x", "Issue-1", work(*merge(30), hosts=(slot,), spans=spans((20, 24, slot))))]})
    assert page.count(slot) == 1 and page.count(nav.SLOT) == 1
    assert week_links(view.place_weeks(page, week(2026, 11, 2), None)) == [
        ("Week before, from Mon 2026-11-02 00:00", "look-back-week-20261102T0000.html")]


def test_the_page_has_the_bar_slot_first():
    page = page_of()
    assert page.count(nav.SLOT) == 1 and page.index("<body>") < page.index(nav.SLOT) < page.index("<main")
    assert nav.css().strip() in page_style(page)


def test_the_title_names_the_week():
    """A tab, a bookmark and a history entry tell one week's page from another's."""
    head = page_of().partition("</head>")[0]
    assert re.findall(r"<title>(.*?)</title>", head) == ["Look-back, week from Mon 2026-11-09 00:00"]


def test_detail_box_starts_below_the_bar():
    """The bar stays in view above everything (z-index 3), so the box that shows a row at the top of the
    window starts under it."""
    top = blocks(re.sub(r"/\*.*?\*/", "", page_style(page_of()), flags=re.S))
    assert rule(top, "#detail.top")["top"] == "var(--nav, 0px)"
    # It is shorter by the bar's height, so it still ends above the middle of the window, where the
    # script puts it only for a bar in the lower half.
    assert rule(top, "#detail.top")["max-height"] == "calc(45vh - var(--nav, 0px))"
    assert int(rule(top, "nav")["z-index"]) > int(rule(top, "#detail")["z-index"])


def test_week_links_are_not_printed():
    """docs/look-back.md promises the first landscape page to the time, the figures and the timeline."""
    assert rule(blocks(own_print(page_style(page_of())).rsplit("}", 1)[0]), "#weeks")["display"] == "none"
