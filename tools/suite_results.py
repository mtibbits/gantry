"""Run Gantry's whole test suite and write its results file (#75).

    python tools/suite_results.py

Runs `python -m pytest -q -rs` from the repository root, with JUnit XML
going to a per-run temp file under the git-ignored out/test-results, and
publishes it as out/test-results/pytest.xml only when pytest ends with 0
(all passed) or 1 (some failed): a failing run is still evidence. Any other
end leaves the stable file as it was. It takes no arguments, so a run of
some tests (`-k`, one file) is plain `python -m pytest` and never writes
the file.

A run thinned by skips is a partial run, so it refuses before running when
any of the suite's skip gates is missing: `node`, jsdom at the page-script
harness's pin, the `gantry` console script on PATH, `bash` (POSIX), `git`
and a git work tree at the repository root, a devagent checkout at the
commit the fixtures were made from (GANTRY_DEVAGENT_DIR, read from the
repository root), a devagent checkout at the version of the second pin,
tests/devagent-latest.pin (GANTRY_DEVAGENT_LATEST_DIR, likewise; #235), or
pytest-xdist. These are the suite's skip gates it
knows: a new gate in the suite needs its check here too. One run per
checkout at a time: out/test-results/.lock holds it, and a killed run's
lock names its pid.

Exit codes. 0 and 1 mean the file was written, and are pytest's own code;
anything else means it was not written:

- 3: the temp file could not replace the stable file;
- 4: an argument was given, or PYTEST_ADDOPTS is set;
- 5: not a full run (a gate is missing; the line names it);
- 6: another run holds the lock;
- 7: pytest ended without a publishable file (another pytest code, an
  interrupt or termination, or no temp file);
- 8: an internal error in this tool.

It imports nothing from gantry and only the standard library.
"""

import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = Path("out") / "test-results"
STABLE = RESULTS / "pytest.xml"
LOCK = RESULTS / ".lock"
PROVENANCE = Path("tests/fixtures/devagent_records/written/Issue-6/provenance.json")
LATEST_PIN = Path("tests/devagent-latest.pin")
STABLE_TEXT = STABLE.as_posix()
HARNESS = Path("tests") / "page_script"
FORWARDED = tuple(getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name))
REPLACE_TRIES = 6  # a replace can meet a reader's open handle on Windows
USAGE = (
    "usage: python tools/suite_results.py  (no arguments: it runs the whole suite"
    " and writes out/test-results/pytest.xml)"
)


