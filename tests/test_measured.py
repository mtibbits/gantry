"""A site's measured attention ratio (#40): gantry/measured.py's records from constructed inputs.

In order: which issues count and which are used, the median and the minimum, the not-measured
reasons, the validation of each issue's times, and the texts docs/week-plan.md states.
"""

import json
import math
from datetime import date, timedelta
from types import MappingProxyType, SimpleNamespace

import pytest

from commit_check import path_form_hits
import helpers_portfolio as hp
from gantry import actuals, measured, strategic
from gantry.attention import SiteRatio, rate_problem
from gantry.portfolio_json import ActualsInput, IssueActuals
from test_actuals import actuals_path, built, event, leaves, not_rendered, session

DAY = date(2026, 1, 20)  # every build is measured as of this day unless a test says otherwise
CLOSED = event("2026-01-10T09:00:00Z", "closed")
HOUR = 3600
BASIS7 = "measured from actuals as seen by this build machine (7 issues)"


def used(operator_s, agent_s, *, events=(CLOSED,), sessions=None):
    """A slot that counts: one session, the given times, and a `closed` row before DAY unless
    `events` says otherwise."""
    return hp.slot(sessions=session("h1") if sessions is None else sessions, time=(operator_s, agent_s),
                   tokens=100, events=events)


def ratio_slot(ratio):
    """A slot whose operator time over agent time is `ratio`, over one agent hour."""
    return used(round(ratio * HOUR), HOUR)


def ids(count, start=1):
    return [f"Issue-{n}" for n in range(start, start + count)]


def site(ratios, *extra):
    """(leaves, slots) of a site with one done leaf per ratio of `ratios` (Issue-1 on), then the
    (glyph, issue, slot) rows of `extra`, each a leaf and, when its slot is not None, a slot."""
    names = ids(len(ratios))
    pairs = [("x", name) for name in names] + [(glyph, issue) for glyph, issue, _ in extra]
    slots = {name: ratio_slot(r) for name, r in zip(names, ratios)}
    slots.update({issue: slot for _, issue, slot in extra if slot is not None})
    return leaves(*pairs), slots


def measure(folder, sites, as_of=DAY, edit=None, actuals_on=True):
    """measured_ratios, as of `as_of`, of the build of `sites` ({name: (leaves, {issue: slot})})."""
    slots = {(name, issue): slot for name, (_, held) in sites.items() for issue, slot in held.items()}
    result = built(folder, {name: tree for name, (tree, _) in sites.items()}, slots if actuals_on else None, edit)
    return measured.measured_ratios(result, as_of)


def one(tmp_path, ratios, *extra, as_of=DAY):
    """The record of a single site `alpha` built from site(ratios, *extra)."""
    return measure(tmp_path / "b", {"alpha": site(ratios, *extra)}, as_of)["alpha"]


def figures(record):
    return (record.value, record.n, record.left_out_zero_agent, record.left_out_unusable, record.reason)


# --- counting and the median ------------------------------------------------------------------


@pytest.mark.verifies("gantry:FR-18")
def test_median_of_seven_used_issues(tmp_path):
    got = one(tmp_path, [0.1, 0.2, 0.25, 0.4, 0.5, 0.75, 1.0])
    assert figures(got) == (0.4, 7, 0, 0, None)
    assert got.min == 5 and got.source == "actuals"
    assert got.basis == BASIS7
    assert got.site_ratio == SiteRatio(0.4, "measured", n=7, basis=BASIS7)


def test_even_n_takes_mean_of_middle_two(tmp_path):
    got = one(tmp_path, [1.0, 0.1, 0.5, 0.25, 0.75, 0.2])
    assert got.value == (0.25 + 0.5) / 2 and got.n == 6


