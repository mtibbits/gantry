"""The strategic page (#23): one panel per configured project, grouped under
the business requirements each built site serves, and the index's three
slots, all from one StrategicModel.

render_strategic writes the page; index_slots gives the index its headline,
each built site's backlog share and the link to the page. Every figure is a
span carrying data-figure (a kind from FIGURE_KINDS), data-source and, for
the kinds that count unestimated leaves, data-unestimated; on this page a
visible source span follows it. Record text reaches the page only through
esc, fill and embed_json; a not-built name goes through shown(). There is no
page script: the one script element is the gantry-data JSON block.

The effort figures (#25) are read from the model the build attached them to
(gantry.strategic's attach_effort): the coverage line, each built panel's
operator-time and token share, its effort gap, the issues worked in the
effort window and its attention per finished issue; then (#234) each built
panel's weekly rows per finished issue and the block across built sites
under the totals. A share with no value shows its reason, never a 0; a mark
is a suffix inside its figure's text. Nothing here works a share, a gap or
the gap basis out again.
docs/strategic-page.md states the page.
"""

import datetime
from typing import NamedTuple

from gantry import actuals, binding, render, thieves
from gantry.links import leaf_href
from gantry.portfolio_file import PORTFOLIO_LABEL, format_entry
from gantry.render import Markup, embed_json, esc, fill
from gantry.sites import shown
from gantry.stamp import _aware
from gantry.strategic import BASIS_EFFORT
from gantry.views import nav, week
from gantry.views.index import NOT_BUILT, OPEN_LEAVES, OPEN_LEAVES_ONE, REPORT_NONE, _part
from gantry.views.worksite import DOT, _count_line, _includes, _num1, _round

TITLE = "Strategic page"
PLANS_ONLY = "plans and estimates only"
NO_PORTFOLIO = "no portfolio file configured"
TOTAL = "Open work across built sites: {hours} h{inc}"
SITE_ONLY_NOTE = "Site-only units are left out of totals across sites."
OFF_PAGE = "Intended share outside the gap comparison: {parts}."
OFF_NOT_BUILT = "{pct} on projects not built"
OFF_NOT_IN_CONFIG = "{pct} on projects not in devagent's config"
GAPS_NOTE = "Gaps compare each intended share rescaled over built sites."
OVERLAP_NOTE = "Groups overlap when a site serves several requirements, so group sums do not add up to the total."
GROUP_BR = "{id}: {text}"
GROUP_NO_REQUIREMENT = "Serves no listed requirement"
GROUP_NO_SHARE = "No intended share set"
GROUP_NOT_BUILT = "Not built"
NO_BUILT_SITE = "no built site serves this requirement"
SUM_INTENDED = "intended {pct} as given"
SUM_BACKLOG = "backlog share {pct}"
NOTHING_TO_SUM = "nothing to sum"
OPEN_WORK = "{leaves}, {hours} h{inc}"
HELD_OUT = "; {n} held out by a cycle, not in hours"
NON_TIME = ("also {quantity} {unit} in this site's own unit, left out of totals across sites; {count}, "
            "{n} of them at the default unit (counted as unestimated)")
NON_TIME_LEAVES = "{n} leaves"
NON_TIME_LEAF = "1 leaf"
INTENDED = "intended {pct} (allocation from {date})"
INTENDED_NONE = "no intended share set"
BACKLOG = "backlog share, not effort: {pct}{inc}"
NO_OPEN_WORK = "no open work"
GAP = "gap {points} points against intended {comparable} rescaled over built sites"
NOT_BUILT_BACKLOG = "no page, so no open work counted"
NOT_BUILT_SERVES = "names {ids} in serves"
REPORT_HEADING = "missing or unreadable"
HEADLINE = "Largest share gap: {site}, intended {intended}, backlog share {backlog}{inc} (backlog share, not effort)"
HEADLINE_NO_SHARES = "no intended shares set"
HEADLINE_NO_GAP = ("Largest share gap: none, no built site has both a backlog share and a comparable intended share "
                   "(backlog share, not effort)")
# The headline on the effort basis (#25): effort share is complete, so the gap named is the effort gap.
HEADLINE_EFFORT = ("Largest share gap: {site}, intended {intended}, operator-time share {effort} "
                   "(operator-time share, last {weeks} weeks)")
HEADLINE_EFFORT_NO_GAP = ("Largest share gap: none, no built site has both an operator-time share and a comparable "
                          "intended share (operator-time share, last {weeks} weeks)")
INDEX_SHARE = "backlog share {pct}"
STRATEGIC_PAGE = "strategic"
STRATEGIC_FILE = f"{STRATEGIC_PAGE}.html"
VIEW_LINK = ("Strategic page", STRATEGIC_FILE)

# The effort figures (#25). `{weeks}` is the effort window's number; `{count}` is ISSUE_ONE or ISSUES.
COVERED_AS_OF, COVERED_NO_TIME = "actuals as of {time}, ", "actuals "
COVERED = ("covering sessions from hosts: {hosts}; only sessions whose archives reached this build machine "
           "are counted")
LEAVES_COUNT = "; only issues that are leaves of a built site count"
COVERAGE = COVERED_AS_OF + COVERED + LEAVES_COUNT
COVERAGE_NO_TIME = COVERED_NO_TIME + COVERED + LEAVES_COUNT  # in sample mode, and when the document names no time
NOTE_WHOLE_TIME = "each issue's whole time counts in the window holding its last work event"
NOTE_TOKENS = "token share counts only tokens attributed to issues"
SHARES_INCOMPLETE = "shares incomplete: {n} sites have time not seen here, so every share's total misses it"
SHARES_INCOMPLETE_ONE = "shares incomplete: 1 site has time not seen here, so every share's total misses it"
EFFORT = "operator time, last {weeks} weeks: {pct}"
TOKEN = "tokens, last {weeks} weeks: {pct}"
EFFORT_GAP = "effort gap {points} points against intended {comparable} rescaled over built sites"
# The marks: suffixes of a shown share or effort gap, in this order.
MARK_PARTIAL = ", partial: {count} without actuals here"
MARK_NO_WORK = ", no recorded work in the last {weeks} weeks"  # on a share only: it follows the 0%
MARK_INCOMPLETE = ", incomplete"
ISSUES = "{n} issues"
ISSUE_ONE = "1 issue"
# Why a built site has no share on a page that has actuals, by its effort state.
NO_SITE_ACTUALS = "no data: no actuals for this site"
NO_SITE_EVENTS = "no data: event history not read for this site"
NO_SITE_SESSIONS = "no data: worked in the last {weeks} weeks with no sessions recorded for those issues here"
STATE_REASONS = {actuals.NO_ACTUALS: NO_SITE_ACTUALS, actuals.NO_EVENTS: NO_SITE_EVENTS,
                 actuals.NO_SESSIONS: NO_SITE_SESSIONS}
