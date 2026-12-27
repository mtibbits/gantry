"""The warm-up list: today's slice of the week plan, each task with what devagent's records say of it (#33).

warm_up takes the plan the same build made and never plans or reorders anything. The build's own records hold no
plan text (#171), so it reads the shown day's issue folders, and no others, with read_issue_records.
context_lines words one leaf's records. It never leaves a missing or unreadable record out: a blank line would
read as "nothing to do". docs/daily-screen.md, "The warm-up list", states the words and the order of the rules.
"""

import re
from dataclasses import dataclass, replace
from datetime import date

from gantry.devagent_records import (ABSENT, CHECKBOX, FOLDER_MISSING, LISTED, NONE, PRESENT, READ, UNREADABLE,
                                     UNRECOGNISED, QuestionMarker, read_issue_records)
from gantry.links import leaf_href
from gantry.portfolio_file import WEEKDAY_NAMES
from gantry.render import half_hours_text, hours_text, unestimated_text

# WarmUp.status, and what the list says of each but the first.
PLANNED, NOTHING_TODAY, NOTHING_PLANNED, NO_PLAN = "planned", "nothing_today", "nothing_planned", "no_plan"
FAILED = "failed"  # gantry.build's, when warm_up raised
SAYS = {
    NOTHING_TODAY: "nothing planned for today",
    NOTHING_PLANNED: "nothing planned in the next 10 working days",
    NO_PLAN: "no week plan: {reason}",
    FAILED: "the warm-up list could not be made: {reason}",
}

ONE_BLOCK = "block {number}, {hours}"
BLOCKS = "blocks {numbers} and {last}"
LANE = "runs in a lane; no block needed"
CONTINUES = "continues {weekday}"

NOT_READ = "devagent records could not be read: {reason}"
NO_RECORDS = "records not read"  # the reason when the build has no records for the site
SKIPPED_FOLDER = "issue folder {reason}"
NO_ISSUE = "no issue id, so no devagent records"
LIST_ISSUE = "issue: is a list, so no devagent records"
NO_FOLDER = "no devagent records yet"

QUESTION = "holds a question for you at step {number} {name}: {reason}"
QUESTION_NO_STEP = "holds a question for you (step not recorded): {reason}"
UNFINISHED = "question answered, but the answer was not finished, at step {number} {name}: {reason}"
UNFINISHED_NO_STEP = "question answered, but the answer was not finished (step not recorded): {reason}"
PARKED = "parked at step {number} {name}"
PARKED_WITH_MARKER = "parked at step {number} {name}; a STUCK marker is also present"
STUCK = "stuck at step {number} {name}: {reason}"
STUCK_NO_STEP = "stuck (step not recorded): {reason}"
STUCK_UNREADABLE = "STUCK marker could not be read"
NO_REASON = "no reason recorded"

CHECKLIST_UNREADABLE = "checklist could not be read"
NO_CHECKLIST = "no checklist yet"
NO_STEPS = "checklist lists no steps"
ALL_DONE = "all workflow steps done"
NEXT_STEP = "next: step {number} {name} ({state})"
GLYPH_WORDS = {" ": "not started", "~": "in progress", "?": "blocked externally",
               "!": "marked stuck; no STUCK marker"}
OTHER_GLYPH = "state not known"

NEXT_TASK = "next task: {task}"
ALL_TICKED = "all plan tasks ticked"
FIRST_TASK = "first task: {task} (this plan does not mark tasks done)"
OTHER_SHAPE = "the plan's task list is in a shape Gantry does not read"
NO_TASKS = "the plan lists no tasks"
NO_PLAN_FILE = "no plan yet"
PLAN_UNREADABLE = "plan could not be read"
NO_TEXT = "(no text)"

LINE_MAX = 160  # code points of a whole context line
ELLIPSIS = "\u2026"
# ASCII white space only: str.split() and \s also match U+2028, U+2029 and the no-break space.
SPACES_RE = re.compile(r"[ \t\n\r\v\f]+")


# --- one leaf's context lines -----------------------------------------------------------------


