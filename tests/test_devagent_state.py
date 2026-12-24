"""gantry/devagent_state.py (#279): devagent's config, state files and dependencies, read.

Every home folder is made up (helpers_snapshot.made_up_home).
"""

import os
import subprocess
from pathlib import PurePath

import pytest

import helpers_devagent as hd
from devagent_record_fixtures import writer_env
from gantry import devagent_state as ds
from gantry.devagent_state import UnknownProject, devagent_home, read_state
from gantry.live_snapshot import Dependency, NotRead
from gantry.roots import Unread
from helpers_config import literal
from helpers_links import link_dir
from helpers_snapshot import WINDOWS, made_up_home

PLANTED = "PLANTED-7f3a"


@pytest.fixture
def made(tmp_path, monkeypatch):
    return made_up_home(tmp_path, monkeypatch)


def read(*names):
    return read_state(names or ("harbor",), dict(os.environ))


def harbor():
    return read().projects[0]


def resolved(path):
    return PurePath(os.path.realpath(path))


# --- where devagent keeps it ------------------------------------------------------------------


def test_home_rule(made, tmp_path):
    env = dict(os.environ)
    assert devagent_home(env) == PurePath(made.devagent)
    assert devagent_home({**env, "DA_HOME": ""}) == PurePath(made.devagent)
    assert devagent_home({**env, "DA_HOME": str(tmp_path / "other")}) == PurePath(tmp_path / "other")
    assert devagent_home({**env, "DA_HOME": "other"}) is None


def test_the_config_names_the_folders(made):
    made.text["harbor"] = '[project.harbor]\nsource_dir = "' + "~" + '/src/harbor"\ndevdoc_dir = "../../plan/harbor"\n'
    made.write_config()
    state = read("quarry", "harbor", "quarry")
    assert [p.name for p in state.projects] == ["quarry", "harbor"]
    assert state.projects[1].planning == PurePath(made.planning("harbor"))
    assert state.projects[1].source == resolved(made.source("harbor"))
    assert all(p.not_read == () for p in state.projects) and state.other_folders == ()


def test_unnamed_projects_folders_are_known(made):
    made.text["quarry"] += f"worktree_root = {literal(made.home / 'trees')}\n"
    made.write_config()
    assert set(read().other_folders) == {
        resolved(made.source("quarry")), resolved(made.planning("quarry")), resolved(made.home / "trees")}
    assert resolved(made.worktrees("harbor")) in read("quarry").other_folders


# --- the state file -----------------------------------------------------------------------------


def test_no_state_file_yet_is_nothing_in_work(made):
    project = harbor()
    assert (project.active, project.parked, project.worktrees, project.dependencies) == (None, (), (), ())
    assert project.not_read == ()


def test_parked_and_displaced_are_both_parked(made):
    made.write_state("harbor", active="Issue-6", parked=["Issue-9", "Issue-5"], displaced=["Issue-7", "Issue-5"])
    project = harbor()
    assert project.active == "Issue-6" and project.parked == ("Issue-5", "Issue-7", "Issue-9")


@pytest.mark.parametrize("context, worktrees", [
    ({"Issue-6": {"worktree_path": "own"}}, {"own": "Issue-6"}),
    ({"Issue-6": {"worktree_path": ""}}, {}),
    ({"Issue-6": {"branch": "x"}}, {"top": "Issue-6"}),
    ({}, {"top": "Issue-6"}),
    ({"Issue-7": {"branch": "x"}}, {"top": "Issue-6"}),
    ({"Issue-7": {"worktree_path": "own"}}, {"own": "Issue-7", "top": "Issue-6"}),
    ({"Issue-7": {"spike_worktree_path": "spike"}}, {"spike": "Issue-7", "top": "Issue-6"}),
], ids=["context", "empty-context", "context-without-the-key", "no-context", "other-without-one", "other", "spike"])
def test_worktree_rule(made, context, worktrees):
    folders = {name: made.worktree("harbor", name) for name in ("own", "top", "spike")}
    context = {issue: {key: str(folders.get(value, value)) for key, value in keys.items()}
               for issue, keys in context.items()}
    made.write_state("harbor", active="Issue-6", worktree=str(folders["top"]), context=context)
    project = harbor()
    assert dict(project.worktrees) == {resolved(folders[name]): issue for name, issue in worktrees.items()}
    assert project.not_read == ()


@pytest.mark.parametrize("folder", ["source", "planning"])
def test_worktree_equal_to_a_project_folder_ties_nothing(made, folder):
    made.write_state("harbor", active="Issue-6", worktree=str(getattr(made, folder)("harbor")))
    assert harbor().worktrees == () and harbor().not_read == ()


