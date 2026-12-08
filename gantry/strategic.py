"""The strategic page's model (#23): each site's backlog share against its
intended share, grouped under the business requirements it serves.

built_sites is the one definition of "built" every strategic figure uses
(summary status `built`, in config order). backlog_shares gives each built
site's open work as a share of all built sites' open work; strategic_model
adds the allocation that applies on the as-of date, the comparable intended
share (rescaled over the built sites), the gap between the two, the groups
and the headline. attach_effort (#25) adds the build's effort figures, which
gantry.actuals derives: each built site's effort and attention, its effort
gap against the same comparable intended share, the gap basis (effort only
when effort share is complete, else backlog and why) and the effort
headline, and the weekly rows per finished issue (#234), each built site's
and across them. Everything is in config order or the business
requirements' file order, so the page is byte-repeatable. Shares and gaps
stay unrounded here: the view rounds. Nothing here reads a file: the model is
made from a BuildResult and the portfolio file the build read once.
docs/strategic-page.md states the rules.
"""

import math
from dataclasses import dataclass, replace
from datetime import date

from gantry.inputs import scheduled
from gantry.links import page_href
from gantry.portfolio_file import Allocation, PortfolioEntry, intended_shares

# Why a built site's panel has no gap (Panel.gap_reason), in precedence order.
NO_GAP_NO_SHARE = "no intended share set"
NO_GAP_NO_OPEN_WORK = "no open work across built sites"
NO_GAP_SHARES_ZERO = "the built sites' intended shares sum to 0"

# The gap basis (GapBasis.kind): the gap to act on is each panel's effort gap, or its backlog gap.
BASIS_EFFORT, BASIS_BACKLOG = "effort", "backlog"
# Why the basis is backlog though effort was attached (GapBasis.reason), the first that applies: the
# page has no actuals to show, then some built site has, or may have, time not seen here (`parts` is
# the INCOMPLETE_PARTS that count a site, joined with PARTS_JOIN), then the operator-time total is 0.
# Not shown takes `reason` from the summary's text for it, after NO_DATA_PREFIX. A site's unseen time
# comes before the total, as in a share's own reason: an unseen site adds to no sum.
BASIS_NOT_SHOWN = "effort share not shown ({reason})"
BASIS_INCOMPLETE = "effort share incomplete ({parts})"
NO_DATA_PREFIX = "no data: "
PARTS_JOIN = ", "
# (a built site's effort state, the part for one such site, the part for `n` of them), in the order
# the reason names them. The states are gantry.actuals' INCOMPLETE_STATES, by name: that module
# imports this one.
INCOMPLETE_PARTS = (
    ("partial", "1 site partial", "{n} sites partial"),
    ("no_sessions", "1 site without sessions", "{n} sites without sessions"),
    ("no_actuals", "1 site without actuals", "{n} sites without actuals"),
    ("no_events", "1 site without event history", "{n} sites without event history"),
)
# Every text of the gap basis; docs/strategic-page.md states each one.
GAP_BASIS_TEXTS = (BASIS_NOT_SHOWN, BASIS_INCOMPLETE) + tuple(
    text for _, one, many in INCOMPLETE_PARTS for text in (one, many))


def built_sites(result) -> tuple[str, ...]:
    """The names of the sites with summary status `built`, in config order."""
    return tuple(s.name for s in result.summaries if s.status == "built")


@dataclass(frozen=True)
class SiteBacklog:
    """A built site's open work: its hours, its share of all built sites'
    hours (percent, unrounded; None when that total is 0) and the counts the
    page qualifies them with."""

    hours: float
    share: float | None
    unestimated_count: int
    non_time: dict  # as Totals.non_time: {unit: {"quantity", "leaves"}}


