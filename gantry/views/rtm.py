"""The requirements traceability matrix (#73): rtm.html and rtm.csv.

rtm_model turns a full build's BuildResult into one plain-data model (dict,
list, str, int, bool and None only), built field by field: no Requirement or
ReportEntry source, no path, no business requirement's text. The page, its
embedded data and the CSV are rendered from that model only, so the cut, the
fail-closed rule and the served word have one definition. Reads no file.

docs/rtm.md states the page and the CSV.
"""

import csv
from io import StringIO

from gantry import render
from gantry import verification as verification_mod
from gantry.links import leaf_href, page_href
from gantry.render import Markup, embed_json, esc, fill, stamp_html
from gantry.requirements import LAYERS
from gantry.sites import shown
from gantry.stamp import public_text
from gantry.trace import INSTALLATION_SCOPE
from gantry.views import nav
from gantry.views.worksite import NO_ISSUE_ID, STATE_MARKS, _script, scope_qualifier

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
# An ID left unresolved because the file that would define it (a requirements file or the
# portfolio file) could not be read: not worded as a mistyped ID.
FILE_NOT_READ = "its file was not read"
NOT_READ_MISSES = ("unreadable", "portfolio_unreadable")
FAILING_UNDEFINED = "names no requirement that takes a verification state"
UNTRACED, ALL_SITES = "untraced", "All sites"
LEAVES_NOT_READ = "leaves of {sites} not read: they are not listed"
# A site's requirements file read with report entries: a line the reader dropped has no row.
REPORTED = "its requirements file has {count}: a line the reader dropped has no row; the site's page lists them"
REPORTED_PAGE = "its requirements file has {count}: a line the reader dropped has no row; the site was not built"
NONE_READ = "no requirement was read from its requirements file"
FILTERS = (("all", "All"), ("unserved", "Unserved"), (verification_mod.UNVERIFIED, "Unverified"),
           (verification_mod.FAILING, "Failing"), (verification_mod.NOT_READ, "Results not read"))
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
            "state": verification_mod.FAILING, "state_word": verification_mod.STATE_WORDS[verification_mod.FAILING],
            "notes": [], "below": ""}
    base.update(cells)
    return base


def _requirement_row(reader, site, r) -> dict:
    key = str(r.id)
    leaves = reader.serving(site, key)
    served, served_text = _served(r, leaves, reader.result.sites_not_read)
    state, word, found = reader.state(key)
    cells = {}
    if found is not None:
        files = reader.verification.files
        cells = {"tests": [_test(c, files) for c in found.tests], "notes": list(found.notes),
                 "below": found.contributions.text if found.contributions else ""}
    return _row("requirement", site, id=key, ids=[key], text=r.text,
                needed_by=list(reader.needed_by.get(key, ())),
                refines=[str(r.refines)] if r.refines is not None else [],
                refined_by=list(reader.refined_by.get(key, ())), leaves=leaves,
                served=served, served_text=served_text, unserved=served in ("unserved", "unknown"),
                state=state, state_word=word, **cells)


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
        out.append(_row("unlinked", site, text=verification_mod.unlinked_note(sv.unlinked_errors)))
    return out


def _sections(reader) -> list:
    catalog, roots = reader.catalog, reader.result.roots
    sections = []
    for site in reader.order:
        rows, not_read, reason, reported = [], None, None, None
        if catalog.in_trace(site):
            rs = catalog.sets[site]
            unreadable = [e for e in rs.report if e.kind == "unreadable"]
            if unreadable:
                reason = public_text(unreadable[0].message, roots)
                not_read = REQUIREMENTS_NOT_READ.format(reason=reason)
            entries = sum(1 for e in rs.report if e.kind != "unreadable")
            if entries:
                count = "1 report entry" if entries == 1 else f"{entries} report entries"
                built = site in reader.result.pages
                reported = {"text": (REPORTED if built else REPORTED_PAGE).format(count=count),
                            "href": page_href(site, from_top=True) if built else None}
            reqs = sorted(rs.requirements.values(), key=lambda r: (_RANK[r.layer], r.id.number))
            rows = [_requirement_row(reader, site, r) for r in reqs]
            if not rows and not_read is None:
                not_read = NONE_READ
        rows += _failure_rows(reader, site, bool(rows))
        if catalog.in_trace(site) or rows:
            sections.append({"site": site, "shown": shown(site), "not_read": not_read, "not_read_reason": reason,
                             "reported": reported, "rows": rows})
    return sections


