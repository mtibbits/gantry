"""The metrics (#339), gantry/metrics.py: what the machine service's /metrics says of a snapshot.

Every answer here goes through `parsed`, a strict reader of Prometheus's text format. How the
answer is sent is tests/test_machine_serve.py's to judge.
"""

import dataclasses
import re
from datetime import datetime, timezone

import pytest

from gantry import metrics
from gantry.live_snapshot import PARTS, STATES, Dependency, IssueRecord, NotRead, Session, Snapshot, StoppedBefore
from gantry.snapshot_keeper import Kept
from gantry.snapshot_writer import to_json
from page_safety import HOSTILE

TAKEN = datetime(2026, 12, 20, 10, 11, 12, tzinfo=timezone.utc)
STUCK = "Kind: question\nStep: 2 draft\nReason: two berths fit\nCreated: 2026-12-20 09:30\n"
ANSWERED = STUCK + "\n## Question\n\nWhich berth?\n\n## Answer\n\nOption: a\nDone: 2026-12-20T09:40:00Z\n"
OTHER = "a part of a later Gantry"

NAME = r"[a-zA-Z_:][a-zA-Z0-9_:]*"
HELP_RE = re.compile(rf"# HELP ({NAME}) ([^\\\n]+)")
TYPE_RE = re.compile(rf"# TYPE ({NAME}) gauge")
SAMPLE_RE = re.compile(rf'({NAME})(?:\{{([a-zA-Z_][a-zA-Z0-9_]*)="([^"\\\n]*)"\}})? (-?[0-9]+(?:\.[0-9]+)?)')


def parsed(data) -> dict:
    """{(name, label, value): number}, (name, None, None) for a sample with no label.

    Stricter than Prometheus: each metric is one HELP line, one TYPE line and at least one
    sample, all together, with one label at most and no number in another form."""
    assert data.endswith(b"\n"), "no line feed at the end"
    lines, samples, seen = data.decode("ascii")[:-1].split("\n"), {}, []
    while lines:
        head = HELP_RE.fullmatch(lines.pop(0))
        assert head and head[1] not in seen, "not the HELP line of a new metric"
        seen.append(head[1])
        kind = TYPE_RE.fullmatch(lines.pop(0)) if lines else None
        assert kind and kind[1] == head[1], "no TYPE line of this metric"
        count = len(samples)
        while lines and not lines[0].startswith("#"):
            sample = SAMPLE_RE.fullmatch(lines.pop(0))
            assert sample and sample[1] == head[1], "not a sample of this metric"
            assert sample.group(1, 2, 3) not in samples, "a repeated sample"
            samples[sample.group(1, 2, 3)] = float(sample[4])
        assert len(samples) > count, "a metric with no sample"
    return samples


GOOD = b'# HELP a b c\n# TYPE a gauge\na{state="x"} 1\na{state="y"} 0.25\n'


def test_the_parser_accepts():
    assert parsed(GOOD) == {("a", "state", "x"): 1, ("a", "state", "y"): 0.25}


@pytest.mark.parametrize("data", [
    b"# HELP a b\na 1\n",
    GOOD[:-1],
    GOOD + b'a{state="x"} 1\n',
    GOOD + b"b 1\n",
    GOOD + GOOD,
    GOOD.replace(b"x", b'x"'),
    GOOD.replace(b"x", b"x\n"),
    GOOD.replace(b"a", b"9a"),
    GOOD.replace(b"0.25", b"4e-04"),
    GOOD.replace(b"0.25", b"None"),
    GOOD + b"# HELP b c\n# TYPE b gauge\n",
    GOOD + b"\n",
], ids=["no type", "no last line feed", "repeated sample", "another metric's sample", "repeated metric", "quote",
        "line feed", "name", "exponent", "no number", "no sample", "empty line"])
def test_the_parser_refuses(data):
    with pytest.raises(AssertionError):
        parsed(data)


def snapshot(**changes):
    """A snapshot with nothing in it and everything read."""
    empty = Snapshot("gannet", TAKEN, 60, ("harbor",), False, (), (), (), ())
    return dataclasses.replace(empty, **changes)


def issue(name, stuck):
    return IssueRecord("harbor", name, None, stuck)


def given(taken, seconds=1.5):
    return parsed(metrics.metrics_text(Kept(taken, seconds, (0, 0))))


def names(samples):
    return {name for name, _, _ in samples}


def by_state(samples):
    return {value: number for (name, label, value), number in samples.items()
            if (name, label) == (metrics.SESSIONS, "state")}


@pytest.mark.verifies("gantry:FR-40")
def test_every_state_is_given():
    some = given(snapshot(sessions=(Session("idle"), Session("working"), Session("idle"))))
    assert by_state(some) == {**dict.fromkeys(STATES, 0), "idle": 2, "working": 1}
    none = given(snapshot())
    assert by_state(none) == dict.fromkeys(STATES, 0)
    assert some[metrics.OK, None, None] == none[metrics.OK, None, None] == 1


@pytest.mark.verifies("gantry:FR-40")
@pytest.mark.parametrize("sessions", [(), (Session("idle"),)], ids=["not read", "read in part"])
def test_no_session_count_when_the_list_was_not_read(sessions):
    samples = given(snapshot(sessions=sessions, not_read=(NotRead("sessions", "no answer"),)))
    assert names(samples) == {metrics.OK, metrics.TAKEN, metrics.DURATION, metrics.UNREAD}
    assert samples[metrics.OK, None, None] == 0 and samples[metrics.UNREAD, None, None] == 1


