"""The installation's own links (#293): the `[[link]]` list, the address grammar, the page
checkers' one exception for them, and the links in the navigation bar."""

import json
import re
import socket
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

import pytest

import page_safety
from gantry import links
from gantry.build import build_all, write_all
from gantry.config import ADDRESS_MAX, CONFIG_VERSION, ConfigError, LinkSettings, load_config
from gantry.render import sheet
from gantry.views import nav
from helpers_config import page_links, run_main, write_config
from page_safety import (
    CHARSET_META,
    CSP_META,
    HOSTILE,
    assert_no_external_resources,
    assert_page_safe,
    check_links,
    page_findings,
)
from page_script.harness import open_page, run_function
from sample_roles import BUSY, LOOK_BACKS, SAMPLE_LINK
from test_build import written_pages
from test_nav import ALL_VIEWS, bars, block, sample_pages, spy, two_sites  # noqa: F401  # sample_pages is a fixture
from test_page_checkers import write_page
from test_worksite_page import find, text_of, tree

SL = "/"
PROTOCOL_RELATIVE = SL * 2 + "x.example/a"
FILE_URL = "file" + ":" + SL * 3 + "x.html"
ROOT_RELATIVE = SL + "x.html"
ARABIC_ONE = chr(0x661)

# (id, address, accepted): the outside-link address grammar, which both checkers and the config share.
ADDRESSES = [
    ("no-path", "https://x.example", True),
    ("no-path-slash", "https://x.example/", True),
    ("path", "https://x.example/a/b.html", True),
    ("path-slash", "https://x.example/a/", True),
    ("query-no-path", "https://x.example?a=1", True),
    ("query-after-slash", "https://x.example/?a=1", True),
    ("path-and-query", "https://x.example/a?view=all&range=day-1_2.3~4", True),
    ("http-host-port", "http://garage:3000", True),
    ("port-max", "https://x.example:65535/a", True),
    ("xn-host", "https://xn--bcher-kva.example/a", True),
    ("three-dots", "https://x.example/...", True),
    ("dot-name", "https://x.example/.well-known/a", True),
    ("javascript", "javascript:alert(1)", False),
    ("data", "data:text/html,x", False),
    ("file", FILE_URL, False),
    ("relative", "x.html", False),
    ("root-relative", ROOT_RELATIVE, False),
    ("protocol-relative", PROTOCOL_RELATIVE, False),
    ("user", "https://me@x.example/a", False),
    ("user-and-password", "https://me:hunter2@x.example/a", False),
    ("leading-space", " https://x.example/a", False),
    ("trailing-newline", "https://x.example/a\n", False),
    ("tab-inside", "https://x.example/a\tb", False),
    ("c1-control", "https://x.example/a" + chr(0x85), False),
    ("upper-scheme", "HTTPS://x.example/a", False),
    ("upper-host", "https://X.example/a", False),
    ("empty-host", "https://", False),
    ("empty-host-label", "https://x..example/a", False),
    ("port-0", "https://x.example:0/a", False),
    ("port-leading-zero", "https://x.example:08443/a", False),
    ("port-65536", "https://x.example:65536/a", False),
    ("two-slashes-no-path", "https://x.example" + SL * 2, False),
    ("two-slashes-after-path", "https://x.example/a" + SL * 2, False),
    ("empty-segment", "https://x.example/a" + SL * 2 + "b", False),
    ("dot-last", "https://x.example/a/.", False),
    ("dots-last", "https://x.example/a/..", False),
    ("dots-middle", "https://x.example/a/../b", False),
    ("dots-slash", "https://x.example/../", False),
    ("dots-before-query", "https://x.example/..?a=1", False),
    ("percent-dots", "https://x.example/%2e%2e/a", False),
    ("fragment", "https://x.example/a#b", False),
    ("empty-query", "https://x.example/a?", False),
    ("query-quote", 'https://x.example/a?b="', False),
    ("query-single-quote", "https://x.example/a?b='", False),
    ("query-space", "https://x.example/a?b= c", False),
    ("query-less-than", "https://x.example/a?b=<", False),
    ("query-backslash", "https://x.example/a?b=" + chr(92), False),
    ("query-percent", "https://x.example/a?b=%20", False),
    ("query-slash", "https://x.example/a?b=/", False),
    ("query-second-mark", "https://x.example/a?b=1?c", False),
    ("non-ascii-digit-port", "https://x.example:8" + ARABIC_ONE, False),
    ("non-ascii-digit-path", "https://x.example/" + ARABIC_ONE, False),
]
ACCEPTED = [address for _, address, ok in ADDRESSES if ok]
REFUSED = [address for _, address, ok in ADDRESSES if not ok]


