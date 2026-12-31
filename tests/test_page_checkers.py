"""The static page-safety checkers, their rules file and known-bad pages (#54).

Every test page other than the two committed known-bad pages is built here, in
memory, so nothing else under tests/page_script/ is ever committed. #53's
harness tests reuse the helpers below and extend EXPECTED rather than adding a
twin of the commit-check test.
"""

import copy
import html
import io
import json
import os
import queue
import re
from types import SimpleNamespace

import pytest

import commit_check
import page_safety
from page_safety import (
    CONNECT_CSP_CONTENT,
    CONNECT_SCRIPTS,
    CSP_CONTENT,
    CSP_META,
    HOSTILE,
    RULE_KEYS,
    RULES,
    RULES_PATH,
    URL_ATTRS,
    Finding,
    assert_no_external_resources,
    assert_page_safe,
    check_rules,
    page_findings,
)
from page_script.gate import CI_SUFFIX, require_node
from page_script import harness
from page_script.harness import (
    JSDOM_MISSING,
    JSDOM_STALE,
    NODE_MISSING,
    HarnessError,
    PageScriptError,
    Planted,
    find_node,
    node_status,
    node_version,
    open_page,
    run_function,
)
from helpers_docs import markdown_text, section
from helpers_gate import gate_run
from test_pages_workflow import _steps, read_workflow
from test_samples import ROOT
from test_source_scan import ALLOW
from test_test_workflow import SUITE_STEPS

COMMENT_OPEN = "<" + "!--"
KNOWN_BAD = RULES_PATH.parent / "known_bad"


# --- the rules file and HOSTILE -------------------------------------------------


def test_page_rules_well_formed():
    # A fresh parse of the file bytes, so AC3 has a red of its own even though
    # the module already checked RULES at import.
    fresh = json.loads(RULES_PATH.read_bytes())
    checked = check_rules(fresh)
    assert set(checked) == {"allowed_attrs", "allowed_tags", "own_script_ids"}
    assert all(isinstance(v, frozenset) for v in checked.values())
    for key, items in fresh.items():
        assert items == sorted(set(items)), key
    assert "gantry-data" in checked["own_script_ids"]
    assert "script" in checked["allowed_tags"]
    assert "dialog" not in checked["allowed_tags"]
    assert not [a for a in checked["allowed_attrs"] if a.startswith("on")]


def test_page_rules_allow_relative_links():
    # The index links each site page, and each leaf has an anchor (#11).
    assert "a" in RULES["allowed_tags"]
    assert "href" in RULES["allowed_attrs"]
    assert page_findings(ext_page(body='<a href="sites/x.html#leaf-1">x</a>')) == []
    # Allowed as a tag, an a still loads nothing: the resource check refuses
    # every href that is not relative (the *_link cases below stay red).
    for href in ("https://example.invalid/x.html", "/x", "/" + "/example.invalid/x", "javascript:x"):
        assert any("href on <a>" in line for line in external_lines(_link(href))), href


def _with(key, value):
    rules = copy.deepcopy(RULES)
    rules[key] = value
    return rules


def _without(key):
    rules = copy.deepcopy(RULES)
    del rules[key]
    return rules


def _appended(key, item):
    rules = copy.deepcopy(RULES)
    rules[key].append(item)
    return rules


MALFORMED = [
    ("not_object", [], "page rules: not an object"),
    ("missing_key", _without("own_script_ids"), "page rules: keys must be exactly"),
    ("extra_key", _with("extra", []), "page rules: keys must be exactly"),
    ("not_list", _with("allowed_tags", "div"), "page rules: allowed_tags is not a list"),
    ("upper", _appended("allowed_tags", "DIV"), "is not a non-empty lower-case string"),
    ("empty", _appended("allowed_tags", ""), "is not a non-empty lower-case string"),
    ("not_str", _appended("allowed_tags", 1), "is not a non-empty lower-case string"),
    ("duplicate", _with("allowed_tags", ["p", "p"]), "page rules: allowed_tags item 'p' is listed twice"),
    ("handler", _appended("allowed_attrs", "onclick"), "page rules: allowed_attrs item 'onclick' is an event handler"),
]


@pytest.mark.parametrize("rules,message", [(r, m) for _, r, m in MALFORMED], ids=[i for i, _, _ in MALFORMED])
def test_check_rules_refuses_malformed(rules, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        check_rules(rules)


def test_hostile_covers_each_context():
    assert len(HOSTILE) == 11
    assert len(set(HOSTILE)) == 11
    for prefix in ("<script>", "</script>", "<img ", '"><svg ', "' on", COMMENT_OPEN, "&amp;", "</title>"):
        assert any(h.startswith(prefix) for h in HOSTILE), prefix
    assert any(chr(0x2028) in h and chr(0x2029) in h for h in HOSTILE)
    assert "__proto__" in HOSTILE
    assert "{{DATA}}" in HOSTILE


# --- page helpers (#53 reuses them) ---------------------------------------------


def esc(v):
    return html.escape(v, quote=True)


def embed(obj):
    """JSON safe inside a script element: no <, > or & survives."""
    text = json.dumps(obj, ensure_ascii=True)
    for ch, code in (("<", "u003c"), (">", "u003e"), ("&", "u0026")):
        text = text.replace(ch, chr(92) + code)
    return text


def line_of(page, needle):
    """1-based line of the only line holding needle (split on LF only)."""
    hits = [i for i, line in enumerate(page.split("\n")) if needle in line]
    assert len(hits) == 1, (needle, hits)
    return 1 + hits[0]


RENDER_SCRIPT = "\n".join([
    'const data = JSON.parse(document.getElementById("gantry-data").textContent);',
    'const out = document.getElementById("out");',
    "for (const v of data.values) {",
    '  const li = document.createElement("li");',
    "  li.textContent = v;",
    '  li.setAttribute("data-item", v);',
    "  out.appendChild(li);",
    "}",
])


def hostile_page(values=HOSTILE, data_values=HOSTILE, keyed=None, script=RENDER_SCRIPT, body_extra=""):
    """A clean page rendering each value as text, with the values in its data."""
    data = {"values": list(data_values), "keyed": {"__proto__": "proto-key"} if keyed is None else keyed}
    lines = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        CSP_META,
        "<title>Hostile values</title>",
        '<script type="application/json" id="gantry-data">' + embed(data) + "</script>",
        "</head>",
        "<body>",
        '<ul id="static">',
        *[f'<li data-item="{esc(v)}">{esc(v)}</li>' for v in values],
        "</ul>",
        '<ul id="out"></ul>',
        "<button disabled>x</button>",
        *([body_extra] if body_extra else []),
        '<script id="gantry-page">' + script + "</script>",
        "</body>",
        "</html>",
    ]
    return "\n".join(lines) + "\n"


def message(excinfo):
    return str(excinfo.value)


# --- page_findings and assert_page_safe -------------------------------------------


def test_page_safe_flags_element_context():
    text = (KNOWN_BAD / "element_context.html").read_bytes().decode("ascii")
    assert HOSTILE[2] in text
    n = line_of(text, "onerror=")
    assert page_findings(text) == [
        Finding("tag", "img", None, n),
        Finding("attribute", "img", "src", n),
        Finding("attribute", "img", "onerror", n),
    ]
    with pytest.raises(AssertionError) as excinfo:
        assert_page_safe(text, ())
    assert f"tag not allowed: <img> (line {n})" in message(excinfo)


def test_page_safe_flags_attribute_context():
    text = (KNOWN_BAD / "attribute_context.html").read_bytes().decode("ascii")
    assert HOSTILE[3] in text
    n = line_of(text, "onload=")
    assert page_findings(text) == [Finding("attribute", "svg", "onload", n)]
    with pytest.raises(AssertionError) as excinfo:
        assert_page_safe(text, ())
    assert f"attribute not allowed: onload on <svg> (line {n})" in message(excinfo)


ONE_PER_RULE = [
    ("comment", COMMENT_OPEN + " c -->", ("comment", None, None), "comment"),
    ("pi", "<?x?>", ("comment", None, None), "comment"),
    ("cdata", "<![CDATA[x]]>", ("comment", None, None), "comment"),
    ("ms_if", "<![if x]>", ("comment", None, None), "comment"),
    ("stray_script", '<script id="stray">1</script>', ("script", "script", "stray"),
     "script id not the page's own: <script id=\"stray\">"),
    ("idless_script", "<script>1</script>", ("script", "script", None), "script id not the page's own: <script>"),
    ("tag", "<dialog>note</dialog>", ("tag", "dialog", None), "tag not allowed: <dialog>"),
    ("attribute", '<div onclick="x">y</div>', ("attribute", "div", "onclick"), "attribute not allowed: onclick on <div>"),
    ("rel_on_div", '<div rel="noopener">y</div>', ("attribute", "div", "rel"), "attribute not allowed: rel on <div>"),
    ("target_on_div", '<div target="_blank">y</div>', ("attribute", "div", "target"),
     "attribute not allowed: target on <div>"),
]


