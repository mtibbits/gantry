"""The live data file: what the lane board needs of a build, so that `gantry serve` can draw it again (#290).

    to_bytes(LiveData) -> bytes
    from_bytes(bytes) -> LiveData

A build with [serve] live_pages writes it beside the pages (gantry/build.py), and only the server reads it. It holds
whole checklists, STUCK texts and messages with paths, so the server never sends it. from_bytes(to_bytes(data)) is
equal to `data`: the drawn page equals the build's own for that reason. This module opens no file.

A reader takes its own version only, and every key is needed: a server that runs on after an update of Gantry must
say so, and never draw from half of what it knows.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple

from gantry import strict_json
from gantry.lane_board import LanePlanning, plain_data, plain_leaf, plain_row
from gantry.lane_plan import Lane, LaneIssue, LanePlan, LaneProblem
from gantry.live_records import PlanningRecords
from gantry.live_snapshot import IssueRecord, NotRead

FILE = "live-data.json"
VERSION = 1

NONE = type(None)
OPTIONAL = (str, NONE)


class UnknownVersion(ValueError):
    """The file is of another version than this Gantry reads, or names none."""


class BarLink(NamedTuple):
    """One of the installation's own links, as the navigation bar takes it."""

    label: str
    address: str


@dataclass(frozen=True)
class LiveData:
    planning: LanePlanning  # of every issue folder; its records' `taken_at` is the build's reference time
    stamp: str  # the pages' stamp text
    sample: bool
    updated: datetime | None  # aware: when the planning data was last updated; None when that is not known
    pages: tuple[str, ...]  # the sites that have a page
    views: tuple[str, ...]  # these three make the navigation bar
    look_back: str | None
    links: tuple[BarLink, ...]
    machines: tuple[str, ...]  # the configured machines, in config order


def _text(at) -> str:
    if at.utcoffset() is None:
        raise ValueError("a time in the live data must be aware")
    return at.isoformat()


