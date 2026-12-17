"""Test results and their verification links (#71).

A project's own test runs write JUnit XML results files. A test names the
requirement IDs it verifies inside that file: a testcase property named
`verifies`, or a `[verifies: <IDs>]` group that ends the test's name. This
module reads those links (#71) and decides each requirement's verification
state from them (#72); the traceability matrix shows it (#73, gantry/views/rtm.py),
and each worksite page shows it (#74).
docs/verification.md is the contract.

#72's build_verification binds read_results and the records it returns.
build_verification's result is read by the traceability matrix (#73), its
first reader, and by #74's gantry.trace.page_verification.
"""

import re
from datetime import datetime, timezone
from pathlib import PurePath
from typing import NamedTuple
from xml.parsers.expat import ErrorString, ExpatError, ParserCreate, errors

from gantry.config import labelled_paths, quoted
from gantry.requirements import ReqId, parse_id
from gantry.roots import OutsideRoots, read_utf8_bytes, stat_confined

# The reader's report kinds, in the order a file's entries are listed.
REPORT_KINDS = ("results_unreadable", "malformed_verifies", "duplicate_test", "unlinked_error")
# build_verification's one kind of its own (#72): a site's report lists the reader's, then it.
UNDEFINED_KIND = "undefined_verifies"
SITE_REPORT_KINDS = (*REPORT_KINDS, UNDEFINED_KIND)
_KIND_ORDER = {kind: n for n, kind in enumerate(SITE_REPORT_KINDS)}

# The most IDs one testcase's links keep; past it, one malformed_verifies entry.
MAX_IDS_PER_CASE = 256
MAX_ID_CHARS = 200  # the longest piece parsed as an ID; a longer one is TOO_LONG_ID
MAX_PIECE_SHOWN = 80  # a bad piece is cut to this many characters in its message

NEAR_MISS = "a trailing bracket group whose key is not exactly 'verifies' is not read as a link"
NEAR_MISS_NO_COLON = "a trailing [verifies ...] group with no ':' after 'verifies' is not read as a link"
NO_IDS = "the verifies link names no ID"
NOT_AN_ID = "{piece} is not a full ID (<namespace>:<code>-<n>)"
TOO_MANY_IDS = f"the verifies link names more than {MAX_IDS_PER_CASE} IDs; the rest are not read"
TOO_LONG_ID = f"{{piece}} is longer than {MAX_ID_CHARS} characters; it is not read as an ID"

_LINK_KEY = "verifies"
_PROPERTY_PIECE = re.compile(r"[^,\s]+")  # one run between separators: linear on any text


class Links(NamedTuple):
    """What one link's text names: its IDs, first seen first and each once. Its
    bad pieces are not kept: link_ids hands each to its caller as it meets it."""

    ids: tuple[ReqId, ...]
    empty: bool  # the text names nothing at all: NO_IDS
    too_many: bool  # more than MAX_IDS_PER_CASE distinct IDs: TOO_MANY_IDS


def _near_miss(group: str) -> bool:
    """The group, leading whitespace removed and case-folded, starts with `verifies`
    and then whitespace, `=` or `:` (#241 edge 4). Only a short prefix is folded."""
    head = group.lstrip()[:len(_LINK_KEY) + 8].casefold()
    return (head.startswith(_LINK_KEY) and len(head) > len(_LINK_KEY)
            and (head[len(_LINK_KEY)] in "=:" or head[len(_LINK_KEY)].isspace()))


