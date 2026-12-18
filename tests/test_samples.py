"""Line-pattern checks over gantry's fictional sample data (samples/).

Every check is a plain function that takes a root (or a path) and returns a
list of offenders, so the real-repo test and each planted temp-folder test
call the same predicate.
"""

import sys

if sys.version_info < (3, 11):
    raise RuntimeError("tests/test_samples.py needs Python 3.11+ (tomllib)")

import fnmatch
import functools
import json
import os
import re
import shutil
import subprocess
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import pytest

import sample_roles
# One form list for the samples check, the source scan and the commit check (#44).
from gantry.estimates_file import DATED_RE
from commit_check import ABSOLUTE_START_RE, PATH_FORMS, decode_bytes, walk_strings, path_form_hits
from helpers_parallel import walk_outside_out
from sample_roles import (
    BUSY,
    HOSTILE_SITE,
    HOSTILE_TITLE,
    NO_WBS,
    NOT_BUILT,
    OWN_UNIT,
    READABLE,
    SMALL,
    UNESTIMATED,
    UNREADABLE,
)

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
CONFIG = SAMPLES / "devagent" / "config.toml"

RESERVED_FOLDERS = {"devagent", "out", "history", "actuals", "forecast"}
PUBLIC_TOOLS = {"devagent", "gantry"}


# --- config and roles -------------------------------------------------------

# devagent's path fields (scripts/lib/config.sh:38-39), plus any key ending _dir.
PROJECT_PATH_KEYS = {"source_dir", "devdoc_dir", "worktree_root", "build_dir"}


def _is_path_key(dotted):
    parts = dotted.split(".")
    leaf = re.sub(r"\[\d+\]$", "", parts[-1])
    if leaf.endswith("_dir"):
        return True
    if len(parts) >= 3 and parts[0] == "project":
        if len(parts) == 3 and leaf in PROJECT_PATH_KEYS:
            return True
        if parts[2] == "paths" and len(parts) >= 4:
            return True
    return False


def load_config(path=CONFIG):
    return tomllib.loads(Path(path).read_text(encoding="utf-8"))


def config_violations(config_path, samples_root):
    cfg = load_config(config_path)
    base = Path(config_path).parent
    inside = Path(samples_root).resolve()
    offenders = []
    for dotted, value in walk_strings(cfg, ""):
        if ABSOLUTE_START_RE.match(value):
            offenders.append(f"{dotted}: absolute or ~ string")
        elif _is_path_key(dotted) and not (base / value).resolve().is_relative_to(inside):
            offenders.append(f"{dotted}: resolves outside the samples root")
    return offenders


def test_config_parses_and_lists_sites():
    cfg = load_config()
    assert set(cfg["project"]) == {BUSY, OWN_UNIT, UNESTIMATED, SMALL, NO_WBS, UNREADABLE}
    assert isinstance(cfg.get("defaults"), dict)
    assert any(
        isinstance(value, dict)
        for project in cfg["project"].values()
        for value in project.values()
    )


def test_config_paths_relative_and_inside():
    assert config_violations(CONFIG, SAMPLES) == []
    cfg = load_config()
    for name in sorted(cfg["project"]):
        devdoc = cfg["project"][name]["devdoc_dir"]
        assert isinstance(devdoc, str)
        assert not ABSOLUTE_START_RE.match(devdoc), name
        assert (CONFIG.parent / devdoc).resolve() == (SAMPLES / name).resolve()


def _temp_config(tmp_path):
    samples_root = tmp_path / "samples"
    copy = samples_root / "devagent" / "config.toml"
    copy.parent.mkdir(parents=True)
    shutil.copyfile(CONFIG, copy)
    return copy, samples_root


def test_config_copy_control_passes(tmp_path):
    copy, samples_root = _temp_config(tmp_path)
    assert config_violations(copy, samples_root) == []


def _insert_after(text, anchor, line):
    if anchor is None:
        return text + "\n" + line + "\n"
    return text.replace(anchor + "\n", anchor + "\n" + line + "\n", 1)


# Each plant: (anchor line or None to append, planted line, dotted key the
# offender must name). Absolute forms are built at run time so this source
# holds none.
PLANTS = {
    "worktree_root": ("[project.harbor]", 'worktree_root = "../../.."', "project.harbor.worktree_root"),
    "build_dir": ("[project.harbor]", 'build_dir = "../../.."', "project.harbor.build_dir"),
    "paths_entry": (
        None,
        '[project.harbor.paths]\nplanted = "../../outside.md"',
        "project.harbor.paths.planted",
    ),
    "scratch_dir": ("[defaults]", 'scratch_dir = "../.."', "defaults.scratch_dir"),
    "absolute_string": ("[defaults]", "note = '" + "C" + ":" + "/" + "x" + "'", "defaults.note"),
    "tilde_string": ("[defaults]", "note = '" + "~" + "/" + "x" + "'", "defaults.note"),
    "slash_string": ("[defaults]", "note = '" + "/" + "x" + "'", "defaults.note"),
    "backslash_string": ("[defaults]", "note = '" + "\\" + "x" + "'", "defaults.note"),
}


@pytest.mark.parametrize("plant", sorted(PLANTS))
def test_config_planted_value_fails(tmp_path, plant):
    anchor, line, key = PLANTS[plant]
    copy, samples_root = _temp_config(tmp_path)
    before = copy.read_text(encoding="utf-8")
    after = _insert_after(before, anchor, line)
    assert after != before, "the planted edit did not change the text"
    copy.write_bytes(after.encode("utf-8"))
    offenders = config_violations(copy, samples_root)
    assert any(o.startswith(key + ":") for o in offenders), offenders


def test_config_names_not_public_tools():
    cfg = load_config()
    for name in sorted(cfg["project"]):
        assert name not in PUBLIC_TOOLS
        repo = cfg["project"][name].get("issue_source", {}).get("repo", "")
        assert repo not in PUBLIC_TOOLS
        assert repo.split("/")[0] not in PUBLIC_TOOLS


def test_roles_name_config_projects():
    cfg = load_config()
    names = {
        attr: value
        for attr, value in vars(sample_roles).items()
        # HOSTILE_TITLE is a leaf title, and the *_REASON texts are not-built reasons (#12): not site names.
        if attr.isupper() and isinstance(value, str) and attr != "HOSTILE_TITLE" and not attr.endswith("_REASON")
    }
    assert len(names) == 15, sorted(names)
    for attr in sorted(names):
        assert names[attr] in cfg["project"], attr
    assert READABLE == {BUSY, OWN_UNIT, UNESTIMATED, SMALL}
    assert NOT_BUILT == {NO_WBS, UNREADABLE}
    assert len(READABLE) == 4
    assert READABLE.isdisjoint(NOT_BUILT)
    assert not set(cfg["project"]) & RESERVED_FOLDERS


# --- WBS sites ----------------------------------------------------------------

# The first two patterns copy devagent's _BULLET_RE and _META_BLOCK_RE
# (scripts/lib/wbs-parser.py); the rest is this check's own grammar.
NODE_RE = re.compile(r"^(?P<indent>\s*)- \[(?P<glyph>[ x\-!~?P])\]\s+(?P<rest>.+)$")
META_RE = re.compile(r"\s*\{(?P<body>[^{}]*)\}\s*$")
META_ITEM_RE = re.compile(r"(?P<key>[a-z_]+):\s*(?P<val>\[[^\]]*\]|[^,]*)")
ISSUE_ID_RE = re.compile(r"^Issue-[1-9][0-9]*$")
EST_SHAPES = {"Nd": r"^\d+d$", "Nw": r"^\d+w$", "?w": r"^\?w$", "Npt": r"^\d+pt$"}
OUTLINE_RE = re.compile(r"^\d+(\.\d+)+$")
FINISHED, SKIPPED = "x", "-"   # open = glyph not in {"x", "-"}
FENCE_RE = re.compile(r"^\s*(?:```|~~~)")
MARSH_BAD_OFFSET = 88


