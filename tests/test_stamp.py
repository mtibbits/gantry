"""The build stamp and sample mode (#11).

Sample mode holds when every root of the run resolves inside the sample
directory, with #59's config_roots, outside and sample_dir. Every path here
is built at run time from tmp_path.
"""

import dataclasses
import os
import re
import shutil
from datetime import date, datetime, timezone
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath

import pytest

import check_demo
from gantry import stamp
from gantry.build import build_all, write_all
from gantry.config import PROMETHEUS_KEYS, MachineSettings, PrometheusSettings, load_config
from gantry.render import HOME_CLASS, HOME_TEXT, stamp_html
from gantry.roots import Roots, directory_roots
from gantry.stamp import (BUILT_STAMP, DATA_WRITTEN, SAMPLE_STAMP, outside, public_text, sample_dir, sample_mode,
                          stamp_text)
from helpers_config import (SPELLINGS, add_site_key, copy_samples, demo_build, home_of, home_stamp, literal,
                            windows_root, written_bytes)
from helpers_demo import clean_clone, run_child, stderr_of
from helpers_devagent import require_devagent
from helpers_docs import markdown_text, section, view_item
from helpers_history import require_git
from helpers_lanes import without_sample_times
from page_safety import assert_no_external_resources, assert_page_safe
from sample_roles import BUSY, LOOK_BACKS, OWN_UNIT, SAMPLE_LINK, SMALL, UNESTIMATED
from test_build import report_kinds, wbs_warnings, written_pages
from test_crosssite import force_render
from test_samples import ROOT

NOW = datetime(2026, 11, 7, 14, 3, tzinfo=timezone.utc)
# The committed sample document's generated_at (tools/sample_portfolio.py FIXED_TIME, #12).
WRITTEN = datetime(2026, 1, 12, 9, 30, tzinfo=timezone.utc)
DATA_LINE = "; devagent data written 2026-01-12 09:30 UTC"


def loaded(path):
    return load_config(path)


def test_sample_dir_from_source_tree(tmp_path):
    assert os.path.samefile(sample_dir(), ROOT / "samples")
    assert isinstance(sample_dir(), PurePath) and not isinstance(sample_dir(), Path)


def test_sample_config_is_sample_mode():
    assert sample_mode(loaded(ROOT / "samples" / "gantry.sample.toml")) is True


def test_an_address_ends_sample_mode():
    """A page that may hold a real machine's sessions never says it shows sample data (#282)."""
    config = loaded(ROOT / "samples" / "gantry.sample.toml")
    fetched = MachineSettings(file=None, url="http://gannet.example/snapshot.json")
    assert "gannet" in config.machines
    assert sample_mode(dataclasses.replace(config, machines={**config.machines, "gannet": fetched})) is False


def test_a_prometheus_address_ends_sample_mode():
    """What a Prometheus answers is not sample data (#287); a file inside the samples is."""
    config = loaded(ROOT / "samples" / "gantry.sample.toml")

    def with_table(**source):
        values = {key.name: key.default for key in PROMETHEUS_KEYS} | source
        return dataclasses.replace(config, prometheus=PrometheusSettings(**values))

    assert sample_mode(config) is True
    assert sample_mode(with_table(url="http://prometheus.example:9090")) is False
    assert sample_mode(with_table(file=ROOT / "samples" / "live" / "health.json")) is True


def _move_config(copy, outside_dir):
    """The config file itself outside the copy, every path in it absolute and inside."""
    text = (copy / "gantry.sample.toml").read_bytes().decode("utf-8")
    text = text.replace('devagent_config = "devagent/config.toml"',
                        f"devagent_config = {literal(copy / 'devagent' / 'config.toml')}")
    text = text.replace('output_dir = "out"', f"output_dir = {literal(copy / 'out')}")
    text = text.replace(f'requirements = "{SMALL}/requirements.md"',
                        f"requirements = {literal(copy / SMALL / 'requirements.md')}")
    moved = outside_dir / "gantry.toml"
    moved.write_bytes(text.encode("utf-8"))
    return moved


