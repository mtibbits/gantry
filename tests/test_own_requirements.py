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
from helpers_docs import markdown_text, section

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


def flat(text):
    return " ".join(text.split())


def normalised(text):
    return flat(text).casefold()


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


def test_snapshot_requirement():
    """#279's own: one command reads without an installation config, and SR-3 names it."""
    reqs = own_set().requirements
    assert str(reqs["gantry:FR-33"].refines) == "gantry:SR-3"
    assert "`gantry snapshot`" in reqs["gantry:SR-3"].text and "`gantry snapshot`" in reqs["gantry:FR-33"].text


def test_session_requirements():
    """#280's own: what each session is doing, and the format it is read from."""
    reqs = own_set().requirements
    assert str(reqs["gantry:FR-34"].refines) == "gantry:SR-6"
    assert "`gantry snapshot`" in reqs["gantry:FR-34"].text and "takes no command" in normalised(reqs["gantry:FR-34"].text)
    assert "no promised interface" in normalised(reqs["gantry:EI-14"].text)


def test_do_list_requirement():
    """#296's own: the Do list, and the two use cases it serves."""
    reqs = own_set().requirements
    assert str(reqs["gantry:FR-42"].refines) == "gantry:SR-6"
    for case in ("UC-3", "UC-11"):
        assert "gantry:FR-42" in [str(need) for need in reqs[f"gantry:{case}"].needs]
    text = normalised(reqs["gantry:FR-42"].text)
    for phrase in ("below its fires", "act on that issue and on no other", "it names what it could not confirm"):
        assert phrase in text


def test_lane_board_requirement():
    """#288's own: the lane board, and the use case it serves."""
    reqs = own_set().requirements
    assert str(reqs["gantry:FR-35"].refines) == "gantry:SR-7"
    assert [str(need) for need in reqs["gantry:UC-11"].needs] == ["gantry:FR-35", "gantry:FR-41", "gantry:FR-42"]
    text = normalised(reqs["gantry:FR-35"].text)
    for phrase in ("shows each machine's health in words (ei-16)",
                   "the lanes that need the operator, and those whose machine is down, stand out most"):  # #289
        assert phrase in text, phrase


def test_live_lane_board_requirement():
    """#290's own: the one page that a server draws."""
    reqs = own_set().requirements
    assert str(reqs["gantry:FR-41"].refines) == "gantry:SR-7"
    text = normalised(reqs["gantry:FR-41"].text)
    for phrase in ("`gantry serve`", "share one", "keeps itself current", "the page of the last build with the reason"):
        assert phrase in text, phrase
    assert "(fr-41)" in normalised(reqs["gantry:SR-2"].text)


def test_machine_service_requirement():
    """#281's own: what the machine service answers, and to whom."""
    reqs = own_set().requirements
    assert str(reqs["gantry:FR-39"].refines) == "gantry:SR-3"
    text = normalised(reqs["gantry:FR-39"].text)
    for phrase in ("`gantry machine-serve`", "no login", "lets no request choose"):
        assert phrase in text, phrase
    assert "`gantry machine-serve`" in reqs["gantry:SR-3"].text


def test_metrics_requirements():
    """#339's own: the counts for a monitoring system, and the interface that names them."""
    reqs = own_set().requirements
    assert str(reqs["gantry:FR-40"].refines) == "gantry:SR-6"
    text = normalised(reqs["gantry:FR-40"].text)
    for phrase in ("`gantry machine-serve`", "no text of the snapshot", "no 0 for what the snapshot names as not read", "`unknown`"):
        assert phrase in text, phrase
    assert "(machine-service.md#the-metrics)" in reqs["gantry:EI-15"].text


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
    text = flat(fr18.text)
    order = ["`h:`", "measured ratio", "declared ratio", "shown as an estimate"]
    positions = [text.find(p) for p in order]
    misses = [f"FR-18 lacks {p!r}" for p, at in zip(order, positions) if at == -1]
    if -1 in positions or positions != sorted(set(positions)):
        misses.append(f"FR-18's sources are not in the order {order}: {positions}")
    if "otherwise devagent's measured ratio, otherwise an estimate" in text:
        misses.append("FR-18 still has the three-source wording")
    if str(fr18.refines) != "gantry:SR-4":
        misses.append(f"FR-18 refines {fr18.refines}")
    week = flat(markdown_text(ROOT / "docs" / "week-plan.md"))
    if "FR-18 names three" in week:
        misses.append("week-plan.md still says FR-18 names three")
    if "`docs/requirements.md` FR-18 names the same four, in this order." not in week:
        misses.append("week-plan.md does not say FR-18 names the same four")
    assert misses == []


def test_use_cases_need_the_answered_requirements():
    reqs = own_set().requirements
    # UC-1 gains FR-8 and FR-24, UC-5 gains FR-29 and FR-30, plus each use case's earlier
    # targets; a subset, so an addition stays legal.
    want = {
        "UC-1": {"FR-1", "FR-2", "FR-3", "FR-4", "FR-5", "FR-7", "FR-8", "FR-20", "FR-21", "FR-24",
                 "FR-28", "QA-5", "QA-6"},
        "UC-5": {"FR-20", "FR-25", "FR-27", "FR-29", "FR-30", "SR-5"},
    }
    misses = sorted(f"{uc} lacks {i}" for uc, ids in want.items()
                    for i in ids - {str(t).removeprefix("gantry:") for t in reqs[f"gantry:{uc}"].needs})
    assert misses == []


