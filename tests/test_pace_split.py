"""The second line of each weekly row (#235, FR-31): the tests, CI and model shares of the agent's
busy time and the Fable share of the tokens, per finished issue, week by week.

In order: the reader (gantry/portfolio_json.py keeps busy time, three kinds of it and the Fable
tokens of each slot), the Fable match, the week row's pooled shares and reasons (gantry/actuals.py),
then the second line on the strategic page and in its data block.
"""

import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

import helpers_devagent as hd
import helpers_portfolio as hp
import sample_portfolio as sp
from gantry import actuals
from gantry import portfolio_json as pj
from gantry.build import write_all
from gantry.portfolio_json import PortfolioLoadError, map_document, read_portfolio
from gantry.roots import directory_roots
from gantry.views import strategic as view
from helpers_docs import markdown_text
from helpers_strategic import page_data
from page_safety import HOSTILE, assert_page_safe
from test_actuals import ACTUALS_SOURCE, FIXTURES, built, demo_pages, done, half_up, page_of, texts
from test_pace import all_no_events_page, closed, dated_page, no_events, page, site_block, stale_page
from test_strategic_page import figures as page_figures
from test_strategic_page import panel_of, panels
from test_worksite_page import by_id, find, text_of, tree

DOCS = Path(__file__).resolve().parent.parent / "docs"

FABLE, OPUS = "claude-fable-5-2", "claude-opus-5-5"
# The second line's reasons, as the page reads them.
BUSY_BREAKDOWN, NO_BUSY = "no breakdown of busy time", "no busy time"
TOKEN_BREAKDOWN, NO_TOKENS = "no breakdown of tokens", "no tokens"


def kinds_of(tests, ci, model, **others):
    """A slot's `time.kinds` as devagent writes it: each kind (main, subagents), the four kinds
    Gantry does not read at 0 unless `others` says otherwise."""
    given = {"model": model, "tests": tests, "ci": ci, **{
        name: (0, 0) for name in ("devagent", "git", "agents", "other")}, **others}
    return {name: {"main": value[0], "subagents": value[1]} if isinstance(value, tuple) else value
            for name, value in given.items()}


KINDS = kinds_of((1500.0, 300.0), (0, 0), (1000.0, 200.5))
MODELS = {FABLE: 250000.25, OPUS: 749999.75}
READ = (3600.0, 1800.0, 0, 1200.5, 250000.25)  # what the reader keeps of KINDS and MODELS over 3600.0 busy seconds


def split_of(issue):
    """The five values of an IssueActuals the second line is worked from."""
    return (issue.agent_busy_s, issue.tests_s, issue.ci_s, issue.model_s, issue.fable_tokens)


def slot_doc(slot):
    """A document of one project whose one issue has `slot`."""
    doc = hp.document(hp.project("alpha", hp.node("A", issue="Issue-1")))
    return hp.with_actuals(doc, {("alpha", "Issue-1"): slot})


def read_slot(slot):
    """The IssueActuals the reader keeps of `slot`."""
    return map_document(slot_doc(slot)).actuals.issues["alpha", "Issue-1"]


# --- the reader (Task 1) --------------------------------------------------------------------


@pytest.mark.verifies("gantry:EI-5")
def test_reader_keeps_busy_kinds_and_fable():
    kept = read_slot(hp.slot(busy=3600.0, kinds=KINDS, by_model=MODELS))
    assert split_of(kept) == READ
    # The fields the reader kept before are as they were.
    assert (kept.operator_s, kept.agent_wall_s, kept.tokens) == (610.0, 4980.5, 2029120.0)
    # A model id is never kept, nor the kinds' own main and subagent seconds.
    assert "claude" not in repr(kept) and "1500" not in repr(kept)
    # An empty `by_model` is read: no model, so no Fable tokens.
    assert read_slot(hp.slot(by_model={})).fable_tokens == 0


WITHOUT = {  # {case: (schema_version, the slot's arguments, the five values kept)}
    "schema 1.3 without any of them": ("1.3", {"busy": hp.ABSENT}, (None, None, None, None, None)),
    "schema 1.5 over a 1.0 actuals file": ("1.5", {}, (5400.0, None, None, None, None)),
    "kinds null": ("1.5", {"kinds": None, "by_model": MODELS}, (5400.0, None, None, None, 250000.25)),
    "by_model and busy time null": ("1.5", {"busy": None, "kinds": KINDS, "by_model": None},
                                    (None, 1800.0, 0, 1200.5, None)),
}


@pytest.mark.verifies("gantry:EI-5", "gantry:SR-6")
@pytest.mark.parametrize("case", WITHOUT)
def test_reader_without_fields_keeps_none(tmp_path, case):
    version, given, expected = WITHOUT[case]

    def at_version(doc):
        doc["schema_version"] = version
        return doc

    slot = hp.slot(**given)
    assert ("kinds" in slot["time"], "by_model" in slot["tokens"]) == ("kinds" in given, "by_model" in given)
    result = built(tmp_path / "site", {"alpha": done("Issue-1")}, {("alpha", "Issue-1"): slot}, edit=at_version)
    document = result.document
    assert document.schema_version == version and document.actuals.wired is True
    assert split_of(document.actuals.issues["alpha", "Issue-1"]) == expected
    # The build succeeds on it, the strategic page included.
    written, _, error = write_all(result)
    assert error is None and written.strategic_error is None
    assert (tmp_path / "site" / "out" / "strategic.html").is_file()


