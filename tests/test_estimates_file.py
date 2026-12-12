"""The estimates file: found per site and read (#10)."""

import shutil
from dataclasses import fields
from datetime import date
from types import SimpleNamespace

import pytest

from gantry.config import SiteOverride
from gantry.estimates_file import READ_COLUMNS, EstimatesRow, find_estimates_file, read_estimates_file
from gantry.model import REPORT_KINDS
from gantry.roots import directory_roots
from gantry.sites import SiteEntry
from sample_roles import BUSY
from test_samples import ROOT, SAMPLES, decode_bytes, git, git_work_tree, needs_git
from helpers_config import open_strerror, roots_around

INPUTS = ROOT / "tests" / "fixtures" / "inputs"
NOT_UTF8 = INPUTS / "estimates-not-utf8.md"
ESTIMATES = INPUTS / "estimates.md"


def site_dir(tmp_path, *names, source=ESTIMATES):
    """A planning directory holding a copy of `source` under each name."""
    folder = tmp_path / "plan"
    folder.mkdir(exist_ok=True)
    for name in names:
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    return folder


def find(folder, estimates=None):
    config = SimpleNamespace(sites={} if estimates is None else {"alpha": SiteOverride(None, estimates)})
    return find_estimates_file(directory_roots([folder]), SiteEntry("alpha", folder, None), config)


def kinds(report):
    return [e.kind for e in report]


def read(path, name=None):
    return read_estimates_file(roots_around(path), path, "alpha", name or path.name)


# --- discovery ---------------------------------------------------------------


@pytest.mark.verifies("gantry:EI-3", "gantry:SR-6")
def test_later_dated_file_read_other_ignored(tmp_path):
    folder = site_dir(tmp_path, "estimates-2026-01-10.md", "estimates-2026-01-20-late.md")
    found = find(folder)
    assert (found.name, found.date) == ("estimates-2026-01-20-late.md", date(2026, 1, 20))
    assert found.path == folder / "estimates-2026-01-20-late.md"
    assert [(e.kind, e.message) for e in found.report] == [(
        "estimates_ignored",
        "estimates file 'estimates-2026-01-10.md' is ignored: 'estimates-2026-01-20-late.md' is later",
    )]


def test_same_date_last_name_read(tmp_path):
    folder = site_dir(tmp_path, "estimates-2026-01-10-b.md", "estimates-2026-01-10-a.md")
    found = find(folder)
    assert found.name == "estimates-2026-01-10-b.md"
    assert [e.message for e in found.report] == [
        "estimates file 'estimates-2026-01-10-a.md' is ignored: "
        "'estimates-2026-01-10-b.md' has the same date and sorts later",
    ]


def test_undated_listed_ignored(tmp_path):
    folder = site_dir(tmp_path, "estimates-latest.md", "estimates-2026-02-30.md", "estimates-2026-01-01.md")
    found = find(folder)
    assert found.name == "estimates-2026-01-01.md"
    assert [e.message for e in found.report] == [
        "estimates file 'estimates-2026-02-30.md' is ignored: its name's date 2026-02-30 is not a valid date",
        "estimates file 'estimates-latest.md' is ignored: its name has no date",
    ]


def test_only_undated_is_no_file(tmp_path):
    found = find(site_dir(tmp_path, "estimates-latest.md"))
    assert found.path is None
    assert kinds(found.report) == ["estimates_ignored", "no_estimates_file"]


def test_only_invalid_date_is_no_file(tmp_path):
    found = find(site_dir(tmp_path, "estimates-2026-02-30.md"))
    assert found.path is None
    assert kinds(found.report) == ["estimates_ignored", "no_estimates_file"]
    assert found.report[0].message.endswith("its name's date 2026-02-30 is not a valid date")


def test_names_compared_case_sensitively(tmp_path):
    found = find(site_dir(tmp_path, "Estimates-2026-01-01.md", "estimates-2026-01-01.MD"))
    assert found.path is None
    assert [e.message for e in found.report] == ["no estimates file"]


def test_top_level_only(tmp_path):
    folder = site_dir(tmp_path, "estimates-2026-01-10.md", "old/estimates-2026-09-09.md")
    (folder / "estimates-2026-12-12.md").mkdir()
    found = find(folder)
    assert found.name == "estimates-2026-01-10.md"
    assert found.report == ()


