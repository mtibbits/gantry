"""devagent's portfolio JSON, read into Gantry's site model (#83).

devagent writes one JSON document over every configured project's WBS.md
(its `scripts/portfolio.sh`, schema 1.x). This module reads that document:

    read_portfolio(roots, path) -> PortfolioInput
    map_document(doc) -> PortfolioInput

read_portfolio loads the file under the run's roots and checks it;
map_document does the same checks and mapping on a document that is already
parsed. `gantry build` reads every site through read_portfolio, once per run
(gantry/build.py, #12), and the test builder (tests/helpers_portfolio.py, #84)
through map_document: it is the one WBS.md reader Gantry has. `tag(value)`
gives one meta value the parsed shape the reader stores, for a test that
builds such a leaf by hand.

The result's `actuals` part (#213) holds what the reader keeps of schema 1.3's
actuals, and devagent's actuals_unavailable entries, which it consumes: no
page shows one. gantry.actuals derives the strategic page's effort figures
from the part (#25), and reads only a cause from those entries.

The result's `issue_facts` (#202) holds each issue entry's `stuck`, `checklist`,
`next_step` and `next_step_number`, in every document. A value problem in one
entry never refuses the document: that entry is not carried, and is named in
`issue_facts_skipped`. gantry.fires takes a STUCK marker's step, reason and time
from it (through gantry.devagent_records.document_stuck), except a question's,
which gantry.build has read from its file (#284).

Neither entry point raises anything but PortfolioLoadError, whatever the
file or the document holds: every walk here is a loop, never a recursion, and
no parent link is followed before it has been checked.
docs/worksite-page.md states the rules.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType

from gantry.config import error_reason
from gantry.deps import MESSAGES as DEPS_MESSAGES
from gantry.deps import classify, find_cycles, refs, resolve
from gantry.model import (
    FINISHED_GLYPHS,
    STATE_GLYPHS,
    EstValue,
    Leaf,
    Models,
    ParsedValue,
    ReportEntry,
    Row,
    SiteData,
    meta_values,
    report_order,
)
from gantry.priority import is_valid
from gantry.roots import OutsideRoots, read_bytes_confined

SCHEMA_ID = "devagent-portfolio"
# The schema the pinned devagent release writes (tests/devagent.pin). Another
# major is refused; any minor of this major is read, and a field the reader
# does not use is ignored. A leaf's `models` is checked and read only from the
# minor that added it: at a lower one it is unknown. The actuals (#213) are
# read by their own key, a top-level `actuals`, whatever the minor.
MAJOR, MINOR = 1, 3
# The minor that added each leaf's `models` (#14).
MODELS_MINOR = 2
# The minor that added `kind` to an issue entry's `stuck` (#284).
KIND_MINOR = 4
# The minor that added parse_report[].cause (devagent #1271): read only on a consumed entry.
CAUSE_MINOR = 6
# The classes of a leaf's `models`, in the document's order (not render's tier names).
MODEL_KEYS = ("thinking", "checking")
# The JSON sources a leaf's tiers are read from: a leaf with no `wbs` class has none (#14).
TIER_SOURCES = ("wbs", "project")
MAX_DEPTH = 64  # the deepest a node may nest
# The deepest the JSON text may nest, counted before decoding: since Python 3.14
# the decoder's own limit is the C stack, so its verdict differs by host and
# version. A portfolio document nests about 7 deep; every decoder handles 100.
JSON_DEPTH = 100
MAX_LINE = 999_999_999
STATUSES = ("read", "no_wbs", "no_devdoc_dir", "unreadable")
# Bounded digit groups: int() never sees a long run.
VERSION_RE = re.compile(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})")
TIME_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)")
# The actuals file's own time, as devagent writes it: YYYY-MM-DDTHH:MM:SSZ (used with fullmatch).
ACTUALS_TIME_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]Z")
# An event row's or a span's time (used with fullmatch, instant). The hour is bounded because newer
# Pythons read 24:00 and older ones refuse it.
INSTANT_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ](?:[01][0-9]|2[0-3]):[0-5][0-9]"
                        r"(?::[0-5][0-9](?:\.[0-9]{1,6})?)?(?:Z|[+-][0-9]{2}:[0-9]{2})?")
# The lists of `time.spans` the reader keeps, in the order of IssueSpans' fields.
SPAN_KINDS = ("busy", "waiting")
# The largest number the reader keeps from a slot (seconds, tokens), so no sum of them overflows.
MAX_AMOUNT = 1e18
# The kinds of busy time the reader keeps from a slot's `time.kinds` (#235), in the order the strategic
# page shows them. devagent's set of kinds is open: a value under any other name is never looked at.
SPLIT_KINDS = ("tests", "ci", "model")
# A model id that holds this is a Fable model (is_fable): Gantry's own match, as P0 is its own match on
# the priority (FR-9). docs/strategic-page.md states it.
FABLE_MATCH = "claude-fable"
# The largest hour bound a leaf's `est` may carry (#13): devagent's largest
# product, 999999999.999999 in its largest factor (`w`, 40 agent hours). A time
# value outside 0..MAX_HOURS, inverted or not finite reads unparseable.
MAX_HOURS = 4e10
# devagent's est classes (schema `Est.class`) and the kind each reads as.
EST_CLASS_KINDS = {"absent": "absent", "placeholder": "placeholder", "time": "time", "non-time": "non_time",
                   "unparseable": "unparseable"}
# devagent's `est.src` values; any other reads as None (operator-owned).
EST_SRC_VALUES = ("confirmed", "derived")
# The per-issue keys devagent writes on every `projects[].issues[]` entry (#202), and a
# `checklist`'s values at the pin. An entry carries facts only when it holds all four.
FACT_KEYS = ("stuck", "checklist", "next_step", "next_step_number")
CHECKLIST_VALUES = ("absent", "open", "complete")
STUCK_KEYS = ("step", "reason", "since")
# The report kind devagent writes on each node line whose issue it refused to read (its issue
# dir is not read, so that entry's `stuck` null means "not read", never "no marker").
ISSUE_NOT_ID = "issue_not_id"

ROOTS_KEY = "portfolio_json"
DEFAULT_SOURCE = "the portfolio document"
LOAD_MESSAGES = {
    "missing": "{source}: devagent's portfolio JSON does not exist. Run devagent's aggregator first "
               "(/devagent:portfolio).",
    "unreadable": "{source}: cannot read devagent's portfolio JSON: {reason}",
    # The config key portfolio_json (#12) names the document, so it is a root of every build.
    "outside": "{source}: devagent's portfolio JSON is outside the configured roots",
    "not_json": "{source}: devagent's portfolio JSON is not valid JSON: {reason}. Run devagent's aggregator again "
                "(/devagent:portfolio).",
    "version": '{source}: portfolio schema_version "{found}" is not supported: Gantry reads major '
               f"{MAJOR} (schema {MAJOR}.{MINOR})",
    "schema": "{source}: not a portfolio document Gantry can read: {where}: {problem}",
}
# Why a file is not JSON, in Gantry's words: the interpreter's own text differs by version and host.
NOT_JSON = {
    "syntax": "syntax error at line {line} column {column}",
    "utf8": "not UTF-8 at byte {byte}",
    "number": "a number is too long",
    "depth": "nesting is too deep",
    "constant": "NaN or Infinity is not JSON",
}
GLYPH_LIST = ", ".join(repr(glyph) for glyph in STATE_GLYPHS)
# Gantry's own texts for the kinds it reports itself (first written by the stopgap parser #12 deleted).
MESSAGES = {
    "key_collision": "WBS.md line {line}: outline position {outline!r} is the issue: id on "
                     "line {other}; this node is named {key!r}",
    "bad_priority": "WBS.md line {line}: priority {raw!r} is not P0, P1, P2, P3 or P4; it counts as P3",
    "no_nodes": "WBS.md has no node lines",
    "no_issue": "WBS.md line {line}: leaf has no issue: id; it is named {key!r}",
    "duplicate_issue": "WBS.md line {line}: issue {issue!r} is also on line {first}; "
                       "references resolve to line {first}, and this node is named {key!r}",
}

# devagent's report entries (its `parse_report`). Each gets one disposition:
# mapped onto a Gantry kind, suppressed because a Gantry pass reports the same
# thing, shown as devagent wrote it, or consumed: kept in the result's actuals
# part and never shown as written (the strategic page shows the cause
# gantry.actuals reads from it, #25). MAPPED is devagent's kind -> Gantry's.
MAPPED = {"near_miss_line": "skipped_line"}
# devagent's kind -> Gantry's own kind of the same finding (#203). Gantry reports its own from its
# passes over the nodes; devagent's twin is suppressed only where Gantry's own entry covers the node.
TWINS = {"leaf_no_issue": "no_issue", "duplicate_issue": "duplicate_issue", "dep_unresolved": "unresolved_ref"}
# Suppressed on every node that holds the key: gantry.attention.check_h reports each.
SUPPRESSED_ALWAYS = ("h_malformed",)
# Suppressed only where the rule in _dispose finds Gantry's own entry or check.
SUPPRESSED_BY_RULE = ("leaf_no_issue", "duplicate_issue", "dep_unresolved", "est_unparseable", "dep_cycle",
                      "parser_warning")
SUPPRESSED, SHOWN = "suppressed", "shown"
# Consumed in every document, whatever the entry's project, line or status (#213). Below schema 1.6
# the message starts with the absolute path of devagent's actuals.json, which is no configured root;
# from 1.6 it names no path and the entry carries `cause` (devagent #1271).
CONSUMED = ("actuals_unavailable",)
# A mapped near miss: Gantry's own reason needs the line's text, which the document does not carry.
SKIPPED_LINE = "WBS.md line {line}: {message}"
# One member of devagent's dep_cycle message: `<issue> (line N)`, with `<project>:` before another project's.
CYCLE_MEMBER_RE = re.compile(r"(?:^|, |: )(?:(?P<project>[A-Za-z0-9][A-Za-z0-9_.-]*):)?(?P<key>[^ ,()]+) "
                             r"\(line (?P<line>[0-9]{1,9})\)")
# The key a parser warning is about, in the forms devagent's parser words them (used with match).
WARNED_KEY_RE = re.compile(r"(?:line [0-9]{1,9}: )?(priority|depends_on|satisfies|objective|h|thinking|checking) ")


class PortfolioLoadError(Exception):
    """Why the document cannot be read. `kind` is "unreadable" (missing,
    outside the roots, or any other failed read), "not_json", "version" or
    "schema"; `source` is the path as given, or map_document's `source`."""

    def __init__(self, kind, source, message):
        super().__init__(message)
        self.kind, self.source = kind, source


