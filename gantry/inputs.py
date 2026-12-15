"""A site's optional inputs joined onto its parsed WBS.md (#10).

apply_inputs gives every open leaf an estimate, model tiers and flags from
what the site records, and computes the site's totals:

- hours: the leaf's time value from devagent's typed `est` (its bounds, a
  range at its midpoint; gantry/portfolio_json.py, #13), else the default
  unit (`unestimated`). An estimates-file row's hours are never read;
- model tiers: the portfolio JSON's, for a leaf with a `wbs` class
  (gantry/portfolio_json.py, #14); for any other leaf its estimates-file
  row's, if a tier cell is filled. Each leaf has one source: a class the
  JSON leaves out is never filled from the row. `models_from_estimates_file`
  counts the open leaves whose tiers came from a row;
- effort and flags: the leaf's estimates-file row, if any, whatever the
  source of its tiers.

The totals cover the leaves the schedule plans (`scheduled`): open and not
held out by a cycle. Every input that is missing or bad is a report entry.
docs/worksite-page.md states the rules and the totals contract.
"""

from dataclasses import dataclass, replace
from datetime import date
from typing import NamedTuple

from gantry import priority
from gantry.estimates_file import find_estimates_file, read_estimates_file
from gantry.model import Estimate, Leaf, Models, ReportEntry, SiteData, Totals, report_order

NO_TIERS = "no per-leaf model tiers recorded"
# The report's no_model_tiers text when the document's schema carries no `models` (#14).
NO_TIERS_SCHEMA = NO_TIERS + "; the portfolio document's schema version carries no model tiers (they arrive in 1.2)"
UNEST_WHAT = {"absent": "no est:", "placeholder": "a placeholder est:", "non_time": "a non-time est:",
              "unparseable": "an unparseable est:", "zero_hour": "a zero-hour est:"}
# The label of an `est` estimate's provenance, by devagent's `est.src` (#13). Fixed texts: a src
# outside the contract already reads as None, so no value from the document becomes a label.
PROVENANCE_LABELS = {"confirmed": "confirmed estimate", "derived": "derived from history", None: "set by the operator"}
MESSAGES = {
    # `{raw}` is the est as devagent wrote it, quoted, or `(none)` (_raw_text).
    "est_unparseable": "WBS.md line {line}: est {raw} on {key!r} is not a time, a placeholder or a quantity "
                       "with a unit; it is not used",
    "est_unparseable_class": "WBS.md line {line}: est {raw} on {key!r} has a class this reader does not know; "
                             "it is not used",
    "est_unparseable_bound": "WBS.md line {line}: est {raw} on {key!r} has an hour bound that is negative, "
                             "inverted or too large; it is not used",
    "unestimated": "WBS.md line {line}: {key!r} has {what}; it is scheduled at the default unit",
    "no_priority": "{n} open leaves have no priority and count as P3",
    "no_priority_one": "1 open leaf has no priority and counts as P3",
    "models_from_estimates_file": "model tiers from the estimates file: {n} leaves",
    "models_from_estimates_file_one": "model tiers from the estimates file: 1 leaf",
    "unmatched": "estimates file {name!r} line {line}: #{n} names no WBS.md line",
    "leading_zero": "; it has a leading zero, so it is read as Issue-{n}, not Issue-{bare}",
}


@dataclass(frozen=True)
class EstimatesSource:
    name: str
    date: date | None
    bad_date: str | None = None  # the name's date text when it is not a valid date


@dataclass(frozen=True)
class Inputs:
    data: SiteData
    totals: Totals
    estimates: EstimatesSource | None  # None: no file was read, or it held no # table


def scheduled(data) -> list[Leaf]:
    """The leaves a page schedules: open and not held out by a cycle."""
    return [leaf for leaf in data.leaves if leaf.open and leaf.key not in data.held_out]


def span(leaf, unit) -> tuple[float, float, bool]:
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


class SiteItems(NamedTuple):
    """A site's schedule items and what they are built from (site_items)."""
    work: list[Leaf]  # scheduled(data)
    links: list[tuple[str, str]]  # data.links between two scheduled leaves
    eff: dict[str, int]  # priority.effective(work, links)
    spans: dict[str, tuple[float, float, bool]]
    items: list[dict]  # {key, hours, preds, eff_priority, wbs_index}, in work order
    unestimated: frozenset[str]


def site_items(data, default_unit_hours) -> SiteItems:
    """The schedule items of a site's scheduled leaves: the one builder the
    page model and the page's trace data both call (#136). A leaf with no
    Estimate is planned at `default_unit_hours`."""
    work = scheduled(data)
    keyset = {leaf.key for leaf in work}
    links = [(a, b) for a, b in data.links if a in keyset and b in keyset]
    eff = priority.effective(work, links)
    spans = {leaf.key: span(leaf, default_unit_hours) for leaf in work}
    wbs_index = {leaf.key: i for i, leaf in enumerate(data.leaves)}
    preds = {leaf.key: [] for leaf in work}
    for a, b in links:
        preds[b].append(a)
    items = [{"key": k, "hours": (lo + hi) / 2, "preds": preds[k], "eff_priority": eff[k],
              "wbs_index": wbs_index[k]} for k, (lo, hi, _) in spans.items()]
    return SiteItems(work, links, eff, spans, items, frozenset(k for k, (_, _, unest) in spans.items() if unest))