@pytest.mark.parametrize("extra,expected,line", [c[1:] for c in ONE_PER_RULE], ids=[c[0] for c in ONE_PER_RULE])
def test_page_findings_one_per_rule(extra, expected, line):
    page = hostile_page(body_extra=extra)
    n = line_of(page, extra)
    findings = page_findings(page)
    assert [(f.rule, f.tag, f.attr) for f in findings] == [expected]
    assert findings[0].line == n
    with pytest.raises(AssertionError) as excinfo:
        assert_page_safe(page, HOSTILE)
    assert f"{line} (line {n})" in message(excinfo)


def test_page_safe_flags_raw_title():
    # Every view's title is record-derived; a raw write breaks out of it.
    page = hostile_page().replace("<title>Hostile values</title>", "<title>" + "".join(HOSTILE) + "</title>")
    with pytest.raises(AssertionError, match="script id not the page's own: <script>"):
        assert_page_safe(page, HOSTILE)


@pytest.mark.parametrize("element", ["title", "style"])
def test_svg_raw_text_is_markup(element):
    # Inside svg a browser parses no child as raw text.
    raw = hostile_page(body_extra=f"<svg><g><{element}>{HOSTILE[2]}</{element}></g></svg>")
    n = line_of(raw, "<svg><g>")
    assert Finding("tag", "img", None, n) in page_findings(raw)
    escaped = hostile_page(body_extra=f"<svg><g><{element}>{esc(HOSTILE[2])}</{element}></g></svg>")
    assert page_findings(escaped) == []


def test_svg_script_is_markup():
    # An own-id script is no cover inside svg: its img child breaks out and runs.
    raw = hostile_page(body_extra=f'<svg><script id="gantry-page">{HOSTILE[2]}</script></svg>')
    n = line_of(raw, "<svg><script")
    findings = page_findings(raw)
    assert Finding("tag", "img", None, n) in findings
    assert Finding("attribute", "img", "onerror", n) in findings


def test_page_safe_passes_clean_page():
    page = hostile_page()
    assert page_findings(page) == []
    assert assert_page_safe(page, HOSTILE) == {"values": list(HOSTILE), "keyed": {"__proto__": "proto-key"}}
    # HOSTILE in attribute values does not trip the URL rules.
    assert_no_external_resources(page)


@pytest.mark.parametrize("i", range(len(HOSTILE)))
def test_page_safe_names_value_missing_from_data(i):
    dropped = HOSTILE[i]
    keyed = {"k": "v"} if dropped == "__proto__" else None
    page = hostile_page(data_values=[v for v in HOSTILE if v != dropped], keyed=keyed)
    with pytest.raises(AssertionError) as excinfo:
        assert_page_safe(page, HOSTILE)
    text = message(excinfo)
    assert "planted value not in the embedded data: " + repr(dropped) in text
    assert text.count("planted value not in the embedded data") == 1


def _data_block(page):
    return next(line for line in page.split("\n") if 'id="gantry-data"' in line)


def _no_block(page):
    return page.replace(_data_block(page) + "\n", "")


def _two_blocks(page):
    return page.replace('<ul id="out"></ul>', '<ul id="out"></ul>\n' + _data_block(page))


def _wrong_type(page):
    return page.replace('type="application/json"', 'type="text/plain"')


@pytest.mark.parametrize("build,found", [
    (_no_block, "found 0"),
    (_two_blocks, "found 2"),
    (_wrong_type, "found 0"),
], ids=["none", "two", "wrong_type"])
def test_page_safe_data_block_count(build, found):
    page = build(hostile_page())
    with pytest.raises(AssertionError) as excinfo:
        assert_page_safe(page, HOSTILE)
    assert 'embedded data: expected exactly one <script type="application/json" id="gantry-data">, ' + found in message(excinfo)


@pytest.mark.parametrize("opener", ['<script id="gantry-data">', '<script type="module" id="gantry-data">'])
def test_page_safe_refuses_runnable_data_id_script(opener):
    # The data id is an own script id; without the data type the script runs.
    extra = opener + "gantrypwn(9)</script>"
    page = hostile_page(body_extra=extra)
    assert page_findings(page) == []
    with pytest.raises(AssertionError) as excinfo:
        assert_page_safe(page, HOSTILE)
    assert f'<script id="gantry-data"> without type="application/json" (line {line_of(page, extra)})' in message(excinfo)


def test_page_safe_refuses_non_json_data():
    page = hostile_page(keyed={"a": float("nan")})
    assert "NaN" in _data_block(page)
    with pytest.raises(AssertionError, match="embedded data is not JSON"):
        assert_page_safe(page, HOSTILE)


def test_page_safe_tag_outside_rules():
    page = hostile_page(body_extra="<dialog>note</dialog>")
    with pytest.raises(AssertionError, match="tag not allowed: <dialog>"):
        assert_page_safe(page, HOSTILE)
    rules2 = _appended("allowed_tags", "dialog")
    assert assert_page_safe(page, HOSTILE, rules=rules2)["values"] == list(HOSTILE)
    assert page_findings(page, rules=rules2) == []


def test_rules_default_resolved_at_call_time(monkeypatch):
    page = hostile_page(body_extra="<dialog>note</dialog>")
    monkeypatch.setattr(page_safety, "RULES", _appended("allowed_tags", "dialog"))
    assert assert_page_safe(page, HOSTILE)["values"] == list(HOSTILE)


def test_rules_argument_is_checked():
    page = hostile_page()
    with pytest.raises(ValueError, match="keys must be exactly"):
        page_findings(page, rules={"allowed_tags": []})
    with pytest.raises(ValueError, match="keys must be exactly"):
        assert_page_safe(page, HOSTILE, rules={"allowed_tags": []})


def test_page_safe_refuses_bare_string_planted():
    with pytest.raises(TypeError, match="not one string"):
        assert_page_safe(hostile_page(), HOSTILE[0])
    with pytest.raises(TypeError, match="7"):
        assert_page_safe(hostile_page(), ["x", 7])


# --- assert_no_external_resources --------------------------------------------------

HEAD = '<meta charset="utf-8">\n' + CSP_META + "\n<title>t</title>"
S2 = "/" * 2
F3 = "file:" + "/" * 3


def ext_page(head=HEAD, body="", explicit_head=True):
    lines = ["<!doctype html>", '<html lang="en">']
    lines += ["<head>", head, "</head>"] if explicit_head else [head]
    lines += ["<body>", body, "</body>", "</html>"]
    return "\n".join(lines) + "\n"


def external_lines(page):
    """The problem lines assert_no_external_resources raises with."""
    with pytest.raises(AssertionError) as excinfo:
        assert_no_external_resources(page)
    first, *lines = message(excinfo).split("\n")
    assert first == "page may load external resources:"
    return [line.removeprefix("  ") for line in lines]


def _link(href):
    return ext_page(body=f'<a href="{href}">x</a>')


def _https(tag, attr, inner=""):
    return ext_page(body=f'<{tag} {attr}="https://example.invalid/a">{inner}</{tag}>')


def _charset_after_body_element():
    page = ext_page(explicit_head=False)
    return page.replace('<html lang="en">\n', '<html lang="en">\n<p>x</p>\n', 1)