def split_name(raw: str):
    """(shown name, the suffix's ID text or None, a problem or None).

    Only a trailing bracket group whose key is exactly `verifies` is a link: the
    group starts at the name's last `[`, holds no other `]`, and its key is the
    text before its first `:`. A link's shown name is the name before the group,
    trailing whitespace removed. Any other group that, case-folded and with
    leading whitespace removed, starts with `verifies` and then whitespace, `=`
    or `:` is a near miss: no link, the name as written, NEAR_MISS with a colon
    and NEAR_MISS_NO_COLON without. Any other group, such as pytest's
    `[param-id]` or `[verifies-1]`, is part of the name. No regex: linear on any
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
    if colon and key == _LINK_KEY:
        return name[:start].rstrip(), rest, None
    if _near_miss(group):
        return raw, None, NEAR_MISS if colon else NEAR_MISS_NO_COLON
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


def link_ids(text: str, *, commas_only: bool, on_bad) -> Links:
    """The IDs a link's text names. The suffix's IDs are separated by commas,
    and an empty piece between them is bad; the property's by commas or
    whitespace, empty pieces dropped. An empty text names nothing. Each piece is
    a full ID (no default namespace) of at most MAX_ID_CHARS characters, or bad:
    `on_bad` is called with each bad piece's message, in order (#241 edge 1:
    the report alone decides what it lists, finds identical or counts)."""
    text = text.strip()
    if not text:
        return Links((), True, False)
    if commas_only:
        pieces = _comma_pieces(text)
    else:
        pieces = (m.group() for m in _PROPERTY_PIECE.finditer(text))
    found, seen, too_many = [], set(), False
    for piece in pieces:
        if len(piece) > MAX_ID_CHARS:
            on_bad(TOO_LONG_ID.format(piece=quoted(_shown_piece(piece))))
            continue
        rid = parse_id(piece)
        if rid is None:
            on_bad(NOT_AN_ID.format(piece=quoted(_shown_piece(piece))))
        elif rid not in seen:
            if len(found) < MAX_IDS_PER_CASE:
                seen.add(rid)
                found.append(rid)
            else:
                too_many = True
    return Links(tuple(found), False, too_many)


# --- reading one results file ------------------------------------------------------------

MAX_RESULTS_BYTES = 64 * 1024 * 1024  # a larger file is refused unread
MAX_DEPTH = 256  # elements open at once; expat keeps about 131 bytes for each
MAX_NAMES = 1024  # distinct element and attribute names; expat interns every one
# The summed length of the distinct names, and of the names of the elements open at
# once, repeats included: expat holds every open element's name, and every attribute
# name of a tag, several times over before any handler can refuse it (#241 red team).
MAX_NAME_CHARS = 1_000_000
# One tag or comment's bytes: expat interns a tag's attribute names before any handler
# sees it, so a longer one is refused while it is still buffered, unparsed.
MAX_TAG_BYTES = 4 * 1024 * 1024
FEED_BYTES = 1024 * 1024  # bytes of the file handed to expat at a time
REPORT_CAP = 100  # entries of one kind kept per file; the rest are counted
MAX_COMMIT = 200  # characters of a `commit` property kept
MAX_TIMESTAMP = 64  # characters of a `timestamp` worth parsing
# The extended calendar form pytest and bats write, ASCII digits only, no trailing newline (#241 edge 3).
_TIMESTAMP = re.compile(
    r"\A[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?(Z|[+-][0-9]{2}(:?[0-9]{2})?)?\Z")

OUTCOMES = ("errored", "failed", "skipped", "passed")  # worst first
TIME_SOURCES = ("timestamp", "timestamp_no_zone", "file_mtime")

LABEL = "the results file"
NOT_XML = "the results file is not well-formed XML: {reason} (line {line}, column {column})"
HAS_DTD = "the results file holds a DTD or an entity declaration; it is not read"
NO_ROOT = "the results file has no <testsuites> or <testsuite> root"
TOO_DEEP = f"the results file nests elements more than {MAX_DEPTH} deep; it is not read"
TOO_MANY_NAMES = (f"the results file uses more than {MAX_NAMES} distinct element or attribute names; "
                  "it is not read")
TOO_LONG_NAMES = (f"the results file's distinct element and attribute names, or the names of the elements "
                  f"open at once, hold more than {MAX_NAME_CHARS} characters; it is not read")
TOO_BIG_TO_READ = "the results file could not be read within memory"
TOO_LONG_TAG = (f"the results file holds a tag or comment longer than {MAX_TAG_BYTES // (1024 * 1024)} MiB; "
                "it is not read")
MORE_NOT_LISTED = "{n} more entries of this kind in this file are not listed"
OVER_FILE = "the results file holds more than {limit} {unit}; it is not read"
OVER_RUN = ("the results file does not fit in what is left of the build's budget of {limit} {unit} "
            "({label} charged the most); it is not read")
DUPLICATE = "{n} entries share this classname and name with different links; they are read as one test"
UNLINKED = "an errored testcase with no link, as a collection error leaves"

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
    kind: str  # one of SITE_REPORT_KINDS: the reader writes REPORT_KINDS, build_verification UNDEFINED_KIND
    message: str
    classname: str | None = None
    name: str | None = None  # the shown name


class CaseResult(NamedTuple):
    """One test of one results file: its entries merged."""

    file: str  # the results file's label
    classname: str
    name: str  # shown: a link suffix removed
    outcome: str  # one of OUTCOMES, the worst of its entries
    ids: tuple[ReqId, ...]  # first seen first
    # a link of it was not read whole: any entry's malformed_verifies finding, listed or only counted (#241 D6)
    unread_link: bool


class SiteResults(NamedTuple):
    site: str
    cases: tuple[CaseResult, ...]
    runs: tuple[RunFacts, ...]  # one per results file, in the files' order
    report: tuple[ResultsEntry, ...]


class _Refused(Exception):
    """A results file the reader stops on: its message is the report's."""


