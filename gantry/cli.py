"""The gantry command line: `gantry build --config FILE [--site NAME]
[--output-dir DIR]`, `gantry portfolio --config FILE`, `gantry fires
--config FILE`, `gantry refresh --config FILE`, `gantry serve --config FILE`,
`gantry snapshot --project NAME [--project NAME ...] [--machine NAME]
[--timeout SECONDS] [--no-text]` and `gantry machine-serve --address IP
--port PORT --project NAME [--project NAME ...] [--hostname NAME ...]
[--machine NAME] [--no-text]`.

`gantry build` builds every configured site's page, the daily page
(<output_dir>/daily.html, #34), the week view
(<output_dir>/week.html, #38), the lane board when the config names a lane
plan (<output_dir>/lanes.html, #288), the look-back pages of the last weeks when the config has a
`[look_back]` table (<output_dir>/look-back-week-<start>.html, #300), the strategic page
(<output_dir>/strategic.html, #23), the requirements traceability matrix
(<output_dir>/rtm.html and <output_dir>/rtm.csv, #73; a failure there is a
warning, RTM_LINE, and leaves the exit code alone) and the index, plans the week and writes
the plan to <output_dir>/week-plan.json (#61); with
`--site` it builds that one page, no daily page, no week view, no lane board, no strategic page, no index and
no plan, reading that site from devagent's portfolio JSON (#12), its inputs and devagent records (#173), every requirements file,
the portfolio file and every site's results files (#72). Both
print each written file's path, then a `trace <site>:` line for each written
page whose site is in the trace, whose trace report has an entry (#20) or that
has verification evidence (#74);
the full build then prints one `fires:` line, the count of fires and of
sources not fully read (#32, docs/daily-screen.md). `gantry portfolio` checks the
portfolio file the config names, without building (#22); `gantry fires`
checks the fires list, without building (#30). There is no default
config location: `--config` is required, and no command looks for a config
in the environment or the home folder. `gantry snapshot` and `gantry
machine-serve` take no config: they alone find devagent's folder, Claude Code's
and `claude` through the environment.

`--output-dir DIR` (#35) replaces the config's `output_dir` for the run, a
relative DIR resolving against the working directory; a refusal of its value
names the flag. With it, a full build that wrote the index writes `build.json`
(gantry/build.py's completion marker, holding the exit code) as its last file,
without printing its path; `--site` writes no marker. An empty DIR is a usage
error.

`gantry refresh` (#35) runs the refresh job once: under a lock in the
config's `[refresh] dir`, the update commands, the update record, a build of
a new generation in a child process and the swap (gantry/refresh.py,
docs/refresh-and-serve.md). Exit codes:

- 0: the full build wrote the daily page, the week view, the strategic page, the index and
  at least one site page; `--site` wrote its page; `portfolio` found no
  report entry;
- 1: a config error, or devagent's portfolio JSON missing, unreadable, not
  JSON or of another schema major (nothing is written); the full build wrote no site page (the index is still
  written) or cannot write the index or the output folder, daily.html cannot be made or written, the week page
  cannot be rendered or written, lanes.html cannot be made or written,
  live-data.json cannot be written or removed, a
  look-back page cannot be rendered or written or the look-back weeks cannot
  be worked out, the plan file cannot be written, or strategic.html cannot be
  made or written; `--site` names no
  site, a case clash, a site that cannot be built, a render error or a page
  that cannot be written; `portfolio` found an entry (an advisory one
  included), or the config sets no portfolio_file; `fires` read the fires
  list with a report entry, could not read it, or the config sets no
  fires_list (`fires` exits 0 only for status `read`);
- 2: a usage error (argparse's own, or an empty `--output-dir`).

`refresh` exits 0 when the update succeeded, the build exited 0 and its
generation was swapped in, or another run holds the lock (skipped); 1 for
anything else, including a config error or a config with no
`[refresh] dir`; 2 for a usage error.

`gantry serve` (#64) serves the live generation of the config's
`[refresh] dir` on `[serve] address` until interrupted (gantry/serve.py,
docs/refresh-and-serve.md). It exits 0 on Ctrl+C or SIGTERM; 1 for a config
error, an address it may not bind, a config with no `[serve] address` or no
`[refresh] dir`, or an address it cannot listen on; 2 for a usage error.

`gantry snapshot` (#279) prints this machine's live snapshot of the named
projects (gantry/snapshot_writer.py, docs/live-snapshot.md). It exits 0 when
it printed one, parts that could not be read included: the snapshot names
them; 1 when the snapshot could not be written, such as to a pipe whose reader
has ended; 2 for a usage error, a name that is not in devagent's config
included; and 130 on Ctrl+C.

`gantry machine-serve` (#281) answers requests for that snapshot, and for counts
from it for Prometheus (#339), on the one address it is given
(gantry/machine_serve.py, docs/machine-service.md). It exits
0 on Ctrl+C or SIGTERM once it listens; 130 on Ctrl+C before that; 1 for an
address it cannot listen on; 2 for a usage error, an address no server may
listen on and a name that is not in devagent's config included.
"""

