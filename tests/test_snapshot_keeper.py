"""gantry/snapshot_keeper.py (#338): one snapshot at a time, shared by many readers.

Every test but the last takes snapshots with a stand-in that waits to be let go, on clocks
set by hand. A test that needs readers to be waiting sees that they are before it goes on.
"""

import os
import sys
import threading
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from gantry import snapshot_keeper as sk
from gantry.snapshot_writer import take_snapshot
from helpers_snapshot import assert_beats_stop, hung_claude, made_up_home, wait_for_beats

PLANTED = "PLANTED-7f3a"
LONG = 30  # a wait that no passing test sits out


def until(true, seconds=LONG):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


class Clocks:
    """(the clock that no clock change moves, the wall clock), moved by hand."""

    def __init__(self):
        self.steady, self.wall = 1000.0, 1768900000.9

    def __call__(self):
        return self.steady, self.wall

    def go(self, steady, wall=None):
        self.steady += steady
        self.wall += steady if wall is None else wall


class Call:
    def __init__(self, stop):
        self.stop, self.go, self.result = stop, threading.Event(), None
        self.thread = threading.current_thread()

    def end(self, result=None):
        """Let it go: it raises `result` when that is an exception, and else gives it."""
        self.result = result
        self.go.set()


class Taker:
    """A `take` whose every call waits for its own end()."""

    def __init__(self, clocks):
        self.clocks, self.calls = clocks, []

    def __call__(self, stop):
        call = Call(stop)
        wall = self.clocks.wall
        self.calls.append(call)
        assert call.go.wait(60)
        if isinstance(call.result, BaseException):
            raise call.result
        # As the real one: the time it began, cut to the whole second.
        return SimpleNamespace(taken_at=datetime.fromtimestamp(int(wall), timezone.utc))

    def call(self, number):
        """The call of that number, once it has begun."""
        until(lambda: len(self.calls) >= number)
        return self.calls[number - 1]


class Reader(threading.Thread):
    """keeper.get(max_age) on a thread of its own."""

    def __init__(self, keeper, max_age=5):
        super().__init__(daemon=True)
        self.keeper, self.max_age = keeper, max_age
        self.start()

    def run(self):
        began = time.monotonic()
        self.result = self.keeper.get(self.max_age)
        self.seconds = time.monotonic() - began

    def got(self):
        self.join(LONG)
        assert not self.is_alive(), "the reader still waits"
        return self.result


@pytest.fixture
def ends(monkeypatch):
    """The end mark of each taking so far, in order; `waiting` counts those who came to wait for it."""
    marks, counting = [], threading.Lock()

    class Mark(threading.Event):
        def __init__(self):
            super().__init__()
            self.waiting, self.gate = 0, None
            marks.append(self)

        def wait(self, timeout=None):
            with counting:
                self.waiting += 1
            ended = super().wait(timeout)
            if self.gate is not None:  # a test holds back those who were woken
                self.gate.wait(LONG)
            return ended

    monkeypatch.setattr(sk, "Event", Mark)
    return marks


@pytest.fixture
def clocks():
    return Clocks()


@pytest.fixture
def taker(clocks):
    made = Taker(clocks)
    yield made
    for call in made.calls:
        call.go.set()


def keeper_of(taker, wait=LONG):
    return sk.Keeper(taker, wait=wait, clocks=taker.clocks)


def readers(keeper, ends, count):
    """`count` readers that all wait for the taking under way."""
    before = ends[-1].waiting if ends and not ends[-1].is_set() else 0
    made = [Reader(keeper) for _ in range(count)]
    until(lambda: ends and not ends[-1].is_set() and ends[-1].waiting == before + count)
    return made


def keep_one(keeper, taker, ends):
    """One snapshot, taken and kept."""
    number = len(taker.calls) + 1
    reader, = readers(keeper, ends, 1)
    taker.call(number).end()
    kept = reader.got()
    assert kept is not None
    return kept


def printed(capsys):
    """(standard output, standard error), once a line of the latter is whole."""
    out, err = [], []

    def whole():
        found = capsys.readouterr()
        out.append(found.out)
        err.append(found.err)
        return "".join(err).endswith("\n")

    until(whole)
    return "".join(out), "".join(err)


# --- sharing one --------------------------------------------------------------------------


def test_ten_readers_at_once_cause_one_snapshot(taker, clocks, ends):
    keeper = keeper_of(taker)
    waiting = readers(keeper, ends, 10)
    taker.call(1).end()
    kept = waiting[0].got()
    assert kept is not None and all(reader.got() is kept for reader in waiting)
    assert len(taker.calls) == 1
    clocks.go(5)
    assert keeper.get(5) is kept and len(taker.calls) == 1
    clocks.go(0.01)
    later = Reader(keeper)
    taker.call(2).end()
    assert later.got() not in (None, kept) and len(taker.calls) == 2


