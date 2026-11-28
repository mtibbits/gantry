"""Effort and attention from devagent's actuals (#25): what the strategic page
derives from the actuals part of devagent's portfolio JSON
(gantry.portfolio_json's ActualsInput). docs/strategic-page.md states the rules.

So far: the day an event row counts on, the whole-day effort window, and an
issue's last work date and finish date.

Nothing here reads a file or the clock: the as-of date is passed. Nothing
here renders.
"""

import re
from datetime import date

from gantry.portfolio_file import DEFAULTS

# The start of an event's `at` that names its day (used with match): YYYY-MM-DD in ASCII digits, then the
# end of the text, a `T` or a space.
DATE_RE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})(?:[T ]|\Z)")
# The events that say nothing of when an issue was worked. The vocabulary is open: any other word is work.
NOT_WORK = ("opened", "log")
# The events that finish an issue, the one that wins first.
FINISH_EVENTS = ("closed", "mr_merged")
# The portfolio file's key for the effort window, in weeks.
WINDOW_KEY = "thresholds.effort_window_weeks"


def event_date(at) -> date | None:
    """The day an event row counts on: the first ten characters of `at`, when they are a real YYYY-MM-DD
    and `at` ends there or goes on with `T` or a space. None for any other `at`: its row is ignored.

    No zone is converted: a tracker row keeps its own offset's date, a checklist row its date as written.
    """
    found = DATE_RE.match(at)
    if found is None:
        return None
    try:
        # Never date.fromisoformat, which takes other shapes.
        return date(*(int(part) for part in found.groups()))
    except ValueError:
        return None


def _dated(events, as_of) -> list[tuple[date, str]]:
    """(day, event) for each row of `events` whose day (event_date) is on or before `as_of`."""
    out = []
    for row in events:
        day = event_date(row.at)
        if day is not None and day <= as_of:
            out.append((day, row.event))
    return out


def last_work_date(events, as_of) -> date | None:
    """The latest day, on or before `as_of`, of a row of `events` (an issue's EventRows) that is work:
    any event but `opened` and `log`. None when no row is."""
    return max((day for day, event in _dated(events, as_of) if event not in NOT_WORK), default=None)


def finish_date(events, as_of) -> date | None:
    """The day an issue finished, as of `as_of`: its latest `closed` row on or before that date, else
    its latest `mr_merged` one. None when it has neither."""
    dated = _dated(events, as_of)
    for finish in FINISH_EVENTS:
        days = [day for day, event in dated if event == finish]
        if days:
            return max(days)
    return None


def in_window(day, as_of, weeks) -> bool:
    """Whether `day` is one of the 7 x `weeks` whole days that end on `as_of`. No date is computed
    from `weeks`, which has no upper bound."""
    return 0 <= (as_of - day).days <= 7 * weeks - 1


def window_weeks(portfolio) -> int:
    """The effort window in weeks: the portfolio file's [thresholds] value, else the default (as with
    no portfolio file, or settings that were not read)."""
    given = portfolio.thresholds.effort_window_weeks if portfolio is not None else None
    return given if given is not None else DEFAULTS[WINDOW_KEY]
