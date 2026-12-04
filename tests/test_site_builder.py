"""The portfolio-document builder the unit tests read site data through (#84).

tests/helpers_portfolio.py builds devagent's portfolio JSON for a test (node,
project, document, site) and narrows the committed written.json to one
project (fixture_doc, fixture_site). Every migrated test module reaches its
site data through hp.site_of, which maps the document with #83's
map_document. These tests pin the builder to what devagent writes.
"""

import hashlib
import json
import os
import re
import sys

import pytest

import commit_check
import helpers_devagent as hd
import helpers_portfolio as hp
import sample_portfolio as sp
import update_expected_leaves as ue
from gantry import deps
from gantry.model import ParsedValue
from gantry.portfolio_json import map_document
from helpers_config import append_bytes, copy_samples, install_sample_document, sample_projects, write_site_tree
from helpers_links import link_dir, symlink
from sample_roles import BUSY, NO_WBS, READABLE, SMALL, UNREADABLE
from test_samples import ROOT

NODE_LINE_RE = re.compile(r"^\s*- \[.\] ", re.M)


def kinds(data, kind):
    return [entry for entry in data.report if entry.kind == kind]


# --- the builder (Task 2) ---------------------------------------------------------------------


def test_auto_report_matches_devagent_on_the_written_fixture():
    doc = hp.written_doc()
    read = [p for p in doc["projects"] if p["status"] == "read"]
    assert len(read) == 17
    for project in read:
        name = project["project"]
        made = sorted((e["source_line"], e["kind"], e["message"]) for e in hp.auto_report(project))
        written = sorted((e["source_line"], e["kind"], e["message"]) for e in doc["parse_report"]
                         if hp.auto_entry(e, name))
        assert made == written, name


def test_site_numbers_nests_and_names():
    data = hp.site(hp.node("Epic", hp.node("A", issue="Issue-1"), hp.node("B")),
                   hp.node("Top", glyph="x", issue="Issue-3"))
    assert [(row.key, row.title, row.parent) for row in data.rows] == [("1", "Epic", None)]
    assert [leaf.key for leaf in data.leaves] == ["Issue-1", "1.2", "Issue-3"]
    assert [leaf.line for leaf in data.leaves] == [2, 3, 4]
    assert [leaf.epic for leaf in data.leaves] == ["1", "1", None]
    assert not data.leaves[2].open
    assert [entry.line for entry in kinds(data, "no_issue")] == [3]
    assert [entry.kind for entry in data.report] == ["no_issue"]
    # site_document (#195): ids unique across the document, bytes only, a Source's report under the site name.
    doc = hp.site_document({"a": hp.source(b"- [ ] A {issue: Issue-1}\n", hp.node("A", issue="Issue-1")),
                            "b": hp.source(b"- [ ] E\n  - [ ] F\n", hp.node("E", hp.node("F")))})
    ids = [n["id"] for p in doc["projects"] for n in p["nodes"]]
    assert ids == ["n1", "n2", "n3"]
    assert [n["parent"] for n in doc["projects"][1]["nodes"]] == [None, "n2"]
    with pytest.raises(TypeError):
        hp.source("x")
    near = hp.site_document({"a": hp.source(b"", report=((3, "near_miss_line", "m"),))})
    assert [(e["project"], e["source_line"], e["kind"]) for e in near["parse_report"]] == [("a", 3, "near_miss_line")]


def test_site_meta_is_parsed_and_ordered():
    (leaf,) = hp.site(hp.node("L", satisfies="a:FR-1", issue="I-1", depends_on=["I-2"])).leaves
    assert list(leaf.meta) == ["satisfies", "issue", "depends_on"]
    assert isinstance(leaf.meta["satisfies"], ParsedValue) and leaf.meta["satisfies"] == "a:FR-1"
    assert leaf.meta["depends_on"] == ["I-2"] and all(isinstance(v, ParsedValue) for v in leaf.meta["depends_on"])
    assert leaf.issue == "I-1"
    data = hp.site(hp.node("L", issue=["I-1"]))
    assert data.leaves[0].issue is None
    assert kinds(data, "no_issue") == []


