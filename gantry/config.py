"""The installation config: one TOML file that says where an installation's
data lives (#7). docs/config.md is its reference.

Every key is a row of KEYS, SITE_KEYS, REQUIREMENTS_KEYS, REFRESH_KEYS,
MACHINE_KEYS, LIVE_KEYS, PROMETHEUS_KEYS, SERVE_KEYS, LOOK_BACK_KEYS or LINK_KEYS. A later issue adds a key
by adding a row here, a field that load_config fills, a row in docs/config.md (tests enforce
both) and a sample entry.
"""

import ipaddress
import math
import os
import re
import tomllib
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import PurePath, PurePosixPath, PureWindowsPath
from typing import Literal, NamedTuple

from gantry.links import ADDRESS_RE, SERVICE_RE, bad_bracket_host, bad_number_host
from gantry.roots import BOM, CONFIG_KEY, bootstrap_roots, read_utf8_confined
from gantry.roots import error_reason  # noqa: F401  # re-exported: other modules import it from gantry.config

CONFIG_VERSION = 2
DEFAULT_BR_NAMESPACE = "life"

# devagent's ID_TOKEN_RE (scripts/lib/wbs-parser.py); used with fullmatch.
ID_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")

# A `[serve] hostnames` entry (#64): a DNS name, with no port, scheme or wildcard; used with fullmatch.
HOSTNAME_RE = re.compile(r"[A-Za-z0-9.-]{1,253}")

# A `prometheus_label` (#287): a classic Prometheus label name, without the "__" names Prometheus reserves; used
# with fullmatch. Prometheus 3 also takes other UTF-8 names, in a quoted form that Prometheus 2 refuses.
LABEL_NAME_RE = re.compile(r"(?!__)[a-zA-Z_][a-zA-Z0-9_]*")
# The most characters in a `prometheus_value`: it is part of a request line.
LABEL_VALUE_MAX = 128


class ConfigError(Exception):
    """A config Gantry refuses. The message starts with the file it is about."""

    reason: str | None = None  # read_toml's message without that file, for a report that holds no path


class PathError(ValueError):
    """A path value Gantry refuses; the message is the reason, not the key."""


@dataclass(frozen=True)
class Key:
    name: str
    kind: str
    required: bool
    default: object
    owner: str
    doc_name: str
    root: str | None = None  # a path key's root kind, "file" or "directory" (#59)


KEYS = (
    Key("config_version", "int", True, None, "#7", "`config_version`"),
    Key("devagent_config", "path", True, None, "#7", "`devagent_config`", "file"),
    Key("portfolio_json", "path", True, None, "#12", "`portfolio_json`", "file"),
    Key("output_dir", "path", True, None, "#9", "`output_dir`", "directory"),
    Key("as_of", "date", False, None, "every dated view", "`as_of`"),
    Key("default_unit_hours", "positive_number", False, 6, "#9", "`default_unit_hours`"),
    Key("portfolio_file", "path", False, None, "#22", "`portfolio_file`", "file"),
    Key("fires_list", "path", False, None, "#30", "`fires_list`", "file"),
    Key("fires_check_days", "int_min_1", False, 3, "#30", "`fires_check_days`"),
    Key("requirements", "table", False, None, "#15", "`[requirements]`"),
    Key("site", "table", False, None, "#7", "`[site.<name>]`"),
    Key("refresh", "table", False, None, "#35", "`[refresh]`"),
    Key("machine", "table", False, None, "#278", "`[machine.<name>]`"),
    Key("live", "table", False, None, "#278", "`[live]`"),
    Key("prometheus", "table", False, None, "#287", "`[prometheus]`"),
    Key("lane_plan", "path", False, None, "#283", "`lane_plan`", "file"),
    Key("serve", "table", False, None, "#64", "`[serve]`"),
    Key("look_back", "table", False, None, "#300", "`[look_back]`"),
    Key("link", "tables", False, (), "#293", "`[[link]]`"),
)

SITE_KEYS = (
    Key("requirements", "path", False, None, "#15", "`requirements`", "file"),
    Key("estimates", "path_or_false", False, None, "#10", "`estimates`", "file"),
    Key("history", "path", False, None, "#28", "`history`", "directory"),
    Key("verification", "path_or_paths", False, None, "#71", "`verification`", "file"),
)

# Every kind whose value is a path, or holds paths: each such key needs a root kind (#59, #71).
PATH_KINDS = ("path", "path_or_false", "path_or_paths")

# The most results files one `verification` list may name (#71): refused now, so the
# bound can be raised later without a break.
VERIFICATION_MAX = 64

REQUIREMENTS_KEYS = (
    Key("br_namespace", "id_token", False, DEFAULT_BR_NAMESPACE, "#15", "`br_namespace`"),
)

