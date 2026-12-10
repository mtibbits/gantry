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


# --- Task 4: no walk for a path that is its own resolved form ------------------------------

# 21 tails, each joined to every base as written, so `.`, `..`, a doubled separator and a
# trailing separator reach the predicate unnormalised. "symlink" grids hold every link kind;
# "junction" grids (Windows, no privilege needed) hold folder links only, so their rows that
# need a file link, a dangling link or a loop read as missing.
TAILS = (
    "file.md",                      # plain
    "sub/deep.md",                  # nested
    "dirlink/deep.md",              # folder link in the root
    "sibling-link/file.md",         # link to the sibling root
    "out-link/file.md",             # link out of the roots
    "filelink",                     # file link
    "dangling",                     # dangling link
    "loop",                         # a self-loop
    "loop/x",                       # below a self-loop
    "ownroot/file.md",              # link to its own root
    "sub/nested-link/deep.md",      # a link deeper down
    "dirlink/../file.md",           # a link before `..`
    "./file.md",                    # `.`
    "sub//deep.md",                 # a doubled separator
    "missing.md",                   # missing
    "sub/",                         # trailing separator
    "sub",                          # a folder
    "out-link",                     # the link out itself
    "sibling-link",                 # the sibling link itself
    "ownroot",                      # the own-root link itself
    "sub/./deep.md",                # `.` inside
)
WINDOWS_TAILS = ("FILE.MD", "SUB/deep.md")  # letter case changed, and `/` on Windows


def _grid(tmp_path, kind):
    """{name: path} of the grid's folders, with every link of `kind` made."""
    base = Path(os.path.realpath(tmp_path))
    a, b, out = base / "a", base / "b", base / "out"
    (a / "sub").mkdir(parents=True)
    b.mkdir()
    out.mkdir()
    for folder in (a, b, out):
        (folder / "file.md").write_bytes(b"text\n")
    (a / "sub" / "deep.md").write_bytes(b"deep\n")
    make = junction if kind == "junction" else (lambda target, link: symlink(target, link, directory=True))
    make(a / "sub", a / "dirlink")
    make(b, a / "sibling-link")
    make(out, a / "out-link")
    make(a, a / "ownroot")
    make(a / "sub", a / "sub" / "nested-link")
    make(a, base / "alink")
    if kind == "symlink":
        symlink(a / "file.md", a / "filelink")
        symlink(a / "nothere", a / "dangling")
        symlink(a / "loop", a / "loop")
    return {"base": base, "a": a, "b": b, "out": out, "alink": base / "alink"}


def _grid_rows(tmp_path, kind):
    """Every (roots name, base name, path text, resolved) row _check admits, and the total row count."""
    import time_build

    g = _grid(tmp_path, kind)
    root_sets = {"a+b": [g["a"], g["b"]], "alink+b": [g["alink"], g["b"]], "a": [g["a"]]}
    bases = {"a": str(g["a"]), "alink": str(g["alink"]), "a/sub/..": str(g["a"] / "sub") + os.sep + "..",
             "b": str(g["b"]), "out": str(g["out"])}
    tails = TAILS + (WINDOWS_TAILS if os.name == "nt" else ())
    rows, total = [], 0
    for roots_name, paths in root_sets.items():
        roots = directory_roots(paths)
        for base_name, base_text in bases.items():
            for tail in tails:
                total += 1
                text = base_text + os.sep + tail.replace("/", os.sep if tail not in WINDOWS_TAILS else "/")
                try:
                    resolved = roots_module._check(roots, text, key="devdoc_dir", site=None)
                except roots_module.OutsideRoots:
                    continue
                fast = roots_module._resolved_as_written(text, resolved)
                assert fast == time_build.resolved_as_written(text, resolved), text  # one predicate, two spellings
                rows.append((roots, roots_name, base_name, text, resolved, fast))
    return rows, total


def _assert_grid(rows, loop):
    """Every fast-path row: the walk refuses nothing, except a row through the self-loop `loop`,
    whose open must then fail on its own (the named exception). The number of such rows."""
    loop_rows = 0
    for roots, _, base_name, text, resolved, fast in rows:
        if not fast:
            continue
        assert base_name != "alink", text  # a root reached through a link never takes the fast path
        try:
            roots_module._refuse_links(roots, text, key="devdoc_dir", site=None)
        except roots_module.LinkRefused:
            assert text == str(loop) or text.startswith(str(loop) + os.sep), text
            with pytest.raises(OSError):
                open(resolved, "rb", opener=roots_module._nofollow).close()
            loop_rows += 1
    return loop_rows


def test_resolved_as_written_has_no_refusable_link(tmp_path):
    rows, total = _grid_rows(tmp_path, "symlink")
    fast = [row for row in rows if row[-1]]
    assert total >= 300 and len(rows) >= 200 and len(fast) >= 60, (total, len(rows), len(fast))
    loop_rows = _assert_grid(rows, Path(os.path.realpath(tmp_path)) / "a" / "loop")
    if os.name != "nt":
        assert loop_rows >= 1  # the exception is exercised where realpath leaves the loop in place


@needs_windows
def test_resolved_as_written_junction_grid(tmp_path):
    rows, total = _grid_rows(tmp_path, "junction")
    fast = [row for row in rows if row[-1]]
    assert total >= 300 and len(rows) >= 150 and len(fast) >= 30, (total, len(rows), len(fast))
    assert _assert_grid(rows, Path(os.path.realpath(tmp_path)) / "a" / "loop") == 0
