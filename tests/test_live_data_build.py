"""The build and the live data file (#290): when it is written, when it goes, and that it changes nothing else."""

import shutil

import pytest
from helpers_config import copy_samples, demo_build, replace_bytes, written_bytes
from test_build import spy_on
from test_lane_board import value_of
from test_nav import block
from test_samples import ROOT

from gantry import build, lane_board, stamp
from gantry import live_data as ld
from gantry.config import load_config

FILE = "live-data.json"
KEY = b"\n[serve]\nlive_pages = true\n"


def live(copy):
    """The samples copy with the key turned on."""
    path = copy / "gantry.sample.toml"
    path.write_bytes(path.read_bytes() + KEY)
    return copy


def files_of(tmp_path, monkeypatch, copy):
    """(exit code, {path: bytes}, stdout, stderr) of `gantry build` on the copy."""
    code, out, stdout, stderr = demo_build(tmp_path, monkeypatch, copy=copy)
    return code, written_bytes(out), stdout, stderr


def broken(*args, **kwargs):
    raise RuntimeError("it broke")


def test_key_on_writes_the_data(tmp_path, monkeypatch):
    copy, order = live(copy_samples(tmp_path)), []
    spy_on(monkeypatch, build, "write_confined", before=lambda roots, path, *args, **kw: order.append(path.name))
    code, files, stdout, _ = files_of(tmp_path, monkeypatch, copy)
    assert code == 0 and str(copy / "out" / FILE) in stdout.splitlines()
    assert order[-1] == FILE and order.index("lanes.html") < order.index("index.html") < order.index(FILE)
    data = ld.from_bytes(files[FILE])
    config = load_config(copy / "gantry.sample.toml")
    assert data.machines == tuple(config.machines) and data.sample and data.updated is None
    assert set(data.pages) == {path[6:-5] for path in files if path.startswith("sites/")}
    assert "lanes.html" in data.views and [tuple(link) for link in data.links] == [
        (link.label, link.address) for link in config.links]


def test_the_marker_is_written_after_it(tmp_path, monkeypatch):
    copy, order = live(copy_samples(tmp_path)), []
    spy_on(monkeypatch, build, "write_confined", before=lambda roots, path, *args, **kw: order.append(path.name))
    demo_build(tmp_path, monkeypatch, "--output-dir", str(tmp_path / "generation"), copy=copy)
    assert order[-1] == "build.json" and FILE in order


def test_the_data_draws_the_page_that_the_build_wrote(tmp_path, monkeypatch):
    copy = live(copy_samples(tmp_path))
    monkeypatch.setattr(stamp, "sample_dir", lambda: copy)
    config = load_config(copy / "gantry.sample.toml")
    result = build.build_all(config)
    written, _, _ = build.write_all(result)
    data = ld.from_bytes((copy / "out" / FILE).read_bytes())
    assert (data.stamp, data.look_back) == (result.stamp, written.look_back_newest)
    machines = lane_board.read_machines(config, result.roots, list(data.planning.sites), result.lanes.reference,
                                        answers=None)
    inputs = lane_board.lane_inputs(data.planning, config, result.roots, result.lanes.reference, machines,
                                    health_answers=None, last_read={}, last_with_sessions={}, heard_since=None)
    assert value_of(result, inputs) == value_of(written, written.lanes)


def test_key_off_writes_the_same_files(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    code, files, stdout, stderr = files_of(tmp_path, monkeypatch, copy)
    assert code == 0 and FILE not in files and FILE not in stdout + stderr
    path = copy / "gantry.sample.toml"
    path.write_bytes(path.read_bytes() + KEY.replace(b"true", b"false"))
    shutil.rmtree(copy / "out")
    assert files_of(tmp_path, monkeypatch, copy) == (code, files, stdout, stderr)


def test_the_key_changes_no_page(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    _, plain, _, _ = files_of(tmp_path, monkeypatch, copy)
    shutil.rmtree(copy / "out")
    _, files, _, _ = files_of(tmp_path, monkeypatch, live(copy))
    assert files.pop(FILE) and files == plain


@pytest.mark.parametrize("why", ["the key is off", "lanes.html failed"])
def test_an_old_data_file_is_removed(tmp_path, monkeypatch, why):
    copy = live(copy_samples(tmp_path))
    _, files, _, _ = files_of(tmp_path, monkeypatch, copy)
    assert FILE in files
    if why == "the key is off":
        replace_bytes(copy / "gantry.sample.toml", "live_pages = true", "live_pages = false")
    else:
        monkeypatch.setattr(build.lanes, "render_lanes", broken)
    code, files, stdout, stderr = files_of(tmp_path, monkeypatch, copy)
    assert code == (why != "the key is off") and FILE not in files and FILE not in stdout + stderr


@pytest.mark.parametrize("fault", ["the write", "the data"])
def test_a_write_fault_is_reported_and_the_rest_is_written(tmp_path, monkeypatch, fault):
    copy = live(copy_samples(tmp_path))
    _, good, _, _ = files_of(tmp_path, monkeypatch, copy)
    shutil.rmtree(copy / "out")
    if fault == "the write":
        block(copy / "out", FILE)
    else:
        monkeypatch.setattr(build.live_data, "to_bytes", broken)
    code, files, stdout, stderr = files_of(tmp_path, monkeypatch, copy)
    (line,) = [line for line in stderr.splitlines() if FILE in line]
    assert code == 1 and line.startswith(f"gantry: error: cannot write {FILE}: ")
    assert str(tmp_path) not in line and FILE not in stdout
    good.pop(FILE)
    assert files == good


def test_doc_states_the_lines():
    doc = " ".join((ROOT / "docs" / "worksite-page.md").read_bytes().decode("utf-8").split())
    for line in (build.LIVE_DATA_WRITE_ERROR.format(why="<reason>"), build.LIVE_DATA_REMOVE_ERROR.format(why="<reason>"),
                 build.LIVE_DATA_ERROR.format(type="<type>", message="<message>"),
                 build.LIVE_DATA_ERROR_BARE.format(type="<type>")):
        assert f"`gantry: error: {line}`" in doc
    for home in ("docs/worksite-page.md", "docs/config.md", "commands/build.md", "gantry/cli.py"):
        text = " ".join((ROOT / home).read_bytes().decode("utf-8").split())
        assert "live-data.json cannot be written or removed" in text, home


def test_a_file_that_cannot_be_removed_is_reported(tmp_path, monkeypatch):
    """It holds private text, so the operator must hear of it."""
    copy = copy_samples(tmp_path)
    block(copy / "out", FILE)
    code, files, _, stderr = files_of(tmp_path, monkeypatch, copy)
    (line,) = [line for line in stderr.splitlines() if FILE in line]
    assert code == 1 and line.startswith(f"gantry: error: cannot remove {FILE}: ") and str(tmp_path) not in line
    assert "index.html" in files