def test_zero_agent_time_left_out_and_tallied(tmp_path):
    got = one(tmp_path, [0.1, 0.2, 0.3, 0.4, 0.5], ("x", "Issue-6", used(HOUR, 0)))
    assert figures(got) == (0.3, 5, 1, 0, None)
    assert got.basis == "measured from actuals as seen by this build machine (5 issues); 1 left out with no agent time"


def test_zero_operator_time_is_used(tmp_path):
    got = one(tmp_path, [0.0, 0.2, 0.3, 0.4, 0.5, 0.6])
    assert got.n == 6 and got.value == (0.3 + 0.4) / 2
    without = one(tmp_path / "w", [0.2, 0.3, 0.4, 0.5, 0.6])
    assert without.value == 0.4  # the 0 moves the median


NOT_COUNTED = {
    "no session": ("x", "Issue-6", used(HOUR, HOUR, sessions=())),
    "no object": ("x", "Issue-6", None),
    "open issue": (" ", "Issue-6", used(HOUR, HOUR, events=(event("2026-01-10T09:00:00Z"),))),
    "closed row, open leaf": (" ", "Issue-6", used(HOUR, HOUR)),
    "closed row, skipped leaf": ("-", "Issue-6", used(HOUR, HOUR)),
    "only step_done": ("x", "Issue-6", used(HOUR, HOUR, events=(event("2026-01-10T09:00:00Z"),))),
    "only mr_merged": ("x", "Issue-6", used(HOUR, HOUR, events=(event("2026-01-10T09:00:00Z", "mr_merged"),))),
    "closed after the as-of date": ("x", "Issue-6", used(HOUR, HOUR, events=(event("2026-01-21", "closed"),))),
}


@pytest.mark.parametrize("case", NOT_COUNTED, ids=list(NOT_COUNTED))
def test_not_counted(tmp_path, case):
    got = one(tmp_path, [0.1, 0.2, 0.3, 0.4, 0.5], NOT_COUNTED[case])
    assert figures(got) == (0.3, 5, 0, 0, None)


@pytest.mark.parametrize("at", ["2026-01-20T23:30:00-05:00", "2026-01-21T01:00:00+05:30"])
def test_close_on_as_of_in_offset_counted_as_25_dates_it(tmp_path, at):
    extra = ("x", "Issue-5", used(HOUR, HOUR, events=(event(at, "closed"),)))
    for as_of in (DAY, DAY + timedelta(days=1)):
        got = one(tmp_path / str(as_of), [0.1, 0.2, 0.3, 0.4], extra, as_of=as_of)
        counted = actuals.event_date(at) <= as_of
        assert got.n == (5 if counted else 4), (at, as_of)
    # Each direction is reached: the -05:00 row counts on DAY, the +05:30 one only the day after.
    assert (actuals.event_date(at) == DAY) == at.endswith("-05:00")


def test_duplicate_issue_counted_once_by_first_leaf(tmp_path):
    good = [0.1, 0.2, 0.3, 0.4, 0.5]
    first_done = one(tmp_path / "a", good, ("x", "Issue-6", used(HOUR, HOUR)), (" ", "Issue-6", None))
    assert first_done.n == 6
    first_open = one(tmp_path / "b", good, (" ", "Issue-6", used(HOUR, HOUR)), ("x", "Issue-6", None))
    assert first_open.n == 5


@pytest.mark.verifies("gantry:FR-18")
def test_four_used_issues_fewer_than_five(tmp_path):
    got = one(tmp_path, [0.1, 0.2, 0.3, 0.4])
    assert figures(got) == (None, 4, 0, 0, "4 issues, fewer than 5")
    assert got.site_ratio is None and got.basis is None


def test_minimum_after_leaving_out(tmp_path):
    got = one(tmp_path, [0.1, 0.2, 0.3, 0.4], ("x", "Issue-5", used(HOUR, 0)))
    assert figures(got) == (None, 4, 1, 0, "4 issues, fewer than 5")