@pytest.mark.parametrize("seconds, wall, given", [(119, 60, True), (120, 120, False)])
def test_readers_that_waited_get_it_even_older_than_they_accept(taker, clocks, ends, seconds, wall, given):
    waiting = readers(keeper_of(taker), ends, 2)
    call, began = taker.call(1), clocks()
    clocks.go(seconds, wall)  # where the two differ, the wall clock was set back meanwhile
    call.end()
    for reader in waiting:
        kept = reader.got()
        assert (kept is not None) is given
        if given:
            assert kept.seconds == 119 and kept.began == began
            assert kept.snapshot.taken_at.timestamp() == int(began[1])


@pytest.mark.parametrize("age, wait", [(119, None), (None, None), (120, 0.05)], ids=["119-s", "none", "120-s"])
def test_a_snapshot_that_hangs(taker, clocks, ends, age, wait):
    keeper = sk.Keeper(taker, clocks=clocks) if wait is None else keeper_of(taker, wait)
    previous = None
    if age is not None:
        first = Reader(keeper)
        taker.call(1).end()
        first.got()
        until(ends[0].is_set)
        previous = keeper.get(5)
        assert previous is not None
        clocks.go(age)
    before = len(taker.calls)
    for reader in [Reader(keeper), Reader(keeper)]:
        kept = reader.got()
        assert kept is (previous if age == 119 else None)
        if wait is None:
            assert 1.9 < reader.seconds < 3
    taker.call(before + 1)
    assert len(taker.calls) == before + 1  # the second reader started none
    if age == 119:
        assert previous.snapshot.taken_at.timestamp() == int(clocks.wall) - 119


def test_a_late_snapshot_is_kept_for_a_later_reader(taker, ends):
    keeper = keeper_of(taker, 0.05)
    assert keeper.get(5) is None
    taker.call(1).end()
    until(ends[0].is_set)
    assert keeper.get(5) is not None and len(taker.calls) == 1


def test_a_taking_never_keeps_the_process_alive(taker):
    assert keeper_of(taker, 0.05).get(5) is None
    assert taker.call(1).thread.daemon


# --- one that fails -----------------------------------------------------------------------


@pytest.mark.parametrize("failure", [ValueError, SystemExit])
def test_a_failure_lets_its_readers_go(taker, clocks, ends, capsys, failure):
    keeper = keeper_of(taker)
    previous = keep_one(keeper, taker, ends)
    clocks.go(10)
    waiting = readers(keeper, ends, 3)
    taker.call(2).end(failure(PLANTED))
    for reader in waiting:
        assert reader.got() is previous and reader.seconds < 10
    assert printed(capsys) == ("", f"gantry: warning: the snapshot was not taken: {failure.__name__}\n")
    later, = readers(keeper, ends, 1)
    taker.call(3).end()
    assert later.got() not in (None, previous)


def test_readers_of_a_failure_do_not_wait_for_the_next_one(taker, ends):
    keeper = keeper_of(taker)
    first, = readers(keeper, ends, 1)
    ends[0].gate = threading.Event()  # it is woken, and goes on only when the next taking is under way
    failed = taker.call(1)
    failed.end(ValueError(PLANTED))
    until(ends[0].is_set)
    second, = readers(keeper, ends, 1)
    taker.call(2)
    ends[0].gate.set()
    assert first.got() is None and second.is_alive()
    failed.thread.join(LONG)  # it prints last: not into the next test
    assert not failed.thread.is_alive()


class NoThread(threading.Thread):
    def start(self):
        raise RuntimeError(PLANTED)


def test_no_thread_to_give_is_a_failure(taker, ends, monkeypatch, capsys):
    keeper = keeper_of(taker)
    with monkeypatch.context() as patch:
        patch.setattr(sk, "Thread", NoThread)
        reader = Reader(keeper)
        assert reader.got() is None and reader.seconds < 10
    assert printed(capsys) == ("", "gantry: warning: the snapshot was not taken: RuntimeError\n")
    assert taker.calls == []
    assert keep_one(keeper, taker, ends) is not None


class Closed:
    def write(self, text):
        raise OSError(PLANTED)

    flush = write


@pytest.mark.parametrize("stream", [None, Closed()], ids=["none", "cannot-be-written"])
def test_a_failure_with_no_standard_error_prints_nothing_anywhere(taker, ends, monkeypatch, capsys, stream):
    kinds = []
    monkeypatch.setattr(threading, "excepthook", lambda args: kinds.append(args.exc_type))
    keeper = keeper_of(taker)
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stderr", stream)
        waiting, = readers(keeper, ends, 1)
        call = taker.call(1)
        call.end(ValueError(PLANTED))
        assert waiting.got() is None
        call.thread.join(LONG)
        assert not call.thread.is_alive()
    assert kinds == [] and capsys.readouterr() == ("", "")
    assert keep_one(keeper, taker, ends) is not None


class Full:
    """A standard error that takes nothing until `go` is set, as a full pipe."""

    def __init__(self):
        self.asked, self.go = threading.Event(), threading.Event()

    def write(self, text):
        self.asked.set()
        assert self.go.wait(60)

    def flush(self):
        pass