# --- the memory bound (#241) ---------------------------------------------------------------


class Limits(NamedTuple):
    """One value per counter a results file charges as it is read."""

    tests: int  # each test kept: a <testcase> whose key is new in its file
    characters: int  # each entry's classname, name as written and file=, each verifies value, each listed report entry
    ids: int  # each ID a test newly keeps


UNITS = ("tests", "characters", "IDs")  # each counter's {unit}, in Limits field order
_TESTS, _CHARACTERS, _IDS = range(3)
FILE_LIMITS = Limits(100_000, 4_000_000, 100_000)  # one file
RUN_LIMITS = Limits(400_000, 12_000_000, 400_000)  # one build, every site's files


class Budget:
    """One build's budget, made once and passed to every read_results call.

    A file charges its own meter as it is read; the meter is added here only once
    the file is read whole, so a refused file charges nothing, and a later,
    smaller file can still fit what is left. `run` and `file` default to the
    module's RUN_LIMITS and FILE_LIMITS as they are when the budget is made.
    """

    def __init__(self, run: Limits | None = None, file: Limits | None = None):
        self.run = RUN_LIMITS if run is None else Limits(*run)
        self.file = FILE_LIMITS if file is None else Limits(*file)
        if any(r < f for r, f in zip(self.run, self.file)):
            # A file that meets OVER_RUN then always has an earlier charger to name.
            raise ValueError(f"a build limit is below its per-file limit: {self.run} < {self.file}")
        self._spent = [0, 0, 0]
        self._most = [(0, None)] * 3  # per counter: (the largest charge, its file's label), the earliest kept

    @property
    def spent(self) -> Limits:
        return Limits(*self._spent)

    def meter(self, label) -> "_Meter":
        return _Meter(self, label)

    def _add(self, meter):
        for unit, n in enumerate(meter.counts):
            self._spent[unit] += n
            if n > self._most[unit][0]:
                self._most[unit] = (n, meter.label)


class _Meter:
    """What one file has charged so far; each charge checks the file's limit, then
    what is left of the build's budget, and stops the read past either."""

    __slots__ = ("budget", "label", "counts")

    def __init__(self, budget, label):
        self.budget, self.label, self.counts = budget, label, [0, 0, 0]

    def charge(self, unit, n):
        budget, total = self.budget, self.counts[unit] + n
        if total > budget.file[unit]:
            raise _Refused(OVER_FILE.format(limit=budget.file[unit], unit=UNITS[unit]))
        if budget._spent[unit] + total > budget.run[unit]:
            raise _Refused(OVER_RUN.format(limit=budget.run[unit], unit=UNITS[unit], label=budget._most[unit][1]))
        self.counts[unit] = total


def _on_doctype(*args):
    raise _Refused(HAS_DTD)


def _on_entity_decl(*args):
    raise _Refused(HAS_DTD)


class _Report:
    """A file's report: identical entries kept once, at most REPORT_CAP of each
    kind, then one closing entry per kind counting the rest. Each entry carries
    `at`, the index of the test it was found on. `charge` is the file's meter's:
    a listed entry charges its classname, name and message (#241)."""

    def __init__(self, site, file, charge):
        self.site, self.file, self.charge = site, file, charge
        self.entries, self.seen, self.kept, self.over = [], set(), {}, {}

    def add(self, kind, message, classname=None, name=None, *, at=0) -> bool:
        """List an entry, or count it: the closing entry's count is every entry
        neither listed nor identical to a listed one (#241 edge 1). True when the
        entry is listed, now or before: offering it again changes nothing."""
        entry = ResultsEntry(self.site, self.file, kind, message, classname, name)
        if entry in self.seen:
            return True
        if self.kept.get(kind, 0) < REPORT_CAP:
            self.charge(_CHARACTERS, len(classname or "") + len(name or "") + len(message))
            self.seen.add(entry)
            self.entries.append((at, entry))
            self.kept[kind] = self.kept.get(kind, 0) + 1
            return True
        self.over[kind] = self.over.get(kind, 0) + 1
        return False

    def done(self):
        """The entries by test, then in REPORT_KINDS order; the closing entries last."""

        def order(item):  # a stable sort keeps the order entries were added in
            at, entry = item
            return (at, _KIND_ORDER[entry.kind])

        listed = [entry for _, entry in sorted(self.entries, key=order)]
        closing = [ResultsEntry(self.site, self.file, kind, MORE_NOT_LISTED.format(n=n))
                   for kind, n in sorted(self.over.items(), key=lambda item: _KIND_ORDER[item[0]])]
        return tuple(listed + closing)


