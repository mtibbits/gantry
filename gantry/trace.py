"""The trace: `satisfies:` read from parsed leaves and joined, per site, with
the requirements catalog (#19). docs/requirements-format.md states the rules.

A leaf's `satisfies:` is read from the parsed leaf's `meta` through
gantry.model.meta_values, and each entry through gantry.requirements.parse_id
with no default namespace: there is one reading of a meta value and one ID
grammar. This module never reads WBS.md: the leaves are devagent's reading
(gantry/portfolio_json.py, #12).

load_catalog reads every in-trace site's requirements file and, when
portfolio_file is set, the portfolio file's business requirements, once per
build. build_site_trace returns one SiteTrace per site: each leaf's IDs, the
leaves serving each requirement (direct or indirect), the site's use cases
and its TraceReport. In a full build, build_installation_trace widens every
SiteTrace with the leaves of other sites that serve its requirements (#21);
sites_not_read names the sites whose leaves could not be counted.
page_trace binds a SiteTrace to the worksite page's `trace` data (#20)
and computes each row's path there, through gantry.path (#77, #136),
page_verification binds #72's Verification to its `verification` data (#74),
and counts_line gives the build's `trace <site>:` line
from those. This module renders and prints nothing.

Identifiers: requirement maps (`serving`, `use_cases`, Catalog.requirements,
Catalog.flows) are keyed by `str(ReqId)`; `leaf_ids` by leaf key; Catalog.sets
and Catalog.link_report by namespace. Every sequence of IDs holds `ReqId`,
except TraceReport.unserved, which lists `str(ReqId)`.

Decisions:
- D1 the reader's `undefined_link` entries are carried into `undefined`,
  beside this module's `undefined_cross_link` and `undefined_id`.
- D2 entries that belong to no site stay on the Catalog: the portfolio
  file's own entries (`portfolio_report`) and links from a business
  requirement (`link_report[br_namespace]`).
- D3 `site` is the site's name, its namespace; `leaves` are in WBS order.
- D4 `unserved` and `untraced` are None for a site not in the trace.
- D5 `leaf_ids` holds every leaf, skipped included, naming at least one ID
  that resolves; `serving` keys are in catalog order.
- D6 a repeated entry on one leaf counts once, unreported.
- D7 a cycle within one file is the reader's; this module reports a cycle
  spanning namespaces once, at the member first in catalog order.
- D8 a key equal to a known namespace is reported as a probable unbracketed
  list only when it is the key directly after `satisfies`, in the leaf's
  key order, and `satisfies` is not a bracketed list (#114); one after
  `objective:` is objective_ids' to report (#79).
- D9 a leaf's `objective:` (#79) names IDs of its `satisfies:`; each serving
  entry is gating unless only those IDs reach the requirement. An entry not in
  `satisfies:`, or malformed, is reported and ignored.

Report entries are gantry.requirements.ReportEntry. An entry about a leaf has
source LEAF_SOURCE and the leaf's line; one about a requirement has its
source and line. Messages name namespaces, IDs and keys, never a path.
"""

from dataclasses import dataclass, replace

from gantry import requirements
from gantry.deps import foreign_waits
from gantry.inputs import site_items
from gantry.links import id_href, leaf_href
from gantry.model import meta_scalar, meta_values
from gantry.path import ReqPath, SplitPath, build_paths, split_paths
from gantry.portfolio_file import PORTFOLIO_LABEL, Portfolio, PortfolioEntry, read_portfolio_file
from gantry.requirements import (PROJECT_LAYERS, ReportEntry, ReqId, Requirement, RequirementSet, in_trace_sites,
                                 parse_id, read_requirements)
from gantry.sites import NO_LEAVES, shown
from gantry.verification import SITE_REPORT_KINDS, UNVERIFIED

UNSERVED_SCOPE = "site"  # a --site build, and build_site_trace alone: only this site's leaves are counted
INSTALLATION_SCOPE = "installation"  # a full build (#21): every read site's leaves are counted
LEAF_SOURCE = "WBS.md"
FOREIGN_SOURCE = "{site} WBS.md"  # an entry about another site's leaf (#21)
TRACE_KINDS = ("malformed_satisfies", "unbracketed_list", "malformed_objective", "unmatched_objective",
               "unbracketed_objective", "miscased_objective", "objective_not_on_leaf", "undefined_cross_link",
               "undefined_id")