@dataclass
class Node:
    line: int
    glyph: str
    depth: int
    title: str
    meta: dict = field(default_factory=dict)
    is_leaf: bool = False
    is_epic: bool = False
    epic: "Node | None" = None

    @property
    def is_open(self):
        return self.glyph not in (FINISHED, SKIPPED)

    def deps(self):
        value = self.meta.get("depends_on", [])
        return value if isinstance(value, list) else [value]


def _parse_meta(body):
    meta = {}
    for m in META_ITEM_RE.finditer(body):
        val = m.group("val").strip()
        if val.startswith("["):
            meta[m.group("key")] = [v.strip() for v in val[1:-1].split(",") if v.strip()]
        else:
            meta[m.group("key")] = val
    return meta


def parse_nodes(text):
    nodes = []
    for number, line in enumerate(text.splitlines(), 1):
        m = NODE_RE.match(line)
        if not m:
            continue
        rest = m.group("rest")
        meta_m = META_RE.search(rest)
        meta = _parse_meta(meta_m.group("body")) if meta_m else {}
        title = (rest[: meta_m.start()] if meta_m else rest).strip()
        depth = len(m.group("indent").expandtabs(2)) // 2
        nodes.append(Node(number, m.group("glyph"), depth, title, meta))
    epic = None
    for i, node in enumerate(nodes):
        deeper_next = i + 1 < len(nodes) and nodes[i + 1].depth > node.depth
        node.is_leaf = not deeper_next
        node.is_epic = node.depth == 0 and deeper_next
        if node.depth == 0:
            epic = node
        node.epic = epic
    return nodes


def wbs_text(site):
    return (SAMPLES / site / "WBS.md").read_bytes().decode("utf-8")


def wbs(site):
    return parse_nodes(wbs_text(site))


def issue_leaves(nodes):
    return [n for n in nodes if n.is_leaf and "issue" in n.meta]


def has_cross_epic_dep(nodes):
    epic_of = {n.meta["issue"]: n.epic for n in issue_leaves(nodes)}
    return any(
        dep in epic_of and epic_of[dep] is not n.epic
        for n in nodes if n.is_leaf for dep in n.deps()
    )


def test_site_dirs_and_wbs_presence():
    for name in sorted(load_config()["project"]):
        folder = SAMPLES / name
        assert folder.is_dir(), name
        if name == NO_WBS:
            assert (folder / "README.md").is_file()
            assert not (folder / "WBS.md").exists()
        else:
            assert (folder / "WBS.md").is_file(), name


@pytest.mark.parametrize("site", sorted(READABLE))
def test_readable_wbs_decode_utf8(site):
    wbs_text(site)


def test_marsh_decode_error_at_offset():
    data = (SAMPLES / UNREADABLE / "WBS.md").read_bytes()
    with pytest.raises(UnicodeDecodeError) as err:
        data.decode("utf-8")
    assert err.value.start == MARSH_BAD_OFFSET
    assert data[MARSH_BAD_OFFSET] == 0xE9
    text = data.decode("latin-1")
    assert len(parse_nodes(text)) >= 3


@pytest.mark.parametrize("site", sorted(READABLE))
def test_wbs_line_patterns_apply(site):
    lines = wbs_text(site).splitlines()
    assert not [line for line in lines if FENCE_RE.match(line)]
    node_lines = [m for line in lines if (m := NODE_RE.match(line))]
    for m in node_lines:
        indent = m.group("indent")
        assert set(indent) <= {" "} and len(indent) % 2 == 0, m.group(0)
    assert len(node_lines) >= 5


def test_harbor_shapes():
    nodes = wbs(BUSY)
    epics = [n for n in nodes if n.is_epic]
    assert len(epics) >= 2
    assert all("issue" in e.meta for e in epics)
    priorities = {n.meta.get("priority") for n in nodes}
    assert {"P1", "P2", "P3", "P4"} <= priorities
    assert any(n.is_leaf and "priority" not in n.meta for n in nodes)
    leaves = issue_leaves(nodes)
    assert sum(n.is_open for n in leaves) >= 8
    assert sum(n.glyph == FINISHED for n in leaves) >= 5
    assert any(n.glyph == "~" for n in leaves)
    assert any(n.is_leaf and n.glyph == SKIPPED for n in nodes)
    assert has_cross_epic_dep(nodes)


def test_orchard_shapes():
    nodes = wbs(OWN_UNIT)
    ests = [n.meta["est"] for n in nodes if "est" in n.meta]
    for shape, pattern in EST_SHAPES.items():
        assert any(re.match(pattern, e) for e in ests), shape
    assert "priority:" not in wbs_text(OWN_UNIT)
    assert sum(1 for n in nodes if n.is_leaf and "issue" not in n.meta) >= 3
    assert any(
        OUTLINE_RE.match(dep) and not ISSUE_ID_RE.match(dep)
        for n in nodes for dep in n.deps()
    )
    leaves = issue_leaves(nodes)
    assert any(n.is_open for n in leaves)
    assert sum(n.glyph == FINISHED for n in leaves) >= 3


def test_quarry_shapes():
    nodes = wbs(UNESTIMATED)
    assert not any("est" in n.meta for n in nodes)
    assert not list((SAMPLES / UNESTIMATED).glob("estimates-*.md"))
    leaves = [n for n in nodes if n.is_leaf]
    assert any("priority" in n.meta for n in leaves)
    assert any("priority" not in n.meta for n in leaves)
    assert has_cross_epic_dep(nodes)
    ids = {n.meta["issue"] for n in nodes if "issue" in n.meta}
    assert any(
        ISSUE_ID_RE.match(dep) and dep not in ids
        for n in nodes for dep in n.deps()
    )
    # An open P0 leaf and the open leaf it depends on (#10, decision D7).
    p0 = [n for n in leaves if n.is_open and n.meta.get("priority") == "P0"]
    assert len(p0) == 1
    open_ids = {n.meta.get("issue") for n in leaves if n.is_open}
    assert [dep for dep in p0[0].deps() if dep in open_ids]


def test_quarry_h_values():
    # Attention need (#36): h: 0, h: 4, a quoted h: "2" and a bad h: high, each
    # on its own open leaf, and no h: anywhere else.
    nodes = wbs(UNESTIMATED)
    held = [n for n in nodes if "h" in n.meta]
    assert all(n.is_leaf and n.is_open for n in held)
    assert sorted(n.meta["h"] for n in held) == sorted(["0", "4", '"2"', "high"])


def _satisfies(node):
    value = node.meta.get("satisfies", [])
    return value if isinstance(value, list) else [value]


def test_quarry_holds_the_foreign_leaf():
    # The sample foreign leaf (#21): one open quarry leaf names lighthouse's FR-2,
    # which no lighthouse leaf serves, so FR-2 is served only from another site.
    held = [n for n in wbs(UNESTIMATED) if "satisfies" in n.meta]
    assert len(held) == 1
    assert held[0].is_leaf and held[0].is_open
    assert held[0].meta["satisfies"] == f"{SMALL}:FR-2"
    named = {rid for n in wbs(SMALL) for rid in _satisfies(n)}
    assert not named & {"FR-2", f"{SMALL}:FR-2"}


