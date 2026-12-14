"""Gantry's own requirements file (#16) reads clean in its own namespace.

docs/requirements-format.md states the format.
"""

import functools
import re
from collections import Counter

import pytest

from gantry.config import ID_TOKEN_RE
from gantry.requirements import DEFAULT_BR_NAMESPACE, LAYERS, PROJECT_LAYERS, read_requirements
from test_samples import ROOT
from helpers_config import roots_around
from helpers_docs import markdown_text

DOC = ROOT / "docs" / "requirements.md"
FORMAT_DOC = ROOT / "docs" / "requirements-format.md"
NAMESPACE = "gantry"
# A business-requirement ID, bare or qualified, anywhere in the text (fences included).
BR_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])BR-[0-9]")
# Longest code first, so BRule is never read as BR.
QUALIFIED_RE = re.compile(
    rf"(?P<namespace>{ID_TOKEN_RE.pattern}):(?:{'|'.join(sorted(LAYERS, key=len, reverse=True))})-[0-9]"
)
# Meta-block keys the format defines; a space-less `{refines:SR-2}` must not read as a namespace.
META_KEYS = {"needs", "refines"}
# The source-of-truth claims (AC5), one anchor phrase each, matched on the normalised header.
SOT_PHRASES = ("derived once", "changes with the code", "not re-derived", "never renumbered or reused")
# The ID rule (#161), one anchor phrase per claim: the tool; the claim in the issue;
# who renumbers; what they update; the qualifier; run once; the claim's form; the author
# filter is on who opened the issue or pull request, and what that leaves uncounted.
RULE_PHRASES = ("tools/next_requirement_id.py", "in the issue's body", "merges second renumbers",
                "every reference on its branch", "once they are on `main`", "run the tool once",
                "set off by a space or punctuation", "a member or a collaborator opened them",
                "anyone else opened is not counted")

PLANTED = (
    "See life:BR-3 and harbor:FR-1.\n"
    "```text\n- BR-2: inside a fence is still found\n```\n"
    "Not found: gantry:FR-1, BRule-1, devagent:Issue-726, https://example.org/FR-1.\n"
    "Meta keys are not namespaces: {refines:SR-2} {needs:[FR-1]}\n"
)


@functools.cache
def own_set():
    return read_requirements(roots_around(DOC), DOC, NAMESPACE, layers=PROJECT_LAYERS, br_namespace=DEFAULT_BR_NAMESPACE)


@functools.cache
def own_text():
    assert DOC.is_file(), "docs/requirements.md is missing"
    return DOC.read_bytes().decode("utf-8")


def br_tokens(text):
    return BR_TOKEN_RE.findall(text)


def foreign_namespaces(text):
    return {m["namespace"] for m in QUALIFIED_RE.finditer(text)} - {NAMESPACE} - META_KEYS


def header(text):
    return re.split(r"(?m)^## ", text, maxsplit=1)[0]


def normalised(text):
    return " ".join(text.split()).casefold()


@pytest.mark.verifies("gantry:FR-23")
def test_own_requirements_read_clean():
    rs = own_set()
    assert rs.report == [], "\n".join(f"{e.kind}:{e.line}:{e.message}" for e in rs.report)


def test_verification_requirements_are_defined():
    """#71's own requirements: test evidence read, never judged."""
    reqs = own_set().requirements
    for key in ("gantry:EI-11", "gantry:SR-9", "gantry:FR-29", "gantry:FR-30"):
        assert key in reqs, key
    for key in ("gantry:FR-29", "gantry:FR-30"):
        assert str(reqs[key].refines) == "gantry:SR-9", key
    assert "does not judge" in normalised(reqs["gantry:SR-9"].text)


def test_layer_floors():
    counts = Counter(r.layer for r in own_set().requirements.values())
    for layer in ("SR", "FR", "QA", "EI"):
        assert counts[layer] >= 1, f"{layer}: {counts[layer]}"
    assert counts["UC"] >= 6, f"UC: {counts['UC']}"
    # Exactly the five anti-goals (#16); a change that adds a constraint updates this count.
    assert counts["CON"] == 5, f"CON: {counts['CON']}"


def test_every_use_case_needs_something():
    ucs = [r for r in own_set().requirements.values() if r.layer == "UC"]
    assert ucs, "no use cases"
    assert [str(r.id) for r in ucs if not r.needs] == []


# --- #113: the trace gaps ---


