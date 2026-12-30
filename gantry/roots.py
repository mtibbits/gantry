"""The one module that touches the file system: every read, listing, stat,
write, rename, mkdir and delete Gantry makes goes through here (#59).

A run has a set of roots, a `Roots` value built from its config: each root
is a resolved file or folder the config names (or reaches through the
devagent config), plus the package directory. Each function takes the run's
`Roots` first and a path second, resolves the path at the moment of use
(links and junctions followed, `..` collapsed), refuses it unless the result
lies under a root (for a write, a writable one), and then acts on the
resolved path it checked, never on the path as given. A file root is never
listed and never writable. A write, rename or removal must act strictly below
some writable root, because a root's own entry lies in the folder above it;
only `mkdir_confined` accepts the root itself, to make it (#123). A root inside
a writable root is an ordinary path of the outer one. A refusal raises
`OutsideRoots`, whose message names the config key or file kind (and the site)
and never an absolute path. There is no module state, and every value handed
out that carries a path is a `PurePath`.

This module imports only the standard library. Under gantry/, roots come
only from `bootstrap_roots`, `with_file`, `add_root`, `config_roots` (in
gantry/sites.py, which builds through `add_root`) and `package_roots`;
`directory_roots` is for tests and tools. docs/config.md, "Where a build may
read and write", states the rules.
"""

import os
import shutil
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Literal

CONFIG_KEY = "--config"
PACKAGE_KEY = "the gantry package"
NUL_MESSAGE = "embedded null character"  # what open() itself says
KINDS = ("file", "directory", "package")


# --- values ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Root:
    """One root: `path` resolved (links followed, `..` collapsed), `given` as configured."""

    path: PurePath
    given: PurePath
    key: str
    kind: str  # one of KINDS
    writable: bool
    site: str | None = None
    # Set where the root is built: an input that no writable root may equal or contain (#123).
    is_input: bool = False


@dataclass(frozen=True)
class Roots:
    """A run's roots, in the order they were added. Which are writable is
    the single record of the run's purpose (build, refresh or serve)."""

    roots: tuple[Root, ...]


@dataclass(frozen=True)
class Entry:
    """One `list_confined` entry: plain values, never an os.DirEntry.

    For a link, `is_dir` and `is_file` describe its target only when the
    target lies inside the roots; for a link out of them both are false and
    `leaves_roots` is true (no gantry/ caller reads it yet but estimates
    discovery).
    """

    name: str
    is_dir: bool
    is_file: bool
    is_link: bool
    leaves_roots: bool
    # The entry's own lstat mtime in nanoseconds, from the listing's data; None for a link. It is
    # left out of equality: the listing differential compares kinds only (#202 reads it to tell a
    # STUCK marker changed after the portfolio JSON was written).
    mtime_ns: int | None = field(default=None, compare=False)


class OutsideRoots(Exception):
    """A path outside the run's roots. `kind` is the access refused, "read"
    or "write", not the root's kind. Not an OSError."""

    def __init__(self, key, kind, site=None):
        self.key, self.kind, self.site = key, kind, site
        super().__init__(f"{_subject(key, site)} is outside the configured roots")


class LinkRefused(OutsideRoots):
    """A link refused by `follow_links=False` (gantry/devagent_records.py)."""

    def __init__(self, key, kind="read", site=None):
        super().__init__(key, kind, site)
        self.args = (f"{_subject(key, site)} is a link",)


def _subject(key, site):
    return key if site is None else f"{key} for site {site}"


# --- resolution -----------------------------------------------------------------------


def _text(path) -> str:
    """The path's text; an embedded NUL raises ValueError before anything else."""
    text = os.fspath(path)
    if "\x00" in text:
        raise ValueError(NUL_MESSAGE)
    return text


