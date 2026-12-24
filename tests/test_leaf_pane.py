"""The worksite page's docked leaf details pane (#80).

The static tests read the rendered page and the template's CSS; the harness
tests drive the page's script under jsdom.
"""

import re

import pytest

import helpers_portfolio as hp
from gantry.model import HOURS_PER_DAY
from gantry.views import worksite
from gantry.views.worksite import PANE_LABEL, PANE_REST, PINNED, UNPINNED
from page_script.harness import PageScriptError, open_page
from test_page_harness_time import T0
from page_safety import RULES, assert_page_safe
from sample_roles import READABLE
from test_samples import ROOT
from test_trace_page import sample_page  # noqa: F401  (a fixture)
from test_worksite_page import ancestors, by_id, find, inputs_page, model, page_for, planned, text_of, tree, write

TEMPLATE = ROOT / "gantry" / "templates" / "worksite.html"
BREAKPOINT = "@media (max-width: 899.98px)"


def finished_only_page():
    return page_for(data=hp.site(hp.node("Done", glyph="x", issue="Issue-1")))


# --- the CSS, read as text (jsdom does no layout) -------------------------------------


def css_text():
    """The template's style sheet, with comments and fill slots taken out."""
    page = TEMPLATE.read_bytes().decode("utf-8")
    style = page.split("<style>", 1)[1].split("</style>", 1)[0]
    style = re.sub(r"/\*.*?\*/", "", style, flags=re.S)
    return re.sub(r"\{\{[A-Z_]+\}\}", "", style)


def blocks(css):
    """The top-level blocks as (prelude, body): a rule's body is its declarations, an at-rule's its rules."""
    out, depth, start, prelude = [], 0, 0, ""
    for i, ch in enumerate(css):
        if ch == "{":
            if depth == 0:
                prelude, start = css[start:i].strip(), i + 1
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                out.append((prelude, css[start:i]))
                start = i + 1
    return out


def selectors(prelude):
    return [s.strip() for s in prelude.split(",")]


def decls(body):
    """A rule body's declarations, property -> value."""
    out = {}
    for part in body.split(";"):
        if ":" in part:
            prop, value = part.split(":", 1)
            out[prop.strip()] = value.strip()
    return out


def rule(rules, selector):
    """The declarations of the one rule whose selector list holds `selector`."""
    found = [decls(body) for prelude, body in rules if selector in selectors(prelude)]
    assert len(found) == 1, (selector, found)
    return found[0]


def media(css, query):
    (body,) = [body for prelude, body in blocks(css) if prelude == query]
    return blocks(body)


def is_pane_rule(prelude):
    return any(s.startswith((".sheet", ".pane")) for s in selectors(prelude))


# --- static ---------------------------------------------------------------------------


def test_work_page_has_pane_and_status():
    t = tree(page_for())
    (aside,) = find(t, "aside")
    attrs = t.elements[aside]["attrs"]
    assert attrs["class"] == "pane detail"
    assert attrs["id"] == "pane"
    assert attrs["aria-label"] == PANE_LABEL
    assert attrs["tabindex"] == "-1"
    assert text_of(t, aside) == PANE_REST
    status = by_id(t, "pin-status")
    el = t.elements[status]
    assert el["tag"] == "p"
    assert el["attrs"]["class"] == "sr-only"
    assert el["attrs"]["aria-live"] == "polite"
    assert text_of(t, status) == ""
    assert aside not in ancestors(t, status)
    (sheet,) = find(t, "div", ["sheet"])
    assert t.elements[sheet]["attrs"]["class"] == "sheet docked"
    children = [i for i, el in enumerate(t.elements) if el["parent"] == sheet]
    assert t.elements[children[0]]["tag"] == "main"
    # The status element is the aside's next sibling.
    assert children[children.index(aside) + 1] == status


def test_hidden_work_page_has_no_pane():
    for page in (page_for("empty"), finished_only_page()):
        t = tree(page)
        assert find(t, "aside") == []
        assert [el for el in t.elements if el["attrs"].get("id") == "pin-status"] == []
        (sheet,) = find(t, "div", ["sheet"])
        assert t.elements[sheet]["attrs"]["class"] == "sheet"


