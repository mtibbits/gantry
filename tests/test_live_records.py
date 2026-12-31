"""prefer_records (#285): which copy of an issue's checklist and STUCK file counts, a machine's or the
planning repository's. docs/live-snapshot.md states the rules.

A checklist here has one step, named after its source, and a STUCK file's reason names its source, so a
result made from two copies shows itself.
"""

import ast
import builtins
import copy
import itertools
import types
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from gantry import live_records as lr
from gantry import live_snapshot as ls
from gantry.devagent_records import QuestionMarker, stuck_kind
from gantry.live_records import PlanningRecords, prefer_records
from gantry.live_snapshot import IssueRecord, MachineSnapshot, NotRead, Session, Snapshot
from helpers_config import copy_samples
from helpers_docs import markdown_text, section
from test_live_samples import read_samples
from test_samples import md_tables
from test_source_scan import package_modules

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "live-snapshot.md"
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


TERN = machine("tern")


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


def test_parted_logs_that_end_in_the_same_minute():
    first, second = ([A, entry("2026-01-19 09:05", message)] for message in ("p", "q"))
    later = TAKEN + timedelta(seconds=1)
    for plan, first_machine, second_machine, used in (
        (planning(record(PLANNING, first)), machine("gannet", record("gannet", second), status=ls.OLD), TERN, "gannet"),
        (planning(), machine("gannet", record("gannet", first), status=ls.OLD, taken_at=later),
         machine("tern", record("tern", second)), "tern"),
        (planning(), machine("gannet", record("gannet", first)),
         machine("tern", record("tern", second), taken_at=later), "tern"),
        (planning(), machine("gannet", record("gannet", first)), machine("tern", record("tern", second)), "gannet"),
        (planning(), machine("gannet", record("gannet", second)), machine("tern", record("tern", first)), "gannet"),
    ):
        got = both_orders(plan, first_machine, second_machine)
        assert name_of(got.source) == used and len(got.conflict) == 1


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


# --- what could not be read -------------------------------------------------------------------


def missed(part="checklist", key=KEY, reason="changed while it was read"):
    return NotRead(part, reason, *key)


@pytest.mark.parametrize("part", ["checklist", "stuck"])
def test_a_part_that_was_not_read(part):
    gannet = machine("gannet", not_read=[missed(part)])
    parts = (lr.PartNotRead(lr.Source("gannet", TAKEN, 0, False), part, "changed while it was read"),)
    got = one(planning(record(PLANNING, [A], stuck=True)), gannet)
    assert name_of(got.source) == got.checklist.next_step.name == held_by(got.stuck) == PLANNING
    assert got.unknown and got.unconfirmed and got.not_read == parts
    # With no copy left, the issue is still in the result: unknown is not absent.
    got = one(planning(), gannet)
    assert got == lr.LiveRecords(None, None, (), None, None, (), parts)
    assert got.unknown and not got.unconfirmed


def test_another_machine_read_it():
    plan, gannet = planning(record(PLANNING, [A, B])), machine("gannet", not_read=[missed("stuck")])
    for log, used in (([A, B, C], "tern"), ([A], PLANNING)):
        got = both_orders(plan, gannet, machine("tern", record("tern", log)))
        assert name_of(got.source) == used
        assert got.unknown and got.unconfirmed == (used == PLANNING)


def test_a_planning_part_that_was_not_read():
    plan = planning(record(PLANNING, None, stuck=True), not_read=[missed()])
    source = lr.Source(None, PUSHED, None, False)
    got = one(plan, machine("gannet", record("gannet", [A])))
    assert name_of(got.source) == "gannet" and got.stuck is None
    assert unused(got) == [(PLANNING, lr.NOT_READ, PLANNING)]
    assert got.not_read == (lr.PartNotRead(source, "checklist", "changed while it was read"),)
    assert not got.unknown and not got.unconfirmed and not got.conflict
    got = one(plan, machine("gannet"))
    assert got.source is None and got.stuck is None and got.left_over is None
    assert unused(got) == [(PLANNING, lr.NOT_READ, PLANNING)]
    assert got.unknown and not got.unconfirmed