@dataclass(frozen=True)
class DevagentEntry:
    """One entry of devagent's parse report, as devagent wrote it: one Gantry
    shows (PortfolioInput.devagent_report) or one it consumes (ActualsInput.report)."""
    project: str
    line: int | None  # None: no line
    kind: str  # devagent's kind: never one of Gantry's REPORT_KINDS by contract
    message: str
    # devagent's `cause` as written, on a consumed entry of a document at minor CAUSE_MINOR or later;
    # None otherwise, and always None on a shown entry.
    cause: str | None = field(default=None, kw_only=True)


@dataclass(frozen=True)
class ProjectInput:
    name: str
    status: str  # one of STATUSES, as written
    reason: str | None  # devagent's status_reason; None when read
    data: SiteData  # empty unless read; its report holds Gantry's kinds only


@dataclass(frozen=True)
class EventRow:
    """One dated event of an issue, as devagent wrote it; its `source` is not kept. `step` and
    `revision` (devagent#1343) are None when the row has none, or one of another shape."""
    at: str  # the event's time as its source wrote it: no one format (instant reads it)
    event: str  # devagent's milestones word (opened, step_done, mr_merged ...); the vocabulary is open
    step: str | None = field(default=None, kw_only=True)  # the checklist step's name, any text
    revision: int | None = field(default=None, kw_only=True)


@dataclass(frozen=True)
class HostSpan:
    """One stretch of time on one machine, as devagent recorded it."""
    host: str  # the machine's name as written
    start: datetime  # aware, UTC, as `end`; never after it
    end: datetime


@dataclass(frozen=True)
class IssueSpans:
    """When an issue was worked on and when it waited for the operator (`time.spans`, devagent#1343),
    each in the document's order. A list that was not read is None, its time not known: it is not there,
    it is no list, or nothing in it could be read. An empty one says that there was no such time."""
    busy: tuple[HostSpan, ...] | None
    waiting: tuple[HostSpan, ...] | None
    dropped: int  # the damaged parts that were not read: spans, or a whole list of them


@dataclass(frozen=True)
class IssueActuals:
    """What the reader keeps of one issue's actuals slot. A session's cwd_slug
    and id, an event's source, the raw token counts and a model's id are never
    kept.

    The last six (#235, and `spans` of #298) are read by their own keys, whatever
    the document's minor; each is None when its key is absent or null, or when
    `time` or `tokens` is: not known, never 0. `tests_s`, `ci_s` and `model_s` are
    all None or all numbers: one kind missing from `time.kinds` makes each None."""
    hosts: tuple[str, ...]  # the distinct sessions[].host, first seen first
    operator_s: int | float | None  # time.operator_s; None when `time` is null
    agent_wall_s: int | float | None  # time.agent_wall_s; None when `time` is null
    tokens: int | float | None  # tokens.total; None when `tokens` is null
    events: tuple[EventRow, ...] | None  # None: `milestones` is null, the events were not read (not the same as ())
    agent_busy_s: int | float | None = field(kw_only=True)  # time.agent_busy_s
    tests_s: int | float | None = field(kw_only=True)  # time.kinds.tests, main and subagents together
    ci_s: int | float | None = field(kw_only=True)  # time.kinds.ci, likewise
    model_s: int | float | None = field(kw_only=True)  # time.kinds.model, likewise
    fable_tokens: int | float | None = field(kw_only=True)  # the sum of tokens.by_model over Fable models (is_fable)
    spans: IssueSpans | None = field(kw_only=True)  # time.spans; a damaged one never refuses the document (_spans)


