"""The daily page (#34): gantry/views/daily.py, drawn from a build's fires, update record and newer sites.

docs/daily-screen.md, "The page", states the states and the words.
"""

from datetime import timedelta

import helpers_daily as h
import pytest

from gantry import fires, refresh
from gantry.views import daily as view

UNREAD_RECORD = "the data-root update record could not be read"
NO_RECORD = "no data-root update recorded"
FAILED_AT = "2026-01-20 06:44 (UTC+01:00)"

# --- the states -------------------------------------------------------------------------------

# One row for each thing that stops confirmation: (what is not clear, the reason).
UPDATE_ROWS = {
    "no refresh dir": (None, NO_RECORD),
    "missing": ("missing", NO_RECORD),
    "unreadable": ("unreadable", UNREAD_RECORD),
    "unknown version": ("unknown-version", UNREAD_RECORD),
    "failed": ("failed", f"the data-root update failed at step 2 (git): exit 128; data last updated {FAILED_AT}"),
    "failed, never updated": ("failed-never",
                              "the data-root update failed at step 1 (git): timed out; data last updated never"),
    "old": ("old", "the last data-root update is older than two refresh intervals; "
                   "data last updated 2026-01-20 06:00 (UTC+01:00)"),
    "no last_ok_at": ("no-last-ok", "the data-root update record does not say when data was last updated"),
    "after the build": ("after-the-build", "the data-root update record is dated after this build"),
}
SOURCE_ROWS = {
    "list-not-configured": "fires list: not configured",
    "list-not-read": "fires list not read: fires_list: not valid UTF-8",
    "list-problems": "fires list read with problems: fires list report entries: 2",
    "p0-not-read": "quarry: P0 leaves not read: WBS.md is not valid UTF-8",
    "p0-problems": "harbor: P0 leaves read with problems: WBS.md lines not read as leaves: 1",
    "p0-no-reason": "quarry: P0 leaves not read",
    "p0-no-site": "P0 leaves not read: source failed: KeyError",
    "stuck-not-read": "quarry: STUCK markers not read: records not read",
    "stuck-no-site": "STUCK markers not read: source failed: KeyError",
    "fires-step": "fires not read: fires step failed: ValueError",
    "another-source": "harbor: tides not read: no table",
}
ROWS = {
    **{f"update {name}": ({"record": shape}, [reason]) for name, (shape, reason) in UPDATE_ROWS.items()},
    **{name: ({"sources": (*h.CLEAR, name)}, [reason]) for name, reason in SOURCE_ROWS.items()},
    "newer WBS.md": ({"newer": ("harbor",)}, ["harbor: WBS.md is newer than devagent's data"]),
    "no source at all": ({"sources": ()}, ["fires not read"]),
    "a status not known": ({"sources": (*h.CLEAR, ("stuck", "harbor", "half_read", "a reason"))},
                           ["harbor: STUCK markers: half_read: a reason"]),
}
THREE = ("listed", "p0", "stuck")


@pytest.mark.verifies("gantry:FR-10")
@pytest.mark.parametrize("parts, reasons", [({}, []), *ROWS.values()], ids=["clear", *ROWS])
def test_headline_states(parts, reasons):
    three, one, none = (h.value(fires, **parts) for fires in (THREE, THREE[:1], ()))
    assert three["reasons"] == one["reasons"] == none["reasons"] == reasons
    got = [(v["state"], v["headline"]) for v in (three, one, none)]
    if reasons:
        assert got == [("fires-unconfirmed", "3 fires; cannot confirm the list is complete"),
                       ("fires-unconfirmed", "1 fire; cannot confirm the list is complete"),
                       ("cannot-confirm", f"cannot confirm: {reasons[0]}")]
    else:
        assert got == [("fires", "3 fires"), ("fires", "1 fire"),
                       ("unchecked", "cannot confirm: this page has not checked its age")]


def test_every_status_has_a_row():
    named = {h.source(name).status for name in (*h.CLEAR, *SOURCE_ROWS)}
    assert named == set(fires.STATUSES)
    assert {h.update(shape).status for shape, _ in UPDATE_ROWS.values() if shape} == set(refresh.READ_STATUSES)


