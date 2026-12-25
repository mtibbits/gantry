"""tools/check_demo.py: the demo output check and the Pages source check (#45).

Every --pages-source input is hand-written bytes here, never a captured
response. The output-folder tests build the demo once from a clean clone of
HEAD (tests/helpers_demo.py) and edit a copy per row; no test writes the
real samples/out or samples/history/out.
"""

import html
import os
import re
import shutil
import tomllib
from pathlib import Path

import pytest

import check_demo
import helpers_devagent as hd
from gantry.stamp import BUILT_STAMP
from helpers_config import HOME_LINK_CASES, home_links, home_of, lands, write_home_link_case, written_bytes
from helpers_demo import ROOT, clean_clone, effort_problems, run_child, stderr_of
from helpers_history import require_git
from sample_roles import (
    BUSY,
    HOSTILE_SITE,
    HOSTILE_TITLE,
    LOOK_BACKS,
    NO_WBS,
    OWN_UNIT,
    SAMPLE_LINK,
    SMALL,
    UNESTIMATED,
)

MUST = '; it must be "workflow" (Settings, Pages, Source: GitHub Actions)'
OK_LINE = 'check_demo: pages source: build_type is "workflow"'

PAGES_SOURCE = {
    "workflow": (b'{"url": "x", "build_type": "workflow", "source": {"branch": "main"}}', None),
    "legacy": (b'{"build_type": "legacy", "source": {"branch": "main", "path": "/"}}', 'build_type is "legacy"'),
    "null": (b'{"build_type": null}', "build_type is null"),
    "long": (b'{"build_type": "' + b"x" * 60 + b'"}', "build_type is " + ('"' + "x" * 60)[:40]),
    "not-found-body": (b'{"message": "Not Found", "status": "404"}', "the response has no build_type"),
    "empty": (b"", "the response is empty"),
    "whitespace": (b" \r\n\t\n", "the response is empty"),
    "not-json": (b"<html>Not Found</html>", "the response is not JSON"),
    "not-utf8": (b'{"build_type": "\xff"}', "the response is not JSON"),
    "json-list": (b'[{"build_type": "workflow"}]', "the response is not a JSON object"),
    "json-null": (b"null", "the response is not a JSON object"),
    "workflow-wrong-case": (b'{"build_type": "Workflow"}', 'build_type is "Workflow"'),
    "missing-file": (None, "cannot read the file"),
}


@pytest.mark.parametrize("case", list(PAGES_SOURCE))
def test_pages_source(case, tmp_path, capsys):
    data, problem = PAGES_SOURCE[case]
    file = tmp_path / "pages-source.json"
    if data is not None:
        file.write_bytes(data)
    rc = check_demo.main(["--pages-source", str(file)])
    out = capsys.readouterr()
    if problem is None:
        assert rc == 0
        assert out.out.splitlines() == [OK_LINE]
        assert out.err == ""
        assert check_demo.pages_source_problem(data) is None
    else:
        assert rc == 1
        assert out.err.splitlines() == [f"check_demo: pages source: {problem}{MUST}"]
        assert out.out == ""
        assert str(tmp_path) not in out.err
        if data is not None:
            assert check_demo.pages_source_problem(data) == problem + MUST


def test_pages_source_prints_nothing_else(tmp_path, capsys):
    file = tmp_path / "pages-source.json"
    file.write_bytes(b'{"build_type": "legacy", "html_url": "secret-looking-value"}')
    assert check_demo.main(["--pages-source", str(file)]) == 1
    assert "secret-looking-value" not in capsys.readouterr().err


@pytest.mark.parametrize("argv", [
    pytest.param([], id="neither"),
    pytest.param(["folder", "--pages-source", "file"], id="both"),
    pytest.param(["--pages-source", ""], id="empty-file"),
    pytest.param([""], id="empty-folder"),
    pytest.param(["--pages-source"], id="no-file"),
    pytest.param(["--unknown", "folder"], id="unknown-flag"),
    pytest.param(["a", "b"], id="two-folders"),
])
def test_usage(argv, capsys):
    with pytest.raises(SystemExit) as raised:
        check_demo.main(argv)
    assert raised.value.code == 2
    assert "usage:" in capsys.readouterr().err


# --- the output-folder check ---------------------------------------------------------

