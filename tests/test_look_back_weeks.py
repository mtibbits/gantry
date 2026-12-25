"""Which weeks a build writes a look-back page for (#300): gantry.look_back's last_weeks and reference_time.

A week's start is a local day and time. It is turned into an instant once, and every comparison is of
instants, so a clock change moves no week's edge off the configured hour.
"""

from datetime import date, datetime, time, timedelta, timezone

import pytest

from gantry.config import WeekStart
from gantry.look_back import last_weeks, reference_time
from test_look_back import Eastern
from test_look_back_page import Folding

UTC = timezone.utc
MONDAY, FRIDAY, SUNDAY = WeekStart(0, time(0, 0)), WeekStart(4, time(9, 0)), WeekStart(6, time(1, 30))
PLUS_9 = timezone(timedelta(hours=9))
HOUR = timedelta(hours=1)


def utc(*parts):
    return datetime(*parts, tzinfo=UTC)


def touching(weeks):
    """Newest first: each week ends where the newer one starts."""
    return all(older.end == newer.start for newer, older in zip(weeks, weeks[1:]))


def test_last_weeks_count_back():
    weeks = last_weeks(MONDAY, 4, utc(2026, 1, 20, 12), UTC)
    assert [week.opens for week in weeks] == [datetime(2026, 1, 19), datetime(2026, 1, 12), datetime(2026, 1, 5),
                                              datetime(2025, 12, 29), datetime(2025, 12, 22)]
    assert [week.start for week in weeks] == [week.opens.replace(tzinfo=UTC) for week in weeks]
    assert touching(weeks) and weeks[0].end == utc(2026, 1, 26)
    assert [week.open for week in weeks] == [True, False, False, False, False]


def test_count_is_the_weeks_before_the_one_in_progress():
    assert len(last_weeks(MONDAY, 1, utc(2026, 1, 20), UTC)) == 2
    assert len(last_weeks(MONDAY, 26, utc(2026, 1, 20), UTC)) == 27


def test_a_fixed_offset_moves_the_instants_not_the_opening_times():
    weeks = last_weeks(MONDAY, 1, utc(2026, 1, 20, 12), PLUS_9)
    assert [week.opens for week in weeks] == [datetime(2026, 1, 19), datetime(2026, 1, 12)]
    assert weeks[0].start == utc(2026, 1, 18, 15) and weeks[1].start == utc(2026, 1, 11, 15)


@pytest.mark.parametrize("week_start", [FRIDAY, MONDAY])
@pytest.mark.parametrize("reference, hours", [((2026, 11, 10), 169), ((2026, 3, 17), 167)])
def test_week_across_a_clock_change(week_start, reference, hours):
    """The second acceptance criterion's arithmetic: the week across a clock change starts and ends at the
    configured day and hour, so it is an hour longer or shorter than 168."""
    zone = Eastern()
    weeks = last_weeks(week_start, 3, utc(*reference, 12), zone)
    assert touching(weeks)
    for week in weeks:
        for edge in (week.start, week.end):
            local = edge.astimezone(zone)
            assert (local.weekday(), local.time()) == (week_start.weekday, week_start.at)
    lengths = [(week.end - week.start) / HOUR for week in weeks]
    assert sorted(lengths) == sorted([168.0, 168.0, 168.0, float(hours)])


def test_the_week_in_progress():
    """The week in progress is the one whose start is strictly before the reference, so none has no length."""
    before, exact, after = (last_weeks(FRIDAY, 1, utc(2026, 1, 23, 9) + timedelta(minutes=minutes), UTC)
                            for minutes in (-1, 0, 1))
    assert before[0].opens == exact[0].opens == datetime(2026, 1, 16, 9)
    assert before[0].open and not exact[0].open and exact[0].end == utc(2026, 1, 23, 9)
    assert after[0].opens == datetime(2026, 1, 23, 9) and after[0].open and after[0].start < utc(2026, 1, 23, 9, 1)


def test_a_start_in_an_hour_that_comes_twice():
    # The clock goes back at 06:00Z on 2026-11-01: 01:30 comes at 05:30Z and again at 06:30Z.
    zone = Folding()
    second_ten_past = utc(2026, 11, 1, 6, 10)  # 01:10 the second time: its wall clock is before 01:30
    weeks = last_weeks(SUNDAY, 1, second_ten_past, zone)
    assert weeks[0].opens == datetime(2026, 11, 1, 1, 30) and weeks[0].start == utc(2026, 11, 1, 5, 30)
    assert touching(weeks) and weeks[0].open


def test_a_start_the_clock_skips():
    # 02:30 on 2026-03-08 is not on the clock in this zone. The week still opens then by name.
    zone = Eastern()
    weeks = last_weeks(WeekStart(6, time(2, 30)), 2, utc(2026, 3, 10, 12), zone)
    assert [week.opens for week in weeks] == [datetime(2026, 3, 8, 2, 30), datetime(2026, 3, 1, 2, 30),
                                              datetime(2026, 2, 22, 2, 30)]
    assert touching(weeks) and all(week.start < week.end for week in weeks)
    assert abs(weeks[0].start - utc(2026, 3, 8, 7)) <= HOUR  # within the hour of the change


def test_reference_time():
    now = utc(2026, 1, 20, 12, 34)
    assert reference_time(None, now, UTC) is now
    assert reference_time(date(2026, 1, 20), now, UTC) == utc(2026, 1, 21)
    assert reference_time(date(2026, 1, 20), now, PLUS_9) == utc(2026, 1, 20, 15)
    assert reference_time(date(2026, 3, 7), now, Eastern()) == utc(2026, 3, 8, 5)
    assert reference_time(date(2026, 3, 8), now, Eastern()) == utc(2026, 3, 9, 4)


def test_a_pinned_last_day_of_a_week_gives_that_week_finished():
    reference = reference_time(date(2026, 1, 18), utc(2026, 6, 1), UTC)  # a Sunday
    weeks = last_weeks(MONDAY, 1, reference, UTC)
    assert weeks[0].opens == datetime(2026, 1, 12) and weeks[0].end == reference and not weeks[0].open


def test_times_need_a_zone():
    with pytest.raises(ValueError):
        last_weeks(MONDAY, 1, datetime(2026, 1, 20), UTC)


@pytest.mark.parametrize("as_of", [date(9999, 12, 31), date(1, 1, 2)])
def test_a_date_at_the_edge_of_the_calendar_raises(as_of):
    with pytest.raises((OverflowError, ValueError)):
        last_weeks(MONDAY, 4, reference_time(as_of, utc(2026, 1, 1), UTC), UTC)


@pytest.mark.parametrize("as_of", [date(9999, 12, 31), date(1, 1, 2), date(1960, 1, 4)])
def test_the_machine_zone_raises_or_answers(as_of):
    """With no zone the machine's C library decides: Windows raises OSError outside about 1970 to 3001.
    Whatever it does, nothing but these three types leaves, and an answer is whole."""
    try:
        weeks = last_weeks(MONDAY, 4, reference_time(as_of, utc(2026, 1, 1), None), None)
    except (OverflowError, ValueError, OSError):
        return
    assert len(weeks) == 5 and touching(weeks)
