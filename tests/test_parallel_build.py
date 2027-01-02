"""A parallel run builds each shared output once (#240).

Under pytest-xdist every worker runs the session and module fixtures itself, so
the fixtures that write into the real checkout (tests/conftest.py's
built_sample_history and real_sample_document, tests/test_demo_reads.py's
demo_runs) need one writer per run. tests/helpers_parallel.py holds the run's
shared folder and the build record; these tests pin its grammar, and one runs
a two-worker child pytest in a clean clone of HEAD and reads the record: who
built each shared output, and what each reader saw.
"""

import ast
import errno
import functools
import importlib.util
import inspect
import os
import re
import shutil
import subprocess
import sys
import time
import types
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import pytest

import conftest
import helpers_parallel as par
from helpers_config import written_bytes
from helpers_history import commit, git, make_repo, require_git, run_sample_history, shallow_clone, write
from test_roots import recording
from test_samples import ROOT, git_work_tree, sample_files
from test_samples import git as plain_git

XDIST_MISSING = "pytest-xdist is not installed; install .[dev]"
CI_SUFFIX = " (CI is set, so the parallel-run test fails instead of skipping)"
# The distribution mode of the child run: the one a second worker's demo_runs failure names.
# When the workflow's pytest line names a worker count, its --dist must equal this
# (workflow_dist_problems).
DIST = par.DIST
WORKFLOW = ROOT / ".github" / "workflows" / "test.yml"
# The workflow's pytest step, fullmatched against a stripped line; group 1 is its options.
PYTEST_STEP_RE = re.compile(r"- run: python -m pytest(?: (.*))?")
CHILD_TIMEOUT = 600  # seconds; a measured two-worker child run takes about 3 on Linux
# What these tests grade, so what the tree must hold committed: the tools, the samples, and the
# modules under tests/ that the child run imports (child_imports). The child reads more from
# its clone, gantry/ above all, and takes HEAD's copy: these tests grade the claim code, the
# fixtures and the record, and none of those is under gantry/.
GRADED = ("tools", "samples")
# Written into the clone: one test per shared session fixture, in a file of its own, so the
# distribution mode gives it to another worker than tests/test_demo_reads.py's.
PROBE_FILE = "tests/test_shared_probe.py"
PROBE = b'''"""One test per shared session fixture (written by tests/test_parallel_build.py)."""


def test_history_probe(built_sample_history):
    pass


def test_document_probe(real_sample_document):
    pass
'''
DEMO_TESTS = ("tests/test_demo_reads.py::test_demo_build_starts_git",
              "tests/test_demo_reads.py::test_planted_configs_change_nothing")

# The record grammar, stated here on its own: one file per event, named
# <event>.<fixture>.<workerid>.<pid>, holding the same four fields, the path
# relative to the checkout root and the fingerprint, on one LF-terminated line.
RECORD_NAME_RE = re.compile(r"(attempt|built|read)\.([a-z_]+)\.(gw[0-9]+)\.([0-9]+)")
RECORD_LINE_RE = re.compile(rb"(attempt|built|read) ([a-z_]+) (gw[0-9]+) ([0-9]+) (samples/[a-z/._]+) "
                            rb"(head=[0-9a-f]{40}|sha256=[0-9a-f]{64}|-)\n")


class FakeConfig:
    """What the helper reads of a pytest config: the option, and on a worker `workerinput`."""

    def __init__(self, option=None, workerinput=None):
        self.option = option
        self.stash = pytest.Stash()
        if workerinput is not None:
            self.workerinput = workerinput

    def getoption(self, name):
        assert name == par.OPTION
        return self.option

    def addinivalue_line(self, name, line):
        """tests/conftest.py's pytest_configure also registers the verifies mark; not read here."""


def worker(shared, workerid="gw0"):
    return FakeConfig(workerinput={"workerid": workerid, par.KEY: str(shared)})


def records(shared):
    """{file name: bytes} of the record folder; {} when there is none."""
    return written_bytes(shared / "record")


def listings(record, root):
    """The folders under `root` that the recorded events list, relative to it."""
    return sorted(Path(path).relative_to(root).as_posix() for event, path in record
                  if event in ("os.scandir", "os.listdir") and Path(path).is_relative_to(root))


@pytest.mark.parametrize(("event", "fixture", "relpath", "fingerprint"), [
    ("attempt", "built_sample_history", "samples/history/out", "-"),
    ("built", "real_sample_document", "samples/devagent/out/portfolio/portfolio.json", "sha256=" + "a1" * 32),
    ("read", "built_sample_history", "samples/history/out", "head=" + "0f" * 20),
])
def test_record_line_format(tmp_path, event, fixture, relpath, fingerprint):
    par.record(worker(tmp_path, "gw3"), event, fixture, relpath, fingerprint)
    pid = os.getpid()
    want = f"{event} {fixture} gw3 {pid} {relpath} {fingerprint}\n".encode("utf-8")
    assert records(tmp_path) == {f"{event}.{fixture}.gw3.{pid}": want}
    ((name, line),) = records(tmp_path).items()
    assert RECORD_NAME_RE.fullmatch(name) and RECORD_LINE_RE.fullmatch(line)
    assert RECORD_NAME_RE.fullmatch(name).groups() == tuple(line.decode("utf-8").split(" ")[:4])