def _comparable(text) -> str:
    """The form every comparison here uses, of a resolved or normalised path (#123).

    On Windows a path written with the long-path prefix, on a drive or on a
    network share, compares as the path without it. It is normalised again once
    the prefix is gone, because `..` is a plain name to Windows under the prefix.
    Any other form with that prefix (a volume GUID, for example) is only
    case-normalised, so it compares with its own spelling alone. This text is
    never opened: the path handed to the operating system keeps its prefix.

    One limit: Windows drops the dots and spaces that end a plain name, but not
    those of a prefixed one, and this function trims neither. Pass no name that
    ends in one.
    """
    text = os.path.normcase(text)
    sep = os.path.sep
    prefix = sep * 2 + "?" + sep
    # Elsewhere a backslash is a letter of a name, and "//?/" an ordinary path.
    if sep != "\\" or not text.startswith(prefix):
        return text
    rest = text[len(prefix):]
    share = "unc" + sep
    if rest.startswith(share):
        server = rest[len(share):]
        # A server named "?" or "." would turn into another device form.
        if server[:1] not in ("", "?", ".", sep):
            return os.path.normpath(sep * 2 + server)
    elif "a" <= rest[:1] <= "z" and rest[1:3] == ":" + sep:
        return os.path.normpath(rest)
    return text


def _canon(text) -> str:
    return _comparable(os.path.realpath(text))


def _within(inner: str, outer: str) -> bool:
    """Whether `inner` is `outer` or under it, both in `_comparable` form."""
    try:
        return os.path.commonpath([outer, inner]) == outer
    except ValueError:
        # Another drive, or one path relative: never inside.
        return False


def _admits(root: Root, canon: str) -> bool:
    mine = _comparable(str(root.path))
    return canon == mine if root.kind == "file" else _within(canon, mine)


def _admits_entry(root: Root, canon: str) -> bool:
    """`_admits` without the root's own path: the rule for every write."""
    return _admits(root, canon) and canon != _comparable(str(root.path))


def _admits_listing(root: Root, canon: str) -> bool:
    return root.kind != "file" and _admits(root, canon)


def _admitting(roots, path, write, admits=None):
    """The first root (for a write, the first writable one) that `admits` the
    resolved `path`, or None. By default a write is admitted only below a root."""
    if admits is None:
        admits = _admits_entry if write else _admits
    canon = _comparable(path)
    for root in roots.roots:
        if (root.writable or not write) and admits(root, canon):
            return root
    return None


def _check(roots, path, *, key, site, write=False, admits=None):
    """The resolved path text, or raise OutsideRoots."""
    resolved = os.path.realpath(_text(path))
    root = _admitting(roots, resolved, write, admits)
    if root is None:
        raise OutsideRoots(key, "write" if write else "read", site)
    return resolved


def _check_entry(roots, path, *, key, site):
    """The resolved folder joined with the path's last part, unresolved, below
    a writable root, or raise OutsideRoots. A write, rename or removal then
    acts on a link at `path` itself, as os.replace and os.remove do, never on
    what it points at."""
    text = _text(path)
    head, leaf = os.path.split(text)
    if leaf in ("", ".", ".."):
        resolved = os.path.realpath(text)
    else:
        resolved = os.path.join(os.path.realpath(head or os.curdir), leaf)
    if _admitting(roots, resolved, True) is None:
        raise OutsideRoots(key, "write", site)
    return resolved


def _is_link_stat(st) -> bool:
    """A symlink, or a junction (which S_ISLNK misses)."""
    tag = getattr(st, "st_reparse_tag", 0)
    return stat.S_ISLNK(st.st_mode) or tag == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1)


def _is_link(text) -> bool:
    try:
        return _is_link_stat(os.lstat(text))
    except OSError:
        return False


def _refuse_links(roots, path, *, key, site):
    """LinkRefused when a component of `path` that sits inside a root is a link.

    The components are walked as written (`..` not collapsed first), and a
    link counts by where it sits, not where it points: a link whose parent
    folder lies inside a root is refused, even one pointing back at a root. A
    link whose parent lies outside every root is where the path enters a
    root (a link at the root itself moved the root) and is allowed.
    """
    text = _text(path)
    if not os.path.isabs(text):
        text = os.path.join(os.getcwd(), text)
    parts = PurePath(text).parts
    prefix = parts[0]
    for part in parts[1:]:
        parent, prefix = prefix, os.path.join(prefix, part)
        if part == ".." or not _is_link(prefix):
            continue
        if _admitting(roots, os.path.realpath(parent), False) is not None:
            raise LinkRefused(key, "read", site)


