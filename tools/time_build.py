"""Time a full build_all and its devagent records read, counts and times only (#171).

    python3 tools/time_build.py --config FILE [--tree DIR] [--runs N] [--profile]

Loads the installation config once, then calls build_all `1 + N` times in one
process (N defaults to 5): the first run is the cold one, the rest warm. The
cold run is first in its process only, and disk-cold only when nothing has read
the planning directories since the machine started. Each run is timed with
time.perf_counter, and a wrapper on gantry.build's read_records gives the
seconds spent in the records read. build_all writes nothing, so the tool needs
no output folder.

--tree DIR is the gantry checkout to time (default: this script's own
repository). It goes first on sys.path before gantry is imported, so one copy
of this file times two trees: the instrument stays the same at both ends of a
before/after. A DIR with no gantry package, or a gantry imported from
elsewhere, is refused.

--profile adds one more run under cProfile and prints a `span` row for each
function in SPANS and an `est_s` line. A span is matched by the base name of
its file and its function name. `listing_lstat` counts the `lstat` calls made
by list_confined itself, roots-level calls (os.path.realpath's own are not
among them). `est_s` scales profiled seconds to the warm median: estimates for
the plan's gate rules, not measurements. It reads `none` when the profiled
run spent no measurable time in the records read.

Stdout is built from the words in WORDS and from numbers only, written as
UTF-8 with LF line ends: it names no site, folder or path, so it can be pasted
into public text. Exit 0 measured; 2 a usage error (argparse's own text), or a
config, tree or build failure, with one stderr line `time_build: <exception
type name>` and never the message, which can hold a path.
"""

import argparse
import cProfile
import os
import pstats
import statistics
import sys
import time
from pathlib import Path, PurePath

ROOT = Path(__file__).resolve().parents[1]
FORMAT = 1  # the first line's number; a change to the lines below bumps it
RUNS = 5

# (span word, module base name, function name, what is read). "cum" reads the
# function's calls and cumulative seconds; "lstat_own" reads the lstat calls
# that function makes and their own seconds.
SPANS = (
    ("records_read", "build", "read_records", "cum"),
    ("listing", "roots", "list_confined", "cum"),
    ("listing_lstat", "roots", "list_confined", "lstat_own"),
    ("check", "roots", "_check", "cum"),
    ("walk", "roots", "_refuse_links", "cum"),
    ("open", "roots", "open_confined", "cum"),
    ("plan_parse", "devagent_records", "read_plan", "cum"),
    ("checklist_parse", "devagent_records", "read_checklist", "cum"),
    ("stuck_parse", "devagent_records", "read_stuck", "cum"),
)

COUNTS = ("sites", "planning_dirs", "resolved_as_written", "not_read", "folders", "linked", "stuck", "checklists",
          "plans_present", "plans_listed")

# Every word stdout may hold. A test checks each printed word is here.
WORDS = frozenset({
    "time_build", "python", "posix", "nt", "other", "runs", "cold", "warm", "cold_s", "records_s", "warm_s",
    "warm_records_s", "median_s", "min_s", "max_s", "counts", "profile_s", "span", "calls", "cum_s", "own_s",
    "est_s", "plans", "none", *COUNTS, *(name for name, *_ in SPANS),
})

# The clock every time is read from; a test replaces it.
clock = time.perf_counter


class NoPackage(Exception):
    """--tree holds no gantry package."""


class TreeMismatch(Exception):
    """gantry was imported from somewhere other than --tree."""


def _parser():
    parser = argparse.ArgumentParser(prog="time_build", description="Time a full build_all, counts and times only.")
    parser.add_argument("--config", required=True, help="the installation config")
    parser.add_argument("--tree", default=None, help="the gantry checkout to time (default: this script's own)")
    parser.add_argument("--runs", type=int, default=RUNS, help="warm runs after the cold one (default: 5)")
    parser.add_argument("--profile", action="store_true", help="one more run under cProfile; print the spans")
    return parser


def _import_tree(tree):
    """The gantry.build and gantry.config modules of `tree`, put first on sys.path."""
    tree = Path(tree).resolve()
    if not (tree / "gantry" / "__init__.py").is_file():
        raise NoPackage()
    if "gantry" not in sys.modules:
        if str(tree) in sys.path:
            sys.path.remove(str(tree))
        sys.path.insert(0, str(tree))
    import gantry
    import gantry.build
    import gantry.config

    package = Path(gantry.__file__).resolve().parent
    if package != tree / "gantry":
        raise TreeMismatch()
    return gantry.build, gantry.config


def resolved_as_written(text, resolved) -> bool:
    """Whether path `text`, made absolute, has no `..` part and equals `resolved` under normcase.

    A copy of gantry.roots._resolved_as_written, kept here so a --tree checkout that predates it
    is counted by the same rule; tests/test_roots_cost.py checks that the two agree."""
    written = PurePath(text if os.path.isabs(text) else os.path.join(os.getcwd(), text))
    return ".." not in written.parts and os.path.normcase(str(written)) == os.path.normcase(os.fspath(resolved))


def _resolved_count(result, planning_dirs) -> int:
    from gantry.roots import resolve_confined

    count = 0
    for planning_dir in planning_dirs:
        try:
            resolved = resolve_confined(result.roots, planning_dir, key="devdoc_dir")
        except Exception:
            continue
        count += resolved_as_written(os.fspath(planning_dir), resolved)
    return count


