"""Every file access goes through gantry/roots.py, and only under a run's roots (#59).

Every path here is built at run time from tmp_path. The audit hook that
shows a file outside the roots is never opened or removed is installed once,
at import, for the whole test process (one per xdist worker), and cannot be
removed; it records only inside `recording()` and never raises.
"""

import ntpath
import os
import posixpath
import sys
from contextlib import contextmanager
from datetime import date
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from types import SimpleNamespace

import pytest

import gantry.config
import gantry.roots
import helpers_links
import helpers_portfolio as hp
from gantry.roots import (
    NUL_MESSAGE,
    PACKAGE_KEY,
    LinkRefused,
    OutsideRoots,
    Root,
    Roots,
    Unread,
    add_root,
    directory_roots,
    exists_confined,
    gantry_root,
    is_within,
    list_confined,
    mkdir_confined,
    open_confined,
    outside,
    package_roots,
    read_bytes_confined,
    read_utf8_confined,
    relation,
    remove_confined,
    replace_confined,
    resolve_confined,
    resolved_for_comparison,
    rmtree_confined,
    sample_dir,
    stat_confined,
    write_confined,
)
from helpers_config import add_site_key, append_bytes, copy_samples, literal, open_strerror, replace_bytes, snapshot
from helpers_links import CI_SUFFIX, SYMLINK_REASON, is_link, junction, link_dir, symlink

WINDOWS = os.name == "nt"
needs_windows = pytest.mark.skipif(not WINDOWS, reason="needs Windows")

# --- the audit hook -------------------------------------------------------------------

_EVENTS = {"open", "os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.scandir", "os.listdir"}
_RECORD = []
_ON = [False]


def _hook(event, args):
    if not _ON[0] or event not in _EVENTS:
        return
    try:
        _RECORD.append((event, str(args[0])))
    except Exception:
        pass  # an audit hook must never raise


sys.addaudithook(_hook)


@contextmanager
def recording():
    """The (event, first argument) pairs the process raises while inside."""
    _RECORD.clear()
    _ON[0] = True
    try:
        yield _RECORD
    finally:
        _ON[0] = False


def touched(record, folder):
    """The recorded events whose path lies under `folder`, as given or resolved."""
    prefixes = {os.path.normcase(str(folder)), os.path.normcase(os.path.realpath(folder))}
    return [(e, p) for e, p in record if any(os.path.normcase(p).startswith(x) for x in prefixes)]


def pure(value):
    return isinstance(value, PurePath) and not isinstance(value, Path)


# --- Task 1: the link helpers ---------------------------------------------------------


