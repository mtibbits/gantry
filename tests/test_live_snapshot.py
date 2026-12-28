"""The live snapshot reader (#278): gantry/live_snapshot.py, from constructed documents.

In order: the format, what is refused, the status, sites this installation does not have, text,
every configured machine, and docs/live-snapshot.md against the code.
docs/live-snapshot.md states the rules.
"""

import dataclasses
import json
import re
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path

import pytest

from gantry import live_fetch
from gantry import live_snapshot as ls
from gantry.config import MachineSettings, load_config
from gantry.live_snapshot import read_snapshot
from gantry.sites import config_roots
from gantry.strict_json import JSON_DEPTH
from helpers_config import write_config
from helpers_docs import markdown_text, section
from helpers_links import symlink
from test_samples import md_tables

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "live-snapshot.md"
TAKEN = datetime(2026, 1, 19, 23, 59, 20, tzinfo=timezone.utc)
REFERENCE = TAKEN + timedelta(seconds=40)
SITES = ("harbor", "quarry")
MARKER = "PLANTED-7f3a"

pytestmark = pytest.mark.verifies("gantry:EI-12")


def document(**changes):
    """A full, valid document as a dict; `changes` replaces top-level keys."""
    doc = {
        "snapshot_version": 1,
        "machine": "gannet",
        "taken_at": "2026-01-19T23:59:20Z",
        "utc_offset_minutes": -300,
        "projects": ["harbor", "quarry"],
        "text_left_out": False,
        "sessions": [
            {"state": "needs_operator", "id": "s-1", "name": "harbor crane", "waiting_for": "permission prompt",
             "since": "2026-01-19T23:41:00Z", "job_started": "2026-01-19T23:30:00Z", "site": "harbor",
             "issue": "Issue-6", "last_activity": "2026-01-19T23:42:00Z", "last_said": "Shall I go on?",
             "stopped_before": {"step": 9, "name": "implement"}},
            {"state": "idle"},
        ],
        "issues": [{"site": "harbor", "issue": "Issue-6", "checklist": "- [x]  1. pull\r\n", "stuck": None}],
        "dependencies": [{"site": "harbor", "issue": "Issue-7", "depends_on": ["Issue-6", "quarry:Issue-3"]}],
        "not_read": [{"part": "checklist", "site": "quarry", "issue": "Issue-5",
                      "reason": "changed while it was read"}],
    }
    return {**doc, **changes}


def encoded(doc):
    return json.dumps(doc).encode("utf-8")


def read(doc, *, machine="gannet", reference=REFERENCE, sites=SITES, max_age_seconds=120):
    data = doc if isinstance(doc, bytes) else encoded(doc)
    return read_snapshot(data, machine, reference, sites=sites, max_age_seconds=max_age_seconds)


def snapshot_of(doc, **options):
    result = read(doc, **options)
    assert (result.status, result.reason) == (ls.READ, None), result.reason
    return result.snapshot


def refused(doc, **options):
    """The reason of a document that must be unreadable."""
    result = read(doc, **options)
    assert (result.status, result.snapshot) == (ls.UNREADABLE, None)
    return result.reason


# --- the format -------------------------------------------------------------------------------


def test_full_document_reads():
    result = read(document())
    assert result == ls.MachineSnapshot("gannet", ls.READ, ls.Snapshot(
        machine="gannet",
        taken_at=TAKEN,
        utc_offset_minutes=-300,
        projects=("harbor", "quarry"),
        text_left_out=False,
        sessions=(
            ls.Session("needs_operator", id="s-1", name="harbor crane", waiting_for="permission prompt",
                       since=datetime(2026, 1, 19, 23, 41, tzinfo=timezone.utc),
                       job_started=datetime(2026, 1, 19, 23, 30, tzinfo=timezone.utc), site="harbor",
                       issue="Issue-6", last_activity=datetime(2026, 1, 19, 23, 42, tzinfo=timezone.utc),
                       last_said="Shall I go on?", stopped_before=ls.StoppedBefore(9, "implement")),
            ls.Session("idle"),
        ),
        issues=(ls.IssueRecord("harbor", "Issue-6", "- [x]  1. pull\r\n", None),),
        dependencies=(ls.Dependency("harbor", "Issue-7", ("Issue-6", "quarry:Issue-3")),),
        not_read=(ls.NotRead("checklist", "changed while it was read", "quarry", "Issue-5"),),
        foreign_sessions=0,
        foreign_issues=0,
    ), None)
    assert result.snapshot.taken_at.utcoffset() == timedelta(0)