def test_site_reports_local_unresolved_and_duplicates():
    data = hp.site(hp.node("A", issue="Issue-1", depends_on=["Issue-9"]))
    assert [entry.message for entry in kinds(data, "unresolved_ref")] == [
        deps.MESSAGES["unresolved_ref"].format(line=1, entry="Issue-9")]
    data = hp.site(hp.node("A", issue="Issue-1"), hp.node("B", issue="Issue-1"))
    assert [(entry.line, entry.kind) for entry in data.report] == [(2, "duplicate_issue")]
    doc = hp.document(hp.project("alpha", hp.node("A", issue="Issue-2", depends_on=["beta:Issue-1"])))
    assert doc["parse_report"] == []
    mapped = map_document(doc)
    assert mapped.devagent_report == ()
    assert kinds(mapped.projects[0].data, "unresolved_ref") == []
    assert kinds(mapped.projects[0].data, "duplicate_issue") == []
    # site_document (#195) resolves foreign entries against the whole document, as devagent does
    # (scripts/lib/portfolio.py at the pin, the dep_unresolved branches); a Source never carries them.
    wait = b"- [ ] A {issue: Issue-1, depends_on: [b:Issue-1, b:Issue-9, c:Issue-1, n:Issue-1]}\n"
    doc = hp.site_document({
        "a": hp.source(wait, hp.node("A", issue="Issue-1", depends_on=["b:Issue-1", "b:Issue-9", "c:Issue-1", "n:Issue-1"])),
        "b": hp.source(b"- [ ] B {issue: Issue-1}\n", hp.node("B", issue="Issue-1")), "n": None})
    assert [(e["project"], e["source_line"], e["message"]) for e in doc["parse_report"]] == [
        ("a", 1, "depends_on 'b:Issue-9' matches no issue in project 'b'"),
        ("a", 1, "depends_on 'c:Issue-1' names project 'c', which is not configured"),
        ("a", 1, "depends_on 'n:Issue-1' names project 'n', whose WBS was not read (no_wbs)")]
    foreign = (1, "dep_unresolved", "depends_on 'c:Issue-1' names project 'c', which is not configured")
    with pytest.raises(ValueError, match="site_document"):
        hp.source(wait, report=(foreign,))
    assert not [e for e in hp.fixture_source("page").report if "names project" in e[2]]


def test_explicit_lines_and_bad_order():
    data = hp.site(hp.node("A", issue="I-1", line=15), hp.node("B", issue="I-2"))
    assert [leaf.line for leaf in data.leaves] == [15, 16]
    with pytest.raises(ValueError, match="'B'"):
        hp.site(hp.node("A", issue="I-1", line=15), hp.node("B", issue="I-2", line=15))
    with pytest.raises(ValueError, match="'B'"):
        hp.project("alpha", hp.node("A", line=4), hp.node("B", line=2))
    data = hp.site(hp.node("A", issue="I-1"), hp.node("B", issue="I-2"), start=3)
    assert [leaf.line for leaf in data.leaves] == [3, 4]


def test_fixture_doc_narrows_and_renames():
    doc = hp.written_doc()
    before = sp.dumps(doc)
    narrowed = hp.narrow(doc, "refs", "alpha")
    assert sp.dumps(doc) == before
    assert hp.fixture_doc("refs") == narrowed
    assert [p["project"] for p in narrowed["projects"]] == ["alpha"]
    written = [e for e in doc["parse_report"] if e["project"] == "refs"]
    assert len(narrowed["parse_report"]) == len(written) > 0
    assert {e["project"] for e in narrowed["parse_report"]} == {"alpha"}
    assert [leaf.key for leaf in hp.fixture_site("refs").leaves] == ["Issue-1", "Issue-2", "Issue-3", "Issue-4"]
    assert hp.fixture_site("refs", "beta").leaves[0].deps == ()
    with pytest.raises(ValueError, match="not_utf8"):
        hp.site_of(hp.written_doc(), "not_utf8")
    with pytest.raises(ValueError):
        hp.site_of(hp.written_doc())
    # fixture_source (#195): written.json's nodes and its entries of the kinds auto_report does not write.
    refs = hp.fixture_source("refs")
    assert refs.text == (ROOT / sp.FIXTURE_SOURCES["refs"]).read_bytes()
    from_source = hp.site_of(hp.site_document({"alpha": refs}))
    assert [n.key for n in (*from_source.leaves, *from_source.rows)] == [
        n.key for n in (*hp.fixture_site("refs").leaves, *hp.fixture_site("refs").rows)]
    assert refs.report and not {kind for _, kind, _ in refs.report} & set(hp.AUTO_KINDS) - {"dep_unresolved"}
    assert all(not hp.auto_entry({"project": "refs", "kind": k, "message": m}, "refs") for _, k, m in refs.report)


def test_drop_lines():
    doc = hp.fixture_doc("cycle")
    cut = hp.drop_lines(doc, 2, 3, 4)
    assert len(doc["projects"][0]["nodes"]) == 8
    assert len(cut["projects"][0]["nodes"]) == 5
    assert all(e["source_line"] not in (2, 3, 4) for e in cut["parse_report"])
    assert [leaf.line for leaf in hp.site_of(cut).leaves] == [5, 6, 7, 8, 9]
    rows = hp.fixture_doc("rows")
    row_line = next(n["source_line"] for n in rows["projects"][0]["nodes"]
                    if any(m["parent"] == n["id"] for m in rows["projects"][0]["nodes"]))
    with pytest.raises(ValueError):
        hp.drop_lines(rows, row_line)
    with pytest.raises(ValueError):
        hp.drop_lines(doc, 1)
    with pytest.raises(ValueError, match="Issue-2"):
        hp.drop_lines(doc, 3)


def test_described_fixtures_are_in_line():
    assert list(hp.DESCRIBED) == ["heuristic", "all-estimated"]
    for name, (path, start, nodes) in hp.DESCRIBED.items():
        text = (ROOT / path).read_text(encoding="utf-8")
        assert len(NODE_LINE_RE.findall(text)) == len(hp.flatten(nodes)), name
        data = hp.described_site(name)
        lines = [n.line for n in (*data.leaves, *data.rows)]
        assert min(lines) == start, name


