"""The lane board drawn on request, for `gantry serve` with [serve] live_pages (#290).

    LiveBoard(config, roots, fetch).page(read) -> bytes, or None when the last build has no lane board

`read(name)` gives a file of one build, or None. The built page and the live data file are both read before the
machines are asked, so a new build that comes in the middle cannot mix with the old one. `fetch` is the
gantry.live_fetch module: only gantry/serve.py may import it, and hands it over.

Readers share one drawing. Whoever comes first draws while the others wait, and a drawn page is then kept for
KEEP_SECONDS. A drawing that fails gives the page of the last build with one of REASONS: it goes to the readers who
waited for that drawing and is not kept, so the next request draws again.
"""

import sys
import threading
import time
from datetime import datetime, timezone

from gantry import lane_board, live_data, live_snapshot, machine_health
from gantry.fires import fire_reference
from gantry.views import lanes, nav

# How long a drawn page is given to every reader, counted from the end of its drawing. It covers the question of the
# page's own script and the reload that follows it.
KEEP_SECONDS = 5

NO_DATA = "the last build wrote no data for it"
BAD_DATA = "the data of the last build cannot be read"
OTHER_VERSION = "the data of the last build is from another version of Gantry, and the server needs a restart"
OTHER_MACHINES = "the configured machines have changed, and the server needs a restart"
FAILED = "an error stopped the drawing"
REASONS = (NO_DATA, BAD_DATA, OTHER_VERSION, OTHER_MACHINES, FAILED)

COPY_LINE = "The live version could not be drawn: {reason}. This is the page of the last build."
READ_LINE = "Live data read {at}. "
UPDATED = "Planning data last updated {at}."
NOT_KNOWN = "Planning data read by the last build {at}; when it was last updated is not known."
# On stderr. It quotes no message: that may hold a path or a file's text.
SAID = "gantry: " + lanes.PAGE + " could not be drawn live: {type} at {place}"


class _NoDrawing(Exception):
    """The data of the last build cannot be drawn, for `reason`."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _monotonic() -> float:
    return time.monotonic()


def _say(text):
    try:
        print(text, file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass  # a server whose stderr is gone still answers


def _shown(at) -> str:
    return f"{at.astimezone(timezone.utc):%Y-%m-%d %H:%M:%S} UTC"


def _place(error) -> str:
    """The line of Gantry's own code that the error passed last."""
    place, step = "an unknown place", error.__traceback__
    while step is not None:
        module = step.tb_frame.f_globals.get("__name__", "")
        if module.startswith("gantry."):
            place = f"{module}:{step.tb_lineno}"
        step = step.tb_next
    return place


class LiveBoard:
    """One server's lane board. Safe to use from many threads."""

    def __init__(self, config, roots, fetch, *, said=_say):
        self._config, self._roots, self._fetch, self._say = config, roots, fetch, said
        self._last, self._started = fetch.LastSnapshots(), _now()
        self._lock = threading.Lock()  # held over a whole drawing
        self._finished = 0  # how many drawings have ended
        self._kept, self._until = None, 0.0  # the drawn page, and until when it is given
        self._copy = None  # what the last drawing gave, when it failed
        self._last_said = None

    def page(self, read) -> bytes | None:
        finished = self._finished
        with self._lock:
            if self._kept is not None and _monotonic() < self._until:
                return self._kept
            if self._copy is not None and self._finished != finished:
                return self._copy  # the drawing this reader waited for
            self._kept = self._copy = None
            built = read(lanes.PAGE)
            if built is None:
                return None
            try:
                self._kept = self._drawn(read)
                self._until, self._last_said = _monotonic() + KEEP_SECONDS, None
            except _NoDrawing as e:
                self._copy = _copy(built, e.reason)
            except Exception as e:  # whatever it is, the reader gets a page
                self._tell(e)
                self._copy = _copy(built, FAILED)
            self._finished += 1
            return self._kept or self._copy

    def _tell(self, error):
        """Say it once, and not again until a page is drawn or something else goes wrong."""
        text = SAID.format(type=type(error).__name__, place=_place(error))
        if text != self._last_said:
            self._last_said = text
            self._say(text)

    def _drawn(self, read) -> bytes:
        config, data = self._config, self._planned(read)
        answers, health_answers = self._ask()
        now = _now()  # after both ended, so that a snapshot made meanwhile is not ahead of it
        reference, planning = fire_reference(config, now), data.planning
        machines = live_snapshot.read_machines(config, self._roots, planning.sites, reference, answers=answers)
        last = self._last.keep(machines)
        inputs = lane_board.lane_inputs(planning, config, self._roots, reference, machines,
                                        health_answers=health_answers, last_read=last.read,
                                        last_with_sessions=last.with_sessions, heard_since=self._started)
        value = lane_board.lane_value(inputs, roots=self._roots, stamp=data.stamp, sample=data.sample,
                                      limit=config.live.max_age_seconds, pages=data.pages)
        page = nav.place(lanes.render_lanes(value), data.views, lanes.PAGE, data.look_back, data.links)
        planned = (NOT_KNOWN.format(at=_shown(planning.records.taken_at)) if data.updated is None
                   else UPDATED.format(at=_shown(data.updated)))
        return lanes.with_live_line(page, lanes.DRAWN, READ_LINE.format(at=_shown(now)) + planned).encode("utf-8")

    def _planned(self, read) -> live_data.LiveData:
        """The planning side, from the build's data file."""
        raw = read(live_data.FILE)
        if raw is None:
            raise _NoDrawing(NO_DATA)
        try:
            data = live_data.from_bytes(raw)
        except live_data.UnknownVersion:
            raise _NoDrawing(OTHER_VERSION) from None
        except Exception:
            raise _NoDrawing(BAD_DATA) from None
        if data.machines != tuple(self._config.machines):
            raise _NoDrawing(OTHER_MACHINES)
        return data

    def _ask(self) -> tuple[dict, dict]:
        """What the machines answer and what Prometheus answers about them, asked at the same time. Each ends by a
        deadline of its own, [live] fetch_timeout_seconds."""
        answered, failed = [], []

        def ask():
            try:
                answered.append(machine_health.ask(self._config, self._fetch))
            except BaseException as e:  # raised again below, in the thread that draws
                failed.append(e)

        helper = threading.Thread(target=ask, daemon=True)
        helper.start()
        try:
            answers = self._fetch.fetch_machines(self._config)
        finally:
            helper.join()
        if failed:
            raise failed[0]
        return answers, answered[0]


def _copy(built, reason) -> bytes:
    """The page of the last build with the reason. One that has no place for it, such as a page that another version
    of Gantry built, stays as it is."""
    try:
        return lanes.with_live_line(built.decode("utf-8"), lanes.COPY, COPY_LINE.format(reason=reason)).encode("utf-8")
    except ValueError:
        return built
