"""Cross-site depends_on resolution (#68): gantry/crosssite.py and its page."""

import copy
import dataclasses
import json
import re
from collections import Counter
from pathlib import Path

import pytest

from helpers_config import matched_sites

import helpers_portfolio as hp
from gantry import build
from gantry.build import CLASH, build_all, read_sites, site_list, write_all
from gantry.config import load_config
from gantry.deps import classify, refs
from gantry.crosssite import MESSAGES, NO_ISSUE, NOT_BUILT, resolve_foreign
from gantry.model import REPORT_KINDS, meta_values, report_order
from gantry.sites import config_roots
from gantry.render import SLACK_CLASSES, STATE_CLASSES, STATE_FALLBACK
from gantry.views import worksite
from gantry.views.worksite import (
    BW,
    COLW,
    FBOX_LINE,
    FLAG,
    FOREIGN,
    FOREIGN_UNRESOLVED,
    GUT,
    LIMITS_CAPTION_NO_CHAIN,
    NO_CHAIN,
    NO_CHAIN_XSITE,
    SLACK_NONE,
    SUMMARY_NO_CHAIN,
)
from helpers_config import (
    content_links,
    copy_samples,
    demo_build,
    lands,
    page_ids,
    page_links,
    run_main,
    sample_build,
    sample_projects,
    write_site_tree,
)
from page_safety import HOSTILE, assert_no_external_resources, assert_page_safe
from page_script.harness import open_page
from sample_roles import (
    BUSY,
    NO_WBS,
    NO_WBS_REASON,
    OWN_UNIT,
    SAMPLE_LINK,
    SMALL,
    UNESTIMATED,
    UNREADABLE,
    UNREADABLE_REASON,
)
from test_samples import ROOT
from helpers_state_matrix import state_matrix_page, state_matrix_site
from test_requirement_path import css_rules, props
from test_worksite_page import ancestors, by_key, find, model_with, rules_with, text_of, tree, with_leaf


def test_report_kinds_registered():
    i = REPORT_KINDS.index("malformed_ref")
    assert REPORT_KINDS[i + 1:i + 3] == ("foreign_site_absent", "foreign_unresolved")


def test_leaf_defaults_unresolved():
    data = hp.site(hp.node("One", issue="Issue-1", depends_on=["beta:Issue-1"]))
    (leaf,) = data.leaves
    assert leaf.waits_on_other_site is False
    assert leaf.foreign_targets is None


# --- resolve_foreign (Task 2) --------------------------------------------------------

FOREIGN_KINDS = {"foreign_site_absent", "foreign_unresolved"}


# alpha's leaf waiting on beta:Issue-1.
WAIT_ON_BETA = hp.source(b"- [ ] Wait {issue: Issue-1, depends_on: [beta:Issue-1]}\n",
                         hp.node("Wait", issue="Issue-1", depends_on=["beta:Issue-1"]))


def read_tree(tmp_path, sites):
    """(sites, inputs, reasons) for a synthetic tree; `sites` maps a name to its WBS.md as an hp.Source (or None)."""
    config = load_config(write_site_tree(tmp_path, sites))
    roots = config_roots(config)
    entries, projects = matched_sites(config, roots, site_list(config, roots)[0])
    inputs, reasons = read_sites(config, entries, roots=roots, projects=projects, newer=frozenset())
    return entries, inputs, reasons


def resolve_tree(tmp_path, sites):
    return resolve_foreign(*read_tree(tmp_path, sites))


def leaf(resolved, site, key):
    return next(x for x in resolved[site].data.leaves if x.key == key)


def foreign_report(resolved, site):
    return [e for e in resolved[site].data.report if e.kind in FOREIGN_KINDS]


@pytest.mark.verifies("gantry:FR-21")
def test_open_leaf_outcome(tmp_path):
    resolved, foreign = resolve_tree(tmp_path, {
        "alpha": WAIT_ON_BETA,
        "beta": hp.source(b"- [ ] Pour the base {issue: Issue-1}\n", hp.node("Pour the base", issue="Issue-1")),
    })
    (o,) = foreign["alpha"]
    assert (o.status, o.target_key, o.title, o.href) == ("open", "Issue-1", "Pour the base", "beta.html#leaf-Issue-1")
    assert (o.site, o.source_key, o.source_line, o.raw, o.target_site, o.target_issue) == (
        "alpha", "Issue-1", 1, "beta:Issue-1", "beta", "Issue-1")
    w = leaf(resolved, "alpha", "Issue-1")
    assert w.waits_on_other_site is True
    assert w.foreign_targets == (o,)
    assert foreign["beta"] == ()
    assert leaf(resolved, "beta", "Issue-1").foreign_targets == ()


def test_finished_target_satisfied(tmp_path):
    resolved, foreign = resolve_tree(tmp_path, {
        "alpha": WAIT_ON_BETA,
        "beta": hp.source(b"- [x] Pour the base {issue: Issue-1}\n",
                          hp.node("Pour the base", glyph="x", issue="Issue-1")),
    })
    (o,) = foreign["alpha"]
    assert (o.status, o.target_key, o.href, o.reason) == ("satisfied", "Issue-1", None, None)
    w = leaf(resolved, "alpha", "Issue-1")
    assert (w.waits_on_other_site, w.foreign_targets) == (False, ())
    assert foreign_report(resolved, "alpha") == []


def row_beta(clear, rest):
    """beta's row Issue-2 over Clear (glyph `clear`), Fence and Gate (glyph `rest`)."""
    text = (f"- [ ] The yard {{issue: Issue-2}}\n"
            f"  - [{clear}] Clear {{issue: Issue-3}}\n"
            f"  - [{rest}] Fence {{issue: Issue-4}}\n"
            f"  - [{rest}] Gate {{issue: Issue-5}}\n")
    return hp.source(text.encode(), hp.node("The yard", hp.node("Clear", glyph=clear, issue="Issue-3"),
                                            hp.node("Fence", glyph=rest, issue="Issue-4"),
                                            hp.node("Gate", glyph=rest, issue="Issue-5"), issue="Issue-2"))


def test_row_target_first_open_leaf(tmp_path):
    alpha = hp.source(b"- [ ] Wait {issue: Issue-1, depends_on: [beta:Issue-2]}\n",
                      hp.node("Wait", issue="Issue-1", depends_on=["beta:Issue-2"]))
    _, foreign = resolve_tree(tmp_path / "open", {"alpha": alpha, "beta": row_beta("x", " ")})
    (o,) = foreign["alpha"]
    assert (o.status, o.target_is_row, o.target_key, o.title, o.href) == (
        "open", True, "Issue-2", "The yard", "beta.html#leaf-Issue-4")
    _, foreign = resolve_tree(tmp_path / "done", {"alpha": alpha, "beta": row_beta("x", "x")})
    (o,) = foreign["alpha"]
    assert (o.status, o.target_is_row, o.href) == ("satisfied", True, None)


@pytest.mark.verifies("gantry:FR-21")
def test_absent_and_case(tmp_path):
    resolved, foreign = resolve_tree(tmp_path, {
        "alpha": hp.source(b"- [ ] Wait {issue: Issue-1, depends_on: [gamma:Issue-1, Beta:Issue-1]}\n",
                           hp.node("Wait", issue="Issue-1", depends_on=["gamma:Issue-1", "Beta:Issue-1"])),
        "beta": GOOD_BETA,
    })
    assert [(o.raw, o.status) for o in foreign["alpha"]] == [("gamma:Issue-1", "absent"), ("Beta:Issue-1", "absent")]
    report = foreign_report(resolved, "alpha")
    assert [e.kind for e in report] == ["foreign_site_absent"] * 2
    assert all(e.message.endswith("names a site not in this installation") for e in report)
    assert not any(e.kind == "unresolved_ref" for e in resolved["alpha"].data.report)


