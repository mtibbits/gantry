"""What a Claude Code transcript says of its session: the one module that knows the format (#280).

    Transcripts(environ).lines(session_id, late) -> (Ends, None) or (None, why not)

Transcripts finds a session's file in Claude Code's own folder and reads the
start and a bounded part of the end of it. Nothing is written, no link is
followed, and a file of another session or of a subagent is never opened.

The format is Claude Code's own and no promised interface. docs/live-snapshot.md
states what is read, how much of it, and what each fact decides.
"""

import os
import re
from dataclasses import dataclass
from pathlib import PurePath

from gantry.config import classify_path
from gantry.devagent_records import _list
from gantry.roots import OutsideRoots, Roots, add_root, entry_confined, open_confined

KEY = "Claude Code's transcripts"  # what a refusal calls every path here
START_BYTES, END_BYTES = 1024 * 1024, 8 * 1024 * 1024

# Why there are no lines.
MISSING, UNREADABLE, LATE, NO_FOLDER = "missing", "unreadable", "late", "no folder"

SESSION_ID_RE = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


@dataclass(frozen=True)
class Ends:
    """The whole lines of a transcript's two ends, without their newlines."""

    start: tuple[bytes, ...]  # () when `end` holds the whole file
    end: tuple[bytes, ...]


# --- the file -----------------------------------------------------------------------------


def claude_folder(environ) -> PurePath | None:
    """Claude Code's folder: CLAUDE_CONFIG_DIR when it is not empty, else .claude
    in the home folder; None when that is no absolute path."""
    text = environ.get("CLAUDE_CONFIG_DIR", "") or os.path.join(os.path.expanduser("~"), ".claude")
    return PurePath(text) if classify_path(text, os.name) == "absolute" else None


def _split(data: bytes) -> tuple[bytes, ...]:
    return tuple(line for line in data.split(b"\n") if line)


def _read_ends(handle) -> Ends:
    """The two ends of an open file, as large as it is now: a session may write to it meanwhile."""
    size = handle.seek(0, 2)
    handle.seek(0)
    if size <= END_BYTES:
        return Ends((), _split(handle.read(size)))
    start = handle.read(START_BYTES)
    handle.seek(size - END_BYTES)
    end = handle.read(END_BYTES)
    # The line that each border cuts is dropped.
    return Ends(_split(start[:start.rfind(b"\n") + 1]), _split(end.partition(b"\n")[2]))


class Transcripts:
    """The transcripts of one machine, for one snapshot. Nothing is opened before the first `lines`."""

    def __init__(self, environ):
        folder = claude_folder(environ)
        self._projects = None if folder is None else folder / "projects"
        self._listed = False
        self._roots, self._folders = None, ()

    def _list_once(self) -> bool:
        """Whether the folder of transcripts can be used; it is listed at the first call only."""
        if not self._listed and self._projects is not None:
            try:
                roots = add_root(Roots(()), self._projects, key=KEY, kind="directory", is_input=True)
                entries = _list(roots, self._projects, None, KEY)
            except (OSError, ValueError, OutsideRoots):
                pass
            else:
                self._roots = roots
                self._folders = tuple(e.name for e in entries if e.is_dir and not e.is_link)
        self._listed = True
        return self._roots is not None

    def _find(self, name) -> tuple[PurePath | None, str | None]:
        """(the one file of this name in the subfolders, None), or (None, why there is none)."""
        found, refused = [], False
        for folder in self._folders:
            path = self._projects / folder / name
            try:
                entry = entry_confined(self._roots, path, key=KEY)
            except FileNotFoundError:
                continue
            except (OSError, ValueError, OutsideRoots):
                refused = True  # it may be there
                continue
            found.append((path, entry.is_file and not entry.is_link))
        if not found:
            return None, UNREADABLE if refused else MISSING
        path, usable = found[0]
        return (path, None) if usable and len(found) == 1 else (None, UNREADABLE)

    def lines(self, session_id, late) -> tuple[Ends | None, str | None]:
        """(the session's Ends, None), or (None, one of MISSING, UNREADABLE, LATE and NO_FOLDER).

        `late()` says whether the time for transcripts is over."""
        if not isinstance(session_id, str) or not SESSION_ID_RE.fullmatch(session_id):
            return None, MISSING
        if late():
            return None, LATE
        if not self._list_once():
            return None, NO_FOLDER
        path, fault = self._find(f"{session_id}.jsonl")
        if fault is not None:
            return None, fault
        try:
            with open_confined(self._roots, path, "rb", key=KEY, follow_links=False) as handle:
                return _read_ends(handle), None
        except FileNotFoundError:
            return None, MISSING
        except (OSError, ValueError, OutsideRoots):
            return None, UNREADABLE
