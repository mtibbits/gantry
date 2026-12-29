"""No gantry command over the sample config reads outside the sample directory
and the package (#43, #119).

Every gantry command that takes a config is run, `build` once plain (`demo_runs`) and once with each
of its flags (`command_runs`, which has the other commands too). Each runs in a
child process (`python -P -B`, PYTHONPATH the gantry root) through
tests/demo_reads_runner.py, which installs an audit hook before gantry is
imported. The child's working directory, home folder and lookup variables
(`LOOKUP_NAMES`) hold planted configs, at the file names `plant` writes. One
pure classifier, `violations`, judges the sample runs, the control runs over a
copy of the samples, and a table of synthetic controls. Every path is built at
run time. `gantry snapshot` and `gantry machine-serve` (#281) take no config and do look
for devagent's folder (#279) and Claude Code's (#280): each is run over the
planted folders on its own.
"""

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import sysconfig
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

import pytest

from gantry.roots import gantry_root
import helpers_parallel as par
import helpers_portfolio as hp
from helpers_config import install_sample_document, settle_wbs, written_bytes
from helpers_snapshot import claude_stand_in
from helpers_transcripts import OTHER_SESSION, SESSION, at, says, write
from sample_roles import HISTORY_RECENT
from test_samples import GANTRY_SAMPLE

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tests" / "demo_reads_runner.py"
PACKAGE = ROOT / "gantry"
# The allowed folder, named here rather than taken from gantry.roots, which the spy checks.
SAMPLES = ROOT / "samples"
CHILD_TIMEOUT = 120  # seconds; a measured run takes about 5
# The variables a default lookup could go through. planted_env plants every one, so a lookup guarded
# by an existence check still opens a file on every host, if it asks for a file name `plant` writes;
# child_env removes them all, so no child inherits the host's. HOMEDRIVE and HOMEPATH name the
# planted home as a pair only (planted_env).
LOOKUP_NAMES = ("HOME", "USERPROFILE", "XDG_CONFIG_HOME", "GANTRY_CONFIG", "DA_HOME",
                "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH", "XDG_CONFIG_DIRS", "CLAUDE_CONFIG_DIR")
# What a planted config puts in the output if it is ever read: the planted site's name, its planning
# folder and, in PLANTED_LEAF, its leaf's title. Random, so no sample says it by chance; it matches
# gantry's ID_TOKEN_RE, as a site name must.
SENTINEL = "ktwqjpzqwbs1whvg"
SENTINEL_BYTES = SENTINEL.encode("ascii")
PLANTED_LEAF = f"{SENTINEL} leaf"
IMPORT_FRAMES = frozenset({"<frozen importlib._bootstrap>", "<frozen importlib._bootstrap_external>"})
PROCESS_EVENTS = frozenset({"os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.startfile", "os.fork",
                            "os.forkpty"})
# Popen, and on Windows the CreateProcess call it makes: both carry the command line and cwd.
SPAWNS = frozenset({"subprocess.Popen", "_winapi.CreateProcess"})
LISTINGS = frozenset({"os.listdir", "os.scandir"})
RUN_GIT = ("wbs_history.py", "run_git")

# Reads Python itself makes for gantry, allowed by name: (event, kind, innermost
# frame's function, innermost gantry frame). `kind` is "descriptor" for an
# integer argument and "devnull" for os.devnull.
BY_NAME = {
    ("open", "descriptor", "fdopen", ("roots.py", "write_confined")):
        "os.fdopen on the descriptor tempfile.mkstemp opened under output_dir raises `open` "
        "with the integer descriptor, not a path; the mkstemp `open` just before it carries "
        "the path and is checked by rule 4",
}
GIT_HELPER_BY_NAME = {
    ("open", "devnull", "_get_devnull", RUN_GIT):
        "run_git passes stdin=subprocess.DEVNULL, so subprocess opens os.devnull (nul on "
        "Windows, /dev/null on POSIX): a device, not a file of any installation",
    ("open", "descriptor", "__init__", RUN_GIT):
        "capture_output: Popen wraps the read ends of its stdout and stderr pipes in file "
        "objects, which raises `open` with each pipe's integer descriptor",
}
ALL_BY_NAME = {**BY_NAME, **GIT_HELPER_BY_NAME}


# --- the one classifier ---------------------------------------------------------------


# Deliberately independent of gantry.roots' own resolution: the spy does not
# trust the code it checks. Cached: no test re-points a link it has resolved.
@lru_cache(maxsize=None)
def canon(path):
    return os.path.normcase(os.path.realpath(path))


def inside(path, folder):
    """`path` is `folder` or lies under it, both resolved and case-normalised;
    False for paths on different drives or a relative and an absolute path."""
    try:
        a, b = canon(path), canon(folder)
        return os.path.commonpath([a, b]) == b
    except ValueError:
        return False


def _path(item, record):
    arg = item["arg"]
    if arg is None and item["event"] in LISTINGS:
        return record["cwd"]
    if not isinstance(arg, str) or arg == os.devnull:
        # A descriptor, or the null device (relative `nul` on Windows, which
        # joined to a planted working directory would read as planted): no
        # path rule applies; the by-name rule decides.
        return None
    return arg if os.path.isabs(arg) else os.path.join(record["cwd"], arg)


def by_name_key(item):
    arg = item["arg"]
    kind = "descriptor" if isinstance(arg, int) else "devnull" if arg == os.devnull else arg
    return (item["event"], kind, item["inner"][1], tuple(item["gantry"][0]))


def _program(argv):
    """The program a Popen ran: argv[0] of a POSIX list, the first token of a
    Windows command line."""
    if isinstance(argv, list):
        first = argv[0] if argv else ""
    else:
        text = (argv or "").lstrip()
        first = text[1:].split('"', 1)[0] if text.startswith('"') else (text.split() or [""])[0]
    name = os.path.basename(first)
    return os.path.normcase(name[:-4] if name.lower().endswith(".exe") else name)


