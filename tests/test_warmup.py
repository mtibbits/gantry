"""The warm-up list as text (#33): each task's context lines, its place and estimate, and the day's slice.

docs/daily-screen.md, "The warm-up list", states the rules.
"""

import copy
import dataclasses
import shutil
from datetime import date

import pytest

import helpers_portfolio as hp
from gantry import devagent_records as dr
from gantry import planner, warmup
from gantry.build import build_all
from gantry.config import load_config
from gantry.links import leaf_href
from gantry.roots import directory_roots
from gantry.warmup import context_lines, one_line_cut, place_text, warm_up
from helpers_config import copy_samples, sample_build
from helpers_links import link_dir
from helpers_warmup import (ISSUE, PLANS, UNREAD, as_of, built, checklist, folder, records, site_records, stuck,
                            week_plan)
from test_build import spy_on
from test_question_markers import answer_block, kind_text, question_text

pytestmark = pytest.mark.verifies("gantry:FR-11")

LEAF = hp.site(hp.node("Dredge the berth", issue=ISSUE)).leaves[0]
NO_ISSUE_LEAF = hp.site(hp.node("Tidy the yard")).leaves[0]

NEXT = checklist(("x", "pull"), ("-", "research"), (" ", "draft"), (" ", "scope"))
PARKED = checklist(("x", "pull"), ("-", "research"), ("P", "draft"), (" ", "scope"))
DONE = checklist(("x", "pull"), ("-", "research"))
NO_STEPS = "## Revision 1\n\nnothing here\n"
MARKER = stuck()
QUESTION = question_text(Step="4 scope", Reason="Two berths fit.")
HOLDS = "holds a question for you at step 4 scope: Two berths fit."


def lines(site, leaf=LEAF):
    return context_lines(leaf, site)


def first(**files):
    return lines(records(**files))[0]


# --- the checklist line -----------------------------------------------------------------------


def test_records_not_read():
    not_read = dr.SiteRecords(dr.NOT_READ, "planning directory does not exist", {}, {})
    linked = site_records(skipped={ISSUE: dr.SKIPPED_LINK})
    # The site's rule comes before the one for a leaf with no issue.
    for leaf in (LEAF, NO_ISSUE_LEAF):
        assert lines(not_read, leaf) == ["devagent records could not be read: planning directory does not exist"]
        assert lines(None, leaf) == ["devagent records could not be read: records not read"]
    assert lines(linked) == ["devagent records could not be read: issue folder is a link"]


def test_no_issue_and_no_folder():
    gone = dr.Record(dr.UNREADABLE, None, dr.FOLDER_MISSING)
    assert lines(records(checklist=NEXT), NO_ISSUE_LEAF) == ["no issue id, so no devagent records"]
    assert lines(site_records()) == ["no devagent records yet"]
    assert lines(site_records(dr.IssueRecords(ISSUE, gone, gone, gone))) == ["no devagent records yet"]


@pytest.mark.parametrize("reason", [dr.FOLDER_IS_LINK, dr.FOLDER_NOT_DIR,
                                    dr.FOLDER_CANNOT_READ.format(error="Permission denied")])
def test_folder_fault_is_no_marker(tmp_path, monkeypatch, reason):
    """A folder that failed between the build's two reads gives all three records its reason: no STUCK was seen."""
    issue_dir = tmp_path / ISSUE
    if reason == dr.FOLDER_NOT_DIR:
        issue_dir.write_text("a file")
    elif reason == dr.FOLDER_IS_LINK:
        (tmp_path / "elsewhere").mkdir()
        link_dir(tmp_path / "elsewhere", issue_dir)
    else:
        issue_dir.mkdir()
        listing = dr.list_confined

        def refused(roots, path, **kwargs):
            if str(path) == str(issue_dir):
                raise PermissionError(13, "Permission denied")
            return listing(roots, path, **kwargs)

        monkeypatch.setattr(dr, "list_confined", refused)
    read = dr.read_issue_records(directory_roots([tmp_path]), issue_dir)
    assert lines(site_records(read)) == [f"devagent records could not be read: {reason}"]


def test_each_file_unreadable_is_no_folder_fault(tmp_path):
    for name in (dr.STUCK_FILE, dr.CHECKLIST_FILE, dr.PLAN_FILE):
        (tmp_path / ISSUE / name).mkdir(parents=True)
    read = dr.read_issue_records(directory_roots([tmp_path]), tmp_path / ISSUE)
    assert lines(site_records(read)) == ["STUCK marker could not be read", "plan could not be read"]


