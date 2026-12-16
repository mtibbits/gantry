"""Each requirement's verification state (#72).

build_verification joins the reader's testcases (#71) to the catalog (#19):
one mechanical answer per requirement outside the BR namespace, each site's
lists and report, and the installation's unread results files. The
traceability matrix shows them (#73), and each worksite page shows them (#74,
tests/test_verification_page.py). docs/verification.md is the contract.
"""

from datetime import datetime, timezone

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


def case(file, name, outcome, *ids, classname="c", unread_link=False):
    """A CaseResult in `file` (a label) naming `ids` (ID text); `unread_link` marks a test one
    of whose links the reader did not read whole (#241)."""
    from gantry.requirements import parse_id

    fields = (file, classname, name, outcome, tuple(parse_id(i) for i in ids))
    if "unread_link" in v.CaseResult._fields:
        fields += (unread_link,)
    elif unread_link:
        raise AssertionError("the reader keeps no unread_link mark")
    return v.CaseResult(*fields)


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
                                          "unlinked_errors", "failing_undefined", "report")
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


@pytest.mark.verifies("gantry:SR-9")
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


# --- Task 2: the state rule, the notes and the linked tests ---------------------------

UNREAD = v.NOTE_UNREAD
A1, A2 = label("a"), label("a", 2)

# id: (a's cases, a's extra files, a's unread files, other sites' results, a keyed, expected (state, notes))
STATE_ROWS = {
    "passed": ([("passed",)], 1, 0, (), True, ("verified", ())),
    "failed": ([("failed",)], 1, 0, (), True, ("failing", ())),
    "errored": ([("errored",)], 1, 0, (), True, ("failing", ())),
    "passed-and-failed": ([("passed",), ("failed",)], 1, 0, (), True, ("failing", ())),
    "two-files": ([("passed",), ("failed", A2)], 2, 0, (), True, ("failing", ())),
    "skipped-only": ([("skipped",)], 1, 0, (), True, ("unverified", ())),
    "no-link": ([], 1, 0, (), True, ("unverified", ())),
    "no-link-unread": ([], 1, 1, (), True, ("results_not_read", ())),
    "skipped-unread": ([("skipped",)], 1, 1, (), True, ("results_not_read", ())),
    "failed-unread": ([("failed",)], 1, 1, (), True, ("failing", (UNREAD,))),
    "passed-unread": ([("passed",)], 1, 1, (), True, ("verified", (UNREAD,))),
    "other-site-unread": ([], 1, 0, ("b",), True, ("unverified", ())),
    "no-key": ([], 1, 0, (), False, ("unverified", ())),
}


@pytest.mark.verifies("gantry:SR-9")
@pytest.mark.parametrize("row", STATE_ROWS, ids=list(STATE_ROWS))
def test_states(tmp_path, row):
    cases, files, unread, others, keyed, expected = STATE_ROWS[row]
    a_cases = [case(spec[1] if len(spec) > 1 else A1, f"t{n}", spec[0], "a:FR-1") for n, spec in enumerate(cases)]
    results = [site_results("a", *a_cases, files=files, unread=unread)] if keyed else []
    results += [site_results(name, files=0, unread=1) for name in others]
    got = verify(tmp_path, *results)
    assert (got.requirements["a:FR-1"].state, got.requirements["a:FR-1"].notes) == expected
    assert got.requirements["a:FR-1"].tests == tuple(a_cases)


def test_a_link_in_another_sites_results_counts(tmp_path):
    linked = case(A1, "t", "passed", "b:FR-1")
    got = verify(tmp_path, site_results("a", linked))
    assert got.requirements["b:FR-1"].state == "verified"
    assert got.requirements["b:FR-1"].tests[0] is linked
    assert got.files[linked.file].site == "a"
    assert got.requirements["a:FR-1"].state == "unverified"


def test_tests_are_listed_in_order(tmp_path):
    """Config order of the site holding them, then file order, then test order."""
    a = [case(A1, "t1", "passed", "b:FR-1"), case(A1, "t2", "skipped", "b:FR-1"), case(A2, "t3", "passed", "b:FR-1")]
    b = [case(label("b"), "t4", "passed", "b:FR-1")]
    cat, sites = fixture_catalog(tmp_path)
    results = {"b": site_results("b", *b), "a": site_results("a", *a, files=2)}  # out of config order
    got = v.build_verification(cat, results, sites)
    assert got.requirements["b:FR-1"].tests == (*a, *b)
    assert all(x is y for x, y in zip(got.requirements["b:FR-1"].tests, (*a, *b)))