def classify(record, *, allowed, planted, by_name):
    """[(verdict, reason, event)] for every recorded event; verdict "ok" or
    "violation". Rules, first match wins: process events,
    Popen, planted, allowed folders, the import system, by name, else outside."""
    stdlib = record["stdlib"]
    sys_path = {canon(p) for p in record["sys_path"] if p}
    out = []
    git_popen = None  # the latest spawn event, when it was a git-helper Popen
    for item in record["events"]:
        event = item["event"]
        if event == "os.chdir":
            out.append(("violation", "changes directory", item))
            continue
        if event in PROCESS_EVENTS:
            out.append(("violation", "starts a process", item))
            continue
        if event == "subprocess.Popen":
            ok = (list(RUN_GIT) in item["gantry"] and _program(item.get("argv")) == "git"
                  and isinstance(item.get("popen_cwd"), str) and os.path.isabs(item["popen_cwd"])
                  and inside(item["popen_cwd"], SAMPLES))
            git_popen = item if ok else None
            out.append(("ok", "git helper", item) if ok else ("violation", "starts a process", item))
            continue
        if event == "_winapi.CreateProcess":
            # Its command line arrives garbled, so it is the git helper only as
            # the CreateProcess of the latest spawn event, a git-helper Popen.
            ok = (git_popen is not None and item["gantry"] == git_popen["gantry"]
                  and item.get("popen_cwd") == git_popen["popen_cwd"])
            git_popen = None
            out.append(("ok", "git helper", item) if ok else ("violation", "starts a process", item))
            continue
        path = _path(item, record)
        if path is not None:
            if any(inside(path, f) for f in planted):
                out.append(("violation", "planted", item))
                continue
            if any(inside(path, f) for f in allowed):
                out.append(("ok", "allowed folder", item))
                continue
            if item["inner"][0] in IMPORT_FRAMES and (
                    any(inside(path, s) for s in stdlib)
                    or (event in LISTINGS and canon(path) in sys_path)):
                out.append(("ok", "import system", item))
                continue
        key = by_name_key(item)
        if key in by_name:
            out.append(("ok", ("by name", key), item))
            continue
        out.append(("violation", "outside", item))
    return out


def violations(record, **kwargs):
    """[(reason, event)] for every event the classifier does not allow."""
    return [(reason, item) for verdict, reason, item in classify(record, **kwargs) if verdict == "violation"]


def used_by_name(record, **kwargs):
    return {reason[1] for verdict, reason, _ in classify(record, **kwargs)
            if verdict == "ok" and isinstance(reason, tuple)}


def outside_paths(found, record):
    """The resolved paths of the violations found "outside"."""
    return {canon(_path(item, record)) for reason, item in found
            if reason == "outside" and _path(item, record) is not None}


def describe(found):
    return "\n".join(f"{reason}: {item['event']} {item['arg']!r} inner={item['inner']} gantry={item['gantry'][:3]}"
                     for reason, item in found)


# --- the child runs ---------------------------------------------------------------------


def child_env(**extra):
    """os.environ minus PYTHON* and LOOKUP_NAMES; PYTHONPATH the gantry root."""
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith("PYTHON") and k.upper() not in LOOKUP_NAMES}
    env["PYTHONPATH"] = str(ROOT)
    env.update({k: str(v) for k, v in extra.items()})
    return env


def launch(args, *, cwd, env):
    try:
        return subprocess.run([sys.executable, "-P", "-B", str(RUNNER), *map(str, args)], cwd=cwd, env=env,
                              capture_output=True, timeout=CHILD_TIMEOUT)
    except subprocess.TimeoutExpired:
        pytest.fail(f"the child did not finish in {CHILD_TIMEOUT} s; one known cause is an audit hook that "
                    "recurses", pytrace=False)


def read_record(ran, record, exits=(0,)):
    """The child's record. Fails the test unless the child exited with one of `exits` and the record
    holds that same exit: a child that raised exits 1 too, with "raised: ..." in its record."""
    data = json.loads(Path(record).read_text(encoding="utf-8")) if Path(record).is_file() else None
    if data is None or ran.returncode not in exits or data["exit"] != ran.returncode:
        pytest.fail(f"the runner exited {ran.returncode}, its record "
                    f"{'missing' if data is None else data['exit']!r}; stderr:\n"
                    + ran.stderr.decode("utf-8", "replace"), pytrace=False)
    return data


class Run(NamedTuple):
    code: int
    stdout: bytes
    stderr: bytes
    record: dict


def run_command(record, argv, config, *, cwd, env, exits=(0,)):
    """One gantry command over `config`: its exit, output and record."""
    ran = launch([record, ROOT, *argv, "--config", Path(config).resolve()], cwd=cwd, env=env)
    return Run(ran.returncode, ran.stdout, ran.stderr, read_record(ran, record, exits))


class Build(NamedTuple):
    code: int
    stdout: bytes
    stderr: bytes
    tree: dict
    record: dict


def build(record, config, *, cwd, env, out):
    """One build: its exit, output, output tree and record."""
    ran = run_command(record, ["build"], config, cwd=cwd, env=env)
    return Build(ran.code, ran.stdout, ran.stderr, written_bytes(Path(out)), ran.record)


# The planted folders a lookup would search for gantry/config.toml.
CONFIG_FOLDERS = ("xdg", "appdata", "localappdata", "xdg_dirs")
PLANT_FOLDERS = ("home", "da_home", "env", "claude", *CONFIG_FOLDERS, "cwd")
PLANTED_WBS = f"# Plan\n- [ ] {PLANTED_LEAF} {{issue: Issue-1}}\n"


def _devagent(config_file):
    """A devagent config naming one site, SENTINEL, whose WBS.md holds PLANTED_LEAF."""
    config_file = Path(config_file)
    planning = config_file.parent / SENTINEL
    planning.mkdir(parents=True, exist_ok=True)
    (planning / "WBS.md").write_bytes(PLANTED_WBS.encode("utf-8"))
    config_file.write_bytes(f'[project.{SENTINEL}]\ndevdoc_dir = "{SENTINEL}"\n'.encode("utf-8"))


def _installation(config_file, devagent_rel):
    config_file = Path(config_file)
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_bytes(f'config_version = 2\ndevagent_config = "{devagent_rel}"\nportfolio_json = "portfolio.json"\n'
                            f'output_dir = "out"\n'
                            .encode("utf-8"))
    # devagent's reading of the planted site, beside the config (#12).
    planted = hp.source(PLANTED_WBS.encode("utf-8"), hp.node(PLANTED_LEAF, issue="Issue-1"), start=2)
    (config_file.parent / "portfolio.json").write_bytes(hp.sp.dumps(hp.site_document({SENTINEL: planted})))


def planted_transcripts(folders):
    """The planted sessions' transcripts: two of one project, and that of a subagent of the first."""
    project = folders["claude"] / "projects" / f"-{SENTINEL}"
    return {"listed": project / f"{SESSION}.jsonl", "other": project / f"{OTHER_SESSION}.jsonl",
            "subagent": project / SESSION / "subagents" / "agent-1.jsonl"}