@pytest.mark.skipif(not WINDOWS, reason="devagent's Git Bash spelling is Windows'")
def test_git_bash_paths(made):
    def bash(path):
        drive, rest = os.path.splitdrive(str(path))
        return "/" + drive[0].lower() + rest.replace("\\", "/")

    made.text["quarry"] = (f"[project.quarry]\nsource_dir = {literal(bash(made.source('quarry')))}\n"
                           f"devdoc_dir = {literal(bash(made.planning('quarry')))}\n")
    made.write_config()
    folder = made.worktree("harbor", "Issue-6")
    made.write_state("harbor", active="Issue-6", worktree=bash(folder))
    state = read()
    assert state.projects[0].worktrees == ((resolved(folder), "Issue-6"),) and state.projects[0].not_read == ()
    assert resolved(made.source("quarry")) in state.other_folders


# --- dependencies -------------------------------------------------------------------------------


def test_dependency_of_an_issue_not_started(made):
    made.write_depends("harbor", {"Issue-7": ["Issue-6", "quarry:Issue-3"], "Issue-8": []})
    assert harbor().dependencies == (Dependency("harbor", "Issue-7", ("Issue-6", "quarry:Issue-3")),)
    assert harbor().not_read == ()


# --- faults ---------------------------------------------------------------------------------------

CONFIG_MISSING = "devagent's config was not found"
CONFIG_UNREADABLE = "devagent's config cannot be read"
CONFIG_NOT_TOML = "devagent's config is not valid TOML"
HOME_RELATIVE = "DA_HOME is not an absolute path"
ENTRY = "the project's entry in devagent's config cannot be used"
UNREADABLE = "devagent's {} file cannot be read"
NOT_TOML = "devagent's {} file is not valid TOML"
BAD_ENTRY = "devagent's {} file has an entry Gantry cannot use"


def with_work(made):
    folder = made.worktree("harbor", "Issue-6")
    made.write_state("harbor", active="Issue-6", worktree=str(folder), parked=["Issue-5"])
    made.write_depends("harbor", {"Issue-7": ["Issue-6"]})
    return folder


@pytest.mark.parametrize("data, reason", [
    (None, CONFIG_MISSING), ("folder", CONFIG_UNREADABLE), (b"\xff", CONFIG_UNREADABLE),
    (b"[project", CONFIG_NOT_TOML), (b"#" * (1024 * 1024 + 1), CONFIG_UNREADABLE),
], ids=["missing", "folder", "not-utf8", "not-toml", "too-large"])
def test_config_faults(made, data, reason):
    with_work(made)
    made.config.unlink()
    if data == "folder":
        made.config.mkdir()
    elif data is not None:
        made.config.write_bytes(data)
    state = read("harbor", "quarry")
    assert [p.not_read for p in state.projects] == [(NotRead("state", reason, name),) for name in ("harbor", "quarry")]
    project = state.projects[0]
    assert (project.active, project.parked, project.worktrees, project.planning) == (None, (), (), None)
    assert [d.issue for d in project.dependencies] == ["Issue-7"]


def test_relative_devagent_home(made, monkeypatch):
    with_work(made)
    monkeypatch.setenv("DA_HOME", "devagent")
    assert harbor().not_read == (NotRead("state", HOME_RELATIVE, "harbor"),
                                 NotRead("dependencies", HOME_RELATIVE, "harbor"))


@pytest.mark.parametrize("entry, planning, source", [
    ("[project]\nharbor = 3\n", False, False),
    ("[project.harbor]\nsource_dir = {source}\n", False, True),
    ("[project.harbor]\ndevdoc_dir = {planning}\n", True, False),
    ("[project.harbor]\nsource_dir = {source}\ndevdoc_dir = 3\n", False, True),
    ("[project.harbor]\nsource_dir = \"\"\ndevdoc_dir = {planning}\n", True, False),
    ("[project.harbor]\nsource_dir = \"" + "~" + "nobody/x\"\ndevdoc_dir = {planning}\n", True, False),
    ("[project.harbor]\nsource_dir = \"a\\u0000b\"\ndevdoc_dir = {planning}\n", True, False),
], ids=["no-table", "no-planning", "no-source", "planning-number", "empty-source", "user-home", "nul"])
def test_project_entry_faults(made, entry, planning, source):
    with_work(made)
    text = entry.replace("{source}", literal(made.source("harbor")))
    made.config.write_bytes(text.replace("{planning}", literal(made.planning("harbor"))).encode("utf-8"))
    project = harbor()
    assert project.not_read == (NotRead("state", ENTRY, "harbor"),)
    assert (project.planning is not None, project.source is not None) == (planning, source)
    assert project.active == "Issue-6" and project.parked == ("Issue-5",) and len(project.dependencies) == 1


