"""The week view page: gantry/views/week.py (#38).

Every expected text is an exact string, read off one element or one part of
a leaf line, so "continues after" never passes a "continues " check.
"""

import copy
import functools
import json
import re
import tomllib
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from gantry import planner, render
from gantry.build import build_all
from gantry.capacity import read_declared_capacity, resolve_capacity
from gantry.config import load_config
from gantry.model import EST_ABSENT, EstValue, Models
from gantry.planner import ALLOCATION_RULE, NO_PLAN, PLAN_VERSION, UNPLANNED_REASONS, WeekPlan, plan_week
from gantry.links import leaf_href
from gantry.render import (MODEL_CLASSES, MODEL_FALLBACK, SLACK_CLASSES, STATE_CLASSES, STATE_FALLBACK,
                           WEEK_CLASSES)
from gantry.views import leafbox, week
from gantry.views.week import render_week
from gantry.views.worksite import FLAG
from helpers_config import copy_samples, demo_build, sample_build, written_bytes
from page_safety import HOSTILE, RULES, assert_no_external_resources, assert_page_safe
from page_script.harness import Planted, open_page
from sample_roles import NO_WBS_REASON, UNREADABLE_REASON
from test_plan_file import shape_errors
from test_planner import (CAPACITY_DEP, CAPACITY_INSTALL, CAPACITY_NO_PLAN_CASES, DELETE, EXPECTED_LINES,
                          FIXTURE_NAMES, FIXTURES, MISSING_TOTAL, NO_DECLARATION, NO_PLAN_CASES, PAUSED_C,
                          RATIO, SHARES, built, capacity_config, capacity_portfolio, declares, edited_source,
                          install, leaf, portfolio_md, reserved, wbs_md)
from test_planner import invalid as invalid_config
from test_worksite_page import find, text_of, tree, visible_text

STAMP = "built 2026-01-19 09:00"
HORIZON = ["2026-01-19", "2026-01-20", "2026-01-21", "2026-01-22", "2026-01-23",
           "2026-01-26", "2026-01-27", "2026-01-28", "2026-01-29", "2026-01-30"]
ATTENTION, LANES = "operator attention hours", "agent lanes"
NEW_ATTRS = ("data-beyond", "data-block", "data-day", "data-figure", "data-lanes", "data-leaf", "data-ratio-source",
             "data-site", "data-source", "data-state", "data-tag", "data-tier", "data-today", "data-unplanned")
# Classes that name a part of the page, never a record value.
STRUCTURAL = frozenset({"wrap", "label", "stamp", "not-working", "rule", "mapping", "capacity", "invalid", "shareless",
                        "day", "later", "today", "hours", "reserved", "none", "block", "lanes", "left", "leaf", "title",
                        "unest", "state", "tier", "need", "basis", "cont", "site-unplanned", "beyond-list", "reason",
                        "held", "p0-leaf", "gone", "top", "key", "meta", "prio", "ttl", "tl", "facts", "bands", "band",
                        "lane-site", "sw", "xsite", "xsite-k",
                        # The per-site attention-ratio line (#40).
                        "ratio", "site-name",
                        # The workflow phase row (#173).
                        "phases", "ph-svg", "ph-row", "ph-cell", "ph-box", "ph-mark", "ph-t", "ph-done", "ph-current",
                        "ph-stuck", "ph-parked", "ph-blocked", "ph-ahead", "ph-none", "ph-unknown"})
ALLOWED_CLASSES = (WEEK_CLASSES | STRUCTURAL | set(STATE_CLASSES.values()) | {STATE_FALLBACK} | set(SLACK_CLASSES)
                   | set(MODEL_CLASSES.values()) | {MODEL_FALLBACK, render.MODEL_NONE})


# --- constructed plans --------------------------------------------------------------------


def pools(attention_out=(), lanes_out=()):
    return [{"name": ATTENTION, "capacity_source": "portfolio file", "days_run_out": list(attention_out)},
            {"name": LANES, "capacity_source": "portfolio file", "days_run_out": list(lanes_out)}]


def capacity_record(planned=True, **fields):
    """A plan's `capacity` object when devagent declares nothing: one lane, as
    day() has it, and no `attention` or `lanes` on a no_plan plan."""
    record = copy.deepcopy(NO_DECLARATION)
    if planned:
        record["attention"] = {"rule": "portfolio_file", "total_hours": None, "weekday_sum_hours": None,
                               "factor": None, "weekdays_lost_to_cap": []}
        record["lanes"] = {"max_lanes": 1, "lane_hours_per_week": None, "working_days": 5,
                           "lane_hours_per_day": 6.0, "hours_lost_to_cap": 0.0}
    record.update(fields)
    return record


def make_plan(**fields) -> WeekPlan:
    """A planned WeekPlan with a 10-day horizon from Monday 2026-01-19; `days`
    holds only the days a test sets. The plan file's pinned shape holds."""
    base = {
        "plan_version": PLAN_VERSION, "status": "planned", "reason": None, "as_of": HORIZON[0],
        "allocation_rule": ALLOCATION_RULE, "unestimated_planned": 0, "horizon_days": list(HORIZON),
        "planned_week": HORIZON[:5],
        "mapping": {"values": [0.0, 0.1, 0.25, 0.5, 1.0], "source": "default", "rejected": None},
        "pools": pools(), "binding": {"pool": None, "first_day": None, "text": "no pool ran out"},
        "capacity": capacity_record(planned=fields.get("status", "planned") == "planned"),
        "days": [], "leaves": [], "sites": [], "report": [], "notes": [],
    }
    base.update(fields)
    plan = WeekPlan(**base)
    assert shape_errors(json.loads(json.dumps(asdict(plan)))) == []
    return plan


def day(date, blocks=(), lanes_row=(), reserved=(), attention=8.0, left=(1.0, 2.0), weekday="mon"):
    return {"date": date, "weekday": weekday, "attention_hours_declared": attention, "attention_hours": attention,
            "attention_hours_lost_to_cap": 0.0,
            "reserved": list(reserved), "lane_hours": 6.0, "blocks": list(blocks), "lanes_row": list(lanes_row),
            "left": {"attention_hours": left[0], "lane_hours": left[1]}, "ran_out": [], "unestimated": 0}


def block(number, site, entries, length=1.0, start_cost=0.25):
    """`entries`: (key, agent_hours) pairs."""
    return {"number": number, "site": site, "length_hours": length, "start_cost_hours": start_cost,
            "leaves": [{"site": site, "key": key, "agent_hours": h, "operator_hours": 0.1} for key, h in entries]}


def lane(site, key, hours):
    return {"site": site, "key": key, "agent_hours": hours}


def leaf_record(site, key, **kw):
    record = {"site": site, "key": key, "rate": 0.1, "need": 1, "tag": "scored", "basis": "scored: h: 1",
              "agent_hours": 1.0, "unestimated": False, "state": "pending", "hours_after_horizon": 0.0,
              "days": [HORIZON[0]], "unresolved_local": 0, "tier": "fair_share"}
    record.update(kw)
    return record


def site_record(name, unplanned=(), p0=(), share=50.0, shareless=(), **kw):
    record = {"name": name, "ratio_source": "estimated", "attention_hours_charged": 1.0, "lane_hours_charged": 2.0,
              "attention_hours_target": 1.0, "lane_hours_target": 2.0, "unestimated_planned": 0,
              "unplanned": [{"key": key, "reason": reason, "state": "pending", "unresolved_local": 0}
                            for key, reason in unplanned],
              "shares": [{"date": d, "share": None if d in shareless else share} for d in HORIZON],
              "shareless_days": list(shareless), "share_note": None, "p0": list(p0),
              "measured_ratio": None}
    record.update(kw)
    return record


PR3 = EstValue("non_time", quantity=3, unit="pr")  # devagent's reading of `3pr`


def make_result(leaves=(), pages=("alpha",), not_built=(), page_models=None):
    """A BuildResult stand-in: `leaves` are (site, key, title, est) tuples, or
    (site, key, title, est, {field: value}) to set priority, models, est or
    waits_on_other_site. `est` is the meta text; the typed est (#13) defaults
    to an absent class, so a label from it needs {"est": EstValue(...)}."""
    inputs = {}
    for site, key, title, est, *more in leaves:
        meta = {} if est is None else {"est": est}
        fields = {"priority": None, "models": None, "waits_on_other_site": False, "est": EST_ABSENT,
                  **(more[0] if more else {})}
        data = inputs.setdefault(site, SimpleNamespace(data=SimpleNamespace(leaves=[]))).data
        data.leaves.append(SimpleNamespace(key=key, title=title, meta=meta, **fields))
    summaries = [SimpleNamespace(name=name, status="built", reason=None) for name in pages]
    summaries += [SimpleNamespace(name=name, status="not_built", reason=reason) for name, reason in not_built]
    return SimpleNamespace(inputs=inputs, pages={name: "" for name in pages}, summaries=tuple(summaries),
                           stamp=STAMP, page_models={} if page_models is None else page_models)


def fixture_build(tmp_path, base, **changes):
    result = build_all(load_config(install(tmp_path, base, **changes) / "gantry.toml"))
    return result, render_week(result.plan, result, result.stamp)


def fixture_page(tmp_path, base, **changes):
    return fixture_build(tmp_path, base, **changes)[1]


def demo(tmp_path):
    result = sample_build(tmp_path)
    return result, render_week(result.plan, result, result.stamp)


# --- reading a page -----------------------------------------------------------------------


def attr(t, i, name):
    return t.elements[i]["attrs"].get(name)


def with_attr(t, name, value=None, within=None):
    return [i for i in find(t, within=within)
            if name in t.elements[i]["attrs"] and (value is None or attr(t, i, name) == value)]


def children(t, i):
    return [j for j, el in enumerate(t.elements) if el["parent"] == i]


def texts(t, tag=None, classes=(), within=None):
    return [text_of(t, i) for i in find(t, tag, classes, within)]


def all_texts(t):
    return [text_of(t, i) for i in range(len(t.elements)) if t.elements[i]["tag"] not in ("script", "style")]


def one(t, name, value=None, within=None):
    found = with_attr(t, name, value, within)
    assert len(found) == 1, (name, value, found)
    return found[0]


def site_box(t, name):
    """A site's box in the unplanned section."""
    (box,) = [i for i in find(t, "div", ["site-unplanned"]) if attr(t, i, "data-site") == name]
    return box


def leaf_lines(t, key=None, within=None):
    """A placement's leaf lines, under #days unless `within` is given."""
    within = one(t, "id", "days") if within is None else within
    return [i for i in with_attr(t, "data-leaf", key, within) if t.elements[i]["tag"] == "li"]


def placed(**leaf_kw):
    """One day, one block, one leaf: (plan fields, result) for a leaf line's parts."""
    record = leaf_record("alpha", "Issue-1", **leaf_kw)
    return {"days": [day(HORIZON[0], [block(1, "alpha", [("Issue-1", 2.0)])])], "leaves": [record],
            "sites": [site_record("alpha")]}


# --- AC 1: days, blocks and hours (constructed) --------------------------------------------


@pytest.mark.verifies("gantry:FR-17")
def test_constructed_days_blocks_and_hours():
    plan = make_plan(days=[day(HORIZON[0], [block(1, "alpha", [("Issue-1", 2.0)], length=135 / 60),
                                            block(2, "beta", [("Issue-1", 1.0)])], left=(0.5, 7 / 60))],
                     leaves=[leaf_record("alpha", "Issue-1"), leaf_record("beta", "Issue-1")],
                     sites=[site_record("alpha"), site_record("beta")])
    t = tree(render_week(plan, make_result([("alpha", "Issue-1", "One", None)], pages=("alpha", "beta")), STAMP))
    (monday,) = with_attr(t, "data-day", HORIZON[0])
    assert texts(t, "p", ["hours"], monday) == ["8 h attention after reserved blocks"]
    blocks = with_attr(t, "data-block", within=monday)
    assert [(attr(t, i, "data-block"), attr(t, i, "data-site")) for i in blocks] == [("1", "alpha"), ("2", "beta")]
    assert texts(t, "h3", within=blocks[0]) == ["alpha · 2.25 h · start cost 0.25 h"]
    assert texts(t, "p", ["left"], monday) == ["left: operator attention hours 0.5 h; agent lanes 0.12 h"]
    first = leaf_lines(t, within=blocks[0])[0]
    assert (texts(t, "span", ["tl"], first), texts(t, "span", ["hours"], first)) == (["One"], ["2 h"])
    # A missing title shows the key.
    assert texts(t, "span", ["tl"], leaf_lines(t, within=blocks[1])[0]) == ["Issue-1"]


def test_constructed_merged_block_one_start_cost():
    plan = make_plan(days=[day(HORIZON[0], [block(1, "alpha", [("Issue-1", 1.0), ("Issue-2", 1.0)])])],
                     leaves=[leaf_record("alpha", "Issue-1", tier="p0"), leaf_record("alpha", "Issue-2")],
                     sites=[site_record("alpha")])
    t = tree(render_week(plan, make_result(), STAMP))
    (only,) = with_attr(t, "data-block")
    assert len(leaf_lines(t, within=only)) == 2
    assert sum(text.count("start cost") for text in texts(t, "h3")) == 1


@pytest.mark.verifies("gantry:FR-17")
def test_constructed_lanes_row_under_blocks():
    plan = make_plan(days=[day(HORIZON[0], [block(1, "alpha", [("Issue-1", 1.0)])], [lane("alpha", "Issue-2", 4.0)])],
                     leaves=[leaf_record("alpha", "Issue-1"), leaf_record("alpha", "Issue-2", need=0, rate=0.0)],
                     sites=[site_record("alpha")])
    t = tree(render_week(plan, make_result(), STAMP))
    row = one(t, "data-lanes", "1")
    assert row > with_attr(t, "data-block")[-1]
    assert texts(t, "h3", within=row) == ["runs in a lane; no block needed"]
    first = leaf_lines(t, within=row)[0]
    assert [texts(t, "span", [cls], first) for cls in ("key", "hours")] == [["Issue-2"], ["4 h"]]
    assert lane_groups(t, row) == [("alpha", ["Issue-2"])]
    # A block's leaves take their site from the block header.
    assert texts(t, "span", ["site"], with_attr(t, "data-block")[-1]) == []


def lane_groups(t, row):
    """[(site, [key, ...])] of a lanes row's site groups, in page order; each group's h4 names its site."""
    groups = []
    for g in find(t, "div", ["lane-site"], within=row):
        assert texts(t, "h4", within=g) == [attr(t, g, "data-site")]
        lines = leaf_lines(t, within=g)
        assert {attr(t, i, "data-site") for i in lines} == {attr(t, g, "data-site")}
        groups.append((attr(t, g, "data-site"), [attr(t, i, "data-leaf") for i in lines]))
    return groups


def test_mixed_site_lanes_row_names_each_site(tmp_path):
    t = tree(fixture_page(tmp_path, "unequal_rates"))
    rows = with_attr(t, "data-lanes")
    assert any([site for site, _ in lane_groups(t, row)] in (["a", "b"], ["b", "a"]) for row in rows)
    assert find(t, "span", ["site"]) == []


def test_lanes_row_groups_by_site_constructed():
    row = [lane("b", "1", 1.0), lane("a", "1", 1.0), lane("b", "2", 1.0)]
    plan = make_plan(days=[day(HORIZON[0], lanes_row=row)],
                     leaves=[leaf_record(e["site"], e["key"], need=0, rate=0.0) for e in row],
                     sites=[site_record("a"), site_record("b")])
    t = tree(render_week(plan, make_result(pages=("a", "b")), STAMP))
    (lanes,) = with_attr(t, "data-lanes")
    # First appearance, then plan order inside a site; sorted or config order would give a first.
    assert lane_groups(t, lanes) == [("b", ["1", "2"]), ("a", ["1"])]
    assert texts(t, "h4") == ["b", "a"]
    assert find(t, "span", ["site"]) == []


def test_lanes_row_groups_on_fixture(tmp_path):
    result, html = fixture_build(tmp_path, "leaf_boxes")
    t = tree(html)
    checked = 0
    for d in result.plan.days:
        row = d["lanes_row"]
        if not row:
            continue
        (day_el,) = with_attr(t, "data-day", d["date"])
        (lanes,) = with_attr(t, "data-lanes", within=day_el)
        order = list(dict.fromkeys(e["site"] for e in row))
        assert lane_groups(t, lanes) == [(site, [e["key"] for e in row if e["site"] == site]) for site in order]
        checked += order == ["b", "a"]
    assert checked >= 1


