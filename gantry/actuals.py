"""Effort and attention from devagent's actuals (#25): what the strategic page
derives from the actuals part of devagent's portfolio JSON
(gantry.portfolio_json's ActualsInput). docs/strategic-page.md states the rules.

It holds the day an event row counts on, the whole-day effort window, an
issue's last work date and finish date, why a page has no actuals to show
(the cause devagent gave for an unavailable actuals file, or none in the
document), the effort summary of a build (each built site's state, sums and
shares over the effort window, and the hosts the actuals cover), and each
built site's attention per finished issue: the operator hours per issue
finished in each of six months, and the finished issues that are in no month.
It also holds the weekly rows (#234): the agent's time, the operator's time and
the tokens per finished issue in each of eight weeks, per built site and pooled
over the sites whose finished issues can be dated here; and each row's split
(#235): the shares of the agent's busy time spent on tests, CI and the model,
and the Fable share of the tokens, pooled over its issues.

Nothing here reads a file or the clock: the as-of date is passed. Nothing
here renders.
"""

import math
import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from gantry import strategic
from gantry.capacity import _calendar_date
from gantry.portfolio_file import DEFAULTS

# The start of an event's `at` that names its day (used with match): YYYY-MM-DD in ASCII digits, then the
# end of the text, a `T` or a space.
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[T ]|\Z)")
# The events that say nothing of when an issue was worked. The vocabulary is open: any other word is work.
NOT_WORK = ("opened", "log")
# The events that finish an issue, the one that wins first.
FINISH_EVENTS = ("closed", "mr_merged")
# The portfolio file's key for the effort window, in weeks.
WINDOW_KEY = "thresholds.effort_window_weeks"

# Below schema 1.6, devagent's actuals_unavailable message is the actuals file's path, then one of four
# fixed forms (its ACTUALS_* texts, scripts/lib/portfolio.py at the pin). The cause is read from the fixed
# text after the path, and the forms are tried in this order: two of them carry a detail, devagent's free
# text, which can hold or end with another form's words. From 1.6 the entry's `cause` is read instead
# (entry_cause) and the message is not a contract. The message itself is never rendered.
UNUSABLE_MARK = " is not a usable actuals document: "
UNUSABLE_END = "; actuals are empty; run /devagent:actuals"
UNREADABLE_MARK = " could not be read: "
UNREADABLE_END = "; actuals are empty"
MISSING_END = " does not exist; actuals are empty; run /devagent:actuals"
STALE_MARK = " was generated at "
STALE_END_RE = re.compile(  # used with search
    r", more than [0-9]+ days before this document; actuals are empty; run /devagent:actuals\Z")
INVALID, UNREADABLE, MISSING, STALE = "invalid", "unreadable", "missing", "stale"
# devagent's `cause` (schema 1.6, #1271) to Gantry's word; any other value is unknown.
DEVAGENT_CAUSES = {"missing": MISSING, "unreadable": UNREADABLE, "unusable": INVALID, "stale": STALE}

# Why the page has no actuals to show: one reason for the whole page.
NO_DATA_CAUSE = "no data: actuals {cause}"  # one of the four causes above
NO_DATA_NONE = "no data: no actuals in the portfolio JSON"
# Why a share is not shown though the page has actuals: the built sites' total is 0. `weeks` is the window's.
NO_OPERATOR_TIME = "no data: no operator time recorded in the last {weeks} weeks"
NO_TOKENS = "no data: no tokens recorded in the last {weeks} weeks"
# Why a part of a week row's second line (#235) is not shown: an issue of the row lacks the fields,
# their sum is 0, or the share would not read as a percent (past 100, or not finite).
NO_BUSY_BREAKDOWN = "no breakdown of busy time"
NO_BUSY_TIME = "no busy time"
NO_TOKEN_BREAKDOWN = "no breakdown of tokens"
NO_TOKEN_TOTAL = "no tokens"
# Every text of this module a page can show; docs/strategic-page.md states each one.
TEXTS = (NO_DATA_CAUSE, NO_DATA_NONE, NO_OPERATOR_TIME, NO_TOKENS, NO_BUSY_BREAKDOWN, NO_BUSY_TIME,
         NO_TOKEN_BREAKDOWN, NO_TOKEN_TOTAL)