@dataclass(frozen=True)
class Panel:
    site: str
    built: bool
    href: str | None  # the site's page from the output folder's top; None when not built
    reason: str | None  # why not built
    open_leaves: int | None
    held_out: int  # open leaves held out by a cycle: open, but in no hour figure
    backlog: SiteBacklog | None
    estimates: str | None  # the estimates file read, by name; None when none was read
    intended: int | float | None  # the applying allocation's share, as given; None when it has none
    comparable: float | None  # intended rescaled over the built sites' shares; None when not comparable
    gap: float | None  # |backlog share - comparable|, unrounded
    serves: tuple[str, ...]  # the business requirement IDs the portfolio file's serves lists, as text
    gap_reason: str | None = None  # why a built site has no gap (a NO_GAP_* text); None with a gap or not built
    thieves: object = None  # a thieves.Thieves, attached by the build (#29); None when not derived
    # Attached by attach_effort (#25); all None until then, and on a site that is not built.
    effort: object = None  # the site's actuals.SiteEffort
    attention: object = None  # the site's actuals.SiteAttention
    effort_gap: float | None = None  # |comparable - effort share|, unrounded; None when either is missing
    # Why a site with an effort share has no effort gap: NO_GAP_NO_SHARE or NO_GAP_SHARES_ZERO. None with
    # a gap, and with no effort share: the site's effort state says why then.
    effort_gap_reason: str | None = None
    # Attached by attach_effort with the weekly rows (#234): the site's actuals.WeekRow tuple. None until
    # then, and on a site that is not built.
    pace: object = None


@dataclass(frozen=True)
class Group:
    kind: str  # "br", "no_requirement", "no_share" or "not_built"
    br_id: str | None
    text: str | None  # the business requirement's text only
    sites: tuple[str, ...]
    intended_sum: int | float | None  # the members' shares as given; None when no member has one
    backlog_sum: float | None  # the built members' backlog shares; None when none is shown
    unestimated: int  # the built members' unestimated leaves


@dataclass(frozen=True)
class GapBasis:
    """The gap to act on, for the largest-gap headline and the conflicting-priorities thief: each
    panel's effort gap (`effort`) or its backlog gap (`backlog`)."""

    kind: str  # BASIS_EFFORT or BASIS_BACKLOG
    reason: str | None  # why it is backlog though effort was attached (a BASIS_* text); None otherwise


@dataclass(frozen=True)
class StrategicModel:
    as_of: date  # the build's as-of date
    configured: bool  # whether the config names a portfolio file
    allocation: Allocation | None  # the allocation that applies on as_of
    panels: dict[str, Panel]  # {site: Panel}, config order
    groups: tuple[Group, ...]
    total_hours: float
    total_unestimated: int
    off_not_built: int | float  # intended share on sites that were not built
    off_not_in_config: int | float  # intended share on names that are not sites
    headline: Panel | None  # the built site with the largest gap; the first in config order on a tie
    report: tuple[PortfolioEntry, ...]  # the build's portfolio entries, in report order
    fires_no_site: object = None  # a thieves.NoSiteFires, attached by the build (#29)
    # Attached by attach_effort (#25). Until then nothing says effort, and the basis is backlog.
    effort: object = None  # the build's actuals.EffortSummary
    gap_basis: GapBasis = GapBasis(BASIS_BACKLOG, None)
    # The built site with the largest effort gap, the first in config order on a tie; None unless the
    # gap basis is effort.
    effort_headline: Panel | None = None
    # The built sites with time not seen here, which the total of every shown share misses; 0 when no
    # share is shown.
    incomplete_sites: int = 0
    # The band (#24), attached by every full build; the None defaults are for direct test constructors only.
    milestone: object = None  # a milestone.MilestoneStatus
    binding: object = None  # a binding.BindingStatus
    # The weekly rows across built sites (#234), an actuals.PaceAcross attached by attach_effort; None
    # until then, and when no site is built.
    pace_all: object = None

    @property
    def projects(self) -> tuple[str, ...]:
        return tuple(self.panels)

    @property
    def backlog(self) -> dict:
        """{built site: SiteBacklog}, config order."""
        return {name: p.backlog for name, p in self.panels.items() if p.built}


def replace_panels(model, panels, **changes) -> StrategicModel:
    """The model with `panels` in place of its own, each headline re-pointed to
    its new panel object unless `changes` sets it."""
    def moved(panel):
        return panels[panel.site] if panel is not None else None

    return replace(model, **{"panels": panels, "headline": moved(model.headline),
                             "effort_headline": moved(model.effort_headline), **changes})


