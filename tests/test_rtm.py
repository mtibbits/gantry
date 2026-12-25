"""The requirements traceability matrix (#73): what the build keeps for it,
its one model, the page, the CSV and the build's writing of both.

The model tests need no Node; the page-script tests take the `node` fixture.
Sample figures are hand-derived from samples/ (U1 in the issue's plan).
"""

import re
import time
from dataclasses import replace

import pytest

import helpers_portfolio as hp
from gantry import build
from gantry import verification as v
from gantry.build import BuildResult, build_all, write_all
from gantry.config import load_config as load_gantry_config
from gantry.links import leaf_href
from gantry.requirements import parse_id
from gantry.views import rtm
from helpers_config import copy_samples, sample_build
from page_safety import HOSTILE
from sample_roles import HOSTILE_TITLE
from test_build import spy_on
from test_trace_page import installation
from test_verification_state import case, label, site_results


@pytest.fixture
def sample_result(tmp_path):
    return sample_build(tmp_path)


def sample(tmp_path):
    """(result, model) of a samples copy's full build."""
    result = sample_build(tmp_path)
    return result, rtm.rtm_model(result)


# Site a, in the trace: its requirements in file order, deliberately not in D3's order.
A_REQS = ("# A\n\n## Constraints\n\n- CON-1: Works offline.\n\n"
          "## Quality attributes\n\n- QA-1: Fast.\n\n"
          "## Functional requirements\n\n- FR-10: Ten.\n- FR-2: Two.\n- FR-1: One. {refines: SR-1}\n\n"
          "## System requirements\n\n- SR-1: The system.\n\n"
          "## Use cases\n\n- UC-1: A use case. {needs: [FR-1]}\n")
B_REQS = "# B\n\n## Functional requirements\n\n- FR-1: Served from c. {refines: a:SR-1}\n- FR-2: Served by none.\n"
BR_TEXT = "- BR-1: A business requirement whose text no RTM shows.\n"


def _wbs(name, *leaves):
    """An hp.Source from (title, meta) pairs: each an open leaf."""
    lines = []
    for title, meta in leaves:
        inner = ", ".join(f"{k}: {val}" for k, val in meta.items())
        lines.append(f"- [ ] {title}" + (f" {{{inner}}}" if inner else "") + "\n")
    text = (f"# {name}\n\n" + "".join(lines)).encode("utf-8")
    return hp.source(text, *(hp.node(title, **meta) for title, meta in leaves), start=3)


A_WBS = (("Direct", {"issue": "Issue-1", "satisfies": "a:FR-1"}),
         ("Business", {"issue": "Issue-2", "satisfies": "life:BR-1"}),
         ("Undefined", {"issue": "Issue-3", "satisfies": "a:FR-90"}),
         ("Plain", {"issue": "Issue-4"}),
         ("No id", {}))
C_WBS = (("From c", {"issue": "Issue-1", "satisfies": "b:FR-1"}),)
D_WBS = (("In d", {"issue": "Issue-1"}),)


def fx(tmp_path, *, unreadable=None, not_read=(), verification="keep", extra=None, reqs=None):
    """A full build over sites a and b (in the trace) and c and d (outside it).

    `unreadable` deletes that site's requirements file ("portfolio": the
    portfolio file); each site in
    `not_read` gets a WBS.md that is not UTF-8 (devagent's unreadable
    project, as the sample's marsh); `verification` replaces the result's
    value with build_verification over {site: SiteResults}, or None."""
    wbs = {"a": _wbs("A", *A_WBS), "b": _wbs("B", ("In b", {"issue": "Issue-1"})),
           "c": _wbs("C", *C_WBS), "d": _wbs("D", *D_WBS)}
    for name in not_read:
        wbs[name] = hp.source(b"\xff")
    wbs.update(extra or {})
    requirements = reqs if reqs is not None else {"a": A_REQS, "b": B_REQS}
    config_path = installation(tmp_path, wbs, requirements, portfolio=BR_TEXT)
    if unreadable is not None:
        (tmp_path / ("portfolio.md" if unreadable == "portfolio" else f"req-{unreadable}.md")).unlink()
    result = build_all(load_gantry_config(config_path))
    if verification is None:
        result = replace(result, verification=None, verification_error="boom")
    elif verification != "keep":
        result = replace(result, verification=v.build_verification(result.catalog, verification, result.sites))
    return result


def rows(model, kind="requirement"):
    return [r for section in model["sections"] for r in section["rows"] if r["kind"] == kind]


def row(model, rid):
    found = [r for r in rows(model) if r["id"] == rid]
    assert len(found) == 1, rid
    return found[0]


def section(model, site):
    found = [s for s in model["sections"] if s["site"] == site]
    assert len(found) == 1, site
    return found[0]


