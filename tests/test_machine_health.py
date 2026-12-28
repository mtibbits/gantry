"""Each machine's health from Prometheus (#287): the query, the recorded answers and the decision."""

import ipaddress
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from gantry import config as cfg
from gantry import live_snapshot
from gantry import machine_health as mh
from helpers_config import write_config
from test_confine_scan import FETCH_MODULE, append_lines, copy_package, importers, leads_to_the_fetch
from test_samples import ROOT

RECORDED = ROOT / "tests" / "fixtures" / "machine_health"
ON_9090 = 'url = "http://prometheus.example:9090"\n'


def literal(text):
    """A TOML basic string that holds `text`."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def configured(folder, prometheus=ON_9090, *, values=("gannet",), machine="", live=""):
    """A loaded config: `values` are the machines' names and label values, under the label `host`; `machine` is
    more text for each machine's table, and `prometheus=None` leaves that table out."""
    tail = "".join(f'\n[machine.{name}]\nfile = "{name}.json"\nprometheus_label = "host"\n'
                   f"prometheus_value = {literal(value)}\n{machine}"
                   for name, value in (values.items() if isinstance(values, dict) else ((v, v) for v in values)))
    if prometheus is not None:
        tail += f"\n[prometheus]\n{prometheus}"
    return cfg.load_config(write_config(folder, tail=tail + (f"\n[live]\n{live}" if live else "")))


# --- the query --------------------------------------------------------------------------------

DOCUMENTED = " or ".join((
    'label_replace(max(max_over_time(up{host="gannet"}[90s])), "gantry", "up", "", "")',
    'label_replace(max by(job,instance)(last_over_time(node_load5{host="gannet"}[90s])) / '
    'count by(job,instance)(last_over_time(node_cpu_seconds_total{host="gannet",mode="idle"}[90s])), '
    '"gantry", "load", "", "")',
    'label_replace(clamp_min(100 - 100 * avg by(job,instance)('
    'rate(windows_cpu_time_seconds_total{host="gannet",mode="idle"}[300s]) or '
    'rate(windows_cpu_time_total{host="gannet",mode="idle"}[300s])), 0) and on(job,instance) ('
    'last_over_time(windows_cpu_time_seconds_total{host="gannet",mode="idle"}[90s]) or '
    'last_over_time(windows_cpu_time_total{host="gannet",mode="idle"}[90s])), "gantry", "cpu", "", "")',
    'label_replace(100 - 100 * last_over_time(node_memory_MemAvailable_bytes{host="gannet"}[90s]) / '
    'last_over_time(node_memory_MemTotal_bytes{host="gannet"}[90s]), "gantry", "memory", "", "")',
    'label_replace(100 - 100 * last_over_time(windows_memory_available_bytes{host="gannet"}[90s]) / '
    'last_over_time(windows_memory_physical_total_bytes{host="gannet"}[90s]), "gantry", "memory", "", "")',
    'label_replace(100 - 100 * last_over_time(node_filesystem_avail_bytes{host="gannet"}[90s]) / '
    'last_over_time(node_filesystem_size_bytes{host="gannet"}[90s]), "gantry", "disk", "", "")',
    'label_replace(100 - 100 * last_over_time(windows_logical_disk_free_bytes{host="gannet"}[90s]) / '
    'last_over_time(windows_logical_disk_size_bytes{host="gannet"}[90s]), "gantry", "disk", "", "")',
    'label_replace(last_over_time(node_filesystem_readonly{host="gannet"}[90s]) == 1, "gantry", "read_only", "", "")',
    'label_replace(last_over_time(windows_logical_disk_readonly{host="gannet"}[90s]) == 1, '
    '"gantry", "read_only", "", "")',
    'label_replace(100 * last_over_time(node_hwmon_temp_celsius{host="gannet"}[90s]) / '
    '(last_over_time(node_hwmon_temp_crit_celsius{host="gannet"}[90s]) > 0), "gantry", "sensor", "", "")',
))


def test_query_is_the_documented_one():
    assert mh._query("host", "gannet", 90) == DOCUMENTED


