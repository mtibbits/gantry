"""A parallel run builds each shared output once (#240).

Under pytest-xdist every worker runs the session and module fixtures itself, so
the fixtures that write into the real checkout (tests/conftest.py's
built_sample_history and real_sample_document, tests/test_demo_reads.py's
demo_runs) need one writer per run. tests/helpers_parallel.py holds the run's
shared folder and the build record; these tests pin its grammar.
"""

import re
import types
from pathlib import Path

import pytest

import conftest
import helpers_parallel as par

# The record grammar, stated here on its own: one file per event, named
# <event>.<fixture>.<workerid>.<pid>, holding the same four fields, the path
# relative to the checkout root and the fingerprint, on one LF-terminated line.
RECORD_NAME_RE = re.compile(r"(attempt|built|read)\.([a-z_]+)\.(gw[0-9]+)\.([0-9]+)")
RECORD_LINE_RE = re.compile(
    rb"(attempt|built|read) ([a-z_]+) (gw[0-9]+) ([0-9]+) (samples/[a-z/._]+) (head=[0-9a-f]{40}|sha256=[0-9a-f]{64}|-)\n")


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


def worker(shared, workerid="gw0"):
    return FakeConfig(workerinput={"workerid": workerid, par.KEY: str(shared)})


def records(shared):
    """{file name: bytes} of the record folder; {} when there is none."""
    folder = shared / "record"
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir())} if folder.is_dir() else {}


@pytest.mark.parametrize(("event", "fixture", "relpath", "fingerprint"), [
    ("attempt", "built_sample_history", "samples/history/out", "-"),
    ("built", "real_sample_document", "samples/devagent/out/portfolio/portfolio.json", "sha256=" + "a1" * 32),
    ("read", "built_sample_history", "samples/history/out", "head=" + "0f" * 20),
])
def test_record_line_format(tmp_path, event, fixture, relpath, fingerprint):
    import os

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
