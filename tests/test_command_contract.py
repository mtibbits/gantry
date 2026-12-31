"""The commands Gantry shows (#361) against the scripts of the devagent release in tests/devagent-latest.pin.

Each command is the text gantry.devagent_commands builds, run in a made-up devagent home where two issues are in
progress. It must act on the issue it is for and leave the folders of the others as they were. `/devagent:next`
is a skill, whose body runs scripts/next.sh; every other command runs the script of its own name. `/clear` and
`claude` are Claude Code's own and are not run. helpers_devagent says when these tests skip and when they fail.
"""

import os
import shlex
import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest

import helpers_devagent as hd
import helpers_hold as hh
from gantry.devagent_commands import FORMS, command
from gantry.devagent_records import read_checklist
from helpers_config import written_bytes
from helpers_history import make_repo

pytestmark = pytest.mark.verifies("gantry:EI-4")

PROJECT = "orchard"
# Two projects, so that neither is taken for being the only one.
CONFIG = """[project.quay]
devdoc_dir = "{home}/plan/quay"

[project.orchard]
devdoc_dir = "{home}/plan/orchard"
source_dir = "{home}/src"

[project.orchard.issue_source]
backend = "github"
repo = "example/orchard"
dir_prefix = "Issue-"

[project.orchard.issue_source_fork]
backend = "github"
repo = "someone/orchard"
dir_prefix = "Issue-Fork-"
"""
# `gh issue view <number> --repo <repository> --json ...`, the one call that a pull makes.
GH = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$GH_LOG"
[ "$1 $2" = "issue view" ] || exit 1
printf '{"number": %s, "title": "Prune row %s", "state": "OPEN", "author": {"login": "ada"}, "labels": [],' "$3" "$3"
printf ' "url": "https://github.com/example/orchard/issues/%s", "createdAt": "2026-01-01T00:00:00Z",' "$3"
printf ' "body": "One row.", "comments": []}\\n'
"""


def script_of(text):
    """(the script that a devagent command runs, its arguments)"""
    name, *args = shlex.split(text)
    assert name.startswith("/devagent:"), text
    return name.removeprefix("/devagent:") + ".sh", args


def opened_for(issue):
    """The variables of the line that opens a session for `issue`."""
    line, part = command("open", project=PROJECT, issue=issue)
    assert part is None
    *variables, program = shlex.split(line)
    assert program == "claude"
    return dict(variable.split("=", 1) for variable in variables)


@dataclass(frozen=True)
class Home:
    tree: Path  # the release
    path: Path  # DA_HOME

    @property
    def plan(self) -> Path:
        return self.path / "plan" / PROJECT

    @property
    def gh_calls(self) -> list[str]:
        return (self.path / "gh.log").read_text(encoding="utf-8").splitlines()

    def script(self, name, *args, session=None):
        """devagent's script, run in a session opened for the issue `session`, or in one with no variable set."""
        env = {"PATH": f"{self.path / 'bin'}{os.pathsep}{os.environ['PATH']}", "GH_LOG": str(self.path / "gh.log"),
               **({} if session is None else opened_for(session))}
        return hh.run(self.tree, self.path, name, *args, env=env, cwd=self.path / "src")

    def done(self, name, *args, session=None):
        got = self.script(name, *args, session=session)
        assert got.returncode == 0, (name, args, got.stderr)
        return got

    def show(self, form, session, **parts):
        """(what the command printed, the issue folders it changed). It must be accepted."""
        text, refused = command(form, project=PROJECT, **parts)
        assert refused is None
        name, args = script_of(text)
        # What the operator types is the slash command, which is a file of its own beside the script.
        typed = name.removesuffix(".sh")
        assert any((self.tree / path).is_file() for path in (f"commands/{typed}.md", f"skills/{typed}/SKILL.md")), text
        before = self.folders()
        got = self.done(name, *args, session=session)
        after = self.folders()
        return got.stdout, {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)}

    def folders(self) -> dict[str, dict[str, bytes]]:
        return {folder.name: written_bytes(folder) for folder in self.plan.iterdir() if folder.is_dir()}

    def glyph(self, issue, step) -> str:
        """The glyph of the step in the issue's checklist."""
        checklist = read_checklist((self.plan / issue / "checklist.md").read_text(encoding="utf-8"))
        (row,) = [row for row in checklist.steps if row.name == step]
        return row.glyph

    def hold(self, issue):
        asked = self.path / "question.md"
        asked.write_text(hh.QUESTION.replace(hh.TAG, ""), encoding="utf-8")
        self.done("hold.sh", PROJECT, issue, "--step", "draft", "--reason", hh.REASON, "--question-file", asked,
                  "--no-ask", session=issue)


