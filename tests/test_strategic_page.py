"""The strategic page (#23): its groups and panels, figures and sources, the
report panel, page safety and repeatability. The model's values are in
tests/test_strategic.py."""

import math
import subprocess
import sys

import pytest

from commit_check import path_form_hits
import helpers_portfolio as hp
from gantry.build import build_all, write_all
from gantry.config import load_config
from gantry.portfolio_file import format_entry
from gantry.views.strategic import pct
from helpers_config import append_bytes, replace_bytes, sample_projects, toml_key, write_site_tree
from helpers_strategic import band_line, effort_line, page_data, placement_line, placement_problems, thieves_line
from page_safety import HOSTILE, assert_no_external_resources, assert_page_safe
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
from test_index_page import data_strings
from test_samples import ROOT
from test_strategic import ESTIMATES_ROW, samples, with_estimates_row
from test_worksite_page import by_id, find, text_of, tree

BR_TEXTS = ["Keep the harbor safe to work in, all year round.", "Keep the market supplied every week.",
            "Bring in a full harvest each autumn."]
SECTION_LABELS = {None: "the portfolio file", "business requirements": "business requirements",
                  "settings": "settings"}


def page(copy):
    """(the written strategic.html's text, the BuildResult write_all returned) for a samples copy."""
    result, _, error = write_all(build_all(load_config(copy / "gantry.sample.toml"), samples=copy))
    assert error is None and result.strategic_error is None
    return (copy / "out" / "strategic.html").read_bytes().decode("utf-8"), result


def demo(tmp_path):
    return page(samples(tmp_path))


def plans_only_demo(tmp_path):
    """The demo on the sample document without actuals (#25): the page made from plans and estimates only."""
    return page(samples(tmp_path, actuals=False))


def figures(t, kind, within=None):
    return [i for i in find(t, "span", within=within) if t.elements[i]["attrs"].get("data-figure") == kind]


def panels(t, within=None):
    """[(shown site name, li index)] for every panel, in page order."""
    return [(text_of(t, find(t, None, ("name",), within=li)[0]), li) for li in find(t, "li", ("panel",), within)]


def panel_of(t, site):
    """The index of the site's first panel."""
    return next(li for name, li in panels(t) if name == site)


def sections(t):
    return find(t, "section", ("group",))


# --- groups and placement (AC1, AC11) --------------------------------------------------


def test_demo_groups(tmp_path):
    text, _ = demo(tmp_path)
    data = page_data(text)
    groups = [(g["kind"], g["id"], g["sites"]) for g in data["groups"]]
    assert groups == [("br", "life:BR-1", [BUSY]), ("br", "life:BR-2", [BUSY]), ("br", "life:BR-3", [OWN_UNIT]),
                      ("no_requirement", None, [UNESTIMATED]), ("no_share", None, [SMALL]),
                      ("not_built", None, [NO_WBS, UNREADABLE])]
    assert [g["text"] for g in data["groups"][:3]] == BR_TEXTS
    assert all(set(g) == {"kind", "id", "text", "sites"} for g in data["groups"])  # no threshold, no objective
    reasons = {p["site"]: p["reason"] for p in data["panels"]}
    assert (reasons[NO_WBS], reasons[UNREADABLE]) == (NO_WBS_REASON, UNREADABLE_REASON)
    # The page shows what the data says.
    t = tree(text)
    found = sections(t)
    assert [t.elements[s]["classes"] for s in found] == [["group", "g-br"]] * 3 + [
        ["group", "g-no-requirement"], ["group", "g-no-share"], ["group", "g-not-built"]]
    headings = [text_of(t, find(t, "h2", within=s)[0]) for s in found]
    for heading, (rid, br_text) in zip(headings, zip(["life:BR-1", "life:BR-2", "life:BR-3"], BR_TEXTS)):
        assert heading.startswith(f"{rid}: {br_text} ")
    assert [h.split(" ", 4)[:4] for h in headings[3:]] == [
        ["Serves", "no", "listed", "requirement"], ["No", "intended", "share", "set"], ["Not", "built", "nothing", "to"]]
    assert [[name for name, _ in panels(t, s)] for s in found] == [g[2] for g in groups]
    not_built = found[-1]
    assert text_of(t, find(t, "span", ("reason",), within=panel_of(t, NO_WBS))[0]) == f"not built: {NO_WBS_REASON}"
    assert f"not built: {UNREADABLE_REASON}" in text_of(t, not_built)
    assert placement_problems(data) == [] and len(data["projects"]) == 6


PLACED = {
    "projects": ["a", "b", "c"],
    "groups": [{"kind": "br", "id": "x:BR-1", "text": "t", "sites": ["a"]},
               {"kind": "br", "id": "x:BR-2", "text": "u", "sites": ["a"]},
               {"kind": "no_share", "id": None, "text": None, "sites": ["b"]},
               {"kind": "not_built", "id": None, "text": None, "sites": ["c"]}],
    "panels": [{"site": "a", "status": "built", "reason": None}, {"site": "b", "status": "built", "reason": None},
               {"site": "c", "status": "not_built", "reason": "no WBS.md in the planning directory"}],
}


def planted(change):
    import copy

    data = copy.deepcopy(PLACED)
    change(data)
    return data


def test_placement_problems_controls():
    assert placement_problems(PLACED) == []
    bad = {
        "br and other": lambda d: d["groups"][2]["sites"].append("a"),
        "two others": lambda d: d["groups"][3]["sites"].append("b"),
        "none": lambda d: d["groups"][2]["sites"].remove("b"),
        "no reason": lambda d: d["panels"][2].update(reason=""),
    }
    for name, change in bad.items():
        assert placement_problems(planted(change)) != [], name


def test_placement_projects_match_config(tmp_path):
    text, _ = demo(tmp_path)
    assert page_data(text)["projects"] == sample_projects()


ONE_LINER = ("import sys; sys.path.insert(0, 'tests'); from helpers_strategic import placement_line; "
             "print(placement_line(sys.argv[1]))")


def test_placement_line_subprocess(tmp_path):
    copy = samples(tmp_path)
    page(copy)
    path = copy / "out" / "strategic.html"
    ran = subprocess.run([sys.executable, "-c", ONE_LINER, str(path)], cwd=ROOT, capture_output=True, check=True)
    # splitlines: a Windows child writes CRLF on its text stdout.
    assert ran.stdout.decode("utf-8").splitlines() == ["6 configured projects, 6 placed"]
    assert placement_line(path) == "6 configured projects, 6 placed"


def test_requirement_placed_site_without_share_placed_once(tmp_path):
    """AC1 and AC11 on a fixture that could break them: harbor serves life:BR-1 and life:BR-2 and has no
    share. It is under those two headings only, and each of its panels says it has no intended share."""
    text, _ = page(samples(tmp_path, "orchard = 60, quarry = 40"))
    data = page_data(text)
    assert [(g["kind"], g["id"]) for g in data["groups"] if BUSY in g["sites"]] == [
        ("br", "life:BR-1"), ("br", "life:BR-2")]
    assert [g["sites"] for g in data["groups"] if g["kind"] == "no_share"] == [[SMALL]]
    assert placement_problems(data) == []
    t = tree(text)
    harbor = [li for name, li in panels(t) if name == BUSY]
    assert len(harbor) == 2
    for li in harbor:
        assert "no intended share set" in text_of(t, li)
        assert figures(t, "intended", li) == [] and figures(t, "gap", li) == []


# --- panels (AC2, AC6) -------------------------------------------------------------------


def test_not_built_with_share_and_serves(tmp_path):
    copy = samples(tmp_path, "harbor = 40, orchard = 30, quarry = 20, bakery = 10")
    replace_bytes(copy / "portfolio.md", 'serves = ["BR-3"]\n', 'serves = ["BR-3"]\n\n[site.bakery]\nserves = ["BR-1"]\n')
    text, _ = page(copy)
    data = page_data(text)
    assert [g["kind"] for g in data["groups"] if NO_WBS in g["sites"]] == ["not_built"]
    t = tree(text)
    assert [name for name, _ in panels(t)].count(NO_WBS) == 1
    li = panel_of(t, NO_WBS)
    body = text_of(t, li)
    for wanted in ("intended 10% (allocation from 2026-01-05)", "names life:BR-1 in serves",
                   "no page, so no open work counted"):
        assert wanted in body, wanted
    assert [len(figures(t, kind, li)) for kind in ("intended", "backlog", "gap", "hours")] == [1, 0, 0, 0]
    # The Not built group sums the share as given; it has no backlog share to add.
    (group_sum,) = figures(t, "group-sum", find(t, "section", ("g-not-built",))[0])
    assert text_of(t, group_sum) == "intended 10% as given"
    assert t.elements[group_sum]["attrs"]["data-source"] == "the portfolio file, allocation from 2026-01-05"


