# Recorded answers of Prometheus

What a real Prometheus answered to the query `gantry/machine_health.py` builds,
recorded on 2026-12-28 from real exporters (#287). `tests/test_machine_health.py`
serves them again from a loopback server. Each file holds one answer:

- `prometheus`, `exporter`: the releases it came from (`none` when no exporter
  matters);
- `label`, `value`, `window`: what the query was made from, and `query`, the
  query itself. A test compares it with today's: a changed query needs new
  recordings;
- `edited`: each thing changed by hand afterwards. Nothing was;
- `status`: the HTTP status, when it is not 200;
- `answer`: the body, parsed, on one line.

| File | State when asked |
|---|---|
| `linux-up`, `windows-up`, `windows-0.31-up` | over five minutes after the first scrape |
| `linux-last-failed`, `windows-last-failed` | the exporter was stopped, one failed scrape later |
| `linux-exporter-silent`, `windows-exporter-silent` | it was stopped over 90 seconds ago, and a second target with the label answers |
| `linux-down`, `windows-down` | the only target was stopped over 90 seconds ago |
| `two-targets-one-answers` | the exporter answers, a second target never did |
| `no-target` | a label value no target has |
| `quoted-value` | a target whose label value holds quotes, a backslash and braces |
| `error` | the answer to a broken query |

## Recording them again

Everything listens on 127.0.0.1. Prometheus and windows_exporter ran on
Windows, node_exporter in WSL, whose loopback ports Windows can reach. Take the
official release files, and check them against each release's `sha256sums.txt`.

The Linux exporter runs in namespaces of its own (`unshare -Urmpf --mount-proc
bash <this script>`, with no root), so that it sees made-up sensors, a full
`tmpfs` and, under a neutral name, the read-only image that WSL mounts for its
kernel headers. `yes > /dev/null` gave WSL a small steady load.

```sh
H=/tmp/gantry-rec/hwmon; mkdir -p $H/hwmon0 $H/hwmon1
echo coretemp > $H/hwmon0/name; echo 94000 > $H/hwmon0/temp1_input; echo 100000 > $H/hwmon0/temp1_crit
echo nvme > $H/hwmon1/name; echo 97000 > $H/hwmon1/temp1_input
mount --bind $H /sys/class/hwmon
mount -t tmpfs -o size=1m tmpfs /srv
head -c 1048576 /dev/zero > /srv/fill || true
mount --rbind "/usr/src/linux-headers-$(uname -r)" /media
exec /tmp/gantry-rec/ne/node_exporter --web.listen-address=127.0.0.1:19100 \
  --collector.filesystem.mount-points-exclude='^/(dev|proc|sys|mnt|usr|tmp|run/user)($|/)'
```

The two Windows exporters, on ports 19182 (0.32.2) and 19183 (0.31.3):

```
windows_exporter --collectors.enabled=cpu,memory,logical_disk --web.listen-address=127.0.0.1:19182
```

Two Prometheus servers, on ports 19090 and 19091, with a scrape interval of 15
seconds, asked the same exporters:

```
prometheus --config.file=<file> --web.listen-address=127.0.0.1:19090 --storage.tsdb.path=<an empty folder>
```

| Server | `host` label | Targets |
|---|---|---|
| 19090 | `gannet` | node_exporter |
| 19090 | `we"ird\x} or up{` | node_exporter |
| 19090 | `tern` | windows_exporter 0.32.2 |
| 19090 | `plover` | windows_exporter 0.31.3 |
| 19091 | `gannet` | node_exporter; the server itself |
| 19091 | `tern` | windows_exporter 0.32.2; the server itself |
| 19091 | `plover` | node_exporter; port 19199, where nothing listens |

Then, in this order:

1. Five and a half minutes after the first scrape, record the `*-up` files,
   `quoted-value`, `no-target` and `error` from 19090, and
   `two-targets-one-answers` from 19091. Each figure must be over 0 and under
   its default limit: when one is not, wait for the computer to be less busy and
   record again. Never change a figure.
   (That happened: the Windows files are from a second run, with no Linux
   exporter, after an antivirus scan had ended.)
2. Stop node_exporter and windows_exporter 0.32.2. Once the plain query `up`
   says 0 for both, record the `*-last-failed` files from 19090.
3. 110 seconds after the stop, record the `*-exporter-silent` files from 19091
   and the `*-down` files from 19090.

Every target, mount point and device name is listed in
`test_recordings_name_no_host`, so that none says anything about the computer
they came from.