def test_unlinked_error_note(tmp_path):
    lone = [case(label("b"), "collect", "errored"), case(label("b"), "collect2", "errored")]
    got = verify(tmp_path, site_results("b", *lone), site_results("a", case(A1, "t", "passed", "a:FR-1")))
    two = "2 tests errored without a link"
    assert got.requirements["b:FR-5"].state == "unverified"
    assert [got.requirements[k].notes for k in NON_BR if k.startswith("b:")] == [(two,)] * 4
    assert all(got.requirements[k].notes == () for k in NON_BR if k.startswith("a:"))
    assert got.sites["b"].unlinked_errors == 2
    assert got.sites["a"].unlinked_errors == 0
    both = verify(tmp_path / "both", site_results("b", case(label("b"), "t", "passed", "b:FR-1"), *lone, unread=1))
    assert both.requirements["b:FR-1"].notes == (UNREAD, two)
    one = verify(tmp_path / "one", site_results("b", lone[0]))
    assert one.requirements["b:FR-1"].notes == ("1 test errored without a link",)


def test_a_linked_error_is_not_unlinked(tmp_path):
    got = verify(tmp_path, site_results("b", case(label("b"), "t", "errored", "b:FR-1")))
    assert got.sites["b"].unlinked_errors == 0
    assert got.requirements["b:FR-1"].notes == ()


# --- Task 3: undefined_verifies --------------------------------------------------------

UNDEFINED_ROWS = {
    "a:FR-99": "verifies link a:FR-99 names no requirement: the requirements file of namespace 'a' defines no a:FR-99",
    "nosuch:FR-1": ("verifies link nosuch:FR-1 names no requirement: "
                    "namespace 'nosuch' is not a site of this installation, nor br_namespace"),
    "c:FR-1": "verifies link c:FR-1 names no requirement: no requirements file is configured for namespace 'c'",
    "d:FR-1": "verifies link d:FR-1 names no requirement: the requirements file of namespace 'd' could not be read",
    "life:BR-9": "verifies link life:BR-9 names no requirement: the portfolio file defines no life:BR-9",
    "life:BR-1": "verifies link life:BR-1 names a business requirement, which takes no verification state",
}


def undefined(site, file, message, name="t", classname="c"):
    return v.ResultsEntry(site, file, "undefined_verifies", message, classname, name)


@pytest.mark.parametrize("rid", UNDEFINED_ROWS)
def test_undefined_links(tmp_path, rid):
    reader = v.ResultsEntry("a", A1, "malformed_verifies", "from the reader", "c", "t")
    got = verify(tmp_path, site_results("a", case(A1, "t", "passed", rid), report=(reader,)),
                 site_results("b", case(label("b"), "u", "passed", "b:FR-1")))
    assert got.sites["a"].report == (reader, undefined("a", A1, UNDEFINED_ROWS[rid]))
    assert [got.sites[s].report for s in "bcd"] == [(), (), ()]
    assert [k for k, state in got.requirements.items() if state.tests] == ["b:FR-1"]


def test_a_link_into_a_site_named_as_br_namespace(tmp_path):
    path = tree(tmp_path, {"a": "- FR-1: f\n", "life": "- FR-1: g\n"}, portfolio="- BR-1: one\n")
    cat, sites = sites_and_catalog(path)
    results = {"life": site_results("life", case(label("life"), "t", "passed", "life:FR-1"))}
    got = v.build_verification(cat, results, sites)
    message = "verifies link life:FR-1 names no requirement: the portfolio file defines no life:FR-1"
    assert got.sites["life"].report == (undefined("life", label("life"), message),)
    assert got.sites["life"].requirements == ()
    assert list(got.requirements) == ["a:FR-1"]


def test_one_test_naming_a_requirement_and_nothing(tmp_path):
    both = case(A1, "t", "failed", "b:FR-1", "b:FR-99")
    got = verify(tmp_path, site_results("a", both))
    assert got.requirements["b:FR-1"].tests == (both,)
    assert got.requirements["b:FR-1"].state == "failing"
    assert [e.message for e in got.sites["a"].report] == [
        "verifies link b:FR-99 names no requirement: the requirements file of namespace 'b' defines no b:FR-99"]


