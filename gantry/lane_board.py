"""The lane board's data as one plain value (#320).

    read_lanes(result, config, sites, now) -> LaneInputs | None
    lane_value(inputs, roots=..., stamp=..., sample=..., limit=..., pages=...) -> dict

read_lanes does all the reading, once per build. lane_value turns that into dicts, lists, texts, numbers, true,
false and null: it opens no file, reads no clock and changes nothing it is given. docs/lane-board.md, "The page's
value", states the shape. The page (#288) is drawn from the value alone. No command calls either yet.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

from gantry.devagent_records import LISTED, NOT_READ, PRESENT, QUESTION, read_issue_texts, stuck_kind
from gantry.fires import fire_reference
from gantry.lane_plan import LEAVES_UNKNOWN, LanePlan, read_lane_plan
from gantry.lane_states import FINISHED, NEW, STUCK, LaneBoard, decide_lanes, shown_issue
from gantry.links import leaf_href
from gantry.live_records import PlanningRecords, prefer_records
from gantry.live_snapshot import BY_SERVER, READ, IssueRecord, NotRead, read_machines
from gantry.milestone import site_leaves
from gantry.phases import WHY_NOT_READ, WHY_SKIPPED, checklist_row, unknown_row
from gantry.stamp import public_text

# How a machine's snapshot stands: recent and whole, recent with parts that were not read, too old, only the last
# one read is left, none was ever read, or only the server reads it.
KINDS = CURRENT, IN_PART, OLD, LAST_READ, NEVER, SERVER_ONLY = (
    "current", "in_part", "old", "last_read", "never", "by_server")
# Why an issue has no link: its site has no such leaf, was not built, or has no page.
NO_LINKS = NO_LEAF, NOT_BUILT, NOT_WRITTEN = "no_leaf", "not_built", "not_written"
# Copies of an issue's files that have parted; a STUCK that only the planning copy still has; one in an unused copy.
NOTICES = CONFLICT, LEFT_OVER, UNUSED_STUCK = "conflict", "left_over", "unused_stuck"


@dataclass(frozen=True)
class LaneInputs:
    """What the value is made from."""

    plan: LanePlan
    machines: dict  # {machine: MachineSnapshot}, in config order
    last_read: dict  # {machine: Snapshot}: the last one read; a build has none
    records: dict  # {(site, issue): LiveRecords}
    reference: datetime  # aware: the time ages are measured from
    board: LaneBoard


# --- the reading ------------------------------------------------------------------------------


def planning_records(roots, sites, site_records, keys, taken_at) -> PlanningRecords:
    """The planning repository's copy of each (site, issue) of `keys`, as text.

    A second read is made only for a folder that the build's own records (`site_records`) hold, so an id that is
    no folder's name is never used as a path. An issue whose files could not be read is named, never left out."""
    problems = {site.name: site.problem for site in sites}
    planning_dirs = {site.name: site.planning_dir for site in sites}
    issues, not_read = [], []
    for site, issue in sorted(keys):
        records, why = site_records.get(site), None
        if records is None:
            why = WHY_NOT_READ.format(reason=problems[site])
        elif records.status == NOT_READ:
            why = WHY_NOT_READ.format(reason=records.reason)
        elif issue in records.skipped:
            why = WHY_SKIPPED.format(reason=records.skipped[issue])
        elif issue in records.issues:
            texts = read_issue_texts(roots, planning_dirs[site], issue, site=site)
            if texts is not None:
                issues.append(IssueRecord(site, issue, texts.checklist, texts.stuck))
                not_read.extend(NotRead(part, reason, site, issue) for part, reason in texts.not_read.items())
        if why is not None:
            not_read.extend(NotRead(part, why, site, issue) for part in ("checklist", "stuck"))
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
    machines = read_machines(config, result.roots, names, reference)
    keys = _keys(plan, machines, result.records, frozenset(names))
    planning = planning_records(result.roots, sites, result.records, keys, reference)
    records = prefer_records(planning, machines, last_read={}, sites=names)
    data = {name: None if leaves.get(name) is None else result.inputs[name].data for name in names}
    board = decide_lanes(plan, records, machines, reference, last_read={}, sites=data)
    return LaneInputs(plan, machines, {}, records, reference, board)