def test_intended_names_allocation_and_no_portfolio(tmp_path):
    text, _ = demo(tmp_path / "demo")
    t = tree(text)
    assert "intended 50% (allocation from 2026-01-05)" in text_of(t, panel_of(t, BUSY))
    # Without actuals (#25): a page with actuals adds its two notes on what the shares count.
    copy = samples(tmp_path / "bare", actuals=False)
    replace_bytes(copy / "gantry.sample.toml", 'portfolio_file = "portfolio.md"\n', "")
    text, _ = page(copy)
    t = tree(text)
    assert text_of(t, by_id(t, "notes")) == "no portfolio file configured"
    found = panels(t)
    assert len(found) == 6
    assert all("no intended share set" in text_of(t, li) for _, li in found)
    assert figures(t, "intended") == [] and figures(t, "gap") == []
    # The gaps note is shown only when an allocation applies.
    assert text_of(t, by_id(t, "off-page")) == ""


# --- figures (AC7) -----------------------------------------------------------------------


@pytest.mark.verifies("gantry:FR-13")
def test_figures_found_by_kind(tmp_path):
    text, _ = plans_only_demo(tmp_path)
    t = tree(text)
    counts = {kind: len(figures(t, kind)) for kind in ("hours", "backlog", "intended", "gap", "total", "group-sum",
                                                       "headline", "index-share")}
    assert counts == {"hours": 5, "backlog": 5, "intended": 4, "gap": 4, "total": 1, "group-sum": 6,
                      "headline": 0, "index-share": 0}
    for kind in counts:
        for i in figures(t, kind):
            attrs = t.elements[i]["attrs"]
            assert attrs["data-source"], (kind, i)
            source = t.elements[i + 1]
            assert source["tag"] == "span" and source["classes"] == ["source"], (kind, i)
            assert "".join(source["text"]) == attrs["data-source"]
            assert ("data-unestimated" in attrs) == (kind in ("hours", "backlog", "total", "group-sum")), (kind, i)
    (quarry_hours,) = figures(t, "hours", panel_of(t, UNESTIMATED))
    assert t.elements[quarry_hours]["attrs"]["data-unestimated"] == "5"
    assert text_of(t, by_id(t, "plans-only")) == "plans and estimates only"
    # The sample document without actuals (#25): the reason once under that line, and in place of each
    # built panel's two shares and its attention; no other effort figure.
    reason = "no data: actuals missing"
    effort = {kind: [text_of(t, i) for i in figures(t, kind)] for kind in (
        "coverage", "effort", "token", "attention", "effort-gap", "issue-actuals", "actuals-unseen",
        "finished-unseen", "finished-undated", "shares-incomplete")}
    assert effort == {"coverage": [reason], "effort": [reason] * 5, "token": [reason] * 5, "attention": [reason] * 5,
                      "effort-gap": [], "issue-actuals": [], "actuals-unseen": [], "finished-unseen": [],
                      "finished-undated": [], "shares-incomplete": []}
    assert figures(t, "coverage", by_id(t, "coverage")) == figures(t, "coverage")



def test_figure_sources_and_counts(tmp_path):
    """Each kind's data-source as docs/strategic-page.md tables it, the
    unestimated counts the total and each group sum carry, and the overlap note
    (the only note of a page without actuals, #25)."""
    text, _ = plans_only_demo(tmp_path)
    t = tree(text)
    allocation, computed = "the portfolio file, allocation from 2026-01-05", "computed from open work"
    for kind, wanted in (("intended", allocation), ("backlog", computed), ("gap", computed),
                         ("total", "each built site's WBS.md")):
        assert {t.elements[i]["attrs"]["data-source"] for i in figures(t, kind)} == {wanted}, kind
    hours = {name: int(t.elements[figures(t, "hours", li)[0]]["attrs"]["data-unestimated"])
             for name, li in panels(t) if figures(t, "hours", li)}
    (total,) = figures(t, "total")
    assert t.elements[total]["attrs"]["data-unestimated"] == str(sum(hours.values())) == "13"  # harbor's Issue-7 (#13)
    sections = find(t, "section", ("group",))
    assert len(sections) == 6
    for section in sections:
        (group_sum,) = figures(t, "group-sum", find(t, "h2", within=section)[0])
        attrs, parts = t.elements[group_sum]["attrs"], text_of(t, group_sum)
        members = [name for name, _ in panels(t, section)]
        assert attrs["data-unestimated"] == str(sum(hours.get(name, 0) for name in members)), members
        joined = "; ".join(s for s, shown in ((allocation, "intended" in parts), (computed, "backlog share" in parts))
                           if shown)
        assert attrs["data-source"] == (joined or "no intended or backlog share in this group"), parts
    notes = [text_of(t, li) for li in find(t, "li", within=by_id(t, "notes"))]
    assert notes == ["Groups overlap when a site serves several requirements, so group sums do not add up to the total."]


# --- the report panel (AC8) ------------------------------------------------------------


def test_report_panel_lists_entries(tmp_path):
    copy = samples(tmp_path, "harbor = 45, orchard = 30, quarry = 20, ferry = 5")
    replace_bytes(copy / "portfolio.md", "- BR-3: Bring in a full harvest each autumn.\n",
                  "- BR-3: Bring in a full harvest each autumn.\n- BR-2: Keep the market supplied twice a week.\n")
    replace_bytes(copy / "portfolio.md", 'issue = "Issue-5"', 'issue = "Issue-99"')
    text, result = page(copy)
    entries = result.portfolio_entries
    assert len(entries) >= 3
    assert {"duplicate_id", "unknown_project", "milestone_no_leaf"} <= {e.kind for e in entries}
    t = tree(text)
    report = by_id(t, "report")
    lines = [text_of(t, li) for li in find(t, "li", within=report)]
    assert lines == [f"{SECTION_LABELS[e.section]}: {format_entry(e)}" for e in entries]
    assert text_of(t, find(t, "h2", within=report)[0]) == "missing or unreadable"
    data = page_data(text)
    strings = [text, *data_strings(data)]
    for s in strings:
        assert path_form_hits(s) == [], s[:80]
        assert str(tmp_path) not in s and tmp_path.as_posix() not in s


@pytest.mark.verifies("gantry:SR-6")
def test_report_panel_names_the_file(tmp_path):
    """An entry about the whole file (no section) is labelled "the portfolio file", never by its path."""
    copy = samples(tmp_path)
    (copy / "portfolio.md").unlink()
    text, result = page(copy)
    (entry,) = result.portfolio_entries
    assert entry.section is None and entry.kind == "portfolio_unreadable"
    t = tree(text)
    assert [text_of(t, li) for li in find(t, "li", within=by_id(t, "report"))] == [
        f"the portfolio file: {format_entry(entry)}"]
    assert [r["section"] for r in page_data(text)["report"]] == ["the portfolio file"]


@pytest.mark.verifies("gantry:FR-13")
def test_data_block_matches_model(tmp_path):
    """The gantry-data block is the page's machine-readable contract: each panel's entry carries the
    model's unrounded figures, and the totals, as-of date and report carry theirs."""
    from gantry.strategic import strategic_model

    copy = samples(tmp_path, "harbor = 35, orchard = 30, quarry = 20, bakery = 10, ferry = 5")
    replace_bytes(copy / "portfolio.md", 'issue = "Issue-5"', 'issue = "Issue-99"')
    text, result = page(copy)
    data, model = page_data(text), strategic_model(result)

    def same(a, b):
        return a == b if a is None or b is None else math.isclose(a, b)

    assert [p["site"] for p in data["panels"]] == list(model.panels)
    for entry in data["panels"]:
        p = model.panels[entry["site"]]
        b = p.backlog
        assert (entry["status"], entry["reason"], entry["open_leaves"], entry["held_out"], entry["estimates"],
                entry["intended"], entry["serves"]) == ("built" if p.built else "not_built", p.reason, p.open_leaves,
                                                       p.held_out, p.estimates, p.intended, list(p.serves))
        assert same(entry["comparable"], p.comparable) and same(entry["gap"], p.gap), entry["site"]
        assert same(entry["backlog_share"], b.share if b else None), entry["site"]
        if b is not None:
            assert (entry["unestimated_count"], entry["non_time"]) == (b.unestimated_count, b.non_time)
            assert "non_time_split" not in entry
    # Literals, so a value the block and the model both lost would still fail.
    harbor = next(e for e in data["panels"] if e["site"] == BUSY)
    assert math.isclose(harbor["comparable"], 35 / 85 * 100)
    assert math.isclose(harbor["gap"], abs(118 / 486 * 100 - 35 / 85 * 100))
    assert harbor["serves"] == ["life:BR-1", "life:BR-2"] and harbor["held_out"] == 0
    assert (data["as_of"], data["portfolio"]) == ("2026-01-20", "configured")
    assert data["totals"]["not_built_share"] == 10 and data["totals"]["not_in_config_share"] == 5
    assert data["totals"]["unestimated_count"] == model.total_unestimated
    assert [(r["kind"], r["line"], r["key_path"], r["message"]) for r in data["report"]] == [
        (e.kind, e.line, e.key_path, e.message) for e in model.report]
    assert any(r["line"] is not None for r in data["report"])
    bare = samples(tmp_path / "bare")
    replace_bytes(bare / "gantry.sample.toml", 'portfolio_file = "portfolio.md"\n', "")
    assert page_data(page(bare)[0])["portfolio"] == "not configured"