# A built site's effort state (SiteEffort.state), in the order they are tried.
STATES = ("no_actuals", "no_events", "no_sessions", "partial", "no_work", "complete")
NO_ACTUALS, NO_EVENTS, NO_SESSIONS, PARTIAL, NO_WORK, COMPLETE = STATES
# The states of a site that has, or may have, time not seen here: one makes effort share incomplete.
INCOMPLETE_STATES = (NO_ACTUALS, NO_EVENTS, NO_SESSIONS, PARTIAL)
SECONDS_PER_HOUR = 3600
# The state of a finished leaf (Leaf.state), for attention per finished issue. A skipped leaf is not one.
DONE = "done"
# The calendar months attention per finished issue covers: the as-of date's and the ones before it.
ATTENTION_MONTHS = 6
# The Monday-to-Sunday weeks of the weekly rows (#234): the as-of date's and the ones before it.
PACE_WEEKS = 8


def event_date(at) -> date | None:
    """The day an event row counts on: the first ten characters of `at`, when they are a real YYYY-MM-DD
    and `at` ends there or goes on with `T` or a space. None for any other `at`: its row is ignored.

    No zone is converted: a tracker row keeps its own offset's date, a checklist row its date as written.
    """
    return _calendar_date(at[:10]) if DATE_RE.match(at) else None


def _dated(events, as_of) -> list[tuple[date, str]]:
    """(day, event) for each row of `events` whose day (event_date) is on or before `as_of`."""
    out = []
    for row in events:
        day = event_date(row.at)
        if day is not None and day <= as_of:
            out.append((day, row.event))
    return out


def last_work_date(events, as_of) -> date | None:
    """The latest day, on or before `as_of`, of a row of `events` (an issue's EventRows) that is work:
    any event but `opened` and `log`. None when no row is."""
    return max((day for day, event in _dated(events, as_of) if event not in NOT_WORK), default=None)


def finish_date(events, as_of) -> date | None:
    """The day an issue finished, as of `as_of`: its latest `closed` row on or before that date, else
    its latest `mr_merged` one. None when it has neither."""
    dated = _dated(events, as_of)
    for finish in FINISH_EVENTS:
        days = [day for day, event in dated if event == finish]
        if days:
            return max(days)
    return None


def closed_date(events, as_of) -> date | None:
    """The day of an issue's latest `closed` row (event_date) on or before `as_of`. None when it has
    none: unlike finish_date, a `mr_merged` row never stands in for one."""
    return max((day for day, event in _dated(events, as_of) if event == "closed"), default=None)


def in_window(day, as_of, weeks) -> bool:
    """Whether `day` is one of the 7 x `weeks` whole days that end on `as_of`. No date is computed
    from `weeks`, which has no upper bound."""
    return 0 <= (as_of - day).days <= 7 * weeks - 1


def window_weeks(portfolio) -> int:
    """The effort window in weeks: the portfolio file's [thresholds] value, else the default (as with
    no portfolio file, or settings that were not read)."""
    given = portfolio.thresholds.effort_window_weeks if portfolio is not None else None
    return given if given is not None else DEFAULTS[WINDOW_KEY]


def seen(issue) -> bool:
    """Whether an issue's slot (an IssueActuals) has actuals here: a session, and both its time and its
    tokens. Any other mix is not seen: unknown, never zero."""
    return bool(issue.hosts) and issue.operator_s is not None and issue.tokens is not None


