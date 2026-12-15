"""tools/week_plan_trees.py, the generator of tests/fixtures/week_plan/trees.json (#206).

The gated test runs the pinned aggregator from a devagent checkout, under
tests/helpers_devagent.py's rule: it skips on Windows and locally without
GANTRY_DEVAGENT_DIR, and fails under CI without it. Every other test here stubs
the aggregator or reads committed bytes, so it runs everywhere, Windows included
(tests/** is eol=lf, so the committed bytes are LF there too).
"""

import hashlib
import shutil

import pytest

import commit_check
import helpers_devagent as hd
import sample_portfolio as sp
import week_plan_trees as wpt

TWO_SITES = wpt.FIXTURES / "week_plan" / "two_sites"


def committed():
    """trees.json parsed afresh from its bytes: never helpers_portfolio's shared copy."""
    return sp._load(wpt.TREES)


def counts():
    return f"({len(wpt.trees())} trees, {len(wpt.tree_inputs())} inputs)"


def test_render_reproduces_the_committed_bytes():
    doc = committed()
    assert wpt.render(doc["pin"], doc["inputs"], doc["trees"]) == wpt.TREES.read_bytes()


def fake_aggregator(tree, report):
    """A stand-in for sp.run_aggregator that checks the layout it is given and writes one project;
    `report(cwd, da_home)` gives the parse_report."""
    def run(devagent, cwd, da_home):
        original = (tree / "devagent.toml").read_bytes()
        assert (cwd / "devagent.toml").read_bytes() == original
        assert (da_home / "config.toml").read_bytes() == original
        node = {key: f"{key}-value" for key in wpt.NODE_KEYS}
        node.update(est="1d", depth=0)
        doc = {"projects": [{"project": "a", "status": "read", "status_reason": None, "issues": [],
                             "nodes": [node]}],
               "parse_report": report(cwd, da_home)}
        document = da_home.joinpath(*sp.DOCUMENT)
        document.parent.mkdir(parents=True)
        document.write_bytes(sp.dumps(doc))
        return document
    return run


def test_reading_keeps_devagents_reading_less_the_actuals_entries(tmp_path, monkeypatch):
    cycle = {"project": "a", "source_line": 3, "kind": "dep_cycle", "message": "a cycle"}

    def report(cwd, da_home):
        missing = f"{sp.home_text(da_home)}/actuals.json does not exist; actuals are empty"
        return [cycle, {"project": "a", "source_line": None, "kind": sp.ACTUALS_KIND, "message": missing}]

    monkeypatch.setattr(sp, "run_aggregator", fake_aggregator(TWO_SITES, report))
    result = wpt.reading(tmp_path / "devagent", TWO_SITES)
    [project] = result["projects"]
    assert list(project) == ["project", "status", "status_reason", "nodes"]
    assert [list(n) for n in project["nodes"]] == [list(wpt.NODE_KEYS)]
    assert result["parse_report"] == [cycle]
    strings = [text for _, text in commit_check.walk_strings(result)]
    assert strings and not [text for text in strings if commit_check.ABSOLUTE_START_RE.match(text)]


def test_reading_refuses_a_scratch_path(tmp_path, monkeypatch):
    def report(cwd, da_home):
        return [{"project": "a", "source_line": 2, "kind": "skipped_line", "message": f"{sp.posix(cwd)}/WBS.md"}]

    monkeypatch.setattr(sp, "run_aggregator", fake_aggregator(TWO_SITES, report))
    with pytest.raises(sp.Refused) as info:
        wpt.reading(tmp_path / "devagent", TWO_SITES)
    # Exact: commit_check.path_form_hits cannot see a temporary folder, so a looser check would pass a leak.
    assert str(info.value) == "a scratch path would reach trees.json"


def test_write_and_check(tmp_path, monkeypatch, capsys):
    stored = committed()["trees"]
    monkeypatch.setattr(wpt, "reading", lambda devagent, tree: stored[tree.relative_to(wpt.FIXTURES).as_posix()])
    target = tmp_path / "trees.json"

    assert wpt.run(None, check=False, target=target) == 0
    assert target.read_bytes() == wpt.TREES.read_bytes()
    assert capsys.readouterr().out == f"week_plan_trees: wrote trees.json {counts()}\n"

    assert wpt.run(None, check=True, target=target) == 0
    assert capsys.readouterr().out == f"week_plan_trees: trees.json matches {counts()}\n"

    flipped = bytearray(target.read_bytes())
    flipped[-2] ^= 1
    target.write_bytes(bytes(flipped))
    assert wpt.run(None, check=True, target=target) == 1
    assert capsys.readouterr().out == "week_plan_trees: trees.json: differs from what devagent writes\n"
    assert target.read_bytes() == bytes(flipped)

    target.unlink()
    assert wpt.run(None, check=True, target=target) == 1
    assert capsys.readouterr().out == "week_plan_trees: trees.json: missing\n"
    assert not target.exists()


def test_a_render_that_does_not_read_back_is_refused(tmp_path, monkeypatch):
    stored = committed()["trees"]
    monkeypatch.setattr(wpt, "reading", lambda devagent, tree: stored[tree.relative_to(wpt.FIXTURES).as_posix()])
    monkeypatch.setattr(wpt, "render", lambda pin, inputs, data: b'{"pin": null, "inputs": {}, "trees": {}}\n')
    target = tmp_path / "trees.json"
    with pytest.raises(sp.Refused) as info:
        wpt.run(None, check=False, target=target)
    assert str(info.value) == "trees.json would not read back as what was made"
    assert not target.exists()


def test_tree_inputs_follow_the_fixtures(tmp_path):
    """The positive control for test_site_builder's staleness test: an edit to a tree's input is seen."""
    copy = tmp_path / "fixtures"
    for name in ("week_plan", "capacity"):
        shutil.copytree(wpt.FIXTURES / name, copy / name)
    doc = committed()
    assert [t.relative_to(copy).as_posix() for t in wpt.trees(copy)] == list(doc["trees"])
    assert wpt.tree_inputs(copy) == doc["inputs"]
    wbs = next(key for key in doc["inputs"] if key.endswith("/WBS.md"))
    toml = next(key for key in doc["inputs"]
                if key.endswith("/devagent.toml") and key.split("/")[1] != wbs.split("/")[1])
    with (copy / wbs).open("ab") as f:
        f.write(b"- [ ] Late addition\n")
    with (copy / toml).open("ab") as f:
        f.write(b"\n")
    changed = wpt.tree_inputs(copy)
    assert {key for key in doc["inputs"] if changed[key] != doc["inputs"][key]} == {wbs, toml}
    assert changed[wbs] == hashlib.sha256((copy / wbs).read_bytes()).hexdigest()


def test_trees_is_the_helpers_constant():
    import helpers_portfolio as hp

    # Identity: the two paths are already equal; only an alias makes them the same object.
    assert hp.TREES is wpt.TREES


# --- gated: the pinned aggregator -----------------------------------------------------------


def test_stored_trees_regenerate(capsys):
    checkout = hd.require_devagent()
    assert wpt.main(["--check", "--devagent", str(checkout)]) == 0
    assert capsys.readouterr().out == f"week_plan_trees: trees.json matches {counts()}\n"
