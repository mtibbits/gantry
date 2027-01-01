"""What the operator must do now, as one plain value (#296).

    do_value(inputs, roots=..., pages=..., fires=..., reasons=..., limit=..., sample=...) -> dict

`inputs` is what the lane board is made from (gantry/lane_board.py). Whether an issue needs the operator is decided in
gantry/lane_states.py alone: every item here is one of its needs, the next issue of an idle lane, or a machine that is
down or away. The daily page (gantry/views/daily.py) is drawn from the value alone.

Every command comes from gantry/devagent_commands.py. No text of a question, a STUCK file, a session or a machine is
ever under a `command` key, so a page can show the two differently.

It is pure: it opens no file, reads no clock and changes nothing it is given. docs/daily-screen.md, "The Do list",
states the rules and the words.
"""

from typing import NamedTuple

from gantry import phases
from gantry.actuals import leaf_issues
from gantry.devagent_commands import NO_COMMAND_WHY, command, pull, ship_number
from gantry.devagent_records import (QUESTION, QUESTION_ANSWER_DAMAGED, QUESTION_NO_OPTIONS, QUESTION_OPTION_MALFORMED,
                                     QUESTION_SECTION_REPEATED, KindMarker)
from gantry.lane_board import is_stranded, lane_time, public
from gantry.lane_states import (ASKED, BUSY, FINISHED, IDLE, IN_PROGRESS, MERGE, MERGE_AGAIN, NEED_WHY, NEEDS, NEW,
                                PARKED, PHASE_BREAK, STOPPED, STUCK, WORKING_WHY, IssueState, Need)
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
WAITS_LABEL, SAID_LABEL, STRANDED_LABEL = "It waits for", "The last thing it said", "Stranded on it"
AT_WORK_LABEL = "At work when last heard from"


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


