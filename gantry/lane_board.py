"""The lane board's data as one plain value (#320).

    read_lanes(result, config, sites, now) -> LaneInputs | None
    lane_value(inputs, roots=..., stamp=..., sample=..., limit=..., pages=...) -> dict

read_lanes does all the reading, once per build. lane_value turns that into dicts, lists, texts, numbers, true,
false and null: it opens no file, reads no clock and changes nothing it is given. docs/lane-board.md, "The page's
value", states the shape. The page (gantry/views/lanes.py) is drawn from the value alone. gantry/build.py calls both.
"""

from dataclasses import dataclass
from datetime import datetime

from gantry.devagent_records import LISTED, PRESENT, read_issue_texts
from gantry.fires import fire_reference
from gantry.lane_plan import LEAVES_UNKNOWN, NO_LEAF, LanePlan, read_lane_plan
from gantry.lane_states import FINISHED, NEW, PARKED, WORKING_WHY, LaneBoard, decide_lanes, shown_issue, stuck_need
from gantry.links import leaf_href
from gantry.live_records import PlanningRecords, prefer_records
from gantry.live_snapshot import (BY_SERVER, NO_ANSWER, READ, RECORD_PARTS, IssueRecord, NotRead, read_machines,
                                  time_text)
from gantry.machine_health import AWAY, DOWN, LOAD, OVER, STRAINED, UNKNOWN, UP, read_health
from gantry.milestone import site_leaves
from gantry.phases import WHY_NOT_READ, checklist_row, unknown_row, why_unread
from gantry.stamp import label_paths, path_labels

# How a machine's snapshot stands: recent and whole, recent with parts that were not read, too old, only the last
# one read is left, none was ever read, or only the server reads it.
KINDS = CURRENT, IN_PART, OLD, LAST_READ, NEVER, SERVER_ONLY = (
    "current", "in_part", "old", "last_read", "never", "by_server")
# Why an issue has no link: its site has no such leaf, was not built, or has no page.
NOT_BUILT, NOT_WRITTEN = "not_built", "not_written"
NO_LINKS = NO_LEAF, NOT_BUILT, NOT_WRITTEN
# Copies of an issue's files that have parted; a STUCK that only the planning copy still has; one in an unused copy.
NOTICES = CONFLICT, LEFT_OVER, UNUSED_STUCK = "conflict", "left_over", "unused_stuck"
# Which machine gives a lane its health, when it runs on several: the first of these.
WORST = (DOWN, AWAY, STRAINED, UP, UNKNOWN)


@dataclass(frozen=True)
class LaneInputs:
    """What the value is made from."""

    plan: LanePlan
    machines: dict  # {machine: MachineSnapshot}, in config order
    last_read: dict  # {machine: Snapshot}: the last one read; a build has none
    records: dict  # {(site, issue): LiveRecords}
    reference: datetime  # aware: the time ages are measured from
    board: LaneBoard
    health: dict | None  # {machine: MachineHealth}; None: health is not configured
    links: dict  # {machine: LinkSettings}, those that have one
    answered_within: int | None  # [prometheus] answered_within_seconds
    heard_since: datetime | None  # aware: when the server began to listen to machines; a build has none


# --- the reading ------------------------------------------------------------------------------


def planning_records(roots, sites, site_records, keys, taken_at) -> PlanningRecords:
    """The planning repository's copy of each (site, issue) of `keys`, as text.

    A second read is made only for a folder that the build's own records (`site_records`) hold, so an id that is
    no folder's name is never used as a path. An issue whose files could not be read is named, never left out."""
    entries, issues, not_read = {site.name: site for site in sites}, [], []
    for site, issue in sorted(keys):
        records, unread = site_records.get(site), {}
        if records is None:  # the site has no planning directory
            why = WHY_NOT_READ.format(reason=entries[site].problem)
        else:
            why = why_unread(records, issue)
        if why is not None:
            unread = dict.fromkeys(RECORD_PARTS, why)
        elif issue in records.issues:
            texts = read_issue_texts(roots, entries[site].planning_dir, issue, site=site)
            if texts is not None:
                issues.append(IssueRecord(site, issue, texts.checklist, texts.stuck))
                unread = texts.not_read
        not_read.extend(NotRead(part, reason, site, issue) for part, reason in unread.items())
    return PlanningRecords(taken_at, tuple(issues), tuple(not_read))


