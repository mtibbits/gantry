"""The lane board's data as one plain value (#320).

    read_lanes(result, config, sites, now) -> LaneInputs | None
    lane_value(inputs, roots=..., stamp=..., sample=..., limit=..., pages=...) -> dict

read_lanes does all the reading, once per build. lane_value turns that into dicts, lists, texts, numbers, true,
false and null: it opens no file, reads no clock and changes nothing it is given. docs/lane-board.md, "The page's
value", states the shape. The page (gantry/views/lanes.py) is drawn from the value alone. gantry/build.py calls both.

read_lanes is made of two steps, since `gantry serve` draws the page from newer snapshots (#290):

    read_planning(result, config, sites, reference, machines) -> LanePlanning
    lane_inputs(planning, config, roots, reference, machines, ...) -> LaneInputs

The first opens the repositories, and only a build calls it. The second takes everything that comes from the machines.
"""

from dataclasses import dataclass, replace
from datetime import datetime

from gantry import devagent_records as dr
from gantry.config import live_pages_on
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
from gantry.model import Leaf, Row, SiteData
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
class LanePlanning:
    """What the lane board takes from the lane plan and the repositories. Its leaves and rows are plain ones, so
    that a build decides from no more than the live data file holds (gantry/live_data.py)."""

    plan: LanePlan
    sites: dict  # {site: SiteData, or None for one that was not built}, every site in config order
    records: PlanningRecords  # `taken_at` is the build's reference time
    why: dict  # {site: why none of its issue folders could be read}, those sites only
    with_stuck: frozenset  # {(site, issue)}: a STUCK file was seen there, even one that was not opened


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
    planning: LanePlanning  # what the rest was made from; the live data file holds it


# --- plain leaves and rows --------------------------------------------------------------------


def _meta(depends_on) -> dict:
    return {} if depends_on is None else {"depends_on": depends_on}


def plain_leaf(key, *, title="", issue=None, outline="", state="", is_open=False, depends_on=None) -> Leaf:
    """A leaf with the fields that the lane board uses. Every other field has the same empty value in each."""
    return Leaf(key=key, issue=issue, outline=outline, title=title, glyph="", state=state, open=is_open, priority=None,
                deps=(), meta=_meta(depends_on), epic=None, line=0)


def plain_row(key, *, issue, outline, glyph, depends_on) -> Row:
    """A row with the fields that the lane board uses, as plain_leaf."""
    return Row(key=key, issue=issue, outline=outline, title="", glyph=glyph, state="", line=0, parent=None,
               meta=_meta(depends_on))


def plain_data(leaves, rows) -> SiteData:
    return SiteData(tuple(leaves), tuple(rows), (), (), (), False)


def plain_site(data) -> SiteData:
    """The site with plain leaves and rows."""
    return plain_data(
        (plain_leaf(leaf.key, issue=leaf.issue, outline=leaf.outline, state=leaf.state, is_open=leaf.open,
                    depends_on=leaf.meta.get("depends_on")) for leaf in data.leaves),
        (plain_row(row.key, issue=row.issue, outline=row.outline, glyph=row.glyph,
                   depends_on=row.meta.get("depends_on")) for row in data.rows))


def _plain_plan(plan) -> LanePlan:
    """The plan; its leaves keep what an issue's box shows of them."""
    def issue(one):
        return one if one.leaf is None else replace(one, leaf=plain_leaf(one.leaf.key, title=one.leaf.title))

    return replace(plan, lanes=tuple(replace(lane, issues=tuple(issue(one) for one in lane.issues))
                                     for lane in plan.lanes))


# --- the reading ------------------------------------------------------------------------------


def _unread(site, issue, unread):
    return (NotRead(part, reason, site, issue) for part, reason in unread.items())


def _planning_records(roots, sites, site_records, keys, taken_at) -> PlanningRecords:
    """The planning repository's copy of each (site, issue) of `keys`, as text. Each site was read as a whole.

    Each key must be a folder that `site_records` hold, since its id is used as a path. An issue whose files could
    not be read is named, never left out."""
    folders, issues, not_read = {site.name: site.planning_dir for site in sites}, [], []
    for site, issue in sorted(keys):
        why, unread = why_unread(site_records[site], issue), {}
        if why is not None:
            unread = dict.fromkeys(RECORD_PARTS, why)
        else:
            texts = read_issue_texts(roots, folders[site], issue, site=site)
            if texts is not None:
                issues.append(IssueRecord(site, issue, texts.checklist, texts.stuck))
                unread = texts.not_read
        not_read.extend(_unread(site, issue, unread))
    return PlanningRecords(taken_at, tuple(issues), tuple(not_read))


