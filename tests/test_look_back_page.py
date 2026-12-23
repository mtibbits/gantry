"""The look-back page (#299): gantry/views/look_back.py, drawn from constructed documents.

The page is only the view's output: no build writes it yet. Every page here is drawn from a document
that went through the portfolio reader (helpers_look_back). docs/look-back.md states the page.
"""

from page_safety import page_findings


# --- the page rules -------------------------------------------------------------------------------


def test_rules_allow_a_pattern():
    svg = '<svg><defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse"{}></pattern></defs></svg>'
    assert page_findings(svg.format("")) == []
    (found,) = page_findings(svg.format(' patternTransform="rotate(45)"'))
    assert (found.rule, found.tag, found.attr) == ("attribute", "pattern", "patterntransform")
