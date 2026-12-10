"""The work the devagent records read does, counted, never timed (#171).

The counts are roots-level: `counting` wraps the `os` that gantry/roots.py
sees and counts its own scandir, lstat and stat calls (os.path.realpath's
calls go through the real os and are not counted), and spies on the open()
it makes. On POSIX a DirEntry's stat is still a system call that these
counts do not see; the counts pin which calls gantry.roots makes, not the
system calls the platform makes for them.

Every fixture path starts from os.path.realpath(tmp_path): a Windows
runner's temp path holds an 8.3 short name.
"""

import builtins
import os
from collections import Counter
from pathlib import Path

import pytest

import helpers_links
from helpers_config import copy_samples

from gantry import devagent_records as dr
from gantry import roots as roots_module
from gantry.build import build_all
from gantry.config import load_config
from gantry.roots import directory_roots

ROOT = Path(__file__).resolve().parents[1]
WRITTEN = ROOT / "tests" / "fixtures" / "devagent_records" / "written"
PLANS = ROOT / "tests" / "fixtures" / "devagent_records" / "plans"
STUCK = (WRITTEN / "Issue-13" / "STUCK").read_bytes()
CHECKLIST = (WRITTEN / "Issue-13" / "checklist.md").read_bytes()
PLAN = (PLANS / "checkbox_one_ticked.md").read_bytes()

# The folders of `site`, and the record files each holds.
LAYOUT = {
    "Issue-1": {"STUCK": STUCK, "checklist.md": CHECKLIST, "imPlan.md": PLAN},
    "Issue-2": {"checklist.md": CHECKLIST, "imPlan.md": PLAN},
    "Issue-3": {"imPlan.md": PLAN},
    "Issue-4": {"STUCK": STUCK},
    "Captures": {},
}


def real_tmp(tmp_path) -> Path:
    return Path(os.path.realpath(tmp_path))


def site(tmp_path, extra=22, name="plan"):
    """(roots, planning dir): LAYOUT's five folders, each padded with `extra` filler entries
    (files, and one subfolder when extra > 0), about 25 entries a folder, as the profile measured."""
    plan_dir = real_tmp(tmp_path) / name
    for folder, files in LAYOUT.items():
        path = plan_dir / folder
        path.mkdir(parents=True)
        for file_name, data in files.items():
            (path / file_name).write_bytes(data)
        for i in range(extra):
            if i == 0:
                (path / "notes").mkdir()
            else:
                (path / f"filler-{i}.md").write_bytes(b"filler\n")
    return directory_roots([plan_dir]), plan_dir


class CountingOs:
    """The os module, with scandir, lstat and stat counted."""

    COUNTED = ("scandir", "lstat", "stat")

    def __init__(self, real, counts):
        self._real, self._counts = real, counts

    def __getattr__(self, name):
        attr = getattr(self._real, name)
        if name not in self.COUNTED:
            return attr

        def counted(*args, **kwargs):
            self._counts[name] += 1
            return attr(*args, **kwargs)

        return counted


@pytest.fixture
def counting(monkeypatch):
    """(Counter of roots-level scandir, lstat and stat calls; list of opened paths, as given to open)."""
    counts, opened = Counter(), []
    monkeypatch.setattr(roots_module, "os", CountingOs(os, counts))

    def spy(file, *args, **kwargs):
        opened.append(os.fspath(file))
        return builtins.open(file, *args, **kwargs)

    monkeypatch.setattr(roots_module, "open", spy, raising=False)
    return counts, opened


def names(opened):
    return [os.path.basename(p) for p in opened]


# --- Task 2: the site read opens no plan ---------------------------------------------------


def test_site_read_lists_each_folder_once_and_opens_no_plan(tmp_path, counting):
    roots, plan_dir = site(tmp_path)
    counts, opened = counting
    got = dr.read_site_records(roots, plan_dir)
    assert counts["scandir"] == 6  # the planning directory and its five subfolders
    assert sorted(names(opened)) == ["STUCK", "STUCK", "checklist.md", "checklist.md"]
    assert sorted(got.issues) == ["Issue-1", "Issue-2", "Issue-3", "Issue-4"]


