"""The warm-up list in a full build (#33): one call, one fault's reach, and which plans it opens."""

import os

import pytest

from gantry import build
from gantry import devagent_records as dr
from gantry.config import load_config
from helpers_config import copy_samples, demo_build, lands, sample_build
from page_safety import assert_page_safe
from test_build import daily_page, spy_on

pytestmark = pytest.mark.verifies("gantry:FR-11")

PLAN = "## Tasks\n\n- [x] Weigh the first load\n- [ ] Weigh the second load\n"


@pytest.mark.parametrize("site_page_fails", [False, True])
def test_called_once(tmp_path, monkeypatch, site_page_fails):
    copy = copy_samples(tmp_path)
    if site_page_fails:  # the daily page is then drawn a second time
        (copy / "out" / "sites" / "harbor.html").mkdir(parents=True)
    calls = spy_on(monkeypatch, build, "warm_up")
    drawn = spy_on(monkeypatch, build.daily, "render_daily")
    code, _, _, stderr = demo_build(tmp_path, monkeypatch, copy=copy)
    assert (code, len(drawn)) == (0, 2 if site_page_fails else 1), stderr
    ((plan, result, as_of), made), = calls
    assert plan is result.plan and as_of == result.config.as_of
    assert made.status == "planned" and made.items


def test_a_site_build_makes_no_list(tmp_path, monkeypatch):
    calls = spy_on(monkeypatch, build, "warm_up")
    code, _, _, stderr = demo_build(tmp_path, monkeypatch, "--site", "harbor")
    assert (code, calls) == (0, []), stderr


def test_a_fault_stops_nothing(tmp_path, monkeypatch):
    plain, _, _, _ = demo_build(tmp_path / "plain", monkeypatch, copy=copy_samples(tmp_path / "plain"))

    def fail(*args, **kwargs):
        raise RuntimeError("a leaf's own words")

    monkeypatch.setattr(build, "warm_up", fail)
    code, out, _, stderr = demo_build(tmp_path / "faulty", monkeypatch, copy=copy_samples(tmp_path / "faulty"))
    assert code == plain == 0
    assert '<ul id="fires"' in daily_page(out)
    assert ("gantry: warning: the warm-up list could not be made: warm-up step failed: RuntimeError"
            in stderr.splitlines())
    assert "own words" not in stderr
    result = sample_build(tmp_path / "again")
    assert (result.warm_up.status, result.warm_up.reason) == ("failed", "warm-up step failed: RuntimeError")
    assert result.warm_up.items == () and result.fires.fires


def test_plans_read_for_the_day_only(tmp_path, monkeypatch):
    """quarry's Issue-3 is planned on the as-of date; harbor's Issue-6 only on later days."""
    copy = copy_samples(tmp_path)
    for folder in ("quarry/Issue-3", "harbor/Issue-6"):
        (copy / folder / "imPlan.md").write_bytes(PLAN.encode("utf-8"))
    opened = []
    spy_on(monkeypatch, dr, "read_bytes_confined",
           before=lambda roots, path, **kwargs: opened.append(os.path.relpath(path, copy).replace(os.sep, "/")))
    result = build.build_all(load_config(copy / "gantry.sample.toml"), samples=copy)
    assert [path for path in opened if path.endswith("/imPlan.md")] == ["quarry/Issue-3/imPlan.md"]
    assert {(item.site, item.issue): item.context[-1] for item in result.warm_up.items}[("quarry", "Issue-3")] == (
        "next task: Weigh the second load")
    assert result.records["quarry"].issues["Issue-3"].plan.status == dr.LISTED


def test_demo_warm_up(tmp_path, monkeypatch):
    """The demo's list shows each kind of task the daily screen's readers need to see, and each link lands."""
    code, out, _, stderr = demo_build(tmp_path, monkeypatch)
    assert code == 0, stderr
    warm = assert_page_safe(daily_page(out), [])["warm_up"]
    assert warm["status"] == "planned" and warm["tasks"]
    context = [task["context"] for task in warm["tasks"]]
    assert any(one[0].startswith("next: step ") and one[1].startswith("next task: ") for one in context if len(one) == 2)
    for start in ("parked at step ", "stuck at step "):
        assert any(one[0].startswith(start) for one in context), start
    assert ["no issue id, so no devagent records"] in context
    assert any(task["estimate"].startswith("unestimated") for task in warm["tasks"])
    assert [task["href"] for task in warm["tasks"] if not lands(out, "daily.html", task["href"])] == []