def test_window_and_rate():
    """`rate` needs two samples, so its window is never under five minutes nor under two of the others."""
    long = mh._query("host", "gannet", 600)
    assert long == DOCUMENTED.replace("[300s]", "[1200s]").replace("[90s]", "[600s]")
    assert mh._query("host", "gannet", 150) == DOCUMENTED.replace("[90s]", "[150s]")


def split_literals(query):
    """(the query with each string literal's text taken out, those texts read back), by PromQL's rule for a
    double-quoted string: a backslash takes the next character with it. ValueError for one that never ends."""
    rest, texts, at = [], [], 0
    while at < len(query):
        if query[at] != '"':
            rest.append(query[at])
            at += 1
            continue
        at, text = at + 1, []
        while query[at:at + 1] != '"':
            if at >= len(query):
                raise ValueError("a string does not end")
            if query[at] == "\\":
                at += 1
                if query[at:at + 1] not in ("\\", '"'):
                    raise ValueError("an escape Gantry does not write")
            text.append(query[at])
            at += 1
        rest.append('""')
        texts.append("".join(text))
        at += 1
    return "".join(rest), texts


VALUES = ['"', "\\", '\\"', "ends\\", 'x"} or up{host="y', "'", "`", "{}", "%22", "#", "h\xf4te"]


@pytest.mark.parametrize("value", VALUES)
def test_a_value_cannot_change_the_query(value):
    rest, texts = split_literals(mh._query("host", value, 90))
    plain_rest, plain_texts = split_literals(DOCUMENTED)
    assert rest == plain_rest
    assert texts == [value if text == "gannet" else text for text in plain_texts]


def test_an_unescaped_value_would_be_seen():
    """The check above bites: the same query with the value written as it is fails it."""
    for value in ('"', "ends\\", 'x"} or up{host="y'):
        try:
            rest, _ = split_literals(DOCUMENTED.replace("gannet", value))
        except ValueError:
            continue
        assert rest != split_literals(DOCUMENTED)[0], value


# --- the addresses ----------------------------------------------------------------------------


def test_addresses(tmp_path):
    values = {"tern": "tern", "gannet": 'we"ird &?#+%/ h\xf4te'}
    c = configured(tmp_path / "two", values=values)
    found = mh.addresses(c)
    assert list(found) == ["tern", "gannet"]
    for name, address in found.items():
        parts = urlsplit(address)
        assert (parts.scheme, parts.netloc, parts.path, parts.fragment) == (
            "http", "prometheus.example:9090", "/api/v1/query", "")
        assert address.isascii() and " " not in address
        assert parse_qs(parts.query, strict_parsing=True) == {
            "query": [mh._query("host", values[name], 90)]}
    for n, base in enumerate(("https://monitor.example/prom", "https://monitor.example/prom/")):
        c = configured(tmp_path / f"base-{n}", f'url = "{base}"\nanswered_within_seconds = 600\n')
        assert mh.addresses(c)["gannet"].startswith("https://monitor.example/prom/api/v1/query?query=")
        assert "%5B600s%5D" in mh.addresses(c)["gannet"]
    assert mh.addresses(configured(tmp_path / "file", 'file = "h.json"\n')) == {}
    assert mh.addresses(configured(tmp_path / "none", None)) == {}
    bare = write_config(tmp_path / "bare", tail='\n[machine.plover]\nfile = "p.json"\n\n[prometheus]\n' + ON_9090)
    assert mh.addresses(cfg.load_config(bare)) == {}


def test_ask_uses_the_fetch_it_is_given(tmp_path):
    c = configured(tmp_path, live="fetch_timeout_seconds = 7\n")
    calls, answer = [], {"gannet": (None, "no answer")}

    class Fetch:
        @staticmethod
        def fetch_all(addresses, seconds, limit):
            calls.append((addresses, seconds, limit))
            return answer

    assert mh.ask(c, Fetch) is answer
    assert calls == [(mh.addresses(c), 7, live_snapshot.MAX_BYTES)]


def test_the_module_leads_to_no_fetch(tmp_path):
    """A build may import this module, so it must not import the fetch: its caller hands that over."""
    own = "gantry/machine_health.py"
    assert own not in {file for file, _ in importers(ROOT / "gantry", FETCH_MODULE)[0]}
    copy = copy_package(tmp_path)
    append_lines(copy / "machine_health.py", "", "import gantry.live_fetch")
    assert (own, None) in leads_to_the_fetch(copy)