def strings(obj):
    """Every string the model holds, keys included; asserts the model's types (D2)."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for key, value in obj.items():
            assert isinstance(key, str)
            yield key
            yield from strings(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from strings(value)
    else:
        assert obj is None or isinstance(obj, (bool, int)), type(obj)


def holds(model, needle):
    assert isinstance(needle, str) and needle
    return any(needle in s for s in strings(model))


# --- Task 1: what the build keeps (D1) ----------------------------------------


def test_build_keeps_what_the_rtm_reads(sample_result):
    result = sample_result
    br = result.catalog.br_namespace
    assert br
    assert len([k for k in result.catalog.requirements if not k.startswith(br + ":")]) == 15
    assert result.sites_not_read == ("marsh",)
    assert list(result.traces) == list(result.inputs)
    assert len(result.traces) == 4
    assert list(result.traces) == [s.name for s in result.sites if s.name in result.traces]
    for trace in result.traces.values():
        assert trace.report.unserved_scope == "installation"
        assert trace.report.sites_not_read == result.sites_not_read
    bare = BuildResult(*[None] * 8)
    assert bare.catalog is None
    assert bare.traces == {}
    assert bare.sites_not_read == ()
    assert bare.rtm_error is None


def test_one_trace_call_per_read_site(tmp_path, monkeypatch):
    calls = spy_on(monkeypatch, build, "build_site_trace")
    copy = copy_samples(tmp_path)
    config = load_gantry_config(copy / "gantry.sample.toml")
    result, _, _ = write_all(build_all(config, samples=copy))
    assert len(calls) == len(result.inputs)


# --- Task 2: the model (D2 to D11) ---------------------------------------------


@pytest.mark.verifies("gantry:SR-5")
def test_every_sample_requirement_has_one_row(tmp_path):
    """AC 1."""
    result, model = sample(tmp_path)
    ids = [r["id"] for r in rows(model)]
    expected = []
    for name, rs in result.catalog.sets.items():
        if not result.catalog.in_trace(name):
            continue
        reqs = [r for r in rs.requirements.values() if r.layer != "BR"]
        reqs.sort(key=lambda r: (("BR", "BRule", "UC", "SR", "FR", "QA", "EI", "CON").index(r.layer), r.id.number))
        expected += [str(r.id) for r in reqs]
    assert ids == expected
    assert len(ids) == 15 and len(set(ids)) == 15
    list(strings(model))  # the model is plain data


def test_rows_order_by_layer_then_number(tmp_path):
    model = rtm.rtm_model(fx(tmp_path))
    assert [r["id"] for r in section(model, "a")["rows"]] == [
        "a:UC-1", "a:SR-1", "a:FR-1", "a:FR-2", "a:FR-10", "a:QA-1", "a:CON-1"]


def test_links_between_requirements(tmp_path):
    model = rtm.rtm_model(fx(tmp_path))
    assert row(model, "a:FR-1")["needed_by"] == ["a:UC-1"]
    assert row(model, "a:FR-1")["refines"] == ["a:SR-1"]
    assert row(model, "a:SR-1")["refined_by"] == ["a:FR-1", "b:FR-1"]


@pytest.mark.verifies("gantry:SR-5")
def test_serving_leaves_match_the_trace(tmp_path):
    """AC 1, U5: the RTM counts what the worksite page counts (#21)."""
    result, model = sample(tmp_path)
    indirect = 0
    checked = 0
    for name, trace in result.traces.items():
        if not trace.in_trace:
            continue
        for key in result.catalog.sets[name].requirements:
            expected = [(name, s.leaf, s.how) for s in trace.serving.get(key, ())]
            for f in trace.foreign:
                expected += [(f.site, f.key, how) for k, how in f.serves if k == key]
            got = [(leaf["site"], leaf["key"], leaf["how"]) for leaf in row(model, key)["leaves"]]
            assert got == expected, key
            indirect += sum(1 for _, _, how in got if how == "indirect")
            checked += 1
    assert checked == 15
    assert [(leaf["site"], leaf["key"]) for leaf in row(model, "lighthouse:FR-2")["leaves"]] == [("quarry", "Issue-3")]
    assert indirect >= 1


@pytest.mark.verifies("gantry:SR-5")
def test_gap_rows_equal_the_report(tmp_path):
    """U5."""
    result, model = sample(tmp_path)
    total = 0
    for name, trace in result.traces.items():
        if not trace.in_trace:
            continue
        gaps = tuple(r["id"] for r in section(model, name)["rows"] if r["served"] in ("unserved", "unknown"))
        assert gaps == trace.report.unserved
        total += len(gaps)
    assert total == 6


def test_served_words(tmp_path):
    """AC 2."""
    model = rtm.rtm_model(fx(tmp_path / "all"))
    assert model["served_head"] == "Served"
    gap = row(model, "b:FR-2")
    assert (gap["served"], gap["served_text"], gap["unserved"]) == ("unserved", rtm.UNSERVED, True)

    model = rtm.rtm_model(fx(tmp_path / "c", not_read=("c",)))
    assert model["served_head"] == "Served (not counted: c)"
    gap = row(model, "b:FR-2")
    assert (gap["served"], gap["served_text"], gap["unserved"]) == ("unknown", "unknown: c not read", True)
    assert row(model, "a:FR-1")["served"] == "served"  # not read, but a leaf serves it
    constraint = row(model, "a:CON-1")
    assert (constraint["served_text"], constraint["unserved"]) == (rtm.CONSTRAINT, False)

    model = rtm.rtm_model(fx(tmp_path / "cd", not_read=("c", "d")))
    assert row(model, "b:FR-2")["served_text"] == "unknown: c, d not read"
    assert len(section(model, "a")["rows"]) == 7 and len(section(model, "b")["rows"]) == 2

    model = rtm.rtm_model(fx(tmp_path / "again"))
    served = row(model, "b:FR-1")
    assert served["served"] == "served"
    assert [(leaf["site"], leaf["key"]) for leaf in served["leaves"]] == [("c", "Issue-1")]


def test_reader_entries_and_an_empty_file_are_said(tmp_path):
    """Red-team: a line the reader refused, or a file with no requirement, never leaves a bare section."""
    model = rtm.rtm_model(fx(tmp_path / "clean"))
    assert [section(model, s)["reported"] for s in ("a", "b")] == [None, None]
    reqs = {"a": A_REQS + "- XX-4: Not a layer.\n- UC-1: Again.\n", "b": "# B\n"}
    result = fx(tmp_path / "bad", reqs=reqs)
    model = rtm.rtm_model(result)
    a = section(model, "a")
    n = sum(1 for e in result.catalog.sets["a"].report if e.kind != "unreadable")
    assert n >= 2
    assert a["reported"] == {"text": rtm.REPORTED.format(count=f"{n} report entries"), "href": "sites/a.html"}
    assert a["not_read"] is None and len(a["rows"]) == 7
    b = section(model, "b")
    assert (b["rows"], b["not_read"], b["reported"]) == ([], rtm.NONE_READ, None)
    page = rtm.render_rtm(model, STAMP, sample=False)
    assert f'<a href="sites/a.html">{rtm.esc(rtm.REPORTED.format(count=f"{n} report entries"))}</a>' in page
    assert rtm.esc(rtm.NONE_READ) in page
    unbuilt = rtm.rtm_model(replace(result, pages={k: p for k, p in result.pages.items() if k != "a"}))
    assert section(unbuilt, "a")["reported"] == {"text": rtm.REPORTED_PAGE.format(count=f"{n} report entries"),
                                                 "href": None}


@pytest.mark.verifies("gantry:SR-6")
def test_unreadable_requirements_site_is_listed(tmp_path):
    """AC 2."""
    model = rtm.rtm_model(fx(tmp_path, unreadable="b"))
    b = section(model, "b")
    assert b["rows"] == []
    assert b["not_read"].startswith("requirements file not read: ")
    assert b["not_read"].endswith("does not exist")
    path = str(tmp_path / "req-b.md")
    assert not holds(model, path)
    assert not holds(model, str(tmp_path))


@pytest.mark.verifies("gantry:SR-9")
def test_states_are_the_builds(tmp_path):
    """AC 1."""
    result, model = sample(tmp_path)
    seen = set()
    for r in rows(model):
        state = result.verification.requirements[r["id"]]
        assert r["state"] == state.state
        assert r["state_word"] == v.STATE_WORDS[state.state]
        assert r["notes"] == list(state.notes)
        assert r["below"] == (state.contributions.text if state.contributions else "")
        seen.add(r["state"])
    assert seen == set(v.STATES)


@pytest.mark.verifies("gantry:SR-6")
def test_not_decided_fails_closed(tmp_path):
    result = sample_build(tmp_path)
    model = rtm.rtm_model(replace(result, verification=None, verification_error="boom"))
    assert model["decided"] is False
    for r in rows(model):
        assert (r["state"], r["state_word"], r["tests"], r["notes"], r["below"]) == (
            "not_decided", rtm.NOT_DECIDED, [], [], "")
    assert model["unread"] == {"labels": [], "text": rtm.NOT_DECIDED_LINE.format(reason="boom")}
    assert rows(model, "failing_undefined") == [] and rows(model, "unlinked") == []
    words = [i for leaf in model["leaves"] for i in leaf["ids"] if i["state"] is not None]
    assert words and all((i["state"], i["word"]) == ("not_decided", rtm.NOT_DECIDED) for i in words)
    assert rtm.rtm_model(replace(result, verification=None, verification_error=None))["unread"]["text"] == (
        rtm.NOT_DECIDED_LINE.format(reason="not run"))

    dropped = "lighthouse:FR-2"
    kept = {k: s for k, s in result.verification.requirements.items() if k != dropped}
    model = rtm.rtm_model(replace(result, verification=result.verification._replace(requirements=kept)))
    assert model["decided"] is True
    assert row(model, dropped)["state"] == "not_decided"
    assert row(model, dropped)["tests"] == []
    assert row(model, "lighthouse:FR-1")["state"] == "verified"
    named = [i for leaf in model["leaves"] for i in leaf["ids"] if i["id"] == dropped]
    assert named and all((i["state"], i["word"]) == ("not_decided", rtm.NOT_DECIDED) for i in named)


@pytest.mark.verifies("gantry:SR-9", "gantry:FR-30")
def test_tests_show_label_and_run_facts(tmp_path):
    """AC 1."""
    _, model = sample(tmp_path)
    test = row(model, "lighthouse:FR-1")["tests"][0]
    assert test["file"] == "site.lighthouse.verification[1]"
    assert test["outcome"] == "passed"
    assert test["time"] == "2026-01-19T08:00:00+00:00"
    assert test["commit"] == ""
    assert row(model, "lighthouse:SR-1")["tests"][0]["time"] == "2026-01-19T08:05:00 (no zone)"
    files = [t["file"] for r in rows(model) for t in r["tests"]]
    assert files and all(re.fullmatch(r"site\.[^.]+\.verification(\[\d+\])?", f) for f in files)
    assert not holds(model, str(tmp_path))


def _named(tmp_path, *names, classname="c"):
    """fx with site a's results holding one passed test per name, all naming a:FR-1."""
    cases = [case(label("a"), name, "passed", "a:FR-1", classname=classname) for name in names]
    return rtm.rtm_model(fx(tmp_path, verification={"a": site_results("a", *cases)}))


def test_names_are_cut(tmp_path):
    whole, over, long = "n" * 200, "o" * 201, "p" * 5000
    model = _named(tmp_path / "names", whole, over, long, HOSTILE[6])
    names = [t["name"] for t in row(model, "a:FR-1")["tests"]]
    assert names == [whole, "o" * 200 + "...", "p" * 200 + "...", HOSTILE[6]]
    assert not holds(model, over) and not holds(model, long)
    model = _named(tmp_path / "classes", "t", classname=long)
    assert row(model, "a:FR-1")["tests"][0]["classname"] == "p" * 200 + "..."
    assert not holds(model, long)
    assert rtm.shown_name(whole) == whole


def _failing_fx(tmp_path, **kw):
    c_cases = [case(label("c"), f"t{n}", "failed", "a:FR-90") for n in range(150)]
    c_cases.append(case(label("c"), "business", "errored", "life:BR-1"))
    a_cases = [case(label("a"), "fails", "failed", "a:FR-90"), case(label("a"), "passes", "passed", "a:FR-90")]
    return fx(tmp_path, verification={"a": site_results("a", *a_cases), "c": site_results("c", *c_cases)}, **kw)


@pytest.mark.verifies("gantry:SR-9")
def test_a_listed_test_with_no_id_is_drawn(tmp_path):
    """#241 D6: a failed test whose link was not read whole is listed with no ID: its row has an
    empty ID cell, and the CSV counts it."""
    mistyped = case(label("a"), "mistyped", "failed", unread_link=True)
    model = rtm.rtm_model(fx(tmp_path, verification={"a": site_results("a", mistyped)}))
    (only,) = rows(model, "failing_undefined")
    assert (only["ids"], only["tests"][0]["name"], only["state"]) == ([], "mistyped", "failing")
    assert model["failing_undefined"] == 1
    records = parsed(rtm.rtm_csv(model))[1:]
    assert records and all(rec[11] == "1" for rec in records)


@pytest.mark.verifies("gantry:SR-9")
def test_failing_undefined_is_drawn(tmp_path):
    model = rtm.rtm_model(_failing_fx(tmp_path))
    c, a = section(model, "c"), section(model, "a")
    assert [r["kind"] for r in c["rows"]] == ["failing_undefined"] * 151
    assert [r["kind"] for r in a["rows"]] == ["requirement"] * 7 + ["failing_undefined"]
    failures = rows(model, "failing_undefined")
    assert all(r["state"] == "failing" and r["text"] == rtm.FAILING_UNDEFINED for r in failures)
    assert a["rows"][-1]["ids"] == ["a:FR-90"]
    assert a["rows"][-1]["tests"][0]["name"] == "fails"
    assert c["rows"][-1]["ids"] == ["life:BR-1"]
    assert model["failing_undefined"] == 152
    failing = [r for s in model["sections"] for r in s["rows"] if r["state"] == "failing"]
    assert len(failing) == len([r for r in rows(model) if r["state"] == "failing"]) + 152
    assert not any(t["name"] == "passes" for r in failures for t in r["tests"])
    assert [s["site"] for s in model["sections"]] == ["a", "b", "c"]


def test_row_less_site_draws_its_failures(tmp_path):
    """Every failing outcome has a destination (register project Issue-72)."""
    unlinked = case(label("c"), "collection", "errored")
    model = rtm.rtm_model(fx(tmp_path / "c", verification={"c": site_results("c", unlinked)}))
    c = section(model, "c")
    assert [(r["kind"], r["state"], r["text"]) for r in c["rows"]] == [
        ("unlinked", "failing", v.NOTE_UNLINKED_ONE)]

    unlinked = case(label("b"), "collection", "errored")
    model = rtm.rtm_model(fx(tmp_path / "b", unreadable="b", verification={"b": site_results("b", unlinked)}))
    b = section(model, "b")
    assert b["not_read"]
    assert [(r["kind"], r["state"]) for r in b["rows"]] == [("unlinked", "failing")]


def test_leaf_table(tmp_path):
    """AC 1."""
    result, model = sample(tmp_path)
    by_site = {}
    for leaf in model["leaves"]:
        by_site.setdefault(leaf["site"], []).append(leaf)
    hostile = [leaf for leaf in model["leaves"] if leaf["title"] == HOSTILE_TITLE]
    assert hostile and all(leaf["untraced"] for leaf in hostile)
    for name, trace in result.traces.items():
        got = tuple(leaf["key"] for leaf in by_site.get(name, ()) if leaf["untraced"])
        assert got == (trace.report.untraced or ())
    assert len([leaf for leaf in by_site["orchard"] if leaf["untraced"]]) == 6
    assert len([leaf for leaf in by_site["lighthouse"] if leaf["untraced"]]) == 3
    quarry = [i for leaf in by_site["quarry"] for i in leaf["ids"] if i["id"] == "lighthouse:FR-2"]
    assert quarry == [{"id": "lighthouse:FR-2", "state": "failing", "word": "failing"}]
    business = [i for leaf in model["leaves"] for i in leaf["ids"] if i["id"] == "life:BR-1"]
    assert business and all((i["state"], i["word"]) == (None, None) for i in business)
    undefined = [i for leaf in model["leaves"] for i in leaf["ids"] if i["id"] == "lighthouse:FR-90"]
    assert undefined == [{"id": "lighthouse:FR-90", "state": None, "word": rtm.NO_REQUIREMENT}]
    assert model["leaf_note"] == rtm.LEAVES_NOT_READ.format(sites="marsh")


def test_leaf_id_in_an_unread_file_says_so(tmp_path):
    """Final review: an ID whose file was not read is not worded as a mistyped ID."""
    def ids(model, site, issue):
        (leaf,) = [leaf for leaf in model["leaves"] if (leaf["site"], leaf["issue"]) == (site, issue)]
        return leaf["ids"]
    model = rtm.rtm_model(fx(tmp_path / "b", unreadable="b"))
    assert ids(model, "c", "Issue-1") == [{"id": "b:FR-1", "state": None, "word": rtm.FILE_NOT_READ}]
    assert ids(model, "a", "Issue-3") == [{"id": "a:FR-90", "state": None, "word": rtm.NO_REQUIREMENT}]
    model = rtm.rtm_model(fx(tmp_path / "p", unreadable="portfolio"))
    assert ids(model, "a", "Issue-2") == [{"id": "life:BR-1", "state": None, "word": rtm.FILE_NOT_READ}]


def test_untraced_leaf_always_reads_untraced(tmp_path):
    """D10: an untraced leaf's row reads untraced, even when it names IDs that name nothing."""
    _, model = sample(tmp_path)
    untraced = [leaf for leaf in model["leaves"] if leaf["untraced"]]
    assert any(leaf["ids"] for leaf in untraced)
    for leaf in untraced:
        cell = rtm._leaf_row_html(leaf).rsplit("<td>", 1)[1]
        assert re.search(r"(^|<li>)untraced(</li>|</td>)", cell), cell


def test_business_requirement_text_is_never_held(tmp_path):
    result, model = sample(tmp_path)
    text = result.catalog.requirements["life:BR-1"].text
    assert not holds(model, text)
    model = rtm.rtm_model(fx(tmp_path))
    assert not holds(model, "whose text no RTM shows")


def test_leaf_links_only_to_built_sites(tmp_path):
    result = fx(tmp_path)
    model = rtm.rtm_model(replace(result, pages={"a": result.pages["a"]}))
    a_leaves = [leaf for r in rows(model) for leaf in r["leaves"] if leaf["site"] == "a"]
    c_leaves = [leaf for r in rows(model) for leaf in r["leaves"] if leaf["site"] == "c"]
    assert a_leaves and c_leaves
    assert all(leaf["href"] == leaf_href("a", leaf["key"], from_top=True) for leaf in a_leaves)
    assert all(leaf["href"] is None for leaf in c_leaves)
    table_a = [leaf for leaf in model["leaves"] if leaf["site"] == "a"]
    table_c = [leaf for leaf in model["leaves"] if leaf["site"] == "c"]
    assert table_a and table_c
    assert all(leaf["href"] == leaf_href("a", leaf["key"], from_top=True) for leaf in table_a)
    assert all(leaf["href"] is None for leaf in table_c)


@pytest.mark.verifies("gantry:SR-6", "gantry:FR-30")
def test_unread_results(tmp_path):
    _, model = sample(tmp_path / "sample")
    assert model["unread"] == {"labels": ["site.orchard.verification"], "text": None}
    assert model["unread_count"] == 1
    model = rtm.rtm_model(fx(tmp_path / "read", verification={"a": site_results("a")}))
    assert model["unread"] == {"labels": [], "text": rtm.UNREAD_NONE}
    model = rtm.rtm_model(fx(tmp_path / "none"))
    assert model["unread"] == {"labels": [], "text": rtm.NO_RESULTS}
    assert model["unread_count"] == 0


def test_no_in_trace_site(tmp_path):
    model = rtm.rtm_model(fx(tmp_path, reqs={}))
    assert model["sections"] == []
    assert model["empty"] == rtm.NO_REQUIREMENTS
    assert any(leaf["site"] == "c" for leaf in model["leaves"])
    assert model["served_head"] == "Served"


def test_model_needs_a_catalog(tmp_path):
    """D2: a result not made by build_all is not an RTM."""
    with pytest.raises(ValueError):
        rtm.rtm_model(BuildResult(*[None] * 8))


# --- Task 3: the page and its filters (D13) ------------------------------------

from gantry.model import SiteData  # noqa: E402
from gantry.requirements import ReportEntry  # noqa: E402
from gantry.trace import build_installation_trace, build_site_trace  # noqa: E402
from page_safety import assert_no_external_resources, assert_page_safe  # noqa: E402
from page_script.harness import Planted, open_page  # noqa: E402
from test_trace_page import ONE_LEAF, hostile_leaf  # noqa: E402
from test_worksite_page import find, tree  # noqa: E402

STAMP = "Built for the test"
BAD_SITE = HOSTILE[3]  # a site name outside the token grammar: never read, so it lists as not read


def page_of(result):
    return rtm.render_rtm(rtm.rtm_model(result), STAMP, sample=False)


def hostile(tmp_path):
    """(decided result, planted for it, not-decided result, planted for it): a HOSTILE value
    in every slot the page fills with text Gantry did not write. Requirement text is planted on
    disk; the leaves, the unreadable reason and the results are planted in memory."""
    h = HOSTILE
    lines = "".join(f"- FR-{i + 1}: {text}\n" for i, text in enumerate(h))
    reqs = {"alpha": "# R\n\n## Functional requirements\n\n" + lines, "beta": "# B\n\n- FR-1: x.\n"}
    config_path = installation(tmp_path, {"alpha": ONE_LEAF, "beta": ONE_LEAF, BAD_SITE: hp.source(b"\xff")}, reqs)
    (tmp_path / "req-beta.md").unlink()
    result = build_all(load_gantry_config(config_path))
    catalog = result.catalog
    kept = [r for r in catalog.requirements.values() if r.text in h]
    assert len(kept) >= 8, [r.text for r in catalog.requirements.values()]
    first = str(kept[0].id)
    beta = catalog.sets["beta"]
    assert [e.kind for e in beta.report] == ["unreadable"]
    beta = replace(beta, report=[ReportEntry(e.source, e.line, e.kind, h[4]) for e in beta.report])
    catalog = replace(catalog, sets={**catalog.sets, "beta": beta})
    leaf = replace(hostile_leaf(h[1], h[2], 1, title=h[0], satisfies=first), state=h[9])
    data = result.inputs["alpha"].data
    inputs = {**result.inputs, "alpha": replace(result.inputs["alpha"], data=SiteData(
        (leaf,), (), (), (), data.report, data.schema_models))}
    traces = {name: build_site_trace(name, i.data.leaves, catalog) for name, i in inputs.items()}
    traces = build_installation_trace(result.sites, inputs, traces, {BAD_SITE: "not read"}, catalog)
    run = v.RunFacts(label("alpha"), True, "2026-01-19T08:00:00+00:00", "timestamp", h[8])
    tests = v.SiteResults("alpha", (case(label("alpha"), h[6], "passed", first, classname=h[7]),), (run,), ())
    failing = site_results(BAD_SITE, case(label(BAD_SITE), "fails", "failed", "alpha:FR-900"))
    verification = v.build_verification(catalog, {"alpha": tests, BAD_SITE: failing}, result.sites)
    decided = replace(result, catalog=catalog, inputs=inputs, traces=traces, pages={"alpha": "x"},
                      verification=verification)
    assert decided.sites_not_read == (BAD_SITE,)
    common = [r.text for r in kept] + [h[0], h[1], h[2], h[9], BAD_SITE, h[4]]
    not_decided = replace(decided, verification=None, verification_error=h[10])
    return decided, common + [h[7], h[6], h[8]], not_decided, common + [h[10]]


# Every slot of rtm.py's format strings and rtm.html's template, and what fills it: "gantry" for
# text Gantry writes itself, else the planted sink that covers it in hostile().
SINKS = {
    "NOT_BUILT.reason": "gantry",  # a render_reason or why_not_written clause, naming no path
    "UNKNOWN.sites": "site name",
    "NOT_DECIDED_LINE.reason": "verification_error",
    "REQUIREMENTS_NOT_READ.reason": "unreadable reason",
    "LEAVES_NOT_READ.sites": "site name",
    "REPORTED.count": "gantry",  # "1 report entry" or "N report entries"
    "REPORTED_PAGE.count": "gantry",
    "{{NAV_CSS}}": "gantry",
    "{{STAMP}}": "gantry",
    "{{TITLE}}": "gantry",
    "{{BODY}}": "every sink",
    "{{DATA}}": "every sink",
    "{{PAGE_JS}}": "gantry",
}
PLANTED_SINKS = {"requirement text", "leaf title", "issue id", "raw leaf state", "leaf key", "site name",
                 "unreadable reason", "test classname", "test name", "commit", "verification_error"}


def test_sink_list_is_derived():
    from gantry.render import PLACEHOLDER_RE, asset

    found = set()
    for name in dir(rtm):
        value = getattr(rtm, name)
        if name.isupper() and isinstance(value, str):
            found |= {f"{name}.{slot}" for slot in re.findall(r"\{([a-z_]+)\}", value)}
    found |= {"{{" + slot + "}}" for slot in PLACEHOLDER_RE.findall(asset("templates/rtm.html"))}
    assert found == set(SINKS)
    assert {s for s in SINKS.values() if s not in ("gantry", "every sink")} <= PLANTED_SINKS


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("which", ["decided", "not decided"])
def test_page_is_safe_with_hostile_values(tmp_path, which):
    """AC 4."""
    decided, planted, not_decided, planted_nd = hostile(tmp_path)
    result, planted = (decided, planted) if which == "decided" else (not_decided, planted_nd)
    page = page_of(result)
    assert_page_safe(page, planted)
    assert_no_external_resources(page)


@pytest.mark.parametrize("which", ["decided", "not decided"])
def test_planted_nodes_is_empty(tmp_path, which, node):
    """AC 4."""
    decided, planted, not_decided, planted_nd = hostile(tmp_path / "x")
    result, planted = (decided, planted) if which == "decided" else (not_decided, planted_nd)
    path = tmp_path / "rtm.html"
    path.write_bytes(page_of(result).encode("utf-8"))
    options = [""] + [s["site"] for s in rtm.rtm_model(result)["sites"]]
    assert ("alpha" in options) and ((BAD_SITE in options) == (which == "decided"))
    with open_page(path) as page:
        assert page.planted_nodes(planted) == Planted([], [], [])
        for value in options:
            page.drive("site", value)
            assert page.planted_nodes(planted) == Planted([], [], [])


def test_names_are_cut_on_the_page(tmp_path):
    long = "p" * 5000
    cases = [case(label("a"), long, "passed", "a:FR-1")]
    page = page_of(fx(tmp_path, verification={"a": site_results("a", *cases)}))
    assert long not in page
    assert "p" * 200 + "..." in page


def odd_fx(tmp_path):
    """Site constructor in the trace; __proto__ (outside the token grammar) not read, with a failing test."""
    reqs = {"constructor": "# C\n\n## Functional requirements\n\n- FR-1: x.\n- FR-2: y.\n"}
    wbs = {"constructor": _wbs("C", ("One", {"issue": "Issue-1", "satisfies": "constructor:FR-1"})),
           "__proto__": hp.source(b"\xff")}
    result = build_all(load_gantry_config(installation(tmp_path, wbs, reqs)))
    failing = site_results("__proto__", case(label("__proto__"), "fails", "failed", "constructor:FR-90"))
    return replace(result, verification=v.build_verification(result.catalog, {"__proto__": failing},
                                                             result.sites))


def script_off(page):
    """The page with its #gantry-page script cut out: what a reader without scripts gets."""
    cut = re.sub(r'<script id="gantry-page">.*?</script>', "", page, flags=re.S)
    assert cut != page
    return cut


def row_attrs(page):
    """[(table, data-site, data-state, classes)] of every row a filter acts on, from the page itself."""
    t = tree(page)
    leaf_table = find(t, "table", ["leaf-table"])
    out = []
    for i in find(t, "tr"):
        el = t.elements[i]
        if "data-site" not in el["attrs"]:
            continue
        table = "leaf" if any(leaf_table[0] == a for a in _ancestors(t, i)) else "req"
        out.append((table, el["attrs"]["data-site"], el["attrs"].get("data-state"), set(el["classes"])))
    return out


def _ancestors(t, i):
    found = []
    while (i := t.elements[i]["parent"]) is not None:
        found.append(i)
    return found


def test_every_row_is_present_without_the_script(tmp_path):
    """AC 3."""
    result, model = sample(tmp_path)
    page = script_off(rtm.render_rtm(model, STAMP, sample=False))
    got = row_attrs(page)
    assert len([r for r in got if r[0] == "req"]) == sum(len(s["rows"]) for s in model["sections"])
    assert len([r for r in got if r[0] == "leaf"]) == len(model["leaves"])
    assert not any("gone" in r[3] for r in got)
    t = tree(page)
    controls = [el for el in t.elements if "data-control" in el["attrs"]]
    assert len(controls) == 1 + len(rtm.FILTERS) + len(rtm.LEAF_FILTERS)
    assert all("gone" in el["classes"] for el in controls)


def _expected(rows_, table, site, value):
    def picked(r):
        if r[0] != table or (site and r[1] != site):
            return False
        if value == "all":
            return True
        if value in ("unserved", "untraced"):
            return value in r[3]
        return r[2] == value
    return [r for r in rows_ if picked(r)]


def _shown_rows(page):
    """The rows without class gone, as row_attrs gives them, in a driven page."""
    out = []
    for table, selector in (("req", "section[data-site] tr[data-site]"), ("leaf", "table.leaf-table tr[data-site]")):
        for el in page.query(selector):
            if "gone" not in el.classes and not _hidden_section(page, el, table):
                out.append((table, el.attrs["data-site"], el.attrs.get("data-state"), set(el.classes)))
    return out


def _hidden_section(page, el, table):
    if table != "req":
        return False
    gone = {s.attrs["data-site"] for s in page.query("section[data-site]") if "gone" in s.classes}
    return el.attrs["data-site"] in gone


def _pressed(page, control):
    return [b.attrs["data-value"] for b in page.query(f'button[data-control="{control}"]')
            if b.attrs.get("aria-pressed") == "true"]


@pytest.mark.parametrize("which", ["sample", "odd"])
def test_filter_counts_match_the_rows(tmp_path, which, node):
    """AC 3."""
    if which == "sample":
        result, model = sample(tmp_path / "s")
    else:
        result = odd_fx(tmp_path / "o")
        model = rtm.rtm_model(result)
    page_text = rtm.render_rtm(model, STAMP, sample=False)
    all_rows = row_attrs(script_off(page_text))
    path = tmp_path / "rtm.html"
    path.write_bytes(page_text.encode("utf-8"))
    t = tree(page_text)
    (select,) = [i for i in find(t, "select") if t.elements[i]["attrs"].get("data-control") == "site"]
    options = [(t.elements[i]["attrs"]["value"], "".join(t.elements[i]["text"])) for i in find(t, "option")]
    sites_with = [s.name for s in result.sites if s.name in {r[1] for r in all_rows}]
    assert options == [("", rtm.ALL_SITES)] + [(name, name if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name)
                                                 else ascii(name)[1:-1]) for name in sites_with]
    if which == "odd":
        assert sites_with == ["constructor", "__proto__"]
    shown_any = {}
    with open_page(path) as page:
        for site, _ in options:
            page.drive("site", site)
            for control, values, table in (("req-filter", rtm.FILTERS, "req"), ("leaf-filter", rtm.LEAF_FILTERS,
                                                                                    "leaf")):
                other = "leaf-filter" if control == "req-filter" else "req-filter"
                kept = _pressed(page, other)
                for value, _ in values:
                    page.drive(control, value)
                    want = _expected(all_rows, table, site, value)
                    got = [r for r in _shown_rows(page) if r[0] == table]
                    assert got == want, (site, control, value)
                    (button,) = [b for b in page.query(f'button[data-control="{control}"]')
                                 if b.attrs["data-value"] == value]
                    counts = [c for c in page.query(f'button[data-control="{control}"] span.count')]
                    index = [b.attrs["data-value"] for b in page.query(f'button[data-control="{control}"]')]
                    assert counts[index.index(value)].text == str(len(want)), (site, control, value)
                    assert _pressed(page, control) == [value]
                    assert _pressed(page, other) == kept
                    if site == "":
                        shown_any[value] = len(want)
    if which == "sample":
        for value in ("unserved", "unverified", "failing", "results_not_read", "untraced"):
            assert shown_any[value] >= 1, value  # AC 1