def test_record_fingerprint_defaults_to_a_dash(tmp_path):
    par.record(worker(tmp_path), "attempt", "demo_runs", "samples/out")
    ((_, line),) = records(tmp_path).items()
    assert line.endswith(b" samples/out -\n")


def test_plain_config_records_nothing(tmp_path):
    plain = FakeConfig()
    assert par.shared_dir(plain, "built_sample_history") is None
    calls = []

    def read_back():
        calls.append(1)
        return "head=" + "0f" * 20

    par.record(plain, "built", "built_sample_history", "samples/history/out", read_back)
    assert list(tmp_path.iterdir()) == [] and calls == []  # no folder, no record, no read-back
    # Control: the same call on a worker reads back and writes.
    par.record(worker(tmp_path), "built", "built_sample_history", "samples/history/out", read_back)
    ((_, line),) = records(tmp_path).items()
    assert calls == [1] and line.endswith(b" head=" + b"0f" * 20 + b"\n")


def test_worker_without_shared_dir_fails():
    lost = FakeConfig(workerinput={"workerid": "gw0"})
    want = ("real_sample_document: this xdist worker was given no shared folder "
            "(tests/conftest.py pytest_configure_node)")
    with pytest.raises(pytest.fail.Exception) as caught:
        par.shared_dir(lost, "real_sample_document")
    assert str(caught.value) == want
    with pytest.raises(pytest.fail.Exception) as caught:
        par.record(lost, "read", "real_sample_document", "samples/devagent/out/portfolio/portfolio.json")
    assert str(caught.value) == want


def test_shared_dir_option_refuses_a_used_folder(tmp_path):
    used = tmp_path / "used"
    (used / "record").mkdir(parents=True)
    with pytest.raises(pytest.UsageError) as caught:
        conftest.pytest_configure(FakeConfig(option=str(used)))
    assert str(caught.value) == "--gantry-shared-dir: the folder exists and is not empty; give a new or empty folder"
    empty = tmp_path / "empty"
    empty.mkdir()
    for folder in (empty, tmp_path / "absent"):
        conftest.pytest_configure(FakeConfig(option=str(folder)))
    conftest.pytest_configure(FakeConfig())  # no option: nothing to check
    assert not (tmp_path / "absent").exists()  # the check makes nothing
    # A worker is handed the controller's folder, which holds records by then: no refusal there.
    conftest.pytest_configure(FakeConfig(option=str(used), workerinput={"workerid": "gw0", par.KEY: str(used)}))


def test_controller_makes_one_folder_for_every_worker(tmp_path):
    """pytest_configure_node hands each worker, a replaced one too, the same folder."""
    given = tmp_path / "given"
    config = FakeConfig(option=str(given))
    nodes = [types.SimpleNamespace(config=config, workerinput={"workerid": f"gw{n}"}) for n in range(3)]
    for node in nodes:
        conftest.pytest_configure_node(node)
    assert {node.workerinput[par.KEY] for node in nodes} == {str(given)} and given.is_dir()
    conftest.pytest_unconfigure(config)
    assert given.is_dir()  # a folder the option names is kept

    config = FakeConfig()
    node = types.SimpleNamespace(config=config, workerinput={"workerid": "gw0"})
    conftest.pytest_configure_node(node)
    made = Path(node.workerinput[par.KEY])
    assert made.is_dir() and made.name.startswith("gantry-xdist-") and list(made.iterdir()) == []
    conftest.pytest_unconfigure(config)
    assert not made.exists()  # a temporary folder is removed at the end
    conftest.pytest_unconfigure(FakeConfig())  # a config that made none: nothing to remove


# --- build once behind a claim ----------------------------------------------------------------


def test_claim_is_exclusive(tmp_path):
    assert par.claim(tmp_path, "built_sample_history", "gw1") is True
    assert par.claim(tmp_path, "built_sample_history", "gw0") is False
    assert (tmp_path / "built_sample_history.claim").read_bytes() == b"gw1"
    # Another fixture's claim is its own.
    assert par.claim(tmp_path, "real_sample_document", "gw0") is True


def test_wait_returns_done_text(tmp_path):
    (tmp_path / "built_sample_history.done").write_bytes(b"samples/history/out")
    assert par.wait_done(tmp_path, "built_sample_history", timeout=0.3) == "samples/history/out"


def test_wait_fails_on_failed_marker(tmp_path):
    (tmp_path / "real_sample_document.failed").write_bytes(b"Refused gw1\n")
    with pytest.raises(pytest.fail.Exception) as caught:
        par.wait_done(tmp_path, "real_sample_document", timeout=0.3)
    assert str(caught.value) == "real_sample_document: the build failed in worker gw1 (Refused)"


