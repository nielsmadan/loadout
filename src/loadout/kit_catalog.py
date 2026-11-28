from __future__ import annotations

import re
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .containment import no_symlinks as _no_symlinks
from .errors import LoadoutError
from .output import regular_file as _regular_file
from .partials import PARTIALS_SUBDIR, ReadPartial, cached_partial_reader
from .permissions.rules import parse_rules
from .servers import parse_servers
from .skills import EXCLUDED_DIRECTORIES, SKILL_DOCUMENT, Skill, excluded, skill_includes

CATEGORIES = {"instructions": ".md", "permissions": ".toml", "mcp": ".toml", "skills": ""}
_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*")


def kit_name(name: str) -> None:
    parts = name.split("/")
    if name.count("/") > 1 or any(not _NAME.fullmatch(part) for part in parts):
        raise LoadoutError(f"invalid kit name: {name!r}; use a name or source/name")
    if any(part in EXCLUDED_DIRECTORIES for part in parts):
        raise LoadoutError(
            f"invalid kit name: {name!r} names a folder loadout never reads; rename it"
        )


@dataclass(frozen=True)
class Catalog:
    path: Path
    parts: tuple[tuple[str, Path], ...]
    content: tuple[Path, ...]
    skill_partials: Mapping[Path, tuple[Path, ...]]

    def paths(self, category: str) -> tuple[Path, ...]:
        return tuple(path for kind, path in self.parts if kind == category)

    def files(self) -> tuple[Path, ...]:
        return self.content

    def skills(self) -> tuple[Skill, ...]:
        return tuple(
            Skill(
                path.name,
                path / SKILL_DOCUMENT,
                path,
                tuple(
                    p.relative_to(path)
                    for p in self.content
                    if p.is_relative_to(path) and p != path / SKILL_DOCUMENT
                ),
                partial_folders=(self.path.parent / PARTIALS_SUBDIR,),
            )
            for path in self.paths("skills")
        )


@dataclass(frozen=True)
class _PartFiles:
    files: tuple[Path, ...]
    partials: tuple[Path, ...] = ()


def _validate_part(
    target: Path, category: str, folder: Path, read_partial: ReadPartial
) -> _PartFiles:
    """A part of the catalog in `folder`, refused if a link sits between them."""
    _no_symlinks(target, folder)
    if not target.exists():
        raise LoadoutError(f"missing {category} part: {target}")
    if category == "skills":
        if not target.is_dir() or not (target / SKILL_DOCUMENT).is_file():
            raise LoadoutError(f"{target}: skill requires a directory with SKILL.md")
        files = []
        for item in target.rglob("*"):
            _no_symlinks(item, folder)
            if not item.is_dir():
                _regular_file(item)
                if not excluded(item.relative_to(target)):
                    files.append(item)
        document = target / SKILL_DOCUMENT
        payload = document.read_bytes()
        references: dict[str, str] = {}
        for line, name in skill_includes(payload, str(document)):
            references.setdefault(name, f"{document}:{line}")
        partials = tuple(
            read_partial(name, site, (folder / PARTIALS_SUBDIR,)).path
            for name, site in references.items()
        )
        return _PartFiles(tuple(sorted(files)), partials)
    _regular_file(target)
    if category == "permissions":
        parse_rules(target)
    elif category == "mcp":
        parse_servers(target)
    else:
        try:
            target.read_text(encoding="utf-8")
        except UnicodeError as error:
            raise LoadoutError(f"{target}: instructions must be UTF-8") from error
    return _PartFiles((target,))


def load_catalog(path: Path) -> Catalog:
    return _load_catalog(path, {}, cached_partial_reader())


def sibling_manifests(manifest: Path) -> tuple[Path, ...]:
    if not manifest.parent.is_dir():
        return ()
    siblings: list[Path] = []
    existing = manifest.is_file()
    for entry in sorted(manifest.parent.iterdir()):
        if entry.suffix.lower() != ".toml" or not (entry.is_file() or entry.is_symlink()):
            continue
        candidate = entry.with_suffix(".toml")
        if entry != candidate and not (candidate.is_file() and entry.samefile(candidate)):
            continue
        if candidate == manifest or (
            existing and candidate.is_file() and candidate.samefile(manifest)
        ):
            continue
        siblings.append(candidate)
    return tuple(siblings)


def load_catalogs(paths: Iterable[Path]) -> dict[Path, Catalog]:
    validated: dict[tuple[str, Path], _PartFiles] = {}
    read_partial = cached_partial_reader()
    return {
        path: _load_catalog(path, validated, read_partial)
        for path in dict.fromkeys(paths)
        if path.is_file()
    }


def _load_catalog(
    path: Path, validated: dict[tuple[str, Path], _PartFiles], read_partial: ReadPartial
) -> Catalog:
    # Bounded at the catalog's folder: a link above it, such as a home under a linked
    # prefix, is where the catalog is, not a way out of it (review 3, batch 4.1).
    _no_symlinks(path, path.parent)
    _regular_file(path)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError) as error:
        raise LoadoutError(f"{path}: invalid kit manifest: {error}") from error
    if unknown := set(data) - CATEGORIES.keys():
        raise LoadoutError(f"{path}: unknown kit categories: {', '.join(sorted(unknown))}")
    parts: list[tuple[str, Path]] = []
    content = {path}
    skill_partials: dict[Path, tuple[Path, ...]] = {}
    for category, names in data.items():
        if not isinstance(names, list) or any(
            not isinstance(n, str) or not _NAME.fullmatch(n) for n in names
        ):
            raise LoadoutError(f"{path}: {category} must be a list of catalog names, not paths")
        if len(names) != len(set(names)):
            raise LoadoutError(f"{path}: duplicate {category} reference")
        for name in names:
            target = path.parent / category / (name + CATEGORIES[category])
            key = (category, target)
            if key not in validated:
                validated[key] = _validate_part(target, category, path.parent, read_partial)
            content.update(validated[key].files)
            if category == "skills":
                skill_partials[target] = validated[key].partials
            parts.append((category, target))
    partials = {partial for dependencies in skill_partials.values() for partial in dependencies}
    parts.extend((PARTIALS_SUBDIR, partial) for partial in sorted(partials))
    content.update(partials)
    return Catalog(path, tuple(parts), tuple(sorted(content)), skill_partials)


def contribution_paths(
    kits: tuple[Path, ...], category: str, *, catalogs: Mapping[Path, Catalog] | None = None
) -> tuple[Path, ...]:
    loaded = load_catalogs(kits) if catalogs is None else catalogs
    paths: list[Path] = []
    legacy = {
        "instructions": "instructions.md",
        "permissions": "permissions.toml",
        "mcp": "mcp.toml",
        "hooks": "hooks.json",
        "plugins": "plugins.json",
        "skills": "skills",
    }
    for kit in kits:
        contributed = loaded[kit].paths(category) if kit in loaded else (kit / legacy[category],)
        for path in contributed:
            if kit not in loaded:
                _no_symlinks(path, kit)
            if path.exists():
                paths.append(path)
    return tuple(dict.fromkeys(paths)) if category == "instructions" else tuple(paths)