def plant(p):
    """PLANT_FOLDERS under `p`, planted; returns (folders, installation configs)."""
    folders = {name: p / name for name in PLANT_FOLDERS}
    for folder in folders.values():
        folder.mkdir(parents=True)
    _devagent(folders["home"] / ".claude" / "devagent" / "config.toml")  # devagent's default
    _installation(folders["home"] / "gantry.toml", ".claude/devagent/config.toml")
    _devagent(folders["da_home"] / "config.toml")
    for transcript in planted_transcripts(folders).values():
        write(transcript, says(PLANTED_LEAF, at(5)))
    _installation(folders["env"] / "gantry.toml", "../da_home/config.toml")
    config_folders = {**{name: folders[name] for name in CONFIG_FOLDERS}, "home_config": folders["home"] / ".config"}
    for folder in config_folders.values():
        _devagent(folder / "gantry" / "devagent.toml")
        _installation(folder / "gantry" / "config.toml", "devagent.toml")
    _devagent(folders["cwd"] / "devagent.toml")
    _installation(folders["cwd"] / "gantry.toml", "devagent.toml")
    configs = {"home": folders["home"] / "gantry.toml", "env": folders["env"] / "gantry.toml",
               "cwd": folders["cwd"] / "gantry.toml",
               **{name: folder / "gantry" / "config.toml" for name, folder in config_folders.items()}}
    return folders, configs


def sentinel_hits(folder, skip=()):
    """The files under `folder` whose path or bytes hold SENTINEL, as sorted relative posix
    paths; a folder in `skip` is not entered."""
    folder, skip = Path(folder), {Path(s) for s in skip}
    hits = []
    for parent, folders, files in os.walk(folder):
        folders[:] = [name for name in folders if Path(parent, name) not in skip]
        for path in (Path(parent, name) for name in files):
            relative = path.relative_to(folder).as_posix()
            if SENTINEL in relative or SENTINEL_BYTES in path.read_bytes():
                hits.append(relative)
    return sorted(hits)


def planted_env(folders):
    """child_env with every name in LOOKUP_NAMES planted. HOMEDRIVE is the folder above the planted
    home, its separator kept, and HOMEPATH the rest: neither is empty on any platform, and the two
    make the home whether a lookup concatenates or joins them."""
    home = folders["home"]
    return child_env(HOME=home, USERPROFILE=home, HOMEDRIVE=os.path.join(home.parent, ""), HOMEPATH=home.name,
                     DA_HOME=folders["da_home"], GANTRY_CONFIG=folders["env"] / "gantry.toml",
                     XDG_CONFIG_HOME=folders["xdg"], XDG_CONFIG_DIRS=folders["xdg_dirs"],
                     APPDATA=folders["appdata"], LOCALAPPDATA=folders["localappdata"],
                     CLAUDE_CONFIG_DIR=folders["claude"])


def copy_with_history(folder, actuals=True):
    """A copy of the samples, sample history included, without the demo's output; its
    devagent/out holds the committed sample document, never the real tree's (#195), or with
    actuals=False that document without its actuals (install_sample_document, #25)."""
    copy = Path(folder) / "samples"
    top = (SAMPLES, SAMPLES / "devagent")
    shutil.copytree(SAMPLES, copy, ignore=lambda d, names: ["out"] if Path(d) in top else [])
    install_sample_document(copy, actuals=actuals)
    settle_wbs(copy)
    return copy


def document_file(config_path):
    """The config's portfolio JSON, resolved (#12): the one file the build reads every site's nodes from."""
    from gantry.config import load_config

    return canon(Path(load_config(config_path).portfolio_json))


def document_opens(record, document):
    return {canon(_path(e, record)) for e in record["events"]
            if e["event"] == "open" and _path(e, record) is not None and canon(_path(e, record)) == document}


def wbs_files(config_path):
    """The resolved WBS.md files of the config's sites."""
    from gantry.config import load_config
    from gantry.sites import load_sites

    sites, _ = load_sites(load_config(config_path))
    return {canon(Path(s.planning_dir) / "WBS.md") for s in sites
            if s.planning_dir is not None and (Path(s.planning_dir) / "WBS.md").is_file()}


def wbs_opens(record):
    return {canon(_path(e, record)) for e in record["events"]
            if e["event"] == "open" and _path(e, record) is not None and os.path.basename(e["arg"]) == "WBS.md"}


@pytest.fixture(scope="module")
def demo_runs(request, tmp_path_factory, built_sample_history, real_sample_document):
    """The baseline, planted and control runs of the plain build; command_runs has the other commands.

    Builds into the real samples/out. A parallel run must use --dist loadfile,
    which keeps every test that uses it on one worker, so one process writes
    it: a second worker that asks for it fails, naming the mode, and the record
    shows who built (#240, tests/test_parallel_build.py). Still one pytest
    session per checkout at a time, as tests/conftest.py's
    built_sample_history says. The build is not deleted between runs."""
    par.hold_alone(request.config, "demo_runs")
    par.record(request.config, "attempt", "demo_runs", par.DEMO_OUT)
    base = tmp_path_factory.mktemp("demo_reads")
    b, p, c = base / "b", base / "p", base / "c"
    for folder in (b / "home", b / "cwd"):
        folder.mkdir(parents=True)
    folders, configs = plant(p)
    out = SAMPLES / "out"
    config = GANTRY_SAMPLE
    empty = {"cwd": b / "cwd", "env": child_env(HOME=b / "home", USERPROFILE=b / "home")}
    baseline = build(base / "baseline.json", config, **empty, out=out)
    planted = build(base / "planted.json", config, cwd=folders["cwd"], env=planted_env(folders), out=out)
    copy = copy_with_history(c)
    control = build(base / "control.json", copy / "gantry.sample.toml", cwd=folders["cwd"], env=planted_env(folders),
                    out=copy / "out")
    par.record(request.config, "built", "demo_runs", par.DEMO_OUT)
    return {"baseline": baseline, "planted": planted, "control": control, "folders": folders, "configs": configs,
            "copy": copy, "empty": empty}


GENERATION = "<generation>"  # in COMMANDS, a folder of command_runs' own
# Every gantry command and flag, but for the plain build (demo_runs): name -> argv.
COMMANDS = {
    "site": ("build", "--site", HISTORY_RECENT),
    "output_dir": ("build", "--output-dir", GENERATION),
    "portfolio": ("portfolio",),
    "fires": ("fires",),
    "refresh": ("refresh",),
    "serve": ("serve",),
}


