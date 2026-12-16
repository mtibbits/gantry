"""Requirements files: the eight layers, the ID grammar and the reader (#15).

A requirement ID is `<namespace>:<code>-<n>` (`gantry:FR-12`), a strict subset
of the `<namespace>:<id>` shape mtibbits/devagent#888 checks in `satisfies:`.
A requirements file is Markdown; a requirement is an unordered list item whose
text starts with a bare ID and a colon (`- FR-12: <text>`). Lines in fences and
block HTML comments are hidden. A requirement may hold one `Threshold:` and one
`Objective:` statement, a list item directly under it (#79). Every other line is
prose, except an ID-shaped item that is not a requirement (one after a `>` or a
no-break space included), a statement-shaped item that is not a statement, or an
HTML comment the reader does not hide, which is reported.
The module has its own meta-block reader and fence pairing, sharing no parsing
code with gantry/model.py or a WBS.md reader; its report order is gantry.model's
report_key. docs/requirements-format.md states the rules.
"""

import re
from dataclasses import dataclass
from itertools import chain
from typing import Callable, Iterable, Iterator, NamedTuple

# DEFAULT_BR_NAMESPACE is re-exported: its one home is gantry.config.
from gantry.config import DEFAULT_BR_NAMESPACE, ID_TOKEN_RE, quoted
from gantry.model import report_key
from gantry.roots import BOM, read_utf8_confined
from gantry.sites import SiteWarning, shown

# After Wiegers & Beatty: business requirement, business rule, use case,
# system requirement, functional requirement, quality attribute, external
# interface, constraint.
LAYERS = ("BR", "BRule", "UC", "SR", "FR", "QA", "EI", "CON")
PROJECT_LAYERS = frozenset(LAYERS) - {"BR"}  # how project files are read
MAX_DIGITS = 9  # operator decision Q1
_CODES = "|".join(sorted(LAYERS, key=len, reverse=True))
ID_RE = re.compile(
    rf"(?:(?P<namespace>{ID_TOKEN_RE.pattern}):)?"
    rf"(?P<code>{_CODES})-(?P<number>[1-9][0-9]{{0,{MAX_DIGITS - 1}}})"
)  # always fullmatch; case-sensitive

REPORT_KINDS = ("unreadable", "malformed_item", "malformed_meta", "malformed_link", "malformed_comment",
                "misplaced", "duplicate_id", "undefined_link", "refines_cycle")
_by_line = report_key(REPORT_KINDS)

# The line grammar. Every pattern is anchored, so each is linear on a long line.
ITEM_RE = re.compile(r"(?P<indent>[ \t]*)(?P<marker>[-*+]|[0-9]{1,9}[.)])(?:[ \t]+(?P<rest>.*)|)")  # fullmatch
CANDIDATE_RE = re.compile(  # .match on an item's rest
    r"(?P<open>[*_`~]*)"
    rf"(?:(?P<namespace>{ID_TOKEN_RE.pattern}):)?"
    r"(?P<code>[A-Za-z]+)(?P<dash>-?)(?P<digits>[0-9]+)(?P<suffix>[A-Za-z]*)"
    r"(?P<close>[*_`~ \t]*):"
)
# A Threshold: or Objective: statement (#79), exact case: .match on an item's rest.
STATEMENT_RE = re.compile(r"(?P<word>Threshold|Objective):")
BREAK_RE = re.compile(r"[ \t]*([-*_])(?:[ \t]*\1){2,}[ \t]*")  # fullmatch: a thematic break, not a list item
HEADING_START_RE = re.compile(r"[ \t]*#{1,6}(?:[ \t]|$)")  # match, at most 3 columns in: an ATX heading
HTML_START_RE = re.compile(r"[ \t]*</?[A-Za-z]")  # match, at most 3 columns in: an HTML block may start
FENCE_RE = re.compile(r"[ \t]*(?P<run>`{3,}|~{3,})(?P<info>.*)")  # fullmatch
LEAD_RE = re.compile(r"[\s>]*")  # .match: quote markers and Unicode whitespace before an item's marker
STEP_RE = re.compile(r"(?P<lead>[\s>]*)(?P<marker>[-*+]|[0-9]{1,9}[.)])[ \t]+")  # .match: one more marker
NEAR_RE = re.compile(r"^[ \t]*(?:>|[^\S \t\r\n])", re.M)  # .search: a line near_item may report
BLOCK_RE = re.compile(r"\{[ \t]*[A-Za-z_][A-Za-z0-9_]*[ \t]*:[^{}]*\}")  # finditer
_OPENER_RE = re.compile(r"\{[ \t]*[A-Za-z_][A-Za-z0-9_]*[ \t]*:")  # a block's start, closed or not
_KEY_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# Comment messages: never "the rest of the file", since a portfolio BR section is a slice.
UNCLOSED = "an HTML comment with no closing '-->' hides every line after it"
LEAKED = "an HTML comment whose list item ends before its '-->' hides every line after it"
INLINE = "an HTML comment inside the text; it stays in the text and hides nothing: put it on its own line"
BEFORE_ID = "an HTML comment before the ID; the item is not read: put the comment on its own line"
START = ("an HTML comment that starts a list item and does not close on its line; "
         "it hides nothing: put the comment on its own line")