EXTERNAL_FAILS = [
    ("http_src", ext_page(body='<script src="http://example.invalid/a.js"></script>'), "src on <script>"),
    ("https_href", ext_page(body='<link rel="stylesheet" href="https://example.invalid/a.css">'), "href on <link>"),
    ("protocol_relative_src", ext_page(body='<img src="' + S2 + 'example.invalid/a.png">'), "src on <img>"),
    ("relative_src", ext_page(body='<img src="a.png">'), "src on <img>"),
    ("file_href", ext_page(body='<link rel="stylesheet" href="' + F3 + 'a.css">'), "href on <link>"),
    ("data_href", ext_page(body='<link rel="stylesheet" href="data:text/css,p{}">'), "href on <link>"),
    ("xlink_href", ext_page(body='<svg><use xlink:href="https://example.invalid/s.svg#a"></use></svg>'),
     "xlink:href on <use>"),
    ("action", _https("form", "action"), "action on <form>"),
    ("formaction", _https("button", "formaction", "x"), "formaction on <button>"),
    ("poster", _https("video", "poster"), "poster on <video>"),
    ("data", _https("object", "data"), "data on <object>"),
    ("srcset_second", ext_page(body='<img srcset="#a 1x, https://example.invalid/b.png 2x">'), "srcset on <img>"),
    ("https_link", _link("https://example.invalid/x.html"), "href on <a>"),
    ("javascript_link", _link("javascript:gantrypwn(1)"), "href on <a>"),
    ("protocol_relative_link", _link(S2 + "example.invalid/x.html"), "href on <a>"),
    ("file_link", _link(F3 + "x.html"), "href on <a>"),
    ("data_link", _link("data:text/html,x"), "href on <a>"),
    ("root_relative_link", _link("/x.html"), "href on <a>"),
    ("query_link", _link("other.html?x=1"), "href on <a>"),
    ("backslash_link", _link(chr(92) + "x.html"), "href on <a>"),
    ("tab_scheme_link", _link("java" + "\t" + "script:x"), "href on <a>"),
    ("blob_src", ext_page(body='<img src="blob:https://example.invalid/1">'), "src on <img>"),
    ("meta_refresh", ext_page(head=HEAD + '\n<meta http-equiv="refresh" content="0; url=other.html">'),
     "meta http-equiv refresh is not the CSP"),
    ("import_style", ext_page(body='<style>@import "a.css";</style>'), "@import in <style>"),
    ("import_style_attr", ext_page(body="<p style=\"@import 'a.css'\">x</p>"), "@import in style on <p>"),
    ("url_style", ext_page(body="<style>p { background: url(https://example.invalid/a.png) }</style>"),
     "url() other than url(#id) in <style>"),
    # An svg style's sheet is its text pieces joined, whatever child tags split them.
    ("import_svg_style_split", ext_page(body='<svg><style><g></g>@imp<g></g>ort "https://example.invalid/a.css";</style></svg>'),
     "@import in <style>"),
    ("import_self_closing_style", ext_page(body='<style/>@import "https://example.invalid/a.css";'), "@import in <style>"),
    ("url_filter_attr", ext_page(body='<svg><rect filter="url(https://example.invalid/f.svg#f)"></rect></svg>'),
     "url() other than url(#id) in filter on <rect>"),
    ("no_csp", ext_page(head='<meta charset="utf-8">\n<title>t</title>'), "no CSP meta"),
    ("other_csp", ext_page(head=HEAD.replace(CSP_CONTENT, "default-src *")), "CSP meta content is not the page CSP"),
    ("csp_not_after_charset", ext_page(head='<meta charset="utf-8">\n<title>t</title>\n' + CSP_META),
     'is not directly followed by the CSP meta'),
    # Only ASCII whitespace is ignorable in the head; a no-break space opens the body.
    ("nbsp_between_metas", ext_page(head=HEAD.replace("\n", "&nbsp;\n", 1)),
     "is not directly followed by the CSP meta"),
    ("nbsp_before_charset", ext_page(head="&nbsp;" + HEAD), "<head> does not open with"),
    ("head_end_tag_first", ext_page(head="<head></head>\n" + HEAD, explicit_head=False), "<head> does not open with"),
    ("charset_after_body_element", _charset_after_body_element(), "is not the first element of the head"),
]


@pytest.mark.parametrize("text,substring", [c[1:] for c in EXTERNAL_FAILS], ids=[c[0] for c in EXTERNAL_FAILS])
def test_no_external_resources_fails(text, substring):
    lines = external_lines(text)
    matched = [line for line in lines if substring in line]
    assert matched, lines
    # Only an absence has no location.
    if substring != "no CSP meta":
        assert re.search(r" \(line \d+\)$", matched[0]), lines


def test_no_charset_reports_only_the_absence():
    # With no charset meta, the order checks that hang off it are skipped.
    assert external_lines(ext_page(head=CSP_META + "\n<title>t</title>")) == ['no <meta charset="utf-8">']


def test_head_opens_with_title_lines():
    page = ext_page(head='<title>t</title>\n<meta charset="utf-8">\n' + CSP_META)
    n = line_of(page, "<title>t</title>")
    assert external_lines(page) == [
        f'<head> does not open with <meta charset="utf-8"> (line {n})',
        f'<meta charset="utf-8"> is not the first element of the head (line {n})',
    ]


CLEAN_BODY = "\n".join([
    "<style>marker { fill: url(#marker) } p { background: url( \"#a\" ) }</style>",
    '<svg><defs><marker id="arrow"></marker></defs><path d="M0 0" marker-end="url(#arrow)"></path>'
    '<use href="#m"></use></svg>',
    '<a href="#leaf">x</a>',
    '<img src="">',
    '<a href="#leaf%2D1">x</a>',
    '<li data-item="x" data-value="y">z</li>',
    '<a href="other.html#leaf-1">x</a>',
    '<a href="sites/other.html#leaf-1">x</a>',
    '<a href="../index.html">x</a>',
    "<button disabled>x</button>",
    "<a href>x</a>",
])


def test_no_external_resources_passes_clean_page():
    assert_no_external_resources(ext_page(body=CLEAN_BODY))


def test_no_external_resources_without_explicit_head():
    assert_no_external_resources(ext_page(body=CLEAN_BODY, explicit_head=False))


DAILY, LANES = "daily.html", "lanes.html"
CONNECT = "; connect-src 'self'"
PAGE, LIVE = "gantry-page", "gantry-live"
NOT_THE_CSP = "CSP meta content is not the page CSP"


def policy_page(policy, script=PAGE):
    return ext_page(head=HEAD.replace(CSP_CONTENT, policy), body=f'<script id="{script}">1</script>' if script else "")


@pytest.mark.parametrize("policy, name, script", [
    (CSP_CONTENT + CONNECT, DAILY, PAGE), (CSP_CONTENT, DAILY, None), (CSP_CONTENT, None, PAGE),
    (CSP_CONTENT, "week.html", PAGE), (CSP_CONTENT + CONNECT, LANES, LIVE), (CSP_CONTENT, LANES, PAGE)],
    ids=["daily", "daily_no_script", "no_name", "another_page", "live_lanes", "built_lanes"])
def test_connect_src_on_the_two_pages_only(policy, name, script):
    """One exact policy for each page: the request of the daily page's own script (#330), and of the script that
    the server adds to the lane board (#290)."""
    assert_no_external_resources(policy_page(policy, script), page_name=name)


@pytest.mark.parametrize("policy, name, script", [
    (CSP_CONTENT + CONNECT, None, PAGE), (CSP_CONTENT + CONNECT, "week.html", PAGE),
    (CSP_CONTENT + CONNECT, "sites/daily.html", PAGE), (CSP_CONTENT + CONNECT, DAILY, None),
    (CSP_CONTENT, DAILY, PAGE),
    (CSP_CONTENT + "; connect-src *", DAILY, PAGE),
    (CSP_CONTENT + "; connect-src 'self' https://example.invalid", DAILY, PAGE),
    (CSP_CONTENT + "; connect-src https://example.invalid", DAILY, PAGE),
    (CSP_CONTENT + "; connect-src 'none'", DAILY, PAGE),
    (CSP_CONTENT.replace("script-src ", "script-src 'self' ") + CONNECT, DAILY, PAGE),
    (CSP_CONTENT + CONNECT, LANES, PAGE), (CSP_CONTENT, LANES, LIVE), (CSP_CONTENT + CONNECT, "week.html", LIVE),
    (CSP_CONTENT + CONNECT, DAILY, LIVE), (CSP_CONTENT + CONNECT, None, LIVE),
], ids=["no_name", "another_page", "a_site_named_daily", "no_script", "script_without_connect", "any_source",
        "a_second_source", "another_source", "no_source", "another_directive",
        "built_lanes", "live_lanes_without_connect", "live_on_another_page", "live_on_the_daily_page",
        "live_with_no_name"])
def test_connect_src_is_refused_elsewhere(policy, name, script):
    with pytest.raises(AssertionError, match=NOT_THE_CSP):
        assert_no_external_resources(policy_page(policy, script), page_name=name)


# --- the committed page files ---------------------------------------------------------

PAGE_SCRIPT = "tests/page_script"
# The page-script harness's own files (#53).
OWN = {"package.json", "package-lock.json", "driver.js", "harness.py", "gate.py", "known_bad/raw_sink.html"}
# Every file under tests/page_script; #53 adds its own here.
EXPECTED = {"page_rules.json", "known_bad/element_context.html", "known_bad/attribute_context.html"} | OWN
ASCII_LF = sorted({f"{PAGE_SCRIPT}/{rel}" for rel in EXPECTED} | {"tests/page_safety.py", "tests/test_page_checkers.py"})
SKIP_DIRS = {"__pycache__", "node_modules"}
# docs/ is LF since #124, but a checkout made before it may still hold CRLF:
# this doc stays under the commit check, not the byte test.
DOC = "docs/page-safety.md"


