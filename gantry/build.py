"""The full build: read every site, then render every read site (#11).

Every site's nodes come from devagent's portfolio JSON (#12), read once per
run through gantry.portfolio_json.read_portfolio: no working-tree WBS.md is
opened. match_sites pairs each site of devagent's config with its project in
the document, and lists a site whose project is missing, or whose status
disagrees with Gantry's own site resolution, as out of date.

build_all reads each site in devagent's config order, reads every site's
devagent records once (#173: the pages' phase rows and the fires share
them), traces each site it read and widens the traces to the installation
(#21), then renders each
traced site, each step per site in its own `try`, and returns one
BuildResult that every view reads, with the week plan (#61) made from the
built sites and devagent's capacity declaration (#39, read once from the
devagent config), the portfolio file the trace's catalog read and its report
entries (#23), and each requirement's verification state from every keyed
site's results files, read once beside the catalog (#72). It writes nothing;
write_all renders the daily page
(daily.html, #34), the week view (week.html, #38), the lane board (lanes.html, #288, only with a lane plan), a
look-back page for each of the last weeks when the config has a
[look_back] table (#300), the strategic page (#23), the requirements traceability
matrix (rtm.html and rtm.csv, #73) and the index, then writes the pages and
those views, each with the navigation bar (#292), and the command line
writes the plan file. A site that cannot
be built gets a reason that names its config key or file kind, never an
absolute path. docs/worksite-page.md states the build.

Outside sample mode, a built site whose WBS.md was modified in a later
second than the document's generated_at gets a report line on its page and a
build warning (wbs_newer, #205); the file is stat'ed, never read, and the exit
code is unchanged.

With `gantry build --output-dir`, the command line writes build.json, the
completion marker, last (#35): marker_bytes writes it and marker_exit reads
it back for `gantry refresh`.
"""

import json
import math
import stat
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone

from gantry import actuals, binding, do_list, lane_board, live_data, milestone, strategic, thieves, wbs_history
from gantry.attention import check_h
from gantry.capacity import read_declared_capacity
from gantry.config import Config, error_reason, live_pages_on
from gantry.crosssite import resolve_foreign
from gantry.devagent_records import (
    NOT_READ,
    SiteRecords,
    document_stuck_usable,
    needs_its_file,
    newer_than_document,
    read_site_records,
)
from gantry.fires import FireReport, SourceStatus, collect_fires, fire_reference, naive_reference, source_failed
from gantry.fires_list import FiresList, read_fires_list
from gantry import look_back
from gantry.inputs import Inputs, apply_inputs
from gantry.measured import measured_ratios
from gantry.model import ForeignOutcome, ReportEntry, report_order
from gantry.planner import WeekPlan, plan_week
from gantry.portfolio_file import Portfolio, PortfolioEntry, report_entries
from gantry.portfolio_json import PortfolioInput, read_portfolio
from gantry.render import stamp_html
from gantry.requirements import in_trace_sites
from gantry.roots import OutsideRoots, Roots, mkdir_confined, remove_confined, stat_confined, write_confined
from gantry.sites import (
    EMPTY_DEVDOC_DIR,
    NO_DEVDOC_DIR,
    NO_PLANNING_DIR,
    NO_WBS,
    PLANNING_NOT_A_DIRECTORY,
    WBS_NOT_A_FILE,
    SiteEntry,
    SiteWarning,
    config_roots,
    load_sites,
    shown,
    wbs_path,
)
from gantry.stamp import public_text, sample_mode, stamp_text
from gantry.trace import (
    Catalog,
    SiteTrace,
    build_installation_trace,
    build_site_trace,
    counts_line,
    load_catalog,
    page_trace,
    page_verification,
    sites_not_read,
)
from gantry.verification import Budget, Verification, build_verification, read_results, results_files
from gantry.views import daily, lanes, nav, rtm
from gantry.views import look_back as views_look_back
from gantry.views import strategic as views_strategic
from gantry.views import week, worksite
from gantry.views.index import render_index
from gantry.warmup import FAILED, WarmUp, warm_up

CLASH = "name clashes with {earlier} on a case-insensitive file system"
RENDER_ERROR = "render error: {type}: {message}"
RENDER_ERROR_BARE = "render error: {type}"
WRITE_ERROR = "cannot write sites/{name}.html: {why}"
NOT_A_FOLDER = "{what} is not a folder"
WEEK_WRITE_ERROR = "cannot write week.html: {why}"
WEEK_RENDER_ERROR = "cannot render week.html: {type}: {message}"
WEEK_RENDER_ERROR_BARE = "cannot render week.html: {type}"
# daily.html's, in the same forms (#34). After a render fault the build writes the page's fixed fallback.
DAILY_WRITE_ERROR = "cannot write daily.html: {why}"
DAILY_RENDER_ERROR = "cannot render daily.html: {type}: {message}"
DAILY_RENDER_ERROR_BARE = "cannot render daily.html: {type}"
# A fault in its Do list (#296): the page is drawn all the same, with a list that says it could not be worked out.
DO_LIST_ERROR = "cannot draw the Do list on daily.html: {type}: {message}"
DO_LIST_ERROR_BARE = "cannot draw the Do list on daily.html: {type}"
DAILY_FALLBACK_ERROR = "nor its fallback page: {type}: {message}"
DAILY_FALLBACK_ERROR_BARE = "nor its fallback page: {type}"
# lanes.html's, in the same forms (#288): a fault in reading, deciding or rendering, or a write fault.
LANES_WRITE_ERROR = "cannot write lanes.html: {why}"
LANES_RENDER_ERROR = "cannot render lanes.html: {type}: {message}"
LANES_RENDER_ERROR_BARE = "cannot render lanes.html: {type}"
# The live data file's (#290): it could not be made or written, or an earlier build's could not be removed.
LIVE_DATA_WRITE_ERROR = "cannot write live-data.json: {why}"
LIVE_DATA_REMOVE_ERROR = "cannot remove live-data.json: {why}"
LIVE_DATA_ERROR = "cannot write live-data.json: {type}: {message}"
LIVE_DATA_ERROR_BARE = "cannot write live-data.json: {type}"
# strategic.html's, in the week view's forms (#23): a model or render fault, or a write fault.
STRATEGIC_WRITE_ERROR = "cannot write strategic.html: {why}"
STRATEGIC_RENDER_ERROR = "cannot render strategic.html: {type}: {message}"
STRATEGIC_RENDER_ERROR_BARE = "cannot render strategic.html: {type}"
# render_site's `verification` for a direct render that ran no verification step (#74): its page draws no
# states. Both builds always pass read_verification's value, None ("not decided") included.
NO_STEP = object()
# rtm.html and rtm.csv's (#73): a model or render fault, or a write fault; a warning, never the exit code.
RTM_RENDER_ERROR = "cannot render rtm.html: {type}: {message}"
RTM_RENDER_ERROR_BARE = "cannot render rtm.html: {type}"
RTM_WRITE_ERROR = "cannot write {file}: {why}"
# The index's: the command line puts "cannot write <the index's path>: " before it.
INDEX_WRITE_ERROR = "{why}"
# A look-back page's (#300), in the week view's forms, and the one line when the weeks themselves cannot
# be worked out: a pinned as_of at the calendar's edge, or a day the machine's own zone cannot place.
LOOK_BACK_WRITE_ERROR = "cannot write {file}: {why}"
LOOK_BACK_RENDER_ERROR = "cannot render {file}: {{type}}: {{message}}"
LOOK_BACK_RENDER_ERROR_BARE = "cannot render {file}: {{type}}"
LOOK_BACK_WEEKS_ERROR = "cannot work out the look-back weeks: {type}: {message}"
LOOK_BACK_WEEKS_ERROR_BARE = "cannot work out the look-back weeks: {type}"
# A built site's WBS.md modified after devagent wrote the portfolio JSON (#205): a report line on its
# page and a build warning, outside sample mode; the exit code is unchanged.
WBS_NEWER = ("WBS.md was modified after the portfolio JSON was written: later edits are not on this "
             "page until devagent runs its aggregator again")
WBS_NEWER_WARNING = ("site {name}: WBS.md was modified after the portfolio JSON was written: later "
                     "edits are not on its page until devagent runs its aggregator again")

