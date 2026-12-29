"""gantry/snapshot_writer.py (#279): one machine's live snapshot, assembled and written.

Every test but the few that say otherwise takes a snapshot of a made-up home folder
(helpers_snapshot.made_up_home) with a stand-in for claude, and reads the bytes back
with the format's own reader.
"""

import json
import os
import re
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from gantry import claude_sessions, claude_transcripts, devagent_records, devagent_state
from gantry import snapshot_writer as sw
from gantry.live_snapshot import READ, Dependency, IssueRecord, MachineSnapshot, NotRead, Session, StoppedBefore
from helpers_config import literal
from helpers_links import link_dir, symlink
import helpers_lanes as h
from helpers_snapshot import CHECKLIST, WINDOWS, claude_stand_in, made_up_home, read_back
from helpers_transcripts import (
    ANSWER,
    ASKS,
    NOW,
    ORDER,
    OTHER_SESSION,
    SENTENCES,
    SESSION,
    STATES,
    agent_job,
    api_error,
    at,
    bash,
    dispatch,
    encoded,
    in_repl,
    interrupted,
    line,
    news,
    operator,
    phase_break,
    says,
    shell_job,
    when,
)

PLANTED = "PLANTED-7f3a"
QUESTION = b"Kind: question\r\nReason: Two berths fit.\r\n\r\n## Question\r\n\r\nWhich berth?\r\n"
CHANGED = "changed while it was read"

pytestmark = pytest.mark.verifies("gantry:EI-12", "gantry:FR-33")


@pytest.fixture
def made(tmp_path, monkeypatch):
    return made_up_home(tmp_path, monkeypatch)


def entry(cwd, **keys):
    return {"kind": "interactive", "pid": 7, "sessionId": "s-1", "name": "harbor crane", "startedAt": 1,
            "status": "busy", "cwd": str(cwd), **keys}


def written(tmp_path, entries, projects=("harbor",), text=True, **keys) -> bytes:
    """The bytes of a snapshot taken while claude lists `entries`; `keys` go to take_snapshot."""
    listing = tmp_path / "listing.json"
    listing.write_bytes(json.dumps(entries).encode("utf-8"))
    env = claude_stand_in(tmp_path / "bin", f"print(open({str(listing)!r}).read())\n")
    environ = {**os.environ, **env}
    return sw.to_json(sw.take_snapshot(projects, machine="gannet", environ=environ, seconds=60, text=text, **keys))


def take(tmp_path, entries=(), projects=("harbor",), **keys):
    return read_back(written(tmp_path, list(entries), projects, **keys))


def issues(snapshot):
    return {(i.site, i.issue): (i.checklist, i.stuck) for i in snapshot.issues}


# --- which project and issue a session is in ------------------------------------------------


def test_session_in_an_issue_worktree(made, tmp_path):
    folder = made.worktree("harbor", "Issue-6")
    made.write_state("harbor", active="Issue-6", worktree=str(folder))
    made.write_issue("harbor", "Issue-6", CHECKLIST, b"Kind: hold\n")
    made.transcript(SESSION, b"")
    snapshot = take(tmp_path, [entry(folder, sessionId=SESSION)])
    assert snapshot.sessions == (Session("working", id=SESSION, name="harbor crane", site="harbor", issue="Issue-6"),)
    assert snapshot.issues == (IssueRecord("harbor", "Issue-6", CHECKLIST.decode(), "Kind: hold\n"),)
    assert snapshot.not_read == () and snapshot.projects == ("harbor",) and snapshot.machine == "gannet"


def test_lone_session_in_the_project_folder(made, tmp_path):
    made.write_state("harbor", active="Issue-6")
    made.write_issue("harbor", "Issue-6", CHECKLIST)
    for folder in (made.source("harbor"), made.source("harbor") / "deep" / "er", made.planning("harbor")):
        session, = take(tmp_path, [entry(folder)]).sessions
        assert (session.site, session.issue) == ("harbor", None)


def test_session_in_a_worktree_of_an_issue_neither_active_nor_parked(made, tmp_path):
    folder = made.worktree("harbor", "Issue-8")
    made.write_state("harbor", active="Issue-6", context={"Issue-8": {"worktree_path": str(folder)}})
    made.write_issue("harbor", "Issue-8", CHECKLIST)
    snapshot = take(tmp_path, [entry(folder)])
    assert snapshot.sessions[0].issue == "Issue-8"
    assert issues(snapshot) == {("harbor", "Issue-6"): (None, None), ("harbor", "Issue-8"): (CHECKLIST.decode(), None)}
    assert ("harbor", "Issue-8") not in issues(take(tmp_path))  # the session is what brings it in


def test_session_below_a_worktree_has_no_issue(made, tmp_path):
    folder = made.worktree("harbor", "Issue-6")
    made.write_state("harbor", active="Issue-6", worktree=str(folder))
    session, = take(tmp_path, [entry(folder / "docs")]).sessions
    assert (session.site, session.issue) == ("harbor", None)


def test_one_worktree_recorded_for_two_issues_ties_neither(made, tmp_path):
    folder = str(made.worktree("harbor", "Issue-6"))
    made.write_state("harbor", context={issue: {"worktree_path": folder} for issue in ("Issue-6", "Issue-7")})
    session, = take(tmp_path, [entry(folder)]).sessions
    assert (session.site, session.issue) == ("harbor", None)


def test_session_waiting_on_a_prompt(made, tmp_path):
    session, = take(tmp_path, [entry(made.source("harbor"), status="waiting", waitingFor="permission prompt")]).sessions
    assert (session.state, session.waiting_for) == ("needs_operator", "permission prompt")


def test_blocked_background_session_with_no_process(made, tmp_path):
    background = {"id": "b-2", "kind": "background", "state": "blocked", "cwd": str(made.source("harbor"))}
    assert take(tmp_path, [background]).sessions == (Session("needs_operator", id="b-2", site="harbor"),)


@pytest.mark.skipif(WINDOWS, reason="the Windows case is the junction's below")
def test_session_through_a_link(made, tmp_path):
    folder = made.worktree("harbor", "Issue-6")
    made.write_state("harbor", active="Issue-6", worktree=str(folder))
    link_dir(folder, tmp_path / "linked")
    assert take(tmp_path, [entry(tmp_path / "linked")]).sessions[0].issue == "Issue-6"


@pytest.mark.skipif(not WINDOWS, reason="folder names that differ in case are one folder on Windows")
def test_session_folder_in_another_case(made, tmp_path):
    folder = made.worktree("harbor", "Issue-6")
    made.write_state("harbor", active="Issue-6", worktree=str(folder))
    assert take(tmp_path, [entry(str(folder).upper())]).sessions[0].issue == "Issue-6"