@pytest.fixture(scope="module")
def made(tmp_path_factory) -> tuple[Home, Path]:
    """(the home, a copy of its folder as it was made). Issue-5 and Issue-6 are in progress, Issue-6 the one that
    every session with no variable is on, and Issue-8 is parked. devagent's own scripts write every folder and state
    file."""
    tree = hd.require_devagent(pin="latest")
    path = tmp_path_factory.mktemp("commands") / "devagent-home"
    for folder in ("home", "bin", "plan/quay", f"plan/{PROJECT}"):
        (path / folder).mkdir(parents=True)
    (path / "config.toml").write_text(CONFIG.format(home=path.as_posix()), encoding="utf-8")
    (path / "bin" / "gh").write_text(GH, encoding="utf-8")
    (path / "bin" / "gh").chmod(0o755)
    make_repo(path / "src")
    made = Home(tree, path)
    made.done("pull.sh", PROJECT, "5", session="Issue-5")
    made.done("pull.sh", PROJECT, "8", session="Issue-8")
    made.done("park.sh", PROJECT, "Issue-8")
    made.done("pull.sh", PROJECT, "6")
    return made, Path(shutil.copytree(path, path.with_name("as-made"), symlinks=True))


@pytest.fixture
def home(made) -> Home:
    """The home as it was made, at its own path, since its files name that path."""
    home, as_made = made
    shutil.rmtree(home.path)
    shutil.copytree(as_made, home.path, symlinks=True)
    return home


# --- each form acts on its own issue ----------------------------------------------------------------------


@pytest.mark.parametrize(("form", "issue", "repo"), [
    ("pull_origin", "Issue-9", "example/orchard"),
    ("pull_fork", "Issue-Fork-9", "someone/orchard"),
])
def test_starting_an_issue(home, form, issue, repo):
    _, changed = home.show(form, issue, issue=issue)
    assert changed == {issue}
    assert home.gh_calls[-1].startswith(f"issue view 9 --repo {repo} ")
    assert home.glyph(issue, "pull") == "x"


def test_resuming_a_parked_issue(home):
    assert home.glyph("Issue-8", "draft") == "P"
    _, changed = home.show("resume", "Issue-8", issue="Issue-8")
    assert changed == {"Issue-8"} and home.glyph("Issue-8", "draft") == "~"


def test_going_on_with_one(home):
    printed, changed = home.show("next", "Issue-5")
    assert f"dispatch: {PROJECT}/Issue-5 " in printed and changed <= {"Issue-5"}


def test_the_merge_step_acts_on_its_issue(home):
    for issue in ("Issue-5", "Issue-6"):
        home.done("checklist-mark.sh", "--by-name", home.plan / issue, "ship", "x")
    _, changed = home.show("mergemr", "Issue-6", issue="Issue-5")
    assert changed == {"Issue-5"}
    assert (home.glyph("Issue-5", "mergemr"), home.glyph("Issue-6", "mergemr")) == ("?", " ")


def test_an_answer_acts_on_its_issue(home):
    for issue in ("Issue-5", "Issue-6"):
        home.hold(issue)
    _, changed = home.show("answer", "Issue-6", issue="Issue-5", number="01", option="west")
    assert changed == {"Issue-5"}
    assert not (home.plan / "Issue-5" / "STUCK").exists() and (home.plan / "Issue-6" / "STUCK").exists()


def test_finishing_an_answer_acts_on_its_issue(home):
    for issue in ("Issue-5", "Issue-6"):
        home.hold(issue)
    folder = home.plan / "Issue-5"
    hh.stop_part_way(folder, lambda: home.script("answer.sh", PROJECT, "Issue-5", "01", "west", session="Issue-6"))
    _, changed = home.show("finish", "Issue-6", issue="Issue-5", number="01")
    assert changed == {"Issue-5"}
    assert not (folder / "STUCK").exists() and (home.plan / "Issue-6" / "STUCK").exists()


@pytest.mark.parametrize(("session", "issue"), [("Issue-5", "Issue-5"), (None, "Issue-6")], ids=["opened", "shared"])
def test_where_names_the_issue_next_takes(home, session, issue):
    printed, changed = home.show("where", session)
    assert changed == set()
    assert f"Active issue: {issue}" in printed.splitlines()
    assert f"dispatch: {PROJECT}/{issue} " in home.show("next", session)[0]


def test_both_variables_are_read(home):
    """`next` with no project, which no command Gantry shows leaves out: only the variables say what it goes on with."""
    assert f"dispatch: {PROJECT}/Issue-5 " in home.done("next.sh", "--auto", session="Issue-5").stdout
    unset = home.script("next.sh", "--auto")
    assert unset.returncode == 1 and "dispatch: " not in unset.stdout


def test_every_devagent_form_is_run_here():
    """A form that is added without a test above fails here."""
    source = Path(__file__).read_text(encoding="utf-8")
    run = {form for form in FORMS if f'home.show("{form}"' in source or f'\n    ("{form}", "' in source}
    assert run == set(FORMS) - {"clear", "open"}