# A site devagent's config and the portfolio JSON do not agree on (#12): not built, listed with why.
OUT_OF_DATE = "portfolio JSON out of date with devagent's config"
CONFIG_ONLY = f"{OUT_OF_DATE}: this project is not in the document; re-run devagent's aggregator"
DOCUMENT_ONLY = ("{config}: " + OUT_OF_DATE + ": project {name} is in the document and not in {devagent_config}; "
                 "re-run devagent's aggregator")
# Most often the document is only stale (a WBS.md made or deleted since the aggregator ran), so the
# first remedy is a re-run; a relative devdoc_dir or another devagent config is the lasting cause.
DISAGREE = ("portfolio JSON out of date or disagreeing with Gantry: the document says {doc}; Gantry finds {own}; "
            "re-run devagent's aggregator, and if they still disagree, use an absolute devdoc_dir and the same "
            "devagent config for both")
# The document's statuses and Gantry's own, as those lines word them.
DOCUMENT_WORDS = {"read": "WBS.md read", "no_wbs": "no WBS.md", "no_devdoc_dir": "no devdoc_dir",
                  "unreadable": "WBS.md unreadable"}
OWN_WORDS = {"wbs": "a WBS.md", "no_wbs": "no WBS.md", "no_devdoc_dir": "no planning directory",
             "not_file": "a WBS.md that is not a file"}
# Gantry's own status -> the document statuses that agree with it.
AGREES = {"wbs": ("read", "unreadable"), "no_wbs": ("no_wbs",), "no_devdoc_dir": ("no_devdoc_dir",),
          "not_file": ("unreadable",)}
_OWN = {None: "wbs", NO_WBS: "no_wbs", NO_DEVDOC_DIR: "no_devdoc_dir", EMPTY_DEVDOC_DIR: "no_devdoc_dir",
        NO_PLANNING_DIR: "no_devdoc_dir", PLANNING_NOT_A_DIRECTORY: "no_devdoc_dir", WBS_NOT_A_FILE: "not_file"}

# The completion marker (#35): the last file a full build with --output-dir
# writes, holding the build's exit code, so `gantry refresh` can tell a build
# that finished (exit 0, or exit 1 on purpose) from one that crashed.
MARKER_FILE = "build.json"
MARKER_VERSION = 1
# The most digits an integer in a strict JSON document may have: the files
# read here hold exit codes and counts, never a large number.
JSON_MAX_DIGITS = 30


@dataclass(frozen=True)
class SiteSummary:
    """One site's line on the index, in the issue's field order; None where not built."""

    name: str
    status: str  # "built" or "not_built"
    reason: str | None = None
    open_leaves: int | None = None
    finish_day: int | None = None  # the working day the plan ends in, at the default lanes
    finish_date: date | None = None
    unestimated_count: int | None = None
    report_count: int | None = None
    hours: float | None = None  # not on the index; carried for Epic #3
    non_time: dict | None = None
    trace_line: str | None = None  # the build's `trace <site>:` line (#20); None when it prints none


@dataclass(frozen=True)
class BuildResult:
    config: Config
    sites: tuple[SiteEntry, ...]
    warnings: tuple[SiteWarning, ...]
    inputs: dict[str, Inputs]  # every read site; Inputs.data is its SiteData
    pages: dict[str, str]
    summaries: tuple[SiteSummary, ...]
    stamp: str
    roots: Roots  # the run's roots (#59): every read, the stamp and every write
    # {waiting site: its foreign entries' outcomes}, every read site in config order (#68)
    foreign: dict[str, tuple[ForeignOutcome, ...]] = field(default_factory=dict)
    # The portfolio file as the run read it, once (#61); None when portfolio_file is not set.
    portfolio: Portfolio | None = None
    # report_entries over that one read, the milestone leaf included (#23); () without a portfolio file.
    portfolio_entries: tuple[PortfolioEntry, ...] = ()
    # The week plan of this build (#61): every view rendered after build_all
    # gets this one object. A page that fails to write later does not re-plan.
    plan: WeekPlan | None = None
    # Today's slice of that plan, for the daily page (#33), made once in build_all; None on a result not made there.
    warm_up: WarmUp | None = None
    # Set by write_all when the output folder could not be made: nothing was written.
    wrote_nothing: bool = False
    # Set by write_all when the week view (#38) could not be rendered or written:
    # the clause after "gantry: error: ". The index's own list of views then has no link to it.
    week_error: str | None = None
    # What the lane board (#288) is made from, read once at the end of build_all; None without a lane plan, and
    # when the reading failed. lanes_error is then set there, or later by write_all, as week_error is.
    lanes: lane_board.LaneInputs | None = None
    lanes_error: str | None = None
    # Set by write_all when live-data.json (#290) could not be written or removed: the clause after
    # "gantry: error: ", naming no path. Every page is written all the same.
    live_data_error: str | None = None
    # Set by write_all when strategic.html could not be made or written (#23): the clause after
    # "gantry: error: ", naming no path. The index then has no headline or shares, and its own list of
    # views no link to it.
    strategic_error: str | None = None
    # The full build's fires (#32), each read once per run; a --site build makes no
    # BuildResult, and a full build whose fires step failed before reading the list fills none
    # (fires names it).
    # The fires list as the run read it. The daily page shows how many entries its report has, taken from fires.
    fires_list: FiresList | None = None
    # {site: its devagent issue records}, every site with a planning directory, in config order,
    # read once before the pages (#173); the pages' phase rows and the fires share it. No plan is
    # read (#171): a plan here is never `present`, and a caller needing one uses read_issue_records, as
    # the warm-up list (#33) does for the shown day's folders.
    # A STUCK the portfolio JSON documents is `listed` with no value, unless its file was opened for its
    # kind and read (#202, #284): take a listed marker from result.document.issue_facts through
    # devagent_records.document_stuck, as fires.StuckSource does.
    records: dict[str, SiteRecords] = field(default_factory=dict)
    fires: FireReport | None = None
    # {site: its page_model}, every site rendered in this build; write_all keeps it
    # whole, so a page that fails to write keeps its slack on the week view (#170).
    page_models: dict[str, dict] = field(default_factory=dict)
    # Set by write_all (#29): {built site: exception type name} for each site whose time thieves
    # could not be derived; its panel shows five no-data thieves and the build warns.
    thieves_failed: dict[str, str] = field(default_factory=dict)
    # devagent's portfolio JSON as the run read it, once (#12).
    document: PortfolioInput | None = None
    # Each requirement's verification state (#72), from every keyed site's results files read
    # once per run; None with verification_error when the step faulted: "not decided", never
    # "no evidence". The traceability matrix draws it (#73); each worksite page draws its site's
    # part (#74).
    verification: Verification | None = None
    verification_error: str | None = None
    # Whether the run is in sample mode, by the test its stamp was made on (#25): a view leaves the
    # actuals' generation time out then, as the stamp leaves the build's and the document's out, and
    # its stamp ends with the home link (#90).
    sample_mode: bool = False
    # The trace as the full build made it, kept for the traceability matrix (#73): the catalog read
    # once, {site: its installation-wide SiteTrace} exactly as build_installation_trace returned it,
    # and the sites whose leaves could not be counted (config order). None, {} and () on a result
    # not made by build_all.
    catalog: Catalog | None = None
    traces: dict[str, SiteTrace] = field(default_factory=dict)
    sites_not_read: tuple[str, ...] = ()
    # Set by write_all when rtm.html and rtm.csv were not both written (#73): the clause after
    # "RTM not built: ", naming no path. A warning: the exit code never reads it.
    rtm_error: str | None = None
    # For the daily page (#34). The build's one clock read, cut to the whole second.
    built_at: datetime | None = None
    # The refresh job's update record as the run read it; None in sample mode and without [refresh] dir.
    update: "UpdateRead | None" = None  # noqa: F821  gantry.refresh imports this module
    # The sites whose WBS.md is newer than the portfolio JSON (wbs_newer), one with no page too, in config
    # order; None means not checked.
    newer_sites: tuple[str, ...] | None = None
    # Set by write_all when the daily page or its Do list could not be made, or the page not written, as week_error is.
    daily_error: str | None = None
    # Set by write_all (#292): the files of the views this build rendered, in nav.VIEWS's order, which
    # every page's bar links. One that could not be written is still here; write_all's paths leave it out.
    views: tuple[str, ...] = ()
    # The time build_all read the clock at, once (#300): the look-back weeks count back from it when the
    # config pins no as_of. None on a result not made by build_all, which then gets no look-back page.
    now: datetime | None = None
    # Set by write_all (#300): the weeks that have a look-back page, as look_back.WeekSpan, newest first.
    # Before the pages are written it holds the weeks that were drawn, and after, only those written.
    look_backs: tuple = ()
    # Set by write_all once, before the first page is written: the file of the newest finished week that
    # was drawn, which every page's bar links, or None. A page that then fails to be written is still here.
    look_back_newest: str | None = None
    # Set by write_all: the clause after "gantry: error: " for each week that could not be drawn or
    # written, or the one clause when the weeks could not be worked out. Each names no path.
    look_back_errors: tuple[str, ...] = ()


