"""Effort and attention from devagent's actuals (#25): gantry/actuals.py's values from constructed
inputs. So far: an event's date, the effort window, an issue's last work and finish dates, why a
page has no actuals to show, the effort summary of a build (each built site's state, sums and
shares over the effort window), and each built site's attention per finished issue (six monthly
rows and the two counts beside them)."""

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import helpers_devagent as hd
import helpers_portfolio as hp
import sample_portfolio as sp
from gantry import actuals
from gantry.build import build_all, write_all
from gantry.config import load_config
from gantry.portfolio_json import EventRow, IssueActuals, map_document, read_portfolio
from gantry.roots import directory_roots
from helpers_config import write_site_tree
from helpers_strategic import page_data

AS_OF = date(2026, 3, 15)
NO_ACTUALS = "no data: no actuals in the portfolio JSON"


def rows(*pairs):
    """EventRows of (at, event) pairs, as the reader keeps an issue's events."""
    return tuple(EventRow(at, event) for at, event in pairs)


# --- dates, the window and the finish date (AC1) ----------------------------------------------


def test_event_date_shapes():
    # The written date, whatever follows it: no zone is converted (02:00 at +05:30 is the day before in UTC).
    for at in ("2026-03-09", "2026-03-09T14:02", "2026-03-09T23:59:59Z", "2026-03-09T02:00:00+05:30",
               "2026-03-09 09:15"):
        assert actuals.event_date(at) == date(2026, 3, 9), at
    for at in ("2026-02-30", "", "2026-01-01x"):
        assert actuals.event_date(at) is None, at
    # Shapes date.fromisoformat or int() would take: an ISO week date, digits that are not ASCII, a line end.
    for at in ("2026-W11-1", "٢٠٢٦-٠٣-٠٩", "2026-03-09\n"):
        assert actuals.event_date(at) is None, at
    # A row with such an `at` is ignored, wherever it would fall.
    undated = rows(("2026-02-30", "step_done"), ("2026-01-01x", "closed"), ("", "mr_merged"))
    assert actuals.last_work_date(undated, AS_OF) is None
    assert actuals.finish_date(undated, AS_OF) is None


def test_window_edges():
    assert actuals.in_window(date(2026, 3, 15), AS_OF, 4) is True  # the as-of day
    assert actuals.in_window(date(2026, 2, 16), AS_OF, 4) is True  # 27 days before
    assert actuals.in_window(date(2026, 2, 15), AS_OF, 4) is False  # 28 days before
    assert actuals.in_window(date(2026, 3, 16), AS_OF, 4) is False  # the day after
    assert actuals.in_window(date(2026, 3, 9), AS_OF, 1) is True
    assert actuals.in_window(date(2026, 3, 8), AS_OF, 1) is False
    # No date is computed from the weeks, so a count no date could hold raises nothing.
    assert actuals.in_window(date(1, 1, 1), AS_OF, 10**9) is True
    assert actuals.in_window(date(2026, 3, 16), AS_OF, 10**9) is False
    # The weeks are the portfolio file's thresholds.effort_window_weeks, else its default.
    assert actuals.window_weeks(None) == 4
    assert actuals.window_weeks(SimpleNamespace(thresholds=SimpleNamespace(effort_window_weeks=None))) == 4
    assert actuals.window_weeks(SimpleNamespace(thresholds=SimpleNamespace(effort_window_weeks=6))) == 6


def test_opened_and_log_place_nothing():
    assert actuals.last_work_date(rows(("2026-03-01T10:00:00Z", "opened")), AS_OF) is None
    assert actuals.last_work_date(rows(("2026-03-01T10:00:00Z", "opened"), ("2026-03-10 08:00", "log")), AS_OF) is None
    # A log row later than the last work row does not move the date.
    events = rows(("2026-03-01T10:00:00Z", "opened"), ("2026-03-03 09:15", "step_done"), ("2026-03-10 08:00", "log"))
    assert actuals.last_work_date(events, AS_OF) == date(2026, 3, 3)
    assert actuals.last_work_date((), AS_OF) is None
    # The vocabulary is open: any other word places the issue, and the rows need not be in date order.
    events = rows(("2026-03-07", "a_word_of_a_later_release"), ("2026-03-05", "mr_merged"), ("2026-03-06", "closed"))
    assert actuals.last_work_date(events, AS_OF) == date(2026, 3, 7)


def test_rows_after_as_of_are_ignored():
    events = rows(("2026-03-10", "step_done"), ("2026-03-15T23:59:59Z", "mr_opened"),
                  ("2026-03-16T00:00:00Z", "step_done"), ("2026-03-16", "closed"), ("2026-03-20", "mr_merged"))
    assert actuals.last_work_date(events, AS_OF) == date(2026, 3, 15)  # the as-of day itself counts
    assert actuals.finish_date(events, AS_OF) is None
    assert actuals.last_work_date(rows(("2026-03-16", "step_done")), AS_OF) is None
    assert actuals.finish_date(rows(("2026-03-15", "closed"), ("2026-03-16", "closed")), AS_OF) == date(2026, 3, 15)
    assert actuals.finish_date(rows(("2026-03-15", "mr_merged"), ("2026-03-16", "mr_merged")), AS_OF) == date(
        2026, 3, 15)


def test_finish_date_rules():
    # `closed` wins over a later `mr_merged`.
    assert actuals.finish_date(rows(("2026-03-05", "closed"), ("2026-03-08", "mr_merged")), AS_OF) == date(2026, 3, 5)
    # Only `mr_merged`: the latest one.
    assert actuals.finish_date(rows(("2026-03-08", "mr_merged")), AS_OF) == date(2026, 3, 8)
    assert actuals.finish_date(rows(("2026-03-08", "mr_merged"), ("2026-03-02", "mr_merged")), AS_OF) == date(
        2026, 3, 8)
    # Reopened and closed again: the last close on or before the as-of date.
    again = rows(("2026-03-02", "closed"), ("2026-03-04", "reopened"), ("2026-03-09", "closed"),
                 ("2026-03-12", "reopened"), ("2026-03-20", "closed"))
    assert actuals.finish_date(again, AS_OF) == date(2026, 3, 9)
    # A close after the as-of date falls back to an earlier `mr_merged`.
    assert actuals.finish_date(rows(("2026-03-10", "mr_merged"), ("2026-03-16", "closed")), AS_OF) == date(2026, 3, 10)
    # Neither row: no finish date.
    assert actuals.finish_date(rows(("2026-03-01", "opened"), ("2026-03-03", "step_done")), AS_OF) is None
    assert actuals.finish_date((), AS_OF) is None


# --- why there is no data (AC5) ---------------------------------------------------------------


def actuals_path(tmp_path) -> str:
    """An absolute path, as devagent starts each actuals_unavailable message with its home's actuals.json."""
    path = tmp_path / "da" / "actuals.json"
    assert path.is_absolute()
    return str(path)


def plain():
    """A document of two projects, one issue each, built without actuals."""
    return hp.document(hp.project("alpha", hp.node("A", issue="Issue-1")),
                       hp.project("beta", hp.node("B", issue="Issue-1")))


def reason(doc):
    return actuals.no_data_reason(map_document(doc).actuals)