def toml(text):
    """`text` as a TOML basic string: every character but a printable ASCII one escaped."""
    return '"' + "".join(c if " " <= c <= "~" and c not in '"\\' else f"\\U{ord(c):08x}" for c in text) + '"'


def link_tables(*links):
    """`[[link]]` tables, one per (label, address)."""
    return "".join(f"\n[[link]]\nlabel = {toml(label)}\naddress = {toml(address)}\n"
                   + ("allow_http = true\n" if address.startswith("http:") else "") for label, address in links)


# --- the config list ------------------------------------------------------------------


@pytest.mark.parametrize(("address", "accepted"), [row[1:] for row in ADDRESSES], ids=[row[0] for row in ADDRESSES])
def test_config_reads_the_table(tmp_path, address, accepted):
    path = write_config(tmp_path, tail=link_tables(("A page", address)))
    if accepted:
        assert load_config(path).links == (LinkSettings("A page", address, address.startswith("http:")),)
        return
    with pytest.raises(ConfigError) as refused:
        load_config(path)
    message = str(refused.value).removeprefix(str(path))
    assert "key 'link[1].address' must be an address such as " in message
    # The message's own example is an address too.
    assert address not in message.replace("https://monitor.example/", "") and "hunter2" not in message


def test_http_needs_allow_http(tmp_path):
    table = '\n[[link]]\nlabel = "Garage"\naddress = "http://garage:3000/secret-path"\n'
    for name, tail in (("absent", ""), ("false", "allow_http = false\n")):
        with pytest.raises(ConfigError, match=r"key 'link\[1\]\.address' is http: write https, or set allow_http = true "
                                             "in this table") as refused:
            load_config(write_config(tmp_path / name, tail=table + tail))
        assert "secret-path" not in str(refused.value)
    (link,) = load_config(write_config(tmp_path / "true", tail=table + "allow_http = true\n")).links
    assert link == LinkSettings("Garage", "http://garage:3000/secret-path", True)


@pytest.mark.parametrize(("host", "accepted"), [
    ("192.168.1.30", True), ("0.0.0.0", True), ("nas2", True), ("2.garage", True), ("192.168.1.300", False),
    ("1.2.3.4.5", False), ("1.2.3", False), ("garage.2", False), ("999", False), ("0x7f.1", False), ("a.0x1f", False),
    ("192.168.01.30", False)])
def test_a_host_that_ends_in_a_number(tmp_path, host, accepted):
    """A browser reads such a host as an IPv4 address: it refuses a bad one, and turns a short one into another host."""
    config = write_config(tmp_path, tail=link_tables(("A page", f"http://{host}:3000/secret-path")))
    if accepted:
        assert load_config(config).links[0].address == f"http://{host}:3000/secret-path"
        return
    with pytest.raises(ConfigError, match=r"key 'link\[1\]\.address' has a host that ends in a number"
                                          r" but is not an IP address of four numbers from 0 to 255$") as refused:
        load_config(config)
    assert "secret-path" not in str(refused.value)


def test_links_load_in_order(tmp_path):
    assert load_config(write_config(tmp_path / "none")).links == ()
    assert load_config(write_config(tmp_path / "empty", link="[]")).links == ()
    longest = "https://x.example/" + "a" * (ADDRESS_MAX - len("https://x.example/"))
    assert len(longest) == ADDRESS_MAX == 2048
    eight = [(f"Page {n}", f"https://x.example/{n}") for n in range(7)] + [("L" * 30, longest)]
    config = load_config(write_config(tmp_path / "eight", tail=link_tables(*eight)))
    assert [(link.label, link.address) for link in config.links] == eight
    assert config.config_version == CONFIG_VERSION == 2
    inline = 'link = [{label = "Page 0", address = "https://x.example/0"}]\n'
    assert load_config(write_config(tmp_path / "inline", tail=inline)).links == config.links[:1]