def test_minimal_session_and_empty_lists_read():
    empty = dict.fromkeys(("projects", "sessions", "issues", "dependencies", "not_read"), [])
    got = snapshot_of(document(**empty))
    assert (got.projects, got.sessions, got.issues, got.dependencies, got.not_read) == ((),) * 5
    keys = [f.name for f in dataclasses.fields(ls.Session) if f.name != "state"]
    absent, null = {"state": "idle"}, {"state": "idle", **dict.fromkeys(keys)}
    assert snapshot_of(document(sessions=[absent, null])).sessions == (ls.Session("idle"),) * 2


def test_dependency_of_an_unlisted_issue_is_kept():
    got = snapshot_of(document(issues=[]))
    assert got.issues == () and got.dependencies[0].issue == "Issue-7"


def test_covered_project_with_no_issue_is_kept():
    got = snapshot_of(document(not_read=[]))
    assert "quarry" in got.projects and "quarry" not in {i.site for i in got.issues}


def test_unknown_fields_are_ignored():
    doc = document()
    for record in (doc, doc["sessions"][0], doc["sessions"][0]["stopped_before"], doc["issues"][0],
                   doc["dependencies"][0], doc["not_read"][0]):
        record["later"] = [{"deep": None}]
    text = encoded(doc).replace(b'"later": [{"deep": null}]}', b'"later": 1e999}', 1)
    assert b"1e999" in text
    assert snapshot_of(text) == snapshot_of(document())


def test_unknown_part_is_kept():
    # And one that is no record of the issue it names may stand beside that record.
    entry = {"part": "stopped_before", "site": "harbor", "issue": "Issue-6", "reason": "does not fit"}
    got = snapshot_of(document(not_read=[entry, {"part": "later", "reason": "r"}]))
    assert got.not_read == (ls.NotRead("stopped_before", "does not fit", "harbor", "Issue-6"),
                            ls.NotRead("later", "r", None, None))


# --- refusals ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("data", "reason"), [
    (encoded(document()).replace(b'"machine"', b'"machine": "x", "machine"', 1),
     "the snapshot uses a key twice in one object"),
    (encoded(document()).replace(b'"id"', b'"id": "x", "id"', 1), "the snapshot uses a key twice in one object"),
    (encoded(document()).replace(b"-300", b"NaN"), "the snapshot is not valid JSON: NaN or Infinity is not JSON"),
    (b"[" * (JSON_DEPTH + 1), "the snapshot is not valid JSON: nesting is too deep"),
    (b"{", "the snapshot is not valid JSON: syntax error at line 1 column 2"),
    (b'{"\xff"}', "the snapshot is not valid UTF-8 at byte 2"),
    (b"[]", "the snapshot does not have the format's shape: $: must be an object"),
    (b"null", "the snapshot does not have the format's shape: $: must be an object"),
], ids=["repeat-top", "repeat-session", "nan", "deep", "cut-off", "not-utf8", "list", "null"])
def test_not_json_is_unreadable(data, reason):
    assert refused(data) == reason


def test_size_limit():
    data = encoded(document())
    assert read(data.ljust(ls.MAX_BYTES)).status == ls.READ
    # Refused before it is decoded: the bytes past the limit are not UTF-8.
    assert refused(b"\xff" * (ls.MAX_BYTES + 1)) == f"the snapshot is larger than {8 * 1024 * 1024} bytes"


STATE_LIST = "must be one of working, needs_operator, waiting_on_job, idle, unknown"
NAME, TEXT = "must be a non-empty string", "must be a string"
TIME = "must be a UTC time as YYYY-MM-DDTHH:MM:SSZ"
BAD_TIMES = ("2026-01-19T24:00:00Z", "2026-01-19T23:00:60Z", "2026-02-30T00:00:00Z", "2026-01-19T23:00:00+00:00",
             "2026-01-19T23:00:00.5Z", "2026-01-19T23:00:00Z\n", "2026-01-19 23:00:00Z", "0000-01-01T00:00:00Z",
             "\u0662\u0660\u0662\u0666-01-19T23:00:00Z", 1768867200)


def _parent(doc, path):
    for step in path[:-1]:
        doc = doc[step]
    return doc


def _at(path, value):
    """A change that sets the value at `path`, a tuple of keys and indexes."""
    return lambda doc: _parent(doc, path).__setitem__(path[-1], value)


