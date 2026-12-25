"""The navigation bar and the order a full build renders and writes its views in (#292)."""

import re

import pytest

import helpers_portfolio as hp
from gantry import build
from gantry.build import build_all, write_all
from gantry.config import LinkSettings, load_config
from gantry.render import embed_json, esc
from gantry.render import sheet
from gantry.views import daily, lanes, nav, rtm, strategic, week
from helpers_config import copy_samples, lands, page_links, run_main, write_site_tree
from page_safety import RULES, assert_page_safe
from sample_roles import LOOK_BACKS, SAMPLE_LINK
from test_build import view_links, written_pages
from test_leaf_pane import blocks, media, rule
from test_rtm import index_items
from test_samples import ROOT
from test_worksite_page import by_id, find, tree

# The views write_all renders: {file: (the module it calls the renderer through, the renderer)}.
RENDERERS = {
    "daily.html": (daily, "render_daily"),
    "week.html": (week, "render_week"),
    "lanes.html": (lanes, "render_lanes"),
    "strategic.html": (strategic, "render_strategic"),
    "rtm.html": (rtm, "render_rtm"),
    "index.html": (build, "render_index"),
}


ALL_VIEWS = tuple(file for file, _ in nav.VIEWS)
LANES = b"""lane_plan_version = 1

[[lane]]
name = "first"
machine = "gannet"
sites = ["alpha"]
issues = ["Issue-1"]

[[lane]]
name = "second"
machine = "gannet"
sites = ["beta"]
issues = ["Issue-1"]
"""


def two_sites(tmp_path):
    """The config of an installation with two built sites, alpha and beta, and a lane on each, so that every
    view renders; its output is <tmp_path>/out."""
    page = hp.fixture_source("page")
    config = write_site_tree(tmp_path, {"alpha": page, "beta": page}, tail='[machine.gannet]\nfile = "gannet.json"\n',
                             lane_plan='"lanes.toml"')
    (tmp_path / "lanes.toml").write_bytes(LANES)
    return config


def block(out, file):
    """Put a folder where the build writes `file`, so that one write fails."""
    (out / file).mkdir(parents=True)


def spy(monkeypatch, raises=None):
    """The events of a build, in order: a view's file when it is rendered, ("write", name) when a file is.
    `raises` is {file: function of the call's number, from 1}: the exception that call raises, or None."""
    events = []
    raises = raises or {}

    def wrap(file, module, name):
        real = getattr(module, name)

        def rendered(*args, **kwargs):
            events.append(file)
            error = raises[file](events.count(file)) if file in raises else None
            if error is not None:
                raise error
            return real(*args, **kwargs)

        monkeypatch.setattr(module, name, rendered)

    for file, (module, name) in RENDERERS.items():
        wrap(file, module, name)
    real_write = build.write_confined

    def write(roots, path, data, **kwargs):
        events.append(("write", path.name))
        return real_write(roots, path, data, **kwargs)

    monkeypatch.setattr(build, "write_confined", write)
    return events


def counts(events):
    return {file: events.count(file) for file in RENDERERS}


def read(out, file):
    return (out / file).read_bytes().decode("utf-8")


def bars(t):
    """The bars on a page: its nav elements."""
    return find(t, "nav")


def bar_links(page):
    """[(href, aria-current or None)] of the page's one bar."""
    t = tree(page)
    (bar,) = bars(t)
    return [(t.elements[i]["attrs"]["href"], t.elements[i]["attrs"].get("aria-current")) for i in find(t, "a", within=bar)]


def bar_files(page):
    """The views the page's bar links, whichever folder the page is in."""
    return [href.removeprefix("../") for href, _ in bar_links(page)]


# --- every view is rendered before a page is written ----------------------------------


def test_every_view_renders_before_any_page_is_written(tmp_path, monkeypatch):
    config = two_sites(tmp_path)
    events = spy(monkeypatch)
    assert run_main("--config", str(config))[0] == 0
    writes = [i for i, event in enumerate(events) if isinstance(event, tuple)]
    renders = [i for i, event in enumerate(events) if not isinstance(event, tuple)]
    assert ("write", "alpha.html") in events
    assert max(renders) < min(writes)