def test_pattern_is_linear():
    for worst in ("https://" + "a." * 50000 + "!", "https://x.example" + "/a" * 50000 + "!",
                  "https://x.example/" + "." * 100000 + "!", "https://x.example?" + "a" * 100000 + "!",
                  "https://" + "a" * 100000 + "!"):
        start = time.process_time()
        assert links.ADDRESS_RE.fullmatch(worst) is None
        assert time.process_time() - start < 2


# --- the page checkers (docs/page-safety.md, "Outside links") --------------------------

ADDRESS = "https://x.example/a?b=1&c=2"
ATTRS = {"href": ADDRESS, "target": "_blank", "rel": "noopener noreferrer"}
NBSP, CONTROL = chr(0xa0), chr(1)
HREF_LINE = "href on <a> is not empty or a #fragment (line 1)"


def html_page(body, script=""):
    """A one-line page, so that every finding is on line 1."""
    script = f'<script id="gantry-page">{script}</script>' if script else ""
    return (f'<!doctype html><html lang="en"><head>{CHARSET_META}{CSP_META}<title>x</title></head>'
            f"<body>{body}{script}</body></html>")


def anchor(**changes):
    """The accepted link with some attributes changed; None drops one."""
    attrs = {**ATTRS, **changes}
    written = "".join(f' {k}="{v.replace("&", "&amp;")}"' for k, v in attrs.items() if v is not None)
    return f"<a{written}>x</a>"


def in_bar(content):
    return f'<nav aria-label="Views"><a href="index.html">Index</a>{content}</nav><main></main>'


def resource_lines(page, **kwargs):
    try:
        assert_no_external_resources(page, **kwargs)
    except AssertionError as error:
        return [line.strip() for line in str(error).split("\n")[1:]]
    return []


# One change each from the accepted link in the bar: its attributes.
BAD_ATTRS = {
    "another-address": {"href": "https://x.example/b"},
    "leading-space": {"href": " " + ADDRESS},
    "leading-control": {"href": CONTROL + ADDRESS},
    "upper-case-scheme": {"href": ADDRESS.replace("https", "HTTPS")},
    "no-target": {"target": None},
    "target-self": {"target": "_self"},
    "no-rel": {"rel": None},
    "only-noopener": {"rel": "noopener"},
    "only-noreferrer": {"rel": "noreferrer"},
    "no-break-space": {"rel": "noopener" + NBSP + "noreferrer"},
}
# The accepted link in the wrong place, as markup.
BAD_PLACES = {
    "in-main": in_bar("").replace("<main>", "<main>" + anchor()),
    "after-the-bar": in_bar("").replace("</nav>", "</nav>" + anchor()),
    "second-nav": in_bar("").replace("</nav>", "</nav><nav>" + anchor() + "</nav>"),
    "in-a-span": in_bar("<span>" + anchor() + "</span>"),
    "in-an-svg": in_bar("<svg>" + anchor() + "</svg>"),
    "after-an-unclosed-a": in_bar('<a href="week.html">' + anchor()),
    "text-before-the-bar": "hi" + in_bar(anchor()),
}
# A browser opens the body at the first content after the head, wherever the page writes <body>.
BEFORE_THE_BODY = ("<main>m</main>", "<div></div>", "hi", "<!-- c -->")
REFUSED_PAGES = {**{name: in_bar(anchor(**change)) for name, change in BAD_ATTRS.items()}, **BAD_PLACES}
# The address on another element, after the accepted link in the bar.
OTHER_ELEMENTS = {"img": "src", "link": "href", "form": "action"}


def test_one_pattern():
    assert page_safety.ADDRESS_PATTERN == links.ADDRESS_PATTERN
    for name, address, accepted in ADDRESSES:
        assert (re.fullmatch(page_safety.ADDRESS_PATTERN, address) is not None) == accepted, name