# --- building roots -------------------------------------------------------------------


def _resolved_root(given, *, key, kind, writable=False, site=None, is_input=False) -> Root:
    """A root at `given` resolved; ValueError for a NUL or a writable file root,
    OSError from resolution."""
    if kind not in KINDS:
        raise ValueError(f"unknown root kind {kind!r}")
    if writable and kind == "file":
        # Its only path is its own: no write is admitted there (`_admits_entry`), and
        # `mkdir_confined` would make a folder of it.
        raise ValueError("a file root cannot be writable")
    text = _text(given)
    return Root(PurePath(os.path.realpath(text)), PurePath(text), key, kind, writable, site, is_input)


def _file_root(given, *, key) -> Root:
    """A config file's root: read-only, always an input, and built lexically when
    it cannot be resolved, so the read then fails into the reader's own message."""
    try:
        return _resolved_root(given, key=key, kind="file", is_input=True)
    except (OSError, ValueError):
        text = os.fspath(given)
        return Root(PurePath(text), PurePath(text), key, "file", False, is_input=True)


def bootstrap_roots(config_path) -> Roots:
    """The roots before the config is read: the --config file alone."""
    text = os.fspath(config_path)
    if "\x00" not in text:
        text = os.path.abspath(text)
    return Roots((_file_root(text, key=CONFIG_KEY),))


def with_file(roots, path, *, key) -> Roots:
    """`roots` plus a config file's root: one read-only file, always an input."""
    return Roots(roots.roots + (_file_root(path, key=key),))


def add_root(roots, path, *, key, kind, is_input, writable=False, site=None) -> Roots:
    """`roots` plus one root; ValueError for a NUL or a writable file root, OSError
    if it cannot be resolved. `is_input` has no default: a caller that left it out
    would get a root that a writable one may hold."""
    return Roots(roots.roots + (_resolved_root(path, key=key, kind=kind, writable=writable, site=site,
                                               is_input=is_input),))


def directory_roots(paths, *, writable=()) -> Roots:
    """Directory roots from paths, each keyed by its base name (keys may
    collide). Every `writable` path is a root too, and writable. For tests
    and tools only: under gantry/, roots come from the config."""
    canon_writable = {_canon(_text(p)) for p in writable}
    found, seen = [], set()
    for p in [*paths, *writable]:
        text = os.path.abspath(_text(p))
        canon = _canon(text)
        if canon in seen:
            continue
        seen.add(canon)
        found.append(_resolved_root(text, key=PurePath(text).name, kind="directory",
                                    writable=canon in canon_writable))
    return Roots(tuple(found))


def gantry_root() -> PurePath:
    """The resolved folder holding the running gantry package, from this file."""
    return PurePath(os.path.realpath(__file__)).parent.parent


def sample_dir() -> PurePath:
    """samples/ under the gantry root: the demo's only inputs."""
    return gantry_root() / "samples"


def package_root() -> Root:
    path = gantry_root() / "gantry"
    return Root(path, path, PACKAGE_KEY, "package", False, is_input=True)


def package_roots() -> Roots:
    """The package directory alone, read-only: templates and static files."""
    return Roots((package_root(),))


def with_package(roots) -> Roots:
    return Roots(roots.roots + (package_root(),))


def relation(outer: Root, inner: Root) -> str | None:
    """"equals" or "contains" when `outer` is or holds `inner`, else None."""
    a, b = _comparable(str(outer.path)), _comparable(str(inner.path))
    if a == b:
        return "equals"
    return "contains" if _within(b, a) else None


