"""Verification on the worksite page and in the trace report (#74).

#72 decides each requirement's verification state once per run; this file
pins how the worksite page draws it: each requirements row's state, notes,
what sits below it and its linked tests, the trace report's verification
categories, and the `trace <site>:` line's appended counts. A site without
evidence renders and prints exactly as before. docs/worksite-page.md
"Reading the trace" is the contract.
"""

import os
import re
from datetime import datetime, timezone
from xml.sax.saxutils import quoteattr

import pytest

import helpers_portfolio as hp
from commit_check import path_form_hits
from gantry import build
from gantry import verification as v
from gantry.cli import main
from gantry.config import load_config, quoted
from gantry.model import SiteData
from gantry.render import CLASS_TOKENS
from gantry.roots import UNREAD_REASONS
from gantry.trace import (CATEGORIES, COUNTS_LINE, COUNTS_LINE_VERIFY, TEST_TEXT_MAX, VERIFY_CATEGORIES,
                          WHY, build_site_trace, counts_line, page_trace, page_verification)
from gantry.views import worksite
from helpers_config import add_site_key, copy_samples, demo_build, page_ids, sample_build
from page_safety import HOSTILE, _strings, assert_no_external_resources, assert_page_safe
from page_script.harness import Planted, open_page
from sample_roles import BUSY, OWN_UNIT, SMALL, UNESTIMATED
from test_attention import make_leaf
from test_cli import SAMPLE_OWN_UNIT_TRACE_LINE, SAMPLE_OWN_UNIT_TRACE_VERIFY, SAMPLE_TRACE_VERIFY
from test_samples import ROOT
from test_trace import tree
from test_trace_page import (MARK_SELECTOR, SAMPLE_LINE_FULL, SAMPLE_LINE_SITE, installation, lit_counts,
                             report_items)
from test_verification_state import NOW, case, fixture_catalog, label, sites_and_catalog, site_results
from test_worksite_page import STRUCTURAL, find, text_of
from test_worksite_page import tree as page_tree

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
    return page_trace(build_site_trace(site, data.leaves, cat), cat, data, default_unit_hours=6)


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


def test_a_listed_test_with_no_id_is_drawn_on_its_page(tmp_path):
    """#241 D6: the worksite page lists a failed test whose link was not read whole, as a test."""
    got = decided(tmp_path, "a", site_results("a", case(label("a"), "mistyped", "failed", unread_link=True)))
    assert report_of(got)["failing"] == [[label("a"), "c", "mistyped", "failed"]]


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


# --- Task 3: both builds carry the value ---------------------------------------------------------

LIGHTHOUSE_VERIFY, ORCHARD_VERIFY = SAMPLE_TRACE_VERIFY, SAMPLE_OWN_UNIT_TRACE_VERIFY
ORCHARD_UNREAD = ["site.orchard.verification", "the results file does not exist"]


def trace_lines(stdout):
    return [line for line in stdout.splitlines() if line.startswith("trace ")]


def test_sample_models_carry_verification(tmp_path):
    models = sample_models(tmp_path)
    assert models[SMALL]["verification"]["decided"] is True
    assert models[OWN_UNIT]["verification"]["decided"] is True
    for name in (BUSY, UNESTIMATED):
        assert models[name]["verification"] is None, name
    # Installation-wide: lighthouse's page lists orchard's unread file.
    assert models[SMALL]["verification"]["unread"] == [ORCHARD_UNREAD]
    assert models[OWN_UNIT]["verification"]["unread"] == [ORCHARD_UNREAD]


@pytest.mark.verifies("gantry:SR-9")
def test_full_build_lines(tmp_path, monkeypatch):
    code, _, stdout, err = demo_build(tmp_path, monkeypatch)
    assert code == 0, err
    assert trace_lines(stdout) == [SAMPLE_OWN_UNIT_TRACE_LINE + ORCHARD_VERIFY, SAMPLE_LINE_FULL + LIGHTHOUSE_VERIFY]


