"""The reader's per-issue facts (#202): each `projects[].issues[]` entry's `stuck`,
`checklist`, `next_step` and `next_step_number`, kept as PortfolioInput.issue_facts.

docs/worksite-page.md "Reading devagent's portfolio JSON" states the rules.
"""

import copy

import pytest

import helpers_portfolio as hp
import sample_portfolio as sp
from gantry.portfolio_json import (
    CHECKLIST_VALUES,
    FACT_KEYS,
    IssueFacts,
    IssueStuck,
    PortfolioLoadError,
    map_document,
)

HARBOUR_CRANE = IssueStuck("2 draft", "The harbour crane is waiting for a spare part.", "2026-01-12 09:30")
STUCK = {"step": "2 draft", "reason": "A reason.", "since": "2026-01-12 09:30"}


def two_issues(*entries, report=()) -> dict:
    """A one-project document (alpha) whose leaves name Issue-1 (line 1) and Issue-2 (line 2), with
    `entries` as its `issues` list (default: both, with the four keys and no marker)."""
    doc = hp.document(hp.project("alpha", hp.node("One", issue="Issue-1"), hp.node("Two", issue="Issue-2")),
                      report=report)
    if not entries:
        entries = (hp.facts({"issue": "Issue-1", "nodes": ["alpha-1"]}),
                   hp.facts({"issue": "Issue-2", "nodes": ["alpha-2"]}))
    doc["projects"][0]["issues"] = [copy.deepcopy(e) for e in entries]
    return doc


def refusal(project, line, issue="x y"):
    return (project, line, "issue_not_id", hp.not_id_message(issue))


def test_facts_helper_matches_the_written_entries():
    # hp.facts writes the keys devagent's aggregator writes on every entry, in its order.
    doc = sp.written_doc()
    written = [e for p in doc["projects"] for e in p.get("issues", ())]
    assert written
    for entry in written:
        made = hp.facts({"issue": entry["issue"], "nodes": entry["nodes"]}, entry["stuck"], entry["checklist"],
                        entry["next_step"], entry["next_step_number"])
        assert list(made) == [k for k in entry if k != "actuals"]
        assert made == {k: v for k, v in entry.items() if k != "actuals"}


def test_written_document_carries_every_entry():
    doc = sp.written_doc()
    page = hp.named_project(doc, "page")
    node = next(n for n in page["nodes"] if n["issue"] is not None)
    holders = [n for n in page["nodes"] if n["issue"] == node["issue"]]
    doc["parse_report"].append(hp.refusal_entry("page", node["source_line"], node["issue"]))
    got = map_document(doc)
    entries = [(p["project"], e["issue"]) for p in doc["projects"] if p["status"] == "read" for e in p["issues"]]
    refused = [key for key in entries if key == ("page", node["issue"])]
    assert len(holders) >= 1 and len(refused) == 1
    assert len(got.issue_facts) == len(entries) - len(refused) > 0
    assert list(got.issue_facts) == [key for key in entries if key not in refused]  # document order
    assert got.issue_facts_skipped == ()


def test_sample_document_stuck_facts():
    # The committed samples.json, never samples/devagent/out (pothole Issue-211).
    got = map_document(sp.sample_doc())
    assert got.issue_facts[("harbor", "Issue-13")].stuck == HARBOUR_CRANE
    assert got.issue_facts[("quarry", "Issue-9")].stuck == IssueStuck(
        "4 scope", "The calibration weights are on loan to another site.", "2026-01-14T08:00:00+00:00")
    # No node names quarry's Issue-20, so the document holds no entry for it.
    assert ("quarry", "Issue-20") not in got.issue_facts
    assert sum(f.stuck is not None for f in got.issue_facts.values()) == 4


def test_facts_are_kept_as_written():
    doc = two_issues(hp.facts({"issue": "Issue-1"}, STUCK, "open", "draft", 2),
                     hp.facts({"issue": "Issue-2"}, None, "complete", None, None))
    got = map_document(doc)
    assert dict(got.issue_facts) == {
        ("alpha", "Issue-1"): IssueFacts(IssueStuck("2 draft", "A reason.", "2026-01-12 09:30"), "open", "draft", 2),
        ("alpha", "Issue-2"): IssueFacts(None, "complete", None, None)}
    assert CHECKLIST_VALUES == ("absent", "open", "complete")


