"""The gate helper's own failure paths: bounded in time, and it shows the child's output (#121).

The tests run `gate_run` on a stub test module, or `_run` on a short Python
child, under `tmp_path`, so they need no Node and no network.
"""

import os
import re
import signal
import sys
import time

import pytest

import helpers_gate
from helpers_docs import markdown_text, section
from helpers_gate import gate_run
from test_samples import ROOT

MARKERS = ("gantry-gate-stdout-marker", "gantry-gate-stderr-marker")

PRINT_MARKERS = f"""
    with capsys.disabled():
        print("{MARKERS[0]}", flush=True)
        print("{MARKERS[1]}", file=sys.stderr, flush=True)
"""


def stub_module(tmp_path, name, body):
    """Write a one-test child module whose test prints both markers, then runs `body`."""
    child = tmp_path / "child"
    child.mkdir()
    path = child / f"test_{name}.py"
    path.write_text(f"import os, sys, time\n\n\ndef test_{name}(capsys):{PRINT_MARKERS}    {body}\n",
                    encoding="utf-8")
    return str(path)


def test_gate_run_shows_output_without_junit(tmp_path):
    module = stub_module(tmp_path, "dies", "os._exit(3)")
    with pytest.raises(pytest.fail.Exception) as failed:
        gate_run(tmp_path, None, module=module)
    message = str(failed.value)
    assert "wrote no readable junit file" in message
    assert "exit code 3" in message
    for marker in MARKERS:
        assert marker in message


# Seconds a stub child gets before _run kills it: room for a Python start on a loaded runner.
STUB_TIMEOUT = 5


def test_run_kills_at_timeout_and_keeps_output(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers_gate, "GATE_TIMEOUT", STUB_TIMEOUT)
    child = (f"import sys, time; print({MARKERS[0]!r}, flush=True); "
             f"print({MARKERS[1]!r}, file=sys.stderr, flush=True); time.sleep(60)")
    start = time.monotonic()
    code, out, err = helpers_gate._run([sys.executable, "-c", child], None, tmp_path / "run")
    assert time.monotonic() - start < STUB_TIMEOUT + 10
    assert code is None
    assert MARKERS[0] in out.decode()
    assert MARKERS[1] in err.decode()


def test_run_is_bounded_when_a_grandchild_outlives_the_child(tmp_path, monkeypatch):
    # The grandchild inherits the child's stdout and stderr and outlives the kill.
    monkeypatch.setattr(helpers_gate, "GATE_TIMEOUT", STUB_TIMEOUT)
    grandchild = "import time; time.sleep(30)"
    child = (f"import subprocess, sys, time; g = subprocess.Popen([sys.executable, '-c', {grandchild!r}]); "
             f"print('grandchild', g.pid, flush=True); print({MARKERS[1]!r}, file=sys.stderr, flush=True); "
             "time.sleep(60)")
    start = time.monotonic()
    code, out, err = helpers_gate._run([sys.executable, "-c", child], None, tmp_path / "run")
    elapsed = time.monotonic() - start
    found = re.search(rb"grandchild (\d+)", out)
    try:
        assert elapsed < STUB_TIMEOUT + 10
        assert code is None
        assert found, out
        assert MARKERS[1] in err.decode()
    finally:
        if found:
            try:
                os.kill(int(found.group(1)), signal.SIGTERM)
            except OSError:
                pass


def test_gate_run_times_out_with_output(tmp_path, monkeypatch):
    killed = (None, MARKERS[0].encode(), MARKERS[1].encode())
    monkeypatch.setattr(helpers_gate, "_run", lambda command, env, stem: killed)
    with pytest.raises(pytest.fail.Exception) as failed:
        gate_run(tmp_path, None, module="tests/test_never_run.py")
    message = str(failed.value)
    assert f"did not finish within {helpers_gate.GATE_TIMEOUT} s" in message
    assert "exit code none (killed)" in message
    for marker in MARKERS:
        assert marker in message


def test_gate_timeout_is_stated():
    assert helpers_gate.GATE_TIMEOUT == 600
    text = " ".join(section(markdown_text(ROOT / "docs" / "page-safety.md"), "## Gate").split())
    assert "`GATE_TIMEOUT`" in text
    assert "600 seconds" in text