def site_list(config, roots=None):
    """(sites, warnings): the site list's warnings, then the trace's. ConfigError propagates."""
    sites, warnings = load_sites(config, roots)
    return sites, warnings + in_trace_sites(config, sites)[1]


def clashes(sites) -> dict[str, str]:
    """{name: earlier} for each site whose name differs only in case from an earlier site's."""
    first, found = {}, {}
    for site in sites:
        folded = site.name.lower()
        if folded in first:
            found[site.name] = first[folded]
        else:
            first[folded] = site.name
    return found


def render_reason(e: Exception, roots, forms=(RENDER_ERROR, RENDER_ERROR_BARE)) -> str:
    """A render error's one-line reason, naming no root by its path. forms are
    the (with message, bare) templates; the week view passes its own (#38)."""
    message = error_reason(e) if isinstance(e, OSError) else str(e)
    # The labels go in before ascii(), so a Windows path still matches.
    message = ascii(public_text(message, roots))[1:-1]
    with_message, bare = forms
    if not message:
        return bare.format(type=type(e).__name__)
    return with_message.format(type=type(e).__name__, message=message)


def _render_week(result):
    """(the week view's text, None), or (None, the result's week_error) (#38). Any exception is
    caught. (None, None) without a plan: there is no week view then."""
    if result.plan is None:
        return None, None
    try:
        return week.render_week(result.plan, result, result.stamp), None
    except Exception as e:
        return None, render_reason(e, result.roots, (WEEK_RENDER_ERROR, WEEK_RENDER_ERROR_BARE))


def read_build_lanes(result, config, sites, now):
    """The result with the lane board's inputs (#288), or with the lanes_error that says why there are none."""
    try:
        return replace(result, lanes=lane_board.read_lanes(result, config, sites, now))
    except Exception as e:
        return replace(result, lanes_error=_lanes_reason(e, result.roots))


def _lanes_reason(e, roots) -> str:
    return render_reason(e, roots, (LANES_RENDER_ERROR, LANES_RENDER_ERROR_BARE))


def _render_lanes(result):
    """(the lane board's text, None), or (None, the result's lanes_error); (None, None) without a lane plan (#288).
    Its links are to the pages in the result."""
    if result.lanes is None:
        return None, result.lanes_error
    try:
        value = lane_board.lane_value(result.lanes, roots=result.roots, stamp=result.stamp, sample=result.sample_mode,
                                      limit=result.config.live.max_age_seconds, pages=result.pages)
        return lanes.render_lanes(value), None
    except Exception as e:
        return None, _lanes_reason(e, result.roots)


# The views that are one text and one error, in the order they are written: (file, renderer, the BuildResult field
# that holds the error, the form of a write error).
PLAIN_VIEWS = (
    (week.PAGE, _render_week, "week_error", WEEK_WRITE_ERROR),
    (lanes.PAGE, _render_lanes, "lanes_error", LANES_WRITE_ERROR),
)


def own_status(site) -> str | None:
    """Gantry's own status of a site (#12): "wbs", "no_wbs", "no_devdoc_dir" or "not_file", from its
    SiteEntry.problem; None for any other problem, which is not compared with the document."""
    return _OWN.get(site.problem)


def match_sites(config, sites, document):
    """(sites, {name: ProjectInput}, warnings): each site of devagent's config paired with its
    project in the portfolio JSON `document` (#12), in config order.

    A site whose own status (own_status) the document's agrees with gets its project; one the
    document did not read also keeps its problem and gets its document_reason. A site with no
    project in the document, or whose statuses disagree, is out of date: its problem is replaced
    by why, and it has no project. A site whose problem is not compared keeps it, whatever the
    document holds. Each project in the document and not in devagent's config is a warning."""
    by_name = {project.name: project for project in document.projects}
    out, projects = [], {}
    for site in sites:
        own = own_status(site)
        project = by_name.get(site.name)
        if own is None:
            out.append(site)
        elif project is None:
            out.append(replace(site, problem=CONFIG_ONLY))
        elif project.status not in AGREES[own]:
            out.append(replace(site, problem=DISAGREE.format(doc=DOCUMENT_WORDS[project.status], own=OWN_WORDS[own])))
        else:
            projects[site.name] = project
            if project.status != "read":
                site = replace(site, document_reason=f"{DOCUMENT_WORDS[project.status]}: {project.reason}")
            out.append(site)
    names = {site.name for site in sites}
    warnings = [SiteWarning("portfolio_json", DOCUMENT_ONLY.format(config=config.path, name=shown(project.name),
                                                                   devagent_config=config.devagent_config))
                for project in document.projects if project.name not in names]
    return out, projects, warnings


def read_document(config, sites, roots):
    """(document, sites, {name: ProjectInput}, warnings): the portfolio JSON read once under the
    run's roots and matched to `sites`. PortfolioLoadError propagates: nothing is built from a
    document that cannot be read."""
    document = read_portfolio(roots, config.portfolio_json)
    matched, projects, warnings = match_sites(config, sites, document)
    return document, matched, projects, warnings


def site_data(roots, site, project):
    """(data, None) for a site a page can be built from, else (None, why not). `project` is the
    site's ProjectInput (match_sites), or None for a site that has none."""
    if site.problem is not None:
        return None, site.document_reason or site.problem
    if project is None:
        return None, CONFIG_ONLY
    if project.status != "read":
        return None, site.document_reason
    return project.data, None


def wbs_newer(config, roots, sites, generated_at, *, samples=None) -> frozenset[str]:
    """The names of the sites whose WBS.md was modified in a later whole second than the
    document's `generated_at` (#205): devagent writes it in whole seconds (a fraction is
    floored), so a file written in the second it stamps is not reported. The file is stat'ed,
    never opened; a site with a problem or no planning directory, and a stat that fails, are
    skipped. Sample mode (stamp.sample_mode, `samples` as there) makes no stat and finds none."""
    if sample_mode(config, samples=samples, roots=roots):
        return frozenset()
    found = set()
    for site in sites:
        if site.problem is not None or site.planning_dir is None:
            continue
        try:
            st = stat_confined(roots, wbs_path(site.planning_dir), key="WBS.md", site=site.name)
        except (OSError, ValueError, OutsideRoots):
            continue
        if newer_than_document(st.st_mtime_ns, generated_at):
            found.add(site.name)
    return frozenset(found)


def wbs_newer_warnings(sites, newer) -> list[SiteWarning]:
    """One build warning for each of `sites` named in `newer` (wbs_newer's set), in their order."""
    return [SiteWarning("WBS.md", WBS_NEWER_WARNING.format(name=shown(s.name))) for s in sites if s.name in newer]


def read_site(site, config, earlier, *, roots, project, newer):
    """(inputs, None) for a site that can be rendered, else (None, reason).

    Its data is the portfolio JSON's (`project`, #12), given its inputs, then checked for bad `h:`
    values (#36). `newer` (required: wbs_newer's verdict for this site, #205) adds the whole-file
    wbs_newer entry.
    """
    if earlier is not None:
        return None, CLASH.format(earlier=earlier)
    # Per site: a fault in one site's inputs stops only that site.
    try:
        data, problem = site_data(roots, site, project)
        if problem is not None:
            return None, public_text(problem, roots)
        inputs = apply_inputs(roots, site, data, config)
        data = check_h(inputs.data, site.name)
        if newer:
            entry = ReportEntry(site.name, None, "wbs_newer", WBS_NEWER)
            data = replace(data, report=tuple(sorted(data.report + (entry,), key=report_order)))
        return replace(inputs, data=data), None
    except Exception as e:
        return None, render_reason(e, roots)