def _keys(plan, with_stuck, snapshots, names) -> set:
    """The issues whose planning copy counts: those in a lane, those that a snapshot names, and those with a STUCK
    file. A snapshot may name a project that is not here, or a part of a whole project."""
    keys = {(planned.site, planned.issue) for lane in plan.lanes for planned in lane.issues} | with_stuck
    for snapshot in snapshots:
        if snapshot is not None:
            keys.update((one.site, one.issue) for one in (*snapshot.issues, *snapshot.not_read, *snapshot.sessions))
    return {(site, issue) for site, issue in keys if site in names and issue is not None}


def read_planning(result, config, sites, reference, machines) -> LanePlanning:
    """The planning side of the board. `machines` is what read_machines gave: only the issue folders that count
    beside them are read again. With None every folder is, since a machine may name any issue later. An id that is
    no folder's name, as a machine may give, is never used as a path."""
    leaves = site_leaves(result)
    plan = _plain_plan(read_lane_plan(config, result.roots, leaves))
    data = {site.name: None if leaves.get(site.name) is None else plain_site(result.inputs[site.name].data)
            for site in sites}
    why, with_stuck, folders = {}, set(), set()
    for site in sites:
        records = result.records.get(site.name)
        if records is None:  # the site has no planning directory
            why[site.name] = WHY_NOT_READ.format(reason=site.problem)
        elif records.status != dr.READ:
            why[site.name] = WHY_NOT_READ.format(reason=records.reason)
        else:
            folders.update((site.name, issue) for issue in (*records.issues, *records.skipped))
            with_stuck.update((site.name, issue) for issue, record in records.issues.items()
                              if record.stuck.status in (PRESENT, LISTED))
    if machines is not None:
        folders &= _keys(plan, with_stuck, [found.snapshot for found in machines.values()], data)
    records = _planning_records(result.roots, sites, result.records, folders, reference)
    return LanePlanning(plan, data, records, why, frozenset(with_stuck))


def lane_inputs(planning, config, roots, reference, machines, *, health_answers, last_read, last_with_sessions,
                heard_since) -> LaneInputs:
    """The board for these machines. `machines` is what read_machines gave, `health_answers` what
    machine_health.ask gave, and the two `last_` ones what live_fetch.LastSnapshots keeps. A build has no answers,
    no last snapshots and no `heard_since`. The only file it opens is the one that [prometheus] may name."""
    shown = [found.snapshot or last_read.get(name) for name, found in machines.items()]
    keys = _keys(planning.plan, planning.with_stuck, shown, planning.sites)
    copies = planning.records
    # Copies of an issue that nothing names are left out: the page would tell of them, and no lane asks for them.
    not_read = [part for part in copies.not_read if (part.site, part.issue) in keys]
    for site, issue in sorted(keys):
        if site in planning.why:
            not_read.extend(_unread(site, issue, dict.fromkeys(RECORD_PARTS, planning.why[site])))
    records = prefer_records(
        replace(copies, issues=tuple(one for one in copies.issues if (one.site, one.issue) in keys),
                not_read=tuple(not_read)), machines, last_read=last_read, sites=planning.sites)
    board = decide_lanes(planning.plan, records, machines, reference, last_read=last_with_sessions,
                         sites=planning.sites)
    health = answered_within = None
    if config.prometheus is not None:
        health = read_health(config, roots, reference, answers=health_answers, snapshots=machines)
        answered_within = config.prometheus.answered_within_seconds
    links = {name: machine.link for name, machine in config.machines.items() if machine.link is not None}
    return LaneInputs(planning.plan, machines, last_read, records, reference, board, health=health, links=links,
                      answered_within=answered_within, heard_since=heard_since, planning=planning)


