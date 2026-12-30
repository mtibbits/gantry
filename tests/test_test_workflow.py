"""test.yml's shape: Linux runs pytest, and both Windows legs run the results command (#245)."""

import pytest

from helpers_docs import markdown_text
from test_git_floor_workflow import PYTEST_RUN, TEST, TEST_JOB
from test_pages_workflow import _get, _steps, read_workflow

LINUX, WINDOWS = "runner.os == 'Linux'", "runner.os == 'Windows'"
SUITE_STEPS = [
    {"run": PYTEST_RUN, "if": LINUX},
    {"run": "python tools/suite_results.py", "if": WINDOWS},
    {"run": "test -f out/test-results/pytest.xml", "if": WINDOWS, "shell": "bash"},
]
MATRIX = {"os": "[ubuntu-latest, windows-latest]", "python": '["3.11", "3.x"]'}  # as the reader gives it


def ci_problems(text):
    tree = read_workflow(text)
    job = _get(tree, "jobs", TEST_JOB)
    steps = _steps(tree, TEST_JOB)
    problems = []
    if [s for s in steps if any(w in s.get("run", "") for w in ("pytest", "suite_results"))] != SUITE_STEPS:
        problems.append("suite: the steps that name pytest or the results command are not the three pinned")
    if _get(job, "strategy", "matrix") != MATRIX:
        problems.append("matrix: the legs are not as pinned")
    if {"env", "defaults"} & set(tree) or {"env", "defaults", "if", "continue-on-error"} & set(job):
        problems.append("bypass: the workflow or job sets env, defaults, if or continue-on-error")
    if [s for s in steps if {"env", "continue-on-error"} & set(s)]:
        problems.append("bypass: a step sets env or continue-on-error")
    return problems


def test_ci_runs_the_results_command_on_windows():
    assert ci_problems(markdown_text(TEST)) == []


TOOL_STEP = "      - run: python tools/suite_results.py\n"
PYTHONS = '        python: ["3.11", "3.x"]\n'


@pytest.mark.parametrize("old, new, rule", [
    (TOOL_STEP, "      - run: python -m pytest -q -rs\n", "suite"),
    (TOOL_STEP, "      - run: python tools/suite_results.py || true\n", "suite"),
    (TOOL_STEP, TOOL_STEP + "        continue-on-error: true\n", "bypass"),
    ("    runs-on: ", "    env:\n      PYTEST_ADDOPTS: --co\n    runs-on: ", "bypass"),
    ("test -f out/test-results/pytest.xml", "echo out/test-results/pytest.xml", "suite"),
    ("--dist loadfile\n        if: runner.os == 'Linux'\n", "--dist loadfile\n", "suite"),
    (PYTHONS, PYTHONS + "        exclude:\n          - os: windows-latest\n            python: \"3.x\"\n", "matrix"),
], ids=["pytest-again", "or-true", "continue-on-error", "job-env", "no-file-check", "both-on-windows", "one-leg"])
def test_ci_planted(old, new, rule):
    text = markdown_text(TEST)
    assert text.count(old) == 1
    problems = ci_problems(text.replace(old, new))
    assert any(p.startswith(rule + ": ") for p in problems), problems
