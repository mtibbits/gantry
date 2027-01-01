"""Short builders for the daily page's inputs (#34, #296), from tests/fixtures/daily/shapes.json.

A fire, a source and an update record are named by their shape there. A record goes through the real reader,
and the result is a real BuildResult that holds only what the page reads.
"""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import helpers_lanes

from gantry.build import BuildResult
from gantry.do_list import do_value
from gantry.fires import Fire, FireReport, SourceStatus
from gantry.refresh import UpdateRead, parse_update_record
from gantry.roots import Roots
from gantry.views.daily import daily_value, with_do
from gantry.warmup import WarmUp, WarmUpItem

SHAPES = json.loads((Path(__file__).resolve().parent / "fixtures" / "daily" / "shapes.json").read_bytes())
ZONE = timezone(timedelta(hours=1))
BUILT = datetime(2026, 1, 20, 7, 45, tzinfo=ZONE)
STAMP = "built 2026-01-20 06:45 UTC; data as of 2026-01-20; devagent data written 2026-01-20 06:44 UTC"
SAMPLE_STAMP = "sample data as of 2026-01-20"
CLEAR = ("list-read", "p0-read", "p0-absent", "stuck-read")  # sources that stop nothing
RECORD = {"record_version": 1, "attempted_at": "2026-01-20T07:44:00+01:00", "ok": True, "steps_run": 2,
          "failed_step": None, "last_ok_at": None, "interval_minutes": 15, "last_build": None}

# What the page's script says in doubt (#330): typed here once, for the page's tests and for the document's.
STALE_REASON, BEHIND_REASON = "page is stale", "device clock is behind"
STALE_BANNER = "this page is stale: built {time}, {minutes} minutes ago; the refresh job may have stopped"
UNREADABLE_BANNER = ("this page is stale: its build time or refresh interval cannot be read; "
                     "the refresh job may have stopped")
BEHIND_BANNER = "this page's age cannot be checked: this device's clock is behind the time the page was built"
DAMAGED_REASON = "this page's own data cannot be read"  # the Do list's attributes (#296)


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
    """What the reader gives for a record of this shape; `missing` is no record."""
    if shape == "missing":
        return UpdateRead("missing", None, "no update.json yet")
    return parse_update_record(json.dumps({**RECORD, **SHAPES["updates"][shape], **changes}).encode("utf-8"))


def warm_item(**changes):
    """One task of the warm-up list (#33)."""
    return WarmUpItem(**{
        "site": "harbor", "leaf_key": "Issue-8", "issue": "Issue-8", "title": "Mend the net", "estimate_text": "2-4 h",
        "blocks": ((1, 2.0),), "continues": None,
        "context": ("next: step 2 draft (not started)", "no plan yet"), **changes})


def warm_up(*items, day=date(2026, 1, 20), status="planned", reason=None):
    return WarmUp(day, status, reason, items)


def result(fires=(), sources=CLEAR, record="fresh", newer=(), *, sample=False, interval=15, pages=("harbor",),
           parked=None, no_leaf=None, built=BUILT, warm=warm_up(warm_item())):
    """A BuildResult with these shapes; `fires` and `record` also take values already made,
    and `record` None, for no [refresh] dir."""
    fires = tuple(fire(one) if isinstance(one, str) else one for one in fires)
    report = FireReport(fires, tuple(source(one) for one in sources), parked or {}, no_leaf or {})
    config = SimpleNamespace(refresh=SimpleNamespace(interval_minutes=interval))
    return BuildResult(config, (), (), {}, {name: "" for name in pages}, (), SAMPLE_STAMP if sample else STAMP, None,
                       fires=report, sample_mode=sample, built_at=built, newer_sites=newer,
                       update=update(record) if isinstance(record, str) else record, warm_up=warm)


def value(*args, **parts):
    return daily_value(result(*args, **parts), local=ZONE)


def value_with_do(inputs, fires=(), *, roots=Roots(()), limit=120, **parts):
    """The page's value with the Do list of these lane inputs, built at their own reference time."""
    now = helpers_lanes.NOW
    parts.setdefault("record", update("fresh", last_ok_at=(now - timedelta(minutes=1)).isoformat()))
    made = result(fires, **{"built": now, **parts})
    page = daily_value(made, local=ZONE)
    do = do_value(inputs, roots=roots, pages=made.pages, fires=bool(page["fires"]), reasons=page["reasons"],
                  limit=limit, sample=made.sample_mode)
    return with_do(page, do, made.fires.fires, roots)


# What `seen` gives for a fresh page of a clear build.
CONFIRMED = ("none", "nothing on fire", "", [])


def seen(page):
    """(state, headline, banner, reasons) as a page open in the page-script harness shows them (#330)."""
    (head,), (banner,) = page.query("h1"), page.query("#banner")
    return head.attrs["data-state"], head.text, banner.text, [one.text for one in page.query("#reasons > li")]


def show_again(page):
    """Hide and show: the page checks itself at this very instant, and no timer runs."""
    page.set_visible(False)
    page.set_visible(True)


def moments(page):
    """Three times to look at an open page: now, ten minutes later, and when it is shown again."""
    yield
    page.advance(10 * 60)
    yield
    show_again(page)
    yield
