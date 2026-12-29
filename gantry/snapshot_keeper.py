"""The latest snapshot, kept in memory for many readers (#338).

    Keeper(take, wait=...).get(max_age) -> Kept, or None
    Keeper.stop(seconds) -> whether nothing is being taken any more

`take(stop)` gives a snapshot (gantry.snapshot_writer.take_snapshot) and ends
soon once `stop()` is true. One is taken at a time, and every reader that needs
it waits for the same one. The user is gantry/machine_serve.py.

A `take` that never ends, such as a read from a drive that does not answer,
cannot be ended from here. No other snapshot is taken while it lasts, and once
the kept one is RECENT_SECONDS old, readers get none (docs/machine-service.md).
"""

import sys
import time
from dataclasses import dataclass
from threading import Event, Lock, Thread

from gantry.live_snapshot import Snapshot

# How long a reader waits, and how old a snapshot it may then be given at most (it must be younger).
WAIT_SECONDS, RECENT_SECONDS = 2, 120
# The kind of a failure alone: its message could hold private text.
NOT_TAKEN = "gantry: warning: the snapshot was not taken: {kind}"


@dataclass(frozen=True)
class Kept:
    snapshot: Snapshot  # its time is taken_at
    seconds: float  # how long the taking took
    began: tuple[float, float]  # just before the taking: what _clocks gave


def _clocks() -> tuple[float, float]:
    """(a clock that no clock change moves, the wall clock), in seconds.

    time.monotonic stands still on Linux while the machine sleeps; CLOCK_BOOTTIME does not."""
    boot = getattr(time, "CLOCK_BOOTTIME", None)
    return time.monotonic() if boot is None else time.clock_gettime(boot), time.time()


def warn(text):
    """Print one line on standard error, or nothing when it is absent or closed."""
    stream = sys.stderr
    if stream is None:  # print would take standard output instead
        return
    try:
        print(text, file=stream, flush=True)
    except (OSError, ValueError):
        pass  # nobody can be told


class Keeper:
    """Holds the latest snapshot that no stop cut short, and takes the next one when a reader needs it.

    One that reached its own time limit, such as with a hung `claude`, is kept like any other and
    replaces a fuller one from before: its `not_read` says what is missing.

    The lock guards the three fields below it. It is never held while a snapshot is
    taken, while a reader waits, or while anything is printed."""

    def __init__(self, take, *, wait=WAIT_SECONDS, clocks=_clocks):
        self._take, self._wait, self._clocks = take, wait, clocks
        self._lock = Lock()
        self._kept = None
        self._under_way = None  # the end mark of the taking under way: its own, so its readers wait for no other
        self._stopped = False

    def get(self, max_age) -> Kept | None:
        """The kept snapshot when it is at most `max_age` seconds old. Otherwise one is taken, or the
        one being taken is joined, and after at most `wait` seconds the newest is given, when it is
        less than RECENT_SECONDS old; or None. So who waited may get one older than `max_age`.

        Only when the system has no thread to give can this take longer: the reader then prints the
        warning itself, and waits as long as standard error blocks."""
        failure = None
        with self._lock:
            if self._kept is not None and self._age(self._kept) <= max_age:
                return self._kept
            ended = self._under_way
            if ended is None and not self._stopped:
                ended = Event()
                try:
                    Thread(target=self._run, args=(ended,), name="gantry-snapshot", daemon=True).start()
                    self._under_way = ended  # _run needs the lock to clear it, so it cannot come first
                except Exception as e:  # the system has no thread to give
                    failure, ended = e, None
        if failure is not None:
            warn(NOT_TAKEN.format(kind=type(failure).__name__))
        if ended is not None:
            ended.wait(self._wait)
        with self._lock:
            kept = self._kept
            return kept if kept is not None and self._age(kept) < RECENT_SECONDS else None

    def stop(self, seconds) -> bool:
        """Stop the taking under way and start no other; whether it has ended, within `seconds`.

        What it cut short is not kept; a whole one from before is still given while it is
        recent. It takes a lock, so never call it from a signal handler."""
        with self._lock:
            self._stopped = True
            ended = self._under_way
        return ended is None or ended.wait(seconds)

    def _age(self, kept) -> float:
        """The larger of two readings, so that neither a sleep nor a clock change makes it younger.

        Not from `taken_at`, which is cut to the whole second."""
        return max(now - began for now, began in zip(self._clocks(), kept.began))

    def _run(self, ended):
        """One taking, on a thread of its own, so it goes on when its readers have left."""
        kept = failure = None
        try:
            began = self._clocks()
            snapshot = self._take(lambda: self._stopped)
            kept = Kept(snapshot, self._clocks()[0] - began[0], began)
        except BaseException as e:  # a SystemExit too: nothing above this would name it
            failure = e
        finally:
            with self._lock:
                stopped = self._stopped
                if kept is not None and not stopped:
                    self._kept = kept
                self._under_way = None
            ended.set()
        if failure is not None and not stopped:
            warn(NOT_TAKEN.format(kind=type(failure).__name__))  # last, so a standard error that blocks holds up nobody
