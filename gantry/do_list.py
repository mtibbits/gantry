"""What the operator must do now, as one plain value (#296).

    do_value(inputs, roots=..., pages=..., fires=..., reasons=..., limit=..., sample=...) -> dict

`inputs` is what the lane board is made from (gantry/lane_board.py). Whether an issue needs the operator is decided in
gantry/lane_states.py alone: every item here is one of its needs, the next issue of an idle lane, or a machine that is
down or away. One kind of need is left out: a merge wait that is older than one Gantry cannot read, which the lane
board still shows. The daily page (gantry/views/daily.py) is drawn from the value alone.

Every command comes from gantry/devagent_commands.py. No text of a question, a STUCK file, a session or a machine is
ever under a `command` key, so a page can show the two differently.

It is pure: it opens no file, reads no clock and changes nothing it is given. docs/daily-screen.md, "The Do list",
states the rules and the words.
"""

from typing import NamedTuple

from gantry import phases
from gantry.actuals import leaf_issues
from gantry.devagent_commands import NO_COMMAND_WHY, command, pull, ship_number
from gantry.devagent_records import (MERGE_STEP, QUESTION, QUESTION_ANSWER_DAMAGED, QUESTION_NO_OPTIONS,
                                     QUESTION_OPTION_MALFORMED, QUESTION_SECTION_REPEATED, WAITING_GLYPH, KindMarker,
                                     last_merge_wait, merge_wait_unread)
from gantry.lane_board import is_stranded, lane_time, public
from gantry.lane_plan import NO_LEAF, REPEATED_ISSUE
from gantry.lane_states import (ASKED, BUSY, FINISHED, IDLE, IN_PROGRESS, MERGE, MERGE_AGAIN, NEED_WHY, NEEDS, NEW,
                                PARKED, PERSON_RULES, PHASE_BREAK, RECORDS_WHY, SESSION_WHY, STOPPED, STUCK, UNKNOWN,
                                WORKING_WHY, IssueState, stuck_need)
from gantry.links import item_anchor, leaf_href
from gantry.live_snapshot import READ
from gantry.machine_health import AWAY, DOWN

# What an item is: a need of lane_states, a question whose answer stopped part way, a machine, or an issue to start.
UNFINISHED, NEXT = "unfinished", "next"
KINDS = (*NEEDS, UNFINISHED, DOWN, AWAY, NEXT)
GROUPS = DECIDE, QUICK, START = "decide", "quick", "start"
GROUP = {QUESTION: DECIDE, STUCK: DECIDE, ASKED: DECIDE, STOPPED: DECIDE, DOWN: DECIDE, AWAY: DECIDE,
         UNFINISHED: QUICK, PHASE_BREAK: QUICK, MERGE: QUICK, MERGE_AGAIN: QUICK, NEXT: START}

UNFINISHED_WHY = "the answer to the question of {issue} stopped part way"
MERGE_WHY = {
    "2": "merge {pull} by hand: devagent has no address for it",
    "5": "merge {pull}: it is a draft, so make it ready first",
    "6": "merge {pull}: it is stacked on another branch, so that one comes first",
    "8": "merge {pull}: devagent waits for you to do it",
}
MERGE_OTHER = "its merge step waits for you (rule {rule})"  # a rule that this table does not have yet
PULL, ITS_PULL = "pull request {number}", "its pull request"
REPLY = "reply in that session"
ON_ANOTHER = "{why} (on {machine})"  # a need on another machine than its item
SAID_LEFT_OUT = "the machine service leaves out what sessions said"
SAID_UNKNOWN = "what it last said is not known"
ANOTHER_SESSION = ("another session of this project is on {machine}; both work in one checkout unless the project uses "
                   "worktrees")
NEXT_WHY = {NEW: "no session is working in the lane {lane}, and {issue} could start",
            PARKED: "no session is working in the lane {lane}, and {issue}, which is parked, could go on",
            IN_PROGRESS: "no session is working in the lane {lane}, and {issue} could go on"}
NEXT_UNSURE = "it may wait for another issue: the recorded dependencies of {machines} were not read"
DOWN_WHY = "the machine is down"
AWAY_WHY = "the machine is away, and a session was working on it when it was last heard from"