def cause_of(message) -> str | None:
    """Why devagent's actuals file was unavailable, from one actuals_unavailable message: `invalid`,
    `unreadable`, `missing` or `stale`. None when the message has none of devagent's four forms."""
    if UNUSABLE_MARK in message and message.endswith(UNUSABLE_END):
        return INVALID
    if UNREADABLE_MARK in message and message.endswith(UNREADABLE_END):
        return UNREADABLE
    if message.endswith(MISSING_END):
        return MISSING
    if STALE_MARK in message and STALE_END_RE.search(message):
        return STALE
    return None


def entry_cause(entry) -> str | None:
    """One consumed entry's cause (a DevagentEntry): its `cause` through DEVAGENT_CAUSES when it has
    one (schema 1.6), None for a value Gantry does not know; else read from its message (cause_of)."""
    if entry.cause is not None:
        return DEVAGENT_CAUSES.get(entry.cause)
    return cause_of(entry.message)


def report_cause(actuals) -> str | None:
    """Why devagent reported its actuals file unavailable, from a document's actuals part (an
    ActualsInput): the entries' one cause (`cause` from schema 1.6, else read from the message), or
    `unreadable` when an entry has none or two differ. None when the report is empty."""
    if not actuals.report:
        return None
    causes = {entry_cause(entry) for entry in actuals.report}
    cause = causes.pop() if len(causes) == 1 else None
    return cause if cause is not None else UNREADABLE


def no_data_reason(actuals) -> str | None:
    """Why the page has no actuals to show, from the document's actuals part (an ActualsInput), or
    None when it has some. The first that applies: devagent reported its actuals file unavailable
    (report_cause); the document was built without actuals, or no slot in it is seen."""
    cause = report_cause(actuals)
    if cause is not None:
        return NO_DATA_CAUSE.format(cause=cause)
    if not actuals.wired or not any(seen(issue) for issue in actuals.issues.values()):
        return NO_DATA_NONE
    return None


# --- the effort summary -------------------------------------------------------------------------


@dataclass(frozen=True)
class IssueEffort:
    """A window issue of a built site: an issue of its leaves that has an actuals object and a last
    work date in the effort window. Its whole time counts in that window."""

    issue: str
    key: str  # its first leaf's key, in line order: the anchor of that leaf on the site's page
    operator_hours: float | None  # the three figures are None when not seen: unknown, never zero
    agent_hours: float | None
    tokens: int | float | None

    @property
    def seen(self) -> bool:
        return self.operator_hours is not None


@dataclass(frozen=True)
class SiteEffort:
    """A built site's effort over the window. Sums run over its seen window issues; a share is the
    site's sum as a percentage of the built sites' sum, unrounded."""

    state: str  # one of STATES
    # None, as are `tokens` and both shares, for no_actuals, no_events and no_sessions: unknown, never zero.
    operator_hours: float | None
    tokens: int | float | None
    issues: tuple[IssueEffort, ...]  # the window issues, in line order; () for no_actuals and no_events
    effort_share: float | None = None  # of operator time; None also when the summary does not show effort shares
    token_share: float | None = None  # of tokens; None also when the summary does not show token shares

    @property
    def unseen(self) -> int:
        """The window issues that are not seen."""
        return sum(not issue.seen for issue in self.issues)


@dataclass(frozen=True)
class Coverage:
    """What the actuals read cover: `hosts` is the distinct host of every session of every issue slot
    in the document, sorted by code point, as given; `generated_at` is the actuals file's time (aware,
    UTC), or None when the document names none."""

    hosts: tuple[str, ...]
    generated_at: datetime | None


def coverage(actuals) -> Coverage:
    """What a document's actuals part (an ActualsInput) covers, its names as written."""
    return Coverage(tuple(sorted({host for slot in actuals.issues.values() for host in slot.hosts})),
                    actuals.generated_at)


