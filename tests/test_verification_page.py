"""Verification on the worksite page and in the trace report (#74).

#72 decides each requirement's verification state once per run; this file
pins how the worksite page draws it: each requirements row's state, notes,
what sits below it and its linked tests, the trace report's verification
categories, and the `trace <site>:` line's appended counts. A site without
evidence renders and prints exactly as before. docs/worksite-page.md
"Reading the trace" is the contract.
"""

from xml.sax.saxutils import quoteattr

import helpers_portfolio as hp
from helpers_config import add_site_key, sample_build
from test_trace_page import installation

# One open leaf with an issue id: a site's WBS.md when the test does not care about its leaves.
ONE_LEAF = hp.source(b"# A\n\n- [ ] One {issue: Issue-1}\n", hp.node("One", issue="Issue-1"), start=3)
RUN_AT = "2026-12-09T10:00:00+00:00"
_OUTCOME_TAG = {"failed": "<failure/>", "errored": "<error/>", "skipped": "<skipped/>", "passed": ""}


def results_xml(*cases, commit=None, timestamp=RUN_AT) -> bytes:
    """JUnit XML text: each case is (classname, name, outcome, verifies property
    value or None). Every attribute is written with quoteattr, so any text
    reaches the reader as written."""
    body = []
    for classname, name, outcome, verifies in cases:
        props = ("" if verifies is None else
                 f'<properties><property name="verifies" value={quoteattr(verifies)}/></properties>')
        body.append(f"<testcase classname={quoteattr(classname)} name={quoteattr(name)}>"
                    f"{props}{_OUTCOME_TAG[outcome]}</testcase>")
    suite_props = ("" if commit is None else
                   f'<properties><property name="commit" value={quoteattr(commit)}/></properties>')
    stamp = "" if timestamp is None else f" timestamp={quoteattr(timestamp)}"
    return (f'<testsuites><testsuite name="s"{stamp}>{suite_props}{"".join(body)}</testsuite></testsuites>'
            .encode("utf-8"))


def evidence_install(tmp_path, xml, *, reqs, key=True, extra_files=(), sites=None):
    """An installation in tmp_path (test_trace_page.installation): `reqs` maps
    each in-trace site to its requirements text, `sites` each site to its
    WBS.md source (default: ONE_LEAF for each site of `reqs`). `xml` is
    written to a.xml; `key` True gives site `a` the key `verification =
    "a.xml"`, a string is the key's TOML value as written, False adds none.
    `extra_files` is (name, bytes) pairs written beside it. Returns the
    config path."""
    path = installation(tmp_path, sites if sites is not None else dict.fromkeys(reqs, ONE_LEAF), reqs)
    (tmp_path / "a.xml").write_bytes(xml)
    for name, data in extra_files:
        (tmp_path / name).write_bytes(data)
    if key:
        add_site_key(path, "a", "verification = " + ('"a.xml"' if key is True else key) + "\n")
    return path


def sample_models(tmp_path):
    """{site: page model} of a full build on a samples copy."""
    return sample_build(tmp_path).page_models
