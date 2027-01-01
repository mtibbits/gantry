"""devagent's per-issue records, read (#31). docs/devagent-formats.md states the rules.

The one Gantry module that parses devagent's STUCK markers, checklists and
plans; gantry/snapshot_writer.py copies the first two unparsed (#279). The
four text readers (read_stuck, read_checklist, read_log, read_plan) take text
and never raise on any str; read_checklist also reads a committed version
passed in as text. A build calls read_log only for the lane board: for the choice
between two copies of an issue (#285) and for the merge step (#286). The two file-level readers
(read_issue_records, read_site_records) read through gantry.roots and follow no link;
read_issue_texts gives one issue's checklist and STUCK unparsed (#320). Callers:
the full build reads each site once, before its pages (gantry.build.read_records),
and keeps the SiteRecords on its result; the pages' workflow phase rows
(gantry.phases, #173) and the fire collector (#32) read them, a --site build
reads its one site's for its rows, and the time thieves (#29) read each WIP
leaf's checklist from them and no plan. The site read opens no plan (#171):
each plan in it is LISTED, and a caller that needs one reads its issue folder
with read_issue_records, as the warm-up list (#33) does for the day's tasks.
Nor does it open a STUCK marker the portfolio JSON documents (#202): that
record is LISTED with no value, and a reader takes the document's marker
through document_stuck, as the fire collector does. It does open a documented
question, and a documented marker of unknown kind (#284).
Record text comes back verbatim: escaping happens once, where a page renders it.
"""

import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from gantry.config import error_reason
from gantry.roots import OutsideRoots, list_confined, read_bytes_confined

# Whitespace here is space and tab only, and every digit run that reaches
# int() is at most nine ASCII digits: never \s, \d, split() with no argument
# or str.splitlines(), which also match U+2028, U+2029, a lone CR or
# non-ASCII digits.
KEY_RE = re.compile(r"(Step|Reason|Last good|Created):[ \t]*(.*)")  # fullmatch
STUCK_STEP_RE = re.compile(r"([0-9]{1,9})[ \t]+(.+)")  # fullmatch
# The hour is bounded because newer Pythons read 24:00 and older ones refuse it.
LOCAL_MINUTES_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} (?:[01][0-9]|2[0-3]):[0-5][0-9]")  # fullmatch
ISO_OFFSET_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}[+-][0-9]{2}:[0-9]{2}")  # fullmatch

LOCAL_MINUTES = "local_minutes"
ISO_OFFSET = "iso_offset"
UNPARSEABLE = "unparseable"
NO_LAST_GOOD = "(none)"

STUCK_NO_STEP = "stuck_no_step"
STUCK_NO_REASON = "stuck_no_reason"
STUCK_NO_CREATED = "stuck_no_created"
STUCK_CREATED_UNPARSEABLE = "stuck_created_unparseable"

KIND_PREFIX = "Kind:"
NO_KIND = "stuck"  # the portfolio JSON's `kind` for a marker with no `Kind:` line
QUESTION = "question"  # the `Kind:` of a marker that holds a question for the operator

OPTION_ID = r"[a-z0-9][a-z0-9-]{0,31}"
QUESTION_NUMBER = r"[0-9]{2,4}"
# One line of a question's `## Options`: `- `id` [(recommended)] [[tag: value]] text`. A text that starts
# with OPTION_NOT_TEXT is a mark the pattern could not read, so the line is malformed.
OPTION_RE = re.compile(rf"- `({OPTION_ID})`( \(recommended\))?"
                       r"(?: \[([a-z][a-z0-9-]{0,31}): ([^\]]+)\])? ([^ \t\v\f].*)")  # fullmatch
OPTION_NOT_TEXT = ("(recommended)", "[")
HOW_LINE_RE = re.compile(rf"/devagent:answer [^ ]+ [^ ]+ ({QUESTION_NUMBER}) {OPTION_ID}")  # fullmatch
ANSWER_VALUE_RE = re.compile(r"(Option|Text|Answered|By|Done):[ ]+([^ ].*)")  # fullmatch

QUESTION_SECTION = "## Question"
IMPEDIMENT_SECTION = "## Impediment"
OPTIONS_SECTION = "## Options"
EVIDENCE_SECTION = "## Evidence"
HOW_SECTION = "## How to answer"
ANSWER_HEADING = "## Answer"
QUESTION_SECTIONS = (QUESTION_SECTION, IMPEDIMENT_SECTION, OPTIONS_SECTION, EVIDENCE_SECTION, HOW_SECTION,
                     ANSWER_HEADING)
ANSWER_KEYS = frozenset({"Option", "Text", "Answered", "By"})  # what answer.sh --finish needs, and no `Done:`
ANSWER_NONE = "(none)"  # the `Option:` or `Text:` of an answer without one