def test_page_script_files_pass_commit_check():
    folder = ROOT / PAGE_SCRIPT
    found = {
        p.relative_to(folder).as_posix()
        for p in folder.rglob("*")
        if p.is_file() and not SKIP_DIRS & set(p.relative_to(folder).parts)
    }
    assert found == EXPECTED

    # tests/** is eol=lf, so these hold printable ASCII and LF only.
    for rel in ASCII_LF:
        data = (ROOT / rel).read_bytes()
        assert all(32 <= b < 127 or b == 10 for b in data), rel

    for rel in ASCII_LF + [DOC]:
        assert commit_check.check_file(rel, (ROOT / rel).read_bytes(), ALLOW) == [], rel

    # The same predicate refuses a page outside the known-bad folder.
    data = (ROOT / PAGE_SCRIPT / "known_bad" / "element_context.html").read_bytes()
    findings = commit_check.check_file(f"{PAGE_SCRIPT}/element_context.html", data, [])
    assert any("generated-output (html page)" in f for f in findings), findings


# --- the doc ------------------------------------------------------------------------------


def repo_text(name):
    return (ROOT / name).read_bytes().decode("utf-8")


def test_page_safety_doc_states_contract():
    doc = repo_text(DOC)
    assert CSP_META in doc
    assert CSP_META.replace(CSP_CONTENT, CONNECT_CSP_CONTENT) in doc
    assert (CONNECT_SCRIPTS, CONNECT_CSP_CONTENT) == ({DAILY: PAGE, LANES: LIVE}, CSP_CONTENT + CONNECT)
    names = [
        *CONNECT_SCRIPTS, *CONNECT_SCRIPTS.values(), "CONNECT_SCRIPTS", "CONNECT_CSP_CONTENT", "page_name",
        "HOSTILE", "RULES", "check_rules", "page_findings", "assert_page_safe",
        "assert_no_external_resources", "check_links", "links", "CSP_META", "page_rules.json", "tests/page_script/known_bad/",
        *RULE_KEYS, *sorted(URL_ATTRS),
        # The page-script harness (#53).
        "open_page", "drive", "query", "planted_nodes", "run_function", "require_node",
        "PageScriptError", "HarnessError", "select[data-control]", "button[data-control][data-value]",
        "data-control-items", "data-item", "focusin", "npm ci --prefix tests/page_script",
        # The event operations (#80).
        "click", "pointer", "focus", "blur", "focus_event", "active", "key_at",
        # The handshake wait (#121).
        "max(START_TIMEOUT, REPLY_TIMEOUT)",
    ]
    assert [n for n in names if f"`{n}`" not in doc] == []
    assert "\n## Limits" in doc
    assert COMMENT_OPEN not in doc
    for reason in (NODE_MISSING, JSDOM_MISSING, JSDOM_STALE.format(found="<found>", pinned="<pinned>"), "Node.js 24"):
        assert reason in doc, reason
    readme = repo_text("README.md")
    for text in ("Node.js 24", "npm ci --prefix tests/page_script", "docs/page-safety.md"):
        assert text in readme, text


def test_page_safety_doc_states_ambiguity_rule():
    text = " ".join(section(repo_text(DOC), "## Control convention").split())
    for phrase in ('control "<name>" is ambiguous', "two `select`s", "same `data-value`"):
        assert phrase in text, phrase


def test_node_major_agrees():
    # Every home of the Node major, the floor and the jsdom pin says the same.
    major = workflow_node_major()
    doc = repo_text(DOC)
    for text in (doc, repo_text("README.md")):
        majors = {int(m) for m in re.findall(r"Node\.js\s+(\d+)", text)}
        assert majors == {major}, majors
    pin = json.loads((ROOT / PAGE_SCRIPT / "package.json").read_bytes())["dependencies"]["jsdom"]
    assert set(re.findall(r"jsdom\s+(\d+\.\d+\.\d+)", doc)) == {pin}
    assert set(re.findall(r"Node\.js\s+(\d+\.\d+\.\d+)\s+or\s+later", doc)) == {".".join(map(str, NODE_FLOOR))}


# Each documented blind spot, built: a fix that closes one reddens here, and
# the doc's Limits section changes with it.
LIMITS = [
    ("script_sink", lambda: assert_page_safe(
        hostile_page(script="document.getElementById('out').innerHTML = '<b>' + 'x' + '</b>';"), HOSTILE)),
    ("css_escape", lambda: assert_no_external_resources(
        ext_page(body="<style>p { background: u" + chr(92) + "72l(https://example.invalid/a.png) }</style>"))),
    ("image_set", lambda: assert_no_external_resources(
        ext_page(body='<style>p { background: image-set("https://example.invalid/a.png" 1x) }</style>'))),
    ("css_escape_import", lambda: assert_no_external_resources(
        ext_page(body="<style>@" + chr(92) + '69mport "https://example.invalid/a.css";</style>'))),
    ("self_closing_own_script", lambda: assert_page_safe(
        hostile_page(body_extra='<script id="gantry-page"/>gantrypwn(10)'), HOSTILE)),
    ("own_id_on_other_element", lambda: assert_page_safe(
        hostile_page(body_extra='<span id="gantry-data">x</span>'), HOSTILE)),
]


@pytest.mark.parametrize("check", [c[1] for c in LIMITS], ids=[c[0] for c in LIMITS])
def test_documented_limits_hold(check):
    check()


# --- the Node gate (#53) ---------------------------------------------------------------


def no_node(name, path=None):
    return None


def some_node(name, path=None):
    return "node"


def gate_root(tmp_path, pinned="1.2.3", installed=None):
    """A harness folder pinning jsdom pinned, with installed as its node_modules copy."""
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"jsdom": pinned}}))
    if installed is not None:
        folder = tmp_path / "node_modules" / "jsdom"
        folder.mkdir(parents=True)
        (folder / "package.json").write_text(json.dumps({"version": installed}))
    return tmp_path


@pytest.mark.parametrize("env", [{}, {"CI": ""}], ids=["unset", "empty"])
def test_gate_skips_without_node(env):
    with pytest.raises(pytest.skip.Exception) as excinfo:
        require_node(env=env, which=no_node)
    assert excinfo.value.msg == NODE_MISSING


@pytest.mark.parametrize("ci", ["true", "1"])
def test_gate_fails_in_ci_without_node(ci):
    with pytest.raises(pytest.fail.Exception) as excinfo:
        require_node(env={"CI": ci}, which=no_node)
    assert excinfo.value.msg == NODE_MISSING + CI_SUFFIX


def assert_gate_refuses(root, reason):
    """The gate skips with reason, and fails with it under CI."""
    with pytest.raises(pytest.skip.Exception) as excinfo:
        require_node(env={}, which=some_node, root=root)
    assert excinfo.value.msg == reason
    with pytest.raises(pytest.fail.Exception) as excinfo:
        require_node(env={"CI": "true"}, which=some_node, root=root)
    assert excinfo.value.msg == reason + CI_SUFFIX


def test_gate_jsdom_missing_on_empty_folder(tmp_path):
    assert_gate_refuses(tmp_path, JSDOM_MISSING)


def test_gate_jsdom_stale(tmp_path):
    root = gate_root(tmp_path, pinned="1.2.3", installed="1.2.4")
    assert_gate_refuses(root, JSDOM_STALE.format(found="1.2.4", pinned="1.2.3"))


def test_gate_ready(tmp_path):
    root = gate_root(tmp_path, installed="1.2.3")
    assert node_status(env={}, which=some_node, root=root) is None
    assert require_node(env={"CI": "true"}, which=some_node, root=root) is None


def test_find_node_reads_env_path():
    calls = []

    def spy(name, path=None):
        calls.append((name, path))
        return None

    find_node(env={"PATH": "p"}, which=spy)
    find_node(env={}, which=spy)
    # Never None: a None path makes shutil.which read os.environ.
    assert calls == [("node", "p"), ("node", "")]


def _no_package_json(root):
    (root / "package.json").unlink()


def _invalid_package_json(root):
    (root / "package.json").write_text("{")


def _no_jsdom_pin(root):
    (root / "package.json").write_text(json.dumps({"dependencies": {}}))


@pytest.mark.parametrize("spoil", [_no_package_json, _invalid_package_json, _no_jsdom_pin],
                         ids=["absent", "invalid", "no_pin"])
def test_gate_bad_package_json_is_harness_error(tmp_path, spoil):
    # The pin is read once jsdom is found installed: an empty folder is JSDOM_MISSING.
    root = gate_root(tmp_path, installed="1.2.3")
    spoil(root)
    with pytest.raises(HarnessError, match="package.json"):
        node_status(env={}, which=some_node, root=root)


@pytest.mark.parametrize("content", ["[]", "{}", '{"version": 3}'], ids=["list", "no_version", "int_version"])
def test_gate_installed_jsdom_without_version_is_harness_error(tmp_path, content):
    root = gate_root(tmp_path, installed="1.2.3")
    installed = root / "node_modules" / "jsdom" / "package.json"
    installed.write_text(content)
    with pytest.raises(HarnessError, match=re.escape(str(installed))):
        node_status(env={}, which=some_node, root=root)


