"""gantry.roots answers the same while doing less work (#171).

list_confined takes each entry's type from the listing's own entry data: its
entries must equal those of the base algorithm, frozen here as
reference_entries (one os.lstat per entry, the rule as of addb926), for every
entry kind the records reader meets. These differentials are recorded green
before the change. On Windows the listing's data comes from the directory
read itself, so the junction rows there are the evidence that a reparse tag
is still seen.

Every fixture path starts from os.path.realpath(tmp_path): a Windows
runner's temp path holds an 8.3 short name.
"""

import os
import stat
from pathlib import Path

import pytest

from helpers_links import junction, link_dir, symlink

from gantry import roots as roots_module
from gantry.roots import Entry, directory_roots, list_confined

needs_windows = pytest.mark.skipif(os.name != "nt", reason="a junction needs Windows")


def _frozen_is_link(st) -> bool:
    tag = getattr(st, "st_reparse_tag", 0)
    return stat.S_ISLNK(st.st_mode) or tag == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1)


def reference_entries(roots, folder) -> list[Entry]:
    """list_confined's entries by the base algorithm: one os.lstat per entry."""
    resolved = os.path.realpath(folder)
    entries = []
    with os.scandir(resolved) as it:
        for e in it:
            child = os.path.join(resolved, e.name)
            lst = os.lstat(child)
            if not _frozen_is_link(lst):
                entries.append(Entry(e.name, stat.S_ISDIR(lst.st_mode), stat.S_ISREG(lst.st_mode), False, False))
                continue
            target = os.path.realpath(child)
            if roots_module._admitting(roots, os.path.normcase(target), False) is None:
                entries.append(Entry(e.name, False, False, True, True))
                continue
            try:
                st = os.stat(target)
            except OSError:
                entries.append(Entry(e.name, False, False, True, False))
                continue
            entries.append(Entry(e.name, stat.S_ISDIR(st.st_mode), stat.S_ISREG(st.st_mode), True, False))
    return entries


def _by_name(entries):
    return sorted(entries, key=lambda e: e.name)


def _base(tmp_path):
    base = Path(os.path.realpath(tmp_path))
    inside, outside = base / "inside", base / "outside"
    folder = inside / "folder"
    folder.mkdir(parents=True)
    outside.mkdir()
    return directory_roots([inside]), inside, outside, folder


def test_listing_matches_the_lstat_rule(tmp_path):
    roots, inside, outside, folder = _base(tmp_path)
    (folder / "a.md").write_bytes(b"text\n")
    (folder / "empty.md").write_bytes(b"")
    (folder / "sub").mkdir()
    (inside / "target").mkdir()
    symlink(folder / "a.md", folder / "file-link")
    link_dir(inside / "target", folder / "dir-link")  # a junction on Windows
    symlink(inside / "target", folder / "dir-symlink", directory=True)  # a directory symlink on Windows too
    symlink(outside, folder / "out-link", directory=True)
    symlink(folder / "removed", folder / "dangling")
    got = _by_name(list_confined(roots, folder, key="devdoc_dir"))
    want = _by_name(reference_entries(roots, folder))
    assert len(want) == 8
    assert got == want
    kinds = {e.name: (e.is_dir, e.is_file, e.is_link, e.leaves_roots) for e in got}
    assert kinds["file-link"] == (False, True, True, False)
    assert kinds["dir-link"] == kinds["dir-symlink"] == (True, False, True, False)
    assert kinds["out-link"] == (False, False, True, True)
    assert kinds["dangling"] == (False, False, True, False)


@needs_windows
def test_junction_listing_matches_the_lstat_rule(tmp_path):
    roots, inside, outside, folder = _base(tmp_path)
    (inside / "target").mkdir()
    removed = inside / "removed"
    removed.mkdir()
    junction(inside / "target", folder / "in-junction")
    junction(outside, folder / "out-junction")
    junction(removed, folder / "gone-junction")
    removed.rmdir()
    got = _by_name(list_confined(roots, folder, key="devdoc_dir"))
    want = _by_name(reference_entries(roots, folder))
    assert len(want) == 3
    assert got == want
    assert all(e.is_link for e in got)