# The refresh job's table (#35): gantry refresh reads it. A build reads `dir`, as a root and for the update
# record, and `interval_minutes`, both for the daily page (#34).
REFRESH_KEYS = (
    Key("dir", "path", False, None, "#35", "`dir`", "directory"),
    Key("interval_minutes", "int_1_to_1440", False, 15, "#35", "`interval_minutes`"),
    Key("update", "commands", False, (), "#35", "`update`"),
    Key("step_timeout_minutes", "int_1_to_1440", False, 10, "#35", "`step_timeout_minutes`"),
)
_REFRESH_KEYS_BY_NAME = {key.name: key for key in REFRESH_KEYS}

# One table per machine whose live snapshot Gantry reads (#278, gantry.live_snapshot): from a file, or from
# an address (#282, gantry.live_fetch). Each table has one of the two; the loader checks that.
MACHINE_KEYS = (
    Key("file", "path", False, None, "#278", "`file`", "file"),
    Key("url", "string", False, None, "#282", "`url`"),
    Key("prometheus_label", "string", False, None, "#287", "`prometheus_label`"),
    Key("prometheus_value", "string", False, None, "#287", "`prometheus_value`"),
    Key("travels", "bool", False, False, "#287", "`travels`"),
    Key("link", "table", False, None, "#289", "`link`"),
)
_MACHINE_KEYS_BY_NAME = {key.name: key for key in MACHINE_KEYS}
LIVE_KEYS = (
    Key("max_age_seconds", "int_1_to_86400", False, 120, "#278", "`max_age_seconds`"),
    Key("fetch_timeout_seconds", "int_3_to_60", False, 3, "#282", "`fetch_timeout_seconds`"),
)
_LIVE_KEYS_BY_NAME = {key.name: key for key in LIVE_KEYS}

# The Prometheus server that says how each machine is (#287, gantry.machine_health): an address, or a file of
# answers. The table has one of the two; the loader checks that. A figure over its limit makes a machine strained.
PROMETHEUS_KEYS = (
    Key("url", "string", False, None, "#287", "`url`"),
    Key("file", "path", False, None, "#287", "`file`", "file"),
    Key("answered_within_seconds", "int_90_to_3600", False, 90, "#287", "`answered_within_seconds`"),
    Key("load_per_core_limit", "load_limit", False, 2, "#287", "`load_per_core_limit`"),
    Key("cpu_percent_limit", "percent", False, 95, "#287", "`cpu_percent_limit`"),
    Key("memory_percent_limit", "percent", False, 90, "#287", "`memory_percent_limit`"),
    Key("disk_percent_limit", "percent", False, 95, "#287", "`disk_percent_limit`"),
    Key("sensor_percent_limit", "percent", False, 98, "#287", "`sensor_percent_limit`"),
    Key("leave_out_disks", "strings", False, (), "#287", "`leave_out_disks`"),
    Key("leave_out_sensors", "strings", False, (), "#348", "`leave_out_sensors`"),
)

# The page server's table (#64): only gantry serve reads it. The loader checks each value's
# kind; gantry serve alone checks that `address` is set and is an address it may bind.
SERVE_KEYS = (
    Key("address", "string", False, None, "#64", "`address`"),
    Key("port", "int_1_to_65535", False, 8080, "#64", "`port`"),
    Key("hostnames", "hostnames", False, (), "#64", "`hostnames`"),
    Key("live_pages", "bool", False, False, "#290", "`live_pages`"),
)
_SERVE_KEYS_BY_NAME = {key.name: key for key in SERVE_KEYS}

# The look-back pages' table (#300): a full build reads it, and with no table writes no such page.
LOOK_BACK_KEYS = (
    Key("week_start", "string", False, "monday 00:00", "#300", "`week_start`"),
    Key("weeks", "int_1_to_26", False, 4, "#300", "`weeks`"),
)
_LOOK_BACK_KEYS_BY_NAME = {key.name: key for key in LOOK_BACK_KEYS}

# `[look_back] week_start` (#300): a day and a 24-hour time with one space between; used with
# fullmatch. Any case of the day is taken.
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
WEEK_START_RE = re.compile(
    rf"({'|'.join(WEEKDAYS)}) ([01][0-9]|2[0-3]):([0-5][0-9])",
    re.ASCII | re.IGNORECASE,
)

# One table per link of the installation's own: in the navigation bar (#293), or beside a machine's health (#289).
LINK_KEYS = (
    Key("label", "string", True, None, "#293", "`label`"),
    Key("address", "string", True, None, "#293", "`address`"),
    Key("allow_http", "bool", False, False, "#293", "`allow_http`"),
)
_LINK_KEYS_BY_NAME = {key.name: key for key in LINK_KEYS}
# The most links, and the most characters in a label and in an address (#293). The bar is one
# line on a phone; the address limit also bounds the memory ADDRESS_RE takes.
LINKS_MAX = 8
LABEL_MAX = 30
ADDRESS_MAX = 2048

_KEYS_BY_NAME = {key.name: key for key in KEYS}