@pytest.mark.verifies("gantry:FR-28")
def test_pane_css_breakpoint_and_sizes():
    css = css_text()
    top = blocks(css)
    docked = rule(top, ".sheet.docked")
    assert "320px" in docked["grid-template-columns"]
    assert docked["gap"] == "24px"
    pane = rule(top, ".pane")
    assert pane["position"] == "sticky"
    assert pane["overflow-y"] == "auto"
    # Docked, it clears the navigation bar (#292), whose --nav is unset on a page with none.
    assert pane["top"] == "calc(var(--nav, 0px) + 16px)"
    assert pane["max-height"] == "calc(100vh - var(--nav, 0px) - 32px)"
    narrow = media(css, BREAKPOINT)
    bar = rule(narrow, ".pane")
    assert bar["position"] == "fixed"
    assert bar["bottom"] == "0"
    assert bar["max-height"] == "45vh"
    assert bar["top"] == "auto"
    assert rule(narrow, ".sheet.pinned")["padding-bottom"] == "45vh"
    assert rule(narrow, ".sheet:not(.pinned) .pane")["display"] == "none"
    assert "viewport-fit" not in TEMPLATE.read_bytes().decode("utf-8")
    pane_rules = [body for prelude, body in top + narrow if is_pane_rule(prelude)]
    assert len(pane_rules) >= 5
    assert not any("env(" in body for body in pane_rules)


def test_hot_bar_shows_over_selection_unlike_a_serving_bar():
    # A pinned bar is outlined apart from the bar, a look no .seg.req-* rule uses, and sets
    # no stroke: a state's or a selection's dash and the chain's rails show through (#80).
    top = blocks(css_text())
    hot = rule(top, ".seg.hot")
    assert not {"stroke", "stroke-width", "stroke-dasharray"} & set(hot)
    assert "var(--cross)" in hot["outline"] and hot["outline-offset"] == "2px"
    serving = [decls(body) for prelude, body in top if any(s.startswith(".seg.req-") for s in selectors(prelude))]
    assert serving and not any("outline" in d for d in serving)
    (fade,) = [s for prelude, _ in top for s in selectors(prelude) if s.startswith("#gantt.selecting .seg:not(")]
    assert ":not(.hot)" in fade


def test_page_rules_allow_aside():
    assert "aside" in RULES["allowed_tags"]


# --- the page script, under the harness -------------------------------------------------

# On page_for()'s fixture: A and B have no path between them; P is in both views
# with a priority and a priority dot; S is in the schedule only.
A, B, P, S = "Issue-2", "Issue-11", "Issue-7", "Issue-20"
TITLES = {leaf["key"]: leaf["title"] for leaf in model("page", unit=6)["leaves"]}


UNPIN = '[data-control="unpin"]'


def box(key):
    return f'g.node[data-item="{key}"]'


def bar(key, index=0):
    return (f'rect.seg[data-item="{key}"]', index)


def opened(tmp_path, page=None, clock=T0, name="page.html"):
    return open_page(write(tmp_path, page_for() if page is None else page, name=name), clock=clock)


def pane_text(page):
    return page.query("#pane")[0].text


def pinned_key(page):
    found = page.query("#pane .pin .mono")
    return found[0].text if found else None


def status(page):
    return page.query("#pin-status")[0].text


def hot(page):
    return sorted(e.attrs["data-item"] for e in page.query("rect.seg.hot"))


def lit(page):
    return sorted(e.attrs["data-item"] for e in page.query("g.node.lit"))


def tracing(page):
    return "tracing" in page.query("svg.net")[0].classes


def bars_of(page, key):
    return [e for e in page.query("rect.seg") if e.attrs["data-item"] == key]


def after_pin_line(page):
    return pane_text(page)[len(page.query("#pane .pin")[0].text):]


@pytest.mark.verifies("gantry:FR-28")
def test_click_box_pins_at_once(node, tmp_path):
    with opened(tmp_path) as page:
        key = next(e.attrs["data-item"] for e in page.query("g.node") if "compact" not in e.classes)
        page.click(box(key))
        assert pane_text(page).startswith(f"{PINNED} {key}")
        assert status(page) == f"{key}: {TITLES[key]}."
        assert tracing(page)
        assert key in lit(page)
        assert hot(page) and set(hot(page)) == {key}