@pytest.mark.verifies("gantry:EI-5")
def test_kinds_missing_one_keeps_none_for_all():
    for missing in pj.SPLIT_KINDS:
        kinds = {name: value for name, value in KINDS.items() if name != missing}
        kept = read_slot(hp.slot(busy=3600.0, kinds=kinds, by_model=MODELS))
        assert split_of(kept) == (3600.0, None, None, None, 250000.25), missing


@pytest.mark.verifies("gantry:EI-5")
def test_unknown_kind_is_ignored():
    # A kind the reader does not read is not looked at: neither a new one nor one of devagent's other four.
    kinds = {**KINDS, "zzz": "not an object", "devagent": 7}
    assert split_of(read_slot(hp.slot(busy=3600.0, kinds=kinds, by_model=MODELS))) == READ


def with_kind(name, value):
    return {"kinds": {**KINDS, name: value}}


AMOUNT = "not a number from 0 to 1e18"
NOT_VALUES = "holds a value that is not a number from 0 to 1e18"
WRONG = {  # {case: (the slot's arguments, where under the slot, the problem)}
    "busy time a string": ({"busy": "1"}, "time.agent_busy_s", AMOUNT),
    "busy time negative": ({"busy": -1}, "time.agent_busy_s", AMOUNT),
    "kinds a list": ({"kinds": []}, "time.kinds", "not an object or null"),
    "a kind a number": (with_kind("tests", 5), "time.kinds.tests", "not an object"),
    "a kind null": (with_kind("tests", None), "time.kinds.tests", "not an object"),
    "a kind without main": (with_kind("ci", {"subagents": 0}), "time.kinds.ci.main", AMOUNT),
    "subagents a string": (with_kind("model", {"main": 0, "subagents": "1"}), "time.kinds.model.subagents", AMOUNT),
    "subagents true": (with_kind("model", {"main": 0, "subagents": True}), "time.kinds.model.subagents", AMOUNT),
    "subagents negative": (with_kind("model", {"main": 0, "subagents": -1}), "time.kinds.model.subagents", AMOUNT),
    "subagents 1e19": (with_kind("model", {"main": 0, "subagents": 1e19}), "time.kinds.model.subagents", AMOUNT),
    "a kind past the bound in sum": (with_kind("tests", {"main": 1e18, "subagents": 1e18}), "time.kinds.tests",
                                     "main and subagents sum past 1e18"),
    "a bad kind beside a missing one": ({"kinds": {"tests": 5}}, "time.kinds.tests", "not an object"),
    "by_model a list": ({"by_model": []}, "tokens.by_model", "not an object or null"),
    "another model past the bound": ({"by_model": {FABLE: 1, OPUS: 2e18}}, "tokens.by_model", NOT_VALUES),
    "another model a string": ({"by_model": {FABLE: 1, OPUS: "x"}}, "tokens.by_model", NOT_VALUES),
    "a Fable value negative": ({"by_model": {FABLE: -1}}, "tokens.by_model", NOT_VALUES),
    "Fable values past the bound in sum": ({"by_model": {FABLE: 1e18, "claude-fable-6": 1e18}}, "tokens.by_model",
                                           "Fable values sum past 1e18"),
}


@pytest.mark.verifies("gantry:EI-5")
@pytest.mark.parametrize("case", WRONG)
def test_wrong_shapes_refuse(case):
    given, where, problem = WRONG[case]
    with pytest.raises(PortfolioLoadError) as info:
        read_slot(hp.slot(**given))
    assert info.value.kind == "schema"
    assert str(info.value).endswith(f": $.projects[0].issues[0].actuals.{where}: {problem}")
    # No message names a model.
    assert "claude" not in str(info.value)


@pytest.mark.verifies("gantry:EI-5")
def test_sums_at_the_bound_are_kept():
    # A sum of exactly 1e18 is inside the bound, and two models that are not Fable may sum past it.
    kinds = {**KINDS, "tests": {"main": 5e17, "subagents": 5e17}}
    kept = read_slot(hp.slot(kinds=kinds, by_model={FABLE: 1e18, OPUS: 1e18, "claude-sonnet-5-5": 1e18}))
    assert (kept.tests_s, kept.fable_tokens) == (1e18, 1e18)


# --- the Fable match (Task 1) ---------------------------------------------------------------


@pytest.mark.verifies("gantry:FR-31")
@pytest.mark.parametrize("model, fable", [
    ("claude-fable-5-2", True), ("claude-fable-6", True), ("anthropic/claude-fable-5-2", True),
    ("claude-opus-5-5", False), ("claude-sonnet-5-5", False), ("(unknown)", False), ("fable", False),
    ("Claude-Fable-5-2", False)])
