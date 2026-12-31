"""The lane plan: the operator's lanes, and the issues each takes in order (#283).

    read_lane_plan(config, roots, leaves) -> LanePlan | None

A lane is one place where a Claude session works through issues in order. The
operator writes the plan by hand, so a fault in it is a named problem, never an
exception, and never hides the lanes that can be read. The file is read
through the run's roots only, afresh at every call. docs/lane-plan.md is the
format's contract. The lane board (gantry/lane_board.py) calls this.

A lane's name and an issue's note come back exactly as written, markup and
control characters included: a page that shows one escapes it. A problem's
message is one printable line. It never holds the lane plan file's path, but it can
quote what the file says.
"""

from dataclasses import dataclass

from gantry.config import ID_TOKEN_RE, ConfigError, describe, quoted, read_toml
from gantry.deps import classify
from gantry.model import Leaf

LANE_PLAN_VERSION = 1
LABEL = "the lane plan"

# What a problem is, in the order docs/lane-plan.md lists them.
PLAN_UNREADABLE = "plan_unreadable"
BAD_VERSION = "bad_version"
UNKNOWN_KEY = "unknown_key"
BAD_LANE = "bad_lane"
UNKNOWN_MACHINE = "unknown_machine"
REPEATED_LANE = "repeated_lane"
BAD_SITE = "bad_site"
UNKNOWN_SITE = "unknown_site"
NO_SITE = "no_site"
BAD_ISSUE = "bad_issue"
NO_PREFIX = "no_prefix"
REPEATED_ISSUE = "repeated_issue"
NO_LEAF = "no_leaf"
LEAVES_UNKNOWN = "leaves_unknown"
KINDS = (PLAN_UNREADABLE, BAD_VERSION, UNKNOWN_KEY, BAD_LANE, UNKNOWN_MACHINE, REPEATED_LANE, BAD_SITE,
         UNKNOWN_SITE, NO_SITE, BAD_ISSUE, NO_PREFIX, REPEATED_ISSUE, NO_LEAF, LEAVES_UNKNOWN)

# The keys the format has. Any other is an unknown key.
PLAN_KEYS = ("lane_plan_version", "lane")
LANE_KEYS = ("name", "machine", "sites", "issues")
ENTRY_KEYS = ("issue", "held_back", "note")

IGNORED = "it is ignored"
LANE_OUT = "the lane is left out"
ENTRY_OUT = "the entry is left out"


@dataclass(frozen=True)
class LaneProblem:
    kind: str  # one of KINDS
    where: str | None  # the key path, counted from 1, as in lane[2].issues[3]; None is the whole file
    message: str  # one printable line, a whole sentence without `where`; never the file's path


@dataclass(frozen=True)
class LaneIssue:
    site: str
    issue: str
    held_back: bool
    note: str | None
    leaf: Leaf | None  # its title, state and dependencies; the first leaf in WBS.md order with this id
    unmatched: str | None  # why there is no leaf: NO_LEAF, or LEAVES_UNKNOWN when the site was not built


@dataclass(frozen=True)
class Lane:
    """One lane; every tuple is in the file's order."""

    name: str
    machine: str | None  # None only in lane_states, for an issue in no lane; a lane of the plan has one
    sites: tuple[str, ...]
    issues: tuple[LaneIssue, ...]
    # False when `issues` is no list, or an entry was left out for any reason but that a lane
    # already has its issue. Only a complete lane may be called empty.
    complete: bool


@dataclass(frozen=True)
class LanePlan:
    lanes: tuple[Lane, ...]
    problems: tuple[LaneProblem, ...]
    read: bool  # False when the file or its version could not be read: one problem says why


def _is_line(value) -> bool:
    # splitlines on purpose: every character it breaks at, U+2028 and U+0085 included, would
    # break the line somewhere the text is shown. This parses no line.
    return value == "" or isinstance(value, str) and value.splitlines() == [value]


def _is_name(value) -> bool:
    return _is_line(value) and value.strip() != ""


def _is_string(value) -> bool:
    return isinstance(value, str)


def _is_flag(value) -> bool:
    return isinstance(value, bool)


def _is_list(value) -> bool:
    return isinstance(value, list)


def _first_leaves(leaves) -> dict | None:
    """{issue id: the first leaf that has it}, or None when the site's leaves are not known."""
    if leaves is None:
        return None
    first = {}
    for leaf in leaves:
        first.setdefault(leaf.issue, leaf)
    return first


def _wrong(subject: str, rule: str, value, result: str) -> str:
    got = quoted(value) if isinstance(value, str) else describe(value)
    return f"{subject} must be {rule}, not {got}; {result}"