def _leaf_rows(reader) -> list:
    """D10: every leaf naming a requirement, and every untraced leaf, WBS order within config order."""
    br = reader.catalog.br_namespace
    out = []
    for site, trace in reader.result.traces.items():
        untraced = set(trace.report.untraced or ())
        unresolved = {}
        for key, _, rid, _ in trace.unresolved:
            word = FILE_NOT_READ if reader.catalog.miss.get(rid.namespace) in NOT_READ_MISSES else NO_REQUIREMENT
            unresolved.setdefault(key, []).append({"id": str(rid), "state": None, "word": word})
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
            ids += unresolved.get(found.key, [])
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
    leaves = _leaf_rows(reader)
    decided = result.verification is not None
    listed = {section["site"] for section in sections} | {leaf["site"] for leaf in leaves}
    return {
        "served_head": f"{SERVED_HEAD} ({qualifier})" if qualifier else SERVED_HEAD,
        "decided": decided,
        "not_read": list(not_read),
        "verification_error": result.verification_error,
        # the site select's options: every site with a section or a leaf row, config order
        "sites": [{"site": site, "shown": shown(site)} for site in reader.order if site in listed],
        "unread": _unread(result),
        "unread_count": len(result.verification.unread) if decided else 0,
        "failing_undefined": sum(len(sv.failing_undefined) for sv in result.verification.sites.values())
        if decided else 0,
        "sections": sections,
        "empty": None if any(reader.catalog.in_trace(site) for site in reader.order) else NO_REQUIREMENTS,
        "leaves": leaves,
        "leaf_note": LEAVES_NOT_READ.format(sites=", ".join(shown(name) for name in not_read)) if not_read else None,
    }


# --- the page (D13) ----------------------------------------------------------------
# Every value from a file reaches the page through esc(), or as the model in #gantry-data
# through embed_json(); every other fragment below is Gantry's own text.

UNREAD_HEADING, REQUIREMENTS_HEADING, LEAVES_HEADING = "Results files not read", "Requirements", "Leaves"
LEAF_HEADER = ("Site", "Issue", "Title", "State", "Requirements")
SITE_LABEL = "Site"


def _ul(items_html) -> str:
    """Already-escaped list items as a list, or nothing."""
    return "<ul>" + "".join(f"<li>{item}</li>" for item in items_html) + "</ul>" if items_html else ""


def _list(items) -> str:
    """Escaped items as a list, or nothing."""
    return _ul([esc(item) for item in items])


def leaf_text(leaf) -> str:
    """A serving leaf as the page and the CSV write it: "{site} {issue}: {title} ({state}, {how})"."""
    return f"{leaf['site']} {leaf['issue']}: {leaf['title']} ({leaf['state']}, {leaf['how']})"


def shown_test(test) -> str:
    """A test as the page and the CSV write it (D14): parts with nothing to say are left out."""
    parts = [test["file"], test["outcome"]]
    if test["time"]:
        parts.append("run " + test["time"])
    if test["commit"]:
        parts.append("commit " + test["commit"])
    classname = f" [{test['classname']}]" if test["classname"] else ""
    return f"{test['name']}{classname} ({', '.join(parts)})"


def id_text(entry) -> str:
    """A leaf's requirement ID with its word, or the ID alone (a business requirement)."""
    return f"{entry['id']} ({entry['word']})" if entry["word"] else entry["id"]