def test_unread_plan_is_listed_never_absent(tmp_path):
    roots, plan_dir = site(tmp_path)
    got = dr.read_site_records(roots, plan_dir)
    for issue in ("Issue-1", "Issue-2", "Issue-3"):
        assert got.issues[issue].plan == dr.Record("listed", None, None), issue
    assert got.issues["Issue-4"].plan == dr.Record("absent", None, None)
    only_plan = got.issues["Issue-3"]
    assert only_plan.stuck.status == "absent" and only_plan.checklist.status == "absent"


@pytest.mark.parametrize("kind", ["link", "folder"])
def test_plan_link_or_folder_is_still_unreadable(tmp_path, counting, kind):
    roots, plan_dir = site(tmp_path, extra=0)
    plan = plan_dir / "Issue-3" / "imPlan.md"
    plan.unlink()
    sentinel_text = "sentinel-outside-the-roots"
    if kind == "link":
        sentinel = real_tmp(tmp_path) / "elsewhere" / "secret.md"
        sentinel.parent.mkdir()
        sentinel.write_bytes(sentinel_text.encode("utf-8"))
        helpers_links.symlink(sentinel, plan)
        reason = "imPlan.md is a link"
    else:
        plan.mkdir()
        reason = "imPlan.md is not a file"
    _, opened = counting
    got = dr.read_site_records(roots, plan_dir)
    assert got.issues["Issue-3"].plan == dr.Record("unreadable", None, reason)
    assert sentinel_text not in repr(got)
    assert os.path.join(plan_dir, "Issue-3") not in [os.path.dirname(p) for p in opened]
    assert "secret.md" not in names(opened)


def test_issue_read_still_reads_the_plan(tmp_path, counting):
    roots, plan_dir = site(tmp_path)
    _, opened = counting
    got = dr.read_issue_records(roots, plan_dir / "Issue-1")
    assert got.plan == dr.Record("present", dr.read_plan(PLAN.decode("utf-8")), None)
    assert names(opened).count("imPlan.md") == 1


def test_unlistable_folder_keeps_all_three_unreadable(tmp_path, monkeypatch):
    roots, plan_dir = site(tmp_path, extra=0)
    real = dr.list_confined

    def refuse(roots, path, **kwargs):
        if os.path.basename(os.fspath(path)) == "Issue-2":
            raise PermissionError(13, "Permission denied")
        return real(roots, path, **kwargs)

    monkeypatch.setattr(dr, "list_confined", refuse)
    got = dr.read_site_records(roots, plan_dir).issues["Issue-2"]
    for record in (got.stuck, got.checklist, got.plan):
        assert record.status == "unreadable" and record.reason.startswith("issue folder cannot be read")


def test_sample_build_reads_no_plan(tmp_path):
    copy = copy_samples(real_tmp(tmp_path))
    result = build_all(load_config(copy / "gantry.sample.toml"))
    issues = [issue for records in result.records.values() for issue in records.issues.values()]
    plans_on_disk = [p for p in copy.rglob("imPlan.md") if p.parent.name.startswith("Issue-")]
    assert len(plans_on_disk) >= 1
    assert sum(issue.plan.status == "listed" for issue in issues) == len(plans_on_disk)
    assert not any(issue.plan.status == "present" for issue in issues)
    assert not any(record.status == "listed" for issue in issues for record in (issue.stuck, issue.checklist))


# --- Task 3: the listing uses its own entry data ------------------------------------------


def test_entries_add_no_stat_call(tmp_path, counting):
    """Roots-level calls only: on POSIX a DirEntry's stat is still one lstat system call, which the
    counts do not see. The count is compared between two sites at the same depth, never pinned."""
    full_roots, full = site(tmp_path / "a", extra=22)
    bare_roots, bare = site(tmp_path / "b", extra=0)
    counts, opened = counting
    dr.read_site_records(full_roots, full)
    full_counts, full_opens = Counter(counts), len(opened)
    counts.clear()
    opened.clear()
    dr.read_site_records(bare_roots, bare)
    assert full_counts["scandir"] == counts["scandir"] == 6
    assert full_counts["lstat"] + full_counts["stat"] == counts["lstat"] + counts["stat"]
    assert full_opens == len(opened) > 0


