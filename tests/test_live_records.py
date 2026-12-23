"""prefer_records (#285): which copy of an issue's checklist and STUCK file counts, a machine's or the
planning repository's. docs/live-snapshot.md states the rules.

A checklist here has one step, named after its source, and a STUCK file's reason names its source, so a
result made from two copies shows itself.
"""

import ast
import builtins
import copy
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from gantry import live_records as lr
from gantry import live_snapshot as ls
from gantry.devagent_records import QuestionMarker, stuck_kind
from gantry.live_records import PlanningRecords, prefer_records
from gantry.live_snapshot import IssueRecord, MachineSnapshot, NotRead, Session, Snapshot

ROOT = Path(__file__).resolve().parent.parent
PUSHED = datetime(2026, 1, 19, 22, 0, tzinfo=timezone.utc)
TAKEN = datetime(2026, 1, 19, 23, 59, tzinfo=timezone.utc)
SITES = ("harbor", "quarry")
KEY = ("harbor", "Issue-6")
PLANNING = "planning"

# Log lines, a minute apart; a later letter is a later entry.
A, B, C = (f"- 2026-01-19 09:0{n}  draft: entry {n}" for n in (1, 2, 3))

pytestmark = pytest.mark.verifies("gantry:EI-12")


def entry(at, message="x"):
    return f"- {at}  draft: {message}"


def stuck_text(source, kind=None):
    first = f"Kind:        {kind}\n" if kind else ""
    return (f"{first}Step:        2 draft\nReason:      held by {source}\nLast good:   (none)\n"
            "Created:     2026-01-19T09:30:00+00:00\n")


def question_text(source):
    return stuck_text(source, "question") + "\n## Question\n\nWhich crane first?\n"


def record(source, log, stuck=False, key=KEY):
    """An issue's two files as `source` has them; a log of None is no checklist file, and `stuck` may be a text."""
    checklist = None if log is None else (
        f"## Revision 1\n\n- [ ]  2. {source}\n\n## Log\n" + "".join(line + "\n" for line in log))
    return IssueRecord(*key, checklist, stuck_text(source) if stuck is True else stuck or None)


def planning(*issues, not_read=(), taken_at=PUSHED):
    return PlanningRecords(taken_at, issues, tuple(not_read))


def snapshot(name, *issues, not_read=(), sessions=(), projects=SITES, taken_at=TAKEN, offset=0):
    return Snapshot(name, taken_at, offset, tuple(projects), False, tuple(sessions), issues, (), tuple(not_read))


def machine(name, *issues, status=ls.READ, **parts):
    content = snapshot(name, *issues, **parts) if status in (ls.READ, ls.OLD) else None
    return MachineSnapshot(name, status, content, None if status == ls.READ else "a reason")


def prefer(plan, *machines, last_read=None, sites=SITES):
    return prefer_records(plan, {m.machine: m for m in machines}, last_read=last_read or {}, sites=sites)


def one(plan, *machines, **options):
    got = prefer(plan, *machines, **options)
    assert list(got) == [KEY]
    return got[KEY]


def name_of(source):
    return None if source is None else source.machine or PLANNING


def held_by(marker):
    return marker and marker.reason.removeprefix("held by ")


def unused(got):
    return [(name_of(u.source), u.why, held_by(u.stuck)) for u in got.unused]


# --- a machine's copy and the planning copy ---------------------------------------------------


@pytest.mark.parametrize("log, why", [([A, B], lr.SAME_LOG), ([A, B, C], lr.OLDER)])
def test_a_snapshot_clears_a_marker_the_planning_copy_has(log, why):
    got = one(planning(record(PLANNING, [A, B], stuck=True)), machine("gannet", record("gannet", log), offset=-300))
    assert got.stuck is None and got.left_over is None
    assert got.source == lr.Source("gannet", TAKEN, -300, False)
    assert got.checklist.next_step.name == "gannet"
    assert [e.text for e in got.log] == log
    assert unused(got) == [(PLANNING, why, PLANNING)]
    assert not (got.conflict or got.unknown or got.unconfirmed)


