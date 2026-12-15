"""Optional inputs joined onto a site: gantry/inputs.py (#10)."""

import shutil
from dataclasses import fields
from types import SimpleNamespace

import pytest

import helpers_portfolio as hp
from gantry.config import SiteOverride
from gantry.inputs import (MESSAGES, NO_TIERS, NO_TIERS_SCHEMA, PROVENANCE_LABELS, UNEST_WHAT, apply_inputs, has_tiers,
                           scheduled, site_items, site_totals)
from gantry.portfolio_json import map_document
from gantry.model import EST_ABSENT, EST_KINDS, REPORT_KINDS, Estimate, EstValue, Leaf, Models, SiteData, Totals
from gantry.roots import directory_roots
from gantry.sites import SiteEntry
from sample_roles import BUSY, OWN_UNIT, UNESTIMATED
from test_samples import ROOT, SAMPLES

INPUTS = ROOT / "tests" / "fixtures" / "inputs"


def run(tmp_path, data, estimates=INPUTS / "estimates.md", unit=6, configured=None):
    """apply_inputs over site `alpha`'s SiteData, with `estimates` copied in as a dated file."""
    folder = tmp_path / "plan"
    folder.mkdir(parents=True, exist_ok=True)
    if estimates is not None:
        shutil.copyfile(estimates, folder / "estimates-2026-01-01.md")
    sites = {} if configured is None else {"alpha": SiteOverride(None, configured)}
    config = SimpleNamespace(sites=sites, default_unit_hours=unit)
    return apply_inputs(directory_roots([folder]), SiteEntry("alpha", folder, None), data, config)


def est_text():
    return (INPUTS / "est.md").read_bytes().decode("utf-8")


def est_data():
    return hp.fixture_site("est")


def leaf(got, key):
    return next(x for x in got.data.leaves if x.key == key)


def entries(got, kind):
    return [e for e in got.data.report if e.kind == kind]


def test_value_type_fields():
    assert [f.name for f in fields(Estimate)] == ["lo_h", "hi_h", "source", "est_kind", "effort", "provenance"]
    assert [f.name for f in fields(EstValue)] == ["kind", "lo_h", "hi_h", "quantity", "unit", "src", "raw", "why"]
    assert EST_KINDS == ("absent", "placeholder", "time", "non_time", "unparseable")
    assert EST_ABSENT == EstValue("absent") and EST_ABSENT.lo_h is None and EST_ABSENT.src is None
    assert [f.name for f in fields(Leaf)][-1] == "est" and next(f for f in fields(Leaf) if f.name == "est").default is EST_ABSENT
    assert [f.name for f in fields(Models)] == ["thinking", "checking", "source", "classes"]
    assert [f.name for f in fields(Totals)] == ["hours", "hours_lo", "hours_hi", "unestimated_count", "non_time"]


@pytest.mark.verifies("gantry:FR-7", "gantry:EI-3")
def test_time_est_else_default_row_hours_unread(tmp_path):
    # A leaf's time value, else the default unit (#13): a row's hours are never read.
    got = run(tmp_path, est_data())
    a, d, j = leaf(got, "Issue-2").estimate, leaf(got, "Issue-5").estimate, leaf(got, "Issue-12").estimate
    assert (a.source, a.lo_h, a.hi_h, a.effort) == ("est", 3, 3, "M")
    assert (d.source, d.lo_h, d.hi_h, d.effort) == ("est", 16, 24, "S")
    assert (j.source, j.lo_h, j.hi_h, j.est_kind) == ("default", 6, 6, "absent")
    assert leaf(got, "Issue-3").estimate.lo_h == 12  # 1.5d at devagent's 8-hour day


def test_time_value_beats_default_and_ignores_row_hours(tmp_path):
    got = run(tmp_path, est_data())
    a, c, p = (leaf(got, key).estimate for key in ("Issue-2", "Issue-4", "Issue-20"))
    assert (a.source, a.lo_h, a.hi_h) == ("est", 3, 3)  # its row says 10-20
    assert (c.source, c.lo_h, c.hi_h) == ("default", 6, 6)  # 2.5pr; its row says 4-8
    assert (p.source, p.lo_h, p.hi_h) == ("default", 6, 6)  # no est; its row says 5


@pytest.mark.verifies("gantry:FR-5", "gantry:FR-7")
def test_non_time_with_row_takes_default_and_stays_in_non_time(tmp_path):
    got = run(tmp_path, est_data())
    c = leaf(got, "Issue-4").estimate
    assert (c.source, c.lo_h, c.hi_h, c.est_kind, c.effort) == ("default", 6, 6, "non_time", "S")
    assert "Issue-4" in {e.message.split("'")[1] for e in entries(got, "unestimated")}
    assert got.totals.non_time["pr"] == {"quantity": 50.5, "leaves": 2}