def _link(report, text, classname, name, at, *, commas_only):
    """A link's IDs, and whether it was not read whole; its empty text, bad
    pieces and excess IDs go to the report."""
    bad, listed = False, set()

    def on_bad(message):
        # A listed message is not offered again: matching it compares the whole
        # name, so a long name repeated over many bad pieces cost their product.
        nonlocal bad
        bad = True
        if message not in listed and report.add("malformed_verifies", message, classname, name, at=at):
            listed.add(message)

    links = link_ids(text, commas_only=commas_only, on_bad=on_bad)
    if links.empty:
        report.add("malformed_verifies", NO_IDS, classname, name, at=at)
    if links.too_many:
        report.add("malformed_verifies", TOO_MANY_IDS, classname, name, at=at)
    return links.ids, bad or links.empty or links.too_many


class _Parse:
    """The expat handlers and their state for one file. Each <testcase> entry is
    merged into its test as it closes (#241 D2): no entry outlives its end tag."""

    def __init__(self, report, meter):
        self.report, self.meter = report, meter
        self.stack = bytearray()
        self.names = set()
        self.name_chars = 0  # the summed length of `names`
        self.open_chars = 0  # the summed length of the open elements' names
        self.tests = {}  # (classname, raw name, file attr) -> _Test, in first-entry order
        self.case = None  # the open entry: [classname, raw name, file attr, outcome rank, verifies values]
        self.earliest = None  # (instant, as written, zoned): the first of the earliest
        self.commit = None  # the first commit property kept

    def start(self, name, attrs):
        names = self.names
        if name not in names or not names.issuperset(attrs):
            for new in (name, *attrs):
                if new not in names:
                    names.add(new)
                    self.name_chars += len(new)
                    if len(names) > MAX_NAMES:
                        raise _Refused(TOO_MANY_NAMES)
                    if self.name_chars > MAX_NAME_CHARS:
                        raise _Refused(TOO_LONG_NAMES)
        self.open_chars += len(name)
        if self.open_chars > MAX_NAME_CHARS:
            raise _Refused(TOO_LONG_NAMES)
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
                classname, raw_name, file_attr = attrs.get("classname", ""), attrs.get("name", ""), attrs.get("file")
                if (classname, raw_name, file_attr) not in self.tests:
                    self.meter.charge(_TESTS, 1)
                self.meter.charge(_CHARACTERS, len(classname) + len(raw_name) + len(file_attr or ""))
                self.case = [classname, raw_name, file_attr, _RANK["passed"], []]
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
            value = attrs.get("value", "")
            self.meter.charge(_CHARACTERS, len(value))
            self.case[4].append(value)
        stack.append(kind)

    def end(self, name):
        self.open_chars -= len(name)
        if self.stack.pop() == _CASE:
            self._close_case()

    def _timestamp(self, written):
        if written is None or len(written) > MAX_TIMESTAMP or not _TIMESTAMP.match(written):
            return
        try:
            when = datetime.fromisoformat(written)
        except ValueError:
            return
        zoned = when.tzinfo is not None
        instant = when if zoned else when.replace(tzinfo=timezone.utc)
        if self.earliest is None or instant < self.earliest[0]:
            self.earliest = (instant, written, zoned)

    def _commit(self, value):
        """The first value kept wins; one that is rejected does not latch (#241 edge 6)."""
        if self.commit is not None:
            return
        value = value.strip()
        if value and len(value) <= MAX_COMMIT and value.isprintable():
            self.commit = value

    def _close_case(self):
        classname, raw_name, file_attr, rank, verifies = self.case
        self.case = None
        key = (classname, raw_name, file_attr)
        test = self.tests.get(key)
        shown, ids_text, problem = split_name(raw_name)
        report, at = self.report, len(self.tests) if test is None else test.index
        unread = problem is not None
        if unread:
            report.add("malformed_verifies", problem, classname, shown, at=at)
        found = []
        for text, commas_only in ((ids_text, True), (" ".join(verifies) if verifies else None, False)):
            if text is not None:
                ids, not_whole = _link(report, text, classname, shown, at, commas_only=commas_only)
                found.extend(ids)
                unread = unread or not_whole
        merged = tuple(dict.fromkeys(found))
        if len(merged) > MAX_IDS_PER_CASE:
            merged, unread = merged[:MAX_IDS_PER_CASE], True
            report.add("malformed_verifies", TOO_MANY_IDS, classname, shown, at=at)
        if test is None:
            self.meter.charge(_IDS, len(merged))
            self.tests[key] = _Test(at, classname, shown, rank, merged, unread)
        else:
            before = test.held()
            test.add(rank, merged)
            test.unread = test.unread or unread
            self.meter.charge(_IDS, test.held() - before)

    def run_time(self):
        if self.earliest is None:
            return None, None
        _, written, zoned = self.earliest
        return written, "timestamp" if zoned else "timestamp_no_zone"