@dataclass(frozen=True)
class ActualsInput:
    """The actuals part of a document (schema 1.3, #213). gantry.actuals derives
    the strategic page's effort figures from it (#25), its first caller.
    `issues` is a MappingProxyType, so the part (and the PortfolioInput holding
    it) cannot be deep-copied, pickled or passed to asdict."""
    wired: bool  # the document has a top-level `actuals` key: devagent looked for its actuals file
    generated_at: datetime | None  # the actuals file's time, aware, UTC; None when that object is null
    # {(project, issue): IssueActuals}, read-only: the slots that are not null, in document order.
    issues: MappingProxyType
    report: tuple[DevagentEntry, ...]  # the consumed entries (CONSUMED), in document order


@dataclass(frozen=True)
class IssueStuck:
    """An issue entry's `stuck` that is not null: devagent's values verbatim (its STUCK marker's
    first Step:, Reason: and Created: values, each stripped), any of them None. `kind` is its
    `Kind:` value, "stuck" for a marker with none, from minor KIND_MINOR on; None says it is not
    known, and the build then opens the file (#284)."""
    step: str | None
    reason: str | None
    since: str | None
    kind: str | None = None


@dataclass(frozen=True)
class IssueFacts:
    """What the reader keeps of one carried issue entry (#202). `stuck` is None when devagent
    found no marker. `checklist`, `next_step` and `next_step_number` are provisional: read for
    the warm-up list and the daily screen (#33, #34), and consumed by no build output; the phase
    rows read the checklist itself. `checklist` "absent" also covers an issue devagent refused,
    and a folder or checklist it could not read."""
    stuck: IssueStuck | None
    checklist: str  # one of CHECKLIST_VALUES
    next_step: str | None
    next_step_number: int | None


@dataclass(frozen=True)
class PortfolioInput:
    projects: tuple[ProjectInput, ...]  # in document order
    devagent_report: tuple[DevagentEntry, ...]  # the shown entries, in document order
    generated_at: datetime  # aware, UTC
    schema_version: str  # as written
    actuals: ActualsInput
    # {(project, issue): IssueFacts}, read-only, in document order: the carried entries of read projects.
    issue_facts: MappingProxyType
    # (project, issue or None, where, problem) per entry not carried because of a value problem.
    issue_facts_skipped: tuple


def _error(kind, source, text=None, **fields):
    return PortfolioLoadError(kind, source, LOAD_MESSAGES[text or kind].format(source=source, **fields))


# --- load -------------------------------------------------------------------------------------


class _Constant(Exception):
    """NaN, Infinity or -Infinity in the text."""


def _refuse_constant(name):
    raise _Constant(name)


class _Repeated(dict):
    """A JSON object that used a key twice; `key` is the first key it repeated."""

    __slots__ = ("key",)


def _pairs(pairs):
    """An object's pairs as a dict; a _Repeated one when a key came twice."""
    out, repeated = {}, None
    for key, value in pairs:
        if repeated is None and key in out:
            repeated = key
        out[key] = value
    if repeated is None:
        return out
    marked = _Repeated(out)
    marked.key = repeated
    return marked


def _first_repeat(doc):
    """(where, key) of the first object, in document order, that used a key twice, or None."""
    stack = [("$", doc)]
    while stack:
        where, value = stack.pop()
        if isinstance(value, _Repeated):
            return where, value.key
        if isinstance(value, dict):
            stack.extend((f"{where}.{key}", child) for key, child in reversed(value.items()))
        elif isinstance(value, list):
            stack.extend((f"{where}[{i}]", child) for i, child in reversed(list(enumerate(value))))
    return None


# A string (to its closing quote, or to the end when unterminated) or a bracket.
_JSON_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"?|[\[\]{}]')


def _too_deep(text):
    """Whether the text nests deeper than JSON_DEPTH; brackets inside strings do not count."""
    depth = 0
    for token in _JSON_TOKEN.finditer(text):
        bracket = token.group()
        if bracket in ("[", "{"):
            depth += 1
            if depth > JSON_DEPTH:
                return True
        elif bracket in ("]", "}"):
            depth -= 1
    return False


def _loads(data, source):
    """The file's bytes as a parsed document: strict UTF-8, strict JSON, no key used twice."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise _error("not_json", source, reason=NOT_JSON["utf8"].format(byte=e.start)) from None
    repeated = []

    def pairs(items):
        out = _pairs(items)
        if isinstance(out, _Repeated):
            repeated.append(out)
        return out

    if _too_deep(text):
        raise _error("not_json", source, reason=NOT_JSON["depth"])
    try:
        doc = json.loads(text, parse_constant=_refuse_constant, object_pairs_hook=pairs)
    except json.JSONDecodeError as e:
        reason = NOT_JSON["syntax"].format(line=e.lineno, column=e.colno)
    except _Constant:
        reason = NOT_JSON["constant"]
    except RecursionError:  # not reached past _too_deep; kept so a stack overflow is never a crash
        reason = NOT_JSON["depth"]
    except ValueError:
        # The integer-digit limit: the decoder raises a plain ValueError for it.
        reason = NOT_JSON["number"]
    else:
        if repeated:  # the walk finds the first in document order, which the parse order is not
            where, key = _first_repeat(doc)
            raise _error("schema", source, where=where, problem=f"key {key!r} used twice")
        return doc
    raise _error("not_json", source, reason=reason)


def read_portfolio(roots, path) -> PortfolioInput:
    """The portfolio document at `path`, read under the run's `roots` and mapped."""
    source = str(path)
    try:
        data = read_bytes_confined(roots, path, key=ROOTS_KEY)
    except FileNotFoundError:
        raise _error("unreadable", source, "missing") from None
    except OutsideRoots:
        raise _error("unreadable", source, "outside") from None
    except (OSError, ValueError) as e:
        # ValueError: an embedded NUL, or a path too long for Windows.
        raise _error("unreadable", source, reason=error_reason(e)) from None
    return map_document(_loads(data, source), source=source)


# --- the checks -------------------------------------------------------------------------------


# A nullable key's default when it is absent: it fails every type check, so a
# missing key is refused as a wrong type, never read as null.
_ABSENT = object()


class _Problem(Exception):
    def __init__(self, where, problem):
        super().__init__(where, problem)
        self.where, self.problem = where, problem


def _is_line(value, low=1):
    """An integer from `low` (1) to 999,999,999, as many digits as the message patterns
    read; a bool is not an integer. A larger one is too long to format."""
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= MAX_LINE


def _is_filled(value):
    return isinstance(value, str) and value != ""


def _is_text(value):
    """A string, or a list of strings: devagent's parsed value shape."""
    return isinstance(value, str) or (isinstance(value, list) and all(isinstance(v, str) for v in value))


def _need(ok, where, problem):
    if not ok:
        raise _Problem(where, problem)