@pytest.mark.verifies("gantry:SR-6")
def test_no_file(tmp_path):
    found = find(site_dir(tmp_path))
    assert (found.path, found.name, found.date) == (None, None, None)
    assert [(e.kind, e.line, e.message) for e in found.report] == [("no_estimates_file", None, "no estimates file")]


def test_configured_overrides_discovery(tmp_path):
    folder = site_dir(tmp_path, "my-estimates.md", "estimates-2026-01-10.md")
    found = find(folder, folder / "my-estimates.md")
    assert (found.path, found.name, found.date) == (folder / "my-estimates.md", "my-estimates.md", None)
    assert found.report == ()


def test_configured_invalid_date_is_kept(tmp_path):
    # A configured file is read whatever its name; the bad date is carried (#108).
    folder = site_dir(tmp_path, "estimates-2026-02-30.md", "my-estimates.md")
    found = find(folder, folder / "estimates-2026-02-30.md")
    assert (found.path, found.name, found.date, found.bad_date, found.report) == (
        folder / "estimates-2026-02-30.md", "estimates-2026-02-30.md", None, "2026-02-30", ())
    assert find(folder, folder / "my-estimates.md").bad_date is None


def test_configured_dated_name_keeps_its_date(tmp_path):
    folder = site_dir(tmp_path, "estimates-2026-01-10.md")
    assert find(folder, folder / "estimates-2026-01-10.md").date == date(2026, 1, 10)


def test_false_turns_discovery_off(tmp_path):
    found = find(site_dir(tmp_path, "estimates-2026-01-10.md"), False)
    assert found.path is None
    assert [(e.kind, e.message) for e in found.report] == [
        ("no_estimates_file", "no estimates file: site.alpha.estimates is false"),
    ]


@pytest.mark.verifies("gantry:SR-6")
def test_configured_missing_is_unreadable_no_absolute_path(tmp_path):
    folder = site_dir(tmp_path, "estimates-2026-01-10.md")
    found = find(folder, folder / "gone.md")
    assert found.path is None
    assert [(e.kind, e.message) for e in found.report] == [
        ("estimates_unreadable", "site.alpha.estimates: the file does not exist"),
    ]
    for entry in found.report:
        assert str(tmp_path) not in entry.message
        assert str(tmp_path.anchor) not in entry.message


# --- reading -----------------------------------------------------------------


@pytest.mark.verifies("gantry:SR-6")
def test_not_utf8_is_unreadable(tmp_path):
    got = read(NOT_UTF8)
    at = NOT_UTF8.read_bytes().index(b"\xe9")
    assert got.rows == {}
    assert [(e.kind, e.message) for e in got.report] == [
        ("estimates_unreadable", f"estimates file 'estimates-not-utf8.md' is not valid UTF-8 at byte {at}"),
    ]


def test_discovered_directory_is_not_a_file(tmp_path):
    got = read(tmp_path, "estimates-2026-01-01.md")  # a directory
    assert got.rows == {}
    assert [e.kind for e in got.report] == ["estimates_unreadable"]
    assert got.report[0].message == "estimates file 'estimates-2026-01-01.md' cannot be read: not a file"


def test_configured_directory_is_not_a_file(tmp_path):
    # A configured site.<name>.estimates folder reads alike on every OS (#128, AC 3).
    folder = site_dir(tmp_path)
    (folder / "dir.md").mkdir()
    found = find(folder, folder / "dir.md")
    assert (found.path, found.key, found.report) == (folder / "dir.md", "site.alpha.estimates", ())
    got = read_estimates_file(directory_roots([folder]), found.path, "alpha", found.name, key=found.key)
    assert [(e.kind, e.message) for e in got.report] == [
        ("estimates_unreadable", "estimates file 'dir.md' cannot be read: not a file"),
    ]
    assert str(tmp_path) not in got.report[0].message


def test_configured_under_file_keeps_the_os_reason(tmp_path):
    # Q1 (a) changes only the {label} readers: estimates keeps the open's text (#128).
    folder = site_dir(tmp_path, "f.md")
    path = folder / "f.md" / "x.md"
    got = read_estimates_file(directory_roots([folder]), path, "alpha", "x.md", key="site.alpha.estimates")
    assert [(e.kind, e.message) for e in got.report] == [
        ("estimates_unreadable", f"estimates file 'x.md' cannot be read: {open_strerror(path)}"),
    ]