# --- the issues -------------------------------------------------------------------------------


def test_dependency_of_an_issue_not_started(made, tmp_path):
    made.write_depends("harbor", {"Issue-7": ["Issue-6", "quarry:Issue-3"]})
    snapshot = take(tmp_path)
    assert snapshot.dependencies == (Dependency("harbor", "Issue-7", ("Issue-6", "quarry:Issue-3")),)
    assert snapshot.issues == ()


def test_parked_issue_with_a_held_question(made, tmp_path):
    made.write_state("harbor", parked=["Issue-5"])
    made.write_issue("harbor", "Issue-5", CHECKLIST, QUESTION)
    assert issues(take(tmp_path)) == {("harbor", "Issue-5"): (CHECKLIST.decode(), QUESTION.decode())}


def test_texts_are_exactly_as_on_disk(made, tmp_path):
    texts = (b"\xef\xbb\xbf# \xc3\xa9\r\n\tx\x00\x1b[31m\r", b"")
    made.write_state("harbor", active="Issue-5")
    made.write_issue("harbor", "Issue-5", *texts)
    assert issues(take(tmp_path)) == {("harbor", "Issue-5"): tuple(t.decode("utf-8") for t in texts)}


def test_entry_renamed_away_during_the_scan_is_no_missing_folder(made, tmp_path, monkeypatch):
    made.write_issue("harbor", "Issue-4", None, QUESTION)
    planning, real, listed = os.path.realpath(made.planning("harbor")), os.scandir, []

    def scandir(path):
        if str(path) == planning:
            listed.append(path)
            if len(listed) == 1:
                raise FileNotFoundError(2, "renamed away")
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    snapshot = take(tmp_path)
    assert snapshot.not_read == () and issues(snapshot) == {("harbor", "Issue-4"): (None, QUESTION.decode())}
    assert len(listed) == 2


@pytest.mark.parametrize("issue", ["Issue-4", "ABC-4"])
def test_stuck_issue_neither_active_nor_parked(made, tmp_path, issue):
    made.write_issue("harbor", issue, None, QUESTION)
    made.write_issue("harbor", "Issue-3", CHECKLIST)  # neither stuck nor in work: not listed
    (made.planning("harbor") / "Issue-9").write_bytes(b"a plain file\n")
    snapshot = take(tmp_path)
    assert issues(snapshot) == {("harbor", issue): (None, QUESTION.decode())} and snapshot.not_read == ()


@pytest.mark.parametrize("issue", ["Issue-9", "ABC-9"])
def test_linked_issue_folder_met_in_the_scan_is_not_read(made, tmp_path, issue):
    target = tmp_path / "elsewhere"
    target.mkdir()
    (target / "STUCK").write_bytes(PLANTED.encode())
    link_dir(target, made.planning("harbor") / issue)
    link_dir(target, made.planning("harbor") / "templates")  # no issue's name: not an issue
    data = written(tmp_path, [])
    reason = "issue folder is a link"
    assert read_back(data).not_read == (NotRead("checklist", reason, "harbor", issue),
                                        NotRead("stuck", reason, "harbor", issue))
    assert PLANTED.encode() not in data


@pytest.mark.skipif(WINDOWS, reason="chmod does not close a folder on Windows")
@pytest.mark.parametrize("issue", ["Issue-9", "ABC-9"])
def test_issue_folder_that_cannot_be_opened(made, tmp_path, issue):
    if os.geteuid() == 0:
        pytest.skip("root opens every folder")
    folder = made.write_issue("harbor", issue, CHECKLIST, QUESTION)
    folder.chmod(0)
    try:
        snapshot = take(tmp_path)
    finally:
        folder.chmod(0o755)
    assert snapshot.issues == () and [(n.part, n.issue) for n in snapshot.not_read] == [
        ("checklist", issue), ("stuck", issue)]


def test_project_whose_planning_folder_is_missing(made, tmp_path):
    made.write_state("harbor", active="Issue-6")
    made.write_state("quarry", active="Issue-3")
    made.write_issue("quarry", "Issue-3", CHECKLIST)
    made.planning("harbor").rmdir()
    snapshot = take(tmp_path, projects=("harbor", "quarry"))
    reason = "planning directory does not exist"
    assert snapshot.not_read == (NotRead("state", reason, "harbor"),
                                 NotRead("checklist", reason, "harbor", "Issue-6"),
                                 NotRead("stuck", reason, "harbor", "Issue-6"))
    assert issues(snapshot) == {("quarry", "Issue-3"): (CHECKLIST.decode(), None)}


def test_project_whose_source_folder_is_missing(made, tmp_path):
    made.write_state("harbor", active="Issue-6")
    made.write_issue("harbor", "Issue-6", CHECKLIST)
    made.source("harbor").rmdir()
    snapshot = take(tmp_path)
    assert snapshot.not_read == () and issues(snapshot) == {("harbor", "Issue-6"): (CHECKLIST.decode(), None)}


def test_project_whose_entry_cannot_be_used(made, tmp_path):
    made.write_state("harbor", active="Issue-6")
    made.text["harbor"] = f"[project.harbor]\nsource_dir = {literal(made.source('harbor'))}\n"
    made.write_config()
    reason = devagent_state.BAD_PROJECT
    assert take(tmp_path).not_read == (NotRead("state", reason, "harbor"),
                                       NotRead("checklist", reason, "harbor", "Issue-6"),
                                       NotRead("stuck", reason, "harbor", "Issue-6"))


# --- reading the two files together ---------------------------------------------------------------


@pytest.fixture
def changing(made, monkeypatch):
    """changing(times) makes STUCK change before each of its first `times` readings after the first."""
    folder = made.write_issue("harbor", "Issue-6", CHECKLIST, b"0")
    made.write_state("harbor", active="Issue-6")
    real, readings = sw.read_bytes_confined, []

    def install(times):
        def reading(roots, path, **kw):
            if os.path.basename(path) == "STUCK":
                readings.append(path)
                if len(readings) <= times + 1:
                    (folder / "STUCK").write_bytes(str(len(readings)).encode())
            return real(roots, path, **kw)

        monkeypatch.setattr(sw, "read_bytes_confined", reading)
        return readings

    return install


def test_pair_changed_once_is_read_again(changing, tmp_path):
    readings = changing(1)
    assert issues(take(tmp_path)) == {("harbor", "Issue-6"): (CHECKLIST.decode(), "2")}
    assert len(readings) == 3


def test_pair_changed_every_time_is_not_read(changing, tmp_path):
    readings = changing(100)
    snapshot = take(tmp_path)
    assert snapshot.issues == () and snapshot.not_read == (NotRead("checklist", CHANGED, "harbor", "Issue-6"),
                                                           NotRead("stuck", CHANGED, "harbor", "Issue-6"))
    assert len(readings) == 5