MALFORMED_LIST = "a malformed list, with text after its ']'; it is not read"
BARE_CR = ("a carriage return (CR) with no line feed after it: lines end only at LF or CRLF, "
           "so the rest of this line is not read")

_WHY = {
    "ordered": "an ordered list item (a requirement uses -, * or +)",
    "marks": "marks around the ID (write it plain)",
    "namespace": "a namespace (a requirement is defined with a bare ID)",
    "space": "a space before the colon",
    "code": "{code!r} is not a layer code (" + ", ".join(LAYERS) + ")",
    "dash": "no '-' between the code and the number",
    "number": "the number {digits!r} is not a positive integer without a leading zero",
    "long": "the number has more than 9 digits",
    "suffix": "letters after the number",
    "nested": "requirements are not nested",
    "quote": "inside a block quote",
    "indent": "indented with {char} (only spaces and tabs indent a list item)",
    "second_statement": "a second {word}: statement",
    "stray_statement": "a statement not directly under a requirement",
}


class ReqId(NamedTuple):
    namespace: str
    code: str
    number: int

    def __str__(self):
        return f"{self.namespace}:{self.code}-{self.number}"


@dataclass(frozen=True)
class ReportEntry:  # requirements' own; never gantry.model's
    source: str
    line: int | None  # None: the whole file
    kind: str
    message: str


@dataclass(frozen=True)
class Requirement:
    id: ReqId
    layer: str
    text: str
    refines: ReqId | None
    needs: list[ReqId]
    source: str
    line: int
    threshold: str | None = None  # the Threshold: statement (#79); "" when empty
    objective: str | None = None  # the Objective: statement


@dataclass(frozen=True)
class RequirementSet:
    namespace: str
    requirements: dict[str, Requirement]  # keyed str(id), in file order
    report: list[ReportEntry]  # sorted: line None first, then line, then REPORT_KINDS order
    readable: bool  # False: the file could not be read (its one entry says why)


def parse_id(text: str, default_namespace: str | None = None) -> ReqId | None:
    """The ReqId `text` names, or None. A bare ID takes `default_namespace`."""
    m = ID_RE.fullmatch(text)
    if m is None:
        return None
    namespace = m["namespace"]
    if namespace is None:
        if default_namespace is None or not ID_TOKEN_RE.fullmatch(default_namespace):
            return None
        namespace = default_namespace
    # At most MAX_DIGITS digits: int() never meets a long run.
    return ReqId(namespace, m["code"], int(m["number"]))


# --- the reader ----------------------------------------------------------------


def _check_args(namespace, layers, br_namespace):
    """Raise ValueError on a caller's mistake; the text never raises."""
    for name, value in (("namespace", namespace), ("br_namespace", br_namespace)):
        if not isinstance(value, str) or not ID_TOKEN_RE.fullmatch(value):
            raise ValueError(f"{name} {value!r} does not match {ID_TOKEN_RE.pattern}")
    unknown = set(layers) - set(LAYERS)
    if unknown:
        raise ValueError(f"layers holds codes that are not layers: {sorted(unknown)}")


def _width(line):
    """The width of a line's leading spaces and tabs, a tab counting as four."""
    return len(line[: len(line) - len(line.lstrip(" \t"))].expandtabs(4))


def _is_break(line):
    """Whether `line` is a thematic break (`* * *`, `- - -`), never a list item."""
    return BREAK_RE.fullmatch(line) is not None and _width(line) <= 3


def _closer(lines, i, no_closer):
    """The index of the line that closes a fence opened on line i, or None."""
    m = FENCE_RE.fullmatch(lines[i])
    if m is None:
        return None
    run = m["run"]
    char = run[0]
    if char == "`" and "`" in m["info"]:
        return None
    if len(run) >= no_closer.get(char, float("inf")):
        return None  # a shorter run of this character already found no closer
    for j in range(i + 1, len(lines)):
        c = FENCE_RE.fullmatch(lines[j])
        if c and c["run"][0] == char and len(c["run"]) >= len(run) and c["info"].strip() == "":
            return j
    no_closer[char] = len(run)
    return None


def fence_spans(lines) -> list[tuple[int, int]]:
    """The (opener, closer) index pairs of the fenced blocks, 0-based, in order,
    pairing fences only. An opener with no closer is plain text, so it never
    hides the rest of the file. The reader and the portfolio file's reader pair
    fences together with HTML comments, in document order (_scan, hidden_lines);
    this fence-only pairing is kept for callers that show a file's blocks."""
    spans = []
    no_closer = {}
    i = 0
    while i < len(lines):
        j = _closer(lines, i, no_closer)
        if j is None:
            i += 1
        else:
            spans.append((i, j))
            i = j + 1
    return spans


def _content_column(line, m):
    """The column an item's text starts at, a tab counting as four. For an
    empty item, or text five or more columns past the marker (code on the
    page), it is one past the marker."""
    after = len(line[: m.end("marker")].expandtabs(4)) + 1
    rest = m["rest"]
    if rest is None or not rest.strip() or _text_is_code(line, m):
        return after
    return len(line[: m.start("rest")].expandtabs(4))