ACTUALS_UNSEEN = "{count} worked in the last {weeks} weeks without actuals here"
# A row of the list of issues worked in the window: its id, linked to its leaf, then its figures.
ISSUE_ROW = "{issue}: {actuals}"
ISSUE_ACTUALS = "{tokens} tokens, agent {agent} h, operator {operator} h"
ISSUE_NO_ACTUALS = "no actuals here"
ATTENTION = "{month}: {hours} h per finished issue ({count})"
ATTENTION_NONE = "{month}: none"
MONTH_TO_DATE = "{month} to {as_of}"  # the as-of date's month, which runs only to that date
FINISHED_UNSEEN = "{n} finished without actuals"
FINISHED_UNDATED = "{n} finished without a finish date"
# Agent time, operator time and tokens per finished issue, week by week (#234, FR-31). `{count}` is
# ISSUE_ONE or ISSUES in PACE, SITE_ONE or SITES in PACE_LEFT_OUT.
PACE_HEADING = "per finished issue, week by week"
PACE_ALL_HEADING = "per finished issue across built sites, week by week"
WEEK = "week of {monday}"
WEEK_TO_DATE = "week of {monday} to {as_of}"  # the as-of date's week, which runs only to that date
PACE = "{week}: agent {agent} h, operator {operator} h, {tokens} tokens per finished issue ({count})"
PACE_NONE = "{week}: none"
PACE_NOTE = ("each issue counts whole in the week it finished; per issue, not per line of change; "
             "weeks with few issues swing widely")
PACE_LEFT_OUT = ", leaving out {count} whose finished issues cannot be dated here"
SITES = "{n} sites"
SITE_ONE = "1 site"
PACE_NO_SITE = "no data: no site's finished issues can be dated here"
# The links to the look-back pages (#300): on a week's row of the block across built sites, or once when
# no row can link. Neither gives a count: a row and its look-back page can differ by an issue
# (docs/look-back.md).
LOOK_BACK_WEEK = "look-back of this week"
LOOK_BACK_NEWEST = "Look-back of the newest finished week"
# A week row's second line (#235): how the busy time and the tokens of its issues divide, each part
# its value or its reason (gantry.actuals' NO_BUSY_* and NO_TOKEN_* texts). Each share is half up.
SPLIT_TIME = "tests {tests}%, CI {ci}%, model {model}% of busy time"
SPLIT_TOKENS = "Fable {fable}% of tokens"
SPLIT = "{time}; {tokens}"

# A leaf's hours come from its WBS.md est: (devagent's reading, #13); the estimates file gives none.
SOURCE_HOURS = "WBS.md"
SOURCE_INTENDED = "the portfolio file, allocation from {date}"
SOURCE_COMPUTED = "computed from open work"
SOURCE_TOTAL = "each built site's WBS.md"
SOURCE_HEADLINE = "computed from open work and the portfolio file, allocation from {date}"
SOURCE_GROUP_NONE = "no intended or backlog share in this group"
SOURCE_ACTUALS = "the portfolio JSON's actuals"
SOURCE_EFFORT_GAP = "the portfolio JSON's actuals and the portfolio file, allocation from {date}"

# The band (#24): the autonomy milestone's state and the binding resource.
MILESTONE_TITLE = "Autonomy milestone"
MILESTONE_NOT_KNOWN = "milestone not known: the portfolio file's settings were not read"
MILESTONE_NOT_CONFIGURED = "no milestone configured"
MILESTONE_NOT_READABLE = "milestone not readable: see the portfolio report"
MILESTONE_NAMED = "{label} ({site} {issue})"  # the prefix of every state from unknown_project on
MILESTONE_STATE = "{named}: {state}"
MILESTONE_UNKNOWN_PROJECT = "names a project not in this installation"
MILESTONE_NOT_BUILT = "site " + NOT_BUILT
MILESTONE_NO_LEAF = "names no leaf"
MILESTONE_REACHED = "reached"
MILESTONE_SKIPPED = "skipped"
MILESTONE_NOT_REACHED = "not reached: {state}"
MILESTONE_DUPLICATES = "; names {n} leaves; the first is shown"
BINDING_POOL = "binding resource: {pool} (week plan basis)"
BINDING_NONE = "binding resource: none ran out in the planned week (week plan basis)"
BINDING_NO_DATA = "binding resource: no data"
BINDING_NO_DATA_REASON = "binding resource: no data: {reason}"
INDEX_BINDING_POOL = "binding: {pool} (week plan basis)"
INDEX_BINDING_NONE = "binding: none ran out (week plan basis)"
INDEX_BINDING_NO_DATA = "binding: no data"  # never with the reason: the strategic page gives it
INDEX_CLAUSE = "; "  # between the share-gap headline and the binding clause
SOURCE_MILESTONE_LEAF = "WBS.md of {site} and the portfolio file"
SOURCE_BINDING = week.SOURCE  # one constant: the week view's binding line and the band name one source
SOURCE_BINDING_UNDATED = "the week plan of this build"
# An open leaf's state in the issue's words, the band's own (the site page says "blocked");
# a state not here shows as its own text.
LEAF_STATE_WORDS = {"pending": "pending", "in_progress": "in progress", "stuck": "stuck",
                    "blocked_external": "blocked externally", "parked": "parked"}
# The milestone states that read no Milestone, with their text and source.
MILESTONE_BARE = {"no_portfolio_file": (NO_PORTFOLIO, NO_PORTFOLIO),
                  "not_known": (MILESTONE_NOT_KNOWN, PORTFOLIO_LABEL),
                  "not_configured": (MILESTONE_NOT_CONFIGURED, PORTFOLIO_LABEL),
                  "not_readable": (MILESTONE_NOT_READABLE, PORTFOLIO_LABEL)}