def counts(result) -> dict:
    """The input's shape: the COUNTS figures of one build's result."""
    planning_dirs = [site.planning_dir for site in result.sites if site.planning_dir is not None]
    found = dict.fromkeys(COUNTS, 0)
    found["sites"] = len(result.sites)
    found["planning_dirs"] = len(planning_dirs)
    found["resolved_as_written"] = _resolved_count(result, planning_dirs)
    for site_records in result.records.values():
        found["not_read"] += site_records.status == "not_read"
        found["folders"] += len(site_records.issues)
        found["linked"] += len(site_records.skipped)
        for issue in site_records.issues.values():
            found["stuck"] += issue.stuck.status == "present"
            found["checklists"] += issue.checklist.status == "present"
            found["plans_present"] += issue.plan.status == "present"
            found["plans_listed"] += issue.plan.status == "listed"
    return found


def _timed_runs(build, config, total):
    """[(run seconds, records-read seconds)] for `total` build_all calls, and the last result."""
    spent = []
    original = build.read_records

    def timed_read(*args, **kwargs):
        start = clock()
        try:
            return original(*args, **kwargs)
        finally:
            spent.append(clock() - start)

    runs, result = [], None
    build.read_records = timed_read
    try:
        for _ in range(total):
            before = len(spent)
            start = clock()
            result = build.build_all(config)
            elapsed = clock() - start
            runs.append((elapsed, sum(spent[before:])))
    finally:
        build.read_records = original
    return runs, result


def _key_matches(key, module, function) -> bool:
    filename, _, name = key
    return name == function and PurePath(filename).stem == module


def spans(stats) -> dict:
    """{span word: (calls, seconds)} from a pstats.Stats; (0, 0.0) for a function not called."""
    table = stats.stats
    found = {}
    for word, module, function, kind in SPANS:
        calls, seconds = 0, 0.0
        for key, (_, nc, tt, ct, callers) in table.items():
            if kind == "cum":
                if _key_matches(key, module, function):
                    calls, seconds = calls + nc, seconds + ct
            elif key[0] == "~" and key[2].endswith("lstat>"):
                for caller, value in callers.items():
                    if _key_matches(caller, module, function):
                        calls, seconds = calls + value[1], seconds + value[2]
        found[word] = (calls, seconds)
    return found


def estimates(median_records, found, present) -> dict | None:
    """{est word: seconds} scaled to the warm median's records read; None without a profiled records read."""
    calls, cum = found["records_read"]
    if calls == 0 or cum <= 0:
        return None
    r = median_records / cum
    opens, open_cum = found["open"]
    plan_open = open_cum * present / opens if opens else 0.0
    return {"plans": r * (found["plan_parse"][1] + plan_open), "listing_lstat": r * found["listing_lstat"][1],
            "walk": r * found["walk"][1]}


def _n(x) -> str:
    return f"{x:.2f}"


def report(runs, found_counts, profile=None) -> list[str]:
    """The stdout lines. `profile` is (profiled seconds, spans) or None."""
    cold, warm = runs[0], runs[1:]
    warm_s = [elapsed for elapsed, _ in warm]
    warm_records = [records for _, records in warm]
    system = os.name if os.name in ("posix", "nt") else "other"
    lines = [
        f"time_build {FORMAT}",
        f"python: {'.'.join(str(n) for n in sys.version_info[:3])} {system}",
        f"runs: cold 1 warm {len(warm)}",
        f"cold_s: {_n(cold[0])} records_s {_n(cold[1])}",
    ]
    if warm:
        median, median_records = statistics.median(warm_s), statistics.median(warm_records)
        lines += [
            "warm_s: " + " ".join(_n(x) for x in warm_s),
            "warm_records_s: " + " ".join(_n(x) for x in warm_records),
            f"median_s: {_n(median)} records_s {_n(median_records)} min_s {_n(min(warm_s))} max_s {_n(max(warm_s))}",
        ]
    else:
        median_records = cold[1]
    lines.append("counts: " + " ".join(f"{name} {found_counts[name]}" for name in COUNTS))
    if profile is not None:
        seconds, found = profile
        lines.append(f"profile_s: {_n(seconds)}")
        for word, _, _, kind in SPANS:
            calls, spent = found[word]
            lines.append(f"span {word}: calls {calls} {'own_s' if kind == 'lstat_own' else 'cum_s'} {_n(spent)}")
        est = estimates(median_records, found, found_counts["plans_present"])
        lines.append("est_s: none" if est is None else "est_s: " + " ".join(f"{k} {_n(v)}" for k, v in est.items()))
    return lines


def _profiled(build, config):
    profiler = cProfile.Profile()
    start = clock()
    profiler.enable()
    try:
        build.build_all(config)
    finally:
        profiler.disable()
    seconds = clock() - start
    return seconds, spans(pstats.Stats(profiler))


def main(argv=None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.runs < 0:
        parser.error("--runs must be 0 or more")
    try:
        build, config_module = _import_tree(args.tree if args.tree is not None else ROOT)
        config = config_module.load_config(args.config)
        runs, result = _timed_runs(build, config, 1 + args.runs)
        profile = _profiled(build, config) if args.profile else None
        lines = report(runs, counts(result), profile)
    except Exception as e:
        sys.stderr.write(f"time_build: {type(e).__name__}\n")
        return 2
    sys.stdout.write("".join(line + "\n" for line in lines))
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
