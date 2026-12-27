"""Records for the warm-up list's tests (#33), made by passing text to devagent_records' own readers, so
that no test states a record the reader cannot give, and the week plans it slices."""

import copy
from datetime import date
from types import SimpleNamespace

from gantry.devagent_records import (ABSENT, PRESENT, UNREADABLE, IssueRecords, Record, SiteRecords, read_checklist,
                                     read_plan, read_stuck)
from gantry.roots import directory_roots
from gantry.sites import SiteEntry
from test_fires import site_records
from test_week_page import block, day, lane, make_plan
from test_worksite_page import inputs_for

ISSUE = "Issue-1"
UNREAD = object()  # in place of a file's text: a file that could not be read


def stuck(step="2 draft", reason="no berth") -> str:
    """A plain STUCK marker's text; None leaves that line out."""
    head = "" if step is None else f"Step:        {step}\n"
    return head + ("" if reason is None else f"Reason:      {reason}\n") + "Created:     2026-01-12 09:00\n"


def record(text, reader) -> Record:
    if text is None:
        return Record(ABSENT, None, None)
    return Record(UNREADABLE, None, "cannot be read") if text is UNREAD else Record(PRESENT, reader(text), None)


def folder(checklist=None, stuck=None, plan=None, issue=ISSUE) -> IssueRecords:
    return IssueRecords(issue, record(stuck, read_stuck), record(checklist, read_checklist), record(plan, read_plan))


def records(checklist=None, stuck=None, plan=None) -> SiteRecords:
    """A read site with one issue folder, ISSUE's; each file is text, None (absent) or UNREAD."""
    return site_records(folder(checklist, stuck, plan))


# --- plans and results ------------------------------------------------------------------------

TUESDAY, WEDNESDAY, THURSDAY, FRIDAY = "2026-01-20", "2026-01-21", "2026-01-22", "2026-01-23"
LANE_3 = lane("alpha", "Issue-3", 2.0)


def alpha(number, *entries, length=2.0):
    return block(number, "alpha", entries, length)


# make_plan's fields by plan name; the leaves are those of test_warmup.two_sites.
PLANS = {
    "two_blocks_and_lanes": {"as_of": TUESDAY, "days": [
        day(TUESDAY, [alpha(1, ("Issue-2", 2.0), ("Issue-1", 1.0)),
                      block(2, "beta", [("1.2", 1.0), ("Issue-1", 1.0)], 2.25)], [LANE_3], weekday="tue")]},
    "leaf_in_two_blocks": {"as_of": TUESDAY, "days": [
        day(TUESDAY, [alpha(1, ("Issue-1", 2.0)), alpha(2, ("Issue-2", 1.0), ("Issue-1", 1.0), length=1.5)],
            weekday="tue")]},
    "planned_again_later": {"as_of": TUESDAY, "days": [
        day(TUESDAY, [alpha(1, ("Issue-1", 2.0), ("Issue-2", 1.0))], [LANE_3], weekday="tue"),
        day(WEDNESDAY, [alpha(1, ("Issue-1", 2.0))], weekday="wed"),
        day(FRIDAY, [alpha(1, ("Issue-2", 2.0), ("Issue-1", 2.0))], [LANE_3], weekday="fri")]},
    "first_day_empty": {"as_of": TUESDAY, "days": [
        day(TUESDAY, weekday="tue"), day(WEDNESDAY, weekday="wed"),
        day(THURSDAY, [block(1, "beta", [("Issue-1", 2.0)], 2.0)], [LANE_3], weekday="thu"),
        day(FRIDAY, [alpha(1, ("Issue-1", 2.0))], weekday="fri")]},
    "day_off": {"as_of": "2026-01-24", "days": [day("2026-01-26", [alpha(1, ("Issue-1", 2.0))])]},
    "nothing_on_any_day": {"as_of": TUESDAY, "days": [day(TUESDAY, weekday="tue"), day(WEDNESDAY, weekday="wed")]},
    "no_plan": {"as_of": TUESDAY, "status": "no_plan", "reason": "no portfolio_file is configured"},
}


def week_plan(name):
    """The WeekPlan of PLANS with this name; make_plan checks the file form."""
    return make_plan(**copy.deepcopy(PLANS[name]))


def as_of(plan) -> date:
    return date.fromisoformat(plan.as_of)


def built(tmp_path, sites, records=None):
    """What warm_up reads of a build: `sites` is {site: SiteData}, each given its inputs as a build gives them."""
    inputs = {name: inputs_for(tmp_path / name, data, name) for name, data in sites.items()}
    if records is None:
        records = {name: site_records() for name in sites}
    return SimpleNamespace(inputs=inputs, records=records, roots=directory_roots([tmp_path]),
                           sites=tuple(SiteEntry(name, tmp_path / name, None) for name in sites))
