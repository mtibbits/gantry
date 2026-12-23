"""A `#leaf-<key>` link to a worksite page (#110): it pins the open leaf it names, and shows it.

Each page is served, so its URL can carry a fragment. jsdom does no layout
and has no scrollIntoView: the tests read which element the script asked to
scroll. Where that leaves a page is checked in browsers, not here.
"""

import re

import pytest

from gantry.links import leaf_anchor
from gantry.model import SiteData
from gantry.views.worksite import PANE_REST, PINNED, UNPINNED
from page_script.harness import open_url
from test_leaf_pane import (
    BREAKPOINT,
    UNPIN,
    bars_of,
    blocks,
    box,
    css_text,
    finished_only_page,
    media,
    pane_text,
    pinned_key,
    rule,
    status,
)
from test_page_harness_time import served  # noqa: F401  (a fixture)
from test_samples import ROOT
from sample_roles import READABLE
from test_worksite_page import _doc_section, _leaf, inputs_page, page_for, write
from test_worksite_page import sample_page as site_page
from test_worksite_print import collapsed

# What the script asks of the browser: the middle of the window, and sideways only as far as needed.
HOW = {"block": "center", "inline": "nearest"}


def opened(served, fragment="", page=None, go=(), record_scrolls=True):  # noqa: F811  (the fixture's value)
    """The page, served and opened at `fragment`; `go` names fragments its added buttons change to."""
    text = page_for() if page is None else page
    if go:
        buttons = "".join(f'<button type="button" data-control="go" data-value="{f}">go</button>' for f in go)
        script = ('document.addEventListener("click", (e) => { if (e.target.getAttribute("data-control") === "go")'
                  ' location.hash = e.target.getAttribute("data-value"); });')
        assert text.count("</body>") == 1
        text = text.replace("</body>", f"{buttons}<script>{script}</script></body>")
    write(served.folder, text)
    return open_url(served.url("page.html") + fragment, record_scrolls=record_scrolls)


# --- a network leaf ----------------------------------------------------------------------


@pytest.mark.verifies("gantry:FR-28")
@pytest.mark.parametrize("build, key, compact", [
    (lambda: site_page("harbor"), "Issue-7", False),
    (page_for, "Issue-2", False),
    # At this unit the rolling wave shrinks the leaf to a circle.
    (lambda: page_for(unit=24), "Issue-13", True),
], ids=["sample_box", "box", "circle"])
def test_network_link_pins_and_scrolls_only_its_shape(node, served, build, key, compact):  # noqa: F811
    with opened(served, f"#leaf-{key}", build()) as page:
        assert ("compact" in page.query(box(key))[0].classes) == compact
        assert pane_text(page).startswith(f"{PINNED} {key}")
        (shape,) = page.query(box(key) + (" .dot-form .dot" if compact else " .full-form .box"))
        (scroll,) = page.scrolls()
        assert (scroll.element, scroll.connected, scroll.options) == (shape, True, HOW)
        assert page.active() is None


def test_css_hides_the_shape_the_script_does_not_scroll():
    top = blocks(css_text())
    for hidden in (".net.mode-wave .node.compact .full-form", ".net:not(.mode-wave) .dot-form"):
        assert rule(top, hidden) == {"display": "none"}


def test_network_link_scrolls_the_box_when_every_leaf_is_a_box(node, served):  # noqa: F811
    with opened(served, page=page_for(unit=24), go=["#leaf-Issue-13"]) as page:
        page.drive("zoom", "all")
        page.drive("go", "#leaf-Issue-13")
        assert "compact" in page.query(box("Issue-13"))[0].classes
        assert [s.element for s in page.scrolls()] == page.query(box("Issue-13") + " .full-form .box")


def test_network_link_without_the_scroll_api(node, served):  # noqa: F811
    with opened(served, "#leaf-Issue-2", record_scrolls=False) as page:
        assert pinned_key(page) == "Issue-2"


def test_hashchange_moves_the_pin(node, served):  # noqa: F811
    # The focus here is what the script leaves; a browser moves it itself on a fragment change.
    with opened(served, "#leaf-Issue-2", go=["#leaf-Issue-11"]) as page:
        assert pinned_key(page) == "Issue-2"
        page.focus("#g-lanes")
        page.drive("go", "#leaf-Issue-11")
        assert pinned_key(page) == "Issue-11"
        assert status(page).startswith("Issue-11: ")
        assert page.scrolls()[-1].element == page.query(box("Issue-11") + " .full-form .box")[0]
        assert page.active().attrs["id"] == "g-lanes"


def test_unpin_after_a_link(node, served):  # noqa: F811
    with opened(served, "#leaf-Issue-2", go=["#leaf-Issue-2", "#leaf-Issue-11"]) as page:
        page.click(UNPIN)
        assert (pinned_key(page), status(page)) == (None, UNPINNED)
        # The fragment the URL already has: no hashchange, so no pin.
        page.drive("go", "#leaf-Issue-2")
        assert pinned_key(page) is None
        page.drive("go", "#leaf-Issue-11")
        assert pinned_key(page) == "Issue-11"
        page.key("Escape")
        assert (pinned_key(page), status(page)) == (None, UNPINNED)


