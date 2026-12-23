"""The page-script harness's event operations (#80): click, pointer, focus, blur,
focus_event, active and key_at.

Each test page logs the events it sees into #log, so a test reads what the
page saw, in order. U1, U2 and U4 in #80's plan are jsdom behaviors the leaf
details pane rests on; the tests named for them are their probes.
"""

import pytest

from page_script.harness import HarnessError, PageScriptError, open_page, open_url
from test_page_checkers import ext_page, write_page
from test_page_harness_time import T0, assert_unsent

BODY = "\n".join([
    "<style>@media (max-width: 899.98px) { #pane { display: none; } }</style>",
    '<svg id="net" width="40" height="20">',
    '<g id="a" tabindex="0" data-item="leaf-1"><rect id="ra" width="5" height="5"></rect></g>',
    '<rect id="b" tabindex="0" data-item="leaf-2" x="10" width="5" height="5"></rect>',
    "</svg>",
    '<button id="c" type="button">c</button>',
    '<button id="sf" type="button">script focus</button>',
    "<p>plain</p>",
    '<select id="s"><option>1</option></select>',
    '<aside id="pane" tabindex="-1">pane</aside>',
    '<ol id="log"></ol>',
])

SCRIPT = "\n".join([
    "let scripted = false;",
    'function nameOf(el) { return el === null ? "none" : (el.getAttribute("data-item") || el.id || el.localName); }',
    "function log(text) {",
    '  const li = document.createElement("li");',
    "  li.textContent = text;",
    '  document.getElementById("log").appendChild(li);',
    "}",
    'document.addEventListener("click", (e) => {',
    '  if (e.target.id === "sf") { scripted = true; try { document.getElementById("a").focus(); } finally { scripted = false; } return; }',
    '  log("click:" + nameOf(e.target));',
    "});",
    'for (const type of ["pointerover", "pointerout"]) {',
    '  document.addEventListener(type, (e) => log(type + ":" + e.pointerType + ":" + nameOf(e.relatedTarget)));',
    "}",
    'for (const type of ["focusin", "focusout"]) {',
    '  document.addEventListener(type, (e) => log(type + ":" + e.target.id + (scripted ? ":scripted" : "")));',
    "}",
    'document.addEventListener("keydown", (e) => log("keydown:" + e.key + ":" + e.target.id));',
])


def events_page(tmp_path):
    head = '<meta charset="utf-8">\n<title>events</title>'
    return write_page(tmp_path, ext_page(head, BODY + "\n<script>\n" + SCRIPT + "\n</script>"))


def logged(page):
    return [e.text for e in page.query("#log li")]


def test_click_reaches_svg_item(node, tmp_path):
    with open_page(events_page(tmp_path)) as page:
        page.click(("[data-item]", 1))
        assert logged(page) == ["click:leaf-2"]
        with pytest.raises(PageScriptError, match="has no match at index 5"):
            page.click(("[data-item]", 5))
        with pytest.raises(PageScriptError, match='"#nothing" has no match at index 0'):
            page.click("#nothing")


def test_pointer_carries_type_and_related(node, tmp_path):
    with open_page(events_page(tmp_path)) as page:
        page.pointer("pointerover", "#b", "pen", related="#a")
        page.pointer("pointerout", "#ra")
        assert logged(page) == ["pointerover:pen:leaf-1", "pointerout:mouse:none"]


def test_focus_and_blur_fire_focus_events(node, tmp_path):
    with open_page(events_page(tmp_path)) as page:
        page.focus("#a")
        page.focus("#b")
        page.blur("#b")
        assert logged(page) == ["focusin:a", "focusout:a", "focusin:b", "focusout:b"]
        assert page.active() is None
        # A page script's own focus() fires focusin inside the call.
        page.click("#sf")
        assert logged(page)[-1] == "focusin:a:scripted"
        assert page.active().attrs["id"] == "a"


def test_focus_refuses_unfocusable(node, tmp_path):
    with open_page(events_page(tmp_path)) as page:
        with pytest.raises(PageScriptError, match='focus: "p" cannot take focus'):
            page.focus("p")


def test_focus_event_moves_no_focus(node, tmp_path):
    with open_page(events_page(tmp_path)) as page:
        page.focus_event("focusin", "#a")
        page.focus_event("focusout", "#b", related="#c")
        assert logged(page) == ["focusin:a", "focusout:b"]
        assert page.active() is None


def test_active_reports_focused_element(node, tmp_path):
    with open_page(events_page(tmp_path)) as page:
        assert page.active() is None
        page.focus("select")
        found = page.active()
        assert found.tag == "select"
        assert found.attrs["id"] == "s"


def test_media_query_rule_ignored(node, tmp_path):
    # jsdom applies no width media query, so a pane hidden only below 900 px
    # still takes focus under the harness (#80 plan, U4).
    with open_page(events_page(tmp_path)) as page:
        page.focus("#pane")
        assert page.active().tag == "aside"