def _without(path):
    return lambda doc: _parent(doc, path).__delitem__(path[-1])


def _where(path):
    return "$" + "".join(f"[{step}]" if isinstance(step, int) else f".{step}" for step in path)


def _shape_rows():
    """(change, where, problem): one break each."""
    for key in document():
        yield _without((key,)), f"$.{key}", "is missing"
    for path in (("sessions", 1, "state"), *(("issues", 0, k) for k in ("site", "issue", "checklist", "stuck")),
                 *(("dependencies", 0, k) for k in ("site", "issue", "depends_on")),
                 *(("not_read", 0, k) for k in ("part", "reason")),
                 *(("sessions", 0, "stopped_before", k) for k in ("step", "name"))):
        yield _without(path), _where(path), "is missing"
    wrong = {
        NAME: ([("machine",), ("projects", 0), ("sessions", 0, "site"), ("sessions", 0, "issue"),
                ("issues", 0, "site"), ("issues", 0, "issue"), ("dependencies", 0, "site"),
                ("dependencies", 0, "issue"), ("dependencies", 0, "depends_on", 1), ("not_read", 0, "part"),
                ("not_read", 0, "site"), ("not_read", 0, "issue")], ("", 3, ["x"])),
        TEXT: ([("sessions", 0, k) for k in ("id", "name", "waiting_for", "last_said")]
               + [("sessions", 0, "stopped_before", "name"), ("issues", 0, "checklist"), ("issues", 0, "stuck"),
                  ("not_read", 0, "reason")], (3, True, ["x"])),
        "must be an integer from -1439 to 1439": ([("utc_offset_minutes",)], (1440, -1440, True, 1.0, "60", None)),
        "must be an integer from 1 to 99": ([("sessions", 0, "stopped_before", "step")], (0, 100, True, 9.0, "9")),
        "must be true or false": ([("text_left_out",)], (0, "false", None)),
        STATE_LIST: ([("sessions", 0, "state")], ("Working", "", 1, None, ["idle"])),
        TIME: ([("taken_at",), *(("sessions", 0, k) for k in ("since", "job_started", "last_activity"))], BAD_TIMES),
        "must be a list": ([("projects",), ("sessions",), ("issues",), ("dependencies",), ("not_read",),
                            ("dependencies", 0, "depends_on")], ({}, "x", None)),
        "must be an object": ([("sessions", 0), ("sessions", 0, "stopped_before"), ("issues", 0),
                               ("dependencies", 0), ("not_read", 0)], ([], "x", 3)),
    }
    for problem, (paths, values) in wrong.items():
        for path in paths:
            for value in values:
                yield _at(path, value), _where(path), problem
    for path in (("machine",), ("taken_at",), ("projects", 0), ("dependencies", 0, "site"), ("not_read", 0, "part"),
                 ("not_read", 0, "reason"), ("sessions", 0, "stopped_before", "name")):
        yield _at(path, None), _where(path), {("taken_at",): TIME, ("not_read", 0, "reason"): TEXT,
                                              ("sessions", 0, "stopped_before", "name"): TEXT}.get(path, NAME)
    yield _without(("sessions", 0, "site")), "$.sessions[0].site", "is missing, and an issue needs it"
    yield _at(("not_read",), [{"part": "later", "issue": "Issue-1", "reason": ""}]), "$.not_read[0].site", (
        "is missing, and an issue needs it")
    for part in ("state", "dependencies", "checklist", "stuck"):
        yield _at(("not_read",), [{"part": part, "reason": ""}]), "$.not_read[0].site", "is missing for this part"
    for part in ("checklist", "stuck"):
        yield _at(("not_read",), [{"part": part, "site": "harbor", "reason": ""}]), "$.not_read[0].issue", (
            "is missing for this part")


SHAPE_ROWS = list(_shape_rows())


def test_wrong_shape_is_unreadable():
    assert len(SHAPE_ROWS) > 150
    for change, where, problem in SHAPE_ROWS:
        doc = document()
        change(doc)
        assert refused(doc) == f"the snapshot does not have the format's shape: {where}: {problem}", doc


def test_known_parts_need_only_their_keys():
    entries = [{"part": "sessions", "reason": ""}, {"part": "state", "site": "harbor", "reason": ""},
               {"part": "dependencies", "site": "harbor", "reason": ""}]
    assert [e.part for e in snapshot_of(document(not_read=entries)).not_read] == ["sessions", "state", "dependencies"]