FIELDS = {  # TraceReport entry field -> the kinds it holds
    "unreadable": ("unreadable",),
    "malformed": ("malformed_item", "malformed_meta", "malformed_link", "malformed_comment", "malformed_satisfies",
                  "unbracketed_list", "malformed_objective", "unmatched_objective", "unbracketed_objective",
                  "miscased_objective", "objective_not_on_leaf"),
    "duplicate": ("duplicate_id",),
    "misplaced": ("misplaced",),
    "cycle": ("refines_cycle",),
    "undefined": ("undefined_link", "undefined_cross_link", "undefined_id"),
}
MESSAGES = {
    "malformed_satisfies": "satisfies entry {entry!r} is not a full requirement ID (<namespace>:<code>-<n>); "
                           "it is ignored",
    "unbracketed_list": "key {key!r} is a namespace: satisfies looks like an unbracketed list, which splits at "
                        "its first comma; write satisfies: [a:X, b:Y]",
    # A leaf's objective: (#79).
    "malformed_objective": "objective: entry {entry!r} is not a full requirement ID (<namespace>:<code>-<n>); "
                           "it is ignored",
    "unmatched_objective": "objective: entry {rid} is not in this leaf's satisfies:; it is ignored",
    "unbracketed_objective": "key {key!r} is a namespace: objective looks like an unbracketed list, which splits at "
                             "its first comma; write objective: [a:X, b:Y]",
    "miscased_objective": "key {key!r} is not read; did you mean objective:?",
    "objective_not_on_leaf": "objective: is on a row with children; only a leaf's objective: is read, so it is "
                             "ignored",
    "undefined_id": "satisfies entry {rid} names no requirement: {why}",
    "undefined_cross_link": "{key}: {rid} names no requirement: {why}",
    "refines_cycle": "cross-file refines cycle: {chain}",
    # Another site's leaf naming an ID of this site that names no requirement (#21).
    "undefined_foreign": "leaf {key!r}: satisfies entry {rid} names no requirement: {why}",
}

WHY = {  # why an ID names no requirement: the {why} of undefined_id and undefined_cross_link
    "not_a_site": "namespace {ns!r} is not a site of this installation, nor br_namespace",
    "no_file": "no requirements file is configured for namespace {ns!r}",
    "no_portfolio": "portfolio_file is not set, so no business requirement is defined",
    "unreadable": "the requirements file of namespace {ns!r} could not be read",
    "portfolio_unreadable": "the portfolio file could not be read",
    "no_br_section": "the portfolio file has no '## Business requirements' section outside a fence or comment",
    "not_in_file": "the requirements file of namespace {ns!r} defines no {rid}",
    "not_in_portfolio": "the portfolio file defines no {rid}",
}

# The page's `trace` data and the build's line (#20).
COUNTS_LINE = ("trace {site}: unreadable {unreadable}, malformed {malformed}, duplicate {duplicate}, "
               "misplaced {misplaced}, cycle {cycle}, undefined {undefined}, unserved {unserved}, untraced {untraced}")
COUNT_OPEN, COUNT_HELD, COUNT_FINISHED = "{n} open", "{n} waiting on a cycle", "{n} finished"  # joined with ", "
# A requirements file's entries name it by kind on the page, never by its path.
REQUIREMENTS_LABEL = "the requirements file"
CATEGORIES = (*FIELDS, "unserved", "untraced")
# The page's `verification` data and the line's suffix (#74): a site with decided evidence only.
VERIFY_CATEGORIES = ("failing", "unverified", "no_workflow_test", *SITE_REPORT_KINDS)
COUNTS_LINE_VERIFY = (", failing {failing}, unverified {unverified}, no_workflow_test {no_workflow_test}, "
                      "results_unreadable {results_unreadable}, malformed_verifies {malformed_verifies}, "
                      "duplicate_test {duplicate_test}, unlinked_error {unlinked_error}, "
                      "undefined_verifies {undefined_verifies}")
TEST_TEXT_MAX = 200  # characters of a test's classname or name the page keeps; a longer one ends "…"


@dataclass(frozen=True)
class Catalog:
    """Every requirement set of the build, read once."""
    br_namespace: str
    namespaces: frozenset[str]  # every site name, plus br_namespace
    sets: dict[str, RequirementSet]  # in-trace sites in config order, then br_namespace when portfolio_file is set
    portfolio_set: bool
    portfolio_report: tuple[PortfolioEntry, ...]  # the portfolio file's entries outside its settings
    link_report: dict[str, tuple[ReportEntry, ...]]  # namespace -> the cross-file entries attributed to it
    requirements: dict[str, Requirement]  # str(ReqId) -> requirement, every set merged, in catalog order
    flows: dict[str, list[str]]  # str(ReqId) -> what serving it also serves: what it refines, use cases needing it
    # namespace in `sets` -> the WHY key of an ID it does not define, decided once: lookup runs per
    # verifies link (#72), so a miss must not rescan a long report
    miss: dict[str, str]
    # The portfolio file as read, whole: the run's one read, kept for the week
    # plan (#61). None when portfolio_file is not set.
    portfolio: Portfolio | None = None

    def lookup(self, rid) -> tuple[Requirement | None, str | None]:
        """(requirement, None), or (None, why) when `rid` names no requirement."""
        ns = rid.namespace
        if ns == self.br_namespace and not self.portfolio_set:
            return None, WHY["no_portfolio"]
        if ns not in self.namespaces:
            return None, WHY["not_a_site"].format(ns=ns)
        rs = self.sets.get(ns)
        if rs is None:
            return None, WHY["no_file"].format(ns=ns)
        found = rs.requirements.get(str(rid))
        if found is not None:
            return found, None
        return None, WHY[self.miss[ns]].format(ns=ns, rid=rid)

    def in_trace(self, site) -> bool:
        return site in self.sets and site != self.br_namespace