def test_a_list_of_issues_is_not_no_issue():
    """Gantry reads no id from a list issue: and does not call it a missing one (#203)."""
    leaf = hp.site(hp.node("Dredge both berths", issue=["Issue-1", "Issue-2"])).leaves[0]
    assert leaf.issue is None
    assert lines(records(checklist=NEXT), leaf) == ["issue: is a list, so no devagent records"]


def test_parked():
    earlier = PARKED + "\n## Revision 2\n\n- [ ]  2. draft\n"
    also = "parked at step 2 draft; a STUCK marker is also present"
    assert first(checklist=PARKED) == first(checklist=earlier) == "parked at step 2 draft"
    assert first(checklist=PARKED, stuck=MARKER) == first(checklist=PARKED, stuck=UNREAD) == also


@pytest.mark.parametrize("marker, line", [
    (MARKER, "stuck at step 2 draft: no berth"),
    (stuck(step=None), "stuck (step not recorded): no berth"),
    (stuck(step=None, reason=None), "stuck (step not recorded): no reason recorded"),
    (stuck(reason=None), "stuck at step 2 draft: no reason recorded"),
    (stuck(reason=" \t"), "stuck at step 2 draft: no reason recorded"),
    (UNREAD, "STUCK marker could not be read"),
])
def test_stuck(marker, line):
    got = lines(records(checklist=NEXT, stuck=marker))
    assert got[0] == line
    assert not any(one.startswith("next:") for one in got)


@pytest.mark.parametrize("state", [PARKED, NEXT], ids=["parked", "unparked"])
@pytest.mark.parametrize("changes, where, reason", [
    ({}, " at step 4 scope", "Two berths fit."),
    ({"Step": None}, " (step not recorded)", "Two berths fit."),
    ({"Reason": None}, " at step 4 scope", "no reason recorded"),
    ({"Step": None, "Reason": None}, " (step not recorded)", "no reason recorded"),
])
def test_held_question(state, changes, where, reason):
    header = {"Step": "4 scope", "Reason": "Two berths fit.", **changes}
    comma = "," if where.startswith(" at") else ""
    for extra, line in (("", f"holds a question for you{where}: {reason}"),
                        (answer_block(), f"question answered, but the answer was not finished{comma}{where}: {reason}")):
        got = lines(records(checklist=state, stuck=question_text(extra, **header)))
        assert got[0] == line
        assert not any(word in one for one in got for word in ("parked", "stuck", "next:"))


def test_another_kind_is_not_a_question():
    marker = kind_text(Step="2 draft", Reason="no progress")
    assert first(checklist=PARKED, stuck=marker) == "parked at step 2 draft; a STUCK marker is also present"
    assert first(checklist=NEXT, stuck=marker) == "stuck at step 2 draft: no progress"


def test_question_agrees_with_the_fires(tmp_path):
    """The list and the fires call one marker the same thing: a question, though its issue is parked."""
    built = sample_build(tmp_path)
    quarry = next(site for site in built.sites if site.name == "quarry")
    read = dr.read_issue_records(built.roots, quarry.planning_dir / "Issue-9", site="quarry")
    leaf = next(leaf for leaf in built.inputs["quarry"].data.leaves if leaf.issue == "Issue-9")
    assert read.checklist.value.parked
    assert lines(site_records(read), leaf)[0] == (
        "holds a question for you at step 4 scope: The calibration weights are on loan to another site.")
    assert [one.kinds for one in built.fires.fires if (one.site, one.issue) == ("quarry", "Issue-9")] == [("stuck",)]


def test_checklist_states():
    assert first(checklist=UNREAD) == "checklist could not be read"
    assert first(plan="") == "no checklist yet"
    assert first(checklist=NO_STEPS) == first(checklist=NEXT + "\n## Revision 2\n") == "checklist lists no steps"
    assert first(checklist=DONE) == "all workflow steps done"


@pytest.mark.parametrize("glyph, state", [
    (" ", "not started"), ("~", "in progress"), ("?", "blocked externally"), ("!", "marked stuck; no STUCK marker"),
    ("o", "state not known")])
def test_next_step(glyph, state):
    assert first(checklist=checklist(("x", "pull"), (glyph, "draft"))) == f"next: step 1 draft ({state})"


