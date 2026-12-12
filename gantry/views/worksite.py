"""The worksite page for one site (#9).

page_model turns a site's parsed WBS.md into the page's data: plain lists,
dicts, strings and numbers, ready for JSON. Records are arrays, never objects
keyed by a record value, so no record value can become a key the page's
script looks up on an object. render_page draws the network and fills the
template. docs/worksite-page.md describes the page.
"""

import math
import re
from typing import NamedTuple

from gantry import network, phases, priority, render, schedule
from gantry.devagent_records import READ, SiteRecords
from gantry.deps import open_sources, refs
from gantry.inputs import NO_TIERS, UNEST_WHAT, has_tiers, scheduled, site_totals
from gantry.links import id_href, leaf_anchor
from gantry.model import HOURS_PER_DAY, Estimate
from gantry.path import build_paths, split_paths
from gantry.requirements import parse_id
from gantry.verification import STATE_WORDS
from gantry.views import leafbox
from gantry.views.leafbox import ELLIPSIS, cut as _cut, wrap as _wrap
from gantry.render import MODEL_CLASSES, Markup, embed_json, esc, fill, model_class, slack_class, state_class

LANES_DEFAULT = 4
LANES_MAX = 8
HORIZON_DAYS = 10

SCHEDULE_LABEL = "agent capacity only; ignores operator attention; the week view is the plan"
STUCK_LINE = "{n} stuck, blocked or parked leaves are scheduled as if an agent could start them"
STUCK_LINE_ONE = "1 stuck, blocked or parked leaf is scheduled as if an agent could start it"
INCLUDES = "includes {n} unestimated leaves"
INCLUDES_ONE = "includes 1 unestimated leaf"
DATES = "dates include {n} unestimated leaves"
DATES_ONE = "dates include 1 unestimated leaf"
ESTIMATES_LINE = "Estimates read from {name}, dated {date}."
ESTIMATES_UNDATED = "Estimates read from {name} (no date)."
ESTIMATES_BAD_DATE = "Estimates read from {name} (its name's date {date} is not a valid date)."
NON_TIME_LINE = "Not in any hour figure: {parts}"
UNESTIMATED_LINE = "{n} leaves with {what} are unestimated: {keys}"
UNESTIMATED_LINE_ONE = "1 leaf with {what} is unestimated: {keys}"
UNESTIMATED_CAP = 20  # the most keys an unestimated line names (#108)
UNESTIMATED_MORE = "{keys} and {more} more"
SUMMARY = ("With {lanes}, all open work ends around working day {end} and the critical chain around day {crit}. "
           "The chain alone needs {chain} days; the work spread evenly across the lanes needs {even}. "
           "The lanes are busy {busy}% of the time.")
SUMMARY_NO_CHAIN = ("With {lanes}, all open work ends around working day {end}. No open leaf waits on another, "
                    "so there is no critical chain; the work spread evenly across the lanes needs {even}. "
                    "The lanes are busy {busy}% of the time.")
SUMMARY_UNEST = "includes {n} unestimated leaves ({m} on the critical chain)"
SUMMARY_UNEST_ONE = "includes 1 unestimated leaf ({m} on the critical chain)"
LIMITS_CAPTION = ("At {hpd} agent-hours a day, the critical chain is {a} to {b} working days and all open work is "
                  "{c} to {d}. With one operator, the total sets the finish date. The chain decides order: its "
                  "first leaf has to start early enough that the chain is not the last thing left.")
LIMITS_CAPTION_NO_CHAIN = ("At {hpd} agent-hours a day, all open work is {c} to {d} working days. No open leaf "
                           "waits on another, so there is no critical chain, and with one operator the total sets "
                           "the finish date.")
NO_CHAIN = "none: no open leaf waits on another"
CHAIN_OTHERS = "(one of the chains with slack 0; also critical: {keys})"
CRIT_ON_PATH = "critical (slack 0), on the critical path"
CRIT_OFF_PATH = "critical (slack 0), off the named critical path"
INDEX_DAY = ("The index page gives this plan's finish as the working day it ends in at the default {lanes}, "
             "counted up; the summary below rounds to the nearest day, so at {lanes} the index can read one day later.")
NO_LEAVES = "This site has no leaves."
NO_OPEN = "This site has no open leaves."
# devagent's own report entries on the panel (#12): its kind, as written, then its line and message.
DEVAGENT_LINE = "devagent {kind}: WBS.md line {line}: {message}"
DEVAGENT_LINE_BARE = "devagent {kind}: {message}"
# The panel line of a site whose devagent records were not read (#173).
RECORDS_LINE = "Phase rows show unknown: this site's devagent records were not read ({reason})"
ALL_HELD = "Every open leaf waits on a dependency cycle, so nothing can be scheduled; the panel lists them."
NOTHING_MISSING = "Nothing is missing or unreadable."
# Report kinds that tell, not warn: the all-clear still shows beside them (#14).
INFORMATIONAL = ("models_from_estimates_file",)
NO_ISSUE_LINE = "{n} leaves have no issue: id and are named by outline position"
NO_ISSUE_LINE_ONE = "1 leaf has no issue: id and is named by outline position"
WAITS_LINE = "WBS.md line {line}: {key!r} waits on a cycle"
FOREIGN = "{raw} (on another site)"  # a --site build: foreign entries are not resolved
# A full build resolves foreign entries (#68, gantry/crosssite.py).
FLAG = "waits on another site"
FOREIGN_OPEN = "{raw}: {title} (open on {site})"
FOREIGN_ABSENT = "{raw} (names a site not in this installation)"
FOREIGN_UNRESOLVED = "{raw} (unresolved: {reason})"
FBOX_LINE = {"absent": "not in this installation", "unresolved": "unresolved"}  # open: the title
FBOX_LEGEND = "box on another site"
FBOX_TIP = "{key} waits on {text}"
SLACK_NONE = "none: waits only on another site"
# The no-chain texts when the network draws only leaves that wait on another site.
SUMMARY_NO_CHAIN_XSITE = ("With {lanes}, all open work ends around working day {end}. No open link joins two "
                          "leaves of this site, so there is no critical chain; the work spread evenly across the "
                          "lanes needs {even}. The lanes are busy {busy}% of the time.")
LIMITS_CAPTION_NO_CHAIN_XSITE = ("At {hpd} agent-hours a day, all open work is {c} to {d} working days. No open "
                                 "link joins two leaves of this site, so there is no critical chain, and with one "
                                 "operator the total sets the finish date.")
NO_CHAIN_XSITE = "none: no open link joins two leaves of this site"
HOURS_NOTE_NONE = "No open leaf waits on another."
HOURS_NOTE_NONE_XSITE = "No open link joins two leaves of this site."
CHAIN_LINE = "With {lanes}, the dependency chain sets the finish."
CAPACITY_LINE = "With {lanes}, capacity sets the finish."
STATE_MARKS = {"in_progress": "in progress", "stuck": "stuck", "blocked_external": "blocked", "parked": "parked"}
NO_EPIC = "no epic"
FINISHED_HEADING = "Finished leaves"
NO_ISSUE_ID = "no issue id"
NO_FINISHED = "No leaf is finished yet."
# The states a page schedules as if an agent could start them.
HELD_STATES = ("stuck", "blocked_external", "parked")
# The trace (#20): chips, the requirements panel and the trace report.
CHIPS_MAX = 3
CHIP_MORE = "+{n}"
REQUIREMENTS_HEADING = "Requirements"
SELECT_NOTE = ("Select a requirement, or a chip under a box, to mark the leaves that serve it: a solid outline "
               "serves it directly, a dashed one through refinement or a use case's needs. Select it again, or "
               "press Escape, to clear. While a leaf in the network is pinned, its trace hides the selection's "
               "marks in the network until it is unpinned.")
LAYER_HEADINGS = {"BR": "Business requirements", "BRule": "Business rules", "UC": "Use cases",
                  "SR": "System requirements", "FR": "Functional requirements", "QA": "Quality attributes",
                  "EI": "External interfaces", "CON": "Constraints"}
ROW_DETAIL = "serving leaves not drawn"
ROW_HELD, ROW_FINISHED = "waiting on a cycle", "finished"
TRACE_HEADING = "Trace report"
# Leaves on other sites serving this site's requirements (#21).
XSITE_HEADING = "Served from other sites"
XSITE_OPEN = "open"  # an open foreign leaf with no STATE_MARKS word; a finished one reads ROW_FINISHED
TRACE_LABELS = {"unreadable": "Unreadable files", "malformed": "Malformed entries", "duplicate": "Duplicate IDs",
                "misplaced": "Misplaced requirements", "cycle": "Refinement cycles", "undefined": "Undefined IDs",
                "unserved": "Unserved requirements", "untraced": "Untraced open leaves",
                "undefined_foreign": "Undefined IDs on other sites"}
UNSERVED_SCOPES = {"site": "served only within this site"}
UNSERVED_SCOPE_OTHER = "scope: {scope}"  # a scope this Gantry does not know
UNSERVED_NOT_COUNTED = "not counted: {sites}"  # a full build's sites not read (#21)
TRACE_COUNT = "{label}: {n}"
TRACE_NONE = "none"
TRACE_EMPTY = "{label}:"  # an empty category's head, before TRACE_NONE (#116)
ENTRY_LINE, ENTRY_WHOLE = "{source} line {line}: {message}", "{source}: {message}"
# Verification on the page (#74): each row's state and linked tests, and the report's categories.
VERIFY_LABELS = {"failing": "Failing requirements", "unverified": "Unverified requirements",
                 "no_workflow_test": "Use cases with no workflow test run",
                 "results_unreadable": "Unreadable results files", "malformed_verifies": "Malformed verifies links",
                 "duplicate_test": "Duplicate tests", "unlinked_error": "Errored tests with no link",
                 "undefined_verifies": "Verifies links naming no requirement"}
UNREAD_LABEL = "Results files not read, any site"
UNREAD_NONE = "not read"  # an unread entry whose message is None
VERIFY_ENTRY = "{file}: {message}"  # a whole-file entry
VERIFY_ENTRY_TEST = "{file} \u00b7 {test}: {message}"  # test: classname \u00b7 name, empty parts left out
CONTRIBUTION = "below ({via}): {text}"  # via is "refines" or "needs", text is #72's
TESTS_DETAIL = "linked tests"  # the row's toggle button
RUN_LINE = "{file}: run {time}{zone}, {commit}"
RUN_NO_TIME = "{file}: no run time, {commit}"
RUN_ZONES = {"timestamp": "", "timestamp_no_zone": " (no zone, read as +00:00)",
             "file_mtime": " (the file's modification time)"}
