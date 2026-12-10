from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Self


class KeptNumber(float):
    """A JSON number keeping its text; it compares and digests as its value (`1.50 == 1.5`)."""

    __slots__ = ("text",)
    text: str

    def __new__(cls, text: str) -> Self:
        number = super().__new__(cls, text)
        number.text = text
        return number

    def __reduce__(self) -> tuple[type[KeptNumber], tuple[str]]:
        return (KeptNumber, (self.text,))


def loads(raw: str | bytes) -> Any:
    return json.loads(raw, parse_float=KeptNumber)


def _key(key: object, ensure_ascii: bool) -> str:
    text = key if isinstance(key, str) else json.dumps(key)
    return json.dumps(text, ensure_ascii=ensure_ascii)


def _encode(value: Any, depth: int, ensure_ascii: bool) -> str:
    if isinstance(value, KeptNumber):
        return value.text
    if isinstance(value, dict):
        if not value:
            return "{}"
        pad = "  " * (depth + 1)
        items = ",\n".join(
            f"{pad}{_key(key, ensure_ascii)}: {_encode(item, depth + 1, ensure_ascii)}"
            for key, item in value.items()
        )
        return "{\n" + items + "\n" + "  " * depth + "}"
    if isinstance(value, list | tuple):
        if not value:
            return "[]"
        pad = "  " * (depth + 1)
        items = ",\n".join(f"{pad}{_encode(item, depth + 1, ensure_ascii)}" for item in value)
        return "[\n" + items + "\n" + "  " * depth + "]"
    return json.dumps(value, ensure_ascii=ensure_ascii)


def dumps(document: Any, *, ensure_ascii: bool = False) -> str:
    """`json.dumps(indent=2)`, byte for byte, except that a kept number is written as read."""
    return _encode(document, 0, ensure_ascii)


def same_value(left: Any, right: Any) -> bool:
    """Whether two values serialise alike once kept numbers read as floats; key order counts."""
    return json.dumps(left, ensure_ascii=False) == json.dumps(right, ensure_ascii=False)


def kept_spelling(table: Mapping[str, Any], key: str, value: Any) -> Any:
    """The value to place at `key`: what the table holds there when it equals `value`."""
    return table[key] if key in table and same_value(table[key], value) else value