def read_lanes(result, config, sites, now) -> LaneInputs | None:
    """Everything the lane board needs, or None when the config names no lane plan. `result` is a build's, and
    `sites` its sites."""
    if config.lane_plan is None:
        return None
    reference = fire_reference(config, now)
    machines = read_machines(config, result.roots, [site.name for site in sites], reference,
                             answers=None)  # a build asks nobody
    planning = read_planning(result, config, sites, reference, None if live_pages_on(config) else machines)
    return lane_inputs(planning, config, result.roots, reference, machines, health_answers=None, last_read={},
                       last_with_sessions={}, heard_since=None)


# --- the value --------------------------------------------------------------------------------


def lane_time(at) -> str | None:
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
        "taken_at": snapshot and lane_time(snapshot.taken_at),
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
        "seen_at": lane_time(one.seen_at),
        "past": one.past,
        "state": session.state,
        "name": session.name,
        "waiting_for": session.waiting_for,
        "site": session.site,
        "issue": session.issue,
        "since": lane_time(session.since),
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


def is_stranded(state, sessions, own, name) -> bool:
    """Whether an issue is stranded on this machine, which is down. `sessions` are its lane's, and `own` is the lane's
    machine; for an issue in no lane, those on it, and None."""
    if state.held_back or state.status in (PARKED, FINISHED):
        return False
    on = {one.machine for one in sessions
          if (one.session.site, one.session.issue) == (state.site, state.issue)}
    # One that no session holds is the own machine's. The planning copy may still call a started issue new.
    return name in (on or {own})


def _lane_health(planned, decided, drawn, inputs) -> dict | None:
    """The health of the machine that the lane runs on; of several, of the one with the worst news."""
    if inputs.health is None:
        return None
    working = {one.machine for one in decided.sessions if one.session.state in WORKING_WHY}

    def health(name):
        return inputs.health[name].health if name in inputs.health else UNKNOWN

    # Each machine that is down has its own list: an outage takes several down together.
    stranded = {one.machine: [shown_issue(planned, state.site, state.issue) for _, state in drawn
                              if is_stranded(state, decided.sessions, planned.machine, one.machine)]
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
        "since": lane_time(decided.since),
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


# What Gantry builds itself, and no root's path is looked for in: an address is ASCII by its making, and a root such as
# /harbor is a part of sites/harbor.html, as one at /devagent is of a command (gantry/do_list.py).
BUILT_KEYS = frozenset({"href", "anchor", "command"})


def public(item, roots):
    """The finished value, or one text, with no root's path in it, and nothing that UTF-8 cannot write."""
    return _public(item, path_labels(roots))


def _public(item, labels):
    if isinstance(item, str):
        return label_paths(item, labels).encode("utf-8", "backslashreplace").decode("utf-8")
    if isinstance(item, list):
        return [_public(one, labels) for one in item]
    if isinstance(item, dict):
        return {key: one if key in BUILT_KEYS else _public(one, labels) for key, one in item.items()}
    return item


def lane_value(inputs, *, roots, stamp, sample, limit, pages) -> dict:
    """The value. `roots` are the run's; `stamp` is the pages' stamp text; `sample` says whether this is the sample;
    `limit` is the age in seconds past which a snapshot is old; `pages` holds the sites that have a page."""
    lanes = [(planned, decided, _drawn(planned, decided))
             for planned, decided in zip(inputs.plan.lanes, inputs.board.lanes, strict=True)]
    places = {(state.site, state.issue): [n, place]
              for n, (_, _, drawn) in enumerate(lanes) for place, (_, state) in enumerate(drawn)}
    health = inputs.health
    return public({
        "stamp": stamp,
        "sample": sample,
        "reference": lane_time(inputs.reference),
        "limit": limit,
        "machines": [_machine(name, result, inputs.last_read.get(name), None if health is None else health[name],
                              None if health is None else inputs.links.get(name))
                     for name, result in inputs.machines.items()],
        "lanes": [_lane(*lane, inputs, places, pages) for lane in lanes],
        "sessions": [_session(one) for one in inputs.board.sessions],
        "problems": [{"where": problem.where, "message": problem.message} for problem in inputs.plan.problems],
        "notices": list(_notices(inputs.records)),
        "answered_within": inputs.answered_within,
        "heard_since": lane_time(inputs.heard_since),
    }, roots)