def test_wait_times_out(tmp_path):
    assert par.claim(tmp_path, "built_sample_history", "gw1")
    started = time.monotonic()
    with pytest.raises(pytest.fail.Exception) as caught:
        par.wait_done(tmp_path, "built_sample_history", timeout=0.3)
    assert time.monotonic() - started >= 0.3
    assert str(caught.value) == "built_sample_history: worker gw1 claimed the build and has not finished in 0.3 s"


def refuse_reads(monkeypatch, name, times) -> list:
    """Make the first `times` reads (None: every read) of a file called `name` raise a
    PermissionError, as Windows can while the file is renamed into place. The returned
    list grows by one per refusal."""
    real, refused = Path.read_bytes, []

    def read_bytes(self):
        if self.name == name and (times is None or len(refused) < times):
            refused.append(1)
            raise PermissionError(errno.EACCES, "Permission denied", str(self))
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    monkeypatch.setattr(par, "POLL", 0.01)
    return refused


def test_wait_reads_past_a_refused_done_file(tmp_path, monkeypatch):
    (tmp_path / "built_sample_history.done").write_bytes(b"samples/history/out")
    refused = refuse_reads(monkeypatch, "built_sample_history.done", 2)
    assert par.wait_done(tmp_path, "built_sample_history", timeout=10) == "samples/history/out"
    assert len(refused) == 2


def test_wait_reads_past_a_refused_failed_file(tmp_path, monkeypatch):
    (tmp_path / "built_sample_history.failed").write_bytes(b"Refused gw1\n")
    refused = refuse_reads(monkeypatch, "built_sample_history.failed", 2)
    with pytest.raises(pytest.fail.Exception) as caught:
        par.wait_done(tmp_path, "built_sample_history", timeout=10)
    assert str(caught.value) == "built_sample_history: the build failed in worker gw1 (Refused)"
    assert len(refused) == 2


@pytest.mark.parametrize("kind", ["done", "failed"])
def test_wait_reports_a_lasting_refusal(tmp_path, monkeypatch, kind):
    name = f"built_sample_history.{kind}"
    (tmp_path / name).write_bytes(b"Refused gw1\n")
    assert par.claim(tmp_path, "built_sample_history", "gw1")
    refuse_reads(monkeypatch, name, None)
    started = time.monotonic()
    with pytest.raises(pytest.fail.Exception) as caught:
        par.wait_done(tmp_path, "built_sample_history", timeout=0.3)
    assert time.monotonic() - started >= 0.3
    assert str(caught.value) == (
        f"built_sample_history: {name} could not be read in 0.3 s (PermissionError: Permission denied)")


def test_wait_forgets_a_refusal_that_passed(tmp_path, monkeypatch):
    assert par.claim(tmp_path, "built_sample_history", "gw1")
    refused = refuse_reads(monkeypatch, "built_sample_history.done", 1)
    with pytest.raises(pytest.fail.Exception) as caught:
        par.wait_done(tmp_path, "built_sample_history", timeout=0.3)
    assert str(caught.value) == "built_sample_history: worker gw1 claimed the build and has not finished in 0.3 s"
    assert len(refused) == 1


def test_won_claim_builds_and_publishes(tmp_path):
    calls = []

    def build():
        calls.append(1)
        return "samples/history/out"

    assert par.build_once(worker(tmp_path, "gw0"), "built_sample_history", build) == "samples/history/out"
    assert (tmp_path / "built_sample_history.done").read_bytes() == b"samples/history/out"
    # A second worker finds the claim taken: it does not build, and reads what the first published.
    assert par.build_once(worker(tmp_path, "gw1"), "built_sample_history", build) == "samples/history/out"
    assert calls == [1]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["built_sample_history.claim", "built_sample_history.done"]


def test_failed_build_writes_marker_and_reraises(tmp_path):
    def build():
        raise ValueError("no")

    with pytest.raises(ValueError, match="^no$"):
        par.build_once(worker(tmp_path, "gw1"), "built_sample_history", build)
    assert not (tmp_path / "built_sample_history.done").exists()
    # The worker that lost the claim fails with the holder and the type, never waiting out the limit.
    started = time.monotonic()
    with pytest.raises(pytest.fail.Exception) as caught:
        par.build_once(worker(tmp_path, "gw0"), "built_sample_history", lambda: pytest.fail("never built here"))
    assert str(caught.value) == "built_sample_history: the build failed in worker gw1 (ValueError)"
    assert time.monotonic() - started < par.SHARED_WAIT / 2


def test_failed_marker_holds_no_message(tmp_path):
    # The absolute path is assembled at run time, as tests/test_commit_check.py does.
    secret = os.sep + os.path.join("home", "alice", "private", "portfolio.json")

    def build():
        raise OSError(f"cannot write {secret}")

    with pytest.raises(OSError):
        par.build_once(worker(tmp_path, "gw0"), "real_sample_document", build)
    assert (tmp_path / "real_sample_document.failed").read_bytes() == b"OSError gw0\n"


