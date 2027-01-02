"""A small checkout and a filled directory for the tests of the runner scripts (#323).

The checkout holds the real scripts and stands in for the rest: a workflow, pins, a lock and a
package.json of its own, a gantry package that prints one word, and a tools/suite_results.py that
does what a test's plan says. Node.js, npm and curl are stand-ins; git, python3 and tar are real.
"""

import hashlib
import io
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
from types import SimpleNamespace
from xml.sax.saxutils import quoteattr

import pytest

from helpers_history import git, make_repo
from suite_results import PROVENANCE

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ("runner_deps.sh", "runner_suite.sh", "runner_tap.py")
NODE = "node-v24.15.0-linux-x64"
FLOOR, LATEST, OTHER = "devagent--v1.0.0", "devagent--v2.0.0", "devagent--v3.0.0"
JSDOM = "9.8.7"
DEV = ["stand-in-pytest>=7", "stand-in-xdist>=3.9"]
ALLOWED = "tests.test_a::test_windows | needs Windows\n"

needs_linux = pytest.mark.skipif(os.name == "nt", reason="the runner scripts run on Linux")


def write(path, text, mode=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    if mode is not None:
        path.chmod(mode)
    return path


def commit(folder, message="a change"):
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", message)
    return git(folder, "rev-parse", "HEAD").strip()


def make_devagent(folder):
    """A repository with three releases; {tag: commit}."""
    make_repo(folder)
    commits = {}
    for tag in (FLOOR, LATEST, OTHER):
        write(folder / ".claude-plugin" / "plugin.json", json.dumps({"version": tag.removeprefix("devagent--v")}))
        commits[tag] = commit(folder, tag)
        git(folder, "tag", tag)
    return commits


# Stands in for tools/suite_results.py. plan.json (beside the checkout) says what it does; seen.json
# is what it saw. It asks its questions of the environment the script gave it.
SUITE_STAND_IN = '''\
import json, os, subprocess, sys, time
from pathlib import Path
root = Path(__file__).resolve().parents[1]
plan = json.loads((root.parent / "plan.json").read_text(encoding="utf-8"))
def ask(*argv, **more):
    ran = subprocess.run(argv, capture_output=True, text=True, **more)
    return ran.stdout.strip() if ran.returncode == 0 else f"exit {ran.returncode}: {ran.stderr.strip()}"
floor, link = os.environ.get("GANTRY_DEVAGENT_DIR", ""), root / "tests" / "page_script" / "node_modules"
# Not the host's own git settings: they may trust every folder, as on GitHub's hosted runners.
alone = {"GIT_TEST_ASSUME_DIFFERENT_OWNER": "1", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
others = {**os.environ, **alone}
bare = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_CONFIG_")}, **alone}
seen = {
    "env": dict(os.environ), "gantry": ask("gantry", "word", cwd=plan.get("gantry_in", "/")), "node": ask("node", "--version"),
    "link": os.readlink(link) if link.is_symlink() else None, "jsdom": (link / "jsdom" / "package.json").is_file(),
    "status": ask("git", "-C", str(root), "status", "--porcelain"),
    "trusted": ask("git", "-C", floor, "rev-parse", "HEAD", env=others),
    "untrusted": ask("git", "-C", floor, "rev-parse", "HEAD", env=bare),
    "callers": ask("git", "config", "--get", "caller.own", cwd="/"),
}
(root.parent / "seen.json").write_text(json.dumps(seen), encoding="utf-8")
if "spoil" in plan:
    (root / plan["spoil"]).write_bytes(b"")
for name in plan.get("litter", []):
    (root / name).write_text("left", encoding="utf-8")
sys.stdout.write(plan.get("out", "")); sys.stdout.flush()
sys.stderr.write(plan.get("err", "")); sys.stderr.flush()
if plan.get("xml") is not None:
    out = root / "out" / "test-results" / "pytest.xml"
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.with_name("partial")  # as the real one: a new file, moved over the earlier one
    partial.write_text(plan["xml"], encoding="utf-8")
    os.replace(partial, out)
time.sleep(plan.get("sleep", 0))
sys.exit(plan.get("code", 0))
'''


def lock_file(**entry):
    """A lock of jsdom and one package under it; `entry` changes the second one, and None there drops a key."""
    url = "https://registry.npmjs.org/{0}/-/{0}-{1}.tgz"
    inner = {"version": "1.2.3", "resolved": url.format("inner", "1.2.3"), **entry}
    return {"lockfileVersion": 3, "packages": {
        "": {"dependencies": {"jsdom": JSDOM}},
        "node_modules/jsdom": {"version": JSDOM, "resolved": url.format("jsdom", JSDOM), "dependencies": {"inner": "^1.0.0"}},
        "node_modules/jsdom/node_modules/inner": {k: v for k, v in inner.items() if v is not None}}}


def make_checkout(folder, commits):
    """A committed checkout at `folder`, whose floor pin is at its right commit."""
    make_repo(folder)
    (folder / "tools").mkdir()
    for name in TOOLS:
        shutil.copy(ROOT / "tools" / name, folder / "tools" / name)
    shutil.copy(ROOT / ".gitignore", folder / ".gitignore")
    write(folder / "tools" / "runner_allowed_skips.txt", ALLOWED)
    write(folder / "tools" / "suite_results.py", SUITE_STAND_IN)
    write(folder / ".github" / "workflows" / "test.yml", 'jobs:\n      - with:\n          node-version: "24"\n')
    write(folder / "pyproject.toml", f"[project.optional-dependencies]\ndev = {json.dumps(DEV)}\n")
    write(folder / "tests" / "devagent.pin", FLOOR + "\n")
    write(folder / "tests" / "devagent-latest.pin", LATEST + "\n")
    write(folder / "tests" / "page_script" / "package.json", json.dumps({"dependencies": {"jsdom": JSDOM}}))
    write(folder / "tests" / "page_script" / "package-lock.json", json.dumps(lock_file()))
    write(folder / PROVENANCE, json.dumps({"devagent_commit": commits[FLOOR]}))
    write(folder / "gantry" / "__init__.py", "")
    write(folder / "gantry" / "__main__.py", "import sys\n\nfrom gantry.cli import main\n\nsys.exit(main())\n")
    write(folder / "gantry" / "cli.py", "def main():\n    print('first')\n    return 0\n")
    commit(folder)
    return folder


def lock_key(checkout):
    return hashlib.sha256((checkout / "tests" / "page_script" / "package-lock.json").read_bytes()).hexdigest()[:16]


def put_node(store, version="24.15.0"):
    return write(store / "node" / f"node-v{version}-linux-x64" / "bin" / "node", f"#!/bin/sh\necho v{version}\n", 0o755)


def put_python(store, name="20260101T000000Z", unmet="", gantry=False):
    """An environment whose pip dry run passes, or ends with `unmet`."""
    said = f"echo 'Looking'; echo '{unmet}'; exit 1" if unmet else "exit 0"
    folder = store / "python" / name
    write(folder / "bin" / "python", f'#!/bin/sh\ncase " $* " in *" pip "*) {said};; esac\nexec "{sys.executable}" "$@"\n', 0o755)
    (folder / "lib" / "python3.99" / "site-packages").mkdir(parents=True)
    if gantry:
        (folder / "lib" / "python3.99" / "site-packages" / "gantry-0.4.0.dist-info").mkdir()
    return folder


def make_store(store, checkout, devagent):
    """A filled directory for `checkout`, made of stand-ins."""
    put_node(store)
    put_python(store)
    write(store / "page-script" / lock_key(checkout) / "node_modules" / "jsdom" / "package.json", json.dumps({"version": JSDOM}))
    for tag in (FLOOR, LATEST):
        put_devagent(store, devagent, tag)
    return store


def put_devagent(store, devagent, tag, at=None):
    """Clone the release `at` (default: `tag` itself) as the store's checkout of `tag`."""
    target = store / "devagent" / tag
    target.parent.mkdir(parents=True, exist_ok=True)
    git(target.parent, "clone", "-q", "--branch", at or tag, str(devagent), str(target))


@pytest.fixture(scope="session")
def runner_template(tmp_path_factory):
    """The checkout, store and devagent repository that each test's `runner` copies."""
    tmp = tmp_path_factory.mktemp("runner-template")
    commits = make_devagent(tmp / "devagent-repo")
    make_store(tmp / "store", make_checkout(tmp / "job" / "tree", commits), tmp / "devagent-repo")
    return SimpleNamespace(tmp=tmp, commits=commits)


@pytest.fixture
def runner(runner_template, tmp_path):
    """A checkout and a filled store of the test's own."""
    for name in ("job", "store"):
        shutil.copytree(runner_template.tmp / name, tmp_path / name, symlinks=True)
    return SimpleNamespace(tmp=tmp_path, checkout=tmp_path / "job" / "tree", store=tmp_path / "store",
                           devagent=runner_template.tmp / "devagent-repo", commits=runner_template.commits)


UNMET = "ERROR: No matching distribution found for stand-in-xdist>=3.9"


def break_item(runner, case):
    """Break one item of the store; the words the line that names it must hold."""
    store = runner.store
    if case.startswith("node"):
        shutil.rmtree(store / "node")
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
            return f"Python environment ({' '.join(DEV)}): {put_python(store, unmet=UNMET).resolve()}: {UNMET}"
        if case == "python-holds-gantry":
            put_python(store, gantry=True)
            return "holds gantry itself"
        if case == "python-does-not-run":
            (put_python(store) / "bin" / "python").unlink()
        return f"Python environment ({' '.join(DEV)})"
    tag = FLOOR if case == "floor-missing" else LATEST
    shutil.rmtree(store / "devagent" / tag)
    return f"devagent checkout {tag}"


def bin_folder(tmp):
    """A folder for the front of PATH, whose python3 is the one running the tests."""
    folder = tmp / "bin"
    if not folder.exists():
        write(folder / "python3", f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', 0o755)
    return folder


def start_script(tmp, script, *args, env=None, cwd=None):
    """Start a script as a runner does: an environment made from nothing, umask 077, no input, a process group of its own."""
    home, temp = tmp / "home", tmp / "tmp"
    home.mkdir(exist_ok=True)
    temp.mkdir(exist_ok=True)
    return subprocess.Popen(
        [str(script), *map(str, args)], cwd=cwd or script.parents[1], stdin=subprocess.DEVNULL, umask=0o077,
        env={"HOME": str(home), "TMPDIR": str(temp), "LANG": "C.UTF-8", "SHELL": "/bin/bash",
             "PATH": f"{bin_folder(tmp)}:{os.environ['PATH']}", **(env or {})},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)


def run_script(tmp, script, *args, **more):
    """Run a script to its end, as `start_script` starts it."""
    with start_script(tmp, script, *args, **more) as ran:
        try:
            out, err = ran.communicate(timeout=120)
        except subprocess.TimeoutExpired:
            os.killpg(ran.pid, signal.SIGKILL)
            raise
    return subprocess.CompletedProcess(ran.args, ran.returncode, out, err)


def snapshot(folder):
    """{relative path: (type and mode, size, mtime in ns, link target)} of everything under `folder`, itself included."""
    seen = {}
    for path in [folder, *sorted(folder.rglob("*"))]:
        info = path.lstat()
        seen[path.relative_to(folder).as_posix()] = (
            stat.filemode(info.st_mode), info.st_size, info.st_mtime_ns, os.readlink(path) if path.is_symlink() else None)
    return seen


def case(name, *children):
    """One testcase of tests.test_a: a child is a tag, or a (tag, message) pair."""
    inner = "".join(
        f"<{c}/>" if isinstance(c, str)
        else f'<{c[0]} type="pytest.skip" message={quoteattr(c[1])}>somefile.py:1: {c[1]}</{c[0]}>'
        for c in children
    )
    return f'<testcase classname="tests.test_a" name={quoteattr(name)} time="0.1">{inner}</testcase>'


def results(*cases):
    """A results file, as pytest writes it, from `case` texts."""
    return ('<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest">'
            + "".join(cases) + "</testsuite></testsuites>")


# --- what a fill downloads, all of it local ---------------------------------------------------

RECORD = "RUNNER_TEST_RECORD"  # the folder the stand-ins below keep their notes in
CURL = f'''\
import json, os, shutil, sys
from pathlib import Path
record, args = Path(os.environ["{RECORD}"]), sys.argv[1:]
with open(record / "curl.jsonl", "a", encoding="utf-8") as calls:
    calls.write(json.dumps(args) + "\\n")
shutil.copyfile(record / "web" / args[-1].rsplit("/", 1)[1], args[args.index("-o") + 1])
'''
# Node.js runs one thing here, npm's launcher, which finds it through `env node` as the real one does.
NODE_STAND_IN = '#!/bin/sh\nif [ "$1" = --version ]; then echo v{version}; exit; fi\nexec /bin/sh "$@"\n'
NPM_STAND_IN = f'''\
#!/usr/bin/env node
[ ! -e "${RECORD}/npm-fails" ] || {{ rm "${RECORD}/npm-fails"; echo "npm: no" >&2; exit 1; }}
printf '%s\\n' "$@" >"${RECORD}/npm-args"
ls -A >"${RECORD}/npm-folder"
command -v node >"${RECORD}/npm-node"
mkdir -p node_modules/jsdom
echo '{{"version": "{JSDOM}"}}' >node_modules/jsdom/package.json
'''


def node_archive(web, version="24.15.0", checksum=None):
    """A Node.js archive and its checksum list, as the download site has them."""
    folder, data = f"node-v{version}-linux-x64", io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as archive:
        for name, text in (("node", NODE_STAND_IN.replace("{version}", version)), ("npm", NPM_STAND_IN)):
            member = tarfile.TarInfo(f"{folder}/bin/{name}")
            member.size, member.mode = len(text), 0o755
            archive.addfile(member, io.BytesIO(text.encode("utf-8")))
    web.mkdir(exist_ok=True)
    (web / f"{folder}.tar.gz").write_bytes(data.getvalue())
    right = hashlib.sha256(data.getvalue()).hexdigest()
    write(web / "SHASUMS256.txt", "".join(f"{sha}  node-v{version}{rest}\n" for sha, rest in (
        ("0" * 64, "-darwin-x64.tar.gz"), (checksum or right, "-linux-x64.tar.gz"),
        ("1" * 64, "-linux-x64.tar.xz"), ("2" * 64, ".tar.gz"))))


def wheel(folder, name, version, *requires):
    stem = f"{name.replace('-', '_')}-{version}"
    with zipfile.ZipFile(folder / f"{stem}-py3-none-any.whl", "w") as archive:
        archive.writestr(f"{stem}.dist-info/METADATA", f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
                         + "".join(f"Requires-Dist: {r}\n" for r in requires))
        archive.writestr(f"{stem}.dist-info/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        archive.writestr(f"{stem}.dist-info/RECORD", "")


def make_downloads(tmp, devagent):
    """The stand-ins on PATH and the environment a fill runs with; its notes start empty."""
    record, tools = tmp / "record", bin_folder(tmp)
    record.mkdir()
    node_archive(record / "web")
    write(tools / "curl", f"#!{sys.executable}\n{CURL}", 0o755)
    write(tools / "uname", "#!/bin/sh\necho x86_64\n", 0o755)
    write(tools / "tar", f'#!/bin/sh\nprintf \'%s\\n\' "$@" >"${RECORD}/tar-args"\nexec {shutil.which("tar")} "$@"\n', 0o755)
    wheel(record / "web", "stand-in-pytest", "7.1.0")
    wheel(record / "web", "stand-in-xdist", "3.9.0", "stand-in-pytest>=7")
    return {RECORD: str(record), "PIP_NO_INDEX": "1", "PIP_FIND_LINKS": str(record / "web"), "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"url.{devagent.as_uri()}.insteadOf",
            "GIT_CONFIG_VALUE_0": "https://github.com/mtibbits/devagent"}