def test_row_joins_issue():
    rows = read(ESTIMATES).rows
    assert {"Issue-1", "Issue-2", "Issue-4", "Issue-13", "Issue-99"} <= set(rows)
    assert "#2" not in rows and "2" not in rows


@pytest.mark.verifies("gantry:EI-3")
def test_p_and_tier_columns_not_read():
    rows = read(ESTIMATES).rows
    assert (rows["Issue-20"].thinking, rows["Issue-20"].checking) == ("opus", "opus")
    assert (rows["Issue-22"].effort, rows["Issue-22"].flags) == ("S", "spike")
    assert rows["Issue-23"].flags is None
    for row in rows.values():
        assert not hasattr(row, "P") and not hasattr(row, "tier") and not hasattr(row, "priority")


def test_duplicate_row_reported_first_used():
    got = read(ESTIMATES)
    assert (got.rows["Issue-2"].effort, got.rows["Issue-2"].thinking) == ("M", "opus")
    dup = [e for e in got.report if e.kind == "estimates_row_duplicate"]
    lines = ESTIMATES.read_text(encoding="utf-8").split("\n")
    first, second = [i for i, line in enumerate(lines, 1) if line.startswith("| #2 |")]
    assert [e.message for e in dup] == [
        f"estimates file 'estimates.md' line {second}: a second row for #2; the row on line {first} is used",
    ]
    assert kinds(got.report) == ["estimates_row_duplicate"]


@pytest.mark.verifies("gantry:SR-6")
def test_missing_column_reported():
    # Its #2 row's hours cell, `abc`, is not read (#13), so the column is the only entry.
    path = INPUTS / "estimates-missing-column.md"
    got = read(path)
    assert kinds(got.report) == ["estimates_column_missing"]
    assert got.report[0].message == (
        "estimates file 'estimates-missing-column.md': a table has no 'checking' column (first on line 3)"
    )
    assert got.rows["Issue-2"].thinking == "opus"
    assert got.rows["Issue-4"].checking is None
    assert got.rows["Issue-5"].effort == "M"


def test_file_without_hours_column_raises_nothing(tmp_path):
    path = tmp_path / "e.md"
    path.write_bytes(b"| # | effort | thinking | checking | flags |\n| #3 | S | opus | | |\n")
    got = read(path)
    assert got.report == ()
    assert (got.rows["Issue-3"].effort, got.rows["Issue-3"].thinking) == ("S", "opus")


@pytest.mark.verifies("gantry:EI-3")
def test_hours_column_not_read(tmp_path):
    path = tmp_path / "e.md"
    path.write_bytes(b"| # | effort | hours | thinking | checking | flags |\n| #3 | S | abc | | | |\n")
    got = read(path)
    assert got.report == ()
    assert {f.name for f in fields(EstimatesRow)} == {"line", "effort", "thinking", "checking", "flags"}
    assert "hours" not in READ_COLUMNS


def test_cell_bad_kind_retired():
    assert "estimates_cell_bad" not in REPORT_KINDS
    assert "estimates_cell_bad" not in (ROOT / "docs" / "worksite-page.md").read_text(encoding="utf-8")
    holders = [p.name for p in (ROOT / "tests").glob("*.py")
               if "estimates_cell_bad" in p.read_text(encoding="utf-8") and p.name != "test_estimates_file.py"]
    assert holders == []


def test_bom_crlf_and_short_row(tmp_path):
    path = tmp_path / "e.md"
    path.write_bytes(b"\xef\xbb\xbf| # | effort | hours | thinking | checking | flags |\r\n| #3 | S | 1.5-2.5 |\r\n")
    got = read(path)
    row = got.rows["Issue-3"]
    assert (row.effort, row.thinking, row.line) == ("S", None, 2)
    assert got.report == ()


