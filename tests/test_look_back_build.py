"""The look-back pages a full build writes, and the links to them (#300).

With a `[look_back]` table a build writes one page for the week in progress and one for each of the weeks
before it, links them to each other, and links the newest finished week from the index and the bar.
With no table it writes none and every other page keeps its bytes. docs/look-back.md states the rules.
"""

import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone, tzinfo

import pytest

import helpers_portfolio as hp
from gantry import build
from gantry.build import build_all, write_all
from gantry.cli import main as cli_main
from gantry.config import load_config
from gantry.look_back import last_weeks
from gantry.views import look_back as view
from gantry.views import nav
from gantry.views import strategic as strategic_view
from helpers_config import (content_links, copy_samples, demo_build, lands, page_links, run_main, write_site_tree,
                            written_bytes)
from helpers_demo import ROOT, child_env
from helpers_look_back import G, merge, spans
from helpers_strategic import page_data
from sample_roles import LOOK_BACKS, SAMPLE_LINK
from test_look_back import Eastern, work
from test_look_back_page import has_id, said, week_links
from test_nav import bar_links, block, read
from test_worksite_page import ancestors, by_id, find, tree

UTC = timezone.utc
MACHINE_ZONE = build.look_back_zone  # the build's own rule, which the utc_zone fixture replaces
TABLE = "\n[look_back]\n"
W16, W09, W02 = (f"look-back-week-202611{day}T0000.html" for day in ("16", "09", "02"))
OCT26 = "look-back-week-20261026T0000.html"
# Each finished in the week of Mon 2026-11-09, UTC: 30 and 54 hours after 05:00Z that Monday.
SLOTS = {("alpha", "Issue-1"): work(*merge(30), hosts=(G,), spans=spans((20, 24, G))),
         ("beta", "Issue-1"): work(*merge(54), hosts=(G,))}
VIEWS = ("index.html", "daily.html", "week.html", "strategic.html", "rtm.html")


def done(issue):
    """A site of one finished leaf."""
    return hp.source(f"- [x] Task {{issue: {issue}}}\n".encode("utf-8"), hp.node("Task", glyph="x", issue=issue))


def install(folder, tail=TABLE + "weeks = 2\n", as_of="2026-11-17", slots=SLOTS):
    """The config of an installation of two built sites, alpha and beta, each with one finished issue.
    Its output is <folder>/out. `slots` None leaves the document without actuals."""
    config = write_site_tree(folder, {"alpha": done("Issue-1"), "beta": done("Issue-1")}, tail=tail, as_of=as_of)
    if slots is not None:
        hp.rewrite_document(folder, lambda doc: hp.with_actuals(doc, slots))
    return config


@pytest.fixture(autouse=True)
def utc_zone(monkeypatch):
    """Every build here writes its weeks in UTC unless the test names another zone: the machine's own
    zone would make the file names depend on where the test runs."""
    monkeypatch.setattr(build, "look_back_zone", lambda sample_mode: UTC)


def in_zone(monkeypatch, zone):
    monkeypatch.setattr(build, "look_back_zone", lambda sample_mode: zone)


def weeks_written(out):
    """The look-back files in the output folder, newest first."""
    return sorted((p.name for p in out.glob(nav.LOOK_BACK_PREFIX + "*") if p.is_file()), reverse=True)


def pages(out):
    """{path under out: text} of every page written."""
    return {p.relative_to(out).as_posix(): read(out, p.relative_to(out)) for p in sorted(out.rglob("*.html"))
            if p.is_file()}


def look_back_link(page):
    """The file the page's bar opens for `Look-back`, or None."""
    found = [href.removeprefix("../") for href, _ in bar_links(page) if nav.LOOK_BACK_PREFIX in href]
    assert len(found) <= 1
    return found[0] if found else None


def index_link(out):
    """(text, href) of the index's own link to a look-back page, or None."""
    t = tree(read(out, "index.html"))
    found = [(text, el["attrs"]["href"]) for el in t.elements if el["tag"] == "a"
             for text in ["".join(el["text"])] if text.startswith("Look-back, ")]
    assert len(found) <= 1
    return found[0] if found else None


