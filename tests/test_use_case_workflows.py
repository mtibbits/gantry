"""Workflow tests (#75), one per built use case.

Each walks its use case end to end, from the samples or from test fixtures,
and is linked to the use case with the `verifies` mark: only a test naming a
use case moves its verification state (docs/verification.md, "Use cases").
The issue that builds a use case adds its workflow test here.

Inputs are copies: copy_samples leaves every `out` folder behind, and no
session fixture is used, so each test runs alone as it runs in the suite.
"""

import csv
import io
import re
from contextlib import redirect_stderr, redirect_stdout

import pytest

import helpers_portfolio as hp
from gantry.cli import main
from gantry.requirements import DEFAULT_BR_NAMESPACE, PROJECT_LAYERS, read_requirements
from helpers_config import copy_samples, demo_build, page_links, roots_around, run_main
from helpers_strategic import page_data
from test_samples import ROOT
from test_trace_page import installation

REQUIREMENTS = ROOT / "docs" / "requirements.md"
FIRES_LINE = re.compile(r"^fires: (\d+); sources not fully read: (\d+)$")
FIRE = b"- [ ] 2026-01-20 @lighthouse the lamp room door will not lock\n"


def rtm_rows(out):
    """{ID: {column: value}} from the build's rtm.csv."""
    data = (out / "rtm.csv").read_bytes().decode("utf-8-sig")
    return {row["ID"]: row for row in csv.DictReader(io.StringIO(data, newline=""))}


@pytest.mark.verifies("gantry:UC-6")
def test_uc6_gantry_plans_its_own_work_as_a_site(tmp_path):
    """UC-6: Gantry's own requirements file, as a site's requirements, beside
    another site; the build reads it clean and the trace serves FR-23."""
    text = REQUIREMENTS.read_bytes().decode("utf-8")
    wbs = {
        "gantry": hp.source(b"# Gantry\n\n- [x] Own requirements {issue: Issue-1, satisfies: gantry:FR-23}\n"
                            b"- [ ] Next {issue: Issue-2}\n",
                            hp.node("Own requirements", glyph="x", issue="Issue-1", satisfies="gantry:FR-23"),
                            hp.node("Next", issue="Issue-2"), start=3),
        "harbor": hp.source(b"# Harbor\n\n- [ ] Crane {issue: Issue-1}\n", hp.node("Crane", issue="Issue-1"), start=3),
    }
    config = installation(tmp_path, wbs, {"gantry": text})

    code, stdout, err = run_main("--config", str(config))

    assert code == 0, err
    (trace,) = [line for line in stdout.splitlines() if line.startswith("trace gantry: ")]
    assert trace.startswith("trace gantry: unreadable 0, malformed 0, duplicate 0, misplaced 0, cycle 0, undefined 0,")
    out = tmp_path / "out"
    assert (out / "sites" / "gantry.html").is_file()
    assert "sites/gantry.html" in page_links((out / "index.html").read_bytes().decode("utf-8"))
    rows = rtm_rows(out)
    catalog = read_requirements(roots_around(REQUIREMENTS), REQUIREMENTS, "gantry", layers=PROJECT_LAYERS,
                                br_namespace=DEFAULT_BR_NAMESPACE)
    assert {rid for rid in rows if rid.startswith("gantry:")} == set(catalog.requirements)
    assert rows["gantry:FR-23"]["Served"] == "served"
    assert rows["gantry:FR-23"]["Serving leaves"] == "gantry Issue-1: Own requirements (done, direct)"
    assert rows["gantry:UC-6"]["Served"] == "served"


def lighthouse_unplanned(out):
    (panel,) = [p for p in page_data((out / "strategic.html").read_bytes().decode("utf-8"))["panels"]
                if p["site"] == "lighthouse"]
    return panel["thieves"]["unplanned"]


@pytest.mark.verifies("gantry:UC-8")
def test_uc8_a_recorded_fire_reaches_the_pages(tmp_path, monkeypatch):
    """UC-8: a fire appended to the fires list, as a phone edit would, reaches
    the build's fires count and the site's unplanned thief; Gantry only reads
    the list."""
    before = copy_samples(tmp_path / "before")
    after = copy_samples(tmp_path / "after")
    with open(after / "fires.md", "ab") as fires:
        fires.write(FIRE)

    built = {}
    for name, copy in (("before", before), ("after", after)):
        code, out, stdout, err = demo_build(tmp_path / name, monkeypatch, copy=copy)
        assert code == 0, err
        built[name] = (out, FIRES_LINE.match(stdout.splitlines()[-1]))

    (out_b, line_b), (out_a, line_a) = built["before"], built["after"]
    assert line_b and line_a
    assert int(line_a[1]) == int(line_b[1]) + 1 and line_a[2] == line_b[2]
    thief_b, thief_a = lighthouse_unplanned(out_b), lighthouse_unplanned(out_a)
    assert thief_a["value"] == thief_b["value"] + 1
    assert (thief_b["flagged"], thief_a["flagged"]) == (False, True)
    assert (after / "fires.md").read_bytes() == (before / "fires.md").read_bytes() + FIRE

    listed, err = io.StringIO(), io.StringIO()
    with redirect_stdout(listed), redirect_stderr(err):
        code = main(["fires", "--config", str(after / "gantry.sample.toml")])
    assert code == 0, err.getvalue()
    k = len((after / "fires.md").read_bytes().splitlines())
    assert f"line {k}: @lighthouse, 2026-01-20, 0d" in listed.getvalue().splitlines()
    assert "status: read" in listed.getvalue().splitlines()
    assert "lamp room door" not in listed.getvalue()
