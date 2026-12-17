"""The test results reader and its verification links (#71).

A test names the requirement IDs it verifies inside its JUnit XML results
file: a testcase property named `verifies`, or a `[verifies: ...]` group that
ends the test's name. gantry/verification.py reads them; the traceability
matrix shows the states they decide (#73), and each worksite page shows them
(#74).
"""

import os
from typing import NamedTuple

import pytest

from gantry import verification as v
from gantry.config import quoted
from gantry.requirements import ReqId
from helpers_docs import markdown_text, section
from test_samples import ROOT

DOC = ROOT / "docs" / "verification.md"


def ids(*texts):
    out = []
    for text in texts:
        namespace, rest = text.split(":")
        code, number = rest.split("-")
        out.append(ReqId(namespace, code, int(number)))
    return tuple(out)


# --- the two link conventions, on the pure helpers (Task 4) ---------------------------


NO_COLON = "NEAR_MISS_NO_COLON"  # stands for v.NEAR_MISS_NO_COLON, read inside each test (#241)


def message(text):
    return getattr(v, NO_COLON) if text == NO_COLON else text


# raw name -> (shown name, the IDs the suffix gives, the bad pieces, empty, the name's problem)
NAME_ROWS = {
    "suffix": ("t [verifies: gantry:FR-12, gantry:UC-2]", "t", ids("gantry:FR-12", "gantry:UC-2"), (), False, None),
    "suffix-shown": ("t [verifies: a:FR-1]", "t", ids("a:FR-1"), (), False, None),
    "param-id": ("test_x[a-b]", "test_x[a-b]", None, None, None, None),
    "bare-id": ("t [verifies: FR-1]", "t", (), ("FR-1",), False, None),
    "leading-zero": ("t [verifies: gantry:FR-01]", "t", (), ("gantry:FR-01",), False, None),
    "near-miss-case": ("t [Verifies: gantry:FR-1]", "t [Verifies: gantry:FR-1]", None, None, None, v.NEAR_MISS),
    "empty-group": ("t [verifies:]", "t", (), (), True, None),
    "empty-piece": ("t [verifies: a:FR-1,,a:FR-2]", "t", ids("a:FR-1", "a:FR-2"), ("",), False, None),
    # Controls: not links, not reported.
    "bracket-inside": ("a]b [x]", "a]b [x]", None, None, None, None),
    "not-trailing": ("[verifies: a:FR-1] tail", "[verifies: a:FR-1] tail", None, None, None, None),
    "other-key": ("t[k: v]", "t[k: v]", None, None, None, None),
    "space-before-key": ("t [ verifies: a:FR-1]", "t [ verifies: a:FR-1]", None, None, None, v.NEAR_MISS),
    "space-after-key": ("t [verifies : a:FR-1]", "t [verifies : a:FR-1]", None, None, None, v.NEAR_MISS),
    # #241 edge 4: what follows `verifies` decides a near miss, colon or not.
    "near-miss-space": ("t [verifies a:FR-1]", "t [verifies a:FR-1]", None, None, None, v.NEAR_MISS),
    "near-miss-equals": ("t [verifies=a:FR-1]", "t [verifies=a:FR-1]", None, None, None, v.NEAR_MISS),
    "near-miss-title": ("t [Verifies: a:FR-1]", "t [Verifies: a:FR-1]", None, None, None, v.NEAR_MISS),
    "near-miss-nbsp": ("t [verifies\u00a0a:FR-1]", "t [verifies\u00a0a:FR-1]", None, None, None, v.NEAR_MISS),
    "near-miss-ideographic": ("t [verifies\u3000a:FR-1]", "t [verifies\u3000a:FR-1]", None, None, None, v.NEAR_MISS),
    "no-colon-space": ("t [verifies a]", "t [verifies a]", None, None, None, NO_COLON),
    "no-colon-equals": ("t [verifies=a]", "t [verifies=a]", None, None, None, NO_COLON),
    "no-colon-words": ("test_x[verifies the cookie is set]", "test_x[verifies the cookie is set]", None, None, None,
                       NO_COLON),
    # Plain names: pytest parameter IDs and words that only start like the key.
    "plain-bare-key": ("t [verifies]", "t [verifies]", None, None, None, None),
    "plain-key-dash": ("t[verifies-1]", "t[verifies-1]", None, None, None, None),
    "plain-key-letter": ("t[verifiesx]", "t[verifiesx]", None, None, None, None),
    "plain-other-word": ("t[verification]", "t[verification]", None, None, None, None),
    "plain-zero-width": ("t [verifies\u200ba:FR-1]", "t [verifies\u200ba:FR-1]", None, None, None, None),
}


@pytest.mark.verifies("gantry:FR-29")
@pytest.mark.parametrize("row", list(NAME_ROWS))
def test_links(row):
    """AC 1 on the pure helpers: the suffix convention, near misses and the shown name."""
    raw, shown, want_ids, want_bad, want_empty, problem = NAME_ROWS[row]
    got_shown, ids_text, got_problem = v.split_name(raw)
    assert (got_shown, got_problem) == (shown, message(problem))
    if want_ids is None:
        assert ids_text is None
        return
    said = []
    links = v.link_ids(ids_text, commas_only=True, on_bad=said.append)
    assert (links.ids, said, links.empty) == (want_ids, not_ids(want_bad), want_empty)


def not_ids(pieces):
    """The messages on_bad hears for these bad pieces, in order."""
    return [v.NOT_AN_ID.format(piece=quoted(piece)) for piece in pieces]


# property value -> (IDs, bad pieces, empty)
PROPERTY_ROWS = {
    "space": ("gantry:FR-12 gantry:UC-2", ids("gantry:FR-12", "gantry:UC-2"), (), False),
    "comma-and-bad": ("gantry:FR-1, oops", ids("gantry:FR-1"), ("oops",), False),
    "stray-separators": (" a:FR-1, ", ids("a:FR-1"), (), False),
    "repeat-once": ("a:FR-1 a:FR-1,a:FR-2", ids("a:FR-1", "a:FR-2"), (), False),
    "whitespace-only": (" \t ", (), (), True),
    "empty": ("", (), (), True),
}


@pytest.mark.verifies("gantry:FR-29")
@pytest.mark.parametrize("row", list(PROPERTY_ROWS))
def test_property_links(row):
    """The property convention: IDs separated by commas or whitespace, stray ones harmless."""
    text, want_ids, want_bad, want_empty = PROPERTY_ROWS[row]
    said = []
    links = v.link_ids(text, commas_only=False, on_bad=said.append)
    assert (links.ids, said, links.empty) == (want_ids, not_ids(want_bad), want_empty)


def test_too_many_ids_keeps_the_first_256():
    text = " ".join(f"a:FR-{n}" for n in range(1, 258))
    links = v.link_ids(text, commas_only=False, on_bad=pytest.fail)
    assert len(links.ids) == v.MAX_IDS_PER_CASE == 256
    assert links.ids[-1] == ReqId("a", "FR", 256)
    assert links.too_many is True
    assert v.link_ids("a:FR-1", commas_only=False, on_bad=pytest.fail).too_many is False


def test_bad_pieces_are_not_held():
    """#241 edge 1: link_ids keeps no sample of its bad pieces; it offers each to the report,
    in order, as a message of bounded length."""
    text = " ".join(f"bad{n}" for n in range(1000)) + " " + "x" * 5000
    said = []
    links = v.link_ids(text, commas_only=False, on_bad=said.append)
    assert len(said) == 1001
    assert said[0] == v.NOT_AN_ID.format(piece="'bad0'")
    assert said[-1] == v.TOO_LONG_ID.format(piece=quoted("x" * v.MAX_PIECE_SHOWN + "..."))
    assert set(links._fields) == {"ids", "empty", "too_many"}
    assert not hasattr(v, "MAX_BAD_KEPT")
    longest = max(len(v.NOT_AN_ID), len(v.TOO_LONG_ID)) + len(quoted("\U0010ffff" * v.MAX_PIECE_SHOWN + "..."))
    wide = []
    v.link_ids("\U0010ffff" * 5000 + " " + "\U0010ffff" * 150, commas_only=False, on_bad=wide.append)
    assert len(wide) == 2 and all(len(message) <= longest for message in wide)


@pytest.mark.verifies("gantry:FR-29")
def test_ids_up_to_200_characters_are_read():
    """#241 edge 5: MAX_ID_CHARS, not the display cut, bounds a piece the parser sees. MAX_DIGITS
    caps an ID's number, so a long ID has a long namespace."""
    assert (v.MAX_ID_CHARS, v.MAX_PIECE_SHOWN) == (200, 80)
    longer, longest = "n" * 76 + ":FR-1", "m" * 195 + ":FR-1"
    assert (len(longer), len(longest)) == (81, 200)
    said = []
    links = v.link_ids(f"{longer}, {longest}", commas_only=True, on_bad=said.append)
    assert (links.ids, said) == (ids(longer, longest), [])
    past = "p" * 196 + ":FR-1"
    links = v.link_ids(past, commas_only=False, on_bad=said.append)
    assert links.ids == ()
    assert said == [f"{quoted('p' * 80 + '...')} is longer than 200 characters; it is not read as an ID"]
    assert v.TOO_LONG_ID == "{piece} is longer than 200 characters; it is not read as an ID"