def test_restored_site_choice_filters_at_load(tmp_path, node):
    """Final review: a site the browser restores into the select (Back) filters the page."""
    result, model = sample(tmp_path)
    text = rtm.render_rtm(model, STAMP, sample=False)
    all_rows = row_attrs(script_off(text))
    site = "lighthouse"
    option = f'<option value="{site}">'
    assert text.count(option) == 1
    path = tmp_path / "rtm.html"
    path.write_bytes(text.replace(option, f'<option value="{site}" selected>').encode("utf-8"))
    with open_page(path) as page:
        for table, control in (("req", "req-filter"), ("leaf", "leaf-filter")):
            want = _expected(all_rows, table, site, "all")
            assert [r for r in _shown_rows(page) if r[0] == table] == want
            (count, *_) = page.query(f'button[data-control="{control}"] span.count')
            assert count.text == str(len(want))
    assert len(want) < len(_expected(all_rows, "leaf", "", "all"))


def test_controls_take_the_palette_and_ids_stay_whole(tmp_path):
    """Review: a native button face stays light in the dark scheme (counts read 2.2:1), and an ID
    in Needed by, Refines or Refined by broke at its hyphen."""
    from gantry.render import asset
    sheet = re.sub(r"\s+", " ", asset("templates/rtm.html"))
    assert "color-scheme: light dark;" in sheet
    assert ("button, select { font: inherit; color: var(--ink); background: var(--sheet); "
            "border: 1px solid var(--rule);") in sheet
    assert ".id { white-space: nowrap; }" in sheet
    _, model = sample(tmp_path)
    row = next(r for s in model["sections"] for r in s["rows"] if r["needed_by"] and r["refines"])
    html = rtm._row_html(row)
    for rid in row["needed_by"] + row["refines"]:
        assert f'<span class="id">{rid}</span>' in html