@pytest.mark.verifies("gantry:SR-6")
def test_unparseable_is_listed(tmp_path):
    got = run(tmp_path, est_data())
    line = leaf(got, "Issue-7").line
    assert [e.kind for e in got.data.report if e.line == line] == ["est_unparseable", "unestimated"]
    assert entries(got, "est_unparseable")[0].message == (
        f"WBS.md line {line}: est '?3d' on 'Issue-7' is not a time, a placeholder or a quantity "
        "with a unit; it is not used"
    )


def test_ranged_est_adds_midpoint_and_ends(tmp_path):
    got = run(tmp_path, hp.site(hp.node("D", issue="Issue-5", est="2-3d")))
    assert got.totals == Totals(20, 16, 24, 0, {})


def test_range_schedules_at_midpoint(tmp_path):
    got = run(tmp_path, est_data())
    assert leaf(got, "Issue-5").estimate == Estimate(16, 24, "est", "time", "S", "set by the operator")
    alone = run(tmp_path / "b", hp.site_of(hp.keep_lines(hp.fixture_doc("est"), 3, 7)))
    assert (alone.totals.hours, alone.totals.hours_lo, alone.totals.hours_hi) == (20, 16, 24)


@pytest.mark.verifies("gantry:FR-7")
def test_est_fixture_totals(tmp_path):
    # est.md's totals from devagent's reading of it (written.json): Issue-2 3h, Issue-3 1.5d (12) and
    # Issue-5 2-3d (16-24) are time; the 13 other scheduled leaves count at the 6-hour default unit.
    got = run(tmp_path, est_data())
    assert got.totals == Totals(113, 109, 117, 13, {"pr": {"quantity": 50.5, "leaves": 2},
                                                    "H": {"quantity": 3, "leaves": 1}})


def test_cycle_leaves_in_no_total(tmp_path):
    # est.md's lines 22-24: Loop one, Loop two and Waiter.
    cut = hp.site_of(hp.drop_lines(hp.fixture_doc("est"), 22, 23, 24))
    assert run(tmp_path, est_data()).totals == run(tmp_path / "b", cut).totals


def test_parent_row_est_in_no_total(tmp_path):
    # The row's typed est (time 100/100) must not count: without it the totals are the same.
    doc = hp.fixture_doc("est")
    (row,) = [n for n in doc["projects"][0]["nodes"] if n["meta"].get("est") == "100h"]
    assert (row["est"]["class"], row["est"]["low_hours"]) == ("time", 100)
    del row["meta"]["est"]
    row["est"] = hp.est("absent")
    assert run(tmp_path, est_data()).totals == run(tmp_path / "b", hp.site_of(doc)).totals


def test_non_time_without_row_counts_default(tmp_path):
    got = run(tmp_path, hp.site(hp.node("H", issue="Issue-10", est="48pr")))
    assert (got.totals.hours, got.totals.unestimated_count) == (6, 1)
    assert got.totals.non_time == {"pr": {"quantity": 48, "leaves": 1}}


@pytest.mark.verifies("gantry:FR-7")
def test_default_unit_follows_config(tmp_path):
    got = run(tmp_path, hp.site(hp.node("J", issue="Issue-12")), unit=2.5)
    assert (leaf(got, "Issue-12").estimate.lo_h, got.totals.hours) == (2.5, 2.5)


@pytest.mark.verifies("gantry:FR-7")
def test_unestimated_entries_one_per_leaf_with_class(tmp_path):
    got = run(tmp_path, est_data())
    found = entries(got, "unestimated")
    keys = [e.message.split("'")[1] for e in found]
    assert keys == [f"Issue-{n}" for n in (4, 20, 21, 22, 23, 24, 25, 7, 8, 9, 10, 11, 12)]
    whats = (["a non-time est:"] + ["no est:"] * 6 + ["an unparseable est:", "a zero-hour est:"]
             + ["a non-time est:"] * 2 + ["a placeholder est:", "no est:"])
    for e, key, what in zip(found, keys, whats, strict=True):
        assert e.message == f"WBS.md line {e.line}: {key!r} has {what}; it is scheduled at the default unit"
    assert MESSAGES["unestimated"] == "WBS.md line {line}: {key!r} has {what}; it is scheduled at the default unit"


@pytest.mark.verifies("gantry:FR-3", "gantry:EI-3")
def test_models_flags_and_inherit(tmp_path):
    got = run(tmp_path, est_data())
    assert leaf(got, "Issue-21").models == Models("inherit", "sonnet", "estimates_file")
    assert leaf(got, "Issue-20").models == Models("opus", "opus", "estimates_file")
    assert leaf(got, "Issue-22").flags == "spike"
    assert leaf(got, "Issue-12").models is None