# The three prose records (Q2, Q3, the CON half of Q5): (section, anchors) each.
PROSE_RECORDS = (
    ("Functional requirements", ("In FR-17,", "(EI-1)", "not a link")),
    ("Quality attributes", ("QA-1 names UC-3", "UC-3 needs QA-1")),
    ("Constraints", ("CON-1, CON-4 and CON-5", "no leaf serves")),
)


def test_prose_records_of_the_trace_answers():
    misses = []
    for heading, anchors in PROSE_RECORDS:
        body = section(own_text(), f"## {heading}")
        if body is None:
            misses.append(f"no section {heading!r}")
            continue
        found = [flat(p) for p in body.split("\n\n") if all(a in flat(p) for a in anchors)]
        if len(found) != 1 or found[0].startswith("- "):
            misses.append(f"{heading}: want one prose paragraph holding {anchors}, found {found}")
    reqs = own_set().requirements
    # A record's first and last phrases: a partial join into an item carries one of them.
    for anchor in (a for _, anchors in PROSE_RECORDS for a in (anchors[0], anchors[-1])):
        misses += [f"{key} absorbed {anchor!r}" for key, r in reqs.items() if anchor in flat(r.text)]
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


# The rule that the issue which builds a use case adds its workflow test, in an active and a passive
# form (#245). The one that builds is tied to the one that adds: the same words anywhere in a clause
# would also accept a sentence that hands the test to another issue. Limits: a sentence weakened by
# words that WEAKENS_RE does not list ("or leaves it to a later issue", "where convenient") passes, and
# a rewording outside the two forms fails here until its form is added.
BUILDS = r"(?:(?:that|which) (?:builds?|implements?|delivers?)|building|implementing|delivering)"
USE_CASE = r"(?:(?:a|the|this|that|each|every) use case|use cases)"
RULE_RE = re.compile(
    rf"\bissues? {BUILDS} {USE_CASE} (?:(?:also|always|must|shall|will) )*(?:adds?|writes?|brings?|includes?)"
    r" (?:its|their|the|a|(?:the|this|that) use case['\u2019]s) (?:[\w-]+ )?workflow tests?\b"
    r"|\bworkflow tests? (?:is|are|must be|shall be) (?:always )?(?:added|written)"
    rf" by the issues? {BUILDS} (?:it|them|{USE_CASE})\b", re.I)
WEAKENS_RE = re.compile(
    r"\b(?:no|not|never|unless|except|only(?! (?:that|this) test)|if|when|optional(?:ly)?)\b", re.I)


def states_workflow_rule(text):
    clauses = re.split(r"[.;](?:\s|$)", normalised(header(text)))
    return any(RULE_RE.search(clause) and not WEAKENS_RE.search(clause) for clause in clauses)


def test_header_states_the_workflow_test_rule():
    assert states_workflow_rule(own_text()), (
        "the header of docs/requirements.md no longer says that the issue which builds a use case adds its"
        " workflow test; if it does in new words, add them to RULE_RE and to test_workflow_rule_wordings")


BUILDER = "The issue that builds a use case"
RULE = BUILDER + " adds its workflow test"


@pytest.mark.parametrize("clause, states", [
    (RULE + ", linked to the use case; a use case that is not built has none", True),
    ("Each issue which builds a use case adds its workflow test", True),
    ("A use case's workflow test is added by the issue that builds the use case", True),
    ("The issue that implements a use case writes its workflow test", True),
    (BUILDER + " must add its workflow test", True),
    (BUILDER + " also adds its own workflow test", True),
    (BUILDER + " adds the use case's workflow test", True),
    (BUILDER + " adds the use case\u2019s end-to-end workflow test", True),
    (RULE + ", and only that test can verify it", True),
    ("The issue building a use case adds its workflow test", True),
    ("Issues that build use cases add their workflow tests", True),
    ("A use case's workflow test must be added by the issue that builds it", True),
    ("Workflow tests are added by the issues that build them", True),
    ("A use case reads verified only through a workflow test", False),
    (BUILDER + " does not add its workflow test", False),
    (BUILDER + " need not add its workflow test", False),
    (BUILDER + " cannot add its workflow test", False),
    (BUILDER + " must not add its workflow test", False),
    (BUILDER + " may add its workflow test", False),
    (BUILDER + " should add its workflow test", False),
    (BUILDER + " rarely adds its workflow test", False),
    (BUILDER + " has its workflow test added by the next issue", False),
    (BUILDER + " adds its page, and the release adds its workflow test", False),
    ("A later issue adds its workflow test", False),
    ("The release that builds a use case adds its workflow test", False),
    (BUILDER + " adds its documentation", False),
    (BUILDER + " adds a unit test", False),
    ("A use case's workflow test is added by the issue that follows", False),
    # One row for each weakening word, so that none can go unseen.
    ("No issue that builds a use case adds its workflow test", False),
    ("It is not so that the issue that builds a use case adds its workflow test", False),
    ("Never is it so that the issue that builds a use case adds its workflow test", False),
    (RULE + " unless it is small", False),
    (RULE + " except for a small one", False),
    (RULE + " only on request", False),
    (RULE + " if asked", False),
    (RULE + " when asked", False),
    ("It is optional that the issue that builds a use case adds its workflow test", False),
    ("Optionally, the issue that builds a use case adds its workflow test", False),
])
def test_workflow_rule_wordings(clause, states):
    assert states_workflow_rule(f"# Made-up requirements\n\n{clause}.\n\n## Section\n") is states


def test_workflow_rule_is_read_from_the_header():
    assert not states_workflow_rule(f"# Made-up requirements\n\n## Section\n\n{RULE}.\n")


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