def test_pattern_in_javascript(node, tmp_path):
    judge = ('globalThis.gantryTest = { judge: (p, xs) => '
             'xs.map((x) => new RegExp("^(?:" + p + ")$").test(x)) };')
    page = write_page(tmp_path, html_page("", judge))
    answers = run_function(page, "gantryTest.judge",
                           args=(page_safety.ADDRESS_PATTERN, [address for _, address, _ in ADDRESSES]))
    assert dict(zip([row[0] for row in ADDRESSES], answers, strict=True)) == {row[0]: row[2] for row in ADDRESSES}


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("change", [{}, {"rel": "noreferrer noopener"}, {"href": "https://x.example"},
                                    {"href": "http://garage:3000"}], ids=["query", "rel-order", "no-path", "http"])
def test_checker_takes_a_configured_address_in_the_bar(change):
    page = html_page("\n" + in_bar(anchor(**change)))
    assert resource_lines(page, links=[{**ATTRS, **change}["href"]]) == []
    assert page_findings(page) == []


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("name", REFUSED_PAGES)
def test_checker_refuses(name):
    assert resource_lines(html_page(REFUSED_PAGES[name]), links=[ADDRESS]) == [HREF_LINE]


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("before", BEFORE_THE_BODY)
def test_checker_refuses_a_bar_after_other_content(before):
    page = html_page(in_bar(anchor()))
    assert resource_lines(page.replace("<body>", "\n<body>"), links=[ADDRESS]) == []
    assert resource_lines(page.replace("<body>", before + "<body>"), links=[ADDRESS]) == [HREF_LINE]


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("inside", ["<main>m</main>", "<div></div>", "<p>x</p>", "hi", "</br>", "</head>hi"])
def test_checker_refuses_a_bar_after_content_in_the_head(inside):
    page = html_page(in_bar(anchor()))
    fine = "<style>b { color: red }</style>\n<!-- c -->\n"
    assert resource_lines(page.replace("</head>", fine + "</head>"), links=[ADDRESS]) == []
    assert resource_lines(page.replace("</head>", inside + "</head>"), links=[ADDRESS]) == [HREF_LINE]


@pytest.mark.parametrize("href", ["index.html", "#leaf", "", None, " " + ADDRESS, "javascript:x"])
def test_new_tab_attributes_need_an_address(href):
    page = html_page(in_bar(anchor(href=href)))
    assert [(f.rule, f.tag, f.attr) for f in page_findings(page)] == NEW_TAB_VIOLATIONS


@pytest.mark.parametrize(("tag", "attr"), OTHER_ELEMENTS.items())
def test_checker_refuses_the_address_on_another_element(tag, attr):
    page = html_page(in_bar(anchor() + f'<{tag} {attr}="{ADDRESS.replace("&", "&amp;")}">'))
    assert resource_lines(page, links=[ADDRESS]) == [HREF_LINE.replace("href on <a>", f"{attr} on <{tag}>")]


@pytest.mark.verifies("gantry:QA-5")
def test_no_addresses_refuses_every_absolute_link():
    page = html_page(in_bar(anchor()))
    assert resource_lines(page) == resource_lines(page, links=[]) == [HREF_LINE]


def test_check_links_refuses():
    assert check_links([ADDRESS, ADDRESS]) == frozenset({ADDRESS})
    for bad in (ADDRESS, [3], [None]):
        with pytest.raises(TypeError, match="links"):
            check_links(bad)
    for bad in ("javascript:x", "index.html", ""):
        with pytest.raises(ValueError, match=re.escape(repr(bad))):
            check_links([ADDRESS, bad])
        with pytest.raises(ValueError):
            assert_no_external_resources(html_page(""), links=[bad])