@pytest.mark.parametrize("file, part", [("state_file", "state"), ("depends_file", "dependencies")])
@pytest.mark.parametrize("data, reason", [
    ("folder", UNREADABLE), (b"\xff", UNREADABLE), (b"#" * (1024 * 1024 + 1), UNREADABLE), (b"[a", NOT_TOML),
], ids=["folder", "not-utf8", "too-large", "not-toml"])
def test_file_faults(made, file, part, data, reason):
    with_work(made)
    path = getattr(made, file)("harbor")
    path.unlink()
    path.mkdir() if data == "folder" else path.write_bytes(data)
    project = harbor()
    assert project.not_read == (NotRead(part, reason.format(part), "harbor"),)
    assert (project.active is None) == (part == "state") and (project.dependencies == ()) == (part == "dependencies")


@pytest.mark.parametrize("extra, tables", [
    ("", {"parked": "3"}),
    ("", {"parked": '{"Issue 9" = true, Issue-5 = true}'}),
    ("", {"displaced": "[]", "parked": "{Issue-5 = true}"}),
    ("", {"context": "3"}),
    ("", {"context": "{Issue-9 = 3}"}),
    ("", {"context": '{Issue-9 = {worktree_path = "trees/issue-9"}}'}),
    ("", {"context": "{Issue-9 = {worktree_path = 3}}"}),
    ("", {"context": '{"Issue 9" = {worktree_path = ""}}'}),
    ("active_issue", {}),
], ids=["parked-number", "parked-id", "displaced-list", "context-number", "context-entry", "worktree-relative",
        "worktree-number", "context-id", "active-number"])
def test_one_bad_state_entry_keeps_the_rest(made, extra, tables):
    folder = made.worktree("harbor", "Issue-6")
    active = "3" if extra else '"Issue-6"'
    tables = {"parked": "{Issue-5 = true}", **tables}
    text = f"active_issue = {active}\nworktree_path = {literal(folder)}\n"
    text += "".join(f"{key} = {value}\n" for key, value in tables.items())
    made.state_file("harbor").write_bytes(text.encode("utf-8"))
    project = harbor()
    assert project.not_read == (NotRead("state", BAD_ENTRY.format("state"), "harbor"),)
    assert project.active == (None if extra else "Issue-6")
    assert project.parked == (() if tables["parked"] == "3" else ("Issue-5",))
    assert project.worktrees == (() if extra else ((resolved(folder), "Issue-6"),))


@pytest.mark.parametrize("entry", [
    "Issue-9 = 3", "[Issue-9]\nother = 1", '[Issue-9]\ndepends_on = "Issue-6"', "[Issue-9]\ndepends_on = [3]",
    '[Issue-9]\ndepends_on = [""]', '["Issue 9"]\ndepends_on = ["Issue-6"]',
], ids=["number", "no-key", "string", "number-in-list", "empty-name", "id"])
def test_one_bad_dependency_keeps_the_rest(made, entry):
    made.depends_file("harbor").write_bytes((entry + '\n[Issue-7]\ndepends_on = ["Issue-6"]\n').encode("utf-8"))
    project = harbor()
    assert project.dependencies == (Dependency("harbor", "Issue-7", ("Issue-6",)),)
    assert project.not_read == (NotRead("dependencies", BAD_ENTRY.format("dependencies"), "harbor"),)


@pytest.mark.parametrize("failures, whole", [(2, True), (3, False)])
def test_a_refused_read_is_tried_three_times_on_windows(made, monkeypatch, failures, whole):
    with_work(made)
    real, tries = ds.read_utf8_confined, []

    def refused(roots, path, **kw):
        if str(path).endswith("harbor.toml"):
            tries.append(path)
            if len(tries) <= failures:
                return None, Unread("error", "Permission denied")
        return real(roots, path, **kw)

    monkeypatch.setattr(ds, "read_utf8_confined", refused)
    monkeypatch.setattr(ds, "RETRY_SECONDS", 0)
    monkeypatch.setattr(ds, "TRIES", 3)  # what it is on Windows
    assert harbor().not_read == (() if whole else (NotRead("state", UNREADABLE.format("state"), "harbor"),))
    assert len(tries) == 3