def _mtime(roots, rf):
    try:
        when = stat_confined(roots, rf.path, key=rf.key).st_mtime
        return datetime.fromtimestamp(when, timezone.utc).isoformat(timespec="seconds"), "file_mtime"
    except (OSError, ValueError, OverflowError, OutsideRoots):
        return None, None


def _unread(rf, site, message):
    entry = ResultsEntry(site, rf.key, "results_unreadable", message)
    return RunFacts(rf.key, False, None, None, None), (), (entry,)


def _feed(parser, data):
    """Parse `data`, the file's bytes, a slice at a time, never copied (#241). Text
    and CDATA advance expat's position as they arrive; one tag or comment does not
    until it ends, so a feed that runs more than MAX_TAG_BYTES ahead of that
    position is one oversized token. A slice may end inside a character: expat
    holds the partial character for the next."""
    view = memoryview(data)
    fed = at = 0
    for start in range(0, len(data), FEED_BYTES):
        piece = view[start:start + FEED_BYTES]
        fed += len(piece)
        parser.Parse(piece, False)
        at = max(at, parser.CurrentByteIndex)  # -1 is no position, not the file's start
        if fed - at > MAX_TAG_BYTES:
            raise _Refused(TOO_LONG_TAG)
    parser.Parse(b"", True)


_EXPAT_NO_MEMORY = errors.codes[errors.XML_ERROR_NO_MEMORY]


def _read(roots, rf, site, budget):
    """One file's run facts, tests and report.

    Never raises for anything the file holds: a file that cannot be read, is
    not well-formed XML, holds a DTD or an entity declaration, has no JUnit
    root, is larger than MAX_RESULTS_BYTES or breaks a memory bound yields one
    results_unreadable entry and nothing else. Everything the read allocates,
    from the read itself to the returned tuples, is inside the guard whose
    MemoryError yields TOO_BIG_TO_READ (#241). expat sees the file's bytes,
    checked as UTF-8 first, and is told they are UTF-8, so the file's own
    encoding declaration is ignored; no character data is read.
    """
    meter = budget.meter(rf.key)
    report = _Report(site, rf.key, meter.charge)
    state = _Parse(report, meter)
    try:
        data, reason = read_utf8_bytes(roots, rf.path, LABEL, key=rf.key, site=None, limit=MAX_RESULTS_BYTES)
        if reason is not None:
            return _unread(rf, site, reason)
        parser = ParserCreate("UTF-8")  # overrides the file's own encoding declaration
        parser.StartElementHandler = state.start
        parser.EndElementHandler = state.end
        parser.StartDoctypeDeclHandler = _on_doctype
        parser.EntityDeclHandler = _on_entity_decl
        if hasattr(parser, "SetReparseDeferralEnabled"):
            # expat 2.6+ defers a long token's reparse and then reports no position;
            # the tag cap already bounds the rescans deferral would save.
            parser.SetReparseDeferralEnabled(False)
        _feed(parser, data)
        del data, parser  # neither is needed to finish
        cases = tuple(_finish(rf, state.tests.values(), report))
        entries = report.done()
    except _Refused as e:
        return _unread(rf, site, str(e))
    except ExpatError as e:
        if e.code == _EXPAT_NO_MEMORY:  # expat's own allocations fail as an ExpatError, not a MemoryError
            return _unread(rf, site, TOO_BIG_TO_READ)
        return _unread(rf, site, NOT_XML.format(reason=ErrorString(e.code), line=e.lineno, column=e.offset + 1))
    except MemoryError:
        return _unread(rf, site, TOO_BIG_TO_READ)
    time, source = state.run_time()
    if time is None:
        time, source = _mtime(roots, rf)
    run = RunFacts(rf.key, True, time, source, state.commit)
    budget._add(meter)  # only now: a refused file charges nothing
    return run, cases, entries