COMMIT, NO_COMMIT = "commit {commit}", "no commit"
NOT_DECIDED = ("Verification states not decided: this build read no states, so no requirement is shown as "
               "verified or unverified.")
# The docked leaf details pane (#80): its name, its resting line, and the
# pin line, button and status texts the page script writes.
PANE_LABEL = "Leaf details"
PANE_REST = "Hover over a leaf, tap it or tab to it to see its details here."
PINNED = "Pinned:"
PIN_STATUS = "{key}: {title}."
UNPIN = "Unpin"
UNPINNED = "Unpinned."
# The page script's selection texts (#20), through the page's texts.
SATISFIES = "Satisfies:"
LIT = "{n} lit"
# The path to a selected requirement's work (#77): each trace row's `path`.
PATH_HEADING = "{n} leaves, {hours} agent-hours to finish its serving work"
PATH_HEADING_ONE = "1 leaf, {hours} agent-hours to finish its serving work"
# Every serving leaf is held out: the path is only the work they wait on.
PATH_HEAD_HELD = "{n} upstream leaves, {hours} agent-hours feed its held-out serving work"
PATH_HEAD_HELD_ONE = "1 upstream leaf, {hours} agent-hours feed its held-out serving work"
PATH_UNEST = " ({n} unestimated)"
PATH_CHAIN = "Longest chain: {hours} agent-hours, about {days}"
PATH_DAYS = "{n} working days"
PATH_DAYS_ONE = "1 working day"
PATH_END = "In the current schedule on {lanes}, its serving work ends in working day {day}"
PATH_INCOMPLETE = "incomplete"
PATH_HELD = "{key} waits on a cycle"
PATH_FOREIGN_MANY = "{keys} wait on {text}"  # one foreign entry held by several leaves
NOT_CHECKED = "not checked in this build"
PATH_OTHER_SITE = "also served on {site} by {issue}, which this page does not plan"
PATH_NOT_READ = "sites not read: {sites}"
PATH_UNSERVED = "No leaf serves it"
PATH_UNSERVED_SITE = "No leaf on this site serves it"
PATH_FINISHED = "Its serving work is finished"
PATH_FINISHED_SITE = "Its serving work on this site is finished"
PATH_MARKS = {"direct": "direct", "indirect": "indirect", "upstream": "upstream"}
PATH_MARK_CHAIN = "chain"
# The threshold path (#79): a row with an open objective-only serving leaf splits
# its box into the threshold's figures and E_t, then the objective's (#77's).
PATH_T_HEADING = "{n} leaves, {hours} agent-hours to finish its threshold work"
PATH_T_HEADING_ONE = "1 leaf, {hours} agent-hours to finish its threshold work"
PATH_T_HEAD_HELD = "{n} upstream leaves, {hours} agent-hours feed its held-out threshold work"
PATH_T_HEAD_HELD_ONE = "1 upstream leaf, {hours} agent-hours feed its held-out threshold work"
PATH_T_END = "In the current schedule on {lanes}, its threshold work ends in working day {day}"
PATH_ALL_HEADING = "{n} leaves, {hours} agent-hours to finish all its serving work"
PATH_ALL_HEADING_ONE = "1 leaf, {hours} agent-hours to finish all its serving work"
PATH_T_UNSERVED = "No leaf gates its threshold"
PATH_T_UNSERVED_SITE = "No leaf on this site gates its threshold"
PATH_T_FINISHED = "Its threshold work is finished"
PATH_T_FINISHED_SITE = "Its threshold work on this site is finished"
PATH_WAITS = "threshold work waits on objective-only {key}"
PATH_SECTION_T, PATH_SECTION_O = "Threshold", "Objective"
PATH_MARK_OBJECTIVE = "objective"
PATH_NOTE = ("A selection also marks the open leaves its serving leaves wait on, with a dotted outline, and the "
             "chain with the most hours with a heavier one. A leaf that serves it at objective only is faded.")


# --- the optional inputs (gantry/inputs.py fills them, #10) -----------------------


def _span(leaf, unit):
    """(lo, hi, unestimated): the leaf's Estimate, else the default unit.

    The portfolio reader (gantry/portfolio_json.py) validates a leaf's hour
    bounds and Estimate refuses a bad range; any container but an Estimate is
    a caller's bug.
    """
    est = leaf.estimate
    if est is None:
        return unit, unit, True
    if not isinstance(est, Estimate):
        raise TypeError(f"a leaf's estimate is a {type(est).__name__}, not an Estimate")
    return est.lo_h, est.hi_h, est.source == "default"


def _prio_mark(leaf):
    """The schedule's marker class for the leaf's own priority as written."""
    own = priority.rank(leaf.priority)
    return "pr-p0" if own == 0 else "pr-hi" if own in (1, 2) else None


def _flags(leaf):
    flags = leaf.flags
    if flags is None:
        return []
    if isinstance(flags, str):
        return [flags]
    return [f for f in flags if isinstance(f, str)]


# --- the model -------------------------------------------------------------------


def _count_line(n, many, one):
    return one if n == 1 else many.format(n=n)


def _includes(n):
    return _count_line(n, INCLUDES, INCLUDES_ONE)


def _lanes_text(k):
    return "1 lane" if k == 1 else f"{k} lanes"


def _round(x):
    """Half up, as the page script's Math.round; round() is half to even (U6)."""
    return math.floor(x + 0.5)


def plan_finish_day(items, p):
    """The working day the plan `p` ends in, counting from 1: its latest finish
    over HOURS_PER_DAY, rounded up, so 8 hours at 6 a day ends in day 2; or
    None with no items. The index dates a finish by it (#11)."""
    if not items:
        return None
    end = 0
    for item in items:
        end = max(end, p[item["key"]][1] / HOURS_PER_DAY)
    # round() first, so a float a hair over a whole day is not a day later.
    return max(1, math.ceil(round(end, 9)))


def _num1(x):
    """Hours as the page script's num: half up to one decimal, a whole number bare."""
    v = _round(x * 10) / 10
    return str(int(v)) if v == int(v) else repr(v)


def path_end_text(day, lanes):
    """The path box's end-day line (#77)."""
    return PATH_END.format(lanes=_lanes_text(lanes), day=day)


class _PathTexts(NamedTuple):
    """The texts one `path` record is worded with: the heading pair, the
    held-out heading pair and path_status' four statuses."""
    heading: str
    heading_one: str
    head_held: str
    head_held_one: str
    finished: str
    finished_site: str
    unserved: str
    unserved_site: str


PATH_TEXTS = _PathTexts(PATH_HEADING, PATH_HEADING_ONE, PATH_HEAD_HELD, PATH_HEAD_HELD_ONE,
                        PATH_FINISHED, PATH_FINISHED_SITE, PATH_UNSERVED, PATH_UNSERVED_SITE)
THRESHOLD_TEXTS = _PathTexts(PATH_T_HEADING, PATH_T_HEADING_ONE, PATH_T_HEAD_HELD, PATH_T_HEAD_HELD_ONE,
                             PATH_T_FINISHED, PATH_T_FINISHED_SITE, PATH_T_UNSERVED, PATH_T_UNSERVED_SITE)
OBJECTIVE_TEXTS = PATH_TEXTS._replace(heading=PATH_ALL_HEADING, heading_one=PATH_ALL_HEADING_ONE)


def path_status(state, scope, sites_not_read, texts=PATH_TEXTS):
    """An empty path's status, worded with `texts`. Unserved: the unscoped text
    only when the build read every site of an installation-wide trace;
    `sites_not_read` None is unknown, never empty. Finished: unscoped in any
    installation-wide trace, whose finished count holds other sites' leaves (#21)."""
    if state == "finished":
        # In a full build the finished count holds every read site's leaves (#21),
        # so "on this site" could be false; a site not read is the row's reason.
        return texts.finished if scope == "installation" else texts.finished_site
    return texts.unserved if scope == "installation" and sites_not_read == () else texts.unserved_site


def _reason_text(reason):
    kind, a, b = reason
    if kind == "held":
        return PATH_HELD.format(key=a)
    if kind == "foreign":
        if len(a) > 1:
            return PATH_FOREIGN_MANY.format(keys=", ".join(a), text=b)
        return FBOX_TIP.format(key=a[0], text=b)
    if kind == "not_read":
        return PATH_NOT_READ.format(sites=", ".join(a))
    return PATH_OTHER_SITE.format(site=a, issue=NO_ISSUE_ID if b is None else b)


def _path_lines(p, scope, texts):
    """A `path` record's `lines`, worded with `texts`."""
    lines = []
    if p.order:
        n, hours = len(p.order), _num1(p.hours)
        many, one = (texts.heading, texts.heading_one) if p.targets else (texts.head_held, texts.head_held_one)
        head = (one if n == 1 else many).format(n=n, hours=hours)
        lines.append(head + (PATH_UNEST.format(n=p.unestimated) if p.unestimated else ""))
        days = _round(p.chain_hours / HOURS_PER_DAY)
        lines.append(PATH_CHAIN.format(hours=_num1(p.chain_hours),
                                       days=_count_line(days, PATH_DAYS, PATH_DAYS_ONE)))
    elif p.state != "path":
        # The sites not read come from the row's reason, the one source (#21); an
        # installation-scoped row without one was built from every site.
        not_read = next((r[1] for r in p.reasons if r[0] == "not_read"), () if scope == "installation" else None)
        lines.append(path_status(p.state, scope, not_read, texts))
    return lines


def _path_record(p, layer, scope, items, planned, texts=PATH_TEXTS):
    """A trace row's `path` (#77): exactly the seven keys docs/worksite-page.md names,
    worded with `texts`."""
    if layer == "CON":
        return {"state": "constraint", "lines": [], "order": [], "chain": [], "targets": [], "end_day": None,
                "incomplete": []}
    targets = set(p.targets)
    return {
        "state": p.state, "lines": _path_lines(p, scope, texts), "order": [[k, mark] for k, mark in p.order],
        "chain": list(p.chain),
        "targets": list(p.targets),
        "end_day": plan_finish_day([item for item in items if item["key"] in targets], planned) if targets else None,
        "incomplete": [_reason_text(r) for r in p.reasons],
    }


