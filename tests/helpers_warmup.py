"""Records for the warm-up list's tests (#33), made by passing text to devagent_records' own readers, so
that no test states a record the reader cannot give, and the week plans of tests/fixtures/warmup/."""

import copy
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from gantry.devagent_records import (ABSENT, PRESENT, READ, UNREADABLE, IssueRecords, Record, SiteRecords,
                                     read_checklist, read_plan, read_stuck)
from gantry.roots import directory_roots
from gantry.sites import SiteEntry
from test_week_page import make_plan
from test_worksite_page import inputs_for

ISSUE = "Issue-1"
UNREAD = object()  # in place of a file's text: a file that could not be read


def checklist(*rows, first=0) -> str:
    """A checklist's text: one (glyph, name) row per step, numbered from `first`."""
    lines = "".join(f"- [{glyph}] {number:>2}. {name}\n" for number, (glyph, name) in enumerate(rows, first))
    return f"## Revision 1\n\n{lines}"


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


def site_records(*folders, skipped=()) -> SiteRecords:
    return SiteRecords(READ, None, {one.issue: one for one in folders}, dict(skipped))


def records(checklist=None, stuck=None, plan=None) -> SiteRecords:
    """A read site with one issue folder, ISSUE's; each file is text, None (absent) or UNREAD."""
    return site_records(folder(checklist, stuck, plan))


# --- plans and results ------------------------------------------------------------------------

PLANS = json.loads((Path(__file__).resolve().parent / "fixtures" / "warmup" / "plans.json").read_bytes())


def week_plan(name):
    """The WeekPlan of tests/fixtures/warmup/plans.json with this name; make_plan checks the file form."""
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