def _text_is_code(line, m):
    """Whether an item's text starts five or more columns past its marker,
    which a page shows as indented code."""
    after = len(line[: m.end("marker")].expandtabs(4)) + 1
    return m["rest"] is not None and len(line[: m.start("rest")].expandtabs(4)) - after >= 4


class _Layout(NamedTuple):
    hidden: list  # bool per line: fenced or commented
    skip: list  # bool per line: a comment line a requirement's text joins across
    nested: list  # bool per line: an item inside an enclosing list item
    comment: tuple | None  # (index, message): the comment that hides every line after it
    fences: list  # (opener, closer) index pairs, paired in document order
    listed: list  # bool per line: an item a page shows as a list item, not text or code
    raw: list  # bool per line: after an unclosed fence opener in an open item (code on a page)


def _scan(lines):
    """The layout of `lines`, read once from the top so that fences and
    comments pair in document order. docs/requirements-format.md states the
    rules."""
    n = len(lines)
    hidden, skip, nested, listed, raw, fences = [False] * n, [False] * n, [False] * n, [False] * n, [False] * n, []
    # The content column of the outermost open list item. A block comment (at
    # most 3 columns in) never sits in a nested item (content column at least
    # 4), so this one integer bounds it.
    open_col = None
    empty = False  # the outermost open item is empty, and no line has followed it yet
    # Only an item on a line that surely starts a list encloses: not one that continues paragraph
    # text outside every enclosing item, nor one inside an HTML block (a `<tag` line up to a blank
    # line). Such a line still bounds its text and its comments' skipped lines, but no comment
    # leaks from it: on a page there is no list item to end.
    para = html = encloses = False
    unclosed = False  # an unclosed fence opener in the open item: a page shows code to the item's end
    doubt = False  # a fence a page may pair differently: from there on no block comment, and no item encloses
    shifted = False  # a comment hid a fence marker: an opener 4+ columns in (code on a page) is not paired
    head = keep = None  # HEAD's fence-only hiding, and the open fence's share of it when that fence is doubtful
    lazy = False  # the previous line may lazily continue an item the reader has ended
    no_closer = {}
    fence_end = -1  # the last line of the open fence
    opener = bound = leak = None  # the open comment's first line, the column a line must reach, and
    #                               that column again when an enclosing item bounds it (it may leak)
    for i, line in enumerate(lines):
        if opener is not None:  # inside a comment
            if line.strip() and bound is not None and _width(line) < bound:
                if leak is not None:
                    hidden[i:] = [True] * (n - i)
                    return _Layout(hidden, skip, nested, (opener, LEAKED), fences, listed, raw)
                bound = open_col = None  # a line that encloses nothing ends here; its comment runs on
            hidden[i] = True
            skip[i] = bound is not None
            if FENCE_RE.fullmatch(line):
                doubt = shifted = True  # a hidden fence marker: later fences may pair differently from HEAD
            if "-->" in line:
                opener = None
            continue
        if not line.strip():
            hidden[i] = i <= fence_end and (keep is None or keep[i])
            raw[i] = unclosed
            lazy = False
            para = html = False
            if empty:  # an item starts with at most one blank line: an empty one ends here
                open_col, empty = None, False
            continue
        cleared = open_col is not None and _width(line) < open_col
        if cleared:
            open_col = None
        if open_col is None:
            unclosed = False
        raw[i] = unclosed
        empty = False
        if i <= fence_end:
            hidden[i] = keep is None or keep[i]
            para = lazy = False
            continue
        # Under doubt, an opener 4+ columns past its container is code or text on a page: not paired.
        far = shifted and _width(line) - (open_col or 0) >= 4
        j = None if far else _closer(lines, i, no_closer)
        if j is not None:
            base = open_col or 0
            keep = None
            # A page may pair this fence differently: indented 4+ past its container, a closer
            # outdented below its item, an item that ends inside it, or opened after a lazy line.
            if (_width(line) - base >= 4 or _width(lines[j]) - base >= 4 or lazy
                    or (open_col is not None and (_width(lines[j]) < open_col or any(
                        lines[k].strip() and _width(lines[k]) < open_col for k in range(i + 1, j))))):
                doubt = True  # from here on, no block comment: the reader keeps what HEAD read
                if head is None:
                    head = [False] * n
                    for a, b in fence_spans(lines):
                        head[a : b + 1] = [True] * (b + 1 - a)
                keep = head  # a doubtful fence hides only the lines HEAD's fences hid
            fences.append((i, j))
            fence_end = j
            hidden[i] = keep is None or keep[i]
            para = lazy = False
            continue
        f = FENCE_RE.fullmatch(line)
        if f is not None and open_col is not None and not (f["run"][0] == "`" and "`" in f["info"]):
            unclosed = True  # no closer: a page shows code to the item's end; the reader reads it as text
            continue
        body = line.lstrip(" \t")
        # Inside an HTML block, or after an unclosed or doubtful fence, a `<!--` line is content.
        if body.startswith("<!--") and _width(line) <= 3 and not (html or unclosed or doubt):
            hidden[i] = True
            para = False
            skip[i] = open_col is not None
            if _comment_end(body) == -1:
                opener, bound = i, open_col
                leak = open_col if encloses else None
            continue
        m = ITEM_RE.fullmatch(line)
        if m is None or _is_break(line):
            if _width(line) <= 3 and HTML_START_RE.match(line):
                html = True
            # Text outside every enclosing item is a paragraph a list-shaped line may only continue.
            para = (m is None and (open_col is None or not encloses)
                    and not (_width(line) <= 3 and (HEADING_START_RE.match(line) or BREAK_RE.fullmatch(line))))
            lazy = para and (cleared or lazy)  # text that ended an item may be its lazy continuation
            continue
        nested[i] = open_col is not None and encloses
        if open_col is None:
            open_col = _content_column(line, m)
            encloses = not (para or html or doubt)
            empty = m["rest"] is None or not m["rest"].strip()
        listed[i] = encloses and not unclosed
    return _Layout(hidden, skip, nested, None if opener is None else (opener, UNCLOSED), fences, listed, raw)


