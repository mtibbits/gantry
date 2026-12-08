"""A built site's measured attention ratio (#40): the operator's time over the agent's, per issue.

Each built site gets one record: the median of operator time over agent wall time across the
site's used issues, from the actuals of the portfolio JSON the build read (#25), or why it has
none. The planner passes a measured record's site ratio to leaf_attention as `measured=`, so it
ranks below an `h:` score and above a declared ratio (#36, #39). docs/week-plan.md, "Measured
attention", states the rules.
"""

import statistics
from dataclasses import asdict, dataclass

from gantry import strategic
from gantry.actuals import DONE, closed_date, leaf_issues, report_cause
from gantry.attention import SiteRatio, rate_problem
from gantry.config import finite_number

# The fewest used issues a site is measured from, counted after the left-out ones are taken away.
MEASURED_MIN_ISSUES = 5
SOURCE_ACTUALS = "actuals"
BASIS = "measured from actuals as seen by this build machine ({n} issues)"
LEFT_OUT_ZERO = "; {k} left out with no agent time"
LEFT_OUT_UNUSABLE = "; {j} left out with unusable times"
# The not-measured reasons, in the order they are tried.
CAUSE = "actuals {cause}"  # actuals.report_cause: missing, invalid, stale or unreadable
NO_ACTUALS = "no actuals in the portfolio JSON"  # the document was built without actuals
NO_ISSUE_IDS = "no done leaves with issue: ids"
NO_EVENTS = "no event history read"  # every slot of the site's done issues has `milestones: null`
FEWER = "{n} issues, fewer than {min}"
FEWER_ONE = "1 issue, fewer than {min}"
REFUSED = "median {problem}"  # attention.rate_problem's text: "above 24" or "not finite"


@dataclass(frozen=True)
class MeasuredRatio:
    """A built site's measured attention ratio, or why it has none (`reason`). Its fields are the
    record the week plan writes (plan_fields)."""

    value: float | None = None  # the median; None when the site is not measured
    n: int = 0  # the used issues
    min: int = MEASURED_MIN_ISSUES
    left_out_zero_agent: int | None = 0  # counted issues with agent wall time 0
    left_out_unusable: int | None = 0  # counted issues with a time that is not a finite number from 0
    source: str = SOURCE_ACTUALS
    basis: str | None = None  # BASIS and the left-out clauses; None when the site is not measured
    reason: str | None = None  # None when the site is measured

    def __post_init__(self):
        if (self.value is None) == (self.reason is None):
            raise ValueError("a MeasuredRatio holds exactly one of value and reason")
        if (self.value is None) != (self.basis is None):
            raise ValueError("a MeasuredRatio holds a basis exactly when it holds a value")

    @property
    def site_ratio(self) -> SiteRatio | None:
        """What the planner passes as `measured=`; None when the site is not measured."""
        return None if self.value is None else SiteRatio(self.value, "measured", n=self.n, basis=self.basis)

    def plan_fields(self) -> dict:
        """The record as the week plan writes it."""
        return asdict(self)


def left_out_text(zero, unusable) -> str:
    """The left-out clauses of a basis or a reason, "" when both tallies are 0 or None."""
    text = LEFT_OUT_ZERO.format(k=zero) if zero else ""
    return text + (LEFT_OUT_UNUSABLE.format(j=unusable) if unusable else "")


def _usable(seconds) -> bool:
    return finite_number(seconds) and seconds >= 0


def _not_measured(reason, n=0, zero=0, unusable=0) -> MeasuredRatio:
    return MeasuredRatio(n=n, left_out_zero_agent=zero, left_out_unusable=unusable, reason=reason)


def _site_record(name, data, slots, as_of) -> MeasuredRatio:
    """The record of the built site `name` of a document wired for actuals with no report. `data`
    is its SiteData and `slots` the document's {(project, issue): IssueActuals}."""
    done = [issue for issue, leaf in leaf_issues(data).items() if leaf.state == DONE]
    if not done:
        return _not_measured(NO_ISSUE_IDS)
    held = [slots[name, issue] for issue in done if (name, issue) in slots]
    if held and all(slot.events is None for slot in held):
        return _not_measured(NO_EVENTS)
    ratios, zero, unusable = [], 0, 0
    for slot in held:
        if not slot.hosts or slot.events is None or closed_date(slot.events, as_of) is None:
            continue  # not counted
        operator, agent = slot.operator_s, slot.agent_wall_s
        if not (_usable(operator) and _usable(agent)):
            unusable += 1
        elif agent == 0:
            zero += 1
        else:
            ratios.append(operator / agent)
    n = len(ratios)
    if n < MEASURED_MIN_ISSUES:
        return _not_measured((FEWER_ONE if n == 1 else FEWER).format(n=n, min=MEASURED_MIN_ISSUES), n, zero, unusable)
    value = statistics.median(ratios)
    problem = rate_problem(value)
    if problem is not None:
        return _not_measured(REFUSED.format(problem=problem), n, zero, unusable)
    basis = BASIS.format(n=n) + left_out_text(zero, unusable)
    return MeasuredRatio(value, n, left_out_zero_agent=zero, left_out_unusable=unusable, basis=basis)


def measured_ratios(result, as_of) -> dict[str, MeasuredRatio]:
    """{built site: its MeasuredRatio}, in config order, for a BuildResult (strategic.built_sites),
    from the actuals of the portfolio JSON the build read, as of `as_of`.

    A site's issues are its leaves' (actuals.leaf_issues: each once, at its first leaf). One is
    counted when its leaf is done (`[x]`), it has an object here with at least one session and its
    event history, and it has a `closed` row on or before `as_of` (actuals.closed_date). A counted
    issue whose operator or agent time is not a finite number from 0 is left out as unusable; one
    whose agent time is 0 is left out as having none. The rest are used: the value is the median of
    their operator time over agent time, when there are at least MEASURED_MIN_ISSUES of them and
    attention.rate_problem finds nothing wrong with it.

    The reason, when a site is not measured, is the first that applies: devagent reported its
    actuals file unavailable (CAUSE), the document was built without actuals (NO_ACTUALS), the
    site has no done leaf with an issue id (NO_ISSUE_IDS), every object of its done issues lacks
    its event history (NO_EVENTS), too few used issues (FEWER), the median is not a rate (REFUSED).
    """
    read = result.document.actuals
    cause = report_cause(read)
    if cause is not None:
        unread = _not_measured(CAUSE.format(cause=cause))
    elif not read.wired:
        unread = _not_measured(NO_ACTUALS)
    else:
        unread = None
    return {name: unread or _site_record(name, result.inputs[name].data, read.issues, as_of)
            for name in strategic.built_sites(result)}