# Every text the page or the index can show; docs/strategic-page.md states each one.
STRATEGIC_TEXTS = (
    TITLE, PLANS_ONLY, NO_PORTFOLIO, TOTAL, SITE_ONLY_NOTE, OFF_PAGE, OFF_NOT_BUILT, OFF_NOT_IN_CONFIG, GAPS_NOTE,
    OVERLAP_NOTE, GROUP_BR, GROUP_NO_REQUIREMENT, GROUP_NO_SHARE, GROUP_NOT_BUILT, NO_BUILT_SITE, SUM_INTENDED,
    SUM_BACKLOG, NOTHING_TO_SUM, OPEN_WORK, HELD_OUT, NON_TIME, NON_TIME_LEAVES, NON_TIME_LEAF,
    INTENDED, INTENDED_NONE, BACKLOG, NO_OPEN_WORK, GAP, NOT_BUILT_BACKLOG, NOT_BUILT_SERVES,
    REPORT_HEADING, HEADLINE, HEADLINE_NO_SHARES, HEADLINE_NO_GAP, HEADLINE_EFFORT, HEADLINE_EFFORT_NO_GAP,
    INDEX_SHARE, SOURCE_HOURS,
    SOURCE_INTENDED, SOURCE_COMPUTED, SOURCE_TOTAL, SOURCE_HEADLINE, SOURCE_GROUP_NONE,
    COVERAGE, COVERAGE_NO_TIME, NOTE_WHOLE_TIME, NOTE_TOKENS, SHARES_INCOMPLETE, SHARES_INCOMPLETE_ONE, EFFORT,
    TOKEN, EFFORT_GAP, MARK_PARTIAL, MARK_NO_WORK, MARK_INCOMPLETE, ISSUES, ISSUE_ONE, NO_SITE_ACTUALS,
    NO_SITE_EVENTS, NO_SITE_SESSIONS, ACTUALS_UNSEEN, ISSUE_ROW, ISSUE_ACTUALS, ISSUE_NO_ACTUALS, ATTENTION,
    ATTENTION_NONE, MONTH_TO_DATE, FINISHED_UNSEEN, FINISHED_UNDATED, SOURCE_ACTUALS, SOURCE_EFFORT_GAP,
    PACE_HEADING, PACE_ALL_HEADING, WEEK, WEEK_TO_DATE, PACE, PACE_NONE, PACE_NOTE, PACE_LEFT_OUT, SITES, SITE_ONE,
    PACE_NO_SITE, SPLIT_TIME, SPLIT_TOKENS, SPLIT, LOOK_BACK_WEEK, LOOK_BACK_NEWEST,
    MILESTONE_TITLE, MILESTONE_NOT_KNOWN, MILESTONE_NOT_CONFIGURED, MILESTONE_NOT_READABLE,
    MILESTONE_UNKNOWN_PROJECT, MILESTONE_NOT_BUILT, MILESTONE_NO_LEAF, MILESTONE_REACHED, MILESTONE_SKIPPED,
    MILESTONE_NOT_REACHED, MILESTONE_DUPLICATES, BINDING_POOL, BINDING_NONE, BINDING_NO_DATA,
    BINDING_NO_DATA_REASON, SOURCE_MILESTONE_LEAF, SOURCE_BINDING, SOURCE_BINDING_UNDATED,
    binding.UNKNOWN_VERSION, binding.NO_PLAN_IN_BUILD, INDEX_BINDING_POOL, INDEX_BINDING_NONE,
    INDEX_BINDING_NO_DATA,
)

# The data block's `actuals.state`: the page has actuals to show, or one reason why not.
ACTUALS_READ, ACTUALS_NO_DATA = "read", "no_data"
# The actuals' generation time in the data block: UTC, as devagent writes it.
DATA_TIME = "%Y-%m-%dT%H:%M:%SZ"

# The kinds of the effort figures (#25): a panel's shares and effort gap, each row of its list of window
# issues, each month row of its attention (or the one reason in their place), its three counts, and
# the page's coverage and shares-incomplete lines; then (#234) each week row of a panel's weekly block
# and of the block across built sites, or the one reason in their place; then (#235) the second line of
# each such week row that is not `none`.
EFFORT_KINDS = ("effort", "token", "effort-gap", "issue-actuals", "attention", "actuals-unseen", "finished-unseen",
                "finished-undated", "coverage", "shares-incomplete", "pace", "pace-all", "pace-split",
                "pace-split-all")
# The kind of a week row's second line, by the kind of its row.
SPLIT_KIND = {"pace": "pace-split", "pace-all": "pace-split-all"}
FIGURE_KINDS = ("hours", "intended", "backlog", "gap", "total", "group-sum", "headline", "index-share",
                *thieves.FIGURES.values(), thieves.FIRES_NO_SITE_FIGURE, "milestone", "binding", *EFFORT_KINDS)
GROUP_CLASSES = {"br": "g-br", "no_requirement": "g-no-requirement", "no_share": "g-no-share",
                 "not_built": "g-not-built"}
GROUP_TITLES = {"no_requirement": GROUP_NO_REQUIREMENT, "no_share": GROUP_NO_SHARE, "not_built": GROUP_NOT_BUILT}


def pct(x) -> str:
    """A share as a whole percent, half up."""
    return f"{_round(x)}%"


def _inc(n) -> str:
    return f", {_includes(n)}" if n else ""


def figure(kind, text, source, unestimated=None, *, visible_source=True) -> Markup:
    """A figure's span, then (on this page) its visible source. A Markup text,
    made from escaped parts, goes in as is; any other text is escaped."""
    assert kind in FIGURE_KINDS, kind
    count = "" if unestimated is None else f' data-unestimated="{int(unestimated)}"'
    body = text if isinstance(text, Markup) else esc(text)
    out = f'<span data-figure="{kind}" data-source="{esc(source)}"{count}>{body}</span>'
    if visible_source:
        out += f'<span class="source">{esc(source)}</span>'
    return Markup(out)


def _date(model) -> str:
    return model.allocation.from_date.isoformat()


# --- the panels ------------------------------------------------------------------------


def open_work_text(panel) -> str:
    b = panel.backlog
    text = OPEN_WORK.format(leaves=_count_line(panel.open_leaves, OPEN_LEAVES, OPEN_LEAVES_ONE),
                            hours=_num1(b.hours), inc=_inc(b.unestimated_count))
    return text + HELD_OUT.format(n=panel.held_out) if panel.held_out else text


def non_time_texts(backlog) -> list[str]:
    """One line per site-only unit, in the order the site's leaves name them. A
    non-time leaf is always at the default unit (#13): only a time value gives hours."""
    out = []
    for unit, entry in backlog.non_time.items():
        count = _count_line(entry["leaves"], NON_TIME_LEAVES, NON_TIME_LEAF)
        out.append(NON_TIME.format(quantity=f"{entry['quantity']:g}", unit=unit, count=count, n=entry["leaves"]))
    return out


def _intended(model, panel) -> Markup | str:
    if panel.intended is None or model.allocation is None:
        return INTENDED_NONE
    date = _date(model)
    return figure("intended", INTENDED.format(pct=pct(panel.intended), date=date), SOURCE_INTENDED.format(date=date))


def _p(content) -> str:
    return f"<p>{content if isinstance(content, Markup) else esc(content)}</p>"