def test_not_built_name_is_shown_escaped(tmp_path):
    """A not-built project's name is printed as on stderr: a tab in it is escaped (I4)."""
    copy = samples(tmp_path)
    append_bytes(copy / "devagent" / "config.toml", '\n[project."bad\\tname"]\ndevdoc_dir = "../ghost"\n')
    hp.rewrite_document(copy, lambda doc: hp.append_not_read(doc, "bad\tname", "no_devdoc_dir", hp.ABSENT_REASON))
    text, _ = page(copy)
    t = tree(text)
    assert "bad\\tname" in [name for name, _ in panels(t)]
    assert "bad\tname" in page_data(text)["projects"]


def test_report_panel_empty(tmp_path):
    text, _ = demo(tmp_path)
    t = tree(text)
    assert [text_of(t, li) for li in find(t, "li", within=by_id(t, "report"))] == ["nothing missing or unreadable"]


# --- page safety (AC9) -------------------------------------------------------------------

ODD_ESTIMATES = 'estimates-2026-01-15-"<b>odd.md'


@pytest.mark.verifies("gantry:QA-5")
def test_strategic_hostile(tmp_path):
    copy = samples(tmp_path, f"harbor = 40, orchard = 30, quarry = 20, {toml_key(HOSTILE[7])} = 5, "
                             f"{toml_key(HOSTILE[10])} = 5")
    replace_bytes(copy / "portfolio.md", "- BR-3: Bring in a full harvest each autumn.\n",
                  f"- BR-3: Bring in a full harvest each autumn.\n- BR-4: {HOSTILE[0]}\n")
    append_bytes(copy / "devagent" / "config.toml", f'\n[project.{toml_key(HOSTILE[3])}]\ndevdoc_dir = "../ghost"\n')
    hp.rewrite_document(copy, lambda doc: hp.append_not_read(doc, HOSTILE[3], "no_devdoc_dir", hp.ABSENT_REASON))
    planted_values = [HOSTILE[0], HOSTILE[3], HOSTILE[7], HOSTILE[10]]
    try:
        (copy / OWN_UNIT / ODD_ESTIMATES).write_bytes(ESTIMATES_ROW.encode("utf-8"))
        planted_values.append(ODD_ESTIMATES)
    except OSError:
        pass  # a file system that refuses the name: the attribute leg is skipped there (S6)
    text, result = page(copy)
    unknown = [e.message for e in result.portfolio_entries if e.kind == "unknown_project"]
    assert len(unknown) == 2
    data = assert_page_safe(text, planted_values + unknown)
    assert_no_external_resources(text, links=[SAMPLE_LINK[1]])
    assert HOSTILE[3] in data["projects"]
    if ODD_ESTIMATES in planted_values:
        t = tree(text)
        (hours,) = figures(t, "hours", panel_of(t, OWN_UNIT))
        assert t.elements[hours]["attrs"]["data-source"] == "WBS.md"  # hours come from WBS.md alone (#13)


def test_no_page_script(tmp_path):
    text, _ = demo(tmp_path)
    assert text.count("<script") == 1
    assert '<script type="application/json" id="gantry-data">' in text


@pytest.mark.verifies("gantry:QA-4")
def test_strategic_repeatable(tmp_path):
    first, _ = demo(tmp_path / "one")
    second, _ = demo(tmp_path / "two")
    # The identity covers the band (#24): both builds hold it with both figures.
    for text in (first, second):
        t = tree(text)
        assert band_figure(t, "milestone") is not None and band_figure(t, "binding") is not None
    assert first.encode("utf-8") == second.encode("utf-8")
    t = tree(first)
    (stamp,) = find(t, "p", ("stamp",))
    assert text_of(t, stamp) == "sample data as of 2026-01-20 About Gantry"


# --- texts (B4, B5, B6) ------------------------------------------------------------------


def built_page(tmp_path, sites, tail=""):
    """The written strategic page of a write_site_tree installation: (tree, page text)."""
    result, _, error = write_all(build_all(load_config(write_site_tree(tmp_path, sites, tail=tail))))
    assert error is None and result.strategic_error is None
    text = (tmp_path / "out" / "strategic.html").read_bytes().decode("utf-8")
    return tree(text), text


def test_pct_half_up(tmp_path):
    assert (pct(12.5), pct(30.66), pct(0), pct(99.5)) == ("13%", "31%", "0%", "100%")
    t, _ = built_page(tmp_path, {"a": hp.source(b"- [ ] Only {issue: Issue-1, est: 130.25h}\n",
                                                hp.node("Only", issue="Issue-1", est="130.25h"))})
    (hours,) = figures(t, "hours")
    assert text_of(t, hours) == "1 open leaf, 130.3 h"


def test_non_time_texts(tmp_path):
    text, _ = demo(tmp_path / "demo")
    t = tree(text)
    wanted = ("also 13 pt in this site's own unit, left out of totals across sites; 2 leaves, 2 of them at the "
              "default unit (counted as unestimated)")
    assert wanted in [text_of(t, p) for p in find(t, "p", within=panel_of(t, OWN_UNIT))]
    text, _ = page(with_estimates_row(tmp_path / "row"))
    t = tree(text)
    lines = [text_of(t, p) for p in find(t, "p", within=panel_of(t, OWN_UNIT))]
    # The row's hours are not read (#13): both leaves stay at the default unit.
    assert any(line.endswith("2 leaves, 2 of them at the default unit (counted as unestimated)") for line in lines), lines


@pytest.mark.verifies("gantry:FR-13")
def test_rendered_texts(tmp_path):
    gaps_note = "Gaps compare each intended share rescaled over built sites."
    # The off-page line (AC4's fixture) and the gaps note.
    text, _ = page(samples(tmp_path / "off", "harbor = 35, orchard = 30, quarry = 20, bakery = 10, ferry = 5"))
    t = tree(text)
    assert text_of(t, by_id(t, "off-page")) == (
        "Intended share outside the gap comparison: 10% on projects not built and 5% on projects not in "
        "devagent's config. " + gaps_note)
    # The demo: the gap, the total and a group with nothing to sum.
    text, result = demo(tmp_path / "demo")
    t = tree(text)
    assert text_of(t, by_id(t, "off-page")) == gaps_note
    (gap,) = figures(t, "gap", panel_of(t, BUSY))
    assert text_of(t, gap) == "gap 26 points against intended 50% rescaled over built sites"
    unestimated = sum(s.unestimated_count for s in result.summaries if s.status == "built")
    (total,) = figures(t, "total")
    assert text_of(t, total) == f"Open work across built sites: 486 h, includes {unestimated} unestimated leaves"
    assert text_of(t, by_id(t, "totals")).endswith(" Site-only units are left out of totals across sites.")
    (not_built_sum,) = figures(t, "group-sum", sections(t)[-1])
    assert text_of(t, not_built_sum) == "nothing to sum"
    (br1_sum,) = figures(t, "group-sum", sections(t)[0])
    assert text_of(t, br1_sum) == "intended 50% as given; backlog share 24%"
    # A requirement no built site serves.
    copy = samples(tmp_path / "unserved")
    replace_bytes(copy / "portfolio.md", "- BR-3: Bring in a full harvest each autumn.\n",
                  "- BR-3: Bring in a full harvest each autumn.\n- BR-4: Mend the nets.\n")
    text, _ = page(copy)
    t = tree(text)
    br4 = sections(t)[3]
    assert "no built site serves this requirement" in text_of(t, br4)
    assert [text_of(t, i) for i in figures(t, "group-sum", br4)] == ["nothing to sum"]
    # No open work anywhere; leaves held out by a cycle; the singulars.
    t, _ = built_page(tmp_path / "held", {"done": hp.DONE_SITE, "held": hp.HELD_SITE})
    assert "no open work" in text_of(t, panel_of(t, "held"))
    assert figures(t, "backlog") == []
    (hours,) = figures(t, "hours", panel_of(t, "held"))
    assert text_of(t, hours) == "2 open leaves, 0 h; 2 held out by a cycle, not in hours"
    t, _ = built_page(tmp_path / "one", {"a": hp.source(b"- [ ] Only {issue: Issue-1, est: 3pt}\n",
                                                        hp.node("Only", issue="Issue-1", est="3pt"))})
    li = panel_of(t, "a")
    (hours,) = figures(t, "hours", li)
    assert text_of(t, hours) == "1 open leaf, 6 h, includes 1 unestimated leaf"
    assert ("also 3 pt in this site's own unit, left out of totals across sites; 1 leaf, 1 of them at the default "
            "unit (counted as unestimated)") in [text_of(t, p) for p in find(t, "p", within=li)]


