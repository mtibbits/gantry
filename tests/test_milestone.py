"""The autonomy milestone's state (#24): milestone_status over the portfolio
reader's real shapes, on constructed build data and on sample builds, and the
one leaf scan check_portfolio shares with it."""

from pathlib import Path
from types import SimpleNamespace

import pytest

import helpers_portfolio as hp
from gantry import milestone
from gantry.build import build_all, write_all
from gantry.config import load_config
from gantry.links import leaf_href
from gantry.milestone import STATES, issues_by_site, milestone_status, site_leaves
from gantry.portfolio_file import read_portfolio_file, report_entries
from gantry.roots import directory_roots
from gantry.views import worksite
from helpers_config import copy_samples, lands, replace_bytes, sample_build
from sample_roles import SMALL
from test_samples import ROOT

SITE = "alpha"
NS = "life"
REACHED = Path(__file__).parent / "fixtures" / "milestone" / "reached.md"
SAMPLE_PORTFOLIO = ROOT / "samples" / "portfolio.md"
SAMPLE_MILESTONE = ('issue = "Issue-5"', "label = \"keeper's door repainted\"")
REACHED_MILESTONE = ('issue = "Issue-1"', 'label = "old paint stripped"')


def settings(top="", tables=""):
    """A portfolio file's text: `top` right after the version key, `tables` after [capacity]."""
    return ("# Portfolio\n\n## Business requirements\n\n- BR-1: Keep it small.\n\n## Settings\n\n```toml\n"
            f"portfolio_version = 1\n{top}\n[capacity]\nattention_hours = {{ mon = 4 }}\nagent_lanes = 1\n"
            f"{tables}```\n")


def table(project=SITE, issue="Issue-1", more=""):
    return f'\n[milestone]\nproject = "{project}"\nissue = "{issue}"\n{more}'


def read(tmp_path, text):
    """The portfolio file `text` as the reader reads it; None writes no file."""
    path = tmp_path / "portfolio.md"
    if text is not None:
        path.write_bytes(text.encode("utf-8"))
    return read_portfolio_file(directory_roots([tmp_path]), path, br_namespace=NS)


def result_of(*nodes, built=True, reason=None):
    """A build of one site, SITE, holding `nodes`; not built with `reason` when not `built`."""
    summary = SimpleNamespace(name=SITE, status="built" if built else "not_built", reason=reason)
    return SimpleNamespace(summaries=(summary,), sites=(SimpleNamespace(name=SITE),),
                           inputs={SITE: SimpleNamespace(data=hp.site(*nodes, name=SITE))})


def entries_of(portfolio, result):
    """report_entries with the issue sets from the shared scan, as the build makes them."""
    return tuple(report_entries(portfolio, [s.name for s in result.sites], issues_by_site(site_leaves(result))))


def status(tmp_path, text, result):
    """(MilestoneStatus, entries, Portfolio) for the portfolio file `text` on `result`."""
    portfolio = read(tmp_path, text)
    entries = entries_of(portfolio, result)
    return milestone_status(portfolio, entries, result), entries, portfolio


def kinds(entries):
    return [(e.kind, e.key_path) for e in entries]


def no_leaf_messages(entries):
    return [e.message for e in entries if e.kind == "milestone_no_leaf"]


PENDING = hp.node("Strip the paint", issue="Issue-1")
DONE = hp.node("Strip the paint", issue="Issue-1", glyph="x")


# --- the states, in the issue's order (AC1) ----------------------------------------------


def test_states_are_the_issue_order():
    assert STATES == ("no_portfolio_file", "not_known", "not_configured", "not_readable", "unknown_project",
                      "site_not_built", "no_leaf", "reached", "not_reached", "skipped")


def test_no_portfolio_file_configured():
    got = milestone_status(None, (), result_of(DONE))
    assert got.state == "no_portfolio_file"
    assert (got.label, got.site, got.issue, got.href) == (None, None, None, None)


