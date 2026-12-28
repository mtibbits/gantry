"""The Python scheduler and its JavaScript twin agree (#9).

The JavaScript side runs from a built page, through #53's run_function, so the
copy under test is the one a page carries. Each Node test takes the `node`
fixture: it skips without Node and jsdom, and fails instead under CI.

The constructed sets live here, so the main checks of work_order (against
plan on one lane) and heaviest (against every chain) do too; they need no Node.
"""

import importlib.util
import math
import random
import subprocess
import sys

import pytest

import helpers_portfolio as hp
from gantry.config import load_config
from gantry.schedule import chain_hours, heaviest, limit, plan, work_order
from gantry.views.worksite import render_page
from helpers_config import copy_samples, write_site_tree
from helpers_gate import gate_run
from page_safety import assert_page_safe
from page_script.gate import CI_SUFFIX
from page_script.harness import NODE_MISSING, PageScriptError, run_function
from sample_roles import READABLE
from test_samples import ROOT
from test_schedule import ITEM_REFUSALS, REFUSALS

LANES = range(1, 9)
TOOL = ROOT / "tools" / "check_schedulers.py"


def it(key, hours, preds=(), eff=3, ix=0):
    return {"key": key, "hours": hours, "preds": list(preds), "eff_priority": eff, "wbs_index": ix}


UNEQUAL = [it("a", 8, eff=2, ix=0), it("b", 5, ["a"], ix=1), it("c", 3, eff=1, ix=2), it("d", 2, ["c"], ix=3),
           it("e", 1, ["b", "d"], ix=4), it("f", 5, eff=4, ix=5), it("g", 3, ["f"], ix=6)]
FRACTIONAL = [it("a", 1 / 3, ix=0), it("b", 0.1, ["a"], ix=1), it("c", 7.3, eff=2, ix=2),
              it("d", 2.25, ["b", "c"], ix=3), it("e", 0.1, ix=4), it("f", 1 / 3, ["e"], ix=5)]
# Equal priority and WBS index everywhere: input order breaks every tie.
EQUAL = [it(k, 6, preds, eff=2, ix=0) for k, preds in
         (("a", ()), ("b", ()), ("c", ("a",)), ("d", ()), ("e", ("b", "c")), ("f", ()))]
NAMED = {"unequal": UNEQUAL, "fractional": FRACTIONAL, "equal": EQUAL}
HOURS = (1 / 3, 0.1, 0.7, 2.25, 6, 7.3)


def random_dags(count=32, seed=9):
    """(items, lanes) for `count` seeded DAGs; DAG i runs on 1 + i % 8 lanes."""
    rng = random.Random(seed)
    out = []
    for i in range(count):
        n = rng.randint(3, 14)
        items = [it(f"k{j}", rng.choice(HOURS), [f"k{p}" for p in range(j) if rng.random() < 0.25],
                    rng.randint(1, 4), rng.randint(0, n)) for j in range(n)]
        out.append((items, 1 + i % 8))
    return out


def constructed():
    """Every constructed (name, items, lanes) case."""
    cases = [(name, items, lanes) for name, items in NAMED.items() for lanes in LANES]
    return cases + [(f"random {i}", items, lanes) for i, (items, lanes) in enumerate(random_dags())]


def wait_sets():
    """Every constructed set once, as (name, items), for the functions that take no lanes."""
    return list({name: items for name, items, _ in constructed()}.items())


def js_plan(path, items, lanes):
    return {key: tuple(v) for key, v in run_function(path, "gantrySchedule.plan", [items, lanes])}


def write_page(tmp_path, text, name):
    path = tmp_path / f"{name}.html"
    path.write_bytes(text.encode("utf-8"))
    return path


@pytest.fixture
def page_path(tmp_path):
    return write_page(tmp_path, render_page("alpha", hp.fixture_site("page"), default_unit_hours=6), "page")