def _marker_line(marker, with_step, no_step) -> str:
    reason = marker.reason if marker.reason and marker.reason.strip() else NO_REASON
    if marker.step is None:
        return no_step.format(reason=reason)
    return with_step.format(number=marker.step, name=marker.step_name, reason=reason)


def _checklist_line(folder) -> str:
    """The first rule that applies: a held question, parked, stuck, then what the checklist says."""
    stuck, checklist = folder.stuck, folder.checklist
    marker = stuck.value
    if isinstance(marker, QuestionMarker):
        return _marker_line(marker, *((UNFINISHED, UNFINISHED_NO_STEP) if marker.answered
                                      else (QUESTION, QUESTION_NO_STEP)))
    state = checklist.value
    if state is not None and state.parked:
        form = PARKED if stuck.status == ABSENT else PARKED_WITH_MARKER
        return form.format(number=state.parked_step.number, name=state.parked_step.name)
    if stuck.status == UNREADABLE:
        return STUCK_UNREADABLE
    if stuck.status == PRESENT:
        return _marker_line(marker, STUCK, STUCK_NO_STEP)
    if checklist.status == UNREADABLE:
        return CHECKLIST_UNREADABLE
    if checklist.status == ABSENT:
        return NO_CHECKLIST
    if state.all_done:
        return ALL_DONE
    step = state.next_step
    if step is None:
        return NO_STEPS
    return NEXT_STEP.format(number=step.number, name=step.name, state=GLYPH_WORDS.get(step.glyph, OTHER_GLYPH))


def _plan_line(plan) -> str:
    """The plan's next task, or its first when it marks none done, or why there is neither."""
    if plan.status != PRESENT:
        return NO_PLAN_FILE if plan.status == ABSENT else PLAN_UNREADABLE
    state = plan.value
    if state.shape == UNRECOGNISED:
        return OTHER_SHAPE
    if state.shape == NONE:
        return NO_TASKS
    if state.next_task is None:
        return ALL_TICKED
    form = NEXT_TASK if state.shape == CHECKBOX and state.marks_done else FIRST_TASK
    return form.format(task=state.next_task if state.next_task.strip() else NO_TEXT)


def one_line_cut(text) -> str:
    """The text on one line, each run of white space one space, cut to LINE_MAX code points with an ellipsis."""
    line = SPACES_RE.sub(" ", text)
    return line if len(line) <= LINE_MAX else line[:LINE_MAX - 1] + ELLIPSIS


def _lines(leaf, site_records) -> list[str]:
    if site_records is None or site_records.status != READ:
        return [NOT_READ.format(reason=getattr(site_records, "reason", None) or NO_RECORDS)]
    if leaf.issue is None:
        # devagent calls a list issue: malformed, not missing (#203).
        return [LIST_ISSUE if isinstance(leaf.meta.get("issue"), list) else NO_ISSUE]
    if leaf.issue in site_records.skipped:
        return [NOT_READ.format(reason=SKIPPED_FOLDER.format(reason=site_records.skipped[leaf.issue]))]
    folder = site_records.issues.get(leaf.issue)
    if folder is None:
        return [NO_FOLDER]
    records = {"stuck": folder.stuck, "checklist": folder.checklist, "plan": folder.plan}
    for name, record in records.items():
        if record.status == LISTED:
            raise ValueError(f"the {name} of {leaf.issue} was not opened")
    # A file's reason names the file, so one reason for all three is the folder's own: no marker was seen.
    reasons = {record.reason for record in records.values()}
    if len(reasons) == 1 and folder.stuck.status == UNREADABLE:
        reason, = reasons
        return [NO_FOLDER if reason == FOLDER_MISSING else NOT_READ.format(reason=reason)]
    return [_checklist_line(folder), _plan_line(folder.plan)]


def context_lines(leaf, site_records) -> list[str]:
    """What the build machine's devagent records say of the leaf's issue, in one or two lines. `site_records` is
    its site's SiteRecords, or None when the build has none; the leaf's folder in it must come from
    read_issue_records, which opens every file."""
    return [one_line_cut(line) for line in _lines(leaf, site_records)]


# --- the day's slice --------------------------------------------------------------------------