QUESTION_NO_QUESTION = "question_no_question"
QUESTION_NO_IMPEDIMENT = "question_no_impediment"
QUESTION_NO_OPTIONS = "question_no_options"
QUESTION_NO_EVIDENCE = "question_no_evidence"
QUESTION_SECTION_REPEATED = "question_section_repeated"
QUESTION_UNKNOWN_SECTION = "question_unknown_section"
QUESTION_OPTION_MALFORMED = "question_option_malformed"
QUESTION_NO_RECOMMENDED = "question_no_recommended"
QUESTION_MANY_RECOMMENDED = "question_many_recommended"
QUESTION_NO_NUMBER = "question_no_number"
QUESTION_ANSWER_DAMAGED = "question_answer_damaged"
# In the order a marker names them.
QUESTION_PROBLEM_KINDS = (QUESTION_NO_QUESTION, QUESTION_NO_IMPEDIMENT, QUESTION_NO_OPTIONS, QUESTION_NO_EVIDENCE,
                          QUESTION_SECTION_REPEATED, QUESTION_UNKNOWN_SECTION, QUESTION_OPTION_MALFORMED,
                          QUESTION_NO_RECOMMENDED, QUESTION_MANY_RECOMMENDED, QUESTION_NO_NUMBER,
                          QUESTION_ANSWER_DAMAGED)


def text_lines(text: str) -> list[str]:
    """The lines of a record's text: one leading U+FEFF dropped, split on
    "\\n" only, one trailing "\\r" dropped per line. A final newline leaves
    no empty last line."""
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [line[:-1] if line.endswith("\r") else line for line in lines]


def _blank(line: str) -> bool:
    return line.strip(" \t") == ""


# --- STUCK markers ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StuckMarker:
    step: int | None
    step_name: str | None
    reason: str | None
    last_good: str | None
    created: datetime | None
    created_format: str
    problems: tuple[str, ...]


@dataclass(frozen=True)
class KindMarker(StuckMarker):
    """A marker whose first line is `Kind:` (#284)."""

    kind: str
    body: str | None  # the text after the header; None when the marker came from the portfolio JSON


@dataclass(frozen=True)
class Option:
    """One option of a held question."""

    id: str
    text: str
    tags: tuple[tuple[str, str], ...]  # (name, value); devagent's grammar holds at most one
    recommended: bool


@dataclass(frozen=True)
class QuestionMarker(KindMarker):
    """A question devagent holds for the operator (#284). A part that could not be read is None, or () for
    the options, and `problems` names it; `body` still holds its text."""

    number: str | None  # as written: "01"
    question: str | None
    impediment: str | None
    options: tuple[Option, ...]
    evidence: str | None
    answered: bool  # it has an answer, so one that stopped part way: devagent moves the file at the end


def stuck_kind(marker: StuckMarker) -> str | None:
    """The marker's `Kind:`, or None for one that names no kind."""
    return marker.kind if isinstance(marker, KindMarker) else None


def _key(line: str, name: str) -> str | None:
    match = KEY_RE.fullmatch(line)
    return match.group(2) if match and match.group(1) == name else None


def parse_created(value: str) -> tuple[datetime | None, str]:
    """(created, created_format) for a STUCK `Created:` value. A log entry's time has the local form too."""
    try:
        if LOCAL_MINUTES_RE.fullmatch(value):
            return datetime.fromisoformat(value), LOCAL_MINUTES
        if ISO_OFFSET_RE.fullmatch(value):
            return datetime.fromisoformat(value), ISO_OFFSET
    except ValueError:
        pass
    return None, UNPARSEABLE


def _joined(lines) -> str:
    """The lines as one text, the blank ones at both ends dropped."""
    start, end = 0, len(lines)
    while start < end and _blank(lines[start]):
        start += 1
    while end > start and _blank(lines[end - 1]):
        end -= 1
    return "\n".join(lines[start:end])


def _header_value(header, name: str) -> str | None:
    """The first non-empty `name:` value of a `Kind:` marker's header, stripped of spaces and tabs."""
    values = ((_key(line, name) or "").strip(" \t") for line in header)
    return next((value for value in values if value), None)


def _header_fields(step, reason, last_good, since) -> tuple[tuple, tuple[str, ...]]:
    """(StuckMarker's fields up to created_format, the problems) of one header's values, each stripped, or
    None when there is none."""
    match = STUCK_STEP_RE.fullmatch(step or "")
    created, created_format = parse_created(since or "")
    problems = [] if match else [STUCK_NO_STEP]
    if reason is None:
        problems.append(STUCK_NO_REASON)
    if since is None:
        problems.append(STUCK_NO_CREATED)
    elif created is None:
        problems.append(STUCK_CREATED_UNPARSEABLE)
    number, name = (int(match.group(1)), match.group(2)) if match else (None, None)
    last_good = None if last_good == NO_LAST_GOOD else last_good
    return (number, name, reason, last_good, created, created_format), tuple(problems)


def _read_options(lines) -> tuple[tuple[Option, ...], bool]:
    """(the options that could be read, whether another line was not one)."""
    options, malformed = {}, False
    for line in lines:
        if _blank(line):
            continue
        match = OPTION_RE.fullmatch(line)
        if match is None or match.group(5).startswith(OPTION_NOT_TEXT) or match.group(1) in options:
            malformed = True
            continue
        name, recommended, tag, value, text = match.groups()
        options[name] = Option(name, text, () if tag is None else ((tag, value),), recommended is not None)
    return tuple(options.values()), malformed