def _threshold_record(split, p, layer, scope, items, planned):
    """A trace row's `threshold_path` (#79): `path`'s seven keys over the threshold
    path set, then waits, rest and objective_lines."""
    record = _path_record(split.threshold, layer, scope, items, planned, THRESHOLD_TEXTS)
    record["waits"] = [PATH_WAITS.format(key=key) for key in split.waits]
    record["rest"] = [[key, mark] for key, mark in split.rest]
    record["objective_lines"] = _path_lines(p, scope, OBJECTIVE_TEXTS)
    return record


def _row_serving(r, trace, covered, tail=frozenset(), tail_foreign=frozenset()):
    """(build_paths' serving triple, other sites' open leaves or None) of a trace
    row, without the keys in `tail` nor the foreign indices in `tail_foreign`.
    Only a covered row has other sites' leaves (#21)."""
    leaves_from = [(i, trace["foreign"][i]) for i, _ in r["foreign"]]
    triple = ([(x[0], x[1]) for x in r["light"] if x[0] not in tail], [x[0] for x in r["held"] if x[0] not in tail],
              sum(x[0] not in tail for x in r["finished"]) + sum(not f[5] for i, f in leaves_from
                                                                 if i not in tail_foreign))
    elsewhere = [(f[0], f[2]) for i, f in leaves_from if f[5] and i not in tail_foreign] if covered else None
    return triple, elsewhere


def _objective_tail(r, covered, trace):
    """(objective-only keys, objective-only foreign indices) of a trace row that
    splits (#79), or None: a row splits when an open objective-only leaf serves
    it, on this site or, on a row the installation trace covers, on another."""
    tail, tail_foreign = set(r.get("objective_only", ())), set(r.get("objective_only_foreign", ()))
    if r["layer"] == "CON" or not (any(x[0] in tail for x in (*r["light"], *r["held"]))
                                   or (covered and any(trace["foreign"][i][5] for i, _ in r["foreign"]
                                                       if i in tail_foreign))):
        return None
    return tail, tail_foreign


def summary_text(items, p, path, lanes, unest_site, unest_path, no_chain=SUMMARY_NO_CHAIN):
    """The schedule summary for plan `p`: worksite.js's compute(), step for step.
    `no_chain` is the summary without a chain (the page's texts.summary_no_chain).

    Plain loops, not sum(): Python's float sum is compensated, the script's is
    not, and the two must round the same values.
    """
    if not items:
        return ""
    on_path = set(path)
    end = busy = chain = crit = 0
    for item in items:
        start, finish, _ = p[item["key"]]
        a, b = start / HOURS_PER_DAY, finish / HOURS_PER_DAY
        end = max(end, b)
        busy += b - a
        if item["key"] in on_path:
            chain += b - a
            crit = max(crit, b)
    figures = {"lanes": _lanes_text(lanes), "end": _round(end), "even": _round(busy / lanes),
               "busy": _round(busy / (lanes * end) * 100)}
    if not on_path:
        # No chain: no chain figures (the script's same branch).
        text = no_chain.format(**figures)
        return text + (f" The plan {_includes(unest_site)}." if unest_site else "")
    text = SUMMARY.format(crit=_round(crit), chain=_round(chain), **figures)
    if unest_site:
        form = SUMMARY_UNEST_ONE if unest_site == 1 else SUMMARY_UNEST
        text += " The plan " + form.format(n=unest_site, m=unest_path) + "."
    return text


def _panel(data):
    """The report as lines: issue-less leaves as one count, held-out leaves by
    name, unestimated leaves as one line per est: class, naming at most
    UNESTIMATED_CAP of them."""
    held_at = {leaf.line: leaf.key for leaf in data.leaves if leaf.key in data.held_out}
    no_issue = sum(e.kind == "no_issue" for e in data.report)
    # By the leaf's own est: class, never by parsing the message.
    leaf_at = {leaf.line: leaf for leaf in data.leaves}
    unestimated = {}
    for entry in data.report:
        if entry.kind == "unestimated":
            leaf = leaf_at[entry.line]
            unestimated.setdefault(leaf.estimate.est_kind, []).append(leaf.key)
    lines, counted, grouped = [], False, set()
    for entry in data.report:
        if entry.kind == "no_issue":
            if not counted:
                lines.append(_count_line(no_issue, NO_ISSUE_LINE, NO_ISSUE_LINE_ONE))
                counted = True
        elif entry.kind == "unestimated":
            kind = leaf_at[entry.line].estimate.est_kind
            if kind not in grouped:
                keys = unestimated[kind]
                text = UNESTIMATED_LINE_ONE if len(keys) == 1 else UNESTIMATED_LINE
                listed = ", ".join(keys[:UNESTIMATED_CAP])
                if len(keys) > UNESTIMATED_CAP:
                    listed = UNESTIMATED_MORE.format(keys=listed, more=len(keys) - UNESTIMATED_CAP)
                lines.append(text.format(n=len(keys), what=UNEST_WHAT[kind], keys=listed))
                grouped.add(kind)
        elif entry.kind == "waits_on_cycle":
            lines.append(WAITS_LINE.format(line=entry.line, key=held_at[entry.line]))
        else:
            lines.append(entry.message)
    return lines


def _foreign(site, leaf, row_at):
    """The leaf's foreign entries, then each open ancestor row's, top-down."""
    if leaf.foreign_targets is not None:
        return [_waits_text(o) for o in leaf.foreign_targets]
    return [FOREIGN.format(raw=d.raw) for source in open_sources(leaf, row_at)
            for d in refs(source.meta, site) if d.kind == "foreign"]


def _waits_text(o):
    """A resolved foreign target's waits-on text (#68)."""
    if o.status == "open":
        return FOREIGN_OPEN.format(raw=o.raw, title=o.title, site=o.target_site)
    if o.status == "absent":
        return FOREIGN_ABSENT.format(raw=o.raw)
    return FOREIGN_UNRESOLVED.format(raw=o.raw, reason=o.reason)


def _fboxes(leaf):
    """[[site, issue, title, href, status, text], ...]: a resolved leaf's foreign boxes."""
    return [[o.target_site, o.target_issue, o.title, o.href, o.status, _waits_text(o)]
            for o in leaf.foreign_targets or ()]


def _tier_counts(tiers):
    """[[tier, count], ...] of the four named models (MODEL_CLASSES), in that order, from any
    source (#14). `inherit` and any other value get no row: the band shows them as text."""
    tiers = list(tiers)
    return [[t, tiers.count(t)] for t in MODEL_CLASSES if t in tiers]


def devagent_line(entry) -> str:
    """One of devagent's shown report entries as a panel line (#12)."""
    if entry.line is None:
        return DEVAGENT_LINE_BARE.format(kind=entry.kind, message=entry.message)
    return DEVAGENT_LINE.format(kind=entry.kind, line=entry.line, message=entry.message)