def test_hours_source_is_wbs(tmp_path):
    # A leaf's hours come from its WBS.md est: (devagent's reading, #13), whatever estimates file is read.
    copy = samples(tmp_path)
    (copy / OWN_UNIT / "estimates-2026-01-15-x.md").write_bytes(b"| # | hours |\n| #6 | \xff |\n")
    text, _ = page(copy)
    t = tree(text)
    for site in (OWN_UNIT, BUSY):
        (hours,) = figures(t, "hours", panel_of(t, site))
        assert t.elements[hours]["attrs"]["data-source"] == "WBS.md", site


# --- the doc (AC12) ----------------------------------------------------------------------

SERVING = ("real pages are meant to be served only on a private network, for example a tailnet; Gantry writes "
           "them to your output folder and publishes nothing itself")


def test_strategic_doc_states_texts():
    from gantry.views import strategic as view

    doc = (ROOT / "docs" / "strategic-page.md").read_bytes().decode("utf-8")
    assert [text for text in view.STRATEGIC_TEXTS if f"`{text}`" not in doc] == []
    from gantry import actuals, strategic, thieves

    def stated(text):
        return f"``{text}``" in doc if "`" in text else f"`{text}`" in doc

    texts = thieves.TEXTS + actuals.TEXTS + strategic.GAP_BASIS_TEXTS + (
        strategic.NO_GAP_NO_SHARE, strategic.NO_GAP_NO_OPEN_WORK, strategic.NO_GAP_SHARES_ZERO)
    assert len(thieves.TEXTS) >= 50 and len(actuals.TEXTS) >= 2 and len(strategic.GAP_BASIS_TEXTS) == 10
    assert [text for text in texts if not stated(text)] == []
    assert [kind for kind in view.FIGURE_KINDS if f"`{kind}`" not in doc] == []
    for name in ("`data-figure`", "`data-source`", "`data-unestimated`", "`strategic.html`", ONE_LINER,
                 THIEVES_ONE_LINER, EFFORT_ONE_LINER, BAND_ONE_LINER):
        assert name in doc, name
    assert SERVING in " ".join(doc.split())


def test_look_back_links_give_no_count():
    """A week's row and its look-back page can differ by an issue (docs/look-back.md), so the links to the
    look-back pages (#300) name no number."""
    from gantry.views import strategic as view

    for text in (view.LOOK_BACK_WEEK, view.LOOK_BACK_NEWEST):
        assert text in view.STRATEGIC_TEXTS and not any(c.isdigit() or c in "{}" for c in text), text


def test_strategic_doc_states_the_band():
    """The ten milestone states, each its own backticked list item, in STATES order (Imp B3: `reached`
    is matched at an item's start, never inside `not reached`)."""
    import re

    from gantry.milestone import STATES
    from gantry.views import strategic as view
    from helpers_docs import markdown_text, section

    band = section(markdown_text(ROOT / "docs" / "strategic-page.md"), "## The band")
    assert band is not None
    texts = [view.NO_PORTFOLIO, view.MILESTONE_NOT_KNOWN, view.MILESTONE_NOT_CONFIGURED, view.MILESTONE_NOT_READABLE,
             view.MILESTONE_UNKNOWN_PROJECT, view.MILESTONE_NOT_BUILT, view.MILESTONE_NO_LEAF, view.MILESTONE_REACHED,
             view.MILESTONE_NOT_REACHED, view.MILESTONE_SKIPPED]
    assert len(texts) == len(STATES)
    at = []
    for n, text in enumerate(texts, 1):
        found = list(re.finditer(rf"^{n}\. `{re.escape(text)}`", band, re.MULTILINE))
        assert len(found) == 1, text
        at.append(found[0].start())
    assert at == sorted(at)
    for text in ("week plan basis", "`[milestones]`", "week-plan.json", view.BINDING_NONE, view.BINDING_NO_DATA,
                 view.BINDING_NO_DATA_REASON, view.MILESTONE_DUPLICATES):
        assert text in band, text
    # The report and the band agree only on a site built when both ran: a page that could not be written was
    # built when the report was made (test_milestone's test_site_write_failure_shows_site_not_built).
    prose = " ".join(band.split())
    assert "scans each built site's leaves once" not in prose
    assert "A site whose page could not be written was still built when the report was made" in prose


def test_render_failed_site_counts_as_not_built(tmp_path, monkeypatch):
    """A site read but not rendered is not built (I2): its hours leave every share."""
    from gantry.views import worksite

    render_model = worksite.render_model

    def failing(m, **kw):
        if m["site"] == SMALL:
            raise ValueError("forced")
        return render_model(m, **kw)

    monkeypatch.setattr(worksite, "render_model", failing)
    text, _ = demo(tmp_path)
    t = tree(text)
    assert [g["sites"] for g in page_data(text)["groups"] if g["kind"] == "not_built"] == [[SMALL, NO_WBS, UNREADABLE]]
    (total,) = figures(t, "total")
    assert text_of(t, total).startswith("Open work across built sites: 258 h, ")  # harbor 118, orchard 110, quarry 30
    shares = {site: text_of(t, figures(t, "backlog", panel_of(t, site))[0]) for site in (BUSY, OWN_UNIT, UNESTIMATED)}
    assert shares == {BUSY: "backlog share, not effort: 46%, includes 1 unestimated leaf",
                      OWN_UNIT: "backlog share, not effort: 43%, includes 5 unestimated leaves",
                      UNESTIMATED: "backlog share, not effort: 12%, includes 5 unestimated leaves"}


# --- the time thieves' row (#29) ----------------------------------------------------------------


def thief_ps(t, li):
    """{kind: p index} of a panel's thief rows, by the figure each holds."""
    from gantry import thieves

    out = {}
    for p in find(t, "p", ("thief",), li):
        (fig,) = [i for i in find(t, "span", within=p) if t.elements[i]["attrs"].get("data-figure", "").startswith("thief-")]
        kind = {v: k for k, v in thieves.FIGURES.items()}[t.elements[fig]["attrs"]["data-figure"]]
        out[kind] = p
    return out


def flag_pieces(t, p):
    from gantry.views.worksite import DOT

    return [piece for piece in text_of(t, p).split(DOT.strip()) if piece.strip() in ("flagged", "not flagged")]


def constructed_page(tmp_path, monkeypatch):
    """The demo's strategic page with the busy site's thieves derived from constructed inputs."""
    from datetime import date
    from pathlib import PurePath

    from gantry import thieves, wbs_history
    from gantry.devagent_records import ABSENT, PRESENT, READ, IssueRecords, Record, SiteRecords, read_checklist
    from gantry.fires import Fire, FireReport, SourceStatus
    from gantry.strategic import strategic_model
    from gantry.views.strategic import render_strategic

    copy = samples(tmp_path)
    result = build_all(load_config(copy / "gantry.sample.toml"), samples=copy)
    model = strategic_model(result)
    repo = wbs_history.Repo(PurePath("/nowhere"), "", BUSY, PurePath("/gantry"))
    monkeypatch.setattr(wbs_history, "committed_paths", lambda r, name: frozenset({f"Issue-7/{name}"}))
    monkeypatch.setattr(wbs_history, "committed_text", lambda r, rel: "- [x] 1. pull\n- [ ] 2. draft\n")
    history = {BUSY: wbs_history.HistoryResult(date(2026, 1, 8), False, 1, True, None, repo, None)}
    absent = Record(ABSENT, None, None)
    parked = Record(PRESENT, read_checklist("- [x] 1. pull\n- [P] 2. draft\n"), None)
    records = {BUSY: SiteRecords(READ, None, {"Issue-6": IssueRecords("Issue-6", absent, parked, absent)}, {})}
    statuses = [SourceStatus("fires_list", None, "read", None)]
    statuses += [SourceStatus(s, name, "read", None) for name in model.panels for s in ("p0_leaf", "stuck")]
    fires = FireReport((Fire(("p0_leaf", "stuck"), ("a", "b"), site=BUSY), Fire(("fires_list",), ("x",)),
                        Fire(("fires_list",), ("y",))), tuple(statuses))
    by_site = thieves.derive_thieves(result, model, thieves.thresholds(result.portfolio), fires, records, history,
                                     model.as_of)
    model = thieves.attach(model, by_site, thieves.fires_without_site(fires))
    return render_strategic(result, model, week_link=None), model


