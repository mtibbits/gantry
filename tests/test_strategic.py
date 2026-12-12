"""The strategic page's model (#23): backlog shares, intended shares, gaps,
groups and the headline, as values. The page's texts are in
tests/test_strategic_page.py."""

import math
from datetime import date

import pytest

import helpers_portfolio as hp
from gantry import actuals, strategic
from gantry.build import build_all, write_all
from gantry.config import load_config
from gantry.strategic import GapBasis, attach_effort, backlog_shares, largest_gap, strategic_model
from gantry.views.strategic import non_time_texts
from helpers_config import add_top_level, copy_samples, replace_bytes, write_site_tree
from sample_roles import BUSY, NO_WBS, OWN_UNIT, SMALL, UNESTIMATED, UNREADABLE

# The samples at their as-of date (U1): hours per built site, at the default unit of 6. Leaf hours are
# devagent's (#13): orchard's 2w and lighthouse's d and w values at 8 and 40 agent hours; harbor's leaves
# carry their own ranges, and its ?w Issue-7 counts at the default unit.
HOURS = {BUSY: 118, OWN_UNIT: 110, UNESTIMATED: 30, SMALL: 228}
TOTAL = 486
SAMPLE_SHARES = "shares = { harbor = 50, orchard = 30, quarry = 20 }"  # the 2026-01-05 allocation


def build(copy):
    return build_all(load_config(copy / "gantry.sample.toml"), samples=copy)


def samples(tmp_path, shares=None, actuals=True):
    """A samples copy, its 2026-01-05 shares replaced by `shares` (TOML inline-table body). With
    actuals=False its document is the sample document without actuals (copy_samples, #25)."""
    copy = copy_samples(tmp_path, actuals=actuals)
    if shares is not None:
        replace_bytes(copy / "portfolio.md", SAMPLE_SHARES, f"shares = {{ {shares} }}")
    return copy


def groups_of(model):
    return [(g.kind, g.br_id, g.sites) for g in model.groups]


def gaps(model):
    return {name: p.gap for name, p in model.panels.items() if p.gap is not None}


# --- the backlog share (AC3) -----------------------------------------------------------


@pytest.mark.verifies("gantry:FR-13")
def test_backlog_share_is_hours_over_built_sum(tmp_path):
    shares = backlog_shares(build(samples(tmp_path)))
    assert list(shares) == [BUSY, OWN_UNIT, UNESTIMATED, SMALL]
    for name, hours in HOURS.items():
        assert math.isclose(shares[name].hours, hours)
        assert math.isclose(shares[name].share, hours / TOTAL * 100)
    assert math.isclose(sum(s.share for s in shares.values()), 100)


def test_site_counted_once(tmp_path):
    result = build(samples(tmp_path))
    model = strategic_model(result)
    assert sum(BUSY in sites for _, _, sites in groups_of(model)) == 2
    assert math.isclose(model.total_hours, TOTAL)
    assert math.isclose(model.total_hours, sum(s.hours for s in result.summaries if s.status == "built"))


@pytest.mark.verifies("gantry:FR-7")
def test_unestimated_site_at_default_unit(tmp_path):
    quarry = backlog_shares(build(samples(tmp_path)))[UNESTIMATED]
    assert math.isclose(quarry.hours, 5 * 6)
    assert quarry.unestimated_count == 5


@pytest.mark.verifies("gantry:FR-5")
def test_own_unit_at_default_unit(tmp_path):
    orchard = backlog_shares(build(samples(tmp_path)))[OWN_UNIT]
    assert orchard.non_time == {"pt": {"quantity": 13.0, "leaves": 2}}
    assert not hasattr(orchard, "non_time_split")
    assert non_time_texts(orchard) == [ORCHARD_PT]


# orchard's site-only unit line, from the sample: 5pt and 8pt, each at the default unit (#13).
ORCHARD_PT = ("also 13 pt in this site's own unit, left out of totals across sites; 2 leaves, 2 of them at the "
              "default unit (counted as unestimated)")
ESTIMATES_ROW = "| # | title | effort | hours |\n|---|---|---|---|\n| #6 | Lay the drip lines | M | 8-16 |\n"


