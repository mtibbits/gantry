"""The gantry CLI: its grammar, exit codes, the sample build (#7, #11) and
`gantry portfolio` (#22)."""

import json
import os
import shutil
import subprocess
import sys
import tomllib

import pytest

import helpers_portfolio as hp
from gantry import build, cli, stamp
from gantry.build import MARKER_FILE, marker_bytes
from gantry.cli import main
from gantry.config import load_config
from gantry.requirements import in_trace_sites
from gantry.sites import load_sites
from gantry.views import worksite
from gantry.views.worksite import NO_LEAVES
from helpers_config import (
    add_site_key,
    append_bytes,
    copy_samples,
    demo_build,
    install_sample_document,
    replace_bytes,
    run_main,
    sample_projects,
    write_config,
    write_site_tree,
    written_bytes,
)
from page_safety import assert_page_safe
from sample_roles import (BUSY, LOOK_BACKS, NOT_BUILT, NO_WBS, NO_WBS_REASON, OWN_UNIT, READABLE, SMALL, UNREADABLE,
                          UNREADABLE_REASON)
from test_portfolio_file import EVERY_FIXTURE
from test_samples import ROOT


def run_module(*args, cwd=ROOT):
    return subprocess.run(
        [sys.executable, "-m", "gantry", *args],
        cwd=cwd,
        capture_output=True,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
    )


# --- grammar -----------------------------------------------------------------


def test_missing_config_is_usage_error():
    result = run_module("build")
    assert result.returncode == 2
    assert b"--config" in result.stderr


def test_missing_config_in_process(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["build"])
    assert exc.value.code == 2
    assert "--config" in capsys.readouterr().err


def test_no_subcommand_is_usage_error():
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


@pytest.mark.verifies("gantry:EI-10")
def test_versions_agree():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    # plugin.json carries the release version; pyproject.toml mirrors it (#47).
    assert pyproject["project"]["version"] == plugin["version"]
    assert pyproject["project"]["name"] == "gantry"
    assert plugin["name"] == "gantry"


@pytest.mark.parametrize(
    "raw",
    [{"default_unit_hours": "1" * 400}, {"x": "[" * 3000 + "]" * 3000}],
    ids=["huge-int", "deep-nesting"],
)
def test_python_m_refuses_huge_and_deep_config(tmp_path, raw):
    # One error line and exit 1, never a traceback (#117).
    p = write_config(tmp_path, **raw)
    result = run_module("build", "--config", str(p))
    assert result.returncode == 1
    assert b"Traceback" not in result.stderr
    lines = result.stderr.decode("utf-8").splitlines()
    assert len(lines) == 1, lines[:3]
    assert lines[0].startswith(f"gantry: error: {p}: ")


# --- build end to end on the sample ------------------------------------------

SAMPLE_CONFIG = "samples/gantry.sample.toml"


SAMPLE_TRACE_LINE = ("trace lighthouse: unreadable 0, malformed 0, duplicate 0, misplaced 0, cycle 0, "
                     "undefined 1, unserved 1, untraced 3")  # a full build counts quarry's leaf (#21)
# orchard's requirements file puts it in the trace too (#71): no leaf serves its requirements, and
# its line prints before lighthouse's, in config order.
SAMPLE_OWN_UNIT_TRACE_LINE = (f"trace {OWN_UNIT}: unreadable 0, malformed 0, duplicate 0, misplaced 0, cycle 0, "
                              "undefined 0, unserved 5, untraced 6")
# #74 appends each site's verification counts: lighthouse reads both its results files; orchard's one
# file is missing, so its other requirements read results not read and none is unverified.
SAMPLE_TRACE_VERIFY = (", failing 2, unverified 4, no_workflow_test 2, results_unreadable 0, malformed_verifies 0, "
                       "duplicate_test 0, unlinked_error 0, undefined_verifies 0")
SAMPLE_OWN_UNIT_TRACE_VERIFY = (", failing 1, unverified 0, no_workflow_test 1, results_unreadable 1, "
                                "malformed_verifies 0, duplicate_test 0, unlinked_error 0, undefined_verifies 0")
SAMPLE_FIRES_LINE = "fires: 9; sources not fully read: 1"  # the demo's fires (#32; harbor Issue-16's STUCK, #173)


def check_written(stdout_bytes, out_dir):
    """The full build's stdout: one absolute path per written file, the pages in
    config order, then the daily page (#34), the week view (#38), the lane board (#288), the strategic page (#23), the traceability
    matrix and its CSV (#73), then the index, then the plan file (#61), then the trace
    line, then the fires line (#32). The sample's five look-back pages (#300) follow the week view,
    newest first."""
    assert b"\r" not in stdout_bytes
    lines = stdout_bytes.decode("utf-8").splitlines()
    pages = [name for name in sample_projects() if name in READABLE]
    # Then the two sample sites in the trace print their trace lines (#20, #71), and the fires line is last.
    assert len(lines) == len(pages) + len(LOOK_BACKS) + 11 == SAMPLE_BUILD_LINES
    assert lines[17:] == [SAMPLE_OWN_UNIT_TRACE_LINE + SAMPLE_OWN_UNIT_TRACE_VERIFY,
                          SAMPLE_TRACE_LINE + SAMPLE_TRACE_VERIFY, SAMPLE_FIRES_LINE]
    lines = lines[:17]
    assert all(os.path.isabs(line) for line in lines), lines
    for line, name in zip(lines, pages):
        assert os.path.samefile(line, out_dir / "sites" / f"{name}.html"), (line, name)
    assert os.path.samefile(lines[-13], out_dir / "daily.html")
    assert os.path.samefile(lines[-12], out_dir / "week.html")
    assert os.path.samefile(lines[-11], out_dir / "lanes.html")
    for line, name in zip(lines[-10:-5], LOOK_BACKS):
        assert os.path.samefile(line, out_dir / name), (line, name)
    assert os.path.samefile(lines[-5], out_dir / "strategic.html")
    assert os.path.samefile(lines[-4], out_dir / "rtm.html")
    assert os.path.samefile(lines[-3], out_dir / "rtm.csv")
    assert os.path.samefile(lines[-2], out_dir / "index.html")
    assert os.path.samefile(lines[-1], out_dir / "week-plan.json")


@pytest.mark.verifies("gantry:SR-8")
def test_python_m_builds_sample_sites(tmp_path):
    copy = copy_samples(tmp_path)
    result = run_module("build", "--config", str(copy / "gantry.sample.toml"))
    assert result.returncode == 0, result.stderr
    check_written(result.stdout, copy / "out")