def hidden_lines(lines):
    """(hidden, fences, comment): which lines a fence or a block HTML comment
    hides; the fence (opener, closer) index pairs; and the (index, message) of a
    comment that hides every line after it, or None. All are read in document
    order as the reader reads them. The portfolio file's reader finds its
    sections with it."""
    layout = _scan(lines)
    return layout.hidden, layout.fences, layout.comment


def _opens_comment(rest):
    """Whether an item's text starts with a `<!--` that does not close on its line."""
    return rest is not None and rest.startswith("<!--") and _comment_end(rest) == -1


def _comment_end(text):
    """Where the `-->` closing the `<!--` that starts `text` begins, or -1.
    The search starts inside the opener, so `<!-->` closes."""
    return text.find("-->", 2)


def _comment_outside_code(text):
    """Whether a `<!--` in `text` lies outside every backtick code span. A span
    runs from a run of n backticks to the next run of exactly n; a run with no
    partner is literal. Linear: each run's partner comes from one right-to-left
    pass."""
    if "<!--" not in text:
        return False
    runs = [(m.start(), m.end()) for m in re.finditer(r"`+", text)]
    partner, last = [None] * len(runs), {}
    for k in range(len(runs) - 1, -1, -1):
        width = runs[k][1] - runs[k][0]
        partner[k] = last.get(width)
        last[width] = k
    pos = k = 0
    while k < len(runs):
        if partner[k] is None:
            k += 1
            continue
        if "<!--" in text[pos : runs[k][0]]:
            return True
        pos = runs[partner[k]][1]
        k = partner[k] + 1
    return "<!--" in text[pos:]


def _reasons(marker, c, nested):
    """Why an ID-shaped item is not a requirement, in the documented order."""
    why = []
    if marker not in ("-", "*", "+"):
        why.append(_WHY["ordered"])
    if any(ch in "*_`~" for ch in c["open"] + c["close"]):
        why.append(_WHY["marks"])
    if c["namespace"] is not None:
        why.append(_WHY["namespace"])
    if " " in c["close"] or "\t" in c["close"]:
        why.append(_WHY["space"])
    if c["code"] not in LAYERS:
        why.append(_WHY["code"].format(code=c["code"]))
    if not c["dash"]:
        why.append(_WHY["dash"])
    if c["digits"].startswith("0"):
        why.append(_WHY["number"].format(digits=c["digits"]))
    if len(c["digits"]) > MAX_DIGITS:
        why.append(_WHY["long"])
    if c["suffix"]:
        why.append(_WHY["suffix"])
    if nested:
        why.append(_WHY["nested"])
    return why


def _statement_word(rest):
    """`Threshold` or `Objective` when an item's text starts a statement, else
    None. An ID-shaped item is a candidate first, never a statement."""
    if rest is None or CANDIDATE_RE.match(rest):
        return None
    s = STATEMENT_RE.match(rest)
    return None if s is None else s["word"]


def _joined(parts):
    return " ".join(part for part in parts if part)


def _line_ends(parts, start=0):
    """The offsets in _joined(parts), shifted by `start`, where each non-empty part ends."""
    ends, at = set(), start
    for part in parts:
        if part:
            at += len(part)
            ends.add(at)
            at += 1  # the joining space
    return ends


def _ending_block(text):
    """The meta block that ends `text`, or None."""
    last = None
    for m in BLOCK_RE.finditer(text):
        last = m
    return last if last is not None and last.end() == len(text) else None


def _split(body, sep):
    """`body` split at `sep` outside [...] and quotes; None if a [ or quote is unclosed."""
    parts, current, depth, quote = [], [], 0, None
    for ch in body:
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth < 0:
                return None
        elif ch == sep and depth == 0:
            parts.append("".join(current))
            current = []
            continue
        current.append(ch)
    if quote or depth:
        return None
    parts.append("".join(current))
    return parts


def _unquote(item):
    item = item.strip()
    if len(item) >= 2 and item[0] == item[-1] and item[0] in "'\"":
        return item[1:-1]
    return item