@pytest.mark.verifies("gantry:SR-9")
def test_site_build_line(tmp_path, monkeypatch):
    code, _, stdout, err = demo_build(tmp_path, monkeypatch, "--site", SMALL)
    assert code == 0, err
    assert trace_lines(stdout) == [SAMPLE_LINE_SITE + LIGHTHOUSE_VERIFY]


def evidence_only(tmp_path):
    """Site a in the trace (FR-1); site v with a `verification` key, no
    requirements key and no satisfies:, whose one passing test links a:FR-1."""
    path = installation(tmp_path, {"a": ONE_LEAF, "v": ONE_LEAF}, {"a": "- FR-1: f\n"})
    add_site_key(path, "v", 'verification = "v.xml"\n')
    (tmp_path / "v.xml").write_bytes(results_xml(("c", "t", "passed", "a:FR-1")))
    return path


def test_evidence_without_trace_prints_line(tmp_path, capsys):
    path = evidence_only(tmp_path)
    result = build.build_all(load_config(path))
    m = result.page_models["v"]
    assert counts_line("v", m["trace"]) is None  # #20's rule alone prints nothing
    assert main(["build", "--config", str(path)]) == 0
    lines = trace_lines(capsys.readouterr().out)
    assert "trace v: unreadable 0, malformed 0, duplicate 0, misplaced 0, cycle 0, undefined 0, unserved 0, " \
           "untraced 0, failing 0, unverified 0, no_workflow_test 0, results_unreadable 0, malformed_verifies 0, " \
           "duplicate_test 0, unlinked_error 0, undefined_verifies 0" in lines


def test_rerender_keeps_verification(tmp_path, monkeypatch):
    leaf_b = hp.source(b"# A\n\n- [ ] One {issue: Issue-1, satisfies: b:FR-1}\n",
                       hp.node("One", issue="Issue-1", satisfies="b:FR-1"), start=3)
    path = evidence_install(tmp_path, results_xml(("c", "t", "passed", "a:FR-1")),
                            reqs={"a": "- FR-1: f\n", "b": "- FR-1: g\n"}, sites={"a": leaf_b, "b": ONE_LEAF})
    real, calls = build.render_site, []

    def flaky(name, *args, **kw):
        calls.append(name)
        if name == "b" and calls.count("b") == 1:
            raise RuntimeError("render fault")
        return real(name, *args, **kw)

    monkeypatch.setattr(build, "render_site", flaky)
    result = build.build_all(load_config(path))
    assert calls.count("a") == 2  # a names b, so a is rendered again once b failed
    assert result.page_models["a"]["verification"]["decided"] is True
    (summary,) = [s for s in result.summaries if s.name == "a"]
    assert ", failing 0, unverified 0, " in summary.trace_line


