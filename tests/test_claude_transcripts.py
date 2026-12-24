"""gantry/claude_transcripts.py (#280): a transcript found, read at its two ends, and understood.

Every transcript is made up (helpers_transcripts), under a made-up home folder.
"""

import os
import time

import pytest

from gantry import claude_transcripts as ct
from gantry.claude_transcripts import Ends, Transcripts, claude_folder
from gantry.roots import OutsideRoots
from helpers_links import link_dir, symlink
from helpers_snapshot import made_up_home
from helpers_transcripts import OTHER_SESSION, SESSION, STATES, at, encoded, says, sparse, write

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
    assert time.monotonic() - begun < 1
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
    assert read(session_id) == (None, ct.MISSING)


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
    assert read("s-1") == (None, ct.MISSING)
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
