"""The lane plan reader (#283): gantry/lane_plan.py, from constructed plans.

In order: the file, its version and keys, lanes, issues, text, the sample plan, and
docs/lane-plan.md against the code. docs/lane-plan.md states the rules.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from gantry import lane_plan as lp
from gantry import roots as roots_module
from gantry.config import load_config
from gantry.lane_plan import read_lane_plan
from gantry.model import Leaf
from gantry.sites import config_roots
from helpers_config import write_config
from helpers_links import symlink

ROOT = Path(__file__).resolve().parent.parent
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
    assert [(p.kind, p.where, p.message) for p in result.problems] == [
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
    assert [(p.kind, p.where, p.message) for p in result.problems] == [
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


@pytest.mark.parametrize("sites, kept, problems", [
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
def test_sites(tmp_path, sites, kept, problems):
    result = read(tmp_path, plan(lane(sites=sites), lane(name='"last"')))
    assert [(p.kind, p.where, p.message) for p in result.problems] == problems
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
