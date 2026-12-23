"""Which documented STUCK files a full build opens, and whose values it then uses (#284).

docs/devagent-formats.md "Documented STUCK markers in a build" states the rules. The document and the file
disagree on step, reason and time wherever both exist, or a test would not show which one was read.
"""

import os
from datetime import datetime, timezone

import pytest

import helpers_portfolio as hp
from gantry import devagent_records as dr
from gantry.build import build_all
from gantry.config import load_config
from helpers_config import DOCUMENT_TIME_NS, copy_samples, write_site_tree
from test_question_markers import SECTIONS, kind_text, question_text

DOCUMENT = {"step": "5 improve", "reason": "from the document", "since": "2026-01-11 08:00"}
FROM_DOCUMENT = (5, "improve", "from the document", datetime(2026, 1, 11, 8, 0))
FROM_FILE = (2, "draft", "Two berths fit the plan.", datetime(2026, 1, 12, 9, 30, tzinfo=timezone.utc))
PLAIN = "Step:        3 implement\nReason:      from the file\nLast good:   (none)\nCreated:     2026-01-12 09:00\n"


def install(tmp_path, text, *, version="1.5", offset=-60, checklist="- [ ]  2. draft\n", **kind):
    """The config of a one-site installation whose document describes the STUCK of alpha's Issue-2; `text` is
    that file's, or None for a folder with no STUCK, and `kind` the document's `kind` key, if any."""
    config = write_site_tree(tmp_path, {"alpha": hp.fixture_source("page")})

    def describe(doc):
        doc["schema_version"] = version
        hp.named_project(doc, "alpha").setdefault("issues", []).append(
            hp.facts({"issue": "Issue-2", "nodes": ["n2"]}, {**DOCUMENT, **kind}, "open", "2 draft", 2))
        return doc

    hp.rewrite_document(tmp_path, describe)
    folder = tmp_path / "0" / "Issue-2"
    folder.mkdir()
    (folder / "checklist.md").write_bytes(checklist.encode("utf-8"))
    if text is not None:
        (folder / "STUCK").write_bytes(text.encode("utf-8"))
        when = DOCUMENT_TIME_NS + offset * 10**9
        os.utime(folder / "STUCK", ns=(when, when))
    return config


def stuck_reads(monkeypatch, before=None):
    """The STUCK paths the records reader opens from here on; `before(path)` runs ahead of each read."""
    opened, real = [], dr.read_bytes_confined

    def spy(roots, path, **kwargs):
        if os.path.basename(path) == dr.STUCK_FILE:
            opened.append(os.path.basename(os.path.dirname(path)))
            if before is not None:
                before(path)
        return real(roots, path, **kwargs)

    monkeypatch.setattr(dr, "read_bytes_confined", spy)
    return opened


def stuck_record(config):
    return build_all(load_config(config)).records["alpha"].issues["Issue-2"].stuck


def shown(marker):
    return marker.step, marker.step_name, marker.reason, marker.created


@pytest.mark.parametrize(("version", "kind"), [("1.5", {"kind": "question"}), ("1.3", {}), ("1.5", {"kind": None})],
                         ids=["question", "older_schema", "null_kind"])
def test_documented_question_is_opened(tmp_path, version, kind):
    record = stuck_record(install(tmp_path, question_text(), version=version, **kind))
    assert record.status == dr.PRESENT and type(record.value) is dr.QuestionMarker
    assert [option.id for option in record.value.options] == ["north", "south"]
    assert record.value.question == SECTIONS["Question"]
    assert shown(record.value) == FROM_FILE


@pytest.mark.parametrize("kind", ["stuck", "watchdog"])
def test_documented_other_kinds_are_not_opened(tmp_path, monkeypatch, kind):
    config = install(tmp_path, question_text(), kind=kind)
    opened = stuck_reads(monkeypatch)
    assert stuck_record(config) == dr.Record(dr.LISTED, None, None)
    assert opened == []


@pytest.mark.parametrize(("text", "kind", "body"), [
    (PLAIN, None, None),
    (kind_text(body="Forty minutes of silence."), "watchdog", "Forty minutes of silence."),
], ids=["plain", "watchdog"])
def test_opened_for_its_kind_keeps_the_document(tmp_path, monkeypatch, text, kind, body):
    config = install(tmp_path, text, version="1.3")
    opened = stuck_reads(monkeypatch)
    record = stuck_record(config)
    assert opened == ["Issue-2"]
    assert record.status == dr.PRESENT and shown(record.value) == FROM_DOCUMENT
    assert record.value.problems == () and dr.stuck_kind(record.value) == kind
    assert getattr(record.value, "body", None) == body


def test_document_says_question_file_does_not(tmp_path):
    record = stuck_record(install(tmp_path, PLAIN, kind="question"))
    assert type(record.value) is dr.StuckMarker
    assert shown(record.value) == (3, "implement", "from the file", datetime(2026, 1, 12, 9, 0))


@pytest.mark.parametrize("kind", [{"kind": "question"}, {}], ids=["question", "no_kind"])
def test_question_file_cannot_be_read(tmp_path, monkeypatch, kind):
    config = install(tmp_path, question_text(), **kind)

    def refuse(path):
        raise PermissionError(13, "Permission denied", path)

    stuck_reads(monkeypatch, before=refuse)
    record = stuck_record(config)
    assert (record.status, record.value) == (dr.LISTED, None)
    assert record.reason.startswith("STUCK cannot be read: ") and str(tmp_path) not in record.reason


def test_question_changed_after_the_document(tmp_path):
    record = stuck_record(install(tmp_path, question_text(), offset=1, kind="stuck"))
    assert type(record.value) is dr.QuestionMarker and shown(record.value) == FROM_FILE
    assert len(record.value.options) == 2


@pytest.mark.parametrize("gone", ["before_the_listing", "after_the_listing"])
def test_documented_question_file_gone(tmp_path, monkeypatch, gone):
    config = install(tmp_path, None if gone == "before_the_listing" else question_text(), kind="question")
    if gone == "after_the_listing":
        stuck_reads(monkeypatch, before=os.unlink)
    assert stuck_record(config) == dr.Record(dr.ABSENT, None, None)


def test_sample_site_has_a_held_question(tmp_path):
    copy = copy_samples(tmp_path)
    result = build_all(load_config(copy / "gantry.sample.toml"), samples=copy)
    questions = {(name, issue): records.stuck.value for name, site in result.records.items()
                 for issue, records in site.issues.items() if isinstance(records.stuck.value, dr.QuestionMarker)}
    assert list(questions) == [("quarry", "Issue-9")]
    question = questions[("quarry", "Issue-9")]
    assert [(option.id, option.recommended) for option in question.options] == [("wait", True), ("trucks", False)]
    assert (question.number, question.answered, question.problems) == ("01", False, ())
    assert result.records["quarry"].issues["Issue-9"].checklist.value.parked is True
    (fire,) = [f for f in result.fires.fires if (f.site, f.issue) == ("quarry", "Issue-9")]
    assert fire.kinds == ("stuck",) and fire.age is not None
    assert fire.why == ("question 01: step 4 scope: The calibration weights are on loan to another site.",)