@dataclass(frozen=True)
class EffortSummary:
    no_data: str | None  # why the page has no actuals to show (no_data_reason); None when it has some
    coverage: Coverage
    window_weeks: int
    sites: dict[str, SiteEffort]  # {built site: SiteEffort}, config order
    effort_reason: str | None  # why no effort share is shown: `no_data`, else NO_OPERATOR_TIME's text; None when shown
    token_reason: str | None  # as effort_reason, for the token shares: `no_data`, else NO_TOKENS' text
    incomplete_sites: int  # the built sites in an INCOMPLETE_STATES state

    @property
    def effort_shown(self) -> bool:
        """Whether any effort share is shown: the page has actuals and the total is not 0."""
        return self.effort_reason is None

    @property
    def token_shown(self) -> bool:
        return self.token_reason is None

    @property
    def complete(self) -> bool:
        """Effort shares are shown and every built site is `complete` or `no_work`."""
        return self.effort_shown and self.incomplete_sites == 0


def leaf_issues(data) -> dict:
    """{issue: its first leaf in line order} over the leaves of a site (a SiteData) that hold an
    issue id: one issue per site, however many leaves hold it. A row's id is not a leaf's."""
    found = {}
    for leaf in data.leaves:
        if leaf.issue is not None:
            found.setdefault(leaf.issue, leaf)
    return found


def _window_issue(issue, leaf, slot) -> IssueEffort:
    if not seen(slot):
        return IssueEffort(issue, leaf.key, None, None, None)
    return IssueEffort(issue, leaf.key, slot.operator_s / SECONDS_PER_HOUR,
                       slot.agent_wall_s / SECONDS_PER_HOUR, slot.tokens)


def _site_effort(name, data, slots, as_of, weeks) -> SiteEffort:
    """The built site `name`'s state, window issues and sums, its shares not yet taken. `data` is
    its SiteData and `slots` the document's {(project, issue): IssueActuals}."""
    held = {issue: (leaf, slots[name, issue]) for issue, leaf in leaf_issues(data).items() if (name, issue) in slots}
    if not held:
        return SiteEffort(NO_ACTUALS, None, None, ())
    if any(slot.events is None for _, slot in held.values()):
        return SiteEffort(NO_EVENTS, None, None, ())
    issues = []
    for issue, (leaf, slot) in held.items():
        day = last_work_date(slot.events, as_of)
        if day is not None and in_window(day, as_of, weeks):
            issues.append(_window_issue(issue, leaf, slot))
    counted = [issue for issue in issues if issue.seen]
    if issues and not counted:
        return SiteEffort(NO_SESSIONS, None, None, tuple(issues))
    state = PARTIAL if len(counted) < len(issues) else COMPLETE if issues else NO_WORK
    return SiteEffort(state, sum((issue.operator_hours for issue in counted), 0.0),
                      sum(issue.tokens for issue in counted), tuple(issues))


def _not_shown(no_data, total, text, weeks) -> str | None:
    """Why a share is not shown, or None when it is: the page's reason for having no actuals, else
    `text` when the built sites' `total` is 0."""
    if no_data is not None:
        return no_data
    return None if total else text.format(weeks=weeks)


def _share(value, total, shown) -> float | None:
    return value / total * 100 if shown and value is not None else None


def effort_summary(result, as_of, window_weeks) -> EffortSummary:
    """Where the operator's time and the tokens went over the `window_weeks` weeks that end on
    `as_of`, per built site of a BuildResult (strategic.built_sites), from the actuals of the
    portfolio JSON the build read.

    A site's issues are its leaves' (leaf_issues): an object on any other id, or on a leaf of a site
    that is not built, is in no sum. Each site's state is the first that applies: `no_actuals` (no
    issue of it has an object), `no_events` (an object of its issues has no event history:
    `milestones` is null), `no_sessions` (it has window issues and none is seen), `partial` (some
    are not seen), `no_work` (it has no window issue: its share is 0) and `complete`.

    A share is shown only when the page has actuals (no_data_reason gives None) and the built
    sites' total is not 0; else each site's is None and the summary says why.
    """
    read = result.document.actuals
    no_data = no_data_reason(read)
    sites = {name: _site_effort(name, result.inputs[name].data, read.issues, as_of, window_weeks)
             for name in strategic.built_sites(result)}
    summed = [site for site in sites.values() if site.operator_hours is not None]
    operator_hours = sum(site.operator_hours for site in summed)
    tokens = sum(site.tokens for site in summed)
    effort_reason = _not_shown(no_data, operator_hours, NO_OPERATOR_TIME, window_weeks)
    token_reason = _not_shown(no_data, tokens, NO_TOKENS, window_weeks)
    sites = {name: replace(site, effort_share=_share(site.operator_hours, operator_hours, effort_reason is None),
                           token_share=_share(site.tokens, tokens, token_reason is None))
             for name, site in sites.items()}
    incomplete = sum(site.state in INCOMPLETE_STATES for site in sites.values())
    return EffortSummary(
        no_data=no_data, coverage=coverage(read), window_weeks=window_weeks, sites=sites,
        effort_reason=effort_reason, token_reason=token_reason, incomplete_sites=incomplete)


