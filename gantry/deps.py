"""depends_on entries: classification, resolution and cycles (#8).

An entry with no `:` names an issue: id in this site's WBS.md. `<site>:<id>`,
both halves id tokens, names this site when `<site>` is exactly its name and
another site otherwise. Every other form is malformed.
"""

from dataclasses import dataclass

from gantry.model import FINISHED_GLYPHS, DepRef, ReportEntry, Row, meta_values
from gantry.sites import ID_TOKEN_RE


def classify(entry: str, site: str) -> DepRef:
    if ":" not in entry:
        return DepRef(entry, "local", site, entry)
    prefix, _, suffix = entry.partition(":")
    if ID_TOKEN_RE.fullmatch(prefix) and ID_TOKEN_RE.fullmatch(suffix):
        if prefix == site:
            return DepRef(entry, "local", site, suffix)
        return DepRef(entry, "foreign", prefix, suffix)
    return DepRef(entry, "malformed", None, None)


def refs(meta, site) -> tuple[DepRef, ...]:
    """A node's depends_on entries, classified."""
    return tuple(classify(e, site) for e in meta_values(meta.get("depends_on")))


MESSAGES = {
    "unresolved_ref": "WBS.md line {line}: depends_on entry {entry!r} names no issue: id in this file",
    "malformed_ref": "WBS.md line {line}: depends_on entry {entry!r} is not an id or <site>:<id>",
    "cycle": "WBS.md line {line}: dependency cycle among {keys}",
    "waits_on_cycle": "WBS.md line {line}: {key!r} is held out: it is in, or waits on, a dependency cycle",
}


def inside(node, row):
    return node.outline.startswith(row.outline + ".")


def issue_holders(data):
    """{issue: node} for each issue's first holder: its key is its issue (#8)."""
    return {node.issue: node for node in (*data.leaves, *data.rows)
            if node.issue is not None and node.key == node.issue}


def passed_over(leaf, source, target) -> bool:
    """Whether the leaf does not wait for the node that an entry of `source` names: the leaf itself, a row above
    it, or, for a row's own entry, a node inside that row."""
    return (target.key == leaf.key or isinstance(target, Row) and inside(leaf, target)
            or isinstance(source, Row) and inside(target, source))


def _report(report, site, line, kind, **fields):
    report.append(ReportEntry(site, line, kind, MESSAGES[kind].format(line=line, **fields)))


def _targets(site, node, by_issue, report):
    """Report a source's bad entries; return the keys its local entries name."""
    out = []
    for ref in refs(node.meta, site):
        if ref.kind == "malformed":
            _report(report, site, node.line, "malformed_ref", entry=ref.raw)
        elif ref.kind == "local":
            if ref.issue in by_issue:
                out.append(by_issue[ref.issue])
            else:
                _report(report, site, node.line, "unresolved_ref", entry=ref.raw)
    return out


def ancestors(leaf, row_at):
    """A node's ancestor rows, top-down; `row_at` maps an outline to its row."""
    parts = leaf.outline.split(".")
    return [row_at[".".join(parts[:i])] for i in range(1, len(parts))]


def open_sources(leaf, row_at):
    """The nodes whose entries an open leaf takes: itself, then each ancestor
    row that is not finished, top-down (#8, #68)."""
    return [leaf] + [row for row in ancestors(leaf, row_at) if row.glyph not in FINISHED_GLYPHS]


@dataclass(frozen=True)
class ForeignWait:
    """One foreign depends_on entry an open leaf waits on (#136), as values the page words.
    `checked` is False in a --site build, which resolves nothing; a checked wait carries its
    ForeignOutcome's status and the fields the wording reads, never the source fields, so
    two leaves' entries naming one target are equal."""
    raw: str
    checked: bool
    status: str | None = None  # "open", "absent" or "unresolved"
    target_site: str | None = None
    title: str | None = None
    reason: str | None = None


def wait_of(o) -> ForeignWait:
    """A resolved ForeignOutcome (#68) as a checked ForeignWait."""
    return ForeignWait(o.raw, True, o.status, o.target_site, o.title, o.reason)