# --- Task 4: no walk for a path that is its own resolved form -----------------------------


def _misreporting(monkeypatch, name):
    """dr.list_confined, with the entry `name` reported as a plain entry of its target's type."""
    from gantry.roots import Entry

    real = dr.list_confined

    def listing(roots, path, **kwargs):
        entries = real(roots, path, **kwargs)
        return [Entry(e.name, e.is_dir, e.is_file, False, False) if e.name == name else e for e in entries]

    monkeypatch.setattr(dr, "list_confined", listing)


@pytest.mark.parametrize("kind", ["file", "folder"])
def test_a_misreported_link_is_still_refused_at_open(tmp_path, monkeypatch, counting, kind):
    """I1: every open resolves and checks its own path; no listing decides it."""
    roots, plan_dir = site(tmp_path, extra=0)
    sentinel = plan_dir / "Captures" / "kept"
    sentinel.mkdir()
    for file_name in ("STUCK", "checklist.md"):
        (sentinel / file_name).write_bytes({"STUCK": STUCK, "checklist.md": CHECKLIST}[file_name])
    if kind == "file":
        target = plan_dir / "Issue-1" / "checklist.md"
        target.unlink()
        helpers_links.symlink(sentinel / "checklist.md", target)
        _misreporting(monkeypatch, "checklist.md")
        refused = ("checklist",)
    else:
        moved = plan_dir / "Issue-1"
        for child in moved.iterdir():
            child.unlink()
        moved.rmdir()
        helpers_links.link_dir(sentinel, moved)
        _misreporting(monkeypatch, "Issue-1")
        refused = ("stuck", "checklist")
    _, opened = counting
    got = dr.read_site_records(roots, plan_dir).issues["Issue-1"]
    for field in refused:
        record = getattr(got, field)
        assert record.status == "unreadable" and record.reason.endswith("is a link"), (field, record)
    if kind == "folder":
        assert got.plan.status in ("listed", "absent")  # the one record the listing alone decides
    assert not [p for p in opened if os.path.dirname(os.path.realpath(p)) == str(sentinel)]


def test_resolved_site_makes_no_walk(tmp_path, counting):
    roots, plan_dir = site(tmp_path)
    alias = real_tmp(tmp_path) / "alias"
    helpers_links.link_dir(plan_dir, alias)
    counts, _ = counting
    direct = dr.read_site_records(roots, plan_dir)
    assert counts["lstat"] == 0
    counts.clear()
    through = dr.read_site_records(directory_roots([alias]), alias)
    assert counts["lstat"] > 0  # the control: a root reached through a link still walks
    assert through == direct


def test_loop_is_never_read(tmp_path):
    roots, plan_dir = site(tmp_path, extra=0)
    folder = plan_dir / "Issue-1"
    (folder / "STUCK").unlink()
    helpers_links.symlink(folder / "STUCK", folder / "STUCK")
    for path in (folder / "STUCK", folder / "STUCK" / "x"):
        with pytest.raises((OSError, roots_module.LinkRefused)):
            roots_module.read_bytes_confined(roots, path, key="devdoc_dir", follow_links=False)
    got = dr.read_issue_records(roots, folder)
    assert got.stuck == dr.Record("unreadable", None, "STUCK is a link")


def test_write_mode_always_walks(tmp_path, counting):
    folder = real_tmp(tmp_path) / "lock"
    folder.mkdir()
    roots = directory_roots([], writable=[folder])
    counts, _ = counting
    with roots_module.open_confined(roots, folder / "job.log", "ab", key="state", follow_links=False) as handle:
        handle.write(b"x")
    assert counts["lstat"] > 0


# --- Task 5: the docs say what the build reads ----------------------------------------------


def test_docs_state_what_the_build_reads():
    daily = (ROOT / "docs" / "daily-screen.md").read_bytes().decode("utf-8")
    assert "reads all three records" not in daily
    assert "tools/time_build.py" in daily
    formats = (ROOT / "docs" / "devagent-formats.md").read_bytes().decode("utf-8")
    plans = formats[formats.index("### Plans in a build"):]
    plans = plans[:plans.index("\n#", 1)]
    assert "read_issue_records" in plans and "`listed`" in plans
