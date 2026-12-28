"""Markdown code fences: the one pairing rule (#111), linear in the text.

A fence opens on a run of three or more backticks or tildes, indented or not,
and closes on the first later line of the same character whose run is at least
as long and has nothing but blanks after it. A backtick run with a backtick
after it is no fence line, and an opener with no closer is plain text. The rule
is devagent's: WBS.md history must pair as devagent pairs it.

`match` is the reader's own fence regex, bound (`FENCE_RE.fullmatch`), with the
groups `run` and `info`: which lines are fence lines, and where lines end, stay
the reader's.
"""


def fence_closers(lines, match) -> list[int | None]:
    """Per line, the index of the line that closes a fence opened there, or None."""
    closers = [None] * len(lines)
    # Per character, the (run length, index) of each closing line below that can still be a
    # first closer, nearest last: a nearer run at least as long always closes first. So the
    # lengths fall, and an opener passes over fewer entries than its run has characters.
    below = {"`": [], "~": []}
    for i in range(len(lines) - 1, -1, -1):
        m = match(lines[i])
        if m is None:
            continue
        char, size, info = m["run"][0], len(m["run"]), m["info"]
        if char == "`" and "`" in info:
            continue
        stack = below[char]
        closers[i] = next((j for length, j in reversed(stack) if length >= size), None)
        if not info.strip():
            while stack and stack[-1][0] <= size:
                stack.pop()
            stack.append((size, i))
    return closers


def paired_fences(lines, match) -> list[tuple[int, int]]:
    """The (opener, closer) index pairs of the fenced blocks, 0-based, in order."""
    spans = []
    end = -1
    for i, closer in enumerate(fence_closers(lines, match)):
        if i > end and closer is not None:
            spans.append((i, closer))
            end = closer
    return spans
