"""tools/suite_results.py's exit codes, refusals and publish rule (#245).

Every run is in a made-up repository under tmp_path, with a byte copy of the
tool and a one-test suite. Nothing here runs Gantry's own suite or touches the
real out/test-results, so this file can run under xdist and inside the results
command itself, which holds the real lock while it does.
"""

import ast
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from types import SimpleNamespace

import pytest

import suite_results as tool
from helpers_docs import markdown_text
from helpers_history import commit, git, make_repo, require_git, write
from test_pages_workflow import _get, _index, _run_holds, _steps, read_workflow
from test_samples import ROOT

TOOL = ROOT / "tools" / "suite_results.py"
OLD = b"<old/>\n"
JSDOM = "1.2.3"
LATEST = "9.9.9"
WAIT = 120  # seconds; a limit for a hung child, never a measure
PASSES = "def test_tiny():\n    pass\n"
PROBE = '''
import os
from pathlib import Path

def test_tiny():
    out = Path("out/test-results")
    names = sorted(p.name for p in out.iterdir())
    Path("ran.txt").write_text("\\n".join([(out / ".lock").read_text().strip(), str(os.getppid()),
                               (out / "pytest.xml").read_text().strip(), *names]))
    assert RESULT
'''
SLEEPS = '''
import time
from pathlib import Path

def test_tiny():
    Path("started").write_text("x")
    time.sleep(10)
    Path("finished").write_text("x")
'''