def test_jsdom_pin_is_exact():
    package = json.loads((ROOT / PAGE_SCRIPT / "package.json").read_bytes())
    assert list(package["dependencies"]) == ["jsdom"]
    version = package["dependencies"]["jsdom"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", version), version
    lock = json.loads((ROOT / PAGE_SCRIPT / "package-lock.json").read_bytes())
    assert lock["lockfileVersion"] == 3
    assert lock["packages"][""]["dependencies"]["jsdom"] == version
    assert lock["packages"]["node_modules/jsdom"]["version"] == version


# --- the page-script harness (#53) -------------------------------------------------------

IMG = HOSTILE[2]


def write_page(tmp_path, text, name="page.html"):
    """Write a test page as UTF-8 bytes: HOSTILE carries a raw U+2028."""
    path = tmp_path / name
    path.write_bytes(text.encode("utf-8"))
    return path


def violation_set(planted):
    return {(v["rule"], v["tag"], v["attr"]) for v in planted.violations}


def finding_set(text, rules=None):
    """violation_set's twin for the static checker."""
    return {(f.rule, f.tag, f.attr) for f in page_findings(text, rules=rules)}


def known_bad_text(name):
    return (KNOWN_BAD / name).read_bytes().decode("ascii")


def test_harness_reports_raw_innerhtml_sink(node):
    path = KNOWN_BAD / "raw_sink.html"
    with open_page(path) as page:
        found = page.planted_nodes([IMG])
    assert found.unrendered == []
    assert violation_set(found) == {("tag", "img", None), ("attribute", "img", "src"), ("attribute", "img", "onerror")}
    assert {"node": "element", "tag": "img", "value": IMG} in found.created
    assert {"node": "attribute", "tag": "img", "attr": "onerror", "value": IMG} in found.created
    # The static checkers cannot see a script sink.
    text = known_bad_text("raw_sink.html")
    assert_page_safe(text, [IMG])
    assert_no_external_resources(text)


def test_harness_builds_real_elements(node):
    with open_page(KNOWN_BAD / "raw_sink.html") as page:
        imgs = page.query("#out img")
    assert len(imgs) == 1
    assert imgs[0].tag == "img"
    assert imgs[0].attrs["onerror"] == IMG.split("onerror=")[1].split(">")[0]


def test_harness_clean_page_reports_nothing(node, tmp_path):
    with open_page(write_page(tmp_path, hostile_page())) as page:
        assert page.planted_nodes(HOSTILE) == Planted([], [], [])
        # The script did render, and the raw U+2028 value came back whole.
        assert [e.text for e in page.query("#out li")] == list(HOSTILE)


def test_harness_lists_unrendered(node, tmp_path):
    script = RENDER_SCRIPT.replace("data.values", 'data.values.filter(v => v !== "{{DATA}}")', 1)
    text = hostile_page(values=[v for v in HOSTILE if v != "{{DATA}}"], script=script)
    with open_page(write_page(tmp_path, text)) as page:
        found = page.planted_nodes(HOSTILE)
    # The script's own copy of the value has a script ancestor, so it does not count.
    assert found == Planted([], [], ["{{DATA}}"])


SCRIPT_DIALOG = RENDER_SCRIPT + "\n" + "\n".join([
    'const dialog = document.createElement("dialog");',
    'dialog.textContent = "note";',
    "document.body.appendChild(dialog);",
])


def test_harness_reports_tag_outside_rules(node, tmp_path, monkeypatch):
    text = hostile_page(script=SCRIPT_DIALOG)
    widened = _appended("allowed_tags", "dialog")
    with open_page(write_page(tmp_path, text)) as page:
        assert page.planted_nodes([]).violations == [{"rule": "tag", "tag": "dialog", "attr": None}]
        assert page_findings(text) == []
        assert page.planted_nodes([], rules=widened).violations == []
        monkeypatch.setattr(page_safety, "RULES", widened)
        assert page.planted_nodes([]).violations == []


def _known_bad_text(name):
    return lambda: known_bad_text(name)


AGREE = [
    *[(c[0], lambda extra=c[1]: hostile_page(body_extra=extra), None) for c in ONE_PER_RULE],
    ("element_context", _known_bad_text("element_context.html"), None),
    ("attribute_context", _known_bad_text("attribute_context.html"), None),
    ("dialog_widened", lambda: hostile_page(body_extra="<dialog>note</dialog>"), _appended("allowed_tags", "dialog")),
]


@pytest.mark.parametrize("build,rules", [c[1:] for c in AGREE], ids=[c[0] for c in AGREE])
def test_checkers_agree_on_rule_findings(node, tmp_path, build, rules):
    # Two parsers, jsdom's and html.parser, on statically written markup.
    text = build()
    with open_page(write_page(tmp_path, text)) as page:
        live = violation_set(page.planted_nodes([], rules=rules))
    assert live == finding_set(text, rules)
    assert bool(live) == (rules is None)


def test_planted_nodes_checks_rules(node, tmp_path, monkeypatch):
    with open_page(write_page(tmp_path, hostile_page())) as page:
        sent = []
        monkeypatch.setattr(page, "_request", sent.append)
        with pytest.raises(ValueError, match="keys must be exactly"):
            page.planted_nodes([], rules={"allowed_tags": []})
    assert sent == []


def test_planted_nodes_rejects_bad_planted(node, tmp_path, monkeypatch):
    with open_page(write_page(tmp_path, hostile_page())) as page:
        sent = []
        monkeypatch.setattr(page, "_request", sent.append)
        with pytest.raises(TypeError, match="not one string"):
            page.planted_nodes(IMG)
        with pytest.raises(TypeError, match="3"):
            page.planted_nodes([IMG, 3])
    assert sent == []


def test_harness_loads_no_subresource(node, tmp_path):
    (tmp_path / "side.js").write_text('document.title = "loaded";')
    (tmp_path / "side.css").write_text("body { color: red }")
    script = 'try { new XMLHttpRequest(); } catch (e) { document.getElementById("out").textContent = e.message; }'
    extra = '<script src="side.js"></script><link rel="stylesheet" href="side.css">'
    with open_page(write_page(tmp_path, hostile_page(body_extra=extra, script=script))) as page:
        assert page.query("title")[0].text == "Hostile values"
        assert "loads no subresource: XMLHttpRequest" in page.query("#out")[0].text


def test_harness_load_error_raises(node, tmp_path):
    path = write_page(tmp_path, hostile_page(script='throw new Error("gantry-load-boom");'))
    with pytest.raises(PageScriptError, match="gantry-load-boom"):
        with open_page(path):
            pass


@pytest.mark.parametrize("script,pattern", [
    ('Promise.reject(new Error("gantry-reject"));', "page script error: Error: gantry-reject"),
    ('throw "gantry-bare";', "page script error: gantry-bare"),
], ids=["rejection", "non_error"])
def test_harness_load_failure_is_named(node, tmp_path, script, pattern):
    with pytest.raises(PageScriptError, match=pattern):
        with open_page(write_page(tmp_path, hostile_page(script=script))):
            pass


# Statically written markup where jsdom and html.parser disagree, each listed
# under the doc's Limits: a fix that closes one reddens here.
DIVERGE = [
    ("template_content", "<template><img src=x onerror=y></template>"),
    ("valueless_script_id", "<script id>1</script>"),
    ("image_alias", "<image src=x>"),
]


@pytest.mark.parametrize("extra", [c[1] for c in DIVERGE], ids=[c[0] for c in DIVERGE])
def test_checkers_diverge_where_documented(node, tmp_path, extra):
    text = hostile_page(body_extra=extra)
    with open_page(write_page(tmp_path, text)) as page:
        live = violation_set(page.planted_nodes([]))
    static = finding_set(text)
    # Both still fail the page: the divergence is in the detail, not the verdict.
    assert live and static and live != static


def stub(cls, reply):
    """A driver of `cls` with no process, whose one reply is `reply`, fed through the real _request."""
    driver = object.__new__(cls)
    driver.dead = False
    driver._proc = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(), poll=lambda: 0, wait=lambda: 0)
    driver._stderr = io.BytesIO()
    driver._reader = SimpleNamespace(join=lambda timeout=None: None)
    driver._replies = queue.Queue()
    driver._replies.put(json.dumps({"ok": True, "result": reply}).encode() + b"\n")
    return driver


ELEMENT = {"tag": "p", "attrs": [], "classes": [], "text": ""}
REQUEST = {"method": "GET", "url": "/x", "cache": None, "api": "fetch"}
SCROLL = {"element": ELEMENT, "connected": True, "options": None}


def _requests(page):
    page._clock = True
    return page.requests()


def _scrolls(page):
    page._scrolls = True
    return page.scrolls()


def _version(page, monkeypatch):
    monkeypatch.setattr(harness, "_shared_driver", lambda: page)
    return harness.node_version()