def largest_gap(panels, gap_of) -> Panel | None:
    """The panel of `panels` (in config order) with the largest gap, `gap_of(panel)`; None when no
    panel has one. The one ranking, for both headlines: gaps a float hair apart are a tie (two
    built sites with shares always tie), and a tie keeps config order."""
    best, largest = None, None
    for panel in panels:
        gap = gap_of(panel)
        if gap is not None and (best is None or (gap > largest and not math.isclose(
                gap, largest, rel_tol=1e-9, abs_tol=1e-9))):
            best, largest = panel, gap
    return best


def _with_effort(panel, effort, attention) -> Panel:
    """A built site's panel with its effort attached, and its effort gap against the same
    comparable intended share the backlog gap is taken against."""
    share = effort.effort_share
    gap = abs(panel.comparable - share) if share is not None and panel.comparable is not None else None
    # With a share and no gap, nothing is comparable: _gap_reason's first reason, or its last.
    reason = _gap_reason(panel.intended, share) if share is not None and gap is None else None
    return replace(panel, effort=effort, attention=attention, effort_gap=gap, effort_gap_reason=reason)


def _gap_basis(summary) -> GapBasis:
    """Effort only when effort share is complete (the summary's `complete`); else backlog, and why.
    A summary of a page with no actuals still counts each site's state: its one reason is given,
    never those counts."""
    if summary.complete:
        return GapBasis(BASIS_EFFORT, None)
    states = [site.state for site in summary.sites.values()]
    parts = [(one if count == 1 else many).format(n=count)
             for state, one, many in INCOMPLETE_PARTS if (count := states.count(state))]
    if parts and summary.no_data is None:
        return GapBasis(BASIS_BACKLOG, BASIS_INCOMPLETE.format(parts=PARTS_JOIN.join(parts)))
    return GapBasis(BASIS_BACKLOG, BASIS_NOT_SHOWN.format(
        reason=summary.effort_reason.removeprefix(NO_DATA_PREFIX)))


def attach_effort(model, summary, attention, pace, pace_all) -> StrategicModel:
    """The model with the effort figures of its build attached (#25): `summary` is
    actuals.effort_summary's EffortSummary and `attention` is
    actuals.attention_per_finished_issue's {built site: SiteAttention}, both of the BuildResult
    the model was made from.

    Each built panel gets its SiteEffort, its SiteAttention and its effort gap; the model gets the
    summary, the gap basis, the effort headline (only on the effort basis: effort share is acted
    on only when it is complete) and the count of sites with time not seen here. This is the one
    place an effort gap is computed and the basis decided: nothing else works either out again.
    The backlog figures and the headline are untouched. A built site missing from `summary` or
    `attention` is a KeyError: a fault, never a panel without effort.

    `pace` is actuals.pace_per_finished_issue's {built site: week rows} and `pace_all`
    actuals.pace_across's PaceAcross (#234): each built panel gets its site's rows (a built site
    missing from `pace` is a KeyError too) and the model gets `pace_all` as given. Both are
    required; `None, None` attaches no weekly rows.
    """
    panels = {name: _with_effort(panel, summary.sites[name], attention[name]) if panel.built else panel
              for name, panel in model.panels.items()}
    if pace is not None:
        panels = {name: replace(panel, pace=pace[name]) if panel.built else panel for name, panel in panels.items()}
    basis = _gap_basis(summary)
    headline = largest_gap(panels.values(), lambda panel: panel.effort_gap) if basis.kind == BASIS_EFFORT else None
    shown = summary.effort_shown or summary.token_shown
    return replace_panels(model, panels, effort=summary, gap_basis=basis, effort_headline=headline,
                          incomplete_sites=summary.incomplete_sites if shown else 0, pace_all=pace_all)


