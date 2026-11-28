"""A worksite site that holds every leaf cue, alone and with the cross-site flag (#106).

state_matrix_site() lays two epics on one network. The chain C1..C6 holds every
crit leaf. Off C1 hang the near leaves (C1 > N > C6, slack 3) and the free
sinks (C1 > F, slack 4): the four state leaves, the thinking-only box, the
widest-meta box and the short state bars, each P1 so it is drawn full. The dot
leaves are priority-less C3 > D sinks that start at 72 h on 24 h units, past
the horizon, so each is drawn compact. Every cue has a local leaf in `Local`
and a flagged twin in `Cross-site`.
"""

import dataclasses

from gantry.model import Estimate, Models, Row, SiteData
from gantry.portfolio_json import tag
from gantry.views.worksite import render_page
from test_worksite_page import _leaf

LOCAL, CROSS = "Issue-90", "Issue-91"
# The glyph for each state a matrix leaf holds (gantry.model.STATE_GLYPHS).
GLYPHS = {"pending": " ", "in_progress": "~", "stuck": "!", "blocked_external": "?", "parked": "P"}
STATES = ("in_progress", "stuck", "blocked_external", "parked")


def _hours(h):
    return Estimate(h, h, "est", "time", None)


def state_matrix_site() -> SiteData:
    leaves, links = [], []
    n = 0

    def add(key, epic, *, state="pending", xsite=False, priority=None, hours=None, models=None, after=(), before=()):
        nonlocal n
        n += 1
        leaf = _leaf(key, key, f"{1 if epic == LOCAL else 2}.{n}", f"Matrix {key}", epic, n + 2,
                     priority=tag(priority) if priority is not None else None,
                     estimate=_hours(hours) if hours is not None else None, models=models,
                     waits_on_other_site=xsite)
        leaves.append(dataclasses.replace(leaf, state=state, glyph=GLYPHS[state]))
        links.extend((a, key) for a in after)
        links.extend((key, b) for b in before)

    for i in range(1, 7):
        # C2 carries the flag: a crit leaf with xsite.
        add(f"C{i}", LOCAL, xsite=i == 2, after=(f"C{i - 1}",) if i > 1 else ())
    for xsite, epic in ((False, LOCAL), (True, CROSS)):
        tail = "x" if xsite else ""
        add(f"N{tail}", epic, xsite=xsite, priority="P1", after=("C1",), before=("C6",))
        add(f"F{tail}", epic, xsite=xsite, priority="P1", after=("C1",))
        for state in STATES:
            add(f"S-{state}{tail}", epic, state=state, xsite=xsite, priority="P1", after=("C1",))
    add("T-think", LOCAL, priority="P1", models=Models("sonnet", None, "wbs"), after=("C1",))
    add("W-wide", LOCAL, priority="P0", hours=120, after=("C1",))
    for state in STATES[1:]:
        add(f"B-{state}", LOCAL, state=state, priority="P1", hours=2, after=("C1",))
    for key, hours in (("D-quarter", 0.25), ("D-one", 1), ("D-big", 16)):
        add(key, CROSS, xsite=True, hours=hours, models=Models("opus", "fable", "wbs"), after=("C3",))
    add("D-tiers", LOCAL, hours=4, models=Models("opus", "fable", "wbs"), after=("C3",))
    add("D-none", LOCAL, hours=4, after=("C3",))
    add("D-check", LOCAL, hours=4, models=Models(None, "opus", "wbs"), after=("C3",))

    # The chain's leaves come first in WBS.md, so put the links in dependent order.
    order = {leaf.key: i for i, leaf in enumerate(leaves)}
    links.sort(key=lambda ab: (order[ab[1]], order[ab[0]]))
    rows = (Row(LOCAL, LOCAL, "1", "Local", " ", "pending", 1, None, {}),
            Row(CROSS, CROSS, "2", "Cross-site", " ", "pending", 2, None, {}))
    return SiteData(tuple(leaves), rows, tuple(links), (), (), schema_models=True)


def state_matrix_page() -> str:
    return render_page("alpha", state_matrix_site(), default_unit_hours=24)