NOT_READ = {
    "missing": None,
    "no_settings": "# Portfolio\n\n## Business requirements\n\n- BR-1: Keep it small.\n",
    "bad_version": settings(tables=table()).replace("portfolio_version = 1", "portfolio_version = 2"),
    "invalid_toml": settings(tables=table() + "[milestone\n"),
}


@pytest.mark.verifies("gantry:SR-6")
@pytest.mark.parametrize("case", list(NOT_READ))
def test_settings_not_read_is_not_known(tmp_path, case):
    got, _, portfolio = status(tmp_path, NOT_READ[case], result_of(DONE))
    assert portfolio.settings_read is False
    assert got.state == "not_known"
    assert (got.label, got.site, got.issue) == (None, None, None)


def test_no_milestone_table_is_not_configured(tmp_path):
    got, entries, portfolio = status(tmp_path, settings(), result_of(DONE))
    assert portfolio.settings_read and portfolio.milestone is None
    assert not [k for k in kinds(entries) if (k[1] or "").startswith("milestone")]
    assert got.state == "not_configured"


def test_misspelt_milestone_table_is_not_configured(tmp_path):
    # The issue's rule: settings read and no [milestone] table. The edge is in the report, not silent.
    got, entries, _ = status(tmp_path, settings(tables=table().replace("[milestone]", "[milestones]")),
                             result_of(DONE))
    assert got.state == "not_configured"
    assert ("unknown_key", "milestones") in kinds(entries)


UNUSABLE = {
    "outline_issue": settings(tables=table(issue="3.2")),
    "issue_3": settings(tables=f'\n[milestone]\nproject = "{SITE}"\nissue = 3\n'),
    "no_project": settings(tables='\n[milestone]\nissue = "Issue-1"\n'),
    "empty_table": settings(tables="\n[milestone]\n"),
    "scalar": settings(top="milestone = 3\n"),
    "inline_bad_project": settings(top='milestone = { project = 1, issue = "Issue-1" }\n'),
}


@pytest.mark.parametrize("case", list(UNUSABLE))
def test_unusable_table_is_not_readable(tmp_path, case):
    assert len(UNUSABLE) == 6
    got, entries, portfolio = status(tmp_path, UNUSABLE[case], result_of(DONE))
    assert portfolio.settings_read and portfolio.milestone is None
    assert [k for k in kinds(entries) if k[1] == "milestone" or (k[1] or "").startswith("milestone.")]
    assert got.state == "not_readable"
    assert (got.label, got.site, got.issue) == (None, None, None)


@pytest.mark.parametrize("more", ["label = 3\n", 'colour = "red"\n'])
def test_bad_label_and_unknown_key_still_resolve(tmp_path, more):
    got, entries, _ = status(tmp_path, settings(tables=table(more=more)), result_of(PENDING))
    assert {e.kind for e in entries} & {"bad_value", "unknown_key"}  # the control's entry is reported
    assert got.state == "not_reached"
    assert got.label == "autonomy milestone"


def test_unknown_project(tmp_path):
    got, entries, _ = status(tmp_path, settings(tables=table(project="nowhere", more='label = "door"\n')),
                             result_of(DONE))
    assert ("unknown_project", "milestone.project") in kinds(entries)
    assert got.state == "unknown_project"
    assert (got.label, got.site, got.issue, got.href) == ("door", "nowhere", "Issue-1", None)


def test_bad_milestone_beats_unknown_project(tmp_path):
    got, entries, _ = status(tmp_path, settings(tables=table(project="nowhere", issue="3.2")), result_of(DONE))
    assert ("unknown_project", "milestone.project") in kinds(entries)
    assert ("bad_milestone", "milestone.issue") in kinds(entries)
    assert got.state == "not_readable"


@pytest.mark.verifies("gantry:SR-6")
def test_site_not_built_gives_its_reason(tmp_path):
    got, entries, _ = status(tmp_path, settings(tables=table()), result_of(DONE, built=False, reason="no WBS.md: x"))
    assert got.state == "site_not_built"
    assert (got.reason, got.label, got.site, got.issue) == ("no WBS.md: x", "autonomy milestone", SITE, "Issue-1")
    # The sibling-check rule: check_portfolio reports milestone_no_leaf too, and the band keeps the earlier state.
    assert no_leaf_messages(entries) == [f"site '{SITE}' could not be read, so the milestone leaf cannot be found"]