@pytest.mark.verifies("gantry:SR-8")
@pytest.mark.skipif(not shutil.which("gantry"), reason="gantry is not installed on PATH (CI runs it on Linux)")
def test_console_script_builds_sample_sites(tmp_path):
    copy = copy_samples(tmp_path)
    result = subprocess.run(
        [shutil.which("gantry"), "build", "--config", str(copy / "gantry.sample.toml")],
        cwd=ROOT,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    check_written(result.stdout, copy / "out")


def test_main_in_process_builds_sample_sites(tmp_path, capsys):
    copy = copy_samples(tmp_path)
    assert main(["build", "--config", str(copy / "gantry.sample.toml")]) == 0
    check_written(capsys.readouterr().out.encode("utf-8"), copy / "out")


@pytest.mark.verifies("gantry:SR-7", "gantry:FR-24")
def test_write_site_tree_builds_sites(tmp_path, capsys):
    page = hp.fixture_source("page")
    empty = hp.fixture_source("empty")
    config = write_site_tree(tmp_path, {"alpha": page, "beta": empty})
    assert main(["build", "--config", str(config)]) == 0
    out = tmp_path / "out"
    assert capsys.readouterr().out.splitlines() == [
        str(out / "sites" / "alpha.html"), str(out / "sites" / "beta.html"), str(out / "daily.html"),
        str(out / "week.html"), str(out / "strategic.html"),
        str(out / "rtm.html"), str(out / "rtm.csv"),
        str(out / "index.html"), str(out / "week-plan.json"),
        "fires: 0; sources not fully read: 2"]  # no fires_list; beta has no node line
    assert "14 open leaves" in (out / "index.html").read_bytes().decode("utf-8")
    assert NO_LEAVES in (out / "sites" / "beta.html").read_bytes().decode("utf-8")
    # The build reads the document, not the text (#12): a Source's nodes are what the page shows.
    bad = write_site_tree(tmp_path / "bad", {"a": hp.source(b"- [x] A {issue: Issue-1}\n",
                                                            hp.node("A", issue="Issue-1"))})
    assert main(["build", "--config", str(bad)]) == 0
    assert "1 open leaf" in (tmp_path / "bad" / "out" / "index.html").read_bytes().decode("utf-8")
    write_site_tree(tmp_path / "edges", {"alpha": hp.fixture_source("edges")})
    write_site_tree(tmp_path / "unreadable", {"alpha": hp.fixture_source("not_utf8")})
    doc = hp.read_doc(tmp_path / "unreadable", (tmp_path / "unreadable" / "portfolio.json").read_bytes())
    assert [p.status for p in doc.projects] == ["unreadable"]
    # A cross-project dep_cycle entry (#197) is devagent's: shown as it wrote it, on its project's page
    # (#12); Gantry's own cycle finder decides what the pages plan. No check ties the two any more.
    entry = (1, "dep_cycle", "dependency cycle: Issue-1 (line 1), b:Issue-1 (line 1)")
    mutual = write_site_tree(tmp_path / "mutual", {
        "a": hp.source(b"- [ ] A {issue: Issue-1, depends_on: [b:Issue-1]}\n",
                       hp.node("A", issue="Issue-1", depends_on=["b:Issue-1"]), report=(entry,)),
        "b": hp.source(b"- [ ] B {issue: Issue-1, depends_on: [a:Issue-1]}\n",
                       hp.node("B", issue="Issue-1", depends_on=["a:Issue-1"]))})
    assert main(["build", "--config", str(mutual)]) == 0
    page = (tmp_path / "mutual" / "out" / "sites" / "a.html").read_bytes().decode("utf-8")
    assert "devagent dep_cycle: WBS.md line 1: dependency cycle: Issue-1 (line 1), b:Issue-1 (line 1)" in page


# --- build --output-dir and its completion marker (#35) -------------------------


def gen_build(config, gen, *args):
    """(exit code, stdout, stderr) of `build --config CONFIG --output-dir GEN ARGS...`."""
    return run_main("--config", str(config), "--output-dir", str(gen), *args)


def test_output_dir_writes_there_and_nothing_to_output_dir(tmp_path):
    copy = copy_samples(tmp_path)
    gen = tmp_path / "gen"
    code, out, err = gen_build(copy / "gantry.sample.toml", gen)
    assert code == 0, err
    check_written(out.encode("utf-8"), gen)
    assert not (copy / "out").exists()
    assert (gen / MARKER_FILE).read_bytes() == marker_bytes(0)


def test_marker_is_the_last_file_written(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    gen = tmp_path / "gen"
    targets, real = [], os.replace

    def spy(src, dst, *args, **kwargs):
        targets.append(os.path.basename(dst))
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "replace", spy)
    code, out, err = gen_build(copy / "gantry.sample.toml", gen)
    assert code == 0, err
    assert targets[-2:] == ["week-plan.json", MARKER_FILE] and targets.count(MARKER_FILE) == 1
    assert (gen / MARKER_FILE).read_bytes() == marker_bytes(0)
    assert MARKER_FILE not in out and out.splitlines()[-1].startswith("fires: ")


def test_no_marker_without_output_dir(tmp_path):
    copy = copy_samples(tmp_path)
    assert main(["build", "--config", str(copy / "gantry.sample.toml")]) == 0
    assert (copy / "out" / "index.html").is_file() and not (copy / "out" / MARKER_FILE).exists()


def test_no_marker_for_an_invalid_config(tmp_path):
    config = write_config(tmp_path / "cfg", foo="1")
    gen = tmp_path / "gen"
    code, _, err = gen_build(config, gen)
    assert code == 1 and "'foo'" in err
    assert not gen.exists()


def test_site_build_writes_no_marker(tmp_path):
    copy = copy_samples(tmp_path)
    gen = tmp_path / "gen"
    code, out, err = gen_build(copy / "gantry.sample.toml", gen, "--site", SMALL)
    assert code == 0, err
    assert out.splitlines()[0] == str(gen / "sites" / f"{SMALL}.html")
    assert (gen / "sites" / f"{SMALL}.html").is_file()
    assert not (gen / MARKER_FILE).exists() and not (copy / "out").exists()


def test_marker_exit_1_when_no_site_page(tmp_path):
    config = write_site_tree(tmp_path / "tree", {"alpha": None})
    gen = tmp_path / "gen"
    code, _, err = gen_build(config, gen)
    assert code == 1 and "no site page was written" in err
    assert (gen / "index.html").is_file()
    assert (gen / MARKER_FILE).read_bytes() == marker_bytes(1)


def test_no_marker_when_the_build_raises_after_the_index(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    gen = tmp_path / "gen"

    def boom(*args, **kwargs):
        raise RuntimeError("planted")

    monkeypatch.setattr(cli, "_write_plan", boom)
    with pytest.raises(RuntimeError):
        gen_build(copy / "gantry.sample.toml", gen)
    assert (gen / "index.html").is_file() and not (gen / MARKER_FILE).exists()


def test_no_marker_when_the_index_cannot_be_written(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    gen = tmp_path / "gen"

    def boom(*args, **kwargs):
        raise OSError("planted")

    monkeypatch.setattr(build, "render_index", boom)
    code, _, err = gen_build(copy / "gantry.sample.toml", gen)
    assert code == 1 and "cannot write" in err
    assert not (gen / "index.html").exists() and not (gen / MARKER_FILE).exists()


def test_output_dir_decides_sample_mode(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    monkeypatch.setattr(stamp, "sample_dir", lambda: copy)
    config = copy / "gantry.sample.toml"
    assert main(["build", "--config", str(config)]) == 0
    flagless = written_bytes(copy / "out")
    code, _, err = gen_build(config, copy / "gen")
    assert code == 0, err
    inside = written_bytes(copy / "gen")
    assert "sample data as of" in inside["index.html"].decode("utf-8")
    assert inside == {**flagless, MARKER_FILE: marker_bytes(0)}
    code, _, err = gen_build(config, tmp_path / "elsewhere")
    assert code == 0, err
    assert "built " in (tmp_path / "elsewhere" / "index.html").read_bytes().decode("utf-8")


def test_output_dir_that_is_a_file_names_the_flag(tmp_path):
    copy = copy_samples(tmp_path)
    gen = tmp_path / "gen"
    gen.write_bytes(b"a file")
    code, _, err = gen_build(copy / "gantry.sample.toml", gen)
    assert code == 1 and "--output-dir is not a folder" in err and "output_dir is not a folder" not in err
    assert gen.read_bytes() == b"a file"


@pytest.mark.parametrize("value", ["", "  "])
def test_empty_output_dir_is_a_usage_error(tmp_path, monkeypatch, value):
    config = write_config(tmp_path / "cfg")
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    code, out, err = gen_build(config, value)
    assert code == 2 and out == ""
    assert err == "gantry: error: --output-dir is empty\n"
    assert os.listdir(work) == [] and not (tmp_path / "cfg" / "out").exists()


def test_output_dir_refusal_names_the_flag(tmp_path):
    # The containment rule refuses a writable root that equals or contains an
    # input root: here the flag's value is a site's planning directory.
    copy = copy_samples(tmp_path)
    code, _, err = gen_build(copy / "gantry.sample.toml", copy / BUSY)
    assert code == 1
    assert "--output-dir equals devdoc_dir of site harbor" in err and "key 'output_dir'" not in err
    assert not (copy / BUSY / MARKER_FILE).exists()


def test_config_file_errors_keep_their_key_with_the_flag(tmp_path):
    # A fault of the config file itself is not the flag's: its key stays named.
    config = write_config(tmp_path / "cfg", output_dir=None)
    code, _, err = gen_build(config, tmp_path / "gen")
    assert code == 1 and "missing required key 'output_dir'" in err and "--output-dir" not in err


@pytest.mark.verifies("gantry:SR-3")
@pytest.mark.parametrize("site", [None, SMALL])
def test_output_dir_write_refusal_names_the_flag(tmp_path, site):
    from helpers_links import symlink

    copy = copy_samples(tmp_path)
    gen, elsewhere = tmp_path / "gen", tmp_path / "elsewhere"
    gen.mkdir()
    elsewhere.mkdir()
    symlink(elsewhere, gen / "sites", directory=True)
    code, _, err = gen_build(copy / "gantry.sample.toml", gen, *(() if site is None else ("--site", site)))
    assert code == 1
    assert "--output-dir is outside the configured roots" in err and "output_dir is outside" not in err.replace(
        "--output-dir is outside", "")
    assert os.listdir(elsewhere) == []


# --- build --site ---------------------------------------------------------------


def site_build(capsys, config, name):
    """(exit code, stdout, stderr) of `build --site name`."""
    code = main(["build", "--config", str(config), "--site", name])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def leftovers(folder):
    return sorted(p.name for p in folder.rglob("*.tmp"))


def test_site_unreadable_writes_no_page(tmp_path, capsys):
    copy = copy_samples(tmp_path)
    config = copy / "gantry.sample.toml"
    for name, reason in ((UNREADABLE, UNREADABLE_REASON),
                         (NO_WBS, NO_WBS_REASON)):
        code, out, err = site_build(capsys, config, name)
        assert (code, out) == (1, "")
        assert err == f"gantry: error: --site {name}: cannot build: {reason}\n"
        assert not (copy / "out").exists()


def test_site_no_nodes_writes_page(tmp_path, capsys):
    config = write_site_tree(tmp_path, {"alpha": hp.fixture_source("empty")})
    code, out, err = site_build(capsys, config, "alpha")
    page = tmp_path / "out" / "sites" / "alpha.html"
    assert (code, out, err) == (0, f"{page}\n", "")
    assert NO_LEAVES in page.read_bytes().decode("utf-8")


def test_site_invalid_name_exits_1(tmp_path, capsys):
    config = write_site_tree(tmp_path, {"bad\tname": hp.fixture_source("page")})
    code, out, err = site_build(capsys, config, "bad\tname")
    assert (code, out) == (1, "")
    assert err == "gantry: error: --site bad\\tname: cannot build: name does not match [A-Za-z0-9][A-Za-z0-9_.-]*\n"
    assert not (tmp_path / "out").exists()


def test_site_creates_sites_folder(tmp_path, capsys):
    config = write_site_tree(tmp_path, {"alpha": hp.fixture_source("page")}, output_dir='"deep/out"')
    assert not (tmp_path / "deep").exists()
    code, out, _ = site_build(capsys, config, "alpha")
    page = tmp_path / "deep" / "out" / "sites" / "alpha.html"
    assert (code, out) == (0, f"{page}\n")
    assert page.read_bytes().startswith(b"<!doctype html>\n")
    assert leftovers(tmp_path) == []


def test_site_output_unwritable(tmp_path, capsys):
    config = write_site_tree(tmp_path, {"alpha": hp.fixture_source("page")})
    (tmp_path / "out").write_bytes(b"a file, not a folder")
    code, out, err = site_build(capsys, config, "alpha")
    assert (code, out) == (1, "")
    assert err.startswith(f"gantry: error: --site alpha: cannot write {tmp_path / 'out' / 'sites' / 'alpha.html'}: ")
    (tmp_path / "out").unlink()
    (tmp_path / "out" / "sites" / "alpha.html").mkdir(parents=True)
    code, out, err = site_build(capsys, config, "alpha")
    assert (code, out) == (1, "")
    assert err.startswith("gantry: error: --site alpha: cannot write ")
    assert leftovers(tmp_path) == []
    assert (tmp_path / "out" / "sites" / "alpha.html").is_dir()


def test_site_render_error_leaves_no_page(tmp_path, capsys, monkeypatch):
    config = write_site_tree(tmp_path, {"alpha": hp.fixture_source("page")})
    assert site_build(capsys, config, "alpha")[0] == 0
    page = tmp_path / "out" / "sites" / "alpha.html"
    before = page.read_bytes()

    def boom(*args, **kwargs):
        raise RuntimeError("forced")

    monkeypatch.setattr(worksite, "render_model", boom)
    code, out, err = site_build(capsys, config, "alpha")
    assert (code, out) == (1, "")
    assert err == "gantry: error: --site alpha: render error: RuntimeError: forced\n"
    assert page.read_bytes() == before
    assert leftovers(tmp_path) == []

    def boom_quoting(*args, **kwargs):
        raise RuntimeError("bad\ntitle \x1b")

    monkeypatch.setattr(worksite, "render_model", boom_quoting)
    code, out, err = site_build(capsys, config, "alpha")
    assert (code, out) == (1, "")
    assert err.startswith("gantry: error: --site alpha: render error: RuntimeError: bad")
    assert err.count("\n") == 1 and err.endswith("\n") and "\x1b" not in err
    assert page.read_bytes() == before


def test_python_m_builds_sample_site(tmp_path):
    copy = copy_samples(tmp_path)
    result = run_module("build", "--config", str(copy / "gantry.sample.toml"), "--site", BUSY)
    assert result.returncode == 0, result.stderr
    printed = result.stdout.decode("utf-8").strip()
    assert os.path.isabs(printed)
    assert os.path.samefile(printed, copy / "out" / "sites" / f"{BUSY}.html")


def point_portfolio_file_elsewhere(config):
    """Name a portfolio file that does not exist, inside samples/ so sample mode holds."""
    before = config.read_bytes()
    after = before.replace(b'portfolio_file = "portfolio.md"\n', b'portfolio_file = "missing.md"\n')
    assert after != before
    config.write_bytes(after)


# In sample mode the page carries no build time, so two builds compare byte for
# byte. The build reads the portfolio file's business requirements for the
# trace (#20); harbor's leaves name none, so its page does not change.
def test_portfolio_file_does_not_change_page(tmp_path, capsys, monkeypatch):
    copy = copy_samples(tmp_path)
    monkeypatch.setattr(stamp, "sample_dir", lambda: copy)
    config = copy / "gantry.sample.toml"
    assert site_build(capsys, config, BUSY)[0] == 0
    page = copy / "out" / "sites" / f"{BUSY}.html"
    plain = page.read_bytes()
    point_portfolio_file_elsewhere(config)
    assert site_build(capsys, config, BUSY)[0] == 0
    assert page.read_bytes() == plain


@pytest.mark.verifies("gantry:EI-3", "gantry:SR-6")
def test_site_page_reads_estimates_file(tmp_path, capsys):
    copy = copy_samples(tmp_path)
    config = copy / "gantry.sample.toml"
    name = next((copy / BUSY).glob("estimates-*.md")).name
    assert site_build(capsys, config, BUSY)[0] == 0
    page = (copy / "out" / "sites" / f"{BUSY}.html").read_bytes().decode("utf-8")
    assert name in page
    assert "no estimates file" not in page
    add_site_key(config, BUSY, "estimates = false\n")
    assert site_build(capsys, config, BUSY)[0] == 0
    page = (copy / "out" / "sites" / f"{BUSY}.html").read_bytes().decode("utf-8")
    assert name not in page
    assert f"no estimates file: site.{BUSY}.estimates is false" in page


# The build reads fires_list for its fires (#32), never for a page, so repointing
# it changes only the fires line of stdout. The
# requirements key and the portfolio file are the trace's (#20): each changes
# the pages whose trace it reaches, and no other page, and neither warns.
@pytest.mark.verifies("gantry:SR-6")
def test_unread_keys_leave_pages_and_trace_inputs_change_them(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    config = copy / "gantry.sample.toml"
    code, out, plain_out, plain_err = demo_build(tmp_path, monkeypatch, copy=copy)
    assert code == 0
    plain = written_bytes(out)
    # four pages, daily.html (#34), week.html (#38), lanes.html (#288), strategic.html (#23), rtm.html and rtm.csv (#73), the index
    # and week-plan.json (#61), and the five look-back pages (#300)
    assert len(plain) == 12 + len(LOOK_BACKS)
    replace_bytes(config, 'fires_list = "fires.md"', 'fires_list = "nope.md"')
    code, out, nope_out, nope_err = demo_build(tmp_path, monkeypatch, copy=copy)
    assert code == 0
    # A configured fires list that is not read is named on stderr (#32); fires_list stays nope.md below.
    assert nope_err == ("gantry: warning: fires source fires_list is not read: fires_list: the fires list does "
                        "not exist\n" + plain_err)
    # The strategic page counts the fires (#29) and the daily page lists them (#34): only
    # they change, and each says the fires list was not read.
    nope = written_bytes(out)
    assert {k for k in plain if nope[k] != plain[k]} == {"strategic.html", "daily.html"}
    assert b"incomplete: fires list not read" in nope["strategic.html"]
    assert b"fires list not read" in nope["daily.html"] and b"fires list not read" not in plain["daily.html"]
    # Only the fires line differs: the fires list's four fires are gone and it is not read.
    assert plain_out.splitlines()[:-1] == nope_out.splitlines()[:-1]
    assert (plain_out.splitlines()[-1], nope_out.splitlines()[-1]) == (
        SAMPLE_FIRES_LINE, "fires: 5; sources not fully read: 2")

    def trace(written, site):
        return assert_page_safe(written[f"sites/{site}.html"].decode("utf-8"), [])["trace"]

    # lighthouse's Issue-7 names life:BR-1, which no readable portfolio file defines now.
    point_portfolio_file_elsewhere(config)
    code, out, _, err = demo_build(tmp_path, monkeypatch, copy=copy)
    assert code == 0 and err == nope_err
    moved = written_bytes(out)
    # The week plan reads the portfolio file's capacity (#61): with no settings there is no
    # plan, and the week view (#38) and the daily page's warm-up list (#33) say so. The strategic page
    # reads its allocations and lists its report entry, and the index's headline follows it (#23). The
    # traceability matrix's leaf table words the leaf's life:BR-1 as naming no requirement (#73); its CSV
    # holds requirement rows only, and no sample requirement reads the portfolio file, so it stays.
    assert {k for k in plain if moved[k] != plain[k]} == {f"sites/{SMALL}.html", "week-plan.json", "week.html",
                                                          "strategic.html", "index.html", "rtm.html", "daily.html"}
    # The daily page's fires are as they were; its warm-up list, a slice of the plan, says why there is none (#33).
    before, after = (assert_page_safe(one["daily.html"].decode("utf-8"), []) for one in (nope, moved))
    assert after.pop("warm_up") == {"status": "no_plan", "day": None, "tasks": [],
                                    "says": "no week plan: the portfolio file's settings were not read"}
    assert before.pop("warm_up")["status"] == "planned" and after == before
    undefined = dict(trace(moved, SMALL)["report"])["undefined"]
    assert len(undefined) == 2 and "life:BR-1 names no requirement" in undefined[0][2]

    add_site_key(config, BUSY, 'requirements = "req.md"\n')
    code, out, _, err = demo_build(tmp_path, monkeypatch, copy=copy)
    assert code == 0 and err == nope_err
    traced = written_bytes(out)
    # The matrix gains BUSY's section, headed by its unread requirements file (#73); the CSV has no row for it.
    assert {k for k in moved if traced[k] != moved[k]} == {f"sites/{BUSY}.html", "rtm.html"}
    busy = trace(traced, BUSY)
    assert busy["in_trace"] is True and len(dict(busy["report"])["unreadable"]) == 1
    assert "gantry: warning: site" in err and "trace" not in err


# --- the plugin launcher (tools/gantry-build.sh) -----------------------------
# POSIX bash only: Windows is checked by hand at every release. The launcher
# uses bash builtins only, so PATH can hold nothing but stand-in pythons ("shims").

BASH_MISSING = "bash not on PATH"
BASH_CI_SUFFIX = " (CI is set, so a launcher test fails instead of skipping)"
needs_posix_bash = pytest.mark.skipif(
    os.name == "nt", reason="Windows is checked by hand at every release (README, Checks every release runs)"
)


def require_bash(env=None):
    """The bash on PATH; with none, skip, or fail under a truthy CI."""
    env = os.environ if env is None else env
    bash = shutil.which("bash", path=env.get("PATH", ""))
    if bash:
        return bash
    if env.get("CI"):
        pytest.fail(BASH_MISSING + BASH_CI_SUFFIX, pytrace=False)
    pytest.skip(BASH_MISSING)


def launcher_copy(tmp_path):
    copy = tmp_path / "repo"
    skip = shutil.ignore_patterns("out", "__pycache__")
    for part in ("gantry", "tools", "samples"):
        shutil.copytree(ROOT / part, copy / part, ignore=skip)
    install_sample_document(copy / "samples")  # the sample config's portfolio JSON (#12)
    return copy


def shim_dir(tmp_path, names, body=None):
    """A folder of builtins-only stand-ins that log their name and run this Python."""
    folder = tmp_path / "shims"
    folder.mkdir(exist_ok=True)
    assert "'" not in sys.executable
    if body is None:
        body = "exec '" + sys.executable + "' \"$@\"\n"
    for name in names:
        shim = folder / name
        shim.write_bytes(("#!/bin/sh\nprintf '%s\\n' \"${0##*/}\" >> \"$MARK\"\n" + body).encode("utf-8"))
        shim.chmod(0o755)
    return folder


def run_launcher(copy, args, shims, cwd, tmp_path):
    bash = require_bash()
    mark = tmp_path / "mark"
    result = subprocess.run(
        [bash, str(copy / "tools" / "gantry-build.sh"), *args],
        cwd=cwd,
        capture_output=True,
        env={**os.environ, "PATH": str(shims), "MARK": str(mark)},
    )
    names = set(mark.read_text().split()) if mark.exists() else set()
    return result, names


# --- the bash gate (#147) ---


@pytest.fixture
def no_bash(tmp_path, monkeypatch):
    """An empty folder to search for bash, and the current one: Windows looks there too."""
    folder = tmp_path / "empty"
    folder.mkdir()
    monkeypatch.chdir(folder)
    return str(folder)


def test_bash_gate_fails_under_ci(no_bash):
    with pytest.raises(pytest.fail.Exception) as caught:
        require_bash({"CI": "true", "PATH": no_bash})
    assert str(caught.value) == BASH_MISSING + BASH_CI_SUFFIX


@pytest.mark.parametrize("env", [{}, {"CI": ""}], ids=["unset", "empty"])
def test_bash_gate_skips_without_ci(no_bash, env):
    with pytest.raises(pytest.skip.Exception) as caught:
        require_bash({**env, "PATH": no_bash})
    assert str(caught.value) == BASH_MISSING


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes only")
def test_bash_gate_returns_the_bash_on_path(tmp_path):
    stub = tmp_path / "bash"
    stub.write_bytes(b"#!/bin/sh\n")
    stub.chmod(0o755)
    assert require_bash({"CI": "true", "PATH": str(tmp_path)}) == str(stub)


def test_bash_gate_guards_run_launcher(no_bash, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", no_bash)
    monkeypatch.setenv("CI", "true")
    with pytest.raises(pytest.fail.Exception) as caught:
        run_launcher(tmp_path, [], tmp_path, tmp_path, tmp_path)
    assert str(caught.value) == BASH_MISSING + BASH_CI_SUFFIX


def sample_line_count(result):
    return len(result.stdout.decode("utf-8").splitlines())


# A full sample build's stdout: four pages, daily.html (#34), week.html (#38), lanes.html (#288), five look-back
# pages (#300), strategic.html (#23), rtm.html and rtm.csv (#73), the index, the plan file, two trace lines (#20,
# #71) and the fires line (#32), as check_written reads it.
SAMPLE_BUILD_LINES = 20


@needs_posix_bash
def test_launcher_prefers_python(tmp_path):
    copy = launcher_copy(tmp_path)
    shims = shim_dir(tmp_path, ["python", "python3"])
    result, names = run_launcher(copy, [SAMPLE_CONFIG], shims, copy, tmp_path)
    assert result.returncode == 0, result.stderr
    assert sample_line_count(result) == SAMPLE_BUILD_LINES
    assert names == {"python"}


@needs_posix_bash
def test_launcher_falls_back_to_python3(tmp_path):
    copy = launcher_copy(tmp_path)
    shims = shim_dir(tmp_path, ["python3"])
    result, names = run_launcher(copy, [SAMPLE_CONFIG], shims, copy, tmp_path)
    assert result.returncode == 0, result.stderr
    assert sample_line_count(result) == SAMPLE_BUILD_LINES
    assert names == {"python3"}


@needs_posix_bash
def test_launcher_no_python(tmp_path):
    copy = launcher_copy(tmp_path)
    shims = shim_dir(tmp_path, [])
    result, _ = run_launcher(copy, [SAMPLE_CONFIG], shims, copy, tmp_path)
    assert result.returncode == 127
    assert b"python3" in result.stderr


@needs_posix_bash
def test_launcher_reports_failed_version_probe(tmp_path):
    copy = launcher_copy(tmp_path)
    shims = shim_dir(tmp_path, ["python"], body="echo 'not really python'\nexit 9\n")
    result, _ = run_launcher(copy, [SAMPLE_CONFIG], shims, copy, tmp_path)
    assert result.returncode == 1
    assert b"3.11 or later" in result.stderr
    assert b"not really python" in result.stderr


@needs_posix_bash
def test_launcher_one_literal_argument(tmp_path):
    copy = launcher_copy(tmp_path)
    name = "gantry sample $(touch pwned) 'q'.toml"
    (copy / "samples" / "gantry.sample.toml").rename(copy / "samples" / name)
    shims = shim_dir(tmp_path, ["python"])
    result, _ = run_launcher(copy, ["samples/" + name], shims, copy, tmp_path)
    assert result.returncode == 0, result.stderr
    assert sample_line_count(result) == SAMPLE_BUILD_LINES
    assert list(tmp_path.rglob("pwned")) == []


@needs_posix_bash
def test_launcher_P_ignores_cwd_package(tmp_path):
    copy = launcher_copy(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "gantry").mkdir(parents=True)
    (elsewhere / "gantry" / "__init__.py").write_bytes(b'raise SystemExit("decoy gantry imported")\n')
    shims = shim_dir(tmp_path, ["python"])
    config = copy / "samples" / "gantry.sample.toml"
    result, _ = run_launcher(copy, [str(config)], shims, elsewhere, tmp_path)
    assert b"decoy" not in result.stderr
    assert result.returncode == 0, result.stderr
    assert sample_line_count(result) == SAMPLE_BUILD_LINES


@needs_posix_bash
def test_launcher_no_arg_is_usage_error(tmp_path):
    copy = launcher_copy(tmp_path)
    shims = shim_dir(tmp_path, ["python", "python3"])
    result, _ = run_launcher(copy, [], shims, copy, tmp_path)
    assert result.returncode == 2
    assert b"--config" in result.stderr
    result, _ = run_launcher(copy, ["a.toml", "b.toml"], shims, copy, tmp_path)
    assert result.returncode == 2
    assert b"usage:" in result.stderr
    result, _ = run_launcher(copy, [""], shims, copy, tmp_path)
    assert result.returncode == 2
    assert b"--config" in result.stderr


@needs_posix_bash
def test_launcher_dash_leading_config_is_a_value(tmp_path):
    copy = launcher_copy(tmp_path)
    samples = copy / "samples"
    (samples / "gantry.sample.toml").rename(samples / "-dash.toml")
    shims = shim_dir(tmp_path, ["python"])
    result, _ = run_launcher(copy, ["-dash.toml"], shims, samples, tmp_path)
    assert result.returncode == 0, result.stderr
    assert sample_line_count(result) == SAMPLE_BUILD_LINES


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes only")
def test_site_page_mode_follows_umask(tmp_path, capsys):
    config = write_site_tree(tmp_path, {"alpha": hp.fixture_source("page")})
    old = os.umask(0o022)
    try:
        assert site_build(capsys, config, "alpha")[0] == 0
    finally:
        os.umask(old)
    page = tmp_path / "out" / "sites" / "alpha.html"
    assert page.stat().st_mode & 0o777 == 0o644


# --- the cannot-be-in-the-trace warnings (#15) ---------------------------------

UNTRACEABLE = '[site.life]\nrequirements = "l.md"\n[site."bad name"]\nrequirements = "b.md"\n'


def _untraceable_tree(tmp_path, tail=""):
    page = hp.fixture_source("page")
    return write_site_tree(tmp_path, {"life": page, "bad name": page, "alpha": page}, tail=tail)


def _trace_warnings(config):
    path = os.path.abspath(config)
    return [
        f"gantry: warning: {path}: key 'site.life.requirements' is not read: site life has the name of "
        "the installation namespace (br_namespace = 'life'), so it cannot be in the trace",
        f"gantry: warning: {path}: key 'site.bad name.requirements' is not read: site bad name's name "
        "does not match [A-Za-z0-9][A-Za-z0-9_.-]*, so it cannot be in the trace",
    ]


NOT_BUILT_BAD_NAME = "gantry: warning: site bad name is not built: name does not match [A-Za-z0-9][A-Za-z0-9_.-]*"


def test_build_warns_for_untraceable_sites(tmp_path, capsys):
    config = _untraceable_tree(tmp_path)
    index = tmp_path / "out" / "index.html"
    assert main(["build", "--config", str(config)]) == 0
    plain = capsys.readouterr()
    assert plain.err.splitlines() == [NOT_BUILT_BAD_NAME]
    assert "cannot be in the trace" not in index.read_bytes().decode("utf-8")
    append_bytes(config, UNTRACEABLE)
    assert main(["build", "--config", str(config)]) == 0
    captured = capsys.readouterr()
    assert captured.out == plain.out
    assert captured.err.splitlines() == _trace_warnings(config) + [NOT_BUILT_BAD_NAME]
    # The index lists both warnings at the top, by key, with no absolute path.
    text = index.read_bytes().decode("utf-8")
    assert text.count("cannot be in the trace") == 4  # each warning's line and its data entry
    assert str(tmp_path) not in text
    c = load_config(config)
    traced, warnings = in_trace_sites(c, load_sites(c)[0])
    assert traced == {}
    assert [w.key for w in warnings] == ["site.life.requirements", "site.bad name.requirements"]


def test_build_site_mode_prints_trace_warnings(tmp_path, capsys):
    config = _untraceable_tree(tmp_path, UNTRACEABLE)
    code, out, err = site_build(capsys, config, "alpha")
    assert code == 0
    assert out.strip().endswith("alpha.html")
    assert err.splitlines() == _trace_warnings(config)


def test_trace_warning_escapes_name(tmp_path, capsys):
    tail = '[site."a\\tb"]\nrequirements = "x.md"\n'
    config = write_site_tree(tmp_path, {"a\tb": hp.fixture_source("page")}, tail=tail)
    # The one site cannot be built, so no page is written.
    assert main(["build", "--config", str(config)]) == 1
    err = capsys.readouterr().err
    assert err.splitlines()[1:] == [
        "gantry: warning: site a\\tb is not built: name does not match [A-Za-z0-9][A-Za-z0-9_.-]*",
        "gantry: error: no site page was written",
    ]
    assert "site a\\tb's name does not match" in err.splitlines()[0]
    assert "\t" not in err


# --- gantry portfolio (#22) ----------------------------------------------------

PORTFOLIO_FIXTURES = ROOT / "tests" / "fixtures" / "portfolio_file"
MILESTONE_NOTE = ("note: the milestone leaf is not checked here (this command reads no site's leaves); a full gantry build "
                  "checks it and lists the result on the strategic page")


def portfolio_run(capsys, config):
    code = main(["portfolio", "--config", str(config)])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def portfolio_config(tmp_path, fixture):
    shutil.copyfile(PORTFOLIO_FIXTURES / fixture, tmp_path / "p.md")
    return write_config(tmp_path, portfolio_file='"p.md"')


def test_portfolio_sample_exits_0():
    result = run_module("portfolio", "--config", SAMPLE_CONFIG)
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    assert b"\r" not in result.stdout
    assert result.stdout.decode("utf-8").splitlines()[-1] == "0 entries"


def test_portfolio_errors_exit_1(tmp_path, capsys):
    code, out, err = portfolio_run(capsys, portfolio_config(tmp_path, "bad_value_type.md"))
    assert code == 1 and err == ""
    lines = out.splitlines()
    expected = EVERY_FIXTURE["bad_value_type.md"]
    assert lines[0] == "settings"
    assert lines[-1] == f"{len(expected)} entries" == "22 entries"
    body = lines[1:-1]
    assert len(body) == len(expected)
    for (kind, _, line, key_path), printed in zip(expected, body):
        marker = " (advisory)" if kind == "capacity_missing" else ""
        assert printed.startswith(f"  line {line}: {kind}{marker}: {key_path}: "), printed
    assert ("  line 20: bad_value: capacity.agent_lanes: must be an integer, 0 or more, not a boolean; "
            "it is not set") in body
    assert MILESTONE_NOTE not in out


def test_portfolio_groups_by_section(tmp_path, capsys):
    code, out, _ = portfolio_run(capsys, portfolio_config(tmp_path, "duplicate_section.md"))
    assert code == 1
    assert out.splitlines() == [
        "business requirements",
        "  line 20: duplicate_section: a second '## Business requirements' heading; only the first (line 5) is read",
        "1 entry",
    ]


def test_portfolio_prints_bad_milestone(tmp_path, capsys):
    code, out, _ = portfolio_run(capsys, portfolio_config(tmp_path, "bad_milestone.md"))
    assert code == 1
    assert [line for line in out.splitlines() if line.endswith(
        "'3.2.1' is an outline position: name the leaf by its issue id; outline positions move at wbs update")]


def test_portfolio_unset_exits_1(tmp_path, capsys):
    code, out, err = portfolio_run(capsys, write_config(tmp_path))
    assert code == 1 and out == ""
    assert "gantry: error: " in err and "portfolio_file is not set" in err
    assert 'add portfolio_file = "<path>"' in err and "docs/portfolio-file.md" in err


def test_portfolio_config_error_exits_1(tmp_path, capsys):
    code, _, err = portfolio_run(capsys, write_config(tmp_path, config_version="2"))
    assert code == 1
    assert err.startswith("gantry: error:")


@pytest.mark.parametrize("command", ["portfolio", "fires", "refresh", "serve"])
def test_check_command_no_config_exits_2(capsys, command):
    with pytest.raises(SystemExit) as exc:
        main([command])
    assert exc.value.code == 2
    assert "--config" in capsys.readouterr().err


def test_refresh_config_error_exits_1(tmp_path, capsys):
    config = write_config(tmp_path / "cfg", foo="1")
    assert main(["refresh", "--config", str(config)]) == 1
    out, err = capsys.readouterr()
    assert out == "" and err.startswith(f"gantry: error: {config}: ") and "'foo'" in err
    assert not (tmp_path / "cfg" / "refresh").exists()


def test_portfolio_unreadable_names_no_path(tmp_path, capsys):
    config = write_config(tmp_path, portfolio_file='"missing.md"')
    code, out, err = portfolio_run(capsys, config)
    assert code == 1
    assert out.splitlines() == ["the portfolio file", "  portfolio_unreadable: the portfolio file does not exist",
                                "1 entry"]
    assert str(tmp_path) not in out and str(tmp_path) not in err


def test_portfolio_milestone_note(tmp_path, capsys):
    code, out, _ = portfolio_run(capsys, ROOT / SAMPLE_CONFIG)
    assert code == 0
    assert out.splitlines() == [MILESTONE_NOTE, "0 entries"]
    code, out, _ = portfolio_run(capsys, portfolio_config(tmp_path, "capacity_missing.md"))
    assert code == 1
    assert MILESTONE_NOTE not in out
    assert out.splitlines()[-1] == "2 entries"


# --- gantry fires (#30) ----------------------------------------------------------


FIRES_FIXTURES = ROOT / "tests" / "fixtures" / "fires_list"


def fires_run(capsys, config):
    code = main(["fires", "--config", str(config)])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def fires_config(tmp_path, fixture=None, text=None, as_of="2026-11-01"):
    """A config whose fires list is a copy of `fixture` (or `text`), with
    as_of pinned unless `as_of` is None. Its sites are the sample's, none built."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    if fixture is not None:
        shutil.copyfile(FIRES_FIXTURES / fixture, tmp_path / "fires.md")
    if text is not None:
        (tmp_path / "fires.md").write_bytes(text.encode("utf-8"))
    return write_config(tmp_path, fires_list='"fires.md"', as_of=as_of)


def test_fires_bad_entry_exits_1(tmp_path, capsys):
    code, out, err = fires_run(capsys, fires_config(tmp_path, "bad_entries.md"))
    assert code == 1 and err == ""
    lines = out.splitlines()
    assert "line 1: @harbor, 2026-10-24, 8d, still a fire?, unreadable" in lines
    assert "line 1: fires_bad_entry: no state box" in lines
    assert "line 6: @harbor, no date, age unknown, unreadable" in lines
    assert "fires: 12, ended: 0" in lines
    assert lines[-1] == "status: read_with_problems"


def test_fires_stray_fence_exits_0(tmp_path, capsys):
    code, out, err = fires_run(capsys, fires_config(tmp_path, "stray_fence.md"))
    assert code == 0 and err == ""
    assert out.splitlines() == [
        "line 3: @harbor, 2026-10-24, 8d, still a fire?",
        "fires: 1, ended: 0",
        "skipped_empty: 0, skipped_in_fences: 1",
        "status: read",
    ]


def test_fires_unset_exits_1(tmp_path, capsys):
    code, out, err = fires_run(capsys, write_config(tmp_path))
    assert code == 1
    assert out.splitlines() == ["status: not_configured"]
    assert err.startswith("gantry: error: ") and "fires_list is not set" in err
    assert 'add fires_list = "<path>"' in err and "docs/fires-list.md" in err


def test_fires_unreadable_names_no_path(tmp_path, capsys):
    config = write_config(tmp_path, fires_list='"missing.md"')
    code, out, err = fires_run(capsys, config)
    assert code == 1 and err == ""
    # Nothing was read, so no count line says "0 fires".
    assert out.splitlines() == ["fires_list_unreadable: fires_list: the fires list does not exist",
                                "status: not_read"]
    assert str(tmp_path) not in out and str(tmp_path) not in err


def test_fires_config_error_exits_1(tmp_path, capsys):
    code, _, err = fires_run(capsys, write_config(tmp_path / "version", config_version="2"))
    assert code == 1 and err.startswith("gantry: error:")
    code, _, err = fires_run(capsys, write_config(tmp_path / "devagent", devagent_config='"nope.toml"'))
    assert code == 1 and err.startswith("gantry: error:") and "devagent" in err


def test_fires_unpinned_uses_now(tmp_path, capsys, monkeypatch):
    import datetime as dt

    from gantry import cli

    class MidDay(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 10, 24, 12, 0)

    monkeypatch.setattr(cli, "datetime", MidDay)
    text = "- [ ] 2026-10-24 09:00 @harbor a same-day timed entry\n"
    # No as_of: the reference is now, mid-day, so the entry is 3 hours old.
    code, out, _ = fires_run(capsys, fires_config(tmp_path / "unpinned", text=text, as_of=None))
    assert code == 0
    assert out.splitlines()[0] == "line 1: @harbor, 2026-10-24 09:00, 0d 3h"
    # as_of set to that day: the reference is 00:00, so the entry is in the future.
    code, out, _ = fires_run(capsys, fires_config(tmp_path / "pinned", text=text, as_of="2026-10-24"))
    assert code == 1
    lines = out.splitlines()
    assert lines[0] == "line 1: @harbor, 2026-10-24 09:00, 0d 0h"
    assert "line 1: fires_future_date: the entry is dated after the reference time; its age is 0" in lines


def test_fires_sites_not_built_are_sites(tmp_path, capsys):
    names = sorted(NOT_BUILT)
    assert len(names) == 2
    text = "".join(f"- [ ] 2026-10-24 @{name} a fire at a site that is not built\n" for name in names)
    code, out, _ = fires_run(capsys, fires_config(tmp_path, text=text))
    assert code == 0
    assert "(not a site)" not in out and "fires_unknown_site" not in out
    assert out.splitlines()[:2] == [f"line {i}: @{name}, 2026-10-24, 8d, still a fire?"
                                    for i, name in enumerate(names, 1)]


def test_fires_unknown_site_is_marked(tmp_path, capsys):
    code, out, _ = fires_run(capsys, fires_config(tmp_path, text="- [ ] 2026-10-31 @nowhere x\n"))
    assert code == 1
    lines = out.splitlines()
    assert lines[0] == "line 1: @nowhere (not a site), 2026-10-31, 1d"
    assert "line 1: fires_unknown_site: @nowhere names no site in this installation" in lines


def test_fires_sample_exits_0():
    result = run_module("fires", "--config", SAMPLE_CONFIG)
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    assert b"\r" not in result.stdout
    assert result.stdout.decode("utf-8").split("\n") == [
        "line 6: @harbor, 2026-01-19, 1d",
        "line 8: no site, 2026-01-18, 2d",
        "line 9: @quarry, 2026-01-12, 8d, still a fire?",
        "line 10: no site, 2026-01-19 16:30, 0d 7h",
        "fires: 4, ended: 2",
        "skipped_empty: 0, skipped_in_fences: 0",
        "status: read",
        "",
    ]


# --- the portfolio JSON stops the build when it cannot be read (#12) ---------------------------

from helpers_config import snapshot as tree_snapshot  # noqa: E402


def document_tree(tmp_path):
    """(config path, document path, out folder) of a one-site tree with an old build in out/."""
    folder = tmp_path / "tree"
    config = write_site_tree(folder, {"alpha": hp.fixture_source("page")})
    out = folder / "out"
    assert run_main("--config", str(config))[0] == 0
    return config, folder / "portfolio.json", out


RUNS = {
    "full": lambda config, tmp: (),
    "site": lambda config, tmp: ("--site", "alpha"),
    "output-dir": lambda config, tmp: ("--output-dir", str(tmp / "gen")),
}


@pytest.mark.parametrize("run", list(RUNS))
def test_missing_document_exits_1_output_unchanged(tmp_path, run):
    config, document, out = document_tree(tmp_path)
    document.unlink()
    before = tree_snapshot(out)
    code, stdout, stderr = run_main("--config", str(config), *RUNS[run](config, tmp_path))
    assert (code, stdout) == (1, "")
    assert stderr == (f"gantry: error: {document}: devagent's portfolio JSON does not exist. Run devagent's "
                      "aggregator first (/devagent:portfolio).\n")
    assert tree_snapshot(out) == before
    assert not (tmp_path / "gen").exists() and not (out / "build.json").exists()


def rewrite(document, fn):
    doc = json.loads(document.read_bytes())
    document.write_bytes(hp.sp.dumps(fn(doc)))


@pytest.mark.verifies("gantry:EI-2")
def test_unknown_major_exits_1_naming_both_versions(tmp_path):
    config, document, out = document_tree(tmp_path)
    rewrite(document, lambda doc: {**doc, "schema_version": "2.0"})
    before = tree_snapshot(out)
    code, _, stderr = run_main("--config", str(config))
    assert code == 1
    assert stderr == (f'gantry: error: {document}: portfolio schema_version "2.0" is not supported: Gantry reads '
                      "major 1 (schema 1.3)\n")
    assert tree_snapshot(out) == before


@pytest.mark.parametrize("data, says", [
    (b"{not json", "is not valid JSON: syntax error at line 1 column 2"),
    (b'{"schema": "devagent-portfolio", "schema_version": "1.3"}\n',
     "not a portfolio document Gantry can read: $.generated_at: not an RFC 3339 UTC time"),
])
def test_not_json_or_schema_break_exits_1(tmp_path, data, says):
    config, document, out = document_tree(tmp_path)
    document.write_bytes(data)
    before = tree_snapshot(out)
    code, _, stderr = run_main("--config", str(config))
    assert code == 1 and stderr.startswith(f"gantry: error: {document}: ") and says in stderr, stderr
    assert stderr.count("\n") == 1 and tree_snapshot(out) == before


def test_too_deep_project_stops_the_build_naming_its_place(tmp_path):
    config, document, _ = document_tree(tmp_path)
    nodes = [hp.node(f"N{depth}") for depth in range(66)]
    chain = nodes[-1]
    for parent in reversed(nodes[:-1]):
        chain = {**parent, "children": [chain]}
    rewrite(document, lambda doc: hp.document(hp.project("alpha", chain)))
    code, _, stderr = run_main("--config", str(config))
    assert code == 1
    assert stderr == (f"gantry: error: {document}: not a portfolio document Gantry can read: "
                      "$.projects[0].nodes[64].parent: nests deeper than 64 levels\n")


def test_document_reason_with_control_chars_is_escaped_on_stderr(tmp_path):
    """devagent's status_reason and a schema problem's place reach stderr as one line, no control character."""
    config, document, _ = document_tree(tmp_path)
    folder = document.parent
    (folder / "1").mkdir()
    (folder / "devagent.toml").write_bytes((folder / "devagent.toml").read_bytes() + b'[project.beta]\ndevdoc_dir = "1"\n')
    rewrite(document, lambda doc: hp.append_not_read(doc, "beta", "no_wbs", "no WBS.md\x1b[2J\nhere "))
    code, _, stderr = run_main("--config", str(config))
    assert code == 0
    assert "gantry: warning: site beta is not built: no WBS.md: no WBS.md\\x1b[2J\\nhere\\u2028\n" in stderr
    assert "\x1b" not in stderr and " " not in stderr
    rewrite(document, lambda doc: {**doc, "projects": [{**doc["projects"][0], "nodes": [
        {**doc["projects"][0]["nodes"][0], "meta": {"k\x1b\n": 1}}, *doc["projects"][0]["nodes"][1:]]},
        *doc["projects"][1:]]})
    code, _, stderr = run_main("--config", str(config))
    assert code == 1 and stderr.count("\n") == 1 and "\x1b" not in stderr
    assert "$.projects[0].nodes[0].meta.k\\x1b\\n: not a string or a list of strings" in stderr
