"""Short builders for the daily page's inputs (#34), from tests/fixtures/daily/shapes.json.

A fire, a source and an update record are named by their shape there. A record goes through the real reader,
and the result is a real BuildResult that holds only what the page reads.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from gantry.build import BuildResult
from gantry.fires import Fire, FireReport, SourceStatus
from gantry.refresh import UpdateRead, parse_update_record
from gantry.views.daily import daily_value

SHAPES = json.loads((Path(__file__).resolve().parent / "fixtures" / "daily" / "shapes.json").read_bytes())
ZONE = timezone(timedelta(hours=1))
BUILT = datetime(2026, 1, 20, 7, 45, tzinfo=ZONE)
STAMP = "built 2026-01-20 06:45 UTC; data as of 2026-01-20; devagent data written 2026-01-20 06:44 UTC"
SAMPLE_STAMP = "sample data as of 2026-01-20"
CLEAR = ("list-read", "p0-read", "p0-absent", "stuck-read")  # sources that stop nothing
RECORD = {"record_version": 1, "attempted_at": "2026-01-20T07:44:00+01:00", "ok": True, "steps_run": 2,
          "failed_step": None, "last_ok_at": None, "interval_minutes": 15, "last_build": None}


def fire(shape, **changes):
    values = {**SHAPES["fires"][shape], **changes}
    age = values.pop("age", None)
    if age is not None:
        age = timedelta(*age)
        values.update(age=age, since=BUILT - age)
    return Fire(**{key: tuple(one) if isinstance(one, list) else one for key, one in values.items()})


def source(shape):
    return SourceStatus(*(SHAPES["sources"][shape] if isinstance(shape, str) else shape))


def update(shape, **changes):
    """What the reader gives for a record of this shape; `missing` is no record, None no [refresh] dir."""
    if shape is None:
        return None
    if shape == "missing":
        return UpdateRead("missing", None, "no update.json yet")
    return parse_update_record(json.dumps({**RECORD, **SHAPES["updates"][shape], **changes}).encode("utf-8"))


def result(fires=(), sources=CLEAR, record="fresh", newer=(), *, sample=False, interval=15, pages=("harbor",),
           parked=None, no_leaf=None, built=BUILT):
    """A BuildResult with these shapes; `fires` and `record` also take values already made."""
    fires = tuple(fire(one) if isinstance(one, str) else one for one in fires)
    report = FireReport(fires, tuple(source(one) for one in sources), parked or {}, no_leaf or {})
    config = SimpleNamespace(refresh=SimpleNamespace(dir=None, interval_minutes=interval))
    return BuildResult(config, (), (), {}, {name: "" for name in pages}, (), SAMPLE_STAMP if sample else STAMP, None,
                       fires=report, sample_mode=sample, built_at=built, newer_sites=newer,
                       update=update(record) if record is None or isinstance(record, str) else record)


def value(*args, **parts):
    return daily_value(result(*args, **parts), local=ZONE)