AS_OF = tomllib.loads((ROOT / "samples" / "gantry.sample.toml").read_bytes().decode("utf-8"))["as_of"]
STAMP = f"sample data as of {AS_OF}"
ESCAPED_TITLE = html.escape(HOSTILE_TITLE)
SHOWN_CORE = html.escape("Render <b>this</b>")
OWN = f"sites/{OWN_UNIT}.html"
QUARRY = f"sites/{UNESTIMATED}.html"
HOSTILE = f"sites/{HOSTILE_SITE}.html"
TRACED = f"sites/{SMALL}.html"  # the trace overlay's page
SMALL_CASED = SMALL.capitalize()
CLONE_HISTORY = []  # the demo_out clone's samples/history/out, set by the fixture


@pytest.fixture(scope="session")
def demo_out(tmp_path_factory):
    """The demo built from a clean clone of HEAD; never the real samples/out. Its portfolio step runs
    the devagent checkout GANTRY_DEVAGENT_DIR names (#12)."""
    hd.require_devagent()
    require_git()
    clone = clean_clone(tmp_path_factory.mktemp("check-demo"))
    ran = run_child(clone, "2031-05-06", "main")
    assert ran.returncode == 0, stderr_of(ran)
    CLONE_HISTORY.append(clone / "samples" / "history" / "out")
    return clone / "samples" / "out"


@pytest.fixture
def copy(demo_out, tmp_path):
    return Path(shutil.copytree(demo_out, tmp_path / "out"))


def test_demo_shows_the_effort_figures(demo_out):
    """The checked demo is the one with the sample actuals (#25): were devagent to refuse the tool's
    copy, the pages would still build and still pass the check, with no effort figure on them."""
    assert effort_problems(written_bytes(demo_out)) == []


def text_of(folder, rel):
    return (folder / rel).read_bytes().decode("utf-8")


def swap(folder, rel, old, new, count=-1):
    text = text_of(folder, rel)
    assert old in text, (rel, old)
    (folder / rel).write_bytes(text.replace(old, new, count).encode("utf-8"))


def sub(folder, rel, pattern, new):
    text = text_of(folder, rel)
    changed, n = re.subn(pattern, new, text, count=1, flags=re.S)
    assert n == 1, (rel, pattern)
    (folder / rel).write_bytes(changed.encode("utf-8"))


def insert(folder, rel, markup):
    swap(folder, rel, "</main>", markup + "</main>", 1)


def outside_link(folder, rel):
    """The sample's own link as the page's bar holds it (#293)."""
    (link,) = re.findall(r'<a href="https:[^>]*>[^<]*</a>', text_of(folder, rel))
    assert f'href="{html.escape(SAMPLE_LINK[1])}"' in link
    return link


def cross_href(folder):
    """The first cross-site href on the own-unit site's page."""
    found = re.search(r'href="([a-z]+\.html#[^"]+)"', text_of(folder, OWN))
    assert found
    return found.group(1)


def write(folder, rel, data):
    (folder / rel).parent.mkdir(parents=True, exist_ok=True)
    (folder / rel).write_bytes(data.encode("utf-8") if isinstance(data, str) else data)


def remove(folder, rel):
    (folder / rel).unlink()


def history_copy(folder):
    shutil.copytree(CLONE_HISTORY[-1], folder / "history", ignore=shutil.ignore_patterns(".git"))


def empty(folder):
    for p in list(folder.iterdir()):
        shutil.rmtree(p) if p.is_dir() else p.unlink()


def mis_cased_file(folder):
    os.rename(folder / "sites" / f"{SMALL}.html", folder / "sites" / f"{SMALL_CASED}.html")


def page_and_index(name):
    def edit(folder):
        write(folder, name, text_of(folder, "index.html"))
        insert(folder, "index.html", f'<a href="{name}">x</a>')

    return edit


PENDING = "pending on the expected list (#{}) but present; mark its entry required in the same change"