def test_plain_build_once_calls_build_directly(tmp_path):
    calls = []

    def build():
        calls.append(1)
        return "built"

    assert par.build_once(FakeConfig(), "built_sample_history", build) == "built"
    assert calls == [1] and list(tmp_path.iterdir()) == []


# --- one worker for a fixture that cannot be shared --------------------------------------------


def test_second_worker_cannot_hold_a_fixture_alone(tmp_path):
    first, second = worker(tmp_path, "gw0"), worker(tmp_path, "gw1")
    par.hold_alone(first, "demo_runs")
    par.hold_alone(first, "demo_runs")  # the holder may ask again
    with pytest.raises(pytest.fail.Exception) as failed:
        par.hold_alone(second, "demo_runs")
    assert str(failed.value) == ("demo_runs: worker gw0 already has it in this run, and its output cannot be "
                                 "shared; run the workers with --dist loadfile, which keeps its tests on one worker "
                                 "(if the run already does, worker gw0 crashed and its tests moved to this one)")
    assert (tmp_path / "demo_runs.claim").read_bytes() == b"gw0"


def test_plain_run_holds_nothing(tmp_path):
    config = FakeConfig(option=str(tmp_path))
    par.hold_alone(config, "demo_runs")
    assert sorted(tmp_path.iterdir()) == []


# --- walks of the real samples tree -----------------------------------------------------------

# The tests that walk the real samples tree and own none of its out folders.
WALKERS = ("test_portfolio_equivalence::test_aggregator_writes_only_under_out",
           "test_samples::test_sample_results_are_scrubbed",
           "test_devagent_records::test_sample_records_are_fixture_copies")


def plant(root, *files):
    for name in files:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(b"x")


def test_walk_outside_out_lists_everything_else(tmp_path):
    plant(tmp_path, "a/x.txt", "a/out/y.txt", "a/out/deep/z.txt", "out/w.txt", "b/c/v.txt", "b/c/out/u.txt",
          "b/keep/out")  # the last is a file named out
    found = [path.relative_to(tmp_path).as_posix() for path in par.walk_outside_out(tmp_path)]
    assert found == ["a", "a/x.txt", "b", "b/c", "b/c/v.txt", "b/keep", "b/keep/out"]


def test_walk_outside_out_never_lists_an_out_folder(tmp_path):
    plant(tmp_path, "a/x.txt", "a/out/deep/z.txt", "out/w.txt")
    with recording() as record:
        par.walk_outside_out(tmp_path)
    assert listings(record, tmp_path) == [".", "a"]  # the control: the walk's own listings are recorded


def test_sample_files_outside_git_never_list_an_out_folder(tmp_path):
    """Where the tree is no git work tree, sample_files walks it itself."""
    plant(tmp_path, "samples/harbor/WBS.md", "samples/harbor/out.md", "samples/harbor/out/x.txt", "samples/out/y.txt")
    with recording() as record:
        files = sample_files(tmp_path, hermetic=True)
    assert files == ["samples/harbor/WBS.md", "samples/harbor/out.md"]
    assert listings(record, tmp_path) == ["samples", "samples/harbor"]


@pytest.mark.parametrize("walker", WALKERS)
def test_tree_walkers_stay_out_of_the_out_folders(walker, request, built_sample_history, real_sample_document):
    """A test that walks the real samples tree and owns none of its out folders never lists or
    opens one: another worker of a parallel run may be building it. The two fixtures make two of
    the folders exist here; samples/out is seen only where a demo build has left one."""
    module, name = walker.split("::")
    test = getattr(importlib.import_module(module), name)
    arguments = [request.getfixturevalue(parameter) for parameter in inspect.signature(test).parameters]
    outs = [os.path.normcase(str(ROOT.joinpath(*folder.split("/")))) for folder in par.OUT_FOLDERS]
    with recording() as record:
        test(*arguments)
    inside = sorted({(event, os.path.relpath(path, ROOT).replace(os.sep, "/")) for event, path in record
                     if any(os.path.normcase(path) == out or os.path.normcase(path).startswith(out + os.sep)
                            for out in outs)})
    assert inside == []
    # The control: the walk's own listing of samples/ is in the record, so an empty `inside` is a finding.
    samples = os.path.normcase(str(ROOT / "samples"))
    assert [path for event, path in record
            if event in ("os.scandir", "os.listdir") and os.path.normcase(path) == samples]


# --- the child run in a clean clone -----------------------------------------------------------


def require_xdist(env=None):
    """Return when pytest-xdist can be imported; else skip, or fail under a truthy CI. By
    import, never by the parent's plugin list: a parent run with xdist blocked still runs
    these tests, since the child loads xdist itself."""
    env = os.environ if env is None else env
    if importlib.util.find_spec("xdist") is not None:
        return
    if env.get("CI"):
        pytest.fail(XDIST_MISSING + CI_SUFFIX, pytrace=False)
    pytest.skip(XDIST_MISSING)


FIND_SPEC = importlib.util.find_spec


def xdist_is(monkeypatch, installed):
    """Make importlib.util.find_spec answer for xdist, and for no other name, as if
    pytest-xdist were installed or not."""
    answer = object() if installed else None
    monkeypatch.setattr(importlib.util, "find_spec",
                        lambda name, *rest: answer if name == "xdist" else FIND_SPEC(name, *rest))


