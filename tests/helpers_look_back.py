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


def look_of(sites=WEEK, start=START, end=END, reference=AFTER, made=None):
    """look_back() of a document of `sites`, {site: rows}; a list of rows is the site `harbor`'s. Its
    actuals were `made` at the reference time unless said."""
    doc = written(sites if isinstance(sites, dict) else {"harbor": sites}, made=stamp(made or reference))
    return of_document(doc, start, end, reference)


def page_of(sites=WEEK, start=START, end=END, reference=AFTER, made=None, **how):
    return draw(look_of(sites, start, end, reference, made), **how)


# --- many issues ----------------------------------------------------------------------------------

LANES = (("gannet", "harbor"), ("gannet", "orchard"), ("tern", "harbor"), ("tern", "quarry"), ("heron", "quarry"),
         ("heron", "orchard"))


def _busy_week(n, finish, length):
    """`n` finished issues over the six LANES in turn: issue k finishes at finish(k) hours and took
    length(k). Each has all its steps, and every seventh was parked."""
    sites = {"harbor": [], "orchard": [], "quarry": []}
    for k in range(n):
        machine, site = LANES[k % len(LANES)]
        end, took = finish(k), length(k)
        start = end - took
        rows = [row(start, "revision_started"), row(start + took * .2, "step_done", "draft"),
                row(start + took * .55, "step_done", "implement"), row(start + took * .85, "step_done", "ship"),
                *merge(end), row(end + took * .05, "step_done", "cleanup")]
        if k % 7 == 3:
            rows += [row(start + took * .3, "parked"), row(start + took * .5, "resumed")]
        own = [(start + took * i / 6, start + took * (i / 6 + .1), machine) for i in range(6)]
        sites[site].append(("x", f"Issue-{100 + k}", work(
            *rows, hosts=(machine,), spans=spans(*own, waiting=[(start + took * .6, start + took * .8, machine)]))))
    return sites


# Each gives its sites and its days. Finishes and lengths spread by fixed steps that share no factor, so nothing lines up.
def typical_week():
    return _busy_week(30, lambda k: 4 + (k * 37 % 160) + k / 7, lambda k: (2, 4, 6, 10, 20, 40, 70)[k * 5 % 7]), 7


def worst_week():
    """All thirty overlap, so five lines in every lane."""
    return _busy_week(30, lambda k: 100 + k / 5, lambda k: 60), 7


def long_month():
    return _busy_week(100, lambda k: 4 + (k * 173 % 735) + k / 9, lambda k: (2, 4, 6, 10, 20, 40, 70)[k * 5 % 7]), 31


def many(made, **more):
    """look_back() of one of the above; `more` adds sites."""
    sites, days = made
    return look_of({**sites, **more}, end=START + timedelta(days=days), reference=AFTER + timedelta(days=30))


def write_pages(folder):
    """The pages to look at (Issue-299's check by eye): the made-up week and the crowded ones. The worst
    week has the longest strip: every machine marked, a site left out and a known build machine."""
    local = {"quarry": [*worst_week()[0]["quarry"], ("x", "Issue-1", work(*merge(30), hosts=("local",),
                                                                         spans=spans((20, 24, G)))),
                        ("x", "Issue-2", work(closed("2026-11-13"), hosts=()))],
             "bakery": [("x", "Issue-9", work(*merge(30), hosts=(G,))), (" ", "Issue-3", None),
                        (" ", "Issue-5", {**work(hosts=(G,)), "milestones": None})]}
    looks = {"made-up": look_of(), "typical": many(typical_week()), "worst": many(worst_week(), **local),
             "month": many(long_month())}
    for name, look in looks.items():
        (folder / f"{name}.html").write_text(draw(look), encoding="utf-8", newline="\n")
    return list(looks)
