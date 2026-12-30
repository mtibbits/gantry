"""The worksite page: its model, its rendering and its script (#9).

The model tests need no Node; the page-script tests take the `node` fixture.
Every literal is hand-derived from tests/fixtures/wbs/.
"""

import dataclasses
import fnmatch
import functools
import math
import re
import shutil
import tomllib
from html.parser import HTMLParser
from types import SimpleNamespace

import pytest

import helpers_portfolio as hp
from helpers_docs import markdown_text
from commit_check import path_form_hits
from gantry.attention import MESSAGES as H_MESSAGES, check_h
from gantry.build import site_data
from gantry.config import SiteOverride
from gantry.config import load_config as load_installation
from gantry.inputs import MESSAGES as INPUT_MESSAGES
from gantry.inputs import NO_TIERS_SCHEMA, EstimatesSource, apply_inputs
from gantry.links import leaf_anchor
from gantry.model import Estimate, EstValue, Leaf, Models, Row, SiteData
from gantry.estimates_file import find_estimates_file, read_estimates_file
from gantry.roots import directory_roots
from gantry.sites import SiteEntry, config_roots
from gantry import phases, render
from gantry.render import CLASS_TOKENS
from gantry.schedule import limit, plan
from gantry.views import leafbox, worksite
from gantry.views.worksite import (
    DATES,
    DATES_ONE,
    ESTIMATES_LINE,
    ESTIMATES_UNDATED,
    INCLUDES,
    INCLUDES_ONE,
    NO_LEAVES,
    NO_OPEN,
    NO_TIERS,
    NOTHING_MISSING,
    SCHEDULE_LABEL,
    page_model,
    render_model,
    render_page,
)
from gantry.portfolio_json import map_document, tag
from page_safety import CSP_CONTENT, HOSTILE, assert_no_external_resources, assert_page_safe
from helpers_config import demo_build, matched_sites, page_ids
from page_script.harness import Planted, open_page, run_function
from sample_roles import BUSY, OWN_UNIT, READABLE, UNESTIMATED
from test_samples import ROOT, SAMPLES
from test_source_scan import code_files

FIXTURES = ROOT / "tests" / "fixtures" / "wbs"
INPUTS = ROOT / "tests" / "fixtures" / "inputs"
SAMPLE_ROOTS = directory_roots([SAMPLES])  # the sample sites, read where they are (#59)
PAGE_ASSETS = ("gantry/templates/worksite.html", "gantry/templates/index.html", "gantry/templates/strategic.html",
               "gantry/static/schedule.js", "gantry/static/worksite.js", "gantry/templates/week.html",
               "gantry/static/week.js", "gantry/templates/leaf_colours.css", "gantry/templates/leaf_phases.css",
               "gantry/templates/rtm.html", "gantry/static/rtm.js", "gantry/templates/look_back.html",
               "gantry/static/look_back.js", "gantry/templates/nav.css", "gantry/templates/lanes.html",
               "gantry/static/lanes.js", "gantry/templates/daily.html", "gantry/templates/nav_outside.css",
               "gantry/static/daily.js", "gantry/static/live.js")


def fixture(name):
    return hp.fixture_site(name)


def model(name="page", unit=24, data=None):
    return page_model("alpha", fixture(name) if data is None else data, default_unit_hours=unit)


def planned(m, lanes):
    return plan(m["schedule"]["items"], lanes)


def by_key(m):
    return {leaf["key"]: leaf for leaf in m["leaves"]}


def p0_of(m):
    return [leaf["key"] for leaf in m["leaves"] if leaf["eff"] == 0]


def with_leaf(data, key, **changes):
    leaves = tuple(dataclasses.replace(leaf, **changes) if leaf.key == key else leaf for leaf in data.leaves)
    return dataclasses.replace(data, leaves=leaves)


# --- the page model ------------------------------------------------------------


@pytest.mark.verifies("gantry:FR-4")
def test_page_fixture_plan_at_4_lanes():
    m = model()
    assert planned(m, 4) == {
        "Issue-2": (0, 24, 0), "Issue-11": (0, 24, 1), "2.6": (0, 24, 2), "Issue-15": (0, 24, 3),
        "Issue-3": (24, 48, 0), "Issue-12": (24, 48, 1), "Issue-20": (24, 48, 2),
        "Issue-4": (48, 72, 0), "Issue-13": (72, 96, 0), "Issue-5": (72, 96, 1),
        "Issue-7": (96, 120, 0), "Issue-9": (96, 120, 1), "Issue-14": (96, 120, 2),
        "1.7": (120, 144, 0),
    }
    assert limit(m["schedule"]["items"], 4) == "chain"
    assert limit(m["schedule"]["items"], 1) == "capacity"


@pytest.mark.verifies("gantry:FR-2")
def test_rolling_wave_set():
    leaves = by_key(model())
    boxes = {k for k, leaf in leaves.items() if leaf["linked"] and leaf["wave_full"]}
    circles = {k for k, leaf in leaves.items() if leaf["linked"] and not leaf["wave_full"]}
    assert boxes == {"Issue-2", "Issue-3", "Issue-4", "Issue-5", "Issue-9", "1.7",
                     "Issue-7", "Issue-14", "Issue-11", "Issue-12"}
    assert circles == {"Issue-13"}
    # Each rule on its own: slack, own P1, ~ and the horizon.
    assert all(leaves[k]["slack"] == 0 for k in ("Issue-5", "Issue-9", "1.7"))
    plan4 = planned(model(), 4)
    assert all(plan4[k][0] >= 60 for k in ("Issue-5", "Issue-9", "1.7", "Issue-7", "Issue-14"))
    assert leaves["Issue-7"]["priority"] == "P1" and leaves["Issue-7"]["slack"] == 1
    assert leaves["Issue-14"]["state"] == "in_progress" and leaves["Issue-14"]["slack"] == 1
    assert leaves["Issue-11"]["slack"] == 4 and plan4["Issue-12"][0] < 60
    # Issue-13's P1 is effective (from Issue-7), not its own.
    assert leaves["Issue-13"]["eff"] == 1 and leaves["Issue-13"]["priority"] is None


def test_no_epic_lane():
    m = model()
    assert [lane["key"] for lane in m["lanes"]] == ["Issue-1", "Issue-10", None]
    assert [lane["name"] for lane in m["lanes"]] == ["Ground works", "Frame", "no epic"]
    assert by_key(m)["Issue-20"]["lane"] == 2


def test_panel_lines():
    assert model()["panel"] == [
        "2 leaves have no issue: id and are named by outline position",
        "WBS.md line 15: depends_on entry 'Issue-99' names no issue: id in this file",
    ]


def test_foreign_entries():
    leaves = by_key(model())
    assert leaves["Issue-15"]["foreign"] == ["beta:Issue-3 (on another site)", "gamma:Issue-1 (on another site)"]
    assert leaves["Issue-11"]["foreign"] == ["gamma:Issue-1 (on another site)"]
    ground = [leaf for leaf in leaves.values() if leaf["lane"] == 0]
    assert len(ground) == 6
    assert all(leaf["foreign"] == [] for leaf in ground)


def test_stuck_blocked_parked_are_open_work():
    m = model("states", unit=6)
    leaves = by_key(m)
    assert {k: leaves[k]["sc"] for k in ("Issue-2", "Issue-4", "Issue-6")} == {
        "Issue-2": "st-stuck", "Issue-4": "st-blocked", "Issue-6": "st-parked"}
    assert all(leaves[k]["linked"] for k in ("Issue-2", "Issue-4", "Issue-6"))
    assert {i["key"] for i in m["schedule"]["items"]} >= {"Issue-2", "Issue-4", "Issue-6"}
    assert planned(m, 4) == {
        "Issue-1": (0, 6, 0), "Issue-4": (0, 6, 1), "Issue-6": (0, 6, 2),
        "Issue-2": (6, 12, 0), "Issue-5": (6, 12, 1), "Issue-7": (6, 12, 2),
        "Issue-3": (12, 18, 0),
    }
    assert m["notes"]["stuck"] == "3 stuck, blocked or parked leaves are scheduled as if an agent could start them"
    assert model()["notes"]["stuck"] is None
    one = model("states", unit=6, data=hp.site(hp.node("Alone", glyph="!", issue="Issue-1")))
    assert one["notes"]["stuck"] == "1 stuck, blocked or parked leaf is scheduled as if an agent could start it"


def test_cycle_fixture():
    m = model("cycle")
    assert m["network"]["nodes"] == ["Issue-4", "Issue-5"]
    assert {i["key"] for i in m["schedule"]["items"]} == {"Issue-4", "Issue-5", "Issue-6", "Issue-9"}
    assert m["panel"] == [
        "WBS.md line 2: dependency cycle among 'Issue-1', 'Issue-2'",
        "WBS.md line 2: 'Issue-1' waits on a cycle",
        "WBS.md line 3: 'Issue-2' waits on a cycle",
        "WBS.md line 4: 'Issue-3' waits on a cycle",
    ]
    for lanes in range(1, 9):
        assert len(planned(m, lanes)) == 4


@pytest.mark.verifies("gantry:FR-7")
def test_default_unit_hours_drive_durations():
    from sample_roles import UNESTIMATED

    data = hp.sample_site(UNESTIMATED)
    six = page_model(UNESTIMATED, data, default_unit_hours=6)
    assert six["schedule"]["items"]
    assert all(i["hours"] == 6 for i in six["schedule"]["items"])
    assert all(leaf["unestimated"] for leaf in six["leaves"])
    assert six["unestimated"]["site"] == len(six["schedule"]["items"])
    other = page_model(UNESTIMATED, data, default_unit_hours=7.5)
    assert all(i["hours"] == 7.5 for i in other["schedule"]["items"])
    end = lambda m: max(e for _, e, _ in plan(m["schedule"]["items"], 4).values())
    assert end(other) != end(six)


@pytest.mark.verifies("gantry:FR-5")
def test_estimate_midpoint():
    data = with_leaf(fixture("page"), "Issue-2", estimate=Estimate(2, 5, "est", "time", "S", "confirmed estimate"))
    m = model(data=data)
    leaf = by_key(m)["Issue-2"]
    assert (leaf["hours"], leaf["lo"], leaf["hi"], leaf["unestimated"]) == (3.5, 2, 5, False)
    assert (leaf["source"], leaf["effort"], leaf["provenance"]) == ("est", "S", "confirmed estimate")
    assert m["unestimated"]["site"] == len(m["schedule"]["items"]) - 1
    # The reader validates an hours range (gantry/portfolio_json.py); Estimate refuses a bad one.
    default = model(data=with_leaf(fixture("page"), "Issue-2", estimate=Estimate(24, 24, "default", "absent", None)))
    assert by_key(default)["Issue-2"]["unestimated"] is True


@pytest.mark.verifies("gantry:FR-3")
def test_model_tiers_table_and_line():
    tiers = Models("opus", "fable", "estimates_file")
    m = model(data=with_leaf(fixture("page"), "Issue-11", models=tiers))
    leaf = by_key(m)["Issue-11"]
    assert leaf["models"] == ["opus", "fable"]
    assert leaf["mc"] == ["m-opus", "m-fable"]
    frame = m["lanes"][1]
    assert {side: dict(pairs) for side, pairs in frame["models"].items()} == {
        "think": {"opus": 1}, "check": {"fable": 1}}
    assert m["notes"]["no_tiers"] is None
    plain = model()
    assert plain["notes"]["no_tiers"] == NO_TIERS
    assert all(leaf["models"] is None and leaf["mc"] is None for leaf in plain["leaves"])


def test_empty_and_all_finished_sites():
    empty = model("empty")
    assert empty["empty"] is True
    assert empty["panel"] == ["WBS.md has no node lines"]
    done = model(data=hp.site(hp.node("Done", glyph="x", issue="Issue-1")))
    assert done["empty"] is False
    assert done["schedule"]["items"] == [] and done["lanes"] == []


# --- the rendered page, read statically ------------------------------------------

# The classes the page's own markup and script use; every other class is a
# CLASS_TOKENS token from the data.
STRUCTURAL = {
    "alt", "arrow", "arrow-crit", "arrow-cross", "band", "band-split", "band-t", "box", "col-cap",
    "col-num", "col-rule", "compact", "controls", "cross", "detail", "dot", "dot-form", "dot-k", "dot-l",
    "e-all", "e-wave", "edge", "edges", "eyebrow", "full-form", "g-axis", "g-grid", "g-hrs",
    "g-leaf", "g-mark", "g-name", "g-prio", "g-sub", "g-toggle", "gantt", "gone", "hot", "k",
    "label", "lane", "lane-free", "lane-label", "lane-name", "lane-num", "legend", "legend-row",
    "lit", "ln", "mk-end", "mode-wave", "mono", "mt-h", "mt-m", "mt-row", "mt-rule", "mt-sw",
    "mt-v", "net", "nid", "nmeta", "node", "note", "ntitle", "outline", "panel", "plate", "prose",
    "seg", "sw", "tracing", "work", "wrap", "zero",
    # The chain's rails under a schedule bar (#139).
    "rail",
    # The no-tier circle's slash and the plain size key (#106).
    "dot-none", "sz",
    # The state legend's outline swatches (#106).
    "sk-o",
    # The cross-site corner mark (#106).
    "xmark",
    # The capped circle's ring and its legend key (#116).
    "dot-cap", "sz-cap",
    # The workflow phase row (#173).
    "ph-svg", "ph-row", "ph-cell", "ph-box", "ph-mark", "ph-t", "ph-done", "ph-current", "ph-stuck", "ph-parked",
    "ph-blocked", "ph-ahead", "ph-none", "ph-unknown",
    # The re-ported prototype figures (#10).
    "limits", "lim-label", "lim-val", "lim-note", "lim-axis", "bar-crit", "bar-open", "span", "summary",
    "mk-crit", "pmark",
    # The leaf anchors, the finished list and the build stamp (#11).
    "anchor", "finished", "stamp",
    # The trace: chips, the requirements panel and the trace report (#20).
    "chip", "chip-box", "chip-t", "chip-more", "reqs", "req", "req-row", "req-count", "req-more", "req-detail",
    "trace", "trace-cat",
    # The selection's fixed mark classes and the collapsed row's lit count (#20).
    "req-direct", "req-indirect", "req-on", "req-need", "selecting", "g-lit",
    # The path to a requirement's work (#77): its box and its two marks.
    "req-path", "path-end", "path-list", "path-why", "req-upstream", "req-chain",
    # The threshold and objective box and the objective mark (#79).
    "req-objective", "path-section", "path-statement", "path-end-t", "path-waits", "path-divider",
    # Boxes on another site, their links and the flagged leaf (#68).
    "arrow-foreign", "fbox", "fb", "fid", "ftitle", "fedge", "xsite", "fbox-open", "fbox-none",
    # The "Served from other sites" panel: its list (xsite, shared with #68) and its items (#21).
    "xleaf",
    # The leaf details pane (#80).
    "sheet", "docked", "pane", "pinned", "sr-only", "pin", "pane-sched",
    # Verification on the page (#74).
    "req-state", "req-notes", "req-tests-more", "req-tests",
}
VOID = {"meta", "br", "img", "input", "link", "hr"}


