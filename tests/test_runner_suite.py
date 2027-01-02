"""tools/runner_suite.sh: the whole suite as one TAP stream, from a prepared directory (#323)."""

import json
import os
import re
import shutil
import signal
import time

import pytest

import suite_results

from helpers_runner import (
    FLOOR,
    JSDOM,
    LATEST,
    NODE,
    OTHER,
    PROVENANCE,
    ROOT,
    break_item,
    case,
    commit,
    git,
    lock_key,
    make_downloads,
    needs_linux,
    put_devagent,
    results,
    run_script,
    runner,  # noqa: F401  a fixture
    runner_template,  # noqa: F401  the one it copies
    snapshot,
    start_script,
    write,
)
from test_samples import ls_files

pytestmark = needs_linux

# What the runner's counter reads, at the start of a line of its joined log; anything else it ignores.
PLAN, POINT, BAIL = re.compile(r"1\.\.[0-9]+"), re.compile(r"(ok|not ok)( .*|)"), re.compile(r"Bail out!.*")
OWN = ("suite: ", "runner_suite: ", "runner_deps: ")
GREEN = results(case("test_ok"), case("test_windows", ("skipped", "needs Windows")))
RED = results(case("test_ok"), case("test_no", "failure"))


def suite(runner, env=None, cwd=None, **plan):
    """Run the script with the stand-in suite doing `plan`; its joined output in `log`."""
    write(runner.checkout.parent / "plan.json", json.dumps(plan))
    (runner.checkout.parent / "seen.json").unlink(missing_ok=True)
    ran = run_script(runner.tmp, runner.checkout / "tools" / "runner_suite.sh", cwd=cwd,
                     env={"GANTRY_SUITE_DEPS": str(runner.store), **(env or {})})
    ran.log = (ran.stdout + ran.stderr).splitlines()
    return ran


def seen(runner):
    return json.loads((runner.checkout.parent / "seen.json").read_text(encoding="utf-8"))


def assert_no_tap(ran):
    assert not [line for line in ran.log if PLAN.fullmatch(line) or POINT.fullmatch(line) or BAIL.fullmatch(line)]


# --- the stream ---------------------------------------------------------------------------------


def test_one_stream_whatever_the_suite_prints(runner):
    noise = "1..5\nok 1 x\nnot ok 2\nBail out!\n"
    ran = suite(runner, xml=GREEN, out=noise + "ok 3 no newline", err=noise + "1..9")
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "1..2\nok 1 tests.test_a::test_ok\nok 2 tests.test_a::test_windows # SKIP needs Windows\n"
    assert [line for line in ran.log if PLAN.fullmatch(line)] == ["1..2"]
    assert len([line for line in ran.log if POINT.fullmatch(line)]) == 2
    assert all(line.startswith(OWN) for line in ran.stderr.splitlines()), ran.stderr
    assert "suite: Bail out!" in ran.stderr.splitlines()


@pytest.mark.parametrize("xml, code", [(RED, 1), (RED, 0), (GREEN, 1)], ids=["both", "only-the-file", "only-the-code"])
def test_failing_test_fails(runner, xml, code):
    ran = suite(runner, xml=xml, code=code)
    assert ran.returncode == 1
    assert ("not ok 2 tests.test_a::test_no" in ran.stdout.splitlines()) == (xml is RED)


def test_unlisted_skip_fails_and_names_the_test(runner):
    ran = suite(runner, xml=results(case("test_ok"), case("test_new", ("skipped", "no such tool"))))
    assert ran.returncode == 1
    assert "runner_suite: skip not allowed: tests.test_a::test_new: no such tool" in ran.stderr.splitlines()
    assert ran.stdout.splitlines()[0] == "1..2"


@pytest.mark.parametrize("earlier", [True, False], ids=["earlier-file", "no-file"])
@pytest.mark.parametrize("code", [0, 1, 3, 5, 137])
def test_no_result_no_tap(runner, code, earlier):
    """An earlier green results file is not read; Python itself exits 1 when the suite's tool cannot start."""
    if earlier:
        write(runner.checkout / "out" / "test-results" / "pytest.xml", GREEN)
    ran = suite(runner, code=code, err="suite_results: the reason")
    assert ran.returncode == 2
    assert_no_tap(ran)
    assert "suite: suite_results: the reason" in ran.stderr.splitlines(), "an unfinished last line is shown too"
    assert ("suite_results: the reason; if the directory holds it" if code == 5
            else f"runner_suite: tools/suite_results.py exited {code}{' and wrote no results file' * (code < 2)}, so there is no result"
            ) in ran.stderr


def test_the_file_read_is_the_one_the_suite_writes():
    script = (ROOT / "tools" / "runner_suite.sh").read_text(encoding="utf-8")
    assert f"\nresults={suite_results.STABLE_TEXT}\n" in script