@pytest.fixture(scope="module")
def command_runs(demo_runs, tmp_path_factory):
    """{name: {"baseline", "planted", "control", "written", "allowed"}} for each of COMMANDS, in the
    environments of demo_runs: the first two over the sample config, the control over demo_runs' copy
    of the samples. "written" is what the planted run of a build wrote, {relative path: bytes}, with
    nothing left there from an earlier run; "allowed" the folders outside samples/ it writes to.

    The control of `refresh` has its own config, the copy's plus a refresh folder: the sample sets
    none, so only there does the command go past its config and run the job. `serve` stops at its
    missing address in every run, since a server that starts does not end by itself: what it reads
    for a request is tests/test_serve.py's to judge (#64).

    Asks for demo_runs, whose trees are captured by then: `site` writes the real samples/out, so it
    runs only in the worker that holds demo_runs' claim to it."""
    from gantry.config import load_config

    if load_config(GANTRY_SAMPLE).refresh.dir is not None:
        pytest.fail("the sample config sets [refresh] dir: `gantry refresh` would run whole in the real tree",
                    pytrace=False)
    base, folders = tmp_path_factory.mktemp("command_reads"), demo_runs["folders"]
    empty, planted = demo_runs["empty"], {"cwd": folders["cwd"], "env": planted_env(folders)}
    copied = demo_runs["copy"] / "gantry.sample.toml"
    refreshing = copied.with_name("refresh.toml")
    refreshing.write_bytes(copied.read_bytes() + b'\n[refresh]\ndir = "../refresh"\nupdate = []\n')
    generation, page = base / "generation", SAMPLES / "out" / "sites" / f"{HISTORY_RECENT}.html"
    runs = {}
    for name, argv in COMMANDS.items():
        argv = [generation if arg == GENERATION else arg for arg in argv]

        def run(label, config, where):
            # The same folder each time, since the command prints it; emptied, so each run writes its own.
            shutil.rmtree(generation, ignore_errors=True)
            return run_command(base / f"{name}-{label}.json", argv, config, **where, exits=(0, 1))

        got = runs[name] = {"allowed": [generation] if name == "output_dir" else []}
        got["baseline"] = run("baseline", GANTRY_SAMPLE, empty)
        if name == "site":
            page.unlink()
        got["planted"] = run("planted", GANTRY_SAMPLE, planted)
        got["written"] = written_bytes(generation) if name == "output_dir" else {}
        if name == "site" and page.is_file():
            got["written"] = {f"sites/{page.name}": page.read_bytes()}
        got["control"] = run("control", refreshing if name == "refresh" else copied, planted)
    return runs


def demo_kwargs(planted=(), allowed=()):
    """The classifier's arguments for a demo-shaped run, the git-helper entries
    in: the demo build starts git since #29 bound the history reader. `allowed`
    adds folders to samples/ and the package."""
    return {"allowed": [SAMPLES, PACKAGE, *allowed], "planted": list(planted), "by_name": ALL_BY_NAME}


# --- the demo build ---------------------------------------------------------------------


@pytest.mark.verifies("gantry:SR-3", "gantry:FR-22", "gantry:CON-3")
def test_demo_build_reads_only_samples_and_the_package(demo_runs):
    planted = demo_runs["planted"]
    record = planted.record
    assert planted.code == 0
    assert record["hook_errors"] == 0
    assert record["safe_path"] is True and record["dont_write_bytecode"] is True
    kwargs = demo_kwargs(demo_runs["folders"].values())
    found = violations(record, **kwargs)
    assert found == [], describe(found)
    assert set(BY_NAME) <= used_by_name(record, **kwargs)
    # The build opens no working-tree WBS.md (#12): every site's nodes come from the portfolio JSON.
    assert wbs_files(GANTRY_SAMPLE)
    assert wbs_opens(record) == set()
    document = document_file(GANTRY_SAMPLE)
    assert document_opens(record, document) == {document}
    assert any(e["event"] == "open" and _path(e, record) is not None and inside(_path(e, record), PACKAGE)
               and any(g[0] == "roots.py" for g in e["gantry"]) for e in record["events"])


@pytest.mark.verifies("gantry:SR-3", "gantry:FR-22", "gantry:CON-3")
def test_planted_configs_change_nothing(demo_runs):
    baseline, planted = demo_runs["baseline"], demo_runs["planted"]
    # No sample holds the token. The build's own output is judged apart: a hit there is no
    # collision. history/out and devagent/out are complete here, since demo_runs asks for both.
    out = SAMPLES / "out"
    assert (SAMPLES / "gantry.sample.toml").is_file() and (SAMPLES / "harbor" / "WBS.md").is_file()
    assert sentinel_hits(SAMPLES, skip=[out]) == [], "a sample holds SENTINEL: choose another token"
    assert sentinel_hits(out) == [], ("a planted config reached samples/out, in this run or an earlier one "
                                      "(the folder is never cleared: delete it once the leak is fixed)")
    # All but the record. Both builds write samples/out uncleared, so the tree
    # alone would not show a page the planted run failed to write; stdout does.
    assert baseline[:4] == planted[:4]
    tree = planted.tree
    assert "index.html" in tree
    assert any(re.fullmatch(r"sites/[^/]+\.html", name) for name in tree)
    for blob in (planted.stdout, planted.stderr, *tree.values()):
        assert SENTINEL_BYTES not in blob


def test_control_copy_outside_the_sample_directory_is_seen(demo_runs):
    record = demo_runs["control"].record
    assert demo_runs["control"].code == 0
    assert record["hook_errors"] == 0
    config = demo_runs["copy"] / "gantry.sample.toml"
    assert wbs_files(config) and wbs_opens(record) == set()
    expected = {document_file(config)}
    assert document_opens(record, *expected) == expected
    found = violations(record, **demo_kwargs(demo_runs["folders"].values()))
    assert expected <= outside_paths(found, record)
    assert [item for reason, item in found if reason == "planted"] == [], describe(found)


# --- the other commands, and the build's flags ---------------------------------------------

# `gantry snapshot` and `gantry machine-serve` take no --config, so they are not among COMMANDS:
# test_snapshot_reads_only_devagents_home and test_machine_serve_reads_only_devagents_home.
SNAPSHOT_FLAGS = ("--help", "--project", "--machine", "--timeout", "--no-text")
MACHINE_SERVE_FLAGS = ("--help", "--address", "--port", "--project", "--hostname", "--machine", "--no-text")
# Written out: a name dropped from COMMANDS fails.
COMMAND_NAMES = ["site", "output_dir", "portfolio", "fires", "refresh", "serve"]


def test_every_command_and_flag_is_run():
    """Against gantry's own parser, so a command or a flag added there must be added here."""
    from gantry.cli import _parser

    subparsers, = (action for action in _parser()._actions if isinstance(action, argparse._SubParsersAction))
    has = {(name, option) for name, command in subparsers.choices.items() for action in command._actions
           for option in action.option_strings if option.startswith("--")}
    run = {(argv[0], option) for argv in COMMANDS.values()
           for option in ("--help", "--config", *(arg for arg in argv if arg.startswith("--")))}
    assert has == (run | {("snapshot", option) for option in SNAPSHOT_FLAGS}
                   | {("machine-serve", option) for option in MACHINE_SERVE_FLAGS})
    assert set(COMMANDS) == set(COMMAND_NAMES)


