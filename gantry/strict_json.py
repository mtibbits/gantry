"""One strict JSON loader for the documents other programs write for Gantry (#278).

    loads(data) -> the parsed value

The bytes must be UTF-8 with no byte-order mark, nest at most JSON_DEPTH deep,
hold no NaN or Infinity, and use no key twice in one object. NotJson and
RepeatedKey are the only two refusals, and neither quotes the interpreter,
whose own texts differ by version and host. Each check runs in memory
proportional to the text, whatever its shape: a snapshot is up to 8 MB.
gantry.portfolio_json and gantry.live_snapshot read through it.
"""

import json
import re

# The deepest the JSON text may nest, counted before decoding: since Python 3.14
# the decoder's own limit is the C stack, so its verdict differs by host and
# version. A portfolio document nests about 7 deep; every decoder handles 100.
JSON_DEPTH = 100
# Why a file is not JSON, in Gantry's words: the interpreter's own text differs by version and host.
NOT_JSON = {
    "syntax": "syntax error at line {line} column {column}",
    "utf8": "not UTF-8 at byte {byte}",
    "number": "a number is too long",
    "depth": "nesting is too deep",
    "constant": "NaN or Infinity is not JSON",
}


class NotJson(ValueError):
    """The bytes are not strict JSON; `reason` is one of NOT_JSON's texts, filled."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class RepeatedKey(ValueError):
    """An object used `key` twice; `where` is that object's place, as in `$.sessions[3]`."""

    def __init__(self, where, key):
        super().__init__(where, key)
        self.where, self.key = where, key


class _Constant(Exception):
    """NaN, Infinity or -Infinity in the text."""


def _refuse_constant(name):
    raise _Constant(name)


class _Repeated(dict):
    """A JSON object that used a key twice; `key` is the first key it repeated."""

    __slots__ = ("key",)


def _pairs(pairs):
    """An object's pairs as a dict; a _Repeated one when a key came twice."""
    out, repeated = {}, None
    for key, value in pairs:
        if repeated is None and key in out:
            repeated = key
        out[key] = value
    if repeated is None:
        return out
    marked = _Repeated(out)
    marked.key = repeated
    return marked


def _first_repeat(doc):
    """(where, key) of the first object, in document order, that used a key twice, or None.

    It holds one iterator and one step per open container, and writes the path
    only for the object it returns: a path per child would hold a long key once
    for each item below it."""
    steps, walks = [], [iter([(None, doc)])]
    while walks:
        child = next(walks[-1], None)
        if child is None:
            walks.pop()
            if steps:
                steps.pop()
            continue
        step, value = child
        if isinstance(value, _Repeated):
            path = [*steps[1:], step] if steps else []
            return "$" + "".join(f"[{s}]" if isinstance(s, int) else f".{s}" for s in path), value.key
        if isinstance(value, dict):
            walks.append(iter(value.items()))
        elif isinstance(value, list):
            walks.append(iter(enumerate(value)))
        else:
            continue
        steps.append(step)
    return None


# An escape, a quote or a bracket. Flat on purpose: a pattern that matches a whole
# string keeps state per character, about 120 times the string's size (#278).
_TOKEN = re.compile(r'\\.|["\[\]{}]', re.DOTALL)


def _too_deep(text):
    """Whether the text nests deeper than JSON_DEPTH; brackets inside strings do not count."""
    depth, in_string = 0, False
    for match in _TOKEN.finditer(text):
        token = match.group()
        if token == '"':
            in_string = not in_string
        elif in_string:
            continue
        elif token in ("[", "{"):
            depth += 1
            if depth > JSON_DEPTH:
                return True
        elif token in ("]", "}"):
            depth -= 1
    return False


def loads(data: bytes):
    """The bytes as a parsed value; NotJson or RepeatedKey when they are refused."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise NotJson(NOT_JSON["utf8"].format(byte=e.start)) from None
    if _too_deep(text):
        raise NotJson(NOT_JSON["depth"])
    repeated = []

    def pairs(items):
        out = _pairs(items)
        if isinstance(out, _Repeated):
            repeated.append(True)
        return out

    try:
        doc = json.loads(text, parse_constant=_refuse_constant, object_pairs_hook=pairs)
    except json.JSONDecodeError as e:
        reason = NOT_JSON["syntax"].format(line=e.lineno, column=e.colno)
    except _Constant:
        reason = NOT_JSON["constant"]
    except RecursionError:  # not reached past _too_deep; kept so a stack overflow is never a crash
        reason = NOT_JSON["depth"]
    except ValueError:
        # The integer-digit limit: the decoder raises a plain ValueError for it.
        reason = NOT_JSON["number"]
    else:
        if repeated:  # the walk finds the first in document order, which the parse order is not
            where, key = _first_repeat(doc)
            raise RepeatedKey(where, key)
        return doc
    raise NotJson(reason)
