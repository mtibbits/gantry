"""Test results and their verification links (#71).

A project's own test runs write JUnit XML results files. A test names the
requirement IDs it verifies inside that file: a testcase property named
`verifies`, or a `[verifies: <IDs>]` group that ends the test's name. This
module reads those links; deciding each requirement's state and showing it
are later issues (#72). docs/verification.md is the contract.
"""

import re
from datetime import datetime, timezone
from pathlib import PurePath
from typing import NamedTuple
from xml.parsers.expat import ErrorString, ExpatError, ParserCreate

from gantry.config import quoted
from gantry.requirements import ReqId, parse_id, read_utf8
from gantry.roots import OutsideRoots, stat_confined

# The reader's report kinds, in the order a file's entries are listed.
REPORT_KINDS = ("results_unreadable", "malformed_verifies", "duplicate_test", "unlinked_error")

# The most IDs one testcase's links keep; past it, one malformed_verifies entry.
MAX_IDS_PER_CASE = 256
# A link's bad pieces: the first MAX_BAD_KEPT are kept, each cut to
# MAX_PIECE_SHOWN characters; every one is counted.
MAX_BAD_KEPT = 100
MAX_PIECE_SHOWN = 80

NEAR_MISS = "a trailing bracket group whose key is not exactly 'verifies' is not read as a link"
NO_IDS = "the verifies link names no ID"
NOT_AN_ID = "{piece} is not a full ID (<namespace>:<code>-<n>)"
TOO_MANY_IDS = f"the verifies link names more than {MAX_IDS_PER_CASE} IDs; the rest are not read"

_LINK_KEY = "verifies"
_PROPERTY_PIECE = re.compile(r"[^,\s]+")  # one run between separators: linear on any text


class Links(NamedTuple):
    """What one link's text names: its IDs, first seen first and each once, and
    its pieces that are not full IDs."""

    ids: tuple[ReqId, ...]
    bad: tuple[str, ...]  # the first MAX_BAD_KEPT, each cut to MAX_PIECE_SHOWN characters
    bad_count: int  # every bad piece
    empty: bool  # the text names nothing at all: NO_IDS
    too_many: bool  # more than MAX_IDS_PER_CASE distinct IDs: TOO_MANY_IDS


def split_name(raw: str):
    """(shown name, the suffix's ID text or None, a problem or None).

    Only a trailing bracket group whose key is exactly `verifies` is a link: the
    group starts at the name's last `[`, holds no other `]`, and its key is the
    text before its first `:`. A link's shown name is the name before the group,
    trailing whitespace removed. A key that is `verifies` only once stripped and
    case-folded is a near miss: no link, the name as written. Any other group,
    such as pytest's `[param-id]`, is part of the name. No regex: linear on any
    name.
    """
    name = raw.rstrip()
    if not name.endswith("]"):
        return raw, None, None
    start = name.rfind("[")
    if start < 0:
        return raw, None, None
    group = name[start + 1:-1]
    if "]" in group:
        return raw, None, None
    key, colon, rest = group.partition(":")
    if not colon:
        return raw, None, None
    if key == _LINK_KEY:
        return name[:start].rstrip(), rest, None
    if key.strip().casefold() == _LINK_KEY:
        return raw, None, NEAR_MISS
    return raw, None, None


def _comma_pieces(text):
    start = 0
    while True:
        end = text.find(",", start)
        if end < 0:
            yield text[start:].strip()
            return
        yield text[start:end].strip()
        start = end + 1


def _shown_piece(piece: str) -> str:
    return piece if len(piece) <= MAX_PIECE_SHOWN else piece[:MAX_PIECE_SHOWN] + "..."


def link_ids(text: str, *, commas_only: bool) -> Links:
    """The IDs a link's text names. The suffix's IDs are separated by commas,
    and an empty piece between them is bad; the property's by commas or
    whitespace, empty pieces dropped. An empty text names nothing. Each piece is
    a full ID (no default namespace) or bad."""
    text = text.strip()
    if not text:
        return Links((), (), 0, True, False)
    if commas_only:
        pieces = _comma_pieces(text)
    else:
        pieces = (m.group() for m in _PROPERTY_PIECE.finditer(text))
    found, seen, bad, bad_count, too_many = [], set(), [], 0, False
    for piece in pieces:
        rid = parse_id(piece) if len(piece) <= MAX_PIECE_SHOWN else None
        if rid is None:
            bad_count += 1
            if len(bad) < MAX_BAD_KEPT:
                bad.append(_shown_piece(piece))
        elif rid not in seen:
            if len(found) < MAX_IDS_PER_CASE:
                seen.add(rid)
                found.append(rid)
            else:
                too_many = True
    return Links(tuple(found), tuple(bad), bad_count, False, too_many)


# --- reading one results file ------------------------------------------------------------

MAX_RESULTS_BYTES = 64 * 1024 * 1024  # a larger file is refused unread
MAX_DEPTH = 256  # elements open at once; expat keeps about 131 bytes for each
MAX_NAMES = 1024  # distinct element and attribute names; expat interns every one
REPORT_CAP = 100  # entries of one kind kept per file; the rest are counted
MAX_COMMIT = 200  # characters of a `commit` property kept
MAX_TIMESTAMP = 64  # characters of a `timestamp` worth parsing