@pytest.mark.verifies("gantry:FR-29", "gantry:QA-5")
def test_a_200_character_id_is_page_safe(tmp_path):
    """#241 edge 5: a 200-character ID that names nothing reaches the matrix whole, escaped.
    Cutting an ID for display is #73's and #74's."""
    from page_safety import assert_page_safe
    from test_rtm import fx, page_of

    rid = "z" * 195 + ":FR-1"
    for sub in ("r", "fx"):
        (tmp_path / sub).mkdir()
    sr = results(tmp_path / "r", suite(f'<testcase classname="c" name="t [verifies: {rid}]"><failure/></testcase>'))
    assert [case.ids for case in sr.cases] == [ids(rid)]
    page = page_of(fx(tmp_path / "fx", verification={"a": sr._replace(site="a")}))
    assert rid in page
    assert_page_safe(page, [rid])


def test_every_old_near_miss_is_still_one():
    """#241 edge 4: each group the old rule reported (its key `verifies` once stripped and
    case-folded) is still a near miss with NEAR_MISS."""
    cases = ("verifies", "VERIFIES", "Verifies", "vErIfIeS", "verifie\u017f")
    spaces = ("", " ", "\t", "  ", "\u00a0")
    checked = 0
    for word in cases:
        for left in spaces:
            for right in spaces:
                key = left + word + right
                if key == "verifies" or key.strip().casefold() != "verifies":
                    continue
                assert v.split_name(f"t [{key}: a:FR-1]")[2] == v.NEAR_MISS, repr(key)
                checked += 1
    assert checked >= 100
    assert v.NEAR_MISS_NO_COLON == (
        "a trailing [verifies ...] group with no ':' after 'verifies' is not read as a link")


def test_a_hostile_name_returns():
    """split_name uses no regex: a 1 MiB name of '[' returns at once."""
    raw = "[" * (1 << 20)
    assert v.split_name(raw) == (raw, None, None)
    raw = "t " + "[" * (1 << 20) + "verifies: a:FR-1]"
    shown, ids_text, problem = v.split_name(raw)
    assert (shown, ids_text, problem) == ("t " + "[" * ((1 << 20) - 1), " a:FR-1", None)


def test_messages():
    assert v.NOT_AN_ID.format(piece=quoted("oops")) == "'oops' is not a full ID (<namespace>:<code>-<n>)"
    assert v.NO_IDS == "the verifies link names no ID"
    assert v.NEAR_MISS == "a trailing bracket group whose key is not exactly 'verifies' is not read as a link"
    assert v.TOO_MANY_IDS == "the verifies link names more than 256 IDs; the rest are not read"
    assert v.REPORT_KINDS == ("results_unreadable", "malformed_verifies", "duplicate_test", "unlinked_error")


def test_doc_states_the_link_rules():
    text = section(markdown_text(DOC), "## Linking a test")
    assert text is not None
    for phrase in ("property named `verifies`", "[verifies: ", "exactly `verifies`", "merged",
                   "requirements-format.md", "up to 200 characters", "not cut", "`[verifies a:FR-1]`",
                   "`[verifies=a:FR-1]`", "`[verifies a]`", "`[verifies-1]`", "no colon after"):
        assert phrase in text, phrase


# --- reading one results file (Task 5) ---------------------------------------------------

FIXTURES = ROOT / "tests" / "fixtures" / "verification"
KEY = "site.s.verification[2]"


def read_text(tmp_path, text, *, name="r.xml"):
    path = tmp_path / name
    path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
    return read_path(tmp_path, path)


class OneFile(NamedTuple):
    """read_results' result for one file, as that file's run, tests and report."""

    run: v.RunFacts
    cases: tuple
    report: tuple


def read_path(tmp_path, path):
    from gantry.roots import directory_roots

    got = v.read_results(directory_roots([tmp_path]), (v.ResultsFile(KEY, path),), "s", budget=v.Budget())
    assert len(got.runs) == 1
    return OneFile(got.runs[0], got.cases, got.report)


def suite(*cases, attrs=""):
    return f"<testsuites><testsuite name=\"x\"{attrs}>" + "".join(cases) + "</testsuite></testsuites>"


def by_name(read):
    return {case.name: case for case in read.cases}


@pytest.mark.verifies("gantry:FR-30")
def test_outcomes(tmp_path):
    """AC 2: each outcome is read from the case's own children; the worst wins."""
    read = read_text(tmp_path, suite(
        '<testcase classname="c" name="f"><failure message="m">x</failure></testcase>',
        '<testcase classname="c" name="e"><error/></testcase>',
        '<testcase classname="c" name="s"><skipped/></testcase>',
        '<testcase classname="c" name="p"/>',
        '<testcase classname="c" name="fe"><failure/><error/></testcase>',
        '<testcase classname="c" name="deep"><x><y><failure/></y></x></testcase>',
    ))
    got = {name: case.outcome for name, case in by_name(read).items()}
    assert got == {"f": "failed", "e": "errored", "s": "skipped", "p": "passed", "fe": "errored", "deep": "passed"}
    assert [(e.kind, e.name) for e in read.report] == [("unlinked_error", "e"), ("unlinked_error", "fe")]
    assert v.OUTCOMES == ("errored", "failed", "skipped", "passed")


@pytest.mark.verifies("gantry:EI-11")
def test_shapes(tmp_path):
    """AC 2: Node's testcases directly under <testsuites>, two nested suites, a lone suite."""
    node = read_path(FIXTURES, FIXTURES / "node_shape.xml")
    assert [(c.classname, c.name, c.outcome, c.ids) for c in node.cases] == [
        ("test", "the lamp is lit", "passed", ids("lighthouse:FR-1")),
        ("test", "the lamp turns", "failed", ids("lighthouse:FR-2")),
    ]
    nested = read_text(tmp_path, '<testsuites><testsuite><testsuite><testcase name="n"/></testsuite></testsuite></testsuites>')
    assert [c.name for c in nested.cases] == ["n"]
    lone = read_text(tmp_path, '<testsuite name="x"><testcase classname="c" name="t"/></testsuite>', name="l.xml")
    assert [(c.classname, c.name) for c in lone.cases] == [("c", "t")]


def _missing(tmp_path):
    return tmp_path / "absent.xml", "the results file does not exist"


def _directory(tmp_path):
    (tmp_path / "d.xml").mkdir()
    return tmp_path / "d.xml", "the results file is not a file"


def _not_utf8(tmp_path):
    (tmp_path / "r.xml").write_bytes(b"<testsuites>\xff</testsuites>")
    return tmp_path / "r.xml", "the results file is not valid UTF-8 at byte 12"


def _malformed(tmp_path):
    (tmp_path / "r.xml").write_bytes(b"<testsuites><testcase></testsuites>")
    return tmp_path / "r.xml", "the results file is not well-formed XML: mismatched tag (line 1, column 25)"


def _dtd(tmp_path):
    (tmp_path / "r.xml").write_bytes(b'<?xml version="1.0"?><!DOCTYPE t [<!ENTITY a "x">]><testsuites>&a;</testsuites>')
    return tmp_path / "r.xml", v.HAS_DTD


def _other_root(tmp_path):
    (tmp_path / "r.xml").write_bytes(b'<report><testcase name="t"/></report>')
    return tmp_path / "r.xml", v.NO_ROOT


def _error_after_ten(tmp_path):
    body = "<testsuites>" + '<testcase name="t"/>' * 10 + "<bad"
    (tmp_path / "r.xml").write_bytes(body.encode())
    return tmp_path / "r.xml", None


REFUSALS = {"missing": _missing, "directory": _directory, "not_utf8": _not_utf8, "malformed": _malformed,
            "dtd": _dtd, "other_root": _other_root, "error_after_ten": _error_after_ten}


@pytest.mark.verifies("gantry:FR-30")
@pytest.mark.parametrize("row", list(REFUSALS))
def test_refusals(tmp_path, row):
    """AC 3: each refusal is one results_unreadable entry and nothing else; none raises."""
    path, reason = REFUSALS[row](tmp_path)
    read = read_path(tmp_path, path)
    assert read.cases == ()
    assert read.run == v.RunFacts(KEY, False, None, None, None)
    assert [(e.site, e.file, e.kind) for e in read.report] == [("s", KEY, "results_unreadable")]
    if reason is not None:
        assert read.report[0].message == reason
    else:
        assert read.report[0].message.startswith("the results file is not well-formed XML: ")


@pytest.mark.verifies("gantry:FR-30")
def test_too_large_is_refused_without_opening(tmp_path):
    from test_roots import recording, touched

    path = tmp_path / "big.xml"
    with open(path, "wb") as handle:
        handle.truncate(v.MAX_RESULTS_BYTES + 1)
    with recording() as record:
        read = read_path(tmp_path, path)
        opened = [p for e, p in touched(record, path) if e == "open"]
    assert opened == []
    assert [e.message for e in read.report] == ["the results file is larger than 67108864 bytes"]
    assert read.cases == () and read.run.read is False


BILLION_LAUGHS = (
    '<?xml version="1.0"?>\n<!DOCTYPE lolz [\n<!ENTITY lol "lol">\n'
    + "".join(f'<!ENTITY lol{n} "{("&lol" + str(n - 1) + ";") * 10 if n > 1 else "&lol;" * 10}">\n'
              for n in range(1, 10))
    + "]>\n<testsuites><testcase name=\"&lol9;\"/></testsuites>\n"
)