def test_shows_flag_only_with_something_to_judge():
    """No flag text without a value, unless the thief is flagged without one (no state change in N weeks)."""
    from gantry import thieves
    from gantry.views.strategic import _thief, shows_flag

    incomplete = thieves.Thief("unplanned", None, "incomplete: P0 leaves not read", 0, False, "s")
    quiet = thieves.Thief("neglect", None, thieves.NEGLECT_NONE.format(n=4), 4, True, "s")
    counted = thieves.Thief("wip", 0, "0", 3, False, "s")
    no_data = thieves.no_data_thief("neglect", "git not found", 4, "s")
    assert [shows_flag(t) for t in (incomplete, quiet, counted, no_data)] == [False, True, True, False]
    assert thieves.NOT_FLAGGED not in _thief("unplanned", incomplete)
    assert _thief("neglect", quiet).endswith(f"{thieves.FLAGGED}</p>")


@pytest.mark.verifies("gantry:FR-14")
def test_thieves_row_on_constructed_page(tmp_path, monkeypatch):
    from gantry import thieves
    from gantry.views.strategic import FIGURE_KINDS

    text, model = constructed_page(tmp_path, monkeypatch)
    assert_page_safe(text, [])
    t = tree(text)
    li = panel_of(t, BUSY)
    rows = thief_ps(t, li)
    assert list(rows) == list(thieves.KINDS)
    for kind, fig_kind in thieves.FIGURES.items():
        assert fig_kind in FIGURE_KINDS
        (fig,) = figures(t, fig_kind, li)
        assert t.elements[fig]["attrs"]["data-source"]
        assert t.elements[fig + 1]["classes"] == ["source"]
    wip, deps, unplanned = text_of(t, rows["wip"]), text_of(t, rows["unknown_deps"]), text_of(t, rows["unplanned"])
    assert "as seen by this build machine: 1 parked here only, still counted: Issue-6" in wip
    assert "0 parked, not counted" in wip and "1 started, glyph pending" in wip and thieves.LANES in wip
    assert thieves.UNCOMMITTED in wip and thieves.UNCOMMITTED in deps
    assert "as seen by this build machine: 1 from STUCK markers" in unplanned
    machine = [text_of(t, i) for i in find(t, "span", ("machine",), rows["wip"])]
    assert any("parked here only" in m for m in machine) and thieves.UNCOMMITTED in machine
    (count,) = figures(t, "thief-unplanned", li)
    assert text_of(t, count) == "1"
    assert "flagged" in t.elements[rows["unplanned"]]["classes"]
    assert [p.strip() for p in flag_pieces(t, rows["unplanned"])] == ["flagged"]
    # A no-data thief has no flag text: lighthouse has no intended share.
    small = thief_ps(t, panel_of(t, SMALL))
    assert text_of(t, small["priorities"]).startswith("Conflicting priorities: no data: no intended share set")
    assert flag_pieces(t, small["priorities"]) == []
    # D9: the thief's points are the gap figure's.
    (gap,) = figures(t, "gap", li)
    (prio,) = figures(t, "thief-priorities", li)
    assert text_of(t, gap).split()[1] == text_of(t, prio).split()[0]
    # Fires with no site: one figure, before the groups.
    (no_site,) = figures(t, "fires-no-site")
    assert text_of(t, no_site) == "Fires with no site: 2"
    assert no_site < by_id(t, "groups")
    data = page_data(text)
    (busy,) = [p for p in data["panels"] if p["site"] == BUSY]
    assert busy["thieves"]["wip"]["counts"] == {"parked": 0, "started": 1}
    assert busy["thieves"]["neglect"]["value"] == "2026-01-08"
    assert busy["thieves"]["unknown_deps"]["label"] == thieves.UNCOMMITTED
    assert data["fires_no_site"] == {"count": 2, "text": "2"}
    assert [p["thieves"] for p in data["panels"] if p["status"] == "not_built"] == [None, None]


def test_threshold_texts():
    from gantry.thieves import Thief
    from gantry.views.strategic import threshold_text

    def thief(kind, threshold):
        return Thief(kind, None, "", threshold, False, "s")

    assert threshold_text(thief("priorities", 7.5)) == "flagged above 7.5 points"
    assert threshold_text(thief("priorities", 10)) == "flagged above 10 points"
    assert threshold_text(thief("wip", 3)) == "flagged above 3"
    assert threshold_text(thief("neglect", 4)) == "flagged at 4 weeks or more"
    # As configured, never rounded: the text names the number the flag compares.
    assert threshold_text(thief("priorities", 10.25)) == "flagged above 10.25 points"
    assert threshold_text(thief("priorities", 0.04)) == "flagged above 0.04 points"
    assert threshold_text(thief("priorities", 10.0)) == "flagged above 10 points"


def test_huge_thresholds_render():
    """Values the portfolio check accepts never stop the page from being written."""
    from gantry import thieves
    from gantry.views.strategic import _thief

    for value, shown in ((10**400, str(10**400)), (1e308, "1e+308")):
        for kind in thieves.KINDS:
            assert shown in _thief(kind, thieves.Thief(kind, 0, "0", value, False, "s")), (kind, value)


def test_no_thieves_no_row(tmp_path):
    from gantry.strategic import strategic_model
    from gantry.views.strategic import render_strategic

    copy = samples(tmp_path)
    result = build_all(load_config(copy / "gantry.sample.toml"), samples=copy)
    text = render_strategic(result, strategic_model(result), week_link=None)
    t = tree(text)
    assert find(t, "div", ("thieves",)) == [] and text_of(t, by_id(t, "fires-no-site")) == ""
    assert all(p["thieves"] is None for p in page_data(text)["panels"])


@pytest.mark.verifies("gantry:FR-14")
def test_demo_thieves(tmp_path, built_sample_history):
    from gantry import thieves
    from sample_roles import HISTORY_LESS, HISTORY_RECENT, HISTORY_STALE, HISTORY_YOUNG
    from test_demo_reads import copy_with_history

    text, _ = page(copy_with_history(tmp_path))
    t = tree(text)
    data = page_data(text)
    built = [p for p in data["panels"] if p["status"] == "built"]
    assert len(built) == 4
    computed = set()
    for p in built:
        li = panel_of(t, p["site"])
        for kind, fig_kind in thieves.FIGURES.items():
            (fig,) = figures(t, fig_kind, li)
            value = text_of(t, fig)
            assert value and (value[0].isdigit() or value.startswith(("no data: ", "last state", "no state",
                                                                       "incomplete: "))), (p["site"], value)
            assert t.elements[fig]["attrs"]["data-source"]
            if p["thieves"][kind]["no_data"] is None:
                computed.add(kind)
    assert computed == set(thieves.KINDS)
    neglect = {p["site"]: p["thieves"]["neglect"] for p in built}
    assert (neglect[HISTORY_RECENT]["text"], neglect[HISTORY_RECENT]["flagged"]) == ("last state change 2026-01-08", False)
    assert (neglect[HISTORY_STALE]["text"], neglect[HISTORY_STALE]["flagged"]) == ("no state change in 4 weeks", True)
    assert (neglect[HISTORY_YOUNG]["text"], neglect[HISTORY_YOUNG]["flagged"]) == (
        "no state change since history began 2026-01-05", False)
    assert neglect[HISTORY_LESS]["text"] == "no data: in no repository"
    for site in (HISTORY_RECENT, HISTORY_STALE, HISTORY_YOUNG):
        (p,) = [p for p in built if p["site"] == site]
        wip = p["thieves"]["wip"]
        assert wip["label"] is None and p["thieves"]["unknown_deps"]["label"] is None, site
        assert [part["text"] for part in wip["parts"]][:2] == ["0 parked, not counted", "0 started, glyph pending"]
    (no_site,) = figures(t, "fires-no-site")
    assert text_of(t, no_site) == "Fires with no site: 2" and data["fires_no_site"]["count"] == 2