def test_fable_match(model, fable):
    assert pj.is_fable(model) is fable
    assert read_slot(hp.slot(by_model={model: 10, "claude-haiku-5-5": 5})).fable_tokens == (10 if fable else 0)


@pytest.mark.verifies("gantry:FR-31")
def test_doc_states_the_fable_match():
    text = " ".join((DOCS / "strategic-page.md").read_text(encoding="utf-8").split())
    (span,) = re.findall(r"A model is a Fable model when its id contains `([^`]+)`: Gantry's own match on the id, "
                         r"as P0 is its own match on the priority \(FR-9\)\. The match changes only here\.", text)
    assert span == pj.FABLE_MATCH


# --- the derivation (Task 2) ----------------------------------------------------------------

# The pair of the Shares AC: two issues of one week.
PAIR = (
    {"busy": 3600.0, "kinds": kinds_of((1500.0, 300.0), (0, 0), (1000.0, 200.0)), "tokens": 1000000,
     "by_model": {FABLE: 1000000}},
    {"busy": 1800.0, "kinds": kinds_of((0, 0), (600.0, 300.0), (600.0, 0)), "tokens": 3000000,
     "by_model": {OPUS: 3000000}},
)
THIRDS = (100 / 3, 50 / 3, 100 / 3)  # the pair's pooled tests, CI and model shares, in percent


def week(*slots):
    """A week row of one site's issues, each the reader's reading of a slot given as hp.slot's arguments."""
    return actuals.WeekRow(date(2026, 1, 12), False, tuple(
        actuals.Finished("alpha", f"Issue-{n}", read_slot(hp.slot(**given))) for n, given in enumerate(slots, start=1)))


def parts(row):
    return (row.busy_shares, row.busy_reason, row.fable_share, row.token_reason)


@pytest.mark.verifies("gantry:FR-31")
def test_split_shares_pool_the_time():
    row = week(*PAIR)
    assert row.busy_shares == pytest.approx(THIRDS, rel=1e-12) and row.busy_reason is None
    assert row.fable_share == 25.0 and row.token_reason is None
    # Shares of the pooled time: the mean of each issue's own share of tests would be 25.
    assert row.busy_shares[0] != pytest.approx(25.0)


def but(given, **changes):
    return {**given, **changes}


FIRST, SECOND = PAIR
WHOLE = {"busy": 3600.0, "tokens": 1000}  # an issue whose kinds and models a case gives
REASONS = {  # {case: (the slots, busy shares, busy reason, Fable share, token reason)}
    "one issue without kinds": ((FIRST, but(SECOND, kinds=hp.ABSENT)), None, BUSY_BREAKDOWN, 25.0, None),
    "one issue without busy time": ((FIRST, but(SECOND, busy=None)), None, BUSY_BREAKDOWN, 25.0, None),
    "one issue without models": ((FIRST, but(SECOND, by_model=hp.ABSENT)), THIRDS, None, None, TOKEN_BREAKDOWN),
    "no busy time": ((but(FIRST, busy=0, kinds=kinds_of((0, 0), (0, 0), (0, 0))),
                      but(SECOND, busy=0, kinds=kinds_of((0, 0), (0, 0), (0, 0)))), None, NO_BUSY, 25.0, None),
    "no tokens": ((but(FIRST, tokens=0, by_model={}), but(SECOND, tokens=0, by_model={FABLE: 0})), THIRDS, None, None,
                  NO_TOKENS),
    "lacking beats zero": ((but(FIRST, busy=0, tokens=0, by_model={}),
                            but(SECOND, busy=0, kinds=hp.ABSENT, tokens=0, by_model=hp.ABSENT)), None, BUSY_BREAKDOWN,
                           None, TOKEN_BREAKDOWN),
    "kinds above busy time": ((but(WHOLE, kinds=kinds_of((7200, 0), (0, 0), (0, 0)), by_model={FABLE: 1000}),), None,
                              BUSY_BREAKDOWN, 100.0, None),
    "the last kind above busy time": ((but(WHOLE, kinds=kinds_of((0, 0), (0, 0), (3600, 3600)), by_model={}),), None,
                                      BUSY_BREAKDOWN, 0.0, None),
    "Fable above the total": ((but(FIRST, by_model={FABLE: 2000000}),), (50.0, 0.0, 100 / 3), None, None,
                              TOKEN_BREAKDOWN),
    "a share past every float": ((but(FIRST, busy=5e-324, kinds=kinds_of((1e18, 0), (0, 0), (0, 0)), tokens=5e-324,
                                      by_model={FABLE: 1e18}),), None, BUSY_BREAKDOWN, None, TOKEN_BREAKDOWN),
    # Rounds to 100: still a value. Over half a point more rounds to 101.
    "just over the whole": ((but(WHOLE, busy=1000, kinds=kinds_of((1004, 0), (0, 0), (0, 0)), by_model={FABLE: 1004}),),
                            (100.4, 0.0, 0.0), None, 100.4, None),
    "over half a point over the whole": ((but(WHOLE, busy=1000, kinds=kinds_of((1006, 0), (0, 0), (0, 0)),
                                         by_model={FABLE: 1006}),), None, BUSY_BREAKDOWN, None, TOKEN_BREAKDOWN),
    "no issue": ((), None, None, None, None),
}