def waits(monkeypatch, windows=True):
    """The waits between two readings, recorded and not waited, as on Windows or elsewhere."""
    waited = []
    monkeypatch.setattr(sw, "REPLACING_REFUSES", windows)
    monkeypatch.setattr(sw, "time", SimpleNamespace(monotonic=time.monotonic, sleep=waited.append))
    return waited


def test_file_refused_for_a_moment_is_read(made, tmp_path, monkeypatch):
    """Windows refuses a file that devagent is replacing; the second reading waits for that to pass."""
    made.write_state("harbor", active="Issue-6")
    made.write_issue("harbor", "Issue-6", CHECKLIST)
    real, waited = sw.read_bytes_confined, waits(monkeypatch)

    def refused(roots, path, **kw):
        if not waited:
            raise PermissionError(13, "in use")
        return real(roots, path, **kw)

    monkeypatch.setattr(sw, "read_bytes_confined", refused)
    snapshot = take(tmp_path)
    assert snapshot.not_read == () and issues(snapshot) == {("harbor", "Issue-6"): (CHECKLIST.decode(), None)}
    assert waited == [devagent_state.RETRY_SECONDS]


@pytest.mark.parametrize("windows, refused", [(True, False), (False, True)], ids=["no-file", "not-windows"])
def test_no_wait_that_cannot_help(made, tmp_path, monkeypatch, windows, refused):
    made.write_state("harbor", active="Issue-6")
    folder = made.write_issue("harbor", "Issue-6", CHECKLIST)
    if refused:
        def refuse(*args, **kw):
            raise PermissionError(13, "in use")
        monkeypatch.setattr(sw, "read_bytes_confined", refuse)
    else:
        (folder / "STUCK").mkdir()
    waited = waits(monkeypatch, windows)
    assert [n.issue for n in take(tmp_path).not_read] == ["Issue-6"] and waited == []


def test_file_swapped_for_a_link_after_the_check_is_not_followed(made, tmp_path, monkeypatch):
    made.write_state("harbor", active="Issue-6")
    checklist = made.write_issue("harbor", "Issue-6", CHECKLIST) / "checklist.md"
    target = made.planning("harbor") / "notes.md"  # inside the root, which refuses any other target by itself
    target.write_bytes(PLANTED.encode())
    real, checked = sw.entry_confined, []

    def swapped(roots, path, **kw):
        if os.path.basename(path) != "checklist.md":
            return real(roots, path, **kw)
        if not checked:
            checked.append(real(roots, path, **kw))
            checklist.unlink()
            symlink(target, checklist)
        return checked[0]

    monkeypatch.setattr(sw, "entry_confined", swapped)
    data = written(tmp_path, [])
    assert PLANTED.encode() not in data and [n.part for n in read_back(data).not_read] == ["checklist"]


def test_checklist_not_utf8(made, tmp_path):
    made.write_state("harbor", active="Issue-6")
    made.write_issue("harbor", "Issue-6", b"ab\xff", QUESTION)
    snapshot = take(tmp_path)
    assert snapshot.issues == ()
    assert snapshot.not_read == (NotRead("checklist", "checklist.md is not valid UTF-8 at byte 2", "harbor", "Issue-6"),)


def test_linked_file_and_linked_folder_are_not_followed(made, tmp_path):
    made.write_state("harbor", active="Issue-6", parked=["Issue-7"])
    target = tmp_path / "elsewhere"
    target.mkdir()
    (target / "checklist.md").write_bytes(PLANTED.encode())
    symlink(target / "checklist.md", made.write_issue("harbor", "Issue-6") / "checklist.md")
    link_dir(target, made.planning("harbor") / "Issue-7")
    data = written(tmp_path, [])
    assert PLANTED.encode() not in data
    assert [(n.part, n.issue, n.reason) for n in read_back(data).not_read] == [
        ("checklist", "Issue-6", "checklist.md is a link"),
        ("checklist", "Issue-7", "issue folder is a link"), ("stuck", "Issue-7", "issue folder is a link")]


def test_file_over_the_limit(made, tmp_path):
    made.write_state("harbor", active="Issue-6", parked=["Issue-7"])
    made.write_issue("harbor", "Issue-6", b"x" * (sw.MAX_FILE_BYTES + 1))
    made.write_issue("harbor", "Issue-7", b"x" * sw.MAX_FILE_BYTES)
    snapshot = take(tmp_path)
    assert snapshot.not_read == (NotRead("checklist", "checklist.md is larger than 1048576 bytes", "harbor", "Issue-6"),)
    assert list(issues(snapshot)) == [("harbor", "Issue-7")]


def test_folder_in_place_of_a_file(made, tmp_path):
    made.write_state("harbor", active="Issue-6")
    (made.write_issue("harbor", "Issue-6", CHECKLIST) / "STUCK").mkdir()
    assert take(tmp_path).not_read == (NotRead("stuck", "STUCK is not a file", "harbor", "Issue-6"),)


# --- privacy ----------------------------------------------------------------------------------------


def planted_quarry(made):
    """quarry with planted text in everything a snapshot could take from it; its session."""
    issue = f"Issue-{PLANTED}"
    folder = made.worktree("quarry", issue)
    made.write_state("quarry", active=issue, worktree=str(folder))
    made.write_issue("quarry", issue, f"{PLANTED} checklist".encode(), f"{PLANTED} stuck".encode())
    made.write_depends("quarry", {issue: [f"{PLANTED}-on"]})
    return entry(folder, sessionId=f"{PLANTED}-id", name=f"{PLANTED} name", status="waiting",
                 waitingFor=f"{PLANTED} waits")


def test_unnamed_project_leaves_no_trace(made, tmp_path):
    session = planted_quarry(made)
    nowhere = entry(tmp_path / PLANTED, name=PLANTED)
    made.write_depends("harbor", {"Issue-7": ["quarry:Issue-3"]})
    data = written(tmp_path, [session, nowhere, entry(None, name=PLANTED)])
    assert PLANTED.encode() not in data and str(made.home).encode() not in data
    document = json.loads(data)
    assert document["sessions"] == [{"state": "needs_operator"}, {"state": "working"}, {"state": "working"}]
    assert data.count(b"quarry") == 1 and document["dependencies"][0]["depends_on"] == ["quarry:Issue-3"]

    control = written(tmp_path, [session], projects=("harbor", "quarry"))
    for text in ("-id", " name", " waits", " checklist", " stuck", "-on"):
        assert (PLANTED + text).encode() in control, text
    assert json.loads(control)["sessions"][0]["issue"] == f"Issue-{PLANTED}"