def test_filtering_changes_no_data(tmp_path, node):
    _, model = sample(tmp_path)
    text = rtm.render_rtm(model, STAMP, sample=False)
    path = tmp_path / "rtm.html"
    path.write_bytes(text.encode("utf-8"))
    with open_page(path) as page:
        (data,) = page.query("#gantry-data")
        before = (data.text, len(page.query("section[data-site] tr[data-site]")),
                  len(page.query("table.leaf-table tr[data-site]")))
        for site in [""] + [s["site"] for s in model["sites"]]:
            page.drive("site", site)
            for value, _ in rtm.FILTERS:
                page.drive("req-filter", value)
            for value, _ in rtm.LEAF_FILTERS:
                page.drive("leaf-filter", value)
        (data,) = page.query("#gantry-data")
        after = (data.text, len(page.query("section[data-site] tr[data-site]")),
                 len(page.query("table.leaf-table tr[data-site]")))
    assert after == before and before[1] > 0 and before[2] > 0


def _visible(page):
    return "".join(tree(page).visible)


def test_not_decided_page(tmp_path):
    result = sample_build(tmp_path)
    page = page_of(replace(result, verification=None, verification_error="boom"))
    t = tree(page)
    buttons = {t.elements[i]["attrs"]["data-value"]: i for i in find(t, "button")
               if t.elements[i]["attrs"].get("data-control") == "req-filter"}
    for value in ("unverified", "failing", "results_not_read"):
        el = t.elements[buttons[value]]
        assert "disabled" in el["attrs"]
        (count,) = find(t, "span", ["count"], within=buttons[value])
        assert "".join(t.elements[count]["text"]) == ""
    assert rtm.NOT_DECIDED_LINE.format(reason="boom") in page
    assert rtm.UNREAD_NONE not in page
    assert 'data-state="verified"' not in page and 'data-state="unverified"' not in page
    labels = "".join(label for value, label in rtm.FILTERS)
    seen = _visible(page)
    for value, label in rtm.FILTERS:
        seen = seen.replace(label, "")
    assert "verified" not in seen  # "unverified" holds it too
    assert labels

    dropped = "lighthouse:FR-2"
    kept = {k: s for k, s in result.verification.requirements.items() if k != dropped}
    page = page_of(replace(result, verification=result.verification._replace(requirements=kept)))
    t = tree(page)
    (row_el,) = [i for i in find(t, "tr") if "data-state" in t.elements[i]["attrs"]
                 and "".join(t.elements[find(t, "td", within=i)[0]]["text"]) == dropped]
    assert t.elements[row_el]["attrs"]["data-state"] == "not_decided"
    leaf_cells = [i for i in find(t, "li") if "".join(t.elements[i]["text"]).startswith(dropped)]
    assert leaf_cells
    assert all(rtm.NOT_DECIDED in "".join(t.elements[i]["text"]) for i in leaf_cells)