def test_missing_xdist_skips_or_fails_under_ci(monkeypatch):
    xdist_is(monkeypatch, installed=False)
    with pytest.raises(pytest.skip.Exception) as skipped:
        require_xdist(env={})
    assert str(skipped.value) == "pytest-xdist is not installed; install .[dev]"
    with pytest.raises(pytest.fail.Exception) as failed:
        require_xdist(env={"CI": "true"})
    assert str(failed.value) == ("pytest-xdist is not installed; install .[dev] "
                                 "(CI is set, so the parallel-run test fails instead of skipping)")
    xdist_is(monkeypatch, installed=True)
    require_xdist(env={"CI": "true"})  # installed: it returns


NO_DIST = "the pytest step runs -n {workers} without --dist; tests/helpers_parallel.py's DIST is " + DIST
WRONG_DIST = "the pytest step's --dist is {dist}; tests/helpers_parallel.py's DIST is " + DIST


def workflow_dist_problems(text):
    """Why the workflow's pytest step does not run with DIST, or []. It holds the mode only
    when the step names a worker count: a serial step gives no problem, and the pins in
    tests/test_page_checkers.py and tests/test_devagent_contract.py hold the count itself.
    A comment line never matches PYTEST_STEP_RE, which starts at "- run:"."""
    steps = [m for line in text.split("\n") if (m := PYTEST_STEP_RE.fullmatch(line.strip()))]
    if not steps:
        return ["no pytest step"]
    if len(steps) > 1:
        return [f"{len(steps)} pytest steps"]
    options = (steps[0].group(1) or "").split(" #")[0].split()  # YAML ends a plain scalar at " #"
    workers = dist = None
    for n, option in enumerate(options):
        following = options[n + 1] if n + 1 < len(options) else None
        if option in ("-n", "--numprocesses"):
            workers = following
        elif option.startswith("--numprocesses="):
            workers = option.partition("=")[2]
        elif option.startswith("-n") and not option.startswith("--"):
            workers = option[2:]
        elif option == "--dist":
            dist = following
        elif option.startswith("--dist="):
            dist = option.partition("=")[2]
    if workers is None:
        return []
    if dist is None:
        return [NO_DIST.format(workers=workers)]
    if dist != DIST:
        return [WRONG_DIST.format(dist=dist)]
    return []


def test_workflow_pytest_step_uses_the_parallel_tests_dist():
    assert workflow_dist_problems(WORKFLOW.read_bytes().decode("utf-8")) == []


def plant_options(options):
    """The real pytest step with its options replaced by `options`."""
    return lambda lines, at: [*lines[:at], lines[at].split("- run:")[0] + f"- run: python -m pytest {options}",
                              *lines[at + 1:]]


@pytest.mark.parametrize(("plant", "expected"), [
    (plant_options("-q -rs"), []),
    (plant_options("-q -rs -n 4 --dist loadfile"), []),
    (plant_options("-q -rs --dist=loadfile -n 4"), []),
    (plant_options("-q -rs -n 4"),
     ["the pytest step runs -n 4 without --dist; tests/helpers_parallel.py's DIST is loadfile"]),
    (plant_options("-q -rs -n 4 --dist load"), [WRONG_DIST.format(dist="load")]),
    (plant_options("-q -rs -n4 --dist loadscope"), [WRONG_DIST.format(dist="loadscope")]),
    (plant_options("-q -rs --numprocesses 4"), [NO_DIST.format(workers=4)]),
    (plant_options("-q -rs --numprocesses=2 --dist load"), [WRONG_DIST.format(dist="load")]),
    (plant_options("-q -rs -n 4 # --dist loadfile"), [NO_DIST.format(workers=4)]),
    (lambda lines, at: [*lines[:at + 1], "      - run: python -m pytest -q", *lines[at + 1:]], ["2 pytest steps"]),
    (lambda lines, at: [*lines[:at], *lines[at + 1:]], ["no pytest step"]),
    (lambda lines, at: [*lines[:at + 1], "      # - run: python -m pytest -q -rs -n 4 --dist load", *lines[at + 1:]],
     []),
], ids=["serial", "parallel", "dist-first", "no-dist", "dist-load", "dist-loadscope", "numprocesses",
        "numprocesses-equals", "trailing-comment", "two-steps", "no-step", "commented-step"])
def test_workflow_dist_check_planted(plant, expected):
    # The plants start from the real pytest step, so they pass whatever options it carries.
    lines = WORKFLOW.read_bytes().decode("utf-8").split("\n")
    steps = [n for n, line in enumerate(lines) if PYTEST_STEP_RE.fullmatch(line.strip())]
    assert len(steps) == 1
    assert workflow_dist_problems("\n".join(plant(lines, steps[0]))) == expected


def graded(path):
    """Whether these tests grade `path`, a POSIX path from the gantry root: a tool, a sample,
    or a module under tests/ that the child run imports."""
    return path.partition("/")[0] in GRADED or path in child_imports()