class _Tree(HTMLParser):
    """Each element with its parent, and the text outside script and style."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.elements, self.stack, self.visible, self.foreign = [], [], [], 0

    def set_cdata_mode(self, elem, *args, **kwargs):
        # Inside svg nothing is raw text, as in a browser (page_safety does the same).
        if not self.foreign:
            super().set_cdata_mode(elem, *args, **kwargs)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.foreign += tag == "svg"
        self.elements.append({"tag": tag, "attrs": attrs, "classes": (attrs.get("class") or "").split(),
                              "parent": self.stack[-1] if self.stack else None, "text": []})
        if tag not in VOID:
            self.stack.append(len(self.elements) - 1)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        self.foreign -= tag == "svg" and self.foreign > 0
        for i in range(len(self.stack) - 1, -1, -1):
            if self.elements[self.stack[i]]["tag"] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        for i in self.stack:
            self.elements[i]["text"].append(data)
        if not any(self.elements[i]["tag"] in ("script", "style") for i in self.stack):
            self.visible.append(data)


def tree(page):
    t = _Tree()
    t.feed(page)
    t.close()
    return t


def find(t, tag=None, classes=(), within=None):
    """The indices of the elements with this tag and classes, under `within` if given."""
    out = []
    for i, el in enumerate(t.elements):
        if (tag is None or el["tag"] == tag) and set(classes) <= set(el["classes"]):
            if within is None or within in ancestors(t, i):
                out.append(i)
    return out


def ancestors(t, i):
    found = []
    while (i := t.elements[i]["parent"]) is not None:
        found.append(i)
    return found


def text_of(t, i):
    return "".join(t.elements[i]["text"])


def visible_text(page):
    return "".join(tree(page).visible)


def page_for(name="page", unit=6, data=None, site="alpha"):
    return render_page(site, fixture(name) if data is None else data, default_unit_hours=unit)


def sample_page(site):
    return render_page(site, hp.sample_site(site), default_unit_hours=6)


def with_tiers(data, thinking="opus", checking="fable"):
    tiers = Models(thinking, checking, "estimates_file")
    return dataclasses.replace(data, leaves=tuple(dataclasses.replace(leaf, models=tiers) for leaf in data.leaves))


EPIC = "Issue-1"


def _leaf(key, issue, outline, title, epic, line, **kw):
    return Leaf(key, issue, outline, title, " ", "pending", True, kw.pop("priority", None), (),
                kw.pop("meta", {}), epic, line, **kw)


def hostile_site():
    """Site data with a HOSTILE value in every record field a page shows."""
    h = HOSTILE
    leaves = (
        _leaf(h[7], h[7], "1.1", h[0], EPIC, 2, priority=tag(h[5]), meta={"issue": tag(h[7]), "note": tag(h[6])},
              flags=[h[9]]),
        _leaf(h[1], h[1], "1.2", h[8], EPIC, 3, models=Models(h[3], None, "estimates_file")),
        _leaf(h[2], None, "1.3", h[10], EPIC, 4),
        # devagent reads a hostile est as unparseable, its raw kept (#13).
        _leaf("Issue-4", "Issue-4", "2", "Plain", None, 5, meta={"est": tag(h[2])},
              est=EstValue("unparseable", raw=h[2])),
    )
    rows = (Row(EPIC, EPIC, "1", h[4], " ", "pending", 1, None, {}),)
    links = ((h[7], h[1]), (h[1], h[2]), (h[2], "Issue-4"))
    return SiteData(leaves, rows, links, (), (), schema_models=True)


# Shown on the base page: the keys, titles, epic name and priority; with
# hostile_inputs also the estimates file's name (1) and a thinking tier (0).
ALWAYS = [HOSTILE[i] for i in (7, 1, 2, 0, 8, 10, 4, 5)]
# Shown only in the detail of the leaf that holds them: its metadata and flag,
# HOSTILE[1]'s tier (a value no per-epic table row counts, #14), and Issue-4's est:.
DETAIL = {HOSTILE[7]: [HOSTILE[6], HOSTILE[9]], HOSTILE[1]: [HOSTILE[3]], "Issue-4": [HOSTILE[2]]}
# With hostile_inputs, Issue-4's detail also shows its effort, checking tier and flags.
INPUT_DETAIL = {**DETAIL, "Issue-4": [HOSTILE[2], HOSTILE[8], HOSTILE[6], HOSTILE[10]]}


@pytest.mark.verifies("gantry:QA-5")
def test_hostile_data_page_is_safe():
    data = assert_page_safe(render_page("alpha", hostile_site(), default_unit_hours=6), HOSTILE)
    leaves = {leaf["key"]: leaf for leaf in data["leaves"]}
    assert list(leaves) == [HOSTILE[7], HOSTILE[1], HOSTILE[2], "Issue-4"]
    first = leaves["__proto__"]
    assert (first["title"], first["priority"], first["flags"]) == (HOSTILE[0], HOSTILE[5], [HOSTILE[9]])
    assert ["note", HOSTILE[6]] in first["meta"]
    assert leaves[HOSTILE[1]]["title"] == HOSTILE[8]
    assert leaves[HOSTILE[1]]["models"] == [HOSTILE[3], None]
    assert (leaves[HOSTILE[2]]["issue"], leaves[HOSTILE[2]]["title"]) == (None, HOSTILE[10])
    assert data["lanes"][0]["name"] == HOSTILE[4]


def test_hostile_h_values_listed_safely():
    """A HOSTILE h: on every leaf: the page stays safe and the panel lists each one.

    A new guard, not a fix: the panel already escapes any entry's message. The
    planted leg is met by the leaf details' metadata; the panel equality is
    what proves the bad_h message path.
    """
    leaves = tuple(_leaf(f"Issue-{n}", f"Issue-{n}", str(n), "Plain", None, n,
                         meta={"issue": tag(f"Issue-{n}"), "h": tag(h)}) for n, h in enumerate(HOSTILE, start=1))
    data = check_h(SiteData(leaves, (), (), (), (), schema_models=True), "alpha")
    embedded = assert_page_safe(render_page("alpha", data, default_unit_hours=6), HOSTILE)
    assert embedded["panel"] == [H_MESSAGES["bad_h"].format(line=leaf.line, raw=leaf.meta["h"], key=leaf.key)
                                 for leaf in leaves]


H_LINE_RE = re.compile(r"WBS\.md line \d+: h: ")


def built_panel(out, site):
    return assert_page_safe((out / "sites" / f"{site}.html").read_bytes().decode("utf-8"), [])["panel"]


def assert_quarry_lists_bad_h(copy, panel):
    """Of every bad_h message quarry's h: values could give, the panel lists only Issue-7's."""
    data = hp.sample_site(UNESTIMATED)
    held = [n for n in (*data.leaves, *data.rows) if "h" in n.meta]
    assert len(held) == 4
    possible = {H_MESSAGES[kind].format(line=n.line, raw=n.meta["h"], key=n.key)
                for n in held for kind in ("bad_h", "h_on_row")}
    (seven,) = [n for n in held if n.key == "Issue-7"]
    expected = [H_MESSAGES["bad_h"].format(line=seven.line, raw="high", key="Issue-7")]
    assert [line for line in panel if line in possible] == expected
    assert [line for line in panel if H_LINE_RE.match(line)] == expected


def test_demo_build_panel_lists_bad_h(tmp_path, monkeypatch):
    code, out, _, err = demo_build(tmp_path, monkeypatch)
    assert code == 0, err
    assert_quarry_lists_bad_h(out.parent, built_panel(out, UNESTIMATED))
    for site in sorted(READABLE - {UNESTIMATED}):
        assert [line for line in built_panel(out, site) if H_LINE_RE.match(line)] == [], site


def test_site_build_panel_lists_bad_h(tmp_path, monkeypatch):
    code, out, _, err = demo_build(tmp_path, monkeypatch, "--site", UNESTIMATED)
    assert code == 0, err
    assert_quarry_lists_bad_h(out.parent, built_panel(out, UNESTIMATED))


def hostile_inputs(tmp_path):
    """apply_inputs over hostile_site, with HOSTILE values in Issue-4's estimates row.

    The file name is planted in the EstimatesSource, never on disk: Windows
    refuses <>"| in a file name.
    """
    h = HOSTILE
    folder = tmp_path / "hostile"
    folder.mkdir()
    row = f"| #4 | {h[8]} | 1-2 | {h[0]} | {h[6]} | {h[10]} |"
    text = "| # | effort | hours | thinking | checking | flags |\n|---|---|---|---|---|---|\n" + row + "\n"
    (folder / "estimates-2026-01-01.md").write_bytes(text.encode("utf-8"))
    config = SimpleNamespace(sites={}, default_unit_hours=6)
    site = hostile_site()
    inputs = apply_inputs(directory_roots([folder]), SiteEntry("alpha", folder, None), site, config)
    # No row can name the other leaves (their keys are no Issue-N), so their
    # hand-set tier and flag are put back: every HOSTILE value stays planted.
    leaves = tuple(new if new.key == "Issue-4" else dataclasses.replace(new, models=old.models, flags=old.flags)
                   for new, old in zip(inputs.data.leaves, site.leaves))
    inputs = dataclasses.replace(inputs, data=dataclasses.replace(inputs.data, leaves=leaves))
    assert inputs.data.leaves[3].models == Models(h[0], h[6], "estimates_file")
    assert (inputs.data.leaves[3].estimate.effort, inputs.data.leaves[3].flags) == (h[8], h[10])
    return dataclasses.replace(inputs, estimates=EstimatesSource(h[1], None))


@pytest.mark.verifies("gantry:QA-5")
def test_hostile_inputs_page_is_safe(tmp_path):
    inputs = hostile_inputs(tmp_path)
    data = assert_page_safe(page_with(inputs), HOSTILE)
    four = {leaf["key"]: leaf for leaf in data["leaves"]}["Issue-4"]
    assert (four["effort"], four["models"], four["flags"]) == (HOSTILE[8], [HOSTILE[0], HOSTILE[6]], [HOSTILE[10]])
    assert ["est", HOSTILE[2]] in four["meta"]
    assert data["notes"]["estimates"] == ESTIMATES_UNDATED.format(name=HOSTILE[1])
    assert any(repr(HOSTILE[2]) in line for line in data["panel"])


def built_pages():
    pages = {name: page_for(name) for name in ("page", "states", "cycle", "empty")}
    pages["hostile"] = render_page("alpha", hostile_site(), default_unit_hours=6)
    pages.update({site: sample_page(site) for site in sorted(READABLE)})
    return pages


@pytest.mark.verifies("gantry:QA-5", "gantry:SR-2")
def test_no_external_resources_on_built_pages():
    pages = built_pages()
    assert len(pages) == 9
    for name, page in pages.items():
        assert_no_external_resources(page)
        assert_page_safe(page, [])
        assert page.startswith("<!doctype html>\n"), name


N = "(?:711|724|729|736|742|748|580|581|705|745)"
DEVAGENT_FORMS = {
    "epic": re.compile("#" + N + r"(?!\d)"),
    "lane order": re.compile(r"(?<!\d)" + N + r"(?:[\s,'\"]+" + N + r")+(?!\d)"),
    "aria-label": re.compile("open devagent WBS leaves", re.I),
    "caption": re.compile("your own attention as a shared limit", re.I),
    "network description": re.compile("issue trust gate", re.I),
    "title": re.compile("devagent WBS Network", re.I),
}
POSITIVE = {
    "epic": "covered by #745.",
    "lane order": "LANE_ORDER = [711, 'Unassigned', 724, 729]",
    "aria-label": "network of the Open Devagent WBS leaves",
    "caption": "does not model your own attention as a shared limit",
    "network description": "in epic 711, the Issue Trust Gate",
    "title": "<title>devagent WBS network</title>",
}


# Reviewed literals, each allowed as an exact string in one file only.
ALLOWED_DEVAGENT = {
    # #38: the week view's allocation-rule line quotes devagent's forecast issue as the issue words it.
    "gantry/views/week.py": "(mtibbits/devagent#745)",
    # #29: the WIP thief's lanes line cites devagent's per-machine lane records issue as its no-data reason.
    "gantry/thieves.py": "(mtibbits/devagent#748)",
}


def devagent_hits(text, allowed=None):
    if allowed is not None:
        text = text.replace(allowed, "")
    return [name for name, form in DEVAGENT_FORMS.items() if form.search(text)]


def test_no_prototype_devagent_content():
    for name, text in POSITIVE.items():
        assert name in devagent_hits(text), name
    assert devagent_hits("#7110 and 7110, 7240 and 711") == []
    files = [p for p in code_files(ROOT) if p.startswith("gantry/")]
    assert set(PAGE_ASSETS) | {"gantry/views/worksite.py"} <= set(files)
    assert set(ALLOWED_DEVAGENT) <= set(files)
    found = {p: hits for p in files
             if (hits := devagent_hits((ROOT / p).read_bytes().decode("utf-8"), ALLOWED_DEVAGENT.get(p)))}
    assert found == {}


def test_devagent_allowance_is_exact_and_scoped():
    assert len(ALLOWED_DEVAGENT) == 2
    for path, literal in ALLOWED_DEVAGENT.items():
        number = literal.rsplit("#", 1)[1].rstrip(")")
        text = (ROOT / path).read_bytes().decode("utf-8")
        # Load-bearing: without the allowance the file is a hit.
        assert devagent_hits(text) == ["epic"], path
        # The same text anywhere else, or a near form, still fails.
        assert devagent_hits(f"x {literal} y") == ["epic"], path
        assert devagent_hits(f"x (devagent#{number}) y", literal) == ["epic"], path
        assert devagent_hits(f"x #{number} y", literal) == ["epic"], path


def test_page_assets_hold_no_path_form():
    for rel in PAGE_ASSETS:
        assert path_form_hits((ROOT / rel).read_bytes().decode("utf-8")) == [], rel


def test_sample_page_lane_default_4():
    t = tree(sample_page(BUSY))
    (select,) = [i for i in find(t, "select") if t.elements[i]["attrs"].get("data-control") == "lanes"]
    options = [t.elements[i]["attrs"] for i in find(t, "option", within=select)]
    assert [o["value"] for o in options] == [str(n) for n in range(1, 9)]
    assert [o["value"] for o in options if "selected" in o] == ["4"]


@pytest.mark.verifies("gantry:FR-4")
def test_page_texts_present():
    page = visible_text(page_for("page"))
    assert SCHEDULE_LABEL in page
    assert "stuck, blocked or parked" not in page
    states = visible_text(page_for("states"))
    assert "3 stuck, blocked or parked leaves are scheduled as if an agent could start them" in states
    empty = visible_text(page_for("empty"))
    assert NO_LEAVES in empty
    done = visible_text(render_page("alpha", hp.site(hp.node("Done", glyph="x", issue="Issue-1")), default_unit_hours=6))
    assert NO_OPEN in done
    assert "The index page gives" not in done


def bands(t, node):
    return [set(t.elements[i]["classes"]) for i in find(t, "rect", ["band"], within=node)]


@pytest.mark.verifies("gantry:FR-3")
def test_model_band_and_table():
    t = tree(page_for(data=with_tiers(fixture("page"))))
    nodes = find(t, "g", ["node"])
    assert len(nodes) == 11
    for node in nodes:
        assert bands(t, node) == [{"band", "m-opus"}, {"band", "m-fable"}]
    counts = []
    for label in find(t, "g", ["lane-label"]):
        rows = find(t, "g", ["mt-row"], within=label)
        counts.append([[text_of(t, j) for j in find(t, "text", within=r)] for r in rows])
    assert counts == [
        [["opus", "6", "–"], ["fable", "–", "6"]],
        [["opus", "7", "–"], ["fable", "–", "7"]],
        [["opus", "1", "–"], ["fable", "–", "1"]],
    ]
    assert NO_TIERS not in visible_text(page_for(data=with_tiers(fixture("page"))))
    plain = page_for()
    assert find(tree(plain), "rect", ["band"]) == []
    assert find(tree(plain), "g", ["mt-row"]) == []
    assert visible_text(plain).count(NO_TIERS) == 1


def test_hostile_tier_gets_fallback_class():
    t = tree(render_page("alpha", hostile_site(), default_unit_hours=6))
    (node,) = [i for i in find(t, "g", ["node"]) if t.elements[i]["attrs"]["data-item"] == HOSTILE[1]]
    assert bands(t, node) == [{"band", "m-other"}, {"band", "m-none"}]
    used = {c for el in t.elements for c in el["classes"]}
    assert used - CLASS_TOKENS - STRUCTURAL == set()


def test_cross_link_is_only_dashed_edge():
    t = tree(page_for())
    ends = {(t.elements[i]["attrs"]["data-u"], t.elements[i]["attrs"]["data-v"])
            for i in find(t, "path", ["edge", "cross"])}
    assert ends == {("Issue-4", "Issue-13")}
    all_ends = {(t.elements[i]["attrs"]["data-u"], t.elements[i]["attrs"]["data-v"]) for i in find(t, "path", ["edge"])}
    assert len(all_ends) == 9


def test_page_assets_are_package_data():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    setuptools = pyproject["tool"]["setuptools"]
    assert {"gantry", "gantry.views"} <= set(setuptools["packages"])
    globs = setuptools["package-data"]["gantry"]
    assets = sorted(p.relative_to(ROOT / "gantry").as_posix()
                    for folder in ("templates", "static") for p in (ROOT / "gantry" / folder).iterdir())
    assert assets == ["static/daily.js", "static/lanes.js", "static/live.js", "static/look_back.js", "static/rtm.js", "static/schedule.js",
                      "static/week.js", "static/worksite.js", "templates/daily.html", "templates/index.html",
                      "templates/lanes.html", "templates/leaf_colours.css", "templates/leaf_phases.css", "templates/look_back.html",
                      "templates/nav.css", "templates/nav_outside.css", "templates/rtm.html", "templates/strategic.html",
                      "templates/week.html", "templates/worksite.html"]
    for asset in assets:
        assert any(fnmatch.fnmatch(asset, g) for g in globs), asset


@pytest.mark.parametrize("bad", ["x </SCRIPT> y", "x <!-- y"])
def test_render_refuses_unsafe_asset(monkeypatch, bad):
    real = render.asset
    monkeypatch.setattr(render, "asset", lambda name: bad if name.endswith(".js") else real(name))
    with pytest.raises(ValueError, match="must not hold"):
        page_for()


# --- the optional inputs on the page (#10) --------------------------------------------


def inputs_for(folder, data, site="alpha", unit=6, estimates=None, configured=None):
    """apply_inputs over `site`'s SiteData in `folder`; `estimates` is copied in as a dated file."""
    folder.mkdir(parents=True, exist_ok=True)
    if estimates is not None:
        shutil.copyfile(estimates, folder / "estimates-2026-01-01.md")
    sites = {} if configured is None else {site: SiteOverride(None, configured)}
    config = SimpleNamespace(sites=sites, default_unit_hours=unit)
    return apply_inputs(directory_roots([folder]), SiteEntry(site, folder, None), data, config)


