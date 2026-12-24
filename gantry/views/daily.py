"""The daily page, daily.html (#34): the fires first, at phone width, and what could not be confirmed.

daily_value turns a build's fires, its update record and the sites whose WBS.md is newer than devagent's
portfolio JSON into one plain value; the page is drawn from that value alone. "nothing on fire" is said only
in sample mode: outside it a clear build says that the page has not checked its age, until the page can (#330).
docs/daily-screen.md, "The page", states the states, the words and the rules.
"""

from datetime import datetime, timedelta, timezone

from gantry.fires import OK_STATUSES

PAGE = "daily.html"
LINK = ("Daily screen", PAGE)
FIRST_FIRES = 5

HEADLINES = {
    "fires": "{fires}",
    "fires-unconfirmed": "{fires}; cannot confirm the list is complete",
    "cannot-confirm": "cannot confirm: {reason}",
    "unchecked": "cannot confirm: this page has not checked its age",
    "none": "nothing on fire",
}

NO_RECORD = "no data-root update recorded"
RECORD_NOT_READ = "the data-root update record could not be read"
UPDATE_FAILED = "the data-root update failed at step {index} ({program}): {reason}; data last updated {time}"
UPDATE_OLD = "the last data-root update is older than two refresh intervals; data last updated {time}"
RECORD_NO_TIME = "the data-root update record does not say when data was last updated"
RECORD_AFTER_BUILD = "the data-root update record is dated after this build"
NEVER = "never"
# The record's clock and the build's are one machine's: this much is a clock being set, not a wrong record.
AFTER_BUILD = timedelta(minutes=5)
WBS_NEWER = "{site}: WBS.md is newer than devagent's data"

SOURCE_WORDS = {"fires_list": "fires list", "p0_leaf": "P0 leaves", "stuck": "STUCK markers"}
STATUS_WORDS = {"not_read": "{what} not read", "read_with_problems": "{what} read with problems",
                "not_configured": "{what}: not configured"}
OTHER_STATUS = "{what}: {status}"
NO_SOURCES = "fires not read"

STAMP = "built {built}, {data} ({zone})"
DATA_UPDATED, DATA_NEVER = "data updated {time}", "data never updated"
DATA_UNKNOWN = "data update time unknown"

AGE_UNKNOWN, TODAY, UNDER_A_MINUTE = "age unknown", "today", "under a minute"


# --- words ------------------------------------------------------------------------------------


def count(n, noun) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def age_words(age, date_only) -> str:
    """An age in its largest whole unit; a date-only one in days."""
    if age is None:
        return AGE_UNKNOWN
    if date_only and not age.days:
        return TODAY
    for size, unit in ((timedelta(days=1), "day"), (timedelta(hours=1), "hour"), (timedelta(minutes=1), "minute")):
        if age >= size:
            return count(age // size, unit)
    return UNDER_A_MINUTE


def _zone(at) -> str:
    offset = at.strftime("%z")
    return f"UTC{offset[:3]}:{offset[3:5]}"


def _time(at) -> str:
    return f"{at:%Y-%m-%d %H:%M} ({_zone(at)})"


def _source_text(status) -> str:
    """One source and why it was not read, or that it had nothing to read."""
    label = SOURCE_WORDS.get(status.source, status.source)
    what = label if status.site is None else f"{status.site}: {label}"
    if status.status == "absent":
        return f"{label if status.site is None else status.site}: {status.reason or 'nothing to read'}"
    text = STATUS_WORDS.get(status.status, OTHER_STATUS).format(what=what, status=status.status)
    if status.reason and status.status != "not_configured":  # its reason only names the config key
        text += f": {status.reason}"
    return text


# --- the value --------------------------------------------------------------------------------


def _build_time(built_at, local):
    """The build time in the zone every time on the page is shown in: `local`, or the build machine's offset then."""
    here = built_at.astimezone(local)
    return here.astimezone(timezone(here.utcoffset()))


def _last_update(update, built):
    """When data was last updated, in the build time's zone, or None."""
    if update is None or update.record is None or update.record.last_ok_at is None:
        return None
    return datetime.fromisoformat(update.record.last_ok_at).astimezone(built.tzinfo)


def _update_reason(update, built, last) -> str | None:
    """Why the update record does not show fresh data, or None when it does."""
    if update is None or update.status == "missing":
        return NO_RECORD
    if update.status != "ok":
        return RECORD_NOT_READ
    record = update.record
    if not record.ok:
        step = record.failed_step
        return UPDATE_FAILED.format(index=step.index, program=step.program, reason=step.reason,
                                    time=_time(last) if last else NEVER)
    if last is None:
        return RECORD_NO_TIME
    if last - built > AFTER_BUILD:
        return RECORD_AFTER_BUILD
    if built - last > 2 * timedelta(minutes=record.interval_minutes):
        return UPDATE_OLD.format(time=_time(last))
    return None


def _stamp(update, built, last) -> str:
    if last is not None:
        data = DATA_UPDATED.format(time=f"{last:%H:%M}" if last.date() == built.date() else f"{last:%Y-%m-%d %H:%M}")
    elif update is not None and update.record is not None and not update.record.ok:
        data = DATA_NEVER
    else:
        data = DATA_UNKNOWN
    return STAMP.format(built=f"{built:%H:%M}", data=data, zone=_zone(built))


def _source_reasons(report) -> list[str]:
    reasons = [_source_text(one) for one in report.sources if one.status not in OK_STATUSES]
    return reasons if reasons or report.all_read else [NO_SOURCES]


def _headline(fires, reasons, sample) -> tuple[str, str]:
    """(state, text): `fires` and `none` only when nothing stops confirmation."""
    if fires:
        state = "fires-unconfirmed" if reasons else "fires"
    elif reasons:
        state = "cannot-confirm"
    else:
        state = "none" if sample else "unchecked"
    return state, HEADLINES[state].format(fires=count(len(fires), "fire"), reason=reasons[0] if reasons else None)


def _freshness(result, local) -> tuple[dict, list[str]]:
    """(what the page says of its own times, what stops confirmation), outside sample mode. A check that was
    not made raises, so that it never reads as a check that found nothing."""
    if result.built_at is None or result.newer_sites is None:
        raise ValueError("the build time and the sites with a newer WBS.md are required outside sample mode")
    built = _build_time(result.built_at, local)
    last = _last_update(result.update, built)
    reason = _update_reason(result.update, built, last)
    said = {"stamp": _stamp(result.update, built, last), "foot": result.stamp, "built_at": built.isoformat(),
            "interval_minutes": _interval(result)}
    return said, ([] if reason is None else [reason]) + [WBS_NEWER.format(site=site) for site in result.newer_sites]


def _interval(result) -> int:
    record = None if result.update is None else result.update.record
    return result.config.refresh.interval_minutes if record is None else record.interval_minutes


def daily_value(result, *, local=None) -> dict:
    """The page's value, from a BuildResult: plain, so that JSON holds it. `local` is the zone of the times
    shown (None: the build machine's). In sample mode it holds no time of the build and nothing of the update."""
    if result.sample_mode:
        said, reasons = {"stamp": result.stamp, "foot": None, "built_at": None, "interval_minutes": None}, []
    else:
        said, reasons = _freshness(result, local)
    reasons += _source_reasons(result.fires)
    state, headline = _headline(result.fires.fires, reasons, result.sample_mode)
    return {"state": state, "headline": headline, **said, "reasons": reasons}
