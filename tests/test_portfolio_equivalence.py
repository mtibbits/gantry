"""devagent's portfolio JSON as test data (#83): the tool that makes it, the gate and the fixture.

tests/fixtures/portfolio/written.json is the pinned devagent release's own
document over the WBS texts the parser tests read (#12 deleted Gantry's own). The
ungated tests read the committed bytes, so they run on every leg. The gated
tests run the pinned aggregator from a devagent checkout (GANTRY_DEVAGENT_DIR,
tests/helpers_devagent.py): they skip on Windows and locally without the
variable, and fail under CI without it.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import commit_check
import helpers_devagent as hd
import helpers_parallel as par
import helpers_portfolio as hp
import sample_portfolio as sp
import update_expected_leaves as ue
import week_plan_trees as wpt
from gantry import portfolio_json as pj
from gantry.portfolio_json import map_document, read_portfolio
from gantry.roots import directory_roots
from helpers_config import sample_projects, written_bytes
from helpers_docs import heading_anchors, markdown_text, section
from sample_roles import NO_WBS, READABLE, UNREADABLE
from test_devagent_contract import fake_checkout
from test_portfolio_json import _constants
from test_samples import ROOT, SAMPLES, git_work_tree, needs_git

# U1: what devagent says of the sample site whose WBS.md is not UTF-8.
MARSH_REASON = "WBS.md could not be read: UnicodeDecodeError: invalid continuation byte at byte 88"
# The fixture's totals, as the pinned aggregator wrote them.
FIXTURE_NODES = 274
FIXTURE_ENTRIES = 97
# The 13 sources the stopgap's tests read before #12 deleted it; `edges` is #83's own, `fires` #12's,
# `models` and `models_project` #14's, `est_json` #13's, `print_wide` and `print_tall` #208's.
EARLIER_SOURCES = 13
LATER_SOURCES = ("edges", "fires", "models", "models_project", "est_json", "print_wide", "print_tall")
# The fictional actuals file the sample tool copies into the sample devagent home (#25).
SAMPLE_ACTUALS = SAMPLES / "actuals" / "actuals.json"


def resolved(path):
    return Path(path).resolve()


def checkout_like(tmp_path, script):
    """A folder with a scripts/portfolio.sh of its own: enough for run_aggregator."""
    fake = tmp_path / "da"
    (fake / "scripts").mkdir(parents=True)
    (fake / "scripts" / "portfolio.sh").write_bytes(script)
    return fake


def needs_bash():
    if os.name == "nt":
        pytest.skip(hd.TOOLCHAIN)


# --- the gate (Task 2) ------------------------------------------------------------------------


def test_sample_document_goes_through_the_gate(tmp_path):
    tag, version = hd.read_pin()
    work = tmp_path / "work"
    work.mkdir()
    with pytest.raises(pytest.skip.Exception) as info:
        hp.build_sample_document(work, env={}, os_name="posix")
    assert str(info.value.msg) == hd.reason_unset(tag)
    with pytest.raises(pytest.fail.Exception) as info:
        hp.build_sample_document(work, env={"CI": "true"}, os_name="posix")
    assert str(info.value.msg) == hd.reason_unset(tag) + hd.CI_SUFFIX
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(pytest.fail.Exception) as info:
        hp.build_sample_document(work, env={"CI": "true", hd.VARIABLE: str(empty)}, os_name="posix")
    assert str(info.value.msg) == hd.NOT_CHECKOUT + hd.CI_SUFFIX
    other = fake_checkout(tmp_path / "other", "9.9.9")
    with pytest.raises(pytest.fail.Exception) as info:
        hp.build_sample_document(work, env={"CI": "true", hd.VARIABLE: str(other)}, os_name="posix")
    message = str(info.value.msg)
    assert "9.9.9" in message and tag in message and f"({version})" in message
    with pytest.raises(pytest.skip.Exception) as info:
        hp.build_sample_document(work, env={"CI": "true", hd.VARIABLE: str(other)}, os_name="nt")
    assert str(info.value.msg) == hd.TOOLCHAIN
    assert list(work.iterdir()) == []


# --- the tool (Task 2) ------------------------------------------------------------------------


def sample_tree(tmp_path, actuals=True):
    """A samples folder with a devagent config and, with `actuals`, a copy of the sample actuals file."""
    samples = tmp_path / "samples"
    (samples / "devagent").mkdir(parents=True)
    (samples / "devagent" / "config.toml").write_bytes(b'[project.a]\ndevdoc_dir = "../a"\n')
    if actuals:
        (samples / "actuals").mkdir()
        shutil.copyfile(SAMPLE_ACTUALS, samples / "actuals" / "actuals.json")
    return samples


def spy_aggregator(monkeypatch):
    calls = []

    def spy(devagent, cwd, da_home):
        calls.append((devagent, cwd, da_home))
        document = Path(da_home).joinpath(*sp.DOCUMENT)
        document.parent.mkdir(parents=True)
        document.write_bytes(b"{}\n")
        return document

    monkeypatch.setattr(sp, "run_aggregator", spy)
    return calls


def test_tool_resolves_relative_paths(tmp_path, monkeypatch, capsys):
    _, version = hd.read_pin()
    fake_checkout(tmp_path / "da", version)
    samples = sample_tree(tmp_path)
    calls = spy_aggregator(monkeypatch)
    monkeypatch.chdir(tmp_path)
    assert sp.main(["--devagent", "da", "--samples", "samples"]) == 0
    (call,) = calls
    assert all(Path(p).is_absolute() for p in call)
    assert [resolved(p) for p in call] == [
        resolved(tmp_path / "da"), resolved(samples / "devagent"), resolved(samples / "devagent" / "out")]
    out = samples / "devagent" / "out"
    assert (out / "config.toml").read_bytes() == (samples / "devagent" / "config.toml").read_bytes()
    assert (out / "home").is_dir()
    assert capsys.readouterr().out == "sample_portfolio: wrote devagent/out/portfolio/portfolio.json\n"


def test_devagent_defaults_to_the_variable_read_in_main(tmp_path, monkeypatch):
    _, version = hd.read_pin()
    checkout = fake_checkout(tmp_path / "da", version)
    samples = sample_tree(tmp_path)
    calls = spy_aggregator(monkeypatch)
    monkeypatch.setenv(hd.VARIABLE, str(checkout))
    assert sp.main(["--samples", str(samples)]) == 0
    assert resolved(calls[0][0]) == resolved(checkout)


def test_tool_usage_and_preflight_exit_2(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(hd.VARIABLE, raising=False)
    for argv in ([], ["--check", "--devagent", "x"], ["--fixtures", "--samples", "x", "--devagent", "x"]):
        with pytest.raises(SystemExit) as info:
            sp.main(argv)
        assert info.value.code == 2, argv
    capsys.readouterr()
    assert sp.main(["--devagent", str(tmp_path)]) == 2
    assert sp.main(["--fixtures", "--devagent", str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert err.count("sample_portfolio: --devagent is not a devagent checkout") == 2
    assert str(tmp_path) not in err
    # A checkout at another release stamps nothing with the pin.
    tag, _ = hd.read_pin()
    other = fake_checkout(tmp_path / "other", "9.9.9")
    assert sp.main(["--fixtures", "--check", "--devagent", str(other)]) == 2
    assert ue.main(["--check", "--devagent", str(other)]) == 2
    want = f"--devagent is devagent 9.9.9; tests/devagent.pin names {tag}"
    assert capsys.readouterr().err.splitlines() == [f"sample_portfolio: {want}", f"update_expected_leaves: {want}"]
    # No bash on PATH is a preflight failure too.
    _, version = hd.read_pin()
    checkout = fake_checkout(tmp_path / "da", version)
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    assert sp.main(["--devagent", str(checkout), "--samples", str(sample_tree(tmp_path))]) == 2
    assert "bash is not on PATH" in capsys.readouterr().err


def test_existing_out_is_deleted_only_when_git_ignores_it(tmp_path, monkeypatch):
    _, version = hd.read_pin()
    checkout = fake_checkout(tmp_path / "da", version)
    samples = sample_tree(tmp_path)
    spy_aggregator(monkeypatch)
    out = samples / "devagent" / "out"
    sp.make_sample(checkout, samples)
    (out / "kept.txt").write_bytes(b"x")
    # A second run would delete out/; outside a checkout git cannot say it is ignored.
    with pytest.raises(sp.Refused) as info:
        sp.make_sample(checkout, samples)
    assert "ignore" in str(info.value) and str(tmp_path) not in str(info.value)
    assert (out / "kept.txt").read_bytes() == b"x"


@needs_git
def test_real_sample_home_passes_the_guard():
    # .gitignore's out/ rule covers samples/devagent/out, and nothing in it is tracked.
    if not git_work_tree(ROOT):
        pytest.skip("the gantry root is not a git work tree")
    assert sp.guard_out(SAMPLES) == SAMPLES / "devagent" / "out"


def test_aggregator_failure_is_reported(tmp_path):
    needs_bash()
    fake = checkout_like(tmp_path, b"echo boom >&2\nexit 3\n")
    with pytest.raises(sp.Refused) as info:
        sp.run_aggregator(fake, tmp_path, tmp_path / "home")
    assert "exited 3" in str(info.value) and "boom" in str(info.value)
    # Exit 0 with no document is a failure too.
    (fake / "scripts" / "portfolio.sh").write_bytes(b"exit 0\n")
    with pytest.raises(sp.Refused) as info:
        sp.run_aggregator(fake, tmp_path, tmp_path / "home")
    assert "wrote no document" in str(info.value)


def test_aggregator_gets_five_names_the_cwd_and_no_argument(tmp_path, monkeypatch):
    needs_bash()
    script = (b'mkdir -p "$DA_HOME/portfolio"\n'
              b'env > "$DA_HOME/env.txt"\n'
              b'pwd -P > "$DA_HOME/pwd.txt"\n'
              b'echo "$#" > "$DA_HOME/argc.txt"\n'
              b'echo "{}" > "$DA_HOME/portfolio/portfolio.json"\n')
    checkout_like(tmp_path, script)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("GANTRY_PROBE", "must not reach the aggregator")
    monkeypatch.chdir(tmp_path)
    document = sp.run_aggregator("da", "cwd", "home")
    assert document.is_absolute() and resolved(document) == resolved(tmp_path / "home" / "portfolio" / "portfolio.json")
    names = {line.split("=", 1)[0] for line in (tmp_path / "home" / "env.txt").read_bytes().decode("utf-8").splitlines()}
    # bash sets these four itself.
    assert names - {"PWD", "OLDPWD", "SHLVL", "_"} == {"PATH", "HOME", "DA_HOME", "TZ", "LC_ALL"}
    env = dict(line.split("=", 1) for line in (tmp_path / "home" / "env.txt").read_bytes().decode("utf-8").splitlines())
    assert resolved(env["DA_HOME"]) == resolved(tmp_path / "home")
    assert resolved(env["HOME"]) == resolved(tmp_path / "home" / "home")
    assert (env["TZ"], env["LC_ALL"]) == ("UTC", "C.UTF-8")
    assert all(os.path.isabs(entry) for entry in env["PATH"].split(os.pathsep))
    assert resolved((tmp_path / "home" / "pwd.txt").read_bytes().decode("utf-8").strip()) == resolved(cwd)
    assert (tmp_path / "home" / "argc.txt").read_bytes() == b"0\n"
    # Nothing is written beside the aggregator's own files: not in the cwd, not in the checkout.
    assert list(cwd.iterdir()) == []
    assert [p.name for p in (tmp_path / "da" / "scripts").iterdir()] == ["portfolio.sh"]


def test_fixtures_mode_writes_or_checks(tmp_path, monkeypatch, capsys):
    _, version = hd.read_pin()
    checkout = fake_checkout(tmp_path / "da", version)
    monkeypatch.setattr(sp, "WRITTEN", tmp_path / "fx" / "written.json")
    monkeypatch.setattr(sp, "PROVENANCE", tmp_path / "fx" / "provenance.json")
    document = (json.dumps({"schema_version": "1.3", "generated_at": sp.FIXED_TIME, "projects": [],
                            "parse_report": []}) + "\n").encode("utf-8")
    monkeypatch.setattr(sp, "fixture_document", lambda devagent: document)
    monkeypatch.setattr(sp, "SAMPLES_WRITTEN", tmp_path / "fx" / "samples.json")
    monkeypatch.setattr(sp, "SAMPLES_PROVENANCE", tmp_path / "fx" / "samples_provenance.json")
    monkeypatch.setattr(sp, "sample_fixture_document", lambda devagent: document)
    argv = ["--fixtures", "--devagent", str(checkout)]
    assert sp.main(argv + ["--check"]) == 1
    assert capsys.readouterr().out.splitlines() == ["sample_portfolio: written.json: missing",
                                                    "sample_portfolio: provenance.json: missing",
                                                    "sample_portfolio: samples.json: missing",
                                                    "sample_portfolio: samples_provenance.json: missing"]
    assert not (tmp_path / "fx").exists()
    assert sp.main(argv) == 0
    assert sp.WRITTEN.read_bytes() == document
    assert sp.SAMPLES_WRITTEN.read_bytes() == document
    made = json.loads(sp.PROVENANCE.read_bytes().decode("utf-8"))
    assert list(made) == ["pin", "devagent_version", "schema_version", "generated_at", "sources", "step_models"]
    made = json.loads(sp.SAMPLES_PROVENANCE.read_bytes().decode("utf-8"))
    assert list(made) == ["pin", "devagent_version", "schema_version", "generated_at", "inputs"]
    capsys.readouterr()
    assert sp.main(argv + ["--check"]) == 0
    assert capsys.readouterr().out == "sample_portfolio: 4 fixture files match\n"
    sp.WRITTEN.write_bytes(document + b"\n")
    assert sp.main(argv + ["--check"]) == 1
    assert capsys.readouterr().out == "sample_portfolio: written.json: differs from what devagent writes\n"


# --- the sample actuals step (#25) -------------------------------------------------------------


def actuals_spy(monkeypatch):
    """spy_aggregator that also keeps the bytes of <da_home>/actuals.json as each run starts (None when
    the home has no such file)."""
    seen = []

    def spy(devagent, cwd, da_home):
        copied = Path(da_home) / "actuals.json"
        seen.append(copied.read_bytes() if copied.is_file() else None)
        document = Path(da_home).joinpath(*sp.DOCUMENT)
        document.parent.mkdir(parents=True)
        document.write_bytes(b"{}\n")
        return document

    monkeypatch.setattr(sp, "run_aggregator", spy)
    return seen


def test_sample_actuals_are_copied_with_the_run_time(tmp_path, monkeypatch):
    seen = actuals_spy(monkeypatch)
    source = json.loads(SAMPLE_ACTUALS.read_bytes().decode("utf-8"))
    assert source["generated_at"] == "2026-01-20T08:00:00Z"
    # The copy is in the devagent home when the aggregator starts: the sample, with the time given.
    samples = sample_tree(tmp_path / "given")
    sp.make_sample(tmp_path / "da", samples, now=datetime(2026, 2, 3, 4, 5, 6, tzinfo=timezone.utc))
    assert json.loads(seen[-1].decode("utf-8")) == {**source, "generated_at": "2026-02-03T04:05:06Z"}
    assert seen[-1] == sp.dumps(json.loads(seen[-1].decode("utf-8")))
    assert (samples / "devagent" / "out" / "actuals.json").read_bytes() == seen[-1]
    # The sample itself is read, never written.
    assert (samples / "actuals" / "actuals.json").read_bytes() == SAMPLE_ACTUALS.read_bytes()
    # A time in another zone is written in UTC, to the second, as devagent stamps the file.
    east = timezone(timedelta(hours=5, minutes=30))
    sp.make_sample(tmp_path / "da", sample_tree(tmp_path / "east"),
                   now=datetime(2026, 2, 3, 9, 35, 6, 999999, tzinfo=east))
    assert json.loads(seen[-1].decode("utf-8"))["generated_at"] == "2026-02-03T04:05:06Z"
    # With no time given it is the run's, so devagent never calls the copy stale.
    before = datetime.now(timezone.utc).replace(microsecond=0)
    sp.make_sample(tmp_path / "da", sample_tree(tmp_path / "run"))
    stamped = json.loads(seen[-1].decode("utf-8"))["generated_at"]
    assert re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", stamped)
    made = datetime.strptime(stamped, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    assert before <= made <= datetime.now(timezone.utc)
    # A time with no zone could mean any: refused, before anything is written.
    naive = sample_tree(tmp_path / "naive")
    with pytest.raises(ValueError, match="aware"):
        sp.make_sample(tmp_path / "da", naive, now=datetime(2026, 2, 3, 4, 5, 6))
    assert not (naive / "devagent" / "out").exists()
    # actuals=False: the home holds no actuals file, as before #25.
    bare = sample_tree(tmp_path / "bare")
    sp.make_sample(tmp_path / "da", bare, actuals=False, now=datetime(2026, 2, 3, tzinfo=timezone.utc))
    assert seen[-1] is None and len(seen) == 4
    assert sorted(p.name for p in (bare / "devagent" / "out").iterdir()) == ["config.toml", "home", "portfolio"]


FROZEN_STAMP_SCRIPT = """
import json, sys
from datetime import date
from clock import frozen_clock
with frozen_clock(date(2026, 2, 3)):
    import datetime, time
    import sample_portfolio as sp
    copied = json.loads(sp.sample_actuals(sys.argv[1]).decode("utf-8"))
    print(json.dumps({"datetime.now(utc)": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                      "time.time": time.time(), "stamp": copied["generated_at"]}))
