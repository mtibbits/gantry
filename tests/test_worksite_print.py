"""How a worksite page prints (#208, docs/worksite-page.md#printing).

The print rules are CSS text: jsdom does no layout, so these tests pin the
rules and the fixtures the printed evidence is made from, and the evidence
itself is a browser print (tools/print_pages.mjs).
"""

import re

import helpers_portfolio as hp
from gantry.views.worksite import render_page
from page_safety import assert_page_safe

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