def is_within(inner, outer) -> bool:
    """Whether `inner` is `outer` or under it, compared as given (normalised and
    case-normalised, not resolved): the caller passes resolved paths (#28)."""
    def canon(path):
        return _comparable(os.path.normpath(_text(path)))

    return _within(canon(inner), canon(outer))


def resolved_for_comparison(path) -> PurePath | None:
    """`path` with its links followed, in `_comparable` form, or None for a relative
    path or one that cannot be resolved. Two of them are one folder when they are
    equal. For comparison only: it opens nothing and admits nothing, so a folder
    outside every root may be given (#279)."""
    try:
        text = _text(path)
        return PurePath(_comparable(os.path.realpath(text))) if os.path.isabs(text) else None
    except (OSError, ValueError):
        return None


def program_on_path(name, environ) -> bool:
    """Whether `name` is an executable on `environ`'s PATH, as a child process
    started with that environment would find it (#28; a missing PATH is os.defpath,
    never shutil.which's fallback to os.environ)."""
    return shutil.which(name, path=environ.get("PATH", os.defpath)) is not None


# The extensions a bare program name is tried with on Windows when the
# environment sets no PATHEXT, or an empty one.
DEFAULT_PATHEXT = ".COM;.EXE;.BAT;.CMD"


def find_program(name, environ) -> str | None:
    """The program a child started with `environ` should run for `name`, or None.

    A name holding a path separator is returned as given. Otherwise each
    ABSOLUTE entry of `environ`'s PATH is tried in order (a missing PATH is
    os.defpath; relative and empty entries are skipped), on Windows with each
    PATHEXT extension, and the first existing executable file is returned.
    Never the current folder and never shutil.which, which on Windows searches
    the current folder first: with shell=False, Windows' CreateProcess searches
    the interpreter's folder and the parent's current folder before PATH, so
    a program planted in the scheduler's start-in folder would otherwise run
    (#35).
    """
    if os.sep in name or (os.altsep and os.altsep in name):
        return name
    names = [name]
    if os.name == "nt":
        extensions = ([e for e in environ.get("PATHEXT", "").split(os.pathsep) if e]
                      or DEFAULT_PATHEXT.split(os.pathsep))
        if not any(name.lower().endswith(e.lower()) for e in extensions):
            names = [name + e for e in extensions]
    for entry in environ.get("PATH", os.defpath).split(os.pathsep):
        if not entry or not os.path.isabs(entry):
            continue
        for candidate in names:
            path = os.path.join(entry, candidate)
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
    return None


def outside(roots, base) -> list[Root]:
    """The roots that are not `base` or under it, both sides resolved and
    case-normalised; the package root is never listed."""
    inner = _canon(_text(base))
    return [r for r in roots.roots
            if r.kind != "package" and not _within(_canon(str(r.path)), inner)]


# --- reads ----------------------------------------------------------------------------


def _nofollow(path, flags):
    return os.open(path, flags | getattr(os, "O_NOFOLLOW", 0), 0o666)


def open_confined(roots, path, mode="r", *, key, site=None, follow_links=True, encoding=None):
    """open() on the resolved path, under a root (for w, a, x or +, below a writable one).

    `follow_links=False` refuses a path with a link component below its root
    with LinkRefused, without opening the target (gantry/devagent_records.py). A
    write mode opens the refresh job's lock and log (#35). Text is UTF-8 unless
    `encoding` says otherwise, never the locale's; newlines are still the host's,
    so a caller that needs exact bytes opens in binary.
    """
    if encoding is None and "b" not in mode:
        encoding = "utf-8"
    write = any(c in mode for c in "wax+")
    resolved = _check(roots, path, key=key, site=site, write=write)
    if not follow_links:
        _refuse_links(roots, path, key=key, site=site)
    return open(resolved, mode, encoding=encoding, opener=_nofollow)


READ_CHUNK = 1024 * 1024