def with_estimates_row(tmp_path):
    """U3: a samples copy whose orchard has an estimates file giving Issue-6 (8pt) hours."""
    copy = samples(tmp_path)
    (copy / OWN_UNIT / "estimates-2026-01-15-x.md").write_bytes(ESTIMATES_ROW.encode("utf-8"))
    return copy


def test_non_time_leaf_with_estimates_row(tmp_path):
    # The row's hours are not read (#13): the non-time leaf stays at the default unit.
    orchard = backlog_shares(build(with_estimates_row(tmp_path)))[OWN_UNIT]
    assert orchard.non_time == {"pt": {"quantity": 13.0, "leaves": 2}}
    assert non_time_texts(orchard) == [ORCHARD_PT]
    assert orchard.unestimated_count == 5


def test_default_unit_hours_moves_both_shares(tmp_path):
    base = backlog_shares(build(samples(tmp_path / "base")))
    copy = samples(tmp_path / "twelve")
    add_top_level(copy / "gantry.sample.toml", "default_unit_hours = 12\n")
    moved = backlog_shares(build(copy))
    # orchard: its 2w (80 h) and five leaves at 12.
    assert math.isclose(moved[UNESTIMATED].hours, 60) and math.isclose(moved[OWN_UNIT].hours, 140)
    for name in (UNESTIMATED, OWN_UNIT):
        assert not math.isclose(moved[name].share, base[name].share)


# --- intended shares and the gap (AC4) ---------------------------------------------------


@pytest.mark.verifies("gantry:FR-13")
def test_off_page_share_and_comparable_gap(tmp_path):
    result = build(samples(tmp_path, "harbor = 35, orchard = 30, quarry = 20, bakery = 10, ferry = 5"))
    model = strategic_model(result)
    assert math.isclose(model.off_not_built, 10) and math.isclose(model.off_not_in_config, 5)
    given = {BUSY: 35, OWN_UNIT: 30, UNESTIMATED: 20}
    assert set(gaps(model)) == set(given)
    for name, share in given.items():
        backlog = HOURS[name] / TOTAL * 100
        assert math.isclose(model.panels[name].comparable, share / 85 * 100)
        assert math.isclose(model.panels[name].gap, abs(backlog - share / 85 * 100))
    assert not math.isclose(model.panels[BUSY].gap, abs(HOURS[BUSY] / TOTAL * 100 - 35))
    assert model.panels[NO_WBS].intended == 10 and model.panels[NO_WBS].gap is None


def test_zero_share_places_and_competes(tmp_path):
    model = strategic_model(build(samples(tmp_path, "harbor = 26, orchard = 25, quarry = 0, lighthouse = 49")))
    (placed,) = [sites for kind, _, sites in groups_of(model) if kind == "no_requirement"]
    assert placed == (UNESTIMATED, SMALL)
    assert model.headline.site == UNESTIMATED and model.headline.intended == 0
    assert math.isclose(model.panels[UNESTIMATED].gap, 30 / TOTAL * 100)  # ≈6.17
    assert math.isclose(model.panels[SMALL].gap, abs(228 / TOTAL * 100 - 49))  # ≈2.09


def test_requirement_placed_site_without_share_is_in_no_other_group(tmp_path):
    """AC1's "never both" where it can break: harbor serves two requirements but the allocation gives
    it no share, so it is only in those two groups; "no intended share set" holds only unplaced sites."""
    model = strategic_model(build(samples(tmp_path, "orchard = 60, quarry = 40")))
    assert groups_of(model) == [("br", "life:BR-1", (BUSY,)), ("br", "life:BR-2", (BUSY,)),
                                ("br", "life:BR-3", (OWN_UNIT,)), ("no_requirement", None, (UNESTIMATED,)),
                                ("no_share", None, (SMALL,)), ("not_built", None, (NO_WBS, UNREADABLE))]
    harbor = model.panels[BUSY]
    assert harbor.intended is None and harbor.comparable is None and harbor.gap is None


ALLOCATION = """# Portfolio

## Business requirements

- BR-1: Keep the fixture small.

## Settings

```toml
portfolio_version = 1

[[allocation]]
from = 2026-01-01
shares = {{ {shares} }}
```
"""


