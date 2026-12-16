"""gantry/trace.py: `satisfies:` read from parsed leaves, the catalog and the
per-site trace (#19). Every fixture is inline: leaves are built with parsed meta
values, as devagent's portfolio JSON holds them, and no WBS.md is read."""

import re
import time
from dataclasses import fields, replace
from pathlib import Path

import pytest

import helpers_portfolio as hp
from gantry import requirements
from gantry.config import load_config
from gantry.model import FINISHED_GLYPHS, STATE_GLYPHS, Leaf
from gantry.portfolio_file import PortfolioEntry
from gantry.requirements import ReportEntry, ReqId
from gantry.sites import config_roots, load_sites
from gantry.trace import (FIELDS, INSTALLATION_SCOPE, LEAF_SOURCE, MESSAGES, TRACE_KINDS, UNSERVED_SCOPE, WHY, Catalog,
                          ForeignLeaf, Serving, SiteTrace, TraceReport, UseCase, _misses, build_site_trace,
                          load_catalog, objective_ids, satisfies_ids)
from gantry.portfolio_json import tag
from helpers_config import write_site_tree
from sample_roles import BUSY, OWN_UNIT, SMALL
from test_build import heading_slugs
from test_samples import GANTRY_SAMPLE, md_tables


def leaf(key, line, glyph=" ", **meta):
    """A parsed leaf; `meta` values are as devagent parses them (a str, or a list for
    bracket text) and are tagged as gantry/portfolio_json.py stores them."""
    return raw_leaf(key, line, glyph, **{key_: tag(value) for key_, value in {"issue": key, **meta}.items()})


def raw_leaf(key, line, glyph=" ", **meta):
    """A leaf whose `meta` values are raw str texts: the never-raises defences on str values."""
    return Leaf(key, key, str(line), key, glyph, STATE_GLYPHS[glyph], glyph not in FINISHED_GLYPHS, None, (),
                {"issue": key, **meta}, None, line)