PAGE_CALLS = {
    "query": lambda page, _: page.query("p"),
    "planted": lambda page, _: page.planted_nodes([]),
    "active": lambda page, _: page.active(),
    "requests": lambda page, _: _requests(page),
    "scrolls": lambda page, _: _scrolls(page),
    "version": _version,
}


@pytest.mark.parametrize("op,reply", [
    pytest.param("query", 5, id="query_int"),
    pytest.param("query", [{"tag": "p"}], id="query_partial"),
    pytest.param("query", [{"tag": "p", "attrs": [["a"]], "classes": [], "text": ""}], id="query_attr_pair"),
    pytest.param("query", [{**ELEMENT, "tag": 5}], id="query_tag"),
    pytest.param("query", [{**ELEMENT, "text": None}], id="query_text"),
    pytest.param("query", [{**ELEMENT, "classes": "c"}], id="query_classes"),
    pytest.param("query", [{**ELEMENT, "attrs": [["a", 1]]}], id="query_attr_member"),
    pytest.param("planted", 5, id="planted_int"),
    pytest.param("planted", {"created": [], "violations": []}, id="planted_missing"),
    pytest.param("planted", {"created": 5, "violations": [], "unrendered": []}, id="planted_not_list"),
    pytest.param("active", 5, id="active_int"),
    pytest.param("active", {"tag": "p"}, id="active_partial"),
    pytest.param("requests", 5, id="requests_int"),
    pytest.param("requests", [{**REQUEST, "method": 5}], id="requests_method"),
    pytest.param("requests", [{**REQUEST, "url": 5}], id="requests_url"),
    pytest.param("requests", [{**REQUEST, "cache": 5}], id="requests_cache"),
    pytest.param("requests", [{**REQUEST, "api": None}], id="requests_api"),
    pytest.param("scrolls", 5, id="scrolls_int"),
    pytest.param("scrolls", [{"element": ELEMENT, "options": None}], id="scrolls_no_connected"),
    pytest.param("scrolls", [{"element": ELEMENT, "connected": True}], id="scrolls_no_options"),
    pytest.param("scrolls", [{**SCROLL, "element": {"tag": "p"}}], id="scrolls_partial_element"),
    pytest.param("version", 5, id="version_int"),
    pytest.param("version", {"node": 24}, id="version_node"),
])
def test_malformed_reply_is_harness_error(monkeypatch, op, reply):
    # node_version runs on the shared driver, a plain _Driver; the rest on a Page.
    driver = stub(harness._Driver if op == "version" else harness.Page, reply)
    with pytest.raises(HarnessError, match="protocol error"):
        PAGE_CALLS[op](driver, monkeypatch)
    assert driver.dead


def test_active_errors_set_in_one_place():
    # One assignment besides the declaration, inside the per-step wrapper (#121).
    lines = harness.DRIVER.read_text(encoding="utf-8").split("\n")
    sites = [n for n, line in enumerate(lines) if "activeErrors = " in line]
    assert len(sites) == 2, [lines[n] for n in sites]
    assert lines[sites[0]] == "let activeErrors = null;"
    start = next(n for n, line in enumerate(lines) if line.startswith("async function step("))
    end = next(n for n in range(start, len(lines)) if lines[n] == "}")
    assert start < sites[1] < end


def test_call_refused_while_a_page_is_open(node, tmp_path):
    path = write_page(tmp_path, hostile_page())
    with open_page(path) as page:
        with pytest.raises(HarnessError, match="a page is open"):
            page._request({"op": "call", "path": str(path), "name": "x", "args": []})


def test_harness_errors_are_harness_errors(node, tmp_path, monkeypatch):
    with open_page(write_page(tmp_path, hostile_page())) as page:
        with pytest.raises(HarnessError, match="bad selector"):
            page.query("[")
        page._proc.kill()
        page._proc.wait()
        with pytest.raises(HarnessError, match="exited"):
            page.query("p")
    monkeypatch.setattr(harness, "REPLY_TIMEOUT", 2)
    spin = write_page(tmp_path, hostile_page(script="for (;;) {}"), name="spin.html")
    with pytest.raises(HarnessError, match="no reply"):
        with open_page(spin):
            pass


@pytest.mark.parametrize("name", ["setTimeout", "setInterval", "requestAnimationFrame"])
def test_harness_refuses_timers(node, tmp_path, name):
    path = write_page(tmp_path, hostile_page(script=name + "(function () {});"))
    with pytest.raises(PageScriptError, match="runs no timer: " + name):
        with open_page(path):
            pass


def test_harness_storage_is_page_script_error(node, tmp_path):
    # A file: page has an opaque origin, so storage throws.
    path = write_page(tmp_path, hostile_page(script='localStorage.getItem("k");'))
    with pytest.raises(PageScriptError, match="SecurityError"):
        with open_page(path):
            pass


LISTENER_BODY = "\n".join([
    '<select data-control="lanes">',
    *[f'<option value="{n}">{n}</option>' for n in range(1, 5)],
    "</select>",
    '<button data-control="zoom" data-value="wave">wave</button>',
    '<button data-control="zoom" data-value="all">all</button>',
    '<div id="panel"></div>',
    '<ul id="log"></ul>',
])

LISTENER_SCRIPT = "\n".join([
    'document.getElementById("panel").innerHTML = '
    "'<svg data-control=\"detail\" data-control-items><g data-item=\"leaf-1\"></g><g data-item=\"leaf-2\"></g></svg>';",
    "function record(type, target, value) {",
    '  const control = target.closest("[data-control]").getAttribute("data-control");',
    '  const li = document.createElement("li");',
    '  li.textContent = type + ":" + control + ":" + value;',
    '  document.getElementById("log").appendChild(li);',
    "}",
    'document.addEventListener("change", (e) => record("change", e.target, e.target.value));',
    "document.addEventListener(\"click\", (e) => {",
    '  const button = e.target.closest("[data-control]");',
    '  record("click", button, button.getAttribute("data-value"));',
    "});",
    'document.addEventListener("focusin", (e) => record("focusin", e.target, e.target.getAttribute("data-item")));',
])


def listener_page(tmp_path, body=LISTENER_BODY):
    return write_page(tmp_path, hostile_page(body_extra=body, script=LISTENER_SCRIPT))


def test_drive_each_control_kind(node, tmp_path):
    with open_page(listener_page(tmp_path)) as page:
        page.drive("lanes", "3")
        page.drive("zoom", "all")
        page.drive("detail", "leaf-2")
        # The focusin target is the matching item, not the first one.
        assert [e.text for e in page.query("#log li")] == ["change:lanes:3", "click:zoom:all", "focusin:detail:leaf-2"]
        assert page.planted_nodes([]).violations == []


def test_leave_fires_focusout_on_the_item(node, tmp_path):
    script = LISTENER_SCRIPT + "\n" + (
        'document.addEventListener("focusout", (e) => record("focusout", e.target, e.target.getAttribute("data-item")));')
    with open_page(write_page(tmp_path, hostile_page(body_extra=LISTENER_BODY, script=script))) as page:
        page.leave("detail", "leaf-2")
        assert [e.text for e in page.query("#log li")] == ["focusout:detail:leaf-2"]
        with pytest.raises(PageScriptError, match="is not a data-control-items container"):
            page.leave("zoom", "all")
        with pytest.raises(PageScriptError, match='"leaf-9"'):
            page.leave("detail", "leaf-9")


# Two items, each holding chips; leaf-1 and leaf-2 both hold a:FR-1.
CHIP_SCRIPT = "\n".join([
    'document.getElementById("panel").innerHTML = \'<svg data-control="detail" data-control-items>'
    '<g data-item="leaf-1"><g data-req="a:FR-1" tabindex="0"></g></g>'
    '<g data-item="leaf-2"><g data-req="a:FR-1" tabindex="0"></g><g data-req="a:FR-2" tabindex="0"></g></g>'
    "</svg>';",
    "function log(text) {",
    '  const li = document.createElement("li");',
    "  li.textContent = text;",
    '  document.getElementById("log").appendChild(li);',
    "}",
    'const chipOf = (t) => (t instanceof Element ? t.closest("[data-req]") : null);',
    'const where = (c) => (c === null ? "none" : c.closest("[data-item]").getAttribute("data-item") + "/" + '
    'c.getAttribute("data-req"));',
    'document.addEventListener("click", (e) => log("click:" + where(chipOf(e.target))));',
    'document.addEventListener("focusin", (e) => log("focusin:" + where(chipOf(e.target))));',
    'document.addEventListener("keydown", (e) => log("keydown:" + e.key + ":" + where(chipOf(e.target))));',
])


def chip_page(tmp_path):
    return write_page(tmp_path, hostile_page(body_extra=LISTENER_BODY, script=CHIP_SCRIPT))