def test_constructed_split_leaf_continues():
    days = [day(HORIZON[0], [block(1, "alpha", [("Issue-1", 1.0)]), block(2, "alpha", [("Issue-1", 1.0)])]),
            day(HORIZON[2], [block(1, "alpha", [("Issue-1", 1.0)])], weekday="wed")]
    plan = make_plan(days=days, leaves=[leaf_record("alpha", "Issue-1", days=[HORIZON[0], HORIZON[2]])],
                     sites=[site_record("alpha")])
    t = tree(render_week(plan, make_result(), STAMP))
    lines = leaf_lines(t, "Issue-1")
    assert len(lines) == 3
    conts = [texts(t, "span", ["cont"], i) for i in lines]
    assert conts == [["continues Monday 2026-01-19"], ["continues Wednesday 2026-01-21"], []]


def test_constructed_long_leaf_continues_after_horizon():
    def page(left):
        plan = make_plan(days=[day(HORIZON[0], [block(1, "alpha", [("Issue-1", 1.0)])]),
                               day(HORIZON[9], [block(1, "alpha", [("Issue-1", 1.0)])], weekday="fri")],
                         leaves=[leaf_record("alpha", "Issue-1", hours_after_horizon=left)],
                         sites=[site_record("alpha")])
        return tree(render_week(plan, make_result(), STAMP))

    t = page(4.5)
    conts = [text for i in leaf_lines(t) for text in texts(t, "span", ["cont"], i)]
    assert conts == ["continues Friday 2026-01-30", "continues after Friday 2026-01-30 (4.5 h left)"]
    t = page(0.0)
    assert [text for i in leaf_lines(t) for text in texts(t, "span", ["cont"], i)] == ["continues Friday 2026-01-30"]


def test_continues_after_names_the_horizons_last_day():
    # horizon_days[-1] drives "continues after", not the leaf's last day.
    horizon = HORIZON[:9] + ["2026-02-02"]
    plan = make_plan(horizon_days=horizon, days=[day(HORIZON[0], [block(1, "alpha", [("Issue-1", 1.0)])])],
                     leaves=[leaf_record("alpha", "Issue-1", hours_after_horizon=1.0)], sites=[site_record("alpha")])
    t = tree(render_week(plan, make_result(), STAMP))
    assert texts(t, "span", ["cont"]) == ["continues after Monday 2026-02-02 (1 h left)"]


def test_constructed_reserved_block_shown():
    reserved = [{"start": "09:00", "hours": 1.0, "label": "standup"}]
    reserved += [{"start": "13:00", "hours": 0.5, "label": label} for label in (None, "", "   ")]
    plan = make_plan(days=[day(HORIZON[0], reserved=reserved)])
    t = tree(render_week(plan, make_result(), STAMP))
    assert texts(t, "p", ["reserved"]) == ["reserved 09:00, 1 h: standup"] + ["reserved 13:00, 0.5 h"] * 3
    assert not [text for text in all_texts(t) if text.rstrip().endswith(":")]


@pytest.mark.verifies("gantry:FR-7")
def test_constructed_unestimated_labels():
    keys = ("Issue-1", "Issue-2", "Issue-3", "Issue-4")
    plan = make_plan(days=[day(HORIZON[0], [block(1, "alpha", [(key, 1.0) for key in keys])])],
                     leaves=[leaf_record("alpha", key, unestimated=key != "Issue-4") for key in keys],
                     sites=[site_record("alpha")], unestimated_planned=3)
    result = make_result([("alpha", "Issue-1", "One", "3pr", {"est": PR3}),
                          ("alpha", "Issue-2", "Two", "?w", {"est": EstValue("placeholder")}),
                          ("alpha", "Issue-3", "Three", None), ("alpha", "Issue-4", "Four", "2h", {"est": EstValue("time", 2, 2)})])
    t = tree(render_week(plan, result, STAMP))
    assert [texts(t, "span", ["unest"], leaf_lines(t, key)[0]) for key in keys] == [
        ["unestimated (3 pr)"], ["unestimated"], ["unestimated"], []]


def test_constructed_states_and_p0_marks():
    keys = {"Issue-1": ("in_progress", "started"), "Issue-2": ("stuck", "started"), "Issue-3": ("pending", "p0"),
            "Issue-4": ("pending", "fair_share")}
    plan = make_plan(days=[day(HORIZON[0], [block(1, "alpha", [(key, 1.0) for key in keys])])],
                     leaves=[leaf_record("alpha", key, state=s, tier=tier) for key, (s, tier) in keys.items()],
                     sites=[site_record("alpha")])
    t = tree(render_week(plan, make_result(), STAMP))
    got = {key: (texts(t, "span", ["state"], i), texts(t, "span", ["tier"], i), attr(t, i, "data-state"),
                 attr(t, i, "data-tier")) for key in keys for i in leaf_lines(t, key)}
    assert got == {"Issue-1": (["in progress"], [], "in_progress", "started"),
                   "Issue-2": (["stuck"], [], "stuck", "started"),
                   "Issue-3": ([], ["P0"], "pending", "p0"),
                   "Issue-4": ([], [], "pending", "fair_share")}
    assert "tier-p0" in t.elements[leaf_lines(t, "Issue-3")[0]]["classes"]


def test_constructed_today_column():
    plan = make_plan(days=[day(d) for d in HORIZON])
    t = tree(render_week(plan, make_result(), STAMP))
    (today,) = with_attr(t, "data-today")
    assert (attr(t, today, "data-today"), attr(t, today, "data-day")) == ("true", HORIZON[0])
    assert texts(t, "p", ["today"]) == ["today"]
    assert not [text for text in all_texts(t) if "is not a working day" in text]


@pytest.mark.verifies("gantry:SR-6")
def test_constructed_not_built_listed():
    plan = make_plan()
    t = tree(render_week(plan, make_result(not_built=[("bakery", "no WBS.md in the planning directory")]), STAMP))
    assert texts(t, "li", within=one(t, "id", "not-built")) == ["bakery: not built: no WBS.md in the planning directory"]


def test_constructed_failed_write_site_shows_unlinked_and_not_built():
    plan = make_plan(**placed())
    result = make_result([("alpha", "Issue-1", "One", None)], pages=(),
                         not_built=[("alpha", "cannot write sites/alpha.html: Permission denied")])
    t = tree(render_week(plan, result, STAMP))
    (line,) = leaf_lines(t, "Issue-1")
    assert find(t, "a", within=line) == [] and texts(t, "span", ["tl"], line) == ["One"]
    assert texts(t, "li", within=one(t, "id", "not-built")) == [
        "alpha: not built: cannot write sites/alpha.html: Permission denied"]


def test_leaf_href_uses_the_anchor_encoding():
    plan = make_plan(**placed())
    t = tree(render_week(plan, make_result([("alpha", "Issue-1", "One", None)]), STAMP))
    (a,) = find(t, "a", within=leaf_lines(t, "Issue-1")[0])
    assert attr(t, a, "href") == "sites/alpha.html#leaf-Issue-1"


# --- the leaf box (#170) ---------------------------------------------------------------------

# The cue classes both boxes carry: slack, state, unest and xsite.
CUES = frozenset({*SLACK_CLASSES, *STATE_CLASSES.values(), STATE_FALLBACK, "unest", "xsite"})


def placed_nodes(plan):
    """[(site, key)] of every placement, in page order, each once."""
    seen = {}
    for d in plan.days:
        for e in [*(x for b in d["blocks"] for x in b["leaves"]), *d["lanes_row"]]:
            seen.setdefault((e["site"], e["key"]))
    return list(seen)


def week_box(t, i):
    """A week box's texts and cue classes."""
    prio = texts(t, "span", ["prio"], i)
    return {"key": texts(t, "span", ["key"], i), "prio": prio[0] if prio else None,
            "title": texts(t, "span", ["tl"], i),
            "band": [(text_of(t, j), sorted(set(t.elements[j]["classes"]) - {"band"})) for j in find(t, "span", ["band"], i)],
            "cues": set(t.elements[i]["classes"]) & CUES}


@functools.cache
def site_tree(page):
    """A site page's tree, parsed once per page text: worksite_box only reads it."""
    return tree(page)


def worksite_box(page, key):
    """The worksite network box of `key` on a site page, or None when it is not a node."""
    t = site_tree(page)
    nodes = [i for i in find(t, "g", ["node"]) if attr(t, i, "data-item") == key]
    if not nodes:
        return None
    (full,) = find(t, "g", ["full-form"], within=nodes[0])
    meta = texts(t, "text", ["nmeta"], full)[0].split(" · ")
    return {"key": texts(t, "text", ["nid"], full), "prio": meta[0] if len(meta) == 2 else None,
            "title": texts(t, "text", ["ntitle"], full),
            "band": [(text_of(t, j), sorted(set(t.elements[j]["classes"]) - {"band-t"}))
                     for j in find(t, "text", ["band-t"], full)],
            "cues": set(t.elements[nodes[0]]["classes"]) & CUES}


def leaf_boxes(tmp_path):
    """(result, tree of the week page, {(site, key): its first box}) for the leaf_boxes fixture."""
    result, html = fixture_build(tmp_path, "leaf_boxes")
    t = tree(html)
    return result, t, {node: leaf_lines(t, node[1], within=one(t, "id", "days"))
                       for node in placed_nodes(result.plan)}


def first_box(t, lines, site):
    (i,) = [i for i in lines if attr(t, i, "data-site") == site][:1]
    return i


def test_leaf_boxes_fixture_premises(tmp_path):
    """leaf_boxes plants one leaf of each box kind, all placed in the 10 days."""
    result, _ = fixture_build(tmp_path, "leaf_boxes")
    plan = result.plan
    assert plan.status == "planned"
    placed = placed_nodes(plan)
    records = {(e["site"], e["key"]): e for e in plan.leaves}
    leaves = {(site, leaf.key): leaf for site, i in result.inputs.items() for leaf in i.data.leaves}
    slack = {(site, leaf["key"]): leaf["slack"] for site, m in result.page_models.items() for leaf in m["leaves"]}
    kinds = {"Issue-1": 0, "Issue-7": 2, "Issue-8": 4, "Issue-12": 3, "Issue-14": 4, "Issue-10": None,
             "Issue-12345678901234": None, "Issue-11": None, "Issue-13": None}
    for key, want in kinds.items():
        assert ("a", key) in placed, key
        assert slack[("a", key)] == want, key
    assert leaves[("a", "Issue-10")].waits_on_other_site
    assert leaves[("a", "Issue-12")].models is None
    u1 = leaves[("a", "Issue-12345678901234")]
    assert u1.models is None and len(u1.key) > 16 and u1.priority == "urgent!" and len(u1.title) > 40
    u2 = leaves[("a", "Issue-11")].models
    # A thinking name over the 9-character cut, and a checking name no table knows.
    assert (u2.thinking, u2.checking) == ("sonnet-4-5", "inherit") and len(u2.thinking) > 9
    n2 = leaves[("a", "Issue-13")]
    assert records[("a", "Issue-13")]["unestimated"] and n2.models is not None and n2.models.checking is None
    assert leaves[("a", "Issue-14")].title == ""
    assert worksite_box(result.pages["a"], "Issue-14") is not None
    assert (records[("a", "Issue-2")]["state"], records[("a", "Issue-3")]["state"]) == ("in_progress", "stuck")
    rows = [[e["site"] for e in d["lanes_row"]] for d in plan.days if d["lanes_row"]]
    assert any(set(row) == {"a", "b"} and row[0] == "b" for row in rows)


def matched_boxes(result, html):
    """Each boxed placed leaf's worksite box, after asserting every week box of it equals that box."""
    t = tree(html)
    matched = []
    for site, key in placed_nodes(result.plan):
        node = worksite_box(result.pages[site], key) if site in result.pages else None
        if node is None or not node["title"]:  # an empty title shows the key on the week (OQ1 (a))
            continue
        for i in [i for i in leaf_lines(t, key, within=one(t, "id", "days")) if attr(t, i, "data-site") == site]:
            assert week_box(t, i) == node, (site, key)
        matched.append(node)
    return matched


def test_box_matches_worksite_for_boxed_leaves(tmp_path):
    assert len(matched_boxes(*fixture_build(tmp_path, "leaf_boxes"))) >= 6


# leaf_boxes's linked leaves carry no priority, a one-line title and an
# estimate; this copy gives linked leaves each, so the match can fail on them.
LINKED_VARIANT = {
    "{issue: Issue-7, est: 2h, h: 1}": "{issue: Issue-7, priority: P2, est: 2h, h: 1}",
    "Order the trusses {": "Order the trusses from the far yard {",
    "{issue: Issue-12, est: 2h, h: 1}": "{issue: Issue-12, est: ?, h: 1}",
}


def test_box_matches_worksite_on_priority_wrap_and_unest(tmp_path):
    wbs = (FIXTURES / "leaf_boxes" / "a" / "WBS.md").read_text(encoding="utf-8")
    for old, new in LINKED_VARIANT.items():
        assert wbs.count(old) == 1, old
        wbs = wbs.replace(old, new)

    def linked(node):  # LINKED_VARIANT's three edits, as devagent reads them (#197)
        if node["issue"] == "Issue-7":
            node["text"] = "Order the trusses from the far yard"
            rest = {key: value for key, value in node["meta"].items() if key != "issue"}
            node["meta"] = {"issue": "Issue-7", "priority": "P2", **rest}
        if node["issue"] == "Issue-12":
            node["meta"]["est"] = "?"
        return node

    source = edited_source("week_plan/leaf_boxes", "a", wbs, linked)
    variant = matched_boxes(*fixture_build(tmp_path, "leaf_boxes", wbs={"a": source}))
    assert any(len(node["title"]) == 2 for node in variant)
    for matched in (variant, matched_boxes(*demo(tmp_path))):
        assert any(node["prio"] is not None for node in matched)
        assert any("unest" in node["cues"] for node in matched)


def test_box_literal_rules_for_unboxed_leaves(tmp_path):
    result, t, boxes = leaf_boxes(tmp_path)
    long_key = "Issue-12345678901234"
    got = week_box(t, first_box(t, boxes[("a", long_key)], "a"))
    assert got["key"] == ["Issue-123456789…"] and got["prio"] == "urgen…"
    assert got["title"] == ["The quick brown fox jumps", "over the lazy…"] and got["band"] == []
    got = week_box(t, first_box(t, boxes[("a", "Issue-11")], "a"))
    assert got["band"] == [("think sonnet-4…", ["m-other"]), ("check inherit", ["m-other"])]
    # Every other unboxed placement, against the rule as the docs state it: no
    # cut reaches these short values, so each text is the value itself.
    leaves = {(site, leaf.key): leaf for site, i in result.inputs.items() for leaf in i.data.leaves}
    subjects = 0
    for (site, key), lines in boxes.items():
        if key in (long_key, "Issue-11") or worksite_box(result.pages[site], key) is not None:
            continue
        leaf = leaves[(site, key)]
        assert len(key) <= 16 and len(leaf.title) <= 25
        tiers = [leaf.models.thinking or None, leaf.models.checking or None] if leaf.models else None
        band = [(f"{label} {tier or leafbox.NO_MODEL}", [render.model_class(tier)])
                for label, tier in zip(("think", "check"), tiers)] if tiers and any(tiers) else []
        got = week_box(t, first_box(t, lines, site))
        del got["cues"]
        assert got == {"key": [key], "prio": leaf.priority, "title": [leaf.title or key], "band": band}, (site, key)
        subjects += 1
    assert subjects >= 1


def test_fixture_box_classes(tmp_path):
    _, t, boxes = leaf_boxes(tmp_path)
    classes = [set(t.elements[i]["classes"]) for lines in boxes.values() for i in lines]
    assert set().union(*classes) & set(SLACK_CLASSES) == {"crit", "near", "free"}
    assert any(not c & set(SLACK_CLASSES) for c in classes)
    for cls in ("st-wip", "st-stuck", "unest", "xsite"):
        assert any(cls in c for c in classes), cls


def test_box_keeps_facts_and_data_attrs():
    plan = make_plan(days=[day(HORIZON[0], [block(1, "alpha", [("Issue-1", 1.0)])]),
                           day(HORIZON[1], [block(1, "alpha", [("Issue-1", 1.0)])], weekday="tue")],
                     leaves=[leaf_record("alpha", "Issue-1", unestimated=True, state="stuck", tier="p0",
                                         days=HORIZON[:2])],
                     sites=[site_record("alpha")])
    t = tree(render_week(plan, make_result([("alpha", "Issue-1", "One", "3pr", {"est": PR3})]), STAMP))
    line = leaf_lines(t, "Issue-1")[0]
    (facts,) = find(t, "p", ["facts"], line)
    assert [(t.elements[j]["classes"], text_of(t, j)) for j in children(t, facts)] == [
        (["unest"], "unestimated (3 pr)"), (["state"], "stuck"), (["tier"], "P0"), (["need"], "need 1, scored"),
        (["basis"], "scored: h: 1"), (["cont"], "continues Tuesday 2026-01-20")]
    assert [attr(t, line, a) for a in ("data-leaf", "data-site", "data-tag", "data-state", "data-tier")] == [
        "Issue-1", "alpha", "scored", "stuck", "p0"]