def test_undefined_links_are_capped_per_file(tmp_path):
    first = [case(A1, f"t{n}", "passed", f"a:FR-{1000 + n}") for n in range(150)]
    second = [case(A2, f"u{n}", "passed", f"a:FR-{2000 + n}") for n in range(3)]
    got = verify(tmp_path, site_results("a", *first, *second, files=2))
    report = got.sites["a"].report
    assert [e.file for e in report] == [A1] * (v.REPORT_CAP + 1) + [A2] * 3
    assert all(e.kind == "undefined_verifies" for e in report)
    assert report[v.REPORT_CAP] == v.ResultsEntry("a", A1, "undefined_verifies", v.MORE_NOT_LISTED.format(n=50))
    assert [e.name for e in report[:v.REPORT_CAP]] == [f"t{n}" for n in range(v.REPORT_CAP)]


def test_identical_undefined_entries_are_kept_once(tmp_path):
    got = verify(tmp_path, site_results("a", case(A1, "t", "passed", "a:FR-99"), case(A1, "t", "failed", "a:FR-99")))
    assert len(got.sites["a"].report) == 1


def test_a_failing_test_that_links_nothing_is_listed(tmp_path):
    """A failed or errored test whose every link names no requirement outside
    BR is listed on the site whose results hold it: its undefined_verifies
    entry carries no outcome, and a mistyped or retired ID must not hide a
    failure. One valid link, a pass, a skip or no ID at all keeps it off."""
    failed = case(A1, "t1", "failed", "a:FR-99")
    errored = case(A1, "t2", "errored", "nosuch:FR-1", "life:BR-1")
    business = case(A1, "t3", "failed", "life:BR-1")
    # t8: a failed test whose only link was not read whole reaches the join with no ID, marked (#241 D6)
    mistyped = case(A1, "t8", "failed", unread_link=True)
    others = [case(A1, "t4", "failed", "a:FR-1", "a:FR-98"), case(A1, "t5", "passed", "a:FR-97"),
              case(A1, "t6", "skipped", "a:FR-96"), case(A1, "t7", "errored"),
              # Off the list: no ID and no mark; errored with the mark (an unlinked error, counted
              # once); the mark beside a link that counts; a pass with the mark.
              case(A1, "t9", "failed"), case(A1, "t10", "errored", unread_link=True),
              case(A1, "t11", "failed", "a:FR-1", unread_link=True), case(A1, "t12", "passed", unread_link=True)]
    got = verify(tmp_path, site_results("a", failed, errored, business, mistyped, *others),
                 site_results("b", case(label("b"), "u", "passed", "b:FR-1")))
    assert got.sites["a"].failing_undefined == (failed, errored, business, mistyped)
    assert got.sites["a"].failing_undefined[0] is failed
    assert [got.sites[s].failing_undefined for s in "bcd"] == [(), (), ()]
    assert got.sites["a"].unlinked_errors == 2  # t7 and t10: t2 names IDs


@pytest.mark.verifies("gantry:FR-29", "gantry:FR-30")
def test_a_failed_test_with_a_mistyped_link_is_listed(tmp_path):
    """#241 D6, the #72 hand-off, through both real steps: each mistyped form reaches the join
    with no ID, and the failed test is listed; a passing test still verifies a:FR-1."""
    mistyped = ("t [verifies: FR-1]", "t [verifies: a:FR1]", "t [Verifies: a:FR-1]", "t [verifies a:FR-1]")
    cases = "".join(f'<testcase classname="c" name="{name}"><failure/></testcase>' for name in mistyped)
    cases += ('<testcase classname="c" name="dotted"><properties><property name="verifies" value="a.FR-1"/>'
              "</properties><failure/></testcase>")
    cases += ('<testcase classname="c" name="ok"><properties><property name="verifies" value="a:FR-1"/>'
              "</properties></testcase>")
    path = two_sites(tmp_path)
    (tmp_path / "a.xml").write_bytes(f"<testsuite>{cases}</testsuite>".encode())
    result = full_build(path)
    assert result.verification_error is None
    listed = result.verification.sites["a"].failing_undefined
    # A group read as a link is cut from the shown name; a near miss is not.
    shown = ("t", "t", "t [Verifies: a:FR-1]", "t [verifies a:FR-1]", "dotted")
    assert [(c.name, c.ids, c.unread_link) for c in listed] == [(name, (), True) for name in shown]
    assert result.verification.requirements["a:FR-1"].state == "verified"