def _block_entries(block):
    """([(key, value)], None) from a meta block, a value being a str, a list
    of str, or None for a malformed list; or (None, why) when the block cannot
    be read."""
    parts = _split(block[1:-1], ",")
    if parts is None:
        return None, "an unclosed [ or quote"
    entries = []
    for entry in parts:
        if not entry.strip():
            continue  # a trailing comma's empty entry: devagent skips it too
        key, colon, value = entry.partition(":")
        key = key.strip()
        if not colon or not _KEY_RE.fullmatch(key):
            return None, "an entry with no key"
        value = value.strip()
        if value.startswith("["):
            # Brackets are balanced here (_split above), so a list whose items cannot be
            # split, or a value not ending at its ']', has text after the list's ']'.
            items = _split(value[1:-1], ",") if value.endswith("]") else None
            if items is None:
                entries.append((key, None))
                continue
            items = [_unquote(item) for item in items]
            entries.append((key, [item for item in items if item]))
        else:
            entries.append((key, _unquote(value)))
    return entries, None


def link_targets(r: Requirement) -> Iterator[tuple[str, ReqId]]:
    """("refines", target) when `r` refines one, then ("needs", target) for each, in order."""
    if r.refines is not None:
        yield "refines", r.refines
    for t in r.needs:
        yield "needs", t


def undefined_links(reqs: Iterable[Requirement], resolve: Callable[[Requirement, ReqId], str | None]
                    ) -> Iterator[tuple[Requirement, str, ReqId, str]]:
    """(r, key, target, why) for each link target `resolve` gives a reason for (None: nothing
    to report), in requirement order, then link_targets order."""
    for r in reqs:
        for key, t in link_targets(r):
            why = resolve(r, t)
            if why is not None:
                yield r, key, t, why


def refines_cycles(reqs: dict[str, Requirement], resolve: Callable[[ReqId], str | None],
                   order: Callable[[str], object]) -> list[list[str]]:
    """Each refines: cycle among `reqs` once, as its keys, rotated to start at the member with the
    least `order`, in the order a walk of `reqs` in dict order reaches them. `resolve` gives the key a
    target names when the walk follows it; None, or a key not in `reqs`, ends the path. Each
    requirement refines at most one other, so each is visited once."""

    def follow(key):
        t = reqs[key].refines
        nxt = None if t is None else resolve(t)
        return nxt if nxt in reqs else None

    cycles = []
    state = {}  # key -> "path" while on the current walk, then "done"
    for start in reqs:
        path, node = [], start
        while node is not None and node not in state:
            state[node] = "path"
            path.append(node)
            node = follow(node)
        if node is not None and state[node] == "path":
            cycle = path[path.index(node) :]
            first = cycle.index(min(cycle, key=order))
            cycles.append(cycle[first:] + cycle[:first])
        for key in path:
            state[key] = "done"
    return cycles