def test_hand_built_result_draws_boxes_without_slack():
    plan = make_plan(days=[day(HORIZON[0], [block(1, "alpha", [("Issue-1", 2.0), ("Issue-2", 1.0)])])],
                     leaves=[leaf_record("alpha", "Issue-1"), leaf_record("alpha", "Issue-2")],
                     sites=[site_record("alpha")])
    t = tree(render_week(plan, make_result([("alpha", "Issue-1", "One", None)], page_models={}), STAMP))
    lines = leaf_lines(t)
    assert len(lines) == 2
    for i in lines:
        assert len(find(t, "span", ["key"], i)) == len(find(t, "p", ["ttl"], i)) == len(find(t, "span", ["hours"], i)) == 1
        assert not set(t.elements[i]["classes"]) & set(SLACK_CLASSES)


def test_empty_title_boxed_leaf_shows_key(tmp_path):
    result, t, boxes = leaf_boxes(tmp_path)
    (i,) = boxes[("a", "Issue-14")]
    (a,) = find(t, "a", within=i)
    assert attr(t, a, "href") == leaf_href("a", "Issue-14", from_top=True)
    assert texts(t, "span", ["tl"], a) == ["Issue-14"]
    node = worksite_box(result.pages["a"], "Issue-14")
    assert node["title"] == []
    assert {**week_box(t, i), "title": []} == node


def test_placed_leaves_have_page_model_records(tmp_path):
    """Every placed leaf on a site with a page model has a record in it.

    Placed items come from _site_work's open leaves (planner.py), the same
    inputs.scheduled the page model reads; a held-out leaf is never placed,
    since it gets an unplanned reason instead.
    """
    results = [sample_build(tmp_path / "demo")]
    results += [fixture_build(tmp_path / base, base)[0] for base in FIXTURE_NAMES]
    checked = 0
    for result in results:
        records = {(site, leaf["key"]) for site, m in result.page_models.items() for leaf in m["leaves"]}
        for site, key in placed_nodes(result.plan) if result.plan.status == "planned" else []:
            if site in result.page_models:
                assert (site, key) in records, (site, key)
                checked += 1
    assert checked > 0


def test_legend_texts(tmp_path):
    t = tree(demo(tmp_path)[1])
    (legend,) = with_attr(t, "id", "legend")
    assert texts(t, "li", within=legend) == [
        "critical: slack 0 on its own site's network", "near-critical: slack 1\u20133 on its own site's network",
        FLAG,
        "P0: in the P0 tier, because its own priority or that of a leaf it blocks, directly or not, is P0",
        "Workflow phase row, left to right: plan, implement, check, merge, wrap up, from each issue's checklist.md",
        # Each swatch's own mark (in its aria-hidden svg) leads its item's text.
        "done", "current", "!stuck", "Pparked", "?blocked outside", "ahead", "not in this workflow", "unknown",
        "The row shows this build machine's copy of each checklist, which may lag an issue running on another "
        "machine."]
    assert [t.elements[i]["classes"] for i in find(t, "i", within=legend)] == [["sw", "crit"], ["sw", "near"], ["sw", "xsite-k"]]
    assert len(find(t, "g", ["ph-row"], within=legend)) == 8
    # Between the lines and the day buttons.
    assert one(t, "id", "lines") < legend < one(t, "id", "days")


# --- the box CSS (#170) -----------------------------------------------------------------------

TEMPLATES = Path(__file__).resolve().parents[1] / "gantry" / "templates"
STATE_OF = {cls: state for state, cls in STATE_CLASSES.items()} | {STATE_FALLBACK: "unheard_of"}
# What a box's fill and outline must come to, by hand from the worksite's
# precedence: fill by slack, outline by state. xsite changes neither: it is a
# corner mark of its own (#106).
SLACK_LOOK = {"crit": ("var(--crit)", "var(--crit)"), "near": ("var(--near)", "var(--crit)"),
              "free": ("var(--sheet)", "var(--rule)"), None: ("var(--sheet)", "var(--rule)")}
STATE_LOOK = {"st-wip": ("2px", "solid", "var(--ink)"), "st-stuck": ("2.5px", "dashed", "var(--held)"),
              "st-blocked": ("2.5px", "dotted", "var(--held)"), "st-parked": ("3px", "double", "var(--muted)")}


def expected_look(slack, state, xsite):
    background, colour = SLACK_LOOK[slack]
    width, style = "1px", "solid"
    if state in STATE_LOOK:
        width, style, colour = STATE_LOOK[state]
    return {"background": background, "border-color": colour, "border-style": style, "border-width": width}


def media_split(css, at="@media"):
    """([text outside the `at` blocks], [each block's body]) of a sheet, comments dropped."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    outside, inside, i = [], [], 0
    while (start := css.find(at, i)) != -1:
        outside.append(css[i:start])
        body = j = css.index("{", start) + 1
        depth = 1
        while depth:
            depth += {"{": 1, "}": -1}.get(css[j], 0)
            j += 1
        inside.append(css[body:j - 1])
        i = j
    outside.append(css[i:])
    return outside, inside


def css_rules(css):
    """[(selector, [(property, value)])] of a sheet outside its @media blocks, in order."""
    kept, _ = media_split(css)
    rules = []
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", "".join(kept)):
        decls = [(m[1], m[2].strip()) for m in re.finditer(r"([\w-]+)\s*:\s*([^;]+)", body)]
        rules += [(sel.strip(), decls) for sel in selectors.split(",")]
    return rules


def cascade(rules, pattern, classes, expand):
    """{property: value} for an element with `classes`, over the rules whose selector fully
    matches `pattern` (its `classes` group a run of .class): the most classes win, then the later."""
    won = {}
    for selector, decls in rules:
        m = re.fullmatch(pattern, selector)
        if m is None:
            continue
        need = set(m["classes"].split(".")[1:])
        if not need <= set(classes):
            continue
        for prop, value in decls:
            for p, v in expand(prop, value):
                if p not in won or len(need) >= won[p][0]:
                    won[p] = (len(need), v)
    return {p: v for p, (_, v) in won.items()}


def week_expand(prop, value):
    if prop == "border":
        width, style, colour = value.split()
        return [("border-width", width), ("border-style", style), ("border-color", colour)]
    return [(prop, value)] if prop in ("background", "border-color", "border-width", "border-style") else []


def template_css(name):
    return re.search(r"<style>(.*)</style>", (TEMPLATES / name).read_text(encoding="utf-8"), flags=re.S)[1]


@functools.cache
def week_rules():
    return tuple(css_rules(template_css("week.html")))


def week_decls(member):
    """{property: value} week.html's rules outside @media give `member` by name, the later winning."""
    return {p: v for sel, decls in week_rules() if sel == member for p, v in decls}


def week_look(classes):
    return cascade(week_rules(), r"\.leaf(?P<classes>(?:\.[\w-]+)*)", classes, week_expand)


def test_week_box_look_has_no_ancestor_rules():
    """week_look reads only bare .leaf selectors, so no rule may reach a box's fill or outline through an ancestor."""
    for selector, decls in week_rules():
        last = re.split(r"[\s>+~]+", selector.strip())[-1]
        if ".leaf" in last and last != selector.strip():
            assert not [p for p, _ in decls if p == "background" or p.startswith("border")], selector


def look_key(classes):
    slack = next((c for c in classes if c in SLACK_CLASSES), None)
    state = next(c for c in classes if c.startswith("st-"))
    return slack, state, "xsite" in classes


def test_week_box_css_combinations(tmp_path):
    _, t, boxes = leaf_boxes(tmp_path)
    seen = set()
    for lines in boxes.values():
        for i in lines:
            classes = t.elements[i]["classes"]
            seen.add(look_key(classes))
            assert week_look(classes) == expected_look(*look_key(classes)), classes
    assert len(seen) >= 6
    assert {("crit", "st-wip", False), ("crit", "st-stuck", False), (None, "st-pending", True)} <= seen


# A thinking-only leaf beside the 48 boxes, outside `combos` (#106).
THINK_ONLY = "Issue-49"


def week_matrix():
    """(page, keys, combos): a week box for every slack x state x xsite cell, plus THINK_ONLY."""
    combos = [(slack, state, xsite) for slack in (*SLACK_CLASSES, None)
              for state in (*STATE_CLASSES.values(), STATE_FALLBACK) for xsite in (False, True)]
    keys = [f"Issue-{n}" for n in range(1, len(combos) + 1)]
    plan = make_plan(days=[day(HORIZON[0], [block(1, "alpha", [(key, 1.0) for key in [*keys, THINK_ONLY]])])],
                     leaves=[leaf_record("alpha", key, state=STATE_OF[state]) for key, (_, state, _) in zip(keys, combos)]
                     + [leaf_record("alpha", THINK_ONLY)],
                     sites=[site_record("alpha")])
    result = make_result([("alpha", key, "T", None, {"waits_on_other_site": xsite})
                          for key, (_, _, xsite) in zip(keys, combos)]
                         + [("alpha", THINK_ONLY, "T", None, {"models": Models("opus", None, "wbs")})],
                         page_models={"alpha": {"leaves": [{"key": key, "sclass": slack}
                                                           for key, (slack, _, _) in zip(keys, combos)]}})
    return render_week(plan, result, STAMP), keys, combos


def test_week_box_m_none_band():
    """A thinking-only leaf's check half is the empty m-none half, ruled once in week.html (#106)."""
    t = tree(week_matrix()[0])
    assert week_box(t, leaf_lines(t, THINK_ONLY)[0])["band"] == [("think opus", ["m-opus"]), ("check none", ["m-none"])]
    assert [sel for sel, _ in week_rules() if sel == ".band.m-none"] == [".band.m-none"]


def test_week_box_css_full_matrix():
    html, keys, combos = week_matrix()
    t = tree(html)
    assert len(combos) == 48
    for key, combo in zip(keys, combos):
        (i,) = leaf_lines(t, key)
        classes = t.elements[i]["classes"]
        assert look_key(classes) == combo, key
        assert week_look(classes) == expected_look(*combo), combo


def test_worksite_css_agrees_with_week_table():
    # Dash-dot on an SVG stroke is double on a CSS border: the one style no other state uses (#106).
    dash = {None: "solid", "6 3": "dashed", "2 3": "dotted", "8 3 2 3": "double"}
    rules = css_rules(template_css("worksite.html"))

    def fill(prop, value):
        return [("background", value)] if prop == "fill" else []

    def outline(prop, value):
        if prop == "stroke-dasharray":
            return [("border-style", dash[value])]
        return {"stroke": [("border-color", value)], "stroke-width": [("border-width", f"{value}px")]}.get(prop, [])

    for slack in (*SLACK_CLASSES, None):
        for state in (*STATE_CLASSES.values(), STATE_FALLBACK):
            for xsite in (False, True):
                classes = [c for c in (slack, state, "xsite" if xsite else None) if c]
                got = cascade(rules, r"\.node(?P<classes>(?:\.[\w-]+)*) \.box", classes, fill)
                got |= {"border-style": "solid"} | cascade(rules, r"\.node(?P<classes>(?:\.[\w-]+)*) \.outline",
                                                            classes, outline)
                assert got == expected_look(slack, state, xsite), classes
    # The flag is a mark of its own on both pages (#106).
    assert len([s for s, _ in rules if s == ".xmark"]) == 1
    mark, edge = (week_decls(".leaf.xsite::after"), week_decls(".leaf.xsite::before"))
    # The legend swatch is drawn by the same rules.
    assert (mark, edge) == (week_decls(".sw.xsite-k::after"), week_decls(".sw.xsite-k::before"))
    assert "var(--xsite)" in mark["border-color"]
    # A sheet-coloured edge under the mark, larger than it, so the mark reads on a crit (red) fill
    # by its edge, not by hue alone, as the worksite .xmark's --sheet stroke does.
    assert "var(--sheet)" in edge["border-color"]
    size = {name: int(re.fullmatch(r"0 (\d+)px \d+px 0", d["border-width"])[1]) for name, d in
            (("mark", mark), ("edge", edge))}
    assert size["edge"] > size["mark"]


# --- AC 2: the as-of date is not a working day ---------------------------------------------


def test_as_of_not_working_day(tmp_path):
    t = tree(fixture_page(tmp_path, "binds_lanes", config={"as_of": "2026-01-17"}))
    assert with_attr(t, "data-today") == []
    assert len(with_attr(t, "data-day")) == 10
    assert texts(t, "p", ["not-working"]) == [
        "the as-of date 2026-01-17 is not a working day; the plan starts Monday 2026-01-19"]


# --- AC 4: needs, rates, tags and bases ------------------------------------------------------


@pytest.mark.verifies("gantry:FR-18")
def test_tags_and_bases(tmp_path):
    alpha = wbs_md(leaf(1, est="2h", h=2), leaf(2, est="2h"))
    t = tree(fixture_page(tmp_path, "binds_lanes", wbs={"alpha": alpha}))
    assert texts(t, "span", ["need"], leaf_lines(t, "Issue-1")[0]) == ["need 2, scored"]
    (line,) = leaf_lines(t, "Issue-2")[:1]
    (need,) = texts(t, "span", ["need"], line)
    assert need.endswith(", estimated")
    (basis,) = texts(t, "span", ["basis"], line)
    assert "no model tiers or flags recorded" in basis
    plan = make_plan(days=[day(HORIZON[0], [block(1, "alpha", [("Issue-1", 1.0), ("Issue-2", 1.0)])])],
                     leaves=[leaf_record("alpha", "Issue-1", need=None, rate=0.3, tag="measured"),
                             leaf_record("alpha", "Issue-2", need=None, rate=0.2, tag="declared")],
                     sites=[site_record("alpha")])
    t = tree(render_week(plan, make_result(), STAMP))
    assert [texts(t, "span", ["need"], leaf_lines(t, key)[0]) for key in ("Issue-1", "Issue-2")] == [
        ["0.3 h per agent hour, measured"], ["0.2 h per agent hour, declared"]]
    assert [attr(t, leaf_lines(t, key)[0], "data-tag") for key in ("Issue-1", "Issue-2")] == ["measured", "declared"]


def test_mapping_line():
    t = tree(render_week(make_plan(), make_result(), STAMP))
    assert texts(t, "p", ["mapping"]) == [
        "attention mapping: 0, 0.1, 0.25, 0.5, 1 operator hours per agent hour for needs 0 to 4, default"]
    mapping = {"values": [0.0, 1e-06, 0.3, 0.6, 20.0], "source": "portfolio_file", "rejected": None}
    t = tree(render_week(make_plan(mapping=mapping), make_result(), STAMP))
    assert texts(t, "p", ["mapping"]) == [
        "attention mapping: 0, 0.000001, 0.3, 0.6, 20 operator hours per agent hour for needs 0 to 4, "
        "from the portfolio file"]
    mapping = {"values": [0.0, 0.1, 0.25, 0.5, 1.0], "source": "default", "rejected": "need 4 is above 1"}
    t = tree(render_week(make_plan(mapping=mapping), make_result(), STAMP))
    assert texts(t, "p", ["mapping"])[1:] == ["the portfolio file's mapping was not used: need 4 is above 1"]


def test_rate_text():
    assert [week.rate_text(r) for r in (1e-06, 20.0, 0.25, 0.0, 0.1)] == ["0.000001", "20", "0.25", "0", "0.1"]


# --- AC 5: the count line -------------------------------------------------------------------


@pytest.mark.verifies("gantry:FR-7")
def test_count_line():
    def page(n):
        days = [day(d, [block(1, "alpha", [("Issue-1", 1.0)])]) for d in HORIZON[:3]]
        plan = make_plan(days=days, unestimated_planned=n, sites=[site_record("alpha")],
                         leaves=[leaf_record("alpha", "Issue-1", unestimated=n > 0, days=HORIZON[:3])])
        return tree(render_week(plan, make_result(), STAMP))

    t = page(1)
    count = one(t, "data-unestimated")
    assert (attr(t, count, "data-unestimated"), text_of(t, count)) == ("1", "Includes 1 unestimated leaf")
    assert len(find(t, "span", ["unest"])) == 3
    t = page(2)
    assert text_of(t, one(t, "data-unestimated", "2")) == "Includes 2 unestimated leaves"
    t = page(0)
    assert text_of(t, one(t, "data-unestimated", "0")) == ""


# --- AC 7: binding, rule and capacity ----------------------------------------------------------


@pytest.mark.verifies("gantry:FR-19")
@pytest.mark.parametrize(("base", "pool"), [("binds_attention", ATTENTION), ("binds_lanes", LANES)])
def test_binding_on_fixtures(tmp_path, base, pool):
    t = tree(fixture_page(tmp_path, base))
    line = one(t, "data-figure", "binding")
    assert text_of(t, line) == f"binding: {pool} (ran out first on Monday 2026-01-19)"
    assert attr(t, line, "data-source") == "week plan as of 2026-01-19"


