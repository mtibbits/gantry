"""tools/runner_tap.py: a results file as TAP, and its skips against the allowed list (#323)."""

import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import quoteattr

import pytest

from page_script.gate import require_node

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "runner_tap.py"
ALLOWED = ROOT / "tools" / "runner_allowed_skips.txt"
CHROME = "set GANTRY_CHROME to a Chrome executable to print the evidence pages"
WINDOWS_REASONS = {
    "needs Windows",
    "a junction needs Windows",
    "a /-rooted path is absolute on Linux",
    "folder names that differ in case are one folder on Windows",
    "an open file blocks rename and delete only on Windows",
    "taskkill.exe is a Windows program",
    "devagent's Git Bash spelling is Windows'",
    "on Linux nothing ends them",
    "job objects are Windows'",
}


def case(name, *children, module="tests.test_a"):
    """One testcase element: children are tags, or (tag, message) pairs."""
    inner = "".join(
        f"<{c}/>" if isinstance(c, str)
        else f'<{c[0]} type="pytest.skip" message={quoteattr(c[1])}>somefile.py:1: {c[1]}</{c[0]}>'
        for c in children
    )
    return f"<testcase classname={quoteattr(module)} name={quoteattr(name)} time=\"0.1\">{inner}</testcase>"


def results(*cases):
    return ('<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest">'
            + "".join(cases) + "</testsuite></testsuites>")


@pytest.fixture
def run(tmp_path):
    """Run the tool on a results text and an allowed text (None: no such file); the streams as bytes."""
    def go(xml, allowed=""):
        for name, text in (("pytest.xml", xml), ("allowed.txt", allowed)):
            if text is not None:
                (tmp_path / name).write_bytes(text.encode("utf-8"))
        return subprocess.run([sys.executable, str(TOOL), str(tmp_path / "pytest.xml"), str(tmp_path / "allowed.txt")],
                              capture_output=True)
    return go


def test_stream_is_exact(run):
    ran = run(results(case("test_ok"), case("test_no", "failure"), case("test_err[a b]", "error"),
                      case("test_skip", ("skipped", "needs  Windows"))),
              "# why\n\ntests.test_a::test_skip | needs Windows\n")
    assert ran.stdout == (b"1..4\n"
                          b"ok 1 tests.test_a::test_ok\n"
                          b"not ok 2 tests.test_a::test_no\n"
                          b"not ok 3 tests.test_a::test_err[a b]\n"
                          b"ok 4 tests.test_a::test_skip # SKIP needs Windows\n")
    assert ran.stderr == b""
    assert ran.returncode == 1


def test_all_passed_is_exit_0(run):
    ran = run(results(case("test_ok")))
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, b"1..1\nok 1 tests.test_a::test_ok\n", b"")


def test_counts_match_the_results_file(run):
    xml = results(*[case(f"test_{i}", *(["failure"] if i % 5 == 0 else [("skipped", "why")] if i % 3 == 0 else []))
                    for i in range(40)])
    ran = run(xml)
    lines = ran.stdout.decode("utf-8").splitlines()
    cases = list(ET.fromstring(xml).iter("testcase"))
    failed = sum(c.find("failure") is not None for c in cases)
    skipped = sum(c.find("skipped") is not None for c in cases)
    assert failed and skipped
    assert lines[0] == f"1..{len(cases)}"
    assert len(lines) == 1 + len(cases)
    assert sum(line.startswith("not ok ") for line in lines) == failed
    assert sum(line.startswith("ok ") and " # SKIP " in line for line in lines) == skipped


def test_unlisted_skip_fails_and_names_the_test(run):
    ran = run(results(case("test_ok"), case("test_new[a#b]", ("skipped", "no # tool"))))
    assert ran.returncode == 1
    assert ran.stderr.decode().splitlines() == ["runner_suite: skip not allowed: tests.test_a::test_new[a#b]: no # tool"]
    assert ran.stdout == b"1..2\nok 1 tests.test_a::test_ok\nok 2 tests.test_a::test_new[a%23b] # SKIP no %23 tool\n"


@pytest.mark.parametrize("name, reason", [("test_other", "needs Windows"), ("test_a", "another reason")],
                         ids=["listed-reason-on-another-test", "listed-test-with-another-reason"])