def test_non_leaf_and_finished_rows_ignored(tmp_path):
    got = run(tmp_path, est_data())
    assert [r.key for r in got.data.rows if r.key == "Issue-1"] == ["Issue-1"]
    assert leaf(got, "Issue-13").estimate is None
    assert not [e for e in got.data.report if "#1 " in e.message or "#13 " in e.message]


@pytest.mark.verifies("gantry:SR-6")
def test_unmatched_row_reported(tmp_path):
    got = run(tmp_path, est_data())
    lines = (INPUTS / "estimates.md").read_text(encoding="utf-8").split("\n")
    at = next(i for i, line in enumerate(lines, 1) if line.startswith("| #99 |"))
    assert [e.message for e in entries(got, "estimates_row_unmatched")] == [
        f"estimates file 'estimates-2026-01-01.md' line {at}: #99 names no WBS.md line",
    ]


def zero_row(tmp_path, cell):
    """An estimates file whose one row, on line 3, has `cell` as its id."""
    path = tmp_path / "e.md"
    path.write_bytes(("| # | effort | hours | thinking | checking | flags |\n|---|---|---|---|---|---|\n"
                      f"| {cell} | S | 2 | | | |\n").encode("utf-8"))
    return path


@pytest.mark.parametrize("cell, expected", [
    ("#012", "estimates file 'estimates-2026-01-01.md' line 3: #012 names no WBS.md line; it has a leading zero, "
             "so it is read as Issue-012, not Issue-12"),
    ("#00", "estimates file 'estimates-2026-01-01.md' line 3: #00 names no WBS.md line; it has a leading zero, "
            "so it is read as Issue-00, not Issue-0"),
    ("#0", "estimates file 'estimates-2026-01-01.md' line 3: #0 names no WBS.md line"),
], ids=["#012", "#00", "#0"])
def test_leading_zero_unmatched_names_the_zero(tmp_path, cell, expected):
    # The zero is kept, never normalised away; one digit is not a leading zero (#108).
    got = run(tmp_path, hp.site(hp.node("A", issue="Issue-12")), estimates=zero_row(tmp_path, cell))
    assert [e.message for e in entries(got, "estimates_row_unmatched")] == [expected]
    assert leaf(got, "Issue-12").estimate.source == "default"


def test_leading_zero_row_joins_literal_issue(tmp_path):
    got = run(tmp_path, hp.site(hp.node("B", issue="Issue-012")), estimates=zero_row(tmp_path, "#012"))
    assert entries(got, "estimates_row_unmatched") == []
    est = leaf(got, "Issue-012").estimate
    assert (est.source, est.effort) == ("default", "S")  # the row joins: its effort; its hours are not read


def test_tableless_later_file_does_not_fall_back(tmp_path):
    # The later file with no `#` table wins discovery, so the earlier file's
    # rows are not used in its place (#108).
    (tmp_path / "plan").mkdir()
    (tmp_path / "plan" / "estimates-2026-03-01-notes.md").write_bytes(b"Notes only.\n")
    got = run(tmp_path, est_data())
    assert [e.kind for e in got.data.report if e.line is None][:2] == ["estimates_ignored", "estimates_no_table"]
    assert got.estimates is None
    timed = {"Issue-2", "Issue-3", "Issue-5"}
    assert {x.estimate.source for x in scheduled(got.data) if x.key not in timed} == {"default"}


@pytest.mark.verifies("gantry:SR-6")
def test_configured_missing_every_leaf_default(tmp_path):
    got = run(tmp_path, est_data(), configured=tmp_path / "plan" / "gone.md")
    assert [e.kind for e in got.data.report if e.line is None][:1] == ["estimates_unreadable"]
    assert got.estimates is None
    timed = {"Issue-2", "Issue-3", "Issue-5"}
    assert {x.estimate.source for x in scheduled(got.data) if x.key not in timed} == {"default"}


@pytest.mark.verifies("gantry:SR-6")
def test_no_priority_counts_open_leaves(tmp_path):
    got = run(tmp_path, est_data())
    assert [(e.line, e.message) for e in entries(got, "no_priority")] == [
        (None, "14 open leaves have no priority and count as P3"),
    ]
    one = run(tmp_path / "b", hp.site(hp.node("J", issue="Issue-12"), hp.node("K", glyph="x", issue="Issue-13")))
    assert [e.message for e in entries(one, "no_priority")] == ["1 open leaf has no priority and counts as P3"]
    assert entries(run(tmp_path / "c", hp.site(hp.node("J", issue="Issue-12", priority="P2"))), "no_priority") == []


