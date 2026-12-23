"""The look-back page (#299): gantry/views/look_back.py, drawn from constructed documents.

The page is only the view's output: no build writes it yet. Every page here is drawn from a document
that went through the portfolio reader (helpers_look_back). docs/look-back.md states the page.
"""

from datetime import datetime, timedelta, timezone

import helpers_portfolio as hp
from gantry.actuals import NO_DATA_NONE
from gantry.views import look_back as view
from helpers_look_back import G, STAMP, T, WEEK, at, draw, merge, page_of, row, spans
from page_safety import assert_page_safe, page_findings
from test_look_back import EDT, END, Eastern, closed, of_document, work, written
from test_worksite_page import by_id, find, text_of, tree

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
            "only issues that are leaves of a built site count")


def test_heading():
    t = tree(page_of())
    assert text_of(t, find(t, "title")[0]) == text_of(t, find(t, "h1")[0]) == "Look-back"
    assert text_of(t, find(t, "p", ["stamp"])[0]) == STAMP
    assert said(t, "range") == "Mon 2026-11-09 00:00 to Mon 2026-11-16 00:00"
    assert said(t, "zone") == "24-hour times, at offset -05:00"
    assert said(t, "coverage").endswith(COVERING.format("gannet, tern")) and "as of 2026-" in said(t, "coverage")
    assert said(tree(page_of(sample_mode=True)), "coverage") == "actuals " + COVERING.format("gannet, tern")
    assert find(tree(page_of(stamp="")), "p", ["stamp"]) == []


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


def test_strip():
    t = tree(page_of())
    assert items(t, "strip") == ["5 issues finished", "32 h busy", "20 h waiting for the operator",
                                 "134 h no issue worked on, gannet (perhaps too high)",
                                 "160 h no issue worked on, tern (perhaps too high)"]
    assert said(t, "waiting-note") == (
        "Waiting counts every hour from the end of a turn to the reply, nights included; waits under three minutes "
        "are left out. Work with no issue is not seen here, so \"no issue worked on\" does not mean that the machine "
        "was idle.")
    assert said(t, "high-note") == HIGH


def strip_of(*slots, **how):
    return items(tree(page_of([("x", f"Issue-{n}", slot) for n, slot in enumerate(slots, 1)], **how)), "strip")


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


NOT_READ = ("x", "Issue-9", hp.slot(events=None, sessions=((G, "-work", "id-0"),)))


def test_strip_when_a_site_is_not_counted():
    good = ("x", "Issue-1", work(*merge(10), hosts=(G,), spans=spans((2, 6, G))))
    assert items(tree(page_of({"harbor": [good], "orchard": [NOT_READ]})), "strip")[0] == (
        "1 issue finished, leaving out 1 site")
    assert items(tree(page_of({"harbor": [good], "orchard": [NOT_READ], "quarry": [NOT_READ]})), "strip")[0] == (
        "1 issue finished, leaving out 2 sites")
    assert items(tree(page_of({"orchard": [NOT_READ]})), "strip")[0] == "issues finished: not known"


# --- the table ------------------------------------------------------------------------------------


def test_table():
    t = tree(page_of())
    heads = [text_of(t, i) for i in find(t, "th", within=by_id(t, "issues"))]
    assert heads == ["Issue", "Machine", "Started", "Finished", "Ended", "Busy, h", "Waiting, h", "Parked, h",
                     "1 plan, h", "2 implement, h", "3 check, h", "4 merge, h", "5 wrap up, h", "Revisions"]
    assert text_of(t, find(t, "h2", within=by_id(t, "finished"))[0]) == "Finished issues, in order of finishing"
    assert said(t, "table-note") == (
        "Waiting overlaps the phases, so the columns do not add up. The waiting at the top can be larger than the sum "
        'of this column. "Day only" means that the records give a date and no time.')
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
    skipped = [("-", f"Issue-{n}", work(*merge(10), hosts=(G,), spans=spans((2, 6, G)))) for n in (4, 5)]
    assert left_out([good, skipped[0]]) == ["1 skipped issue, not counted as finished"]
    assert left_out([good, *skipped]) == ["2 skipped issues, not counted as finished"]
    assert left_out([good, (" ", "Issue-6", work(hosts=(T, "heron")))]) == [
        "machines the actuals name that have no row here: heron, tern"]
    for n, text in ((1, "1 damaged time record dropped, so hours can be too low"),
                    (2, "2 damaged time records dropped, so hours can be too low")):
        damaged = spans((2, 6, G))
        damaged["busy"] += [{"start": "x"}] * n
        assert left_out([("x", "Issue-1", work(*merge(10), hosts=(G,), spans=damaged))]) == [text]


# --- pages with little or nothing -----------------------------------------------------------------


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
    assert said(t, "nothing") == "The records show no issue worked on or finished in this time."
    assert not has_id(t, "issues") and not has_id(t, "none-finished") and not has_id(t, "timeline")
    worked = (" ", "Issue-1", work(hosts=(G,), spans=spans((20, 30, G))))
    t = tree(page_of([worked]))
    assert said(t, "none-finished") == "No issue finished in this time."
    assert not has_id(t, "issues") and not has_id(t, "nothing")
    # A site that could not be counted may have finished one.
    for more in (NOT_READ, ("x", None, None)):
        assert said(tree(page_of([worked, more])), "none-finished") == "No issue is known to have finished in this time."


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
