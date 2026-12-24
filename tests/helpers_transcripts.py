"""Made-up transcripts of Claude Code (#280), shared by the tests of `gantry snapshot`.

A plain module, not a test module. One builder for each kind of line that
gantry/claude_transcripts.py reads, after shapes measured in Claude Code 2.1.211 to
2.1.358. No text here comes from a real session: whatever a session or its
operator says is one of SENTENCES, or is built by the test that needs it.
"""

import json
from datetime import datetime, timedelta, timezone

SESSION = "11111111-2222-4333-8444-555555555555"
OTHER_SESSION = "66666666-7777-4888-8999-000000000000"
NOW = datetime(2026, 1, 19, 12, 0, 0, tzinfo=timezone.utc)

ASKS = "The crane stands ready. Shall I lift the second beam?"
STATES = "The second beam is in place."
ORDER = "Lift the first beam."
ANSWER = "Yes, lift it."
SENTENCES = (ASKS, STATES, ORDER, ANSWER)

BREAK = "PHASE BREAK before step 9 (implement): the chain stops so the next phase starts in a fresh session."
NEXT = 'bash "/opt/made-up/scripts/next.sh" harbor --auto'


def at(minutes=0, before=NOW):
    """A time `minutes` before NOW, or before another time, as a transcript writes it."""
    return (before - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.250Z")


def when(minutes=0):
    """The time that at() writes, as Gantry gives it."""
    return NOW - timedelta(minutes=minutes)


def line(kind, time, **keys):
    return {"type": kind, "timestamp": time, "isSidechain": False, "sessionId": SESSION, **keys}


# --- who speaks ---------------------------------------------------------------------------


def says(text, time, model="claude-made-up-1", **keys):
    """The session speaks."""
    return line("assistant", time, message={"role": "assistant", "model": model,
                                            "content": [{"type": "text", "text": text}]}, **keys)


def user(content, time, **keys):
    return line("user", time, message={"role": "user", "content": content}, **keys)


def operator(text, time):
    return user(text, time, origin={"kind": "human"})


def operator_queued(text, time):
    """What the operator typed while the session was busy."""
    return line("attachment", time, attachment={"type": "queued_command", "commandMode": "prompt", "prompt": text,
                                                "origin": {"kind": "human"}})


def operator_sdk(text, time):
    """What the operator typed in an editor, in the older form."""
    return user(text, time, promptSource="sdk")


def operator_answers(text, time):
    """The operator picks an answer: the call that asked, and its result."""
    return (*calls("AskUserQuestion", {"questions": []}, time, {"questions": [], "answers": {"Which beam?": text}}),)


def operator_shapes(text, time):
    """{name: the lines}, for each of the four ways an operator's words are written."""
    return {"typed": [operator(text, time)], "queued": [operator_queued(text, time)],
            "sdk": [operator_sdk(text, time)], "answer": [*operator_answers(text, time)]}


def api_error(time):
    """Claude Code's own line where a turn broke off."""
    return says("API Error: made up", time, model="<synthetic>", isApiErrorMessage=True)


def interrupted(time, tool=False):
    """What Claude Code writes when the operator stops a turn."""
    return user([{"type": "text", "text": f"[Request interrupted by user{' for tool use' if tool else ''}]"}], time)


# --- tools ----------------------------------------------------------------------------------

_calls = iter(range(1, 10**9))


def calls(tool, given, time, result, output="made-up output", **keys):
    """A tool call and its result, as two lines."""
    call = f"call-{next(_calls)}"
    return (line("assistant", time, message={"role": "assistant", "model": "claude-made-up-1", "content": [
                {"type": "tool_use", "id": call, "name": tool, "input": given}]}, **keys),
            user([{"type": "tool_result", "tool_use_id": call, "content": output}], time, toolUseResult=result, **keys))


def bash(command, stdout, time, **result):
    return calls("Bash", {"command": command}, time, {"stdout": stdout, "stderr": "", **result})


def dispatch(site, issue, time, step=9, name="implement"):
    """devagent's next.sh hands over a step: the one place an issue is named."""
    return bash(NEXT, f"dispatch: {site}/{issue} \N{EM DASH} step {step} ({name}), skill-backed\n", time)


def phase_break(time, text=BREAK):
    return bash(NEXT, text + "\n", time)


def skill(name, time):
    return calls("Skill", {"skill": name}, time, {"success": True})


def in_repl(*records):
    """The same calls and results, made from inside Claude Code's REPL tool, which writes them in this form."""
    return [{**record, "isVirtual": True, **({"isApiErrorMessage": False, "message": {
        **record["message"], "model": "<synthetic>"}} if record["type"] == "assistant" else {})}
            for record in flat(records)]


# --- background jobs --------------------------------------------------------------------------


def shell_job(job, time):
    return bash("make-up --slowly", "", time, backgroundTaskId=job)


def agent_job(job, time):
    return calls("Agent", {"prompt": "made up"}, time, {"status": "async_launched", "agentId": job, "isAsync": True})


def agent_resumed(job, time):
    return calls("SendMessage", {"to": job}, time, {"success": True, "resumedAgentId": job})


def monitor_job(job, time):
    return calls("Monitor", {"command": "made up"}, time, {"taskId": job, "persistent": False})


def job_stopped(job, time):
    return calls("TaskStop", {"task_id": job}, time, {"task_id": job, "message": "stopped"})


def news_text(*jobs, status=None, summary="A made-up job has news"):
    ids = "\n".join(f"<task-id>{job}</task-id>" for job in jobs)
    word = "" if status is None else f"<status>{status}</status>\n"
    return f"<task-notification>\n{ids}\n{word}<summary>{summary}</summary>\n</task-notification>"


def news(*jobs, time, status=None, **keys):
    """A job's news as a line in the user's name: with a status it has ended."""
    return user(news_text(*jobs, status=status, **keys), time, origin={"kind": "task-notification"})


def news_queued(*jobs, time, status=None):
    return line("attachment", time, attachment={"type": "queued_command", "commandMode": "task-notification",
                                                "prompt": news_text(*jobs, status=status)})


def news_enqueued(*jobs, time, status=None):
    return line("queue-operation", time, operation="enqueue", content=news_text(*jobs, status=status))


def job_restated(job, status, time):
    """What Claude Code says of a job after a compaction."""
    return line("attachment", time, attachment={"type": "task_status", "taskId": job, "status": status,
                                                "taskType": "local_agent"})


# --- a file -------------------------------------------------------------------------------------


def flat(records):
    """The records, with each group of lines that a builder gave taken apart."""
    out = []
    for record in records:
        out += flat(record) if isinstance(record, (tuple, list)) else [record]
    return out


def encoded(*records):
    """The lines' bytes; bytes among the records are kept as they are."""
    return b"".join((r if isinstance(r, bytes) else json.dumps(r).encode("utf-8")) + b"\n" for r in flat(records))


def write(path, *records, tail=b""):
    """A transcript at `path`; `tail` follows its last whole line."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encoded(*records) + tail)
    return path


def sparse(path, size, first, last):
    """A file of `size` bytes with `first` at its start, `last` at its end and a hole between them."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(first)
        handle.seek(size - len(last) - 1)
        handle.write(b"\n" + last)
    return path