@pytest.mark.verifies("gantry:FR-28")
def test_focus_bar_pins_and_leaving_changes_nothing(node, tmp_path):
    with opened(tmp_path) as page:
        page.focus(bar(A))
        assert pinned_key(page) == A
        before = (pane_text(page), hot(page), tracing(page))
        page.blur(bar(A))
        page.pointer("pointerout", bar(A))
        assert (pane_text(page), hot(page), tracing(page)) == before


def test_refocus_same_item_does_not_pin_click_variant(node, tmp_path):
    with opened(tmp_path) as page:
        page.focus(bar(A))
        page.click(box(B))
        assert pinned_key(page) == B
        page.focus_event("focusout", bar(A))
        page.focus_event("focusin", bar(A))
        assert pinned_key(page) == B
        page.focus("#g-lanes")
        page.focus(bar(A))
        assert pinned_key(page) == A


@pytest.mark.verifies("gantry:FR-28")
def test_same_content_from_box_and_bar(node, tmp_path):
    with opened(tmp_path) as page:
        page.click(box(P))
        from_box = after_pin_line(page)
    with opened(tmp_path, name="again.html") as page:
        page.click(bar(P))
        from_bar = after_pin_line(page)
    assert from_box == from_bar
    assert "priority P1" in from_box
    assert "Earliest slot:" in from_box and "Scheduled:" in from_box


def test_schedule_only_leaf_shows_no_network_lines(node, tmp_path):
    with opened(tmp_path) as page:
        page.click(box(A))
        assert tracing(page) and lit(page)
        page.click(bar(S))
        assert pinned_key(page) == S
        text = pane_text(page)
        assert "Scheduled:" in text and "Earliest slot:" not in text
        assert not tracing(page)
        assert lit(page) == [] and page.query(".edge.lit") == []
        assert hot(page) == [S]


def test_moving_pin_relights(node, tmp_path):
    with opened(tmp_path) as page:
        page.click(box(A))
        assert A in lit(page) and set(hot(page)) == {A}
        page.click(bar(B))
        assert pinned_key(page) == B
        assert B in lit(page) and A not in lit(page)
        assert set(hot(page)) == {B}


def test_status_element_never_rebuilt(node, tmp_path):
    with opened(tmp_path) as page:
        page.remember("st", "#pin-status")
        page.click(box(A))
        assert page.same("st") and status(page) == f"{A}: {TITLES[A]}."
        page.click(bar(B))
        assert page.same("st") and status(page) == f"{B}: {TITLES[B]}."
        page.drive("lanes", "2")
        assert page.same("st") and status(page) == f"{B}: {TITLES[B]}."
        page.drive("group", "lane")
        assert page.same("st") and status(page) == f"{B}: {TITLES[B]}."
        page.click(UNPIN)
        assert page.same("st") and status(page) == UNPINNED


def test_status_fills_title_once_without_double_stop(node, tmp_path):
    # A title's own full stop is not doubled, and braces in it are not fill slots.
    page_text = page_for(data=hp.site(hp.node("Fix {key} in the {title} slot.", issue="Issue-1")))
    with opened(tmp_path, page_text) as page:
        page.click(bar("Issue-1"))
        assert status(page) == "Issue-1: Fix {key} in the {title} slot."


def test_only_live_regions_on_untraced_page(node, tmp_path):
    with opened(tmp_path) as page:
        assert {e.attrs.get("id") for e in page.query("[aria-live]")} == {"g-limit", "pin-status"}
        assert page.query("#gdetail") == []
        (detail,) = page.query("#detail")
        assert "aria-live" not in detail.attrs
        for target in (box(A), bar(B), bar(S)):
            page.click(target)
        assert page.query("#detail")[0].text == detail.text


def sched_line(at):
    a, b, lane = at
    return f"Scheduled: lane {lane + 1}, days {worksite._num1(a / HOURS_PER_DAY)}\u2013{worksite._num1(b / HOURS_PER_DAY)}"


def test_lane_change_rebuilds_schedule_line(node, tmp_path):
    m = model("page", unit=6)
    four, one = planned(m, 4), planned(m, 1)
    moved = [k for k in four if sched_line(four[k]) != sched_line(one[k])]
    assert moved
    key = moved[0]
    with opened(tmp_path) as page:
        page.click(bar(key))
        assert sched_line(four[key]) in pane_text(page)
        page.remember("unpin", UNPIN)
        page.drive("lanes", "1")
        assert pinned_key(page) == key
        assert sched_line(one[key]) in pane_text(page)
        assert sched_line(four[key]) not in pane_text(page)
        # Only the schedule lines were rebuilt: the pin line and its button stay.
        assert page.same("unpin")