# (edit, the finding it must produce); a finding ending "(line " is matched as a prefix.
EDITS = {
    "unlinked-page": (lambda f: swap(f, "index.html", f'<a href="sites/{BUSY}.html">{BUSY}</a>', f"<span>{BUSY}</span>"),
                      f"sites/{BUSY}.html: not linked from index.html"),
    # The navigation bar still links each of these: it does not count (#292).
    **{f"only-the-bar-links-{view}": (
        lambda f, view=view: sub(f, "index.html", f'(<ul id="view-links">.*?)<li><a href="{view}[.]html">.*?</li>', r"\1"),
        f"{view}.html: not linked from index.html") for view in ("week", "strategic", "rtm")},
    "missing-file": (lambda f: swap(f, OWN, f'href="{cross_href(f)}"', 'href="nowhere.html#x"'),
                     f"{OWN}: link 'nowhere.html#x' names no file in the folder"),
    "missing-anchor": (lambda f: swap(f, OWN, f'href="{cross_href(f)}"', f'href="{BUSY}.html#leaf-nowhere"'),
                       f"{OWN}: link '{BUSY}.html#leaf-nowhere' names no anchor in sites/{BUSY}.html"),
    "link-leaves-folder": (lambda f: swap(f, OWN, f'href="{cross_href(f)}"', 'href="../../outside.html"'),
                           f"{OWN}: link '../../outside.html' leaves the folder"),
    "fragment-only-missing": (lambda f: insert(f, QUARRY, '<a href="#nowhere">x</a>'),
                              f"{QUARRY}: link '#nowhere' names no anchor in {QUARRY}"),
    "directory-href": (lambda f: insert(f, "index.html", '<a href="sites/">x</a>'),
                       "index.html: link 'sites/' names no file in the folder"),
    "mis-cased-href": (lambda f: swap(f, "index.html", f'href="sites/{SMALL}.html"', f'href="Sites/{SMALL_CASED}.html"'),
                       f"index.html: link 'Sites/{SMALL_CASED}.html' names no file in the folder"),
    "mis-cased-file": (mis_cased_file, f"sites/{SMALL_CASED}.html: no sample site is named {SMALL_CASED}"),
    "outside-link-in-content": (lambda f: insert(f, "index.html", outside_link(f, "index.html")),
                                "index.html: may load an external resource: href on <a> is not empty or a #fragment (line "),
    "outside-link-other-host": (lambda f: swap(f, "index.html", "monitor.example", "other.example"),
                                "index.html: may load an external resource: href on <a> is not empty or a #fragment (line "),
    "page-rules-index": (lambda f: swap(f, "index.html", "<h1>", '<p onclick="x()">x</p><h1>', 1),
                         "index.html: breaks the page rules: attribute not allowed: onclick on <p> (line "),
    "required-view-missing": (lambda f: remove(f, "index.html"),
                              "index.html: required by the expected list (#11) and missing"),
    "required-overlay-missing": (lambda f: swap(f, TRACED, 'id="trace"', 'id="not-trace"'),
                                 f"{TRACED}: element trace required by the expected list (#20) is missing"),
    "look-back-missing": (lambda f: remove(f, LOOK_BACKS[2]),
                          f"{LOOK_BACKS[2]}: required by the expected list (#300) and missing"),
    # The strategic page still links the oldest week: only the chain of look-back pages counts.
    "look-back-chain-broken": (lambda f: sub(f, LOOK_BACKS[3], '(<p class="label" id="weeks">)<a [^>]*>Week before.*?</a> . ', r"\1"),
                               f"{LOOK_BACKS[4]}: not linked from index.html"),
    "required-data-missing": (lambda f: remove(f, "week-plan.json"),
                              "week-plan.json: required by the expected list (#61) and missing"),
    "unlisted-top-page": (page_and_index("other.html"), "other.html: on no entry of the expected list"),
    "unlisted-nested-page": (page_and_index("extra/view.html"), "extra/view.html: on no entry of the expected list"),
    "unlisted-data-file": (lambda f: write(f, "sites/notes.txt", "notes\n"),
                           "sites/notes.txt: on no entry of the expected list"),
    "history-copy": (history_copy, f"history/{BUSY}/WBS.md: on no entry of the expected list"),
    "site-page-missing": (lambda f: remove(f, QUARRY), f"{QUARRY}: no page for the sample site {UNESTIMATED}"),
    "not-built-site-has-page": (lambda f: write(f, f"sites/{NO_WBS}.html", text_of(f, QUARRY)),
                                f"sites/{NO_WBS}.html: {NO_WBS} is a NOT_BUILT site and has a page"),
    "unknown-site-page": (lambda f: write(f, "sites/nowhere.html", text_of(f, QUARRY)),
                          "sites/nowhere.html: no sample site is named nowhere"),
    "not-built-site-linked": (lambda f: swap(f, "index.html", f'<span class="name">{NO_WBS}</span>',
                                             f'<a href="sites/{NO_WBS}.html">{NO_WBS}</a>'),
                              f"index.html: links a page for the NOT_BUILT site {NO_WBS}"),
    "not-built-site-unnamed": (lambda f: sub(f, "index.html", f'<li><span class="name">{NO_WBS}</span>.*?</li>', ""),
                               f"index.html: does not name the NOT_BUILT site {NO_WBS}"),
    "stamp-missing": (lambda f: sub(f, QUARRY, f'<p class="label stamp">{STAMP} <a .*?</a></p>', ""),
                      f'{QUARRY}: no stamp "{STAMP}"'),
    "stamp-wrong-date": (lambda f: swap(f, QUARRY, f'stamp">{STAMP} <', 'stamp">sample data as of 2001-01-01 <'),
                         f'{QUARRY}: no stamp "{STAMP}"'),
    "stamp-twice": (lambda f: insert(f, QUARRY, f'<p class="stamp">{STAMP}</p>'), f'{QUARRY}: no stamp "{STAMP}"'),
    "built-stamp": (lambda f: insert(f, QUARRY, "<p>" + BUILT_STAMP.format(when="2031-05-06 12:00 UTC", date=AS_OF) + "</p>"),
                    f"{QUARRY}: carries a build time (built stamp)"),
    "data-built-at": (lambda f: swap(f, "index.html", '<main class="wrap">', '<main class="wrap" data-built-at="x">'),
                      "index.html: carries a build time (data-built-at)"),
    "external-resource": (lambda f: insert(f, QUARRY, '<img src="https://example.invalid/x.png">'),
                          f"{QUARRY}: may load an external resource: src on <img> is not empty or a #fragment (line "),
    "title-as-markup": (lambda f: swap(f, HOSTILE, ESCAPED_TITLE, HOSTILE_TITLE, 1),
                        f"{HOSTILE}: shows the sample hostile title as markup"),
    "title-as-markup-truncated": (lambda f: swap(f, OWN, f'">{SHOWN_CORE}', '">Render <b>this</b>', 1),
                                  f"{OWN}: shows the sample hostile title as markup"),
    "title-not-shown": (lambda f: swap(f, HOSTILE, SHOWN_CORE, "Plain words"),
                        f"{HOSTILE}: does not show the sample hostile title"),
    "page-rules-with-title": (lambda f: insert(f, HOSTILE, '<p onclick="x()">x</p>'),
                              f"{HOSTILE}: breaks the page rules with the sample hostile title planted: "
                              "attribute not allowed: onclick on <p> (line "),
    "not-utf8": (lambda f: write(f, QUARRY, b"<p>\xff</p>"), f"{QUARRY}: is not UTF-8"),
    "empty-folder": (empty, ".: the folder holds no page"),
}


