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

    `unreadable` deletes that site's requirements file; each site in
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
        (tmp_path / f"req-{unreadable}.md").unlink()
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


COST_STEPS = {"rtm_model": lambda result: rtm.rtm_model(result)}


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