def test_page_texts(tmp_path):
    _, model = sample(tmp_path)
    page = rtm.render_rtm(model, STAMP, sample=False)
    text = _visible(page)
    assert "Served (not counted: marsh)" in text
    assert "unknown: marsh not read" in text
    assert page.count('class="label stamp"') == 1
    t = tree(page)
    assert [i for i in find(t, "a") if t.elements[i]["attrs"].get("href") == rtm.CSV_FILE]
    assert "served only within this site" not in page


# --- Task 4: the CSV (D14) ------------------------------------------------------

import csv  # noqa: E402
import io  # noqa: E402

TRIGGERS_FILE = ("=1+1", "+1", "-1", "@x")  # kept whole by the requirements reader (U2)
TRIGGERS_PLANTED = (chr(9) + "x", chr(13) + "x", "   =x")  # the reader strips or empties these: planted


def parsed(data: bytes) -> list:
    assert data.startswith(b"\xef\xbb\xbf")
    return list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))


@pytest.mark.parametrize("cell", ["=1+1", "+1", "-1", "@x", chr(9) + "x", chr(13) + "x", "   =x"])
def test_neutralise_prefixes_a_trigger(cell):
    assert rtm.neutralise(cell) == "'" + cell


@pytest.mark.parametrize("cell", ["x=1", " x", "", "1-2", "'=x"])
def test_neutralise_keeps_other_text(cell):
    assert rtm.neutralise(cell) == cell


