"""Each machine's health, from the Prometheus server the installation config names (#287).

    addresses(config) -> {machine: the address that asks Prometheus about it}
    ask(config, fetch) -> {machine: (bytes, None) or (None, reason)}
    read_health(config, roots, reference, answers=..., snapshots=...) -> {machine: MachineHealth}

One request holds one query with everything about one machine, so a bad answer
costs that machine only. Prometheus does the arithmetic; Gantry chooses the
disks and sensors that count and compares with the limits.
docs/machine-health.md is the contract, and docs/config.md has the keys.

This module fetches nothing and does not import gantry/live_fetch.py: `ask` is
given it, so a build that imports this module cannot open a connection. It
reads no clock: the reference time is passed. `gantry serve` calls it for each
lane board it draws (gantry/live_page.py).
"""

import math
import re
from dataclasses import dataclass
from urllib.parse import quote

from gantry import live_snapshot
from gantry.config import finite_number
from gantry.roots import read_utf8_bytes
from gantry.strict_json import NotJson, RepeatedKey, loads

UP, STRAINED, DOWN, AWAY, UNKNOWN = HEALTHS = ("up", "strained", "down", "away", "unknown")
LOAD, CPU, MEMORY, DISK, SENSOR = "load per core", "CPU use", "memory", "disk", "sensor"

# A figure's tag in the query -> its kind and the [prometheus] key of its limit, in the order figures come in.
FIGURES = {
    "load": (LOAD, "load_per_core_limit"),
    "cpu": (CPU, "cpu_percent_limit"),
    "memory": (MEMORY, "memory_percent_limit"),
    "disk": (DISK, "disk_percent_limit"),
    "sensor": (SENSOR, "sensor_percent_limit"),
}
# What a machine can lack -> the kinds of which one will do: a Linux machine has a load and a Windows one a CPU use.
MISSING = {"load": (LOAD, CPU), "memory": (MEMORY,), "disk": (DISK,), "sensor": (SENSOR,)}

# Why a health is what it is. None quotes the server's address or its answer: a page shows them.
NOT_CONFIGURED = "Prometheus is not configured"
NO_LABEL = "the config gives no Prometheus label for this machine"
NO_ANSWER = "no usable answer from Prometheus: {reason}"
FILE_LABEL = "the health file"
FILE_NOT_JSON = "the health file is not valid JSON: {reason}"
FILE_REPEATED = "the health file uses a key twice in one object"
FILE_SHAPE = "the health file is not a JSON object"
FILE_NO_ENTRY = "the health file has no answer for this machine"
SHAPE = "Prometheus's answer does not have the expected shape"
NO_TARGET = "Prometheus has no target with this machine's label in the last {n} seconds"
NOT_NOW = "Prometheus's answer was made {n} seconds {way} the reference time; the limit is {limit}"
JUST_READ = "Prometheus says that the machine is down, but its live snapshot was just read"
NOBODY = "no target of the machine answered Prometheus in the last {n} seconds"
NO_FIGURES = "the machine answers Prometheus, but gives neither load, memory nor disk"
OVER = "{figure} is over its limit"
NO_FIGURE = "no figure for {figure}"

# File systems that hold no files on a disk.
NOT_ON_DISK = frozenset({"tmpfs", "ramfs", "devtmpfs", "rootfs"})
# A Windows volume with a drive letter; used with fullmatch. Others hold no files of the user, such as a recovery
# partition, which is always nearly full.
DRIVE_RE = re.compile(r"[A-Za-z]:")

QUERY_PATH = "/api/v1/query?query="

# The last second of the year 9999: a sample's time beyond it is no time.
LAST_SECOND = 253_402_300_799