def test_drive_chip_item(node, tmp_path):
    with open_page(chip_page(tmp_path)) as page:
        page.chip("leaf-2", "a:FR-1")
        page.chip("leaf-1", "a:FR-1", "focus")
        assert [e.text for e in page.query("#log li")] == ["click:leaf-2/a:FR-1", "focusin:leaf-1/a:FR-1"]
        for item, req in (("leaf-1", "a:FR-2"), ("leaf-9", "a:FR-1")):
            with pytest.raises(PageScriptError, match="has no chip"):
                page.chip(item, req)
        with pytest.raises(PageScriptError, match="click or focus"):
            page.chip("leaf-1", "a:FR-1", "hover")


def test_key_dispatches_keydown(node, tmp_path):
    with open_page(chip_page(tmp_path)) as page:
        page.key("Escape")
        page.chip("leaf-2", "a:FR-2", "focus")
        page.key("Enter")
        page.key(" ")
        assert [e.text for e in page.query("#log li")] == [
            "keydown:Escape:none", "focusin:leaf-2/a:FR-2", "keydown:Enter:leaf-2/a:FR-2", "keydown: :leaf-2/a:FR-2"]


# Each edit button changes #kept its own way; drive("edit", name) clicks one.
IDENTITY_BODY = "\n".join([
    '<ul id="kept"><li>a</li><li>b</li></ul>',
    *[f'<button data-control="edit" data-value="{v}">{v}</button>' for v in ("append", "swap", "clone", "rewrite", "remove")],
])

IDENTITY_SCRIPT = "\n".join([
    'const kept = document.getElementById("kept");',
    'document.addEventListener("click", (e) => {',
    "  const button = e.target.closest('[data-control=\"edit\"]');",
    "  if (button === null) return;",
    "  const first = kept.firstElementChild;",
    '  const edit = button.getAttribute("data-value");',
    '  if (edit === "append") {',
    '    const li = document.createElement("li");',
    '    li.textContent = "c";',
    "    kept.appendChild(li);",
    '  } else if (edit === "swap") {',
    "    kept.insertBefore(first.nextElementSibling, first);",
    '  } else if (edit === "clone") {',
    "    kept.replaceChild(first.cloneNode(true), first);",
    '  } else if (edit === "rewrite") {',
    '    first.textContent = "rewritten";',
    '  } else if (edit === "remove") {',
    "    kept.lastElementChild.remove();",
    "  }",
    "});",
])


def test_remember_same_reports_node_identity(node, tmp_path):
    with open_page(write_page(tmp_path, hostile_page(body_extra=IDENTITY_BODY, script=IDENTITY_SCRIPT))) as page:
        assert page.remember("items", "#kept li") == 2
        # Text rewritten in place: still the same element.
        page.drive("edit", "rewrite")
        assert page.same("items")
        # An append: the new match holds a node the kept set lacks.
        page.drive("edit", "append")
        assert not page.same("items")
        # A second remember replaces the set under that name.
        assert page.remember("items", "#kept li") == 3
        assert page.same("items")
        # The order clause: same members, new order.
        page.drive("edit", "swap")
        assert not page.same("items")
        # The identity clause: an equal copy is a new node.
        assert page.remember("items", "#kept li") == 3
        page.drive("edit", "clone")
        assert not page.same("items")
        # The count clause: removing the last node leaves the new match a prefix of the kept
        # set, so only the length catches it.
        assert page.remember("items", "#kept li") == 3
        page.drive("edit", "remove")
        assert not page.same("items")
        # A refused remember leaves the earlier set in place: same answers from it, and an
        # edit turns it false, which an empty set never would.
        page.remember("items", "#kept li")
        with pytest.raises(PageScriptError, match="matches no element"):
            page.remember("items", "#none")
        assert page.same("items")
        page.drive("edit", "clone")
        assert not page.same("items")
        with pytest.raises(HarnessError, match="nothing remembered as"):
            page.same("never")


def test_drive_unknown_control_raises(node, tmp_path):
    with open_page(listener_page(tmp_path)) as page:
        with pytest.raises(PageScriptError, match="nosuch"):
            page.drive("nosuch", "1")


DISABLED_LANES = LISTENER_BODY.replace('<select data-control="lanes">', '<select data-control="lanes" disabled>')


@pytest.mark.parametrize("control,value,body,pattern", [
    ("lanes", "9", LISTENER_BODY, '"9"'),
    ("zoom", "none", LISTENER_BODY, '"none"'),
    ("detail", "leaf-9", LISTENER_BODY, '"leaf-9"'),
    ("lanes", "3", DISABLED_LANES, "is disabled"),
    ("lanes", "3", LISTENER_BODY + '\n<button data-control="lanes" data-value="3">3</button>', "is ambiguous"),
    ("bare", "x", LISTENER_BODY + '\n<div data-control="bare">x</div>', "is not a select"),
    ("lanes", "3", LISTENER_BODY + '\n<select data-control="lanes"><option value="3">3</option></select>',
     re.escape('control "lanes" is ambiguous')),
    ("zoom", "all", LISTENER_BODY + '\n<button data-control="zoom" data-value="all">all</button>',
     re.escape('control "zoom" is ambiguous')),
], ids=["option", "button", "item", "disabled_select", "ambiguous", "not_a_control", "two_selects",
        "two_buttons_one_value"])
def test_drive_unknown_value_raises(node, tmp_path, control, value, body, pattern):
    with open_page(listener_page(tmp_path, body)) as page:
        with pytest.raises(PageScriptError, match=pattern):
            page.drive(control, value)


@pytest.mark.parametrize("asynchronous", ["", "async "], ids=["sync", "async"])
def test_drive_listener_error_raises(node, tmp_path, asynchronous):
    script = f'document.addEventListener("click", {asynchronous}() => {{ throw new Error("gantry-listener-boom"); }});'
    body = '<button data-control="boom" data-value="x">b</button>'
    with open_page(write_page(tmp_path, hostile_page(body_extra=body, script=script))) as page:
        with pytest.raises(PageScriptError, match="gantry-listener-boom"):
            page.drive("boom", "x")


def test_drive_rejects_non_str(node, tmp_path):
    with open_page(listener_page(tmp_path)) as page:
        with pytest.raises(TypeError, match="lanes"):
            page.drive("lanes", 3)


GANTRY_TEST = "\n".join([
    "globalThis.gantryTest = Object.freeze({",
    '  pairs: (n) => new Map([["__proto__", n], ["b", 2.5], ["m", new Map([["k", true]])]]),',
    '  keys: (o) => Object.keys(o).join(",") + "|" + Array.isArray(o.list),',
    "  notfn: 3,",
    '  boom: () => { throw new Error("gantry-call-boom"); },',
    "  undef: () => undefined,",
    "  spin: () => { for (;;) {} },",
    '  rej: () => Promise.reject(new Error("gantry-later")),',
    '  bare: () => { throw "gantry-bare"; },',
    "  cyclic: () => { const o = {}; o.self = o; return o; },",
    '  getter: () => ({ get x() { throw new Error("gantry-getter-boom"); } }),',
    '  fakeMap: () => ({ [Symbol.toStringTag]: "Map" }),',
    "  shared: () => { const o = { a: 1 }; return [o, o]; },",
    "  args: function () { return arguments; },",
    "  revoked: () => { const r = Proxy.revocable({}, {}); r.revoke(); return r.proxy; },",
    "  deep: () => { let o = {}; for (let i = 0; i < 100000; i++) o = { o }; return o; },",
    '  timer: () => ({ get x() { return setTimeout(() => {}, 1); } }),',
    "  noIter: () => { const m = new Map([[1, 2]]); m[Symbol.iterator] = undefined; return m; },",
    "  forged: () => { const m = new Map([[1, 2]]); m[Symbol.iterator] = function* () { yield ['f', 9]; }; return m; },",
    '  late: () => ({ get x() { Promise.reject(new Error("gantry-late-getter")); return 1; } }),',
    "});",
])


def gantry_test_page(tmp_path):
    return write_page(tmp_path, hostile_page(script=GANTRY_TEST), name="functions.html")


def test_run_function_returns_map_pairs(node, tmp_path):
    got = run_function(gantry_test_page(tmp_path), "gantryTest.pairs", [1])
    assert got == [["__proto__", 1], ["b", 2.5], ["m", [["k", True]]]]


def test_run_function_args_in_page_realm(node, tmp_path):
    got = run_function(gantry_test_page(tmp_path), "gantryTest.keys", [{"__proto__": 1, "list": []}])
    assert got == "__proto__,list|true"


@pytest.mark.parametrize("name,pattern", [
    ("gantryTest.nosuch", "nosuch"),
    ("gantryTest.notfn", "is not a function"),
    ("gantryTest.boom", "gantry-call-boom"),
    ("gantryTest.undef", "JSON cannot carry"),
    ("gantryTest.bare", "threw gantry-bare"),
], ids=["nosuch", "notfn", "boom", "undef", "bare"])
def test_run_function_errors(node, tmp_path, name, pattern):
    with pytest.raises(PageScriptError, match=pattern):
        run_function(gantry_test_page(tmp_path), name)


