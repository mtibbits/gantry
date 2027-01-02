"""What the workers of one parallel run share (#240): a folder, and the build record in it.

A plain module, not a test module; it resolves like helpers_config (see
sample_roles's import contract). Under pytest-xdist every worker runs the
session and module fixtures itself, so a fixture that writes into the real
checkout needs the workers of one run to agree on who builds. They agree in a
folder unique to that run: the controller makes it (tests/conftest.py
pytest_configure_node) and hands it to each worker in `workerinput`.

A process's role comes only from `config.workerinput`, which a worker has and
a plain run or the controller does not; never from the PYTEST_XDIST_*
variables, which a child pytest inherits (tests/helpers_gate.py).

The record: each event writes one file <shared>/record/<event>.<fixture>.<workerid>.<pid>
holding one LF-terminated UTF-8 line,

    <event> <fixture> <workerid> <pid> <relpath> <fingerprint>

`event` is attempt (a build starts, before it writes anything), built (it
succeeded) or read (a requester read the output back). `relpath` is POSIX,
relative to the checkout root. `fingerprint` is head=<40 hex>, sha256=<64 hex>
or `-`. A plain run writes no record and makes no folder.

The claim (build_once): the first worker to need a shared output creates
<shared>/<fixture>.claim exclusively, builds, and publishes <fixture>.done;
the others wait for it. A build that raises publishes <fixture>.failed, which
holds the exception's type name and the worker id and never its message, so no
path reaches another worker's failure text. A worker killed while it holds a
claim publishes nothing: the others wait out SHARED_WAIT and fail.

One worker only (hold_alone): a fixture whose output cannot be shared claims
<fixture>.claim for its worker and publishes nothing; a second worker that
asks fails, naming the --dist mode that keeps the fixture's tests on one worker.
"""

import hashlib
import os
import shutil
import tempfile
import time
from pathlib import Path

import pytest

OPTION = "--gantry-shared-dir"
KEY = "gantry_shared_dir"
POLL = 0.1  # seconds between looks at another worker's build
# Seconds a worker waits for another worker's build: at least 20 times the slowest build
# measured, and never below 60. Measured for #240: the history build took 0.12 s and the
# document 0.03 s on Linux, and the history build about 1 s as a Windows CI step.
SHARED_WAIT = 60
NO_SHARED = "{fixture}: this xdist worker was given no shared folder (tests/conftest.py pytest_configure_node)"
BUILD_FAILED = "{fixture}: the build failed in worker {holder} ({type})"
BUILD_STALLED = "{fixture}: worker {holder} claimed the build and has not finished in {timeout:g} s"
BUILD_REFUSED = "{fixture}: {name} could not be read in {timeout:g} s (PermissionError: {reason})"
USED_FOLDER = f"{OPTION}: the folder exists and is not empty; give a new or empty folder"
# The --dist mode of a parallel run. It keeps every test of one file on one worker, so a
# module-scoped fixture that hold_alone guards has one writer.
DIST = "loadfile"
ONE_WORKER = ("{fixture}: worker {holder} already has it in this run, and its output cannot be shared; "
              f"run the workers with --dist {DIST}, which keeps its tests on one worker "
              "(if the run already does, worker {holder} crashed and its tests moved to this one)")
HISTORY_OUT = "samples/history/out"
DOCUMENT_OUT = "samples/devagent/out"
DOCUMENT = DOCUMENT_OUT + "/portfolio/portfolio.json"
DEMO_OUT = "samples/out"
# The folders of the real samples tree that a fixture builds; git ignores each.
OUT_FOLDERS = (HISTORY_OUT, DOCUMENT_OUT, DEMO_OUT)

_FOLDER = pytest.StashKey[Path]()


def is_worker(config) -> bool:
    return hasattr(config, "workerinput")


def walk_outside_out(root):
    """Every file and folder under `root`, sorted, but for the folders named out and what is in them.

    For a test that walks the real samples tree and owns none of its out folders: a worker of a
    parallel run may be building one, and a walk that enters it reads half a tree, or fails on an
    entry that has gone (pathlib's glob on Python 3.11 lets that error through). The walk never
    lists a folder named out; a file of that name is listed like any other.
    """
    found = []
    for folder, folders, files in os.walk(root):
        folders[:] = [name for name in folders if name != "out"]
        found += [Path(folder, name) for name in (*folders, *files)]
    return sorted(found)


def shared_dir(config, fixture):
    """The run's shared folder on an xdist worker; None in a plain run and on the controller.
    A worker that was handed none fails the test that asked, naming `fixture`."""
    if not is_worker(config):
        return None
    if KEY not in config.workerinput:
        pytest.fail(NO_SHARED.format(fixture=fixture), pytrace=False)
    return Path(config.workerinput[KEY])


def record(config, event, fixture, relpath, fingerprint="-"):
    """Write one record line on a worker; nothing in a plain run. `fingerprint` is the text,
    or a function that reads it back, called only when a line is written. A second same
    event of one process appends a second line, which a reader of the record sees as a
    broken file."""
    shared = shared_dir(config, fixture)
    if shared is None:
        return
    if callable(fingerprint):
        fingerprint = fingerprint()
    workerid, pid = config.workerinput["workerid"], os.getpid()
    folder = shared / "record"
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / f"{event}.{fixture}.{workerid}.{pid}", "ab") as out:
        out.write(f"{event} {fixture} {workerid} {pid} {relpath} {fingerprint}\n".encode("utf-8"))


def fingerprint_history(out) -> str:
    """head=<id>: the HEAD of the history repository at `out` itself, never of one above it."""
    from helpers_history import git

    return "head=" + git(out, "--git-dir", ".git", "rev-parse", "--verify", "HEAD").strip()