ISSUE = {"site": "harbor", "issue": "Issue-6", "checklist": None, "stuck": None}
DEPENDS = {"site": "harbor", "issue": "Issue-6", "depends_on": []}
TWICE = [
    ({"projects": ["harbor", "quarry", "harbor"]}, "$.projects[2]: repeats an earlier project"),
    ({"issues": [ISSUE, {**ISSUE, "issue": "Issue-7"}, ISSUE]}, "$.issues[2]: repeats an earlier issue"),
    ({"dependencies": [DEPENDS, DEPENDS]}, "$.dependencies[1]: repeats an earlier issue"),
    *(({"not_read": [{"part": part, "site": "harbor", "issue": "Issue-6", "reason": ""}]},
       "$.not_read[0]: names an issue that $.issues lists") for part in ("checklist", "stuck")),
]


def test_two_things_about_one_issue():
    for changes, problem in TWICE:
        assert refused(document(**changes)) == f"the snapshot does not have the format's shape: {problem}"
    # The same id in two sites is two issues.
    snapshot_of(document(issues=[ISSUE, {**ISSUE, "site": "quarry"}], not_read=[]))


SAID = {"state": "idle", "site": "harbor", "last_said": "x"}
CONTRADICTIONS = [
    ({"text_left_out": True, "sessions": [{"state": "idle"}, SAID]},
     "$.sessions[1].last_said: is given, and $.text_left_out is true"),
    ({"text_left_out": True, "sessions": [{**SAID, "last_said": ""}]},
     "$.sessions[0].last_said: is given, and $.text_left_out is true"),
    ({"sessions": [{"state": "idle"}, {"state": "idle", "site": "ferry"}]},
     "$.sessions[1].site: is not in $.projects"),
    ({"issues": [ISSUE, {**ISSUE, "site": "ferry"}]}, "$.issues[1].site: is not in $.projects"),
    ({"dependencies": [{**DEPENDS, "site": "ferry"}]}, "$.dependencies[0].site: is not in $.projects"),
]


def test_a_snapshot_that_contradicts_itself_is_unreadable():
    for changes, problem in CONTRADICTIONS:
        assert refused(document(**changes)) == f"the snapshot does not have the format's shape: {problem}"
    unsaid = {**SAID, "last_said": None}
    assert snapshot_of(document(text_left_out=True, sessions=[unsaid])).sessions[0].last_said is None
    # A dependency may name an issue of a project that is not covered, and a part not read may too.
    snapshot_of(document(dependencies=[{**DEPENDS, "depends_on": ["ferry:Issue-1"]}],
                         not_read=[{"part": "state", "site": "ferry", "reason": ""}]))


def test_unknown_version():
    for version, named in ((0, "0"), (2, "2"), (-1, "-1"), (10**24, "a very large integer")):
        result = read({"snapshot_version": version, "machine": 7})
        assert (result.status, result.snapshot) == (ls.UNKNOWN_VERSION, None)
        assert result.reason == f"the snapshot has snapshot_version {named}; this Gantry reads 1"
    for version in ("1", 1.0, True, None):
        assert refused(document(snapshot_version=version)) == (
            "the snapshot does not have the format's shape: $.snapshot_version: must be an integer")


def _planted(value):
    """The document with MARKER in every string, and an unknown key that holds it."""
    if isinstance(value, dict):
        return {**{key: _planted(item) for key, item in value.items()}, MARKER: MARKER}
    if isinstance(value, list):
        return [_planted(item) for item in value]
    return value + MARKER if isinstance(value, str) else value


def test_reasons_quote_no_snapshot_text():
    reasons = set()
    for change, *_ in SHAPE_ROWS:
        doc = document()
        change(doc)
        reasons.add(refused(_planted(doc)))
        # And with every string but the broken one in order, so later checks are reached.
        reasons.add(refused({**doc, MARKER: MARKER}))
    repeated = encoded(document()).replace(b'"id"', f'"{MARKER}": 1, "{MARKER}": 2, "id"'.encode(), 1)
    reasons.add(refused(repeated))
    assert len(reasons) > 60
    assert [r for r in reasons if MARKER in r] == []


# --- the status -------------------------------------------------------------------------------

CLOCK = ("the snapshot was taken {n} seconds after the reference time: check the clock of the machine and of the "
         "computer Gantry runs on")


