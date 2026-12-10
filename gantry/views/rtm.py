"""The requirements traceability matrix (#73): rtm.html and rtm.csv.

rtm_model turns a full build's BuildResult into one plain-data model (dict,
list, str, int, bool and None only), built field by field: no Requirement or
ReportEntry source, no path, no business requirement's text. The page, its
embedded data and the CSV are rendered from that model only, so the cut, the
fail-closed rule and the served word have one definition. Reads no file.

docs/rtm.md states the page and the CSV.
"""

from gantry import verification as verification_mod
from gantry.links import leaf_href
from gantry.requirements import LAYERS
from gantry.sites import shown
from gantry.stamp import public_text
from gantry.trace import INSTALLATION_SCOPE
from gantry.views.worksite import NO_ISSUE_ID, STATE_MARKS, scope_qualifier

PAGE, CSV_FILE = "rtm.html", "rtm.csv"
TITLE = "Requirements traceability matrix"
LINK = (TITLE, PAGE)
NOT_BUILT = "RTM not built: {reason}"
CSV_LINK, NAME_SHOWN = "Download as CSV", 200
SERVED, UNSERVED, SERVED_HEAD = "served", "unserved", "Served"
UNKNOWN = "unknown: {sites} not read"
CONSTRAINT = "no serving leaf (a constraint)"
NOT_DECIDED = "not decided"
NOT_DECIDED_LINE = "verification states not decided: {reason}"
UNREAD_NONE = "every results file was read"
NO_RESULTS = "no results file is configured"
REQUIREMENTS_NOT_READ = "requirements file not read: {reason}"
NO_REQUIREMENTS = "This installation has no requirements: no site is in the trace."
NO_REQUIREMENT = "names no requirement"
FAILING_UNDEFINED = "names no requirement that takes a verification state"
UNTRACED, ALL_SITES = "untraced", "All sites"
LEAVES_NOT_READ = "leaves of {sites} not read: they are not listed"
FILTERS = (("all", "All"), ("unserved", "Unserved"), ("unverified", "Unverified"),
           ("failing", "Failing"), ("results_not_read", "Results not read"))
LEAF_FILTERS = (("all", "All"), ("untraced", "Untraced"))
CSV_HEADER = ("ID", "Requirement", "Needed by", "Refines", "Refined by", "Serving leaves",
              "Served", "Tests", "Verification", "Notes", "Below it",
              "Failing tests naming no requirement", "Unread results files")

NOT_DECIDED_STATE = "not_decided"
ELLIPSIS = "..."
TIME_NOTES = {"timestamp_no_zone": " (no zone)", "file_mtime": " (file time)"}
_RANK = {layer: n for n, layer in enumerate(LAYERS)}


def shown_name(text: str) -> str:
    """A test's classname or name as the RTM shows it: whole up to NAME_SHOWN characters, else cut (D7)."""
    return text if len(text) <= NAME_SHOWN else text[:NAME_SHOWN] + ELLIPSIS


def _test(case, files) -> dict:
    facts = files.get(case.file)
    run = facts.run if facts is not None else None
    when = ""
    if run is not None and run.time:
        when = run.time + TIME_NOTES.get(run.time_source, "")
    return {"classname": shown_name(case.classname), "name": shown_name(case.name), "file": case.file,
            "outcome": case.outcome, "time": when, "commit": (run.commit or "") if run is not None else ""}


class _Reader:
    """The result's facts the model reads, each map built once (U6)."""

    def __init__(self, result):
        if result.catalog is None:
            raise ValueError("rtm_model needs a full build's result: it holds no catalog")
        self.result = result
        self.catalog = result.catalog
        self.verification = result.verification
        self.order = [site.name for site in result.sites]
        self.leaves = {name: {leaf.key: leaf for leaf in inputs.data.leaves}
                       for name, inputs in result.inputs.items()}
        reqs = self.catalog.requirements
        self.needed_by, self.refined_by = {}, {}
        for key, r in reqs.items():
            if r.refines is not None:
                self.refined_by.setdefault(str(r.refines), []).append(key)
            for need in r.needs:
                self.needed_by.setdefault(str(need), []).append(key)

    def state(self, key) -> tuple[str, str, object]:
        """(state key, its word, ReqState or None): not decided when it cannot be told (D6)."""
        found = None if self.verification is None else self.verification.requirements.get(key)
        if found is None:
            return NOT_DECIDED_STATE, NOT_DECIDED, None
        return found.state, verification_mod.STATE_WORDS[found.state], found

    def href(self, site, key):
        return leaf_href(site, key, from_top=True) if site in self.result.pages else None

    def leaf(self, site, key) -> dict:
        found = self.leaves[site][key]
        return {"site": site, "key": key, "issue": found.issue or NO_ISSUE_ID, "title": found.title,
                "state": STATE_MARKS.get(found.state, found.state), "href": self.href(site, key)}

    def serving(self, site, key) -> list:
        """D4: site's own serving leaves first, then each other traced site's, in config order."""
        others = [site] if site in self.result.traces else []
        others += [name for name in self.result.traces if name != site]
        found = []
        for other in others:
            for s in self.result.traces[other].serving.get(key, ()):
                found.append({**self.leaf(other, s.leaf), "how": s.how})
        return found


def _served(r, leaves, not_read) -> tuple[str, str]:
    """D5: (kind, word)."""
    if leaves:
        return "served", SERVED
    if r.layer == "CON":
        return "constraint", CONSTRAINT
    if not_read:
        return "unknown", UNKNOWN.format(sites=", ".join(shown(name) for name in not_read))
    return "unserved", UNSERVED


