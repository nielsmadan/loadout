from __future__ import annotations

import copy
import json
import pickle
import random
from typing import Any

import pytest

from loadout.json_text import KeptNumber, dumps, kept_spelling, loads, same_value

SPELLED = '{"a": 0.0000123, "b": [1e400, -0.0, 1.50], "c": {"d": 5e-324}, "e": 1E+2}'


def _document(rng: random.Random, depth: int = 0) -> Any:
    roll = rng.random()
    if depth > 4 or roll < 0.4:
        return rng.choice(
            [1, -3, True, False, None, 'xé"\\\n\u2028😀', 2**70, 0, "", 3.5, 1e-7, float("inf")]
        )
    if roll < 0.7:
        return {f"k{index} é": _document(rng, depth + 1) for index in range(rng.randint(0, 4))}
    return [_document(rng, depth + 1) for _ in range(rng.randint(0, 4))]


@pytest.mark.parametrize("ensure_ascii", [False, True])
def test_a_document_without_kept_numbers_is_written_as_json_dumps_writes_it(
    ensure_ascii: bool,
) -> None:
    rng = random.Random(7)
    for _ in range(2000):
        document = _document(rng)
        expected = json.dumps(document, indent=2, ensure_ascii=ensure_ascii)
        assert dumps(document, ensure_ascii=ensure_ascii) == expected
        reread = loads(json.dumps(document))
        assert dumps(reread, ensure_ascii=ensure_ascii) == expected


def test_a_number_read_from_disk_is_written_back_as_it_was_spelled() -> None:
    assert dumps(loads(SPELLED)) == (
        "{\n"
        '  "a": 0.0000123,\n'
        '  "b": [\n'
        "    1e400,\n"
        "    -0.0,\n"
        "    1.50\n"
        "  ],\n"
        '  "c": {\n'
        '    "d": 5e-324\n'
        "  },\n"
        '  "e": 1E+2\n'
        "}"
    )


def test_a_kept_number_compares_and_digests_as_its_value() -> None:
    kept = loads("1.50")
    assert isinstance(kept, KeptNumber)
    assert kept == 1.5
    assert json.dumps(kept) == "1.5"
    assert same_value({"ratio": kept}, {"ratio": 1.5})


def test_same_value_keeps_booleans_and_key_order_apart() -> None:
    assert not same_value(True, 1)
    assert not same_value({"a": 1, "b": 2}, {"b": 2, "a": 1})


def test_a_kept_number_survives_copying_with_its_spelling() -> None:
    kept = loads("1.50")
    assert copy.deepcopy(kept).text == "1.50"
    assert pickle.loads(pickle.dumps(kept)).text == "1.50"


def test_an_equal_value_keeps_the_spelling_the_table_holds() -> None:
    table = loads('{"ratio": 1.50, "flag": 1}')
    assert dumps({"ratio": kept_spelling(table, "ratio", 1.5)}) == '{\n  "ratio": 1.50\n}'
    assert kept_spelling(table, "flag", True) is True
    assert kept_spelling(table, "missing", 2.5) == 2.5
