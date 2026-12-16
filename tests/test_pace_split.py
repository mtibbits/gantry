"""The second line of each weekly row (#235, FR-31): the tests, CI and model shares of the agent's
busy time and the Fable share of the tokens, per finished issue, week by week.

In order: the reader (gantry/portfolio_json.py keeps busy time, three kinds of it and the Fable
tokens of each slot), the Fable match, the week row's pooled shares and reasons (gantry/actuals.py),
then the second line on the strategic page and in its data block.
"""

import json
import re
from datetime import date
from pathlib import Path

import pytest

import helpers_portfolio as hp
from gantry import actuals
from gantry import portfolio_json as pj
from gantry.build import write_all
from gantry.portfolio_json import PortfolioLoadError, map_document
from test_actuals import built, done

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