def sample(tmp_path, site):
    folder = tmp_path / site
    shutil.copytree(SAMPLES / site, folder)
    config = SimpleNamespace(sites={}, default_unit_hours=6)
    return apply_inputs(directory_roots([folder]), SiteEntry(site, folder, None), hp.sample_site(site), config)


@pytest.mark.verifies("gantry:FR-3", "gantry:SR-6")
def test_no_model_tiers_entry_iff_no_tiers(tmp_path):
    quarry, harbor = sample(tmp_path, UNESTIMATED), sample(tmp_path, BUSY)
    assert [e.message for e in entries(quarry, "no_model_tiers")] == [NO_TIERS]
    assert entries(harbor, "no_model_tiers") == []
    assert has_tiers(scheduled(harbor.data)) and not has_tiers(scheduled(quarry.data))
    # harbor's WBS.md keys (#14): Issue-6 and Issue-14 both classes, Issue-7 thinking only.
    assert leaf(harbor, "Issue-6").models == Models("opus", "fable", "wbs", ("wbs", "wbs"))
    assert leaf(harbor, "Issue-14").models == Models("sonnet", "sonnet", "wbs", ("wbs", "wbs"))
    assert leaf(harbor, "Issue-7").models == Models("opus", None, "wbs", ("wbs", None))
    rest = {x.key: x.models.source for x in harbor.data.leaves
            if x.open and x.models is not None and x.key not in ("Issue-6", "Issue-14", "Issue-7")}
    assert rest and set(rest.values()) == {"estimates_file"}
    # 8 open leaves with a row, less the 3 with tiers in the JSON.
    assert [e.message for e in entries(harbor, "models_from_estimates_file")] == [
        "model tiers from the estimates file: 5 leaves"]
    orchard = sample(tmp_path, OWN_UNIT)
    assert [e.message for e in entries(orchard, "no_model_tiers")] == [NO_TIERS]


def test_sample_project_source_shows_nothing():
    # orchard's step_models table (samples/devagent/config.toml) gives every class a project source,
    # and orchard has no wbs class: a project class alone is not a tier (#14), so no leaf has one.
    doc = hp.sample_doc()
    (orchard,) = [p for p in doc["projects"] if p["project"] == OWN_UNIT]
    classes = [n["models"][cls] for n in orchard["nodes"] if n["leaf"] for cls in ("thinking", "checking")]
    assert classes and all(c is not None and c["source"] == "project" for c in classes)
    assert all(x.models is None for x in hp.sample_site(OWN_UNIT).leaves)


def test_estimates_source_named(tmp_path):
    harbor = sample(tmp_path, BUSY)
    assert harbor.estimates.name.startswith("estimates-2026-01-15")
    assert str(harbor.estimates.date) == "2026-01-15"
    assert sample(tmp_path, UNESTIMATED).estimates is None


def test_report_stays_sorted(tmp_path):
    report = run(tmp_path, est_data()).data.report
    key = [(e.line is not None, e.line or 0, REPORT_KINDS.index(e.kind)) for e in report]
    assert key == sorted(key)


def test_every_entry_kind_is_known(tmp_path):
    for got in (run(tmp_path, est_data()), sample(tmp_path, UNESTIMATED), sample(tmp_path, BUSY)):
        assert {e.kind for e in got.data.report} <= set(REPORT_KINDS)


def test_site_totals_without_inputs_counts_every_leaf_default():
    data = est_data()
    totals = site_totals(scheduled(data), 6)
    assert (totals.hours, totals.unestimated_count) == (6 * 16, 16)


def test_est_unparseable_text_for_list_value(tmp_path):
    """A list est: devagent parsed is unparseable; the message prints the stored value (#12, item 2)."""
    got = run(tmp_path, hp.site(hp.node("C", issue="Issue-3", est=["2h", "3h"])), estimates=None)
    assert entries(got, "est_unparseable")[0].message == (
        "WBS.md line 1: est ['2h', '3h'] on 'Issue-3' is not a time, a placeholder or a quantity with a unit; "
        "it is not used")


# --- model tiers from the portfolio JSON, the estimates file a per-leaf fallback (#14) ------------

MODELS_ESTIMATES = INPUTS / "models-estimates.md"
# tests/fixtures/portfolio/models.md's leaves by title, and the rows models-estimates.md gives them.
KEYS = {"Both": "Issue-2", "Think only": "Issue-3", "Bad alone": "Issue-4", "Bad beside legal": "Issue-5",
        "Inherit": "Issue-6", "Done keyed": "Issue-7", "No keys": "Issue-8"}
