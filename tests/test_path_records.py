"""Each trace row's path record and the foreign-wait texts, pinned (#136).

#136 moves the path's computation from the view into gantry/trace.py. This
module pins what the page carries before and after: each embedded trace row's
key order, `path` and `threshold_path`, and each leaf's `foreign` and fbox
texts, on the sample installation (full and --site builds) and three fixtures
that reach every path state, reason kind, check mode and status. The golden
(tests/fixtures/path_records/records.json) was captured on the old code;
tools/update_path_records.py writes it (`--check` compares).
"""

import json
import re
from dataclasses import replace
from pathlib import Path

import pytest

import helpers_portfolio as hp
from gantry import build
from gantry.config import load_config
from gantry.crosssite import resolve_foreign
from gantry.deps import ForeignWait, foreign_waits, wait_of
from gantry.model import ForeignOutcome
from gantry.sites import config_roots
from gantry.trace import build_installation_trace, build_site_trace, load_catalog, page_trace
from gantry.views import worksite as w
from helpers_config import copy_samples, matched_sites, sample_build
from page_safety import assert_page_safe
from sample_roles import READABLE
from test_trace_page import built, installation, render_traced, traced

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "fixtures" / "path_records" / "records.json"
WRITER = "python3 tools/update_path_records.py"

# --site render of alpha: unchecked foreign waits, a many-holder reason from an
# epic row's entry, a held-out cycle leaf, an unserved, a finished and a constraint row.
UNCHECKED_REQS = ("# R\n\n## Functional requirements\n\n- FR-1: Waited on.\n- FR-2: Held out.\n"
                  "- FR-3: Nobody serves it.\n- FR-4: Served by finished work.\n\n"
                  "## Constraints\n\n- CON-1: A constraint.\n")
UNCHECKED = hp.source(("# Alpha\n\n"
                       "- [ ] Epic {issue: Issue-10, depends_on: [beta:Issue-8]}\n"
                       "  - [ ] A {issue: Issue-1, est: 6h, satisfies: alpha:FR-1}\n"
                       "  - [ ] B {issue: Issue-2, est: 6h, satisfies: alpha:FR-1}\n"
                       "- [ ] C {issue: Issue-3, est: 6h, depends_on: [beta:Issue-9], satisfies: alpha:FR-1}\n"
                       "- [ ] One {issue: Issue-4, depends_on: [Issue-5], satisfies: alpha:FR-2}\n"
                       "- [ ] Two {issue: Issue-5, depends_on: [Issue-4]}\n"
                       "- [x] Done {issue: Issue-6, satisfies: alpha:FR-4}\n").encode(),
                      hp.node("Epic", hp.node("A", issue="Issue-1", est="6h", satisfies="alpha:FR-1"),
                              hp.node("B", issue="Issue-2", est="6h", satisfies="alpha:FR-1"),
                              issue="Issue-10", depends_on=["beta:Issue-8"]),
                      hp.node("C", issue="Issue-3", est="6h", depends_on=["beta:Issue-9"], satisfies="alpha:FR-1"),
                      hp.node("One", issue="Issue-4", depends_on=["Issue-5"], satisfies="alpha:FR-2"),
                      hp.node("Two", issue="Issue-5", depends_on=["Issue-4"]),
                      hp.node("Done", glyph="x", issue="Issue-6", satisfies="alpha:FR-4"),
                      start=3, report=((7, "dep_cycle", "dependency cycle: Issue-4 (line 7), Issue-5 (line 8)"),))

# Full build, every site read: checked waits (open, absent, unresolved), two
# leaves holding one open target (U1's merge case), other-site serving leaves,
# an installation-scoped unserved and finished row.
FULL_REQS = ("# R\n\n## Functional requirements\n\n- FR-1: Waited on.\n- FR-2: Nobody serves it.\n"
             "- FR-3: Served by finished work.\n")
