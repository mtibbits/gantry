"""Measure the test results reader's memory on the named hostile shapes (#241).

    python tests/measure_results_memory.py [--shape N]... [--scale K] [--out DIR]

Runs from any folder. Each row's files are written in binary under --out (by
default a temporary folder, removed after), then read by
gantry.verification.read_results under tracemalloc. One line is printed and
flushed per row: shape, size, file MiB, outcome ("read", or the refusal's
unit or kind), peak MiB, held MiB, seconds, Python, expat, platform and load
average. A Markdown table of the same rows follows, then the three per-unit
figures (held bytes per test, per character and per ID).

The figures are tracemalloc's, not the process size. --scale K divides every
size and every limit by K: the suite builds each row at --scale 100.
docs/verification.md (## Memory) records a full run.
"""

import argparse
import gc
import itertools
import os
import platform
import pyexpat
import shutil
import string
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import NamedTuple

_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from gantry import verification as v  # noqa: E402
from gantry.config import quoted  # noqa: E402
from gantry.roots import directory_roots  # noqa: E402

MIB = 1024 * 1024
FULL_BYTES = 64 * MIB  # a full-size file: the reader's own file limit
WIDE = "\U0001d4c1"  # outside the BMP: a string holding one is stored at 4 bytes a character
BMP_WIDE = "一"  # expat refuses a name character outside the BMP; this one is 3 bytes in UTF-8
PER_UNIT = (540.8, 4.00, 158.7)  # held bytes per test, character, ID: the larger of 3.11 and 3.13 (#241)
PER_UNIT_TESTS = 2_000  # tests in each per-unit read
PER_UNIT_NAME = 20  # characters of each per-unit test's name, one of them WIDE
PER_UNIT_WIDER = 220  # the second name length: the per-character slope
PER_UNIT_IDS = (1, 9)  # IDs per test in the two per-ID reads: the per-ID slope
REPORT_ROOM = 400  # characters left for a row's few report entries when it is sized under a limit

TAIL = b"</testsuite>"


class Row(NamedTuple):
    shape: str
    size: str  # "full", "under", or with "-suffix" the shape's second file form
    files: tuple[bytes, ...]  # read in one read_results call, in this order
    expected: str  # "read" or the unit that refuses it, once the limits ship