@pytest.mark.parametrize("log", [[A], None])
def test_a_planning_copy_that_holds_more_wins(log):
    # With a STUCK file on the machine: without one, the later last entry alone would decide.
    got = one(planning(record(PLANNING, [A, B])), machine("gannet", record("gannet", log, stuck=True)))
    assert got.source == lr.Source(None, PUSHED, None, False)
    assert got.checklist.next_step.name == PLANNING
    assert got.stuck is None
    assert unused(got) == [("gannet", lr.OLDER, "gannet")]
    assert not got.conflict


def test_newer_is_every_entry_in_order_and_more():
    def why(used, other):
        got = one(planning(record(PLANNING, other, stuck=True)), machine("gannet", record("gannet", used)))
        return name_of(got.source), got.unused[0].why

    assert why([A, B, C], [A, C]) == ("gannet", lr.OLDER)
    assert why([A, A], [A]) == ("gannet", lr.OLDER)
    assert why([B, A], [A, B]) == (PLANNING, lr.PARTED)  # it has the STUCK file


DAY_LATER = "2026-01-20 09:00"


@pytest.mark.parametrize("first, second, used", [
    # (log, STUCK file) of the planning copy and of the machine's
    (([entry("2026-01-19 08:59")], True), ([entry(DAY_LATER)], False), "gannet"),
    (([entry("2026-01-19 09:00")], True), ([entry(DAY_LATER)], False), PLANNING),
    (([entry(DAY_LATER)], False), ([entry("2026-01-19 09:00")], True), "gannet"),
    (([entry(DAY_LATER)], True), ([entry("2026-01-20 08:00")], True), PLANNING),
    (([entry(DAY_LATER)], False), ([entry("2026-01-20 08:00")], False), PLANNING),
    (([entry("2026-01-20 08:00")], False), ([entry(DAY_LATER)], False), "gannet"),
    # A log that gives no time: its age is not known, so its STUCK file counts.
    ((["by hand"], True), ([entry(DAY_LATER)], False), PLANNING),
    # The last entry that has a time decides, not a line written by hand after it.
    (([entry("2026-01-19 08:59"), "by hand"], True), ([entry(DAY_LATER)], False), "gannet"),
    # In file order: an earlier line with a later time does not.
    (([entry("2026-01-21 09:00"), entry("2026-01-19 08:59")], True), ([entry(DAY_LATER)], False), "gannet"),
])
def test_parted_copies(first, second, used):
    got = one(planning(record(PLANNING, *first)), machine("gannet", record("gannet", *second)))
    other = PLANNING if used == "gannet" else "gannet"
    has_stuck = {PLANNING: first[1], "gannet": second[1]}
    assert name_of(got.source) == got.checklist.next_step.name == used
    assert held_by(got.stuck) == (used if has_stuck[used] else None)
    assert unused(got) == [(other, lr.PARTED, other if has_stuck[other] else None)]
    assert got.conflict == got.unused


@pytest.mark.parametrize("machine_hours, push_hours", [(0, -5), (-5, 0)])
@pytest.mark.parametrize("parted", [False, True])
def test_a_question_held_five_minutes_after_a_push(machine_hours, push_hours, parted):
    """The machine and the build machine are in two zones, each writing its own local time."""
    def local(hours, minutes):
        return f"{PUSHED + timedelta(hours=hours, minutes=minutes):%Y-%m-%d %H:%M}"

    pushed = [entry(local(push_hours, -60)), entry(local(push_hours, 0), "pushed")]
    held = entry(local(machine_hours, 5), "held on a question")
    log = [pushed[0], held] if parted else [*pushed, held]
    got = one(planning(record(PLANNING, pushed)),
              machine("gannet", record("gannet", log, stuck=question_text("gannet")), offset=60 * machine_hours))
    assert isinstance(got.stuck, QuestionMarker) and got.stuck.question == "Which crane first?"
    assert unused(got) == [(PLANNING, lr.PARTED if parted else lr.OLDER, None)]


# --- two machines -----------------------------------------------------------------------------


