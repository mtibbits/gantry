"""The one fence pairing (#111): gantry/fences.py against the pairing it
replaced, and the readers that share it against each other.
"""

import random
import re
import time

from gantry import requirements as req
from gantry import wbs_history
from gantry.fences import fence_closers

RUNS = ["`" * n for n in (2, 3, 4, 5)] + ["~" * n for n in (3, 4, 5)]
FENCE_LINES = [indent + run + info for indent in ("", "  ", "\t") for run in RUNS for info in ("", " ", "toml", "a`b")]
POOL = FENCE_LINES + ["text", ""] * 8


# The pairing before #111, kept here with its own regex and its own loop: a
# comparison with gantry's own rule on both sides would prove nothing.
_REFERENCE_RE = re.compile(r"[ \t]*(`{3,}|~{3,})(.*)")


def _reference_opener(line):
    m = _REFERENCE_RE.fullmatch(line)
    return None if m is None or (m[1][0] == "`" and "`" in m[2]) else m[1]


def _reference_closer(lines, i):
    run = _reference_opener(lines[i])
    if run is None:
        return None
    for j in range(i + 1, len(lines)):
        c = _REFERENCE_RE.fullmatch(lines[j])
        if c and c[1][0] == run[0] and len(c[1]) >= len(run) and c[2].strip() == "":
            return j
    return None


def test_fence_closers_equal_the_old_pairing():
    rng = random.Random(111)
    paired = unclosed = 0
    for _ in range(5000):
        lines = [rng.choice(POOL) for _ in range(rng.randint(0, 12))]
        expected = [_reference_closer(lines, i) for i in range(len(lines))]
        assert fence_closers(lines, req.FENCE_RE.fullmatch) == expected, lines
        paired += any(j is not None for j in expected)
        unclosed += any(_reference_opener(line) and j is None for line, j in zip(lines, expected))
    assert paired >= 1000 and unclosed >= 1000


def test_many_openers_before_one_closer_are_fast():
    # Every line's closer is found, so a walk to it from each would be quadratic.
    lines = ["```x"] * 20_000 + ["```"]
    start = time.process_time()
    assert req.fence_spans(lines) == [(0, 20_000)]
    assert req.hidden_lines(lines)[1] == [(0, 20_000)]
    assert time.process_time() - start < 2


def test_long_openers_above_short_closers_are_fast():
    # No closer is long enough: an opener that passed over all 20,000 would be quadratic.
    # Dropping the closers a nearer one always beats is what stops that, and changes no result.
    lines = ["````x"] * 20_000 + ["```"] * 20_000
    pairs = [(i, i + 1) for i in range(20_000, 40_000, 2)]
    start = time.process_time()
    spans, fences = req.fence_spans(lines), req.hidden_lines(lines)[1]
    spent = time.process_time() - start
    assert spans == fences == pairs
    assert spent < 2


def test_the_readers_agree():
    # Each reader with its own FENCE_RE and its own line splitting. The text holds
    # nothing the two split differently on purpose (a lone CR, U+2028, a byte-order
    # mark), and no `<!--`: only the requirements reader hides comments.
    rng = random.Random(112)
    pool = POOL + ["- [ ] n", "- FR-1: a"] * 4
    fenced = 0
    for _ in range(5000):
        text = rng.choice(["\n", "\r\n"]).join(rng.choice(pool) for _ in range(rng.randint(0, 12)))
        lines = req.split_lines(text)
        spans = {k for i, j in req.fence_spans(lines) for k in range(i, j + 1)}
        # Sets of line numbers: after a final newline only split_lines yields one more, empty, line.
        hidden = {k for k, hides in enumerate(req.hidden_lines(lines)[0]) if hides}
        code = {k for k, is_code in enumerate(wbs_history._code_lines(text.splitlines())) if is_code}
        assert spans == hidden == code, repr(text)
        fenced += bool(spans)
    assert fenced >= 1000