def _row(kind, site, **cells) -> dict:
    base = {"kind": kind, "site": site, "id": "", "ids": [], "text": "", "needed_by": [], "refines": [],
            "refined_by": [], "leaves": [], "served": None, "served_text": "", "unserved": False, "tests": [],
            "state": "failing", "state_word": verification_mod.STATE_WORDS[verification_mod.FAILING],
            "notes": [], "below": ""}
    base.update(cells)
    return base


def _requirement_row(reader, site, r) -> dict:
    key = str(r.id)
    leaves = reader.serving(site, key)
    served, served_text = _served(r, leaves, reader.result.sites_not_read)
    state, word, found = reader.state(key)
    files = reader.verification.files if reader.verification is not None else {}
    return _row("requirement", site, id=key, ids=[key], text=r.text,
                needed_by=list(reader.needed_by.get(key, ())),
                refines=[str(r.refines)] if r.refines is not None else [],
                refined_by=list(reader.refined_by.get(key, ())), leaves=leaves,
                served=served, served_text=served_text, unserved=served in ("unserved", "unknown"),
                tests=[_test(c, files) for c in found.tests] if found is not None else [],
                state=state, state_word=word, notes=list(found.notes) if found is not None else [],
                below=found.contributions.text if found is not None and found.contributions else "")


def _failure_rows(reader, site, has_rows) -> list:
    """D8's rows, then, for a section with no requirement row, its unlinked errors as one row."""
    if reader.verification is None:
        return []
    sv = reader.verification.sites.get(site)
    if sv is None:
        return []
    files = reader.verification.files
    out = [_row("failing_undefined", site, ids=[str(rid) for rid in c.ids], text=FAILING_UNDEFINED,
                tests=[_test(c, files)]) for c in sv.failing_undefined]
    if not has_rows and sv.unlinked_errors:
        n = sv.unlinked_errors
        text = verification_mod.NOTE_UNLINKED_ONE if n == 1 else verification_mod.NOTE_UNLINKED.format(n=n)
        out.append(_row("unlinked", site, text=text))
    return out


def _sections(reader) -> list:
    catalog, roots = reader.catalog, reader.result.roots
    sections = []
    for site in reader.order:
        rows, not_read = [], None
        if catalog.in_trace(site):
            rs = catalog.sets[site]
            unreadable = [e for e in rs.report if e.kind == "unreadable"]
            if unreadable:
                not_read = REQUIREMENTS_NOT_READ.format(reason=public_text(unreadable[0].message, roots))
            reqs = sorted((r for r in rs.requirements.values() if r.layer != "BR"),
                          key=lambda r: (_RANK[r.layer], r.id.number))
            rows = [_requirement_row(reader, site, r) for r in reqs]
        rows += _failure_rows(reader, site, bool(rows))
        if catalog.in_trace(site) or rows:
            sections.append({"site": site, "shown": shown(site), "not_read": not_read, "rows": rows})
    return sections


def _leaf_rows(reader) -> list:
    """D10: every leaf naming a requirement, and every untraced leaf, WBS order within config order."""
    br = reader.catalog.br_namespace
    out = []
    for site, trace in reader.result.traces.items():
        untraced = set(trace.report.untraced or ())
        unresolved = {}
        for key, _, rid, _ in trace.unresolved:
            unresolved.setdefault(key, []).append(str(rid))
        for found in reader.result.inputs[site].data.leaves:
            if "satisfies" not in found.meta and found.key not in untraced:
                continue
            ids = []
            for rid in trace.leaf_ids.get(found.key, ()):
                if rid.namespace == br:
                    ids.append({"id": str(rid), "state": None, "word": None})
                else:
                    state, word, _ = reader.state(str(rid))
                    ids.append({"id": str(rid), "state": state, "word": word})
            ids += [{"id": rid, "state": None, "word": NO_REQUIREMENT} for rid in unresolved.get(found.key, ())]
            out.append({**reader.leaf(site, found.key), "ids": ids, "untraced": found.key in untraced})
    return out


def _unread(result) -> dict:
    """D11: the unread files' labels, or the one line that stands for them."""
    verification = result.verification
    if verification is None:
        return {"labels": [], "text": NOT_DECIDED_LINE.format(reason=result.verification_error or "not run")}
    if not verification.files:
        return {"labels": [], "text": NO_RESULTS}
    labels = [entry.file for entry in verification.unread]
    return {"labels": labels, "text": None if labels else UNREAD_NONE}


def rtm_model(result) -> dict:
    """The matrix of a full build's result, as plain data (D2). Raises ValueError for a
    result build_all did not make (no catalog)."""
    reader = _Reader(result)
    not_read = result.sites_not_read
    qualifier = scope_qualifier(INSTALLATION_SCOPE, tuple(shown(name) for name in not_read)) if result.traces else ""
    sections = _sections(reader)
    decided = result.verification is not None
    return {
        "title": TITLE,
        "served_head": f"{SERVED_HEAD} ({qualifier})" if qualifier else SERVED_HEAD,
        "decided": decided,
        "unread": _unread(result),
        "unread_count": len(result.verification.unread) if decided else 0,
        "failing_undefined": sum(len(sv.failing_undefined) for sv in result.verification.sites.values())
        if decided else 0,
        "sections": sections,
        "empty": None if any(reader.catalog.in_trace(site) for site in reader.order) else NO_REQUIREMENTS,
        "leaves": _leaf_rows(reader),
        "leaf_note": LEAVES_NOT_READ.format(sites=", ".join(shown(name) for name in not_read)) if not_read else None,
    }
