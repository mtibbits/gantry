"""The lane plan: the operator's lanes, and the issues each takes in order (#283).

    read_lane_plan(config, roots, leaves) -> LanePlan | None

A lane is one place where a Claude session works through issues in order. The
operator writes the plan by hand, so a fault in it is a named problem, never an
exception, and never hides the lanes that can be read. The file is read
through the run's roots only, afresh at every call. docs/lane-plan.md is the
format's contract. No command calls this yet.

A lane's name and an issue's note come back exactly as written, markup and
control characters included: a page that shows one escapes it. A problem's
message is one printable line and holds no path.
"""

from dataclasses import dataclass

from gantry.config import ConfigError, describe, quoted, read_toml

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
KINDS = (PLAN_UNREADABLE, BAD_VERSION, UNKNOWN_KEY, BAD_LANE, UNKNOWN_MACHINE, REPEATED_LANE, BAD_SITE,
         UNKNOWN_SITE, NO_SITE, BAD_ISSUE)

# The keys the format has. Any other is an unknown key.
PLAN_KEYS = ("lane_plan_version", "lane")
LANE_KEYS = ("name", "machine", "sites", "issues")

LANE_OUT = "the lane is left out"


@dataclass(frozen=True)
class LaneProblem:
    kind: str  # one of KINDS
    where: str | None  # the key path, counted from 1, as in lane[2].issues[3]; None is the whole file
    message: str  # one printable line, a whole sentence without `where`; never a path


@dataclass(frozen=True)
class Lane:
    """One lane; every tuple is in the file's order."""

    name: str
    machine: str
    sites: tuple[str, ...]
    issues: tuple
    # False when some of the issues could not be read. Only a complete lane may be called empty.
    complete: bool


@dataclass(frozen=True)
class LanePlan:
    lanes: tuple[Lane, ...]
    problems: tuple[LaneProblem, ...]
    read: bool  # False when the file or its version could not be read: one problem says why


def _one_line(text: str) -> bool:
    # splitlines on purpose: every character it breaks at, U+2028 and U+0085 included, would
    # break the line somewhere the text is shown. This parses no line.
    return text == "" or text.splitlines() == [text]


def _is_name(value) -> bool:
    return isinstance(value, str) and value.strip() != "" and _one_line(value)


def _is_string(value) -> bool:
    return isinstance(value, str)


def _is_list(value) -> bool:
    return isinstance(value, list)


def _wrong(subject: str, rule: str, value, result: str) -> str:
    got = quoted(value) if isinstance(value, str) else describe(value)
    return f"{subject} must be {rule}, not {got}; {result}"


class _Reader:
    """One read of one plan: the problems so far, and the names already taken."""

    def __init__(self, machines, leaves):
        self.machines = machines
        self.sites = leaves
        self.problems = []
        self.lane_names = {}  # (machine, name) -> the place of the lane that has it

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

    def unknown_keys(self, table, known, where):
        for key in table:
            if key not in known:
                self.problem(UNKNOWN_KEY, where, f"unknown key {quoted(key)}; it is ignored")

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
        self.unknown_keys(table, LANE_KEYS, where)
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
        return Lane(name, machine, sites, (), complete=entries is not None)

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