@pytest.mark.parametrize("fails", ["take", "thread"])
def test_a_standard_error_that_blocks_holds_up_nobody_else(taker, ends, monkeypatch, fails):
    keeper, full = keeper_of(taker), Full()
    monkeypatch.setattr(sys, "stderr", full)
    try:
        if fails == "take":
            waiting = readers(keeper, ends, 2)
            taker.call(1).end(ValueError(PLANTED))
            printing = taker.call(1).thread
            assert [reader.got() for reader in waiting] == [None, None]
        else:
            with monkeypatch.context() as patch:
                patch.setattr(sk, "Thread", NoThread)
                printing = Reader(keeper)  # it warns itself
                assert full.asked.wait(LONG)
        assert full.asked.wait(LONG) and printing.is_alive()
        assert keep_one(keeper, taker, ends) is not None
    finally:
        full.go.set()
    printing.join(LONG)
    assert not printing.is_alive()


# --- the stop -----------------------------------------------------------------------------


def test_after_the_stop_none_is_taken(clocks, ends):
    calls = []

    def take(stop):
        calls.append(stop)
        until(stop)
        return SimpleNamespace(taken_at=None)  # cut short

    keeper = sk.Keeper(take, wait=LONG, clocks=clocks)
    waiting = readers(keeper, ends, 2)
    assert keeper.stop(LONG) is True
    assert [reader.got() for reader in waiting] == [None, None]
    assert keeper.get(5) is None and len(calls) == 1


def test_a_stop_that_is_not_heeded_says_so(taker, ends):
    keeper = keeper_of(taker, 0.05)
    assert keeper.get(5) is None
    call = taker.call(1)
    assert not call.stop()
    assert keeper.stop(0.05) is False and call.stop()
    call.end()
    assert keeper.stop(LONG) is True
    assert keeper.get(5) is None and len(taker.calls) == 1


def test_a_failure_after_the_stop_prints_nothing(taker, ends, capsys):
    keeper = keeper_of(taker, 0.05)
    assert keeper.get(5) is None
    call = taker.call(1)
    assert keeper.stop(0) is False
    call.end(ValueError(PLANTED))
    call.thread.join(LONG)
    assert not call.thread.is_alive() and capsys.readouterr() == ("", "")


def test_the_stop_keeps_the_whole_one_before_it(taker, clocks, ends):
    keeper = keeper_of(taker)
    kept = keep_one(keeper, taker, ends)
    assert keeper.stop(0) is True
    assert keeper.get(5) is kept
    clocks.go(119)
    assert keeper.get(5) is kept  # still recent, and none newer will come
    clocks.go(1)
    assert keeper.get(5) is None and len(taker.calls) == 1


# --- its age ------------------------------------------------------------------------------

HOUR = 3600
MOVES = {
    "young": (3, 3, True),
    "sleep": (HOUR, HOUR, False),
    "sleep-the-wall-clock-saw-or-set-forward": (3, HOUR, False),
    "set-back-after-an-hour": (HOUR, -HOUR, False),
    "sleep-and-set-back": (HOUR, 3, False),
    "young-and-set-back": (3, -HOUR, True),
    "fractions": (4.2, 4.2, True),  # by taken_at, cut to the second, it is 5.1 s old
}


@pytest.mark.parametrize("row", MOVES)
def test_no_old_snapshot_counts_as_young(taker, clocks, ends, row):
    steady, wall, young = MOVES[row]
    keeper = keeper_of(taker, 0.05)
    first = Reader(keeper)
    taker.call(1).end()
    first.got()
    until(ends[0].is_set)
    kept = keeper.get(5)
    assert kept is not None
    clocks.go(steady, wall)
    if row == "fractions":
        assert clocks.wall - kept.snapshot.taken_at.timestamp() > 5
    assert keeper.get(5) is (kept if young else None)
    if not young:
        taker.call(2)
    assert len(taker.calls) == (1 if young else 2)


def test_the_steady_clock_counts_a_sleep(monkeypatch):
    boot = getattr(time, "CLOCK_BOOTTIME", None)
    if boot is None:
        pytest.skip("this system has no CLOCK_BOOTTIME")
    monkeypatch.setattr(sk, "time", SimpleNamespace(
        CLOCK_BOOTTIME=boot, clock_gettime={boot: 7.5}.__getitem__, monotonic=lambda: 1.5, time=lambda: 9.5))
    assert sk._clocks() == (7.5, 9.5)


def test_the_times():
    assert (sk.WAIT_SECONDS, sk.RECENT_SECONDS) == (2, 120)


# --- the real one -------------------------------------------------------------------------


def test_the_real_one_is_shared_and_stopped(tmp_path, monkeypatch):
    made_up_home(tmp_path, monkeypatch)
    env, beats = hung_claude(tmp_path)

    def take(stop):
        return take_snapshot(["harbor"], machine="gannet", environ={**os.environ, **env}, seconds=60, text=False,
                             stop=stop)

    keeper = sk.Keeper(take, wait=0.05)
    assert keeper.get(5) is None
    wait_for_beats(beats)
    assert keeper.stop(10) is True
    assert_beats_stop(beats)
    assert keeper.get(5) is None