@functools.cache
def child_imports(tests=DEMO_TESTS):
    """The modules under tests/ that a child run of `tests` imports: tests/conftest.py, the
    modules of `tests`, and what those import from tests/, as POSIX paths from the gantry
    root. Read from the source, so an import inside a function counts too. The probe file is
    not read: it imports nothing."""
    folder = ROOT / "tests"
    seen, todo = set(), [folder / "conftest.py", *(ROOT / test.partition("::")[0] for test in tests)]
    while todo:
        file = todo.pop()
        if file in seen:
            continue
        seen.add(file)
        for node in ast.walk(ast.parse(file.read_bytes())):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
            else:
                continue
            for name in names:
                module = folder.joinpath(*name.split("."))
                todo.extend(f for f in (module.with_suffix(".py"), module / "__init__.py") if f.is_file())
    return frozenset(file.relative_to(ROOT).as_posix() for file in seen)


def uncommitted(root):
    """The graded paths git status lists for `root`, untracked files too, sorted; None when
    git status fails."""
    status = plain_git(root, "status", "--porcelain", "-z", "--untracked-files=all", "--", *GRADED, "tests")
    if status.returncode != 0:
        return None
    fields = status.stdout.decode("utf-8", "surrogateescape").split("\0")
    paths, n = set(), 0
    while n < len(fields) and fields[n]:
        code, path = fields[n][:2], fields[n][3:]
        paths.add(path)
        if "R" in code or "C" in code:  # a rename or a copy: the next field is the path it came from
            n += 1
            paths.add(fields[n])
        n += 1
    return sorted(path for path in paths if graded(path))


def require_committed(root=ROOT):
    """Fail when the tree holds an uncommitted change to a graded file: the clone is of HEAD,
    so the run would grade the committed copy and could pass on stale code."""
    paths = uncommitted(root)
    if paths is None:
        pytest.fail("git status failed at the gantry root, so the parallel-run tests cannot tell what HEAD lacks",
                    pytrace=False)
    if paths:
        shown = ", ".join(paths[:3]) + (f" and {len(paths) - 3} more" if len(paths) > 3 else "")
        pytest.fail(f"commit {shown} first: the parallel-run tests grade a clean clone of HEAD, "
                    "which would not hold these changes", pytrace=False)


@pytest.mark.parametrize("path, is_graded", [
    ("tools/sample_history.py", True),
    ("samples/lighthouse/wbs.md", True),
    ("tests/conftest.py", True),
    ("tests/helpers_parallel.py", True),
    ("tests/demo_reads_runner.py", True),
    ("tests/page_script/gate.py", True),
    ("tests/test_demo_reads.py", True),
    ("tests/test_samples.py", True),
    ("tests/test_cli.py", False),
    ("tests/test_not_written_yet.py", False),
    ("tests/helpers_docs.py", False),  # a helper the child never imports
    ("tests/fixtures/zz/new.md", False),
    ("tests/.test_cli.py.swp", False),
    ("tests/page_script/package-lock.json", False),
    ("gantry/cli.py", False),
    ("README.md", False),
])
def test_graded_is_the_tools_the_samples_and_the_modules_the_child_imports(path, is_graded):
    assert graded(path) is is_graded


def test_child_imports_follow_the_tests_the_child_runs():
    """The list is read from the tests the child is told to run, so it cannot go stale."""
    imported = child_imports()
    assert {"tests/conftest.py", "tests/helpers_parallel.py", "tests/test_demo_reads.py"} <= imported
    assert "tests/test_roots.py" not in imported
    with_one_more = child_imports((*DEMO_TESTS, "tests/test_roots.py::test_of_no_name"))
    assert with_one_more - imported >= {"tests/test_roots.py"}
    # the probe file is written into the clone and never read here: it must import nothing
    assert [node for node in ast.walk(ast.parse(PROBE)) if isinstance(node, (ast.Import, ast.ImportFrom))] == []


def test_uncommitted_lists_only_graded_paths(tmp_path):
    require_git()
    repo = make_repo(tmp_path / "repo")
    for rel in ("gantry/cli.py", "tools/tool.py", "samples/site/wbs.md", "tests/conftest.py",
                "tests/test_cli.py", "tests/test_samples.py", "tests/helpers_docs.py"):
        commit(repo, rel, f"{rel} as committed\n", "2026-01-01")
    assert uncommitted(repo) == []
    write(repo, "gantry/cli.py", "edited\n")  # the child takes HEAD's gantry/; these tests do not grade it
    write(repo, "tests/test_cli.py", "edited\n")  # a test module the child never imports
    write(repo, "tests/test_new.py", "new\n")  # the same, untracked
    write(repo, "tests/helpers_docs.py", "edited\n")  # a helper the child never imports
    write(repo, "tests/fixtures/zz/new.md", "new\n")  # a new fixture of some other test
    write(repo, "tests/.test_cli.py.swp", "an editor's file\n")
    write(repo, "tests/conftest.py", "edited\n")
    write(repo, "tools/new tool.py", "new\n")
    git(repo, "mv", "samples/site/wbs.md", "samples/site/plan.md")  # a staged rename: both names
    (repo / "tests" / "test_samples.py").unlink()
    assert uncommitted(repo) == ["samples/site/plan.md", "samples/site/wbs.md", "tests/conftest.py",
                                 "tests/test_samples.py", "tools/new tool.py"]


