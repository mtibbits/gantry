"""The recorded results files' scrub sees every text (#241 edge 8).

tests/test_samples.py's results_scrub_problems checks each recorded results
file for what it still holds of the machine that ran it. A tree parse drops
comments and processing instructions, and the element checks read only some
texts; a second pass with expat reads every run of character data, every
comment and every processing instruction.
"""

import pytest

from test_samples import ROOT, RESULTS_SUBJECTS, results_scrub_problems, results_subjects

CLEAN = ('<testsuites><testsuite name="s"><testcase classname="c" name="t"><properties>'
         '<property name="verifies" value="a:FR-1"/></properties></testcase></testsuite></testsuites>')
WORD = "zanzibar"  # made up: in no RESULTS_TEXTS entry

# place -> (the planted file, the problem that names the place)
PLANTS = {
    "comment-in-root": (CLEAN.replace("<testsuites>", f"<testsuites><!-- {WORD} -->"), "comment in <testsuites>"),
    "comment-after-root": (CLEAN + f"<!-- {WORD} -->", "comment outside the root"),
    "pi-before-root": (f"<?{WORD} quill?>" + CLEAN, "processing instruction outside the root"),
    "pi-in-root": (CLEAN.replace('<testsuite name="s">', f'<testsuite name="s"><?{WORD}?>'),
                   "processing instruction in <testsuite>"),
    "tail-after-testcase": (CLEAN.replace("</testcase>", f"</testcase>{WORD}"), "text after </testcase>"),
    "property-text": (CLEAN.replace('value="a:FR-1"/>', f'value="a:FR-1">{WORD}</property>'), "text in <property>"),
    "testcase-text": (CLEAN.replace('name="t">', f'name="t">{WORD}'), "text in <testcase>"),
    "testsuite-text": (CLEAN.replace('<testsuite name="s">', f'<testsuite name="s">{WORD}'), "text in <testsuite>"),
}


@pytest.mark.verifies("gantry:CON-3")
def test_the_clean_file_passes():
    assert results_scrub_problems("samples/x/results-x.xml", CLEAN.encode(), None) == []


@pytest.mark.verifies("gantry:CON-3")
@pytest.mark.parametrize("place", list(PLANTS))
def test_the_scrub_finds_plain_words(place):
    planted, problem = PLANTS[place]
    assert problem in results_scrub_problems("samples/x/results-x.xml", planted.encode(), None)


@pytest.mark.verifies("gantry:CON-3")
def test_node_summary_comments_pass():
    data = (ROOT / "tests" / "fixtures" / "verification" / "node_shape.xml").read_bytes()
    assert data.count(b"<!--") == 8
    assert results_scrub_problems("tests/fixtures/verification/node_shape.xml", data, None) == []
    for comment in ("tests two", "passes 2", "tests 2 more"):
        planted = data.replace(b"<!-- tests 2 -->", f"<!-- {comment} -->".encode())
        assert "comment in <testsuites>" in results_scrub_problems("x.xml", planted, None), comment


@pytest.mark.verifies("gantry:CON-3")
def test_every_current_sample_still_passes():
    subjects = results_subjects()
    assert len(subjects) == RESULTS_SUBJECTS
    for path in subjects:
        relative = path.relative_to(ROOT).as_posix()
        assert results_scrub_problems(relative, path.read_bytes(), None) == [], relative