def long_record(source, length, stuck=False):
    """A record whose checklist has `length` characters, all of its log at the start."""
    made = record(source, [A, B, C], stuck)
    return replace(made, checklist=made.checklist + "x" * (length - len(made.checklist)))


@pytest.mark.parametrize("long, other", [("gannet", PLANNING), (PLANNING, "gannet")])
def test_a_very_long_checklist_is_not_compared(long, other):
    """Two hostile logs of 4 MB took 10 to 28 seconds to compare (#285, #290)."""
    source = lr.Source("gannet", TAKEN, 0, False) if long == "gannet" else lr.Source(None, PUSHED, None, False)
    for length, used in ((lr.MAX_CHECKLIST, long), (lr.MAX_CHECKLIST + 1, other)):
        copies = {long: long_record(long, length, stuck=True), other: record(other, [A])}
        got = one(planning(copies[PLANNING]), machine("gannet", copies["gannet"]))
        assert name_of(got.source) == got.checklist.next_step.name == used
        if used == long:
            assert got.not_read == () and unused(got) == [(other, lr.OLDER, None)]
        else:
            assert got.not_read == (lr.PartNotRead(source, "checklist", lr.TOO_LARGE),)
            assert unused(got) == [(long, lr.NOT_READ, long)]
            assert got.unknown == got.unconfirmed == (long == "gannet")


def test_a_part_an_old_snapshot_could_not_read():
    plan = planning(record(PLANNING, [A]))
    last = {"gannet": snapshot("gannet", not_read=[missed()])}
    for got in (one(plan, machine("gannet", status=ls.OLD, not_read=[missed()])),
                one(plan, machine("gannet", status=ls.MISSING), last_read=last)):
        assert got.unknown and got.unconfirmed and got.not_read[0].source.past


def test_a_session_on_an_unlisted_issue():
    plan, session = planning(record(PLANNING, [A], stuck=True)), Session("working", site=KEY[0], issue=KEY[1])
    source = lr.Source("gannet", TAKEN, 0, False)
    got = one(plan, machine("gannet", sessions=[session, session]))
    assert got.not_read == (lr.PartNotRead(source, None, lr.NOT_LISTED),)
    assert got.unknown and got.unconfirmed and held_by(got.stuck) == PLANNING
    # Not named twice, and not named at all when the snapshot lists the issue.
    got = one(plan, machine("gannet", sessions=[session], not_read=[missed()]))
    assert [part.part for part in got.not_read] == ["checklist"]
    assert not one(plan, machine("gannet", record("gannet", [A]), sessions=[session])).not_read
    # A session with no issue names none.
    assert not one(plan, machine("gannet", sessions=[Session("idle", site=KEY[0]), Session("idle")])).not_read


@pytest.mark.parametrize("gannet", [
    pytest.param(machine("gannet", not_read=[NotRead("state", "x", KEY[0])]), id="state"),
    pytest.param(machine("gannet", not_read=[NotRead("sessions", "x")]), id="sessions"),
    pytest.param(machine("gannet", status=ls.OLD), id="old"),
    pytest.param(machine("gannet", status=ls.MISSING), id="missing"),
])
def test_unknown_is_about_the_issues_own_files(gannet):
    """The machine's list may lack the issue. That is for the caller to see, on the machine."""
    got = one(planning(record(PLANNING, [A], stuck=True)), gannet)
    assert not (got.unknown or got.unconfirmed or got.not_read)
    assert held_by(got.stuck) == PLANNING and got.left_over is None


def test_a_left_over_marker():
    got = one(planning(record(PLANNING, [A], stuck=True)), machine("gannet"), machine("tern"))
    assert got.stuck is None and held_by(got.left_over) == PLANNING
    assert name_of(got.source) == got.checklist.next_step.name == PLANNING
    assert not (got.unused or got.not_read or got.unknown)
    assert one(planning(record(PLANNING, [A])), machine("gannet")).left_over is None