@pytest.mark.verifies("gantry:FR-31", "gantry:SR-6")
@pytest.mark.parametrize("case", REASONS)
def test_split_reasons(case):
    slots, shares, busy_reason, fable, token_reason = REASONS[case]
    got = parts(week(*slots))
    assert got[0] == (None if shares is None else pytest.approx(shares, rel=1e-12))
    assert got[2] == (None if fable is None else pytest.approx(fable, rel=1e-12))
    assert (got[1], got[3]) == (busy_reason, token_reason)


def dated_slot(day, **given):
    """A seen slot with the split's fields, closed on `day`."""
    return hp.slot(events=((day, "closed", "Issue-1/checklist.md:31"),), **given)


ACROSS_SITES = {"alpha": done("Issue-1", "Issue-2"), "beta": done("Issue-1"), "gamma": done("Issue-1", "Issue-2")}
ACROSS_SLOTS = {
    ("alpha", "Issue-1"): dated_slot("2026-01-13", **FIRST), ("alpha", "Issue-2"): dated_slot("2026-01-16", **SECOND),
    ("beta", "Issue-1"): dated_slot("2026-01-14", busy=5400.0, tokens=1000000, by_model={FABLE: 500000, OPUS: 500000},
                                    kinds=kinds_of((900, 900), (450, 0), (1800, 0))),
    # gamma's event history was not read for one object: its dated issue is in no pooled week.
    ("gamma", "Issue-1"): dated_slot("2026-01-13", busy=100000.0, tokens=9000000, by_model={FABLE: 9000000},
                                     kinds=kinds_of((90000, 0), (0, 0), (0, 0))),
    ("gamma", "Issue-2"): hp.slot(events=None),
}


@pytest.mark.verifies("gantry:FR-31")
def test_split_across_pools_each_issue_once(tmp_path):
    result = built(tmp_path, ACROSS_SITES, ACROSS_SLOTS)
    as_of = date(2026, 1, 21)
    pace = actuals.pace_per_finished_issue(result, as_of)
    across = actuals.pace_across(pace, actuals.effort_summary(result, as_of, 4), as_of)
    assert (across.sites, across.left_out) == (2, 1)
    row = across.weeks[6]
    assert [(f.site, f.issue) for f in row.issues] == [("alpha", "Issue-1"), ("alpha", "Issue-2"), ("beta", "Issue-1")]
    # 3600 + 1800 + 5400 busy seconds, and 1800 + 0 + 1800, 0 + 900 + 450 and 1200 + 600 + 1800 of them.
    assert row.busy_shares == pytest.approx((3600 / 10800 * 100, 1350 / 10800 * 100, 3600 / 10800 * 100), rel=1e-12)
    assert row.fable_share == pytest.approx(1500000 / 5000000 * 100, rel=1e-12)
    assert pace["gamma"][6].busy_shares == pytest.approx((90.0, 0.0, 0.0), rel=1e-12)


# --- the second line on the page and in the data block (Task 3) ------------------------------
# Every assertion here compares a whole figure text or a whole data value: `no tokens` is part of
# another reason of the page, and `of busy time` and `of tokens` end both a value and a reason.

AC_LINE = "tests 33%, CI 17%, model 33% of busy time; Fable 25% of tokens"
NO_BREAKDOWN = f"{BUSY_BREAKDOWN}; {TOKEN_BREAKDOWN}"
# The dated page's alpha pair (test_pace's DATED) carrying the Shares AC's values.
AC_SLOTS = {("alpha", "Issue-1"): hp.slot(time=(600, 3600), events=(closed("2026-01-13"),), **FIRST),
            ("alpha", "Issue-2"): hp.slot(time=(1200, 7200), events=(closed("2026-01-16"),), **SECOND)}
# A site whose one week holds one issue with both fields and one with the kinds only.
MIXED = ({"mixed": done("Issue-1", "Issue-2")},
         {("mixed", "Issue-1"): hp.slot(events=(closed("2026-01-06"),), **FIRST),
          ("mixed", "Issue-2"): hp.slot(events=(closed("2026-01-07"),), **but(SECOND, by_model=hp.ABSENT))})
MIXED_LINE = "tests 33%, CI 17%, model 33% of busy time; no breakdown of tokens"
SPLIT_KEYS = ("tests_pct", "ci_pct", "model_pct", "fable_pct", "split_no_data")
SPLIT_RE = re.compile(r'<p class="split"><span data-figure="pace-split(?:-all)?" data-source="[^"<>]*">[^<]*</span>'
                      r'<span class="source">[^<]*</span></p>')


def ac_page(folder, sites=None, slots=None):
    """The dated page with the alpha pair carrying the Shares AC's values, and `sites` and `slots` added."""
    return dated_page(folder, sites, {**AC_SLOTS, **(slots or {})})