def errors(err):
    return [line for line in err.splitlines() if line.startswith("gantry: error: ")]


# --- no table ---------------------------------------------------------------------------------------


def test_no_table_no_look_back(tmp_path):
    config = install(tmp_path, tail="")
    result, written, error = write_all(build_all(load_config(config)))
    assert error is None and result.look_backs == () and result.look_back_newest is None
    assert result.look_back_errors == ()
    out = tmp_path / "out"
    assert weeks_written(out) == [] and not [path for path in written if "look-back" in path.name]
    for file, page in pages(out).items():
        assert "ook-back" not in page and "ook back" not in page, file


def test_the_zone_is_utc_in_sample_mode_and_the_machines_otherwise(monkeypatch):
    monkeypatch.undo()
    assert build.look_back_zone(True) is timezone.utc and build.look_back_zone(False) is None


# --- the weeks and their links ----------------------------------------------------------------------


def test_writes_the_week_in_progress_and_the_last_ones(tmp_path):
    code, stdout, err = run_main("--config", str(install(tmp_path)))
    out = tmp_path / "out"
    assert (code, errors(err)) == (0, []) and weeks_written(out) == [W16, W09, W02]
    # The week in progress ends at the end of the pinned as_of day.
    assert said(tree(read(out, W16)), "range") == "Mon 2026-11-16 00:00 to Wed 2026-11-18 00:00, not over yet"
    assert said(tree(read(out, W09)), "range") == "Mon 2026-11-09 00:00 to Mon 2026-11-16 00:00"
    assert said(tree(read(out, W02)), "range") == "Mon 2026-11-02 00:00 to Mon 2026-11-09 00:00"
    # Both finished issues are in the one week they finished in.
    for file, count in ((W16, 0), (W09, 2), (W02, 0)):
        assert len({href for href in content_links(read(out, file)) if href.startswith("sites/")}) == count, file
    printed = [line.replace("\\", "/").rsplit("/", 1)[-1] for line in stdout.splitlines()]
    order = [printed.index(file) for file in ("week.html", W16, W09, W02, "strategic.html")]
    assert order == sorted(order) and all(printed.count(file) == 1 for file in (W16, W09, W02))


def test_the_result_names_the_weeks(tmp_path):
    result, written, error = write_all(build_all(load_config(install(tmp_path))))
    assert error is None and result.look_back_errors == ()
    assert [view.week_file(week.opens) for week in result.look_backs] == [W16, W09, W02]
    assert [week.open for week in result.look_backs] == [True, False, False]
    assert result.look_back_newest == W09
    assert [path.name for path in written if "look-back" in path.name] == [W16, W09, W02]


def test_links_between_weeks_land(tmp_path):
    assert run_main("--config", str(install(tmp_path)))[0] == 0
    out = tmp_path / "out"
    before, after = "Week before, from Mon 2026-11-{} 00:00", "Week after, from Mon 2026-11-{} 00:00"
    assert week_links(read(out, W16)) == [(before.format("09"), W09)]
    assert week_links(read(out, W09)) == [(before.format("02"), W02), (after.format("16"), W16)]
    assert week_links(read(out, W02)) == [(after.format("09"), W09)]
    for file in (W16, W09, W02):
        missed = [href for href in page_links(read(out, file)) if not lands(out, file, href)]
        assert missed == [], file


def test_each_week_has_its_own_title(tmp_path):
    assert run_main("--config", str(install(tmp_path)))[0] == 0
    heads = [read(tmp_path / "out", file).partition("</head>")[0] for file in (W16, W09, W02)]
    titles = [re.findall(r"<title>(.*?)</title>", head) for head in heads]
    assert titles == [[f"Look-back, week from Mon 2026-11-{day} 00:00"] for day in ("16", "09", "02")]