@dataclass(frozen=True)
class Serving:
    leaf: str  # the leaf's key
    how: str  # "direct" or "indirect"
    gating: bool = True  # False: the leaf serves the requirement at objective only (#79)


@dataclass(frozen=True)
class UseCase:
    needs: tuple[ReqId, ...]  # as written: an ID that names no requirement stays, and is reported undefined
    serving: tuple[Serving, ...]


@dataclass(frozen=True)
class TraceReport:
    unreadable: tuple[ReportEntry, ...]
    malformed: tuple[ReportEntry, ...]
    duplicate: tuple[ReportEntry, ...]
    misplaced: tuple[ReportEntry, ...]
    cycle: tuple[ReportEntry, ...]
    undefined: tuple[ReportEntry, ...]
    unserved: tuple[str, ...] | None  # None: the site is not in the trace
    unserved_scope: str
    untraced: tuple[str, ...] | None  # leaf keys; None: the site is not in the trace
    # A full build's (#21): the sites whose leaves could not be counted, in
    # config order; None in a --site build.
    sites_not_read: tuple[str, ...] | None = None
    # Other sites' leaves naming an ID of this in-trace site that names no requirement (#21).
    undefined_foreign: tuple[ReportEntry, ...] = ()


@dataclass(frozen=True)
class ForeignLeaf:
    """A leaf on another read site serving one of this site's requirements (#21)."""
    site: str
    key: str
    line: int
    issue: str | None
    title: str
    state: str  # the raw Leaf.state
    open: bool  # Leaf.open: the one open predicate
    ids: tuple[ReqId, ...]  # the IDs it names that resolve, as written
    serves: tuple[tuple[str, str], ...]  # (str(ReqId), how) of this site's requirements, in catalog order
    objective_only: tuple[str, ...] = ()  # the keys in `serves` it serves at objective only (#79)


@dataclass(frozen=True)
class SiteTrace:
    site: str
    in_trace: bool
    leaf_ids: dict[str, tuple[ReqId, ...]]  # leaf key -> the IDs that resolve
    serving: dict[str, tuple[Serving, ...]]  # str(ReqId) -> serving leaves, in WBS order
    use_cases: dict[str, UseCase]  # str(ReqId) of each own use case
    report: TraceReport
    # (leaf key, line, ReqId, why) of each satisfies entry that names no requirement, in WBS order.
    unresolved: tuple[tuple[str, int, ReqId, str], ...] = ()
    foreign: tuple[ForeignLeaf, ...] = ()  # a full build's (#21): config order, then WBS order


@dataclass(frozen=True)
class RowPath:
    """A trace row's path (#77, #79), computed by page_trace and worded by the view (#136)."""
    scope: str  # INSTALLATION_SCOPE on a row the installation trace covers, else UNSERVED_SCOPE
    path: ReqPath
    split: SplitPath | None  # None: the row does not split


def _split_keys(meta, namespaces):
    """{key: the key it was split from} for each key of `meta` equal to a known
    namespace: the nearest key before it that is not one (satisfies and
    objective never are), or None. An unbracketed list splits into such keys."""
    split, owner = {}, None
    for key in meta:
        if key in namespaces and key not in ("satisfies", "objective"):
            split[key] = owner
        else:
            owner = key
    return split


def satisfies_ids(leaf, namespaces) -> tuple[list[ReqId], list[ReportEntry]]:
    """(ids, problems) for a leaf's `satisfies:`; never raises on any text."""
    ids, problems = [], []
    meta = leaf.meta
    for entry in meta_values(meta.get("satisfies")):
        rid = parse_id(entry)
        if rid is None:
            problems.append(ReportEntry(LEAF_SOURCE, leaf.line, "malformed_satisfies",
                                        MESSAGES["malformed_satisfies"].format(entry=entry)))
        elif rid not in ids:
            ids.append(rid)
    if meta_scalar(meta.get("satisfies")) is not None:
        keys = list(meta)
        after = keys.index("satisfies") + 1
        if after < len(keys) and keys[after] in namespaces:
            problems.append(ReportEntry(LEAF_SOURCE, leaf.line, "unbracketed_list",
                                        MESSAGES["unbracketed_list"].format(key=keys[after])))
    return ids, problems