def test_undefined_link_budget(tmp_path):
    """A miss's reason is decided once per namespace (Catalog.miss): the join
    looks one up per link, so a requirements file with a long report must not
    make each miss rescan it. Was ~7 s here as a scan per miss."""
    import time

    text = "- FR-1: f\n" + "- FR-1: again\n" * 20000
    path = tree(tmp_path, {"a": text})
    cat, sites = sites_and_catalog(path)
    assert len(cat.sets["a"].report) == 20000
    cases = [case(label("a"), f"t{n}", "failed", f"a:FR-{n + 2}") for n in range(20000)]
    # The test process's own CPU time, not the wall clock: other workers' load does not count (#240).
    start = time.process_time()
    got = v.build_verification(cat, {"a": site_results("a", *cases)}, sites)
    assert time.process_time() - start < 2
    assert len(got.sites["a"].failing_undefined) == 20000
    assert got.sites["a"].report[0].message == UNDEFINED_ROWS["a:FR-99"].replace("FR-99", "FR-2")


def test_a_business_requirement_below_is_never_counted(tmp_path):
    """BR-1 refines a:SR-1: it is in the catalog, has no state, and counts
    below nothing; SR-1 still counts FR-1."""
    path = tree(tmp_path, {"a": "- SR-1: s\n- FR-1: f {refines: SR-1}\n"}, portfolio="- BR-1: one {refines: a:SR-1}\n")
    cat, sites = sites_and_catalog(path)
    assert cat.requirements["life:BR-1"].refines is not None
    got = v.build_verification(cat, {}, sites)
    assert got.requirements["a:SR-1"].contributions == v.Contribution("refines", (("unverified", 1),), "1 unverified")


def test_messages():
    assert v.UNDEFINED == "verifies link {rid} names no requirement: {why}"
    assert v.BUSINESS == "verifies link {rid} names a business requirement, which takes no verification state"


def test_names_are_carried_as_read(tmp_path):
    from page_safety import HOSTILE

    classname = "".join(HOSTILE).ljust(5000, "c")
    name = "".join(reversed(HOSTILE)).ljust(5000, "n")
    hostile = case(A1, name, "passed", "a:FR-1", "a:FR-99", classname=classname)
    got = verify(tmp_path, site_results("a", hostile))
    assert got.requirements["a:FR-1"].tests[0] is hostile
    (entry,) = got.sites["a"].report
    assert entry.classname is hostile.classname and entry.name is hostile.name
    assert "gantrypwn" not in entry.message and len(entry.message) < 200


# --- Task 4: contributions ----------------------------------------------------------------


def test_an_sr_refined_by_two_frs(tmp_path):
    got = verify(tmp_path, site_results("a", case(A1, "t1", "passed", "a:FR-1"), case(A1, "t2", "failed", "a:FR-2")))
    assert got.requirements["a:SR-1"].state == "unverified"
    assert got.requirements["a:SR-1"].contributions == v.Contribution(
        "refines", (("verified", 1), ("failing", 1)), "1 verified, 1 failing")


def test_a_use_case_counts_its_needs_through_refinement(tmp_path):
    got = verify(tmp_path, site_results("a", case(A1, "t1", "passed", "a:FR-1"), case(A1, "t2", "failed", "a:FR-2")))
    assert got.requirements["a:UC-1"].state == "unverified"
    assert got.requirements["a:UC-1"].contributions == v.Contribution(
        "needs", (("verified", 1), ("failing", 1), ("unverified", 2)), "1 verified, 1 failing, 2 unverified")


def test_refinement_from_another_site_counts(tmp_path):
    got = verify(tmp_path, site_results("a", case(A1, "t", "passed", "b:FR-1")))
    assert got.requirements["a:SR-2"].contributions == v.Contribution("refines", (("verified", 1),), "1 verified")
    assert got.requirements["b:UC-1"].contributions == v.Contribution("needs", (("verified", 1),), "1 verified")


def test_a_refines_cycle_is_visited_once(tmp_path):
    got = verify(tmp_path)
    one = v.Contribution("refines", (("unverified", 1),), "1 unverified")
    assert got.requirements["b:FR-5"].contributions == one
    assert got.requirements["b:FR-6"].contributions == one


def test_nothing_below_is_none(tmp_path):
    got = verify(tmp_path)
    assert [k for k, s in got.requirements.items() if s.contributions is None] == [
        "a:UC-2", "a:FR-1", "a:FR-2", "a:QA-1", "b:FR-1"]