@pytest.mark.verifies("gantry:SR-6")
def test_not_decided_line(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("not shown")

    monkeypatch.setattr(build, "build_verification", boom)
    code, out, stdout, err = demo_build(tmp_path, monkeypatch)
    assert code == 0, err
    assert trace_lines(stdout) == [SAMPLE_OWN_UNIT_TRACE_LINE, SAMPLE_LINE_FULL]
    assert "gantry: warning: verification states not decided: verification step failed: RuntimeError" in \
        err.splitlines()
    models = sample_models(tmp_path / "again")
    assert models[SMALL]["verification"] == {"decided": False}
    assert models[OWN_UNIT]["verification"] == {"decided": False}
    assert models[BUSY]["verification"] is None  # no key: link-only sites render as before
    page = (out / "sites" / f"{SMALL}.html").read_bytes().decode("utf-8")
    t = page_tree(page)
    assert "Untraced open leaves" in report_items(t)  # #20's own categories are still drawn
    (trace,) = [i for i, el in enumerate(t.elements) if el["attrs"].get("id") == "trace"]
    (note,) = [i for i in find(t, "p", ["label"], within=trace) if text_of(t, i) == worksite.NOT_DECIDED]
    (panel,) = find(t, "ul", ["panel", "trace"], within=trace)
    assert note < panel  # the line comes before the categories
    # None of the decided build's marks; the control: the same selectors hit on the decided build.
    monkeypatch.undo()  # the control decides the states
    decided = page_tree(sample_build(tmp_path / "decided").pages[SMALL])
    for tree_, has in ((t, False), (decided, True)):
        assert bool(find(tree_, "span", ["req-state"])) is has
        assert bool(find(tree_, "button", ["req-tests-more"])) is has
        assert bool(set(verify_labels()) & set(report_items(tree_))) is has
    assert worksite.NOT_DECIDED not in "".join(decided.visible)


# --- Task 4: the requirements panel ---------------------------------------------------------------


def req_of(t, rid):
    (i,) = [i for i in find(t, "li", ["req"]) if t.elements[i]["attrs"].get("data-req") == rid]
    return i


def row_texts(t, cls):
    """{row id: the text of its span.<cls>} for every requirements row that has one."""
    out = {}
    for li in find(t, "li", ["req"]):
        spans = find(t, "span", [cls], within=li)
        if spans:
            (span,) = spans
            out[t.elements[li]["attrs"]["data-req"]] = text_of(t, span)
    return out


def linked_lines(t, rid):
    (ul,) = find(t, "ul", ["req-tests"], within=req_of(t, rid))
    return [text_of(t, i) for i in find(t, "li", within=ul)]


@pytest.mark.verifies("gantry:SR-9")
def test_sample_row_states(tmp_path):
    result = sample_build(tmp_path)
    small = page_tree(result.pages[SMALL])
    states = row_texts(small, "req-state")
    assert len(states) >= 9  # the positive control: the absence below is not vacuous
    assert states == {f"lighthouse:{k}": word for k, word in (
        ("UC-1", "verified"), ("UC-2", "unverified"), ("UC-3", "unverified"), ("SR-1", "verified"),
        ("FR-1", "verified"), ("FR-2", "failing"), ("FR-3", "failing"), ("QA-1", "unverified"),
        ("CON-1", "unverified"))}
    assert find(small, "span", ["req-state"], within=req_of(small, "life:BR-1")) == []
    own = row_texts(page_tree(result.pages[OWN_UNIT]), "req-state")
    expected = {f"orchard:{k}": "results not read" for k in ("UC-1", "SR-1", "FR-2", "QA-1", "CON-1")}
    assert own == {**expected, "orchard:FR-1": "failing"}


@pytest.mark.verifies("gantry:SR-9")
def test_sample_row_notes(tmp_path):
    result = sample_build(tmp_path)
    assert row_texts(page_tree(result.pages[SMALL]), "req-notes") == {
        "lighthouse:UC-1": " · below (needs): 1 verified, 1 unverified",
        "lighthouse:UC-3": " · below (needs): 2 verified",
        "lighthouse:SR-1": " · below (refines): 1 verified"}
    own = row_texts(page_tree(result.pages[OWN_UNIT]), "req-notes")
    assert own["orchard:FR-1"] == " · some results not read"
    assert own["orchard:UC-1"] == " · below (needs): 1 failing, 1 results not read"


@pytest.mark.verifies("gantry:SR-9", "gantry:FR-30")
def test_sample_row_tests_detail(tmp_path):
    t = page_tree(sample_build(tmp_path).pages[SMALL])
    assert linked_lines(t, "lighthouse:FR-3") == [
        "tests.test_lamp_log · test_the_log_survives_a_power_cut · errored · site.lighthouse.verification[1]",
        "lamp.bats · the log survives a power cut · skipped · site.lighthouse.verification[2]",
        "site.lighthouse.verification[1]: run 2026-01-19T08:00:00+00:00, no commit",
        "site.lighthouse.verification[2]: run 2026-01-19T08:05:00 (no zone, read as +00:00), no commit"]
    (button,) = find(t, "button", ["req-tests-more"], within=req_of(t, "lighthouse:FR-3"))
    assert text_of(t, button) == "linked tests"
    assert t.elements[button]["attrs"]["aria-expanded"] == "false"
    assert find(t, "button", ["req-tests-more"], within=req_of(t, "lighthouse:CON-1")) == []


@pytest.mark.verifies("gantry:SR-9")
def test_other_site_row_state(tmp_path):
    leaf = hp.source(b"# A\n\n- [ ] One {issue: Issue-1, satisfies: b:FR-1}\n",
                     hp.node("One", issue="Issue-1", satisfies="b:FR-1"), start=3)
    path = evidence_install(tmp_path, results_xml(("c", "t", "passed", "b:FR-1")),
                            reqs={"a": "- FR-1: f\n", "b": "- FR-1: g\n"}, sites={"a": leaf, "b": ONE_LEAF})
    t = page_tree(build.build_all(load_config(path)).pages["a"])
    assert row_texts(t, "req-state")["b:FR-1"] == "verified"


@pytest.mark.verifies("gantry:FR-30")
def test_commit_and_mtime_run_lines(tmp_path):
    path = evidence_install(tmp_path, results_xml(("c", "t", "passed", "a:FR-1"), commit="abc123", timestamp=None),
                            reqs={"a": "- FR-1: f\n"})
    when = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    os.utime(tmp_path / "a.xml", (when.timestamp(), when.timestamp()))
    t = page_tree(build.build_all(load_config(path)).pages["a"])
    assert linked_lines(t, "a:FR-1")[-1] == (
        "site.a.verification: run 2026-01-02T03:04:05+00:00 (the file's modification time), commit abc123")


def three_sites(tmp_path, key=True):
    """Sites a, b and c, each in the trace with FR-1; a's results file links a:FR-1 and b:FR-1."""
    return evidence_install(tmp_path, results_xml(("c", "t", "passed", "a:FR-1"), ("c", "u", "failed", "b:FR-1")),
                            reqs={"a": "- FR-1: f\n", "b": "- FR-1: g\n", "c": "- FR-1: h\n"}, key=key)


def test_no_evidence_has_no_column(tmp_path):
    result = build.build_all(load_config(three_sites(tmp_path)))
    for name, has in (("a", True), ("b", True), ("c", False)):
        t = page_tree(result.pages[name])
        assert bool(find(t, "span", ["req-state"])) is has, name
        assert bool(find(t, "button", ["req-tests-more"])) is has, name
        assert (result.page_models[name]["verification"] is None) is not has, name
    assert find(page_tree(result.pages["c"]), "li", ["req"])  # c has rows, none with a state


def test_pages_change_only_with_evidence(tmp_path):
    keyed = build.build_all(load_config(three_sites(tmp_path / "k")), now=NOW)
    plain = build.build_all(load_config(three_sites(tmp_path / "p", key=False)), now=NOW)
    pages = {name: (keyed.pages[name].replace(str(tmp_path / "k"), "<root>"),
                    plain.pages[name].replace(str(tmp_path / "p"), "<root>")) for name in "abc"}
    assert pages["c"][0] == pages["c"][1]
    assert pages["a"][0] != pages["a"][1] and pages["b"][0] != pages["b"][1]


def test_tests_detail_toggles(node, tmp_path):
    path = tmp_path / "lighthouse.html"
    path.write_bytes(sample_build(tmp_path).pages[SMALL].encode("utf-8"))

    def state(page, cls, more, rid):
        # A test's own selector, from a constant: the page never builds one.
        (box,) = page.query(f'li.req[data-req="{rid}"] ul.{cls}')
        (button,) = [b for b in page.query(f"button.{more}") if b.attrs["data-value"] == rid]
        return "gone" in box.classes, button.attrs["aria-expanded"]

    with open_page(path) as page:
        # #20's own detail runs in the same session: the shared toggleDetail must not break it.
        for control, cls, more, rid in (("requirement-tests", "req-tests", "req-tests-more", "lighthouse:FR-3"),
                                        ("requirement-detail", "req-detail", "req-more", "lighthouse:SR-1")):
            assert state(page, cls, more, rid) == (True, "false")
            page.drive(control, rid)
            assert state(page, cls, more, rid) == (False, "true")
            page.drive(control, rid)
            assert state(page, cls, more, rid) == (True, "false")
    # jsdom does no layout, so the CSS text: no rule gives .req-tests a display.
    css = re.sub(r"/\*.*?\*/", "", (ROOT / "gantry" / "templates" / "worksite.html").read_bytes().decode("utf-8"),
                 flags=re.S)
    rules = re.findall(r"[^{}]*\.req-tests(?![\w-])[^{}]*\{[^}]*\}", css)
    assert rules
    for rule in rules:
        assert "display" not in rule, rule


# --- Task 5: the trace report panel ----------------------------------------------------------------

TRACE_ORDER = ("unreadable", "malformed", "duplicate", "misplaced", "cycle", "undefined", "undefined_foreign")
MISSING = UNREAD_REASONS["missing"].format(label=v.LABEL)
ORCHARD_ITEM = f"site.orchard.verification: {MISSING}"


def verify_labels():
    return [worksite.VERIFY_LABELS[name] for name in VERIFY_CATEGORIES] + [worksite.UNREAD_LABEL]


def empty(items, label):
    assert items[label] == (f"{label}:", []), label


@pytest.mark.verifies("gantry:SR-6", "gantry:SR-9", "gantry:FR-30")
def test_sample_report_categories(tmp_path):
    result = sample_build(tmp_path)
    t = page_tree(result.pages[SMALL])
    items = report_items(t)
    unserved = "Unserved requirements (not counted: marsh)"
    assert list(items) == ([worksite.TRACE_LABELS[k] for k in TRACE_ORDER] + [unserved, "Untraced open leaves"]
                           + verify_labels())
    labels = worksite.VERIFY_LABELS
    assert items[labels["failing"]] == ("Failing requirements: 2", ["FR-2", "FR-3"])
    assert items[labels["unverified"]] == ("Unverified requirements: 4", ["UC-2", "UC-3", "QA-1", "CON-1"])
    assert items[labels["no_workflow_test"]] == ("Use cases with no workflow test run: 2", ["UC-2", "UC-3"])
    assert items[worksite.UNREAD_LABEL] == ("Results files not read, any site: 1", [ORCHARD_ITEM])
    for name in VERIFY_CATEGORIES[3:]:
        empty(items, labels[name])
        (li,) = [i for i in find(t, "li", ["trace-cat"]) if text_of(t, i).startswith(labels[name] + ":")]
        assert text_of(t, li) == f"{labels[name]}: none"
    own = report_items(page_tree(result.pages[OWN_UNIT]))
    assert own[labels["results_unreadable"]] == ("Unreadable results files: 1", [ORCHARD_ITEM])
    assert own[labels["failing"]] == ("Failing requirements: 1", ["FR-1"])
    empty(own, labels["unverified"])


FIXTURE_REQS = "- UC-1: u {needs: [FR-1]}\n- FR-1: f\n- FR-2: g\n"


def fixture_categories(tmp_path):
    """Site a: two results files, gone.xml missing; a.xml yields one entry of each reader kind and
    one failing test whose only link names no requirement."""
    xml = results_xml(("c", "pass", "passed", "a:FR-1"), ("c", "malformed", "passed", "a:FR-1 FR-2"),
                      ("c", "twice", "passed", "a:FR-1"), ("c", "twice", "passed", "a:UC-1"),
                      ("c", "unlinked", "errored", None), ("c", "renamed", "failed", "a:FR-99"))
    return evidence_install(tmp_path, xml, reqs={"a": FIXTURE_REQS}, key='["a.xml", "gone.xml"]')


@pytest.mark.verifies("gantry:SR-9", "gantry:FR-29", "gantry:FR-30")
def test_fixture_categories(tmp_path, capsys):
    path = fixture_categories(tmp_path)
    result = build.build_all(load_config(path))
    t = page_tree(result.pages["a"])
    items = report_items(t)
    labels, one = worksite.VERIFY_LABELS, "site.a.verification[1]"
    why = WHY["not_in_file"].format(ns="a", rid="a:FR-99")
    assert items[labels["malformed_verifies"]][1] == [f"{one} · c · malformed: {v.NOT_AN_ID.format(piece=quoted('FR-2'))}"]
    assert items[labels["duplicate_test"]][1] == [f"{one} · c · twice: {v.DUPLICATE.format(n=2)}"]
    assert items[labels["unlinked_error"]][1] == [f"{one} · c · unlinked: {v.UNLINKED}"]
    assert items[labels["undefined_verifies"]][1] == [
        f"{one} · c · renamed: {v.UNDEFINED.format(rid='a:FR-99', why=why)}"]
    assert items[labels["results_unreadable"]][1] == [f"site.a.verification[2]: {MISSING}"]
    assert items[labels["failing"]] == ("Failing requirements: 1", [f"c · renamed · failed · {one}"])
    notes = row_texts(t, "req-notes")
    assert sorted(notes) == ["a:FR-1", "a:FR-2", "a:UC-1"]
    for rid, text in notes.items():
        assert v.NOTE_UNLINKED_ONE in text, rid
    assert main(["build", "--config", str(path)]) == 0
    (line,) = trace_lines(capsys.readouterr().out)
    assert line.endswith("failing 1, unverified 0, no_workflow_test 0, results_unreadable 1, malformed_verifies 1, "
                         "duplicate_test 1, unlinked_error 1, undefined_verifies 1")


def test_evidence_without_trace_has_report_panel(tmp_path):
    page = build.build_all(load_config(evidence_only(tmp_path))).pages["v"]
    ids = page_ids(page)
    assert "trace" in ids and "requirements" not in ids  # A5: #20's panel condition stays
    items = report_items(page_tree(page))
    assert list(items)[-len(verify_labels()):] == verify_labels()


def test_no_evidence_has_no_new_categories(tmp_path):
    result = build.build_all(load_config(three_sites(tmp_path)))
    c = report_items(page_tree(result.pages["c"]))
    assert c and set(c) <= set(worksite.TRACE_LABELS.values()) | {"Unserved requirements"}
    assert not set(c) & set(verify_labels())
    assert set(verify_labels()) <= set(report_items(page_tree(result.pages["a"])))  # the control
    lines = {s.name: s.trace_line for s in result.summaries}
    assert ", failing " not in lines["c"] and ", failing " in lines["a"]


@pytest.mark.verifies("gantry:FR-30")
def test_page_names_no_path_host_or_message(tmp_path):
    pages = list(sample_build(tmp_path / "s").pages.values())
    pages.append(build.build_all(load_config(fixture_categories(tmp_path / "f"))).pages["a"])
    for page in pages:
        for text in ("results-pytest.xml", "results-bats.xml", "a.xml", "gone.xml", str(tmp_path), "sample-host",
                     "the lamp stayed dark", "the log was not found", "no stopwatch tonight"):
            assert text not in page, text
        assert path_form_hits(page) == []


# --- Task 6: safety, selection and scale --------------------------------------------------------------


def hostile_install(tmp_path):
    """Site a: every HOSTILE string a linked test's name (classname HOSTILE[3], the file's commit
    HOSTILE[0]), a failed test named HOSTILE[2] whose only link names no requirement, and an
    errored test named HOSTILE[1] with no link."""
    cases = [(HOSTILE[3], name, "passed", "a:FR-1") for name in HOSTILE]
    cases += [("f", HOSTILE[2], "failed", "a:FR-99"), ("u", HOSTILE[1], "errored", None)]
    return evidence_install(tmp_path, results_xml(*cases, commit=HOSTILE[0]), reqs={"a": "- FR-1: f\n"})


def category(t, label):
    """The item texts of the trace report's category `label`."""
    return report_items(t)[label][1]


@pytest.mark.verifies("gantry:QA-5")
def test_hostile_verification_page(tmp_path):
    page = build.build_all(load_config(hostile_install(tmp_path))).pages["a"]
    data = assert_page_safe(page, HOSTILE)
    assert_no_external_resources(page)
    planted = set(_strings(data["verification"]))
    assert set(HOSTILE) <= planted  # every plant reached the data the page draws from
    t = page_tree(page)
    lines = linked_lines(t, "a:FR-1")
    assert len(lines) == len(HOSTILE) + 1
    for name, line in zip(HOSTILE, lines):
        assert line.startswith(f"{HOSTILE[3]} · {name} · passed · "), name
    assert HOSTILE[0] in lines[-1] and lines[-1].endswith(f"commit {HOSTILE[0]}")
    (failing,) = [item for item in category(t, worksite.VERIFY_LABELS["failing"]) if HOSTILE[2] in item]
    assert failing == f"f · {HOSTILE[2]} · failed · site.a.verification"
    (unlinked,) = category(t, worksite.VERIFY_LABELS["unlinked_error"])
    assert unlinked == f"site.a.verification · u · {HOSTILE[1]}: {v.UNLINKED}"
    # NOT_AN_ID's piece is the file's text, ascii() and cut: HOSTILE[0] has no space or comma, so it
    # stays one piece.
    piece = evidence_install(tmp_path / "piece", results_xml(("c", "t", "passed", f"a:FR-1 {HOSTILE[0]}")),
                             reqs={"a": "- FR-1: f\n"})
    page = build.build_all(load_config(piece)).pages["a"]
    assert_page_safe(page, [])
    (malformed,) = category(page_tree(page), worksite.VERIFY_LABELS["malformed_verifies"])
    assert HOSTILE[0] in malformed


@pytest.mark.verifies("gantry:QA-5", "gantry:FR-30")
def test_a_budget_refusal_on_a_hostile_label_is_page_safe(tmp_path, monkeypatch):
    """#241: OVER_RUN names the file that charged the most by its label, and a site's name,
    planted through config, is part of that label. Site a's page draws a's refusal, and the
    matrix lists a's file as not read; both keep the name inert."""
    from gantry.views import rtm
    from test_trace_page import ONE_LEAF, installation

    name = HOSTILE[2]  # no quote: it can be a TOML table key as written
    path = installation(tmp_path, {name: ONE_LEAF, "a": ONE_LEAF}, {"a": "- FR-1: f\n"})
    add_site_key(path, f'"{name}"', 'verification = "h.xml"\n')
    add_site_key(path, "a", 'verification = "a.xml"\n')
    for file, tag in (("h.xml", "h"), ("a.xml", "a")):
        (tmp_path / file).write_bytes(results_xml(*[("c", f"{tag}{n}", "passed", "a:FR-1") for n in range(8)]))
    monkeypatch.setattr(v, "FILE_LIMITS", v.Limits(10, 100_000, 1000))
    monkeypatch.setattr(v, "RUN_LIMITS", v.Limits(10, 100_000, 1000))
    result = build.build_all(load_config(path))
    message = v.OVER_RUN.format(limit=10, unit="tests", label=f"site.{name}.verification")
    assert [e.message for e in result.verification.unread] == [message]
    data = assert_page_safe(result.pages["a"], [name])
    assert message in set(_strings(data))  # the refusal itself reaches a's page, the name inside it
    matrix = rtm.render_rtm(rtm.rtm_model(result), "Built for the test", sample=False)
    data = assert_page_safe(matrix, [name])
    assert rtm.rtm_model(result)["unread"]["labels"] == ["site.a.verification"]  # the matrix lists the label


@pytest.mark.verifies("gantry:QA-5")
def test_hostile_detail_under_harness(node, tmp_path):
    path = tmp_path / "hostile.html"
    path.write_bytes(build.build_all(load_config(hostile_install(tmp_path))).pages["a"].encode("utf-8"))
    with open_page(path) as page:
        assert page.planted_nodes(HOSTILE) == Planted([], [], [])
        page.drive("requirement-tests", "a:FR-1")
        assert page.planted_nodes(HOSTILE) == Planted([], [], [])
        (box,) = page.query('li.req[data-req="a:FR-1"] ul.req-tests')
        assert "gone" not in box.classes
        lines = page.query('li.req[data-req="a:FR-1"] ul.req-tests li')
        assert len(lines) == len(HOSTILE) + 1  # one per test, then the one file's run line
        assert not [e for e in lines if e.text.startswith("u · ")]  # the unlinked test is on no row
        page.drive("requirement", "a:FR-1")
        assert page.planted_nodes(HOSTILE) == Planted([], [], [])
        used = {c for e in page.query("[class]") for c in e.classes}
        assert used - CLASS_TOKENS - STRUCTURAL == set()


@pytest.mark.verifies("gantry:FR-20")
def test_selection_unchanged(node, tmp_path):
    keyed = sample_build(tmp_path / "keyed").pages[SMALL]
    copy = copy_samples(tmp_path / "plain")
    config = copy / "gantry.sample.toml"
    text, n = re.subn(r"(?m)^verification = .*\r?\n", "", config.read_bytes().decode("utf-8"))
    assert n == 2  # lighthouse's and orchard's keys
    config.write_bytes(text.encode("utf-8"))
    plain = build.build_all(load_config(config), samples=copy).pages[SMALL]
    assert keyed != plain
    marks = {}
    for name, page_text in (("keyed", keyed), ("plain", plain)):
        path = tmp_path / f"{name}.html"
        path.write_bytes(page_text.encode("utf-8"))
        with open_page(path) as page:
            found = []
            for rid in ("lighthouse:SR-1", "lighthouse:UC-1", "lighthouse:UC-3"):
                page.drive("requirement", rid)
                # Every marked element by all its attributes: a rail has no data-item, so its position.
                found.append((sorted(tuple(sorted(e.attrs.items())) for e in page.query(MARK_SELECTOR)),
                              lit_counts(page)))
            marks[name] = found
    assert all(sets for sets, _ in marks["keyed"])
    assert marks["keyed"] == marks["plain"]


# --- Task 7: the docs -------------------------------------------------------------------------------

VERIFY_TEXTS = [getattr(worksite, name) for name in (
    "UNREAD_LABEL", "UNREAD_NONE", "VERIFY_ENTRY", "VERIFY_ENTRY_TEST", "CONTRIBUTION", "TESTS_DETAIL", "RUN_LINE",
    "RUN_NO_TIME", "COMMIT", "NO_COMMIT", "NOT_DECIDED")] + list(worksite.VERIFY_LABELS.values()) + [
    zone.strip() for zone in worksite.RUN_ZONES.values() if zone]
STDOUT_FORM_VERIFY = (COUNTS_LINE + COUNTS_LINE_VERIFY).format(
    site="<site>", **dict.fromkeys(CATEGORIES + VERIFY_CATEGORIES, "N"))


def doc_text(rel):
    return (ROOT / rel).read_bytes().decode("utf-8")


def test_doc_states_verification_texts():
    doc = doc_text("docs/worksite-page.md")
    assert [text for text in VERIFY_TEXTS if f"`{text}`" not in doc] == []
    assert f"{TEST_TEXT_MAX} characters" in doc
    assert f"`{STDOUT_FORM_VERIFY}`" in doc
    assert "`requirement-tests`" in doc and "`verification`" in doc


def test_docs_drop_not_shown_claims():
    for rel in ("docs/config.md", "docs/verification.md"):
        assert "no page shows it yet" not in doc_text(rel).lower(), rel
    # Read CHANGELOG.md: a release compiles changelog.d/72.changed.md into it and deletes the file.
    assert "Nothing is shown on a page yet" not in doc_text("CHANGELOG.md")
    assert "builds every page as before" not in doc_text("docs/verification.md")