def test_csv_shape(tmp_path):
    _, model = sample(tmp_path)
    data = rtm.rtm_csv(model)
    assert data.startswith(bytes([0xEF, 0xBB, 0xBF]))
    lines = data[3:].split(b"\n")
    assert lines[-1] == b"" and all(line.endswith(b"\r") for line in lines[:-1])
    records = parsed(data)
    assert tuple(records[0]) == rtm.CSV_HEADER
    assert [r[0] for r in records[1:]] == [r["id"] for r in rows(model)]
    assert len(records) == 16
    assert all(len(r) == 13 for r in records)
    assert all(r[-1] == "1" and r[-2] == "0" for r in records[1:])


def _results_xml(names):
    def attr(text):
        return (text.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
                .replace(chr(9), "&#9;").replace(chr(13), "&#13;"))
    cases = "".join(f'<testcase classname="c" name="{attr(name)}"><properties><property name="verifies" '
                    f'value="a:FR-{n + 1}" /></properties></testcase>' for n, name in enumerate(names))
    return ('<?xml version="1.0" encoding="utf-8"?><testsuite name="t" timestamp="2026-01-19T08:00:00+00:00">'
            + cases + "</testsuite>").encode("utf-8")


def test_planted_cells_are_neutralised(tmp_path):
    """AC 5, U2: four requirement texts and all seven test names come through the readers."""
    texts = TRIGGERS_FILE + ("plain five", "plain six", "plain seven")
    reqs = "# A\n\n## Functional requirements\n\n" + "".join(f"- FR-{n + 1}: {t}\n" for n, t in enumerate(texts))
    names = TRIGGERS_FILE + TRIGGERS_PLANTED
    config_path = installation(tmp_path, {"a": _wbs("A", *A_WBS[3:])}, {"a": reqs})
    (tmp_path / "results-a.xml").write_bytes(_results_xml(names))
    config = config_path.read_text(encoding="utf-8")
    assert config.count('requirements = "req-a.md"\n') == 1
    config_path.write_text(config.replace('requirements = "req-a.md"\n',
                                          'requirements = "req-a.md"\nverification = "results-a.xml"\n'),
                           encoding="utf-8")
    result = build_all(load_gantry_config(config_path))
    catalog = result.catalog
    a = catalog.sets["a"]
    assert [a.requirements[f"a:FR-{n + 1}"].text for n in range(4)] == list(TRIGGERS_FILE)
    planted = {f"a:FR-{n + 5}": replace(a.requirements[f"a:FR-{n + 5}"], text=t)
               for n, t in enumerate(TRIGGERS_PLANTED)}
    catalog = replace(catalog, sets={**catalog.sets, "a": replace(a, requirements={**a.requirements, **planted})})
    model = rtm.rtm_model(replace(result, catalog=catalog))
    tests = [r["tests"] for r in rows(model)]
    assert [t[0]["name"] for t in tests] == list(names)  # the reader kept all seven
    records = {r[0]: r for r in parsed(rtm.rtm_csv(model))[1:]}
    for n, text in enumerate(TRIGGERS_FILE + TRIGGERS_PLANTED):
        assert records[f"a:FR-{n + 1}"][1] == "'" + text
    for n, name in enumerate(names):
        expected = f"{name} [c] (site.a.verification, passed, run 2026-01-19T08:00:00+00:00)"
        assert records[f"a:FR-{n + 1}"][7] == "'" + expected


def test_csv_round_trips(tmp_path):
    """U3."""
    _, model = sample(tmp_path)
    values = list(HOSTILE) + ["a" + chr(13) + "b", "a" + chr(10) + "b", 'a"b', "a,b"]
    reqs = rows(model)
    assert len(reqs) >= len(values)
    for r, value in zip(reqs, values):
        r["text"] = value
    records = parsed(rtm.rtm_csv(model))[1:]
    assert [rec[1] for rec in records[:len(values)]] == [rtm.neutralise(value) for value in values]