def split_li(t, fig):
    """The week row (`li`) a second line's figure is in: the figure is in its `p.split`, in the row."""
    p = t.elements[fig]["parent"]
    assert (t.elements[p]["tag"], t.elements[p]["classes"]) == ("p", ["split"])
    return t.elements[p]["parent"]


@pytest.mark.verifies("gantry:FR-31")
def test_split_line_on_page(tmp_path):
    t = tree(ac_page(tmp_path))
    alpha = panel_of(t, "alpha")
    splits = texts(t, "pace-split", alpha)
    assert len(splits) == 1  # alpha's one week that is not `none`
    assert splits == [AC_LINE]
    (fig,) = page_figures(t, "pace-split", alpha)
    row = page_figures(t, "pace", alpha)[6]
    assert split_li(t, fig) == t.elements[row]["parent"] and fig > row


@pytest.mark.verifies("gantry:FR-31", "gantry:SR-6")
def test_split_over_100_page_is_written(tmp_path):
    over = {("alpha", "Issue-1"): hp.slot(time=(600, 3600), events=(closed("2026-01-13"),), busy=5e-324, tokens=1000,
                                          kinds=kinds_of((1e18, 0), (0, 0), (0, 0)), by_model={FABLE: 2000}),
            ("alpha", "Issue-2"): hp.slot(time=(1200, 7200), events=(closed("2026-01-16"),),
                                          **but(SECOND, busy=0, kinds=kinds_of((0, 0), (0, 0), (0, 0)),
                                                by_model={FABLE: 6000000}))}
    # Kinds over a denormal busy time (a share past every float), and Fable tokens twice the total.
    text = dated_page(tmp_path, slots=over)
    t = tree(text)
    assert texts(t, "pace-split", panel_of(t, "alpha")) == [NO_BREAKDOWN]
    (week,) = [w for p in page_data(text)["panels"] if p["site"] == "alpha" for w in p["pace"]["weeks"] if w["count"]]
    assert {key: week[key] for key in SPLIT_KEYS} == {
        "tests_pct": None, "ci_pct": None, "model_pct": None, "fable_pct": None,
        "split_no_data": [BUSY_BREAKDOWN, TOKEN_BREAKDOWN]}
    json.dumps(page_data(text), allow_nan=False)


FORMS = {  # {case: (alpha's pair as hp.slot's arguments, alpha's second line)}
    "without kinds": ((FIRST, but(SECOND, kinds=hp.ABSENT)), f"{BUSY_BREAKDOWN}; Fable 25% of tokens"),
    "without models": ((FIRST, but(SECOND, by_model=hp.ABSENT)), MIXED_LINE),
    "zero sums": ((but(FIRST, busy=0, kinds=kinds_of((0, 0), (0, 0), (0, 0)), tokens=0, by_model={}),
                   but(SECOND, busy=0, kinds=kinds_of((0, 0), (0, 0), (0, 0)), tokens=0, by_model={FABLE: 0})),
                  f"{NO_BUSY}; {NO_TOKENS}"),
}


@pytest.mark.verifies("gantry:FR-31", "gantry:SR-6")
@pytest.mark.parametrize("case", FORMS)
def test_split_reason_forms_on_page(tmp_path, case):
    (first, second), line = FORMS[case]
    slots = {("alpha", "Issue-1"): hp.slot(time=(600, 3600), events=(closed("2026-01-13"),), **first),
             ("alpha", "Issue-2"): hp.slot(time=(1200, 7200), events=(closed("2026-01-16"),), **second)}
    t = tree(dated_page(tmp_path, slots=slots))
    alpha = panel_of(t, "alpha")
    assert texts(t, "pace-split", alpha) == [line]
    # A `none` row's `li` holds no second line.
    for fig in page_figures(t, "pace", alpha):
        if text_of(t, fig).endswith(": none"):
            row = t.elements[fig]["parent"]
            assert page_figures(t, "pace-split", row) == []


@pytest.mark.verifies("gantry:FR-31")
def test_split_none_under_a_reason(tmp_path):
    t = tree(stale_page(tmp_path))
    assert page_figures(t, "pace-split") == [] and page_figures(t, "pace-split-all") == []


@pytest.mark.verifies("gantry:FR-31")
def test_split_across_on_page(tmp_path):
    t = tree(ac_page(tmp_path / "ac"))
    section = by_id(t, "pace-all")
    # Beta's weeks have neither field; alpha's pair is the AC's.
    assert texts(t, "pace-split-all", section) == [NO_BREAKDOWN, AC_LINE, NO_BREAKDOWN]
    assert texts(t, "pace-split-all") == texts(t, "pace-split-all", section)
    # Task 2's across case: three issues of two sites pooled, each once (12.5% of CI reads 13%), and
    # gamma, whose event history was not read, in none of it: its block reads its reason, with no line.
    t = tree(page(tmp_path / "across", ACROSS_SITES, ACROSS_SLOTS))
    assert texts(t, "pace-split-all", by_id(t, "pace-all")) == [
        "tests 33%, CI 13%, model 33% of busy time; Fable 30% of tokens"]
    assert texts(t, "pace-split", panel_of(t, "gamma")) == []
    assert texts(t, "pace-split", panel_of(t, "beta")) == [
        "tests 33%, CI 8%, model 33% of busy time; Fable 50% of tokens"]