def test_a_bar_link_is_checked_but_does_not_count_as_the_index_linking_a_page():
    page = check_demo.Page('<nav><a href="week.html">a</a></nav><ul><li><a href="rtm.html">b</a></li></ul>')
    assert page.links == ["week.html", "rtm.html"]
    assert page.content_links == ["rtm.html"]


def test_a_home_link_is_not_the_pages_own():
    page = check_demo.Page('<p class="label stamp">s <a class="home-link" href="../">a</a></p>')
    assert (page.links, page.content_links, page.home_links) == ([], [], ["../"])


@pytest.mark.parametrize("case", list(HOME_LINK_CASES))
def test_home_link_cases(case, tmp_path):
    _, _, passes = write_home_link_case(tmp_path, case)
    found = check_demo.links(tmp_path)
    assert found, "the case holds no link"
    assert all(problem is None for _, _, problem in found) is passes


def test_only_the_bar_links_the_look_backs(copy, capsys):
    """With the index's own look-back link gone, no look-back page is linked from the index: the bar's
    link and the strategic page's links do not count."""
    sub(copy, "index.html", '(<ul id="view-links">.*?)<li><a href="look-back-week-[^"]*">.*?</li>', r"\1")
    assert check_demo.main([str(copy)]) == 1
    findings = [line.removeprefix("check_demo: ") for line in capsys.readouterr().err.splitlines()]
    assert [f for f in findings if f.endswith(": not linked from index.html")] == [
        f"{name}: not linked from index.html" for name in sorted(LOOK_BACKS)]