def _panel(model, panel) -> str:
    rows = []
    if panel.built:
        b = panel.backlog
        rows.append(f'<a class="name" href="{esc(panel.href)}">{esc(panel.site)}</a>')
        rows.append(_p(figure("hours", open_work_text(panel), SOURCE_HOURS, b.unestimated_count)))
        rows += [_p(text) for text in non_time_texts(b)]
        rows.append(_p(_intended(model, panel)))
        if b.share is None:
            rows.append(_p(NO_OPEN_WORK))
        else:
            rows.append(_p(figure("backlog", BACKLOG.format(pct=pct(b.share), inc=_inc(b.unestimated_count)),
                                  SOURCE_COMPUTED, b.unestimated_count)))
        if panel.gap is not None:
            rows.append(_p(figure("gap", GAP.format(points=_round(panel.gap), comparable=pct(panel.comparable)),
                                  SOURCE_COMPUTED)))
        if panel.effort is not None:
            rows.append(_effort(model, panel))
        if panel.thieves is not None:
            rows.append(_thieves(panel.thieves))
    else:
        rows.append(f'{_part("name", shown(panel.site))}{esc(DOT)}'
                    f'{_part("reason", NOT_BUILT.format(reason=panel.reason))}')
        rows.append(_p(_intended(model, panel)))
        if panel.serves:
            rows.append(_p(NOT_BUILT_SERVES.format(ids=", ".join(panel.serves))))
        rows.append(_p(NOT_BUILT_BACKLOG))
    return f'<li class="panel">{"".join(rows)}</li>'


# --- the time thieves (#29) ------------------------------------------------------------


def threshold_number(value) -> str:
    """A threshold as configured: an integer in full, a float as Python writes it ("10.25", "1e+308"),
    a whole float bare. Never rounded, so the text names the number the flag compares; never raises."""
    if isinstance(value, int):
        return str(value)
    text = repr(value)
    return text[:-2] if text.endswith(".0") else text


def threshold_text(thief) -> str:
    """The thief's threshold, as configured."""
    return thieves.THRESHOLD_TEXTS[thief.kind].format(n=threshold_number(thief.threshold))


def shows_flag(thief) -> bool:
    """A thief says flagged or not flagged unless it has no value to judge:
    no data, or a count left incomplete with nothing counted."""
    return thief.no_data is None and (thief.value is not None or thief.flagged)


def _thief(kind, thief) -> str:
    dot = esc(DOT)
    out = [figure(thieves.FIGURES[kind], thief.text, thief.source), dot, esc(threshold_text(thief))]
    if shows_flag(thief):
        out += [dot, esc(thieves.FLAGGED if thief.flagged else thieves.NOT_FLAGGED)]
    for part in thief.parts:
        out += [dot, _part("part machine" if part.machine else "part", part.text)]
    if thief.label is not None:
        out += [dot, _part("machine", thief.label)]
    css = "thief flagged" if thief.flagged else "thief"
    return f'<p class="{css}">{esc(thieves.TITLES[kind])}: {"".join(out)}</p>'


def _thieves(found) -> str:
    rows = "".join(_thief(kind, getattr(found, kind)) for kind in thieves.KINDS)
    return f'<div class="thieves"><p class="label">{esc(thieves.ROW_TITLE)}</p>{rows}</div>'


def _fires_no_site(model) -> Markup:
    found = model.fires_no_site
    if found is None:
        return Markup("")
    return figure(thieves.FIRES_NO_SITE_FIGURE, thieves.FIRES_NO_SITE.format(text=found.text), found.source)


def _thieves_data(found) -> dict | None:
    if found is None:
        return None

    def one(thief):
        value = thief.value.isoformat() if isinstance(thief.value, datetime.date) else thief.value
        return {"value": value, "text": thief.text, "threshold": thief.threshold, "flagged": thief.flagged,
                "source": thief.source, "no_data": thief.no_data, "by_kind": dict(thief.by_kind),
                "parts": [{"text": part.text, "machine": part.machine} for part in thief.parts],
                "label": thief.label, "counts": dict(thief.counts)}

    return {kind: one(getattr(found, kind)) for kind in thieves.KINDS}


def _group_sum(model, group) -> Markup:
    parts, sources = [], []
    if group.intended_sum is not None:
        parts.append(SUM_INTENDED.format(pct=pct(group.intended_sum)))
        sources.append(SOURCE_INTENDED.format(date=_date(model)))
    if group.backlog_sum is not None:
        parts.append(SUM_BACKLOG.format(pct=pct(group.backlog_sum)))
        sources.append(SOURCE_COMPUTED)
    if not parts:
        return figure("group-sum", NOTHING_TO_SUM, SOURCE_GROUP_NONE, group.unestimated)
    return figure("group-sum", "; ".join(parts), "; ".join(sources), group.unestimated)


def _group(model, group) -> str:
    title = GROUP_BR.format(id=group.br_id, text=group.text) if group.kind == "br" else GROUP_TITLES[group.kind]
    head = f'<h2>{esc(title)} {_group_sum(model, group)}</h2>'
    if group.sites:
        body = f'<ul>{"".join(_panel(model, model.panels[name]) for name in group.sites)}</ul>'
    else:
        body = _p(NO_BUILT_SITE)
    return f'<section class="group {GROUP_CLASSES[group.kind]}">{head}{body}</section>'


# --- the band (#24) --------------------------------------------------------------------


def _named(m) -> str:
    return MILESTONE_NAMED.format(label=m.label, site=shown(m.site), issue=m.issue)


def _milestone_state_text(m) -> str:
    """The state part of a milestone that names its label, site and issue."""
    if m.state == "unknown_project":
        return MILESTONE_UNKNOWN_PROJECT
    if m.state == "site_not_built":
        return MILESTONE_NOT_BUILT.format(reason=m.reason)
    if m.state == "no_leaf":
        return MILESTONE_NO_LEAF
    if m.state == "reached":
        text = MILESTONE_REACHED
    elif m.state == "skipped":
        text = MILESTONE_SKIPPED
    else:
        text = MILESTONE_NOT_REACHED.format(state=LEAF_STATE_WORDS.get(m.leaf_state, m.leaf_state))
    if m.leaves >= 2:
        text += MILESTONE_DUPLICATES.format(n=m.leaves)
    return text


def milestone_text(m) -> str:
    """The milestone figure's whole text."""
    if m.state in MILESTONE_BARE:
        return MILESTONE_BARE[m.state][0]
    return MILESTONE_STATE.format(named=_named(m), state=_milestone_state_text(m))


def milestone_source(m) -> str:
    """The site's WBS.md is named only when its leaves were looked up."""
    if m.state in MILESTONE_BARE:
        return MILESTONE_BARE[m.state][1]
    if m.state in ("unknown_project", "site_not_built"):
        return PORTFOLIO_LABEL
    return SOURCE_MILESTONE_LEAF.format(site=shown(m.site))