def test_the_index_and_the_bar_link_the_newest_finished_week(tmp_path):
    assert run_main("--config", str(install(tmp_path)))[0] == 0
    out = tmp_path / "out"
    assert index_link(out) == ("Look-back, week from Mon 2026-11-09 00:00", W09)
    assert content_links(read(out, "index.html"))[-1] == W09
    every = pages(out)
    assert len(every) == 2 + len(VIEWS) + 3
    for file, page in every.items():
        assert look_back_link(page) == W09, file
        marks = {href.removeprefix("../"): mark for href, mark in bar_links(page)}
        want = "page" if file == W09 else "true" if file in (W16, W02) else None
        assert marks[W09] == want, file
        assert [mark for mark in marks.values() if mark is not None] == [want or ("true" if "/" in file else "page")]


def test_a_pinned_last_day_of_a_week_gives_that_week_as_the_newest(tmp_path):
    # Sunday 2026-11-15 ends at the Monday midnight that the next week starts at.
    assert run_main("--config", str(install(tmp_path, as_of="2026-11-15")))[0] == 0
    out = tmp_path / "out"
    assert weeks_written(out) == [W09, W02, OCT26]
    assert "not over yet" not in said(tree(read(out, W09)), "range")
    assert index_link(out) == ("Look-back, week from Mon 2026-11-09 00:00", W09)
    assert look_back_link(read(out, "index.html")) == W09


def test_another_day_and_hour(tmp_path, monkeypatch):
    in_zone(monkeypatch, timezone(timedelta(hours=-5)))
    config = install(tmp_path, tail=TABLE + 'week_start = "friday 09:00"\nweeks = 1\n')
    assert run_main("--config", str(config))[0] == 0
    out = tmp_path / "out"
    assert weeks_written(out) == ["look-back-week-20261113T0900.html", "look-back-week-20261106T0900.html"]
    assert said(tree(read(out, "look-back-week-20261106T0900.html")), "range") == (
        "Fri 2026-11-06 09:00 to Fri 2026-11-13 09:00")
    assert index_link(out) == ("Look-back, week from Fri 2026-11-06 09:00", "look-back-week-20261106T0900.html")


def test_no_actuals_still_writes_the_weeks(tmp_path):
    code, _, err = run_main("--config", str(install(tmp_path, slots=None)))
    out = tmp_path / "out"
    assert (code, errors(err)) == (0, []) and weeks_written(out) == [W16, W09, W02]
    for file in (W16, W09, W02):
        assert said(tree(read(out, file)), "reason").startswith("no data"), file
    assert index_link(out)[1] == W09