def tree(tmp_path, sites, portfolio=None, br=None, tail="", **raw):
    """An installation in tmp_path: `sites` maps a site name to its requirements
    text (written to <name>.md beside the config), or None for a site with no
    requirements key. `portfolio` is the portfolio file's BR-section text."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    tables = []
    for name, text in sites.items():
        if text is not None:
            (tmp_path / f"{name}.md").write_bytes(text.encode("utf-8"))
            tables.append(f'[site.{name}]\nrequirements = "{name}.md"\n')
    if br is not None:
        tables.append(f'[requirements]\nbr_namespace = "{br}"\n')
    if portfolio is not None:
        (tmp_path / "portfolio.md").write_bytes(("# P\n\n## Business requirements\n\n" + portfolio).encode("utf-8"))
        raw.setdefault("portfolio_file", '"portfolio.md"')
    return write_site_tree(tmp_path, {name: hp.source(b"# x\n") for name in sites}, tail="".join(tables) + tail, **raw)


def catalog(config_path) -> Catalog:
    c = load_config(config_path)
    return load_catalog(config_roots(c), c, load_sites(c)[0])


def message(kind, **fields_):
    return MESSAGES[kind].format(**fields_)


def entries(report_field):
    return [(e.kind, e.source, e.line) for e in report_field]


def rid(text):
    return requirements.parse_id(text)


# --- Task 1: the model and satisfies_ids ------------------------------------------


def test_model_field_lists():
    assert [f.name for f in fields(TraceReport)] == [
        "unreadable", "malformed", "duplicate", "misplaced", "cycle", "undefined", "unserved", "unserved_scope",
        "untraced", "sites_not_read", "undefined_foreign"]
    assert [f.name for f in fields(SiteTrace)] == ["site", "in_trace", "leaf_ids", "serving", "use_cases", "report",
                                                   "unresolved", "foreign"]
    assert [f.name for f in fields(ForeignLeaf)] == ["site", "key", "line", "issue", "title", "state", "open", "ids",
                                                     "serves", "objective_only"]
    assert [f.name for f in fields(Serving)] == ["leaf", "how", "gating"]
    assert UNSERVED_SCOPE == "site"
    assert INSTALLATION_SCOPE == "installation"
    assert LEAF_SOURCE == "WBS.md"


def test_fields_partition_kinds():
    assert list(FIELDS) == ["unreadable", "malformed", "duplicate", "misplaced", "cycle", "undefined"]
    kinds = [kind for held in FIELDS.values() for kind in held]
    assert len(kinds) == len(set(kinds))
    assert set(kinds) == set(requirements.REPORT_KINDS) | set(TRACE_KINDS)
    assert set(TRACE_KINDS) <= set(MESSAGES)


NS = frozenset({"gantry", "life"})


# devagent parses the bracketed forms (bare or quoted entries) as a list and the
# scalar forms (bare or quoted) as a str.
@pytest.mark.parametrize("raw, ids", [
    (["gantry:FR-1", "gantry:QA-2"], ["gantry:FR-1", "gantry:QA-2"]),
    ("gantry:FR-1", ["gantry:FR-1"]),
], ids=["list", "str"])
@pytest.mark.verifies("gantry:FR-20")
def test_satisfies_forms_agree(raw, ids):
    got, problems = satisfies_ids(leaf("L1", 2, satisfies=raw), NS)
    assert problems == []
    assert got == [rid(i) for i in ids]


def test_satisfies_malformed_reported_and_ignored():
    got, problems = satisfies_ids(leaf("L1", 3, satisfies=["FR-1", "gantry:FR-01", "a:b:FR-1", "gantry:FR-2"]), NS)
    assert got == [rid("gantry:FR-2")]
    assert entries(problems) == [("malformed_satisfies", LEAF_SOURCE, 3)] * 3
    assert [p.message for p in problems] == [message("malformed_satisfies", entry=e)
                                             for e in ("FR-1", "gantry:FR-01", "a:b:FR-1")]


def test_satisfies_unbracketed_list_reported():
    got, problems = satisfies_ids(leaf("L1", 4, satisfies="gantry:FR-1", gantry="QA-2"), NS)
    assert got == [rid("gantry:FR-1")]
    assert entries(problems) == [("unbracketed_list", LEAF_SOURCE, 4)]
    assert problems[0].message == message("unbracketed_list", key="gantry")
    # Controls: the key is no known namespace; no satisfies key at all.
    assert satisfies_ids(leaf("L1", 4, satisfies="gantry:FR-1", gantry="QA-2"), frozenset({"life"})) == (
        [rid("gantry:FR-1")], [])
    assert satisfies_ids(leaf("L2", 5, gantry="QA-2"), NS) == ([], [])


@pytest.mark.verifies("gantry:FR-20")
def test_satisfies_from_parsed_meta():
    data = hp.site(hp.node("a", issue="Issue-7", satisfies="a:FR-1", a="QA-2"),
                   hp.node("b", issue="Issue-8", satisfies=["a:FR-1", "a:QA-2"]), name="a")
    first, second = data.leaves
    ids, problems = satisfies_ids(first, frozenset({"a"}))
    assert ids == [rid("a:FR-1")]
    assert [(p.kind, p.message) for p in problems] == [("unbracketed_list", message("unbracketed_list", key="a"))]
    assert satisfies_ids(second, frozenset({"a"})) == ([rid("a:FR-1"), rid("a:QA-2")], [])


@pytest.mark.parametrize("meta, keys, extra, reported", [
    ({"issue": "Issue-3", "satisfies": ["lighthouse:FR-1"]}, ["issue", "satisfies"], {"issue"}, []),
    ({"issue": "Issue-3", "satisfies": "lighthouse:FR-1"}, ["issue", "satisfies"], {"issue"}, []),
    ({"satisfies": ["lighthouse:FR-1"], "est": "2h"}, ["satisfies", "est"], {"est"}, []),
    ({"issue": "Issue-3", "satisfies": "lighthouse:FR-1", "harbor": "FR-2"}, ["issue", "satisfies", "harbor"], {"harbor"},
     ["harbor"]),
    ({"issue": "Issue-3", "satisfies": "lighthouse:FR-1", "harbor": "FR-2"}, ["issue", "satisfies", "harbor"], {"harbor", "issue"},
     ["harbor"]),
    ({"satisfies": "lighthouse:FR-1", "issue": "Issue-3", "harbor": "x"}, ["satisfies", "issue", "harbor"], {"harbor"}, []),
    ({"satisfies": "lighthouse:FR-1", "est": "2h"}, ["satisfies", "est"], {"est"}, ["est"]),
    ({"issue": "Y", "satisfies": "lighthouse:FR-1"}, ["issue", "satisfies"], {"issue"}, []),
    ({"satisfies": "lighthouse:FR-1", "objective": "lighthouse:FR-1"}, ["satisfies", "objective"], {"objective"},
     ["objective"]),
    ({"satisfies": "lighthouse:FR-1", "typo": "FR-2", "harbor": "FR-3"}, ["satisfies", "typo", "harbor"], {"harbor"}, []),
    ({"issue": "Y", "satisfies": "lighthouse:FR-1", "est": "2h"}, ["issue", "satisfies", "est"], {"est"}, ["est"]),
    ({"satisfies": ["lighthouse:FR-1"], "lighthouse": "FR-2"}, ["satisfies", "lighthouse"], set(), []),
], ids=["ac1", "ac2", "ac3", "ac4", "ac4-one-key", "ac5", "limit-est", "limit-repeat", "objective-site",
        "limit-unknown-second", "repeat-shifts", "limit-closed-bracket"])
def test_unbracketed_list_only_directly_after_a_scalar_satisfies(meta, keys, extra, reported):
    # Only the key read directly after a satisfies that is not a bracketed list counts (#114). The limit-* legs
    # are the known limits that docs/requirements-format.md states. devagent keeps one value of a repeated key,
    # so limit-repeat and repeat-shifts hold no repeat any more; their ids name the written text they came from.
    parsed = hp.site(hp.node("Leaf", **meta), name="lighthouse").leaves[0]
    assert list(parsed.meta) == keys
    ids, problems = satisfies_ids(parsed, frozenset({"lighthouse", *extra}))
    assert ids == [rid("lighthouse:FR-1")]
    assert [(p.kind, p.message) for p in problems] == [("unbracketed_list", message("unbracketed_list", key=k))
                                                       for k in reported]


def test_satisfies_absent_empty_and_repeat():
    assert satisfies_ids(leaf("L1", 2), NS) == ([], [])
    assert satisfies_ids(leaf("L1", 2, satisfies=[]), NS) == ([], [])
    assert satisfies_ids(leaf("L1", 2, satisfies=["a:FR-1", "a:FR-1"]), NS) == ([rid("a:FR-1")], [])
    ids, problems = satisfies_ids(leaf("L1", 2, satisfies="open"), NS)
    assert ids == []
    assert [(p.kind, p.message) for p in problems] == [
        ("malformed_satisfies", message("malformed_satisfies", entry="open"))]


# --- Task 2: the catalog -----------------------------------------------------------


def test_catalog_reads_in_trace_sites_and_brs(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n", "beta": "- SR-1: b\n", "gamma": None},
                       portfolio="- BR-1: one\n"))
    assert list(cat.sets) == ["alpha", "beta", "life"]
    assert "alpha:FR-1" in cat.sets["alpha"].requirements
    assert "beta:SR-1" in cat.sets["beta"].requirements
    assert list(cat.sets["life"].requirements) == ["life:BR-1"]
    assert cat.br_namespace == "life"
    assert cat.namespaces == frozenset({"alpha", "beta", "gamma", "life"})
    assert cat.portfolio_set
    assert cat.portfolio_report == ()
    assert cat.link_report == {}
    assert cat.in_trace("alpha") and cat.in_trace("beta")
    assert not cat.in_trace("gamma") and not cat.in_trace("life")


def test_catalog_br_namespace_from_config(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n"}, portfolio="- BR-1: one\n", br="ops"))
    assert list(cat.sets) == ["alpha", "ops"]
    assert cat.namespaces == frozenset({"alpha", "ops"})


def test_catalog_without_portfolio_file(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n"}))
    assert "life" not in cat.sets
    assert not cat.portfolio_set
    assert cat.lookup(ReqId("life", "BR", 1)) == (None, WHY["no_portfolio"])


def test_catalog_unreadable_requirements_file(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": None}, tail='[site.alpha]\nrequirements = "missing.md"\n'))
    assert cat.sets["alpha"].requirements == {}
    assert [e.kind for e in cat.sets["alpha"].report] == ["unreadable"]
    assert cat.in_trace("alpha")
    assert cat.lookup(rid("alpha:FR-1")) == (None, WHY["unreadable"].format(ns="alpha"))


def test_catalog_portfolio_report_is_br_only(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n"}, portfolio="- BR-1: a\n- BR-1: b\n"))
    assert [(e.kind, e.section) for e in cat.portfolio_report] == [("duplicate_id", "business requirements")]
    assert cat.lookup(rid("life:BR-2")) == (None, WHY["not_in_portfolio"].format(rid="life:BR-2"))


def test_catalog_portfolio_unreadable(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n"}, portfolio_file='"nope.md"'))
    assert [(e.kind, e.section) for e in cat.portfolio_report] == [("portfolio_unreadable", None)]
    assert cat.portfolio_set
    assert cat.sets["life"].requirements == {}
    assert cat.lookup(rid("life:BR-1")) == (None, WHY["portfolio_unreadable"])


def test_catalog_br_section_hidden_by_a_comment(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "hidden.md").write_bytes(b"# P\n\n<!-- note\n\n## Business requirements\n\n- BR-1: x\n")
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n"}, portfolio_file='"hidden.md"'))
    assert "malformed_comment" in [e.kind for e in cat.portfolio_report]
    assert cat.lookup(rid("life:BR-1")) == (
        None, "the portfolio file has no '## Business requirements' section outside a fence or comment")


def test_catalog_portfolio_without_br_section(tmp_path):
    # A mis-cased heading: the BR-1 line is there, but no section is read.
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "nobr.md").write_bytes(b"# P\n\n## Business Requirements\n\n- BR-1: x\n")
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n"}, portfolio_file='"nobr.md"'))
    assert [e.kind for e in cat.portfolio_report] == ["no_br_section"]
    assert cat.lookup(rid("life:BR-1")) == (None, WHY["no_br_section"])


def test_lookup_reasons(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n", "beta": "- SR-1: b\n", "gamma": None},
                       portfolio="- BR-1: one\n"))
    found, why = cat.lookup(rid("alpha:FR-1"))
    assert (found.id, why) == (rid("alpha:FR-1"), None)
    assert cat.lookup(rid("life:BR-1"))[0].layer == "BR"
    assert cat.lookup(rid("alpha:FR-9")) == (None, WHY["not_in_file"].format(ns="alpha", rid="alpha:FR-9"))
    assert cat.lookup(rid("gamma:FR-1")) == (None, WHY["no_file"].format(ns="gamma"))
    assert cat.lookup(rid("zeta:FR-1")) == (None, WHY["not_a_site"].format(ns="zeta"))
    assert cat.lookup(rid("life:BR-9")) == (None, WHY["not_in_portfolio"].format(rid="life:BR-9"))


def test_misses_read_status_not_report(tmp_path):
    # The reasons come from the status fields, never from report kinds.
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n"}, portfolio="- BR-1: one\n"))
    sets, p = dict(cat.sets), cat.portfolio
    unreadable_entry = ReportEntry("x", None, "unreadable", "why")

    def why(sets_, portfolio, rid_text):
        found = replace(cat, sets=sets_, miss=_misses(sets_, "life", portfolio))
        return found.lookup(rid(rid_text))[1]

    alpha = sets["alpha"]
    assert why({**sets, "alpha": replace(alpha, readable=False, report=[])}, p, "alpha:FR-9") == \
        WHY["unreadable"].format(ns="alpha")
    assert why({**sets, "alpha": replace(alpha, readable=True, report=[unreadable_entry])}, p, "alpha:FR-9") == \
        WHY["not_in_file"].format(ns="alpha", rid="alpha:FR-9")
    assert why(sets, replace(p, readable=False, report=[]), "life:BR-9") == WHY["portfolio_unreadable"]
    stale = PortfolioEntry("portfolio_unreadable", None, None, None, "why")
    assert why(sets, replace(p, readable=True, report=[stale]), "life:BR-9") == \
        WHY["not_in_portfolio"].format(rid="life:BR-9")
    assert why(sets, replace(p, br_section=False), "life:BR-9") == WHY["no_br_section"]


def test_sample_catalog_resolves_br_id():
    cat = catalog(GANTRY_SAMPLE)
    assert list(cat.sets) == [OWN_UNIT, SMALL, "life"]  # orchard is in the trace too (#71)
    assert list(cat.sets["life"].requirements) == ["life:BR-1", "life:BR-2", "life:BR-3"]
    assert cat.portfolio_report == ()
    assert cat.lookup(ReqId("life", "BR", 2))[0].layer == "BR"


# --- Task 3: cross-namespace links and cross-file cycles ----------------------------


def source_of(cat, key):
    return cat.lookup(rid(key))[0].source


def test_cross_namespace_link_undefined(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a {refines: ferry:SR-2}\n- UC-1: u {needs: [zeta:FR-1]}\n",
                                  "ferry": "- SR-1: s\n"}))
    src = source_of(cat, "alpha:FR-1")
    assert list(cat.link_report) == ["alpha"]
    assert cat.link_report["alpha"] == (
        ReportEntry(src, 1, "undefined_cross_link",
                    message("undefined_cross_link", key="refines", rid="ferry:SR-2",
                            why=WHY["not_in_file"].format(ns="ferry", rid="ferry:SR-2"))),
        ReportEntry(src, 2, "undefined_cross_link",
                    message("undefined_cross_link", key="needs", rid="zeta:FR-1", why=WHY["not_a_site"].format(ns="zeta"))),
    )
    # The reader reports no own-namespace miss for either link.
    assert cat.sets["alpha"].report == []


def test_cross_namespace_link_defined_not_reported(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a {refines: ferry:SR-1}\n", "ferry": "- SR-1: s\n"}))
    assert cat.link_report == {}


def test_cross_file_refines_cycle_reported_once(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a {refines: beta:SR-1}\n",
                                  "beta": "- SR-1: b {refines: alpha:FR-1}\n"}))
    assert cat.link_report == {"alpha": (
        ReportEntry(source_of(cat, "alpha:FR-1"), 1, "refines_cycle",
                    "cross-file refines cycle: alpha:FR-1 -> beta:SR-1 -> alpha:FR-1"),)}


def test_cross_file_cycle_headed_by_first_in_catalog_order(tmp_path):
    # beta is listed first, so the cycle is written from beta's member, though
    # alpha's member has the earlier line (the reader's rule would pick it).
    cat = catalog(tree(tmp_path, {"beta": "- SR-1: x\n- SR-2: b {refines: alpha:FR-1}\n",
                                  "alpha": "- FR-1: a {refines: beta:SR-2}\n"}))
    assert [(e.kind, e.source, e.line, e.message) for e in cat.link_report["beta"]] == [
        ("refines_cycle", source_of(cat, "beta:SR-2"), 2,
         message("refines_cycle", chain="beta:SR-2 -> alpha:FR-1 -> beta:SR-2"))]
    assert list(cat.link_report) == ["beta"]


def test_link_report_same_line_orders_by_kind(tmp_path):
    # One line carries a cross-file cycle and an undefined cross link: the
    # reader's kinds (refines_cycle) sort before the trace's own.
    cat = catalog(tree(tmp_path, {"alpha": "- UC-1: u {refines: beta:SR-1, needs: [zeta:FR-1]}\n",
                                  "beta": "- SR-1: s {refines: alpha:UC-1}\n"}))
    assert [(e.line, e.kind) for e in cat.link_report["alpha"]] == [
        (1, "refines_cycle"), (1, "undefined_cross_link")]


def test_link_report_same_line_keeps_link_order(tmp_path):
    # Same line, same kind: the entries keep refines-then-needs link order.
    cat = catalog(tree(tmp_path, {"alpha": "- UC-1: u {refines: zeta:SR-1, needs: [zeta:FR-2, zeta:FR-1]}\n"}))
    why = WHY["not_a_site"].format(ns="zeta")
    assert [(e.line, e.kind, e.message) for e in cat.link_report["alpha"]] == [
        (1, "undefined_cross_link", message("undefined_cross_link", key=key, rid=target, why=why))
        for key, target in (("refines", "zeta:SR-1"), ("needs", "zeta:FR-2"), ("needs", "zeta:FR-1"))]


def test_no_cross_file_cycle_through_a_business_requirement(tmp_path):
    # A project file cannot link into br_namespace (the reader's misplaced), so
    # a cycle through a business requirement never forms across files.
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a {refines: life:BR-1}\n"},
                       portfolio="- BR-1: x {refines: alpha:FR-1}\n"))
    assert [e.kind for e in cat.sets["alpha"].report] == ["misplaced"]
    assert cat.link_report == {}


def test_within_file_cycle_not_double_reported(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a {refines: FR-2}\n- FR-2: b {refines: FR-1}\n"}))
    assert [e.kind for e in cat.sets["alpha"].report] == ["refines_cycle"]
    assert cat.link_report == {}


def test_br_links_stay_on_the_catalog(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n"}, portfolio="- BR-1: x {refines: alpha:FR-9}\n"))
    assert cat.link_report == {"life": (
        ReportEntry("the portfolio file", 5, "undefined_cross_link",
                    message("undefined_cross_link", key="refines", rid="alpha:FR-9",
                            why=WHY["not_in_file"].format(ns="alpha", rid="alpha:FR-9"))),)}


# --- Task 4: build_site_trace --------------------------------------------------------


def undefined_why(report_field):
    return [e.message for e in report_field]


def test_undefined_leaf_id_reasons(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n", "gamma": None}, portfolio="- BR-1: b\n"))
    leaves = [leaf("L1", 2, satisfies="alpha:FR-9"), leaf("L2", 3, satisfies="gamma:FR-1"),
              leaf("L3", 4, satisfies="zeta:FR-1"), leaf("L4", 5, satisfies="life:BR-9"),
              leaf("L5", 6, satisfies=["alpha:FR-1", "life:BR-1"])]
    t = build_site_trace("alpha", leaves, cat)
    assert t.site == "alpha" and t.in_trace
    assert t.leaf_ids == {"L5": (rid("alpha:FR-1"), rid("life:BR-1"))}
    assert entries(t.report.undefined) == [("undefined_id", LEAF_SOURCE, line) for line in (2, 3, 4, 5)]
    assert undefined_why(t.report.undefined) == [
        message("undefined_id", rid="alpha:FR-9", why=WHY["not_in_file"].format(ns="alpha", rid="alpha:FR-9")),
        message("undefined_id", rid="gamma:FR-1", why=WHY["no_file"].format(ns="gamma")),
        message("undefined_id", rid="zeta:FR-1", why=WHY["not_a_site"].format(ns="zeta")),
        message("undefined_id", rid="life:BR-9", why=WHY["not_in_portfolio"].format(rid="life:BR-9")),
    ]


def test_undefined_br_id_without_portfolio_file(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n"}))
    t = build_site_trace("alpha", [leaf("L1", 2, satisfies="life:BR-1")], cat)
    assert undefined_why(t.report.undefined) == [message("undefined_id", rid="life:BR-1", why=WHY["no_portfolio"])]
    assert t.leaf_ids == {}


def test_sample_busy_leaf_resolves_br_id():
    cat = catalog(GANTRY_SAMPLE)
    t = build_site_trace(BUSY, [leaf("Issue-1", 2, satisfies="life:BR-2")], cat)
    assert t.leaf_ids == {"Issue-1": (ReqId("life", "BR", 2),)}
    assert t.report.undefined == ()
    assert not t.in_trace


def test_untraced_open_leaves(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n"}))
    leaves = [leaf("L1", 2), leaf("L2", 3, satisfies=[]), leaf("L3", 4, satisfies="alpha:FR-9"),
              leaf("L4", 5, satisfies="FR-1"), leaf("L5", 6, satisfies=["FR-1", "alpha:FR-1"]),
              leaf("L6", 7, "x"), leaf("L7", 8, "-")]
    t = build_site_trace("alpha", leaves, cat)
    assert t.report.untraced == ("L1", "L2", "L3", "L4")
    assert entries(t.report.malformed) == [("malformed_satisfies", LEAF_SOURCE, 5),
                                           ("malformed_satisfies", LEAF_SOURCE, 6)]
    assert entries(t.report.undefined) == [("undefined_id", LEAF_SOURCE, 4)]
    assert t.leaf_ids == {"L5": (rid("alpha:FR-1"),)}


READER_KINDS_TEXT = ("- FR12: m\n- FR-1: a {owner: x}\n- FR-2: b {refines: nope}\n- BR-1: c\n- FR-1: d\n"
                     "- FR-3: e {refines: SR-9}\n- FR-4: f {refines: FR-4}\n<!--\n")


def test_report_fields_carry_reader_kinds(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": READER_KINDS_TEXT, "beta": None},
                       tail='[site.beta]\nrequirements = "missing.md"\n'))
    own = cat.sets["alpha"].report
    assert {e.kind for e in own} == set(requirements.REPORT_KINDS) - {"unreadable"}
    report = build_site_trace("alpha", [], cat).report
    for e in own:
        field = next(name for name, kinds in FIELDS.items() if e.kind in kinds)
        assert any(x is e for x in getattr(report, field)), e
    assert sum(len(getattr(report, name)) for name in FIELDS) == len(own)
    assert report.unreadable == ()
    beta = build_site_trace("beta", [], cat).report
    assert len(beta.unreadable) == 1 and beta.unreadable[0] is cat.sets["beta"].report[0]


def test_cross_file_entries_reach_their_site(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a {refines: beta:SR-1}\n- FR-2: b {refines: zeta:SR-1}\n",
                                  "beta": "- SR-1: b {refines: alpha:FR-1}\n"}))
    alpha = build_site_trace("alpha", [], cat).report
    assert [e.kind for e in alpha.cycle] == ["refines_cycle"]
    assert [e.kind for e in alpha.undefined] == ["undefined_cross_link"]
    beta = build_site_trace("beta", [], cat).report
    assert beta.cycle == () and beta.undefined == ()


def test_br_links_not_in_any_site_report(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n"}, portfolio="- BR-1: x {refines: alpha:FR-9}\n"))
    assert build_site_trace("alpha", [], cat).report.undefined == ()


def test_unreadable_site_reports_one_cause(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": None}, tail='[site.alpha]\nrequirements = "missing.md"\n'))
    t = build_site_trace("alpha", [leaf("L1", 2, satisfies="alpha:FR-1")], cat)
    assert [e.kind for e in t.report.unreadable] == ["unreadable"]
    assert undefined_why(t.report.undefined) == [
        message("undefined_id", rid="alpha:FR-1", why=WHY["unreadable"].format(ns="alpha"))]
    assert t.report.unserved == ()
    assert t.report.untraced == ("L1",)


def test_not_in_trace_site(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n", "gamma": None}))
    t = build_site_trace("gamma", [leaf("L1", 2, satisfies="alpha:FR-1"), leaf("L2", 3, satisfies="FR-1")], cat)
    assert t.in_trace is False
    assert t.leaf_ids == {"L1": (rid("alpha:FR-1"),)}
    assert t.report.untraced is None
    assert t.report.unserved is None
    assert entries(t.report.malformed) == [("malformed_satisfies", LEAF_SOURCE, 3)]
    assert t.use_cases == {}


def test_site_with_nothing(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n", "gamma": None}))
    empty = TraceReport((), (), (), (), (), (), None, "site", None)
    t = build_site_trace("gamma", [leaf("L1", 2), leaf("L2", 3)], cat)
    assert t.leaf_ids == {} and t.serving == {} and t.use_cases == {}
    assert t.report == empty
    assert build_site_trace("gamma", [], cat).report == empty


def test_unserved_scope_is_site(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n", "gamma": None}))
    assert build_site_trace("alpha", [], cat).report.unserved_scope == "site"
    assert build_site_trace("gamma", [], cat).report.unserved_scope == "site"
    assert build_site_trace("alpha", [], cat).report.sites_not_read is None
    assert UNSERVED_SCOPE == "site"
    assert INSTALLATION_SCOPE == "installation"


HOSTILE = ['"', "'", "[", "]", "[,]", ":", "a:", ":FR-1", "life:BR-1" * 50, "alpha:FR-" + "9" * 5000, "\x00"]


def test_hostile_values_never_raise(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a\n"}, portfolio="- BR-1: b\n"))
    leaves = [raw_leaf(f"L{i}", i + 2, satisfies=raw, alpha="x", life="y") for i, raw in enumerate(HOSTILE)]
    report = build_site_trace("alpha", leaves, cat).report
    problems = [e for name in FIELDS for e in getattr(report, name)]
    assert problems
    assert {e.kind for e in problems} <= set(TRACE_KINDS)
    listed = [e for e in problems if e.kind == "unbracketed_list"]
    # One entry per leaf whose satisfies is a scalar, naming alpha, the key directly after it (life never
    # is). A stored str is a scalar whatever it holds, "[,]" included: no accessor reads a bracket (#12).
    assert len(listed) == len(HOSTILE)
    assert sorted(e.line for e in listed) == [i + 2 for i, raw in enumerate(HOSTILE)]
    assert {e.message for e in listed} == {message("unbracketed_list", key="alpha")}


# --- Task 5: serving -----------------------------------------------------------------

SERVING_REQ = """\
- UC-1: u1 {needs: [FR-1, QA-1]}
- UC-2: u2 {needs: [SR-2]}
- SR-1: s1
- SR-2: s2
- FR-1: f1 {refines: SR-1}
- FR-2: f2 {refines: SR-2}
- FR-3: f3
- QA-1: q1
- CON-1: c1
- EI-1: e1
"""

SERVING_LEAVES = [
    leaf("L1", 2, satisfies="alpha:FR-1"),
    leaf("L2", 3, "x", satisfies="alpha:FR-2"),
    leaf("L3", 4, "-", satisfies="alpha:FR-3"),
    leaf("L4", 5, satisfies=["alpha:SR-1", "alpha:FR-1"]),
    leaf("L5", 6, satisfies="alpha:CON-1"),
    leaf("L6", 7),
    leaf("L7", 8, satisfies=[]),
    leaf("L8", 9, satisfies="zeta:FR-1"),
]

D, I = "direct", "indirect"


def serving_trace(tmp_path, leaves=SERVING_LEAVES, text=SERVING_REQ):
    return build_site_trace("alpha", leaves, catalog(tree(tmp_path, {"alpha": text})))


@pytest.mark.verifies("gantry:SR-5")
def test_serving_table(tmp_path):
    t = serving_trace(tmp_path)
    assert t.serving == {
        "alpha:UC-1": (Serving("L1", I), Serving("L4", I)),
        "alpha:UC-2": (Serving("L2", I),),
        "alpha:SR-1": (Serving("L1", I), Serving("L4", D)),
        "alpha:SR-2": (Serving("L2", I),),
        "alpha:FR-1": (Serving("L1", D), Serving("L4", D)),
        "alpha:FR-2": (Serving("L2", D),),
        "alpha:CON-1": (Serving("L5", D),),
    }
    assert list(t.serving) == ["alpha:UC-1", "alpha:UC-2", "alpha:SR-1", "alpha:SR-2", "alpha:FR-1", "alpha:FR-2",
                               "alpha:CON-1"]
    assert t.report.unserved == ("alpha:FR-3", "alpha:QA-1", "alpha:EI-1")
    assert t.report.untraced == ("L6", "L7", "L8")
    assert list(t.leaf_ids) == ["L1", "L2", "L3", "L4", "L5"]
    assert t.use_cases == {
        "alpha:UC-1": UseCase((rid("alpha:FR-1"), rid("alpha:QA-1")), t.serving["alpha:UC-1"]),
        "alpha:UC-2": UseCase((rid("alpha:SR-2"),), t.serving["alpha:UC-2"]),
    }


def test_direct_wins(tmp_path):
    t = serving_trace(tmp_path)
    assert t.serving["alpha:SR-1"] == (Serving("L1", I), Serving("L4", D))
    only = serving_trace(tmp_path / "b", [leaf("S1", 2, satisfies="alpha:SR-1")])
    assert only.serving == {"alpha:SR-1": (Serving("S1", D),)}


@pytest.mark.verifies("gantry:SR-5")
def test_use_case_serving_via_needs_and_refinement(tmp_path):
    t = serving_trace(tmp_path)
    assert t.serving["alpha:UC-2"] == (Serving("L2", I),)  # FR-2 -> SR-2 -> UC-2
    up = serving_trace(tmp_path / "b", [leaf("U1", 2, satisfies="alpha:UC-1")])
    assert up.serving == {"alpha:UC-1": (Serving("U1", D),)}  # flows go up, never down


def test_skipped_never_serves_done_serves(tmp_path):
    t = serving_trace(tmp_path)
    assert "L3" in t.leaf_ids
    assert all(s.leaf != "L3" for held in t.serving.values() for s in held)
    assert "L3" not in t.report.untraced
    assert t.serving["alpha:FR-2"] == (Serving("L2", D),)


def test_con_never_unserved(tmp_path):
    t = serving_trace(tmp_path, [x for x in SERVING_LEAVES if x.key != "L5"])
    assert "alpha:CON-1" not in t.serving
    assert "alpha:CON-1" not in t.report.unserved
    every = SERVING_LEAVES + [leaf("M1", 10, satisfies=["alpha:FR-3", "alpha:QA-1", "alpha:EI-1"])]
    every = [x for x in every if x.key != "L5"]
    assert serving_trace(tmp_path / "b", every).report.unserved == ()


@pytest.mark.verifies("gantry:SR-5")
def test_serving_across_namespaces(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a {refines: beta:SR-1}\n",
                                  "beta": "- SR-1: b\n- UC-1: u {needs: [alpha:FR-1]}\n"}))
    t = build_site_trace("alpha", [leaf("L1", 2, satisfies="alpha:FR-1")], cat)
    assert t.serving == {"alpha:FR-1": (Serving("L1", D),), "beta:SR-1": (Serving("L1", I),),
                         "beta:UC-1": (Serving("L1", I),)}
    assert t.report.unserved == ()
    assert build_site_trace("beta", [], cat).report.unserved == ("beta:SR-1", "beta:UC-1")  # site scope; #21


def test_cycle_does_not_loop_serving(tmp_path):
    cat = catalog(tree(tmp_path, {"alpha": "- FR-1: a {refines: beta:SR-1}\n",
                                  "beta": "- SR-1: b {refines: alpha:FR-1}\n"}))
    t = build_site_trace("alpha", [leaf("L1", 2, satisfies="alpha:FR-1")], cat)
    assert t.serving == {"alpha:FR-1": (Serving("L1", D),), "beta:SR-1": (Serving("L1", I),)}
    assert [e.kind for e in t.report.cycle] == ["refines_cycle"]


def chain_text(n_fr, n_uc, closed):
    lines = [f"- FR-{i}: f {{refines: FR-{i + 1}}}" for i in range(1, n_fr)]
    lines.append(f"- FR-{n_fr}: f {{refines: FR-1}}" if closed else f"- FR-{n_fr}: f")
    lines += [f"- UC-{i}: u {{needs: [FR-{n_fr}]}}" for i in range(1, n_uc + 1)]
    return "\n".join(lines) + "\n"


@pytest.mark.parametrize("closed", [False, True])
def test_serving_walk_budget(tmp_path, closed):
    cat = catalog(tree(tmp_path, {"alpha": chain_text(2000, 300, closed)}))
    leaves = [leaf(f"L{i}", i + 2, satisfies="alpha:FR-1") for i in range(50)]
    # The test process's own CPU time, not the wall clock: other workers' load does not count (#240).
    start = time.process_time()
    t = build_site_trace("alpha", leaves, cat)
    assert time.process_time() - start < 2
    assert len(t.serving) == 2300
    assert all(len(held) == 50 for held in t.serving.values())
    assert [e.kind for e in t.report.cycle] == (["refines_cycle"] if closed else [])


def test_derived_extremes(tmp_path):
    t = serving_trace(tmp_path, [])
    assert t.serving == {}
    assert t.report.unserved == tuple(k for k in catalog(tree(tmp_path / "b", {"alpha": SERVING_REQ})).sets[
        "alpha"].requirements if not k.startswith("alpha:CON-"))
    assert t.report.untraced == ()
    cat = catalog(tree(tmp_path / "c", {"gamma": None}))
    lone = build_site_trace("gamma", [leaf("L1", 2, satisfies="alpha:FR-1")], cat)
    assert undefined_why(lone.report.undefined) == [
        message("undefined_id", rid="alpha:FR-1", why=WHY["not_a_site"].format(ns="alpha"))]
    assert lone.serving == {}


# --- Task 6: the docs ----------------------------------------------------------------

DOCS = Path(__file__).resolve().parent.parent / "docs"


def test_format_doc_states_trace_rules():
    text = (DOCS / "requirements-format.md").read_bytes().decode("utf-8")
    doc = " ".join(text.split())
    firsts = {row[0] for table in md_tables(text) for row in table.rows}
    names = [name for name in (f.name for f in fields(TraceReport)) if name != "unserved_scope"]
    assert [name for name in names if f"`{name}`" not in firsts] == []
    kinds = [kind for held in FIELDS.values() for kind in held]
    assert [kind for kind in kinds if f"`{kind}`" not in doc] == []
    wanted = ["unserved_scope", '"site"', "bracketed list", "skipped", "direct", "indirect",
              "never listed as unserved", "catalog", "#21", "gantry/trace.py", "probable unbracketed list"]
    assert [w for w in wanted if w not in doc] == []
    assert "(#19)" not in doc
    slugs = heading_slugs(text.replace("\r", ""))
    anchors = re.findall(r"\]\(#([^)]+)\)", text)
    assert anchors and [a for a in anchors if a not in slugs] == []


def test_worksite_page_points_at_the_satisfies_key():
    page = " ".join((DOCS / "worksite-page.md").read_bytes().decode("utf-8").split())
    assert "[requirements-format.md](requirements-format.md#the-satisfies-key)" in page
    assert "the-satisfies-key" in heading_slugs(
        (DOCS / "requirements-format.md").read_bytes().decode("utf-8").replace("\r", ""))


def test_docs_state_the_unbracketed_list_rule():
    # Both limbs of the rule (#114), each pinned in the one subsection that states it: section() stops only at a
    # "## " line, so the worksite-page text is cut at its next "### " heading.
    from helpers_docs import section

    rules = section((DOCS / "requirements-format.md").read_bytes().decode("utf-8"), "## The `satisfies:` key")
    page = section((DOCS / "worksite-page.md").read_bytes().decode("utf-8"), "### Title and metadata")
    assert rules is not None and page is not None
    page = page.split("\n### ", 1)[0]
    for text in (rules, page):
        flat = " ".join(text.split())
        assert [phrase for phrase in ("directly after", "not a bracketed list") if phrase not in flat] == []


def test_catalog_keeps_the_portfolio_it_read(tmp_path):
    # The full build plans the week from this one read (#61).
    from test_planner import install

    kept = catalog(install(tmp_path, "binds_lanes") / "gantry.toml").portfolio
    assert kept.settings_read is True
    assert kept.capacity.agent_lanes == 1
    assert kept.capacity.attention_hours["mon"] == 8
    assert fields(Catalog)[-1].name == "portfolio"
    none = catalog(install(tmp_path, "binds_lanes", config={"portfolio_file": None}) / "gantry.toml")
    assert none.portfolio is None and none.portfolio_set is False


# --- #79: objective: on a leaf, and gating ---------------------------------------------

GATE_REQ = "- UC-1: u {needs: [FR-1]}\n- UC-2: v {needs: [FR-2]}\n- SR-1: s\n- FR-1: a {refines: SR-1}\n- FR-2: b {refines: SR-1}\n"


def gating_of(t):
    """{requirement: [(leaf, how, gating)]} of a trace."""
    return {key: [(s.leaf, s.how, s.gating) for s in found] for key, found in t.serving.items()}


def gate_trace(tmp_path, *leaves, text=GATE_REQ):
    return build_site_trace("gantry", list(leaves), catalog(tree(tmp_path, {"gantry": text})))


@pytest.mark.verifies("gantry:FR-27")
def test_objective_gates_by_entry(tmp_path):
    t = gate_trace(tmp_path, leaf("L1", 2, satisfies=["gantry:FR-1", "gantry:FR-2"], objective=["gantry:FR-2"]))
    g = gating_of(t)
    assert g["gantry:FR-1"] == [("L1", D, True)]
    assert g["gantry:SR-1"] == [("L1", I, True)]
    assert g["gantry:FR-2"] == [("L1", D, False)]
    assert t.report.malformed == ()


def test_objective_no_effect_when_gating_entry_reaches(tmp_path):
    t = gate_trace(tmp_path, leaf("L1", 2, satisfies=["gantry:FR-2", "gantry:SR-1"], objective=["gantry:SR-1"]))
    g = gating_of(t)
    assert g["gantry:SR-1"] == [("L1", D, True)]
    assert g["gantry:FR-2"] == [("L1", D, True)]


@pytest.mark.verifies("gantry:FR-27")
def test_objective_through_use_case_needs(tmp_path):
    t = gate_trace(tmp_path, leaf("L1", 2, satisfies=["gantry:FR-1", "gantry:FR-2"], objective="gantry:FR-1"))
    g = gating_of(t)
    assert g["gantry:UC-1"] == [("L1", I, False)]
    assert g["gantry:UC-2"] == [("L1", I, True)]
    assert g["gantry:FR-1"] == [("L1", D, False)]


def test_objective_entry_not_in_satisfies_reported(tmp_path):
    t = gate_trace(tmp_path, leaf("L1", 3, satisfies="gantry:FR-1", objective="gantry:FR-2"))
    assert entries(t.report.malformed) == [("unmatched_objective", LEAF_SOURCE, 3)]
    assert t.report.malformed[0].message == (
        "objective: entry gantry:FR-2 is not in this leaf's satisfies:; it is ignored")
    assert gating_of(t) == gating_of(gate_trace(tmp_path / "b", leaf("L1", 3, satisfies="gantry:FR-1")))


def test_objective_malformed_entry_reported(tmp_path):
    t = gate_trace(tmp_path, leaf("L1", 4, satisfies=["gantry:FR-1", "gantry:FR-2"], objective=["FR-2", "open"]))
    assert entries(t.report.malformed) == [("malformed_objective", LEAF_SOURCE, 4)] * 2
    assert [e.message for e in t.report.malformed] == [
        f"objective: entry {e!r} is not a full requirement ID (<namespace>:<code>-<n>); it is ignored"
        for e in ("FR-2", "open")]
    assert all(gating for found in gating_of(t).values() for _, _, gating in found)


@pytest.mark.verifies("gantry:FR-27")
def test_all_objective_leaf_still_serves(tmp_path):
    ids = ["gantry:FR-1", "gantry:FR-2"]
    t = gate_trace(tmp_path, leaf("L1", 2, satisfies=ids, objective=ids), leaf("L2", 3))
    plain = gate_trace(tmp_path / "b", leaf("L1", 2, satisfies=ids), leaf("L2", 3))
    assert t.leaf_ids == plain.leaf_ids
    assert (t.report.unserved, t.report.untraced) == (plain.report.unserved, plain.report.untraced)
    assert {k: [(s.leaf, s.how) for s in v] for k, v in t.serving.items()} == {
        k: [(s.leaf, s.how) for s in v] for k, v in plain.serving.items()}
    assert t.serving and all(not s.gating for found in t.serving.values() for s in found)
    assert t.report.malformed == ()


def test_objective_without_satisfies(tmp_path):
    t = gate_trace(tmp_path, leaf("L1", 2, objective=["gantry:FR-1", "gantry:FR-2"]))
    assert entries(t.report.malformed) == [("unmatched_objective", LEAF_SOURCE, 2)] * 2
    assert t.report.untraced == ("L1",)
    assert t.serving == {}


def test_objective_ids_never_raise_and_count_once():
    satisfied = [rid("a:FR-1"), rid("a:FR-2")]
    assert objective_ids(leaf("L1", 2), satisfied) == ([], [])
    assert objective_ids(leaf("L1", 2, objective=[]), satisfied) == ([], [])
    assert objective_ids(leaf("L1", 2, objective=["a:FR-1", "a:FR-1", "a:FR-2"]), satisfied) == (
        [rid("a:FR-1"), rid("a:FR-2")], [])
    for raw in ("[", "]", "{", "\x00", "a:FR-1]", "[[a:FR-1]]", "'", '"a:FR-1'):
        objective_ids(raw_leaf("L1", 2, objective=raw), satisfied)


def test_objective_unbracketed_list_reported():
    data = hp.site(hp.node("a", issue="Issue-7", satisfies=["a:FR-1", "a:FR-2"], objective="a:FR-1", a="FR-2"),
                   hp.node("b", issue="Issue-8", satisfies="a:FR-1", a="FR-2", objective=["a:FR-1"]), name="a")
    first, second = data.leaves
    ids, problems = satisfies_ids(first, frozenset({"a"}))
    assert (ids, problems) == ([rid("a:FR-1"), rid("a:FR-2")], [])
    got, problems = objective_ids(first, ids, frozenset({"a"}))
    assert got == [rid("a:FR-1")]
    assert [(p.kind, p.line, p.message) for p in problems] == [
        ("unbracketed_objective", 1, "key 'a' is a namespace: objective looks like an unbracketed list, which "
                                     "splits at its first comma; write objective: [a:X, b:Y]")]
    # Control: the split key follows satisfies:, so satisfies' own report names it, once.
    ids, problems = satisfies_ids(second, frozenset({"a"}))
    assert [(p.kind, p.message) for p in problems] == [("unbracketed_list", message("unbracketed_list", key="a"))]
    assert objective_ids(second, ids, frozenset({"a"})) == ([rid("a:FR-1")], [])


def test_objective_on_a_parent_row_reported(tmp_path):
    data = hp.site(hp.node("Epic", hp.node("a", issue="Issue-7", satisfies="gantry:FR-1"), objective="gantry:FR-1"),
                   name="gantry")
    cat = catalog(tree(tmp_path, {"gantry": GATE_REQ}))
    t = build_site_trace("gantry", data.leaves, cat, rows=data.rows)
    assert entries(t.report.malformed) == [("objective_not_on_leaf", LEAF_SOURCE, 1)]
    assert t.report.malformed[0].message == (
        "objective: is on a row with children; only a leaf's objective: is read, so it is ignored")
    assert gating_of(t)["gantry:FR-1"] == [("Issue-7", D, True)]
    assert build_site_trace("gantry", data.leaves, cat).report.malformed == ()  # rows are optional


def test_miscased_objective_key_reported(tmp_path):
    t = gate_trace(tmp_path, leaf("L1", 5, satisfies="gantry:FR-1", Objective="gantry:FR-1"))
    assert entries(t.report.malformed) == [("miscased_objective", LEAF_SOURCE, 5)]
    assert t.report.malformed[0].message == "key 'Objective' is not read; did you mean objective:?"
    assert gating_of(t)["gantry:FR-1"] == [("L1", D, True)]