def planner_install(tmp_path, shares, wbs):
    from test_planner import install

    return build_all(load_config(install(tmp_path, "states", wbs=wbs, portfolio=ALLOCATION.format(shares=shares))
                                 / "gantry.toml"))


def only(est):
    """A site of one open leaf, Issue-1, of estimate `est`."""
    return hp.source(f"# S\n\n- [ ] Only {{issue: Issue-1, est: {est}, h: 1}}\n".encode("utf-8"),
                     hp.node("Only", issue="Issue-1", est=est, h="1"), start=3)


SAME = only("6h")
FINISHED = hp.source(b"# S\n\n- [x] Done {issue: Issue-1}\n", hp.node("Done", glyph="x", issue="Issue-1"), start=3)


def test_headline_tie_by_config_order(tmp_path):
    model = strategic_model(planner_install(tmp_path, "a = 50, b = 50", {"a": SAME, "b": SAME}))
    assert gaps(model) == {"a": 0, "b": 0}
    assert model.headline.site == "a"


def test_headline_two_site_tie_is_not_float_noise(tmp_path):
    """Two built sites with shares always tie: 1 h and 2 h against 10 and 90
    give both a gap of 23 1/3, which floats compute a hair apart."""
    model = strategic_model(planner_install(tmp_path, "a = 10, b = 90", {"a": only("1h"), "b": only("2h")}))
    assert math.isclose(gaps(model)["a"], gaps(model)["b"])
    assert model.headline.site == "a"


def test_headline_gaps_a_hundredth_apart_do_not_tie(tmp_path):
    """The tie is for floating-point error only: harbor's gap (about 10.0002 points) and quarry's
    (about 10.0172) are not a tie, so quarry, later in config order, is the headline."""
    model = strategic_model(build(samples(tmp_path, "harbor = 34.28, orchard = 12.63, quarry = 16.19, "
                                                    "lighthouse = 36.90")))
    found = gaps(model)
    assert 0.01 < found[UNESTIMATED] - found[BUSY] < 0.02
    assert max(found.values()) == found[UNESTIMATED]
    assert model.headline.site == UNESTIMATED


def test_headline_ranks_unrounded_gaps(tmp_path):
    """Two gaps that both show as 7 points: the larger unrounded one wins, though it is later in config order."""
    model = strategic_model(build(samples(tmp_path, "harbor = 31, orchard = 22, quarry = 7, lighthouse = 40")))
    shown = {name: round(gap) for name, gap in gaps(model).items()}
    assert shown[SMALL] == max(shown.values()) == 7 and list(shown.values()).count(7) == 2
    assert model.headline.site == SMALL


def test_allocation_by_as_of(tmp_path):
    result = build(samples(tmp_path))
    assert strategic_model(result, date(2026, 1, 20)).allocation.from_date == date(2026, 1, 5)
    assert strategic_model(result, date(2026, 3, 2)).allocation.from_date == date(2026, 3, 2)
    early = strategic_model(result, date(2025, 11, 30))
    assert early.allocation is None and early.headline is None
    assert all(p.intended is None and p.comparable is None for p in early.panels.values())


def test_no_portfolio_file(tmp_path):
    copy = samples(tmp_path)
    replace_bytes(copy / "gantry.sample.toml", 'portfolio_file = "portfolio.md"\n', "")
    model = strategic_model(build(copy))
    assert model.configured is False and model.allocation is None and model.report == ()
    assert groups_of(model) == [("no_share", None, (BUSY, OWN_UNIT, UNESTIMATED, SMALL)),
                                ("not_built", None, (NO_WBS, UNREADABLE))]