@pytest.mark.verifies("gantry:QA-5")
def test_strategic_hostile_thieves(tmp_path, monkeypatch):
    from gantry import build, wbs_history
    from gantry.fires import Fire, FireReport, SourceStatus

    reasons = {BUSY: HOSTILE[0], OWN_UNIT: wbs_history.GIT_FAILED.format(message=HOSTILE[1])}
    real = wbs_history.last_state_change

    def answer(roots, site, config, as_of, weeks, cache):
        if site.name in reasons:
            no_data = wbs_history.NoData(reasons[site.name])
            return wbs_history.no_data_result(no_data, no_data)
        return real(roots, site, config, as_of, weeks, cache)

    def collect(result, config, fires_list, records, reference):
        statuses = (SourceStatus("fires_list", None, "read", None),)
        return FireReport((Fire(("fires_list",), (HOSTILE[3] + " gantrypwn(3)",), site=BUSY),
                           Fire(("fires_list",), ("gantrypwn(3) " + HOSTILE[3],), site_as_written=HOSTILE[2])),
                          statuses)

    monkeypatch.setattr(wbs_history, "last_state_change", answer)
    monkeypatch.setattr(build, "collect_fires", collect)
    text, _ = demo(tmp_path)
    data = assert_page_safe(text, ["no data: " + HOSTILE[0], "no data: " + reasons[OWN_UNIT], HOSTILE[0]])
    assert_no_external_resources(text, links=[SAMPLE_LINK[1]])
    (busy,) = [p for p in data["panels"] if p["site"] == BUSY]
    assert busy["thieves"]["unplanned"]["value"] == 1
    assert "gantrypwn(3)" not in text


THIEVES_ONE_LINER = ("import sys; sys.path.insert(0, 'tests'); from helpers_strategic import thieves_line; "
                     "print(thieves_line(sys.argv[1]))")
# The demo's line on the sample document without actuals (#25): the conflicting-priorities thief acts on
# the backlog gap and flags two sites. With them it acts on the effort gap and flags one.
DEMO_THIEVES_LINE = ("4 built sites; neglect from history: 3; neglect no data: 1; flagged: wip 0, unknown-deps 2, "
                     "unplanned 2, priorities 2, neglect 1; parked not counted: 0; started with a pending glyph: 0; "
                     "parked/started no data: 1; uncommitted WBS.md: 0")


def test_thieves_line_counts_only(tmp_path, built_sample_history):
    from test_demo_reads import copy_with_history

    copy = copy_with_history(tmp_path, actuals=False)
    page(copy)
    line = thieves_line(copy / "out" / "strategic.html")
    assert line == DEMO_THIEVES_LINE
    # With the sample actuals the thief acts on the effort gap: quarry's 20 points alone is over the
    # threshold, where the backlog gap flagged harbor's 19 and quarry's 13. Nothing else moves.
    with_actuals = copy_with_history(tmp_path / "actuals")
    page(with_actuals)
    assert "priorities 2, " in DEMO_THIEVES_LINE
    assert thieves_line(with_actuals / "out" / "strategic.html") == DEMO_THIEVES_LINE.replace(
        "priorities 2, ", "priorities 1, ")
    assert [name for name in sample_projects() if name in line] == []
    import re

    assert "Issue-" not in line
    assert re.fullmatch(r"\d+ built sites; neglect from history: \d+; neglect no data: \d+; flagged: wip \d+, "
                        r"unknown-deps \d+, unplanned \d+, priorities \d+, neglect \d+; parked not counted: \d+; "
                        r"started with a pending glyph: \d+; parked/started no data: \d+; uncommitted WBS.md: \d+",
                        line), line


def test_thieves_line_subprocess(tmp_path, built_sample_history):
    from test_demo_reads import copy_with_history

    copy = copy_with_history(tmp_path, actuals=False)
    page(copy)
    path = copy / "out" / "strategic.html"
    ran = subprocess.run([sys.executable, "-c", THIEVES_ONE_LINER, str(path)], cwd=ROOT, capture_output=True,
                         check=True)
    assert ran.stdout.decode("utf-8").splitlines() == [DEMO_THIEVES_LINE]


def test_thieves_line_counts_unchecked_and_uncommitted(tmp_path, monkeypatch):
    text, _ = constructed_page(tmp_path, monkeypatch)
    path = tmp_path / "constructed.html"
    path.write_bytes(text.encode("utf-8"))
    line = thieves_line(path)
    assert "uncommitted WBS.md: 1" in line and "started with a pending glyph: 1" in line
    assert "parked/started no data: 3" in line and "neglect from history: 1; neglect no data: 3" in line


# --- the effort count line (#25) ----------------------------------------------------------------

EFFORT_ONE_LINER = ("import sys; sys.path.insert(0, 'tests'); from helpers_strategic import effort_line; "
                    "print(effort_line(sys.argv[1]))")
EFFORT_LINE_RE = (r"actuals: read; hosts covered: \d+; effort share complete: (yes|no); built sites: complete \d+, "
                  r"partial \d+, no sessions in the window \d+, no actuals \d+, no recorded work \d+, "
                  r"event history not read \d+")


def test_effort_line_counts_only(tmp_path):
    import re

    import test_actuals as ta
    from test_strategic import in_states

    def line_of(name, sites, slots, edit=None):
        """(the count line of the written page, the names it must not hold: the sites and the hosts)."""
        text, result = ta.written(tmp_path / name, sites, slots, edit=edit)
        hosts = page_data(text)["actuals"]["hosts"]
        return effort_line(tmp_path / name / "out" / "strategic.html"), [*sites, *hosts], result

    # Two complete sites and one with no recorded work, on two hosts.
    line, names, _ = line_of("complete", *ta.FIXTURES["complete"])
    assert line == ("actuals: read; hosts covered: 2; effort share complete: yes; built sites: complete 2, partial 0, "
                    "no sessions in the window 0, no actuals 0, no recorded work 1, event history not read 0")
    assert names == ["alpha", "beta", "gamma", "h1", "h2"] and [name for name in names if name in line] == []
    assert re.fullmatch(EFFORT_LINE_RE, line), line
    # The one-liner the doc gives prints the same line.
    path = tmp_path / "complete" / "out" / "strategic.html"
    ran = subprocess.run([sys.executable, "-c", EFFORT_ONE_LINER, str(path)], cwd=ROOT, capture_output=True, check=True)
    assert ran.stdout.decode("utf-8").splitlines() == [line]
    # Every other state, each a different number of sites than in the page above.
    sites, slots = in_states("complete", "partial", "partial", "no_sessions", "no_sessions", "no_sessions",
                             "no_actuals", "no_events", "no_events", "no_events", "no_events")
    line, names, _ = line_of("mixed", sites, slots)
    assert line == ("actuals: read; hosts covered: 1; effort share complete: no; built sites: complete 1, partial 2, "
                    "no sessions in the window 3, no actuals 1, no recorded work 0, event history not read 4")
    assert len(names) == 12 and [name for name in names if name in line] == []
    assert re.fullmatch(EFFORT_LINE_RE, line), line
    # A page with no actuals to show gives its reason and no count of a state: alpha is `no_actuals`
    # in the summary there too. One of the cases below has a seen slot, on one host, which such a
    # page does not name: it covers no host.
    stale = hp.ACTUALS_STALE.format(path=tmp_path / "elsewhere" / "actuals.json")
    for name, slots, edit, wanted in (
        ("plain", None, None, "actuals: no data: no actuals in the portfolio JSON; hosts covered: 0; "
                              "effort share complete: no"),
        ("stale", ta.FIXTURES["whole"][1], lambda doc: hp.unavailable(doc, stale),
         "actuals: no data: actuals stale; hosts covered: 0; effort share complete: no"),
    ):
        line, names, result = line_of(name, {"alpha": ta.TWO}, slots, edit)
        assert line == wanted, name
        assert [site.state for site in ta.actuals.effort_summary(result, ta.DAY, 4).sites.values()] == [
            "no_actuals" if slots is None else "complete"]
        assert "elsewhere" not in line and str(tmp_path) not in line


# --- the band (#24) ----------------------------------------------------------------------------


def band_figure(t, kind):
    """The band's one figure of `kind` (milestone or binding)."""
    (fig,) = figures(t, kind, by_id(t, "band"))
    return fig


def band_texts(text):
    """(milestone figure text, binding figure text) on a written page."""
    t = tree(text)
    return text_of(t, band_figure(t, "milestone")), text_of(t, band_figure(t, "binding"))


def band_links(t):
    return [(text_of(t, i), t.elements[i]["attrs"]["href"]) for i in find(t, "a", within=by_id(t, "band"))]