def test_quarry_has_no_history_key():
    # The foreign leaf is an edit to quarry's WBS.md, which needs no history file
    # only while quarry has no history key (samples/README.md's history rule).
    cfg = tomllib.loads(GANTRY_SAMPLE.read_text(encoding="utf-8"))
    assert "history" not in cfg.get("site", {}).get(UNESTIMATED, {})


def test_lighthouse_shapes():
    assert HOSTILE_SITE == SMALL
    nodes = wbs(HOSTILE_SITE)
    assert any(n.is_epic for n in nodes)
    assert any(n.depth == 0 and n.is_leaf for n in nodes)
    assert any(n.is_leaf and n.is_open and n.title == HOSTILE_TITLE for n in nodes)
    # #79: one open leaf serves a requirement at objective only, naming only IDs of its satisfies:.
    from gantry.requirements import PROJECT_LAYERS, read_requirements
    from helpers_config import roots_around

    def ids(value):  # this module's parser keeps a list as a list
        return set(value if isinstance(value, list) else [value])

    (tail,) = [n for n in nodes if n.is_leaf and n.is_open and "objective" in n.meta]
    assert ids(tail.meta["objective"]) and ids(tail.meta["objective"]) <= ids(tail.meta["satisfies"])
    path = SAMPLES / HOSTILE_SITE / "requirements.md"
    fr3 = read_requirements(roots_around(path), path, HOSTILE_SITE, layers=PROJECT_LAYERS,
                            br_namespace="life").requirements[f"{HOSTILE_SITE}:FR-3"]
    assert fr3.threshold and fr3.objective


@pytest.mark.parametrize("site", sorted(READABLE))
def test_every_readable_site_has_open_and_finished_issue_leaves(site):
    leaves = issue_leaves(wbs(site))
    assert any(n.is_open for n in leaves)
    assert sum(n.glyph == FINISHED for n in leaves) >= 3


@pytest.mark.parametrize("site", sorted(READABLE))
def test_ids_well_formed_and_unique_per_site(site):
    ids = [n.meta["issue"] for n in wbs(site) if "issue" in n.meta]
    assert ids
    assert all(ISSUE_ID_RE.match(i) for i in ids), ids
    assert len(ids) == len(set(ids)), ids


def test_shared_open_id_across_sites():
    open_ids = {
        site: {n.meta["issue"] for n in issue_leaves(wbs(site)) if n.is_open}
        for site in sorted(READABLE)
    }
    sites = sorted(open_ids)
    assert any(
        open_ids[a] & open_ids[b]
        for i, a in enumerate(sites) for b in sites[i + 1:]
    )


@pytest.mark.parametrize("site", sorted(READABLE))
def test_no_stuck_blocked_parked_glyphs(site):
    assert not [n.title for n in wbs(site) if n.glyph in "!?P"]


def test_depends_on_prefixes_not_public_tools():
    for site in sorted(READABLE):
        for n in wbs(site):
            for dep in n.deps():
                assert not dep.startswith(tuple(f"{t}:" for t in PUBLIC_TOOLS)), (site, dep)


# --- harbor's estimates -------------------------------------------------------