def test_write_site_tree_refuses_bytes(tmp_path):
    # #195: every site carries its portfolio document, so bare WBS.md bytes are refused before anything is written.
    with pytest.raises(TypeError, match=r"hp\.source"):
        write_site_tree(tmp_path, {"alpha": b"- [ ] A\n"})
    assert list(tmp_path.iterdir()) == []


def test_copy_samples_installs_the_committed_document(tmp_path):
    copy = copy_samples(tmp_path / "a")
    assert copy.joinpath(sp.OUT, *sp.DOCUMENT).read_bytes() == sp.SAMPLES_WRITTEN.read_bytes()
    bare = copy_samples(tmp_path / "b", document=False)
    assert not (bare / "devagent" / "out").exists()
    # The writer refuses a link at each folder it makes or writes into, and writes nothing through it.
    for linked in (("out",), ("out", "portfolio")):
        elsewhere = tmp_path / ("elsewhere-" + "-".join(linked))
        elsewhere.mkdir()
        bare = copy_samples(tmp_path / ("linked-" + "-".join(linked)), document=False)
        bare.joinpath("devagent", *linked[:-1]).mkdir(parents=True, exist_ok=True)
        link_dir(elsewhere, bare.joinpath("devagent", *linked))
        with pytest.raises(sp.Refused, match="link"):
            install_sample_document(bare)
        assert list(elsewhere.iterdir()) == []
    bare = copy_samples(tmp_path / "linked-devagent", document=False)
    elsewhere = tmp_path / "elsewhere-devagent"
    bare.joinpath("devagent").rename(elsewhere)
    link_dir(elsewhere, bare / "devagent")
    with pytest.raises(sp.Refused, match="link"):
        install_sample_document(bare)
    assert not (elsewhere / "out").exists()
    if os.name != "nt":  # a file symlink needs a privilege on Windows; the folder legs above use junctions there
        bare = copy_samples(tmp_path / "linked-file", document=False)
        target = bare.joinpath(sp.OUT, *sp.DOCUMENT)
        target.parent.mkdir(parents=True)
        outside = tmp_path / "outside.json"
        outside.write_bytes(b"")
        symlink(outside, target)
        with pytest.raises(sp.Refused, match="link"):
            install_sample_document(bare)
        assert outside.read_bytes() == b""


def test_copy_samples_without_actuals(tmp_path):
    """copy_samples(actuals=False): the copy holds the sample document as devagent writes it of a home
    with no actuals.json (#25), derived from the committed document and never a file of its own."""
    copy = copy_samples(tmp_path, actuals=False)
    raw = copy.joinpath(sp.OUT, *sp.DOCUMENT).read_bytes()
    assert raw == sp.dumps(hp.without_actuals(hp.sample_doc()))
    doc = json.loads(raw.decode("utf-8"))
    assert doc["actuals"] is None
    assert all(p["actuals"] is None and all(item["actuals"] is None for item in p["issues"]) for p in doc["projects"])
    unavailable = [(e["project"], e["source_line"], e["message"]) for e in doc["parse_report"]
                   if e["kind"] == "actuals_unavailable"]
    message = "devagent-home/actuals.json does not exist; actuals are empty; run /devagent:actuals"
    assert unavailable == [(name, None, message) for name in sample_projects()]
    # Only the document differs: the samples' own actuals file is in both copies, and no build reads it.
    with_actuals = copy_samples(tmp_path / "with")
    assert (copy / "actuals" / "actuals.json").read_bytes() == (with_actuals / "actuals" / "actuals.json").read_bytes()
    # Nothing is installed without `document`, whatever `actuals` says.
    assert not (copy_samples(tmp_path / "bare", document=False, actuals=False) / "devagent" / "out").exists()


# --- the committed sample document (Task 3) ---------------------------------------------------


def test_samples_fixture_inputs_are_current():
    tag, _ = hd.read_pin()
    made = json.loads(sp.SAMPLES_PROVENANCE.read_bytes().decode("utf-8"))
    assert made["pin"] == tag
    assert list(made["inputs"]) == list(sp.sample_inputs())
    assert sp.stale_inputs() == [], (
        "samples/ changed since tests/fixtures/portfolio/samples.json was written; regenerate it: "
        f"python3 tools/sample_portfolio.py --fixtures --devagent <a devagent checkout at {tag}>")


def test_samples_fixture_staleness_is_seen(tmp_path):
    copy = copy_samples(tmp_path)
    assert sp.stale_inputs(copy) == []
    append_bytes(copy / BUSY / "WBS.md", "- [ ] Late addition {issue: Issue-99}\n")
    assert sp.stale_inputs(copy) == [f"samples/{BUSY}/WBS.md"]
    # The sample actuals are an input too (#25): a change to the file, or its loss, is seen.
    append_bytes(copy / "actuals" / "actuals.json", "\n")
    assert sp.stale_inputs(copy) == ["samples/actuals/actuals.json", f"samples/{BUSY}/WBS.md"]
    (copy / "actuals" / "actuals.json").unlink()
    assert sp.stale_inputs(copy) == ["samples/actuals/actuals.json", f"samples/{BUSY}/WBS.md"]