def _keys(plan, machines, site_records, names) -> set:
    """The issues whose planning copy is read again: those in a lane, those that a snapshot names, and those with
    a STUCK file. A snapshot may name a project that is not here, or a part of a whole project."""
    keys = {(planned.site, planned.issue) for lane in plan.lanes for planned in lane.issues}
    for result in machines.values():
        if result.snapshot is not None:
            named = (*result.snapshot.issues, *result.snapshot.not_read, *result.snapshot.sessions)
            keys.update((one.site, one.issue) for one in named)
    for site, records in site_records.items():
        # Not one that could not be read: it has nothing to show for an issue that no lane or snapshot names.
        keys.update((site, issue) for issue, record in records.issues.items()
                    if record.stuck.status in (PRESENT, LISTED))
    return {(site, issue) for site, issue in keys if site in names and issue is not None}


def read_lanes(result, config, sites, now) -> LaneInputs | None:
    """Everything the lane board needs, or None when the config names no lane plan. `result` is a build's, and
    `sites` its sites."""
    if config.lane_plan is None:
        return None
    leaves = site_leaves(result)
    plan = read_lane_plan(config, result.roots, leaves)
    reference = fire_reference(config, now)
    names = [site.name for site in sites]
    machines = read_machines(config, result.roots, names, reference, answers=None)  # a build asks nobody
    keys = _keys(plan, machines, result.records, frozenset(names))
    planning = planning_records(result.roots, sites, result.records, keys, reference)
    records = prefer_records(planning, machines, last_read={}, sites=names)
    data = {name: None if leaves.get(name) is None else result.inputs[name].data for name in names}
    board = decide_lanes(plan, records, machines, reference, last_read={}, sites=data)
    health = answered_within = None
    if config.prometheus is not None:
        health = read_health(config, result.roots, reference, answers=None, snapshots=machines)
        answered_within = config.prometheus.answered_within_seconds
    links = {name: machine.link for name, machine in config.machines.items() if machine.link is not None}
    return LaneInputs(plan, machines, {}, records, reference, board, health=health, links=links,
                      answered_within=answered_within, heard_since=None)


# --- the value --------------------------------------------------------------------------------


def _time(at) -> str | None:
    """An aware time in UTC; None for one that has no form there, such as the first hour of year 1 east of it."""
    try:
        return None if at is None else time_text(at)
    except OverflowError:
        return None


def _ref(one) -> dict | None:
    return None if one is None else {"site": one.site, "issue": one.issue}


def _health(one) -> dict:
    """A machine's health. The reasons that only say that a figure is over its limit are left to `over`."""
    told = {OVER.format(figure=figure.kind) for figure in one.figures}
    return {
        "health": one.health,
        "over": [{"kind": figure.kind, "where": figure.where, "value": figure.value, "limit": figure.limit,
                  "unit": "" if figure.kind == LOAD else "%"}
                 for figure in one.figures if figure.over and one.health == STRAINED],
        "why": [reason for reason in one.reasons if reason not in told],
    }


def _machine(name, result, last, health, link) -> dict:
    snapshot = result.snapshot or last
    if result.status == READ:
        kind = IN_PART if snapshot.not_read else CURRENT
    elif snapshot is not None:
        kind = LAST_READ if result.snapshot is None else OLD
    else:
        kind = SERVER_ONLY if result.reason == BY_SERVER else NEVER
    parts = () if snapshot is None else snapshot.not_read
    return {
        "name": name,
        "kind": kind,
        "taken_at": snapshot and _time(snapshot.taken_at),
        "reason": result.reason,
        "not_read": [{"part": part.part, "reason": part.reason, "site": part.site, "issue": part.issue}
                     for part in parts],
        "health": health and _health(health),
        "link": link and {"label": link.label, "href": link.address},
    }