NO_COMMAND = "no command, because {why}"
OPTIONS_NOT_READ = NO_COMMAND.format(why="not every option could be read")
ANSWER_NOT_READ = NO_COMMAND.format(why="its answer could not be read")
CHECKLIST_UNUSABLE = NO_COMMAND.format(why="its checklist cannot be used: {why}")
TAKEN_UP = NO_COMMAND.format(why="another session is on it, on {machine}")
# With one of these a question may have an option that is not in the list.
OPTIONS_IN_DOUBT = frozenset({QUESTION_OPTION_MALFORMED, QUESTION_SECTION_REPEATED, QUESTION_NO_OPTIONS})

CHECK_SAY = "in that session; go on only when it prints {issue}"
IN_SESSION, THEN = "in that session", "then"
OPEN_SAY = "in the project's folder on {machine}, in Git Bash on Windows"
ANY_SESSION = "in a session of this project"

QUESTION_LABEL, IMPEDIMENT_LABEL, EVIDENCE_LABEL = "Question", "Impediment", "Evidence"
STEP_LABEL, REASON_LABEL, TEXT_LABEL = "Step", "Reason", "Text"
SESSION_LABEL, WAITS_LABEL, SAID_LABEL = "Session", "It waits for", "The last thing it said"
STRANDED_LABEL = "Stranded on it"
AT_WORK_LABEL = "At work when last heard from"

# What the list as a whole says. With any of the COMFORTING states nothing was left unconfirmed; outside the sample the
# page's script shows one only after it has checked the age of the page and of the snapshots.
NEEDS_YOU, NEEDS_UNCONFIRMED, CANNOT_CONFIRM = "needs", "needs-unconfirmed", "cannot-confirm"
COMFORTING = FIRES_ONLY, CAN_START, NOTHING = "fires-only", "can-start", "none"
UNCHECKED, NONE_AT_BUILD = "unchecked", "none-at-build"
DO_STATES = (NEEDS_YOU, NEEDS_UNCONFIRMED, CANNOT_CONFIRM, *COMFORTING, UNCHECKED)
ONE_NEEDS, SOME_NEED = "1 thing needs you", "{n} things need you"
ONE_CAN_START, SOME_CAN_START = "1 lane can start", "{n} lanes can start"
NOT_COMPLETE = "{text}; cannot confirm the list is complete"
CANNOT_TEXT = "cannot confirm: {reason}"
UNCHECKED_TEXT = "cannot confirm: this page has not checked its age"
FIRES_TEXT, FIRES_START_TEXT = "only the fires above", "only the fires above; {lanes}"
START_TEXT, NOTHING_TEXT = "nothing to decide; {lanes}", "nothing needs you"
AT_BUILD_TEXT = "nothing on fire at the last build; {text}"
LATE_TEXT = "cannot confirm: {machine}'s snapshot is no longer current"

RUNNING_TEXT = "{issue}, on {machine}"
RUNNING_NO_ISSUE = "a session whose issue is not known, on {machine}"
RUNNING_OF = "a session of {site} whose issue is not known, on {machine}"

# What could not be confirmed.
NOT_WORKED_OUT = "the lanes could not be worked out"
MACHINE_LINE = "{machine}: {why}"
OUT_OF_REACH = "it travels and is out of reach"
NOT_READ_PART = "{part} not read: {reason}"
NOT_READ_OF = "{part} of {of} not read: {reason}"
SILENT_LANE, SILENT_LANES = "nothing is known of the lane {lanes}", "nothing is known of the lanes {lanes}"
SESSION_ON = "what the session {session} on {machine} is doing is not known"
ASKS_NO_ISSUE = "the session {session} on {machine} waits for you, and its issue is not known"
BREAK_NO_ISSUE = "the session {session} on {machine} stopped at a phase break, and its issue is not known"
CHECKLIST_LINE = "the checklist of {issue} cannot be used: {why}"
MERGE_WAITS = "{issue} waits at its merge step, and for {what} is not known"
PLAN_LINE, PLAN_LINE_WHOLE = "the lane plan, {where}: {message}", "the lane plan: {message}"
UNUSED_STUCK = "another copy of {issue}, on {machine}, has a STUCK file"
HARMLESS_PROBLEMS = frozenset({REPEATED_ISSUE, NO_LEAF})  # they hide no lane and no issue


