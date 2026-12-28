"""Each machine's health, from the Prometheus server the installation config names (#287).

    addresses(config) -> {machine: the address that asks Prometheus about it}
    ask(config, fetch) -> {machine: (bytes, None) or (None, reason)}

One request holds one query with everything about one machine, so a bad answer
costs that machine only. Prometheus does the arithmetic; Gantry chooses the
disks that count and compares with the limits. docs/config.md has the keys.

This module fetches nothing and does not import gantry/live_fetch.py: `ask` is
given it, so a build that imports this module cannot open a connection. The
signatures are provisional until `gantry serve` uses them (#290).
"""

from urllib.parse import quote

from gantry import live_snapshot

QUERY_PATH = "/api/v1/query?query="

# The least window for `rate`, in seconds: it needs two samples of a counter.
RATE_SECONDS = 300
IDLE = ',mode="idle"'
# windows_exporter 0.32.0 renamed its CPU counter. Joined by `or` and not by a name pattern: over a pattern,
# `rate` drops the name, and after an upgrade two series would share their labels.
WINDOWS_CPU = ("windows_cpu_time_seconds_total", "windows_cpu_time_total")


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