def _answer_whole(lines, ids) -> bool:
    """Whether the lines after `## Answer` hold a whole answer: a value for each key (the first counts), no
    `Done:`, and an option in `ids` or, with none, a text. `ids` is None when an option may have gone unread:
    then any option will do, since devagent reads option lines more leniently."""
    values = {}
    for match in map(ANSWER_VALUE_RE.fullmatch, lines):
        if match:
            values.setdefault(*match.groups())
    if values.keys() != ANSWER_KEYS:
        return False
    if values["Option"] == ANSWER_NONE:
        return values["Text"] != ANSWER_NONE
    return ids is None or values["Option"] in ids


def _read_question(lines) -> tuple[list[str], tuple]:
    """(problems, QuestionMarker's own fields) of a question's body. Every section is read on its own, so a
    damaged one costs only itself."""
    sections, problems = {}, set()
    current = []  # the lines before the first heading belong to no section
    for line in lines:
        if not line.startswith("## "):
            current.append(line)
            continue
        current = []
        if line not in QUESTION_SECTIONS:
            problems.add(QUESTION_UNKNOWN_SECTION)
        elif line in sections:
            problems.add(QUESTION_SECTION_REPEATED)
        else:
            sections[line] = current

    texts = {}
    for heading, problem in ((QUESTION_SECTION, QUESTION_NO_QUESTION), (IMPEDIMENT_SECTION, QUESTION_NO_IMPEDIMENT),
                             (OPTIONS_SECTION, QUESTION_NO_OPTIONS), (EVIDENCE_SECTION, QUESTION_NO_EVIDENCE)):
        texts[heading] = _joined(sections.get(heading, ())) or None
        if texts[heading] is None:
            problems.add(problem)

    options, malformed = _read_options(sections.get(OPTIONS_SECTION, ()))
    if malformed:
        problems.add(QUESTION_OPTION_MALFORMED)
    recommended = sum(option.recommended for option in options)
    if options and recommended != 1:
        problems.add(QUESTION_MANY_RECOMMENDED if recommended else QUESTION_NO_RECOMMENDED)

    how = (HOW_LINE_RE.fullmatch(line) for line in sections.get(HOW_SECTION, ()))
    number = next((match.group(1) for match in how if match), None)
    if number is None:
        problems.add(QUESTION_NO_NUMBER)

    answered = ANSWER_HEADING in lines
    if answered:
        ids = None if malformed or lines.count(OPTIONS_SECTION) > 1 else {option.id for option in options}
        if not _answer_whole(lines[lines.index(ANSWER_HEADING) + 1:], ids):
            problems.add(QUESTION_ANSWER_DAMAGED)
    return ([kind for kind in QUESTION_PROBLEM_KINDS if kind in problems],
            (number, texts[QUESTION_SECTION], texts[IMPEDIMENT_SECTION], options, texts[EVIDENCE_SECTION], answered))


def _read_kind(kind: str, lines) -> KindMarker:
    """A marker with a `Kind:` first line. The header ends at the first blank line or `## ` heading, and
    each key is one line of it, as devagent itself reads a header; the rest is the body."""
    end = next((i for i, line in enumerate(lines) if _blank(line) or line.startswith("## ")), len(lines))
    fields, problems = _header_fields(*(_header_value(lines[:end], name)
                                        for name in ("Step", "Reason", "Last good", "Created")))
    rest = lines[end:]
    if kind == QUESTION:
        found, parts = _read_question(rest)
        return QuestionMarker(*fields, (*problems, *found), kind, _joined(rest), *parts)
    return KindMarker(*fields, problems, kind, _joined(rest))


def read_stuck(text: str) -> StuckMarker:
    """A STUCK marker's fields. A marker whose first line is `Kind:` with a
    value is read by its header (_read_kind, #284); every other one as
    follows. Both devagent writers put `Created:` last and
    `Last good:` (when written) just before it, so the trailer is read from
    the end: the last line, when a `Created:` line, is the key; then the line
    now last, when a `Last good:` line, is the key. `Step:` is the first
    line. The reason is the first `Reason:` line left and every line after
    it, kept as written, so a `Created:` line inside a reason is reason
    text."""
    lines = text_lines(text)
    if lines and lines[0].startswith(KIND_PREFIX) and (kind := lines[0][len(KIND_PREFIX):].strip(" \t")):
        return _read_kind(kind, lines)
    while lines and _blank(lines[-1]):
        lines.pop()
    problems = []

    created, created_format = None, UNPARSEABLE
    has_created = False
    if lines and (value := _key(lines[-1], "Created")) is not None:
        lines.pop()
        has_created = True
        created, created_format = parse_created(value)
    last_good = None
    if lines and (value := _key(lines[-1], "Last good")) is not None:
        lines.pop()
        last_good = None if value == NO_LAST_GOOD else value

    step = step_name = None
    if lines and (value := _key(lines[0], "Step")) is not None:
        lines.pop(0)
        match = STUCK_STEP_RE.fullmatch(value)
        if match:
            step, step_name = int(match.group(1)), match.group(2)
    if step is None:
        problems.append(STUCK_NO_STEP)

    reason = None
    for i, line in enumerate(lines):
        value = _key(line, "Reason")
        if value is not None:
            reason = "\n".join([value, *lines[i + 1:]])
            break
    if reason is None:
        problems.append(STUCK_NO_REASON)

    if not has_created:
        problems.append(STUCK_NO_CREATED)
    elif created is None:
        problems.append(STUCK_CREATED_UNPARSEABLE)
    return StuckMarker(step, step_name, reason, last_good, created, created_format, tuple(problems))