def limits(scale=1):
    """(per file, per build) at a scale: the reader's own limits, each divided by `scale`."""
    return v.Limits(*(n // scale for n in v.FILE_LIMITS)), v.Limits(*(n // scale for n in v.RUN_LIMITS))


def _suite(parts, head=b"<testsuite>"):
    return head + b"".join(parts) + TAIL


def _case(name, *, file=None, values=(), classname=None):
    attrs = ("" if classname is None else f' classname="{classname}"') + f' name="{name}"'
    attrs += "" if file is None else f' file="{file}"'
    if not values:
        return f"<testcase{attrs}/>".encode()
    props = "".join(f'<property name="verifies" value="{value}"/>' for value in values)
    return f"<testcase{attrs}><properties>{props}</properties></testcase>".encode()


def _fill(unit, room):
    return max(0, room) // len(unit)


def _long(prefix, n, pad="x"):
    """A string of n characters: the prefix, one WIDE character, then padding."""
    return prefix + WIDE + pad * (n - len(prefix) - 1)


def _not_an_id(piece):
    return v.NOT_AN_ID.format(piece=quoted(piece))


# --- the shapes --------------------------------------------------------------------------


def shape1(scale):
    """Many short distinct tests: the issue's Reproduction (2,917,775 four-character names)."""
    file_limits, _ = limits(scale)
    names = ("".join(t) for t in itertools.product(string.ascii_letters + string.digits, repeat=4))
    full = _fill(b"x" * 23, FULL_BYTES // scale - 23)
    yield Row("1", "full", (_suite(_case(n) for n in itertools.islice(names, full)),), "tests")
    names = ("".join(t) for t in itertools.product(string.ascii_letters + string.digits, repeat=4))
    yield Row("1", "under", (_suite(_case(n) for n in itertools.islice(names, file_limits.tests)),), "read")


def shape2(scale):
    """About 6.1M bare entries of one test; under: one test's one-character-named entries."""
    head = f'<testsuite name="{WIDE}">'.encode()
    room = FULL_BYTES // scale - len(head) - len(TAIL)
    yield Row("2", "full", (_suite([b"<testcase/>"] * _fill(b"<testcase/>", room), head),), "read")
    entry = _case("a")
    yield Row("2", "under", (_suite([entry] * _fill(entry, room), head),), "read")


def _named(scale, *, suffix):
    """21 names of 3 MiB; with `suffix` the 3 MiB sit inside a [verifies: ...] suffix."""
    file_limits, _ = limits(scale)
    size = 3 * MIB // scale

    def name(i, n):
        if not suffix:
            return _long(f"{i:02d}", n)
        return f"{i:02d}[verifies: " + _long("", n - 15) + "]"

    count = (FULL_BYTES // scale) // (size + 40)
    full = _suite(_case(name(i, size)) for i in range(count))
    total = file_limits.characters - 1 - (REPORT_ROOM if suffix else 0)
    half = total // 2
    under = _suite(_case(name(i, n)) for i, n in enumerate((half, total - half)))
    tag = "-suffix" if suffix else ""
    return (Row("3", "full" + tag, (full,), "characters"), Row("3", "under" + tag, (under,), "read"))


def shape3(scale):
    """3 MiB names, then a second file with the 3 MiB inside a link suffix."""
    yield from _named(scale, suffix=False)
    yield from _named(scale, suffix=True)


def _id_case(i, ids_per_test, first):
    ids = " ".join(f"a:FR-{first + j}" for j in range(ids_per_test))
    return _case(f"t{i}{WIDE}", values=(f"{ids} {WIDE}",))


def shape4(scale):
    """As many tests of 256 distinct IDs as fit in the size limit; under: 390 tests (99,840 IDs)."""
    file_limits, _ = limits(scale)
    per = v.MAX_IDS_PER_CASE
    room, cases = FULL_BYTES // scale - len(_suite([])), []
    for i in itertools.count():
        case = _id_case(i, per, 100_000_000 + i * per)
        if len(case) > room:  # each case's real length: the names and IDs grow
            break
        room -= len(case)
        cases.append(case)
    full = _suite(cases)
    under = _suite(_id_case(i, per, 100_000_000 + i * per) for i in range(file_limits.ids // per))
    yield Row("4", "full", (full,), "IDs")
    yield Row("4", "under", (under,), "read")


def shape5(scale):
    """A 3 MiB file= on every entry, each its own test."""
    file_limits, _ = limits(scale)
    size = 3 * MIB // scale
    count = (FULL_BYTES // scale) // (size + 40)
    full = _suite(_case(f"t{i}", file=_long(f"{i:02d}", size, "f")) for i in range(count))
    total = file_limits.characters - 1 - 4  # two names of two characters
    half = total // 2
    under = _suite(_case(f"t{i}", file=_long(f"{i:02d}", n, "f")) for i, n in enumerate((half, total - half)))
    yield Row("5", "full", (full,), "characters")
    yield Row("5", "under", (under,), "read")


def shape6(scale):
    """100 entries of one test, each a different bad link, under a 620,000-character name."""
    file_limits, _ = limits(scale)
    pieces = [f"b{k:03d}" for k in range(v.REPORT_CAP)]

    def file(length):
        name = _long("", length, "n")
        return _suite(_case(name, values=(piece,)) for piece in pieces)

    # Under: each entry charges its name and value, and each listed entry its name and message.
    fixed = sum(len(p) + len(_not_an_id(p)) for p in pieces)
    under = (file_limits.characters - fixed) // (2 * len(pieces)) - 1
    yield Row("6", "full", (file(620_000 // scale),), "characters")
    yield Row("6", "under", (file(under),), "read")


def _run_files(scale, nfiles, *, report):
    """Files that together charge the build's three limits: wide names, distinct IDs,
    and with `report` 100 listed entries and one counted in each."""
    _, run_limits = limits(scale)
    tests, chars = run_limits.tests // nfiles, run_limits.characters // nfiles
    files = []
    for f in range(nfiles):
        bad = v.REPORT_CAP + 1 if report else 0
        cases = []
        for i in range(tests):
            name = f"{WIDE}{i}"
            value = f"a:FR-{1_000_000 + f * tests + i}" + (f" b{i}" if i < bad else "")
            cases.append([name, value])
        charged = sum(len(n) + len(val) for n, val in cases)
        charged += sum(len(cases[i][0]) + len(_not_an_id(f"b{i}")) for i in range(min(bad, v.REPORT_CAP)))
        spare = chars - charged
        assert spare >= 0, "a run file's fixed charge passes its share of the build's characters"
        padded = range(bad, tests)
        each, extra = divmod(spare, len(padded))
        for k, i in enumerate(padded):
            cases[i][0] += "w" * (each + (k < extra))
        files.append(_suite(_case(n, values=(val,)) for n, val in cases))
    return tuple(files)


def shape7(scale):
    """A build that spends all three of its limits at once: four files, each a full report."""
    _, run_limits = limits(scale)
    file_limits, _ = limits(scale)
    nfiles = run_limits.tests // file_limits.tests
    yield Row("7", "full", _run_files(scale, nfiles, report=True), "read")


def shape8(scale):
    """One test with 16 `verifies` values of 3.9 MiB, the first led by a space; then one
    test written 16 times with a 3.9 MiB link suffix."""
    file_limits, _ = limits(scale)
    size = 39 * MIB // 10 // scale

    def values(n):  # one piece, written 16 times: one report entry
        return tuple((" " if k == 0 else "") + _long("", n, "v") for k in range(16))

    under = (file_limits.characters - 1 - REPORT_ROOM) // 16 - 1
    yield Row("8", "full", (_suite([_case("t", values=values(size))]),), "characters")
    yield Row("8", "under", (_suite([_case("t", values=values(under))]),), "read")

    def suffixed(n):
        return _suite([_case("t[verifies: " + _long("", n - 13) + "]")] * 16)

    yield Row("8", "full-suffix", (suffixed(size),), "characters")
    yield Row("8", "under-suffix", (suffixed(under),), "read")


def names16(scale):
    """16 attribute names of 3.9 MiB in a BMP wide character: the names set and expat's pool."""
    size = (39 * MIB // 10 // scale - 16) // len(BMP_WIDE.encode())
    parts = [f'<x n{k:02d}{BMP_WIDE * size}="1"/>'.encode() for k in range(16)]
    yield Row("names16", "full", (_suite(parts),), "long-names")


def nested_names(scale):
    """255 elements nested under the root, each a distinct long ASCII name, left open: expat
    holds every open tag's name until the end, where the file is refused as not XML (#241
    final review). Closed, the end tags would halve the names."""
    depth = v.MAX_DEPTH - 1
    size = (FULL_BYTES // scale - 64) // depth - 2
    parts = [b"<" + (b"e%03d" % k) + b"x" * (size - 4) + b">" for k in range(depth)]
    yield Row("nested-names", "full", (b"<testsuite>" + b"".join(parts),), "long-names")


_ASCII = string.ascii_letters + string.digits
_TWO_BYTE = [chr(c) for c in itertools.chain(range(0x0100, 0x0131), range(0x0134, 0x013F), range(0x014A, 0x017F),
                                             range(0x0391, 0x03A2), range(0x03A3, 0x03CF), range(0x0410, 0x0450))]


def _attribute_names():
    """Distinct attribute names, short in characters and wide in storage."""
    yield from (chr(c) for c in range(0x4E00, 0x9FA6))
    yield from (a + b for a in _TWO_BYTE for b in _ASCII)
    yield from (a + b for a in _TWO_BYTE for b in _TWO_BYTE)
    yield from (a + b + c for a in _TWO_BYTE for b in _ASCII for c in _ASCII)


def _attribute_tag(size):
    """One start tag of `size` bytes at most, of distinct attribute names."""
    out, held = [b"<x"], 3
    for name in _attribute_names():
        piece = f' {name}=""'.encode()
        if held + len(piece) > size:
            break
        out.append(piece)
        held += len(piece)
    return b"".join(out) + b">"


def _comment_to(data, length):
    """`data` then a comment, together `length` bytes."""
    return data + b"<!--" + b"p" * (length - len(data) - 7) + b"-->"


def attr_tag(scale):
    """One tag of 5 MiB of distinct attribute names, started one byte past a 1 MiB slice so
    the tag cap sees it last (#241 red team): expat builds the whole tag's attribute table
    before a handler can count its names."""
    head = b"<testsuite>"
    start = v.FEED_BYTES // scale + 1
    data = _comment_to(head, start) + _attribute_tag(5 * MIB // scale - 2)
    room = FULL_BYTES // scale - len(data)
    pad = 3 * MIB // scale  # comments after the tag fill the file: its bytes are held while it is read
    data += b"".join(_comment_to(b"", min(pad, room - k)) for k in range(0, room - 6, pad))
    yield Row("attr-tag", "full", (data,), "names")


def names_and_tag(scale):
    """nested-names' open elements to 59 MiB, then attr-tag's tag (#241 red team): both
    costs at once, 528 MiB before names were bounded by length."""
    head = b"<testsuite>"
    start = 59 * MIB // scale + 1
    size = (2 ** 18 + 16) // scale  # just past a power of two, where expat's name pool costs most
    depth = min(v.MAX_DEPTH - 2, (start - len(head) - 600) // (size + 2))
    nested = b"".join(b"<" + (b"e%03d" % k) + b"x" * (size - 4) + b">" for k in range(depth))
    tag = _attribute_tag(min(FULL_BYTES // scale - start, 5 * MIB // scale - 2))
    yield Row("names-and-tag", "full", (_comment_to(head + nested, start) + tag,), "long-names")


def _limit_cases(scale):
    """Tests that spend the per-file limits on the costliest objects per test: a distinct
    one-character wide classname and file=, a wide name and a link suffix (#241 red team)."""
    file_limits, _ = limits(scale)
    n = file_limits.tests - file_limits.tests // 10_000
    each = file_limits.characters // n
    out = []
    for i in range(n):
        tail = f"[verifies:n{i % 10}:FR-{300 + i % 600}]"
        name = WIDE + "w" * (each - 3 - len(tail)) + tail
        out.append(f'<testcase classname="{chr(0x20000 + i)}" file="{chr(0x40000 + i)}" name="{name}"/>'.encode())
    return b"".join(out)


def limits_and_tag(scale):
    """The per-file limits spent, then attr-tag's tag (#241 red team, round 2): what a file
    holds when the tag arrives, and the tag's cost, in one file."""
    head = b"<testsuite>" + _limit_cases(scale)
    start = 59 * MIB // scale + 1
    pad = 3 * MIB // scale
    while start - len(head) > pad:
        head = _comment_to(head, len(head) + pad)
    yield Row("limits-and-tag", "full", (_comment_to(head, start) + _attribute_tag(5 * MIB // scale - 2),), "names")


def shared_open(scale):
    """250 open elements sharing one long name, then the per-file limits spent, then
    attr-tag's tag (#241 red team, round 2: 466.9 MiB when only distinct names counted)."""
    cases = _limit_cases(scale)
    start = 59 * MIB // scale + 1
    size = (start - 11 - len(cases) - 4096 // scale) // 250 - 2
    head = b"<testsuite>" + (b"<" + b"e" * size + b">") * 250 + cases
    yield Row("shared-open", "full", (_comment_to(head, start) + _attribute_tag(5 * MIB // scale - 2),), "long-names")


def bad_pieces(scale):
    """One property of two-character bad pieces, filling the per-file characters: what
    offering every bad piece to the report costs."""
    file_limits, _ = limits(scale)
    alphabet = string.ascii_lowercase
    pairs = itertools.cycle(a + b for a in alphabet for b in alphabet)
    count = (file_limits.characters - v.REPORT_CAP * 60 - 100) // 3  # room for the listed entries
    value = " ".join(itertools.islice(pairs, count)) + " " + WIDE
    yield Row("bad-pieces", "full", (_suite([_case("t", values=(value,))]),), "read")


def repeat_pieces(scale):
    """Two entries of one test with a long name, the second repeating the first's one bad
    piece: each repeat is identical to the listed entry, which compares the whole name
    unless the link has already listed it (#241 review: 85 s before that, at full size)."""
    name = _long("", 660_000 // scale, "n")
    repeats = " ".join(["z"] * (1_000_000 // scale))
    yield Row("repeat-pieces", "full", (_suite([_case(name, values=("z",)), _case(name, values=(repeats,))]),), "read")


def wide_held(scale):
    """A build spending its three limits on the costliest objects per unit (#241 review): a
    distinct one-character wide classname per test, a wide name, and one ID a test whose
    namespace is two characters, over four files."""
    file_limits, run_limits = limits(scale)
    nfiles = run_limits.tests // file_limits.tests
    tests, chars = run_limits.tests // nfiles, run_limits.characters // nfiles
    files = []
    for f in range(nfiles):
        cases = []
        for i in range(tests):
            value = f"n{i % 10}:FR-{300 + i % 600}"
            name = WIDE + "w" * (chars // tests - len(value) - 2)
            cases.append(_case(name, values=(value,), classname=chr(0x20000 + f * tests + i)))
        files.append(_suite(cases))
    yield Row("wide-held", "full", tuple(files), "read")


def spread(scale):
    """Shape 7's charge over 64 files: the per-file constant."""
    yield Row("spread", "full", _run_files(scale, 64, report=False), "read")


def own(scale):
    """Gantry's own results file, when a suite run has written it."""
    path = _REPO / "out" / "test-results" / "pytest.xml"
    if path.is_file() and scale == 1:  # a real file cannot be scaled
        yield Row("own", "full", (path.read_bytes(),), "read")


SHAPES = {"1": shape1, "2": shape2, "3": shape3, "4": shape4, "5": shape5, "6": shape6, "7": shape7,
          "8": shape8, "names16": names16, "nested-names": nested_names,
          "attr-tag": attr_tag, "names-and-tag": names_and_tag, "limits-and-tag": limits_and_tag,
          "shared-open": shared_open, "bad-pieces": bad_pieces,
          "repeat-pieces": repeat_pieces, "wide-held": wide_held, "spread": spread, "own": own}


# --- reading and measuring ----------------------------------------------------------------


def outcome(entry_message):
    """A refusal's short form: the unit a limit names, or the refusal's kind."""
    if entry_message is None:
        return "refused"
    for unit in ("tests", "characters", "IDs"):
        if entry_message.startswith("the results file holds more than") and entry_message.endswith(
                f" {unit}; it is not read"):
            return unit
        if f" {unit} (" in entry_message and "budget" in entry_message:
            return unit
    known = {v.TOO_LONG_TAG: "long-tag", v.TOO_BIG_TO_READ: "memory", v.TOO_DEEP: "deep",
             v.TOO_MANY_NAMES: "names", v.TOO_LONG_NAMES: "long-names", v.HAS_DTD: "dtd", v.NO_ROOT: "no-root"}
    if entry_message in known:
        return known[entry_message]
    return "not-xml" if entry_message.startswith("the results file is not well-formed") else "refused"


def results_outcome(results):
    said = {e.file: e.message for e in results.report if e.kind == "results_unreadable"}
    each = ["read" if run.read else outcome(said.get(run.file)) for run in results.runs]
    return each[0] if len(set(each)) == 1 else "/".join(each)


def write_files(files, out, stem):
    paths = []
    for n, data in enumerate(files):
        path = out / f"{stem}-{n}.xml"
        path.write_bytes(data)
        paths.append(path)
    return paths


def read(paths, out, scale=1):
    """read_results over `paths` in one call, under a fresh budget at `scale`."""
    file_limits, run_limits = limits(scale)
    files = tuple(v.ResultsFile(f"site.m.verification[{n}]", p) for n, p in enumerate(paths))
    return v.read_results(directory_roots([out]), files, "m", budget=v.Budget(run=run_limits, file=file_limits))


def measure(paths, out, scale=1):
    """(outcome, peak MiB, held MiB, seconds) of one read_results call under tracemalloc."""
    gc.collect()
    tracemalloc.start()
    try:
        base = tracemalloc.get_traced_memory()[0]
        start = time.perf_counter()
        results = read(paths, out, scale)
        seconds = time.perf_counter() - start
        current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return results_outcome(results), (peak - base) / MIB, (current - base) / MIB, seconds


def held_bytes(data, out, stem):
    """The bytes one file's read still holds while its result is alive."""
    (path,) = write_files((data,), out, stem)
    gc.collect()
    tracemalloc.start()
    try:
        base = tracemalloc.get_traced_memory()[0]
        results = read((path,), out)
        held = tracemalloc.get_traced_memory()[0] - base
    finally:
        tracemalloc.stop()
    assert results.runs[0].read, results.report
    return held


def per_unit(out):
    """Held bytes per test, per character and per ID: per test from PER_UNIT_TESTS tests of
    wide names (the widest storage, so an upper bound); per character and per ID as slopes."""
    n = PER_UNIT_TESTS

    def tests(length, ids):
        return _suite(_case(_long(f"{i}-", length), values=(" ".join(f"a:FR-{1_000_000 + i * 10 + j}"
                                                                     for j in range(ids)),))
                      for i in range(n))

    base = held_bytes(tests(PER_UNIT_NAME, PER_UNIT_IDS[0]), out, "unit-test")
    wider = held_bytes(tests(PER_UNIT_WIDER, PER_UNIT_IDS[0]), out, "unit-char")
    more = held_bytes(tests(PER_UNIT_NAME, PER_UNIT_IDS[1]), out, "unit-id")
    per_test = base / n
    per_char = (wider - base) / (n * (PER_UNIT_WIDER - PER_UNIT_NAME))
    per_id = (more - base) / (n * (PER_UNIT_IDS[1] - PER_UNIT_IDS[0]))
    return per_test, per_char, per_id


def environment():
    load = os.getloadavg()[0] if hasattr(os, "getloadavg") else float("nan")
    return (platform.python_version(), pyexpat.EXPAT_VERSION, f"{platform.system()} {platform.machine()}",
            f"{load:.2f}")


COLUMNS = ("shape", "size", "file MiB", "outcome", "peak MiB", "held MiB", "seconds", "Python", "expat",
           "platform", "load")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--shape", action="append", choices=list(SHAPES), help="a shape to run (default: all)")
    parser.add_argument("--scale", type=int, default=1, help="divide every size and limit by this")
    parser.add_argument("--out", type=Path, help="write the files here and keep them")
    args = parser.parse_args(argv)
    out = args.out or Path(tempfile.mkdtemp(prefix="gantry-measure-"))
    out.mkdir(parents=True, exist_ok=True)
    out = out.resolve()
    rows, unexpected = [], []
    v.MAX_NAME_CHARS //= args.scale  # a cap the rows reach, scaled with the limits
    try:
        print("\t".join(COLUMNS), flush=True)
        for key in args.shape or list(SHAPES):
            for row in SHAPES[key](args.scale):
                stem = f"{row.shape}-{row.size}"
                paths = write_files(row.files, out, stem)
                mib = sum(len(f) for f in row.files) / MIB
                shape, size, expected = row.shape, row.size, row.expected
                del row
                got, peak, held, seconds = measure(paths, out, args.scale)
                line = (shape, size, f"{mib:.1f}", got, f"{peak:.1f}", f"{held:.1f}", f"{seconds:.1f}",
                        *environment())
                print("\t".join(line), flush=True)
                rows.append(line)
                if got != expected:
                    unexpected.append(f"{shape} {size}: {got}, expected {expected}")
                if args.out is None:
                    for path in paths:
                        path.unlink()
        print()
        print("| " + " | ".join(COLUMNS) + " |")
        print("|" + "---|" * len(COLUMNS))
        for line in rows:
            print("| " + " | ".join(line) + " |")
        per_test, per_char, per_id = per_unit(out)
        print()
        print(f"held bytes per test: {per_test:.1f}")
        print(f"held bytes per character: {per_char:.2f}")
        print(f"held bytes per ID: {per_id:.1f}")
    finally:
        if args.out is None:
            shutil.rmtree(out, ignore_errors=True)
    for line in unexpected:
        print(f"unexpected outcome: {line}", file=sys.stderr)
    return 1 if unexpected else 0


if __name__ == "__main__":
    sys.exit(main())