@pytest.mark.parametrize("folder", ["source_dir", "devdoc_dir", "worktree_root"])
def test_unnamed_project_inside_a_named_folder_stays_private(made, tmp_path, folder):
    inner = made.source("harbor") / "inner"
    keys = {"source_dir": made.source("quarry"), "devdoc_dir": made.planning("quarry"),
            "worktree_root": made.worktrees("quarry"), folder: inner}
    made.text["quarry"] = "[project.quarry]\n" + "".join(f"{k} = {literal(v)}\n" for k, v in keys.items())
    made.write_config()
    inside, beside = take(tmp_path, [entry(inner / "x"), entry(made.source("harbor") / "x")]).sessions
    assert inside == Session("working") and beside.site == "harbor"


def test_one_folder_of_two_projects_is_neither(made, tmp_path):
    made.text["quarry"] = made.text["harbor"].replace("[project.harbor]", "[project.quarry]")
    made.write_config()
    for projects in (("harbor",), ("harbor", "quarry")):
        assert take(tmp_path, [entry(made.source("harbor"))], projects).sessions == (Session("working"),)


def quarry_plans_in(made, folder):
    folder.mkdir(exist_ok=True)
    made.text["quarry"] = (f"[project.quarry]\nsource_dir = {literal(made.source('quarry'))}\n"
                           f"devdoc_dir = {literal(folder)}\n")
    made.write_config()


def test_stuck_issue_in_a_planning_folder_shared_with_an_unnamed_project_stays_private(made, tmp_path):
    """Nobody can tell whose a STUCK folder there is, so only the issues harbor's own state names are read."""
    quarry_plans_in(made, made.planning("harbor"))
    made.write_state("harbor", active="Issue-6")
    made.write_issue("harbor", "Issue-6", CHECKLIST)
    made.write_issue("harbor", "Issue-3", CHECKLIST, PLANTED.encode())
    data = written(tmp_path, [])
    snapshot = read_back(data)
    assert PLANTED.encode() not in data and b"Issue-3" not in data
    assert issues(snapshot) == {("harbor", "Issue-6"): (CHECKLIST.decode(), None)}
    assert snapshot.not_read == (NotRead("state", "its folder is another project's too", "harbor"),)
    # Control: with both named there is nobody to keep it from.
    assert ("harbor", "Issue-3") in issues(take(tmp_path, projects=("harbor", "quarry")))


def test_unnamed_projects_planning_folder_is_no_issue(made, tmp_path, monkeypatch):
    inner = made.planning("harbor") / "quarry"
    quarry_plans_in(made, inner)
    (inner / "STUCK").write_bytes(PLANTED.encode())
    looked, real = [], sw.entry_confined
    monkeypatch.setattr(sw, "entry_confined", lambda roots, path, **kw: looked.append(str(path)) or real(roots, path, **kw))
    data = written(tmp_path, [])
    assert PLANTED.encode() not in data and read_back(data).not_read == () and read_back(data).issues == ()
    assert [path for path in looked if str(inner) in path] == []
    # An issue of that very name, in harbor's own state, is not read either.
    made.write_state("harbor", active="quarry")
    data = written(tmp_path, [])
    assert PLANTED.encode() not in data and [path for path in looked if str(inner) in path] == []
    assert read_back(data).not_read == tuple(
        NotRead(part, "its folder is another project's too", "harbor", "quarry") for part in ("checklist", "stuck"))
    # Control: with quarry named, its folder is looked into.
    assert ("harbor", "quarry") in issues(take(tmp_path, projects=("harbor", "quarry")))


# --- what a transcript tells -----------------------------------------------------------------------------


@pytest.fixture
def then(made, monkeypatch):
    """The made-up home, with the clock at NOW: at(9) is nine minutes ago."""
    monkeypatch.setattr(sw, "_now", lambda: NOW)
    return made


def idle(cwd, session_id=SESSION, **keys):
    return entry(cwd, **{"status": "idle", "sessionId": session_id, **keys})


def seen(tmp_path, *entries, projects=("harbor",), **keys):
    return read_back(written(tmp_path, list(entries), projects, **keys), NOW)


PAD = encoded(line("made-up-type", at(50), pad="x" * claude_transcripts.END_BYTES))[:-1]  # all before it is not in the end part
BEGUN = [operator(ORDER, at(60)), says(STATES, at(55))]
BROKEN = StoppedBefore(9, "implement")

# {fixture: (lines, state, the other facts the session then has)}. The session is one that claude calls idle.
IDLE_CASES = {
    "asks": ([*BEGUN, says(ASKS, at(5))], "needs_operator", {"since": when(5)}),
    "asks, the operator before the end part": ([*BEGUN, PAD, says(ASKS, at(5))], "needs_operator", {"since": when(5)}),
    "states": ([*BEGUN, says(STATES, at(5))], "idle", {"since": when(5)}),
    "states, the operator before the end part": ([*BEGUN, PAD, says(STATES, at(5))], "unknown", {}),
    "no answer yet": ([*BEGUN, operator(ORDER, at(5))], "unknown", {}),
    "a job running": ([*BEGUN, shell_job("j1", at(9)), says(STATES, at(5))], "waiting_on_job",
                      {"since": when(5), "job_started": when(9)}),
    "a job running, the operator before the end part": (
        [*BEGUN, PAD, shell_job("j1", at(9)), says(STATES, at(5))], "waiting_on_job",
        {"since": when(5), "job_started": when(9)}),
    "two jobs running": ([*BEGUN, shell_job("j1", at(9)), shell_job("j2", at(8)), says(STATES, at(5))],
                         "waiting_on_job", {"since": when(5), "job_started": when(9)}),
    "a job started in the REPL": ([*BEGUN, *in_repl(agent_job("j1", at(9))), says(STATES, at(5))], "waiting_on_job",
                                  {"since": when(5), "job_started": when(9)}),
    "a job running, and asks": ([*BEGUN, shell_job("j1", at(9)), says(ASKS, at(5))], "needs_operator",
                                {"since": when(5)}),
    "the job finished": ([*BEGUN, shell_job("j1", at(9)), news("j1", time=at(6), status="completed"),
                          says(STATES, at(5))], "idle", {"since": when(5)}),
    "a phase break": ([*BEGUN, phase_break(at(6)), says(STATES, at(5))], "idle",
                      {"since": when(5), "stopped_before": BROKEN}),
    "a phase break, the operator before the end part": (
        [*BEGUN, PAD, phase_break(at(6)), says(STATES, at(5))], "idle", {"since": when(5), "stopped_before": BROKEN}),
    "a phase break with a bad step, the operator before the end part": (
        [*BEGUN, PAD, phase_break(at(6), "PHASE BREAK before step 0 (none)"), says(STATES, at(5))], "idle",
        {"since": when(5)}),
    "a phase break, and asks": ([*BEGUN, phase_break(at(6)), says(ASKS, at(5))], "needs_operator",
                                {"since": when(5), "stopped_before": BROKEN}),
    "a phase break and a running job": ([*BEGUN, shell_job("j1", at(9)), phase_break(at(6)), says(STATES, at(5))],
                                        "waiting_on_job",
                                        {"since": when(5), "job_started": when(9), "stopped_before": BROKEN}),
    "a phase break the operator has answered": (
        [*BEGUN, phase_break(at(7)), says(STATES, at(6)), operator(ORDER, at(5)), says(STATES, at(4))], "idle",
        {"since": when(4)}),
    "an unknown line type": ([*BEGUN, says(STATES, at(5)), line("made-up-type", at(4))], "idle", {"since": when(5)}),
    "subagent lines": ([*BEGUN, says(STATES, at(5)), says(ASKS, at(4), isSidechain=True)], "idle", {"since": when(5)}),
    "an error after the last message": ([*BEGUN, says(STATES, at(5)), api_error(at(4))], "unknown", {}),
    "work after the last message": ([*BEGUN, says(STATES, at(5)), bash("ls", "", at(4))], "unknown", {}),
    "an error after a question": ([*BEGUN, says(ASKS, at(5)), api_error(at(4))], "needs_operator", {"since": when(5)}),
    "interrupted at work": ([*BEGUN, says(STATES, at(5)), bash("ls", "", at(4)), interrupted(at(3))], "idle",
                            {"since": when(5)}),
    "an empty file": ([], "unknown", {}),
    "none of the fields": ([{"made": "up"}, {}], "unknown", {}),
    "a last line larger than the end part": ([*BEGUN, says(STATES, at(5)), PAD], "unknown", {}),
}


