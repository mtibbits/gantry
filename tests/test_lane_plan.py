"""The lane plan reader (#283): gantry/lane_plan.py, from constructed plans.

In order: the file, its version and keys, lanes, issues, text, the sample plan, and
docs/lane-plan.md against the code. docs/lane-plan.md states the rules.
"""

import json
import re
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest

from gantry import lane_plan as lp
from gantry import roots as roots_module
from gantry.config import load_config
from gantry.lane_plan import read_lane_plan
from gantry.milestone import site_leaves
from gantry.model import Leaf
from gantry.sites import config_roots
from helpers_config import sample_build, write_config
from helpers_docs import markdown_text, section
from helpers_links import symlink
from test_samples import md_tables

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "lane-plan.md"
MACHINES = '[machine.gannet]\nfile = "gannet.json"\n[machine.tern]\nfile = "tern.json"\n'

pytestmark = pytest.mark.verifies("gantry:EI-13")


def leaf(issue, title="Set up the crane", state="pending", line=1):
    glyph = {"pending": " ", "done": "x"}[state]
    return Leaf(key=f"k{line}", issue=issue, outline=str(line), title=title, glyph=glyph, state=state,
                open=state != "done", priority=None, deps=(), meta={}, epic=None, line=line)


LEAVES = {
    "harbor": tuple(leaf(f"Issue-{n}", line=n) for n in range(1, 10)),
    "quarry": tuple(leaf(f"Issue-{n}", line=n) for n in range(1, 10)),
    "marsh": None,
}


def installation(tmp_path, data):
    """A config that names a lane plan holding `data` (text or bytes; None writes none), and its roots."""
    config = load_config(write_config(tmp_path, lane_plan='"lanes.toml"', tail=MACHINES))
    if data is not None:
        (tmp_path / "lanes.toml").write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return config, config_roots(config)


def read(tmp_path, data, leaves=LEAVES):
    config, roots = installation(tmp_path, data)
    return read_lane_plan(config, roots, leaves)


def plan(*lanes, top=""):
    """A plan's text: the version, `top`, then each lane's lines."""
    return "lane_plan_version = 1\n" + top + "".join(f"[[lane]]\n{lane}\n" for lane in lanes)


def lane(name='"cranes"', machine='"gannet"', sites='["harbor"]', issues="[]", more=""):
    """One lane's lines, from raw TOML values; None drops a key."""
    keys = {"name": name, "machine": machine, "sites": sites, "issues": issues}
    return "\n".join(f"{key} = {value}" for key, value in keys.items() if value is not None) + "\n" + more


def named(result):
    return [(p.kind, p.where) for p in result.problems]


def names(result):
    return [one.name for one in result.lanes]


def ids(result):
    """Each lane's issues as (site, issue), in order."""
    return [[(one.site, one.issue) for one in entry.issues] for entry in result.lanes]


def problems(result):
    return [(p.kind, p.where, p.message) for p in result.problems]


# --- the file ---------------------------------------------------------------------------------