def test_samples_fixture_shape():
    tag, version = hd.read_pin()
    raw = sp.SAMPLES_WRITTEN.read_bytes()
    assert raw.endswith(b"}\n") and b"\r" not in raw
    doc = hp.sample_doc()
    assert hp.sample_doc() is not doc
    assert [p["project"] for p in doc["projects"]] == sample_projects()
    status = {p["project"]: p["status"] for p in doc["projects"]}
    assert (status[NO_WBS], status[UNREADABLE]) == ("no_wbs", "unreadable")
    assert {status[name] for name in READABLE} == {"read"}
    assert doc["generated_at"] == sp.FIXED_TIME
    # 12 entries: made with the sample actuals (#25), the document has no actuals_unavailable entry.
    assert len(doc["parse_report"]) == 12
    assert doc["actuals"]["generated_at"] == sp.FIXED_TIME
    mapped = map_document(doc)
    assert sum(len(p.data.leaves) + len(p.data.rows) for p in mapped.projects) == 52
    made = json.loads(sp.SAMPLES_PROVENANCE.read_bytes().decode("utf-8"))
    assert list(made) == ["pin", "devagent_version", "schema_version", "generated_at", "inputs"]
    assert (made["pin"], made["devagent_version"]) == (tag, version)
    assert (made["schema_version"], made["generated_at"]) == (doc["schema_version"], sp.FIXED_TIME)
    assert made["inputs"][f"samples/{NO_WBS}/WBS.md"] is None
    actuals = (sp.SAMPLES / "actuals" / "actuals.json").read_bytes()
    assert list(made["inputs"])[-1] == "samples/actuals/actuals.json"
    assert made["inputs"]["samples/actuals/actuals.json"] == hashlib.sha256(actuals).hexdigest()
    for path in (sp.SAMPLES_WRITTEN, sp.SAMPLES_PROVENANCE):
        assert commit_check.path_form_hits(path.read_bytes().decode("utf-8")) == [], path.name


def test_samples_fixture_matches_the_snapshots():
    made = ue.snapshots(map_document(hp.sample_doc()), hd.read_pin()[0])
    assert list(made) == sample_projects()
    for name, data in made.items():
        assert data == (ue.OUT / f"{name}.json").read_bytes(), name


def test_sample_site_reads_each_readable_sample():
    for name in sorted(READABLE):
        assert hp.sample_site(name).leaves, name
    with pytest.raises(ValueError, match=NO_WBS):
        hp.sample_site(NO_WBS)
    # sample_source (#195): the sample's bytes, or a copy of them, carrying the sample's own reading.
    whole = {name: hp.sample_source(name) for name in sample_projects() if name != NO_WBS}
    assert whole[SMALL].text == (ROOT / "samples" / SMALL / "WBS.md").read_bytes()
    doc = hp.site_document({**whole, NO_WBS: None})
    assert ue.snapshots(map_document(doc), "x") == ue.snapshots(map_document(hp.sample_doc()), "x")
    assert hp.sample_source(SMALL, b"x").text == b"x"


# --- the stored readings of the installable trees (#197) ---------------------------------------


def test_stored_trees_match_their_inputs(tmp_path):
    """Every tree install() copies, the pin its reading was made at, and each input as committed: an
    edit to a fixture WBS.md or devagent.toml reds here, since the build reads only the stored
    reading (#12). Each tree then installs, its document written from the stored readings."""
    fixtures = ROOT / "tests" / "fixtures"
    stored = hp._parsed(hp.TREES)
    trees = sorted(p.parent for p in (fixtures / "week_plan").glob("*/gantry.toml")) + [
        fixtures / "capacity" / "install", fixtures / "capacity" / "install_dep"]
    assert list(stored["trees"]) == [tree.relative_to(fixtures).as_posix() for tree in trees]
    regenerate = ("tests/fixtures/week_plan/trees.json is stale: regenerate it with gen_trees213.py "
                  "(#213's pull request: #197's generator, less the actuals_unavailable entries) against the "
                  "pinned devagent")
    assert stored["pin"] == hd.read_pin()[0], regenerate
    inputs = [path for tree in trees for path in (tree / "devagent.toml", *sorted(tree.rglob("WBS.md")))]
    assert stored["inputs"] == {path.relative_to(fixtures).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                                for path in inputs}, regenerate
    from test_planner import install

    for tree in stored["trees"]:
        install(tmp_path, fixtures / tree)