def _move_devagent(copy, outside_dir):
    devagent = copy / "devagent" / "config.toml"
    text = devagent.read_bytes().decode("utf-8")
    for name in ("harbor", "orchard", "quarry", "lighthouse", "bakery", "marsh"):
        text = text.replace(f'devdoc_dir = "../{name}"', f"devdoc_dir = {literal(copy / name)}")
    (outside_dir / "config.toml").write_bytes(text.encode("utf-8"))
    config = copy / "gantry.sample.toml"
    text = config.read_bytes().decode("utf-8").replace(
        'devagent_config = "devagent/config.toml"', f"devagent_config = {literal(outside_dir / 'config.toml')}")
    config.write_bytes(text.encode("utf-8"))
    return config


def _move_output(copy, outside_dir):
    config = copy / "gantry.sample.toml"
    text = config.read_bytes().decode("utf-8").replace('output_dir = "out"', f"output_dir = {literal(outside_dir)}")
    config.write_bytes(text.encode("utf-8"))
    return config


def _move_devdoc(copy, outside_dir):
    shutil.copytree(copy / BUSY, outside_dir / BUSY)
    devagent = copy / "devagent" / "config.toml"
    text = devagent.read_bytes().decode("utf-8").replace(
        f'devdoc_dir = "../{BUSY}"', f"devdoc_dir = {literal(outside_dir / BUSY)}")
    devagent.write_bytes(text.encode("utf-8"))
    return copy / "gantry.sample.toml"


def _move_requirements(copy, outside_dir):
    config = copy / "gantry.sample.toml"
    text = config.read_bytes().decode("utf-8").replace(
        f'requirements = "{SMALL}/requirements.md"', f"requirements = {literal(outside_dir / 'requirements.md')}")
    config.write_bytes(text.encode("utf-8"))
    return config


def _move_estimates(copy, outside_dir):
    config = copy / "gantry.sample.toml"
    add_site_key(config, BUSY, f"estimates = {literal(outside_dir / 'estimates.md')}\n")
    return config


def _move_verification(copy, outside_dir):
    # A results file outside samples/ turns sample mode off, like any root (#71).
    config = copy / "gantry.sample.toml"
    add_site_key(config, BUSY, f"verification = {literal(outside_dir / 'results.xml')}\n")
    return config


MOVES = {"config": _move_config, "devagent_config": _move_devagent, "output_dir": _move_output,
         "devdoc_dir": _move_devdoc, "requirements": _move_requirements, "estimates": _move_estimates,
         "verification": _move_verification}


@pytest.mark.parametrize("root", list(MOVES))
def test_root_outside_not_sample_mode(tmp_path, root):
    copy = copy_samples(tmp_path)
    assert sample_mode(loaded(copy / "gantry.sample.toml"), samples=copy) is True
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    config = MOVES[root](copy, elsewhere)
    assert sample_mode(loaded(config), samples=copy) is False


def test_outside_cases(tmp_path):
    base = copy_samples(tmp_path)
    up, sibling, out = base / ".." / "x", tmp_path / "samples-x", base / "out"
    assert not out.exists()
    assert [r.key for r in outside(directory_roots([up, sibling, out, base]), base)] == ["x", "samples-x"]


def test_stamp_texts(tmp_path):
    copy = copy_samples(tmp_path)
    config = loaded(copy / "gantry.sample.toml")
    assert stamp_text(config, generated_at=WRITTEN, now=NOW, samples=copy) == "sample data as of 2026-01-20"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    config = loaded(_move_output(copy, elsewhere))
    assert stamp_text(config, generated_at=WRITTEN, now=NOW, samples=copy) == (
        "built 2026-11-07 14:03 UTC; data as of 2026-01-20; devagent data written 2026-01-12 09:30 UTC")
    with pytest.raises(ValueError):
        stamp_text(config, generated_at=WRITTEN, now=datetime(2026, 11, 7, 14, 3), samples=copy)
    with pytest.raises(ValueError):
        stamp_text(config, generated_at=datetime(2026, 1, 12, 9, 30), now=NOW, samples=copy)