def test_extremes(tmp_path):
    # Every leaf finished: no backlog share, so no gap and no headline.
    model = strategic_model(planner_install(tmp_path, "a = 50, b = 50", {"a": FINISHED, "b": FINISHED}))
    assert all(b.share is None for b in model.backlog.values()) and len(model.backlog) == 2
    assert gaps(model) == {} and model.headline is None
    # Shares only on names that are unknown or not built: nothing comparable.
    model = strategic_model(build(samples(tmp_path / "off", "bakery = 50, ferry = 50")))
    assert all(p.comparable is None for p in model.panels.values())
    assert model.headline is None
    # Explicit zero shares on every built site: the built sum is 0 (B5).
    model = strategic_model(planner_install(tmp_path, "a = 0, b = 0, ghost = 100", {"a": SAME, "b": SAME}))
    assert [p.comparable for p in model.panels.values()] == [None, None]
    assert [p.intended for p in model.panels.values()] == [0, 0]
    assert model.headline is None
    # Leaves held out by a cycle are open but not in hours (B5).
    sites = {"done": hp.DONE_SITE, "held": hp.HELD_SITE}
    model = strategic_model(build_all(load_config(write_site_tree(tmp_path / "held", sites))))
    panel = model.panels["held"]
    assert (panel.open_leaves, panel.held_out, panel.backlog.hours) == (2, 2, 0)
    assert [b.share for b in model.backlog.values()] == [None, None]


# --- why a panel has no gap (#29 D1) -----------------------------------------------------


@pytest.mark.verifies("gantry:SR-6")
def test_gap_reason_names_why_no_gap(tmp_path):
    from gantry.strategic import NO_GAP_NO_OPEN_WORK, NO_GAP_NO_SHARE, NO_GAP_SHARES_ZERO

    copy = samples(tmp_path / "none")
    replace_bytes(copy / "gantry.sample.toml", 'portfolio_file = "portfolio.md"\n', "")
    model = strategic_model(build(copy))
    built = [p for p in model.panels.values() if p.built]
    assert len(built) == 4
    assert all(p.gap is None and p.gap_reason == NO_GAP_NO_SHARE for p in built)
    assert all(p.gap_reason is None for p in model.panels.values() if not p.built)
    # Every site done, both with shares: no open work; a site with no share still names its share first.
    model = strategic_model(planner_install(tmp_path / "done", "a = 50, ghost = 50", {"a": FINISHED, "b": FINISHED}))
    assert [p.gap_reason for p in model.panels.values()] == [NO_GAP_NO_OPEN_WORK, NO_GAP_NO_SHARE]
    model = strategic_model(planner_install(tmp_path / "zero", "a = 0, b = 0, ghost = 100",
                                            {"a": SAME, "b": SAME}))
    assert [p.gap_reason for p in model.panels.values()] == [NO_GAP_SHARES_ZERO] * 2
    model = strategic_model(build(samples(tmp_path / "demo")))
    assert model.panels[BUSY].gap is not None and model.panels[BUSY].gap_reason is None
    assert model.panels[SMALL].gap is None and model.panels[SMALL].gap_reason == NO_GAP_NO_SHARE
    assert model.panels[NO_WBS].built is False and model.panels[NO_WBS].gap_reason is None


# --- effort on the model (#25) -----------------------------------------------------------
# The actuals are tests/test_actuals.py's fixtures (ta), read as of 2026-01-20 over 4 weeks: the
# window is 2025-12-24 to 2026-01-20. Every site there is open leaves with no estimate, so a site's
# backlog share is its share of the leaves.

DAY = date(2026, 1, 20)
EFFORT, BACKLOG = GapBasis("effort", None), GapBasis("backlog", None)


def allocation(shares, weeks=None):
    """ALLOCATION's portfolio file with the one allocation `shares`, and an effort window of
    `weeks` when given."""
    text = ALLOCATION.format(shares=shares)
    if weeks is None:
        return text
    assert text.endswith("```\n")
    return text[:-4] + f"\n[thresholds]\neffort_window_weeks = {weeks}\n```\n"


def effort_build(folder, shares, sites, slots, weeks=None):
    """The build, as of 2026-01-20, of a write_site_tree installation of `sites` in the new
    `folder`: its portfolio file is allocation(shares, weeks) and its document holds the actuals
    `slots`, as ta.built gives them."""
    import test_actuals as ta

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "portfolio.md").write_bytes(allocation(shares, weeks).encode("utf-8"))
    return ta.built(folder, sites, slots, as_of="2026-01-20", portfolio_file='"portfolio.md"')


