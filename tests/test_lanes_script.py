"""The lane board's script (#288): gantry/static/lanes.js, run in jsdom on a controlled clock.

It writes each snapshot's age and shows the words that Python wrote for a snapshot that got old. It builds nothing.
"""

from contextlib import contextmanager
from datetime import timedelta

import helpers_lanes as h
import pytest
from page_safety import HOSTILE
from page_script.harness import Planted, open_page
from test_lane_board import value
from test_lanes_page import AT, LONG_AT, SESSIONS_UNREAD, planted
from test_worksite_page import write

from gantry.views import lanes as view

LIMIT = 120  # what test_lane_board's value() gives
OLD_AT = h.TAKEN + timedelta(seconds=LIMIT)  # the last instant at which h.TAKEN is current

pytestmark = pytest.mark.verifies("gantry:FR-35")


def live(*args, **parts):
    return {**value(*args, **parts), "sample": False}


@contextmanager
def opened(tmp_path, got, clock):
    with open_page(write(tmp_path, view.render_lanes(got)), clock=clock) as page:
        yield page


def shown(page, lane):
    """(the state word shown, whether "next" is shown, whether its own machine's line is shown)."""
    at = f"#lane-{lane} "
    (word,) = page.query(at + ".now:not(.gone) .word, " + at + ".late:not(.gone) .word")
    return (word.text, bool(page.query(at + ".next:not(.gone)")), bool(page.query(at + ".own-late:not(.gone)")))


def line(page, n=0):
    return page.query(f"#machine-{n}")[0].text


def two_lanes():
    """A lane on gannet, whose snapshot is recent, and one on tern, whose snapshot is old."""
    return live([h.lane(6), h.lane(7, machine="tern", title="far")], h.read("gannet"), h.old("tern"))


def test_a_snapshot_becomes_old_while_the_page_is_open(tmp_path):
    with opened(tmp_path, two_lanes(), h.TAKEN + timedelta(seconds=40)) as page:
        assert line(page) == f"gannet: snapshot taken {AT}, 40 seconds ago"
        page.advance(LIMIT - 40)
        assert (shown(page, 0), shown(page, 1)) == (("idle", True, False), ("unknown", False, False))
        assert line(page) == f"gannet: snapshot taken {AT}, 2 minutes ago"
        page.advance(1)
        assert (shown(page, 0), shown(page, 1)) == (("unknown", False, False), ("unknown", False, False))
        assert line(page) == f"gannet: snapshot taken {AT}, 2 minutes ago, now old"
        assert line(page, 1) == f"tern: old snapshot, taken {LONG_AT}, 9 hours ago"
        assert page.query("#lane-0 .late .more")[0].text == (
            "Before that: idle: no session is working, and Issue-6 could start")
        assert not page.query("#lane-1 .now.gone")


def test_one_of_two_machines_goes_late(tmp_path):
    machines = [h.read("gannet", h.record(6, stuck=h.QUESTION)),
                h.read("plover", h.session("working", 6), taken_at=h.NOW)]
    got = live(h.lane(6), *machines)
    assert got["lanes"][0]["rests_on"] == ["gannet", "plover"]
    with opened(tmp_path, got, OLD_AT) as page:
        assert shown(page, 0)[0] == "needs you"
        page.advance(1)
        assert shown(page, 0)[0] == "unknown"
        assert page.query("#lane-0 .late .why")[0].text == (
            "unknown a snapshot that the state rests on is no longer current: gannet, plover")
        assert line(page, 1).endswith(", 61 seconds ago")


def test_own_machine_late_state_from_another(tmp_path):
    got = live(h.lane(6), h.read("gannet", not_read=[SESSIONS_UNREAD]),
               h.read("plover", h.session("working", 6), taken_at=h.NOW))
    assert got["lanes"][0]["rests_on"] == ["plover"]
    with opened(tmp_path, got, OLD_AT) as page:
        assert shown(page, 0) == ("working", False, False)
        page.advance(1)
        assert shown(page, 0) == ("working", False, True)


def test_own_machine_late_hides_the_next_issue(tmp_path):
    got = live(h.lane(6, 7), h.read("gannet"), h.read("plover", h.session("needs_operator", 6), taken_at=h.NOW))
    assert (got["lanes"][0]["rests_on"], got["lanes"][0]["next"]["issue"]) == (["plover"], "Issue-7")
    with opened(tmp_path, got, OLD_AT) as page:
        assert shown(page, 0) == ("needs you", True, False)
        page.advance(1)
        assert shown(page, 0) == ("needs you", False, True)


def test_a_new_clock_reading_can_bring_it_back(tmp_path):
    with opened(tmp_path, two_lanes(), OLD_AT + timedelta(hours=1)) as page:
        assert shown(page, 0) == ("unknown", False, False)
        page.set_clock(h.TAKEN)
        page.advance(1)
        assert shown(page, 0) == ("idle", True, False)
        assert line(page) == f"gannet: snapshot taken {AT}, 1 second ago"


def test_a_snapshot_ahead_of_the_clock(tmp_path):
    with opened(tmp_path, two_lanes(), h.TAKEN - timedelta(seconds=LIMIT)) as page:
        assert shown(page, 0) == ("idle", True, False)
        assert line(page) == f"gannet: snapshot taken {AT}, just now"
    with opened(tmp_path, two_lanes(), h.LONG_AGO - timedelta(seconds=LIMIT + 1)) as page:
        assert shown(page, 0) == ("unknown", False, False)
        warned = ", after this device's time: check the clocks"
        assert line(page) == f"gannet: snapshot taken {AT}{warned}"
        assert line(page, 1) == f"tern: old snapshot, taken {LONG_AT}{warned}"
        assert "old" not in page.query("#lane-0 .late")[0].text


def test_a_hidden_page_catches_up(tmp_path):
    with opened(tmp_path, two_lanes(), h.TAKEN) as page:
        page.set_visible(False)
        page.set_clock(OLD_AT + timedelta(seconds=1))
        assert shown(page, 0)[0] == "idle"
        page.set_visible(True)
        assert shown(page, 0)[0] == "unknown"


def test_age_words_agree(tmp_path):
    with opened(tmp_path, {**two_lanes(), "limit": 10 ** 6}, h.TAKEN) as page:
        for seconds in (1, 59, 119, 120, 7199, 7200, 172799, 172800):
            page.set_clock(h.TAKEN + timedelta(seconds=seconds - 1, milliseconds=900))
            page.advance(1)
            assert line(page) == f"gannet: snapshot taken {AT}, {view.age_words(seconds)} ago"


def test_sample_mode_runs_no_clock(tmp_path):
    with open_page(write(tmp_path, view.render_lanes({**two_lanes(), "sample": True}))) as page:  # a timer is an error
        assert line(page) == f"gannet: snapshot taken {AT}, 60 seconds before the sample's time"
        assert shown(page, 0) == ("idle", True, False)


def test_hostile_text_stays_text(tmp_path):
    """One page with a lane, a machine and an entry in each list for each text."""
    each = [planted(text) for text in HOSTILE]
    got = {**each[0], "sample": False}
    for key in ("lanes", "machines", "problems", "notices", "sessions"):
        got[key] = [one[key][0] for one in each]
    with opened(tmp_path, got, OLD_AT + timedelta(seconds=1)) as page:
        for n, text in enumerate(HOSTILE):  # a machine named __proto__ is found too
            assert shown(page, n)[0] == "unknown", text
        assert page.planted_nodes(HOSTILE) == Planted([], [], [])