def test_stored_sources_leave_out_the_actuals_entries():
    """A Source's report is devagent's reading of one WBS.md text. An actuals_unavailable entry is not
    part of it: it belongs to the document's actuals wiring, and a document site_document makes has no
    `actuals` key, where devagent writes no such entry (#213)."""
    assert sum(e["kind"] == "actuals_unavailable" for e in hp.written_doc()["parse_report"]) == 18
    # The sample document is made with the sample actuals (#25): it has none, and one made without has six.
    assert sum(e["kind"] == "actuals_unavailable" for e in hp.sample_doc()["parse_report"]) == 0
    assert sum(e["kind"] == "actuals_unavailable" for e in hp.without_actuals(hp.sample_doc())["parse_report"]) == 6
    sources = [hp.fixture_source(name) for name in sp.FIXTURE_SOURCES if name != "not_utf8"]
    sources += [hp.sample_source(name) for name in sorted(READABLE)]
    sources.append(hp.tree_source("week_plan/two_sites", "a", b""))
    assert len(sources) == 17 + 4 + 1
    for made in sources:
        assert all(kind != "actuals_unavailable" for _, kind, _ in made.report)
    doc = hp.site_document({"alpha": hp.fixture_source("page"), "beta": hp.sample_source(SMALL)})
    assert "actuals" not in doc and all(e["kind"] != "actuals_unavailable" for e in doc["parse_report"])
    assert map_document(doc).actuals == map_document(hp.document()).actuals
    # A test that wants the entries, or a wired document, says so.
    wired = hp.unavailable(hp.with_actuals(doc, {}, generated_at=None), "m")
    assert [e["project"] for e in wired["parse_report"] if e["kind"] == "actuals_unavailable"] == ["alpha", "beta"]


def test_document_report_entries_follow_the_auto_entries():
    entry = ("alpha", 9, "skipped_line", "line 9 looks like a node but is not one")
    doc = hp.document(hp.project("alpha", hp.node("A", issue="Issue-1"), hp.node("B")), report=[entry])
    assert [(e["source_line"], e["kind"]) for e in doc["parse_report"]] == [(2, "leaf_no_issue"), (9, "skipped_line")]
    assert [(e.line, e.kind, e.message) for e in map_document(doc).devagent_report] == [entry[1:]]


def test_append_nodes_keeps_foreign_and_malformed_unresolved():
    # refs.md's nine dep_unresolved entries: only 'Issue-99' is one auto_report writes again. The
    # malformed ones share its wording, and 'alpha:Issue-1' is foreign though the rename makes it read local.
    doc = hp.fixture_doc("refs")
    before = sorted(e["message"] for e in doc["parse_report"] if e["kind"] == "dep_unresolved")
    assert len(before) == 9 and "depends_on 'alpha:Issue-1' names project 'alpha', which is not configured" in before
    out = hp.append_nodes(doc, "alpha", hp.node("Late", issue="Issue-98"))
    assert sorted(e["message"] for e in out["parse_report"] if e["kind"] == "dep_unresolved") == before
    with pytest.raises(ValueError, match="no project 'beta'"):
        hp.append_nodes(doc, "beta", hp.node("Late"))