# --- attention per finished issue ---------------------------------------------------------------


@dataclass(frozen=True)
class MonthRow:
    """One calendar month of a built site's attention per finished issue."""

    year: int
    month: int  # 1 to 12
    partial: bool  # the as-of date's month, which runs only to that date
    hours: float | None  # the operator hours of the month's issues over `count`, unrounded; None when `count` is 0
    count: int  # the site's finished issues that are seen and whose finish date is in the month


@dataclass(frozen=True)
class SiteAttention:
    """A built site's attention per finished issue. A finished issue is in one month row, in one
    of the two counts, or (seen, and finished before the first month) in none of them."""

    months: tuple[MonthRow, ...]  # oldest first; the last is the as-of date's month
    finished_unseen: int  # the finished issues that are not seen, and the finished leaves with no issue id
    finished_undated: int  # the finished issues that are seen and have no finish date


def _month_number(day) -> int:
    """The calendar month of `day` as a count of months: the next month's is one more."""
    return day.year * 12 + day.month - 1


def _finished(name, data, slots, as_of) -> tuple[int, int, list]:
    """The built site `name`'s finished issues, each in one place: (finished_unseen,
    finished_undated, [(issue, slot, finish day)] of the seen and dated ones, in line order).
    `data` is its SiteData and `slots` the document's {(project, issue): IssueActuals}.
    attention_per_finished_issue states the rules; the weekly rows use the same ones."""
    unseen = sum(leaf.state == DONE and leaf.issue is None for leaf in data.leaves)
    undated = 0
    dated = []
    for issue, leaf in leaf_issues(data).items():
        if leaf.state != DONE:
            continue
        slot = slots.get((name, issue))
        if slot is None or not seen(slot):
            unseen += 1
            continue
        day = finish_date(slot.events, as_of) if slot.events is not None else None
        if day is None:
            undated += 1
        else:
            dated.append((issue, slot, day))
    return unseen, undated, dated


def _site_attention(name, data, slots, as_of, months) -> SiteAttention:
    """The built site `name`'s month rows and counts. `data` is its SiteData and `slots` the
    document's {(project, issue): IssueActuals}."""
    first = _month_number(as_of) - months + 1
    spent = [[] for _ in range(months)]  # per month, the operator seconds of each issue finished in it
    unseen, undated, dated = _finished(name, data, slots, as_of)
    for _, slot, day in dated:
        if _month_number(day) >= first:  # never after the as-of month: no finish date is after `as_of`
            spent[_month_number(day) - first].append(slot.operator_s)
    rows = []
    for at, seconds in enumerate(spent):
        year, month = divmod(first + at, 12)
        hours = sum(seconds) / SECONDS_PER_HOUR / len(seconds) if seconds else None
        rows.append(MonthRow(year, month + 1, at == months - 1, hours, len(seconds)))
    return SiteAttention(tuple(rows), unseen, undated)