def backlog_shares(result) -> dict[str, SiteBacklog]:
    """{built site: SiteBacklog}, in config order, from the same totals the
    site's summary took its hours from."""
    built = built_sites(result)
    total = sum(result.inputs[name].totals.hours for name in built)
    out = {}
    for name in built:
        inputs = result.inputs[name]
        totals = inputs.totals
        out[name] = SiteBacklog(totals.hours, totals.hours / total * 100 if total else None,
                                totals.unestimated_count, totals.non_time)
    return out


def _panel(result, summary, backlog, shares, built_sum, portfolio) -> Panel:
    name = summary.name
    intended = shares.get(name)
    serves = tuple(str(rid) for rid in portfolio.serves.get(name, ())) if portfolio is not None else ()
    if summary.status != "built":
        return Panel(site=name, built=False, href=None, reason=summary.reason, open_leaves=None, held_out=0,
                     backlog=None, estimates=None, intended=intended, comparable=None, gap=None, serves=serves)
    inputs = result.inputs[name]
    site = backlog[name]
    comparable = intended / built_sum * 100 if intended is not None and built_sum > 0 else None
    gap = abs(site.share - comparable) if site.share is not None and comparable is not None else None
    return Panel(site=name, built=True, href=page_href(name, from_top=True), reason=None,
                 open_leaves=summary.open_leaves, held_out=summary.open_leaves - len(scheduled(inputs.data)),
                 backlog=site, estimates=inputs.estimates.name if inputs.estimates is not None else None,
                 intended=intended, comparable=comparable, gap=gap, serves=serves,
                 gap_reason=_gap_reason(intended, site.share) if gap is None else None)


def _gap_reason(intended, share) -> str:
    """Why a built site has no gap, the first that applies (D1)."""
    if intended is None:
        return NO_GAP_NO_SHARE
    if share is None:
        return NO_GAP_NO_OPEN_WORK
    return NO_GAP_SHARES_ZERO


def _group(kind, br_id, text, sites, panels) -> Group:
    given = [panels[s].intended for s in sites if panels[s].intended is not None]
    built = [panels[s].backlog for s in sites if panels[s].built]
    # A built site's share is None only when no built site has open hours, so all of them are or none are.
    site_shares = [b.share for b in built if b.share is not None]
    return Group(kind, br_id, text, tuple(sites), sum(given) if given else None,
                 sum(site_shares) if site_shares else None, sum(b.unestimated_count for b in built))


def strategic_model(result, as_of=None) -> StrategicModel:
    """The strategic page's model for a BuildResult, from the build's one
    read of the portfolio file and its report entries, at `as_of` (the
    config's as-of date when None)."""
    portfolio = result.portfolio
    as_of = as_of if as_of is not None else result.config.as_of
    projects = tuple(s.name for s in result.summaries)
    backlog = backlog_shares(result)
    built = tuple(backlog)
    allocation = intended_shares(portfolio, as_of) if portfolio is not None else None
    shares = allocation.shares if allocation is not None else {}
    built_sum = sum(shares[name] for name in built if name in shares)
    panels = {s.name: _panel(result, s, backlog, shares, built_sum, portfolio) for s in result.summaries}

    groups, placed = [], set()
    if portfolio is not None:
        for key, req in portfolio.brs.requirements.items():
            sites = [name for name in built if key in panels[name].serves]
            placed.update(sites)
            groups.append(_group("br", key, req.text, sites, panels))
    unplaced = [name for name in built if name not in placed]
    fixed = (("no_requirement", [name for name in unplaced if name in shares]),
             ("no_share", [name for name in unplaced if name not in shares]),
             ("not_built", [name for name in projects if name not in built]))
    groups += [_group(kind, None, None, sites, panels) for kind, sites in fixed if sites]

    return StrategicModel(
        as_of=as_of, configured=portfolio is not None, allocation=allocation, panels=panels,
        groups=tuple(groups), total_hours=sum(b.hours for b in backlog.values()),
        total_unestimated=sum(b.unestimated_count for b in backlog.values()),
        off_not_built=sum(v for name, v in shares.items() if name in projects and name not in built),
        off_not_in_config=sum(v for name, v in shares.items() if name not in projects),
        headline=largest_gap(panels.values(), lambda panel: panel.gap), report=tuple(result.portfolio_entries))
