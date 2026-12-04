"""Placement checks over a written strategic.html (#23), shared by the tests
and the operator's run on a real installation (AC11).

It imports only the standard library and page_safety, so the one-liner in
docs/strategic-page.md runs it from a checkout with tests/ on sys.path.
placement_line, thieves_line and effort_line (#25) print counts only: no
project name, group, share, issue, host, reason or text, but for the one
fixed reason a page with no actuals to show gives. band_line (#24) prints
the milestone's state word and the binding pool's name, or `no data`: never
the milestone's label, site or issue id, or the planner's reason.
"""

from html.parser import HTMLParser
from pathlib import Path

from page_safety import assert_page_safe


def page_data(page):
    """The page's embedded data, after the page-safety checks."""
    return assert_page_safe(page, [])


def _problems_by_project(data):
    """{project: [problem, ...]} for every project with a placement problem."""
    br, other = {}, {}
    for group in data["groups"]:
        for site in group["sites"]:
            (br if group["kind"] == "br" else other).setdefault(site, []).append(group["kind"])
    found = {}
    for project in data["projects"]:
        in_br, in_other = br.get(project, []), other.get(project, [])
        if in_br and in_other:
            found.setdefault(project, []).append(f"{project!r} is in a requirement group and in {in_other[0]}")
        elif not in_br and len(in_other) != 1:
            found.setdefault(project, []).append(f"{project!r} is in {len(in_other)} non-requirement groups")
    for panel in data["panels"]:
        if panel["status"] == "not_built" and not panel["reason"]:
            found.setdefault(panel["site"], []).append(f"{panel['site']!r} is not built and gives no reason")
    return found


def placement_problems(data) -> list[str]:
    """Each project is in one or more requirement groups and no other, or in
    exactly one other group; each not-built panel gives a reason."""
    return [problem for problems in _problems_by_project(data).values() for problem in problems]


def placement_line(path) -> str:
    """`N configured projects, M placed` for a written strategic.html."""
    data = page_data(Path(path).read_bytes().decode("utf-8"))
    projects = data["projects"]
    unplaced = set(_problems_by_project(data))
    return f"{len(projects)} configured projects, {sum(p not in unplaced for p in projects)} placed"


def _count(values):
    return sum(v for v in values if v is not None)


BAND_KINDS = ("milestone", "binding")
# The milestone's state codes as band_line words them: fixed words, never a label, site, issue or reason.
BAND_WORDS = {"no_portfolio_file": "no portfolio file configured", "not_known": "milestone not known",
              "not_configured": "no milestone configured", "not_readable": "milestone not readable",
              "unknown_project": "names a project not in this installation", "site_not_built": "site not built",
              "no_leaf": "names no leaf", "reached": "reached", "not_reached": "not reached", "skipped": "skipped"}
VOID_TAGS = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track",
                       "wbr"})


class _BandFigures(HTMLParser):
    """The rendered text of each band figure under the element with id `band`, nested text included."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.texts = [], {}  # stack: (tag, "band", a band figure kind, or None)

    def handle_starttag(self, tag, attrs):
        if tag in VOID_TAGS:
            return
        attrs = dict(attrs)
        mark = None
        if attrs.get("id") == "band":
            mark = "band"
        elif attrs.get("data-figure") in BAND_KINDS and any(m == "band" for _, m in self.stack):
            mark = attrs["data-figure"]
            if mark in self.texts:
                raise AssertionError(f"the band has more than one {mark} figure")
            self.texts[mark] = ""
        self.stack.append((tag, mark))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        for _, mark in self.stack:
            if mark in BAND_KINDS:
                self.texts[mark] += data


def band_line(path) -> str:
    """`milestone: <state word>; binding: <pool | none ran out | no data>` for a written
    strategic.html, from the embedded data's structured fields, after checking that the band's
    rendered figures show the data's texts (AssertionError when either differs)."""
    text = Path(path).read_bytes().decode("utf-8")
    band = page_data(text)["band"]
    parser = _BandFigures()
    parser.feed(text)
    parser.close()
    for kind in BAND_KINDS:
        if parser.texts.get(kind) != band[kind]["text"]:
            raise AssertionError(f"the band's rendered {kind} figure differs from the page's data")
    milestone, binding = band["milestone"], band["binding"]
    pool = "no data" if binding["no_data"] else "none ran out" if binding["none_ran_out"] else binding["pool"]
    return f"milestone: {BAND_WORDS[milestone['state']]}; binding: {pool}"


def thieves_line(path) -> str:
    """The time thieves (#29) of a written strategic.html, counts only, from
    the embedded data's structured fields (never its prose)."""
    data = page_data(Path(path).read_bytes().decode("utf-8"))
    built = [p for p in data["panels"] if p["status"] == "built" and p["thieves"] is not None]
    neglect = [p["thieves"]["neglect"] for p in built]
    wip = [dict(p["thieves"]["wip"]["counts"]) for p in built]
    flagged = ", ".join(f"{name} {sum(p['thieves'][kind]['flagged'] for p in built)}" for kind, name in (
        ("wip", "wip"), ("unknown_deps", "unknown-deps"), ("unplanned", "unplanned"), ("priorities", "priorities"),
        ("neglect", "neglect")))
    return (f"{len(built)} built sites; neglect from history: {sum(n['no_data'] is None for n in neglect)}; "
            f"neglect no data: {sum(n['no_data'] is not None for n in neglect)}; flagged: {flagged}; "
            f"parked not counted: {_count(c.get('parked') for c in wip)}; "
            f"started with a pending glyph: {_count(c.get('started') for c in wip)}; "
            f"parked/started no data: {sum(c.get('parked') is None for c in wip)}; "
            f"uncommitted WBS.md: {sum(p['uncommitted'] is True for p in built)}")


# (a built site's effort state in the embedded data, its name in the count line), in the line's order.
EFFORT_STATES = (("complete", "complete"), ("partial", "partial"), ("no_sessions", "no sessions in the window"),
                 ("no_actuals", "no actuals"), ("no_work", "no recorded work"), ("no_events", "event history not read"))


def effort_line(path) -> str:
    """The effort figures (#25) of a written strategic.html, counts only, from the embedded data's
    structured fields: whether actuals were read, how many hosts they cover, whether effort share
    is complete, and how many built sites are in each effort state. A page with no actuals to
    show gives its one reason (a fixed text) in place of `read`, covers no host, and gives no
    count of a state."""
    data = page_data(Path(path).read_bytes().decode("utf-8"))
    found = data["actuals"]
    read = found["state"] == "read"
    line = (f"actuals: {'read' if read else found['no_data']}; hosts covered: {len(found['hosts'])}; "
            f"effort share complete: {'yes' if found['complete'] else 'no'}")
    if not read:
        return line
    states = [p["effort"]["state"] for p in data["panels"] if p["status"] == "built"]
    return f"{line}; built sites: " + ", ".join(f"{name} {states.count(state)}" for state, name in EFFORT_STATES)