def test_csv_not_decided(tmp_path):
    result = sample_build(tmp_path)
    model = rtm.rtm_model(replace(result, verification=None, verification_error="boom"))
    records = parsed(rtm.rtm_csv(model))[1:]
    assert len(records) == 15
    for rec in records:
        assert (rec[8], rec[11], rec[12]) == (rtm.NOT_DECIDED,) * 3
        assert (rec[7], rec[9], rec[10]) == ("", "", "")


def test_csv_counts_failing_undefined(tmp_path):
    records = parsed(rtm.rtm_csv(rtm.rtm_model(_failing_fx(tmp_path))))[1:]
    assert records and all(rec[11] == "152" for rec in records)


def test_csv_header_only(tmp_path):
    data = rtm.rtm_csv(rtm.rtm_model(fx(tmp_path, reqs={})))
    assert parsed(data) == [list(rtm.CSV_HEADER)]


def test_names_are_cut_in_the_csv(tmp_path):
    long = "p" * 5000
    cases = [case(label("a"), long, "passed", "a:FR-1")]
    records = parsed(rtm.rtm_csv(rtm.rtm_model(fx(tmp_path, verification={"a": site_results("a", *cases)}))))
    cells = [cell for rec in records for cell in rec]
    assert not any(long in cell for cell in cells)
    assert any(cell.startswith("p" * 200 + "... [c]") for cell in cells)


# --- Task 5: build, CLI, index and the demo check (D12) ---------------------------

import os  # noqa: E402

import check_demo  # noqa: E402
from gantry.roots import OutsideRoots  # noqa: E402
from helpers_config import demo_build  # noqa: E402
from sample_roles import LOOK_BACK_INDEX_LINK, LOOK_BACKS, SMALL  # noqa: E402
from test_build import view_links  # noqa: E402
from test_worksite_page import text_of  # noqa: E402


def stdout_paths(stdout):
    return [line for line in stdout.splitlines() if line.startswith(("/", "\\")) or ":\\" in line[:3]]


def index_items(out):
    """[(text, href or None)] of the index's #view-links items."""
    t = tree((out / "index.html").read_bytes().decode("utf-8"))
    (box,) = [i for i, el in enumerate(t.elements) if el["attrs"].get("id") == "view-links"]
    items = []
    for i in find(t, "li", within=box):
        links = find(t, "a", within=i)
        items.append((text_of(t, i) if not links else text_of(t, links[0]),
                      t.elements[links[0]]["attrs"]["href"] if links else None))
    return items


def test_full_build_writes_and_prints_both(tmp_path, monkeypatch):
    """AC 7."""
    code, out, stdout, stderr = demo_build(tmp_path, monkeypatch)
    assert code == 0, stderr
    assert (out / rtm.PAGE).is_file() and (out / rtm.CSV_FILE).is_file()
    paths = [line for line in stdout.splitlines() if line.startswith(str(out))]
    sites = [p for p in paths if p.startswith(str(out / "sites"))]
    assert paths == sites + [str(out / name) for name in ("daily.html", "week.html", "lanes.html", *LOOK_BACKS, "strategic.html",
                                                          "rtm.html", "rtm.csv", "index.html", "week-plan.json")]


def test_index_links_the_rtm(tmp_path, monkeypatch):
    """AC 7."""
    code, out, _, stderr = demo_build(tmp_path, monkeypatch)
    assert code == 0, stderr
    # Last but for the look-back link (#300).
    assert view_links(out)[-2:] == [(rtm.TITLE, "rtm.html"), LOOK_BACK_INDEX_LINK]


def test_site_build_writes_neither(tmp_path, monkeypatch):
    """AC 7."""
    code, out, stdout, stderr = demo_build(tmp_path, monkeypatch, "--site", SMALL)
    assert code == 0, stderr
    assert not (out / rtm.PAGE).exists() and not (out / rtm.CSV_FILE).exists()
    assert rtm.PAGE not in stdout and rtm.CSV_FILE not in stdout


@pytest.mark.parametrize("name", [rtm.CSV_FILE, rtm.PAGE])
def test_write_failure_keeps_the_exit_code(tmp_path, monkeypatch, name):
    """AC 7: a folder where the file goes makes the write fail."""
    copy = copy_samples(tmp_path)
    (copy / "out" / name).mkdir(parents=True)
    code, out, stdout, stderr = demo_build(tmp_path, monkeypatch, copy=copy)
    assert code == 0, stderr
    head = f"gantry: warning: RTM not built: cannot write {name}: "
    lines = [line for line in stderr.splitlines() if line.startswith(head)]
    assert len(lines) == 1, stderr
    clause = lines[0].removeprefix("gantry: warning: RTM not built: ")
    items = index_items(out)
    assert (rtm.NOT_BUILT.format(reason=clause), None) in items
    assert not [href for _, href in items if href == rtm.PAGE]
    assert str(out / rtm.PAGE) not in stdout
    # Red-team: when only the page failed, the new CSV was written, so its path is printed.
    assert (str(out / rtm.CSV_FILE) in stdout.splitlines()) == (name == rtm.PAGE)
    if name == rtm.PAGE:
        assert (out / rtm.CSV_FILE).read_bytes().startswith(b"\xef\xbb\xbfID,")
    index = (out / "index.html").read_bytes().decode("utf-8")
    assert str(tmp_path) not in stderr and str(tmp_path) not in index


@pytest.mark.parametrize(("error", "ending"), [(KeyError("x"), "cannot render rtm.html: KeyError: 'x'"),
                                               (ValueError(), "cannot render rtm.html: ValueError")])
def test_render_failure_is_a_warning(tmp_path, monkeypatch, error, ending):
    copy = copy_samples(tmp_path)
    (copy / "out").mkdir()
    (copy / "out" / rtm.PAGE).write_bytes(b"an older matrix")

    def broken(result):
        raise error

    monkeypatch.setattr(rtm, "rtm_model", broken)
    code, out, stdout, stderr = demo_build(tmp_path, monkeypatch, copy=copy)
    assert code == 0, stderr
    assert [line for line in stderr.splitlines() if "RTM not built" in line] == [
        "gantry: warning: RTM not built: " + ending]
    assert (out / rtm.PAGE).read_bytes() == b"an older matrix"
    assert not [href for _, href in index_items(out) if href == rtm.PAGE]