@pytest.mark.verifies("gantry:FR-19")
def test_no_pool_ran_out(tmp_path):
    t = tree(fixture_page(tmp_path, "continues"))
    assert text_of(t, one(t, "data-figure", "binding")) == "no pool ran out in the planned week"


def test_rule_and_capacity_on_every_fixture(tmp_path):
    ran = 0
    for base in FIXTURE_NAMES:
        t = tree(fixture_page(tmp_path, base))
        assert texts(t, "p", ["rule"]) == [
            "fair share by intended shares (Gantry v1); devagent's forecast (mtibbits/devagent#745) may allocate "
            "differently"], base
        assert texts(t, "p", ["capacity"]) == [
            "capacity from: operator attention hours: portfolio file; agent lanes: portfolio file"], base
        ran += 1
    assert ran == 14


# --- AC 8: share-less sites, notes, P0 and reasons ---------------------------------------------


def shareless_lines(t):
    return texts(t, "p", ["shareless"]) + texts(t, "li", within=one(t, "id", "shareless")) if find(
        t, "p", ["shareless"]) else []


def test_shareless_no_share(tmp_path):
    t = tree(fixture_page(tmp_path, "no_share"))
    assert shareless_lines(t) == [
        "2 sites have no intended share set; they are planned only into capacity left after the sites with shares",
        "c: on every planned day", "d: on every planned day"]


def test_shareless_partial_days():
    plan = make_plan(sites=[site_record("x", shareless=HORIZON[:2]), site_record("y")])
    t = tree(render_week(plan, make_result(pages=("x", "y")), STAMP))
    assert shareless_lines(t) == [
        "1 site has no intended share set; it is planned only into capacity left after the sites with shares",
        "x: on Monday 2026-01-19, Tuesday 2026-01-20"]


def test_no_allocation_note_only(tmp_path):
    result, page = fixture_build(tmp_path, "no_allocation")
    t = tree(page)
    assert shareless_lines(t) == []
    assert texts(t, "li", within=one(t, "id", "notes")) == [note["text"] for note in result.plan.notes]
    assert len(result.plan.notes) == 10


def test_p0_list(tmp_path):
    result, page = fixture_build(tmp_path, "p0")
    t = tree(page)
    box = one(t, "id", "p0")
    lines = find(t, "li", ["p0-leaf"], box)
    expected = [(s["name"], entry["key"]) for s in result.plan.sites for entry in s["p0"]]
    assert [(attr(t, i, "data-site"), attr(t, i, "data-leaf")) for i in lines] == expected
    assert all(find(t, "a", within=i) for i in lines)
    held = {(attr(t, i, "data-site"), attr(t, i, "data-leaf")): texts(t, "span", ["held"], i) for i in lines}
    assert held[("a", "Issue-3")] == ["held by b:Issue-3"]
    assert held[("a", "Issue-1")] == []
    assert "wbs order" not in " ".join(texts(t, "p", within=box))
    assert texts(t, "p", within=box) == [week.P0_CAPTION]


def test_no_p0_box_without_p0(tmp_path):
    assert with_attr(tree(fixture_page(tmp_path, "two_sites")), "id", "p0") == []


@pytest.mark.parametrize("base", ["states", "cross_site", "cross_site_cycle"])
def test_unplanned_reasons_in_words(tmp_path, base):
    result, page = fixture_build(tmp_path, base)
    t = tree(page)
    count = 0
    for s in result.plan.sites:
        box = site_box(t, s["name"])
        for entry in s["unplanned"]:
            if entry["reason"] == "beyond_horizon":
                continue
            (line,) = [i for i in with_attr(t, "data-unplanned", entry["reason"], box)
                       if attr(t, i, "data-leaf") == entry["key"]]
            assert texts(t, "span", ["reason"], line) == [week.REASON_TEXTS[entry["reason"]]]
            assert render.reason_class(entry["reason"]) in t.elements[line]["classes"]
            count += 1
    assert count == sum(1 for s in result.plan.sites for e in s["unplanned"] if e["reason"] != "beyond_horizon")
    assert count > 0


def forty_beyond():
    others = [r for r in UNPLANNED_REASONS if r != "beyond_horizon"]
    unplanned = [(f"Issue-{n}", "beyond_horizon") for n in range(1, 41)]
    unplanned += [(f"Issue-{41 + n}", reason) for n, reason in enumerate(others)]
    plan = make_plan(sites=[site_record("alpha", unplanned=unplanned)])
    result = make_result([("alpha", key, f"Title {key}", None) for key, _ in unplanned])
    return plan, result, others


def test_beyond_horizon_count():
    plan, result, others = forty_beyond()
    t = tree(render_week(plan, result, STAMP))
    count = one(t, "data-beyond", "40")
    assert text_of(t, count) == "40 leaves beyond the 10 days"
    (listed,) = find(t, "ul", ["beyond-list"])
    items = with_attr(t, "data-unplanned", "beyond_horizon", listed)
    assert len(items) == 40 and all(find(t, "a", within=i) for i in items)
    assert all("why-beyond" in t.elements[i]["classes"] for i in items)
    words = [i for i in with_attr(t, "data-unplanned") if attr(t, i, "data-unplanned") != "beyond_horizon"]
    assert [attr(t, i, "data-unplanned") for i in words] == others
    assert [texts(t, "span", ["reason"], i) for i in words] == [[week.REASON_TEXTS[r]] for r in others]
    # A paused site's leaves read so (#39): the reason is known to the page, with its own class.
    assert others[0] == "paused" and len(others) == 8
    assert texts(t, "span", ["reason"], words[0]) == ["paused in devagent's capacity declaration"]
    assert "why-paused" in t.elements[words[0]]["classes"]
    assert all(attr(t, find(t, "a", within=i)[0], "href").startswith("sites/alpha.html#leaf-") for i in words)


def test_beyond_only_site_has_no_nothing_line():
    plan = make_plan(sites=[site_record("alpha", unplanned=[("Issue-1", "beyond_horizon")])])
    t = tree(render_week(plan, make_result(), STAMP))
    assert text_of(t, one(t, "data-beyond", "1")) == "1 leaf beyond the 10 days"
    assert texts(t, "p", ["none"], one(t, "id", "unplanned")) == []


def test_beyond_extremes(tmp_path):
    t = tree(fixture_page(tmp_path, "states"))
    b = site_box(t, "b")
    assert texts(t, "p", ["none"], b) == ["no unplanned leaves"]
    assert with_attr(t, "data-beyond", within=b) == [] and find(t, "button", within=b) == []
    t = tree(fixture_page(tmp_path, "no_share"))
    c = site_box(t, "c")
    assert text_of(t, one(t, "data-beyond", within=c)) == "1 leaf beyond the 10 days"
    t = tree(demo(tmp_path / "demo")[1])
    orchard = site_box(t, "orchard")
    assert with_attr(t, "data-beyond", within=orchard) == []
    assert len(with_attr(t, "data-unplanned", within=orchard)) == 5


def test_day_extremes(tmp_path):
    result, page = fixture_build(tmp_path, "binds_lanes")
    t = tree(page)
    blockless = [d["date"] for d in result.plan.days if not d["blocks"]]
    assert len(blockless) == 9
    none_days = [attr(t, i, "data-day") for i in with_attr(t, "data-day") if find(t, "p", ["none"], i)]
    assert none_days == blockless
    assert all(not with_attr(t, "data-block", within=i) for i in with_attr(t, "data-day")
               if attr(t, i, "data-day") in blockless)
    assert all(texts(t, "p", ["none"], i) == ["no block planned"] for i in with_attr(t, "data-day")
               if attr(t, i, "data-day") in blockless)
    result, page = demo(tmp_path / "demo")
    t = tree(page)
    lanes_days = [d["date"] for d in result.plan.days if d["lanes_row"]]
    assert len(lanes_days) == 2
    assert [attr(t, t.elements[i]["parent"], "data-day") for i in with_attr(t, "data-lanes")] == lanes_days
    assert all(len(find(t, "p", ["left"], i)) == 1 for i in with_attr(t, "data-day"))


def test_shareless_one_site(tmp_path):
    t = tree(demo(tmp_path)[1])
    assert shareless_lines(t) == [
        "1 site has no intended share set; it is planned only into capacity left after the sites with shares",
        "lighthouse: on every planned day"]


def test_unknown_reason_as_text():
    plan = make_plan(sites=[site_record("alpha", unplanned=[("Issue-1", "later_reason")])])
    t = tree(render_week(plan, make_result(), STAMP))
    (line,) = with_attr(t, "data-unplanned", "later_reason")
    assert texts(t, "span", ["reason"], line) == ["not planned: later_reason"]
    assert "why-other" in t.elements[line]["classes"]


# --- the cycles across sites (#167) -----------------------------------------------------------


def cycle_entry(*leaves):
    """A `cross_site_cycle` report entry of (site, key) pairs."""
    return {"kind": planner.CROSS_SITE_CYCLE, "leaves": [{"site": site, "key": key} for site, key in leaves],
            "text": None}


def cycle_groups(t):
    """The cycles block's groups, in page order: (the group's own line, its leaf lines)."""
    block = one(t, "id", "cross-site-cycles")
    (groups,) = [i for i in children(t, block) if t.elements[i]["tag"] == "ul"]
    found = []
    for group in children(t, groups):
        (members,) = children(t, group)
        line = text_of(t, group)
        assert line.endswith(text_of(t, members))
        found.append((line.removesuffix(text_of(t, members)), children(t, members)))
    return found


def group_leaves(t):
    return [[(attr(t, i, "data-site"), attr(t, i, "data-leaf")) for i in leaves] for _, leaves in cycle_groups(t)]


def test_cycles_across_sites_on_fixture(tmp_path):
    result, page = fixture_build(tmp_path, "cross_site_cycle")
    t = tree(page)
    section = one(t, "id", "unplanned")
    block = one(t, "id", "cross-site-cycles")
    head = children(t, section)[0]
    assert (t.elements[head]["tag"], text_of(t, head)) == ("h2", "Unplanned leaves")
    assert next_sibling(t, head) == block
    assert texts(t, "h3", within=block) == ["Cycles across sites"]
    assert group_leaves(t) == [[(leaf["site"], leaf["key"]) for leaf in entry["leaves"]]
                               for entry in result.plan.report]
    groups = cycle_groups(t)
    assert [line for line, _ in groups] == ["3 leaves wait on each other, directly or not",
                                            "2 leaves wait on each other, directly or not"]
    assert [[texts(t, "span", ["key"], i) for i in leaves] for _, leaves in groups] == [
        [["a:Issue-1"], ["a:Issue-2"], ["b:Issue-1"]], [["a:Issue-5"], ["b:Issue-7"]]]
    for i in (i for _, leaves in groups for i in leaves):
        site, key = attr(t, i, "data-site"), attr(t, i, "data-leaf")
        (listed,) = with_attr(t, "data-leaf", key, site_box(t, site))
        (link,), (listed_link,) = find(t, "a", within=i), find(t, "a", within=listed)
        assert (text_of(t, link), attr(t, link, "href")) == (text_of(t, listed_link), attr(t, listed_link, "href"))


def test_cycles_keep_the_plans_order():
    cycles = [[("beta", "Issue-9"), ("alpha", "Issue-2"), ("alpha", "Issue-1")],
              [("alpha", "Issue-4"), ("beta", "Issue-3")]]
    plan = make_plan(sites=[site_record("alpha"), site_record("beta")],
                     report=[cycle_entry(*leaves) for leaves in cycles])
    result = make_result([(site, key, f"{site} title {key}", None) for leaves in cycles for site, key in leaves])
    t = tree(render_week(plan, result, STAMP))
    assert group_leaves(t) == cycles
    # beta's page was not written: its leaves' titles are not links.
    for i in (i for _, leaves in cycle_groups(t) for i in leaves):
        site, key = attr(t, i, "data-site"), attr(t, i, "data-leaf")
        links = [(text_of(t, a), attr(t, a, "href")) for a in find(t, "a", within=i)]
        title = f"{site} title {key}"
        assert links == ([(title, leaf_href(site, key, from_top=True))] if site == "alpha" else [])
        assert texts(t, "span", ["title"], i) == ([] if site == "alpha" else [title])


def test_cycle_member_keeps_its_own_reason():
    plan = make_plan(sites=[site_record("alpha", unplanned=[("Issue-1", "parked")]),
                            site_record("beta", unplanned=[("Issue-2", "cross_site_cycle")])],
                     report=[cycle_entry(("alpha", "Issue-1"), ("beta", "Issue-2"))])
    t = tree(render_week(plan, make_result(), STAMP))
    assert group_leaves(t) == [[("alpha", "Issue-1"), ("beta", "Issue-2")]]
    assert texts(t, "span", ["reason"], one(t, "id", "cross-site-cycles")) == []
    assert texts(t, "span", ["reason"], site_box(t, "alpha")) == ["parked"]


def test_only_a_cycle_draws_the_block(tmp_path):
    pages = {base: fixture_page(tmp_path / base, base) for base in FIXTURE_NAMES}
    assert [base for base, page in pages.items() if with_attr(tree(page), "id", "cross-site-cycles")] == [
        "cross_site_cycle"]
    result, page = fixture_build(tmp_path / "no-plan", "cross_site_cycle", config={"portfolio_file": None})
    assert (result.plan.status, result.plan.report) == ("no_plan", [])
    assert with_attr(tree(page), "id", "cross-site-cycles") == []


def test_cycles_leave_the_capacity_lines_alone():
    invalid, unknown, later = "a broken rule", "an unknown key", "a later kind's line"
    plan = make_plan(sites=[site_record("alpha"), site_record("beta")],
                     report=[{"kind": planner.CAPACITY_INVALID, "leaves": [], "text": invalid},
                             {"kind": planner.CAPACITY_UNKNOWN_KEY, "leaves": [], "text": unknown},
                             {"kind": "later_kind", "leaves": [{"site": "alpha", "key": "Issue-8"}], "text": later},
                             cycle_entry(("alpha", "Issue-1"), ("beta", "Issue-2"))])
    page = render_week(plan, make_result(), STAMP)
    t = tree(page)
    assert list_lines(t, "capacity-violations") == [invalid]
    assert list_lines(t, "capacity-warnings") == [unknown]
    assert group_leaves(t) == [[("alpha", "Issue-1"), ("beta", "Issue-2")]]
    # The embedded data holds every line too, so count in the visible text.
    assert [visible_text(page).count(line) for line in (invalid, unknown, later)] == [1, 1, 0]


# --- AC 10: per site --------------------------------------------------------------------------


def site_rows(t):
    """Each per-site row's cells as text; the site cell's is its name, without the ratio line (#40)."""
    table = one(t, "id", "per-site")
    rows = []
    for r in find(t, "tr", within=table):
        cells = find(t, "td", within=r)
        if cells:
            (name,) = texts(t, "span", ["site-name"], cells[0])
            rows.append([name] + [text_of(t, c) for c in cells[1:]])
    return rows


@pytest.mark.verifies("gantry:FR-26")
def test_per_site_rows(tmp_path):
    t = tree(fixture_page(tmp_path, "two_sites"))
    assert texts(t, "th", within=one(t, "id", "per-site")) == [
        "site", "share on Monday 2026-01-19", "operator attention hours", "agent lanes"]
    assert site_rows(t) == [["a", "50%", "28 h charged, 30 h target", "26.75 h charged, 28.63 h target"],
                            ["b", "50%", "32 h charged, 30 h target", "30.5 h charged, 28.63 h target"]]
    t = tree(fixture_page(tmp_path, "states"))
    assert site_rows(t) == [["a", "50%", "1.75 h charged, 0.88 h target", "15 h charged, 7.5 h target"],
                            ["b", "50%", "2.15 h charged, 3.03 h target", "12 h charged, 19.5 h target"]]
    plan = make_plan(sites=[site_record("x", share=100 / 3), site_record("y", shareless=HORIZON)])
    t = tree(render_week(plan, make_result(pages=("x", "y")), STAMP))
    assert [row[:2] for row in site_rows(t)] == [["x", "33.33%"], ["y", "no intended share set"]]


def test_share_text():
    assert [week.share_text(s) for s in (50.0, 100 / 3, 200 / 3, 100.0)] == ["50%", "33.33%", "66.67%", "100%"]


# --- AC 11: no plan -----------------------------------------------------------------------------