DOCUMENT_STUCK_UNUSABLE = "document_stuck needs a stuck with content"


def document_stuck_usable(stuck) -> bool:
    """Whether the portfolio JSON's `stuck` (#202; duck-typed on .step, .reason and .since, as
    portfolio_json.IssueStuck holds them) can stand for its STUCK file: its step and since are both
    set and parse with this module's own grammar (STUCK_STEP_RE, parse_created). Any other marker,
    an all-null, empty or BOM-led one included, is read from disk."""
    if stuck is None:
        return False
    step, since = stuck.step, stuck.since
    return (isinstance(step, str) and STUCK_STEP_RE.fullmatch(step) is not None
            and isinstance(since, str) and parse_created(since)[0] is not None)


def needs_its_file(stuck) -> bool:
    """Whether a documented marker's file is opened all the same (#284). A question's parts are in the file
    alone, and a marker whose kind the document does not give may be a question."""
    return stuck.kind in (None, QUESTION)


def document_stuck(stuck) -> "Record":
    """The STUCK Record of a usable document `stuck` (document_stuck_usable): PRESENT, with the
    StuckMarker read_stuck would build from devagent's values. The reason is devagent's (the first
    `Reason:` line, stripped), and `last_good` is None: the document does not carry it. A `stuck` that
    gives a kind of its own ("stuck" is devagent's word for none) is a KindMarker with no body. An
    unusable `stuck` raises ValueError: a caller's bug, never a data outcome."""
    if not document_stuck_usable(stuck):
        raise ValueError(DOCUMENT_STUCK_UNUSABLE)
    fields, problems = _header_fields(stuck.step, stuck.reason, None, stuck.since)
    plain = stuck.kind in (None, NO_KIND)
    value = StuckMarker(*fields, problems) if plain else KindMarker(*fields, problems, stuck.kind, None)
    return Record(PRESENT, value, None)


# --- checklists ------------------------------------------------------------------------------

# devagent's step line (scripts/lib/checklist.sh:68 at the pin), with
# [[:space:]] as space, tab, form feed and vertical tab, and the step number
# bounded. The name is the token only, as devagent reads it.
STEP_RE = re.compile(r"- \[(.)\][ \t\f\v]+([0-9]{1,9})\.[ \t\f\v]+([A-Za-z][A-Za-z0-9_-]*)")  # match
REVISION_PREFIX = "## Revision "
REVISION_RE = re.compile(r"## Revision ([0-9]{1,9})(?![0-9])")  # match
GLYPHS = " x-!~?P"
DONE_GLYPHS = "x-"
PROGRESS_GLYPHS = "x~"
PARKED_GLYPH = "P"
STUCK_GLYPH = "!"
WAITING_GLYPH = "?"

CHECKLIST_NO_STEPS = "checklist_no_steps"
CHECKLIST_ACTIVE_BLOCK_EMPTY = "checklist_active_block_empty"
CHECKLIST_BAD_GLYPH = "checklist_bad_glyph"


@dataclass(frozen=True)
class Step:
    number: int
    name: str
    glyph: str


@dataclass(frozen=True)
class ChecklistState:
    next_step: Step | None
    parked_step: Step | None
    stuck_step: Step | None
    all_done: bool
    shows_progress: bool
    revision: int | None
    problems: tuple[str, ...]
    steps: tuple[Step, ...]  # the active block's steps, in file order

    @property
    def parked(self) -> bool:
        return self.parked_step is not None


def is_parked(leaf_state: str | None, checklist: ChecklistState | None) -> bool:
    """Whether an issue is parked: by its first leaf's state, or by its checklist. None: it has no such
    leaf, or no checklist that was read. The fires and the lanes (#286) both ask here."""
    return leaf_state == "parked" or (checklist is not None and checklist.parked)


def _steps(lines) -> list[Step]:
    steps = []
    for line in lines:
        match = STEP_RE.match(line)
        if match:
            steps.append(Step(int(match.group(2)), match.group(3), match.group(1)))
    return steps


def _first_glyph(active, everything, glyph) -> Step | None:
    """The first row carrying `glyph` in the active block, else in the whole
    file: devagent's checklist_find_glyph_line."""
    for steps in (active, everything):
        for step in steps:
            if step.glyph == glyph:
                return step
    return None