def _check_models(models, where):
    """A node's `models`: an object whose classes are each null or {value, source}.

    Extra keys are ignored; a value is never checked against devagent's model
    tokens, nor a source against a list (#14)."""
    _need(isinstance(models, dict), where, "not an object")
    for cls in MODEL_KEYS:
        choice = models.get(cls, _ABSENT)
        _need(choice is None or isinstance(choice, dict), f"{where}.{cls}", "not an object or null")
        if choice is not None:
            _need(_is_filled(choice.get("value")), f"{where}.{cls}.value", "not a non-empty string")
            _need(isinstance(choice.get("source"), str), f"{where}.{cls}.source", "not a string")


def _check_node(node, where, ids, lines, models_ok):
    _need(isinstance(node, dict), where, "not an object")
    node_id = node.get("id")
    _need(_is_filled(node_id), f"{where}.id", "not a non-empty string")
    _need(node_id not in ids, f"{where}.id", "used twice")
    ids.add(node_id)
    parent = node.get("parent", _ABSENT)
    _need(parent is None or isinstance(parent, str), f"{where}.parent", "not a string or null")
    _need(isinstance(node.get("text"), str), f"{where}.text", "not a string")
    glyph = node.get("glyph")
    _need(isinstance(glyph, str) and glyph in STATE_GLYPHS, f"{where}.glyph", f"not one of {GLYPH_LIST}")
    _need(node.get("state") == STATE_GLYPHS[glyph], f"{where}.state", "does not match the glyph")
    line = node.get("source_line")
    _need(_is_line(line), f"{where}.source_line", "not an integer from 1 to 999999999")
    _need(line not in lines, f"{where}.source_line", "used twice in this project")
    lines.add(line)
    issue = node.get("issue", _ABSENT)
    _need(issue is None or _is_filled(issue), f"{where}.issue", "not a non-empty string or null")
    meta = node.get("meta")
    _need(isinstance(meta, dict), f"{where}.meta", "not an object")
    for key, value in meta.items():
        _need(_is_text(value), f"{where}.meta.{key}", "not a string or a list of strings")
    if models_ok and "models" in node:
        _check_models(node["models"], f"{where}.models")
    _check_est(node.get("est", _ABSENT), f"{where}.est")


def est_kind(cls):
    """devagent's est class (a checked string) as one of EST_KINDS (#13): `non-time`
    is `non_time`, and a class this reader does not know is `unparseable`."""
    return EST_CLASS_KINDS.get(cls, "unparseable")


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_est(est, where):
    """A node's `est` (#13): its shape and types, plus a non-time quantity's
    range (0..MAX_AMOUNT, as every amount). A time class's hour bounds are
    _leaf_est's to judge, so a bad hour bound never refuses the document."""
    _need(isinstance(est, dict), where, "not an object")
    raw = est.get("raw", _ABSENT)
    _need(raw is None or _is_text(raw), f"{where}.raw", "not a string, a list of strings or null")
    _need(isinstance(est.get("class"), str), f"{where}.class", "not a string")
    src = est.get("src", _ABSENT)
    _need(src is None or isinstance(src, str), f"{where}.src", "not a string or null")
    kind = est_kind(est["class"])
    if kind == "time":
        for key in ("low_hours", "high_hours"):
            _need(_is_number(est.get(key)), f"{where}.{key}", "not a number")
    elif kind == "non_time":
        _need(_is_amount(est.get("quantity")), f"{where}.quantity", "not a number")
        _need(_is_filled(est.get("unit")), f"{where}.unit", "not a non-empty string")


def _is_amount(value):
    """A number the reader keeps: an int or float, not a bool, from 0 to
    MAX_AMOUNT. The comparison is False, and raises nothing, for an infinity,
    for NaN and for an integer of any length."""
    return _is_number(value) and 0 <= value <= MAX_AMOUNT


def is_fable(model: str) -> bool:
    """Whether a model id is a Fable model's: it holds FABLE_MATCH, case and all, anywhere in it."""
    return FABLE_MATCH in model


def _fable_sum(by_model):
    """The tokens of a checked `tokens.by_model` spent on Fable models."""
    return sum(value for model, value in by_model.items() if is_fable(model))


def _check_split(slot, where):
    """The optional fields of a slot's `time` and `tokens` objects (#235): busy time, the kinds of it in
    SPLIT_KINDS and the tokens by model. Each is checked only where its key is there and not null, and
    the sums the reader keeps of them are in an amount's bounds too. No message names a model."""
    time, tokens = slot["time"] or {}, slot["tokens"] or {}
    if time.get("agent_busy_s") is not None:
        _need(_is_amount(time["agent_busy_s"]), f"{where}.time.agent_busy_s", "not a number from 0 to 1e18")
    kinds = time.get("kinds")
    _need(kinds is None or isinstance(kinds, dict), f"{where}.time.kinds", "not an object or null")
    for kind in SPLIT_KINDS:
        if kinds is None or kind not in kinds:
            continue
        at = f"{where}.time.kinds.{kind}"
        _need(isinstance(kinds[kind], dict), at, "not an object")
        for key in ("main", "subagents"):
            _need(_is_amount(kinds[kind].get(key)), f"{at}.{key}", "not a number from 0 to 1e18")
        _need(_is_amount(kinds[kind]["main"] + kinds[kind]["subagents"]), at, "main and subagents sum past 1e18")
    models, at = tokens.get("by_model"), f"{where}.tokens.by_model"
    _need(models is None or isinstance(models, dict), at, "not an object or null")
    if models is not None:
        _need(all(_is_amount(value) for value in models.values()), at,
              "holds a value that is not a number from 0 to 1e18")
        _need(_is_amount(_fable_sum(models)), at, "Fable values sum past 1e18")


def _check_slot(slot, where):
    """An actuals slot that is not null: every field the reader keeps, in devagent's shapes."""
    sessions = slot.get("sessions")
    _need(isinstance(sessions, list), f"{where}.sessions", "not a list")
    for k, session in enumerate(sessions):
        _need(isinstance(session, dict), f"{where}.sessions[{k}]", "not an object")
        _need(isinstance(session.get("host"), str), f"{where}.sessions[{k}].host", "not a string")
    for name, keys in (("time", ("operator_s", "agent_wall_s")), ("tokens", ("total",))):
        part = slot.get(name, _ABSENT)
        _need(part is None or isinstance(part, dict), f"{where}.{name}", "not an object or null")
        for key in keys if part is not None else ():
            _need(_is_amount(part.get(key)), f"{where}.{name}.{key}", "not a number from 0 to 1e18")
    _check_split(slot, where)
    milestones = slot.get("milestones", _ABSENT)
    _need(milestones is None or isinstance(milestones, list), f"{where}.milestones", "not a list or null")
    for k, row in enumerate(milestones or ()):
        _need(isinstance(row, dict), f"{where}.milestones[{k}]", "not an object")
        for key in ("at", "event"):
            _need(isinstance(row.get(key), str), f"{where}.milestones[{k}].{key}", "not a string")


