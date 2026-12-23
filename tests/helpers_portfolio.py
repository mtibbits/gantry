"""devagent's portfolio JSON as test data (#83, #84): the committed fixtures, the
gated sample document, and the builder the unit tests read site data through.

A plain module, not a test module; it resolves like helpers_config (see
sample_roles's import contract). tools/sample_portfolio.py makes the
committed documents with the pinned devagent release's own aggregator.

The builder (#84) writes the fields Gantry's reader (map_document) checks, in
devagent's shapes; it is not a complete devagent document (devagent's own
checker wants wbs_title, issues, rollup, depth, leaf, ready and more). node()
describes one node, project() numbers a tree of them, document() wraps
projects with the report entries devagent always writes (auto_report), and
site() maps one project to SiteData. Fixture-backed sites are pinned to
devagent by test_site_builder; an inline node() is not, so it must state a
reading devagent gives (a str, or a list for bracket text). fixture_doc() narrows written.json to one project.
slot(), with_actuals() and unavailable() add schema 1.3's actuals to a document (#213), and
without_actuals() takes them out as devagent does with no actuals file (#25). A
test reaches site data only through site_of(), the one caller of
map_document here. Callers import this module as `hp` and never take names
from it: conftest's `node` fixture would clash.
"""

import copy
import functools
import json
from dataclasses import dataclass
from pathlib import Path

import helpers_devagent as hd
import sample_portfolio as sp
import week_plan_trees as wpt
from gantry import deps
from gantry.model import STATE_GLYPHS
from gantry.portfolio_json import MODEL_KEYS, map_document
from helpers_config import copy_samples, settle_wbs

DOC_NAME = "portfolio.json"


written_doc = sp.written_doc
sample_doc = sp.sample_doc


def build_sample_document(tmp, env=None, os_name=None):
    """(the document's path, the samples copy): devagent's portfolio JSON over a
    copy of samples/ under `tmp`, written by the checkout the gate admits, with
    the sample actuals in its devagent home (#25).

    The gate comes first (tests/helpers_devagent.py: skip, warn or fail), so
    nothing is copied without a checkout.
    """
    checkout = hd.require_devagent(env, os_name)
    copy = copy_samples(Path(tmp), document=False)  # make_sample refuses an out/ git does not ignore
    return sp.make_sample(checkout, copy), copy


def read_doc(tmp_path, doc):
    """read_portfolio over `doc` written as <tmp_path>/portfolio.json, with
    tmp_path the only root. `doc` is a parsed document, written in devagent's
    own form, or bytes, written as they are."""
    from gantry.portfolio_json import read_portfolio
    from gantry.roots import directory_roots

    path = Path(tmp_path) / DOC_NAME
    path.write_bytes(doc if isinstance(doc, bytes) else sp.dumps(doc))
    return read_portfolio(directory_roots([tmp_path]), path)


# --- the builder (#84) ------------------------------------------------------------------------


# devagent's reading of each `est:` text the suite writes (#13): its classify_estimate("est", text)
# as (class, low, high, quantity, unit). project() writes a node's typed `est` from this table, so the
# repository holds no classifier; test_site_builder.test_est_readings_match_devagent pins every row to
# the pinned checkout. A test that needs a reading the table lacks adds a row (the gated test then
# checks it) or passes node(est_json=hp.est(...)).
EST_READINGS = {
    "?": ("placeholder", None, None, None, None),
    "?w": ("placeholder", None, None, None, None),
    "0.0333h": ("time", 0.0333, 0.0333, None, None),
    "0.0833h": ("time", 0.0833, 0.0833, None, None),
    "0.25h": ("time", 0.25, 0.25, None, None),
    "0.5h": ("time", 0.5, 0.5, None, None),
    "0.6667h": ("time", 0.6667, 0.6667, None, None),
    "0.75h": ("time", 0.75, 0.75, None, None),
    "1h": ("time", 1, 1, None, None),
    "2h": ("time", 2, 2, None, None),
    "2.25h": ("time", 2.25, 2.25, None, None),
    "3h": ("time", 3, 3, None, None),
    "3.4667h": ("time", 3.4667, 3.4667, None, None),
    "4h": ("time", 4, 4, None, None),
    "4.5h": ("time", 4.5, 4.5, None, None),
    "5h": ("time", 5, 5, None, None),
    "5.3167h": ("time", 5.3167, 5.3167, None, None),
    "5.9667h": ("time", 5.9667, 5.9667, None, None),
    "6h": ("time", 6, 6, None, None),
    "7h": ("time", 7, 7, None, None),
    "8h": ("time", 8, 8, None, None),
    "9h": ("time", 9, 9, None, None),
    "10h": ("time", 10, 10, None, None),
    "12h": ("time", 12, 12, None, None),
    "14.4h": ("time", 14.4, 14.4, None, None),
    "15h": ("time", 15, 15, None, None),
    "18h": ("time", 18, 18, None, None),
    "20h": ("time", 20, 20, None, None),
    "30h": ("time", 30, 30, None, None),
    "60h": ("time", 60, 60, None, None),
    "90h": ("time", 90, 90, None, None),
    "130.25h": ("time", 130.25, 130.25, None, None),
    "200.5h": ("time", 200.5, 200.5, None, None),
    "300h": ("time", 300, 300, None, None),
    "540h": ("time", 540, 540, None, None),
    "780h": ("time", 780, 780, None, None),
    "1d": ("time", 8, 8, None, None),
    "2d": ("time", 16, 16, None, None),
    "50d": ("time", 400, 400, None, None),
    "90d": ("time", 720, 720, None, None),
    "130d": ("time", 1040, 1040, None, None),
    "3w": ("time", 120, 120, None, None),
    "2-3d": ("time", 16, 24, None, None),
    "48pr": ("non-time", None, None, 48, "pr"),
    "3pt": ("non-time", None, None, 3, "pt"),
    # Shapes the stopgap called unparseable, which devagent reads as non-time (#13).
    "3H": ("non-time", None, None, 3, "H"),
    "3D": ("non-time", None, None, 3, "D"),
    "3W": ("non-time", None, None, 3, "W"),
    "2k": ("non-time", None, None, 2, "k"),
    "0pr": ("non-time", None, None, 0, "pr"),
}
# devagent's EST_SRC_VALUES: any other est_src reads as null (its est_src()).
EST_SRC_VALUES = ("confirmed", "derived")


