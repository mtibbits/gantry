"""The site list: read only from devagent's config.toml (#7).

Sample site names come from sample_roles and from the parsed sample config,
never as literals. Fixture-only names are the local constants below.
"""

import os
from pathlib import Path

import pytest

import helpers_portfolio as hp
from gantry import config as cfg
from gantry import sites as st
from gantry.cli import main
from helpers_config import append_bytes, copy_samples, sample_projects, settle_wbs, write_config
from sample_roles import LOOK_BACKS, NO_WBS, READABLE, UNREADABLE
from test_samples import GANTRY_SAMPLE, SAMPLES

ZETA, ALPHA, FERRY, NODIR = "zeta", "alpha", "ferry", "nodir"
BAD_NAME = "bad name"


def fixture_config(tmp_path, devagent_text, gantry_tail=""):
    """A gantry config beside a devagent config holding `devagent_text`."""
    p = write_config(tmp_path, tail=gantry_tail)
    (tmp_path / "devagent.toml").write_bytes(devagent_text.encode("utf-8"))
    return p


def site_list(config_path):
    return st.load_sites(cfg.load_config(config_path))


@pytest.mark.verifies("gantry:SR-1")
def test_sites_are_parsed_project_keys_in_order(tmp_path):
    sites, warnings = site_list(GANTRY_SAMPLE)
    assert [s.name for s in sites] == sample_projects()
    assert warnings == []
    devagent = (
        f"[project.{ZETA}.permissions]\nallow = 1\n"
        f'[project.{ALPHA}]\ndevdoc_dir = "a"\n'
        f'[project.{ZETA}]\ndevdoc_dir = "z"\n'
    )
    sites, _ = site_list(fixture_config(tmp_path, devagent))
    assert [s.name for s in sites] == [ZETA, ALPHA]


def test_subtables_are_fields_not_sites(tmp_path):
    devagent = (
        f'[project.{ALPHA}]\ndevdoc_dir = "a"\n'
        f"[project.{ALPHA}.permissions]\nallow = 1\n"
        f'[project.{ALPHA}.step_models]\ndraft = "x"\n'
        f'[project.{ALPHA}.issue_source]\nbackend = "github"\n'
    )
    sites, _ = site_list(fixture_config(tmp_path, devagent))
    assert [s.name for s in sites] == [ALPHA]
    sample_sites, _ = site_list(GANTRY_SAMPLE)
    assert len(sample_sites) == len(sample_projects()) == 6


@pytest.mark.verifies("gantry:SR-1")
def test_added_project_appears_without_gantry_config_change(tmp_path):
    copy = copy_samples(tmp_path)
    gantry_config = copy / GANTRY_SAMPLE.name
    gantry_before = gantry_config.read_bytes()
    append_bytes(copy / "devagent" / "config.toml", f'\n[project.{FERRY}]\ndevdoc_dir = "../{sorted(READABLE)[0]}"\n')
    sites, _ = site_list(gantry_config)
    assert gantry_config.read_bytes() == gantry_before
    assert sites[-1].name == FERRY
    assert sites[-1].problem is None
    assert [s.name for s in sites] == sample_projects() + [FERRY]


@pytest.mark.verifies("gantry:SR-6")
def test_problem_sites_listed_run_exits_0(tmp_path, capsys):
    copy = copy_samples(tmp_path)
    gantry_config = copy / GANTRY_SAMPLE.name
    append_bytes(
        copy / "devagent" / "config.toml",
        f'\n[project.{NODIR}]\nx = 1\n\n[project."{BAD_NAME}"]\ndevdoc_dir = "../{sorted(READABLE)[0]}"\n',
    )
    hp.rewrite_document(copy, lambda doc: hp.append_project(
        hp.append_not_read(doc, NODIR, "no_devdoc_dir", hp.UNSET_REASON), BAD_NAME, hp.sample_source(sorted(READABLE)[0])))
    sites, _ = site_list(gantry_config)
    problems = {s.name: s.problem for s in sites}
    assert problems[NODIR] == "no devdoc_dir"
    assert problems[BAD_NAME] == "name does not match [A-Za-z0-9][A-Za-z0-9_.-]*"
    capsys.readouterr()
    assert main(["build", "--config", str(gantry_config)]) == 0
    captured = capsys.readouterr()
    # The problem sites are not built and say why; the readable ones are built.
    err = captured.err.splitlines()
    # Its own status agrees with the document's: the line shows the document's words and reason (#12).
    assert f"gantry: warning: site {NODIR} is not built: no devdoc_dir: {hp.UNSET_REASON}" in err
    assert f"gantry: warning: site {BAD_NAME} is not built: name does not match [A-Za-z0-9][A-Za-z0-9_.-]*" in err
    # The paths of the pages, the week view (#38), lanes.html (#288), the look-back pages (#300), strategic.html
    # (#23), rtm.html and rtm.csv (#73), the index and the plan file, then the in-trace sample sites' trace lines
    # (#20, #71), then the fires line (#32): marsh's WBS.md and each problem site's P0 and STUCK sources
    # are not read.
    lines = captured.out.splitlines()
    assert len(lines) == len(READABLE) + len(LOOK_BACKS) + 11
    assert lines[-1] == "fires: 9; sources not fully read: 5"