@pytest.mark.parametrize("limit", [120, 1, 86400])
def test_age_boundaries(limit):
    def at(seconds):
        result = read(document(), reference=TAKEN + timedelta(seconds=seconds), max_age_seconds=limit)
        return result.status, result.reason

    for seconds in (0, limit - 1, limit, 1 - limit, -limit):
        assert at(seconds) == (ls.READ, None), seconds
    # Rounded up to a whole second, so the number always exceeds the limit it is compared with.
    for seconds in (limit + 0.5, limit + 0.000001, limit + 1):
        assert at(seconds) == (ls.OLD, f"the snapshot was taken {limit + 1} seconds before the reference time; "
                                       f"the limit is {limit}")
        assert at(-seconds) == (ls.UNREADABLE, CLOCK.format(n=limit + 1))


def test_old_keeps_its_snapshot_and_unreadable_has_none():
    old = read(document(), reference=TAKEN + timedelta(days=400))
    assert (old.status, old.snapshot) == (ls.OLD, snapshot_of(document()))
    assert read(document(), reference=TAKEN - timedelta(days=400)).snapshot is None


def test_age_at_the_ends_of_the_calendar():
    for taken, reference in (("0001-01-01T00:00:00Z", datetime.max.replace(tzinfo=timezone(timedelta(hours=-23)))),
                             ("9999-12-31T23:59:59Z", datetime.min.replace(tzinfo=timezone(timedelta(hours=23))))):
        assert read(document(taken_at=taken), reference=reference).status in (ls.OLD, ls.UNREADABLE)


class Spring(tzinfo):
    """UTC-5 until 2026-01-20 00:00 UTC, then UTC-4: a clock change between the two times."""

    def utcoffset(self, when):
        return timedelta(hours=-5 if when.replace(tzinfo=None) < datetime(2026, 1, 19, 19) else -4)

    def dst(self, when):
        return timedelta(0)


def test_age_across_a_clock_change():
    # 00:00:30 UTC is 20:00:30 in the new offset, 70 seconds after TAKEN.
    reference = datetime(2026, 1, 19, 20, 0, 30, tzinfo=Spring())
    assert reference.astimezone(timezone.utc) == TAKEN + timedelta(seconds=70)
    assert read(document(), reference=reference, max_age_seconds=70).status == ls.READ
    assert "taken 70 seconds before" in read(document(), reference=reference, max_age_seconds=69).reason


def test_naive_reference_is_refused():
    with pytest.raises(ValueError, match="reference must be an aware time"):
        read(document(), reference=REFERENCE.replace(tzinfo=None))


def test_other_machine_name_is_unreadable():
    for name in ("tern", "Gannet"):
        assert refused(document(), machine=name) == f"the snapshot names another machine than '{name}'"


def test_reader_reads_no_clock(monkeypatch):
    class NoClock(datetime):
        @classmethod
        def now(cls, tz=None):
            raise AssertionError("the reader read the clock")

        utcnow = today = now

    monkeypatch.setattr(ls, "datetime", NoClock)
    statuses = [read(document(), reference=TAKEN + timedelta(seconds=n)).status for n in (0, 121, -121)]
    assert statuses == [ls.READ, ls.OLD, ls.UNREADABLE]


# --- sites this installation does not have ----------------------------------------------------


def test_foreign_session_keeps_only_its_state():
    doc = document()
    foreign = {**doc["sessions"][0], "site": "ferry"}
    projects = [*doc["projects"], "ferry", "Harbor"]
    got = snapshot_of(document(projects=projects, sessions=[doc["sessions"][1], foreign, doc["sessions"][0]]))
    assert got.sessions[:2] == (ls.Session("idle"), ls.Session("needs_operator"))
    assert got.sessions[2].issue == "Issue-6"
    assert (got.foreign_sessions, got.foreign_issues) == (1, 0)
    # A site is matched exactly, and a session with no site is nobody's: it stays whole.
    got = snapshot_of(document(projects=projects, sessions=[{"state": "idle", "site": "Harbor"},
                                                            {"state": "idle", "name": "x"}]))
    assert got.sessions == (ls.Session("idle"), ls.Session("idle", name="x")) and got.foreign_sessions == 1


def test_foreign_issue_is_dropped_and_counted():
    foreign = {"site": "ferry", "issue": "Issue-6", "checklist": "x", "stuck": "y"}
    got = snapshot_of(document(projects=["harbor", "ferry"], issues=[foreign, *document()["issues"]]))
    assert [(i.site, i.issue) for i in got.issues] == [("harbor", "Issue-6")]
    assert (got.foreign_sessions, got.foreign_issues) == (0, 1)


