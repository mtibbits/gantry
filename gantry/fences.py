"""Markdown code fences: the one pairing rule (#111), linear in the lines.

A fence opens on a run of three or more backticks or tildes, indented or not,
and closes on the first later line of the same character whose run is at least
as long and has nothing but blanks after it. A backtick run with a backtick
after it is no fence line, and an opener with no closer is plain text.

`match` is the reader's own fence regex, bound (`FENCE_RE.fullmatch`), with the
groups `run` and `info`: which lines are fence lines, and where lines end, stay
the reader's. The readers are gantry/requirements.py's, for requirements files,
portfolio files and fires lists, and gantry/wbs_history.py's, for WBS.md history.
"""


def closer_lookup(lines, match):
    """closer(i): the index of the line that closes a fence opened on line i, or
    None. One pass from the end finds which openers have a closer, so an
    unclosed one costs nothing, and an answer costs the distance to the closer.
    So a caller must go on after the closer it was given: asking for the lines
    in between, under many openers and one closer, is quadratic."""
    fences = [None] * len(lines)  # (character, run length, closes, is closed) per fence line
    longest = {"`": 0, "~": 0}  # the longest closing run below the line being read
    for i in range(len(lines) - 1, -1, -1):
        m = match(lines[i])
        if m is None:
            continue
        char, size, info = m["run"][0], len(m["run"]), m["info"]
        if char == "`" and "`" in info:
            continue
        closes = not info.strip()
        fences[i] = (char, size, closes, size <= longest[char])
        if closes:
            longest[char] = max(longest[char], size)

    def closer(i):
        if fences[i] is None:
            return None
        char, size, _, closed = fences[i]
        if not closed:
            return None
        return next(j for j in range(i + 1, len(fences))
                    if (f := fences[j]) is not None and f[0] == char and f[1] >= size and f[2])

    return closer


def paired_fences(lines, match) -> list[tuple[int, int]]:
    """The (opener, closer) index pairs of the fenced blocks, 0-based, in order."""
    closer = closer_lookup(lines, match)
    spans = []
    i = 0
    while i < len(lines):
        j = closer(i)
        if j is None:
            i += 1
        else:
            spans.append((i, j))
            i = j + 1
    return spans
