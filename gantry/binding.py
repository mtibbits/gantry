"""The binding resource (#24): the pool this build's week plan names as
binding, copied from the plan in memory and never computed here.

binding_from_plan reads only the fields the week plan's contract (#61) lets
a reader act on: the plan version first, then the status and its reason,
then the binding pool and the as-of date. A plan of a version this Gantry
does not know is no data, and none of its other fields is read. The plan is
never changed: every view of a build shares it. docs/strategic-page.md
states the cases.
"""

from dataclasses import dataclass

from gantry import planner

BASIS = "week plan"
KNOWN_VERSIONS = (planner.PLAN_VERSION,)
UNKNOWN_VERSION = "week plan version {version} not known"
NO_PLAN_IN_BUILD = "this build made no week plan"


@dataclass(frozen=True)
class BindingStatus:
    """The binding pool by name; or none_ran_out; or no_data with a reason (None when the plan gives none)."""

    pool: str | None = None
    none_ran_out: bool = False
    no_data: bool = False
    reason: str | None = None
    as_of: str | None = None  # the plan's as-of date, YYYY-MM-DD; None without a plan of a known version
    basis: str = BASIS


def binding_from_plan(plan) -> BindingStatus:
    """The binding resource of this build's WeekPlan, or of None when it made none."""
    if plan is None:
        return BindingStatus(no_data=True, reason=NO_PLAN_IN_BUILD)
    version = plan.plan_version
    if type(version) is not int or version not in KNOWN_VERSIONS:  # True == 1 must not pass
        return BindingStatus(no_data=True, reason=UNKNOWN_VERSION.format(version=version))
    if plan.status != "planned":
        # A plan that is not planned also says no pool ran out: the status is read first.
        reason = plan.reason if isinstance(plan.reason, str) and plan.reason else None
        return BindingStatus(no_data=True, reason=reason, as_of=plan.as_of)
    pool = plan.binding["pool"]
    if pool is None:
        return BindingStatus(none_ran_out=True, as_of=plan.as_of)
    return BindingStatus(pool=pool, as_of=plan.as_of)