def test_key_at_moves_no_focus(node, tmp_path):
    with open_page(events_page(tmp_path)) as page:
        page.focus("#a")
        page.key_at("#b", "Escape")
        assert logged(page) == ["focusin:a", "keydown:Escape:b"]
        assert page.active().attrs["id"] == "a"


@pytest.mark.parametrize("call, error, pattern", [
    (lambda p: p.pointer("pointermove", "#a"), ValueError, "pointerover or pointerout"),
    (lambda p: p.pointer("pointerover", "#a", "finger"), ValueError, "mouse, pen or touch"),
    (lambda p: p.pointer("pointerover", "#a", related=3), TypeError, "selector string"),
    (lambda p: p.focus_event("focus", "#a"), ValueError, "focusin or focusout"),
    (lambda p: p.click(3), TypeError, "selector string"),
    (lambda p: p.click(("#a",)), TypeError, "selector string"),
    (lambda p: p.click(("#a", True)), TypeError, "selector string"),
    (lambda p: p.focus(("#a", -1)), ValueError, "must not be negative"),
    (lambda p: p.blur(None), TypeError, "selector string"),
    (lambda p: p.key_at("#a", 27), TypeError, "key name must be a string"),
])
def test_bad_arguments_send_nothing(node, tmp_path, monkeypatch, call, error, pattern):
    with open_page(events_page(tmp_path)) as page:
        assert_unsent(monkeypatch, page, lambda: call(page), error, pattern)


# --- the scroll recorder (#110) --------------------------------------------------------


def scrolls_page(tmp_path, script):
    head = '<meta charset="utf-8">\n<title>scrolls</title>'
    body = '<p id="a">one</p>\n<p id="b" class="x">two</p>\n<button id="go" type="button">go</button>'
    return write_page(tmp_path, ext_page(head, body + "\n<script>\n" + script + "\n</script>"))


BY_ID = "const $ = (id) => document.getElementById(id);\n"


def test_scrolls_records_element_and_options(node, tmp_path):
    # Encoded when the call is made: the page's later change to its own object is not seen.
    script = BY_ID + '\n'.join([
        'const how = { block: "center" };',
        '$("b").scrollIntoView(how);',
        'how.block = "end";',
        '$("go").addEventListener("click", () => $("a").scrollIntoView());',
    ])
    with open_page(scrolls_page(tmp_path, script), record_scrolls=True) as page:
        page.click("#go")
        first, second = page.scrolls()
        assert (first.element, first.connected, first.options) == (page.query("#b")[0], True, {"block": "center"})
        assert (second.element, second.connected, second.options) == (page.query("#a")[0], True, None)


def test_scrolls_marks_a_detached_element(node, tmp_path):
    script = BY_ID + '$("a").scrollIntoView(); $("a").remove(); $("b").scrollIntoView();'
    with open_page(scrolls_page(tmp_path, script), record_scrolls=True) as page:
        assert [(s.element.attrs["id"], s.connected) for s in page.scrolls()] == [("a", False), ("b", True)]


def test_scrolls_refuses_options_json_cannot_carry(node, tmp_path):
    script = BY_ID + '$("go").addEventListener("click", () => $("a").scrollIntoView({ block: () => 1 }));'
    with open_page(scrolls_page(tmp_path, script), record_scrolls=True) as page:
        with pytest.raises(PageScriptError, match="scrollIntoView: options.block: function"):
            page.click("#go")
        assert page.scrolls() == []


def test_scroll_api_absent_unless_recorded(node, tmp_path):
    path = scrolls_page(tmp_path, BY_ID + '$("a").textContent = typeof Element.prototype.scrollIntoView;')
    with open_page(path) as page:
        assert page.query("#a")[0].text == "undefined"
        with pytest.raises(HarnessError, match="^scrolls: the page was opened without record_scrolls$"):
            page.scrolls()
    with open_page(path, record_scrolls=True) as page:
        assert page.query("#a")[0].text == "function"
        assert page.scrolls() == []


def test_scrolls_kept_across_a_reload(node, tmp_path):
    script = BY_ID + '\n'.join([
        '$("go").addEventListener("click", () => {',
        '  $("b").scrollIntoView({ block: "center" });',
        '  location.reload();',
        '});',
    ])
    with open_page(scrolls_page(tmp_path, script), clock=T0, record_scrolls=True) as page:
        page.click("#go")
        assert page.reloads() == 1
        (scroll,) = page.scrolls()
        # Its document is gone, so it is no longer connected.
        assert (scroll.element.attrs["id"], scroll.connected, scroll.options) == ("b", False, {"block": "center"})


@pytest.mark.parametrize("opener, source", [(open_page, "page.html"), (open_url, "http://127.0.0.1:1/page.html")],
                         ids=["open_page", "open_url"])
def test_record_scrolls_must_be_a_bool(opener, source):
    # Refused before a driver starts, so this needs no Node.
    with pytest.raises(TypeError, match="record_scrolls must be True or False"):
        with opener(source, record_scrolls=1):
            pass