ROWS = {"Issue-2": ("XS", "haiku", "haiku", "f2"), "Issue-3": ("S", "opus", "haiku", "f3"),
        "Issue-4": ("M", "haiku", "sonnet", "f4"), "Issue-5": ("L", "sonnet", "sonnet", "f5"),
        "Issue-6": ("XL", "opus", "opus", "f6"), "Issue-8": ("S", None, None, "f8")}


def models_doc(name="models", minor=None):
    """written.json's project `name` (#14) alone, as site alpha; `minor` sets schema_version."""
    doc = hp.fixture_doc(name)
    if minor is not None:
        doc["schema_version"] = minor
    return doc


def models_run(tmp_path, doc=None, estimates=MODELS_ESTIMATES):
    return run(tmp_path, hp.site_of(models_doc() if doc is None else doc), estimates=estimates)


def row_models(key):
    _, thinking, checking, _ = ROWS[key]
    return Models(thinking, checking, "estimates_file")


@pytest.mark.verifies("gantry:FR-3")
def test_json_tiers_win_per_leaf(tmp_path):
    got = models_run(tmp_path)
    # Neither takes the row's tiers, nor the class the row has and the leaf lacks.
    assert leaf(got, "Issue-2").models == Models("fable", "sonnet", "wbs", ("wbs", "wbs"))
    assert leaf(got, "Issue-3").models == Models("sonnet", None, "wbs", ("wbs", None))
    assert leaf(got, "Issue-5").models == Models(None, "fable", "wbs", (None, "wbs"))


def test_project_class_beside_wbs_is_kept(tmp_path):
    got = models_run(tmp_path, models_doc("models_project"))
    assert leaf(got, "Issue-3").models == Models("sonnet", "opus", "wbs", ("wbs", "project"))


def test_inherit_in_json_blocks_the_row(tmp_path):
    assert ROWS["Issue-6"][1:3] == ("opus", "opus")
    assert leaf(models_run(tmp_path), "Issue-6").models == Models("inherit", None, "wbs", ("wbs", None))


@pytest.mark.verifies("gantry:FR-3")
def test_leaves_without_json_tiers_take_the_row(tmp_path):
    variants = {
        "project-only": hp.set_models(models_doc(), "alpha", 2, thinking=("opus", "project"),
                                      checking=("sonnet", "project")),
        "config-only": hp.set_models(models_doc(), "alpha", 2, thinking=("opus", "config"), checking=None),
        "no models field": hp.set_models(models_doc(), "alpha", 2, thinking=hp.ABSENT, checking=hp.ABSENT),
    }
    for what, doc in variants.items():
        if what == "no models field":
            del next(n for n in doc["projects"][0]["nodes"] if n["source_line"] == 2)["models"]
        got = leaf(models_run(tmp_path / what.replace(" ", "-"), doc), "Issue-2").models
        assert got == row_models("Issue-2") and got.classes is None, what
    # Bad alone: its thinking key is malformed; checking is null, or from the project.
    assert leaf(models_run(tmp_path / "m"), "Issue-4").models == row_models("Issue-4")
    assert leaf(models_run(tmp_path / "p", models_doc("models_project")), "Issue-4").models == row_models("Issue-4")


def test_project_only_without_row_has_no_tiers(tmp_path):
    project = models_doc("models_project")
    assert leaf(models_run(tmp_path, project), "Issue-8").models is None  # its row's tier cells are blank
    assert leaf(models_run(tmp_path / "b", project, estimates=None), "Issue-4").models is None  # no row at all


def test_effort_and_flags_from_every_row(tmp_path):
    for name in ("models", "models_project"):
        got = models_run(tmp_path / name, models_doc(name))
        for key, (effort, _, _, flags) in ROWS.items():
            assert (leaf(got, key).estimate.effort, leaf(got, key).flags) == (effort, flags), (name, key)


def fallback_count(got):
    return [e.message for e in entries(got, "models_from_estimates_file")]