def est(cls, *, lo=None, hi=None, quantity=None, unit=None, src=None, raw=None) -> dict:
    """A schema `Est` object, as devagent writes it on every node (#13)."""
    return {"raw": raw, "class": cls, "low_hours": lo, "high_hours": hi, "quantity": quantity, "unit": unit,
            "src": src}


def est_of(meta) -> dict:
    """devagent's `est` for a node's `meta`: absent with no est key, unparseable for a list,
    else the EST_READINGS row; `src` from est_src as devagent's est_src() reads it."""
    src = meta.get("est_src")
    src = src if isinstance(src, str) and src in EST_SRC_VALUES else None
    if "est" not in meta:
        return est("absent", src=src)
    raw = meta["est"]
    if not isinstance(raw, str):
        return est("unparseable", raw=raw, src=src)
    if raw not in EST_READINGS:
        raise KeyError(f"est {raw!r} has no row in hp.EST_READINGS; add devagent's reading of it, "
                       "or pass node(est_json=hp.est(...))")
    cls, lo, hi, quantity, unit = EST_READINGS[raw]
    return est(cls, lo=lo, hi=hi, quantity=quantity, unit=unit, src=src, raw=raw)


def node(text, *children, glyph=" ", line=None, est_json=None, **meta) -> dict:
    """One node: `meta` in written order, each value a str or a list of str as
    devagent parses them (quotes stripped, a bracket list a list). A node with
    children is a row. `line` pins its source line; else it is the previous
    node's plus one. `est_json` is its typed `est` (hp.est); else project()
    reads `meta` through est_of."""
    for key, value in meta.items():
        ok = isinstance(value, str) or (isinstance(value, list) and all(isinstance(v, str) for v in value))
        if not ok:
            raise TypeError(f"node {text!r}: meta {key!r} is not a str or a list of str")
    made = {"text": text, "glyph": glyph, "line": line, "meta": dict(meta), "children": list(children)}
    if est_json is not None:
        made["est_json"] = copy.deepcopy(est_json)
    return made


def flatten(nodes) -> list[tuple[dict, dict | None]]:
    """(node, parent node or None) for `nodes` and their children, in pre-order."""
    out, stack = [], [(n, None) for n in reversed(nodes)]
    while stack:
        item, parent = stack.pop()
        out.append((item, parent))
        stack.extend((child, item) for child in reversed(item["children"]))
    return out


def project(name, *nodes, start=1) -> dict:
    """A read project of `nodes`, numbered in pre-order from `start`; ids are `<name>-<line>`."""
    made, ids, previous = [], {}, None
    for item, parent in flatten(nodes):
        line = item["line"] if item["line"] is not None else (start if previous is None else previous + 1)
        if previous is not None and line <= previous:
            raise ValueError(f"node {item['text']!r} is on line {line}, not after line {previous}")
        previous = line
        ids[id(item)] = f"{name}-{line}"
        issue = item["meta"].get("issue")
        made.append({"id": ids[id(item)], "parent": None if parent is None else ids[id(parent)],
                     "text": item["text"], "state": STATE_GLYPHS[item["glyph"]], "glyph": item["glyph"],
                     "source_line": line, "issue": issue if isinstance(issue, str) else None,
                     "meta": copy.deepcopy(item["meta"]),
                     "est": copy.deepcopy(item["est_json"]) if "est_json" in item else est_of(item["meta"])})
    return {"project": name, "status": "read", "status_reason": None, "nodes": made}


def _dep_entries(node):
    """`node`'s depends_on entries: a non-empty str as one, a list as is, anything else as none."""
    value = node["meta"].get("depends_on")
    return [value] if isinstance(value, str) and value else value if isinstance(value, list) else []


def _local_deps(node, project_name):
    """(entry, ref) for each depends_on entry of `node` that `project_name` calls local."""
    for entry in _dep_entries(node):
        ref = deps.classify(entry, project_name)
        if ref.kind == "local":
            yield entry, ref