class Done(Exception):
    """End the run with this exit code, having printed its line."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def say(message, err=False):
    print(f"suite_results: {message}", file=sys.stderr if err else sys.stdout, flush=True)


def git_toplevel(git, folder):
    """The top level of the git work tree holding `folder`, or None."""
    got = subprocess.run(
        [git, "-C", str(folder), "rev-parse", "--show-toplevel"],
        capture_output=True, text=True, check=False,
    )
    top = got.stdout.strip()
    return Path(top) if got.returncode == 0 and top else None


def plugin_version(folder):
    """The version in a devagent checkout's .claude-plugin/plugin.json, or None when there is none."""
    try:
        data = json.loads((folder / ".claude-plugin" / "plugin.json").read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return None
    version = data.get("version") if isinstance(data, dict) else None
    return version if isinstance(version, str) else None


def latest_gate():
    """What the second pin's gate lacks (#235): nothing, or the one line saying why."""
    latest = os.environ.get("GANTRY_DEVAGENT_LATEST_DIR", "")
    if not latest:
        return ["GANTRY_DEVAGENT_LATEST_DIR (a devagent checkout at tests/devagent-latest.pin)"]
    version = (ROOT / LATEST_PIN).read_bytes().decode("ascii").rstrip("\n").removeprefix("devagent--v")
    found = plugin_version(ROOT / latest)
    if found is None:
        return ["GANTRY_DEVAGENT_LATEST_DIR is not a devagent checkout"]
    if found != version:
        return [f"GANTRY_DEVAGENT_LATEST_DIR holds devagent {found}, not the pinned {version}"]
    return []


def missing_gates():
    """What a full run needs and this machine lacks, in a fixed order: each
    is a skip gate in the suite, so a run without it is a partial run."""
    missing = []
    if shutil.which("node") is None:
        missing.append("node on PATH")
    pinned = json.loads((ROOT / HARNESS / "package.json").read_text(encoding="utf-8"))["dependencies"]["jsdom"]
    installed = ROOT / HARNESS / "node_modules" / "jsdom" / "package.json"
    found = json.loads(installed.read_text(encoding="utf-8")).get("version") if installed.is_file() else None
    if found != pinned:
        missing.append(f"jsdom {pinned} in {HARNESS.as_posix()}/node_modules (npm ci --prefix {HARNESS.as_posix()})")
    if shutil.which("gantry") is None:
        missing.append("the gantry console script on PATH (activate the venv, or pip install -e .)")
    if os.name != "nt" and shutil.which("bash") is None:
        missing.append("bash on PATH")
    git = shutil.which("git")
    if git is None:
        missing.append("git on PATH")
    else:
        top = git_toplevel(git, ROOT)
        if top is None or not os.path.samefile(top, ROOT):
            missing.append("a git work tree at the repository root")
    checkout = os.environ.get("GANTRY_DEVAGENT_DIR", "")
    if not checkout:
        missing.append("GANTRY_DEVAGENT_DIR (a devagent checkout at tests/devagent.pin)")
    elif git is not None:
        folder = ROOT / checkout  # the suite reads it from the repository root
        want = json.loads((ROOT / PROVENANCE).read_text(encoding="utf-8"))["devagent_commit"]
        top = git_toplevel(git, folder) if folder.is_dir() else None
        if top is None or not os.path.samefile(top, folder):
            missing.append("GANTRY_DEVAGENT_DIR is not the top of a git checkout")
        else:
            got = subprocess.run(
                [git, "-C", str(folder), "rev-parse", "HEAD"],
                capture_output=True, text=True, check=False,
            ).stdout.strip()
            if got != want:
                missing.append(f"GANTRY_DEVAGENT_DIR at {got[:12]}, not the pinned devagent {want[:12]}")
    missing.extend(latest_gate())
    if importlib.util.find_spec("xdist") is None:  # the parallel-run tests skip without it (#240)
        missing.append("pytest-xdist (pip install -e .[dev])")
    return missing


def take_lock():
    """Create the lock or refuse; the caller's try writes it and removes it."""
    try:
        fd = os.open(ROOT / LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            holder = (ROOT / LOCK).read_text(encoding="utf-8").strip() or "unknown"
        except OSError:
            holder = "unknown"
        say(
            f"another run (pid {holder}) holds {LOCK.as_posix()}; one pytest session per checkout"
            " at a time. If that run is gone, and no pytest it started is still running, delete"
            " the file",
            err=True,
        )
        raise Done(6) from None
    return fd


def run_pytest(partial):
    """Run the whole suite; return (pytest's code, whether a signal ended it).

    The handlers go in before pytest starts: a caught signal is reset to its
    default in the child, while an ignored one (as in a shell's background
    job) would stay ignored there, and pytest would never see the forward."""
    stopped, proc = [], None

    def forward(signum, _frame):
        stopped.append(signum)
        if proc is not None:
            try:
                proc.send_signal(signum)
            except (OSError, ValueError):  # ValueError: Windows sends no SIGINT; the console does
                pass

    previous = {sig: signal.signal(sig, forward) for sig in FORWARDED}
    try:
        proc = subprocess.Popen(
            [sys.executable, "-m", "pytest", "-q", "-rs", "--junitxml", str(partial)],
            cwd=ROOT,
        )
        if stopped:  # a signal came while pytest was starting
            forward(stopped[0], None)
        code = proc.wait()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    return code, bool(stopped)


def publish(partial):
    for attempt in range(REPLACE_TRIES):
        if attempt:
            time.sleep(0.2)
        try:
            os.replace(partial, ROOT / STABLE)
            return
        except PermissionError as exc:
            error = exc.strerror
    say(f"could not replace {STABLE_TEXT}: {error}; it was not written", err=True)
    raise Done(3)


def run():
    if len(sys.argv) > 1:
        print(USAGE, file=sys.stderr)
        raise Done(4)
    if os.environ.get("PYTEST_ADDOPTS"):
        say(
            "PYTEST_ADDOPTS is set; unset it, since the results file is written"
            " only by a whole-suite run",
            err=True,
        )
        raise Done(4)
    missing = missing_gates()
    if missing:
        say(f"not a full run: {', '.join(missing)}; {STABLE_TEXT} was not written", err=True)
        raise Done(5)
    (ROOT / RESULTS).mkdir(parents=True, exist_ok=True)
    fd = take_lock()
    partial = ROOT / RESULTS / f"pytest.xml.{os.getpid()}.partial"
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as lock:
            lock.write(f"{os.getpid()}\n")
        for stray in (ROOT / RESULTS).glob("pytest.xml.*.partial"):  # left by a killed run
            stray.unlink(missing_ok=True)
        code, stopped = run_pytest(partial)
        if stopped or code not in (0, 1):
            say(f"pytest exited {code}; {STABLE_TEXT} was not written", err=True)
            raise Done(7)
        if not partial.exists():
            say(f"pytest exited {code} but wrote no results file; {STABLE_TEXT} was not written", err=True)
            raise Done(7)
        publish(partial)
        say(f"wrote {STABLE_TEXT} (pytest exited {code})")
        return code
    finally:
        partial.unlink(missing_ok=True)
        (ROOT / LOCK).unlink(missing_ok=True)


def main():
    try:
        return run()
    except Done as done:
        return done.code
    except KeyboardInterrupt:  # outside pytest's run, where no handler forwards it
        say(f"interrupted; {STABLE_TEXT} was not written", err=True)
        return 7
    except Exception as exc:  # every failure is a not-written code, never a traceback
        say(f"internal error: {type(exc).__name__}: {exc}; {STABLE_TEXT} was not written", err=True)
        return 8


if __name__ == "__main__":
    sys.exit(main())