def test_models_from_estimates_file_count(tmp_path):
    got = models_run(tmp_path)
    # Bad alone only: No keys falls back too, but its row's tier cells are blank.
    assert fallback_count(got) == [MESSAGES["models_from_estimates_file_one"]]
    assert MESSAGES["models_from_estimates_file_one"] == "model tiers from the estimates file: 1 leaf"
    assert leaf(got, "Issue-8").models is None
    assert [e.line for e in entries(got, "models_from_estimates_file")] == [None]
    three = models_doc()
    for line in (3, 6):  # Think only and Inherit lose their wbs classes
        hp.set_models(three, "alpha", line, thinking=None, checking=None)
    assert fallback_count(models_run(tmp_path / "three", three)) == [
        MESSAGES["models_from_estimates_file"].format(n=3)] == ["model tiers from the estimates file: 3 leaves"]
    every = hp.set_models(models_doc(), "alpha", 4, thinking=("opus", "wbs"), checking=None)
    assert fallback_count(models_run(tmp_path / "every", every)) == []
    # Held-out leaves count too: the count is over open leaves, not the scheduled ones.
    cycle = models_doc()
    at = {n["source_line"]: n for p in cycle["projects"] if p["project"] == "alpha" for n in p["nodes"]}
    for line, other in ((4, 8), (8, 4)):  # Bad alone and No keys wait on each other
        at[line]["meta"]["depends_on"] = [at[other]["issue"]]
    held = models_run(tmp_path / "held", cycle)
    assert "Issue-4" in held.data.held_out and "Issue-4" not in [x.key for x in scheduled(held.data)]
    assert fallback_count(held) == [MESSAGES["models_from_estimates_file_one"]]


def test_no_model_tiers_message_by_schema(tmp_path):
    def tiers_entries(doc, estimates=None, where="x"):
        return [e.message for e in entries(models_run(tmp_path / where, doc, estimates), "no_model_tiers")]

    assert tiers_entries(hp.fixture_doc("est"), where="est") == [NO_TIERS]
    assert NO_TIERS_SCHEMA == NO_TIERS + ("; the portfolio document's schema version carries no model tiers "
                                          "(they arrive in 1.2)")
    assert tiers_entries(hp.fixture_doc("est") | {"schema_version": "1.1"}, where="est11") == [NO_TIERS_SCHEMA]
    assert tiers_entries(models_doc(), where="m12") == []
    assert tiers_entries(models_doc(minor="1.1"), where="m11") == [NO_TIERS_SCHEMA]
    got = models_run(tmp_path / "m11e", models_doc(minor="1.1"))
    assert entries(got, "no_model_tiers") == []
    assert {x.models.source for x in got.data.leaves if x.models is not None} == {"estimates_file"}
    assert sum(x.models is not None for x in got.data.leaves) == 5


def test_row_hours_unread_for_json_tier_leaves(tmp_path):
    # The row still gives effort and flags; its hours are not read (#13).
    think = leaf(models_run(tmp_path), "Issue-3")
    assert think.models.source == "wbs"
    assert think.estimate == Estimate(6, 6, "default", "absent", "S")
    assert think.flags == "f3"


def test_row_reports_kept_for_json_tier_leaf(tmp_path):
    def counts(got):
        return {kind: len(entries(got, kind)) for kind in ("estimates_row_duplicate", "estimates_column_missing")}

    tiers = models_run(tmp_path / "json")
    assert leaf(tiers, "Issue-2").models.source == "wbs"
    assert counts(tiers) == {"estimates_row_duplicate": 1, "estimates_column_missing": 0}
    assert "#2" in entries(tiers, "estimates_row_duplicate")[0].message
    fallback = hp.set_models(models_doc(), "alpha", 2, thinking=None, checking=None)
    rowed = models_run(tmp_path / "row", fallback)
    assert leaf(rowed, "Issue-2").models.source == "estimates_file"
    assert counts(rowed) == counts(tiers)
    no_thinking = INPUTS / "models-estimates-no-thinking.md"
    for where, doc in (("json-nt", models_doc()), ("row-nt", fallback)):
        got = models_run(tmp_path / where, doc, no_thinking)
        missing = entries(got, "estimates_column_missing")
        assert len(missing) == 1 and "'thinking'" in missing[0].message, where


# --- devagent's typed est (#13) ------------------------------------------------------------------


def est_json_run(tmp_path, estimates=None):
    return run(tmp_path, hp.fixture_site("est_json"), estimates=estimates)


def at_line(got, line):
    return next(x for x in got.data.leaves if x.line == line)


def test_estimate_invariant():
    for lo, hi in ((0, 0), (3, 2), (-1, 2)):
        with pytest.raises(ValueError):
            Estimate(lo, hi, "est", "time", None)
    assert Estimate(0, 4, "est", "time", None).hi_h == 4


@pytest.mark.verifies("gantry:FR-5")
def test_text_and_class_disagree_json_wins(tmp_path):
    got = run(tmp_path, hp.site(hp.node("A", issue="Issue-1", est="3h", est_json=hp.est("time", lo=10, hi=10, raw="3h"))))
    assert leaf(got, "Issue-1").estimate.lo_h == 10
    typed = hp.est("non-time", quantity=7, unit="pr", raw="3h")
    got = run(tmp_path / "b", hp.site(hp.node("A", issue="Issue-1", est="3h", est_json=typed)))
    assert leaf(got, "Issue-1").estimate.source == "default"
    assert got.totals.non_time == {"pr": {"quantity": 7, "leaves": 1}}