def test_symlink_helper_skips_without_privilege_and_fails_under_ci(tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        e = OSError("A required privilege is not held by the client")
        e.winerror = 1314
        raise e

    monkeypatch.setattr(helpers_links.os, "symlink", refuse)
    with pytest.raises(pytest.skip.Exception) as skipped:
        symlink(tmp_path / "t", tmp_path / "l", env={})
    assert str(skipped.value) == SYMLINK_REASON
    with pytest.raises(pytest.fail.Exception) as failed:
        symlink(tmp_path / "t", tmp_path / "l", env={"CI": "1"})
    assert str(failed.value).endswith(CI_SUFFIX)


@needs_windows
def test_junction_helper_is_a_link(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    (target / "f.txt").write_bytes(b"inside")
    j = tmp_path / "j"
    junction(target, j)
    assert is_link(j)
    assert not os.path.islink(j)
    assert (j / "f.txt").read_bytes() == b"inside"


# --- the confined functions -----------------------------------------------------------


@pytest.fixture
def tree(tmp_path):
    """(copy, roots, elsewhere): harbor read-only, out writable, elsewhere in no root."""
    copy = copy_samples(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep.txt").write_bytes(b"keep")
    (elsewhere / "real.md").write_bytes(b"real")
    return copy, directory_roots([copy / "harbor"], writable=[copy / "out"]), elsewhere


def test_no_concrete_path_crosses_the_boundary(tree):
    copy, roots, _ = tree
    for root in roots.roots + package_roots().roots:
        assert pure(root.path) and pure(root.given), root
    assert pure(gantry_root()) and pure(sample_dir())
    assert pure(resolve_confined(roots, copy / "harbor" / "WBS.md", key="WBS.md"))
    entries = list_confined(roots, copy / "harbor", key="devdoc_dir")
    assert entries
    for entry in entries:
        for value in vars(entry).values():
            assert not isinstance(value, (os.DirEntry, Path)), entry


@pytest.mark.verifies("gantry:SR-3")
@pytest.mark.parametrize("call", [exists_confined, stat_confined, list_confined])
def test_outside_every_root_raises_not_false_or_empty(tree, call):
    _, roots, elsewhere = tree
    with pytest.raises(OutsideRoots):
        call(roots, elsewhere, key="x")
    with pytest.raises(OutsideRoots):
        call(roots, elsewhere / "nope", key="x")


def test_inside_missing_is_false_or_file_not_found(tree):
    copy, roots, _ = tree
    missing = copy / "harbor" / "nope"
    assert exists_confined(roots, missing, key="x") is False
    for call in (stat_confined, list_confined, read_bytes_confined):
        with pytest.raises(FileNotFoundError):
            call(roots, missing, key="x")


@pytest.mark.verifies("gantry:SR-3")
@pytest.mark.parametrize("mode", ["w", "x", "a", "r+", "wb"])
def test_write_modes_need_a_writable_root(tree, mode):
    copy, roots, _ = tree
    with pytest.raises(OutsideRoots) as e:
        open_confined(roots, copy / "harbor" / "new.txt", mode, key="x")
    assert e.value.kind == "write"
    assert not (copy / "harbor" / "new.txt").exists()
    mkdir_confined(roots, copy / "out", key="output_dir")
    target = copy / "out" / "new.txt"
    if mode == "r+":
        target.write_bytes(b"")
    with open_confined(roots, target, mode, key="output_dir"):
        pass
    assert target.exists()
    if os.name != "nt":
        with open(copy / "out" / "plain.txt", "w"):
            pass
        assert target.stat().st_mode & 0o777 == (copy / "out" / "plain.txt").stat().st_mode & 0o777


def test_text_mode_is_utf8_unless_told_otherwise(tmp_path):
    """Not the locale's encoding (#123)."""
    roots, path = directory_roots([], writable=[tmp_path]), tmp_path / "f.txt"
    with open_confined(roots, path, "w", key="x") as handle:
        assert handle.encoding == "utf-8"
        handle.write("\u00e9")
    assert path.read_bytes() == b"\xc3\xa9"
    with open_confined(roots, path, key="x") as handle:
        assert handle.encoding == "utf-8" and handle.read() == "\u00e9"
    with open_confined(roots, path, "w", key="x", encoding="latin-1") as handle:
        handle.write("\u00e9")
    assert path.read_bytes() == b"\xe9"
    with open_confined(roots, path, "wb", key="x") as handle:
        handle.write(b"\x00")
    assert path.read_bytes() == b"\x00"


def test_read_refusal_kind_is_read(tree):
    _, roots, elsewhere = tree
    with pytest.raises(OutsideRoots) as e:
        read_bytes_confined(roots, elsewhere / "keep.txt", key="x")
    assert e.value.kind == "read"


def test_nul_raises_value_error_before_the_root_check(tree):
    _, roots, elsewhere = tree
    for call in (read_bytes_confined, exists_confined, stat_confined, list_confined):
        with pytest.raises(ValueError) as e:
            call(roots, str(elsewhere / "a") + "\x00b", key="x")
        assert not isinstance(e.value, OutsideRoots)
        assert str(e.value) == NUL_MESSAGE


@pytest.mark.verifies("gantry:SR-3")
def test_dotdot_leaving_a_root_is_refused(tree, tmp_path):
    copy, roots, _ = tree
    with pytest.raises(OutsideRoots) as e:
        read_bytes_confined(roots, copy / "harbor" / ".." / "lighthouse" / "WBS.md", key="WBS.md", site="harbor")
    assert str(e.value) == "WBS.md for site harbor is outside the configured roots"
    for part in (str(tmp_path), os.path.realpath(tmp_path)):
        assert part not in str(e.value)


@pytest.mark.verifies("gantry:SR-3")
def test_write_and_remove_outside_are_refused_and_untouched(tree):
    _, roots, elsewhere = tree
    with recording() as record:
        # The control: a plain open outside must be recorded, so the hook works.
        with open(elsewhere / "keep.txt", "rb"):
            pass
        assert touched(record, elsewhere)
        record.clear()
        with pytest.raises(OutsideRoots) as e:
            write_confined(roots, elsewhere / "x.html", b"page", key="output_dir")
        assert str(e.value) == "output_dir is outside the configured roots"
        with pytest.raises(OutsideRoots):
            remove_confined(roots, elsewhere / "keep.txt", key="output_dir")
        with pytest.raises(OutsideRoots):
            mkdir_confined(roots, elsewhere / "made", key="output_dir")
        found = touched(record, elsewhere)
    assert found == []
    assert (elsewhere / "keep.txt").read_bytes() == b"keep"
    assert not (elsewhere / "x.html").exists()
    assert not (elsewhere / "made").exists()


@pytest.mark.verifies("gantry:SR-3")
def test_symlink_below_a_root_is_refused(tree):
    copy, roots, elsewhere = tree
    wbs = copy / "harbor" / "WBS.md"
    wbs.unlink()
    symlink(elsewhere / "real.md", wbs)
    with recording() as record:
        with pytest.raises(OutsideRoots) as e:
            read_bytes_confined(roots, wbs, key="WBS.md", site="harbor")
        found = touched(record, elsewhere)
    assert found == []
    assert str(e.value) == "WBS.md for site harbor is outside the configured roots"
    entry = {e.name: e for e in list_confined(roots, copy / "harbor", key="devdoc_dir")}["WBS.md"]
    assert entry.is_link and entry.leaves_roots
    assert not entry.is_file and not entry.is_dir


@needs_windows
def test_junction_below_a_root_is_refused(tree):
    copy, roots, elsewhere = tree
    (elsewhere / "f.txt").write_bytes(b"outside")
    junc = copy / "harbor" / "junc"
    junction(elsewhere, junc)
    with recording() as record:
        with pytest.raises(OutsideRoots):
            open_confined(roots, junc / "f.txt", "rb", key="devdoc_dir", site="harbor")
        with pytest.raises(OutsideRoots):
            list_confined(roots, junc, key="devdoc_dir", site="harbor")
        found = touched(record, elsewhere)
    assert found == []
    entry = {e.name: e for e in list_confined(roots, copy / "harbor", key="devdoc_dir")}["junc"]
    assert entry.is_link and entry.leaves_roots
    assert not entry.is_file and not entry.is_dir


def test_link_inside_the_roots_lists_as_its_target(tree):
    copy, roots, _ = tree
    sub = copy / "harbor" / "sub"
    sub.mkdir()
    link_dir(sub, copy / "harbor" / "inner")
    entry = {e.name: e for e in list_confined(roots, copy / "harbor", key="devdoc_dir")}["inner"]
    assert entry.is_link and entry.is_dir
    assert not entry.is_file and not entry.leaves_roots


def _entry_tree(tmp_path):
    """(roots, folder): a file, a folder, a link to a folder inside the roots, a link out
    of them and a dangling link, in a folder of one directory root."""
    base = Path(os.path.realpath(tmp_path))
    inside, outside = base / "inside", base / "outside"
    folder = inside / "folder"
    (folder / "sub").mkdir(parents=True)
    outside.mkdir()
    (inside / "target").mkdir()
    (folder / "a.md").write_bytes(b"text\n")
    link_dir(inside / "target", folder / "in-link")
    link_dir(outside, folder / "out-link")
    gone = inside / "gone"
    gone.mkdir()
    link_dir(gone, folder / "dangling")
    gone.rmdir()
    return directory_roots([inside]), folder


ENTRY_NAMES = ("a.md", "sub", "in-link", "out-link", "dangling")


@pytest.mark.verifies("gantry:SR-3")
@pytest.mark.parametrize("name", ENTRY_NAMES, ids=ENTRY_NAMES)
def test_entry_confined_agrees_with_the_listing(tmp_path, name):
    assert len(ENTRY_NAMES) == 5
    roots, folder = _entry_tree(tmp_path)
    listed = {e.name: e for e in list_confined(roots, folder, key="dir")}
    assert gantry.roots.entry_confined(roots, folder / name, key="dir") == listed[name]


@pytest.mark.verifies("gantry:SR-3")
def test_entry_confined_judges_the_last_part_as_written(tmp_path):
    base = Path(os.path.realpath(tmp_path))
    inside = base / "inside"
    (inside / "real" / "child").mkdir(parents=True)
    link_dir(inside / "real", inside / "linked")
    roots = directory_roots([inside])
    entry = gantry.roots.entry_confined(roots, inside / "linked", key="dir")
    assert entry.is_link and entry.is_dir and not entry.leaves_roots
    entry = gantry.roots.entry_confined(roots, inside / "linked" / "child", key="dir")
    assert not entry.is_link and entry.is_dir


@pytest.mark.verifies("gantry:SR-3")
def test_entry_confined_refuses_outside_and_missing(tree):
    copy, roots, elsewhere = tree
    with pytest.raises(OutsideRoots) as refused:
        gantry.roots.entry_confined(roots, elsewhere / "keep.txt", key="refresh.dir")
    assert "refresh.dir" in str(refused.value)
    with pytest.raises(FileNotFoundError):
        gantry.roots.entry_confined(roots, copy / "harbor" / "nope", key="x")
    for bad in ("", ".", ".."):
        with pytest.raises(ValueError):
            gantry.roots.entry_confined(roots, os.path.join(str(copy / "harbor"), bad), key="x")
    with pytest.raises(ValueError):
        gantry.roots.entry_confined(roots, str(copy / "harbor") + os.sep + "a\x00b", key="x")


def test_list_confined_makes_no_lstat_call_per_entry(tree, monkeypatch):
    # The helper list_confined shares with entry_confined takes the listing's own
    # stat result: no os.lstat per entry (#171's cost, kept by #64).
    copy, roots, _ = tree
    folder = os.path.normcase(os.path.realpath(copy / "harbor"))
    calls = []
    real = os.lstat
    monkeypatch.setattr(os, "lstat", lambda path, *a, **k: calls.append(os.fspath(path)) or real(path, *a, **k))
    entries = list_confined(roots, copy / "harbor", key="devdoc_dir")

    def of_entries():
        return [c for c in calls if os.path.normcase(os.path.dirname(c)) == folder]

    # Resolving the folder itself may lstat its own components; none of its entries is lstat'd.
    assert entries and of_entries() == []
    os.lstat(os.path.join(folder, entries[0].name))  # control: an entry's lstat is seen
    assert len(of_entries()) == 1


def test_follow_links_false_refuses_a_symlink(tree):
    copy, roots, _ = tree
    link = copy / "harbor" / "link.md"
    symlink(copy / "harbor" / "WBS.md", link)
    assert read_bytes_confined(roots, link, key="WBS.md") == (copy / "harbor" / "WBS.md").read_bytes()
    with pytest.raises(LinkRefused) as e:
        read_bytes_confined(roots, link, key="WBS.md", site="harbor", follow_links=False)
    assert str(e.value) == "WBS.md for site harbor is a link"
    assert isinstance(e.value, OutsideRoots)


@needs_windows
def test_follow_links_false_refuses_a_junction(tree):
    copy, roots, _ = tree
    sub = copy / "harbor" / "sub"
    sub.mkdir()
    (sub / "x.md").write_bytes(b"inside")
    junction(sub, copy / "harbor" / "j")
    assert read_bytes_confined(roots, copy / "harbor" / "j" / "x.md", key="x") == b"inside"
    with recording() as record:
        with pytest.raises(LinkRefused):
            read_bytes_confined(roots, copy / "harbor" / "j" / "x.md", key="x", follow_links=False)
        opened = [p for e, p in record if e == "open"]
    assert opened == []


def test_follow_links_false_allows_a_link_at_the_root(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    (target / "x.md").write_bytes(b"inside")
    link_dir(target, tmp_path / "linked")
    roots = directory_roots([tmp_path / "linked"])
    assert read_bytes_confined(roots, tmp_path / "linked" / "x.md", key="x", follow_links=False) == b"inside"


def _two_roots(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for folder in (a, b):
        folder.mkdir()
        (folder / "secret.md").write_bytes(b"secret")
    return a, b, directory_roots([a, b])


def test_follow_links_false_refuses_a_link_to_its_own_root(tmp_path):
    a, _, roots = _two_roots(tmp_path)
    link_dir(a, a / "loop")
    with pytest.raises(LinkRefused):
        read_bytes_confined(roots, a / "loop" / "secret.md", key="x", follow_links=False)


def test_follow_links_false_refuses_a_link_to_a_sibling_root(tmp_path):
    a, b, roots = _two_roots(tmp_path)
    link_dir(b, a / "to_b")
    with pytest.raises(LinkRefused):
        read_bytes_confined(roots, a / "to_b" / "secret.md", key="x", follow_links=False)


def test_follow_links_false_refuses_a_link_before_dotdot(tmp_path):
    a, _, roots = _two_roots(tmp_path)
    (a / "deep" / "inner").mkdir(parents=True)
    (a / "deep" / "x.md").write_bytes(b"deep")
    (a / "x.md").write_bytes(b"top")
    link_dir(a / "deep" / "inner", a / "dj")
    with pytest.raises(LinkRefused):
        read_bytes_confined(roots, str(a / "dj") + os.sep + ".." + os.sep + "x.md", key="x", follow_links=False)


# --- the long-path prefix (#123) ------------------------------------------------------

BS = "\\"
DRIVE = "C" + ":"
LONG = BS * 2 + "?" + BS  # Windows' long-path prefix
LONG_SLASHES = "//" + "?/"
DEVICE = BS * 2 + "." + BS
SHARE = "Server" + BS + "Share" + BS + "Root"
VOLUME = "Volume{0A1b}" + BS


def _flavour(monkeypatch, path):
    """gantry.roots under `path`'s rules (ntpath or posixpath) on any operating system.

    Only the module's name `os` changes, and in it `path` and `sep`, with `realpath`
    standing in as the lexical `normpath`. Call only the comparison and check
    functions under it: they touch no disk, but another `os` call would.
    """
    rules = SimpleNamespace(**{**vars(path), "realpath": path.normpath})
    monkeypatch.setattr(gantry.roots, "os", SimpleNamespace(**{**vars(os), "path": rules, "sep": path.sep}))


def _rules_root(text, flavour=PureWindowsPath):
    path = flavour(text)
    return Root(path, path, "root", "directory", True)


# Each body after a long-path prefix, with the plain spelling it stands for, or None
# when it is another kind of name that no plain path spells.
LONG_BODIES = {
    "drive": (DRIVE + BS + "Root" + BS + "Sub", DRIVE + BS + "Root" + BS + "Sub"),
    "drive-root": (DRIVE + BS, DRIVE + BS),
    "escape": (DRIVE + BS + "Root" + BS + ".." + BS + "Secret", DRIVE + BS + "Secret"),
    "drive-no-separator": (DRIVE + "Root", None),
    "digit-drive": ("1" + ":" + BS + "Root", None),
    "unc": ("UNC" + BS + SHARE, BS * 2 + SHARE),
    "unc-escape": ("UNC" + BS + SHARE + BS + ".." + BS + "Secret", BS * 2 + "Server" + BS + "Share" + BS + "Secret"),
    "unc-empty": ("UNC" + BS, None),
    "unc-query-server": ("UNC" + BS + "?" + BS + DRIVE + BS + "Root", None),
    "unc-dot-server": ("UNC" + BS + "." + BS + DRIVE + BS + "Root", None),
    "unc-no-server": ("UNC" + BS + BS + "Share", None),
    "volume": (VOLUME + "Root", None),
    "globalroot": ("GLOBALROOT" + BS + "Device" + BS + "Root", None),
}


@pytest.mark.parametrize("body", list(LONG_BODIES))
@pytest.mark.parametrize("prefix", [LONG, LONG_SLASHES, DEVICE], ids=["long", "long-slashes", "device"])
def test_comparable_forms(monkeypatch, prefix, body):
    """A long-path spelling compares as the plain path it stands for; every other
    text is only case-normalised."""
    _flavour(monkeypatch, ntpath)
    written, plain = LONG_BODIES[body]
    text = prefix + written
    expected = text if plain is None or prefix == DEVICE else plain
    assert gantry.roots._comparable(text) == ntpath.normcase(expected)
    if plain is not None:
        assert gantry.roots._comparable(plain) == ntpath.normcase(plain)


@pytest.mark.parametrize("text", [LONG + DRIVE + BS + "Root", LONG_SLASHES + "c" + ":/Root", "/srv/Root"])
def test_comparable_leaves_posix_text_alone(monkeypatch, text):
    _flavour(monkeypatch, posixpath)
    assert gantry.roots._comparable(text) == text


SAME_PLACE = {
    "drive": (DRIVE + BS + "Root", LONG + DRIVE + BS + "Root"),
    "drive-root": (DRIVE + BS, LONG + DRIVE + BS),
    "slashes": (DRIVE + "/Root", LONG_SLASHES + DRIVE + "/Root"),
    "unc": (BS * 2 + SHARE, LONG + "UNC" + BS + SHARE),
}


@pytest.mark.verifies("gantry:SR-3")
@pytest.mark.parametrize("name", list(SAME_PLACE))
@pytest.mark.parametrize("prefixed_root", [True, False], ids=["prefixed-root", "prefixed-path"])
def test_prefixed_and_plain_paths_are_the_same_place(monkeypatch, name, prefixed_root):
    _flavour(monkeypatch, ntpath)
    plain, prefixed = SAME_PLACE[name]
    root_text, path_text = (prefixed, plain) if prefixed_root else (plain, prefixed)
    root = _rules_root(root_text)
    roots = Roots((root,))
    assert relation(root, _rules_root(path_text)) == "equals"
    assert relation(root, _rules_root(ntpath.join(path_text, "sub"))) == "contains"
    assert is_within(path_text, root_text)
    assert outside(roots, path_text) == []
    # The path handed on is the one written, its prefix kept: only the comparison drops it.
    for given in (path_text, ntpath.join(path_text, "sub", "x.md")):
        assert gantry.roots._check(roots, given, key="x", site=None) == ntpath.normpath(given)
    leaf = ntpath.join(path_text, "x.md")
    assert gantry.roots._check_entry(roots, leaf, key="x", site=None) == ntpath.normpath(leaf)
    # The root's own path is no place to write, whichever way it is spelled.
    with pytest.raises(OutsideRoots):
        gantry.roots._check(roots, path_text, key="x", site=None, write=True)
    with pytest.raises(OutsideRoots):
        gantry.roots._check_entry(roots, path_text, key="x", site=None)
    if name != "drive-root":
        with pytest.raises(OutsideRoots):
            gantry.roots._check(roots, path_text + "x" + BS + "f.md", key="x", site=None)


@pytest.mark.verifies("gantry:SR-3")
def test_other_device_forms_stay_outside(monkeypatch):
    """What is still a device form after resolution compares only with its own spelling.

    This covers the text left by `realpath`, not what Windows resolves first: a
    volume GUID that names an existing file may resolve to its drive form there.
    """
    _flavour(monkeypatch, ntpath)
    root = DRIVE + BS + "Root"
    refused = [
        LONG + VOLUME + "Root" + BS + "x.md",
        LONG + "GLOBALROOT" + BS + "Device" + BS + "Root" + BS + "x.md",
        DEVICE + DRIVE + BS + "Root" + BS + "x.md",
        LONG + "D" + ":" + BS + "Root" + BS + "x.md",
        LONG + root + BS + ".." + BS + "Secret",
    ]
    for written in (root, LONG + root):
        for path in refused:
            with pytest.raises(OutsideRoots):
                gantry.roots._check(Roots((_rules_root(written),)), path, key="x", site=None)
        assert relation(_rules_root(written), _rules_root(refused[-1])) is None
    # A folder, not the bare volume: Python 3.11's pathlib drops a bare volume's last separator.
    volume = _rules_root(LONG + VOLUME + "Root")
    assert relation(volume, _rules_root(LONG + "UNC" + BS + "?" + BS + VOLUME + "Root" + BS + "Sub")) is None
    assert relation(volume, _rules_root(LONG + VOLUME.upper() + "Root" + BS + "Sub")) == "contains"


def test_posix_paths_with_backslashes_are_untouched(monkeypatch):
    """Off Windows a backslash is a letter of a name and two leading slashes are a plain path."""
    _flavour(monkeypatch, posixpath)

    def check(root, path):
        return gantry.roots._check(Roots((_rules_root(root, PurePosixPath),)), path, key="x", site=None)

    folder = DRIVE + BS + "Root"
    named = "/srv/" + LONG + folder
    assert check(named, named + "/x.md") == named + "/x.md"
    with pytest.raises(OutsideRoots):
        check(named, "/srv/" + folder + "/x.md")
    drive = "c" + ":" + "/Root"
    with pytest.raises(OutsideRoots):
        check(LONG_SLASHES + drive, drive + "/x.md")


@needs_windows
def test_a_prefixed_root_still_refuses_a_junction(tmp_path):
    base = os.path.realpath(tmp_path)
    (tmp_path / "target").mkdir()
    (tmp_path / "target" / "x.md").write_bytes(b"x")
    junction(tmp_path / "target", tmp_path / "j")
    roots = add_root(Roots(()), LONG + base, key="root", kind="directory", is_input=False)
    assert str(roots.roots[0].path).startswith(LONG)
    path = os.path.join(base, "j", "x.md")
    assert read_bytes_confined(roots, path, key="x") == b"x"
    with pytest.raises(LinkRefused):
        read_bytes_confined(roots, path, key="x", follow_links=False)


def test_a_long_missing_path_is_an_os_error(tmp_path):
    """An observation of #123's untested claim, not a guard: a missing file whose path
    is longer than 260 characters gives the operating system's error, no refusal."""
    path = tmp_path / ("a" * 100) / ("b" * 100) / ("c" * 100) / "x.md"
    with pytest.raises(OSError):
        read_bytes_confined(directory_roots([tmp_path]), path, key="x")


# --- #128: the one UTF-8 reader -------------------------------------------------------


def test_read_utf8_confined_keeps_the_bom(tmp_path):
    (tmp_path / "f.md").write_bytes(b"\xef\xbb\xbfx\r\n")
    got = read_utf8_confined(directory_roots([tmp_path]), tmp_path / "f.md", key="x")
    assert got == ("\ufeffx\r\n", None)


def _unread_directory(tmp_path):
    (tmp_path / "d").mkdir()
    return directory_roots([tmp_path]), tmp_path / "d", ("not_file", "not a file")


def _unread_not_utf8(tmp_path):
    (tmp_path / "f.md").write_bytes(b"ab\xffc")
    return directory_roots([tmp_path]), tmp_path / "f.md", ("not_utf8", 2)


def _unread_outside(tmp_path):
    (tmp_path / "inside").mkdir()
    (tmp_path / "f.md").write_bytes(b"x")
    return directory_roots([tmp_path / "inside"]), tmp_path / "f.md", ("error", "x is outside the configured roots")


def _unread_nul(tmp_path):
    return directory_roots([tmp_path]), tmp_path / "a\x00b", ("error", NUL_MESSAGE)


def _unread_missing(tmp_path):
    path = tmp_path / "absent.md"
    return directory_roots([tmp_path]), path, ("missing", open_strerror(path))


def _unread_under_file(tmp_path):
    (tmp_path / "f.md").write_bytes(b"x")
    path = tmp_path / "f.md" / "x"
    return directory_roots([tmp_path]), path, ("missing", open_strerror(path))


@pytest.mark.parametrize("make", [_unread_directory, _unread_not_utf8, _unread_outside, _unread_nul,
                                  _unread_missing, _unread_under_file],
                         ids=["directory", "not_utf8", "outside", "nul", "missing", "under_file"])
def test_read_utf8_confined_unread(tmp_path, make):
    roots, path, (kind, detail) = make(tmp_path)
    assert read_utf8_confined(roots, path, key="x") == (None, Unread(kind, detail))


def _non_file_directory(tmp_path):
    path = tmp_path / "d"
    path.mkdir()
    return path


def _non_file_fifo(tmp_path):
    if not hasattr(os, "mkfifo"):
        pytest.skip("a FIFO needs POSIX os.mkfifo")
    path = tmp_path / "fifo"
    os.mkfifo(path)  # only here: an unguarded open of a writer-less FIFO blocks forever
    return path


@pytest.mark.parametrize("make", [_non_file_directory, _non_file_fifo], ids=["directory", "fifo"])
def test_read_utf8_confined_never_opens_a_non_file(tmp_path, monkeypatch, make):
    path = make(tmp_path)

    def breaker(*args, **kwargs):
        raise AssertionError("opened")

    monkeypatch.setattr("gantry.roots.read_bytes_confined", breaker)
    with recording() as record:
        got = read_utf8_confined(directory_roots([tmp_path]), path, key="x")
        opened = [p for e, p in touched(record, path) if e == "open"]
    assert got == (None, Unread("not_file", "not a file"))
    assert opened == []


def test_read_utf8_confined_open_failure_is_error(tmp_path, monkeypatch):
    (tmp_path / "f.md").write_bytes(b"x")

    def denied(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("gantry.roots.read_bytes_confined", denied)
    got = read_utf8_confined(directory_roots([tmp_path]), tmp_path / "f.md", key="x")
    assert got == (None, Unread("error", "Permission denied"))


def test_read_utf8_confined_stat_failure_is_left_to_the_open(tmp_path, monkeypatch):
    (tmp_path / "f.md").write_bytes(b"readable")

    def denied(*args, **kwargs):
        raise PermissionError(13, "x")

    monkeypatch.setattr("gantry.roots.stat_confined", denied)
    got = read_utf8_confined(directory_roots([tmp_path]), tmp_path / "f.md", key="x")
    assert got == ("readable", None)


LIMIT = 16


def test_read_utf8_confined_limit_refuses_by_size_without_opening(tmp_path):
    """A file over the limit is too_large from its size alone: never opened (#71)."""
    big = tmp_path / "big.xml"
    big.write_bytes(b"x" * (LIMIT + 1))
    exact = tmp_path / "exact.xml"
    exact.write_bytes(b"y" * LIMIT)
    roots = directory_roots([tmp_path])
    with recording() as record:
        got = read_utf8_confined(roots, big, key="x", limit=LIMIT)
        opened = [p for e, p in touched(record, big) if e == "open"]
    assert got == (None, Unread("too_large", LIMIT))
    assert opened == []
    assert read_utf8_confined(roots, exact, key="x", limit=LIMIT) == ("y" * LIMIT, None)


def test_read_utf8_confined_limit_holds_when_stat_fails(tmp_path, monkeypatch):
    """With no size to go on, the read itself stops one byte past the limit."""
    big = tmp_path / "big.xml"
    big.write_bytes(b"x" * (LIMIT * 4))

    def denied(*args, **kwargs):
        raise PermissionError(13, "x")

    monkeypatch.setattr("gantry.roots.stat_confined", denied)
    sizes = []
    real_open = open

    class Counting:
        def __init__(self, handle):
            self.handle = handle

        def read(self, n=-1):
            data = self.handle.read(n)
            sizes.append(len(data))
            return data

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.handle.close()

    monkeypatch.setattr("gantry.roots.open", lambda *a, **k: Counting(real_open(*a, **k)), raising=False)
    got = read_utf8_confined(directory_roots([tmp_path]), big, key="x", limit=LIMIT)
    assert got == (None, Unread("too_large", LIMIT))
    assert sum(sizes) <= LIMIT + 1


def test_limit_default_reads_everything(tmp_path):
    path = tmp_path / "f.xml"
    path.write_bytes(b"z" * 100_000)
    assert read_utf8_confined(directory_roots([tmp_path]), path, key="x") == ("z" * 100_000, None)


def _good_files(tmp_path):
    plain, bom, empty = tmp_path / "plain.md", tmp_path / "bom.md", tmp_path / "empty.md"
    plain.write_bytes("caf\u00e9 \u4e00 \U0001d4c1\n".encode())
    bom.write_bytes(b"\xef\xbb\xbfx\r\n")
    empty.write_bytes(b"")
    return [(directory_roots([tmp_path]), path) for path in (plain, bom, empty)]


@pytest.mark.parametrize("make", [_unread_directory, _unread_not_utf8, _unread_outside, _unread_nul,
                                  _unread_missing, _unread_under_file, "good"],
                         ids=["directory", "not_utf8", "outside", "nul", "missing", "under_file", "good"])
def test_read_utf8_bytes_confined_agrees_with_the_text_read(tmp_path, make):
    """#241 D1: the byte read refuses what the text read refuses, and otherwise gives the
    text's own bytes, a byte-order mark kept."""
    cases = _good_files(tmp_path) if make == "good" else [make(tmp_path)[:2]]
    for roots, path in cases:
        text, unread = read_utf8_confined(roots, path, key="x", limit=1000)
        got = gantry.roots.read_utf8_bytes_confined(roots, path, key="x", limit=1000)
        assert got == ((None, unread) if text is None else (text.encode("utf-8"), None)), path


NOT_UTF8_ROWS = {
    # name -> the file's bytes; READ_CHUNK is 8, so a slice is cut near bytes 8 and 16
    "bad-first": b"\xffabcdefghijkl",
    "bad-mid-slice": b"abc\xffdefghijkl",
    "bad-on-cut": b"abcdefgh\xffijkl",
    "bad-before-cut": b"abcdefg\xffhijkl",
    "lone-lead-at-end": b"abcdefghij\xe4",
    "five-continuations-across-cut": b"abcde\x80\x80\x80\x80\x80fghij",
    "lead-then-continuations-across-cut": b"abcd\xf0\x9f\x98\x80\x80\x80ghij",
    "truncated-before-cut": b"abcdef\xe4\xb8ghijklmn",
}


@pytest.mark.parametrize("row", list(NOT_UTF8_ROWS))
def test_not_utf8_offset_matches_a_whole_decode(tmp_path, monkeypatch, row):
    """#241 D1: slice-at-a-time validation names the byte a whole decode names."""
    data = NOT_UTF8_ROWS[row]
    with pytest.raises(UnicodeDecodeError) as caught:
        data.decode("utf-8")
    monkeypatch.setattr("gantry.roots.READ_CHUNK", 8)
    path = tmp_path / "f.md"
    path.write_bytes(data)
    got = gantry.roots.read_utf8_bytes_confined(directory_roots([tmp_path]), path, key="x", limit=100)
    assert got == (None, Unread("not_utf8", caught.value.start))


def test_a_character_across_a_slice_cut_is_read(tmp_path, monkeypatch):
    monkeypatch.setattr("gantry.roots.READ_CHUNK", 8)
    data = "abcdef\U0001d4c1ghij\u4e00k\u00e9".encode()
    for shift in range(8):
        path = tmp_path / f"f{shift}.md"
        path.write_bytes(b"x" * shift + data)
        got = gantry.roots.read_utf8_bytes_confined(directory_roots([tmp_path]), path, key="x", limit=100)
        assert got == (b"x" * shift + data, None), shift


def test_unread_reasons_cover_every_kind():
    """Every Unread kind has its sentence in the one table every reader formats."""
    import typing

    from gantry.roots import UNREAD_REASONS

    kinds = typing.get_args(typing.get_type_hints(Unread)["kind"])
    assert "too_large" in kinds
    assert sorted(UNREAD_REASONS) == sorted(kinds)
    assert UNREAD_REASONS["too_large"].format(label="the results file", detail=64) == (
        "the results file is larger than 64 bytes")


@pytest.mark.parametrize("stated", [0, 5, 10, 11, 40], ids=["empty", "shrunk", "same", "grown-by-one", "grown"])
def test_a_stale_size_reads_the_file_as_it_is(tmp_path, stated):
    """#241: `size` is the stat's, taken before the open; a file that grew or shrank since
    is still read as it is, and one grown past `limit` reads one byte past it."""
    path = tmp_path / "r.xml"
    path.write_bytes(b"0123456789")
    roots = directory_roots([tmp_path])
    assert read_bytes_confined(roots, path, key="r", limit=20, size=stated) == b"0123456789"
    path.write_bytes(b"x" * 30)
    assert read_bytes_confined(roots, path, key="r", limit=20, size=stated) == b"x" * 21


def test_unread_reasons_live_in_roots():
    """#241 edge 7: the table and its one formatter sit beside the read they word;
    the requirements reader imports them, and the sentences are unchanged."""
    import gantry.requirements

    assert gantry.roots.UNREAD_REASONS == {
        "missing": "{label} does not exist",
        "error": "cannot read {label}: {detail}",
        "not_file": "{label} is not a file",
        "not_utf8": "{label} is not valid UTF-8 at byte {detail}",
        "too_large": "{label} is larger than {detail} bytes",
    }
    assert "UNREAD_REASONS" not in vars(gantry.requirements)
    assert gantry.requirements.read_utf8 is gantry.roots.read_utf8


def test_error_reason_has_one_home():
    assert gantry.config.error_reason is gantry.roots.error_reason


def test_outside_lists_by_key_and_skips_package(tmp_path):
    copy = copy_samples(tmp_path)
    roots = directory_roots([copy / ".." / "x", tmp_path / "samples-x", copy / "out", copy])
    assert [r.key for r in outside(roots, copy)] == ["x", "samples-x"]
    assert outside(package_roots(), tmp_path) == []
    assert package_roots().roots[0].key == PACKAGE_KEY


def test_directory_roots_writable_is_a_union(tmp_path):
    roots = directory_roots([tmp_path / "a"], writable=[tmp_path / "w"])
    assert [(r.key, r.writable) for r in roots.roots] == [("a", False), ("w", True)]


def test_every_path_key_has_a_root_kind():
    from gantry.config import (
        KEYS,
        LINK_KEYS,
        LIVE_KEYS,
        MACHINE_KEYS,
        REFRESH_KEYS,
        REQUIREMENTS_KEYS,
        SERVE_KEYS,
        SITE_KEYS,
        Key,
        missing_root_kinds,
    )

    assert missing_root_kinds(KEYS, SITE_KEYS, REQUIREMENTS_KEYS, REFRESH_KEYS, MACHINE_KEYS, LIVE_KEYS,
                              SERVE_KEYS, LINK_KEYS) == []
    planted = Key("x", "path", False, None, "#0", "`x`")
    assert missing_root_kinds(KEYS, (planted,)) == ["x"]
    planted = Key("y", "path_or_false", False, None, "#0", "`y`")
    assert missing_root_kinds((planted,), SITE_KEYS) == ["y"]
    planted = Key("z", "path_or_paths", False, None, "#0", "`z`")
    assert missing_root_kinds((planted,), SITE_KEYS) == ["z"]
    from gantry.config import PATH_KINDS

    assert PATH_KINDS == ("path", "path_or_false", "path_or_paths")
    for key in (*KEYS, *SITE_KEYS, *REFRESH_KEYS, *MACHINE_KEYS, *LIVE_KEYS, *SERVE_KEYS, *LINK_KEYS):
        if key.kind in PATH_KINDS:
            assert key.root in ("file", "directory"), key.name


# Each key registry in gantry.config, and how a root made from one of its keys is named.
PATH_KEY_TABLES = {"KEYS": "", "SITE_KEYS": "site.s.", "REQUIREMENTS_KEYS": "requirements.",
                   "REFRESH_KEYS": "refresh.", "MACHINE_KEYS": "machine.s.", "LIVE_KEYS": "live.",
                   "SERVE_KEYS": "serve.", "LOOK_BACK_KEYS": "look_back.", "LINK_KEYS": "link."}


def _every_path_key(folder):
    """({dotted name: root kind}, roots): config_roots of a config that sets every path key.

    The config is synthetic, not TOML, so a key patched into a registry needs no
    loader field. A key that holds a list gets one path, so its root has its own name.
    """
    from gantry.config import PATH_KINDS
    from gantry.sites import config_roots

    wanted, tables = {}, {}
    for table, dotted in PATH_KEY_TABLES.items():
        values = tables[table] = SimpleNamespace()
        for key in getattr(gantry.config, table):
            is_path = key.kind in PATH_KINDS
            setattr(values, key.name, folder / (dotted + key.name) if is_path else None)
            if is_path:
                wanted[dotted + key.name] = key.root
    config = tables["KEYS"]
    config.path = folder / "gantry.toml"
    config.devagent_config.write_bytes(b'[project.s]\ndevdoc_dir = "planning"\n')
    config.sites = {"s": tables["SITE_KEYS"]}
    config.requirements, config.refresh = tables["REQUIREMENTS_KEYS"], tables["REFRESH_KEYS"]
    config.machines, config.live = {"s": tables["MACHINE_KEYS"]}, tables["LIVE_KEYS"]
    config.serve = tables["SERVE_KEYS"]
    return wanted, config_roots(config)


def _rootless(folder):
    """The path keys that hold a value and got no root of their kind."""
    wanted, roots = _every_path_key(folder)
    made = {(r.key, r.kind) for r in roots.roots}
    return [name for name, kind in wanted.items() if (name, kind) not in made]


@pytest.mark.verifies("gantry:SR-3")
def test_every_path_key_with_a_value_becomes_a_root(tmp_path):
    """A path key with no root is refused at every access (#123)."""
    wanted, _ = _every_path_key(tmp_path)
    assert {"output_dir", "site.s.history", "refresh.dir"} <= set(wanted)
    assert _rootless(tmp_path) == []


def test_a_path_key_in_an_unwalked_table_is_named(tmp_path, monkeypatch):
    """The tripwire bites. `[requirements]` is the table `config_roots` does not walk
    today: once it is walked, plant the key in another one."""
    planted = gantry.config.Key("planted", "path", False, None, "#0", "`planted`", "file")
    monkeypatch.setattr(gantry.config, "REQUIREMENTS_KEYS", (*gantry.config.REQUIREMENTS_KEYS, planted))
    assert _rootless(tmp_path) == ["requirements.planted"]


def test_every_key_registry_is_in_the_path_key_tables():
    """A new table's registry joins PATH_KEY_TABLES, or the tripwire above misses it."""
    found = {name for name, value in vars(gantry.config).items()
             if isinstance(value, tuple) and value and all(isinstance(v, gantry.config.Key) for v in value)}
    assert found == set(PATH_KEY_TABLES)


def test_input_roots_are_flagged_where_they_are_built(tmp_path):
    _, roots = _every_path_key(tmp_path)
    assert {r.key for r in roots.roots if r.is_input} == {
        gantry.roots.CONFIG_KEY, "devagent_config", "site.s.history", "devdoc_dir", PACKAGE_KEY}
    unresolvable = gantry.roots.bootstrap_roots("bad\0name")
    assert [r.is_input for r in unresolvable.roots] == [True]


def _with_verification(tmp_path, tail):
    from helpers_config import write_site_tree

    return write_site_tree(tmp_path / "inst", {"harbor": hp.source(b"- [ ] A\n", hp.node("A"))}, tail=tail)


def test_verification_paths_are_file_roots(tmp_path):
    """Each `verification` path is a read-only file root keyed by its D2 label (#71)."""
    results = tmp_path / "results"
    results.mkdir()
    (results / "a.xml").write_bytes(b"<testsuites/>\n")
    (results / "sibling.xml").write_bytes(b"x\n")
    config = _with_verification(tmp_path, (
        f"\n[site.harbor]\nverification = [{literal(results / 'a.xml')}, {literal(results / 'missing.xml')}]\n"
        f"[site.orchard]\nverification = {literal(results / 'b.xml')}\n"))
    roots = roots_of(config)
    found = {r.key: (r.kind, r.writable) for r in roots.roots if ".verification" in r.key}
    assert found == {
        "site.harbor.verification[1]": ("file", False),
        "site.harbor.verification[2]": ("file", False),
        "site.orchard.verification": ("file", False),
    }
    assert read_bytes_confined(roots, results / "a.xml", key="x") == b"<testsuites/>\n"
    with pytest.raises(OutsideRoots):
        read_bytes_confined(roots, results / "sibling.xml", key="x")


def test_machine_file_is_a_read_only_file_root(tmp_path):
    """A machine's `file` admits that one file and nothing beside it (#278)."""
    from helpers_config import write_config

    (tmp_path / "live").mkdir()
    for name in ("gannet.json", "sibling.json"):
        (tmp_path / "live" / name).write_bytes(b"{}\n")
    config = write_config(tmp_path, tail='\n[machine.gannet]\nfile = "live/gannet.json"\n')
    (tmp_path / "devagent.toml").write_bytes(b"[project.s]\n")
    roots = roots_of(config)
    assert [(r.kind, r.writable, r.is_input) for r in roots.roots if r.key == "machine.gannet.file"] == [
        ("file", False, False)]
    assert read_bytes_confined(roots, tmp_path / "live" / "gannet.json", key="x") == b"{}\n"
    with pytest.raises(OutsideRoots):
        read_bytes_confined(roots, tmp_path / "live" / "sibling.json", key="x")


def test_output_dir_may_hold_a_results_file(tmp_path):
    """A results file is not an input root for the containment rule, like `requirements`."""
    config = _with_verification(tmp_path, '\n[site.harbor]\nverification = "out/results.xml"\n')
    roots = roots_of(config)
    assert any(r.key == "site.harbor.verification" for r in roots.roots)


# --- Task 4: config_roots and the confined site list ----------------------------------


def roots_of(config_path):
    from gantry.config import load_config
    from gantry.sites import config_roots

    return config_roots(load_config(config_path))


@pytest.mark.verifies("gantry:SR-3")
def test_sample_roots_lie_inside_the_sample_directory():
    from gantry.config import load_config
    from gantry.sites import config_roots
    from helpers_config import sample_projects
    from test_samples import GANTRY_SAMPLE

    config = load_config(GANTRY_SAMPLE)
    roots = config_roots(config)
    assert outside(roots, sample_dir()) == []
    found = {(r.key, r.site) for r in roots.roots}
    assert {("devdoc_dir", n) for n in sample_projects()} <= found
    assert {("--config", None), ("devagent_config", None), ("output_dir", None), ("portfolio_file", None),
            ("site.lighthouse.requirements", None)} <= found
    from sample_roles import HISTORY_RECENT, HISTORY_STALE, HISTORY_YOUNG, RESULTS_NOT_READ, RESULTS_READ

    assert {(f"site.{RESULTS_READ}.verification[1]", None), (f"site.{RESULTS_READ}.verification[2]", None),
            (f"site.{RESULTS_NOT_READ}.verification", None), (f"site.{RESULTS_NOT_READ}.requirements", None)} <= found

    # The history keys come from the loaded config, the field that names them (#43).
    history = {f"site.{n}.history" for n, o in config.sites.items() if o.history is not None}
    assert {(k, None) for k in history} <= found
    assert history == {f"site.{s}.history" for s in (HISTORY_RECENT, HISTORY_STALE, HISTORY_YOUNG)}
    assert [r.key for r in roots.roots if r.writable] == ["output_dir"]


def _out_output_dir(copy, elsewhere):
    replace_bytes(copy / "gantry.sample.toml", 'output_dir = "out"', f"output_dir = {literal(elsewhere)}")


def _out_requirements(copy, elsewhere):
    replace_bytes(copy / "gantry.sample.toml", 'requirements = "lighthouse/requirements.md"',
                  'requirements = "../../x"')


def _out_devdoc_dir(copy, elsewhere):
    replace_bytes(copy / "devagent" / "config.toml", 'devdoc_dir = "../harbor"',
                  f"devdoc_dir = {literal(elsewhere)}")


def _link_out(make):
    def move(copy, elsewhere):
        import shutil

        shutil.copytree(copy / "harbor", elsewhere / "harbor")
        shutil.rmtree(copy / "harbor")
        make(elsewhere / "harbor", copy / "harbor")
    return move


OUT_CASES = {
    "output_dir": (_out_output_dir, [("output_dir", None)]),
    "requirements": (_out_requirements, [("site.lighthouse.requirements", None)]),
    "devdoc_dir": (_out_devdoc_dir, [("devdoc_dir", "harbor")]),
    "linked site": (_link_out(lambda t, l: symlink(t, l, directory=True)), [("devdoc_dir", "harbor")]),
    "junction site": (_link_out(junction), [("devdoc_dir", "harbor")]),
}


@pytest.mark.parametrize("case", list(OUT_CASES))
def test_outside_names_the_root_changed(tmp_path, case):
    copy = copy_samples(tmp_path)
    assert outside(roots_of(copy / "gantry.sample.toml"), copy) == []
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    move, expected = OUT_CASES[case]
    move(copy, elsewhere)
    assert [(r.key, r.site) for r in outside(roots_of(copy / "gantry.sample.toml"), copy)] == expected


@pytest.mark.verifies("gantry:SR-3")
def test_writable_root_may_not_contain_an_input(tmp_path):
    from gantry.config import ConfigError

    copy = copy_samples(tmp_path)
    config = copy / "gantry.sample.toml"
    replace_bytes(config, 'output_dir = "out"', f"output_dir = {literal(copy)}")
    with pytest.raises(ConfigError) as e:
        roots_of(config)
    text = str(e.value)
    assert "'output_dir'" in text and "contains" in text
    assert "devdoc_dir of site harbor" in text and "the config file itself" in text
    assert "key 'devagent_config'" in text
    replace_bytes(config, f"output_dir = {literal(copy)}", f"output_dir = {literal(copy / 'harbor')}")
    with pytest.raises(ConfigError) as e:
        roots_of(config)
    assert "'output_dir' equals devdoc_dir of site harbor" in str(e.value)
    replace_bytes(config, f"output_dir = {literal(copy / 'harbor')}", 'output_dir = "out"')
    assert roots_of(config)


def _with_history(tmp_path, history):
    """A site tree whose harbor site sets `history` to the given path (#28)."""
    from helpers_config import write_site_tree

    return write_site_tree(tmp_path / "inst", {"harbor": hp.source(b"- [ ] A\n", hp.node("A"))},
                           tail=f"\n[site.harbor]\nhistory = {literal(history)}\n")


def test_history_root_is_a_directory_root(tmp_path):
    history = tmp_path / "hist"
    (history / "deep").mkdir(parents=True)
    (history / "deep" / "WBS.md").write_bytes(b"x\n")
    roots = roots_of(_with_history(tmp_path, history))
    found = [r for r in roots.roots if r.key == "site.harbor.history"]
    assert [(r.kind, r.writable) for r in found] == [("directory", False)]
    assert read_bytes_confined(roots, history / "deep" / "WBS.md", key="x") == b"x\n"


@needs_windows
@pytest.mark.verifies("gantry:SR-3")
@pytest.mark.parametrize("prefixed_root", [True, False], ids=["prefixed-root", "prefixed-path"])
def test_a_prefixed_history_root_is_read_by_its_plain_path(tmp_path, prefixed_root):
    """#123: one place, whichever of the root and the path is written with the prefix."""
    history = os.path.join(os.path.realpath(tmp_path), "hist")
    os.mkdir(history)
    Path(history, "WBS.md").write_bytes(b"x\n")
    root, path = (LONG + history, history) if prefixed_root else (history, LONG + history)
    roots = roots_of(_with_history(tmp_path, root))
    found = [str(r.path) for r in roots.roots if r.key == "site.harbor.history"]
    assert [f.startswith(LONG) for f in found] == [prefixed_root]
    assert read_bytes_confined(roots, os.path.join(path, "WBS.md"), key="x") == b"x\n"


def test_writable_root_may_not_contain_a_history_root(tmp_path):
    from gantry.config import ConfigError

    history = tmp_path / "hist"
    history.mkdir()
    config = _with_history(tmp_path, history)
    for output in (history, tmp_path):
        replace_bytes(config, 'output_dir = "out"', f"output_dir = {literal(output)}")
        with pytest.raises(ConfigError) as e:
            roots_of(config)
        text = str(e.value)
        assert "key 'output_dir'" in text and "key 'site.harbor.history'" in text, text
        replace_bytes(config, f"output_dir = {literal(output)}", 'output_dir = "out"')
    assert roots_of(config)


def test_writable_root_containment_exits_1_at_the_cli(tmp_path):
    from helpers_config import run_main

    copy = copy_samples(tmp_path)
    replace_bytes(copy / "gantry.sample.toml", 'output_dir = "out"', 'output_dir = "."')
    code, out, err = run_main("--config", str(copy / "gantry.sample.toml"))
    assert code == 1 and out == ""
    assert "'output_dir' contains" in err


def test_estimates_naming_a_folder_admits_nothing_under_it(tmp_path):
    copy = copy_samples(tmp_path)
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "x.md").write_bytes(b"x")
    config = copy / "gantry.sample.toml"
    add_site_key(config, "harbor", f"estimates = {literal(folder)}\n")
    roots = roots_of(config)
    with pytest.raises(OutsideRoots):
        read_bytes_confined(roots, folder / "x.md", key="estimates file", site="harbor")


def test_nul_devdoc_dir_adds_no_root_and_is_a_problem(tmp_path):
    from gantry.config import load_config
    from gantry.sites import config_roots, load_sites
    from helpers_config import write_config

    p = write_config(tmp_path)
    (tmp_path / "plans").mkdir()
    (tmp_path / "plans" / "WBS.md").write_bytes(b"x\n")
    (tmp_path / "devagent.toml").write_bytes(
        b'[project.nul]\ndevdoc_dir = "a\\u0000b"\n[project.good]\ndevdoc_dir = "plans"\n')
    config = load_config(p)
    assert [r.site for r in config_roots(config).roots if r.key == "devdoc_dir"] == ["good"]
    sites, _ = load_sites(config)
    assert sites[0].problem.startswith("cannot check the planning directory: ")
    assert sites[1].problem is None


@pytest.mark.verifies("gantry:SR-3")
def test_bootstrap_reads_only_what_each_step_names(tmp_path):
    from gantry.config import load_config
    from gantry.roots import bootstrap_roots, with_file
    from gantry.sites import config_roots

    copy = copy_samples(tmp_path)
    path = copy / "gantry.sample.toml"
    roots = bootstrap_roots(path)
    assert read_bytes_confined(roots, path, key="--config")
    devagent = copy / "devagent" / "config.toml"
    with pytest.raises(OutsideRoots):
        read_bytes_confined(roots, devagent, key="devagent_config")
    roots = with_file(roots, devagent, key="devagent_config")
    assert read_bytes_confined(roots, devagent, key="devagent_config")
    with pytest.raises(OutsideRoots):
        read_bytes_confined(roots, copy / "harbor" / "WBS.md", key="WBS.md", site="harbor")
    roots = config_roots(load_config(path))
    assert read_bytes_confined(roots, copy / "harbor" / "WBS.md", key="WBS.md", site="harbor")


# --- Task 5: the stamp, the build and the CLI ------------------------------------------


def test_missing_output_dir_and_parents_are_created(tmp_path):
    from helpers_config import run_main

    copy = copy_samples(tmp_path)
    replace_bytes(copy / "gantry.sample.toml", 'output_dir = "out"', 'output_dir = "deep/out"')
    code, _, err = run_main("--config", str(copy / "gantry.sample.toml"), "--site", "harbor")
    assert code == 0, err
    assert (copy / "deep" / "out" / "sites" / "harbor.html").is_file()


def test_copy_named_samples_outside_the_checkout_is_not_sample_mode(tmp_path):
    from datetime import datetime, timezone

    from gantry.config import load_config
    from gantry.stamp import sample_mode, stamp_text

    copy = copy_samples(tmp_path)
    assert copy.name == "samples"
    config = load_config(copy / "gantry.sample.toml")
    assert sample_mode(config) is False
    written = datetime(2026, 1, 12, 9, 30, tzinfo=timezone.utc)
    assert stamp_text(config, generated_at=written, now=datetime(2026, 11, 7, 14, 3, tzinfo=timezone.utc)).endswith(
        "UTC; data as of 2026-01-20; devagent data written 2026-01-12 09:30 UTC")


def _stamp_fixtures(tmp_path):
    """{name: config path}: the sample config, a copy, and the copy with a root moved out."""
    from test_samples import GANTRY_SAMPLE

    found = {"sample": GANTRY_SAMPLE}
    for name, move in (("copy", None), ("output_dir", _out_output_dir), ("devdoc_dir", _out_devdoc_dir)):
        copy = copy_samples(tmp_path / name)
        if move is not None:
            elsewhere = tmp_path / name / "elsewhere"
            elsewhere.mkdir()
            move(copy, elsewhere)
        found[name] = copy / "gantry.sample.toml"
    return found


def test_stamp_agrees_with_outside(tmp_path, monkeypatch):
    from datetime import datetime, timezone

    from gantry import stamp
    from gantry.config import load_config
    from gantry.sites import config_roots
    from gantry.stamp import SAMPLE_STAMP

    now = datetime(2026, 11, 7, 14, 3, tzinfo=timezone.utc)
    fixtures = _stamp_fixtures(tmp_path)

    def agree(samples):
        verdicts = {}
        for name, path in fixtures.items():
            config = load_config(path)
            sample = stamp.stamp_text(config, generated_at=now, now=now) == SAMPLE_STAMP.format(
                date=config.as_of.isoformat())
            assert sample == (outside(config_roots(config), samples) == []), name
            verdicts[name] = sample
        return verdicts

    assert agree(sample_dir()) == {"sample": True, "copy": False, "output_dir": False, "devdoc_dir": False}
    # The stamp follows the sample directory it is given: point it at the copy.
    copy = fixtures["copy"].parent
    monkeypatch.setattr(stamp, "sample_dir", lambda: PurePath(copy))
    assert agree(PurePath(copy)) == {"sample": False, "copy": True, "output_dir": False, "devdoc_dir": False}


@pytest.mark.verifies("gantry:SR-3")
def test_build_lists_linked_site_outside_roots(tmp_path):
    from helpers_config import run_main

    copy = copy_samples(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "WBS.md").write_bytes((copy / "harbor" / "WBS.md").read_bytes())
    (copy / "harbor" / "WBS.md").unlink()
    symlink(elsewhere / "WBS.md", copy / "harbor" / "WBS.md")
    code, out, err = run_main("--config", str(copy / "gantry.sample.toml"))
    assert code == 0, err
    assert "site harbor is not built: WBS.md for site harbor is outside the configured roots" in err
    assert "orchard.html" in out and "index.html" in out


@pytest.mark.verifies("gantry:SR-3")
def test_sites_folder_linked_out_fails_site_build(tmp_path):
    from helpers_config import run_main

    copy = copy_samples(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (copy / "out").mkdir()
    link_dir(elsewhere, copy / "out" / "sites")
    code, out, err = run_main("--config", str(copy / "gantry.sample.toml"), "--site", "harbor")
    assert code == 1 and out == ""
    assert "cannot write " in err and "output_dir is outside the configured roots" in err
    assert list(elsewhere.iterdir()) == []


def test_render_error_names_roots_by_key(tmp_path):
    from gantry.build import render_reason
    from gantry.config import load_config
    from gantry.sites import config_roots

    copy = copy_samples(tmp_path)
    config = load_config(copy / "gantry.sample.toml")
    roots = config_roots(config)
    e = ValueError(f"cannot use {config.output_dir} or {config.devagent_config} or {copy / 'harbor' / 'WBS.md'}")
    assert render_reason(e, roots) == (
        "render error: ValueError: cannot use output_dir or the devagent config or devdoc_dir of harbor"
        + ("\\\\" if os.name == "nt" else "/") + "WBS.md")


# --- Task 6: the per-file readers -----------------------------------------------------


def _unreadable_estimates(result, site):
    return [e.message for e in result.inputs[site].data.report if e.kind == "estimates_unreadable"]


def test_estimates_folder_key_is_unreadable_and_page_builds(tmp_path):
    from gantry.build import build_all
    from gantry.config import load_config

    copy = copy_samples(tmp_path)
    folder = tmp_path / "folder"
    folder.mkdir()
    config = copy / "gantry.sample.toml"
    add_site_key(config, "harbor", f"estimates = {literal(folder)}\n")
    result = build_all(load_config(config))
    assert "harbor" in result.pages
    assert len(_unreadable_estimates(result, "harbor")) == 1


def test_estimates_link_out_is_unreadable_and_page_builds(tmp_path):
    from gantry.build import build_all
    from gantry.config import load_config

    copy = copy_samples(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    name = "estimates-2026-01-15-effort-and-model-tiers.md"
    (elsewhere / name).write_bytes((copy / "harbor" / name).read_bytes())
    (copy / "harbor" / name).unlink()
    symlink(elsewhere / name, copy / "harbor" / name)
    result = build_all(load_config(copy / "gantry.sample.toml"))
    assert "harbor" in result.pages
    (message,) = _unreadable_estimates(result, "harbor")
    assert "outside the configured roots" in message


def test_view_refuses_before_reading_a_template(tmp_path, monkeypatch):
    from gantry import render
    from gantry.views import worksite
    import helpers_portfolio as hp

    m = worksite.page_model("alpha", hp.site(hp.node("A", issue="Issue-1")), default_unit_hours=6)
    render.asset.cache_clear()
    try:
        monkeypatch.setattr(render, "package_roots", lambda: directory_roots([tmp_path]))
        with recording() as record:
            with pytest.raises(OutsideRoots) as e:
                worksite.render_model(m)
            opened = [p for event, p in record if event == "open" and "templates" in p]
        assert str(e.value) == "the gantry package is outside the configured roots"
        assert opened == []
    finally:
        monkeypatch.undo()
        render.asset.cache_clear()


def test_mkdir_confined_fails_as_path_mkdir_does(tmp_path):
    """Under a file, the error is Path.mkdir's own, so a --site message keeps its text."""
    (tmp_path / "out").write_bytes(b"x")
    with pytest.raises(OSError) as plain:
        (tmp_path / "out" / "sites").mkdir(parents=True, exist_ok=True)
    roots = directory_roots([tmp_path], writable=[tmp_path])
    with pytest.raises(OSError) as confined:
        mkdir_confined(roots, tmp_path / "out" / "sites", key="output_dir")
    assert (type(confined.value), confined.value.errno, confined.value.strerror) == (
        type(plain.value), plain.value.errno, plain.value.strerror)


def test_write_confined_mode_and_bytes(tree):
    copy, roots, _ = tree
    out = copy / "out"
    mkdir_confined(roots, out / "sites", key="output_dir")
    write_confined(roots, out / "sites" / "harbor.html", b"<p>page</p>", key="output_dir")
    assert (out / "sites" / "harbor.html").read_bytes() == b"<p>page</p>"
    assert [p.name for p in (out / "sites").iterdir()] == ["harbor.html"]
    with open(out / "sites" / "plain.html", "wb") as handle:
        handle.write(b"x")
    if os.name != "nt":
        mode = os.stat(out / "sites" / "harbor.html").st_mode & 0o777
        assert mode == os.stat(out / "sites" / "plain.html").st_mode & 0o777


def test_rmtree_refuses_a_folder_link_and_keeps_its_target(tree):
    copy, roots, _ = tree
    out = copy / "out"
    (out / "gen1").mkdir(parents=True)
    (out / "gen1" / "index.html").write_bytes(b"live")
    link_dir(out / "gen1", out / "current")
    with pytest.raises(OSError):
        rmtree_confined(roots, out / "current", key="output_dir")
    assert (out / "gen1" / "index.html").read_bytes() == b"live"
    rmtree_confined(roots, out / "gen1", key="output_dir")
    assert not (out / "gen1").exists()


def test_remove_replace_and_write_act_on_a_file_link_not_its_target(tree):
    copy, roots, elsewhere = tree
    out = copy / "out"
    out.mkdir()
    (out / "target.txt").write_bytes(b"target")
    for name in ("removed", "replaced", "written"):
        symlink(out / "target.txt", out / name)
    symlink(elsewhere / "keep.txt", out / "away")
    (out / "new.txt").write_bytes(b"new")
    remove_confined(roots, out / "removed", key="output_dir")
    remove_confined(roots, out / "away", key="output_dir")
    replace_confined(roots, out / "new.txt", out / "replaced", key="output_dir")
    write_confined(roots, out / "written", b"page", key="output_dir")
    assert not os.path.lexists(out / "removed")
    assert not os.path.lexists(out / "away")
    assert not is_link(out / "replaced") and (out / "replaced").read_bytes() == b"new"
    assert not is_link(out / "written") and (out / "written").read_bytes() == b"page"
    assert (out / "target.txt").read_bytes() == b"target"
    assert (elsewhere / "keep.txt").read_bytes() == b"keep"

# --- a root's own path (#123) ---------------------------------------------------------


@pytest.mark.verifies("gantry:SR-3")
@pytest.mark.parametrize("what", ["folder", "file", "missing"])
def test_a_file_root_is_never_listed(tmp_path, what):
    path = tmp_path / "notafile"
    if what == "folder":
        path.mkdir()
        (path / "secret.txt").write_bytes(b"x")
    elif what == "file":
        path.write_bytes(b"x")
    roots = add_root(Roots(()), path, key="portfolio_file", kind="file", is_input=False)
    with pytest.raises(OutsideRoots) as e:
        list_confined(roots, path, key="portfolio_file")
    assert e.value.kind == "read"


def test_a_file_root_cannot_be_writable(tmp_path):
    """No write is admitted at a root's own path, and mkdir would make a folder of the file's."""
    with pytest.raises(ValueError, match="a file root cannot be writable"):
        add_root(Roots(()), tmp_path / "f", key="k", kind="file", writable=True, is_input=False)


def test_add_root_must_be_told_whether_the_root_is_an_input(tmp_path):
    """A default would let a new caller make an input that a writable root may hold (#123)."""
    with pytest.raises(TypeError, match="is_input"):
        add_root(Roots(()), tmp_path, key="k", kind="directory")


@pytest.mark.parametrize("file_root_first", [True, False])
def test_a_folder_in_a_directory_root_is_listed_whatever_else_names_it(tmp_path, file_root_first):
    folder = tmp_path / "plan" / "deep"
    folder.mkdir(parents=True)
    (folder / "x.md").write_bytes(b"x")
    adds = [(folder, "estimates", "file"), (tmp_path / "plan", "devdoc_dir", "directory")]
    roots = Roots(())
    for path, key, kind in adds if file_root_first else adds[::-1]:
        roots = add_root(roots, path, key=key, kind=kind, is_input=False)
    assert [e.name for e in list_confined(roots, folder, key="x")] == ["x.md"]
    assert [e.name for e in list_confined(roots, tmp_path / "plan", key="x")] == ["deep"]


def _opened(mode):
    def act(roots, path, other):
        open_confined(roots, path, mode, key="output_dir").close()
    return act


# Every helper that writes, renames or removes the entry `path`; `other` is a file below the root.
ENTRY_ACTS = {
    "write": lambda roots, path, other: write_confined(roots, path, b"x", key="output_dir"),
    "remove": lambda roots, path, other: remove_confined(roots, path, key="output_dir"),
    "rmtree": lambda roots, path, other: rmtree_confined(roots, path, key="output_dir"),
    "replace-source": lambda roots, path, other: replace_confined(roots, path, other, key="output_dir"),
    "replace-target": lambda roots, path, other: replace_confined(roots, other, path, key="output_dir"),
    **{f"open-{mode}": _opened(mode) for mode in ("w", "wb", "a", "x", "r+")},
}


@pytest.mark.verifies("gantry:SR-3")
@pytest.mark.parametrize("form", ["plain", "trailing-separator", "dotdot"])
@pytest.mark.parametrize("state", ["missing", "present"])
@pytest.mark.parametrize("act", list(ENTRY_ACTS))
def test_no_write_acts_at_a_writable_roots_own_path(tmp_path, state, act, form):
    """The entry of a root's own path lies in the folder above it, outside the root."""
    parent = tmp_path / "parent"
    out = parent / "out"
    parent.mkdir()
    if state == "present":
        out.mkdir()
        (out / "kept.txt").write_bytes(b"kept")
    roots = directory_roots([], writable=[out])
    path = {"plain": str(out), "trailing-separator": str(out) + os.sep,
            "dotdot": os.path.join(str(out), "sub", "..")}[form]
    before = snapshot(parent)
    with pytest.raises(OutsideRoots) as e:
        ENTRY_ACTS[act](roots, path, out / "kept.txt")
    assert e.value.kind == "write"
    assert snapshot(parent) == before


def test_a_link_back_to_the_root_is_not_opened_for_writing(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    link_dir(out, out / "self")
    with pytest.raises(OutsideRoots) as e:
        open_confined(directory_roots([], writable=[out]), out / "self", "w", key="output_dir")
    assert e.value.kind == "write"


def test_a_write_below_the_root_and_mkdir_at_it_still_work(tmp_path):
    out = tmp_path / "deep" / "out"
    roots = directory_roots([], writable=[out])
    mkdir_confined(roots, out, key="output_dir")
    write_confined(roots, out / "x", b"page", key="output_dir")
    assert (out / "x").read_bytes() == b"page"
    with open_confined(roots, out / "x", "w", key="output_dir") as handle:
        handle.write("again")
    assert (out / "x").read_bytes() == b"again"


def test_a_root_inside_a_writable_root_is_written_through_the_outer_one(tmp_path):
    out, inner = tmp_path / "out", tmp_path / "out" / "inner"
    out.mkdir()
    with pytest.raises(OutsideRoots):
        write_confined(directory_roots([out], writable=[inner]), inner, b"x", key="output_dir")
    assert os.listdir(out) == []
    write_confined(directory_roots([], writable=[inner, out]), inner, b"x", key="output_dir")
    assert os.listdir(out) == ["inner"] and inner.read_bytes() == b"x"


def test_portfolio_writes_nothing_so_holds_no_writable_root(tmp_path, capsys):
    from gantry.cli import main

    copy = copy_samples(tmp_path)
    replace_bytes(copy / "gantry.sample.toml", 'output_dir = "out"', 'output_dir = "."')
    code = main(["portfolio", "--config", str(copy / "gantry.sample.toml")])
    err = capsys.readouterr().err
    assert code == 0, err
    assert "output_dir" not in err


# Not "refresh": it names `[refresh] dir`, which the samples copy does not set;
# test_refresh_dir_is_writable_only_for_refresh covers it (#35).
@pytest.mark.parametrize("purpose", ["check", "serve"])
def test_a_purpose_naming_no_writable_key_has_no_writable_root(tmp_path, purpose):
    from gantry.config import load_config
    from gantry.sites import config_roots

    copy = copy_samples(tmp_path)
    replace_bytes(copy / "gantry.sample.toml", 'output_dir = "out"', 'output_dir = "."')
    roots = config_roots(load_config(copy / "gantry.sample.toml"), purpose=purpose)
    assert not [r for r in roots.roots if r.writable]


@pytest.mark.parametrize("purpose", ["build", "check", "refresh", "serve"])
def test_refresh_dir_is_writable_only_for_refresh(tmp_path, purpose):
    from gantry.config import load_config
    from gantry.sites import config_roots

    copy = copy_samples(tmp_path)
    folder = tmp_path / "refresh"
    append_bytes(copy / "gantry.sample.toml", f"\n[refresh]\ndir = {literal(folder)}\n")
    roots = config_roots(load_config(copy / "gantry.sample.toml"), purpose=purpose)
    (root,) = [r for r in roots.roots if r.key == "refresh.dir"]
    assert root.kind == "directory"
    assert os.path.normcase(str(root.path)) == os.path.normcase(os.path.realpath(folder))
    writable = [r.key for r in roots.roots if r.writable]
    assert writable == {"build": ["output_dir"], "refresh": ["refresh.dir"]}.get(purpose, [])


def test_refresh_dir_may_not_hold_an_input_root(tmp_path):
    from gantry.config import ConfigError, load_config
    from gantry.sites import config_roots

    copy = copy_samples(tmp_path)
    append_bytes(copy / "gantry.sample.toml", '\n[refresh]\ndir = "."\n')
    config = load_config(copy / "gantry.sample.toml")
    with pytest.raises(ConfigError) as e:
        config_roots(config, purpose="refresh")
    assert "key 'refresh.dir' contains the config file itself" in str(e.value)
    config_roots(config, purpose="build")  # read-only for a build: no refusal


def test_find_program_ignores_cwd_and_relative_entries(tmp_path, monkeypatch):
    from gantry.roots import find_program

    name = "probe.exe" if WINDOWS else "probe"
    for folder in ("bin", "here"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / name).write_bytes(b"")
        (tmp_path / folder / name).chmod(0o755)
    found = find_program("probe", {"PATH": str(tmp_path / "bin")})
    assert found is not None and os.path.samefile(found, tmp_path / "bin" / name)
    monkeypatch.chdir(tmp_path / "here")
    assert find_program("probe", {"PATH": ""}) is None
    assert find_program("probe", {"PATH": os.pathsep.join(["", ".", "here"])}) is None
    monkeypatch.chdir(tmp_path)
    assert find_program("probe", {"PATH": "bin"}) is None
    with_separator = os.path.join("sub", "probe")
    assert find_program(with_separator, {"PATH": str(tmp_path / "bin")}) == with_separator
    if WINDOWS:
        for empty in ("", os.pathsep):  # set but empty: the default extensions
            found = find_program("probe", {"PATH": str(tmp_path / "bin"), "PATHEXT": empty})
            assert found is not None and os.path.samefile(found, tmp_path / "bin" / name)
    else:
        (tmp_path / "bin" / name).chmod(0o644)
        assert find_program("probe", {"PATH": str(tmp_path / "bin")}) is None


def test_an_unknown_purpose_raises():
    from gantry.config import load_config
    from gantry.sites import config_roots

    with pytest.raises(ValueError):
        config_roots(load_config(sample_dir() / "gantry.sample.toml"), purpose="nope")


def test_output_dir_argument_replaces_the_key_root(tmp_path):
    # `gantry build --output-dir` replaces Config.output_dir once (#35); the
    # roots follow the replaced config, and config_roots takes no output_dir=.
    from dataclasses import replace

    from gantry.config import load_config
    from gantry.sites import config_roots

    copy = copy_samples(tmp_path)
    other = tmp_path / "other"
    config = replace(load_config(copy / "gantry.sample.toml"), output_dir=PurePath(os.path.abspath(other)))
    with pytest.raises(TypeError):
        config_roots(config, output_dir=other)
    roots = config_roots(config)
    (writable,) = [r for r in roots.roots if r.writable]
    assert writable.key == "output_dir"
    assert os.path.normcase(str(writable.path)) == os.path.normcase(os.path.realpath(other))


def test_an_unresolvable_path_key_is_a_config_error_naming_it(tmp_path):
    from helpers_config import run_main

    copy = copy_samples(tmp_path)
    replace_bytes(copy / "gantry.sample.toml", 'output_dir = "out"', 'output_dir = "a\\u0000b"')
    code, out, err = run_main("--config", str(copy / "gantry.sample.toml"))
    assert code == 1 and out == ""
    assert f"key 'output_dir' cannot be resolved: {NUL_MESSAGE}" in err


def test_a_configured_estimates_refusal_names_its_site_once(tmp_path):
    from gantry.estimates_file import read_estimates_file

    copy = copy_samples(tmp_path)
    name = "estimates-2026-01-15-effort-and-model-tiers.md"
    read = read_estimates_file(directory_roots([tmp_path / "elsewhere"]), copy / "harbor" / name, "harbor", name,
                               key="site.harbor.estimates")
    (message,) = [e.message for e in read.report if e.kind == "estimates_unreadable"]
    assert "site.harbor.estimates is outside the configured roots" in message
    assert "for site harbor" not in message


def test_a_missing_sample_dir_is_never_sample_mode(tmp_path, monkeypatch):
    from gantry import stamp
    from gantry.config import load_config

    monkeypatch.setattr(stamp, "sample_dir", lambda: tmp_path / "missing")
    assert stamp.sample_mode(load_config(sample_dir() / "gantry.sample.toml")) is False


# --- history refusals at the last_state_change level (#43) ----------------------------

_AS_OF = date(2026, 1, 20)
_WBS = "# Plan\n- [ ] Epic\n  - [ ] A {issue: Issue-1}\n"
_WBS_SOURCE = hp.source(_WBS.encode(), hp.node("Epic", hp.node("A", issue="Issue-1")), start=2)


def _history_site(tmp_path, wbs=_WBS_SOURCE):
    """(config, roots, the harbor site, its history repository): one commit of WBS.md."""
    from helpers_history import commit, make_repo, site_config

    repo = make_repo(tmp_path / "history")
    commit(repo, "WBS.md", _WBS, "2026-01-05")
    config, roots, sites = site_config(tmp_path / "inst", {"harbor": wbs}, history={"harbor": repo})
    return config, roots, sites["harbor"], repo


def test_history_directory_outside_the_roots_is_no_data_and_no_git_call(tmp_path, monkeypatch, git_ready):
    from gantry import wbs_history
    from gantry.roots import Roots
    from helpers_history import spy_git

    config, full, site, _ = _history_site(tmp_path)
    roots = Roots(tuple(r for r in full.roots if r.key != "site.harbor.history"))
    assert len(roots.roots) == len(full.roots) - 1
    calls = spy_git(monkeypatch)
    got = wbs_history.last_state_change(roots, site, config, _AS_OF, 4, wbs_history.HistoryCache())
    assert got.no_data.text == "no data: history directory is outside the configured roots"
    assert got.repo is got.no_data
    assert (got.date, got.history_start, got.commits_read, got.uncommitted) == (None, False, 0, None)
    assert got.uncommitted_reason == got.no_data.text
    assert calls == []
    # Control: the full roots reach git and find the repository.
    got = wbs_history.last_state_change(full, site, config, _AS_OF, 4, wbs_history.HistoryCache())
    assert got.no_data is None and isinstance(got.repo, wbs_history.Repo), got
    assert calls


def test_wbs_link_out_of_every_root_is_not_checked_and_never_reaches_git(tmp_path, monkeypatch, git_ready):
    from gantry import wbs_history
    from helpers_history import spy_git

    config, roots, site, _ = _history_site(tmp_path, wbs=None)
    link = Path(site.planning_dir) / "WBS.md"
    target = tmp_path / "elsewhere" / "WBS.md"
    target.parent.mkdir()
    target.write_bytes(_WBS.encode())
    symlink(target, link)
    calls = spy_git(monkeypatch)
    got = wbs_history.last_state_change(roots, site, config, _AS_OF, 4, wbs_history.HistoryCache())
    assert got.no_data is None, got
    assert got.uncommitted is None
    assert got.uncommitted_reason == "no data: WBS.md for site harbor is outside the configured roots"
    assert [c for c in calls if c[0][0] == "hash-object"] == []
    forms = {os.path.normcase(str(p)) for p in (link, target, os.path.realpath(target))}
    seen = [os.path.normcase(str(a)) for args, cwd, _ in calls for a in (*args, cwd)]
    assert [s for s in seen if any(f in s for f in forms)] == []
    # Control: a regular file with the committed bytes is hashed, once, and is committed.
    os.remove(link)
    link.write_bytes(_WBS.encode())
    calls.clear()
    got = wbs_history.last_state_change(roots, site, config, _AS_OF, 4, wbs_history.HistoryCache())
    assert len([c for c in calls if c[0][0] == "hash-object"]) == 1
    assert got.uncommitted is False, got


def test_history_naming_the_gantry_root_is_own_repository(tmp_path, monkeypatch, git_ready):
    from gantry import wbs_history
    from helpers_history import site_config, spy_git

    config, roots, sites = site_config(tmp_path / "inst", {"harbor": _WBS_SOURCE},
                                       history={"harbor": Path(str(gantry_root()))})
    calls = spy_git(monkeypatch)
    got = wbs_history.last_state_change(roots, sites["harbor"], config, _AS_OF, 4, wbs_history.HistoryCache())
    assert got.no_data.text == "no data: history would come from Gantry's own repository"
    assert calls == []


def test_resolved_for_comparison(tmp_path):
    """For comparison only: links and missing folders resolve, and nothing is opened or admitted (#279)."""
    target = tmp_path / "target"
    target.mkdir()
    link_dir(target, tmp_path / "link")
    assert resolved_for_comparison(tmp_path / "link") == resolved_for_comparison(target)
    absent = resolved_for_comparison(target / "absent" / "below")
    assert absent == resolved_for_comparison(target) / "absent" / "below"
    for unusable in ("target", "", str(target) + "\0x"):
        assert resolved_for_comparison(unusable) is None, unusable


@needs_windows
def test_resolved_for_comparison_is_equal_in_any_spelling(tmp_path):
    folder = tmp_path / "Harbor"
    folder.mkdir()
    plain = str(folder)
    spellings = {resolved_for_comparison(text) for text in (plain, plain.upper(), plain.lower(), LONG + plain)}
    assert len(spellings) == 1  # equal, and one key in a table