def _milestone_body(m) -> Markup | str:
    """The figure's content: on a found leaf, the named part links the leaf on its site page."""
    if m.href is None:
        return milestone_text(m)
    named = f'<a href="{esc(m.href)}">{esc(_named(m))}</a>'
    return Markup(MILESTONE_STATE.format(named=named, state=esc(_milestone_state_text(m))))


def binding_text(b) -> str:
    if b.no_data:
        return BINDING_NO_DATA_REASON.format(reason=b.reason) if b.reason else BINDING_NO_DATA
    if b.none_ran_out:
        return BINDING_NONE
    return BINDING_POOL.format(pool=b.pool)


def binding_source(b) -> str:
    return SOURCE_BINDING.format(as_of=b.as_of) if b.as_of is not None else SOURCE_BINDING_UNDATED


def _band(model, week_link) -> Markup:
    """The band's two lines; nothing when the model carries neither (a direct test constructor)."""
    lines = []
    if model.milestone is not None:
        fig = figure("milestone", _milestone_body(model.milestone), milestone_source(model.milestone))
        lines.append(f'<p id="band-milestone">{esc(MILESTONE_TITLE)}: {fig}</p>')
    if model.binding is not None:
        line = figure("binding", binding_text(model.binding), binding_source(model.binding))
        if week_link is not None:
            label, href = week_link
            line += f'{esc(DOT)}<a href="{esc(href)}">{esc(label)}</a>'
        lines.append(f'<p id="band-binding">{line}</p>')
    return Markup("".join(lines))


def _band_data(model, week_link) -> dict | None:
    m, b = model.milestone, model.binding
    if m is None and b is None:
        return None
    return {
        "milestone": None if m is None else {
            "state": m.state, "text": milestone_text(m), "source": milestone_source(m), "label": m.label,
            "site": m.site, "issue": m.issue, "leaf_state": m.leaf_state, "href": m.href, "leaves": m.leaves,
            "reason": m.reason},
        "binding": None if b is None else {
            "pool": b.pool, "none_ran_out": b.none_ran_out, "no_data": b.no_data, "reason": b.reason,
            "as_of": b.as_of, "text": binding_text(b), "source": binding_source(b),
            "week_link": week_link is not None},
    }


# --- the page's lines ------------------------------------------------------------------


def _notes(model) -> str:
    notes = []
    if not model.configured:
        notes.append(NO_PORTFOLIO)
    if any(g.kind == "br" for g in model.groups):
        notes.append(OVERLAP_NOTE)
    if has_actuals(model):
        notes += [NOTE_WHOLE_TIME, NOTE_TOKENS]
    return "".join(f"<li>{esc(text)}</li>" for text in notes)


def _totals(model) -> str:
    text = TOTAL.format(hours=_num1(model.total_hours), inc=_inc(model.total_unestimated))
    return f"{figure('total', text, SOURCE_TOTAL, model.total_unestimated)} {esc(SITE_ONLY_NOTE)}"


def off_page_text(model) -> str | None:
    parts = []
    if model.off_not_built > 0:
        parts.append(OFF_NOT_BUILT.format(pct=pct(model.off_not_built)))
    if model.off_not_in_config > 0:
        parts.append(OFF_NOT_IN_CONFIG.format(pct=pct(model.off_not_in_config)))
    return OFF_PAGE.format(parts=" and ".join(parts)) if parts else None


def _off_page(model) -> str:
    off = off_page_text(model)
    lines = [off] if off is not None else []
    if model.allocation is not None:
        lines.append(GAPS_NOTE)
    return esc(" ".join(lines))


def section_label(entry) -> str:
    return entry.section if entry.section is not None else PORTFOLIO_LABEL


def report_line(entry) -> str:
    return f"{section_label(entry)}: {format_entry(entry)}"


def _report(model) -> str:
    if not model.report:
        return f"<li>{esc(REPORT_NONE)}</li>"
    return "".join(f"<li>{esc(report_line(e))}</li>" for e in model.report)


# --- effort and attention (#25) --------------------------------------------------------


def has_actuals(model) -> bool:
    """Whether the page has actuals to show: the build attached its effort figures, and their
    summary gives no reason for the whole page."""
    return model.effort is not None and model.effort.no_data is None


def shows_attention(model, site) -> bool:
    """Whether a built site's attention per finished issue is shown: the page has actuals, and the
    site's event history was read (without it no finish date is known)."""
    return has_actuals(model) and actuals.dated_here(site)


def issue_count(n) -> str:
    return _count_line(n, ISSUES, ISSUE_ONE)


def marks(model, site, *, share=True) -> str:
    """The suffixes of a built site's shown share (or, with share False, its effort gap), in order:
    that some of its window issues have no actuals here, that it has no recorded work in the
    window (after a share's 0%) and, last, that every share's total misses time not seen here."""
    out = ""
    if site.state == actuals.PARTIAL:
        out += MARK_PARTIAL.format(count=issue_count(site.unseen))
    if share and site.state == actuals.NO_WORK:
        out += MARK_NO_WORK.format(weeks=model.effort.window_weeks)
    return out + MARK_INCOMPLETE if model.incomplete_sites else out


def share_text(model, site, form, share, reason) -> str:
    """A built site's operator-time or token share as its figure reads. `form` is EFFORT or TOKEN,
    `share` the site's and `reason` the summary's for showing no share of that kind. A share with
    no value shows its reason, the first that applies: the page's (no actuals to show), then the
    site's own state, then `reason` (the built sites' total is 0). Never a 0 in its place.

    The site's state comes before the total: a site whose time is not seen here adds to no sum, so
    when every built site is such a site the total is 0 only because nothing could be summed."""
    summary = model.effort
    if summary.no_data is not None:
        return summary.no_data
    if site.state in STATE_REASONS:
        return STATE_REASONS[site.state].format(weeks=summary.window_weeks)
    if reason is not None:
        return reason
    return form.format(weeks=summary.window_weeks, pct=pct(share)) + marks(model, site)


def effort_gap_text(model, panel) -> str | None:
    """A built site's effort gap as its figure reads, or None when the panel holds none."""
    if panel.effort_gap is None:
        return None
    text = EFFORT_GAP.format(points=_round(panel.effort_gap), comparable=pct(panel.comparable))
    return text + marks(model, panel.effort, share=False)


def issue_text(issue) -> str:
    """A window issue's figures: its tokens whole and comma-grouped, its hours to one decimal."""
    if not issue.seen:
        return ISSUE_NO_ACTUALS
    return ISSUE_ACTUALS.format(tokens=f"{_round(issue.tokens):,}", agent=_num1(issue.agent_hours),
                                operator=_num1(issue.operator_hours))