class _Issue(NamedTuple):
    """An open issue as the board has it, with its place in the plan: a lane's issue, or one in no lane."""

    state: IssueState
    planned: object  # its LaneIssue; None in no lane
    place: tuple[int, int]


def anchor(roots, site, issue) -> str:
    """The id of an issue's item."""
    return item_anchor(public(f"{site}:{issue}", roots))


def _named(key) -> str:
    return ":".join(key)


def _since(needs):
    """The longest wait of an item's needs, or None when no time is known."""
    return min((need.since for need in needs if need.since is not None), default=None)


def _part(label, text) -> list:
    return [] if text is None else [{"label": label, "text": text}]


def _item(anchor, kind, title, **more) -> dict:
    return {"anchor": anchor, "kind": kind, "site": None, "issue": None, "title": title, "href": None, "machine": None,
            "why": [], "since": None, "seen": None, "parts": [], "more": [], "options": [], "steps": [],
            "no_command": None, **more}


class _Refused(Exception):
    """Why an item has no command."""


def _built(made) -> str:
    text, part = made
    if text is None:
        raise _Refused(NO_COMMAND_WHY.format(part=part))
    return text


class _Items:
    """The items of one board."""

    def __init__(self, inputs, roots, pages):
        self.inputs, self.roots, self.pages = inputs, roots, pages
        board = inputs.board
        self.issues = {}  # {key: _Issue}; the first lane that has the issue counts
        for n, (planned, lane) in enumerate(zip(inputs.plan.lanes, board.lanes, strict=True)):
            for place, (one, state) in enumerate(zip(planned.issues, lane.issues, strict=True)):
                self.issues.setdefault((state.site, state.issue), _Issue(state, one, (n, place)))
        for place, loose in enumerate(board.loose):
            state = loose.issue
            self.issues[state.site, state.issue] = _Issue(state, None, (len(board.lanes), place))
        self.sessions = [*(one for lane in board.lanes for one in lane.sessions), *board.sessions]
        # What another open issue waits for.
        self.holding_up = {(wait.site, wait.issue) for issue in self.issues.values()
                           for wait in issue.state.waits_for if wait.issue is not None}
        self.leaves = {}  # {site: {issue: its leaf}}, for the issues in no lane

    # What the inputs say.

    def record(self, key):
        return self.inputs.records.get(key)

    def snapshot(self, machine):
        """The machine's current snapshot, or the last one read."""
        result = self.inputs.machines.get(machine)
        return (result and result.snapshot) or self.inputs.last_read.get(machine)

    def health(self, machine):
        health = self.inputs.health
        return None if health is None or machine not in health else health[machine].health

    def leaf(self, key):
        """The leaf that an item links to, or None."""
        site, issue = key
        planned = self.issues[key].planned
        if planned is not None:
            return planned.leaf
        if site not in self.leaves:
            data = self.inputs.planning.sites.get(site)
            self.leaves[site] = {} if data is None else leaf_issues(data)
        return self.leaves[site].get(issue)

    def unusable(self, key) -> str | None:
        """Why the issue's checklist cannot be used, or None."""
        record = self.record(key)
        problems = record.checklist.problems if record is not None and record.checklist is not None else ()
        return "; ".join(phases.WHY_PROBLEM[problem] for problem in problems) or None

    def sessions_of(self, need) -> list:
        """The sessions that a need is about: one, or several that wait since the same moment."""
        return [one for one in self.sessions
                if (one.session.site, one.session.issue, one.machine, one.past, one.session.since)
                == (need.site, need.issue, need.machine, need.past, need.since)
                and (one.session.state == "needs_operator" if need.kind == ASKED else
                     one.session.state == "idle" if need.kind == STOPPED else one.session.stopped_before is not None)]

    def others(self, machine, site, own=None) -> bool:
        """Whether another session of the site is in the machine's current snapshot."""
        return any(one.machine == machine and not one.past and one.session.site == site and one is not own
                   for one in self.sessions)

    def may_be_on_another(self, machine, key) -> bool:
        """Whether another issue of the project may be in progress on the machine, by its files or by a session."""
        if self.doubtful(machine):
            return True
        snapshot, (site, issue) = self.inputs.machines[machine].snapshot, key
        if any(one.site == site and one.issue != issue and (one.issue is None or one.state != "idle")
               for one in snapshot.sessions):
            return True
        others = (self.issues.get((site, one.issue)) for one in (*snapshot.issues, *snapshot.sessions)
                  if one.site == site and one.issue != issue)
        return any(other is None or other.state.status == IN_PROGRESS for other in others)

    # An issue's item.

    def href(self, key) -> str | None:
        leaf, site = self.leaf(key), key[0]
        return leaf_href(site, leaf.key, from_top=True) if leaf is not None and site in self.pages else None

    def item(self, kind, key, **more) -> dict:
        leaf, (site, issue) = self.leaf(key), key
        title = leaf.title if leaf is not None and leaf.title.strip() else issue
        return _item(anchor(self.roots, *key), kind, title, site=site, issue=issue, href=self.href(key), **more)

    def of_needs(self, needs) -> dict:
        """The item of one issue's needs, in the order of NEEDS: the first gives its group and its commands."""
        first, key = needs[0], (needs[0].site, needs[0].issue)
        marker = self.issues[key].state.stuck
        kind = UNFINISHED if first.kind == QUESTION and getattr(marker, "answered", False) else first.kind
        item = self.item(kind, key, machine=first.machine, since=lane_time(_since(needs)))
        if first.past:
            item["seen"] = lane_time(self.record(key).source.taken_at)
        for need in needs:
            self.tell(item, need)
        item["why"] = list(dict.fromkeys(item["why"]))  # two sessions can need the same
        try:
            item["steps"] = self.add_commands(item, first, key, marker)
        except _Refused as why:
            item["no_command"] = str(why)
            for option in item["options"]:
                option["command"] = None
        return item

    def tell(self, item, need):
        """Add what the page says of the need, but for its commands."""
        words = UNFINISHED_WHY if (need.kind, item["kind"]) == (QUESTION, UNFINISHED) else NEED_WHY[need.kind]
        why = self.merge_words(need) if need.kind == MERGE else words.format(issue=need.issue)
        elsewhere = need.machine not in (None, item["machine"])
        item["why"].append(ON_ANOTHER.format(why=why, machine=need.machine) if elsewhere else why)
        if need.kind in (QUESTION, STUCK):
            marker = self.issues[need.site, need.issue].state.stuck
            (self.tell_question if need.kind == QUESTION else self.tell_stuck)(item, marker)
        if need.kind not in (ASKED, STOPPED, PHASE_BREAK):
            return
        sessions = self.sessions_of(need)
        if need.kind == PHASE_BREAK:
            item["parts"] += _part(SESSION_LABEL, sessions[0].session.name)
            if self.others(need.machine, need.site, sessions[0]):
                item["why"].append(ANOTHER_SESSION.format(machine=need.machine))
            return
        item["why"].append(REPLY)
        for session in (one.session for one in sessions):
            item["parts"] += _part(SESSION_LABEL, session.name) + _part(WAITS_LABEL, session.waiting_for)
            item["more"] += _part(SAID_LABEL, session.last_said)
            if session.last_said is None:
                snapshot = next((s for s in (self.snapshot(need.machine), self.inputs.last_read.get(need.machine))
                                 if s is not None and session in s.sessions), None)
                item["why"].append(SAID_LEFT_OUT if snapshot is not None and snapshot.text_left_out else SAID_UNKNOWN)

    def tell_question(self, item, marker):
        # A question that the portfolio document gives has no text of its own.
        question, impediment = getattr(marker, "question", None), getattr(marker, "impediment", None)
        item["parts"] += _part(QUESTION_LABEL, question) + _part(IMPEDIMENT_LABEL, impediment)
        if question is None:
            item["parts"] += _part(REASON_LABEL, marker.reason)
        item["options"] = [
            {"id": option.id, "text": option.text, "tags": [f"{name}: {value}" for name, value in option.tags],
             "recommended": option.recommended, "command": None} for option in getattr(marker, "options", ())]
        item["more"] += _part(EVIDENCE_LABEL, getattr(marker, "evidence", None))
        if question is None or OPTIONS_IN_DOUBT.intersection(marker.problems):
            item["more"] += _part(TEXT_LABEL, marker.body or None)

    def tell_stuck(self, item, marker):
        if marker.step is not None:
            item["parts"] += _part(STEP_LABEL, f"{marker.step} {marker.step_name}")
        item["parts"] += _part(REASON_LABEL, marker.reason)
        if isinstance(marker, KindMarker):
            item["parts"] += _part(TEXT_LABEL, marker.body or None)

    def merge_words(self, need) -> str:
        number = ship_number(self.record((need.site, need.issue)).log)
        pull_request = ITS_PULL if number is None else PULL.format(number=number)
        return MERGE_WHY.get(need.rule, MERGE_OTHER).format(pull=pull_request, rule=need.rule)

    # Its commands. Each raises _Refused when there must be none.

    def usable(self, key, past=False):
        """An issue whose checklist cannot be used, or is not known, gets no command."""
        why = self.unusable(key) or (None if past else self.issues[key].state.not_known)
        if why is not None:
            raise _Refused(CHECKLIST_UNUSABLE.format(why=why))

    def add_commands(self, item, need, key, marker) -> list:
        """Give each option its command, and return the item's steps."""
        (site, issue), steps = key, []
        if need.kind == QUESTION:
            number = getattr(marker, "number", None)
            finish = _built(command("finish", project=site, issue=issue, number=number))
            if item["kind"] == UNFINISHED:
                if QUESTION_ANSWER_DAMAGED in marker.problems:
                    raise _Refused(ANSWER_NOT_READ)
                steps = [_step(ANY_SESSION, finish)]
            else:
                for option in item["options"]:
                    option["command"] = _built(command("answer", project=site, issue=issue, number=number,
                                                       option=option["id"]))
                if OPTIONS_IN_DOUBT.intersection(marker.problems):
                    raise _Refused(OPTIONS_NOT_READ)
            self.usable(key, need.past)
        elif need.kind == MERGE_AGAIN:
            steps = [_step(ANY_SESSION, _built(command("mergemr", project=site, issue=issue)))]
            self.usable(key)
        elif need.kind == PHASE_BREAK:
            _built(command("resume", project=site, issue=issue))  # the sentence below names the issue
            clear, go_on = _built(command("clear")), _built(command("next", project=site))
            if self.may_be_on_another(need.machine, key):
                steps = [_step(CHECK_SAY.format(issue=issue), _built(command("where", project=site))),
                         _step(THEN, clear), _step(THEN, go_on)]
            else:
                steps = [_step(IN_SESSION, clear), _step(THEN, go_on)]
            self.usable(key)
            own = self.sessions_of(need)[0]
            taken = next((one for one in self.sessions if one is not own and not one.past
                          and one.session.state in BUSY and (one.session.site, one.session.issue) == key), None)
            if taken is not None:
                raise _Refused(TAKEN_UP.format(machine=taken.machine))
        return steps

    # A lane's next issue, and a machine.

    def of_next(self, lane) -> dict:
        nxt, key = lane.next, (lane.next.site, lane.next.issue)
        item = self.item(NEXT, key, machine=lane.machine, since=lane_time(lane.since))
        item["why"].append(NEXT_WHY[nxt.status].format(lane=lane.name, issue=nxt.issue))
        if nxt.dependencies_not_read:
            item["why"].append(NEXT_UNSURE.format(machines=", ".join(nxt.dependencies_not_read)))
        if self.others(lane.machine, nxt.site):
            item["why"].append(ANOTHER_SESSION.format(machine=lane.machine))
        try:
            steps = [_step(OPEN_SAY.format(machine=lane.machine),
                           _built(command("open", project=nxt.site, issue=nxt.issue)))]
            say = IN_SESSION
            if nxt.status != IN_PROGRESS:
                made = (pull(nxt.site, nxt.issue) if nxt.status == NEW else
                        command("resume", project=nxt.site, issue=nxt.issue))
                steps.append(_step(say, _built(made)))
                say = THEN
            steps.append(_step(say, _built(command("next", project=nxt.site))))
            self.usable(key)
            item["steps"] = steps
        except _Refused as why:
            item["no_command"] = str(why)
        return item

    def stranded(self, name) -> list:
        """The keys of the issues that are stranded on a machine that is down: every lane's, then those in no lane."""
        keys = []
        for planned, lane in zip(self.inputs.plan.lanes, self.inputs.board.lanes, strict=True):
            if name in {one.machine for one in lane.runs_on}:
                keys += [(state.site, state.issue) for state in lane.issues
                         if is_stranded(state, lane.sessions, planned.machine, name)]
        for loose in self.inputs.board.loose:
            if is_stranded(loose.issue, loose.sessions, None, name):
                keys.append((loose.issue.site, loose.issue.issue))
        return list(dict.fromkeys(keys))

    def of_machine(self, name) -> tuple | None:
        """(the item of a machine that is down or away, when it was last heard from, the issues it is about), or None
        when it needs nobody."""
        health, keys = self.health(name), []
        if health == DOWN:
            why, label, keys = DOWN_WHY, STRANDED_LABEL, self.stranded(name)
        elif health == AWAY:
            working = [one.session for one in self.sessions if one.machine == name and one.session.state in WORKING_WHY]
            if not working:
                return None
            why, label = AWAY_WHY, AT_WORK_LABEL
            keys = list(dict.fromkeys((one.site, one.issue) for one in working if one.issue is not None))
        else:
            return None
        snapshot = self.snapshot(name)
        since = None if snapshot is None else snapshot.taken_at
        return _item(item_anchor(public(name, self.roots)), health, name, machine=name, since=lane_time(since),
                     why=[why, *filter(None, [self.silent_lanes(name)])],
                     parts=_part(label, ", ".join(map(_named, keys)) or None)), since, keys

    # All of them.

    def needs(self) -> dict:
        """{key: the needs that make its item}. What only an old snapshot says makes one for a STUCK file alone, and
        a wait at the merge step makes none when a later one cannot be read: issue_lines names it."""
        found = {}
        for one in [*self.inputs.board.lanes, *self.inputs.board.loose]:
            for need in one.needs:
                if need.kind in (MERGE, MERGE_AGAIN) and merge_wait_unread(self.record((need.site, need.issue)).log):
                    continue
                if not need.past or need.kind in (QUESTION, STUCK):
                    needs = found.setdefault((need.site, need.issue), [])
                    if need not in needs:
                        needs.append(need)
        return {key: sorted(needs, key=lambda need: NEEDS.index(need.kind)) for key, needs in found.items()}

    def grouped(self) -> dict:
        """{group: its items, in order}."""
        ranked = []  # (the order within a group, the item)
        for key, needs in self.needs().items():
            ranked.append((self.rank(key in self.holding_up, _since(needs), self.issues[key].place),
                           self.of_needs(needs)))
        for n, name in enumerate(self.inputs.machines):
            made = self.of_machine(name)
            if made is not None:
                item, since, keys = made
                ranked.append((self.rank(not self.holding_up.isdisjoint(keys), since,
                                         (len(self.inputs.board.lanes) + 1, n)), item))
        ranked.sort(key=lambda pair: pair[0])
        groups = {group: [item for _, item in ranked if GROUP[item["kind"]] == group] for group in (DECIDE, QUICK)}
        there, groups[START] = {item["anchor"] for _, item in ranked}, []
        for lane in self.inputs.board.lanes:
            if lane.state == IDLE:
                item = self.of_next(lane)
                if item["anchor"] not in there:
                    there.add(item["anchor"])
                    groups[START].append(item)
        return groups

    # What runs, and what is not known.

    def running(self, listed) -> list:
        """One entry for each issue that a session is at work on and that has no item, and for each such session with no
        known issue. `listed` holds the anchors of the items."""
        found = {}
        for n, one in enumerate(self.sessions):
            session, key = one.session, (one.session.site, one.session.issue)
            if one.past or session.state not in WORKING_WHY:
                continue
            if session.issue is None:
                text = RUNNING_NO_ISSUE if session.site is None else RUNNING_OF
                found[n] = {"text": text.format(site=session.site, machine=one.machine), "href": None}
            elif anchor(self.roots, *key) not in listed:
                href = self.href(key) if key in self.issues else None
                text = RUNNING_TEXT.format(issue=_named(key), machine=one.machine)
                found.setdefault(key, {"text": text, "href": href})
        return list(found.values())

    def doubtful(self, name) -> bool:
        """Whether the machine's snapshot is not current and whole."""
        result = self.inputs.machines[name]
        return result.status != READ or bool(result.snapshot.not_read)

    def silent_lanes(self, name) -> str | None:
        """The lanes that nothing is known of because this machine is silent."""
        names = [lane.name for lane in self.inputs.board.lanes if lane.state == UNKNOWN
                 and any(one.machine == name and one.silent is not None for one in lane.runs_on)]
        return (SILENT_LANE if len(names) == 1 else SILENT_LANES).format(lanes=", ".join(names)) if names else None

    def machine_line(self, name) -> str:
        result = self.inputs.machines[name]
        if self.health(name) == AWAY:
            why = OUT_OF_REACH
        elif result.status != READ:
            why = result.reason
        else:
            why = "; ".join(
                NOT_READ_PART.format(part=part.part, reason=part.reason) if part.site is None else
                NOT_READ_OF.format(part=part.part, reason=part.reason,
                                   of=_named(filter(None, (part.site, part.issue))))
                for part in result.snapshot.not_read)
        lanes = self.silent_lanes(name)
        return MACHINE_LINE.format(machine=name, why=why if lanes is None else f"{why}, so {lanes}")

    def unconfirmed(self, listed) -> list:
        """What could not be confirmed, one line each. `listed` holds the anchors of the items."""
        board, lines = self.inputs.board, []
        for name in self.inputs.machines:
            if self.doubtful(name) and item_anchor(public(name, self.roots)) not in listed:
                lines.append(self.machine_line(name))
        for one in self.sessions:
            if not one.past:
                lines += self.session_line(one)
        for key, issue in self.issues.items():
            lines += self.issue_lines(key, issue.state)
        for lane in board.lanes:
            # A machine's silence is told above, and so are a session and an issue that are not known.
            told = (any(one.silent is not None and one.machine in self.inputs.machines for one in lane.runs_on)
                    or any(one.session.state == "unknown" and not one.past for one in lane.sessions)
                    or any(issue.not_known is not None for issue in lane.issues))
            if lane.state == UNKNOWN and not told:
                lines.append(MACHINE_LINE.format(machine=lane.name, why=lane.reason))
        for problem in self.inputs.plan.problems:
            if problem.kind not in HARMLESS_PROBLEMS:
                form = PLAN_LINE_WHOLE if problem.where is None else PLAN_LINE
                lines.append(form.format(where=problem.where, message=problem.message))
        for key, record in self.inputs.records.items():
            issue = self.issues.get(key)
            finished = issue is not None and issue.state.status == FINISHED
            # An older planning copy lags until the next push, and a finished issue's older copies need nobody.
            lines += [UNUSED_STUCK.format(issue=_named(key), machine=copy.source.machine or "no machine")
                      for copy in record.unused if copy.stuck not in (None, record.stuck)
                      and (copy in record.conflict or copy.source.machine is not None and not finished)]
        return list(dict.fromkeys(lines))

    @staticmethod
    def session_line(one) -> list:
        session = one.session
        shown = session.name or session.id or "with no name"
        if session.state == "unknown":
            if session.issue is not None:
                return [SESSION_WHY.format(session=shown, issue=_named((session.site, session.issue)))]
            return [SESSION_ON.format(session=shown, machine=one.machine)]
        if session.issue is not None:
            return []
        if session.state == "needs_operator":
            return [ASKS_NO_ISSUE.format(session=shown, machine=one.machine)]
        if session.state == "idle" and session.stopped_before is not None:
            return [BREAK_NO_ISSUE.format(session=shown, machine=one.machine)]
        return []

    def issue_lines(self, key, state) -> list:
        record, shown = self.record(key), _named(key)
        if state.status == FINISHED or record is not None and record.source is not None and record.source.past:
            return []  # the machine of an old snapshot is named
        lines = [] if state.not_known is None else [RECORDS_WHY.format(issue=shown, why=state.not_known)]
        why = self.unusable(key)
        if why is not None:
            lines.append(CHECKLIST_LINE.format(issue=shown, why=why))
        checklist = record and record.checklist
        step = checklist and checklist.next_step
        held = state.stuck is not None and stuck_need(state.stuck) == QUESTION
        if step and (step.name, step.glyph) == (MERGE_STEP, WAITING_GLYPH) and not held:
            # lane_states has a need for a rule it knows, and for any other one only with a time.
            rule, at = last_merge_wait(record.log)
            if rule is None or merge_wait_unread(record.log):
                lines.append(MERGE_WAITS.format(issue=shown, what="what"))
            elif rule not in PERSON_RULES and record.source.aware(at) is None:
                lines.append(MERGE_WAITS.format(issue=shown, what="how long"))
        return lines

    def oldest(self):
        """(when the oldest current snapshot was taken, its machine)."""
        return min((result.snapshot.taken_at, name) for name, result in self.inputs.machines.items())

    @staticmethod
    def rank(holds_up, since, place):
        return not holds_up, since is None, 0 if since is None else since.timestamp(), place