def test_non_time_summed_per_unit_at_default(tmp_path):
    got = est_json_run(tmp_path)
    points = at_line(got, 11).estimate
    assert (points.source, points.est_kind, points.lo_h) == ("default", "non_time", 6)
    # Lines 4-7 and 13 are time (3, 8, 2-4, 40, 8-16); six leaves count at the default unit. Points' 5 is
    # in no hour figure, and the parent rows' 48 pr and 80 h are in no total.
    assert got.totals == Totals(102, 97, 107, 6, {"pt": {"quantity": 5, "leaves": 1}})


def test_token_value_ignored(tmp_path):
    tokens = at_line(est_json_run(tmp_path), 10)
    assert (tokens.title, tokens.estimate.source, tokens.estimate.est_kind) == ("Tokens", "default", "absent")
    assert "k" not in est_json_run(tmp_path / "b").totals.non_time


@pytest.mark.verifies("gantry:FR-7", "gantry:SR-6")
def test_unknown_class_unestimated_and_listed(tmp_path):
    got = run(tmp_path, hp.site(hp.node("A", issue="Issue-1", est_json=hp.est("sixth", raw="7q"))))
    assert (leaf(got, "Issue-1").estimate.source, leaf(got, "Issue-1").estimate.est_kind) == ("default", "unparseable")
    assert len(entries(got, "est_unparseable")) == 1
    (unest,) = entries(got, "unestimated")
    assert "an unparseable est:" in unest.message


@pytest.mark.verifies("gantry:FR-7")
def test_zero_hour_time_is_unestimated_and_listed(tmp_path):
    got = run(tmp_path, est_data())
    zero = leaf(got, "Issue-8").estimate
    assert zero == Estimate(6, 6, "default", "zero_hour", None, None)
    found = [e for e in entries(got, "unestimated") if "a zero-hour est:" in e.message]
    assert [e.line for e in found] == [leaf(got, "Issue-8").line]
    assert UNEST_WHAT["zero_hour"] == "a zero-hour est:"
    low = run(tmp_path / "b", hp.site(hp.node("A", issue="Issue-1", est_json=hp.est("time", lo=0, hi=4))))
    est = leaf(low, "Issue-1").estimate
    assert (est.source, est.lo_h, est.hi_h, low.totals.hours) == ("est", 0, 4, 2)
    # A forged subnormal range halves to 0: the schedule would plan a 0-hour leaf (#13 review).
    tiny = run(tmp_path / "c", hp.site(hp.node("A", issue="Issue-1", est_json=hp.est("time", lo=0, hi=5e-324))))
    small = leaf(tiny, "Issue-1").estimate
    assert (small.source, small.est_kind, small.lo_h, small.hi_h) == ("default", "zero_hour", 6, 6)


@pytest.mark.verifies("gantry:FR-5")
def test_provenance_labels(tmp_path):
    got = est_json_run(tmp_path)
    assert PROVENANCE_LABELS == {"confirmed": "confirmed estimate", "derived": "derived from history",
                                 None: "set by the operator"}
    labels = {x.line: x.estimate.provenance for x in got.data.leaves}
    assert labels == {4: "confirmed estimate", 5: "derived from history", 6: "set by the operator",
                      7: "set by the operator", 13: "derived from history",
                      8: None, 9: None, 10: None, 11: None, 12: None, 15: None}


# The est fixture's open leaves with an estimates.md row, at the base (census (g), #13): (thinking,
# checking, effort, flags). Their tiers, effort and flags must not move when the row's hours stop counting.
ROW_INPUTS = {
    "Issue-2": ("opus", "fable", "M", None), "Issue-4": ("sonnet", "sonnet", "S", None),
    "Issue-5": ("sonnet", "opus", "S", "research"), "Issue-20": ("opus", "opus", "S", None),
    "Issue-21": ("inherit", "sonnet", "S", None), "Issue-22": ("opus", "opus", "S", "spike"),
    "Issue-23": ("opus", "opus", "S", None), "Issue-24": ("sonnet", "sonnet", "XS", None),
    "Issue-25": ("sonnet", "sonnet", "XS", None),
}


@pytest.mark.verifies("gantry:EI-3")
def test_row_hours_disagree_tiers_effort_flags_kept(tmp_path):
    got = run(tmp_path, est_data())
    for key, (thinking, checking, effort, flags) in ROW_INPUTS.items():
        x = leaf(got, key)
        assert x.models == Models(thinking, checking, "estimates_file"), key
        assert (x.estimate.effort, x.flags) == (effort, flags), key
        assert x.estimate.source in {"est", "default"}, key