def sample_inputs(site):
    """apply_inputs over a sample site, read where it is."""
    config = SimpleNamespace(sites={}, default_unit_hours=6)
    return apply_inputs(SAMPLE_ROOTS, SiteEntry(site, SAMPLES / site, None), hp.sample_site(site), config)


def est_inputs(tmp_path):
    return inputs_for(tmp_path / "est", hp.fixture_site("est"), estimates=INPUTS / "estimates.md")


def all_estimated_inputs(tmp_path, estimates=None, configured=None):
    """all-estimated.md, with `estimates` copied in as a dated file or
    estimates.md copied in as the configured file named `configured`."""
    folder = tmp_path / "all"
    if configured is not None:
        folder.mkdir()
        shutil.copyfile(INPUTS / "estimates.md", folder / configured)
        configured = folder / configured
    return inputs_for(folder, hp.described_site("all-estimated"), estimates=estimates, configured=configured)


def model_with(inputs, site="alpha", unit=6):
    return page_model(site, inputs.data, default_unit_hours=unit, inputs=inputs)


def page_with(inputs, site="alpha", unit=6):
    return render_page(site, inputs.data, default_unit_hours=unit, inputs=inputs)


def labelled(t, attr="data-unestimated"):
    """{element index: N} for every element that carries `attr`."""
    return {i: int(el["attrs"][attr]) for i, el in enumerate(t.elements) if attr in el["attrs"]}


def by_id(t, ident):
    (i,) = [i for i, el in enumerate(t.elements) if el["attrs"].get("id") == ident]
    return i


def fragments(n):
    return [INCLUDES_ONE, DATES_ONE] if n == 1 else [INCLUDES.format(n=n), DATES.format(n=n)]


def assert_labels_follow_n(t):
    """Each labelled element shows its fragment iff its N is above 0; returns {index: N}."""
    found = labelled(t)
    assert found, "no labelled element"
    for i, n in found.items():
        text = text_of(t, i)
        if n:
            assert any(f in text for f in fragments(n)), (t.elements[i]["tag"], n, text)
        else:
            assert "unestimated lea" not in text, (t.elements[i]["tag"], text)
    return found


@pytest.mark.verifies("gantry:FR-7")
def test_unestimated_sample_every_leaf_marked():
    inputs = sample_inputs(UNESTIMATED)
    m = model_with(inputs, UNESTIMATED)
    assert m["leaves"] and all(leaf["unestimated"] and leaf["source"] == "default" for leaf in m["leaves"])
    t = tree(page_with(inputs, UNESTIMATED))
    nodes = find(t, "g", ["node"])
    assert nodes and all("unest" in t.elements[i]["classes"] for i in nodes)
    titles = [text_of(t, find(t, "title", within=i)[0]) for i in nodes]
    assert all(title.endswith(" · unestimated") for title in titles)


@pytest.mark.verifies("gantry:FR-7")
def test_unestimated_sample_labels():
    inputs = sample_inputs(UNESTIMATED)
    m = model_with(inputs, UNESTIMATED)
    t = tree(page_with(inputs, UNESTIMATED))
    found = assert_labels_follow_n(t)
    site = m["unestimated"]["site"]
    assert site == inputs.totals.unestimated_count == len(m["schedule"]["items"]) > 0
    gutter = find(t, "g", ["lane-label"])
    assert [found[i] for i in gutter] == [lane["unestimated"] for lane in m["lanes"]]
    assert sum(found[i] for i in gutter) == site
    assert found[by_id(t, "hours-note")] == m["unestimated"]["heaviest"]
    assert found[by_id(t, "g-dates")] == site
    assert text_of(t, by_id(t, "g-dates")) == DATES.format(n=site)


def test_all_estimated_fixture_labels_zero(tmp_path):
    inputs = all_estimated_inputs(tmp_path)
    page = page_with(inputs)
    found = assert_labels_follow_n(tree(page))
    assert set(found.values()) == {0}
    assert "unestimated lea" not in visible_text(page)


def test_mixed_epics_fixture(tmp_path):
    inputs = est_inputs(tmp_path)
    m = model_with(inputs)
    # Issue-1's lane: its non-time leaf and six with no est (their rows' hours are not read, #13).
    assert [(lane["key"], lane["unestimated"]) for lane in m["lanes"]] == [("Issue-1", 7), ("Issue-6", 6)]
    t = tree(page_with(inputs))
    found = assert_labels_follow_n(t)
    assert [found[i] for i in find(t, "g", ["lane-label"])] == [7, 6]
    assert found[by_id(t, "g-dates")] == 13 == inputs.totals.unestimated_count


@pytest.mark.verifies("gantry:FR-7")
def test_includes_unestimated_after_hours_leave_file(tmp_path):
    # est.md with estimates.md: only Issue-2 (3h), Issue-3 (1.5d) and Issue-5 (2-3d) are time values; the
    # other 13 scheduled open leaves are unestimated though nine of them have rows with hours (#13).
    inputs = est_inputs(tmp_path)
    assert inputs.totals.unestimated_count == 13
    t = tree(page_with(inputs))
    found = assert_labels_follow_n(t)
    for element in ("g-sum", "g-dates"):
        assert found[by_id(t, element)] == 13, element
    assert found[by_id(t, "hours-note")] > 0  # the unestimated leaves its own chain counts
    assert [found[i] for i in find(t, "g", ["lane-label"])] == [7, 6]
    assert "includes 13 unestimated leaves" in visible_text(page_with(inputs))


def test_estimates_line_names_file_and_date(tmp_path):
    harbor = sample_inputs(BUSY)
    assert ESTIMATES_LINE.format(name=harbor.estimates.name, date="2026-01-15") in visible_text(page_with(harbor, BUSY))
    configured = all_estimated_inputs(tmp_path, configured="my-estimates.md")
    assert ESTIMATES_UNDATED.format(name="my-estimates.md") in visible_text(page_with(configured))
    quarry = model_with(sample_inputs(UNESTIMATED), UNESTIMATED)
    assert "no estimates file" in quarry["panel"]
    assert quarry["notes"]["estimates"] is None


def test_estimates_line_names_invalid_date(tmp_path):
    # Driven end to end, so a dropped bad_date pass-through reddens (#108).
    inputs = all_estimated_inputs(tmp_path, configured="estimates-2026-02-30.md")
    assert inputs.estimates == EstimatesSource("estimates-2026-02-30.md", None, "2026-02-30")
    page = visible_text(page_with(inputs))
    assert "Estimates read from estimates-2026-02-30.md (its name's date 2026-02-30 is not a valid date)." in page
    assert "(no date)" not in page
    assert model_with(inputs)["estimates"] == {"name": "estimates-2026-02-30.md", "date": None}
    # The header and the ignored reason name an invalid date in the same words.
    from gantry import estimates_file
    assert estimates_file.MESSAGES["bad_date"] in worksite.ESTIMATES_BAD_DATE


def test_no_table_file_has_no_estimates_line(tmp_path):
    # A file with no `#` table is not read, so the header names no file (#108).
    (tmp_path / "notes.md").write_bytes(b"Notes only.\n")
    inputs = all_estimated_inputs(tmp_path, estimates=tmp_path / "notes.md")
    m = model_with(inputs)
    assert inputs.estimates is None
    assert m["notes"]["estimates"] is None
    assert m["estimates"] is None
    assert "Estimates read from" not in visible_text(page_with(inputs))
    assert [line for line in m["panel"] if "estimates-2026-01-01.md" in line] == [
        "estimates file 'estimates-2026-01-01.md' has no line that starts a table whose first header cell is '#', "
        "so no rows were read",
    ]
    assert "no estimates file" not in m["panel"]


@pytest.mark.verifies("gantry:FR-5")
def test_non_time_line(tmp_path):
    assert "Not in any hour figure: 50.5 pr (2 leaves)" in visible_text(page_with(est_inputs(tmp_path)))
    assert "Not in any hour figure" not in visible_text(page_with(sample_inputs(UNESTIMATED), UNESTIMATED))


def test_panel_groups_unestimated_by_class(tmp_path):
    # Grouped in the order each class first appears; a row's hours never estimate a leaf (#13).
    panel = model_with(est_inputs(tmp_path))["panel"]
    assert [line for line in panel if " unestimated: " in line] == [
        "3 leaves with a non-time est: are unestimated: Issue-4, Issue-9, Issue-10",
        "7 leaves with no est: are unestimated: Issue-20, Issue-21, Issue-22, Issue-23, Issue-24, Issue-25, Issue-12",
        "1 leaf with an unparseable est: is unestimated: Issue-7",
        "1 leaf with a zero-hour est: is unestimated: Issue-8",
        "1 leaf with a placeholder est: is unestimated: Issue-11",
    ]
    assert not [line for line in panel if "scheduled at the default unit" in line]


@pytest.mark.verifies("gantry:FR-5")
def test_provenance_in_leaf_records(tmp_path):
    from gantry.inputs import PROVENANCE_LABELS

    inputs = inputs_for(tmp_path / "ej", hp.fixture_site("est_json"))
    leaves = model_with(inputs)["leaves"]
    assert {leaf["source"] for leaf in leaves} == {"est", "default"}
    for leaf in leaves:
        assert (leaf["provenance"] is not None) is (leaf["source"] == "est"), leaf["key"]
        assert leaf["provenance"] is None or leaf["provenance"] in PROVENANCE_LABELS.values()
    assert {leaf["key"]: leaf["non_time"] for leaf in leaves}["Issue-9"] == "5 pt"


def test_unestimated_panel_wording(tmp_path):
    inputs = est_inputs(tmp_path)
    panel = model_with(inputs)["panel"]
    assert "1 leaf with a zero-hour est: is unestimated: Issue-8" in panel
    assert not [line for line in panel if "estimates-file hours" in line]
    assert not [e for e in inputs.data.report if "estimates-file hours" in e.message]
    assert worksite.UNESTIMATED_LINE == "{n} leaves with {what} are unestimated: {keys}"
    assert worksite.UNESTIMATED_LINE_ONE == "1 leaf with {what} is unestimated: {keys}"
    assert INPUT_MESSAGES["unestimated"] == ("WBS.md line {line}: {key!r} has {what}; it is scheduled at the "
                                             "default unit")
    assert "a zero-hour est:" in visible_text(page_with(inputs))  # the 0h leaf renders without the 0-hour refusal


@pytest.mark.parametrize("n", [20, 21, 160])
def test_unestimated_line_capped(tmp_path, n):
    # At most 20 keys, in report order, then "and N more"; {n} stays the total (#108).
    # The literal tails pin the cap at 20; the full line is built from the module.
    cap = worksite.UNESTIMATED_CAP
    data = hp.site(*[hp.node(f"L{i}", issue=f"Issue-{i}") for i in range(1, n + 1)])
    inputs = inputs_for(tmp_path / "many", data)
    (line,) = [line for line in model_with(inputs)["panel"] if " unestimated: " in line]
    tails = {20: "Issue-19, Issue-20", 21: "Issue-19, Issue-20 and 1 more", 160: "Issue-20 and 140 more"}
    assert line.endswith(tails[n])
    keys = ", ".join(f"Issue-{i}" for i in range(1, min(n, cap) + 1))
    if n > cap:
        keys = worksite.UNESTIMATED_MORE.format(keys=keys, more=n - cap)
    assert line == worksite.UNESTIMATED_LINE.format(n=n, what="no est:", keys=keys)


def test_inherit_tier_is_text_with_fallback(tmp_path):
    t = tree(page_with(est_inputs(tmp_path)))
    (node,) = [i for i in find(t, "g", ["node"]) if t.elements[i]["attrs"]["data-item"] == "Issue-21"]
    assert bands(t, node) == [{"band", "m-other"}, {"band", "m-sonnet"}]
    assert "think inherit" in [text_of(t, i) for i in find(t, "text", ["band-t"], within=node)]


def panel_items(page):
    """The text of each <li> of the page's report panel."""
    t = tree(page)
    (panel,) = [i for i, el in enumerate(t.elements) if el["attrs"].get("id") == "panel"]
    return [text_of(t, i) for i in find(t, "li", within=panel)]


def test_no_tiers_line_and_panel():
    inputs = sample_inputs(UNESTIMATED)
    m = model_with(inputs, UNESTIMATED)
    assert m["notes"]["no_tiers"] == NO_TIERS
    assert NO_TIERS in m["panel"]
    page = page_with(inputs, UNESTIMATED)
    # The exact line, not a text that holds it: the older-schema message holds it too (#14).
    assert panel_items(page).count(NO_TIERS) == 1 and NO_TIERS_SCHEMA not in page
    assert visible_text(page).count(NO_TIERS) == 2


def test_page_model_refuses_untyped_containers():
    for change in ({"estimate": SimpleNamespace(lo_h=2, hi_h=5)}, {"estimate": {"lo_h": 2, "hi_h": 5}},
                   {"models": SimpleNamespace(thinking="opus", checking="opus")}, {"models": ["opus", "opus"]}):
        with pytest.raises(TypeError):
            model(data=with_leaf(fixture("page"), "Issue-2", **change))


def test_interim_note_gone():
    assert not hasattr(worksite, "INTERIM_NOTE")
    for page in (sample_page(UNESTIMATED), page_with(sample_inputs(UNESTIMATED), UNESTIMATED)):
        assert "no estimates are read yet" not in page


# --- P0 on the page (#10) -------------------------------------------------------------


@pytest.mark.verifies("gantry:FR-2")
def test_p0_keeps_full_box():
    # Issue-13 is the page fixture's only circle at unit 24 (test_rolling_wave_set).
    m = model(data=with_leaf(fixture("page"), "Issue-13", priority="P0"))
    assert by_key(m)["Issue-13"]["wave_full"] is True
    assert by_key(model())["Issue-13"]["wave_full"] is False


def test_wave_caption_names_p0():
    assert "every leaf whose own priority is P0 or P1" in visible_text(page_for())


@pytest.mark.parametrize("new, old", [("every critical leaf (slack 0)", "for the critical path"),
                                      ("the ones with slack 0", "the chain with no slack")])
def test_prose_says_slack_0(new, old):
    text = visible_text(page_for())
    assert new in text
    assert old not in text


def test_p0_site_model_has_no_p0_note(tmp_path):
    m = model_with(est_inputs(tmp_path))
    assert p0_of(m) == ["Issue-20", "Issue-21"]
    assert "p0" not in m["notes"]


def test_p0_site_has_no_order_note(tmp_path):
    inputs = est_inputs(tmp_path)
    assert p0_of(model_with(inputs)) == ["Issue-20", "Issue-21"]
    assert "wbs order" not in visible_text(page_with(inputs))


# --- the re-ported prototype figures (#10) ----------------------------------------------


def limits(t):
    """(chain group, total group, figcaption) of the Two-limits figure."""
    (fig,) = find(t, "figure", ["limits"])
    groups = [i for i in find(t, "g", within=fig) if "data-unestimated" in t.elements[i]["attrs"]]
    (caption,) = find(t, "figcaption", within=fig)
    return groups[0], groups[1], caption


def test_two_limits_figure():
    data = fixture("page")
    path = model(data=data, unit=6)["network"]["path"]
    data = with_leaf(data, path[0], estimate=Estimate(2, 10, "est", "time", None, "set by the operator"))
    m = model(data=data, unit=6)
    t = tree(page_for(data=data))
    chain, total, caption = limits(t)
    ch_lo, ch_hi = 2 + 6 * (len(path) - 1), 10 + 6 * (len(path) - 1)
    tot = m["totals"]
    assert (tot["hours_lo"], tot["hours_hi"]) == (2 + 6 * (len(m["leaves"]) - 1), 10 + 6 * (len(m["leaves"]) - 1))
    assert f"{ch_lo:g}–{ch_hi:g} h" in text_of(t, chain)
    assert f"{tot['hours_lo']:g}–{tot['hours_hi']:g} h" in text_of(t, total)
    labels = [text_of(t, i) for i in find(t, "text", ["lim-label"])]
    assert labels == [f"Critical chain ({len(path)} leaves)", f"All {len(m['leaves'])} scheduled leaves"]
    scale = 560 / tot["hours_hi"]
    widths = [float(t.elements[i]["attrs"]["width"]) for i in find(t, "rect", ["bar-crit"])]
    assert widths == pytest.approx([ch_lo * scale, (ch_hi - ch_lo) * scale], abs=0.06)
    widths = [float(t.elements[i]["attrs"]["width"]) for i in find(t, "rect", ["bar-open"])]
    assert widths == pytest.approx([tot["hours_lo"] * scale, (tot["hours_hi"] - tot["hours_lo"]) * scale], abs=0.06)
    assert int(t.elements[caption]["attrs"]["data-unestimated"]) == m["unestimated"]["site"]