def plan_page(tmp_path, base, **changes):
    """(strategic.html's text, the BuildResult) of a week-plan fixture installation."""
    from test_planner import install

    copy = install(tmp_path, base, **changes)
    result, _, error = write_all(build_all(load_config(copy / "gantry.toml")))
    assert error is None and result.strategic_error is None
    return (copy / "out" / "strategic.html").read_bytes().decode("utf-8"), result


@pytest.mark.verifies("gantry:FR-15", "gantry:FR-19")
def test_demo_band(tmp_path):
    from helpers_config import lands

    copy = samples(tmp_path)
    text, _ = page(copy)
    t = tree(text)
    milestone_fig, binding_fig = band_figure(t, "milestone"), band_figure(t, "binding")
    assert text_of(t, milestone_fig) == f"keeper's door repainted ({SMALL} Issue-5): not reached: pending"
    assert t.elements[milestone_fig]["attrs"]["data-source"] == f"WBS.md of {SMALL} and the portfolio file"
    (link,) = find(t, "a", within=milestone_fig)
    assert text_of(t, link) == f"keeper's door repainted ({SMALL} Issue-5)"
    assert lands(copy / "out", "strategic.html", t.elements[link]["attrs"]["href"])
    assert text_of(t, by_id(t, "band-milestone")).startswith("Autonomy milestone: keeper's door repainted")
    assert text_of(t, binding_fig) == "binding resource: operator attention hours (week plan basis)"
    assert t.elements[binding_fig]["attrs"]["data-source"] == "week plan as of 2026-01-20"
    assert ("Week view", "week.html") in band_links(t)
    band = page_data(text)["band"]
    assert band["milestone"]["state"] == "not_reached" and band["binding"]["pool"] == "operator attention hours"
    assert band["milestone"]["text"] == text_of(t, milestone_fig) and band["binding"]["week_link"] is True


def no_portfolio_copy(tmp_path):
    copy = samples(tmp_path)
    replace_bytes(copy / "gantry.sample.toml", 'portfolio_file = "portfolio.md"\n', "")
    return copy


def test_band_figures_carry_their_source(tmp_path):
    for copy in (samples(tmp_path / "demo"), no_portfolio_copy(tmp_path / "bare")):
        text, _ = page(copy)
        t = tree(text)
        for kind, p in (("milestone", "band-milestone"), ("binding", "band-binding")):
            fig = band_figure(t, kind)
            source = t.elements[fig]["attrs"]["data-source"]
            assert source, kind
            sources = find(t, "span", ("source",), by_id(t, p))
            assert [text_of(t, i) for i in sources] == [source], kind


def test_no_portfolio_file_band(tmp_path):
    text, _ = page(no_portfolio_copy(tmp_path))
    assert band_texts(text) == ("no portfolio file configured",
                                "binding resource: no data: no portfolio_file is configured")
    t = tree(text)
    assert t.elements[band_figure(t, "milestone")]["attrs"]["data-source"] == "no portfolio file configured"


@pytest.mark.parametrize("base,pool", [("binds_attention", "operator attention hours"),
                                       ("binds_lanes", "agent lanes")])
@pytest.mark.verifies("gantry:FR-19")
def test_band_names_the_plans_pool(tmp_path, base, pool):
    text, result = plan_page(tmp_path, base)
    assert result.plan.binding["pool"] == pool
    _, binding = band_texts(text)
    assert binding == f"binding resource: {pool} (week plan basis)"
    assert binding.endswith("(week plan basis)")
    assert page_data(text)["band"]["binding"]["pool"] == result.plan.binding["pool"]


BINDING_PARSE = {"week.html": r"^binding: (.+) \(ran out first on ", "strategic.html": r"^binding resource: (.+) "
                 r"\(week plan basis\)$", "index.html": r"^binding: (.+) \(week plan basis\)$"}


@pytest.mark.parametrize("base,pool", [("binds_attention", "operator attention hours"),
                                       ("binds_lanes", "agent lanes")])
@pytest.mark.verifies("gantry:FR-19")
def test_binding_agrees_with_the_week_view(tmp_path, base, pool):
    # One build: #38's week view, the band and the index headline name one pool from one source.
    import re

    from test_planner import install
    from test_week_page import one

    copy = install(tmp_path, base)
    result, _, error = write_all(build_all(load_config(copy / "gantry.toml")))
    assert error is None and result.strategic_error is None and result.week_error is None
    assert result.plan.binding["pool"] == pool
    for name, pattern in BINDING_PARSE.items():
        t = tree((copy / "out" / name).read_bytes().decode("utf-8"))
        fig = one(t, "data-figure", "binding")
        assert t.elements[fig]["attrs"]["data-source"] == "week plan as of 2026-01-19", name
        found = re.search(pattern, text_of(t, fig))
        assert found is not None and found.group(1) == pool, (name, text_of(t, fig))


def test_band_none_ran_out(tmp_path):
    from test_planner import portfolio_md

    text, result = plan_page(tmp_path, "binds_lanes", portfolio=portfolio_md(lanes=5))
    assert result.plan.status == "planned" and result.plan.binding["pool"] is None
    assert band_texts(text)[1] == "binding resource: none ran out in the planned week (week plan basis)"


def test_week_link_follows_the_view_links(tmp_path, monkeypatch):
    from gantry.views import week

    text, _ = plan_page(tmp_path / "normal", "binds_lanes")
    assert band_links(tree(text)) == [("Week view", "week.html")]

    def fail(*args, **kwargs):
        raise ValueError("x")

    monkeypatch.setattr(week, "render_week", fail)
    text, result = plan_page(tmp_path / "no_week", "binds_lanes")
    assert result.week_error is not None
    t = tree(text)
    assert band_links(t) == []
    assert text_of(t, band_figure(t, "binding")) == "binding resource: agent lanes (week plan basis)"
    assert page_data(text)["band"]["binding"]["week_link"] is False


def test_week_write_failure_takes_the_week_link_off_the_band(tmp_path):
    from test_planner import install

    copy = install(tmp_path, "binds_lanes")
    (copy / "out" / "week.html").mkdir(parents=True)
    result, _, error = write_all(build_all(load_config(copy / "gantry.toml")))
    assert error is None and result.week_error.startswith("cannot write week.html: ")
    text = (copy / "out" / "strategic.html").read_bytes().decode("utf-8")
    assert band_links(tree(text)) == []
    assert page_data(text)["band"]["binding"]["week_link"] is False


def test_stale_plan_file_is_never_shown(tmp_path):
    from helpers_config import run_main
    from test_planner import install

    copy = install(tmp_path, "binds_lanes")
    code, _, stderr = run_main("--config", str(copy / "gantry.toml"))
    assert code == 0, stderr
    plan_file = copy / "out" / "week-plan.json"
    assert '"agent lanes"' in plan_file.read_bytes().decode("utf-8")
    replace_bytes(copy / "gantry.toml", 'portfolio_file = "portfolio.md"\n', "")
    result, _, error = write_all(build_all(load_config(copy / "gantry.toml")))
    assert error is None and result.plan.status == "no_plan"
    # The earlier build's file is still there while this build's band is rendered.
    assert '"agent lanes"' in plan_file.read_bytes().decode("utf-8")
    text = (copy / "out" / "strategic.html").read_bytes().decode("utf-8")
    t = tree(text)
    assert text_of(t, band_figure(t, "binding")) == "binding resource: no data: no portfolio_file is configured"
    assert "agent lanes" not in text_of(t, by_id(t, "band"))


NAMED = {"label": "door", "site": "alpha", "issue": "Issue-1"}
STATE_CASES = [
    ("no_portfolio_file", {}, "no portfolio file configured", False),
    ("not_known", {}, "milestone not known: the portfolio file's settings were not read", False),
    ("not_configured", {}, "no milestone configured", False),
    ("not_readable", {}, "milestone not readable: see the portfolio report", False),
    ("unknown_project", NAMED, "door (alpha Issue-1): names a project not in this installation", False),
    ("site_not_built", {**NAMED, "reason": "no WBS.md: x"}, "door (alpha Issue-1): site not built: no WBS.md: x",
     False),
    ("no_leaf", NAMED, "door (alpha Issue-1): names no leaf", False),
    ("reached", {**NAMED, "leaf_state": "done", "leaves": 1}, "door (alpha Issue-1): reached", True),
    ("not_reached", {**NAMED, "leaf_state": "blocked_external", "leaves": 1},
     "door (alpha Issue-1): not reached: blocked externally", True),
    ("not_reached", {**NAMED, "leaf_state": "in_progress", "leaves": 1},
     "door (alpha Issue-1): not reached: in progress", True),
    ("not_reached", {**NAMED, "leaf_state": "stuck", "leaves": 1}, "door (alpha Issue-1): not reached: stuck", True),
    ("not_reached", {**NAMED, "leaf_state": "parked", "leaves": 1}, "door (alpha Issue-1): not reached: parked", True),
    ("not_reached", {**NAMED, "leaf_state": "pending", "leaves": 2},
     "door (alpha Issue-1): not reached: pending; names 2 leaves; the first is shown", True),
    ("skipped", {**NAMED, "leaf_state": "skipped", "leaves": 1}, "door (alpha Issue-1): skipped", True),
]