def read_checklist(text: str) -> ChecklistState:
    """A checklist's state, read as devagent reads it: the active block is
    every line after the last `## Revision ` heading (the whole file with
    none); the next step is its first row not `x` or `-`."""
    lines = text_lines(text)
    start, revision = 0, None
    for i, line in enumerate(lines):
        if line.startswith(REVISION_PREFIX):
            start = i + 1
            match = REVISION_RE.match(line)
            revision = int(match.group(1)) if match else None
    everything = _steps(lines)
    active = _steps(lines[start:])
    problems = []
    if not everything:
        problems.append(CHECKLIST_NO_STEPS)
    elif not active:
        problems.append(CHECKLIST_ACTIVE_BLOCK_EMPTY)
    if any(step.glyph not in GLYPHS for step in everything):
        problems.append(CHECKLIST_BAD_GLYPH)
    next_step = next((step for step in active if step.glyph not in DONE_GLYPHS), None)
    return ChecklistState(
        next_step=next_step,
        parked_step=_first_glyph(active, everything, PARKED_GLYPH),
        stuck_step=_first_glyph(active, everything, STUCK_GLYPH),
        all_done=bool(active) and next_step is None,
        shows_progress=any(step.glyph in PROGRESS_GLYPHS for step in everything),
        revision=revision,
        problems=tuple(problems),
        steps=tuple(active),
    )


LOG_PREFIX = "## Log"
# No two neighbouring repeats match the same character, so one long line takes linear time.
LOG_ENTRY_RE = re.compile(
    r"- ([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2})[ \t]+([^: \t][^:]*):[ \t]*(.*)")  # fullmatch


@dataclass(frozen=True, slots=True)
class LogEntry:
    """One line of a checklist's log. The parts are None when the line does not have devagent's form."""

    text: str  # the line, as written
    at: datetime | None  # the writer's local time, naive; None also for a time that does not exist
    step: str | None
    message: str | None


def _log_entry(line: str) -> LogEntry:
    match = LOG_ENTRY_RE.fullmatch(line)
    if match is None:
        return LogEntry(line, None, None, None)
    time, step, message = match.groups()
    return LogEntry(line, parse_created(time)[0], step, message)


def read_log(text: str) -> tuple[LogEntry, ...]:
    """The entries of a checklist's log, in file order: every line that is not blank in a section whose
    heading starts `## Log`, to the next line starting `## `."""
    entries, in_log = [], False
    for line in text_lines(text):
        if line.startswith("## "):
            in_log = line.startswith(LOG_PREFIX)
        elif in_log and not _blank(line):
            entries.append(_log_entry(line))
    return tuple(entries)


# What the merge step logs when it leaves its row at WAITING_GLYPH: its rule, or a line of its own for rule 19.
MERGE_STEP = "mergemr"
MERGE_WAIT_RE = re.compile(r"waiting \(([0-9]{1,3}|read)\):")  # match
MERGE_ACCEPTED, MERGE_ACCEPTED_RULE = "merge accepted ", "19"
MERGE_WAIT = "waiting ("  # how every wait but rule 19's starts, one whose rule cannot be read too


def last_merge_wait(log) -> tuple[str | None, datetime | None]:
    """(rule, time as written) of the last run that left the merge step waiting; None for what is not known."""
    for entry in reversed(log):
        if entry.step == MERGE_STEP:
            match = MERGE_WAIT_RE.match(entry.message)
            if match or entry.message.startswith(MERGE_ACCEPTED):
                return match[1] if match else MERGE_ACCEPTED_RULE, entry.at
    return None, None


def merge_wait_unread(log) -> bool:
    """Whether the last wait of the merge step is one whose rule cannot be read, which last_merge_wait passes over."""
    last = next((entry.message for entry in reversed(log) if entry.step == MERGE_STEP
                 and entry.message.startswith((MERGE_WAIT, MERGE_ACCEPTED))), "")
    return last.startswith(MERGE_WAIT) and MERGE_WAIT_RE.match(last) is None


# --- plans -----------------------------------------------------------------------------------

TASKS_HEADING_RE = re.compile(r"## Tasks[ \t]*")  # fullmatch
CHECKBOX_RE = re.compile(r"- \[(.)\] (.*)")  # fullmatch; column 0 only
TASK_HEADING_RE = re.compile(r"#{2,4}[ \t]+(Task[ \t]+[0-9].*)")  # fullmatch; a digit after Task
NUMBERED_RE = re.compile(r"[0-9]+[.)][ \t]+(.*)")  # fullmatch
TICKED = "xX"

CHECKBOX = "checkbox"
HEADINGS = "headings"
NUMBERED = "numbered"
UNRECOGNISED = "unrecognised"
NONE = "none"
SHAPE_RES = ((CHECKBOX, CHECKBOX_RE), (HEADINGS, TASK_HEADING_RE), (NUMBERED, NUMBERED_RE))

PLAN_TASKS_UNRECOGNISED = "plan_tasks_unrecognised"


@dataclass(frozen=True)
class PlanState:
    shape: str
    next_task: str | None
    marks_done: bool
    problems: tuple[str, ...]