@pytest.mark.verifies("gantry:FR-34")
@pytest.mark.parametrize("case", IDLE_CASES)
def test_state_by_transcript(then, tmp_path, case):
    lines, state, facts = IDLE_CASES[case]
    then.transcript(SESSION, *lines)
    session, = seen(tmp_path, idle(then.source("harbor"))).sessions
    assert session.state == state
    assert {key: getattr(session, key) for key in ("since", "job_started", "stopped_before")
            if getattr(session, key) is not None} == facts


@pytest.mark.parametrize("said, state", [(STATES, "unknown"), (ASKS, "needs_operator")])
def test_truncated_last_line_is_never_idle(then, tmp_path, said, state):
    lines = [*BEGUN, says(said, at(5))]
    then.transcript(SESSION, *lines, tail=encoded(says(ASKS, at(4)))[:-9])
    session, = seen(tmp_path, idle(then.source("harbor"))).sessions
    assert (session.state, session.last_said) == (state, said)


def test_job_started_before_the_end_part(then, tmp_path):
    def state(*lines):
        then.transcript(SESSION, *BEGUN, shell_job("j1", at(52)), PAD, *lines)
        session, = seen(tmp_path, idle(then.source("harbor"))).sessions
        return session.state, session.job_started

    assert state(says(STATES, at(5))) == ("unknown", None)
    assert state(news("j1", time=at(6)), says(STATES, at(5))) == ("waiting_on_job", None)
    ended = news("j1", time=at(6), status="completed")
    assert state(ended, says(STATES, at(5))) == ("unknown", None)
    assert state(operator(ORDER, at(9)), ended, says(STATES, at(5))) == ("idle", None)


@pytest.mark.verifies("gantry:FR-34")
def test_job_with_no_word_for_three_hours(then, tmp_path):
    def state(*lines, said=STATES):
        then.transcript(SESSION, operator(ORDER, at(300)), *lines, says(said, at(170)))
        session, = seen(tmp_path, idle(then.source("harbor"))).sessions
        return session.state, session.job_started

    assert state(shell_job("j1", at(179))) == ("waiting_on_job", when(179))
    assert state(shell_job("j1", at(180))) == ("waiting_on_job", when(180))
    assert state(shell_job("j1", at(181))) == ("unknown", None)
    assert state(shell_job("j1", at(290)), news("j1", time=at(175))) == ("waiting_on_job", when(290))
    assert state(shell_job("j1", at(290)), shell_job("j2", at(175))) == ("waiting_on_job", when(175))
    assert state(shell_job("j1", "no time")) == ("unknown", None)
    assert state(shell_job("j1", at(290)), said=ASKS) == ("needs_operator", None)
    assert state(shell_job("j1", at(290)), phase_break(at(171))) == ("idle", None)


@pytest.mark.verifies("gantry:FR-34")
def test_what_claude_reports_wins(then, tmp_path):
    then.transcript(SESSION, *BEGUN, phase_break(at(6), "PHASE BREAK before step 0 (none)"), says(ASKS, at(5)))
    snapshot = seen(tmp_path, idle(then.source("harbor"), status="busy"))
    session, = snapshot.sessions
    assert (session.state, session.stopped_before, session.since) == ("working", None, None)
    assert (session.last_said, session.last_activity) == (ASKS, when(5)) and snapshot.not_read == ()
    then.transcript(SESSION, *BEGUN, phase_break(at(6)), says(STATES, at(5)))
    session, = seen(tmp_path, idle(then.source("harbor"), status="busy")).sessions
    assert (session.state, session.stopped_before) == ("working", None)
    session, = seen(tmp_path, idle(then.source("harbor"), status="waiting", waitingFor="permission prompt")).sessions
    assert (session.state, session.waiting_for, session.since) == ("needs_operator", "permission prompt", None)


@pytest.mark.parametrize("said, state", [(STATES, "unknown"), (ASKS, "needs_operator")])
def test_word_that_does_not_mean_rest(then, tmp_path, said, state):
    then.transcript(SESSION, *BEGUN, phase_break(at(6)), says(said, at(5)))
    session, = seen(tmp_path, idle(then.source("harbor"), status="made-up")).sessions
    assert session.state == state


def place(session):
    return session.site, session.issue