def test_bom_reads_as_without(tmp_path):
    # A leading byte-order mark is dropped, as before #128 (AC 4).
    table = b"| # | effort | hours | thinking | checking | flags |\n| #3 | S | 1.5-2.5 |\n"
    (tmp_path / "with.md").write_bytes(b"\xef\xbb\xbf" + table)
    (tmp_path / "without.md").write_bytes(table)
    with_bom, without = read(tmp_path / "with.md", "e.md"), read(tmp_path / "without.md", "e.md")
    assert (with_bom.rows, with_bom.report) == (without.rows, without.report)
    assert "Issue-3" in with_bom.rows


def test_header_ends_at_a_non_table_line(tmp_path):
    path = tmp_path / "e.md"
    path.write_bytes(b"| # | effort | hours | thinking | checking | flags |\n\n| #3 | S | 1 | | | |\n")
    assert read(path).rows == {}


@pytest.mark.parametrize("text", [
    "Notes only, no table.\n",
    "| id | effort | hours |\n|---|---|---|\n| #3 | S | 1 |\n",
    "",
    "  | # | effort | hours |\n  |---|---|---|\n  | #3 | S | 1 |\n",
    "> | # | effort | hours |\n> |---|---|---|\n> | #3 | S | 1 |\n",
], ids=["prose", "id-table", "empty", "indented", "quoted"])
@pytest.mark.verifies("gantry:SR-6")
def test_no_hash_table_reported(tmp_path, text):
    # A table starts only where a line's first column is `|`, so an indented or
    # quoted `#` table is no table to the reader (#108).
    path = tmp_path / "e.md"
    path.write_bytes(text.encode("utf-8"))
    got = read(path)
    assert got.rows == {}
    assert [(e.kind, e.line, e.message) for e in got.report] == [(
        "estimates_no_table", None,
        "estimates file 'e.md' has no line that starts a table whose first header cell is '#', "
        "so no rows were read",
    )]


def test_hash_header_without_rows_reads_clean(tmp_path):
    """A `#` table seen with zero rows is not "no table" (#108). A `#` table
    whose rows all have bad ids is a separate case, not tracked here
    (imPlan-potentialFutureEnhancements.md)."""
    path = tmp_path / "e.md"
    path.write_bytes(b"| # | effort | hours | thinking | checking | flags |\n")
    got = read(path)
    assert got.rows == {}
    assert got.report == ()


def test_tableless_winner_does_not_fall_back(tmp_path):
    # A later-dated file with no `#` table still wins discovery (#108).
    folder = site_dir(tmp_path, "estimates-2026-01-15.md")
    (folder / "estimates-2026-03-01-notes.md").write_bytes(b"Notes only.\n")
    found = find(folder)
    assert found.name == "estimates-2026-03-01-notes.md"
    assert kinds(found.report) == ["estimates_ignored"]
    assert found.report[0].message.endswith("'estimates-2026-03-01-notes.md' is later")
    got = read(found.path)
    assert got.rows == {}
    assert kinds(got.report) == ["estimates_no_table"]


def test_reads_harbor_sample_file():
    path = next((SAMPLES / BUSY).glob("estimates-*.md"))
    got = read(path)
    assert got.report == ()
    assert {"Issue-1", "Issue-12", "Issue-15"} <= set(got.rows)  # one row from each table
    assert (got.rows["Issue-15"].thinking, got.rows["Issue-15"].flags) == ("opus", "research spike")


def test_cell_keeps_line_separator(tmp_path):
    # U+2028 is a line break to str.splitlines(), not to the reader (U2).
    path = tmp_path / "e.md"
    text = "| # | effort | hours | thinking | checking | flags |\n| #3 | a\u2028b | 1 | x\u2029y | | |\n"
    path.write_bytes(text.encode("utf-8"))
    row = read(path).rows["Issue-3"]
    assert (row.effort, row.thinking) == ("a\u2028b", "x\u2029y")


def test_estimates_not_utf8_stays_invalid():
    data = NOT_UTF8.read_bytes()
    with pytest.raises(UnicodeDecodeError):
        data.decode("utf-8")


@needs_git
def test_estimates_not_utf8_is_not_text():
    if not git_work_tree(ROOT):
        pytest.skip("the gantry root is not a git work tree")
    result = git(ROOT, "check-attr", "text", "--", "tests/fixtures/inputs/estimates-not-utf8.md")
    assert result.returncode == 0, decode_bytes(result.stderr)
    assert decode_bytes(result.stdout).strip().endswith("text: unset")
