"""The binding resource (#24): binding_from_plan over the week planner's real
plans (#61). It copies the plan's pool and computes none."""

from dataclasses import replace

import pytest

from gantry.binding import BASIS, NO_PLAN_IN_BUILD, binding_from_plan
from gantry.planner import plan_to_json
from test_planner import plan_of, portfolio_md

AS_OF = "2026-01-19"


@pytest.mark.parametrize("base,pool", [("binds_attention", "operator attention hours"),
                                       ("binds_lanes", "agent lanes")])
@pytest.mark.verifies("gantry:FR-19")
def test_binding_fixtures(tmp_path, base, pool):
    plan = plan_of(tmp_path, base)
    assert plan.status == "planned" and plan.binding["pool"] == pool
    got = binding_from_plan(plan)
    assert (got.pool, got.basis, got.as_of) == (pool, "week plan", AS_OF)
    assert BASIS == "week plan"
    assert got.none_ran_out is False and got.no_data is False and got.reason is None


@pytest.mark.verifies("gantry:FR-19")
def test_none_ran_out(tmp_path):
    plan = plan_of(tmp_path, "binds_lanes", portfolio=portfolio_md(lanes=5))
    assert plan.status == "planned" and plan.binding["pool"] is None
    got = binding_from_plan(plan)
    assert got.pool is None and got.none_ran_out is True and got.no_data is False
    assert got.as_of == AS_OF


@pytest.mark.verifies("gantry:SR-6")
def test_no_plan_gives_the_planners_reason(tmp_path):
    plan = plan_of(tmp_path, "binds_attention", config={"portfolio_file": None})
    # A no_plan plan's binding also says no pool ran out (planner._binding([])): status is read first.
    assert plan.status == "no_plan" and plan.binding["pool"] is None
    got = binding_from_plan(plan)
    assert got.no_data is True and got.reason == "no portfolio_file is configured"
    assert got.none_ran_out is False and got.pool is None
    assert got.as_of == AS_OF


@pytest.mark.parametrize("version", [2, 0, True, "1"], ids=["2", "0", "True", "str_1"])
def test_unknown_version_reads_no_field(tmp_path, version):
    plan = plan_of(tmp_path, "binds_attention")
    assert plan.binding["pool"] is not None  # the plan names a pool, which must not be read
    got = binding_from_plan(replace(plan, plan_version=version))
    assert got.no_data is True and got.reason == f"week plan version {version} not known"
    assert got.pool is None and got.as_of is None and got.none_ran_out is False


def test_no_plan_object():
    got = binding_from_plan(None)
    assert got.no_data is True and got.reason == NO_PLAN_IN_BUILD == "this build made no week plan"
    assert got.pool is None and got.as_of is None


def test_other_status_is_no_data(tmp_path):
    plan = plan_of(tmp_path, "binds_attention")
    got = binding_from_plan(replace(plan, status="other", reason=None))
    assert got.no_data is True and got.reason is None and got.pool is None


def test_plan_is_not_changed(tmp_path):
    plan = plan_of(tmp_path, "binds_lanes")
    before = plan_to_json(plan)
    binding_from_plan(plan)
    assert plan_to_json(plan) == before