def test_reason_count_forms(tmp_path):
    assert one(tmp_path / "one", [0.3]).reason == "1 issue, fewer than 5"
    # Done leaves with ids and event history, none with a `closed` row.
    step = used(HOUR, HOUR, events=(event("2026-01-10T09:00:00Z"),))
    got = one(tmp_path / "none", [], ("x", "Issue-1", step), ("x", "Issue-2", step))
    assert figures(got) == (None, 0, 0, 0, "0 issues, fewer than 5")


def test_reason_no_actuals(tmp_path):
    got = measure(tmp_path, {"alpha": site([0.1, 0.2, 0.3, 0.4, 0.5]), "beta": site([0.2])}, actuals_on=False)
    assert [figures(r) for r in got.values()] == [(None, 0, 0, 0, "no actuals in the portfolio JSON")] * 2


def test_reason_no_issue_ids(tmp_path):
    # Done leaves with no `issue:`, beside an open leaf that has one.
    tree = leaves(("x", None), ("x", None), (" ", "Issue-1"))
    got = measure(tmp_path, {"alpha": (tree, {"Issue-1": used(HOUR, HOUR)})})["alpha"]
    assert figures(got) == (None, 0, 0, 0, "no done leaves with issue: ids")


def test_reason_no_events(tmp_path):
    unread = used(HOUR, HOUR, events=None)
    got = one(tmp_path, [], ("x", "Issue-1", unread), ("x", "Issue-2", unread), ("x", "Issue-3", None))
    assert figures(got) == (None, 0, 0, 0, "no event history read")
    # One slot with history is enough to count: the others are simply not counted.
    got = one(tmp_path / "some", [0.1], ("x", "Issue-2", unread))
    assert got.reason == "1 issue, fewer than 5"


def test_every_built_site_gets_one_record(tmp_path, monkeypatch):
    not_rendered(monkeypatch, "gamma")
    sites = {"alpha": site([0.1, 0.2, 0.3, 0.4, 0.5]), "beta": site([0.2, 0.3]), "gamma": site([0.1] * 5)}
    slots = {(name, issue): slot for name, (_, held) in sites.items() for issue, slot in held.items()}
    result = built(tmp_path, {name: tree for name, (tree, _) in sites.items()}, slots)
    got = measured.measured_ratios(result, DAY)
    assert tuple(got) == strategic.built_sites(result) == ("alpha", "beta")
    a, b = got["alpha"], got["beta"]
    assert a.site_ratio == SiteRatio(a.value, "measured", n=a.n, basis=a.basis)
    assert b.site_ratio is None and b.reason is not None


def test_measured_zero(tmp_path):
    got = one(tmp_path, [0, 0, 0, 0.5, 0.9])
    assert got.value == 0.0 and got.reason is None
    assert got.site_ratio.value == 0


def test_measured_tiny_value_is_measured(tmp_path):
    got = one(tmp_path, [], *(("x", f"Issue-{n}", used(4, 10_000_000)) for n in range(1, 6)))
    assert got.value == 4e-7 and got.site_ratio.value == 4e-7


def test_measured_at_max_rate_boundary(tmp_path):
    at_max = one(tmp_path / "max", [], *(("x", f"Issue-{n}", used(24, 1)) for n in range(1, 6)))
    assert at_max.value == 24.0 and at_max.reason is None
    above = math.nextafter(24.0, math.inf)
    over = one(tmp_path / "over", [], *(("x", f"Issue-{n}", used(above, 1)) for n in range(1, 6)))
    assert figures(over) == (None, 5, 0, 0, "median above 24")


# --- the times of each issue ------------------------------------------------------------------


def swapped(result, key, slot):
    """A result shaped as measured_ratios reads it, its actuals' slot `key` replaced by `slot` (the
    reader refuses the shapes these tests plant, so they are built here)."""
    read = result.document.actuals
    issues = dict(read.issues)
    issues[key] = slot
    actuals_ = ActualsInput(read.wired, read.generated_at, MappingProxyType(issues), read.report)
    return SimpleNamespace(document=SimpleNamespace(actuals=actuals_), inputs=result.inputs, summaries=result.summaries)