def test_clean_build_renders_each_view_once(tmp_path, monkeypatch):
    config = two_sites(tmp_path)
    events = spy(monkeypatch)
    assert run_main("--config", str(config))[0] == 0
    assert counts(events) == dict.fromkeys(RENDERERS, 1)
    # The control for the test below: a clean build's index links beta's page.
    assert any(href.startswith("sites/beta.html") for href in page_links(read(tmp_path / "out", "index.html")))


def test_site_write_failure_renders_the_views_again(tmp_path, monkeypatch):
    config = two_sites(tmp_path)
    out = tmp_path / "out"
    block(out, "sites/beta.html")
    events = spy(monkeypatch)
    assert run_main("--config", str(config))[0] == 0
    assert counts(events) == dict.fromkeys(RENDERERS, 2)
    for file in RENDERERS:
        assert not [href for href in page_links(read(out, file)) if href.startswith("sites/beta.html")], file


@pytest.mark.parametrize("file, code", [("week.html", 1), ("lanes.html", 1), ("strategic.html", 1), ("rtm.html", 0)])
def test_second_render_failure_is_reported(tmp_path, monkeypatch, file, code):
    config = two_sites(tmp_path)
    out = tmp_path / "out"
    block(out, "sites/beta.html")
    events = spy(monkeypatch, {file: lambda n: ValueError("again") if n == 2 else None})
    got, _, stderr = run_main("--config", str(config))
    assert got == code
    assert counts(events)[file] == 2
    assert f"cannot render {file}: ValueError: again" in stderr
    assert not (out / file).exists()
    listed = [href for _, href in view_links(out)]
    others = [name for name in RENDERERS if name not in (file, "index.html")]
    assert sorted(listed) == sorted(others)
    assert all((out / name).is_file() for name in others)
    # The pages written before it failed already link it, so every bar keeps the link.
    assert {rel: bar_files(text) for rel, text in written_pages(out).items()} == dict.fromkeys(
        ["sites/alpha.html", "index.html", *others], list(ALL_VIEWS))


def test_first_render_failure_is_not_retried(tmp_path, monkeypatch):
    config = two_sites(tmp_path)
    block(tmp_path / "out", "sites/beta.html")
    events = spy(monkeypatch, {"week.html": lambda n: ValueError("once") if n == 1 else None})
    result, _, index_error = write_all(build_all(load_config(config)))
    assert index_error is None
    assert events.count("week.html") == 1
    assert result.week_error == "cannot render week.html: ValueError: once"
    assert not (tmp_path / "out" / "week.html").exists()


@pytest.mark.parametrize("file", ["rtm.html", "rtm.csv"])
def test_index_keeps_its_list_when_the_matrix_is_not_written(tmp_path, file):
    config = two_sites(tmp_path)
    out = tmp_path / "out"
    block(out, file)
    assert run_main("--config", str(config))[0] == 0
    *others, last = [text for text, _ in index_items(out)]
    assert others == [daily.LINK[0], week.LINK[0], lanes.LINK[0], strategic.VIEW_LINK[0]]
    assert last.startswith(f"RTM not built: cannot write {file}: ")
    t = tree(read(out, "index.html"))
    assert find(t, None, within=by_id(t, "headline"))


def test_index_first_render_error_stands(tmp_path, monkeypatch):
    config = two_sites(tmp_path)
    out = tmp_path / "out"
    block(out, "sites/beta.html")
    events = spy(monkeypatch, {"index.html": lambda n: OSError(5, "first") if n == 1 else None})
    result, written, index_error = write_all(build_all(load_config(config)))
    assert events.count("index.html") == 1
    assert "first" in index_error
    assert not (out / "index.html").exists()
    assert [path.name for path in written] == ["alpha.html", "daily.html", "week.html", "lanes.html", "strategic.html",
                                                  "rtm.html", "rtm.csv"]
    others = [view for view in ALL_VIEWS if view != "index.html"]
    assert list(result.views) == others
    assert {rel: bar_files(text) for rel, text in written_pages(out).items()} == dict.fromkeys(
        ["sites/alpha.html", *others], others)


def test_index_second_render_error_is_reported(tmp_path, monkeypatch):
    config = two_sites(tmp_path)
    out = tmp_path / "out"
    block(out, "sites/beta.html")
    events = spy(monkeypatch, {"index.html": lambda n: OSError(5, "again") if n == 2 else None})
    code, stdout, stderr = run_main("--config", str(config))
    assert code == 1
    assert events.count("index.html") == 2
    (error,) = [line for line in stderr.splitlines() if line.startswith("gantry: error: ")]
    assert "index.html: " in error and "again" in error
    assert str(out / "week.html") in stdout.splitlines() and str(out / "index.html") not in stdout.splitlines()
    assert not (out / "index.html").exists()


