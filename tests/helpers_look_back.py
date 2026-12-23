"""Made-up weeks for the look-back page's tests (#299), and the page drawn from them.

Every page goes from a portfolio document through the reader and look_back() to the view, with the
builders of test_look_back.py. All names are made up. In WEEK every time is in hours from START.
"""

from datetime import timedelta

from gantry.views.look_back import render_look_back
from test_look_back import AFTER, END, EST, START, busy, closed, ev, of_document, stamp, work, written

STAMP = "built 2026-12-01 09:00"
G, T = "gannet", "tern"


def at(hours):
    return START + timedelta(hours=hours)


def row(hours, event, *more):
    """An event row at `hours`; `more` is a finished step's name."""
    return ev(stamp(at(hours)), event, *more, *([1] if more else []))


def merge(hours):
    return row(hours, "mr_merged"), closed(stamp(at(hours))[:10])


def spans(*own, waiting=()):
    """time.spans of (start, end, machine) rows in hours."""
    return busy(*((at(a), at(b), m) for a, b, m in own), waiting=[(at(a), at(b), m) for a, b, m in waiting])


# A parked issue, one that waited, one with no session record, one on two machines that wrapped up after
# its merge, one cut at the week's start, and a lane that worked only on an issue that did not finish.
WEEK = {
    "harbor": [
        ("x", "Issue-4", work(row(12, "revision_started"), row(24, "step_done", "draft"), row(36, "parked"),
                              row(60, "resumed"), row(72, "step_done", "implement"), *merge(84),
                              hosts=(G,), spans=spans((12, 14, G)))),
        ("x", "Issue-10", work(row(90, "revision_started"), row(96, "step_done", "implement"),
                               row(120, "step_done", "ship"), *merge(126),
                               hosts=(G,), spans=spans((90, 92, G), waiting=[(98, 118, G)]))),
        ("x", "Issue-11", work(closed("2026-11-13"), hosts=()))],
    "orchard": [
        ("x", "Issue-3", work(row(30, "revision_started"), row(50, "step_done", "implement"), *merge(54),
                              row(60, "step_done", "cleanup"), hosts=(G, T), spans=spans((30, 40, G), (42, 46, T))))],
    "quarry": [
        ("x", "Issue-7", work(row(-20, "revision_started"), row(10, "step_done", "draft"), *merge(20),
                              hosts=(T,), spans=spans((2, 6, T)))),
        (" ", "Issue-8", work(hosts=(G,), spans=spans((100, 110, G))))],
}


def draw(look, *, zone=EST, stamp=STAMP, sample_mode=False):
    return render_look_back(look, zone=zone, stamp=stamp, sample_mode=sample_mode)


def look_of(sites=WEEK, start=START, end=END, reference=AFTER):
    """look_back() of a document of `sites`, {site: rows}; a list of rows is the site `harbor`'s."""
    return of_document(written(sites if isinstance(sites, dict) else {"harbor": sites}), start, end, reference)


def page_of(sites=WEEK, start=START, end=END, reference=AFTER, **how):
    return draw(look_of(sites, start, end, reference), **how)