def test_grouping_and_expand_keep_pin(node, tmp_path):
    with opened(tmp_path) as page:
        page.click(bar(P))
        for control, value in (("group", "lane"), ("group", "epic"), ("expand", "all")):
            page.drive(control, value)
            assert hot(page) == [P] * len(bars_of(page, P)), (control, value)
        assert len(bars_of(page, P)) == 2


@pytest.mark.parametrize("name", ["empty", "page"])
def test_hidden_work_page_script_survives(node, tmp_path, name):
    # "page" is the control: the same steps on a page whose work section shows.
    with opened(tmp_path, page_for(name)) as page:
        page.key("Escape")
        page.key_at("body", "Escape")
        assert bool(page.query("#pane")) is (name == "page")


def sheet_classes(page):
    return page.query("div.sheet")[0].classes


def active_item(page):
    found = page.active()
    return None if found is None else (found.tag, found.attrs.get("data-item"), found.attrs.get("id"))


def assert_resting(page):
    assert pane_text(page) == PANE_REST
    assert pinned_key(page) is None
    assert hot(page) == [] and lit(page) == [] and not tracing(page)
    assert "pinned" not in sheet_classes(page)


def test_unpin_click_restores_resting_line(node, tmp_path):
    with opened(tmp_path) as page:
        page.click(box(A))
        assert "pinned" in sheet_classes(page) and hot(page) and lit(page) and tracing(page)
        page.click(UNPIN)
        assert_resting(page)


@pytest.mark.parametrize("focus", [None, bar(A), "#g-lanes", "#pane"])
def test_escape_unpins_and_focus_stays(node, tmp_path, focus):
    with opened(tmp_path) as page:
        page.click(box(A))
        if focus is not None:
            page.focus(focus)
        assert pinned_key(page) == A
        before = active_item(page)
        page.key("Escape")
        assert_resting(page)
        assert active_item(page) == before


@pytest.mark.parametrize("how", ["escape", "click"])
def test_unpin_from_pane_returns_focus(node, tmp_path, how):
    with opened(tmp_path) as page:
        page.click(box(A))
        page.focus(UNPIN)
        if how == "escape":
            page.key("Escape")
        else:
            page.click(UNPIN)
        assert active_item(page) == ("g", A, page.query(box(A))[0].attrs["id"])
        assert pinned_key(page) is None and hot(page) == []
        assert status(page) == UNPINNED


def test_unpin_focus_prefers_same_view(node, tmp_path):
    with opened(tmp_path) as page:
        assert page.query(box(P)) and bars_of(page, P)
        page.drive("expand", "all")
        assert len(bars_of(page, P)) == 2
        page.click(bar(P, 1))
        page.drive("expand", "none")
        page.focus(UNPIN)
        page.key("Escape")
        assert active_item(page)[:2] == ("rect", P)


DROP = "\n".join([
    '<button data-control="drop" data-value="now">drop</button>',
    "<script>",
    'document.querySelector(\'[data-control="drop"]\').addEventListener("click", function () {',
    '  const key = document.querySelector("#pane .pin .mono").textContent;',
    '  for (const el of document.querySelectorAll("[data-item]")) {',
    '    if (el.getAttribute("data-item") === key) el.remove();',
    "  }",
    "});",
    "</script>",
])


def test_unpin_focus_falls_back_to_pane(node, tmp_path):
    page_text = page_for()
    assert page_text.count("</body>") == 1
    with opened(tmp_path, page_text.replace("</body>", DROP + "\n</body>")) as page:
        page.click(bar(S))
        page.focus(UNPIN)
        page.drive("drop", "now")
        assert bars_of(page, S) == []
        page.key("Escape")
        assert active_item(page) == ("aside", None, "pane")
        assert pinned_key(page) is None


def test_escape_with_nothing_pinned_writes_nothing(node, tmp_path):
    with opened(tmp_path) as page:
        page.key("Escape")
        assert status(page) == ""
        page.click(box(A))
        page.click(UNPIN)
        assert status(page) == UNPINNED
        page.key("Escape")
        assert status(page) == UNPINNED