FULL = {
    "alpha": hp.source(("# Alpha\n\n"
                        "- [ ] P {issue: Issue-1, est: 6h, depends_on: [beta:Issue-2, delta:Issue-1, beta:Issue-9], "
                        "satisfies: alpha:FR-1}\n"
                        "- [ ] Q {issue: Issue-3, est: 6h, depends_on: [beta:Issue-2], satisfies: alpha:FR-1}\n"
                        "- [x] Old {issue: Issue-5, satisfies: alpha:FR-3}\n").encode(),
                       hp.node("P", issue="Issue-1", est="6h",
                               depends_on=["beta:Issue-2", "delta:Issue-1", "beta:Issue-9"], satisfies="alpha:FR-1"),
                       hp.node("Q", issue="Issue-3", est="6h", depends_on=["beta:Issue-2"], satisfies="alpha:FR-1"),
                       hp.node("Old", glyph="x", issue="Issue-5", satisfies="alpha:FR-3"),
                       start=3),
    "beta": hp.source(("# Beta\n\n"
                       "- [ ] Open {issue: Issue-2, satisfies: alpha:FR-1}\n"
                       "- [x] Fin {issue: Issue-4, satisfies: alpha:FR-1}\n").encode(),
                      hp.node("Open", issue="Issue-2", satisfies="alpha:FR-1"),
                      hp.node("Fin", glyph="x", issue="Issue-4", satisfies="alpha:FR-1"),
                      start=3),
}

# Full build: a gating leaf waits on a local objective-only leaf (non-empty
# waits) and on an open objective-only beta leaf of the same row.
THRESHOLD_REQS = "# R\n\n## Functional requirements\n\n- FR-1: Split.\n"
THRESHOLD = {
    "alpha": hp.source(("# Alpha\n\n"
                        "- [ ] Gate {issue: Issue-1, est: 6h, depends_on: [Issue-2, beta:Issue-7], "
                        "satisfies: alpha:FR-1}\n"
                        "- [ ] Tail {issue: Issue-2, est: 6h, satisfies: alpha:FR-1, objective: alpha:FR-1}\n").encode(),
                       hp.node("Gate", issue="Issue-1", est="6h", depends_on=["Issue-2", "beta:Issue-7"],
                               satisfies="alpha:FR-1"),
                       hp.node("Tail", issue="Issue-2", est="6h", satisfies="alpha:FR-1", objective="alpha:FR-1"),
                       start=3),
    "beta": hp.source(b"# Beta\n\n- [ ] Far {issue: Issue-7, satisfies: alpha:FR-1, objective: alpha:FR-1}\n",
                      hp.node("Far", issue="Issue-7", satisfies="alpha:FR-1", objective="alpha:FR-1"), start=3),
}


def _record(data):
    """One page's embedded data as the golden records it."""
    trace = data.get("trace") or {"requirements": []}
    return {
        "rows": [[r["id"], list(r), r["path"], r["threshold_path"]] for r in trace["requirements"]],
        "leaf_foreign": [[leaf["key"], leaf["foreign"], [box[5] for box in leaf["fboxes"]]]
                         for leaf in data["leaves"]],
    }


def _read(page):
    return _record(assert_page_safe(page, []))


def capture(tmp_path) -> dict:
    """{case: record} over the sample installation and the three fixtures, read as a page reads it."""
    cases = {}
    full = sample_build(tmp_path / "sample-full")
    for site in sorted(READABLE):
        cases[f"sample-full/{site}"] = _read(full.pages[site])
    copy = copy_samples(tmp_path / "sample-site")
    for site in sorted(READABLE):
        cases[f"sample-site/{site}"] = _read(render_traced(copy / "gantry.sample.toml", site)[0])
    config_path = installation(tmp_path / "unchecked", {"alpha": UNCHECKED}, {"alpha": UNCHECKED_REQS})
    cases["fixture-unchecked"] = _read(render_traced(config_path, "alpha")[0])
    config_path = installation(tmp_path / "full", FULL, {"alpha": FULL_REQS})
    cases["fixture-full"] = _read(built(config_path).pages["alpha"])
    config_path = installation(tmp_path / "threshold", THRESHOLD, {"alpha": THRESHOLD_REQS})
    cases["fixture-threshold"] = _read(built(config_path).pages["alpha"])
    return cases


def golden() -> dict:
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def captured(tmp_path_factory):
    return capture(tmp_path_factory.mktemp("path_records"))


def _diff(got, want, cols, leaves=True):
    """Each case and row id where `got` differs from `want` in `cols` (indexes into a rows entry),
    and with `leaves` each case whose leaf foreign texts differ."""
    out = []
    for case in sorted(set(want) | set(got)):
        if case not in got or case not in want:
            out.append(f"{case}: {'missing' if case not in got else 'extra'}")
            continue
        g, e = got[case], want[case]
        if [r[0] for r in g["rows"]] != [r[0] for r in e["rows"]]:
            out.append(f"{case}: row ids differ")
            continue
        out += [f"{case} {gr[0]}" for gr, er in zip(g["rows"], e["rows"])
                if [gr[i] for i in cols] != [er[i] for i in cols]]
        if leaves and g["leaf_foreign"] != e["leaf_foreign"]:
            out.append(f"{case}: leaf foreign texts")
    return out