@pytest.mark.parametrize("nodes", [
    (hp.node("Other", issue="Issue-2"),),
    (hp.node("A row", hp.node("Its leaf", issue="Issue-2"), issue="Issue-1"),),  # a row, not a leaf, holds the id
], ids=["other_issue", "row_holds_it"])
def test_no_leaf_carries_the_issue(tmp_path, nodes):
    got, entries, _ = status(tmp_path, settings(tables=table()), result_of(*nodes))
    assert got.state == "no_leaf"
    assert (got.issue, got.site, got.leaves, got.href) == ("Issue-1", SITE, 0, None)
    assert no_leaf_messages(entries) == [f"no leaf on '{SITE}' has issue 'Issue-1'"]


@pytest.mark.verifies("gantry:FR-15")
def test_done_leaf_is_reached(tmp_path):
    got, entries, _ = status(tmp_path, settings(tables=table()), result_of(DONE))
    assert got.state == "reached"
    assert (got.href, got.leaves) == (leaf_href(SITE, "Issue-1", from_top=True), 1)
    assert got.href == "sites/alpha.html#leaf-Issue-1"
    assert no_leaf_messages(entries) == []


@pytest.mark.verifies("gantry:FR-15")
def test_skipped_leaf_is_skipped(tmp_path):
    got, _, _ = status(tmp_path, settings(tables=table()), result_of(hp.node("Strip", issue="Issue-1", glyph="-")))
    assert got.state == "skipped"
    assert got.href == "sites/alpha.html#leaf-Issue-1"


@pytest.mark.parametrize("glyph,leaf_state", [(" ", "pending"), ("~", "in_progress"), ("!", "stuck"),
                                              ("?", "blocked_external"), ("P", "parked")])
@pytest.mark.verifies("gantry:FR-15")
def test_open_leaf_is_not_reached(tmp_path, glyph, leaf_state):
    got, entries, _ = status(tmp_path, settings(tables=table()),
                             result_of(hp.node("Strip", issue="Issue-1", glyph=glyph)))
    assert got.state == "not_reached"
    assert got.leaf_state == leaf_state
    assert no_leaf_messages(entries) == []


def test_two_leaves_the_first_is_shown(tmp_path):
    result = result_of(PENDING, hp.node("Strip it again", issue="Issue-1", glyph="x"))
    assert [leaf.key for leaf in site_leaves(result)[SITE]] == ["Issue-1", "2"]  # P3: the second is keyed 2
    got, _, _ = status(tmp_path, settings(tables=table()), result)
    assert (got.state, got.leaf_state, got.leaves) == ("not_reached", "pending", 2)
    assert got.href.endswith("#leaf-Issue-1")


# --- the shared scan ---------------------------------------------------------------------


def test_site_leaves_and_issue_sets():
    result = result_of(DONE, hp.node("No issue"), hp.node("A row", hp.node("Child", issue="Issue-3"), issue="Issue-9"))
    leaves = site_leaves(result)
    assert list(leaves) == [SITE] and [leaf.title for leaf in leaves[SITE]] == ["Strip the paint", "No issue", "Child"]
    assert issues_by_site(leaves) == {SITE: frozenset({"Issue-1", "Issue-3"})}
    assert site_leaves(result_of(DONE, built=False, reason="r")) == {SITE: None}
    assert issues_by_site({SITE: None}) == {SITE: None}