def auto_report(project) -> list[dict]:
    """The report entries devagent writes of every project and Gantry suppresses where its own pass
    reports the node (#203), in line order:
    a leaf with no issue key, an issue repeated from an earlier line, and a local
    depends_on entry that names no issue of the project."""
    name = project["project"]
    nodes = sorted(project["nodes"], key=lambda n: n["source_line"])
    parents = {n["parent"] for n in nodes}
    held = {n["issue"] for n in nodes if isinstance(n["issue"], str)}
    first, report = {}, []

    def add(line, kind, message):
        report.append({"project": name, "source_line": line, "kind": kind, "message": message})

    for n in nodes:
        line, issue = n["source_line"], n["issue"]
        if n["id"] not in parents and "issue" not in n["meta"]:
            add(line, "leaf_no_issue", f"leaf '{n['text']}' has no issue")
        if isinstance(issue, str):
            if issue in first:
                add(line, "duplicate_issue", f"issue '{issue}' also appears at line {first[issue]}")
            else:
                first[issue] = line
        for entry, ref in _local_deps(n, name):
            if ref.issue not in held:
                add(line, "dep_unresolved", f"depends_on '{entry}' matches no issue in this project")
    return report


def document(*projects, report=()) -> dict:
    """A portfolio document over `projects`: auto_report of each in order, then
    `report`'s (project, line, kind, message) entries."""
    entries = [entry for p in projects for entry in auto_report(p)]
    entries += [{"project": p, "source_line": line, "kind": kind, "message": message}
                for p, line, kind, message in report]
    return {"schema": "devagent-portfolio", "schema_version": "1.3", "generated_at": sp.FIXED_TIME,
            "projects": list(projects), "parse_report": entries}


def site_of(doc, name=None):
    """SiteData of the project `name` in `doc`, or of its only project; ValueError when it is not read."""
    projects = map_document(doc).projects
    if name is None:
        if len(projects) != 1:
            raise ValueError(f"the document holds {len(projects)} projects; name one")
        (found,) = projects
    else:
        found = next((p for p in projects if p.name == name), None)
        if found is None:
            raise ValueError(f"the document holds no project {name!r}")
    if found.status != "read":
        raise ValueError(f"project {found.name!r} is {found.status}, not read")
    return found.data


def site(*nodes, name="alpha", start=1):
    """SiteData of one project of `nodes`."""
    return site_of(document(project(name, *nodes, start=start)))


def narrow(doc, name, site=None) -> dict:
    """A fresh copy of `doc` holding only the project `name` and its report entries, renamed `site`."""
    out = {key: value for key, value in doc.items() if key not in ("projects", "parse_report")}
    out["projects"] = copy.deepcopy([p for p in doc["projects"] if p["project"] == name])
    if not out["projects"]:
        raise ValueError(f"the document holds no project {name!r}")
    out["parse_report"] = copy.deepcopy([e for e in doc["parse_report"] if e["project"] == name])
    if site is not None:
        for item in (*out["projects"], *out["parse_report"]):
            item["project"] = site
    return out


@functools.cache
def _parsed(path) -> dict:
    """`path` parsed once per session, keyed by path (a test may point sp.WRITTEN elsewhere); read-only."""
    return sp._load(path)


def fixture_doc(name, site="alpha") -> dict:
    """written.json's project `name` alone, renamed `site`."""
    return narrow(_parsed(sp.WRITTEN), name, site)


def fixture_site(name, site="alpha"):
    return site_of(fixture_doc(name, site))


def drop_lines(doc, *lines) -> dict:
    """A copy of a one-project `doc` without the leaves on `lines` and their report
    entries. A line holding a row or no node raises ValueError, and so does a
    remaining depends_on entry that names a dropped leaf's issue."""
    out = copy.deepcopy(doc)
    (proj,) = out["projects"]
    by_line = {n["source_line"]: n for n in proj["nodes"]}
    parents = {n["parent"] for n in proj["nodes"]}
    for line in lines:
        if line not in by_line:
            raise ValueError(f"no node on line {line}")
        if by_line[line]["id"] in parents:
            raise ValueError(f"line {line} holds a row")
    proj["nodes"] = [n for n in proj["nodes"] if n["source_line"] not in lines]
    dropped = {by_line[line]["issue"] for line in lines} - {n["issue"] for n in proj["nodes"]} - {None}
    for n in proj["nodes"]:
        for _, ref in _local_deps(n, proj["project"]):
            if ref.issue in dropped:
                raise ValueError(f"line {n['source_line']} depends on {ref.issue}, which is dropped")
    out["parse_report"] = [e for e in out["parse_report"]
                           if e["project"] != proj["project"] or e["source_line"] not in lines]
    return out


def keep_lines(doc, *lines) -> dict:
    """drop_lines' complement (#12): a copy of a one-project `doc` holding only the nodes on `lines`
    and the report entries on them (and those with no line). A line need not hold a node: a near
    miss's entry is kept with it. A kept node whose parent is not kept raises ValueError."""
    out = copy.deepcopy(doc)
    (proj,) = out["projects"]
    keep = set(lines)
    kept = [n for n in proj["nodes"] if n["source_line"] in keep]
    ids = {n["id"] for n in kept}
    for n in kept:
        if n["parent"] is not None and n["parent"] not in ids:
            raise ValueError(f"line {n['source_line']}: its parent is not kept")
    proj["nodes"] = kept
    out["parse_report"] = [e for e in out["parse_report"] if e["project"] != proj["project"]
                           or e["source_line"] is None or e["source_line"] in keep]
    return out