def drawn_rows(t, within):
    """The week rows of a drawn block under `within` that are not `none`: none when it reads a reason."""
    if not find(t, "ul", ("pace",), within):
        return 0
    return sum(not text.endswith(": none") for kind in ("pace", "pace-all") for text in texts(t, kind, within))


def split_pages(tmp_path):
    return {"complete": page_of(tmp_path, "complete")[0], "stale": stale_page(tmp_path / "stale"),
            "all_no_events": all_no_events_page(tmp_path / "fallback"),
            "dated": ac_page(tmp_path / "dated", {**MIXED[0], **no_events("gamma")[0]},
                             {**MIXED[1], **no_events("gamma")[1]})}


@pytest.mark.verifies("gantry:FR-31")
def test_split_figures_kind_and_source(tmp_path):
    assert {"pace-split", "pace-split-all"} <= set(view.FIGURE_KINDS) and view.SPLIT_KIND == {
        "pace": "pace-split", "pace-all": "pace-split-all"}
    for name, text in split_pages(tmp_path).items():
        t = tree(text)
        for kind in ("pace-split", "pace-split-all"):
            for fig in page_figures(t, kind):
                attrs = t.elements[fig]["attrs"]
                assert attrs["data-source"] == ACTUALS_SOURCE and "data-unestimated" not in attrs, name
                assert t.elements[fig + 1]["classes"] == ["source"] and text_of(t, fig + 1) == ACTUALS_SOURCE, name
        # One second line per week row that is not `none`, in every drawn block, and none under a reason.
        blocks = [site_block(t, name_) for name_, li in panels(t) if find(t, "div", ("pace",), li)]
        for block in blocks:
            assert len(page_figures(t, "pace-split", block)) == drawn_rows(t, block), name
        section = by_id(t, "pace-all")
        assert len(page_figures(t, "pace-split-all", section)) == drawn_rows(t, section), name
        if name == "dated":
            assert len(page_figures(t, "pace-split")) > 0 and len(page_figures(t, "pace-split-all")) > 0


@pytest.mark.verifies("gantry:FR-31")
def test_split_data_block(tmp_path):
    text = ac_page(tmp_path / "ac")
    data = page_data(text)
    keys = {"monday", "partial", "count", "agent_h", "operator_h", "tokens", "no_data", *SPLIT_KEYS}
    weeks = {p["site"]: p["pace"]["weeks"] for p in data["panels"]}
    assert all(set(w) == keys for site in weeks.values() for w in site) and all(
        set(w) == keys for w in data["pace_all"]["weeks"])
    ac = weeks["alpha"][6]
    assert [ac[key] for key in SPLIT_KEYS] == [pytest.approx(100 / 3), pytest.approx(50 / 3), pytest.approx(100 / 3),
                                               25.0, None]
    assert [weeks["beta"][4][key] for key in SPLIT_KEYS] == [None, None, None, None, [BUSY_BREAKDOWN, TOKEN_BREAKDOWN]]
    assert data["pace_all"]["weeks"][6]["fable_pct"] == 25.0
    assert [weeks["alpha"][0][key] for key in SPLIT_KEYS] == [None] * 5  # a `none` week
    # A Fable share that is not a whole number stays unrounded: 1,000,000 of 3,000,000 tokens.
    thirds = {("alpha", "Issue-1"): hp.slot(time=(600, 3600), events=(closed("2026-01-13"),), **FIRST),
              ("alpha", "Issue-2"): hp.slot(time=(1200, 7200), events=(closed("2026-01-16"),),
                                            **but(SECOND, tokens=2000000, by_model={OPUS: 2000000}))}
    data = page_data(dated_page(tmp_path / "thirds", slots=thirds))
    alpha = [p["pace"]["weeks"][6] for p in data["panels"] if p["site"] == "alpha"]
    assert [w["fable_pct"] for w in (*alpha, data["pace_all"]["weeks"][6])] == [pytest.approx(100 / 3)] * 2
    # Under a block's reason, every week holds all five None.
    data = page_data(stale_page(tmp_path / "stale"))
    stale = [w for p in data["panels"] for w in p["pace"]["weeks"]] + data["pace_all"]["weeks"]
    assert len(stale) == 16 and {tuple(w[key] for key in SPLIT_KEYS) for w in stale} == {(None,) * 5}


def rebuilt_split(week):
    """A week entry's second line, rebuilt from its data as the page rounds it; None when it has none."""
    if week["no_data"] is not None or not week["count"]:
        assert [week[key] for key in SPLIT_KEYS] == [None] * 5
        return None
    reasons = week["split_no_data"] or []
    time = reasons[0] if week["tests_pct"] is None else (
        f"tests {half_up(week['tests_pct'])}%, CI {half_up(week['ci_pct'])}%, model {half_up(week['model_pct'])}% "
        "of busy time")
    tokens = reasons[-1] if week["fable_pct"] is None else f"Fable {half_up(week['fable_pct'])}% of tokens"
    assert reasons == [r for r, value in ((time, week["tests_pct"]), (tokens, week["fable_pct"])) if value is None]
    return f"{time}; {tokens}"