def opened(monkeypatch):
    """Every path gantry.roots opens from now on, as strings."""
    seen, real = [], open

    def spy(path, *args, **kwargs):
        seen.append(str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(roots_module, "open", spy, raising=False)
    return seen


def test_no_plan_is_none(tmp_path, monkeypatch):
    config = load_config(write_config(tmp_path, tail=MACHINES))
    roots = config_roots(config)
    seen = opened(monkeypatch)
    assert read_lane_plan(config, roots, LEAVES) is None
    assert seen == []


@pytest.mark.parametrize("data, start", [
    (None, "cannot read the lane plan: "),
    (b"x = \"\xff\"\n", "the lane plan is not valid UTF-8 at byte 5"),
    (b"\xef\xbb\xbflane_plan_version = 1\n",
     "the lane plan starts with a UTF-8 byte-order mark; save it without one"),
    (b"x = [", "the lane plan is not valid TOML: "),
    (b"x = " + b"[" * 5000, "the lane plan is not valid TOML: "),
], ids=["missing", "not-utf8", "bom", "not-toml", "too-deep"])
def test_a_file_that_cannot_be_read_is_one_problem(tmp_path, data, start):
    result = read(tmp_path, data)
    assert (result.read, result.lanes, named(result)) == (False, (), [("plan_unreadable", None)])
    message = result.problems[0].message
    assert message.startswith(start) and message.isprintable()
    assert str(tmp_path) not in message and tmp_path.name not in message


def test_a_folder_is_unreadable(tmp_path):
    (tmp_path / "lanes.toml").mkdir()
    result = read(tmp_path, None)
    assert (result.read, named(result)) == (False, [("plan_unreadable", None)])
    assert result.problems[0].message.startswith("cannot read the lane plan: ")


def test_the_file_is_read_only_through_the_roots(tmp_path, monkeypatch):
    config, roots = installation(tmp_path, plan(lane()))
    without = config_roots(replace(config, lane_plan=None))
    seen = opened(monkeypatch)
    result = read_lane_plan(config, without, LEAVES)
    assert seen == []
    assert [(p.kind, p.message) for p in result.problems] == [
        ("plan_unreadable", "cannot read the lane plan: lane_plan is outside the configured roots")]
    assert names(read_lane_plan(config, roots, LEAVES)) == ["cranes"]
    assert [Path(path).name for path in seen] == ["lanes.toml"]


def test_a_link_out_of_the_roots_is_unreadable(tmp_path):
    inside, outside = tmp_path / "in", tmp_path / "outside.toml"
    config, roots = installation(inside, plan(lane()))
    outside.write_text(plan(lane(name='"stray"')), encoding="utf-8")
    (inside / "lanes.toml").unlink()
    symlink(outside, inside / "lanes.toml")
    result = read_lane_plan(config, roots, LEAVES)
    assert (result.read, result.lanes, named(result)) == (False, (), [("plan_unreadable", None)])


def test_a_plan_saved_on_windows_reads(tmp_path):
    text = plan(lane(), lane(name='"stone"', machine='"tern"'))
    assert read(tmp_path / "crlf", text.replace("\n", "\r\n")) == read(tmp_path / "lf", text)


# --- the version and the keys -----------------------------------------------------------------


@pytest.mark.parametrize("line, found", [
    ("", "is missing"),
    ('lane_plan_version = "1"\n', "is a string"),
    ("lane_plan_version = 1.0\n", "is 1.0"),
    ("lane_plan_version = true\n", "is a boolean"),
    ("lane_plan_version = 0\n", "is 0"),
    ("lane_plan_version = 2\n", "is 2"),
], ids=["missing", "string", "float", "boolean", "zero", "newer"])
def test_unknown_version(tmp_path, line, found):
    result = read(tmp_path, line + "surprise = 1\n[[lane]]\n" + lane())
    assert (result.read, result.lanes) == (False, ())
    assert result.problems == (lp.LaneProblem(
        "bad_version", "lane_plan_version",
        f"lane_plan_version {found}; this Gantry reads 1, so the lane plan is not read"),)


def test_unknown_keys(tmp_path):
    result = read(tmp_path, plan(lane(more='colour = "red"\nnote = "x"\n'), top="held_back = true\n'a\\nb' = 1\n"))
    assert problems(result) == [
        ("unknown_key", None, "unknown key 'held_back'; it is ignored"),
        ("unknown_key", None, "unknown key 'a\\\\nb'; it is ignored"),
        ("unknown_key", "lane[1]", "unknown key 'colour'; it is ignored"),
        ("unknown_key", "lane[1]", "unknown key 'note'; it is ignored"),
    ]
    assert result.read and names(result) == ["cranes"]


# --- lanes ------------------------------------------------------------------------------------

NAME = "name must be a name on one line, not {}; the lane is left out"
MACHINE = "machine must be a machine's name, not {}; the lane is left out"
NO_MACHINE = "no [machine.<name>] table in the installation config is named {}; the lane is left out"
BAD_LANES = {
    "no-name": (lane(name=None), "bad_lane", "name",
                "name is missing; it must be a name on one line; the lane is left out"),
    "empty-name": (lane(name='""'), "bad_lane", "name", NAME.format("''")),
    "blank-name": (lane(name='" "'), "bad_lane", "name", NAME.format("' '")),
    "name-with-lf": (lane(name='"a\\nb"'), "bad_lane", "name", NAME.format("'a\\nb'")),
    "name-ends-with-lf": (lane(name='"a\\n"'), "bad_lane", "name", NAME.format("'a\\n'")),
    "name-with-u2028": (lane(name='"a\\u2028b"'), "bad_lane", "name", NAME.format("'a\\u2028b'")),
    "integer-name": (lane(name="3"), "bad_lane", "name", NAME.format("3")),
    "array-name": (lane(name='["a"]'), "bad_lane", "name", NAME.format("an array")),
    "table-name": (lane(name="{a = 1}"), "bad_lane", "name", NAME.format("a table")),
    "no-machine": (lane(machine=None), "bad_lane", "machine",
                   "machine is missing; it must be a machine's name; the lane is left out"),
    "integer-machine": (lane(machine="3"), "bad_lane", "machine", MACHINE.format("3")),
    "array-machine": (lane(machine='["gannet"]'), "bad_lane", "machine", MACHINE.format("an array")),
    "table-machine": (lane(machine="{gannet = 1}"), "bad_lane", "machine", MACHINE.format("a table")),
    "unknown-machine": (lane(machine='"heron"'), "unknown_machine", "machine", NO_MACHINE.format("'heron'")),
    "machine-in-another-case": (lane(machine='"Gannet"'), "unknown_machine", "machine",
                                NO_MACHINE.format("'Gannet'")),
}


@pytest.mark.parametrize("case", BAD_LANES)
def test_a_lane_left_out_is_named_and_hides_no_other(tmp_path, case):
    bad, kind, key, message = BAD_LANES[case]
    result = read(tmp_path, plan(lane(name='"first"'), bad, lane(name='"last"')))
    assert result.problems == (lp.LaneProblem(kind, f"lane[2].{key}", message),)
    assert result.read and names(result) == ["first", "last"]


def test_a_lane_that_is_no_table_is_left_out(tmp_path):
    good = '{name = "last", machine = "gannet", sites = ["harbor"], issues = []}'
    result = read(tmp_path, plan(top=f'lane = [3, "x", [], {good}]\n'))
    assert problems(result) == [
        ("bad_lane", "lane[1]", "this lane must be a table, not 3; the lane is left out"),
        ("bad_lane", "lane[2]", "this lane must be a table, not 'x'; the lane is left out"),
        ("bad_lane", "lane[3]", "this lane must be a table, not an array; the lane is left out"),
    ]
    assert names(result) == ["last"]


def test_one_lane_table_is_named(tmp_path):
    result = read(tmp_path, "lane_plan_version = 1\n[lane]\n" + lane())
    assert (result.read, result.lanes) == (True, ())
    assert result.problems == (lp.LaneProblem(
        "bad_lane", "lane", "lane must be an array of tables ([[lane]]), not a table; no lane is read"),)


@pytest.mark.parametrize("others, kept", [((), []), ((lane(),), ["cranes"])], ids=["alone", "among-others"])
def test_a_misspelt_lane_table_is_named(tmp_path, others, kept):
    # read is true, so docs/lane-plan.md tells a caller to look at the problems before it says "empty".
    result = read(tmp_path, plan(*others) + '[[lanes]]\nname = "stone"\n')
    assert (result.read, names(result)) == (True, kept)
    assert problems(result) == [("unknown_key", None, "unknown key 'lanes'; it is ignored")]


def test_every_fault_of_a_lane_is_named(tmp_path):
    result = read(tmp_path, plan('nmae = "cranes"', lane()))
    assert named(result) == [("unknown_key", "lane[1]"), ("bad_lane", "lane[1].name"),
                             ("bad_lane", "lane[1].machine"), ("bad_site", "lane[1].sites")]
    assert names(result) == ["cranes"]


def test_a_name_repeated_on_one_machine(tmp_path):
    result = read(tmp_path, plan(lane(), lane(sites='["quarry"]'), lane(name='"last"')))
    assert result.problems == (lp.LaneProblem(
        "repeated_lane", "lane[2].name", "lane[1] on 'gannet' is already named 'cranes'; this lane is left out"),)
    assert [(one.name, one.sites) for one in result.lanes] == [("cranes", ("harbor",)), ("last", ("harbor",))]


@pytest.mark.parametrize("unusable", [{"machine": '"heron"'}, {"sites": '["nosuch"]'}, {"sites": "3"}])
def test_a_lane_left_out_does_not_claim_its_name(tmp_path, unusable):
    result = read(tmp_path, plan(lane(**unusable), lane()))
    assert names(result) == ["cranes"]
    assert "repeated_lane" not in [p.kind for p in result.problems]


def test_one_name_on_two_machines_is_no_problem(tmp_path):
    result = read(tmp_path, plan(lane(), lane(machine='"tern"')))
    assert result.problems == ()
    assert [(one.name, one.machine) for one in result.lanes] == [("cranes", "gannet"), ("cranes", "tern")]


UNKNOWN_SITE = "'nosuch' is not a site in the devagent config; it is left out"
NO_SITE = ("no_site", "lane[1].sites", "the lane has no site of this installation; the lane is left out")


@pytest.mark.parametrize("sites, kept, expected", [
    ('["nosuch", "harbor"]', ("harbor",), [("unknown_site", "lane[1].sites[1]", UNKNOWN_SITE)]),
    ('["harbor", 3, "quarry"]', ("harbor", "quarry"),
     [("bad_site", "lane[1].sites[2]", "this site must be a site name, not 3; it is left out")]),
    ('["harbor", ["quarry"]]', ("harbor",),
     [("bad_site", "lane[1].sites[2]", "this site must be a site name, not an array; it is left out")]),
    ('["harbor", {quarry = 1}]', ("harbor",),
     [("bad_site", "lane[1].sites[2]", "this site must be a site name, not a table; it is left out")]),
    ('["harbor", "harbor"]', ("harbor",),
     [("bad_site", "lane[1].sites[2]", "'harbor' is already in this list; it counts once")]),
    ('["nosuch"]', None, [("unknown_site", "lane[1].sites[1]", UNKNOWN_SITE), NO_SITE]),
    ("[]", None, [NO_SITE]),
    ('"harbor"', None, [("bad_site", "lane[1].sites",
                         "sites must be a list of site names, not 'harbor'; the lane is left out")]),
    (None, None, [("bad_site", "lane[1].sites",
                   "sites is missing; it must be a list of site names; the lane is left out")]),
    ('["marsh"]', ("marsh",), []),
], ids=["one-unknown", "integer", "array", "table", "repeated", "all-unknown", "empty", "string", "missing",
        "site-not-built"])
def test_sites(tmp_path, sites, kept, expected):
    result = read(tmp_path, plan(lane(sites=sites), lane(name='"last"')))
    assert problems(result) == expected
    assert [(one.name, one.sites) for one in result.lanes] == [("cranes", kept)] * (kept is not None) + [
        ("last", ("harbor",))]


@pytest.mark.parametrize("text", ["lane_plan_version = 1\n", "lane_plan_version = 1\nlane = []\n"])
def test_no_lanes_is_no_problem(tmp_path, text):
    assert read(tmp_path, text) == lp.LanePlan((), (), True)


def test_a_name_may_hold_a_tab(tmp_path):
    result = read(tmp_path, plan(lane(name='"a\\tb"')))
    assert (names(result), result.problems) == (["a\tb"], ())


# --- issues -----------------------------------------------------------------------------------


@pytest.mark.parametrize("issues, message", [
    (None, "issues is missing; it must be a list of issues; the lane has no issues"),
    ('"Issue-1"', "issues must be a list of issues, not 'Issue-1'; the lane has no issues"),
])
def test_a_lane_without_a_list_of_issues_is_kept(tmp_path, issues, message):
    result = read(tmp_path, plan(lane(issues=issues)))
    assert result.problems == (lp.LaneProblem("bad_issue", "lane[1].issues", message),)
    assert result.lanes == (lp.Lane("cranes", "gannet", ("harbor",), (), complete=False),)


def test_an_issue_carries_its_leaf(tmp_path):
    done, twice = leaf("Issue-1", "Pour the base", "done", 1), leaf("Issue-2", "Second", line=3)
    first = leaf("Issue-2", "First", line=2)
    result = read(tmp_path, plan(lane(issues='["Issue-1", "Issue-2"]')), {"harbor": (done, first, twice)})
    assert result.problems == ()
    got = result.lanes[0].issues
    assert got[0].leaf is done and (got[0].leaf.title, got[0].leaf.state) == ("Pour the base", "done")
    assert got[1].leaf is first
    assert [one.unmatched for one in got] == [None, None]


def test_order_is_the_files(tmp_path):
    result = read(tmp_path, plan(lane(name='"z"', issues='["Issue-9", "Issue-1", "Issue-5"]'),
                                 lane(name='"a"', sites='["quarry", "harbor"]',
                                      issues='["quarry:Issue-3", "harbor:Issue-2", "quarry:Issue-1"]')))
    assert (names(result), result.problems) == (["z", "a"], ())
    assert result.lanes[1].sites == ("quarry", "harbor")
    assert ids(result) == [[("harbor", "Issue-9"), ("harbor", "Issue-1"), ("harbor", "Issue-5")],
                           [("quarry", "Issue-3"), ("harbor", "Issue-2"), ("quarry", "Issue-1")]]


def test_held_back_and_note(tmp_path):
    entries = ('["Issue-1", {issue = "Issue-2"}, {issue = "Issue-3", held_back = true, note = "Wait."}, '
               '{issue = "Issue-4", held_back = false, note = ""}]')
    result = read(tmp_path, plan(lane(issues=entries)))
    assert result.problems == ()
    assert [(one.held_back, one.note) for one in result.lanes[0].issues] == [
        (False, None), (False, None), (True, "Wait."), (False, None)]


OUT = "the entry is left out"
NOT_AN_ID = "{} is not an issue id (it must match [A-Za-z0-9][A-Za-z0-9_.-]*); " + OUT
BAD_ENTRIES = {
    "integer": ("3", "", f"this entry must be an issue id or a table, not 3; {OUT}"),
    "array": ('["Issue-2"]', "", f"this entry must be an issue id or a table, not an array; {OUT}"),
    "empty": ('""', "", NOT_AN_ID.format("''")),
    "space": ('"a b"', "", NOT_AN_ID.format("'a b'")),
    "no-issue": ("{note = \"x\"}", ".issue", f"issue is missing; it must be an issue id; {OUT}"),
    "integer-issue": ("{issue = 3}", ".issue", f"issue must be an issue id, not 3; {OUT}"),
    "array-issue": ('{issue = ["Issue-2"]}', ".issue", f"issue must be an issue id, not an array; {OUT}"),
    "bad-issue": ('{issue = "a b"}', ".issue", NOT_AN_ID.format("'a b'")),
    "string-hold": ('{issue = "Issue-2", held_back = "yes"}', ".held_back",
                    f"held_back must be true or false, not 'yes'; {OUT}"),
    "integer-hold": ('{issue = "Issue-2", held_back = 1}', ".held_back",
                     f"held_back must be true or false, not 1; {OUT}"),
    "array-hold": ('{issue = "Issue-2", held_back = [true]}', ".held_back",
                   f"held_back must be true or false, not an array; {OUT}"),
    "integer-note": ('{issue = "Issue-2", note = 3}', ".note", f"note must be text on one line, not 3; {OUT}"),
    "array-note": ('{issue = "Issue-2", note = ["x"]}', ".note",
                   f"note must be text on one line, not an array; {OUT}"),
    "note-with-lf": ('{issue = "Issue-2", note = "a\\nb"}', ".note",
                     f"note must be text on one line, not 'a\\nb'; {OUT}"),
}


@pytest.mark.parametrize("case", BAD_ENTRIES)
def test_bad_issue_entries(tmp_path, case):
    bad, key, message = BAD_ENTRIES[case]
    result = read(tmp_path, plan(lane(issues=f'["Issue-1", {bad}, "Issue-3"]')))
    assert problems(result) == [("bad_issue", f"lane[1].issues[2]{key}", message)]
    assert ids(result) == [[("harbor", "Issue-1"), ("harbor", "Issue-3")]]


def test_every_fault_of_an_entry_is_named(tmp_path):
    result = read(tmp_path, plan(lane(issues='[{note = 3, held_back = 1, hold = true}]')))
    place = "lane[1].issues[1]"
    assert named(result) == [("unknown_key", place), ("bad_issue", f"{place}.issue"),
                             ("bad_issue", f"{place}.held_back"), ("bad_issue", f"{place}.note")]


HELD = "held_back belongs in an issue entry; every issue of this lane is held back"


@pytest.mark.parametrize("value, held, message", [
    ("true", True, HELD), ('"yes"', True, HELD), ("[]", True, HELD),
    ("false", False, "unknown key 'held_back'; it is ignored"),
])
def test_a_hold_written_on_the_lane_holds_all_of_it(tmp_path, value, held, message):
    result = read(tmp_path, plan(lane(issues='["Issue-1", {issue = "Issue-2", held_back = false}]',
                                      more=f"held_back = {value}\n"),
                                 lane(name='"next"', issues='["Issue-3"]')))
    assert problems(result) == [("unknown_key", "lane[1]", message)]
    assert [[one.held_back for one in entry.issues] for entry in result.lanes] == [[held, held], [False]]


NO_PREFIX = ("{} names no site, and the lane lists more than one: write <site>:Issue-1; " + OUT)


@pytest.mark.parametrize("sites, entry, kept, problem", [
    ('["harbor", "quarry"]', "quarry:Issue-1", ("quarry", "Issue-1"), None),
    ('["harbor", "quarry"]', "Issue-1", None, ("no_prefix", NO_PREFIX.format("'Issue-1'"))),
    ('["harbor", "nosuch"]', "Issue-1", None, ("no_prefix", NO_PREFIX.format("'Issue-1'"))),
    ('["harbor", 3]', "Issue-1", None, ("no_prefix", NO_PREFIX.format("'Issue-1'"))),
    ('["harbor", "nosuch"]', "harbor:Issue-1", ("harbor", "Issue-1"), None),
    ('["harbor", "nosuch"]', "nosuch:Issue-1", None,
     ("bad_issue", f"'nosuch' is not one of the lane's sites; {OUT}")),
    ('["harbor"]', "harbor:Issue-1", ("harbor", "Issue-1"), None),
    ('["harbor"]', "quarry:Issue-1", None, ("bad_issue", f"'quarry' is not one of the lane's sites; {OUT}")),
    ('["harbor", "harbor"]', "Issue-1", ("harbor", "Issue-1"), None),
    ('["harbor"]', "x:y:z", None, ("bad_issue", f"'x:y:z' is not <site>:<issue>; {OUT}")),
    ('["harbor"]', ":Issue-1", None, ("bad_issue", f"':Issue-1' is not <site>:<issue>; {OUT}")),
])
def test_prefixes(tmp_path, sites, entry, kept, problem):
    result = read(tmp_path, plan(lane(sites=sites, issues=f'["{entry}"]')))
    found = [(p.kind, p.message) for p in result.problems if p.where.startswith("lane[1].issues")]
    assert found == ([] if problem is None else [problem])
    assert ids(result) == [[] if kept is None else [kept]]


def repeated(site, first, lost=""):
    return f"'Issue-7' of '{site}' is already listed at {first}{lost}; {OUT}"


LOST = " and is not held back there"


def test_an_issue_listed_twice(tmp_path):
    result = read(tmp_path, plan(
        lane(issues='["Issue-7", "Issue-1", {issue = "harbor:Issue-7", held_back = true}]'),
        lane(name='"stone"', sites='["quarry", "harbor"]', issues='["quarry:Issue-7", "harbor:Issue-7"]')))
    assert problems(result) == [
        ("repeated_issue", "lane[1].issues[3]", repeated("harbor", "lane[1].issues[1]", LOST)),
        ("repeated_issue", "lane[2].issues[2]", repeated("harbor", "lane[1].issues[1]"))]
    assert ids(result) == [[("harbor", "Issue-7"), ("harbor", "Issue-1")], [("quarry", "Issue-7")]]
    assert result.lanes[0].issues[0].held_back is False
    assert [one.complete for one in result.lanes] == [True, True]


PLAIN, HELD, ON_LANE = '"Issue-7"', '{issue = "Issue-7", held_back = true}', "held_back = true\n"


@pytest.mark.parametrize("first, first_more, second, second_more, lost", [
    (PLAIN, "", HELD, "", LOST),
    (PLAIN, "", PLAIN, ON_LANE, LOST),
    (HELD, "", HELD, "", ""),
    (PLAIN, ON_LANE, HELD, "", ""),
    ('{issue = "Issue-7", hold = true}', "", HELD, "", ""),
], ids=["entry", "lane", "held-there-too", "held-by-the-lane-there", "in-no-lane"])
def test_a_hold_lost_to_an_earlier_entry_is_named(tmp_path, first, first_more, second, second_more, lost):
    result = read(tmp_path, plan(lane(issues=f"[{first}]", more=first_more),
                                 lane(name='"next"', issues=f"[{second}]", more=second_more)))
    assert problems(result)[-1] == (
        "repeated_issue", "lane[2].issues[1]", repeated("harbor", "lane[1].issues[1]", lost))


@pytest.mark.parametrize("first", [
    lane(machine='"heron"', issues='[{issue = "Issue-7", held_back = true}]'),
    lane(name='"stone"', sites='["harbor", "quarry"]', issues='[{issue = "Issue-7", held_back = true}]'),
], ids=["lane-left-out", "no-usable-id"])
def test_an_entry_that_names_no_issue_claims_none(tmp_path, first):
    result = read(tmp_path, plan(first, lane(issues='["Issue-7"]')))
    assert ids(result)[-1] == [("harbor", "Issue-7")]
    assert result.lanes[-1].issues[0].held_back is False  # so its hold holds nothing either


def test_a_misspelt_hold_is_not_dropped_by_a_second_entry(tmp_path):
    result = read(tmp_path, plan(lane(issues='[{issue = "Issue-7", hold = true}]'),
                                 lane(name='"next"', issues='["Issue-7"]')))
    assert problems(result) == [
        ("unknown_key", "lane[1].issues[1]", f"unknown key 'hold'; {OUT}"),
        ("repeated_issue", "lane[2].issues[1]", repeated("harbor", "lane[1].issues[1]"))]
    assert ids(result) == [[], []]
    # The second lane lists an issue that is in no lane, so it may not be called empty.
    assert [one.complete for one in result.lanes] == [False, False]


def test_an_issue_with_no_leaf_is_kept(tmp_path):
    # Only leaves are passed in, so an id that a heading row alone holds is a "no leaf" too.
    result = read(tmp_path, plan(lane(issues='["Issue-1", "Issue-99", "Issue-2"]'),
                                 lane(name='"mud"', sites='["marsh"]', issues='["Issue-1"]')))
    assert problems(result) == [
        ("no_leaf", "lane[1].issues[2]", "no leaf on 'harbor' has issue 'Issue-99'; the issue is kept"),
        ("leaves_unknown", "lane[2].issues[1]",
         "the leaves of site 'marsh' are not known, so 'Issue-1' cannot be looked up; the issue is kept")]
    assert ids(result)[0] == [("harbor", "Issue-1"), ("harbor", "Issue-99"), ("harbor", "Issue-2")]
    assert result.lanes[0].issues[1] == lp.LaneIssue("harbor", "Issue-99", False, None, None, "no_leaf")
    assert result.lanes[1].issues[0] == lp.LaneIssue("marsh", "Issue-1", False, None, None, "leaves_unknown")


@pytest.mark.parametrize("issues, complete", [
    ("[]", True),
    ('["Issue-1", "Issue-99"]', True),
    ('["Issue-1", "Issue-1"]', True),
    ('["Issue-1", 3]', False),
    ('["a b"]', False),
    ('[{issue = "Issue-1", hold = true}]', False),
    ('["Issue-1", {issue = "Issue-1", hold = true}]', False),
    ('["quarry:Issue-1"]', False),
])
def test_complete(tmp_path, issues, complete):
    assert read(tmp_path, plan(lane(issues=issues))).lanes[0].complete is complete


def test_the_reader_takes_a_leaf_iterator(tmp_path):
    text = plan(lane(issues='["Issue-1"]'), lane(name='"next"', issues='["Issue-2"]'))
    once = {site: None if leaves is None else iter(leaves) for site, leaves in LEAVES.items()}
    assert read(tmp_path / "a", text, once) == read(tmp_path / "b", text)


def test_an_edited_plan_is_read_again(tmp_path):
    config, roots = installation(tmp_path, plan(lane(issues='["Issue-1", "Issue-2"]')))
    assert ids(read_lane_plan(config, roots, LEAVES)) == [[("harbor", "Issue-1"), ("harbor", "Issue-2")]]
    (tmp_path / "lanes.toml").write_text(plan(lane(issues='["Issue-2", "Issue-1"]')), encoding="utf-8")
    assert ids(read_lane_plan(config, roots, LEAVES)) == [[("harbor", "Issue-2"), ("harbor", "Issue-1")]]


# --- text -------------------------------------------------------------------------------------

HOSTILE = "<b>&\"'{{P0}}" + chr(0x1B) + chr(0x202E)  # ESC and a bidi override
RAW = json.dumps(HOSTILE)  # its escapes are TOML's too


def test_hostile_text_comes_back_unchanged(tmp_path):
    entry = f'{{issue = "Issue-1", note = {RAW}}}'
    result = read(tmp_path, plan(lane(name=RAW, issues=f"[{entry}]")))
    assert result.problems == ()
    assert (result.lanes[0].name, result.lanes[0].issues[0].note) == (HOSTILE, HOSTILE)


def test_every_message_is_one_printable_line(tmp_path):
    site = "bad\x1b\nname"  # the devagent config accepts it, so the reader does too
    bad = json.dumps("x\x1b\n\u202e")
    text = plan(
        lane(name=RAW, sites=json.dumps([site]),
             issues=f'["Issue-1", "Issue-1", {bad}, {{issue = {bad}, {bad} = 1, note = {bad}}}]'),
        lane(name=RAW), lane(name=RAW), lane(name=bad, machine=bad, sites=f"[{bad}]", more=f"{bad} = 1\n"),
        top=f"{bad} = 1\n")
    result = read(tmp_path, text, {**LEAVES, site: None})
    kinds = {p.kind for p in result.problems}
    assert {"leaves_unknown", "repeated_issue", "repeated_lane", "bad_lane", "unknown_machine",
            "unknown_site", "bad_issue", "unknown_key"} <= kinds
    assert [p.message for p in result.problems if not p.message.isprintable()] == []


def test_every_kind_is_reached(tmp_path):
    text = plan(
        lane(sites='["harbor", "nosuch", 3]', issues='["Issue-1", "harbor:Issue-1", "harbor:Issue-1", '
             '"harbor:Issue-99", 3]', more="colour = 1\n"),
        lane(name="3"), lane(machine='"heron"'), lane(), lane(name='"none"', sites="[]"),
        lane(name='"mud"', sites='["marsh"]', issues='["Issue-1"]'))
    found = [read(tmp_path / "a", text), read(tmp_path / "b", None), read(tmp_path / "c", "x = 1\n")]
    assert {p.kind for result in found for p in result.problems} == set(lp.KINDS)
    assert len(lp.KINDS) == len(set(lp.KINDS)) == 14


# --- the sample plan --------------------------------------------------------------------------

SAMPLE_LANES = [
    ("cranes", "gannet", ("harbor",), [
        ("harbor", "Issue-6", False, None, "Erect crane one", "in_progress"),
        ("harbor", "Issue-7", False, None, "Erect crane two", "pending"),
        ("harbor", "Issue-8", True, "Wait for a calm week.", "Load-test both cranes", "pending")]),
    ("stone", "gannet", ("quarry", "orchard"), [
        ("quarry", "Issue-4", False, None, "Blast the first bench", "done"),
        ("quarry", "Issue-3", False, None, "Grade the road", "pending"),
        ("orchard", "Issue-4", False, None, "Plant the south rows", "in_progress"),
        ("quarry", "Issue-5", False, "Ask for the long truck.", "Haul the first loads", "in_progress")]),
    ("stone", "tern", ("quarry",), [
        ("quarry", "Issue-9", False, None, "Calibrate the weighbridge", "pending"),
        ("quarry", "Issue-8", False, None, "Reopen the weighbridge", "pending")]),
    ("lamp", "gannet", ("lighthouse",), [
        ("lighthouse", "Issue-7", False, None, "Record a nightly check", "pending"),
        ("lighthouse", "Issue-12", False, None, "Order the blank pages", "pending"),
        ("lighthouse", "Issue-10", False, None, "Print the log pages", "pending")]),
    ("keeper", "gannet", ("lighthouse",), [
        ("lighthouse", "Issue-9", False, None, "Train the relief keeper", "pending"),
        ("lighthouse", "Issue-8", False, None, "Bind the first logbook", "pending")]),
    ("water", "gannet", ("orchard",), [
        ("orchard", "Issue-5", True, "After the thaw.", "Dig the trench", "pending"),
        ("orchard", "Issue-6", True, None, "Lay the drip lines", "pending")]),
    ("quay", "gannet", ("harbor",), [
        ("harbor", "Issue-3", False, None, "Survey the quay wall", "done"),
        ("harbor", "Issue-4", False, None, "Order the crane rails", "done"),
        ("harbor", "Issue-5", False, None, "Pour the crane footings", "done")]),
]


def test_the_sample_plan_loads(tmp_path):
    leaves = site_leaves(sample_build(tmp_path))
    config = load_config(tmp_path / "samples" / "gantry.sample.toml")
    result = read_lane_plan(config, config_roots(config), leaves)
    assert (result.read, result.problems) == (True, ())
    assert [(one.name, one.machine, one.sites, [
        (i.site, i.issue, i.held_back, i.note, i.leaf.title, i.leaf.state) for i in one.issues])
        for one in result.lanes] == SAMPLE_LANES
    assert all(one.complete for one in result.lanes)


# --- docs/lane-plan.md ------------------------------------------------------------------------


def test_doc_example_reads(tmp_path):
    fences = re.findall(r"^```toml\n(.*?)^```$", markdown_text(DOC), re.M | re.S)
    assert len(fences) == 1
    result = read(tmp_path, fences[0], {**LEAVES, "orchard": (leaf("Issue-5"),)})
    assert (result.read, result.problems) == (True, ())
    assert [(one.name, len(one.issues)) for one in result.lanes] == [("cranes", 3), ("stone", 2)]
    raw = tomllib.loads(fences[0])
    assert set(raw) == set(lp.PLAN_KEYS)
    assert {key for one in raw["lane"] for key in one} == set(lp.LANE_KEYS)
    entries = [entry for one in raw["lane"] for entry in one["issues"] if isinstance(entry, dict)]
    assert {key for entry in entries for key in entry} == set(lp.ENTRY_KEYS)


def _first_cells(heading):
    tables = [table for table in md_tables(markdown_text(DOC)) if table.heading == heading]
    assert len(tables) == 1, heading
    return tuple(row[0].strip("`") for row in tables[0].rows)


def test_doc_lists_every_key_and_problem():
    assert _first_cells("The file") == lp.PLAN_KEYS
    assert _first_cells("A lane") == lp.LANE_KEYS
    assert _first_cells("An issue") == lp.ENTRY_KEYS
    assert _first_cells("The problems") == lp.KINDS


def test_doc_states_the_operators_part():
    text = " ".join(markdown_text(DOC).split())
    assert "`gantry build` draws the lanes on a page of their own" in text and "**A lane plan is private.**" in text
    assert "`tools/commit_check.py` refuses a lane plan outside `samples/`" in text
    assert "Only a complete lane may be called empty." in text
    assert "A plan with no lanes may be called empty only when it has no problems." in text
    assert "A hold protects an issue only when the reader can tell which issue it is." in text
    how = " ".join(section(markdown_text(DOC), "## How it is read").split())
    assert "A page that shows one escapes it ([page-safety.md](page-safety.md))." in how
    for duty in ("the order is a good one", "the machine can work on the lane's sites",
                 "a `held_back` is taken off", "stays out of public places"):
        assert duty in how, duty


def test_readme_lists_the_format():
    versioning = section(markdown_text(ROOT / "README.md"), "## Versioning & releases")
    assert "(docs/lane-plan.md)" in versioning