def page_model(site, data, *, default_unit_hours, inputs=None, trace=None, built=frozenset(),
               br_namespace=None, records=phases.NO_RECORDS, devagent=(), verification=None) -> dict:
    """The page's data for one site's parsed WBS.md.

    `inputs` is apply_inputs's result for the site; without it every leaf is
    on the default unit and no estimates file is named. `trace` is
    gantry.trace.page_trace's result (#20); None, as in a direct test
    render, draws no trace. `built` is the set of sites with a page in this
    build and `br_namespace` the installation's: with them a requirements
    row whose ID is another built site's links to its page (#21, links.id_href).
    `records` is the site's SiteRecords (#173): each leaf with an issue folder
    and checklist gets its workflow phase row, and a site whose records were
    not read gets RECORDS_LINE in its panel. phases.NO_RECORDS, the default
    for direct renders, gives every leaf no row; anything else raises
    TypeError. `devagent` is the site's shown entries of devagent's parse
    report (portfolio_json.DevagentEntry, #12): each is a panel line, after
    Gantry's own. gantry.build.render_site always passes it.
    `verification` is gantry.trace.page_verification's result (#74), stored as
    the model's `verification`; None draws no state.
    """
    if records is not phases.NO_RECORDS and not isinstance(records, SiteRecords):
        raise TypeError(f"page_model records must be SiteRecords or NO_RECORDS, not {type(records).__name__}")
    if inputs is not None:
        data = inputs.data
    source = inputs.estimates if inputs is not None else None
    work = scheduled(data)
    keys = [leaf.key for leaf in work]
    keyset = set(keys)
    links = [(a, b) for a, b in data.links if a in keyset and b in keyset]
    eff = priority.effective(work, links)
    net = network.build(keys, links, {leaf.key: leaf.epic for leaf in work})
    # A leaf whose only open dependencies are on another site: drawn in the
    # first column beside the network, never in it (#68).
    foreign_only = [leaf.key for leaf in work if leaf.foreign_targets and leaf.key not in net.slack]
    spans = {leaf.key: _span(leaf, default_unit_hours) for leaf in work}
    hours = {k: ((lo + hi) / 2, unest) for k, (lo, hi, unest) in spans.items()}
    totals = inputs.totals if inputs is not None else site_totals(work, default_unit_hours)
    wbs_index = {leaf.key: i for i, leaf in enumerate(data.leaves)}

    rows = {row.key: row for row in data.rows}
    epics = list(dict.fromkeys(row.key for row in data.rows if row.parent is None))
    used = {leaf.epic for leaf in work}
    lane_keys = [k for k in epics if k in used] + ([None] if None in used else [])
    lane_of = {k: i for i, k in enumerate(lane_keys)}

    preds = {k: [] for k in keys}
    for a, b in links:
        preds[b].append(a)
    items = [{"key": k, "hours": hours[k][0], "preds": preds[k], "eff_priority": eff[k],
              "wbs_index": wbs_index[k]} for k in keys]
    planned = schedule.plan(items, LANES_DEFAULT)
    starts = {k: v[0] for k, v in planned.items()}

    row_at = {row.outline: row for row in data.rows}
    leaves = []
    for leaf in work:
        k = leaf.key
        linked = k in net.slack
        tiers = leafbox.model_tiers(leaf.models)
        soon = (priority.rank(leaf.priority) <= 1 or leaf.state == "in_progress"
                or starts[k] < HORIZON_DAYS * HOURS_PER_DAY)
        wave_full = (linked and (net.slack[k] == 0 or soon)) or (k in foreign_only and soon)
        row = None if records is phases.NO_RECORDS else phases.leaf_row(records, leaf.issue)
        leaves.append({
            "key": k, "anchor": leaf_anchor(k), "issue": leaf.issue, "outline": leaf.outline, "title": leaf.title,
            "lane": lane_of[leaf.epic], "state": leaf.state, "sc": state_class(leaf.state),
            "mark": STATE_MARKS.get(leaf.state), "priority": render.meta_text(leaf.priority), "eff": eff[k],
            "prio_mark": _prio_mark(leaf),
            "hours": hours[k][0], "lo": spans[k][0], "hi": spans[k][1], "unestimated": hours[k][1],
            "source": leaf.estimate.source if leaf.estimate is not None else "default",
            "effort": leaf.estimate.effort if leaf.estimate is not None else None,
            "provenance": leaf.estimate.provenance if leaf.estimate is not None else None,
            "non_time": render.non_time_text(leaf.est), "linked": linked,
            "slack": net.slack[k] if linked else None,
            "sclass": slack_class(net.slack[k]) if linked else None,
            "es": net.es[k] if linked else 0 if k in foreign_only else None, "wave_full": wave_full,
            "models": tiers, "mc": [model_class(t) for t in tiers] if tiers else None,
            "flags": _flags(leaf), "meta": [[mk, render.meta_text(mv)] for mk, mv in leaf.meta.items()],
            "foreign": _foreign(site, leaf, row_at),
            "other_site": FLAG if leaf.waits_on_other_site else None, "fboxes": _fboxes(leaf),
            "preds": net.preds.get(k, []), "succs": net.succs.get(k, []),
            "phases": list(row.looks) if row is not None else None,
            "phases_why": row.why if row is not None else None,
        })

    lanes = []
    for key in lane_keys:
        mine = [leaf for leaf in leaves if leaf["lane"] == lane_of[key]]
        row = rows.get(key)
        tiers = [leaf["models"] or [None, None] for leaf in mine]
        lanes.append({
            "key": key,
            "name": row.title if row is not None else NO_EPIC,
            "tag": row.issue if row is not None and row.issue is not None else "",
            "open": len(mine), "unlinked": sum(not leaf["linked"] and leaf["key"] not in foreign_only
                                               for leaf in mine),
            "hours": sum(leaf["hours"] for leaf in mine),
            "unestimated": sum(leaf["unestimated"] for leaf in mine),
            "models": {"think": _tier_counts(t[0] for t in tiers), "check": _tier_counts(t[1] for t in tiers)},
        })

    chain, chain_total = network.heaviest_chain(net, {k: hours[k][0] for k in net.nodes})
    path = network.critical_chain(net)
    near = {}
    for k in net.nodes:
        if 0 < net.slack[k] <= 3:
            near.setdefault(net.slack[k], []).append(k)
    held = sum(leaf.state in HELD_STATES for leaf in work)
    unest = {k for k in keys if hours[k][1]}
    unest_path = sum(k in unest for k in path)
    traced = trace
    if trace is not None:
        foreign = {}
        for leaf, shown in zip(work, leaves):
            suffix = " " + NOT_CHECKED if leaf.foreign_targets is None else ""
            foreign[leaf.key] = [text + suffix for text in shown["foreign"]]
        # A full build (#21) covers the site's own rows: their foreign leaves serve them
        # too, open ones as reasons and finished ones in the finished count (D2).
        # A site not in the trace (one named like br_namespace among them) gets no foreign leaves.
        wide = trace["scope"] == "installation" and trace["in_trace"]
        own = {r["id"] for r in trace["requirements"]
               if (rid := parse_id(r["id"])) is not None and rid.namespace == site} if wide else set()
        serving, other_serving, gating, gating_elsewhere, tails = {}, {}, {}, {}, {}
        for r in trace["requirements"]:
            rid, covered = r["id"], r["id"] in own
            serving[rid], elsewhere = _row_serving(r, trace, covered)
            if covered:
                other_serving[rid] = elsewhere
            split = _objective_tail(r, covered, trace)
            if split is not None:
                tails[rid] = split[0]
                gating[rid], elsewhere = _row_serving(r, trace, covered, *split)
                if covered:
                    gating_elsewhere[rid] = elsewhere
        given = {"unestimated": unest, "links": data.links, "foreign": foreign, "sites_not_read": trace.get("not_read")}
        req_paths = build_paths(serving, items, other_serving=other_serving, **given)
        splits = split_paths(req_paths, build_paths(gating, items, other_serving=gating_elsewhere, **given), tails)

        def recorded(r):
            scope = trace["scope"] if r["id"] in own else "site"
            p = req_paths[r["id"]]
            split = splits.get(r["id"])
            return {**r, "path": _path_record(p, r["layer"], scope, items, planned),
                    "threshold_path": None if split is None else _threshold_record(split, p, r["layer"], scope,
                                                                                    items, planned)}

        traced = {**trace, "requirements": [recorded(r) for r in trace["requirements"]]}
    if source is None:
        estimates_line = None
    elif source.bad_date is not None:
        estimates_line = ESTIMATES_BAD_DATE.format(name=source.name, date=source.bad_date)
    elif source.date is None:
        estimates_line = ESTIMATES_UNDATED.format(name=source.name)
    else:
        estimates_line = ESTIMATES_LINE.format(name=source.name, date=source.date.isoformat())
    parts = [f"{e['quantity']:g} {unit} ({_count_line(e['leaves'], '{n} leaves', '1 leaf')})"
             for unit, e in totals.non_time.items()]
    empty = not data.leaves and not data.rows
    held_out = set(data.held_out)
    drawn = {*net.nodes, *foreign_only}
    # Each leaf the network does not draw anchors on an element of its own, in WBS order.
    anchors = {"schedule": [leaf_anchor(k) for k in keys if k not in drawn],
               "held": [leaf_anchor(leaf.key) for leaf in data.leaves if leaf.open and leaf.key in held_out]}
    finished = [{"key": leaf.key, "issue": leaf.issue, "title": leaf.title, "anchor": leaf_anchor(leaf.key)}
                for leaf in data.leaves if not leaf.open]
    no_chain = SUMMARY_NO_CHAIN_XSITE if foreign_only else SUMMARY_NO_CHAIN
    if items:
        status = None
    elif empty:
        status = NO_LEAVES
    else:
        # No items but an open leaf: every open leaf is held out.
        status = ALL_HELD if any(leaf.open for leaf in data.leaves) else NO_OPEN
    records_line = ([RECORDS_LINE.format(reason=records.reason)]
                    if records is not phases.NO_RECORDS and records.status != READ else [])
    panel = _panel(data) + [devagent_line(entry) for entry in devagent] + records_line
    return {
        "site": site,
        "empty": empty,
        "status": status,
        "lanes": lanes,
        "lanes_default": LANES_DEFAULT,
        "lanes_max": LANES_MAX,
        "hours_per_day": HOURS_PER_DAY,
        "leaves": leaves,
        "anchors": anchors,
        "finished": finished,
        "finish_day": plan_finish_day(items, planned),
        "schedule": {"items": items},
        "network": {
            "nodes": list(net.nodes),
            "edges": [{"u": u, "v": v, "cross": (u, v) in net.cross, "crit": (u, v) in net.crit_edges}
                      for u, v in net.edges],
            "links": len(links),
            "length": net.length,
            "foreign_only": foreign_only,
            "critical": list(net.critical),
            "path": list(path),
            "near": [[s, near[s]] for s in sorted(near)],
            "heaviest": {"keys": list(chain), "hours": chain_total, "same": bool(path) and chain == path},
        },
        "panel": panel,
        # Whether nothing is missing or unreadable: every panel line is informational (#14).
        "all_clear": not devagent and not records_line and all(e.kind in INFORMATIONAL for e in data.report),
        "summary": summary_text(items, planned, path, LANES_DEFAULT, totals.unestimated_count,
                                unest_path, no_chain),
        "unestimated": {"site": totals.unestimated_count, "heaviest": sum(k in unest for k in chain),
                        "path": unest_path},
        "totals": {"hours": totals.hours, "hours_lo": totals.hours_lo, "hours_hi": totals.hours_hi,
                   "unestimated_count": totals.unestimated_count,
                   "non_time": [[unit, e["quantity"], e["leaves"]] for unit, e in totals.non_time.items()]},
        "estimates": None if source is None else {
            "name": source.name, "date": source.date.isoformat() if source.date is not None else None},
        "notes": {
            "estimates": estimates_line,
            "non_time": NON_TIME_LINE.format(parts="; ".join(parts)) if parts else None,
            "no_tiers": None if has_tiers(work) else NO_TIERS,
            "stuck": _count_line(held, STUCK_LINE, STUCK_LINE_ONE) if held else None,
        },
        "texts": {"label": SCHEDULE_LABEL, "chain": CHAIN_LINE, "capacity": CAPACITY_LINE,
                  "includes": INCLUDES, "includes_one": INCLUDES_ONE, "dates": DATES, "dates_one": DATES_ONE,
                  "summary": SUMMARY, "summary_no_chain": no_chain, "summary_unest": SUMMARY_UNEST,
                  "summary_unest_one": SUMMARY_UNEST_ONE, "satisfies": SATISFIES, "lit": LIT,
                  "slack_none": SLACK_NONE, "path_end": PATH_END, "path_incomplete": PATH_INCOMPLETE,
                  "path_direct": PATH_MARKS["direct"], "path_indirect": PATH_MARKS["indirect"],
                  "path_upstream": PATH_MARKS["upstream"], "mark_chain": PATH_MARK_CHAIN,
                  "path_end_t": PATH_T_END, "section_t": PATH_SECTION_T, "section_o": PATH_SECTION_O,
                  "mark_objective": PATH_MARK_OBJECTIVE,
                  "no_issue_id": NO_ISSUE_ID, "crit_path": CRIT_ON_PATH, "crit_other": CRIT_OFF_PATH,
                  "pinned": PINNED, "pin_status": PIN_STATUS, "unpin": UNPIN, "unpinned": UNPINNED},
        "trace": traced,
        # [[row id, href], ...]: the requirements rows that link to another built site's page (#21).
        "req_links": [[r["id"], href] for r in (trace or {}).get("requirements", ())
                      if (rid := parse_id(r["id"])) is not None
                      and (href := id_href(rid, site, built, br_namespace)) is not None],
        # The site's verification states and report (#74); None without evidence.
        "verification": verification,
    }