def good_result(tmp_path, count=6):
    sites = {"alpha": site([0.1, 0.2, 0.3, 0.4, 0.5, 0.6][:count])}
    slots = {("alpha", issue): slot for issue, slot in sites["alpha"][1].items()}
    return built(tmp_path, {"alpha": sites["alpha"][0]}, slots)


UNUSABLE = [math.nan, math.inf, -math.inf, -1, "3600", None, True, False]


@pytest.mark.parametrize("which", ["operator", "agent"])
@pytest.mark.parametrize("bad", UNUSABLE, ids=repr)
def test_unusable_times_left_out(tmp_path, which, bad):
    result = good_result(tmp_path)
    events = result.document.actuals.issues["alpha", "Issue-6"].events
    times = (bad, HOUR) if which == "operator" else (HOUR, bad)
    slot = IssueActuals(("h1",), *times, 100, events, **hp.NO_SPLIT)
    got = measured.measured_ratios(swapped(result, ("alpha", "Issue-6"), slot), DAY)["alpha"]
    assert figures(got) == (0.3, 5, 0, 1, None)
    assert got.basis.endswith("; 1 left out with unusable times")


def test_null_time_in_document_is_unusable(tmp_path):
    null_time = hp.slot(sessions=session("h1"), time=None, tokens=100, events=(CLOSED,))
    got = one(tmp_path, [0.1, 0.2, 0.3, 0.4, 0.5], ("x", "Issue-6", null_time))
    assert figures(got) == (0.3, 5, 0, 1, None)


def test_median_independent_of_order(tmp_path):
    # The same issues in line orders that differ, an unusable one interleaved: the medians are equal.
    null_time = hp.slot(sessions=session("h1"), time=None, tokens=100, events=(CLOSED,))
    sorted_ = one(tmp_path / "sorted", [0.1, 0.2, 0.3, 0.4, 0.5], ("x", "Issue-6", null_time))
    shuffled = one(tmp_path / "shuffled", [0.5, 0.1, 0.4], ("x", "Issue-6", null_time), ("x", "Issue-4", ratio_slot(0.2)),
                   ("x", "Issue-5", ratio_slot(0.3)))
    assert sorted_ == shuffled and figures(shuffled) == (0.3, 5, 0, 1, None)


@pytest.mark.verifies("gantry:SR-6")
@pytest.mark.parametrize("cause", ["missing", "invalid", "stale", "unreadable"])
def test_actuals_cause_gives_no_ratio(tmp_path, cause):
    path = actuals_path(tmp_path)
    message = {"missing": hp.ACTUALS_MISSING.format(path=path), "stale": hp.ACTUALS_STALE.format(path=path),
               "invalid": hp.ACTUALS_UNUSABLE.format(path=path, detail="actuals_version 2.0 is not major 1"),
               "unreadable": hp.ACTUALS_UNREADABLE.format(path=path, detail="not valid JSON")}[cause]
    sites = {"alpha": site([0.1, 0.2, 0.3, 0.4, 0.5]), "beta": site([0.2])}
    slots = {(name, issue): slot for name, (_, held) in sites.items() for issue, slot in held.items()}
    result = built(tmp_path / "b", {name: tree for name, (tree, _) in sites.items()}, slots,
                   edit=lambda doc: hp.unavailable(doc, message))
    read = result.document.actuals
    assert actuals.report_cause(read) == cause
    assert actuals.no_data_reason(read) == actuals.NO_DATA_CAUSE.format(cause=cause)
    got = measured.measured_ratios(result, DAY)
    assert [figures(r) for r in got.values()] == [(None, 0, 0, 0, f"actuals {cause}")] * 2
    assert all(r.basis is None and r.site_ratio is None for r in got.values())