def test_look_backs_are_reached_through_their_own_chain():
    """A look-back page counts as linked from the index when the index links it, or when look-back pages'
    own links lead to it from one the index links. No other page is reached that way."""
    a, b, c = (f"look-back-week-2026010{n}T0000.html" for n in (1, 2, 3))
    pages = {"index.html": check_demo.Page(f'<nav><a href="{c}">bar</a></nav><a href="{b}">x</a><a href="strategic.html">x</a>'),
             b: check_demo.Page(f'<nav><a href="{c}">bar</a></nav><a href="{a}">x</a><a href="other.html">x</a>'),
             a: check_demo.Page(""),
             c: check_demo.Page(f'<a href="{b}">x</a>'),
             "strategic.html": check_demo.Page(f'<a href="{c}">x</a><a href="other.html">x</a>'),
             "other.html": check_demo.Page("")}
    assert check_demo._site_findings(set(), set(pages), pages) == [
        f"{c}: not linked from index.html", "other.html: not linked from index.html"]


def findings_hold(findings, expected):
    if expected.endswith("(line "):
        return any(f.startswith(expected) for f in findings)
    return expected in findings


@pytest.mark.parametrize("case", list(EDITS))
def test_check_fails(case, copy, tmp_path, capsys):
    edit, expected = EDITS[case]
    before = written_bytes(copy)
    edit(copy)
    assert written_bytes(copy) != before, "the edit changed nothing"
    assert check_demo.main([str(copy)]) == 1
    out = capsys.readouterr()
    *lines, total = out.err.splitlines()
    assert all(line.startswith("check_demo: ") for line in lines), lines
    findings = [line.removeprefix("check_demo: ") for line in lines]
    assert total == f"check_demo: {len(findings)} problem(s)"
    assert findings_hold(findings, expected), findings
    assert findings == sorted(findings)
    # test_every_finding_is_relative, row by row: no finding holds the folder's path.
    assert [f for f in findings if str(tmp_path) in f] == []
    assert out.out == ""


def test_check_missing_folder(tmp_path, capsys):
    assert check_demo.check(tmp_path / "absent") == [".: the folder holds no page"]
    assert check_demo.main([str(tmp_path / "absent")]) == 1


@pytest.mark.verifies("gantry:FR-22")
def test_demo_output_passes(demo_out, capsys):
    assert check_demo.check(demo_out) == []
    assert check_demo.main([str(demo_out)]) == 0
    out = capsys.readouterr()
    assert out.out.splitlines() == ["check_demo: ok: 15 pages, 4 site pages, 17 expected entries"]
    assert out.err == ""


@pytest.mark.parametrize("case", ["required-absent", "pending-view-present", "pending-overlay-present"])
def test_expected_arg(case, copy):
    if case == "required-absent":
        expected = (*check_demo.EXPECTED, check_demo.Entry("view", "later.html", None, 999, "required"))
        problem = "later.html: required by the expected list (#999) and missing"
    elif case == "pending-view-present":
        expected = tuple(e._replace(state="pending") if e.path == "daily.html" else e for e in check_demo.EXPECTED)
        problem = "daily.html: " + PENDING.format(34)
    else:
        expected = tuple(e._replace(state="pending") if e.element == "trace" else e
                         for e in check_demo.EXPECTED)
        problem = f"{TRACED}: element trace is " + PENDING.format(20)
    assert expected != check_demo.EXPECTED
    assert check_demo.check(copy) == []
    assert check_demo.check(copy, expected=expected) == [problem]


def test_expected_list_is_well_formed():
    entries = check_demo.EXPECTED
    assert {e.kind for e in entries} <= {"view", "sites", "overlay", "data"}
    assert {e.state for e in entries} <= {"required", "pending"}
    assert all(isinstance(e.issue, int) and e.issue > 0 for e in entries)
    keys = [(e.path, e.element) for e in entries]
    assert len(keys) == len(set(keys))
    assert all((e.element is not None) == (e.kind == "overlay") for e in entries)
    # The states at HEAD; a later view's change edits this table with its entry.
    assert [tuple(e) for e in entries] == [
        ("view", "index.html", None, 11, "required"),
        ("sites", "sites/*.html", None, 11, "required"),
        ("overlay", f"sites/{SMALL}.html", "trace", 20, "required"),
        ("overlay", f"sites/{SMALL}.html", "req-path", 77, "required"),
        ("overlay", f"sites/{SMALL}.html", "served-elsewhere", 21, "required"),
        ("view", "strategic.html", None, 23, "required"),
        ("view", "daily.html", None, 34, "required"),
        ("view", "week.html", None, 38, "required"),
        ("view", "lanes.html", None, 288, "required"),
        ("data", "week-plan.json", None, 61, "required"),
        ("view", "rtm.html", None, 73, "required"),
        ("data", "rtm.csv", None, 73, "required"),
        *[("view", name, None, 300, "required") for name in LOOK_BACKS],
    ]