def missing_root_kinds(*registries) -> list[str]:
    """The names of the path keys that have no root kind: each must have one."""
    return [key.name for registry in registries for key in registry
            if key.kind in PATH_KINDS and key.root not in ("file", "directory")]


def labelled_paths(dotted: str, value) -> tuple:
    """A path value's entries, each with the label reports name it by (#71).

    One path, a string or a PurePath, keeps the key's own name; the entries of a
    list or tuple are numbered from 1, as in `site.s.verification[2]`. None and
    False give (). The one home of that label rule: the loader's path error,
    `config_roots` and the results reader all read it.
    """
    if value is None or value is False:
        return ()
    if isinstance(value, (str, PurePath)):
        return ((dotted, value),)
    return tuple((f"{dotted}[{n}]", item) for n, item in enumerate(value, 1))


@dataclass(frozen=True)
class SiteOverride:
    requirements: PurePath | None
    estimates: PurePath | Literal[False] | None
    # Last and defaulted: callers build SiteOverride(requirements, estimates) positionally.
    history: PurePath | None = None
    # The site's results files (#71): one path, or a tuple of them in the order written;
    # the written form is kept because a report's label depends on it (labelled_paths).
    verification: PurePath | tuple[PurePath, ...] | None = None


@dataclass(frozen=True)
class RequirementsSettings:
    br_namespace: str


@dataclass(frozen=True)
class RefreshSettings:
    """The `[refresh]` table, defaults filled; `update` is a tuple of commands,
    each a tuple of words."""

    dir: PurePath | None
    interval_minutes: int
    update: tuple[tuple[str, ...], ...]
    step_timeout_minutes: int


@dataclass(frozen=True)
class LinkSettings:
    """One of the installation's own links: a `[[link]]` table, for the navigation bar (#293), or a machine's `link`
    (#289)."""

    label: str
    address: str
    allow_http: bool


@dataclass(frozen=True)
class MachineSettings:
    """A `[machine.<name>]` table: where the machine's live snapshot is read from, one of the two, and the label
    that Prometheus knows the machine by, both parts or neither (#287)."""

    file: PurePath | None
    url: str | None = None
    prometheus_label: str | None = None
    prometheus_value: str | None = None
    travels: bool = False  # it may be out of reach with nothing wrong
    link: LinkSettings | None = None  # shown beside the machine's health on the lane board (#289)


@dataclass(frozen=True)
class LiveSettings:
    """The `[live]` table, defaults filled."""

    max_age_seconds: int
    fetch_timeout_seconds: int


@dataclass(frozen=True)
class PrometheusSettings:
    """The `[prometheus]` table, defaults filled: one of `url` and `file`, and the limits (#287)."""

    url: str | None
    file: PurePath | None
    answered_within_seconds: int
    load_per_core_limit: int | float
    cpu_percent_limit: int | float
    memory_percent_limit: int | float
    disk_percent_limit: int | float
    sensor_percent_limit: int | float
    leave_out_disks: tuple[str, ...]
    leave_out_sensors: tuple[str, ...]


@dataclass(frozen=True)
class ServeSettings:
    """The `[serve]` table, defaults filled; `hostnames` keeps the order written."""

    address: str | None
    port: int
    hostnames: tuple[str, ...]
    live_pages: bool = False  # ask live_pages_on, which also needs a lane plan and a machine


class WeekStart(NamedTuple):
    """When a look-back week starts (#300): the day, 0 for Monday, and the local time."""

    weekday: int
    at: time


@dataclass(frozen=True)
class LookBackSettings:
    """The `[look_back]` table, defaults filled: `weeks` counts the weeks before the one in progress."""

    week_start: WeekStart
    weeks: int


@dataclass(frozen=True)
class Config:
    path: PurePath
    config_version: int
    devagent_config: PurePath
    # devagent's portfolio JSON (#12): every site's nodes, read through gantry.portfolio_json.
    portfolio_json: PurePath
    output_dir: PurePath
    as_of: date
    default_unit_hours: int | float
    portfolio_file: PurePath | None
    fires_list: PurePath | None
    requirements: RequirementsSettings
    sites: dict[str, SiteOverride]
    fires_check_days: int
    refresh: RefreshSettings
    machines: dict[str, MachineSettings]  # in file order
    live: LiveSettings
    prometheus: PrometheusSettings | None  # None with no `[prometheus]` table (#287)
    lane_plan: PurePath | None  # the operator's lanes (#283), read by gantry.lane_plan
    serve: ServeSettings
    look_back: LookBackSettings | None  # None with no `[look_back]` table: no look-back page is written (#300)
    links: tuple[LinkSettings, ...]  # the `[[link]]` tables in file order (#293)
    # Not a key: true when the file wrote as_of, so a run can tell a pinned
    # date from the load-time default (#30's reference time).
    as_of_pinned: bool


# --- paths ---------------------------------------------------------------------