def site_traces(inputs, catalog, roots):
    """({name: SiteTrace}, {name: reason}) over the read sites, each trace in
    its own `try`: a fault in one site's trace stops only that site (#21)."""
    traces, failed = {}, {}
    for name, site_inputs in inputs.items():
        try:
            traces[name] = build_site_trace(name, site_inputs.data.leaves, catalog, rows=site_inputs.data.rows)
        except Exception as e:
            failed[name] = render_reason(e, roots)
    return traces, failed


def render_site(name, inputs, config, stamp, *, catalog, records, devagent, verification, trace=None,
                built=frozenset()):
    """(html, page model) of one read site. `stamp` is the stamp's paragraph
    for a page in sites/ (render.stamp_html). `trace` is its installation
    trace in a full build (#21); without one (a --site build) its trace is
    built here from the run's `catalog` (#20), and a fault in it raises, which
    the caller's `try` makes this site's render error. `built` is the set of
    sites with a page in this build, which the page may link to. `records`
    is the site's SiteRecords, read before any page (#173), or
    phases.NO_RECORDS for a page with no phase rows. `devagent` is the site's
    shown entries of devagent's parse report (#12), panel lines on the page.
    `verification` is read_verification's Verification, or None when the
    states were not decided (#74), always given; NO_STEP, for direct renders only, draws none."""
    if trace is None:
        trace = build_site_trace(name, inputs.data.leaves, catalog, rows=inputs.data.rows)
    trace = page_trace(trace, catalog, inputs.data, default_unit_hours=config.default_unit_hours, built=built)
    verify = None
    if verification is not NO_STEP:
        verify = page_verification(verification, name, trace, keyed=_verification_key(config, name) is not None)
    m = worksite.page_model(name, inputs.data, default_unit_hours=config.default_unit_hours, inputs=inputs,
                            trace=trace, built=built, br_namespace=catalog.br_namespace, records=records,
                            devagent=tuple(devagent), verification=verify)
    return worksite.render_model(m, stamp=stamp), m


def read_sites(config, sites, *, roots, projects, newer):
    """({name: inputs}, {name: reason}) over every site, in config order; `projects` is match_sites',
    `newer` wbs_newer's set (required, #205: frozenset() in sample mode)."""
    earlier = clashes(sites)
    inputs, reasons = {}, {}
    for site in sites:
        found, reason = read_site(site, config, earlier.get(site.name), roots=roots, project=projects.get(site.name),
                                  newer=site.name in newer)
        if found is not None:
            inputs[site.name] = found
        else:
            reasons[site.name] = reason
    return inputs, reasons


def render_sites(config, inputs, stamp, *, roots, catalog, records, devagent, verification, traces=None,
                 built=frozenset()):
    """({name: html}, {name: page model}, {name: reason}) over the read sites, each in its own try.
    `traces` is the full build's {name: installation trace} (#21); `records`
    its {name: SiteRecords} (#173); `verification` its read_verification
    value, None when not decided (#74). A site missing from `records` draws
    unknown rows: a site with no planning_dir never renders, so that is a
    fault, and it fails closed with the page kept."""
    pages, models, reasons = {}, {}, {}
    for name, site_inputs in inputs.items():
        try:
            pages[name], models[name] = render_site(name, site_inputs, config, stamp, catalog=catalog,
                                                    records=records.get(name, RECORDS_MISSING),
                                                    devagent=devagent.get(name, ()),
                                                    trace=(traces or {}).get(name), built=built,
                                                    verification=verification)
        except Exception as e:
            reasons[name] = render_reason(e, roots)
    return pages, models, reasons


def working_day(as_of: date, n: int) -> date | None:
    """The date of working day `n`, counting the as-of date as day 1 and
    Monday to Friday after it; day 0 is the as-of date too. No floor: a
    weekend as-of date is its own day 1. None when that date is past the last
    calendar date: a leaf's hours come from an untrusted document (#13), so
    this is arithmetic, never a loop over the days."""
    left = max(n - 1, 0)
    if not left:
        return as_of
    # Counting from a weekend date lands where counting from the Friday before it does; from a
    # weekday, every 5 working days are 7 calendar days, and the rest are at most 4 steps.
    weekday = as_of.weekday()
    back = max(weekday - 4, 0)
    weeks, rest = divmod(left, 5)
    offset, weekday = 7 * weeks, weekday - back
    while rest:
        offset += 1
        if (weekday + offset) % 7 < 5:
            rest -= 1
    if offset - back > (date.max - as_of).days:
        return None
    return as_of + timedelta(days=offset - back)


def _summary(name, inputs, m, as_of):
    totals = inputs.totals
    day = m["finish_day"]
    return SiteSummary(
        name=name, status="built", reason=None,
        open_leaves=sum(leaf.open for leaf in inputs.data.leaves),
        finish_day=day, finish_date=working_day(as_of, day) if day is not None else None,
        unestimated_count=totals.unestimated_count, report_count=len(m["panel"]),
        hours=totals.hours, non_time=totals.non_time, trace_line=counts_line(name, m["trace"], m["verification"]),
    )


def not_built(name, reason) -> SiteSummary:
    return SiteSummary(name, "not_built", reason)


def _trace_sites(trace) -> set[str]:
    """The sites a SiteTrace's page names (#21): each foreign leaf's site and
    the namespace of every ID its leaves or foreign leaves name. A page naming
    a site that failed is re-rendered, so it never links to a page that was
    not written."""
    found = {rid.namespace for ids in trace.leaf_ids.values() for rid in ids}
    for f in trace.foreign:
        found.add(f.site)
        found.update(rid.namespace for rid in f.ids)
    return found


def rerender_failed(config, raw, sites, reasons, resolved, foreign, pages, models, failed, stamp, *, roots,
                    catalog, records, devagent, verification, traces=None):
    """Re-resolve and re-render after render failures, until no new page fails (#68).

    `resolved` and `foreign` are resolve_foreign's result for the last
    render, and `failed` its {site: reason}. Each pass adds the newly failed
    sites to `reasons`, re-resolves from the raw read `raw`, and re-renders
    only the built pages that hold an entry naming one of them, or whose
    trace names one (#21). Each pass's `built` is the read sites with no
    reason. A page that fails here is dropped from `pages` and `models`.
    Changes `reasons`, `pages` and `models` in place; returns the final
    (resolved, foreign).
    """
    passes = 0
    new = {name: why for name, why in failed.items() if name not in reasons}
    while new:
        passes += 1
        assert passes <= len(sites), "the render-failure passes did not settle"
        reasons.update(new)
        for name in new:
            pages.pop(name, None)
            models.pop(name, None)
        resolved, foreign = resolve_foreign(sites, raw, reasons)
        built = frozenset(name for name in raw if name not in reasons)
        waiting = {name: resolved[name] for name in pages
                   if any(o.target_site in new for o in foreign[name])
                   or (traces is not None and not _trace_sites(traces[name]).isdisjoint(new))}
        again, remodels, new = render_sites(config, waiting, stamp, roots=roots, catalog=catalog, records=records,
                                            devagent=devagent, verification=verification, traces=traces,
                                            built=built)
        pages.update(again)
        models.update(remodels)
    return resolved, foreign