@pytest.mark.verifies("gantry:FR-4")
def test_agreement_on_sample_sites(node, tmp_path):
    for site in sorted(READABLE):
        for unit in ("6", "2.7"):
            folder = tmp_path / f"{site}-{unit}"
            config = load_config(write_site_tree(folder, {site: hp.source(b"# x\n")}, default_unit_hours=unit))
            data = hp.sample_site(site)
            path = write_page(folder, render_page(site, data, default_unit_hours=config.default_unit_hours), site)
            items = assert_page_safe(path.read_bytes().decode("utf-8"), [])["schedule"]["items"]
            assert items, site
            # The unit round-trips TOML, Python, JSON and JavaScript unchanged.
            assert {i["hours"] for i in items} == {float(unit)}
            for lanes in LANES:
                assert js_plan(path, items, lanes) == plan(items, lanes), (site, unit, lanes)


def test_agreement_on_constructed_sets(node, page_path):
    for name, items, lanes in constructed():
        assert js_plan(page_path, items, lanes) == plan(items, lanes), (name, lanes)


def test_limit_agrees(node, page_path):
    for name, items in NAMED.items():
        for lanes in LANES:
            assert run_function(page_path, "gantrySchedule.limit", [items, lanes]) == limit(items, lanes), (name, lanes)


def test_chain_hours_agree(node, page_path):
    # tools/check_schedulers.py compares plan alone; the hours are held to the page's here.
    for name, items in wait_sets():
        assert run_function(page_path, "gantrySchedule.chainHours", [items]) == chain_hours(items), name


def json_cases(cases):
    """The refusal cases JSON can carry to the page.

    JSON has no inf or nan, and a whole float lane count reaches JavaScript as
    an integer, so those cases stay Python-only.
    """
    return [case for case in cases
            if not isinstance(case[1], float)
            and all(not isinstance(i["hours"], float) or math.isfinite(i["hours"]) for i in case[0])]


# Python's refusal text to the page's, where they differ: Python writes a key or
# hours with repr, the page with JSON.stringify or String. Any other text these
# cases raise is the same on both sides. A new ITEM_REFUSALS case whose text
# quotes a key needs a row here.
PAGE_TEXT = {
    "plan: duplicate key 'a'": 'plan: duplicate key "a"',
    "plan: 'a' waits on 'z', which is not an item": 'plan: "a" waits on "z", which is not an item',
    "plan: 'a' has hours 0; hours must be a finite number above 0":
        'plan: "a" has hours 0; hours must be a finite number above 0',
    "plan: 'a' has hours -1.5; hours must be a finite number above 0":
        'plan: "a" has hours -1.5; hours must be a finite number above 0',
    "plan: 'a' has hours '3'; hours must be a finite number above 0":
        'plan: "a" has hours 3; hours must be a finite number above 0',
    "plan: 'a' has hours True; hours must be a finite number above 0":
        'plan: "a" has hours true; hours must be a finite number above 0',
}


def assert_same_refusal(path, fn, name, args):
    """fn(*args) and the page's `name` both refuse args, with the same full text by PAGE_TEXT."""
    with pytest.raises(ValueError) as python:
        fn(*args)
    with pytest.raises(PageScriptError) as page:
        run_function(path, name, args)
    text = str(python.value)
    assert str(page.value) == f"run_function: {name} threw Error: {PAGE_TEXT.get(text, text)}"


def test_refusals_agree(node, page_path):
    cases = json_cases(REFUSALS)
    assert len(cases) == len(REFUSALS) - 3
    for items, lanes, _ in cases:
        assert_same_refusal(page_path, plan, "gantrySchedule.plan", [items, lanes])


def test_chain_hours_refusals_agree(node, page_path):
    # Apart from plan's test: the page holds the cycle message twice, and each copy needs its own failing test.
    cases = json_cases(ITEM_REFUSALS)
    assert len(cases) == len(ITEM_REFUSALS) - 2
    for items, _, _ in cases:
        assert_same_refusal(page_path, chain_hours, "gantrySchedule.chainHours", [items])


@pytest.mark.verifies("gantry:FR-4")
def test_constructed_sets_plan_in_python():
    for name, items, lanes in constructed():
        p = plan(items, lanes)
        assert set(p) == {i["key"] for i in items}, name
        for item in items:
            start = p[item["key"]][0]
            assert all(p[pred][1] <= start for pred in item["preds"]), (name, item["key"])
            assert 0 <= p[item["key"]][2] < lanes