# --- a leaf only the schedule shows ------------------------------------------------------


def epics(page):
    """Each epic row's lane and whether it is open."""
    return {e.attrs["data-lane"]: e.attrs["aria-expanded"] == "true" for e in page.query(".g-toggle")}


def assert_scrolled_to_own_row(page, key):
    """One scroll, to the leaf's bar in its own row: the second, below the one in the epic's band."""
    band, own = bars_of(page, key)
    assert float(own.attrs["y"]) > float(band.attrs["y"])
    (scroll,) = page.scrolls()
    assert (scroll.element, scroll.connected, scroll.options) == (own, True, HOW)


@pytest.mark.verifies("gantry:FR-28")
@pytest.mark.parametrize("key, dot", [("Issue-8", False), ("Issue-13", True)], ids=["plain", "priority_dot"])
def test_schedule_link_opens_the_epic_and_scrolls_its_own_bar(node, served, key, dot):  # noqa: F811
    with opened(served, f"#leaf-{key}", site_page("harbor")) as page:
        assert page.query(box(key)) == []
        # A priority dot carries the leaf's key too, and is drawn after its bar.
        assert bool(page.query(f'.pmark[data-item="{key}"]')) == dot
        (lane,) = {e.attrs["data-lane"] for e in bars_of(page, key)}
        assert len(epics(page)) > 1
        assert [li for li, is_open in epics(page).items() if is_open] == [lane]
        assert pinned_key(page) == key
        assert_scrolled_to_own_row(page, key)
        assert page.active() is None


def test_schedule_link_on_hashchange_keeps_an_open_epic_open(node, served):  # noqa: F811
    with opened(served, go=["#leaf-Issue-20"]) as page:
        page.drive("expand", "all")
        page.drive("go", "#leaf-Issue-20")
        assert epics(page) and all(epics(page).values())
        assert pinned_key(page) == "Issue-20"
        assert_scrolled_to_own_row(page, "Issue-20")


@pytest.mark.parametrize("key", ["Issue-8", "Issue-13"])
def test_schedule_link_grouped_by_lane(node, served, key):  # noqa: F811
    with opened(served, page=site_page("harbor"), go=[f"#leaf-{key}"]) as page:
        page.drive("group", "lane")
        page.drive("go", f"#leaf-{key}")
        assert page.query(".g-toggle") == []
        assert pinned_key(page) == key
        assert [s.element for s in page.scrolls()] == bars_of(page, key)
        page.drive("group", "epic")
        assert epics(page) and not any(epics(page).values())


def test_schedule_link_without_the_scroll_api(node, served):  # noqa: F811
    with opened(served, "#leaf-Issue-20", record_scrolls=False) as page:
        assert pinned_key(page) == "Issue-20"
        assert any(epics(page).values())


# --- when it pins and scrolls ------------------------------------------------------------


def with_script(script):
    text = page_for()
    assert text.count("</body>") == 1
    return text.replace("</body>", f"<script>{script}</script></body>")


@pytest.mark.parametrize("key", ["Issue-2", "Issue-20"], ids=["network", "schedule"])
def test_link_waits_for_the_load_event(node, served, key):  # noqa: F811
    # A scroll made before it loses to the browser's own scroll to the anchor, which jsdom does not make.
    # The probe comes after the page's script, and on window, where the event arrives last.
    probe = ('window.addEventListener("DOMContentLoaded", () => document.body.setAttribute('
             '"data-early", String(document.querySelector("#pane .pin") !== null)));')
    with opened(served, f"#leaf-{key}", with_script(probe)) as page:
        assert page.query("body")[0].attrs["data-early"] == "false"
        assert pinned_key(page) == key


@pytest.mark.parametrize("key", ["Issue-2", "Issue-20"], ids=["network", "schedule"])
def test_link_pins_before_it_scrolls(node, served, key):  # noqa: F811
    # Below 900 px the pin shows the bottom bar, and only then does the scroll padding keep clear of it.
    probe = ('const real = Element.prototype.scrollIntoView; Element.prototype.scrollIntoView = function (how) {'
             ' document.body.setAttribute("data-pinned", String(document.querySelector(".sheet.pinned") !== null));'
             ' return real.call(this, how); };')
    with opened(served, f"#leaf-{key}", with_script(probe)) as page:
        assert page.query("body")[0].attrs["data-pinned"] == "true"
        assert len(page.scrolls()) == 1


# --- the encoding, and page safety -------------------------------------------------------