def test_cause_reaches_measured(tmp_path):
    # From schema 1.6 the entry's `cause` is read: devagent's `unusable` is `invalid`, whatever the message says.
    message = hp.ACTUALS_MISSING.format(path=hp.ACTUALS_LEAD)
    sites = {"alpha": site([0.1, 0.2, 0.3, 0.4, 0.5]), "beta": site([0.2])}
    slots = {(name, issue): slot for name, (_, held) in sites.items() for issue, slot in held.items()}
    result = built(tmp_path / "b", {name: tree for name, (tree, _) in sites.items()}, slots,
                   edit=lambda doc: hp.with_version(hp.unavailable(doc, message, cause="unusable"), "1.6"))
    got = measured.measured_ratios(result, DAY)
    assert [figures(r) for r in got.values()] == [(None, 0, 0, 0, "actuals invalid")] * 2


def test_ratio_above_max_refused(tmp_path):
    got = one(tmp_path, [30] * 5)
    assert figures(got) == (None, 5, 0, 0, "median above 24")
    assert got.reason.endswith(rate_problem(30.0)) and got.site_ratio is None and got.basis is None


def test_overflow_refused_not_finite(tmp_path):
    got = one(tmp_path, [], *(("x", f"Issue-{n}", used(1e18, 1e-300)) for n in range(1, 6)))
    assert figures(got) == (None, 5, 0, 0, "median not finite")


def test_no_absolute_path_in_reasons_or_bases(tmp_path):
    path = actuals_path(tmp_path)
    message = hp.ACTUALS_UNREADABLE.format(path=path, detail=f"{path}: not valid JSON")
    sites = {"alpha": site([0.1, 0.2, 0.3, 0.4, 0.5])}
    slots = {("alpha", issue): slot for issue, slot in sites["alpha"][1].items()}
    unavailable = built(tmp_path / "u", {"alpha": sites["alpha"][0]}, slots,
                        edit=lambda doc: hp.unavailable(doc, message))
    measured_ = built(tmp_path / "m", {"alpha": sites["alpha"][0]}, slots)
    records = [*measured.measured_ratios(unavailable, DAY).values(), *measured.measured_ratios(measured_, DAY).values()]
    texts = [t for r in records for t in (r.reason, r.basis) if t is not None]
    assert len(texts) == 2
    for text in texts:
        assert path_form_hits(text) == [] and path not in text and str(tmp_path) not in text


# --- the record's plan fields and left-out text -----------------------------------------------


def test_plan_fields_are_record_less_site_ratio(tmp_path):
    got = one(tmp_path, [0.1, 0.2, 0.3, 0.4, 0.5])
    assert got.plan_fields() == {"value": 0.3, "n": 5, "min": 5, "left_out_zero_agent": 0, "left_out_unusable": 0,
                                 "source": "actuals", "basis": got.basis, "reason": None}


def test_left_out_text_null_tallies():
    assert measured.left_out_text(0, 0) == ""
    assert measured.left_out_text(None, None) == ""
    assert measured.left_out_text(None, 2) == "; 2 left out with unusable times"
    assert measured.left_out_text(1, None) == "; 1 left out with no agent time"
    assert measured.left_out_text(1, 2) == "; 1 left out with no agent time; 2 left out with unusable times"


# --- the build -------------------------------------------------------------------------------


def test_build_passes_measured_ratios(tmp_path):
    from helpers_config import sample_build

    result = sample_build(tmp_path)
    assert result.plan.status == "planned"
    records = measured.measured_ratios(result, result.config.as_of)
    assert [site["name"] for site in result.plan.sites] == list(records)
    for site in result.plan.sites:
        assert site["measured_ratio"] == records[site["name"]].plan_fields()


# --- the samples ------------------------------------------------------------------------------