class _Reader:
    def __init__(self, namespace, source, first_line, layers, br_namespace):
        self.namespace = namespace
        self.source = source
        self.first_line = first_line
        self.layers = layers
        self.br_namespace = br_namespace
        self.requirements = {}
        self.report = []
        self.near = False  # whether any line may be a near item (parse_requirements)

    def add(self, line, kind, message):
        self.report.append(ReportEntry(self.source, line, kind, message))

    def candidate(self, line, m, nested, reasons=()):
        """Report an ID-shaped item that is not a requirement; return the
        candidate match when it is one. `reasons` holds those found before the marker."""
        rest = m["rest"]
        c = CANDIDATE_RE.match(rest) if rest is not None else None
        if c is None:
            if rest is not None:
                self.inner(line, rest, reasons)
            return None  # prose
        why = [*reasons, *_reasons(m["marker"], c, nested)]
        if why:
            self.add(line, "malformed_item", f"{rest[: c.end()]!r} is not a requirement: {'; '.join(why)}")
            return None
        return c

    def inner(self, line, text, reasons):
        """Report a candidate that starts on another list item's line, after the item's own
        marker (`- - FR-1:`, `- > - FR-1:`): a page shows it nested, never at the top level.
        The markers, quote markers and whitespace before it are walked once, left to right."""
        quote, odd, marker, pos = False, None, None, 0
        while (s := STEP_RE.match(text, pos)) is not None:
            quote = quote or ">" in s["lead"]
            if odd is None:
                odd = next((ch for ch in s["lead"] if ch.isspace() and ch not in " \t"), None)
            marker, pos = s["marker"], s.end()
        c = CANDIDATE_RE.match(text, pos) if marker is not None else None
        if c is None:
            return
        why = list(reasons)
        if quote and _WHY["quote"] not in why:
            why.append(_WHY["quote"])
        if odd is not None and not any(w.startswith("indented with") for w in why):
            why.append(_WHY["indent"].format(char=f"U+{ord(odd):04X}"))
        why += _reasons(marker, c, not why)  # nested in the outer item, unless a quote or indent is the cause
        self.add(line, "malformed_item", f"{text[pos : c.end()]!r} is not a requirement: {'; '.join(why)}")

    def near_item(self, line, text):
        """Report a line that is an item after a quote marker, or after whitespace other
        than a space or tab: never a top-level list item, so it is never read."""
        first = text.lstrip(" \t")[:1]
        if not first or not (first == ">" or first.isspace()):
            return  # the common case, without the regex
        lead = LEAD_RE.match(text).group()
        m = ITEM_RE.fullmatch(text, len(lead))
        if m is None:
            return
        why = []
        if ">" in lead:
            why.append(_WHY["quote"])
        odd = next((ch for ch in lead if ch.isspace() and ch not in " \t"), None)
        if odd is not None:
            why.append(_WHY["indent"].format(char=f"U+{ord(odd):04X}"))
        self.candidate(line, m, False, why)  # the quote or the indent is the cause, not nesting

    def item(self, index, m, continuation, nested, listed, raw):
        """Read the item on line `index`. `listed` and `raw` are _scan's per-line flags: a
        START report needs a list item, and a line after an unclosed fence is code on a page."""
        line = self.first_line + index
        openers = set()  # nested items that start with an unclosed <!--: START or nothing, never INLINE
        lines = []  # (k, text, its item match or None, the statement word it starts or None)
        for k, text in continuation:
            sub = ITEM_RE.fullmatch(text)
            lines.append((k, text, sub, None if sub is None or raw[k] else _statement_word(sub["rest"])))
            if sub is None:
                if self.near:
                    self.near_item(self.first_line + k, text)
            else:
                self.candidate(self.first_line + k, sub, nested=True)
                if _opens_comment(sub["rest"]):
                    if listed[k] and not _text_is_code(text, sub):
                        self.add(self.first_line + k, "malformed_comment", START)
                    openers.add(k)
        rest = m["rest"]
        if _opens_comment(rest):
            # Not when a page shows the line as code: text past the marker, or 4 in with no item around it.
            if listed[index] and not (_text_is_code(m.string, m) or (not nested and _width(m["indent"]) >= 4)):
                self.add(line, "malformed_comment", START)
        elif rest is not None and rest.startswith("<!--"):
            k = _comment_end(rest)
            if k != -1 and CANDIDATE_RE.match(rest[k + 3 :].lstrip(" \t")):
                self.add(line, "malformed_comment", BEFORE_ID)
                return
        c = self.candidate(line, m, nested=nested)
        if c is None:
            # Not stored: no statement under it, nor the item itself, is directly under a requirement.
            word = None if raw[index] else _statement_word(rest)
            if word is not None:
                self.stray(line, word)
            for k, _, _, word in lines:
                if word is not None:
                    self.stray(self.first_line + k, word)
            return
        rid = ReqId(self.namespace, c["code"], int(c["digits"]))  # _reasons found no fault
        # A misplaced or duplicate item is dropped before its block is read.
        if rid.code not in self.layers:
            allowed = ", ".join(code for code in LAYERS if code in self.layers)
            self.add(line, "misplaced", f"{rid} is a {rid.code} item, a layer this file does not hold ({allowed})")
            return
        first = self.requirements.get(str(rid))
        if first is not None:
            self.add(line, "duplicate_id",
                     f"{rid} is also defined on line {first.line}; the first definition is kept")
            return
        tail = rest[c.end() :]
        parts = ((self.first_line + k, t) for k, t in continuation if k not in openers and not raw[k])
        for at, part in chain([(line, tail)], parts):
            if _comment_outside_code(part):
                self.add(at, "malformed_comment", INLINE)
                break
        own, after, statements = self.statements(lines)
        # The block closes the first line, or else the own text: the text before the first
        # nested item. A block after a nested item, or in a statement, is not read.
        # When a block is read, any other block that ends a line of the text is a second block;
        # `ends` holds the offsets in `text` where a line ends.
        head = tail.strip()
        block = _ending_block(head)
        if block is not None:
            head = head[: block.start()].rstrip()
            text = _joined([head, *own, *after])
            ends = _line_ends([head, *own, *after])
        else:
            own_text = _joined([head, *own])
            block = _ending_block(own_text)
            ends = set()
            if block is not None:
                # Line ends of the own text before the block is cut, the cut text's new end included.
                cut = own_text[: block.start()].rstrip()
                ends = {e for e in _line_ends([head, *own]) if e <= len(cut)} | {len(cut)}
                ends |= _line_ends(after, len(cut) + 1 if cut else 0)
                own_text = cut
            text = _joined([own_text, *after])
        threshold, objective = statements.get("Threshold"), statements.get("Objective")
        broken = False
        for n, part in enumerate((text, threshold, objective)):
            if part is None:
                continue
            starts = set()
            for other in BLOCK_RE.finditer(part):
                starts.add(other.start())
                if n == 0 and block is not None and other.end() in ends:
                    self.add(line, "malformed_meta",
                             "a second meta block on one item; it stays in the text and is not read")
                else:
                    self.add(line, "malformed_meta",
                             "a meta block inside the text; it stays in the text and is not read")
            # A block opener no match consumed has no closing brace, or holds one: once per item.
            # A block's body holds no brace, so a consumed opener is always a block's start.
            for opener in _OPENER_RE.finditer(part):
                if not broken and opener.start() not in starts:
                    self.add(line, "malformed_meta", f"the meta block starting {opener.group(0)!r} cannot be "
                                                     "read: an unclosed or nested brace")
                    broken = True
        refines, needs = self.links(line, rid, block)
        self.requirements[str(rid)] = Requirement(rid, rid.code, text, refines, needs, self.source, line,
                                                  threshold, objective)

    def stray(self, line, word, reason=_WHY["stray_statement"]):
        self.add(line, "malformed_item", f"{word + ':'!r} is not read: {reason}")

    def statements(self, lines):
        """(own, after, statements) from a requirement's continuation `lines`, item()'s: the own text
        before the first nested item, the other text after it in file order, and
        {word: text} for the first Threshold: and Objective: statement. A first-level
        item is a nested item not inside an earlier one; a line is inside one while
        indented deeper than its marker, and a line that is not an item continues it
        (as a page continues its paragraph). docs/requirements-format.md states the rules."""
        own, after, found = [], [], {}
        width = None  # the marker width of the open first-level item
        into = after  # where the open first-level item's lines go
        for k, text, sub, word in lines:
            if width is not None and (sub is None or _width(text) > width):
                if word is not None:
                    self.stray(self.first_line + k, word)
                into.append(text.strip())
                continue
            if sub is None:
                own.append(text.strip())
                continue
            width, into = _width(text), after
            if word is not None and sub["marker"] not in ("-", "*", "+"):
                self.stray(self.first_line + k, word)
            elif word in found:
                self.stray(self.first_line + k, word,
                           _WHY["second_statement"].format(word=word) + "; it stays in the text")
            elif word is not None:
                found[word] = into = [sub["rest"][len(word) + 1 :].strip()]
                continue
            after.append(text.strip())
        return own, after, {key: _joined(body) for key, body in found.items()}

    def links(self, line, rid, block):
        """(refines, needs) read from an item's meta block."""
        refines, needs = None, []
        if block is None:
            return refines, needs
        entries, why = _block_entries(block.group(0))
        if why is not None:
            self.add(line, "malformed_meta", f"the meta block {block.group(0)!r} cannot be read: {why}")
            return refines, needs
        read = {}  # key -> whether its first value was read
        for key, value in entries:
            if key not in ("refines", "needs"):
                self.add(line, "malformed_meta",
                         f"unknown key {key!r} in the meta block (a requirement's keys are refines and needs)")
                continue
            if key in read:
                outcome = "the first is kept" if read[key] else "the first is not read, so neither is"
                self.add(line, "malformed_meta", f"key {key!r} is repeated in the meta block; {outcome}")
                continue
            read[key] = False
            if key == "refines":
                if value is None:
                    self.add(line, "malformed_meta", f"{key}: {MALFORMED_LIST}")
                elif isinstance(value, list):
                    self.add(line, "malformed_meta", "refines: takes one target, not a list; it is not read")
                else:
                    refines = self.target(line, key, value)
                    read[key] = refines is not None
            else:
                targets = value if isinstance(value, list) else [value]
                if rid.code != "UC":
                    self.add(line, "misplaced", f"needs: on {rid}, which is not a use case; it is not read")
                elif value is None:
                    self.add(line, "malformed_meta", f"{key}: {MALFORMED_LIST}")
                elif not targets:
                    self.add(line, "malformed_meta", "needs: [] names no target")
                else:
                    needs = [t for t in (self.target(line, key, v) for v in targets) if t is not None]
                    read[key] = bool(needs)  # a partly read list is still kept
        return refines, needs

    def target(self, line, key, value):
        """A link target as a ReqId, or None (reported) when it cannot be read."""
        t = parse_id(value, self.namespace)
        if t is None:
            self.add(line, "malformed_link", f"{key}: {value!r} is not a requirement ID")
            return None
        if t.namespace == self.br_namespace and self.namespace != self.br_namespace:
            self.add(line, "misplaced", f"{key}: {t} is in the installation namespace {quoted(self.br_namespace)}, "
                                        "which only the portfolio file may link to; it is not read")
            return None
        return t

    def own(self, t):
        """`t`'s key when it names a requirement of this file's namespace, else None."""
        return str(t) if t is not None and t.namespace == self.namespace else None

    def check_links(self):
        """Report own-namespace targets that are undefined. Another site's
        targets are returned unresolved, for the cross-file reader."""
        def resolve(_r, t):
            own = self.own(t)
            return "is not defined in this file" if own is not None and own not in self.requirements else None

        for r, key, t, why in undefined_links(self.requirements.values(), resolve):
            self.add(r.line, "undefined_link", f"{key}: {t} {why}")

    def check_cycles(self):
        """Report each refines: cycle once, at its earliest-line member. Each
        requirement refines at most one other: walk the paths in file order."""
        reqs = self.requirements
        for cycle in refines_cycles(reqs, self.own, lambda k: reqs[k].line):
            head = reqs[cycle[0]]
            if len(cycle) == 1:
                self.add(head.line, "refines_cycle", f"{head.id} refines itself")
            else:
                self.add(head.line, "refines_cycle", "refines cycle: " + " -> ".join(cycle + cycle[:1]))

    def result(self):
        self.check_links()
        self.check_cycles()
        self.report.sort(key=_by_line)
        return RequirementSet(self.namespace, self.requirements, self.report, readable=True)


