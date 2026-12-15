"""The Node gate's end-to-end run, shared by the test modules that check it (#53, #9).

A plain module, not a test module, so no test module imports another's gate
helper; it resolves like helpers_config (see sample_roles's import contract).
"""

import os
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

from test_samples import ROOT

GATE_TIMEOUT = 600  # seconds one gated child pytest run may take (#121)
GATE_TAIL = 2000  # characters of each child stream a failure shows


def _text(stream):
    return (stream or b"").decode("utf-8", errors="replace")


def _fail(what, code, out, err):
    pytest.fail(f"gate_run: {what}; exit code {code}\n"
                f"--- child stdout, last {GATE_TAIL} characters ---\n{_text(out)[-GATE_TAIL:]}\n"
                f"--- child stderr, last {GATE_TAIL} characters ---\n{_text(err)[-GATE_TAIL:]}", pytrace=False)


def _run(command, env, stem):
    """(exit code or None if killed at GATE_TIMEOUT, stdout, stderr), bounded on every platform.

    The child writes to the files `stem`.stdout and `stem`.stderr, not to pipes:
    nothing has to be drained after the kill, so a descendant that outlives the
    child cannot hold the wait open, and a killed child's output is kept.
    """
    out_path, err_path = stem.with_suffix(".stdout"), stem.with_suffix(".stderr")
    with open(out_path, "wb") as out, open(err_path, "wb") as err:
        proc = subprocess.Popen(command, cwd=ROOT, env=env, stdout=out, stderr=err)
        try:
            code = proc.wait(timeout=GATE_TIMEOUT)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            code = None
    return code, out_path.read_bytes(), err_path.read_bytes()


def gate_run(tmp_path, ci, module="tests/test_page_checkers.py"):
    """Run `module` (one, or a list), minus its end_to_end tests, with an empty
    PATH (no node, no git): (exit code, junit cases)."""
    modules = [module] if isinstance(module, str) else list(module)
    empty = tmp_path / "empty"
    empty.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_ADDOPTS", "CI")}
    env["PATH"] = str(empty)
    if ci is not None:
        env["CI"] = ci
    xml = tmp_path / f"gate-{ci}.xml"
    command = [sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", "-k", "not end_to_end",
               "--junitxml", str(xml), *modules]
    code, out, err = _run(command, env, tmp_path / f"gate-{ci}")
    named = ", ".join(modules)
    if code is None:
        _fail(f"the child pytest of {named} did not finish within {GATE_TIMEOUT} s", "none (killed)", out, err)
    try:
        root = ET.parse(xml).getroot()
    except (FileNotFoundError, ET.ParseError) as error:
        _fail(f"the child pytest of {named} wrote no readable junit file {xml} ({type(error).__name__})",
              code, out, err)
    cases = []
    for case in root.iter("testcase"):
        outcome = next(((c.tag, c.get("message") or "") for c in case if c.tag in ("skipped", "failure", "error")),
                       ("passed", ""))
        cases.append(outcome)
    return code, cases