def test_no_rtm_without_an_output_folder(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    (copy / "out").write_bytes(b"a file where the folder goes")
    code, _, _, stderr = demo_build(tmp_path, monkeypatch, copy=copy)
    assert code == 1
    assert "RTM not built" not in stderr
    result, _, error = write_all(build_all(load_gantry_config(copy / "gantry.sample.toml"), samples=copy))
    assert error is not None and result.wrote_nothing and result.rtm_error is None


def test_output_dir_refusal_names_the_flag(tmp_path, monkeypatch):
    real = build.write_confined

    def refuse(roots, path, data, key):
        if path.name == rtm.CSV_FILE:
            raise OutsideRoots(key, "write")
        return real(roots, path, data, key=key)

    monkeypatch.setattr(build, "write_confined", refuse)
    gen = tmp_path / "gen"
    code, out, stdout, stderr = demo_build(tmp_path, monkeypatch, "--output-dir", str(gen))
    assert code == 0, stderr
    (line,) = [line for line in stderr.splitlines() if "RTM not built" in line]
    assert "--output-dir" in line and "output_dir" not in line.replace("--output-dir", "")
    (item,) = [text for text, href in index_items(gen) if href is None and text.startswith("RTM not built")]
    assert "output_dir" in item


READER_DROPS = ("gantry-drop-failure-message", "gantry-drop-failure-text", "gantry-drop-system-out",
                "gantry-drop-system-err", "gantry-drop-hostname", "gantry-drop-file-attribute")


@pytest.mark.verifies("gantry:FR-30")
def test_nothing_the_reader_drops_reaches_either_file(tmp_path, monkeypatch):
    """AC 6."""
    copy = copy_samples(tmp_path)
    xml = copy / "lighthouse" / "results-pytest.xml"
    text = xml.read_bytes().decode("utf-8")
    m, t, o, e, h, f = READER_DROPS
    text = text.replace('hostname="sample-host"', f'hostname="{h}"')
    text = text.replace('<failure message="the lamp stayed dark">the lamp stayed dark</failure>',
                        f'<failure message="{m}">{t}</failure><system-out>{o}</system-out>'
                        f'<system-err>{e}</system-err>', 1)
    text = text.replace('name="test_a_check_is_recorded"', f'name="test_a_check_is_recorded" file="{f}"', 1)
    for needle in READER_DROPS:
        assert needle and needle in text
    xml.write_bytes(text.encode("utf-8"))
    code, out, _, stderr = demo_build(tmp_path, monkeypatch, copy=copy)
    assert code == 0, stderr
    for name in (rtm.PAGE, rtm.CSV_FILE):
        written = (out / name).read_bytes().decode("utf-8")
        for needle in READER_DROPS:
            assert needle not in written, (name, needle)
        assert str(xml) not in written and "results-pytest.xml" not in written


@pytest.mark.verifies("gantry:QA-4")
def test_two_demo_builds_are_byte_identical(tmp_path, monkeypatch):
    """AC 7."""
    first = demo_build(tmp_path / "one", monkeypatch)
    second = demo_build(tmp_path / "two", monkeypatch)
    for name in (rtm.PAGE, rtm.CSV_FILE):
        assert (first[1] / name).read_bytes() == (second[1] / name).read_bytes()
    assert len(parsed((first[1] / rtm.CSV_FILE).read_bytes())) == 16
    assert (first[1] / rtm.PAGE).read_bytes().count(b"<tr data-site=") >= 15


def test_demo_check_knows_both(tmp_path, monkeypatch):
    """AC 8."""
    code, out, _, stderr = demo_build(tmp_path, monkeypatch)
    assert code == 0, stderr
    root = out.parent.parent  # the folder holding the samples copy
    assert check_demo.check(out, root=root) == []
    for name in (rtm.PAGE, rtm.CSV_FILE):
        moved = out.parent / ("moved-" + name)
        os.replace(out / name, moved)
        findings = check_demo.check(out, root=root)
        assert [f for f in findings if f.startswith(name + ":")], findings
        os.replace(moved, out / name)


# --- Task 6: the docs (AC 9) ----------------------------------------------------

from pathlib import Path  # noqa: E402

REPO = Path(__file__).resolve().parent.parent


def collapsed(path):
    return " ".join((REPO / path).read_bytes().decode("utf-8").split())


def _doc_form(text):
    return re.sub(r"\{([a-z_]+)\}", r"<\1>", text)


DOC_TEXTS = [_doc_form(getattr(rtm, name)) for name in (
    "PAGE", "CSV_FILE", "TITLE", "NOT_BUILT", "CSV_LINK", "SERVED", "UNSERVED", "SERVED_HEAD", "UNKNOWN",
    "CONSTRAINT", "NOT_DECIDED", "NOT_DECIDED_LINE", "UNREAD_NONE", "NO_RESULTS", "REQUIREMENTS_NOT_READ",
    "NO_REQUIREMENTS", "NO_REQUIREMENT", "FILE_NOT_READ", "REPORTED", "REPORTED_PAGE", "NONE_READ",
    "FAILING_UNDEFINED", "UNTRACED", "ALL_SITES", "LEAVES_NOT_READ")]
DOC_TEXTS += [label for _, label in rtm.FILTERS + rtm.LEAF_FILTERS]
NEUTRALISE_SENTENCE = ("A cell is prefixed with `'` when its first character is a tab or a carriage return, or when "
                       "its first character other than spaces is `=`, `+`, `-` or `@`")


def test_rtm_doc_states_the_texts():
    doc = collapsed("docs/rtm.md")
    assert len(DOC_TEXTS) >= 14
    assert [t for t in DOC_TEXTS if t not in doc] == []
    assert [h for h in rtm.CSV_HEADER if h not in doc] == []
    assert NEUTRALISE_SENTENCE in doc


HOMES = ("docs/worksite-page.md", "docs/config.md", "commands/build.md", "README.md", "docs/refresh-and-serve.md",
         "gantry/cli.py", "gantry/build.py")


@pytest.mark.parametrize("home", HOMES)
def test_rtm_is_in_every_home(home):
    text = collapsed(home)
    assert "rtm.html" in text and "rtm.csv" in text
    if home in HOMES[:2]:
        assert "gantry: warning: RTM not built: <reason>" in text


def test_worksite_page_index_section_links_the_rtm_doc():
    text = (REPO / "docs" / "worksite-page.md").read_bytes().decode("utf-8")
    section = text.split("\n## The index", 1)[1].split("\n## ", 1)[0]
    assert "(rtm.md)" in section


STALE = ("no page shows it yet", "no page draws it yet", "no page draws the states yet",
         "nothing is shown on a page yet", "showing it is later issues",
         "the requirements traceability page and the worksite page draw it later", "provisional until #73")


def _stale_homes():
    homes = [p for folder in ("docs", "changelog.d", "gantry") for p in sorted((REPO / folder).rglob("*"))
             if p.is_file() and p.suffix in (".md", ".py", ".html", ".js")]
    return homes + [REPO / "tests" / "test_verification.py", REPO / "tests" / "test_verification_state.py"]


@pytest.mark.parametrize("needle", STALE)
def test_no_home_says_nothing_is_shown(needle):
    """The RTM draws the states (#73): no home may still say no page shows them."""
    homes = _stale_homes()
    assert len(homes) > 20
    found = [p.relative_to(REPO).as_posix() for p in homes
             if needle in " ".join(p.read_bytes().decode("utf-8").split()).casefold()]
    assert found == []


# --- U6: the cost is linear -----------------------------------------------------


def _best(fn, *args):
    best = None
    for _ in range(5):
        start = time.perf_counter()
        fn(*args)
        took = time.perf_counter() - start
        best = took if best is None else min(best, took)
    return best


def _scaled(tmp_path, what, n):
    """A full build scaled in one structure only; the rest held small."""
    reqs_n = n if what == "requirements" else 5
    fr = "".join(f"- FR-{i + 1}: R{i}.\n" for i in range(reqs_n))
    leaves = n if what == "leaves" else 2
    wbs = {"a": _wbs("A", *((f"L{i}", {"issue": f"Issue-{i + 1}", "satisfies": "a:FR-1"}) for i in range(leaves)))}
    tests = n if what == "tests" else 2
    failing = n if what == "failing_undefined" else 1
    cases = [case(label("a"), f"t{i}", "passed", "a:FR-1") for i in range(tests)]
    cases += [case(label("a"), f"f{i}", "failed", "a:FR-900") for i in range(failing)]
    config_path = installation(tmp_path, wbs, {"a": "# A\n\n## Functional requirements\n\n" + fr})
    result = build_all(load_gantry_config(config_path))
    return replace(result, verification=v.build_verification(result.catalog, {"a": site_results("a", *cases)},
                                                             result.sites))


COST_STEPS = {"rtm_model": lambda result: rtm.rtm_model(result),
              "render_rtm": lambda result: rtm.render_rtm(rtm.rtm_model(result), STAMP, sample=False),
              "rtm_csv": lambda result: rtm.rtm_csv(rtm.rtm_model(result))}


@pytest.mark.parametrize("step", sorted(COST_STEPS))
@pytest.mark.parametrize("what", ["requirements", "tests", "leaves", "failing_undefined"])
def test_cost_is_linear(tmp_path, what, step):
    """U6: 10n costs at most 30 times n, best of five; never loosened."""
    small = _scaled(tmp_path / "n", what, 200)
    large = _scaled(tmp_path / "10n", what, 2000)
    model = rtm.rtm_model(large)
    held = {"requirements": len(rows(model)), "tests": len(row(model, "a:FR-1")["tests"]),
            "leaves": len(row(model, "a:FR-1")["leaves"]), "failing_undefined": model["failing_undefined"]}
    assert held[what] == 2000, held  # the scaled structure is there, not an empty subject set
    fn = COST_STEPS[step]
    assert _best(fn, large) <= 30 * max(_best(fn, small), 1e-4)
