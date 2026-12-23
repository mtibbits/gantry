"""gantry/strict_json.py: the strict JSON loader the portfolio and snapshot readers share (#278)."""

import pytest

from gantry import strict_json
from gantry.strict_json import JSON_DEPTH, NotJson, RepeatedKey, loads
from test_verification import peak_of


@pytest.mark.parametrize(("data", "reason"), [
    (b'{"a": [1,\n', "syntax error at line 2 column 1"),
    (b"", "syntax error at line 1 column 1"),
    (b"\xef\xbb\xbf{}", "syntax error at line 1 column 1"),
    (b'{"a": "\xff"}', "not UTF-8 at byte 7"),
    (b'{"a": NaN}', "NaN or Infinity is not JSON"),
    (b"[-Infinity]", "NaN or Infinity is not JSON"),
    (b"[" + b"7" * 5000 + b"]", "a number is too long"),
    (b"[" * (JSON_DEPTH + 1) + b"]" * (JSON_DEPTH + 1), "nesting is too deep"),
], ids=["cut-off", "empty", "bom", "not-utf8", "nan", "infinity", "long-integer", "too-deep"])
def test_refusals(data, reason):
    with pytest.raises(NotJson) as refused:
        loads(data)
    assert refused.value.reason == reason


def test_depth_counts_brackets_outside_strings_only():
    deep = loads(b"[" * JSON_DEPTH + b"]" * JSON_DEPTH)
    depth = 0
    while deep:
        deep, depth = deep[0], depth + 1
    assert depth == JSON_DEPTH - 1  # the innermost list is empty
    assert loads(b'"' + b"[{" * 50_000 + b'"') == "[{" * 50_000
    assert loads(b'{"x": "\\"' + b"[" * 100_000 + b'"}') == {"x": '"' + "[" * 100_000}
    assert loads(b'["\\\\", [1]]') == ["\\", [1]]  # an escaped backslash does not escape the quote


def test_repeated_key_names_the_first_in_document_order():
    # The parser finishes the inner object first; the walk decides by where each one starts.
    cases = (
        (b'{"a": [0, {"k": 1, "k": 2}], "b": {"z": 1, "z": 2}}', "$.a[1]", "k"),
        (b'{"a": {"k": 1, "k": 2}, "a": 3}', "$", "a"),
        (b'[[], [1, [2, {"x": 1, "y": 2, "y": 3, "x": 4}]]]', "$[1][1][1]", "y"),
    )
    for data, where, key in cases:
        with pytest.raises(RepeatedKey) as refused:
            loads(data)
        assert (refused.value.where, refused.value.key) == (where, key), data


def test_depth_scan_memory_is_flat():
    for text in ('"' + "x" * 1_000_000 + '"', '"' + "\\n" * 50_000 + '"'):
        deep, peak = peak_of(lambda: strict_json._too_deep(text))
        assert not deep
        assert peak < 1, peak


def test_repeated_key_search_memory_is_flat():
    # A path string per child would hold 15,000 copies of the 30,000-character key.
    long_key = "k" * 30_000
    data = b'{"' + long_key.encode() + b'": [' + b"0," * 14_999 + b'0], "z": {"a": 1, "a": 2}}'

    def search():
        with pytest.raises(RepeatedKey) as refused:
            loads(data)
        assert refused.value.where == "$.z"

    _, peak = peak_of(search)
    assert peak < 20, peak
