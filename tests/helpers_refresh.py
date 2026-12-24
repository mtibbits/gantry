"""The refresh job's fixtures, shared by tests/test_refresh.py (#35), tests/test_serve.py (#64)
and the live snapshot's tests (#279).

A plain module, not a test module; `stand_in` is a pytest fixture, so a test module
that uses it imports it by name.
"""

import sys
import textwrap
import time
from pathlib import Path

import pytest

from helpers_config import toml_commands, write_config


def script(folder, name, body):
    """A Python script `<name>.py` in folder, from dedented text."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.py"
    path.write_bytes(textwrap.dedent(body).encode("utf-8"))
    return path


# A grandchild that appends a byte to a file every 50 ms for at most 60 s.
BEAT = """
    import sys, time
    with open(sys.argv[1], "ab", buffering=0) as handle:
        for _ in range(1200):
            handle.write(b".")
            time.sleep(0.05)
"""
# A step that starts BEAT as its own child, then sleeps.
PARENT = """
    import subprocess, sys, time
    subprocess.Popen([sys.executable, sys.argv[1], sys.argv[2]])
    time.sleep(60)
"""


def heartbeat_step(tmp_path):
    """(argv, heartbeat file): a step whose grandchild beats until it is stopped."""
    beat = tmp_path / "beat"
    argv = [sys.executable, str(script(tmp_path, "parent", PARENT)), str(script(tmp_path, "beat", BEAT)), str(beat)]
    return argv, beat


def assert_heartbeat_stopped(beat):
    assert beat.exists() and beat.stat().st_size > 0
    size = beat.stat().st_size
    time.sleep(1)
    assert beat.stat().st_size == size


# The build's stand-in: `<mode> --output-dir <generation>`, run in [refresh] dir.
STAND_IN = """
    import os, shutil, sys, time
    mode, out = sys.argv[1], sys.argv[3]
    if mode == "sleep":
        time.sleep(60)
    os.makedirs(out, exist_ok=True)
    if os.path.exists("update.json"):
        shutil.copyfile("update.json", os.path.join(out, "update.json"))
    with open(os.path.join(out, "index.html"), "wb") as handle:
        handle.write(("index " + mode).encode("ascii"))
    print("build-token-" + mode, flush=True)
    if mode == "raise-after-index":
        raise RuntimeError("planted")
    markers = {"ok": b'{"build_version": 1, "exit": 0}\\n', "mismatch": b'{"build_version": 1, "exit": 0}\\n',
               "exit1": b'{"build_version": 1, "exit": 1}\\n', "exit2": b'{"build_version": 1, "exit": 2}\\n',
               "garbage": b"garbage"}
    if mode in markers:
        with open(os.path.join(out, "build.json"), "wb") as handle:
            handle.write(markers[mode])
    sys.exit({"ok": 0, "no-marker": 0, "mismatch": 1, "exit1": 1, "exit2": 2, "garbage": 0}[mode])
"""


@pytest.fixture
def stand_in(tmp_path):
    """stand_in(mode) -> the stand-in build command for that mode."""
    path = script(tmp_path / "helpers", "stand_in", STAND_IN)
    return lambda mode: [sys.executable, str(path), mode]


def installation(tmp_path, update=(), refresh_dir='"refresh"', tail=""):
    """A loaded config with a [refresh] table whose dir does not exist yet; `tail` follows it."""
    from gantry.config import load_config

    tail = f"\n[refresh]\ndir = {refresh_dir}\nupdate = {toml_commands(update)}\n" + tail
    return load_config(write_config(tmp_path / "inst", tail=tail))


def rdir(config):
    """The config's [refresh] dir as a concrete Path."""
    return Path(config.refresh.dir)


def live(config):
    """(the live generation's id, its folder)."""
    current = (rdir(config) / "current").read_bytes().decode("ascii")
    return current, rdir(config) / "generations" / current