AUTO_KINDS = ("leaf_no_issue", "duplicate_issue", "dep_unresolved")
LOCAL_UNRESOLVED = ("depends_on '", "' matches no issue in this project")


def auto_entry(entry, project_name):
    """True for an entry of `project_name` of a kind auto_report writes.

    A local dep_unresolved has devagent's local wording and names an entry the
    project calls local. A malformed entry shares that wording, and a foreign one
    is worded apart but can read as local once fixture_doc renames its project."""
    if entry["project"] != project_name or entry["kind"] not in AUTO_KINDS:
        return False
    if entry["kind"] != "dep_unresolved":
        return True
    head, tail = LOCAL_UNRESOLVED
    message = entry["message"]
    if not (message.startswith(head) and message.endswith(tail)):
        return False
    return deps.classify(message[len(head):-len(tail)], project_name).kind == "local"


def named_project(doc, project_name) -> dict:
    """`project_name`'s entry in `doc`'s projects; ValueError when it has none."""
    proj = next((p for p in doc["projects"] if p["project"] == project_name), None)
    if proj is None:
        raise ValueError(f"the document holds no project {project_name!r}")
    return proj


def not_id_message(issue) -> str:
    """devagent's issue_not_id message for `issue`: the issue dir it refused to read."""
    return f"issue '{issue}' is not an issue id; its issue dir is not read"


def refusal_entry(project, line, issue) -> dict:
    """A parse_report entry by which devagent refused `issue` on `project`'s `line` (#202)."""
    return {"project": project, "source_line": line, "kind": "issue_not_id", "message": not_id_message(issue)}


def append_nodes(doc, project_name, *nodes) -> dict:
    """A copy of `doc` with `nodes` added after the last line of `project_name`.

    The new nodes get the document's next free `n<N>` ids; the project's
    entries of the kinds auto_report writes are written again, and every other
    entry (a foreign or malformed dep_unresolved among them) is kept."""
    out = copy.deepcopy(doc)
    proj = named_project(out, project_name)
    last = max((n["source_line"] for n in proj["nodes"]), default=0)
    added = project(project_name, *nodes, start=last + 1)["nodes"]
    ids = {n["id"]: f"n{i}" for i, n in enumerate(added, start=_highest_id(out) + 1)}
    for n in added:
        n["id"], n["parent"] = ids[n["id"]], ids.get(n["parent"])
    proj["nodes"] += added

    out["parse_report"] = [e for e in out["parse_report"] if not auto_entry(e, project_name)] + auto_report(proj)
    return out


# set_models's marker for a class whose key is dropped from `models` (#14).
ABSENT = object()


def set_models(doc, project_name, line, *, thinking, checking) -> dict:
    """`doc` with the `models` of the node on `line` of `project_name` set, in place (#14).

    Each class is None (null), `(value, source)` or ABSENT (the key dropped).
    The node gets a `models` object when it has none. Returns `doc`."""
    proj = named_project(doc, project_name)
    node = next((n for n in proj["nodes"] if n["source_line"] == line), None)
    if node is None:
        raise ValueError(f"project {project_name!r} has no node on line {line}")
    models = node.setdefault("models", {})
    for cls, value in zip(MODEL_KEYS, (thinking, checking)):
        if value is ABSENT:
            models.pop(cls, None)
        else:
            models[cls] = None if value is None else {"value": value[0], "source": value[1]}
    return doc


# --- actuals (schema 1.3, #213) ---------------------------------------------------------------
# devagent copies each issue's actuals from its home's actuals.json into the issue's slot
# (projects[].issues[].actuals) and names the file in a top-level `actuals` object; with no
# usable file every slot is null and each project gets one actuals_unavailable entry.

# devagent's message when the file does not exist (ACTUALS_MISSING in its scripts/lib/portfolio.py;
# test_actuals_message_is_the_tags holds it to the pin). `{path}` is the file's absolute path below
# schema 1.6, and ACTUALS_LEAD from 1.6 (devagent #1271); these texts are the floor pin's, at 1.3.
ACTUALS_MISSING = "{path} does not exist; actuals are empty; run /devagent:actuals"
# devagent's message for a file more than 7 days older than the document (here, one generated 2026-01-01).
ACTUALS_STALE = ("{path} was generated at 2026-01-01T00:00:00Z, more than 7 days before this document; "
                 "actuals are empty; run /devagent:actuals")
# devagent's messages for a file it could not read (not a regular file, or not strict JSON) and for one
# that is JSON but no actuals document it can use (ACTUALS_UNREADABLE and ACTUALS_UNUSABLE, held to the
# pin by the same test). `{detail}` is devagent's one-line reason.
ACTUALS_UNREADABLE = "{path} could not be read: {detail}; actuals are empty"
ACTUALS_UNUSABLE = "{path} is not a usable actuals document: {detail}; actuals are empty; run /devagent:actuals"
# What a message starts with in place of the path from schema 1.6, which also carries `cause` (#1271),
# and two such messages.
ACTUALS_LEAD = "actuals.json"
LEAD_MISSING = ACTUALS_MISSING.format(path=ACTUALS_LEAD)
LEAD_STALE = ACTUALS_STALE.format(path=ACTUALS_LEAD)
# The entry's kind. devagent writes it only in a document that has the top-level `actuals` key (its
# build_document), so it is about the document, not about a site's WBS.md text.
ACTUALS_KIND = sp.ACTUALS_KIND
# The empty form of a slot: no milestones source and no transcript call charged to the issue.
EMPTY_SLOT = {"milestones": None, "sessions": [], "time": None, "tokens": None}
# The six fields of an IssueActuals the reader takes from neither an empty slot nor an actuals 1.0 one (five
# from #235, `spans` from #298), for a test that builds one by hand; such a slot's time holds `agent_busy_s`,
# so it overrides that.
NO_SPLIT = {"agent_busy_s": None, "tests_s": None, "ci_s": None, "model_s": None, "fable_tokens": None,
            "spans": None}