def test_stamp_doc():
    doc = (ROOT / "docs" / "worksite-page.md").read_bytes().decode("utf-8")
    assert f"`{SAMPLE_STAMP}`" in doc
    assert f"`{BUILT_STAMP}`" in doc
    assert f"`{BUILT_STAMP}{DATA_WRITTEN}`" in doc
    # The home link (#90): what it is, and the one exception to the rule that links stay in the folder.
    stamp_section = _doc_section(doc, "### The build stamp and sample mode")
    for phrase in (f"**{HOME_TEXT}**", "`../`", "`../../`", "A page outside sample mode never has it"):
        assert phrase in stamp_section, phrase
    (rule,) = [" ".join(p.split()) for p in doc.split("\n\n") if "under any path prefix" in " ".join(p.split())]
    assert HOME_TEXT in rule and "only link that leaves the folder" in rule
    (lands,) = view_item(markdown_text(ROOT / "docs" / "demo.md"), "Every link lands.")
    assert HOME_TEXT in lands and f"`{HOME_CLASS}`" in lands


# --- root paths in page text (#127) ---------------------------------------------------


@pytest.mark.parametrize("below", ["", "WBS.md"], ids=["root", "file"])
@pytest.mark.parametrize("which", ["given", "path"])
@pytest.mark.parametrize("spelling", SPELLINGS)
def test_public_text_replaces_every_spelling(spelling, which, below):
    root = windows_root()
    text = SPELLINGS[spelling](getattr(root, which) / below)
    assert "plans" in text
    got = public_text(f"cannot open {text}", Roots((root,)))
    assert "devdoc_dir of harbor" in got
    assert "plans" not in got
    assert got.count("'") == text.count("'") == (2 if spelling == "repr" else 0)
    assert below in got


@pytest.mark.parametrize("spelling", ["posix", "repr"])
def test_a_nested_root_keeps_its_own_label_in_every_spelling(spelling):
    outer = dataclasses.replace(windows_root(), site="outer")
    inner = dataclasses.replace(outer, site="inner", given=outer.given / "quay", path=outer.path / "quay")
    got = public_text(SPELLINGS[spelling](inner.given / "WBS.md"), Roots((outer, inner)))
    assert "devdoc_dir of inner" in got
    assert "outer" not in got


def test_a_short_root_does_not_match_inside_a_longer_spelling():
    # A drive root's str() is the start of every repr() spelling on the drive. The longest text goes first over
    # all spellings together: with every str() ahead of the rest, `outer` would match here and leave the path.
    drive = PureWindowsPath("C" + ":\\")
    outer = dataclasses.replace(windows_root(), site="outer", given=drive, path=drive)
    inner = dataclasses.replace(outer, site="inner", given=drive / "plans", path=drive / "plans")
    got = public_text(SPELLINGS["repr"](inner.given / "WBS.md"), Roots((outer, inner)))
    assert "devdoc_dir of inner" in got
    assert "outer" not in got and "plans" not in got


def test_a_path_keeps_the_label_of_its_own_root():
    # `two`'s path is also how repr() spells `one`'s. `one` comes first on purpose: with `two` first its
    # own label would be set first, whatever the order of the spellings.
    one, two = (dataclasses.replace(windows_root(), site=site, given=PurePosixPath(path), path=PurePosixPath(path))
                for site, path in (("one", "/planning/a\\b"), ("two", "/planning/a\\\\b")))
    assert repr(str(one.path))[1:-1] == str(two.path)
    assert public_text(str(two.path), Roots((one, two))) == "devdoc_dir of two"


# --- the home link (#90) --------------------------------------------------------------


def test_stamp_paragraph_forms():
    text = "sample data as of 2026-01-20"
    assert stamp_html(text, sample=True, from_top=True) == home_stamp("../")
    assert stamp_html(text, sample=True, from_top=False) == home_stamp("../../")
    for from_top in (True, False):
        assert stamp_html("built <b>", sample=False, from_top=from_top) == '<p class="label stamp">built &lt;b&gt;</p>'
        assert stamp_html("", sample=True, from_top=from_top) == stamp_html("", sample=False, from_top=from_top) == ""


@pytest.mark.parametrize("given", [{"sample": True}, {"from_top": True}])
def test_a_stamp_must_say_its_mode_and_depth(given):
    """A default would let a view added later drop the home link in silence."""
    with pytest.raises(TypeError, match="missing 1 required keyword-only argument"):
        stamp_html("x", **given)


def assert_links_home(rel, text):
    assert text.count(home_stamp(home_of(rel))) == 1, rel
    assert text.count("home-link") == 1, rel
    assert_page_safe(text, [])
    assert_no_external_resources(text, links=[SAMPLE_LINK[1]])