def test_foreign_projects_dependencies_and_not_read_stay():
    changes = {"projects": ["ferry"], "sessions": [], "issues": [],
               "dependencies": [{"site": "ferry", "issue": "Issue-1", "depends_on": ["x"]}],
               "not_read": [{"part": "state", "site": "ferry", "reason": "r"}]}
    got = snapshot_of(document(**changes))
    assert (got.projects, got.dependencies, got.not_read) == (
        ("ferry",), (ls.Dependency("ferry", "Issue-1", ("x",)),), (ls.NotRead("state", "r", "ferry"),))


# --- text ---------------------------------------------------------------------------------------

HOSTILE_TEXT = ("</script><img src=x onerror=alert(1)> \"'`&amp; {{P0}} \x00 \x1b[31m \r\n \ufeff \u2028 "
                "\u202e \ud800")
LISTS = {ls.Session: "sessions", ls.IssueRecord: "issues", ls.Dependency: "dependencies", ls.NotRead: "not_read"}
CLOSED = {(ls.Session, "state")}  # one of STATES; the times are not strings in a record


def _text_paths():
    """The path in the document of every string field, from the dataclasses: a new one joins by itself."""
    paths = []

    def add(record, prefix):
        for f in dataclasses.fields(record):
            if (record, f.name) in CLOSED:
                continue
            if f.type in (str, str | None):
                paths.append((*prefix, f.name))
            elif f.type == tuple[str, ...]:
                paths.append((*prefix, f.name, 0))
            elif f.type == ls.StoppedBefore | None:
                add(ls.StoppedBefore, (*prefix, f.name))

    add(ls.Snapshot, ())
    for record, name in LISTS.items():
        add(record, (name, 0))
    return paths


def _found(snapshot, path):
    for step in path:
        snapshot = snapshot[step] if isinstance(step, int) else getattr(snapshot, step)
    return snapshot


def test_hostile_text_comes_back_unchanged():
    paths = _text_paths()
    assert {("machine",), ("projects", 0), ("sessions", 0, "last_said"), ("sessions", 0, "stopped_before", "name"),
            ("issues", 0, "stuck"), ("dependencies", 0, "depends_on", 0), ("not_read", 0, "reason")} <= set(paths)
    for chosen in (*([path] for path in paths), paths):
        doc, texts = document(), {path: f"{path} {HOSTILE_TEXT}" for path in chosen}
        for path, text in texts.items():
            _at(path, text)(doc)
        doc["projects"] += [site for site in ("harbor", *texts.values()) if site not in doc["projects"]]
        got = snapshot_of(doc, machine=doc["machine"], sites=(*SITES, *texts.values()))
        assert {path: _found(got, path) for path in chosen} == texts


# --- every configured machine ------------------------------------------------------------------


def machines(tmp_path, contents, *, live=""):
    """A loaded config with one machine per name in `contents`: its file's bytes, or None for no file."""
    folder = tmp_path / "live"
    folder.mkdir(parents=True)
    for name, data in contents.items():
        if data is not None:
            (folder / f"{name}.json").write_bytes(data)
    tail = "".join(f'\n[machine.{name}]\nfile = "live/{name}.json"\n' for name in contents)
    return load_config(write_config(tmp_path, tail=tail + live))


def named(machine, **changes):
    return encoded(document(machine=machine, **changes))


def test_good_old_and_missing_give_three_results(tmp_path):
    config = machines(tmp_path, {"tern": named("tern", taken_at="2026-01-19T23:00:00Z"), "gannet": named("gannet"),
                                 "plover": None})
    got = ls.read_machines(config, config_roots(config), iter(SITES), REFERENCE, answers=None)  # every machine sees every site
    assert [(name, m.machine, m.status) for name, m in got.items()] == [
        ("tern", "tern", ls.OLD), ("gannet", "gannet", ls.READ), ("plover", "plover", ls.MISSING)]
    assert got["gannet"] == read(document())
    assert (got["plover"].snapshot, got["plover"].reason) == (None, "the snapshot does not exist")