def test_index_render_fault_writes_no_page(tmp_path, monkeypatch):
    config = two_sites(tmp_path)
    spy(monkeypatch, {"index.html": lambda n: RuntimeError("fault")})
    with pytest.raises(RuntimeError, match="fault"):
        run_main("--config", str(config))
    assert list((tmp_path / "out").rglob("*.html")) == []


# --- the bar and its sheet --------------------------------------------------------------

def test_bar_markup():
    assert nav.bar(ALL_VIEWS, "week.html") == (
        '<nav aria-label="Views"><a href="index.html">Index</a><a href="daily.html">Daily</a>'
        '<a href="week.html" aria-current="page">Week plan</a><a href="lanes.html">Lanes</a>'
        '<a href="strategic.html">Strategic</a><a href="rtm.html">Traceability</a></nav>')
    assert nav.bar(ALL_VIEWS, None) == (
        '<nav aria-label="Views"><a href="../index.html" aria-current="true">Index</a><a href="../daily.html">Daily</a>'
        '<a href="../week.html">Week plan</a><a href="../lanes.html">Lanes</a>'
        '<a href="../strategic.html">Strategic</a><a href="../rtm.html">Traceability</a></nav>')


def test_bar_links_the_look_back():
    """The bar's last entry opens the newest finished week's look-back page (#300)."""
    newest, other = "look-back-week-20261116T0000.html", "look-back-week-20261109T0000.html"
    assert nav.bar(ALL_VIEWS, "week.html", newest) == nav.bar(ALL_VIEWS, "week.html").replace(
        "</nav>", f'<a href="{newest}">Look-back</a></nav>')
    assert nav.bar(ALL_VIEWS, newest, newest).endswith(f'<a href="{newest}" aria-current="page">Look-back</a></nav>')
    assert nav.bar(ALL_VIEWS, other, newest).endswith(f'<a href="{newest}" aria-current="true">Look-back</a></nav>')
    for current in (newest, other):
        assert nav.bar(ALL_VIEWS, current, newest).count("aria-current") == 1
    in_sites = nav.bar(ALL_VIEWS, None, newest)
    assert in_sites.endswith(f'<a href="../{newest}">Look-back</a></nav>') and in_sites.count("aria-current") == 1
    assert nav.bar((), None, newest) == f'<nav aria-label="Views"><a href="../{newest}">Look-back</a></nav>'
    assert nav.place(f"a{nav.SLOT}b", (), "index.html", newest) == f'a<nav aria-label="Views"><a href="{newest}">Look-back</a></nav>b'
    for current in (None, "week.html", "index.html"):
        assert nav.bar(ALL_VIEWS, current, None) == nav.bar(ALL_VIEWS, current)


def test_bar_links_outside_last():
    """The installation's own links follow Gantry's (#293): a visible mark, its words, and a new tab."""
    newest = "look-back-week-20261116T0000.html"
    link = LinkSettings("Monitoring", "https://monitor.example/computers?view=all&range=day", False)
    markup = ('<a href="https://monitor.example/computers?view=all&amp;range=day" target="_blank"'
              ' rel="noopener noreferrer" aria-label="Monitoring, outside link, opens in a new tab">'
              "Monitoring \u2197\ufe0e</a>")
    for current in ("week.html", None):
        bar = nav.bar(ALL_VIEWS, current, newest, (link,))
        assert bar == nav.bar(ALL_VIEWS, current, newest).replace("</nav>", markup + "</nav>")
        assert bar.count("aria-current") == 1
    assert nav.bar((), None, None, (link,)) == f'<nav aria-label="Views">{markup}</nav>'
    assert nav.place(nav.SLOT, (), None, outside=(link, link)) == f'<nav aria-label="Views">{markup * 2}</nav>'
    assert nav.bar(ALL_VIEWS, None, newest, ()) == nav.bar(ALL_VIEWS, None, newest)


def test_bar_leaves_out_a_view_not_given():
    assert page_links(nav.bar(("rtm.html", "index.html"), "rtm.html")) == ["index.html", "rtm.html"]
    assert nav.bar((), None) == "" == nav.bar((), "week.html")