def attention_per_finished_issue(result, as_of, months=ATTENTION_MONTHS) -> dict[str, SiteAttention]:
    """{built site: its SiteAttention}, in config order, for a BuildResult (strategic.built_sites),
    from the actuals of the portfolio JSON the build read: the operator's hours per finished issue
    in each of the `months` calendar months that end with the month of `as_of`.

    A site's finished issues are its issues (leaf_issues: each once, at its first leaf) whose leaf
    is done (`[x]`); a skipped leaf (`[-]`) is not finished work, and is nowhere here. Each
    finished issue lands in one place, the first that applies: not seen (no object, or one that
    is not `seen`), in `finished_unseen`; seen with no finish date (finish_date gives none, or the
    object's event history was not read: `milestones` is null), in `finished_undated`; seen and
    finished in one of the months, in that month's row; seen and finished before them, nowhere.
    A done leaf with no issue id has no issue to hold actuals: each counts in `finished_unseen`.

    A row's `hours` is the operator time of its issues over their count. An issue's whole time
    counts in the month it finished, whenever it was spent. Nothing here looks at a site's effort
    state or at why a page has no actuals: every built site gets its rows and counts.
    """
    slots = result.document.actuals.issues
    return {name: _site_attention(name, result.inputs[name].data, slots, as_of, months)
            for name in strategic.built_sites(result)}


# --- agent time, operator time and tokens per finished issue, week by week (#234) --------------


@dataclass(frozen=True)
class Finished:
    """A finished issue that is seen and dated, as a week row holds it."""

    site: str
    issue: str
    slot: object  # the reader's IssueActuals, whole: later figures pool more of its fields


@dataclass(frozen=True)
class WeekRow:
    """One Monday-to-Sunday week of agent time, operator time and tokens per finished issue."""

    monday: date
    partial: bool  # the as-of date's week, which runs only to that date
    issues: tuple[Finished, ...]  # the issues that finished in the week: sites in config order, each in line order

    @property
    def count(self) -> int:
        return len(self.issues)

    def _mean(self, values, per=1):
        """The sum of `values` over `per`, over the count, unrounded; None when the count is 0."""
        return sum(values) / per / self.count if self.issues else None

    @property
    def agent_h(self) -> float | None:
        """The agent's wall-clock hours (agent_wall_s) per issue."""
        return self._mean((f.slot.agent_wall_s for f in self.issues), SECONDS_PER_HOUR)

    @property
    def operator_h(self) -> float | None:
        return self._mean((f.slot.operator_s for f in self.issues), SECONDS_PER_HOUR)

    @property
    def tokens(self) -> float | None:
        return self._mean(f.slot.tokens for f in self.issues)

    # The split (#235): shares of the row's pooled sums, never a mean of each issue's share. With no
    # issue, all four are None; else exactly one of each part's share and reason is.

    @property
    def busy_shares(self) -> tuple[float, float, float] | None:
        """The (tests, CI, model) shares of the issues' summed busy time, in percent, unrounded."""
        return self._busy[0]

    @property
    def busy_reason(self) -> str | None:
        return self._busy[1]

    @property
    def fable_share(self) -> float | None:
        """The Fable models' share of the issues' summed tokens, in percent, unrounded."""
        shares = self._tokens[0]
        return None if shares is None else shares[0]

    @property
    def token_reason(self) -> str | None:
        return self._tokens[1]

    @property
    def _busy(self):
        return self._shares("agent_busy_s", ("tests_s", "ci_s", "model_s"), NO_BUSY_BREAKDOWN, NO_BUSY_TIME)

    @property
    def _tokens(self):
        return self._shares("tokens", ("fable_tokens",), NO_TOKEN_BREAKDOWN, NO_TOKEN_TOTAL)

    def _shares(self, whole, parts, lacking, zero):
        """(the parts' shares of the summed whole, None) or (None, the reason); (None, None) with no
        issue. A slot lacking the whole or a part reads `lacking`; a summed whole of 0 reads `zero`."""
        if not self.issues:
            return None, None
        slots = [f.slot for f in self.issues]
        if any(getattr(slot, name) is None for slot in slots for name in (whole, *parts)):
            return None, lacking
        total = sum(getattr(slot, whole) for slot in slots)
        if not total:
            return None, zero
        shares = tuple(sum(getattr(slot, part) for slot in slots) / total * 100 for part in parts)
        return (shares, None) if all(map(_reads, shares)) else (None, lacking)