def _issue_row(site, issue) -> str:
    """A list row: the issue's id, linked to its leaf on the site's page, then its figures."""
    link = f'<a href="{esc(leaf_href(site, issue.key, from_top=True))}">{esc(issue.issue)}</a>'
    row = Markup(esc(ISSUE_ROW).format(issue=link, actuals=esc(issue_text(issue))))
    return f"<li>{figure('issue-actuals', row, SOURCE_ACTUALS)}</li>"


def _month(row) -> str:
    return f"{row.year:04d}-{row.month:02d}"


def month_text(row, as_of) -> str:
    """A month row of a site's attention per finished issue."""
    month = MONTH_TO_DATE.format(month=_month(row), as_of=as_of.isoformat()) if row.partial else _month(row)
    if not row.count:
        return ATTENTION_NONE.format(month=month)
    return ATTENTION.format(month=month, hours=_num1(row.hours), count=issue_count(row.count))


def attention_reason(model) -> str:
    """Why a built site's attention is not shown (shows_attention is false for it): the page's
    reason for showing no actuals, else that the site's event history was not read."""
    return model.effort.no_data if model.effort.no_data is not None else NO_SITE_EVENTS


def _effort(model, panel) -> str:
    """A built panel's effort figures: its two shares, its effort gap, the issues worked in the
    window and its attention per finished issue."""
    site, weeks = panel.effort, model.effort.window_weeks

    def one(kind, text, source=SOURCE_ACTUALS):
        return _p(figure(kind, text, source))

    rows = [one("effort", share_text(model, site, EFFORT, site.effort_share, model.effort.effort_reason)),
            one("token", share_text(model, site, TOKEN, site.token_share, model.effort.token_reason))]
    gap = effort_gap_text(model, panel)
    if gap is not None:
        rows.append(one("effort-gap", gap, SOURCE_EFFORT_GAP.format(date=_date(model))))
    if has_actuals(model):
        # Only a partial site, so never a 0: a site with no sessions says so in place of its shares.
        if site.state == actuals.PARTIAL:
            rows.append(one("actuals-unseen", ACTUALS_UNSEEN.format(count=issue_count(site.unseen), weeks=weeks)))
        if site.issues:
            rows.append(f'<ul class="issues">{"".join(_issue_row(panel.site, issue) for issue in site.issues)}</ul>')
    if shows_attention(model, site):
        found = panel.attention
        months = "".join(f"<li>{figure('attention', month_text(row, model.as_of), SOURCE_ACTUALS)}</li>"
                         for row in found.months)
        rows += [f'<ul class="attention">{months}</ul>',
                 one("finished-unseen", FINISHED_UNSEEN.format(n=found.finished_unseen)),
                 one("finished-undated", FINISHED_UNDATED.format(n=found.finished_undated))]
    else:
        rows.append(one("attention", attention_reason(model)))
    if panel.pace is not None:
        rows.append(f'<div class="pace"><p class="label">{esc(PACE_HEADING)}</p>'
                    f'{_pace_body(model, "pace", panel.pace, pace_reason(model, site), PACE_NOTE)}</div>')
    return f'<div class="effort">{"".join(rows)}</div>'


# --- agent time, operator time and tokens per finished issue, week by week (#234) --------------------


def week_text(row, as_of) -> str:
    """A week row's week: its Monday, and the as-of date on the as-of week."""
    monday = row.monday.isoformat()
    return WEEK_TO_DATE.format(monday=monday, as_of=as_of.isoformat()) if row.partial else WEEK.format(monday=monday)


def pace_text(row, as_of) -> str:
    """A week row as its figure reads: the three means, the hours to one decimal and the tokens
    whole and comma-grouped, each half up; or that no issue finished in the week."""
    week = week_text(row, as_of)
    if not row.count:
        return PACE_NONE.format(week=week)
    return PACE.format(week=week, agent=_num1(row.agent_h), operator=_num1(row.operator_h),
                       tokens=f"{_round(row.tokens):,}", count=issue_count(row.count))


def split_text(row) -> str | None:
    """A week row's second line: the tests, CI and model shares of its busy time and the Fable share of
    its tokens, each part its value (half up) or its reason; None when no issue finished in the week."""
    if not row.count:
        return None
    if row.busy_reason is not None:
        time = row.busy_reason
    else:
        tests, ci, model = (_round(share) for share in row.busy_shares)
        time = SPLIT_TIME.format(tests=tests, ci=ci, model=model)
    tokens = row.token_reason if row.token_reason is not None else SPLIT_TOKENS.format(fable=_round(row.fable_share))
    return SPLIT.format(time=time, tokens=tokens)


def pace_reason(model, site) -> str | None:
    """Why a built site's weekly rows are not shown, as its attention's: None when they are."""
    return None if shows_attention(model, site) else attention_reason(model)


def pace_all_reason(model) -> str | None:
    """Why the weekly rows across built sites are not shown: the page's reason for showing no
    actuals, else that no built site's finished issues can be dated here; None when they are."""
    if model.effort.no_data is not None:
        return model.effort.no_data
    return PACE_NO_SITE if model.pace_all.sites == 0 else None


def pace_note(left_out) -> str:
    """The note under the rows across built sites: the panel's note, then the sites left out."""
    if not left_out:
        return PACE_NOTE
    return PACE_NOTE + PACE_LEFT_OUT.format(count=_count_line(left_out, SITES, SITE_ONE))


class LookBackLinks(NamedTuple):
    """The look-back pages a build wrote (#300), as the strategic page links them."""

    by_opens: dict  # {the local time a week opens at: its page's href}
    newest: str | None  # the href of the newest finished week's page


def _pace_body(model, kind, rows, reason, note, links=None) -> str:
    """A weekly block's rows and their note, or the one reason in their place, with no note. A row that
    is not `none` holds its second line (split_text) under its figure. With `links`, {a Monday: href},
    a row of such a week has a link after its figure and outside it, so the figure's text is the same."""
    if reason is not None:
        return _p(figure(kind, reason, SOURCE_ACTUALS))

    def item(row):
        split = split_text(row)
        below = "" if split is None else f'<p class="split">{figure(SPLIT_KIND[kind], split, SOURCE_ACTUALS)}</p>'
        href = (links or {}).get(row.monday)
        link = "" if href is None else f' <a href="{esc(href)}">{esc(LOOK_BACK_WEEK)}</a>'
        return f"<li>{figure(kind, pace_text(row, model.as_of), SOURCE_ACTUALS)}{link}{below}</li>"

    items = "".join(item(row) for row in rows)
    return f'<ul class="pace">{items}</ul><p class="label">{esc(note)}</p>'