def test_append_nodes(tmp_path):
    doc = hp.narrow(hp.sample_doc(), SMALL)
    before = sp.dumps(doc)
    nodes = doc["projects"][0]["nodes"]
    last = max(n["source_line"] for n in nodes)
    out = hp.append_nodes(doc, SMALL, hp.node("Late", glyph="x", issue="Issue-99"), hp.node("Loose"))
    assert sp.dumps(doc) == before
    added = out["projects"][0]["nodes"][len(nodes):]
    assert [n["source_line"] for n in added] == [last + 1, last + 2]
    ids = [n["id"] for n in out["projects"][0]["nodes"]]
    assert len(ids) == len(set(ids)) and all(re.fullmatch(r"n[0-9]+", i) for i in ids)
    data = hp.site_of(out, SMALL)
    late = next(leaf for leaf in data.leaves if leaf.key == "Issue-99")
    assert (late.line, late.open) == (last + 1, False)
    assert [entry.line for entry in kinds(data, "no_issue")] == [
        entry.line for entry in kinds(hp.sample_site(SMALL), "no_issue")] + [last + 2]
    # append_project (#195): one read project more, its ids from the document's highest + 1.
    one = hp.site_document({"a": hp.source(b"- [ ] A {issue: Issue-1}\n", hp.node("A", issue="Issue-1"))})
    two = hp.append_project(one, "b", hp.source(b"- [ ] B\n", hp.node("B")))
    assert [p["project"] for p in two["projects"]] == ["a", "b"]
    assert [n["id"] for n in two["projects"][1]["nodes"]] == ["n2"]
    assert [(e["project"], e["kind"]) for e in two["parse_report"]] == [("b", "leaf_no_issue")]
    # rewrite_document (#195): a samples copy's document, changed where it lies; a change that changes nothing fails.
    copy = copy_samples(tmp_path)
    append_bytes(copy / SMALL / "WBS.md", "- [ ] Later {issue: Issue-98}\n")
    assert hp.document_path(copy) == copy.joinpath(sp.OUT, *sp.DOCUMENT)
    hp.rewrite_document(copy, lambda d: hp.append_nodes(d, SMALL, hp.node("Later", issue="Issue-98")))
    written = json.loads(copy.joinpath(sp.OUT, *sp.DOCUMENT).read_bytes().decode("utf-8"))
    assert "Issue-98" in [leaf.key for leaf in hp.site_of(written, SMALL).leaves]
    with pytest.raises(AssertionError):
        hp.rewrite_document(copy, lambda d: d)
    # No check against the copy's WBS.md remains (#12): the document is the build's only source.
    # The install() layout (#197), as write_site_tree lays a tree out: the document beside devagent.toml,
    # each devdoc_dir relative to the folder.
    tree = tmp_path / "tree"
    write_site_tree(tree, {"a": hp.source(b"- [ ] A {issue: Issue-1}\n", hp.node("A", issue="Issue-1"))})
    assert hp.document_path(tree) == tree / "portfolio.json"
    append_bytes(tree / "0" / "WBS.md", "- [ ] B {issue: Issue-2}\n")
    hp.rewrite_document(tree, lambda d: hp.append_nodes(d, "a", hp.node("B", issue="Issue-2")))
    written = json.loads((tree / "portfolio.json").read_bytes().decode("utf-8"))
    assert [leaf.key for leaf in hp.site_of(written, "a").leaves] == ["Issue-1", "Issue-2"]
    with pytest.raises(AssertionError):
        hp.rewrite_document(tree, lambda d: d)
    # An install() copy (#197) holds its document there too, and rewrite_document round-trips on it.
    from test_planner import install

    installed = install(tmp_path, "two_sites")
    assert hp.document_path(installed) == installed / "portfolio.json"
    append_bytes(installed / "a" / "WBS.md", "- [ ] Later {issue: Issue-98}\n")
    hp.rewrite_document(installed, lambda d: hp.append_nodes(d, "a", hp.node("Later", issue="Issue-98")))
    written = json.loads((installed / "portfolio.json").read_bytes().decode("utf-8"))
    assert "Issue-98" in [leaf.key for leaf in hp.site_of(written, "a").leaves]
    with pytest.raises(AssertionError):
        hp.rewrite_document(installed, lambda d: d)
    # A project appended to the document answers the foreign entries that named it.
    waits = hp.site_document({"a": hp.source(b"- [ ] A {issue: Issue-1, depends_on: [c:Issue-1]}\n",
                                             hp.node("A", issue="Issue-1", depends_on=["c:Issue-1"]))})
    assert [e["kind"] for e in waits["parse_report"]] == ["dep_unresolved"]
    answered = hp.append_project(waits, "c", hp.source(b"- [ ] C {issue: Issue-1}\n", hp.node("C", issue="Issue-1")))
    assert answered["parse_report"] == []
    # A project devagent lists but does not read, appended; it answers no foreign entry.
    unread = hp.append_not_read(waits, "c", "no_devdoc_dir", hp.ABSENT_REASON)
    assert [(p.name, p.status, p.reason) for p in map_document(unread).projects][1:] == [
        ("c", "no_devdoc_dir", "the devdoc dir does not exist")]
    assert [e["message"] for e in unread["parse_report"]] == [
        "depends_on 'c:Issue-1' names project 'c', whose WBS was not read (no_devdoc_dir)"]


def test_site_document_not_read_reason_is_devagents():
    # The not-read projects site_document writes are devagent's own, as the aggregator wrote them in samples.json.
    doc = hp.site_document({"x": None, "m": hp.source((ROOT / "samples" / UNREADABLE / "WBS.md").read_bytes())})
    written = {p["project"]: p for p in hp.sample_doc()["projects"]}
    made = {p["project"]: p for p in doc["projects"]}
    for mine, theirs in (("x", NO_WBS), ("m", UNREADABLE)):
        assert (made[mine]["status"], made[mine]["status_reason"]) == (
            written[theirs]["status"], written[theirs]["status_reason"]), mine
        assert made[mine]["nodes"] == written[theirs]["nodes"] == [], mine
    # A project devagent lists but does not read (#197): hp.NotRead, in config order with the others.
    doc = hp.site_document({"d": hp.NotRead("no_devdoc_dir", hp.UNSET_REASON), "x": None})
    assert [(p["project"], p["status"], p["status_reason"], p["nodes"]) for p in doc["projects"]] == [
        ("d", "no_devdoc_dir", "no devdoc dir is configured", []), ("x", "no_wbs", hp.NO_WBS_REASON, [])]
    with pytest.raises(TypeError, match=r"hp\.source"):  # a bare (status, reason) is not a not-read project
        hp.site_document({"d": ("no_devdoc_dir", hp.UNSET_REASON)})


# --- the actuals builders (#213) --------------------------------------------------------------