class _Reader:
    """One read of one plan: the problems so far, and the names and issues already taken."""

    def __init__(self, machines, leaves):
        self.machines = machines
        self.sites = {site: _first_leaves(found) for site, found in leaves.items()}
        self.problems = []
        self.lane_names = {}  # (machine, name) -> the place of the lane that has it
        self.issue_places = {}  # (site, issue) -> the first entry's place, whether it was kept, and held back

    def problem(self, kind, where, message):
        self.problems.append(LaneProblem(kind, where, message))

    def value(self, table, key, where, kind, ok, rule, result):
        """table[key], or None after naming why it cannot be used. The type is checked here,
        before any lookup: a TOML array or table is not hashable."""
        place = f"{where}.{key}"
        if key not in table:
            self.problem(kind, place, f"{key} is missing; it must be {rule}; {result}")
        elif not ok(table[key]):
            self.problem(kind, place, _wrong(key, rule, table[key], result))
        else:
            return table[key]
        return None

    def unknown_keys(self, table, known, where, result=IGNORED):
        for key in table:
            if key not in known:
                self.problem(UNKNOWN_KEY, where, f"unknown key {quoted(key)}; {result}")

    def plan(self, data) -> tuple[Lane, ...]:
        self.unknown_keys(data, PLAN_KEYS, None)
        tables = data.get("lane", [])
        if not _is_list(tables):
            self.problem(BAD_LANE, "lane", _wrong("lane", "an array of tables ([[lane]])", tables, "no lane is read"))
            return ()
        lanes = (self.lane(table, f"lane[{n}]") for n, table in enumerate(tables, 1))
        return tuple(lane for lane in lanes if lane is not None)

    def lane(self, table, where) -> Lane | None:
        if not isinstance(table, dict):
            self.problem(BAD_LANE, where, _wrong("this lane", "a table", table, LANE_OUT))
            return None
        # TOML gives a key written after `issues = [...]` to the lane. The operator wrote a hold, so
        # it holds: ignoring it would offer a held issue as the next one.
        held, known = table.get("held_back", False) is not False, LANE_KEYS
        if held:
            known += ("held_back",)
            self.problem(UNKNOWN_KEY, where, "held_back belongs in an issue entry; every issue of this lane is "
                         "held back")
        self.unknown_keys(table, known, where)
        name = self.value(table, "name", where, BAD_LANE, _is_name, "a name on one line", LANE_OUT)
        machine = self.machine(table, where)
        sites = self.lane_sites(table, where)
        if name is None or machine is None or not sites:
            return None
        # Only a usable lane takes its name, so one that is left out hides no other.
        first = self.lane_names.setdefault((machine, name), where)
        if first != where:
            self.problem(REPEATED_LANE, f"{where}.name", f"{first} on {quoted(machine)} is already named "
                         f"{quoted(name)}; this lane is left out")
            return None
        entries = self.value(table, "issues", where, BAD_ISSUE, _is_list, "a list of issues",
                             "the lane has no issues")
        if entries is None:
            return Lane(name, machine, sites, (), complete=False)
        # Every site the lane writes counts, an unknown one too: an issue with no prefix may have meant it.
        shared = any(site != sites[0] for site in table["sites"])
        issues, complete = self.issues(entries, sites, shared, held, where)
        return Lane(name, machine, sites, issues, complete)

    def machine(self, table, where) -> str | None:
        machine = self.value(table, "machine", where, BAD_LANE, _is_string, "a machine's name", LANE_OUT)
        if machine is None or machine in self.machines:
            return machine
        self.problem(UNKNOWN_MACHINE, f"{where}.machine", "no [machine.<name>] table in the installation config "
                     f"is named {quoted(machine)}; {LANE_OUT}")
        return None

    def lane_sites(self, table, where) -> tuple[str, ...]:
        """The lane's sites that this installation has; () when none is left."""
        written = self.value(table, "sites", where, BAD_SITE, _is_list, "a list of site names", LANE_OUT)
        if written is None:
            return ()
        kept = []
        for n, site in enumerate(written, 1):
            place = f"{where}.sites[{n}]"
            if not isinstance(site, str):
                self.problem(BAD_SITE, place, _wrong("this site", "a site name", site, "it is left out"))
            elif site not in self.sites:
                self.problem(UNKNOWN_SITE, place, f"{quoted(site)} is not a site in the devagent config; "
                             "it is left out")
            elif site in kept:
                self.problem(BAD_SITE, place, f"{quoted(site)} is already in this list; it counts once")
            else:
                kept.append(site)
        if not kept:
            self.problem(NO_SITE, f"{where}.sites", f"the lane has no site of this installation; {LANE_OUT}")
        return tuple(kept)

    def issues(self, entries, sites, shared, held, where) -> tuple[tuple[LaneIssue, ...], bool]:
        """The lane's issues, and its `complete`."""
        kept, complete = [], True
        for n, entry in enumerate(entries, 1):
            place = f"{where}.issues[{n}]"
            before = len(self.problems)
            found = self.entry(entry, sites, shared, place)
            sound = len(self.problems) == before
            complete = complete and sound
            if found is None:
                continue
            key, held_back, note = found
            held_back = held or held_back
            # An entry takes its issue even when its other keys leave it out, so a second, plain
            # entry cannot drop a hold that was written with a mistake in it.
            first, first_kept, first_held = self.issue_places.setdefault(key, (place, sound, held_back))
            if first != place:
                complete = complete and first_kept
                lost = " and is not held back there" if held_back and first_kept and not first_held else ""
                site, issue = key
                self.problem(REPEATED_ISSUE, place, f"{quoted(issue)} of {quoted(site)} is already listed at "
                             f"{first}{lost}; {ENTRY_OUT}")
            elif sound:
                kept.append(self.matched(key, held_back, note, place))
        return tuple(kept), complete

    def entry(self, entry, sites, shared, place):
        """((site, issue), held back, note), or None when the entry names no usable issue.
        Every fault of the entry is named; any one leaves it out."""
        if isinstance(entry, str):
            key = self.issue_key(entry, sites, shared, place, place)
            return None if key is None else (key, False, None)
        if not isinstance(entry, dict):
            self.problem(BAD_ISSUE, place, _wrong("this entry", "an issue id or a table", entry, ENTRY_OUT))
            return None
        self.unknown_keys(entry, ENTRY_KEYS, place, ENTRY_OUT)
        text = self.value(entry, "issue", place, BAD_ISSUE, _is_string, "an issue id", ENTRY_OUT)
        key = None if text is None else self.issue_key(text, sites, shared, place, f"{place}.issue")
        held_back = note = None
        if "held_back" in entry:
            held_back = self.value(entry, "held_back", place, BAD_ISSUE, _is_flag, "true or false", ENTRY_OUT)
        if "note" in entry:
            note = self.value(entry, "note", place, BAD_ISSUE, _is_line, "text on one line", ENTRY_OUT)
        return None if key is None else (key, bool(held_back), note or None)

    def issue_key(self, text, sites, shared, place, id_place) -> tuple[str, str] | None:
        """(site, issue) for `<issue>` or `<site>:<issue>`, or None after naming what is wrong."""
        if ":" in text:
            ref = classify(text, sites[0])  # the one home of the <site>:<id> form
            if ref.kind == "malformed":
                self.problem(BAD_ISSUE, id_place, f"{quoted(text)} is not <site>:<issue>; {ENTRY_OUT}")
            elif ref.site not in sites:
                self.problem(BAD_ISSUE, id_place, f"{quoted(ref.site)} is not one of the lane's sites; {ENTRY_OUT}")
            else:
                return ref.site, ref.issue
        elif not ID_TOKEN_RE.fullmatch(text):
            self.problem(BAD_ISSUE, id_place, f"{quoted(text)} is not an issue id (it must match "
                         f"{ID_TOKEN_RE.pattern}); {ENTRY_OUT}")
        elif shared:
            self.problem(NO_PREFIX, place, f"{quoted(text)} names no site, and the lane lists more than one: "
                         f"write <site>:{text}; {ENTRY_OUT}")
        else:
            return sites[0], text
        return None

    def matched(self, key, held_back, note, place) -> LaneIssue:
        """The issue with its leaf, or flagged when it has none."""
        site, issue = key
        leaves, unmatched = self.sites[site], None
        leaf = None if leaves is None else leaves.get(issue)
        if leaves is None:
            unmatched = LEAVES_UNKNOWN
            self.problem(unmatched, place, f"the leaves of site {quoted(site)} are not known, so {quoted(issue)} "
                         "cannot be looked up; the issue is kept")
        elif leaf is None:
            unmatched = NO_LEAF
            self.problem(unmatched, place, f"no leaf on {quoted(site)} has issue {quoted(issue)}; the issue is kept")
        return LaneIssue(site, issue, held_back, note, leaf, unmatched)


def _version_problem(data) -> LaneProblem | None:
    version = data.get("lane_plan_version")
    if type(version) is int and version == LANE_PLAN_VERSION:
        return None
    found = f"is {describe(version)}" if "lane_plan_version" in data else "is missing"
    return LaneProblem(BAD_VERSION, "lane_plan_version", f"lane_plan_version {found}; this Gantry reads "
                       f"{LANE_PLAN_VERSION}, so {LABEL} is not read")


def read_lane_plan(config, roots, leaves) -> LanePlan | None:
    """The installation's lane plan, or None when the config names none.

    `leaves` is gantry.milestone.site_leaves' result: every site of the
    devagent config, with its leaves in WBS.md order, or None when the site
    was not built."""
    if config.lane_plan is None:
        return None
    try:
        data = read_toml(roots, config.lane_plan, LABEL, f"{LABEL} ", key="lane_plan")
    except ConfigError as e:
        return LanePlan((), (LaneProblem(PLAN_UNREADABLE, None, e.reason),), False)
    problem = _version_problem(data)
    if problem is not None:
        return LanePlan((), (problem,), False)
    reader = _Reader(config.machines, leaves)
    lanes = reader.plan(data)
    return LanePlan(lanes, tuple(reader.problems), True)