# --- the page --------------------------------------------------------------------

DASH = "\u2013"
DOT = " \u00b7 "
# A .lim-val character's width in viewBox units (13px monospace), to keep a value inside the figure.
VAL_CHAR_WIDTH = 7.8
ARROW = " \u2192 "
# The network's geometry, in SVG units: the label gutter, a column, a box, a
# row, a lane's padding, the header and the model band.
GUT, COLW, BW, BH, ROWH, PAD, TOP, BAND = 204, 170, 152, 78, 92, 14, 46, 17
# The workflow phase row's top, below the box's top (#173): under the second
# title line, above the model band; every box is this tall, row or not.
PH_DY = 48
# A box on another site (#68): its height, its row and its cuts. Each takes a
# row of its own below its lane's leaf rows, in its waiting leaf's column.
FBH, FROWH, FID_MAX, FTITLE_MAX = 36, 46, 22, 25
# A box's link runs up the gap left of its column, one line per waiting leaf:
# FGAP apart, at most FLINES of them before they share the outermost.
FGAP, FLINES = 3, 5
# A chip row sits in the ROWH - BH gap under its box (#20). CHIP_FONT is the
# CSS .chip-t font size in px (a test holds the pair); a monospace character
# is taken as 0.6 of it, so a row's width is known here.
CHIP_FONT = 8
CHIP_CHAR_W = 0.6 * CHIP_FONT
CHIP_CHARS = 12  # a label's budget; the full ID is the chip's title
CHIP_PAD, CHIP_GAP, CHIP_H, CHIP_DY = 3, 3, 10, 2
# A circle's area is its hours up to DOT_MAX_HOURS (#116); a larger leaf is drawn at that
# size and ringed. 3 * sqrt(100) + 4 (the req-chain stroke's outer half) = 34 <=
# (ROWH + BH / 2 - 6) - (BH + CHIP_DY + CHIP_H) = 35, so a circle, selected or not,
# stays below the chip row of the box above it.
DOT_MAX_HOURS = 100
DOT_CAP_INSET = 4  # the ring's radius below the circle's
DOT_CAP_LEGEND = f"over {DOT_MAX_HOURS} h, drawn at {DOT_MAX_HOURS} h"
UNSAFE_SCRIPT_RE = re.compile(r"</script|<!--", re.IGNORECASE)


def _script(name):
    text = render.asset(name)
    # Either would end or bend the inline script that holds it.
    if UNSAFE_SCRIPT_RE.search(text):
        raise ValueError(f"{name} must not hold </script or <!--")
    return Markup(text)


_n = render.num  # an SVG number: one decimal, none when whole
# A no-tier circle's slash, top-left to bottom-right, ends at this fraction of r on each axis (#106).
NO_TIER_SLASH = 0.7
# The cross-site corner mark (#106): a right triangle of side XMARK_BOX in a
# box's top-right corner, clear of the hours and the outgoing link; on a
# circle, side XMARK_DOT, its hypotenuse's midpoint on the up-right ray at
# max(r, 3) + XMARK_GAP, outside the 4-unit req-chain stroke.
XMARK_BOX, XMARK_DOT, XMARK_GAP = 12, 6, 4.5


def _h(hours):
    return f"{hours:g} h"


def _text(cls, x, y, value, anchor=None):
    extra = f' text-anchor="{anchor}"' if anchor else ""
    return f'<text class="{cls}" x="{_n(x)}" y="{_n(y)}"{extra}>{esc(value)}</text>'


def _triangle(px, py, side):
    """The mark's path: right angle at (px, py), legs running left and down."""
    return f'<path class="xmark" d="M{_n(px - side)},{_n(py)} L{_n(px)},{_n(py)} L{_n(px)},{_n(py + side)} Z"/>'


def _xmark_box(x, yy):
    return _triangle(x + BW, yy, XMARK_BOX)


def _xmark_dot(cx, cy, r):
    d = (max(r, 3) + XMARK_GAP) * math.sqrt(0.5)
    return _triangle(cx + d + XMARK_DOT / 2, cy - d - XMARK_DOT / 2, XMARK_DOT)


def _layout(nodes, es, lane_of, preds):
    """Each node's row in its lane, near the rows of its same-lane predecessors."""
    index = {n: i for i, n in enumerate(nodes)}
    cells = {}
    for n in nodes:
        cells.setdefault((es[n], lane_of[n]), []).append(n)
    row = {}
    for (_, lane), group in sorted(cells.items()):
        def want(n, lane=lane):
            same = [row[p] for p in preds[n] if lane_of[p] == lane and p in row]
            return sum(same) / len(same) if same else 99 + index[n] / 1000
        taken = set()
        for n in sorted(group, key=want):
            w = want(n)
            target = 0 if w >= 99 else round(w)
            r = min((r for r in range(len(group) + target + 1) if r not in taken),
                    key=lambda r: (abs(r - target), r))
            taken.add(r)
            row[n] = r
    return row


def _tier_rows(lane):
    """[(tier, think count, check count)], in MODEL_CLASSES order."""
    think, check = dict(lane["models"]["think"]), dict(lane["models"]["check"])
    return [(t, think.get(t, 0), check.get(t, 0)) for t in MODEL_CLASSES if t in think or t in check]


def _lane_label(lane, top, tiers_shown):
    """(svg parts, height) of a lane's label: name, counts and its model table."""
    full = " ".join(s for s in (lane["tag"], lane["name"]) if s)
    out = [f'<g class="lane-label" data-unestimated="{lane["unestimated"]}">', f"<title>{esc(full)}</title>"]
    ty = top + PAD + 13
    if lane["tag"]:
        out.append(_text("lane-num", 14, ty, _cut(lane["tag"], 24)))
    names = _wrap(lane["name"], 24, 2)
    for j, ln in enumerate(names):
        out.append(_text("lane-name", 14, ty + 16 + j * 14, ln))
    y = ty + 16 + len(names) * 14 + 4
    out.append(_text("lane-free", 14, y, f"{lane['open']} open{DOT}{_h(lane['hours'])}"))
    if lane["unestimated"]:
        y += 14
        out.append(_text("lane-free", 14, y, _includes(lane["unestimated"])))
    # A lane with no named model to count draws no table, header and rule included (#14).
    if tiers_shown and (lane["models"]["think"] or lane["models"]["check"]):
        y += 18
        out += [_text("mt-h", 14, y, "model"), _text("mt-h", 136, y, "think", "end"),
                _text("mt-h", 184, y, "check", "end"),
                f'<line class="mt-rule" x1="14" y1="{_n(y + 4)}" x2="186" y2="{_n(y + 4)}"/>']
        y += 3
        for tier, think, check in _tier_rows(lane):
            y += 14
            out.append(f'<g class="mt-row"><title>{esc(tier)}</title>'
                       f'<rect class="mt-sw {model_class(tier)}" x="14" y="{_n(y - 9)}" width="10" height="10"/>')
            out.append(_text("mt-m", 30, y, _cut(tier, 12)))
            for count, x in ((think, 136), (check, 184)):
                out.append(_text("mt-v" if count else "mt-v zero", x, y, count or DASH, "end"))
            out.append("</g>")
    if lane["unlinked"]:
        y += 18
        out.append(_text("lane-free", 14, y, f"+{lane['unlinked']} unlinked"))
    out.append("</g>")
    return out, y + 12 - top


def _paths(cls, data, d_all, d_wave, marker):
    """One path, or an e-all/e-wave pair when the two modes draw it apart."""
    forms = [("", d_all)] if d_all == d_wave else [(" e-all", d_all), (" e-wave", d_wave)]
    return [f'<path class="{cls}{extra}" {data} d="{d}" marker-end="url(#{marker})"/>' for extra, d in forms]