def _check_issue_list(project, where):
    """A project's `issues`, when it has the key, in every document: a list of objects (#202)."""
    if "issues" not in project:
        return
    _need(isinstance(project["issues"], list), f"{where}.issues", "not a list")
    for j, entry in enumerate(project["issues"]):
        _need(isinstance(entry, dict), f"{where}.issues[{j}]", "not an object")


def _check_issues(project, where):
    """A wired document's project: each actuals slot of its `issues` (whose shape
    _check_issue_list checked). An entry with no `actuals` key, or a null one, has
    no slot, and nothing else of it is looked at here: its `issue` is checked only
    where the slot is kept."""
    kept = set()
    for j, entry in enumerate(project.get("issues", ())):
        at = f"{where}.issues[{j}]"
        slot = entry.get("actuals")
        _need(slot is None or isinstance(slot, dict), f"{at}.actuals", "not an object or null")
        if slot is None:
            continue
        issue = entry.get("issue")
        _need(_is_filled(issue), f"{at}.issue", "not a non-empty string")
        _need(issue not in kept, f"{at}.issue", "used twice in this project")
        kept.add(issue)
        _check_slot(slot, f"{at}.actuals")


def _check_shapes(doc, source):
    """Pass 1: every field the reader uses has its shape, in document order.
    (generated_at, the document's minor, whether the document is wired, the
    actuals file's time or None)."""
    _need(isinstance(doc, dict), "$", "not an object")
    _need(doc.get("schema") == SCHEMA_ID and isinstance(doc.get("schema"), str), "$.schema", f'not "{SCHEMA_ID}"')
    version = doc.get("schema_version")
    match = VERSION_RE.fullmatch(version) if isinstance(version, str) else None
    _need(match is not None, "$.schema_version", "not MAJOR.MINOR")
    if int(match.group(1)) != MAJOR:
        raise _error("version", source, found=version)
    minor = int(match.group(2))
    models_ok = minor >= MODELS_MINOR
    generated = _utc_time(doc.get("generated_at"), TIME_RE, "$.generated_at", "not an RFC 3339 UTC time")
    projects = doc.get("projects")
    _need(isinstance(projects, list), "$.projects", "missing or not a list")
    wired = "actuals" in doc
    names, ids = set(), set()
    for i, project in enumerate(projects):
        where = f"$.projects[{i}]"
        _need(isinstance(project, dict), where, "not an object")
        name = project.get("project")
        _need(_is_filled(name), f"{where}.project", "not a non-empty string")
        _need(name not in names, f"{where}.project", "used twice")
        names.add(name)
        status = project.get("status")
        _need(isinstance(status, str) and status in STATUSES, f"{where}.status", "not one of " + ", ".join(STATUSES))
        read = status == "read"
        reason = project.get("status_reason", _ABSENT)
        if read:
            _need(reason is None, f"{where}.status_reason", "not null on a read project")
        else:
            _need(_is_filled(reason), f"{where}.status_reason", "not a non-empty string")
        nodes = project.get("nodes")
        _need(isinstance(nodes, list), f"{where}.nodes", "not a list")
        _need(read or not nodes, f"{where}.nodes", "not empty on a project that is not read")
        lines = set()
        for j, node in enumerate(nodes):
            _check_node(node, f"{where}.nodes[{j}]", ids, lines, models_ok)
        _check_issue_list(project, where)
        if wired:  # in a document that is not wired, no `issues[].actuals` is looked at
            _check_issues(project, where)
    report = doc.get("parse_report")
    _need(isinstance(report, list), "$.parse_report", "not a list")
    for k, entry in enumerate(report):
        where = f"$.parse_report[{k}]"
        _need(isinstance(entry, dict), where, "not an object")
        _need(isinstance(entry.get("project"), str), f"{where}.project", "not a string")
        line = entry.get("source_line", _ABSENT)
        _need(line is None or _is_line(line), f"{where}.source_line", "not an integer from 1 to 999999999 or null")
        _need(_is_filled(entry.get("kind")), f"{where}.kind", "not a non-empty string")
        _need(isinstance(entry.get("message"), str), f"{where}.message", "not a string")
        if minor >= CAUSE_MINOR and entry["kind"] in CONSUMED and "cause" in entry:
            _need(isinstance(entry["cause"], str), f"{where}.cause", "not a string")
    return generated, minor, wired, _check_actuals_time(doc["actuals"]) if wired else None


def _check_actuals_time(top):
    """A wired document's top-level `actuals`: null (devagent found no usable
    actuals file), or an object whose `generated_at` is a real
    YYYY-MM-DDTHH:MM:SSZ. The time, aware and UTC, or None for null."""
    _need(top is None or isinstance(top, dict), "$.actuals", "not an object or null")
    if top is None:
        return None
    return _utc_time(top.get("generated_at"), ACTUALS_TIME_RE, "$.actuals.generated_at", "not YYYY-MM-DDTHH:MM:SSZ")


def _utc_time(when, pattern, where, problem):
    """`when` as an aware UTC datetime: a string `pattern` fullmatches that names a real time."""
    _need(isinstance(when, str) and pattern.fullmatch(when) is not None, where, problem)
    try:
        return datetime.fromisoformat(when)
    except ValueError:
        raise _Problem(where, problem) from None


def _check_parents(doc):
    """Pass 2: every parent is a node of the same project on an earlier line,
    and no node nests deeper than MAX_DEPTH. A parent cycle always holds a
    link that is not on an earlier line, so a checked document has none."""
    owner, by_id = {}, {}
    for project in doc["projects"]:
        for node in project["nodes"]:
            owner[node["id"]] = project["project"]
            by_id[node["id"]] = node
    for i, project in enumerate(doc["projects"]):
        nodes = project["nodes"]
        depth = {}
        for j in sorted(range(len(nodes)), key=lambda j: nodes[j]["source_line"]):
            node = nodes[j]
            parent, where = node["parent"], f"$.projects[{i}].nodes[{j}].parent"
            if parent is None:
                depth[node["id"]] = 1
                continue
            _need(parent in owner, where, "names no node")
            _need(owner[parent] == project["project"], where, f"names a node of project {owner[parent]!r}")
            _need(by_id[parent]["source_line"] < node["source_line"], where, "is not on an earlier line")
            depth[node["id"]] = depth[parent] + 1
            _need(depth[node["id"]] <= MAX_DEPTH, where, f"nests deeper than {MAX_DEPTH} levels")


# --- nodes into leaves and rows ---------------------------------------------------------------


def tag(value):
    """A node's meta value in its parsed shape: a ParsedValue, or a new list of them."""
    return [ParsedValue(v) for v in value] if isinstance(value, list) else ParsedValue(value)


class _Node:
    """One node of a read project while it is named and built."""

    __slots__ = ("line", "glyph", "title", "meta", "issue", "parent", "outline", "children", "key", "dep_index",
                 "models", "est")

    def __init__(self, raw, parent, outline):
        self.line, self.glyph, self.title = raw["source_line"], raw["glyph"], raw["text"]
        self.models = raw.get("models")
        self.est = _leaf_est(raw["est"])
        self.issue, self.parent, self.outline = raw["issue"], parent, outline
        # New containers: the document is never changed. Key order is the document's.
        self.meta = {key: tag(value) for key, value in raw["meta"].items()}
        self.children = 0
        self.key = None
        self.dep_index = None