def _reads(share) -> bool:
    """Whether a share reads as a percent: finite, and no more than 100 when rounded half up. A part
    whose sum exceeds its whole is not one devagent's fields can give."""
    return math.isfinite(share) and math.floor(share + 0.5) <= 100


@dataclass(frozen=True)
class PaceAcross:
    """The weekly rows across built sites: each week's issues pooled over the sites whose finished
    issues can be dated here (dated_here)."""

    weeks: tuple[WeekRow, ...]  # oldest first; the last is the as-of date's week
    sites: int  # the built sites pooled
    left_out: int  # the built sites that are not: their event history was not read


def week_monday(day) -> date:
    """The Monday of `day`'s Monday-to-Sunday week."""
    return day - timedelta(days=day.weekday())


def _week_mondays(as_of, weeks) -> tuple[date, ...]:
    """The Mondays of the `weeks` weeks that end with `as_of`'s, oldest first."""
    last = week_monday(as_of)
    return tuple(last - timedelta(days=7 * (weeks - 1 - at)) for at in range(weeks))


def _week_rows(mondays, issues) -> tuple[WeekRow, ...]:
    """A WeekRow per Monday, holding that week's list of `issues`; the last is the partial one."""
    return tuple(WeekRow(monday, at == len(mondays) - 1, tuple(found))
                 for at, (monday, found) in enumerate(zip(mondays, issues)))


def dated_here(site) -> bool:
    """Whether a built site's finished issues can be dated here (its SiteEffort): its event history
    was read. The one rule for the attention rows and for leaving a site out of the weekly rows
    across sites."""
    return site.state != NO_EVENTS


def pace_per_finished_issue(result, as_of, weeks=PACE_WEEKS) -> dict[str, tuple[WeekRow, ...]]:
    """{built site: its week rows}, in config order, for a BuildResult (strategic.built_sites), from
    the actuals of the portfolio JSON the build read: the `weeks` Monday-to-Sunday weeks that end
    with the week of `as_of`, oldest first. The last is always partial, even on a Sunday.

    A site's finished issues are attention_per_finished_issue's, by the same rules (_finished): each
    seen issue with a finish date is in the week holding that date, its whole time and tokens
    there, whenever they were spent; one finished before the first Monday is in no row. Nothing
    here looks at a site's effort state or at why a page has no actuals.
    """
    slots = result.document.actuals.issues
    mondays = _week_mondays(as_of, weeks)
    out = {}
    for name in strategic.built_sites(result):
        found = [[] for _ in mondays]
        _, _, dated = _finished(name, result.inputs[name].data, slots, as_of)
        for issue, slot, day in dated:
            if day >= mondays[0]:  # never after the as-of week: no finish date is after `as_of`
                found[(day - mondays[0]).days // 7].append(Finished(name, issue, slot))
        out[name] = _week_rows(mondays, found)
    return out


def pace_across(pace, summary, as_of, weeks=PACE_WEEKS) -> PaceAcross:
    """The week rows across built sites: `pace` is pace_per_finished_issue's, of the same as-of date
    and number of weeks, and `summary` the build's EffortSummary. Each week pools the issues of the
    sites that are dated_here, in config order; the others are counted as left out. Its weeks are
    dated from `as_of`, so with no site to pool they are still the `weeks` weeks, each empty.
    Nothing here looks at why a page has no actuals.
    """
    pooled = [rows for name, rows in pace.items() if dated_here(summary.sites[name])]
    issues = [[f for rows in pooled for f in rows[at].issues] for at in range(weeks)]
    return PaceAcross(_week_rows(_week_mondays(as_of, weeks), issues), len(pooled), len(pace) - len(pooled))