def read_bytes_confined(roots, path, *, key, site=None, follow_links=True, limit=None, size=None) -> bytes:
    """The file's bytes; with `limit`, at most `limit + 1` of them, read a chunk at
    a time: enough to tell the file exceeds `limit`, never a `limit`-sized buffer
    for a small file (#71). `size`, the size a stat gave, reads that much (plus the
    one byte that shows growth) in one buffer, so the bytes are never held twice
    (#241); only a file that grew since is read on in chunks."""
    with open_confined(roots, path, "rb", key=key, site=site, follow_links=follow_links) as handle:
        if limit is None:
            return handle.read()
        chunks, held = [], 0
        if size is not None:
            first = handle.read(min(size, limit) + 1)
            if len(first) <= size:
                return first
            chunks, held = [first], len(first)
        while held <= limit:
            chunk = handle.read(min(READ_CHUNK, limit + 1 - held))
            if not chunk:
                break
            chunks.append(chunk)
            held += len(chunk)
        return b"".join(chunks)


BOM = "\N{BYTE ORDER MARK}"


@dataclass(frozen=True)
class Unread:
    """Why read_utf8_confined gave no text."""

    kind: Literal["missing", "error", "not_file", "not_utf8", "too_large"]
    # missing, error: error_reason(e) of the open (or of the refusal);
    # not_file: "not a file"; not_utf8: UnicodeDecodeError.start;
    # too_large: the byte limit the file exceeds (#71).
    detail: str | int


def error_reason(e: Exception) -> str:
    """An OSError's own text, or any other error's message."""
    return getattr(e, "strerror", None) or str(e)


def read_utf8_confined(roots, path, *, key, site=None, limit=None) -> tuple[str, None] | tuple[None, Unread]:
    """The file at `path` under `roots` decoded as strict UTF-8, a leading
    byte-order mark kept; or why not (#128).

    `limit`, a byte count, makes a larger file too_large: refused from its
    size without opening it, or, when the stat fails, after reading one byte
    past the limit, so the bytes held never exceed `limit + 1` (#71). Only the
    results reader passes one; the config and estimates readers pass none and
    never see too_large.

    Anything but a regular file is not_file and is never opened: the OS's
    text for an opened directory differs per platform ("Is a directory" on
    Linux, "Permission denied" on Windows), and an opened FIFO can block. A
    stat that fails is left to the open, so a missing file names the open's
    reason, as the config and estimates readers did. A path under a file is
    missing on every operating system (ENOTDIR on Linux, not found on
    Windows). Each caller turns the Unread into its own sentence.
    """
    data, unread = _read_confined(roots, path, key=key, site=site, limit=limit)
    if unread is not None:
        return None, unread
    try:
        return data.decode("utf-8"), None
    except UnicodeDecodeError as e:
        return None, Unread("not_utf8", e.start)


def _read_confined(roots, path, *, key, site, limit) -> tuple[bytes, None] | tuple[None, Unread]:
    """The stat, limit and open of read_utf8_confined and read_utf8_bytes_confined."""
    size = None
    try:
        st = stat_confined(roots, path, key=key, site=site)
    except (OSError, ValueError, OutsideRoots):
        pass
    else:
        if not stat.S_ISREG(st.st_mode):
            return None, Unread("not_file", "not a file")
        if limit is not None and st.st_size > limit:
            return None, Unread("too_large", limit)
        size = st.st_size
    try:
        if limit is None:
            data = read_bytes_confined(roots, path, key=key, site=site)
        else:
            # The cut bytes of a too-large file are never handed on.
            data = read_bytes_confined(roots, path, key=key, site=site, limit=limit, size=size)
            if len(data) > limit:
                return None, Unread("too_large", limit)
    except (FileNotFoundError, NotADirectoryError) as e:
        return None, Unread("missing", error_reason(e))
    except (OSError, ValueError, OutsideRoots) as e:
        # ValueError: an embedded NUL, or a path too long for Windows.
        return None, Unread("error", error_reason(e))
    return data, None


def _continues(byte) -> bool:
    return byte & 0xC0 == 0x80  # a UTF-8 continuation byte