def test_entry_without_fact_keys_is_not_carried():
    doc = hp.with_actuals(hp.document(hp.project("alpha", hp.node("One", issue="Issue-1"))),
                          {("alpha", "Issue-1"): hp.slot()})
    got = map_document(doc)
    assert dict(got.issue_facts) == {} and got.issue_facts_skipped == ()
    assert list(got.actuals.issues) == [("alpha", "Issue-1")]


@pytest.mark.parametrize("key", FACT_KEYS)
def test_partial_entry_is_not_carried(key):
    entry = hp.facts({"issue": "Issue-1"})
    del entry[key]
    got = map_document(two_issues(entry, hp.facts({"issue": "Issue-2"})))
    assert list(got.issue_facts) == [("alpha", "Issue-2")]
    assert got.issue_facts_skipped == (("alpha", "Issue-1", f"$.projects[0].issues[0].{key}", f"missing {key}"),)


SHAPES = [
    ({"stuck": "x"}, "stuck", "not an object or null"),
    ({"stuck": []}, "stuck", "not an object or null"),
    ({"stuck": {**STUCK, "step": 2}}, "stuck.step", "not a string or null"),
    ({"stuck": {**STUCK, "reason": ["a"]}}, "stuck.reason", "not a string or null"),
    ({"stuck": {**STUCK, "since": True}}, "stuck.since", "not a string or null"),
    ({"stuck": {"step": "2 draft", "reason": "r"}}, "stuck.since", "not a string or null"),
    ({"checklist": "done"}, "checklist", "not one of absent, open, complete"),
    ({"checklist": None}, "checklist", "not one of absent, open, complete"),
    ({"next_step": 3}, "next_step", "not a string or null"),
    ({"next_step_number": "3"}, "next_step_number", "not an integer from 0 to 999999999 or null"),
    ({"next_step_number": True}, "next_step_number", "not an integer from 0 to 999999999 or null"),
    ({"next_step_number": -1}, "next_step_number", "not an integer from 0 to 999999999 or null"),
    ({"next_step_number": 2.0}, "next_step_number", "not an integer from 0 to 999999999 or null"),
]


@pytest.mark.parametrize(("change", "where", "problem"), SHAPES)
def test_fact_shapes_are_not_carried(change, where, problem):
    entry = hp.facts({"issue": "Issue-1"})
    entry.update(copy.deepcopy(change))
    got = map_document(two_issues(entry, hp.facts({"issue": "Issue-2"})))
    assert list(got.issue_facts) == [("alpha", "Issue-2")]
    assert got.issue_facts_skipped == (("alpha", "Issue-1", f"$.projects[0].issues[0].{where}", problem),)


@pytest.mark.parametrize("issue", ["", None, 7])
def test_entry_issue_not_a_string_is_not_carried(issue):
    got = map_document(two_issues(hp.facts({"issue": issue}), hp.facts({"issue": "Issue-2"})))
    assert list(got.issue_facts) == [("alpha", "Issue-2")]
    assert got.issue_facts_skipped == (("alpha", None, "$.projects[0].issues[0].issue", "not a non-empty string"),)


def test_issue_used_twice_keeps_the_first():
    got = map_document(two_issues(hp.facts({"issue": "Issue-1"}, STUCK),
                                  hp.facts({"issue": "Issue-1"}, None, "open", "draft", 2)))
    assert dict(got.issue_facts) == {("alpha", "Issue-1"): IssueFacts(IssueStuck(**STUCK), "absent", None, None)}
    assert got.issue_facts_skipped == (
        ("alpha", "Issue-1", "$.projects[0].issues[1].issue", "used twice in this project"),)


def test_out_of_bound_step_number_is_not_carried():
    got = map_document(two_issues(hp.facts({"issue": "Issue-1"}, None, "open", "draft", 1234567890),
                                  hp.facts({"issue": "Issue-2"}, None, "open", "draft", 999_999_999)))
    assert dict(got.issue_facts) == {("alpha", "Issue-2"): IssueFacts(None, "open", "draft", 999_999_999)}
    assert got.issue_facts_skipped == (("alpha", "Issue-1", "$.projects[0].issues[0].next_step_number",
                                        "not an integer from 0 to 999999999 or null"),)


def test_newer_minor_unknown_checklist_value_is_not_carried():
    doc = two_issues(hp.facts({"issue": "Issue-1"}, None, "unreadable"), hp.facts({"issue": "Issue-2"}))
    doc["schema_version"] = "1.9"
    got = map_document(doc)
    assert got.schema_version == "1.9"
    assert list(got.issue_facts) == [("alpha", "Issue-2")]
    assert [s[2:] for s in got.issue_facts_skipped] == [
        ("$.projects[0].issues[0].checklist", "not one of absent, open, complete")]