class _Site:
    """A read project's nodes and Gantry's own findings about them."""

    __slots__ = ("name", "nodes", "by_line", "first", "leaves", "rows", "links", "held_out", "report", "cycles",
                 "models_ok", "bad_models", "own")


def _scan(raw_nodes):
    """The nodes in line order, each with its parent and outline position.

    A top-level node counts from 1; a child is its parent's outline, a dot and
    its place among that parent's children. Node ids only find the parent and
    array order decides nothing: neither is stable across runs.
    """
    by_id, nodes, top_level = {}, [], 0
    for raw in sorted(raw_nodes, key=lambda raw: raw["source_line"]):
        parent = None if raw["parent"] is None else by_id[raw["parent"]]
        if parent is None:
            top_level += 1
            outline = str(top_level)
        else:
            parent.children += 1
            outline = f"{parent.outline}.{parent.children}"
        node = _Node(raw, parent, outline)
        by_id[raw["id"]] = node
        nodes.append(node)
    return nodes


def _name(site):
    """Key every node by the identity rule (D2): the first holder of each issue
    by the issue, every other node by its outline position."""
    first = {}
    for node in site.nodes:
        if node.issue is not None and node.issue not in first:
            first[node.issue] = node
            node.key = node.issue
    for node in site.nodes:
        if node.key is not None:
            continue
        key = node.outline
        if key in first:
            other = first[key].line
            while key in first:
                key += f"~{node.line}"
            _report(site, node.line, "key_collision", outline=node.outline, other=other, key=key)
        node.key = key
    site.first = first


def _report(site, line, kind, **fields):
    site.report.append(ReportEntry(site.name, line, kind, MESSAGES[kind].format(line=line, **fields)))


def _top(node):
    while node.parent is not None:  # at most MAX_DEPTH steps: the links are checked
        node = node.parent
    return node


def _leaf_models(raw):
    """A leaf's tiers from its `models` (#14): None unless a class's source is
    "wbs". Then a "wbs" or "project" class gives its value and source, and any
    other source, or null, gives None for both. Values are kept as written."""
    if raw is None:
        return None
    choices = [raw[cls] for cls in MODEL_KEYS]
    if not any(c is not None and c["source"] == "wbs" for c in choices):
        return None
    kept = [c if c is not None and c["source"] in TIER_SOURCES else None for c in choices]
    values = [None if c is None else c["value"] for c in kept]
    return Models(values[0], values[1], "wbs", tuple(None if c is None else c["source"] for c in kept))


def _leaf_est(raw):
    """A checked `est` as an EstValue (#13). Bounds are kept for time only, and
    quantity and unit for non_time only; strings are never keys or class names.
    `raw` is devagent's: a str, a tuple of str (a bracket list) or None.
    A class this reader does not know reads unparseable (`why` "class"), and so
    does a time value that is negative, inverted, not finite or above MAX_HOURS
    (`why` "bound")."""
    kind, text = est_kind(raw["class"]), raw["raw"]
    text = tuple(text) if isinstance(text, list) else text  # a bracket list's est, as devagent wrote it
    src = raw["src"] if raw["src"] in EST_SRC_VALUES else None
    if kind == "unparseable":
        return EstValue(kind, src=src, raw=text, why=None if raw["class"] == "unparseable" else "class")
    if kind == "time":
        lo, hi = raw["low_hours"], raw["high_hours"]
        if not 0 <= lo <= hi <= MAX_HOURS:  # False for NaN; an infinity is above MAX_HOURS
            return EstValue("unparseable", src=src, raw=text, why="bound")
        return EstValue(kind, lo, hi, src=src, raw=text)
    if kind == "non_time":
        return EstValue(kind, quantity=raw["quantity"], unit=raw["unit"], src=src, raw=text)
    return EstValue(kind, src=src, raw=text)


def _build(site):
    leaves, rows = [], []
    for node in site.nodes:
        state = STATE_GLYPHS[node.glyph]
        priority = node.meta.get("priority")
        if priority is not None and not is_valid(priority):
            _report(site, node.line, "bad_priority", raw=priority)
        if node.issue is not None and site.first[node.issue] is not node:
            _report(site, node.line, "duplicate_issue", issue=node.issue, first=site.first[node.issue].line,
                    key=node.key)
        if node.children:
            parent = node.parent.key if node.parent is not None else None
            rows.append(Row(node.key, node.issue, node.outline, node.title, node.glyph, state, node.line, parent,
                            node.meta))
            continue
        # A list issue: is devagent's issue_malformed, shown as written; Gantry reports no no_issue for it (#203).
        if node.issue is None and not isinstance(node.meta.get("issue"), list):
            _report(site, node.line, "no_issue", key=node.key)
        epic = _top(node).key if node.parent is not None else None
        leaves.append(Leaf(node.key, node.issue, node.outline, node.title, node.glyph, state,
                           node.glyph not in FINISHED_GLYPHS, priority, refs(node.meta, site.name), node.meta, epic,
                           node.line, models=_leaf_models(node.models) if site.models_ok else None, est=node.est))
    site.leaves, site.rows = tuple(leaves), tuple(rows)


def _read_site(name, raw_nodes, models_ok):
    """A read project's nodes, named and built, with Gantry's own report entries.
    `models_ok`: whether the document's minor carries leaf `models`."""
    site = _Site()
    site.name, site.report, site.cycles, site.models_ok = name, [], None, models_ok
    site.bad_models = set()  # (line, key) of each leaf bad_model entry, filled by map_document
    site.nodes = _scan(raw_nodes)
    site.by_line = {node.line: node for node in site.nodes}
    _name(site)
    _build(site)
    if not site.nodes:
        site.report.append(ReportEntry(name, None, "no_nodes", MESSAGES["no_nodes"]))
    by_issue = {issue: node.key for issue, node in site.first.items()}
    site.links, site.held_out, resolved = resolve(name, site.leaves, site.rows, by_issue)
    # Every entry is Gantry's own, unresolved_ref included: _dispose suppresses devagent's twin (#203).
    site.report += resolved
    # Gantry's own entries by (line, kind), built once: _dispose looks a twin up here (#203).
    site.own = {}
    for entry in site.report:
        site.own.setdefault((entry.line, entry.kind), set()).add(entry.message)
    return site


def _site_data(site):
    # The sort is stable and gantry.deps writes a node's entries in depends_on order,
    # so entries of one kind on one line keep that order.
    report = sorted(site.report, key=report_order)
    return SiteData(site.leaves, site.rows, site.links, site.held_out, tuple(report), site.models_ok)


# --- actuals ----------------------------------------------------------------------------------


