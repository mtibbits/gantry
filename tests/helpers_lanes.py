"""Short builders for decide_lanes' inputs (#286). The issue records come from the real prefer_records, so
the two modules are tested together.

Everything is on the site `harbor` and the machine `gannet` unless a test says otherwise. An issue is given
by its number: 6 is harbor's Issue-6.
"""

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import helpers_portfolio as hp

from gantry import live_snapshot as ls
from gantry import machine_health as mh
from gantry.actuals import leaf_issues
from gantry.lane_plan import LEAVES_UNKNOWN, NO_LEAF, Lane, LaneIssue, LanePlan
from gantry.lane_states import decide_lanes
from gantry.live_records import PlanningRecords, prefer_records
from gantry.live_snapshot import Dependency, IssueRecord, MachineSnapshot, NotRead, Session, Snapshot, StoppedBefore

NOW = datetime(2026, 1, 20, 12, 0, tzinfo=timezone.utc)
TAKEN = NOW - timedelta(minutes=1)
LONG_AGO = NOW - timedelta(hours=9)
SITES = ("harbor", "quarry")
REASON = "a reason"
LIVE = Path(__file__).resolve().parent.parent / "samples" / "live"


def without_sample_times(page):
    """The text of the sample's lane board without the times that the sample's snapshot files give: any other
    time on it would come from the clock. Both snapshots' own times must be there."""
    files = [one for path in LIVE.glob("*.json") if "snapshot_version" in (one := json.loads(path.read_bytes()))]
    given = {one["taken_at"] for one in files}
    assert len(given) == 2 and all(shown_time(at) in page for at in given)
    given |= {session["since"] for one in files for session in one["sessions"] if "since" in session}
    for at in given:
        page = page.replace(shown_time(at), "")
    return page


def shown_time(at):
    """A snapshot file's time as a page writes it."""
    return f"{at[:10]} {at[11:16]} UTC"


def name(issue):
    return f"Issue-{issue}" if isinstance(issue, int) else issue


# --- an issue's files -------------------------------------------------------------------------


def checklist(*rows, log=()):
    """A checklist's text: a row is its glyph and its name, as in "x pull"; a log line is as it is written."""
    steps = "".join(f"- [{row[0]}] {n:2}. {row[2:]}\n" for n, row in enumerate(rows))
    return f"## Revision 1\n\n{steps}\n## Log\n" + "".join(line + "\n" for line in log)


NEW = checklist("  pull", "  draft")
OPEN = checklist("x pull", "~ draft")
PARKED = checklist("x pull", "P draft")
DONE = checklist("x pull", "x draft")
OUTSIDE = checklist("x pull", "? draft")


def entry(message, minutes=0, offset=0, step="mergemr"):
    """A log line written `minutes` before NOW by a clock `offset` minutes ahead of UTC."""
    local = NOW - timedelta(minutes=minutes) + timedelta(minutes=offset)
    return f"- {local:%Y-%m-%d %H:%M}  {step}: {message}"


def merging(*messages, minutes=0, offset=0):
    """A checklist at `?` on the merge step, with one log entry for each message."""
    return checklist("x pull", "? mergemr", log=[entry(m, minutes, offset) for m in messages])


def stuck_text(created="2026-01-20T09:00:00+00:00"):
    return f"Step:        2 draft\nReason:      no crane\nLast good:   1 pull\nCreated:     {created}\n"


QUESTION = ("Kind:        question\nStep:        2 draft\nReason:      two berths fit\nLast good:   1 pull\n"
            "Created:     2026-01-20T09:00:00+00:00\n\n## Question\n\nWhich berth?\n\n## Impediment\n\nTwo fit.\n\n"
            "## Options\n\n- `east` (recommended) The east quay.\n- `west` The west quay.\n\n"
            "## Evidence\n\nThe tide table.\n\n## How to answer\n\n/devagent:answer harbor Issue-6 01 east\n")
STUCK = stuck_text()


def record(issue, text=OPEN, stuck=None, site="harbor"):
    return IssueRecord(site, name(issue), text, stuck)


# --- a machine --------------------------------------------------------------------------------


def session(state, issue=None, site="harbor", **fields):
    """A session; with no issue it has no site either."""
    where = {} if issue is None else {"site": site, "issue": name(issue)}
    return Session(state, **where, **{"since": LONG_AGO, **fields})


BREAK = StoppedBefore(8, "branch")


