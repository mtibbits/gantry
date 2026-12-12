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
`node`, the page-script harness's node_modules, `git`, or a devagent
checkout at the commit the fixtures were made from (GANTRY_DEVAGENT_DIR) is
missing. One run per checkout at a time: out/test-results/.lock holds it.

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
STABLE_TEXT = STABLE.as_posix()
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


def missing_gates():
    """What a full run needs and this machine lacks, in a fixed order."""
    missing = []
    if shutil.which("node") is None:
        missing.append("node on PATH")
    if not (ROOT / "tests" / "page_script" / "node_modules").is_dir():
        missing.append("tests/page_script/node_modules (npm ci --prefix tests/page_script)")
    git = shutil.which("git")
    if git is None:
        missing.append("git on PATH")
    checkout = os.environ.get("GANTRY_DEVAGENT_DIR", "")
    if not checkout:
        missing.append("GANTRY_DEVAGENT_DIR (a devagent checkout at tests/devagent.pin)")
    elif git is not None:
        want = json.loads((ROOT / PROVENANCE).read_text(encoding="utf-8"))["devagent_commit"]
        got = subprocess.run(
            [git, "-C", checkout, "rev-parse", "HEAD"],
            capture_output=True, text=True, check=False,
        )
        if got.returncode != 0:
            missing.append("GANTRY_DEVAGENT_DIR is not a git checkout")
        elif got.stdout.strip() != want:
            missing.append(
                f"GANTRY_DEVAGENT_DIR at {got.stdout.strip()[:12]}, not the pinned devagent {want[:12]}"
            )
    return missing


def take_lock():
    try:
        fd = os.open(ROOT / LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        say(
            f"another run holds {LOCK.as_posix()}; one pytest session per checkout at a time",
            err=True,
        )
        raise Done(6) from None
    with os.fdopen(fd, "w", encoding="utf-8") as lock:
        lock.write(f"{os.getpid()}\n")


def run_pytest(partial):
    """Run the whole suite; return (pytest's code, whether a signal ended it).

    The handlers go in before pytest starts: a caught signal is reset to its
    default in the child, while an ignored one (as in a shell's background
    job) would stay ignored there, and pytest would never see the forward."""
    stopped, children = [], []

    def forward(signum, _frame):
        stopped.append(signum)
        for child in children:
            try:
                child.send_signal(signum)
            except OSError:
                pass

    previous = {sig: signal.signal(sig, forward) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        children.append(subprocess.Popen(
            [sys.executable, "-m", "pytest", "-q", "-rs", "--junitxml", str(partial)],
            cwd=ROOT,
        ))
        if stopped:  # a signal came while pytest was starting
            children[0].send_signal(stopped[0])
        code = children[0].wait()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    return code, bool(stopped)


def publish(partial, code):
    for attempt in range(6):
        try:
            os.replace(partial, ROOT / STABLE)
            return
        except PermissionError as exc:
            if attempt == 5:
                partial.unlink(missing_ok=True)
                say(f"could not replace {STABLE_TEXT}: {exc.strerror}; it was not written", err=True)
                raise Done(3) from None
            time.sleep(0.2)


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
    take_lock()
    partial = ROOT / RESULTS / f"pytest.xml.{os.getpid()}.partial"
    try:
        code, stopped = run_pytest(partial)
        if stopped or code not in (0, 1):
            say(f"pytest exited {code}; {STABLE_TEXT} was not written", err=True)
            raise Done(7)
        if not partial.exists():
            say(f"pytest exited {code} but wrote no results file; {STABLE_TEXT} was not written", err=True)
            raise Done(7)
        publish(partial, code)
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
    except Exception as exc:  # every failure is a not-written code, never a traceback
        say(f"internal error: {type(exc).__name__}: {exc}; {STABLE_TEXT} was not written", err=True)
        return 8


if __name__ == "__main__":
    sys.exit(main())