@pytest.mark.verifies("gantry:SR-3")
@pytest.mark.parametrize("name", COMMAND_NAMES)
def test_every_command_reads_only_samples_and_the_package(command_runs, demo_runs, name):
    baseline, planted = command_runs[name]["baseline"], command_runs[name]["planted"]
    assert planted.code == (1 if name in ("refresh", "serve") else 0)
    assert planted.record["hook_errors"] == 0
    allowed = command_runs[name]["allowed"]
    found = violations(planted.record, **demo_kwargs(demo_runs["folders"].values(), allowed))
    assert found == [], describe(found)
    assert planted[:3] == baseline[:3]  # exit, stdout, stderr
    for blob in (planted.stdout, planted.stderr):
        assert SENTINEL_BYTES not in blob


@pytest.mark.parametrize("name, pages", [("site", [f"sites/{HISTORY_RECENT}.html"]),
                                         ("output_dir", ["index.html", "build.json"])])
def test_planted_builds_write_their_pages_without_the_plant(command_runs, name, pages):
    written = command_runs[name]["written"]
    assert set(pages) <= set(written)
    assert [path for path, blob in written.items() if SENTINEL in path or SENTINEL_BYTES in blob] == []


def test_snapshot_reads_only_devagents_home(tmp_path):
    """Of the planted folders, only the one DA_HOME names: no installation config, no home folder (#279)."""
    folders, _ = plant(tmp_path / "p")
    (tmp_path / "no-programs").mkdir()
    env = {**planted_env(folders), "PATH": str(tmp_path / "no-programs")}
    record_file = tmp_path / "record.json"
    ran = launch([record_file, ROOT, "snapshot", "--project", SENTINEL, "--machine", "gannet"],
                 cwd=folders["cwd"], env=env)
    record = read_record(ran, record_file)
    assert record["hook_errors"] == 0 and json.loads(ran.stdout)["projects"] == [SENTINEL]
    others = [folder for name, folder in folders.items() if name != "da_home"]
    found = violations(record, allowed=[PACKAGE, folders["da_home"]], planted=others, by_name={})
    assert found == [], describe(found)
    # Control: the spy saw the config it did read.
    seen = violations(record, allowed=[PACKAGE], planted=folders.values(), by_name={})
    assert canon(folders["da_home"] / "config.toml") in {canon(_path(item, record)) for _, item in seen}


def test_machine_serve_reads_only_devagents_home(tmp_path):
    """As `gantry snapshot`. Its port is taken, so the run ends after what it reads at its start (#281)."""
    folders, _ = plant(tmp_path / "p")
    (tmp_path / "no-programs").mkdir()
    env = {**planted_env(folders), "PATH": str(tmp_path / "no-programs")}
    record_file = tmp_path / "record.json"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        ran = launch([record_file, ROOT, "machine-serve", "--address", "127.0.0.1", "--port", held.getsockname()[1],
                      "--project", SENTINEL, "--machine", "gannet"], cwd=folders["cwd"], env=env)
    record = read_record(ran, record_file, exits=(1,))
    assert record["hook_errors"] == 0 and b"cannot listen on 127.0.0.1" in ran.stderr
    others = [folder for name, folder in folders.items() if name != "da_home"]
    found = violations(record, allowed=[PACKAGE, folders["da_home"]], planted=others, by_name={})
    assert found == [], describe(found)
    # Control: the spy saw the config it did read.
    seen = violations(record, allowed=[PACKAGE], planted=folders.values(), by_name={})
    assert canon(folders["da_home"] / "config.toml") in {canon(_path(item, record)) for _, item in seen}


def test_snapshot_opens_only_listed_transcripts(tmp_path):
    folders, _ = plant(tmp_path / "p")
    listed = json.dumps([{"sessionId": SESSION, "status": "idle", "cwd": str(tmp_path)}])
    stand_in = claude_stand_in(tmp_path / "bin", f"print({listed!r})\n")
    record_file = tmp_path / "record.json"
    ran = launch([record_file, ROOT, "snapshot", "--project", SENTINEL, "--machine", "gannet", "--timeout", 60],
                 cwd=folders["cwd"], env={**planted_env(folders), **stand_in})
    record = read_record(ran, record_file)
    assert record["hook_errors"] == 0 and json.loads(ran.stdout)["sessions"] == [{"state": "unknown"}]
    opened = {canon(_path(item, record)) for item in record["events"] if item["event"] == "open" and _path(item, record)}
    transcripts = planted_transcripts(folders)
    assert {name for name, path in transcripts.items() if canon(path) in opened} == {"listed"}


def test_sample_refresh_stops_at_its_missing_folder(command_runs):
    assert b"[refresh] dir is not set" in command_runs["refresh"]["planted"].stderr


def test_sample_serve_stops_at_its_missing_address(command_runs):
    for run in ("baseline", "planted", "control"):
        assert b"[serve] address is not set" in command_runs["serve"][run].stderr


@pytest.mark.parametrize("name", COMMAND_NAMES)
def test_every_command_control_outside_the_sample_directory_is_seen(command_runs, demo_runs, name):
    """The same commands over the samples copy: what each one reads there is reported."""
    control, copy = command_runs[name]["control"], demo_runs["copy"]
    assert control.code == (1 if name == "serve" else 0)
    assert control.record["hook_errors"] == 0
    refresh = copy.parent / "refresh"
    expected = {
        "site": [copy / "gantry.sample.toml", document_file(copy / "gantry.sample.toml")],
        "output_dir": [copy / "gantry.sample.toml", document_file(copy / "gantry.sample.toml")],
        "portfolio": [copy / "gantry.sample.toml", copy / "portfolio.md"],
        "fires": [copy / "gantry.sample.toml", copy / "fires.md"],
        "refresh": [copy / "refresh.toml", refresh / "update.json"],
        "serve": [copy / "gantry.sample.toml"],
    }[name]
    found = violations(control.record, **demo_kwargs(demo_runs["folders"].values()))
    assert {canon(path) for path in expected} <= outside_paths(found, control.record)
    assert [item for reason, item in found if reason == "planted"] == [], describe(found)


def test_refresh_control_runs_the_whole_job(command_runs, demo_runs):
    """The control of `refresh` judges the job's own reads too. The hook does not follow the one
    process it starts, its build: that is a `gantry build --output-dir`, whose reads the `output_dir`
    runs judge, and here only its output is checked."""
    record, refresh = command_runs["refresh"]["control"].record, demo_runs["copy"].parent / "refresh"
    spawns = [item["event"] for item in record["events"] if item["event"] in SPAWNS]
    assert spawns.count("subprocess.Popen") == 1
    # One violation per spawn event: Windows records the Popen and its CreateProcess.
    reasons = [reason for reason, _ in violations(record, **demo_kwargs(demo_runs["folders"].values()))]
    assert reasons.count("starts a process") == len(spawns)
    assert len(list(refresh.glob("generations/*/index.html"))) == 1
    assert sentinel_hits(refresh) == []