def test_usage(runner):
    ran = run_script(runner.tmp, runner.checkout / "tools" / "runner_suite.sh", "-k")
    assert (ran.returncode, ran.stdout) == (2, "")
    assert "usage: tools/runner_suite.sh" in ran.stderr


# --- what must be there ---------------------------------------------------------------------------


@pytest.mark.parametrize("item", ["node-missing", "node-other-major", "modules-missing", "python-missing", "python-unmet",
                                  "floor-missing", "latest-missing"])
def test_missing_item_stops_before_the_suite(runner, item):
    named = break_item(runner, item)
    ran = suite(runner, xml=GREEN)
    assert ran.returncode == 2
    assert_no_tap(ran)
    assert named in ran.stderr and "sudo tools/runner_deps.sh " in ran.stderr
    assert not (runner.checkout.parent / "seen.json").exists()


@pytest.mark.parametrize("item", ["jsdom", "floor", "latest"])
def test_suite_results_catches_wrong_versions(runner, item):
    """The versions the script leaves to the real tools/suite_results.py; its line and ours are one, and the
    command in it leads to the folder that must go."""
    shutil.copy(ROOT / "tools" / "suite_results.py", runner.checkout / "tools" / "suite_results.py")
    commit(runner.checkout)
    if item == "jsdom":
        folder = runner.store / "page-script" / lock_key(runner.checkout)
        write(folder / "node_modules" / "jsdom" / "package.json", '{"version": "1.0.0"}')
        named = f"jsdom {JSDOM} in "
    else:
        tag = FLOOR if item == "floor" else LATEST
        folder = runner.store / "devagent" / tag
        shutil.rmtree(folder)
        put_devagent(runner.store, runner.devagent, tag, at=OTHER)
        named = "GANTRY_DEVAGENT_DIR at " if item == "floor" else "GANTRY_DEVAGENT_LATEST_DIR holds devagent 3.0.0"
    ran = suite(runner)
    assert ran.returncode == 2
    assert_no_tap(ran)
    [line] = [line for line in ran.stderr.splitlines() if line.startswith("runner_suite: suite_results: not a full run: ")]
    assert named in line and f"run: sudo tools/runner_deps.sh {runner.store} " in line
    assert not (runner.checkout / "out" / "test-results" / "pytest.xml").exists()
    filled = run_script(runner.tmp, runner.checkout / "tools" / "runner_deps.sh", runner.store,
                        env=make_downloads(runner.tmp, runner.devagent))
    assert filled.returncode == 1
    assert f"{folder} is there but " in filled.stderr


# --- what the suite is given ------------------------------------------------------------------------


def test_gantry_on_path_is_this_commit(runner):
    assert suite(runner, xml=GREEN).returncode == 0
    assert seen(runner)["gantry"] == "first"
    write(runner.checkout / "gantry" / "cli.py", "import sys\ndef main():\n    print('second', sys.argv[1:])\n    return 0\n")
    commit(runner.checkout)
    assert suite(runner, xml=GREEN).returncode == 0
    assert seen(runner)["gantry"] == "second ['word']"


def test_gantry_is_not_the_working_folders_and_keeps_the_callers_path(runner):
    other = runner.tmp / "other"
    write(other / "gantry" / "__init__.py", "")
    write(other / "gantry" / "__main__.py", "print('the wrong one')\n")
    write(runner.checkout / "gantry" / "cli.py", "import os\ndef main():\n    print(os.environ['PYTHONPATH'])\n    return 0\n")
    commit(runner.checkout)
    assert suite(runner, xml=GREEN, gantry_in=str(other), env={"PYTHONPATH": "/callers"}).returncode == 0
    assert seen(runner)["gantry"] == f"{runner.checkout}:/callers"


def test_a_relative_directory_is_the_callers(runner):
    ran = suite(runner, xml=GREEN, env={"GANTRY_SUITE_DEPS": "store"}, cwd=runner.tmp)
    assert ran.returncode == 0, ran.stderr
    ran = suite(runner, xml=GREEN, env={"GANTRY_SUITE_DEPS": "gone"}, cwd=runner.tmp)
    assert ran.stderr.splitlines()[-1].endswith(f"sudo tools/runner_deps.sh {runner.tmp}/gone")


def test_each_commit_gets_its_own_devagent(runner):
    assert suite(runner, xml=GREEN).returncode == 0
    first = seen(runner)["env"]["GANTRY_DEVAGENT_DIR"]
    write(runner.checkout / "tests" / "devagent.pin", OTHER + "\n")
    write(runner.checkout / PROVENANCE, json.dumps({"devagent_commit": runner.commits[OTHER]}))
    commit(runner.checkout)
    put_devagent(runner.store, runner.devagent, OTHER)
    assert suite(runner, xml=GREEN).returncode == 0
    second = seen(runner)["env"]["GANTRY_DEVAGENT_DIR"]
    assert [os.path.basename(p) for p in (first, second)] == [FLOOR, OTHER]
    assert git(second, "rev-parse", "HEAD").strip() == runner.commits[OTHER]