def test_actuals_builders():
    # A built slot is devagent's whole slot: the schema's four keys, three per session and per event,
    # and the time and token fields the reader drops.
    slot = hp.slot()
    assert sorted(slot) == ["milestones", "sessions", "time", "tokens"]
    assert [sorted(row) for row in slot["sessions"]] == [["cwd_slug", "host", "session"]]
    assert [sorted(row) for row in slot["milestones"]] == [["at", "event", "source"]] * 3
    assert sorted(slot["time"]) == ["agent_busy_s", "agent_wall_s", "fallback_events", "operator_events",
                                    "operator_s", "returns_after_absence"]
    assert sorted(slot["tokens"]) == ["main", "raw", "subagents", "total"]
    assert [sorted(row) for row in slot["tokens"]["raw"]] == [
        ["cache_read", "cache_write_1h", "cache_write_5m", "input", "model", "output"]]
    assert [row["host"] for row in slot["sessions"]] == ["h1"]
    assert (slot["time"]["operator_s"], slot["time"]["agent_wall_s"], slot["tokens"]["total"]) == (
        610.0, 4980.5, 2029120.0)
    assert [(row["at"], row["event"]) for row in slot["milestones"]] == [
        ("2026-11-01T14:02:11Z", "opened"), ("2026-11-02 09:15", "step_done"), ("2026-11-03T18:40:00Z", "mr_merged")]
    # Each part is stated, or null where the schema allows it.
    made = hp.slot(sessions=(("h1", "-a", "s1"), ("h2", "-b", "s2")), time=(1, 2.5), tokens=7, events=())
    assert made["sessions"] == [{"cwd_slug": "-a", "host": "h1", "session": "s1"},
                                {"cwd_slug": "-b", "host": "h2", "session": "s2"}]
    assert (made["time"]["operator_s"], made["time"]["agent_wall_s"], made["tokens"]["total"]) == (1, 2.5, 7)
    assert made["milestones"] == []
    assert hp.slot(events=None)["milestones"] is None
    assert hp.slot(time=None)["time"] is None and hp.slot(tokens=None)["tokens"] is None
    assert hp.slot() is not hp.slot() and hp.slot() == slot
    assert hp.EMPTY_SLOT == {"milestones": None, "sessions": [], "time": None, "tokens": None}
    # with_actuals: a copy with the top-level object, an issues list per project and each slot or null.
    doc = hp.document(hp.project("alpha", hp.node("A", issue="Issue-1"), hp.node("B", issue="Issue-2"),
                                 hp.node("C"), hp.node("Again", issue="Issue-1")),
                      hp.project("beta", hp.node("D", issue="Issue-1")))
    before = sp.dumps(doc)
    wired = hp.with_actuals(doc, {("alpha", "Issue-1"): slot, ("beta", "Issue-1"): hp.EMPTY_SLOT})
    assert sp.dumps(doc) == before and "actuals" not in doc and "issues" not in doc["projects"][0]
    assert wired["actuals"] == {"actuals_version": "1.0", "generated_at": "2026-01-12T09:00:00Z", "unassigned": []}
    assert [p["issues"] for p in wired["projects"]] == [
        [{"issue": "Issue-1", "actuals": slot}, {"issue": "Issue-2", "actuals": None}],
        [{"issue": "Issue-1", "actuals": hp.EMPTY_SLOT}]]
    assert [p["actuals"] for p in wired["projects"]] == [None, None]
    # Nothing else differs from the input.
    rest = {key: value for key, value in wired.items() if key != "actuals"}
    rest["projects"] = [{key: value for key, value in p.items() if key not in ("issues", "actuals")}
                        for p in wired["projects"]]
    assert rest == doc
    # A slot is copied in: changing the copy leaves the caller's slot as it was.
    wired["projects"][0]["issues"][0]["actuals"]["sessions"].clear()
    assert slot["sessions"] and hp.EMPTY_SLOT["sessions"] == []
    assert hp.with_actuals(doc, {}, generated_at=None)["actuals"] is None
    assert hp.with_actuals(doc, {}, generated_at="2026-02-03T04:05:06Z")["actuals"]["generated_at"] == (
        "2026-02-03T04:05:06Z")
    with pytest.raises(ValueError, match="Issue-9"):
        hp.with_actuals(doc, {("alpha", "Issue-9"): slot})
    # A document that holds devagent's own issues entries keeps them, each with its slot.
    written = hp.with_actuals(hp.written_doc(), {("ids", "Issue-3"): slot})
    ids = next(p for p in written["projects"] if p["project"] == "ids")
    assert [entry["issue"] for entry in ids["issues"]] == ["Issue-Fork-1", "Issue-Fork-2", "1.3", "Issue-3", "Issue-4"]
    assert [entry["actuals"] for entry in ids["issues"]] == [None, None, None, slot, None]
    assert all("checklist" in entry for entry in ids["issues"])
    # unavailable: a copy with one line-less entry per project, placed where devagent's report order puts it.
    message = hp.ACTUALS_MISSING.format(path="devagent-home/actuals.json")
    assert message == "devagent-home/actuals.json does not exist; actuals are empty; run /devagent:actuals"
    doc = hp.document(hp.project("alpha", hp.node("A")), hp.project("beta", hp.node("B")),
                      report=[("alpha", None, "bad_model", "no line"), ("gone", 3, "parser_note", "elsewhere")])
    before = sp.dumps(doc)
    out = hp.unavailable(doc, message)
    assert sp.dumps(doc) == before
    assert [(e["project"], e["source_line"], e["kind"]) for e in out["parse_report"]] == [
        ("alpha", None, "actuals_unavailable"), ("alpha", 1, "leaf_no_issue"),
        ("beta", None, "actuals_unavailable"), ("beta", 1, "leaf_no_issue"),
        ("alpha", None, "bad_model"), ("gone", 3, "parser_note")]
    assert [e["message"] for e in out["parse_report"] if e["kind"] == "actuals_unavailable"] == [message] * 2
    assert sum(e["kind"] == "actuals_unavailable" for e in out["parse_report"]) == len(doc["projects"]) == 2
    named = hp.unavailable(doc, message, projects=["beta", "nowhere"])
    assert [(e["project"], e["source_line"], e["kind"]) for e in named["parse_report"]] == [
        ("alpha", 1, "leaf_no_issue"), ("beta", None, "actuals_unavailable"), ("beta", 1, "leaf_no_issue"),
        ("alpha", None, "bad_model"), ("gone", 3, "parser_note"), ("nowhere", None, "actuals_unavailable")]