NEW_SAMPLE_ISSUES = ("Issue-7", "Issue-8", "Issue-9")
DEMO_MEASURED = "attention ratio: 0.375 h per agent hour, measured from actuals as seen by this build machine (6 issues)"
DEMO_FEWER = "attention ratio: estimated (not measured: 4 issues, fewer than 5)"


def demo_lines(html):
    """{site name: its attention-ratio line} of a week page."""
    from test_week_page import attr, find, text_of, tree, with_attr

    t = tree(html)
    lines = {}
    for i in with_attr(t, "data-ratio-source"):
        cell = t.elements[i]["parent"]
        (name,) = [text_of(t, j) for j in find(t, "span", ["site-name"], cell)]
        lines[name] = text_of(t, i)
    return lines


@pytest.mark.verifies("gantry:FR-18")
def test_demo_has_measured_and_fewer_sites(tmp_path):
    from helpers_config import sample_build
    from gantry.views.week import render_week
    from sample_roles import FEWER_SITE, MEASURED_SITE

    result = sample_build(tmp_path)
    sites = {site["name"]: site for site in result.plan.sites}
    record = sites[MEASURED_SITE]["measured_ratio"]
    assert sites[MEASURED_SITE]["ratio_source"] == "measured"
    assert 0.2 <= record["value"] <= 1.0 and (record["value"], record["n"]) == (0.375, 6)
    assert sites[FEWER_SITE]["ratio_source"] == "estimated"
    assert sites[FEWER_SITE]["measured_ratio"]["reason"] == "4 issues, fewer than 5"
    lines = demo_lines(render_week(result.plan, result, result.stamp))
    assert lines[MEASURED_SITE] == DEMO_MEASURED and lines[FEWER_SITE] == DEMO_FEWER


def test_new_sample_issues_stay_out_of_25s_figures():
    from test_samples import ACTUALS_HOSTS, WINDOW_START, actuals_objects, issue_leaves, sample_actuals, wbs
    from sample_roles import MEASURED_SITE

    objects = actuals_objects(sample_actuals(), MEASURED_SITE)
    leaves = {node.meta["issue"]: node for node in issue_leaves(wbs(MEASURED_SITE))}
    first_month = date(2025, 8, 1)  # the first of #25's six attention months
    for issue in NEW_SAMPLE_ISSUES:
        obj = objects[issue]
        days = [actuals.event_date(row["at"]) for row in obj["milestones"]]
        assert days and all(day < first_month and day < WINDOW_START for day in days), issue
        assert "closed" in [row["event"] for row in obj["milestones"]], issue
        assert {session["host"] for session in obj["sessions"]} <= set(ACTUALS_HOSTS), issue
        times = (obj["time"]["operator_s"], obj["time"]["agent_wall_s"])
        assert all(math.isfinite(t) and t > 0 for t in times), issue
        assert leaves[issue].glyph == "x", issue


@pytest.mark.verifies("gantry:QA-4")
def test_two_demo_builds_same_plan_and_page(tmp_path, monkeypatch):
    from helpers_config import demo_build

    outs = []
    for name in ("one", "two"):
        code, out, _, stderr = demo_build(tmp_path / name, monkeypatch)
        assert code == 0, stderr
        outs.append(out)
    for page in ("week-plan.json", "week.html"):
        assert (outs[0] / page).read_bytes() == (outs[1] / page).read_bytes(), page
    plan = json.loads((outs[0] / "week-plan.json").read_bytes().decode("utf-8"))
    # Not vacuous: the plan holds a measured site.
    assert any(site["ratio_source"] == "measured" for site in plan["sites"])


# --- the docs ---------------------------------------------------------------------------------

TEXT_NAMES = ("SOURCE_ACTUALS", "BASIS", "LEFT_OUT_ZERO", "LEFT_OUT_UNUSABLE", "FEWER", "FEWER_ONE", "CAUSE",
              "REFUSED", "NO_ACTUALS", "NO_ISSUE_IDS", "NO_EVENTS")