def _step(say, text) -> dict:
    return {"say": say, "command": text}


def _counted(n, one, some) -> str:
    return one if n == 1 else some.format(n=n)


def _state(need, start, fires, reason) -> tuple[str, str]:
    """(state, text) of the list: for the number of things that need the operator and of lanes that can start, whether
    the page shows a fire, and the first thing that could not be confirmed."""
    if need:
        text = _counted(need, ONE_NEEDS, SOME_NEED)
        return (NEEDS_YOU, text) if reason is None else (NEEDS_UNCONFIRMED, NOT_COMPLETE.format(text=text))
    if reason is not None:
        return CANNOT_CONFIRM, CANNOT_TEXT.format(reason=reason)
    lanes = _counted(start, ONE_CAN_START, SOME_CAN_START)
    if fires:
        return FIRES_ONLY, FIRES_START_TEXT.format(lanes=lanes) if start else FIRES_TEXT
    return (CAN_START, START_TEXT.format(lanes=lanes)) if start else (NOTHING, NOTHING_TEXT)


def _pair(state, text) -> dict:
    return {"state": state, "text": text}


def do_value(inputs, *, roots, pages, fires, reasons, limit, sample) -> dict:
    """The value. `inputs` is None when the lanes could not be worked out. `roots` are the run's; `pages` holds the
    sites that have a page; `fires` is whether the page shows a fire and `reasons` what else stops it from confirming
    its fires; `limit` is the age in seconds past which a snapshot is old; `sample` says whether this is the sample."""
    value = {"reference": None, DECIDE: [], QUICK: [], START: [], "running": [], "unconfirmed": [], "checked": None,
             "at_build": None, "oldest": None, "limit": limit, "late_text": None}
    if inputs is None:
        return {**value, **_pair(CANNOT_CONFIRM, CANNOT_TEXT.format(reason=NOT_WORKED_OUT))}
    made = _Items(inputs, roots, pages)
    groups = made.grouped()
    waiting = [*groups[DECIDE], *groups[QUICK]]
    listed = {item["anchor"] for item in waiting}
    unconfirmed = made.unconfirmed(listed)
    doubts = [*unconfirmed, *(name for name in inputs.machines if made.doubtful(name)), *reasons]
    state, text = _state(len(waiting), len(groups[START]), fires, doubts[0] if doubts else None)
    value.update(reference=lane_time(inputs.reference), **groups, running=made.running(listed), unconfirmed=unconfirmed)
    if not fires and not reasons and any(item["kind"] in (QUESTION, UNFINISHED, STUCK) for item in waiting):
        text_then = AT_BUILD_TEXT.format(text=_counted(len(waiting), ONE_NEEDS, SOME_NEED))
        value["at_build"] = _pair(NONE_AT_BUILD, text_then)
    if not sample and (state == NEEDS_YOU or state in COMFORTING):
        at, machine = made.oldest()
        value.update(oldest=lane_time(at), late_text=LATE_TEXT.format(machine=machine))
        if state in COMFORTING:
            value["checked"] = _pair(state, text)
            state, text = UNCHECKED, UNCHECKED_TEXT
    return public({**value, **_pair(state, text)}, roots)