def test_fr18_names_the_four_sources_in_order():
    fr18 = own_set().requirements["gantry:FR-18"]
    text = " ".join(fr18.text.split())
    order = ["`h:`", "measured ratio", "declared ratio", "shown as an estimate"]
    misses = [f"FR-18 lacks {p!r}" for p in order if text.find(p) == -1]
    positions = [text.find(p) for p in order]
    if -1 in positions or positions != sorted(set(positions)):
        misses.append(f"FR-18's sources are not in the order {order}: {positions}")
    if "otherwise devagent's measured ratio, otherwise an estimate" in text:
        misses.append("FR-18 still has the three-source wording")
    if str(fr18.refines) != "gantry:SR-4":
        misses.append(f"FR-18 refines {fr18.refines}")
    week = " ".join((ROOT / "docs" / "week-plan.md").read_bytes().decode("utf-8").split())
    if "FR-18 names three" in week:
        misses.append("week-plan.md still says FR-18 names three")
    if "`docs/requirements.md` FR-18 names the same four, in this order." not in week:
        misses.append("week-plan.md does not say FR-18 names the same four")
    assert misses == []


def test_use_cases_need_the_answered_requirements():
    reqs = own_set().requirements
    needs = {uc: {str(t) for t in reqs[f"gantry:{uc}"].needs} for uc in ("UC-1", "UC-5")}
    # Q1 and new gap A, plus each use case's earlier targets; a subset, so an addition stays legal.
    want = {
        "UC-1": {"FR-1", "FR-2", "FR-3", "FR-4", "FR-5", "FR-7", "FR-8", "FR-20", "FR-21", "FR-24",
                 "FR-28", "QA-5", "QA-6"},
        "UC-5": {"FR-20", "FR-25", "FR-27", "FR-29", "FR-30", "SR-5"},
    }
    misses = sorted(f"{uc} lacks {i}" for uc, ids in want.items() for i in ids
                    if f"gantry:{i}" not in needs[uc])
    assert misses == []


# The three prose records (Q2, Q3, the CON half of Q5): (section, anchors) each.
PROSE_RECORDS = (
    ("Functional requirements", ("In FR-17,", "(EI-1)", "not a link")),
    ("Quality attributes", ("QA-1 names UC-3", "UC-3 needs QA-1")),
    ("Constraints", ("CON-1, CON-4 and CON-5", "no leaf serves")),
)


def test_prose_records_of_the_trace_answers():
    sections = {}
    for chunk in markdown_text(DOC).split("\n## ")[1:]:
        heading, _, body = chunk.partition("\n")
        sections[heading.strip()] = [" ".join(p.split()) for p in body.split("\n\n")]
    misses = []
    for heading, anchors in PROSE_RECORDS:
        if heading not in sections:
            misses.append(f"no section {heading!r}")
            continue
        found = [p for p in sections[heading] if all(a in p for a in anchors)]
        if len(found) != 1 or found[0].startswith("- "):
            misses.append(f"{heading}: want one prose paragraph holding {anchors}, found {found}")
    reqs = own_set().requirements
    for anchor in ("not a link", "UC-3 needs QA-1", "no leaf serves"):
        misses += [f"{key} absorbed {anchor!r}" for key, r in reqs.items() if anchor in " ".join(r.text.split())]
    fr17, qa1 = reqs["gantry:FR-17"], reqs["gantry:QA-1"]
    if "(EI-1)" not in fr17.text or str(fr17.refines) != "gantry:SR-4":
        misses.append("FR-17 no longer cites (EI-1) and refines SR-4")
    if qa1.refines is not None:
        misses.append(f"QA-1 refines {qa1.refines}")
    if "gantry:QA-1" not in {str(t) for t in reqs["gantry:UC-3"].needs}:
        misses.append("UC-3 does not need QA-1")
    assert misses == []


def test_no_business_requirement_ids():
    assert br_tokens(own_text()) == []


def test_qualified_ids_are_gantry_only():
    assert foreign_namespaces(own_text()) == set()


def test_header_links_the_format_doc():
    assert FORMAT_DOC.is_file()
    assert re.search(rf"\]\({re.escape(FORMAT_DOC.name)}[#)]", header(own_text()))


def test_header_states_source_of_truth():
    text = normalised(header(own_text()))
    assert [p for p in SOT_PHRASES if p not in text] == []


def test_header_states_the_id_rule():
    text = normalised(header(own_text()))
    assert [p for p in RULE_PHRASES if p not in text] == []


def test_header_holds_no_id():
    # tools/next_requirement_id.py counts every mention in this file, so an
    # example number in the header would be skipped for good.
    from next_requirement_id import CODES, mentions

    head = header(own_text())
    assert [(code, n) for code in CODES for n in mentions(head, code)] == []


def test_scanners_find_planted_tokens():
    assert br_tokens(PLANTED) == ["BR-3", "BR-2"]
    assert foreign_namespaces(PLANTED) == {"life", "harbor"}
    assert header("# T\n[f](requirements-format.md)\n## S\n[g](x.md)\n") == "# T\n[f](requirements-format.md)\n"