def test_whose_session(then, tmp_path):
    def session(cwd, *lines, projects=("harbor",)):
        then.transcript(SESSION, *BEGUN, *lines, says(STATES, at(5)))
        return seen(tmp_path, idle(cwd), projects=projects).sessions[0]

    mine, theirs = dispatch("harbor", "Issue-6", at(6)), dispatch("quarry", "Issue-9", at(6))
    assert place(session(then.source("harbor"), mine)) == ("harbor", "Issue-6")
    assert session(then.source("harbor"), theirs) == Session("idle")
    assert session(then.source("harbor"), *in_repl(theirs)) == Session("idle")
    for elsewhere in (tmp_path, then.source("quarry")):
        found = session(elsewhere, mine)
        assert place(found) == ("harbor", "Issue-6") and found.name == "harbor crane" and found.last_said == STATES
    assert session(tmp_path) == session(then.source("quarry")) == Session("idle")
    assert place(session(then.source("harbor"))) == ("harbor", None)
    assert session(then.source("harbor"), dispatch("not-in-the-config", "Issue-6", at(6))) == Session("idle")
    # Control: with both named, the transcript's project counts.
    both = ("harbor", "quarry")
    assert place(session(then.source("harbor"), theirs, projects=both)) == ("quarry", "Issue-9")
    # An issue that the folder settles stands, whatever issue of a named project the transcript names.
    folder = then.worktree("harbor", "Issue-7")
    then.write_state("harbor", active="Issue-7", worktree=str(folder))
    assert place(session(folder, mine)) == place(session(folder, theirs, projects=both)) == ("harbor", "Issue-7")
    assert session(folder, theirs) == Session("idle")


@pytest.mark.parametrize("entry", [{"id": "b-2"}, {}], ids=["short", "none"])
def test_session_whose_id_names_no_transcript_is_counted(then, tmp_path, entry):
    then.transcript(SESSION, *BEGUN, says(STATES, at(5)))
    entry = {**entry, "kind": "background", "state": "done", "cwd": str(then.source("harbor"))}
    snapshot = seen(tmp_path, idle(then.source("harbor")), entry)
    assert [session.state for session in snapshot.sessions] == ["idle", "unknown"]
    assert [(n.part, n.reason) for n in snapshot.not_read] == [("transcripts", "1 of 2 transcripts could not be read")]
    # Control: the form a real entry has, with its short id beside the whole one.
    entry = {**entry, "id": SESSION[:8], "sessionId": SESSION}
    snapshot = seen(tmp_path, entry)
    assert [session.state for session in snapshot.sessions] == ["idle"] and snapshot.not_read == ()


@pytest.mark.verifies("gantry:FR-34")
def test_issue_from_the_start_alone_does_not_move_a_session_out_of_an_unnamed_project(then, tmp_path):
    """The session may have changed project in the part that was not read."""
    def session(cwd, projects=("harbor",)):
        return seen(tmp_path, idle(cwd), projects=projects).sessions[0]

    then.transcript(SESSION, dispatch("harbor", "Issue-6", at(60)), PAD, says(ASKS, at(5)))
    assert session(then.source("quarry")) == Session("needs_operator")
    # Controls: a folder that says nothing else, a named project's, and the issue named in the part from the end.
    assert place(session(tmp_path)) == place(session(then.source("harbor"))) == ("harbor", "Issue-6")
    assert place(session(then.source("quarry"), ("harbor", "quarry"))) == ("harbor", "Issue-6")
    then.transcript(SESSION, PAD, dispatch("harbor", "Issue-6", at(6)), says(ASKS, at(5)))
    assert place(session(then.source("quarry"))) == ("harbor", "Issue-6")


@pytest.mark.verifies("gantry:FR-34")
def test_unnamed_project_named_at_the_start_alone_hides_a_session_in_a_worktree(then, tmp_path):
    """Its text may be that project's: what it did in the part that was not read is not known."""
    folder = then.worktree("harbor", "Issue-7")
    then.write_state("harbor", active="Issue-7", worktree=str(folder))
    then.transcript(SESSION, dispatch("quarry", "Issue-9", at(60)), PAD, says(ASKS, at(5)))
    assert seen(tmp_path, idle(folder)).sessions == (Session("needs_operator"),)
    session, = seen(tmp_path, idle(folder), projects=("harbor", "quarry")).sessions
    assert place(session) == ("harbor", "Issue-7")  # the control


@pytest.mark.verifies("gantry:FR-34")
def test_unnamed_project_in_a_transcript_leaves_no_trace(then, tmp_path):
    planted = "PHASE BREAK before step PLANTED-7f3a (none)"
    lines = [*BEGUN, dispatch("quarry", "Issue-9", at(7)), phase_break(at(6), planted), says(ASKS, at(5))]
    then.transcript(SESSION, *lines)
    then.write_issue("quarry", "Issue-9", CHECKLIST, QUESTION)
    entries = [idle(then.source("harbor"), name="stone cutter")]
    data = written(tmp_path, entries)
    assert read_back(data, NOW).sessions == (Session("needs_operator"),) and read_back(data, NOW).not_read == ()
    traces = (b"quarry", b"Issue-9", ASKS.encode(), b"stone cutter", b"stopped_before", b"Which berth")
    assert [trace for trace in traces if trace in data] == []
    both = written(tmp_path, entries, ("harbor", "quarry"))
    assert [trace for trace in traces if trace not in both] == []  # the control


def test_issue_found_only_in_a_transcript(then, tmp_path):
    then.write_state("harbor", active="Issue-6")
    then.write_issue("harbor", "Issue-8", CHECKLIST, QUESTION)
    then.transcript(SESSION, *BEGUN, dispatch("harbor", "Issue-8", at(6)), says(STATES, at(5)))
    then.transcript(OTHER_SESSION, dispatch("harbor", "Issue-4", at(60)), PAD, says(STATES, at(5)))
    then.write_issue("harbor", "Issue-4", CHECKLIST)
    snapshot = seen(tmp_path, idle(then.source("harbor")), idle(tmp_path, OTHER_SESSION))
    assert [place(session) for session in snapshot.sessions] == [("harbor", "Issue-8"), ("harbor", "Issue-4")]
    assert issues(snapshot) == {("harbor", "Issue-4"): (CHECKLIST.decode(), None), ("harbor", "Issue-6"): (None, None),
                                ("harbor", "Issue-8"): (CHECKLIST.decode(), QUESTION.decode())}


def test_last_said_keeps_the_end(then, tmp_path):
    def said(text):
        then.transcript(SESSION, *BEGUN, says(text, at(5)))
        return seen(tmp_path, idle(then.source("harbor"))).sessions[0].last_said

    whole = "a" + "b" * 1999
    assert said(whole) == whole
    assert said("x" + whole) == whole
    hostile = "<script>\ud800\x1b[31m\u2028\r\n\N{LATIN SMALL LETTER E WITH ACUTE}</script>"
    assert said(hostile) == hostile


