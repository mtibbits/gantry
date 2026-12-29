"""Each machine's health from Prometheus (#287): the query, the recorded answers and the decision."""

import ipaddress
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest

import helpers_live_fetch as h
from gantry import config as cfg
from gantry import live_fetch, live_snapshot
from gantry import machine_health as mh
from gantry.sites import config_roots
from helpers_config import toml_key, write_config
from test_confine_scan import FETCH_MODULE, append_lines, copy_package, importers, leads_to_the_fetch
from test_daily_page import ClocksGoBack
from test_samples import ROOT

pytestmark = pytest.mark.verifies("gantry:EI-16")

RECORDED = ROOT / "tests" / "fixtures" / "machine_health"
ON_9090 = 'url = "http://prometheus.example:9090"\n'


def configured(folder, prometheus=ON_9090, *, values=("gannet",), machine="", live=""):
    """A loaded config: `values` are the machines' names and label values, under the label `host`; `machine` is
    more text for each machine's table, and `prometheus=None` leaves that table out."""
    tail = "".join(f'\n[machine.{name}]\nfile = "{name}.json"\nprometheus_label = "host"\n'
                   f"prometheus_value = {toml_key(value)}\n{machine}"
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


# --- the health of a machine ------------------------------------------------------------------


@pytest.fixture
def serve():
    with h.serving() as start:
        yield start


def body(name):
    """A fresh copy of a recorded answer, for a test to change."""
    return recording(name)["answer"]


def without(name, *tags):
    """A recorded answer less the samples with these tags."""
    answer = body(name)
    answer["data"]["result"] = [s for s in answer["data"]["result"] if s["metric"]["gantry"] not in tags]
    return answer


def made_at(answer):
    """When Prometheus made the answer: every sample of one answer has this time."""
    return datetime.fromtimestamp(answer["data"]["result"][0]["value"][0], timezone.utc)


def _at(answer, time):
    """The answer with one time, in epoch seconds, on all its samples: for a call that needs two recordings, or a
    body a test built, since one call has one reference time."""
    for sample in answer["data"]["result"]:
        sample["value"][0] = time
    return answer


NOW = 1_800_000_000


def vector(*made, time=NOW):
    """A made-up answer: (tag, value text, more labels) for each sample."""
    return {"status": "success", "data": {"resultType": "vector", "result": [
        {"metric": {"gantry": tag, **labels}, "value": [time, text]} for tag, text, labels in made]}}


UP_SAMPLE = ("up", "1", {})
FINE = (UP_SAMPLE, ("load", "0.5", {"job": "node"}), ("memory", "50", {}), ("disk", "50", {"mountpoint": "/", "fstype": "ext4"}))


def snapshots_of(config, status):
    statuses = status if isinstance(status, dict) else dict.fromkeys(config.machines, status)
    return {name: live_snapshot.MachineSnapshot(name, statuses[name], None, None) for name in config.machines}


def read(config, reference, answers, status):
    """What read_health says when every machine's snapshot has this status."""
    return mh.read_health(config, config_roots(config), reference, answers=answers,
                          snapshots=snapshots_of(config, status))


def encoded(answer):
    return answer if isinstance(answer, bytes) else json.dumps(answer).encode("utf-8")


def fetched(folder, serve, bodies, *, prometheus="", machine="", live="", values=None):
    """(config, what `ask` really fetched) from a loopback server that gives each machine its body: an answer, its
    bytes, or a handler of helpers_live_fetch. The body is chosen by the request's whole target, query included."""
    targets = {}

    def handler(conn, server):
        found = targets[h.read_request(conn).split(b" ")[1].decode("ascii")]
        if callable(found):
            found(conn, server)
        else:
            conn.sendall(h.body_of(encoded(found)))

    port = serve(handler, raw=True).port
    config = configured(folder, f'url = "http://{h.LOOPBACK}:{port}"\n{prometheus}', values=values or tuple(bodies),
                        machine=machine, live=live)
    for name, address in mh.addresses(config).items():
        parts = urlsplit(address)
        targets[f"{parts.path}?{parts.query}"] = bodies[name]
    return config, mh.ask(config, live_fetch)


def health_of(folder, serve, bodies, *, reference=None, status=live_snapshot.MISSING, **options):
    """{machine: MachineHealth} of answers fetched from a server, at the time the first answer was made."""
    config, answers = fetched(folder, serve, bodies, **options)
    if reference is None:
        reference = made_at(next(b for b in bodies.values() if isinstance(b, dict) and b["data"]["result"]))
    return read(config, reference, answers, status)


def one(folder, serve, answer, **options):
    """The health of one machine, `gannet`, whatever machine the answer was recorded for."""
    return health_of(folder, serve, {"gannet": answer}, **options)["gannet"]


def kinds(health):
    return [figure.kind for figure in health.figures]


NO_SENSOR = "no figure for sensor"
SILENT = "the machine answers Prometheus, but gives neither load, memory nor disk"
NOBODY = "no target of the machine answered Prometheus in the last 90 seconds"
SHAPE = "Prometheus's answer does not have the expected shape"
LINUX, WINDOWS = ["load per core", "memory", "disk", "sensor"], ["CPU use", "memory", "disk"]


@pytest.mark.parametrize("system, expected", [("linux", LINUX), ("windows", WINDOWS)])
def test_each_health(tmp_path, serve, system, expected):
    up = one(tmp_path, serve, body(f"{system}-up"))
    missing, reasons = ((), ()) if system == "linux" else (("sensor",), (NO_SENSOR,))
    assert (up.machine, up.health, up.reasons, kinds(up), up.missing) == (
        "gannet", mh.UP, reasons, expected, missing), up
    assert not any(figure.over for figure in up.figures)
    keys = dict(zip(expected, ["load_per_core_limit" if system == "linux" else "cpu_percent_limit",
                               "memory_percent_limit", "disk_percent_limit", "sensor_percent_limit"]))
    for figure in up.figures:
        limit = figure.value / 2
        got = one(tmp_path, serve, body(f"{system}-up"), prometheus=f"{keys[figure.kind]} = {limit!r}\n")
        assert (got.health, got.reasons) == (mh.STRAINED, (f"{figure.kind} is over its limit", *reasons)), got
        assert [(f.kind, f.limit) for f in got.figures if f.over] == [(figure.kind, limit)]
        assert kinds(got) == expected and got.missing == missing
    for answer, machine, health, reason in (
            ("down", "", mh.DOWN, NOBODY), ("down", "travels = true\n", mh.AWAY, NOBODY),
            ("exporter-silent", "", mh.UNKNOWN, SILENT)):
        got = one(tmp_path, serve, body(f"{system}-{answer}"), machine=machine)
        assert (got.health, got.reasons, got.figures) == (health, (reason,), ()), got
        assert got.missing == (("load", "memory", "disk", "sensor") if answer == "exporter-silent" else ())


@pytest.mark.parametrize("system", ["linux", "windows"])
def test_last_scrape_failed_is_up_with_its_figures(tmp_path, serve, system):
    before = one(tmp_path, serve, body(f"{system}-up"))
    after = one(tmp_path, serve, body(f"{system}-last-failed"))
    assert after.health == mh.UP and kinds(after) == kinds(before) != []


def test_one_target_of_several_answers(tmp_path, serve):
    got = one(tmp_path, serve, body("two-targets-one-answers"))
    assert (got.health, kinds(got), got.reasons) == (mh.UP, LINUX, ())
    assert one(tmp_path, serve, body("quoted-value"), values={"gannet": QUOTED}).health == mh.UP


# --- the disks ----------------------------------------------------------------------------------


def disk(health):
    return next((figure for figure in health.figures if figure.kind == mh.DISK), None)


def sensor(health):
    return next((figure for figure in health.figures if figure.kind == mh.SENSOR), None)


def test_disks_that_hold_no_files_do_not_strain(tmp_path, serve):
    """The full tmpfs, read-only image and recovery partition are in the answers, and count once the one thing that
    leaves each out is taken away."""
    for name, place in (("linux-up", "/"), ("windows-up", "C:"), ("windows-0.31-up", "C:")):
        fullest = max(value for labels, value in samples(name, "disk")
                      if labels.get("mountpoint", labels.get("volume")) == place)
        got = one(tmp_path, serve, body(name))
        assert (got.health, disk(got).where, disk(got).value) == (mh.UP, place, fullest), name

    def fullest_of(answer):
        got = one(tmp_path, serve, answer)
        return got.health, disk(got).where

    def full_disks(answer):
        return [s["metric"] for s in answer["data"]["result"]
                if s["metric"]["gantry"] == "disk" and float(s["value"][1]) > 95]

    lettered, on_disk = body("windows-up"), body("linux-up")
    for labels in full_disks(lettered):
        labels["volume"] = "E:"
    for labels in full_disks(on_disk):
        if labels["fstype"] == "tmpfs":
            labels["fstype"] = "ext4"
    assert fullest_of(lettered) == (mh.STRAINED, "E:")
    assert fullest_of(on_disk) == (mh.STRAINED, "/srv")
    assert fullest_of(without("linux-up", "read_only")) == (mh.STRAINED, "/media")


@pytest.mark.parametrize("fstype", ["tmpfs", "ramfs", "devtmpfs", "rootfs"])
def test_memory_backed_file_systems_do_not_count(tmp_path, serve, fstype):
    full = ("disk", "100", {"mountpoint": "/x", "fstype": fstype})
    assert disk(one(tmp_path, serve, vector(*FINE, full))).where == "/"


@pytest.mark.parametrize("volume", ["HarddiskVolume1", "CC:", "C", "1:", "\u00c4:", "C:" + "\n"])
def test_volumes_without_a_drive_letter_do_not_count(tmp_path, serve, volume):
    got = one(tmp_path, serve, vector(*FINE[:3], ("disk", "60", {"volume": "d:"}), ("disk", "100", {"volume": volume})))
    assert (got.health, disk(got).where) == (mh.UP, "d:")


def test_a_read_only_volume_does_not_count(tmp_path, serve):
    """No recording holds one: a mounted image with a drive letter."""
    image = {"volume": "D:"}
    answer = vector(*FINE[:3], ("disk", "60", {"volume": "C:"}), ("disk", "100", image), ("read_only", "1", image))
    got = one(tmp_path, serve, answer)
    assert (got.health, disk(got).where) == (mh.UP, "C:")


def test_equal_disks_give_the_first_by_name(tmp_path, serve):
    pair = [("disk", "60", {"mountpoint": place, "fstype": "ext4"}) for place in ("/a", "/b")]
    for disks in (pair, pair[::-1]):
        assert disk(one(tmp_path, serve, vector(*FINE[:3], *disks))).where == "/a"


def test_leave_out_disks(tmp_path, serve):
    answer = vector(*FINE, ("disk", "99", {"mountpoint": "/backup", "fstype": "ext4"}), ("disk", "98", {"volume": "E:"}))
    assert (one(tmp_path, serve, answer).health, disk(one(tmp_path, serve, answer)).where) == (mh.STRAINED, "/backup")
    # Compared exactly: another case, or a closing slash, names no disk.
    got = one(tmp_path, serve, answer, prometheus='leave_out_disks = ["/backup", "e:", "/BACKUP/"]\n')
    assert (got.health, disk(got).where) == (mh.STRAINED, "E:")
    got = one(tmp_path, serve, answer, prometheus='leave_out_disks = ["/backup", "E:"]\n')
    assert (got.health, disk(got).where) == (mh.UP, "/")
    got = one(tmp_path, serve, answer, prometheus='leave_out_disks = ["/backup", "E:", "/"]\n')
    assert (got.health, got.missing, disk(got)) == (mh.UP, ("disk", "sensor"), None)


def test_a_left_out_sensor_over_its_limit_strains_nothing(tmp_path, serve):
    """The recorded sensor is at 94 percent of its critical value (#348)."""
    limit, leave_out = "sensor_percent_limit = 90\n", 'leave_out_sensors = ["coretemp temp1"]\n'
    got = one(tmp_path, serve, body("linux-up"), prometheus=limit)
    assert (got.health, got.reasons) == (mh.STRAINED, ("sensor is over its limit",))
    got = one(tmp_path, serve, body("linux-up"), prometheus=limit + leave_out)
    assert (got.health, got.missing, got.reasons, sensor(got)) == (mh.UP, ("sensor",), (NO_SENSOR,), None)
    assert kinds(got) == ["load per core", "memory", "disk"]
    # The other figures still decide.
    got = one(tmp_path, serve, body("linux-up"), prometheus=limit + leave_out + "memory_percent_limit = 1\n")
    assert (got.health, got.reasons) == (mh.STRAINED, ("memory is over its limit", NO_SENSOR))


def two_sensors(percent):
    """A fine machine with `acpitz temp1` at 140 percent of its critical value and `coretemp temp1` at `percent`."""
    return (*FINE, ("sensor", "140", {"chip": "acpitz", "sensor": "temp1"}),
            ("sensor", percent, {"chip": "coretemp", "sensor": "temp1"}))


def test_a_left_out_sensor_is_never_the_worst(tmp_path, serve):
    """It is dropped before the worst is chosen, so the next one counts, in either order of the samples."""
    leave_out = 'leave_out_sensors = ["acpitz temp1"]\n'
    for step in (1, -1):
        hot, cool = (vector(*two_sensors(percent)[::step]) for percent in ("99", "50"))
        got = one(tmp_path, serve, hot)
        assert (sensor(got).value, sensor(got).where) == (140, "acpitz temp1")
        got = one(tmp_path, serve, hot, prometheus=leave_out)
        assert (got.health, got.reasons) == (mh.STRAINED, ("sensor is over its limit",))
        assert (sensor(got).value, sensor(got).where) == (99, "coretemp temp1")
        got = one(tmp_path, serve, cool, prometheus=leave_out)
        assert (got.health, got.reasons, sensor(got).where) == (mh.UP, (), "coretemp temp1")
        # Every entry counts, not only the first.
        got = one(tmp_path, serve, hot, prometheus='leave_out_sensors = ["acpitz temp1", "coretemp temp1"]\n')
        assert (got.health, got.missing, got.reasons) == (mh.UP, ("sensor",), (NO_SENSOR,))


def test_leave_out_sensors_compares_exactly(tmp_path, serve):
    def left_out(answer, entry):
        return one(tmp_path, serve, answer, prometheus=f"leave_out_sensors = [{toml_key(entry)}]\n")

    answer = vector(*two_sensors("99"))
    base = one(tmp_path, serve, answer)
    assert (sensor(base).value, sensor(base).where) == (140, "acpitz temp1")
    # Green without the feature: these entries name no sensor.
    for entry in ("ACPITZ temp1", "acpitz  temp1", "acpitz temp1 ", " acpitz temp1", "acpitz\ttemp1", "acpitz",
                  "temp1", "acpitztemp1"):
        assert left_out(answer, entry) == base, entry
    assert sensor(left_out(answer, "acpitz temp1")).where == "coretemp temp1"
    # The name Prometheus gives is not folded either.
    answer = vector(*two_sensors("99"), ("sensor", "150", {"chip": "PNP0C14:00", "sensor": "temp2"}))
    assert sensor(one(tmp_path, serve, answer)).where == "PNP0C14:00 temp2"
    assert sensor(left_out(answer, "PNP0C14:00 temp2")).where == "acpitz temp1"
    assert sensor(left_out(answer, "pnp0c14:00 temp2")).where == "PNP0C14:00 temp2"


def test_an_entry_that_matches_no_sensor_changes_nothing(tmp_path, serve):
    """Green without the feature; the second answer has no sensor at all."""
    limit = "sensor_percent_limit = 90\n"
    for name, health in (("linux-up", mh.STRAINED), ("windows-up", mh.UP)):
        base = one(tmp_path, serve, body(name), prometheus=limit)
        assert base.health == health
        assert one(tmp_path, serve, body(name), prometheus=limit + 'leave_out_sensors = ["nvme temp1"]\n') == base


def test_the_two_lists_are_apart(tmp_path, serve):
    """Green without the feature: a disk's list drops no sensor, and a sensor's no disk."""
    answer = vector(*FINE[:3], ("disk", "99", {"mountpoint": "/", "fstype": "ext4"}),
                    ("sensor", "99", {"chip": "coretemp", "sensor": "temp1"}))
    for text in ('leave_out_disks = ["coretemp temp1"]\n', 'leave_out_sensors = ["/"]\n'):
        got = one(tmp_path, serve, answer, prometheus=text)
        assert (got.health, got.reasons) == (mh.STRAINED, ("disk is over its limit", "sensor is over its limit"))
        assert (disk(got).where, sensor(got).where) == ("/", "coretemp temp1")


def test_a_machine_left_with_no_figure_is_unknown(tmp_path, serve):
    """As test_only_a_sensor, with its one sensor left out."""
    got = one(tmp_path, serve, without("linux-up", "load", "memory", "disk"),
              prometheus='leave_out_sensors = ["coretemp temp1"]\n')
    assert (got.health, got.reasons, got.figures) == (mh.UNKNOWN, (SILENT,), ())
    assert got.missing == ("load", "memory", "disk", "sensor")


# --- the figures ----------------------------------------------------------------------------------


def test_a_machine_at_94_percent_of_critical_is_up(tmp_path, serve):
    got = one(tmp_path, serve, body("linux-up"))
    sensor = got.figures[-1]
    assert (got.health, sensor.kind, sensor.value, sensor.limit) == (mh.UP, mh.SENSOR, 94, 98)


def test_a_sensor_with_no_critical_value_is_skipped(tmp_path, serve):
    """The exporter had a hotter sensor without one: it is in no answer, and the figure names the other."""
    assert [labels["chip"] for labels, _ in samples("linux-up", "sensor")] == ["coretemp"]
    assert one(tmp_path, serve, body("linux-up")).figures[-1].where == "coretemp temp1"


def test_missing_load_names_both(tmp_path, serve):
    got = one(tmp_path, serve, without("windows-up", "cpu"))
    assert (got.health, got.missing) == (mh.UP, ("load", "sensor"))
    assert got.reasons == ("no figure for load per core or CPU use", NO_SENSOR)


def test_no_temperature(tmp_path, serve):
    got = one(tmp_path, serve, body("windows-up"))
    assert (got.health, got.missing, got.reasons) == (mh.UP, ("sensor",), (NO_SENSOR,))


def test_only_a_sensor(tmp_path, serve):
    got = one(tmp_path, serve, without("linux-up", "load", "memory", "disk"), prometheus="sensor_percent_limit = 50\n")
    assert (got.health, got.reasons, got.missing) == (mh.UNKNOWN, (SILENT,), ("load", "memory", "disk"))
    assert kinds(got) == [mh.SENSOR] and got.figures[0].over


def test_worst_of_two_exporters(tmp_path, serve):
    """A Windows computer that also runs a Linux exporter, both under its one label."""
    answers = [_at(body(name), NOW) for name in ("linux-up", "windows-up")]
    for both in (answers, answers[::-1]):
        answer = vector()
        answer["data"]["result"] = [s for part in both for s in part["data"]["result"]]
        got = one(tmp_path, serve, answer)
        assert (got.health, kinds(got)) == (mh.UP, ["load per core", "CPU use", "memory", "disk", "sensor"])
        found = {figure.kind: figure.value for figure in got.figures}
        assert found["memory"] == max(v for name in ("linux-up", "windows-up") for _, v in samples(name, "memory"))
        parts = [disk(one(tmp_path, serve, part)).value for part in answers]
        assert found["disk"] == max(parts) != min(parts)


def test_every_figure_over_its_limit_is_a_reason(tmp_path, serve):
    got = one(tmp_path, serve, vector(UP_SAMPLE, ("load", "3", {}), ("memory", "99", {}), ("disk", "99", {"volume": "C:"})))
    assert (got.health, got.reasons) == (mh.STRAINED, (
        "load per core is over its limit", "memory is over its limit", "disk is over its limit", NO_SENSOR))


def test_limits_are_exclusive(tmp_path, serve):
    """The value is compared as Prometheus gave it, unrounded."""
    for text, health in (("90", mh.UP), ("90.00000000000001", mh.STRAINED)):
        answer = vector(UP_SAMPLE, ("memory", text, {}))
        got = one(tmp_path, serve, answer, prometheus="memory_percent_limit = 90\n")
        assert (got.health, got.figures[0].value) == (health, float(text))


# --- the first rule that holds --------------------------------------------------------------------


@pytest.mark.parametrize("travels", [False, True])
@pytest.mark.parametrize("status", live_snapshot.STATUSES)
def test_down_and_snapshot(tmp_path, serve, status, travels):
    machine = f"travels = {str(travels).lower()}\n"
    for name in ("linux-down", "windows-down"):
        got = one(tmp_path, serve, body(name), status=status, machine=machine)
        if status == live_snapshot.READ:
            assert (got.health, got.reasons) == (
                mh.UNKNOWN, ("Prometheus says that the machine is down, but its live snapshot was just read",))
        else:
            assert (got.health, got.reasons) == (mh.AWAY if travels else mh.DOWN, (NOBODY,))
    assert one(tmp_path, serve, body("linux-up"), status=status, machine=machine).health == mh.UP
    assert one(tmp_path, serve, body("linux-up"), status=status, machine=machine,
               prometheus="sensor_percent_limit = 50\n").health == mh.STRAINED


def test_no_usable_answer(tmp_path, serve):
    """Four machines that give no answer, and a good one asked in the same call."""
    error = json.dumps(recording("error")["answer"]).encode("utf-8")
    bodies = {
        "gannet": body("linux-up"),
        "a400": h.says(h.head("400 Bad Request", f"Content-Length: {len(error)}") + error),
        "a503": h.says(h.head("503 Service Unavailable", "Content-Length: 0")),
        "moved": h.says(h.head("302 Found", "Location: /elsewhere", "Content-Length: 0")),
        "silent": h.never,
    }
    got = health_of(tmp_path, serve, bodies)
    assert got["gannet"].health == mh.UP
    words = {name: "wrong status" for name in ("a400", "a503")} | {"moved": "refused", "silent": "no answer"}
    for name, word in words.items():
        assert (got[name].health, got[name].reasons, got[name].figures, got[name].missing) == (
            mh.UNKNOWN, (f"no usable answer from Prometheus: {word}",), (), ()), name
    with h.closed_port() as port:
        config = configured(tmp_path, f'url = "http://{h.LOOPBACK}:{port}"\n')
        answers = mh.ask(config, live_fetch)
    got = read(config, datetime.now(timezone.utc), answers, live_snapshot.MISSING)
    (reason,) = got["gannet"].reasons
    assert reason in [f"no usable answer from Prometheus: {word}" for word in live_fetch.REASONS]


def changed(**data):
    answer = vector(*FINE)
    answer["data"].update(data)
    return answer


def with_sample(sample):
    answer = vector(*FINE)
    answer["data"]["result"].append(sample)
    return answer


def with_value(value):
    return with_sample({"metric": {"gantry": "sensor"}, "value": value})


WRONG_SHAPES = {
    "blank": b" ",
    "not-json": b"<html>",
    "not-utf8": b"\xff",
    "null": b"null",
    "list": b"[]",
    "nan": json.dumps(vector(*FINE)).replace(str(NOW), "NaN").encode("ascii"),
    "deep": b"[" * 5000,
    "key-twice": b'{"status": "success", ' + json.dumps(vector(*FINE)).encode("ascii")[1:],
    "status-error": {**vector(*FINE), "status": "error"},
    "no-status": {"data": vector(*FINE)["data"]},
    "no-data": {"status": "success"},
    "data-null": {"status": "success", "data": None},
    "matrix": changed(resultType="matrix"),
    "result-object": changed(result={}),
    "sample-number": with_sample(1),
    "no-metric": with_sample({"value": [NOW, "1"]}),
    "no-value": with_sample({"metric": {}}),
    "metric-list": with_sample({"metric": [], "value": [NOW, "1"]}),
    "label-number": with_sample({"metric": {"gantry": "disk", "volume": 1}, "value": [NOW, "1"]}),
    "value-one-item": with_value([NOW]),
    "value-three-items": with_value([NOW, "1", "1"]),
    "value-text": with_value("11"),
    "value-number": with_value([NOW, 1]),
    "time-string": with_value([str(NOW), "1"]),
    "time-true": with_value([True, "1"]),
    "time-1e400": json.dumps(with_value([7, "1"])).replace("[7,", "[1e400,").encode("ascii"),
    "time-1e308": with_value([1e308, "1"]),
    "time-negative": with_value([-1, "1"]),
    "up-2": vector(("up", "2", {}), *FINE[1:]),
    "up-half": vector(("up", "0.5", {}), *FINE[1:]),
    "up-nan": vector(("up", "NaN", {}), *FINE[1:]),
    "up-text": vector(("up", "yes", {}), *FINE[1:]),
}


@pytest.mark.parametrize("case", sorted(WRONG_SHAPES))
def test_wrong_shapes(tmp_path, serve, case):
    """An answer Gantry cannot read says nothing good, and costs its own machine only."""
    got = health_of(tmp_path, serve, {"gannet": WRONG_SHAPES[case], "tern": vector(*FINE)},
                    reference=datetime.fromtimestamp(NOW, timezone.utc))
    assert (got["gannet"].health, got["gannet"].reasons) == (mh.UNKNOWN, (SHAPE,))
    assert (got["gannet"].figures, got["gannet"].missing) == ((), ())
    assert got["tern"].health == mh.UP


@pytest.mark.parametrize("text", ["NaN", "+Inf", "-Inf", "-1", "abc", "", pytest.param("9" * 5000, id="long")])
def test_a_bad_value_leaves_out_one_figure(tmp_path, serve, text):
    answer = body("windows-up")
    (memory,) = [s for s in answer["data"]["result"] if s["metric"]["gantry"] == "memory"]
    memory["value"][1] = text
    got = one(tmp_path, serve, answer)
    assert (got.health, kinds(got), got.missing) == (mh.UP, ["CPU use", "disk"], ("memory", "sensor"))


def test_what_gantry_does_not_ask_for_is_ignored(tmp_path, serve):
    answer = vector(*FINE, ("new", "100", {}), ("sensor", "NaN", {}))
    answer["data"]["result"].append({"metric": {}, "value": [NOW, "100"]})
    answer |= {"warnings": ["w"], "infos": ["i"], "more": 1}
    assert one(tmp_path, serve, answer) == one(tmp_path, serve, vector(*FINE))


def test_the_first_rule_decides(tmp_path, serve):
    """Each pair of neighbouring rows of the page's table that can hold together: the first one's reason."""
    down, late = vector(("up", "0", {})), datetime.fromtimestamp(NOW + 500, timezone.utc)
    old = "Prometheus's answer was made 500 seconds before the reference time; the limit is 120"
    no_target = "Prometheus has no target with this machine's label in the last 90 seconds"
    not_configured, no_label = "Prometheus is not configured", "the config gives no Prometheus label for this machine"

    def reason(answer, **options):
        (found,) = one(tmp_path, serve, answer, **options).reasons
        return found

    # 1 and 2, 2 and 3: a config with no label, first with no [prometheus] table, then with an address and no answer.
    unlabelled = '\n[machine.gannet]\nfile = "g.json"\n'
    for tail, expected in ((unlabelled, not_configured), (f"{unlabelled}\n[prometheus]\n{ON_9090}", no_label)):
        config = cfg.load_config(write_config(tmp_path, tail=tail))
        got = read(config, late, None, live_snapshot.READ)
        assert got["gannet"].reasons == (expected,)
    # 7 and 8, 7 and 9, 7 and 10: a broken answer with no `up`, from another time, or that says down.
    broken = vector(("load", "1", {}), time=NOW)
    broken["data"]["result"].append(1)
    assert reason(broken, reference=late) == SHAPE
    down_and_broken = vector(("up", "0", {}))
    down_and_broken["data"]["result"].append(1)
    assert reason(down_and_broken, status=live_snapshot.READ) == SHAPE
    # 8 and 9: no `up`, from another time; the recorded empty answer too.
    assert reason(vector(("load", "1", {})), reference=late) == no_target
    assert reason(body("no-target"), reference=late) == no_target
    assert reason(body("no-target"), reference=late, prometheus="answered_within_seconds = 600\n") == (
        no_target.replace("90", "600"))
    # 9 and 10, 9 and 12
    assert reason(down, reference=late, status=live_snapshot.READ) == reason(down, reference=late) == old
    # 10 and 11
    assert "live snapshot was just read" in reason(down, status=live_snapshot.READ, machine="travels = true\n")
    # 12 and 13, 13 and 14: down with no figure; one figure, a sensor over its limit.
    assert reason(down) == NOBODY
    assert reason(vector(UP_SAMPLE, ("sensor", "99", {}))) == SILENT


# --- the time ---------------------------------------------------------------------------------------


def test_answers_that_are_not_from_now(tmp_path, serve):
    """`[live] max_age_seconds` holds for an answer too, or an old file would say "up" for ever."""
    when = datetime.fromtimestamp(NOW, timezone.utc)
    for seconds in (-120, 0, 120):
        assert one(tmp_path, serve, vector(*FINE), reference=when + timedelta(seconds=seconds)).health == mh.UP
    for seconds, way in ((121, "before"), (-121, "after")):
        got = one(tmp_path, serve, vector(*FINE), reference=when + timedelta(seconds=seconds))
        assert (got.health, got.reasons) == (mh.UNKNOWN, (
            f"Prometheus's answer was made 121 seconds {way} the reference time; the limit is 120",))
    # Rounded up, so that one past the limit never reads as the limit.
    got = one(tmp_path, serve, vector(*FINE), reference=when + timedelta(seconds=120, milliseconds=1))
    assert "made 121 seconds before" in got.reasons[0]
    assert one(tmp_path, serve, vector(*FINE), reference=when + timedelta(seconds=121),
               live="max_age_seconds = 121\n").health == mh.UP


def test_the_age_across_an_autumn_clock_change(tmp_path, serve):
    """An hour comes twice: 119 seconds of real time stay 119, and an hour does not become none."""
    change = datetime(2026, 10, 25, 1, tzinfo=timezone.utc)
    answer = vector(*FINE, time=(change - timedelta(seconds=60)).timestamp())
    for seconds, health in ((59, mh.UP), (3540, mh.UNKNOWN)):
        reference = (change + timedelta(seconds=seconds)).astimezone(ClocksGoBack())
        assert one(tmp_path, serve, answer, reference=reference).health == health


def test_the_reference_must_be_aware(tmp_path):
    config = configured(tmp_path, None)
    with pytest.raises(ValueError, match="aware"):
        mh.read_health(config, config_roots(config), datetime(2026, 1, 1), answers=None, snapshots={})


# --- the file, and a build ----------------------------------------------------------------------------


def from_file(folder, text, *, values=("gannet", "tern"), reference=None, live=""):
    config = configured(folder, 'file = "health.json"\n', values=values, live=live)
    if text is not None:
        (folder / "health.json").write_bytes(text)
    return read(config, reference or datetime.fromtimestamp(NOW, timezone.utc), None, live_snapshot.MISSING)


def test_file_and_fetch_agree(tmp_path, serve):
    bodies = {"gannet": _at(body("linux-up"), NOW), "tern": _at(body("windows-down"), NOW)}
    by_file = from_file(tmp_path / "file", encoded(bodies))
    assert by_file == health_of(tmp_path / "server", serve, bodies)
    assert [got.health for got in by_file.values()] == [mh.UP, mh.DOWN]


def test_a_health_file_that_cannot_be_read(tmp_path):
    fine = encoded(vector(*FINE)).decode("ascii")
    for n, (text, reason) in enumerate((
            (None, "the health file does not exist"),
            (b"\xff", "the health file is not valid UTF-8 at byte 0"),
            (b" " * (live_snapshot.MAX_BYTES + 1), f"the health file is larger than {live_snapshot.MAX_BYTES} bytes"),
            (b"{", "the health file is not valid JSON: syntax error at line 1 column 2"),
            (f'{{"gannet": {fine}, "gannet": {fine}}}'.encode("ascii"), "the health file uses a key twice in one object"),
            (b"[]", "the health file is not a JSON object"))):
        got = from_file(tmp_path / str(n), text)
        assert {(m.health, m.reasons) for m in got.values()} == {(mh.UNKNOWN, (reason,))}, reason
    # One entry missing, or of the wrong shape, costs only its machine.
    for n, (tern, reason) in enumerate((("", "the health file has no answer for this machine"),
                                        (', "tern": 7', SHAPE), (', "tern": null', SHAPE))):
        got = from_file(tmp_path / f"entry-{n}", f'{{"gannet": {fine}{tern}}}'.encode("ascii"))
        assert (got["gannet"].health, got["tern"].reasons) == (mh.UP, (reason,))


def test_a_build_asks_no_prometheus(tmp_path):
    config = configured(tmp_path, values=("gannet", "tern"))
    got = read(config, datetime.now(timezone.utc), None, live_snapshot.READ)
    assert [(m.machine, m.health, m.reasons) for m in got.values()] == [
        ("gannet", mh.UNKNOWN, ("not read by a build",)), ("tern", mh.UNKNOWN, ("not read by a build",))]


def test_a_forgotten_answer_is_an_error(tmp_path):
    """A caller that drops a machine has a bug, which must not read as a machine with no answer."""
    config = configured(tmp_path, values=("gannet", "tern"))
    with pytest.raises(KeyError):
        read(config, datetime.now(timezone.utc), {"gannet": (None, "no answer")}, live_snapshot.MISSING)


def test_reasons_quote_nothing(tmp_path, serve):
    """A page shows the reasons: the address, the answer and Prometheus's own words stay out of them."""
    word = "s3cret<b>"
    error = json.dumps({"status": "error", "error": word}).encode("ascii")
    full = ("disk", "99", {"mountpoint": f"/{word}", "fstype": "ext4"})
    bodies = {
        "gannet": vector(*FINE, full, ("sensor", "99", {"chip": word, "sensor": "temp1"})),
        "tern": {"status": word},
        "plover": h.says(h.head("400 Bad Request", f"Content-Length: {len(error)}") + error),
        "knot": vector(("up", word, {})),
        "dunlin": vector(("up", "0", {"instance": word})),
    }
    values = {name: f"{name}-s3cret" for name in bodies}
    got = health_of(tmp_path, serve, bodies, values=values, reference=datetime.fromtimestamp(NOW, timezone.utc))
    assert not [reason for health in got.values() for reason in health.reasons if "s3cret" in reason]
    # Unchanged, markup included: a page escapes it.
    assert [figure.where for figure in got["gannet"].figures if figure.over] == [f"/{word}", f"{word} temp1"]