def test_uncommitted_graded_files_fail_the_child_run_tests(monkeypatch):
    here = sys.modules[__name__]
    monkeypatch.setattr(here, "uncommitted", lambda root: [])
    require_committed()  # nothing uncommitted: it returns
    monkeypatch.setattr(here, "uncommitted", lambda root: ["tests/conftest.py", "tools/sample_history.py"])
    with pytest.raises(pytest.fail.Exception) as failed:
        require_committed()
    assert str(failed.value) == ("commit tests/conftest.py, tools/sample_history.py first: the parallel-run tests "
                                 "grade a clean clone of HEAD, which would not hold these changes")
    monkeypatch.setattr(here, "uncommitted", lambda root: [f"samples/{n}.md" for n in range(5)])
    with pytest.raises(pytest.fail.Exception) as failed:
        require_committed()
    assert str(failed.value) == ("commit samples/0.md, samples/1.md, samples/2.md and 2 more first: the parallel-run "
                                 "tests grade a clean clone of HEAD, which would not hold these changes")
    monkeypatch.setattr(here, "uncommitted", lambda root: None)
    with pytest.raises(pytest.fail.Exception) as failed:
        require_committed()
    assert str(failed.value) == "git status failed at the gantry root, so the parallel-run tests cannot tell what HEAD lacks"


def test_the_clone_fixture_refuses_uncommitted_graded_files(monkeypatch, request):
    monkeypatch.setattr(sys.modules[__name__], "uncommitted", lambda root: ["tests/conftest.py"])
    with pytest.raises(pytest.fail.Exception, match="commit tests/conftest.py first"):
        request.getfixturevalue("parallel_clone")


def test_the_results_tool_refuses_a_full_run_without_xdist(monkeypatch):
    """require_xdist is a skip gate of the suite, and tools/suite_results.py refuses a run
    that a missing gate would thin: it must know this one too."""
    import suite_results

    gate = "pytest-xdist (pip install -e .[dev])"
    xdist_is(monkeypatch, installed=False)
    assert gate in suite_results.missing_gates()
    xdist_is(monkeypatch, installed=True)
    assert gate not in suite_results.missing_gates()


@pytest.fixture
def parallel_clone(tmp_path):
    """A clean clone of HEAD with the probe file written into it; never the real checkout.
    One per test, so a child run that breaks its clone's outputs fails only its own test."""
    require_git()
    require_xdist()
    if not git_work_tree(ROOT):
        pytest.skip("the gantry root is not a git work tree")
    require_committed()
    clone = shallow_clone(ROOT, tmp_path / "clone")
    (clone / PROBE_FILE).write_bytes(PROBE)
    return clone


def child_environment(**changes):
    """os.environ without PYTEST_ADDOPTS and the PYTEST_XDIST_* names a worker parent sets."""
    env = {k: v for k, v in os.environ.items()
           if k.upper() != "PYTEST_ADDOPTS" and not k.upper().startswith("PYTEST_XDIST_")}
    env.update(changes)
    return env


def run_child(clone, tmp_path, options, tests, env=None):
    """A child pytest in the clone with its own new shared folder, outside the clone:
    (exit code, junit outcomes by test name, the shared folder, wall seconds, output)."""
    shared, xml = tmp_path / "shared", tmp_path / "child.xml"
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *options,
               "--gantry-shared-dir", str(shared), "--junitxml", str(xml), *tests]
    started = time.monotonic()
    try:
        ran = subprocess.run(command, cwd=clone, env=child_environment() if env is None else env,
                             capture_output=True, timeout=CHILD_TIMEOUT)
    except subprocess.TimeoutExpired:
        pytest.fail(f"the child run did not finish in {CHILD_TIMEOUT} s", pytrace=False)
    wall = time.monotonic() - started
    outcomes = {}
    if xml.is_file():
        for case in ET.parse(xml).getroot().iter("testcase"):
            outcomes[case.get("name")] = next((c.tag for c in case if c.tag in ("skipped", "failure", "error")),
                                              "passed")
    output = (ran.stdout + ran.stderr).decode("utf-8", "replace")
    return ran.returncode, outcomes, shared, wall, output


def read_records(shared):
    """([(event, fixture, workerid, fingerprint)], [names of files outside the grammar])."""
    rows, broken = [], []
    for name, data in records(shared).items():
        line = RECORD_LINE_RE.fullmatch(data)
        if line is None:
            broken.append(name)
            continue
        event, fixture, workerid, pid, _, fingerprint = (g.decode("utf-8") for g in line.groups())
        if name != f"{event}.{fixture}.{workerid}.{pid}":  # the line's fields, so the name's grammar too
            broken.append(name)
            continue
        rows.append((event, fixture, workerid, fingerprint))
    return rows, broken


