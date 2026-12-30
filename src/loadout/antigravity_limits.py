"""How much of its instruction files Antigravity reads, and what no longer fits
(docs/reference/antigravity.md#instruction-limits)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import count
from pathlib import Path

from .composition import ANTIGRAVITY_RULE, compose
from .errors import LoadoutError

FILE_BYTES = 24_000
BUDGET_TOKENS = 20_000
BYTES_PER_TOKEN = 3
STANDALONE = ("AGENTS.md", "GEMINI.md")
RULES_FOLDER = "rules"
_FRONTMATTER = re.compile(rb"\A(?:\xef\xbb\xbf)?---\r?\n(.*?\n)?---\r?\n", re.DOTALL)
_ALWAYS_ON = re.compile(rb"^trigger\s*:\s*[\"']?always_on[\"']?\s*(?:#.*)?$", re.MULTILINE)


def measured(path: Path, content: bytes) -> int:
    """The bytes Antigravity counts: a file in `rules/` without its frontmatter."""
    if path.parent.name != RULES_FOLDER:
        return len(content)
    return len(_FRONTMATTER.sub(b"", content, count=1))


def cut_reason(path: Path, content: bytes) -> str | None:
    """Why Antigravity would not read all of `content` at `path`, or None when it would."""
    size = measured(path, content)
    if size <= FILE_BYTES:
        return None
    return (
        f"{path} would be {size:,} bytes, and Antigravity drops everything after "
        f"{FILE_BYTES:,} in an instruction file"
    )


def refuse_cut(path: Path, content: bytes, owner: str, remedy: str) -> None:
    if (reason := cut_reason(path, content)) is not None:
        raise LoadoutError(f"{owner}: {reason}; {remedy}")


def _places(folder: Path) -> Iterator[Path]:
    """Where instructions go, in the order Antigravity loads them."""
    yield from (folder / name for name in STANDALONE)
    yield from (folder / RULES_FOLDER / f"loadout-{number:02}.md" for number in count(1))


def _part(place: Path, texts: Sequence[str]) -> str:
    text = compose(texts)
    return ANTIGRAVITY_RULE + text if place.parent.name == RULES_FOLDER else text


def split(folder: Path, fragments: Iterable[tuple[Path, str]], owner: str) -> dict[Path, str]:
    """A document too long for `folder`'s AGENTS.md as files Antigravity reads whole, each
    filled with as many whole fragments as fit before the next one starts."""
    places = _places(folder)
    place = next(places)
    held: list[str] = []
    parts: dict[Path, str] = {}
    for source, text in fragments:
        part = _part(place, [*held, text])
        if held and cut_reason(place, part.encode()) is not None:
            place, held = next(places), []
            part = _part(place, [text])
        if not held:
            remedy = f"divide {source} into smaller fragments and list them in order"
            refuse_cut(place, part.encode(), owner, remedy)
        held.append(text)
        parts[place] = part
    return parts


def instruction_places(paths: Iterable[Path], config: Path) -> dict[Path, Path]:
    """The paths in Antigravity's config folder it loads as instructions, each in its plain
    spelling, for disks that ignore letter case. Links are not followed, so a file another
    harness writes stays that harness's, even in a folder the two share."""
    standalone = {name.casefold(): config / name for name in STANDALONE}
    home, rules = str(config).casefold(), str(config / RULES_FOLDER).casefold()
    places: dict[Path, Path] = {}
    for path in paths:
        folder = str(path.parent).casefold()
        if folder == home and (place := standalone.get(path.name.casefold())) is not None:
            places[path] = place
        elif folder == rules and path.suffix.casefold() == ".md":
            places[path] = config / RULES_FOLDER / path.name
    return places


@dataclass(frozen=True)
class InstructionFile:
    path: Path
    place: Path
    content: bytes
    owner: str


def always_on(place: Path, content: bytes) -> bool:
    if place.parent.name != RULES_FOLDER:
        return True
    found = _FRONTMATTER.match(content)
    return found is not None and _ALWAYS_ON.search(found[0]) is not None


def tokens(sizes: Iterable[int]) -> int:
    return sum(-(-size // BYTES_PER_TOKEN) for size in sizes)


def refuse_past_limits(files: Sequence[InstructionFile]) -> None:
    """Refuse global instruction files Antigravity would cut, or would replace with bare
    paths because together they exceed the budget all its rules share."""
    for file in files:
        remedy = "shorten it, or move part of it into another file"
        refuse_cut(file.place, file.content, file.owner, remedy)
    active = [
        (file, measured(file.place, file.content))
        for file in files
        if always_on(file.place, file.content)
    ]
    total = tokens(size for _, size in active)
    if total > BUDGET_TOKENS:
        listed = ", ".join(f"{f.path} ({size:,} bytes, from {f.owner})" for f, size in active)
        raise LoadoutError(
            f"Antigravity's global instructions come to {total:,} tokens as it counts them, one "
            f"per {BYTES_PER_TOKEN} bytes: {listed}. Past {BUDGET_TOKENS:,}, the project's "
            "included, it replaces the largest files with bare paths; shorten what they are "
            "rendered from, or move detail into a skill"
        )