def test_without_actuals():
    """hp.without_actuals: the document devagent writes of the same projects when its home has no actuals.json."""
    doc = hp.with_actuals(hp.document(hp.project("alpha", hp.node("A", issue="Issue-1"), hp.node("B")),
                                      hp.project("beta", hp.node("C", issue="Issue-1"))),
                          {("alpha", "Issue-1"): hp.slot(), ("beta", "Issue-1"): hp.EMPTY_SLOT})
    doc["projects"][0]["actuals"] = {"overhead": None}  # as devagent copies a project's row
    before = sp.dumps(doc)
    out = hp.without_actuals(doc)
    assert sp.dumps(doc) == before
    # Every slot, every project's field and the top-level object are null.
    assert out["actuals"] is None and [p["actuals"] for p in out["projects"]] == [None, None]
    assert [p["issues"] for p in out["projects"]] == [[{"issue": "Issue-1", "actuals": None}]] * 2
    # One entry per project, where devagent's report order puts it, naming the file as a committed fixture does.
    message = "devagent-home/actuals.json does not exist; actuals are empty; run /devagent:actuals"
    assert [(e["project"], e["source_line"], e["kind"], e["message"]) for e in out["parse_report"]] == [
        ("alpha", None, "actuals_unavailable", message), ("alpha", 2, "leaf_no_issue", "leaf 'B' has no issue"),
        ("beta", None, "actuals_unavailable", message)]
    # Nothing else differs from the input.
    def rest(d):
        kept = {key: value for key, value in d.items() if key not in ("actuals", "parse_report")}
        kept["projects"] = [{**p, "actuals": None, "issues": [{**item, "actuals": None} for item in p["issues"]]}
                            for p in d["projects"]]
        return kept, [e for e in d["parse_report"] if e["kind"] != "actuals_unavailable"]

    assert rest(out) == rest(doc)
    # A document that already has no actuals comes back equal: its entries are replaced, never doubled.
    assert hp.without_actuals(out) == out
    other = hp.unavailable(doc, hp.ACTUALS_STALE.format(path="elsewhere/actuals.json"))
    assert hp.without_actuals(other) == out


# --- the typed `est` (#13) -----------------------------------------------------------------------

EST_KEYS = {"raw", "class", "low_hours", "high_hours", "quantity", "unit", "src"}


def _devagent_module(name, filename):
    """devagent's scripts/lib/<filename> at the pinned checkout, loaded as a module."""
    import importlib.util

    path = hd.require_devagent() / "scripts" / "lib" / filename
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # a dataclass in the module looks its module up while being made
    try:
        spec.loader.exec_module(module)
    finally:
        del sys.modules[name]
    return module


def test_est_readings_match_devagent():
    wbs_parser = _devagent_module("devagent_wbs_parser", "wbs-parser.py")
    assert len(hp.EST_READINGS) >= 20
    for text, row in hp.EST_READINGS.items():
        c = wbs_parser.classify_estimate("est", text)
        assert (c["class"], c["low"], c["high"], c["quantity"], c["unit"]) == row, text


def test_builder_src_matches_devagent_est_src():
    portfolio = _devagent_module("devagent_portfolio", "portfolio.py")
    for meta in ({"est_src": "confirmed"}, {"est_src": "derived"}, {}, {"est_src": "guessed"}):
        (made,) = hp.project("p", hp.node("A", issue="Issue-1", est="3h", **meta))["nodes"]
        assert made["est"]["src"] == portfolio.est_src(meta)[0], meta


def test_builder_writes_est_on_every_node():
    typed = hp.est("time", lo=10, hi=10)
    doc = hp.document(hp.project("p", hp.node("Row", hp.node("A", issue="Issue-1", est="?w"),
                                              hp.node("B", issue="Issue-2", est="3h", est_src="guessed"),
                                              hp.node("C", issue="Issue-3", est="3h", est_json=typed),
                                              hp.node("D", issue="Issue-4"), issue="Issue-5")))
    nodes = {n["text"]: n for n in doc["projects"][0]["nodes"]}
    assert all(set(n["est"]) == EST_KEYS for n in nodes.values())
    assert nodes["A"]["est"]["class"] == "placeholder"
    assert nodes["B"]["est"]["src"] is None
    assert (nodes["C"]["est"]["class"], nodes["C"]["est"]["low_hours"]) == ("time", 10)
    assert "est_json" not in nodes["C"]["meta"]
    assert nodes["D"]["est"]["class"] == "absent"


def test_builder_refuses_unknown_est_text():
    with pytest.raises(KeyError, match="EST_READINGS"):
        hp.project("p", hp.node("A", est="7q"))