def _leaf_link(leaf, text) -> str:
    """text, linked to the leaf when its site's page was written."""
    if leaf["href"] is None:
        return esc(text)
    return f'<a href="{esc(leaf["href"])}">{esc(text)}</a>'


def _ids_html(ids) -> str:
    """IDs, each kept whole on its line (an ID breaks at its hyphen otherwise)."""
    return ", ".join(f'<span class="id">{esc(rid)}</span>' for rid in ids)


def _row_html(row) -> str:
    leaves = _ul([_leaf_link(leaf, leaf_text(leaf)) for leaf in row["leaves"]])
    head = (f'<td>{esc(", ".join(row["ids"]))}</td><td>{esc(row["text"])}</td>'
            + "".join(f"<td>{_ids_html(row[key])}</td>" for key in ("needed_by", "refines", "refined_by")))
    tail = "".join(f"<td>{esc(cell)}</td>" for cell in (row["state_word"], "; ".join(row["notes"]), row["below"]))
    cls = ' class="unserved"' if row["unserved"] else ""
    return (f'<tr data-site="{esc(row["site"])}" data-state="{esc(row["state"])}"{cls}>{head}'
            f'<td>{leaves}</td><td>{esc(row["served_text"])}</td>'
            f'<td>{_list([shown_test(t) for t in row["tests"]])}</td>{tail}</tr>')


def _section_html(section, served_head) -> str:
    head = list(CSV_HEADER[:11])
    head[6] = served_head
    line = f'<p class="label not-read">{esc(section["not_read"])}</p>' if section["not_read"] else ""
    if section["reported"]:
        line += f'<p class="label not-read">{_leaf_link(section["reported"], section["reported"]["text"])}</p>'
    rows = "".join(_row_html(row) for row in section["rows"])
    table = ""
    if rows:
        cells = "".join(f"<th>{esc(cell)}</th>" for cell in head)
        table = f'<table class="req-table"><thead><tr>{cells}</tr></thead><tbody>{rows}</tbody></table>'
    return f'<section data-site="{esc(section["site"])}"><h3>{esc(section["shown"])}</h3>{line}{table}</section>'


def _leaf_row_html(leaf) -> str:
    # D10: an untraced leaf reads untraced, after any ID it names that names nothing.
    words = [id_text(i) for i in leaf["ids"]] + ([UNTRACED] if leaf["untraced"] else [])
    ids = _list(words) if leaf["ids"] else esc("".join(words))
    title = _leaf_link(leaf, leaf["title"])
    cls = ' class="untraced"' if leaf["untraced"] else ""
    cells = (f"<td>{esc(leaf['site'])}</td><td>{esc(leaf['issue'])}</td><td>{title}</td>"
             f"<td>{esc(leaf['state'])}</td><td>{ids}</td>")
    return f'<tr data-site="{esc(leaf["site"])}"{cls}>{cells}</tr>'


def _buttons(control, filters, counts, disabled=()) -> str:
    out = []
    for value, text in filters:
        off = value in disabled
        pressed = "true" if value == "all" else "false"
        count = "" if off else str(counts[value])
        attrs = " disabled" if off else ""
        out.append(f'<button type="button" class="gone" data-control="{esc(control)}" data-value="{esc(value)}" '
                   f'aria-pressed="{pressed}"{attrs}>{esc(text)} <span class="count">{esc(count)}</span></button>')
    return '<p class="filters">' + "".join(out) + "</p>"


def _req_counts(rows) -> dict:
    counts = {"all": len(rows), "unserved": sum(1 for r in rows if r["unserved"])}
    for value, _ in FILTERS[2:]:
        counts[value] = sum(1 for r in rows if r["state"] == value)
    return counts