GOOD_BETA = hp.source(b"- [ ] Pour {issue: Issue-1}\n", hp.node("Pour", issue="Issue-1"))
NOT_UTF8 = b"- [ ] Pour {issue: Issue-1}\n\xff\n"
BAD_BYTE = NOT_UTF8.index(b"\xff")  # outside the f-string: 3.11 forbids backslashes in its expressions
UNRESOLVED = {
    "no_wbs": ({"beta": None}, "beta:Issue-1",
               NOT_BUILT.format(site="beta", reason=f"no WBS.md: {hp.NO_WBS_REASON}")),
    "not_utf8": ({"beta": hp.source(NOT_UTF8)}, "beta:Issue-1",
                 NOT_BUILT.format(site="beta", reason="WBS.md unreadable: " + hp.UNREADABLE_REASON.format(
                     reason="invalid start byte", start=BAD_BYTE))),
    "clash": ({"beta": GOOD_BETA, "Beta": GOOD_BETA}, "Beta:Issue-1",
              NOT_BUILT.format(site="Beta", reason=CLASH.format(earlier="beta"))),
    "no_issue": ({"beta": GOOD_BETA}, "beta:Issue-9", NO_ISSUE.format(site="beta", issue="Issue-9")),
    "outline": ({"beta": hp.source(b"- [ ] Row\n  - [ ] Keyless\n", hp.node("Row", hp.node("Keyless")))}, "beta:1.1",
                NO_ISSUE.format(site="beta", issue="1.1")),
}


@pytest.mark.verifies("gantry:FR-21")
@pytest.mark.parametrize("case", UNRESOLVED)
def test_unresolved_reasons(tmp_path, case):
    others, entry, reason = UNRESOLVED[case]
    alpha = hp.source(f"- [ ] Wait {{issue: Issue-1, depends_on: [{entry}]}}\n".encode(),
                      hp.node("Wait", issue="Issue-1", depends_on=[entry]))
    resolved, foreign = resolve_tree(tmp_path, {"alpha": alpha, **others})
    (o,) = foreign["alpha"]
    assert (o.status, o.reason, o.href) == ("unresolved", reason, None)
    assert reason and not reason.endswith(": ")
    (e,) = foreign_report(resolved, "alpha")
    assert (e.kind, e.line, e.message) == (
        "foreign_unresolved", 1, MESSAGES["foreign_unresolved"].format(line=1, entry=entry, reason=reason))
    assert leaf(resolved, "alpha", "Issue-1").foreign_targets == (o,)


def test_row_source_each_open_leaf_report_once(tmp_path):
    alpha = hp.source(b"- [ ] Row {depends_on: [ferry:Issue-1]}\n"
                      b"  - [ ] A {issue: Issue-1}\n"
                      b"  - [ ] B {issue: Issue-2}\n"
                      b"  - [x] C {issue: Issue-3}\n",
                      hp.node("Row", hp.node("A", issue="Issue-1"), hp.node("B", issue="Issue-2"),
                              hp.node("C", glyph="x", issue="Issue-3"), depends_on=["ferry:Issue-1"]))
    resolved, foreign = resolve_tree(tmp_path, {"alpha": alpha})
    (o,) = foreign["alpha"]
    assert (o.source_key, o.source_is_row, o.status) == ("1", True, "absent")
    assert [leaf(resolved, "alpha", k).waits_on_other_site for k in ("Issue-1", "Issue-2", "Issue-3")] == [
        True, True, False]
    assert leaf(resolved, "alpha", "Issue-3").foreign_targets is None
    assert [(e.kind, e.line) for e in foreign_report(resolved, "alpha")] == [("foreign_site_absent", 1)]


def test_duplicate_target_one_box(tmp_path):
    resolved, foreign = resolve_tree(tmp_path, {
        "alpha": hp.source(("- [ ] Row {depends_on: [beta:Issue-1]}\n"
                            "  - [ ] A {issue: Issue-1, depends_on: [beta:Issue-1, beta:Issue-1]}\n").encode(),
                           hp.node("Row", hp.node("A", issue="Issue-1", depends_on=["beta:Issue-1", "beta:Issue-1"]),
                                   depends_on=["beta:Issue-1"])),
        "beta": GOOD_BETA,
    })
    assert len(foreign["alpha"]) == 3
    assert len(leaf(resolved, "alpha", "Issue-1").foreign_targets) == 1


def test_finished_source_checked_not_flagged(tmp_path):
    alpha = hp.source(b"- [x] Done {issue: Issue-1, depends_on: [ferry:Issue-1]}\n",
                      hp.node("Done", glyph="x", issue="Issue-1", depends_on=["ferry:Issue-1"]))
    resolved, foreign = resolve_tree(tmp_path, {"alpha": alpha})
    assert [o.status for o in foreign["alpha"]] == ["absent"]
    w = leaf(resolved, "alpha", "Issue-1")
    assert (w.waits_on_other_site, w.foreign_targets) == (False, None)
    assert [e.kind for e in foreign_report(resolved, "alpha")] == ["foreign_site_absent"]


# A cycle holds out A, which also waits on beta:Issue-1.
HELD_ON_BETA = hp.source(("- [ ] A {issue: Issue-1, depends_on: [Issue-2, beta:Issue-1]}\n"
                          "- [ ] B {issue: Issue-2, depends_on: [Issue-1]}\n").encode(),
                         hp.node("A", issue="Issue-1", depends_on=["Issue-2", "beta:Issue-1"]),
                         hp.node("B", issue="Issue-2", depends_on=["Issue-1"]),
                         report=((1, "dep_cycle", "dependency cycle: Issue-1 (line 1), Issue-2 (line 2)"),))


def test_held_out_leaf_flagged(tmp_path):
    resolved, _ = resolve_tree(tmp_path, {
        "alpha": HELD_ON_BETA,
        "beta": GOOD_BETA,
    })
    assert "Issue-1" in resolved["alpha"].data.held_out
    w = leaf(resolved, "alpha", "Issue-1")
    assert w.waits_on_other_site is True
    assert [o.status for o in w.foreign_targets] == ["open"]


def test_own_prefix_is_local(tmp_path):
    alpha = hp.source(b"- [ ] One {issue: Issue-1}\n- [ ] Two {issue: Issue-2, depends_on: [alpha:Issue-1]}\n",
                      hp.node("One", issue="Issue-1"), hp.node("Two", issue="Issue-2", depends_on=["alpha:Issue-1"]))
    resolved, foreign = resolve_tree(tmp_path, {"alpha": alpha})
    assert resolved["alpha"].data.links == (("Issue-1", "Issue-2"),)
    assert foreign["alpha"] == ()
    assert foreign_report(resolved, "alpha") == []


MIXED = {
    "alpha": hp.source(("- [ ] Wait {issue: Issue-1, depends_on: "
                        "[beta:Issue-1, beta:Issue-3, gamma:Issue-1, beta:Issue-9, beta:Issue-2]}\n"
                        "- [ ] Local {issue: Issue-7, depends_on: [Issue-404]}\n").encode(),
                       hp.node("Wait", issue="Issue-1", depends_on=["beta:Issue-1", "beta:Issue-3", "gamma:Issue-1",
                                                                    "beta:Issue-9", "beta:Issue-2"]),
                       hp.node("Local", issue="Issue-7", depends_on=["Issue-404"])),
    "beta": hp.source(("- [ ] Pour {issue: Issue-1}\n"
                       "- [ ] The yard {issue: Issue-2}\n"
                       "  - [x] Clear {issue: Issue-3}\n"
                       "  - [ ] Fence {issue: Issue-4}\n").encode(), hp.node("Pour", issue="Issue-1"),
                      hp.node("The yard", hp.node("Clear", glyph="x", issue="Issue-3"),
                              hp.node("Fence", issue="Issue-4"), issue="Issue-2")),
}


def test_outcome_shape(tmp_path):
    _, foreign = resolve_tree(tmp_path, MIXED)
    outcomes = [o for site in foreign.values() for o in site]
    assert sorted(o.status for o in outcomes) == ["absent", "open", "open", "satisfied", "unresolved"]
    for o in outcomes:
        if o.status == "open":
            assert o.title and o.href and o.target_key and o.reason is None
        elif o.status == "satisfied":
            assert o.target_key and o.href is None and o.reason is None
        elif o.status == "absent":
            assert (o.target_key, o.title, o.href, o.reason, o.target_is_row) == (None, None, None, None, None)
        else:
            assert o.status == "unresolved" and o.reason and o.href is None