def _not_utf8_at(data: bytes) -> int | None:
    """Where `data` stops being strict UTF-8, as a whole bytes.decode names it, or None.

    It is checked READ_CHUNK bytes at a time, never decoded whole: each slice ends
    before a byte that does not continue a character, so no character is cut. Past
    three continuation bytes no character can be whole, and the slice takes one more.
    """
    view, start, end = memoryview(data), 0, len(data)
    while start < end:
        cut = min(start + READ_CHUNK, end)
        if cut < end:
            cut = next((cut - k for k in range(4) if not _continues(data[cut - k])), cut + 1)
        try:
            str(view[start:cut], "utf-8")
        except UnicodeDecodeError as e:
            return start + e.start
        start = cut
    return None


def read_utf8_bytes_confined(roots, path, *, key, site=None,
                             limit=None) -> tuple[bytes, None] | tuple[None, Unread]:
    """read_utf8_confined's twin for a reader that wants the bytes (#241): the same
    refusals, and the same offset for not_utf8, but the bytes are checked as UTF-8 a
    slice at a time and handed back undecoded, a byte-order mark kept."""
    data, unread = _read_confined(roots, path, key=key, site=site, limit=limit)
    if unread is not None:
        return None, unread
    at = _not_utf8_at(data)
    if at is not None:
        return None, Unread("not_utf8", at)
    return data, None


# The sentence for each roots.Unread kind, the same for every {label} reader.
UNREAD_REASONS = {
    "missing": "{label} does not exist",
    "error": "cannot read {label}: {detail}",
    "not_file": "{label} is not a file",
    "not_utf8": "{label} is not valid UTF-8 at byte {detail}",
    "too_large": "{label} is larger than {detail} bytes",
}


def _worded(read, label):
    """A confined read's (value, None), or (None, its Unread as {label}'s sentence)."""
    value, unread = read
    if unread is None:
        return value, None
    return None, UNREAD_REASONS[unread.kind].format(label=label, detail=unread.detail)


def read_utf8_bytes(roots, path, label, *, key, site=None, limit=None):
    """read_utf8 for a reader that wants the bytes: (bytes, None) or (None, reason)."""
    return _worded(read_utf8_bytes_confined(roots, path, key=key, site=site, limit=limit), label)


def read_utf8(roots, path, label, *, key, site=None, limit=None):
    """(text, None), or (None, reason) when the file at `path` cannot be read
    under `roots`, is not UTF-8, or is larger than `limit` bytes. `label` names
    the file in the reason ("the requirements file"); `key` names it in a
    refusal. The read is read_utf8_confined's (#128); this adds the sentence
    (#241: beside the read it words)."""
    return _worded(read_utf8_confined(roots, path, key=key, site=site, limit=limit), label)


def exists_confined(roots, path, *, key, site=None) -> bool:
    """Whether the path exists; outside every root it raises, never answers false."""
    resolved = _check(roots, path, key=key, site=site)
    return os.path.exists(resolved)


def stat_confined(roots, path, *, key, site=None) -> os.stat_result:
    resolved = _check(roots, path, key=key, site=site)
    return os.stat(resolved)


def list_confined(roots, path, *, key, site=None) -> list[Entry]:
    """The folder's entries; outside every root it raises, never answers empty.

    Each entry's type comes from the listing's own entry data (#171): on
    Windows that is the directory read itself, reparse tag included, with no
    further system call; on POSIX it is one lstat, as before. So on Windows a
    child that vanishes between the listing and this point is still reported
    as listed, where an lstat would have raised. The listing data decides only
    how an entry is reported: every confined open resolves and checks its own
    path again, so nothing is opened on the listing's word.
    """
    resolved = _check(roots, path, key=key, site=site, admits=_admits_listing)
    with os.scandir(resolved) as it:
        return [_entry(roots, resolved, e.name, e.stat(follow_symlinks=False)) for e in it]