@pytest.mark.parametrize("files, line", [
    # A question comes before parked, stuck and every checklist state.
    ({"checklist": PARKED, "stuck": QUESTION}, HOLDS),
    ({"checklist": NEXT, "stuck": QUESTION}, HOLDS),
    ({"checklist": UNREAD, "stuck": QUESTION}, HOLDS),
    # Parked comes before a STUCK marker; a STUCK marker before what the checklist says.
    ({"checklist": PARKED, "stuck": MARKER}, "parked at step 2 draft; a STUCK marker is also present"),
    ({"checklist": UNREAD, "stuck": MARKER}, "stuck at step 2 draft: no berth"),
    ({"stuck": MARKER}, "stuck at step 2 draft: no berth"),
    ({"checklist": NO_STEPS, "stuck": MARKER}, "stuck at step 2 draft: no berth"),
    ({"checklist": DONE, "stuck": MARKER}, "stuck at step 2 draft: no berth"),
    ({"checklist": NEXT, "stuck": MARKER}, "stuck at step 2 draft: no berth"),
    # Parked in an earlier block comes before what the active block says.
    ({"checklist": PARKED + "\n## Revision 2\n"}, "parked at step 2 draft"),
    ({"checklist": PARKED + "\n## Revision 2\n\n- [x]  2. draft\n"}, "parked at step 2 draft"),
])
def test_first_rule_wins(files, line):
    """Each pair of rules that one record can satisfy; the first two rules' pairs are in their own tests."""
    assert first(**files) == line


@pytest.mark.parametrize("name", ["stuck", "checklist", "plan"])
def test_a_record_that_was_not_opened_raises(name):
    """A `listed` record says a file is there and was not opened: worded as a missing one it would be a lie."""
    listed = dataclasses.replace(folder(checklist=NEXT), **{name: dr.Record(dr.LISTED, None, None)})
    with pytest.raises(ValueError, match=f"{name} of {ISSUE} was not opened"):
        lines(site_records(listed))


# --- the plan line and the cut ----------------------------------------------------------------


BOXES = "## Tasks\n\n- [x] Sound the channel\n- [ ] Dredge the berth\n- [ ] Lay the fenders\n"
UNMARKED = "first task: Sound the channel (this plan does not mark tasks done)"


@pytest.mark.parametrize("plan, line", [
    (BOXES, "next task: Dredge the berth"),
    (BOXES.replace("[ ]", "[X]"), "all plan tasks ticked"),
    (BOXES.replace("[x]", "[ ]"), UNMARKED),
    ("## Tasks\n\n### Task 1: Sound the channel\n", UNMARKED.replace("Sound", "Task 1: Sound")),
    ("## Tasks\n\n1. Sound the channel\n2. Dredge the berth\n", UNMARKED),
    ("## Tasks\n\nSound the channel, then dredge.\n", "the plan's task list is in a shape Gantry does not read"),
    ("# Plan\n\nDredge it.\n", "the plan lists no tasks"),
    (None, "no plan yet"),
    (UNREAD, "plan could not be read"),
    ("## Tasks\n\n- [x] Sound the channel\n- [ ] \n", "next task: (no text)"),
    ("## Tasks\n\n- [ ]  \t\n", UNMARKED.replace("Sound the channel", "(no text)")),
])
def test_plan_line(plan, line):
    assert lines(records(checklist=NEXT, plan=plan)) == ["next: step 2 draft (not started)", line]


def test_two_lines_at_most():
    """A site or a leaf with no records to read gets one line; every other checklist line is followed by the plan's."""
    one = [lines(None), lines(records(), NO_ISSUE_LEAF), lines(site_records()),
           lines(site_records(skipped={ISSUE: dr.SKIPPED_LINK}))]
    assert [len(got) for got in one] == [1, 1, 1, 1]
    states = [{"checklist": state, "stuck": marker} for state in (PARKED, NEXT, DONE, NO_STEPS, UNREAD, None)
              for marker in (None, MARKER, UNREAD, QUESTION, question_text(answer_block()))]
    for files in states:
        got = lines(records(**files, plan=BOXES))
        assert len(got) == 2 and got[1] == "next task: Dredge the berth", files


@pytest.mark.parametrize("letter", ["a", "\U0001f6a2"], ids=["ascii", "outside_bmp"])
def test_line_cut(letter):
    got = lines(records(checklist=NEXT, plan=f"## Tasks\n\n- [x] done\n- [ ] {letter * 200}\n"))[1]
    assert got == "next task: " + letter * 148 + "\u2026" and len(got) == 160
    assert one_line_cut(letter * 160) == letter * 160
    assert one_line_cut(letter * 161) == letter * 159 + "\u2026"
    # The cut never strips: a space as the 159th character stays, so a cut line is always 160 long.
    assert one_line_cut(letter * 158 + " " + letter * 9) == letter * 158 + " \u2026"


