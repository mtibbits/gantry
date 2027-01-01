"""The Do list on daily.html as the full build writes it (#296): from which machines, and what a fault does.

docs/daily-screen.md, "The Do list", states the rules. tests/test_do_list.py has the rules themselves.
"""

from datetime import timedelta
from pathlib import Path

import helpers_daily as h
import helpers_lanes as hl
import pytest
from helpers_config import copy_samples, demo_build, lands, run_main
from page_script.harness import open_page
from test_daily_page import COMFORT, NOW, command_texts, daily_in, do_rows, install, shown
from test_daily_script import listed
from test_do_list import ANSWERED, items
from test_lane_board import write_plan
from test_nav import block
from test_worksite_page import by_id, find, tree

from gantry import build, do_list
from gantry.config import load_config
from gantry.snapshot_writer import to_json
from gantry.views import daily

pytestmark = pytest.mark.verifies("gantry:FR-42")

TAKEN = NOW - timedelta(seconds=30)
LANE = ("gate", "gannet", ["alpha"], ["Issue-20"])
DONE = [hl.record(20, hl.DONE, site="alpha")]
NOT_WORKED_OUT = "cannot confirm: the lanes could not be worked out"
FAULT = "cannot draw the Do list on daily.html: RuntimeError: it broke"


def question(issue=20):
    return hl.record(issue, stuck=hl.QUESTION, site="alpha")


def snapshot(machine, *content, **parts):
    return to_json(hl.snapshot(machine, *content, **{"projects": ("alpha", "beta"), "taken_at": TAKEN, **parts}))


def lane_install(folder, *content, lanes=(LANE,), machines=("gannet",), **parts):
    """test_daily_page's install with a lane plan, and a snapshot of gannet's with this content."""
    tables = "".join(f'\n[machine.{name}]\nfile = "{name}.json"\n' for name in machines)
    config = install(folder, tail=tables, lane_plan='"lane-plan.toml"')
    write_plan(folder, *lanes)
    if "gannet" in machines:
        (folder / "gannet.json").write_bytes(snapshot("gannet", *content, **parts))
    return config


def built(folder):
    """(the result, the page, its data) of a build of the folder's config at NOW."""
    result, _, error = build.write_all(build.build_all(load_config(folder / "gantry.toml"), now=NOW))
    assert error is None
    return (result, *daily_in(folder / "out"))


def add_fire(folder):
    (folder / "fires.md").write_bytes(b"- [ ] 2026-01-10 @alpha the crane is down\n")


def broken(*args, **kwargs):
    raise RuntimeError("it broke")


def break_list(monkeypatch, call=1):
    """Make working out the Do list fail from this call on, counted from 1, but for the one that says so."""
    real, made = do_list.do_value, []

    def do_value(inputs, **options):
        made.append(inputs)
        if inputs is not None and len(made) >= call:
            broken()
        return real(inputs, **options)

    monkeypatch.setattr(do_list, "do_value", do_value)
    return made


# --- what a build can say ---------------------------------------------------------------------


def test_nothing_needs_you_is_said(node, tmp_path):
    """The positive control: everything read and current, and the page opened while it is."""
    lane_install(tmp_path, *DONE)
    result, page, data = built(tmp_path)
    assert result.daily_error is result.lanes_error is None
    assert (data["do"]["state"], data["do"]["unconfirmed"], items(data["do"])) == ("unchecked", [], [])
    assert not [one for one in COMFORT if one in shown(tree(page))]
    with open_page(tmp_path / "out" / "daily.html", clock=NOW) as live:
        assert h.seen(live) == h.CONFIRMED and listed(live) == ("none", "nothing needs you")


def test_a_lane_can_start_is_said(node, tmp_path):
    lane_install(tmp_path)
    _, _, data = built(tmp_path)
    (item,) = data["do"]["start"]
    assert (item["kind"], item["issue"], item["href"]) == ("next", "Issue-20", "sites/alpha.html#leaf-Issue-20")
    with open_page(tmp_path / "out" / "daily.html", clock=NOW) as live:
        assert listed(live) == ("can-start", "nothing to decide; 1 lane can start")
        text = live.query("main")[0].text
        assert "nothing needs you" not in text and "needs you" not in text and "need you" not in text


def test_the_fires_and_their_doubts_reach_the_list(node, tmp_path):
    """What #34 could not confirm stops the list from saying that nothing is waiting, and a fire is named."""
    lane_install(tmp_path, *DONE)
    add_fire(tmp_path)
    built(tmp_path)
    with open_page(tmp_path / "out" / "daily.html", clock=NOW) as live:
        assert listed(live) == ("fires-only", "only the fires above")
    (tmp_path / "fires.md").write_bytes(b"- [?] what\n")
    _, _, data = built(tmp_path)
    assert data["do"]["state"] == "cannot-confirm" and data["do"]["text"] == f"cannot confirm: {data['reasons'][0]}"