import argparse
import os
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import PurePath

from gantry import thieves, warmup
from gantry.build import (
    FIRES_STEP,
    MARKER_FILE,
    RECORDS_MISSING,
    build_all,
    clashes,
    devagent_by_project,
    read_document,
    read_records,
    read_site,
    read_verification,
    render_reason,
    render_site,
    site_list,
    wbs_newer,
    wbs_newer_warnings,
    write_all,
    write_marker,
    write_page,
    why_not_written,
)
from gantry.config import ID_TOKEN_RE, ConfigError, error_reason, hostname_ok, load_config
from gantry.fires_list import entry_age, fires_reference, read_fires_list, still_a_fire
from gantry.http_rules import WHY_MAPPED, WHY_NOT_LITERAL, WHY_UNSPECIFIED, AddressRefused, listen_address
from gantry.planner import CAPACITY_INVALID, INVALID, PLAN_FILE, plan_to_json, write_plan
from gantry.portfolio_file import PORTFOLIO_LABEL, SECTIONS, format_entry, read_portfolio_file, report_entries
from gantry.portfolio_json import PortfolioLoadError
from gantry.render import stamp_html
from gantry.roots import OutsideRoots
from gantry.sites import config_roots, one_line, shown
from gantry.stamp import sample_mode, stamp_text
from gantry.trace import counts_line, load_catalog
from gantry.views import nav
from gantry.views.index import devagent_unplaced

# The snapshot's time limit, in seconds (#279): the least, the most and the default.
TIMEOUT_MIN, TIMEOUT_MAX, TIMEOUT_DEFAULT = 1, 600, 10
MACHINE_NAME = "must be a name of letters, digits, '.', '_' or '-', starting with a letter or digit"
# `gantry machine-serve` (#281): what its flags refuse.
PORT_MIN, PORT_MAX = 1, 65535
ADDRESS_REFUSED = {
    WHY_NOT_LITERAL: "must be an IP address (no host name, no zone, not empty)",
    WHY_UNSPECIFIED: "is the unspecified address; gantry machine-serve never listens on every interface",
    WHY_MAPPED: "is an IPv4-mapped IPv6 address; write the IPv4 address itself",
}
HOSTNAME = "must be a DNS name of letters, digits, '-' and '.', with no port, and not an IP address"
# The full build's last stdout line (#32): how many fires, and how many sources
# were not fully read. It names no fire; docs/daily-screen.md#fires states it.
FIRES_LINE = "fires: {n}; sources not fully read: {m}"
# devagent's shown report entries about a project with no page (#12): counted here, listed on the index.
UNPLACED_LINE = ("gantry: warning: portfolio JSON: {n} devagent report {entries} a project with no page; "
                 "the index lists them")
# A verification step that faulted (#72): the states are not decided; the exit code is unchanged.
VERIFICATION_LINE = "gantry: warning: verification states not decided: {reason}"
# A warm-up step that faulted (#33): the daily page says so too; the exit code is unchanged.
WARM_UP_LINE = "gantry: warning: " + warmup.SAYS[warmup.FAILED]
# #202: issue entries of the portfolio JSON the reader did not carry; never a page or the exit code.
SKIPPED_FACTS_LINE = "gantry: warning: portfolio JSON: {n} issue entries not read; first: {where}: {problem}"
RTM_LINE = "gantry: warning: RTM not built: {reason}"  # #73: rtm.html and rtm.csv; the exit code is unchanged
# An invalid devagent capacity declaration (#39) is not used, its pauses included; {count} is
# "1 violation" or "N violations".
CAPACITY_INVALID_LINE = "gantry: warning: devagent's capacity declaration is invalid ({count}); it is not used"