@pytest.mark.parametrize(("key", "case", "changes"), NO_PLAN_CASES, ids=[f"{k}: {c}" for k, c, _ in NO_PLAN_CASES])
def test_no_plan_pages(tmp_path, key, case, changes):
    result, page = fixture_build(tmp_path, "binds_lanes", **changes)
    assert result.plan.status == "no_plan"
    t = tree(page)
    assert text_of(t, one(t, "id", "no-plan")) == "no week plan: " + NO_PLAN[key]
    assert texts(t, "p", ["stamp"]) == [result.stamp]
    for name in ("data-day", "data-figure", "data-unestimated"):
        assert with_attr(t, name) == [], name
    assert with_attr(t, "id", "lines") == [] and with_attr(t, "id", "per-site") == []
    # test_no_plan_has_no_legend (#170): the legend is shown only with a plan.
    assert with_attr(t, "id", "legend") == []


def test_no_plan_cases_cover_every_reason():
    assert len(NO_PLAN_CASES) == 15
    # The four reasons a devagent capacity declaration adds (#39) are CAPACITY_NO_PLAN_CASES', on
    # their own installation: test_capacity_no_plan_pages has their pages.
    assert len({key for key, _, _ in NO_PLAN_CASES}) == 5
    assert {key for key, _, _ in NO_PLAN_CASES} | {key for key, _, _, _ in CAPACITY_NO_PLAN_CASES} == set(NO_PLAN)
    assert len(NO_PLAN) == 9


# --- safety, attributes and invariants -----------------------------------------------------------


def built_week_pages(tmp_path):
    plan, result, _ = forty_beyond()
    pages = {"demo": demo(tmp_path / "demo")[1], "forty-beyond": render_week(plan, result, STAMP),
             "no-plan": fixture_page(tmp_path, "binds_lanes", config={"portfolio_file": None})}
    pages.update({base: fixture_page(tmp_path, base) for base in FIXTURE_NAMES})
    return pages


def test_new_attrs_all_used(tmp_path):
    plan, result, _ = forty_beyond()
    used = set()
    for page in (demo(tmp_path)[1], render_week(plan, result, STAMP)):
        used |= {name for el in tree(page).elements for name in el["attrs"]}
    assert set(NEW_ATTRS) <= used
    assert set(NEW_ATTRS) <= set(RULES["allowed_attrs"])


def test_render_does_not_change_plan(tmp_path):
    result = sample_build(tmp_path)
    before = copy.deepcopy(asdict(result.plan))
    render_week(result.plan, result, result.stamp)
    assert asdict(result.plan) == before


@pytest.mark.verifies("gantry:QA-5", "gantry:SR-2")
def test_page_is_safe_static(tmp_path):
    pages = built_week_pages(tmp_path)
    assert len(pages) == 17
    for name, page in pages.items():
        assert_no_external_resources(page)
        assert_page_safe(page, [])
        assert page.startswith("<!doctype html>\n"), name
        assert page.count('<p class="label stamp">') == 1, name


def test_data_block_covers_named_leaves(tmp_path):
    result, page = demo(tmp_path)
    data = assert_page_safe(page, [])
    assert set(data) == {"stamp", "plan", "leaves", "not_built"}
    assert data["plan"] == json.loads(json.dumps(asdict(result.plan)))
    named = {(entry["site"], entry["key"]) for entry in result.plan.leaves}
    named |= {(s["name"], e["key"]) for s in result.plan.sites for e in [*s["unplanned"], *s["p0"]]}
    assert {(site, key) for site, key, *_ in data["leaves"]} == named
    # Each named leaf's priority and model tiers, from the inputs leaf the box reads (#170).
    leaves = {(site, leaf.key): leaf for site, i in result.inputs.items() for leaf in i.data.leaves}
    entries = {(site, key): rest for site, key, *rest in data["leaves"]}
    assert all(len(rest) == 5 for rest in entries.values())
    for site, key in placed_nodes(result.plan):
        leaf = leaves[(site, key)]
        tiers = [None, None]
        if leaf.models is not None and (leaf.models.thinking or leaf.models.checking):
            tiers = [leaf.models.thinking or None, leaf.models.checking or None]
        assert entries[(site, key)][2:] == [leaf.priority, *tiers], (site, key)
    assert any(rest[3] is not None for rest in entries.values())
    assert data["not_built"] == [["bakery", NO_WBS_REASON],
                                 ["marsh", UNREADABLE_REASON]]


@pytest.mark.parametrize("name", ["demo", "forty-beyond", "hostile"])
def test_week_classes_come_from_fixed_sets(tmp_path, name):
    plan, result, _ = forty_beyond()
    page = {"demo": lambda: demo(tmp_path)[1], "forty-beyond": lambda: render_week(plan, result, STAMP),
            "hostile": lambda: render_week(*hostile_plan_and_result(), STAMP)}[name]()
    used = {c for el in tree(page).elements for c in el["classes"]}
    assert used - ALLOWED_CLASSES == set()


def test_visible_text_has_no_record_markup(tmp_path):
    # Titles are text: a demo page shows no raw angle bracket from a record.
    assert "<script" not in visible_text(demo(tmp_path)[1])


# --- the page script: 5 or 10 days, the beyond lists (AC 6, AC 9; D3) ------------------------


def write(tmp_path, page, name="week.html"):
    path = tmp_path / name
    path.write_bytes(page.encode("utf-8"))
    return path


def shown_days(page):
    return [("gone" not in d.classes) for d in page.query("[data-day]")]


def pressed(page):
    return {b.attrs["data-value"]: b.attrs.get("aria-pressed") for b in page.query("button[data-control]")
            if b.attrs["data-control"] == "days"}


def test_days_control_on_demo(node, tmp_path):
    _, html = demo(tmp_path / "demo")
    with open_page(write(tmp_path, html)) as page:
        assert shown_days(page) == [True] * 5 + [False] * 5
        assert pressed(page) == {"5": "true", "10": "false"}
        first = [(e.tag, e.attrs) for e in page.query("[data-block], li[data-leaf]")]
        page.drive("days", "10")
        assert shown_days(page) == [True] * 10
        assert pressed(page) == {"5": "false", "10": "true"}
        page.drive("days", "5")
        assert shown_days(page) == [True] * 5 + [False] * 5
        assert pressed(page) == {"5": "true", "10": "false"}
        assert [(e.tag, e.attrs) for e in page.query("[data-block], li[data-leaf]")] == first
        assert all("gone" not in b.classes for b in page.query("button[data-control]"))


def test_count_line_unchanged_by_control(node, tmp_path):
    _, html = demo(tmp_path / "demo")
    with open_page(write(tmp_path, html)) as page:
        before = page.query("[data-unestimated]")
        page.drive("days", "10")
        assert page.query("[data-unestimated]") == before
        assert len(before) == 1


def test_beyond_control(node, tmp_path):
    plan, result, _ = forty_beyond()
    with open_page(write(tmp_path, render_week(plan, result, STAMP))) as page:
        (listed,) = page.query("#beyond-1")
        assert "gone" in listed.classes
        (button,) = [b for b in page.query("button[data-control]") if b.attrs["data-control"] == "beyond-1"]
        assert (button.attrs["aria-expanded"], button.text) == ("false", "show or hide")
        page.drive("beyond-1", "toggle")
        (listed,) = page.query("#beyond-1")
        assert "gone" not in listed.classes and len(page.query("#beyond-1 li")) == 40
        assert [b.attrs["aria-expanded"] for b in page.query("button[data-control]")
                if b.attrs["data-control"] == "beyond-1"] == ["true"]
        page.drive("beyond-1", "toggle")
        assert "gone" in page.query("#beyond-1")[0].classes
        assert [b.attrs["aria-expanded"] for b in page.query("button[data-control]")
                if b.attrs["data-control"] == "beyond-1"] == ["false"]


def test_static_page_hides_only_controls(tmp_path):
    plan, result, _ = forty_beyond()
    demo_html = demo(tmp_path / "demo")[1]
    for html in (demo_html, render_week(plan, result, STAMP)):
        t = tree(html)
        assert ".gone { display: none; }" in texts(t, "style")[0]
        controls = with_attr(t, "data-control")
        assert controls and all("gone" in t.elements[i]["classes"] for i in controls)
        assert all(t.elements[i]["tag"] == "button" for i in controls)
        hidden = [i for i in find(t, classes=["gone"]) if i not in controls]
        assert hidden == []
    t = tree(demo_html)
    assert sorted(attr(t, i, "data-value") for i in with_attr(t, "data-control", "days")) == ["10", "5"]


# --- hostile values (AC 14) ------------------------------------------------------------------


# The box's own fields (#170), planted on the key leaf: a priority and a
# thinking model, each a HOSTILE member made unique, and a checking model
# short enough to render uncut; <b> is an allowed tag, so only the live
# page shows it was not made an element.
PRIO = HOSTILE[3] + " prio"
THINK = HOSTILE[5] + " think"
CHECK = "<b>x</b>"


def hostile_plan_and_result(page_models=None):
    """One plan and result planting HOSTILE by index: est [0] (in no other
    plant); title and note [1]; key and mapping.rejected [2]; site name and a
    beyond title [3]; reserved label and a waits_on_unplanned title [4];
    unknown reason [5], tag [6], state [7], tier [8]; basis [9]; pool name [10].
    The site name also reaches the lanes row, the P0 list (as site and
    holder) and the share-less lines; a not-built site carries [3] and [4];
    the mapping source is [5] and the allocation rule [9]. The key leaf
    also carries PRIO, THINK and CHECK. The report's one cycle names the
    key leaf (linked) and [9] on a site [4] with no page."""
    h = HOSTILE
    site, key = h[3], h[2]
    assert not any(h[0] in other for other in h[1:])
    plants = [*h, PRIO, THINK, CHECK]
    for value in (PRIO, THINK):
        assert sum(value in other for other in plants) == 1
    plan = make_plan(
        mapping={"values": [0.0, 0.1, 0.25, 0.5, 1.0], "source": h[5], "rejected": h[2]},
        allocation_rule=h[9],
        pools=[{"name": h[10], "capacity_source": "portfolio file", "days_run_out": [HORIZON[0]]},
               {"name": LANES, "capacity_source": "portfolio file", "days_run_out": []}],
        binding={"pool": h[10], "first_day": HORIZON[0], "text": h[10]},
        notes=[{"kind": "no_allocation", "date": HORIZON[0], "projects": [], "text": h[1]}],
        days=[day(HORIZON[0], [block(1, site, [(key, 1.0)])], [lane(site, "Issue-L", 4.0)],
                  reserved=[{"start": "09:00", "hours": 1.0, "label": h[4]}])],
        leaves=[leaf_record(site, key, tag=h[6], state=h[7], tier=h[8], basis=h[9], unestimated=True),
                leaf_record(site, "Issue-L", need=0, rate=0.0)],
        sites=[site_record(site, unplanned=[("Issue-B", "beyond_horizon"), ("Issue-W", "waits_on_unplanned"),
                                            ("Issue-U", h[5])],
                           p0=[{"key": key, "held_by": [site]}], shareless=[HORIZON[1]])],
        report=[cycle_entry((site, key), (h[4], h[9]))],
        unestimated_planned=1)
    planted = {"priority": PRIO, "models": Models(THINK, CHECK, "estimates_file")}
    result = make_result([(site, key, h[1], h[0], planted), (site, "Issue-B", h[3], None),
                          (site, "Issue-W", h[4], None)],
                         pages=(site,), not_built=[(h[3], h[4])], page_models=page_models)
    return plan, result


@pytest.mark.verifies("gantry:QA-5")
def test_week_hostile(node, tmp_path):
    plan, result = hostile_plan_and_result()
    html = render_week(plan, result, STAMP)
    assert_page_safe(html, [*HOSTILE, PRIO, THINK, CHECK])
    assert_no_external_resources(html)
    t = tree(html)
    assert texts(t, "span", ["reason"]).count("not planned: " + HOSTILE[5]) == 1
    (line,) = leaf_lines(t, HOSTILE[2])
    assert {"tag-other", "st-other", "tier-other"} <= set(t.elements[line]["classes"])
    assert texts(t, "span", ["unest"], line) == ["unestimated"]
    assert texts(t, "h4") == [HOSTILE[3]]
    assert texts(t, "span", ["held"]) == ["held by " + HOSTILE[3]]
    assert texts(t, "span", ["key"], one(t, "id", "cross-site-cycles")) == [
        f"{HOSTILE[3]}:{HOSTILE[2]}", f"{HOSTILE[4]}:{HOSTILE[9]}"]
    with open_page(write(tmp_path, html)) as page:
        page.drive("days", "10")
        page.drive("beyond-1", "toggle")
        # The cut priority and thinking model never render whole; CHECK renders as text.
        assert page.planted_nodes([*HOSTILE, PRIO, THINK, CHECK]) == Planted([], [], [HOSTILE[0], PRIO, THINK])


def test_week_hostile_page_model_path():
    plan, result = hostile_plan_and_result({HOSTILE[3]: {"leaves": [{"key": HOSTILE[2], "sclass": "crit"}]}})
    html = render_week(plan, result, STAMP)
    assert_page_safe(html, [*HOSTILE, PRIO, THINK, CHECK])
    t = tree(html)
    (line,) = leaf_lines(t, HOSTILE[2])
    assert "crit" in t.elements[line]["classes"]


def test_week_slack_class_from_a_fixed_set():
    """A page model's sclass reaches the box only as one of render's slack classes."""
    plan, result = hostile_plan_and_result({HOSTILE[3]: {"leaves": [{"key": HOSTILE[2], "sclass": HOSTILE[3]}]}})
    html = render_week(plan, result, STAMP)
    assert_page_safe(html, [*HOSTILE, PRIO, THINK, CHECK])
    t = tree(html)
    (line,) = leaf_lines(t, HOSTILE[2])
    classes = set(t.elements[line]["classes"])
    assert classes <= ALLOWED_CLASSES and not classes & set(SLACK_CLASSES)


def test_week_hostile_no_plan(node, tmp_path):
    plan = make_plan(status="no_plan", reason=HOSTILE[5], horizon_days=[], planned_week=[])
    html = render_week(plan, make_result(), STAMP)
    assert_page_safe(html, [HOSTILE[5]])
    with open_page(write(tmp_path, html)) as page:
        assert page.planted_nodes([HOSTILE[5]]) == Planted([], [], [])


# --- devagent's declared capacity (#39): the notes ----------------------------------------------

DEVAGENT = "devagent capacity declaration (this build machine)"
FROM_FILE = "capacity from: operator attention hours: portfolio file; agent lanes: portfolio file"
FROM_DEVAGENT = f"capacity from: operator attention hours: {DEVAGENT}; agent lanes: {DEVAGENT}"
SCALED_NOTE = ("devagent declares {total} a week; the portfolio file's weekdays after reserved blocks sum to {sum}; "
               "each day is scaled by {factor}")
CAPPED_NOTE = "{weekday}: {lost} of devagent's weekly hours do not fit in the day after its reserved blocks"
INVALID_NOTE = "devagent's capacity declaration is invalid; the portfolio file's capacity is used"
INVALID_NO_PLAN_NOTE = "devagent's capacity declaration is invalid"
RATIO_ZERO_NOTE = "devagent declares 0 operator hours per agent hour; unscored leaves run in lanes without blocks"
# The token keys of declares(), on every page of a declaration made by it and used.
TOKENS_NOTE = "token budget (not scheduled): 500000000 weighted_input_token_equivalents a week"
NO_PORTFOLIO = {"config": {"portfolio_file": None}}


def capacity_build(tmp_path, devagent, declaration="used", base=CAPACITY_INSTALL, **changes):
    """(plan, its page) of capacity/install, or of `base`, with `devagent` as
    its devagent config's text. The plan is plan_week's, with the declaration
    passed to it directly as the reader reads it, and `declaration` is what
    the plan must say it is."""
    result, portfolio, config = built(install(tmp_path, base, devagent=devagent, **changes))
    capacity = read_declared_capacity(result.roots, config.devagent_config)
    plan = plan_week(result, portfolio, config, capacity=capacity)
    assert plan.capacity["declaration"] == declaration
    return plan, render_week(plan, result, result.stamp)


def unscaled():
    """A portfolio file whose weekdays sum to the 20 h declares() declares: no day is scaled."""
    return capacity_portfolio("shape_20h")


def capacity_notes(t):
    """The capacity notes' paragraphs, in page order."""
    return texts(t, "p", ["capacity"])


def list_lines(t, name):
    """The lines of the list with the id `name`; None when the page has no such list."""
    found = with_attr(t, "id", name)
    assert len(found) <= 1
    return texts(t, "li", within=found[0]) if found else None


