"""The gate helper's own failure paths: bounded in time, and it shows the child's output (#121).

Each test runs `gate_run` on a stub test module under `tmp_path`, so it needs
no Node and no network.
"""

import time

import pytest

import helpers_gate
from helpers_docs import markdown_text, section
from helpers_gate import gate_run
from test_samples import ROOT

MARKERS = ("gantry-gate-stdout-marker", "gantry-gate-stderr-marker")

PRINT_MARKERS = """
    with capsys.disabled():
        print("gantry-gate-stdout-marker", flush=True)
        print("gantry-gate-stderr-marker", file=sys.stderr, flush=True)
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


def test_gate_run_times_out_with_output(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers_gate, "GATE_TIMEOUT", 10, raising=False)
    module = stub_module(tmp_path, "hangs", "time.sleep(30)")
    start = time.monotonic()
    with pytest.raises(pytest.fail.Exception) as failed:
        gate_run(tmp_path, None, module=module)
    assert time.monotonic() - start < 25
    message = str(failed.value)
    assert "did not finish within 10 s" in message
    assert "exit code none (killed)" in message
    for marker in MARKERS:
        assert marker in message


def test_gate_timeout_is_stated():
    assert getattr(helpers_gate, "GATE_TIMEOUT", None) == 600
    text = " ".join(section(markdown_text(ROOT / "docs" / "page-safety.md"), "## Gate").split())
    assert "`GATE_TIMEOUT`" in text
    assert "600 seconds" in text