def test_control_character_names_print_escaped(tmp_path, capsys):
    copy = copy_samples(tmp_path)
    gantry_config = copy / GANTRY_SAMPLE.name
    # TOML escapes inside quoted keys: a tab, a newline, an ESC, and (under
    # [project]) a non-table site whose problem message would name it.
    append_bytes(
        copy / "devagent" / "config.toml",
        '\n[project."a\\tb"]\nx = 1\n'
        '[project."c\\nd"]\nx = 1\n'
        '[project."e\\u001bf"]\nx = 1\n'
        '[project]\n"g\\u001bh" = 1\n',
    )

    def listed(doc):  # as devagent v3.5.0 lists them: "c\nd" as c, and no g\x1bh (not a table)
        for name in ("a\tb", "c", "e\x1bf"):
            doc = hp.append_not_read(doc, name, "no_devdoc_dir", hp.UNSET_REASON)
        return doc

    hp.rewrite_document(copy, listed)
    sites, _ = site_list(gantry_config)
    assert [s.name for s in sites][-4:] == ["a\tb", "c\nd", "e\x1bf", "g\x1bh"]
    capsys.readouterr()
    assert main(["build", "--config", str(gantry_config)]) == 0
    captured = capsys.readouterr()
    assert "\x1b" not in captured.out + captured.err
    lines = captured.err.split("\n")
    assert lines.pop() == ""
    # First the document's own warning: devagent lists "c\nd" as project c, which devagent's config, as
    # Gantry reads it, does not name (#12). Then one line per site not built: the two unreadable samples,
    # then the four names, each keeping Gantry's own refusal (a name is not compared with the document).
    assert lines[0] == (f"gantry: warning: {gantry_config.resolve()}: portfolio JSON out of date with devagent's "
                        f"config: project c is in the document and not in {(copy / 'devagent' / 'config.toml').resolve()}; "
                        "re-run devagent's aggregator")
    assert len(lines) == 1 + len(sites) - len(READABLE)
    prefix, reason = "gantry: warning: site ", " is not built: name does not match [A-Za-z0-9][A-Za-z0-9_.-]*"
    assert lines[-4:] == [prefix + name + reason for name in ("a\\tb", "c\\nd", "e\\x1bf", "g\\x1bh")]


def test_control_character_site_names_are_out_of_date_not_matched(tmp_path):
    """A site name devagent reads otherwise than Gantry (#195 redmr INFO 5) is never matched to a project
    of another name (#12): "c\nd" keeps Gantry's refusal and devagent's "c" is document-only; "g\x1bh",
    which devagent does not list, is matched to nothing."""
    from gantry.build import build_all

    copy = copy_samples(tmp_path)
    append_bytes(copy / "devagent" / "config.toml", '\n[project."c\\nd"]\nx = 1\n[project]\n"g\\u001bh" = 1\n')
    hp.rewrite_document(copy, lambda doc: hp.append_not_read(doc, "c", "no_devdoc_dir", hp.UNSET_REASON))
    result = build_all(cfg.load_config(copy / GANTRY_SAMPLE.name))
    summaries = {s.name: s for s in result.summaries}
    for name in ("c\nd", "g\x1bh"):
        assert (summaries[name].status, summaries[name].reason) == (
            "not_built", "name does not match [A-Za-z0-9][A-Za-z0-9_.-]*")
    assert "c" not in summaries
    (warning,) = [w for w in result.warnings if w.key == "portfolio_json"]
    assert ": project c is in the document and not in " in warning.message
    assert "\n" not in warning.message and "\x1b" not in warning.message


def test_unmatched_site_table_warns(tmp_path, capsys):
    copy = copy_samples(tmp_path)
    gantry_config = copy / GANTRY_SAMPLE.name
    append_bytes(gantry_config, f"\n[site.{FERRY}]\n")
    config = cfg.load_config(gantry_config)
    sites, warnings = st.load_sites(config)
    dfile = config.devagent_config
    assert warnings == [st.SiteWarning(f"site.{FERRY}", f"{config.path}: [site.{FERRY}] names no project in {dfile}")]
    assert len(sites) == len(sample_projects())
    capsys.readouterr()
    assert main(["build", "--config", str(gantry_config)]) == 0
    captured = capsys.readouterr()
    assert "gantry: warning:" in captured.err
    assert f"site.{FERRY}" in captured.err
    # The paths of the pages, the week view (#38), lanes.html (#288), the look-back pages (#300), strategic.html
    # (#23), rtm.html and rtm.csv (#73), the index and the plan file, then the in-trace sample sites' trace lines
    # (#20, #71), then the fires line (#32).
    lines = captured.out.splitlines()
    assert len(lines) == len(READABLE) + len(LOOK_BACKS) + 11
    assert lines[-1] == "fires: 9; sources not fully read: 1"