def classify_path(raw: str, flavour: str) -> Literal["absolute", "relative", "foreign"]:
    """Classify a path string under one operating system's rules.

    `flavour` is "nt" or "posix" (callers pass os.name). A path that is
    absolute only under the other system's rules is "foreign": it must never
    be joined to a base folder.
    """
    w = PureWindowsPath(raw)
    if flavour == "nt":
        if w.is_absolute():
            return "absolute"
    elif flavour == "posix":
        if PurePosixPath(raw).is_absolute():
            return "absolute"
    else:
        raise ValueError(f"unknown path flavour {flavour!r}")
    if w.drive or w.root:
        return "foreign"
    return "relative"


def _expand_tilde(raw: str, flavour: str) -> str:
    """Expand a bare ~ (alone, or followed by a separator); refuse ~name."""
    if not raw.startswith("~"):
        return raw
    seps = ("/", "\\") if flavour == "nt" else ("/",)
    if raw != "~" and raw[1] not in seps:
        raise PathError("uses ~ with a user name; only a bare ~ is expanded")
    home = os.path.expanduser("~")
    if home.startswith("~"):
        raise PathError("starts with ~ but the home folder cannot be found")
    return home + raw[1:]


def resolve_path(raw: str, base_dir, *, flavour: str) -> PurePath:
    """Make a config path absolute, lexically (no filesystem access).

    A bare ~ expands; a relative path joins `base_dir`, the folder of the file
    that holds it; a path absolute only on another OS is refused.
    """
    expanded = _expand_tilde(raw, flavour)
    kind = classify_path(expanded, flavour)
    if kind == "foreign":
        w = PureWindowsPath(expanded)
        if flavour == "nt" and w.drive and not w.root:
            raise PathError("is drive-relative; write it absolute or relative")
        raise PathError("is rooted but not absolute on this operating system (a path for another OS?)")
    if kind == "relative":
        return PurePath(os.path.normpath(os.path.join(os.fspath(base_dir), expanded)))
    return PurePath(os.path.normpath(expanded))


# --- types -----------------------------------------------------------------------

# The most minutes a [refresh] key may name (a day): interval_minutes and
# step_timeout_minutes. update.json's reader holds its recorded interval to
# the same bound.
REFRESH_MINUTES_MAX = 1440
# The most seconds [live] max_age_seconds may name (a day).
LIVE_SECONDS_MAX = 86400
# The most weeks [look_back] weeks may name (half a year), before the week in progress (#300).
LOOK_BACK_WEEKS_MAX = 26
# The least and the most seconds [live] fetch_timeout_seconds may name (#282): a machine's service may
# wait two seconds before it answers, so the least is more than that.
FETCH_SECONDS_MIN, FETCH_SECONDS_MAX = 3, 60
# The least and the most seconds [prometheus] answered_within_seconds may name (#287): a Prometheus that asks
# less often needs a longer window, and none needs a shorter one.
ANSWERED_SECONDS_MIN, ANSWERED_SECONDS_MAX = 90, 3600

# The kinds that are an integer between two limits -> the limits.
_INT_LIMITS = {"int_1_to_1440": (1, REFRESH_MINUTES_MAX), "int_1_to_86400": (1, LIVE_SECONDS_MAX),
               "int_1_to_26": (1, LOOK_BACK_WEEKS_MAX), "int_3_to_60": (FETCH_SECONDS_MIN, FETCH_SECONDS_MAX),
               "int_90_to_3600": (ANSWERED_SECONDS_MIN, ANSWERED_SECONDS_MAX)}
# The kinds that are a number over 0 -> the most it may be (#287).
_NUMBER_LIMITS = {"percent": 100, "load_limit": 1000}

_KIND_TEXT = {
    "int": "an integer",
    "int_min_1": "an integer, 1 or more",
    **{kind: f"an integer from {low} to {high}" for kind, (low, high) in _INT_LIMITS.items()},
    **{kind: f"a number over 0 and at most {high}" for kind, high in _NUMBER_LIMITS.items()},
    "strings": "a list of non-empty strings",
    "commands": "a list of commands, each a non-empty list of strings",
    "path": "a path string",
    "date": "a TOML date (YYYY-MM-DD)",
    "positive_number": "a positive number",
    "path_or_false": "a path string or false",
    "path_or_paths": "a path string or a non-empty list of path strings",
    "table": "a table",
    "tables": "a list of tables, each written as [[link]]",
    "bool": "true or false",
    "id_token": f"a name matching {ID_TOKEN_RE.pattern}",
    "string": "a string",
    "int_1_to_65535": "an integer from 1 to 65535",
    "hostnames": "a list of DNS names, each of letters, digits, '-' and '.', "
                 "with no port, scheme or wildcard",
}


def quoted(text: str) -> str:
    """An operator-written string quoted for a message (#129): always quoted,
    so '' and 'BR 1' stay visible, with control and non-ASCII characters escaped, so the
    message stays one line and a look-alike name shows. A key path segment keeps its own form."""
    return ascii(text)