@pytest.fixture
def mini(tmp_path, monkeypatch):
    """A made-up repository that lacks no gate, with an old results file; the imported tool's ROOT is it."""
    require_git()
    repo = make_repo(tmp_path / "repo")
    floor = make_repo(tmp_path / "floor")
    commit(floor, "README.md", "a stand-in checkout\n", "2026-01-01")
    head = git(floor, "rev-parse", "HEAD").strip()
    write(repo, "tools/suite_results.py", TOOL.read_bytes())
    write(repo, "pytest.ini", "[pytest]\ntestpaths = tests\n")
    write(repo, "tests/test_tiny.py", PASSES)
    write(repo, "tests/page_script/package.json", json.dumps({"dependencies": {"jsdom": JSDOM}}))
    write(repo, "tests/page_script/node_modules/jsdom/package.json", json.dumps({"version": JSDOM}))
    write(repo, tool.PROVENANCE.as_posix(), json.dumps({"devagent_commit": head}))
    write(repo, tool.LATEST_PIN.as_posix(), f"devagent--v{LATEST}\n")
    write(repo, tool.STABLE.as_posix(), OLD)
    latest = tmp_path / "latest"
    write(latest, ".claude-plugin/plugin.json", json.dumps({"version": LATEST}))
    stubs = tmp_path / "stubs"
    for name in ("node", "gantry"):
        write(stubs, name + (".cmd" if os.name == "nt" else ""), "")
        if os.name != "nt":
            (stubs / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GANTRY_DEVAGENT_DIR", str(floor))
    monkeypatch.setenv("GANTRY_DEVAGENT_LATEST_DIR", str(latest))
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    monkeypatch.setattr(tool, "ROOT", repo)
    monkeypatch.setattr(sys, "argv", ["suite_results.py"])
    return repo


def spawn(repo, *args):
    return subprocess.Popen([sys.executable, "tools/suite_results.py", *args], cwd=repo, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def ended(repo, *args):
    child = spawn(repo, *args)
    try:
        out, err = child.communicate(timeout=WAIT)
    finally:
        child.kill()
    return child.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def results(repo):
    return sorted(p.name for p in (repo / tool.RESULTS).iterdir())


def untouched(repo):
    """Nothing published, and no temp file or lock left."""
    assert results(repo) == ["pytest.xml"]
    assert (repo / tool.STABLE).read_bytes() == OLD


@pytest.mark.parametrize("passes, code", [(True, 0), (False, 1)], ids=["pass", "fail"])
def test_published(mini, passes, code):
    write(mini, "tests/test_tiny.py", PROBE.replace("RESULT", str(passes)))
    write(mini, "out/test-results/pytest.xml.1.partial", "left by a killed run\n")
    rc, out, err = ended(mini)
    assert rc == code, out + err
    assert out.splitlines()[-1] == f"suite_results: wrote out/test-results/pytest.xml (pytest exited {code})"
    lock, parent, stable, *names = (mini / "ran.txt").read_text().split("\n")
    assert lock.isdigit() and stable == OLD.decode().strip()
    if os.name != "nt":  # a Windows venv's python.exe starts a second process, so the pids differ
        assert lock == parent
    assert names == [".lock", "pytest.xml"]
    assert results(mini) == ["pytest.xml"]
    (suite,) = ET.parse(mini / tool.STABLE).getroot().iter("testsuite")
    assert (suite.get("tests"), suite.get("failures")) == ("1", str(code))


NO_FILE = "import os\n\ndef pytest_sessionstart():\n    os._exit(0)\n"


@pytest.mark.parametrize("rel, text, line", [
    ("tests/test_tiny.py", "def broken(:\n", "pytest exited 2; "),
    ("tests/conftest.py", "def broken(:\n", "pytest exited 4; "),
    ("tests/test_tiny.py", "", "pytest exited 5; "),
    ("tests/conftest.py", NO_FILE, "pytest exited 0 but wrote no results file; "),
], ids=["collection-error", "usage", "no-tests", "no-file"])
def test_not_published(mini, rel, text, line):
    write(mini, rel, text)
    rc, out, err = ended(mini)
    assert (rc, err.splitlines()[-1]) == (7, f"suite_results: {line}out/test-results/pytest.xml was not written"), out
    untouched(mini)


@pytest.fixture
def no_run(mini, monkeypatch):
    monkeypatch.setattr(tool, "run_pytest", lambda partial: pytest.fail("pytest was started"))
    return mini


def test_mini_lacks_no_gate(mini):
    assert tool.missing_gates() == []


@pytest.mark.parametrize("args", [("-k", "x"), ("tests/test_tiny.py",)], ids=["option", "file"])
def test_argument(mini, args):
    rc, out, err = ended(mini, *args)
    assert (rc, out, err.replace("\r\n", "\n")) == (4, "", tool.USAGE + "\n")
    untouched(mini)


def test_addopts(no_run, monkeypatch, capsys):
    monkeypatch.setenv("PYTEST_ADDOPTS", "-n 0")
    assert tool.main() == 4
    assert capsys.readouterr().err.startswith("suite_results: PYTEST_ADDOPTS is set; ")
    untouched(no_run)


def without(name):
    """No program of this name. Taking the stand-in off PATH would only expose the host's own."""
    def plant(repo, monkeypatch):
        real = shutil.which
        monkeypatch.setattr(tool, "shutil", SimpleNamespace(which=lambda p: None if p == name else real(p) or p))
    return plant


def no_xdist(repo, monkeypatch):
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *rest: None if name == "xdist" else real(name, *rest))


def moved(repo, monkeypatch):
    commit(repo.parent / "floor", "README.md", "moved on\n", "2026-01-02")


def inside(repo, monkeypatch):
    (repo.parent / "floor" / "sub").mkdir()
    monkeypatch.setenv("GANTRY_DEVAGENT_DIR", str(repo.parent / "floor" / "sub"))


def nested(repo, monkeypatch):
    """The repository root is a folder inside a work tree, not its top."""
    (repo / ".git").rename(repo.parent / ".git")


GATES = {
    "node": (without("node"), "node on PATH"),
    "jsdom": (lambda repo, mp: write(repo, "tests/page_script/node_modules/jsdom/package.json", '{"version": "1.2.4"}'),
              "jsdom 1.2.3 in tests/page_script/node_modules"),
    "no-node-modules": (lambda repo, mp: shutil.rmtree(repo / "tests/page_script/node_modules"), "jsdom 1.2.3 in "),
    "gantry": (without("gantry"), "the gantry console script on PATH"),
    "git": (without("git"), "git on PATH"),
    "work-tree": (nested, "a git work tree at the repository root"),
    "devagent-unset": (lambda repo, mp: mp.delenv("GANTRY_DEVAGENT_DIR"), "GANTRY_DEVAGENT_DIR (a devagent checkout"),
    "devagent-inside": (inside, "GANTRY_DEVAGENT_DIR is not the top of a git checkout"),
    "devagent-moved": (moved, "GANTRY_DEVAGENT_DIR at "),
    "latest": (lambda repo, mp: mp.delenv("GANTRY_DEVAGENT_LATEST_DIR"), "GANTRY_DEVAGENT_LATEST_DIR (a devagent"),
    "xdist": (no_xdist, "pytest-xdist (pip install"),
}
if os.name != "nt":
    GATES["bash"] = (without("bash"), "bash on PATH")


@pytest.mark.parametrize("gate", sorted(GATES))
def test_gate(no_run, monkeypatch, capsys, gate):
    plant, names = GATES[gate]
    plant(no_run, monkeypatch)
    missing = tool.missing_gates()
    assert len(missing) == 1 and missing[0].startswith(names), missing
    assert tool.main() == 5
    assert capsys.readouterr().err == (
        f"suite_results: not a full run: {missing[0]}; out/test-results/pytest.xml was not written\n")
    untouched(no_run)


@pytest.mark.parametrize("text, pid", [("4242\n", "4242"), ("", "unknown")], ids=["pid", "empty"])
def test_lock(no_run, capsys, text, pid):
    write(no_run, tool.LOCK.as_posix(), text)
    assert tool.main() == 6
    assert capsys.readouterr().err.startswith(f"suite_results: another run (pid {pid}) holds out/test-results/.lock; ")
    assert results(no_run) == [".lock", "pytest.xml"]
    assert (no_run / tool.LOCK).read_text() == text
    assert (no_run / tool.STABLE).read_bytes() == OLD


def refuse(monkeypatch, times):
    """os.replace onto the results file is refused this many times, as Windows does while a reader has it open."""
    tries, real = [], os.replace

    def replace(src, dst, **kw):
        if os.fspath(dst) != os.fspath(tool.ROOT / tool.STABLE):
            return real(src, dst, **kw)
        tries.append(1)
        if len(tries) <= times:
            raise PermissionError(13, "Permission denied")
        return real(src, dst, **kw)

    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(tool, "time", SimpleNamespace(sleep=lambda s: None))
    return tries


def test_never_replaced(mini, monkeypatch, capsys):
    tries = refuse(monkeypatch, 99)
    assert tool.main() == 3
    assert len(tries) == tool.REPLACE_TRIES
    assert capsys.readouterr().err == (
        "suite_results: could not replace out/test-results/pytest.xml: Permission denied; it was not written\n")
    untouched(mini)


def test_replaced_once_let_go(mini, monkeypatch):
    tries = refuse(monkeypatch, 2)  # a literal: a count taken from REPLACE_TRIES passes with the retry removed
    assert tool.main() == 0
    assert len(tries) == 3
    assert results(mini) == ["pytest.xml"] and (mini / tool.STABLE).read_bytes() != OLD


@pytest.mark.skipif(os.name != "nt", reason="only Windows refuses to replace an open file")
def test_open_file(mini):
    with open(mini / tool.STABLE, "rb"):
        rc, out, err = ended(mini)
    assert rc == 3, out + err
    untouched(mini)


def test_internal_error_before_the_lock(mini):
    (mini / "tests/page_script/package.json").unlink()
    rc, out, err = ended(mini)
    assert rc == 8 and err.startswith("suite_results: internal error: FileNotFoundError: "), out + err
    assert "Traceback" not in err
    untouched(mini)


def fake_pytest(monkeypatch, wait, starting=lambda: None):
    """run_pytest's Popen replaced: starting() plays, the child has written its whole file, then wait() plays."""
    sent = []

    class Child:
        def __init__(self, command, cwd):
            starting()
            with open(command[command.index("--junitxml") + 1], "w") as f:
                f.write("<whole/>")

        def send_signal(self, signum):
            sent.append(signum)
            raise ValueError("as Windows does for SIGINT")

        def wait(self):
            return wait()

    monkeypatch.setattr(tool, "subprocess", SimpleNamespace(run=subprocess.run, Popen=Child))
    return sent


def test_fake_control(mini, monkeypatch):
    """The stand-in child, left alone, is published: the interrupt tests do not pass by its fault."""
    fake_pytest(monkeypatch, lambda: 0)
    assert tool.main() == 0
    assert (mini / tool.STABLE).read_bytes() == b"<whole/>"


def test_internal_error_with_the_lock(mini, monkeypatch, capsys):
    def boom():
        raise RuntimeError("planted")
    fake_pytest(monkeypatch, boom)
    assert tool.main() == 8
    assert "internal error: RuntimeError: planted; " in capsys.readouterr().err
    untouched(mini)


def interrupted(monkeypatch, signum, **plays):
    """main() with the stand-in child: (exit code, the signals forwarded, whether the earlier handler is back)."""
    before = signal.getsignal(signum)
    sent = fake_pytest(monkeypatch, **plays)
    try:
        code = tool.main()
        return code, sent, signal.getsignal(signum) is before
    finally:
        signal.signal(signum, before)  # a red run must not leave the tool's handler in this worker


@pytest.mark.parametrize("signum", tool.FORWARDED, ids=lambda s: s.name)
def test_interrupt_never_publishes(mini, monkeypatch, signum):
    def wait():
        signal.raise_signal(signum)
        return 0

    assert interrupted(monkeypatch, signum, wait=wait) == (7, [signum], True)
    untouched(mini)


def test_signal_while_pytest_starts(mini, monkeypatch):
    """It comes before there is a child to forward it to, and is forwarded once there is."""
    signum = tool.FORWARDED[0]
    ended_by = interrupted(monkeypatch, signum, wait=lambda: 0, starting=lambda: signal.raise_signal(signum))
    assert ended_by == (7, [signum], True)
    untouched(mini)


def test_interrupt_outside_pytest(mini, monkeypatch, capsys):
    fake_pytest(monkeypatch, lambda: 0)

    def publish(partial):
        assert partial.exists()
        raise KeyboardInterrupt
    monkeypatch.setattr(tool, "publish", publish)
    try:
        code = tool.main()
    except KeyboardInterrupt:  # uncaught, it would end the whole test session
        pytest.fail("the interrupt left main()")
    assert code == 7
    assert capsys.readouterr().err == "suite_results: interrupted; out/test-results/pytest.xml was not written\n"
    untouched(mini)


@pytest.mark.skipif(os.name == "nt", reason="Windows cannot send a signal to one process")
@pytest.mark.parametrize("signum", tool.FORWARDED, ids=lambda s: s.name)
def test_signal_reaches_pytest(mini, signum):
    write(mini, "tests/test_tiny.py", SLEEPS)
    child = spawn(mini)
    try:
        limit = time.monotonic() + WAIT
        while not (mini / "started").exists():
            assert child.poll() is None and time.monotonic() < limit
            time.sleep(0.02)
        child.send_signal(signum)
        out, err = child.communicate(timeout=WAIT)
    finally:
        child.kill()
    assert child.returncode == 7, out + err
    assert not (mini / "finished").exists()
    untouched(mini)


def source_codes():
    """The codes the tool's source can end with, besides pytest's own: Done(<n>) and main()'s returns."""
    tree = ast.parse(TOOL.read_bytes())
    (main,) = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main"]
    ends = [n.args[0] for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "Done"]
    ends += [n.value for n in ast.walk(main) if isinstance(n, ast.Return)]
    return {n.value for n in ends if isinstance(n, ast.Constant)}


def test_codes():
    """A new code goes red here, documented or not; this cannot tell whether a test reaches it."""
    documented = {int(n) for n in re.findall(r"(?m)^- (\d+):", tool.__doc__)}
    assert documented == source_codes() == {3, 4, 5, 6, 7, 8}
    assert "0 and 1 mean the file was written" in tool.__doc__


LINUX, WINDOWS = "runner.os == 'Linux'", "runner.os == 'Windows'"
SUITE_STEPS = [
    {"run": "python -m pytest -q -rs -n 4 --dist loadfile", "if": LINUX},
    {"run": "python tools/suite_results.py", "if": WINDOWS},
    {"run": "test -f out/test-results/pytest.xml", "if": WINDOWS, "shell": "bash"},
]
MATRIX = {"os": "[ubuntu-latest, windows-latest]", "python": '["3.11", "3.x"]'}  # as the reader gives it


def ci_problems(text):
    """What test.yml lacks of: Linux runs pytest, and both Windows legs run the results command and check its file."""
    tree = read_workflow(text)
    job = _get(tree, "jobs", "pytest")
    steps = _steps(tree, "pytest")
    at = _index(steps, _run_holds("python -m pytest"))
    problems = []
    if at is None or steps[at:at + 3] != SUITE_STEPS:
        problems.append("suite: the three suite steps are not as pinned")
    named = [s for s in steps if any(w in str(s.get("run", "")) for w in ("pytest", "suite_results"))]
    if len(named) != 3:
        problems.append(f"suite: {len(named)} steps name pytest or the results command, not 3")
    if _get(tree, "jobs", "pytest", "strategy", "matrix") != MATRIX:
        problems.append("matrix: the legs are not as pinned")
    if {"env", "defaults"} & set(tree) or {"env", "defaults", "if", "continue-on-error"} & set(job):
        problems.append("bypass: the workflow or job sets env, defaults, if or continue-on-error")
    if [s for s in steps if {"env", "continue-on-error"} & set(s)]:
        problems.append("bypass: a step sets env or continue-on-error")
    return problems


def ci_text():
    return markdown_text(ROOT / ".github" / "workflows" / "test.yml")


def test_ci_runs_the_results_command_on_windows():
    assert ci_problems(ci_text()) == []


TOOL_STEP = "      - run: python tools/suite_results.py\n"
PYTHONS = '        python: ["3.11", "3.x"]\n'


@pytest.mark.parametrize("old, new, rule", [
    (TOOL_STEP, "      - run: python -m pytest -q -rs\n", "suite"),
    (TOOL_STEP, "      - run: python tools/suite_results.py || true\n", "suite"),
    (TOOL_STEP, TOOL_STEP + "        continue-on-error: true\n", "bypass"),
    ("    runs-on: ", "    env:\n      PYTEST_ADDOPTS: --co\n    runs-on: ", "bypass"),
    ("test -f out/test-results/pytest.xml", "echo out/test-results/pytest.xml", "suite"),
    ("--dist loadfile\n        if: runner.os == 'Linux'\n", "--dist loadfile\n", "suite"),
    (PYTHONS, PYTHONS + "        exclude:\n          - os: windows-latest\n            python: \"3.x\"\n", "matrix"),
], ids=["pytest-again", "or-true", "continue-on-error", "job-env", "no-file-check", "both-on-windows", "one-leg"])
def test_ci_planted(old, new, rule):
    text = ci_text()
    assert text.count(old) == 1
    problems = ci_problems(text.replace(old, new))
    assert any(p.startswith(rule + ": ") for p in problems), problems
