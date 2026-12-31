# Machine health

If a machine goes down, no work in its lanes lands, and a machine can be up
but too short of memory or disk to make progress. Gantry does not measure
this. It asks the installation's **Prometheus** server, which collects it
already, and gives each machine in the installation config one **health** with
its reasons and figures. `gantry/machine_health.py` holds the rules on this
page.

The [lane board](lane-board.md#the-words-of-a-machine) shows each machine's
health, and what it means for the machine's lanes.

**Only `gantry serve` asks Prometheus**, for
[the live lane board](refresh-and-serve.md#the-live-lane-board). `gantry build`
never does: with a server's address in the config, each machine is `unknown`,
`not read by a build`. A build shows a health only from a [file of answers](#the-health-file).

## The healths

| Health | Meaning |
|---|---|
| `up` | the machine answers, and every figure that could be read is within its limit |
| `strained` | it answers, and at least one figure is over its limit |
| `down` | no target of the machine answers Prometheus |
| `away` | the same, for a machine the config marks with `travels = true`, such as a laptop |
| `unknown` | nobody can say: the reason tells why |

A target is what Prometheus asks: one exporter, or any other service, on one
port. A machine **answers** when any target with its label answered in the last
90 seconds (`answered_within_seconds`). Its figures are the latest from the
same time. So one failed scrape does not make a machine `down`, as long as that
time holds several scrapes ([setting it up](#setting-it-up)).

## Setting it up

In Prometheus, give every target of a machine one label that says which machine
it is on. It must be a target label, one that Prometheus itself puts on
everything it takes from the target, since the `up` series has no other. Give
it only to targets that run on the machine itself. A target elsewhere that
probes the machine, such as a blackbox or SNMP exporter, answers while the
machine is down, and the machine would read `unknown` and not `down`:

```yaml
global:
  scrape_interval: 15s
scrape_configs:
  - job_name: node
    static_configs:
      - targets: ["gannet.example:9100"]
        labels: {host: gannet}
      - targets: ["tern.example:9182"]
        labels: {host: tern}
```

Then name the server and the labels in the installation config
([every key](config.md#keys)):

```toml
[prometheus]
url = "https://prometheus.example:9090"

[machine.gannet]
file = "live/gannet.json"
prometheus_label = "host"
prometheus_value = "gannet"
```

- The label's name holds ASCII letters, digits and `_`, does not start with a
  digit, and does not start with `__`, which Prometheus reserves. Prometheus 3
  also allows other names; Gantry refuses them. The value can hold any
  printable character, and none of them can change the query.
- For a Prometheus that asks its targets less often than every 30 seconds, set
  `answered_within_seconds` to three times that interval or more. Prometheus's
  own default is one minute: without a `scrape_interval`, set it to 180, or one
  failed scrape can make a healthy machine `down`.
- The address follows the rules of a machine's own
  ([fetching one](live-snapshot.md#fetching-one)): only the named address is
  connected to, within `[live] fetch_timeout_seconds`, with no redirect and no
  proxy. There is no way to give a user name, a password or a token.
- Everything about one machine is asked in one request, a `GET` of
  `/api/v1/query`. A proxy in front of Prometheus must take a request line of
  about 4 KB, and more when the label's value is long or not ASCII.

## The figures and their limits

| Figure | What it is | Key in `[prometheus]` | Default limit |
|---|---|---|---|
| load per core | Linux: the load over five minutes, divided by the number of cores | `load_per_core_limit` | 2 |
| CPU use | Windows: the CPU time in use over five minutes, in percent | `cpu_percent_limit` | 95 |
| memory | the memory in use, in percent | `memory_percent_limit` | 90 |
| disk | the space in use on the fullest disk that holds files, in percent | `disk_percent_limit` | 95 |
| sensor | the temperature sensor not left out that is closest to its own critical value, in percent of that value | `sensor_percent_limit` | 98 |

A figure is over its limit when it is greater than the limit; an equal one is
not. The value is not rounded first. When a machine has several targets that give one figure, the
worst counts.

A figure that cannot be read is left out and named, and the machine can still
be `up`. A Windows machine never has a sensor: windows_exporter reports no
critical value. On Linux, a sensor that reports none is skipped. A machine that
answers but gives neither load, CPU use, memory nor disk is `unknown`, even
with a sensor: most often its exporter stopped and another target still
answers.

**Which disks count.** On neither system a read-only one: a mounted image is
always full. So a disk that Linux itself made read-only after an error is left
out too, and Gantry does not report that fault. On Linux, not a `tmpfs`,
`ramfs`, `devtmpfs` or `rootfs`. On Windows, only a volume with a drive letter:
a recovery partition is nearly full and holds none of your files. `leave_out_disks` names mount points and volumes
to leave out as well, exactly as Prometheus gives them (`/backup`, `E:`).

**Which sensors count.** Every one that reports a critical value, unless
`leave_out_sensors` names it: a board can report one that is too low, which
would keep its machine `strained` for good. The list applies on every machine,
so another machine that has a sensor of the same name loses it too. An entry is
the sensor's `chip` and `sensor` labels, exactly as Prometheus gives them,
separated by one space. To find them, ask Prometheus

`count by (chip, sensor) (node_hwmon_temp_celsius{host="gannet"})`

with the machine's `prometheus_label` and `prometheus_value` in place of `host`
and `gannet`, and copy the two values from its answer. To see which one is over
the limit, ask the `sensor` query under [The queries](#the-queries): it gives
each one's percent of its critical value. The `chip` label is often
built from the device's path (`platform_coretemp_0`, so the entry is
`platform_coretemp_0 temp1`); it is not the `chip_name` label of
`node_hwmon_chip_names`. A machine whose every sensor is left out has
`no figure for sensor`, as a Windows machine does, and its other figures decide
its health; with no other figure either it is `unknown`.

## How a health is decided

The first line that holds decides:

1. The config has no `[prometheus]` table, or the machine has no label:
   `unknown`.
2. There is no answer: a build asked nobody, the request failed, or the
   [health file](#the-health-file) cannot be read or does not have the machine.
   `unknown`.
3. The answer does not have the shape of an answer to this query: `unknown`.
4. Prometheus has no target with the machine's label: `unknown`.
5. The answer was made more than `[live] max_age_seconds` before or after the
   reference time: `unknown`. An old file proves nothing about now.
6. No target answered, but the machine's
   [live snapshot](live-snapshot.md) was just read: `unknown`. Something on the
   machine answers, so it is not down, whatever Prometheus says. A snapshot
   that is old, missing or unreadable changes nothing.
7. No target answered: `away` for a machine that travels, else `down`.
8. It gives neither load, CPU use, memory nor disk: `unknown`.
9. A figure is over its limit: `strained`.
10. Otherwise: `up`.

## The reasons

An `up` machine with every figure has no reason. No reason holds the server's
address, a label or a word of the answer. `<n>` and `<limit>` are numbers of
seconds.

| Reason | Health |
|---|---|
| `Prometheus is not configured` | `unknown` |
| `the config gives no Prometheus label for this machine` | `unknown` |
| `not read by a build` | `unknown` |
| `no usable answer from Prometheus: <reason>`, where the reason is `no answer`, `refused`, `wrong status` or `too large` ([what each means](live-snapshot.md#fetching-one)); a query Prometheus cannot run is a `wrong status` | `unknown` |
| `the health file does not exist`, or another sentence that says why it cannot be read | `unknown` |
| `the health file is not valid JSON: <reason>` | `unknown` |
| `the health file uses a key twice in one object` | `unknown` |
| `the health file is not a JSON object` | `unknown` |
| `the health file has no answer for this machine` | `unknown` |
| `Prometheus's answer does not have the expected shape` | `unknown` |
| `Prometheus has no target with this machine's label in the last <n> seconds` | `unknown` |
| `Prometheus's answer was made <n> seconds before the reference time; the limit is <limit>`, or `after` | `unknown` |
| `Prometheus says that the machine is down, but its live snapshot was just read` | `unknown` |
| `no target of the machine answered Prometheus in the last <n> seconds` | `down`, `away` |
| `the machine answers Prometheus, but gives neither load, memory nor disk` | `unknown` |
| `<figure> is over its limit`, one for each such figure | `strained` |
| `no figure for <figure>`, one for each missing one; for a machine with neither, `load per core or CPU use` | `strained`, `up` |

## The queries

For the label `host`, the value `gannet` and the default of 90 seconds, Gantry
asks for the parts below. It joins them with `or` into one query, each wrapped
as `label_replace(<part>, "gantry", "<tag>", "", "")`, so that the answer says
which part a sample is from. `rate` looks back 300 seconds, or twice
`answered_within_seconds` when that is more, since it needs two samples.

Every part asks for a range of time and not for the value now: after a failed
scrape Prometheus has no value now, and the range still holds the one before.

`up`, whether any target answered:

```promql
max(max_over_time(up{host="gannet"}[90s]))
```

`load`, from node_exporter:

```promql
max by(job,instance)(last_over_time(node_load5{host="gannet"}[90s])) / count by(job,instance)(last_over_time(node_cpu_seconds_total{host="gannet",mode="idle"}[90s]))
```

`cpu`, from windows_exporter. Release 0.32.0 renamed the counter, so both names
are asked. The second half drops a figure whose exporter has been silent, which
`rate` would show for minutes more:

```promql
clamp_min(100 - 100 * avg by(job,instance)(rate(windows_cpu_time_seconds_total{host="gannet",mode="idle"}[300s]) or rate(windows_cpu_time_total{host="gannet",mode="idle"}[300s])), 0) and on(job,instance) (last_over_time(windows_cpu_time_seconds_total{host="gannet",mode="idle"}[90s]) or last_over_time(windows_cpu_time_total{host="gannet",mode="idle"}[90s]))
```

`memory`, from node_exporter and from windows_exporter:

```promql
100 - 100 * last_over_time(node_memory_MemAvailable_bytes{host="gannet"}[90s]) / last_over_time(node_memory_MemTotal_bytes{host="gannet"}[90s])
```

```promql
100 - 100 * last_over_time(windows_memory_available_bytes{host="gannet"}[90s]) / last_over_time(windows_memory_physical_total_bytes{host="gannet"}[90s])
```

`disk`, every one of them; Gantry chooses which count:

```promql
100 - 100 * last_over_time(node_filesystem_avail_bytes{host="gannet"}[90s]) / last_over_time(node_filesystem_size_bytes{host="gannet"}[90s])
```

```promql
100 - 100 * last_over_time(windows_logical_disk_free_bytes{host="gannet"}[90s]) / last_over_time(windows_logical_disk_size_bytes{host="gannet"}[90s])
```

`read_only`, the disks that cannot be written:

```promql
last_over_time(node_filesystem_readonly{host="gannet"}[90s]) == 1
```

```promql
last_over_time(windows_logical_disk_readonly{host="gannet"}[90s]) == 1
```

`sensor`, from node_exporter:

```promql
100 * last_over_time(node_hwmon_temp_celsius{host="gannet"}[90s]) / (last_over_time(node_hwmon_temp_crit_celsius{host="gannet"}[90s]) > 0)
```

## The health file

`[prometheus] file` names a JSON file in place of a server. It is there for the
samples and for tests, not for an installation: nothing refreshes it, and by
line 5 [above](#how-a-health-is-decided) it is soon too old to say anything.

It is one JSON object. Each key is a machine's name from the installation
config, and each value is the whole body Prometheus gave for that machine's
query: `{"status": "success", "data": {"resultType": "vector", "result":
[...]}}`. It is read like the snapshots, as strict JSON of at most 8 MB. The one in
[`samples/live/`](../samples/README.md) is cut from real answers.

**A health file is private.** It holds your machines' names, mount points and
state. `tools/commit_check.py` does not look for one.

## What was tested

The tests use answers recorded from a real server and real exporters:

- Prometheus 3.17.0
- node_exporter 1.13.1
- windows_exporter 0.32.2
- windows_exporter 0.31.3

No other release was tried, and no other system that speaks Prometheus's
interface.