@pytest.mark.parametrize("old", (False, True))
def test_question_only_in_a_snapshot(node, tmp_path, old):
    """AC4: no STUCK file is on this machine, so the fires do not know of it."""
    lane_install(tmp_path, question(), **({"taken_at": NOW - timedelta(hours=9)} if old else {}))
    result, page, data = built(tmp_path)
    assert result.fires.fires == () and data["do"]["decide"][0]["kind"] == "question"
    (row,) = do_rows(tree(page)).values()
    assert command_texts(tree(page), row) == [f"/devagent:answer alpha Issue-20 01 {one}" for one in ("east", "west")]
    assert ("last seen 2026-01-13" in page) == old
    with open_page(tmp_path / "out" / "daily.html", clock=NOW) as live:
        assert h.seen(live)[:2] == ("none-at-build", "nothing on fire at the last build; 1 thing needs you")
        assert listed(live) == (("needs-unconfirmed", "1 thing needs you; cannot confirm the list is complete") if old
                                else ("needs", "1 thing needs you"))


def names_it(folder, text):
    """No comforting text of the Do list, at the build's own time, and this text in the section."""
    with open_page(folder / "out" / "daily.html", clock=NOW) as live:
        assert listed(live)[0] in ("cannot-confirm", "needs-unconfirmed")
        said = live.query("#do")[0].text
        assert text in said and not [one for one in COMFORT if one in said]


@pytest.mark.parametrize("old", (False, True))
def test_one_machine_missing_or_old(node, tmp_path, old):
    lane_install(tmp_path, *DONE, machines=("gannet", "tern"))
    if old:
        (tmp_path / "tern.json").write_bytes(snapshot("tern", taken_at=NOW - timedelta(minutes=3)))
    built(tmp_path)
    names_it(tmp_path, "tern: ")


@pytest.mark.parametrize("parts, text", [
    ({"content": [hl.session("unknown", 2, site="alpha", name="berth")]}, "berth"),
    ({"not_read": [("checklist", "it is too large", "alpha", "Issue-2")]}, "alpha:Issue-2"),
], ids=["a session of unknown state", "a checklist not read"])
def test_unknown_session_and_unread_checklist(node, tmp_path, parts, text):
    parts = dict(parts)
    lane_install(tmp_path, *DONE, *parts.pop("content", []), **parts)
    built(tmp_path)
    names_it(tmp_path, text)


def test_a_machine_with_an_address_is_named(node, tmp_path):
    """A build asks nobody."""
    lane_install(tmp_path, *DONE)
    config = tmp_path / "gantry.toml"
    config.write_bytes(config.read_bytes() + b'\n[machine.plover]\nurl = "http://plover.example/snapshot.json"\n')
    built(tmp_path)
    names_it(tmp_path, "plover: ")


@pytest.mark.parametrize("parts", ({"lane_plan": None}, {"machines": ()}), ids=["no lane plan", "no machine"])
def test_no_lane_plan_or_no_machine(tmp_path, parts):
    if "machines" in parts:
        lane_install(tmp_path, lanes=(), **parts)
    else:
        install(tmp_path, tail='\n[machine.gannet]\nfile = "gannet.json"\n')
        (tmp_path / "gannet.json").write_bytes(snapshot("gannet", question()))
    _, page, data = built(tmp_path)
    assert "do" not in data and "checked" not in data and 'id="do' not in page


# --- a fault ----------------------------------------------------------------------------------


def do_state(page):
    t = tree(page)
    return " ".join("".join(t.visible).split()), t.elements[by_id(t, "do-state")]["attrs"]


def test_lanes_error_is_not_nothing(tmp_path, monkeypatch):
    """The lanes were not read: the page says so, and the fault is reported once, as the lane board's."""
    copy = copy_samples(tmp_path)
    monkeypatch.setattr(build.lane_board, "read_lanes", broken)
    code, out, _, stderr = demo_build(tmp_path, monkeypatch, copy=copy)
    assert code == 1 and stderr.count("it broke") == 1
    assert "gantry: error: cannot render lanes.html: RuntimeError: it broke" in stderr.splitlines()
    text, attrs = do_state((out / "daily.html").read_bytes().decode("utf-8"))
    assert NOT_WORKED_OUT in text and attrs == {"id": "do-state", "data-state": "cannot-confirm"}


