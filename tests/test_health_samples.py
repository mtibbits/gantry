"""The sample machines' health (#287): samples/live/health.json, read as an installation reads it, with no network."""

import subprocess
import sys

import pytest

from gantry import live_snapshot, machine_health
from gantry.config import load_config
from gantry.fires import fire_reference
from gantry.sites import config_roots, load_sites
from helpers_config import copy_samples
from helpers_demo import child_env
from test_live_samples import NOW
from test_samples import ROOT

pytestmark = pytest.mark.verifies("gantry:EI-16")

FOUND = {"gannet": machine_health.UP, "tern": machine_health.STRAINED, "plover": machine_health.DOWN}


def test_sample_health(tmp_path):
    """One machine in each of the states a page must show: up, strained and down (#289)."""
    config = load_config(copy_samples(tmp_path) / "gantry.sample.toml")
    roots, reference = config_roots(config), fire_reference(config, NOW)
    sites, _ = load_sites(config, roots)
    snapshots = live_snapshot.read_machines(config, roots, [site.name for site in sites], reference, answers=None)
    got = machine_health.read_health(config, roots, reference, answers=None, snapshots=snapshots)
    assert {name: machine.health for name, machine in got.items()} == FOUND, got
    gannet, tern, plover = got.values()
    # A busy, healthy machine: a sensor at 94%, and a full tmpfs that is not a disk.
    assert (gannet.reasons, gannet.figures[-1].value) == ((), 94)
    assert [(f.kind, f.where) for f in tern.figures if f.over] == [(machine_health.DISK, "C:")]
    assert tern.reasons == ("disk is over its limit", "no figure for sensor")
    assert plover.reasons == ("no target of the machine answered Prometheus in the last 90 seconds",)
    text = (ROOT / "samples" / "live" / "health.json").read_text(encoding="utf-8")
    assert '"fstype": "tmpfs"' in text and '"volume": "HarddiskVolume' in text


# In a process of its own: an audit hook cannot be removed. The last lines are the control.
NO_CONNECTION = """
import sys

def hook(event, args):
    if event.startswith("socket."):
        raise RuntimeError(event)

sys.addaudithook(hook)
from datetime import datetime, timezone
from gantry import live_snapshot, machine_health
from gantry.config import load_config
from gantry.fires import fire_reference
from gantry.sites import config_roots
config = load_config(sys.argv[1])
roots, reference = config_roots(config), fire_reference(config, datetime.now(timezone.utc))
snapshots = live_snapshot.read_machines(config, roots, [], reference, answers=None)
for name, machine in machine_health.read_health(config, roots, reference, answers=None, snapshots=snapshots).items():
    print(name, machine.health)
print("fetch imported:", "gantry.live_fetch" in sys.modules)
import socket
try:
    socket.socket()
except RuntimeError as refused:
    print("the hook raised:", refused)
"""


@pytest.mark.verifies("gantry:BRule-3")
def test_sample_health_opens_no_connection(tmp_path):
    config = copy_samples(tmp_path) / "gantry.sample.toml"
    ran = subprocess.run([sys.executable, "-P", "-B", "-c", NO_CONNECTION, str(config)], env=child_env(ROOT),
                         capture_output=True, timeout=60)
    assert ran.returncode == 0, ran.stderr.decode("utf-8", "replace")
    assert ran.stdout.decode("utf-8").splitlines() == [
        *(f"{name} {health}" for name, health in FOUND.items()),
        "fetch imported: False", "the hook raised: socket.__new__"]