# --- the recorded answers ---------------------------------------------------------------------

# The recordings, as tests/fixtures/machine_health/README.md lists them. None was made by hand.
RECORDINGS = {
    "linux-up", "windows-up", "windows-0.31-up", "linux-last-failed", "windows-last-failed", "linux-exporter-silent",
    "windows-exporter-silent", "linux-down", "windows-down", "two-targets-one-answers", "no-target", "quoted-value",
    "error"}
UPS = ("linux-up", "windows-up", "windows-0.31-up")
QUOTED = 'we"ird\\x} or up{'


def recording(name):
    return json.loads((RECORDED / f"{name}.json").read_bytes())


def samples(name, *tags):
    """[(labels, value)] of a recording's samples with one of `tags`, all of them with none."""
    return [(sample["metric"], float(sample["value"][1])) for sample in recording(name)["answer"]["data"]["result"]
            if not tags or sample["metric"]["gantry"] in tags]


def default(key):
    return next(k.default for k in cfg.PROMETHEUS_KEYS if k.name == key)


def same_disk(labels):
    return {key: value for key, value in labels.items() if key not in ("gantry", "__name__")}


def test_recorded_answers_were_asked_with_todays_query():
    """A changed query needs new recordings, not a new text in the old ones."""
    for name in RECORDINGS - {"error"}:
        made = recording(name)
        assert made["query"] == mh._query(made["label"], made["value"], made["window"]), name
    error = recording("error")
    assert error["status"] == 400 and error["answer"]["status"] == "error"


def test_recordings_hold_the_disks_that_must_not_count():
    """The three disks of the issue are in the answers, each over the default limit, so leaving one out is tested."""
    limit = default("disk_percent_limit")
    for name in ("windows-up", "windows-0.31-up"):
        assert [labels for labels, value in samples(name, "disk") if len(labels["volume"]) > 2 and value > limit], name
    disks = samples("linux-up", "disk")
    assert [labels for labels, value in disks if labels["fstype"] == "tmpfs" and value > limit]
    read_only = [same_disk(labels) for labels, _ in samples("linux-up", "read_only")]
    images = [labels for labels, value in disks if labels["fstype"] == "ext4" and value > limit]
    assert images and all(same_disk(labels) in read_only for labels in images)


LABELS = {"gantry", "__name__", "host", "instance", "job", "device", "device_error", "fstype", "mountpoint", "volume",
          "chip", "sensor"}
PLACES = {"/", "/init", "/media", "/run", "/run/credentials/systemd-sysusers.service", "/run/lock", "/run/shm", "/srv",
          "C:"}


def test_recordings_name_no_host():
    assert {path.stem for path in RECORDED.glob("*.json")} == RECORDINGS
    values = {name: recording(name)["value"] for name in RECORDINGS}
    assert (values.pop("quoted-value"), values.pop("no-target")) == (QUOTED, "nobody")
    assert set(values.values()) <= {"gannet", "tern", "plover"}
    for name in RECORDINGS - {"error"}:
        for labels, _ in samples(name):
            assert set(labels) <= LABELS, (name, labels)
            assert labels.get("host", recording(name)["value"]) == recording(name)["value"]
            if "instance" in labels:
                assert ipaddress.ip_address(labels["instance"].rpartition(":")[0]).is_loopback
            place = labels.get("volume", labels.get("mountpoint", "/"))
            assert place in PLACES or place.startswith("HarddiskVolume"), (name, place)
            assert labels.get("device", "none") in {"none", "ramfs", "rootfs", "tmpfs", "/dev/sdb", "/dev/sdd"}
            assert labels.get("chip", "nvme") in {"coretemp", "nvme"}


def test_every_recorded_figure_can_be_strained():
    """A limit is over 0, so a figure of 0 could not be over one."""
    for name in UPS:
        assert all(value > 0 for _, value in samples(name, "load", "cpu", "memory", "sensor")), name
        assert {labels["gantry"] for labels, _ in samples(name)} >= {"up", "memory", "disk"}
