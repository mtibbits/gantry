"""The test results reader and its verification links (#71).

A test names the requirement IDs it verifies inside its JUnit XML results
file: a testcase property named `verifies`, or a `[verifies: ...]` group that
ends the test's name. gantry/verification.py reads them; nothing is shown on a
page yet (#72).
"""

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