def test_count_order_and_words(tmp_path):
    path = tree(tmp_path, {"a": "- SR-1: s\n- FR-1: f {refines: SR-1}\n- FR-2: f {refines: SR-1}\n"
                                "- FR-3: f {refines: SR-1}\n",
                           "b": "- FR-1: f {refines: a:SR-1}\n"})
    cat, sites = sites_and_catalog(path)
    results = {"a": site_results("a", case(A1, "t1", "failed", "a:FR-1"), case(A1, "t2", "passed", "a:FR-2")),
               "b": site_results("b", files=0, unread=1)}
    got = v.build_verification(cat, results, sites)
    assert got.requirements["a:SR-1"].contributions == v.Contribution(
        "refines", (("verified", 1), ("failing", 1), ("results_not_read", 1), ("unverified", 1)),
        "1 verified, 1 failing, 1 results not read, 1 unverified")


def test_shapes_the_issue_does_not_name(tmp_path):
    """A use case needing a use case counts it and what refines it, not its
    needs; a requirement refining a use case counts below it."""
    path = tree(tmp_path, {"a": "- UC-1: u {needs: [UC-2]}\n- UC-2: u {needs: [FR-1]}\n- UC-3: u\n- FR-1: f\n"
                                "- FR-2: f {refines: UC-2}\n- FR-3: f {refines: UC-3}\n"})
    cat, sites = sites_and_catalog(path)
    got = v.build_verification(cat, {}, sites)
    two = v.Contribution("needs", (("unverified", 2),), "2 unverified")
    assert got.requirements["a:UC-1"].contributions == two  # UC-2 and FR-2, not FR-1
    assert got.requirements["a:UC-2"].contributions == two  # FR-1 and FR-2
    assert got.requirements["a:UC-3"].contributions == v.Contribution("refines", (("unverified", 1),), "1 unverified")


def test_a_refines_loop_counts_what_hangs_from_it(tmp_path):
    """FR-2 and FR-3 refine each other; FR-1 refines FR-2 and FR-4 refines FR-1.
    Each loop member counts the other, FR-1 and FR-4; FR-1 counts FR-4."""
    path = tree(tmp_path, {"a": "- FR-1: f {refines: FR-2}\n- FR-2: f {refines: FR-3}\n- FR-3: f {refines: FR-2}\n"
                                "- FR-4: f {refines: FR-1}\n- UC-1: u {needs: [FR-1]}\n"})
    cat, sites = sites_and_catalog(path)
    got = v.build_verification(cat, {"a": site_results("a", case(A1, "t", "failed", "a:FR-4"))}, sites)
    counts = {k: s.contributions.counts if s.contributions else () for k, s in got.requirements.items()}
    assert counts == {"a:FR-1": (("failing", 1),), "a:FR-2": (("failing", 1), ("unverified", 2)),
                      "a:FR-3": (("failing", 1), ("unverified", 2)), "a:FR-4": (),
                      "a:UC-1": (("failing", 1), ("unverified", 1))}


@pytest.mark.parametrize("n,uses", [(2000, 300), (5000, 0)], ids=["2000", "5000"])
@pytest.mark.parametrize("closed", [False, True])
def test_contribution_walk_budget(tmp_path, closed, n, uses):
    """Counts below a requirement take one pass: a per-requirement walk is
    quadratic in a refines: chain and misses the budget at 5,000. Only a use
    case walks, once each (the 2,000 rows' 300)."""
    import time

    from test_trace import chain_text

    path = tree(tmp_path, {"alpha": chain_text(n, uses, closed)})
    cat, sites = sites_and_catalog(path)
    start = time.process_time()
    got = v.build_verification(cat, {}, sites)
    assert time.process_time() - start < 2
    below = {k: s.contributions.counts if s.contributions else () for k, s in got.requirements.items()}
    assert below.get("alpha:UC-1", (("unverified", n),)) == (("unverified", n),)
    assert below[f"alpha:FR-{n}"] == (("unverified", n - 1),)
    assert below["alpha:FR-1"] == ((("unverified", n - 1),) if closed else ())
    half = n // 2
    assert below[f"alpha:FR-{half}"] == (("unverified", n - 1 if closed else half - 1),)


# --- Task 5: use cases and each site's lists ------------------------------------------------

B1 = label("b")


def test_a_use_case_named_only_through_its_needs(tmp_path):
    got = verify(tmp_path, site_results("b", case(B1, "t", "passed", "b:FR-1")))
    assert got.requirements["b:UC-1"].state == "unverified"
    assert got.sites["b"].no_workflow_test == ("b:UC-1",)
    assert got.sites["b"].failing == ()