def test_cause_of_each_form(tmp_path):
    path = actuals_path(tmp_path)
    assert actuals.cause_of(hp.ACTUALS_MISSING.format(path=path)) == "missing"
    unreadable = hp.ACTUALS_UNREADABLE.format(path=path, detail="Expecting value: line 1 column 1 (char 0)")
    assert actuals.cause_of(unreadable) == "unreadable"
    unusable = hp.ACTUALS_UNUSABLE.format(path=path, detail="actuals_version 2.0 is not major 1")
    assert actuals.cause_of(unusable) == "invalid"
    assert actuals.cause_of(hp.ACTUALS_STALE.format(path=path)) == "stale"
    # The days are devagent's own limit, whatever its number; the path may be a fixture's placeholder.
    assert actuals.cause_of(f"{path} was generated at 2026-01-01T00:00:00Z, more than 14 days before this document; "
                            "actuals are empty; run /devagent:actuals") == "stale"
    assert actuals.cause_of(
        "devagent-home/actuals.json does not exist; actuals are empty; run /devagent:actuals") == "missing"
    # A reworded message has no cause: a new wording, a changed ending, a number that is not digits.
    for message in (
        "reworded by a later release",
        "",
        f"{path} is absent; actuals are empty; run /devagent:actuals",
        f"{path} does not exist; actuals are empty",
        f"{path} cannot be read: PermissionError: Permission denied; actuals are empty",
        f"{path} is not a usable actuals document: not a JSON object; actuals are empty",
        f"{path} was generated at 2026-01-01T00:00:00Z, more than seven days before this document; "
        "actuals are empty; run /devagent:actuals",
        f"{path} was made at 2026-01-01T00:00:00Z, more than 7 days before this document; "
        "actuals are empty; run /devagent:actuals",
    ):
        assert actuals.cause_of(message) is None, message


def test_detail_cannot_pose(tmp_path):
    path = actuals_path(tmp_path)
    # A detail is devagent's free text. In a not-usable message it can end as the missing form does ...
    posing = hp.ACTUALS_UNUSABLE.format(path=path, detail="the file it names does not exist")
    assert posing.endswith(" does not exist; actuals are empty; run /devagent:actuals")
    assert actuals.cause_of(posing) == "invalid"
    # ... or hold the stale form's words and its whole ending.
    posing = hp.ACTUALS_UNUSABLE.format(
        path=path, detail="it was generated at 2026-01-01T00:00:00Z, more than 7 days before this document")
    assert posing.endswith(", more than 7 days before this document; actuals are empty; run /devagent:actuals")
    assert actuals.cause_of(posing) == "invalid"
    # In a could-not-be-read message it can hold the not-usable marker, with or without that form's ending.
    for detail in ("x is not a usable actuals document: y",
                   "x is not a usable actuals document: y; actuals are empty; run /devagent:actuals"):
        posing = hp.ACTUALS_UNREADABLE.format(path=path, detail=detail)
        assert " is not a usable actuals document: " in posing and posing.endswith("; actuals are empty")
        assert actuals.cause_of(posing) == "unreadable"


def test_entries_that_differ_are_unreadable(tmp_path):
    path = actuals_path(tmp_path)
    missing, stale = hp.ACTUALS_MISSING.format(path=path), hp.ACTUALS_STALE.format(path=path)
    wired = hp.with_actuals(plain(), {}, generated_at=None)
    # Two causes: devagent writes one message for every project, so entries that differ are not its own.
    doc = hp.unavailable(hp.unavailable(wired, missing, projects=["alpha"]), stale, projects=["beta"])
    assert [actuals.cause_of(e.message) for e in map_document(doc).actuals.report] == ["missing", "stale"]
    assert reason(doc) == "no data: actuals unreadable"
    # One entry with no cause beside one with a cause, and entries that all have none.
    doc = hp.unavailable(hp.unavailable(wired, missing, projects=["alpha"]), "reworded", projects=["beta"])
    assert reason(doc) == "no data: actuals unreadable"
    assert reason(hp.unavailable(wired, "reworded by a later release")) == "no data: actuals unreadable"
    # The same cause for every project is that cause.
    assert reason(hp.unavailable(wired, stale)) == "no data: actuals stale"


def test_report_wins_over_slots(tmp_path):
    path = actuals_path(tmp_path)
    filled = hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.slot()})
    assert reason(filled) is None
    # Entries beside a seen slot: the page has no data, and says devagent's cause.
    stale = hp.ACTUALS_STALE.format(path=path)
    for text, message in (
        ("no data: actuals missing", hp.ACTUALS_MISSING.format(path=path)),
        ("no data: actuals unreadable", hp.ACTUALS_UNREADABLE.format(path=path, detail="not valid JSON")),
        ("no data: actuals invalid", hp.ACTUALS_UNUSABLE.format(path=path, detail="inputs is not an object")),
        ("no data: actuals stale", stale),
    ):
        assert reason(hp.unavailable(filled, message)) == text
    # Stale with no seen slot is stale, not "no actuals"; so is an entry in a document built without actuals.
    assert reason(hp.unavailable(hp.with_actuals(plain(), {}, generated_at=None), stale)) == "no data: actuals stale"
    bare = hp.unavailable(plain(), stale)
    assert map_document(bare).actuals.wired is False and reason(bare) == "no data: actuals stale"


def test_not_wired_and_no_session():
    got = map_document(plain()).actuals
    assert got.wired is False and got.report == ()
    assert actuals.no_data_reason(got) == NO_ACTUALS
    # Wired, with every slot null; with a slot that has no session; with the empty form of a slot.
    assert reason(hp.with_actuals(plain(), {})) == NO_ACTUALS
    assert reason(hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.slot(sessions=())})) == NO_ACTUALS
    assert reason(hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.EMPTY_SLOT,
                                            ("beta", "Issue-1"): hp.EMPTY_SLOT})) == NO_ACTUALS
    # A session with no time, or with no tokens, is not seen either: unknown, never zero.
    assert reason(hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.slot(time=None)})) == NO_ACTUALS
    assert reason(hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.slot(tokens=None)})) == NO_ACTUALS
    assert actuals.seen(IssueActuals((), 610.0, 4980.5, 2029120.0, ())) is False
    assert actuals.seen(IssueActuals(("h1",), None, None, 2029120.0, ())) is False
    assert actuals.seen(IssueActuals(("h1",), 610.0, 4980.5, None, ())) is False


def test_read():
    doc = hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.slot()})
    got = map_document(doc).actuals
    assert got.wired is True and got.report == () and list(got.issues) == [("alpha", "Issue-1")]
    assert actuals.no_data_reason(got) is None
    # One seen slot is enough, beside one that is not; a zero is a value; unread events do not unsee a slot.
    assert reason(hp.with_actuals(plain(), {("alpha", "Issue-1"): hp.EMPTY_SLOT,
                                            ("beta", "Issue-1"): hp.slot(time=(0, 0), tokens=0)})) is None
    assert reason(hp.with_actuals(plain(), {("beta", "Issue-1"): hp.slot(events=None)})) is None
    assert actuals.seen(IssueActuals(("h1",), 0, 0, 0, None)) is True
    assert actuals.seen(IssueActuals(("h1", "h2"), 610.0, 4980.5, 2029120.0, ())) is True


