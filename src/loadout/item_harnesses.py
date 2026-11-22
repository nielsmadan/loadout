from __future__ import annotations

from collections.abc import Iterable

from .errors import LoadoutError
from .harnesses import KNOWN_HARNESSES


def parse_harnesses(block: dict[str, object], key: str) -> tuple[str, ...] | None:
    """A named item's `harnesses` list: the harnesses that get it, None when unstated."""
    if "harnesses" not in block:
        return None
    harnesses = block["harnesses"]
    if not isinstance(harnesses, list) or not all(isinstance(h, str) for h in harnesses):
        raise LoadoutError(f"{key} must be a list of strings")
    if len(harnesses) != len(set(harnesses)):
        raise LoadoutError(f"{key} contains duplicates")
    unknown_harnesses = sorted(set(harnesses) - KNOWN_HARNESSES)
    if unknown_harnesses:
        known = ", ".join(sorted(KNOWN_HARNESSES))
        raise LoadoutError(
            f"{key}: unknown harness(es) {', '.join(unknown_harnesses)} (known: {known})"
        )
    return tuple(harnesses)


def reaches(harnesses: tuple[str, ...] | None, harness: str) -> bool:
    return harnesses is None or harness in harnesses


def refuse_unoffered(
    label: str, harnesses: tuple[str, ...] | None, offered: Iterable[str], why: str
) -> None:
    extra = sorted(set(harnesses or ()) - set(offered))
    if extra:
        raise LoadoutError(f"{label} names harness(es) {why}: {', '.join(extra)}")