def build_all(config, *, now=None, samples=None) -> BuildResult:
    """Read every site and every site's devagent records (once, before any
    page; #173), resolve foreign entries across them, trace every read site
    and widen the traces to the installation (#21), render every traced
    site, then plan the week, slice the warm-up list from it (#33), collect the
    fires from the same records and read the lanes (#288); write nothing.

    The week is planned from devagent's capacity declaration (#39), read
    once, after the site list, from the same devagent config; a `--site`
    build plans no week and does not read it. ConfigError propagates from
    that read as from the site list's.

    A trace fault stops only its site, which counts as not read. After a
    trace or render failure, the pages that wait on or link to the failed
    site are re-resolved and re-rendered (rerender_failed). A write failure
    is not re-resolved: write_all runs after the pages are fixed, so a page
    can still link to a page that failed to write.
    """
    roots = config_roots(config)
    sites, warnings = site_list(config, roots)
    # devagent's portfolio JSON, once per run (#12): every site's nodes. PortfolioLoadError propagates.
    document, sites, projects, document_warnings = read_document(config, sites, roots)
    warnings = warnings + document_warnings
    # devagent's capacity declaration, once per run (#39): the week plan is
    # made from it. It is in the devagent config the site list was just read
    # from, so a file that cannot be read again is a ConfigError, as there.
    capacity = read_declared_capacity(roots, config.devagent_config)
    # Every requirements file and the portfolio file, once per run (#20); a
    # file that cannot be read is a report entry, never an exception.
    catalog = load_catalog(roots, config, sites)
    # Every keyed site's results files, once per run (#72): each requirement's state.
    verification, verification_error = read_verification(roots, config, sites, catalog)
    # The clock is read once: the stamp and the fires' reference time share it.
    if now is None:
        now = datetime.now(timezone.utc)
    stamp = stamp_text(config, generated_at=document.generated_at, now=now, samples=samples, roots=roots)
    sample = sample_mode(config, samples=samples, roots=roots)  # the stamp's own test, on the same roots
    site_stamp = stamp_html(stamp, sample=sample, from_top=False)  # one paragraph for every page in sites/
    newer = wbs_newer(config, roots, sites, document.generated_at, samples=samples)
    raw, reasons = read_sites(config, sites, roots=roots, projects=projects, newer=newer)
    # Every site's devagent records, once, before any page (#173): the pages'
    # phase rows and the fire collector share this read.
    # A STUCK marker the document holds is listed, not opened (#202): the fire source takes it
    # from the document. Outside sample mode, one changed after the document is opened. So is a
    # question, and a marker the document gives no kind for (#284).
    documented = documented_stuck(projects, document)
    records = read_records(roots, sites, stuck_listed=documented, stuck_open=stuck_to_open(documented, document),
                           stuck_newer_than=None if sample else document.generated_at)
    resolved, foreign = resolve_foreign(sites, raw, reasons)
    traces, trace_failed = site_traces(resolved, catalog, roots)
    # Made once, before any render: rerender_failed changes `reasons` later (#73 keeps this value).
    unbuilt = {**reasons, **trace_failed}
    traces = build_installation_trace(sites, resolved, traces, unbuilt, catalog)
    built = frozenset(name for name in raw if name not in reasons and name not in trace_failed)
    devagent = devagent_by_project(document, roots)
    pages, models, failed = render_sites(config, {name: resolved[name] for name in traces}, site_stamp, roots=roots,
                                         catalog=catalog, records=records, devagent=devagent,
                                         verification=verification, traces=traces, built=built)
    resolved, foreign = rerender_failed(config, raw, sites, reasons, resolved, foreign, pages, models,
                                        {**trace_failed, **failed}, site_stamp, roots=roots, catalog=catalog,
                                        records=records, devagent=devagent, verification=verification,
                                        traces=traces)
    summaries = tuple(_summary(s.name, resolved[s.name], models[s.name], config.as_of) if s.name in pages
                      else not_built(s.name, reasons[s.name]) for s in sites)
    warnings = [*warnings, *wbs_newer_warnings([s for s in sites if s.name in pages], newer)]
    result = BuildResult(config, tuple(sites), tuple(warnings), resolved, pages, summaries, stamp, roots, foreign,
                         portfolio=catalog.portfolio, page_models=models, records=records, document=document,
                         sample_mode=sample, verification=verification, verification_error=verification_error,
                         catalog=catalog, traces=traces, sites_not_read=sites_not_read(sites, unbuilt),
                         built_at=now.replace(microsecond=0), update=None if sample else read_update(config, roots),
                         newer_sites=tuple(s.name for s in sites if s.name in newer), now=now)
    result = replace(result, portfolio_entries=_portfolio_entries(result))
    # The plan is made from the rendered sites: a worksite page does not get it.
    measured = measured_ratios(result, config.as_of)
    result = replace(result, plan=plan_week(result, result.portfolio, config, capacity=capacity, measured=measured))
    result = collect_warm_up(result)
    return read_build_lanes(collect_build_fires(result, config, sites, now), config, sites, now)


def _verification_key(config, name):
    """The site's config `verification` value (#72), None when it has none: a keyed site's test."""
    override = config.sites.get(name)
    return None if override is None else override.verification


def read_update(config, roots):
    """The refresh job's update record (#35) as the daily page reads it (#34), or None without [refresh] dir."""
    if config.refresh.dir is None:
        return None
    from gantry.refresh import RECORD_FILE, read_update_record  # it imports this module

    return read_update_record(roots, config.refresh.dir / RECORD_FILE)


def read_verification(roots, config, sites, catalog):
    """(Verification, None), or (None, reason) when the step raises (#72).

    Reads the results files of each site of `sites` (the run's whole list, in
    config order) whose config table has a `verification` key, then decides
    every requirement's state. Both builds call it once, beside load_catalog,
    so they give the same states. `reason` names the exception's type only,
    never a path; None means "not decided", never "no evidence".
    """
    try:
        results = {}
        budget = Budget()  # one per build: every site's files charge it, in this order (#241)
        for site in sites:
            value = _verification_key(config, site.name)
            if value is not None:
                results[site.name] = read_results(roots, results_files(site.name, value), site.name, budget=budget)
        return build_verification(catalog, results, sites), None
    except Exception as e:
        return None, source_failed(e, "verification step")


def devagent_by_project(document, roots) -> dict:
    """{project: its shown devagent report entries, in document order} (#12). A message names no
    root by its path (public_text): it reaches the pages, as the index's unplaced entries do."""
    found = {}
    for entry in document.devagent_report:
        found.setdefault(entry.project, []).append(replace(entry, message=public_text(entry.message, roots)))
    return found


def documented_stuck(projects, document) -> dict[str, frozenset[str]]:
    """{site: the issues whose STUCK marker the portfolio JSON documents} (#202), for every site
    `projects` (match_sites' map) holds: a key for each, an empty set included. Only a read
    project's carried issues count, and only those whose `stuck` document_stuck_usable admits. A
    site match_sites did not pair with its project (out of date, disagreeing, or not compared)
    has no key, so its markers are read from disk."""
    found = {name: set() for name in projects}
    for (project, issue), facts in document.issue_facts.items():
        held = projects.get(project)
        if held is not None and held.status == "read" and document_stuck_usable(facts.stuck):
            found[project].add(issue)
    return {name: frozenset(issues) for name, issues in found.items()}


def stuck_to_open(listed, document) -> dict:
    """{site: {issue: the document's `stuck`}}, of documented_stuck's map `listed`: the markers whose
    file is opened all the same (needs_its_file, #284)."""
    return {site: {issue: stuck for issue in issues
                   if needs_its_file(stuck := document.issue_facts[(site, issue)].stuck)}
            for site, issues in listed.items()}


def read_records(roots, sites, *, stuck_listed, stuck_newer_than, stuck_open=None) -> dict:
    """{site: SiteRecords} for every site with a planning directory, in
    config order, each read in its own `try`. A not-read reason names no
    root by its path (public_text): it reaches the pages.

    `stuck_listed` ({site: frozenset}, documented_stuck's map) and
    `stuck_newer_than` (the document's generated_at, or None) go to each
    site's read_site_records (#202); a site with no key lists no STUCK.
    `stuck_open` (stuck_to_open's map) goes with them (#284). It alone has a
    default, no file opened for its kind: `stuck_listed` with no
    `stuck_open` is #202's read, which other callers still make."""
    found = {}
    for site in sites:
        if site.planning_dir is None:
            continue
        try:
            got = read_site_records(roots, site.planning_dir, site=site.name,
                                    stuck_listed=stuck_listed.get(site.name, frozenset()),
                                    stuck_newer_than=stuck_newer_than,
                                    stuck_open=(stuck_open or {}).get(site.name))
            if got.status == NOT_READ and got.reason is not None:
                got = replace(got, reason=public_text(got.reason, roots))
        except Exception as e:
            got = SiteRecords(NOT_READ, source_failed(e, "records read"), {}, {})
        found[site.name] = got
    return found


# The records render_sites gives a site missing from its records map (#173).
RECORDS_MISSING = SiteRecords(NOT_READ, "records not read for this site", {}, {})


def collect_warm_up(result):
    """`result` with its warm-up list (#33). A fault gives a list that says so: it never stops the build."""
    try:
        made = warm_up(result.plan, result, result.config.as_of)
    except Exception as e:
        made = WarmUp(None, FAILED, source_failed(e, "warm-up step"), ())
    return replace(result, warm_up=made)


FIRES_STEP = "fires"  # the source name of the one status a failed fires step leaves