class _Test:
    """One test's entries in one file, merged as each closes. Entries with the
    same classname, raw name and file= attribute are one test: the worst outcome,
    every ID first seen first (the merge errs toward failing, never toward
    verified). Nothing merges across files."""

    __slots__ = ("index", "classname", "name", "first", "rank", "linked", "more", "differ", "count", "too_many",
                 "unread")

    def __init__(self, index, classname, name, rank, ids, unread):
        self.index, self.classname, self.name, self.first, self.rank = index, classname, name, ids, rank
        self.linked = ids or None  # the IDs of the first entry that names any
        self.more = None  # every ID, once a later entry names one the first does not
        self.differ, self.count, self.too_many = False, 1, False
        self.unread = unread  # a link of it was not read whole (#241 D6)

    def add(self, rank, ids):
        """An entry with no valid ID is no different link: pytest 7.0 writes the
        link only on a teardown error's entry, not on the failure before it."""
        self.count += 1
        self.rank = min(self.rank, rank)
        if not ids or ids == self.linked:
            return
        if self.linked is None:
            self.linked = ids
        elif not self.differ and set(ids) != set(self.linked):
            self.differ = True
        if self.more is None:
            self.more = dict.fromkeys(self.first)
        for found in ids:
            if found not in self.more:
                if len(self.more) >= MAX_IDS_PER_CASE:
                    self.too_many = True
                    break
                self.more[found] = None

    def ids(self):
        return self.first if self.more is None else tuple(self.more)

    def held(self):
        return len(self.first if self.more is None else self.more)


def _unlinked(outcome, ids) -> bool:
    """An errored test that names no ID, as a collection error leaves: the
    reader's unlinked_error and build_verification's note share this rule."""
    return outcome == "errored" and not ids


def _finish(rf, tests, report):
    """One file's tests, in first-entry order, as CaseResults; the entries a merged
    test makes (TOO_MANY_IDS, duplicate_test, unlinked_error) go to the report."""
    cases = []
    for test in tests:
        outcome, at = OUTCOMES[test.rank], test.index
        if test.too_many:
            report.add("malformed_verifies", TOO_MANY_IDS, test.classname, test.name, at=at)
        if test.differ:
            report.add("duplicate_test", DUPLICATE.format(n=test.count), test.classname, test.name, at=at)
        ids = test.ids()
        if _unlinked(outcome, ids):
            report.add("unlinked_error", UNLINKED, test.classname, test.name, at=at)
        cases.append(CaseResult(rf.key, test.classname, test.name, outcome, ids, test.unread or test.too_many))
    return cases


def results_files(site: str, value) -> tuple[ResultsFile, ...]:
    """A site's `verification` value as the files to read, each with its label."""
    return tuple(ResultsFile(label, path) for label, path in labelled_paths(f"site.{site}.verification", value))


def read_results(roots, files: tuple[ResultsFile, ...], site: str, *, budget: Budget) -> SiteResults:
    """A site's tests, run facts and report, read from its results files in order.

    `budget` is the build's (#241): every file charges it, in the order the
    build reads them, and a file past its own limits or what is left of the
    budget is results_unreadable. It has no default, so no caller reads
    unbounded. Never raises for anything a file holds: a file whose read, parse
    or merge runs out of memory is results_unreadable. `runs` has one
    entry per file in `files` order; `cases` and `report` list by file, then
    by test in first-entry order, then in REPORT_KINDS order.
    """
    cases, runs, report = [], [], []
    for rf in files:
        run, merged, entries = _read(roots, rf, site, budget)
        runs.append(run)
        cases.extend(merged)
        report.extend(entries)
    return SiteResults(site, tuple(cases), tuple(runs), tuple(report))


# --- each requirement's verification state (#72) -------------------------------------------

FAILING, VERIFIED, NOT_READ, UNVERIFIED = "failing", "verified", "results_not_read", "unverified"
STATES = (FAILING, VERIFIED, NOT_READ, UNVERIFIED)  # the first that applies
STATE_WORDS = {FAILING: "failing", VERIFIED: "verified", NOT_READ: "results not read", UNVERIFIED: "unverified"}
COUNT_ORDER = (VERIFIED, FAILING, NOT_READ, UNVERIFIED)  # the order of a contribution's text
NOTE_UNREAD = "some results not read"
NOTE_UNLINKED = "{n} tests errored without a link"
NOTE_UNLINKED_ONE = "1 test errored without a link"
UNDEFINED = "verifies link {rid} names no requirement: {why}"  # why: Catalog.lookup's text
BUSINESS = "verifies link {rid} names a business requirement, which takes no verification state"