def _headings(lines) -> PlanState:
    for line in lines:
        match = TASK_HEADING_RE.fullmatch(line)
        if match:
            return PlanState(HEADINGS, match.group(1), False, ())
    return PlanState(NONE, None, False, ())


def read_plan(text: str) -> PlanState:
    """A plan's task list. In the `## Tasks` section (to the next line
    starting `## `) the first line of a task shape (check box, `Task N`
    heading, numbered item; column 0) fixes the shape, and only lines of that
    shape are tasks. With no section, or one with no task-shaped line that a
    level-2 `## Task N` heading ends, a `Task N` heading anywhere gives
    `headings`. Code fences are not interpreted."""
    lines = text_lines(text)
    start = next((i for i, line in enumerate(lines) if TASKS_HEADING_RE.fullmatch(line)), None)
    if start is None:
        return _headings(lines)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    section = lines[start + 1:end]
    found = next(((shape, pattern) for line in section for shape, pattern in SHAPE_RES if pattern.fullmatch(line)),
                 None)
    if found is None:
        if end < len(lines) and TASK_HEADING_RE.fullmatch(lines[end]):
            return _headings(lines)
        return PlanState(UNRECOGNISED, None, False, (PLAN_TASKS_UNRECOGNISED,))
    shape, pattern = found
    matches = [m for m in (pattern.fullmatch(line) for line in section) if m]
    if shape == CHECKBOX:
        open_task = next((m.group(2) for m in matches if m.group(1) not in TICKED), None)
        return PlanState(CHECKBOX, open_task, any(m.group(1) in TICKED for m in matches), ())
    return PlanState(shape, matches[0].group(1), False, ())


# --- issue folders and planning directories -----------------------------------------------

KEY = "devdoc_dir"
STUCK_FILE = "STUCK"
CHECKLIST_FILE = "checklist.md"
PLAN_FILE = "imPlan.md"
RECORD_FILES = ((STUCK_FILE, "stuck", read_stuck), (CHECKLIST_FILE, "checklist", read_checklist),
                (PLAN_FILE, "plan", read_plan))

PRESENT = "present"
ABSENT = "absent"
UNREADABLE = "unreadable"
# A plain file the site read's listing shows and does not open: every imPlan.md (#171), and a
# STUCK marker the portfolio JSON documents (#202). A documented STUCK that had to be opened (#284)
# and could not be read is LISTED too, with the reason: the document still describes it. Never
# ABSENT, so a caller cannot read "no plan" or "no marker" from it, and it carries no value: a
# listed STUCK's marker is the document's, taken through document_stuck. read_issue_records opens
# all three files.
LISTED = "listed"
READ = "read"
NOT_READ = "not_read"

UNKNOWN_ERROR = "unknown error"
FILE_IS_LINK = "{name} is a link"
FILE_NOT_FILE = "{name} is not a file"
FILE_CANNOT_READ = "{name} cannot be read: {error}"
FILE_NOT_UTF8 = "{name} is not valid UTF-8 at byte {offset}"
FOLDER_MISSING = "issue folder does not exist"
FOLDER_NOT_DIR = "issue folder is not a directory"
FOLDER_IS_LINK = "issue folder is a link"
FOLDER_CANNOT_READ = "issue folder cannot be read: {error}"
PLANNING_MISSING = "planning directory does not exist"
PLANNING_NOT_DIR = "planning directory is not a directory"
PLANNING_CANNOT_LIST = "planning directory cannot be listed: {error}"
SKIPPED_LINK = "is a link"
REASONS = (FILE_IS_LINK, FILE_NOT_FILE, FILE_CANNOT_READ, FILE_NOT_UTF8, FOLDER_MISSING, FOLDER_NOT_DIR,
           FOLDER_IS_LINK, FOLDER_CANNOT_READ, PLANNING_MISSING, PLANNING_NOT_DIR, PLANNING_CANNOT_LIST,
           SKIPPED_LINK)


@dataclass(frozen=True)
class Record:
    status: str  # PRESENT, ABSENT, UNREADABLE, or LISTED (a plan or documented STUCK the site read did not open)
    value: object  # the parsed StuckMarker, ChecklistState or PlanState when present
    reason: str | None  # why it is unreadable; never an absolute path


@dataclass(frozen=True)
class IssueRecords:
    issue: str  # the folder's name, as on disk
    stuck: Record
    checklist: Record
    plan: Record


@dataclass(frozen=True)
class SiteRecords:
    status: str  # READ or NOT_READ
    reason: str | None
    issues: dict  # folder name -> IssueRecords, in sorted name order
    skipped: dict  # folder name -> reason, in sorted name order


def _why(e: Exception) -> str:
    return error_reason(e) or UNKNOWN_ERROR


def _list(roots, path, site, key=KEY):
    """list_confined, tried twice on FileNotFoundError: an entry devagent
    renames away while the folder is listed must not read as a missing
    folder."""
    try:
        return list_confined(roots, path, key=key, site=site)
    except FileNotFoundError:
        return list_confined(roots, path, key=key, site=site)


def _all_unreadable(issue: str, reason: str) -> IssueRecords:
    record = Record(UNREADABLE, None, reason)
    return IssueRecords(issue, record, record, record)