def with_effort(result, weeks=4):
    """strategic_model(result) with the effort of `result` attached, as the build attaches it:
    the summary and the attention as of 2026-01-20, over `weeks`."""
    summary = actuals.effort_summary(result, DAY, weeks)
    return attach_effort(strategic_model(result), summary, actuals.attention_per_finished_issue(result, DAY),
                         pace=None, pace_all=None)


def worked(**seconds):
    """({site: one open leaf, Issue-1}, its slots): each site of `seconds` seen, with that much
    operator time on its one issue, worked inside the window."""
    import test_actuals as ta

    return ({name: ta.ONE for name in seconds},
            {(name, "Issue-1"): ta.seen_slot(spent, 100) for name, spent in seconds.items()})


def effort_gaps(model):
    return {name: p.effort_gap for name, p in model.panels.items() if p.effort_gap is not None}


def effort_no_gap(model):
    """(effort gap, why not) of each panel, in config order."""
    return [(p.effort_gap, p.effort_gap_reason) for p in model.panels.values()]


def test_nothing_attached_is_the_backlog_basis(tmp_path):
    """D9: a model no effort was attached to says nothing of effort, and the gap basis is backlog."""
    model = strategic_model(build(samples(tmp_path)))
    assert model.gap_basis == BACKLOG
    assert (model.effort, model.effort_headline, model.incomplete_sites) == (None, None, 0)
    assert all((p.effort, p.attention, p.effort_gap, p.effort_gap_reason) == (None, None, None, None)
               for p in model.panels.values())


@pytest.mark.verifies("gantry:FR-13")
def test_effort_gap_on_each_panel(tmp_path, monkeypatch):
    import test_actuals as ta
    from gantry.strategic import NO_GAP_NO_SHARE, NO_GAP_SHARES_ZERO

    # Operator time in the window: alpha 3 h, beta 1 h, gamma none (last worked the day before it).
    # delta's hour is a site's that is not built.
    sites, slots = worked(alpha=10800, beta=3600, gamma=7200, delta=3600)
    slots["gamma", "Issue-1"] = ta.seen_slot(7200, 100, events=(ta.event(ta.DAY_BEFORE),))
    ta.not_rendered(monkeypatch, "delta")
    result = effort_build(tmp_path / "gaps", "alpha = 40, gamma = 24, delta = 16, ghost = 20", sites, slots)
    base = strategic_model(result)
    summary = actuals.effort_summary(result, DAY, 4)
    attention = actuals.attention_per_finished_issue(result, DAY)
    model = attach_effort(base, summary, attention, pace=None, pace_all=None)
    built = ("alpha", "beta", "gamma")
    assert [model.panels[name].effort.effort_share for name in built] == pytest.approx([75, 25, 0])
    # The comparable intended shares are over the built sites' 64: 62.5, none and 37.5.
    assert [model.panels[name].comparable for name in built] == [pytest.approx(62.5), None, pytest.approx(37.5)]
    # |62.5 - 75| and |37.5 - 0|: a site with no work in the window has a share, 0, and so a gap.
    assert effort_gaps(model) == pytest.approx({"alpha": 12.5, "gamma": 37.5})
    assert effort_no_gap(model)[1] == (None, NO_GAP_NO_SHARE)
    assert [p.effort_gap_reason for name, p in model.panels.items() if name != "beta"] == [None, None, None]
    # The summary and each built site's own objects are attached, not copies.
    assert model.effort is summary
    assert all(model.panels[name].effort is summary.sites[name] for name in built)
    assert all(model.panels[name].attention is attention[name] for name in built)
    delta = model.panels["delta"]
    assert (delta.built, delta.effort, delta.attention, delta.effort_gap, delta.effort_gap_reason) == (
        False, None, None, None, None)
    # The backlog side is as strategic_model alone gives it: thirds against 62.5 and 37.5.
    assert gaps(model) == gaps(base)
    assert gaps(model) == pytest.approx({"alpha": 62.5 - 100 / 3, "gamma": 37.5 - 100 / 3})
    assert [(p.gap, p.gap_reason, p.comparable, p.backlog) for p in model.panels.values()] == [
        (p.gap, p.gap_reason, p.comparable, p.backlog) for p in base.panels.values()]
    assert base.headline.site == "alpha" and model.headline is model.panels["alpha"]
    # The effort headline is the largest effort gap's panel, another site here.
    assert model.gap_basis == EFFORT and model.effort_headline is model.panels["gamma"]
    assert base.effort_headline is None and base.gap_basis == BACKLOG

    # Explicit zero shares on every built site: an effort share with nothing comparable to set it against.
    zero = with_effort(effort_build(tmp_path / "zero", "alpha = 0, beta = 0, ghost = 100",
                                    *worked(alpha=3600, beta=3600)))
    assert effort_no_gap(zero) == [(None, NO_GAP_SHARES_ZERO)] * 2
    assert zero.gap_basis == EFFORT and zero.effort_headline is None
    # No effort share, no reason of the gap's: the site's state says why (alpha has no actuals and
    # no intended share). beta's 100% against its 100 is a gap of 0.
    unseen = with_effort(effort_build(tmp_path / "unseen", "beta = 100", *ta.FIXTURES["no_objects"]))
    assert unseen.panels["alpha"].effort.state == "no_actuals" and unseen.panels["alpha"].intended is None
    assert effort_no_gap(unseen) == [(None, None), (0, None)]
    # No actuals in the document: no site has an effort share, so none has an effort gap or its reason.
    plain = with_effort(effort_build(tmp_path / "plain", "alpha = 50, ghost = 50", {"alpha": ta.ONE, "beta": ta.ONE},
                                     None))
    assert plain.effort.no_data == "no data: no actuals in the portfolio JSON"
    assert effort_no_gap(plain) == [(None, None), (None, None)]