# Keys gantry/links.py percent-encodes, or that a careless lookup or decode would misread.
KEYS = ["a b<c>&\u00e9", "50%", "a%20b", "__proto__", "x!'()*~", "n 1", "n%2"]


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("key", KEYS)
def test_link_decodes_what_links_py_encodes(node, served, key):  # noqa: F811
    leaves = tuple(_leaf(k, k, str(n), "Plain", None, n) for n, k in enumerate(KEYS, start=1))
    text = page_for(data=SiteData(leaves, (), (("n 1", "n%2"),), (), (), schema_models=True))
    with opened(served, "#" + leaf_anchor(key), text) as page:
        assert {e.attrs["data-item"] for e in page.query("g.node")} == {"n 1", "n%2"}
        assert pinned_key(page) == key
        assert len(page.scrolls()) == 1
        assert page.planted_nodes([]).violations == []


@pytest.mark.verifies("gantry:QA-5")
def test_links_are_page_safe_on_every_sample(node, served, real_sample_document):  # noqa: F811
    seen = set()
    for site in sorted(READABLE):
        _, text = inputs_page(site)
        with opened(served, page=text) as page:
            net = [e.attrs["data-item"] for e in page.query("g.node")]
            only = [e.attrs["data-item"] for e in page.query("rect.seg") if e.attrs["data-item"] not in net]
        for kind, keys in (("network", net), ("schedule", only)):
            if not keys:
                continue
            with opened(served, "#" + leaf_anchor(keys[0]), text) as page:
                assert pinned_key(page) == keys[0], site
                assert page.planted_nodes([]).violations == [], site
            seen.add((site, kind))
    assert {site for site, _ in seen} == READABLE
    assert {kind for _, kind in seen} == {"network", "schedule"}


# --- a fragment that names no open leaf --------------------------------------------------


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("build, fragment, good", [
    (page_for, "#leaf-Issue-6", "Issue-2"),
    (lambda: page_for("cycle"), "#leaf-Issue-1", "Issue-4"),
    (page_for, "#leaf-nope", "Issue-2"),
    (page_for, "#leaf-%3Cb%3E", "Issue-2"),
    (page_for, "#leaf-__proto__", "Issue-2"),
    (page_for, "#leaf-%", "Issue-2"),
    (page_for, "#leaf-%E0%A4%A", "Issue-2"),
    (page_for, "#leaf-", "Issue-2"),
    (page_for, "#other", "Issue-2"),
    (finished_only_page, "#leaf-Issue-1", None),
], ids=["finished", "held_out", "unknown", "markup", "proto", "bare_percent", "cut_utf8", "no_key", "other", "no_work"])
def test_fragment_naming_no_open_leaf_changes_nothing(node, served, build, fragment, good):  # noqa: F811
    text = build()
    go = [f"#leaf-{good}"] if good else ()
    with opened(served, page=text, go=go) as page:
        plain = page.query("*")
    with opened(served, fragment, text, go) as page:
        assert page.query("*") == plain
        assert page.scrolls() == []
        if good is None:
            assert page.query("#pane") == []
            return
        assert pane_text(page) == PANE_REST
        # The page does follow a link, so the lines above are not a missing handler.
        page.drive("go", go[0])
        assert pinned_key(page) == good


@pytest.mark.parametrize("fragment", ["#leaf-%", "#leaf-Issue-6"], ids=["malformed", "finished"])
def test_hashchange_naming_no_open_leaf_keeps_the_pin(node, served, fragment):  # noqa: F811
    with opened(served, "#leaf-Issue-2", go=[fragment]) as page:
        before = page.scrolls()
        page.drive("go", fragment)
        assert pinned_key(page) == "Issue-2"
        assert page.scrolls() == before and len(before) == 1


# --- clear of the bottom bar -------------------------------------------------------------


def px(value):
    found = re.fullmatch(r"(\d+)px", value)
    assert found, value
    return int(found[1])


def test_scroll_padding_clears_the_bottom_bar():
    # The bar's box is its max-height plus .detail's vertical padding and borders: no
    # border-box is set. A scrolled item is centred above all of it while a leaf is pinned.
    css = css_text()
    top, narrow = blocks(css), media(css, BREAKPOINT)
    assert "border-box" not in css
    detail = rule(top, ".detail")
    extra = 2 * px(detail["padding"].split()[0]) + 2 * px(detail["border"].split()[0])
    height = rule(narrow, ".pane")["max-height"]
    assert rule(narrow, ":root:has(.sheet.pinned)") == {"scroll-padding-bottom": f"calc({height} + {extra}px)"}
    assert css.count("scroll-padding") == 1


# --- the doc -----------------------------------------------------------------------------


def test_doc_states_what_a_fragment_does():
    text = (ROOT / "docs" / "worksite-page.md").read_bytes().decode("utf-8")
    links, pane = (collapsed(_doc_section(text, title))
                   for title in ("\n### Anchors and links\n", "\n### The leaf details pane\n"))
    for words in ("`hashchange`", "(#the-leaf-details-pane)", "grouped by lane", "its box or its circle"):
        assert words in links, words
    pins = re.search(r"- \*\*What pins\.\*\*(.*?)- \*\*Unpinning", pane)
    assert "(#anchors-and-links)" in pins[1]