def test_same_key_pin_updates_return_target(node, tmp_path):
    with opened(tmp_path) as page:
        page.click(box(P))
        said = status(page)
        page.click(bar(P))
        assert status(page) == said
        page.focus(UNPIN)
        page.key("Escape")
        assert active_item(page)[:2] == ("rect", P)


# --- the rest timer (#80): every negative leg has a positive control on the same page --------


def dot(key):
    return f'circle.pmark[data-item="{key}"]'


@pytest.mark.verifies("gantry:FR-28")
def test_touch_never_rests(node, tmp_path):
    with opened(tmp_path) as page:
        page.pointer("pointerover", bar(A), "touch")
        page.advance(1.0)
        assert pinned_key(page) is None
        page.pointer("pointerover", bar(B), "mouse")
        page.advance(1.0)
        assert pinned_key(page) == B
        page.click(bar(A))
        assert pinned_key(page) == A


@pytest.mark.verifies("gantry:FR-28")
@pytest.mark.parametrize("kind", ["mouse", "pen"])
def test_rest_pins_at_300_ms(node, tmp_path, kind):
    with opened(tmp_path) as page:
        page.pointer("pointerover", bar(A), kind)
        page.advance(0.299)
        assert pinned_key(page) is None
        page.advance(0.001)
        assert pinned_key(page) == A
        before = (pane_text(page), hot(page))
        page.pointer("pointerout", bar(A), kind)
        assert (pane_text(page), hot(page)) == before


@pytest.mark.verifies("gantry:FR-28")
def test_crossing_keeps_pin(node, tmp_path):
    with opened(tmp_path) as page:
        page.click(box(A))
        for key in (B, S):
            page.pointer("pointerover", bar(key))
            page.advance(0.1)
            page.pointer("pointerout", bar(key))
        page.advance(1.0)
        assert pinned_key(page) == A
        assert A in lit(page) and set(hot(page)) == {A}
        page.pointer("pointerover", bar(B))
        page.advance(0.3)
        assert pinned_key(page) == B


def test_moving_onto_priority_dot_keeps_rest(node, tmp_path):
    with opened(tmp_path) as page:
        assert page.query(dot(P))
        page.pointer("pointerover", bar(P))
        page.advance(0.2)
        page.pointer("pointerout", bar(P), related=dot(P))
        page.pointer("pointerover", dot(P), related=bar(P))
        page.advance(0.1)
        assert pinned_key(page) == P


def test_moving_within_one_box_keeps_rest(node, tmp_path):
    nid, frame = box(P) + " text.nid", box(P) + " rect.box"
    with opened(tmp_path) as page:
        page.pointer("pointerover", nid)
        page.advance(0.2)
        page.pointer("pointerout", nid, related=frame)
        page.pointer("pointerover", frame, related=nid)
        page.advance(0.1)
        assert pinned_key(page) == P


def test_refocus_after_rest_keeps_rest_pin(node, tmp_path):
    with opened(tmp_path) as page:
        page.focus(bar(A))
        assert pinned_key(page) == A
        page.pointer("pointerover", box(B))
        page.advance(0.3)
        assert pinned_key(page) == B
        page.focus_event("focusout", bar(A))
        page.focus_event("focusin", bar(A))
        assert pinned_key(page) == B
        page.focus("#g-lanes")
        page.focus(bar(A))
        assert pinned_key(page) == A


def test_escape_cancels_pending_rest(node, tmp_path):
    with opened(tmp_path) as page:
        page.pointer("pointerover", bar(A))
        page.advance(0.1)
        page.key("Escape")
        page.advance(1.0)
        assert pinned_key(page) is None
        page.pointer("pointerover", bar(A))
        page.advance(0.3)
        assert pinned_key(page) == A


def test_redraw_cancels_rest_on_detached_item(node, tmp_path):
    with opened(tmp_path) as page:
        page.pointer("pointerover", bar(A))
        page.advance(0.1)
        # The redraw replaces the bar, so no pointerout from it will come.
        page.drive("group", "lane")
        page.advance(1.0)
        assert pinned_key(page) is None
        page.pointer("pointerover", bar(A))
        page.advance(0.3)
        assert pinned_key(page) == A