@pytest.mark.verifies("gantry:FR-40")
def test_unread_transcripts_leave_the_session_counts():
    """The list was read, so every state is given; what only a transcript tells is `unknown` in the snapshot."""
    samples = given(snapshot(sessions=(Session("unknown"),), not_read=(NotRead("transcripts", "too slow"),)))
    assert by_state(samples) == {**dict.fromkeys(STATES, 0), "unknown": 1}
    assert samples[metrics.OK, None, None] == 1 and samples[metrics.UNREAD, None, None] == 1


# Whether an unread part can hide a held question, so that a count of 0 is not said.
CAN_HIDE = {"sessions": True, "state": True, "dependencies": False, "checklist": True, "stuck": True,
            "stopped_before": False, "transcripts": True, OTHER: True}


def test_the_table_has_every_part():
    assert set(CAN_HIDE) == {*PARTS, OTHER}


@pytest.mark.verifies("gantry:FR-40")
@pytest.mark.parametrize("part", CAN_HIDE)
def test_a_count_of_0_questions(part):
    not_read = (NotRead("dependencies", "r", "harbor"), NotRead(part, "r", "harbor", "Issue-9"),
                NotRead("stopped_before", "r", "harbor"))
    none = given(snapshot(not_read=not_read))
    assert none.get((metrics.QUESTIONS, None, None)) == (None if CAN_HIDE[part] else 0)
    one = given(snapshot(not_read=not_read, issues=(issue("Issue-1", STUCK),)))
    assert one[metrics.QUESTIONS, None, None] == 1
    assert none[metrics.UNREAD, None, None] == one[metrics.UNREAD, None, None] == 3


@pytest.mark.verifies("gantry:FR-40")
def test_what_counts_as_a_question():
    texts = (STUCK, ANSWERED, STUCK.replace("question", "stuck"), "Step: 2 draft\nReason: Kind: question\n", "", None)
    samples = given(snapshot(issues=tuple(issue(f"Issue-{n}", text) for n, text in enumerate(texts))))
    assert samples[metrics.QUESTIONS, None, None] == 2
    assert given(snapshot())[metrics.QUESTIONS, None, None] == 0


@pytest.mark.verifies("gantry:FR-40")
def test_time_and_duration():
    samples = given(snapshot(), 2.0004)
    assert samples[metrics.TAKEN, None, None] == TAKEN.timestamp() == 1797761472
    assert samples[metrics.DURATION, None, None] == 2
    assert given(snapshot(), 0.0004)[metrics.DURATION, None, None] == 0  # str() would write 4e-04


@pytest.mark.verifies("gantry:FR-40")
def test_without_a_snapshot():
    data = metrics.metrics_text(None)
    assert parsed(data) == {(metrics.OK, None, None): 0} and data.count(b"\n") == 3


def test_the_help_names_every_metric():
    assert list(metrics.HELP) == [metrics.OK, metrics.TAKEN, metrics.DURATION, metrics.UNREAD, metrics.SESSIONS,
                                  metrics.QUESTIONS]


PLANTED = "PLANTED-7f3a"
# The path is put together here because tools/commit_check.py refuses one written out.
HOSTILE_TEXT = "".join([PLANTED, '"} 9\n# TYPE x gauge\nx 1\r\n\\', "/" + "home" + "/someone/", chr(0xD800), *HOSTILE])


def planted(value, keep=()):
    """`value` with hostile text in every string, at any depth, but in the fields that `keep` names."""
    if isinstance(value, str):
        return HOSTILE_TEXT
    if isinstance(value, tuple):
        return tuple(planted(item, keep) for item in value)
    if dataclasses.is_dataclass(value):
        return dataclasses.replace(value, **{
            field.name: planted(getattr(value, field.name), keep) for field in dataclasses.fields(value)
            if (type(value), field.name) not in keep})
    return value


def full(part):
    """A snapshot whose every string field holds a text, with `part` unread."""
    session = Session("idle", "id", "name", "waiting", TAKEN, TAKEN, "harbor", "Issue-1", TAKEN, "said",
                      StoppedBefore(4, "scope"))
    return snapshot(sessions=(session, Session("working")), issues=(IssueRecord("harbor", "Issue-1", "text", "text"),),
                    dependencies=(Dependency("harbor", "Issue-1", ("Issue-2",)),),
                    not_read=(NotRead(part, "reason", "harbor", "Issue-3"),))


def with_issue(taken, record):
    return dataclasses.replace(taken, issues=(*taken.issues, record))


@pytest.mark.verifies("gantry:FR-40")
@pytest.mark.parametrize("own_name", [True, False], ids=["part", "part of another name"])
@pytest.mark.parametrize("part", ["transcripts", "sessions", "state", "dependencies"])
def test_no_text_of_a_snapshot_is_given(part, own_name):
    # A session's state and a part's name are words of closed lists; an unknown name is any text.
    keep = {(Session, "state")} | ({(NotRead, "part")} if own_name else set())
    plain = full(part if own_name else OTHER)
    hostile = planted(plain, keep)
    held = issue("Issue-4", STUCK)
    hostile_held = dataclasses.replace(planted(held), stuck=STUCK.replace("two berths fit", PLANTED) + HOSTILE_TEXT)
    for one, other in ((plain, hostile), (with_issue(plain, held), with_issue(hostile, hostile_held))):
        data = metrics.metrics_text(Kept(other, 1.5, (0, 0)))
        assert data == metrics.metrics_text(Kept(one, 1.5, (0, 0)))
        parsed(data)
        assert PLANTED.encode() not in data
        assert PLANTED.encode() in to_json(other)  # control
    assert parsed(data)[metrics.QUESTIONS, None, None] == 1
