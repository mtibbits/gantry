"""Each requirement's verification state (#72).

build_verification joins the reader's testcases (#71) to the catalog (#19):
one mechanical answer per requirement outside the BR namespace, each site's
lists and report, and the installation's unread results files. Nothing is
shown on a page yet (#73, #74). docs/verification.md is the contract.
"""

import pytest

from gantry import verification as v
from gantry.config import load_config
from gantry.sites import load_sites
from test_trace import catalog as load_test_catalog
from test_trace import tree

# --- shared fixtures ---------------------------------------------------------------

SITE_A = """\
- UC-1: u1 {needs: [SR-1, FR-1, QA-1]}
- UC-2: u2
- SR-1: s1
- SR-2: s2
- FR-1: f1 {refines: SR-1}
- FR-2: f2 {refines: SR-1}
- QA-1: q1
"""

SITE_B = """\
- UC-1: u1 {needs: [FR-1]}
- FR-1: f1 {refines: a:SR-2}
- FR-5: f5 {refines: FR-6}
- FR-6: f6 {refines: FR-5}
"""

RUN_TIME = "2026-12-09T10:00:00+00:00"


def sites_and_catalog(config_path):
    config = load_config(config_path)
    return load_test_catalog(config_path), load_sites(config)[0]


def fixture_catalog(tmp_path):
    """(catalog, sites): sites a, b, c (no requirements key) and d (its
    requirements file deleted), and the portfolio's BR-1."""
    path = tree(tmp_path, {"a": SITE_A, "b": SITE_B, "c": None, "d": "- FR-1: f\n"}, portfolio="- BR-1: one\n")
    (tmp_path / "d.md").unlink()
    return sites_and_catalog(path)


def label(site, n=1):
    return f"site.{site}.verification[{n}]"


def case(file, name, outcome, *ids, classname="c"):
    """A CaseResult in `file` (a label) naming `ids` (ID text)."""
    from gantry.requirements import parse_id

    return v.CaseResult(file, classname, name, outcome, tuple(parse_id(i) for i in ids))


def site_results(site, *cases, files=1, unread=0, report=()):
    """A SiteResults: `files` read files labelled [1]..[files], then `unread`
    unread ones, each with its results_unreadable entry after `report`."""
    runs = [v.RunFacts(label(site, n), True, RUN_TIME, "timestamp", None) for n in range(1, files + 1)]
    entries = list(report)
    for n in range(files + 1, files + unread + 1):
        runs.append(v.RunFacts(label(site, n), False, None, None, None))
        entries.append(v.ResultsEntry(site, label(site, n), "results_unreadable", "unreadable"))
    return v.SiteResults(site, tuple(cases), tuple(runs), tuple(entries))


def verify(tmp_path, *results):
    cat, sites = fixture_catalog(tmp_path)
    return v.build_verification(cat, {r.site: r for r in results}, sites)


NON_BR = ["a:UC-1", "a:UC-2", "a:SR-1", "a:SR-2", "a:FR-1", "a:FR-2", "a:QA-1",
          "b:UC-1", "b:FR-1", "b:FR-5", "b:FR-6"]


# --- Task 1: the result's shape and the default state ---------------------------------


def test_result_shape_is_pinned():
    """#73 and #74 bind to these shapes: a change here is a change to that contract."""
    assert v.Contribution._fields == ("via", "counts", "text")
    assert v.ReqState._fields == ("state", "notes", "tests", "contributions")
    assert v.FileFacts._fields == ("site", "run")
    assert v.SiteVerification._fields == ("site", "evidence", "requirements", "failing", "no_workflow_test",
                                          "unlinked_errors", "report")
    assert v.Verification._fields == ("requirements", "sites", "files", "unread")
    assert v.STATES == ("failing", "verified", "results_not_read", "unverified")
    assert v.STATE_WORDS == {"failing": "failing", "verified": "verified", "results_not_read": "results not read",
                             "unverified": "unverified"}
    assert v.COUNT_ORDER == ("verified", "failing", "results_not_read", "unverified")
    assert v.NOTE_UNREAD == "some results not read"
    assert v.NOTE_UNLINKED == "{n} tests errored without a link"
    assert v.UNDEFINED_KIND == "undefined_verifies"
    assert v.SITE_REPORT_KINDS == ("results_unreadable", "malformed_verifies", "duplicate_test", "unlinked_error",
                                   "undefined_verifies")
    assert v.REPORT_KINDS == ("results_unreadable", "malformed_verifies", "duplicate_test", "unlinked_error")


def test_every_non_br_requirement_has_a_state(tmp_path):
    cat, sites = fixture_catalog(tmp_path)
    got = v.build_verification(cat, {}, sites)
    expected = [key for key, r in cat.requirements.items() if r.id.namespace != cat.br_namespace]
    assert len(expected) >= 10
    assert expected == NON_BR
    assert list(got.requirements) == expected
    # contributions are Task 4's: with no results, what sits below reads unverified
    assert [(s.state, s.notes, s.tests) for s in got.requirements.values()] == [("unverified", (), ())] * len(NON_BR)


def test_a_business_requirement_takes_no_state(tmp_path):
    cat, sites = fixture_catalog(tmp_path)
    got = v.build_verification(cat, {}, sites)
    assert "life:BR-1" in cat.requirements
    assert "life:BR-1" not in got.requirements


def test_every_site_is_listed(tmp_path):
    cat, sites = fixture_catalog(tmp_path)
    got = v.build_verification(cat, {}, sites)
    assert list(got.sites) == ["a", "b", "c", "d"]
    assert got.sites["a"].requirements == tuple(k for k in NON_BR if k.startswith("a:"))
    assert got.sites["b"].requirements == tuple(k for k in NON_BR if k.startswith("b:"))
    assert got.sites["c"].requirements == ()
    assert got.sites["d"].requirements == ()
    assert got.files == {}
    assert got.unread == ()


def test_arguments_are_not_changed(tmp_path):
    cat, sites = fixture_catalog(tmp_path)
    results = {"a": site_results("a", case(label("a"), "t", "passed", "a:FR-1"), unread=1)}
    before = (repr(cat), repr(results), repr(sites))
    v.build_verification(cat, results, sites)
    assert (repr(cat), repr(results), repr(sites)) == before