def test_report_in_report_order(tmp_path):
    resolved, _ = resolve_tree(tmp_path, MIXED)
    report = resolved["alpha"].data.report
    assert {e.kind for e in report} >= FOREIGN_KINDS | {"unresolved_ref"}
    assert list(report) == sorted(report, key=report_order)


def test_pure(tmp_path):
    entries, inputs, reasons = read_tree(tmp_path, MIXED)
    before = copy.deepcopy((inputs, reasons))
    first = resolve_foreign(entries, inputs, reasons)
    assert (inputs, reasons) == before
    assert resolve_foreign(entries, inputs, reasons) == first


# --- build_all and the render-failure pass (Task 3) ------------------------------------


def tree_config(tmp_path, sites):
    return load_config(write_site_tree(tmp_path, sites))


def force_render(monkeypatch, fail, why="forced"):
    """Make render_model raise ValueError(why) for a site while `fail(site, nth
    render of it)` is true; returns the {site: render_site calls} counter."""
    calls = {}
    real_site, real_model = build.render_site, worksite.render_model

    def render_site(name, *args, **kw):
        calls[name] = calls.get(name, 0) + 1
        return real_site(name, *args, **kw)

    def render_model(m, **kw):
        if fail(m["site"], calls[m["site"]]):
            raise ValueError(why)
        return real_model(m, **kw)

    monkeypatch.setattr(build, "render_site", render_site)
    monkeypatch.setattr(worksite, "render_model", render_model)
    return calls


def test_render_failure_reresolves(tmp_path, monkeypatch):
    calls = force_render(monkeypatch, lambda site, n: site == "beta")
    result = build_all(tree_config(tmp_path, {
        "alpha": WAIT_ON_BETA,
        "beta": GOOD_BETA,
    }))
    (o,) = result.foreign["alpha"]
    assert (o.status, o.reason) == ("unresolved", "beta is not built: render error: ValueError: forced")
    assert list(result.pages) == ["alpha"]
    assert page_links(result.pages["alpha"]) == []
    assert calls == {"alpha": 2, "beta": 1}
    assert [e.message for e in result.inputs["alpha"].data.report if e.kind in FOREIGN_KINDS] == [
        MESSAGES["foreign_unresolved"].format(line=1, entry="beta:Issue-1", reason=o.reason)]


def test_render_failure_chain_bounded(tmp_path, monkeypatch):
    sites = {
        "alpha": hp.source(b"- [ ] A {issue: Issue-1, depends_on: [beta:Issue-1]}\n",
                           hp.node("A", issue="Issue-1", depends_on=["beta:Issue-1"])),
        "beta": hp.source(b"- [ ] B {issue: Issue-1, depends_on: [gamma:Issue-1]}\n",
                          hp.node("B", issue="Issue-1", depends_on=["gamma:Issue-1"])),
        "gamma": hp.source(b"- [ ] C {issue: Issue-1}\n", hp.node("C", issue="Issue-1")),
    }
    calls = force_render(monkeypatch, lambda site, n: site == "gamma" or (site == "beta" and n == 2))
    result = build_all(tree_config(tmp_path, sites))
    summaries = {s.name: s.status for s in result.summaries}
    assert summaries == {"alpha": "built", "beta": "not_built", "gamma": "not_built"}
    (o,) = result.foreign["alpha"]
    assert (o.status, o.reason) == ("unresolved", "beta is not built: render error: ValueError: forced")
    assert list(result.pages) == ["alpha"]
    assert not any("beta.html" in page or "gamma.html" in page for page in result.pages.values())
    # Pass 1 renders each site once; each later pass re-renders only the waiting sites.
    assert calls == {"alpha": 2, "beta": 2, "gamma": 1}
    assert sum(calls.values()) - len(sites) <= len(sites)


def test_site_mode_keeps_text(tmp_path):
    entries = ["beta:Issue-1", "ferry:Issue-1", "beta:Issue-9"]
    config = write_site_tree(tmp_path, {
        "alpha": hp.source(("- [ ] Wait {issue: Issue-1, depends_on: [%s]}\n" % ", ".join(entries)).encode(),
                           hp.node("Wait", issue="Issue-1", depends_on=entries)),
        "beta": GOOD_BETA,
    })
    code, _, err = run_main("--config", str(config), "--site", "alpha")
    assert code == 0, err
    page = (tmp_path / "out" / "sites" / "alpha.html").read_text(encoding="utf-8")
    for raw in entries:
        assert FOREIGN.format(raw=raw) in page
    assert page_links(page) == []
    assert "names a site not in this installation" not in page
    assert " is unresolved: " not in page


# --- the page (Task 4) ---------------------------------------------------------------

BETA = hp.source(b"- [ ] Pour the base {issue: Issue-1}\n", hp.node("Pour the base", issue="Issue-1"))


def full_build(tmp_path, sites):
    return build_all(tree_config(tmp_path, sites))


def model_of(result, site):
    return model_with(result.inputs[site], site, result.config.default_unit_hours)


def node_el(t, key):
    (i,) = [i for i in find(t, "g", ["node"]) if t.elements[i]["attrs"].get("data-item") == key]
    return i


def fboxes(t):
    return find(t, None, ["fbox"])


def box_texts(t):
    return [text_of(t, find(t, "text", ["fid"], within=i)[0]) for i in fboxes(t)]


@pytest.mark.verifies("gantry:FR-21")
def test_box_drawn_and_linked(tmp_path):
    result = full_build(tmp_path, {
        "alpha": hp.source(b"- [ ] Lay the deck {issue: Issue-1, depends_on: [beta:Issue-1]}\n"
                           b"- [ ] Rest {issue: Issue-2}\n",
                           hp.node("Lay the deck", issue="Issue-1", depends_on=["beta:Issue-1"]),
                           hp.node("Rest", issue="Issue-2")),
        "beta": BETA,
    })
    t = tree(result.pages["alpha"])
    (a,) = find(t, "a", ["fbox"])
    assert t.elements[a]["attrs"]["href"] == "beta.html#leaf-Issue-1"
    assert "beta:Issue-1" in text_of(t, a) and "Pour the base" in text_of(t, a)
    assert by_key(model_of(result, "alpha"))["Issue-1"]["other_site"] == FLAG
    node = node_el(t, "Issue-1")
    assert "xsite" in t.elements[node]["classes"]
    assert FLAG in text_of(t, find(t, "title", within=node)[0])
    # The unflagged, unlinked leaf is in the schedule only.
    assert by_key(model_of(result, "alpha"))["Issue-2"]["other_site"] is None
    assert [el["attrs"].get("data-item") for el in t.elements if "xsite" in el["classes"]] == ["Issue-1"]


@pytest.mark.verifies("gantry:FR-21")
def test_unlinked_box_has_no_href(tmp_path):
    result = full_build(tmp_path, {
        "alpha": hp.source(b"- [ ] Lay {issue: Issue-1, depends_on: [ferry:Issue-1, beta:Issue-9]}\n",
                           hp.node("Lay", issue="Issue-1", depends_on=["ferry:Issue-1", "beta:Issue-9"])),
        "beta": BETA,
    })
    t = tree(result.pages["alpha"])
    assert find(t, "a", ["fbox"]) == []
    boxes = find(t, "g", ["fbox", "fbox-none"])
    assert len(boxes) == 2
    assert [text_of(t, find(t, "text", ["ftitle"], within=i)[0]) for i in boxes] == [
        FBOX_LINE["absent"], FBOX_LINE["unresolved"]]
    assert page_links(result.pages["alpha"]) == []


FOREIGN_ONLY = {"alpha": hp.source(b"- [ ] Lay the deck {issue: Issue-1, depends_on: [beta:Issue-1]}\n",
                                   hp.node("Lay the deck", issue="Issue-1", depends_on=["beta:Issue-1"])), "beta": BETA}