def split_lines(text):
    """A text's lines, split at each LF with a trailing CR removed: never
    splitlines(), which also breaks at U+2028 and others. A leading byte-order
    mark is skipped, also when a caller passes a file's first section."""
    text = text.removeprefix(BOM)
    return [line[:-1] if line.endswith("\r") else line for line in text.split("\n")]


# The sentence for each roots.Unread kind, the same for every {label} reader.
UNREAD_REASONS = {
    "missing": "{label} does not exist",
    "error": "cannot read {label}: {detail}",
    "not_file": "{label} is not a file",
    "not_utf8": "{label} is not valid UTF-8 at byte {detail}",
    "too_large": "{label} is larger than {detail} bytes",
}


def read_utf8(roots, path, label, *, key, site=None, limit=None):
    """(text, None), or (None, reason) when the file at `path` cannot be read
    under `roots`, is not UTF-8, or is larger than `limit` bytes. `label` names
    the file in the reason ("the requirements file"); `key` names it in a
    refusal. The read is roots.read_utf8_confined's (#128); only the sentence
    is here."""
    text, unread = read_utf8_confined(roots, path, key=key, site=site, limit=limit)
    if unread is None:
        return text, None
    return None, UNREAD_REASONS[unread.kind].format(label=label, detail=unread.detail)