def _session(one, lane=None) -> dict:
    """A session; with no lane, its issue is shown with its site."""
    session, shown = one.session, None
    if session.issue is not None:
        shown = f"{session.site}:{session.issue}" if lane is None else shown_issue(lane, session.site, session.issue)
    return {
        "machine": one.machine,
        "seen_at": _time(one.seen_at),
        "past": one.past,
        "state": session.state,
        "name": session.name,
        "waiting_for": session.waiting_for,
        "site": session.site,
        "issue": session.issue,
        "since": _time(session.since),
        "shown": shown,
    }


def _phases(checklist, not_known) -> dict | None:
    if checklist is None and not_known is None:
        return None
    row = unknown_row(not_known) if checklist is None else checklist_row(checklist)
    return {"looks": list(row.looks), "why": row.why}


def _no_link(planned, pages) -> str | None:
    if planned.unmatched == LEAVES_UNKNOWN:
        return NOT_BUILT
    if planned.leaf is None:
        return NO_LEAF
    return None if planned.site in pages else NOT_WRITTEN


def _issue(lane, planned, state, record, places, pages) -> dict:
    no_link, leaf = _no_link(planned, pages), planned.leaf
    checklist = record and record.checklist
    # `new` says only that nothing says otherwise. Records that were not read, or have problems, do not support it.
    unsure = state.not_known is not None or checklist is not None and bool(checklist.problems)
    return {
        "site": state.site,
        "issue": state.issue,
        "shown": shown_issue(lane, state.site, state.issue),
        "title": leaf and leaf.title,
        "href": leaf_href(state.site, leaf.key, from_top=True) if no_link is None else None,
        "no_link": no_link,
        "note": planned.note,
        "status": None if state.status == NEW and unsure else state.status,
        "held_back": state.held_back,
        "stuck": None if state.stuck is None else stuck_need(state.stuck),
        "not_known": state.not_known,
        "past": record is not None and record.source is not None and record.source.past,
        "phases": _phases(checklist, state.not_known),
        "waits_for": [{"text": wait.text, "at": places.get((wait.site, wait.issue))} for wait in state.waits_for],
    }


def _drawn(planned, decided) -> list:
    """The lane's open issues as (LaneIssue, IssueState), the held-back ones last."""
    left = [pair for pair in zip(planned.issues, decided.issues, strict=True) if pair[1].status != FINISHED]
    return sorted(left, key=lambda pair: pair[1].held_back)


def _stranded(planned, decided, drawn, name) -> list:
    """The lane's issues that are stranded on this machine, which is down."""
    held = {}
    for one in decided.sessions:
        held.setdefault((one.session.site, one.session.issue), set()).add(one.machine)
    # One that no session holds is the own machine's. The planning copy may still call a started issue new.
    return [shown_issue(planned, state.site, state.issue) for _, state in drawn
            if not state.held_back and state.status != PARKED
            and name in held.get((state.site, state.issue), {planned.machine})]


def _lane_health(planned, decided, drawn, inputs) -> dict | None:
    """The health of the machine that the lane runs on; of several, of the one with the worst news."""
    if inputs.health is None:
        return None
    working = {one.machine for one in decided.sessions if one.session.state in WORKING_WHY}

    def health(name):
        return inputs.health[name].health if name in inputs.health else UNKNOWN

    # Each machine that is down has its own list: an outage takes several down together.
    stranded = {one.machine: _stranded(planned, decided, drawn, one.machine)
                for one in decided.runs_on if health(one.machine) == DOWN}

    def rank(one):
        kind = health(one.machine)
        return (WORST.index(kind), kind == DOWN and not stranded[one.machine],
                kind in (DOWN, AWAY) and one.machine not in working)

    ranked = sorted(decided.runs_on, key=rank)  # of two alike, the first
    chosen = ranked[0]
    if health(chosen.machine) == DOWN and not stranded[chosen.machine]:
        # It lost nothing, so a machine where a session was working says more, if its own health is known.
        chosen = next((one for one in ranked if one.machine in working and health(one.machine) != UNKNOWN), chosen)
    name, result = chosen.machine, inputs.machines.get(chosen.machine)
    return {
        "machine": name,
        "health": health(name),
        "silent": chosen.silent,
        "no_answer": chosen.silent is not None and result is not None and result.reason == NO_ANSWER,
        "was_working": name in working,
        "stranded": [{"machine": one.machine, "issues": stranded[one.machine]} for one in ranked
                     if stranded.get(one.machine)],
    }


