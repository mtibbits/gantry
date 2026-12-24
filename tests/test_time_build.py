"""tools/time_build.py: a full build's times and its input's counts, nothing else (#171).

Every test runs on a samples copy (copy_samples), which holds STUCK markers,
checklists and plans, so the records read has work to time. The times in
test_counts_match_the_build come from an injected clock, so they are exact.
"""

import importlib
import os
import re
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

import pytest

import time_build
from helpers_config import copy_samples
from helpers_links import link_dir

from gantry.build import build_all
from gantry.config import load_config

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "time_build.py"
LINE_RE = re.compile(r"[a-z_]+(?: [a-z_]+)?:(?: (?:[a-z_]+|[0-9]+(?:\.[0-9]+)*))+")
NUMBER_RE = re.compile(r"[0-9]+(?:\.[0-9]+)*")


def _config(tmp_path):
    return copy_samples(tmp_path) / "gantry.sample.toml"


def _rows(out):
    """{label: [tokens]} for every line after the first."""
    rows = {}
    for line in out.splitlines()[1:]:
        label, _, rest = line.partition(":")
        rows[label] = rest.split()
    return rows


def _pairs(tokens):
    return dict(zip(tokens[::2], tokens[1::2]))


def test_output_is_fixed_words_and_numbers(tmp_path, capsys):
    config = _config(tmp_path)
    assert time_build.main(["--config", str(config), "--runs", "2", "--profile"]) == 0
    out, err = capsys.readouterr()
    assert err == ""
    lines = out.splitlines()
    assert lines[0] == "time_build 2"
    assert len(lines) > 10
    for line in lines[1:]:
        assert LINE_RE.fullmatch(line), line
        for token in re.split(r"[ :]+", line.strip()):
            if token and not NUMBER_RE.fullmatch(token):
                assert token in time_build.WORDS, token
    names = [site.name for site in build_all(load_config(config)).sites]
    assert names
    for name in names:
        assert name not in out
    assert "/" not in out and "\\" not in out and os.sep not in out


def _counted_clock():
    """A clock whose run k (four reads a run) advances 0.25 s a read, and 0.5 s in run 2: exact binary values."""
    reads = []

    def clock():
        run = len(reads) // 4
        step = 0.5 if run == 2 else 0.25
        reads.append(step)
        return sum(reads)

    return clock


def test_counts_match_the_build(tmp_path, capsys, monkeypatch):
    config = _config(tmp_path)
    monkeypatch.setattr(time_build, "clock", _counted_clock())
    assert time_build.main(["--config", str(config), "--runs", "2"]) == 0
    rows = _rows(capsys.readouterr().out)
    warm = rows["warm_s"]
    assert warm == ["0.75", "1.50"]
    assert rows["median_s"][0] == f"{statistics.median(float(x) for x in warm):.2f}"
    printed = {name: int(value) for name, value in _pairs(rows["counts"]).items()}

    result = build_all(load_config(config))
    planning = [site.planning_dir for site in result.sites if site.planning_dir is not None]
    issues = [issue for records in result.records.values() for issue in records.issues.values()]
    expected = {
        "sites": len(result.sites),
        "planning_dirs": len(planning),
        "not_read": sum(records.status == "not_read" for records in result.records.values()),
        "folders": len(issues),
        "linked": sum(len(records.skipped) for records in result.records.values()),
        "stuck": sum(issue.stuck.status == "present" for issue in issues),
        "stuck_listed": sum(issue.stuck.status == "listed" for issue in issues),
        "checklists": sum(issue.checklist.status == "present" for issue in issues),
        "plans_present": sum(issue.plan.status == "present" for issue in issues),
        "plans_listed": sum(issue.plan.status == "listed" for issue in issues),
    }
    assert printed == expected
    assert expected["folders"] > 0 and expected["stuck"] > 0


