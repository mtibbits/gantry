"""The facts under a lane's state (#286): an issue's status and waits, where each session goes, the issue a
lane is on and the next one. docs/lane-board.md states the rules; tests/test_lane_states.py tests the states.
"""

import pytest

from gantry import devagent_records as dr
from gantry import fires
from test_fires import PARKED, UNPARKED, fake_result, folder, leaf, site, site_records, stuck

pytestmark = pytest.mark.verifies("gantry:EI-12", "gantry:EI-13")


# --- the parked rule, shared with the fires ---------------------------------------------------


@pytest.mark.parametrize("state, checklist, want", [
    ("parked", None, True), ("parked", UNPARKED, True), ("parked", PARKED, True),
    ("pending", None, False), ("pending", UNPARKED, False), ("pending", PARKED, True),
    (None, None, False), (None, UNPARKED, False), (None, PARKED, True),
])
def test_parked_by_leaf_or_checklist(state, checklist, want):
    assert dr.is_parked(state, checklist and checklist.value) is want


def test_the_fires_use_the_shared_rule(monkeypatch):
    result, records = fake_result(site("harbor", [leaf("Issue-1", "pending")])), {
        "harbor": site_records(folder("Issue-1", checklist=UNPARKED))}
    assert len(stuck(result, records).fires) == 1
    monkeypatch.setattr(fires, "is_parked", lambda state, checklist: True)
    report = stuck(result, records)
    assert (report.fires, report.stuck_parked) == ((), {"harbor": ("Issue-1",)})