@dataclass(frozen=True)
class WarmUpItem:
    site: str
    leaf_key: str
    issue: str | None
    title: str  # the key, for a leaf with a blank title
    estimate_text: str
    blocks: tuple[tuple[int, float], ...]  # each block's number and hours; () for a leaf in the lanes row
    in_lane: bool
    continues: str | None  # the weekday of the next later day the plan puts it on
    context: tuple[str, ...]
    link: str  # from a page at the output folder's top level


@dataclass(frozen=True)
class WarmUp:
    day: date | None  # the day the items are planned on
    is_today: bool
    status: str
    reason: str | None  # why there is no list, when status is one that says why
    items: tuple[WarmUpItem, ...]


def place_text(item) -> str:
    """Where the task sits in its day, and the day it goes on."""
    if item.in_lane:
        place = LANE
    elif len(item.blocks) == 1:
        (number, hours), = item.blocks
        place = ONE_BLOCK.format(number=number, hours=hours_text(hours))
    else:
        *numbers, last = [str(number) for number, _ in item.blocks]
        place = BLOCKS.format(numbers=", ".join(numbers), last=last)
    return place if item.continues is None else f"{place}; {CONTINUES.format(weekday=item.continues)}"


def _places(day) -> dict:
    """{(site, key): {block number: its hours}} of a planned day, in the plan's order; {} for the lanes row."""
    places = {}
    for block in day["blocks"]:
        for leaf in block["leaves"]:
            places.setdefault((leaf["site"], leaf["key"]), {})[block["number"]] = block["length_hours"]
    for leaf in day["lanes_row"]:
        places.setdefault((leaf["site"], leaf["key"]), {})
    return places


def _estimate_text(leaf) -> str:
    if leaf.estimate.source == "default":
        return unestimated_text(leaf.est)
    return half_hours_text(leaf.estimate.lo_h, leaf.estimate.hi_h)


class _Records:
    """The records of the shown day's leaves. An issue folder the build listed is read again, once, with its plan."""

    def __init__(self, result):
        self.result, self.folders = result, {}
        self.planning_dirs = {site.name: site.planning_dir for site in result.sites}

    def of(self, site, issue):
        """The site's SiteRecords, holding this issue's folder as read now and no other."""
        records = self.result.records.get(site)
        # Only a folder the build listed is read, so an issue: value never makes a path of its own.
        if records is None or issue not in records.issues:
            return records
        if (site, issue) not in self.folders:
            self.folders[site, issue] = read_issue_records(self.result.roots, self.planning_dirs[site] / issue,
                                                           site=site)
        return replace(records, issues={issue: self.folders[site, issue]})


def warm_up(plan, result, as_of) -> WarmUp:
    """The list for `as_of`, or for the next day with a planned leaf, from the week plan of the same build."""
    if plan.status == NO_PLAN:
        return WarmUp(None, False, NO_PLAN, plan.reason, ())
    today = as_of.isoformat()
    days = [(day["date"], places) for day in plan.days if day["date"] >= today and (places := _places(day))]
    if not days:
        return WarmUp(None, False, NOTHING_PLANNED, None, ())
    (shown, places), *later = days
    leaves = {(site, leaf.key): leaf for site in {site for site, _ in places}
              for leaf in result.inputs[site].data.leaves}
    records = _Records(result)
    items = []
    for (site, key), blocks in places.items():
        leaf = leaves[site, key]
        again = next((day for day, those in later if (site, key) in those), None)
        items.append(WarmUpItem(
            site=site, leaf_key=key, issue=leaf.issue, title=leaf.title if leaf.title.strip() else key,
            estimate_text=_estimate_text(leaf), blocks=tuple(blocks.items()), in_lane=not blocks,
            continues=None if again is None else WEEKDAY_NAMES[date.fromisoformat(again).weekday()],
            context=tuple(context_lines(leaf, records.of(site, leaf.issue))),
            link=leaf_href(site, key, from_top=True)))
    is_today = shown == today
    return WarmUp(date.fromisoformat(shown), is_today, PLANNED if is_today else NOTHING_TODAY, None, tuple(items))