# Where the page's script puts the link `a`; `nav` is the bar and `main` follows it.
LIVE_PLACES = {
    "in-main": "main.append(a);",
    "after-the-bar": "nav.after(a);",
    "second-nav": 'const second = document.createElement("nav"); nav.after(second); second.append(a);',
    "in-a-span": 'const span = document.createElement("span"); nav.append(span); span.append(a);',
    "in-an-svg": 'const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");'
                 " nav.append(svg); svg.append(a);",
    "in-an-a": 'const outer = document.createElement("a"); nav.append(outer); outer.append(a);',
    "text-before-the-bar": 'nav.before("hi"); nav.append(a);',
}
HREF_VIOLATION = ("href", "a", "href")
NEW_TAB_VIOLATIONS = [("attribute", "a", "target"), ("attribute", "a", "rel")]
# These changes leave no address in the href, so the new-tab attributes go too.
NO_ADDRESS = ("leading-space", "leading-control", "upper-case-scheme")
LIVE = {
    "accepted": (ATTRS, "nav.append(a);", []),
    "accepted-after-space": (ATTRS, 'nav.before("\\n "); nav.append(a);', []),
    **{name: ({**ATTRS, **change}, "nav.append(a);", [HREF_VIOLATION] + NEW_TAB_VIOLATIONS * (name in NO_ADDRESS))
       for name, change in BAD_ATTRS.items()},
    **{name: (ATTRS, place, [HREF_VIOLATION]) for name, place in LIVE_PLACES.items()},
    "javascript": ({"href": "javascript:x"}, "main.append(a);", [HREF_VIOLATION]),
    "relative-in-a-new-tab": ({**ATTRS, "href": "index.html"}, "nav.append(a);", NEW_TAB_VIOLATIONS),
    # The page rules already refuse these elements; only an href gets the href rule as well.
    "img": (ATTRS, "nav.append(a); other('img', 'src');", [("tag", "img", None), ("attribute", "img", "src")]),
    "form": (ATTRS, "nav.append(a); other('form', 'action');",
             [("tag", "form", None), ("attribute", "form", "action")]),
    "link": (ATTRS, "nav.append(a); other('link', 'href');", [("tag", "link", None), ("href", "link", "href")]),
}


def live_page(tmp_path, attrs, place):
    """A page whose own script builds the link, so a static read sees none of it."""
    script = f"""
const nav = document.querySelector("nav"), main = document.querySelector("main");
const a = document.createElement("a");
a.textContent = "x";
for (const [name, value] of {json.dumps([[k, v] for k, v in attrs.items() if v is not None])}) a.setAttribute(name, value);
function other(tag, name) {{
  const el = document.createElement(tag);
  el.setAttribute(name, a.getAttribute("href"));
  nav.append(el);
}}
{place}"""
    page = html_page(in_bar(""), script)
    assert resource_lines(page) == []
    return write_page(tmp_path, page)


def violations(page, **kwargs):
    return [(v["rule"], v["tag"], v["attr"]) for v in page.planted_nodes([], **kwargs).violations]


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("name", LIVE)
def test_harness_checks_live_hrefs(node, tmp_path, name):
    attrs, place, expected = LIVE[name]
    with open_page(live_page(tmp_path, attrs, place)) as page:
        assert violations(page, links=[ADDRESS]) == expected


def test_harness_links_argument(node, tmp_path, monkeypatch):
    with open_page(live_page(tmp_path, *LIVE["accepted"][:2])) as page:
        assert violations(page) == violations(page, links=[]) == [HREF_VIOLATION]
        # A bad list is refused before anything is sent to the driver.
        sent = []
        monkeypatch.setattr(page, "_request", sent.append)
        for bad, error in ((ADDRESS, TypeError), ([3], TypeError), (["javascript:x"], ValueError)):
            with pytest.raises(error):
                page.planted_nodes([], links=bad)
    assert sent == []


# --- the links in the bar --------------------------------------------------------------

NOW = datetime(2026, 1, 21, 12, 0, tzinfo=timezone.utc)
TWO = (("Monitoring", ADDRESS), ("Garage", "http://garage:3000"))


def installation(folder, *own):
    """two_sites with look-back pages, and a `[[link]]` table per (label, address)."""
    config = two_sites(folder)
    config.write_bytes(config.read_bytes() + ("\n[look_back]\nweeks = 1\n" + link_tables(*own)).encode("utf-8"))
    return config


def built(config):
    write_all(build_all(load_config(config), now=NOW))
    return written_pages(config.parent / "out")


def outside_links(page):
    """[(visible words, spoken words, address)] of the outside links, which end the page's one bar."""
    t = tree(page)
    (bar,) = bars(t)
    entries = [(text_of(t, i), t.elements[i]["attrs"]) for i in find(t, "a", within=bar)]
    found = [(text, attrs["aria-label"], attrs["href"]) for text, attrs in entries if "target" in attrs]
    assert found == [(text, attrs.get("aria-label"), attrs["href"]) for text, attrs in entries[len(entries) - len(found):]]
    return found


