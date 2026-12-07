"""Measured attention ratio records (#40) built in a test, for the planner, the plan file and the
week view: a measured record and a not-measured one, shaped as gantry/measured.py makes them."""

from gantry import measured
from gantry.attention import SiteRatio


def measured_record(value, n=7, zero=0, unusable=0):
    """A measured site's record: `value` from `n` used issues, with the two left-out tallies."""
    basis = measured.BASIS.format(n=n) + measured.left_out_text(zero, unusable)
    return measured.MeasuredRatio(value, n, measured.MEASURED_MIN_ISSUES, zero, unusable, measured.SOURCE_ACTUALS,
                                  basis, None, SiteRatio(value, "measured", n=n, basis=basis))


def not_measured_record(reason="4 issues, fewer than 5", n=4, zero=0, unusable=0):
    """A site's record that is not measured, for `reason`."""
    return measured.MeasuredRatio(None, n, measured.MEASURED_MIN_ISSUES, zero, unusable, measured.SOURCE_ACTUALS,
                                  None, reason, None)


PLAN_FIELDS = ("value", "n", "min", "left_out_zero_agent", "left_out_unusable", "source", "basis", "reason")