def test_views_are_the_files_the_views_write():
    assert ALL_VIEWS == (nav.INDEX, daily.PAGE, week.PAGE, lanes.PAGE, strategic.STRATEGIC_FILE, rtm.PAGE)


def test_place_needs_exactly_one_slot():
    assert nav.place(f"a{nav.SLOT}b", (), None) == "ab"
    for page in ("ab", f"a{nav.SLOT}{nav.SLOT}b"):
        with pytest.raises(ValueError, match="one <nav></nav>"):
            nav.place(page, ALL_VIEWS, None)


def test_a_value_cannot_hold_the_slot():
    assert nav.SLOT not in esc(nav.SLOT)
    assert nav.SLOT not in embed_json([nav.SLOT])


def test_nav_css_sizes():
    css = nav.css()
    top = blocks(re.sub(r"/\*.*?\*/", "", css, flags=re.S))
    bar, link = rule(top, "nav"), rule(top, "nav a")
    assert (bar["position"], bar["top"], bar["overflow-x"]) == ("sticky", "0", "auto")
    assert link["min-height"] == "44px"
    assert (link["flex"], link["white-space"]) == ("none", "nowrap")
    border = int(re.match(r"(\d+)px solid", bar["border-bottom"])[1])
    root = rule(top, ":root:has(nav)")
    assert root["--nav"] == f"{44 + border}px"
    assert "var(--nav)" in root["scroll-padding-top"]
    assert rule(media(css, "@media print"), "nav")["display"] == "none"


def test_outside_sheet_keeps_the_bar_one_height():
    """With links of the installation's own, a scrollbar takes its room inside --nav, and focus shows a whole link."""
    top = blocks(re.sub(r"/\*.*?\*/", "", sheet(nav.OUTSIDE_SHEET), flags=re.S))
    bar = rule(top, "nav")
    assert (bar["box-sizing"], bar["height"], bar["scroll-snap-type"]) == ("border-box", "var(--nav)", "x mandatory")
    assert rule(top, "nav a")["min-height"] == "0"
    assert rule(top, "nav:not(:hover) a:focus-visible")["scroll-snap-align"] == "center"
    page = f"<style>{nav.css()}</style>{nav.SLOT}"
    link = LinkSettings("Monitoring", "https://monitor.example/", False)
    assert nav.css() + sheet(nav.OUTSIDE_SHEET) + "</style>" in nav.place(page, (), None, outside=(link,))
    assert nav.place(page, ("week.html",), None) == page.replace(nav.SLOT, nav.bar(("week.html",), None))


def test_page_rules_allow_the_bar():
    assert "nav" in RULES["allowed_tags"] and "aria-current" in RULES["allowed_attrs"]
    for key in ("allowed_tags", "allowed_attrs"):
        assert list(RULES[key]) == sorted(RULES[key])


# --- the bar on the pages a build writes ----------------------------------------------


@pytest.fixture(scope="module")
def sample_pages(tmp_path_factory):
    """(the output folder, {page: text}) of a full build of the sample installation."""
    copy = copy_samples(tmp_path_factory.mktemp("nav"))
    code, _, stderr = run_main("--config", str(copy / "gantry.sample.toml"))
    assert code == 0, stderr
    return copy / "out", written_pages(copy / "out")


def test_every_page_of_the_sample_build_has_the_bar(sample_pages):
    out, pages = sample_pages
    sites = [rel for rel in pages if rel.startswith("sites/")]
    assert len(sites) == 4 and sorted(pages) == sorted([*sites, *ALL_VIEWS, *LOOK_BACKS])
    for rel, text in pages.items():
        t = tree(text)
        (bar,) = bars(t)
        (body,) = find(t, "body")
        assert [i for i, el in enumerate(t.elements) if el["parent"] == body][0] == bar, rel
        # Links and nothing else, so it needs no script.
        assert {t.elements[i]["tag"] for i in find(t, None, within=bar)} == {"a"}, rel
        up, own, mark = ("../", "index.html", "true") if rel in sites else ("", rel, "page")
        links = bar_links(text)
        # The sample's own link (#293) comes last, and leaves the folder.
        assert links.pop() == (SAMPLE_LINK[1], None), rel
        # Gantry's last entry opens the newest finished week's look-back (#300): a look-back page marks it,
        # as the page itself when it is that week's.
        newest = LOOK_BACKS[1]
        week = None if rel not in LOOK_BACKS else "page" if rel == newest else "true"
        assert links == [*((up + file, mark if file == own else None) for file in ALL_VIEWS),
                         (up + newest, week)], rel
        assert all(lands(out, rel, href) for href, _ in links), rel