def collect_build_fires(result, config, sites, now):
    """`result` with its fires list and fires (#32). The fires use the
    records build_all read before the pages (result.records, #173) and read
    none themselves. A fault the sources do not isolate degrades to a report
    with one not_read status, and to fires_list None when it came before the
    list was read: it never stops the index or the pages."""
    fires_list = None
    try:
        reference = fire_reference(config, now)
        fires_list = read_fires_list(result.roots, config.fires_list, [s.name for s in sites],
                                     naive_reference(reference))
        fires = collect_fires(result, config, fires_list, result.records, reference)
    except Exception as e:
        fires = FireReport((), (SourceStatus(FIRES_STEP, None, "not_read", source_failed(e, "fires step")),))
    return replace(result, fires_list=fires_list, fires=fires)


def _portfolio_entries(result) -> tuple[PortfolioEntry, ...]:
    """report_entries over the run's one read of the portfolio file (#23).

    Each built site maps to its leaves' issue: values, finished leaves
    included; every other site, one read but not rendered too, maps to None
    ("could not be read"). The sets come from milestone.site_leaves, the
    scan the milestone's state takes its leaf from (#24).
    """
    if result.portfolio is None:
        return ()
    issues = milestone.issues_by_site(milestone.site_leaves(result))
    return tuple(report_entries(result.portfolio, [s.name for s in result.sites], issues))


def _is_file_shaped(roots, folder) -> bool:
    try:
        return not stat.S_ISDIR(stat_confined(roots, folder, key="output_dir").st_mode)
    except (OSError, ValueError, OutsideRoots):
        return False


def why_not_written(e: Exception, roots, folder=None, what=None) -> str:
    """The reason a page or file of the build could not be written; it names no root by its path (public_text)."""
    if isinstance(e, OutsideRoots):
        text = str(e)  # it names output_dir
    elif folder is not None and _is_file_shaped(roots, folder):
        # mkdir on a file says "File exists", which names neither the file nor the fix.
        text = NOT_A_FOLDER.format(what=what)
    else:
        text = error_reason(e) or "unknown error"
    return public_text(text, roots)


def write_all(result):
    """Render every view once, then write each page, then daily.html (#34), the week view, lanes.html (#288),
    the look-back pages (#300), strategic.html (#23), rtm.csv and rtm.html (#73), then the index, and last
    live-data.json (#290); delete nothing (#292) but a live-data.json that this build does not write.

    Returns (result, written paths, index error). A page that cannot be
    written turns its site into a not-built one in the returned result.
    From the first file that cannot be written, each view still to be
    written is rendered again, so it reports the failure; after daily.html, which
    only the index shows, only the index is. A view whose
    first render failed is not rendered again: its error stands. A view
    whose second render fails is not written.

    The daily page is the one view that is written after a failed render: its fixed
    fallback page takes its place, and `daily_error` says why. When only its Do
    list fails (#296), the page is written with its fires, and `daily_error` says so. The index has no
    link to it only when no daily.html was written.

    A strategic page that cannot be made or written sets the returned
    result's `strategic_error`, and the index gets no headline or shares, and no
    strategic link in its own list of views. When the output
    folder itself cannot be made, nothing is rendered or written, the index error says
    why and the returned result's `wrote_nothing` is set; when only
    sites/ cannot be, each page fails on its own and the index is written.
    There is a week view (#38) when the result holds a plan; when it
    cannot be rendered or written, the result's `week_error` says why and
    the index is written without "Week view" in that list. So it is with the lane
    board, which needs a lane plan, and `lanes_error` (#288). When the matrix
    cannot be made or written, the result's `rtm_error` says why, only a
    file written is returned (rtm.csv, when only the page failed), and the
    index names the reason in place of its link; the exit code never reads it.

    With a `[look_back]` table there is a look-back page for the week in
    progress and for each of the weeks before it (#300). A week that cannot
    be drawn or written adds a line to the result's `look_back_errors`, and
    so do weeks that cannot be worked out, with no page at all; the other
    weeks are written, linking only weeks that have a page. The result's
    `look_backs` holds those weeks, and `look_back_newest` the file the
    navigation bar links.
    """
    roots = result.roots
    out = result.config.output_dir
    folder = out / "sites"
    try:
        mkdir_confined(roots, out, key="output_dir")
    except (OSError, OutsideRoots) as e:
        return replace(result, wrote_nothing=True), [], why_not_written(e, roots, out, "output_dir")

    daily_text, error, fell_back = _render_daily(result)
    result = replace(result, daily_error=error)
    history, plain = {}, {}
    for file, render, error_field, _ in PLAIN_VIEWS:
        plain[file], error = render(result)
        result = replace(result, **{error_field: error})
    plan, look_back_errors = _look_back_plan(result)
    drawn, errors = _draw_look_backs(result, plan, plan.weeks if plan else ())
    look_back_errors += errors
    result = replace(result, look_backs=tuple(drawn), look_back_errors=tuple(look_back_errors))
    strategic_text, slots, thieves_failed, error = _render_strategic(result, history)
    result = replace(result, strategic_error=error, thieves_failed=thieves_failed)
    matrix, error = _render_rtm(result)
    result = replace(result, rtm_error=error)
    index_text, index_error = _render_index(result, slots, daily_text is not None)
    rendered = {nav.INDEX: index_text, daily.PAGE: daily_text, **plain,
                views_strategic.STRATEGIC_FILE: strategic_text, rtm.PAGE: matrix}
    # The bar of every page, set once: a page already written cannot follow a later failure.
    result = replace(result, views=tuple(file for file, _ in nav.VIEWS if rendered[file] is not None),
                     look_back_newest=newest_finished(result.look_backs))

    written, pages, failed = [], {}, {}
    for name, text in result.pages.items():
        text = nav.place(text, result.views, None, result.look_back_newest, result.config.links)
        try:
            write_page(roots, folder, name, text)
        except (OSError, OutsideRoots) as e:
            failed[name] = WRITE_ERROR.format(name=name, why=why_not_written(e, roots, folder, "sites/"))
            continue
        pages[name] = text
        written.append(folder / f"{name}.html")
    summaries = tuple(not_built(s.name, failed[s.name]) if s.name in failed else s for s in result.summaries)
    result = replace(result, pages=pages, summaries=summaries)

    stale = bool(failed)  # a view rendered so far may not report the latest failure
    if stale and not fell_back:
        daily_text, error, _ = _render_daily(result)
        result = replace(result, daily_error=error)
    if daily_text is not None:
        error = _write_view(result, out, daily.PAGE, daily_text, DAILY_WRITE_ERROR)
        if error is None:
            written.append(out / daily.PAGE)
        else:
            both = "; ".join(filter(None, (result.daily_error, error)))  # a render fault stays named
            result, daily_text = replace(result, daily_error=both), None
    for file, render, error_field, form in PLAIN_VIEWS:
        text = plain[file]
        if text is None:
            continue
        if stale:
            text, error = render(result)
        if text is not None:
            error = _write_view(result, out, file, text, form)
        if error is None:
            written.append(out / file)
        else:
            result, stale = replace(result, **{error_field: error}), True
    if drawn:
        if stale:
            # A site whose page failed must leave the weeks, or their links to its leaves would not land.
            drawn, errors = _draw_look_backs(result, plan, tuple(drawn))
            look_back_errors += errors
        kept, paths, errors = _write_look_backs(result, out, drawn)
        written += paths
        look_back_errors += errors
        stale = stale or bool(errors)
        result = replace(result, look_backs=kept, look_back_errors=tuple(look_back_errors))
    if strategic_text is not None:
        if stale:
            strategic_text, slots, thieves_failed, error = _render_strategic(result, history)
        if strategic_text is not None:
            error = _write_view(result, out, views_strategic.STRATEGIC_FILE, strategic_text, STRATEGIC_WRITE_ERROR)
        if error is None:
            written.append(out / views_strategic.STRATEGIC_FILE)
        else:
            slots, thieves_failed, stale = {}, {}, True
        result = replace(result, strategic_error=error, thieves_failed=thieves_failed)
    if matrix is not None:
        if stale:
            matrix, error = _render_rtm(result)
        if matrix is not None:
            paths, error = _write_rtm(result, out, *matrix)
            written += paths
        if error is not None:
            result, stale = replace(result, rtm_error=error), True
    if index_text is not None:
        if stale or daily_text is None:
            index_text, index_error = _render_index(result, slots, daily_text is not None)
        if index_text is not None:
            index_error = _write_view(result, out, nav.INDEX, index_text, INDEX_WRITE_ERROR)
        if index_error is None:
            written.append(out / nav.INDEX)
    error = _write_live_data(result, out, written)
    return replace(result, live_data_error=error), written, index_error