def _kind_seconds(kinds):
    """The seconds of each of SPLIT_KINDS in a checked `time.kinds`, main and subagents together, or
    None for each when the object is None or one of them is missing from it."""
    if kinds is None or any(kind not in kinds for kind in SPLIT_KINDS):
        return (None,) * len(SPLIT_KINDS)
    return tuple(kinds[kind]["main"] + kinds[kind]["subagents"] for kind in SPLIT_KINDS)


def instant(text) -> datetime | None:
    """The moment an event row's `at` or a span's end names, aware and in UTC: a date and a time to the
    minute or finer (INSTANT_RE), read as UTC when it has no zone. None for any other text, a date
    alone included."""
    if not INSTANT_RE.fullmatch(text):
        return None
    try:
        when = datetime.fromisoformat(text)
        return when.replace(tzinfo=timezone.utc) if when.tzinfo is None else when.astimezone(timezone.utc)
    except (ValueError, OverflowError):  # no real day or offset, or a moment before year 1 or after 9999
        return None


def _span(value):
    """One span as a HostSpan, or None when it is damaged: it lacks a machine, a readable start or a
    readable end, or it ends before it starts."""
    if not isinstance(value, dict) or not _is_filled(value.get("host")):
        return None
    start, end = (instant(text) if isinstance(text, str) else None for text in (value.get("start"), value.get("end")))
    return HostSpan(value["host"], start, end) if start is not None and end is not None and start <= end else None


def _spans(time):
    """A slot's `time.spans` as IssueSpans, or None when it has none: not measured.

    The one place that knows the shape of devagent#1343, which is not released: it names the two lists
    and says that each span names its machine, and the key names of a span are assumed here
    (docs/look-back.md shows them). So nothing in it refuses the document: what does not fit is dropped
    and counted, one for each span and one for each list, or for the whole value, that is not one."""
    spans = None if time is None else time.get("spans")
    if spans is None:
        return None
    if not isinstance(spans, dict):
        return IssueSpans(None, None, 1)
    kept, dropped = [], 0
    for kind in SPAN_KINDS:
        values = spans.get(kind)
        read = [_span(value) for value in values] if isinstance(values, list) else [None]
        good = tuple(span for span in read if span is not None)
        kept.append(good if good or not read else None)
        dropped += read.count(None)
    return IssueSpans(*kept, dropped)


def _event_row(row):
    """A checked milestones row; a step or a revision of another shape reads as none."""
    step, revision = row.get("step"), row.get("revision")
    return EventRow(row["at"], row["event"], step=step if _is_filled(step) else None,
                    revision=revision if _is_line(revision, low=0) else None)


def _issue_actuals(slot):
    """A checked slot as an IssueActuals."""
    time, tokens, milestones = slot["time"], slot["tokens"], slot["milestones"]
    tests_s, ci_s, model_s = _kind_seconds(None if time is None else time.get("kinds"))
    by_model = None if tokens is None else tokens.get("by_model")
    return IssueActuals(
        tuple(dict.fromkeys(session["host"] for session in slot["sessions"])),
        None if time is None else time["operator_s"],
        None if time is None else time["agent_wall_s"],
        None if tokens is None else tokens["total"],
        None if milestones is None else tuple(_event_row(row) for row in milestones),
        agent_busy_s=None if time is None else time.get("agent_busy_s"),
        tests_s=tests_s, ci_s=ci_s, model_s=model_s,
        fable_tokens=None if by_model is None else _fable_sum(by_model),
        spans=_spans(time))


def _slots(doc):
    """{(project, issue): IssueActuals} for every slot of a checked, wired document that is not null."""
    return {(project["project"], entry["issue"]): _issue_actuals(entry["actuals"])
            for project in doc["projects"] for entry in project.get("issues", ())
            if entry.get("actuals") is not None}


# --- per-issue facts (#202) --------------------------------------------------------------------


def _is_step_number(value):
    """An integer from 0 to MAX_LINE, or None; a bool is not an integer."""
    return value is None or _is_line(value, low=0)


def _is_text_or_null(value):
    return value is None or isinstance(value, str)


def _entry_facts(entry, at, kinds):
    """A carrying entry's IssueFacts; _Problem names the first value that is not devagent's shape. A
    `stuck.kind` that is not text is no problem: it leaves the kind unknown. `kinds`: whether the
    document's minor has the key."""
    stuck = entry["stuck"]
    _need(stuck is None or isinstance(stuck, dict), f"{at}.stuck", "not an object or null")
    if stuck is not None:
        for key in STUCK_KEYS:
            _need(_is_text_or_null(stuck.get(key, _ABSENT)), f"{at}.stuck.{key}", "not a string or null")
    checklist = entry["checklist"]
    _need(checklist in CHECKLIST_VALUES, f"{at}.checklist",
          "not one of " + ", ".join(CHECKLIST_VALUES))
    _need(_is_text_or_null(entry["next_step"]), f"{at}.next_step", "not a string or null")
    _need(_is_step_number(entry["next_step_number"]), f"{at}.next_step_number",
          f"not an integer from 0 to {MAX_LINE} or null")
    if stuck is not None:
        kind = stuck.get("kind") if kinds else None
        stuck = IssueStuck(*(stuck[key] for key in STUCK_KEYS), kind=kind if isinstance(kind, str) else None)
    return IssueFacts(stuck, checklist, entry["next_step"], entry["next_step_number"])


def _refused(doc):
    """{(project, issue)} devagent refused: an issue held by a node of that project on a line that
    carries an ISSUE_NOT_ID report entry of the same project. Decided by kind and line only."""
    lines = {(e["project"], e["source_line"]) for e in doc["parse_report"]
             if e["kind"] == ISSUE_NOT_ID and e["source_line"] is not None}
    return {(project["project"], node["issue"]) for project in doc["projects"] for node in project["nodes"]
            if node["issue"] is not None and (project["project"], node["source_line"]) in lines}


def _issue_facts(doc, minor):
    """({(project, issue): IssueFacts}, skipped) over a checked document's read projects. An entry
    with none of FACT_KEYS carries nothing; one with some but not all, or with a value problem, is
    not carried and is named in `skipped`; a refused issue is not carried, and is named only when
    its entry also has a value problem."""
    refused = _refused(doc)
    facts, skipped = {}, []
    for i, project in enumerate(doc["projects"]):
        if project["status"] != "read":
            continue
        name, seen = project["project"], set()
        for j, entry in enumerate(project.get("issues", ())):
            if not any(key in entry for key in FACT_KEYS):
                continue
            at, issue = f"$.projects[{i}].issues[{j}]", entry.get("issue")
            issue = issue if _is_filled(issue) else None
            try:
                _need(issue is not None, f"{at}.issue", "not a non-empty string")
                _need(issue not in seen, f"{at}.issue", "used twice in this project")
                seen.add(issue)
                missing = next((key for key in FACT_KEYS if key not in entry), None)
                _need(missing is None, f"{at}.{missing}", f"missing {missing}")
                found = _entry_facts(entry, at, minor >= KIND_MINOR)
            except _Problem as e:
                skipped.append((name, issue, e.where, e.problem))
                continue
            if (name, issue) not in refused:
                facts[(name, issue)] = found
    return facts, tuple(skipped)


