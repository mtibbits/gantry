"""The requirements traceability matrix (#73): what the build keeps for it,
its one model, the page, the CSV and the build's writing of both."""

import pytest

from gantry import build
from gantry.build import BuildResult, build_all, write_all
from gantry.config import load_config as load_gantry_config
from tests.helpers_config import copy_samples, sample_build
from tests.test_build import spy_on


@pytest.fixture
def sample_result(tmp_path):
    return sample_build(tmp_path)


# --- Task 1: what the build keeps (D1) ----------------------------------------


def test_build_keeps_what_the_rtm_reads(sample_result):
    result = sample_result
    br = result.catalog.br_namespace
    assert br
    assert len([k for k in result.catalog.requirements if not k.startswith(br + ":")]) == 15
    assert result.sites_not_read == ("marsh",)
    assert list(result.traces) == list(result.inputs)
    assert len(result.traces) == 4
    assert list(result.traces) == [s.name for s in result.sites if s.name in result.traces]
    for trace in result.traces.values():
        assert trace.report.unserved_scope == "installation"
        assert trace.report.sites_not_read == result.sites_not_read
    bare = BuildResult(*[None] * 8)
    assert bare.catalog is None
    assert bare.traces == {}
    assert bare.sites_not_read == ()
    assert bare.rtm_error is None


def test_one_trace_call_per_read_site(tmp_path, monkeypatch):
    calls = spy_on(monkeypatch, build, "build_site_trace")
    copy = copy_samples(tmp_path)
    config = load_gantry_config(copy / "gantry.sample.toml")
    result, _, _ = write_all(build_all(config, samples=copy))
    assert len(calls) == len(result.inputs)