def test_causes_match_the_pinned_aggregator(tmp_path):
    """The pinned aggregator's own message for an absent, a non-JSON, a wrong-version and an 8-day-old
    actuals.json, one run each over a scratch home: every project's entry has its cause, never None,
    so a devagent rewording fails here instead of mislabelling a page."""
    checkout = hd.require_devagent()
    cwd = tmp_path / "tree"
    for name in ("alpha", "beta"):
        (cwd / name).mkdir(parents=True)
        (cwd / name / "WBS.md").write_bytes(b"- [ ] One {issue: Issue-1}\n")
    home = cwd / "da"
    (home / "home").mkdir(parents=True)
    (home / "config.toml").write_bytes(
        b'[project.alpha]\ndevdoc_dir = "alpha"\n\n[project.beta]\ndevdoc_dir = "beta"\n')
    now = datetime.now(timezone.utc).replace(microsecond=0)
    # A file devagent calls usable, but for the one field each case changes.
    usable = {"actuals_version": "1.0", "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "inputs": {"project": None}, "issues": [], "projects": [], "unassigned": []}
    old = (now - timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cases = (
        ("missing", "no data: actuals missing", None),
        ("unreadable", "no data: actuals unreadable", b"{not JSON"),
        ("invalid", "no data: actuals invalid", sp.dumps({**usable, "actuals_version": "2.0"})),
        ("stale", "no data: actuals stale", sp.dumps({**usable, "generated_at": old})),
    )
    file = home / "actuals.json"
    for cause, text, content in cases:
        if content is None:
            assert not file.exists()
        else:
            file.write_bytes(content)
        got = read_portfolio(directory_roots([cwd]), sp.run_aggregator(checkout, cwd, home)).actuals
        assert [e.project for e in got.report] == ["alpha", "beta"], cause
        assert [actuals.cause_of(e.message) for e in got.report] == [cause, cause]
        assert all(e.message.startswith(f"{sp.home_text(home)}/actuals.json ") for e in got.report), cause
        assert got.wired is True and dict(got.issues) == {} and actuals.no_data_reason(got) == text


# --- the effort summary (AC1, AC2, AC3) -------------------------------------------------------
# Every fixture is read as of 2026-01-20 over 4 weeks: the window is 2025-12-24 to 2026-01-20.

DAY = date(2026, 1, 20)
INSIDE, FIRST_DAY, DAY_BEFORE = "2026-01-10T09:00:00Z", "2025-12-24 08:00", "2025-12-23T23:59:59Z"
NO_TIME = "no data: no operator time recorded in the last 4 weeks"
NO_TOKENS = "no data: no tokens recorded in the last 4 weeks"


def event(at, word="step_done"):
    """One event row as hp.slot takes it: a work row unless `word` says otherwise."""
    return (at, word, "Issue-1/checklist.md:31")


WORK = (event(INSIDE),)


def session(host):
    """One session on `host`, as hp.slot takes its sessions."""
    return ((host, "-work-site", "0b7c2f1e-5d1a-4c55-9a43-3f1d2e8b9c10"),)


def seen_slot(operator_s, tokens, events=WORK, host="h1"):
    """A seen issue's slot: one session on `host`, `operator_s` of operator time beside twice that
    of agent time, `tokens`, and one work row inside the window unless `events` says otherwise."""
    return hp.slot(sessions=session(host), time=(operator_s, 2 * operator_s), tokens=tokens, events=events)


def unseen_slot(events=WORK):
    """An object with no session: devagent made it from the issue's records, and no transcript on
    this build machine was charged to it."""
    return hp.slot(sessions=(), time=None, tokens=None, events=events)


def wbs(*issues, row=None):
    """A site of open leaves, one per id of `issues` in line order (an id may repeat), top-level or
    all under one row holding the id `row`: its WBS.md text and devagent's reading of it."""
    lines = [f"- [ ] Task {n} {{issue: {issue}}}\n" for n, issue in enumerate(issues, start=1)]
    nodes = [hp.node(f"Task {n}", issue=issue) for n, issue in enumerate(issues, start=1)]
    if row is not None:
        lines = [f"- [ ] Row {{issue: {row}}}\n", *(f"  {line}" for line in lines)]
        nodes = [hp.node("Row", *nodes, issue=row)]
    return hp.source("".join(lines).encode("utf-8"), *nodes)


ONE, TWO = wbs("Issue-1"), wbs("Issue-1", "Issue-2")
BETA = {("beta", "Issue-1"): seen_slot(3600, 600)}  # a complete site: 1 h and 600 tokens
COMPLETE = {
    ("alpha", "Issue-1"): seen_slot(3600, 100),
    ("alpha", "Issue-2"): seen_slot(1800, 300, events=(event(FIRST_DAY, "mr_merged"),), host="h2"),
    # Last worked the day before the window: its 3 h and 2000 tokens are in no sum. Issue-4 has no object.
    ("alpha", "Issue-3"): seen_slot(10800, 2000, events=(event(DAY_BEFORE),)),
    ("beta", "Issue-1"): seen_slot(5400, 600),
    # Seen time with no placing row: `opened` and `log` say nothing of when the issue was worked.
    ("gamma", "Issue-1"): seen_slot(7200, 5000, events=(event(INSIDE, "opened"), event(INSIDE, "log"))),
}
# The strays: an hour and 1000 tokens each, worked inside the window, on an id only a row holds, on an
# id no node holds, and on a leaf of a site that is not built (the tests using them fail its render).
STRAYS = {
    ("alpha", "Issue-9"): seen_slot(3600, 1000, host="H3"),
    ("alpha", "Issue-77"): seen_slot(3600, 1000, host="h10"),
    ("delta", "Issue-1"): seen_slot(3600, 1000, host="local"),
}
# {name: (sites, slots)}
FIXTURES = {
    "complete": ({"alpha": wbs("Issue-1", "Issue-2", "Issue-3", "Issue-4"), "beta": ONE, "gamma": ONE}, COMPLETE),
    "partial": ({"alpha": TWO, "beta": ONE},
                {("alpha", "Issue-1"): seen_slot(3600, 200), ("alpha", "Issue-2"): unseen_slot(), **BETA}),
    "no_sessions": ({"alpha": TWO, "beta": ONE},
                    {("alpha", "Issue-1"): unseen_slot(), ("alpha", "Issue-2"): unseen_slot(), **BETA}),
    "no_objects": ({"alpha": TWO, "beta": ONE}, BETA),
    # Every object of alpha with `milestones: null`, one of them seen.
    "no_events": ({"alpha": TWO, "beta": ONE},
                  {("alpha", "Issue-1"): seen_slot(7200, 900, events=None), ("alpha", "Issue-2"): hp.EMPTY_SLOT,
                   **BETA}),
    "zero_time": ({"alpha": ONE, "beta": ONE},
                  {("alpha", "Issue-1"): seen_slot(0, 400), ("beta", "Issue-1"): seen_slot(0, 600)}),
    "zero_tokens": ({"alpha": ONE, "beta": ONE},
                    {("alpha", "Issue-1"): seen_slot(1800, 0), ("beta", "Issue-1"): seen_slot(5400, 0)}),
    "strays": ({"alpha": wbs("Issue-1", "Issue-2", "Issue-3", "Issue-4", row="Issue-9"), "beta": ONE, "gamma": ONE,
                "delta": ONE}, {**COMPLETE, **STRAYS}),
    "whole": ({"alpha": TWO}, {("alpha", "Issue-1"): seen_slot(3600, 400), ("alpha", "Issue-2"): seen_slot(1800, 600)}),
}


def with_slots(doc, slots):
    """hp.with_actuals(doc, slots), each project first given devagent's `issues` list: an entry per
    issue of its nodes, then one per id `slots` names that no node holds (an issue with records and
    no WBS line)."""
    for project in doc["projects"]:
        held = [node["issue"] for node in project["nodes"] if node["issue"] is not None]
        named = [issue for name, issue in slots if name == project["project"]]
        project["issues"] = [{"issue": issue} for issue in dict.fromkeys(held + named)]
    return hp.with_actuals(doc, slots)


def built(folder, sites, slots, edit=None, **raw):
    """The build of a write_site_tree installation of `sites` in the new `folder`, its document
    given `slots` (None: left as written, without actuals) and then `edit`'s change. `raw` is
    write_site_tree's: config keys as raw TOML literals."""
    path = write_site_tree(folder, sites, **raw)

    def add_actuals(doc):
        doc = with_slots(doc, slots)
        return doc if edit is None else edit(doc)

    if slots is not None:
        hp.rewrite_document(folder, add_actuals)
    return build_all(load_config(path))


def summarize(folder, sites, slots, weeks=4, edit=None):
    """effort_summary, as of DAY over `weeks`, of built(folder, sites, slots, edit)."""
    return actuals.effort_summary(built(folder, sites, slots, edit), DAY, weeks)


def summary_of(tmp_path, name, weeks=4):
    """summarize over the fixture `name`, in the new folder of that name under `tmp_path`."""
    return summarize(tmp_path / name, *FIXTURES[name], weeks=weeks)


def not_rendered(monkeypatch, *names):
    """Fail the render of the sites `names` in the builds that follow: each is read, leaves and
    all, and is not built."""
    from gantry.views import worksite

    render_model = worksite.render_model

    def failing(m, **kw):
        if m["site"] in names:
            raise ValueError("forced")
        return render_model(m, **kw)

    monkeypatch.setattr(worksite, "render_model", failing)


def per_site(summary, field):
    """`field` of each built site's SiteEffort, in config order."""
    return [getattr(site, field) for site in summary.sites.values()]


def figures(site):
    """(issue, seen, operator hours, agent hours, tokens) of each window issue of a SiteEffort."""
    return [(i.issue, i.seen, i.operator_hours, i.agent_hours, i.tokens) for i in site.issues]


def shown(summary):
    return (summary.effort_shown, summary.effort_reason, summary.token_shown, summary.token_reason)


def test_sums_and_shares(tmp_path):
    got = summary_of(tmp_path, "complete")
    assert list(got.sites) == ["alpha", "beta", "gamma"]
    assert per_site(got, "state") == ["complete", "complete", "no_work"]
    # alpha: 1 h and 0.5 h on its two window issues. gamma's 2 h has no placing row, so it is in no share.
    assert per_site(got, "operator_hours") == pytest.approx([1.5, 1.5, 0])
    assert per_site(got, "effort_share") == pytest.approx([50, 50, 0])
    assert per_site(got, "tokens") == [400, 600, 0]
    assert per_site(got, "token_share") == pytest.approx([40, 60, 0])
    assert per_site(got, "unseen") == [0, 0, 0]
    alpha, beta, gamma = got.sites.values()
    # The window issues in line order, each with its first leaf's key; the window's first day is in it.
    assert figures(alpha) == [("Issue-1", True, 1.0, 2.0, 100), ("Issue-2", True, 0.5, 1.0, 300)]
    assert [i.key for i in alpha.issues] == ["Issue-1", "Issue-2"]
    assert figures(beta) == [("Issue-1", True, 1.5, 3.0, 600)] and gamma.issues == ()
    assert shown(got) == (True, None, True, None)
    assert got.complete is True and got.incomplete_sites == 0
    assert got.no_data is None and got.window_weeks == 4
    # The window is the caller's: over 5 weeks alpha's third issue, 3 h and 2000 tokens, is in it.
    wider = summary_of(tmp_path / "wider", "complete", weeks=5)
    assert wider.window_weeks == 5 and [i.issue for i in wider.sites["alpha"].issues] == [
        "Issue-1", "Issue-2", "Issue-3"]
    assert per_site(wider, "operator_hours") == pytest.approx([4.5, 1.5, 0])
    assert per_site(wider, "effort_share") == pytest.approx([75, 25, 0])
    assert per_site(wider, "tokens") == [2400, 600, 0]
    assert per_site(wider, "token_share") == pytest.approx([80, 20, 0])


def test_strays_are_in_no_total(tmp_path, monkeypatch):
    base = summary_of(tmp_path, "complete")
    not_rendered(monkeypatch, "delta")
    got = summary_of(tmp_path, "strays")
    # The strays were read (their hosts are covered) and delta is not built: nothing of them is in a sum.
    assert {"H3", "h10", "local"} <= set(got.coverage.hosts)
    assert list(got.sites) == ["alpha", "beta", "gamma"]
    assert per_site(got, "operator_hours") == pytest.approx([1.5, 1.5, 0])
    assert per_site(got, "tokens") == [400, 600, 0]
    assert per_site(got, "effort_share") == pytest.approx([50, 50, 0])
    assert per_site(got, "token_share") == pytest.approx([40, 60, 0])
    assert got.sites == base.sites and got.complete is True


def test_issue_on_two_leaves_counts_once(tmp_path):
    sites = {"alpha": wbs("Issue-1", "Issue-1", "Issue-2"), "beta": ONE}
    got = summarize(tmp_path, sites, {("alpha", "Issue-1"): seen_slot(3600, 400), **BETA})
    alpha = got.sites["alpha"]
    assert figures(alpha) == [("Issue-1", True, 1.0, 2.0, 400)] and alpha.issues[0].key == "Issue-1"
    assert (alpha.state, alpha.operator_hours, alpha.tokens) == ("complete", 1.0, 400)
    assert per_site(got, "effort_share") == pytest.approx([50, 50])
    assert per_site(got, "token_share") == pytest.approx([40, 60])


def test_no_sessions_site(tmp_path):
    got = summary_of(tmp_path, "no_sessions")
    alpha, beta = got.sites.values()
    assert (alpha.state, alpha.unseen) == ("no_sessions", 2)
    # Unknown, never zero: no share and no sum, and each issue is listed without figures.
    assert (alpha.effort_share, alpha.token_share, alpha.operator_hours, alpha.tokens) == (None, None, None, None)
    assert figures(alpha) == [("Issue-1", False, None, None, None), ("Issue-2", False, None, None, None)]
    assert (beta.state, beta.unseen) == ("complete", 0)
    assert (beta.effort_share, beta.token_share) == pytest.approx((100, 100))
    assert shown(got) == (True, None, True, None)
    assert got.complete is False and got.incomplete_sites == 1


def test_partial_site(tmp_path):
    got = summary_of(tmp_path, "partial")
    alpha, beta = got.sites.values()
    assert (alpha.state, alpha.unseen) == ("partial", 1)
    assert figures(alpha) == [("Issue-1", True, 1.0, 2.0, 200), ("Issue-2", False, None, None, None)]
    # Its shares are over its seen time only: 1 h of 2 h, 200 of 800 tokens.
    assert (alpha.operator_hours, alpha.tokens) == (1.0, 200)
    assert per_site(got, "effort_share") == pytest.approx([50, 50])
    assert per_site(got, "token_share") == pytest.approx([25, 75])
    assert beta.state == "complete"
    assert got.complete is False and got.incomplete_sites == 1


def test_site_without_objects(tmp_path):
    got = summary_of(tmp_path, "no_objects")
    alpha, beta = got.sites.values()
    assert (alpha.state, alpha.unseen, alpha.issues) == ("no_actuals", 0, ())
    assert (alpha.effort_share, alpha.token_share, alpha.operator_hours, alpha.tokens) == (None, None, None, None)
    assert (beta.state, beta.effort_share, beta.token_share) == ("complete", pytest.approx(100), pytest.approx(100))
    assert got.complete is False and got.incomplete_sites == 1


def test_site_without_event_history(tmp_path):
    got = summary_of(tmp_path, "no_events")
    alpha, beta = got.sites.values()
    # D14: alpha's first issue is seen (2 h, 900 tokens), and its events were not read.
    assert (alpha.state, alpha.unseen, alpha.issues) == ("no_events", 0, ())
    assert (alpha.effort_share, alpha.token_share, alpha.operator_hours, alpha.tokens) == (None, None, None, None)
    # Its time is in no total: beta's 1 h and 600 tokens are the whole of each.
    assert (beta.state, beta.operator_hours, beta.tokens) == ("complete", 1.0, 600)
    assert (beta.effort_share, beta.token_share) == pytest.approx((100, 100))
    assert got.complete is False and got.incomplete_sites == 1
    # One object with `milestones: null` among dated ones gives the same.
    slots = {**FIXTURES["no_events"][1], ("alpha", "Issue-1"): seen_slot(7200, 900)}
    mixed = summarize(tmp_path / "mixed", FIXTURES["no_events"][0], slots)
    assert mixed.sites == got.sites
    assert mixed.complete is False and mixed.incomplete_sites == 1


def test_every_state_is_reached(tmp_path):
    reached = set()
    for name in FIXTURES:
        reached.update(per_site(summary_of(tmp_path, name), "state"))
    assert reached == {"no_actuals", "no_events", "no_sessions", "partial", "no_work", "complete"}
    assert reached == set(actuals.STATES)


def test_zero_operator_time(tmp_path):
    got = summary_of(tmp_path, "zero_time")
    # Seen, with no operator time: a zero is a value, and no share can be taken of a total of 0.
    assert per_site(got, "state") == ["complete", "complete"]
    assert per_site(got, "operator_hours") == [0, 0]
    assert (got.effort_shown, got.effort_reason) == (False, NO_TIME)
    assert per_site(got, "effort_share") == [None, None]
    # The token share is still shown.
    assert (got.token_shown, got.token_reason) == (True, None)
    assert per_site(got, "token_share") == pytest.approx([40, 60])
    assert got.complete is False and got.incomplete_sites == 0
    # The texts name the window: over 1 week no issue was worked, so neither total has anything.
    week = summary_of(tmp_path / "week", "zero_time", weeks=1)
    assert per_site(week, "state") == ["no_work", "no_work"]
    assert shown(week) == (False, "no data: no operator time recorded in the last 1 weeks",
                           False, "no data: no tokens recorded in the last 1 weeks")
    assert per_site(week, "effort_share") == per_site(week, "token_share") == [None, None]


def test_zero_tokens(tmp_path):
    got = summary_of(tmp_path, "zero_tokens")
    assert per_site(got, "tokens") == [0, 0]
    assert (got.token_shown, got.token_reason) == (False, NO_TOKENS)
    assert per_site(got, "token_share") == [None, None]
    # The effort share is still shown: 0.5 h and 1.5 h.
    assert (got.effort_shown, got.effort_reason) == (True, None)
    assert per_site(got, "effort_share") == pytest.approx([25, 75])
    assert got.complete is True and got.incomplete_sites == 0


def test_whole_and_none(tmp_path, monkeypatch):
    got = summary_of(tmp_path, "whole")
    (alpha,) = got.sites.values()
    assert (alpha.state, alpha.operator_hours, alpha.tokens) == ("complete", 1.5, 1000)
    assert (alpha.effort_share, alpha.token_share) == pytest.approx((100, 100))
    assert got.complete is True
    # No built site: the document's slots are seen, and no total has anything in it.
    not_rendered(monkeypatch, "alpha")
    none = summary_of(tmp_path / "none", "whole")
    assert none.sites == {} and none.no_data is None
    assert shown(none) == (False, NO_TIME, False, NO_TOKENS)
    assert none.complete is False and none.incomplete_sites == 0


def test_coverage_hosts(tmp_path, monkeypatch):
    base = summary_of(tmp_path, "complete")
    assert base.coverage.hosts == ("h1", "h2")
    assert base.coverage.generated_at == datetime(2026, 1, 12, 9, 0, tzinfo=timezone.utc)
    # Sorted by code point, each host once, with the hosts seen only on a stray.
    not_rendered(monkeypatch, "delta")
    assert summary_of(tmp_path, "strays").coverage.hosts == ("H3", "h1", "h10", "h2", "local")


def test_seen_needs_time_and_tokens(tmp_path):
    sites = {"alpha": wbs("Issue-1", "Issue-2", "Issue-3"), "beta": ONE}
    slots = {
        ("alpha", "Issue-1"): seen_slot(3600, 400),
        # A session with `time` null, and one with `tokens` null: neither is seen (D2).
        ("alpha", "Issue-2"): hp.slot(sessions=session("h7"), time=None, tokens=900, events=WORK),
        ("alpha", "Issue-3"): hp.slot(sessions=session("h8"), time=(7200, 7200), tokens=None, events=WORK),
        **BETA,
    }
    got = summarize(tmp_path, sites, slots)
    alpha = got.sites["alpha"]
    assert (alpha.state, alpha.unseen) == ("partial", 2)
    # Neither the 900 tokens nor the 2 h is in a sum, or shown as the issue's.
    assert (alpha.operator_hours, alpha.tokens) == (1.0, 400)
    assert figures(alpha) == [("Issue-1", True, 1.0, 2.0, 400), ("Issue-2", False, None, None, None),
                              ("Issue-3", False, None, None, None)]
    assert per_site(got, "effort_share") == pytest.approx([50, 50])
    assert per_site(got, "token_share") == pytest.approx([40, 60])
    # A session is covered whether or not its slot is seen.
    assert got.coverage.hosts == ("h1", "h7", "h8")


def test_no_data_shows_no_share(tmp_path):
    # A document written without actuals: the page-level reason is each share's reason.
    got = summarize(tmp_path / "plain", {"alpha": TWO}, None)
    assert got.no_data == NO_ACTUALS and shown(got) == (False, NO_ACTUALS, False, NO_ACTUALS)
    assert per_site(got, "state") == ["no_actuals"]
    assert per_site(got, "effort_share") == per_site(got, "token_share") == [None]
    assert got.complete is False and got.coverage == actuals.Coverage((), None)
    # devagent reported its file unavailable beside seen slots: its reason wins, and no share is shown.
    stale = hp.ACTUALS_STALE.format(path="devagent-home/actuals.json")
    got = summarize(tmp_path / "stale", *FIXTURES["whole"], edit=lambda doc: hp.unavailable(doc, stale))
    assert got.no_data == "no data: actuals stale"
    assert shown(got) == (False, "no data: actuals stale", False, "no data: actuals stale")
    assert per_site(got, "effort_share") == per_site(got, "token_share") == [None]
    assert got.complete is False


# --- attention per finished issue (AC4) -------------------------------------------------------
# Every fixture is read as of 2026-01-20 unless a test says otherwise: the six months are 2025-08
# to 2026-01.

IN_DECEMBER = event("2025-12-09T10:00:00Z", "closed")
# The rows of empty months, as month_rows gives them: August to November, and all six.
EMPTY_TO_NOVEMBER = [("2025-08", None, 0), ("2025-09", None, 0), ("2025-10", None, 0), ("2025-11", None, 0)]
ALL_EMPTY = [*EMPTY_TO_NOVEMBER, ("2025-12", None, 0), ("2026-01", None, 0)]


def leaves(*pairs, row=None):
    """A site of leaves, one per (glyph, issue) of `pairs` in line order (an id may repeat; None
    is a leaf with no id), top-level or all under one row of the (glyph, issue) `row`: its WBS.md
    text and devagent's reading of it."""

    def line(glyph, issue, text):
        return f"- [{glyph}] {text}" + ("" if issue is None else f" {{issue: {issue}}}") + "\n"

    def node(glyph, issue, text, *children):
        return hp.node(text, *children, glyph=glyph, **({} if issue is None else {"issue": issue}))

    lines = [line(glyph, issue, f"Task {n}") for n, (glyph, issue) in enumerate(pairs, start=1)]
    nodes = [node(glyph, issue, f"Task {n}") for n, (glyph, issue) in enumerate(pairs, start=1)]
    if row is not None:
        lines = [line(*row, "Row"), *(f"  {text}" for text in lines)]
        nodes = [node(*row, "Row", *nodes)]
    return hp.source("".join(lines).encode("utf-8"), *nodes)


def done(*issues):
    """A site of done leaves (`[x]`), one per id of `issues` in line order."""
    return leaves(*(("x", issue) for issue in issues))


def spent(operator_s, *events):
    """A seen issue's slot: `operator_s` of operator time (beside twice that of agent time) and
    the event rows `events`."""
    return seen_slot(operator_s, 100, events=events)


def attention(folder, sites, slots, as_of=DAY):
    """attention_per_finished_issue, as of `as_of`, of built(folder, sites, slots)."""
    return actuals.attention_per_finished_issue(built(folder, sites, slots), as_of)


def month_rows(site):
    """(`yyyy-mm`, hours, count) of each month row of a SiteAttention, in its order."""
    return [(f"{row.year}-{row.month:02d}", row.hours, row.count) for row in site.months]


def counts(site):
    return (site.finished_unseen, site.finished_undated)


def test_month_value(tmp_path):
    sites = {"alpha": done("Issue-1", "Issue-2", "Issue-3"), "beta": done("Issue-1", "Issue-2", "Issue-3")}
    slots = {
        # 1 h and 2 h, closed on the first and the last day of December.
        ("alpha", "Issue-1"): spent(3600, event("2025-12-01T00:00:00Z", "closed")),
        ("alpha", "Issue-2"): spent(7200, event("2025-12-31 23:59", "closed")),
        # Half an hour, closed the day before December: November's, alone.
        ("alpha", "Issue-3"): spent(1800, event("2025-11-30T23:59:59Z", "closed")),
        # The same ids on another site are that site's issues: 1 h, 1 h and 2 h closed in January.
        ("beta", "Issue-1"): spent(3600, event("2026-01-02", "closed")),
        ("beta", "Issue-2"): spent(3600, event("2026-01-05", "closed")),
        ("beta", "Issue-3"): spent(7200, event("2026-01-20", "closed")),
    }
    got = attention(tmp_path, sites, slots)
    assert list(got) == ["alpha", "beta"]
    alpha, beta = got.values()
    # The operator's hours over the count: 1.5, not the 3 of the agent's time beside them.
    assert month_rows(alpha) == [("2025-08", None, 0), ("2025-09", None, 0), ("2025-10", None, 0),
                                 ("2025-11", 0.5, 1), ("2025-12", 1.5, 2), ("2026-01", None, 0)]
    assert counts(alpha) == (0, 0)
    # Unrounded: 4 h over three issues.
    assert month_rows(beta) == [*EMPTY_TO_NOVEMBER, ("2025-12", None, 0), ("2026-01", pytest.approx(1.3333333333), 3)]
    assert counts(beta) == (0, 0)


def test_dated_by_close_merge_and_last_close(tmp_path):
    sites = {"alpha": done("Issue-1", "Issue-2", "Issue-3", "Issue-4")}
    slots = {
        # A `closed` row dates the issue, whatever a later `mr_merged` says: 1 h in October.
        ("alpha", "Issue-1"): spent(3600, event("2025-10-05T12:00:00Z", "closed"),
                                    event("2025-11-08T09:00:00Z", "mr_merged")),
        # Only `mr_merged` rows: the latest one. 2 h in November.
        ("alpha", "Issue-2"): spent(7200, event("2025-11-08T09:00:00Z", "mr_merged"),
                                    event("2025-09-02T09:00:00Z", "mr_merged")),
        # Closed, reopened and closed again, and once more after the as-of date: 3 h in December.
        ("alpha", "Issue-3"): spent(10800, event("2025-09-02", "closed"), event("2025-09-04", "reopened"),
                                    event("2025-12-09", "closed"), event("2026-01-12", "reopened"),
                                    event("2026-01-25", "closed")),
        # Its one close is after the as-of date, so its merge dates it: half an hour in January.
        ("alpha", "Issue-4"): spent(1800, event("2026-01-10 08:00", "mr_merged"),
                                    event("2026-01-21T00:00:00Z", "closed")),
    }
    result = built(tmp_path, sites, slots)
    (alpha,) = actuals.attention_per_finished_issue(result, DAY).values()
    assert month_rows(alpha) == [("2025-08", None, 0), ("2025-09", None, 0), ("2025-10", 1.0, 1),
                                 ("2025-11", 2.0, 1), ("2025-12", 3.0, 1), ("2026-01", 0.5, 1)]
    assert counts(alpha) == (0, 0)
    # Read as of the month's last day, the later closes count: the third issue's 3 h moves to January.
    (later,) = actuals.attention_per_finished_issue(result, date(2026, 1, 31)).values()
    assert month_rows(later) == [("2025-08", None, 0), ("2025-09", None, 0), ("2025-10", 1.0, 1),
                                 ("2025-11", 2.0, 1), ("2025-12", None, 0), ("2026-01", 1.75, 2)]
    assert counts(later) == (0, 0)


def test_side_counts_never_overlap(tmp_path):
    sites = {"alpha": done(*(f"Issue-{n}" for n in range(1, 11)))}  # ten finished issues
    slots = {
        # Not seen, 5: event rows and no session; no object (Issue-2); no session and neither finish
        # row; the empty form of an object; a session and 2 h with no tokens (D2).
        ("alpha", "Issue-1"): unseen_slot(events=(IN_DECEMBER,)),
        ("alpha", "Issue-3"): unseen_slot(),
        ("alpha", "Issue-4"): hp.EMPTY_SLOT,
        ("alpha", "Issue-5"): hp.slot(sessions=session("h7"), time=(7200, 7200), tokens=None, events=(IN_DECEMBER,)),
        # Seen with no finish date, 3: neither row; `milestones: null`; a close after the as-of date.
        ("alpha", "Issue-6"): spent(3600, event(INSIDE)),
        ("alpha", "Issue-7"): seen_slot(3600, 100, events=None),
        ("alpha", "Issue-8"): spent(3600, event("2026-01-21", "closed")),
        # Seen and dated, 2: in December, and on the last day before the six months.
        ("alpha", "Issue-9"): spent(5400, IN_DECEMBER),
        ("alpha", "Issue-10"): spent(9000, event("2025-07-31T23:59:59Z", "closed")),
    }
    (alpha,) = attention(tmp_path, sites, slots).values()
    assert counts(alpha) == (5, 3)
    # December holds the one seen issue dated in it: no unseen issue's close, or time, is in the row.
    assert month_rows(alpha) == [*EMPTY_TO_NOVEMBER, ("2025-12", 1.5, 1), ("2026-01", None, 0)]
    # Each of the ten is in one place: the two counts, a row, or (the one seen issue that finished
    # before the six months) nowhere.
    assert alpha.finished_unseen + alpha.finished_undated + sum(row.count for row in alpha.months) + 1 == 10
    # In a document written without actuals no issue has an object: each is unseen, once.
    (bare,) = attention(tmp_path / "bare", {"alpha": done("Issue-1", "Issue-2")}, None).values()
    assert counts(bare) == (2, 0) and month_rows(bare) == ALL_EMPTY


def test_skipped_leaf_is_nowhere(tmp_path):
    sites = {
        "alpha": leaves(("-", "Issue-1"), ("-", "Issue-2"), ("-", "Issue-3"), ("-", None), ("x", "Issue-4")),
        # Leaves that are not finished, one per glyph: an issue closed on the tracker with its leaf still open.
        "beta": leaves((" ", "Issue-1"), ("~", "Issue-2"), ("!", "Issue-3"), ("?", "Issue-4"), ("P", "Issue-5")),
    }
    slots = {
        # Skipped, each with what would place a finished issue: a dated close, no object (Issue-2),
        # no finish row; and a skipped leaf with no id.
        ("alpha", "Issue-1"): spent(7200, IN_DECEMBER),
        ("alpha", "Issue-3"): spent(7200, event(INSIDE)),
        ("alpha", "Issue-4"): spent(3600, IN_DECEMBER),
        ("beta", "Issue-1"): spent(7200, IN_DECEMBER),
        ("beta", "Issue-2"): spent(7200, event(INSIDE)),
        ("beta", "Issue-3"): unseen_slot(events=(IN_DECEMBER,)),
        ("beta", "Issue-4"): spent(7200, IN_DECEMBER),
    }
    alpha, beta = attention(tmp_path, sites, slots).values()
    # December is the done leaf's hour alone: the skipped leaf's 2 h is not averaged in.
    assert month_rows(alpha) == [*EMPTY_TO_NOVEMBER, ("2025-12", 1.0, 1), ("2026-01", None, 0)]
    assert counts(alpha) == (0, 0)
    assert month_rows(beta) == ALL_EMPTY
    assert counts(beta) == (0, 0)


def test_finished_issue_counts_once_per_site(tmp_path):
    sites = {
        # Issue-1 on two done leaves; Issue-2 open on its first leaf and done on a later one; Issue-3
        # done on its first leaf and in progress on a later one; two done leaves with no id.
        "alpha": leaves(("x", "Issue-1"), ("x", "Issue-1"), (" ", "Issue-2"), ("x", "Issue-2"), ("x", "Issue-3"),
                        ("~", "Issue-3"), ("x", None), ("x", None)),
        # A done row holding an id, over one done leaf.
        "beta": leaves(("x", "Issue-1"), row=("x", "Issue-9")),
    }
    slots = {
        ("alpha", "Issue-1"): spent(3600, IN_DECEMBER),
        ("alpha", "Issue-2"): spent(7200, IN_DECEMBER),
        ("alpha", "Issue-3"): spent(10800, IN_DECEMBER),
        ("beta", "Issue-1"): spent(3600, IN_DECEMBER),
        ("beta", "Issue-9"): spent(18000, IN_DECEMBER),
    }
    alpha, beta = attention(tmp_path, sites, slots).values()
    # An issue is its first leaf (D6): the first counts once, the second is not finished, the third
    # is. 1 h and 3 h over two issues.
    assert month_rows(alpha) == [*EMPTY_TO_NOVEMBER, ("2025-12", 2.0, 2), ("2026-01", None, 0)]
    # A finished leaf with no id has no issue to have actuals: each is finished without them.
    assert counts(alpha) == (2, 0)
    # A row's id is not a leaf's: its 5 h is in no row and it is in no count.
    assert month_rows(beta) == [*EMPTY_TO_NOVEMBER, ("2025-12", 1.0, 1), ("2026-01", None, 0)]
    assert counts(beta) == (0, 0)


def test_six_rows(tmp_path, monkeypatch):
    sites = {"alpha": done("Issue-1", "Issue-2"), "beta": wbs("Issue-1"), "delta": done("Issue-1")}
    slots = {
        # Closed on the first day of the six months, and on the as-of day.
        ("alpha", "Issue-1"): spent(3600, event("2025-08-01T00:00:00Z", "closed")),
        ("alpha", "Issue-2"): spent(7200, event("2026-01-20T23:59:59Z", "closed")),
        ("delta", "Issue-1"): spent(3600, IN_DECEMBER),
    }
    not_rendered(monkeypatch, "delta")
    result = built(tmp_path, sites, slots)
    got = actuals.attention_per_finished_issue(result, DAY)
    # The built sites, in config order: delta was read and is not built.
    assert list(got) == ["alpha", "beta"]
    row = actuals.MonthRow
    # Oldest first, the as-of month last and partial; an empty month has count 0 and no hours.
    assert got["alpha"] == actuals.SiteAttention(
        (row(2025, 8, False, 1.0, 1), row(2025, 9, False, None, 0), row(2025, 10, False, None, 0),
         row(2025, 11, False, None, 0), row(2025, 12, False, None, 0), row(2026, 1, True, 2.0, 1)), 0, 0)
    # A site with no finished issue has the same six months, each empty.
    assert got["beta"] == actuals.SiteAttention(
        (row(2025, 8, False, None, 0), row(2025, 9, False, None, 0), row(2025, 10, False, None, 0),
         row(2025, 11, False, None, 0), row(2025, 12, False, None, 0), row(2026, 1, True, None, 0)), 0, 0)
    # The months follow the as-of date. As of a month's last day that month is still the partial
    # one; January's close is now in the first row and August's is before the six months.
    june = actuals.attention_per_finished_issue(result, date(2026, 6, 30))["alpha"]
    assert june == actuals.SiteAttention(
        (row(2026, 1, False, 2.0, 1), row(2026, 2, False, None, 0), row(2026, 3, False, None, 0),
         row(2026, 4, False, None, 0), row(2026, 5, False, None, 0), row(2026, 6, True, None, 0)), 0, 0)
    # A year's last month, and a count of months that is not six.
    december = actuals.attention_per_finished_issue(result, date(2026, 12, 1))["alpha"]
    assert [(r.year, r.month, r.partial) for r in december.months] == [
        (2026, 7, False), (2026, 8, False), (2026, 9, False), (2026, 10, False), (2026, 11, False), (2026, 12, True)]
    assert [r.count for r in december.months] == [0, 0, 0, 0, 0, 0]
    three = actuals.attention_per_finished_issue(result, DAY, months=3)["alpha"]
    assert three == actuals.SiteAttention(
        (row(2025, 11, False, None, 0), row(2025, 12, False, None, 0), row(2026, 1, True, 2.0, 1)), 0, 0)


# --- the strategic page, the index and the count line (AC2 to AC5, AC7, AC8, AC10, AC12) ------
# Every page is built and written as of 2026-01-20, over 4 weeks unless a test says otherwise.

ACTUALS_SOURCE = "the portfolio JSON's actuals"
GAP_SOURCE = "the portfolio JSON's actuals and the portfolio file, allocation from 2026-01-01"
# The ten figure kinds of the effort and attention figures.
KINDS = ("effort", "token", "effort-gap", "issue-actuals", "attention", "actuals-unseen", "finished-unseen",
         "finished-undated", "coverage", "shares-incomplete")


def written(folder, sites, slots, shares=None, weeks=None, edit=None, **raw):
    """The pages write_all writes for built(folder, sites, slots, edit), as of DAY: (strategic.html's
    text, the BuildResult). With `shares` the installation has a portfolio file, test_strategic's
    allocation(shares, weeks): one allocation from 2026-01-01. `raw` is write_site_tree's."""
    from test_strategic import allocation

    if shares is not None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "portfolio.md").write_bytes(allocation(shares, weeks).encode("utf-8"))
        raw = {"portfolio_file": '"portfolio.md"', **raw}
    result, _, error = write_all(built(folder, sites, slots, edit, as_of="2026-01-20", **raw))
    assert error is None and result.strategic_error is None
    return (folder / "out" / "strategic.html").read_bytes().decode("utf-8"), result


def page_of(tmp_path, name, shares=None, weeks=None, edit=None):
    """written() over the fixture `name`, in the new folder of that name under `tmp_path`."""
    return written(tmp_path / name, *FIXTURES[name], shares=shares, weeks=weeks, edit=edit)


def effort_of(data):
    """{site: its panel's `effort`} of a strategic page's embedded data, in panel order."""
    return {panel["site"]: panel["effort"] for panel in data["panels"]}


NO_MONTHS = [{"month": month, "partial": month == "2026-01", "hours": None, "count": 0}
             for month in ("2025-08", "2025-09", "2025-10", "2025-11", "2025-12", "2026-01")]
NOTHING_FINISHED = {"months": NO_MONTHS, "finished_unseen": 0, "finished_undated": 0}
# A panel's `effort` on a page with no actuals to show: no state, no value and no count.
NOT_SHOWN = {"state": None, "effort_share": None, "token_share": None, "effort_gap": None, "unseen": 0,
             "issues": [], "attention": None}


def issue_entry(issue, tokens=None, agent_hours=None, operator_hours=None):
    """A window issue in the data block: seen when it has figures."""
    return {"issue": issue, "key": issue, "seen": tokens is not None, "tokens": tokens,
            "agent_hours": agent_hours, "operator_hours": operator_hours}


def test_data_block_holds_effort(tmp_path, monkeypatch):
    # Complete, on the effort basis: alpha 1.5 h of 3 h against an intended 70, beta against 20, gamma 0 against 10.
    not_rendered(monkeypatch, "delta")
    text, _ = written(tmp_path / "complete", {**FIXTURES["complete"][0], "delta": ONE}, COMPLETE,
                      shares="alpha = 70, beta = 20, gamma = 10")
    data = page_data(text)
    assert data["actuals"] == {
        "state": "read", "no_data": None, "hosts": ["h1", "h2"], "generated_at": "2026-01-12T09:00:00Z",
        "window_weeks": 4, "complete": True, "incomplete_sites": 0, "gap_basis": "effort", "gap_basis_reason": None}
    effort = effort_of(data)
    assert list(effort) == ["alpha", "beta", "gamma", "delta"]
    assert effort["alpha"] == {
        "state": "complete", "effort_share": pytest.approx(50), "token_share": pytest.approx(40),
        "effort_gap": pytest.approx(20), "unseen": 0,
        "issues": [issue_entry("Issue-1", 100, 2.0, 1.0), issue_entry("Issue-2", 300, 1.0, 0.5)],
        "attention": NOTHING_FINISHED}
    assert effort["beta"] == {
        "state": "complete", "effort_share": pytest.approx(50), "token_share": pytest.approx(60),
        "effort_gap": pytest.approx(30), "unseen": 0, "issues": [issue_entry("Issue-1", 600, 3.0, 1.5)],
        "attention": NOTHING_FINISHED}
    assert effort["gamma"] == {"state": "no_work", "effort_share": 0, "token_share": 0, "effort_gap": pytest.approx(10),
                               "unseen": 0, "issues": [], "attention": NOTHING_FINISHED}
    # A site that is not built has no effort.
    assert effort["delta"] is None

    # Partial, with no portfolio file: no gap, the unseen issue listed without figures, the backlog basis.
    data = page_data(page_of(tmp_path, "partial")[0])
    assert data["actuals"] == {
        "state": "read", "no_data": None, "hosts": ["h1"], "generated_at": "2026-01-12T09:00:00Z",
        "window_weeks": 4, "complete": False, "incomplete_sites": 1, "gap_basis": "backlog",
        "gap_basis_reason": "effort share incomplete (1 site partial)"}
    assert effort_of(data) == {
        "alpha": {"state": "partial", "effort_share": pytest.approx(50), "token_share": pytest.approx(25),
                  "effort_gap": None, "unseen": 1,
                  "issues": [issue_entry("Issue-1", 200, 2.0, 1.0), issue_entry("Issue-2")],
                  "attention": NOTHING_FINISHED},
        "beta": {"state": "complete", "effort_share": pytest.approx(50), "token_share": pytest.approx(75),
                 "effort_gap": None, "unseen": 0, "issues": [issue_entry("Issue-1", 600, 2.0, 1.0)],
                 "attention": NOTHING_FINISHED}}

    # A site whose event history was not read: its state, and nothing else of it (D14).
    effort = effort_of(page_data(page_of(tmp_path, "no_events")[0]))
    assert effort["alpha"] == {"state": "no_events", "effort_share": None, "token_share": None, "effort_gap": None,
                               "unseen": 0, "issues": [], "attention": None}
    assert (effort["beta"]["state"], effort["beta"]["attention"]) == ("complete", NOTHING_FINISHED)
    # A site with no sessions lists its window issues, each without figures.
    alpha = effort_of(page_data(page_of(tmp_path, "no_sessions")[0]))["alpha"]
    assert alpha == {"state": "no_sessions", "effort_share": None, "token_share": None, "effort_gap": None,
                     "unseen": 2, "issues": [issue_entry("Issue-1"), issue_entry("Issue-2")],
                     "attention": NOTHING_FINISHED}

    # No actuals to show: the page's reason, and no state or count of a site, though the summary has them.
    stale = hp.ACTUALS_STALE.format(path="devagent-home/actuals.json")
    text, result = page_of(tmp_path, "whole", shares="alpha = 100", edit=lambda doc: hp.unavailable(doc, stale))
    summary = actuals.effort_summary(result, DAY, 4)
    assert per_site(summary, "state") == ["complete"] and len(summary.sites["alpha"].issues) == 2
    data = page_data(text)
    assert data["actuals"] == {
        "state": "no_data", "no_data": "no data: actuals stale", "hosts": ["h1"],
        "generated_at": "2026-01-12T09:00:00Z", "window_weeks": 4, "complete": False, "incomplete_sites": 0,
        "gap_basis": "backlog", "gap_basis_reason": "effort share not shown (actuals stale)"}
    assert effort_of(data) == {"alpha": NOT_SHOWN}
    # A document written without actuals covers no host and names no time.
    data = page_data(written(tmp_path / "plain", {"alpha": TWO}, None)[0])
    assert (data["actuals"]["no_data"], data["actuals"]["hosts"], data["actuals"]["generated_at"]) == (
        NO_ACTUALS, [], None)
    assert effort_of(data) == {"alpha": NOT_SHOWN}
