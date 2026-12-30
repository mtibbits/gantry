"""The live data file (#290): what the lane board needs of a build, as bytes and back. docs/refresh-and-serve.md
says where the file is and who reads it; its format is the business of gantry/live_data.py alone."""

import copy as copies
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import helpers_lanes as h
import pytest
from helpers_config import copy_samples
from test_lane_board import build

from gantry import lane_board as lb
from gantry import live_data as ld
from gantry.lane_plan import LaneProblem
from gantry.live_records import PlanningRecords
from gantry.live_snapshot import IssueRecord, NotRead

OFFSET = datetime(2026, 1, 20, 7, 30, 1, 250, tzinfo=timezone(-timedelta(hours=4, minutes=30)))


def data_of(planning, **parts):
    given = dict(stamp="a stamp", sample=True, updated=None, pages=("harbor", "quarry"),
                 views=("index.html", "lanes.html"), look_back=None, links=(), machines=("gannet", "tern"))
    return ld.LiveData(planning=planning, **{**given, **parts})


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    result, config = build(copy_samples(tmp_path_factory.mktemp("live-data")))
    planning = lb.read_planning(result, config, result.sites, h.NOW, None)
    return data_of(planning, stamp=result.stamp, pages=tuple(result.pages), machines=tuple(config.machines),
                   links=tuple(ld.BarLink(link.label, link.address) for link in config.links))


def hard():
    """The values that a text format loses most easily."""
    odd = "\ufeffa\u2028b\r\nc\rd\x00\x85\udc80\u00e9</script>\U0001f6a2"
    site = lb.plain_data(
        [lb.plain_leaf("Issue-1", issue="Issue-1", outline="1.1", state="open", is_open=True, depends_on=[odd, "x"]),
         lb.plain_leaf("a key", outline="1.2", state="done", depends_on="Issue-1")],
        [lb.plain_row("Issue-9", issue=None, outline="1", glyph="~", depends_on=[])])
    lane = h.lane(1, h.held(2), title=odd, sites=("harbor", "quarry"), complete=False)
    issues = (replace(lane.issues[0], leaf=lb.plain_leaf("Issue-1", title=odd), note=odd),
              replace(lane.issues[1], unmatched="no_leaf"))
    plan = lb.LanePlan((replace(lane, issues=issues),), (LaneProblem("bad_lane", None, odd),), False)
    records = PlanningRecords(
        OFFSET, (IssueRecord("harbor", "Issue-1", "", None), IssueRecord("harbor", odd, None, odd)),
        (NotRead("stuck", odd, "harbor", "Issue-2"),))
    planning = lb.LanePlanning(plan, {"harbor": site, "quarry": None}, records, {"quarry": odd},
                               frozenset({("harbor", odd), ("harbor", "Issue-1")}))
    return data_of(planning, stamp=odd, sample=False, updated=OFFSET, look_back="look-back-2026-W03.html",
                   links=(ld.BarLink(odd, "https://history.example/"),), machines=())


def test_the_sample_comes_back_equal(sample):
    assert sample.planning.records.issues and sample.links and any(sample.planning.sites.values())
    assert ld.from_bytes(ld.to_bytes(sample)) == sample


def test_hard_values_come_back_equal():
    given = hard()
    back = ld.from_bytes(ld.to_bytes(given))
    assert back == given
    assert back.updated.utcoffset() == back.planning.records.taken_at.utcoffset() == OFFSET.utcoffset()
    assert [one.checklist for one in back.planning.records.issues] == ["", None]


def test_it_is_ascii_and_ends_with_a_newline(sample):
    for given in (sample, hard()):
        raw = ld.to_bytes(given)
        assert raw.isascii() and raw.endswith(b"}\n") and raw.count(b"\n") == 1
        assert next(iter(json.loads(raw))) == "live_data_version" and json.loads(raw)["live_data_version"] == 1


def test_a_naive_time_is_refused():
    given = hard()
    with pytest.raises(ValueError, match="aware"):
        ld.to_bytes(replace(given, updated=datetime(2026, 1, 20)))


@pytest.mark.parametrize("version", ["0", "2", '"1"', "true", "1.0", "null", None])
def test_an_unknown_version_is_named(version):
    doc = json.loads(ld.to_bytes(hard()))
    del doc["live_data_version"]
    for rest in (json.dumps(doc)[1:-1], '"something": "else"'):
        first = "" if version is None else f'"live_data_version": {version}, '
        with pytest.raises(ld.UnknownVersion):
            ld.from_bytes(f"{{{first}{rest}}}".encode())


def refused(raw):
    with pytest.raises(ValueError) as caught:
        ld.from_bytes(raw)
    assert not isinstance(caught.value, ld.UnknownVersion)


def places(value, path=()):
    """The path of everything in a parsed document."""
    yield path
    children = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for key, child in children:
        yield from places(child, (*path, key))


def changed(doc, path, change):
    made = copies.deepcopy(doc)
    at = made
    for key in path[:-1]:
        at = at[key]
    change(at, path[-1])
    return json.dumps(made).encode()


def test_a_damaged_file_is_a_value_error():
    raw = ld.to_bytes(hard())
    doc = json.loads(raw)
    for text in (b"", b"\xff", raw[:-3], raw[: len(raw) // 2], b"[]", b"1", b"null", raw + raw,
                 raw.replace(b"{", b'{"live_data_version":1,', 1)):
        refused(text)
    paths = [path for path in places(doc) if path and path != ("live_data_version",)]
    assert len(paths) > 100
    for path in paths:
        # A number is right nowhere but in the version.
        refused(changed(doc, path, lambda at, key: at.__setitem__(key, 7)))
        if isinstance(path[-1], str) and path[-1] not in ("harbor", "quarry"):  # a site's name is data
            refused(changed(doc, path, lambda at, key: at.pop(key)))
            refused(changed(doc, path, lambda at, key: at.__setitem__(f"{key}s", at.pop(key))))


@pytest.mark.parametrize("path, value", [
    (("read_at",), "2026-01-20T07:30:01"), (("read_at",), "yesterday"), (("read_at",), None),
    (("updated",), "2026-01-20"), (("sample",), 0), (("sites", "harbor"), []),
    (("records", "issues", 0), ["harbor", "Issue-1", ""]),
    (("records", "issues", 0), ["harbor", "Issue-1", "", None, None]),
])
def test_a_wrong_value_is_a_value_error(path, value):
    doc = json.loads(ld.to_bytes(hard()))
    refused(changed(doc, path, lambda at, key: at.__setitem__(key, value)))
