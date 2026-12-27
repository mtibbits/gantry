"""The page render helpers: escaping, the one-pass fill, the JSON embedding
and the fixed class sets (#9)."""

import dataclasses
import json
import re

import pytest

from gantry.render import (
    CLASS_TOKENS,
    MODEL_CLASSES,
    STATE_CLASSES,
    Markup,
    embed_json,
    esc,
    fill,
    model_class,
    slack_class,
    state_class,
)
from gantry.model import EST_ABSENT, EstValue
from page_safety import HOSTILE


@pytest.mark.verifies("gantry:QA-5")
def test_esc_escapes_five():
    assert esc("&<>\"'") == "&amp;&lt;&gt;&quot;&#x27;"
    assert esc(3) == "3"


@pytest.mark.verifies("gantry:QA-5")
def test_fill_single_pass():
    assert fill("{{A}}|{{B}}", A="{{B}}", B=Markup("<i>x</i>")) == "{{B}}|<i>x</i>"
    assert fill("{{A}}", A="<i>") == "&lt;i&gt;"


def test_fill_refuses_missing_and_unused():
    with pytest.raises(ValueError) as exc:
        fill("{{A}} {{B}}", A="a")
    assert str(exc.value) == "template placeholder B has no value"
    with pytest.raises(ValueError) as exc:
        fill("{{A}}", A="a", C="c")
    assert str(exc.value) == "template value C is not used"


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("value", [*HOSTILE, {"__proto__": {"polluted": HOSTILE[0]}, "k": [HOSTILE[6]]}])
def test_embed_json_round_trip(value):
    text = embed_json(value)
    assert isinstance(text, Markup)
    assert json.loads(text) == value
    for bad in ("<", ">", "&", "\u2028", "\u2029"):
        assert bad not in text


FALLBACKS = ["Opus", HOSTILE[3], "", ["opus"], "opus x", "done", "inherit"]


def test_class_lookup_both_branches():
    for key, token in MODEL_CLASSES.items():
        assert model_class(key) == token
    for key, token in STATE_CLASSES.items():
        assert state_class(key) == token
    for value in FALLBACKS:
        assert model_class(value) == "m-other"
        assert state_class(value) == "st-other"
    assert model_class("opus") == "m-opus"
    # Only an absent tier is m-none (#106); an absent state is still st-other.
    assert model_class(None) == "m-none"
    assert state_class(None) == "st-other"
    assert state_class("in_progress") == "st-wip"
    assert [slack_class(s) for s in (0, 1, 3, 4)] == ["crit", "near", "near", "free"]


def test_class_tokens_are_safe():
    for token in CLASS_TOKENS:
        assert re.fullmatch(r"[a-z][a-z0-9-]*", token), token
    assert CLASS_TOKENS == {
        "m-haiku", "m-sonnet", "m-opus", "m-fable", "m-other", "m-none",
        "st-pending", "st-wip", "st-stuck", "st-blocked", "st-parked", "st-other",
        "crit", "near", "free", "unest", "pr-hi", "pr-p0",
    }


# The week view's shared display helpers (#38): one hours rule, the
# unestimated label, and the week's class tables outside CLASS_TOKENS.
from gantry import planner  # noqa: E402
from gantry import render  # noqa: E402


def test_hours_text_literals():
    cases = [(135 / 60, "2.25 h"), (120 / 60, "2 h"), (7 / 60, "0.12 h"), (15 / 60, "0.25 h"), (0.0, "0 h"),
             (270 / 60, "4.5 h"), (181.5 / 60, "3.03 h"), (52.5 / 60, "0.88 h"), (1717.5 / 60, "28.63 h")]
    assert [render.hours_text(h) for h, _ in cases] == [text for _, text in cases]


def _whole_minutes(m):
    # Integer-only: m minutes as hundredths of an hour, half up.
    cents = (m * 100 + 30) // 60
    return f"{cents // 100}.{cents % 100:02d}".rstrip("0").rstrip(".") + " h"


def test_hours_text_whole_minutes():
    bad = [m for m in [*range(200_000), 60_000_000_000] if render.hours_text(m / 60) != _whole_minutes(m)]
    assert bad == []