def _by_listing(entries, name) -> Record | None:
    """The record the folder's listing alone decides; None for a plain file, which must be opened."""
    entry = entries.get(name)
    if entry is None:
        return Record(ABSENT, None, None)
    if entry.is_link:
        return Record(UNREADABLE, None, FILE_IS_LINK.format(name=name))
    if not entry.is_file:
        return Record(UNREADABLE, None, FILE_NOT_FILE.format(name=name))
    return None


def _record(roots, folder, entries, name, reader, site) -> Record:
    listed = _by_listing(entries, name)
    if listed is not None:
        return listed
    try:
        data = read_bytes_confined(roots, os.path.join(folder, name), key=KEY, site=site, follow_links=False)
    except FileNotFoundError:
        # Gone since the listing (devagent's unstuck deletes STUCK): absent,
        # not unreadable, so a collector that fails closed sees no fire.
        return Record(ABSENT, None, None)
    except (OSError, ValueError, OutsideRoots) as e:
        return Record(UNREADABLE, None, FILE_CANNOT_READ.format(name=name, error=_why(e)))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        return Record(UNREADABLE, None, FILE_NOT_UTF8.format(name=name, offset=e.start))
    return Record(PRESENT, reader(text), None)


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def newer_than_document(mtime_ns: int, generated_at: datetime) -> bool:
    """Whether a file modified at `mtime_ns` changed in a later whole second than the portfolio
    JSON's `generated_at` (#205, #202): devagent writes that time in whole seconds (a fraction is
    floored), so a file written in the second it stamps is not newer."""
    return mtime_ns // 10**9 > (generated_at - _EPOCH) // timedelta(seconds=1)


def _stuck_listed(entries, newer_than) -> bool:
    """Whether a documented STUCK may be LISTED rather than opened (#202): the listing shows it as
    a plain file, and, when `newer_than` (the portfolio JSON's generated_at) is given, it was not
    modified in a later whole second than that (newer_than_document, as for WBS.md). A listing that
    gives no mtime counts as newer: the marker is opened."""
    entry = entries.get(STUCK_FILE)
    if entry is None or entry.is_link or not entry.is_file:
        return False
    if newer_than is None:
        return True
    if entry.mtime_ns is None:
        return False
    return not newer_than_document(entry.mtime_ns, newer_than)


def _described(record: Record, stuck) -> Record:
    """A documented STUCK's record once its file was opened for its kind (#284). `stuck` is the
    document's. A question is the file's, and so is a marker the document wrongly calls one. Any other
    keeps the document's step, reason and time (#202) and gains the file's kind and body."""
    if record.status == UNREADABLE:
        return Record(LISTED, None, record.reason)
    if record.status != PRESENT or stuck_kind(record.value) == QUESTION or stuck.kind == QUESTION:
        return record
    ours = document_stuck(stuck).value
    if isinstance(record.value, KindMarker):
        ours = KindMarker(**vars(ours), kind=record.value.kind, body=record.value.body)
    return Record(PRESENT, ours, None)


def _read_folder(roots, folder: str, issue: str, site, *, plans=True, documented=False,
                 newer_than=None, described=None, reader=None) -> IssueRecords:
    """The three records of a folder already known not to be a link. With plans=False the plan
    is never opened: a plain imPlan.md the listing shows is LISTED (#171). With documented=True
    (the portfolio JSON holds this issue's marker, #202) a STUCK that _stuck_listed admits is
    LISTED too, unless `described` (the document's `stuck`, #284) says to open it: then _described
    decides. Every other STUCK is opened as before. A `reader` takes the place of the STUCK and
    checklist parsers."""
    try:
        listed = _list(roots, folder, site)
    except FileNotFoundError:
        return _all_unreadable(issue, FOLDER_MISSING)
    except NotADirectoryError:
        return _all_unreadable(issue, FOLDER_NOT_DIR)
    except (OSError, ValueError, OutsideRoots) as e:
        return _all_unreadable(issue, FOLDER_CANNOT_READ.format(error=_why(e)))
    entries = {entry.name: entry for entry in listed}
    if documented and _stuck_listed(entries, newer_than):
        stuck = Record(LISTED, None, None)
        if described is not None:
            stuck = _described(_record(roots, folder, entries, STUCK_FILE, read_stuck, site), described)
    else:
        stuck = _record(roots, folder, entries, STUCK_FILE, reader or read_stuck, site)
    checklist = _record(roots, folder, entries, CHECKLIST_FILE, reader or read_checklist, site)
    if plans:
        plan = _record(roots, folder, entries, PLAN_FILE, read_plan, site)
    else:
        plan = _by_listing(entries, PLAN_FILE)
        if plan is None:
            plan = Record(LISTED, None, None)
    return IssueRecords(issue, stuck, checklist, plan)


def _find(entries, name):
    """The entry named `name`; by the platform's case rule when no name matches exactly."""
    for entry in entries:
        if entry.name == name:
            return entry
    folded = os.path.normcase(name)
    return next((entry for entry in entries if os.path.normcase(entry.name) == folded), None)