def test_foreign_only_first_column_empty_network(tmp_path):
    result = full_build(tmp_path, FOREIGN_ONLY)
    m = model_of(result, "alpha")
    net = m["network"]
    assert (net["nodes"], net["length"], net["foreign_only"]) == ([], 0, ["Issue-1"])
    leaf = by_key(m)["Issue-1"]
    assert (leaf["es"], leaf["slack"], leaf["sclass"], leaf["linked"]) == (0, None, None, False)
    assert m["lanes"][0]["unlinked"] == 0
    page = result.pages["alpha"]
    t = tree(page)
    node = node_el(t, "Issue-1")
    (box,) = find(t, "rect", ["box"], within=node)
    assert float(t.elements[box]["attrs"]["x"]) == GUT + (COLW - BW) / 2
    assert "1 of the 1 open leaves have an open link" in page
    assert not any("unlinked" in text_of(t, i) for i in find(t, "text", ["lane-free"]))


def test_no_foreign_no_boxes(tmp_path):
    entries, raw, reasons = read_tree(tmp_path, FOREIGN_ONLY)
    resolved, _ = resolve_foreign(entries, raw, reasons)
    assert resolved["beta"].data.leaves[0].foreign_targets == ()
    as_resolved = worksite.render_page("beta", None, default_unit_hours=6, inputs=resolved["beta"])
    unresolved = worksite.render_page("beta", None, default_unit_hours=6, inputs=raw["beta"])
    assert as_resolved == unresolved
    assert 'class="fbox' not in as_resolved and 'id="arrow-foreign"' not in as_resolved


def test_held_out_flagged_not_drawn(tmp_path):
    result = full_build(tmp_path, {
        "alpha": HELD_ON_BETA,
        "beta": BETA,
    })
    assert result.inputs["alpha"].data.leaves[0].waits_on_other_site is True
    t = tree(result.pages["alpha"])
    assert fboxes(t) == []
    assert not any("xsite" in el["classes"] for el in t.elements)


def test_foreign_only_anchor_once(tmp_path):
    page = full_build(tmp_path, FOREIGN_ONLY).pages["alpha"]
    assert page_ids(page).count("leaf-Issue-1") == 1


def test_boxes_stack_in_column(tmp_path):
    result = full_build(tmp_path, {
        "alpha": hp.source(("- [ ] Lane\n"
                            "  - [ ] A {issue: Issue-1, depends_on: [beta:Issue-1, ferry:Issue-2]}\n"
                            "  - [ ] B {issue: Issue-2, depends_on: [beta:Issue-9]}\n").encode(),
                           hp.node("Lane", hp.node("A", issue="Issue-1", depends_on=["beta:Issue-1", "ferry:Issue-2"]),
                                   hp.node("B", issue="Issue-2", depends_on=["beta:Issue-9"]))),
        "beta": BETA,
    })
    t = tree(result.pages["alpha"])
    boxes = fboxes(t)
    assert box_texts(t) == ["beta:Issue-1", "ferry:Issue-2", "beta:Issue-9"]
    rects = [t.elements[find(t, "rect", ["fb"], within=i)[0]]["attrs"] for i in boxes]
    assert len({r["x"] for r in rects}) == 1
    ys = [float(r["y"]) for r in rects]
    assert ys == sorted(ys) and len(set(ys)) == 3
    leaf_bottoms = [float(t.elements[find(t, "rect", ["box"], within=node_el(t, k))[0]]["attrs"]["y"])
                    for k in ("Issue-1", "Issue-2")]
    assert max(leaf_bottoms) < min(ys)
    assert len(find(t, "path", ["fedge"])) >= 3
    assert check_fedges(result.pages["alpha"]) == 2


def test_no_chain_text_absent_when_foreign_only(tmp_path):
    page = full_build(tmp_path, FOREIGN_ONLY).pages["alpha"]
    assert "No open leaf waits on another" not in page
    assert NO_CHAIN not in page
    assert NO_CHAIN_XSITE in page
    for text in (SUMMARY_NO_CHAIN, LIMITS_CAPTION_NO_CHAIN):
        assert text.split(".")[1].strip() not in page


XSITE_SELECTOR = re.compile(r"\.xsite(?![\w-])")


