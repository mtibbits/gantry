"""The machine service's metrics (#339): counts from its snapshot, for Prometheus.

    metrics_text(kept) -> the bytes of an answer in the text format, sent as CONTENT_TYPE

Nothing of a snapshot's text is given: every byte comes from a constant here, from
STATES or from a number. A 0 that a part named as not read could make untrue is left out.
A count of questions above 0 is given all the same and can be too low, and so can a state's
count when transcripts were not read: the session is then `unknown`. The names are a contract
(docs/machine-service.md, "The metrics").
"""

from gantry.devagent_records import QUESTION, read_stuck, stuck_kind
from gantry.live_snapshot import STATES, lists_sessions
from gantry.snapshot_keeper import Kept

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"

OK = "gantry_snapshot_ok"
TAKEN = "gantry_snapshot_taken_timestamp_seconds"
DURATION = "gantry_snapshot_duration_seconds"
UNREAD = "gantry_snapshot_unread_parts"
SESSIONS = "gantry_sessions"
QUESTIONS = "gantry_held_questions"
# In the order they are given.
HELP = {
    OK: "1 when there is a recent snapshot whose session list was read, otherwise 0.",
    TAKEN: "When the snapshot was taken, in seconds since the Unix epoch.",
    DURATION: "How long taking the snapshot took.",
    UNREAD: "Entries in the snapshot's list of what could not be read.",
    SESSIONS: "Claude sessions on this machine, by state.",
    QUESTIONS: "Issues whose STUCK file is a question for the operator.",
}

# The parts that can be unread with every held question still found. Without the sessions or their
# transcripts, a linked issue folder that a session works in can be passed over and not named.
HIDE_NO_QUESTION = ("stopped_before", "dependencies")


def metrics_text(kept: Kept | None) -> bytes:
    """The metrics of a snapshot, or of none: then OK alone, as 0."""
    samples = {OK: {"": 0}} if kept is None else _samples(kept)
    lines = []
    for name, text in HELP.items():
        if name in samples:
            lines += [f"# HELP {name} {text}", f"# TYPE {name} gauge"]
            lines += [f"{name}{label} {number}" for label, number in samples[name].items()]
    return "".join(line + "\n" for line in lines).encode("ascii")


def _samples(kept) -> dict[str, dict[str, int | str]]:
    """{metric: {label: number}}, without the metrics that are left out."""
    snapshot = kept.snapshot
    listed = lists_sessions(snapshot)
    samples = {
        OK: {"": int(listed)},
        TAKEN: {"": int(snapshot.taken_at.timestamp())},
        DURATION: {"": f"{kept.seconds:.3f}"},
        UNREAD: {"": len(snapshot.not_read)},
    }
    if listed:
        states = [session.state for session in snapshot.sessions]
        samples[SESSIONS] = {f'{{state="{state}"}}': states.count(state) for state in STATES}
    questions = sum(issue.stuck is not None and stuck_kind(read_stuck(issue.stuck)) == QUESTION
                    for issue in snapshot.issues)
    if questions or all(part.part in HIDE_NO_QUESTION for part in snapshot.not_read):
        samples[QUESTIONS] = {"": questions}
    return samples