def test_no_latest_pin_asks_for_no_second_checkout(runner):
    assert suite(runner, xml=GREEN).returncode == 0
    assert os.path.basename(seen(runner)["env"]["GANTRY_DEVAGENT_LATEST_DIR"]) == LATEST
    (runner.checkout / "tests" / "devagent-latest.pin").unlink()
    commit(runner.checkout)
    shutil.rmtree(runner.store / "devagent" / LATEST)
    ran = suite(runner, xml=GREEN, env={"GANTRY_DEVAGENT_LATEST_DIR": "somewhere"})
    assert ran.returncode == 0, ran.stderr
    assert "GANTRY_DEVAGENT_LATEST_DIR" not in seen(runner)["env"]


def test_checkouts_are_trusted_through_the_environment(runner):
    """Git refuses another account's checkout; the script's variables answer that, and keep the caller's."""
    write(runner.tmp / "home" / ".gitconfig", "[safe]\n\tdirectory = *\n")  # a host may trust every folder already
    ran = suite(runner, xml=GREEN, env={"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "caller.own", "GIT_CONFIG_VALUE_0": "kept"})
    assert ran.returncode == 0, ran.stderr
    saw = seen(runner)
    assert "dubious ownership" in saw["untrusted"]
    assert saw["trusted"] == runner.commits[FLOOR]
    assert saw["callers"] == "kept"


def test_node_and_ci_are_set(runner):
    assert suite(runner, xml=GREEN).returncode == 0
    saw = seen(runner)
    assert saw["node"] == "v24.15.0" and saw["env"]["CI"] == "true"
    assert str(runner.store / "node" / NODE / "bin") in saw["env"]["PATH"].split(":")


def test_the_run_says_what_it_used(runner):
    ran = suite(runner, xml=GREEN)
    sha = git(runner.checkout, "rev-parse", "HEAD").strip()
    assert (f"runner_suite: commit {sha}; Node.js v24.15.0; {FLOOR} {LATEST}; {runner.store} is writable for this account"
            in ran.stderr.splitlines())


@pytest.mark.skipif(os.name != "nt" and os.geteuid() == 0, reason="root can write everywhere")
def test_one_writable_folder_makes_the_directory_writable(runner):
    folders = [runner.store, *(p for p in runner.store.rglob("*") if p.is_dir() and not p.is_symlink())]
    try:
        for folder in folders:
            folder.chmod(0o555)
        assert f"{runner.store} is not writable for this account" in suite(runner, xml=GREEN).stderr
        modules = f"page-script/{lock_key(runner.checkout)}"
        for name in (".", "node", f"node/{NODE}", modules, f"{modules}/node_modules", f"devagent/{FLOOR}"):
            (runner.store / name).chmod(0o755)
            assert f"{runner.store} is writable for this account" in suite(runner, xml=GREEN).stderr, name
            (runner.store / name).chmod(0o555)
    finally:
        for folder in folders:
            folder.chmod(0o755)


# --- what it leaves ------------------------------------------------------------------------------------


@pytest.mark.parametrize("before", ["nothing", "stale-link", "right-link"])
def test_modules_link(runner, before):
    link = runner.checkout / "tests" / "page_script" / "node_modules"
    modules = runner.store / "page-script" / lock_key(runner.checkout) / "node_modules"
    if before != "nothing":
        link.symlink_to(modules if before == "right-link" else runner.tmp / "gone")
    ran = suite(runner, xml=GREEN)
    assert ran.returncode == 0, ran.stderr
    saw = seen(runner)
    assert (saw["link"], saw["jsdom"], saw["status"]) == (str(modules), True, "")
    assert link.is_symlink() == (before == "right-link")
    assert "runner_suite: git status: clean" in ran.stderr.splitlines()


def test_a_real_node_modules_is_refused(runner):
    folder = runner.checkout / "tests" / "page_script" / "node_modules"
    write(folder / "jsdom" / "package.json", "{}")
    before = snapshot(folder)
    ran = suite(runner, xml=GREEN)
    assert ran.returncode == 2
    assert_no_tap(ran)
    assert "tests/page_script/node_modules is a real folder" in ran.stderr
    assert snapshot(folder) == before


def test_a_run_that_litters_fails(runner):
    ran = suite(runner, xml=GREEN, litter=["left.txt"])
    assert ran.returncode == 1
    assert ran.stderr.splitlines()[-2:] == ["runner_suite: the run changed git status:", "runner_suite:   ?? left.txt"]


def test_a_run_without_a_result_stays_an_error_when_it_litters(runner):
    assert suite(runner, code=3, litter=["left.txt"]).returncode == 2


def test_a_git_status_that_fails_is_never_clean(runner):
    """Before the run it stops it; after the run it fails it."""
    index = runner.checkout / ".git" / "index"
    ran = suite(runner, xml=GREEN, spoil=".git/index")
    assert ran.returncode == 1
    assert "runner_suite: git status failed, so what the run left behind is not known" in ran.stderr.splitlines()
    assert index.read_bytes() == b""
    ran = suite(runner, xml=GREEN)
    assert ran.returncode == 2
    assert_no_tap(ran)
    assert ran.stderr.splitlines()[-1] == "runner_suite: git status failed in this checkout"
    assert "git status: clean" not in ran.stderr


def test_a_stopped_run_leaves_nothing(runner):
    """A runner's time limit signals the whole process group."""
    write(runner.checkout.parent / "plan.json", json.dumps({"xml": GREEN, "sleep": 60}))
    link = runner.checkout / "tests" / "page_script" / "node_modules"
    results_file = runner.checkout / "out" / "test-results" / "pytest.xml"
    with start_script(runner.tmp, runner.checkout / "tools" / "runner_suite.sh",
                      env={"GANTRY_SUITE_DEPS": str(runner.store)}) as ran:
        until = time.monotonic() + 60
        while not results_file.exists() and time.monotonic() < until:
            time.sleep(0.05)
        assert link.is_symlink()
        os.killpg(ran.pid, signal.SIGTERM)
        out, _ = ran.communicate(timeout=60)
    assert (ran.returncode, out) == (143, "")
    assert not link.is_symlink()
    assert list((runner.tmp / "tmp").iterdir()) == []


def test_a_checkout_that_was_dirty_before_passes(runner):
    write(runner.checkout / "mine.txt", "")
    ran = suite(runner, xml=GREEN)
    assert ran.returncode == 0
    assert "runner_suite: git status: unchanged (1 paths were there before)" in ran.stderr.splitlines()


def test_writes_only_in_the_checkout_and_tmpdir(runner):
    before = snapshot(runner.store)
    assert suite(runner, xml=GREEN).returncode == 0
    assert snapshot(runner.store) == before
    assert list((runner.tmp / "home").iterdir()) == []
    assert list((runner.tmp / "tmp").iterdir()) == []


def test_scripts_are_executable_in_git():
    listed = ls_files(ROOT, "-s", "--", "tools/runner_deps.sh", "tools/runner_suite.sh")
    assert [line.split()[0] for line in listed] == ["100755", "100755"]


# --- the page ---------------------------------------------------------------------------------------------


def test_doc_gives_the_entry_and_the_default():
    """The entry a host copies is in the runner's grammar and names our script; the defaults are the script's."""
    doc = (ROOT / "docs" / "runner-suite.md").read_text(encoding="utf-8")
    script = (ROOT / "tools" / "runner_suite.sh").read_text(encoding="utf-8")
    [entry] = [block for block in re.findall(r"^```\n(.*?)^```$", doc, re.M | re.S) if block.startswith("[gantry/full]\n")]
    keys = dict(line.split(" = ", 1) for line in entry.splitlines()[1:])
    assert list(keys) == ["origin", "root", "command", "jobs", "timeout_min", "parser"]
    assert re.fullmatch(r"[0-9a-f]{40}", keys["root"]) and keys["parser"] == "tap"
    [command] = keys["command"].split(" ")
    assert re.fullmatch(r"[A-Za-z0-9_./=:{}+-]+", command)
    assert os.access(ROOT / command, os.X_OK)
    [(variable, default)] = re.findall(r"\$\{(GANTRY_\w+):-([^}]+)\}", script)
    assert f"`{variable}`" in doc and f"Its default place is `{default}`" in doc
    assert f"sudo tools/runner_deps.sh {default}\n" in doc


def test_doc_lists_every_file_the_fill_reads():
    """The administrator reads that list before running the script as root."""
    doc = (ROOT / "docs" / "runner-suite.md").read_text(encoding="utf-8")
    listed = doc.split("**Read before you run it.**")[1].split("`tools/runner_deps.sh --check <dir>`")[0]
    script = (ROOT / "tools" / "runner_deps.sh").read_text(encoding="utf-8")
    read = set(re.findall(r"(?:tests|\.github)/[\w./-]+\.(?:pin|json|yml)|pyproject\.toml", script))
    assert len(read) >= 6  # what Python would import from the checkout is test_runner_deps.py's
    assert {path for path in read if f"`{path}`" not in listed} == set()