def to_bytes(data) -> bytes:
    planning, records = data.planning, data.planning.records
    doc = {
        "live_data_version": VERSION,
        "stamp": data.stamp,
        "sample": data.sample,
        "updated": None if data.updated is None else _text(data.updated),
        "read_at": _text(records.taken_at),
        "pages": data.pages,
        "bar": {"views": data.views, "look_back": data.look_back, "links": data.links},
        "machines": data.machines,
        "plan": {
            "read": planning.plan.read,
            "lanes": [{"name": lane.name, "machine": lane.machine, "sites": lane.sites, "complete": lane.complete,
                       "issues": [[one.site, one.issue, one.held_back, one.note, one.unmatched,
                                   None if one.leaf is None else [one.leaf.key, one.leaf.title]]
                                  for one in lane.issues]} for lane in planning.plan.lanes],
            "problems": [[one.kind, one.where, one.message] for one in planning.plan.problems],
        },
        "sites": {name: None if site is None else {
            "leaves": [[leaf.key, leaf.issue, leaf.outline, leaf.state, leaf.open, leaf.meta.get("depends_on")]
                       for leaf in site.leaves],
            "rows": [[row.key, row.issue, row.outline, row.glyph, row.meta.get("depends_on")] for row in site.rows],
        } for name, site in planning.sites.items()},
        "records": {
            "issues": [[one.site, one.issue, one.checklist, one.stuck] for one in records.issues],
            "not_read": [[one.part, one.reason, one.site, one.issue] for one in records.not_read],
            "why": planning.why,
            "with_stuck": sorted(planning.with_stuck),
        },
    }
    # ASCII, so that a lone surrogate in a file's text survives.
    return json.dumps(doc, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("ascii") + b"\n"


# --- reading it back --------------------------------------------------------------------------


def _is(value, *kinds):
    """The value, when its type is one of these. True is no number here."""
    if type(value) not in kinds:
        raise ValueError(f"a value of the live data is a {type(value).__name__}")
    return value


def _object(value, *keys) -> tuple:
    """The values of an object that has exactly these keys."""
    if set(_is(value, dict)) != set(keys):
        raise ValueError("an object of the live data has other keys")
    return tuple(value[key] for key in keys)


def _row(value, *kinds) -> list:
    """A list with one item for each of `kinds`: a type, or a tuple of them."""
    if len(_is(value, list)) != len(kinds):
        raise ValueError("a list of the live data has another length")
    return [_is(item, *(kind if isinstance(kind, tuple) else (kind,))) for item, kind in zip(value, kinds)]


def _rows(value, *kinds) -> list:
    return [_row(item, *kinds) for item in _is(value, list)]


def _texts(value) -> tuple[str, ...]:
    return tuple(_is(item, str) for item in _is(value, list))


def _time(value) -> datetime:
    at = datetime.fromisoformat(_is(value, str))
    if at.utcoffset() is None:
        raise ValueError("a time of the live data has no offset")
    return at


def _depends_on(value):
    return list(_texts(value)) if isinstance(value, list) else _is(value, *OPTIONAL)


def _site(value):
    if value is None:
        return None
    leaves, rows = _object(value, "leaves", "rows")
    depends_on = (str, NONE, list)
    return plain_data(
        [plain_leaf(key, issue=issue, outline=outline, state=state, is_open=is_open, depends_on=_depends_on(given))
         for key, issue, outline, state, is_open, given in _rows(leaves, str, OPTIONAL, str, str, bool, depends_on)],
        [plain_row(key, issue=issue, outline=outline, glyph=glyph, depends_on=_depends_on(given))
         for key, issue, outline, glyph, given in _rows(rows, str, OPTIONAL, str, str, depends_on)])


def _lane(value) -> Lane:
    name, machine, sites, complete, issues = _object(value, "name", "machine", "sites", "complete", "issues")
    found = []
    for site, issue, held_back, note, unmatched, leaf in _rows(issues, str, str, bool, OPTIONAL, OPTIONAL,
                                                               (list, NONE)):
        if leaf is not None:
            key, title = _row(leaf, str, str)
            leaf = plain_leaf(key, title=title)
        found.append(LaneIssue(site, issue, held_back, note, leaf, unmatched))
    return Lane(_is(name, str), _is(machine, str), _texts(sites), tuple(found), _is(complete, bool))


def _plan(value) -> LanePlan:
    read, lanes, problems = _object(value, "read", "lanes", "problems")
    return LanePlan(tuple(_lane(lane) for lane in _is(lanes, list)),
                    tuple(LaneProblem(*problem) for problem in _rows(problems, str, OPTIONAL, str)), _is(read, bool))


def from_bytes(raw) -> LiveData:
    """The data. UnknownVersion for a file of another version, and ValueError for any other that is not right."""
    doc = _is(strict_json.loads(raw), dict)
    version = doc.pop("live_data_version", None)
    if type(version) is not int or version != VERSION:
        raise UnknownVersion("the live data is of another version")
    stamp, sample, updated, read_at, pages, bar, machines, plan, sites, records = _object(
        doc, "stamp", "sample", "updated", "read_at", "pages", "bar", "machines", "plan", "sites", "records")
    views, look_back, links = _object(bar, "views", "look_back", "links")
    issues, not_read, why, with_stuck = _object(records, "issues", "not_read", "why", "with_stuck")
    copies = PlanningRecords(_time(read_at),
                             tuple(IssueRecord(*one) for one in _rows(issues, str, str, OPTIONAL, OPTIONAL)),
                             tuple(NotRead(*one) for one in _rows(not_read, str, str, str, str)))
    planning = LanePlanning(
        _plan(plan), {name: _site(site) for name, site in _is(sites, dict).items()}, copies,
        {name: _is(reason, str) for name, reason in _is(why, dict).items()},
        frozenset((site, issue) for site, issue in _rows(with_stuck, str, str)))
    return LiveData(planning, _is(stamp, str), _is(sample, bool), None if updated is None else _time(updated),
                    _texts(pages), _texts(views), _is(look_back, *OPTIONAL),
                    tuple(BarLink(*link) for link in _rows(links, str, str)), _texts(machines))
