"""gantry/claude_transcripts.py (#280): a transcript found, read at its two ends, and understood.

Every transcript is made up (helpers_transcripts), under a made-up home folder.
"""

import ast
import os
import time
from dataclasses import replace
from datetime import timedelta

import pytest

from gantry import claude_transcripts as ct
from gantry.claude_transcripts import Ends, Facts, Job, Transcripts, claude_folder
from gantry.live_snapshot import StoppedBefore
from gantry.roots import OutsideRoots
from helpers_links import link_dir, symlink
from helpers_snapshot import made_up_home
from helpers_transcripts import (
    ANSWER,
    ASKS,
    BREAK,
    NEXT,
    NOW,
    ORDER,
    OTHER_SESSION,
    SESSION,
    STATES,
    agent_job,
    agent_resumed,
    api_error,
    at,
    bash,
    calls,
    dispatch,
    encoded,
    flat,
    in_repl,
    interrupted,
    job_restated,
    job_stopped,
    line,
    monitor_job,
    news,
    news_enqueued,
    news_queued,
    news_text,
    operator,
    operator_answers,
    operator_queued,
    operator_sdk,
    operator_shapes,
    phase_break,
    says,
    shell_job,
    skill,
    sparse,
    user,
    when,
    write,
)
from test_samples import ROOT, git_work_tree, ls_files

pytestmark = pytest.mark.verifies("gantry:EI-14")

MB = 1024 * 1024


@pytest.fixture
def made(tmp_path, monkeypatch):
    return made_up_home(tmp_path, monkeypatch)


def never():
    return False


def read(session_id=SESSION, late=never, environ=None):
    return Transcripts(dict(os.environ) if environ is None else environ).lines(session_id, late)


def ends(session_id=SESSION):
    found, fault = read(session_id)
    assert fault is None
    return found


def projects(made):
    return made.home / ".claude" / "projects"


# --- the two ends ---------------------------------------------------------------------------


def test_small_file_is_read_whole(made):
    made.transcript(SESSION, b"one", b"two", tail=b"three")
    assert ends() == Ends((), (b"one", b"two", b"three"))


def test_empty_file(made):
    made.transcript(SESSION)
    assert ends() == Ends((), ())


