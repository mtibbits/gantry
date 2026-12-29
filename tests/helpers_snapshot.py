"""The live snapshot writer's fixtures (#279), shared by tests/test_claude_sessions.py,
tests/test_claude_transcripts.py, tests/test_devagent_state.py, tests/test_snapshot_writer.py,
tests/test_snapshot_command.py and tests/test_snapshot_keeper.py.

A plain module, not a test module. Every name here is made up, and every path is built
under tmp_path.
"""

import os
import sys
import time
from datetime import datetime, timezone

from gantry.live_snapshot import READ, read_snapshot
from helpers_config import literal
from helpers_refresh import BEAT, script
from helpers_transcripts import write

WINDOWS = os.name == "nt"
CHECKLIST = b"# Issue\n\n- [x]  0. pull\n- [ ]  2. draft\n"


def claude_stand_in(folder, body):
    """An environment whose PATH is `folder` alone, holding a `claude` that runs the Python `body`."""
    path = script(folder, "stand_in", body)
    if WINDOWS:
        (folder / "claude.cmd").write_bytes(f'@"{sys.executable}" "{path}" %*\r\n'.encode("utf-8"))
    else:
        assert "'" not in sys.executable + str(path)
        launcher = folder / "claude"
        launcher.write_bytes(f"#!/bin/sh\nexec '{sys.executable}' '{path}' \"$@\"\n".encode("utf-8"))
        launcher.chmod(0o755)
    return path_only(folder)


def with_grandchild(tmp_path, after):
    """(environment, heartbeat file): a claude whose own child beats, and which then runs `after`.
    The child holds claude's standard output open."""
    beat = tmp_path / "beat"
    child = [sys.executable, str(script(tmp_path, "beat", BEAT)), str(beat)]
    return claude_stand_in(tmp_path / "bin", f"""
import os, subprocess, sys, time
subprocess.Popen({child!r}, stdout=sys.stdout)
while not (os.path.exists({str(beat)!r}) and os.path.getsize({str(beat)!r})):
    time.sleep(0.02)
{after}
"""), beat


def hung_claude(tmp_path):
    """(environment, heartbeat files): a claude that hangs and has a child of its own. The first file
    is the stand-in's own, the second its child's. Each beats for about a minute at most, so a test
    that fails leaves nothing behind for long."""
    own, child = tmp_path / "beat-claude", tmp_path / "beat-child"
    beat = str(script(tmp_path, "beat", BEAT))
    return claude_stand_in(tmp_path / "bin", f"""
import runpy, subprocess, sys
subprocess.Popen([sys.executable, {beat!r}, {str(child)!r}], stdout=sys.stdout)
sys.argv[1:] = [{str(own)!r}]
runpy.run_path({beat!r})
"""), (own, child)


def beating(beats) -> bool:
    """Whether each of the files has a beat."""
    return all(beat.exists() and beat.stat().st_size for beat in beats)


def until(true, seconds=30):
    """Wait for `true()`, and fail when it does not come within `seconds`."""
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


def wait_for_beats(beats):
    until(lambda: beating(beats))


def assert_beats_stop(beats, seconds=10):
    """One second goes by with no beat in any file, before `seconds` are over."""
    assert beating(beats)
    end, sizes, since = time.monotonic() + seconds, None, None
    while True:
        now, found = time.monotonic(), [beat.stat().st_size for beat in beats]
        if found != sizes:
            sizes, since = found, now
        elif now - since >= 1:
            return
        assert now < end, "still beating"
        time.sleep(0.02)


def path_only(*folders):
    """An environment that finds programs in `folders` only."""
    kept = {name: os.environ[name] for name in ("SYSTEMROOT", "COMSPEC") if name in os.environ}
    return {**kept, "PATH": os.pathsep.join(map(str, folders))}