def assert_split_matches_figures(text):
    """Each week entry's second line, rebuilt from the data block, is the page's; returns how many rows
    were rebuilt with both parts in the value form."""
    t, data = tree(text), page_data(text)
    blocks = [(entry["pace"]["weeks"], "pace-split", panel_of(t, entry["site"])) for entry in data["panels"]
              if entry["pace"] is not None]
    if data["pace_all"] is not None:
        blocks.append((data["pace_all"]["weeks"], "pace-split-all", by_id(t, "pace-all")))
    made = 0
    for weeks, kind, within in blocks:
        lines = [line for line in map(rebuilt_split, weeks) if line is not None]
        assert texts(t, kind, within) == lines
        made += sum(w["tests_pct"] is not None and w["fable_pct"] is not None for w in weeks)
    return made


@pytest.mark.verifies("gantry:FR-31")
def test_split_data_matches_figures(tmp_path):
    for name in FIXTURES:
        if name != "strays":  # its delta is built here: the not_rendered patch is the test's own
            assert_split_matches_figures(page_of(tmp_path, name)[0])
    assert assert_split_matches_figures(ac_page(tmp_path / "dated", *MIXED)) > 0
    assert_split_matches_figures(stale_page(tmp_path / "stale"))


def without_split(text):
    """A strategic page's text without its second lines (#235): its HTML with each `p.split` taken out,
    then its data block without the five keys. (the text, how many lines were taken out)."""
    html = text.split('<script type="application/json" id="gantry-data">')[0]
    html, count = SPLIT_RE.subn("", html)
    assert "pace-split" not in html and 'class="split"' not in html
    data = page_data(text)
    for weeks in [p["pace"]["weeks"] for p in data["panels"] if p["pace"]] + (
            [data["pace_all"]["weeks"]] if data["pace_all"] else []):
        for week in weeks:
            for key in SPLIT_KEYS:
                week.pop(key)
    return html + json.dumps(data), count


def rendered_without_split(monkeypatch):
    """Spy on render_strategic: each call's page, and the same model's page with no second line."""
    real, pages = view.render_strategic, []

    def spy(result, model, **kwargs):
        text = real(result, model, **kwargs)
        with monkeypatch.context() as patch:
            patch.setattr(view, "split_text", lambda row: None)
            pages.append((text, real(result, model, **kwargs)))
        return text

    monkeypatch.setattr(view, "render_strategic", spy)
    return pages


@pytest.mark.verifies("gantry:FR-31")
def test_split_is_the_only_page_change(tmp_path, monkeypatch):
    pages = rendered_without_split(monkeypatch)
    ac_page(tmp_path / "ac", *MIXED)
    dated_page(tmp_path / "plain")
    demo_pages(tmp_path / "demo", monkeypatch)
    demo_pages(tmp_path / "bare-demo", monkeypatch, actuals=False)
    assert len(pages) == 4
    counts = []
    for text, suppressed in pages:
        stripped, count = without_split(text)
        assert without_split(suppressed) == (stripped, 0)
        counts.append(count)
    # Every page but the demo's without actuals, whose blocks read its reason, draws second lines.
    assert counts[:3] == [count for count in counts[:3] if count > 0] and counts[3] == 0


@pytest.mark.verifies("gantry:QA-5")
def test_split_hostile(tmp_path):
    h = HOSTILE
    by_model = {**{value: 10 for value in h}, f"claude-fable-{h[0]}": 30}
    kinds = kinds_of((1800, 0), (0, 0), (1200, 0), **{value: (1, 1) for value in h})
    slots = {("alpha", "Issue-1"): hp.slot(time=(600, 3600), events=(closed("2026-01-13"),), busy=3600.0,
                                           kinds=kinds, by_model=by_model, tokens=140),
             # Its week's other issue adds nothing to either sum.
             ("alpha", "Issue-2"): hp.slot(time=(1200, 7200), events=(closed("2026-01-16"),), busy=0,
                                           kinds=kinds_of((0, 0), (0, 0), (0, 0)), by_model={}, tokens=0)}
    text = dated_page(tmp_path, slots=slots)
    document = json.loads((tmp_path / "portfolio.json").read_bytes())
    (slot,) = [item["actuals"] for item in document["projects"][0]["issues"] if item["issue"] == "Issue-1"]
    assert set(h) <= set(slot["tokens"]["by_model"]) and set(h) <= set(slot["time"]["kinds"])
    data = assert_page_safe(text, [])
    t = tree(text)
    assert texts(t, "pace-split", panel_of(t, "alpha")) == [
        "tests 50%, CI 0%, model 33% of busy time; Fable 21% of tokens"]
    planted = [value for value in h if value != "__proto__"] + ["gantrypwn", "claude-fable"]
    found = json.dumps(data)
    assert [value for value in planted if value in text or json.dumps(value)[1:-1] in found] == []