def test_no_text(then, tmp_path):
    then.write_state("harbor", active="Issue-6")
    then.write_issue("harbor", "Issue-6", CHECKLIST, QUESTION)
    then.transcript(SESSION, *BEGUN, dispatch("harbor", "Issue-6", at(8)), phase_break(at(7)), says(ASKS, at(5)))
    then.transcript(OTHER_SESSION, operator(ORDER, at(9)), says(ASKS, at(8)), operator(ANSWER, at(7)), says(STATES, at(6)))
    entries = [idle(then.source("harbor"), status="waiting", waitingFor="permission prompt"),
               idle(then.source("harbor"), OTHER_SESSION)]
    bare, full = written(tmp_path, entries, text=False), written(tmp_path, entries)
    assert [text for text in SENTENCES if text.encode() in bare] == []
    assert ASKS.encode() in full and STATES.encode() in full  # the control
    without, whole = read_back(bare, NOW), read_back(full, NOW)
    assert without.text_left_out is True and whole.text_left_out is False
    assert [session.last_said for session in whole.sessions] == [ASKS, STATES]
    assert without.sessions == tuple(replace(session, last_said=None) for session in whole.sessions)
    assert without.sessions[0].stopped_before == BROKEN and without.sessions[0].waiting_for == "permission prompt"
    assert without.issues == whole.issues == (
        IssueRecord("harbor", "Issue-6", CHECKLIST.decode(), QUESTION.decode()),)


@pytest.mark.verifies("gantry:FR-34")
def test_dropped_step_is_named(then, tmp_path):
    reason = "the step it stopped before does not have the form Gantry knows"
    broken = phase_break(at(6), "PHASE BREAK before step 9 (rm -rf PLANTED-7f3a)")
    then.transcript(SESSION, *BEGUN, broken, says(STATES, at(5)))
    then.transcript(OTHER_SESSION, *BEGUN, dispatch("harbor", "Issue-6", at(7)), broken, says(STATES, at(5)))
    data = written(tmp_path, [idle(then.source("harbor")), idle(then.source("harbor"), OTHER_SESSION)])
    snapshot = read_back(data, NOW)
    assert PLANTED.encode() not in data
    assert [(s.state, s.stopped_before) for s in snapshot.sessions] == [("idle", None)] * 2
    assert snapshot.not_read == (NotRead("stopped_before", reason, "harbor"),
                                 NotRead("stopped_before", reason, "harbor", "Issue-6"))


def test_no_time_is_after_taken_at(made, tmp_path, monkeypatch):
    """A transcript is read after the time the snapshot gives as its own, and may be newer."""
    clock = iter([NOW, *[NOW + timedelta(minutes=2)] * 9])
    monkeypatch.setattr(sw, "_now", lambda: next(clock))
    made.transcript(SESSION, *BEGUN, shell_job("j1", at(-1)), says(STATES, at(-1)))
    session, = seen(tmp_path, idle(made.source("harbor"))).sessions
    assert session.state == "waiting_on_job"
    assert session.since == session.last_activity == session.job_started == NOW


def test_transcripts_not_read_are_named(then, tmp_path, monkeypatch):
    both = [idle(then.source("harbor")), idle(then.source("harbor"), OTHER_SESSION)]

    def unread():
        snapshot = seen(tmp_path, *both)
        return [(part.part, part.reason, part.site) for part in snapshot.not_read], [s.state for s in snapshot.sessions]

    folder = "Claude Code's folder of transcripts could not be read"
    assert unread() == ([("transcripts", folder, None)], ["unknown"] * 2)
    then.transcript(OTHER_SESSION, *BEGUN)
    assert unread() == ([], ["unknown", "idle"])  # a session that has said nothing has no file yet
    then.transcript(SESSION, *BEGUN, folder="-a")
    then.transcript(SESSION, *BEGUN, folder="-b")
    assert unread() == ([("transcripts", "1 of 2 transcripts could not be read", None)], ["unknown", "idle"])


