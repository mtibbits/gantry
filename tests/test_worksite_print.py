"""How a worksite page prints (#208, docs/worksite-page.md#printing).

The print rules are CSS text: jsdom does no layout, so these tests pin the
rules and the fixtures the printed evidence is made from, and the evidence
itself is a browser print (tools/print_pages.mjs).
"""

import re
from pathlib import Path

import helpers_portfolio as hp
from gantry.views.week import render_week
from gantry.views.worksite import NO_OPEN, render_page
from page_safety import assert_no_external_resources, assert_page_safe
from test_leaf_pane import blocks, css_text, decls, rule, selectors
from test_week_page import STAMP, make_plan, make_result
from test_worksite_page import page_for

TEMPLATES = Path(__file__).resolve().parent.parent / "gantry" / "templates"
PRINT = "@media print"

NET_SVG = re.compile(r'<svg class="net\b[^"]*"[^>]*?\bwidth="(\d+)"[^>]*?\bheight="(\d+)"')


def net_size(page):
    """The network figure's width and height attributes, in px."""
    (size,) = NET_SVG.findall(page)
    return tuple(int(v) for v in size)


def test_print_fixtures_meet_evidence_sizes():
    """The two evidence fixtures: a network wider than 2,000 px and one taller than 5,000 px."""
    pages = {name: render_page(name, hp.fixture_site(name), default_unit_hours=6)
             for name in ("print_wide", "print_tall")}
    assert net_size(pages["print_wide"])[0] == 3612
    assert net_size(pages["print_tall"]) == (2082, 5268)
    for page in pages.values():
        assert_page_safe(page, [])


# --- the print rules (worksite.html's @media print block) ---------------------------------


def strip_comments(css):
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def page_size_rules(css):
    """Every @page block body, at any nesting, holding a declaration whose property is exactly `size`."""
    css = strip_comments(css)
    out = []
    for prelude, body in blocks(css):
        if prelude.startswith("@page"):
            props = [part.split(":", 1)[0].strip().lower() for part in re.split(r"[;{}]", body) if ":" in part]
            if "size" in props:
                out.append(body)
        elif prelude.startswith("@"):
            out += page_size_rules(body)
    return out


def print_rules():
    (body,) = [b for p, b in blocks(css_text()) if p == PRINT]
    return blocks(body)


def test_page_size_rule_detector_controls():
    for planted in ("@page { size: letter landscape }", "@page :first { margin: 0; size: A4 }",
                    "@media print { @page { size: auto } }"):
        assert page_size_rules(planted), planted
    for clean in ("@page { margin: 1cm }", "@page { margin: 1cm; @top-center { font-size: 9pt } }",
                  ".x { font-size: 2px }", "/* @page { size: a4 } */"):
        assert page_size_rules(clean) == [], clean


def test_no_template_sets_page_size():
    """No @page size anywhere: Chrome hides its Layout choice while a page sets one."""
    files = sorted(p for p in TEMPLATES.rglob("*") if p.suffix in (".html", ".css"))
    names = {p.name for p in files}
    assert len(files) >= 7 and {"worksite.html", "leaf_colours.css"} <= names, names
    for path in files:
        assert page_size_rules(path.read_bytes().decode("utf-8")) == [], path.name


def test_print_rules_for_plates():
    rules = print_rules()
    plate = rule(rules, ".plate")
    assert (plate["overflow"], plate["border"], plate["padding-bottom"]) == ("visible", "0", "12px")
    svg = rule(rules, ".plate > svg")
    assert (svg["max-width"], svg["height"]) == ("100%", "auto") and "width" not in svg
    block = rule(rules, ".wrap")
    assert block == {"display": "block"}
    (prelude,) = [p for p, _ in rules if ".wrap" in selectors(p)]
    assert {".sheet.docked", ".wrap", ".work:not(.gone)", ".work > section", ".work figure"} <= set(selectors(prelude))
    assert not [p for p, _ in rules if ".work" in selectors(p)]


def test_print_keeps_a_status_page_hidden():
    page = render_page("alpha", hp.site(hp.node("Done", glyph="x", issue="Issue-1")), default_unit_hours=6)
    assert NO_OPEN in page and 'class="work gone"' in page
    rules = print_rules()
    assert rule(rules, ".work:not(.gone)")["display"] == "block"
    assert rule(rules, ".work figure > * + *")["margin-top"] == "0"
    assert rule(rules, ".sheet.pinned")["padding-bottom"] == "0"


def test_print_hides_screen_controls_only():
    rules = print_rules()
    hidden = {s for p, b in rules if decls(b).get("display") == "none" for s in selectors(p)}
    assert hidden == {".pane", ".controls", ".req-more", ".req-tests-more"}
    for kept in (".detail", "#detail", ".legend", "figcaption", ".req-row"):
        assert kept not in hidden