@pytest.mark.parametrize("machines, last_read", [
    pytest.param([], {}, id="no machine"),
    pytest.param([machine("gannet", status=ls.OLD), TERN], {}, id="old"),
    pytest.param([machine("gannet", status=ls.MISSING), TERN], {}, id="missing"),
    pytest.param([machine("gannet", status=ls.MISSING), TERN], {"gannet": snapshot("gannet")}, id="last read"),
    pytest.param([machine("gannet", not_read=[NotRead("sessions", "x")]), TERN], {}, id="sessions not read"),
    pytest.param([machine("gannet", not_read=[NotRead("a new part", "x")]), TERN], {}, id="unknown part"),
    pytest.param([machine("gannet", not_read=[NotRead("state", "x", "ferry")]), TERN], {}, id="another site's part"),
    pytest.param([machine("gannet", projects=["quarry"]), TERN], {}, id="project not covered"),
    pytest.param([machine("gannet", sessions=[Session("idle", site=KEY[0], issue=KEY[1])]), TERN], {}, id="session"),
    pytest.param([machine("gannet", record("gannet", None)), TERN], {}, id="listed, older log"),
])
def test_a_marker_is_not_left_over_unless_every_machine_says_so(machines, last_read):
    got = one(planning(record(PLANNING, [A], stuck=True)), *machines, last_read=last_read)
    assert held_by(got.stuck) == PLANNING and got.left_over is None


@pytest.mark.parametrize("part", [NotRead("transcripts", "x"), NotRead("stopped_before", "x", KEY[0], KEY[1])],
                         ids=lambda part: part.part)
def test_left_over_stuck_survives_a_part_that_hides_no_record(part):
    """A STUCK file is found without any transcript, so the machine has still said that there is none."""
    got = one(planning(record(PLANNING, [A], stuck=True)), machine("gannet", not_read=[part]), TERN)
    assert got.stuck is None and held_by(got.left_over) == PLANNING


def test_an_unread_issue_of_another_site_is_left_out():
    foreign = missed(key=("ferry", "Issue-6"))
    session = Session("idle", site="ferry", issue="Issue-6")
    assert prefer(planning(not_read=[foreign]), machine("gannet", not_read=[foreign], sessions=[session])) == {}


# --- every combination ------------------------------------------------------------------------

LOGS = (None, [], [A], [A, B], [A, C], [A, B, C], [entry("2026-02-01 09:00")])
LISTED = [(log, stuck) for log in LOGS for stuck in (False, True)]


def planning_states():
    yield planning()
    yield planning(not_read=[missed()])
    yield planning(record(PLANNING, None, stuck=True), not_read=[missed()])
    for log, stuck in LISTED:
        yield planning(record(PLANNING, log, stuck))


def machine_states(name):
    for log, stuck in LISTED:
        yield machine(name, record(name, log, stuck))
    yield machine(name, record(name, [A, B, C], stuck=True), status=ls.OLD)
    yield machine(name, not_read=[missed("stuck")])
    yield machine(name)
    yield machine(name, status=ls.MISSING)


def test_generated_copies_are_never_mixed():
    checked, won = 0, set()
    gannets, terns = list(machine_states("gannet")), list(machine_states("tern"))
    for plan in planning_states():
        for gannet in gannets:
            for tern in terns:
                results = prefer(plan, gannet, tern)
                assert results == prefer(plan, tern, gannet)
                if not results:
                    continue
                checked += 1
                (got,) = results.values()
                files = {PLANNING: plan.issues, **{m.machine: m.snapshot.issues for m in (gannet, tern) if m.snapshot}}
                has_stuck = {name for name, issues in files.items() if issues and issues[0].stuck is not None}
                used = name_of(got.source)
                # The three parts and the marker are the one source's.
                assert used is not None or (got.checklist, got.log, got.stuck, got.left_over) == (None, (), None, None)
                assert got.checklist is None or got.checklist.next_step.name == used
                marker = got.stuck or got.left_over
                assert held_by(marker) == (used if used in has_stuck else None)
                assert got.stuck is None or got.left_over is None
                # Nothing is taken from a source that could not read both files.
                assert all(part.source != got.source for part in got.not_read)
                # Every STUCK file is named once, and every result has a source and a time.
                assert sorted([held_by(m) for m in [marker, *(u.stuck for u in got.unused)] if m]) == sorted(has_stuck)
                assert (got.source or got.not_read[0].source).taken_at in (PUSHED, TAKEN)
                won.add((used, used in has_stuck))
    assert checked == 17 * 18 * 18 - 4  # in four, nobody has the issue
    assert won == {(None, False), *((name, stuck) for name in (PLANNING, "gannet", "tern") for stuck in (False, True))}