def test_a_use_case_with_a_passing_test(tmp_path):
    got = verify(tmp_path, site_results("b", case(B1, "t", "passed", "b:UC-1")))
    assert got.requirements["b:UC-1"].state == "verified"
    assert (got.sites["b"].failing, got.sites["b"].no_workflow_test) == ((), ())


def test_a_use_case_whose_test_fails(tmp_path):
    got = verify(tmp_path, site_results("b", case(B1, "t", "failed", "b:UC-1")))
    assert got.requirements["b:UC-1"].state == "failing"
    assert (got.sites["b"].failing, got.sites["b"].no_workflow_test) == (("b:UC-1",), ())


def test_a_use_case_whose_results_are_not_read(tmp_path):
    got = verify(tmp_path, site_results("b", files=0, unread=1))
    assert got.requirements["b:UC-1"].state == "results_not_read"
    assert got.sites["b"].no_workflow_test == ("b:UC-1",)


def test_failing_lists_a_sites_own_requirements(tmp_path):
    got = verify(tmp_path, site_results("a", case(A1, "t1", "failed", "a:QA-1"), case(A1, "t2", "errored", "b:FR-6"),
                                        case(A1, "t3", "failed", "a:UC-1"), case(A1, "t4", "failed", "b:FR-1")))
    assert got.sites["a"].failing == ("a:UC-1", "a:QA-1")
    assert got.sites["b"].failing == ("b:FR-1", "b:FR-6")
    assert got.sites["a"].no_workflow_test == ("a:UC-2",)
    assert [got.sites[s].failing for s in "cd"] == [(), ()]


# --- Task 6: run facts, unread files and the evidence flag -----------------------------------


def test_run_facts_are_carried(tmp_path):
    a, b = site_results("a", files=2, unread=1), site_results("b")
    got = verify(tmp_path, a, b)
    assert list(got.files) == [label("a", 1), label("a", 2), label("a", 3), label("b", 1)]
    assert list(got.files.values()) == [v.FileFacts("a", run) for run in a.runs] + [v.FileFacts("b", b.runs[0])]
    assert all(facts.run is run for facts, run in zip(got.files.values(), (*a.runs, *b.runs)))
    assert got.files[label("a", 3)].run.read is False


def test_unread_files_are_listed_for_the_installation(tmp_path):
    a = site_results("a", case(A1, "t", "passed", "b:FR-1"), unread=1)
    got = verify(tmp_path, a)
    entry = v.ResultsEntry("a", label("a", 2), "results_unreadable", "unreadable")
    assert got.unread == (entry,)
    assert entry in got.sites["a"].report
    assert got.requirements["b:FR-1"].notes == ()
    assert [(got.requirements[k].state, got.requirements[k].notes) for k in ("b:FR-5", "b:UC-1")] == [
        ("unverified", ()), ("unverified", ())]


def test_the_run_decides_what_is_unread(tmp_path):
    """A run that is unread with no report entry is listed, its message None; a
    read run whose report holds a results_unreadable entry is not."""
    stray = v.ResultsEntry("a", A1, "results_unreadable", "stray")
    a = v.SiteResults("a", (), (v.RunFacts(A1, True, RUN_TIME, "timestamp", None),
                                v.RunFacts(A2, False, None, None, None)), (stray,))
    got = verify(tmp_path, a)
    assert got.unread == (v.ResultsEntry("a", A2, "results_unreadable", None),)
    assert got.requirements["a:FR-1"].state == "results_not_read"


def test_evidence_flag(tmp_path):
    one = "- FR-1: f\n"
    path = tree(tmp_path, {name: one for name in ("a", "b", "c", "e", "f")})
    cat, sites = sites_and_catalog(path)
    a = site_results("a", case(A1, "t1", "passed", "b:FR-1"), case(A1, "t2", "skipped", "e:FR-1"),
                     case(A1, "t3", "passed", "f:FR-99"), unread=1)
    got = v.build_verification(cat, {"a": a}, sites)
    assert {name: s.evidence for name, s in got.sites.items()} == {
        "a": True,  # a key, no link to its own requirements
        "b": True,  # no key; a read file of another site links it
        "c": False,  # no key, no link, while a's second file is unread
        "e": True,  # no key; its only link is a skipped test
        "f": False,  # no key; its only link names an ID it does not define
    }
    assert got.unread == (v.ResultsEntry("a", A2, "results_unreadable", "unreadable"),)