def describe(value) -> str:
    """A value as a report names it: its text for a small number, else its kind."""
    if isinstance(value, bool):
        return "a boolean"
    if isinstance(value, int):
        text = str(value) if abs(value) < 10**18 else "a very large integer"
        return text
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return "an empty string" if value == "" else "a string"
    if isinstance(value, datetime):
        return "a date-time"
    if isinstance(value, date):
        return "a date"
    if isinstance(value, time):
        return "a time"
    if isinstance(value, dict):
        return "a table"
    if isinstance(value, list):
        return "an array"
    return type(value).__name__


def finite_number(value) -> bool:
    """An int or a float, never a bool, that converts to a finite float.

    Never raises: an int too large to convert to a float is not finite.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _kind_ok(kind: str, value) -> bool:
    if kind == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "int_min_1":
        return _kind_ok("int", value) and value >= 1
    if kind in _INT_LIMITS:
        low, high = _INT_LIMITS[kind]
        return _kind_ok("int", value) and low <= value <= high
    if kind in _NUMBER_LIMITS:
        return finite_number(value) and 0 < value <= _NUMBER_LIMITS[kind]
    if kind == "strings":
        return isinstance(value, list) and all(isinstance(item, str) and item for item in value)
    if kind == "commands":
        return isinstance(value, list) and all(
            isinstance(command, list) and command and all(isinstance(word, str) for word in command)
            for command in value
        )
    if kind == "path":
        return isinstance(value, str) and value != ""
    if kind == "date":
        return isinstance(value, date) and not isinstance(value, datetime)
    if kind == "positive_number":
        return finite_number(value) and value > 0
    if kind == "path_or_false":
        return value is False or (isinstance(value, str) and value != "")
    if kind == "path_or_paths":
        if isinstance(value, list):
            return bool(value) and all(_kind_ok("path", item) for item in value)
        return _kind_ok("path", value)
    if kind == "table":
        return isinstance(value, dict)
    if kind == "tables":
        return isinstance(value, list) and all(isinstance(item, dict) for item in value)
    if kind == "bool":
        return isinstance(value, bool)
    if kind == "id_token":
        return isinstance(value, str) and ID_TOKEN_RE.fullmatch(value) is not None
    if kind == "string":
        return isinstance(value, str)
    if kind == "int_1_to_65535":
        return _kind_ok("int", value) and 1 <= value <= 65535
    if kind == "hostnames":
        return isinstance(value, list) and all(hostname_ok(item) for item in value)
    raise ValueError(f"unknown key kind {kind!r}")


def hostname_ok(value) -> bool:
    """A name a server may be addressed by: a DNS name by HOSTNAME_RE, never an IP address,
    since the bound address is matched by value and a listed address would widen it."""
    if not isinstance(value, str) or HOSTNAME_RE.fullmatch(value) is None:
        return False
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return True
    return False


def _key_phrase(names) -> str:
    """The names quoted after "key" or "keys", as in: keys 'a', 'b'."""
    noun = "key" if len(names) == 1 else "keys"
    return noun + " " + ", ".join(f"'{name}'" for name in names)


def _table_problem(table, registry, prefix) -> str | None:
    """The first problem with a table's keys, or None: unknown keys, then
    missing required keys, then the first value of the wrong kind. `prefix`
    ("" or "site.<name>.") makes each key name dotted.
    """
    names = {key.name for key in registry}
    unknown = [prefix + name for name in table if name not in names]
    if unknown:
        return f"unknown {_key_phrase(unknown)}"
    missing = [prefix + key.name for key in registry if key.required and key.name not in table]
    if missing:
        return f"missing required {_key_phrase(missing)}"
    for key in registry:
        if key.name in table and not _kind_ok(key.kind, table[key.name]):
            return (
                f"{_key_phrase([prefix + key.name])} must be {_KIND_TEXT[key.kind]}, "
                f"not {describe(table[key.name])}"
            )
    return None


# --- the loader ------------------------------------------------------------------

def read_toml(roots, path, name: str, subject: str, *, key) -> dict:
    """Read a TOML file under `roots`; raise ConfigError naming the file on any failure.

    `name` is what "cannot read ..." calls the file; `subject` prefixes the
    other messages ("" or "the devagent config "); `key` names it in a refusal.
    The error's `reason` is the message without the file.
    """
    def refused(reason):
        error = ConfigError(f"{path}: {reason}")
        error.reason = reason
        return error

    text, unread = read_utf8_confined(roots, path, key=key)
    if unread is not None:
        if unread.kind == "not_utf8":
            raise refused(f"{subject}is not valid UTF-8 at byte {unread.detail}")
        raise refused(f"cannot read {name}: {unread.detail}")
    if text.startswith(BOM):
        raise refused(f"{subject}starts with a UTF-8 byte-order mark; save it without one")
    try:
        return tomllib.loads(text)
    except (ValueError, RecursionError) as e:
        # ValueError: TOMLDecodeError and the integer-digit limit.
        # RecursionError: valid TOML nested deeply enough to exhaust the
        # recursion limit while parsing (a few hundred levels, not the limit's
        # number), which portfolio_file._load_settings also catches.
        raise refused(f"{subject}is not valid TOML: {e}") from None


def _check_address(dotted, address, pattern, rule, fail):
    """Refuse an address that is too long, that `pattern` does not match whole (`rule` says what it may be) or
    whose host is a bad_bracket_host or a bad_number_host. It is never printed: a refused one may hold a user name
    and a password."""
    if len(address) > ADDRESS_MAX:
        raise fail(f"key '{dotted}' must be at most {ADDRESS_MAX} characters")
    if pattern.fullmatch(address) is None or bad_bracket_host(address):
        raise fail(f"key '{dotted}' must be an address such as {rule}")
    if bad_number_host(address):
        raise fail(f"key '{dotted}' has a host that ends in a number but is not an IP address "
                   "of four numbers from 0 to 255")


SERVICE_RULE = ('"{example}": http or https, '
                "a host of lower-case letters, digits, '-' and '.' or an IPv6 address in brackets, "
                "an optional port, and a path of letters, digits and '._~-', "
                "with no user name, query or fragment")
MACHINE_RULE = SERVICE_RULE.format(example="https://gannet.example:8443/snapshot.json")
PROMETHEUS_RULE = SERVICE_RULE.format(example="https://prometheus.example:9090")


def _check_label(dotted, table, fail):
    """Refuse a machine's Prometheus label with one part only, a name Prometheus does not allow or reserves, or a
    value that is empty, too long or not printable (#287)."""
    keys = ("prometheus_label", "prometheus_value")
    given = [key for key in keys if key in table]
    if len(given) == 1:
        raise fail(f"keys '{dotted}.{keys[0]}' and '{dotted}.{keys[1]}' go together; only '{given[0]}' is set")
    if not given:
        return
    name, value = (table[key] for key in keys)
    if LABEL_NAME_RE.fullmatch(name) is None:
        raise fail(f"key '{dotted}.prometheus_label' must be a Prometheus label name of ASCII letters, digits "
                   f"and '_', with no digit first and not '__' first, not {quoted(name)}")
    if not (1 <= len(value) <= LABEL_VALUE_MAX and value.isprintable()):
        raise fail(f"key '{dotted}.prometheus_value' must be 1 to {LABEL_VALUE_MAX} printable characters, "
                   f"not {quoted(value)}")


def _link(table, dotted, fail) -> LinkSettings:
    """One link's table, checked, for the bar and for a machine alike."""
    problem = _table_problem(table, LINK_KEYS, dotted + ".")
    if problem:
        raise fail(problem)
    link = LinkSettings(table["label"], table["address"],
                        table.get("allow_http", _LINK_KEYS_BY_NAME["allow_http"].default))
    label, address = link.label, link.address
    if not (1 <= len(label) <= LABEL_MAX and label.isprintable() and label == label.strip()):
        raise fail(f"key '{dotted}.label' must be 1 to {LABEL_MAX} printable characters "
                   f"with no space at either end, not {quoted(label)}")
    _check_address(f"{dotted}.address", address, ADDRESS_RE,
                   '"https://monitor.example/computers?view=all": https, or http with allow_http = true, '
                   "a host of lower-case letters, digits, '-' and '.', an optional port, "
                   "a path of letters, digits and '._~-', and a query of letters, digits and '._~&=-'", fail)
    if address.startswith("http:") and not link.allow_http:
        raise fail(f"key '{dotted}.address' is http: write https, or set allow_http = true in this table")
    return link


def _links(tables, fail) -> tuple[LinkSettings, ...]:
    """The `[[link]]` tables, checked; the first problem raises fail(message)."""
    if len(tables) > LINKS_MAX:
        raise fail(f"key 'link' lists more than {LINKS_MAX} links ({len(tables)})")
    return tuple(_link(table, f"link[{n}]", fail) for n, table in enumerate(tables, 1))


def live_pages_on(config) -> bool:
    """Whether `gantry serve` draws live pages (#290), and a build writes the data they need: the one rule for both."""
    return config.serve.live_pages and config.lane_plan is not None and bool(config.machines)


def load_config(path) -> Config:
    """Load and check an installation config; raise ConfigError if refused."""
    file = str(path)

    def fail(message):
        return ConfigError(f"{file}: {message}")

    # The roots start as the --config file alone (#59).
    raw = read_toml(bootstrap_roots(path), path, "the config", "", key=CONFIG_KEY)

    # The version first, so a newer file reports its version, not its new keys.
    if "config_version" not in raw:
        raise fail(f"no config_version; this Gantry reads config_version {CONFIG_VERSION}")
    version = raw["config_version"]
    if not _kind_ok("int", version):
        raise fail(f"config_version must be an integer, not {describe(version)}")
    if version > CONFIG_VERSION:
        raise fail(
            f"config_version {version} is newer than config_version {CONFIG_VERSION}, "
            "the version this Gantry reads"
        )
    if version < CONFIG_VERSION:
        # Every edit from the file's version up, so the printed remedy is the whole one (#12).
        edits = f"set config_version = {CONFIG_VERSION}"
        if version < 2:
            edits += " and add portfolio_json = \"<path>\" (devagent's portfolio JSON)"
        raise fail(
            f"config_version {version} is older than config_version {CONFIG_VERSION}, "
            f"the version this Gantry reads; {edits}; docs/config.md lists what changed"
        )

    problem = _table_problem(raw, KEYS, "")
    if problem:
        raise fail(problem)

    requirements_table = raw.get("requirements", {})
    problem = _table_problem(requirements_table, REQUIREMENTS_KEYS, "requirements.")
    if problem:
        raise fail(problem)

    refresh_table = raw.get("refresh", {})
    problem = _table_problem(refresh_table, REFRESH_KEYS, "refresh.")
    if problem:
        raise fail(problem)

    live_table = raw.get("live", {})
    problem = _table_problem(live_table, LIVE_KEYS, "live.")
    if problem:
        raise fail(problem)

    prometheus_table = raw.get("prometheus")
    if prometheus_table is not None:
        problem = _table_problem(prometheus_table, PROMETHEUS_KEYS, "prometheus.")
        if problem:
            raise fail(problem)
        if "url" in prometheus_table and "file" in prometheus_table:
            raise fail("keys 'prometheus.url' and 'prometheus.file' are both set; [prometheus] has one of them")
        if "url" not in prometheus_table and "file" not in prometheus_table:
            raise fail("key 'prometheus' has neither 'url' nor 'file'; it has one of them")
        if "url" in prometheus_table:
            _check_address("prometheus.url", prometheus_table["url"], SERVICE_RE, PROMETHEUS_RULE, fail)

    machine_tables, machine_links = raw.get("machine", {}), {}
    for name, table in machine_tables.items():
        dotted = f"machine.{name}"
        if not _kind_ok("id_token", name):
            raise fail(f"machine name {quoted(name)} must be {_KIND_TEXT['id_token']}")
        if not _kind_ok("table", table):
            raise fail(f"key '{dotted}' must be a table, not {describe(table)}")
        problem = _table_problem(table, MACHINE_KEYS, dotted + ".")
        if problem:
            raise fail(problem)
        if "file" in table and "url" in table:
            raise fail(f"keys '{dotted}.file' and '{dotted}.url' are both set; a machine has one of them")
        if "file" not in table and "url" not in table:
            raise fail(f"key '{dotted}' has neither 'file' nor 'url'; a machine has one of them")
        if "url" in table:
            _check_address(f"{dotted}.url", table["url"], SERVICE_RE, MACHINE_RULE, fail)
        _check_label(dotted, table, fail)
        if "link" in table:
            machine_links[name] = _link(table["link"], f"{dotted}.link", fail)

    serve_table = raw.get("serve", {})
    problem = _table_problem(serve_table, SERVE_KEYS, "serve.")
    if problem:
        raise fail(problem)

    look_back = None
    look_back_table = raw.get("look_back")
    if look_back_table is not None:
        problem = _table_problem(look_back_table, LOOK_BACK_KEYS, "look_back.")
        if problem:
            raise fail(problem)
        written = look_back_table.get("week_start", _LOOK_BACK_KEYS_BY_NAME["week_start"].default)
        match = WEEK_START_RE.fullmatch(written)
        if match is None:
            raise fail("key 'look_back.week_start' must be a day and a 24-hour time, "
                       f'such as "friday 09:00", not {quoted(written)}')
        look_back = LookBackSettings(
            week_start=WeekStart(WEEKDAYS.index(match[1].lower()), time(int(match[2]), int(match[3]))),
            weeks=look_back_table.get("weeks", _LOOK_BACK_KEYS_BY_NAME["weeks"].default),
        )

    links = _links(raw.get("link", _KEYS_BY_NAME["link"].default), fail)

    site_tables = raw.get("site", {})
    for name, table in site_tables.items():
        dotted = f"site.{name}"
        if not _kind_ok("table", table):
            raise fail(f"key '{dotted}' must be a table, not {describe(table)}")
        problem = _table_problem(table, SITE_KEYS, dotted + ".")
        if problem:
            raise fail(problem)
        results = table.get("verification")
        if isinstance(results, list) and len(results) > VERIFICATION_MAX:
            raise fail(f"key '{dotted}.verification' lists more than {VERIFICATION_MAX} results files "
                       f"({len(results)})")

    config_path = PurePath(os.path.abspath(path))
    base = config_path.parent

    def resolved(dotted, value):
        if value is None or value is False:
            return value
        try:
            return resolve_path(value, base, flavour=os.name)
        except PathError as e:
            raise fail(f"key '{dotted}' {e}: {value!r}") from None

    def resolved_paths(dotted, value):
        """A path-or-paths value resolved entry by entry, each named by its label;
        one path stays one path, a list becomes a tuple in order (#71)."""
        if value is None:
            return None
        entries = labelled_paths(dotted, value)
        paths = tuple(resolved(label, item) for label, item in entries)
        seen = {}
        for n, path in enumerate(paths, 1):
            same = seen.setdefault(os.path.normcase(str(path)), n)
            if same != n:
                raise fail(f"key '{dotted}' names one results file twice (entries {same} and {n})")
        return paths if isinstance(value, list) else paths[0]

    # Registry order: the first bad path reported is the first in KEYS.
    devagent_config = resolved("devagent_config", raw["devagent_config"])
    portfolio_json = resolved("portfolio_json", raw["portfolio_json"])
    output_dir = resolved("output_dir", raw["output_dir"])
    portfolio_file = resolved("portfolio_file", raw.get("portfolio_file"))
    fires_list = resolved("fires_list", raw.get("fires_list"))
    sites = {
        name: SiteOverride(
            requirements=resolved(f"site.{name}.requirements", table.get("requirements")),
            estimates=resolved(f"site.{name}.estimates", table.get("estimates")),
            history=resolved(f"site.{name}.history", table.get("history")),
            verification=resolved_paths(f"site.{name}.verification", table.get("verification")),
        )
        for name, table in site_tables.items()
    }
    refresh_dir = resolved("refresh.dir", refresh_table.get("dir"))
    machines = {
        name: MachineSettings(
            file=resolved(f"machine.{name}.file", table.get("file")),
            url=table.get("url"),
            prometheus_label=table.get("prometheus_label"),
            prometheus_value=table.get("prometheus_value"),
            travels=table.get("travels", _MACHINE_KEYS_BY_NAME["travels"].default),
            link=machine_links.get(name),
        )
        for name, table in machine_tables.items()
    }
    prometheus = None
    if prometheus_table is not None:
        values = {key.name: prometheus_table.get(key.name, key.default) for key in PROMETHEUS_KEYS}
        values["file"] = resolved("prometheus.file", values["file"])
        values["leave_out_disks"] = tuple(values["leave_out_disks"])
        values["leave_out_sensors"] = tuple(values["leave_out_sensors"])
        prometheus = PrometheusSettings(**values)
    lane_plan = resolved("lane_plan", raw.get("lane_plan"))
    as_of = raw.get("as_of")
    as_of_pinned = as_of is not None
    if as_of is None:
        as_of = date.today()  # at load time, never a def-time default
    return Config(
        path=config_path,
        config_version=version,
        devagent_config=devagent_config,
        portfolio_json=portfolio_json,
        output_dir=output_dir,
        as_of=as_of,
        default_unit_hours=raw.get("default_unit_hours", _KEYS_BY_NAME["default_unit_hours"].default),
        portfolio_file=portfolio_file,
        fires_list=fires_list,
        requirements=RequirementsSettings(
            br_namespace=requirements_table.get("br_namespace", DEFAULT_BR_NAMESPACE),
        ),
        sites=sites,
        fires_check_days=raw.get("fires_check_days", _KEYS_BY_NAME["fires_check_days"].default),
        refresh=RefreshSettings(
            dir=refresh_dir,
            interval_minutes=refresh_table.get(
                "interval_minutes", _REFRESH_KEYS_BY_NAME["interval_minutes"].default),
            update=tuple(tuple(command) for command in refresh_table.get(
                "update", _REFRESH_KEYS_BY_NAME["update"].default)),
            step_timeout_minutes=refresh_table.get(
                "step_timeout_minutes", _REFRESH_KEYS_BY_NAME["step_timeout_minutes"].default),
        ),
        machines=machines,
        live=LiveSettings(
            max_age_seconds=live_table.get("max_age_seconds", _LIVE_KEYS_BY_NAME["max_age_seconds"].default),
            fetch_timeout_seconds=live_table.get(
                "fetch_timeout_seconds", _LIVE_KEYS_BY_NAME["fetch_timeout_seconds"].default),
        ),
        prometheus=prometheus,
        lane_plan=lane_plan,
        serve=ServeSettings(
            address=serve_table.get("address", _SERVE_KEYS_BY_NAME["address"].default),
            port=serve_table.get("port", _SERVE_KEYS_BY_NAME["port"].default),
            hostnames=tuple(serve_table.get("hostnames", _SERVE_KEYS_BY_NAME["hostnames"].default)),
            live_pages=serve_table.get("live_pages", _SERVE_KEYS_BY_NAME["live_pages"].default),
        ),
        look_back=look_back,
        links=links,
        as_of_pinned=as_of_pinned,
    )