def test_capacity_source_lines(tmp_path):
    plan, html = capacity_build(tmp_path, declares(), portfolio=unscaled())
    assert plan.status == "planned" and capacity_notes(tree(html)) == [FROM_DEVAGENT, TOKENS_NOTE]
    # Nothing declared: the one line, as before.
    plan, html = capacity_build(tmp_path, capacity_config("not_declared"), "not_declared")
    assert plan.status == "planned" and capacity_notes(tree(html)) == [FROM_FILE]
    # An invalid declaration is not the source.
    plan, html = capacity_build(tmp_path, invalid_config(), "invalid")
    assert plan.status == "planned" and capacity_notes(tree(html))[0] == FROM_FILE
    # The no-plan page has the line only when the declaration is used: with no plan no other
    # capacity is used, so a page that named the portfolio file as the source would be wrong.
    plan, html = capacity_build(tmp_path, declares(), **NO_PORTFOLIO)
    assert plan.status == "no_plan" and capacity_notes(tree(html))[0] == FROM_DEVAGENT
    assert visible_text(html).count("capacity from:") == 1
    plan, html = capacity_build(tmp_path, invalid_config(), "invalid", **NO_PORTFOLIO)
    assert plan.status == "no_plan" and capacity_notes(tree(html)) == [INVALID_NO_PLAN_NOTE]
    assert [pool["capacity_source"] for pool in plan.pools] == ["portfolio file"] * 2
    assert "capacity from:" not in visible_text(html)
    plan, html = capacity_build(tmp_path, capacity_config("not_declared"), "not_declared", **NO_PORTFOLIO)
    assert "capacity from:" not in visible_text(html)
    t = tree(html)
    assert plan.status == "no_plan" and capacity_notes(t) == [] and week._capacity_notes(plan) == ""
    # With nothing declared the no-plan page is the reason and the stamp, as it was before #39.
    main = one(t, "class", "wrap")
    assert [(t.elements[i]["tag"], t.elements[i]["attrs"]) for i in children(t, main)] == [
        ("p", {"class": "label stamp"}), ("h1", {}), ("p", {"id": "no-plan"})]


@pytest.mark.verifies("gantry:FR-17")
def test_scaling_note(tmp_path):
    plan, html = capacity_build(tmp_path, declares(total=30), portfolio=unscaled())
    assert plan.capacity["attention"] == {"rule": "scaled", "total_hours": 30, "weekday_sum_hours": 20.0,
                                          "factor": 1.5, "weekdays_lost_to_cap": []}
    assert capacity_notes(tree(html)) == [
        FROM_DEVAGENT,
        "devagent declares 30 h a week; the portfolio file's weekdays after reserved blocks sum to 20 h; "
        "each day is scaled by 1.5",
        TOKENS_NOTE]
    # Hours as the page writes hours, the factor to four decimals: 20.375 h over 20 h is 1.01875.
    _, html = capacity_build(tmp_path, declares(total=20.375), portfolio=unscaled())
    assert capacity_notes(tree(html))[1] == SCALED_NOTE.format(total="20.38 h", sum="20 h", factor="1.0188")
    # Scaled down: the installation's own weekdays sum to 30 h.
    _, html = capacity_build(tmp_path, declares())
    assert capacity_notes(tree(html)) == [
        FROM_DEVAGENT, SCALED_NOTE.format(total="20 h", sum="30 h", factor="0.6667"), TOKENS_NOTE]


def test_factor_text():
    cases = [(1.5, "1.5"), (1.01875, "1.0188"), (2 / 3, "0.6667"), (3.75, "3.75"), (1.001, "1.001"), (0.999, "0.999"),
             (10080.0, "10080"), (2.0, "2")]
    assert [week.factor_text(factor) for factor, _ in cases] == [text for _, text in cases]
    # No scaled plan reads "scaled by 1" or "by 0". A factor other than 1 is more than 0.6 of a
    # minute off the weekday sum (planner.SCALING_TOLERANCE), which is at most seven 24-hour days;
    # and a day planned from a factor keeps at least half a minute of its 24 hours.
    nearest = float(planner.SCALING_TOLERANCE) / (7 * planner.DAY_MINUTES)
    assert [week.factor_text(1 + nearest), week.factor_text(1 - nearest)] == ["1.0001", "0.9999"]
    assert week.factor_text(0.5 / planner.DAY_MINUTES) == "0.0003"


def test_no_scaling_note_at_factor_1(tmp_path):
    # 20.01 h is within the tolerance of the weekdays' 20 h: the rule is `scaled` and the factor 1.
    for total in (20, 20.01):
        plan, html = capacity_build(tmp_path, declares(total=total), portfolio=unscaled())
        assert (plan.capacity["attention"]["rule"], plan.capacity["attention"]["factor"]) == ("scaled", 1), total
        assert capacity_notes(tree(html)) == [FROM_DEVAGENT, TOKENS_NOTE], total


def test_even_spread_note(tmp_path):
    plan, html = capacity_build(tmp_path, declares(total=30), portfolio=capacity_portfolio("no_hours"))
    assert plan.capacity["attention"] == {"rule": "even_spread", "total_hours": 30, "weekday_sum_hours": None,
                                          "factor": None, "weekdays_lost_to_cap": []}
    assert capacity_notes(tree(html)) == [
        FROM_DEVAGENT,
        "devagent declares 30 h a week; the portfolio file sets no attention_hours, so it is spread evenly over "
        "Monday to Friday",
        TOKENS_NOTE]


def test_cap_note(tmp_path):
    # one_day's Monday keeps 22 of its 30 h after its 2 reserved hours.
    plan, html = capacity_build(tmp_path, declares(total=30), portfolio=capacity_portfolio("one_day"))
    assert [(day["weekday"], day["attention_hours_lost_to_cap"]) for day in plan.days] == [("mon", 8)] * 10
    # Ten Mondays, one line.
    assert capacity_notes(tree(html)) == [
        FROM_DEVAGENT, SCALED_NOTE.format(total="30 h", sum="8 h", factor="3.75"),
        "Monday: 8 h of devagent's weekly hours do not fit in the day after its reserved blocks", TOKENS_NOTE]
    # One line per weekday with a loss, Monday first whatever day the plan starts on: 168 h
    # spread evenly are 33.6 h a day, 9.6 more than a day holds.
    plan, html = capacity_build(tmp_path, declares(total=168), portfolio=capacity_portfolio("no_hours"),
                                config={"as_of": "2026-01-21"})
    assert [day["weekday"] for day in plan.days[:5]] == ["wed", "thu", "fri", "mon", "tue"]
    assert capacity_notes(tree(html))[2:-1] == [
        CAPPED_NOTE.format(weekday=name, lost="9.6 h")
        for name in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")]
    # Only a weekday with a loss: of a Tuesday's 6 h, 4 fit after 20 reserved hours.
    spread = portfolio_md(attention="", lanes=2, tail=reserved("tue", 20) + SHARES)
    plan, html = capacity_build(tmp_path, declares(total=30), portfolio=spread)
    assert plan.capacity["attention"]["rule"] == "even_spread"
    assert capacity_notes(tree(html))[2:-1] == [
        "Tuesday: 2 h of devagent's weekly hours do not fit in the day after its reserved blocks"]
    # A weekday that keeps none of its hours is no day of the plan, and is named all the same: a
    # Tuesday reserved for its 24 hours loses the 6 h spread onto it.
    spread = portfolio_md(attention="", lanes=2, tail=reserved("tue", 24) + SHARES)
    plan, html = capacity_build(tmp_path, declares(total=30), portfolio=spread)
    assert "tue" not in {day["weekday"] for day in plan.days}
    assert {day["attention_hours_lost_to_cap"] for day in plan.days} == {0}
    t = tree(html)
    assert capacity_notes(t) == [
        FROM_DEVAGENT,
        "devagent declares 30 h a week; the portfolio file sets no attention_hours, so it is spread evenly over "
        "Monday to Friday",
        "Tuesday: 6 h of devagent's weekly hours do not fit in the day after its reserved blocks", TOKENS_NOTE]
    assert not any(text.startswith("Tuesday ") for text in texts(t, "h2"))
    # The lines are the attention record's list as the plan holds it, in its order, and a weekday
    # the page does not know is written as it stands.
    record = {"rule": "portfolio_file", "total_hours": None, "weekday_sum_hours": None, "factor": None,
              "weekdays_lost_to_cap": [{"weekday": "sun", "hours": 1.5}, {"weekday": "sat", "hours": 0.25},
                                       {"weekday": "caturday", "hours": 2}]}
    plan = make_plan(capacity=capacity_record(attention=record))
    assert capacity_notes(tree(render_week(plan, make_result(), STAMP)))[1:] == [
        CAPPED_NOTE.format(weekday=name, lost=lost)
        for name, lost in (("Sunday", "1.5 h"), ("Saturday", "0.25 h"), ("caturday", "2 h"))]


def next_sibling(t, i):
    """The element that follows `i` under its parent, or None."""
    siblings = children(t, t.elements[i]["parent"])
    at = siblings.index(i)
    return siblings[at + 1] if at + 1 < len(siblings) else None


def test_invalid_note_lists_each_violation(tmp_path):
    plan, html = capacity_build(tmp_path, capacity_config("order"), "invalid")
    t = tree(html)
    lines = EXPECTED_LINES["order"]["violations"]
    assert plan.status == "planned" and len(lines) == 9
    assert capacity_notes(t) == [FROM_FILE, INVALID_NOTE]
    assert list_lines(t, "capacity-violations") == lines
    # The list is under the note, above the days.
    (note,) = find(t, "p", ["capacity", "invalid"])
    assert text_of(t, note) == INVALID_NOTE and next_sibling(t, note) == one(t, "id", "capacity-violations")
    assert t.elements[note]["parent"] == one(t, "id", "lines")
    # One violation, one line.
    _, html = capacity_build(tmp_path, invalid_config(), "invalid")
    t = tree(html)
    assert capacity_notes(t) == [FROM_FILE, INVALID_NOTE] and list_lines(t, "capacity-violations") == [MISSING_TOTAL]
    # A used declaration has neither the note nor the list.
    _, html = capacity_build(tmp_path, declares())
    t = tree(html)
    assert find(t, "p", ["invalid"]) == [] and list_lines(t, "capacity-violations") is None


def test_unknown_key_warnings_listed(tmp_path):
    plan, html = capacity_build(tmp_path, capacity_config("unknown_key"), portfolio=unscaled())
    t = tree(html)
    assert plan.status == "planned"
    assert list_lines(t, "capacity-warnings") == [
        "capacity: warning: capacity.max_lane: unknown key (ignored)",
        "capacity: warning: project.a.capacity.priorty: unknown key (ignored)"]
    # The rest of the declaration is used, and the page says so.
    assert capacity_notes(t) == [FROM_DEVAGENT, TOKENS_NOTE] and list_lines(t, "capacity-violations") is None
    assert next_sibling(t, find(t, "p", ["capacity"])[0]) == one(t, "id", "capacity-warnings")
    # Beside violations: each violation, then each unknown key.
    _, html = capacity_build(tmp_path, capacity_config("order"), "invalid")
    t = tree(html)
    assert list_lines(t, "capacity-warnings") == EXPECTED_LINES["order"]["warnings"]
    assert len(list_lines(t, "capacity-warnings")) == 2
    assert next_sibling(t, one(t, "id", "capacity-violations")) == one(t, "id", "capacity-warnings")
    # No unknown key, no list.
    _, html = capacity_build(tmp_path, declares())
    assert list_lines(tree(html), "capacity-warnings") is None


def test_ratio_zero_line(tmp_path):
    def ratio_notes(devagent):
        plan, html = capacity_build(tmp_path, devagent, portfolio=unscaled())
        found = capacity_notes(tree(html))
        assert plan.status == "planned" and (found[0], found[-1]) == (FROM_DEVAGENT, TOKENS_NOTE)
        return plan.capacity["declared_ratio"], found[1:-1]

    assert ratio_notes(capacity_config("ratio_zero")) == ({"value": 0, "used": True, "reason": None},
                                                         [RATIO_ZERO_NOTE])
    # The line is for the rate the planner plans, in whole parts per million: 1e-7 is rate 0.
    assert ratio_notes(declares(more=RATIO % "1e-7")) == ({"value": 1e-7, "used": True, "reason": None},
                                                          [RATIO_ZERO_NOTE])
    assert ratio_notes(declares(more=RATIO % "1e-6")) == ({"value": 1e-6, "used": True, "reason": None}, [])
    # A ratio above 0, and none at all: no line.
    assert ratio_notes(capacity_config("ratio")) == ({"value": 0.25, "used": True, "reason": None}, [])
    assert ratio_notes(declares()) == (None, [])


def test_ratio_refused_line(tmp_path):
    plan, html = capacity_build(tmp_path, capacity_config("ratio_above_max"), portfolio=unscaled())
    refused = "devagent declares 30 operator hours per agent hour, above 24; it is not used"
    assert plan.capacity["declared_ratio"] == {"value": 30, "used": False, "reason": refused}
    assert capacity_notes(tree(html)) == [FROM_DEVAGENT, refused, TOKENS_NOTE]
    # The line is the plan's reason as written, whatever it says; a ratio that is not used is
    # never the rate-0 line, and one with no reason has no line.
    def constructed(reason):
        plan = make_plan(capacity=capacity_record(declaration="used", capacity_schema="1.0", declared_ratio={
            "value": 0, "used": False, "reason": reason}))
        return capacity_notes(tree(render_week(plan, make_result(), STAMP)))

    assert constructed("not used: a reason of a later version") == [FROM_FILE, "not used: a reason of a later version"]
    assert constructed(None) == [FROM_FILE]


def test_token_budget_line(tmp_path):
    def budget_notes(devagent):
        plan, html = capacity_build(tmp_path, devagent, portfolio=unscaled())
        found = capacity_notes(tree(html))
        assert plan.status == "planned" and found[0] == FROM_DEVAGENT
        return found[1:]

    # full.toml: 60000000 tokens a window over 4.1 windows.
    assert budget_notes(capacity_config("full")) == [
        "token budget (not scheduled): 246000000 weighted_input_token_equivalents a week"]
    assert budget_notes(declares()) == [TOKENS_NOTE]
    # 0 is a budget, and the largest is written in plain digits.
    assert budget_notes(declares(tokens=(500000000, 1, 0.1))) == [
        "token budget (not scheduled): 0 weighted_input_token_equivalents a week"]
    assert budget_notes(declares(tokens=(2**53 - 1, 2**53 - 1, 33.6))) == [
        "token budget (not scheduled): 9007199254740991 weighted_input_token_equivalents a week"]
    # A declaration that is not used has none (test_capacity_source_lines: nothing declared).
    _, html = capacity_build(tmp_path, invalid_config(), "invalid")
    assert capacity_notes(tree(html)) == [FROM_FILE, INVALID_NOTE]


def test_paused_leaves_under_unplanned(tmp_path):
    plan, html = capacity_build(tmp_path, declares(tail=PAUSED_C), base=CAPACITY_DEP)
    t = tree(html)
    assert plan.status == "planned" and plan.capacity["paused"] == ["c"]
    lines = with_attr(t, "data-unplanned", within=site_box(t, "c"))
    assert [(attr(t, i, "data-unplanned"), attr(t, i, "data-leaf")) for i in lines] == [
        ("paused", f"Issue-{n}") for n in range(1, 8)]
    assert all(t.elements[i]["classes"] == ["why-paused"] for i in lines)
    assert [texts(t, "span", ["reason"], i) for i in lines] == [["paused in devagent's capacity declaration"]] * 7
    assert all(attr(t, find(t, "a", within=i)[0], "href").startswith("sites/c.html#leaf-") for i in lines)
    # Nothing of c is in a day, and no other site's leaf is paused.
    assert with_attr(t, "data-site", "c", one(t, "id", "days")) == []
    assert len(with_attr(t, "data-unplanned", "paused")) == 7 and len(find(t, classes=["why-paused"])) == 7
    assert with_attr(t, "data-site", "a", one(t, "id", "days"))


def test_every_site_paused_page(tmp_path):
    every = "".join(f"\n[project.{name}.capacity]\npaused = true\n" for name in "abc")
    plan, html = capacity_build(tmp_path, declares(tail=every), portfolio=unscaled())
    assert plan.status == "planned" and plan.capacity["paused"] == ["a", "b", "c"]
    assert_page_safe(html, [])
    t = tree(html)
    # Ten days, and nothing in them.
    days = one(t, "id", "days")
    assert len(with_attr(t, "data-day")) == 10
    assert with_attr(t, "data-block") == [] and with_attr(t, "data-lanes") == [] and leaf_lines(t) == []
    assert texts(t, "p", ["none"], days) == ["no block planned"] * 10
    assert text_of(t, one(t, "data-figure", "binding")) == "no pool ran out in the planned week"
    # Every open leaf is under its site's unplanned leaves, paused.
    lines = with_attr(t, "data-unplanned")
    assert [(attr(t, i, "data-site"), attr(t, i, "data-leaf"), attr(t, i, "data-unplanned")) for i in lines] == [
        (name, key, "paused") for name in "abc" for key in ("Issue-1", "Issue-2")]
    assert all(t.elements[i]["classes"] == ["why-paused"] for i in lines)
    assert with_attr(t, "data-beyond") == [] and texts(t, "p", ["none"], one(t, "id", "unplanned")) == []
    assert capacity_notes(t) == [FROM_DEVAGENT, TOKENS_NOTE]
    assert [row[0] for row in site_rows(t)] == ["a", "b", "c"]


def test_no_plan_page_shows_capacity_notes(tmp_path):
    # An invalid declaration, and a portfolio file with no attention hours to fall back on.
    plan, html = capacity_build(tmp_path, capacity_config("order"), "invalid",
                                portfolio=capacity_portfolio("no_capacity"))
    t = tree(html)
    assert plan.status == "no_plan"
    reason = one(t, "id", "no-plan")
    assert text_of(t, reason) == ("no week plan: devagent's capacity declaration is invalid (9 violations), and "
                                  "the portfolio file declares no attention hours")
    assert capacity_notes(t) == [INVALID_NO_PLAN_NOTE]
    assert list_lines(t, "capacity-violations") == EXPECTED_LINES["order"]["violations"]
    assert list_lines(t, "capacity-warnings") == EXPECTED_LINES["order"]["warnings"]
    assert len(list_lines(t, "capacity-violations")) == 9 and len(list_lines(t, "capacity-warnings")) == 2
    # Under the reason, in the planned page's order; the page is still the no-plan page.
    (note,) = find(t, "p", ["capacity", "invalid"])
    assert [next_sibling(t, reason), next_sibling(t, note), next_sibling(t, one(t, "id", "capacity-violations"))] == [
        note, one(t, "id", "capacity-violations"), one(t, "id", "capacity-warnings")]
    assert with_attr(t, "id", "lines") == [] and with_attr(t, "data-day") == [] and with_attr(t, "id", "legend") == []
    assert len(texts(t, "p", ["stamp"])) == 1
    # A used declaration and no portfolio file: its token budget, its unknown keys and its ratio.
    plan, html = capacity_build(tmp_path, capacity_config("full"), **NO_PORTFOLIO)
    assert (plan.status, plan.reason) == ("no_plan", NO_PLAN["no_portfolio"])
    assert capacity_notes(tree(html)) == [
        FROM_DEVAGENT, "token budget (not scheduled): 246000000 weighted_input_token_equivalents a week"]
    _, html = capacity_build(tmp_path, capacity_config("unknown_key"), **NO_PORTFOLIO)
    t = tree(html)
    assert capacity_notes(t) == [FROM_DEVAGENT, TOKENS_NOTE] and list_lines(t, "capacity-violations") is None
    assert list_lines(t, "capacity-warnings") == EXPECTED_LINES["unknown_key"]["warnings"]
    plan, html = capacity_build(tmp_path, capacity_config("ratio_above_max"), **NO_PORTFOLIO)
    assert capacity_notes(tree(html)) == [FROM_DEVAGENT, plan.capacity["declared_ratio"]["reason"], TOKENS_NOTE]
    assert plan.capacity["declared_ratio"]["reason"].endswith("above 24; it is not used")
    _, html = capacity_build(tmp_path, capacity_config("ratio_zero"), **NO_PORTFOLIO)
    assert capacity_notes(tree(html)) == [FROM_DEVAGENT, RATIO_ZERO_NOTE, TOKENS_NOTE]
    # A plan the declaration itself rules out: the same notes under its reason.
    plan, html = capacity_build(tmp_path, declares(total=0.001), portfolio=unscaled())
    t = tree(html)
    assert text_of(t, one(t, "id", "no-plan")) == ("no week plan: devagent declares 0.001 h a week, under one "
                                                   "minute on every working day")
    assert capacity_notes(t) == [FROM_DEVAGENT, TOKENS_NOTE]


@pytest.mark.parametrize(("key", "changes"), [("no_portfolio", NO_PORTFOLIO),
                                              ("settings_not_read", {"portfolio": DELETE})])
def test_no_plan_page_invalid_wording(tmp_path, key, changes):
    plan, html = capacity_build(tmp_path, invalid_config(), "invalid", **changes)
    assert (plan.status, plan.reason) == ("no_plan", NO_PLAN[key])
    t = tree(html)
    # No capacity is used on a page with no plan: the note stops at "is invalid", and no line
    # says where capacity comes from.
    assert capacity_notes(t) == ["devagent's capacity declaration is invalid"]
    assert list_lines(t, "capacity-violations") == [MISSING_TOTAL] and list_lines(t, "capacity-warnings") is None
    text = visible_text(html)
    assert "is used" not in text and "capacity from:" not in text
    # Premise: planned, the same declaration's page says both.
    _, planned = capacity_build(tmp_path, invalid_config(), "invalid")
    assert "; the portfolio file's capacity is used" in visible_text(planned)
    assert capacity_notes(tree(planned))[0] == FROM_FILE


@pytest.mark.parametrize(("key", "case", "fill", "changes"), CAPACITY_NO_PLAN_CASES,
                         ids=[f"{k}: {c}" for k, c, _, _ in CAPACITY_NO_PLAN_CASES])
def test_capacity_no_plan_pages(tmp_path, key, case, fill, changes):
    # The page of a build: build_all reads the declaration, and the page is of the plan it made.
    result, page = fixture_build(tmp_path, CAPACITY_INSTALL, **changes)
    reason = NO_PLAN[key].format(**fill)
    assert (result.plan.status, result.plan.reason) == ("no_plan", reason)
    t = tree(page)
    assert text_of(t, one(t, "id", "no-plan")) == "no week plan: " + reason
    assert texts(t, "p", ["stamp"]) == [result.stamp]
    for name in ("data-day", "data-figure", "data-unestimated"):
        assert with_attr(t, name) == [], name
    assert with_attr(t, "id", "lines") == [] and with_attr(t, "id", "per-site") == []
    assert with_attr(t, "id", "legend") == []
    # Under the reason, the declaration's notes: devagent's lines as its reader has them.
    declared = resolve_capacity(tomllib.loads(changes["devagent"]))
    if key.startswith("invalid_"):
        count = len(declared.violations)
        assert fill["count"] == ("1 violation" if count == 1 else f"{count} violations")
        assert capacity_notes(t) == [INVALID_NO_PLAN_NOTE]
        assert list_lines(t, "capacity-violations") == list(declared.violations)
        assert "capacity from:" not in visible_text(page)
    else:
        assert declared.usable and capacity_notes(t) == [FROM_DEVAGENT, TOKENS_NOTE]
        assert list_lines(t, "capacity-violations") is None
    assert list_lines(t, "capacity-warnings") == (list(declared.warnings) or None)
    assert_page_safe(page, [])


def test_week_hostile_capacity_lines(node, tmp_path):
    # capacity/config/hostile.toml: one project per HOSTILE string, each with a violation that names it.
    lines = EXPECTED_LINES["hostile"]["violations"]
    assert len(lines) == len(HOSTILE) and all(planted in line for planted, line in zip(HOSTILE, lines))
    for status, changes in (("planned", {}), ("no_plan", NO_PORTFOLIO)):
        plan, html = capacity_build(tmp_path, capacity_config("hostile"), "invalid", **changes)
        assert plan.status == status
        assert [entry["text"] for entry in plan.report] == lines
        assert_page_safe(html, HOSTILE)
        assert_no_external_resources(html)
        t = tree(html)
        # Each line once, as text.
        assert list_lines(t, "capacity-violations") == lines
        assert [visible_text(html).count(line) for line in lines] == [1] * len(lines), status
        assert {c for el in t.elements for c in el["classes"]} <= ALLOWED_CLASSES
        with open_page(write(tmp_path, html, f"{status}.html")) as page:
            assert page.planted_nodes(HOSTILE) == Planted([], [], []), status


def test_week_hostile_capacity_fields(node, tmp_path):
    """Every text the capacity notes read from a plan, planted by hand: the
    pools' sources, a weekday of the attention record, the refused ratio's
    reason, the token unit and a line of each report kind. A no-plan page
    has no attention record, and with an invalid declaration no source
    line: there the pools' sources are in the page's data and not shown."""
    h = HOSTILE
    fields = {
        "pools": [{"name": ATTENTION, "capacity_source": h[0], "days_run_out": []},
                  {"name": LANES, "capacity_source": h[1], "days_run_out": []}],
        "report": [{"kind": "capacity_invalid", "leaves": [], "text": h[5]},
                   {"kind": "capacity_unknown_key", "leaves": [], "text": h[6]}],
    }
    record = {"capacity_schema": "1.0", "declared_ratio": {"value": 30, "used": False, "reason": h[2]},
              "token_budget": {"tokens_per_week": 7, "binding": "tokens_per_week", "unit": h[4]}}
    lost = {"rule": "portfolio_file", "total_hours": None, "weekday_sum_hours": None, "factor": None,
            "weekdays_lost_to_cap": [{"weekday": h[3], "hours": 2}]}
    no_plan = {"status": "no_plan", "reason": "no reason", "horizon_days": [], "planned_week": []}
    source = f"capacity from: {ATTENTION}: {h[0]}; {LANES}: {h[1]}"
    ratio_and_budget = [h[2], f"token budget (not scheduled): 7 {h[4]} a week"]
    in_every_page = [h[0], h[1], h[2], h[4], h[5], h[6]]
    # (the page, its plan, what it holds, its notes, what it holds and does not show)
    pages = [
        ("planned", make_plan(capacity=capacity_record(declaration="invalid", attention=lost, **record), **fields),
         [*in_every_page, h[3]],
         [source, CAPPED_NOTE.format(weekday=h[3], lost="2 h"), INVALID_NOTE, *ratio_and_budget], []),
        ("no_plan_invalid",
         make_plan(capacity=capacity_record(planned=False, declaration="invalid", **record), **no_plan, **fields),
         in_every_page, [INVALID_NO_PLAN_NOTE, *ratio_and_budget], [h[0], h[1]]),
        ("no_plan_used",
         make_plan(capacity=capacity_record(planned=False, declaration="used", **record), **no_plan, **fields),
         in_every_page, [source, *ratio_and_budget], []),
    ]
    for name, plan, planted, expected, not_shown in pages:
        html = render_week(plan, make_result(), STAMP)
        assert_page_safe(html, planted)
        t = tree(html)
        assert capacity_notes(t) == expected, name
        assert (list_lines(t, "capacity-violations"), list_lines(t, "capacity-warnings")) == ([h[5]], [h[6]])
        with open_page(write(tmp_path, html, f"{name}.html")) as page:
            assert page.planted_nodes(planted) == Planted([], [], not_shown), name


# --- the demo build (AC 12) --------------------------------------------------------------------


@pytest.mark.verifies("gantry:QA-4")
def test_demo_week_page_byte_identical(tmp_path, monkeypatch):
    from helpers_config import demo_build

    pages = []
    for n in (1, 2):
        code, out, _, stderr = demo_build(tmp_path / f"run{n}", monkeypatch)
        assert code == 0, stderr
        pages.append((out / "week.html").read_bytes())
    assert pages[0] == pages[1]


SAMPLE_CAPACITY = {"operator_hours_per_week": 18, "lane_hours_per_week": 36, "max_lanes": 2,
                   "tokens_per_week": 500000000, "tokens_per_window": 60000000, "windows_per_week": 10}


def without_table(text, name):
    """A TOML text with its `[name]` table cut: the header's line and every line up to the next table's."""
    lines = text.splitlines(keepends=True)
    start = lines.index(f"[{name}]\n")
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("["))
    return "".join(lines[:start] + lines[end:])