def shown(*own):
    return [(label + nav.OUTSIDE_MARK, label + nav.OUTSIDE_WORDS, address) for label, address in own]


@pytest.mark.verifies("gantry:QA-5")
def test_hostile_labels_on_every_page(tmp_path):
    labels = [h for h in HOSTILE if 1 <= len(h) <= 30 and h.isprintable() and h == h.strip()]
    assert len(labels) == 7
    own = [(label, f"https://x.example/{n}?a=1&b=2") for n, label in enumerate([*labels, nav.SLOT])]
    pages = built(installation(tmp_path, *own))
    weeks = [rel for rel in pages if rel.startswith("look-back-week-")]
    assert len(weeks) == 2
    assert sorted(pages) == sorted(["sites/alpha.html", "sites/beta.html", *ALL_VIEWS, *weeks])
    for rel, page in pages.items():
        assert outside_links(page) == shown(*own), rel
        assert_page_safe(page, [])
        assert_no_external_resources(page, links=[address for _, address in own], page_name=rel)


def test_only_the_bar_changes(tmp_path):
    without = built(installation(tmp_path / "without"))
    pages = built(installation(tmp_path / "with", *TWO))
    assert pages.keys() == without.keys()
    added = nav.bar((), None, None, load_config(tmp_path / "with" / "gantry.toml").links)
    added = added.removeprefix(f'<nav aria-label="{nav.LABEL}">').removesuffix("</nav>")
    for rel, page in pages.items():
        assert page.count(added) == page.count(sheet(nav.OUTSIDE_SHEET)) == 1, rel
        assert page.replace(added, "").replace(sheet(nav.OUTSIDE_SHEET), "") == without[rel], rel


def test_a_site_build_has_no_outside_link(tmp_path):
    config = installation(tmp_path, *TWO)
    assert run_main("--config", str(config), "--site", "alpha")[0] == 0
    page = (tmp_path / "out" / "sites" / "alpha.html").read_bytes().decode("utf-8")
    assert "<nav" not in page and "x.example" not in page and "garage:3000" not in page


def test_links_survive_a_failed_view(tmp_path, monkeypatch):
    """One page cannot be written and one cannot be rendered: the others keep the links."""
    config = installation(tmp_path, *TWO)
    block(tmp_path / "out", "sites/beta.html")
    spy(monkeypatch, {"week.html": lambda n: ValueError("x")})
    pages = built(config)
    assert {"sites/alpha.html", "index.html"} <= pages.keys()
    assert not {"sites/beta.html", "week.html"} & pages.keys()
    assert {rel: outside_links(page) for rel, page in pages.items()} == dict.fromkeys(pages, shown(*TWO))


def test_the_build_opens_no_address(tmp_path, monkeypatch):
    def refused(*args, **kwargs):
        raise AssertionError("the build opened a connection")

    monkeypatch.setattr(socket.socket, "connect", refused)
    monkeypatch.setattr(socket, "getaddrinfo", refused)
    code, _, stderr = run_main("--config", str(installation(tmp_path, *TWO)))
    assert code == 0, stderr


# --- the demo ----------------------------------------------------------------------------


def test_sample_pages_link_outside_once(sample_pages):
    """Every page of the sample build links one address outside, the sample's own on a reserved host."""
    _, pages = sample_pages
    assert len(pages) == 10 + len(LOOK_BACKS) == 15
    for rel, page in pages.items():
        away = [href for href in page_links(page) if urlsplit(href).scheme or href.startswith(SL)]
        assert away == [SAMPLE_LINK[1]], rel
        assert outside_links(page) == shown(SAMPLE_LINK), rel
    assert urlsplit(SAMPLE_LINK[1]).hostname.endswith(".example")


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("rel", [f"sites/{BUSY}.html", "lanes.html"])
def test_sample_pages_pass_the_harness(node, sample_pages, rel):
    out, _ = sample_pages
    # The lane board's script runs a timer, which the harness allows only on a controlled clock.
    with open_page(out / rel, clock=datetime(2026, 1, 20, tzinfo=timezone.utc)) as page:
        assert violations(page, links=[SAMPLE_LINK[1]]) == []
        assert violations(page) == [HREF_VIOLATION]