def test_every_configured_machine_is_in_the_result(tmp_path):
    contents = {ls.UNREADABLE: b"{", ls.OLD: named("old", taken_at="2026-01-01T00:00:00Z"),
                ls.UNKNOWN_VERSION: b'{"snapshot_version": 2}', ls.MISSING: None, ls.READ: named("read")}
    config = machines(tmp_path, contents)
    got = ls.read_machines(config, config_roots(config), SITES, REFERENCE, answers=None)
    assert list(got) == list(contents) and all(m.status == name for name, m in got.items())
    assert set(got) == set(ls.STATUSES)
    none = load_config(write_config(tmp_path / "none"))
    assert ls.read_machines(none, config_roots(none), SITES, REFERENCE, answers=None) == {}


def test_the_configured_limit_is_used(tmp_path):
    config = machines(tmp_path, {"gannet": named("gannet")}, live="\n[live]\nmax_age_seconds = 39\n")
    got = ls.read_machines(config, config_roots(config), SITES, REFERENCE, answers=None)
    assert got["gannet"].reason.endswith("taken 40 seconds before the reference time; the limit is 39")


def test_file_is_read_only_through_the_roots(tmp_path, monkeypatch):
    config = machines(tmp_path, {"gannet": named("gannet"), "tern": named("tern")})
    roots = config_roots(config)
    without = config_roots(dataclasses.replace(config, machines={}))
    opened, real_open = [], open
    monkeypatch.setattr("gantry.roots.open", lambda path, *a, **k: opened.append(Path(path).name)
                        or real_open(path, *a, **k), raising=False)
    refusals = ls.read_machines(config, without, SITES, REFERENCE, answers=None)
    assert opened == []
    for name, m in refusals.items():
        assert m.status == ls.UNREADABLE and f"machine.{name}.file" in m.reason, m.reason
        assert str(tmp_path) not in m.reason and ".json" not in m.reason
    assert [m.status for m in ls.read_machines(config, roots, SITES, REFERENCE, answers=None).values()] == [ls.READ] * 2
    assert opened == ["gannet.json", "tern.json"]


def test_a_link_out_of_the_roots_is_unreadable(tmp_path):
    config = machines(tmp_path, {"gannet": named("gannet")})
    roots = config_roots(config)
    outside = tmp_path / "outside.json"
    outside.write_bytes(named("gannet"))
    file = Path(config.machines["gannet"].file)
    file.unlink()
    symlink(outside, file)
    got = ls.read_machines(config, roots, SITES, REFERENCE, answers=None)["gannet"]
    assert got.status == ls.UNREADABLE and "machine.gannet.file" in got.reason


def test_a_folder_and_an_oversized_file_are_unreadable(tmp_path, monkeypatch):
    config = machines(tmp_path, {"gannet": None, "tern": b" " * (ls.MAX_BYTES + 1)})
    Path(config.machines["gannet"].file).mkdir()
    roots = config_roots(config)
    monkeypatch.setattr("gantry.roots.open", lambda *a, **k: pytest.fail("a refused file was opened"), raising=False)
    got = ls.read_machines(config, roots, SITES, REFERENCE, answers=None)
    assert [(m.status, m.reason) for m in got.values()] == [
        (ls.UNREADABLE, "the snapshot is not a file"),
        (ls.UNREADABLE, f"the snapshot is larger than {ls.MAX_BYTES} bytes")]


# --- a machine with an address (#282) ----------------------------------------------------------


def with_addresses(tmp_path, files, *addressed):
    """`machines`, with one more machine per name in `addressed`, each at an address, in the order given."""
    config = machines(tmp_path, files)
    found = {name: MachineSettings(file=None, url=f"http://{name}.example/snapshot.json") for name in addressed}
    return dataclasses.replace(config, machines={**config.machines, **found})


def test_a_build_reads_no_address(tmp_path):
    config = with_addresses(tmp_path, {"gannet": named("gannet"), "tern": named("tern")}, "plover")
    order = ("gannet", "plover", "tern")
    config = dataclasses.replace(config, machines={name: config.machines[name] for name in order})
    got = ls.read_machines(config, config_roots(config), SITES, REFERENCE, answers=None)
    assert [(name, m.machine, m.status) for name, m in got.items()] == [
        ("gannet", "gannet", ls.READ), ("plover", "plover", ls.MISSING), ("tern", "tern", ls.READ)]
    assert got["plover"] == ls.MachineSnapshot("plover", ls.MISSING, None, ls.BY_SERVER)