@pytest.mark.parametrize("call", (1, 2))
def test_a_fault_in_the_do_list_keeps_the_fires(tmp_path, monkeypatch, call):
    """On the first draw, or on the second, which a site page that failed to write causes."""
    lane_install(tmp_path, question())
    add_fire(tmp_path)
    if call == 2:
        block(tmp_path / "out", "sites/beta.html")
    made = break_list(monkeypatch, call)
    result, page, data = built(tmp_path)
    assert result.daily_error == FAULT and len(made) == call + 1
    text, attrs = do_state(page)
    assert NOT_WORKED_OUT in text and "the crane is down" in text
    assert attrs["data-state"] == "cannot-confirm" and data["state"] == "fires"


def test_a_fault_in_drawing_the_list_keeps_the_fires(tmp_path, monkeypatch):
    lane_install(tmp_path, question())
    add_fire(tmp_path)
    monkeypatch.setattr(daily._DoList, "item", broken)
    result, page, _ = built(tmp_path)
    assert result.daily_error == FAULT
    assert NOT_WORKED_OUT in do_state(page)[0] and "the crane is down" in page


def test_a_do_fault_makes_the_exit_code_1(tmp_path, monkeypatch):
    break_list(monkeypatch)
    code, out, _, stderr = demo_build(tmp_path, monkeypatch, copy=copy_samples(tmp_path))
    assert code == 1 and f"gantry: error: {FAULT}" in stderr.splitlines()
    assert NOT_WORKED_OUT in do_state((out / "daily.html").read_bytes().decode("utf-8"))[0]


def test_a_do_fault_and_an_unwritable_site_page(tmp_path, monkeypatch):
    """The page without its list is drawn again, so that it links no page that was not written."""
    copy = copy_samples(tmp_path)
    block(copy / "out", "sites/harbor.html")
    break_list(monkeypatch)
    _, out, _, stderr = demo_build(tmp_path, monkeypatch, copy=copy)
    page, data = daily_in(out)
    assert f"gantry: error: {FAULT}" in stderr.splitlines() and "site harbor is not built" in stderr
    assert 'href="sites/harbor.html' not in page and 'href="sites/' in page
    assert data["do"]["text"] == NOT_WORKED_OUT


def test_a_lane_board_fault_leaves_the_do_list(tmp_path, monkeypatch):
    """The lanes were worked out, and only lanes.html could not be drawn."""
    lane_install(tmp_path, question())
    block(tmp_path / "out", "sites/beta.html")
    monkeypatch.setattr(build.lanes, "render_lanes", broken)
    result, _, data = built(tmp_path)
    assert result.lanes_error is not None and result.daily_error is None
    assert [item["issue"] for item in data["do"]["decide"]] == ["Issue-20"]


def test_a_second_fault_writes_the_fallback_page(tmp_path, monkeypatch):
    """The list cannot even say that it was not worked out: both faults are named."""
    lane_install(tmp_path, question())
    monkeypatch.setattr(do_list, "do_value", broken)
    result, page, data = built(tmp_path)
    assert data == {"fallback": True} and 'id="do' not in page
    assert result.daily_error == f"{FAULT}; cannot render daily.html: RuntimeError: it broke"


# --- the sample -------------------------------------------------------------------------------


def test_the_sample_shows_the_do_list(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    code, out, _, stderr = demo_build(tmp_path / "a", monkeypatch)
    assert code == 0, stderr
    page, data = daily_in(out)
    do = data["do"]
    assert do["state"] == "needs-unconfirmed" and do["text"].endswith("; cannot confirm the list is complete")
    assert any(line.startswith("plover: ") for line in do["unconfirmed"])
    assert [(group, item["kind"], item["issue"] or item["machine"]) for group in do_list.GROUPS
            for item in do[group]] == [
        ("decide", "stuck", "Issue-13"), ("decide", "stuck", "Issue-14"), ("decide", "question", "Issue-9"),
        ("decide", "stuck", "Issue-16"), ("decide", "down", "tern"), ("decide", "asked", "Issue-4"),
        ("decide", "stuck", "Issue-20"), ("start", "next", "Issue-7")]
    t = tree(page)
    links = [t.elements[i]["attrs"]["href"] for i in find(t, "a", within=by_id(t, "do"))]
    assert links and all(lands(out, "daily.html", href) for href in links)
    _, again, _, _ = demo_build(tmp_path / "b", monkeypatch)
    assert (again / "daily.html").read_bytes() == (out / "daily.html").read_bytes()
