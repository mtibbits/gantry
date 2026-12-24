"""read_issue_texts (#320): an issue's checklist.md and STUCK as text, for prefer_records to compare."""

import os

import pytest

from gantry import devagent_records as dr
from gantry import snapshot_writer
from gantry.live_snapshot import RECORD_PARTS
from helpers_config import roots_around
from helpers_links import symlink

CHECKLIST = "## Revision 1\n\n- [x]  0. pull\n- [~]  2. draft\n\n## Log\n- 2026-01-19 09:00  pull: done\n"
STUCK = "Step:        2 draft\nReason:      no crane\nLast good:   0 pull\nCreated:     2026-01-19T09:30:00+00:00\n"
FILES = {"checklist": "checklist.md", "stuck": "STUCK"}

pytestmark = pytest.mark.verifies("gantry:EI-12")


@pytest.fixture
def folder(tmp_path):
    """The folder of harbor's Issue-6, with both files and a plan."""
    made = tmp_path / "plans" / "Issue-6"
    made.mkdir(parents=True)
    write(made, "checklist.md", CHECKLIST)
    write(made, "STUCK", STUCK)
    write(made, "imPlan.md", "# a plan\n")
    return made


def write(folder, name, text):
    (folder / name).write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))


def texts(folder):
    return dr.read_issue_texts(roots_around(folder.parent), folder.parent, folder.name, site="harbor")


def spy_on_reads(monkeypatch, before=lambda name: None):
    """The names of the files opened from now on, in order; `before` runs ahead of each reading."""
    opened, real = [], dr.read_bytes_confined

    def spy(roots, path, **kw):
        opened.append(os.path.basename(path))
        before(opened[-1])
        return real(roots, path, **kw)

    monkeypatch.setattr(dr, "read_bytes_confined", spy)
    return opened


def test_texts_are_what_the_files_hold(folder):
    odd = {"checklist": "\ufeff" + CHECKLIST.replace("\n", "\r\n"),
           "stuck": STUCK.replace("crane", "gr\u00fa \u5009") + "\r\n"}
    for part, text in odd.items():
        write(folder, FILES[part], text)
    got = texts(folder)
    assert got == dr.IssueTexts(odd["checklist"], odd["stuck"], {})
    records = dr.read_issue_records(roots_around(folder.parent), folder, site="harbor")
    assert dr.read_checklist(got.checklist) == records.checklist.value
    assert dr.read_stuck(got.stuck) == records.stuck.value


def test_the_texts_are_the_snapshot_writers(folder):
    # prefer_records compares the two, so the same bytes must give the same text (E19).
    write(folder, "checklist.md", "\ufeff" + CHECKLIST.replace("\n", "\r\n") + "gr\u00fa \u5009\r\n")
    pair = snapshot_writer._read_pair(roots_around(folder.parent), str(folder), "harbor")
    got = texts(folder)
    assert (got.checklist, got.stuck) == (pair["checklist.md"], pair["STUCK"])
    assert got.checklist.startswith("\ufeff## Revision 1\r\n")


@pytest.mark.parametrize("part", RECORD_PARTS)
def test_a_missing_file_is_none_and_no_reason(folder, part):
    (folder / FILES[part]).unlink()
    got = texts(folder)
    assert getattr(got, part) is None and got.not_read == {}
    other, = set(RECORD_PARTS) - {part}
    assert getattr(got, other) == {"checklist": CHECKLIST, "stuck": STUCK}[other]


def test_an_empty_file_is_a_file(folder):
    write(folder, "checklist.md", "")
    assert texts(folder).checklist == ""


def test_neither_file_is_none(folder):
    for name in FILES.values():
        (folder / name).unlink()
    assert texts(folder) is None


def test_a_folder_that_goes_is_none(folder, monkeypatch):
    gone = folder.with_name("Issue-7")
    assert texts(gone) is None
    # Each file goes between the listing and its reading.
    opened = spy_on_reads(monkeypatch, lambda name: (folder / name).unlink())
    assert texts(folder) is None
    assert sorted(opened) == ["STUCK", "checklist.md"]


@pytest.mark.parametrize("part", RECORD_PARTS)
@pytest.mark.parametrize("fault, reason", [
    ("link", dr.FILE_IS_LINK), ("folder", dr.FILE_NOT_FILE), ("bytes", dr.FILE_NOT_UTF8)])
def test_a_file_that_cannot_be_read_is_named(folder, part, fault, reason):
    path = folder / FILES[part]
    path.unlink()
    if fault == "link":
        symlink(folder / "imPlan.md", path)
    elif fault == "folder":
        path.mkdir()
    else:
        path.write_bytes(b"## Rev\xff\n")
    got = texts(folder)
    assert got.not_read == {part: reason.format(name=path.name, offset=6)}
    assert getattr(got, part) is None
    other, = set(RECORD_PARTS) - {part}
    assert getattr(got, other) == {"checklist": CHECKLIST, "stuck": STUCK}[other]


def test_a_folder_that_cannot_be_listed_names_both_parts(folder, monkeypatch):
    def refuse(*args, **kw):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(dr, "list_confined", refuse)
    got = texts(folder)
    assert (got.checklist, got.stuck) == (None, None)
    assert got.not_read == dict.fromkeys(RECORD_PARTS, "issue folder cannot be read: Permission denied")


def test_the_plan_is_not_opened(folder, monkeypatch):
    opened = spy_on_reads(monkeypatch)
    assert texts(folder).checklist == CHECKLIST
    assert sorted(opened) == ["STUCK", "checklist.md"]