def test_older_pages_are_left_and_not_linked(tmp_path):
    config = install(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    old = out / "look-back-week-20200106T0000.html"
    old.write_bytes(b"an older week")
    assert run_main("--config", str(config))[0] == 0
    assert old.read_bytes() == b"an older week"
    for file, page in pages(out).items():
        if file != old.name:
            assert old.name not in page, file


def test_site_build_writes_no_look_back(tmp_path):
    assert run_main("--config", str(install(tmp_path)), "--site", "alpha")[0] == 0
    out = tmp_path / "out"
    assert weeks_written(out) == [] and "ook-back" not in read(out, "sites/alpha.html")


# --- the order of a build ---------------------------------------------------------------------------


def spy(monkeypatch, raises=None):
    """The events of a build, in order: a week's file when its page is drawn, ("write", name) when a file
    is written. `raises` is a function of the draw's number, from 1: the exception it raises, or None."""
    events, real = [], view.render_look_back

    def drawn(look, **how):
        events.append("draw")
        error = raises(events.count("draw")) if raises else None
        if error is not None:
            raise error
        return real(look, **how)

    monkeypatch.setattr(view, "render_look_back", drawn)
    real_write = build.write_confined

    def write(roots, path, data, **kwargs):
        events.append(("write", path.name))
        return real_write(roots, path, data, **kwargs)

    monkeypatch.setattr(build, "write_confined", write)
    return events


def test_each_week_is_drawn_once_before_any_page_is_written(tmp_path, monkeypatch):
    config = install(tmp_path)
    events = spy(monkeypatch)
    assert run_main("--config", str(config))[0] == 0
    assert events.count("draw") == 3
    assert max(i for i, e in enumerate(events) if e == "draw") < min(i for i, e in enumerate(events) if e != "draw")
    for file in (W16, W09, W02):
        assert events.count(("write", file)) == 1, file


# --- a week that fails ------------------------------------------------------------------------------


def test_one_week_that_cannot_be_drawn(tmp_path, monkeypatch):
    config = install(tmp_path)
    spy(monkeypatch, lambda n: RuntimeError("no ink") if n == 2 else None)  # the second drawn: the middle week
    code, _, err = run_main("--config", str(config))
    out = tmp_path / "out"
    assert code == 1 and errors(err) == [f"gantry: error: cannot render {W09}: RuntimeError: no ink"]
    assert weeks_written(out) == [W16, W02]
    # Neither neighbor links it, and neither links the other across the gap.
    assert week_links(read(out, W16)) is None and week_links(read(out, W02)) is None
    assert all((out / file).is_file() for file in (*VIEWS, "sites/alpha.html", "sites/beta.html"))
    assert index_link(out)[1] == W02
    for file, page in pages(out).items():
        assert look_back_link(page) == W02 and W09 not in page, file


def test_a_render_error_with_no_message(tmp_path, monkeypatch):
    config = install(tmp_path)
    spy(monkeypatch, lambda n: RuntimeError() if n == 3 else None)
    code, _, err = run_main("--config", str(config))
    assert code == 1 and errors(err) == [f"gantry: error: cannot render {W02}: RuntimeError"]


@pytest.mark.parametrize("failed, links, newest", [
    (W09, {W16: None, W02: [OCT26], OCT26: [W02]}, W02),
    (W02, {W16: [W09], W09: [W16], OCT26: None}, W09),
    (OCT26, {W16: [W09], W09: [W02, W16], W02: [W09]}, W09),
])
def test_one_week_that_cannot_be_written(tmp_path, failed, links, newest):
    config = install(tmp_path, tail=TABLE + "weeks = 3\n")
    out = tmp_path / "out"
    block(out, failed)
    code, stdout, err = run_main("--config", str(config))
    assert code == 1 and len(errors(err)) == 1 and errors(err)[0].startswith(f"gantry: error: cannot write {failed}: ")
    assert str(tmp_path) not in errors(err)[0]
    assert weeks_written(out) == sorted(links, reverse=True) and failed not in stdout
    for file, want in links.items():
        got = week_links(read(out, file))
        assert (got if got is None else sorted(href for _, href in got)) == (want if want is None else sorted(want)), file
    # The index names a page that is there. The bar was fixed before the first write, so it keeps its link.
    assert index_link(out)[1] == newest
    for file in ("index.html", "strategic.html"):
        assert failed not in content_links(read(out, file)), file
    assert look_back_link(read(out, "index.html")) == W09


def test_a_week_that_fails_the_second_draw(tmp_path, monkeypatch):
    config = install(tmp_path)
    out = tmp_path / "out"
    block(out, "sites/beta.html")
    events = spy(monkeypatch, lambda n: RuntimeError("second") if n == 5 else None)  # W09, drawn again
    code, _, err = run_main("--config", str(config))
    assert events.count("draw") == 6
    assert code == 1 and f"gantry: error: cannot render {W09}: RuntimeError: second" in errors(err)
    assert weeks_written(out) == [W16, W02] and events.count(("write", W09)) == 0
    assert week_links(read(out, W16)) is None and week_links(read(out, W02)) is None


def test_a_week_that_failed_its_first_draw_is_not_drawn_again(tmp_path, monkeypatch):
    config = install(tmp_path)
    block(tmp_path / "out", "sites/beta.html")
    events = spy(monkeypatch, lambda n: RuntimeError("first") if n == 2 else None)
    code, _, err = run_main("--config", str(config))
    assert events.count("draw") == 5  # three, then the two that drew
    assert code == 1 and [line for line in errors(err) if "look-back" in line] == [
        f"gantry: error: cannot render {W09}: RuntimeError: first"]


def test_a_failed_site_page_leaves_the_weeks(tmp_path):
    config = install(tmp_path)
    out = tmp_path / "out"
    block(out, "sites/alpha.html")
    run_main("--config", str(config))
    assert weeks_written(out) == [W16, W09, W02]
    issues = [href for href in content_links(read(out, W09)) if href.startswith("sites/")]
    assert issues and all(href.startswith("sites/beta.html") for href in issues)
    for file in (W16, W09, W02):
        assert [href for href in content_links(read(out, file)) if not lands(out, file, href)] == [], file


class Broken(tzinfo):
    """A zone the machine cannot answer for, as Windows' own is for a far year."""

    def utcoffset(self, when):
        raise OSError(22, "Invalid argument")


@pytest.mark.parametrize("zone, as_of, line", [
    (UTC, "9999-12-31", "gantry: error: cannot work out the look-back weeks: OverflowError: date value out of range"),
    (Broken(), "2026-11-17", "gantry: error: cannot work out the look-back weeks: OSError: Invalid argument"),
])
def test_weeks_that_cannot_be_worked_out(tmp_path, monkeypatch, zone, as_of, line):
    in_zone(monkeypatch, zone)
    code, _, err = run_main("--config", str(install(tmp_path, as_of=as_of)))
    out = tmp_path / "out"
    assert code == 1 and [e for e in errors(err) if "look-back" in e] == [line]
    assert weeks_written(out) == [] and all((out / file).is_file() for file in VIEWS)
    assert index_link(out) is None and look_back_link(read(out, "index.html")) is None


def test_weeks_outside_the_machine_clock(tmp_path, monkeypatch):
    """With the machine's own zone, Windows cannot place a day of 1960 and Linux can. Either the weeks are
    written, or the one line says why not: no exception leaves the build, and every other view is written."""
    monkeypatch.undo()
    code, _, err = run_main("--config", str(install(tmp_path, as_of="1960-01-04", slots=None)))
    out = tmp_path / "out"
    assert all((out / file).is_file() for file in VIEWS) and "Traceback" not in err
    about = [e for e in errors(err) if "look-back" in e]
    if weeks_written(out):
        assert len(weeks_written(out)) == 3 and about == []
    else:
        assert code == 1 and len(about) == 1
        assert about[0].startswith("gantry: error: cannot work out the look-back weeks: ")


# --- a clock change ---------------------------------------------------------------------------------


def test_page_of_the_week_across_a_clock_change(tmp_path, monkeypatch):
    """The second acceptance criterion, on the page: the week across the change of 2026-11-01 starts and
    ends at the configured hour."""
    in_zone(monkeypatch, Eastern())
    config = install(tmp_path, tail=TABLE + 'week_start = "friday 09:00"\nweeks = 1\n', as_of="2026-11-08")
    assert run_main("--config", str(config))[0] == 0
    out = tmp_path / "out"
    assert weeks_written(out) == ["look-back-week-20261106T0900.html", "look-back-week-20261030T0900.html"]
    t = tree(read(out, "look-back-week-20261030T0900.html"))
    assert said(t, "range") == "Fri 2026-10-30 09:00 to Fri 2026-11-06 09:00"
    assert said(t, "zone") == "24-hour times, at offset -04:00, then -05:00 after the clock change"


def test_page_of_a_week_whose_start_is_skipped(tmp_path, monkeypatch):
    """02:30 on 2026-03-08 is not on this zone's clock. The file and the links keep the configured time,
    and the page's own heading gives the instant, within the hour of it."""
    zone = Eastern()
    in_zone(monkeypatch, zone)
    config = install(tmp_path, tail=TABLE + 'week_start = "sunday 02:30"\nweeks = 1\n', as_of="2026-03-10")
    assert run_main("--config", str(config))[0] == 0
    out = tmp_path / "out"
    skipped, older = "look-back-week-20260308T0230.html", "look-back-week-20260301T0230.html"
    assert weeks_written(out) == [skipped, older]
    assert week_links(read(out, older)) == [("Week after, from Sun 2026-03-08 02:30", skipped)]
    reference = datetime(2026, 3, 11, tzinfo=zone).astimezone(UTC)
    start = last_weeks(load_config(config).look_back.week_start, 1, reference, zone)[0].start.astimezone(zone)
    assert abs(start.replace(tzinfo=None) - datetime(2026, 3, 8, 2, 30)) <= timedelta(hours=1)
    assert said(tree(read(out, skipped)), "range").startswith(f"Sun 2026-03-08 {start:%H:%M} to ")
    assert re.fullmatch(r"Sun 2026-03-01 02:30 to Sun 2026-03-08 [0-9]{2}:[0-9]{2}", said(tree(read(out, older)), "range"))


# --- the strategic page's links ---------------------------------------------------------------------

OCT19 = "look-back-week-20261019T0000.html"


def strategic_links(out):
    """(the href of each row of the block across built sites, None for a row with no link, or None when
    the block has no rows; every href of a row link on the whole page; the single link's hrefs)."""
    page = read(out, "strategic.html")
    t = tree(page)
    rows = None
    if has_id(t, "pace-all") and find(t, "li", within=by_id(t, "pace-all")):
        rows = []
        for li in find(t, "li", within=by_id(t, "pace-all")):
            hrefs = [t.elements[a]["attrs"]["href"] for a in find(t, "a", within=li)]
            assert len(hrefs) <= 1
            rows.append(hrefs[0] if hrefs else None)
    by_text = {}
    for el in t.elements:
        if el["tag"] == "a":
            by_text.setdefault("".join(el["text"]), []).append(el["attrs"]["href"])
    return (rows, by_text.get(strategic_view.LOOK_BACK_WEEK, []), by_text.get(strategic_view.LOOK_BACK_NEWEST, []))


def figures(out):
    """Every figure on the strategic page, as (kind, text)."""
    t = tree(read(out, "strategic.html"))
    return [(el["attrs"]["data-figure"], "".join(el["text"])) for el in t.elements if "data-figure" in el["attrs"]]


def test_week_rows_link_their_look_back(tmp_path):
    assert run_main("--config", str(install(tmp_path, tail=TABLE)))[0] == 0  # the default: four weeks
    out = tmp_path / "out"
    assert weeks_written(out) == [W16, W09, W02, OCT26, OCT19]
    rows, row_links, single = strategic_links(out)
    mondays = [week["monday"] for week in page_data(read(out, "strategic.html"))["pace_all"]["weeks"]]
    assert len(mondays) == 8 and mondays == sorted(mondays) and mondays[-1] == "2026-11-16"
    want = [None] * 3 + [f"look-back-week-{monday.replace('-', '')}T0000.html" for monday in mondays[3:]]
    assert rows == want and sorted(want[3:], reverse=True) == weeks_written(out)
    # Only the block across built sites links its rows: a panel's rows are one site's.
    assert sorted(row_links) == sorted(want[3:]) and single == []
    assert all(lands(out, "strategic.html", href) for href in row_links)


@pytest.mark.parametrize("week_start, newest", [("friday 09:00", "look-back-week-20261106T0900.html"),
                                                 ("monday 00:01", "look-back-week-20261109T0001.html")])
def test_another_week_start_gives_one_link(tmp_path, week_start, newest):
    config = install(tmp_path, tail=TABLE + f'week_start = "{week_start}"\n')
    assert run_main("--config", str(config))[0] == 0
    out = tmp_path / "out"
    rows, row_links, single = strategic_links(out)
    assert rows == [None] * 8 and row_links == [] and single == [newest]
    assert lands(out, "strategic.html", newest) and index_link(out)[1] == newest


def test_no_actuals_gives_one_link(tmp_path):
    assert run_main("--config", str(install(tmp_path, slots=None)))[0] == 0
    out = tmp_path / "out"
    assert strategic_links(out) == (None, [], [W09])
    t = tree(read(out, "strategic.html"))
    (link,) = [i for i, el in enumerate(t.elements) if el["tag"] == "a" and el["attrs"]["href"] == W09
               and "".join(el["text"]) == strategic_view.LOOK_BACK_NEWEST]
    assert by_id(t, "pace-all") in ancestors(t, link)


def test_no_built_site_gives_one_link(tmp_path):
    """The block across built sites is absent with no built site. The issue's one link has no such
    condition, so it stands where the block would."""
    config = write_site_tree(tmp_path, {"alpha": None}, tail=TABLE + "weeks = 2\n", as_of="2026-11-17")
    run_main("--config", str(config))
    out = tmp_path / "out"
    assert weeks_written(out) == [W16, W09, W02]
    assert not has_id(tree(read(out, "strategic.html")), "pace-all")
    assert strategic_links(out) == (None, [], [W09])


def test_no_finished_week_no_link(tmp_path, monkeypatch):
    config = install(tmp_path, tail=TABLE + 'week_start = "friday 09:00"\nweeks = 2\n')
    spy(monkeypatch, lambda n: RuntimeError("no ink") if n > 1 else None)  # only the week in progress is drawn
    assert run_main("--config", str(config))[0] == 1
    out = tmp_path / "out"
    assert weeks_written(out) == ["look-back-week-20261113T0900.html"]
    assert strategic_links(out) == ([None] * 8, [], []) and index_link(out) is None
    assert look_back_link(read(out, "index.html")) is None


def test_a_week_that_was_not_written_has_no_row_link(tmp_path):
    config = install(tmp_path, tail=TABLE)
    out = tmp_path / "out"
    block(out, W02)
    assert run_main("--config", str(config))[0] == 1
    rows, row_links, single = strategic_links(out)
    assert sorted(row_links, reverse=True) == [W16, W09, OCT26, OCT19] and single == []
    assert rows[-3:] == [None, W09, W16]


def test_the_links_change_no_figure(tmp_path):
    """The link gives no count, and stands outside the figure it follows: a reader of the figures gets
    the same text with and without it."""
    for name, tail in (("with", TABLE), ("without", "")):
        assert run_main("--config", str(install(tmp_path / name, tail=tail)))[0] == 0
    assert figures(tmp_path / "with" / "out") == figures(tmp_path / "without" / "out")
    with_data, without = (page_data(read(tmp_path / name / "out", "strategic.html")) for name in ("with", "without"))
    assert with_data["pace_all"] and {**with_data, "stamp": None} == {**without, "stamp": None}  # the data block


# --- the sample installation, and a machine's own zone ----------------------------------------------

SAMPLE_WEEKS = list(LOOK_BACKS)
DOCS = ROOT / "docs"


def test_sample_weeks(tmp_path, monkeypatch):
    """The first acceptance criterion: the sample installation's build writes the week in progress and
    the four before it, and every link lands, from the index and the strategic page too; only the
    installation's own link (#293) leaves the folder, besides the home link (#90)."""
    monkeypatch.setattr(build, "look_back_zone", MACHINE_ZONE)
    code, out, _, err = demo_build(tmp_path, monkeypatch)
    assert (code, errors(err)) == (0, [])
    assert weeks_written(out) == SAMPLE_WEEKS
    written = pages(out)
    for rel, text in written.items():
        assert [href for href in page_links(text) if not lands(out, rel, href)] == [SAMPLE_LINK[1]], rel
    assert index_link(out)[1] == SAMPLE_WEEKS[1]
    assert look_back_link(written["week.html"]) == SAMPLE_WEEKS[1]
    linked = [href for href in content_links(written["strategic.html"]) if href.startswith(nav.LOOK_BACK_PREFIX)]
    assert linked and set(linked) <= set(SAMPLE_WEEKS)
    for older, newer in zip(SAMPLE_WEEKS[1:], SAMPLE_WEEKS):
        assert newer in [href for _, href in week_links(written[older])]
        assert older in [href for _, href in week_links(written[newer])]


# A child build under the TZ the caller names. It first prints its own offset from UTC in hours on
# 2026-01-20, so a test knows the zone took effect, on Linux and on Windows.
CHILD = """
import sys
from datetime import datetime
from pathlib import Path

print(datetime(2026, 1, 20, 12).astimezone().utcoffset().total_seconds() / 3600, flush=True)
from gantry import stamp
from gantry.cli import main

if sys.argv[2]:
    stamp.sample_dir = lambda: Path(sys.argv[2])
sys.exit(main(["build", "--config", sys.argv[1]]))
"""


def build_in_zone(tz, config, sample=""):
    """`gantry build --config <config>` in a child whose TZ is `tz`; with `sample`, that folder is the
    sample directory. The child's offset from UTC, in hours, on 2026-01-20."""
    env = child_env(ROOT)
    env["TZ"] = tz
    ran = subprocess.run([sys.executable, "-P", "-B", "-c", CHILD, str(config), str(sample)], env=env,
                         capture_output=True, timeout=300)
    assert ran.returncode == 0, ran.stderr.decode("utf-8", "replace")
    return float(ran.stdout.decode("utf-8").split()[0])


def test_sample_weeks_are_the_same_bytes_in_any_time_zone(tmp_path):
    """The first acceptance criterion's time zones: the sample build is the same bytes on a machine
    nine hours ahead of UTC and on one five hours behind it."""
    copy = copy_samples(tmp_path)
    built = {}
    for tz, offset in (("JST-9", 9.0), ("EST5EDT", -5.0)):
        assert build_in_zone(tz, copy / "gantry.sample.toml", sample=copy) == offset
        built[tz] = written_bytes(copy / "out")
        shutil.rmtree(copy / "out")
    assert set(SAMPLE_WEEKS) <= set(built["JST-9"])
    assert sorted(built["JST-9"]) == sorted(built["EST5EDT"])
    assert [name for name in built["JST-9"] if built["JST-9"][name] != built["EST5EDT"][name]] == []


def test_build_in_a_machine_zone_that_changes_its_clock(tmp_path):
    """The second acceptance criterion end to end: a build outside sample mode, on a machine whose own
    zone changed its clock on 2026-11-01, writes the week across the change from 09:00 to 09:00."""
    config = install(tmp_path, tail=TABLE + 'week_start = "friday 09:00"\nweeks = 1\n', as_of="2026-11-08")
    assert build_in_zone("EST5EDT", config) == -5.0
    out = tmp_path / "out"
    assert weeks_written(out) == ["look-back-week-20261106T0900.html", "look-back-week-20261030T0900.html"]
    t = tree(read(out, "look-back-week-20261030T0900.html"))
    assert said(t, "range") == "Fri 2026-10-30 09:00 to Fri 2026-11-06 09:00"
    assert said(t, "zone") == "24-hour times, at offset -04:00, then -05:00 after the clock change"


# --- the documents ----------------------------------------------------------------------------------


def test_docs_state_the_build():
    """The documents give each line a failed week prints, as the build words it, and the form of a
    look-back page's file name."""
    file = view.week_file(datetime(2026, 11, 16)).replace("20261116T0000", "<start>")
    assert file == "look-back-week-<start>.html"
    lines = ["gantry: error: " + text for text in (
        build.LOOK_BACK_RENDER_ERROR.format(file=file).format(type="<type>", message="<message>"),
        build.LOOK_BACK_RENDER_ERROR_BARE.format(file=file).format(type="<type>"),
        build.LOOK_BACK_WRITE_ERROR.format(file=file, why="<reason>"),
        build.LOOK_BACK_WEEKS_ERROR.format(type="<type>", message="<message>"))]
    for name in ("worksite-page.md", "look-back.md"):
        text = (DOCS / name).read_bytes().decode("utf-8")
        for line in lines:
            assert f"`{line}`" in text, (name, line)
        assert f"`<output_dir>/{file}`" in text or f"`{file}`" in text, name


def test_the_build_help_names_the_look_back_pages(capsys):
    """`gantry build --help` lists what a full build writes, in order: the weeks come after the week view."""
    with pytest.raises(SystemExit):
        cli_main(["build", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    week, weeks, strategic = (text.index(part) for part in (
        "<output_dir>/week.html", "<output_dir>/look-back-week-<start>.html", "<output_dir>/strategic.html"))
    assert week < weeks < strategic
    assert "[look_back]" in text