def test_two_limits_labels():
    inputs = sample_inputs(UNESTIMATED)
    m = model_with(inputs, UNESTIMATED)
    t = tree(page_with(inputs, UNESTIMATED))
    assert_labels_follow_n(t)
    chain, total, caption = limits(t)
    found = labelled(t)
    assert (found[chain], found[total], found[caption]) == (
        m["unestimated"]["path"], m["unestimated"]["site"], m["unestimated"]["site"])
    assert m["unestimated"]["site"] > 0
    assert " The total " + INCLUDES.format(n=m["unestimated"]["site"]) + "." in text_of(t, caption)


def test_two_limits_values_stay_in_the_figure(tmp_path):
    # Every leaf on the chain: the chain bar reaches the axis end, where a value after it would be clipped.
    inputs = inputs_for(tmp_path / "chain", hp.site(hp.node("A", issue="Issue-1", est="10h", depends_on=["Issue-2"]),
                                                    hp.node("B", issue="Issue-2", est="200.5h")))
    t = tree(page_with(inputs))
    values = find(t, "text", ["lim-val"])
    assert [text_of(t, i) for i in values] == ["210.5–210.5 h", "210.5–210.5 h"]
    for i in values:
        attrs = t.elements[i]["attrs"]
        # 13px monospace: about 7.8 units a character; an end-anchored value ends at its x.
        right = float(attrs["x"]) + (0 if attrs.get("text-anchor") == "end" else 7.8 * len(text_of(t, i)))
        assert right <= 760


def test_two_limits_hours_are_the_shared_format():
    """At most two decimals in both values and in the figure's label, as on the boxes (#33)."""
    path = model(data=fixture("page"), unit=6)["network"]["path"]
    data = with_leaf(fixture("page"), path[0], estimate=Estimate(11 / 6, 13 / 6, "est", "time", None, "s"))
    m = model(data=data, unit=6)
    t = tree(page_for(data=data))
    chain, total, _ = limits(t)
    chain_ends = [f"{6 * (len(path) - 1) + end:.2f}" for end in (11 / 6, 13 / 6)]
    open_ends = [f"{6 * (len(m['leaves']) - 1) + end:.2f}" for end in (11 / 6, 13 / 6)]
    assert "–".join(chain_ends) + " h" in text_of(t, chain)
    assert "–".join(open_ends) + " h" in text_of(t, total)
    (fig,) = find(t, "figure", ["limits"])
    (svg,) = find(t, "svg", within=fig)
    assert t.elements[svg]["attrs"]["aria-label"] == (
        f"The critical chain is {' to '.join(chain_ends)} agent-hours; "
        f"all open work is {' to '.join(open_ends)} agent-hours.")


def test_two_limits_empty_site_draws_no_width():
    t = tree(page_for("empty"))
    widths = {t.elements[i]["attrs"]["width"] for i in find(t, "rect", ["bar-crit"]) + find(t, "rect", ["bar-open"])}
    assert widths == {"0"}


def test_summary_static_labels():
    inputs = sample_inputs(UNESTIMATED)
    m = model_with(inputs, UNESTIMATED)
    t = tree(page_with(inputs, UNESTIMATED))
    i = by_id(t, "g-sum")
    attrs = t.elements[i]["attrs"]
    assert (int(attrs["data-unestimated"]), int(attrs["data-unestimated-chain"])) == (
        m["unestimated"]["site"], m["unestimated"]["path"])
    n, chain = m["unestimated"]["site"], m["unestimated"]["path"]
    unest = worksite.SUMMARY_UNEST_ONE if n == 1 else worksite.SUMMARY_UNEST
    assert text_of(t, i).endswith(" The plan " + unest.format(n=n, m=chain) + ".")


def test_summary_rounds_half_up():
    # One 15 h leaf ends on day 2.5: Python's round() would say 2, the script says 3 (U6).
    data = hp.site(hp.node("Long", issue="Issue-1"))
    data = with_leaf(data, "Issue-1", estimate=Estimate(15, 15, "est", "time", None))
    t = tree(page_for(data=data))
    assert text_of(t, by_id(t, "g-sum")).startswith("With 4 lanes, all open work ends around working day 3. ")


NO_LINKS = (hp.node("A", issue="Issue-1"), hp.node("B", issue="Issue-2", est="9h"))


def test_no_chain_summary_and_limits():
    # No leaf waits on another: no chain figures are stated (final review).
    data = hp.site(*NO_LINKS)
    data = with_leaf(data, "Issue-2", estimate=Estimate(9, 9, "est", "time", None))
    t = tree(page_for(data=data))
    summary = text_of(t, by_id(t, "g-sum"))
    assert summary == (worksite.SUMMARY_NO_CHAIN.format(lanes="4 lanes", end=2, even=1, busy=42)
                       + " The plan " + INCLUDES_ONE + ".")
    assert "critical chain around" not in summary
    chain, total, caption = limits(t)
    assert text_of(t, chain) == worksite.NO_CHAIN
    assert find(t, "rect", ["bar-crit"]) == []
    assert text_of(t, caption).startswith(worksite.LIMITS_CAPTION_NO_CHAIN.format(hpd=6, c=3, d=3))
    assert "The chain decides order" not in text_of(t, caption)


def summary_cases(tmp_path):
    data = hp.site(hp.node("Long", issue="Issue-1"))
    half = with_leaf(data, "Issue-1", estimate=Estimate(15, 15, "est", "time", None))
    return {"half": page_for(data=half), "page": page_for(), "est": page_with(est_inputs(tmp_path)),
            "quarry": page_with(sample_inputs(UNESTIMATED), UNESTIMATED),
            "nochain": page_for(data=hp.site(*NO_LINKS)), "two": page_for(data=hp.site(*TWO), unit=4)}


def test_summary_static_matches_script(node, tmp_path):
    for name, html in summary_cases(tmp_path).items():
        t = tree(html)
        static = text_of(t, by_id(t, "g-sum"))
        assert static, name
        with open_page(write(tmp_path, html, f"{name}.html")) as page:
            (summary,) = page.query("#g-sum")
            assert summary.text == static, name


def test_summary_and_marks_after_redraw(node, tmp_path):
    inputs = est_inputs(tmp_path)
    m = model_with(inputs)
    site, chain = str(m["unestimated"]["site"]), str(m["unestimated"]["path"])
    with open_page(write(tmp_path, page_with(inputs))) as page:
        for control, value in (("lanes", "2"), ("group", "lane"), ("group", "epic")):
            page.drive(control, value)
            (summary,) = page.query("#g-sum")
            assert (summary.attrs["data-unestimated"], summary.attrs["data-unestimated-chain"]) == (site, chain)
            assert summary.text.startswith("With 2 lanes, ")
            for cls in ("mk-crit", "mk-end"):
                (mark,) = page.query("line." + cls)
                assert mark.attrs["data-unestimated"] == site
                assert INCLUDES.format(n=int(site)) in mark.text
            (svg,) = page.query("svg.gantt")
            assert "The critical chain finishes around working day " in svg.attrs["aria-label"]


def test_all_estimated_marks_and_epic_rows_after_redraw(node, tmp_path):
    with open_page(write(tmp_path, page_with(all_estimated_inputs(tmp_path)))) as page:
        for control, value in (("lanes", "2"), ("group", "lane"), ("group", "epic")):
            page.drive(control, value)
            for cls in ("mk-crit", "mk-end"):
                (mark,) = page.query("line." + cls)
                assert mark.attrs["data-unestimated"] == "0"
                assert "unestimated lea" not in mark.text
        rows = page.query(".g-toggle")
        assert len(rows) == 2
        assert all(row.attrs["data-unestimated"] == "0" and "unestimated lea" not in row.text for row in rows)


def test_priority_markers_in_both_groupings(node, tmp_path):
    with open_page(write(tmp_path, page_with(est_inputs(tmp_path)))) as page:
        for group in ("lane", "epic"):
            page.drive("group", group)
            if group == "epic":
                page.drive("expand", "all")
            assert keys_of(page.query("#gantt circle.pr-p0")) == {"Issue-20"}
            assert keys_of(page.query("#gantt circle.pr-hi")) == {"Issue-22", "Issue-23"}
            assert all("pmark" in c.classes for c in page.query("#gantt circle.pr-p0") + page.query("#gantt circle.pr-hi"))


def test_schedule_legend_names_p0_beside_p1_p2():
    t = tree(page_for(data=hp.site(*FOUR)))
    (legend,) = [i for i in find(t, "div", ["legend"]) if "P1 or P2" in text_of(t, i)]
    spans = [text_of(t, i).strip() for i in find(t, "span", within=legend)]
    assert spans[-2:] == ["P1 or P2", "P0"]
    assert spans[:2] == ["bar shade: thinking model", "critical, slack 0"]
    assert "critical chain" not in spans


# --- the sample sites, built as the CLI builds them (#10) ---------------------------------


def inputs_page(site):
    """(inputs, page) of a sample site: the sample config, load_sites, then apply_inputs."""
    config = load_installation(SAMPLES / "gantry.sample.toml")
    roots = config_roots(config)
    sites, projects = matched_sites(config, roots)
    entry = next(s for s in sites if s.name == site)
    data, problem = site_data(roots, entry, projects.get(site))
    assert problem is None, problem
    inputs = apply_inputs(roots, entry, data, config)
    return inputs, render_page(site, inputs.data, default_unit_hours=config.default_unit_hours, inputs=inputs)


@pytest.mark.verifies("gantry:FR-5", "gantry:FR-7", "gantry:SR-6")
def test_non_time_sample_site(real_sample_document):
    inputs, page = inputs_page(OWN_UNIT)
    assert "Not in any hour figure: 13 pt (2 leaves)" in visible_text(page)
    # Issue-5's 2w is 80 agent hours at devagent's factors (#13); the other four count at 6.
    assert (inputs.totals.hours, inputs.totals.unestimated_count) == (110, 5)
    assert inputs.totals.non_time == {"pt": {"quantity": 13, "leaves": 2}}
    m = model_with(inputs, OWN_UNIT)
    pt = [leaf for leaf in m["leaves"] if leaf["non_time"] is not None]
    assert len(pt) == 2 and all(leaf["hours"] == 6 and leaf["unestimated"] for leaf in pt)
    t = tree(page)
    unest = {t.elements[i]["attrs"]["data-item"] for i in find(t, "g", ["node", "unest"])}
    assert {leaf["key"] for leaf in pt if leaf["linked"]} <= unest
    assert "6 open leaves have no priority and count as P3" in m["panel"]


@pytest.mark.verifies("gantry:FR-3")
def test_model_tier_sample_site(real_sample_document):
    inputs, page = inputs_page(BUSY)
    found = find_estimates_file(SAMPLE_ROOTS, SiteEntry(BUSY, SAMPLES / BUSY, None), SimpleNamespace(sites={}))
    rows = read_estimates_file(SAMPLE_ROOTS, found.path, BUSY, found.name).rows
    m = model_with(inputs, BUSY)
    assert m["leaves"]
    # A leaf with no issue: has no estimates-file row (the demo week plan's leaf, #61).
    no_issue = {leaf.key for leaf in inputs.data.leaves if leaf.issue is None}
    assert no_issue == {"1.5"}
    # harbor's WBS.md keys (#14) win for their leaves; every other leaf shows its row's tiers.
    keyed = {"Issue-6": ["opus", "fable"], "Issue-14": ["sonnet", "sonnet"], "Issue-7": ["opus", None]}
    assert keyed.keys() <= {leaf["key"] for leaf in m["leaves"]}
    for leaf in m["leaves"]:
        if leaf["key"] in no_issue:
            assert leaf["models"] is None
            continue
        if leaf["key"] in keyed:
            assert leaf["models"] == keyed[leaf["key"]], leaf["key"]
            continue
        assert leaf["models"] == [rows[leaf["key"]].thinking, rows[leaf["key"]].checking], leaf["key"]
    t = tree(page)
    for i in find(t, "g", ["node"]):
        leaf = by_key(m)[t.elements[i]["attrs"]["data-item"]]
        assert bands(t, i) == [{"band", c} for c in leaf["mc"]]
    labels = find(t, "g", ["lane-label"])
    assert labels and all(find(t, "g", ["mt-row"], within=i) for i in labels)
    assert NO_TIERS not in visible_text(page)
    assert not [e for e in inputs.data.report if e.kind == "no_model_tiers"]


def test_p0_sample_site(node, tmp_path, real_sample_document):
    inputs, page = inputs_page(UNESTIMATED)
    m = model_with(inputs, UNESTIMATED)
    assert by_key(m)["Issue-8"]["wave_full"] is True
    with open_page(write(tmp_path, page)) as live:
        assert keys_of(live.query("#gantt circle.pr-p0")) == {"Issue-8"}


def test_every_sample_page_labelled(real_sample_document):
    for site in sorted(READABLE):
        inputs, page = inputs_page(site)
        assert_page_safe(page, [])
        t = tree(page)
        found = assert_labels_follow_n(t)
        m = model_with(inputs, site)
        assert found[by_id(t, "g-dates")] == found[by_id(t, "g-sum")] == m["unestimated"]["site"], site
        assert int(t.elements[by_id(t, "g-sum")]["attrs"]["data-unestimated-chain"]) == m["unestimated"]["path"]
        assert found[by_id(t, "hours-note")] == m["unestimated"]["heaviest"], site
        assert [found[i] for i in find(t, "g", ["lane-label"])] == [lane["unestimated"] for lane in m["lanes"]]
        chain, total, caption = limits(t)
        assert (found[chain], found[total], found[caption]) == (
            m["unestimated"]["path"], m["unestimated"]["site"], m["unestimated"]["site"]), site


# --- the page under the harness ----------------------------------------------------


def write(tmp_path, page, name="page.html"):
    path = tmp_path / name
    path.write_bytes(page.encode("utf-8"))
    return path


def keys_of(elements):
    return {e.attrs["data-item"] for e in elements}


@pytest.mark.verifies("gantry:FR-2")
def test_wave_toggle(node, tmp_path):
    with open_page(write(tmp_path, page_for(unit=24))) as page:
        (net,) = page.query("svg.net")
        assert "mode-wave" in net.classes
        assert keys_of(page.query(".node.compact")) == {"Issue-13"}
        pressed = {b.attrs["data-value"]: b.attrs["aria-pressed"] for b in page.query('button[data-control="zoom"]')}
        assert pressed == {"wave": "true", "all": "false"}
        page.drive("zoom", "all")
        (net,) = page.query("svg.net")
        assert "mode-wave" not in net.classes
        pressed = {b.attrs["data-value"]: b.attrs["aria-pressed"] for b in page.query('button[data-control="zoom"]')}
        assert pressed == {"wave": "false", "all": "true"}


def test_limit_line_on_page(node, tmp_path):
    with open_page(write(tmp_path, page_for(unit=24))) as page:
        assert [e.text for e in page.query("#g-limit")] == ["With 4 lanes, the dependency chain sets the finish."]
        page.drive("lanes", "1")
        assert [e.text for e in page.query("#g-limit")] == ["With 1 lane, capacity sets the finish."]


def test_no_epic_row_in_schedule(node, tmp_path):
    with open_page(write(tmp_path, page_for())) as page:
        (bar,) = page.query('rect.seg[data-item="Issue-20"]')
        assert bar.attrs["data-lane"] == "2"
        rows = [e for e in page.query(".g-toggle") if e.attrs["data-lane"] == "2"]
        assert len(rows) == 1 and "no epic" in rows[0].text


def test_foreign_entry_in_detail(node, tmp_path):
    with open_page(write(tmp_path, page_for())) as page:
        page.drive("schedule-detail", "Issue-15")
        (detail,) = page.query("#pane")
        assert "beta:Issue-3 (on another site)" in detail.text
        assert "gamma:Issue-1 (on another site)" in detail.text