def both_orders(plan, first, second, **options):
    got = one(plan, first, second, **options)
    assert got == one(plan, second, first, **options)
    return got


def test_two_machines():
    gannet, tern = record("gannet", [A, B], stuck=True), record("tern", [A, B, C])
    got = both_orders(planning(record(PLANNING, [A])), machine("gannet", gannet), machine("tern", tern))
    assert name_of(got.source) == "tern" and got.stuck is None
    assert unused(got) == [(PLANNING, lr.OLDER, None), ("gannet", lr.OLDER, "gannet")]
    # Parted from the one used, both of them.
    got = both_orders(planning(record(PLANNING, [A, entry("2026-01-19 09:04")])),
                      machine("gannet", gannet), machine("tern", record("tern", [A, C])))
    assert name_of(got.source) == "gannet" and held_by(got.stuck) == "gannet"
    assert unused(got) == [(PLANNING, lr.PARTED, None), ("tern", lr.PARTED, None)]
    assert got.conflict == got.unused


def test_two_snapshots_with_equal_logs():
    plain, held = record("gannet", [A, B]), record("tern", [A, B], stuck=True)
    for status, past in ((ls.READ, False), (ls.OLD, True)):
        got = both_orders(planning(), machine("gannet", plain), machine("tern", held, status=status))
        assert (name_of(got.source), got.source.past, held_by(got.stuck)) == ("tern", past, "tern")
        assert unused(got) == [("gannet", lr.SAME_LOG, None)] and not got.conflict
    # With no STUCK file: the current one before the past, then the later one, then by name.
    second = record("tern", [A, B])
    later = TAKEN + timedelta(seconds=1)
    for first_machine, second_machine, used in (
        (machine("gannet", plain, status=ls.OLD, taken_at=later), machine("tern", second), "tern"),
        (machine("gannet", plain), machine("tern", second, taken_at=later), "tern"),
        (machine("gannet", plain), machine("tern", second), "gannet"),
    ):
        got = both_orders(planning(record(PLANNING, [A, B], stuck=True)), first_machine, second_machine)
        assert name_of(got.source) == used and got.stuck is None


@pytest.mark.parametrize("text, kind", [
    (question_text(PLANNING), "question"),
    (stuck_text(PLANNING, "watchdog"), "watchdog"),
    (stuck_text(PLANNING), None),
])
def test_an_unused_marker_is_named_and_holds_nothing(text, kind):
    got = one(planning(record(PLANNING, [A], stuck=text)), machine("gannet", record("gannet", [A, B])))
    (other,) = got.unused
    assert other.source == lr.Source(None, PUSHED, None, False)
    assert (stuck_kind(other.stuck), other.stuck.reason) == (kind, "held by planning")
    assert got.stuck is None and got.left_over is None


# --- old, silent and unread machines ----------------------------------------------------------


def test_what_an_old_snapshot_gives_is_past():
    old = machine("gannet", record("gannet", [A, B], stuck=True), status=ls.OLD, offset=-300)
    got = one(planning(record(PLANNING, [A])), old)
    assert got.source == lr.Source("gannet", TAKEN, -300, True) and held_by(got.stuck) == "gannet"
    got = one(planning(record(PLANNING, [A, B, C])), old)
    assert got.source == lr.Source(None, PUSHED, None, False)
    assert got.unused[0].source.past


@pytest.mark.parametrize("status", [ls.MISSING, ls.UNREADABLE, ls.UNKNOWN_VERSION])
def test_the_last_one_read_stands_for_a_silent_machine(status):
    plan = planning(record(PLANNING, [A]))
    last = {"gannet": snapshot("gannet", record("gannet", [A, B], stuck=True), offset=60)}
    got = one(plan, machine("gannet", status=status), last_read=last)
    assert got.source == lr.Source("gannet", TAKEN, 60, True) and held_by(got.stuck) == "gannet"
    # Not when the machine has a snapshot now, nor for a machine that is not configured.
    assert name_of(one(plan, machine("gannet"), last_read=last).source) == PLANNING
    assert name_of(one(plan, machine("tern", status=status), last_read=last).source) == PLANNING