OUTCOMES = ("errored", "failed", "skipped", "passed")  # worst first
TIME_SOURCES = ("timestamp", "timestamp_no_zone", "file_mtime")

LABEL = "the results file"
NOT_XML = "the results file is not well-formed XML: {reason} (line {line}, column {column})"
HAS_DTD = "the results file holds a DTD or an entity declaration; it is not read"
NO_ROOT = "the results file has no <testsuites> or <testsuite> root"
TOO_DEEP = f"the results file nests elements more than {MAX_DEPTH} deep; it is not read"
TOO_MANY_NAMES = (f"the results file uses more than {MAX_NAMES} distinct element or attribute names; "
                  "it is not read")
TOO_BIG_TO_READ = "the results file could not be read within memory"
MORE_NOT_LISTED = "{n} more entries of this kind in this file are not listed"

_ROOTS = ("testsuites", "testsuite")
_OUTCOME_OF = {"error": "errored", "failure": "failed", "skipped": "skipped"}
_RANK = {outcome: n for n, outcome in enumerate(OUTCOMES)}
# What each open element is: one byte on the stack, never an object per element.
_OTHER, _SUITE, _CASE, _CASE_PROPS, _SUITE_PROPS = range(5)


class ResultsFile(NamedTuple):
    key: str  # the label reports name it by: site.<name>.verification[n]
    path: PurePath


class RunFacts(NamedTuple):
    file: str  # the results file's label
    read: bool
    time: str | None  # the earliest timestamp as written, or the file's mtime in UTC
    time_source: str | None  # one of TIME_SOURCES
    commit: str | None


class ResultsEntry(NamedTuple):
    site: str
    file: str  # the results file's label, never its path
    kind: str  # one of REPORT_KINDS
    message: str
    classname: str | None = None
    name: str | None = None  # the shown name


class RawCase(NamedTuple):
    """One <testcase> entry as written; Task 6's merge reads these."""

    classname: str
    raw_name: str
    name: str  # shown: a link suffix removed
    file_attr: str | None  # the testcase's file=, for the identity key only; never output
    outcome: str
    ids: tuple[ReqId, ...]


class FileRead(NamedTuple):
    run: RunFacts
    cases: tuple[RawCase, ...]
    report: tuple[ResultsEntry, ...]


class _Refused(Exception):
    """A results file the reader stops on: its message is the report's."""


def _on_doctype(*args):
    raise _Refused(HAS_DTD)


def _on_entity_decl(*args):
    raise _Refused(HAS_DTD)


class _Report:
    """A file's report: identical entries kept once, at most REPORT_CAP of each
    kind, then one closing entry per kind counting the rest."""

    def __init__(self, site, file):
        self.site, self.file = site, file
        self.entries, self.seen, self.kept, self.over = [], set(), {}, {}

    def add(self, kind, message, classname=None, name=None, *, extra=0):
        entry = ResultsEntry(self.site, self.file, kind, message, classname, name)
        if entry not in self.seen:
            if self.kept.get(kind, 0) < REPORT_CAP:
                self.seen.add(entry)
                self.entries.append(entry)
                self.kept[kind] = self.kept.get(kind, 0) + 1
            else:
                extra += 1
        if extra:
            self.over[kind] = self.over.get(kind, 0) + extra

    def done(self):
        closing = [ResultsEntry(self.site, self.file, kind, MORE_NOT_LISTED.format(n=n))
                   for kind, n in sorted(self.over.items(), key=lambda item: REPORT_KINDS.index(item[0]))]
        return tuple(self.entries + closing)


def _link_entries(report, links, classname, name):
    if links.empty:
        report.add("malformed_verifies", NO_IDS, classname, name)
    for piece in links.bad:
        report.add("malformed_verifies", NOT_AN_ID.format(piece=quoted(piece)), classname, name)
    if links.bad_count > len(links.bad):
        report.add("malformed_verifies", NOT_AN_ID.format(piece=quoted(links.bad[-1])), classname, name,
                   extra=links.bad_count - len(links.bad))
    if links.too_many:
        report.add("malformed_verifies", TOO_MANY_IDS, classname, name)