def test_est_unparseable_messages(tmp_path):
    got = est_json_run(tmp_path)
    assert [e.message for e in entries(got, "est_unparseable")] == [
        "WBS.md line 12: est 'soon' on 'Issue-10' is not a time, a placeholder or a quantity with a unit; it is not used"]

    def message(typed):
        got = run(tmp_path / str(len(list(tmp_path.iterdir()))), hp.site(hp.node("A", issue="Issue-1", est_json=typed)))
        (entry,) = entries(got, "est_unparseable")
        return entry.message

    assert message(hp.est("sixth", raw="7q")) == (
        "WBS.md line 1: est '7q' on 'Issue-1' has a class this reader does not know; it is not used")
    assert message(hp.est("time", lo=-1, hi=2, raw="9h")) == (
        "WBS.md line 1: est '9h' on 'Issue-1' has an hour bound that is negative, inverted or too large; "
        "it is not used")
    assert message(hp.est("unparseable")).startswith("WBS.md line 1: est (none) on 'Issue-1' is not a time")
    assert message(hp.est("sixth")).startswith("WBS.md line 1: est (none) on 'Issue-1' has a class")
    assert message(hp.est("time", lo=-1, hi=2)).startswith("WBS.md line 1: est (none) on 'Issue-1' has an hour")
    assert MESSAGES["est_unparseable"] == ("WBS.md line {line}: est {raw} on {key!r} is not a time, a placeholder "
                                           "or a quantity with a unit; it is not used")
    assert MESSAGES["est_unparseable_class"] == ("WBS.md line {line}: est {raw} on {key!r} has a class this reader "
                                                 "does not know; it is not used")
    assert MESSAGES["est_unparseable_bound"] == ("WBS.md line {line}: est {raw} on {key!r} has an hour bound that "
                                                 "is negative, inverted or too large; it is not used")


@pytest.mark.parametrize("text, quantity, unit", [("3H", 3, "H"), ("3D", 3, "D"), ("3W", 3, "W"), ("2k", 2, "k"),
                                                  ("0pr", 0, "pr")])
@pytest.mark.verifies("gantry:FR-5")
def test_shapes_devagent_accepts(tmp_path, text, quantity, unit):
    # The stopgap listed these as unparseable; devagent reads each as a non-time quantity (#13).
    got = run(tmp_path, hp.site(hp.node("A", issue="Issue-1", est=text)))
    est = leaf(got, "Issue-1").estimate
    assert (est.source, est.est_kind) == ("default", "non_time")
    assert got.totals.non_time == {unit: {"quantity": quantity, "leaves": 1}}
    assert entries(got, "est_unparseable") == []


def test_no_est_classifier_left():
    import re
    import subprocess

    assert not (ROOT / "gantry" / "est_rules.py").exists()
    listed = subprocess.run(["git", "ls-files", "gantry/*.py", "tools/*.py"], cwd=ROOT, capture_output=True,
                            text=True, check=True).stdout.split()
    assert len(listed) >= 40  # so the scan cannot pass over nothing
    for name in listed:
        path = ROOT / name
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for word in ("est_rules", "HOURS_PER_UNIT", "DAYS_PER_WEEK"):
            assert word not in text, (name, word)
        assert not re.search(r"\bclassify_est\b", text), name
    from gantry import estimates_file
    assert "hours" not in estimates_file.READ_COLUMNS


def test_unparseable_listed_once(tmp_path):
    got = est_json_run(tmp_path)
    assert [e.line for e in entries(got, "est_unparseable")] == [12]
    shown = map_document(hp.fixture_doc("est_json")).devagent_report
    assert [e for e in shown if e.line == 12] == []


# --- the schedule items (#136) --------------------------------------------------------


def test_site_items_unit_reaches_unestimated_hours():
    # Raw SiteData, never through apply_inputs (which gives every open leaf an Estimate):
    # a leaf with none is planned at the unit site_items is given.
    from test_attention import make_leaf

    est = Estimate(2.0, 4.0, "est", "time", None, None)
    leaves = (make_leaf("Issue-1", 1), make_leaf("Issue-2", 2, estimate=est), make_leaf("Issue-3", 3))
    data = SiteData(leaves, (), (("Issue-1", "Issue-2"),), (), (), schema_models=True)
    si = site_items(data, 7.5)
    assert {item["key"]: item["hours"] for item in si.items} == {"Issue-1": 7.5, "Issue-2": 3.0, "Issue-3": 7.5}
    assert si.unestimated == frozenset({"Issue-1", "Issue-3"})
    assert [item["preds"] for item in si.items] == [[], ["Issue-1"], []]
    assert si.links == [("Issue-1", "Issue-2")]