def snapshot(machine, *content, waits=(), not_read=(), projects=SITES, taken_at=TAKEN, offset=0):
    """A snapshot of records and sessions, in any order. `waits` is (issue, *entries), of harbor."""
    return Snapshot(
        machine, taken_at, offset, tuple(projects), False,
        tuple(c for c in content if isinstance(c, Session)), tuple(c for c in content if isinstance(c, IssueRecord)),
        tuple(Dependency("harbor", name(issue), entries) for issue, *entries in waits),
        tuple(NotRead(*n) if isinstance(n, tuple) else n for n in not_read))


def read(machine, *content, **parts):
    return MachineSnapshot(machine, ls.READ, snapshot(machine, *content, **parts), None)


def old(machine, *content, **parts):
    return MachineSnapshot(machine, ls.OLD, snapshot(machine, *content, **{"taken_at": LONG_AGO, **parts}), REASON)


def missing(machine, reason=REASON):
    return MachineSnapshot(machine, ls.MISSING, None, reason)


FULL_DISK = mh.Figure(mh.DISK, 97.2, 95, "C:")


def health(machine, kind, *reasons, figures=None):
    """A machine's health, with a reason of its own kind when none is given. A strained one has a full disk."""
    if not reasons:
        reasons = {mh.DOWN: (mh.NOBODY.format(n=90),), mh.AWAY: (mh.NOBODY.format(n=90),),
                   mh.UNKNOWN: (mh.NO_LABEL,), mh.STRAINED: (mh.OVER.format(figure=mh.DISK),)}.get(kind, ())
    if figures is None:
        figures = (FULL_DISK,) if kind == mh.STRAINED else ()
    return mh.MachineHealth(machine, kind, tuple(reasons), tuple(figures), ())


# --- lanes, sites and the call ----------------------------------------------------------------


def held(issue, site="harbor"):
    return LaneIssue(site, name(issue), True, None, None, None)


def lane(*issues, machine="gannet", sites=("harbor",), complete=True, title="cranes"):
    """A lane; a number is an issue of its first site."""
    return Lane(title, machine, tuple(sites), tuple(
        i if isinstance(i, LaneIssue) else LaneIssue(sites[0], name(i), False, None, None, None) for i in issues),
        complete)


def leaf(issue, glyph=" ", **meta):
    return hp.node(f"Work {issue}", glyph=glyph, issue=name(issue), **meta)


def site(*nodes, site_name="harbor"):
    return hp.site(*nodes, name=site_name)


def leaves_for(lanes, glyphs):
    """harbor's data: one leaf for each of its issues in the lanes, with its glyph in `glyphs`, a number to a glyph."""
    issues = [i.issue for one in lanes for i in one.issues if i.site == "harbor"]
    glyphs = {name(issue): glyph for issue, glyph in glyphs.items()}
    return site(*(leaf(i, glyphs.get(i, " ")) for i in issues))


def _matched(planned, data):
    """The issue with its leaf, or why it has none, as read_lane_plan gives it."""
    built = data.get(planned.site) is not None
    leaf = leaf_issues(data[planned.site]).get(planned.issue) if built else None
    return replace(planned, leaf=leaf, unmatched=None if leaf else NO_LEAF if built else LEAVES_UNKNOWN)


def decide_parts(lanes, *machines, planning=(), unread=(), last_read=(), sites=None, glyphs=None, problems=(),
                 reference=NOW):
    """(plan, machines, last read, records, reference, board) for one lane or a list of them. With no machine given,
    gannet is read and holds nothing."""
    lanes = list(lanes) if isinstance(lanes, (list, tuple)) else [lanes]
    found = {m.machine: m for m in machines or (read("gannet"),)}
    last = {s.machine: s for s in last_read}
    data = {"harbor": leaves_for(lanes, glyphs or {}), "quarry": None, **(sites or {})}
    lanes = tuple(replace(one, issues=tuple(_matched(planned, data) for planned in one.issues)) for one in lanes)
    plan = LanePlan(lanes, tuple(problems), True)
    records = prefer_records(PlanningRecords(LONG_AGO, tuple(planning), tuple(unread)), found, last_read=last,
                             sites=tuple(data))
    board = decide_lanes(plan, records, found, reference, last_read=last, sites=data)
    return plan, found, last, records, reference, board


def decide(*args, **options):
    """decide_parts' board."""
    return decide_parts(*args, **options)[-1]


def one(lanes, *machines, **options):
    """The first lane of the board."""
    return decide(lanes, *machines, **options).lanes[0]