def site_in(state, name):
    """(a site's leaves, its slots) for a site `name` whose effort state is `state`."""
    import test_actuals as ta

    if state == "partial":
        return ta.TWO, {(name, "Issue-1"): ta.seen_slot(3600, 200), (name, "Issue-2"): ta.unseen_slot()}
    slot = {"complete": ta.seen_slot(3600, 600), "no_sessions": ta.unseen_slot(), "no_actuals": None,
            "no_events": ta.seen_slot(7200, 900, events=None)}[state]
    return ta.ONE, {} if slot is None else {(name, "Issue-1"): slot}


def in_states(*states):
    """(sites, slots): site `s<i>` in the i-th of `states`, in that config order."""
    sites, slots = {}, {}
    for i, state in enumerate(states):
        sites[f"s{i}"], held = site_in(state, f"s{i}")
        slots.update(held)
    return sites, slots


@pytest.mark.verifies("gantry:FR-14")
def test_gap_basis(tmp_path):
    import test_actuals as ta

    def attached(name, sites=None, slots=None, edit=None):
        """The model, effort attached, of the fixture `name`, or of `sites` and `slots` built in a
        folder of that name."""
        if sites is None:
            sites, slots = ta.FIXTURES[name]
        return with_effort(ta.built(tmp_path / name, sites, slots, edit))

    def basis(*args, **kwargs):
        return attached(*args, **kwargs).gap_basis

    def incomplete(parts):
        return GapBasis("backlog", f"effort share incomplete ({parts})")

    assert basis("complete") == GapBasis("effort", None)
    assert basis("zero_tokens") == GapBasis("effort", None)  # the token share is not the basis
    assert basis("partial") == incomplete("1 site partial")
    assert basis("no_sessions") == incomplete("1 site without sessions")
    assert basis("no_objects") == incomplete("1 site without actuals")
    assert basis("no_events") == incomplete("1 site without event history")
    # Every kind at once: the parts keep their fixed order, whatever the config order is.
    mixed = attached("mixed", *in_states("no_events", "no_actuals", "complete", "no_sessions", "partial", "partial"))
    assert [site.state for site in mixed.effort.sites.values()] == [
        "no_events", "no_actuals", "complete", "no_sessions", "partial", "partial"]
    assert mixed.gap_basis == incomplete(
        "2 sites partial, 1 site without sessions, 1 site without actuals, 1 site without event history")
    more = in_states("no_events", "no_actuals", "no_sessions", "partial", "no_sessions", "no_actuals", "no_events",
                     "no_events", "complete")
    assert basis("more", *more) == incomplete(
        "1 site partial, 2 sites without sessions, 2 sites without actuals, 3 sites without event history")
    assert basis("two", *in_states("no_events", "complete", "partial")) == incomplete(
        "1 site partial, 1 site without event history")

    def not_shown(reason):
        return GapBasis("backlog", f"effort share not shown ({reason})")

    # No actuals for the page: its one reason, not the per-site counts (alpha is `no_actuals` there too).
    plain = attached("plain", {"alpha": ta.TWO}, None)
    assert plain.effort.incomplete_sites == 1 and plain.gap_basis == not_shown("no actuals in the portfolio JSON")
    # devagent reported its file unavailable beside seen slots.
    stale = hp.ACTUALS_STALE.format(path="devagent-home/actuals.json")
    assert basis("stale", *ta.FIXTURES["whole"], edit=lambda doc: hp.unavailable(doc, stale)) == not_shown(
        "actuals stale")
    # Actuals, and no operator time to be a share of.
    assert basis("zero_time") == not_shown("no operator time recorded in the last 4 weeks")
    # A site's unseen time comes before the total of 0: alpha is partial, with no operator time anywhere.
    sites = {"alpha": ta.TWO, "beta": ta.ONE}
    slots = {("alpha", "Issue-1"): ta.seen_slot(0, 400), ("alpha", "Issue-2"): ta.unseen_slot(),
             ("beta", "Issue-1"): ta.seen_slot(0, 600)}
    idle = attached("idle", sites, slots)
    assert idle.effort.sites["alpha"].state == "partial"
    assert idle.gap_basis == incomplete("1 site partial")

    # The sites with time not seen here, for the shares that are shown: none when no share is.
    assert [attached(f"{name}-again", *ta.FIXTURES[name]).incomplete_sites
            for name in ("complete", "partial", "zero_time")] == [0, 1, 0]
    assert mixed.incomplete_sites == 5
    assert idle.incomplete_sites == 1  # the token share is shown, and misses alpha's unseen issue
    assert plain.incomplete_sites == 0
    # Nothing attached: backlog, with no reason to give.
    assert strategic_model(ta.built(tmp_path / "bare", *ta.FIXTURES["complete"])).gap_basis == GapBasis("backlog", None)