# --- the plants ---------------------------------------------------------------------------


# Written out, not taken from LOOKUP_NAMES or plant(): a name dropped there fails here.
ELEVEN_NAMES = ("HOME", "USERPROFILE", "XDG_CONFIG_HOME", "GANTRY_CONFIG", "DA_HOME",
             "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH", "XDG_CONFIG_DIRS", "CLAUDE_CONFIG_DIR")
PLANTED_CONFIGS = ("home", "home_config", "env", "xdg", "appdata", "localappdata", "xdg_dirs", "cwd")


@pytest.mark.parametrize("name", ELEVEN_NAMES)
def test_child_env_removes_every_lookup_name(monkeypatch, name):
    monkeypatch.setenv(name, "host")
    assert name not in child_env()


def test_planted_env_points_into_the_plant(tmp_path):
    root = tmp_path / "p"
    folders, _ = plant(root)
    env = planted_env(folders)
    assert set(LOOKUP_NAMES) == set(ELEVEN_NAMES)
    assert [name for name in ELEVEN_NAMES if name != "HOMEPATH" and not inside(env[name], root)] == []
    drive, path, home = env["HOMEDRIVE"], env["HOMEPATH"], str(folders["home"])
    assert drive and path and drive + path == home == os.path.join(drive, path)


@pytest.mark.parametrize("name", PLANTED_CONFIGS)
def test_each_plant_is_a_working_config(tmp_path, name):
    folders, configs = plant(tmp_path / "p")
    assert set(configs) == set(PLANTED_CONFIGS)
    ran = launch([tmp_path / "rec.json", ROOT, "build", "--config", configs[name]], cwd=tmp_path,
                 env=child_env(HOME=tmp_path, USERPROFILE=tmp_path))
    read_record(ran, tmp_path / "rec.json")
    tree = written_bytes(configs[name].parent / "out")
    page = f"sites/{SENTINEL}.html"
    assert page in tree, sorted(tree)
    # The leaf title: the site's name alone would put SENTINEL on a page of an unread plan.
    assert PLANTED_LEAF.encode("ascii") in tree[page]


def test_sentinel_scan_finds_a_planted_file(tmp_path):
    folders, _ = plant(tmp_path / "p")
    assert f"{SENTINEL}/WBS.md" in sentinel_hits(folders["da_home"])
    assert sentinel_hits(tmp_path / "p", skip=folders.values()) == []
    (tmp_path / "empty").mkdir()
    assert sentinel_hits(tmp_path / "empty") == []


def test_a_child_that_raised_never_passes_as_exit_1(tmp_path):
    record = tmp_path / "rec.json"
    ran = subprocess.CompletedProcess([], 1, b"", b"Traceback")
    record.write_text('{"exit": 1}', encoding="utf-8")
    assert read_record(ran, record, exits=(0, 1)) == {"exit": 1}
    with pytest.raises(pytest.fail.Exception):
        read_record(ran, record)
    record.write_text('{"exit": "raised: ValueError"}', encoding="utf-8")
    with pytest.raises(pytest.fail.Exception):
        read_record(ran, record, exits=(0, 1))


