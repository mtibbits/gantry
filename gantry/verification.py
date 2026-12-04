"""Test results and their verification links (#71).

A project's own test runs write JUnit XML results files. A test names the
requirement IDs it verifies inside that file: a testcase property named
`verifies`, or a `[verifies: <IDs>]` group that ends the test's name. This
module reads those links; deciding each requirement's state and showing it
are later issues (#72). docs/verification.md is the contract.
"""

import re
from typing import NamedTuple

from gantry.requirements import ReqId, parse_id

# The reader's report kinds, in the order a file's entries are listed.
REPORT_KINDS = ("results_unreadable", "malformed_verifies", "duplicate_test", "unlinked_error")

# The most IDs one testcase's links keep; past it, one malformed_verifies entry.
MAX_IDS_PER_CASE = 256
# A link's bad pieces: the first MAX_BAD_KEPT are kept, each cut to
# MAX_PIECE_SHOWN characters; every one is counted.
MAX_BAD_KEPT = 100
MAX_PIECE_SHOWN = 80

NEAR_MISS = "a trailing bracket group whose key is not exactly 'verifies' is not read as a link"
NO_IDS = "the verifies link names no ID"
NOT_AN_ID = "{piece} is not a full ID (<namespace>:<code>-<n>)"
TOO_MANY_IDS = f"the verifies link names more than {MAX_IDS_PER_CASE} IDs; the rest are not read"

_LINK_KEY = "verifies"
_PROPERTY_PIECE = re.compile(r"[^,\s]+")  # one run between separators: linear on any text


class Links(NamedTuple):
    """What one link's text names: its IDs, first seen first and each once, and
    its pieces that are not full IDs."""

    ids: tuple[ReqId, ...]
    bad: tuple[str, ...]  # the first MAX_BAD_KEPT, each cut to MAX_PIECE_SHOWN characters
    bad_count: int  # every bad piece
    empty: bool  # the text names nothing at all: NO_IDS
    too_many: bool  # more than MAX_IDS_PER_CASE distinct IDs: TOO_MANY_IDS


def split_name(raw: str):
    """(shown name, the suffix's ID text or None, a problem or None).

    Only a trailing bracket group whose key is exactly `verifies` is a link: the
    group starts at the name's last `[`, holds no other `]`, and its key is the
    text before its first `:`. A link's shown name is the name before the group,
    trailing whitespace removed. A key that is `verifies` only once stripped and
    case-folded is a near miss: no link, the name as written. Any other group,
    such as pytest's `[param-id]`, is part of the name. No regex: linear on any
    name.
    """
    name = raw.rstrip()
    if not name.endswith("]"):
        return raw, None, None
    start = name.rfind("[")
    if start < 0:
        return raw, None, None
    group = name[start + 1:-1]
    if "]" in group:
        return raw, None, None
    key, colon, rest = group.partition(":")
    if not colon:
        return raw, None, None
    if key == _LINK_KEY:
        return name[:start].rstrip(), rest, None
    if key.strip().casefold() == _LINK_KEY:
        return raw, None, NEAR_MISS
    return raw, None, None


def _comma_pieces(text):
    start = 0
    while True:
        end = text.find(",", start)
        if end < 0:
            yield text[start:].strip()
            return
        yield text[start:end].strip()
        start = end + 1


def _shown_piece(piece: str) -> str:
    return piece if len(piece) <= MAX_PIECE_SHOWN else piece[:MAX_PIECE_SHOWN] + "..."


def link_ids(text: str, *, commas_only: bool) -> Links:
    """The IDs a link's text names. The suffix's IDs are separated by commas,
    and an empty piece between them is bad; the property's by commas or
    whitespace, empty pieces dropped. An empty text names nothing. Each piece is
    a full ID (no default namespace) or bad."""
    text = text.strip()
    if not text:
        return Links((), (), 0, True, False)
    if commas_only:
        pieces = _comma_pieces(text)
    else:
        pieces = (m.group() for m in _PROPERTY_PIECE.finditer(text))
    found, seen, bad, bad_count, too_many = [], set(), [], 0, False
    for piece in pieces:
        rid = parse_id(piece) if len(piece) <= MAX_PIECE_SHOWN else None
        if rid is None:
            bad_count += 1
            if len(bad) < MAX_BAD_KEPT:
                bad.append(_shown_piece(piece))
        elif rid not in seen:
            if len(found) < MAX_IDS_PER_CASE:
                seen.add(rid)
                found.append(rid)
            else:
                too_many = True
    return Links(tuple(found), tuple(bad), bad_count, False, too_many)