def test_decimals_rounds_once_half_up():
    # hundredths is decimals at two places; the week view writes a scaling factor at four (#39).
    values = (135 / 60, 2.0, 7 / 60, 3.025, 0.0, 28.625, -1.005, -0.001)
    assert [render.hundredths(x) for x in values] == [render.decimals(x, 2) for x in values] == [
        "2.25", "2", "0.12", "3.03", "0", "28.63", "-1.01", "0"]
    cases = [(1.5, "1.5"), (1.01875, "1.0188"), (2 / 3, "0.6667"), (0.00005, "0.0001"), (0.00004, "0"),
             (-0.6, "-0.6"), (3.0, "3"), (10080.0, "10080")]
    assert [render.decimals(x, 4) for x, _ in cases] == [text for _, text in cases]


@pytest.mark.verifies("gantry:FR-11")
@pytest.mark.parametrize("lo, hi, text", [
    (2, 4, "2-4 h"), (2.4, 4, "2.5-4 h"), (3, 3, "3 h"), (2.9, 3.1, "3 h"), (2.25, 2.75, "2.5-3 h"),
    (0, 4, "0-4 h"), (10, 20, "10-20 h"), (0.1, 0.2, "0 h")])
def test_half_hours_text(lo, hi, text):
    # Each end to the nearest half hour, a quarter up; one figure when the rounded ends agree (#33).
    assert render.half_hours_text(lo, hi) == text


def test_worksite_hours_are_the_shared_format():
    from gantry.model import Estimate
    from gantry.views import worksite
    from helpers_portfolio import node, site

    assert not hasattr(worksite, "_h")
    # Two leaves, one waiting on the other: the network draws no box for a leaf with no edge.
    data = site(node("Survey", issue="Issue-1"), node("Dig", issue="Issue-2", depends_on=["Issue-1"]))
    leaves = tuple(dataclasses.replace(leaf, estimate=Estimate(11 / 6, 11 / 6, "est", "time", None))
                   for leaf in data.leaves)
    page = worksite.render_page("alpha", dataclasses.replace(data, leaves=leaves), default_unit_hours=6)
    metas = re.findall(r'<text class="nmeta"[^>]*>([^<]*)</text>', page)
    assert metas and all(text.endswith("1.83 h") for text in metas), metas


def test_unestimated_text():
    # From the leaf's typed est (#13), never its text.
    assert render.unestimated_text(EstValue("non_time", quantity=3, unit="pr")) == "unestimated (3 pr)"
    assert render.unestimated_text(EstValue("non_time", quantity=2.5, unit="pr")) == "unestimated (2.5 pr)"
    assert render.unestimated_text(EstValue("non_time", quantity=0, unit="pr")) == "unestimated (0 pr)"
    for est in (EstValue("time", 2, 2), None, EST_ABSENT, EstValue("placeholder"), EstValue("unparseable", raw="3pr")):
        assert render.unestimated_text(est) == "unestimated", est
    assert render.non_time_text(EstValue("non_time", quantity=3, unit="pr")) == "3 pr"
    assert render.non_time_text(EstValue("time", 2, 2)) is None and render.non_time_text(None) is None


def test_week_class_tables():
    assert render.TAG_CLASSES == {"scored": "tag-scored", "measured": "tag-measured",
                                  "declared": "tag-declared", "estimated": "tag-estimated"}
    assert render.TIER_CLASSES == {"p0": "tier-p0", "started": "tier-started", "fair_share": "tier-fair"}
    assert render.REASON_CLASSES == {
        "paused": "why-paused",
        "blocked_externally": "why-blocked", "parked": "why-parked", "waits_on_cycle": "why-cycle",
        "cross_site_cycle": "why-cross-cycle", "waits_on_site_absent": "why-site-absent",
        "waits_on_unresolved": "why-unresolved", "waits_on_unplanned": "why-waits", "beyond_horizon": "why-beyond",
    }
    # One class per reason, in the planner's order (#39 put paused first).
    assert tuple(render.REASON_CLASSES) == planner.UNPLANNED_REASONS
    assert render.tag_class("measured") == "tag-measured"
    assert render.tier_class("fair_share") == "tier-fair"
    assert render.reason_class("parked") == "why-parked"
    assert render.reason_class("paused") == "why-paused"
    for value in ("unknown", None, ["p0"], 3):
        assert render.tag_class(value) == "tag-other"
        assert render.tier_class(value) == "tier-other"
        assert render.reason_class(value) == "why-other"
    week = render.WEEK_CLASSES
    assert week == {*render.TAG_CLASSES.values(), "tag-other", *render.TIER_CLASSES.values(), "tier-other",
                    *render.REASON_CLASSES.values(), "why-other"}
    for token in week:
        assert re.fullmatch(r"[a-z][a-z0-9-]*", token), token
    assert not week & CLASS_TOKENS