def read_back(data, reference=None):
    """The snapshot in `data`, taken on `gannet`, as the format's own reader gives it at `reference`, or now."""
    result = read_snapshot(data, "gannet", reference or datetime.now(timezone.utc), sites=["harbor", "quarry"],
                           max_age_seconds=300)
    assert result.status == READ, result.reason
    return result.snapshot


# --- a made-up home folder ----------------------------------------------------------------


class MadeUpHome:
    """A home folder under tmp_path with devagent's folder in it, and two projects, `harbor` and `quarry`.

    Each has a source folder, a planning folder and a folder of worktrees, and nothing
    in work: a test adds that. `text` holds the config's own text for each project."""

    PROJECTS = ("harbor", "quarry")

    def __init__(self, tmp_path):
        self.home = tmp_path / "home"
        self.devagent = self.home / ".claude" / "devagent"
        (self.devagent / "state").mkdir(parents=True)
        self.text = {}
        for name in self.PROJECTS:
            for folder in (self.source(name), self.planning(name), self.worktrees(name)):
                folder.mkdir(parents=True)
            self.text[name] = (f"[project.{name}]\nsource_dir = {literal(self.source(name))}\n"
                               f"devdoc_dir = {literal(self.planning(name))}\n")
        self.write_config()

    def source(self, name):
        return self.home / "src" / name

    def planning(self, name):
        return self.home / "plan" / name

    def worktrees(self, name):
        return self.home / "src" / f"{name}-wt"

    def worktree(self, name, issue):
        """The issue's worktree, made; the caller records it."""
        folder = self.worktrees(name) / issue.lower()
        folder.mkdir(exist_ok=True)
        return folder

    @property
    def config(self):
        return self.devagent / "config.toml"

    def write_config(self):
        self.config.write_bytes(("[defaults]\n\n" + "\n".join(self.text.values())).encode("utf-8"))

    def state_file(self, name):
        return self.devagent / "state" / f"{name}.toml"

    def depends_file(self, name):
        return self.devagent / "state" / f"{name}.depends.toml"

    def write_state(self, name, *, active="", worktree="", parked=(), displaced=(), context=None):
        """The state file as devagent writes it. `context` maps an issue to its table's keys."""
        lines = [f"active_issue = {literal(active)}", f"worktree_path = {literal(worktree)}",
                 'spike_worktree_path = ""']
        for table, issues in (("parked", parked), ("displaced", displaced)):
            if issues:
                lines += [f"[{table}]", *(f"{issue} = true" for issue in issues)]
        for issue, keys in (context or {}).items():
            lines += [f"[context.{issue}]", *(f"{key} = {literal(value)}" for key, value in keys.items())]
        self.state_file(name).write_bytes(("\n".join(lines) + "\n").encode("utf-8"))

    def write_depends(self, name, depends):
        lines = [f"[{issue}]\ndepends_on = [{', '.join(map(literal, on))}]\n" for issue, on in depends.items()]
        self.depends_file(name).write_bytes("\n".join(lines).encode("utf-8"))

    def write_issue(self, name, issue, checklist=None, stuck=None):
        """The issue's planning folder, with the files given as bytes."""
        folder = self.planning(name) / issue
        folder.mkdir(exist_ok=True)
        for file, data in (("checklist.md", checklist), ("STUCK", stuck)):
            if data is not None:
                (folder / file).write_bytes(data)
        return folder

    def transcript(self, session_id, *records, folder="-made-up-folder", tail=b""):
        """The session's transcript, in Claude Code's own folder."""
        return write(self.home / ".claude" / "projects" / folder / f"{session_id}.jsonl", *records, tail=tail)


def made_up_home(tmp_path, monkeypatch) -> MadeUpHome:
    """A MadeUpHome that this process and its children take for the home folder."""
    made = MadeUpHome(tmp_path)
    monkeypatch.setenv("HOME", str(made.home))
    monkeypatch.setenv("USERPROFILE", str(made.home))
    monkeypatch.delenv("DA_HOME", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    return made