@pytest.mark.verifies("gantry:FR-25")
def test_path_records_unchanged(captured):
    found = _diff(captured, golden()["cases"], (1, 2, 3))
    assert not found, f"path records differ from the golden ({WRITER} rewrites it): " + "; ".join(found)


# --- the corpus floors: every limb the golden must reach ----------------------------------


def shape(template, **inner):
    """A full-match regex of a worksite constant: literal parts escaped, each {field} as .+ or `inner`'s."""
    parts = re.split(r"\{(\w+)\}", template)
    return "".join(inner.get(part, ".+") if i % 2 else re.escape(part) for i, part in enumerate(parts))


def _waits(text):
    """A reason line holding `text` (a regex) for one leaf or several."""
    return f"(?:{shape(w.FBOX_TIP, text=text)}|{shape(w.PATH_FOREIGN_MANY, text=text)})"


_CHECKED = {"open": shape(w.FOREIGN_OPEN), "absent": shape(w.FOREIGN_ABSENT),
            "unresolved": shape(w.FOREIGN_UNRESOLVED)}
_UNCHECKED = shape(w.FOREIGN) + re.escape(" " + w.NOT_CHECKED)
_ANY_WAIT = "(?:" + "|".join([_UNCHECKED, *_CHECKED.values()]) + ")"
LINE_KINDS = {
    "held": shape(w.PATH_HELD),
    "foreign_single": shape(w.FBOX_TIP, text=_ANY_WAIT),
    "foreign_many": shape(w.PATH_FOREIGN_MANY, text=_ANY_WAIT),
    "unchecked": _waits(_UNCHECKED),
    **{f"checked_{status}": _waits(text) for status, text in _CHECKED.items()},
    "other_site": shape(w.PATH_OTHER_SITE),
    "not_read": shape(w.PATH_NOT_READ),
}


def floors(cases) -> dict:
    """{limb: how many times the cases reach it}."""
    counts = dict.fromkeys(["path", "unserved", "finished", "constraint", *LINE_KINDS, "split_waits",
                            "installation_empty"], 0)
    for record in cases.values():
        for _, _, path, threshold in record["rows"]:
            counts[path["state"]] += 1
            for p in (path, threshold):
                if p is None:
                    continue
                for line in p["incomplete"]:
                    for kind, pattern in LINE_KINDS.items():
                        counts[kind] += re.fullmatch(pattern, line) is not None
            counts["split_waits"] += threshold is not None and bool(threshold["waits"])
            counts["installation_empty"] += path["lines"] in ([w.PATH_UNSERVED], [w.PATH_FINISHED])
    return counts


def test_path_corpus_floors():
    cases = golden()["cases"]
    assert len(cases) == 2 * len(READABLE) + 3
    counts = floors(cases)
    assert not [limb for limb, n in counts.items() if n < 1], counts


def test_foreign_groups_by_target():
    # U1: two leaves with their own entry naming one open target give one merged reason.
    (fr1,) = [r for r in golden()["cases"]["fixture-full"]["rows"] if r[0] == "alpha:FR-1"]
    lines = [line for line in fr1[2]["incomplete"] if "beta:Issue-2" in line]
    assert lines == [w.PATH_FOREIGN_MANY.format(
        keys="Issue-1, Issue-3", text=w.FOREIGN_OPEN.format(raw="beta:Issue-2", title="Open", site="beta"))]


# --- AC1: the paths do not come from the display rows ----------------------------------


def test_paths_ignore_display_rows(tmp_path, monkeypatch):
    import gantry.build

    real = gantry.build.page_trace

    def blanked(*args, **kw):
        page = real(*args, **kw)
        for r in page["requirements"]:
            for name in ("light", "held", "finished", "foreign", "objective_only", "objective_only_foreign"):
                r[name] = []
        return {**page, "foreign": [], "not_read": None}

    monkeypatch.setattr(gantry.build, "page_trace", blanked)
    found = _diff(capture(tmp_path), golden()["cases"], (2, 3), leaves=False)
    assert not found, "paths follow the display rows: " + "; ".join(found)