def shown_texts(html):
    """The page's visible texts in page order, white space between elements left out."""
    return [text for text in tree(html).visible if text.strip()]


def test_demo_blocks_unchanged_by_sample_capacity(tmp_path, monkeypatch):
    # Premise: the committed sample devagent config declares the capacity below, with no ratio
    # and nothing paused, and the second copy differs from it by that table alone.
    copies = {"declared": copy_samples(tmp_path / "declared"), "bare": copy_samples(tmp_path / "bare")}
    path = copies["bare"] / "devagent" / "config.toml"
    text = path.read_bytes().decode("utf-8")
    path.write_bytes(without_table(text, "capacity").encode("utf-8"))
    whole, rest = tomllib.loads(text), tomllib.loads(path.read_bytes().decode("utf-8"))
    assert whole["capacity"] == SAMPLE_CAPACITY
    assert all(type(whole["capacity"][key]) is int for key in SAMPLE_CAPACITY)
    assert not any("capacity" in project for project in whole["project"].values())
    assert rest == {key: value for key, value in whole.items() if key != "capacity"}

    files, said = {}, {}
    for name, folder in copies.items():
        code, out, stdout, stderr = demo_build(tmp_path, monkeypatch, copy=folder)
        assert code == 0, stderr
        files[name] = written_bytes(out)
        # What the build printed, without the copy's own folder.
        said[name] = (stdout.replace(str(folder), ""), stderr.replace(str(folder), ""))
    declared, bare = files["declared"], files["bare"]
    plans = [json.loads(found["week-plan.json"].decode("utf-8")) for found in (declared, bare)]
    assert [plan["capacity"]["declaration"] for plan in plans] == ["used", "not_declared"]
    assert [plan["status"] for plan in plans] == ["planned", "planned"]
    # The blocks, the leaves and the sites are the ones planned from the portfolio file alone.
    for key in ("days", "leaves", "sites"):
        assert plans[0][key] == plans[1][key], key
    assert {key for key in plans[0] if plans[0][key] != plans[1][key]} == {"capacity", "pools"}
    # Why: 18 h a week is the sum of the portfolio file's weekdays after reserved blocks, so no
    # day is scaled, and 36 lane hours over its 6 working days are the 6 h day of a lane.
    capacity = plans[0]["capacity"]
    assert capacity["attention"] == {"rule": "scaled", "total_hours": 18, "weekday_sum_hours": 18.0,
                                     "factor": 1.0, "weekdays_lost_to_cap": []}
    assert capacity["lanes"] == {"max_lanes": 2, "lane_hours_per_week": 36, "working_days": 6,
                                 "lane_hours_per_day": 6.0, "hours_lost_to_cap": 0.0}
    assert capacity["lanes"] == plans[1]["capacity"]["lanes"] | {"lane_hours_per_week": 36}
    assert plans[1]["capacity"]["attention"]["rule"] == "portfolio_file"
    assert (capacity["declared_ratio"], capacity["paused"], plans[0]["report"]) == (None, [], [])
    # min(500000000, 60000000 x 10): the week's own figure binds.
    assert capacity["token_budget"] == {"tokens_per_week": 500000000, "binding": "tokens_per_week",
                                        "unit": "weighted_input_token_equivalents"}
    assert [[pool["capacity_source"] for pool in plan["pools"]] for plan in plans] == [[DEVAGENT] * 2,
                                                                                         ["portfolio file"] * 2]

    # The week pages' visible texts differ in the capacity-source line and the token-budget line,
    # and in nothing else; every other file is the same, and so is what the build prints.
    with_table, without = (shown_texts(found["week.html"].decode("utf-8")) for found in (declared, bare))
    at = with_table.index(FROM_DEVAGENT)
    assert with_table[at:at + 2] == [FROM_DEVAGENT, TOKENS_NOTE] and without[at] == FROM_FILE
    assert with_table[:at] + [FROM_FILE] + with_table[at + 2:] == without
    assert sorted(declared) == sorted(bare)
    assert {name for name in declared if declared[name] != bare[name]} == {"week.html", "week-plan.json"}
    assert said["declared"] == said["bare"]


# --- the measured attention ratio line (#40) -------------------------------------------------

from helpers_measured import measured_record, not_measured_record  # noqa: E402

MEASURED_7 = "measured from actuals as seen by this build machine (7 issues)"
ZERO_TAIL = "; unscored leaves run in lanes without blocks"


def ratio_page(*sites, **fields):
    """The page of a constructed plan of `sites` (site_record keyword dicts, each with a name)."""
    records = [site_record(**found) for found in sites]
    plan = make_plan(sites=records, **fields)
    return render_week(plan, make_result(pages=tuple(r["name"] for r in records)), STAMP)


def ratio_lines(html):
    """(data-ratio-source, text) of each attention-ratio line, in page order."""
    t = tree(html)
    return [(attr(t, i, "data-ratio-source"), text_of(t, i)) for i in with_attr(t, "data-ratio-source")]


def test_ratio_line_measured():
    html = ratio_page({"name": "alpha", "ratio_source": "measured",
                       "measured_ratio": measured_record(0.5).plan_fields()})
    assert ratio_lines(html) == [("measured", "attention ratio: 0.5 h per agent hour, " + MEASURED_7)]
    t = tree(html)
    (line,) = with_attr(t, "data-ratio-source")
    assert t.elements[line]["tag"] == "p" and "ratio" in t.elements[line]["classes"]
    # The table keeps four columns: the site cell holds the name and the line.
    assert texts(t, "span", ["site-name"]) == ["alpha"]
    assert len(site_rows(t)[0]) == 4 and site_rows(t)[0][0] == "alpha"