@pytest.mark.parametrize("status", [ls.MISSING, ls.UNREADABLE, ls.UNKNOWN_VERSION])
def test_a_machine_with_no_snapshot_replaces_nothing(status):
    got = one(planning(record(PLANNING, [A], stuck=True)), machine("gannet", status=status))
    assert name_of(got.source) == PLANNING and held_by(got.stuck) == PLANNING
    assert got.unused == got.not_read == ()


# --- what the function may use ----------------------------------------------------------------


@pytest.mark.parametrize("log", [[A], [A, B, C], [A, C]])
@pytest.mark.parametrize("stuck", [False, True])
def test_only_the_log_decides(log, stuck):
    """Where the logs differ, neither side's time changes the choice."""
    year = timedelta(days=365)
    used = {
        name_of(one(planning(record(PLANNING, [A, B]), taken_at=PUSHED + push),
                    machine("gannet", record("gannet", log, stuck=stuck), taken_at=TAKEN + take)).source)
        for push in (-year, year) for take in (-year, year)}
    assert len(used) == 1


def test_the_function_is_pure(monkeypatch):
    class NoClock(datetime):
        @classmethod
        def now(cls, tz=None):
            raise AssertionError("the function read the clock")

        utcnow = today = now

    def no_open(*args, **kwargs):
        raise AssertionError("the function opened a file")

    plan = planning(record(PLANNING, [A], stuck=True))
    machines = {"gannet": machine("gannet", record("gannet", [A, C])), "tern": machine("tern", status=ls.MISSING)}
    last = {"tern": snapshot("tern", record("tern", [A, B]))}
    before = copy.deepcopy((plan, machines, last))
    monkeypatch.setattr(lr, "datetime", NoClock)
    monkeypatch.setattr(builtins, "open", no_open)
    got = prefer_records(plan, types.MappingProxyType(machines), last_read=types.MappingProxyType(last), sites=SITES)
    monkeypatch.undo()
    assert list(got) == [KEY]
    assert (plan, machines, last) == before


# The modules that use the choice. Only the live pages may (#285): #286 and those pages add themselves here.
LIVE_USERS = frozenset()


def importers(root):
    """The modules under <root>/gantry that import live_records, as posix paths."""
    found = set()
    for path in sorted((root / "gantry").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_bytes())):
            names = [alias.name for alias in node.names] if isinstance(node, (ast.Import, ast.ImportFrom)) else []
            if isinstance(node, ast.ImportFrom) and node.module:
                names.append(node.module)
            if any(name.split(".")[-1] == "live_records" for name in names):
                found.add(path.relative_to(root).as_posix())
    return found


def test_only_live_pages_import_it(tmp_path):
    assert (ROOT / "gantry" / "live_records.py").is_file()
    assert importers(ROOT) == LIVE_USERS
    lines = ("from gantry import live_records", "from gantry.live_records import prefer_records",
             "import gantry.live_records as lr")
    (tmp_path / "gantry").mkdir()
    for i, line in enumerate(lines):
        (tmp_path / "gantry" / f"m{i}.py").write_text(line + "\n", encoding="utf-8")
    assert importers(tmp_path) == {"gantry/m0.py", "gantry/m1.py", "gantry/m2.py"}


def test_a_naive_time_is_refused():
    with pytest.raises(ValueError, match="aware"):
        prefer(planning(taken_at=PUSHED.replace(tzinfo=None)))


def test_an_issue_of_another_site_is_left_out():
    foreign = ("ferry", "Issue-6")
    plan = planning(record(PLANNING, [A]), record(PLANNING, [A], stuck=True, key=foreign),
                    record(PLANNING, [A], key=("quarry", "Issue-3")))
    last = {"gannet": snapshot("gannet", record("gannet", [A, B], key=foreign))}
    got = prefer(plan, machine("gannet", status=ls.MISSING), last_read=last, sites=(site for site in SITES))
    assert list(got) == [KEY, ("quarry", "Issue-3")]