def test_states_markers_on_page(node, tmp_path):
    marks = {"Issue-2": "st-stuck", "Issue-4": "st-blocked", "Issue-6": "st-parked"}
    with open_page(write(tmp_path, page_for("states"))) as page:
        for selector in ("rect.seg", "g.node"):
            found = {e.attrs["data-item"]: e.classes for e in page.query(selector)}
            for key, mark in marks.items():
                assert mark in found[key], (selector, key)


def test_cycle_page_renders(node, tmp_path):
    with open_page(write(tmp_path, page_for("cycle"))) as page:
        drawn = keys_of(page.query("rect.seg")) | keys_of(page.query("g.node"))
        assert drawn.isdisjoint({"Issue-1", "Issue-2", "Issue-3"})
        assert "Issue-4" in keys_of(page.query("rect.seg"))
        panel = [e.text for e in page.query("#panel li")]
        assert [line for line in panel if "waits on a cycle" in line] == [
            "WBS.md line 2: 'Issue-1' waits on a cycle",
            "WBS.md line 3: 'Issue-2' waits on a cycle",
            "WBS.md line 4: 'Issue-3' waits on a cycle",
        ]


def test_hostile_page_under_harness(node, tmp_path):
    path = write(tmp_path, render_page("alpha", hostile_site(), default_unit_hours=6))
    keys = [HOSTILE[7], HOSTILE[1], HOSTILE[2], "Issue-4"]
    # The pinned leaf (#80): either item control pins it, and a lane change keeps it.
    shown = None
    drives = 0

    def check(page):
        assert page.planted_nodes(ALWAYS + DETAIL.get(shown, [])) == Planted([], [], [])

    def drive(page, control, value):
        nonlocal drives, shown
        page.drive(control, value)
        drives += 1
        if control in ("network-detail", "schedule-detail"):
            shown = value
        check(page)

    with open_page(path) as page:
        check(page)
        for key in keys:
            drive(page, "network-detail", key)
        for key in keys:
            drive(page, "schedule-detail", key)
        for group in ("epic", "lane"):
            drive(page, "group", group)
            if group == "epic":
                drive(page, "expand", "all")
            for lanes in range(1, 9):
                drive(page, "lanes", str(lanes))
                for key in keys:
                    drive(page, "schedule-detail", key)
        assert drives >= 40
        (bar,) = [e for e in page.query("rect.seg") if e.attrs["data-item"] == HOSTILE[1]]
        assert "m-other" in bar.classes
        assert set(bar.classes) <= CLASS_TOKENS | STRUCTURAL
    assert run_function(path, "gantryPage.esc", ["&<>\"'"]) == "&amp;&lt;&gt;&quot;&#39;"


def test_caption_and_epic_rows_after_redraw(node, tmp_path):
    # One epic fully estimated by its leaves' time values, one not.
    data = hp.site(hp.node("Timed", hp.node("A", issue="Issue-2", est="3h"), hp.node("B", issue="Issue-3", est="2h"),
                           issue="Issue-1"),
                   hp.node("Open", hp.node("C", issue="Issue-5"), hp.node("D", issue="Issue-6"), issue="Issue-4"))
    inputs = inputs_for(tmp_path / "two", data)
    m = model_with(inputs)
    site = m["unestimated"]["site"]
    with open_page(write(tmp_path, page_with(inputs))) as page:
        page.drive("lanes", "2")
        page.drive("group", "lane")
        page.drive("group", "epic")
        (dates,) = page.query("#g-dates")
        assert dates.attrs["data-unestimated"] == str(site)
        assert dates.text == DATES.format(n=site)
        rows = page.query(".g-toggle")
        assert len(rows) == len(m["lanes"]) == 2
        seen = set()
        for row in rows:
            n = m["lanes"][int(row.attrs["data-lane"])]["unestimated"]
            assert row.attrs["data-unestimated"] == str(n)
            assert (INCLUDES.format(n=n) in row.text) is (n > 0)
            seen.add(n > 0)
        assert seen == {True, False}


def test_caption_redraw_keeps_one_form(node, tmp_path):
    inputs = inputs_for(tmp_path / "one", hp.site(hp.node("J", issue="Issue-12"), hp.node("A", issue="Issue-2", est="3h")))
    with open_page(write(tmp_path, page_with(inputs))) as page:
        page.drive("lanes", "3")
        (dates,) = page.query("#g-dates")
        assert (dates.attrs["data-unestimated"], dates.text) == ("1", DATES_ONE)


def test_unest_bars_marked(node, tmp_path):
    inputs = est_inputs(tmp_path)
    leaves = by_key(model_with(inputs))
    with open_page(write(tmp_path, page_with(inputs))) as page:
        for group in ("epic", "lane"):
            page.drive("group", group)
            bars = page.query("rect.seg")
            assert bars
            for bar in bars:
                assert ("unest" in bar.classes) is leaves[bar.attrs["data-item"]]["unestimated"], bar.attrs


def test_detail_shows_source_and_effort(node, tmp_path):
    inputs = sample_inputs(BUSY)
    leaves = by_key(model_with(inputs, BUSY))
    # A row gives effort whatever gives the hours (#13: never the row's hours).
    key = next(k for k, leaf in leaves.items() if leaf["effort"] is not None and leaf["linked"])
    effort = leaves[key]["effort"]
    assert leaves[key]["source"] in ("est", "default")
    with open_page(write(tmp_path, page_with(inputs, BUSY))) as page:
        for control in ("network-detail", "schedule-detail"):
            page.drive(control, key)
            (pane,) = page.query("#pane")
            assert f"effort {effort}" in pane.text and "estimates file" not in pane.text, control


def test_detail_shows_est_default_and_non_time(node, tmp_path):
    inputs = est_inputs(tmp_path)
    with open_page(write(tmp_path, page_with(inputs))) as page:
        page.drive("schedule-detail", "Issue-2")
        text = page.query("#pane")[0].text
        # Its hours come from est:, its effort bucket still from its row (final review).
        assert "(from its est: value)" in text and "effort M" in text
        page.drive("schedule-detail", "Issue-10")
        text = page.query("#pane")[0].text
        assert "(unestimated: the default unit)" in text and "Not in the hours: 48 pr" in text


HOSTILE_UNITS = [HOSTILE[i] for i in (0, 3, 7)]
SRC_INVALID = 'est_src "{raw}" is not confirmed or derived; est.src reads as null'  # devagent's est_src_invalid


def hostile_est_inputs(tmp_path):
    """#13's hostile est values: A leaves of non-time unit HOSTILE[0], [3] and [7], B of class HOSTILE[5],
    C a time value whose JSON src is HOSTILE[1] and whose meta est_src is HOSTILE[10]."""
    a = [hp.node(f"A{i}", issue=f"Issue-{i}", est_json=hp.est("non-time", quantity=3, unit=unit, raw="3u"))
         for i, unit in enumerate(HOSTILE_UNITS, start=1)]
    b = hp.node("B", issue="Issue-5", est_json=hp.est(HOSTILE[5], raw="7q"))
    c = hp.node("C", issue="Issue-6", est_src=HOSTILE[10], est_json=hp.est("time", lo=2, hi=2, src=HOSTILE[1], raw="2h"))
    doc = hp.document(hp.project("alpha", *a, b, c),
                      report=[("alpha", 5, "est_src_invalid", SRC_INVALID.format(raw=HOSTILE[10]))])
    return inputs_for(tmp_path / "hostile-est", hp.site_of(doc))


def test_hostile_unit_and_class_page_is_safe(tmp_path):
    inputs = hostile_est_inputs(tmp_path)
    page = page_with(inputs)
    data = assert_page_safe(page, HOSTILE_UNITS + [HOSTILE[10]])
    import json
    dumped = json.dumps(data)
    for gone in (HOSTILE[5], HOSTILE[1]):
        assert gone not in visible_text(page) and json.dumps(gone)[1:-1] not in dumped, gone
    leaves = {leaf["key"]: leaf for leaf in data["leaves"]}
    assert leaves["Issue-6"]["provenance"] == "set by the operator"
    assert not [leaf for leaf in data["leaves"] if leaf["provenance"] in HOSTILE]
    assert [leaves[f"Issue-{i}"]["non_time"] for i in (1, 2, 3)] == [f"3 {unit}" for unit in HOSTILE_UNITS]


def test_hostile_unit_and_class_under_harness(node, tmp_path):
    path = write(tmp_path, page_with(hostile_est_inputs(tmp_path)))
    planted = HOSTILE_UNITS + [HOSTILE[5], HOSTILE[1], HOSTILE[10]]
    # `unrendered` lists the values that never show as text: the dropped class and src always do (#13).
    with open_page(path) as page:
        found = page.planted_nodes(planted)
        assert (found.created, found.violations) == ([], [])
        assert {HOSTILE[5], HOSTILE[1]} <= set(found.unrendered)
        for i, unit in enumerate(HOSTILE_UNITS, start=1):
            page.drive("schedule-detail", f"Issue-{i}")
            found = page.planted_nodes(planted)
            assert (found.created, found.violations) == ([], []), unit
            assert unit not in found.unrendered and {HOSTILE[5], HOSTILE[1]} <= set(found.unrendered), unit
            (pane,) = page.query("#pane")
            assert f"Not in the hours: 3 {unit}" in pane.text, unit
        for i in (1, 2, 3, 5, 6):
            for el in page.query(f'[data-item="Issue-{i}"]'):
                assert set(el.classes) <= CLASS_TOKENS | STRUCTURAL, el


def test_hostile_inputs_under_harness(node, tmp_path):
    path = write(tmp_path, page_with(hostile_inputs(tmp_path)))
    keys = [HOSTILE[7], HOSTILE[1], HOSTILE[2], "Issue-4"]
    with open_page(path) as page:
        assert page.planted_nodes(ALWAYS) == Planted([], [], [])
        for key in keys:
            page.drive("network-detail", key)
            assert page.planted_nodes(ALWAYS + INPUT_DETAIL.get(key, [])) == Planted([], [], []), ("net", key)
        for group in ("epic", "lane"):
            page.drive("group", group)
            for key in keys:
                page.drive("schedule-detail", key)
                assert page.planted_nodes(ALWAYS + INPUT_DETAIL.get(key, [])) == Planted([], [], []), ("sched", key)
        page.drive("schedule-detail", "Issue-4")
        (detail,) = page.query("#pane")
        assert f"effort {HOSTILE[8]}" in detail.text and "estimates file" not in detail.text


def test_js_class_tokens_match_render(node, tmp_path):
    path = write(tmp_path, page_for())
    assert run_function(path, "gantryPage.classTokens") == sorted(CLASS_TOKENS)


# --- the docs ----------------------------------------------------------------------

PAGE_TEXTS = [getattr(worksite, name) for name in (
    "SCHEDULE_LABEL", "STUCK_LINE", "STUCK_LINE_ONE", "NO_TIERS", "NO_LEAVES", "NO_OPEN", "ALL_HELD",
    "NOTHING_MISSING", "NO_ISSUE_LINE", "NO_ISSUE_LINE_ONE", "WAITS_LINE", "FOREIGN", "CHAIN_LINE",
    "CAPACITY_LINE", "INCLUDES", "INCLUDES_ONE", "DATES", "DATES_ONE", "ESTIMATES_LINE", "ESTIMATES_UNDATED",
    "NON_TIME_LINE", "UNESTIMATED_LINE", "UNESTIMATED_LINE_ONE", "SUMMARY", "SUMMARY_UNEST",
    "SUMMARY_UNEST_ONE", "LIMITS_CAPTION", "SUMMARY_NO_CHAIN", "LIMITS_CAPTION_NO_CHAIN", "NO_CHAIN",
    "FINISHED_HEADING", "NO_ISSUE_ID", "NO_FINISHED",
    # A full build's foreign entries (#68).
    "FLAG", "FOREIGN_OPEN", "FOREIGN_ABSENT", "FOREIGN_UNRESOLVED", "SLACK_NONE", "FBOX_LEGEND", "FBOX_TIP",
    "SUMMARY_NO_CHAIN_XSITE", "LIMITS_CAPTION_NO_CHAIN_XSITE", "NO_CHAIN_XSITE", "HOURS_NOTE_NONE",
    "HOURS_NOTE_NONE_XSITE",
    # An estimates file's edges (#108).
    "ESTIMATES_BAD_DATE", "UNESTIMATED_MORE",
    # The workflow phase row (#173).
    "RECORDS_LINE",
    # The docked leaf details pane (#80).
    "PANE_LABEL", "PANE_REST", "PINNED", "PIN_STATUS", "UNPIN", "UNPINNED",
    # Critical leaves off the named chain and the index's finish day (#107).
    "CHAIN_OTHERS", "CRIT_ON_PATH", "CRIT_OFF_PATH", "INDEX_DAY",
    # The circle cap (#116).
    "DOT_CAP_LEGEND")] + list(worksite.STATE_MARKS.values()) + list(worksite.FBOX_LINE.values()) + [
    *(getattr(leafbox, name) for name in ("PHASE_LEGEND", "PHASE_LIMIT", "PHASE_TEXT", "PHASE_TEXT_UNKNOWN")),
    *(getattr(phases, name) for name in ("WHY_NOT_READ", "WHY_SKIPPED", "WHY_NAME")),
    *phases.WHY_PROBLEM.values(), *phases.LOOK_WORDS.values(), *phases.PHASE_NAMES]


def test_inputs_messages_in_docs():
    # The texts #14 adds to the report (gantry/inputs.py), each as written, backticked.
    doc = (ROOT / "docs" / "worksite-page.md").read_bytes().decode("utf-8")
    texts = [INPUT_MESSAGES["models_from_estimates_file"], INPUT_MESSAGES["models_from_estimates_file_one"],
             NO_TIERS_SCHEMA]
    assert "{n}" in texts[0]
    assert [text for text in texts if f"`{text}`" not in doc] == []
    # The count line does not take the all-clear away, and the parent-row gap names its devagent issue.
    flat = " ".join(doc.split())
    for phrase in ("`models_from_estimates_file`", "`bad_model`", "mtibbits/devagent#1236", "`m-other`",
                   "haiku, sonnet, opus and fable"):
        assert phrase in flat, phrase


def _doc_section(doc, start):
    """The text after the heading line `start` up to the next heading at its level or above."""
    body = doc[doc.index(start) + len(start):]
    stop = re.search(r"\n#{2,%d} " % len(start.strip().split(" ")[0]), body)
    return body[:stop.start()] if stop else body


def test_doc_defines_critical_and_day_numbers_once():
    doc = markdown_text(ROOT / "docs" / "worksite-page.md")
    flat = " ".join(doc.split())
    assert doc.count("\n### Critical leaves and the critical path\n") == 1
    assert doc.count("\n### Day numbers\n") == 1
    for h in ("The network", "Rolling wave", "Two limits, the summary and the marks"):
        assert "](#critical-leaves-and-the-critical-path)" in _doc_section(doc, f"\n### {h}\n"), h
    for start in ("\n### Two limits, the summary and the marks\n", "\n### The path to a requirement's work\n",
                  "\n## The index\n"):
        assert "](#day-numbers)" in _doc_section(doc, start), start
    assert "so the critical path the page names is one chain" not in flat
    assert "rounds the same end to the nearest day" not in flat


def test_doc_template_quotes_match():
    doc = markdown_text(ROOT / "docs" / "worksite-page.md")
    template = markdown_text(ROOT / "gantry" / "templates" / "worksite.html")
    section = _doc_section(doc, "\n### Critical leaves and the critical path\n")
    for quoted in ("critical link", "critical, slack 0"):
        assert f"`{quoted}" in section, quoted
        assert quoted in template, quoted
    assert "`Critical path ({n} slots):`" in section
    assert "Critical path ({{LENGTH}} slots):" in template


def test_doc_states_page_texts():
    doc = (ROOT / "docs" / "worksite-page.md").read_bytes().decode("utf-8")
    missing = [text for text in PAGE_TEXTS if f"`{text}`" not in doc]
    assert missing == []
    assert f"`{CSP_CONTENT}`" in doc
    assert "`--site`" in doc
    assert "](page-safety.md" in doc
    assert "file:" + "//" not in doc
    stale = {
        "docs/config.md": "It writes nothing yet",
        "README.md": "nothing built yet",
        "commands/build.md": "pages come in later releases",
        "docs/worksite-page.md": "The page itself comes in #9",
    }
    for rel, text in stale.items():
        assert text not in (ROOT / rel).read_bytes().decode("utf-8"), rel


def test_doc_states_estimates_messages():
    # The templates are read from the modules, never copied here (#108).
    from gantry import estimates_file, inputs
    templates = [estimates_file.MESSAGES["no_table"], estimates_file.MESSAGES["bad_date"],
                 inputs.MESSAGES["unmatched"] + inputs.MESSAGES["leading_zero"]]
    doc = " ".join((ROOT / "docs" / "worksite-page.md").read_bytes().decode("utf-8").split())
    assert [t for t in templates if f"`{t}`" not in doc] == []


