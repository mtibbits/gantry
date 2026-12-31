"""One issue held on a question by a devagent release's own scripts (#284), for tests/test_question_contract.py.
`run` and `stop_part_way` also serve tests/test_command_contract.py.

A plain module, like helpers_devagent. Everything is written under the caller's tmp_path: a devagent home,
a planning folder with the one issue, and the question file. The scripts get only PATH, HOME, DA_HOME, TZ
and LC_ALL, so no setting of the host reaches them.
"""

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

from devagent_record_fixtures import writer_env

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


def run(tree, home, script, *args, env=(), cwd=None):
    """`env` adds to the few variables a script gets, or replaces one; `cwd` is its working folder, else `home`."""
    env = {**writer_env(home), "DA_HOME": str(home), **dict(env)}
    return subprocess.run(["bash", str(tree / "scripts" / script), *map(str, args)], env=env, cwd=cwd or home,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=120)


def with_test_tag(tree, tmp_path) -> Path:
    """A copy of `tree` whose question library also registers the release's own test-only tag, `probe`: the
    floor registers no tag, so its hold.sh refuses every tagged option. hold.sh itself is not changed."""
    copy = tmp_path / "devagent-with-tag"
    shutil.copytree(tree, copy, ignore=shutil.ignore_patterns(".git", "tests"))
    library = copy / "scripts" / "lib" / "question-actions.sh"
    tag = (tree / "tests" / "fixtures" / "hold" / "test-tag.sh").read_bytes()
    library.write_bytes(library.read_bytes() + b"\n" + tag)
    return copy


def stop_part_way(issue_dir, answer):
    """Runs `answer`, a call of answer.sh for the held issue in `issue_dir`. It writes `## Answer` into STUCK, then
    moves the file, and a folder that it cannot write to stops it in between."""
    if os.geteuid() == 0:
        pytest.skip("root writes to a read-only folder")
    (issue_dir / "questions").mkdir(exist_ok=True)
    issue_dir.chmod(0o555)
    try:
        stopped = answer()
    finally:
        issue_dir.chmod(0o755)
    assert stopped.returncode == 5 and (issue_dir / "STUCK").exists(), stopped.stderr


def held_issue(tree, tmp_path, *, project="orchard", issue="Issue-5", step="draft", reason=REASON, question=QUESTION,
               tag=None) -> Held:
    """`issue` with a fresh checklist, `pull` marked done, then hold.sh run at `step`. `question` is the
    whole question file; `tag` ("name: value") goes on its recommended option. The caller checks `Held.done`."""
    home = tmp_path / "devagent-home"
    issue_dir = home / "plan" / project / issue
    issue_dir.mkdir(parents=True)
    (home / "home").mkdir()
    (home / "config.toml").write_text(f'[project.{project}]\ndevdoc_dir = "{issue_dir.parent.as_posix()}"\n',
                                      encoding="utf-8")
    asked = tmp_path / "question.md"
    asked.write_bytes(question.replace(TAG, "" if tag is None else f"[{tag}] ").encode("utf-8"))
    for script, args in [("checklist-init.sh", (issue_dir,)),
                         ("checklist-mark.sh", ("--by-name", issue_dir, "pull", "x"))]:
        got = run(tree, home, script, *args)
        assert got.returncode == 0, got.stderr
    return Held(tree, home, issue_dir, run(tree, home, "hold.sh", project, issue, "--step", step, "--reason", reason,
                                           "--question-file", asked, "--no-ask"))