def test_every_sample_page_links_home(tmp_path, monkeypatch):
    copy = copy_samples(tmp_path)
    code, out, printed, err = demo_build(tmp_path, monkeypatch, copy=copy)
    assert code == 0, err
    pages = written_pages(out)
    # Every page the build says it wrote, the ones known today among them.
    assert {str(out / rel) for rel in pages} == {line for line in printed.splitlines() if line.endswith(".html")}
    assert set(pages) >= {"index.html", "daily.html", "week.html", "lanes.html", "strategic.html", "rtm.html", *LOOK_BACKS,
                          *(f"sites/{name}.html" for name in (BUSY, OWN_UNIT, SMALL, UNESTIMATED))}
    for rel, text in pages.items():
        assert_links_home(rel, text)
    assert [found for found in check_demo.links(out) if found[2] is not None] == []

    page = out / "sites" / f"{SMALL}.html"
    page.unlink()
    assert demo_build(tmp_path, monkeypatch, "--site", SMALL, copy=copy)[0] == 0
    assert_links_home(f"sites/{SMALL}.html", page.read_bytes().decode("utf-8"))


def test_a_page_drawn_again_keeps_the_home_link(tmp_path, monkeypatch):
    """A site page is drawn again when a site it names fails (#68), by a call of its own."""
    calls = force_render(monkeypatch, lambda site, n: site == BUSY)
    _, out, _, _ = demo_build(tmp_path, monkeypatch)
    assert calls[OWN_UNIT] == 2
    rel = f"sites/{OWN_UNIT}.html"
    assert_links_home(rel, written_pages(out)[rel])


def test_every_stamped_template_colours_its_links():
    """With no colour of the page's own, a dark page shows the browser's dark blue on near black."""
    coloured = re.compile(r"^ *(\.stamp )?a \{ color: var\(--link\); \}|^ *color-scheme:[^;]*\bdark\b", re.M)
    stamped = {}
    for path in sorted((ROOT / "gantry" / "templates").glob("*.html")):
        text = path.read_bytes().decode("utf-8")
        if "{{STAMP}}" in text or "{{MAIN}}" in text:  # the daily page's stamp is part of its MAIN
            stamped[path.name] = coloured.search(text) is not None
    assert len(stamped) == 8
    assert [name for name, ok in stamped.items() if not ok] == []


# --- repeatability --------------------------------------------------------------------


@pytest.mark.verifies("gantry:QA-4")
def test_demo_builds_byte_identical(tmp_path, monkeypatch):
    first = demo_build(tmp_path / "a", monkeypatch, copy=copy_samples(tmp_path / "a"))
    second = demo_build(tmp_path / "b", monkeypatch, copy=copy_samples(tmp_path / "b"))
    assert first[0] == second[0] == 0
    one, two = written_bytes(first[1]), written_bytes(second[1])
    assert len(one) == 12 + len(LOOK_BACKS)
    assert one == two
    # The identity covers the cross-site path (#68): the pages link 6 boxes on another site.
    assert sum(text.count(b'class="fbox fbox-open" href="') for rel, text in one.items() if rel.startswith("sites/")) == 6
    for rel, data in one.items():
        if rel in ("week-plan.json", "rtm.csv"):
            # the plan file carries the date in its own as_of field, and no stamp (#61); the CSV holds
            # requirement rows only, its as-of date on rtm.html (#73)
            continue
        text = data.decode("utf-8")
        assert "sample data as of 2026-01-20" in text, rel
        assert " UTC" not in (without_sample_times(text) if rel == "lanes.html" else text), rel


