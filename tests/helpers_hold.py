"""One issue held on a question by a devagent release's own scripts (#284), for tests/test_question_contract.py.

A plain module, like helpers_devagent. Everything is written under the caller's tmp_path: a devagent home,
a planning folder with the one issue, and the question file. The scripts get only PATH, HOME, DA_HOME, TZ
and LC_ALL, so no setting of the host reaches them.
"""

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

REASON = "Two berths fit the plan."
TAG = "{tag}"  # where QUESTION takes an option tag, with its trailing blank
QUESTION = """## Question

Which berth takes the relief crane?

## Impediment

The north quay plan names two berths.

## Options

- `east` (recommended) {tag}Berth the crane on the east quay.
- `west` Berth it on the west quay.

## Evidence

The tide table allows either.
"""


@dataclass(frozen=True)
class Held:
    tree: Path  # the devagent tree whose scripts ran
    home: Path  # DA_HOME
    issue_dir: Path
    done: subprocess.CompletedProcess  # hold.sh's run

    @property
    def stuck(self) -> Path:
        return self.issue_dir / "STUCK"

    def run(self, script, *args):
        return run(self.tree, self.home, script, *args)


def run(tree, home, script, *args):
    env = {"PATH": os.environ["PATH"], "HOME": str(home / "home"), "DA_HOME": str(home), "TZ": "UTC",
           "LC_ALL": "C.UTF-8"}
    return subprocess.run(["bash", str(tree / "scripts" / script), *map(str, args)], env=env, cwd=home,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=120)


def with_test_tag(tree, tmp_path) -> Path:
    """A copy of `tree` whose question library also registers the release's own test-only tag, `probe`: the
    floor registers no tag, so its hold.sh refuses every tagged option. hold.sh itself is not changed."""
    copy = tmp_path / "devagent-with-tag"
    shutil.copytree(tree, copy, ignore=shutil.ignore_patterns(".git"))
    library = copy / "scripts" / "lib" / "question-actions.sh"
    tag = (tree / "tests" / "fixtures" / "hold" / "test-tag.sh").read_bytes()
    library.write_bytes(library.read_bytes() + b"\n" + tag)
    return copy


def held_issue(tree, tmp_path, *, project="orchard", issue="Issue-5", step="draft", done=("pull",), reason=REASON,
               question=QUESTION, tag=None) -> Held:
    """`issue` with a fresh checklist, the steps `done` marked `x`, then hold.sh run at `step`. `question` is
    the whole question file; `tag` ("name: value") goes on its recommended option. The caller checks `done`."""
    home = tmp_path / "devagent-home"
    issue_dir = home / "plan" / project / issue
    issue_dir.mkdir(parents=True)
    (home / "home").mkdir()
    (home / "config.toml").write_text(f'[project.{project}]\ndevdoc_dir = "plan/{project}"\n'
                                      .replace('"plan/', f'"{home.as_posix()}/plan/'), encoding="utf-8")
    asked = tmp_path / "question.md"
    asked.write_bytes(question.replace(TAG, "" if tag is None else f"[{tag}] ").encode("utf-8"))
    for script, args in [("checklist-init.sh", (issue_dir,)),
                         *(("checklist-mark.sh", ("--by-name", issue_dir, name, "x")) for name in done)]:
        got = run(tree, home, script, *args)
        assert got.returncode == 0, got.stderr
    return Held(tree, home, issue_dir, run(tree, home, "hold.sh", project, issue, "--step", step, "--reason", reason,
                                           "--question-file", asked, "--no-ask"))
