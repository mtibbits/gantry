"""The warm-up list: today's slice of the week plan, each task with what devagent's records say of it (#33).

context_lines words one leaf's records. It never leaves a missing or unreadable record out: a blank line would
read as "nothing to do". docs/daily-screen.md, "The warm-up list", states the words and the order of the rules.
"""

from gantry.devagent_records import ABSENT, FOLDER_MISSING, LISTED, PRESENT, READ, UNREADABLE, QuestionMarker

NOT_READ = "devagent records could not be read: {reason}"
NO_RECORDS = "records not read"  # the reason when the build has no records for the site
SKIPPED_FOLDER = "issue folder {reason}"
NO_ISSUE = "no issue id, so no devagent records"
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


def context_lines(leaf, site_records) -> list[str]:
    """What the build machine's devagent records say of the leaf's issue. `site_records` is its site's SiteRecords,
    or None when the build has none; the folder in it must come from read_issue_records, which opens every file."""
    if site_records is None or site_records.status != READ:
        return [NOT_READ.format(reason=getattr(site_records, "reason", None) or NO_RECORDS)]
    if leaf.issue is None:
        return [NO_ISSUE]
    if leaf.issue in site_records.skipped:
        return [NOT_READ.format(reason=SKIPPED_FOLDER.format(reason=site_records.skipped[leaf.issue]))]
    folder = site_records.issues.get(leaf.issue)
    if folder is None:
        return [NO_FOLDER]
    records = {"stuck": folder.stuck, "checklist": folder.checklist, "plan": folder.plan}
    for name, record in records.items():
        if record.status == LISTED:
            raise ValueError(f"the {name} of {leaf.issue} was not opened")
    if all(record.reason == FOLDER_MISSING for record in records.values()):
        return [NO_FOLDER]
    return [_checklist_line(folder)]