def selector_members(css):
    """Every member of every selector list in a sheet, @media blocks included, comments dropped."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [m.strip() for prelude in re.findall(r"([^{}]+)\{", css) for m in prelude.split(",")]


def test_xsite_css_keeps_state_cues():
    from test_week_page import cascade, css_rules as split_rules
    # The rendered page's sheets, the inserted leaf_colours.css and phase CSS included.
    css = "".join(re.findall(r"<style>(.*?)</style>", state_matrix_page(), flags=re.S))
    assert "{{" not in css
    # No rule selects .xsite: the flag is its own mark (#106), not an override.
    assert [m for m in selector_members(css) if XSITE_SELECTOR.search(m)] == []
    rules = split_rules(css)

    def look(classes, part):
        return cascade(rules, r"\.node(?P<classes>(?:\.[\w-]+)*) \." + part, classes, lambda p, v: [(p, v)])

    for slack in (*SLACK_CLASSES, None):
        for state in (*STATE_CLASSES.values(), STATE_FALLBACK):
            classes = [c for c in (slack, state) if c]
            for part in ("outline", "box"):
                assert look(classes, part) == look([*classes, "xsite"], part), (classes, part)
    cued = [cue for cue in CUES6 if look([cue], "outline") or look([cue], "box")]
    assert len(cued) == 6
    xmark = [body for sel, body in css_rules(css) if sel == ".xmark"]
    assert len(xmark) == 1 and "fill" in props(xmark[0])
    page = (ROOT / "gantry" / "templates" / "worksite.html").read_text(encoding="utf-8")
    assert "{{FBOX_LEGEND}}" in page and "{{XSITE_LEGEND}}" in page


def test_page_details_for_foreign_only(node, tmp_path):
    page = full_build(tmp_path / "b", FOREIGN_ONLY).pages["alpha"]
    path = tmp_path / "alpha.html"
    path.write_bytes(page.encode("utf-8"))
    with open_page(path) as live:
        live.drive("network-detail", "Issue-1")
        (detail,) = live.query("#pane")
        assert FLAG in detail.text and "beta:Issue-1: Pour the base (open on beta)" in detail.text
        assert SLACK_NONE in detail.text
        assert "Waits on: none" not in detail.text
        live.drive("schedule-detail", "Issue-1")
        (pane,) = live.query("#pane")
        assert FLAG in pane.text
        assert "no links: could move anywhere" not in pane.text
        (summary,) = live.query("#g-sum")
        assert "No open leaf waits on another" not in summary.text


def retitle(monkeypatch, site, key, title):
    real = build.read_site

    def read_site(entry, *args, **kw):
        found, reason = real(entry, *args, **kw)
        if entry.name == site and found is not None:
            found = dataclasses.replace(found, data=with_leaf(found.data, key, title=title))
        return found, reason

    monkeypatch.setattr(build, "read_site", read_site)


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("h", HOSTILE)
def test_hostile_target_title(tmp_path, monkeypatch, h):
    retitle(monkeypatch, "beta", "Issue-1", h)
    page = full_build(tmp_path, FOREIGN_ONLY).pages["alpha"]
    assert_page_safe(page, [h])
    assert_no_external_resources(page)
    assert len(find(tree(page), "a", ["fbox"])) == 1


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("h", HOSTILE)
def test_hostile_render_reason(tmp_path, monkeypatch, h):
    force_render(monkeypatch, lambda site, n: site == "beta", why=h)
    result = full_build(tmp_path, FOREIGN_ONLY)
    # The reason reaches the page inside the leaf's waits-on text.
    reason = NOT_BUILT.format(site="beta", reason=build.render_reason(ValueError(h), result.roots))
    planted = FOREIGN_UNRESOLVED.format(raw="beta:Issue-1", reason=reason)
    page = result.pages["alpha"]
    assert_page_safe(page, [planted])
    assert_no_external_resources(page)
    t = tree(page)
    assert find(t, "a", ["fbox"]) == [] and len(find(t, "g", ["fbox"])) == 1


# --- the samples (Task 5) -------------------------------------------------------------

# A site name in no sample config: the absent case. It is not a role constant,
# because every role constant names a configured project.
ABSENT_SITE = "ferry"
SAMPLES = ROOT / "samples"
# (site, node: key or title, entry): the eleven cross-site cases.
CASES = [
    (UNESTIMATED, "Issue-9", f"{BUSY}:Issue-7"),  # open, and quarry has its own Issue-7
    (UNESTIMATED, "Issue-3", f"{BUSY}:Issue-3"),  # a finished target
    (UNESTIMATED, "Issue-7", f"{BUSY}:1.2"),  # an outline position
    (UNESTIMATED, "Issue-8", f"{UNESTIMATED}:Issue-9"),  # its own prefix: local
    (OWN_UNIT, "Irrigation", f"{SMALL}:Issue-4"),  # a row naming an open leaf
    (OWN_UNIT, "Irrigation", f"{ABSENT_SITE}:Issue-2"),  # a site not in the installation
    (OWN_UNIT, "Issue-5", f"{BUSY}:Issue-2"),  # a row target
    (OWN_UNIT, "Issue-6", f"{NO_WBS}:Issue-1"),  # no WBS.md
    (OWN_UNIT, "Stake the young trees", f"{UNREADABLE}:Issue-2"),  # not valid UTF-8
    (OWN_UNIT, "Mulch the beds", f"{SMALL}:Issue-40"),  # lacks the issue
    (BUSY, "Issue-6", f"{UNESTIMATED}:Issue-3"),  # an open quarry leaf the demo week plan holds on (#62)
]


def sample_node(site, name):
    data = hp.sample_site(site)
    (node,) = [n for n in (*data.leaves, *data.rows) if name in (n.key, n.title)]
    return node


def test_samples_carry_each_cross_site_case():
    assert ABSENT_SITE not in sample_projects()
    for site, name, entry in CASES:
        assert entry in meta_values(sample_node(site, name).meta.get("depends_on")), (site, name, entry)


# --- sample-level acceptance (Task 6) --------------------------------------------------


def outcome(result, site, raw):
    (o,) = [o for o in result.foreign[site] if o.raw == raw]
    return o


@pytest.mark.verifies("gantry:FR-21")
def test_sample_open_leaf_box(tmp_path):
    result = sample_build(tmp_path)
    o = outcome(result, UNESTIMATED, f"{BUSY}:Issue-7")
    assert (o.status, o.target_site, o.source_key) == ("open", BUSY, "Issue-9")
    assert o.title == leaf(result.inputs, BUSY, "Issue-7").title
    t = tree(result.pages[UNESTIMATED])
    assert [t.elements[i]["attrs"]["href"] for i in find(t, "a", ["fbox"])] == [f"{BUSY}.html#leaf-Issue-7"]
    assert by_key(model_of(result, UNESTIMATED))["Issue-9"]["other_site"] == FLAG


def test_sample_same_id_never_target(tmp_path):
    result = sample_build(tmp_path)
    o = outcome(result, UNESTIMATED, f"{BUSY}:Issue-7")
    assert o.title != leaf(result.inputs, UNESTIMATED, "Issue-7").title
    assert ("Issue-7", "Issue-9") not in result.inputs[UNESTIMATED].data.links
    assert not any(o.target_site == UNESTIMATED for o in result.foreign[UNESTIMATED])


def test_sample_finished_no_box(tmp_path):
    result = sample_build(tmp_path)
    o = outcome(result, UNESTIMATED, f"{BUSY}:Issue-3")
    assert (o.status, o.source_key, o.href) == ("satisfied", "Issue-3", None)
    x = leaf(result.inputs, UNESTIMATED, "Issue-3")
    assert (x.waits_on_other_site, x.foreign_targets) == (False, ())
    assert by_key(model_of(result, UNESTIMATED))["Issue-3"]["fboxes"] == []


def test_sample_row_target(tmp_path):
    result = sample_build(tmp_path)
    data = result.inputs[BUSY].data
    (row,) = [r for r in data.rows if r.issue == "Issue-2"]
    k = next(x.key for x in data.leaves if x.open and x.outline.startswith(row.outline + "."))
    o = outcome(result, OWN_UNIT, f"{BUSY}:Issue-2")
    assert (o.status, o.target_is_row, o.href) == ("open", True, f"{BUSY}.html#leaf-{k}")


def test_sample_row_source(tmp_path):
    result = sample_build(tmp_path)
    data = result.inputs[OWN_UNIT].data
    (row,) = [r for r in data.rows if r.title == "Irrigation"]
    under = [x for x in data.leaves if x.open and x.outline.startswith(row.outline + ".")]
    assert len(under) == 3
    for leaf in under:
        raws = {o.raw for o in leaf.foreign_targets}
        assert {f"{SMALL}:Issue-4", f"{ABSENT_SITE}:Issue-2"} <= raws, leaf.key
    absent = [e for e in data.report if e.kind == "foreign_site_absent"]
    assert [(e.line, e.message) for e in absent] == [(row.line, MESSAGES["foreign_site_absent"].format(
        line=row.line, entry=f"{ABSENT_SITE}:Issue-2"))]


EXPECTED_STATUS = Counter({"open": 4, "satisfied": 1, "absent": 1, "unresolved": 4})


def test_sample_every_entry_has_outcome(tmp_path):
    result = sample_build(tmp_path)
    expected = {(site, node.key, ref.raw) for site, found in result.inputs.items()
                for node in (*found.data.leaves, *found.data.rows)
                for ref in refs(node.meta, site) if ref.kind == "foreign"}
    recorded = [(o.site, o.source_key, o.raw) for outcomes in result.foreign.values() for o in outcomes]
    assert len(recorded) == len(set(recorded)) == 10
    assert set(recorded) == expected
    assert Counter(o.status for outcomes in result.foreign.values() for o in outcomes) == EXPECTED_STATUS
    assert list(result.foreign) == [s.name for s in result.sites if s.name in result.inputs]


@pytest.mark.verifies("gantry:FR-21")
def test_sample_absent_unresolved(tmp_path):
    result = sample_build(tmp_path)
    m = model_of(result, OWN_UNIT)
    cases = {
        f"{ABSENT_SITE}:Issue-2": ("absent", None),
        f"{SMALL}:Issue-40": ("unresolved", NO_ISSUE.format(site=SMALL, issue="Issue-40")),
        f"{NO_WBS}:Issue-1": ("unresolved", NOT_BUILT.format(site=NO_WBS, reason=NO_WBS_REASON)),
        f"{UNREADABLE}:Issue-2": ("unresolved", NOT_BUILT.format(site=UNREADABLE,
                                                                  reason=UNREADABLE_REASON)),
    }
    report = result.inputs[OWN_UNIT].data.report
    for raw, (status, reason) in cases.items():
        o = outcome(result, OWN_UNIT, raw)
        assert (o.status, o.reason, o.href) == (status, reason, None), raw
        kind = "foreign_site_absent" if status == "absent" else "foreign_unresolved"
        assert any(e.kind == kind and e.line == o.source_line and repr(raw) in e.message for e in report), raw
        waiting = [x for x in result.inputs[OWN_UNIT].data.leaves if x.open and o in (x.foreign_targets or ())]
        assert waiting and all(x.waits_on_other_site for x in waiting), raw
        for x in waiting:
            boxes = [b for b in by_key(m)[x.key]["fboxes"] if f"{b[0]}:{b[1]}" == raw]
            assert [b[3] for b in boxes] == [None], (raw, x.key)


def test_sample_outline_unresolved(tmp_path):
    result = sample_build(tmp_path)
    o = outcome(result, UNESTIMATED, f"{BUSY}:1.2")
    assert (o.status, o.reason) == ("unresolved", NO_ISSUE.format(site=BUSY, issue="1.2"))
    data = result.inputs[BUSY].data
    assert any(n.outline == "1.2" for n in (*data.leaves, *data.rows))


def test_sample_own_prefix_local(tmp_path):
    result = sample_build(tmp_path)
    assert not any(o.raw.startswith(f"{UNESTIMATED}:") for o in result.foreign[UNESTIMATED])
    assert ("Issue-9", "Issue-8") in result.inputs[UNESTIMATED].data.links


def test_sample_render_failure(tmp_path, monkeypatch):
    force_render(monkeypatch, lambda site, n: site == BUSY)
    result = sample_build(tmp_path)
    naming = [o for outcomes in result.foreign.values() for o in outcomes if o.target_site == BUSY]
    assert len(naming) == 4
    reason = NOT_BUILT.format(site=BUSY, reason="render error: ValueError: forced")
    assert {(o.status, o.reason) for o in naming} == {("unresolved", reason)}
    assert outcome(result, UNESTIMATED, f"{BUSY}:Issue-3").status == "unresolved"
    assert not any(f"{BUSY}.html" in href for page in result.pages.values() for href in page_links(page))
    written, paths, error = write_all(result)
    assert error is None
    assert written.strategic_error is None
    out = result.config.output_dir
    for path in paths:
        rel = path.relative_to(out).as_posix()
        # The home link (#90) apart, a page's one link out of the folder is the installation's own (#293); a data file has none.
        links = page_links(Path(path).read_text(encoding="utf-8"))
        assert [href for href in links if not lands(out, rel, href)] == [SAMPLE_LINK[1]] * rel.endswith(".html"), rel


# A WBS.md depends_on value: a bracket list's inside, or a scalar as devagent reads one, quoted or bare (#207).
DEPENDS_ON_RE = re.compile(
    r"""depends_on: (?:\[([^\]]*)\]|("[^"\n]*"|'[^'\n]*'|[^\s,{}\[\]"'](?:[^,{}\n]*[^\s,{}])?))""")