# --- foreign waits as values (#136) ----------------------------------------------------


def test_foreign_waits_site_build():
    # Unresolved (a --site build): the leaf's own entry, then its open ancestor row's.
    data = hp.site(hp.node("Epic", hp.node("Leaf", issue="Issue-1", depends_on=["beta:Issue-9"]),
                           issue="Issue-10", depends_on=["beta:Issue-8"]))
    (leaf,) = data.leaves
    row_at = {row.outline: row for row in data.rows}
    assert foreign_waits("alpha", leaf, row_at) == (ForeignWait("beta:Issue-9", False),
                                                     ForeignWait("beta:Issue-8", False))


def outcome(raw, status, source_key="Issue-1", source_line=3, **kw):
    target, _, issue = raw.partition(":")
    return ForeignOutcome(site="alpha", source_key=source_key, source_line=source_line, source_is_row=False,
                          raw=raw, target_site=target, target_issue=issue, status=status, **kw)


def test_foreign_waits_full_build():
    outs = (outcome("beta:Issue-2", "open", target_key="Issue-2", target_is_row=False, title="Open", href="b.html"),
            outcome("delta:Issue-1", "absent"),
            outcome("beta:Issue-9", "unresolved", reason="no Issue-9"))
    leaf = replace(hp.site(hp.node("T", issue="Issue-1")).leaves[0], foreign_targets=outs)
    assert foreign_waits("alpha", leaf, {}) == (ForeignWait("beta:Issue-2", True, "open", "beta", "Open", None),
                                               ForeignWait("delta:Issue-1", True, "absent", "delta", None, None),
                                               ForeignWait("beta:Issue-9", True, "unresolved", "beta", None,
                                                           "no Issue-9"))
    # U1: two leaves' entries naming one target are one wait, whatever their source.
    moved = replace(outs[0], source_key="Issue-3", source_line=9, source_is_row=True)
    assert wait_of(moved) == wait_of(outs[0])


def test_wait_text_words_as_before():
    assert w._wait_text(ForeignWait("beta:Issue-8", False)) == w.FOREIGN.format(raw="beta:Issue-8")
    assert w._wait_text(ForeignWait("beta:Issue-2", True, "open", "beta", "Open")) == w.FOREIGN_OPEN.format(
        raw="beta:Issue-2", title="Open", site="beta")
    assert w._wait_text(ForeignWait("delta:Issue-1", True, "absent", "delta")) == w.FOREIGN_ABSENT.format(
        raw="delta:Issue-1")
    assert w._wait_text(ForeignWait("beta:Issue-9", True, "unresolved", "beta", reason="gone")) == (
        w.FOREIGN_UNRESOLVED.format(raw="beta:Issue-9", reason="gone"))


# --- AC2: foreign reasons reach the view as values ---------------------------------------


def full_traces(config_path):
    """{site: page_trace} of a full build: foreign entries resolved and traces widened as build_all does."""
    config = load_config(config_path)
    roots = config_roots(config)
    entries, projects = matched_sites(config, roots)
    cat = load_catalog(roots, config, entries)
    raw, reasons = build.read_sites(config, entries, roots=roots, projects=projects, newer=frozenset())
    inputs, _ = resolve_foreign(entries, raw, reasons)
    traces = {name: build_site_trace(name, i.data.leaves, cat) for name, i in inputs.items()}
    wide = build_installation_trace(entries, inputs, traces, reasons, cat)
    return {name: page_trace(t, cat, inputs[name].data, default_unit_hours=config.default_unit_hours,
                             built=frozenset(inputs)) for name, t in wide.items()}


def _reasons(page):
    """Every reason of every row's path and threshold path."""
    out = []
    for r in page["requirements"]:
        rp = r["path"]
        for p in (rp.path, *([rp.split.threshold] if rp.split is not None else [])):
            out.extend(p.reasons)
    return out


def test_foreign_reasons_are_structured(tmp_path):
    full = full_traces(installation(tmp_path / "full", FULL, {"alpha": FULL_REQS}))["alpha"]
    unchecked, _ = traced(installation(tmp_path / "unchecked", {"alpha": UNCHECKED}, {"alpha": UNCHECKED_REQS}),
                          "alpha")
    waits = [b for page in (full, unchecked) for kind, _, b in _reasons(page) if kind == "foreign"]
    assert waits and all(isinstance(b, ForeignWait) for b in waits)
    assert {b.checked for b in waits} == {True, False}
