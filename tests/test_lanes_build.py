"""lanes.html as the full build writes it (#288): when, from what, with which links, and what a fault does."""

import json
import re
import shutil
from datetime import datetime, timezone

import pytest
from helpers_config import copy_samples, demo_build, lands, replace_bytes, written_bytes
from helpers_docs import markdown_text, section
from test_build import BUILD_HOMES, heading_slugs, view_links
from test_lanes_page import box, items, machine_line, row
from test_nav import block
from test_samples import ROOT
from test_worksite_page import by_id, find, text_of, tree

from gantry import build, lane_states
from gantry.config import load_config

NOW = datetime(2026, 12, 23, 9, 30, tzinfo=timezone.utc)
KEY = 'lane_plan = "lane-plan.toml"\n'
BAR_ENTRY = '<a href="{up}lanes.html"{current}>Lanes</a>'
INDEX_ENTRY = '<li><a href="lanes.html">Lane board</a></li>'
LANES_LINK = ("Lane board", "lanes.html")
NOT_BUILT = "its site has no page, so no link"

pytestmark = pytest.mark.verifies("gantry:FR-35")


def built(tmp_path, monkeypatch, copy=None):
    """(exit code, {path: bytes}, stdout, stderr) of a sample build."""
    code, out, stdout, stderr = demo_build(tmp_path, monkeypatch, copy=copy)
    return code, written_bytes(out), stdout, stderr


def board(files):
    return tree(files["lanes.html"].decode("utf-8"))


def lane_ids(t):
    return [t.elements[i]["attrs"]["id"] for i in find(t, "section", ["lane"])]


def replanned(tmp_path, *changes, text=None):
    """A samples copy with another lane plan: `text`, or the sample's with each (old, new) replaced."""
    copy = copy_samples(tmp_path)
    plan = copy / "lane-plan.toml"
    if text is not None:
        plan.write_bytes(text.encode("utf-8"))
    for old, new in changes:
        replace_bytes(plan, old, new)
    return copy


# --- the sample -------------------------------------------------------------------------------


def test_the_sample_shows_every_state(tmp_path, monkeypatch):
    code, files, _, stderr = built(tmp_path, monkeypatch)
    assert code == 0, stderr
    t = board(files)
    data = json.loads(text_of(t, by_id(t, "gantry-data")))
    assert [(lane["name"], lane["machine"], lane["state"]) for lane in data["lanes"]] == [
        ("cranes", "gannet", "working"), ("stone", "gannet", "needs_you"), ("stone", "tern", "unknown"),
        ("lamp", "gannet", "idle"), ("keeper", "gannet", "waiting"), ("water", "gannet", "blocked"),
        ("quay", "gannet", "empty")]
    assert {lane["state"] for lane in data["lanes"]} == set(lane_states.STATES)
    assert machine_line(t, 0).startswith(
        "gannet: up; snapshot taken 2026-01-19 23:59 UTC, 40 seconds before the sample's time, read in part")
    assert machine_line(t, 1) == (
        "tern: down (no target of the machine answered Prometheus in the last 90 seconds); "
        "old snapshot, taken 2026-01-19 22:10 UTC, 110 minutes before the sample's time")
    assert machine_line(t, 2).startswith("plover: strained (disk C: at 97.2%, limit 95%")
    assert row(t, 2) == ("machine down", "stranded on tern: Issue-8",
                         "Last heard from tern at 2026-01-19 22:10 UTC: a session was working on Issue-8.")
    assert (data["problems"], data["notices"]) == ([], [])


def test_the_sample_page_is_the_same_each_time(tmp_path):
    copy = copy_samples(tmp_path)
    config = load_config(copy / "gantry.sample.toml")
    pages = []
    for now in (NOW, datetime(2028, 2, 29, 1, 2, tzinfo=timezone.utc)):
        _, written, _ = build.write_all(build.build_all(config, samples=copy, now=now))
        assert copy / "out" / "lanes.html" in written
        pages.append((copy / "out" / "lanes.html").read_bytes())
    assert pages[0] == pages[1]


def test_every_issue_link_lands(tmp_path, monkeypatch):
    copy = replanned(tmp_path, ('issues = ["Issue-9", "Issue-8"]\n\n[[lane]]\nname = "lamp"',
                                'issues = ["Issue-9", "Issue-8", "Issue-99"]\n\n[[lane]]\nname = "lamp"'))
    code, files, _, stderr = built(tmp_path, monkeypatch, copy)
    assert code == 0, stderr
    t = board(files)
    boxes = [box(t, n, lane) for lane in range(7)
             for n in range(len(find(t, "div", ["box"], within=by_id(t, f"lane-{lane}"))))]
    linked = [one["href"] for one in boxes if one["href"] is not None]
    unlinked = [one["facts"] for one in boxes if one["href"] is None]
    assert all(lands(copy / "out", "lanes.html", href) for href in linked)
    assert len(linked) >= 12 and [fact.split(";")[0] for fact in unlinked] == ["no leaf, so no link"]