def stays(entry, site):
    """Whether strip_foreign keeps this depends_on entry of `site`, quoted or not."""
    return classify(entry.strip("\"'"), site).kind != "foreign"


def strip_foreign(copy):
    """Drop every foreign depends_on entry from the samples copy, in place: line numbers and keys stay, an
    emptied list is written [], a local scalar stays as it is written and a foreign one becomes []. The WBS.md
    pattern expects exactly one space after `depends_on:`, as the samples write it."""
    for site in sample_projects():
        path = copy / site / "WBS.md"
        if not path.is_file():
            continue
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue

        def keep(m, site=site):
            entries = [m.group(2)] if m.group(1) is None else [e.strip() for e in m.group(1).split(",") if e.strip()]
            kept = [e for e in entries if stays(e, site)]
            return m.group(0) if kept == entries else "depends_on: [" + ", ".join(kept) + "]"

        path.write_bytes(DEPENDS_ON_RE.sub(keep, text).encode("utf-8"))

    def strip(doc):  # the same edit in devagent's reading (#195), in the meta and in the node's own records (#207)
        for project in doc["projects"]:
            site = project["project"]
            for n in project["nodes"]:
                if "depends_on" in n["meta"]:
                    entries = meta_values(n["meta"]["depends_on"])
                    kept = [e for e in entries if stays(e, site)]
                    if kept != entries:  # else as it is: a local scalar stays a scalar
                        n["meta"]["depends_on"] = kept
                    n["depends_on"] = [d for d in n["depends_on"] if stays(d["raw"], site)]
        return hp.refresh_foreign(doc)

    hp.rewrite_document(copy, strip)


def stripped_build(tmp_path):
    copy = copy_samples(tmp_path)
    strip_foreign(copy)
    return build_all(load_config(copy / "gantry.sample.toml"), samples=copy)


def nodes_at(copy):
    """{(project, source_line): node} over the samples copy's document."""
    doc = json.loads(hp.document_path(copy).read_text(encoding="utf-8"))
    return {(project["project"], n["source_line"]): n for project in doc["projects"] for n in project["nodes"]}


def disagreeing(copy):
    """The (project, source_line) of each document node whose two dependency copies differ: its meta's
    depends_on entries and its own depends_on records (devagent's invariant I10)."""
    return [at for at, n in nodes_at(copy).items()
            if [d["raw"] for d in n["depends_on"]] != meta_values(n["meta"].get("depends_on"))]


# strip_foreign's cases (#207): {(site, WBS.md line): (the sample's depends_on text, the text planted over it,
# the planted meta, the meta after the strip, the WBS.md text after the strip)}.
PLANTED = {
    ("harbor", 7): ("[quarry:Issue-3]", "quarry:Issue-3", "quarry:Issue-3", [], "[]"),
    ("harbor", 9): ("[Issue-6]", "Issue-6", "Issue-6", "Issue-6", "Issue-6"),
    ("harbor", 15): ("[Issue-6]", "[]", [], [], "[]"),
    ("orchard", 8): ("[marsh:Issue-2]", "marsh:Issue-2", "marsh:Issue-2", [], "[]"),
    ("quarry", 6): ("[harbor:Issue-3]", "'harbor:Issue-3'", "harbor:Issue-3", [], "[]"),
    ("quarry", 12): ("[Issue-99, harbor:1.2]", '[Issue-99, "harbor:1.2"]', ["Issue-99", "harbor:1.2"],
                     ["Issue-99"], "[Issue-99]"),
    ("lighthouse", 12): ("[Issue-7]", '"Issue-7"', "Issue-7", "Issue-7", '"Issue-7"'),
    ("orchard", 11): ("[2.1, bakery:Issue-1]", "[2.1, bakery:Issue-1]", ["2.1", "bakery:Issue-1"], ["2.1"], "[2.1]"),
}


def plant_scalars(copy):
    """Write PLANTED's scalar, quoted and empty depends_on values into the samples copy: WBS.md and document."""
    for (site, line), (old, text, *_) in PLANTED.items():
        path = copy / site / "WBS.md"
        lines = path.read_bytes().split(b"\n")
        old, text = (f"depends_on: {value}".encode("utf-8") for value in (old, text))
        assert lines[line - 1].count(old) == 1, (site, line)
        lines[line - 1] = lines[line - 1].replace(old, text)
        path.write_bytes(b"\n".join(lines))

    def plant(doc):
        for (site, line), (_, _, meta, *_) in PLANTED.items():
            (n,) = [n for n in hp.named_project(doc, site)["nodes"] if n["source_line"] == line]
            n["meta"]["depends_on"] = meta
            n["depends_on"] = [d for d in n["depends_on"] if d["raw"] in meta_values(meta)]
        return hp.refresh_foreign(doc)

    hp.rewrite_document(copy, plant)
    assert disagreeing(copy) == []


def test_strip_foreign_keeps_a_scalar_a_scalar(tmp_path):
    copy = copy_samples(tmp_path)
    plant_scalars(copy)
    strip_foreign(copy)
    after = nodes_at(copy)
    want = {at: meta for at, (*_, meta, _) in PLANTED.items()}
    assert {at: after[at]["meta"]["depends_on"] for at in PLANTED} == want
    assert disagreeing(copy) == []


def test_strip_foreign_keeps_both_depends_on_copies_in_step(tmp_path):
    copy = copy_samples(tmp_path)
    strip_foreign(copy)
    assert disagreeing(copy) == []


def planted_lines(copy):
    """{(site, line): that WBS.md line of the samples copy} for each of PLANTED's lines."""
    return {(site, line): (copy / site / "WBS.md").read_text(encoding="utf-8").split("\n")[line - 1]
            for site, line in PLANTED}


def test_strip_foreign_drops_foreign_entries_in_the_wbs(tmp_path):
    copy = copy_samples(tmp_path)
    lines = planted_lines(copy)
    want = {at: lines[at].replace(f"depends_on: {old}", f"depends_on: {after}")
            for at, (old, *_, after) in PLANTED.items()}
    plant_scalars(copy)
    strip_foreign(copy)
    assert planted_lines(copy) == want


def test_strip_foreign_changes_only_foreign_entries_on_every_sample_line(tmp_path):
    copy = copy_samples(tmp_path)
    text = {path: path.read_bytes().split(b"\n") for path in sorted(copy.glob("*/WBS.md"))}
    kept = {}
    for (site, line), n in nodes_at(copy).items():
        if "depends_on" in n["meta"]:
            entries = n["meta"]["depends_on"]
            kept[(site, line)] = [e for e in entries if classify(e, site).kind != "foreign"]
            old, new = (f"depends_on: [{', '.join(es)}]".encode("utf-8") for es in (entries, kept[(site, line)]))
            lines = text[copy / site / "WBS.md"]
            assert lines[line - 1].count(old) == 1, (site, line)
            lines[line - 1] = lines[line - 1].replace(old, new)
    strip_foreign(copy)
    assert {path: path.read_bytes().split(b"\n") for path in text} == text
    after = nodes_at(copy)
    assert {at: after[at]["meta"]["depends_on"] for at in kept} == kept


