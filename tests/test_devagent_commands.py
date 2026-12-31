"""gantry.devagent_commands (#361): the one place that builds the commands Gantry shows.

docs/devagent-formats.md "The commands Gantry shows" lists the forms. tests/test_command_contract.py runs them
against devagent itself.
"""

import re

import pytest

from gantry import devagent_commands as dc
from gantry.devagent_records import read_log
from helpers_docs import markdown_text, section
from test_samples import ROOT, md_tables

GANTRY = ROOT / "gantry"
DOC = ROOT / "docs" / "devagent-formats.md"

# A good value for each part of each form. test_every_form_is_in_the_hostile_test holds it to FORMS.
GOOD = {
    "answer": {"project": "harbor", "issue": "Issue-13", "number": "01", "option": "north-2"},
    "finish": {"project": "harbor", "issue": "Issue-13", "number": "01"},
    "mergemr": {"project": "harbor", "issue": "Issue-13"},
    "where": {"project": "harbor"},
    "clear": {},
    "next": {"project": "harbor"},
    "open": {"project": "harbor", "issue": "Issue-13"},
    "pull_origin": {"project": "harbor", "issue": "Issue-13"},
    "pull_fork": {"project": "harbor", "issue": "Issue-Fork-13"},
    "resume": {"project": "harbor", "issue": "Issue-13"},
}
HOSTILE = {
    "space": " ", "semicolon": ";", "pipe": "|", "ampersand": "&", "substitution": "$(", "backtick": "`",
    "line_feed": "\n", "carriage_return": "\r", "line_separator": "\u2028", "quote": "'", "double_quote": '"',
    "nul": "\0", "escape": "\x1b", "right_to_left_mark": "\u200f", "right_to_left_override": "\u202e",
    "arabic_digit": "\u0661", "fullwidth_digit": "\uff11", "cyrillic_letter": "\u0456", "long_s": "\u017f",
}
EVERY_PART = [(form, field) for form, parts in GOOD.items() for field in parts]


def refused(form, field, value):
    """The part that `form` refuses when `field` is `value` and every other part is good."""
    got, part = dc.command(form, **{**GOOD[form], field: value})
    assert got is None and part == dc.FORMS[form].parts[field].name
    return part


@pytest.mark.parametrize(("form", "expected"), [
    ("answer", "/devagent:answer harbor Issue-13 01 north-2"),
    ("finish", "/devagent:answer harbor Issue-13 01 --finish"),
    ("mergemr", "/devagent:mergemr harbor Issue-13"),
    ("where", "/devagent:where harbor"),
    ("clear", "/clear"),
    ("next", "/devagent:next harbor --auto"),
    ("open", "DEVAGENT_ACTIVE_PROJECT=harbor DEVAGENT_ACTIVE_ISSUE=Issue-13 claude"),
    ("pull_origin", "/devagent:pull harbor 13 --origin"),
    ("pull_fork", "/devagent:pull harbor 13 --fork"),
    ("resume", "/devagent:resume harbor Issue-13"),
])
@pytest.mark.verifies("gantry:FR-10")
def test_each_form(form, expected):
    assert dc.command(form, **GOOD[form]) == (expected, None)