def _live_data(result) -> live_data.LiveData:
    record = None if result.update is None else result.update.record
    updated = None if record is None or record.last_ok_at is None else datetime.fromisoformat(record.last_ok_at)
    return live_data.LiveData(
        result.lanes.planning, result.stamp, result.sample_mode, updated, tuple(result.pages), result.views,
        result.look_back_newest, tuple(live_data.BarLink(link.label, link.address) for link in result.config.links),
        tuple(result.config.machines))


def _write_live_data(result, out, written):
    """Write the live data file (#290) beside a lane board that this build wrote, and add it to `written`. In any
    other case remove the one an earlier build left: it holds the text of private files. None, or what failed."""
    path = out / live_data.FILE
    if not live_pages_on(result.config) or out / lanes.PAGE not in written:
        try:
            remove_confined(result.roots, path, key="output_dir")
        except FileNotFoundError:
            pass
        except (OSError, OutsideRoots) as e:
            return LIVE_DATA_REMOVE_ERROR.format(why=why_not_written(e, result.roots))
        return None
    try:
        write_confined(result.roots, path, live_data.to_bytes(_live_data(result)), key="output_dir")
    except (OSError, OutsideRoots) as e:
        return LIVE_DATA_WRITE_ERROR.format(why=why_not_written(e, result.roots))
    except Exception as e:  # the build has not ended, and the pages are good
        return render_reason(e, result.roots, (LIVE_DATA_ERROR, LIVE_DATA_ERROR_BARE))
    written.append(path)
    return None


def _write_view(result, out, file, text, form):
    """Write one top-level page with its bar; None, or `form` with why it could not be written,
    naming no path."""
    text = nav.place(text, result.views, file, result.look_back_newest, result.config.links)
    try:
        write_page(result.roots, out, file.removesuffix(".html"), text)
    except (OSError, OutsideRoots) as e:
        return form.format(file=file, why=why_not_written(e, result.roots))
    return None


def _with_do(result, value, inputs):
    """The daily page's value with its Do list (#296); `inputs` is None when the lanes could not be worked out."""
    do = do_list.do_value(inputs, roots=result.roots, pages=result.pages, fires=bool(value["fires"]),
                          reasons=value["reasons"], limit=result.config.live.max_age_seconds,
                          sample=result.sample_mode)
    return daily.with_do(value, do, result.fires.fires, result.roots)


def _render_daily(result):
    """(the daily page's text, None or why its Do list could not be drawn, False), or (its fallback page's text, why
    the page could not be rendered, True); the text is None when the fallback could not be made either (#34).

    There is a Do list only with a lane plan and a machine. A fault in it never takes the fires off the page: the list
    then says that the lanes could not be worked out, as it does when they were not read, which lanes_error reports."""
    error = None
    try:
        value = daily.daily_value(result)
        if result.config.lane_plan is None or not result.config.machines:
            return daily.render_daily(value), None, False
        try:
            return daily.render_daily(_with_do(result, value, result.lanes)), None, False
        except Exception as e:
            error = render_reason(e, result.roots, (DO_LIST_ERROR, DO_LIST_ERROR_BARE))
        return daily.render_daily(_with_do(result, value, None)), error, False
    except Exception as e:
        why = render_reason(e, result.roots, (DAILY_RENDER_ERROR, DAILY_RENDER_ERROR_BARE))
        error = "; ".join(filter(None, (error, why)))
    try:
        return daily.fallback_page(result), error, True
    except Exception as e:
        more = render_reason(e, result.roots, (DAILY_FALLBACK_ERROR, DAILY_FALLBACK_ERROR_BARE))
        return None, f"{error}; {more}", True


def _render_index(result, slots, daily_page):
    """(the index's text, None), or (None, why it cannot be written).

    `slots` is index_slots' value, {} without a strategic page. The list of views holds each
    one the result has no error for, and the reason in place of the matrix's link. `daily_page`
    says whether there is a daily.html to link: after a render fault its fallback page is there. Only
    a file error is caught."""
    links = (daily.LINK if daily_page else None, _week_link(result), _lanes_link(result))
    view_links = [link for link in links if link is not None] + slots.get("view_links", [])
    view_links.append(rtm.LINK if result.rtm_error is None else (rtm.NOT_BUILT.format(reason=result.rtm_error), None))
    newest = _newest_week(result.look_backs)
    if newest is not None:
        # Last, and to a week that has a page: one that failed is never passed off as the newest (#300).
        view_links.append(views_look_back.index_link(newest))
    try:
        return render_index(result, **{**slots, "view_links": view_links}), None
    except (OSError, OutsideRoots) as e:
        return None, why_not_written(e, result.roots)


def look_back_zone(sample_mode):
    """The zone the look-back weeks are counted and written in (#300): UTC in sample mode, so that every
    machine writes the same sample pages, else None, the build machine's own zone."""
    return timezone.utc if sample_mode else None


@dataclass(frozen=True)
class _LookBackPlan:
    """The weeks a build writes a look-back page for, newest first, the time they are known at, and the
    zone they are counted and written in."""

    weeks: tuple
    reference: datetime
    zone: object


def _newest_week(weeks):
    """The newest of `weeks` that is over, or None."""
    return next((span for span in weeks if not span.open), None)


def newest_finished(weeks) -> str | None:
    """The file of the newest of `weeks` that is over, or None."""
    newest = _newest_week(weeks)
    return None if newest is None else views_look_back.week_file(newest.opens)


def _look_back_links(result):
    """The strategic page's links to the weeks that have a page so far, or None with none."""
    if not result.look_backs:
        return None
    by_opens = {span.opens: views_look_back.week_file(span.opens) for span in result.look_backs}
    return views_strategic.LookBackLinks(by_opens, newest_finished(result.look_backs))


def _look_back_plan(result):
    """(the plan, []), or (None, []) with no `[look_back]` table, or (None, [the error clause]) when the
    weeks cannot be worked out. Any exception is caught, as the views' renders catch theirs: the machine's
    own zone raises OSError on Windows for a day its C library does not cover."""
    settings = result.config.look_back
    if settings is None or result.now is None:
        return None, []
    try:
        zone = look_back_zone(result.sample_mode)
        pinned = result.config.as_of if result.config.as_of_pinned else None
        reference = look_back.reference_time(pinned, result.now, zone)
        weeks = look_back.last_weeks(settings.week_start, settings.weeks, reference, zone)
    except Exception as e:
        return None, [render_reason(e, result.roots, (LOOK_BACK_WEEKS_ERROR, LOOK_BACK_WEEKS_ERROR_BARE))]
    return _LookBackPlan(weeks, reference, zone), []


def _look_back_render_reason(result, error, file):
    """The error clause of a look-back page that could not be drawn."""
    return render_reason(error, result.roots, (LOOK_BACK_RENDER_ERROR.format(file=file),
                                               LOOK_BACK_RENDER_ERROR_BARE.format(file=file)))


def _draw_look_backs(result, plan, weeks):
    """({week: its page's text} in `weeks`' order, [an error clause for each week that could not be
    drawn]). The pages are of the result's built sites, so a site whose page failed is in none. Each
    week is drawn in its own `try`, and drawing changes nothing it reads."""
    sites = {name: result.inputs[name].data for name in strategic.built_sites(result)}
    drawn, errors = {}, []
    for span in weeks:
        file = views_look_back.week_file(span.opens)
        try:
            look = look_back.look_back(sites, result.document.actuals, span.start, span.end, plan.reference)
            drawn[span] = views_look_back.render_look_back(look, zone=plan.zone, stamp=result.stamp,
                                                           sample_mode=result.sample_mode)
        except Exception as e:
            errors.append(_look_back_render_reason(result, e, file))
    return drawn, errors