def test_which_machine_holds_which_copy_changes_nothing():
    """Three machines exchange their copies, in every way. No two logs here differ and end at the same time: the
    machine's name decides between such a pair."""
    logs = ([A, B], [A, B, C], [A, entry("2026-01-19 09:04")], [entry("2026-02-01 09:00")], ["by hand"])
    copies = list(itertools.product(logs, (False, True)))
    names = ("gannet", "plover", "tern")
    checked = 0
    for plan in (planning(), planning(record(PLANNING, [A, B], stuck=True))):
        for three in itertools.combinations_with_replacement(copies, 3):
            results = set()
            for order in itertools.permutations(range(3)):
                got = one(plan, *(machine(name, record(name, *three[i])) for name, i in zip(names, order)))
                results.add((tuple(e.text for e in got.log), got.stuck is not None))
            assert len(results) == 1, three
            checked += 1
    assert checked == 2 * 220


def test_the_sample_machines(tmp_path):
    root = copy_samples(tmp_path)
    issues = []
    for folder in sorted({path.parent for name in ("checklist.md", "STUCK") for path in root.glob(f"*/*/{name}")}):
        texts = [path.read_bytes().decode("utf-8") if path.exists() else None
                 for path in (folder / "checklist.md", folder / "STUCK")]
        issues.append(IssueRecord(folder.parent.name, folder.name, *texts))
    machines = read_samples(root)
    sites = {issue.site for issue in issues}
    got = prefer_records(planning(*issues), machines, last_read={}, sites=sites)
    assert {key for key, value in got.items() if name_of(value.source) == "gannet"} == {
        ("harbor", "Issue-6"), ("harbor", "Issue-13")}
    assert got["harbor", "Issue-13"].stuck is not None and got["harbor", "Issue-13"].unused[0].why == lr.SAME_LOG
    assert {key for key, value in got.items() if value.unknown} == {
        ("quarry", "Issue-4"), ("quarry", "Issue-8")}  # tern's session works on the second; no copy has its files
    assert got["quarry", "Issue-4"].source is None
    assert len(got) == len(issues) + 2 and len(issues) > 10
    assert all(value.left_over is None for value in got.values())  # tern is old, and plover is missing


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


# The modules that use the choice. Only the live pages may (#285), and they add themselves here.
LIVE_USERS = frozenset({"lane_board.py", "live_data.py"})


def importers(package):
    """The modules of the package folder that import live_records, as posix paths."""
    found = set()
    for path, tree in package_modules(package):
        for node in ast.walk(tree):
            names = [alias.name for alias in node.names] if isinstance(node, (ast.Import, ast.ImportFrom)) else []
            if isinstance(node, ast.ImportFrom) and node.module:
                names.append(node.module)
            if any(name.split(".")[-1] == "live_records" for name in names):
                found.add(path)
    return found


def test_only_live_pages_import_it(tmp_path):
    assert (ROOT / "gantry" / "live_records.py").is_file()
    assert importers(ROOT / "gantry") == LIVE_USERS
    lines = ("from gantry import live_records", "from gantry.live_records import prefer_records",
             "import gantry.live_records as lr")
    for i, line in enumerate(lines):
        (tmp_path / f"m{i}.py").write_text(line + "\n", encoding="utf-8")
    assert importers(tmp_path) == {"m0.py", "m1.py", "m2.py"}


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


# --- docs/live-snapshot.md --------------------------------------------------------------------


def test_doc_lists_every_why():
    tables = {table.heading: [row[0].strip("`") for row in table.rows] for table in md_tables(markdown_text(DOC))}
    assert tables["Why a copy is not used"] == list(lr.WHYS)


@pytest.mark.parametrize("phrase", [
    "never mixed from two sources", "every entry of the other, in order, and more", "With equal logs",
    "more than a day", "not read", "is **past**", "**left over**", "At least one machine must be configured",
    "File times are never compared", "(page-safety.md)", "`unconfirmed`", "not about a whole machine",
    f"{lr.MAX_CHECKLIST:,} characters",
])
def test_doc_states_the_rules(phrase):
    text = section(markdown_text(DOC), "## Which copy of an issue counts")
    assert phrase in " ".join(text.split())