def test_runner_refuses_a_foreign_gantry(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    ran = launch([tmp_path / "rec.json", empty, "build", "--config", GANTRY_SAMPLE],
                 cwd=tmp_path, env=child_env())
    assert ran.returncode == 3
    assert len(ran.stderr.decode("utf-8", "replace").strip().splitlines()) == 1
    assert not (tmp_path / "rec.json").exists()


def test_real_git_call_record_is_classified(tmp_path, built_sample_history):
    record_file = tmp_path / "rec.json"
    repo = SAMPLES / "history" / "out" / HISTORY_RECENT
    ran = launch(["--git-probe", record_file, ROOT, repo, gantry_root()], cwd=tmp_path, env=child_env())
    record = read_record(ran, record_file)
    assert record["exit"] == 0 and record["hook_errors"] == 0
    assert len([e for e in record["events"] if e["event"] == "subprocess.Popen"]) == 1
    kwargs = demo_kwargs()
    found = violations(record, **kwargs)
    assert found == [], describe(found)
    assert set(GIT_HELPER_BY_NAME) <= used_by_name(record, **kwargs)
    # Control: the same call run elsewhere is a violation, once per spawn event
    # (Popen, and on Windows its CreateProcess), and nothing else is.
    spawns = [item for item in record["events"] if item["event"] in SPAWNS]
    for item in spawns:
        item["popen_cwd"] = str(tmp_path)
    assert [reason for reason, _ in violations(record, **kwargs)] == ["starts a process"] * len(spawns)


# --- the demo's git reads (AC 3) -----------------------------------------------------------


@pytest.mark.verifies("gantry:SR-3")
def test_sample_installation_git_reads_stay_in_the_sample_directory(tmp_path, monkeypatch, built_sample_history):
    """In process, over the sample installation: every git call the history
    reader makes stays in the sample directory."""
    from gantry import wbs_history
    from gantry.config import load_config
    from gantry.sites import config_roots, load_sites
    from helpers_history import spy_git, spy_repository
    from sample_roles import HISTORY_LESS

    calls = spy_git(monkeypatch)
    given = spy_repository(monkeypatch)
    config = load_config(GANTRY_SAMPLE)
    roots = config_roots(config)
    sites, _ = load_sites(config, roots)
    cache = wbs_history.HistoryCache()
    answers = {s.name: wbs_history.last_state_change(roots, s, config, config.as_of, 4, cache) for s in sites}
    assert sites and len(answers) == len(sites)
    repos = [r for r in given if isinstance(r, wbs_history.Repo)]
    assert len(repos) >= 3
    assert [r.top for r in repos if not inside(r.top, SAMPLES)] == []
    history = {n for n, o in config.sites.items() if o.history is not None}
    assert len(history) == 3
    assert {n for n, a in answers.items() if isinstance(a.repo, wbs_history.Repo)} == history
    assert answers[HISTORY_LESS].no_data.text == "no data: in no repository"
    assert calls
    assert [cwd for _, cwd, _ in calls if not inside(cwd, SAMPLES)] == []
    assert {canon(ceiling) for _, _, ceiling in calls} == {canon(gantry_root())}
    # Control: `inside` is not always true.
    assert not inside(gantry_root(), SAMPLES)
    assert not inside(tmp_path, SAMPLES)


def test_demo_build_starts_git(demo_runs):
    """#29 bound the history reader into the build: the demo build starts git,
    and every start is classified as the git helper by
    test_demo_build_reads_only_samples_and_the_package."""
    for run in ("planted", "baseline"):
        record = demo_runs[run].record
        assert record["hook_errors"] == 0
        events = [e["event"] for e in record["events"]]
        assert [e for e in events if e in PROCESS_EVENTS] == [], "the demo build starts a process"
        assert [e for e in events if e == "subprocess.Popen"], "the demo build starts no git"


# --- the classifier's controls ----------------------------------------------------------


def _ev(event, arg, *, inner=None, gantry=(("roots.py", "open_confined"),), **more):
    inner = [str(PACKAGE / "roots.py"), "open_confined"] if inner is None else list(inner)
    return {"event": event, "arg": arg, "inner": inner, "gantry": [list(g) for g in gantry], **more}


IMPORT_INNER = ("<frozen importlib._bootstrap_external>", "get_data")
GIT_GANTRY = (RUN_GIT, ("wbs_history.py", "last_state_change"))


def _popen(argv, cwd, gantry=GIT_GANTRY):
    return _ev("subprocess.Popen", None, inner=("subprocess.py", "_execute_child"), gantry=gantry, argv=argv,
               popen_cwd=str(cwd))


def _create_process(cwd):
    return _ev("_winapi.CreateProcess", None, inner=("subprocess.py", "_execute_child"), gantry=GIT_GANTRY,
               argv="", popen_cwd=str(cwd))


def _other_drive():
    drive = os.path.splitdrive(str(ROOT))[0].upper()
    letter = "Q" if drive != "Q:" else "R"
    return letter + ":" + os.sep + "elsewhere" + os.sep + "x.toml"


def _rows(tmp):
    """(row id, event, expected reason); `tmp` holds the planted, outside and sys.path folders."""
    stdlib_file = str(Path(sysconfig.get_paths()["stdlib"]) / "os.py")
    planted = str(tmp / "plant" / "gantry.toml")
    outside = str(tmp / "outside" / "x.toml")
    entry = str(tmp / "entry")
    samples = str(SAMPLES / "harbor" / "WBS.md")
    sibling = str(SAMPLES.parent / (SAMPLES.name + "-x") / "WBS.md")
    flipped = samples.swapcase() if os.name == "nt" else samples.replace(SAMPLES.name, SAMPLES.name.upper())
    git_posix = ["git", "rev-parse", "--show-toplevel"]
    git_windows = "git rev-parse --show-toplevel"
    harbor_history = SAMPLES / "history" / "out" / "harbor"
    return [
        ("planted-open", _ev("open", planted), "planted"),
        ("planted-import", _ev("open", planted, inner=IMPORT_INNER), "planted"),
        ("outside-open", _ev("open", outside), "outside"),
        ("outside-listdir", _ev("os.listdir", outside), "outside"),
        ("outside-scandir", _ev("os.scandir", outside), "outside"),
        ("stdlib-import", _ev("open", stdlib_file, inner=IMPORT_INNER), "import system"),
        ("stdlib-not-import", _ev("open", stdlib_file), "outside"),
        ("syspath-listing-import", _ev("os.listdir", entry, inner=IMPORT_INNER), "import system"),
        ("syspath-listing-not-import", _ev("os.listdir", entry), "outside"),
        ("syspath-child-import", _ev("open", str(Path(entry) / "mod.py"), inner=IMPORT_INNER), "outside"),
        ("samples", _ev("open", samples), "allowed folder"),
        ("package", _ev("open", str(PACKAGE / "templates" / "x.html")), "allowed folder"),
        ("sibling-of-samples", _ev("open", sibling), "outside"),
        ("case-changed-samples", _ev("open", flipped), "allowed folder" if os.name == "nt" else "outside"),
        ("descriptor-write-confined", _ev("open", 3, inner=("<frozen os>", "fdopen"),
                                          gantry=(("roots.py", "write_confined"),)), "by name"),
        ("descriptor-other-frame", _ev("open", 3, inner=("<frozen os>", "fdopen"),
                                       gantry=(("build.py", "write_page"),)), "outside"),
        # On POSIX a drive-letter path is relative: it joins the planted working directory.
        ("other-drive", _ev("open", _other_drive()), "outside" if os.name == "nt" else "planted"),
        ("integer-arg-listing", _ev("os.listdir", 5), "outside"),
        ("os-system", _ev("os.system", "echo"), "starts a process"),
        ("os-exec", _ev("os.exec", "git"), "starts a process"),
        ("os-spawn", _ev("os.spawn", 0), "starts a process"),
        ("os-posix-spawn", _ev("os.posix_spawn", "git"), "starts a process"),
        ("os-startfile", _ev("os.startfile", "x.html"), "starts a process"),
        # A listing with no argument lists the working directory, planted here.
        ("listing-no-arg", _ev("os.listdir", None), "planted"),
        # A relative path joins the working directory, planted here.
        ("relative-open", _ev("open", "gantry.toml"), "planted"),
        ("popen-git-posix", _popen(git_posix, harbor_history), "git helper"),
        ("popen-git-windows", _popen(git_windows, harbor_history), "git helper"),
        ("popen-other-program", _popen(["python", "-c", "0"], harbor_history), "starts a process"),
        ("popen-git-cwd-outside", _popen(git_posix, tmp / "outside"), "starts a process"),
        ("popen-git-no-run-git", _popen(git_posix, harbor_history, gantry=(("build.py", "write_page"),)),
         "starts a process"),
        # Relative: it would resolve against the pytest process's directory.
        ("popen-git-relative-cwd", _popen(git_posix, os.path.relpath(harbor_history, ROOT)), "starts a process"),
        ("popen-git-no-cwd", {**_popen(git_posix, harbor_history), "popen_cwd": None}, "starts a process"),
        ("chdir", _ev("os.chdir", outside), "changes directory"),
        ("devnull-run-git", _ev("open", os.devnull, inner=("subprocess.py", "_get_devnull"), gantry=GIT_GANTRY),
         "by name"),
        ("devnull-other-frame", _ev("open", os.devnull, inner=("subprocess.py", "_get_devnull")), "outside"),
        ("os-fork", _ev("os.fork", None), "starts a process"),
        ("os-forkpty", _ev("os.forkpty", None), "starts a process"),
        ("winapi-create-process", _ev("_winapi.CreateProcess", None, argv="git rev-parse --show-toplevel",
                                      popen_cwd=str(harbor_history)), "starts a process"),
        # Python garbles CreateProcess's command line in the audit event, so it is
        # judged by the git-helper Popen it follows, never alone.
        ("winapi-create-process-alone", _create_process(harbor_history), "starts a process"),
        ("winapi-create-process-after-git-popen",
         [_popen(git_windows, harbor_history), _create_process(harbor_history)], ["git helper", "git helper"]),
        ("winapi-create-process-other-cwd",
         [_popen(git_windows, harbor_history), _create_process(tmp / "outside")], ["git helper", "starts a process"]),
    ]


# The ids touch no file, so a placeholder folder names them at collection.
ROW_IDS = [row for row, _, _ in _rows(Path("tmp"))]


JUDGED = frozenset({"open", "os.listdir", "os.scandir", "os.chdir", "subprocess.Popen", "_winapi.CreateProcess",
                    "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.startfile", "os.fork", "os.forkpty"})


def test_runner_records_every_event_the_classifier_judges():
    import demo_reads_runner

    assert PROCESS_EVENTS | SPAWNS | LISTINGS | {"open", "os.chdir"} == JUDGED
    assert demo_reads_runner.EVENTS == JUDGED


def test_every_judged_event_has_a_control_row(tmp_path):
    rows = [e for _, event, _ in _rows(tmp_path) for e in (event if isinstance(event, list) else [event])]
    assert {e["event"] for e in rows} == JUDGED


def test_the_allowed_samples_folder_is_the_sample_dir():
    from gantry.roots import sample_dir

    assert canon(SAMPLES) == canon(sample_dir())


def _synthetic(tmp, events):
    # The working directory is planted, as in the planted demo run.
    return {"cwd": str(tmp / "plant"), "stdlib": [sysconfig.get_paths()["stdlib"], sysconfig.get_paths()["platstdlib"]],
            "sys_path": [str(tmp / "entry")], "events": events if isinstance(events, list) else [events]}


OK_REASONS = frozenset({"allowed folder", "import system", "by name", "git helper"})


@pytest.mark.parametrize("row", ROW_IDS)
def test_classifier_controls(tmp_path, row):
    for folder in ("plant", "outside", "entry"):
        (tmp_path / folder).mkdir()
    (event, expected), = [(e, x) for r, e, x in _rows(tmp_path) if r == row]
    got = classify(_synthetic(tmp_path, event), **demo_kwargs([tmp_path / "plant"]))
    expected = expected if isinstance(expected, list) else [expected]
    assert [reason if isinstance(reason, str) else reason[0] for _, reason, _ in got] == expected, got
    assert [verdict for verdict, _, _ in got] == ["ok" if x in OK_REASONS else "violation" for x in expected]


# --- no module names a default-lookup variable --------------------------------------------

LOOKUP_RE = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(LOOKUP_NAMES) + r")(?![A-Za-z0-9_])")