ACTUALS_AT = "2026-01-12T09:00:00Z"
SLOT_SESSIONS = (("h1", "-work-alpha", "0b7c2f1e-5d1a-4c55-9a43-3f1d2e8b9c10"),)
SLOT_EVENTS = (("2026-11-01T14:02:11Z", "opened", "https://tracker.example/alpha/issues/4"),
               ("2026-11-02 09:15", "step_done", "Issue-4/checklist.md:31"),
               ("2026-11-03T18:40:00Z", "mr_merged", "https://tracker.example/alpha/pull/9"))


def slot(*, sessions=SLOT_SESSIONS, time=(610.0, 4980.5), tokens=2029120.0, events=SLOT_EVENTS, busy=5400.0,
         kinds=ABSENT, by_model=ABSENT, spans=ABSENT) -> dict:
    """One issue's actuals slot in devagent's whole shape, the fields Gantry's reader drops included.

    `sessions` is (host, cwd_slug, session) rows; `time` is (operator_s, agent_wall_s), or None for
    null; `tokens` is the total, or None for null; `events` is (at, event, source) rows, or None for
    `milestones: null` (the events were not read, which is not `[]`); a row may go on with a `step` and
    a `revision` (devagent#1343), and has no key for one it does not give. `busy`, `kinds`, `spans` and
    `by_model` are `time.agent_busy_s`, `time.kinds` (#235), `time.spans` (#298) and `tokens.by_model`,
    each written as given, None as null, and no key for ABSENT: the default is an actuals 1.0 slot,
    which has none of the last three. They need a `time` and a `tokens` that are not null."""
    out = {
        "milestones": None if events is None else [dict(zip(("at", "event", "source", "step", "revision"), row))
                                                   for row in events],
        "sessions": [{"cwd_slug": cwd_slug, "host": host, "session": session}
                     for host, cwd_slug, session in sessions],
        "time": None if time is None else {
            "agent_busy_s": 5400.0, "agent_wall_s": time[1], "fallback_events": 0, "operator_events": 12,
            "operator_s": time[0], "returns_after_absence": 2},
        "tokens": None if tokens is None else {
            "main": tokens, "subagents": 0.0, "total": tokens,
            "raw": [{"cache_read": 0, "cache_write_1h": 0, "cache_write_5m": 0, "input": 3120,
                     "model": "(unknown)", "output": 41200}]},
    }
    for part, key, value in (("time", "agent_busy_s", busy), ("time", "kinds", kinds),
                             ("time", "spans", spans), ("tokens", "by_model", by_model)):
        if out[part] is not None:
            if value is ABSENT:
                out[part].pop(key, None)
            else:
                out[part][key] = copy.deepcopy(value)
    return out


def with_actuals(doc, slots, generated_at=ACTUALS_AT) -> dict:
    """A copy of `doc` as devagent writes it with an actuals file: the top-level `actuals` object
    naming the file's time (null when `generated_at` is None, as with no usable file), every
    project's `actuals` field (null) and `issues` list, and each issue's slot.

    `slots` is {(project, issue): a slot or None}; an issue it does not name gets null. A project
    with no `issues` list gets one entry per distinct issue of its nodes, in line order; devagent's
    own entries are kept. A key of `slots` that names no issue raises ValueError."""
    out = copy.deepcopy(doc)
    left = dict(slots)
    for proj in out["projects"]:
        if "issues" not in proj:
            nodes = sorted(proj["nodes"], key=lambda n: n["source_line"])
            proj["issues"] = [{"issue": issue} for issue in dict.fromkeys(
                n["issue"] for n in nodes if n["issue"] is not None)]
        for item in proj["issues"]:
            item["actuals"] = copy.deepcopy(left.pop((proj["project"], item["issue"]), None))
        proj["actuals"] = None
    if left:
        raise ValueError(f"the document holds no issue {sorted(left)[0]!r}")
    out["actuals"] = None if generated_at is None else {
        "actuals_version": "1.0", "generated_at": generated_at, "unassigned": []}
    return out


def facts(entry, stuck=None, checklist="absent", next_step=None, next_step_number=None) -> dict:
    """A copy of the `issues[]` entry `entry` with the four per-issue keys devagent writes on every
    entry (#202): `stuck` (null or {step, reason, since}), `checklist`, `next_step` and
    `next_step_number`. Pinned against the aggregator's own entries by test_portfolio_issue_facts."""
    out = copy.deepcopy(entry)
    out.update({"stuck": copy.deepcopy(stuck), "checklist": checklist, "next_step": next_step,
                "next_step_number": next_step_number})
    return out