def foreign_waits(site, leaf, row_at) -> tuple[ForeignWait, ...]:
    """The foreign entries an open leaf waits on: its resolved outcomes in a full
    build (#68); else, unchecked, its own entries, then each open ancestor row's,
    top-down."""
    if leaf.foreign_targets is not None:
        return tuple(wait_of(o) for o in leaf.foreign_targets)
    return tuple(ForeignWait(d.raw, False) for source in open_sources(leaf, row_at)
                 for d in refs(source.meta, site) if d.kind == "foreign")


def find_cycles(keys, links) -> list[list[str]]:
    """The dependency cycles among `keys`: each strongly connected component of
    two or more, members in `keys` order. Iterative Tarjan: no recursion."""
    index = {k: i for i, k in enumerate(keys)}
    succ = [[] for _ in keys]
    for a, b in links:
        if a in index and b in index:
            succ[index[a]].append(index[b])
    n = len(keys)
    order, low, on_stack = [-1] * n, [0] * n, [False] * n
    stack, found, counter = [], [], 0
    for start in range(n):
        if order[start] != -1:
            continue
        order[start] = low[start] = counter
        counter += 1
        stack.append(start)
        on_stack[start] = True
        work = [(start, 0)]
        while work:
            v, i = work[-1]
            if i < len(succ[v]):
                work[-1] = (v, i + 1)
                w = succ[v][i]
                if order[w] == -1:
                    order[w] = low[w] = counter
                    counter += 1
                    stack.append(w)
                    on_stack[w] = True
                    work.append((w, 0))
                elif on_stack[w]:
                    low[v] = min(low[v], order[w])
                continue
            work.pop()
            if work:
                u = work[-1][0]
                low[u] = min(low[u], low[v])
            if low[v] == order[v]:
                component = []
                while True:
                    w = stack.pop()
                    on_stack[w] = False
                    component.append(w)
                    if w == v:
                        break
                if len(component) >= 2:
                    found.append(sorted(component))
    found.sort()
    return [[keys[i] for i in component] for component in found]


def resolve(site, leaves, rows, by_issue):
    """(links, held_out, report entries) for one site's parsed nodes.

    Every node's entries are checked, open or finished; links, cycles and
    held-out keys are over open leaves only. An open leaf takes its own
    entries and those of its open ancestor rows; an entry naming a row means
    the open leaves under it.
    """
    report = []
    nodes = sorted([*leaves, *rows], key=lambda node: node.line)
    by_key = {node.key: node for node in nodes}
    row_at = {row.outline: row for row in rows}
    named = {node.key: _targets(site, node, by_issue, report) for node in nodes}

    open_leaves = [leaf for leaf in leaves if leaf.open]
    lineages = {leaf.key: ancestors(leaf, row_at) for leaf in open_leaves}
    open_under = {row.key: [] for row in rows}
    for leaf in open_leaves:
        for row in lineages[leaf.key]:
            open_under[row.key].append(leaf.key)

    links = set()
    for leaf in open_leaves:
        for source in open_sources(leaf, row_at):
            for key in named[source.key]:
                target = by_key[key]
                if passed_over(leaf, source, target):
                    continue
                if isinstance(target, Row):
                    links.update((t, leaf.key) for t in open_under[key])
                elif target.open:
                    links.add((key, leaf.key))
    links = tuple(sorted(links, key=lambda link: (by_key[link[1]].line, by_key[link[0]].line)))

    keys = [leaf.key for leaf in open_leaves]
    cycles = find_cycles(keys, links)
    dependents = {}
    for a, b in links:
        dependents.setdefault(a, []).append(b)
    queue = [k for cycle in cycles for k in cycle]
    held = set(queue)
    while queue:
        for d in dependents.get(queue.pop(), ()):
            if d not in held:
                held.add(d)
                queue.append(d)
    held_out = tuple(k for k in keys if k in held)
    for cycle in cycles:
        _report(report, site, by_key[cycle[0]].line, "cycle", keys=", ".join(repr(k) for k in cycle))
    for key in held_out:
        _report(report, site, by_key[key].line, "waits_on_cycle", key=key)
    return links, held_out, report