def filler(size):
    """Whole lines of `size` bytes together."""
    return (b"f" * 1023 + b"\n") * (size // 1024)


def test_only_the_two_ends_are_read(made, monkeypatch):
    path = made.transcript(SESSION)
    path.write_bytes(b"first\n" + filler(MB) + b"planted middle\n" + filler(11 * MB) + b"last\n")
    counted = []
    real = ct.open_confined

    def counting(*args, **keys):
        handle = real(*args, **keys)
        read_it = handle.read

        class Counting:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                handle.close()

            seek = staticmethod(handle.seek)

            @staticmethod
            def read(size=-1):
                data = read_it(size)
                counted.append(len(data))
                return data

        return Counting()

    monkeypatch.setattr(ct, "open_confined", counting)
    found = ends()
    assert found.start[0] == b"first" and found.end[-1] == b"last"
    assert b"planted middle" not in found.start + found.end
    assert 0 < sum(counted) <= ct.START_BYTES + ct.END_BYTES


@pytest.mark.parametrize("where", ["start", "end"])
def test_line_inside_an_end_is_there(made, where):
    """The control for the planted line in the middle."""
    path = made.transcript(SESSION)
    middle = filler(12 * MB)
    path.write_bytes(b"planted\n" + middle if where == "start" else middle + b"planted\n")
    assert b"planted" in getattr(ends(), where)


def test_cut_lines_are_dropped(made):
    path = made.transcript(SESSION)
    # The first line across each border is 200 bytes, half of it on each side.
    head = b"a" * (ct.START_BYTES - 107) + b"\nbefore\n"
    tail = b"\nafter\n" + b"z" * (ct.END_BYTES - 108) + b"\n"
    assert len(head) == ct.START_BYTES - 99
    path.write_bytes(head + b"X" * 200 + b"\n" + filler(2 * MB) + b"Y" * 200 + tail)
    found = ends()
    assert found.start == (b"a" * (ct.START_BYTES - 107), b"before")
    assert found.end == (b"after", b"z" * (ct.END_BYTES - 108))


def test_last_line_larger_than_the_end(made):
    path = made.transcript(SESSION)
    for end in (b"\n", b""):
        path.write_bytes(b"first\n" + b"x" * (ct.END_BYTES + 5) + end)
        found = ends()
        assert found.end == ()
        assert found.start == (b"first",)


def test_sparse_200_mb_within_a_second(made):
    sparse(made.transcript(SESSION), 200 * MB, encoded(says(STATES, at(9))), encoded(says(STATES, at(1))))
    begun = time.monotonic()
    found = ends()
    known = ct.facts_of(found, NOW, never)
    assert time.monotonic() - begun < 1
    assert (known.last_said, known.said_at) == (STATES, when(1))
    assert found.start[0] + b"\n" == encoded(says(STATES, at(9)))
    assert found.end[-1] + b"\n" == encoded(says(STATES, at(1)))


def test_file_open_for_append_is_read(made):
    """Claude Code writes to the file while the snapshot is taken; Windows could refuse that."""
    path = made.transcript(SESSION, b"one")
    with open(path, "ab") as handle:
        handle.write(b"two\n")
        handle.flush()
        assert ends().end == (b"one", b"two")


def test_file_that_grows_is_read_to_its_first_size(made, monkeypatch):
    path = made.transcript(SESSION, b"one")
    real = ct.open_confined

    def growing(*args, **keys):
        handle = real(*args, **keys)
        seek = handle.seek

        class Growing:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                handle.close()

            read = staticmethod(handle.read)

            @staticmethod
            def seek(*to):
                size = seek(*to)
                with open(path, "ab") as more:
                    more.write(b"later\n")
                return size

        return Growing()

    monkeypatch.setattr(ct, "open_confined", growing)
    assert ends().end == (b"one",)


# --- the file is found -------------------------------------------------------------------------


def test_file_is_found_in_any_folder(made):
    made.transcript(OTHER_SESSION, b"other", folder="-a")
    made.transcript(SESSION, b"mine", folder="-b")
    (projects(made) / "a-file").write_bytes(b"no folder")
    assert ends().end == (b"mine",)
    assert ends(OTHER_SESSION).end == (b"other",)
    assert ends(SESSION.upper() if os.name == "nt" else SESSION).end == (b"mine",)


@pytest.mark.parametrize("session_id", ["s-1", "", None, 7, "../" + SESSION, SESSION + "\n", SESSION + "/x",
                                        "\N{ARABIC-INDIC DIGIT ONE}" + SESSION[1:]])
def test_other_ids_open_nothing(made, monkeypatch, session_id):
    made.transcript(SESSION, b"mine")
    monkeypatch.setattr(ct, "_list", lambda *a, **k: pytest.fail("the folder was listed"))
    assert read(session_id) == (None, ct.UNREADABLE)  # and not MISSING, which nobody is told of


def test_no_file_is_missing(made):
    made.transcript(OTHER_SESSION, b"other")
    assert read() == (None, ct.MISSING)


def test_file_gone_before_it_is_opened_is_missing(made, monkeypatch):
    made.transcript(SESSION, b"mine")

    def gone(*args, **keys):
        raise FileNotFoundError("PLANTED")

    monkeypatch.setattr(ct, "open_confined", gone)
    assert read() == (None, ct.MISSING)


def test_id_in_two_folders_is_unreadable(made):
    made.transcript(SESSION, b"one", folder="-a")
    made.transcript(SESSION, b"two", folder="-b")
    assert read() == (None, ct.UNREADABLE)


def test_folder_in_place_of_a_file(made):
    (projects(made) / "-a" / f"{SESSION}.jsonl").mkdir(parents=True)
    assert read() == (None, ct.UNREADABLE)


@pytest.mark.parametrize("error", [PermissionError("PLANTED"), OutsideRoots("PLANTED", "read")])
def test_refused_read_is_unreadable(made, monkeypatch, error):
    made.transcript(SESSION, b"mine")

    def refused(*args, **keys):
        raise error

    monkeypatch.setattr(ct, "open_confined", refused)
    assert read() == (None, ct.UNREADABLE)


def test_folder_that_cannot_be_looked_into(made, monkeypatch):
    """It may hold the file: the session is unreadable, unless the file is found elsewhere."""
    made.transcript(OTHER_SESSION, b"other", folder="-a")
    made.transcript(SESSION, b"mine", folder="-b")
    real = ct.entry_confined

    def refusing(roots, path, **keys):
        if "-a" in path.parts:
            raise PermissionError("PLANTED")
        return real(roots, path, **keys)

    monkeypatch.setattr(ct, "entry_confined", refusing)
    assert ends().end == (b"mine",)
    assert read(OTHER_SESSION) == (None, ct.UNREADABLE)


def test_links_are_not_followed(made):
    """Both targets lie inside the projects folder, where only the rule for links refuses them."""
    real = made.transcript(OTHER_SESSION, b"other", folder="-a")
    (projects(made) / "-b").mkdir()
    symlink(real, projects(made) / "-b" / f"{SESSION}.jsonl")
    assert read() == (None, ct.UNREADABLE)


def test_linked_folder_is_passed_over(made):
    made.transcript(OTHER_SESSION, b"other", folder="-a")
    link_dir(projects(made) / "-a", projects(made) / "-linked")
    assert ends(OTHER_SESSION).end == (b"other",)  # once, not in two folders


def test_file_that_a_linked_folder_may_hold_is_unreadable(made):
    made.transcript(OTHER_SESSION, b"other", folder="-a")
    assert read() == (None, ct.MISSING)
    link_dir(projects(made) / "-a", projects(made) / "-linked")
    assert read() == (None, ct.UNREADABLE)


def test_file_swapped_for_a_link_before_the_open(made, monkeypatch):
    other = made.transcript(OTHER_SESSION, b"other", folder="-a")
    mine = made.transcript(SESSION, b"mine", folder="-b")
    probe = made.home / "probe"
    symlink(other, probe)
    real = ct.open_confined

    def swapping(*args, **keys):
        mine.unlink()
        symlink(other, mine)
        return real(*args, **keys)

    monkeypatch.setattr(ct, "open_confined", swapping)
    assert read() == (None, ct.UNREADABLE)


def test_no_usable_projects_folder(made, monkeypatch):
    environ = dict(os.environ)
    assert read() == (None, ct.NO_FOLDER)  # there is none yet
    assert read(environ={**environ, "CLAUDE_CONFIG_DIR": "relative"}) == (None, ct.NO_FOLDER)
    assert read("s-1") == (None, ct.UNREADABLE)
    projects(made).write_bytes(b"a file in its place")
    assert read() == (None, ct.NO_FOLDER)
    projects(made).unlink()
    made.transcript(SESSION, b"mine")

    def refused(*args, **keys):
        raise PermissionError("PLANTED")

    monkeypatch.setattr(ct, "_list", refused)
    assert read() == (None, ct.NO_FOLDER)


def test_folder_is_listed_once(made, monkeypatch):
    made.transcript(SESSION, b"mine")
    listed = []
    real = ct._list
    monkeypatch.setattr(ct, "_list", lambda *a, **k: listed.append(1) or real(*a, **k))
    transcripts = Transcripts(dict(os.environ))
    assert listed == []
    for session_id in (SESSION, OTHER_SESSION, SESSION):
        transcripts.lines(session_id, never)
    assert listed == [1]


def test_claude_folder_rule(made, tmp_path):
    default = made.home / ".claude"
    assert claude_folder({}) == claude_folder({"CLAUDE_CONFIG_DIR": ""}) == default
    assert claude_folder({"CLAUDE_CONFIG_DIR": str(tmp_path / "else")}) == tmp_path / "else"
    assert claude_folder({"CLAUDE_CONFIG_DIR": "else"}) is None
    write(tmp_path / "else" / "projects" / "-a" / f"{SESSION}.jsonl", b"there")
    assert read(environ={"CLAUDE_CONFIG_DIR": str(tmp_path / "else")})[0].end == (b"there",)


def test_late_stops_the_reading(made, monkeypatch):
    made.transcript(SESSION, b"mine")
    monkeypatch.setattr(ct, "_list", lambda *a, **k: pytest.fail("the folder was listed"))
    assert read(late=lambda: True) == (None, ct.LATE)


# --- the facts ---------------------------------------------------------------------------------


def facts(*records, start=(), tail=b"", late=never, now=NOW):
    """The facts of a transcript of these lines at its end, and `start` at its start."""
    end = ct._split(encoded(*records) + tail)
    return ct.facts_of(Ends(ct._split(encoded(*start)), end), now, late)


NOTHING = Facts(last_said=None, said_at=None, asks=False, answered=False, jobs=(), project=None,
                issue=None, from_start=False, stopped_before=None, break_dropped=False, last_line_whole=True,
                last_activity=None)


def job(started, heard=None):
    return Job(None if started is None else when(started), when(started if heard is None else heard))


def test_last_message_that_states():
    assert facts(operator(ORDER, at(9)), says(STATES, at(8))) == replace(
        NOTHING, last_said=STATES, said_at=when(8), answered=True, last_activity=when(8))


def test_last_message_that_asks():
    assert facts(operator(ORDER, at(9)), says(STATES, at(8)), says(ASKS, at(7))) == replace(
        NOTHING, last_said=ASKS, said_at=when(7), asks=True, answered=True, last_activity=when(7))


WORK = calls("Read", {}, at(7), {})
# {what follows a message of the session: whether its turn was over there}
AFTER_A_MESSAGE = {
    "nothing": ([], True),
    "a call with no result": ([WORK[0]], False),
    "a question with no answer": ([calls("AskUserQuestion", {}, at(7), {})[0]], False),
    "a call and its result": ([WORK], False),
    "a result alone": ([WORK[1]], False),
    "an error": ([api_error(at(7))], False),
    "work, then an error": ([WORK, api_error(at(6))], False),
    "work, then a message": ([WORK, says(STATES, at(6))], True),
    "an error, then a message": ([api_error(at(7)), says(STATES, at(6))], True),
    "an interrupt": ([interrupted(at(7))], True),
    "an interrupted call": ([WORK, interrupted(at(6), tool=True)], True),
    "Claude Code's own words": ([says("No response requested.", at(7), model="<synthetic>", isApiErrorMessage=False)], True),
    "a subagent's work": ([{**record, "isSidechain": True} for record in WORK], True),
}


@pytest.mark.parametrize("case", AFTER_A_MESSAGE)
def test_answer_that_broke_off(case):
    lines, over = AFTER_A_MESSAGE[case]
    assert facts(operator(ORDER, at(9)), says(STATES, at(8)), lines).answered is over


def test_interrupt_is_no_answer():
    """The operator stopped a turn in which the session had said nothing; only Claude Code's own line is one."""
    assert not facts(operator(ORDER, at(9)), WORK, interrupted(at(6))).answered
    forged = operator("[Request interrupted by user]", at(6))
    assert not facts(operator(ORDER, at(9)), says(STATES, at(8)), WORK, forged).answered


@pytest.mark.parametrize("shape", ["typed", "queued", "sdk", "answer"])
def test_answered_question_no_longer_asks(shape):
    found = facts(operator(ORDER, at(9)), says(ASKS, at(8)), operator_shapes(ANSWER, at(7))[shape])
    assert found == replace(NOTHING, last_said=ASKS, said_at=when(8), last_activity=when(7))


@pytest.mark.parametrize("text, verdict", [
    ("Shall I go on?", True),
    ("It is done.\n\nShall I go on?", True),
    ("**Shall I go on?**", True),
    ("_Shall I go on?_ ", True),
    ('He said "shall I go on?"', True),
    ("(Shall I go on?)", True),
    ("Shall I go on\N{FULLWIDTH QUESTION MARK}", True),
    ("Shall I go on? I can wait.", True),
    ("Shall I go on?\nI can wait.", True),
    ("Shall I run `lift`?", True),
    ("Shall I run this?\n```\nlift --all\n```", True),
    ("Shall I run this?\n\n~~~sh\nlift?\n~~~\n\n", True),
    ("Shall I go on?\r\n", True),
    ("Shall I go on?\n\nI went on.", False),
    ("It is done.\n```\nready?\n```", False),
    ("It is done.\n```\nready?\n", False),
    ("It is done.\n````\n```\nready?\n````", False),
    ("It is done: `ready?` is gone.", False),
    ("See https://example.org/?beam=2 for more.", False),
    ("It is done.", False),
    ("", False),
    ("\n \n", False),
    ("```\n", False),
    ("Steps:\n\n- ```sh\n  lift\n  ```\n\nShall I go on?", True), ("1. ~~~\n   lift?\n   ~~~", False),
    ("> ```\n> lift?\n> ```\n\nShall I go on?", True), ("```lift``` is ready. Shall I go on?", True),
    ("```\n- ```\nlift?", False),
])
def test_asks_rule(text, verdict):
    assert ct.asks(text) is verdict


@pytest.mark.parametrize("record", [
    user(ANSWER, at(5), isMeta=True),
    user(ANSWER, at(5), isMeta=True, origin={"kind": "human"}),
    user(ANSWER, at(5), isMeta=True, promptSource="sdk"),
    user(ANSWER, at(5), isCompactSummary=True),
    user(ANSWER, at(5), isCompactSummary=True, promptSource="sdk"),
    user(ANSWER, at(5), origin={"kind": "peer"}),
    user(ANSWER, at(5), origin={"kind": "task-notification"}),
    user(ANSWER, at(5), origin={"kind": "peer"}, promptSource="sdk"),
    user(ANSWER, at(5)),
    user("[Request interrupted by user]", at(5)),
    user("<local-command-stdout>made up</local-command-stdout>", at(5)),
    line("attachment", at(5), attachment={"type": "queued_command", "commandMode": "prompt", "prompt": ANSWER,
                                          "origin": {"kind": "peer"}}),
    line("attachment", at(5), attachment={"type": "queued_command", "commandMode": "prompt", "prompt": ANSWER}),
    line("queue-operation", at(5), operation="enqueue", content=ANSWER),
])
def test_lines_in_the_users_name_are_not_the_operators(record):
    without = facts(says(ASKS, at(8)))
    assert without.asks
    assert facts(says(ASKS, at(8)), record) == without


@pytest.mark.parametrize("result", ["made-up refusal", {"answers": {}}, {"answers": "yes"}, None])
def test_question_that_was_not_answered(result):
    """The tool's result came back, but the operator chose nothing."""
    assert facts(says(ASKS, at(8)), calls("AskUserQuestion", {}, at(5), result)).asks


def test_claude_codes_own_messages_are_not_the_sessions():
    before = facts(operator(ORDER, at(9)), says(STATES, at(8)))
    assert facts(operator(ORDER, at(9)), says(STATES, at(8)), says(ASKS, at(7), model="<synthetic>"),
                 says(ASKS, at(6), isVirtual=True)) == before


def test_calls_made_in_the_repl_count():
    """Claude Code marks them virtual and names no model, but the session made them."""
    lines = [dispatch("harbor", "Issue-6", at(9)), phase_break(at(8)), shell_job("j1", at(7)), agent_job("j2", at(6)),
             agent_resumed("j3", at(5)), job_stopped("j1", at(4))]
    assert facts(in_repl(lines)) == facts(lines)
    found = facts(in_repl(lines))
    assert (found.issue, found.stopped_before, len(found.jobs)) == ("Issue-6", StoppedBefore(9, "implement"), 2)
    assert not facts(says(ASKS, at(8)), in_repl(operator_answers(ANSWER, at(7)))).asks
    assert facts(phase_break(at(8)), in_repl(skill("devagent:draft", at(7)))).stopped_before is None
    assert not facts(operator(ORDER, at(9)), says(STATES, at(8)), in_repl(WORK)).answered
    # What such a line says is still Claude Code's own.
    assert facts(in_repl(says(ASKS, at(8)))) == NOTHING


def test_subagent_lines_count_for_nothing():
    lines = flat([says(ASKS, at(5)), shell_job("j1", at(5)), dispatch("quarry", "Issue-9", at(5)),
                  phase_break(at(5)), operator(ANSWER, at(5)), news("j2", time=at(5))])
    for record in lines:
        record["isSidechain"] = True
    before = facts(operator(ORDER, at(9)), says(STATES, at(8)))
    assert facts(operator(ORDER, at(9)), says(STATES, at(8)), lines) == before
    for record in lines:
        record["isSidechain"] = False
    assert facts(operator(ORDER, at(9)), says(STATES, at(8)), lines) != before  # the control


def test_last_activity():
    counts = [says(STATES, at(4)), calls("Read", {}, at(4), {}), *operator_shapes(ORDER, at(4)).values()]
    for lines in counts:
        assert facts(says(STATES, at(8)), lines).last_activity == when(4)
    others = [news("j", time=at(4)), news_queued("j", time=at(4)), news_enqueued("j", time=at(4)),
              job_restated("j", "running", at(4)), line("cost-state", at(4)), user(ORDER, at(4), isMeta=True)]
    for lines in others:
        assert facts(says(STATES, at(8)), lines).last_activity == when(8)


# --- background jobs ------------------------------------------------------------------------------

STARTS = {"shell": shell_job, "agent": agent_job, "monitor": monitor_job, "resumed": agent_resumed}
NEWS = {"line": news, "queued": news_queued, "enqueued": news_enqueued}


@pytest.mark.parametrize("start", STARTS)
def test_each_kind_of_job(start):
    begun = STARTS[start]("j1", at(30))
    assert facts(begun).jobs == (job(30),)
    for carrier in NEWS.values():
        for status in ("completed", "failed", "stopped", "killed"):
            assert facts(begun, carrier("j1", time=at(20), status=status)).jobs == ()
        assert facts(begun, carrier("j1", time=at(20))).jobs == (job(30, 20),)
        assert facts(begun, carrier("j1", time=at(20), status="made-up")).jobs == (job(30, 20),)
    assert facts(begun, job_stopped("j1", at(20))).jobs == ()
    assert facts(begun, job_restated("j1", "completed", at(20))).jobs == ()
    assert facts(begun, job_restated("j1", "running", at(20))).jobs == (job(30, 20),)


def test_one_of_two_jobs_ended():
    assert facts(shell_job("j1", at(30)), agent_job("j2", at(20)),
                 news("j1", time=at(10), status="completed")).jobs == (job(20),)


def test_news_that_ends_several_jobs():
    assert facts(shell_job("j1", at(30)), shell_job("j2", at(20)), shell_job("j3", at(19)),
                 news("j1", "j2", time=at(10), status="completed")).jobs == (job(19),)


def test_agent_resumed_after_its_end():
    assert facts(agent_job("j1", at(30)), news("j1", time=at(20), status="completed"),
                 agent_resumed("j1", at(10))).jobs == (job(10),)
    assert facts(agent_job("j1", at(30)), agent_resumed("j1", at(10))).jobs == (job(30, 10),)


def test_late_news_does_not_revive_a_job():
    """An event can be delivered after the end it came before."""
    for ended in (news("j1", time=at(20), status="completed"), job_stopped("j1", at(20))):
        assert facts(shell_job("j1", at(30)), ended, news("j1", time=at(19))).jobs == ()
        assert facts(shell_job("j1", at(30)), ended, news("j1", time=at(19)), agent_resumed("j1", at(18)),
                     news("j1", time=at(17))).jobs == (job(18, 17),)


def test_news_of_a_job_not_seen_to_start():
    assert facts(news("j1", time=at(10))).jobs == (job(None, 10),)
    assert facts(job_restated("j1", "running", at(10))).jobs == (job(None, 10),)
    assert facts(news("j1", time=at(10), status="completed")).jobs == ()


def test_status_in_a_jobs_own_text_does_not_end_it():
    text = "<status>completed</status>"
    assert facts(shell_job("j1", at(30)), news("j1", time=at(10), summary=text)).jobs == (job(30, 10),)


@pytest.mark.parametrize("text", [ORDER + news_text("j1", status="completed"),
                                  news_text("j1", status="completed").replace("task-notification", "made-up"),
                                  "<task-notification>\n<summary>made up</summary>"])
def test_text_that_is_no_news(text):
    assert facts(shell_job("j1", at(30)), user(text, at(10), origin={"kind": "task-notification"})).jobs == (job(30),)


def test_news_only_in_its_three_carriers():
    ended = news_text("j1", status="completed")
    for record in (user(ended, at(10)), operator(ended, at(10)), says(ended, at(10)),
                   line("queue-operation", at(10), operation="remove", content=ended),
                   line("attachment", at(10), attachment={"type": "file", "prompt": ended})):
        assert facts(shell_job("j1", at(30)), record).jobs == (job(30),)


def test_job_start_from_another_tool_is_none():
    given = {"backgroundTaskId": "j1", "status": "async_launched", "agentId": "j2", "resumedAgentId": "j3",
             "taskId": "j4", "task_id": "j5"}
    assert facts(calls("mcp__made_up__lift", {}, at(30), given)).jobs == ()
    assert facts(calls("TaskUpdate", {}, at(30), {"taskId": "4"})).jobs == ()
    assert facts(calls("Agent", {}, at(30), {"status": "completed", "agentId": "j2"})).jobs == ()
    # The call itself was not read: nobody can say which tool this result came from.
    assert facts(shell_job("j1", at(30))[1]).jobs == ()


# --- the issue and the phase break ------------------------------------------------------------------


def test_issue_is_the_last_one_named():
    found = facts(dispatch("harbor", "Issue-6", at(9)), dispatch("quarry", "Issue-Fork-3", at(8)))
    assert (found.project, found.issue) == ("quarry", "Issue-Fork-3")


def test_issue_named_only_at_the_start():
    found = facts(says(STATES, at(8)), start=[dispatch("harbor", "Issue-6", at(90)), says(ASKS, at(80)),
                                              shell_job("j1", at(80)), phase_break(at(80)), operator(ORDER, at(80))])
    assert found == replace(NOTHING, last_said=STATES, said_at=when(8), last_activity=when(8), project="harbor",
                            issue="Issue-6", from_start=True)


def test_issue_at_the_end_wins_over_the_start():
    found = facts(dispatch("harbor", "Issue-7", at(8)), start=[dispatch("harbor", "Issue-6", at(90))])
    assert (found.issue, found.from_start) == ("Issue-7", False)


@pytest.mark.parametrize("output", ["", "dispatch: harbor — step 9 (implement)", "dispatch: /Issue-6 — step 9 (x)",
                                    " dispatch: harbor/Issue-6 — step 9 (implement)",
                                    "dispatch: har bor/Issue-6 — step 9 (implement)",
                                    "dispatch: harbor/Issue-6"])
def test_no_issue_named(output):
    found = facts(bash(NEXT, output, at(9)), says("dispatch: harbor/Issue-6 — step 9 (implement)", at(8)))
    assert (found.project, found.issue) == (None, None)


RAN = "dispatch: harbor/Issue-6 — step 9 (implement), skill-backed"


@pytest.mark.parametrize("command", [
    "bash /opt/scripts/next.sh harbor", 'bash "/opt/scripts/next.sh" harbor', "bash '/opt/scripts/next.sh' harbor",
    'bash "/opt/made up/next.sh" harbor', "bash $P/next.sh harbor", 'bash "$P/scripts/next.sh" harbor --auto',
    "cd /opt && bash next.sh", "cd /opt\nbash scripts/next.sh harbor", "P=/opt; bash $P/next.sh; echo done",
    "sh next.sh",
])
def test_ways_to_run_next_sh(command):
    assert facts(bash(command, RAN, at(9))).issue == "Issue-6"


@pytest.mark.parametrize("command", [
    "cat /opt/scripts/next.sh", "grep -n dispatch next.sh", "bash next.sh.bak", "bash annext.sh.txt", "next.sh",
    "bash other.sh; cat next.sh", "echo bash", "",
])
def test_ways_not_to_run_next_sh(command):
    assert facts(bash(command, RAN, at(9))).issue is None


def test_phase_break():
    found = facts(dispatch("harbor", "Issue-6", at(9)), phase_break(at(8)), says(STATES, at(7)))
    assert found.stopped_before == StoppedBefore(9, "implement") and not found.break_dropped
    assert facts(phase_break(at(8), "PHASE BREAK before step 15 (review)")).stopped_before == StoppedBefore(15, "review")


@pytest.mark.parametrize("ending", [
    *(operator_shapes(ANSWER, at(5)).values()), dispatch("harbor", "Issue-6", at(5)), skill("devagent:implement", at(5)),
], ids=["typed", "queued", "sdk", "answer", "dispatch", "skill"])
@pytest.mark.parametrize("text", [BREAK, "PHASE BREAK before step 0 (none)"])
def test_phase_break_ended_by(ending, text):
    before = facts(phase_break(at(8), text))
    assert before.stopped_before or before.break_dropped
    after = facts(phase_break(at(8), text), ending)
    assert after.stopped_before is None and not after.break_dropped


def test_phase_break_not_ended_by():
    for lines in (news("j1", time=at(5), status="completed"), user(STATES, at(5), isCompactSummary=True),
                  says(STATES, at(5)), skill("made-up:skill", at(5)), bash("ls", "", at(5))):
        assert facts(phase_break(at(8)), lines).stopped_before == StoppedBefore(9, "implement")


def test_later_phase_break_replaces_an_earlier_one():
    bad = "PHASE BREAK before step 0 (none)"
    found = facts(phase_break(at(8)), phase_break(at(7), bad))
    assert found.stopped_before is None and found.break_dropped
    found = facts(phase_break(at(8), bad), phase_break(at(7)))
    assert found.stopped_before == StoppedBefore(9, "implement") and not found.break_dropped


@pytest.mark.verifies("gantry:FR-34")
def test_made_up_phase_break_gives_no_text():
    for lines in (says(BREAK, at(8)), bash("cat notes.txt", BREAK, at(8)), phase_break(at(8), "x " + BREAK),
                  user(BREAK, at(8)), calls("mcp__made_up__lift", {"command": NEXT}, at(8), {"stdout": BREAK})):
        found = facts(lines)
        assert found.stopped_before is None and not found.break_dropped
    assert facts(phase_break(at(9)), operator(BREAK, at(8))).stopped_before is None


@pytest.mark.parametrize("step", ["0", "00", "100", "9 9", "\N{ARABIC-INDIC DIGIT NINE}", "-9", "", "PLANTED"])
@pytest.mark.parametrize("name", ["implement", "PLANTED"])
def test_step_that_does_not_fit_is_dropped(step, name):
    found = facts(phase_break(at(8), f"PHASE BREAK before step {step} ({name}): the chain stops"))
    assert found.stopped_before is None and found.break_dropped
    assert "PLANTED" not in repr(found)


@pytest.mark.parametrize("name", ["PLANTED it", "PLANTED/it", "PLANTED;it", "<b>PLANTED</b>", "PLANTED\u2028it",
                                  "PLANTED_it", "PLANTED" + "x" * 34, "", "PLANTED\N{LATIN SMALL LETTER E WITH ACUTE}"])
def test_name_that_does_not_fit_is_dropped(name):
    found = facts(phase_break(at(8), f"PHASE BREAK before step 9 ({name}): the chain stops"))
    assert found.stopped_before is None and found.break_dropped
    assert "PLANTED" not in repr(found)


@pytest.mark.parametrize("rest", ["", ":", ": x", "\r"])
def test_step_line_may_end_early(rest):
    assert facts(phase_break(at(8), "PHASE BREAK before step 9 (implement)" + rest)).stopped_before


@pytest.mark.parametrize("rest", [" PLANTED", ") PLANTED", "PLANTED"])
def test_step_line_with_other_text_is_dropped(rest):
    found = facts(phase_break(at(8), "PHASE BREAK before step 9 (implement)" + rest))
    assert found.stopped_before is None and found.break_dropped


# --- lines that cannot be used ------------------------------------------------------------------------

GOOD = [operator(ORDER, at(30)), dispatch("harbor", "Issue-6", at(20)), shell_job("j1", at(15)), phase_break(at(9)),
        says(ASKS, at(8))]


def wrong_values():
    """Every known line with each of its keys, at any depth, set to values of another type."""
    def spoilt(value):
        if isinstance(value, dict):
            for key in value:
                for other in (None, 7, "PLANTED", [], ["PLANTED"], {}, {"PLANTED": 1}, True):
                    yield {**value, key: other}
                for inner in spoilt(value[key]):
                    yield {**value, key: inner}
        elif isinstance(value, list):
            for n, item in enumerate(value):
                for inner in (None, 7, "PLANTED", *spoilt(item)):
                    yield [*value[:n], inner, *value[n + 1:]]
    for record in flat([GOOD, operator_queued(ORDER, at(7)), operator_sdk(ORDER, at(7)),
                        operator_answers(ORDER, at(7)), agent_job("j2", at(7)), agent_resumed("j3", at(7)),
                        monitor_job("j4", at(7)), job_stopped("j5", at(7)), news("j6", time=at(7)),
                        news_queued("j7", time=at(7)), news_enqueued("j8", time=at(7)),
                        job_restated("j9", "running", at(7)), skill("devagent:made-up", at(7))]):
        yield from spoilt(record)


def test_wrong_types_never_stop_the_reading():
    spoilt = list(wrong_values())
    assert len(spoilt) > 1000
    good = encoded(GOOD)[:-1]
    for record in spoilt:
        assert isinstance(facts(good, record), Facts)
    # And after all of them, the lines that are right still say what they say.
    found = facts(spoilt, operator(ORDER, at(3)), dispatch("harbor", "Issue-6", at(2)), says(STATES, at(1)))
    assert (found.issue, found.last_said, found.said_at, found.asks) == ("Issue-6", STATES, when(1), False)


@pytest.mark.parametrize("bad", [
    line("made-up-type", at(1), message={"content": BREAK}), b"7", b'["PLANTED"]', b'"PLANTED"', b"null", b"{", b"\xff{}",
    b"PLANTED", b"[" * 4000 + b"]" * 4000, b"[" * 100_000, b'{"type": ' + b"9" * 5000 + b"}", b"\x00" * 64,
], ids=range(12))
def test_unknown_line_type_and_bad_lines_are_skipped(bad):
    expected = facts(GOOD)
    assert expected.asks and expected.stopped_before and expected.jobs and expected.issue
    assert facts(GOOD[:2], bad, GOOD[2:]) == expected


def test_truncated_last_line():
    cut = encoded(operator(ANSWER, at(1)))[:-20]
    assert facts(GOOD, tail=cut) == replace(facts(GOOD), last_line_whole=False)
    assert facts(GOOD, line("made-up-type", at(1))).last_line_whole


def test_transcript_with_none_of_the_fields():
    assert facts(b"{}", {"made": "up"}) == NOTHING
    assert facts() == replace(NOTHING, last_line_whole=False)


@pytest.mark.parametrize("written, expected", [
    ("2026-01-19T11:30:00.999Z", when(30)),
    ("2026-01-19T13:30:00+02:00", when(30)),
    ("2026-01-19T11:30:00", None),
    ("2026-01-19", None),
    ("0001-01-01T00:00:00+14:00", None),
    ("1999-12-31T23:59:59Z", None),
    ("9999-12-31T23:59:59-14:00", None),
    ("2026-01-19T12:00:01Z", None),
    ("PLANTED", None),
    (1768822200, None),
    (None, None),
])
def test_times(written, expected):
    found = facts(says(STATES, written))
    assert (found.said_at, found.last_activity) == (expected, expected)
    begun = facts(shell_job("j1", written)).jobs
    assert begun == (Job(expected, expected),)


# --- cost ------------------------------------------------------------------------------------------------

# Processor seconds, so that a busy machine does not count. Each case takes under one; work that
# grows with the square of these sizes, about 1 MB, would take minutes.
LINEAR = 20


@pytest.mark.parametrize("text", ["?" * MB, "?)" * (MB // 2), "`" * MB, "` " * (MB // 2), "`a``b" * (MB // 5),
                                  "```\n" * (MB // 4), "\n" * MB, "a\n" * (MB // 2),
                                  "- " * (MB // 2), "> " * (MB // 2), " " * MB],
                         ids=["marks", "closers", "backquotes", "spans", "runs", "fences", "blank", "lines", "items", "quotes", "spaces"])
def test_hostile_message_is_linear(text):
    begun = time.process_time()
    facts(says(text, at(5)))
    assert time.process_time() - begun < LINEAR


@pytest.mark.parametrize("command", ['sh "' * (MB // 4), "sh '" * (MB // 4), "sh " * (MB // 3), "bash next.s" * (MB // 11)],
                         ids=["double", "single", "words", "nearly"])
def test_hostile_command_is_linear(command):
    begun = time.process_time()
    facts(bash(command, RAN, at(5)))
    assert time.process_time() - begun < LINEAR


def test_late_stops_the_facts():
    looks = []

    def late():
        looks.append(1)
        return len(looks) > 2

    many = [says(STATES, at(5))] * 10_000
    assert facts(many, late=late) is None
    assert len(looks) == 3
    assert facts(says(STATES, at(5)), start=[ORDER], late=lambda: True) is None


def test_one_module_knows_the_format():
    for path in sorted((ROOT / "gantry").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for word in ("toolUseResult", "isSidechain", "task-notification", "PHASE BREAK"):
            assert (word in text) == (path.name == "claude_transcripts.py"), (path.name, word)


def test_no_fixture_file_holds_a_transcript():
    """No transcript is committed, and what the made-up ones say is SENTENCES or stands here."""
    if git_work_tree(ROOT):
        assert ls_files(ROOT, "--", "*.jsonl") == []
    speaks = {"says", "operator", "operator_queued", "operator_sdk", "operator_answers"}
    said = set()
    for path in sorted((ROOT / "tests").glob("*.py")):
        source = path.read_text(encoding="utf-8")
        if "helpers_transcripts" not in source:
            continue
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) in speaks:
                said |= {n.value for n in ast.walk(node.args[0]) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert said <= {"made up ", "dispatch: harbor/Issue-6 — step 9 (implement)",
                    "[Request interrupted by user]", "No response requested.", "API Error: made up"}, said