# The least window for `rate`, in seconds: it needs two samples of a counter.
RATE_SECONDS = 300
IDLE = ',mode="idle"'
# windows_exporter 0.32.0 renamed its CPU counter. Joined by `or` and not by a name pattern: over a pattern,
# `rate` drops the name, and after an upgrade two series would share their labels.
WINDOWS_CPU = ("windows_cpu_time_seconds_total", "windows_cpu_time_total")


@dataclass(frozen=True)
class Figure:
    """One figure of a machine, in percent but for the load, and its limit from the config."""

    kind: str  # LOAD, CPU, MEMORY, DISK or SENSOR
    value: float
    limit: int | float
    where: str | None  # a disk's mount point or volume, a sensor's chip and name, as Prometheus gave it: escape it

    @property
    def over(self) -> bool:
        return self.value > self.limit


@dataclass(frozen=True)
class MachineHealth:
    machine: str  # the configured name
    health: str  # one of HEALTHS
    reasons: tuple[str, ...]
    figures: tuple[Figure, ...]  # one of each kind that could be read, the worst; none unless the machine answers
    missing: tuple[str, ...]  # keys of MISSING; none unless the machine answers


# --- the query --------------------------------------------------------------------------------


def _literal(value) -> str:
    """The value as a PromQL string. The loader admits printable characters only, so these two are all to escape."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _parts(label, value, window) -> list[tuple[str, str]]:
    """The query's parts as (tag, PromQL).

    Every selector is a range: a failed scrape ends a series for a plain selector, and a range keeps the sample
    before it. The `and` drops a CPU figure whose exporter was silent for the window, which `rate` still shows."""
    machine, rate_window = f"{label}={_literal(value)}", max(RATE_SECONDS, 2 * window)

    def last(name, more=""):
        return f"last_over_time({name}{{{machine}{more}}}[{window}s])"

    def used(free, whole):
        return f"100 - 100 * {last(free)} / {last(whole)}"

    target = "by(job,instance)"
    rate = " or ".join(f"rate({name}{{{machine}{IDLE}}}[{rate_window}s])" for name in WINDOWS_CPU)
    seen = " or ".join(last(name, IDLE) for name in WINDOWS_CPU)
    return [
        ("up", f"max(max_over_time(up{{{machine}}}[{window}s]))"),
        ("load", f"max {target}({last('node_load5')}) / count {target}({last('node_cpu_seconds_total', IDLE)})"),
        ("cpu", f"clamp_min(100 - 100 * avg {target}({rate}), 0) and on(job,instance) ({seen})"),
        ("memory", used("node_memory_MemAvailable_bytes", "node_memory_MemTotal_bytes")),
        ("memory", used("windows_memory_available_bytes", "windows_memory_physical_total_bytes")),
        ("disk", used("node_filesystem_avail_bytes", "node_filesystem_size_bytes")),
        ("disk", used("windows_logical_disk_free_bytes", "windows_logical_disk_size_bytes")),
        ("read_only", f"{last('node_filesystem_readonly')} == 1"),
        ("read_only", f"{last('windows_logical_disk_readonly')} == 1"),
        ("sensor", f"100 * {last('node_hwmon_temp_celsius')} / ({last('node_hwmon_temp_crit_celsius')} > 0)"),
    ]


def _query(label, value, window) -> str:
    """Everything about one machine in one query. The tag keeps the parts apart: `or` ignores a metric's name, so
    without it one part would hide another."""
    return " or ".join(f'label_replace({part}, "gantry", "{tag}", "", "")'
                       for tag, part in _parts(label, value, window))


def addresses(config) -> dict[str, str]:
    """{machine: address}, in config order, for each machine with a label; none without a `[prometheus] url`."""
    if config.prometheus is None or config.prometheus.url is None:
        return {}
    base, window = config.prometheus.url.rstrip("/") + QUERY_PATH, config.prometheus.answered_within_seconds
    return {name: base + quote(_query(machine.prometheus_label, machine.prometheus_value, window), safe="")
            for name, machine in config.machines.items() if machine.prometheus_label is not None}


def ask(config, fetch) -> dict:
    """What Prometheus answers about each machine, all asked at once. `fetch` is the gantry.live_fetch module,
    which only `gantry serve` may import."""
    return fetch.fetch_all(addresses(config), config.live.fetch_timeout_seconds, live_snapshot.MAX_BYTES)


# --- the answer -------------------------------------------------------------------------------


class _Unknown(Exception):
    """The machine's health is unknown, for `reason`."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _number(text) -> float | None:
    """A sample's value, or None for one that is no figure: not a number, not finite or below 0."""
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) and value >= 0 else None