def unavailable(doc, message, projects=None, *, cause=None) -> dict:
    """A copy of `doc` with one actuals_unavailable entry of `message`, with no line, per project
    named in `projects` (default: every project of the document, as devagent writes them). With
    `cause`, each entry also carries it after `message`, as devagent writes from schema 1.6.

    Each goes where devagent's report order puts it: after the earlier projects' entries and its
    own line-less ones, before its entries that have a line. A name the document lacks gets its
    entry at the end."""
    out = copy.deepcopy(doc)
    order = {p["project"]: i for i, p in enumerate(out["projects"])}
    report = out["parse_report"]
    for name in (list(order) if projects is None else projects):
        at = len(report)
        if name in order:
            for i, item in enumerate(report):
                rank = order.get(item["project"], len(order))
                if rank > order[name] or (rank == order[name] and item["source_line"] is not None):
                    at = i
                    break
        item = {"project": name, "source_line": None, "kind": ACTUALS_KIND, "message": message}
        if cause is not None:
            item["cause"] = cause
        report.insert(at, item)
    return out


def with_version(doc, version) -> dict:
    """A copy of `doc` with `schema_version` set to `version`."""
    out = copy.deepcopy(doc)
    out["schema_version"] = version
    return out


def without_actuals(doc) -> dict:
    """A copy of `doc` as devagent writes it of the same projects when its home has no actuals.json
    (#25): every issue's slot, every project's `actuals` and the top-level `actuals` null, and one
    actuals_unavailable entry per project (unavailable) with devagent's missing-file message, the
    file named as a committed fixture names it (sp.ACTUALS_PLACEHOLDER). Entries of that kind the
    document already holds are replaced, so a document with no actuals comes back equal.

    The demo's document without actuals is this over the committed sample document, never a file of
    its own: copy_samples(actuals=False) installs it, and a gated test
    (test_without_actuals_tool_matches_derived) holds it to what tools/sample_portfolio.py writes
    with --without-actuals."""
    out = copy.deepcopy(doc)
    for proj in out["projects"]:
        for item in proj["issues"]:
            item["actuals"] = None
        proj["actuals"] = None
    out["actuals"] = None
    out["parse_report"] = [entry for entry in out["parse_report"] if entry["kind"] != ACTUALS_KIND]
    return unavailable(out, ACTUALS_MISSING.format(path=sp.ACTUALS_PLACEHOLDER))


# --- document-carrying sources (#195) ---------------------------------------------------------
# A build-side test writes a WBS.md and, beside it, the portfolio document #12's build
# will read. A Source carries both: the bytes, and the nodes devagent reads from them.

# devagent v3.5.0 scripts/lib/portfolio.py: REASON_NO_WBS, and REASON_UNREADABLE with _err_detail's
# UnicodeDecodeError form (over the whole file).
NO_WBS_REASON = "the devdoc dir has no WBS.md"
UNREADABLE_REASON = "WBS.md could not be read: UnicodeDecodeError: {reason} at byte {start}"
# The no_devdoc_dir reasons (REASON_UNSET, REASON_ABSENT), for a samples copy whose config a test edits.
UNSET_REASON = "no devdoc dir is configured"
ABSENT_REASON = "the devdoc dir does not exist"


@dataclass(frozen=True)
class Source:
    text: bytes  # the WBS.md bytes write_site_tree writes
    nodes: tuple  # numbered node dicts, project()'s shape; ids are made again per document
    report: tuple  # (line, kind, message): entries of kinds auto_report does not write


@dataclass(frozen=True)
class NotRead:
    """A project devagent lists but does not read (#197): site_document writes it with no nodes."""
    status: str  # devagent's status: no_devdoc_dir, no_wbs or unreadable
    reason: str  # its status_reason, as devagent words it (UNSET_REASON ...)


def _decode_error(text):
    try:
        text.decode("utf-8")
    except UnicodeDecodeError as e:
        return e
    return None


def source(text, *nodes, start=1, report=()) -> Source:
    """A WBS.md text and devagent's reading of it: `nodes` as project() numbers
    them from `start`, and `report`'s (line, kind, message) entries of kinds
    auto_report does not write (near_miss_line, issue_not_id ...). A foreign
    depends_on entry's dep_unresolved is not one of them: site_document
    resolves it against the document the site is in."""
    if not isinstance(text, bytes):
        raise TypeError(f"source: the text is {type(text).__name__}, not bytes")
    made = tuple(project("_", *nodes, start=start)["nodes"])
    if made and _decode_error(text) is not None:
        raise ValueError("source: a WBS.md that is not UTF-8 is unreadable, so it has no nodes")
    report = tuple(tuple(entry) for entry in report)
    for _, kind, message in report:
        if _foreign_unresolved(kind, message):
            raise ValueError(f"source: site_document resolves foreign depends_on entries itself: {message!r}")
    return Source(text, made, report)


def fixture_source(name) -> Source:
    """A FIXTURE_SOURCES text: its bytes, written.json's nodes of project `name`,
    and that project's entries auto_report does not write (classified under `name`),
    less its foreign dep_unresolved entries (site_document resolves those)."""
    return _written_source(sp.WRITTEN, name, (sp.ROOT / sp.FIXTURE_SOURCES[name]).read_bytes())