@pytest.mark.verifies("gantry:FR-30")
def test_billion_laughs_is_refused_without_expanding(tmp_path, monkeypatch):
    """AC 3: the DOCTYPE stops the parse before any entity is declared, let alone expanded."""
    calls = []
    real = v._on_entity_decl

    def spy(*args):
        calls.append(args)
        return real(*args)

    monkeypatch.setattr(v, "_on_entity_decl", spy)
    read = read_text(tmp_path, BILLION_LAUGHS)
    assert [e.message for e in read.report] == [v.HAS_DTD]
    assert calls == []
    assert read.cases == ()


def test_declared_encoding_is_ignored(tmp_path):
    """D6: the bytes must be UTF-8 whatever the declaration says."""
    text = '<?xml version="1.0" encoding="ISO-8859-1"?><testsuites><testcase name="café"/></testsuites>'
    read = read_text(tmp_path, text.encode("utf-8"))
    assert [c.name for c in read.cases] == ["café"]


def test_bom_is_read(tmp_path):
    read = read_text(tmp_path, b'\xef\xbb\xbf<testsuites><testcase name="t"/></testsuites>')
    assert [c.name for c in read.cases] == ["t"]


def peak_of(call):
    """(result, peak MiB) of `call` under tracemalloc, which must not already be tracing."""
    import tracemalloc

    assert not tracemalloc.is_tracing()
    tracemalloc.start()
    try:
        base = tracemalloc.get_traced_memory()[0]
        got = call()
        peak = tracemalloc.get_traced_memory()[1] - base
    finally:
        tracemalloc.stop()
    return got, peak / (1024 * 1024)


@pytest.mark.verifies("gantry:FR-30")
def test_reading_holds_no_decoded_text(tmp_path):
    """#241 D1: expat is fed the file's own bytes, so no decoded copy of an 8 MiB file (at 4
    bytes a character, for its one character outside the BMP) is ever held."""
    body = b"x" * (8 * 1024 * 1024)
    path = tmp_path / "r.xml"
    path.write_bytes('<testsuite name="\U0001d4c1"><system-out>'.encode() + body + b"</system-out></testsuite>")
    del body
    got, peak = peak_of(lambda: results_of(tmp_path, path))
    assert got.runs[0].read is True
    assert peak < 24, peak


def results_of(tmp_path, *paths):
    from gantry.roots import directory_roots

    files = tuple(v.ResultsFile(f"site.s.verification[{n}]", p) for n, p in enumerate(paths, 1))
    return v.read_results(directory_roots([tmp_path]), files, "s", budget=v.Budget())


SPLIT_NAMES = ("caf\u00e9", "\u4e00\u4e8c\u4e09", "\U0001d4c1\U0001d4c2", "a\u00e9\u4e00\U0001d4c1z")


def test_a_character_split_across_two_feeds_is_read(tmp_path, monkeypatch):
    """#241 D1: a feed of 7 bytes cuts two-, three- and four-byte characters; expat reads them
    as it does whole, and a parse error after non-ASCII text names the same place as at the
    base commit (recorded there)."""
    text = "<testsuites>" + "".join(f'<testcase name="{n}"/>' for n in SPLIT_NAMES) + "</testsuites>"
    shipped = [c.name for c in read_text(tmp_path, text).cases]
    assert shipped == list(SPLIT_NAMES)
    monkeypatch.setattr(v, "FEED_BYTES", 7)
    assert [c.name for c in read_text(tmp_path, text, name="small.xml").cases] == shipped
    bad = '<testsuite><testcase name="\u00e9\u4e00\U0001d4c1"/>\n\u00e9\u4e00\U0001d4c1 <&</testsuite>'
    assert [e.message for e in read_text(tmp_path, bad, name="bad.xml").report] == [
        "the results file is not well-formed XML: not well-formed (invalid token) (line 2, column 6)"]


@pytest.mark.verifies("gantry:FR-30")
def test_a_non_ascii_tag_cap_is_checked_per_byte_slice(tmp_path):
    """#241 D1: the tag cap is checked between byte slices, so one tag of about 5.6 MB of
    four-byte characters is refused (a slice of 1M characters once let it through)."""
    message = "\U0001d4c1" * 1_400_000
    text = f'<testsuite><testcase name="t"><failure message="{message}"/></testcase></testsuite>'
    assert len(text.encode()) > 5_600_000
    assert [e.message for e in read_text(tmp_path, text).report] == [v.TOO_LONG_TAG]


@pytest.mark.verifies("gantry:FR-30")
def test_expat_out_of_memory_is_unreadable_as_too_big(tmp_path, monkeypatch):
    """#241 final review: expat allocates its own memory, and when that fails it reports
    XML_ERROR_NO_MEMORY as an ExpatError, not a MemoryError. The file is TOO_BIG_TO_READ,
    not "not well-formed XML"; file 2 is read."""
    from xml.parsers import expat

    real, made = v.ParserCreate, []

    class OutOfMemory:
        def Parse(self, data, final=False):
            error = expat.ExpatError(expat.ErrorString(expat.errors.codes[expat.errors.XML_ERROR_NO_MEMORY]))
            error.code, error.lineno, error.offset = expat.errors.codes[expat.errors.XML_ERROR_NO_MEMORY], 1, 0
            raise error

    def first_fails(*args):
        made.append(1)
        return OutOfMemory() if len(made) == 1 else real(*args)

    monkeypatch.setattr(v, "ParserCreate", first_fails)
    one, two = tmp_path / "one.xml", tmp_path / "two.xml"
    for path in (one, two):
        path.write_bytes(b'<testsuites><testcase name="t"/></testsuites>')
    got = results_of(tmp_path, one, two)
    assert [run.read for run in got.runs] == [False, True]
    assert [(e.file, e.message) for e in got.report] == [("site.s.verification[1]", v.TOO_BIG_TO_READ)]


