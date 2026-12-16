"""The second line of each weekly row (#235, FR-31): the tests, CI and model shares of the agent's
busy time and the Fable share of the tokens, per finished issue, week by week.

In order: the reader (gantry/portfolio_json.py keeps busy time, three kinds of it and the Fable
tokens of each slot), and the Fable match.
"""

import re
from pathlib import Path

import pytest

import helpers_portfolio as hp
from gantry import portfolio_json as pj
from gantry.build import write_all
from gantry.portfolio_json import PortfolioLoadError, map_document
from test_actuals import built, done

DOCS = Path(__file__).resolve().parent.parent / "docs"

FABLE, OPUS = "claude-fable-5-2", "claude-opus-5-5"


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
    return hp.with_actuals(hp.document(hp.project("alpha", hp.node("A", issue="Issue-1"))), {("alpha", "Issue-1"): slot})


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
