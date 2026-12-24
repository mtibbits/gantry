"""Workflow tests (#75), one per built use case.

Each walks its use case end to end, from the samples or from test fixtures,
and is linked to the use case with the `verifies` mark: only a test naming a
use case moves its verification state (docs/verification.md, "Use cases").
The issue that builds a use case adds its workflow test here.

Inputs are copies: copy_samples leaves every `out` folder behind, and no
session fixture is used, so each test runs alone as it runs in the suite.
"""

import json
import re

import pytest

import helpers_portfolio as hp
from gantry.links import leaf_anchor
from helpers_config import copy_samples, demo_build, lands, page_links, replace_bytes, run_main
from helpers_strategic import page_data
from sample_roles import SMALL
from test_cli import fires_run
from test_lanes_page import box, row
from test_own_requirements import own_set, own_text
from test_rtm import parsed
from test_trace_page import installation
from test_worksite_page import by_id, placement
from test_worksite_page import tree as page_tree

FIRES_LINE = re.compile(r"^fires: (\d+); sources not fully read: (\d+)$")
FIRE = f"- [ ] 2026-01-20 @{SMALL} the lamp room door will not lock\n".encode("utf-8")
CLEAN_TRACE = "trace gantry: unreadable 0, malformed 0, duplicate 0, misplaced 0, cycle 0, undefined 0,"


def rtm_rows(out):
    """{ID: {column: value}} from the build's rtm.csv."""
    header, *rows = parsed((out / "rtm.csv").read_bytes())
    return {record["ID"]: record for record in (dict(zip(header, row)) for row in rows)}


@pytest.mark.verifies("gantry:UC-6")
def test_uc6_gantry_plans_its_own_work_as_a_site(tmp_path):
    """UC-6: Gantry's own requirements file, as a site's requirements, beside
    another site; the build reads it clean, plans the site's open leaf on its
    page, and the trace serves FR-23."""
    wbs = {
        "gantry": hp.source(b"# Gantry\n\n- [x] Own requirements {issue: Issue-1, satisfies: gantry:FR-23}\n"
                            b"- [ ] Next {issue: Issue-2}\n",
                            hp.node("Own requirements", glyph="x", issue="Issue-1", satisfies="gantry:FR-23"),
                            hp.node("Next", issue="Issue-2"), start=3),
        "harbor": hp.source(b"# Harbor\n\n- [ ] Crane {issue: Issue-1}\n", hp.node("Crane", issue="Issue-1"), start=3),
    }
    config = installation(tmp_path, wbs, {"gantry": own_text()})

    code, stdout, err = run_main("--config", str(config))

    assert code == 0, err
    (trace,) = [line for line in stdout.splitlines() if line.startswith("trace gantry: ")]
    assert trace.startswith(CLEAN_TRACE)
    out = tmp_path / "out"
    site = page_tree((out / "sites" / "gantry.html").read_bytes().decode("utf-8"))
    assert placement(site, by_id(site, leaf_anchor("Issue-2"))) in ("node", "schedule")
    assert placement(site, by_id(site, leaf_anchor("Issue-1"))) == "finished"
    assert "sites/gantry.html" in page_links((out / "index.html").read_bytes().decode("utf-8"))
    rows = rtm_rows(out)
    assert {rid for rid in rows if rid.startswith("gantry:")} == set(own_set().requirements)
    assert rows["gantry:FR-23"]["Served"] == "served"
    assert rows["gantry:FR-23"]["Serving leaves"] == "gantry Issue-1: Own requirements (done, direct)"
    assert rows["gantry:UC-6"]["Served"] == "served"


def small_unplanned(out):
    (panel,) = [p for p in page_data((out / "strategic.html").read_bytes().decode("utf-8"))["panels"]
                if p["site"] == SMALL]
    return panel["thieves"]["unplanned"]


@pytest.mark.verifies("gantry:UC-8")
def test_uc8_a_recorded_fire_reaches_the_pages(tmp_path, monkeypatch, capsys):
    """UC-8: a fire appended to the fires list, as a phone edit would, reaches
    the build's fires count and the site's unplanned thief; Gantry only reads
    the list."""
    before = copy_samples(tmp_path / "before")
    after = copy_samples(tmp_path / "after")
    listed_before = (before / "fires.md").read_bytes()
    with open(after / "fires.md", "ab") as fires:
        fires.write(FIRE)

    def build(copy):
        code, out, stdout, err = demo_build(tmp_path, monkeypatch, copy=copy)
        assert code == 0, err
        return out, FIRES_LINE.match(stdout.splitlines()[-1])

    out_b, line_b = build(before)
    out_a, line_a = build(after)
    assert line_b and line_a
    assert int(line_a[1]) == int(line_b[1]) + 1 and line_a[2] == line_b[2]
    thief_b, thief_a = small_unplanned(out_b), small_unplanned(out_a)
    assert thief_a["value"] == thief_b["value"] + 1
    assert (thief_b["flagged"], thief_a["flagged"]) == (False, True)

    code, listed, err = fires_run(capsys, after / "gantry.sample.toml")
    assert code == 0, err
    lines = listed.splitlines()
    assert f"line {len(listed_before.splitlines()) + 1}: @{SMALL}, 2026-01-20, 0d" in lines
    assert "status: read" in lines
    assert "lamp room door" not in listed
    assert (after / "fires.md").read_bytes() == listed_before + FIRE


@pytest.mark.verifies("gantry:UC-11")
def test_uc11_the_lane_board_says_which_lane_needs_the_operator(tmp_path, monkeypatch):
    """UC-11: the operator puts another issue first in a lane, and the session there stops to ask. The next build's
    lane board says that this lane needs them, why, and on which issue, with a link to it."""
    copy = copy_samples(tmp_path)
    lamp = 3

    def build():
        code, out, _, err = demo_build(tmp_path, monkeypatch, copy=copy)
        assert code == 0, err
        assert "lanes.html" in page_links((out / "index.html").read_bytes().decode("utf-8"))
        return out, page_tree((out / "lanes.html").read_bytes().decode("utf-8"))

    _, before = build()
    assert (row(before, lamp)[0], box(before, 0, lamp)["id"]) == ("idle", "Issue-7")

    replace_bytes(copy / "lane-plan.toml", '["Issue-7", "Issue-12", "Issue-10"]', '["Issue-12", "Issue-7", "Issue-10"]')
    path = copy / "live" / "gannet.json"
    snapshot = json.loads(path.read_bytes())
    (session,) = [one for one in snapshot["sessions"] if one.get("name") == "lighthouse lamp"]
    session |= {"state": "needs_operator", "issue": "Issue-12", "waiting_for": "permission prompt"}
    path.write_bytes(json.dumps(snapshot).encode("utf-8"))

    out, after = build()
    word, why, _ = row(after, lamp)
    first = box(after, 0, lamp)
    assert (word, why) == ("needs you", "the session on Issue-12 waits for you")
    assert first["id"] == "Issue-12"
    assert first["href"] == f"sites/lighthouse.html#{leaf_anchor('Issue-12')}" and lands(out, "lanes.html", first["href"])
    # Every other lane says what it said before.
    assert [row(after, n) for n in range(7) if n != lamp] == [row(before, n) for n in range(7) if n != lamp]