def test_a_sites_report_order(tmp_path):
    reader = (v.ResultsEntry("a", A1, "duplicate_test", "d", "c", "x"),
              v.ResultsEntry("a", A2, "malformed_verifies", "m", "c", "y"))
    cases = (case(A1, "t1", "passed", "a:FR-98"), case(A1, "t2", "passed", "a:FR-97"),
             case(A2, "t3", "passed", "a:FR-96"))
    got = verify(tmp_path, site_results("a", *cases, files=2, report=reader))
    assert [(e.kind, e.file, e.name) for e in got.sites["a"].report] == [
        ("duplicate_test", A1, "x"), ("malformed_verifies", A2, "y"), ("undefined_verifies", A1, "t1"),
        ("undefined_verifies", A1, "t2"), ("undefined_verifies", A2, "t3")]


# --- Task 7: read the results once per run in both builds -----------------------------------

A_XML = (b'<?xml version="1.0" encoding="UTF-8"?>\n'
         b'<testsuite name="s" timestamp="2026-12-09T10:00:00+00:00">'
         b'<testcase classname="c" name="t"><properties><property name="verifies" value="b:FR-1"/></properties>'
         b'</testcase></testsuite>\n')
VERIFICATION_LINE = "gantry: warning: verification states not decided: verification step failed: {kind}"
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


def two_sites(tmp_path, key=True):
    """Sites a (FR-1) and b (UC-1 needing FR-1, and FR-1), one leaf each; only a
    has a `verification` key, and its one test links b:FR-1."""
    import helpers_portfolio as hp
    from helpers_config import add_site_key
    from test_trace_page import installation

    leaf = hp.source(b"# A\n\n- [ ] One {issue: Issue-1}\n", hp.node("One", issue="Issue-1"), start=3)
    path = installation(tmp_path, {"a": leaf, "b": leaf},
                        {"a": "- FR-1: f\n", "b": "- UC-1: u {needs: [FR-1]}\n- FR-1: f\n"})
    if key:
        add_site_key(path, "a", 'verification = "a.xml"\n')
    (tmp_path / "a.xml").write_bytes(A_XML)
    return path


def full_build(path, **kw):
    from gantry.build import build_all

    return build_all(load_config(path), **kw)


@pytest.mark.verifies("gantry:SR-9", "gantry:FR-29", "gantry:FR-30", "gantry:EI-11")
def test_the_full_build_carries_the_states(tmp_path):
    result = full_build(two_sites(tmp_path))
    assert result.verification_error is None
    assert result.verification.requirements["b:FR-1"].state == "verified"
    assert result.verification.requirements["b:UC-1"].contributions.text == "1 verified"
    assert list(result.verification.files) == ["site.a.verification"]


def test_a_site_build_and_a_full_build_agree(tmp_path, monkeypatch):
    from gantry import build
    from helpers_config import run_main
    from test_build import spy_on

    path = two_sites(tmp_path)
    calls = spy_on(monkeypatch, build, "build_verification")
    full = run_main("--config", str(path))
    assert (full[0], len(calls)) == (0, 1)
    site = run_main("--config", str(path), "--site", "b")
    assert (site[0], len(calls)) == (0, 2)
    (_, whole), (_, one) = calls
    assert whole == one
    assert whole.requirements["b:FR-1"].state == "verified"
    assert whole.sites["b"].evidence is True


def test_results_are_read_once_per_run(tmp_path, monkeypatch):
    from gantry import build
    from helpers_config import run_main
    from test_build import spy_on

    path = two_sites(tmp_path)
    calls = spy_on(monkeypatch, build, "read_results")
    assert run_main("--config", str(path))[0] == 0
    assert [args[2] for args, _ in calls] == ["a"]
    assert run_main("--config", str(path), "--site", "b")[0] == 0
    assert [args[2] for args, _ in calls] == ["a", "a"]


def test_a_key_on_a_site_that_names_no_project_is_not_read(tmp_path, monkeypatch):
    from gantry import build
    from helpers_config import add_site_key, run_main
    from test_build import spy_on

    path = two_sites(tmp_path)
    add_site_key(path, "ghost", 'verification = "a.xml"\n')
    calls = spy_on(monkeypatch, build, "read_results")
    result = full_build(path)
    assert [args[2] for args, _ in calls] == ["a"]
    assert "ghost" not in result.verification.sites
    assert result.verification.unread == ()
    code, _, err = run_main("--config", str(path))
    assert code == 0
    assert "[site.ghost] names no project" in err