def test_ratio_line_not_measured():
    fewer = not_measured_record().plan_fields()
    html = ratio_page({"name": "a", "ratio_source": "estimated", "measured_ratio": fewer},
                      {"name": "b", "ratio_source": "declared", "measured_ratio": fewer})
    assert ratio_lines(html) == [("estimated", "attention ratio: estimated (not measured: 4 issues, fewer than 5)"),
                                 ("declared", "attention ratio: declared (not measured: 4 issues, fewer than 5)")]


def test_ratio_line_left_out_clauses():
    clauses = "; 1 left out with no agent time; 2 left out with unusable times"
    html = ratio_page(
        {"name": "a", "ratio_source": "measured", "measured_ratio": measured_record(0.5, zero=1, unusable=2).plan_fields()},
        {"name": "b", "ratio_source": "estimated",
         "measured_ratio": not_measured_record(zero=1, unusable=2).plan_fields()},
        {"name": "c", "ratio_source": "estimated", "measured_ratio": not_measured_record().plan_fields()})
    assert [text for _, text in ratio_lines(html)] == [
        "attention ratio: 0.5 h per agent hour, " + MEASURED_7 + clauses,
        "attention ratio: estimated (not measured: 4 issues, fewer than 5" + clauses + ")",
        "attention ratio: estimated (not measured: 4 issues, fewer than 5)"]


def test_ratio_line_measured_zero():
    five = "measured from actuals as seen by this build machine (5 issues)"
    for value in (0.0, 4e-7):  # 4e-7 plans as rate 0: under half a part per million
        html = ratio_page({"name": "a", "ratio_source": "measured",
                           "measured_ratio": measured_record(value, n=5).plan_fields()})
        assert ratio_lines(html) == [("measured", "attention ratio: 0 h per agent hour, " + five + ZERO_TAIL)]
    html = ratio_page({"name": "a", "ratio_source": "measured",
                       "measured_ratio": measured_record(6e-7, n=5).plan_fields()})
    assert ratio_lines(html) == [("measured", "attention ratio: 0.000001 h per agent hour, " + five)]


def test_ratio_line_without_record():
    html = ratio_page({"name": "a"}, {"name": "b", "ratio_source": "declared"})
    assert ratio_lines(html) == [("estimated", "attention ratio: estimated"), ("declared", "attention ratio: declared")]


def test_ratio_line_measured_source_needs_a_value():
    with pytest.raises(AssertionError):
        ratio_page({"name": "a", "ratio_source": "measured", "measured_ratio": not_measured_record().plan_fields()})


def test_ratio_source_attr_matches_plan(tmp_path):
    for base in FIXTURE_NAMES:
        result, html = fixture_build(tmp_path / base, base)
        if result.plan.status != "planned":
            continue
        assert [source for source, _ in ratio_lines(html)] == [s["ratio_source"] for s in result.plan.sites], base


@pytest.mark.verifies("gantry:FR-18")
def test_measured_leaf_shows_rate_and_basis():
    basis = "measured: site ratio 0.5; " + MEASURED_7
    plan = make_plan(days=[day(HORIZON[0], [block(1, "alpha", [("Issue-1", 1.0)])])],
                     leaves=[leaf_record("alpha", "Issue-1", rate=0.5, need=None, tag="measured", basis=basis)],
                     sites=[site_record("alpha", ratio_source="measured",
                                        measured_ratio=measured_record(0.5).plan_fields())])
    t = tree(render_week(plan, make_result([("alpha", "Issue-1", "Prune", None)]), STAMP))
    (line,) = leaf_lines(t, "Issue-1")
    assert texts(t, "span", ["need"], line) == ["0.5 h per agent hour, measured"]
    (shown_basis,) = texts(t, "span", ["basis"], line)
    assert "this build machine" in shown_basis and "(7 issues)" in shown_basis


def test_no_plan_page_has_no_ratio_line(tmp_path):
    plan = make_plan(status="no_plan", reason="no_portfolio_file", horizon_days=[], planned_week=[],
                     binding={"pool": None, "first_day": None, "text": "no pool ran out"})
    t = tree(render_week(plan, make_result(), STAMP))
    assert with_attr(t, "data-ratio-source") == []
    assert with_attr(t, "id", "per-site") == []


def test_declared_zero_beside_measured_site():
    zero = capacity_record(declared_ratio={"value": 0, "used": True, "reason": None})
    fewer = not_measured_record().plan_fields()
    measured_ = measured_record(0.4).plan_fields()
    mixed = ratio_page({"name": "a", "ratio_source": "measured", "measured_ratio": measured_},
                       {"name": "b", "ratio_source": "declared", "measured_ratio": fewer},
                       {"name": "c", "ratio_source": "declared", "measured_ratio": fewer}, capacity=zero)
    assert texts(tree(mixed), "p", ["capacity"])[-1] == (
        "devagent declares 0 operator hours per agent hour; unscored leaves of b, c run in lanes without blocks")
    every = ratio_page({"name": "b", "ratio_source": "declared", "measured_ratio": fewer}, capacity=zero)
    assert texts(tree(every), "p", ["capacity"])[-1] == RATIO_ZERO_NOTE
    none = ratio_page({"name": "a", "ratio_source": "measured", "measured_ratio": measured_}, capacity=zero)
    assert RATIO_ZERO_NOTE not in texts(tree(none), "p", ["capacity"])
    assert not any("unscored leaves" in text for text in texts(tree(none), "p", ["capacity"]))


def test_week_hostile_measured(node, tmp_path):
    h = HOSTILE
    measured_ = dict(measured_record(0.5).plan_fields(), basis=h[9])
    refused = dict(not_measured_record().plan_fields(), reason=h[5])
    zero = capacity_record(declared_ratio={"value": 0, "used": True, "reason": None})
    html = ratio_page({"name": h[3], "ratio_source": "measured", "measured_ratio": measured_},
                      {"name": h[4], "ratio_source": h[6], "measured_ratio": refused},
                      {"name": h[10], "ratio_source": "declared", "measured_ratio": refused}, capacity=zero)
    assert_page_safe(html, [h[3], h[4], h[5], h[6], h[9], h[10]])
    assert_no_external_resources(html)
    t = tree(html)
    assert texts(t, "span", ["site-name"]) == [h[3], h[4], h[10]]
    assert texts(t, "p", ["capacity"])[-1] == (
        f"devagent declares 0 operator hours per agent hour; unscored leaves of {h[10]} run in lanes without blocks")
    assert [source for source, _ in ratio_lines(html)] == ["measured", h[6], "declared"]
    assert ratio_lines(html)[1][1] == f"attention ratio: {h[6]} (not measured: {h[5]})"


# --- the docs (AC 17) ---------------------------------------------------------------------


def week_texts():
    """Every text the page can show, as week.py states it."""
    found = {name: value for name, value in vars(week).items()
             if name.isupper() and isinstance(value, str) and name != "DOT"}  # DOT is the worksite page's
    for table in ("STATE_TEXTS", "MAPPING_SOURCES", "REASON_TEXTS"):
        found.update({f"{table}[{key}]": value for key, value in getattr(week, table).items()})
    found.update({f"DAYS_BUTTONS[{value}]": label for value, label in week.DAYS_BUTTONS})
    found["LINK"] = week.LINK[0]
    # The box's own texts, from the rule both pages share (#170).
    found.update({f"leafbox.{name}": getattr(leafbox, name) for name in ("BAND_THINK", "BAND_CHECK", "NO_MODEL")})
    # The workflow phase row's texts (#173), from the same rule.
    found.update({f"leafbox.{name}": getattr(leafbox, name)
                  for name in ("PHASE_LEGEND", "PHASE_LIMIT", "PHASE_TEXT", "PHASE_TEXT_UNKNOWN")})
    found.update({f"LOOK_WORDS[{key}]": value for key, value in LOOK_WORDS.items()})
    return found


# The box's precedence, as docs/week-plan.md must state it (#170).
PRECEDENCE_DOC = ("The fill is by slack and the outline by state; a leaf that waits on another site keeps both "
                  "and adds a corner mark at the box's top-right corner.")


def test_week_doc_states_precedence():
    from helpers_docs import section
    from test_samples import ROOT

    text = section((ROOT / "docs" / "week-plan.md").read_bytes().decode("utf-8"), "## The week view page")
    assert PRECEDENCE_DOC in " ".join(text.split())


def test_week_doc_states_texts():
    from helpers_docs import section
    from test_samples import ROOT

    text = section((ROOT / "docs" / "week-plan.md").read_bytes().decode("utf-8"), "## The week view page")
    assert text is not None
    flat = " ".join(text.split())
    texts_ = week_texts()
    assert len(texts_) >= 60
    missing = [name for name, value in texts_.items() if f"`{' '.join(value.split())}`" not in flat]
    assert missing == []
    assert "[Unplanned leaves](#unplanned-leaves)" in flat


# --- the workflow phase row (#173) ----------------------------------------------------------

from gantry.phases import LOOK_WORDS, LOOKS  # noqa: E402

_D, _C, _S, _P, _B, _A, _N, _U = "done", "current", "stuck", "parked", "blocked", "ahead", "none", "unknown"
_BAD = "phases unknown: checklist.md has a step glyph devagent does not write"
# Every leaf_boxes placement, by (site, key): its row's five looks and tooltip text, or None.
EXPECTED_ROWS = {
    ("a", "Issue-1"): ((_C, _A, _A, _A, _A), "phases: plan current; implement, check, merge, wrap up ahead"),
    ("a", "Issue-2"): ((_D, _C, _A, _A, _A), "phases: plan done; implement current; check, merge, wrap up ahead"),
    ("a", "Issue-3"): ((_D, _D, _S, _A, _A), "phases: plan, implement done; check stuck; merge, wrap up ahead"),
    ("a", "Issue-4"): ((_P, _A, _A, _N, _A),
                       "phases: plan parked; implement, check ahead; merge not in this workflow; wrap up ahead"),
    ("a", "Issue-5"): ((_D, _D, _D, _B, _A), "phases: plan, implement, check done; merge blocked outside; wrap up ahead"),
    ("a", "Issue-6"): ((_U,) * 5, _BAD),
    ("a", "Issue-7"): ((_D, _D, _C, _N, _A),
                       "phases: plan, implement done; check current; merge not in this workflow; wrap up ahead"),
    ("a", "Issue-8"): ((_D,) * 5, "phases: plan, implement, check, merge, wrap up done"),
    ("a", "Issue-9"): None,
    ("a", "Issue-10"): None,
    ("a", "Issue-11"): ((_D, _D, _C, _A, _A), "phases: plan, implement done; check current; merge, wrap up ahead"),
    ("a", "Issue-12"): None,
    ("a", "Issue-12345678901234"): None,
    ("a", "Issue-13"): None,
    ("a", "Issue-14"): None,
    ("b", "Issue-1"): None,
    ("b", "Issue-2"): None,
    ("b", "Issue-3"): None,
}


def week_row(t, i):
    """(cell looks, the svg's title) of a week box, or None with no row."""
    rows = find(t, "p", ["phases"], within=i)
    if not rows:
        return None
    (row,) = rows
    looks = tuple(c.removeprefix("ph-") for j in find(t, "g", ["ph-cell"], within=row)
                  for c in t.elements[j]["classes"] if c.startswith("ph-") and c != "ph-cell")
    (title,) = texts(t, "title", within=row)
    (svg,) = find(t, "svg", ["ph-svg"], within=row)
    assert attr(t, svg, "aria-label") == title
    return looks, title


def test_leaf_boxes_phase_premises(tmp_path):
    result, _ = fixture_build(tmp_path, "leaf_boxes")
    placed = placed_nodes(result.plan)
    nodes = {(site, k) for site, m in result.page_models.items() for k in m["network"]["nodes"]}
    rows = {node: want for node, want in EXPECTED_ROWS.items() if node in placed and want is not None}
    assert {want[0][i] for want in rows.values() for i in range(5)} == set(LOOKS)
    assert [node for node in rows if node not in nodes] == [("a", "Issue-11")]  # schedule-only, with a row
    assert [node for node, want in EXPECTED_ROWS.items() if node in placed and want is None]
    assert sorted(placed) == sorted(EXPECTED_ROWS)


def test_week_rows_literal(tmp_path):
    result, html = fixture_build(tmp_path, "leaf_boxes")
    t = tree(html)
    days = one(t, "id", "days")
    compared = 0
    for (site, key), want in EXPECTED_ROWS.items():
        boxes = [i for i in leaf_lines(t, key, within=days) if attr(t, i, "data-site") == site]
        assert boxes, (site, key)
        for i in boxes:
            assert week_row(t, i) == want, (site, key)
            compared += 1
    assert compared >= len(EXPECTED_ROWS) == 18


def test_week_row_equals_worksite_row(tmp_path):
    from test_worksite_page import ancestors

    result, html = fixture_build(tmp_path, "leaf_boxes")
    t = tree(html)
    compared = 0
    for site, key in placed_nodes(result.plan):
        if site not in result.pages:
            continue
        st = site_tree(result.pages[site])
        nodes = [i for i in find(st, "g", ["node"]) if attr(st, i, "data-item") == key]
        week_rows = {week_row(t, i) for i in leaf_lines(t, key) if attr(t, i, "data-site") == site}
        if not nodes:
            continue
        (full,) = find(st, "g", ["full-form"], within=nodes[0])
        cells = find(st, "g", ["ph-cell"], within=full)
        if not cells:
            assert week_rows == {None}, (site, key)
            continue
        looks = tuple(c.removeprefix("ph-") for j in cells for c in st.elements[j]["classes"]
                      if c.startswith("ph-") and c != "ph-cell")
        kids = children(st, full)
        assert st.elements[kids[0]]["tag"] == "title"
        tip = text_of(st, kids[0]).split(" · ")[-1]
        assert week_rows == {(looks, tip)}, (site, key)
        assert full in ancestors(st, cells[0])
        compared += 1
    assert compared >= 7


def page_with_phases(phases, why=None):
    """The week page of one placed leaf whose stand-in page model holds `phases` and `why`."""
    models = {"alpha": {"leaves": [{"key": "Issue-1", "sclass": "crit", "phases": phases, "phases_why": why}]}}
    result = make_result([("alpha", "Issue-1", "One", None)], page_models=models)
    return render_week(make_plan(**placed()), result, STAMP)


@pytest.mark.parametrize("phases, why", [
    ([HOSTILE[3]] * 5, None),
    (["done"] * 4, None),
    ("unknown", "x"),
    (["unknown"] * 5, None),
    (["unknown"] * 5, 7),
    (["unknown"] * 5, ""),
    (["done", "unknown", "ahead", "ahead", "ahead"], "x"),
    (None, None),
])
def test_week_phases_from_a_fixed_set(phases, why):
    page = page_with_phases(phases, why)
    assert 'class="phases"' not in page
    assert_page_safe(page, [])


def test_week_phases_hostile_reason_escaped():
    page = page_with_phases(["unknown"] * 5, HOSTILE[10])
    assert HOSTILE[10] not in page
    t = tree(page)
    (box,) = leaf_lines(t, "Issue-1")
    assert week_row(t, box) == (("unknown",) * 5, "phases unknown: " + HOSTILE[10])
    assert_page_safe(page, [])


def test_week_phases_known_row_drops_reason():
    page = page_with_phases(["done", "current", "ahead", "ahead", "ahead"], "ignored")
    t = tree(page)
    (box,) = leaf_lines(t, "Issue-1")
    assert week_row(t, box) == (("done", "current", "ahead", "ahead", "ahead"),
                                "phases: plan done; implement current; check, merge, wrap up ahead")


def test_legend_phase_swatch_spaced():
    # The swatch's svg sits right before its word (#173), as .sw's margin spaces the fills.
    css = (TEMPLATES / "week.html").read_text(encoding="utf-8")
    assert re.search(r"#legend \.ph-svg \{[^}]*margin-right: \.4rem;", css)


def test_week_page_est_is_text(tmp_path):
    """The week page's named row carries an est: as text: a list as `[a, b]` (#12)."""
    import helpers_portfolio as hp
    from gantry.build import build_all
    from helpers_config import write_site_tree

    source = hp.source(b"- [ ] A {issue: Issue-1, est: [2h, 3h]}\n- [ ] B {issue: Issue-2, est: 4h}\n",
                       hp.node("A", issue="Issue-1", est=["2h", "3h"]), hp.node("B", issue="Issue-2", est="4h"))
    result = build_all(load_config(write_site_tree(tmp_path, {"alpha": source})))
    page = week._Page(result.plan, result)
    page.title("alpha", "Issue-1")
    page.title("alpha", "Issue-2")
    assert page.named[("alpha", "Issue-1")][3] == "[2h, 3h]"
    assert page.named[("alpha", "Issue-2")][3] == "4h"