def builds(rows, fixture):
    """(attempt records, built records) of `fixture` among read_records' rows."""
    count = Counter((event, name) for event, name, _, _ in rows)
    return count["attempt", fixture], count["built", fixture]


def expected_head(clone, tmp_path):
    """The history HEAD the clone's samples give, built here from a copy without its out folders."""
    copy = tmp_path / "expected" / "samples"
    shutil.copytree(clone / "samples", copy, ignore=shutil.ignore_patterns("out"))
    code, head, err = run_sample_history("--samples", copy)
    assert code == 0, err
    return "head=" + head.strip()


def test_parallel_run_builds_each_shared_output_once(parallel_clone, tmp_path, request):
    """Two workers each need the history and the document; one builds each, both read it whole."""
    clone = parallel_clone
    document = clone / "tests" / "fixtures" / "portfolio" / "samples.json"
    expected = {"built_sample_history": expected_head(clone, tmp_path),
                "real_sample_document": par.fingerprint_file(document)}
    code, outcomes, shared, wall, output = run_child(clone, tmp_path, ["-n", "2", "--dist", DIST],
                                                     [PROBE_FILE, *DEMO_TESTS])
    # A property in the run's JUnit XML, for timing the child run from a --junitxml file;
    # nothing in gantry reads it.
    # Appended as tests/conftest.py appends `verifies`: the record_property fixture warns
    # under pytest's default junit_family (xunit2), and the property is written either way.
    request.node.user_properties.append(("child_run_seconds", round(wall, 1)))
    rows, broken = read_records(shared)
    problems = []
    if not rows or broken:
        problems.append(f"records: {len(rows)} read, {len(broken)} outside the grammar {sorted(broken)}")
    for leg, fixture in (("history", "built_sample_history"), ("document", "real_sample_document")):
        reads = [(workerid, fingerprint) for event, name, workerid, fingerprint in rows
                 if event == "read" and name == fixture]
        readers = sorted({workerid for workerid, _ in reads})
        wrong = sorted({workerid for workerid, fingerprint in reads if fingerprint != expected[fixture]})
        attempts, built = builds(rows, fixture)
        if attempts != 1 or built != 1 or len(readers) < 2 or wrong:
            problems.append(f"{leg}: {attempts} attempt and {built} built records (1 and 1 wanted); read by "
                            f"workers {readers} (2 wanted); a wrong fingerprint read by {wrong}")
    attempts, built = builds(rows, "demo_runs")
    if attempts != 1 or built != 1:
        problems.append(f"demo: {attempts} attempt and {built} built records (1 and 1 wanted)")
    if code != 0 or sorted(outcomes.values()) != ["passed"] * 4:
        problems.append(f"outcome: the child exited {code}; its cases: {sorted(outcomes.items())}")
    assert problems == [], "\n".join(problems) + "\n--- the child's output ---\n" + output


def test_parallel_run_in_load_mode_fails_loudly(parallel_clone, tmp_path):
    """xdist's default mode gives each of two workers a test that uses demo_runs. One worker
    builds; the other's test fails, naming the mode, where both once built over each other."""
    code, outcomes, shared, _, output = run_child(parallel_clone, tmp_path, ["-n", "2", "--dist", "load"], DEMO_TESTS)
    rows, broken = read_records(shared)
    holder = (shared / "demo_runs.claim").read_bytes().decode("utf-8") if (shared / "demo_runs.claim").is_file() else ""
    assert broken == [] and builds(rows, "demo_runs") == (1, 1), output
    assert code == 1 and sorted(outcomes.values()) == ["error", "passed"], output
    assert par.ONE_WORKER.format(fixture="demo_runs", holder=holder) in output, output


def test_plain_run_with_xdist_blocked_writes_no_record(parallel_clone, tmp_path):
    """With xdist blocked the run is plain: it builds as before and records nothing."""
    code, outcomes, shared, _, output = run_child(parallel_clone, tmp_path, ["-p", "no:xdist"], [PROBE_FILE])
    assert code == 0 and sorted(outcomes.values()) == ["passed"] * 2, output
    assert records(shared) == {} and not shared.exists()


def test_parallel_run_without_git_skips_cleanly(parallel_clone, tmp_path):
    """Each worker checks for git itself, before any claim: without git every test skips, and
    one worker's skip is never another's failure."""
    empty = tmp_path / "empty"
    empty.mkdir()
    env = child_environment(PATH=str(empty))
    env.pop("CI", None)  # under CI a missing git fails; this run is about the skip
    code, outcomes, shared, _, output = run_child(parallel_clone, tmp_path, ["-n", "2", "--dist", DIST],
                                                  [PROBE_FILE, *DEMO_TESTS], env=env)
    assert code == 0 and sorted(outcomes.values()) == ["skipped"] * 4, output
    assert shared.is_dir() and records(shared) == {}
    assert [p.name for p in shared.iterdir() if p.suffix in (".claim", ".failed", ".done")] == []
