from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from .containment import no_symlinks
from .errors import LoadoutError
from .harnesses import KNOWN_HARNESSES
from .output import regular_file
from .source_text import read_source_text

PARTIALS_SUBDIR = "partials"
SOURCE_PARTIAL_FOLDERS = (PARTIALS_SUBDIR, f"kits/{PARTIALS_SUBDIR}")
_OPEN_SECTION = re.compile(r"^::: *([a-z!][a-z0-9 _!-]*?) *$")
CLOSE_SECTION = re.compile(r"^::: *$")
_FENCE = re.compile(r"^[ \t]*(\x60{3,}|~{3,})(.*)$")
_INCLUDE_START = re.compile(r"[ \t]*-+8<(?=[-\s]|$)")
_INCLUDE = re.compile(r'--8<-- "([^"\\/:\x00-\x1f\x7f-\x9f\u2028\u2029]+\.md)"')


@dataclass(frozen=True)
class Partial:
    path: Path
    lines: tuple[tuple[str, bool], ...]


@dataclass(frozen=True)
class BodyOrigin:
    document: Path
    first_line: int


type ReadPartial = Callable[[str, str, tuple[Path, ...]], Partial]


def cached_partial_reader() -> ReadPartial:
    lookups: dict[tuple[tuple[Path, ...], str], Path] = {}
    loaded: dict[Path, Partial] = {}

    def read(name: str, site: str, folders: tuple[Path, ...]) -> Partial:
        key = (folders, name)
        if key not in lookups:
            lookups[key] = _partial_path(name, site, folders)
        path = lookups[key]
        if path not in loaded:
            loaded[path] = _read_partial(path, site)
        return loaded[path]

    return read


def body_lines(
    body: str, *, first_line: int = 1, closed_in: str = ""
) -> Iterator[tuple[int, str, bool]]:
    fence = ""
    opened = 0
    for number, line in enumerate(body.split("\n"), first_line):
        marker = _FENCE.match(line)
        if marker is not None and not fence and marker[1][0] == "\x60" and "\x60" in marker[2]:
            marker = None
        verbatim = bool(fence) or marker is not None
        if marker is not None:
            ticks, rest = marker.groups()
            if not fence:
                fence, opened = ticks, number
            elif ticks.startswith(fence) and not rest.strip():
                fence = ""
        yield number, line, verbatim
    if fence and closed_in:
        raise LoadoutError(f"{closed_in}:{opened}: a code fence was opened and never closed")


def include_name(line: str, label: str, number: int) -> str | None:
    if _INCLUDE_START.match(line) is None:
        return None
    match = _INCLUDE.fullmatch(line)
    if match is None or ".." in match[1]:
        raise LoadoutError(f'{label}:{number}: invalid include; use --8<-- "<bare-name>.md"')
    return match[1]


def section_harnesses(line: str, site: str) -> frozenset[str] | None:
    """The harnesses that keep a section's block: those named, or with `!names`, all others."""
    opening = _OPEN_SECTION.match(line)
    if opening is None:
        return None
    words = opening[1].split()
    if any(word == "!" or word.startswith("!!") for word in words):
        raise LoadoutError(f"{site}: in a ::: marker, write ! directly before a harness name")
    negated = [word.removeprefix("!") for word in words if word.startswith("!")]
    if negated and len(negated) < len(words):
        raise LoadoutError(
            f"{site}: a ::: marker mixes harness names and !names; name only the harnesses "
            "that keep the block, or only the ones that drop it"
        )
    names = negated or words
    if unknown := sorted(set(names) - KNOWN_HARNESSES):
        raise LoadoutError(
            f"{site}: unknown harness(es) {', '.join(unknown)} in "
            f"a ::: marker (known: {', '.join(sorted(KNOWN_HARNESSES))})"
        )
    return KNOWN_HARNESSES - set(names) if negated else frozenset(names)


def load_partial(name: str, site: str, folders: tuple[Path, ...]) -> Partial:
    return _read_partial(_partial_path(name, site, folders), site)


def _partial_path(name: str, site: str, folders: tuple[Path, ...]) -> Path:
    for folder in folders:
        path = folder / name
        try:
            no_symlinks(folder, folder.parent)
            if not any(entry.name == name for entry in folder.iterdir()):
                continue
            no_symlinks(path, folder)
            regular_file(path)
        except FileNotFoundError:
            continue
        except (LoadoutError, OSError) as error:
            raise LoadoutError(f"{site}: {error}") from error
        return path
    searched = ", ".join(str(folder) for folder in folders)
    where = f" (searched {searched})" if searched else ""
    raise LoadoutError(f"{site}: missing partial {name!r}{where}")


def _read_partial(path: Path, site: str) -> Partial:
    try:
        return Partial(path, _partial_lines(read_source_text(path), str(path)))
    except (LoadoutError, OSError) as error:
        raise LoadoutError(f"{site}: {error}") from error


def refuse_partial_alias(path: Path) -> None:
    if path.exists() and not any(entry.name == path.name for entry in path.parent.iterdir()):
        raise LoadoutError(
            f"{path}: the partial aliases an existing filename; use matching spelling "
            "or rename through a distinct name"
        )


def _partial_lines(text: str, label: str) -> tuple[tuple[str, bool], ...]:
    lines: list[tuple[str, bool]] = []
    sections: list[int] = []
    for number, line, verbatim in body_lines(text.removesuffix("\n"), closed_in=label):
        if not verbatim:
            if _INCLUDE_START.match(line):
                raise LoadoutError(f"{label}:{number}: an include cannot appear inside a partial")
            if section_harnesses(line, f"{label}:{number}") is not None:
                sections.append(number)
            elif CLOSE_SECTION.match(line):
                if not sections:
                    raise LoadoutError(f"{label}:{number}: ::: closes a section that never opened")
                sections.pop()
        lines.append((line, verbatim))
    if sections:
        raise LoadoutError(f"{label}:{sections[-1]}: a ::: section was opened and never closed")
    return tuple(lines)