def objective_ids(leaf, satisfied, namespaces=frozenset()) -> tuple[list[ReqId], list[ReportEntry]]:
    """(ids, problems) for a leaf's `objective:` (#79): the IDs it names that
    are in `satisfied`, the leaf's well-formed `satisfies:` IDs, resolved or
    not. `namespaces` finds an unbracketed list. Never raises on any text."""
    ids, problems = [], []
    meta = leaf.meta

    def report(kind, **values):
        problems.append(ReportEntry(LEAF_SOURCE, leaf.line, kind, MESSAGES[kind].format(**values)))

    for entry in meta_values(meta.get("objective")):
        rid = parse_id(entry)
        if rid is None:
            report("malformed_objective", entry=entry)
        elif rid not in satisfied:
            report("unmatched_objective", rid=rid)
        elif rid not in ids:
            ids.append(rid)
    for key, owner in _split_keys(meta, namespaces).items():
        if owner == "objective":
            report("unbracketed_objective", key=key)
    for key in meta:
        if key != "objective" and key.lower() == "objective":
            report("miscased_objective", key=key)
    return ids, problems


def load_catalog(roots, config, sites) -> Catalog:
    """Read every in-trace site's requirements file and, when portfolio_file
    is set, the portfolio file, under the run's `roots`: its business
    requirements join the catalog, and the whole read is kept as `portfolio`.
    `sites` is load_sites(config)[0]; in_trace_sites' warnings are
    build.site_list's to print. Never raises on a file's content."""
    br = config.requirements.br_namespace
    traced, _ = in_trace_sites(config, sites)
    sets = {name: read_requirements(roots, path, name, layers=PROJECT_LAYERS, br_namespace=br)
            for name, path in traced.items()}
    portfolio, portfolio_report = None, ()
    if config.portfolio_file is not None:
        portfolio = read_portfolio_file(roots, config.portfolio_file, br_namespace=br)
        sets[br] = portfolio.brs
        portfolio_report = tuple(e for e in portfolio.report if e.section != "settings")
    merged = {key: r for rs in sets.values() for key, r in rs.requirements.items()}
    catalog = Catalog(
        br_namespace=br,
        namespaces=frozenset({site.name for site in sites} | {br}),
        sets=sets,
        portfolio_set=config.portfolio_file is not None,
        portfolio_report=portfolio_report,
        link_report={},
        requirements=merged,
        flows=_flows(merged),
        portfolio=portfolio,
        miss=_misses(sets, br, portfolio_report),
    )
    return replace(catalog, link_report=_links(catalog))


def _misses(sets, br, portfolio_report) -> dict[str, str]:
    """{namespace: why an ID that namespace's file does not define names nothing}."""
    kinds = {e.kind for e in portfolio_report}
    miss = {}
    for ns, rs in sets.items():
        if ns == br:
            miss[ns] = next((k for k in ("portfolio_unreadable", "no_br_section") if k in kinds), "not_in_portfolio")
        else:
            miss[ns] = "unreadable" if any(e.kind == "unreadable" for e in rs.report) else "not_in_file"
    return miss


_KIND_ORDER = {kind: i for i, kind in enumerate(requirements.REPORT_KINDS + TRACE_KINDS)}


def _entry_key(e):
    return e.line, _KIND_ORDER[e.kind]


def _links(catalog):
    """{namespace: entries} for the cross-namespace links that name no
    requirement and the refines: cycles that cross files (D7). A link within
    one namespace, and a cycle within one file, are the reader's."""
    found = {}

    def add(r, kind, message):
        ns = r.id.namespace
        source = PORTFOLIO_LABEL if ns == catalog.br_namespace else r.source
        found.setdefault(ns, []).append(ReportEntry(source, r.line, kind, message))

    reqs = catalog.requirements
    order = {key: i for i, key in enumerate(reqs)}
    for r in reqs.values():
        for key, targets in (("refines", [r.refines]), ("needs", r.needs)):
            for t in targets:
                if t is None or t.namespace == r.id.namespace:
                    continue
                _, why = catalog.lookup(t)
                if why is not None:
                    add(r, "undefined_cross_link",
                        MESSAGES["undefined_cross_link"].format(key=key, rid=t, why=why))

    def follow(key):
        t = reqs[key].refines
        return str(t) if t is not None and str(t) in reqs else None

    # Each requirement refines at most one other: walk the paths in catalog
    # order, visiting each requirement once.
    state = {}
    for start in reqs:
        path, node = [], start
        while node is not None and node not in state:
            state[node] = "path"
            path.append(node)
            node = follow(node)
        if node is not None and state[node] == "path":
            cycle = path[path.index(node):]
            if len({reqs[k].id.namespace for k in cycle}) > 1:
                first = cycle.index(min(cycle, key=order.__getitem__))
                cycle = cycle[first:] + cycle[:first]
                add(reqs[cycle[0]], "refines_cycle",
                    MESSAGES["refines_cycle"].format(chain=" -> ".join(cycle + cycle[:1])))
        for key in path:
            state[key] = "done"
    return {ns: tuple(sorted(found[ns], key=_entry_key))
            for ns in catalog.sets if ns in found}