@pytest.mark.parametrize("where", ["lines", "facts_of"])
def test_no_time_left_for_the_transcripts(then, tmp_path, monkeypatch, where):
    then.write_state("harbor", active="Issue-6")
    then.write_issue("harbor", "Issue-6", CHECKLIST)
    then.transcript(SESSION, *BEGUN)
    clock = iter([0.0, 0.0, *([50.0] if where == "facts_of" else []), *[52.0] * 50])  # 85% of the 60 seconds are 51
    monkeypatch.setattr(sw, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    snapshot = seen(tmp_path, idle(then.source("harbor")))
    assert snapshot.not_read == (NotRead("transcripts", "the time limit was reached"),)
    assert snapshot.sessions == (Session("unknown", id=SESSION, name="harbor crane", site="harbor"),)
    assert issues(snapshot) == {("harbor", "Issue-6"): (CHECKLIST.decode(), None)}


def test_lanes_read_the_states(then, tmp_path):
    """The lane rules (gantry/lane_states.py) take from a real snapshot what it is meant to tell them."""
    then.write_state("harbor", active="Issue-6")
    then.write_issue("harbor", "Issue-6", h.OPEN.encode())

    def lane(*lines):
        then.transcript(SESSION, *BEGUN, dispatch("harbor", "Issue-6", at(20)), *lines)
        # The second session has an id in two folders: one transcript is not read.
        for folder in ("-a", "-b"):
            then.transcript(OTHER_SESSION, folder=folder)
        snapshot = seen(tmp_path, idle(then.source("harbor")), idle(tmp_path, OTHER_SESSION))
        assert [part.part for part in snapshot.not_read][:1] == ["transcripts"]
        got = h.decide(h.lane(6), MachineSnapshot("gannet", READ, snapshot, None), reference=NOW).lanes[0]
        assert [issue.not_known for issue in got.issues] == [None]
        return [need.kind for need in got.needs], got.state, got.since

    assert lane(says(ASKS, at(5))) == (["asked"], "needs_you", when(5))
    assert lane(says(STATES, at(5)))[0] == ["stopped"]
    assert lane(phase_break(at(6)), says(STATES, at(5)))[0] == ["phase_break"]
    assert lane(shell_job("j1", at(9)), says(STATES, at(5))) == ([], "working", when(9))
    assert lane(phase_break(at(6), "PHASE BREAK before step 0 (none)"), says(STATES, at(5)))[0] == ["stopped"]


# --- time, and claude ---------------------------------------------------------------------------------


def test_claude_problem_is_named_and_the_rest_is_kept(made, tmp_path):
    made.write_state("harbor", active="Issue-6")
    made.write_issue("harbor", "Issue-6", CHECKLIST)
    made.transcript(SESSION, b"")
    snapshot = take(tmp_path, [entry(made.source("harbor"), sessionId=SESSION), 3])
    assert snapshot.not_read == (NotRead("sessions", "1 of 2 sessions have a form Gantry does not know"),)
    assert len(snapshot.sessions) == 1 and len(snapshot.issues) == 1


@pytest.mark.parametrize("limit, seconds, grace", [(10, 6.0, 1.0), (2, 0.4, 0.2)])
def test_claude_gets_its_share_of_the_time(made, monkeypatch, limit, seconds, grace):
    clock = iter([100.0, 101.0, *[102.0] * 50])
    monkeypatch.setattr(sw, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    given = []

    def listed(environ, **kw):
        given.append(kw)
        return claude_sessions.SessionList((), None)

    monkeypatch.setattr(sw, "list_sessions", listed)
    sw.take_snapshot(["harbor"], machine="gannet", environ=dict(os.environ), seconds=limit, text=True)
    (kw,) = given
    assert kw["cwd"] == str(made.home) and kw["grace"] == pytest.approx(grace)
    assert kw["seconds"] == pytest.approx(seconds)  # 70% of the limit, less the second that has passed


def test_deadline_passed_before_the_issues(made, tmp_path, monkeypatch):
    made.write_state("harbor", active="Issue-6", parked=["Issue-5"])
    made.write_issue("harbor", "Issue-6", CHECKLIST)
    made.write_depends("harbor", {"Issue-7": ["Issue-6"]})
    clock = iter([0.0, 0.0, *[1e6] * 50])
    monkeypatch.setattr(sw, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    snapshot = take(tmp_path)
    reason = "the time limit was reached"
    assert snapshot.issues == () and len(snapshot.dependencies) == 1
    assert snapshot.not_read == (NotRead("state", reason, "harbor"), *(
        NotRead(part, reason, "harbor", issue) for issue in ("Issue-5", "Issue-6") for part in ("checklist", "stuck")))


@pytest.mark.parametrize("last", ["list_sessions", "_read_transcripts"])
def test_stop_names_what_was_not_read(made, tmp_path, monkeypatch, last):
    """The stop comes when `last` has ended: what was read by then is kept, and the rest is named."""
    made.write_state("harbor", active="Issue-6", parked=["Issue-5"])
    for issue in ("Issue-5", "Issue-6"):
        made.write_issue("harbor", issue, CHECKLIST)
    made.transcript(SESSION, b"")
    session = entry(made.source("harbor"), sessionId=SESSION)
    whole = take(tmp_path, [session])  # the control
    assert whole.not_read == () and [i.issue for i in whole.issues] == ["Issue-5", "Issue-6"]

    ended, real = [], getattr(sw, last)

    def then_stop(*args, **keys):
        try:
            return real(*args, **keys)
        finally:
            ended.append(True)

    monkeypatch.setattr(sw, last, then_stop)
    snapshot = take(tmp_path, [session], stop=lambda: bool(ended))
    reason = "the time limit was reached"
    assert snapshot.sessions == (Session("working", id=SESSION, name="harbor crane", site="harbor"),)
    assert snapshot.issues == ()
    assert snapshot.not_read == (
        *([NotRead("transcripts", reason)] if last == "list_sessions" else []), NotRead("state", reason, "harbor"),
        *(NotRead(part, reason, "harbor", issue) for issue in ("Issue-5", "Issue-6") for part in ("checklist", "stuck")))


@pytest.mark.parametrize("minutes", [-300, 330, 0])
def test_offset_and_text_flag(made, tmp_path, monkeypatch, minutes):
    now = datetime(2026, 1, 19, 23, 59, 20, 999999, tzinfo=timezone(timedelta(minutes=minutes)))
    monkeypatch.setattr(sw, "_now", lambda: now)
    document = json.loads(written(tmp_path, []))
    assert document["utc_offset_minutes"] == minutes and document["text_left_out"] is False
    utc = {-300: "2026-01-20T04:59:20Z", 330: "2026-01-19T18:29:20Z", 0: "2026-01-19T23:59:20Z"}
    assert document["taken_at"] == utc[minutes]


def test_now_has_the_local_offset():
    assert sw._now().utcoffset() == datetime.now().astimezone().utcoffset()


# --- the document -----------------------------------------------------------------------------------------


def test_lone_surrogate_and_control_characters_in_a_name(made, tmp_path):
    name = "a\ud800\x1b[31m\u2028é"
    data = written(tmp_path, [entry(made.source("harbor"), name=name)])
    assert data.isascii() and data.endswith(b"}\n") and b"\r" not in data
    assert read_back(data).sessions[0].name == name


def test_every_key_of_the_format_is_written(made, tmp_path):
    from gantry.live_snapshot import Snapshot, StoppedBefore

    when = datetime(2026, 1, 19, 23, 41, tzinfo=timezone.utc)
    session = Session("idle", "s-1", "n", "w", when, when, "harbor", "Issue-6", when, "said", StoppedBefore(9, "implement"))
    whole = Snapshot("gannet", datetime.now(timezone.utc).replace(microsecond=0), 0, ("harbor",), False, (session,),
                     (IssueRecord("harbor", "Issue-6", None, None),), (Dependency("harbor", "Issue-7", ("Issue-6",)),),
                     (NotRead("later", "x"), NotRead("state", "y", "harbor")))
    assert read_back(sw.to_json(whole)) == whole


def test_every_not_read_reason_is_fixed_text(made, tmp_path):
    made.write_state("harbor", active="Issue-6", parked=["Issue-5", "Issue-7", "Issue-8"])
    made.write_issue("harbor", "Issue-5", b"\xff", b"x" * (sw.MAX_FILE_BYTES + 1))
    (made.write_issue("harbor", "Issue-6") / "STUCK").mkdir()
    link_dir(tmp_path, made.planning("harbor") / "Issue-7")
    (made.planning("harbor") / "Issue-8").write_bytes(b"")
    made.write_state("quarry", active="Issue-1")
    made.depends_file("harbor").write_bytes(b"[")
    made.planning("quarry").rmdir()
    data = written(tmp_path, {"no": "list"}, projects=("harbor", "quarry"))
    reasons = {n.reason for n in read_back(data).not_read}
    assert len(reasons) == 8, reasons
    in_harbor = [idle(made.source("harbor"))]
    reasons |= {n.reason for n in take(tmp_path, in_harbor).not_read}
    made.transcript(SESSION, phase_break(at(5), "PHASE BREAK before step PLANTED-7f3a"))
    reasons |= {n.reason for n in take(tmp_path, in_harbor).not_read}
    made.transcript(SESSION, folder="-twice")
    reasons |= {n.reason for n in take(tmp_path, in_harbor).not_read}
    assert len(reasons) == 11, reasons
    texts = [*claude_sessions.REASONS, *devagent_state.REASONS, *devagent_records.REASONS, *sw.REASONS]
    known = re.compile("|".join(re.sub(r"\\\{[a-z]+\\\}", "[^/\\\\\\\\]+", re.escape(text)) for text in texts))
    assert [r for r in reasons if not known.fullmatch(r)] == []
    assert str(tmp_path).encode() not in data