def parse_requirements(text, namespace, *, source, first_line=1, layers, br_namespace) -> RequirementSet:
    """Read a requirements file's text. `source` labels every requirement and
    report entry; `first_line` is the line of a larger file the text starts on.
    """
    _check_args(namespace, layers, br_namespace)
    reader = _Reader(namespace, source, first_line, frozenset(layers), br_namespace)
    lines = split_lines(text)
    # A CR with no LF after it (split_lines removed a CRLF's CR) cuts its line there: lines end
    # only at LF or CRLF, as every caller counts them. Cut before fences and comments pair.
    if "\r" in text.replace("\r\n", ""):
        for k, line in enumerate(lines):
            cr = line.find("\r")
            if cr != -1:
                lines[k] = line[:cr]
                if line[cr:].strip():
                    reader.add(first_line + k, "malformed_item", BARE_CR)
    hidden, skip, nested, comment, _, listed, raw = _scan(lines)
    if comment is not None:
        reader.add(first_line + comment[0], "malformed_comment", comment[1])
    # near_item looks for a line led by a '>' or whitespace other than a space or tab: when no
    # line is, the per-line check is skipped.
    reader.near = NEAR_RE.search(text.removeprefix(BOM)) is not None
    i = 0
    while i < len(lines):
        m = None if hidden[i] else ITEM_RE.fullmatch(lines[i])
        if m is not None and m["marker"] in "-*" and _is_break(lines[i]):
            m = None  # a thematic break is not an item, so the lines indented after it are not its text
        if m is None:
            if reader.near and not hidden[i]:
                reader.near_item(first_line + i, lines[i])
            i += 1
            continue
        # The item's text runs on through lines indented deeper than its marker,
        # and across the comment lines inside it.
        indent = _width(m["indent"])
        floor = indent + 1  # after a blank line inside a comment, a page keeps only lines at the content column
        end = i + 1
        while end < len(lines) and (skip[end] or (not hidden[end] and lines[end].strip()
                                                  and _width(lines[end]) >= floor)):
            if skip[end] and not lines[end].strip():
                floor = max(floor, _content_column(lines[i], m))
            end += 1
        continuation = [(k, lines[k]) for k in range(i + 1, end) if not skip[k]]
        reader.item(i, m, continuation, nested=nested[i], listed=listed, raw=raw)
        i = end
    return reader.result()


def read_requirements(roots, path, namespace, *, layers, br_namespace) -> RequirementSet:
    """Read a requirements file under `roots` as UTF-8; a file that cannot be
    read gives an empty set with one `unreadable` entry, never an exception."""
    _check_args(namespace, layers, br_namespace)
    source = str(path)
    key = f"site.{namespace}.requirements"

    def unreadable(reason):
        return RequirementSet(namespace, {}, [ReportEntry(source, None, "unreadable", reason)], readable=False)

    text, reason = read_utf8(roots, path, "the requirements file", key=key)
    if text is None:
        return unreadable(reason)
    return parse_requirements(text, namespace, source=source, first_line=1,
                              layers=layers, br_namespace=br_namespace)


# --- in the trace ----------------------------------------------------------------


def in_trace_sites(config, sites):
    """({site name: requirements path}, warnings) for the sites in the trace.

    A site is in the trace only when its `requirements` key is set. A site
    whose name is not a usable namespace (it equals br_namespace, or fails
    ID_TOKEN_RE) is still a site, but its key is not read and it is warned.
    """
    traced, warnings = {}, []
    br = config.requirements.br_namespace
    for site in sites:
        override = config.sites.get(site.name)
        path = override.requirements if override is not None else None
        if path is None:
            continue
        name = shown(site.name)
        prefix = f"{config.path}: key 'site.{name}.requirements' is not read: site {name}"
        if not ID_TOKEN_RE.fullmatch(site.name):
            why = f"{prefix}'s name does not match {ID_TOKEN_RE.pattern}, so it cannot be in the trace"
        elif site.name == br:
            why = (f"{prefix} has the name of the installation namespace (br_namespace = {quoted(br)}), "
                   "so it cannot be in the trace")
        else:
            traced[site.name] = path
            continue
        warnings.append(SiteWarning(f"site.{site.name}.requirements", why))
    return traced, warnings