class Contribution(NamedTuple):
    """What sits below a requirement, each counted once by its own state."""

    via: str  # "needs" for a use case with a needs: list, else "refines"
    counts: tuple[tuple[str, int], ...]  # (state, n) in COUNT_ORDER, zeros left out
    text: str  # "3 verified, 1 failing, 2 unverified"


class ReqState(NamedTuple):
    state: str  # one of STATES
    notes: tuple[str, ...]  # NOTE_UNREAD first, then the unlinked note
    tests: tuple[CaseResult, ...]  # every test naming the requirement itself, as the reader holds it
    contributions: Contribution | None  # None: nothing is below it


class FileFacts(NamedTuple):
    site: str  # the site whose key names the file
    run: RunFacts


class SiteVerification(NamedTuple):
    site: str
    evidence: bool  # a key, or a read file's test linking one of its requirements
    requirements: tuple[str, ...]  # its own non-BR keys, catalog order
    failing: tuple[str, ...]  # those whose state is failing, use cases included
    no_workflow_test: tuple[str, ...]  # its use cases reading unverified or results_not_read
    unlinked_errors: int  # its results' errored tests with no ID
    # its results' failed or errored tests no link of which counts, that name an ID or whose link was not read
    # whole (unread_link), and that unlinked_errors does not already count: a mistyped or retired link must not
    # hide a failure, and neither an undefined_verifies nor a malformed_verifies entry carries an outcome (#241 D6)
    failing_undefined: tuple[CaseResult, ...]
    report: tuple[ResultsEntry, ...]  # the reader's entries, then undefined_verifies


class Verification(NamedTuple):
    requirements: dict[str, ReqState]  # str(ReqId): every non-BR requirement, catalog order
    sites: dict[str, SiteVerification]  # every site of `sites`, config order
    files: dict[str, FileFacts]  # results-file label: config order, then file order
    unread: tuple[ResultsEntry, ...]  # every results_unreadable entry, in `files` order


def _state(tests, unread) -> str:
    outcomes = {case.outcome for case in tests}
    if outcomes & {"failed", "errored"}:
        return FAILING
    if "passed" in outcomes:
        return VERIFIED
    return NOT_READ if unread else UNVERIFIED


def unlinked_note(n: int) -> str:
    """The note for n tests that errored without a link."""
    return NOTE_UNLINKED_ONE if n == 1 else NOTE_UNLINKED.format(n=n)


def _notes(state, unread, unlinked) -> tuple[str, ...]:
    notes = []
    if unread and state in (FAILING, VERIFIED):
        notes.append(NOTE_UNREAD)
    if unlinked:
        notes.append(unlinked_note(unlinked))
    return tuple(notes)


def _add(into, counts, n=1):
    for state, k in counts.items():
        into[state] = into.get(state, 0) + n * k


def _counted(keys, states) -> dict[str, int]:
    counted = {}
    for key in keys:
        if key in states:  # a business requirement has no state and is never counted
            _add(counted, {states[key]: 1})
    return counted


def _contribution(via, counted) -> Contribution | None:
    counts = tuple((state, counted[state]) for state in COUNT_ORDER if counted.get(state))
    if not counts:
        return None
    return Contribution(via, counts, ", ".join(f"{n} {STATE_WORDS[state]}" for state, n in counts))


def _refined_counts(reqs, parent, refined_by, states) -> dict[str, dict[str, int]]:
    """{key: the states of every requirement whose refines: chain reaches it},
    every requirement in one pass. Each requirement refines at most one other,
    so a requirement's count is its refiners' states plus their own counts,
    leaves first. What that pass cannot reach lies on a refines: loop, whose
    members all reach each other: each counts the loop and everything hanging
    from it, but itself."""
    below = {key: {} for key in reqs}
    waiting = {key: len(refined_by.get(key, ())) for key in reqs}
    ready = [key for key, n in waiting.items() if n == 0]
    done = set()
    while ready:
        key = ready.pop()
        done.add(key)
        up = parent.get(key)
        if up is not None:
            _add(below[up], below[key])
            _add(below[up], _counted((key,), states))
            waiting[up] -= 1
            if waiting[up] == 0:
                ready.append(up)
    for start in reqs:
        if start in done:
            continue
        loop, node = [], start
        while node not in done:
            done.add(node)
            loop.append(node)
            node = parent.get(node)
        total = {}
        for key in loop:
            _add(total, below[key])
            _add(total, _counted((key,), states))
        for key in loop:
            below[key] = dict(total)
            _add(below[key], _counted((key,), states), -1)
    return below