def test_pin_moves_focus_from_old_unpin_to_new(node, tmp_path):
    with opened(tmp_path) as page:
        page.click(bar(A))
        page.focus(UNPIN)
        page.pointer("pointerover", bar(B))
        page.advance(0.3)
        assert pinned_key(page) == B
        found = page.active()
        assert found is not None and found.attrs.get("data-control") == "unpin"


@pytest.mark.parametrize("how", ["click", "focus"])
def test_other_pins_cancel_pending_rest(node, tmp_path, how):
    with opened(tmp_path) as page:
        page.pointer("pointerover", bar(A))
        page.advance(0.1)
        if how == "click":
            page.click(box(B))
        else:
            page.focus(bar(B))
        assert pinned_key(page) == B
        page.advance(1.0)
        assert pinned_key(page) == B
        page.pointer("pointerover", bar(S))
        page.advance(1.0)
        assert pinned_key(page) == S


def test_chip_is_not_its_leaf(node, sample_page):
    path, _, _ = sample_page
    leaf, req = "Issue-8", "lighthouse:SR-1"
    chip, frame = f'{box(leaf)} g.chip[data-req="{req}"]', box(leaf) + " rect.box"
    with open_page(path, clock=T0) as page:
        page.chip(leaf, req, "focus")
        assert pinned_key(page) is None
        page.pointer("pointerover", frame)
        page.pointer("pointerout", frame, related=chip)
        page.pointer("pointerover", chip, related=frame)
        page.advance(1.0)
        assert pinned_key(page) is None
        page.pointer("pointerover", frame, related=chip)
        page.advance(1.0)
        assert pinned_key(page) == leaf


def test_without_clock_items_need_no_timer(node, tmp_path):
    with opened(tmp_path, clock=None) as page:
        page.drive("schedule-detail", A)
        assert pinned_key(page) == A
        with pytest.raises(PageScriptError, match="runs no timer: setTimeout"):
            page.pointer("pointerover", bar(B))


# --- page safety on every sample, and QA-4 ----------------------------------------------


@pytest.mark.verifies("gantry:QA-5")
def test_every_sample_page_pane_safe_under_harness(node, tmp_path, real_sample_document):
    checked = 0
    for site in sorted(READABLE):
        _, page_text = inputs_page(site)
        assert len(find(tree(page_text), "aside")) == 1, site
        assert_page_safe(page_text, [])
        with open_page(write(tmp_path, page_text, name=f"{site}.html")) as page:
            assert page.planted_nodes([]).violations == [], site
            page.click("rect.seg")
            assert page.query(UNPIN), site
            assert page.planted_nodes([]).violations == [], site
        checked += 1
    assert checked >= 1


@pytest.mark.verifies("gantry:QA-4")
def test_pane_page_byte_identical():
    work, again = page_for(), page_for()
    assert work == again
    assert "<aside" in work and 'id="pin-status"' in work
    empty, again = page_for("empty"), page_for("empty")
    assert empty == again
    assert "<aside" not in empty and 'id="pin-status"' not in empty


# est_json.md's leaves (#13) and the Hours line each shows: the range, then the provenance label.
HOURS_LINES = {
    "Issue-2": "Hours: 3 (from its est: value) · confirmed estimate",
    "Issue-4": "Hours: 3 (from its est: range 2 to 4) · set by the operator",
    "Issue-11": "Hours: 12 (from its est: range 8 to 16) · derived from history",
    "Issue-6": "Hours: 6 (unestimated: the default unit)",
    "Issue-7": "Hours: 6 (unestimated: the default unit)",
    "Issue-9": "Hours: 6 (unestimated: the default unit) · Not in the hours: 5 pt",
}


@pytest.mark.verifies("gantry:FR-5", "gantry:FR-7")
def test_hours_line_names_provenance(node, tmp_path):
    from test_worksite_page import inputs_for, page_with

    inputs = inputs_for(tmp_path / "ej", hp.fixture_site("est_json"))
    with opened(tmp_path, page_with(inputs)) as page:
        for key, wanted in HOURS_LINES.items():
            page.drive("schedule-detail", key)
            hours = [e.text for e in page.query("#pane div") if e.text.startswith("Hours:")]
            assert hours == [wanted], key