# The reader's own pattern (#10): one home for the file-name rule.
ESTIMATES_RE = DATED_RE
ORDER_EPIC = ["#", "P", "title", "effort", "hours", "LOC", "thinking", "checking", "tier", "flags", "note"]
ORDER_ADDENDUM = ["#", "title", "type", "effort", "hours", "LOC", "thinking", "checking", "tier", "flags", "note"]
TIERS = {"sonnet", "opus", "fable"}
BUCKETS = {"XS", "S", "M", "L", "XL"}
HOURS_RE = re.compile(r"^(\d+)-(\d+)$")
ROW_ID_RE = re.compile(r"^#(\d+)$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
SEPARATOR_CELL_RE = re.compile(r"^:?-+:?$")
GANTRY_SAMPLE = SAMPLES / "gantry.sample.toml"


@dataclass
class Table:
    heading: str
    level: int
    header: list
    rows: list
    start_line: int


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def md_tables(text):
    tables, heading, level, run = [], "", 0, []

    def close():
        if run:
            rows = [_cells(line) for _, line in run]
            body = [r for r in rows[1:] if not all(SEPARATOR_CELL_RE.match(c) for c in r)]
            tables.append(Table(heading, level, rows[0], body, run[0][0]))
            run.clear()

    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("|"):
            run.append((number, line))
            continue
        close()
        m = HEADING_RE.match(line)
        if m:
            heading, level = m.group(2), len(m.group(1))
    close()
    return tables


def estimates_files(site_dir):
    found = [p for p in Path(site_dir).iterdir() if p.is_file() and ESTIMATES_RE.fullmatch(p.name)]
    return sorted(found, key=lambda p: ESTIMATES_RE.fullmatch(p.name).group("date"))


def estimates_file(site_dir):
    found = estimates_files(site_dir)
    assert len(found) >= 1, f"no estimates-YYYY-MM-DD*.md in {Path(site_dir).name}"
    return found[-1]


def estimates_date(path):
    return date.fromisoformat(ESTIMATES_RE.fullmatch(Path(path).name).group("date"))


def id_tables():
    text = estimates_file(SAMPLES / BUSY).read_text(encoding="utf-8")
    return [t for t in md_tables(text) if t.header and t.header[0] == "#"]


def est_rows():
    rows = {}
    for table in id_tables():
        for row in table.rows:
            m = ROW_ID_RE.match(row[0])
            assert m, row
            key = f"Issue-{m.group(1)}"
            assert key not in rows, f"duplicate estimates row {key}"
            rows[key] = dict(zip(table.header, row))
    return rows


def _find_key(node, key):
    if isinstance(node, dict):
        if key in node:
            return node[key]
        for value in node.values():
            found = _find_key(value, key)
            if found is not None:
                return found
    return None


def as_of_violation(sample_toml, est_date):
    cfg = load_config(sample_toml)
    as_of = _find_key(cfg, "as_of")
    if as_of is None:
        return f"{Path(sample_toml).name}: no as_of key"
    if isinstance(as_of, datetime):
        as_of = as_of.date()
    elif isinstance(as_of, str):
        try:
            as_of = date.fromisoformat(as_of)
        except ValueError:
            return f"{Path(sample_toml).name}: as_of {as_of!r} is not an ISO date"
    if not isinstance(as_of, date):
        return f"{Path(sample_toml).name}: as_of {as_of!r} is not a date"
    if as_of < est_date:
        return f"{Path(sample_toml).name}: as_of {as_of} is before the estimates date {est_date}"
    return None


def harbor_issue_nodes():
    return {n.meta["issue"]: n for n in wbs(BUSY) if "issue" in n.meta}


def test_estimates_file_name_and_date():
    found = estimates_files(SAMPLES / BUSY)
    assert found
    for path in found:
        estimates_date(path)


def test_estimates_table_structure():
    tables = md_tables(estimates_file(SAMPLES / BUSY).read_text(encoding="utf-8"))
    headed = [t for t in tables if t.header[0] == "#"]
    assert len(headed) >= 2
    other = [t for t in tables if t.header[0] != "#"]
    assert other and other[0].start_line < headed[0].start_line
    assert all(t.header in (ORDER_EPIC, ORDER_ADDENDUM) for t in headed)
    assert any(t.header == ORDER_EPIC for t in headed)
    assert any(t.header == ORDER_ADDENDUM for t in headed)
    for t in headed:
        assert t.level == 3, t.heading
        if t.header == ORDER_ADDENDUM:
            assert "addendum" in t.heading.lower(), t.heading
        for row in t.rows:
            assert len(row) == len(t.header), row
            assert ROW_ID_RE.match(row[0]), row


def test_estimates_rows_name_harbor_nodes():
    nodes = harbor_issue_nodes()
    assert set(est_rows()) <= set(nodes)


def test_every_open_harbor_issue_leaf_has_row():
    open_leaves = {n.meta["issue"] for n in issue_leaves(wbs(BUSY)) if n.is_open}
    assert open_leaves
    assert open_leaves <= set(est_rows())


def test_estimates_epic_and_finished_rows():
    nodes = harbor_issue_nodes()
    rows = est_rows()
    assert any(nodes[i].is_epic for i in rows)
    assert any(nodes[i].is_leaf and nodes[i].glyph == FINISHED for i in rows)


def test_estimates_cells():
    rows = est_rows()
    used = set()
    for issue, row in sorted(rows.items()):
        assert row["effort"] in BUCKETS, issue
        m = HOURS_RE.match(row["hours"])
        assert m and int(m.group(1)) <= int(m.group(2)), issue
        assert row["thinking"] in TIERS and row["checking"] in TIERS, issue
        used |= {row["thinking"], row["checking"]}
    assert {"sonnet", "fable"} <= used


def test_estimates_flag_rows():
    nodes = harbor_issue_nodes()
    rows = est_rows()
    flags = {issue: set(row["flags"].split()) for issue, row in rows.items()}
    for wanted in ({"research"}, {"spike"}):
        matches = [i for i, f in flags.items() if f == wanted]
        assert matches, wanted
        for issue in matches:
            assert rows[issue]["checking"] == "fable", issue
            node = nodes[issue]
            assert node.is_leaf and not node.is_epic and node.is_open, issue
    assert any(f == {"research", "spike"} for f in flags.values())


def test_harbor_qw_leaves_have_rows():
    rows = est_rows()
    qw = [n for n in wbs(BUSY) if n.is_leaf and n.is_open and n.meta.get("est") == "?w"]
    assert sum(n.meta.get("issue") in rows for n in qw) >= 1  # Issue-7: the sample ?w with a row (#13)


# harbor's open issue leaves' hours (#13): each range equals its former estimates-file row; Issue-7 keeps ?w.
HARBOR_HOURS = {"Issue-6": (24, 40, "confirmed estimate"), "Issue-8": (8, 16, "set by the operator"),
                "Issue-12": (24, 40, "derived from history"), "Issue-13": (10, 20, "derived from history"),
                "Issue-14": (1, 3, "confirmed estimate"), "Issue-15": (8, 16, "set by the operator"),
                "Issue-16": (4, 8, "set by the operator")}


def test_busy_site_hours_from_leaves(tmp_path):
    # Through the committed samples.json (hp.sample_site), never a file under samples/*/out.
    from types import SimpleNamespace

    import helpers_portfolio as hp
    from gantry.inputs import apply_inputs
    from gantry.roots import directory_roots
    from gantry.sites import SiteEntry

    folder = tmp_path / BUSY
    shutil.copytree(SAMPLES / BUSY, folder)
    config = SimpleNamespace(sites={}, default_unit_hours=6)
    got = apply_inputs(directory_roots([folder]), SiteEntry(BUSY, folder, None), hp.sample_site(BUSY), config)
    issue_leaves = {x.key: x.estimate for x in got.data.leaves if x.open and x.issue is not None}
    assert set(issue_leaves) == set(HARBOR_HOURS) | {"Issue-7"}
    for key, (lo, hi, label) in HARBOR_HOURS.items():
        e = issue_leaves[key]
        assert (e.source, e.lo_h, e.hi_h, e.provenance) == ("est", lo, hi, label), key
    assert (issue_leaves["Issue-7"].source, issue_leaves["Issue-7"].provenance) == ("default", None)
    assert {label for _, _, label in HARBOR_HOURS.values()} == {"confirmed estimate", "derived from history",
                                                                "set by the operator"}


def test_as_of_not_before_estimates():
    if not GANTRY_SAMPLE.exists():
        pytest.skip("samples/gantry.sample.toml is #7's; absent")
    est_date = estimates_date(estimates_file(SAMPLES / BUSY))
    assert as_of_violation(GANTRY_SAMPLE, est_date) is None


AS_OF_PLANTS = {
    "before": ("as_of = 2026-01-14\n", True),
    "same": ("as_of = 2026-01-15\n", False),
    "after": ("as_of = 2026-02-01\n", False),
    "missing": ('name = "sample"\n', True),
    "not_iso": ('as_of = "15/01/2026"\n', True),
    "not_date": ("as_of = 20260115\n", True),
}


@pytest.mark.parametrize("case", sorted(AS_OF_PLANTS))
def test_as_of_check_planted(tmp_path, case):
    text, violates = AS_OF_PLANTS[case]
    sample = tmp_path / "gantry.sample.toml"
    sample.write_bytes(text.encode("ascii"))
    result = as_of_violation(sample, date(2026, 1, 15))
    assert (result is not None) == violates, result


# --- sample file list, bytes, attributes and path forms -----------------------

GITATTRIBUTES = ROOT / ".gitattributes"
GITIGNORE = ROOT / ".gitignore"
MARSH_PATH = "samples/marsh/WBS.md"
MARSH_OVERRIDE = MARSH_PATH + " -text"
STUCK_LINE = "samples/**/STUCK text eol=lf"
DOCS_LINE = "docs/** text eol=lf"
LF_LINES = [
    "samples/**/*.md text eol=lf",
    "samples/**/*.toml text eol=lf",
    "samples/**/*.json text eol=lf",
    "samples/**/*.xml text eol=lf",
    STUCK_LINE,
    DOCS_LINE,
]
ISSUE_FILES = [
    "samples/README.md",
    "samples/devagent/config.toml",
    "samples/harbor/WBS.md",
    "samples/orchard/WBS.md",
    "samples/quarry/WBS.md",
    "samples/lighthouse/WBS.md",
    "samples/marsh/WBS.md",
    "samples/bakery/README.md",
    "samples/harbor/estimates-2026-01-15-effort-and-model-tiers.md",
    "samples/portfolio.md",
    "samples/fires.md",
    "samples/harbor/Issue-6/checklist.md",
    "samples/harbor/Issue-6/imPlan.md",
    "samples/harbor/Issue-7/checklist.md",
    "samples/harbor/Issue-7/imPlan.md",
    "samples/harbor/Issue-8/checklist.md",
    "samples/harbor/Issue-8/imPlan.md",
    "samples/harbor/Issue-12/checklist.md",
    "samples/harbor/Issue-13/checklist.md",
    "samples/harbor/Issue-13/STUCK",
    "samples/harbor/Issue-14/checklist.md",
    "samples/harbor/Issue-14/STUCK",
    "samples/harbor/Issue-15/checklist.md",
    "samples/quarry/Issue-20/STUCK",
    "samples/quarry/Issue-20/checklist.md",
    "samples/quarry/Issue-9/STUCK",
    "samples/quarry/Issue-9/checklist.md",
    # The phase row samples (#173).
    "samples/quarry/Issue-3/checklist.md",
    "samples/quarry/Issue-5/checklist.md",
    "samples/lighthouse/Issue-9/checklist.md",
    "samples/lighthouse/Issue-12/checklist.md",
    "samples/harbor/Issue-16/checklist.md",
    "samples/harbor/Issue-16/STUCK",
]

HAVE_GIT = shutil.which("git") is not None
needs_git = pytest.mark.skipif(not HAVE_GIT, reason="git not on PATH")


def git_env(hermetic=False):
    """The environment without GIT_*; hermetic also drops global and system config."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if hermetic:
        env["GIT_CONFIG_GLOBAL"] = os.devnull
        env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


def git(root, *args, input=None, hermetic=False):
    return subprocess.run(
        ["git", *args], cwd=root, input=input, capture_output=True, env=git_env(hermetic)
    )


# Cached: a root's git-ness does not change once probed, and each probe spawns git.
@functools.cache
def git_work_tree(root):
    if not HAVE_GIT:
        return False
    result = git(root, "rev-parse", "--show-toplevel")
    if result.returncode != 0:
        return False
    return os.path.samefile(decode_bytes(result.stdout).strip(), root)


NOT_WORK_TREE = "the gantry root is not a git work tree"
WORK_TREE_CI_SUFFIX = " (CI is set, so an attribute test fails instead of skipping)"


def require_work_tree(root, env=None, probe=None):
    """Return when root is a git work tree; else skip, or fail under a non-empty CI."""
    env = os.environ if env is None else env
    probe = git_work_tree if probe is None else probe
    if probe(root):
        return
    if not env.get("CI"):
        pytest.skip(NOT_WORK_TREE)
    detail = ""
    if HAVE_GIT:
        # Uncached: git_work_tree keeps only the verdict, not git's reason.
        result = git(root, "rev-parse", "--show-toplevel")
        if result.returncode != 0:
            lines = decode_bytes(result.stderr).strip().splitlines()
            detail = ": git says: " + (lines[0] if lines else "exit %d" % result.returncode)
        else:
            detail = ": the toplevel is " + decode_bytes(result.stdout).strip()
    pytest.fail(NOT_WORK_TREE + WORK_TREE_CI_SUFFIX + detail, pytrace=False)


def sample_files(root, hermetic=False):
    root = Path(root)
    if git_work_tree(root):
        result = git(
            root, "ls-files", "-z", "--cached", "--others", "--exclude-standard",
            "--", "samples/", hermetic=hermetic,
        )
        assert result.returncode == 0, decode_bytes(result.stderr)
        return sorted(p for p in decode_bytes(result.stdout).split("\0") if p)
    # No folder named out is entered: in the real tree another worker may be building one (#240).
    return sorted(p.relative_to(root).as_posix() for p in walk_outside_out(root / "samples") if p.is_file())


def tracked_docs(root, hermetic=False):
    """Every tracked path under docs/: the pin check's universe. Unlike
    helpers_docs.doc_files, an untracked doc is not counted, since git
    gives a file its eol only once it is checked out."""
    result = git(root, "ls-files", "-z", "--", "docs/", hermetic=hermetic)
    assert result.returncode == 0, decode_bytes(result.stderr)
    return sorted(p for p in decode_bytes(result.stdout).split("\0") if p)


def cr_offenders(root, files):
    return [f for f in files if b"\r" in (Path(root) / f).read_bytes()]


def bom_offenders(root, files):
    return [f for f in files if (Path(root) / f).read_bytes().startswith(b"\xef\xbb\xbf")]


def path_form_offenders(root, files):
    return [
        f for f in files
        if path_form_hits((Path(root) / f).read_bytes().decode("latin-1"))
    ]


def unpinned(root, files, hermetic=False):
    stdin = "".join(f + "\0" for f in files).encode("utf-8", "surrogateescape")
    result = git(root, "check-attr", "-z", "--stdin", "eol", "text", input=stdin, hermetic=hermetic)
    assert result.returncode == 0, decode_bytes(result.stderr)
    fields = decode_bytes(result.stdout).split("\0")
    if fields and fields[-1] == "":
        fields.pop()
    triples = [fields[i:i + 3] for i in range(0, len(fields), 3)]
    assert len(triples) == 2 * len(files), "check-attr did not report both attributes per file"
    attrs = {}
    for path, attr, value in triples:
        attrs.setdefault(path, {})[attr] = value
    return [
        f for f in files
        if attrs[f].get("eol") != "lf" and attrs[f].get("text") != "unset"
    ]


def _gitglob_re(pattern):
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    prefix = "" if "/" in pattern.rstrip("/") else "(?:.*/)?"
    return re.compile(prefix + out + "$")


def test_gitattributes_lines():
    lines = GITATTRIBUTES.read_text(encoding="utf-8").splitlines()
    for line in LF_LINES:
        assert line in lines, line
    assert MARSH_OVERRIDE in lines
    assert lines.index(DOCS_LINE) < lines.index(MARSH_OVERRIDE)
    after = lines[lines.index(MARSH_OVERRIDE) + 1:]
    patterns = [l.split()[0] for l in after if l.strip() and not l.lstrip().startswith("#")]
    assert not [p for p in patterns if _gitglob_re(p).match(MARSH_PATH)], patterns


def test_sample_file_list_floor():
    files = sample_files(ROOT)
    assert set(ISSUE_FILES) <= set(files), sorted(set(ISSUE_FILES) - set(files))
    assert not [f for f in files if "out" in f.split("/")[:-1]]


def test_no_carriage_returns():
    assert cr_offenders(ROOT, sample_files(ROOT)) == []


def test_no_bom():
    assert bom_offenders(ROOT, sample_files(ROOT)) == []


@pytest.mark.verifies("gantry:CON-3")
def test_no_path_forms_in_samples():
    assert path_form_offenders(ROOT, sample_files(ROOT)) == []


# One positive control per form, built so this source holds none of them;
# tests/test_source_scan.py and tests/test_commit_check.py reuse the list.
PATH_FORM_CONTROLS = [
    ("drive_backslash", "D" + ":" + "\\" + "work"),
    ("drive_slash", "D" + ":" + "/" + "work"),
    ("unc", "\\" * 2 + "server" + "\\" + "share"),
    ("unc", "/" * 2 + "server" + "/" + "share"),
    ("posix_home", "/" + "home" + "/x"),
    ("posix_home", "/" + "Users" + "/x"),
    ("posix_home", "/" + "root" + "/x"),
    ("posix_home", "/" + "mnt" + "/x"),
    ("msys_drive", "/" + "c" + "/x"),
    ("tilde", "~" + "/x"),
    ("tilde", "~" + "someone" + "/x"),
    ("file_url", "file:" + "/" * 3 + "srv" + "/x"),
    ("file_url", "file:" + "/" * 2 + "srv" + "/share" + "/x"),
]


def test_path_form_controls_cover_every_form():
    assert {form for form, _ in PATH_FORM_CONTROLS} == set(PATH_FORMS)
    assert len(PATH_FORMS) == 7


@pytest.mark.parametrize("shape", ["alone", "quoted"])
@pytest.mark.parametrize("form,sample", PATH_FORM_CONTROLS)
def test_path_form_positive_controls(form, sample, shape):
    text = sample if shape == "alone" else 'path = "' + sample + '"'
    assert form in {f for f, _ in path_form_hits(text)}, (text, path_form_hits(text))


# tests/test_commit_check.py reuses the list.
PATH_FORM_NEGATIVES = [
    "https://github.com/sample_owner/harbor",
    "../harbor",
    "samples/devagent/out/",
    "samples/c/x",
    "origin/main",
    "and/or",
    "- [~] Erect crane one {issue: Issue-6}",
    "est: ?w",
    "6-12",
    "2026-01-15",
    "P1:",
]


@pytest.mark.parametrize("text", PATH_FORM_NEGATIVES)
def test_path_form_negative_controls(text):
    assert path_form_hits(text) == []


def test_test_sources_hold_no_path_form():
    for name in ("test_samples.py", "sample_roles.py"):
        text = (ROOT / "tests" / name).read_bytes().decode("utf-8")
        assert path_form_hits(text) == [], name


@needs_git
def test_attrs_pin_every_sample_file():
    require_work_tree(ROOT)
    assert unpinned(ROOT, sample_files(ROOT)) == []


@needs_git
def test_attrs_pin_every_docs_file():
    require_work_tree(ROOT)
    files = tracked_docs(ROOT)
    assert {"docs/README.md", "docs/week-plan.md"} <= set(files), files
    assert unpinned(ROOT, files) == []


def not_a_tree(root):
    return False


@pytest.mark.parametrize("env", [{}, {"CI": ""}], ids=["unset", "empty"])
def test_work_tree_gate_skips_without_ci(tmp_path, env):
    with pytest.raises(pytest.skip.Exception) as excinfo:
        require_work_tree(tmp_path, env=env, probe=not_a_tree)
    assert excinfo.value.msg == NOT_WORK_TREE


@pytest.mark.parametrize("ci", ["true", "1"])
def test_work_tree_gate_fails_in_ci(tmp_path, ci):
    with pytest.raises(pytest.fail.Exception) as excinfo:
        require_work_tree(tmp_path, env={"CI": ci}, probe=not_a_tree)
    assert excinfo.value.msg.startswith(NOT_WORK_TREE + WORK_TREE_CI_SUFFIX)


@pytest.mark.parametrize("env", [{}, {"CI": "true"}], ids=["unset", "ci"])
def test_work_tree_gate_passes_on_work_tree(tmp_path, env):
    assert require_work_tree(tmp_path, env=env, probe=lambda root: True) is None


@needs_git
def test_work_tree_gate_names_gits_reason(tmp_path):
    """On the CI fail path the gate appends what git said about the root."""
    result = git(tmp_path, "init", "-q", hermetic=True)
    assert result.returncode == 0, decode_bytes(result.stderr)
    with pytest.raises(pytest.fail.Exception) as excinfo:
        require_work_tree(tmp_path, env={"CI": "true"}, probe=not_a_tree)
    prefix = NOT_WORK_TREE + WORK_TREE_CI_SUFFIX + ": the toplevel is "
    msg = excinfo.value.msg
    assert msg.startswith(prefix), msg
    # git prints the resolved toplevel, in its own path form.
    assert os.path.samefile(msg[len(prefix):], tmp_path), msg


@needs_git
def test_work_tree_gate_real_non_tree(tmp_path):
    """The default probe is git_work_tree: a plain folder fails under CI."""
    assert not git_work_tree(tmp_path)
    with pytest.raises(pytest.fail.Exception) as excinfo:
        require_work_tree(tmp_path, env={"CI": "true"})
    assert excinfo.value.msg.startswith(NOT_WORK_TREE + WORK_TREE_CI_SUFFIX)


def _temp_tree(tmp_path, with_git):
    tree = tmp_path / "tree"
    shutil.copytree(SAMPLES, tree / "samples", ignore=shutil.ignore_patterns("out"))
    shutil.copyfile(GITIGNORE, tree / ".gitignore")
    shutil.copyfile(GITATTRIBUTES, tree / ".gitattributes")
    if with_git:
        result = git(tree, "init", "-q", hermetic=True)
        assert result.returncode == 0, decode_bytes(result.stderr)
    return tree


PLANTED_BYTES = b"\xef\xbb\xbfx\r\n" + ("D" + ":" + "\\" + "work").encode("ascii") + b"\n"


@pytest.mark.parametrize("mode", [pytest.param("git", marks=needs_git), "nogit"])
def test_out_folder_excluded(tmp_path, mode):
    with_git = mode == "git"
    tree = _temp_tree(tmp_path, with_git)
    assert git_work_tree(tree) == with_git
    (tree / "samples/harbor/out").mkdir()
    (tree / "samples/harbor/out/planted.txt").write_bytes(PLANTED_BYTES)
    (tree / "samples/harbor/out.md").write_bytes(b"# Clean\n")
    files = sample_files(tree, hermetic=True)
    assert "samples/harbor/out/planted.txt" not in files
    assert "samples/harbor/out.md" in files
    assert cr_offenders(tree, files) == []
    assert bom_offenders(tree, files) == []
    assert path_form_offenders(tree, files) == []
    if with_git:
        assert unpinned(tree, files, hermetic=True) == []

    planted = "samples/harbor/planted.txt"
    (tree / planted).write_bytes(PLANTED_BYTES)
    files = sample_files(tree, hermetic=True)
    assert planted in files
    assert planted in cr_offenders(tree, files)
    assert planted in bom_offenders(tree, files)
    assert planted in path_form_offenders(tree, files)
    if with_git:
        assert planted in unpinned(tree, files, hermetic=True)


@needs_git
def test_attr_check_names_unpinned_stuck(tmp_path):
    """The STUCK line (#31) pins every sample STUCK file; without it the
    check names each one, a planted one included."""
    tree = _temp_tree(tmp_path, with_git=True)
    (tree / "samples/harbor/STUCK").write_bytes(b"x\n")
    files = sample_files(tree, hermetic=True)
    assert unpinned(tree, files, hermetic=True) == []

    attrs = tree / ".gitattributes"
    before = attrs.read_bytes().decode("utf-8")
    # Line-wise, keeping the other lines' own endings.
    lines = before.splitlines(keepends=True)
    kept = [line for line in lines if line.rstrip("\r\n") != STUCK_LINE]
    assert len(kept) == len(lines) - 1, "the STUCK line was not found"
    stripped = "".join(kept)
    assert stripped != before
    attrs.write_bytes(stripped.encode("utf-8"))
    got = unpinned(tree, files, hermetic=True)
    assert "samples/harbor/STUCK" in got
    assert sorted(got) == sorted(f for f in files if f.endswith("/STUCK"))
    assert len(got) == 6  # harbor's three (#31, #173), quarry's two (#32) and the planted one

    attrs.write_bytes(before.encode("utf-8"))
    assert unpinned(tree, files, hermetic=True) == []
    marsh = git(tree, "check-attr", "text", "--", MARSH_PATH, hermetic=True)
    assert decode_bytes(marsh.stdout).strip().endswith("text: unset")


@needs_git
def test_attr_check_names_unpinned_docs(tmp_path):
    """The docs line (#124) pins every tracked doc; without it the check
    names each one."""
    tree = tmp_path / "tree"
    shutil.copytree(ROOT / "docs", tree / "docs")
    shutil.copyfile(GITATTRIBUTES, tree / ".gitattributes")
    for args in (("init", "-q"), ("add", "docs")):
        result = git(tree, *args, hermetic=True)
        assert result.returncode == 0, decode_bytes(result.stderr)
    files = tracked_docs(tree, hermetic=True)
    assert files
    assert unpinned(tree, files, hermetic=True) == []

    attrs = tree / ".gitattributes"
    before = attrs.read_bytes().decode("utf-8")
    # Line-wise, keeping the other lines' own endings.
    lines = before.splitlines(keepends=True)
    kept = [line for line in lines if line.rstrip("\r\n") != DOCS_LINE]
    assert len(kept) == len(lines) - 1, "the docs line was not found"
    stripped = "".join(kept)
    assert stripped != before
    attrs.write_bytes(stripped.encode("utf-8"))
    assert sorted(unpinned(tree, files, hermetic=True)) == files

    attrs.write_bytes(before.encode("utf-8"))
    assert unpinned(tree, files, hermetic=True) == []


# --- samples/README.md --------------------------------------------------------

README = SAMPLES / "README.md"
CODE_SPAN_RE = re.compile(r"`([^`\n]+)`")


def test_readme_hostile_title_span():
    spans = [s for s in CODE_SPAN_RE.findall(README.read_text(encoding="utf-8")) if "<b>" in s]
    assert spans == [HOSTILE_TITLE]


def test_readme_states_rules():
    text = README.read_text(encoding="utf-8")
    wanted = ["fictional", "tests/sample_roles.py", "out/", "eol=lf", "-text", "estimates"]
    wanted += [BUSY, OWN_UNIT, UNESTIMATED, SMALL, NO_WBS, UNREADABLE]
    wanted += [f"`{name}`" for name in sorted(RESERVED_FOLDERS)]
    assert [w for w in wanted if w not in text] == []


def test_readme_names_the_objective_shape():
    # #79: the lighthouse row of "Sites and roles" names the objective-only leaf and the statements.
    (row,) = [line for line in README.read_text(encoding="utf-8").splitlines()
              if line.startswith("| lighthouse |") and "`SMALL`" in line]
    assert "objective:" in row and "Threshold:" in row


# --- samples/actuals/actuals.json (#25) ---------------------------------------

# The fictional actuals file tools/sample_portfolio.py puts in the sample devagent home, so the
# demo's effort share is complete. Every date below is hand-derived from gantry.sample.toml's as_of.
ACTUALS = SAMPLES / "actuals" / "actuals.json"
ACTUALS_KEYS = ["actuals_version", "generated_at", "inputs", "issues", "projects", "sources", "time_rule",
                "unassigned"]
ACTUALS_HOSTS = ["gannet", "tern"]
ACTUALS_AS_OF = date(2026, 1, 20)
WINDOW_START = date(2025, 12, 24)  # the first of the 28 days that end on the as-of date
ATTENTION_MONTHS = ["2025-08", "2025-09", "2025-10", "2025-11", "2025-12", "2026-01"]
NOT_WORK = ("opened", "log")  # the rows that say nothing of when an issue was worked
IN_PROGRESS = "~"
STAMP_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
SETTINGS_RE = re.compile(r"^```toml\n(.*?)^```$", re.S | re.M)


def sample_actuals():
    return json.loads(ACTUALS.read_bytes().decode("utf-8"))


def actuals_objects(doc, site):
    """{issue: its actuals object} for the rows of `site`."""
    return {row["issue"]: row["actuals"] for row in doc["issues"] if row["project"] == site}


def actuals_seen(obj):
    return bool(obj["sessions"]) and obj["time"] is not None and obj["tokens"] is not None


def row_days(obj, *events):
    """The day of each row of the object whose event is one of `events`."""
    return [date.fromisoformat(row["at"][:10]) for row in obj["milestones"] if row["event"] in events]


def last_work(obj):
    """The latest day of a row that is work, or None."""
    days = [date.fromisoformat(row["at"][:10]) for row in obj["milestones"] if row["event"] not in NOT_WORK]
    return max(days, default=None)


def in_actuals_window(day):
    return day is not None and WINDOW_START <= day <= ACTUALS_AS_OF


def window_issues(doc, site):
    return sorted(issue for issue, obj in actuals_objects(doc, site).items() if in_actuals_window(last_work(obj)))


def leaf_issues_with(site, glyph):
    return {n.meta["issue"] for n in issue_leaves(wbs(site)) if n.glyph == glyph}


def closed_months(doc, site):
    """{issue: the YYYY-MM of its `closed` row} for the site's finished leaves that are seen."""
    objects = actuals_objects(doc, site)
    return {issue: max(row_days(objects[issue], "closed")).strftime("%Y-%m")
            for issue in sorted(leaf_issues_with(site, FINISHED) & set(objects), key=lambda i: int(i[6:]))
            if actuals_seen(objects[issue])}


def sessions_of(doc):
    """Every session of the document: each issue's, each project's overhead's and each unassigned row's."""
    found = [s for row in doc["issues"] for s in row["actuals"]["sessions"]]
    overheads = [row["actuals"]["overhead"] for row in doc["projects"] if row["actuals"]["overhead"] is not None]
    found += [s for overhead in overheads for s in overhead["sessions"]]
    return found + [s for row in doc["unassigned"] for s in row["sessions"]]


def test_sample_actuals_rules():
    raw = ACTUALS.read_bytes().decode("utf-8")
    doc = sample_actuals()
    # devagent's actuals.json 1.0 form: all eight top-level keys, keys sorted at every level, two-space
    # indent, LF; an all-projects document.
    assert list(doc) == ACTUALS_KEYS
    assert raw == json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    assert doc["actuals_version"] == "1.0" and STAMP_RE.fullmatch(doc["generated_at"])
    assert doc["inputs"]["project"] is None
    cfg = load_config()
    assert [row["project"] for row in doc["projects"]] == sorted(cfg["project"])
    assert tomllib.loads(GANTRY_SAMPLE.read_bytes().decode("utf-8"))["as_of"] == ACTUALS_AS_OF

    # Two made-up hosts, neither devagent's `local` nor a site's name.
    hosts = sorted({s["host"] for s in sessions_of(doc)})
    assert hosts == doc["inputs"]["hosts"] == ACTUALS_HOSTS
    assert not set(hosts) & ({"local"} | set(cfg["project"]))

    # No event history is null: every site's was read.
    assert all(isinstance(row["actuals"]["milestones"], list) for row in doc["issues"])

    # Every path-like value is a relative placeholder, and no string anywhere is an absolute path.
    path_like = [doc["inputs"]["archive"]]
    path_like += [row["detail"] for row in doc["sources"] if row["detail"] is not None]
    path_like += [row["cwd"] for row in doc["unassigned"]] + [s["cwd_slug"] for s in sessions_of(doc)]
    path_like += [m["source"] for row in doc["issues"] for m in row["actuals"]["milestones"]]
    assert len(path_like) >= 50
    # A transcript folder's name starts with `-` when it stands for an absolute path.
    assert [v for v in path_like if ABSOLUTE_START_RE.match(v) or v.startswith("-")] == []
    assert [v for _, v in walk_strings(doc) if ABSOLUTE_START_RE.match(v)] == []
    assert path_form_hits(raw) == []

    # Each row is one issue of a leaf of its site, once.
    keys = [(row["project"], row["issue"]) for row in doc["issues"]]
    assert keys == sorted(set(keys))
    for site, issue in keys:
        assert issue in {n.meta["issue"] for n in issue_leaves(wbs(site))}, (site, issue)
    assert {site for site, _ in keys} == READABLE

    # The four roles of the portfolio file: harbor serves two requirements, orchard one, quarry has a
    # share and serves none, lighthouse has neither.
    (settings,) = SETTINGS_RE.findall((SAMPLES / "portfolio.md").read_bytes().decode("utf-8"))
    settings = tomllib.loads(settings)
    assert {site: len(table["serves"]) for site, table in settings["site"].items()} == {BUSY: 2, OWN_UNIT: 1}
    assert all(UNESTIMATED in a["shares"] and SMALL not in a["shares"] for a in settings["allocation"])

    # harbor: finished leaves seen and closed in three months, one of them inside the window; one
    # finished issue with rows and no session, closed and last worked before the window; its
    # in-progress leaf seen and worked in the window.
    harbor = actuals_objects(doc, BUSY)
    assert closed_months(doc, BUSY) == {"Issue-3": "2025-09", "Issue-4": "2025-10", "Issue-5": "2026-01",
                                        "Issue-10": "2025-10"}
    assert set(closed_months(doc, BUSY).values()) <= set(ATTENTION_MONTHS)
    assert [i for i in closed_months(doc, BUSY) if in_actuals_window(max(row_days(harbor[i], "closed")))] == ["Issue-5"]
    finished = leaf_issues_with(BUSY, FINISHED)
    assert finished <= set(harbor)
    (unseen,) = [issue for issue in finished if not actuals_seen(harbor[issue])]
    assert unseen == "Issue-11" and harbor[unseen]["sessions"] == []
    assert harbor[unseen]["time"] is None and harbor[unseen]["tokens"] is None
    assert max(row_days(harbor[unseen], "closed")) == last_work(harbor[unseen]) == date(2025, 11, 6)
    assert last_work(harbor[unseen]) < WINDOW_START
    assert leaf_issues_with(BUSY, IN_PROGRESS) == {"Issue-6"}
    assert window_issues(doc, BUSY) == ["Issue-5", "Issue-6"]

    # orchard: its finished leaves seen and closed, three in three of the months and three (#40) before
    # them, which measure its attention ratio and are in no figure of #25's; one window issue.
    assert leaf_issues_with(OWN_UNIT, FINISHED) == set(closed_months(doc, OWN_UNIT))
    assert closed_months(doc, OWN_UNIT) == {"Issue-1": "2025-08", "Issue-2": "2025-09", "Issue-3": "2025-10",
                                            "Issue-7": "2025-06", "Issue-8": "2025-07", "Issue-9": "2025-07"}
    assert all(closed_months(doc, OWN_UNIT)[issue] < ATTENTION_MONTHS[0] for issue in ("Issue-7", "Issue-8", "Issue-9"))
    assert window_issues(doc, OWN_UNIT) == ["Issue-4"]

    # quarry: objects with sessions whose only rows are `opened`, so none says when it was worked.
    quarry = actuals_objects(doc, UNESTIMATED)
    assert sorted(quarry) == ["Issue-4", "Issue-5"]
    assert all(actuals_seen(obj) and [m["event"] for m in obj["milestones"]] == ["opened"] for obj in quarry.values())
    assert window_issues(doc, UNESTIMATED) == []

    # lighthouse: one window issue and nothing else.
    assert sorted(actuals_objects(doc, SMALL)) == window_issues(doc, SMALL) == ["Issue-9"]

    # So every window issue is seen: effort share is complete.
    for site in sorted(READABLE):
        objects = actuals_objects(doc, site)
        assert all(actuals_seen(objects[issue]) for issue in window_issues(doc, site)), site


# --- recorded results files (#71) ---------------------------------------------------------

RESULTS_SUBJECTS = 5  # samples/**/results-*.xml (2) and tests/fixtures/verification/*.xml (3)
RESULTS_ATTRIBUTES = {
    "testsuites": {"name", "time", "tests", "failures", "errors", "skipped"},
    "testsuite": {"name", "tests", "failures", "errors", "skipped", "time", "timestamp", "hostname"},
    "testcase": {"classname", "name", "time", "file", "failure"},
    "properties": set(),
    "property": {"name", "value"},
    "failure": {"message", "type"},
    "error": {"message", "type"},
    "skipped": {"message", "type"},
    "system-out": set(),
    "system-err": set(),
}
RESULTS_TIMESTAMPS = {"2026-01-19T08:00:00+00:00", "2026-01-19T08:05:00"}
# Every failure, error and skip text the scrub leaves: made up, never a real run's.
RESULTS_TEXTS = {"the lamp stayed dark", "the log was not found", "no stopwatch tonight", "no storm tonight",
                 "no fog tonight"}
# Node's reporter ends its file with summary comments ("tests 2", "duration_ms 0"): left as written.
NODE_SUMMARY = r"\A(?:tests|suites|pass|fail|cancelled|skipped|todo|duration_ms) [0-9]+(?:\.[0-9]+)?\Z"


def results_text_problems(data):
    """Every run of character data (the text between two markup events), comment and
    processing instruction that is not blank or a RESULTS_TEXTS entry, each named by its
    place (#241 edge 8). expat, unlike a tree parse, reports what sits outside the root."""
    import re
    from xml.parsers.expat import ParserCreate

    problems, stack, run, last_end = [], [], [], None

    def place():
        return f"in <{stack[-1]}>" if stack else "outside the root"

    def flush():
        text = "".join(run).strip()
        run.clear()
        if text and text not in RESULTS_TEXTS:
            problems.append(f"text after </{last_end}>" if last_end else f"text {place()}")

    def start(name, attrs):
        nonlocal last_end
        flush()
        stack.append(name)
        last_end = None

    def end(name):
        nonlocal last_end
        flush()
        stack.pop()
        last_end = name

    def comment(text):
        flush()
        text = text.strip()
        if text and text not in RESULTS_TEXTS and not re.match(NODE_SUMMARY, text):
            problems.append(f"comment {place()}")

    def instruction(target, text):
        flush()
        problems.append(f"processing instruction {place()}")

    parser = ParserCreate("UTF-8")
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.CharacterDataHandler = run.append
    parser.CommentHandler, parser.ProcessingInstructionHandler = comment, instruction
    parser.Parse(data, True)
    flush()
    return problems


def results_subjects():
    # The samples are walked outside their out folders: another worker may be building one (#240).
    return ([p for p in walk_outside_out(ROOT / "samples") if fnmatch.fnmatch(p.name, "results-*.xml")]
            + sorted((ROOT / "tests" / "fixtures" / "verification").glob("*.xml")))


def results_scrub_problems(path, data, host):
    """What a recorded results file still holds of the machine that ran it."""
    import xml.etree.ElementTree as ET

    from commit_check import check_file

    problems = list(check_file(path, data, []))
    if host and len(host) >= 4 and host.lower() in data.decode("utf-8").lower():
        problems.append("the host name")
    for element in ET.fromstring(data).iter():
        allowed = RESULTS_ATTRIBUTES.get(element.tag)
        if allowed is None:
            problems.append(f"element {element.tag}")
            continue
        problems += [f"{element.tag} {name}=" for name in set(element.attrib) - allowed]
        attrs = element.attrib
        if "hostname" in attrs and attrs["hostname"] != "sample-host":
            problems.append("hostname")
        if "timestamp" in attrs and attrs["timestamp"] not in RESULTS_TIMESTAMPS:
            problems.append("timestamp")
        for name in ("message", "failure"):
            if name in attrs and attrs[name] not in RESULTS_TEXTS:
                problems.append(f"{element.tag} {name}=")
        text = (element.text or "").strip()
        if element.tag in ("failure", "error", "skipped") and text and text not in RESULTS_TEXTS:
            problems.append(f"{element.tag} text")
        if element.tag in ("system-out", "system-err") and text:
            problems.append(f"{element.tag} text")
        if element.tag == "testcase" and any(c in attrs.get("file", "") for c in "/\\:"):
            problems.append("testcase file=")
    return problems + results_text_problems(data)


@pytest.mark.verifies("gantry:CON-3")
def test_sample_results_are_scrubbed():
    """AC 5: no recorded results file keeps a path, a host name or a real run's text."""
    import socket

    subjects = results_subjects()
    assert len(subjects) == RESULTS_SUBJECTS, subjects
    host = socket.gethostname()
    for path in subjects:
        relative = path.relative_to(ROOT).as_posix()
        assert results_scrub_problems(relative, path.read_bytes(), host) == [], relative
    # Controls: each plant is caught.
    data = (ROOT / "samples" / "lighthouse" / "results-pytest.xml").read_bytes()
    name = 'name="test_the_log_opens"'
    assert name.encode() in data
    plants = {
        # The path form is assembled at run time, as tests/test_commit_check.py does.
        "absolute path": data.replace(name.encode(), ('name="/' + "home" + '/alice/test_x.py"').encode()),
        "host name": data.replace(name.encode(), b'name="lamp-tower-7"'),
        "extra attribute": data.replace(name.encode(), name.encode() + b' line="3"'),
    }
    for label, planted in plants.items():
        assert results_scrub_problems("samples/x/results-x.xml", planted, "lamp-tower-7"), label