def test_tries_by_platform():
    assert ds.TRIES == (3 if WINDOWS else 1)


# --- what is opened, and what is said ---------------------------------------------------------------


@pytest.fixture
def opened(monkeypatch):
    """The files read, by name."""
    real, paths = ds.read_utf8_confined, []

    def reading(roots, path, **kw):
        paths.append(PurePath(path).name)
        return real(roots, path, **kw)

    monkeypatch.setattr(ds, "read_utf8_confined", reading)
    return paths


@pytest.mark.parametrize("name", ["ferry", "../harbor", "a/b", "", "har bor", "defaults"])
def test_unknown_name_opens_nothing_else(made, opened, name):
    with pytest.raises(UnknownProject) as caught:
        read("harbor", name)
    assert caught.value.name == name
    assert set(opened) <= {"config.toml"}


def test_unnamed_project_is_not_opened(made, opened):
    for name in made.PROJECTS:
        made.write_state(name, active="Issue-6")
        made.write_depends(name, {"Issue-7": ["Issue-6"]})
    state = read("harbor")
    assert opened == ["config.toml", "harbor.toml", "harbor.depends.toml"]
    assert not any("quarry" in str(root.path) for root in state.roots.roots)
    opened.clear()
    state = read("harbor", "quarry")  # the control
    assert {"quarry.toml", "quarry.depends.toml"} <= set(opened)
    assert any("quarry" in str(root.path) for root in state.roots.roots)


def test_no_root_for_a_source_folder_or_a_worktree(made):
    with_work(made)
    roots = read().roots.roots
    assert not any(root.writable for root in roots)
    assert {root.path for root in roots if root.kind == "directory"} == {resolved(made.planning("harbor"))}
    assert {root.path.name for root in roots if root.kind == "file"} == {
        "config.toml", "harbor.toml", "harbor.depends.toml"}


@pytest.mark.parametrize("file", ["config", "state", "depends"])
def test_reasons_hold_no_path_or_parser_text(made, file):
    path = made.config if file == "config" else getattr(made, f"{file}_file")("harbor")
    path.write_bytes(f"[{PLANTED}]\n[{PLANTED}]\n{PLANTED} = = 1\n".encode("ascii"))
    reasons = [entry.reason for entry in harbor().not_read]
    assert reasons and not any(PLANTED in reason or str(made.home) in reason for reason in reasons)
    assert set(reasons) <= set(ds.REASONS)


def test_a_linked_folder_is_known_by_its_target(made, tmp_path):
    link = tmp_path / "linked"
    link_dir(made.source("harbor"), link)
    made.text["harbor"] = (f"[project.harbor]\nsource_dir = {literal(link)}\n"
                           f"devdoc_dir = {literal(made.planning('harbor'))}\n")
    made.write_config()
    assert harbor().source == resolved(made.source("harbor"))


# --- devagent's own writers ---------------------------------------------------------------------------

WRITE = """
set -eu
for lib in paths io config state depends; do source "$1/scripts/lib/$lib.sh"; done
state_init harbor
state_set harbor active_issue Issue-6
state_issue_set_many harbor Issue-6 str worktree_path "$2/issue-6"
state_issue_set_many harbor Issue-8 str worktree_path "$2/issue-8" str spike_worktree_path "$2/spike-8"
state_issue_set_many harbor Issue-9 str worktree_path ""
state_add_parked harbor Issue-8
state_add_displaced harbor Issue-9
depends_add harbor Issue-7 Issue-6
depends_add harbor Issue-7 quarry:Issue-3
"""


@pytest.mark.parametrize("pin", ["floor", "latest"])
@pytest.mark.verifies("gantry:EI-1")
def test_state_formats_of_devagent(made, pin, tmp_path):
    tree = hd.require_devagent(pin=pin)
    env = {**writer_env(tmp_path), "HOME": str(made.home), "DA_HOME": str(made.devagent)}
    done = subprocess.run(["bash", "-c", WRITE, "write", str(tree), str(made.worktrees("harbor"))], env=env,
                          cwd=tmp_path, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    project = harbor()
    trees = resolved(made.worktrees("harbor"))
    assert project.active == "Issue-6" and project.parked == ("Issue-8", "Issue-9")
    assert set(project.worktrees) == {
        (trees / "issue-6", "Issue-6"), (trees / "issue-8", "Issue-8"), (trees / "spike-8", "Issue-8")}
    dependency, = project.dependencies
    assert (dependency.issue, sorted(dependency.depends_on)) == ("Issue-7", ["Issue-6", "quarry:Issue-3"])
    assert project.not_read == ()