def _parser():
    parser = argparse.ArgumentParser(
        prog="gantry",
        description="Build planning pages from devagent's portfolio JSON.",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    build = commands.add_parser(
        "build",
        help="build every site's worksite page, the daily page, the week view, the lane board, the strategic page "
             "and the index, or one site's page",
        description="Build every site an installation config names: each site's page to "
        "<output_dir>/sites/<name>.html, then the daily page to <output_dir>/daily.html, then "
        "the week view to <output_dir>/week.html, then "
        "the lane board to <output_dir>/lanes.html when the config names a lane plan, then, with a "
        "[look_back] table, <output_dir>/look-back-week-<start>.html for each week, then "
        "<output_dir>/strategic.html, then <output_dir>/rtm.csv and <output_dir>/rtm.html, then "
        "<output_dir>/index.html, then the week plan to "
        "<output_dir>/week-plan.json. A site that cannot be built is listed on the index and the "
        "strategic page with its reason. With --site, build only that site's page: no daily page, no week view, no "
        "lane board, no strategic page, no index and no plan.",
    )
    _add_config(build)
    build.add_argument(
        "--site",
        metavar="NAME",
        help="build only that site's worksite page, and no daily page, no week view, no lane board, "
             "no strategic page, no index and no plan",
    )
    build.add_argument(
        "--output-dir",
        metavar="DIR",
        help="write into DIR instead of the config's output_dir (relative to the working directory); a full "
        "build then writes build.json, holding its exit code, as its last file",
    )
    portfolio = commands.add_parser(
        "portfolio",
        help="check the portfolio file the config names, without building",
        description="Read the portfolio file an installation config names and print one line per "
        "report entry, grouped by section, then a count. Exit 0 with no entries, 1 otherwise.",
    )
    fires = commands.add_parser(
        "fires",
        help="check the fires list the config names, without building",
        description="Read the fires list an installation config names and print one line per "
        "fire, the counts, one line per report entry and the status. Exit 0 when the status "
        "is read, 1 otherwise.",
    )
    refresh_command = commands.add_parser(
        "refresh",
        help="update the data, build a new generation and swap it in (the scheduled job)",
        description="Run the refresh job once: under a lock in the config's [refresh] dir, run its update "
        "commands, record the update in update.json, build a new generation in a child process and swap "
        "it in through current. Exit 0 when the update succeeded and the build exited 0 and was swapped "
        "in, or when another run holds the lock; 1 otherwise.",
    )
    serve_command = commands.add_parser(
        "serve",
        help="serve the live build on the installation's private network address",
        description="Serve the live generation of the config's [refresh] dir on [serve] address and "
        "[serve] port until interrupted, answering only requests addressed to it. Exit 0 on Ctrl+C or "
        "SIGTERM; 1 for a config error or an address it cannot listen on.",
    )
    snapshot = commands.add_parser(
        "snapshot",
        help="print this machine's Claude sessions and devagent state for the projects you name",
        description="Print one machine's live snapshot as JSON: the sessions `claude agents --json` lists, what "
        "a part of each one's transcript tells, the end of its last message included, and each named project's "
        "devagent checklists, STUCK files and dependencies. It takes no config, finds devagent's folder and "
        "Claude Code's as they do, and changes nothing. The output is private. "
        "Exit 0 with a snapshot, which names each part it could not read; 1 when it could not be written; 2 for a "
        "usage error; 130 on Ctrl+C.",
    )
    _add_snapshot_options(snapshot)
    snapshot.add_argument(
        "--timeout",
        type=_whole_number(TIMEOUT_MIN, TIMEOUT_MAX),
        default=TIMEOUT_DEFAULT,
        metavar="SECONDS",
        help=f"the time limit for the whole run, {TIMEOUT_MIN} to {TIMEOUT_MAX} (default: %(default)s)",
    )
    machine_serve = commands.add_parser(
        "machine-serve",
        help="answer requests for this machine's snapshot, and for counts from it, on one private network address",
        description="Answer GET and HEAD requests for /snapshot.json with what `gantry snapshot` prints, and for "
        "/metrics with counts from it for Prometheus and no text, on one address and only when they are addressed to "
        "it, until interrupted. It takes no config. It has no login: whoever can reach the port can read the "
        "snapshot, which is private, so run it only on a private network that encrypts traffic "
        "(docs/machine-service.md). Exit 0 on Ctrl+C or SIGTERM; 1 for an address it cannot listen on; 2 for "
        "a usage error.",
    )
    machine_serve.add_argument("--address", required=True, type=_address, metavar="IP",
                               help="the one IP address to listen on; never every interface")
    machine_serve.add_argument("--port", required=True, type=_whole_number(PORT_MIN, PORT_MAX), metavar="PORT",
                               help=f"the port, {PORT_MIN} to {PORT_MAX}")
    machine_serve.add_argument("--hostname", action="append", default=[], type=_hostname, metavar="NAME",
                               help="a name that readers use for this machine in place of the address; repeat it for more")
    _add_snapshot_options(machine_serve)
    _add_config(portfolio)
    _add_config(fires)
    _add_config(refresh_command)
    _add_config(serve_command)
    return parser


def _machine(text):
    if not ID_TOKEN_RE.fullmatch(text):
        raise argparse.ArgumentTypeError(MACHINE_NAME)
    return text


def _whole_number(least, most):
    def number(text):
        # Room for a leading zero, and no very long text for int().
        if not (text.isascii() and text.isdigit() and len(text) <= len(str(most)) + 1 and least <= int(text) <= most):
            raise argparse.ArgumentTypeError(f"must be a whole number from {least} to {most}")
        return int(text)

    return number


def _address(text):
    try:
        listen_address(text)
    except AddressRefused as e:
        raise argparse.ArgumentTypeError(ADDRESS_REFUSED[e.why]) from None
    return text


def _hostname(text):
    if not hostname_ok(text):
        raise argparse.ArgumentTypeError(HOSTNAME)
    return text


def _add_snapshot_options(command):
    """What limits a snapshot, and the name it carries."""
    command.add_argument(
        "--project",
        required=True,
        action="append",
        metavar="NAME",
        help="a project in devagent's config; repeat it for more. Of any other project it gives a session's state, "
        "the name and issue number in a recorded dependency, and what docs/live-snapshot.md states under Limits",
    )
    command.add_argument(
        "--machine",
        type=_machine,
        metavar="NAME",
        help="this machine's name in the reader's [machine.<name>] table (default: the host name up to its first dot)",
    )
    command.add_argument(
        "--no-text",
        action="store_true",
        help="leave out what sessions said; names, what a session waits for and STUCK texts stay",
    )


def _add_config(command):
    command.add_argument(
        "--config",
        required=True,
        metavar="FILE",
        help="the installation config (a TOML file); there is no default",
    )


def _utf8_streams():
    # The same bytes on every host: UTF-8, LF. A caller's StringIO has no
    # reconfigure and is left alone.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")


def _build_site(config, roots, sites, name, flag, projects, document):
    def fail(message):
        print(f"gantry: error: --site {shown(name)}: {_flagged(one_line(message), flag)}", file=sys.stderr)
        return 1

    site = next((s for s in sites if s.name == name), None)
    if site is None:
        return fail(f"no such site in {config.devagent_config}")
    # The full build's rule for a WBS.md modified after the document (#205), with stamp_text's
    # sample-mode default.
    newer = wbs_newer(config, roots, [site], document.generated_at)
    # The full build's read: its case-clash rule, and a fault stops only this site.
    inputs, problem = read_site(site, config, clashes(sites).get(site.name), roots=roots,
                                project=projects.get(site.name), newer=site.name in newer)
    if problem is not None:
        return fail(f"cannot build: {problem}")
    # The trace reads every requirements file and the portfolio file (#20); the verification step
    # reads every keyed site's results files next to it (#72).
    catalog = load_catalog(roots, config, sites)
    # Every keyed site's results files, by the full build's own step and site list, so the states
    # match (#72); this page draws its site's part of them (#74).
    verification, verification_error = read_verification(roots, config, sites, catalog)
    if verification_error is not None:
        print(VERIFICATION_LINE.format(reason=verification_error), file=sys.stderr)
    # This site's devagent records (#173), by the full build's own read, so the
    # phase rows match.
    # It draws rows only and collects no fires, so it lists no STUCK marker (#202).
    records = read_records(roots, [site], stuck_listed={}, stuck_newer_than=None)
    records = records.get(site.name, RECORDS_MISSING)
    try:
        stamp = stamp_html(stamp_text(config, generated_at=document.generated_at, roots=roots),
                           sample=sample_mode(config, roots=roots), from_top=False)
        text, m = render_site(site.name, inputs, config, stamp, catalog=catalog, records=records,
                              devagent=devagent_by_project(document, roots).get(site.name, []),
                              verification=verification)
    except Exception as e:
        # One line, naming no configured root by its path.
        return fail(render_reason(e, roots))
    folder = config.output_dir / "sites"
    page = folder / f"{site.name}.html"
    page_text = nav.place(text, (), None)  # no bar: this build writes no view to link (#292)
    try:
        write_page(roots, folder, site.name, page_text)
    except (OSError, OutsideRoots) as e:
        # A refusal's own text names output_dir.
        return fail(f"cannot write {page}: {error_reason(e)}")
    print(page)
    line = counts_line(site.name, m["trace"], m["verification"])
    if line is not None:
        print(line)
    _warn(wbs_newer_warnings([site], newer))
    return 0


def _warn(warnings):
    # The site list's, the trace's and the portfolio JSON's warnings; the trace reads the files it names (#20).
    for warning in warnings:
        print(f"gantry: warning: {one_line(warning.message)}", file=sys.stderr)


def _write_plan(result, text):
    """Write the plan file: (its path, or None when not written; why it
    could not be written, or None).

    Not attempted when write_all wrote nothing (the output folder could not
    be made: that one error stands). An index that failed on its own still
    gets the plan written, so an older plan never stands in for this one.
    """
    if result.wrote_nothing:
        return None, None
    path = result.config.output_dir / PLAN_FILE
    try:
        write_plan(result.plan, result.config.output_dir, roots=result.roots, text=text)
    except (OSError, OutsideRoots) as e:
        return None, why_not_written(e, result.roots)
    return path, None


# How a refusal names output_dir, and how it names the flag that replaced it (#35).
FLAG_TEXTS = (
    ("key 'output_dir'", "--output-dir"),
    ("output_dir is outside the configured roots", "--output-dir is outside the configured roots"),
    ("output_dir is not a folder", "--output-dir is not a folder"),
)


def _flagged(text, flag):
    """With --output-dir, a refusal of the flag's value (containment, a write
    outside the roots, a file where the folder goes) names the flag, not the
    key it replaced (#35). Only errors raised after the flag replaced
    output_dir pass through here."""
    if not flag:
        return text
    for key_text, flag_text in FLAG_TEXTS:
        text = text.replace(key_text, flag_text)
    return text


def _config_error(e, flag):
    # A PortfolioLoadError's text quotes the document's own keys: one line (#12).
    print(f"gantry: error: {_flagged(one_line(str(e)), flag)}", file=sys.stderr)


def _build_all(config, *, marker=False):
    """The full build. With `marker` (--output-dir), a build that wrote the
    index writes build.json last, holding the exit code (#35)."""
    try:
        result = build_all(config)
    except (ConfigError, PortfolioLoadError) as e:
        # Nothing is written, build.json included: a document that cannot be read builds nothing (#12).
        _config_error(e, marker)
        return 1
    _warn(result.warnings)
    skipped = result.document.issue_facts_skipped
    if skipped:
        _, _, where, problem = skipped[0]
        print(SKIPPED_FACTS_LINE.format(n=len(skipped), where=where, problem=problem), file=sys.stderr)
    # The plan's text is made here, before any view is rendered from the result.
    plan_text = plan_to_json(result.plan)
    result, written, index_error = write_all(result)
    index = config.output_dir / "index.html"
    plan_path, plan_error = _write_plan(result, plan_text)
    for path in written:
        print(path)
    if plan_path is not None:
        print(plan_path)
    # Then each written page's trace line, in config order (#20).
    for s in result.summaries:
        if s.trace_line is not None and config.output_dir / "sites" / f"{s.name}.html" in written:
            print(s.trace_line)
    # Last, the fires line (#32): counts only, whether or not anything was written.
    print(FIRES_LINE.format(n=len(result.fires.fires), m=result.fires.not_fully_read))
    # A source that could not be read at all is named here: the line's counts alone cannot tell it from a
    # healthy build with no fires list (#32).
    for s in result.fires.sources:
        if s.site is None and s.status == "not_read":
            what = "fires not collected" if s.source == FIRES_STEP else f"fires source {s.source} is not read"
            print(f"gantry: warning: {what}: {one_line(s.reason)}", file=sys.stderr)
    if result.verification_error is not None:
        print(VERIFICATION_LINE.format(reason=result.verification_error), file=sys.stderr)
    if result.warm_up.status == warmup.FAILED:
        print(WARM_UP_LINE.format(reason=result.warm_up.reason), file=sys.stderr)
    for s in result.summaries:
        if s.status != "built":
            print(f"gantry: warning: site {shown(s.name)} is not built: {_flagged(one_line(s.reason), marker)}",
                  file=sys.stderr)
    if result.rtm_error is not None:
        print(RTM_LINE.format(reason=_flagged(result.rtm_error, marker)), file=sys.stderr)
    unplaced = len(devagent_unplaced(result))
    if unplaced:
        print(UNPLACED_LINE.format(n=unplaced, entries="entry names" if unplaced == 1 else "entries name"),
              file=sys.stderr)
    for name, kind in result.thieves_failed.items():
        # One site's thieves that could not be derived read "no data" on its panel; the exit code is unchanged (#29).
        print(f"gantry: warning: site {shown(name)}: {thieves.THIEVES_FAILED.format(type=kind)}", file=sys.stderr)
    if result.plan.capacity["declaration"] == INVALID:
        count = sum(1 for entry in result.plan.report if entry["kind"] == CAPACITY_INVALID)
        print(CAPACITY_INVALID_LINE.format(count="1 violation" if count == 1 else f"{count} violations"),
              file=sys.stderr)
    # Each of these makes the exit code 1. A view's is "cannot render" or "cannot write", and the index then has no
    # link to it, but for the daily page: its fallback page is written and linked after a render fault (#34).
    # Without the strategic page it has no headline or shares either (#23). A look-back line is a page
    # that could not be drawn or written, or the weeks not worked out (#300).
    plan_line = None if plan_error is None else f"cannot write {PLAN_FILE}: {plan_error}"
    errors = [error for error in (result.daily_error, result.week_error, result.lanes_error, result.live_data_error,
                                  *result.look_back_errors, plan_line, result.strategic_error) if error is not None]
    for error in errors:
        print(f"gantry: error: {_flagged(error, marker)}", file=sys.stderr)
    if index_error is not None:
        # The index, or the output folder itself, cannot be written: no marker.
        print(f"gantry: error: cannot write {index}: {_flagged(index_error, marker)}", file=sys.stderr)
        return 1
    if not result.pages:
        print("gantry: error: no site page was written", file=sys.stderr)
        code = 1
    else:
        code = 1 if errors else 0
    if marker:
        # The last write: after the plan file, never printed (the fires line stays last on stdout).
        try:
            write_marker(result.roots, config.output_dir, code)
        except (OSError, OutsideRoots) as e:
            why = _flagged(why_not_written(e, result.roots), marker)
            print(f"gantry: error: cannot write {MARKER_FILE}: {why}", file=sys.stderr)
            return 1
    return code


def _build(args):
    _utf8_streams()
    flag = args.output_dir is not None
    if flag and not args.output_dir.strip():
        print("gantry: error: --output-dir is empty", file=sys.stderr)
        return 2
    try:
        config = load_config(args.config)
    except ConfigError as e:
        # The config file's own faults keep their key's name, flag or not.
        _config_error(e, False)
        return 1
    if flag:
        # Replaced once: roots, sample mode, the stamp, writes and messages all read config.output_dir.
        config = replace(config, output_dir=PurePath(os.path.abspath(args.output_dir)))
    if args.site is None:
        return _build_all(config, marker=flag)
    try:
        roots = config_roots(config)
        sites, warnings = site_list(config, roots)
        # The document's own warnings name projects not in devagent's config: never this site (#12).
        document, sites, projects, _ = read_document(config, sites, roots)
    except (ConfigError, PortfolioLoadError) as e:
        _config_error(e, flag)
        return 1
    _warn(warnings)
    return _build_site(config, roots, sites, args.site, flag, projects, document)


# This command reads no site's leaves, so it cannot find the milestone leaf; the full
# build reads every site and runs report_entries with each site's issue:
# values, and the strategic page lists the result (#23, docs/portfolio-file.md).
MILESTONE_NOTE = ("note: the milestone leaf is not checked here (this command reads no site's leaves); a full gantry build "
                  "checks it and lists the result on the strategic page")


def _load_for_check(args):
    """(config, roots, site names) for a command that checks one file; None
    after printing the config error."""
    _utf8_streams()
    try:
        config = load_config(args.config)
        roots = config_roots(config, purpose="check")  # it writes nothing
        sites, _ = site_list(config, roots)  # the site list's own warnings belong to the build
    except ConfigError as e:
        print(f"gantry: error: {e}", file=sys.stderr)
        return None
    return config, roots, [s.name for s in sites]


def _portfolio(args):
    loaded = _load_for_check(args)
    if loaded is None:
        return 1
    config, roots, site_names = loaded
    if config.portfolio_file is None:
        print(f"gantry: error: {config.path}: portfolio_file is not set; add portfolio_file = \"<path>\" "
              "to check a portfolio file (docs/portfolio-file.md)", file=sys.stderr)
        return 1
    portfolio = read_portfolio_file(roots, config.portfolio_file, br_namespace=config.requirements.br_namespace)
    # It reads no site's leaves, so no issues_by_site: the milestone leaf is not checked.
    entries = report_entries(portfolio, site_names)
    for section in (None, *SECTIONS):
        group = [e for e in entries if e.section == section]
        if group:
            print(section if section is not None else PORTFOLIO_LABEL)
            for e in group:
                print("  " + format_entry(e))
    if portfolio.milestone is not None:
        print(MILESTONE_NOTE)
    print(f"{len(entries)} {'entry' if len(entries) == 1 else 'entries'}")
    return 0 if not entries else 1


def _fire_line(entry, reference, check_days):
    """`line N: SITE, WHEN, AGE[, still a fire?][, unreadable]`; the reason is never printed."""
    if entry.site is None:
        site = "no site"
    else:
        site = "@" + shown(entry.site) + ("" if entry.site_known else " (not a site)")
    age = entry_age(entry, reference)
    if entry.date is None:
        when, shown_age = "no date", "age unknown"
    elif entry.time is None:
        when, shown_age = entry.date.isoformat(), f"{age.days}d"
    else:
        when = f"{entry.date.isoformat()} {entry.time.strftime('%H:%M')}"
        shown_age = f"{age.days}d {age.seconds // 3600}h"
    parts = [f"line {entry.line}: {site}", when, shown_age]
    if still_a_fire(entry, reference, check_days):
        parts.append("still a fire?")
    if entry.state == "unreadable":
        parts.append("unreadable")
    return ", ".join(parts)


def _fires(args):
    loaded = _load_for_check(args)
    if loaded is None:
        return 1
    config, roots, site_names = loaded
    # fires_reference is the rule the full build uses too (#32): as_of at
    # 00:00 when the config sets it, else now.
    reference = fires_reference(config, datetime.now())
    result = read_fires_list(roots, config.fires_list, site_names, reference)
    if result.status == "not_configured":
        print(f"gantry: error: {config.path}: fires_list is not set; add fires_list = \"<path>\" "
              "to check a fires list (docs/fires-list.md)", file=sys.stderr)
    if result.status in ("read", "read_with_problems"):
        fires = [e for e in result.entries if not e.ended]
        for entry in fires:
            print(_fire_line(entry, reference, config.fires_check_days))
        print(f"fires: {len(fires)}, ended: {len(result.entries) - len(fires)}")
        print(f"skipped_empty: {result.skipped_empty}, skipped_in_fences: {result.skipped_in_fences}")
    for e in result.report:
        print(("" if e.line is None else f"line {e.line}: ") + f"{e.kind}: {e.message}")
    print(f"status: {result.status}")
    return 0 if result.status == "read" else 1


def _refresh(args):
    # Imported here: refresh's subprocess, signal and secrets would otherwise
    # load on every command, the build child each refresh starts included.
    from gantry.refresh import refresh

    _utf8_streams()
    try:
        config = load_config(args.config)
    except ConfigError as e:
        _config_error(e, False)
        return 1
    return refresh(config)


def _serve(args):
    # Imported here: the server, and the refresh module it reads `current` through,
    # would otherwise load on every command.
    from gantry.serve import run

    _utf8_streams()
    try:
        config = load_config(args.config)
    except ConfigError as e:
        _config_error(e, False)
        return 1
    return run(config)


def _drop(stream):
    """Close a stream that cannot be written: Python would try again at exit, and end with a code of its own."""
    try:
        stream.close()
    except OSError:
        pass


def _snapshot_line(text):
    """One line about the snapshot, on standard error when somebody reads it."""
    if sys.stderr is None:
        return
    try:
        print(f"gantry: {text}", file=sys.stderr, flush=True)
    except OSError:
        _drop(sys.stderr)


def _write_snapshot(data):
    if sys.stdout is None:
        raise OSError("standard output is closed")
    if hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
    else:  # a caller's StringIO
        sys.stdout.write(data.decode("ascii"))


def _machine_name(args):
    import socket  # here, as only the two commands that take a snapshot need it

    machine = args.machine or socket.gethostname().split(".", 1)[0]
    if not ID_TOKEN_RE.fullmatch(machine):
        _parser().error(f"this host's name cannot be used, so --machine is needed: it {MACHINE_NAME}")
    return machine


def _unknown_project(e):
    _parser().error(f"argument --project: no project named {shown(e.name)} in devagent's config")


def _machine_serve(args):
    # Imported here: the server, and what starts claude and finds devagent's folder and
    # Claude Code's, would otherwise load on every command.
    from gantry import machine_serve
    from gantry.devagent_state import UnknownProject, read_state
    from gantry.snapshot_writer import take_snapshot

    _utf8_streams()
    machine, environ = _machine_name(args), os.environ
    try:
        read_state(args.project, environ)  # a wrong name is told at the start, not to each reader
    except UnknownProject as e:
        _unknown_project(e)

    def take(stop):
        return take_snapshot(args.project, machine=machine, environ=environ, seconds=TIMEOUT_DEFAULT,
                             text=not args.no_text, stop=stop)

    return machine_serve.run(args.address, args.port, hostnames=args.hostname, take=take)


def _snapshot(args):
    # Imported here, as in _machine_serve.
    from gantry.devagent_state import UnknownProject
    from gantry.live_snapshot import MAX_BYTES
    from gantry.snapshot_writer import take_snapshot, to_json

    _utf8_streams()
    machine = _machine_name(args)
    try:
        snapshot = take_snapshot(args.project, machine=machine, environ=os.environ, seconds=args.timeout,
                                 text=not args.no_text)
    except UnknownProject as e:
        _unknown_project(e)
    data = to_json(snapshot)
    if len(data) > MAX_BYTES:
        _snapshot_line(f"warning: the snapshot is larger than {MAX_BYTES} bytes, and its reader will refuse it: "
                       "name fewer projects")
    try:
        _write_snapshot(data)
    except OSError as e:
        if sys.stdout is not None:
            _drop(sys.stdout)
        _snapshot_line(f"error: the snapshot was not written: {one_line(error_reason(e))}")
        return 1
    return 0


def main(argv=None):
    args = _parser().parse_args(argv)
    if args.command in ("snapshot", "machine-serve"):
        try:
            return _snapshot(args) if args.command == "snapshot" else _machine_serve(args)
        except KeyboardInterrupt:  # claude is stopped by now, or the service does not listen yet
            return 130
    if args.command == "portfolio":
        return _portfolio(args)
    if args.command == "fires":
        return _fires(args)
    if args.command == "refresh":
        return _refresh(args)
    if args.command == "serve":
        return _serve(args)
    return _build(args)
