"""The navigation bar and the order a full build renders and writes its views in (#292)."""

import shutil

import pytest

import helpers_portfolio as hp
from gantry import build
from gantry.build import build_all, write_all
from gantry.config import load_config
from gantry.views import rtm, strategic, week
from helpers_config import page_links, run_main, write_site_tree
from test_worksite_page import find, text_of, tree

# The views write_all renders: {file: (the module it calls the renderer through, the renderer)}.
RENDERERS = {
    "week.html": (week, "render_week"),
    "strategic.html": (strategic, "render_strategic"),
    "rtm.html": (rtm, "render_rtm"),
    "index.html": (build, "render_index"),
}


def two_sites(tmp_path):
    """The config of an installation with two built sites, alpha and beta; its output is <tmp_path>/out."""
    page = hp.fixture_source("page")
    return write_site_tree(tmp_path, {"alpha": page, "beta": page})


def block(out, file):
    """Put a folder where the build writes `file`, so that one write fails."""
    (out / file).mkdir(parents=True)


def spy(monkeypatch, raises=None):
    """The events of a build, in order: a view's file when it is rendered, ("write", name) when a file is.
    `raises` is {file: function of the call's number, from 1}: the exception that call raises, or None."""
    events = []
    raises = raises or {}

    def wrap(file, module, name):
        real = getattr(module, name)

        def rendered(*args, **kwargs):
            events.append(file)
            error = raises[file](events.count(file)) if file in raises else None
            if error is not None:
                raise error
            return real(*args, **kwargs)

        monkeypatch.setattr(module, name, rendered)

    for file, (module, name) in RENDERERS.items():
        wrap(file, module, name)
    real_write = build.write_confined

    def write(roots, path, data, **kwargs):
        events.append(("write", path.name))
        return real_write(roots, path, data, **kwargs)

    monkeypatch.setattr(build, "write_confined", write)
    return events


def counts(events):
    return {file: events.count(file) for file in RENDERERS}


def read(out, file):
    return (out / file).read_bytes().decode("utf-8")


def index_list(out):
    """The text of each item of the index's own list of views."""
    t = tree(read(out, "index.html"))
    (box,) = [i for i, el in enumerate(t.elements) if el["attrs"].get("id") == "view-links"]
    return [text_of(t, i) for i in find(t, "li", within=box)]


# --- every view is rendered before a page is written ----------------------------------


def test_every_view_renders_before_any_page_is_written(tmp_path, monkeypatch):
    config = two_sites(tmp_path)
    events = spy(monkeypatch)
    assert run_main("--config", str(config))[0] == 0
    writes = [i for i, event in enumerate(events) if isinstance(event, tuple)]
    renders = [i for i, event in enumerate(events) if not isinstance(event, tuple)]
    assert ("write", "alpha.html") in events
    assert max(renders) < min(writes)


def test_clean_build_renders_each_view_once(tmp_path, monkeypatch):
    config = two_sites(tmp_path)
    events = spy(monkeypatch)
    assert run_main("--config", str(config))[0] == 0
    assert counts(events) == dict.fromkeys(RENDERERS, 1)


def test_site_write_failure_renders_the_views_again(tmp_path, monkeypatch):
    config = two_sites(tmp_path)
    out = tmp_path / "out"
    assert run_main("--config", str(config))[0] == 0
    # The control: a clean build's index links beta's page.
    assert any(href.startswith("sites/beta.html") for href in page_links(read(out, "index.html")))
    shutil.rmtree(out)
    block(out, "sites/beta.html")
    events = spy(monkeypatch)
    assert run_main("--config", str(config))[0] == 0
    assert counts(events) == dict.fromkeys(RENDERERS, 2)
    for file in RENDERERS:
        assert not [href for href in page_links(read(out, file)) if href.startswith("sites/beta.html")], file


@pytest.mark.parametrize("file, code", [("week.html", 1), ("strategic.html", 1), ("rtm.html", 0)])
def test_second_render_failure_is_reported(tmp_path, monkeypatch, file, code):
    config = two_sites(tmp_path)
    out = tmp_path / "out"
    block(out, "sites/beta.html")
    events = spy(monkeypatch, {file: lambda n: ValueError("again") if n == 2 else None})
    got, _, stderr = run_main("--config", str(config))
    assert got == code
    assert counts(events)[file] == 2
    assert f"cannot render {file}: ValueError: again" in stderr
    assert not (out / file).exists()
    t = tree(read(out, "index.html"))
    (box,) = [i for i, el in enumerate(t.elements) if el["attrs"].get("id") == "view-links"]
    listed = [t.elements[i]["attrs"]["href"] for i in find(t, "a", within=box)]
    others = [name for name in RENDERERS if name not in (file, "index.html")]
    assert sorted(listed) == sorted(others)
    assert all((out / name).is_file() for name in others)


def test_first_render_failure_is_not_retried(tmp_path, monkeypatch):
    config = two_sites(tmp_path)
    block(tmp_path / "out", "sites/beta.html")
    events = spy(monkeypatch, {"week.html": lambda n: ValueError("once") if n == 1 else None})
    result, _, index_error = write_all(build_all(load_config(config)))
    assert index_error is None
    assert events.count("week.html") == 1
    assert result.week_error == "cannot render week.html: ValueError: once"
    assert not (tmp_path / "out" / "week.html").exists()


@pytest.mark.parametrize("file", ["rtm.html", "rtm.csv"])
def test_index_keeps_its_list_when_the_matrix_is_not_written(tmp_path, file):
    config = two_sites(tmp_path)
    out = tmp_path / "out"
    block(out, file)
    assert run_main("--config", str(config))[0] == 0
    first, second, third = index_list(out)
    assert (first, second) == (week.LINK[0], strategic.VIEW_LINK[0])
    assert third.startswith(f"RTM not built: cannot write {file}: ")
    t = tree(read(out, "index.html"))
    (headline,) = [i for i, el in enumerate(t.elements) if el["attrs"].get("id") == "headline"]
    assert find(t, None, within=headline)


def test_index_first_render_error_stands(tmp_path, monkeypatch):
    config = two_sites(tmp_path)
    out = tmp_path / "out"
    block(out, "sites/beta.html")
    events = spy(monkeypatch, {"index.html": lambda n: OSError(5, "first") if n == 1 else None})
    _, written, index_error = write_all(build_all(load_config(config)))
    assert events.count("index.html") == 1
    assert "first" in index_error
    assert not (out / "index.html").exists()
    assert [path.name for path in written] == ["alpha.html", "week.html", "strategic.html", "rtm.html", "rtm.csv"]


def test_index_render_fault_writes_no_page(tmp_path, monkeypatch):
    config = two_sites(tmp_path)
    spy(monkeypatch, {"index.html": lambda n: RuntimeError("fault")})
    with pytest.raises(RuntimeError, match="fault"):
        run_main("--config", str(config))
    assert list((tmp_path / "out").rglob("*.html")) == []