def test_gap_basis_parts_are_the_incomplete_states():
    """The reason counts every state that makes effort share incomplete, by the summary's own names."""
    assert sorted(state for state, _, _ in strategic.INCOMPLETE_PARTS) == sorted(actuals.INCOMPLETE_STATES)
    assert [state for state, _, _ in strategic.INCOMPLETE_PARTS] == ["partial", "no_sessions", "no_actuals",
                                                                    "no_events"]


def test_effort_headline_tie(tmp_path):
    def headline_of(name, shares, **seconds):
        model = with_effort(effort_build(tmp_path / name, shares, *worked(**seconds)))
        assert model.gap_basis == EFFORT
        # One ranking for both headlines.
        assert largest_gap(model.panels.values(), lambda p: p.effort_gap) is model.effort_headline
        assert largest_gap(model.panels.values(), lambda p: p.gap) is model.headline
        return model.effort_headline.site if model.effort_headline is not None else None, effort_gaps(model)

    site, found = headline_of("equal", "a = 50, b = 50", a=3600, b=3600)
    assert found == {"a": 0, "b": 0} and site == "a"
    # Two built sites with shares always tie: 1 h and 2 h against 10 and 90 give both an effort gap of
    # 23 1/3, and floats compute the later site's a hair larger. Config order still decides.
    site, found = headline_of("noise", "a = 10, b = 90", a=3600, b=7200)
    assert found["b"] > found["a"] and found["b"] - found["a"] < 1e-9
    assert site == "a"
    # The tie is for floating-point error only. Shares of 30, 30 and 40 against 20, 40.05 and 39.95:
    # b's gap is 10.05 points and a's 10, so b, later in config order, is the headline.
    site, found = headline_of("tenth", "a = 20, b = 40.05, c = 39.95", a=3000, b=3000, c=4000)
    assert found == pytest.approx({"a": 10, "b": 10.05, "c": 0.05})
    assert 0.04 < found["b"] - found["a"] < 0.06
    assert site == "b"
    # The largest wins wherever it is in config order.
    site, found = headline_of("last", "a = 30, b = 30, c = 40", a=3000, b=3000, c=1500)
    assert found == pytest.approx({"a": 10, "b": 10, "c": 20}) and site == "c"
    assert largest_gap([], lambda p: p.gap) is None
    # No effort gap anywhere: no headline.
    site, found = headline_of("none", "ghost = 100", a=3600, b=3600)
    assert found == {} and site is None


