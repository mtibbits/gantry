"""Verification on the worksite page and in the trace report (#74).

#72 decides each requirement's verification state once per run; this file
pins how the worksite page draws it: each requirements row's state, notes,
what sits below it and its linked tests, the trace report's verification
categories, and the `trace <site>:` line's appended counts. A site without
evidence renders and prints exactly as before. docs/worksite-page.md
"Reading the trace" is the contract.
"""

from xml.sax.saxutils import quoteattr

import helpers_portfolio as hp
from gantry import verification as v
from gantry.model import SiteData
from gantry.trace import (CATEGORIES, COUNTS_LINE, COUNTS_LINE_VERIFY, TEST_TEXT_MAX, VERIFY_CATEGORIES,
                          build_site_trace, counts_line, page_trace, page_verification)
from helpers_config import add_site_key, sample_build
from test_attention import make_leaf
from test_trace import tree
from test_trace_page import installation
from test_verification_state import case, fixture_catalog, label, sites_and_catalog, site_results

# One open leaf with an issue id: a site's WBS.md when the test does not care about its leaves.
ONE_LEAF = hp.source(b"# A\n\n- [ ] One {issue: Issue-1}\n", hp.node("One", issue="Issue-1"), start=3)
RUN_AT = "2026-12-09T10:00:00+00:00"
_OUTCOME_TAG = {"failed": "<failure/>", "errored": "<error/>", "skipped": "<skipped/>", "passed": ""}


def results_xml(*cases, commit=None, timestamp=RUN_AT) -> bytes:
    """JUnit XML text: each case is (classname, name, outcome, verifies property
    value or None). Every attribute is written with quoteattr, so any text
    reaches the reader as written."""
    body = []
    for classname, name, outcome, verifies in cases:
        props = ("" if verifies is None else
                 f'<properties><property name="verifies" value={quoteattr(verifies)}/></properties>')
        body.append(f"<testcase classname={quoteattr(classname)} name={quoteattr(name)}>"
                    f"{props}{_OUTCOME_TAG[outcome]}</testcase>")
    suite_props = ("" if commit is None else
                   f'<properties><property name="commit" value={quoteattr(commit)}/></properties>')
    stamp = "" if timestamp is None else f" timestamp={quoteattr(timestamp)}"
    return (f'<testsuites><testsuite name="s"{stamp}>{suite_props}{"".join(body)}</testsuite></testsuites>'
            .encode("utf-8"))


def evidence_install(tmp_path, xml, *, reqs, key=True, extra_files=(), sites=None):
    """An installation in tmp_path (test_trace_page.installation): `reqs` maps
    each in-trace site to its requirements text, `sites` each site to its
    WBS.md source (default: ONE_LEAF for each site of `reqs`). `xml` is
    written to a.xml; `key` True gives site `a` the key `verification =
    "a.xml"`, a string is the key's TOML value as written, False adds none.
    `extra_files` is (name, bytes) pairs written beside it. Returns the
    config path."""
    path = installation(tmp_path, sites if sites is not None else dict.fromkeys(reqs, ONE_LEAF), reqs)
    (tmp_path / "a.xml").write_bytes(xml)
    for name, data in extra_files:
        (tmp_path / name).write_bytes(data)
    if key:
        add_site_key(path, "a", "verification = " + ('"a.xml"' if key is True else key) + "\n")
    return path


def sample_models(tmp_path):
    """{site: page model} of a full build on a samples copy."""
    return sample_build(tmp_path).page_models


# --- Task 2: page_verification and the line's suffix -------------------------------------------


def leaf_naming(key, *ids):
    """An open leaf whose satisfies: names `ids`."""
    return make_leaf(key, meta={"issue": key, "satisfies": list(ids)})


def trace_page_of(cat, site, *leaves):
    """A real page_trace result for `site`, its leaves `leaves`."""
    data = SiteData(tuple(leaves), (), (), (), (), schema_models=True)
    return page_trace(build_site_trace(site, data.leaves, cat), cat, data)


def decided(tmp_path, site, *results, cat=None, leaves=()):
    """page_verification of `site` over the fixture catalog (or `cat`)."""
    if cat is None:
        cat, sites = fixture_catalog(tmp_path)
    else:
        cat, sites = cat
    ver = v.build_verification(cat, {r.site: r for r in results}, sites)
    return page_verification(ver, site, trace_page_of(cat, site, *leaves), keyed=site in {r.site for r in results})


def report_of(page_ver):
    return dict(page_ver["report"])


def test_counts_line_verify_form():
    assert COUNTS_LINE_VERIFY.format(**dict.fromkeys(VERIFY_CATEGORIES, "N")) == (
        ", failing N, unverified N, no_workflow_test N, results_unreadable N, malformed_verifies N, "
        "duplicate_test N, unlinked_error N, undefined_verifies N")
    assert VERIFY_CATEGORIES[3:] == v.SITE_REPORT_KINDS


