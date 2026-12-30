"""tools/runner_deps.sh: the directory tools/runner_suite.sh reads, checked and filled (#323)."""

import shutil

import pytest

from helpers_runner import (
    DEV,
    FLOOR,
    LATEST,
    NODE,
    ROOT,
    lock_key,
    needs_linux,
    put_node,
    put_python,
    run_script,
    runner,  # noqa: F401  a fixture
    snapshot,
    write,
)
from test_page_checkers import NODE_FLOOR

pytestmark = needs_linux


def check(runner, *args):
    return run_script(runner.tmp, runner.checkout / "tools" / "runner_deps.sh", "--check", *(args or [runner.store]))


# --- --check -----------------------------------------------------------------------------------


def expected_lines(runner):
    store = runner.store.resolve()
    return [f"node={store}/node/{NODE}", f"modules={store}/page-script/{lock_key(runner.checkout)}/node_modules",
            f"python={store}/python/20260101T000000Z", f"floor={store}/devagent/{FLOOR}", f"latest={store}/devagent/{LATEST}"]


def test_check_prints_this_commits_paths(runner):
    ran = check(runner)
    assert (ran.returncode, ran.stderr) == (0, "")
    assert ran.stdout.splitlines() == expected_lines(runner)


def test_check_without_the_latest_pin(runner):
    (runner.checkout / "tests" / "devagent-latest.pin").unlink()
    shutil.rmtree(runner.store / "devagent" / LATEST)
    ran = check(runner)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines() == expected_lines(runner)[:4]


def bad_item(runner, case):
    """Break one item of the store; the words its line must hold."""
    store, node = runner.store, runner.store / "node"
    unmet = "ERROR: No matching distribution found for stand-in-xdist>=3.9"
    if case.startswith("node"):
        shutil.rmtree(node)
        if case == "node-other-major":
            put_node(store, "26.15.1")
        elif case == "node-below-floor":
            put_node(store, "24.14.9")
        elif case == "node-does-not-run":
            put_node(store).write_bytes(b"#!/bin/sh\nexit 3\n")
        return "Node.js 24 (at least 24.15.0)"
    if case == "modules-missing":
        shutil.rmtree(store / "page-script")
        return "page-script modules (jsdom)"
    if case.startswith("python"):
        shutil.rmtree(store / "python")
        if case == "python-unmet":
            put_python(store, unmet=unmet)
            return f"Python environment ({' '.join(DEV)}): {store.resolve()}/python/20260101T000000Z: {unmet}"
        if case == "python-holds-gantry":
            put_python(store, gantry=True)
            return "holds gantry itself"
        if case == "python-does-not-run":
            (put_python(store) / "bin" / "python").unlink()
        return f"Python environment ({' '.join(DEV)})"
    tag = FLOOR if case == "floor-missing" else LATEST
    shutil.rmtree(store / "devagent" / tag)
    return f"devagent checkout {tag}"


@pytest.mark.parametrize("case", [
    "node-missing", "node-other-major", "node-below-floor", "node-does-not-run", "modules-missing", "python-missing",
    "python-unmet", "python-holds-gantry", "python-does-not-run", "floor-missing", "latest-missing"])
def test_check_names_the_bad_item(runner, case):
    named = bad_item(runner, case)
    ran = check(runner)
    assert (ran.returncode, ran.stdout) == (1, "")
    assert len(ran.stderr.splitlines()) == 1, ran.stderr
    assert ran.stderr.startswith("runner_deps: ") and named in ran.stderr
    assert ran.stderr.endswith(f"; install it with: sudo tools/runner_deps.sh {runner.store.resolve()}\n")


def test_check_of_an_absent_folder_names_node(runner):
    ran = check(runner, runner.tmp / "nowhere")
    assert (ran.returncode, ran.stdout) == (1, "")
    assert "Node.js 24" in ran.stderr and f"sudo tools/runner_deps.sh {runner.tmp / 'nowhere'}" in ran.stderr
    assert not (runner.tmp / "nowhere").exists()


def test_check_takes_any_candidate_that_passes(runner):
    """The newest name is tried first; a bad one is passed over."""
    put_node(runner.store, "24.9.0")
    put_node(runner.store, "26.15.1")
    put_python(runner.store, "20270101T000000Z", unmet="ERROR: no")
    ran = check(runner)
    assert (ran.returncode, ran.stdout.splitlines()) == (0, expected_lines(runner)), ran.stderr


@pytest.mark.parametrize("pin", ["../x", "devagent--v1.0.0/../x", "v1.0.0", "", "devagent--v1.0.0\ndevagent--v2.0.0"])
def test_check_refuses_a_bad_pin(runner, pin):
    write(runner.checkout / "tests" / "devagent.pin", pin + "\n")
    ran = check(runner)
    assert (ran.returncode, ran.stdout) == (1, "")
    assert "tests/devagent.pin does not name a devagent release" in ran.stderr


@pytest.mark.parametrize("text", ["", 'node-version: "24"\nnode-version: "26"\n', "node-version: lts\n"],
                         ids=["none", "two", "no-number"])
def test_check_refuses_an_unclear_node_major(runner, text):
    write(runner.checkout / ".github" / "workflows" / "test.yml", text)
    ran = check(runner)
    assert (ran.returncode, ran.stdout) == (1, "")
    assert "test.yml does not name one Node.js major" in ran.stderr


def test_check_refuses_a_requirement_that_is_an_option(runner):
    write(runner.checkout / "pyproject.toml", '[project.optional-dependencies]\ndev = ["--index-url=x"]\n')
    ran = check(runner)
    assert (ran.returncode, ran.stdout) == (1, "")
    assert "pyproject.toml" in ran.stderr


def test_check_changes_nothing(runner):
    before = snapshot(runner.store), snapshot(runner.checkout)
    assert check(runner).returncode == 0
    assert (snapshot(runner.store), snapshot(runner.checkout)) == before


def test_node_floor_agrees():
    lines = (ROOT / "tools" / "runner_deps.sh").read_text(encoding="utf-8").splitlines()
    assert "NODE_FLOOR=" + ".".join(map(str, NODE_FLOOR)) in lines


@pytest.mark.parametrize("args", [[], ["a", "b"], ["--fill", "a"], ["--check"], ["--check", "a", "b"], [""]])
def test_usage(runner, args):
    ran = run_script(runner.tmp, runner.checkout / "tools" / "runner_deps.sh", *args)
    assert (ran.returncode, ran.stdout) == (2, "")
    assert ran.stderr.startswith("usage: tools/runner_deps.sh [--check] <dir>")