@pytest.mark.verifies("gantry:SR-9", "gantry:FR-30", "gantry:EI-11")
def test_sample_states(tmp_path):
    from gantry import build
    from gantry.sites import config_roots
    from sample_roles import RESULTS_NOT_READ, RESULTS_READ
    from test_samples import GANTRY_SAMPLE, SAMPLES

    config = load_config(GANTRY_SAMPLE)
    roots = config_roots(config)
    sites = load_sites(config, roots)[0]
    cat = load_test_catalog(GANTRY_SAMPLE)
    got, error = build.read_verification(roots, config, sites, cat)
    assert error is None
    read, unread_site = RESULTS_READ, RESULTS_NOT_READ
    states = {k: s.state for k, s in got.requirements.items() if k.split(":")[0] in (read, unread_site)}
    expected = {f"{read}:{code}": "verified" for code in ("UC-1", "SR-1", "FR-1")}
    expected |= {f"{read}:{code}": "failing" for code in ("FR-2", "FR-3")}
    expected |= {f"{read}:{code}": "unverified" for code in ("UC-2", "UC-3", "QA-1", "CON-1")}
    own = got.sites[unread_site].requirements
    expected |= {key: "results_not_read" for key in own}
    expected[f"{unread_site}:FR-1"] = "failing"
    assert len(own) == 6
    assert states == expected
    assert got.requirements[f"{unread_site}:FR-1"].notes == (v.NOTE_UNREAD,)
    assert sorted(k for s in got.sites.values() for k in s.no_workflow_test) == sorted([
        f"{read}:UC-2", f"{read}:UC-3", f"{unread_site}:UC-1"])
    uses = (f"{read}:UC-1", f"{read}:UC-3", f"{unread_site}:UC-1")
    assert {k: got.requirements[k].contributions.text for k in uses} == {
        f"{read}:UC-1": "1 verified, 1 unverified", f"{read}:UC-3": "2 verified",
        f"{unread_site}:UC-1": "1 failing, 1 results not read"}
    assert [e.site for e in got.unread] == [unread_site]
    assert sorted(name for name, s in got.sites.items() if s.evidence) == sorted([read, unread_site])
    assert {name: len(s.report) for name, s in got.sites.items() if s.report} == {unread_site: 1}
    assert str(SAMPLES) not in repr(got)


@pytest.mark.parametrize("target,kind", [("build_verification", RuntimeError), ("read_results", MemoryError)],
                         ids=["join", "reader"])
def test_a_fault_does_not_stop_the_build(tmp_path, monkeypatch, target, kind):
    from gantry import build
    from helpers_config import run_main

    def boom(*args, **kwargs):
        raise kind("a message that is not shown")

    path = two_sites(tmp_path)
    monkeypatch.setattr(build, target, boom)
    result = full_build(path)
    assert result.verification is None
    assert result.verification_error == f"verification step failed: {kind.__name__}"
    assert sorted(result.pages) == ["a", "b"]
    line = VERIFICATION_LINE.format(kind=kind.__name__)
    for args in (("--config", str(path)), ("--config", str(path), "--site", "b")):
        code, _, err = run_main(*args)
        assert code == 0
        assert err.splitlines().count(line) == 1
        assert "not shown" not in err


# --- Task 8: the docs ------------------------------------------------------------------------


def test_doc_states_the_state_rules():
    from helpers_docs import markdown_text, section
    from test_samples import ROOT

    text = section(markdown_text(ROOT / "docs" / "verification.md"), "## Verification state")
    assert text is not None
    words = [v.STATE_WORDS[state] for state in v.STATES]
    at = [text.find(f"**{word}**") for word in words]
    assert -1 not in at and at == sorted(at), at
    for term in (v.NOTE_UNREAD, "errored without a link", "`undefined_verifies`", "`no_workflow_test`",
                 "business requirement", "`failing_undefined`", "once per run", "`--site`", "classname",
                 "not escaped", "not decided", "a failed test with no ID one of whose links was not read whole",
                 "is not listed twice"):
        assert term in text, term


def test_docs_no_longer_say_a_build_does_not_read():
    from test_samples import ROOT

    for doc in ("verification.md", "config.md"):
        assert "does not read the files yet" not in (ROOT / "docs" / doc).read_bytes().decode("utf-8"), doc