def _samples(doc) -> list[tuple[dict, float, str]]:
    """The answer's samples as (labels, time, value text); _Unknown unless it is an instant query's whole answer."""
    data = doc.get("data") if isinstance(doc, dict) and doc.get("status") == "success" else None
    if not isinstance(data, dict) or data.get("resultType") != "vector" or not isinstance(data.get("result"), list):
        raise _Unknown(SHAPE)
    samples = []
    for sample in data["result"]:
        labels, value = (sample.get("metric"), sample.get("value")) if isinstance(sample, dict) else (None, None)
        if not (isinstance(labels, dict) and all(isinstance(text, str) for text in labels.values())
                and isinstance(value, list) and len(value) == 2
                and finite_number(value[0]) and 0 <= value[0] <= LAST_SECOND and isinstance(value[1], str)):
            raise _Unknown(SHAPE)
        samples.append((labels, value[0], value[1]))
    return samples


def _same_disk(labels) -> frozenset:
    return frozenset((key, text) for key, text in labels.items() if key not in ("gantry", "__name__"))


def _place(tag, labels) -> str | None:
    """Where a figure was measured: a volume, a mount point or a sensor."""
    if tag == "disk":
        return labels.get("volume", labels.get("mountpoint"))
    if tag == "sensor":
        return " ".join(labels[key] for key in ("chip", "sensor") if key in labels) or None
    return None


def _holds_files(labels, read_only, leave_out) -> bool:
    """Whether a disk counts: one that holds files, that can be written and that the config does not leave out."""
    if "volume" in labels:
        on_disk = DRIVE_RE.fullmatch(labels["volume"]) is not None
    else:
        on_disk = labels.get("fstype") not in NOT_ON_DISK
    return on_disk and _same_disk(labels) not in read_only and _place("disk", labels) not in leave_out


def _figures(samples, settings) -> tuple[Figure, ...]:
    """The worst figure of each kind, across the machine's targets."""
    read_only = {_same_disk(labels) for labels, _, _ in samples if labels.get("gantry") == "read_only"}
    found = {}
    for labels, _, text in samples:
        tag, value = labels.get("gantry"), _number(text)
        if tag not in FIGURES or value is None:
            continue
        if tag == "disk" and not _holds_files(labels, read_only, settings.leave_out_disks):
            continue
        if tag == "sensor" and _place(tag, labels) in settings.leave_out_sensors:
            continue
        kind, key = FIGURES[tag]
        found.setdefault(tag, []).append(Figure(kind, value, getattr(settings, key), _place(tag, labels)))
    # Of two equal ones, the first by name: Prometheus promises no order.
    return tuple(min(found[tag], key=lambda f: (-f.value, f.where or "")) for tag in FIGURES if tag in found)


# --- the health -------------------------------------------------------------------------------


def _file_answers(roots, path) -> tuple[dict | None, str | None]:
    """(the health file's object, {machine: Prometheus's answer}, None), or (None, why it cannot be read)."""
    data, reason = read_utf8_bytes(roots, path, FILE_LABEL, key="prometheus.file", limit=live_snapshot.MAX_BYTES)
    if data is None:
        return None, reason
    try:
        doc = loads(data)
    except NotJson as e:
        return None, FILE_NOT_JSON.format(reason=e.reason)
    except RepeatedKey:
        return None, FILE_REPEATED
    return (doc, None) if isinstance(doc, dict) else (None, FILE_SHAPE)