def svg_kinds(t, skip):
    """(tag, classes) counts in the network figure; a lane's "+N unlinked"
    line is left out, as its count is checked lane by lane."""
    (net,) = find(t, "svg", ["net"])
    kinds = Counter()
    for i in find(t, within=net):
        if "lane-free" in t.elements[i]["classes"] and text_of(t, i).endswith(" unlinked"):
            continue
        if not skip(i):
            kinds[(t.elements[i]["tag"], tuple(c for c in t.elements[i]["classes"] if c != "xsite"))] += 1
    return kinds


def node_x(t):
    return {t.elements[i]["attrs"]["data-item"]: t.elements[find(t, "rect", ["box"], within=i)[0]]["attrs"]["x"]
            for i in find(t, "g", ["node"])}


def test_schedule_unchanged_without_foreign(tmp_path):
    a, b = sample_build(tmp_path / "a"), stripped_build(tmp_path / "b")
    assert sum(len(o) for o in a.foreign.values()) == 10 and sum(len(o) for o in b.foreign.values()) == 0
    assert set(a.pages) == set(b.pages)
    extras = 0
    for site in a.pages:
        ma, mb = model_of(a, site), model_of(b, site)
        assert ma["schedule"] == mb["schedule"], site
        assert ma["finish_day"] == mb["finish_day"], site
        # The figures, not the prose: a foreign-only site words its no-chain summary apart.
        assert re.findall(r"\d+", ma["summary"]) == re.findall(r"\d+", mb["summary"]), site
        assert (ma["totals"], ma["unestimated"]) == (mb["totals"], mb["unestimated"]), site
        only = ma["network"].pop("foreign_only")
        assert mb["network"].pop("foreign_only") == []
        assert ma["network"] == mb["network"], site
        for la, lb in zip(ma["lanes"], mb["lanes"], strict=True):
            mine = sum(by_key(ma)[k]["lane"] == ma["lanes"].index(la) for k in only)
            assert la["unlinked"] == lb["unlinked"] - mine, (site, la["key"])
        ta, tb = tree(a.pages[site]), tree(b.pages[site])
        xa, xb = node_x(ta), node_x(tb)
        assert {k: xa[k] for k in xb} == xb, site
        first = GUT + (COLW - BW) / 2
        assert set(xa) - set(xb) == set(only), site
        assert all(float(xa[k]) == first for k in only), site
        extras += len(only)

        def skip(i, ta=ta, only=set(only), grew=bool(only) and not mb["network"]["length"]):
            chain = [i, *ancestors(ta, i)]
            for j in chain:
                el = ta.elements[j]
                if el["tag"] == "g" and "node" in el["classes"] and el["attrs"].get("data-item") in only:
                    return True
                # The foreign boxes, their links and the flagged leaf's corner mark (#106).
                if ({"fbox", "fedge", "xmark"} & set(el["classes"])) or el["attrs"].get("id") == "arrow-foreign":
                    return True
            el = ta.elements[i]
            # A network with no column of its own gains column 1 for its foreign-only leaves.
            return grew and ({"col-num", "col-rule"} & set(el["classes"]) != set())

        assert svg_kinds(ta, skip) == svg_kinds(tb, lambda i: False), site
    assert extras > 0


# A leaf's href, or a page's alone: a requirements row's ID on another built site links its page (#21).
HREF_RE = re.compile(r"[A-Za-z0-9_.~%-]+\.html(#leaf-[A-Za-z0-9_.~%-]+)?")


def test_sample_hrefs_form_and_land(tmp_path, monkeypatch):
    code, out, _, err = demo_build(tmp_path, monkeypatch)
    assert code == 0, err
    hrefs = 0
    for page in sorted((out / "sites").glob("*.html")):
        rel = f"sites/{page.name}"
        for href in content_links(page.read_text(encoding="utf-8")):
            assert HREF_RE.fullmatch(href), (rel, href)
            assert lands(out, rel, href), (rel, href)
            hrefs += 1
    assert hrefs == 8  # #68's six, quarry's leaf on lighthouse's panel and lighthouse's FR-2 row on quarry's (#21)


# --- the docs (Task 7) ----------------------------------------------------------------


def test_doc_pins():
    doc = (ROOT / "docs" / "worksite-page.md").read_bytes().decode("utf-8")
    for text in (*MESSAGES.values(), NOT_BUILT, NO_ISSUE):
        assert f"`{text}`" in doc, text
    for kind in MESSAGES:
        assert re.search(rf"^\| `{kind}` \|", doc, re.M), kind
    for stale in ("does not resolve another site's leaves yet", "stays unresolved and unreported",
                  "for a later cross-site view"):
        assert stale not in doc, stale
    assert "check_portfolio" in doc


# --- final-review fixes ----------------------------------------------------------------

POINTS_RE = re.compile(r"[ML](-?[0-9.]+),(-?[0-9.]+)")


def node_rects(t):
    out = {}
    for i in find(t, "g", ["node"]):
        a = t.elements[find(t, "rect", ["box"], within=i)[0]]["attrs"]
        out[t.elements[i]["attrs"]["data-item"]] = (float(a["x"]), float(a["y"]), float(a["width"]),
                                                      float(a["height"]))
    return out


def crosses(seg, rect):
    (x1, y1), (x2, y2) = seg
    rx, ry, w, h = rect
    lo_x, hi_x, lo_y, hi_y = min(x1, x2), max(x1, x2), min(y1, y2), max(y1, y2)
    return lo_x < rx + w and hi_x > rx and lo_y < ry + h and hi_y > ry


def check_fedges(page):
    """Each box's link (full form) keeps clear of every leaf box and ends at its own leaf's left edge;
    the leaves waiting in one lane and column each have a line of their own."""
    t = tree(page)
    rects = node_rects(t)
    lines = {}
    for i in find(t, "path", ["fedge"]):
        if "e-wave" in t.elements[i]["classes"]:
            continue
        attrs = t.elements[i]["attrs"]
        own = attrs["data-v"]
        pts = [tuple(map(float, m)) for m in POINTS_RE.findall(attrs["d"])]
        segs = list(zip(pts, pts[1:]))
        assert all(a[0] == b[0] or a[1] == b[1] for a, b in segs), attrs["d"]
        for seg in segs:
            assert not any(crosses(seg, r) for r in rects.values()), (own, attrs["d"])
        rx, ry, _, h = rects[own]
        end = pts[-1]
        assert end[0] == rx - 2 and ry < end[1] < ry + h, (own, attrs["d"])
        lines.setdefault(own, []).extend((a[0], min(a[1], b[1]), max(a[1], b[1])) for a, b in segs if a[0] == b[0])
    # Two leaves' lines never run along each other: one x, overlapping spans.
    for own, mine in lines.items():
        for other, theirs in lines.items():
            if own != other:
                for x, lo, hi in mine:
                    assert not any(x == x2 and lo < hi2 and lo2 < hi for x2, lo2, hi2 in theirs), (own, other)
    return len(lines)


def test_fedges_keep_clear_of_other_leaves(tmp_path):
    result = sample_build(tmp_path)
    assert check_fedges(result.pages[OWN_UNIT]) == 5
    assert check_fedges(result.pages[UNESTIMATED]) == 2
    t = tree(result.pages[OWN_UNIT])
    titles = [text_of(t, find(t, "title", within=i)[0]) for i in fboxes(t)]
    keys = {x.key for x in result.inputs[OWN_UNIT].data.leaves}
    assert all(title.split(" waits on ")[0] in keys for title in titles), titles


def test_xsite_focus_ring_wins():
    # No rule selects .xsite (test_xsite_css_keeps_state_cues), so nothing outranks the ring.
    ((_, ring),) = rules_with(".node:focus-visible .outline")
    assert {"stroke", "stroke-width"} <= set(ring)