def _part(label, text) -> list:
    return [] if text is None else [{"label": label, "text": text}]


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

    def session_of(self, need):
        """The session that a need is about."""
        for one in self.sessions:
            session = one.session
            if ((session.site, session.issue, one.machine, one.past, session.since)
                    == (need.site, need.issue, need.machine, need.past, need.since)
                    and (session.state == "needs_operator" if need.kind == ASKED else
                         session.state == "idle" if need.kind == STOPPED else session.stopped_before is not None)):
                return one
        raise LookupError(f"no session for a need of the kind {need.kind}")  # lane_states made it from one

    def others(self, machine, site, own=None) -> bool:
        """Whether another session of the site is in the machine's current snapshot."""
        return any(one.machine == machine and not one.past and one.session.site == site and one is not own
                   for one in self.sessions)

    def may_be_on_another(self, machine, key) -> bool:
        """Whether another issue of the project may be in progress on the machine, by its files or by a session."""
        result, (site, issue) = self.inputs.machines.get(machine), key
        if result is None or result.status != READ or result.snapshot.not_read:
            return True
        snapshot = result.snapshot
        if any(one.site == site and one.issue != issue and (one.issue is None or one.state != "idle")
               for one in snapshot.sessions):
            return True
        others = (self.issues.get((site, one.issue)) for one in (*snapshot.issues, *snapshot.sessions)
                  if one.site == site and one.issue != issue)
        return any(other is None or other.state.status == IN_PROGRESS for other in others)

    # An issue's item.

    def item(self, kind, key, **more) -> dict:
        leaf, site = self.leaf(key), key[0]
        title = leaf.title if leaf is not None and leaf.title.strip() else key[1]
        href = leaf_href(site, leaf.key, from_top=True) if leaf is not None and site in self.pages else None
        return {"anchor": anchor(self.roots, *key), "kind": kind, "site": site, "issue": key[1], "title": title,
                "href": href, "machine": None, "why": [], "since": None, "seen": None, "parts": [], "more": [],
                "options": [], "steps": [], "no_command": None, **more}

    def of_needs(self, needs) -> dict:
        """The item of one issue's needs, in the order of NEEDS: the first gives its group and its commands."""
        first, key = needs[0], (needs[0].site, needs[0].issue)
        marker = self.issues[key].state.stuck
        kind = UNFINISHED if first.kind == QUESTION and getattr(marker, "answered", False) else first.kind
        item = self.item(kind, key, machine=first.machine, since=lane_time(first.since))
        if first.past:
            item["seen"] = lane_time(self.record(key).source.taken_at)
        for need in needs:
            self.tell(item, need)
        try:
            self.add_commands(item, first, key, marker)
        except _Refused as why:
            item["no_command"] = str(why)
            item["steps"] = []
            for option in item["options"]:
                option["command"] = None
        return item

    def tell(self, item, need):
        """Add what the page says of the need, but for its commands."""
        key = need.site, need.issue
        if need.kind in MERGE_KINDS:
            item["why"].append(self.merge_words(need) if need.kind == MERGE else
                               NEED_WHY[MERGE_AGAIN].format(issue=need.issue))
            return
        marker = self.issues[key].state.stuck
        if need.kind in (QUESTION, STUCK):
            words = UNFINISHED_WHY if getattr(marker, "answered", False) else NEED_WHY[need.kind]
            item["why"].append(words.format(issue=need.issue))
            (self.tell_question if need.kind == QUESTION else self.tell_stuck)(item, marker)
            return
        item["why"].append(NEED_WHY[need.kind].format(issue=need.issue))
        one = self.session_of(need)
        if need.kind == PHASE_BREAK:
            if self.others(need.machine, need.site, one):
                item["why"].append(ANOTHER_SESSION.format(machine=need.machine))
            return
        item["why"].append(REPLY)
        item["parts"] += _part(WAITS_LABEL, one.session.waiting_for)
        item["more"] += _part(SAID_LABEL, one.session.last_said)
        if one.session.last_said is None:
            snapshot = next((s for s in (self.snapshot(need.machine), self.inputs.last_read.get(need.machine))
                             if s is not None and one.session in s.sessions), None)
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

    def add_commands(self, item, need, key, marker):
        site, issue = key
        if need.kind == QUESTION:
            number = getattr(marker, "number", None)
            finish = _built(command("finish", project=site, issue=issue, number=number))
            if item["kind"] == UNFINISHED:
                if QUESTION_ANSWER_DAMAGED in marker.problems:
                    raise _Refused(ANSWER_NOT_READ)
                item["steps"] = [_step(ANY_SESSION, finish)]
            else:
                for option in item["options"]:
                    option["command"] = _built(command("answer", project=site, issue=issue, number=number,
                                                       option=option["id"]))
                if OPTIONS_IN_DOUBT.intersection(marker.problems):
                    raise _Refused(OPTIONS_NOT_READ)
            self.usable(key, need.past)
        elif need.kind == MERGE_AGAIN:
            item["steps"] = [_step(ANY_SESSION, _built(command("mergemr", project=site, issue=issue)))]
            self.usable(key)
        elif need.kind == PHASE_BREAK:
            _built(command("resume", project=site, issue=issue))  # the sentence below names the issue
            clear, go_on = _built(command("clear")), _built(command("next", project=site))
            if self.may_be_on_another(need.machine, key):
                item["steps"] = [_step(CHECK_SAY.format(issue=issue), _built(command("where", project=site))),
                                 _step(THEN, clear), _step(THEN, go_on)]
            else:
                item["steps"] = [_step(IN_SESSION, clear), _step(THEN, go_on)]
            self.usable(key)
            own = self.session_of(need)
            taken = next((one for one in self.sessions if one is not own and not one.past
                          and one.session.state in BUSY and (one.session.site, one.session.issue) == key), None)
            if taken is not None:
                raise _Refused(TAKEN_UP.format(machine=taken.machine))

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
                keys += [(state.site, state.issue) for state in lane.issues if is_stranded(planned, lane, state, name)]
        for loose in self.inputs.board.loose:
            if loose.issue.status not in (FINISHED, PARKED) and any(one.machine == name for one in loose.sessions):
                keys.append((loose.issue.site, loose.issue.issue))
        return list(dict.fromkeys(keys))

    def of_machine(self, name) -> tuple[dict, list] | None:
        """(the item of a machine that is down or away, the issues it is about), or None when it needs nobody."""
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
        return {"anchor": item_anchor(public(name, self.roots)), "kind": health, "site": None, "issue": None,
                "title": name, "href": None, "machine": name, "why": [why],
                "since": None if snapshot is None else lane_time(snapshot.taken_at), "seen": None,
                "parts": _part(label, ", ".join(map(_named, keys)) or None), "more": [], "options": [], "steps": [],
                "no_command": None}, keys

    # All of them.

    def needs(self) -> dict:
        """{key: the needs that make its item}. What only an old snapshot says makes one for a STUCK file alone."""
        found = {}
        for one in [*self.inputs.board.lanes, *self.inputs.board.loose]:
            for need in one.needs:
                if not need.past or need.kind in (QUESTION, STUCK):
                    needs = found.setdefault((need.site, need.issue), [])
                    if need not in needs:
                        needs.append(need)
        return {key: sorted(needs, key=lambda need: NEEDS.index(need.kind)) for key, needs in found.items()}

    def grouped(self) -> dict:
        """{group: its items, in order}."""
        ranked = []  # (the order within a group, the item)
        for key, needs in self.needs().items():
            ranked.append((self.rank(key in self.holding_up, needs[0].since, self.issues[key].place, key),
                           self.of_needs(needs)))
        for n, name in enumerate(self.inputs.machines):
            made = self.of_machine(name)
            if made is not None:
                item, keys = made
                snapshot = self.snapshot(name)
                since = None if snapshot is None else snapshot.taken_at
                ranked.append((self.rank(not self.holding_up.isdisjoint(keys), since,
                                         (len(self.inputs.board.lanes) + 1, n), ("", name)), item))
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

    @staticmethod
    def rank(holds_up, since, place, key):
        return not holds_up, since is None, 0 if since is None else since.timestamp(), place, key


MERGE_KINDS = (MERGE, MERGE_AGAIN)


def _step(say, text) -> dict:
    return {"say": say, "command": text}


def do_value(inputs, *, roots, pages, fires, reasons, limit, sample) -> dict:
    """The value. `roots` are the run's; `pages` holds the sites that have a page; `fires` is whether the page shows a
    fire and `reasons` what else stops it from confirming its fires; `limit` is the age in seconds past which a
    snapshot is old; `sample` says whether this is the sample."""
    groups = _Items(inputs, roots, pages).grouped()
    return public({"reference": lane_time(inputs.reference), **groups}, roots)