def _below(key, r, reqs, refined_by) -> set[str]:
    """A use case's walk: every requirement whose refines: chain reaches it,
    what it needs and what refines that. A seen set ends a refines: loop."""
    seen = {key}
    stack = list(refined_by.get(key, ())) + [str(n) for n in r.needs if str(n) in reqs]
    while stack:
        nxt = stack.pop()
        if nxt not in seen:
            seen.add(nxt)
            stack.extend(refined_by.get(nxt, ()))
    seen.discard(key)
    return seen


def build_verification(catalog, results: dict[str, SiteResults], sites) -> Verification:
    """Each requirement's verification state, decided from the tests that name it.

    `results` is {site name: read_results' SiteResults} for exactly the sites
    whose config table has a `verification` key; `sites` is the run's
    SiteEntry list, whose order is config order. Reads no file, changes none
    of its arguments and never raises for anything the reader returns.
    docs/verification.md states the rules.
    """
    br = catalog.br_namespace
    own = [key for key, r in catalog.requirements.items() if r.id.namespace != br]
    keyed = [results[entry.name] for entry in sites if entry.name in results]  # config order
    linked = {key: [] for key in own}
    report_of = {}  # site -> the reader's entries, then each file's undefined_verifies
    unlinked, failing_undefined = {}, {}
    for sr in keyed:
        reports = {}
        unlinked[sr.site] = 0
        failing_undefined[sr.site] = []
        for case in sr.cases:
            unlinked[sr.site] += _unlinked(case.outcome, case.ids)
            hit = False
            for rid in case.ids:
                found, why = catalog.lookup(rid)
                if found is not None and found.id.namespace != br:
                    linked[str(found.id)].append(case)
                    hit = True
                    continue
                message = BUSINESS.format(rid=rid) if found is not None else UNDEFINED.format(rid=rid, why=why)
                if case.file not in reports:
                    # Not charged: at most REPORT_CAP + 1 entries a file, sharing the test's strings.
                    reports[case.file] = _Report(sr.site, case.file, lambda unit, n: None)
                reports[case.file].add(UNDEFINED_KIND, message, case.classname, case.name)
            if (not hit and case.outcome in ("failed", "errored") and (case.ids or case.unread_link)
                    and not _unlinked(case.outcome, case.ids)):
                failing_undefined[sr.site].append(case)
        # sr.cases list by file, so `reports` is keyed in file order
        report_of[sr.site] = sr.report + tuple(entry for r in reports.values() for entry in r.done())
    unread = {sr.site: any(not run.read for run in sr.runs) for sr in keyed}
    states, by_site = {}, {}
    for key in own:
        site = catalog.requirements[key].id.namespace
        states[key] = _state(linked[key], unread.get(site, False))
        by_site.setdefault(site, []).append(key)
    reqs = catalog.requirements
    parent = {key: str(r.refines) for key, r in reqs.items() if r.refines is not None and str(r.refines) in reqs}
    refined_by = {}
    for key, up in parent.items():
        refined_by.setdefault(up, []).append(key)
    refined = _refined_counts(reqs, parent, refined_by, states)  # one pass; only use cases walk
    requirements = {}
    for key in own:
        r, site, state = reqs[key], reqs[key].id.namespace, states[key]
        via = "needs" if r.layer == "UC" and r.needs else "refines"
        below = _counted(_below(key, r, reqs, refined_by), states) if r.layer == "UC" else refined[key]
        requirements[key] = ReqState(state, _notes(state, unread.get(site, False), unlinked.get(site, 0)),
                                     tuple(linked[key]), _contribution(via, below))
    site_states = {}
    for entry in sites:
        name = entry.name
        keys = tuple(by_site.get(name, ()))
        failing = tuple(key for key in keys if states[key] == FAILING)
        no_workflow_test = tuple(key for key in keys
                                 if reqs[key].layer == "UC" and states[key] in (UNVERIFIED, NOT_READ))
        evidence = name in results or any(linked[key] for key in keys)
        site_states[name] = SiteVerification(name, evidence, keys, failing, no_workflow_test,
                                             unlinked.get(name, 0), tuple(failing_undefined.get(name, ())),
                                             report_of.get(name, ()))
    files = {run.file: FileFacts(sr.site, run) for sr in keyed for run in sr.runs}
    return Verification(requirements, site_states, files, tuple(_unread_entries(keyed)))


def _unread_entries(keyed):
    """Each unread run's results_unreadable entry, in file order. The run
    decides: one with no entry in the report reads with message None."""
    for sr in keyed:
        said = {entry.file: entry for entry in sr.report if entry.kind == "results_unreadable"}
        for run in sr.runs:
            if not run.read:
                yield said.get(run.file) or ResultsEntry(sr.site, run.file, "results_unreadable", None)