@pytest.fixture(scope="module")
def demo_model(tmp_path_factory):
    from gantry.strategic import strategic_model

    copy = samples(tmp_path_factory.mktemp("band"))
    result = build_all(load_config(copy / "gantry.sample.toml"), samples=copy)
    return result, strategic_model(result)


def render_band(result, model, milestone=None, binding=None):
    """The strategic page of `model` with `milestone` and `binding` attached (the build's own when None)."""
    from dataclasses import replace

    from gantry import milestone as milestone_module
    from gantry.binding import binding_from_plan
    from gantry.views import week
    from gantry.views.strategic import render_strategic

    if milestone is None:
        milestone = milestone_module.milestone_status(result.portfolio, result.portfolio_entries, result)
    if binding is None:
        binding = binding_from_plan(result.plan)
    return render_strategic(result, replace(model, milestone=milestone, binding=binding), week_link=week.LINK)


def test_milestone_state_cases_cover_the_states():
    from gantry.milestone import STATES

    assert sorted({state for state, *_ in STATE_CASES}) == sorted(STATES)


def test_band_line_words_cover_the_states():
    # band_line words every state; a state added to STATES without a word would raise KeyError there.
    from gantry.milestone import STATES
    from helpers_strategic import BAND_WORDS

    assert sorted(BAND_WORDS) == sorted(STATES)


@pytest.mark.parametrize("state,fields,expected,linked", STATE_CASES,
                         ids=[f"{case[0]}-{i}" for i, case in enumerate(STATE_CASES)])
def test_milestone_state_texts(demo_model, state, fields, expected, linked):
    from gantry.links import leaf_href
    from gantry.milestone import MilestoneStatus

    href = leaf_href("alpha", "Issue-1", from_top=True) if linked else None
    text = render_band(*demo_model, milestone=MilestoneStatus(state, href=href, **fields))
    t = tree(text)
    fig = band_figure(t, "milestone")
    assert text_of(t, fig) == expected
    links = find(t, "a", within=fig)
    assert [t.elements[i]["attrs"]["href"] for i in links] == ([href] if linked else [])
    if linked:
        assert text_of(t, links[0]) == "door (alpha Issue-1)"
    assert page_data(text)["band"]["milestone"]["text"] == expected


@pytest.mark.parametrize("state,fields,source", [
    ("unknown_project", NAMED, "the portfolio file"),
    ("site_not_built", {**NAMED, "reason": "no WBS.md: x"}, "the portfolio file"),
    ("no_leaf", NAMED, "WBS.md of alpha and the portfolio file"),
    ("reached", {**NAMED, "leaf_state": "done", "leaves": 1}, "WBS.md of alpha and the portfolio file"),
])
def test_milestone_source_names_only_what_was_read(demo_model, state, fields, source):
    # No WBS.md is read for an unknown project or a site not built: the source names the portfolio file alone.
    from gantry.links import leaf_href
    from gantry.milestone import MilestoneStatus

    href = leaf_href("alpha", "Issue-1", from_top=True) if state == "reached" else None
    text = render_band(*demo_model, milestone=MilestoneStatus(state, href=href, **fields))
    t = tree(text)
    assert t.elements[band_figure(t, "milestone")]["attrs"]["data-source"] == source
    assert page_data(text)["band"]["milestone"]["source"] == source


def test_band_names_no_leaf_on_the_page(tmp_path):
    copy = samples(tmp_path)
    replace_bytes(copy / "portfolio.md", 'issue = "Issue-5"', 'issue = "Issue-99"')
    text, result = page(copy)
    assert [e.kind for e in result.portfolio_entries] == ["milestone_no_leaf"]
    milestone, _ = band_texts(text)
    assert milestone.endswith(": names no leaf")
    assert milestone == f"keeper's door repainted ({SMALL} Issue-99): names no leaf"


@pytest.mark.verifies("gantry:QA-5")
def test_strategic_hostile_band(tmp_path, demo_model):
    import json
    from dataclasses import replace

    from gantry.binding import binding_from_plan
    from gantry.links import leaf_href
    from gantry.milestone import MilestoneStatus

    # (a) a hostile not-built project and label, through the reader and the build.
    copy = samples(tmp_path)
    append_bytes(copy / "devagent" / "config.toml", f'\n[project.{toml_key(HOSTILE[3])}]\ndevdoc_dir = "../ghost"\n')
    hp.rewrite_document(copy, lambda doc: hp.append_not_read(doc, HOSTILE[3], "no_devdoc_dir", hp.ABSENT_REASON))
    replace_bytes(copy / "portfolio.md", f'project = "{SMALL}"', f"project = {json.dumps(HOSTILE[3])}")
    replace_bytes(copy / "portfolio.md", "label = \"keeper's door repainted\"", f"label = {json.dumps(HOSTILE[10])}")
    text, _ = page(copy)
    data = assert_page_safe(text, [HOSTILE[3], HOSTILE[10]])
    assert_no_external_resources(text, links=[SAMPLE_LINK[1]])
    assert data["band"]["milestone"]["state"] == "site_not_built"
    # (b) a constructed milestone and pool: label, site, issue and pool are hostile.
    result, model = demo_model
    plan = result.plan
    hostile = MilestoneStatus("not_reached", label=HOSTILE[0], site=HOSTILE[3], issue=HOSTILE[2],
                              href=leaf_href(HOSTILE[3], HOSTILE[2], from_top=True), leaf_state="pending", leaves=1)
    pool = binding_from_plan(replace(plan, binding={"pool": HOSTILE[4], "first_day": None, "text": HOSTILE[4]}))
    text = render_band(result, model, milestone=hostile, binding=pool)
    assert_page_safe(text, [HOSTILE[0], HOSTILE[3], HOSTILE[2], HOSTILE[4]])
    assert_no_external_resources(text)
    # (c) a hostile planner reason.
    reason = binding_from_plan(replace(plan, status="no_plan", reason=HOSTILE[1]))
    text = render_band(result, model, binding=reason)
    assert_page_safe(text, [HOSTILE[1]])
    assert_no_external_resources(text)


# --- the band's one-liner (AC10) ---------------------------------------------------------------

BAND_ONE_LINER = ("import sys; sys.path.insert(0, 'tests'); from helpers_strategic import band_line; "
                  "print(band_line(sys.argv[1]))")
DEMO_BAND_LINE = "milestone: not reached; binding: operator attention hours"


def written_page_path(copy):
    page(copy)
    return copy / "out" / "strategic.html"


@pytest.mark.verifies("gantry:FR-15")
def test_band_line_words_only(tmp_path):
    from test_milestone import REACHED

    demo_path = written_page_path(samples(tmp_path / "demo"))
    reached = samples(tmp_path / "reached")
    (reached / "portfolio.md").write_bytes(REACHED.read_bytes())
    lines = [band_line(demo_path), band_line(written_page_path(reached)),
             band_line(written_page_path(no_portfolio_copy(tmp_path / "bare")))]
    assert lines == [DEMO_BAND_LINE, "milestone: reached; binding: operator attention hours",
                     "milestone: no portfolio file configured; binding: no data"]
    for line in lines:
        for needle in ("Issue-", SMALL, "keeper", "old paint", "no portfolio_file is configured", "week plan as of"):
            assert needle not in line, (needle, line)


def test_band_line_rejects_a_rendered_mismatch(tmp_path):
    path = written_page_path(samples(tmp_path))
    text = path.read_bytes().decode("utf-8")
    for old, new in (("not reached: pending</span>", "reached</span>"),
                     ("(week plan basis)</span>", "(week plan basis) edited</span>")):
        assert text.count(old) == 1
        edited = tmp_path / "edited.html"
        edited.write_bytes(text.replace(old, new).encode("utf-8"))
        with pytest.raises(AssertionError, match="differs from the page's data"):
            band_line(edited)
    assert band_line(path) == DEMO_BAND_LINE


def test_band_line_subprocess(tmp_path):
    path = written_page_path(samples(tmp_path))
    ran = subprocess.run([sys.executable, "-c", BAND_ONE_LINER, str(path)], cwd=ROOT, capture_output=True, check=True)
    assert ran.stdout.decode("utf-8").splitlines() == [DEMO_BAND_LINE]