@pytest.mark.parametrize("file", ["week.html", "lanes.html", "strategic.html", "rtm.html"])
def test_a_view_that_did_not_render_has_no_link(tmp_path, monkeypatch, file):
    config = two_sites(tmp_path)
    spy(monkeypatch, {file: lambda n: ValueError("x")})
    result, _, _ = write_all(build_all(load_config(config)))
    pages = written_pages(tmp_path / "out")
    others = tuple(view for view in ALL_VIEWS if view != file)
    assert result.views == others
    assert {rel: bar_files(text) for rel, text in pages.items()} == dict.fromkeys(
        ["sites/alpha.html", "sites/beta.html", *others], list(others))


@pytest.mark.parametrize("file", ALL_VIEWS)
def test_a_view_that_was_not_written_keeps_its_link(tmp_path, file):
    config = two_sites(tmp_path)
    block(tmp_path / "out", file)
    result, _, _ = write_all(build_all(load_config(config)))
    assert result.views == ALL_VIEWS
    pages = written_pages(tmp_path / "out")
    assert {rel: bar_files(text) for rel, text in pages.items()} == dict.fromkeys(
        ["sites/alpha.html", "sites/beta.html", *(view for view in ALL_VIEWS if view != file)], list(ALL_VIEWS))


def test_a_failed_site_page_does_not_change_the_bar(tmp_path):
    clean, failed = two_sites(tmp_path / "clean"), two_sites(tmp_path / "failed")
    block(tmp_path / "failed" / "out", "sites/beta.html")
    assert run_main("--config", str(clean))[0] == run_main("--config", str(failed))[0] == 0
    before = {rel: bar_links(text) for rel, text in written_pages(tmp_path / "clean" / "out").items()}
    after = {rel: bar_links(text) for rel, text in written_pages(tmp_path / "failed" / "out").items()}
    assert before.pop("sites/beta.html") and after == before


def test_site_build_has_no_bar(tmp_path):
    config = two_sites(tmp_path)
    page = tmp_path / "out" / "sites" / "alpha.html"
    assert run_main("--config", str(config), "--site", "alpha")[0] == 0
    assert "<nav" not in page.read_bytes().decode("utf-8")
    assert run_main("--config", str(config))[0] == 0
    assert bar_files(page.read_bytes().decode("utf-8")) == list(ALL_VIEWS)


def test_a_hostile_title_cannot_move_the_bar(tmp_path):
    from test_planner import Leaf, install, wbs_md

    title = nav.SLOT
    # An installation with a week plan, so that the week page draws the leaf too.
    source = wbs_md(Leaf(f"  - [ ] {title} {{issue: Issue-1, est: 2h}}\n", hp.node(title, issue="Issue-1", est="2h")))
    copy = install(tmp_path, "binds_lanes", wbs={"alpha": source})
    code, _, stderr = run_main("--config", str(copy / "gantry.toml"))
    assert code == 0, stderr
    pages = written_pages(copy / "out")
    for rel in ("sites/alpha.html", "week.html"):
        t = tree(pages[rel])
        (bar,) = bars(t)
        (body,) = find(t, "body")
        assert [i for i, el in enumerate(t.elements) if el["parent"] == body][0] == bar, rel
        assert_page_safe(pages[rel], [title])


# --- the documents --------------------------------------------------------------------


def test_docs_describe_the_bar():
    doc = (ROOT / "docs" / "worksite-page.md").read_bytes().decode("utf-8").replace("\r\n", "\n")
    (section,) = re.findall(r"^## The navigation bar\n(.*?)(?=^## )", doc, re.M | re.S)
    text = " ".join(section.split())
    for label in (*(label for _, label in nav.VIEWS), nav.LOOK_BACK):
        assert f"`{label}`" in text, label
    for said in ('aria-current="page"', 'aria-current="true"', "`--site`", "44 px", "not printed",
                 "A view that could not be written keeps its link", "`[[link]]`", "outside link", "new tab"):
        assert said in text, said
    assert "navigation bar" in (ROOT / "README.md").read_bytes().decode("utf-8")