def test_print_keeps_backgrounds_that_carry_meaning():
    rules = print_rules()
    for selector in (".sw", ".req.req-on > .req-row"):
        got = rule(rules, selector)
        assert got["print-color-adjust"] == got["-webkit-print-color-adjust"] == "exact", selector


def test_print_rules_inline_and_page_safe():
    for page in (page_for(), render_page("lighthouse", hp.sample_site("lighthouse"), default_unit_hours=6)):
        assert page.count("<style") == 1 and "<style>" in page
        style = page.split("<style>", 1)[1].split("</style>", 1)[0]
        assert "@media print {" in style
        assert_page_safe(page, [])
        assert_no_external_resources(page)
    assert_no_external_resources(render_week(make_plan(), make_result(), STAMP))


def test_screen_rules_unchanged():
    css = css_text()
    top = [(p, b) for p, b in blocks(css) if not p.startswith("@")]
    plate = rule(top, ".plate")
    assert plate["overflow-x"] == "auto" and plate["border"] == "1px solid var(--rule)"
    for selector in (".wrap", ".work", "section", "figure", ".sheet.docked"):
        found = [decls(b) for p, b in top if selector in selectors(p) and "display" in decls(b)]
        assert found and found[0]["display"] == "grid", selector
    assert sum(p == PRINT for p, _ in blocks(css)) == 1
    assert not [p for p, b in top if "print-color-adjust" in decls(b)]


# --- the light palette in print (dark colours on screen only) ------------------------------

SCREEN_DARK = "@media screen and (prefers-color-scheme: dark)"


def test_print_palette_is_light():
    """The dark blocks the worksite and week pages use are scoped to screen, so print sees only light values."""
    files = {name: strip_comments((TEMPLATES / name).read_bytes().decode("utf-8"))
             for name in ("worksite.html", "leaf_colours.css", "week.html")}
    assert set(files) == {"worksite.html", "leaf_colours.css", "week.html"}
    for name, css in files.items():
        assert css.count("prefers-color-scheme: dark") == 1, name
        assert SCREEN_DARK + " {" in css, name
        preludes = re.findall(r"@media([^{]*)\{", css)
        assert all("screen and" in p for p in preludes if "prefers-color-scheme" in p), name
    pages = {"worksite": page_for(), "week": render_week(make_plan(), make_result(), STAMP)}
    for name, page in pages.items():
        style = page.split("<style>", 1)[1].split("</style>", 1)[0]
        at = [m.start() for m in re.finditer(re.escape("prefers-color-scheme: dark"), style)]
        assert len(at) == 2, name
        assert all(style[:i].endswith("@media screen and (") for i in at), name
    (body,) = [b for p, b in blocks(css_text()) if p == PRINT]
    assert not re.search(r"(^|[;{\s])--[\w-]+\s*:", body)


# --- the docs ------------------------------------------------------------------------------

DOC = Path(__file__).resolve().parent.parent / "docs" / "worksite-page.md"

# Each fact by a phrase at its start and one at its end (a partial join would pass on one).
PRINTING_FACTS = [
    ("Gantry sets no page size", "while Chrome hides the Layout choice for a page that sets a size"),
    ("A figure wider than the paper scales to its width", "a narrower one keeps its size"),
    ("A tall figure continues on the next page", "no page is left blank"),
    ("The page prints its current state", "the schedule's grouping and its expanded epics"),
    ("The mode buttons, the schedule controls,", "the requirements' more toggles are hidden"),
    ("The `#detail` box, the legends and the captions", "stay"),
    ("The page prints in its light palette even when the device is in dark mode",
     "The week view prints light the same way"),
    ("In Chrome 160 on letter paper with 0.4 in margins",
     "about 27% of screen size in landscape and 20% in portrait"),
    ("`python3 tools/print_fixture_pages.py --out DIR`", "the `print_wide` and `print_tall` fixture pages"),
    ("`node tools/print_pages.mjs --chrome PATH --out DIR", "`DIR/print-summary.tsv`"),
]


def collapsed(text):
    return " ".join(text.split())


def test_docs_say_how_the_page_prints():
    from helpers_docs import markdown_text
    text = markdown_text(DOC)
    page = text.split("\n## The page\n", 1)[1].split("\n## ", 1)[0]
    assert "\n### Printing\n" in page
    assert page.index("\n### Printing\n") < page.index("\n### The build stamp and sample mode\n")
    section = collapsed(page.split("\n### Printing\n", 1)[1].split("\n### ", 1)[0])
    for start, end in PRINTING_FACTS:
        assert start in section, start
        assert end in section[section.index(start):], (start, end)
    assert "3,612 px" in section
    pane = collapsed(page.split("\n### The leaf details pane\n", 1)[1].split("\n### ", 1)[0])
    assert "In print the pane is hidden." in pane
    whole = collapsed(text)
    assert "each of the 20 projects" in whole and "the 20 fixture snapshots" in whole
    assert "`print_wide` and `print_tall` (#208:" in whole