def _body(model) -> str:
    rows = [row for section in model["sections"] for row in section["rows"]]
    unread = model["unread"]
    unread_html = _list(unread["labels"]) or f"<p>{esc(unread['text'])}</p>"
    options = [f'<option value="">{esc(ALL_SITES)}</option>']
    options += [f'<option value="{esc(s["site"])}">{esc(s["shown"])}</option>' for s in model["sites"]]
    select = (f'<p><select class="gone" data-control="site" aria-label="{esc(SITE_LABEL)}">{"".join(options)}'
              "</select></p>")
    disabled = () if model["decided"] else tuple(value for value, _ in FILTERS[2:])
    sections = "".join(_section_html(section, model["served_head"]) for section in model["sections"])
    empty = f"<p>{esc(model['empty'])}</p>" if model["empty"] else ""
    leaves = model["leaves"]
    leaf_counts = {"all": len(leaves), "untraced": sum(1 for leaf in leaves if leaf["untraced"])}
    note = f'<p class="label">{esc(model["leaf_note"])}</p>' if model["leaf_note"] else ""
    leaf_head = "".join(f"<th>{esc(cell)}</th>" for cell in LEAF_HEADER)
    leaf_rows = "".join(_leaf_row_html(leaf) for leaf in leaves)
    return (f'<p class="label"><a href="{esc(CSV_FILE)}">{esc(CSV_LINK)}</a></p>'
            f'<section id="unread"><h2>{esc(UNREAD_HEADING)}</h2>{unread_html}</section>{select}'
            f'<section id="requirements"><h2>{esc(REQUIREMENTS_HEADING)}</h2>{empty}'
            f'{_buttons("req-filter", FILTERS, _req_counts(rows), disabled)}{sections}</section>'
            f'<section id="leaves"><h2>{esc(LEAVES_HEADING)}</h2>{note}'
            f'{_buttons("leaf-filter", LEAF_FILTERS, leaf_counts)}'
            f'<table class="leaf-table"><thead><tr>{leaf_head}</tr></thead><tbody>{leaf_rows}</tbody></table>'
            "</section>")


def render_rtm(model, stamp, *, sample) -> str:
    """rtm.html from the model alone (D2): every row present with scripts off. `sample` is whether
    the build is in sample mode, for the stamp."""
    return fill(render.asset("templates/rtm.html"), NAV_CSS=nav.css(), TITLE=TITLE,
                STAMP=stamp_html(stamp, sample=sample, from_top=True),
                BODY=Markup(_body(model)), DATA=embed_json(model), PAGE_JS=_script("static/rtm.js"))


# --- the CSV (D14) ------------------------------------------------------------------


def neutralise(cell: str) -> str:
    """A cell a spreadsheet would read as a formula, prefixed with ' so it reads as text."""
    if cell[:1] in ("\t", "\r") or cell.lstrip(" ")[:1] in ("=", "+", "-", "@"):
        return "'" + cell
    return cell


def _csv_cells(row) -> list:
    return [row["id"], row["text"], "; ".join(row["needed_by"]), "; ".join(row["refines"]),
            "; ".join(row["refined_by"]), "; ".join(leaf_text(leaf) for leaf in row["leaves"]),
            row["served_text"], "; ".join(shown_test(t) for t in row["tests"]), row["state_word"],
            "; ".join(row["notes"]), row["below"]]


def rtm_csv(model) -> bytes:
    """rtm.csv from the model alone (D2): one requirement per row, RFC 4180, UTF-8 with a BOM,
    every cell neutralised at the one write call."""
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    totals = ([str(model["failing_undefined"]), str(model["unread_count"])] if model["decided"]
              else [NOT_DECIDED, NOT_DECIDED])
    records = [list(CSV_HEADER)] + [_csv_cells(row) + totals for section in model["sections"]
                                    for row in section["rows"] if row["kind"] == "requirement"]
    writer.writerows([neutralise(cell) for cell in record] for record in records)
    return b"\xef\xbb\xbf" + buffer.getvalue().encode("utf-8")