def _pace_all(model, look_backs=None) -> Markup:
    """The block across built sites, under the totals; nothing when the build attached none.

    `look_backs` is a LookBackLinks or None. Each row whose week has a look-back page links it: a row is
    a week from Monday at 00:00, so only a look-back week that opens then is a row's. When no row links
    and there is a finished week's page, one link to the newest stands after the block's note or reason,
    or alone in the block's place when the build attached none."""
    newest = None if look_backs is None else look_backs.newest
    one = "" if newest is None else f'<p class="label"><a href="{esc(newest)}">{esc(LOOK_BACK_NEWEST)}</a></p>'
    if model.effort is None or model.pace_all is None:
        return Markup(one)
    found = model.pace_all
    reason = pace_all_reason(model)
    by_opens = {} if look_backs is None or reason is not None else look_backs.by_opens
    opens = {row.monday: datetime.datetime.combine(row.monday, datetime.time()) for row in found.weeks}
    links = {monday: by_opens[at] for monday, at in opens.items() if at in by_opens}
    if links:
        one = ""
    body = _pace_body(model, "pace-all", found.weeks, reason, pace_note(found.left_out), links)
    return Markup(f'<section id="pace-all" class="effort"><p class="label">{esc(PACE_ALL_HEADING)}</p>'
                  f'{body}{one}</section>')


def _pace_weeks(rows, reason) -> list[dict]:
    """The data block's week entries, unrounded; under a reason each has no count and no mean. Each
    also holds its second line's shares (None for a part that reads a reason) and the reasons it reads,
    in line order (None when it reads none); all five are None under a reason and with no issue."""
    def figures(row):
        if reason:
            return {"count": 0, "agent_h": None, "operator_h": None, "tokens": None}
        return {"count": row.count, "agent_h": row.agent_h, "operator_h": row.operator_h, "tokens": row.tokens}

    def split(row):
        if reason or not row.count:
            return dict.fromkeys(("tests_pct", "ci_pct", "model_pct", "fable_pct", "split_no_data"))
        tests, ci, model = row.busy_shares or (None, None, None)
        reasons = [text for text in (row.busy_reason, row.token_reason) if text is not None]
        return {"tests_pct": tests, "ci_pct": ci, "model_pct": model, "fable_pct": row.fable_share,
                "split_no_data": reasons or None}
    return [{"monday": row.monday.isoformat(), "partial": row.partial, **figures(row), "no_data": reason,
             **split(row)} for row in rows]


def _pace_data(model, panel) -> dict | None:
    """A panel's `pace` in the data block: None on a panel with no weekly rows attached."""
    if panel.pace is None:
        return None
    return {"weeks": _pace_weeks(panel.pace, pace_reason(model, panel.effort))}


def _pace_all_data(model) -> dict | None:
    """The data block's `pace_all`: None when no block across built sites is drawn. `left_out` is
    0 on a page with no actuals to show, where no site is told apart."""
    if model.effort is None or model.pace_all is None:
        return None
    found = model.pace_all
    return {"weeks": _pace_weeks(found.weeks, pace_all_reason(model)),
            "left_out": found.left_out if has_actuals(model) else 0}


def coverage_text(result, model) -> str:
    """The page's coverage line: what the actuals cover, or the page's reason for showing none.
    The actuals' time is written as the stamp writes a time, and left out in sample mode."""
    summary = model.effort
    if summary.no_data is not None:
        return summary.no_data
    return coverage_line(summary.coverage.hosts, _actuals_time(result, summary), LEAVES_COUNT)


def coverage_line(hosts, when, scope) -> str:
    """What actuals that name these hosts cover, for this page and the look-back page (#299). `when` is
    their generation time, written as the stamp writes a time, or None to leave it out. `scope` is the
    page's own clause on which issues it tells of."""
    start = COVERED_NO_TIME if when is None else COVERED_AS_OF.format(time=_aware(when, "actuals' generation time"))
    return start + COVERED.format(hosts=", ".join(hosts)) + scope


def _coverage(result, model) -> Markup:
    if model.effort is None:
        return Markup("")
    return figure("coverage", coverage_text(result, model), SOURCE_ACTUALS)


def _shares_incomplete(model) -> Markup:
    """The line that says every shown share's total misses time, when some built site has, or may
    have, time not seen here."""
    if not model.incomplete_sites:
        return Markup("")
    text = _count_line(model.incomplete_sites, SHARES_INCOMPLETE, SHARES_INCOMPLETE_ONE)
    return figure("shares-incomplete", text, SOURCE_ACTUALS)


def _actuals_time(result, summary):
    """The actuals' generation time a page shows, or None: the document names none, or the run is
    in sample mode, where the stamp leaves the build's and the document's times out too."""
    return None if result.sample_mode else summary.coverage.generated_at


def _actuals_data(result, model) -> dict | None:
    """The data block's `actuals`: what the page says of the actuals as a whole. None when the
    build attached no effort figures. On a page with no actuals to show it names no host and no
    time, as that page's coverage line names none: the summary still holds them."""
    summary = model.effort
    if summary is None:
        return None
    read = summary.no_data is None
    when = _actuals_time(result, summary) if read else None
    return {"state": ACTUALS_READ if read else ACTUALS_NO_DATA, "no_data": summary.no_data,
            "hosts": list(summary.coverage.hosts) if read else [],
            "generated_at": None if when is None else when.astimezone(datetime.timezone.utc).strftime(DATA_TIME),
            "window_weeks": summary.window_weeks, "complete": summary.complete,
            "incomplete_sites": model.incomplete_sites, "gap_basis": model.gap_basis.kind,
            "gap_basis_reason": model.gap_basis.reason}


def _effort_data(model, panel) -> dict | None:
    """A panel's `effort` in the data block: what its effort figures show, unrounded. None on a
    panel with no effort attached (a site that is not built, or a build that attached none). On a
    page with no actuals to show it holds no state and no count: the summary still works each
    site's out, and the page shows none of it."""
    site = panel.effort
    if site is None:
        return None
    if not has_actuals(model):
        return {"state": None, "effort_share": None, "token_share": None, "effort_gap": None, "unseen": 0,
                "issues": [], "attention": None}
    attention = None
    if shows_attention(model, site):
        found = panel.attention
        attention = {"months": [{"month": _month(row), "partial": row.partial, "hours": row.hours,
                                 "count": row.count} for row in found.months],
                     "finished_unseen": found.finished_unseen, "finished_undated": found.finished_undated}
    return {"state": site.state, "effort_share": site.effort_share, "token_share": site.token_share,
            "effort_gap": panel.effort_gap, "unseen": site.unseen,
            "issues": [{"issue": i.issue, "key": i.key, "seen": i.seen, "tokens": i.tokens,
                        "agent_hours": i.agent_hours, "operator_hours": i.operator_hours} for i in site.issues],
            "attention": attention}