@pytest.mark.parametrize("name,message", [
    ("cyclic", "run_function: gantryTest.cyclic returned a value JSON cannot carry at result.self: cycle"),
    ("getter", "run_function: gantryTest.getter returned a value that threw while it was read: Error: gantry-getter-boom"),
    ("fakeMap", 'run_function: gantryTest.fakeMap returned a value JSON cannot carry at result: object tagged "Map"'),
], ids=["cyclic", "getter", "fakeMap"])
def test_run_function_bad_return_is_page_error(node, tmp_path, name, message):
    with pytest.raises(PageScriptError, match="^" + re.escape(message) + "$"):
        run_function(gantry_test_page(tmp_path), "gantryTest." + name)


@pytest.mark.parametrize("name", ["revoked", "deep", "timer"])
def test_run_function_value_that_cannot_be_read_is_page_error(node, tmp_path, name):
    # A throw from the harness realm while reading the page's value is still the page's fault (#121).
    prefix = f"run_function: gantryTest.{name} returned a value that threw while it was read: "
    with pytest.raises(PageScriptError, match="^" + re.escape(prefix)):
        run_function(gantry_test_page(tmp_path), "gantryTest." + name)


@pytest.mark.parametrize("name", ["noIter", "forged"])
def test_run_function_map_reads_its_entries_not_its_iterator(node, tmp_path, name):
    assert run_function(gantry_test_page(tmp_path), "gantryTest." + name) == [[1, 2]]


def test_rejection_outside_a_step_goes_to_stderr(node, tmp_path):
    # A getter's rejection fires once the call's step has ended: no page holds it, so stderr says so (#121).
    driver = harness._Driver()
    try:
        reply = driver._request({"op": "call", "path": str(gantry_test_page(tmp_path)), "name": "gantryTest.late",
                                 "args": []})
        assert reply == {"x": 1}
        driver._request({"op": "version"})
        assert "unhandled rejection outside a step: Error: gantry-late-getter" in driver._stderr_text()
    finally:
        driver.stop()


def test_run_function_shared_value_encodes_twice(node, tmp_path):
    assert run_function(gantry_test_page(tmp_path), "gantryTest.shared") == [{"a": 1}, {"a": 1}]


def test_run_function_arguments_object_still_encodes(node, tmp_path):
    assert run_function(gantry_test_page(tmp_path), "gantryTest.args", [1, 2]) == {"0": 1, "1": 2}


def test_run_function_rejection_stays_with_its_call(node, tmp_path):
    page = gantry_test_page(tmp_path)
    with pytest.raises(PageScriptError, match="gantry-later"):
        run_function(page, "gantryTest.rej")
    # The rejection neither killed the shared driver nor reached the next call.
    assert run_function(page, "gantryTest.pairs", [1])[0] == ["__proto__", 1]


def test_shared_driver_recycles_after_timeout(node, tmp_path, monkeypatch):
    page = gantry_test_page(tmp_path)
    monkeypatch.setattr(harness, "REPLY_TIMEOUT", 2)
    with pytest.raises(HarnessError, match="no reply"):
        run_function(page, "gantryTest.spin")
    # The timeout times the spin only; the next call gets the usual one.
    monkeypatch.undo()
    assert run_function(page, "gantryTest.pairs", [1])[0] == ["__proto__", 1]


@pytest.mark.parametrize("reply_timeout,expected", [(300, 300), (2, 120)], ids=["reply_longer", "start_longer"])
def test_handshake_waits_the_longer_timeout(monkeypatch, reply_timeout, expected):
    waits = []

    class Recording:
        def get(self, timeout=None):
            waits.append(timeout)
            return b'{"ok": true, "result": {"node": "24.0.0"}}\n'

        def put(self, item):
            pass

    def fake_popen(*args, **kwargs):
        return SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(b""), poll=lambda: 0, kill=lambda: None,
                               wait=lambda timeout=None: 0)

    monkeypatch.setattr(harness, "node_status", lambda: None)
    monkeypatch.setattr(harness.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(harness, "queue", SimpleNamespace(Queue=Recording, Empty=queue.Empty))
    monkeypatch.setattr(harness, "REPLY_TIMEOUT", reply_timeout)
    assert harness.START_TIMEOUT == 120
    driver = harness._Driver()
    assert waits == [expected]
    driver.stop()


# --- CI and the end-to-end gate (#53) -----------------------------------------------------

WORKFLOW = ".github/workflows/test.yml"
# jsdom 30.1.3's engines floor (^24.15.0 on the 24 line).
NODE_FLOOR = (24, 15, 0)
# The pin form itself is test_workflow_pins.py's check; here only the action and its major.
SETUP_NODE_RE = re.compile(r"(?:- )?uses: actions/setup-node@\S+ # v(\d+)\.\d+\.\d+")


def workflow_lines():
    return [line.strip() for line in (ROOT / WORKFLOW).read_bytes().decode("utf-8").splitlines()]


def workflow_node_major():
    found = [line for line in workflow_lines() if line.startswith("node-version:")]
    assert len(found) == 1, found
    return int(re.fullmatch(r'node-version: "(\d+)"', found[0]).group(1))


def test_test_workflow_installs_node():
    lines = workflow_lines()
    steps = [
        lambda line: line.removeprefix("- ").startswith("uses: actions/setup-python@"),
        # A newer setup-node major (read from the pin's version comment) takes the same inputs.
        lambda line: (m := SETUP_NODE_RE.fullmatch(line)) is not None and int(m.group(1)) >= 4,
        lambda line: line == 'node-version: "24"',
        lambda line: line == "- run: npm ci --prefix tests/page_script",
        lambda line: line == "- run: python -m pytest -q -rs -n 4 --dist loadfile",
    ]
    at = -1
    for i, step in enumerate(steps):
        hits = [n for n, line in enumerate(lines) if n > at and step(line)]
        assert hits, f"step {i} missing or out of order"
        at = hits[0]
    assert "os: [ubuntu-latest, windows-latest]" in lines
    assert 'python: ["3.11", "3.x"]' in lines
    # The only conditional steps: the suite's own (#245), and the two Linux-only demo steps (#12): the
    # sample portfolio needs devagent's toolchain, and the console-script build reads that document.
    steps = _steps(read_workflow(markdown_text(ROOT / WORKFLOW)), "pytest")
    assert [(step["if"], step["run"]) for step in steps if "if" in step] == [
        *((step["if"], step["run"]) for step in SUITE_STEPS),
        ("runner.os == 'Linux'", "python tools/sample_portfolio.py"),
        ("runner.os == 'Linux'", "gantry build --config samples/gantry.sample.toml"),
    ]
    assert not [line for line in lines if "run:" in line and "&&" in line]


def test_driver_runs_pinned_node_major(node):
    version = node_version()
    assert re.fullmatch(r"\d+\.\d+\.\d+", version), version
    parts = tuple(int(p) for p in version.split("."))
    assert parts >= NODE_FLOOR, version
    if os.environ.get("CI"):
        assert parts[0] == workflow_node_major(), version


# Floors, not exact counts: raise them when adding tests to this module.
NODE_TESTS = 65
STATIC_TESTS = 140


@pytest.mark.parametrize("ci", [None, "", "true"], ids=["unset", "empty", "true"])
def test_node_gate_end_to_end(tmp_path, ci):
    code, cases = gate_run(tmp_path, ci)
    passed = [kind for kind, _ in cases].count("passed")
    others = [(kind, message) for kind, message in cases if kind != "passed"]
    if ci:
        # A setup-time pytest.fail is an <error> wrapping the reason (spike.md U7).
        assert all(kind in ("failure", "error") and NODE_MISSING + CI_SUFFIX in message for kind, message in others), others
        assert code == 1
    else:
        assert all(kind == "skipped" and message == NODE_MISSING for kind, message in others), others
        assert code == 0
    assert len(others) >= NODE_TESTS
    assert passed >= STATIC_TESTS


def test_open_page_without_node_is_harness_error(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    with pytest.raises(HarnessError, match=NODE_MISSING):
        with open_page(write_page(tmp_path, hostile_page())):
            pass


def test_driver_spawn_failure_is_harness_error(tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise PermissionError("node is not executable")

    monkeypatch.setattr(harness, "node_status", lambda: None)
    monkeypatch.setattr(harness.subprocess, "Popen", refuse)
    with pytest.raises(HarnessError, match="cannot start the page-script driver: node is not executable"):
        with open_page(write_page(tmp_path, hostile_page())):
            pass


@pytest.mark.parametrize("name,args", [(1, ()), ("gantryTest.pairs", "ab")], ids=["name", "args"])
def test_run_function_rejects_bad_arguments(tmp_path, name, args):
    with pytest.raises(TypeError, match="run_function"):
        run_function(tmp_path / "unused.html", name, args)