def has_tiers(leaves) -> bool:
    """Whether any of `leaves` records a model tier."""
    return any(leaf.models is not None and (leaf.models.thinking or leaf.models.checking) for leaf in leaves)


def _raw_text(raw):
    """An est's raw text for a message: quoted, a bracket list as a list, None as `(none)`."""
    if raw is None:
        return "(none)"
    return repr(list(raw)) if isinstance(raw, tuple) else repr(raw)


def _estimate(e, unit, effort):
    """A leaf's Estimate from its EstValue: a time value with hours, else the default unit.
    A time value whose midpoint is 0 is unestimated (`zero_hour`): the schedule plans no 0-hour leaf."""
    if e.kind == "time" and (e.lo_h + e.hi_h) / 2 > 0:
        return Estimate(e.lo_h, e.hi_h, "est", "time", effort, PROVENANCE_LABELS[e.src])
    return Estimate(unit, unit, "default", "zero_hour" if e.kind == "time" else e.kind, effort, None)


def site_totals(leaves, unit) -> Totals:
    """The totals over `leaves`; a leaf with no estimate counts at `unit`. A
    non-time value is summed per unit; rows are never summed."""
    hours = lo = hi = 0
    unestimated = 0
    non_time = {}
    for leaf in leaves:
        est = leaf.estimate
        if est is None or est.source == "default":
            unestimated += 1
        a, b = (est.lo_h, est.hi_h) if est is not None else (unit, unit)
        hours += (a + b) / 2
        lo += a
        hi += b
        value = leaf.est
        if value.kind == "non_time":
            entry = non_time.setdefault(value.unit, {"quantity": 0, "leaves": 0})
            entry["quantity"] += value.quantity
            entry["leaves"] += 1
    return Totals(hours, lo, hi, unestimated, non_time)


def apply_inputs(roots, site, data, config) -> Inputs:
    """`data` with each open leaf's inputs filled in, its totals and the file
    read; the estimates file is found and read under the run's `roots`."""
    found = find_estimates_file(roots, site, config)
    report = list(found.report)
    rows, source = {}, None
    if found.path is not None:
        estimates = read_estimates_file(roots, found.path, site.name, found.name, key=found.key)
        report += estimates.report
        if estimates.read:
            rows, source = estimates.rows, EstimatesSource(found.name, found.date, found.bad_date)
    unit = config.default_unit_hours

    holders = {node.key: node for node in (*data.rows, *data.leaves)}
    for key, row in rows.items():
        if key not in holders:
            n = key.removeprefix("Issue-")
            message = MESSAGES["unmatched"].format(name=found.name, line=row.line, n=n)
            # The zero is kept: #012 joins only Issue-012, so say so (#108).
            if len(n) > 1 and n.startswith("0"):
                message += MESSAGES["leading_zero"].format(n=n, bare=n.lstrip("0") or "0")
            report.append(ReportEntry(site.name, None, "estimates_row_unmatched", message))

    held = set(data.held_out)
    leaves = []
    from_file = 0  # open leaves whose tiers came from their row, held-out ones included
    for leaf in data.leaves:
        if not leaf.open:
            leaves.append(leaf)
            continue
        value = leaf.est
        row = rows.get(leaf.key)
        effort = row.effort if row is not None else None
        estimate = _estimate(value, unit, effort)
        models = leaf.models if leaf.models is not None and leaf.models.source == "wbs" else None
        if models is None and row is not None and (row.thinking or row.checking):
            models = Models(row.thinking, row.checking, "estimates_file")
            from_file += 1
        leaves.append(replace(leaf, estimate=estimate, models=models, flags=row.flags if row else None))
        if value.kind == "unparseable":
            text = MESSAGES["est_unparseable" + ("_" + value.why if value.why else "")]
            report.append(ReportEntry(site.name, leaf.line, "est_unparseable", text.format(
                line=leaf.line, raw=_raw_text(value.raw), key=leaf.key)))
        if estimate.source == "default" and leaf.key not in held:
            report.append(ReportEntry(site.name, leaf.line, "unestimated", MESSAGES["unestimated"].format(
                line=leaf.line, key=leaf.key, what=UNEST_WHAT[estimate.est_kind])))

    no_priority = sum(leaf.open and leaf.priority is None for leaf in leaves)
    if no_priority:
        message = MESSAGES["no_priority_one"] if no_priority == 1 else MESSAGES["no_priority"].format(n=no_priority)
        report.append(ReportEntry(site.name, None, "no_priority", message))
    if from_file:
        message = (MESSAGES["models_from_estimates_file_one"] if from_file == 1
                   else MESSAGES["models_from_estimates_file"].format(n=from_file))
        report.append(ReportEntry(site.name, None, "models_from_estimates_file", message))
    data = replace(data, leaves=tuple(leaves))
    work = scheduled(data)
    if not has_tiers(work):
        message = NO_TIERS if data.schema_models else NO_TIERS_SCHEMA
        report.append(ReportEntry(site.name, None, "no_model_tiers", message))
    report = data.report + tuple(report)
    data = replace(data, report=tuple(sorted(report, key=report_order)))
    return Inputs(data, site_totals(work, unit), source)