def test_answers_are_read_like_files(tmp_path):
    contents = {
        "good": named("good"), "past": named("past", taken_at="2026-01-19T23:00:00Z"), "broken": b"{",
        "large": b" " * (ls.MAX_BYTES + 1), "other": named("gannet"), "later": b'{"snapshot_version": 2}'}
    files = machines(tmp_path, contents)
    from_files = ls.read_machines(files, config_roots(files), SITES, REFERENCE, answers=None)
    assert {m.status for m in from_files.values()} == set(ls.STATUSES) - {ls.MISSING}
    asked = with_addresses(tmp_path / "asked", {"heron": named("heron")}, *contents, "silent")
    answers = {**{name: (data, None) for name, data in contents.items()}, "silent": (None, "no answer"),
               "heron": (None, "refused")}
    got = ls.read_machines(asked, config_roots(asked), SITES, REFERENCE, answers=answers)
    assert got.pop("heron").status == ls.READ  # a machine with a file never takes an answer
    assert got.pop("silent") == ls.MachineSnapshot("silent", ls.MISSING, None, "no answer")
    assert got == from_files
    del answers["good"]
    with pytest.raises(KeyError, match="good"):
        ls.read_machines(asked, config_roots(asked), SITES, REFERENCE, answers=answers)


def test_whether_it_fetches_must_be_said(tmp_path):
    config = machines(tmp_path, {})
    with pytest.raises(TypeError, match="answers"):
        ls.read_machines(config, config_roots(config), SITES, REFERENCE)


# --- docs/live-snapshot.md --------------------------------------------------------------------

RECORDS = {"The document": ls.Snapshot, "`sessions`": ls.Session, "`stopped_before`": ls.StoppedBefore,
           "`issues`": ls.IssueRecord, "`dependencies`": ls.Dependency, "`not_read`": ls.NotRead}
# Results the reader adds, which are not in the JSON; and the one JSON key that is no field.
RESULTS, NOT_A_FIELD = {"foreign_sessions", "foreign_issues"}, {"snapshot_version"}


def _keys(record):
    names = {f.name for f in dataclasses.fields(record)}
    return (names - RESULTS) | NOT_A_FIELD if record is ls.Snapshot else names


def _doc_example():
    (example,) = re.findall(r"^```json\n(.*?)^```$", markdown_text(DOC), re.MULTILINE | re.DOTALL)
    return example.encode("utf-8")


def test_doc_example_reads():
    doc = json.loads(_doc_example())
    result = read(_doc_example(), machine=doc["machine"])
    assert result.status == ls.READ, result.reason
    assert set(doc) == _keys(ls.Snapshot)
    session = {key for item in doc["sessions"] for key in item}
    assert session == _keys(ls.Session)
    assert set(doc["sessions"][0]["stopped_before"]) == _keys(ls.StoppedBefore)
    for name, record in (("issues", ls.IssueRecord), ("dependencies", ls.Dependency), ("not_read", ls.NotRead)):
        assert set(doc[name][0]) == _keys(record)


def test_doc_lists_every_field_state_part_and_status():
    tables = {table.heading: [row[0].strip("`") for row in table.rows] for table in md_tables(markdown_text(DOC))}
    for heading, record in RECORDS.items():
        assert sorted(tables[heading]) == sorted(_keys(record)), heading
    assert tables["States"] == list(ls.STATES)
    assert tables["Parts"] == list(ls.PARTS)
    assert tables["The status"] == list(ls.STATUSES)


def test_doc_lists_the_fetch_reasons():
    tables = {table.heading: [row[0].strip("`") for row in table.rows] for table in md_tables(markdown_text(DOC))}
    assert tables["Fetching one"] == list(live_fetch.REASONS)


def test_doc_says_a_page_escapes_it():
    text = " ".join(section(markdown_text(DOC), "## Text in a snapshot").split())
    assert "Every page that shows one must escape it" in text and "(page-safety.md)" in text
    assert "lone surrogate" in text


def test_doc_states_the_warnings():
    text = " ".join(markdown_text(DOC).split())
    for phrase in ("`gantry build` reads one for each configured machine", "never commit one", "not free of STUCK", "pins `as_of`",
                   f"{ls.MAX_BYTES:,} bytes", f"deeper than {JSON_DEPTH}", "more than the two seconds",
                   "a redirect is not followed", "a build does not read"):
        assert phrase in text, phrase


def test_readme_lists_the_format():
    versioning = section(markdown_text(ROOT / "README.md"), "## Versioning & releases")
    assert "[live snapshot](docs/live-snapshot.md)" in versioning