def test_page_verification_keys(tmp_path):
    got = decided(tmp_path, "a", site_results("a", case(label("a"), "t", "passed", "a:FR-1")))
    assert list(got) == ["decided", "rows", "files", "report", "unread"]
    assert got["decided"] is True
    assert [c for c, _ in got["report"]] == list(VERIFY_CATEGORIES)
    (fr1,) = [r for r in got["rows"] if r[0] == "a:FR-1"]
    assert fr1 == ["a:FR-1", "verified", [], None, [["c", "t", "passed", label("a")]]]
    assert got["files"] == [[label("a"), "a", "2026-12-09T10:00:00+00:00", "timestamp", None]]
    assert got["unread"] == []


def test_no_evidence_is_none(tmp_path):
    cat, sites = fixture_catalog(tmp_path)
    ver = v.build_verification(cat, {}, sites)
    assert page_verification(ver, "c", trace_page_of(cat, "c"), keyed=False) is None
    assert page_verification(ver, "b", trace_page_of(cat, "b"), keyed=False) is None
    tp = trace_page_of(cat, "a")
    assert page_verification(None, "a", tp, keyed=False) is None
    assert page_verification(None, "a", tp, keyed=True) == {"decided": False}


def test_business_row_has_no_record(tmp_path):
    got = decided(tmp_path, "a", site_results("a", case(label("a"), "t", "passed", "b:FR-1")),
                  leaves=[leaf_naming("Issue-1", "b:FR-1", "life:BR-1")])
    ids = [r[0] for r in got["rows"]]
    assert "life:BR-1" not in ids
    assert "b:FR-1" in ids  # trace row order: by layer, then catalog order
    (fr1,) = [r for r in got["rows"] if r[0] == "b:FR-1"]
    assert fr1[1] == "verified"
    # The trace has the BR row; the verification rows leave it out.
    cat, _ = fixture_catalog(tmp_path / "again")
    assert "life:BR-1" in [r["id"] for r in trace_page_of(cat, "a", leaf_naming("Issue-1", "b:FR-1", "life:BR-1"))
                           ["requirements"]]


def test_names_are_cut(tmp_path):
    long, edge = "x" * 10_000, "y" * TEST_TEXT_MAX
    cut = "x" * (TEST_TEXT_MAX - 1) + "…"
    got = decided(tmp_path, "a", site_results(
        "a", case(label("a"), long, "passed", "a:FR-1", classname=long),
        case(label("a"), edge, "passed", "a:FR-2", classname=edge),
        case(label("a"), long, "failed", "a:FR-99", classname=long + "z")))
    rows = {r[0]: r for r in got["rows"]}
    assert rows["a:FR-1"][4] == [[cut, cut, "passed", label("a")]]
    assert rows["a:FR-2"][4] == [[edge, edge, "passed", label("a")]]
    report = report_of(got)
    (undefined_test,) = [item for item in report["failing"] if len(item) == 4]
    assert undefined_test == [label("a"), cut, cut, "failed"]
    (entry,) = report["undefined_verifies"]
    assert entry[1:3] == [cut, cut] and len(entry[1]) == TEST_TEXT_MAX


def test_counts_line_appends(tmp_path):
    cat, _ = fixture_catalog(tmp_path)
    page = trace_page_of(cat, "c")  # not in the trace, no #20 entry: #20's rule prints nothing
    assert counts_line("c", page) is None
    verify = {"decided": True, "report": [[name, [None] * n] for n, name in enumerate(VERIFY_CATEGORIES)]}
    zeros = dict.fromkeys(CATEGORIES, 0)
    assert counts_line("c", page, verify) == (COUNTS_LINE.format(site="c", **zeros)
                                              + COUNTS_LINE_VERIFY.format(**{name: n for n, name in
                                                                             enumerate(VERIFY_CATEGORIES)}))
    in_trace = trace_page_of(cat, "a")
    assert counts_line("a", in_trace, None) == counts_line("a", in_trace)
    assert counts_line("a", in_trace, {"decided": False}) == counts_line("a", in_trace)
    assert ", failing " not in counts_line("a", in_trace)


def test_failing_counts(tmp_path):
    got = decided(tmp_path, "a", site_results(
        "a", case(label("a"), "f", "failed", "a:FR-1"), case(label("a"), "u1", "failed", "a:FR-98"),
        case(label("a"), "u2", "errored", "a:FR-99")))
    failing = report_of(got)["failing"]
    assert failing[0] == ["a:FR-1", "FR-1"]
    assert [item[2] for item in failing[1:]] == ["u1", "u2"]
    assert ", failing 3, " in counts_line("a", trace_page_of(fixture_catalog(tmp_path / "x")[0], "a"), got)


def test_unverified_membership(tmp_path):
    path = tree(tmp_path / "con", {"a": "- FR-1: f\n- FR-2: g\n- CON-1: c\n"})
    con = sites_and_catalog(path)
    got = decided(tmp_path, "a", site_results("a", case(label("a"), "t", "passed", "a:FR-1")), cat=con)
    assert [item[0] for item in report_of(got)["unverified"]] == ["a:FR-2", "a:CON-1"]
    unread = decided(tmp_path, "a", site_results("a", case(label("a"), "t", "passed", "a:FR-1"), unread=1),
                     cat=con)
    assert {r[0]: r[1] for r in unread["rows"]}["a:FR-2"] == "results_not_read"
    assert report_of(unread)["unverified"] == []
    assert unread["unread"] == [[label("a", 2), "unreadable"]]