# --- the value --------------------------------------------------------------------------------


def _time(at) -> str | None:
    """An aware time in UTC; None for one that has no form there, such as the first hour of year 1 east of it."""
    if at is None:
        return None
    try:
        # Not strftime: its %Y does not pad an early year on every Python.
        return at.astimezone(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") + "Z"
    except OverflowError:
        return None


def _ref(one) -> dict | None:
    return None if one is None else {"site": one.site, "issue": one.issue}


def _machine(name, result, last) -> dict:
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
    no_link, leaf, stuck = _no_link(planned, pages), planned.leaf, None
    if state.stuck is not None:
        stuck = QUESTION if stuck_kind(state.stuck) == QUESTION else STUCK
    return {
        "site": state.site,
        "issue": state.issue,
        "shown": shown_issue(lane, state.site, state.issue),
        "title": leaf and leaf.title,
        "href": leaf_href(state.site, leaf.key, from_top=True) if no_link is None else None,
        "no_link": no_link,
        "note": planned.note,
        # `new` says only that nothing says otherwise, which unread records do not support.
        "status": None if state.status == NEW and state.not_known is not None else state.status,
        "held_back": state.held_back,
        "stuck": stuck,
        "not_known": state.not_known,
        "past": record is not None and record.source is not None and record.source.past,
        "phases": _phases(record and record.checklist, state.not_known),
        "waits_for": [{"text": wait.text, "at": places.get((wait.site, wait.issue))} for wait in state.waits_for],
    }


def _drawn(planned, decided) -> list:
    """The lane's open issues as (LaneIssue, IssueState), the held-back ones last."""
    left = [pair for pair in zip(planned.issues, decided.issues, strict=True) if pair[1].status != FINISHED]
    return sorted(left, key=lambda pair: pair[1].held_back)


def _lane(planned, decided, drawn, records, places, pages) -> dict:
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
        "issues": [_issue(planned, issue, state, records.get((state.site, state.issue)), places, pages)
                   for issue, state in drawn],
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


def _public(item, roots):
    """The finished value with no root's path in its text, and none that UTF-8 cannot write."""
    if isinstance(item, str):
        return public_text(item, roots).encode("utf-8", "backslashreplace").decode("utf-8")
    if isinstance(item, list):
        return [_public(one, roots) for one in item]
    if isinstance(item, dict):
        # An address is ASCII by its making, and a root such as /harbor is a part of sites/harbor.html.
        return {key: one if key == "href" else _public(one, roots) for key, one in item.items()}
    return item


def lane_value(inputs, *, roots, stamp, sample, limit, pages) -> dict:
    """The value. `roots` are the run's; `stamp` is the pages' stamp text; `sample` says whether this is the sample;
    `limit` is the age in seconds past which a snapshot is old; `pages` holds the sites that have a page."""
    lanes = [(planned, decided, _drawn(planned, decided))
             for planned, decided in zip(inputs.plan.lanes, inputs.board.lanes, strict=True)]
    places = {(state.site, state.issue): [n, place]
              for n, (_, _, drawn) in enumerate(lanes) for place, (_, state) in enumerate(drawn)}
    return _public({
        "stamp": stamp,
        "sample": sample,
        "reference": _time(inputs.reference),
        "limit": limit,
        "machines": [_machine(name, result, inputs.last_read.get(name)) for name, result in inputs.machines.items()],
        "lanes": [_lane(*lane, inputs.records, places, pages) for lane in lanes],
        "sessions": [_session(one) for one in inputs.board.sessions],
        "problems": [{"where": problem.where, "message": problem.message} for problem in inputs.plan.problems],
        "notices": list(_notices(inputs.records)),
    }, roots)