def test_build_takes_issue_sets_from_the_shared_scan(tmp_path, monkeypatch):
    from gantry import strategic

    real, calls = milestone.issues_by_site, []

    def spy(leaves_by_site):
        got = real(leaves_by_site)
        calls.append(got)
        return got

    monkeypatch.setattr(milestone, "issues_by_site", spy)
    copy = copy_samples(tmp_path)
    result = build_all(load_config(copy / "gantry.sample.toml"), samples=copy)
    assert len(calls) == 1
    # Its output is the inline scan's before #24.
    built = set(strategic.built_sites(result))
    before = {s.name: frozenset(leaf.issue for leaf in result.inputs[s.name].data.leaves if leaf.issue is not None)
              if s.name in built else None for s in result.sites}
    assert calls[0] == before
    assert result.portfolio_entries == tuple(report_entries(result.portfolio, [s.name for s in result.sites], before))


# --- on sample builds (AC1's link, AC2) ----------------------------------------------------


def build_status(result):
    return milestone_status(result.portfolio, result.portfolio_entries, result)


def written(copy):
    result, _, error = write_all(build_all(load_config(copy / "gantry.sample.toml"), samples=copy))
    assert error is None
    return result


@pytest.mark.verifies("gantry:FR-15")
def test_link_lands_on_a_written_page(tmp_path):
    copy = copy_samples(tmp_path / "open")
    got = build_status(written(copy))
    assert got.state == "not_reached" and got.leaf_state == "pending"
    assert got.href == f"sites/{SMALL}.html#leaf-Issue-5"
    assert lands(copy / "out", "strategic.html", got.href)
    copy = copy_samples(tmp_path / "reached")
    (copy / "portfolio.md").write_bytes(REACHED.read_bytes())
    got = build_status(written(copy))
    assert got.state == "reached" and got.label == "old paint stripped"
    assert got.href == f"sites/{SMALL}.html#leaf-Issue-1"
    assert lands(copy / "out", "strategic.html", got.href)


def test_reached_fixture_is_the_sample_file_but_its_milestone():
    text = REACHED.read_bytes()
    for old, new in zip(REACHED_MILESTONE, SAMPLE_MILESTONE):
        assert text.count(old.encode("utf-8")) == 1
        text = text.replace(old.encode("utf-8"), new.encode("utf-8"))
    assert text == SAMPLE_PORTFOLIO.read_bytes()


def test_names_no_leaf_agrees_with_milestone_no_leaf_on_a_built_site(tmp_path):
    copy = copy_samples(tmp_path / "issue99")
    replace_bytes(copy / "portfolio.md", 'issue = "Issue-5"', 'issue = "Issue-99"')
    result = build_all(load_config(copy / "gantry.sample.toml"), samples=copy)
    assert no_leaf_messages(result.portfolio_entries) == [f"no leaf on '{SMALL}' has issue 'Issue-99'"]
    assert build_status(result).state == "no_leaf"
    result = sample_build(tmp_path / "plain")
    assert no_leaf_messages(result.portfolio_entries) == []
    assert build_status(result).state == "not_reached"


def test_site_not_built_keeps_its_state_over_milestone_no_leaf(tmp_path, monkeypatch):
    render_model = worksite.render_model

    def failing(m, **kw):
        if m["site"] == SMALL:
            raise ValueError("x")
        return render_model(m, **kw)

    monkeypatch.setattr(worksite, "render_model", failing)
    result = sample_build(tmp_path)
    assert no_leaf_messages(result.portfolio_entries) == [
        f"site '{SMALL}' could not be read, so the milestone leaf cannot be found"]
    got = build_status(result)
    reason = next(s.reason for s in result.summaries if s.name == SMALL)
    assert got.state == "site_not_built" and got.reason == reason and reason


def test_site_write_failure_shows_site_not_built(tmp_path):
    # Built when check_portfolio ran, not written after: the band says so, though no entry does.
    copy = copy_samples(tmp_path)
    (copy / "out" / "sites" / f"{SMALL}.html").mkdir(parents=True)
    result, _, error = write_all(build_all(load_config(copy / "gantry.sample.toml"), samples=copy))
    assert error is None
    assert no_leaf_messages(result.portfolio_entries) == []
    reason = next(s.reason for s in result.summaries if s.name == SMALL)
    got = build_status(result)
    assert got.state == "site_not_built" and got.reason == reason
    assert reason.startswith(f"cannot write sites/{SMALL}.html")