def spied(monkeypatch, module, name, seen):
    """Record the model `module.name` is called with, as seen[name], and call it."""
    real = getattr(module, name)

    def spy(result, model, *args, **kwargs):
        seen[name] = model
        return real(result, model, *args, **kwargs)

    monkeypatch.setattr(module, name, spy)


@pytest.mark.verifies("gantry:FR-13", "gantry:FR-16")
def test_build_attaches_effort(tmp_path, monkeypatch):
    import test_actuals as ta
    from gantry import thieves
    from gantry.views import strategic as view

    seen = {}
    spied(monkeypatch, thieves, "derive_thieves", seen)
    spied(monkeypatch, view, "render_strategic", seen)
    result, _, error = write_all(effort_build(tmp_path, "alpha = 70, beta = 10, gamma = 20",
                                              *ta.FIXTURES["complete"], weeks=5))
    assert error is None and result.strategic_error is None
    model = seen["render_strategic"]
    # The effort is on the model before the thieves are derived from it.
    assert seen["derive_thieves"].effort is model.effort and seen["derive_thieves"].gap_basis == EFFORT
    # As of the config's as-of date, over the portfolio file's effort window: 5 weeks reach alpha's
    # third issue, so its 4.5 h are three quarters of the 6 h.
    assert model.as_of == DAY and model.effort.window_weeks == 5
    built = ("alpha", "beta", "gamma")
    assert [model.panels[name].effort.effort_share for name in built] == pytest.approx([75, 25, 0])
    assert all(model.panels[name].effort is model.effort.sites[name] for name in built)
    # Six months of attention, the last the as-of date's.
    months = [(row.year, row.month, row.partial) for row in model.panels["alpha"].attention.months]
    assert len(months) == 6 and months[0] == (2025, 8, False) and months[-1] == (2026, 1, True)
    assert {name: model.panels[name].attention for name in built} == actuals.attention_per_finished_issue(result, DAY)
    assert model.gap_basis == EFFORT and model.incomplete_sites == 0
    # Effort gaps 5, 15 and 20 points; backlog shares 4, 1 and 1 leaves of 6, so the backlog gaps are
    # 3 1/3, 6 2/3 and 3 1/3.
    assert effort_gaps(model) == pytest.approx({"alpha": 5, "beta": 15, "gamma": 20})
    assert gaps(model) == pytest.approx({"alpha": 10 / 3, "beta": 20 / 3, "gamma": 10 / 3})
    # Each headline is the model's own panel, the one the thieves were attached to.
    assert model.effort_headline is model.panels["gamma"] and model.headline is model.panels["beta"]
    assert all(model.panels[name].thieves is not None for name in built)


@pytest.mark.parametrize("module, name", [(actuals, "effort_summary"), (actuals, "attention_per_finished_issue"),
                                          (strategic, "attach_effort")])
def test_effort_fault_fails_the_strategic_page(tmp_path, monkeypatch, module, name):
    """A fault in the effort figures is a model fault: no strategic page, and the index goes without it."""
    import test_actuals as ta

    def broken(*args, **kwargs):
        raise ValueError("x")

    built = effort_build(tmp_path, "alpha = 50, beta = 50", *ta.FIXTURES["partial"])
    monkeypatch.setattr(module, name, broken)
    result, written, error = write_all(built)
    assert error is None and result.strategic_error == "cannot render strategic.html: ValueError: x"
    assert tmp_path / "out" / "strategic.html" not in written and not (tmp_path / "out" / "strategic.html").exists()