class _Parse:
    """The expat handlers and their state for one file."""

    def __init__(self, report):
        self.report = report
        self.stack = bytearray()
        self.names = set()
        self.cases = []
        self.case = None  # [classname, raw name, file attr, outcome rank, verifies values]
        self.timestamps = []  # (instant, as written, zoned), document order
        self.commit = None
        self.commit_seen = False

    def start(self, name, attrs):
        names = self.names
        names.add(name)
        names.update(attrs)
        if len(names) > MAX_NAMES:
            raise _Refused(TOO_MANY_NAMES)
        stack = self.stack
        if len(stack) >= MAX_DEPTH:
            raise _Refused(TOO_DEEP)
        parent = stack[-1] if stack else None
        if parent is None and name not in _ROOTS:
            raise _Refused(NO_ROOT)
        kind = _OTHER
        if self.case is None:
            if name == "testcase":
                kind = _CASE
                self.case = [attrs.get("classname", ""), attrs.get("name", ""), attrs.get("file"),
                             _RANK["passed"], []]
            elif name in _ROOTS and parent in (None, _SUITE, _OTHER):
                kind = _SUITE
                self._timestamp(attrs.get("timestamp"))
            elif name == "properties" and parent == _SUITE:
                kind = _SUITE_PROPS
            elif name == "property" and parent == _SUITE_PROPS and attrs.get("name") == "commit":
                self._commit(attrs.get("value", ""))
        elif parent == _CASE:
            if name in _OUTCOME_OF:
                self.case[3] = min(self.case[3], _RANK[_OUTCOME_OF[name]])
            elif name == "properties":
                kind = _CASE_PROPS
        elif parent == _CASE_PROPS and name == "property" and attrs.get("name") == "verifies":
            self.case[4].append(attrs.get("value", ""))
        stack.append(kind)

    def end(self, name):
        if self.stack.pop() == _CASE:
            self._close_case()

    def _timestamp(self, written):
        if written is None or len(written) > MAX_TIMESTAMP:
            return
        try:
            when = datetime.fromisoformat(written)
        except ValueError:
            return
        zoned = when.tzinfo is not None
        instant = when if zoned else when.replace(tzinfo=timezone.utc)
        self.timestamps.append((instant, written, zoned))

    def _commit(self, value):
        if self.commit_seen:
            return
        self.commit_seen = True
        value = value.strip()
        if value and len(value) <= MAX_COMMIT and all(" " <= ch != "\x7f" for ch in value):
            self.commit = value

    def _close_case(self):
        classname, raw_name, file_attr, rank, verifies = self.case
        self.case = None
        shown, ids_text, problem = split_name(raw_name)
        report = self.report
        if problem is not None:
            report.add("malformed_verifies", problem, classname, shown)
        found = []
        if ids_text is not None:
            links = link_ids(ids_text, commas_only=True)
            _link_entries(report, links, classname, shown)
            found.extend(links.ids)
        if verifies:
            links = link_ids(" ".join(verifies), commas_only=False)
            _link_entries(report, links, classname, shown)
            found.extend(links.ids)
        merged = tuple(dict.fromkeys(found))
        if len(merged) > MAX_IDS_PER_CASE:
            merged = merged[:MAX_IDS_PER_CASE]
            report.add("malformed_verifies", TOO_MANY_IDS, classname, shown)
        self.cases.append(RawCase(classname, raw_name, shown, file_attr, OUTCOMES[rank], merged))

    def run_time(self):
        if not self.timestamps:
            return None, None
        first = min(range(len(self.timestamps)), key=lambda n: (self.timestamps[n][0], n))
        _, written, zoned = self.timestamps[first]
        return written, "timestamp" if zoned else "timestamp_no_zone"


def _mtime(roots, rf):
    try:
        when = stat_confined(roots, rf.path, key=rf.key).st_mtime
        return datetime.fromtimestamp(when, timezone.utc).isoformat(timespec="seconds"), "file_mtime"
    except (OSError, ValueError, OverflowError, OutsideRoots):
        return None, None


def _unread(rf, site, message):
    entry = ResultsEntry(site, rf.key, "results_unreadable", message)
    return FileRead(RunFacts(rf.key, False, None, None, None), (), (entry,))


def read_file(roots, rf: ResultsFile, site: str) -> FileRead:
    """One results file's testcases as written, its run facts and its report.

    Never raises for anything the file holds: a file that cannot be read, is
    not well-formed XML, holds a DTD or an entity declaration, has no JUnit
    root, is larger than MAX_RESULTS_BYTES or breaks a memory bound yields one
    results_unreadable entry and nothing else. expat sees decoded text, so the
    file's own encoding declaration is ignored; no character data is read.
    """
    text, reason = read_utf8(roots, rf.path, LABEL, key=rf.key, site=None, limit=MAX_RESULTS_BYTES)
    if reason is not None:
        return _unread(rf, site, reason)
    report = _Report(site, rf.key)
    state = _Parse(report)
    parser = ParserCreate()
    parser.StartElementHandler = state.start
    parser.EndElementHandler = state.end
    parser.StartDoctypeDeclHandler = _on_doctype
    parser.EntityDeclHandler = _on_entity_decl
    try:
        parser.Parse(text, True)
    except _Refused as e:
        return _unread(rf, site, str(e))
    except ExpatError as e:
        return _unread(rf, site, NOT_XML.format(reason=ErrorString(e.code), line=e.lineno, column=e.offset + 1))
    except MemoryError:
        return _unread(rf, site, TOO_BIG_TO_READ)
    finally:
        del text
    time, source = state.run_time()
    if time is None:
        time, source = _mtime(roots, rf)
    run = RunFacts(rf.key, True, time, source, state.commit)
    return FileRead(run, tuple(state.cases), report.done())