@pytest.mark.verifies("gantry:QA-3")
def test_outside_root_stamp_has_time(tmp_path):
    copy = copy_samples(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    config = load_config(_move_output(copy, elsewhere))
    result = build_all(config, now=NOW, samples=copy)
    expected = BUILT_STAMP.format(when="2026-11-07 14:03 UTC", date="2026-01-20") + DATA_LINE
    assert result.stamp == expected
    result, paths, error = write_all(result)
    assert error is None and len(paths) == 11 + len(LOOK_BACKS)
    assert result.strategic_error is None
    # Every page; rtm.csv carries no stamp, as the plan file does not (#73)
    stamped = [path for path in paths if Path(path).name != "rtm.csv"]
    assert len(stamped) == 10 + len(LOOK_BACKS)
    for path in stamped:
        text = Path(path).read_bytes().decode("utf-8")
        assert text.count(f'<p class="label stamp">{expected}</p>') == 1, path
        assert "home-link" not in text, path


@pytest.mark.verifies("gantry:QA-4")
def test_daily_page_same_on_two_days(tmp_path):
    """The demo's daily page holds no build time and no age (#34): two demo builds a year apart, each in its
    own process so that the clock is set before gantry is imported, write the same bytes."""
    require_devagent()
    require_git()
    clone = clean_clone(tmp_path)
    pages = []
    for day in (date(2026, 11, 7), date(2027, 11, 8)):
        ran = run_child(clone, day, "main")
        assert ran.returncode == 0, stderr_of(ran)
        pages.append((clone / "samples" / "out" / "daily.html").read_bytes())
    assert pages[0] == pages[1]
    assert SAMPLE_STAMP.format(date="2026-01-20").encode("utf-8") in pages[0]


# --- the data-time line (#12) -----------------------------------------------------------


def test_stamp_shows_the_documents_time_outside_sample_mode(tmp_path):
    """Outside sample mode every page and the index show when devagent wrote the document."""
    copy = copy_samples(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    result = build_all(load_config(_move_output(copy, elsewhere)), now=NOW, samples=copy)
    assert result.document.generated_at == WRITTEN
    assert result.stamp.endswith(DATA_LINE) and DATA_WRITTEN.format(when="2026-01-12 09:30 UTC") == DATA_LINE
    _, paths, error = write_all(result)
    pages = [path for path in paths if str(path).endswith(".html")]
    assert error is None and len(pages) == 10 + len(LOOK_BACKS)
    assert all(DATA_LINE in Path(path).read_bytes().decode("utf-8") for path in pages)


def test_sample_mode_stamp_has_no_data_time(tmp_path):
    copy = copy_samples(tmp_path)
    result = build_all(load_config(copy / "gantry.sample.toml"), now=NOW, samples=copy)
    assert result.stamp == SAMPLE_STAMP.format(date="2026-01-20")
    assert "devagent data written" not in result.stamp


def test_build_result_says_sample_mode(tmp_path):
    """The result carries what its stamp was made on, for a view that leaves a time out in sample mode."""
    from gantry.build import BuildResult

    copy = copy_samples(tmp_path / "in")
    inside = build_all(load_config(copy / "gantry.sample.toml"), now=NOW, samples=copy)
    assert inside.sample_mode is True and inside.stamp == SAMPLE_STAMP.format(date="2026-01-20")
    copy = copy_samples(tmp_path / "out")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    outside_it = build_all(load_config(_move_output(copy, elsewhere)), now=NOW, samples=copy)
    assert outside_it.sample_mode is False and outside_it.stamp.endswith(DATA_LINE)
    # write_all keeps it.
    assert write_all(inside)[0].sample_mode is True and write_all(outside_it)[0].sample_mode is False
    # A result made with no stamp behind it shows its times: the default is never sample mode.
    assert BuildResult(None, (), (), {}, {}, (), "", None).sample_mode is False


def test_portfolio_json_outside_samples_is_not_sample_mode(tmp_path):
    """The document is a root: one outside the sample directory ends sample mode, as any root does."""
    copy = copy_samples(tmp_path)
    config = copy / "gantry.sample.toml"
    assert sample_mode(loaded(config), samples=copy) is True
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    moved = elsewhere / "portfolio.json"
    shutil.copyfile(copy / "devagent" / "out" / "portfolio" / "portfolio.json", moved)
    text = config.read_bytes().decode("utf-8")
    old = 'portfolio_json = "devagent/out/portfolio/portfolio.json"'
    assert old in text
    config.write_bytes(text.replace(old, f"portfolio_json = {literal(moved)}").encode("utf-8"))
    assert sample_mode(loaded(config), samples=copy) is False
    assert stamp_text(loaded(config), generated_at=WRITTEN, now=NOW, samples=copy).endswith(DATA_LINE)


def test_site_build_stamp_matches_the_full_build(tmp_path, monkeypatch):
    """`gantry build --site` stamps its page with the same data-time line as the full build."""
    from helpers_config import run_main

    copy = copy_samples(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    config = _move_output(copy, elsewhere)
    monkeypatch.setattr(stamp, "sample_dir", lambda: copy)
    assert run_main("--config", str(config))[0] == 0
    out = loaded(config).output_dir
    full = (Path(out) / "sites" / f"{SMALL}.html").read_bytes().decode("utf-8")
    assert run_main("--config", str(config), "--site", SMALL)[0] == 0
    site = (Path(out) / "sites" / f"{SMALL}.html").read_bytes().decode("utf-8")
    assert DATA_LINE in full and DATA_LINE in site
    assert "home-link" not in full and "home-link" not in site


# --- the WBS.md time check never runs in sample mode (#205) -----------------------------------


def test_wbs_newer_never_in_sample_mode(tmp_path, monkeypatch):
    """Sample mode makes no stat for the check and reports nothing; the same tree outside sample
    mode (its output moved out) reports every built site."""
    from gantry import build
    from helpers_config import DOCUMENT_TIME_NS

    copy = copy_samples(tmp_path)
    when = DOCUMENT_TIME_NS + 86400 * 10**9
    touched = [p for p in copy.rglob("WBS.md") if not p.is_symlink()]
    for path in touched:
        os.utime(path, ns=(when, when))
    assert len(touched) >= 4

    def no_stat(*args, **kwargs):
        raise AssertionError("stat in sample mode")

    with monkeypatch.context() as patched:
        patched.setattr(build, "stat_confined", no_stat)
        result = build_all(load_config(copy / "gantry.sample.toml"), now=NOW, samples=copy)
    assert not [n for n in result.inputs if "wbs_newer" in report_kinds(result, n)]
    assert wbs_warnings(result) == []

    elsewhere = tmp_path / "elsewhere"
    result = build_all(load_config(_move_output(copy, elsewhere)), now=NOW, samples=copy)
    built = {s.name for s in result.summaries if s.status == "built"}
    reported = {n for n in result.inputs if "wbs_newer" in report_kinds(result, n)}
    assert len(built) == 4 and reported == built
    assert len(wbs_warnings(result)) == 4


def _doc_section(doc, heading):
    """helpers_docs.section, whitespace-collapsed."""
    found = section(doc, heading)
    assert found is not None, heading
    return " ".join(found.split())


def test_stamp_doc_states_the_wbs_check():
    """AC 2: the stamp section states the #205 check instead of the gap, and each other home of
    the fact carries it."""
    from gantry.build import WBS_NEWER

    doc = (ROOT / "docs" / "worksite-page.md").read_bytes().decode("utf-8")
    stamp_section = _doc_section(doc, "### The build stamp and sample mode")
    for phrase in (f"`{WBS_NEWER}`", "in a later second than", "`generated_at`", "may not be the one devagent read"):
        assert phrase in stamp_section, phrase
    assert "mtibbits/gantry#205" not in stamp_section and "the only sign" not in stamp_section
    assert "| `wbs_newer` |" in doc
    assert "WBS.md was modified after the portfolio JSON was written" in _doc_section(doc, "## Every site and the index")
    assert "WBS.md was modified" in _doc_section(doc, "### One site: `--site`")
    assert "`WBS.md`" in _doc_section(doc, "## The index")
    config = " ".join((ROOT / "docs" / "config.md").read_bytes().decode("utf-8").split())
    devdoc = config[config.index("**Use an absolute `devdoc_dir`.**"):]
    devdoc = devdoc[:devdoc.index("A `[site.<name>]` table")]
    assert "may not be the one devagent read" in devdoc


def test_docs_expect_the_wbs_warning_for_a_samples_copy():
    """A samples copy built outside sample mode (the release check's installed-plugin build) reports
    every built site: the sample document's generated_at is fixed, and the docs say so."""
    doc = (ROOT / "docs" / "worksite-page.md").read_bytes().decode("utf-8")
    assert "the sample document's `generated_at` is fixed" in _doc_section(doc, "### The build stamp and sample mode")
    readme = " ".join((ROOT / "README.md").read_bytes().decode("utf-8").split())
    step5 = readme[readme.index("5. Check that every page written carries"):]
    step5 = step5[:step5.index("- What is posted about a release")]
    assert "WBS.md was modified after the portfolio JSON was written" in step5
    assert "expected" in step5