@pytest.mark.verifies("gantry:FR-30")
@pytest.mark.parametrize("where", ["gantry.roots.read_bytes_confined", "gantry.roots.read_utf8_bytes_confined"])
def test_memory_error_in_the_read_is_unreadable(tmp_path, monkeypatch, where):
    """#241: the read and its UTF-8 check are inside the memory guard: file 1 is unreadable,
    file 2 is read."""
    import importlib

    module, name = where.rsplit(".", 1)
    real = getattr(importlib.import_module(module), name, None)
    calls = []

    def first_fails(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise MemoryError
        return real(*args, **kwargs)

    monkeypatch.setattr(where, first_fails, raising=False)
    one, two = tmp_path / "one.xml", tmp_path / "two.xml"
    for path in (one, two):
        path.write_bytes(b'<testsuites><testcase name="t"/></testsuites>')
    got = results_of(tmp_path, one, two)
    assert [run.read for run in got.runs] == [False, True]
    assert [(e.file, e.message) for e in got.report] == [("site.s.verification[1]", v.TOO_BIG_TO_READ)]
    assert [c.file for c in got.cases] == ["site.s.verification[2]"]


EPOCH = 1768809600  # 2026-01-19T08:00:00Z


def facts(tmp_path, text, *, mtime=EPOCH, name="r.xml"):
    path = tmp_path / name
    path.write_bytes(text.encode("utf-8"))
    os.utime(path, (mtime, mtime))
    read = read_path(tmp_path, path)
    assert read.run.read is True and read.run.file == KEY
    return read.run


@pytest.mark.verifies("gantry:FR-30")
def test_run_facts(tmp_path, monkeypatch):
    """AC 6: the earliest timestamp as written, an unzoned one marked, else the file's mtime."""
    zoned = facts(tmp_path, suite(attrs=' timestamp="2026-01-19T08:00:00+01:00"'))
    assert (zoned.time, zoned.time_source) == ("2026-01-19T08:00:00+01:00", "timestamp")
    unzoned = facts(tmp_path, suite(attrs=' timestamp="2026-01-19T08:05:00"'))
    assert (unzoned.time, unzoned.time_source) == ("2026-01-19T08:05:00", "timestamp_no_zone")
    two = ('<testsuites><testsuite timestamp="2026-01-19T07:30:00"/>'
           '<testsuite timestamp="2026-01-19T08:00:00+01:00"/></testsuites>')
    earlier = facts(tmp_path, two)  # 07:00Z beats 07:30 read as UTC
    assert (earlier.time, earlier.time_source) == ("2026-01-19T08:00:00+01:00", "timestamp")
    tie = ('<testsuites><testsuite timestamp="2026-01-19T08:00:00+00:00"/>'
           '<testsuite timestamp="2026-01-19T09:00:00+01:00"/></testsuites>')
    assert facts(tmp_path, tie).time == "2026-01-19T08:00:00+00:00"
    none = facts(tmp_path, suite())
    assert (none.time, none.time_source) == ("2026-01-19T08:00:00+00:00", "file_mtime")
    unparseable = facts(tmp_path, suite(attrs=' timestamp="yesterday"'))
    assert (unparseable.time, unparseable.time_source) == ("2026-01-19T08:00:00+00:00", "file_mtime")
    assert v.TIME_SOURCES == ("timestamp", "timestamp_no_zone", "file_mtime")

    top = facts(tmp_path, '<testsuites><properties><property name="commit" value=" abc123 "/></properties>'
                          '<testsuite/></testsuites>')
    assert top.commit == "abc123"
    inner = facts(tmp_path, suite('<testcase name="t"><properties><property name="commit" value="nope"/>'
                                  '</properties></testcase>',
                                  ) .replace('<testsuite name="x">', '<testsuite name="x"><properties>'
                                             '<property name="commit" value="def456"/></properties>'))
    assert inner.commit == "def456"
    in_case = facts(tmp_path, suite('<testcase name="t"><properties><property name="commit" value="nope"/>'
                                    '</properties></testcase>'))
    assert in_case.commit is None
    for value in ("c" * 201, "a&#9;b", "a&#127;b", "   "):
        dropped = facts(tmp_path, f'<testsuites><properties><property name="commit" value="{value}"/>'
                                  "</properties></testsuites>")
        assert dropped.commit is None, value
    assert facts(tmp_path, f'<testsuites><properties><property name="commit" value="{"c" * 200}"/>'
                           "</properties></testsuites>").commit == "c" * 200

    import types

    for huge in (4e11, 1e20, -1e20):
        monkeypatch.setattr(v, "stat_confined", lambda *a, huge=huge, **k: types.SimpleNamespace(st_mtime=huge))
        out_of_range = facts(tmp_path, suite())
        assert (out_of_range.time, out_of_range.time_source) == (None, None), huge

    def denied(*args, **kwargs):
        raise PermissionError(13, "x")

    monkeypatch.setattr(v, "stat_confined", denied)
    assert facts(tmp_path, suite()).time is None


TIMESTAMP_ROWS = {
    # value as written in the attribute (newlines as character references: a literal one reads as a space)
    # -> kept as written (True), or not kept: the run time is the file's mtime
    "date-only": ("2026-12-09", False),
    "week-date": ("2026-W50-3T10:00", False),
    "basic-form": ("20261209T100000", False),
    "newline-separator": ("2026-12-09&#10;10:00:00", False),
    "rtl-override-separator": ("2026-12-09\u202e10:00:00", False),
    "trailing-newline": ("2026-12-09T10:00:00&#10;", False),
    "arabic-indic-digits": ("\u0662\u0660\u0662\u0666-12-09T10:00:00", False),
    "month-13": ("2026-13-09T10:00:00", False),
    "zoned": ("2026-01-19T08:00:00+00:00", True),
    "no-zone": ("2026-01-19T08:05:00", True),
    "long-fraction": ("2026-01-19T08:00:00.1234567+0000", True),
    "short-zone": ("2026-01-19T08:00:00+00", True),
    "z-zone": ("2026-01-19T08:00:00Z", True),
    "space-separator": ("2026-01-19 08:00:00", True),
}


@pytest.mark.verifies("gantry:FR-30")
@pytest.mark.parametrize("row", list(TIMESTAMP_ROWS))
def test_only_the_extended_form_is_a_timestamp(tmp_path, row):
    """#241 edge 3: a timestamp is kept only in the extended calendar form pytest and bats
    write, with ASCII digits, that fromisoformat also accepts."""
    written, kept = TIMESTAMP_ROWS[row]
    assert v._TIMESTAMP.pattern == (r"\A[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?"
                                    r"(Z|[+-][0-9]{2}(:?[0-9]{2})?)?\Z")  # the issue's, byte for byte
    run = facts(tmp_path, suite(attrs=f' timestamp="{written}"'))
    if kept:
        assert run.time == written and run.time_source in ("timestamp", "timestamp_no_zone")
    else:
        assert (run.time, run.time_source) == ("2026-01-19T08:00:00+00:00", "file_mtime")


@pytest.mark.verifies("gantry:FR-30")
def test_a_rejected_commit_does_not_latch(tmp_path):
    """#241 edge 6: the first commit property that is kept wins; a rejected one does not."""
    def commit(*values):
        props = "".join(f'<property name="commit" value="{value}"/>' for value in values)
        return facts(tmp_path, f"<testsuites><properties>{props}</properties><testsuite/></testsuites>").commit

    for rejected in ("", "c" * 201, "a&#9;b"):
        assert commit(rejected, "good1") == "good1", rejected
    assert commit("first", "second") == "first"


def test_a_commit_that_is_not_printable_is_not_kept(tmp_path):
    """A C1 control or a format character is no more shown than a C0 control (quality pass)."""
    def commit(value):
        text = (f'<testsuites><testsuite><properties><property name="commit" value="{value}"/>'
                '</properties><testcase name="t"/></testsuite></testsuites>')
        return read_text(tmp_path, text).run.commit

    for bad in ("ab&#x85;cd", "ab&#x9b;cd", "ab&#x202e;cd", "ab&#x2028;cd", "ab&#x7f;cd", "ab&#x9;cd"):
        assert commit(bad) is None, bad
    assert commit(" abc 123 ") == "abc 123"


MARK = "planted-marker-7f3a"


@pytest.mark.verifies("gantry:FR-30")
def test_nothing_else_survives(tmp_path):
    """AC 6: no hostname, failure text or message, captured output or file= is kept."""
    text = (f'<testsuites><testsuite name="x" hostname="{MARK}h">'
            f'<testcase classname="c" name="t" file="/abs/{MARK}f.py">'
            f'<failure message="{MARK}m">{MARK}t</failure>'
            f"<system-out>{MARK}o</system-out><system-err>{MARK}e</system-err></testcase>"
            f'<testcase classname="c" name="shown-{MARK}"/>'
            f"<system-out>{MARK}o2</system-out></testsuite></testsuites>")
    read = read_text(tmp_path, text)
    output = repr(read)
    assert f"shown-{MARK}" in output  # the control: a test name is kept
    assert MARK not in output.replace(f"shown-{MARK}", "")
    assert all(MARK not in repr(entry) for entry in read.report)


def nested(depth):
    """A testcase `depth` elements deep: the root, depth - 2 wrappers, the testcase."""
    return "<testsuites>" + "<x>" * (depth - 2) + '<testcase name="t"/>' + "</x>" * (depth - 2) + "</testsuites>"


def test_nesting_at_the_cap_is_read(tmp_path):
    read = read_text(tmp_path, nested(v.MAX_DEPTH))
    assert [c.name for c in read.cases] == ["t"] and read.report == ()


def test_nesting_past_the_cap_is_refused(tmp_path):
    read = read_text(tmp_path, nested(v.MAX_DEPTH + 1))
    assert [e.message for e in read.report] == [v.TOO_DEEP]
    assert read.cases == ()


def names(count):
    """A file using `count` distinct element names, the root included."""
    return "<testsuites>" + "".join(f"<e{n}/>" for n in range(count - 1)) + "</testsuites>"


def test_too_many_names_is_refused(tmp_path):
    assert read_text(tmp_path, names(v.MAX_NAMES)).report == ()
    read = read_text(tmp_path, names(v.MAX_NAMES + 1), name="many.xml")
    assert [e.message for e in read.report] == [v.TOO_MANY_NAMES]


@pytest.mark.verifies("gantry:FR-30")
@pytest.mark.parametrize("where", ["elements", "attributes"])
def test_long_names_are_refused(tmp_path, where):
    """#241 red team: distinct names past MAX_NAME_CHARS in all are refused; a name seen
    again charges nothing, and names exactly at the limit are read."""
    def text(total):
        room = total - len("testsuites")  # the root's name counts too
        long = [f"n{k}" + "x" * (room // 4 - 2) for k in range(4)]
        long[-1] += "x" * (room - sum(map(len, long)))
        if where == "elements":
            body = "".join(f"<{n}/>" for n in long * 3)
        else:
            body = "".join("<e " + " ".join(f'{n}=""' for n in long) + "/>" for _ in range(3))
        return "<testsuites>" + body + "</testsuites>"

    extra = 1 if where == "attributes" else 0  # the element `e` is a name too
    at = read_text(tmp_path, text(v.MAX_NAME_CHARS - extra))
    assert at.report == ()
    past = read_text(tmp_path, text(v.MAX_NAME_CHARS - extra + 1), name="past.xml")
    assert [e.message for e in past.report] == [v.TOO_LONG_NAMES]


@pytest.mark.verifies("gantry:FR-30")
def test_names_on_a_known_element_and_open_names_are_charged(tmp_path):
    """#241 red team, round 2: a known element's new attribute names are counted
    against both name caps; a name seen again charges nothing; and the names of the
    elements open at once count, repeats included, while closed ones do not."""
    def refused(body):
        return [e.message for e in read_text(tmp_path, "<testsuites>" + body + "</testsuites>").report]

    long = "a" * 400_000
    # A known element `e` brings, in a later tag, new attribute names past each cap.
    assert refused("<e/><e " + " ".join(f'n{k}=""' for k in range(v.MAX_NAMES)) + "/>") == [v.TOO_MANY_NAMES]
    assert refused(f'<e/><e {long}1="" {long}2="" {long}3=""/>') == [v.TOO_LONG_NAMES]
    # Seen long names cost nothing again: one new short name with them is read.
    room = v.MAX_NAME_CHARS - len("testsuites") - len("e") - 2 * len(long) - 2
    assert refused(f'<e {long}1="" {long}2=""/><e {long}1="" {long}2="" {"b" * room}=""/>') == []
    # One name, open 3 deep, holds 3 times its length; the same name closed each time does not.
    shared = "x" * 300_000
    assert refused(f"<{shared}><{shared}><{shared}></{shared}></{shared}></{shared}>") == []
    assert refused(f"<{shared}><{shared}><{shared}><{shared}></{shared}></{shared}></{shared}></{shared}>") == [
        v.TOO_LONG_NAMES]
    assert refused(f"<{shared}/>" * 10) == []


def test_one_oversized_tag_is_refused_before_it_is_parsed(tmp_path, monkeypatch):
    """Final review: one start tag of many distinct attribute names is refused
    before expat completes it, so its names are never interned."""
    monkeypatch.setattr(v, "FEED_BYTES", 512)
    monkeypatch.setattr(v, "MAX_TAG_BYTES", 4096)
    seen = []
    real_start = v._Parse.start

    def start(self, name, attrs):
        seen.append(name)
        return real_start(self, name, attrs)

    monkeypatch.setattr(v._Parse, "start", start)
    big = "<testsuites " + "".join(f'a{n}="" ' for n in range(1000)) + "/>"
    got = read_text(tmp_path, big)
    assert (got.run.read, got.cases) == (False, ())
    assert [(e.kind, e.message) for e in got.report] == [("results_unreadable", v.TOO_LONG_TAG)]
    assert seen == []
    # Controls: long text, CDATA and many small tags are not one long tag.
    seen.clear()
    long_text = suite('<testcase name="t"><system-out>' + "x" * 20000 + "</system-out></testcase>",
                      '<testcase name="u"><system-err><![CDATA[' + "y" * 20000 + "]]></system-err></testcase>",
                      *(f'<testcase name="c{n}"/>' for n in range(500)))
    got = read_text(tmp_path, long_text, name="ok.xml")
    assert got.run.read and len(got.cases) == 502 and got.report == ()
    assert v.TOO_LONG_TAG == "the results file holds a tag or comment longer than 4 MiB; it is not read"
    assert "one tag or comment longer than 4 mib" in " ".join(section(markdown_text(DOC), "## Refusals").split()).lower()


def test_a_long_tag_deep_in_a_file_is_read_at_the_shipped_caps(tmp_path):
    """Red-team: expat 2.6+ defers a long tag's reparse and then reports no
    position (-1), which the cap once read as 0. A tag under 4 MiB deep in a
    file, with entries after it, is read at any offset; one over 5 MiB is not."""
    mib = 1024 * 1024
    entry = '<testcase name="t"/>'

    def file_with(tag_bytes, shift):
        return ("<testsuites>" + " " * shift + entry * (5 * mib // len(entry))
                + '<testcase name="big"><failure message="' + "m" * tag_bytes + '"/></testcase>'
                + entry * (2 * mib // len(entry)) + "</testsuites>")

    for shift in (0, 333_333, 777_777):  # each refused before the fix
        got = read_text(tmp_path, file_with(int(3.5 * mib), shift))
        assert (got.run.read, got.report) == (True, ()), shift
        assert ("", "big", "failed") in {(c.classname, c.name, c.outcome) for c in got.cases}
    got = read_text(tmp_path, file_with(5 * mib + 1, 0))
    assert [e.message for e in got.report] == [v.TOO_LONG_TAG]


def bad_link(n, *pieces):
    return f'<testcase classname="c" name="t{n}">{prop(" ".join(pieces))}</testcase>'


def filled():
    """100 earlier tests, one listed entry each: the cap is full."""
    return [bad_link(n, f"e{n}") for n in range(100)]


OVERFLOW_ROWS = {
    # name -> (the file's testcases, the closing entry's count or None)
    "cap-filled-first": (lambda: filled() + [bad_link(100, *(f"p{k}" for k in range(150)))], 150),
    "identical-pieces": (lambda: [bad_link(0, *["same"] * 150)], None),
    "unlisted-repeat": (lambda: filled() + [bad_link(100, "q", "q", "q")], 3),
    "listed-again": (lambda: [f'<testcase classname="c" name="t [verifies: {", ".join(f"p{k}" for k in range(100))}]">'
                              + prop(" ".join([f"n{k}" for k in range(50)] + [f"p{k}" for k in range(100)]))
                              + "</testcase>"], 50),
}


@pytest.mark.verifies("gantry:FR-30")
@pytest.mark.parametrize("row", list(OVERFLOW_ROWS))
def test_overflow_counts_what_is_neither_listed_nor_identical(tmp_path, row):
    """#241 edge 1: the closing entry counts every occurrence that is neither listed nor
    identical to a listed entry; one repeated past the cap counts each time."""
    cases, more = OVERFLOW_ROWS[row]
    got = results(tmp_path, suite(*cases()))
    closing = [e.message for e in got.report if e.classname is None]
    assert closing == ([] if more is None else [v.MORE_NOT_LISTED.format(n=more)])
    listed = [e for e in got.report if e.classname is not None]
    assert len(listed) == (1 if row == "identical-pieces" else 100)


def test_report_cap_per_kind(tmp_path):
    """Past REPORT_CAP entries of one kind in one file, one closing entry counts the rest."""
    bad = " ".join(f"bad{n}" for n in range(v.REPORT_CAP + 5))
    one = read_text(tmp_path, suite(f'<testcase name="t"><properties><property name="verifies" value="{bad}"/>'
                                    "</properties></testcase>"))
    messages = [e.message for e in one.report]
    assert len(messages) == v.REPORT_CAP + 1
    assert messages[-1] == "5 more entries of this kind in this file are not listed"
    many = read_text(tmp_path, suite(*(f'<testcase name="t{n}"><properties><property name="verifies" '
                                       f'value="bad"/></properties></testcase>' for n in range(v.REPORT_CAP + 5))),
                     name="many.xml")
    assert len(many.report) == v.REPORT_CAP + 1
    assert many.report[-1].message == "5 more entries of this kind in this file are not listed"
    assert {e.kind for e in many.report} == {"malformed_verifies"}


@pytest.mark.verifies("gantry:FR-29", "gantry:EI-11")
def test_bats_suffix_fixture_is_read():
    read = read_path(FIXTURES, FIXTURES / "bats_suffix.xml")
    assert [(c.classname, c.name, c.outcome, c.ids) for c in read.cases] == [
        ("lamp.bats", "the lamp is lit", "passed", ids("lighthouse:FR-1")),
        ("lamp.bats", "the lamp turns", "failed", ids("lighthouse:FR-2", "lighthouse:UC-1")),
        ("lamp.bats", "the fog horn sounds", "skipped", ids("lighthouse:FR-3")),
        ("lamp.bats", "the keeper logs the night", "passed", ()),
    ]
    assert (read.run.time, read.run.time_source) == ("2026-01-19T08:05:00", "timestamp_no_zone")
    assert read.report == ()


def test_doc_states_what_is_read_and_refused():
    text = markdown_text(DOC)
    for heading in ("## Reading", "## Run facts", "## Refusals", "## What is not kept"):
        assert section(text, heading) is not None, heading
    reading = section(text, "## Reading")
    for outcome in v.OUTCOMES:
        assert f"`{outcome}`" in reading, outcome
    facts_text = section(text, "## Run facts")
    for source in v.TIME_SOURCES:
        assert f"`{source}`" in facts_text, source
    assert "bats" in facts_text and "UTC" in facts_text
    assert "record_testsuite_property" in facts_text and "200 characters" in facts_text
    for phrase in ("the first that is kept", "ASCII digits", "`2026-01-19T08:00:00+00:00`"):
        assert phrase in facts_text, phrase
    refusals = section(text, "## Refusals")
    for phrase in ("64 MiB", "DTD", "entity declaration", "not well-formed", "<testsuites>", "UTF-8",
                   "256", "1024", "1,000,000", "100 entries", "neither listed nor identical to a listed entry"):
        assert phrase in refusals, phrase
    not_kept = section(text, "## What is not kept")
    for phrase in ("failure message", "captured output", "`hostname`"):
        assert phrase in not_kept, phrase


# --- one test from several entries, and the report (Task 6) -----------------------------


def results(tmp_path, *texts):
    """read_results over one file per text, labelled [1], [2], ...; None leaves that file missing."""
    from gantry.roots import directory_roots

    files = []
    for n, text in enumerate(texts, 1):
        path = tmp_path / f"r{n}.xml"
        if text is not None:
            path.write_bytes(text.encode("utf-8"))
        files.append(v.ResultsFile(f"site.s.verification[{n}]", path))
    return v.read_results(directory_roots([tmp_path]), tuple(files), "s", budget=v.Budget())


def prop(value):
    return f'<properties><property name="verifies" value="{value}"/></properties>'


def test_teardown_pair_is_one_errored_test():
    """AC 4: pytest's fail-then-teardown-error pair, recorded, is one errored test."""
    from gantry.roots import directory_roots

    got = v.read_results(directory_roots([FIXTURES]),
                         (v.ResultsFile(KEY, FIXTURES / "pytest_teardown.xml"),), "s",
                         budget=v.Budget())
    assert got.cases == (v.CaseResult(KEY, "test_lamp_teardown", "test_lamp_turns", "errored",
                                      ids("lighthouse:FR-2"), False),)
    assert got.report == ()


def test_different_links_report_duplicate_test(tmp_path):
    got = results(tmp_path, suite(f'<testcase classname="c" name="t">{prop("a:FR-1")}</testcase>',
                                  f'<testcase classname="c" name="t">{prop("a:FR-2")}<failure/></testcase>'))
    assert got.cases == (v.CaseResult("site.s.verification[1]", "c", "t", "failed", ids("a:FR-1", "a:FR-2"), False),)
    assert got.report == (v.ResultsEntry("s", "site.s.verification[1]", "duplicate_test",
                                         v.DUPLICATE.format(n=2), "c", "t"),)


def test_an_unlinked_entry_beside_a_linked_one_is_not_a_duplicate(tmp_path):
    """pytest 7.0 writes the link only on a teardown error's entry, not on the failure before it."""
    got = results(tmp_path, suite('<testcase classname="c" name="t"><failure/></testcase>',
                                  f'<testcase classname="c" name="t">{prop("a:FR-5")}<error/></testcase>',
                                  f'<testcase classname="c" name="u">{prop("a:FR-1")}</testcase>',
                                  '<testcase classname="c" name="u"><failure/></testcase>',
                                  f'<testcase classname="c" name="u">{prop("a:FR-2")}</testcase>'))
    assert got.cases == (v.CaseResult("site.s.verification[1]", "c", "t", "errored", ids("a:FR-5"), False),
                         v.CaseResult("site.s.verification[1]", "c", "u", "failed", ids("a:FR-1", "a:FR-2"), False))
    assert got.report == (v.ResultsEntry("s", "site.s.verification[1]", "duplicate_test",
                                         v.DUPLICATE.format(n=3), "c", "u"),)


def test_same_test_in_two_files_reports_nothing(tmp_path):
    case = f'<testcase classname="c" name="t">{prop("a:FR-1")}</testcase>'
    got = results(tmp_path, suite(case), suite(case))
    assert [c.file for c in got.cases] == ["site.s.verification[1]", "site.s.verification[2]"]
    assert got.report == ()


def test_unlinked_error(tmp_path):
    got = results(tmp_path, suite('<testcase classname="" name="tests.test_x"><error/></testcase>',
                                  f'<testcase classname="c" name="linked">{prop("a:FR-1")}<error/></testcase>',
                                  '<testcase classname="c" name="failed"><failure/></testcase>'))
    assert got.report == (v.ResultsEntry("s", "site.s.verification[1]", "unlinked_error", v.UNLINKED,
                                         "", "tests.test_x"),)
    assert v.UNLINKED == "an errored testcase with no link, as a collection error leaves"


def test_a_bad_id_on_both_entries_is_reported_once(tmp_path):
    got = results(tmp_path, suite(f'<testcase classname="c" name="t">{prop("a:FR-1 oops")}<failure/></testcase>',
                                  f'<testcase classname="c" name="t">{prop("a:FR-1 oops")}<error/></testcase>'))
    assert got.cases == (v.CaseResult("site.s.verification[1]", "c", "t", "errored", ids("a:FR-1"), True),)
    assert got.report == (v.ResultsEntry("s", "site.s.verification[1]", "malformed_verifies",
                                         v.NOT_AN_ID.format(piece="'oops'"), "c", "t"),)


# raw name -> the malformed_verifies messages its testcase reports
NAME_MESSAGES = {
    "bare-id": [v.NOT_AN_ID.format(piece="'FR-1'")],
    "leading-zero": [v.NOT_AN_ID.format(piece="'gantry:FR-01'")],
    "near-miss-case": [v.NEAR_MISS],
    "empty-group": [v.NO_IDS],
    "empty-piece": [v.NOT_AN_ID.format(piece="''")],
    "space-before-key": [v.NEAR_MISS],
    "space-after-key": [v.NEAR_MISS],
    "near-miss-space": [v.NEAR_MISS],
    "near-miss-equals": [v.NEAR_MISS],
    "near-miss-title": [v.NEAR_MISS],
    "near-miss-nbsp": [v.NEAR_MISS],
    "near-miss-ideographic": [v.NEAR_MISS],
    "no-colon-space": [NO_COLON],
    "no-colon-equals": [NO_COLON],
    "no-colon-words": [NO_COLON],
}


@pytest.mark.verifies("gantry:FR-29")
def test_links_through_read_results(tmp_path):
    """AC 1 through the reader: merged IDs, the shown name, and each malformed entry."""
    from xml.sax.saxutils import quoteattr

    cases = [f"<testcase classname=\"c\" name={quoteattr(raw)}/>" for raw, *_ in NAME_ROWS.values()]
    cases.append(f'<testcase classname="c" name="both [verifies: gantry:FR-12]">'
                 f'{prop("gantry:UC-2 gantry:FR-12")}</testcase>')
    cases.append(f'<testcase classname="c" name="prop-bad">{prop("gantry:FR-1, oops")}</testcase>')
    got = results(tmp_path, suite(*cases))
    # Each raw name is its own test; several share the shown name "t", so match by position.
    assert [c.name for c in got.cases] == [name for _, name, *_ in NAME_ROWS.values()] + ["both", "prop-bad"]
    for (row, (_, _, want_ids, *_rest)), case in zip(NAME_ROWS.items(), got.cases):
        assert case.ids == (want_ids or ()), row
    assert got.cases[-2].ids == ids("gantry:FR-12", "gantry:UC-2")
    assert got.cases[-1].ids == ids("gantry:FR-1")
    want = [(NAME_ROWS[row][1], message(m)) for row, messages in NAME_MESSAGES.items() for m in messages]
    want.append(("prop-bad", v.NOT_AN_ID.format(piece="'oops'")))
    got_entries = [(e.name, e.message) for e in got.report]
    assert sorted(got_entries) == sorted(want)
    assert {e.kind for e in got.report} == {"malformed_verifies"}
    assert all(e.classname == "c" for e in got.report)


def test_node_same_name_in_two_files_is_two_tests(tmp_path):
    """Node writes classname="test" everywhere: file= tells two same-named tests apart."""
    got = results(tmp_path, '<testsuites><testcase classname="test" name="x" file="one.mjs"/>'
                            '<testcase classname="test" name="x" file="two.mjs"><failure/></testcase>'
                            "</testsuites>")
    assert [(c.name, c.outcome) for c in got.cases] == [("x", "passed"), ("x", "failed")]
    assert got.report == ()
    assert "one.mjs" not in repr(got) and "two.mjs" not in repr(got)


def test_order_and_labels(tmp_path):
    got = results(tmp_path, suite('<testcase name="a"/>'), None, suite('<testcase name="b"/>'))
    assert [r.read for r in got.runs] == [True, False, True]
    assert [r.file for r in got.runs] == [f"site.s.verification[{n}]" for n in (1, 2, 3)]
    assert [c.name for c in got.cases] == ["a", "b"]
    assert [(e.file, e.kind) for e in got.report] == [("site.s.verification[2]", "results_unreadable")]
    assert str(tmp_path) not in repr(got) and "r2.xml" not in repr(got)
    assert got.site == "s"


def test_report_order_is_by_test_then_kind(tmp_path):
    """By file, then by test in first-entry order, then REPORT_KINDS order."""
    got = results(tmp_path, suite('<testcase name="first [Verifies: a:FR-1]"><error/></testcase>',
                                  f'<testcase name="second">{prop("oops")}</testcase>'))
    assert [(e.name, e.kind) for e in got.report] == [
        ("first [Verifies: a:FR-1]", "malformed_verifies"),
        ("first [Verifies: a:FR-1]", "unlinked_error"),
        ("second", "malformed_verifies"),
    ]
    # A later entry's problem sorts with its test: a, b, a lists a's before b's.
    aba = results(tmp_path, suite('<testcase name="a"/>', f'<testcase name="b">{prop("oops-b")}</testcase>',
                                  f'<testcase name="a">{prop("oops-a")}</testcase>'))
    assert [(e.name, "oops-" + e.name in e.message) for e in aba.report] == [("a", True), ("b", True)]


# --- merging as entries close (#241 D2) -------------------------------------------------------

def two_pass(text, key):
    """A reference reader for one well-formed file, written from docs/verification.md's rules:
    each entry is read whole first, then entries are merged into tests in a second pass.
    It shares only the pure link helpers (split_name, link_ids) with the reader."""
    import xml.etree.ElementTree as ET

    worst = {"error": "errored", "failure": "failed", "skipped": "skipped"}
    entries, listed, over, seen = [], [], {}, set()

    def add(kind, message, classname=None, name=None, *, test):
        entry = v.ResultsEntry("s", key, kind, message, classname, name)
        if entry in seen:
            return
        if sum(1 for _, e in listed if e.kind == kind) < v.REPORT_CAP:
            seen.add(entry)
            listed.append((test, entry))
        else:
            over[kind] = over.get(kind, 0) + 1

    order, tests = [], {}
    root = ET.fromstring(text)
    for case in root.iter("testcase"):
        classname, raw, file_attr = case.get("classname", ""), case.get("name", ""), case.get("file")
        identity = (classname, raw, file_attr)
        if identity not in tests:
            tests[identity] = []
            order.append(identity)
        at = order.index(identity)
        shown, ids_text, problem = v.split_name(raw)
        if problem is not None:
            add("malformed_verifies", problem, classname, shown, test=at)
        found = []
        links = [(ids_text, True)] if ids_text is not None else []
        values = [p.get("value", "") for props in case.findall("properties")
                  for p in props.findall("property") if p.get("name") == "verifies"]
        if values:
            links.append((" ".join(values), False))
        for link_text, commas in links:
            got = v.link_ids(link_text, commas_only=commas,
                             on_bad=lambda m, c=classname, n=shown, t=at: add("malformed_verifies", m, c, n, test=t))
            if got.empty:
                add("malformed_verifies", v.NO_IDS, classname, shown, test=at)
            if got.too_many:
                add("malformed_verifies", v.TOO_MANY_IDS, classname, shown, test=at)
            found += got.ids
        found = list(dict.fromkeys(found))
        if len(found) > v.MAX_IDS_PER_CASE:
            found = found[:v.MAX_IDS_PER_CASE]
            add("malformed_verifies", v.TOO_MANY_IDS, classname, shown, test=at)
        outcomes = [worst[child.tag] for child in case if child.tag in worst] or ["passed"]
        tests[identity].append((shown, min(outcomes, key=v.OUTCOMES.index), tuple(found)))
    cases = []
    for at, identity in enumerate(order):
        merged = tests[identity]
        shown, outcome = merged[0][0], min((o for _, o, _ in merged), key=v.OUTCOMES.index)
        union = list(dict.fromkeys(i for _, _, found in merged for i in found))
        linked = [set(found) for _, _, found in merged if found]
        if len(union) > v.MAX_IDS_PER_CASE:
            add("malformed_verifies", v.TOO_MANY_IDS, identity[0], shown, test=at)
        if any(s != linked[0] for s in linked[1:]):
            add("duplicate_test", v.DUPLICATE.format(n=len(merged)), identity[0], shown, test=at)
        ids_kept = tuple(union[:v.MAX_IDS_PER_CASE])
        if outcome == "errored" and not ids_kept:
            add("unlinked_error", v.UNLINKED, identity[0], shown, test=at)
        cases.append((identity[0], shown, outcome, ids_kept))
    kinds = list(v.SITE_REPORT_KINDS)
    report = [e for _, e in sorted(listed, key=lambda item: (item[0], kinds.index(item[1].kind)))]
    report += [v.ResultsEntry("s", key, kind, v.MORE_NOT_LISTED.format(n=n))
               for kind, n in sorted(over.items(), key=lambda item: kinds.index(item[0]))]
    return cases, report


def merge_grid(seed, count):
    """`count` files of repeats, a-b-a orders, differing links, an entry with no ID beside a
    linked one, more than 256 merged IDs and a full report cap."""
    import random

    rng = random.Random(seed)
    outcome_tags = ["", "<failure/>", "<error/>", "<skipped/>", "<failure/><error/>"]
    for n in range(count):
        cases = []
        style = n % 4
        for i in range(rng.randint(110, 160) if style == 3 else rng.randint(1, 40)):
            classname = rng.choice(["c", "d"])
            name = rng.choice(["a", "b", "x [verifies: a:FR-1]", "y [verifies: a:FR-2, oops]", "z [Verifies: a:FR-3]"])
            file_attr = rng.choice(["", ' file="f1"', ' file="f2"']) if style == 1 else ""
            if style == 2:  # more than 256 merged IDs over a test's entries
                start = rng.randint(1, 400)
                value = " ".join(f"a:FR-{start + k}" for k in range(rng.randint(50, 200)))
            elif style == 3:  # a full report cap: a different bad piece on every entry
                value = f"a:FR-{rng.randint(1, 3)} bad{n}-{i}-{rng.randint(1, 5)}"
            else:
                value = rng.choice(["", "a:FR-1", "a:FR-1 a:FR-2", "a:FR-2", "oops", "a:FR-1, a:FR-1", None])
            prop_text = "" if value is None else prop(value)
            cases.append(f'<testcase classname="{classname}" name="{name}"{file_attr}>{prop_text}'
                         f"{rng.choice(outcome_tags)}</testcase>")
        yield suite(*cases)


@pytest.mark.verifies("gantry:FR-30")
def test_merging_as_read_matches_a_two_pass_merge(tmp_path):
    """#241 U5: merging each entry as it closes gives the tests, order and report of a merge
    over the finished entry list."""
    checked = report_capped = too_many = 0
    for n, text in enumerate(merge_grid(seed=241, count=220)):
        path = tmp_path / f"g{n}.xml"
        path.write_bytes(text.encode())
        got = read_path(tmp_path, path)
        cases, report = two_pass(text, KEY)
        assert [(c.classname, c.name, c.outcome, c.ids) for c in got.cases] == cases, n
        assert list(got.report) == report, n
        checked += 1
        report_capped += any(e.classname is None for e in got.report)
        too_many += any(e.message == v.TOO_MANY_IDS for e in got.report)
    assert checked == 220 and report_capped and too_many


@pytest.mark.verifies("gantry:FR-30")
def test_a_listed_bad_piece_is_offered_once_a_link(tmp_path, monkeypatch):
    """#241 review: a bad piece repeated in a link is offered to the report once it is
    listed. Each offer of an entry identical to a listed one compares the whole name, so
    a long name times many repeats cost their product (85 s on a 3.3 MB file)."""
    offered = []
    real_add = v._Report.add

    def add(self, kind, message, *args, **kwargs):
        offered.append(message)
        return real_add(self, kind, message, *args, **kwargs)

    monkeypatch.setattr(v._Report, "add", add)
    name = "n" * 5_000
    got = results(tmp_path, suite(f'<testcase name="{name}">{prop("z")}</testcase>',
                                  f'<testcase name="{name}">{prop(" ".join(["z"] * 1_000))}</testcase>'))
    assert offered == [v.NOT_AN_ID.format(piece=quoted("z"))] * 2
    assert [(e.kind, e.name) for e in got.report] == [("malformed_verifies", name)]
    # A counted message is still offered every time: the closing entry counts each.
    full = [f'<testcase name="e{n}">{prop(f"bad{n}")}</testcase>' for n in range(v.REPORT_CAP)]
    got = results(tmp_path, suite(*full, f'<testcase name="last">{prop("oops oops oops")}</testcase>'))
    assert got.report[-1].message == v.MORE_NOT_LISTED.format(n=3)


LINK_NOT_READ_ROWS = {
    # finding -> a testcase entry, whose link the reader does not read whole
    "near-miss": '<testcase classname="c" name="t [Verifies: a:FR-1]"/>',
    "near-miss-no-colon": '<testcase classname="c" name="t [verifies a]"/>',
    "no-id": '<testcase classname="c" name="t [verifies:]"/>',
    "bad-piece": f'<testcase classname="c" name="t">{prop("a:FR-1 oops")}</testcase>',
    "over-long-piece": f'<testcase classname="c" name="t">{prop("a:FR-1 " + "x" * 201)}</testcase>',
    "over-256-ids": f'<testcase classname="c" name="t">{prop(" ".join(f"a:FR-{n}" for n in range(1, 258)))}</testcase>',
}


@pytest.mark.verifies("gantry:FR-29")
@pytest.mark.parametrize("row", list(LINK_NOT_READ_ROWS))
def test_a_link_not_read_marks_the_test(tmp_path, row):
    """#241 D6: a test any of whose entries had a malformed_verifies finding is marked."""
    got = results(tmp_path, suite(LINK_NOT_READ_ROWS[row]))
    assert [c.unread_link for c in got.cases] == [True]


@pytest.mark.verifies("gantry:FR-29")
def test_the_mark_is_kept_per_test_where_the_finding_is_made(tmp_path):
    clean = results(tmp_path, suite(f'<testcase name="t">{prop("a:FR-1")}</testcase>', '<testcase name="u"/>'))
    assert [c.unread_link for c in clean.cases] == [False, False]
    later_clean = results(tmp_path, suite('<testcase name="t [verifies: oops]"/>', '<testcase name="t [verifies: oops]">'
                                          f'{prop("a:FR-1")}</testcase>'))
    assert [c.unread_link for c in later_clean.cases] == [True]
    # The report is full of other tests' entries, so this test's finding is only counted.
    full = [f'<testcase name="e{n}">{prop(f"bad{n}")}</testcase>' for n in range(v.REPORT_CAP)]
    past_cap = results(tmp_path, suite(*full, f'<testcase name="last">{prop("oops")}</testcase>'))
    assert past_cap.cases[-1].unread_link is True
    assert not any(e.name == "last" for e in past_cap.report)
    # Two tests with one classname and name, told apart by file=: one listed entry, both marked.
    twins = results(tmp_path, suite(*(f'<testcase classname="c" name="t" file="{f}">{prop("oops")}</testcase>'
                                      for f in ("one.mjs", "two.mjs"))))
    assert [c.unread_link for c in twins.cases] == [True, True]
    assert len(twins.report) == 1


def test_read_file_is_not_public():
    """#241 edge 2: the per-entry read is gone, and no returned record carries file=."""
    for name in ("read_file", "RawCase", "FileRead"):
        assert not hasattr(v, name), name
    records = [value for value in vars(v).values() if isinstance(value, type) and hasattr(value, "_fields")]
    assert len(records) >= 6
    assert all("file_attr" not in record._fields for record in records)


@pytest.mark.verifies("gantry:FR-30")
def test_bare_entries_of_one_test_hold_one_test(tmp_path):
    """#241 D2: 200,000 entries of one test peak as one test, not as 200,000 entries."""
    path = tmp_path / "r.xml"
    path.write_bytes(b"<testsuite>" + b"<testcase/>" * 200_000 + b"</testsuite>")
    got, peak = peak_of(lambda: results_of(tmp_path, path))
    assert len(got.cases) == 1
    assert peak < 12, peak


def test_results_files_labels():
    from pathlib import PurePath

    a, b = PurePath("a.xml"), PurePath("b.xml")
    assert v.results_files("s", None) == ()
    assert v.results_files("s", a) == (v.ResultsFile("site.s.verification", a),)
    assert v.results_files("s", (a, b)) == (v.ResultsFile("site.s.verification[1]", a),
                                            v.ResultsFile("site.s.verification[2]", b))


def test_output_shape_is_pinned():
    """build_verification (#72) binds to these shapes: a change here is a change to that contract."""
    assert v.ResultsFile._fields == ("key", "path")
    assert v.RunFacts._fields == ("file", "read", "time", "time_source", "commit")
    assert v.ResultsEntry._fields == ("site", "file", "kind", "message", "classname", "name")
    assert v.CaseResult._fields == ("file", "classname", "name", "outcome", "ids", "unread_link")
    assert v.SiteResults._fields == ("site", "cases", "runs", "report")
    assert v.REPORT_KINDS == ("results_unreadable", "malformed_verifies", "duplicate_test", "unlinked_error")
    assert v.OUTCOMES == ("errored", "failed", "skipped", "passed")
    assert v.TIME_SOURCES == ("timestamp", "timestamp_no_zone", "file_mtime")
    assert v.DUPLICATE == ("{n} entries share this classname and name with different links; "
                           "they are read as one test")
    assert ("build_verification's result is read by the traceability matrix (#73), its first reader, "
            "and by #74's gantry.trace.page_verification"
            in " ".join(v.__doc__.split()))


def test_doc_lists_every_report_kind():
    from test_samples import md_tables

    text = markdown_text(DOC)
    report = section(text, "## The reader's report")
    assert report is not None
    rows = [row for table in md_tables(report) for row in table.rows]
    assert sorted(row[0] for row in rows) == sorted(f"`{kind}`" for kind in v.REPORT_KINDS)
    assert "merged" in report and "worst" in report
    assert "`file`" in section(text, "## Reading") and "identity" in section(text, "## Reading")


def _fails_on_file_1(real, file_of):
    def first_fails(*args, **kwargs):
        if file_of(*args, **kwargs).endswith("[1]"):
            raise MemoryError
        return real(*args, **kwargs)

    return first_fails


MERGE_FAILURES = {
    # where -> (the attribute, which file a call is for)
    "report-done": ("_Report.done", lambda self, *a, **k: self.file),
    "finish": ("_finish", lambda rf, *a, **k: rf.key),
    "case-result": ("CaseResult", lambda file, *a, **k: file),
}


@pytest.mark.verifies("gantry:FR-30")
@pytest.mark.parametrize("where", list(MERGE_FAILURES))
def test_memory_error_while_merging_is_unreadable(tmp_path, monkeypatch, where):
    """read_results never raises: a file whose merge, report or returned tuples run out of
    memory is reported, the rest read (#241: all of it inside the guard)."""
    attribute, file_of = MERGE_FAILURES[where]
    owner, name = (v._Report, "done") if "." in attribute else (v, attribute)
    real = getattr(owner, name, None)
    monkeypatch.setattr(owner, name, _fails_on_file_1(real, file_of), raising=False)
    got = results(tmp_path, suite('<testcase name="a"/>'), suite('<testcase name="b"/>'))
    assert [r.read for r in got.runs] == [False, True]
    assert [c.name for c in got.cases] == ["b"]
    assert got.report == (v.ResultsEntry("s", "site.s.verification[1]", "results_unreadable", v.TOO_BIG_TO_READ),)


# --- the pytest snippet, run for real (Task 7) ---------------------------------------------

PYTEST_NOTE = ("<!-- tests/test_verification.py runs this fence verbatim "
               "(test_doc_snippet_links_a_real_pytest_run); edit them together. -->")
SNIPPET = '''def pytest_configure(config):
    config.addinivalue_line("markers", "verifies(*ids): the requirement IDs this test verifies")


def pytest_collection_modifyitems(items):
    for item in items:
        ids = [str(arg) for mark in item.iter_markers(name="verifies") for arg in mark.args]
        if ids:
            item.user_properties.append(("verifies", " ".join(ids)))
'''

# A made-up suite run beside the snippet: a linked test, a marked class, a
# linked parametrized test, and a linked test that fails, then errors in teardown.
PYTEST_SOURCE = '''import pytest


@pytest.mark.verifies("lighthouse:FR-1", "lighthouse:UC-1")
def test_lit():
    pass


@pytest.mark.verifies("lighthouse:FR-2")
class TestLamp:
    @pytest.mark.verifies("lighthouse:FR-3")
    def test_turns(self):
        pass


@pytest.mark.verifies("lighthouse:FR-4")
@pytest.mark.parametrize("colour", ["white", "red"])
def test_colour(colour):
    pass


@pytest.fixture
def hot_lamp():
    yield "dark"
    raise RuntimeError("the lamp did not cool")


@pytest.mark.verifies("lighthouse:FR-5")
def test_cools(hot_lamp):
    assert hot_lamp == "lit"
'''


def python_fences(text):
    """(line index, body) of each ```python fence in the LF text, in order."""
    from helpers_docs import FENCE

    found, lines, n = [], text.split("\n"), 0
    while n < len(lines):
        m = FENCE.match(lines[n])
        if m is None:
            n += 1
            continue
        marker = m.group(1)
        end = next(k for k in range(n + 1, len(lines)) if lines[k].strip() == marker)
        if m.group(2).strip() == "python":
            found.append((n, "\n".join(lines[n + 1:end]) + "\n"))
        n = end + 1
    return found


def test_doc_snippet_is_the_first_python_fence():
    text = markdown_text(DOC)
    lines = text.split("\n")
    start = lines.index("## pytest")
    end = next(n for n in range(start + 1, len(lines)) if lines[n].startswith("## "))
    at, body = python_fences(text)[0]
    assert start < at < end, "the first python fence in the document is under ## pytest"
    assert body == SNIPPET
    before = " ".join(" ".join(lines[start + 1:at]).split())
    assert before.endswith(PYTEST_NOTE)


@pytest.mark.verifies("gantry:FR-29", "gantry:EI-11")
def test_doc_snippet_links_a_real_pytest_run(tmp_path):
    """AC 7: the doc's hooks, run by a real pytest, write links read_results reads."""
    import subprocess
    import sys

    from gantry.roots import directory_roots

    _, snippet = python_fences(markdown_text(DOC))[0]
    (tmp_path / "conftest.py").write_bytes(snippet.encode("utf-8"))
    (tmp_path / "test_lamp.py").write_bytes(PYTEST_SOURCE.encode("utf-8"))
    out = tmp_path / "out.xml"
    env = {k: value for k, value in os.environ.items() if k not in ("PYTEST_ADDOPTS", "PYTEST_CURRENT_TEST")}
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--strict-markers",
                           "--junitxml", str(out), str(tmp_path)],
                          cwd=tmp_path, env=env, capture_output=True, timeout=300)
    assert done.returncode == 1, done.stdout[-3000:]
    got = v.read_results(directory_roots([tmp_path]), (v.ResultsFile("site.s.verification", out),), "s",
                         budget=v.Budget())
    assert {c.name: (c.outcome, set(c.ids)) for c in got.cases} == {
        "test_lit": ("passed", set(ids("lighthouse:FR-1", "lighthouse:UC-1"))),
        "test_turns": ("passed", set(ids("lighthouse:FR-2", "lighthouse:FR-3"))),
        "test_colour[white]": ("passed", set(ids("lighthouse:FR-4"))),
        "test_colour[red]": ("passed", set(ids("lighthouse:FR-4"))),
        "test_cools": ("errored", set(ids("lighthouse:FR-5"))),
    }
    assert len(got.cases) == 5
    assert got.report == ()


# --- the sample results (Task 8) ----------------------------------------------------------


@pytest.mark.verifies("gantry:FR-30")
def test_sample_results_cover_every_shape(tmp_path):
    """The sample installation's results: every outcome linked, both conventions, and a missing file."""
    from gantry.config import load_config
    from gantry.sites import config_roots
    from helpers_config import copy_samples
    from sample_roles import RESULTS_NOT_READ, RESULTS_READ

    copy = copy_samples(tmp_path)
    config = load_config(copy / "gantry.sample.toml")
    roots = config_roots(config)

    def read(site):
        return v.read_results(roots, v.results_files(site, config.sites[site].verification), site,
                              budget=v.Budget())

    got = read(RESULTS_READ)
    pytest_file, bats_file = (f"site.{RESULTS_READ}.verification[{n}]" for n in (1, 2))
    linked = [c for c in got.cases if c.ids]
    assert {c.outcome for c in linked} == set(v.OUTCOMES)
    assert {c.file for c in linked} == {pytest_file, bats_file}  # a property link and a name-suffix link
    assert all("[verifies:" not in c.name for c in got.cases)
    assert [c for c in got.cases if not c.ids and c.outcome == "passed"]  # an unlinked test in each file
    assert {c.file for c in got.cases if not c.ids} == {pytest_file, bats_file}
    named = {i for c in got.cases for i in c.ids}
    assert not named & set(ids("lighthouse:UC-2", "lighthouse:UC-3", "lighthouse:CON-1"))  # unlinked on purpose
    assert ids("orchard:FR-1")[0] in named  # a link to another site
    assert got.report == ()
    assert [(r.file, r.read, r.time_source) for r in got.runs] == [
        (pytest_file, True, "timestamp"), (bats_file, True, "timestamp_no_zone")]
    missing = read(RESULTS_NOT_READ)
    assert missing.cases == ()
    assert [(r.file, r.read) for r in missing.runs] == [(f"site.{RESULTS_NOT_READ}.verification", False)]
    assert [(e.kind, e.message) for e in missing.report] == [("results_unreadable", "the results file does not exist")]