def test_rerender_keeps_rows(tmp_path, monkeypatch):
    # alpha waits on beta; beta fails once, so alpha's page is re-rendered (#173).
    calls = force_render(monkeypatch, lambda site, n: site == "beta")
    config = tree_config(tmp_path, {
        "alpha": WAIT_ON_BETA,
        "beta": GOOD_BETA,
    })
    (tmp_path / "0" / "Issue-1").mkdir()
    (tmp_path / "0" / "Issue-1" / "checklist.md").write_bytes(
        b"## Revision 1\n\n- [x]  0. pull\n- [x]  2. draft\n- [ ]  9. implement\n- [ ] 24. cleanup\n")
    result = build_all(config)
    assert calls == {"alpha": 2, "beta": 1}
    (leaf,) = result.page_models["alpha"]["leaves"]
    assert (leaf["phases"], leaf["phases_why"]) == (["done", "current", "none", "none", "ahead"], None)
    assert not [line for line in result.page_models["alpha"]["panel"] if line.startswith("Phase rows")]
    # The re-rendered page draws the row (B2).
    page = result.pages["alpha"]
    assert page.count('<g class="ph-cell ph-') == 5 + 8  # the row and the legend swatches
    assert "phases: plan done; implement current; check, merge not in this workflow; wrap up ahead" in page


# --- every cue, alone and with the flag (#106) ------------------------------------------------

CUES6 = ("st-wip", "crit", "near", "st-stuck", "st-blocked", "st-parked")


def matrix_cue(leaf):
    """The one CUES6 cue a matrix leaf stands for: a slack class on a pending leaf, a state on a free one."""
    if leaf["sc"] == "st-pending" and leaf["sclass"] in CUES6:
        return leaf["sclass"]
    if leaf["sclass"] == "free" and leaf["sc"] in CUES6:
        return leaf["sc"]
    return None


def matrix_leaves():
    return {leaf["key"]: leaf for leaf in worksite.page_model("alpha", state_matrix_site(),
                                                               default_unit_hours=24)["leaves"]}


def test_state_matrix_covers_every_combination():
    leaves = matrix_leaves()
    full = [leaf for leaf in leaves.values() if leaf["wave_full"]]
    cells = {(matrix_cue(leaf), leaf["other_site"] is not None) for leaf in full} - {(None, False), (None, True)}
    assert cells == {(cue, xsite) for cue in CUES6 for xsite in (False, True)}
    compact = {k: leaf for k, leaf in leaves.items() if not leaf["wave_full"]}
    flagged = {leaf["hours"] for leaf in compact.values() if leaf["other_site"] is not None}
    assert {0.25, 1.0} <= flagged and max(flagged) >= 16
    local = [leaf for leaf in compact.values() if leaf["other_site"] is None]
    assert any(leaf["mc"] and "m-other" not in leaf["mc"] for leaf in local)
    assert any(leaf["mc"] is None for leaf in local)
    assert any(leaf["models"] == [None, "opus"] for leaf in local)
    # A full thinking-only box and the widest top line: P0 and three-digit hours.
    assert any(leaf["wave_full"] and leaf["models"] == ["sonnet", None] for leaf in leaves.values())
    assert any(leaf["wave_full"] and leaf["priority"] == "P0" and leaf["hours"] >= 100 for leaf in leaves.values())
    # The bars: every state, and a short (2 h or less) stuck, blocked and parked bar.
    assert {leaf["sc"] for leaf in leaves.values()} >= {"st-wip", "st-stuck", "st-blocked", "st-parked"}
    assert {leaf["sc"] for leaf in leaves.values() if leaf["hours"] <= 2 and leaf["wave_full"]} >= {
        "st-stuck", "st-blocked", "st-parked"}


def rule_holding(member):
    """(selector members, props) of the one worksite rule whose list holds `member`."""
    found = rules_with(member)
    assert len(found) == 1, (member, found)
    return found[0]


def test_stuck_parked_differ_without_colour():
    colour = {"stroke", "fill", "color"}
    looks = {}
    for state in ("st-stuck", "st-parked"):
        members, props = rule_holding(f".node.{state} .outline")
        # The legend swatch is drawn by the same rule.
        assert f".sk-o.{state}" in members
        looks[state] = {k: v for k, v in props.items() if k not in colour}
    assert looks["st-stuck"] != looks["st-parked"]
    assert (looks["st-stuck"]["stroke-dasharray"], looks["st-parked"]["stroke-dasharray"]) == ("6 3", "8 3 2 3")


def matrix_nodes():
    t = tree(state_matrix_page())
    leaves = matrix_leaves()
    nodes = {t.elements[i]["attrs"]["data-item"]: i for i in find(t, "g", ["node"])}
    return t, leaves, nodes


def test_xsite_marks_in_both_forms():
    t, leaves, nodes = matrix_nodes()
    (net,) = find(t, "svg", ["net"])
    assert "mode-wave" in t.elements[net]["classes"]
    counts = Counter()
    for key, i in nodes.items():
        flagged, compact = leaves[key]["other_site"] is not None, not leaves[key]["wave_full"]
        (full,) = find(t, "g", ["full-form"], within=i)
        marks = find(t, "path", ["xmark"], within=i)
        if not flagged:
            assert marks == [], key
        else:
            (outline,) = find(t, "rect", ["outline"], within=full)
            (box_mark,) = find(t, "path", ["xmark"], within=full)
            assert box_mark > outline, key
            if compact:
                (form,) = find(t, "g", ["dot-form"], within=i)
                assert len(find(t, "path", ["xmark"], within=form)) == 1, key
        counts[(flagged, compact)] += 1
    assert counts[(True, False)] >= 6 and counts[(True, True)] >= 3
    assert counts[(False, False)] >= 6 and counts[(False, True)] >= 1


def path_points(d):
    return [(float(a), float(b)) for a, b in re.findall(r"(-?[\d.]+),(-?[\d.]+)", d)]


def test_xsite_mark_geometry():
    t, leaves, nodes = matrix_nodes()
    assert worksite.XMARK_GAP > 4
    for key in ("C2", "Nx", "S-parkedx"):
        (full,) = find(t, "g", ["full-form"], within=nodes[key])
        (outline,) = find(t, "rect", ["outline"], within=full)
        a = t.elements[outline]["attrs"]
        x, yy, bw = float(a["x"]), float(a["y"]), float(a["width"])
        (mark,) = find(t, "path", ["xmark"], within=full)
        pts = path_points(t.elements[mark]["attrs"]["d"])
        assert all(px >= x + bw - 12 and py <= yy + 12 for px, py in pts), key
        assert max(py for _, py in pts) < yy + 30.5
        # The left edge runs from the top-left vertex to the lowest one; below yy + 4 it is right of x + BW - 8.
        (lx, ly), (bx, by) = min(pts, key=lambda p: (p[0], p[1])), max(pts, key=lambda p: (p[1], -p[0]))
        at4 = lx + (bx - lx) * (yy + 4 - ly) / (by - ly)
        assert at4 >= x + bw - 8 - 1e-6, key
    for key in ("D-quarter", "D-one", "D-big"):
        (form,) = find(t, "g", ["dot-form"], within=nodes[key])
        (circle,) = find(t, "circle", ["dot"], within=form)
        a = t.elements[circle]["attrs"]
        cx, cy, r = float(a["cx"]), float(a["cy"]), float(a["r"])
        (mark,) = find(t, "path", ["xmark"], within=form)
        pts = path_points(t.elements[mark]["attrs"]["d"])
        # The hypotenuse is the edge between the two vertices that do not hold the right angle.
        corner = max(pts, key=lambda p: (p[0], -p[1]))
        (p, q) = [pt for pt in pts if pt != corner]
        mid = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        assert abs(((mid[0] - cx) ** 2 + (mid[1] - cy) ** 2) ** 0.5 - (max(r, 3) + worksite.XMARK_GAP)) <= 0.1, key
        assert max(py for _, py in pts) < cy - 0.6 and min(px for px, _ in pts) > cx, key