def build_site_trace(site, leaves, catalog, *, rows=()) -> SiteTrace:
    """The trace of the site named `site` (its namespace): `leaves` are its
    parsed leaves in WBS order, and `rows` its rows with children, whose
    `objective:` is reported. No entry stops the build."""
    leaves = tuple(leaves)
    in_trace = catalog.in_trace(site)
    leaf_ids, leaf_entries, unresolved, objective = {}, [], [], {}
    for leaf in leaves:
        ids, problems = satisfies_ids(leaf, catalog.namespaces)
        leaf_entries.extend(problems)
        named, problems = objective_ids(leaf, ids, catalog.namespaces)
        leaf_entries.extend(problems)
        if named:
            objective[leaf.key] = {str(rid) for rid in named}
        resolved = []
        for rid in ids:
            _, why = catalog.lookup(rid)
            if why is None:
                resolved.append(rid)
            else:
                unresolved.append((leaf.key, leaf.line, rid, why))
                leaf_entries.append(ReportEntry(LEAF_SOURCE, leaf.line, "undefined_id",
                                                MESSAGES["undefined_id"].format(rid=rid, why=why)))
        if resolved:
            leaf_ids[leaf.key] = tuple(resolved)
    for row in rows:
        if "objective" in row.meta:
            leaf_entries.append(ReportEntry(LEAF_SOURCE, row.line, "objective_not_on_leaf",
                                            MESSAGES["objective_not_on_leaf"]))
    serving = _serving(leaves, leaf_ids, catalog, objective)
    if in_trace:
        own = catalog.sets[site]
        own_entries, link_entries = tuple(own.report), catalog.link_report.get(site, ())
        use_cases = {key: UseCase(tuple(r.needs), serving.get(key, ()))
                     for key, r in own.requirements.items() if r.layer == "UC"}
        unserved = tuple(key for key, r in own.requirements.items() if r.layer != "CON" and key not in serving)
        untraced = tuple(leaf.key for leaf in leaves if leaf.open and leaf.key not in leaf_ids)
    else:
        own_entries, link_entries, use_cases, unserved, untraced = (), (), {}, None, None
    leaf_entries.sort(key=_entry_key)
    by_field = {name: tuple(e for group in (own_entries, link_entries, leaf_entries)
                            for e in group if e.kind in kinds)
                for name, kinds in FIELDS.items()}
    report = TraceReport(**by_field, unserved=unserved, unserved_scope=UNSERVED_SCOPE, untraced=untraced)
    return SiteTrace(site, in_trace, leaf_ids, serving, use_cases, report, tuple(unresolved))


def build_installation_trace(sites, inputs, traces, unbuilt, catalog) -> dict[str, SiteTrace]:
    """Every SiteTrace widened to the installation (#21), in config order.

    `sites` is the config-order site list; `inputs` is {name: Inputs}
    holding every site with a trace, and `traces` {name: SiteTrace} for each;
    `unbuilt` is {name: reason} for the read and trace failures. Every returned report has
    scope INSTALLATION_SCOPE and the build's sites_not_read. An in-trace site
    also gets its foreign leaves, `unserved` counting them, and the other
    sites' entries naming its IDs that name no requirement. Pure: the
    arguments are never changed."""
    not_read = sites_not_read(sites, unbuilt)
    order = [site.name for site in sites if site.name in traces]
    # Once per site, not per (site, leaf): each leaf's (key, how, gating) in
    # catalog order, and the unresolved entries by the namespace they name.
    by_leaf, by_namespace = {}, {}
    for name in order:
        pairs = by_leaf[name] = {}
        for key, found in traces[name].serving.items():
            for s in found:
                pairs.setdefault(s.leaf, []).append((key, s.how, s.gating))
        groups = by_namespace[name] = {}
        for entry in traces[name].unresolved:
            groups.setdefault(entry[2].namespace, []).append(entry)
    widened = {}
    for name in order:
        trace = traces[name]
        report = replace(trace.report, unserved_scope=INSTALLATION_SCOPE, sites_not_read=not_read)
        if not trace.in_trace:
            widened[name] = replace(trace, report=report)
            continue
        own = catalog.sets[name].requirements
        foreign, undefined = [], []
        for other in order:
            if other == name:
                continue
            t = traces[other]
            for leaf in inputs[other].data.leaves:
                picked = [entry for entry in by_leaf[other].get(leaf.key, ()) if entry[0] in own]
                if picked:
                    foreign.append(ForeignLeaf(other, leaf.key, leaf.line, leaf.issue, leaf.title, leaf.state,
                                               leaf.open, t.leaf_ids[leaf.key],
                                               tuple((key, how) for key, how, _ in picked),
                                               tuple(key for key, _, gating in picked if not gating)))
            undefined.extend(sorted(
                (ReportEntry(FOREIGN_SOURCE.format(site=other), line, "undefined_foreign",
                             MESSAGES["undefined_foreign"].format(key=key, rid=rid, why=why))
                 for key, line, rid, why in by_namespace[other].get(name, ())),
                key=lambda e: e.line))
        served = {key for f in foreign for key, _ in f.serves}
        unserved = tuple(key for key in trace.report.unserved if key not in served)
        report = replace(report, unserved=unserved, undefined_foreign=tuple(undefined))
        widened[name] = replace(trace, report=report, foreign=tuple(foreign))
    return widened


