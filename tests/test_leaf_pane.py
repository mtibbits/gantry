"""The worksite page's docked leaf details pane (#80).

The static tests read the rendered page and the template's CSS; the harness
tests drive the page's script under jsdom.
"""

import json
import re

import helpers_portfolio as hp
from gantry.views.worksite import PANE_LABEL, PANE_REST
from test_samples import ROOT
from test_worksite_page import ancestors, find, page_for, text_of, tree

TEMPLATE = ROOT / "gantry" / "templates" / "worksite.html"
RULES = json.loads((ROOT / "tests" / "page_script" / "page_rules.json").read_bytes())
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
    (status,) = [i for i, el in enumerate(t.elements) if el["attrs"].get("id") == "pin-status"]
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


def test_pane_css_breakpoint_and_sizes():
    css = css_text()
    top = blocks(css)
    docked = rule(top, ".sheet.docked")
    assert "320px" in docked["grid-template-columns"]
    assert docked["gap"] == "24px"
    pane = rule(top, ".pane")
    assert pane["position"] == "sticky"
    assert pane["overflow-y"] == "auto"
    narrow = media(css, BREAKPOINT)
    bar = rule(narrow, ".pane")
    assert bar["position"] == "fixed"
    assert bar["bottom"] == "0"
    assert bar["max-height"] == "45vh"
    assert rule(narrow, ".sheet.pinned")["padding-bottom"] == "45vh"
    assert rule(narrow, ".sheet:not(.pinned) .pane")["display"] == "none"
    assert "viewport-fit" not in TEMPLATE.read_bytes().decode("utf-8")
    pane_rules = [body for prelude, body in top + narrow if is_pane_rule(prelude)]
    assert len(pane_rules) >= 5
    assert not any("env(" in body for body in pane_rules)


def test_hot_bar_wins_over_selection_keeps_dash():
    top = blocks(css_text())
    hot = rule(top, ".seg.hot")
    assert "stroke-dasharray" not in hot
    assert hot["stroke"] == "var(--cross)"
    at = [i for i, (prelude, _) in enumerate(top) if ".seg.hot" in selectors(prelude)][0]
    req = [i for i, (prelude, _) in enumerate(top) if any(s.startswith(".seg.req-") for s in selectors(prelude))]
    assert req
    assert at > max(req)
    (fade,) = [s for prelude, _ in top for s in selectors(prelude) if s.startswith("#gantt.selecting .seg:not(")]
    assert ":not(.hot)" in fade


def test_page_rules_allow_aside():
    assert "aside" in RULES["allowed_tags"]