def _lane(planned, decided, drawn, inputs, places, pages) -> dict:
    return {
        "name": decided.name,
        "machine": decided.machine,
        "state": decided.state,
        "reason": decided.reason,
        "since": _time(decided.since),
        "on": _ref(decided.on),
        "next": _ref(decided.next),
        "next_unsure": [] if decided.next is None else list(decided.next.dependencies_not_read),
        "needs": sum(not need.past for need in decided.needs),
        "rests_on": list(decided.rests_on),
        "sessions": [_session(one, planned) for one in decided.sessions],
        "issues": [_issue(planned, issue, state, inputs.records.get((state.site, state.issue)), places, pages)
                   for issue, state in drawn],
        "health": _lane_health(planned, decided, drawn, inputs),
    }


def _notices(records):
    """What the operator should know of the copies of each issue's files."""
    for (site, issue), record in records.items():
        found = [] if record.left_over is None else [(LEFT_OVER, record.source, None)]
        found += [(CONFLICT, copy.source, copy.why) for copy in record.conflict]
        found += [(UNUSED_STUCK, copy.source, copy.why) for copy in record.unused
                  if copy.stuck not in (None, record.stuck)]  # an equal one is no news
        for kind, source, why in found:
            yield {"kind": kind, "site": site, "issue": issue, "machine": source.machine, "past": source.past,
                   "why": why}


def _public(item, labels):
    """The finished value with no root's path in its text, and none that UTF-8 cannot write."""
    if isinstance(item, str):
        return label_paths(item, labels).encode("utf-8", "backslashreplace").decode("utf-8")
    if isinstance(item, list):
        return [_public(one, labels) for one in item]
    if isinstance(item, dict):
        # An address is ASCII by its making, and a root such as /harbor is a part of sites/harbor.html.
        return {key: one if key == "href" else _public(one, labels) for key, one in item.items()}
    return item


def lane_value(inputs, *, roots, stamp, sample, limit, pages) -> dict:
    """The value. `roots` are the run's; `stamp` is the pages' stamp text; `sample` says whether this is the sample;
    `limit` is the age in seconds past which a snapshot is old; `pages` holds the sites that have a page."""
    lanes = [(planned, decided, _drawn(planned, decided))
             for planned, decided in zip(inputs.plan.lanes, inputs.board.lanes, strict=True)]
    places = {(state.site, state.issue): [n, place]
              for n, (_, _, drawn) in enumerate(lanes) for place, (_, state) in enumerate(drawn)}
    health = inputs.health
    return _public({
        "stamp": stamp,
        "sample": sample,
        "reference": _time(inputs.reference),
        "limit": limit,
        "machines": [_machine(name, result, inputs.last_read.get(name), None if health is None else health[name],
                              None if health is None else inputs.links.get(name))
                     for name, result in inputs.machines.items()],
        "lanes": [_lane(*lane, inputs, places, pages) for lane in lanes],
        "sessions": [_session(one) for one in inputs.board.sessions],
        "problems": [{"where": problem.where, "message": problem.message} for problem in inputs.plan.problems],
        "notices": list(_notices(inputs.records)),
        "answered_within": inputs.answered_within,
        "heard_since": _time(inputs.heard_since),
    }, path_labels(roots))