def test_test_and_reason_must_both_match(run, name, reason):
    ran = run(results(case(name, ("skipped", reason))), "tests.test_a::test_a | needs Windows\n")
    assert ran.returncode == 1
    assert f"tests.test_a::{name}: {reason}" in ran.stderr.decode()


def test_names_cannot_carry_tap(run):
    name = "test_x[a\nok 7 # SKIP b\u2028not ok 9]".replace("\n", "&#10;")
    xml = results(case("PLACE")).replace("PLACE", name)
    ran = run(xml)
    assert ran.returncode == 0
    assert ran.stdout.decode("utf-8").splitlines() == ["1..1", "ok 1 tests.test_a::test_x[a ok 7 %23 SKIP b not ok 9]"]


def test_teardown_error_after_a_skip_is_a_failure(run):
    ran = run(results(case("test_a", ("skipped", "needs Windows"), "error")), "tests.test_a::test_a | needs Windows\n")
    assert (ran.returncode, ran.stdout) == (1, b"1..1\nnot ok 1 tests.test_a::test_a\n")


@pytest.mark.parametrize("xml, allowed, named", [
    (None, "", "pytest.xml"),
    (results(case("test_ok"))[:-20], "", "pytest.xml"),
    (results(), "", "no test"),
    (results(case("test_ok")), "tests.test_a::test_a needs Windows\n", "line 1"),
    (results(case("test_ok")), "# x\na::b | c\na::b |  c\n", "line 3"),
    (results(case("test_ok")), None, "allowed.txt"),
], ids=["missing", "truncated", "no-testcase", "bad-list", "repeated-entry", "no-list"])
def test_no_stream_without_results(run, xml, allowed, named):
    ran = run(xml, allowed)
    assert (ran.returncode, ran.stdout) == (2, b"")
    assert ran.stderr.startswith(b"runner_suite: ") and named in ran.stderr.decode()
    assert len(ran.stderr.splitlines()) == 1


def test_crlf_list_reads_the_same(run):
    ran = run(results(case("test_a", ("skipped", "needs Windows"))),
              "# a comment\r\n\r\ntests.test_a::test_a | needs Windows\r\n")
    assert (ran.returncode, ran.stderr) == (0, b"")


def test_usage(tmp_path):
    ran = subprocess.run([sys.executable, str(TOOL)], capture_output=True)
    assert (ran.returncode, ran.stdout) == (2, b"")
    assert b"usage" in ran.stderr


# --- the list itself -------------------------------------------------------------------------


def listed():
    lines = [line for line in ALLOWED.read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]
    return [tuple(line.split(" | ", 1)) for line in lines]


def test_allowed_list_holds_only_windows_and_chrome():
    rows = listed()
    assert len(rows) > 15
    assert [row for row in rows if row[1] == CHROME] == [("tests.test_print_tools::test_print_pages_prints_and_measures", CHROME)]
    assert {reason for _, reason in rows} - {CHROME} <= WINDOWS_REASONS


@pytest.mark.skipif(os.name == "nt", reason="the list is of what skips on Linux")
def test_allowed_list_is_what_skips_here(tmp_path):
    """Every row skips here, with its reason: a renamed test or a dead row goes red."""
    require_node()
    rows = listed()
    ids = []
    for test, _ in rows:
        module, name = test.split("::", 1)
        ids.append(f"{module.replace('.', '/')}.py::{name}")
    env = {k: v for k, v in os.environ.items()
           if k not in ("GANTRY_CHROME", "PYTEST_ADDOPTS") and not k.startswith("PYTEST_XDIST")}
    out = tmp_path / "listed.xml"
    ran = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--junitxml", str(out), *ids],
                         cwd=ROOT, env=env, capture_output=True, text=True)
    assert ran.returncode == 0, ran.stdout[-3000:] + ran.stderr[-1000:]
    skipped = {(f"{c.get('classname')}::{c.get('name')}", re.sub(r"\s+", " ", c.find("skipped").get("message")))
               for c in ET.parse(out).getroot().iter("testcase") if c.find("skipped") is not None}
    assert skipped == set(rows)