def measured_section():
    from helpers_docs import section
    from test_samples import ROOT

    text = section((ROOT / "docs" / "week-plan.md").read_bytes().decode("utf-8"), "### Measured attention")
    assert text is not None
    return " ".join(text.split())


def test_doc_states_measured_texts():
    flat = measured_section()
    missing = [name for name in TEXT_NAMES if f"`{getattr(measured, name)}`" not in flat]
    assert missing == []
    assert "`MEASURED_MIN_ISSUES = 5`" in flat and measured.MEASURED_MIN_ISSUES == 5


# One key phrase per point the docs must cover (#40's docs criterion).
DOC_POINTS = {
    "which issues count": "**Which issues count.**",
    "which are used": "**Which counted issues are used.**",
    "narrowings": "Gantry's counted set is narrower in three ways",
    "never measured without ids": "never measured, whatever its actuals hold",
    "a different set and span": "rest on a different set and span",
    "agent wall time": "agent wall time (`agent_wall_s`)",
    "median rule": "for an even count, the mean of the two middle values",
    "minimum after leaving out": "after both kinds are left out",
    "both tallies": "`left_out_zero_agent`",
    "unusable": "only `time: null` reaches the ratio",
    "has actuals here": "\"Has actuals here\" needs a session only",
    "ranking": "ranks below a leaf's `h:` score and above the declared ratio",
    "per machine": "as seen by this build machine",
    "fork-key defect": "mtibbits/devagent#891",
    "understated and inflated": "has inflated times",
    "745": "mtibbits/devagent#745",
    "two biases": "**mtibbits/devagent#745's two biases.**",
    "no window": "**No window.**",
    "measured 0": "**A measured 0.**",
    "ppm band": "under half a part per million also plans as rate 0",
    "stale": "**Why `stale` gives no ratio.**",
    "stale threshold": "`ACTUALS_STALE_DAYS`, 7 days at the pinned release",
    "reasons": "**When a site is not measured.**",
    "source-only line": "the week view's line then shows the site ratio source alone",
}


def test_doc_covers_measured_attention_points():
    flat = measured_section()
    missing = [point for point, phrase in DOC_POINTS.items() if " ".join(phrase.split()) not in flat]
    assert missing == []


def test_stale_days_match_the_pin():
    import re

    import helpers_devagent as hd

    root = hd.require_devagent()
    text = (root / "scripts" / "lib" / "portfolio-check.py").read_bytes().decode("utf-8")
    assert re.search(r"^ACTUALS_STALE_DAYS = 7$", text, re.M)


def test_doc_reason_rows_and_declared_fallback_hold_for_measured_sites():
    from helpers_docs import _lf
    from test_samples import ROOT

    flat = measured_section()
    # An earlier skipped leaf keeps an id as an open one does (actuals.leaf_issues); slots whose events
    # were not read, beside one that was, are not counted and land in the "fewer than" row.
    assert "done leaves whose id an earlier leaf that is not done keeps" in flat
    assert "slots with `milestones: null` beside one whose history was read" in flat
    # A refused declared ratio leaves a measured site's leaves measured, not estimated.
    doc = " ".join(_lf((ROOT / "docs" / "week-plan.md").read_bytes().decode("utf-8")).split())
    assert "the leaves with no `h:` stay estimated" not in doc
    assert doc.count("the leaves with no `h:` of a site that is not measured stay estimated") == 2


@pytest.mark.parametrize("fields, problem", [
    ({}, "exactly one of value and reason"),
    ({"value": 0.5, "basis": "b", "reason": "4 issues, fewer than 5"}, "exactly one of value and reason"),
    ({"value": 0.5}, "a basis exactly when it holds a value"),
    ({"reason": "4 issues, fewer than 5", "basis": "b"}, "a basis exactly when it holds a value"),
])
def test_record_invariants(fields, problem):
    with pytest.raises(ValueError, match=problem):
        measured.MeasuredRatio(**fields)