def test_links_agree_with_helpers(demo_out):
    links = check_demo.links(demo_out)
    homes = {page: home_links(text_of(demo_out, page)) for page in {page for page, _, _ in links}}
    compared = 0
    for page, href, problem in links:
        home = href in homes[page] and href == home_of(page)
        assert (problem is None) == (home or lands(demo_out, page, href)), (page, href, problem)
        compared += 1
    assert compared >= 9


# --- docs/demo.md ----------------------------------------------------------------------

import contextlib
import importlib
import io

DOC = ROOT / "docs" / "demo.md"


def doc_text():
    return DOC.read_bytes().decode("utf-8").replace("\r\n", "\n")


def test_doc_lists_every_expected_entry():
    rows = [line for line in doc_text().split("\n") if line.startswith("|")]
    for e in check_demo.EXPECTED:
        named = [r for r in rows if f"`{e.path}`" in r and f"#{e.issue}" in r and f"`{e.state}`" in r
                 and (e.element is None or f"`{e.element}`" in r)]
        assert len(named) == 1, e


def tool_help(name):
    module = importlib.import_module(name)
    out = io.StringIO()
    with contextlib.redirect_stdout(out), pytest.raises(SystemExit):
        module.main(["--help"])
    return out.getvalue()


def test_doc_commands_name_real_tools():
    flags = {}
    for line in doc_text().split("\n"):
        tool = None
        for token in re.finditer(r"tools/(\w+)\.py|(?<![\w-])--[a-z][a-z-]*", line):
            if token.group(1):
                tool = token.group(1)
                assert (ROOT / "tools" / f"{tool}.py").is_file(), tool
                flags.setdefault(tool, set())
            elif tool is not None:
                flags[tool].add(token.group(0))
    assert {"demo_build", "check_demo", "pages_artifact"} <= set(flags)
    assert flags["check_demo"] >= {"--pages-source"} and flags["pages_artifact"] >= {"--repo-url"}
    for tool, given in flags.items():
        if given:
            text = tool_help(tool)
            assert [f for f in sorted(given) if f not in text] == [], tool


def test_check_unreadable_sample_config(copy, tmp_path):
    root = tmp_path / "root"
    shutil.copytree(ROOT / "samples", root / "samples", ignore=shutil.ignore_patterns("out", "history"))
    config = root / "samples" / "gantry.sample.toml"
    config.write_bytes(b"".join(l for l in config.read_bytes().splitlines(True) if not l.startswith(b"as_of")))
    assert check_demo.check(copy, root=root) == [".: cannot read as_of, the sample sites or the links from the sample config"]


# --- the week view's leaf box (#170) ---------------------------------------------------------


def test_week_page_shows_the_hostile_title(demo_out):
    """The check still finds the sample hostile title on the demo's week view."""
    assert check_demo.Page((demo_out / "week.html").read_bytes().decode("utf-8")).shows_title()


def test_shows_title_joins_a_boxs_title_lines():
    """A placement's title wraps over two span.tl lines, so no one text node
    holds it; the check reads the lines joined."""
    from gantry.views.week import render_week
    from test_week_page import HORIZON, STAMP, block, day, leaf_record, make_plan, make_result, site_record

    plan = make_plan(days=[day(HORIZON[0], [block(1, "alpha", [("Issue-1", 1.0)])])],
                     leaves=[leaf_record("alpha", "Issue-1")], sites=[site_record("alpha")])
    page = check_demo.Page(render_week(plan, make_result([("alpha", "Issue-1", HOSTILE_TITLE, None)]), STAMP))
    assert not any(HOSTILE_TITLE in text for text in page.texts)
    assert page.shows_title()


@pytest.mark.verifies("gantry:FR-22", "gantry:CON-3")
def test_staged_artifact_holds_no_portfolio_document(demo_out, tmp_path):
    """The Pages artifact is the demo output folder plus the holding page: the sample document the
    portfolio step wrote (samples/devagent/out/portfolio/) is never published (#12)."""
    import pages_artifact

    assert (demo_out.parent / "devagent" / "out" / "portfolio" / "portfolio.json").is_file()
    stage = tmp_path / "stage"
    assert pages_artifact.main([str(demo_out), str(stage), "--repo-url", "https://github.com/example-owner/gantry"]) == 0
    names = [p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()]
    assert names and not [n for n in names if n.endswith(".json") and n != "demo/week-plan.json"]
    assert not [n for n in names if "portfolio" in n]
