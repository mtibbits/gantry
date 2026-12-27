"""Records for the warm-up list's tests (#33), made by passing text to devagent_records' own readers, so
that no test states a record the reader cannot give."""

from gantry.devagent_records import (ABSENT, PRESENT, READ, UNREADABLE, IssueRecords, Record, SiteRecords,
                                     read_checklist, read_plan, read_stuck)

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