def test_sample_mode_ignores_the_update_record():
    """In sample mode a clear build says "nothing on fire"; a source not read still stops it."""
    for record in (None, "missing", "failed", "fresh"):
        got = h.value(record=record, sample=True)
        assert (got["state"], got["headline"], got["reasons"]) == ("none", "nothing on fire", [])
        assert got["stamp"] == h.SAMPLE_STAMP
        assert [got[key] for key in ("built_at", "interval_minutes", "foot")] == [None, None, None]
    got = h.value(sources=("p0-not-read",), record=None, sample=True)
    assert (got["state"], got["reasons"]) == ("cannot-confirm", [SOURCE_ROWS["p0-not-read"]])


def test_reasons_in_order():
    """The update record, the sites with a newer WBS.md as given, then the sources in the collector's order."""
    names = ("list-problems", "p0-not-read", "p0-read", "stuck-not-read")
    got = h.value(sources=names, record="failed", newer=("quarry", "harbor"))
    assert got["reasons"] == [
        UPDATE_ROWS["failed"][1], "quarry: WBS.md is newer than devagent's data",
        "harbor: WBS.md is newer than devagent's data",
        *(SOURCE_ROWS[name] for name in names if name in SOURCE_ROWS)]
    assert got["headline"] == f"cannot confirm: {UPDATE_ROWS['failed'][1]}"


def test_update_age_boundary():
    """Fresh up to two intervals, the record's own; and up to five minutes after the build."""
    def state(age, **parts):
        at = (h.BUILT - age).isoformat()
        return h.value(record=h.update("fresh", last_ok_at=at, interval_minutes=20), **parts)["state"]

    second = timedelta(seconds=1)
    assert state(timedelta(minutes=40), interval=1) == "unchecked"
    assert state(timedelta(minutes=40) + second, interval=1000) == "cannot-confirm"
    assert state(timedelta(minutes=-5)) == "unchecked"
    assert state(timedelta(minutes=-5) - second) == "cannot-confirm"


@pytest.mark.parametrize("parts", ({"newer": None}, {"built": None}))
def test_a_check_that_was_not_made_raises(parts):
    """Outside sample mode only: the build then writes the fallback page."""
    with pytest.raises(ValueError):
        h.value(**parts)
    assert h.value(sample=True, **parts)["state"] == "none"


def test_what_the_page_carries():
    assert h.value(record="fresh", interval=30)["interval_minutes"] == 15  # the record's
    assert h.value(record="missing", interval=30)["interval_minutes"] == 30
    got = h.value(record=None)
    assert (got["built_at"], got["foot"]) == ("2026-01-20T07:45:00+01:00", h.STAMP)


# --- the words of a time ----------------------------------------------------------------------


@pytest.mark.parametrize("age, date_only, words", [
    (timedelta(0), True, "today"), (timedelta(hours=23), True, "today"), (timedelta(days=1), True, "1 day"),
    (timedelta(days=3, hours=5), True, "3 days"),
    (timedelta(0), False, "under a minute"), (timedelta(seconds=59), False, "under a minute"),
    (timedelta(minutes=1), False, "1 minute"), (timedelta(minutes=40, seconds=59), False, "40 minutes"),
    (timedelta(hours=1), False, "1 hour"), (timedelta(hours=5), False, "5 hours"),
    (timedelta(hours=24), False, "1 day"), (timedelta(days=3), False, "3 days"),
    (None, False, "age unknown"), (None, True, "age unknown"),
])
def test_age_words(age, date_only, words):
    assert view.age_words(age, date_only) == words


@pytest.mark.parametrize("record, words", [
    ("fresh", "built 07:45, data updated 07:44 (UTC+01:00)"),
    ("earlier-day", "built 07:45, data updated 2026-01-19 07:44 (UTC+01:00)"),
    ("failed", "built 07:45, data updated 06:44 (UTC+01:00)"),
    ("failed-never", "built 07:45, data never updated (UTC+01:00)"),
    *((name, "built 07:45, data update time unknown (UTC+01:00)")
      for name in (None, "missing", "unreadable", "unknown-version", "no-last-ok")),
])
def test_stamp_line(record, words):
    assert h.value(record=record)["stamp"] == words