def _flows(reqs):
    """{str(X): [str(Y), ...]}: what serving X also serves. X flows to the
    requirement it refines and to each use case that needs it, when the
    target resolves; flows go up, never down."""
    flows = {}
    for key, r in reqs.items():
        if r.refines is not None and str(r.refines) in reqs:
            flows.setdefault(key, []).append(str(r.refines))
        for need in r.needs:
            if str(need) in reqs:
                flows.setdefault(str(need), []).append(key)
    return flows


def _reach(named, flows):
    """`named` and every requirement it flows to. Each walk visits a
    requirement once, so a cycle cannot loop."""
    seen, stack = set(named), list(named)
    while stack:
        for nxt in flows.get(stack.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def _serving(leaves, leaf_ids, catalog, objective):
    """{str(ReqId): serving leaves in WBS order}, keyed in catalog order. A
    skipped leaf never serves; a leaf serves directly what it names, and
    indirectly what that flows to. `objective` is {leaf key: the str(ReqId)
    its objective: names}: an entry is gating when the leaf's other IDs reach
    the requirement too (#79)."""
    found = {}
    for leaf in leaves:
        if leaf.state == "skipped" or leaf.key not in leaf_ids:
            continue
        named = {str(rid) for rid in leaf_ids[leaf.key]}
        seen = _reach(named, catalog.flows)
        gating = _reach(named - objective[leaf.key], catalog.flows) if leaf.key in objective else seen
        # Collect the whole walk before appending, so a leaf that reaches a
        # requirement both directly and indirectly serves it once.
        for key in seen:
            found.setdefault(key, []).append(Serving(leaf.key, "direct" if key in named else "indirect",
                                                     key in gating))
    return {key: tuple(found[key]) for key in catalog.requirements if key in found}


def sites_not_read(sites, unbuilt) -> tuple[str, ...]:
    """The sites whose leaves the trace could not count, in config order (#21):
    each site in `unbuilt` ({name: reason}, the read and trace failures) unless
    its SiteEntry.problem proves it has no leaves. Every other problem fails
    closed: the site may hold leaves serving a requirement."""
    return tuple(site.name for site in sites if site.name in unbuilt and site.problem not in NO_LEAVES)


# --- the page's `trace` data (#20) ----------------------------------------------


def _label(rid, site):
    """The ID as a page shows it: without its namespace when that is the site's."""
    return f"{rid.code}-{rid.number}" if rid.namespace == site else str(rid)


def _source(entry):
    """An entry's source as the page shows it: a leaf's and the portfolio
    file's as they are, a requirements file's by kind, never its path."""
    return entry.source if entry.source in (LEAF_SOURCE, PORTFOLIO_LABEL) else REQUIREMENTS_LABEL


def _path_inputs(own_lit, own_held, own_finished, from_foreign, skip=frozenset(), skip_foreign=frozenset()):
    """(build_paths' serving triple, other sites' open leaves as (site, issue)) of a
    trace row, without the keys in `skip` nor the foreign indices in `skip_foreign`."""
    triple = ([(k, how) for k, how in own_lit if k not in skip], [k for k in own_held if k not in skip],
              sum(k not in skip for k in own_finished)
              + sum(not f.open for i, f in from_foreign if i not in skip_foreign))
    return triple, [(f.site, f.issue) for i, f in from_foreign if f.open and i not in skip_foreign]


def page_trace(trace: SiteTrace, catalog: Catalog, data, *, default_unit_hours, built=frozenset()) -> dict:
    """The worksite page's `trace` data for one site, from its SiteTrace and
    its SiteData (`data`, the leaves the page draws). `built` is the set of
    sites with a page in this build, which links may target (#21). Records
    are arrays, never objects keyed by a record value. Rows: the site's own
    requirements when it is in the trace, then each other ID a leaf names that
    one of its leaves serves (#116): a skipped leaf serves nothing. docs/worksite-page.md
    states it.

    Each row's last key, "path", is its RowPath (#136): build_paths over the
    site's schedule items (inputs.site_items, so `default_unit_hours` is the
    unit a leaf with no Estimate is planned at), fed from the SiteTrace's
    serving leaves, its other sites' leaves and the sites not read, never from
    the display lists. It is a value, not JSON: the view words it, replacing
    it with the `path` record and adding `threshold_path`."""
    site, reqs = trace.site, catalog.requirements
    lit = {}  # str(ReqId) -> [[foreign index, how], ...]: an index, never a key, so keys of two sites never meet
    tail_idx = {}  # str(ReqId) -> [foreign index, ...] of the foreign leaves serving it at objective only (#79)
    for i, f in enumerate(trace.foreign):
        for key, how in f.serves:
            lit.setdefault(key, []).append([i, how])
        for key in f.objective_only:
            tail_idx.setdefault(key, []).append(i)
    wanted = dict.fromkeys(catalog.sets[site].requirements if trace.in_trace else ())
    wanted.update(dict.fromkeys(k for ids in trace.leaf_ids.values() for k in map(str, ids) if k in trace.serving))
    order = {key: i for i, key in enumerate(reqs)}
    rank = {layer: i for i, layer in enumerate(requirements.LAYERS)}
    keys = sorted(wanted, key=lambda key: (rank[reqs[key].layer], order[key]))

    si = site_items(data, default_unit_hours)
    work = si.work
    drawn = {leaf.key for leaf in work}
    held_out = set(data.held_out)
    by_key = {leaf.key: leaf for leaf in data.leaves}
    not_read = trace.report.sites_not_read
    shown_not_read = None if not_read is None else [shown(name) for name in not_read]
    # A full build (#21) covers the site's own rows: their foreign leaves serve them
    # too, open ones as reasons and finished ones in the finished count (D2).
    wide = trace.in_trace and trace.report.unserved_scope == INSTALLATION_SCOPE
    serving, other_serving, gating, gating_elsewhere, tails, scopes = {}, {}, {}, {}, {}, {}
    rows = []
    for key in keys:
        r = reqs[key]
        light, held, finished, objective_only = [], [], [], []
        # build_paths' inputs, from the SiteTrace itself, never from the display lists (#136).
        own_lit, own_held, own_finished = [], [], []
        for s in trace.serving.get(key, ()):
            if not s.gating:
                objective_only.append(s.leaf)
            leaf = by_key[s.leaf]
            if s.leaf in drawn:
                light.append([s.leaf, s.how])
                own_lit.append((s.leaf, s.how))
            elif leaf.open and s.leaf in held_out:
                held.append([s.leaf, leaf.issue, leaf.title, s.how])
                own_held.append(s.leaf)
            else:
                finished.append([s.leaf, leaf.issue, leaf.title, s.how])
                own_finished.append(s.leaf)
        covered = wide and r.id.namespace == site
        from_foreign = [(i, trace.foreign[i]) for i, _ in lit.get(key, [])]
        tail, tail_foreign = set(objective_only), set(tail_idx.get(key, ()))
        own = (own_lit, own_held, own_finished)
        serving[key], elsewhere = _path_inputs(*own, from_foreign)
        if covered:
            other_serving[key] = elsewhere
        # A row splits (#79) when an open objective-only leaf serves it, on this site or,
        # on a row the installation trace covers, on another.
        if r.layer != "CON" and (any(k in tail for k in (*(k for k, _ in own_lit), *own_held))
                                 or (covered and any(f.open for i, f in from_foreign if i in tail_foreign))):
            tails[key] = tail
            gating[key], elsewhere = _path_inputs(*own, from_foreign, tail, tail_foreign)
            if covered:
                gating_elsewhere[key] = elsewhere
        scopes[key] = INSTALLATION_SCOPE if covered else UNSERVED_SCOPE
        counts = [COUNT_OPEN.format(n=len(light))]
        counts += [COUNT_HELD.format(n=len(held))] if held else []
        counts += [COUNT_FINISHED.format(n=len(finished))] if finished else []
        br = r.id.namespace == catalog.br_namespace
        rows.append({
            "id": key, "label": _label(r.id, site), "layer": r.layer,
            # A business requirement's text, statements included, is never on a worksite page (#23, #79).
            "text": None if br else r.text,
            "threshold": None if br else r.threshold,
            "objective": None if br else r.objective,
            "needs": [str(n) for n in r.needs if str(n) in wanted and str(n) != key] if r.layer == "UC" else [],
            # This site's leaves serving the row at objective only, in WBS order, and other sites' by index (#79).
            "objective_only": objective_only,
            "objective_only_foreign": tail_idx.get(key, []),
            "light": light, "held": held, "finished": finished, "foreign": lit.get(key, []),
            "counts": ", ".join(counts),
        })
    row_at = {row.outline: row for row in data.rows}
    given = {"unestimated": si.unestimated, "links": data.links, "sites_not_read": shown_not_read,
             "foreign": {leaf.key: list(foreign_waits(site, leaf, row_at)) for leaf in work}}
    paths = build_paths(serving, si.items, other_serving=other_serving, **given)
    splits = split_paths(paths, build_paths(gating, si.items, other_serving=gating_elsewhere, **given), tails)
    for row in rows:
        row["path"] = RowPath(scopes[row["id"]], paths[row["id"]], splits.get(row["id"]))
    report = [[name, [[_source(e), e.line, e.message] for e in getattr(trace.report, name)]] for name in FIELDS]
    if trace.in_trace:
        if not_read is not None:
            # Another site's WBS.md: its source as written (FOREIGN_SOURCE), by category.
            report.append(["undefined_foreign",
                           [[e.source, e.line, e.message] for e in trace.report.undefined_foreign]])
        report.append(["unserved", [[key, _label(reqs[key].id, site)] for key in trace.report.unserved]])
        report.append(["untraced", [[key, by_key[key].title] for key in trace.report.untraced]])
    return {
        "in_trace": trace.in_trace,
        "scope": trace.report.unserved_scope,
        "requirements": rows,
        "leaves": [[leaf.key, [[str(rid), _label(rid, site)] for rid in trace.leaf_ids[leaf.key]]]
                   for leaf in work if leaf.key in trace.leaf_ids],
        "report": report,
        "not_read": shown_not_read,
        "foreign": [[f.site, f.key, f.issue, f.title, f.state, f.open,
                     [[str(rid), _label(rid, site), id_href(rid, site, built, catalog.br_namespace)] for rid in f.ids],
                     leaf_href(f.site, f.key, from_top=False) if f.site in built else None]
                    for f in trace.foreign],
    }


def _cut_test(text):
    """A test's classname or name within TEST_TEXT_MAX characters (#74); None stays None."""
    return text if text is None or len(text) <= TEST_TEXT_MAX else text[:TEST_TEXT_MAX - 1] + "…"


def page_verification(verification, site: str, trace_page: dict, *, keyed: bool) -> dict | None:
    """The worksite page's `verification` data for one site (#74), from #72's
    Verification and the site's page_trace result. None for a site without
    evidence, and when the states were not decided (`verification` None) on a
    site with no `verification` key; {"decided": False} when they were not
    decided on a keyed site. Records are arrays; every test classname and
    name is cut by _cut_test. docs/worksite-page.md states it."""
    if verification is None:
        return {"decided": False} if keyed else None
    sv = verification.sites.get(site)
    if sv is None or not sv.evidence:
        return None
    reqs = verification.requirements
    rows, named = [], set()
    for r in trace_page["requirements"]:
        state = reqs.get(r["id"])
        if state is None:  # a business requirement takes no state
            continue
        tests = [[_cut_test(t.classname), _cut_test(t.name), t.outcome, t.file] for t in state.tests]
        named.update(t.file for t in state.tests)
        c = state.contributions
        rows.append([r["id"], state.state, list(state.notes), None if c is None else [c.via, c.text], tests])

    def labelled(keys):
        return [[key, _label(parse_id(key), site)] for key in keys]

    failing = labelled(sv.failing) + [[t.file, _cut_test(t.classname), _cut_test(t.name), t.outcome]
                                      for t in sv.failing_undefined]
    report = [["failing", failing],
              ["unverified", labelled(key for key in sv.requirements if reqs[key].state == UNVERIFIED)],
              ["no_workflow_test", labelled(sv.no_workflow_test)]]
    for kind in SITE_REPORT_KINDS:
        report.append([kind, [[e.file, _cut_test(e.classname), _cut_test(e.name), e.message]
                              for e in sv.report if e.kind == kind]])
    return {
        "decided": True,
        "rows": rows,
        "files": [[file, f.site, f.run.time, f.run.time_source, f.run.commit]
                  for file, f in verification.files.items() if file in named],
        "report": report,
        "unread": [[e.file, e.message] for e in verification.unread],
    }


def counts_line(site: str, page: dict, verify: dict | None = None) -> str | None:
    """The build's `trace <site>:` line from the page's `trace` data, every
    category in CATEGORIES order and a left-out one as 0; None for a site
    not in the trace whose report has no entry. With `verify`, the page's
    decided `verification` data (#74), COUNTS_LINE_VERIFY follows, each
    category's item count, and the line is never None."""
    counts = dict.fromkeys(CATEGORIES, 0)
    for name, items in page["report"]:
        counts[name] = len(items)
    with_verify = verify is not None and verify["decided"]
    if not page["in_trace"] and not any(counts.values()) and not with_verify:
        return None
    line = COUNTS_LINE.format(site=site, **counts)
    if with_verify:
        line += COUNTS_LINE_VERIFY.format(**{name: len(items) for name, items in verify["report"]})
    return line