def _data(result, model, week_link) -> dict:
    def panel(p):
        b = p.backlog
        return {"site": p.site, "status": "built" if p.built else "not_built", "reason": p.reason,
                "open_leaves": p.open_leaves, "held_out": p.held_out, "hours": b.hours if b else None,
                "unestimated_count": b.unestimated_count if b else None, "non_time": b.non_time if b else None,
                "estimates": p.estimates,
                "intended": p.intended, "backlog_share": b.share if b else None, "comparable": p.comparable,
                "gap": p.gap, "serves": list(p.serves), "thieves": _thieves_data(p.thieves),
                "uncommitted": p.thieves.uncommitted if p.thieves is not None else None,
                "effort": _effort_data(model, p), "pace": _pace_data(model, p)}

    allocation = model.allocation
    return {
        "stamp": result.stamp,
        "as_of": model.as_of.isoformat(),
        "portfolio": "configured" if model.configured else "not configured",
        "allocation": None if allocation is None else {"from": allocation.from_date.isoformat(),
                                                       "shares": dict(allocation.shares)},
        "projects": list(model.projects),
        "groups": [{"kind": g.kind, "id": g.br_id, "text": g.text, "sites": list(g.sites)} for g in model.groups],
        "panels": [panel(p) for p in model.panels.values()],
        "totals": {"hours": model.total_hours, "unestimated_count": model.total_unestimated,
                   "not_built_share": model.off_not_built, "not_in_config_share": model.off_not_in_config},
        "report": [{"section": section_label(e), "line": e.line, "kind": e.kind, "key_path": e.key_path,
                    "message": e.message} for e in model.report],
        "fires_no_site": None if model.fires_no_site is None else {"count": model.fires_no_site.count,
                                                                   "text": model.fires_no_site.text},
        "actuals": _actuals_data(result, model),
        "band": _band_data(model, week_link),
        "pace_all": _pace_all_data(model),
    }


def render_strategic(result, model, *, week_link, look_backs=None) -> str:
    """The strategic page for a BuildResult and its StrategicModel, as one HTML text.

    `week_link` is the week view's (label, href), or None when there is none or it has failed so far.
    `look_backs` is the LookBackLinks of the look-back pages this build has (#300), or None with none."""
    return fill(
        render.asset("templates/strategic.html"),
        NAV_CSS=nav.css(),
        TITLE=TITLE,
        STAMP=render.stamp_html(result.stamp, sample=result.sample_mode, from_top=True),
        # The top line: the coverage of the actuals, or that the page is made from plans alone.
        PLANS_ONLY="" if has_actuals(model) else PLANS_ONLY,
        COVERAGE=_coverage(result, model),
        BAND=_band(model, week_link),
        NOTES=Markup(_notes(model)),
        SHARES_INCOMPLETE=_shares_incomplete(model),
        TOTALS=Markup(_totals(model)),
        OFF_PAGE=Markup(_off_page(model)),
        FIRES_NO_SITE=_fires_no_site(model),
        PACE_ALL=_pace_all(model, look_backs),
        GROUPS=Markup("".join(_group(model, g) for g in model.groups)),
        REPORT_HEADING=REPORT_HEADING,
        REPORT=Markup(_report(model)),
        DATA=embed_json(_data(result, model, week_link)),
    )


# --- the index's slots ---------------------------------------------------------------


def _effort_headline(model) -> Markup:
    """The headline on the effort basis, when an allocation applies: the built site with the largest
    effort gap (the model's, never ranked again here), or that no site has one. It counts no leaf,
    so its unestimated count is 0."""
    weeks, h = model.effort.window_weeks, model.effort_headline
    if h is None:
        text = HEADLINE_EFFORT_NO_GAP.format(weeks=weeks)
    else:
        text = HEADLINE_EFFORT.format(site=h.site, intended=pct(h.intended), effort=pct(h.effort.effort_share),
                                      weeks=weeks)
    return figure("headline", text, SOURCE_EFFORT_GAP.format(date=_date(model)), 0, visible_source=False)



def index_binding_text(b) -> str:
    if b.no_data:
        return INDEX_BINDING_NO_DATA
    if b.none_ran_out:
        return INDEX_BINDING_NONE
    return INDEX_BINDING_POOL.format(pool=b.pool)


def _headline(model) -> Markup:
    """The share-gap headline (#23, on the model's gap basis since #25), then the binding clause (#24)
    when the model carries the binding."""
    head = _share_gap(model)
    if model.binding is None:
        return head
    clause = figure("binding", index_binding_text(model.binding), binding_source(model.binding),
                    visible_source=False)
    return Markup(f"{head}{esc(INDEX_CLAUSE)}{clause}")


def _share_gap(model) -> Markup:
    """The share-gap headline, on the model's gap basis: the effort gap only when effort share is
    complete, else the backlog gap, text and attributes as with no actuals. With no applying
    allocation there is no gap on either basis, and the text is the same."""
    if model.gap_basis.kind == BASIS_EFFORT and model.allocation is not None:
        return _effort_headline(model)
    h = model.headline
    if h is not None:
        b = h.backlog
        text = HEADLINE.format(site=h.site, intended=pct(h.intended), backlog=pct(b.share),
                               inc=_inc(b.unestimated_count))
        return figure("headline", text, SOURCE_HEADLINE.format(date=_date(model)), b.unestimated_count,
                      visible_source=False)
    text = HEADLINE_NO_SHARES if model.allocation is None else HEADLINE_NO_GAP
    if model.allocation is not None:
        source = SOURCE_HEADLINE.format(date=_date(model))
    else:
        source = PORTFOLIO_LABEL if model.configured else NO_PORTFOLIO
    return figure("headline", text, source, 0, visible_source=False)


def index_share_text(backlog) -> str:
    if backlog.share is None:
        return NO_OPEN_WORK
    text = INDEX_SHARE.format(pct=pct(backlog.share))
    return f"{text} ({_includes(backlog.unestimated_count)})" if backlog.unestimated_count else text


def index_slots(model) -> dict:
    """render_index's keyword arguments: the headline, each built site's
    backlog share and the link to this page."""
    extra = {name: figure("index-share", index_share_text(b), SOURCE_COMPUTED, b.unestimated_count,
                          visible_source=False) for name, b in model.backlog.items()}
    return {"headline": _headline(model), "extra": extra, "view_links": [VIEW_LINK]}