def _network_svg(m):
    leaves = {leaf["key"]: leaf for leaf in m["leaves"]}
    net = m["network"]
    # The network's nodes, then the leaves that wait only on another site (#68).
    nodes = net["nodes"] + net["foreign_only"]
    chip_ids = dict(m["trace"]["leaves"]) if m["trace"] is not None else {}
    es = {n: leaves[n]["es"] for n in nodes}
    lane_of = {n: leaves[n]["lane"] for n in nodes}
    row = _layout(nodes, es, lane_of, {n: leaves[n]["preds"] for n in nodes})
    tiers_shown = m["notes"]["no_tiers"] is None
    length = net["length"]
    columns = max(length, 1 if net["foreign_only"] else 0)
    W = GUT + max(columns, 1) * COLW + 8
    # Each foreign box: (lane, its waiting leaf, the box), by the leaf's column and row.
    fboxes = [(lane_of[n], n, box) for n in sorted(nodes, key=lambda n: (es[n], row[n]))
              for box in leaves[n]["fboxes"]]

    # The (lane, row) pairs that carry a chip row (#116): a lane's last such row gets its room.
    chip_rows = {(lane_of[n], row[n]) for n in nodes if chip_ids.get(n)}
    lane_parts, lane_top, lane_used, y = [], {}, {}, TOP
    for li, lane in enumerate(m["lanes"]):
        label, label_h = _lane_label(lane, y, tiers_shown)
        used = max([row[n] + 1 for n in nodes if lane_of[n] == li], default=1)
        boxes = sum(b[0] == li for b in fboxes)
        content = used * ROWH - (ROWH - BH) if not boxes else used * ROWH + boxes * FROWH - (FROWH - FBH)
        if not boxes and (li, used - 1) in chip_rows:
            content += CHIP_DY + CHIP_H  # the last row's chips stay inside the lane
        h = max(PAD * 2 + content, label_h)
        alt = " alt" if li % 2 else ""
        lane_parts.append(f'<rect class="lane{alt}" x="0" y="{_n(y - 4)}" width="{W}" height="{_n(h + 4)}"/>')
        lane_parts += label
        lane_top[li] = y
        lane_used[li] = used
        y += h
    H = y + 8

    pos = {n: (GUT + es[n] * COLW + (COLW - BW) / 2, lane_top[lane_of[n]] + PAD + row[n] * ROWH) for n in nodes}
    compact = {n for n in nodes if not leaves[n]["wave_full"]}
    radius = {n: 3.0 * math.sqrt(min(leaves[n]["hours"], DOT_MAX_HOURS)) for n in nodes}

    def centre(n):
        x, yy = pos[n]
        return x + BW / 2, yy + BH / 2 - 6

    def anchor(n, side, mode):
        if mode == "wave" and n in compact:
            cx, cy = centre(n)
            return (cx + radius[n], cy) if side == "out" else (cx - radius[n] - 2, cy)
        x, yy = pos[n]
        return (x + BW, yy + (BH - BAND) / 2) if side == "out" else (x - 2, yy + (BH - BAND) / 2)

    def curve(u, v, mode):
        x1, y1 = anchor(u, "out", mode)
        x2, y2 = anchor(v, "in", mode)
        c = max(30, (x2 - x1) * 0.5)
        return f"M{x1:.1f},{y1:.1f} C{x1 + c:.1f},{y1:.1f} {x2 - c:.1f},{y2:.1f} {x2:.1f},{y2:.1f}"

    out = [f'<svg class="net mode-wave" data-control="network-detail" data-control-items viewBox="0 0 {W} {_n(H)}" '
           f'width="{W}" height="{_n(H)}" role="img" aria-label="Dependency network of the open leaves">', "<defs>"]
    for cls in ("arrow", "arrow-crit", "arrow-cross") + (("arrow-foreign",) if fboxes else ()):
        out.append(f'<marker id="{cls}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'orient="auto-start-reverse"><path class="{cls}" d="M0,1 L10,5 L0,9 z"/></marker>')
    out.append("</defs>")
    out += lane_parts
    out.append(_text("col-cap", 14, 26, "earliest slot"))
    for c in range(columns):
        out.append(_text("col-num", GUT + c * COLW + COLW / 2, 26, c + 1, "middle"))
        out.append(f'<line class="col-rule" x1="{GUT + c * COLW}" y1="34" x2="{GUT + c * COLW}" y2="{_n(H)}"/>')

    out.append('<g class="edges">')
    for e in net["edges"]:
        u, v = e["u"], e["v"]
        cls = "edge" + (" crit" if e["crit"] else "") + (" cross" if e["cross"] else "")
        mk = "arrow-crit" if e["crit"] else "arrow-cross" if e["cross"] else "arrow"
        out += _paths(cls, f'data-u="{esc(u)}" data-v="{esc(v)}"', curve(u, v, "all"), curve(u, v, "wave"), mk)
    box_at, in_lane, line_of = [], {}, {}
    for li, n, box in fboxes:
        j = in_lane[li] = in_lane.get(li, -1) + 1
        bx, by = pos[n][0], lane_top[li] + PAD + lane_used[li] * ROWH + j * FROWH
        box_at.append((bx, by, n, box))
        # From the box's left side, up the gap left of the column, into the
        # leaf's left side: clear of every other box in the column (#68).
        if n not in line_of:
            line_of[n] = sum(lane_of[o] == li and es[o] == es[n] for o in line_of)
        mx = bx - FGAP * (1 + min(line_of[n], FLINES - 1))
        x, yy = pos[n]
        ends = {"all": (x - 2, yy + BH - 8)}
        if n in compact:
            cx, cy = centre(n)
            ends["wave"] = (cx - radius[n] * 0.87 - 2, cy + radius[n] / 2)
        else:
            ends["wave"] = ends["all"]
        sy = by + FBH / 2
        d_all, d_wave = (f"M{bx:.1f},{sy:.1f} L{mx:.1f},{sy:.1f} L{mx:.1f},{ey:.1f} L{ex:.1f},{ey:.1f}"
                         for ex, ey in (ends["all"], ends["wave"]))
        out += _paths("fedge", f'data-v="{esc(n)}"', d_all, d_wave, "arrow-foreign")
    out.append("</g>")

    for n in nodes:
        leaf, (x, yy) = leaves[n], pos[n]
        classes = ["node", *leafbox.box_classes(leaf["sclass"], leaf["sc"], leaf["unestimated"],
                                                leaf["other_site"] is not None, ["compact"] if n in compact else [])]
        out.append(f'<g class="{" ".join(classes)}" id="{esc(leaf["anchor"])}" data-item="{esc(n)}" tabindex="0">')
        tip = f"{n} {leaf['title']}"
        if leaf["priority"] is not None:
            tip += f"{DOT}priority {leaf['priority']}"
        if leaf["mark"] is not None:
            tip += f"{DOT}{leaf['mark']}"
        if leaf["unestimated"]:
            tip += f"{DOT}unestimated"
        if leaf["other_site"] is not None:
            tip += f"{DOT}{leaf['other_site']}"
        out.append(f"<title>{esc(tip)}</title>")
        mc = leaf["mc"]
        if n in compact:
            cx, cy = centre(n)
            r = radius[n]
            tier = mc[0] if mc else render.MODEL_NONE
            form = [f'<g class="dot-form"><circle class="dot {tier}" cx="{_n(cx)}" cy="{_n(cy)}" r="{_n(r)}"/>']
            if leaf["hours"] > DOT_MAX_HOURS:
                form.append(f'<circle class="dot-cap" cx="{_n(cx)}" cy="{_n(cy)}" r="{_n(r - DOT_CAP_INSET)}"/>')
            if tier == render.MODEL_NONE:
                k = NO_TIER_SLASH * r
                form.append(f'<line class="dot-none" x1="{_n(cx - k)}" y1="{_n(cy - k)}" x2="{_n(cx + k)}" y2="{_n(cy + k)}"/>')
            form.append(_text("dot-l", cx, cy + r + 12, _cut(n, 14), "middle"))
            if leaf["other_site"] is not None:
                form.append(_xmark_dot(cx, cy, r))
            out.append("".join(form) + "</g>")
        out.append('<g class="full-form">')
        if leaf["phases"] is not None:
            # The full box's own tooltip states its row; the compact form keeps the node's.
            row = phases.PhaseRow(tuple(leaf["phases"]), leaf["phases_why"])
            out.append(f"<title>{esc(tip + DOT + leafbox.phase_text(row))}</title>")
        out.append(f'<rect class="box" x="{_n(x)}" y="{_n(yy)}" width="{BW}" height="{BH}" rx="3"/>')
        b = leafbox.box(n, leaf["priority"], leaf["title"], leaf["models"])
        out.append(_text("nid", x + 8, yy + 15, b.key))
        meta = ([b.priority] if b.priority is not None else []) + [_h(leaf["hours"])]
        out.append(_text("nmeta", x + BW - 8, yy + 15, DOT.join(meta), "end"))
        for j, ln in enumerate(b.title_lines):
            out.append(_text("ntitle", x + 8, yy + 30 + j * 12.5, ln))
        if leaf["phases"] is not None:
            out += leafbox.phase_row(leaf["phases"], x + 8, yy + PH_DY)
        if b.band:
            by, half = yy + BH - BAND, BW / 2
            for k, (text, cls) in enumerate(b.band):
                bx = x + k * half
                out.append(f'<rect class="band {cls}" x="{_n(bx)}" y="{_n(by)}" width="{_n(half)}" height="{BAND}"/>')
                out.append(_text(f"band-t {cls}", bx + half / 2, by + 12, text, "middle"))
            out.append(f'<line class="band-split" x1="{_n(x + half)}" y1="{_n(by)}" x2="{_n(x + half)}" y2="{_n(yy + BH)}"/>')
        out.append(f'<rect class="outline" x="{_n(x)}" y="{_n(yy)}" width="{BW}" height="{BH}" rx="3"/>')
        if leaf["other_site"] is not None:
            out.append(_xmark_box(x, yy))
        out += _chips(chip_ids.get(n, []), x, yy)
        out.append("</g></g>")
    for bx, by, n, (site, issue, title, href, status, text) in box_at:
        out.append(f'<a class="fbox fbox-open" href="{esc(href)}">' if href is not None else '<g class="fbox fbox-none">')
        out.append(f"<title>{esc(FBOX_TIP.format(key=n, text=text))}</title>")
        out.append(f'<rect class="fb" x="{_n(bx)}" y="{_n(by)}" width="{BW}" height="{FBH}" rx="3"/>')
        out.append(_text("fid", bx + 8, by + 14, _cut(f"{site}:{issue}", FID_MAX)))
        out.append(_text("ftitle", bx + 8, by + 28, _cut(title, FTITLE_MAX) if title is not None else FBOX_LINE[status]))
        out.append("</a>" if href is not None else "</g>")
    out.append("</svg>")
    return Markup("\n".join(out))


def _limits_svg(m):
    """(svg, caption) of the Two-limits figure, the prototype's geometry (#10).

    The chain row sums the named critical chain, the total row the scheduled
    leaves; each row's value carries its N and, above 0, a note below its bar.
    """
    leaves = {leaf["key"]: leaf for leaf in m["leaves"]}
    path = m["network"]["path"]
    ch_lo = sum(leaves[k]["lo"] for k in path)
    ch_hi = sum(leaves[k]["hi"] for k in path)
    tot = m["totals"]
    tot_lo, tot_hi = tot["hours_lo"], tot["hours_hi"]
    scale = 560 / tot_hi if tot_hi > 0 else 0
    unest = m["unestimated"]
    xsite = bool(m["network"]["foreign_only"])
    dy = 0
    if path:
        out = [_text("lim-label", 0, 30, f"Critical chain ({_count_line(len(path), '{n} leaves', '1 leaf')})"),
               f'<rect class="bar-crit" x="190" y="16" width="{_n(ch_lo * scale)}" height="20"/>',
               f'<rect class="bar-crit span" x="{_n(190 + ch_lo * scale)}" y="16" '
               f'width="{_n((ch_hi - ch_lo) * scale)}" height="20"/>',
               f'<g data-unestimated="{unest["path"]}">']
        value, x = f"{ch_lo:g}{DASH}{ch_hi:g} h", 190 + ch_hi * scale + 8
        if x + VAL_CHAR_WIDTH * len(value) <= 760:
            out.append(_text("lim-val", x, 31, value))
        else:
            # Past the figure's edge (a chain near the whole total): under the bar's end, as the total row's.
            out.append(_text("lim-val", 750, 52, value, "end"))
            dy += 16
    else:
        # No chain: the row says so and draws no bar.
        out = [_text("lim-label", 0, 30, "Critical chain"), '<g data-unestimated="0">',
               _text("lim-val", 190, 31, NO_CHAIN_XSITE if xsite else NO_CHAIN)]
    if unest["path"]:
        out.append(_text("lim-note", 190, 52 + dy, _includes(unest["path"])))
        dy += 16
    out.append("</g>")
    n = len(m["schedule"]["items"])
    out += [_text("lim-label", 0, 78 + dy, _count_line(n, "All {n} scheduled leaves", "The 1 scheduled leaf")),
            f'<rect class="bar-open" x="190" y="{64 + dy}" width="{_n(tot_lo * scale)}" height="20"/>',
            f'<rect class="bar-open span" x="{_n(190 + tot_lo * scale)}" y="{64 + dy}" '
            f'width="{_n((tot_hi - tot_lo) * scale)}" height="20"/>',
            f'<g data-unestimated="{unest["site"]}">',
            _text("lim-val", 750, 102 + dy, f"{tot_lo:g}{DASH}{tot_hi:g} h", "end")]
    if unest["site"]:
        out.append(_text("lim-note", 750, 118 + dy, _includes(unest["site"]), "end"))
        dy += 16
    out += ["</g>",
            f'<line class="lim-axis" x1="190" y1="{110 + dy}" x2="750" y2="{110 + dy}"/>',
            _text("lim-note", 190, 128 + dy, "agent-hours; solid to the low estimate, pale to the high one")]
    label = (f"The critical chain is {ch_lo:g} to {ch_hi:g} agent-hours; all open work is {tot_lo:g} to "
             f"{tot_hi:g} agent-hours." if path else
             f"There is no critical chain; all open work is {tot_lo:g} to {tot_hi:g} agent-hours.")
    svg = (f'<svg viewBox="0 0 760 {136 + dy}" role="img" aria-label="{esc(label)}">' + "".join(out) + "</svg>")
    days = {"hpd": HOURS_PER_DAY, "c": _round(tot_lo / HOURS_PER_DAY), "d": _round(tot_hi / HOURS_PER_DAY)}
    if path:
        caption = LIMITS_CAPTION.format(a=_round(ch_lo / HOURS_PER_DAY), b=_round(ch_hi / HOURS_PER_DAY), **days)
    else:
        caption = (LIMITS_CAPTION_NO_CHAIN_XSITE if xsite else LIMITS_CAPTION_NO_CHAIN).format(**days)
    if unest["site"]:
        caption += f" The total {_includes(unest['site'])}."
    return Markup(svg), caption


def _note(text):
    return Markup(f'<p class="note">{esc(text)}</p>') if text else Markup("")


def _mono(keys, sep=", "):
    return Markup(sep.join(f'<span class="mono">{esc(k)}</span>' for k in keys))


def _chain_line(net):
    """The named chain, then the critical leaves it leaves out (#107)."""
    chain = _mono(net["path"], ARROW) or "none"
    others = [k for k in net["critical"] if k not in net["path"]]
    if not others:
        return chain
    return Markup(f"{chain} {esc(CHAIN_OTHERS).format(keys=_mono(others))}")


def _anchors(anchors):
    """Empty static spans, one per anchor: a link lands on the heading that holds them."""
    return Markup("".join(f'<span class="anchor" id="{esc(a)}"></span>' for a in anchors))


def _leaf_line(key, issue, title):
    return f"{_mono([key])}{DOT}{esc(issue if issue is not None else NO_ISSUE_ID)}{DOT}{esc(title)}"


def _finished(m):
    if not m["finished"]:
        return Markup(f"<p>{esc(NO_FINISHED)}</p>")
    lines = "".join(f'<li id="{esc(f["anchor"])}">{_leaf_line(f["key"], f["issue"], f["title"])}</li>'
                    for f in m["finished"])
    return Markup(f'<ul class="panel finished">{lines}</ul>')


# --- the trace (#20) ---------------------------------------------------------------


def scope_qualifier(scope, not_read=None) -> str:
    """What qualifies an unserved count, from the report's scope and, in a full
    build, the sites not read (#21): "" when nothing does, "not counted: <sites>",
    or the scope's text. An unknown scope is named, never a KeyError, and an
    empty list never leaves a dangling "not counted: ". The worksite page's
    label and the traceability matrix's Served head (#73) share it."""
    if scope == "installation":
        return UNSERVED_NOT_COUNTED.format(sites=", ".join(not_read)) if not_read else ""
    return UNSERVED_SCOPES.get(scope, UNSERVED_SCOPE_OTHER.format(scope=scope))


def unserved_label(scope, not_read=None):
    """The unserved category's label: its name, then scope_qualifier's text in brackets when there is one."""
    label = TRACE_LABELS["unserved"]
    qualifier = scope_qualifier(scope, not_read)
    return f"{label} ({qualifier})" if qualifier else label


def _chip_label(label):
    """A chip's label within CHIP_CHARS. A long one keeps its code and number
    whole and shortens its namespace, so two IDs of one namespace stay apart.
    A code and number of 10 or more characters is cut plainly, and two
    namespaces sharing a prefix can read alike: the chip's title has the ID."""
    if len(label) <= CHIP_CHARS:
        return label
    namespace, colon, tail = label.rpartition(":")
    keep = CHIP_CHARS - len(tail) - 2  # the ellipsis and the colon
    if not colon or keep < 1:
        return _cut(label, CHIP_CHARS)
    return namespace[:keep] + ELLIPSIS + ":" + tail


def _chips(ids, x, y):
    """The chip row in the gap under a box at (x, y): up to CHIPS_MAX chips
    that fit in its width, then CHIP_MORE for the rest."""
    out, cx, right = [], x, x + BW
    top = y + BH + CHIP_DY
    base = top + CHIP_H - 2.5
    for i, (rid, label) in enumerate(ids[:CHIPS_MAX]):
        text = _chip_label(label)
        w = len(text) * CHIP_CHAR_W + 2 * CHIP_PAD
        rest = len(ids) - i - 1
        reserve = len(CHIP_MORE.format(n=rest)) * CHIP_CHAR_W + CHIP_GAP if rest else 0
        if cx + w + reserve > right:
            break
        out.append(f'<g class="chip" data-req="{esc(rid)}" tabindex="0" role="button" aria-pressed="false">'
                   f"<title>{esc(rid)}</title>"
                   f'<rect class="chip-box" x="{_n(cx)}" y="{_n(top)}" width="{_n(w)}" height="{CHIP_H}" rx="2"/>'
                   + _text("chip-t", cx + CHIP_PAD, base, text) + "</g>")
        cx += w + CHIP_GAP
    if len(out) < len(ids):
        out.append(_text("chip-more", cx, base, CHIP_MORE.format(n=len(ids) - len(out))))
    return out


def _test_line(classname, name, outcome, file):
    """A linked test as one line (#74): its parts joined by DOT, an empty classname or name left out."""
    return DOT.join(esc(part) for part in (classname, name, outcome, file) if part)


def _run_line(f):
    """A results file's run facts as one line (#74), from a `files` record."""
    file, _site, time, source, commit = f
    commit = NO_COMMIT if commit is None else COMMIT.format(commit=commit)
    if time is None:
        return esc(RUN_NO_TIME.format(file=file, commit=commit))
    return esc(RUN_LINE.format(file=file, time=time, zone=RUN_ZONES.get(source, ""), commit=commit))


def _req_row(r, href=None, vrow=None, runs=None):
    """One requirements row: #20's control, link and detail; with `vrow`, its
    `verification` record (#74), the state, notes and the linked-tests detail,
    whose run lines come from `runs`, {file: its run line} in `files` order."""
    rid = esc(r["id"])
    text = f" {esc(r['text'])}" if r["text"] is not None else ""
    out = (f'<li class="req" data-req="{rid}"><button type="button" class="req-row" data-control="requirement" '
           f'data-value="{rid}" aria-pressed="false"><span class="mono">{esc(r["label"])}</span>{text} '
           f'<span class="req-count">{esc(r["counts"])}</span></button>')
    if href is not None:
        # The ID is another built site's (#21): a link to its page, after the control, never inside it.
        out += f' <a href="{esc(href)}">{esc(parse_id(r["id"]).namespace)}</a>'
    if vrow is not None:
        _, state, notes, contribution, _ = vrow
        out += f' <span class="req-state">{esc(STATE_WORDS[state])}</span>'
        parts = [*notes, *([CONTRIBUTION.format(via=contribution[0], text=contribution[1])] if contribution else [])]
        if parts:
            out += f'<span class="req-notes">{"".join(DOT + esc(part) for part in parts)}</span>'
    rows = [(row, ROW_HELD) for row in r["held"]] + [(row, ROW_FINISHED) for row in r["finished"]]
    if rows:
        lines = "".join(f"<li>{_leaf_line(key, issue, title)}{DOT}{esc(what)}</li>"
                        for (key, issue, title, _), what in rows)
        out += (f'<button type="button" class="req-more" data-control="requirement-detail" data-value="{rid}" '
                f'aria-expanded="false">{esc(ROW_DETAIL)}</button><ul class="req-detail gone">{lines}</ul>')
    if vrow is not None and vrow[4]:
        named = {test[3] for test in vrow[4]}
        lines = [_test_line(*test) for test in vrow[4]] + [line for file, line in runs.items() if file in named]
        out += (f'<button type="button" class="req-tests-more" data-control="requirement-tests" data-value="{rid}" '
                f'aria-expanded="false">{esc(TESTS_DETAIL)}</button><ul class="req-tests gone">'
                + "".join(f"<li>{line}</li>" for line in lines) + "</ul>")
    return out + "</li>"


def _decided(verify):
    return verify is not None and verify["decided"]


def _requirements(trace, links=(), verify=None):
    """The requirements panel: on a site in the trace, or one whose leaves name an
    ID that resolves and a leaf serves (#116). `links` is the model's req_links;
    `verify` its `verification`, whose rows add each row's state (#74)."""
    if trace is None or not (trace["in_trace"] or trace["requirements"]):
        return Markup("")
    groups, hrefs = {}, dict(map(tuple, links))
    decided = _decided(verify)
    vrows = {row[0]: row for row in verify["rows"]} if decided else {}
    runs = {f[0]: _run_line(f) for f in verify["files"]} if decided else {}
    for r in trace["requirements"]:
        groups.setdefault(r["layer"], []).append(r)
    parts = [f'<section class="prose" id="requirements"><h2>{esc(REQUIREMENTS_HEADING)}</h2>'
             f'<p class="label">{esc(SELECT_NOTE)}</p><p class="label">{esc(PATH_NOTE)}</p>']
    for layer, rows in groups.items():
        parts.append(f'<h3>{esc(LAYER_HEADINGS[layer])}</h3><ul class="panel reqs">'
                     + "".join(_req_row(r, hrefs.get(r["id"]), vrows.get(r["id"]), runs) for r in rows) + "</ul>")
    # The path box (#77): after the lists, so selecting never moves a row; the script fills it.
    parts.append('<div class="req-path gone" id="req-path"></div>')
    return Markup("".join(parts) + "</section>")


def _served_elsewhere(trace):
    """The "Served from other sites" panel (#21): each foreign leaf, in the
    trace's order (config, then WBS.md), when the trace has any."""
    if trace is None or not trace.get("foreign"):
        return Markup("")
    items = []
    for i, (site, _key, issue, title, state, is_open, ids, href) in enumerate(trace["foreign"]):
        head = f"{esc(site)}{DOT}{esc(issue if issue is not None else NO_ISSUE_ID)}{DOT}{esc(title)}"
        if href is not None:
            head = f'<a href="{esc(href)}">{head}</a>'
        word = STATE_MARKS.get(state) or (XSITE_OPEN if is_open else ROW_FINISHED)
        names = ", ".join(f'<a href="{esc(link)}">{esc(label)}</a>' if link is not None
                          else _mono([label]) for _rid, label, link in ids)
        items.append(f'<li class="xleaf" data-item="{i}">{head}{DOT}{esc(word)}{DOT}{names}</li>')
    return Markup(f'<section class="prose" id="served-elsewhere"><h2>{esc(XSITE_HEADING)}</h2>'
                  f'<ul class="panel xsite">{"".join(items)}</ul></section>')


def _trace_item(name, item):
    if name == "unserved":
        return esc(item[1])
    if name == "untraced":
        return f"{_mono([item[0]])}{DOT}{esc(item[1])}"
    source, line, message = item
    form = ENTRY_WHOLE if line is None else ENTRY_LINE
    return esc(form.format(source=source, line=line, message=message))


def _verify_item(name, item):
    """One item of a verification category (#74): a requirement by its label,
    a failing test as its test line, a report entry by file, test and message."""
    if name in ("failing", "unverified", "no_workflow_test"):
        # [id, label] for a requirement; "failing" also holds [file, classname, name, outcome] tests.
        if len(item) == 2:
            return esc(item[1])
        file, classname, test, outcome = item
        return _test_line(classname, test, outcome, file)
    file, classname, test, message = item
    test = DOT.join(part for part in (classname, test) if part)
    form = VERIFY_ENTRY_TEST if test else VERIFY_ENTRY
    return esc(form.format(file=file, test=test, message=message))


def _category(label, items):
    """One report category: its count and items, or `<label>: none` (#116)."""
    count = TRACE_COUNT.format(label=label, n=len(items)) if items else TRACE_EMPTY.format(label=label)
    head = f'<span class="k">{esc(count)}</span>'
    body = "<ul>" + "".join(f"<li>{item}</li>" for item in items) + "</ul>" if items else f" {esc(TRACE_NONE)}"
    return f'<li class="trace-cat">{head}{body}</li>'


def _trace_panel(trace, verify=None):
    """The trace report panel: drawn when any category has an item (D2), or
    when the site has verification data (#74). Decided data adds its
    categories after #20's, then the unread list; on a keyed site whose states
    were not decided, NOT_DECIDED comes before the categories instead."""
    if trace is None or not (any(items for _, items in trace["report"]) or verify is not None):
        return Markup("")
    cats = []
    for name, items in trace["report"]:
        label = unserved_label(trace["scope"], trace.get("not_read")) if name == "unserved" else TRACE_LABELS[name]
        cats.append(_category(label, [_trace_item(name, item) for item in items]))
    note = ""
    if _decided(verify):
        for name, items in verify["report"]:
            cats.append(_category(VERIFY_LABELS[name], [_verify_item(name, item) for item in items]))
        cats.append(_category(UNREAD_LABEL, [esc(VERIFY_ENTRY.format(file=file, message=UNREAD_NONE if message is None
                                                                       else message))
                                             for file, message in verify["unread"]]))
    elif verify is not None:
        note = f'<p class="label">{esc(NOT_DECIDED)}</p>'
    return Markup(f'<section class="prose" id="trace"><h2>{esc(TRACE_HEADING)}</h2>{note}'
                  f'<ul class="panel trace">{"".join(cats)}</ul></section>')


def render_page(site, data, *, default_unit_hours, inputs=None, stamp="", trace=None) -> str:
    """The worksite page for one site's parsed WBS.md, as one HTML text."""
    return render_model(page_model(site, data, default_unit_hours=default_unit_hours, inputs=inputs, trace=trace),
                        stamp=stamp)


def _phase_legend():
    """The phase row's legend (#173): what the row is, each look's cell and
    word, and the build-machine limit. Not aria-hidden: the words carry it."""
    items = "".join(f"<span>{item}</span>" for item in leafbox.phase_legend_items())
    return Markup(f'<div class="legend">{items}</div>')


def _embedded(m):
    """The page model the page embeds: each leaf's phase reason dropped, so the
    data carries only look names (#173); the reason is in the box's tooltip.
    `all_clear` is dropped too: only the render reads it (#14)."""
    return {**{k: v for k, v in m.items() if k != "all_clear"},
            "leaves": [{k: v for k, v in leaf.items() if k != "phases_why"} for leaf in m["leaves"]]}


def _pane():
    """The docked leaf details pane and its status element, which the page script fills (#80)."""
    return Markup(f'<aside class="pane detail" id="pane" aria-label="{esc(PANE_LABEL)}" tabindex="-1">'
                  f'<div><span class="k">{esc(PANE_REST)}</span></div></aside>\n'
                  '<p class="sr-only" id="pin-status" aria-live="polite"></p>')


def render_model(m, *, stamp="") -> str:
    """The worksite page for a page_model result, as one HTML text; `stamp` is the build stamp, if any."""
    site = m["site"]
    net = m["network"]
    items = m["schedule"]["items"]
    linked = len(net["nodes"]) + len(net["foreign_only"])
    status = m["status"]
    heavy = net["heaviest"]
    if not heavy["keys"]:
        hours_note = HOURS_NOTE_NONE_XSITE if net["foreign_only"] else HOURS_NOTE_NONE
    elif heavy["same"]:
        hours_note = f"Weighting each leaf by its hours picks the same chain, {_h(heavy['hours'])} end to end."
    else:
        hours_note = (f"Weighting each leaf by its hours picks a different chain: {ARROW.join(heavy['keys'])}, "
                      f"{_h(heavy['hours'])} end to end.")
    unest = m["unestimated"]
    if unest["heaviest"]:
        hours_note = f"{hours_note[:-1]}; {_includes(unest['heaviest'])}."
    near = Markup("; ".join(f"slack {s}: " + _mono(keys) for s, keys in net["near"]))
    options = "".join(f'<option value="{i}"{" selected" if i == LANES_DEFAULT else ""}>{i}</option>'
                      for i in range(1, LANES_MAX + 1))
    panel = m["panel"] + ([NOTHING_MISSING] if m["all_clear"] else [])
    limits_svg, limits_caption = _limits_svg(m)
    return fill(
        render.asset("templates/worksite.html"),
        LEAF_COLOURS=leafbox.colours(),
        PHASE_CSS=leafbox.phases_css(),
        PHASE_LEGEND=_phase_legend(),
        SITE=site,
        STAMP=render.stamp_html(stamp),
        STATUS=_note(status),
        ESTIMATES=Markup(f'<p class="label">{esc(m["notes"]["estimates"])}</p>') if m["notes"]["estimates"] else "",
        NON_TIME=_note(m["notes"]["non_time"]),
        WORK_CLASS="work gone" if status else "work",
        SHEET_CLASS="sheet" if status else "sheet docked",
        PANE="" if status else _pane(),
        HORIZON=HORIZON_DAYS,
        DOT_MAX=DOT_MAX_HOURS,
        DOT_CAP_LEGEND=DOT_CAP_LEGEND,
        LANES=LANES_DEFAULT,
        NO_TIERS=_note(m["notes"]["no_tiers"]),
        SVG=_network_svg(m),
        LENGTH=net["length"],
        CHAIN=_chain_line(net),
        NEAR=near or "none",
        HOURS_NOTE=hours_note,
        HOURS_UNEST=unest["heaviest"],
        SITE_UNEST=unest["site"],
        PATH_UNEST=unest["path"],
        SUMMARY=m["summary"],
        INDEX_DAY=INDEX_DAY.format(lanes=_lanes_text(LANES_DEFAULT)) if m["finish_day"] is not None else "",
        LIMITS_SVG=limits_svg,
        LIMITS_CAPTION=limits_caption,
        DATES=_count_line(unest["site"], DATES, DATES_ONE) if unest["site"] else "",
        COUNTS=(f"{linked} of the {len(items)} open leaves have an open link and appear in the network; the other "
                f"{len(items) - linked} appear only in the schedule. WBS.md gives {net['links']} links between "
                f"them; {net['links'] - len(net['edges'])} repeat what a longer chain implies and are not drawn."),
        HOURS_PER_DAY=HOURS_PER_DAY,
        LABEL=SCHEDULE_LABEL,
        FBOX_LEGEND=FBOX_LEGEND,
        XSITE_LEGEND=FLAG,
        STUCK=_note(m["notes"]["stuck"]),
        LANE_OPTIONS=Markup(options),
        PANEL=Markup("".join(f"<li>{esc(line)}</li>" for line in panel)),
        SCHEDULE_ANCHORS=_anchors(m["anchors"]["schedule"]),
        HELD_ANCHORS=_anchors(m["anchors"]["held"]),
        FINISHED_HEADING=FINISHED_HEADING,
        FINISHED=_finished(m),
        REQUIREMENTS=_requirements(m["trace"], m.get("req_links", ()), m.get("verification")),
        FOREIGN=_served_elsewhere(m["trace"]),
        TRACE=_trace_panel(m["trace"], m.get("verification")),
        DATA=embed_json(_embedded(m)),
        SCHEDULE_JS=_script("static/schedule.js"),
        PAGE_JS=_script("static/worksite.js"),
    )