@pytest.mark.parametrize(("issues", "where", "problem"), [
    ("garbage", "$.projects[0].issues", "not a list"),
    ({"issue": "Issue-1"}, "$.projects[0].issues", "not a list"),
    (["Issue-1"], "$.projects[0].issues[0]", "not an object"),
])
def test_issues_not_a_list_is_refused_in_every_document(issues, where, problem):
    # #213 looked at `issues` only in a wired document; its shape is now checked in every one (#202).
    doc = two_issues()
    doc["projects"][0]["issues"] = issues
    assert "actuals" not in doc
    with pytest.raises(PortfolioLoadError) as caught:
        map_document(doc)
    assert caught.value.kind == "schema"
    assert f"{where}: {problem}" in str(caught.value)


def test_facts_read_in_unwired_document():
    doc = two_issues(hp.facts({"issue": "Issue-1"}, STUCK, "open", "draft", 2), hp.facts({"issue": "Issue-2"}))
    assert "actuals" not in doc
    got = map_document(doc)
    assert got.actuals.wired is False and dict(got.actuals.issues) == {}
    assert got.issue_facts[("alpha", "Issue-1")].stuck == IssueStuck(**STUCK)


def test_refused_issue_is_not_carried():
    got = map_document(two_issues(report=(refusal("alpha", 1, "Issue-1"),)))
    assert list(got.issue_facts) == [("alpha", "Issue-2")]
    assert got.issue_facts_skipped == ()
    # On a line that holds no node, or of another project, it drops nothing.
    for entry in (refusal("alpha", 9), refusal("beta", 1)):
        got = map_document(two_issues(report=(entry,)))
        assert list(got.issue_facts) == [("alpha", "Issue-1"), ("alpha", "Issue-2")], entry


def test_refused_issue_on_a_second_holder_is_not_carried():
    # Any node that holds the issue: the refusal on the second holder's line drops it too.
    doc = hp.document(hp.project("alpha", hp.node("One", issue="Issue-1"), hp.node("Again", issue="Issue-1")),
                      report=(refusal("alpha", 2, "Issue-1"),))
    doc["projects"][0]["issues"] = [hp.facts({"issue": "Issue-1"}, STUCK)]
    assert dict(map_document(doc).issue_facts) == {}


def test_project_not_read_has_no_facts():
    doc = two_issues()
    doc["projects"].append({"project": "beta", "status": "no_wbs", "status_reason": "no WBS.md", "nodes": [],
                            "issues": [hp.facts({"issue": "Issue-1"}, STUCK)]})
    got = map_document(doc)
    assert ("beta", "Issue-1") not in got.issue_facts and len(got.issue_facts) == 2


def test_issue_facts_is_read_only():
    got = map_document(two_issues())
    with pytest.raises(TypeError):
        got.issue_facts[("alpha", "Issue-9")] = IssueFacts(None, "absent", None, None)


def test_newer_minor_extra_fields_are_ignored():
    plain = two_issues(hp.facts({"issue": "Issue-1"}, STUCK))
    extra = two_issues({**hp.facts({"issue": "Issue-1"}, {**STUCK, "kind": "question"}), "parked": True,
                        "estimates": {"est": "1d"}})
    assert map_document(extra) == map_document(plain)


def test_document_is_not_changed():
    doc = two_issues(hp.facts({"issue": "Issue-1"}, STUCK, "open", "draft", 2), hp.facts({"issue": ""}))
    before = copy.deepcopy(doc)
    map_document(doc)
    assert doc == before


@pytest.mark.parametrize(("version", "stuck", "kind"), [
    ("1.3", {"kind": "question"}, None),
    ("1.4", {"kind": "question"}, "question"),
    ("1.4", {"kind": "stuck"}, "stuck"),
    ("1.5", {"kind": "watchdog"}, "watchdog"),
    ("1.5", {"kind": None}, None),
    ("1.5", {"kind": 7}, None),
    ("1.5", {}, None),
])
def test_stuck_kind_from_minor_4(version, stuck, kind):
    """`kind` is read from the minor that added it; a value that is not text leaves it unknown, so the build
    opens the file, and never costs the entry."""
    doc = two_issues(hp.facts({"issue": "Issue-1"}, {**STUCK, **stuck}))
    got = map_document(hp.with_version(doc, version))
    assert got.issue_facts[("alpha", "Issue-1")].stuck == IssueStuck(**STUCK, kind=kind)
    assert got.issue_facts_skipped == ()
