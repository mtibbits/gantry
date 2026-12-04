"""The test results reader and its verification links (#71).

A test names the requirement IDs it verifies inside its JUnit XML results
file: a testcase property named `verifies`, or a `[verifies: ...]` group that
ends the test's name. gantry/verification.py reads them; nothing is shown on a
page yet (#72).
"""

import os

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
}


@pytest.mark.parametrize("row", list(NAME_ROWS))
def test_links(row):
    """AC 1 on the pure helpers: the suffix convention, near misses and the shown name."""
    raw, shown, want_ids, want_bad, want_empty, problem = NAME_ROWS[row]
    got_shown, ids_text, got_problem = v.split_name(raw)
    assert (got_shown, got_problem) == (shown, problem)
    if want_ids is None:
        assert ids_text is None
        return
    links = v.link_ids(ids_text, commas_only=True)
    assert (links.ids, links.bad, links.empty) == (want_ids, want_bad, want_empty)


# property value -> (IDs, bad pieces, empty)
PROPERTY_ROWS = {
    "space": ("gantry:FR-12 gantry:UC-2", ids("gantry:FR-12", "gantry:UC-2"), (), False),
    "comma-and-bad": ("gantry:FR-1, oops", ids("gantry:FR-1"), ("oops",), False),
    "stray-separators": (" a:FR-1, ", ids("a:FR-1"), (), False),
    "repeat-once": ("a:FR-1 a:FR-1,a:FR-2", ids("a:FR-1", "a:FR-2"), (), False),
    "whitespace-only": (" \t ", (), (), True),
    "empty": ("", (), (), True),
}


@pytest.mark.parametrize("row", list(PROPERTY_ROWS))
def test_property_links(row):
    """The property convention: IDs separated by commas or whitespace, stray ones harmless."""
    text, want_ids, want_bad, want_empty = PROPERTY_ROWS[row]
    links = v.link_ids(text, commas_only=False)
    assert (links.ids, links.bad, links.empty) == (want_ids, want_bad, want_empty)
    assert links.bad_count == len(want_bad)


def test_too_many_ids_keeps_the_first_256():
    text = " ".join(f"a:FR-{n}" for n in range(1, 258))
    links = v.link_ids(text, commas_only=False)
    assert len(links.ids) == v.MAX_IDS_PER_CASE == 256
    assert links.ids[-1] == ReqId("a", "FR", 256)
    assert links.too_many is True
    assert v.link_ids("a:FR-1", commas_only=False).too_many is False


def test_bad_pieces_are_bounded():
    """A hostile property keeps a bounded sample of its bad pieces and counts the rest."""
    text = " ".join(f"bad{n}" for n in range(1000)) + " " + "x" * 5000
    links = v.link_ids(text, commas_only=False)
    assert links.bad_count == 1001
    assert len(links.bad) == v.MAX_BAD_KEPT == 100
    long_one = v.link_ids("y" * 5000, commas_only=False).bad[0]
    assert len(long_one) <= v.MAX_PIECE_SHOWN + 3 and long_one.endswith("...")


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
                   "requirements-format.md"):
        assert phrase in text, phrase


# --- reading one results file (Task 5) ---------------------------------------------------

FIXTURES = ROOT / "tests" / "fixtures" / "verification"
KEY = "site.s.verification[2]"


def read_text(tmp_path, text, *, name="r.xml"):
    path = tmp_path / name
    path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
    return read_path(tmp_path, path)


def read_path(tmp_path, path):
    from gantry.roots import directory_roots

    return v.read_file(directory_roots([tmp_path]), v.ResultsFile(KEY, path), "s")


def suite(*cases, attrs=""):
    return f"<testsuites><testsuite name=\"x\"{attrs}>" + "".join(cases) + "</testsuite></testsuites>"


def by_name(read):
    return {case.name: case for case in read.cases}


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
    assert read.report == ()
    assert v.OUTCOMES == ("errored", "failed", "skipped", "passed")


def test_shapes(tmp_path):
    """AC 2: Node's testcases directly under <testsuites>, two nested suites, a lone suite."""
    from gantry.roots import directory_roots

    node = v.read_file(directory_roots([FIXTURES]), v.ResultsFile(KEY, FIXTURES / "node_shape.xml"), "s")
    assert [(c.classname, c.name, c.outcome, c.ids) for c in node.cases] == [
        ("test", "the lamp is lit", "passed", ids("lighthouse:FR-1")),
        ("test", "the lamp turns", "failed", ids("lighthouse:FR-2")),
    ]
    assert [c.file_attr for c in node.cases] == ["lamp_node.mjs", "lamp_node.mjs"]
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


EPOCH = 1768809600  # 2026-01-19T08:00:00Z


def facts(tmp_path, text, *, mtime=EPOCH, name="r.xml"):
    path = tmp_path / name
    path.write_bytes(text.encode("utf-8"))
    os.utime(path, (mtime, mtime))
    read = read_path(tmp_path, path)
    assert read.run.read is True and read.run.file == KEY
    return read.run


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


MARK = "planted-marker-7f3a"


def test_nothing_else_survives(tmp_path):
    """AC 6: no hostname, failure text or message, captured output or file= is kept."""
    text = (f'<testsuites><testsuite name="x" hostname="{MARK}h">'
            f'<testcase classname="c" name="t" file="/abs/{MARK}f.py">'
            f'<failure message="{MARK}m">{MARK}t</failure>'
            f"<system-out>{MARK}o</system-out><system-err>{MARK}e</system-err></testcase>"
            f'<testcase classname="c" name="shown-{MARK}"/>'
            f"<system-out>{MARK}o2</system-out></testsuite></testsuites>")
    read = read_text(tmp_path, text)
    # file= is held only for the identity key (Task 6), never output: blank it here.
    assert [c.file_attr for c in read.cases] == [f"/abs/{MARK}f.py", None]
    output = repr(read._replace(cases=tuple(c._replace(file_attr=None) for c in read.cases)))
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


def test_bats_suffix_fixture_is_read():
    from gantry.roots import directory_roots

    read = v.read_file(directory_roots([FIXTURES]), v.ResultsFile(KEY, FIXTURES / "bats_suffix.xml"), "s")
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
    refusals = section(text, "## Refusals")
    for phrase in ("64 MiB", "DTD", "entity declaration", "not well-formed", "<testsuites>", "UTF-8",
                   "256", "1024", "100 entries"):
        assert phrase in refusals, phrase
    not_kept = section(text, "## What is not kept")
    for phrase in ("failure message", "captured output", "`hostname`"):
        assert phrase in not_kept, phrase