def test_doc_states_unestimated_cap():
    doc = (ROOT / "docs" / "worksite-page.md").read_bytes().decode("utf-8")
    section = doc.split("### Missing or unreadable", 1)[1].split("\n### ", 1)[0]
    assert worksite.UNESTIMATED_CAP == 20
    assert f"at most {worksite.UNESTIMATED_CAP} keys" in " ".join(section.split())
    assert f"first {worksite.UNESTIMATED_CAP} of its class" in " ".join(doc.split())
    assert "listed in the panel" not in " ".join(doc.split())


# --- final-review fixes --------------------------------------------------------------

FORK = (hp.node("A", issue="Issue-1"), hp.node("B", issue="Issue-2", depends_on=["Issue-1"]),
        hp.node("C", issue="Issue-3", depends_on=["Issue-1"]))


@pytest.mark.verifies("gantry:FR-1")
def test_fork_critical_path_is_one_chain():
    m = model(data=hp.site(*FORK))
    assert m["network"]["critical"] == ["Issue-1", "Issue-2", "Issue-3"]
    assert m["network"]["path"] == ["Issue-1", "Issue-2"]
    assert m["network"]["heaviest"]["same"] is True
    assert m["network"]["heaviest"]["keys"] == m["network"]["path"]
    t = tree(page_for(data=hp.site(*FORK)))
    text = text_of(t, by_id(t, "detail"))
    assert "Issue-1 → Issue-2" in text and "Issue-2 → Issue-3" not in text
    assert "picks the same chain, 12 h end to end" in text
    line = chain_line(t)
    assert "Issue-3" in line
    assert line == "Critical path (2 slots): Issue-1 → Issue-2 " + worksite.CHAIN_OTHERS.format(keys="Issue-3")


FOUR = (hp.node("A", issue="Issue-1"), hp.node("C", issue="Issue-2"),
        hp.node("D", issue="Issue-3", depends_on=["Issue-2"]),
        hp.node("B", issue="Issue-4", depends_on=["Issue-1"]))


def chain_line(t):
    """The detail line that starts `Critical path (`, whitespace collapsed."""
    detail = by_id(t, "detail")
    lines = [" ".join(text_of(t, i).split()) for i in find(t, "div")
             if i != detail and t.elements[i]["parent"] == detail]
    (line,) = [s for s in lines if s.startswith("Critical path (")]
    return line


def test_schedule_detail_off_chain_critical_leaf(node, tmp_path):
    with open_page(write(tmp_path, page_for(data=hp.site(*FOUR)))) as page:
        page.drive("schedule-detail", "Issue-1")
        assert worksite.CRIT_ON_PATH in page.query("#pane")[0].text
        for key in ("Issue-2", "Issue-3"):
            page.drive("schedule-detail", key)
            off = page.query("#pane")[0].text
            assert "on the critical path" not in off, key
            assert worksite.CRIT_OFF_PATH in off, key


def test_hours_note_same_means_same_leaves():
    assert model(data=hp.site(*FOUR), unit=6)["network"]["heaviest"] == {"keys": ["Issue-2", "Issue-3"],
                                                                        "hours": 12.0, "same": False}
    page = page_for(data=hp.site(*FOUR))
    t = tree(page)
    note = " ".join(text_of(t, by_id(t, "hours-note")).split())
    assert note == ("Weighting each leaf by its hours picks a different chain: "
                    "Issue-2 → Issue-3, 12 h end to end; includes 2 unestimated leaves.")
    assert "picks the same chain" not in visible_text(page)


TWO = FORK[:2]
TWO_SUMMARY = ("With 4 lanes, all open work ends around working day 1 and the critical chain around day 1. "
               "The chain alone needs 1 days; the work spread evenly across the lanes needs 0. The lanes are busy "
               "25% of the time. The plan includes 2 unestimated leaves (2 on the critical chain).")


def test_schedule_prose_names_the_index_day():
    t = tree(page_for(data=hp.site(*TWO), unit=4))
    (section,) = [i for i in find(t, "section") if "Schedule across agent lanes" in text_of(t, i)]
    assert worksite.INDEX_DAY.format(lanes="4 lanes") in " ".join(text_of(t, section).split())


def test_two_leaf_summary_unchanged():
    m = model(data=hp.site(*TWO), unit=4)
    assert m["finish_day"] == 2
    assert m["summary"] == TWO_SUMMARY
    t = tree(render_model(m))
    assert " ".join(text_of(t, by_id(t, "g-sum")).split()) == TWO_SUMMARY


@pytest.mark.verifies("gantry:FR-1")
def test_critical_line_names_every_critical_leaf():
    m = model(data=hp.site(*FOUR), unit=6)
    assert m["network"]["critical"] == ["Issue-1", "Issue-2", "Issue-3", "Issue-4"]
    assert m["network"]["path"] == ["Issue-1", "Issue-4"]
    line = chain_line(tree(render_model(m)))
    assert all(k in line for k in m["network"]["critical"])
    assert line == "Critical path (2 slots): Issue-1 → Issue-4 " + worksite.CHAIN_OTHERS.format(keys="Issue-2, Issue-3")


def test_critical_line_without_split_is_unchanged():
    net = model(unit=6)["network"]
    assert net["critical"] == net["path"]
    line = chain_line(tree(page_for()))
    assert line == f"Critical path ({net['length']} slots): " + " → ".join(net["path"])
    assert "also critical" not in line
    assert chain_line(tree(page_for(data=hp.site(*NO_LINKS)))) == "Critical path (0 slots): none"


def test_critical_others_hostile_keys_are_text():
    d = dataclasses.replace(hostile_site(), links=((HOSTILE[7], HOSTILE[1]), (HOSTILE[7], HOSTILE[2])))
    page = render_page("alpha", d, default_unit_hours=6)
    assert_page_safe(page, HOSTILE)
    assert chain_line(tree(page)).endswith(" ".join(worksite.CHAIN_OTHERS.format(keys=HOSTILE[2]).split()))


def test_all_held_out_site_says_so():
    data = hp.site(hp.node("A", issue="Issue-1", depends_on=["Issue-2"]),
                   hp.node("B", issue="Issue-2", depends_on=["Issue-1"]))
    page = visible_text(render_page("alpha", data, default_unit_hours=6))
    assert worksite.ALL_HELD in page
    assert NO_OPEN not in page
    assert "The index page gives" not in page


def test_critical_cross_link_stays_dashed():
    style = (ROOT / "gantry" / "templates" / "worksite.html").read_bytes().decode("utf-8")
    crit = style.index(".edge.crit {")
    both = re.search(r"\.edge\.crit\.cross \{[^}]*stroke-dasharray: 5 4", style)
    assert both is not None and both.start() > crit


# --- leaf anchors, the finished list and the stamp (#11) ------------------------------


def leaf_ids(t):
    return [i for i, el in enumerate(t.elements) if (el["attrs"].get("id") or "").startswith("leaf-")]


def placement(t, i):
    """Where a leaf anchor sits: on a drawn node, in the schedule or panel heading, or in the finished list."""
    el = t.elements[i]
    if el["tag"] == "g" and "node" in el["classes"]:
        return "node"
    if el["tag"] == "li" and t.elements[el["parent"]]["classes"] == ["panel", "finished"]:
        return "finished"
    parent = t.elements[el["parent"]]
    if el["tag"] == "span" and el["classes"] == ["anchor"] and parent["tag"] == "h2":
        return {"Schedule across agent lanes": "schedule", "Missing or unreadable": "held"}.get(text_of(t, el["parent"]))
    return None


def expected_placement(leaf, data, nodes):
    if not leaf.open:
        return "finished"
    if leaf.key in data.held_out:
        return "held"
    return "node" if leaf.key in nodes else "schedule"


def test_every_leaf_has_one_anchor():
    pages = {site: (sample_page(site), hp.sample_site(site)) for site in sorted(READABLE)}
    pages["cycle"] = (page_for("cycle"), fixture("cycle"))
    seen = set()
    for name, (page, data) in pages.items():
        nodes = set(assert_page_safe(page, [])["network"]["nodes"])
        t = tree(page)
        ids = leaf_ids(t)
        assert len(ids) == len(data.leaves), name
        for leaf in data.leaves:
            (i,) = [i for i in ids if t.elements[i]["attrs"]["id"] == leaf_anchor(leaf.key)]
            where = placement(t, i)
            assert where == expected_placement(leaf, data, nodes), (name, leaf.key, where)
            seen.add(where)
    assert seen == {"node", "schedule", "held", "finished"}


def finished_list(t):
    (ul,) = find(t, "ul", ("finished",))
    return ul, find(t, "li", within=ul)


def test_finished_list_lines():
    data = hp.sample_site(BUSY)
    done = [leaf for leaf in data.leaves if not leaf.open]
    assert len(done) == 6
    t = tree(sample_page(BUSY))
    ul, items = finished_list(t)
    assert [text_of(t, i) for i in items] == [f"{leaf.key} · {leaf.issue} · {leaf.title}" for leaf in done]
    assert [t.elements[i]["attrs"]["id"] for i in items] == [leaf_anchor(leaf.key) for leaf in done]
    assert not any("gone" in t.elements[a]["classes"] for a in ancestors(t, ul))
    assert find(t, "details") == []
    no_issue = hp.site(hp.node("Done untracked", glyph="x"), hp.node("Open", issue="Issue-1"))
    t = tree(page_for(data=no_issue))
    _, items = finished_list(t)
    assert [text_of(t, i) for i in items] == [f"1 · {worksite.NO_ISSUE_ID} · Done untracked"]
    # A site with nothing open hides its work, never its finished list.
    t = tree(page_for(data=hp.site(hp.node("Done", glyph="x", issue="Issue-1"))))
    ul, items = finished_list(t)
    assert len(items) == 1
    assert find(t, "div", ("gone",)) and not any("gone" in t.elements[a]["classes"] for a in ancestors(t, ul))


def test_no_finished_leaves_says_so():
    page = page_for(data=hp.site(hp.node("A", issue="Issue-1")))
    assert worksite.FINISHED_HEADING in visible_text(page)
    assert worksite.NO_FINISHED in visible_text(page)
    assert find(tree(page), "ul", ("finished",)) == []


@pytest.mark.verifies("gantry:QA-3")
def test_stamp_slot():
    t = tree(render_page("alpha", fixture("page"), default_unit_hours=6, stamp="X"))
    (stamp,) = find(t, "p", ("stamp",))
    assert text_of(t, stamp) == "X"
    assert find(tree(page_for()), "p", ("stamp",)) == []


def test_anchors_not_script_built(node, tmp_path):
    text = sample_page(BUSY)
    static = [i for i in page_ids(text) if i.startswith("leaf-")]
    assert len(static) == len(hp.sample_site(BUSY).leaves)
    with open_page(write(tmp_path, text)) as page:
        assert len(page.query('[id^="leaf-"]')) == len(static)
        assert page.query('#gantt [id^="leaf-"]') == []


def finished_hostile_data():
    # The lighthouse sample's own nodes, plus one finished leaf with a hostile title and key after them.
    doc = hp.narrow(hp.sample_doc(), "lighthouse")
    return hp.site_of(hp.append_nodes(doc, "lighthouse", hp.node(HOSTILE[0], glyph="x", issue=FINISHED_KEY)))


FINISHED_KEY = "a b<c>&\u00e9"


def test_finished_leaf_hostile(node, tmp_path):
    data = finished_hostile_data()
    page = render_page("lighthouse", data, default_unit_hours=6)
    assert_page_safe(page, [HOSTILE[0], FINISHED_KEY])
    t = tree(page)
    target = "leaf-a%20b%3Cc%3E%26%C3%A9"
    assert leaf_anchor(FINISHED_KEY) == target
    i = by_id(t, target)
    assert t.elements[i]["tag"] == "li"
    assert placement(t, i) == "finished"
    with open_page(write(tmp_path, page)) as live:
        assert live.planted_nodes([HOSTILE[0]]).created == []


def test_worksite_box_cuts_and_wraps():
    """The network box's cut and wrapped texts (#170): a guard for the move into leafbox.

    Literals from the worksite's _cut/_wrap at 0f801f4. It passed before the
    move, and goes red when _cut keeps one character too many.
    """
    key = "Issue-12345678901234"
    title = "The quick brown fox jumps over the lazy dog again and again"
    leaves = (
        _leaf(key, key, "1.1", title, EPIC, 2, priority="urgent!",
              models=Models("sonnet-4-5", "haiku-4-5-x", "estimates_file")),
        _leaf("Issue-2", "Issue-2", "1.2", "Short", EPIC, 3),
    )
    rows = (Row(EPIC, EPIC, "1", "Epic", " ", "pending", 1, None, {}),)
    data = SiteData(leaves, rows, ((key, "Issue-2"),), (), (), schema_models=True)
    t = tree(render_page("alpha", data, default_unit_hours=6))
    (node,) = [i for i in find(t, "g", ["node"]) if t.elements[i]["attrs"].get("data-item") == key]
    (full,) = find(t, "g", ["full-form"], within=node)

    def texts(cls):
        return [text_of(t, i) for i in find(t, "text", [cls], within=full)]

    assert texts("nid") == ["Issue-123456789…"]
    assert texts("nmeta") == ["urgen… · 6 h"]
    assert texts("ntitle") == ["The quick brown fox jumps", "over the lazy…"]
    assert texts("band-t") == ["think sonnet-4…", "check haiku-4-…"]
    assert [t.elements[i]["classes"] for i in find(t, "text", ["band-t"], within=full)] == [
        ["band-t", "m-other"], ["band-t", "m-other"]]


# --- devagent's metadata and report entries on the page (#12) ----------------------------------

import json as _json  # noqa: E402

from gantry.build import build_all, write_all  # noqa: E402
from helpers_config import run_main, write_site_tree  # noqa: E402

# Shared with test_trace_page (#116): one in-trace site's requirements, a node's chips and box.
FOUR_REQS = "# R\n\n## Functional requirements\n\n- FR-1: One.\n- FR-2: Two.\n- FR-3: Three.\n- FR-4: Four.\n"


def traced_site_page(folder, wbs, reqs):
    """The first site's page in test_trace_page.installation(folder, wbs, reqs)."""
    from test_trace_page import installation, page_of  # it imports this module
    return page_of(installation(folder, wbs, reqs), next(iter(wbs)))


def chip_boxes(t, node):
    """[(x, width, y, height)] of each chip box under a node, and each chip-more text's x."""
    boxes = []
    for i in find(t, "rect", ["chip-box"], within=node):
        a = t.elements[i]["attrs"]
        boxes.append((float(a["x"]), float(a["width"]), float(a["y"]), float(a["height"])))
    more = [float(t.elements[i]["attrs"]["x"]) for i in find(t, "text", ["chip-more"], within=node)]
    return boxes, more


def box_of(t, node):
    (i,) = find(t, "rect", ["box"], within=node)
    a = t.elements[i]["attrs"]
    return float(a["x"]), float(a["y"])


# --- the circle cap (#116) ------------------------------------------------------------


def cap_page(tmp_path, h):
    """Root; Box, a full box with two chips, and Big at `h` hours, both after Root in one
    column; Tail (1200 h) after Box keeps Big off the critical path. Returns the tree, Big's
    dot form, its circle's (cx, cy, r) and Box's chip boxes, after the preconditions."""
    big = hp.est("time", lo=h, hi=h, raw=f"{h}h")
    tail = hp.est("time", lo=1200, hi=1200, raw="1200h")
    wbs = {"alpha": hp.source((f"# A\n\n- [ ] Root {{issue: Issue-1, est: 90h}}\n"
                               "- [ ] Box {issue: Issue-2, est: 6h, priority: P1, depends_on: [Issue-1], "
                               "satisfies: [alpha:FR-1, alpha:FR-2]}\n"
                               f"- [ ] Big {{issue: Issue-3, est: {h}h, depends_on: [Issue-1]}}\n"
                               "- [ ] Tail {issue: Issue-4, est: 1200h, depends_on: [Issue-2]}\n").encode(),
                              hp.node("Root", issue="Issue-1", est="90h"),
                              hp.node("Box", issue="Issue-2", est="6h", priority="P1", depends_on=["Issue-1"],
                                      satisfies=["alpha:FR-1", "alpha:FR-2"]),
                              hp.node("Big", issue="Issue-3", est=f"{h}h", depends_on=["Issue-1"], est_json=big),
                              hp.node("Tail", issue="Issue-4", est="1200h", depends_on=["Issue-2"], est_json=tail),
                              start=3)}
    page = traced_site_page(tmp_path / f"h{h}", wbs, {"alpha": FOUR_REQS})
    t = tree(page)
    leaves = {leaf["key"]: leaf for leaf in assert_page_safe(page, [])["leaves"]}
    assert not leaves["Issue-3"]["wave_full"] and leaves["Issue-2"]["wave_full"], h
    box = node_of(t, "Issue-2")
    x, y = box_of(t, box)
    (form,) = find(t, "g", ["dot-form"], within=node_of(t, "Issue-3"))
    (c,) = find(t, "circle", ["dot"], within=form)
    a = t.elements[c]["attrs"]
    cx, cy, r = float(a["cx"]), float(a["cy"]), float(a["r"])
    # The same column, the row directly below.
    assert (cx, cy) == (x + worksite.BW / 2, y + worksite.ROWH + worksite.BH / 2 - 6), h
    boxes, _ = chip_boxes(t, box)
    assert boxes, h
    return t, form, (cx, cy, r), boxes