def fingerprint_file(path) -> str:
    """sha256=<hex> of the file's bytes."""
    return "sha256=" + hashlib.sha256(Path(path).read_bytes()).hexdigest()


# --- build once behind a claim ---------------------------------------------------------------


def claim(shared, fixture, workerid) -> bool:
    """Create <shared>/<fixture>.claim, holding the worker id; False when it already exists.
    The create is exclusive across processes, so one worker of a run wins."""
    try:
        fd = os.open(Path(shared) / f"{fixture}.claim", os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "wb") as out:
        out.write(workerid.encode("utf-8"))
    return True


def _holder(shared, fixture) -> str:
    """The worker id in <fixture>.claim. The holder writes it just after it creates the file,
    so an empty claim is read again for up to a second."""
    path = Path(shared) / f"{fixture}.claim"
    for _ in range(10):
        text = path.read_bytes().decode("utf-8")
        if text:
            return text
        time.sleep(POLL)
    return "?"


def hold_alone(config, fixture):
    """Keep `fixture` to one worker of a parallel run; nothing in a plain run.

    For a fixture that writes into the real checkout and whose output the workers cannot share,
    so the --dist mode must keep its tests on one worker (tests/test_demo_reads.py's demo_runs).
    The first worker to ask holds the claim for the rest of the run, and may ask again. Any
    other worker that asks fails, naming the mode: under xdist's default mode two workers would
    otherwise build over each other, with every test green. Under the mode itself a second
    worker asks only when the holder crashed and xdist moved its tests, and the message says so."""
    shared = shared_dir(config, fixture)
    if shared is None:
        return
    workerid = config.workerinput["workerid"]
    if claim(shared, fixture, workerid):
        return
    holder = _holder(shared, fixture)
    if holder != workerid:
        pytest.fail(ONE_WORKER.format(fixture=fixture, holder=holder), pytrace=False)


def _publish(shared, name, text, workerid):
    """Write <shared>/<name> whole: a reader sees all of it or no file."""
    temporary = Path(shared) / f"{name}.{workerid}.tmp"
    temporary.write_bytes(text.encode("utf-8"))
    os.replace(temporary, Path(shared) / name)


def _read(path) -> str | None:
    """The UTF-8 text of `path`; None when there is no such file."""
    try:
        return path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None


def wait_done(shared, fixture, timeout=SHARED_WAIT) -> str:
    """Wait for the claim holder's build: the text of <fixture>.done. A <fixture>.failed, or
    neither within `timeout` seconds, fails the test that asked. Windows can refuse a read
    for a moment while the file is renamed into place, so a refused read is tried again
    until the time limit."""
    shared = Path(shared)
    done, failed = shared / f"{fixture}.done", shared / f"{fixture}.failed"
    deadline = time.monotonic() + timeout
    while True:
        refusal = None
        try:
            path = done
            text = _read(path)
            if text is not None:
                return text
            path = failed
            text = _read(path)
            if text is not None:
                kind, _, holder = text.strip().partition(" ")
                pytest.fail(BUILD_FAILED.format(fixture=fixture, holder=holder, type=kind), pytrace=False)
        except PermissionError as error:
            refusal = path.name, error.strerror
        if time.monotonic() >= deadline:
            if refusal:
                name, reason = refusal
                pytest.fail(BUILD_REFUSED.format(fixture=fixture, name=name, timeout=timeout, reason=reason),
                            pytrace=False)
            holder = _holder(shared, fixture)
            pytest.fail(BUILD_STALLED.format(fixture=fixture, holder=holder, timeout=timeout), pytrace=False)
        time.sleep(POLL)


def build_once(config, fixture, build) -> str:
    """Run `build` once per parallel run, and return its text: in the worker that wins the
    claim, which then publishes the text; every other worker waits for that. A plain run has
    no claim and calls `build` itself."""
    shared = shared_dir(config, fixture)
    if shared is None:
        return build()
    workerid = config.workerinput["workerid"]
    if not claim(shared, fixture, workerid):
        return wait_done(shared, fixture)
    try:
        text = build()
    except BaseException as error:
        _publish(shared, f"{fixture}.failed", f"{type(error).__name__} {workerid}\n", workerid)
        raise
    _publish(shared, f"{fixture}.done", text, workerid)
    return text


# --- the controller's side (tests/conftest.py's hooks) --------------------------------------


def refuse_used_folder(config):
    """A folder the option names must be new or empty: an old claim or record in it would be
    read as this run's. Only where the folder is chosen, never on a worker."""
    given = config.getoption(OPTION)
    if given is None or is_worker(config):
        return
    folder = Path(given)
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise pytest.UsageError(USED_FOLDER)


def run_folder(config) -> Path:
    """The controller's shared folder for this run, made on first use: the option's (kept at
    the end), else a new temporary one (removed at the end). Kept on the config, so a worker
    that replaces a crashed one is handed the same folder."""
    if _FOLDER not in config.stash:
        given = config.getoption(OPTION)
        if given is None:
            config.stash[_FOLDER] = Path(tempfile.mkdtemp(prefix="gantry-xdist-"))
        else:
            folder = Path(os.path.abspath(given))
            folder.mkdir(parents=True, exist_ok=True)
            config.stash[_FOLDER] = folder
    return config.stash[_FOLDER]


def remove_run_folder(config):
    """Remove the temporary folder this config made, if it made one: a folder the option
    names is never removed."""
    if config.getoption(OPTION) is None and _FOLDER in config.stash:
        shutil.rmtree(config.stash[_FOLDER], ignore_errors=True)