# devagent's reading of each tree install() copies (#197): the 14 week_plan/*/gantry.toml folders and
# capacity/install, capacity/install_dep, keyed by path under tests/fixtures, with the pin it was made at
# and each input's sha256 (test_site_builder pins both). Made by running the pinned aggregator on each
# tree; never edited by hand. tools/week_plan_trees.py makes it, leaving out the actuals_unavailable
# entries (#213), and its --check compares (#206).
TREES = wpt.TREES


def tree_source(tree, site, text) -> Source:
    """`text` with devagent's reading of project `site` in the stored tree `tree` (TREES): its nodes,
    and its entries that are neither auto_report's nor a foreign dep_unresolved (dep_cycle ...)."""
    return _written_source(TREES, site, text, tree=tree)


def _written_source(path, name, text, tree=None) -> Source:
    """`text` with project `name`'s nodes in the committed document at `path` (in its tree `tree`
    when given), and its entries that are neither auto_report's nor a foreign dep_unresolved.

    An actuals_unavailable entry is left out too (#213): the documents made from a Source have no
    `actuals` key, and devagent writes that entry only beside the key. hp.unavailable adds it."""
    doc = _parsed(path)
    if tree is not None:
        if tree not in doc["trees"]:
            raise ValueError(f"{path.name} holds no tree {tree!r}")
        doc = doc["trees"][tree]
    (proj,) = [p for p in doc["projects"] if p["project"] == name]
    report = tuple((e["source_line"], e["kind"], e["message"]) for e in doc["parse_report"]
                   if e["project"] == name and not auto_entry(e, name)
                   and not _foreign_unresolved(e["kind"], e["message"]) and e["kind"] != ACTUALS_KIND)
    return Source(text, tuple(copy.deepcopy(proj["nodes"])), report)


# devagent's dep_unresolved texts for a foreign entry (scripts/lib/portfolio.py at the pin); they
# depend on the other projects of the document, not on the site's own text.
NOT_CONFIGURED = "depends_on '{raw}' names project '{target}', which is not configured"
NOT_READ = "depends_on '{raw}' names project '{target}', whose WBS was not read ({status})"
NO_SUCH_ISSUE = "depends_on '{raw}' matches no issue in project '{target}'"


def _foreign_unresolved(kind, message):
    return kind == "dep_unresolved" and ("' names project '" in message or "' matches no issue in project '" in message)


def foreign_report(projects) -> list[dict]:
    """devagent's dep_unresolved entries of the foreign depends_on entries of `projects`'
    read nodes, in document order: by the branches devagent takes (not configured, not
    read, no such issue)."""
    by_name, issues = {}, {}
    for p in projects:
        by_name.setdefault(p["project"], p)
        if p["status"] == "read":
            issues.setdefault(p["project"], set()).update(n["issue"] for n in p["nodes"] if n["issue"] is not None)
    out = []
    for p in projects:
        name = p["project"]
        for n in p["nodes"]:
            for entry in _dep_entries(n):
                ref = deps.classify(entry, name)
                if ref.kind != "foreign":
                    continue
                target = by_name.get(ref.site)
                if target is None:
                    message = NOT_CONFIGURED.format(raw=entry, target=ref.site)
                elif target["status"] != "read":
                    message = NOT_READ.format(raw=entry, target=ref.site, status=target["status"])
                elif ref.issue in issues.get(ref.site, ()):
                    continue
                else:
                    message = NO_SUCH_ISSUE.format(raw=entry, target=ref.site)
                out.append({"project": name, "source_line": n["source_line"], "kind": "dep_unresolved",
                            "message": message})
    return out


def sample_source(site, text=None) -> Source:
    """A read sample site as samples.json holds it: `text` (default: its WBS.md bytes,
    else a copy of them such as CRLF line ends) with the sample's nodes, and its
    entries that are neither auto_report's nor a foreign dep_unresolved."""
    if text is None:
        text = (sp.SAMPLES / site / "WBS.md").read_bytes()
    return _written_source(sp.SAMPLES_WRITTEN, site, text)


# A site whose one leaf is done, and one whose two leaves are held out by a cycle: no open work anywhere.
DONE_SITE = source(b"- [x] Done {issue: Issue-1}\n", node("Done", glyph="x", issue="Issue-1"))
HELD_SITE = source(b"- [ ] A {issue: Issue-1, depends_on: [Issue-2]}\n- [ ] B {issue: Issue-2, depends_on: [Issue-1]}\n",
                   node("A", issue="Issue-1", depends_on=["Issue-2"]),
                   node("B", issue="Issue-2", depends_on=["Issue-1"]),
                   report=((1, "dep_cycle", "dependency cycle: Issue-1 (line 1), Issue-2 (line 2)"),))


def _not_read(name, status, reason):
    return {"project": name, "status": status, "status_reason": reason, "nodes": []}


def _highest_id(doc):
    return max((int(n["id"][1:]) for p in doc["projects"] for n in p["nodes"] if n["id"][1:].isdigit()), default=0)