# --- the requirements, the demo and its doc (Task 4) ------------------------------------------


def flat(text):
    return " ".join(text.split())


@pytest.mark.verifies("gantry:FR-23")
def test_fr31_and_ei5_name_the_split():
    from test_own_requirements import own_set

    reqs = own_set().requirements
    fr31 = flat(reqs["gantry:FR-31"].text)
    assert ("the shares of the agent's busy time spent on tests, CI and the model, and the Fable share of the "
            "tokens") in fr31
    assert str(reqs["gantry:FR-31"].refines) == "gantry:SR-4"
    assert flat(reqs["gantry:EI-5"].text).startswith(
        "devagent's per-issue actuals: agent time, operator time and tokens, and how busy time and tokens divide.")


@pytest.mark.verifies("gantry:FR-31")
def test_demo_split(tmp_path, monkeypatch):
    _, t, _ = demo_pages(tmp_path, monkeypatch)
    harbor = [li for name, li in panels(t) if name == "harbor"]
    assert len(harbor) == 2
    # The samples carry no breakdown: one second line per week that is not `none`, each the two reasons.
    assert [texts(t, "pace-split", li) for li in harbor] == [[NO_BREAKDOWN], [NO_BREAKDOWN]]
    assert texts(t, "pace-split") == [NO_BREAKDOWN] * 2
    assert texts(t, "pace-split-all", by_id(t, "pace-all")) == [NO_BREAKDOWN]
    _, bare, _ = demo_pages(tmp_path / "bare", monkeypatch, actuals=False)
    assert page_figures(bare, "pace-split") == [] and page_figures(bare, "pace-split-all") == []


@pytest.mark.verifies("gantry:FR-31", "gantry:QA-4")
def test_demo_doc_states_no_breakdown():
    text = flat(markdown_text(DOCS / "demo.md"))
    (para,) = [item for item in text.split("- **") if item.startswith("Fictional actuals.**")]
    assert f"`{NO_BREAKDOWN}`" in para and "keys it does not know" in para
    # The release it names is the floor pin's: a move of the pin reddens this.
    assert re.findall(r"devagent ([0-9]+\.[0-9]+\.[0-9]+)", para) == [hd.read_pin()[1]]


# --- the contract: devagent's own writer at the second pin (Task 5) ----------------------------


def contract_document(tmp_path, checkout, version, slot):
    """The portfolio JSON devagent's aggregator at `checkout` writes over one project's one issue whose
    row in an actuals file at `version` is `slot`: (the parsed document, what Gantry's reader keeps)."""
    cwd = tmp_path / "tree"
    (cwd / "alpha").mkdir(parents=True)
    (cwd / "alpha" / "WBS.md").write_bytes(b"- [x] One {issue: Issue-1}\n")
    home = cwd / "da"
    (home / "home").mkdir(parents=True)
    (home / "config.toml").write_bytes(b'[project.alpha]\ndevdoc_dir = "alpha"\n')
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (home / "actuals.json").write_bytes(sp.dumps({
        "actuals_version": version, "generated_at": stamp, "inputs": {"project": None},
        "issues": [{"project": "alpha", "issue": "Issue-1", "actuals": slot}], "projects": [], "unassigned": []}))
    document = sp.run_aggregator(checkout, cwd, home)
    return json.loads(document.read_bytes()), read_portfolio(directory_roots([cwd]), document)


def devagent_slot(*, split):
    """One issue's actuals row in devagent's whole shape: with busy time by kind and tokens by model
    (actuals 1.1) when `split`, else as an actuals 1.0 file has it."""
    slot = hp.slot(busy=3600.0, tokens=1000000.0, **({"kinds": KINDS, "by_model": MODELS} if split else {}))
    slot["tokens"]["raw"] = [
        {"cache_read": 0, "cache_write_1h": 0, "cache_write_5m": 0, "input": 3120, "model": model, "output": 41200}
        for model in MODELS]
    return slot


@pytest.mark.verifies("gantry:EI-5")
def test_contract_aggregator_carries_the_split(tmp_path):
    checkout = hd.require_devagent(pin="latest")
    doc, got = contract_document(tmp_path / "1.1", checkout, "1.1", devagent_slot(split=True))
    major, minor = (int(part) for part in doc["schema_version"].split("."))
    assert (major, minor >= 5) == (1, True) and doc["parse_report"] == [] and got.actuals.report == ()
    assert split_of(got.actuals.issues["alpha", "Issue-1"]) == READ
    # An actuals 1.0 row has neither field, and devagent copies none: absent is not measured.
    doc, got = contract_document(tmp_path / "1.0", checkout, "1.0", devagent_slot(split=False))
    (slot,) = [item["actuals"] for item in doc["projects"][0]["issues"]]
    assert "kinds" not in slot["time"] and "by_model" not in slot["tokens"]
    assert split_of(got.actuals.issues["alpha", "Issue-1"]) == (3600.0, None, None, None, None)
