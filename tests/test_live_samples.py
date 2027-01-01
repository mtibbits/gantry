"""The sample machines (#278): samples/live/, read as an installation reads them.

`gannet` is current, `tern` is old and `plover` has no file, measured from the
sample's own reference time.
"""

import re
import shutil
from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest

from gantry import live_snapshot as ls
from gantry.config import load_config
from gantry.fires import fire_reference
from gantry.sites import config_roots, load_sites
from helpers_config import copy_samples, demo_build, written_bytes
from sample_roles import LOOK_BACKS

NOW = datetime(2026, 12, 23, 9, 30, tzinfo=timezone.utc)
MACHINE_TABLE = re.compile(r"^(?:#[^\n]*\n)*\[machine\.[^\n]*\]\n(?:[^\[\n][^\n]*\n)*\n?", re.MULTILINE)

pytestmark = pytest.mark.verifies("gantry:EI-12")


def read_samples(copy, now=NOW, *, reference=None):
    config = load_config(copy / "gantry.sample.toml")
    roots = config_roots(config)
    sites, _ = load_sites(config, roots)
    return ls.read_machines(config, roots, [site.name for site in sites], reference or fire_reference(config, now),
                            answers=None)


def test_sample_machines_give_three_results(tmp_path):
    got = read_samples(copy_samples(tmp_path))
    assert {name: m.status for name, m in got.items()} == {
        "gannet": ls.READ, "tern": ls.OLD, "plover": ls.MISSING}, [m.reason for m in got.values()]
    snapshot = got["gannet"].snapshot
    assert (snapshot.foreign_sessions, snapshot.foreign_issues) == (1, 1)
    assert Counter(s.state for s in snapshot.sessions) == {**dict.fromkeys(ls.STATES, 1), "working": 2}
    listed = {(i.site, i.issue) for i in snapshot.issues}
    assert any((d.site, d.issue) not in listed for d in snapshot.dependencies)
    assert set(snapshot.projects) - {site for site, _ in listed} >= {"lighthouse", "orchard"}
    assert [n.part for n in snapshot.not_read] == ["checklist"]


def test_sample_ages_use_the_sample_reference_time(tmp_path):
    copy = copy_samples(tmp_path)
    assert read_samples(copy) == read_samples(copy, NOW + timedelta(days=365))
    # The control: measured from the clock instead, the same file is old.
    assert read_samples(copy, reference=NOW)["gannet"].status == ls.OLD


def test_sample_issue_text_is_the_sample_file(tmp_path):
    copy = copy_samples(tmp_path)

    def text(site, issue, name):
        path = copy / site / issue / name
        return path.read_bytes().decode("utf-8") if path.exists() else None

    issues = read_samples(copy)["gannet"].snapshot.issues
    assert [(i.site, i.issue) for i in issues] == [("harbor", "Issue-13"), ("harbor", "Issue-6")]
    for i in issues:
        assert (i.checklist, i.stuck) == (text(i.site, i.issue, "checklist.md"), text(i.site, i.issue, "STUCK"))
    assert issues[0].stuck is not None and issues[1].stuck is None


def test_machine_tables_change_the_lane_board_and_the_do_list_only(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    code, out, *printed = demo_build(tmp_path, monkeypatch, copy=copy)
    pages = written_bytes(out)
    assert code == 0 and len(pages) == 12 + len(LOOK_BACKS)  # with the five look-back pages (#300)
    shutil.rmtree(out)
    config = copy / "gantry.sample.toml"
    text, cut = MACHINE_TABLE.subn("", config.read_bytes().decode("utf-8"))
    assert cut == 3 and "machine" not in text
    config.write_bytes(text.encode("utf-8"))
    code, out, *printed_without = demo_build(tmp_path, monkeypatch, copy=copy)
    assert code == 0 and printed_without == printed
    without = written_bytes(out)
    # The lane plan names a machine the config no longer has, so the board has no lane; no other file reads one.
    assert without.pop("lanes.html") != pages.pop("lanes.html")
    # The daily page has a Do list only with a machine (#296).
    assert b'id="do"' in pages.pop("daily.html") and b'id="do"' not in without.pop("daily.html")
    assert without == pages