def test_one_line():
    reason = "no berth:\nthe quay\tis\r\n \n full"
    got = lines(records(checklist=NEXT, stuck=stuck(reason=reason), plan="## Tasks\n\n- [x] a\n- [ ] lay\t \tit\n"))
    assert got == ["stuck at step 2 draft: no berth: the quay is full", "next task: lay it"]
    kept = "a\u2028b\u2029c\u00a0d"
    assert one_line_cut(kept) == kept
    assert one_line_cut("a\v\f b") == "a b"


# --- the day's slice --------------------------------------------------------------------------

LANE = "runs in a lane; no block needed"


def two_sites():
    """The leaves the fixture plans name; beta's 1.2 has no issue."""
    return {
        "alpha": hp.site(hp.node("Sound the channel", issue="Issue-1", est="2h"),
                         hp.node("Dredge the berth", issue="Issue-2"), hp.node("Lay the fenders", issue="Issue-3")),
        "beta": hp.site(hp.node("Yard", hp.node("Fence it", issue="Issue-1"), hp.node("Tidy it"))),
    }


def sliced(tmp_path, name, **kw):
    plan = week_plan(name)
    return warm_up(plan, built(tmp_path, two_sites(), **kw), as_of(plan))


def keys(warm):
    return [(item.site, item.leaf_key) for item in warm.items]


def days_leaves(day):
    """The day's distinct (site, key) pairs in order of first appearance, straight from the plan."""
    entries = [leaf for block in day["blocks"] for leaf in block["leaves"]] + day["lanes_row"]
    return list(dict.fromkeys((leaf["site"], leaf["key"]) for leaf in entries))


def test_items_in_plan_order(tmp_path):
    got = sliced(tmp_path, "two_blocks_and_lanes")
    assert (got.day, got.is_today, got.status, got.reason) == (date(2026, 1, 20), True, "planned", None)
    assert [(item.site, item.leaf_key, item.issue, item.title, place_text(item), item.in_lane) for item in got.items] == [
        ("alpha", "Issue-2", "Issue-2", "Dredge the berth", "block 1, 2 h", False),
        ("alpha", "Issue-1", "Issue-1", "Sound the channel", "block 1, 2 h", False),
        ("beta", "1.2", None, "Tidy it", "block 2, 2.25 h", False),
        ("beta", "Issue-1", "Issue-1", "Fence it", "block 2, 2.25 h", False),
        ("alpha", "Issue-3", "Issue-3", "Lay the fenders", LANE, True),
    ]
    assert [item.link for item in got.items] == [leaf_href(site, key, from_top=True) for site, key in keys(got)]
    assert got.items[0].link == "sites/alpha.html#leaf-Issue-2"
    assert [item.context for item in got.items[1:3]] == [
        ("no devagent records yet",), ("no issue id, so no devagent records",)]


@pytest.mark.parametrize("name", [*PLANS, "sample"])
def test_order_is_the_plans(tmp_path, name):
    if name == "sample":
        result = sample_build(tmp_path)
        plan, today = result.plan, result.config.as_of
    else:
        plan = week_plan(name)
        result, today = built(tmp_path, two_sites()), as_of(plan)
    before = copy.deepcopy(plan)
    got = warm_up(plan, result, today)
    shown = [day for day in plan.days if got.day is not None and day["date"] == got.day.isoformat()]
    assert keys(got) == (days_leaves(shown[0]) if shown else [])
    assert (len(got.items) > 0) == any(days_leaves(day) for day in plan.days)
    assert plan == before


def test_place(tmp_path):
    twice = sliced(tmp_path / "a", "leaf_in_two_blocks")
    assert keys(twice) == [("alpha", "Issue-1"), ("alpha", "Issue-2")]
    assert [place_text(item) for item in twice.items] == ["blocks 1 and 2", "block 2, 1.5 h"]
    assert twice.items[0].blocks == ((1, 2.0), (2, 1.5))
    three = dataclasses.replace(twice.items[0], blocks=((1, 2.0), (2, 1.0), (3, 1.0)))
    assert place_text(three) == "blocks 1, 2 and 3"

    later = sliced(tmp_path / "b", "planned_again_later")
    assert [(item.leaf_key, item.continues, place_text(item)) for item in later.items] == [
        ("Issue-1", "Wednesday", "block 1, 2 h; continues Wednesday"),
        ("Issue-2", "Friday", "block 1, 2 h; continues Friday"),
        ("Issue-3", "Friday", LANE + "; continues Friday"),
    ]
    # Read a day later, Issue-1 goes on to Friday; Tuesday, now past, is neither shown nor named.
    result = built(tmp_path / "c", two_sites())
    next_day = warm_up(week_plan("planned_again_later"), result, date(2026, 1, 21))
    assert [(item.leaf_key, item.continues) for item in next_day.items] == [("Issue-1", "Friday")]
    last = warm_up(week_plan("planned_again_later"), result, date(2026, 1, 23))
    assert [item.continues for item in last.items] == [None, None, None]