def test_sample_site_problems():
    sites, _ = site_list(GANTRY_SAMPLE)
    by_name = {s.name: s for s in sites}
    for name in sorted(READABLE | {UNREADABLE}):
        assert by_name[name].problem is None, name
    assert by_name[NO_WBS].problem == "no WBS.md in the planning directory"
    for s in sites:
        assert os.path.samefile(s.planning_dir, SAMPLES / s.name), s.name


def test_problem_checks_order_and_stat(tmp_path):
    (tmp_path / "file-not-dir").write_bytes(b"x\n")
    devagent = (
        '[project]\nstringy = "not a table"\n'
        "[project.numdir]\ndevdoc_dir = 3\n"
        '[project.gone]\ndevdoc_dir = "missing-folder"\n'
        '[project.filedir]\ndevdoc_dir = "file-not-dir"\n'
    )
    sites, _ = site_list(fixture_config(tmp_path, devagent))
    problems = {s.name: s.problem for s in sites}
    assert problems == {
        "stringy": "[project.stringy] is not a table",
        "numdir": "devdoc_dir is not a string",
        "gone": "planning directory does not exist",
        "filedir": "planning directory is not a directory",
    }
    by_name = {s.name: s for s in sites}
    assert by_name["gone"].planning_dir == Path(os.path.normpath(tmp_path / "missing-folder"))
    assert by_name["stringy"].planning_dir is None
    assert by_name["numdir"].planning_dir is None


def test_wbs_folder_is_not_found(tmp_path):
    (tmp_path / "plans" / "WBS.md").mkdir(parents=True)
    sites, _ = site_list(fixture_config(tmp_path, '[project.p]\ndevdoc_dir = "plans"\n'))
    assert sites[0].problem == "WBS.md is not a file"


def test_nul_devdoc_dir_is_a_site_problem_not_a_crash(tmp_path, capsys):
    devagent = (
        '[project.nul]\ndevdoc_dir = "a\\u0000b"\n'
        f'[project.{ALPHA}]\ndevdoc_dir = "plans"\n'
    )
    (tmp_path / "plans").mkdir()
    (tmp_path / "plans" / "WBS.md").write_bytes(b"x\n")
    p = fixture_config(tmp_path, devagent)
    # devagent's portfolio document for this tree (#197), as Gantry reads what its v3.5.0 aggregator writes:
    # the NUL project's directory does not exist for it, and alpha is read with no node. (The aggregator's
    # own bytes also hold schema 1.3's actuals keys and one actuals_unavailable entry per project, which
    # the reader consumes, #213.)
    document = tmp_path / hp.DOC_NAME
    document.write_bytes(hp.sp.dumps(hp.site_document({"nul": hp.NotRead("no_devdoc_dir", hp.ABSENT_REASON),
                                                       ALPHA: hp.source(b"x\n")})))
    settle_wbs(tmp_path)
    sites, _ = site_list(p)
    assert sites[0].problem.startswith("cannot check the planning directory: ")
    assert sites[1].problem is None
    capsys.readouterr()
    assert main(["build", "--config", str(p)]) == 0
    # The page, daily.html (#34), week.html, strategic.html, rtm.html and rtm.csv (#73), the index, the plan file, then the
    # fires line (#32): no fires_list, the NUL site's P0 and STUCK sources are not read, and alpha's WBS.md
    # has no node line.
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 9
    assert lines[-1] == "fires: 0; sources not fully read: 4"


@pytest.mark.parametrize("target,error,expected", [
    ("plans", PermissionError(13, "Permission denied"), "cannot check the planning directory: Permission denied"),
    ("plans", ValueError("path too long"), "cannot check the planning directory: path too long"),
    ("WBS.md", PermissionError(13, "Permission denied"), "cannot check WBS.md: Permission denied"),
    ("WBS.md", ValueError("path too long"), "cannot check WBS.md: path too long"),
])
def test_cannot_check_is_not_absent(tmp_path, monkeypatch, target, error, expected):
    (tmp_path / "plans").mkdir()
    (tmp_path / "plans" / "WBS.md").write_bytes(b"x\n")
    p = fixture_config(tmp_path, '[project.p]\ndevdoc_dir = "plans"\n')
    config = cfg.load_config(p)
    real_stat = os.stat

    def fake_stat(path, *args, **kwargs):
        if Path(path).name == target:
            raise error
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(st.os, "stat", fake_stat)
    sites, _ = st.load_sites(config)
    assert sites[0].problem == expected
