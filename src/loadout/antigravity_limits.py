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
from .subagents import yaml_text

FILE_BYTES = 24_000
BUDGET_TOKENS = 20_000
BYTES_PER_TOKEN = 3
STANDALONE = ("AGENTS.md", "GEMINI.md")
RULES_FOLDER = "rules"
_FRONTMATTER = re.compile(
    rb"\A(?:\xef\xbb\xbf)?\s*---[ \t]*\r?\n(.*?\n)??[ \t]*---[ \t]*(?:\r?\n|\Z)", re.DOTALL
)
_QUOTED = r""""(?:[^"\\]|\\.)*"|'(?:[^']|'')*'"""
_KEY = re.compile(rf"""((?:{_QUOTED})\s*|[^\s"'][^:]*):(?:\s+(.*))?""")
_COMMENT = re.compile(rf"""(?:({_QUOTED})\s+|([^"'].*?)\s)#.*""")
_LIST = re.compile(r"""\[[^\[\]{}"'#&*!|>%@`:]*\]""")
_NOT_PLAIN = re.compile(r"""[\[\]{},#&*!|>%@`"']|[-?:](?:\s|\Z)""")
# Antigravity ignores a rule whose value for one of these is a list or a mapping.
_TEXT_KEYS = frozenset({"trigger", "description", "globs"})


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
    spelling, for disks that ignore letter case; a rule's `.md` is matched exactly, as
    Antigravity does. Links are not followed, so a file another harness writes stays that
    harness's, even in a folder the two share."""
    standalone = {name.casefold(): config / name for name in STANDALONE}
    home, rules = str(config).casefold(), str(config / RULES_FOLDER).casefold()
    places: dict[Path, Path] = {}
    for path in paths:
        folder = str(path.parent).casefold()
        if folder == home and (place := standalone.get(path.name.casefold())) is not None:
            places[path] = place
        elif folder == rules and path.suffix == ".md":
            places[path] = config / RULES_FOLDER / path.name
    return places


def unread_rules(paths: Iterable[Path], config: Path) -> tuple[Path, ...]:
    """The paths under `rules/` that Antigravity never loads, for their folder or their name."""
    rules = f"{config / RULES_FOLDER}/".casefold()
    listed = [path for path in paths if str(path).casefold().startswith(rules)]
    places = instruction_places(listed, config)
    return tuple(path for path in listed if path not in places)


@dataclass(frozen=True)
class InstructionFile:
    path: Path
    place: Path
    content: bytes
    owner: str


def always_on(place: Path, content: bytes) -> bool | None:
    """Whether Antigravity loads the file in every session, or None when its frontmatter
    is YAML not read here that could say so."""
    if place.parent.name != RULES_FOLDER:
        return True
    found = _FRONTMATTER.match(content)
    if found is None:
        return False
    text = (found[1] or b"").decode("utf-8", errors="replace").strip()
    flow = text.startswith("{") and text.endswith("}")
    lines = [part.strip() for part in text[1:-1].split(",")] if flow else text.splitlines()
    entries, clear = _entries(lines)
    keys = [key for key, _ in entries]
    triggers = [value for key, value in entries if key == "trigger"]
    if clear:
        return triggers == ["always_on"] and len(set(keys)) == len(keys)
    if len(triggers) == 1 and triggers[0] not in {None, "always_on"}:
        return False
    return None if "always_on" in text else False


def _entries(lines: Iterable[str]) -> tuple[list[tuple[str | None, str | None]], bool]:
    """The top-level keys and values, and whether every line could be read."""
    found: list[tuple[str, str, list[str]]] = []
    clear = True
    for line in lines:
        if line == "...":
            break
        if found and (line[:1].isspace() or line.startswith("- ")):
            found[-1][2].append(line)
        elif not line.strip() or line.startswith("#"):
            continue
        elif (match := _KEY.fullmatch(line)) is not None:
            found.append((match[1].strip(), match[2] or "", []))
        else:
            clear = False
    entries = [(_scalar(key, []), _value(key, value, below)) for key, value, below in found]
    return entries, clear and all(None not in entry for entry in entries)


def _value(key: str, value: str, beneath: Sequence[str]) -> str | None:
    if any("\t" in line[: len(line) - len(line.lstrip())] for line in beneath):
        return None
    value = _uncommented(value)
    if _scalar(key, []) not in _TEXT_KEYS and _flat(value, beneath):
        return ""
    return _scalar(value, beneath)


def _flat(value: str, beneath: Sequence[str]) -> bool:
    """Whether the value is a list or a mapping of nothing but scalars that can be read."""
    lines = [line for line in beneath if line.strip() and not line.strip().startswith("#")]
    if value:
        items = value[1:-1].strip().removesuffix(",").split(",")
        listed = not lines and _LIST.fullmatch(value) is not None
        return listed and (items == [""] or all(map(_plain, items)))
    if len({len(line) - len(line.lstrip()) for line in lines}) != 1:
        return False
    texts = [line.strip() for line in lines]
    if all(text.startswith("- ") for text in texts):
        return all(_plain(text[2:]) for text in texts)
    entries = [_KEY.fullmatch(text) for text in texts]
    return all(entry and _plain(entry[1]) and _plain(entry[2] or "''") for entry in entries)


def _plain(text: str) -> bool:
    text = _uncommented(text.strip())
    return bool(text) and ": " not in text and _scalar(text, []) is not None


def _uncommented(value: str) -> str:
    if value.startswith("#"):
        return ""
    comment = _COMMENT.fullmatch(value)
    return (comment[1] or comment[2] if comment else value).strip()


def _scalar(value: str, beneath: Sequence[str]) -> str | None:
    """The text of one YAML scalar, or None for a form that is not read here."""
    if value[:1] in {"|", ">"}:
        return _text(value, list(beneath))
    more = [text for line in beneath if (text := line.strip()) and not text.startswith("#")]
    value = " ".join([value, *more]).strip()
    if re.fullmatch(_QUOTED, value):
        return _text(value, [])
    mapped = any(": " in f"{line} " or line.startswith("- ") for line in more)
    return None if mapped or _NOT_PLAIN.match(value) else value


def _text(value: str, beneath: list[str]) -> str | None:
    try:
        return yaml_text(value, beneath, "frontmatter").strip()
    except LoadoutError:
        return None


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
