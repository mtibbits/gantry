"""A machine's own link (#289): the `link` table of `[machine.<name>]`, and the page checkers' one place for it, beside
the machine's health on the lane board."""

import json
import re

import pytest

from gantry.config import ConfigError, LinkSettings, load_config
from gantry.views import nav
from helpers_config import write_config
from page_safety import assert_no_external_resources, check_machine_links, page_findings
from page_script.harness import open_page
from test_outside_links import (
    ADDRESS,
    ADDRESSES,
    ATTRS,
    BAD_ATTRS,
    HREF_LINE,
    HREF_VIOLATION,
    NEW_TAB_VIOLATIONS,
    NO_ADDRESS,
    anchor,
    html_page,
    in_bar,
    resource_lines,
    toml,
    violations,
)
from test_page_checkers import write_page

OTHER = "https://y.example/b"


# --- the config -----------------------------------------------------------------------


def machine(body="", *, name="tern"):
    return f'\n[machine.{name}]\nfile = "{name}.json"\n{body}'


def link_table(address, label="Dashboard", more=""):
    return f"\n[machine.tern.link]\nlabel = {toml(label)}\naddress = {toml(address)}\n{more}"


def test_a_machine_takes_a_link(tmp_path):
    table = machine() + link_table(ADDRESS) + machine(name="gannet")
    inline = machine(f'link = {{label = "Dashboard", address = "{ADDRESS}"}}\n') + machine(name="gannet")
    for n, tail in enumerate((table, inline)):
        config = load_config(write_config(tmp_path / str(n), tail=tail))
        assert config.machines["tern"].link == LinkSettings("Dashboard", ADDRESS, False)
        assert config.machines["gannet"].link is None
        assert config.links == ()


@pytest.mark.parametrize(("address", "accepted"), [row[1:] for row in ADDRESSES], ids=[row[0] for row in ADDRESSES])
def test_a_machines_link_has_the_bars_grammar(tmp_path, address, accepted):
    more = "allow_http = true\n" if address.startswith("http:") else ""
    path = write_config(tmp_path, tail=machine() + link_table(address, more=more))
    if accepted:
        assert load_config(path).machines["tern"].link.address == address
        return
    with pytest.raises(ConfigError) as refused:
        load_config(path)
    message = str(refused.value).removeprefix(str(path))
    assert "key 'machine.tern.link.address' must be an address such as " in message
    assert address not in message.replace("https://monitor.example/", "") and "hunter2" not in message


@pytest.mark.parametrize(("tail", "message"), [
    (link_table("http://garage:3000/secret-path"), "key 'machine.tern.link.address' is http: write https, or set "),
    (link_table("http://192.168.1.300/secret-path", more="allow_http = true\n"),
     "key 'machine.tern.link.address' has a host that ends in a number"),
    (link_table(ADDRESS, label="L" * 31), "key 'machine.tern.link.label' must be 1 to 30 printable characters"),
    (f'\n[machine.tern.link]\naddress = "{ADDRESS}"\n', "missing required key 'machine.tern.link.label'"),
    (link_table(ADDRESS, more="colour = 1\n"), "unknown key 'machine.tern.link.colour'"),
    (f'link = "{ADDRESS}"\n', "key 'machine.tern.link' must be a table"),
], ids=["http", "number-host", "long-label", "no-label", "unknown-key", "no-table"])
def test_a_machines_link_has_the_bars_rules(tmp_path, tail, message):
    path = write_config(tmp_path, tail=machine() + tail)
    with pytest.raises(ConfigError) as refused:
        load_config(path)
    said = str(refused.value).removeprefix(str(path))
    assert message in said and "secret-path" not in said and ADDRESS not in said


def test_the_bar_writes_its_link_as_before():
    link = LinkSettings("A & B", ADDRESS, False)
    written = nav.outside_link(link.label, link.address)
    assert written == ('<a href="https://x.example/a?b=1&amp;c=2" target="_blank" rel="noopener noreferrer" '
                       'aria-label="A &amp; B, outside link, opens in a new tab">A &amp; B \u2197\ufe0e</a>')
    assert nav.bar((), None, None, [link]) == f'<nav aria-label="Views">{written}</nav>'


# --- the checkers (docs/page-safety.md, "Outside links") --------------------------------


def health(content=None, *, classes="health h-up", word="<b>up</b>", tag="span"):
    return f'<{tag} class="{classes}">{word} {anchor() if content is None else content}</{tag}>'


def item(inside, n=0):
    ident = "" if n is None else f' id="machine-{n}"'
    return f"<li{ident}>gannet: {inside} (why)</li>"


def board(*items):
    return in_bar("") + f'<ul class="machines">{"".join(items)}</ul>'


# The accepted link in another place, as markup.
BAD_PLACES = {
    "in-the-bar": in_bar(anchor()),
    "in-main": in_bar("").replace("<main>", "<main>" + anchor()),
    "in-a-lane": in_bar("") + f'<section class="lane" id="lane-0">{health()}</section>',
    "directly-in-the-li": board(item(f"<b>up</b> {anchor()}")),
    "a-span-without-the-class": board(item(health(classes="healthy h-up"))),
    "another-element": board(item(health(tag="p"))),
    "before-the-word": board(item(f'<span class="health">{anchor()} <b>up</b></span>')),
    "after-no-word": board(item(health(word=""))),
    "after-a-blank-word": board(item(health(word="<b> </b>"))),
    "after-a-second-word": board(item(health(word="<b>up</b><b>down</b>"))),
    "after-a-word-with-markup": board(item(health(word="<b><i>up</i></b>"))),
    "after-loose-text": board(item(health(word="<b>up</b> hi"))),
    "after-another-link": board(item(health('<a href="index.html">x</a>' + anchor()))),
    "in-a-nested-span": board(item(health(f"<span>{anchor()}</span>"))),
    "in-a-span-in-a-span": board(item(f"<span>{health()}</span>")),
    "in-another-machines-line": board(item("up"), item(health(), 1)),
    "a-zero-before-the-number": board(item(health(), "00")),
    "no-number": board(item(health(), "x")),
    "no-id": board(item(health(), None)),
    "a-div-with-the-id": in_bar("") + f'<div id="machine-0">{health()}</div>',
}