def read_issue_records(roots, issue_dir, *, site=None) -> IssueRecords:
    """The STUCK, checklist.md and imPlan.md records of one issue folder.

    Every listing and read goes through gantry.roots under the devdoc_dir
    key and follows no link: a linked issue folder or record file is
    unreadable and its target is never opened. Never raises for a missing,
    odd or refused path."""
    folder = os.path.normpath(os.fspath(issue_dir))
    issue = os.path.basename(folder)
    parent = os.path.dirname(folder) or "."
    try:
        siblings = _list(roots, parent, site)
    except OutsideRoots:
        siblings = None  # the issue folder may be a root itself; it is listed below
    except FileNotFoundError:
        return _all_unreadable(issue, FOLDER_MISSING)
    except (OSError, ValueError) as e:
        return _all_unreadable(issue, FOLDER_CANNOT_READ.format(error=_why(e)))
    if siblings is not None:
        entry = _find(siblings, issue)
        if entry is None:
            return _all_unreadable(issue, FOLDER_MISSING)
        if entry.is_link:
            return _all_unreadable(issue, FOLDER_IS_LINK)
        if not entry.is_dir:
            return _all_unreadable(issue, FOLDER_NOT_DIR)
    return _read_folder(roots, folder, issue, site)


@dataclass(frozen=True)
class IssueTexts:
    """An issue's checklist.md and STUCK as text; None: no such file, or it is in `not_read`."""

    checklist: str | None
    stuck: str | None
    not_read: dict[str, str]  # {"checklist" or "stuck": why it could not be read}


def read_issue_texts(roots, planning_dir, issue: str, *, site) -> IssueTexts | None:
    """The two files of one issue folder, unparsed (#320), or None when it has neither or is gone.

    `issue` must be the name of a folder that read_site_records read: that
    one is a direct subfolder and no link. It is not checked again here."""
    folder = _read_folder(roots, os.path.join(os.fspath(planning_dir), issue), issue, site, plans=False, reader=str)
    records = {"checklist": folder.checklist, "stuck": folder.stuck}
    if all(record.status == ABSENT or record.reason == FOLDER_MISSING for record in records.values()):
        return None
    return IssueTexts(folder.checklist.value, folder.stuck.value,
                      {part: record.reason for part, record in records.items() if record.status == UNREADABLE})


def read_site_records(roots, planning_dir, *, site=None, stuck_listed=frozenset(),
                      stuck_newer_than=None, stuck_open=None) -> SiteRecords:
    """The records of every direct subfolder of a planning directory that
    holds at least one of the three files, keyed by its name on disk. A
    linked subfolder is not read and is listed in `skipped`; nothing deeper
    is listed.

    STUCK and checklist.md are read; imPlan.md is never opened (#171). Its
    record comes from the folder's listing: ABSENT, UNREADABLE for a link or
    a non-file, else LISTED. A caller that needs a plan reads its issue
    folder with read_issue_records.

    `stuck_listed` names the folders whose STUCK marker the portfolio JSON
    documents (#202). Such a folder's STUCK, when its listing shows a plain
    file not modified after `stuck_newer_than` (the document's generated_at;
    None checks no time), is LISTED and not opened; every other STUCK is
    read as before, so the default opens every one.

    `stuck_open` ({folder name: the document's `stuck`}, #284) names those of
    `stuck_listed` whose file is opened all the same, for its kind. A question
    is read from its file; any other marker keeps the document's step, reason
    and time; one that cannot be read is LISTED, with the reason."""
    try:
        listed = _list(roots, planning_dir, site)
    except FileNotFoundError:
        return SiteRecords(NOT_READ, PLANNING_MISSING, {}, {})
    except NotADirectoryError:
        return SiteRecords(NOT_READ, PLANNING_NOT_DIR, {}, {})
    except (OSError, ValueError, OutsideRoots) as e:
        return SiteRecords(NOT_READ, PLANNING_CANNOT_LIST.format(error=_why(e)), {}, {})
    issues, skipped = {}, {}
    for entry in sorted(listed, key=lambda e: e.name):
        if entry.is_link:
            if not entry.is_file:
                skipped[entry.name] = SKIPPED_LINK
            continue
        if not entry.is_dir:
            continue
        records = _read_folder(roots, os.path.join(os.fspath(planning_dir), entry.name), entry.name, site,
                               plans=False, documented=entry.name in stuck_listed, newer_than=stuck_newer_than,
                               described=(stuck_open or {}).get(entry.name))
        if any(record.status != ABSENT for record in (records.stuck, records.checklist, records.plan)):
            issues[entry.name] = records
    return SiteRecords(READ, None, issues, skipped)


PROBLEM_KINDS = (STUCK_NO_STEP, STUCK_NO_REASON, STUCK_NO_CREATED, STUCK_CREATED_UNPARSEABLE, CHECKLIST_NO_STEPS,
                 CHECKLIST_ACTIVE_BLOCK_EMPTY, CHECKLIST_BAD_GLYPH, PLAN_TASKS_UNRECOGNISED)