def test_a_machine_with_an_address_is_not_read_by_a_build(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    replace_bytes(copy / "gantry.sample.toml", 'file = "live/gannet.json"', 'url = "http://gannet.example/snapshot.json"')
    code, files, _, stderr = built(tmp_path, monkeypatch, copy)
    assert code == 0, stderr
    t = board(files)
    assert machine_line(t, 0).startswith("gannet: up; snapshot not read by a build")
    assert machine_line(t, 1).startswith("tern: down (")
    assert machine_line(t, 2).startswith("plover: strained (")


# --- a plan with faults -----------------------------------------------------------------------


def test_a_bad_entry_is_on_the_page(tmp_path, monkeypatch):
    copy = replanned(tmp_path, ('note = "After the thaw."', 'nota = "After the thaw."'))
    with open(copy / "lane-plan.toml", "ab") as plan:
        plan.write(b'\n[[lane]]\nname = "ghost"\nmachine = "heron"\nsites = ["harbor"]\nissues = ["Issue-9"]\n')
    code, files, _, stderr = built(tmp_path, monkeypatch, copy)
    assert code == 0, stderr
    t = board(files)
    assert len(lane_ids(t)) == 7
    problems = items(t, "problems")
    assert len(problems) == 2
    assert problems[0].startswith("lane[6].issues[1]") and "nota" in problems[0]
    assert problems[1].startswith("lane[8].machine: ") and "'heron'" in problems[1]


@pytest.mark.parametrize("text", [None, "lane = [\n"])
def test_a_plan_that_cannot_be_read_still_gives_a_page(tmp_path, monkeypatch, text):
    copy = copy_samples(tmp_path)
    if text is None:
        (copy / "lane-plan.toml").unlink()
    else:
        (copy / "lane-plan.toml").write_bytes(text.encode("utf-8"))
    code, files, _, stderr = built(tmp_path, monkeypatch, copy)
    assert code == 0, stderr
    t = board(files)
    assert lane_ids(t) == [] and len(items(t, "problems")) == 1
    assert text_of(t, *find(t, "p", ["none"])) == "The lane plan gives no lane."
    assert LANES_LINK in view_links(copy / "out")


# --- without a plan ---------------------------------------------------------------------------


def without_entries(files):
    """The files of a build with a lane plan, without the bar's entry and the index's."""
    out = {}
    for path, data in files.items():
        if path.endswith(".html") and path != "lanes.html":
            entry = BAR_ENTRY.format(up="../" if path.startswith("sites/") else "", current="").encode()
            assert data.count(entry) == 1, path
            data = data.replace(entry, b"")
        if path == "index.html":
            assert data.count(INDEX_ENTRY.encode()) == 1
            data = re.sub(rb"\s*" + re.escape(INDEX_ENTRY.encode()), b"", data)
        if path != "lanes.html":
            out[path] = data
    return out


def test_no_lane_plan_writes_the_same_files(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    code, files, stdout, stderr = built(tmp_path, monkeypatch, copy)
    assert code == 0 and "lanes.html" in files
    replace_bytes(copy / "gantry.sample.toml", KEY, "")
    shutil.rmtree(copy / "out")
    code, bare, bare_stdout, bare_stderr = built(tmp_path, monkeypatch, copy)
    assert code == 0 and "lanes.html" not in bare
    kept = without_entries(files)
    assert kept.keys() == bare.keys()
    assert re.sub(rb"\s+", b"", kept["index.html"]) == re.sub(rb"\s+", b"", bare["index.html"])
    assert b'<section id="do">' in kept["daily.html"] and b'id="do' not in bare["daily.html"]
    others = kept.keys() - {"index.html", "daily.html"}
    assert {path: kept[path] for path in others} == {path: bare[path] for path in others}
    assert stdout.replace(f"{copy / 'out' / 'lanes.html'}\n", "") == bare_stdout
    assert (stderr, stdout.count("lanes.html")) == (bare_stderr, 1)


# --- faults -----------------------------------------------------------------------------------


def broken(*args, **kwargs):
    raise RuntimeError("it broke")


@pytest.mark.parametrize("name, error, in_bar", [
    ("read_lanes", "cannot render lanes.html: RuntimeError: it broke", False),
    ("lane_value", "cannot render lanes.html: RuntimeError: it broke", False),
    ("render_lanes", "cannot render lanes.html: RuntimeError: it broke", False),
    ("the write", "cannot write lanes.html: ", True),
])
def test_a_fault_is_reported_and_the_rest_is_written(tmp_path, monkeypatch, name, error, in_bar):
    copy = copy_samples(tmp_path)
    _, good, _, _ = built(tmp_path, monkeypatch, copy)
    shutil.rmtree(copy / "out")
    if name == "the write":
        block(copy / "out", "lanes.html")
    else:
        monkeypatch.setattr(build.lanes if name == "render_lanes" else build.lane_board, name, broken)
    code, files, stdout, stderr = built(tmp_path, monkeypatch, copy)
    assert code == 1
    (line,) = [line for line in stderr.splitlines() if "lanes.html" in line]
    assert line.startswith(f"gantry: error: {error}") and (in_bar or line == f"gantry: error: {error}")
    assert files.keys() == good.keys() - {"lanes.html"} and "lanes.html" not in stdout
    assert LANES_LINK not in view_links(copy / "out")
    for path, data in files.items():
        if path.endswith(".html"):
            assert (b">Lanes</a>" in data) == in_bar, path


def test_a_fault_names_no_path(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)

    def refused(*args, **kwargs):
        raise ValueError(f"cannot use {copy / 'lane-plan.toml'}")

    monkeypatch.setattr(build.lane_board, "read_lanes", refused)
    code, _, _, stderr = built(tmp_path, monkeypatch, copy)
    (line,) = [line for line in stderr.splitlines() if "lanes.html" in line]
    assert code == 1 and str(tmp_path) not in line


def test_it_is_rendered_again_after_a_failed_page(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    block(copy / "out", "sites/quarry.html")
    code, out, _, stderr = demo_build(tmp_path, monkeypatch, copy=copy)
    assert "site quarry is not built" in stderr and "lanes.html" not in stderr
    t = tree((out / "lanes.html").read_bytes().decode("utf-8"))
    stone = [box(t, n, 1) for n in range(3)]
    assert [(one["id"], one["href"] is None, NOT_BUILT in one["facts"]) for one in stone] == [
        ("quarry:Issue-3", True, True), ("orchard:Issue-4", False, False), ("quarry:Issue-5", True, True)]


# --- a page that is not the sample ------------------------------------------------------------


def test_a_live_build_has_ages_for_the_script(tmp_path):
    copy = copy_samples(tmp_path)
    config = load_config(copy / "gantry.sample.toml")
    result = build.build_all(config, samples=tmp_path / "another", now=NOW)
    assert result.sample_mode is False
    build.write_all(result)
    page = (copy / "out" / "lanes.html").read_bytes().decode("utf-8")
    t = tree(page)
    assert json.loads(text_of(t, by_id(t, "gantry-data")))["sample"] is False
    assert "the sample's time" not in "".join(t.visible)
    assert [text_of(t, i) for i in find(t, "span", ["age"])] == ["", ""]


# --- the docs ---------------------------------------------------------------------------------


def test_doc_states_the_page():
    text = markdown_text(ROOT / "docs" / "lane-board.md")
    page = " ".join(section(text, "## The page").split())
    for phrase in ("With no such key there is no page, no link to one, and no other change",
                   "A lane plan that cannot be read still gives a page", "**The page is private.**",
                   "the addresses of their links"):
        assert phrase in page, phrase
    limits = " ".join(section(text, "### What the page does not say").split())
    for phrase in ("is a picture of one moment", "120 seconds unless the config says otherwise",
                   "does not turn to `needs you`", "at 00:00 UTC of that day", "`unknown` as soon as the page opens",
                   "A machine's health is as old as the page", "a build reads no health",
                   "gives `refused` as the snapshot's reason", "does not always say that its own machine is down",
                   "turns to the quiet `unknown`, with `Before that: machine down: …`"):
        assert phrase in limits, phrase
    assert {"the-page", "the-pages-value", "what-the-page-does-not-say"} <= heading_slugs(text)


def test_readme_names_the_lane_board():
    text = " ".join(markdown_text(ROOT / "README.md").split())
    assert "- **Lane board**: one row for each place where a Claude session works" in text
    assert "the lane board `lanes.html` when the config names a lane plan" in text


def test_the_builds_homes_name_the_lane_board():
    for rel in BUILD_HOMES:
        text = " ".join((ROOT / rel).read_text(encoding="utf-8").split())
        assert "lanes.html" in text, rel
        if rel != "README.md":
            assert "lanes.html cannot be made or written" in text, rel