"""


def test_actuals_stamp_is_the_system_clocks_under_a_frozen_clock(tmp_path):
    """The copy is stamped for devagent, which runs as a child process and reads the system clock. So the
    stamp is the system clock's whatever `datetime` and `time.time` say in the tool's own process: the
    demo's clone tests run the tool under tests/clock.py's frozen clock, and a stamp of a frozen day more
    than seven days back would be a stale copy to devagent."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "tools"), str(ROOT / "tests")])
    before = datetime.now(timezone.utc).replace(microsecond=0)
    ran = subprocess.run([sys.executable, "-P", "-B", "-c", FROZEN_STAMP_SCRIPT, str(sample_tree(tmp_path))],
                         cwd=tmp_path, env=env, capture_output=True, timeout=60)
    assert ran.returncode == 0, ran.stderr.decode("utf-8", "replace")
    values = json.loads(ran.stdout.decode("utf-8"))
    # The clock is frozen for the tool: both names the harness replaces give noon of the frozen day.
    assert values["datetime.now(utc)"] == "2026-02-03T12:00:00+00:00"
    assert values["time.time"] == datetime(2026, 2, 3, 12, tzinfo=timezone.utc).timestamp()
    # The stamp is not that day's: it is this moment's.
    stamped = datetime.strptime(values["stamp"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    assert before <= stamped <= datetime.now(timezone.utc)
    assert before - datetime(2026, 2, 3, 12, tzinfo=timezone.utc) > timedelta(days=7)


def test_unreadable_sample_actuals_are_refused(tmp_path, monkeypatch, capsys):
    _, version = hd.read_pin()
    checkout = fake_checkout(tmp_path / "da", version)
    seen = actuals_spy(monkeypatch)
    # No sample file: nothing is made, and the previous home stands.
    missing = sample_tree(tmp_path / "missing", actuals=False)
    with pytest.raises(sp.Refused) as info:
        sp.make_sample(checkout, missing)
    assert str(info.value).startswith("cannot read actuals/actuals.json in the samples folder: ")
    assert str(tmp_path) not in str(info.value) and tmp_path.as_posix() not in str(info.value)
    assert not (missing / "devagent" / "out").exists() and seen == []
    # A file that is not a JSON object, or not UTF-8.
    for name, data in (("text", b"not json\n"), ("list", b"[]\n"), ("bytes", b"\xff\xfe{}"), ("nan", b'{"a": NaN}\n')):
        samples = sample_tree(tmp_path / name)
        (samples / "actuals" / "actuals.json").write_bytes(data)
        with pytest.raises(sp.Refused) as info:
            sp.make_sample(checkout, samples)
        assert str(info.value) == "actuals/actuals.json in the samples folder is not a JSON object", name
        assert not (samples / "devagent" / "out").exists()
    assert seen == []
    # The tool says so in one line and exits 1; --without-actuals does not read the file.
    assert sp.main(["--devagent", str(checkout), "--samples", str(missing)]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err.count("\n") == 1
    assert captured.err.startswith("sample_portfolio: cannot read actuals/actuals.json in the samples folder: ")
    assert str(tmp_path) not in captured.err
    assert sp.main(["--devagent", str(checkout), "--samples", str(missing), "--without-actuals"]) == 0
    assert seen == [None]


def test_without_actuals_flag_rules(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(hd.VARIABLE, raising=False)
    # With --fixtures it is a usage error: the fixtures are made one way.
    for argv in (["--fixtures", "--without-actuals", "--devagent", "x"],
                 ["--fixtures", "--check", "--without-actuals", "--devagent", "x"]):
        with pytest.raises(SystemExit) as info:
            sp.main(argv)
        assert info.value.code == 2, argv
        assert capsys.readouterr().err.splitlines()[-1] == (
            "sample_portfolio: error: --without-actuals cannot be used with --fixtures"), argv
    _, version = hd.read_pin()
    checkout = fake_checkout(tmp_path / "da", version)
    seen = actuals_spy(monkeypatch)
    # Alone: the sample devagent home gets no actuals.json. Without the flag it does.
    bare = sample_tree(tmp_path / "bare")
    assert sp.main(["--devagent", str(checkout), "--samples", str(bare), "--without-actuals"]) == 0
    assert not (bare / "devagent" / "out" / "actuals.json").exists() and seen == [None]
    plain = sample_tree(tmp_path / "plain")
    assert sp.main(["--devagent", str(checkout), "--samples", str(plain)]) == 0
    assert (plain / "devagent" / "out" / "actuals.json").is_file() and seen[-1] is not None
    assert capsys.readouterr().out == "sample_portfolio: wrote devagent/out/portfolio/portfolio.json\n" * 2
    flat = " ".join(sp.__doc__.split())
    assert "--without-actuals" in flat and "samples/actuals/actuals.json" in flat


def wired_aggregator(monkeypatch, usable=True):
    """An aggregator that answers as devagent does of the home it is given: with a usable actuals.json
    there, a wired document naming the file's time; else one actuals_unavailable entry naming the file.
    `usable` None is a document that says neither: no entry, and no actuals file named."""
    homes = []

    def aggregator(devagent, cwd, da_home):
        homes.append(sp.home_text(da_home))
        made = hp.document(hp.project("alpha", hp.node("A", issue="Issue-1")))
        copied = Path(da_home) / "actuals.json"
        if usable and copied.is_file():
            at = json.loads(copied.read_bytes().decode("utf-8"))["generated_at"]
            made = hp.with_actuals(made, {("alpha", "Issue-1"): hp.slot()}, generated_at=at)
        elif usable is None:
            made = hp.with_actuals(made, {}, generated_at=None)
        else:
            made = hp.unavailable(hp.with_actuals(made, {}, generated_at=None),
                                  hp.ACTUALS_STALE.format(path=f"{homes[-1]}/actuals.json"))
        document = Path(da_home).joinpath(*sp.DOCUMENT)
        document.parent.mkdir(parents=True)
        document.write_bytes(sp.dumps(made))
        return document

    monkeypatch.setattr(sp, "run_aggregator", aggregator)
    return homes


def test_sample_fixture_fixes_the_actuals_time(tmp_path, monkeypatch):
    """--fixtures: the sample document's actuals time is fixed like its own, so --check repeats."""
    wired_aggregator(monkeypatch)
    doc = json.loads(sp.sample_fixture_document(tmp_path / "da").decode("utf-8"))
    assert doc["generated_at"] == sp.FIXED_TIME == "2026-01-12T09:30:00Z"
    assert doc["actuals"] == {"actuals_version": "1.0", "generated_at": sp.FIXED_TIME, "unassigned": []}
    assert doc["projects"][0]["issues"] == [{"issue": "Issue-1", "actuals": hp.slot()}]
    # The first form keeps devagent's document, with the time the copy was given.
    copy = hp.copy_samples(tmp_path / "copy", document=False)
    kept = json.loads(sp.make_sample(tmp_path / "da", copy, now=datetime(2026, 2, 3, 4, 5, 6, tzinfo=timezone.utc))
                      .read_bytes().decode("utf-8"))
    assert kept["actuals"]["generated_at"] == "2026-02-03T04:05:06Z"


def test_sample_fixture_refuses_unavailable_actuals(tmp_path, monkeypatch, capsys):
    """--fixtures writes no sample document devagent made without the sample actuals."""
    homes = wired_aggregator(monkeypatch, usable=False)
    with pytest.raises(sp.Refused) as info:
        sp.sample_fixture_document(tmp_path / "da")
    assert str(info.value) == (
        "devagent did not take the sample actuals: devagent-home/actuals.json was generated at "
        "2026-01-01T00:00:00Z, more than 7 days before this document; actuals are empty; run /devagent:actuals")
    assert len(homes) == 1 and homes[0] not in str(info.value)
    # A document with no such entry that names no actuals file either is refused too.
    wired_aggregator(monkeypatch, usable=None)
    with pytest.raises(sp.Refused) as info:
        sp.sample_fixture_document(tmp_path / "da")
    assert str(info.value) == "devagent did not take the sample actuals: the document names no actuals file"
    homes = wired_aggregator(monkeypatch, usable=False)
    # The tool exits 1 and writes none of the four files.
    _, version = hd.read_pin()
    checkout = fake_checkout(tmp_path / "pinned", version)
    for name in ("WRITTEN", "PROVENANCE", "SAMPLES_WRITTEN", "SAMPLES_PROVENANCE"):
        monkeypatch.setattr(sp, name, tmp_path / "fx" / getattr(sp, name).name)
    monkeypatch.setattr(sp, "fixture_document", lambda devagent: b"{}\n")
    assert sp.main(["--fixtures", "--devagent", str(checkout)]) == 1
    assert capsys.readouterr().err.startswith("sample_portfolio: devagent did not take the sample actuals: ")
    assert not (tmp_path / "fx").exists()


def test_first_form_warns_when_devagent_took_no_actuals(tmp_path, monkeypatch, capsys):
    """The first form keeps devagent's document whatever it holds, and exits 0. When the sample actuals
    were asked for and the document holds an actuals_unavailable entry, one line on stderr says so."""
    _, version = hd.read_pin()
    checkout = fake_checkout(tmp_path / "pinned", version)
    wrote = "sample_portfolio: wrote devagent/out/portfolio/portfolio.json\n"
    homes = wired_aggregator(monkeypatch, usable=False)
    samples = sample_tree(tmp_path / "refused")
    assert sp.main(["--devagent", str(checkout), "--samples", str(samples)]) == 0
    captured = capsys.readouterr()
    assert captured.out == wrote
    assert captured.err == ("sample_portfolio: warning: devagent did not take the sample actuals; the document "
                            "holds none, and its parse_report says why\n")
    # The document is devagent's own, its entry and that entry's path included; the warning names no path.
    document = samples / "devagent" / "out" / "portfolio" / "portfolio.json"
    report = json.loads(document.read_bytes().decode("utf-8"))["parse_report"]
    assert [entry["kind"] for entry in report] == ["actuals_unavailable"] and homes[0] in report[0]["message"]
    assert homes[0] not in captured.err and "actuals.json" not in captured.err
    # --without-actuals asked for that very document: nothing to warn of.
    assert sp.main(["--devagent", str(checkout), "--samples", str(sample_tree(tmp_path / "bare")),
                    "--without-actuals"]) == 0
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == (wrote, "")
    # devagent took the copy: no warning.
    wired_aggregator(monkeypatch)
    assert sp.main(["--devagent", str(checkout), "--samples", str(sample_tree(tmp_path / "taken"))]) == 0
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == (wrote, "")


# --- the fixtures' placeholder for devagent's home path (#213) --------------------------------

def test_fixture_home_path_is_replaced(tmp_path):
    home = tmp_path / "throwaway" / "da"
    text = sp.home_text(home)  # DA_HOME as run_aggregator passes it, which devagent echoes
    assert text == sp.posix(Path(os.path.abspath(home))) and commit_check.ABSOLUTE_START_RE.match(text)
    path = f"{text}/actuals.json"
    doc = hp.document(hp.project("alpha", hp.node("A")), hp.project("beta", hp.node("B")),
                      report=[("alpha", 1, "parser_note", "kept as written")])
    doc = hp.unavailable(doc, hp.ACTUALS_MISSING.format(path=path), projects=["alpha"])
    doc = hp.unavailable(doc, hp.ACTUALS_STALE.format(path=path), projects=["beta"])
    before = json.loads(sp.dumps(doc))
    assert sp.fix_home_path(doc, home) is doc
    # Both messages start with the placeholder, and the rest of each message is as devagent wrote it.
    assert sp.ACTUALS_PLACEHOLDER == "devagent-home/actuals.json"
    assert [e["message"] for e in doc["parse_report"] if e["kind"] == "actuals_unavailable"] == [
        "devagent-home/actuals.json does not exist; actuals are empty; run /devagent:actuals",
        "devagent-home/actuals.json was generated at 2026-01-01T00:00:00Z, more than 7 days before this document; "
        "actuals are empty; run /devagent:actuals"]
    # The entry count, every other entry and every other field are unchanged.
    assert len(doc["parse_report"]) == len(before["parse_report"]) == 5
    for now, then in zip(doc["parse_report"], before["parse_report"]):
        if then["kind"] == "actuals_unavailable":
            assert now == {**then, "message": sp.ACTUALS_PLACEHOLDER + then["message"].removeprefix(path)}
        else:
            assert now == then
    assert {key: value for key, value in doc.items() if key != "parse_report"} == {
        key: value for key, value in before.items() if key != "parse_report"}
    assert text not in sp.dumps(doc).decode("utf-8")
    # A home path left anywhere else is refused, in a text that names no path: in another kind's message,
    # in a project's reason, or a second time in an actuals message.
    for spoil in (lambda d: d["parse_report"][-1].update(message=f"see {text}/state"),
                  lambda d: d["projects"][0].update(status_reason=f"{text}/x"),
                  lambda d: d["parse_report"][0].update(message=f"{path} is not {text}/other")):
        spoiled = json.loads(sp.dumps(before))
        spoil(spoiled)
        with pytest.raises(sp.Refused) as info:
            sp.fix_home_path(spoiled, home)
        assert str(info.value) == "devagent's home path would reach a fixture"
    # An actuals message that does not name the home's file is refused too: nothing passes unreplaced.
    for message in ("somewhere/actuals.json does not exist", f"{text}-other/actuals.json does not exist",
                    "devagent-home/actuals.json does not exist; actuals are empty; run /devagent:actuals"):
        spoiled = json.loads(sp.dumps(before))
        spoiled["parse_report"][0]["message"] = message
        with pytest.raises(sp.Refused) as info:
            sp.fix_home_path(spoiled, home)
        assert str(info.value) == "an actuals_unavailable message does not name devagent's home path"
    # A document with no such entry (devagent before 3.5.0, or one built without actuals) is left as it is.
    plain = hp.document(hp.project("alpha", hp.node("A")))
    assert sp.fix_home_path(json.loads(sp.dumps(plain)), home) == plain
    # The tool's rule, narrowed: the sample document of the first form is devagent's own.
    flat = " ".join(sp.__doc__.split())
    assert "No absolute path reaches a file --fixtures writes" in flat
    assert "No absolute path reaches any file this tool writes" not in flat
    assert "name the sample home's actuals.json by its absolute path" in flat and sp.ACTUALS_PLACEHOLDER in flat
    assert "made with --without-actuals" in flat


# From schema 1.6 a message names no path (devagent #1271) and is kept as written; one leg per case (Issue-123).
@pytest.mark.parametrize("leg", ["kept-at-1.6", "home-path-at-1.6", "lead-at-1.5", "version-1.x", "no-version",
                                 "version-not-a-string"])
def test_fixture_home_path_from_1_6(tmp_path, leg):
    home = tmp_path / "throwaway" / "da"
    text = sp.home_text(home)
    doc = hp.document(hp.project("alpha", hp.node("A")), hp.project("beta", hp.node("B")),
                      report=[("alpha", 1, "parser_note", "kept as written")])
    doc = hp.unavailable(doc, hp.LEAD_MISSING, projects=["alpha"], cause="missing")
    doc = hp.unavailable(doc, hp.LEAD_STALE, projects=["beta"], cause="stale")
    if leg == "kept-at-1.6":
        doc = hp.with_version(doc, "1.6")
        before = sp.dumps(doc)
        assert sp.fix_home_path(doc, home) is doc
        assert sp.dumps(doc) == before
        return
    if leg == "home-path-at-1.6":
        doc = hp.with_version(doc, "1.6")
        doc["parse_report"][-1]["message"] = hp.ACTUALS_STALE.format(path=f"{text}/actuals.json")
        with pytest.raises(sp.Refused) as info:
            sp.fix_home_path(doc, home)
        assert str(info.value) == "devagent's home path would reach a fixture"
        return
    # Every other document keeps the pre-1.6 rule, a malformed version included: a message with no home path is refused.
    if leg == "no-version":
        del doc["schema_version"]
    else:
        doc = hp.with_version(doc, {"lead-at-1.5": "1.5", "version-1.x": "1.x", "version-not-a-string": 7}[leg])
    with pytest.raises(sp.Refused) as info:
        sp.fix_home_path(doc, home)
    assert str(info.value) == "an actuals_unavailable message does not name devagent's home path"


def test_fixture_version_rule_is_the_readers():
    # The tool imports no gantry, so it copies the reader's version form and the minor of #1271.
    assert sp.VERSION_RE.pattern == pj.VERSION_RE.pattern
    assert sp.PATHLESS_MINOR == pj.CAUSE_MINOR


def test_fixture_documents_carry_the_placeholder(tmp_path, monkeypatch):
    """Both --fixtures documents go through fix_home_path; the sample document of the first form does not.
    The sample fixture then refuses the entry (#25): its refusal names the file by the placeholder."""
    homes = []

    def aggregator(devagent, cwd, da_home):
        homes.append(sp.home_text(da_home))
        made = hp.unavailable(hp.document(hp.project("alpha", hp.node("A"))),
                              hp.ACTUALS_MISSING.format(path=f"{homes[-1]}/actuals.json"))
        document = Path(da_home).joinpath(*sp.DOCUMENT)
        document.parent.mkdir(parents=True)
        document.write_bytes(sp.dumps(made))
        return document

    monkeypatch.setattr(sp, "run_aggregator", aggregator)
    want = "devagent-home/actuals.json does not exist; actuals are empty; run /devagent:actuals"
    data = sp.fixture_document(tmp_path / "da")
    doc = json.loads(data.decode("utf-8"))
    assert [e["message"] for e in doc["parse_report"] if e["kind"] == "actuals_unavailable"] == [want]
    assert doc["generated_at"] == sp.FIXED_TIME and homes[-1] not in data.decode("utf-8")
    with pytest.raises(sp.Refused) as info:
        sp.sample_fixture_document(tmp_path / "da")
    assert str(info.value) == f"devagent did not take the sample actuals: {want}" and homes[-1] not in str(info.value)
    assert len(homes) == 2 and all(commit_check.ABSOLUTE_START_RE.match(home) for home in homes)
    # The first form keeps devagent's document: made without the sample actuals, its message names the
    # sample home by its absolute path.
    copy = hp.copy_samples(tmp_path / "copy", document=False)
    kept = json.loads(sp.make_sample(tmp_path / "da", copy, actuals=False).read_bytes().decode("utf-8"))
    assert [e["message"] for e in kept["parse_report"] if e["kind"] == "actuals_unavailable"] == [
        hp.ACTUALS_MISSING.format(path=f"{homes[-1]}/actuals.json")]
    assert homes[-1] == sp.home_text(copy / "devagent" / "out")


# --- the written fixture (Task 2) -------------------------------------------------------------


def test_fixture_sources_are_listed(tmp_path):
    assert list(sp.FIXTURE_SOURCES) == ["cycle", "empty", "fences", "ids", "nesting", "not_utf8", "page", "priority",
                                        "refs", "rows", "states", "est", "h_values", "edges", "fires", "models",
                                        "models_project", "est_json", "print_wide", "print_tall"]
    assert sp.FIXTURE_SOURCES["fires"] == "tests/fixtures/portfolio/fires.md"
    for name, source in sp.FIXTURE_SOURCES.items():
        assert (ROOT / source).is_file(), name
    assert sp.FIXTURE_SOURCES["est"] == "tests/fixtures/inputs/est.md"
    assert sp.FIXTURE_SOURCES["h_values"] == "tests/fixtures/attention/h_values.md"
    assert sp.FIXTURE_SOURCES["edges"] == "tests/fixtures/portfolio/edges.md"
    assert b"\r" not in (ROOT / sp.FIXTURE_SOURCES["edges"]).read_bytes()


def test_written_fixture_shape():
    tag, version = hd.read_pin()
    raw = sp.WRITTEN.read_bytes()
    assert raw.endswith(b"}\n") and b"\r" not in raw
    doc = hp.written_doc()
    assert hp.written_doc() is not doc
    assert [p["project"] for p in doc["projects"]] == list(sp.FIXTURE_SOURCES)
    assert len(doc["projects"]) == 20
    assert sum(len(p["nodes"]) for p in doc["projects"]) == FIXTURE_NODES
    assert len(doc["parse_report"]) == FIXTURE_ENTRIES
    # Each project has one actuals_unavailable entry at the pin (#213), counted in every total below.
    # The 13 earlier sources give 122 nodes and 59 entries; `fires` adds 8 nodes and 16 entries (#12).
    assert sum(len(p["nodes"]) for p in doc["projects"] if p["project"] not in LATER_SOURCES) == 122
    assert sum(e["project"] not in LATER_SOURCES for e in doc["parse_report"]) == 59
    assert sum(len(p["nodes"]) for p in doc["projects"] if p["project"] == "fires") == 8
    assert sum(e["project"] == "fires" for e in doc["parse_report"]) == 16
    # `models` and `models_project` (#14): 8 nodes and 2 bad_model entries each, 3 entries in all.
    for name in ("models", "models_project"):
        assert sum(len(p["nodes"]) for p in doc["projects"] if p["project"] == name) == 8
        assert sum(e["project"] == name for e in doc["parse_report"]) == 3
        assert sum(e["project"] == name and e["kind"] == "bad_model" for e in doc["parse_report"]) == 2
    assert doc["generated_at"] == sp.FIXED_TIME == "2026-01-12T09:30:00Z"
    by_name = {p["project"]: p for p in doc["projects"]}
    assert by_name["not_utf8"]["status"] == "unreadable"
    assert by_name["not_utf8"]["status_reason"].startswith("WBS.md could not be read: UnicodeDecodeError")
    assert {p["status"] for p in doc["projects"] if p["project"] != "not_utf8"} == {"read"}
    made = json.loads(sp.PROVENANCE.read_bytes().decode("utf-8"))
    assert list(made) == ["pin", "devagent_version", "schema_version", "generated_at", "sources", "step_models"]
    assert (made["pin"], made["devagent_version"]) == (tag, version)
    assert (made["schema_version"], made["generated_at"]) == (doc["schema_version"], sp.FIXED_TIME)
    assert made["sources"] == dict(sp.FIXTURE_SOURCES)
    assert made["step_models"] == sp.FIXTURE_STEP_MODELS == {"models_project": {"checking": "opus"}}
    earlier = [s for s in made["sources"].values() if not s.startswith("tests/fixtures/portfolio/")]
    assert len(earlier) == EARLIER_SOURCES and all((ROOT / s).is_file() for s in made["sources"].values())
    for path in (sp.WRITTEN, sp.PROVENANCE):
        assert commit_check.path_form_hits(path.read_bytes().decode("utf-8")) == [], path.name


PLACEHOLDER_MESSAGE = "devagent-home/actuals.json does not exist; actuals are empty; run /devagent:actuals"


def absolute_texts(doc):
    """The report messages and status reasons of a document that start as an absolute path does."""
    texts = [e["message"] for e in doc["parse_report"]]
    texts += [p["status_reason"] for p in doc["projects"] if p["status_reason"] is not None]
    return [text for text in texts if commit_check.ABSOLUTE_START_RE.match(text)]


def absolute_actuals(doc):
    """The strings of a document's actuals (its top-level object, each project's field and each issue's
    slot: a session's folder, a working directory, an event's source ...) that start as an absolute path does."""
    parts = [doc["actuals"], [p["actuals"] for p in doc["projects"]],
             [item["actuals"] for p in doc["projects"] for item in p["issues"]]]
    return [text for _, text in commit_check.walk_strings(parts) if commit_check.ABSOLUTE_START_RE.match(text)]


def test_committed_fixtures_hold_no_absolute_path():
    """At schema 1.3 the fixture aggregator runs with no actuals.json in its throwaway home, so every
    project gets one actuals_unavailable entry whose message starts with that home's path. written.json
    carries the tool's placeholder instead (#213), and the stored trees leave the kind out. The sample
    document is made with the sample actuals (#25), so it has no such entry; the document derived from
    it without actuals carries the placeholder too."""
    # commit_check.path_form_hits cannot be this guard: a temporary folder's path is none of its forms.
    temporary = "/" + "tmp/portfolio-fixture-x/da/actuals.json does not exist"
    assert commit_check.path_form_hits(temporary) == [] and commit_check.ABSOLUTE_START_RE.match(temporary)
    assert absolute_texts({"projects": [], "parse_report": [{"message": temporary}]}) == [temporary]
    for name, doc, count in (("written.json", hp.written_doc(), 20),
                             ("samples.json without actuals", hp.without_actuals(hp.sample_doc()), 6)):
        unavailable = [e for e in doc["parse_report"] if e["kind"] == "actuals_unavailable"]
        # Exactly one per project, in project order, with no line and the committed text.
        assert [e["project"] for e in unavailable] == [p["project"] for p in doc["projects"]], name
        assert len(unavailable) == count, name
        assert [(e["source_line"], e["message"]) for e in unavailable] == [(None, PLACEHOLDER_MESSAGE)] * count, name
        assert absolute_texts(doc) == [], name
        # The documents are wired, with nothing in any slot: the aggregator found no actuals file.
        assert "actuals" in doc and doc["actuals"] is None, name
        slots = [item["actuals"] for p in doc["projects"] for item in p["issues"]]
        assert slots and all(slot is None for slot in slots), name
    assert PLACEHOLDER_MESSAGE == hp.ACTUALS_MISSING.format(path=sp.ACTUALS_PLACEHOLDER)
    # samples.json: devagent took the sample actuals, so no entry names the file; the time is the fixed
    # one, 16 slots are filled, and no string of the actuals starts as an absolute path does.
    doc = hp.sample_doc()
    assert [e for e in doc["parse_report"] if e["kind"] == "actuals_unavailable"] == []
    assert doc["actuals"]["generated_at"] == doc["generated_at"] == sp.FIXED_TIME
    assert sum(item["actuals"] is not None for p in doc["projects"] for item in p["issues"]) == 16
    assert absolute_texts(doc) == [] and absolute_actuals(doc) == []
    planted = hp.sample_doc()
    planted["actuals"]["unassigned"][0]["cwd"] = temporary
    planted["projects"][0]["issues"][2]["actuals"]["sessions"][0]["cwd_slug"] = temporary
    assert absolute_actuals(planted) == [temporary, temporary]
    # The stored trees (#197) are made by tools/week_plan_trees.py (#206): it leaves the kind out.
    trees = hp._parsed(hp.TREES)["trees"]
    assert len(trees) == 16 and sum(len(tree["projects"]) for tree in trees.values()) == 33
    for key, tree in trees.items():
        assert [e for e in tree["parse_report"] if e["kind"] == "actuals_unavailable"] == [], key
        assert absolute_texts(tree) == [], key
    # No snapshot holds the kind: the reader consumes it.
    snapshots = sorted(ue.OUT.rglob("*.json"))
    assert len(snapshots) == 26
    for path in snapshots:
        snapshot = json.loads(path.read_bytes().decode("utf-8"))
        assert all(kind != "actuals_unavailable" for _, kind, _ in snapshot["devagent"]), path.name
        assert not [text for _, _, text in snapshot["report"] + snapshot["devagent"]
                    if commit_check.ABSOLUTE_START_RE.match(text)], path.name


# --- gated: the pinned aggregator -------------------------------------------------------------


def test_written_fixture_regenerates():
    # --check compares written.json, provenance.json, samples.json and samples_provenance.json,
    # with one aggregator run per document.
    checkout = hd.require_devagent()
    assert sp.main(["--fixtures", "--check", "--devagent", str(checkout)]) == 0


def test_written_fixture_passes_devagents_checker():
    checkout = hd.require_devagent()
    checker = checkout / "scripts" / "lib" / "portfolio-check.py"
    ran = subprocess.run([sys.executable, str(checker), str(sp.WRITTEN)], capture_output=True)
    assert ran.returncode == 0, ran.stderr.decode("utf-8", "replace")


def test_samples_fixture_passes_devagents_checker():
    checkout = hd.require_devagent()
    checker = checkout / "scripts" / "lib" / "portfolio-check.py"
    ran = subprocess.run([sys.executable, str(checker), str(sp.SAMPLES_WRITTEN)], capture_output=True)
    assert ran.returncode == 0, ran.stderr.decode("utf-8", "replace")


def test_sample_document_shape(sample_document):
    document, copy = sample_document
    doc = json.loads(document.read_bytes().decode("utf-8"))
    assert [p["project"] for p in doc["projects"]] == sample_projects()
    assert len(doc["projects"]) == 6
    status = {p["project"]: (p["status"], p["status_reason"]) for p in doc["projects"]}
    assert {status[site] for site in READABLE} == {("read", None)}
    assert status[NO_WBS][0] == "no_wbs" and status[NO_WBS][1]
    assert status[UNREADABLE] == ("unreadable", MARSH_REASON)
    # The sample document is devagent's own, made with the sample actuals in the sample home (#25): no
    # entry says the file is unavailable, so none names it, and the document holds no absolute path.
    assert [e for e in doc["parse_report"] if e["kind"] == "actuals_unavailable"] == []
    text = sp.dumps(doc).decode("utf-8")
    assert sp.home_text(copy / "devagent" / "out") not in text
    assert commit_check.path_form_hits(text) == []
    assert absolute_texts(doc) == [] and absolute_actuals(doc) == []


def test_aggregator_writes_only_under_out(sample_document):
    document, copy = sample_document
    out = copy / "devagent" / "out"
    assert document == out / "portfolio" / "portfolio.json"
    inside = sorted(p.relative_to(out).as_posix() for p in out.rglob("*"))
    assert inside == ["actuals.json", "config.toml", "home", "portfolio", "portfolio/portfolio.json"]
    assert (out / "config.toml").read_bytes() == (SAMPLES / "devagent" / "config.toml").read_bytes()
    # actuals.json is the tool's copy of the sample (#25): the same but for its time.
    copied = json.loads((out / "actuals.json").read_bytes().decode("utf-8"))
    source = json.loads(SAMPLE_ACTUALS.read_bytes().decode("utf-8"))
    assert {**copied, "generated_at": source["generated_at"]} == source and copied != source
    # Everything else is the samples as committed: no file added, changed or removed.
    rest = {rel: data for rel, data in written_bytes(copy).items() if not rel.startswith("devagent/out/")}
    # The real tree is walked outside its out folders: another worker may be building one (#240).
    # A file named out is dropped too, as copy_samples leaves it out of the copy.
    real = par.walk_outside_out(SAMPLES)
    source = {p.relative_to(SAMPLES).as_posix(): p.read_bytes() for p in real if p.is_file() and p.name != "out"}
    assert rest == source and len(rest) >= 10
    folders = {p.relative_to(copy).as_posix() for p in copy.rglob("*") if p.is_dir()}
    kept = {p.relative_to(SAMPLES).as_posix() for p in real if p.is_dir()}
    assert folders - {"devagent/out", "devagent/out/home", "devagent/out/portfolio"} == kept


def test_sample_actuals_are_usable(sample_document):
    """The pinned aggregator takes the sample actuals the tool put in the sample home (#25): it says
    nothing against the file and fills every slot the sample names, as written."""
    document, copy = sample_document
    doc = json.loads(document.read_bytes().decode("utf-8"))
    source = json.loads(SAMPLE_ACTUALS.read_bytes().decode("utf-8"))
    assert [e for e in doc["parse_report"] if e["kind"] == "actuals_unavailable"] == []
    named = {(row["project"], row["issue"]): row["actuals"] for row in source["issues"]}
    slots = {(p["project"], item["issue"]): item["actuals"] for p in doc["projects"] for item in p["issues"]}
    assert len(named) == 16 and {key: slots.get(key) for key in named} == named
    assert {key for key, slot in slots.items() if slot is not None} == set(named)
    # Each project's field and the top-level object are the file's too, with the time the copy was given.
    assert {p["project"]: p["actuals"] for p in doc["projects"]} == {
        row["project"]: row["actuals"] for row in source["projects"]}
    copied = json.loads((copy / "devagent" / "out" / "actuals.json").read_bytes().decode("utf-8"))
    assert doc["actuals"] == {"actuals_version": "1.0", "generated_at": copied["generated_at"],
                              "unassigned": source["unassigned"]}
    assert copied["generated_at"] != source["generated_at"]
    # The reader takes the document: wired, nothing reported, and the sample's two hosts.
    got = read_portfolio(directory_roots([copy]), document)
    assert got.actuals.wired is True and got.actuals.report == () and set(got.actuals.issues) == set(named)
    assert sorted({host for issue in got.actuals.issues.values() for host in issue.hosts}) == ["gannet", "tern"]


def test_without_actuals_tool_matches_derived(tmp_path, capsys):
    """The sample document without actuals is derived (hp.without_actuals), never committed. The tool's
    own --without-actuals document is that one, once the path its messages name and its time are written
    as a fixture's."""
    checkout = hd.require_devagent()
    copy = hp.copy_samples(tmp_path, document=False)
    assert sp.main(["--devagent", str(checkout), "--samples", str(copy), "--without-actuals"]) == 0
    capsys.readouterr()
    out = copy / "devagent" / "out"
    assert not (out / "actuals.json").exists()
    doc = json.loads(out.joinpath(*sp.DOCUMENT).read_bytes().decode("utf-8"))
    # devagent's own document: each project's message names the sample home's file by its absolute path.
    path = f"{sp.home_text(out)}/actuals.json"
    unavailable = [e for e in doc["parse_report"] if e["kind"] == "actuals_unavailable"]
    assert [e["project"] for e in unavailable] == sample_projects()
    assert [e["message"] for e in unavailable] == [hp.ACTUALS_MISSING.format(path=path)] * 6
    assert commit_check.ABSOLUTE_START_RE.match(path) and doc["generated_at"] != sp.FIXED_TIME
    sp.fix_home_path(doc, out)
    doc["generated_at"] = sp.FIXED_TIME
    derived = hp.without_actuals(hp.sample_doc())
    assert doc == derived and sp.dumps(doc) == sp.dumps(derived)
    # Not the committed document: that one holds the sample actuals.
    assert doc != hp.sample_doc()


# --- the expected-leaves snapshots (Task 6) --------------------------------------------------

SNAPSHOT_KEYS = ["pin", "schema_version", "site", "status", "reason", "nodes", "links", "held_out", "report",
                 "devagent"]
NODE_KEYS = ["line", "row", "key", "issue", "outline", "title", "glyph", "state", "open", "priority", "epic",
             "parent", "meta", "depends_on", "rank", "est", "h", "satisfies", "objective", "models"]


def committed(name, fixture=False):
    path = (ue.FIXTURE_OUT if fixture else ue.OUT) / f"{name}.json"
    return json.loads(path.read_bytes().decode("utf-8"))


def test_snapshot_set_is_the_sample_config():
    tag, _ = hd.read_pin()
    assert sorted(p.name for p in ue.OUT.iterdir()) == sorted(
        [f"{site}.json" for site in sample_projects()] + ["fixture"])
    assert len(sample_projects()) == 6
    assert sorted(p.name for p in ue.FIXTURE_OUT.iterdir()) == sorted(f"{name}.json" for name in sp.FIXTURE_SOURCES)
    assert len(sp.FIXTURE_SOURCES) == 20
    for name, fixture in [(s, False) for s in sample_projects()] + [(n, True) for n in sp.FIXTURE_SOURCES]:
        snapshot = committed(name, fixture)
        assert list(snapshot) == SNAPSHOT_KEYS, name
        assert (snapshot["pin"], snapshot["site"], snapshot["schema_version"]) == (tag, name, "1.3")
        assert all(list(node) == NODE_KEYS for node in snapshot["nodes"]), name
        assert [n["line"] for n in snapshot["nodes"]] == sorted(n["line"] for n in snapshot["nodes"])
        raw = ((ue.FIXTURE_OUT if fixture else ue.OUT) / f"{name}.json").read_bytes()
        assert raw.endswith(b"}\n") and b"\r" not in raw
        assert commit_check.path_form_hits(raw.decode("utf-8")) == [], name
    # bakery has no WBS.md: the empty form.
    empty = committed(NO_WBS)
    assert empty["status"] == "no_wbs" and empty["reason"]
    assert [empty[key] for key in ("nodes", "links", "held_out", "report", "devagent")] == [[], [], [], [], []]
    marsh = committed(UNREADABLE)
    assert (marsh["status"], marsh["reason"]) == ("unreadable", MARSH_REASON)
    assert marsh["report"] == [[None, "site_unreadable", MARSH_REASON]]


def test_snapshot_records_what_each_consumer_reads():
    # The plan's example: quarry's line 8, a leaf that waits on another site.
    (node,) = [n for n in committed("quarry")["nodes"] if n["line"] == 8]
    assert node == {
        "line": 8, "row": False, "key": "Issue-9", "issue": "Issue-9", "outline": "1.5",
        "title": "Calibrate the weighbridge", "glyph": " ", "state": "pending", "open": True,
        "priority": None, "epic": "1", "parent": None,
        "meta": {"issue": "Issue-9", "h": "4", "depends_on": ["harbor:Issue-7"]},
        "depends_on": [["harbor:Issue-7", "foreign", "harbor", "Issue-7"]],
        "rank": 3, "est": ["absent", None, None, None, None, None], "h": 4, "satisfies": [], "objective": [],
        "models": None}
    assert list(node["meta"]) == ["issue", "h", "depends_on"]
    # A row: what only a leaf has is null.
    rows = [n for n in committed("rows", fixture=True)["nodes"] if n["row"]]
    assert len(rows) == 5
    for row in rows:
        assert [row[key] for key in ("open", "epic", "rank", "est", "h", "models")] == [None] * 6
        assert (row["satisfies"], row["objective"]) == ([], [])
    build = next(r for r in rows if r["line"] == 5)
    assert (build["priority"], build["parent"], build["depends_on"]) == ("high", None, [["Issue-1", "local", "rows",
                                                                                        "Issue-1"]])
    assert next(n for n in committed("nesting", fixture=True)["nodes"] if n["line"] == 3)["parent"] == "Issue-1"
    # satisfies and objective, with the configured project names as the known namespaces.
    lighthouse = committed("lighthouse")["nodes"]
    assert sum(bool(n["satisfies"]) for n in lighthouse) == SATISFYING and any(n["objective"] for n in lighthouse)
    est = {n["line"]: n["est"] for n in committed("est", fixture=True)["nodes"]}
    # [kind, lo_h, hi_h, quantity, unit, src] from devagent's typed est (#13): 2-3d is a time range.
    assert est[4] == ["time", 3, 3, None, None, None] and est[6] == ["non_time", None, None, 2.5, "pr", None]
    assert est[7] == ["time", 16, 24, None, None, None] and est[20] == ["placeholder", None, None, None, None, None]
    assert est[16] == ["unparseable", None, None, None, None, None]
    # A leaf's tiers (#14): [thinking, checking, source, each class's source]; a row of models.md has none.
    models = {n["line"]: n["models"] for n in committed("models_project", fixture=True)["nodes"]}
    assert models[1] is None and models[4] is None and models[8] is None
    assert models[3] == ["sonnet", "opus", "wbs", ["wbs", "project"]]
    # The entries devagent's reader shows, per site.
    assert committed("cycle", fixture=True)["devagent"] == [
        [7, "dep_cycle", "dependency cycle: Issue-6 (line 7), Issue-7 (line 8)"]]
    assert committed("quarry")["devagent"] == []


SATISFYING = 8  # lighthouse's leaves that name a requirement


@pytest.mark.verifies("gantry:SR-7", "gantry:FR-24")
def test_reader_matches_the_fixture_snapshots():
    # Ungated, and it survives #12: the reader against its committed output on every fixture project.
    made = ue.snapshots(map_document(hp.written_doc()), hd.read_pin()[0])
    assert list(made) == list(sp.FIXTURE_SOURCES)
    for name, data in made.items():
        assert data == (ue.FIXTURE_OUT / f"{name}.json").read_bytes(), name
    assert made == ue.expected_fixtures()
    assert sum(len(committed(name, fixture=True)["nodes"]) for name in made) == FIXTURE_NODES


def test_dump_is_devagents_form():
    assert sp.dumps({"a": [1, None], "é": "ü"}) == '{\n  "a": [\n    1,\n    null\n  ],\n  "é": "ü"\n}\n'.encode("utf-8")


def test_snapshot_tool_checks_and_writes(tmp_path, monkeypatch, capsys):
    _, version = hd.read_pin()
    checkout = fake_checkout(tmp_path / "da", version)
    samples = {site: (ue.OUT / f"{site}.json").read_bytes() for site in sample_projects()}
    monkeypatch.setattr(ue, "expected", lambda devagent: dict(samples))
    argv = ["--devagent", str(checkout)]
    assert ue.main(argv + ["--check"]) == 0
    assert capsys.readouterr().out == "update_expected_leaves: 26 snapshots match\n"
    # A copy of the folder with one file changed, one missing and one extra in each set.
    out = tmp_path / "expected_leaves"
    shutil.copytree(ue.OUT, out)
    monkeypatch.setattr(ue, "OUT", out)
    monkeypatch.setattr(ue, "FIXTURE_OUT", out / "fixture")
    (out / "harbor.json").write_bytes(samples["harbor"] + b"\n")
    (out / "marsh.json").unlink()
    (out / "ferry.json").write_bytes(b"{}\n")
    (out / "fixture" / "ids.json").unlink()
    (out / "fixture" / "old.json").write_bytes(b"{}\n")
    before = written_bytes(out)
    assert ue.main(argv + ["--check"]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "update_expected_leaves: harbor.json: differs",
        "update_expected_leaves: marsh.json: missing",
        "update_expected_leaves: ferry.json: extra",
        "update_expected_leaves: fixture/ids.json: missing",
        "update_expected_leaves: fixture/old.json: extra",
    ]
    assert written_bytes(out) == before
    # Writing restores every expected file and leaves the list and the extra files alone.
    assert ue.main(argv) == 1
    assert capsys.readouterr().out.splitlines() == [
        "update_expected_leaves: wrote 26 snapshots",
        "update_expected_leaves: ferry.json: extra",
        "update_expected_leaves: fixture/old.json: extra",
    ]
    (out / "ferry.json").unlink()
    (out / "fixture" / "old.json").unlink()
    assert written_bytes(out) == written_bytes(ROOT / "tests" / "fixtures" / "expected_leaves")
    assert ue.main(argv + ["--check"]) == 0


@pytest.mark.parametrize("tool, prog", [(ue, "update_expected_leaves"), (wpt, "week_plan_trees")])
def test_check_tool_usage_and_preflight_exit_2(tool, prog, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(hd.VARIABLE, raising=False)
    with pytest.raises(SystemExit) as info:
        tool.main([])
    assert info.value.code == 2
    capsys.readouterr()
    assert tool.main(["--check", "--devagent", str(tmp_path)]) == 2
    assert f"{prog}: --devagent is not a devagent checkout" in capsys.readouterr().err


@pytest.mark.parametrize("tool", ["sample_portfolio.py", "update_expected_leaves.py", "week_plan_trees.py"])
def test_tools_run_as_scripts_from_any_folder(tool, tmp_path):
    # -P leaves the script's folder off sys.path; each tool puts what it imports there itself.
    ran = subprocess.run([sys.executable, "-P", str(ROOT / "tools" / tool), "--help"], cwd=tmp_path,
                         capture_output=True)
    assert ran.returncode == 0, ran.stderr.decode("utf-8", "replace")
    assert ran.stdout.decode("utf-8").startswith(f"usage: {tool.removesuffix('.py')}")


# --- gated: the snapshots against the pinned aggregator --------------------------------------


def read_sample(sample_document):
    document, copy = sample_document
    return read_portfolio(directory_roots([copy]), document)


@pytest.mark.verifies("gantry:SR-7", "gantry:FR-24")
def test_reader_matches_the_snapshots(sample_document):
    made = ue.snapshots(read_sample(sample_document), hd.read_pin()[0])
    assert list(made) == sample_projects()
    for site, data in made.items():
        assert data == (ue.OUT / f"{site}.json").read_bytes(), site


def test_snapshots_regenerate_byte_for_byte():
    # test_reader_matches_the_snapshots compares each site; --check adds the fixture set and extra files.
    checkout = hd.require_devagent()
    assert ue.main(["--check", "--devagent", str(checkout)]) == 0


def test_map_document_equals_read_portfolio_on_the_sample_document(sample_document):
    document, _ = sample_document
    read = read_sample(sample_document)
    again = map_document(json.loads(document.read_bytes().decode("utf-8")))
    assert again == read
    assert len(read.projects) == 6 and sum(len(p.data.leaves) + len(p.data.rows) for p in read.projects) == 55
    assert len(read.devagent_report) == SAMPLE_SHOWN


SAMPLE_SHOWN = 0  # each of the 12 sample entries is mapped or suppressed


# --- the documentation (Task 7) ---------------------------------------------------------------

WORKSITE_DOC = ROOT / "docs" / "worksite-page.md"
FORMATS_DOC = ROOT / "docs" / "devagent-formats.md"
READER_HEADING = "## Reading devagent's portfolio JSON"
TOOL_ARGS = {"sample_portfolio.py": sp.parse_args, "update_expected_leaves.py": ue.parse_args,
             "week_plan_trees.py": wpt.parse_args}


def tool_commands(text):
    """Each `python3 tools/<tool> ...` line of a doc that runs one of the fixture tools, as words."""
    found = []
    for line in text.split("\n"):
        if line.strip().startswith("python3 tools/"):
            words = shlex.split(line.strip())
            if Path(words[1]).name in TOOL_ARGS:
                found.append(words)
    return found


def parses(words):
    """Whether the tool's own argument rules take the command line."""
    try:
        TOOL_ARGS[Path(words[1]).name](words[2:])
    except SystemExit:
        return False
    return True


def test_doc_states_the_reader_rules(capsys):
    # markdown_text: docs/ is LF since #124; an older Windows checkout may hold CRLF.
    text = markdown_text(WORKSITE_DOC)
    part = section(text, READER_HEADING)
    assert part is not None
    flat = " ".join(part.split())  # a phrase may wrap
    lines = text.split("\n")
    assert lines.index("## The report") < lines.index(READER_HEADING) < lines.index("## The optional inputs")
    assert "reading-devagents-portfolio-json" in heading_anchors(text)
    for name in ("tools/sample_portfolio.py", "tools/update_expected_leaves.py", "tests/devagent.pin",
                 "GANTRY_DEVAGENT_DIR", "tests/fixtures/expected_leaves/",
                 "tests/fixtures/portfolio/written.json", "`ParsedValue`", "`read_portfolio(roots, path)`",
                 "`map_document(doc)`", "`PortfolioLoadError`", "`devagent_report`", "`meta`",
                 "devagent-formats.md#fixtures-and-the-contract-test", "#12"):
        assert name in flat, name
    for devagent_kind, gantry_kind in pj.MAPPED.items():
        assert f"`{devagent_kind}`" in part and f"`{gantry_kind}`" in part, devagent_kind
    for kind in pj.SUPPRESSED_ALWAYS + pj.SUPPRESSED_BY_RULE + ("site_unreadable",):
        assert f"`{kind}`" in part, kind
    # The fourth outcome (#213): each consumed kind has its row, and the outcome is named.
    assert part.count("\n### Report sources\n") == 1
    sources = part.split("\n### Report sources\n")[1].split("\n### ")[0]
    assert "four outcomes" in sources and "**consumed**" in sources
    # Gantry's own kinds and devagent's twins (#203): each twin's row says it is suppressed where Gantry's
    # own entry of its kind is reported.
    rows = {line.split(" | ", 1)[0][2:]: line for line in sources.split("\n") if line.startswith("| `")}
    for devagent_kind, gantry_kind in pj.TWINS.items():
        row = rows[f"`{devagent_kind}`"]
        assert "suppressed" in row.lower() and f"`{gantry_kind}`" in row, devagent_kind
    assert "from its own passes" in " ".join(sources.split())
    for kind in pj.CONSUMED:
        assert f"| `{kind}` | Consumed" in sources, kind
    assert "`actuals.report`" in sources and "A consumed kind is the exception: it is never shown." in " ".join(
        sources.split())
    assert "- `actuals`" in part.split("\n### What the reader returns\n")[1].split("\n### ")[0]
    for kind in ("unreadable", "not_json", "version", "schema"):
        assert f"`{kind}`" in part, kind
    for status in pj.STATUSES:
        assert f"`{status}`" in part, status
    # devagent's behaviour is stated at the pin, including what it does not emit.
    assert "At the release `tests/devagent.pin` names, devagent emits no warning about" in flat
    assert all(f"`{key}`" in flat for key in ("priority", "satisfies:", "objective:"))
    # Every command line parses with its tool's own argument rules, and both tools and both modes appear.
    commands = tool_commands(part)
    assert all(parses(words) for words in commands), [w for w in commands if not parses(w)]
    assert {(Path(w[1]).name, "--check" in w, "--fixtures" in w) for w in commands} == {
        ("sample_portfolio.py", False, False), ("sample_portfolio.py", False, True),
        ("sample_portfolio.py", True, True), ("update_expected_leaves.py", False, False),
        ("update_expected_leaves.py", True, False)}
    # The planted control: a line the tool refuses does not parse.
    assert not parses(shlex.split("python3 tools/sample_portfolio.py --check --devagent x"))
    assert not parses(shlex.split("python3 tools/update_expected_leaves.py --fixtures"))
    capsys.readouterr()
    # No known-differences list remains: there is one reader (#12).
    gone = "known_" + "differences.json"
    assert gone not in flat and "provisional" not in flat and "does not use it yet" not in flat
    # The skipped_line row states devagent's near-miss rule.
    (row,) = [line for line in lines if line.startswith("| `skipped_line` |")]
    assert "devagent" in row and gone not in row


def test_pin_move_recipe_names_the_new_tools_and_files(capsys):
    text = markdown_text(FORMATS_DOC)
    part = section(text, "## Fixtures and the contract test")
    assert part is not None
    commands = tool_commands(part)
    assert all(parses(words) for words in commands)
    assert {(Path(w[1]).name, "--check" in w) for w in commands} == {
        ("sample_portfolio.py", False), ("sample_portfolio.py", True),
        ("update_expected_leaves.py", False), ("update_expected_leaves.py", True),
        ("week_plan_trees.py", False), ("week_plan_trees.py", True)}
    assert all("--fixtures" in w for w in commands if Path(w[1]).name == "sample_portfolio.py")
    capsys.readouterr()
    for name in ("tests/fixtures/portfolio/written.json", "tests/fixtures/portfolio/provenance.json",
                 "tests/fixtures/portfolio/samples.json", "tests/fixtures/portfolio/samples_provenance.json",
                 "tests/fixtures/expected_leaves/", "tests/fixtures/devagent_records/written/",
                 "tests/fixtures/week_plan/trees.json"):
        assert name in part, name
    # #83 moved no pin; #12 reads the JSON's nodes. Of projects[].issues the reader reads each issue's actuals
    # (#213) and, since #202 (a follow-up of #12's), its four per-issue keys.
    assert "#83" not in text
    flat = " ".join(text.split())
    assert "Gantry reads that JSON for every site's nodes (#12)" in flat and "a follow-up issue filed from #12" in flat
    assert "each issue's `actuals` (#213)" in flat and "mtibbits/gantry#202" in flat
    assert "it reads their `stuck`, `checklist`, `next_step` and `next_step_number` too" in flat
    assert "does not read their" not in flat and "does not read them yet" not in flat
    assert "and not its per-issue entries" not in flat
    # #202 Task 6: the section names each field's source in a table, under its new heading.
    assert "What can move to the portfolio JSON" not in text
    table = section(text, "## What comes from the portfolio JSON")
    assert table is not None
    for row in ("| whether the issue holds a STUCK |", "| the STUCK step, reason and time | the document's `stuck` |",
                "| the checklist's state and next step |", "| the phase row (the steps and their glyphs) | the checklist |",
                "| the parked state |", "| checklist progress |", "| the plan's next task | `read_issue_records` only"):
        assert row in table, row
    # trees.json's generator is in tools/ (#206). Built from pieces, so a search for the old words misses this test.
    stale = ("not in the repository " + "yet", "gen_" + "trees")
    assert not [n for n in stale if n in flat]


def test_readmes_cover_the_portfolio_tests():
    readme = " ".join(markdown_text(ROOT / "README.md").split())
    assert "tests/test_portfolio_json.py" in readme or "portfolio tests" in readme
    assert "the `WBS.md` and config formats are not yet tested against it" not in readme
    assert "the config format is not yet tested against it" in readme
    samples = " ".join(markdown_text(SAMPLES / "README.md").split())
    assert "`devagent/out/`" in samples and "tools/sample_portfolio.py" in samples and "git-ignored" in samples


def test_changelog_entry_points_at_the_section():
    # Read CHANGELOG.md: a release compiles changelog.d/83.added.md into it and deletes the file.
    entry = markdown_text(ROOT / "CHANGELOG.md")
    assert "gantry/portfolio_json.py" in entry and "`gantry build` does not use it yet" in " ".join(entry.split())
    assert "docs/worksite-page.md#reading-devagents-portfolio-json" in entry


# --- gated: slots devagent filled, and its message (#213) --------------------------------------

EXAMPLE_BLOCK_RE = re.compile(r"^```json\n(.*?)^```$", re.S | re.M)


def actuals_examples(checkout):
    """The JSON blocks between the actuals-example markers of the pinned docs/portfolio-schema.md."""
    text = (checkout / "docs" / "portfolio-schema.md").read_bytes().decode("utf-8")
    assert text.count("<!-- actuals-example:start -->") == text.count("<!-- actuals-example:end -->") == 1
    part = text.split("<!-- actuals-example:start -->")[1].split("<!-- actuals-example:end -->")[0]
    return [json.loads(block) for block in EXAMPLE_BLOCK_RE.findall(part)]


def slot_keys(slot):
    """The key sets of a filled slot, level by level."""
    return (sorted(slot), [sorted(row) for row in slot["milestones"]], [sorted(row) for row in slot["sessions"]],
            sorted(slot["time"]), sorted(slot["tokens"]), [sorted(row) for row in slot["tokens"]["raw"]])


@pytest.mark.verifies("gantry:EI-5", "gantry:SR-7")
def test_devagent_filled_slots_are_read(tmp_path):
    """The pinned aggregator, given a usable actuals.json in its throwaway home, copies each issue's object
    into its slot; the reader reads the document devagent writes, with the values the file holds."""
    checkout = hd.require_devagent()
    # devagent's own examples: a filled slot, then the empty form. Exactly two.
    filled, empty = actuals_examples(checkout)
    assert empty == hp.EMPTY_SLOT
    cwd = tmp_path / "tree"
    (cwd / "plans").mkdir(parents=True)
    (cwd / "plans" / "WBS.md").write_bytes(
        b"- [ ] One {issue: Issue-1}\n- [ ] Two {issue: Issue-2}\n- [ ] Three {issue: Issue-3}\n")
    home = cwd / "da"
    (home / "home").mkdir(parents=True)
    (home / "config.toml").write_bytes(b'[project.alpha]\ndevdoc_dir = "plans"\n')
    # A file devagent calls usable: its version, an all-projects document, and a time within seven days.
    now = datetime.now(timezone.utc).replace(microsecond=0)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    (home / "actuals.json").write_bytes(sp.dumps({
        "actuals_version": "1.0", "generated_at": stamp, "inputs": {"project": None},
        "issues": [{"project": "alpha", "issue": "Issue-1", "actuals": filled},
                   {"project": "alpha", "issue": "Issue-2", "actuals": empty}],
        "projects": [], "unassigned": []}))
    document = sp.run_aggregator(checkout, cwd, home)
    doc = json.loads(document.read_bytes().decode("utf-8"))
    # The slots are devagent's copies of the file's objects; an issue the file has no row for is null.
    (project,) = doc["projects"]
    assert {item["issue"]: item["actuals"] for item in project["issues"]} == {
        "Issue-1": filled, "Issue-2": empty, "Issue-3": None}
    assert doc["actuals"] == {"actuals_version": "1.0", "generated_at": stamp, "unassigned": []}
    assert doc["schema_version"] == "1.3" and doc["parse_report"] == []
    got = read_portfolio(directory_roots([cwd]), document)
    assert got.actuals.wired is True and got.actuals.generated_at == now and got.actuals.report == ()
    assert list(got.actuals.issues.items()) == [
        (("alpha", "Issue-1"), pj.IssueActuals(("h1",), 610.0, 4980.5, 2029120.0, (
            pj.EventRow("2026-11-01T14:02:11Z", "opened"), pj.EventRow("2026-11-02 09:15", "step_done"),
            pj.EventRow("2026-11-03T18:40:00Z", "mr_merged")), **{**hp.NO_SPLIT, "agent_busy_s": 5400.0})),
        (("alpha", "Issue-2"), pj.IssueActuals((), None, None, None, None, **hp.NO_SPLIT)),
    ]
    assert [leaf.key for leaf in got.projects[0].data.leaves] == ["Issue-1", "Issue-2", "Issue-3"]
    assert got.devagent_report == ()
    # The test builder's slot has the example's keys at every level, so a builder test states devagent's shape.
    assert slot_keys(hp.slot()) == slot_keys(filled)
    assert slot_keys(filled)[0] == ["milestones", "sessions", "time", "tokens"]


def test_actuals_message_is_the_tags():
    checkout = hd.require_devagent()
    texts = _constants(checkout / "scripts" / "lib" / "portfolio.py",
                       ("ACTUALS_MISSING", "ACTUALS_STALE", "ACTUALS_UNREADABLE", "ACTUALS_UNUSABLE"))
    assert texts["ACTUALS_MISSING"] == hp.ACTUALS_MISSING
    assert texts["ACTUALS_STALE"].format(path="{path}", at="2026-01-01T00:00:00Z", days=7) == hp.ACTUALS_STALE
    assert texts["ACTUALS_UNREADABLE"] == hp.ACTUALS_UNREADABLE
    assert texts["ACTUALS_UNUSABLE"] == hp.ACTUALS_UNUSABLE
    assert texts["ACTUALS_MISSING"].format(path=sp.ACTUALS_PLACEHOLDER) == PLACEHOLDER_MESSAGE