def test_time_build_counts_listed_stuck():
    """`stuck` counts the STUCK markers opened and present; `stuck_listed` the ones the portfolio
    JSON documents and the build did not read: not opened, or opened and unreadable (#202, #284)."""
    from types import SimpleNamespace

    from gantry import devagent_records as dr

    def folder(name, stuck_status):
        stuck = dr.Record(stuck_status, None, None)
        absent = dr.Record(dr.ABSENT, None, None)
        return dr.IssueRecords(name, stuck, absent, absent)

    issues = {"Issue-1": folder("Issue-1", dr.LISTED), "Issue-2": folder("Issue-2", dr.LISTED),
              "Issue-3": folder("Issue-3", dr.PRESENT), "Issue-4": folder("Issue-4", dr.ABSENT)}
    result = SimpleNamespace(sites=(), records={"a": dr.SiteRecords(dr.READ, None, issues, {})})
    got = time_build.counts(result)
    assert (got["stuck"], got["stuck_listed"], got["folders"]) == (1, 2, 4)


def test_span_table_names_live_functions(tmp_path, capsys):
    for _, module, function, _ in time_build.SPANS:
        assert callable(getattr(importlib.import_module(f"gantry.{module}"), function, None)), (module, function)
    config = _config(tmp_path)
    assert time_build.main(["--config", str(config), "--runs", "0", "--profile"]) == 0
    rows = _rows(capsys.readouterr().out)
    planning = [s for s in build_all(load_config(config)).sites if s.planning_dir is not None]
    assert planning
    assert int(_pairs(rows["span listing"])["calls"]) >= len(planning)
    assert int(_pairs(rows["span records_read"])["calls"]) == 1


def test_error_prints_the_type_only(tmp_path, capsys):
    assert time_build.main(["--config", str(tmp_path / "missing.toml")]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err == "time_build: ConfigError\n"


def _child(*args, cwd):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, env=env, capture_output=True, timeout=300)


def test_tree_argument_times_that_tree(tmp_path):
    config = _config(tmp_path)
    tree = tmp_path / "tree"
    shutil.copytree(ROOT / "gantry", tree / "gantry", ignore=shutil.ignore_patterns("__pycache__"))
    build = tree / "gantry" / "build.py"
    build.write_bytes(build.read_bytes() + b"\n\ndef build_all(config, **kwargs):\n    raise RuntimeError('tree')\n")
    ran = _child("--tree", str(tree), "--config", str(config), "--runs", "0", cwd=tmp_path)
    assert ran.returncode == 2
    assert ran.stdout == b""
    assert ran.stderr.decode("utf-8") == "time_build: RuntimeError\n"

    empty = tmp_path / "empty"
    empty.mkdir()
    ran = _child("--tree", str(empty), "--config", str(config), cwd=tmp_path)
    assert ran.returncode == 2
    assert ran.stderr.decode("utf-8") == "time_build: NoPackage\n"


def test_tree_argument_runs_a_copy_to_the_end(tmp_path):
    config = _config(tmp_path)
    tree = tmp_path / "tree"
    shutil.copytree(ROOT / "gantry", tree / "gantry", ignore=shutil.ignore_patterns("__pycache__"))
    ran = _child("--tree", str(tree), "--config", str(config), "--runs", "0", cwd=tmp_path)
    assert ran.returncode == 0, ran.stderr
    assert ran.stderr == b""
    lines = ran.stdout.decode("utf-8").splitlines()
    assert lines[0] == "time_build 2" and lines[2] == "runs: cold 1 warm 0"


def test_tree_whose_package_resolves_elsewhere_is_refused(tmp_path):
    """A tree whose gantry is a link to another checkout would time that checkout: refused."""
    config = _config(tmp_path)
    tree = tmp_path / "tree"
    tree.mkdir()
    link_dir(ROOT / "gantry", tree / "gantry")
    ran = _child("--tree", str(tree), "--config", str(config), "--runs", "0", cwd=tmp_path)
    assert ran.returncode == 2
    assert ran.stdout == b""
    assert ran.stderr.decode("utf-8") == "time_build: TreeMismatch\n"


@pytest.mark.parametrize("argv", [[], ["--config", "x", "--runs", "-1"]])
def test_usage_error_is_exit_2(argv, capsys):
    with pytest.raises(SystemExit) as raised:
        time_build.main(argv)
    assert raised.value.code == 2