def test_the_checker_takes_a_machines_link_beside_its_health():
    page = html_page(board(item(health()), item(health(""), 1), item(health(anchor(href=OTHER)), 2)))
    assert resource_lines(page, machine_links=[ADDRESS, None, OTHER]) == []
    assert page_findings(page) == []


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("name", BAD_PLACES)
def test_the_checker_refuses_a_machines_link_elsewhere(name):
    assert resource_lines(html_page(BAD_PLACES[name]), machine_links=[ADDRESS]) == [HREF_LINE]


@pytest.mark.verifies("gantry:QA-5")
@pytest.mark.parametrize("name", BAD_ATTRS)
def test_the_checker_refuses_a_machines_link_written_otherwise(name):
    page = html_page(board(item(health(anchor(**BAD_ATTRS[name])))))
    assert resource_lines(page, machine_links=[ADDRESS]) == [HREF_LINE]


@pytest.mark.verifies("gantry:QA-5")
def test_each_place_has_addresses_of_its_own():
    page = html_page(board(item(health())))
    for kwargs in ({}, {"links": [ADDRESS]}, {"machine_links": []}, {"machine_links": [None]},
                   {"machine_links": [OTHER, ADDRESS]}):
        assert resource_lines(page, **kwargs) == [HREF_LINE], kwargs
    assert resource_lines(html_page(in_bar(anchor())), machine_links=[ADDRESS]) == [HREF_LINE]
    both = html_page(board(item(health(anchor(href=OTHER)))).replace("</nav>", anchor() + "</nav>"))
    assert resource_lines(both, links=[ADDRESS], machine_links=[OTHER]) == []
    assert resource_lines(both, links=[OTHER], machine_links=[ADDRESS]) == [HREF_LINE] * 2


def test_check_machine_links_refuses():
    assert check_machine_links([ADDRESS, None, ADDRESS]) == (ADDRESS, None, ADDRESS)
    for bad in (ADDRESS, [3]):
        with pytest.raises(TypeError, match="machine_links"):
            check_machine_links(bad)
    for bad in ("javascript:x", ""):
        with pytest.raises(ValueError, match=re.escape(repr(bad))):
            check_machine_links([None, bad])
        with pytest.raises(ValueError):
            assert_no_external_resources(html_page(""), machine_links=[bad])


def live_page(tmp_path, *cases):
    """The page of the bodies of `cases`, each (body, changes to its link). The page's own script puts each link in
    place of its mark, so a static read sees none of them."""
    attrs = [[[k, v] for k, v in {**ATTRS, **changes}.items() if v is not None] for _, changes in cases]
    script = f"""
const marks = document.querySelectorAll(".mark");
{json.dumps(attrs)}.forEach((each, n) => {{
  const a = document.createElement("a");
  a.textContent = "x";
  for (const [name, value] of each) a.setAttribute(name, value);
  marks[n].replaceWith(a);
}});"""
    body = "".join(body for body, _ in cases)
    assert body.count(anchor()) == len(cases)
    page = html_page(body.replace(anchor(), '<i class="mark"></i>'), script)
    assert resource_lines(page) == []
    return write_page(tmp_path, page)


@pytest.mark.verifies("gantry:QA-5")
def test_the_harness_takes_the_same_places(node, tmp_path):
    more_after = item(health(anchor() + "<b>x</b>"), 1)
    with open_page(live_page(tmp_path, (board(item(health())), {}), (more_after, {}))) as page:
        assert violations(page, machine_links=[ADDRESS, ADDRESS]) == []


@pytest.mark.verifies("gantry:QA-5")
def test_the_harness_refuses_the_same_places(node, tmp_path):
    """Every refused link on one page, since each page is a process: with one of them accepted, the count is short."""
    assert next(iter(BAD_PLACES)) == "in-the-bar"  # the first nav is the bar
    places = [(body, {}) for body in BAD_PLACES.values()]
    written = [(board(item(health())), changes) for changes in BAD_ATTRS.values()]
    expected = [HREF_VIOLATION] * len(places + written) + NEW_TAB_VIOLATIONS * len(NO_ADDRESS)
    with open_page(live_page(tmp_path, *places, *written)) as page:
        assert sorted(violations(page, machine_links=[ADDRESS])) == sorted(expected)


def test_the_harness_takes_the_argument(node, tmp_path, monkeypatch):
    with open_page(live_page(tmp_path, (board(item("up"), item(health(), 1)), {}))) as page:
        assert violations(page, machine_links=[None, ADDRESS]) == []
        assert violations(page) == violations(page, links=[ADDRESS]) == [HREF_VIOLATION]
        assert violations(page, machine_links=[ADDRESS]) == [HREF_VIOLATION]
        sent = []
        monkeypatch.setattr(page, "_request", sent.append)
        for bad, error in ((ADDRESS, TypeError), ([3], TypeError), (["javascript:x"], ValueError)):
            with pytest.raises(error):
                page.planted_nodes([], machine_links=bad)
    assert sent == []