def test_circle_cap(tmp_path):
    # Literal hours, the largest first, and geometry before any name the cap adds: on a base
    # without the cap, the 300 h leg fails on the overlap itself (#116).
    for h in (300, 1000, 90, 100, 101):
        t, form, (cx, cy, r), boxes = cap_page(tmp_path, h)
        for bx, bw, by, bh in boxes:
            # The chip row ends above the circle's top and a req-chain stroke's outer half.
            assert by + bh <= cy - r - 4, (h, by + bh, cy - r - 4)
        cap = worksite.DOT_MAX_HOURS
        assert abs(r - 3 * math.sqrt(min(h, cap))) <= 0.05, (h, r)  # area is hours, up to the cap
        rings = find(t, "circle", ["dot-cap"], within=form)
        if h <= cap:
            assert rings == [], h
        else:  # a capped circle is ringed
            (ring,) = rings
            a = t.elements[ring]["attrs"]
            assert (float(a["cx"]), float(a["cy"]), float(a["r"])) == (cx, cy, r - worksite.DOT_CAP_INSET), h


def test_last_row_chips_stay_in_lane(tmp_path):
    # Two epics, two lanes; the link puts both leaves in the network. Issue-1's chips are under
    # the last (only) row of the first lane, whose height its content drives (no model table).
    wbs = {"alpha": hp.source(("# A\n\n- [ ] Epic one\n"
                               "  - [ ] One {issue: Issue-1, satisfies: alpha:FR-1}\n"
                               "- [ ] Epic two\n"
                               "  - [ ] Two {issue: Issue-2, depends_on: [Issue-1]}\n").encode(),
                              hp.node("Epic one", hp.node("One", issue="Issue-1", satisfies="alpha:FR-1")),
                              hp.node("Epic two", hp.node("Two", issue="Issue-2", depends_on=["Issue-1"])),
                              start=3)}
    t = tree(traced_site_page(tmp_path, wbs, {"alpha": FOUR_REQS}))
    lanes = sorted(float(t.elements[i]["attrs"]["y"]) for i in find(t, "rect", ["lane"]))
    assert len(lanes) == 2
    boxes, _ = chip_boxes(t, node_of(t, "Issue-1"))
    assert boxes
    for i in find(t, "rect", ["chip-box"]):
        a = t.elements[i]["attrs"]
        y, h = float(a["y"]), float(a["height"])
        k = max(j for j, top in enumerate(lanes) if top <= y)  # the chip's lane: the last one starting above it
        assert k + 1 < len(lanes), (y, lanes)
        assert y + h <= lanes[k + 1], (y + h, lanes)


LISTED = hp.source(b"# Plan\n- [ ] A {issue: Issue-1, priority: [P0, P1], est: [2h, 3h], note: \"quoted, text\"}\n"
                   b"- [ ] B {issue: Issue-2, priority: P1, est: 4h}\n",
                   hp.node("A", issue="Issue-1", priority=["P0", "P1"], est=["2h", "3h"], note="quoted, text"),
                   hp.node("B", issue="Issue-2", priority="P1", est="4h"), start=2)


def listed_build(tmp_path, **extra):
    config = load_installation(write_site_tree(tmp_path / "tree", {"alpha": LISTED}, **extra))
    result, paths, error = write_all(build_all(config))
    assert error is None
    return result, config


def page_leaf(page, key):
    data = assert_page_safe(page, [])
    return next(leaf for leaf in data["leaves"] if leaf["key"] == key)


def test_metadata_shows_list_and_quoted_values(tmp_path):
    result, config = listed_build(tmp_path)
    leaf = page_leaf(result.pages["alpha"], "Issue-1")
    meta = dict(leaf["meta"])
    assert meta["priority"] == "[P0, P1]" and meta["est"] == "[2h, 3h]"
    assert meta["note"] == "quoted, text"  # devagent's parse: no quotes to read again
    assert dict(page_leaf(result.pages["alpha"], "Issue-2")["meta"])["est"] == "4h"


def test_list_priority_is_text_at_every_sink(tmp_path):
    """A list priority is text on the worksite data, in the leaf box and in the week page's `named` rows."""
    result, config = listed_build(tmp_path)
    page = result.pages["alpha"]
    assert page_leaf(page, "Issue-1")["priority"] == "[P0, P1]"
    assert page_leaf(page, "Issue-2")["priority"] == "P1"
    # The leaf box reads the page data's priority, which is text: the box cuts it as any priority.
    assert leafbox.box("Issue-1", page_leaf(page, "Issue-1")["priority"], "A", None).priority == leafbox.cut(
        "[P0, P1]", leafbox.PRIORITY_MAX)
    # The week page's named row (its data block's `leaves` entry and its box) for each leaf it names.
    from gantry.views import week

    named = week._Page(result.plan, result)
    for key in ("Issue-1", "Issue-2"):
        named.title("alpha", key)
    assert named.named[("alpha", "Issue-1")][3:5] == ["[2h, 3h]", "[P0, P1]"]
    assert named.named[("alpha", "Issue-2")][3:5] == ["4h", "P1"]
    assert all(isinstance(v, str) for v in named.named[("alpha", "Issue-1")][3:5])


def test_devagent_entries_are_panel_lines(tmp_path):
    from gantry.views.worksite import DEVAGENT_LINE, DEVAGENT_LINE_BARE

    folder = tmp_path / "tree"
    shown_entries = ((2, "unknown_meta_key", "unknown metadata key 'note'"), (None, "parser_note", "a whole-file note"))
    source = hp.Source(LISTED.text, LISTED.nodes, shown_entries[:1])
    config = load_installation(write_site_tree(folder, {"alpha": source}))
    document = folder / "portfolio.json"
    doc = _json.loads(document.read_bytes())
    doc["parse_report"].append({"project": "alpha", "source_line": None, "kind": "parser_note",
                                "message": "a whole-file note"})
    document.write_bytes(hp.sp.dumps(doc))
    result = build_all(config)
    panel = result.page_models["alpha"]["panel"]
    assert DEVAGENT_LINE.format(kind="unknown_meta_key", line=2, message="unknown metadata key 'note'") in panel
    assert DEVAGENT_LINE_BARE.format(kind="parser_note", message="a whole-file note") in panel
    assert "devagent unknown_meta_key: WBS.md line 2: unknown metadata key 'note'" in panel
    assert next(s for s in result.summaries if s.name == "alpha").report_count == len(panel)
    # The --site build shows the same lines.
    code, _, _ = run_main("--config", str(config.path), "--site", "alpha")
    assert code == 0
    page = (folder / "out" / "sites" / "alpha.html").read_bytes().decode("utf-8")
    assert render.esc("devagent parser_note: a whole-file note") in page


def test_devagent_message_names_no_root_by_its_path(tmp_path):
    """A shown devagent entry's message that quotes a configured root's path reaches the site page,
    under --site too, with the root's label in its place, as on the index (#12)."""
    folder = tmp_path / "tree"
    config = write_site_tree(folder, {"alpha": hp.fixture_source("page")})
    document = folder / "portfolio.json"
    doc = _json.loads(document.read_bytes())
    devdoc = next(r.path for r in config_roots(load_installation(config)).roots if r.key == "devdoc_dir")
    planted = f"cannot stat {devdoc / 'WBS.md'}"
    doc["parse_report"].append({"project": "alpha", "source_line": 1, "kind": "parser_note", "message": planted})
    document.write_bytes(hp.sp.dumps(doc))
    for args in ((), ("--site", "alpha")):
        code, _, err = run_main("--config", str(config), *args)
        assert code == 0, err
        page = (folder / "out" / "sites" / "alpha.html").read_bytes().decode("utf-8")
        assert "parser_note" in page and "cannot stat" in page
        assert str(devdoc) not in page


def test_hostile_document_strings_are_inert(tmp_path):
    """HOSTILE strings in a status reason, a report message, a devagent kind and a project name only the
    document holds: every page and the index pass the page rules, no markup survives unescaped, and
    stderr stays one line per message with no control character (#12)."""
    folder = tmp_path / "tree"
    config = write_site_tree(folder, {"alpha": hp.fixture_source("page"), "beta": None})
    document = folder / "portfolio.json"
    doc = _json.loads(document.read_bytes())
    beta = next(p for p in doc["projects"] if p["project"] == "beta")
    beta["status_reason"] = HOSTILE[4] + "\x1b[2J\n"
    doc["projects"].append({"project": HOSTILE[0], "status": "no_wbs", "status_reason": "x", "nodes": []})
    doc["parse_report"] += [
        {"project": "alpha", "source_line": 1, "kind": HOSTILE[2], "message": HOSTILE[3]},
        {"project": HOSTILE[0], "source_line": None, "kind": "parser_note", "message": HOSTILE[10]},
    ]
    document.write_bytes(hp.sp.dumps(doc))
    code, _, err = run_main("--config", str(config))
    assert code == 0, err
    out = folder / "out"
    pages = {p.relative_to(out).as_posix(): p.read_bytes().decode("utf-8") for p in out.rglob("*.html")}
    assert {"index.html", "sites/alpha.html"} <= set(pages)
    for name, page in pages.items():
        assert_page_safe(page, [])
        for raw in ("<script>gantrypwn", "<img src=x onerror", "<svg onload", "</title></style>"):
            assert raw not in page, (name, raw)
    alpha, index = pages["sites/alpha.html"], pages["index.html"]
    assert "gantrypwn(3)" in alpha and "gantrypwn(4)" in alpha  # the kind and the message, as text
    assert "gantrypwn(5)" in index  # beta's status reason
    assert "gantrypwn(1)" in index and "gantrypwn(8)" in index  # the document-only name, its entry
    assert "\x1b" not in err and " " not in err
    lines = err.splitlines()
    assert any("site beta is not built: no WBS.md: ' onmouseover='gantrypwn(5)\\x1b[2J\\n" in line for line in lines)
    assert any("project <script>gantrypwn(1)</script> is in the document and not in" in line for line in lines)


# --- model tiers from the portfolio JSON (#14) -------------------------------------------------

MODELS_ESTIMATES = INPUTS / "models-estimates.md"
LEAF_BAD = 'thinking "gpt" is not one of: sonnet opus haiku fable inherit; the key counts as absent'
MODEL_KEY_WARNING = "line {line}: thinking 'gpt' is not one of: sonnet opus haiku fable inherit"


def chained(doc, name):
    """`doc` with each open leaf of `name` after the first depending on the one before it, in place,
    so every open leaf is a network node with its bands (models.md has no depends_on)."""
    proj = next(p for p in doc["projects"] if p["project"] == name)
    parents = {n["parent"] for n in proj["nodes"]}
    leaves = [n for n in sorted(proj["nodes"], key=lambda n: n["source_line"])
              if n["id"] not in parents and n["glyph"] == " "]
    for before, after in zip(leaves, leaves[1:]):
        after["meta"]["depends_on"] = [before["issue"]]
    return doc


def models_project(name="models", doc=None):
    """(SiteData, shown devagent entries) of written.json's project `name`, or of `doc`'s, its open
    leaves chained."""
    got = map_document(chained(hp.written_doc() if doc is None else doc, name))
    data = next(p for p in got.projects if p.name == name).data
    return data, [e for e in got.devagent_report if e.project == name]


def models_page(tmp_path, name="models", doc=None, estimates=None):
    """(page model, page) of a models project, through apply_inputs, with its shown devagent entries."""
    data, shown = models_project(name, doc)
    inputs = inputs_for(tmp_path / name, data, site=name, estimates=estimates)
    m = page_model(name, inputs.data, default_unit_hours=6, inputs=inputs, devagent=shown)
    return m, render_model(m)


def band_texts(t, node):
    return [text_of(t, i) for i in find(t, "text", ["band-t"], within=node)]


def node_of(t, key):
    (node,) = [i for i in find(t, "g", ["node"]) if t.elements[i]["attrs"]["data-item"] == key]
    return node


def lane_of_key(m, key):
    lane = by_key(m)[key]["lane"]
    return next(frame for frame in m["lanes"] if frame["key"] == m["lanes"][lane]["key"])


def test_table_counts_named_models_only():
    leaves = (
        _leaf("Issue-2", "Issue-2", "1.1", "A", EPIC, 2, models=Models("inherit", "opus", "wbs", ("wbs", "wbs"))),
        _leaf("Issue-3", "Issue-3", "1.2", "B", EPIC, 3, models=Models("sonnet-5", "fable", "wbs", ("wbs", "wbs"))),
        _leaf("Issue-4", "Issue-4", "1.3", "C", EPIC, 4, models=Models("inherit", "sonnet", "estimates_file")),
    )
    rows = (Row(EPIC, EPIC, "1", "Epic", " ", "pending", 1, None, {}),)
    data = SiteData(leaves, rows, (("Issue-2", "Issue-3"), ("Issue-3", "Issue-4")), (), (), schema_models=True)
    m = page_model("alpha", data, default_unit_hours=6)
    (lane,) = m["lanes"]
    assert lane["models"] == {"think": [], "check": [["sonnet", 1], ["opus", 1], ["fable", 1]]}
    t = tree(render_model(m))
    (label,) = find(t, "g", ["lane-label"])
    assert [text_of(t, find(t, "title", within=r)[0]) for r in find(t, "g", ["mt-row"], within=label)] == [
        "sonnet", "opus", "fable"]
    assert "think inherit" in band_texts(t, node_of(t, "Issue-2"))
    assert "think sonnet-5" in band_texts(t, node_of(t, "Issue-3"))
    assert bands(t, node_of(t, "Issue-3"))[0] == {"band", "m-other"}


@pytest.mark.verifies("gantry:FR-3")
def test_wbs_tiers_band_and_table(tmp_path):
    m, page = models_page(tmp_path)
    t = tree(page)
    assert bands(t, node_of(t, "Issue-2")) == [{"band", "m-fable"}, {"band", "m-sonnet"}]
    lane = lane_of_key(m, "Issue-2")
    assert dict(lane["models"]["think"])["fable"] == 1 and dict(lane["models"]["check"])["sonnet"] == 1


def test_project_class_beside_wbs_shown_and_counted(tmp_path):
    m, page = models_page(tmp_path, "models_project")
    t = tree(page)
    node = node_of(t, "Issue-3")
    assert band_texts(t, node) == ["think sonnet", "check opus"]
    assert bands(t, node) == [{"band", "m-sonnet"}, {"band", "m-opus"}]
    # Think only and Inherit each take the project's checking class beside their wbs thinking.
    assert dict(lane_of_key(m, "Issue-3")["models"]["check"])["opus"] == 2


def test_thinking_only_band(tmp_path):
    m, page = models_page(tmp_path)
    t = tree(page)
    node = node_of(t, "Issue-3")
    assert band_texts(t, node) == ["think sonnet", f"check {leafbox.NO_MODEL}"]
    assert bands(t, node) == [{"band", "m-sonnet"}, {"band", "m-none"}]
    # Its lane's check counts are the other leaves' only: Both's sonnet and Bad beside legal's fable.
    assert lane_of_key(m, "Issue-3")["models"]["check"] == [["sonnet", 1], ["fable", 1]]


def project_only(doc, name):
    """`doc` with every leaf of `name` holding project classes only."""
    proj = next(p for p in doc["projects"] if p["project"] == name)
    for node in proj["nodes"]:
        if node["leaf"]:
            hp.set_models(doc, name, node["source_line"], thinking=None, checking=("opus", "project"))
    return doc


def test_all_project_site_without_estimates_shows_no_tiers(tmp_path):
    m, page = models_page(tmp_path, "models_project", doc=project_only(hp.written_doc(), "models_project"))
    assert all(leaf["models"] is None for leaf in m["leaves"])
    assert panel_items(page).count(NO_TIERS) == 1
    assert NO_TIERS_SCHEMA not in page
    assert find(tree(page), "rect", ["band"]) == []