def test_work_order_is_the_one_lane_plan():
    # work_order is a heap form of plan(items, 1), held to it here.
    cases = [items for _, items in wait_sets()] + [items for items, _ in random_dags(count=64, seed=77)]
    for items in cases:
        planned = plan(items, 1)
        assert work_order(items) == sorted(planned, key=lambda k: planned[k][0])


def every_chain(items):
    """{keys: hours} for every chain of waits, from any item, hours added first to last."""
    hours = {item["key"]: item["hours"] for item in items}
    after = {key: [item["key"] for item in items if key in item["preds"]] for key in hours}
    chains = {}
    stack = [((key,), hours[key]) for key in hours]
    while stack:
        keys, total = stack.pop()
        chains[keys] = total
        stack.extend((keys + (key,), total + hours[key]) for key in after[keys[-1]])
    return chains


def test_heaviest_is_the_heaviest_of_every_chain():
    # Exact equality: rounded addition never reverses an order, so the walk's best is the best sum.
    for name, items in wait_sets():
        chains = every_chain(items)
        keys, total = heaviest(items)
        assert chains[keys] == total == max(chains.values()) == chain_hours(items), name


@pytest.mark.parametrize("ci", [None, "true"], ids=["unset", "true"])
def test_agreement_gate_end_to_end(tmp_path, ci):
    code, cases = gate_run(tmp_path, ci, module="tests/test_schedule_agreement.py")
    passed = [kind for kind, _ in cases].count("passed")
    others = [(kind, message) for kind, message in cases if kind != "passed"]
    if ci:
        assert all(kind in ("failure", "error") and NODE_MISSING + CI_SUFFIX in message for kind, message in others), others
        assert code == 1
    else:
        assert all(kind == "skipped" and message == NODE_MISSING for kind, message in others), others
        assert code == 0
    assert len(others) >= 5
    assert passed >= 2


# --- tools/check_schedulers.py -------------------------------------------------------


def run_tool(*args):
    return subprocess.run([sys.executable, str(TOOL), *args], cwd=ROOT, capture_output=True)


def test_check_schedulers_refuses_out_in_repo():
    for out in (ROOT / "check-out", ROOT):
        before = sorted(p.name for p in ROOT.iterdir())
        result = run_tool("--config", "samples/gantry.sample.toml", "--out", str(out))
        assert result.returncode == 2, result.stderr
        assert b"check_schedulers: --out must be outside the repository" in result.stderr
        assert sorted(p.name for p in ROOT.iterdir()) == before


def test_check_schedulers_build_error_names_type_only(tmp_path, capsys, monkeypatch):
    spec = importlib.util.spec_from_file_location("check_schedulers", TOOL)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)

    def boom(*args, **kwargs):
        raise KeyError("Issue-1 secret title")

    monkeypatch.setattr(tool, "page_model", boom)
    # A samples copy, which carries its portfolio document (#195): this module also runs with no git on PATH.
    copy = copy_samples(tmp_path)
    code = tool.main(["--config", str(copy / "gantry.sample.toml"), "--out", str(tmp_path / "out")])
    out, err = capsys.readouterr()
    assert (code, out) == (2, "")
    assert err.startswith("check_schedulers: ") and err.endswith(": cannot build its page: KeyError\n")
    assert "secret" not in err and "Traceback" not in err


def test_check_schedulers_agrees_on_samples(node, tmp_path):
    copy = copy_samples(tmp_path)
    result = run_tool("--config", str(copy / "gantry.sample.toml"), "--out", str(tmp_path / "out"))
    assert result.returncode == 0, result.stderr
    assert result.stdout.decode("utf-8").splitlines() == ["sites 4, skipped 2, leaves 28, lanes 1-8: agreed"]
    assert sorted(p.name for p in (tmp_path / "out" / "sites").iterdir()) == sorted(f"{s}.html" for s in READABLE)