def entry_confined(roots, path, *, key, site=None) -> Entry:
    """One path's entry, as `list_confined` gives it in its folder's listing (#64).

    The folder part is resolved and checked for a read (OutsideRoots otherwise);
    the last part is taken as written and never followed, so a link there is
    reported as a link. A missing path raises FileNotFoundError; a NUL, or an
    empty, `.` or `..` last part, raises ValueError.
    """
    head, leaf = os.path.split(_text(path))
    if leaf in ("", ".", ".."):
        raise ValueError(f"{_subject(key, site)} has no last part to judge as written")
    folder = _check(roots, head or os.curdir, key=key, site=site, admits=_admits_listing)
    return _entry(roots, folder, leaf, os.lstat(os.path.join(folder, leaf)))


def _entry(roots, folder, name, lst) -> Entry:
    """The entry for `name` in resolved `folder`, from its own lstat result `lst`; this
    adds no lstat. A link's target is resolved, and stat'd only when it lies inside the
    roots: out of them it is never stat'd."""
    if not _is_link_stat(lst):
        return Entry(name, stat.S_ISDIR(lst.st_mode), stat.S_ISREG(lst.st_mode), False, False,
                     lst.st_mtime_ns)
    target = os.path.realpath(os.path.join(folder, name))
    if _admitting(roots, target, False) is None:
        return Entry(name, False, False, True, True)
    try:
        st = os.stat(target)
    except OSError:
        return Entry(name, False, False, True, False)  # dangling
    return Entry(name, stat.S_ISDIR(st.st_mode), stat.S_ISREG(st.st_mode), True, False)


def resolve_confined(roots, path, *, key, site=None) -> PurePath:
    """The checked, resolved path, for a path handed to a child process."""
    resolved = _check(roots, path, key=key, site=site)
    return PurePath(resolved)


# --- writes ---------------------------------------------------------------------------


def write_confined(roots, path, data: bytes, *, key, site=None):
    """Write `data` through a temporary file in the same folder and a rename:
    no partial file. The file gets the mode any new file gets; a link at
    `path` is replaced, not followed."""
    resolved = _check_entry(roots, path, key=key, site=site)
    folder = os.path.dirname(resolved)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=f".{PurePath(resolved).stem}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        # mkstemp makes the file 0600; a page gets the mode any new file
        # gets, so a server on the private network can read it.
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(tmp, 0o666 & ~umask)
        os.replace(tmp, resolved)
    except BaseException:
        # fdopen closed the descriptor, on success or failure.
        os.unlink(tmp)
        raise


def replace_confined(roots, src, dst, *, key, site=None):
    """os.replace under a writable root. No Gantry command calls it today."""
    source = _check_entry(roots, src, key=key, site=site)
    target = _check_entry(roots, dst, key=key, site=site)
    os.replace(source, target)


def remove_confined(roots, path, *, key, site=None):
    """os.remove under a writable root. A build removes an earlier live-data.json with it (#290)."""
    resolved = _check_entry(roots, path, key=key, site=site)
    os.remove(resolved)


def mkdir_confined(roots, path, *, key, site=None):
    """Make the folder and its missing parents. The folder must lie under a
    writable root or be one; the root's own missing ancestors (a new
    output_dir's parents) are created too, the one write outside a writable
    root."""
    resolved = _check(roots, path, key=key, site=site, write=True, admits=_admits)
    _makedirs(resolved)


def _makedirs(path):
    """Path.mkdir(parents=True, exist_ok=True)'s algorithm, so a failure raises
    the error it raised (os.makedirs fails on the leaf instead of the parent)."""
    try:
        os.mkdir(path)
    except FileNotFoundError:
        parent = os.path.dirname(path)
        if parent == path:
            raise
        _makedirs(parent)
        try:
            os.mkdir(path)
        except OSError:
            if not os.path.isdir(path):
                raise
    except OSError:
        if not os.path.isdir(path):
            raise


def rmtree_confined(roots, path, *, key, site=None):
    """shutil.rmtree under a writable root (the refresh job's sweep, #35);
    like shutil.rmtree, it refuses a link."""
    resolved = _check_entry(roots, path, key=key, site=site)
    shutil.rmtree(resolved)