def _project_of(name, source, first):
    """(project, report rows) for `source` as project `name`, node ids n<first>, n<first + 1> ..."""
    if not isinstance(source, Source):
        raise TypeError(f"site {name!r}: {type(source).__name__} is not a Source; pass hp.source(text, *nodes) "
                        "or hp.fixture_source(a FIXTURE_SOURCES key), so the site carries its portfolio document")
    error = _decode_error(source.text)
    if error is not None:
        return _not_read(name, "unreadable", UNREADABLE_REASON.format(reason=error.reason, start=error.start)), []
    ids = {n["id"]: f"n{i}" for i, n in enumerate(source.nodes, start=first)}
    nodes = [{**copy.deepcopy(n), "id": ids[n["id"]], "parent": ids.get(n["parent"])} for n in source.nodes]
    for n in nodes:  # a stored tree's nodes (TREES) carry no typed est; devagent's reading of their meta
        if "est" not in n:
            n["est"] = est_of(n["meta"])
    return {"project": name, "status": "read", "status_reason": None, "nodes": nodes}, \
        [(name, *entry) for entry in source.report]


def site_document(sites) -> dict:
    """The portfolio document over `sites`, {name: Source | None | NotRead} in config order:
    None is devagent's no_wbs project, a NotRead the project it lists with that status and
    reason, a text that is not UTF-8 its unreadable one, any other Source a read project;
    ids n<N> are unique across the document. Any other value raises _project_of's TypeError."""
    projects, report = [], []
    for name, value in sites.items():
        if value is None:
            projects.append(_not_read(name, "no_wbs", NO_WBS_REASON))
            continue
        if isinstance(value, NotRead):
            projects.append(_not_read(name, value.status, value.reason))
            continue
        made, rows = _project_of(name, value, 1 + sum(len(p["nodes"]) for p in projects))
        projects.append(made)
        report += rows
    doc = document(*projects, report=report)
    doc["parse_report"] += foreign_report(projects)
    return doc


def append_project(doc, name, source) -> dict:
    """A copy of `doc` with one more project `name` of `source`, after the others;
    its ids continue from the document's highest n<N>. Every project's foreign
    dep_unresolved entries are resolved again, since the new project can answer them."""
    out = copy.deepcopy(doc)
    made, rows = _project_of(name, source, _highest_id(out) + 1)
    out["projects"].append(made)
    out["parse_report"] += auto_report(made) + [
        {"project": p, "source_line": line, "kind": kind, "message": message} for p, line, kind, message in rows]
    return refresh_foreign(out)


def document_path(copy) -> Path:
    """The portfolio document of `copy`: beside its devagent config in an install() copy or a
    write_site_tree folder (copy/devagent.toml, #197), else where the aggregator writes it in a
    samples copy."""
    copy = Path(copy)
    if (copy / "devagent.toml").is_file():
        return copy / DOC_NAME
    return copy.joinpath(sp.OUT, *sp.DOCUMENT)


def rewrite_document(copy, fn):
    """Replace the portfolio document of `copy` (document_path: an install() copy, a write_site_tree
    folder or a samples copy) with fn(the parsed document), for a test that edits the copy's WBS.md or
    config (#195, #197); an edit that changes nothing fails."""
    copy = Path(copy)
    path = document_path(copy)
    before = path.read_bytes()
    new = fn(json.loads(before.decode("utf-8")))
    assert new is not None, "rewrite_document: fn returned None"
    after = sp.dumps(new)
    assert after != before, "rewrite_document: the document did not change"
    path.write_bytes(after)
    settle_wbs(copy)  # the aggregator re-ran after the test's edit (#205)


def append_not_read(doc, name, status, reason) -> dict:
    """A copy of `doc` with a project `name` devagent lists but does not read (`status`, `reason`)
    after the others, its foreign dep_unresolved entries resolved again."""
    out = copy.deepcopy(doc)
    out["projects"].append(_not_read(name, status, reason))
    return refresh_foreign(out)


def refresh_foreign(doc) -> dict:
    """`doc` with its foreign dep_unresolved entries resolved again over its projects as they now are."""
    kept = [e for e in doc["parse_report"] if not _foreign_unresolved(e["kind"], e["message"])]
    doc["parse_report"] = kept + foreign_report(doc["projects"])
    return doc


# Two WBS texts written.json does not hold, described node by node: (source, first line, nodes).
DESCRIBED = {
    "heuristic": ("tests/fixtures/attention/heuristic.md", 2, (
        node("Epic one", node("First", issue="Issue-2"), node("Second", issue="Issue-3"), issue="Issue-1"),
        node("Epic four", node("Skipped", glyph="-", issue="Issue-5"), node("After a skip", issue="Issue-6"),
             issue="Issue-4"),
        node("Epic seven", node("Done", glyph="x", issue="Issue-8"), node("After a done", issue="Issue-9"),
             issue="Issue-7"),
        node("Top-level leaf", issue="Issue-10"),
        node("Epic eleven", node("A row", node("Under the row", issue="Issue-13"), issue="Issue-12"),
             issue="Issue-11"),
    )),
    "all-estimated": ("tests/fixtures/inputs/all-estimated.md", 3, (
        node("Frame", node("Posts", issue="Issue-2", est="6h"),
             node("Beams", issue="Issue-3", est="1d", depends_on=["Issue-2"]), issue="Issue-1"),
        node("Roof", node("Rafters", issue="Issue-5", est="4h", depends_on=["Issue-3"]),
             node("Tiles", issue="Issue-6", est="2h"), issue="Issue-4"),
    )),
}


def described_site(which, name="alpha"):
    _, start, nodes = DESCRIBED[which]
    return site(*nodes, name=name, start=start)


def sample_site(site):
    """SiteData of one sample site, as the committed sample document holds it."""
    return site_of(sample_doc(), site)