def _write_look_backs(result, out, drawn):
    """Write each drawn week's page, newest first, with its bar and its links to the weeks on each side:
    (the weeks that have a page, the paths written, [an error clause for each that could not be]).

    A week links the week that starts where it ends and the one that ends where it starts, when that
    week has a page; a gap is not bridged. When a page cannot be written, the week leaves the set and the
    pages that linked it are written again without that link. The set only shrinks, so this ends."""
    have, links, errors = list(drawn), {}, []
    while True:
        dropped = []
        for span in list(have):
            sides = (next((w for w in have if w.end == span.start), None),
                     next((w for w in have if w.start == span.end), None))
            if links.get(span) == sides:
                continue
            file = views_look_back.week_file(span.opens)
            try:
                error = _write_view(result, out, file, views_look_back.place_weeks(drawn[span], *sides),
                                    LOOK_BACK_WRITE_ERROR)
            except ValueError as e:  # the page does not hold its one slot
                error = _look_back_render_reason(result, e, file)
            if error is None:
                links[span] = sides
            else:
                errors.append(error)
                have.remove(span)
                dropped.append(span)
        if not dropped:
            break
    return tuple(have), [out / views_look_back.week_file(span.opens) for span in have], errors


def _week_link(result):
    """The week view's (label, href), or None when there is no week view or it failed."""
    return week.LINK if result.plan is not None and result.week_error is None else None


def _lanes_link(result):
    """The lane board's (label, href), or None when there is no lane plan or the board failed."""
    return lanes.LINK if result.lanes is not None and result.lanes_error is None else None


def _render_rtm(result):
    """((the matrix page's text, rtm.csv's bytes), None), or (None, the clause after "RTM not
    built: ") (#73). The model and both texts are made in one `try`."""
    try:
        model = rtm.rtm_model(result)
        return (rtm.render_rtm(model, result.stamp, sample=result.sample_mode), rtm.rtm_csv(model)), None
    except Exception as e:
        return None, render_reason(e, result.roots, (RTM_RENDER_ERROR, RTM_RENDER_ERROR_BARE))


def _write_rtm(result, out, text, data):
    """(the paths written, None) when both were written, else (the paths written, the clause
    after "RTM not built: ") (#73). The CSV
    is written first, so a fresh page never links a stale CSV: when only the page fails,
    the new rtm.csv is returned, and an rtm.html an earlier build left is kept. The clause
    names no path; the exit code never reads it."""
    try:
        write_confined(result.roots, out / rtm.CSV_FILE, data, key="output_dir")
    except (OSError, OutsideRoots) as e:
        return [], RTM_WRITE_ERROR.format(file=rtm.CSV_FILE, why=why_not_written(e, result.roots))
    error = _write_view(result, out, rtm.PAGE, text, RTM_WRITE_ERROR)
    if error is not None:
        return [out / rtm.CSV_FILE], error
    return [out / rtm.PAGE, out / rtm.CSV_FILE], None


def _render_strategic(result, history):
    """Render strategic.html from one StrategicModel, so "built" means what the index says (#23).

    The model carries the build's effort figures (#25): the effort summary
    and the attention per finished issue, as of the model's as-of date over
    the portfolio file's effort window, and the weekly rows per finished
    issue, each site's and across them (#234). A fault in them is a model
    fault.

    The band (#24) is attached inside the same `try`: the milestone's state
    and the binding resource of this build's plan, in memory, and the week view's
    link when the result has a week view with no error. A fault there fails the page like any
    render fault, on purpose: the band reads only what the build validated.

    `history` is a dict of the caller's, filled from site_history on the first render and read on
    a second one, so git history is read once per built site (#29). The second render may hold a
    site whose page failed; derive_thieves looks sites up by name.

    Returns (the page's text, the index's slots, {site: exception type name} for each site
    whose thieves were not derived, None), or (None, {}, {}, the error clause) when
    the model or the render failed: "cannot render strategic.html: ...".
    """
    roots = result.roots
    try:
        model = strategic.strategic_model(result)
        # The effort figures (#25) go on the model before the thieves are derived from it.
        summary = actuals.effort_summary(result, model.as_of, actuals.window_weeks(result.portfolio))
        # The weekly rows (#234): each built site's, and across them unless none is built.
        pace = actuals.pace_per_finished_issue(result, model.as_of)
        pace_all = actuals.pace_across(pace, summary, model.as_of) if pace else None
        model = strategic.attach_effort(model, summary, actuals.attention_per_finished_issue(result, model.as_of),
                                        pace, pace_all)
        model = replace(model, binding=binding.binding_from_plan(result.plan),
                        milestone=milestone.milestone_status(result.portfolio, result.portfolio_entries, result))
        limits = thieves.thresholds(result.portfolio)
        if not history:
            history.update(site_history(result, limits["neglect"]))
        by_site = thieves.derive_thieves(result, model, limits, result.fires, result.records, history, model.as_of)
        model = thieves.attach(model, by_site, thieves.fires_without_site(result.fires))
        text = views_strategic.render_strategic(result, model, week_link=_week_link(result),
                                                look_backs=_look_back_links(result))
        slots = views_strategic.index_slots(model)
        failed = {name: got.failed for name, got in by_site.items() if got.failed is not None}
    except Exception as e:
        return None, {}, {}, render_reason(e, roots, (STRATEGIC_RENDER_ERROR, STRATEGIC_RENDER_ERROR_BARE))
    return text, slots, failed, None


def site_history(result, weeks) -> dict:
    """{built site: HistoryResult}, read once per built site in config order
    with one HistoryCache (#29). A read that raises is a no-data result."""
    entries = {entry.name: entry for entry in result.sites}
    cache = wbs_history.HistoryCache()
    out = {}
    for name in strategic.built_sites(result):
        try:
            out[name] = wbs_history.last_state_change(result.roots, entries[name], result.config,
                                                      result.config.as_of, weeks, cache)
        except Exception as e:
            no_data = wbs_history.NoData(source_failed(e, "history read"))
            out[name] = wbs_history.no_data_result(no_data, no_data)
    return out


def strict_json_loads(data: bytes):
    """Parse a small JSON document Gantry wrote, strictly; raise only ValueError.

    The bytes must be UTF-8 (no byte-order mark). A duplicate key, NaN or
    Infinity, a float that is not finite, an integer of more than
    JSON_MAX_DIGITS digits, or nesting deep enough to exhaust the recursion
    limit is refused. build.json's reader and #35's update-record reader
    share it.
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("not UTF-8") from None

    def pairs(items):
        found = {}
        for key, value in items:
            if key in found:
                raise ValueError(f"duplicate key {key!r}")
            found[key] = value
        return found

    def constant(name):
        raise ValueError(f"{name} is not allowed")

    def integer(digits):
        if len(digits.lstrip("-")) > JSON_MAX_DIGITS:
            raise ValueError("an integer has too many digits")
        return int(digits)

    def number(digits):
        value = float(digits)
        if not math.isfinite(value):
            raise ValueError("a number is not finite")
        return value

    try:
        return json.loads(text, object_pairs_hook=pairs, parse_constant=constant,
                          parse_int=integer, parse_float=number)
    except RecursionError:
        raise ValueError("nested too deeply") from None


def marker_bytes(code: int) -> bytes:
    """build.json's bytes: exactly {"build_version": 1, "exit": <code>} and LF."""
    return (json.dumps({"build_version": MARKER_VERSION, "exit": code}) + "\n").encode("ascii")


def marker_exit(data: bytes) -> int | None:
    """The exit code a build.json holds, or None for anything that is not
    exactly a version-1 marker with an integer (never boolean) exit. Never raises."""
    try:
        value = strict_json_loads(data)
    except ValueError:
        return None
    if not isinstance(value, dict) or set(value) != {"build_version", "exit"}:
        return None
    if type(value["build_version"]) is not int or value["build_version"] != MARKER_VERSION:
        return None
    if type(value["exit"]) is not int:
        return None
    return value["exit"]


def write_marker(roots, out, code):
    """Write <out>/build.json under the output root (write_confined: no partial file)."""
    write_confined(roots, out / MARKER_FILE, marker_bytes(code), key="output_dir")


def write_page(roots, folder, name, text):
    """Write <folder>/<name>.html under the output root, through a temporary
    file and a rename (write_confined): no partial page. A lone surrogate, which a record or
    a file name can hold and UTF-8 cannot, is written as its code, such as \\udcff."""
    mkdir_confined(roots, folder, key="output_dir")
    write_confined(roots, folder / f"{name}.html", text.encode("utf-8", "backslashreplace"), key="output_dir")