@pytest.mark.parametrize("est, text", [
    ({"lo": 2, "hi": 4}, "2-4 h"), ({"lo": 2.4, "hi": 4}, "2.5-4 h"), ({"lo": 3, "hi": 3}, "3 h"),
    (None, "unestimated"), ({"lo": 0, "hi": 0}, "unestimated"),
])
def test_estimates(tmp_path, est, text):
    leaf = hp.node("Sound the channel", issue="Issue-1", est_json=None if est is None else hp.est("time", **est))
    assert estimate_of(tmp_path, leaf) == text


def test_estimate_in_another_unit(tmp_path):
    leaf = hp.node("Sound the channel", issue="Issue-1", est_json=hp.est("non-time", quantity=3, unit="pr"))
    assert estimate_of(tmp_path, leaf) == "unestimated (3 pr)"


def estimate_of(tmp_path, leaf):
    sites = {"alpha": hp.site(leaf)}
    return warm_up(week_plan("day_off"), built(tmp_path, sites), date(2026, 1, 26)).items[0].estimate_text


def test_a_blank_title_shows_the_key(tmp_path):
    sites = {"alpha": hp.site(hp.node("Sound the channel", issue="Issue-1"))}
    result = built(tmp_path, sites)
    leaves = tuple(dataclasses.replace(leaf, title=" ") for leaf in result.inputs["alpha"].data.leaves)
    data = dataclasses.replace(result.inputs["alpha"].data, leaves=leaves)
    result.inputs["alpha"] = dataclasses.replace(result.inputs["alpha"], data=data)
    assert warm_up(week_plan("day_off"), result, date(2026, 1, 26)).items[0].title == "Issue-1"


@pytest.mark.parametrize("name, day, expected", [
    ("first_day_empty", date(2026, 1, 22), [("beta", "Issue-1"), ("alpha", "Issue-3")]),
    ("day_off", date(2026, 1, 26), [("alpha", "Issue-1")]),
])
def test_nothing_today(tmp_path, name, day, expected):
    got = sliced(tmp_path, name)
    assert (got.day, got.is_today, got.status, got.reason) == (day, False, "nothing_today", None)
    assert keys(got) == expected


def test_nothing_planned(tmp_path):
    got = sliced(tmp_path, "nothing_on_any_day")
    assert got == warmup.WarmUp(None, False, "nothing_planned", None, ())
    assert f" {planner.HORIZON_DAYS} working days" in warmup.SAYS["nothing_planned"]


def test_no_plan(tmp_path):
    got = sliced(tmp_path, "no_plan")
    assert got == warmup.WarmUp(None, False, "no_plan", "no portfolio_file is configured", ())


def test_reads_the_shown_day_only(tmp_path, monkeypatch):
    """Each listed issue folder of the shown day is read once, and no other; the build's own records stay as they were."""
    samples = copy_samples(tmp_path)
    shutil.rmtree(samples / "orchard" / "Issue-4")  # planned today, with no folder
    result = build_all(load_config(samples / "gantry.sample.toml"), samples=samples)
    before = copy.deepcopy(result.records)
    reads = []
    spy_on(monkeypatch, warmup, "read_issue_records",
           before=lambda roots, path, *, site: reads.append((site, path.name, path.parent.name)))
    got = warm_up(result.plan, result, result.config.as_of)
    shown = [(item.site, item.issue) for item in got.items if item.issue is not None]
    listed = [(site, issue) for site, issue in shown if issue in result.records[site].issues]
    assert reads == [(site, issue, site) for site, issue in listed] and reads
    assert ("orchard", "Issue-4") in shown and ("orchard", "Issue-4") not in listed
    assert result.records == before
    # Two leaves of one issue share one read.
    del reads[:]
    leaves = result.inputs["harbor"].data.leaves
    twin = tuple(dataclasses.replace(leaf, issue="Issue-13") if leaf.key == "1.5" else leaf for leaf in leaves)
    data = dataclasses.replace(result.inputs["harbor"].data, leaves=twin)
    inputs = {**result.inputs, "harbor": dataclasses.replace(result.inputs["harbor"], data=data)}
    again = warm_up(result.plan, dataclasses.replace(result, inputs=inputs), result.config.as_of)
    assert [item.issue for item in again.items if item.site == "harbor"] == ["Issue-13", "Issue-13"]
    assert [read[:2] for read in reads].count(("harbor", "Issue-13")) == 1