def test_all_inherit_site_draws_no_empty_table():
    leaves = (
        _leaf("Issue-2", "Issue-2", "1.1", "A", EPIC, 2, models=Models("inherit", "inherit", "wbs", ("wbs", "wbs"))),
        _leaf("Issue-3", "Issue-3", "1.2", "B", EPIC, 3, models=Models("sonnet-5", None, "wbs", ("wbs", None))),
    )
    rows = (Row(EPIC, EPIC, "1", "Epic", " ", "pending", 1, None, {}),)
    data = SiteData(leaves, rows, (("Issue-2", "Issue-3"),), (), (), schema_models=True)
    t = tree(render_page("alpha", data, default_unit_hours=6))
    for label in find(t, "g", ["lane-label"]):
        assert find(t, "text", ["mt-h"], within=label) == [] and find(t, "line", ["mt-rule"], within=label) == []
        assert find(t, "g", ["mt-row"], within=label) == []
    assert band_texts(t, node_of(t, "Issue-2")) == ["think inherit", "check inherit"]
    assert bands(t, node_of(t, "Issue-3")) == [{"band", "m-other"}, {"band", "m-none"}]


def test_count_line_keeps_all_clear(tmp_path):
    folder = tmp_path / "clear"
    folder.mkdir()
    (folder / "estimates-2026-01-01.md").write_bytes(
        b"| # | effort | hours | thinking | checking | flags |\n|---|---|---|---|---|---|\n"
        b"| #1 | S | 2 | opus | opus | |\n")
    data = hp.site(hp.node("A", issue="Issue-1", priority="P1", est="2h"))
    inputs = inputs_for(folder, data)
    count = INPUT_MESSAGES["models_from_estimates_file_one"]
    assert [e.kind for e in inputs.data.report] == ["models_from_estimates_file"]
    page = page_with(inputs)
    assert panel_items(page) == [count, NOTHING_MISSING]
    # The all-clear is decided at render: the page's embedded data is unchanged by it.
    assert "all_clear" not in assert_page_safe(page, [])
    # Any other entry still takes the all-clear away.
    other = page_with(inputs_for(tmp_path / "other", hp.site(hp.node("A", issue="Issue-1"))))
    assert NOTHING_MISSING not in panel_items(other)


def test_unknown_model_source_and_value_build_exit_0(tmp_path, monkeypatch):
    from helpers_config import copy_samples

    copy = copy_samples(tmp_path)

    def change(doc):
        harbor = next(p for p in doc["projects"] if p["project"] == BUSY)
        six = next(n for n in harbor["nodes"] if n["issue"] == "Issue-6")
        hp.set_models(doc, BUSY, six["source_line"], thinking=("opus", "config"), checking=None)
        quarry = next(p for p in doc["projects"] if p["project"] == UNESTIMATED)
        leaf = next(n for n in quarry["nodes"] if n["leaf"] and n["glyph"] == " ")
        hp.set_models(doc, UNESTIMATED, leaf["source_line"], thinking=("sonnet-5", "wbs"), checking=None)
        return doc

    hp.rewrite_document(copy, change)
    code, out, _, err = demo_build(tmp_path, monkeypatch, copy=copy)
    assert code == 0, err
    data = assert_page_safe((out / "sites" / f"{BUSY}.html").read_bytes().decode("utf-8"), [])
    found = find_estimates_file(SAMPLE_ROOTS, SiteEntry(BUSY, SAMPLES / BUSY, None), SimpleNamespace(sites={}))
    row = read_estimates_file(SAMPLE_ROOTS, found.path, BUSY, found.name).rows["Issue-6"]
    six = next(leaf for leaf in data["leaves"] if leaf["key"] == "Issue-6")
    assert six["models"] == [row.thinking, row.checking]
    quarry = assert_page_safe((out / "sites" / f"{UNESTIMATED}.html").read_bytes().decode("utf-8"), [])
    assert ["sonnet-5", None] in [leaf["models"] for leaf in quarry["leaves"]]


def test_model_key_entries_on_the_panel(tmp_path):
    for name in ("models", "models_project"):
        doc = hp.written_doc()
        doc["parse_report"] += [
            {"project": name, "source_line": line, "kind": "parser_warning",
             "message": MODEL_KEY_WARNING.format(line=line)} for line in (1, 4)]
        m, page = models_page(tmp_path / name, name, doc=doc, estimates=MODELS_ESTIMATES)
        for line in (4, 5):
            assert m["panel"].count(f"devagent bad_model: WBS.md line {line}: {LEAF_BAD}") == 1, (name, line)
        warned = [x for x in m["panel"] if x.startswith("devagent parser_warning")]
        assert warned == [f"devagent parser_warning: WBS.md line 1: {MODEL_KEY_WARNING.format(line=1)}"], name
        t = tree(page)
        # Bad alone: its malformed key counts as absent, so its row's tiers show.
        assert band_texts(t, node_of(t, "Issue-4")) == ["think haiku", "check sonnet"], name
        assert band_texts(t, node_of(t, "Issue-5")) == [f"think {leafbox.NO_MODEL}", "check fable"], name


def test_count_line_on_panel(tmp_path):
    doc = hp.written_doc()
    for line in (3, 6):  # Think only and Inherit lose their wbs classes: with Bad alone, 3 from the file
        hp.set_models(doc, "models", line, thinking=None, checking=None)
    m, _ = models_page(tmp_path / "three", doc=doc, estimates=MODELS_ESTIMATES)
    assert INPUT_MESSAGES["models_from_estimates_file"].format(n=3) in m["panel"]
    none = hp.set_models(hp.written_doc(), "models", 4, thinking=("opus", "wbs"), checking=None)
    m, _ = models_page(tmp_path / "none", doc=none, estimates=MODELS_ESTIMATES)
    assert not [x for x in m["panel"] if x.startswith("model tiers from the estimates file")]


def hostile_models_page():
    """(page model, page): a site whose leaves each hold one HOSTILE text as a wbs thinking value, and
    one bad_model entry per HOSTILE text, through map_document."""
    nodes = [hp.node(f"Leaf {i}", issue=f"Issue-{i + 1}", priority="P1") for i in range(len(HOSTILE))]
    for i in range(1, len(nodes)):
        nodes[i]["meta"]["depends_on"] = [f"Issue-{i}"]
    doc = hp.document(hp.project("alpha", *nodes))
    for i, text in enumerate(HOSTILE):
        hp.set_models(doc, "alpha", i + 1, thinking=(text, "wbs"), checking=None)
        doc["parse_report"].append({"project": "alpha", "source_line": i + 1, "kind": "bad_model", "message": text})
    data, shown = models_project("alpha", doc)
    assert [leaf.models.thinking for leaf in data.leaves] == list(HOSTILE)
    m = page_model("alpha", data, default_unit_hours=6, devagent=shown)
    return m, render_model(m)


def test_hostile_models_and_bad_model_page_is_safe():
    m, page = hostile_models_page()
    data = assert_page_safe(page, HOSTILE)
    assert [leaf["models"] for leaf in data["leaves"]] == [[text, None] for text in HOSTILE]
    t = tree(page)
    band_classes = {c for i in find(t, "rect", ["band"]) for c in t.elements[i]["classes"]} - {"band"}
    assert band_classes == {"m-other", "m-none"}
    for i, text in enumerate(HOSTILE):
        assert data["panel"].count(f"devagent bad_model: WBS.md line {i + 1}: {text}") == 1, text


def test_hostile_models_under_harness(node, tmp_path):
    _, page = hostile_models_page()
    keys = [f"Issue-{i + 1}" for i in range(len(HOSTILE))]
    with open_page(write(tmp_path, page)) as live:
        assert live.planted_nodes(HOSTILE) == Planted([], [], [])
        for key in keys:
            live.drive("network-detail", key)
            assert live.planted_nodes(HOSTILE) == Planted([], [], []), ("net", key)
            live.drive("schedule-detail", key)
            assert live.planted_nodes(HOSTILE) == Planted([], [], []), ("sched", key)
        classes = {c for rect in live.query("rect.band") for c in rect.classes} - {"band"}
        assert classes == {"m-other", "m-none"}


# --- a tier the leaf does not record (#106) ------------------------------------------------


@functools.cache
def worksite_rules():
    """((selector members, props), ...) of worksite.html's rules, in order."""
    from test_requirement_path import CSS_PATH, css_rules, props  # it imports this module
    return tuple((tuple(m.strip() for m in sel.split(",")), props(body))
                 for sel, body in css_rules(CSS_PATH.read_bytes().decode("utf-8")))


def rules_with(member):
    """(selector members, props) of each worksite rule whose list has `member` as a whole member."""
    return [(members, p) for members, p in worksite_rules() if member in members]


def dot_of(t, key):
    (form,) = find(t, "g", ["dot-form"], within=node_of(t, key))
    (circle,) = find(t, "circle", ["dot"], within=form)
    return set(t.elements[circle]["classes"]), find(t, "line", ["dot-none"], within=form)


def test_no_tier_dot_gets_m_none():
    from helpers_state_matrix import state_matrix_page, state_matrix_site
    classes, slash = dot_of(tree(page_for(unit=24)), "Issue-13")
    assert classes == {"dot", "m-none"} and len(slash) == 1
    classes, slash = dot_of(tree(page_for(data=with_tiers(fixture("page")), unit=24)), "Issue-13")
    assert classes == {"dot", "m-opus"} and slash == []
    t = tree(state_matrix_page())
    classes, slash = dot_of(t, "D-check")
    assert classes == {"dot", "m-none"} and len(slash) == 1
    assert bands(t, node_of(t, "D-check")) == [{"band", "m-none"}, {"band", "m-opus"}]
    m = page_model("alpha", state_matrix_site(), default_unit_hours=24)
    assert next(leaf for leaf in m["leaves"] if leaf["key"] == "D-check")["mc"] == ["m-none", "m-opus"]


def test_legend_no_tier_entries():
    t = tree(page_for())
    (tiers,) = [i for i in find(t, "div", ["legend"]) if "another tier" in text_of(t, i)]
    spans = {text_of(t, i): [t.elements[j]["classes"] for j in find(t, "i", ["sw"], within=i)]
             for i in find(t, "span", within=tiers)}
    assert spans["another tier"] == [["sw", "m-other"]]
    assert spans["none: no tier recorded"] == [["sw", "m-none"]]
    (circles,) = [i for i in find(t, "div", ["legend"]) if "Area is hours" in text_of(t, i)]
    (none,) = [i for i in find(t, "span", within=circles) if text_of(t, i) == "no thinking tier recorded"]
    assert len(find(t, "circle", ["dot", "m-none"], within=none)) == 1
    assert len(find(t, "line", ["dot-none"], within=none)) == 1
    (size,) = find(t, "svg", ["sz"], within=circles)
    assert [set(t.elements[i]["classes"]) for i in find(t, "circle", within=size)] == [{"dot"}] * 3
    assert find(t, "line", within=size) == []
    for member in (".band.m-none", ".dot.m-none", ".dot-none", ".sz .dot"):
        assert len(rules_with(member)) == 1, member
    assert "stroke-dasharray" in rules_with(".band.m-none")[0][1]


def test_legend_capped_circle_entry():
    t = tree(page_for())
    (circles,) = [i for i in find(t, "div", ["legend"]) if "Area is hours" in text_of(t, i)]
    (span,) = [i for i in find(t, "span", within=circles) if find(t, "svg", ["sz-cap"], within=i)]
    (key,) = find(t, "svg", ["sz-cap"], within=span)
    (dot,) = find(t, "circle", ["dot"], within=key)
    assert float(t.elements[dot]["attrs"]["r"]) >= 19
    assert len(find(t, "circle", ["dot-cap"], within=key)) == 1
    assert text_of(t, span) == "over 100 h, drawn at 100 h"
    assert "circles whose area is their hours, up to 100 h" in "".join(t.visible)


def scheme_tokens():
    """{scheme: {token: #hex}} of the worksite page's colour tokens, from worksite.html's and
    leaf_colours.css's :root blocks."""
    from test_leafbox import schemes  # it imports this module
    out = {"light": {}, "dark": {}}
    for rel in ("gantry/templates/worksite.html", "gantry/templates/leaf_colours.css"):
        for scheme, decls in schemes((ROOT / rel).read_bytes().decode("utf-8")).items():
            out[scheme].update((name[2:], v) for name, v in decls if re.fullmatch(r"#[0-9a-fA-F]{6}", v))
    return out


def contrast(a, b):
    """The WCAG contrast ratio of two #rrggbb colours."""
    def lum(c):
        ch = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in ch)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_capped_ring_contrasts_every_fill():
    # The ring (#116) reads on every tier fill in both schemes: fable's fill is near the ink.
    def prop(member, name):
        found = [p[name] for _, p in rules_with(member) if name in p]
        return found[-1] if found else None

    for scheme, tok in scheme_tokens().items():
        def colour(value):
            return tok[re.fullmatch(r"var\(--([\w-]+)\)", value).group(1)]
        for tier in (*render.MODEL_CLASSES.values(), render.MODEL_FALLBACK, render.MODEL_NONE):
            fill = prop(f".dot.{tier}", "fill") or prop(".dot", "fill")
            stroke = prop(f".dot.{tier} + .dot-cap", "stroke") or prop(".dot-cap", "stroke")
            ratio = contrast(colour(stroke), colour(fill))
            assert ratio >= 3, (scheme, tier, stroke, fill, round(ratio, 2))


def test_legend_state_swatches_drawn_by_outline_rules():
    t = tree(page_for())
    (row,) = [i for i in find(t, "div", ["legend"]) if "in progress" in text_of(t, i) and "parked" in text_of(t, i)]
    words = [text_of(t, i) for i in find(t, "span", within=row)]
    assert words == ["in progress", "stuck", "blocked", "parked"]
    swatches = [t.elements[i]["classes"] for i in find(t, "rect", ["sk-o"], within=row)]
    assert swatches == [["sk-o", s] for s in ("st-wip", "st-stuck", "st-blocked", "st-parked")]
    assert not [i for i in find(t, "i", ["sw"]) if any(c.startswith("st-") for c in t.elements[i]["classes"])]
    assert not [m for members, _ in worksite_rules() for m in members if ".sw.st-" in m]


def test_legend_xsite_entry():
    t = tree(page_for())
    first = find(t, "div", ["legend"])[0]
    (span,) = [i for i in find(t, "span", within=first) if text_of(t, i) == worksite.FLAG]
    assert len(find(t, "path", ["xmark"], within=span)) == 2
    assert len(find(t, "rect", ["sk-o"], within=span)) == 1 and len(find(t, "circle", ["dot"], within=span)) == 1


BAR_STATES = ("st-wip", "st-stuck", "st-blocked", "st-parked")


def test_state_bar_rules_distinct():
    """Each state's bar has a rule of its own, pairwise different without colour (#106)."""
    dashes = {}
    for state in BAR_STATES:
        found = rules_with(f".seg.{state}")
        assert [members for members, _ in found] == [(f".seg.{state}",)], (state, found)
        dashes[state] = found[0][1]["stroke-dasharray"]
    assert len(set(dashes.values())) == 4
    req = {p["stroke-dasharray"] for members, p in worksite_rules()
           if len(members) == 1 and re.fullmatch(r"\.seg\.req-[\w-]+", members[0]) and "stroke-dasharray" in p}
    assert req >= {"4 2", "1 3"}
    for state in BAR_STATES[1:]:
        assert dashes[state] not in req, state


def test_state_bars_on_matrix(node, tmp_path):
    from helpers_state_matrix import state_matrix_page
    keys = {"S-in_progress": "st-wip", "S-stuck": "st-stuck", "S-blocked_external": "st-blocked", "S-parked": "st-parked"}
    with open_page(write(tmp_path, state_matrix_page())) as page:
        found = {e.attrs["data-item"]: e.classes for e in page.query("rect.seg")}
    for key, state in keys.items():
        assert state in found[key], key


def test_axis_ticks_bounded_at_max_hours(node, tmp_path):
    # Project pothole Issue-37 in the page script (#13): a leaf at the reader's largest bound must not make
    # the schedule axis loop over its days, so the axis has a bounded number of ticks.
    from gantry.portfolio_json import MAX_HOURS

    huge = hp.est("time", lo=MAX_HOURS, hi=MAX_HOURS, raw="999999999.999999w")
    data = hp.site(hp.node("Huge", issue="Issue-1", est_json=huge), hp.node("Small", issue="Issue-2", est="3h"))
    with open_page(write(tmp_path, page_with(inputs_for(tmp_path / "huge", data)))) as page:
        grid = page.query("line.g-grid")
        assert 2 <= len(grid) <= 42