@pytest.mark.parametrize("hostile", HOSTILE.values(), ids=HOSTILE)
@pytest.mark.parametrize(("form", "field"), EVERY_PART)
@pytest.mark.verifies("gantry:FR-10")
def test_a_hostile_part_gives_no_command(form, field, hostile):
    good = GOOD[form][field]
    for at in (0, len(good) // 2, len(good)):
        value = good[:at] + hostile + good[at:]
        assert value not in dc.NO_COMMAND_WHY.format(part=refused(form, field, value))


@pytest.mark.parametrize(("form", "field"), EVERY_PART)
def test_a_part_that_reads_as_an_option_or_is_missing_gives_no_command(form, field):
    value = "-" + GOOD[form][field]
    assert value not in dc.NO_COMMAND_WHY.format(part=refused(form, field, value))
    refused(form, field, "")
    refused(form, field, None)


def test_every_form_is_in_the_hostile_test():
    """A form that is added without a row in GOOD, or a part without a value there, fails here."""
    assert {name: set(parts) for name, parts in GOOD.items()} == {
        name: set(form.parts) for name, form in dc.FORMS.items()}


def test_the_first_refused_part_is_named():
    assert dc.command("answer", project="", issue="", number="", option="") == (None, "site name")
    assert dc.command("answer", project="harbor", issue="Issue-13", number="", option="") == (None, "question number")


@pytest.mark.parametrize("parts", [{}, {"project": "harbor"}, {**GOOD["finish"], "option": "north"}],
                         ids=["none", "missing", "unknown"])
def test_a_wrong_keyword_is_the_callers_bug(parts):
    with pytest.raises(TypeError):
        dc.command("finish", **parts)


def test_only_this_module_builds_commands():
    """Three other modules name a devagent command: two in a fixed message, and one in a pattern it reads."""
    found = {}
    for path in sorted(GANTRY.rglob("*")):
        if path.suffix in (".py", ".html", ".js") and path.name != "devagent_commands.py":
            lines = [line for line in path.read_text(encoding="utf-8").splitlines()
                     if "/devagent:" in line or "DEVAGENT_ACTIVE_" in line]
            if lines:
                found[path.relative_to(GANTRY).as_posix()] = lines
    assert set(found) == {"actuals.py", "devagent_records.py", "portfolio_json.py"}
    for lines in found.values():
        assert not [line for line in lines if re.search(r"/devagent:[a-z]* *([{%]|[\"'] *[+%])", line)]


# --- pull, and the issue's name ---------------------------------------------------------------------------


def test_pull_takes_origin_and_fork_ids_only():
    assert dc.pull("harbor", "Issue-13") == ("/devagent:pull harbor 13 --origin", None)
    assert dc.pull("harbor", "Issue-Fork-13") == ("/devagent:pull harbor 13 --fork", None)
    for other in ("Issue-", "Issue-5a", "Issue-Fork-", "Issue-Fork-5a", "Task-5", "issue-5", "Issue-5-Fork", "5",
                  "Issue-1234567890", None):
        assert dc.pull("harbor", other) == (None, "issue name"), other
    assert dc.pull("har bor", "Issue-13") == (None, "site name")
    assert dc.command("pull_origin", project="harbor", issue="Issue-Fork-13") == (None, "issue name")
    assert dc.command("pull_fork", project="harbor", issue="Issue-13") == (None, "issue name")


def test_an_issue_name_starts_with_a_letter():
    for form in ("answer", "finish", "mergemr", "open", "resume"):
        for name in ("12", "12-foo", "_a", "I" * 65, "Issue-5.1"):
            refused(form, "issue", name)
        for name in ("Issue-12", "I" * 64, "a"):
            got, part = dc.command(form, **{**GOOD[form], "issue": name})
            assert part is None and name in got


def test_the_bounds_of_a_name_and_a_number():
    parts = {"project": "dock_2.x", "issue": "Issue-13"}
    for number in ("01", "1234"):
        assert dc.command("finish", **parts, number=number) == (
            f"/devagent:answer dock_2.x Issue-13 {number} --finish", None)
    for number in ("1", "12345"):
        assert dc.command("finish", **parts, number=number) == (None, "question number")


# --- the pull request's number ----------------------------------------------------------------------------

PULL = "https://github.com/harbor/crane/pull/224"
MERGE = "https://gitlab.example.org/harbor/crane/-/merge_requests/17"


def log_of(*messages):
    lines = "".join(f"- 2026-01-12 09:3{i}  {message}\n" for i, message in enumerate(messages))
    return read_log("# Crane\n\n## Log\n\n" + lines)


@pytest.mark.parametrize(("messages", "number"), [
    ([f"ship: MR {PULL}"], "224"),
    ([f"ship: MR {MERGE}"], "17"),
    ([f"ship: MR {PULL} — after the tide"], "224"),
    ([f"ship: MR {MERGE} — see {PULL}"], "17"),
    ([f"ship: MR {PULL}", "mergemr: merged", "cleanup: done"], "224"),
    ([f"ship: MR {MERGE}", f"ship: MR {PULL}"], "224"),
    (["ship: auto-skipped: no commits ahead of the baseline"], None),
    (["ship: pushed by hand"], None),
    (["ship: MR local:feat/13-crane"], None),
    ([f"ship: MR {PULL}/files"], None),
    ([f"ship: MR {PULL}#x"], None),
    ([f"ship: reviewed again, per operator ruling Round 2; PR {PULL}"], None),
    ([f"ship: MR {PULL}", "ship: pushed by hand"], None),
    ([f"ship: MR {PULL},{MERGE}"], None),
    (["ship: MR http://127.0.0.1:8443/crane/pull/5"], "5"),
    ([f"redmr: MR {PULL}"], None),
    ([], None),
], ids=["pull_request", "merge_request", "with_a_note", "address_in_the_note", "later_steps", "last_one_counts",
        "auto_skipped", "no_address", "local", "files_page", "fragment", "written_by_hand", "hidden_by_a_later_line",
        "two_addresses_joined", "a_port",
        "another_step", "no_ship_line"])
@pytest.mark.verifies("gantry:EI-4")
def test_ship_number(messages, number):
    assert dc.ship_number(log_of(*messages)) == number


def test_ship_number_passes_over_a_line_of_another_form():
    log = read_log(f"## Log\n\n- 2026-01-12 09:30  ship: MR {PULL}\nby hand, no time: {MERGE}\n")
    assert log[-1].step is None and dc.ship_number(log) == "224"


# --- the doc ----------------------------------------------------------------------------------------------


def test_docs_list_the_forms():
    (table,) = md_tables(section(markdown_text(DOC), "## The commands Gantry shows"))
    drawn = [form.template.format_map({"project": "<project>", "number": "<NN>", "option": "<option-id>",
                                       "issue": "<number>" if name.startswith("pull") else "<issue>"})
             for name, form in dc.FORMS.items()]
    assert [row[0] for row in table.rows] == [f"`{form}`" for form in drawn]
    for _, _, release in table.rows:
        assert re.search(r"\b[0-9]+\.[0-9]+\.[0-9]+\b|Claude Code's", release), release
    patterns = {part.pattern.pattern for form in dc.FORMS.values() for part in form.parts.values()}
    patterns.add(dc.SHIP_RE.pattern)
    assert len(patterns) == 7
    text = markdown_text(DOC)
    for pattern in patterns:
        assert f"`{pattern}`" in text, pattern