def _document(name, machine, settings, answers, in_file):
    """The parsed answer about one machine, from the file or the fetch; _Unknown when there is none."""
    if settings is None:
        raise _Unknown(NOT_CONFIGURED)
    if machine.prometheus_label is None:
        raise _Unknown(NO_LABEL)
    if settings.url is None:
        held, reason = in_file
        if held is None:
            raise _Unknown(reason)
        if name not in held:
            raise _Unknown(FILE_NO_ENTRY)
        return held[name]
    if answers is None:
        raise _Unknown(live_snapshot.BY_SERVER)
    data, reason = answers[name]
    if data is None:
        raise _Unknown(NO_ANSWER.format(reason=reason))
    try:
        return loads(data)
    except (NotJson, RepeatedKey):
        raise _Unknown(SHAPE) from None


def _reachable(samples, settings, max_age_seconds, reference) -> bool:
    """Whether a target of the machine answered; _Unknown when the answer does not say, or not about now."""
    window = settings.answered_within_seconds
    up = [(at, _number(text)) for labels, at, text in samples if labels.get("gantry") == "up"]
    if any(value not in (0, 1) for _, value in up):
        raise _Unknown(SHAPE)
    if not up:
        raise _Unknown(NO_TARGET.format(n=window))
    # Epoch seconds, so the age is real time whatever zone the reference is in.
    age = reference.timestamp() - up[0][0]
    if abs(age) > max_age_seconds:
        raise _Unknown(NOT_NOW.format(n=math.ceil(abs(age)), way="before" if age > 0 else "after",
                                      limit=max_age_seconds))
    return any(value == 1 for _, value in up)


def _decide(name, machine, settings, samples, reachable, snapshot) -> MachineHealth:
    """The health of a machine Prometheus knows; the order of the checks is docs/machine-health.md's."""
    if not reachable:
        if snapshot.status == live_snapshot.READ:
            raise _Unknown(JUST_READ)
        reason = NOBODY.format(n=settings.answered_within_seconds)
        return MachineHealth(name, AWAY if machine.travels else DOWN, (reason,), (), ())
    figures = _figures(samples, settings)
    kinds = {figure.kind for figure in figures}
    missing = tuple(tag for tag, enough in MISSING.items() if kinds.isdisjoint(enough))
    if kinds <= {SENSOR}:
        return MachineHealth(name, UNKNOWN, (NO_FIGURES,), figures, missing)
    over = [OVER.format(figure=figure.kind) for figure in figures if figure.over]
    reasons = (*over, *(NO_FIGURE.format(figure=" or ".join(MISSING[tag])) for tag in missing))
    return MachineHealth(name, STRAINED if over else UP, reasons, figures, missing)


def read_health(config, roots, reference, *, answers, snapshots) -> dict[str, MachineHealth]:
    """Every configured machine's health, in config order; one machine's bad answer never touches another's.

    `answers` is what `ask` gave, and holds every machine `addresses` names. A build passes None: it asks nobody.
    `snapshots` is what live_snapshot.read_machines gave: a machine whose snapshot was just read is not down. The
    caller takes `reference`, an aware time, after both fetches."""
    if reference.utcoffset() is None:
        raise ValueError("reference must be an aware time")
    settings, results = config.prometheus, {}
    in_file = _file_answers(roots, settings.file) if settings is not None and settings.url is None else None
    for name, machine in config.machines.items():
        try:
            samples = _samples(_document(name, machine, settings, answers, in_file))
            reachable = _reachable(samples, settings, config.live.max_age_seconds, reference)
            results[name] = _decide(name, machine, settings, samples, reachable, snapshots[name])
        except _Unknown as e:
            results[name] = MachineHealth(name, UNKNOWN, (e.reason,), (), ())
    return results
