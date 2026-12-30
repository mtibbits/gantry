"""tools/runner_deps.sh: the directory tools/runner_suite.sh reads, checked and filled (#323)."""

import json
import re
import shutil
import stat
import sys
import tarfile
from types import SimpleNamespace

import pytest

from helpers_runner import (
    DEV,
    FLOOR,
    JSDOM,
    LATEST,
    NODE,
    OTHER,
    PROVENANCE,
    ROOT,
    break_item,
    git,
    lock_file,
    lock_key,
    make_checkout,
    make_devagent,
    make_downloads,
    needs_linux,
    node_archive,
    put_devagent,
    put_node,
    put_python,
    run_script,
    runner,  # noqa: F401  a fixture
    runner_template,  # noqa: F401  the one it copies
    snapshot,
    wheel,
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


@pytest.mark.parametrize("case", [
    "node-missing", "node-other-major", "node-below-floor", "node-does-not-run", "modules-missing", "python-missing",
    "python-unmet", "python-holds-gantry", "python-does-not-run", "floor-missing", "latest-missing"])
def test_check_names_the_bad_item(runner, case):
    named = break_item(runner, case)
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


@pytest.mark.parametrize("requirement", ["--index-url=x", "--pre", "-etests", "tests/evil", "evil.tar.gz", "evil @ file:evil", "file:evil", "x>=1.zip", "", "a\nb"])
def test_check_refuses_a_requirement_that_is_more_than_a_name_and_bounds(runner, requirement):
    """pip takes options, folders, archives and links too, and builds what they name."""
    write(runner.checkout / "pyproject.toml", f"[project.optional-dependencies]\ndev = {json.dumps(['pytest>=7', requirement])}\n")
    ran = check(runner)
    assert (ran.returncode, ran.stdout) == (1, "")
    assert "the dev extra of pyproject.toml" in ran.stderr


@pytest.mark.parametrize("requirement", ["pytest", "pytest-xdist>=3.9", "pytest[testing]~=7.1,!=7.1.2", "pytest==7.*"])
def test_check_takes_a_name_and_bounds(runner, requirement):
    write(runner.checkout / "pyproject.toml", f"[project.optional-dependencies]\ndev = {json.dumps([requirement])}\n")
    assert check(runner).returncode == 0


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


# --- the fill -----------------------------------------------------------------------------------


def fill(world, **env):
    return run_script(world.tmp, world.checkout / "tools" / "runner_deps.sh", world.store, env={**world.env, **env})


@pytest.fixture(scope="module")
def filled(tmp_path_factory):
    """One real fill of a folder that was not there, from local stand-ins; the tests below copy it."""
    tmp = tmp_path_factory.mktemp("fill")
    commits = make_devagent(tmp / "devagent-repo")
    world = SimpleNamespace(tmp=tmp, commits=commits, devagent=tmp / "devagent-repo", store=tmp / "opt" / "deps",
                            checkout=make_checkout(tmp / "tree", commits))
    world.env = make_downloads(tmp, world.devagent)
    # A python3 whose own files anyone may change, as on GitHub's hosted runners: venv copies their modes.
    write(tmp / "bin" / "python3", f'''#!/bin/sh
"{sys.executable}" "$@" || exit
case "$*" in *"-m venv "*) for folder; do :; done; chmod 777 "$folder/bin/activate.fish" ;; esac
''', 0o755)
    world.record = tmp / "record"
    world.ran = fill(world)
    assert world.ran.returncode == 0, world.ran.stderr
    return world


@pytest.fixture
def world(filled, tmp_path):
    """A copy of the filled folder and its checkout, with stand-ins that have been asked nothing yet. Its Python is
    one too, but for test_second_fill_changes_nothing: the real one makes every run slow."""
    copy = SimpleNamespace(tmp=tmp_path, commits=filled.commits, devagent=filled.devagent, store=tmp_path / "deps",
                           checkout=tmp_path / "tree", record=tmp_path / "record", env=make_downloads(tmp_path, filled.devagent))
    shutil.copytree(filled.store, copy.store, symlinks=True, ignore=shutil.ignore_patterns("python"))
    put_python(copy.store)
    shutil.copytree(filled.checkout, copy.checkout, symlinks=True)
    return copy


def calls(world):
    """What the stand-ins were asked for; the web folder is their input."""
    return sorted(p.name for p in world.record.iterdir() if p.name not in ("web", "npm-fails"))


def lines(world, name):
    return (world.record / name).read_text(encoding="utf-8").splitlines()


def test_fill_then_check(filled):
    items = ["Node.js 24 (at least 24.15.0)", "page-script modules (jsdom)", f"Python environment ({' '.join(DEV)})",
             f"devagent checkout {FLOOR}", f"devagent checkout {LATEST}"]
    assert [line for line in filled.ran.stderr.splitlines() if line.startswith("runner_deps: added ")] == [
        f"runner_deps: added {item}" for item in items]
    checked = check(filled)
    assert checked.returncode == 0, checked.stderr
    paths = dict(line.split("=", 1) for line in checked.stdout.splitlines())
    assert list(paths) == ["node", "modules", "python", "floor", "latest"]
    env = filled.store / "python" / paths["python"].rsplit("/", 1)[1]
    assert re.fullmatch(r"\d{8}T\d{6}Z", env.name)
    assert (env / "versions.txt").read_text(encoding="utf-8").splitlines() == ["stand-in-pytest==7.1.0", "stand-in-xdist==3.9.0"]
    assert sorted(p.name for p in filled.store.iterdir()) == ["devagent", "node", "page-script", "python"]


def test_the_job_account_can_read_all_and_write_none(filled):
    """The fill's caller had umask 077; the folder and all in it still open to others, and only to read."""
    for path in [filled.store, *filled.store.rglob("*")]:
        if path.is_symlink():
            continue
        mode = stat.S_IMODE(path.stat().st_mode)
        assert mode == 0o755 if path.is_dir() else (mode & 0o022 == 0 and mode & 0o044 == 0o044), (path, oct(mode))


def test_second_fill_changes_nothing(world, filled):
    shutil.rmtree(world.store / "python")
    shutil.copytree(filled.store / "python", world.store / "python", symlinks=True)
    before = snapshot(world.store)
    ran = fill(world)
    assert (ran.returncode, ran.stdout) == (0, ""), ran.stderr
    assert ran.stderr == f"runner_deps: nothing to add: {world.store} has what this commit needs\n"
    assert snapshot(world.store) == before
    assert calls(world) == []


def test_a_moved_pin_adds_beside(world):
    before = snapshot(world.store / "devagent" / LATEST)
    write(world.checkout / "tests" / "devagent-latest.pin", OTHER + "\n")
    ran = fill(world)
    assert ran.returncode == 0, ran.stderr
    assert ran.stderr.splitlines() == [f"runner_deps: added devagent checkout {OTHER}"]
    assert sorted(p.name for p in (world.store / "devagent").iterdir()) == [FLOOR, LATEST, OTHER]
    assert snapshot(world.store / "devagent" / LATEST) == before


def test_floor_at_another_commit_is_refused_when_new(world):
    got = world.commits[FLOOR]
    write(world.checkout / PROVENANCE, json.dumps({"devagent_commit": world.commits[OTHER]}))
    shutil.rmtree(world.store / "devagent" / FLOOR)
    ran = fill(world)
    assert ran.returncode == 1
    assert ran.stderr.splitlines()[-1] == (
        f"runner_deps: devagent checkout {FLOOR}: it is at {got}, not {world.commits[OTHER]}; refused")
    assert not (world.store / "devagent" / FLOOR).exists()
    assert not list(world.store.glob(".new.*"))


@pytest.mark.parametrize("item", ["modules", "jsdom-version", "jsdom-unreadable", "floor", "floor-commit", "latest-version"])
def test_a_folder_that_is_not_right_is_refused_by_name(world, item):
    """It is never replaced: the line names it, and nothing is asked for."""
    store, tag = world.store, LATEST if item.startswith("latest") else FLOOR
    folder = store / "page-script" / lock_key(world.checkout) if item == "modules" or item.startswith("jsdom") else store / "devagent" / tag
    jsdom = folder / "node_modules" / "jsdom" / "package.json"
    if item == "modules":
        jsdom.unlink()
        why = f"there is no {jsdom}"
    elif item == "jsdom-version":
        write(jsdom, json.dumps({"version": "1.0.0"}))
        why = f"it holds jsdom 1.0.0, not {JSDOM}"
    elif item == "jsdom-unreadable":
        write(jsdom, "{")
        why = "it cannot be read"
    elif item == "floor":
        shutil.rmtree(folder / ".claude-plugin")
        why = "plugin.json"
    else:
        shutil.rmtree(folder)
        put_devagent(store, world.devagent, tag, at=OTHER)
        why = (f"it is at {world.commits[OTHER]}, not {world.commits[FLOOR]}" if item == "floor-commit"
               else "it is at 3.0.0, not 2.0.0")
    before = snapshot(store)
    ran = fill(world)
    assert ran.returncode == 1
    last = ran.stderr.splitlines()[-1]
    assert f": {folder} is there but " in last and why in last and last.endswith("; remove it and run this again"), last
    assert snapshot(store) == before
    assert calls(world) == []


def test_removed_folders_come_back(world):
    """What a refusal asks for: with the folder gone, the next fill is whole."""
    for folder in (world.store / "page-script" / lock_key(world.checkout), *(world.store / "devagent").iterdir()):
        shutil.rmtree(folder)
    assert fill(world).returncode == 0
    assert check(world).returncode == 0


def test_a_node_folder_that_does_not_run_is_refused_by_name(world):
    """Its name is known only from the checksum list, so that is fetched, and nothing after it."""
    node = world.store / "node" / NODE
    write(node / "bin" / "node", "#!/bin/sh\nexit 3\n")
    ran = fill(world)
    assert ran.returncode == 1
    assert ran.stderr.splitlines()[-1].endswith(f"; remove {node} and run this again")
    assert len(lines(world, "curl.jsonl")) == 1


def test_a_new_latest_at_another_version_is_refused(world):
    """A tag whose plugin.json says something else."""
    repo = world.tmp / "devagent-other"
    shutil.copytree(world.devagent, repo)
    git(repo, "tag", "-f", LATEST, OTHER)
    shutil.rmtree(world.store / "devagent" / LATEST)
    ran = fill(world, GIT_CONFIG_KEY_0=f"url.{repo.as_uri()}.insteadOf")
    assert ran.returncode == 1
    assert ran.stderr.splitlines()[-1] == f"runner_deps: devagent checkout {LATEST}: it is at 3.0.0, not 2.0.0; refused"
    assert not (world.store / "devagent" / LATEST).exists()


def test_modules_other_than_the_pinned_are_refused(world):
    write(world.checkout / "tests" / "page_script" / "package.json", json.dumps({"dependencies": {"jsdom": "1.1.1"}}))
    shutil.rmtree(world.store / "page-script")
    ran = fill(world)
    assert ran.returncode == 1
    assert ran.stderr.splitlines()[-1] == f"runner_deps: page-script modules (jsdom): it holds jsdom {JSDOM}, not 1.1.1; refused"
    assert list((world.store / "page-script").iterdir()) == []


def ask_for(world, *requirements):
    """No Python environment is there, and the dev extra asks for these."""
    shutil.rmtree(world.store / "python")
    write(world.checkout / "pyproject.toml", f"[project.optional-dependencies]\ndev = {json.dumps(requirements)}\n")


def test_a_python_environment_that_holds_gantry_is_refused(world):
    wheel(world.record / "web", "gantry-plugin", "1.0")
    ask_for(world, "gantry-plugin")
    ran = fill(world)
    assert ran.returncode == 1
    assert ran.stderr.splitlines()[-1] == "runner_deps: Python environment (gantry-plugin): it holds gantry itself; refused"
    assert list((world.store / "python").iterdir()) == []


def test_no_file_beside_the_listed_ones_runs(world):
    """The fill runs as root in the checkout, and the administrator read only the files the page lists."""
    ran_file = world.tmp / "a-commits-file-ran"
    for name in ("venv", "ensurepip", "pip", "logging", "json", "tomllib", "subprocess", "site", "sitecustomize"):
        write(world.checkout / f"{name}.py", f"print(__file__, file=open({str(ran_file)!r}, 'a'))\n")
    shutil.rmtree(world.store / "python")
    ran = fill(world)
    assert not ran_file.exists(), ran_file.read_text(encoding="utf-8")
    assert ran.returncode == 0, ran.stderr
    checked = check(world)
    assert not ran_file.exists(), ran_file.read_text(encoding="utf-8")
    assert checked.returncode == 0, checked.stderr


def test_pip_builds_no_package(world):
    """Building a source distribution runs the package's own code, as root."""
    ran_file, source = world.tmp / "a-build-ran", world.tmp / "source_only-1.0"
    write(source / "pyproject.toml", '[build-system]\nrequires = []\nbuild-backend = "backend"\nbackend-path = ["."]\n')
    write(source / "backend.py", f"open({str(ran_file)!r}, 'w').close()\n")
    write(source / "PKG-INFO", "Metadata-Version: 2.1\nName: source-only\nVersion: 1.0\n")
    with tarfile.open(world.record / "web" / "source_only-1.0.tar.gz", "w:gz") as archive:
        archive.add(source, source.name)
    ask_for(world, "source-only")
    ran = fill(world)
    assert ran.returncode == 1
    assert ran.stderr.splitlines()[-1] == "runner_deps: Python environment (source-only): pip install failed"
    assert not ran_file.exists()


@pytest.mark.parametrize("callers", ["another", "none"])
def test_npm_runs_no_package_script(world, callers):
    """And npm runs under the directory's own Node.js, whatever the host has."""
    shutil.rmtree(world.store / "page-script")
    if callers == "another":
        write(world.tmp / "bin" / "node", "#!/bin/sh\necho 'the wrong node ran' >&2\nexit 7\n", 0o755)
    write(world.checkout / "tests" / "page_script" / ".npmrc", "ignore-scripts=false\n")
    ran = fill(world)
    assert ran.returncode == 0, ran.stderr
    args = lines(world, "npm-args")
    assert args[0] == "ci" and "--ignore-scripts" in args
    assert lines(world, "npm-folder") == ["package-lock.json", "package.json"]
    assert lines(world, "npm-node") == [f"{world.store}/node/{NODE}/bin/node"]


@pytest.mark.parametrize("lock", [
    lock_file(resolved="git+https://registry.npmjs.org/inner.git#0123abc"),
    lock_file(resolved="git+ssh://git@github.com/someone/inner.git#0123abc"),
    lock_file(resolved="https://registry.npmjs.org.example/inner.tgz"),
    lock_file(resolved="https://registry.npmjs.org@example.org/inner.tgz"),
    lock_file(resolved="http://registry.npmjs.org/inner/-/inner-1.2.3.tgz"),
    lock_file(resolved="https://registry.npmjs.org/inner.tgz\n"),
    lock_file(resolved="file:../inner.tgz"),
    lock_file(resolved="../inner", link=True),
    lock_file(resolved=None),
    lock_file(resolved=["https://registry.npmjs.org/inner.tgz"]),
    {**lock_file(), "lockfileVersion": 1},
    {"lockfileVersion": 3},
    {"lockfileVersion": 3, "packages": {}},
], ids=["git-https", "git-ssh", "longer-host", "user-at-host", "http", "newline", "file", "link", "none", "list",
        "version-1", "no-packages", "empty"])
def test_a_lock_file_that_leaves_the_registry_is_refused(world, lock):
    """npm runs a program that a git package's own .npmrc names, --ignore-scripts or not, and here as root."""
    write(world.checkout / "tests" / "page_script" / "package-lock.json", json.dumps(lock))
    ran = fill(world)
    assert ran.returncode == 1
    assert ran.stderr.splitlines()[-1] == (
        "runner_deps: page-script modules (jsdom): tests/page_script/package-lock.json must give each package an "
        "address at https://registry.npmjs.org/; refused")
    assert calls(world) == []
    assert not (world.store / "page-script" / lock_key(world.checkout)).exists() and not list(world.store.glob(".new.*"))


def test_node_archive_with_a_wrong_checksum_is_refused(world):
    shutil.rmtree(world.store / "node" / NODE)
    node_archive(world.record / "web", checksum="a" * 64)
    ran = fill(world)
    assert ran.returncode == 1
    assert "checksum" in ran.stderr.splitlines()[-1]
    assert "tar-args" not in calls(world)
    assert list((world.store / "node").iterdir()) == [] and not list(world.store.glob(".new.*"))


def test_node_below_the_floor_is_refused(world):
    shutil.rmtree(world.store / "node" / NODE)
    node_archive(world.record / "web", version="24.14.0")
    ran = fill(world)
    assert ran.returncode == 1
    assert "bin/node is v24.14.0" in ran.stderr.splitlines()[-1]
    assert list((world.store / "node").iterdir()) == []


def test_node_comes_over_https_and_belongs_to_the_caller(world):
    """tar run by root would give the files to the archive's numeric owner; that needs root to show."""
    shutil.rmtree(world.store / "node" / NODE)
    assert fill(world).returncode == 0
    assert {"--no-same-owner", "--no-same-permissions"} <= set(lines(world, "tar-args"))
    asked = [json.loads(line) for line in lines(world, "curl.jsonl")]
    assert [args[-1] for args in asked] == [f"https://nodejs.org/dist/latest-v24.x/{name}" for name in ("SHASUMS256.txt", f"{NODE}.tar.gz")]
    for args in asked:
        assert "--fail" in args and args[args.index("--proto") + 1] == "=https"


def test_a_failed_item_leaves_nothing_and_the_next_fill_completes(world):
    shutil.rmtree(world.store / "page-script")
    write(world.record / "npm-fails", "")
    ran = fill(world)
    assert ran.returncode == 1
    assert ran.stderr.splitlines()[-1].startswith("runner_deps: page-script modules (jsdom): ")
    assert list((world.store / "page-script").iterdir()) == [] and not list(world.store.glob(".new.*"))
    assert fill(world).returncode == 0
    assert check(world).returncode == 0


def test_a_missing_tool_is_named_before_anything_is_made(world):
    links = world.tmp / "links"
    links.mkdir()
    for tool in ("bash", "sh", "env", "dirname", "grep", "sha256sum", "gzip", "mkdir"):
        (links / tool).symlink_to(shutil.which(tool))
    world.store = world.tmp / "new"
    ran = fill(world, PATH=f"{world.tmp / 'bin'}:{links}")
    assert (ran.returncode, ran.stderr) == (1, "runner_deps: git is not on PATH; the fill needs it\n")
    assert not world.store.exists()