# --- devagent's report entries ----------------------------------------------------------------


def _cycle_lines(site):
    """The member lines, sorted, of each cycle Gantry finds among the site's open leaves."""
    if site.cycles is None:
        line_of = {leaf.key: leaf.line for leaf in site.leaves}
        keys = [leaf.key for leaf in site.leaves if leaf.open]
        site.cycles = [sorted(line_of[key] for key in cycle) for cycle in find_cycles(keys, site.links)]
    return site.cycles


def _dep_index(node):
    """The node's depends_on entries as a set, built once per node."""
    if node.dep_index is None:
        node.dep_index = frozenset(meta_values(node.meta.get("depends_on")))
    return node.dep_index


DEP_PREFIX = "depends_on '"


def _named_entry(node, message):
    """The depends_on entry a dep_unresolved message is about: the longest one
    it opens with (`depends_on '<entry>' ...`). Each `' ` in the message, from
    the right, ends one candidate, so the cost follows the message, not the
    node's entries."""
    if not message.startswith(DEP_PREFIX):
        return None
    start, index, end = len(DEP_PREFIX), _dep_index(node), len(message)
    while (end := message.rfind("' ", start, end + 1)) != -1:
        if message[start:end] in index:
            return message[start:end]
    return None


def _dispose(site, entry):
    """One devagent report entry's disposition: Gantry's ReportEntry when
    mapped, else SUPPRESSED or SHOWN. Only `near_miss_line` is mapped.

    `site` is the entry's project when the document holds it and it was read,
    else None. A CONSUMED kind never comes here: map_document keeps it in the
    actuals part. Every other entry leaves here as exactly one of the three, and
    nothing is suppressed unless a Gantry pass
    reports the same thing about the same node: gantry.deps (cycle,
    malformed_ref), gantry.crosssite (the foreign kinds), gantry.inputs
    (est_unparseable), gantry.attention (bad_h), gantry.trace (satisfies,
    objective) or this module (bad_priority, no_issue, duplicate_issue). A
    TWINS entry is suppressed only where Gantry's own entry of its twin kind
    is on its line, and a local dep_unresolved only where gantry.deps'
    unresolved_ref names the same entry (#203). The one exception is a leaf's
    thinking or checking warning: devagent's own bad_model entry for that key
    on that line covers it, and that entry is shown (#14).
    """
    kind, line, message = entry["kind"], entry["source_line"], entry["message"]
    named = kind in MAPPED or kind in SUPPRESSED_ALWAYS or kind in SUPPRESSED_BY_RULE
    if site is None or line is None or not named:
        return SHOWN
    node = site.by_line.get(line)
    if kind == "near_miss_line":
        # A near miss is not a node: one on a node's line is not what Gantry would report.
        if node is None:
            return ReportEntry(site.name, line, MAPPED[kind], SKIPPED_LINE.format(line=line, message=message))
        return SHOWN
    if node is None:
        return SHOWN
    is_leaf = not node.children
    is_open = node.glyph not in FINISHED_GLYPHS
    if kind == "dep_unresolved":
        about = _named_entry(node, message)
        if about is not None:
            ref = classify(about, site.name)
            if ref.kind != "local":
                return SUPPRESSED  # foreign or malformed: Gantry classifies and reports those itself
            if DEPS_MESSAGES["unresolved_ref"].format(line=line, entry=about) in site.own.get((line, TWINS[kind]), ()):
                return SUPPRESSED
    elif kind in TWINS:
        if (line, TWINS[kind]) in site.own:
            return SUPPRESSED
    elif kind == "est_unparseable":
        if is_leaf and is_open and node.est.kind == "unparseable":
            return SUPPRESSED
    elif kind in SUPPRESSED_ALWAYS:
        if "h" in node.meta:
            return SUPPRESSED
    elif kind == "dep_cycle":
        members = list(CYCLE_MEMBER_RE.finditer(message))
        # A member of another project makes it a cross-project cycle, which is no cycle of this file.
        if members and not any(m.group("project") for m in members):
            if sorted(int(m.group("line")) for m in members) in _cycle_lines(site):
                return SUPPRESSED
    elif kind == "parser_warning":
        # A defence: no devagent release words a warning about these keys today. A leaf's
        # thinking or checking warning goes only beside devagent's bad_model for that key on that
        # line (#14), which is shown; a row's model key is reported nowhere at the pin
        # (mtibbits/devagent#1236), so its warning is shown.
        match = WARNED_KEY_RE.match(message)
        key = match.group(1) if match else None
        if key in node.meta and (key in ("priority", "h") or (key == "depends_on" and is_leaf and is_open)
                                 or (key in ("satisfies", "objective") and is_leaf)
                                 or (key in MODEL_KEYS and is_leaf and (line, key) in site.bad_models)):
            return SUPPRESSED
    return SHOWN


def map_document(doc, *, source=DEFAULT_SOURCE) -> PortfolioInput:
    """A parsed portfolio document as a PortfolioInput. `doc` is never changed;
    `source` names it in an error."""
    try:
        generated, minor, wired, actuals_at = _check_shapes(doc, source)
        _check_parents(doc)
    except _Problem as e:
        raise _error("schema", source, where=e.where, problem=e.problem) from None
    models_ok = minor >= MODELS_MINOR
    sites = {raw["project"]: _read_site(raw["project"], raw["nodes"], models_ok)
             for raw in doc["projects"] if raw["status"] == "read"}
    for entry in doc["parse_report"]:
        site = sites.get(entry["project"])
        if site is not None and entry["kind"] == "bad_model" and entry["source_line"] is not None:
            site.bad_models.add((entry["source_line"], entry["message"].split(" ", 1)[0]))
    shown, consumed = [], []
    for entry in doc["parse_report"]:
        if entry["kind"] in CONSUMED:
            consumed.append(DevagentEntry(entry["project"], entry["source_line"], entry["kind"], entry["message"],
                                          cause=entry.get("cause") if minor >= CAUSE_MINOR else None))
            continue
        site = sites.get(entry["project"])
        disposition = _dispose(site, entry)
        if isinstance(disposition, ReportEntry):
            site.report.append(disposition)
        elif disposition == SHOWN:
            shown.append(DevagentEntry(entry["project"], entry["source_line"], entry["kind"], entry["message"]))
    projects = []
    for raw in doc["projects"]:
        name, status, reason = raw["project"], raw["status"], raw["status_reason"]
        if status == "read":
            data = _site_data(sites[name])
        else:
            # devagent's reason, as written.
            report = (ReportEntry(name, None, "site_unreadable", reason),) if status == "unreadable" else ()
            data = SiteData((), (), (), (), report, models_ok)
        projects.append(ProjectInput(name, status, reason, data))
    actuals = ActualsInput(wired, actuals_at, MappingProxyType(_slots(doc) if wired else {}), tuple(consumed))
    facts, skipped = _issue_facts(doc, minor)
    return PortfolioInput(tuple(projects), tuple(shown), generated, doc["schema_version"], actuals,
                          MappingProxyType(facts), skipped)