def lookup_name_hits(folder):
    """{relative path: [names]} for every file under `folder` naming a lookup variable."""
    folder = Path(folder)
    hits = {}
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or "__pycache__" in path.relative_to(folder).parts:
            continue
        found = LOOKUP_RE.findall(path.read_bytes().decode("latin-1"))
        if found:
            hits[path.relative_to(folder).as_posix()] = found
    return hits


@pytest.mark.verifies("gantry:SR-3")
def test_no_gantry_module_names_a_default_lookup_variable():
    """But two: `gantry snapshot` alone finds a folder by itself, devagent's through DA_HOME (#279) and
    Claude Code's through CLAUDE_CONFIG_DIR (#280)."""
    assert len([p for p in PACKAGE.rglob("*.py") if "__pycache__" not in p.parts]) >= 20
    assert {path: set(names) for path, names in lookup_name_hits(PACKAGE).items()} == {
        "claude_transcripts.py": {"CLAUDE_CONFIG_DIR"}, "devagent_state.py": {"DA_HOME"}}


@pytest.mark.parametrize("name", LOOKUP_NAMES)
@pytest.mark.parametrize("form", ["literal", "subscript", "comment"])
def test_env_name_scan_flags_each_name(tmp_path, name, form):
    text = {"literal": f'key = "{name}"\n', "subscript": f"value = os.environ[{name!r}]\n",
            "comment": f"# reads {name} first\n"}[form]
    (tmp_path / "mod.py").write_text(text, encoding="utf-8")
    assert lookup_name_hits(tmp_path) == {"mod.py": [name]}


def test_env_name_scan_ignores_longer_words(tmp_path):
    (tmp_path / "mod.py").write_text("HOMEPAGE = 1\nhome = 2\nMY_HOME_DIR = 3\nHOMEPATHS = 4\nMY_APPDATA = 5\n",
                                     encoding="utf-8")
    assert lookup_name_hits(tmp_path) == {}


# --- the documentation ------------------------------------------------------------------


def test_config_doc_states_the_git_history_rule():
    from gantry import wbs_history

    text = (ROOT / "docs" / "config.md").read_bytes().decode("utf-8")
    start = text.index("## Where a build may read and write")
    end = text.index("\n## ", start + 3)
    section = " ".join(text[start:end].split())
    assert "**Git reads a history directory's repository.**" in section
    assert "no data: " + wbs_history.OUTSIDE_ROOTS in section
    assert "git never receives the path" in section


# --- the sample results' reads (#71) -------------------------------------------------------


@pytest.mark.verifies("gantry:SR-3")
def test_sample_results_reads_stay_in_the_sample_directory(tmp_path, monkeypatch):
    """In process, over the sample installation: every results file the reader
    opens lies in the sample directory; one outside the roots is never opened."""
    import builtins

    from gantry import roots as roots_module
    from gantry import verification as v
    from gantry.config import load_config
    from gantry.sites import config_roots

    opened = []

    def spy(path, *args, **kwargs):
        opened.append(os.fspath(path))
        return builtins.open(path, *args, **kwargs)

    monkeypatch.setattr(roots_module, "open", spy, raising=False)
    config = load_config(GANTRY_SAMPLE)
    roots = config_roots(config)
    for name, site in config.sites.items():
        v.read_results(roots, v.results_files(name, site.verification), name, budget=v.Budget())
    assert len(opened) >= 3
    assert [p for p in opened if not inside(p, SAMPLES)] == []
    # Control: a results file outside the roots is refused unopened.
    opened.clear()
    elsewhere = tmp_path / "results.xml"
    elsewhere.write_bytes(b"<testsuites/>")
    got = v.read_results(roots, (v.ResultsFile("site.x.verification", elsewhere),), "x", budget=v.Budget())
    assert [e.kind for e in got.report] == ["results_unreadable"]
    assert "outside the configured roots" in got.report[0].message
    assert opened == []
    assert not inside(elsewhere, SAMPLES)
